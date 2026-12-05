"""Fail-closed push gate for reusable-follow-main (Python 3.11+, stdlib only).

The checked Git tree must equal the pushed tree. On concurrent main updates we
regenerate and recheck only when that tree changes. No forced pushes.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


class GuardError(RuntimeError):
    """A candidate was not safe to push."""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(["git", *args], text=True, capture_output=True)
    if check and result.returncode:
        raise GuardError("git " + args[0] + " failed (exit " + str(result.returncode) + ")")
    return result


def sha(ref: str) -> str:
    return git("rev-parse", ref).stdout.strip()


def dirty() -> bool:
    return bool(git("status", "--porcelain=v1", "--untracked-files=all").stdout)


def prepare() -> bool:
    """Remove unpushable workflow edits BEFORE checking and stage generated files."""
    excluded = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "follow-main-workflows.patch"
    excluded.write_text(git("diff", "--binary", "HEAD", "--", ".github/workflows").stdout,
                        encoding="utf-8")
    tracked = git("ls-files", "--", ".github/workflows").stdout
    if tracked:
        git("restore", "--source=HEAD", "--staged", "--worktree", "--", ".github/workflows")
    untracked = git("ls-files", "--others", "--exclude-standard", "-z",
                    "--", ".github/workflows").stdout
    for name in filter(None, untracked.split("\0")):
        # Git provides paths relative to the repository root.
        if not name.startswith(".github/workflows/"):
            raise GuardError("unexpected untracked workflow path")
        Path(name).unlink()
    git("add", "-A", "--", ".", ":!.github/workflows")
    return git("diff", "--cached", "--quiet", check=False).returncode != 0


def junit_report() -> Path | None:
    if os.environ.get("FOLLOW_MAIN_JUNIT_ENABLED") != "true":
        return None
    return Path(os.environ["RUNNER_TEMP"]) / "follow-main-junit.xml"


def run_check(command: str, audit: dict) -> None:
    if not command.strip():
        raise GuardError("check is required for an automatic push")
    if dirty():
        raise GuardError("working tree is dirty before check")
    tree = sha("HEAD^{tree}")
    commit = sha("HEAD")
    # Reports are for the last actual check, not the event SHA or an earlier retry.
    audit["last_check_commit_sha"] = commit
    audit["last_check_tree_sha"] = tree
    audit["last_check_exit_code"] = None
    audit["junit_commit_sha"] = None
    report = junit_report()
    if report is not None:
        report.unlink(missing_ok=True)
    started = time.monotonic()
    audit["check_runs"] += 1
    try:
        result = subprocess.run(["bash", "-euo", "pipefail", "-c", command])
    finally:
        audit["check_elapsed_ms"] += int((time.monotonic() - started) * 1000)
    audit["last_check_exit_code"] = result.returncode
    unchanged = not dirty() and sha("HEAD") == commit and sha("HEAD^{tree}") == tree
    if report is not None and report.is_symlink():
        report.unlink()
    if unchanged and report is not None and report.is_file():
        audit["junit_commit_sha"] = commit
    if result.returncode:
        raise GuardError("check failed (exit " + str(result.returncode) + ")")
    if not unchanged:
        raise GuardError("check changed repository contents or HEAD")
    audit["validated_commit_sha"] = commit
    audit["validated_tree_sha"] = tree


def fetch_remote(preserve_history: bool) -> str:
    depth = () if preserve_history else ("--depth=100",)
    git("fetch", "-q", "--no-tags", *depth, "origin", "main")
    return sha("FETCH_HEAD")


def require_history_base(remote: str, record: dict, phase: str) -> None:
    if git("merge-base", "--is-ancestor", remote, "HEAD", check=False).returncode:
        record["conflict_phase"] = phase
        raise GuardError("concurrent main update; history-preserving candidate not pushed")


def commit_candidate(amend: bool = False) -> None:
    args = ["-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-q"]
    if amend:
        args.extend(["--amend", "--no-edit"])
    else:
        args.extend(["-m", "🔁 follow own main"])
    git(*args)


def audit_write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--regenerate", required=True, type=Path)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--tool-sha", required=True)
    parser.add_argument("--follow-json", type=Path)
    parser.add_argument("--max-attempts", type=int, default=3)
    args = parser.parse_args(argv)
    started = time.monotonic()
    prepared = sha("HEAD")
    precommitted = prepared != args.source_sha
    preserve_history = precommitted or bool(os.environ.get("BEFORE", ""))
    record = {
        "schema": "follow-main/1", "status": "unverified", "pushed": False,
        "source_sha": args.source_sha, "tool_sha": args.tool_sha,
        "base_sha": args.source_sha, "prepared_commit_sha": prepared,
        "preserve_history": preserve_history, "validated_commit_sha": None,
        "validated_tree_sha": None, "final_commit_sha": None,
        "final_tree_sha": None, "check_runs": 0, "retry_count": 0,
        "elapsed_ms": None, "check_elapsed_ms": 0,
        "precheck_remote_sha": None, "conflict_phase": None,
        "last_check_commit_sha": None, "last_check_tree_sha": None,
        "last_check_exit_code": None, "junit_commit_sha": None,
    }
    try:
        if args.max_attempts < 1 or args.max_attempts > 10:
            raise GuardError("invalid max-attempts")
        if precommitted:
            if git("merge-base", "--is-ancestor", args.source_sha, prepared,
                   check=False).returncode:
                raise GuardError("prepared history does not descend from event commit")
            if git("diff", "--quiet", args.source_sha, prepared, "--", ".github/workflows",
                   check=False).returncode:
                raise GuardError("prepared commits modify protected root workflows")
        changes = prepare()
        if args.follow_json and args.follow_json.is_file():
            try:
                record["sources"] = json.loads(args.follow_json.read_text(encoding="utf-8"))
            except (ValueError, OSError) as error:
                raise GuardError("invalid follow-main evidence") from error
        if not changes and not precommitted:
            record["status"] = "unchanged"
            return 0
        if os.environ.get("GITHUB_EVENT_NAME") != "schedule" or (
            os.environ.get("GITHUB_REF", "refs/heads/main") != "refs/heads/main"
        ):
            record["status"] = "preview"
            # Check the exact preview candidate without pushing it.
            if changes:
                commit_candidate()
            run_check(os.environ.get("CHECK", ""), record)
            return 0
        if changes:
            commit_candidate()
        if preserve_history:
            # Reject an already superseded history-bearing candidate before the
            # expensive check. The later fetch and non-forced push still guard
            # races during and after the check; this is not a publication lock.
            report = junit_report()
            if report is not None:
                report.unlink(missing_ok=True)
            remote = fetch_remote(preserve_history)
            record["precheck_remote_sha"] = remote
            require_history_base(remote, record, "before_check")
        run_check(os.environ.get("CHECK", ""), record)
        for attempt in range(args.max_attempts):
            remote = fetch_remote(preserve_history)
            if preserve_history:
                require_history_base(remote, record, "after_check")
            elif git("merge-base", "--is-ancestor", remote, "HEAD",
                     check=False).returncode:
                # Only history-free candidates may rebase the generated commit.
                # A main update changes the base. Rebuild generated files and
                # amend the replayed commit before deciding whether to recheck.
                git("-c", "user.name=github-actions[bot]",
                    "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                    "rebase", "-q", "FETCH_HEAD")
                result = subprocess.run(["bash", "-euo", "pipefail",
                                         str(args.regenerate)])
                if result.returncode:
                    raise GuardError("regeneration after rebase failed")
                changed = prepare()
                if changed:
                    commit_candidate(amend=True)
                if dirty():
                    raise GuardError("regeneration left an uncommitted change")
                if sha("HEAD^{tree}") != record["validated_tree_sha"]:
                    run_check(os.environ.get("CHECK", ""), record)
                else:
                    record["validated_commit_sha"] = sha("HEAD")
            if dirty() or sha("HEAD^{tree}") != record["validated_tree_sha"]:
                raise GuardError("final tree differs from validated tree")
            record["final_commit_sha"] = sha("HEAD")
            record["final_tree_sha"] = sha("HEAD^{tree}")
            pushed = git("push", "origin", record["final_commit_sha"] + ":refs/heads/main", check=False)
            if pushed.returncode == 0:
                record["status"] = "pushed"
                record["pushed"] = True
                return 0
            failure = pushed.stderr.lower()
            if not any(marker in failure for marker in
                       ("rejected", "fetch first", "non-fast-forward", "stale info")):
                raise GuardError("push failed for a reason other than concurrent update")
            record["retry_count"] += 1
        raise GuardError("concurrent main updates exhausted retry limit")
    except (GuardError, OSError, subprocess.SubprocessError) as error:
        record["status"] = "failed"
        record["error"] = str(error)
        print("::error::" + str(error), file=sys.stderr)
        return 1
    finally:
        record["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        audit_write(args.audit, record)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                if junit_report() is not None:
                    output.write("tested_commit_sha=" + (record["junit_commit_sha"] or "") + "\n")
                # A downstream checkout identity is not a claim of full CI coverage.
                if record["status"] == "pushed":
                    output.write("result_commit_sha=" + record["final_commit_sha"] + "\n")
                    output.write("result_tree_sha=" + record["final_tree_sha"] + "\n")
                elif (record["status"] == "unchanged"
                      and os.environ.get("GITHUB_EVENT_NAME") == "schedule"
                      and os.environ.get("GITHUB_REF", "refs/heads/main") == "refs/heads/main"):
                    output.write("result_commit_sha=" + record["base_sha"] + "\n")
                    output.write("result_tree_sha=" + sha("HEAD^{tree}") + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
