"""Read-only owner/implementation gate; no target-code execution or network.

Explicit ownership contracts fail CI; AST clones are discovery hints only.
Vendor provenance updates remain the responsibility of vendor_sync.py.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

SCHEMA = "implementation-ownership/1"
SKIP = {".git", ".venv", ".test-deps", ".rfp-deps", "__pycache__", "vendor", "tests", "docs", "build", "dist", "reports"}
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def safe_relative(value):
    if (not isinstance(value, str) or not value or value.startswith("/") or
            "\\" in value or any(not p or p in (".", "..") or ":" in p for p in value.split("/"))):
        raise ValueError(f"unsafe relative path or glob: {value!r}")
    return value


def source_path(root, rel):
    path = root / safe_relative(rel)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"path escapes checkout: {rel}")
    return path


def symbols(text, filename):
    for node in ast.walk(ast.parse(text, filename=filename)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name, ("class" if isinstance(node, ast.ClassDef) else "function"), node


def read_contract(path):
    """📜 The ownership record's TOON original, read by the parent's pinned Ironmate json_structure."""
    tools = str(Path(__file__).resolve().parents[1] / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from repo_cli import load_json_structure
    data = load_json_structure().parse_toon(Path(path).read_bytes())
    policies = data.get("policies")
    if data.get("schema") != SCHEMA or not isinstance(policies, list) or not policies:
        raise ValueError("unsupported or empty ownership contract")
    consumers = set()
    for policy in policies:
        consumer = policy.get("consumer")
        if (not isinstance(consumer, str) or
                not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", consumer) or consumer in consumers):
            raise ValueError(f"invalid or duplicate consumer: {consumer!r}")
        consumers.add(consumer)
        if not isinstance(policy.get("owners"), list) or not policy["owners"]:
            raise ValueError(f"missing owner declarations: {consumer}")
        places = set()
        for item in policy["owners"]:
            owner, canonical = item.get("owner"), item.get("source")
            if (not isinstance(owner, str) or
                    not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", owner)):
                raise ValueError("invalid canonical owner")
            safe_relative(canonical)
            if item.get("vendor"):
                safe_relative(item["vendor"])
            if (owner, canonical) in places:
                raise ValueError("duplicate owner/source")
            places.add((owner, canonical))
            for key in ("retired_paths", "retired_symbols", "canonical_symbols"):
                if not isinstance(item.get(key, []), list):
                    raise ValueError(f"invalid {key}")
            for pattern in item.get("retired_paths", []):
                safe_relative(pattern)
            for name in item.get("canonical_symbols", []):
                if not isinstance(name, str) or not name.isidentifier():
                    raise ValueError("invalid canonical symbol")
            for row in item.get("retired_symbols", []):
                if (not isinstance(row, dict) or row.get("kind") not in ("function", "class") or
                        not isinstance(row.get("name"), str) or not row["name"].isidentifier()):
                    raise ValueError("invalid retired symbol")
                safe_relative(row.get("glob"))
    return data


def python_files(root, *, test_patterns=()):
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        excluded = SKIP.intersection(rel.parts[:-1])
        # Reviewed test paths can retire local helpers too. Dependency, vendor
        # and documentation directories remain excluded even inside tests.
        if excluded == {"tests"} and any(fnmatch.fnmatchcase(rel.as_posix(), pattern)
                                         for pattern in test_patterns):
            excluded.clear()
        if path.is_symlink() or excluded:
            continue
        if path.resolve().is_relative_to(root.resolve()):
            yield rel.as_posix(), path


def scan(root, policy):
    if not root.is_dir():
        return [{"kind": "missing-checkout", "path": str(root)}]
    findings, lock = [], None
    for rule in policy["owners"]:
        owner, source, vendor = rule["owner"], rule["source"], rule.get("vendor")
        if vendor:
            if lock is None:
                path = root / "vendor.lock.json"
                if not path.is_file():
                    lock = []
                else:
                    record = json.loads(path.read_text(encoding="utf-8"))
                    if record.get("schema") != "vendor-lock/1" or not isinstance(record.get("files"), list):
                        raise ValueError("invalid vendor-lock/1")
                    lock = record["files"]
            rows = [r for r in lock if r.get("destination") == vendor]
            if len(rows) != 1:
                findings.append({"kind": "missing-or-duplicate-vendor-lock", "owner": owner, "path": vendor})
            else:
                row = rows[0]
                if (row.get("repository") != owner or row.get("source") != source or
                        not isinstance(row.get("commit"), str) or not SHA40.fullmatch(row["commit"]) or
                        not isinstance(row.get("sha256"), str) or not SHA256.fullmatch(row["sha256"])):
                    findings.append({"kind": "wrong-vendor-owner-or-pin", "owner": owner, "path": vendor})
                else:
                    actual = source_path(root, vendor)
                    if not actual.is_file():
                        findings.append({"kind": "missing-canonical-vendor", "owner": owner, "path": vendor})
                    elif hashlib.sha256(actual.read_bytes()).hexdigest() != row["sha256"]:
                        findings.append({"kind": "modified-vendor-bytes", "owner": owner, "path": vendor})
                    else:
                        required = set(rule.get("canonical_symbols", []))
                        got = {name for name, _, _ in symbols(actual.read_text(encoding="utf-8"), vendor)} if required else set()
                        for name in sorted(required - got):
                            findings.append({"kind": "missing-canonical-symbol", "owner": owner, "path": vendor, "symbol": name})
        elif owner != policy["consumer"]:
            findings.append({"kind": "missing-locked-vendor", "owner": owner, "path": source})
        else:
            canonical = source_path(root, source)
            if not canonical.is_file():
                findings.append({"kind": "missing-canonical-source", "owner": owner, "path": source})
            else:
                required = set(rule.get("canonical_symbols", []))
                got = {name for name, _, _ in symbols(canonical.read_text(encoding="utf-8"), source)} if required else set()
                for name in sorted(required - got):
                    findings.append({"kind": "missing-canonical-symbol", "owner": owner, "path": source, "symbol": name})

        for pattern in rule.get("retired_paths", []):
            for candidate in sorted(root.glob(pattern)):
                # A dependency checkout holds its provider's own files, not this consumer's (as in python_files).
                if {".rfp-deps", ".test-deps"}.intersection(candidate.relative_to(root).parts[:-1]):
                    continue
                # A fixed-SHA canonical vendor is allowed even when its basename
                # matches a retired independent implementation pattern.
                if vendor and candidate == source_path(root, vendor):
                    continue
                if candidate.is_file() or candidate.is_symlink():
                    findings.append({"kind": "retired-path", "owner": owner,
                                     "path": candidate.relative_to(root).as_posix()})
        if rule.get("retired_symbols"):
            test_patterns = [r["glob"] for r in rule["retired_symbols"] if r["glob"].startswith("tests/")]
            for rel, path in python_files(root, test_patterns=test_patterns):
                rules = [r for r in rule["retired_symbols"] if fnmatch.fnmatchcase(rel, r["glob"])
                         and (not rel.startswith("tests/") or r["glob"].startswith("tests/"))]
                if not rules:
                    continue
                # Only a unique declared canonical definition is exempt, never
                # the entire provider file or repeated definitions within it.
                canonical_names = (set(rule.get("canonical_symbols", []))
                                   if owner == policy["consumer"] and rel == source else set())
                definitions = list(symbols(path.read_text(encoding="utf-8"), rel))
                counts = defaultdict(int)
                for name, kind, _ in definitions:
                    if name in canonical_names:
                        counts[name, kind] += 1
                for name, kind, node in definitions:
                    if name in canonical_names and counts[name, kind] == 1:
                        continue
                    if any(r["name"] == name and r["kind"] == kind for r in rules):
                        findings.append({"kind": "independent-implementation", "owner": owner,
                                         "path": rel, "line": node.lineno, "symbol": name})
    return sorted(findings, key=lambda f: (f.get("path", ""), f["kind"], f.get("symbol", "")))


def discover(checkouts, provider_source):
    """Delegate candidate discovery to the explicitly selected, trusted xprobe."""
    import runpy

    provider_source = Path(provider_source).resolve(strict=True)
    if not provider_source.is_file() or provider_source.suffix != ".py":
        raise ValueError("expected an explicit xprobe Python source")
    provider = runpy.run_path(str(provider_source))
    return provider["duplicate_python_symbols"](
        [root for _, root in sorted(checkouts.items())],
        exclude_dirs=tuple(sorted(SKIP | {"venv", "node_modules"})),
        include_hidden=True, max_files=5000, max_bytes=1_000_000,
        max_symbols=100000, fingerprint_mode="renamed",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--contract", type=Path,
                        default=Path(__file__).resolve().parents[1] / "docs/implementation-ownership.toon")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--checkout", action="append", default=[], metavar="OWNER/REPO=PATH")
    mode.add_argument("--current-checkout", metavar="OWNER/REPO=PATH",
                      help="check the current CI caller; report not-enrolled for an unregistered repository")
    parser.add_argument("--discover", type=Path, metavar="XPROBE_SOURCE",
                        help="report rename-normalized candidates via a trusted xprobe source; incomplete scans fail")
    args = parser.parse_args(argv)
    try:
        policies = {record["consumer"]: record for record in read_contract(args.contract)["policies"]}
        if args.current_checkout is None and not args.checkout:
            raise ValueError("at least one checkout is required")
        checkouts = {}
        checked = {}
        for entry in ([args.current_checkout] if args.current_checkout is not None else args.checkout):
            name, separator, path = entry.partition("=")
            if (not separator or not path or name in checkouts or
                    not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name)):
                raise ValueError(f"invalid or duplicate checkout: {entry!r}")
            root = Path(path).resolve()
            if name not in policies:
                if args.current_checkout is None:
                    raise ValueError(f"unknown checkout: {entry!r}")
                if not root.is_dir():
                    raise ValueError(f"missing checkout: {root}")
                checked[name] = {"status": "not-enrolled", "findings": []}
                continue
            checkouts[name] = root
        for name, root in sorted(checkouts.items()):
            problems = scan(root, policies[name])
            checked[name] = {"status": "fail" if problems else "pass", "findings": problems}
        out = {"schema": SCHEMA, "checked": checked}
        if args.discover is not None:
            out["candidate_clones"] = discover(checkouts, args.discover)
        print(json.dumps(out, ensure_ascii=False, sort_keys=True, indent=2))
        if args.discover is not None and not out["candidate_clones"]["complete"]:
            return 2
        return 1 if any(row["findings"] for row in checked.values()) else 0
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, UnicodeError, ImportError) as exc:
        print(f"implementation ownership: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
