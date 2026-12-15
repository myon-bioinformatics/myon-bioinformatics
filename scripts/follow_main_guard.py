"""Fail-closed push gate for reusable-follow-main (Python 3.12+, stdlib only).

The checked Git commit and tree must equal the pushed commit and tree. On
concurrent main updates we replan native history or rebase ordinary vendor
changes on the latest base and check the new commit. No forced pushes.
"""
from __future__ import annotations

import argparse
import json
import os
import runpy
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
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


def load_sources(path: Path | None, record: dict) -> None:
    if path and path.is_file():
        try:
            record["sources"] = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as error:
            raise GuardError("invalid follow-main evidence") from error


def verify_vendor_publication(remote: str, args, record: dict) -> None:
    """Bind final root vendor lock to source CI and exact admitted rows."""
    manifest = Path("vendor.lock.json")
    if not manifest.exists() and not manifest.is_symlink():
        return
    reports = [*record.get("source_history", []), record.get("sources", {})]
    try:
        baseline = None
        if git("ls-tree", remote, "--", str(manifest)).stdout:
            baseline = json.loads(git("show", remote + ":" + str(manifest)).stdout)
        verify = runpy.run_path(str(args.vendor_sync))["verify_follow_main_adoptions"]
        record["vendor_adoptions"] = verify(Path.cwd(), baseline, reports)
        record["vendor_adoptions_base_sha"] = remote
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        raise GuardError("vendor publication gate: " + str(error)) from error


def archive_history_attempt(record: dict, remote: str) -> None:
    """Retain evidence from the old candidate under its own identity."""
    temp = Path(os.environ["RUNNER_TEMP"])
    number = len(record["history_replans"]) + 1
    dest = temp / "follow-main-attempts" / str(number)
    dest.mkdir(parents=True, exist_ok=False)
    commit, tree = sha("HEAD"), sha("HEAD^{tree}")
    checks = [check for check in record["check_history"]
              if (check["commit_sha"], check["tree_sha"]) == (commit, tree)]
    last = checks[-1] if checks else {}
    row = {key: record[key] for key in (
        "base_sha", "prepared_commit_sha", "validated_commit_sha",
        "validated_tree_sha", "junit_commit_sha", "conflict_phase")}
    row.update(next_base_sha=remote, discarded_commit_sha=commit,
               discarded_tree_sha=tree, evidence=str(number),
               check_runs=len(checks),
               check_elapsed_ms=sum(check["elapsed_ms"] for check in checks),
               last_check_commit_sha=last.get("commit_sha"),
               last_check_tree_sha=last.get("tree_sha"),
               last_check_exit_code=last.get("exit_code"))
    record["history_replans"].append(row)
    for name in ("follow.json", "follow-main-before.json", "follow-main-workflows.patch",
                 "follow-main-junit.xml"):
        source = temp / name
        if source.is_symlink():
            raise GuardError("unexpected symlink in candidate evidence")
        if source.is_file():
            shutil.copyfile(source, dest / name)
            source.unlink()
    for key in ("validated_commit_sha", "validated_tree_sha", "junit_commit_sha",
                "final_commit_sha", "final_tree_sha"):
        record[key] = None
    record.pop("sources", None)


def enter_retry_worktree(remote: str, worktrees: list[Path]) -> None:
    """Use a clean checkout and project environment, keeping only tool caches."""
    previous = Path.cwd()
    env_paths = {}
    for key in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        value = os.environ.get(key)
        if value:
            try:
                env_paths[key] = (previous / value).resolve().relative_to(previous)
            except ValueError:
                raise GuardError("external project environment cannot be replayed") from None
    path = Path(tempfile.mkdtemp(prefix="follow-main-retry-", dir=os.environ["RUNNER_TEMP"]))
    worktrees.append(path)
    git("worktree", "add", "--quiet", "--detach", str(path), remote)
    os.chdir(path)
    if "GITHUB_WORKSPACE" in os.environ:
        os.environ["GITHUB_WORKSPACE"] = str(path)
    for key, relative in env_paths.items():
        os.environ[key] = str(path / relative)
    paths = []
    for value in os.environ.get("PATH", "").split(os.pathsep):
        try:
            relative = Path(value).relative_to(previous)
        except ValueError:
            paths.append(value)
        else:
            paths.append(str(path / relative))
    os.environ["PATH"] = os.pathsep.join(paths)
    if "VIRTUAL_ENV" in env_paths:
        # setup-uv activated a checkout-local venv; recreate it using the
        # already selected interpreter. Do not import installed old packages.
        result = subprocess.run(["uv", "venv", "--python", str(Path(sys.executable).resolve()),
                                 os.environ["VIRTUAL_ENV"]])
        if result.returncode:
            raise GuardError("cannot prepare retry project environment")


