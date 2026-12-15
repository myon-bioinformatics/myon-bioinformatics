"""GitHub event/runner adapter for the existing canonical CI checks.

GitHub supplies the event, job and paths. cli_args runs bounded commands;
NagoyAction supplies actionlint archive verification and extraction. No
workflow runner, YAML parser or replacement actionlint implementation.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import sys
import tempfile

# Select the reviewed checkout, not a caller's ambient module.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from repo_cli import load_cli_args

_cli = load_cli_args()
Command, run_command = _cli.Command, _cli.run_command


WORKFLOWS = (".github/workflows/*.yml", ".github/workflows/*.yaml")


def _git(root, *args, allow_missing=False):
    result = run_command(Command(("git", *args)), cwd=root, timeout=30,
                         max_output_bytes=4_000_000)
    if result.timed_out or result.output_limited or result.returncode is None:
        raise ValueError("Git observation incomplete")
    if result.returncode:
        if allow_missing and result.returncode in (1, 128):
            return None
        raise ValueError("Git observation failed: " + args[0])
    if "\ufffd" in result.stdout:
        raise ValueError("Git workflow paths must be valid UTF-8")
    return result.stdout


def _sha(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("expected full Git commit SHA")
    return value


def _existing(root, candidates):
    selected = []
    for name in sorted(set(candidates)):
        if not name:
            continue
        path = Path(name)
        if (path.is_absolute() or ".." in path.parts or "\n" in name or "\r" in name
                or "\0" in name or name.startswith("-")):
            raise ValueError("unsafe workflow path")
        actual = root / path
        if not actual.is_file():
            print("Skipping deleted or missing workflow: " + name)
            continue
        if (not actual.resolve().is_relative_to(root) or actual.is_symlink()
                or path.suffix not in (".yml", ".yaml")):
            raise ValueError("not a regular workflow path: " + name)
        selected.append(path.as_posix())
    return selected


def select(root, env):
    """Select actual changed workflows; use all tracked workflows if diff is unavailable."""
    root = root.resolve()
    explicit = env.get("EXPLICIT_PATHS", "")
    event = env.get("EVENT_NAME", "")
    expected_commit = env.get("CHECKOUT_COMMIT_SHA", "")
    expected_tree = env.get("CHECKOUT_TREE_SHA", "")
    if env.get("REQUIRE_SYNCHRONIZED_CHECKOUT") == "true" or expected_commit or expected_tree:
        if event != "schedule":
            raise ValueError("synchronized checkout is schedule-only")
        if _git(root, "rev-parse", "HEAD").strip() != _sha(expected_commit):
            raise ValueError("synchronized checkout commit mismatch")
        if _git(root, "rev-parse", "HEAD^{tree}").strip() != _sha(expected_tree):
            raise ValueError("synchronized checkout tree mismatch")
    if explicit.strip() == "*":
        return _existing(root, _git(root, "ls-files", "-z", "--", *WORKFLOWS).split("\0"))
    if explicit.strip():
        return _existing(root, explicit.split())
    if event == "pull_request":
        base, head = _sha(env["PR_BASE_SHA"]), _sha(env["PR_HEAD_SHA"])
        paths = _git(root, "diff", "--name-only", "-z", "--no-renames",
                     base, head, "--", *WORKFLOWS)
    elif event == "push":
        before, head = env.get("PUSH_BEFORE_SHA", ""), _sha(env["PUSH_HEAD_SHA"])
        if before and set(before) == {"0"}:
            _sha(before)
            print("New ref push: inspect the pushed commit and merge parents.")
            paths = _git(root, "diff-tree", "--root", "-m", "--no-commit-id", "--name-only",
                         "-r", "-z", "--no-renames", head, "--", *WORKFLOWS)
        elif not before or _git(root, "cat-file", "-e", _sha(before) + "^{commit}",
                                allow_missing=True) is None:
            _git(root, "cat-file", "-e", head + "^{commit}")
            print("::warning::Push diff base is unavailable; validating all tracked workflows in this checkout.")
            paths = _git(root, "ls-files", "-z", "--", *WORKFLOWS)
        else:
            paths = _git(root, "diff", "--name-only", "-z", "--no-renames",
                         before, head, "--", *WORKFLOWS)
    else:
        # Schedules and explicit non-diff invocations must not masquerade as
        # an empty change set. Inspect the tracked workflow inventory.
        print("No automatic diff strategy; validating all tracked workflows.")
        paths = _git(root, "ls-files", "-z", "--", *WORKFLOWS)
    return _existing(root, paths.split("\0"))


def native_syntax(root, paths_file, archive, digest, provider):
    """Run the exact reviewed external binary; never execute unverified bytes."""
    root = root.resolve()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("expected pinned archive SHA-256")
    paths = _existing(root, paths_file.read_text(encoding="utf-8").splitlines())
    if not paths:
        raise ValueError("no workflows selected for native actionlint")
    payload = archive.read_bytes()
    provider.verify_bytes(payload, digest, archive.name)
    binary_bytes = provider.extract_actionlint(payload, archive.name)
    with tempfile.TemporaryDirectory(prefix="actionlint-", dir=archive.parent) as temp:
        binary = Path(temp) / "jactionlint"
        binary.write_bytes(binary_bytes)
        binary.chmod(0o755)
        cmd = Command((str(binary), "--profile", "correctness", "--color", *paths))
        result = run_command(cmd, cwd=root, timeout=120, max_output_bytes=4_000_000)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        if result.timed_out or result.output_limited or result.returncode is None:
            raise ValueError("actionlint result incomplete")
        return result.returncode if result.returncode >= 0 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("select", "native-syntax"))
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--paths-file", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args(argv)
    if args.stage == "select":
        paths = select(args.root, os.environ)
        args.paths_file.write_text("".join(p + "\n" for p in paths), encoding="utf-8")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"count={len(paths)}\n")
        print("Selected workflow files:\n" + "\n".join(paths))
        return 0
    if args.archive is None or args.sha256 is None:
        parser.error("native-syntax requires --archive and --sha256")
    import nagoyaction
    return native_syntax(args.root, args.paths_file, args.archive, args.sha256, nagoyaction)


if __name__ == "__main__":
    raise SystemExit(main())
