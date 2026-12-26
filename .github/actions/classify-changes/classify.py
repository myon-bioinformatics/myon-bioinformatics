"""Classify the caller's Git diff for CI: three-valued facts, declared conditions, fail-open outputs."""

import contextlib
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from runpy import run_path

__all__ = ["OUTPUTS", "classify", "judge", "main", "observe", "select_suites"]

# 🎯 Each gate is one declared condition over the observed counts, judged by PythDRagoras compare_condition.
# A count nobody could observe is None, the verdict is then None (unknown), and unknown takes the value
# written here: heavy jobs stay enabled. Unknown is never read as "nothing changed".
OUTPUTS = {
    "docs_only": ({"col": "outside_docs", "op": "==", "value": 0}, False),
    "product_changed": ({"col": "product", "op": ">", "value": 0}, True),
    "workflow_changed": ({"col": "workflows", "op": ">", "value": 0}, True),
}
DOCS = ("docs/*", "*.md", "*.mdx", "*.rst")
GOVERNANCE = (".github/workflows/vendor-child-ci.yml", "templates/parent-pr.ref.json")  # neither docs nor product


def provider():
    # The downloaded action owns its provider, not the caller's checkout or cwd.
    return run_path(str(Path(__file__).resolve().parents[3] / "vendor" / "pythdragoras_conditions.py"))["compare_condition"]


def words(text: str) -> list[str]:
    return [word for line in text.split("\n") for word in line.split(" ") if word]


def classify(files: list[str], product_patterns: list[str], forced: list[str]) -> tuple[dict, bool]:
    """Count what the diff shows. An empty diff shows nothing, so its product and docs counts stay unknown."""
    counts = dict(outside_docs=0, product=0, scoped=0, workflows=0)
    forced_path = False
    for path in files:
        counts["workflows"] += path.startswith(".github/workflows/")
        # Bare patterns denote root-level files, not nested basenames.
        scoped = any(("/" in pattern or "/" not in path) and fnmatch.fnmatchcase(path, pattern)
                     for pattern in product_patterns)
        heavy = any(path == prefix or path.startswith(prefix + "/") for prefix in forced)
        forced_path |= heavy
        if heavy or "\n" in path or "\r" in path:  # forced, or an ambiguous line-oriented name
            kind = "product"
            scoped = True
        elif any(fnmatch.fnmatchcase(path, pattern) for pattern in DOCS):
            kind = "docs"
        else:
            kind = "governance" if path in GOVERNANCE else "product"
        counts["outside_docs"] += kind != "docs"
        counts["product"] += kind == "product"
        counts["scoped"] += scoped
    if product_patterns:  # an explicit scope overrides the product gate, not docs/lint or suite selection
        counts["product"] = counts["scoped"]
    del counts["scoped"]
    if not files:  # empty diffs must not suppress heavy CI
        counts.update(outside_docs=None, product=None)
        if product_patterns:
            counts["workflows"] = None
    return counts, forced_path


def judge(facts: dict) -> dict[str, str]:
    """Judge every declared condition; an unknown verdict or an unavailable judge keeps the fail-open value."""
    try:
        compare_condition = provider()
        verdicts = {name: compare_condition(facts, condition) for name, (condition, _) in OUTPUTS.items()}
    except Exception as error:  # noqa: BLE001 - no judge, no verdict: every gate stays open
        print(f"::warning::classify-changes: conditions could not be judged ({type(error).__name__}); heavy jobs remain enabled.")
        verdicts = {}
    return {name: str(verdicts[name] if verdicts.get(name) in (True, False) else unknown).lower()
            for name, (_, unknown) in OUTPUTS.items()}


def full_suite(reason: str) -> dict[str, str]:
    return dict(selected_suites="[]", run_all="true", suite_selection_reason=reason)


def git(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], check=False, **kwargs)