def replan_history(remote: str, args, record: dict, worktrees: list[Path]) -> bool:
    """Invoke native preparation again, never rebase a subtree history."""
    if git("merge-base", "--is-ancestor", record["base_sha"], remote, check=False).returncode:
        raise GuardError("remote main does not descend from the prepared base")
    if git("diff", "--quiet", record["base_sha"], remote, "--", ".github/workflows",
           check=False).returncode:
        raise GuardError("concurrent main changed the workflow contract")
    if dirty():
        raise GuardError("cannot replan a dirty candidate")
    archive_history_attempt(record, remote)
    enter_retry_worktree(remote, worktrees)
    record["base_sha"] = remote
    result = subprocess.run(["bash", "-euo", "pipefail", str(args.regenerate)])
    if result.returncode:
        raise GuardError("native regeneration on latest main failed")
    prepared = sha("HEAD")
    record["prepared_commit_sha"] = prepared
    if git("merge-base", "--is-ancestor", remote, prepared, check=False).returncode:
        raise GuardError("reprepared history does not descend from latest main")
    if git("diff", "--quiet", remote, prepared, "--", ".github/workflows",
           check=False).returncode:
        raise GuardError("reprepared commits modify protected root workflows")
    changed = prepare()
    load_sources(args.follow_json, record)
    if changed:
        commit_candidate()
    if dirty():
        raise GuardError("repreparation left an uncommitted change")
    if sha("HEAD") == remote:
        return False
    result = subprocess.run(["bash", "-euo", "pipefail", str(args.regenerate), "stage"])
    if result.returncode:
        raise GuardError("restaging on latest main failed")
    return True


MAIN_PROBE_SECONDS = 30


