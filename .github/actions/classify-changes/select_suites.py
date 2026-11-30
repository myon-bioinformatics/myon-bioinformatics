"""Select suites from a Git NUL-delimited path list and a caller-owned JSON map."""

import argparse
import json
import os
import re
from pathlib import Path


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


def select_suites(mapping: str, changed: bytes) -> tuple[list[str], str]:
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
    if not changed:
        return [], "no_paths"
    if not changed.endswith(b"\0"):
        return [], "unreliable_diff"
    try:
        paths = changed.removesuffix(b"\0").decode().split("\0")
    except UnicodeError:
        return [], "unreliable_diff"

    selected = set()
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
            return [], "unmapped_path"
        selected.update(matching)
    return sorted(selected), "matched"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("changed_paths", type=Path, help="NUL-delimited Git diff paths")
    args = parser.parse_args()
    suites, reason = select_suites(os.environ["SUITE_PATHS"], args.changed_paths.read_bytes())
    print(f"selected_suites={json.dumps(suites, separators=(',', ':'))}")
    print(f"run_all={str(not suites).lower()}")
    print(f"suite_selection_reason={reason}")


if __name__ == "__main__":
    main()