def observe(env) -> tuple[bytes | None, str]:
    """Return the NUL-delimited changed paths, or None with the reason no reliable diff exists."""
    event, suites, products = env["EVENT_NAME"], env.get("SUITE_PATHS", ""), env.get("PRODUCT_PATHS", "")
    if event == "pull_request":
        base, head = env.get("PR_BASE_SHA", ""), env.get("PR_HEAD_SHA", "")
    elif event == "push" and not re.fullmatch("0+", env.get("PUSH_BEFORE_SHA", "")):
        base, head = env.get("PUSH_BEFORE_SHA", ""), env.get("PUSH_HEAD_SHA", "")
    else:
        return None, f"No reliable diff base for event '{event}'"
    if event == "push" and env.get("PUSH_FORCED") == "true":
        return None, f"Diff base {base} unavailable (force-push?)"
    if event == "push" and env.get("SELECT_PUSH") == "true" and suites:
        try:
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                run_path(str(Path(__file__).with_name("push_base.py")))["main"]()
            base = printed.getvalue().strip()
        except (Exception, SystemExit):  # noqa: BLE001
            base = ""
        if not re.fullmatch("[0-9a-f]{40}", base):
            return None, "No verified successful push baseline"
        print(f"Successful push baseline: {base}")
    present = ("cat-file", "-e", base + "^{commit}")
    if git(*present, stderr=subprocess.DEVNULL).returncode:
        git("fetch", "--no-tags", "--depth=1", "origin", base, stderr=subprocess.DEVNULL)
        if git(*present, stderr=subprocess.DEVNULL).returncode:
            return None, f"Diff base {base} unavailable (force-push?)"
    # Use the PR's own changes for both the job gates and the suite selection.
    merge_base = ["--merge-base"] if event == "pull_request" and (suites or products) else []
    diff = git("diff", "--name-only", "-z", "--no-renames", *merge_base, base, head, "--", stdout=subprocess.PIPE)
    if diff.returncode:
        if not suites and not products:
            sys.exit(diff.returncode)
        return None, "git diff failed"
    return diff.stdout, ""


def valid_filter(pattern: object) -> bool:
    return (
        isinstance(pattern, str)
        and not any(character in pattern for character in "\0\r\n")
        and all(part not in ("", ".", "..") for part in pattern.removesuffix("/").split("/"))
    )


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    mapping = dict(pairs)
    if len(mapping) != len(pairs):
        raise ValueError("duplicate suite mapping key")
    return mapping


def select_suites(mapping: str, changed: bytes, compare_condition=None) -> tuple[list[str], str]:
    compare_condition = compare_condition or provider()
    try:
        suites = json.loads(mapping, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        return [], "invalid_mapping"
    if not isinstance(suites, dict) or not suites or any(
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
        or not isinstance(patterns, list)
        or not patterns
        or not all(valid_filter(pattern) for pattern in patterns)
        for name, patterns in suites.items()
    ):
        return [], "invalid_mapping"
    if changed and not changed.endswith(b"\0"):
        return [], "unreliable_diff"
    try:
        paths = changed.removesuffix(b"\0").decode().split("\0") if changed else []
    except UnicodeError:
        return [], "unreliable_diff"

    selected = set()
    covered = set()
    for path in paths:
        if not path or "\n" in path or "\r" in path:
            return [], "unreliable_diff"
        matching = {
            name for name, patterns in suites.items() if any(
                path.startswith(pattern) if pattern.endswith("/") else path == pattern
                for pattern in patterns
            )
        }
        if not matching:
            break
        covered.add(path)
        selected.update(matching)
    # Narrow CI only when the nonempty required path set has no missing members.
    if compare_condition({"covered": covered}, {
        "col": "covered", "op": "covers_nonempty", "value": paths,
    }) is not True:
        return [], "unmapped_path" if paths else "no_paths"
    return sorted(selected), "matched"


def outputs(env) -> dict[str, str]:
    changed, why = observe(env)
    if changed is None:
        print(f"{why}; heavy jobs remain enabled.")
        return judge({}) | dict(changed_count="0") | full_suite("unreliable_diff")
    files = [os.fsdecode(path) for path in changed.removesuffix(b"\0").split(b"\0")] if changed else []
    facts, forced_path = classify(files, words(env.get("PRODUCT_PATHS", "")),
                                  [prefix.removesuffix("/") for prefix in words(env.get("FORCE_HEAVY_PATHS", ""))])
    result = judge(facts) | dict(changed_count=str(len(files)))
    print(f"Changed files ({len(files)}):", *files, sep="\n")
    print(f"outputs: docs_only={result['docs_only']} workflow_changed={result['workflow_changed']}")
    mapping = env.get("SUITE_PATHS", "")
    if not mapping:
        return result | full_suite("no_mapping")
    if env["EVENT_NAME"] != "pull_request" and env.get("SELECT_PUSH") != "true":
        return result | full_suite("not_pull_request")
    if forced_path:
        return result | full_suite("forced_path")
    try:
        suites, reason = select_suites(mapping, changed)
    except Exception:  # noqa: BLE001 - an unavailable evaluator cannot narrow the suite
        return result | full_suite("unreliable_diff")
    return result | dict(selected_suites=json.dumps(suites, separators=(",", ":")),
                         run_all=str(not suites).lower(), suite_selection_reason=reason)


def main() -> None:
    try:
        result = outputs(os.environ)
    except Exception as error:  # noqa: BLE001 - fail open, loudly
        print(f"::warning::classify-changes failed ({type(error).__name__}: {error}); heavy jobs remain enabled.")
        result = {name: str(unknown).lower() for name, (_, unknown) in OUTPUTS.items()} \
            | dict(changed_count="0") | full_suite("unreliable_diff")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as sink:
        sink.writelines(f"{name}={value}\n" for name, value in result.items())


if __name__ == "__main__":
    main()