def remote_main_tip() -> str | None:
    """An inconclusive probe never cancels a check or authorizes a push."""
    try:
        result = subprocess.run(
            ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"],
            text=True, capture_output=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    fields = result.stdout.split()
    if (result.returncode == 0 and len(fields) == 2 and fields[1] == "refs/heads/main"
            and len(fields[0]) in (40, 64)
            and all(char in "0123456789abcdef" for char in fields[0])):
        return fields[0]
    return None


def stop_check(process: subprocess.Popen) -> None:
    """Terminate the checker and its subprocesses before replanning."""
    def send(sig: int) -> None:
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    send(signal.SIGTERM)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    send(signal.SIGKILL)
    process.wait()


def check_exit(command: str, expected_main: str | None) -> tuple[int | None, str | None]:
    argv = ["bash", "-euo", "pipefail", "-c", command]
    if expected_main is None or os.name != "posix":
        return subprocess.run(argv).returncode, None
    with subprocess.Popen(argv, start_new_session=True) as process:
        try:
            while True:
                try:
                    return process.wait(timeout=MAIN_PROBE_SECONDS), None
                except subprocess.TimeoutExpired:
                    tip = remote_main_tip()
                    code = process.poll()
                    if code is not None:
                        return code, None
                    if tip is not None and tip != expected_main:
                        stop_check(process)
                        return None, tip
        finally:
            if process.poll() is None:
                stop_check(process)


def run_check(command: str, audit: dict, expected_main: str | None = None) -> bool:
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
    exit_code = None
    audit["check_runs"] += 1
    superseded_by = None
    try:
        exit_code, superseded_by = check_exit(command, expected_main)
    finally:
        elapsed = int((time.monotonic() - started) * 1000)
        audit["check_elapsed_ms"] += elapsed
        row = {"commit_sha": commit, "tree_sha": tree,
               "exit_code": exit_code, "elapsed_ms": elapsed}
        if superseded_by:
            row["superseded_by"] = superseded_by
        audit["check_history"].append(row)
    if superseded_by:
        # A stopped checker can leave partial XML. It is not test evidence.
        if report is not None:
            report.unlink(missing_ok=True)
        print("::notice::main advanced during candidate validation to " + superseded_by
              + "; stopped stale check", flush=True)
        return False
    audit["last_check_exit_code"] = exit_code
    unchanged = not dirty() and sha("HEAD") == commit and sha("HEAD^{tree}") == tree
    if report is not None and report.is_symlink():
        report.unlink()
    if unchanged and report is not None and report.is_file() and report.stat().st_size:
        audit["junit_commit_sha"] = commit
    if exit_code:
        raise GuardError("check failed (exit " + str(exit_code) + ")")
    if not unchanged:
        raise GuardError("check changed repository contents or HEAD")
    if report is not None and audit["junit_commit_sha"] != commit:
        raise GuardError("required candidate JUnit is missing or empty")
    audit["validated_commit_sha"] = commit
    audit["validated_tree_sha"] = tree
    return True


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


def publication_check_accounting(record: dict, *, scheduled_main: bool) -> dict:
    """Partition measured checks, not estimated savings or new CI coverage.

    Earlier candidates remain separate even if they share the final tree.
    Only the last successful check can support the gate's publication claim.
    The historical tree-only category is retained in the receipt with zero
    new checks; the gate requires exact commit identity. Preview checks are intentional, not discarded work.
    """
    totals = {name: {"check_runs": 0, "elapsed_ms": 0} for name in
              ("published_exact", "published_tree_only", "not_published", "preview")}
    history = record["check_history"]
    for index, check in enumerate(history):
        category = "not_published" if scheduled_main else "preview"
        if (scheduled_main and record["pushed"] is True
                and record["status"] == "pushed" and index == len(history) - 1
                and check["exit_code"] == 0
                and check["tree_sha"] == record["validated_tree_sha"] == record["final_tree_sha"]
                and record["validated_commit_sha"] == record["final_commit_sha"]):
            if check["commit_sha"] == record["final_commit_sha"]:
                category = "published_exact"
        totals[category]["check_runs"] += 1
        totals[category]["elapsed_ms"] += check["elapsed_ms"]
    return totals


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
    parser.add_argument("--vendor-sync", type=Path,
                        default=Path(__file__).resolve().parents[1] / "tools/vendor_sync.py")
    parser.add_argument("--max-attempts", type=int, default=3)
    args = parser.parse_args(argv)
    started = time.monotonic()
    initial_workspace = Path.cwd()
    initial_env = {key: os.environ.get(key) for key in
                   ("GITHUB_WORKSPACE", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PATH")}
    worktrees: list[Path] = []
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
        "check_history": [], "history_replans": [],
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
        load_sources(args.follow_json, record)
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
        native_replan = preserve_history and bool(os.environ.get("BEFORE", "").strip())
        if preserve_history:
            report = junit_report()
            if report is not None:
                report.unlink(missing_ok=True)
            record["precheck_remote_sha"] = fetch_remote(True)
            if not native_replan:
                require_history_base(record["precheck_remote_sha"], record, "before_check")
        if not native_replan:
            run_check(os.environ.get("CHECK", ""), record)
        for attempt in range(args.max_attempts):
            remote = (record["precheck_remote_sha"] if native_replan and attempt == 0
                      else fetch_remote(preserve_history))
            if not git("merge-base", "--is-ancestor", remote, "HEAD",
                       check=False).returncode == 0:
                if preserve_history:
                    phase = ("after_check" if record["last_check_commit_sha"] == sha("HEAD")
                             else "before_check")
                    if not native_replan:
                        require_history_base(remote, record, phase)
                    if record["conflict_phase"] != "during_check":
                        record["conflict_phase"] = phase
                    if not replan_history(remote, args, record, worktrees):
                        record["status"] = "unchanged"
                        return 0
                else:
                    # Replay only ordinary (non-history-bearing) vendor changes.
                    git("-c", "user.name=github-actions[bot]",
                        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                        "rebase", "-q", "FETCH_HEAD")
                    result = subprocess.run(["bash", "-euo", "pipefail",
                                             str(args.regenerate)])
                    if result.returncode:
                        raise GuardError("regeneration after rebase failed")
                    record.setdefault("source_history", []).append(record.pop("sources", {}))
                    load_sources(args.follow_json, record)
                    changed = prepare()
                    if changed:
                        commit_candidate(amend=True)
                    if dirty():
                        raise GuardError("regeneration left an uncommitted change")
                    # Equal trees do not prove equal commit-sensitive checks.
                    if (sha("HEAD") != record["validated_commit_sha"]
                            or sha("HEAD^{tree}") != record["validated_tree_sha"]):
                        run_check(os.environ.get("CHECK", ""), record)
            # Fetch before the expensive native check. A push race starts another
            # bounded attempt; ancestry-sensitive checks never reuse tree-only results.
            if native_replan and record["validated_commit_sha"] != sha("HEAD"):
                # Native regeneration can itself take time. Recheck the base
                # before spending the full validation budget on this candidate.
                latest = fetch_remote(True) if record["history_replans"] else remote
                if git("merge-base", "--is-ancestor", latest, "HEAD", check=False).returncode:
                    record["conflict_phase"] = "before_check"
                    record["retry_count"] += 1
                    continue
                remote = latest
                if not run_check(os.environ.get("CHECK", ""), record, expected_main=latest):
                    record["conflict_phase"] = "during_check"
                    record["retry_count"] += 1
                    continue
            if (dirty() or sha("HEAD") != record["validated_commit_sha"]
                    or sha("HEAD^{tree}") != record["validated_tree_sha"]):
                raise GuardError("final commit or tree differs from validated candidate")
            verify_vendor_publication(remote, args, record)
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
            if preserve_history:
                record["conflict_phase"] = "after_check"
            record["retry_count"] += 1
        raise GuardError("concurrent main updates exhausted retry limit")
    except (GuardError, OSError, subprocess.SubprocessError) as error:
        record["status"] = "failed"
        record["error"] = str(error)
        print("::error::" + str(error), file=sys.stderr)
        return 1
    finally:
        record["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        record["check_publication"] = publication_check_accounting(
            record, scheduled_main=os.environ.get("GITHUB_EVENT_NAME") == "schedule"
            and os.environ.get("GITHUB_REF", "refs/heads/main") == "refs/heads/main")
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
        os.chdir(initial_workspace)
        for key, value in initial_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        for path in reversed(worktrees):
            # Remove only disposable, locally created retry worktrees.
            git("worktree", "remove", "--force", str(path), check=False)


if __name__ == "__main__":
    raise SystemExit(main())
