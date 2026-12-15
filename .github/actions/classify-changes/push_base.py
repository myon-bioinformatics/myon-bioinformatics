"""Find a verified successful push ancestor of the caller's previous tip."""

import os
import re
import subprocess
from pathlib import Path
from runpy import run_path


def push_base(history, path, branch, before, head):
    if history["workflow_path"] != path or not all(
        re.fullmatch("[0-9a-f]{40}", sha) for sha in (before, head)
    ):
        raise ValueError("invalid workflow or push")
    subprocess.run(["git", "merge-base", "--is-ancestor", before, head], check=True)
    for run in history["runs"]:
        if (run["event"] == "push" and run["head_branch"] == branch
                and run["status"] == "completed" and run["conclusion"] == "success"):
            sha = run["head_sha"]
            if not re.fullmatch("[0-9a-f]{40}", sha):
                raise ValueError("invalid run SHA")
            subprocess.run(["git", "merge-base", "--is-ancestor", sha, before], check=True)
            return sha
    raise ValueError("no successful push in recent history")


def main():
    repo, ref = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REF"]
    branch = ref.removeprefix("refs/heads/")
    workflow = os.environ["GITHUB_WORKFLOW_REF"]
    prefix = f"{repo}/.github/workflows/"
    if branch == ref or not workflow.startswith(prefix) or not workflow.endswith("@" + ref):
        raise ValueError("expected caller workflow on a branch")
    filename = workflow.removeprefix(prefix).removesuffix("@" + ref)
    ghi = run_path(str(Path(__file__).resolve().parents[3] / "vendor/gh_identity.py"))
    with ghi["operation"](timeout=12, max_pages=1):
        history = ghi["workflow_run_discovery"](
            repo, filename, branch=branch, event="push", transport="urllib",
            max_pages=1, max_items=30, page_size=30, timeout=10,
        )
    print(push_base(history, ".github/workflows/" + filename, branch,
                    os.environ["PUSH_BEFORE_SHA"], os.environ["PUSH_HEAD_SHA"]))


if __name__ == "__main__":
    main()
