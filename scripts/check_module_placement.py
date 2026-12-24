"""Read-only responsibility-first placement check for explicitly supplied checkouts.

No fetches, imports of target code, third-party packages or mutable target files.
A positive report confirms manifest paths and forbidden eager imports, not semantic ownership.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys


SCHEMA = "responsibility-placement/1"


def _safe_rel(text: str) -> Path:
    if not isinstance(text, str) or not text or "\\" in text:
        raise ValueError(f"unsafe relative path: {text!r}")
    parts = text.split("/")
    if any(p in ("", ".", "..") or ":" in p for p in parts):
        raise ValueError(f"unsafe relative path: {text!r}")
    return Path(*parts)


def read_inventory(path: Path) -> dict:
    """📜 The inventory's TOON original, read by the parent's pinned Ironmate json_structure."""
    tools = str(Path(__file__).resolve().parents[1] / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from repo_cli import load_json_structure
    data = load_json_structure().parse_toon(Path(path).read_bytes())
    if data.get("schema") != SCHEMA or not isinstance(data.get("repositories"), list):
        raise ValueError("unsupported module placement inventory")
    seen = set()
    for record in data["repositories"]:
        name = record.get("name")
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError(f"duplicate or invalid repository name: {name!r}")
        seen.add(name)
        if record.get("layout") not in {
            "canonical-single-file", "core-plus-specialists", "multiple-public-entries",
            "component-oriented", "orchestrator-with-subtrees",
        }:
            raise ValueError(f"unknown layout for {name}")
        for key in ("entries", "specialists", "avoid_eager"):
            values = record.get(key)
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise ValueError(f"invalid {key} for {name}")
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate {key} for {name}")
            for value in values:
                _safe_rel(value.replace(".", "/") if key == "avoid_eager" else value)
        if not isinstance(record.get("reason"), str) or not record["reason"].strip():
            raise ValueError(f"missing responsibility reason for {name}")
        if record["layout"] == "canonical-single-file" and len(record["entries"]) != 1:
            raise ValueError(f"canonical single file needs exactly one entry: {name}")
        if record["layout"] == "component-oriented" and record["entries"]:
            raise ValueError(f"component-oriented layout must not invent a root entry: {name}")
    return data


def eager_imports(text: str) -> set[str]:
    """Collect imports executed at module evaluation; function/class bodies stay lazy."""
    source = ast.parse(text)
    found = set()

    def walk(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
            return
        if isinstance(node, ast.ImportFrom):
            if node.module:
                found.add(node.module)
                found.update(node.module + "." + alias.name for alias in node.names)
            return
        for child in ast.iter_child_nodes(node):
            walk(child)

    for node in source.body:
        walk(node)
    return found


def _checked_file(root: Path, relative: str) -> Path:
    path = root / _safe_rel(relative)
    try:
        if not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            raise ValueError("file escapes checkout")
    except (OSError, RuntimeError) as exc:
        raise ValueError(str(exc)) from exc
    return path


def audit(record: dict, checkout: Path) -> list[str]:
    errors = []
    root = checkout.resolve()
    if not root.is_dir():
        return [f"missing checkout: {checkout}"]
    for entry in record["entries"]:
        try:
            source = _checked_file(root, entry)
            if not source.is_file():
                raise ValueError("entry is not a file")
            imports = eager_imports(source.read_text(encoding="utf-8"))
            for forbidden in record["avoid_eager"]:
                if any(value == forbidden or value.startswith(forbidden + ".") for value in imports):
                    errors.append(f"{entry}: eager import of optional {forbidden}")
        except (OSError, ValueError, SyntaxError, UnicodeError) as exc:
            errors.append(f"{entry}: {exc}")
    for dirname in record["specialists"]:
        try:
            if not _checked_file(root, dirname).is_dir():
                raise ValueError("specialist directory is missing")
        except (OSError, ValueError) as exc:
            errors.append(f"{dirname}: {exc}")
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path,
                        default=Path(__file__).resolve().parents[1] / "docs/module-placement-inventory.toon")
    parser.add_argument("--checkout", action="append", default=[], metavar="REPO=PATH",
                        help="explicit checked-out repository; repeat to audit multiple owners")
    args = parser.parse_args(argv)
    try:
        records = read_inventory(args.inventory)["repositories"]
        by_name = {record["name"]: record for record in records}
        if not args.checkout:
            raise ValueError("at least one --checkout REPO=PATH is required")
        results = {}
        for pair in args.checkout:
            name, sep, path = pair.partition("=")
            if not sep or not path or name not in by_name or name in results:
                raise ValueError(f"unknown, duplicate or invalid checkout: {pair!r}")
            errors = audit(by_name[name], Path(path))
            results[name] = {"status": "fail" if errors else "pass", "errors": errors}
        print(json.dumps({"schema": SCHEMA, "checked": results}, ensure_ascii=False,
                         sort_keys=True, indent=2))
        return 1 if any(row["errors"] for row in results.values()) else 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"module placement: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
