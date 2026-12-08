"""📑 Same basename across one owner's public repositories, with vendor-lock/1 provenance (read only).

GitHub reads go through the pinned gh_identity (``--identity``): its public listing, Git tree
inventory and contents API, inside one bounded operation. Each repository's locks are checked
with this repository's ``vendor_sync.validate``. The JSON report is written even when the scan
is incomplete; a Markdown summary goes beside it and to ``$GITHUB_STEP_SUMMARY``. Exit 0 only
for a complete scan.
"""

import argparse, base64, fnmatch, importlib.util, json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vendor_sync

IGNORE = ("README.md", "LICENSE", "LICENSE.md", "LICENSE.txt", "__init__.py", "conftest.py",
          "pyproject.toml", ".gitignore", ".gitattributes", "requirements.txt", "uv.lock",
          "package.json", "package-lock.json", "index.html", "index.md", "CHANGELOG.md",
          "*.png", "*.webp", "*.jpg", "*.svg", "*.ico", "*-LICENSE", ".github/*", "ci.yml",
          "actionlint.yml", "claude.yml", "pages.yml", "vendor.lock.json")
LOCK_PATHS = ("vendor.lock.json", "tool/python/vendor.lock.json", "python/vendor.lock.json")


def load_identity(path):
    spec = importlib.util.spec_from_file_location("gh_identity", Path(path).resolve())
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _files(ghi, full, branch, timeout):
    """Regular files of a complete Git tree inventory: (commit, {path: blob sha})."""
    inventory = ghi.tree(full, branch, depth=None, bulk=True, timeout=timeout)
    if not inventory["complete"] or inventory["truncated"]:
        raise ghi.Error("truncated_tree")
    return inventory["commit_sha"], {e["path"]: e["sha"] for e in inventory["entries"] if e["kind"] == "file"}


def _locks(ghi, full, ref, paths, lock_paths, timeout):
    """Every present lock merged by destination; a bad read or a conflicting destination fails the repository."""
    found, entries, folded = [], {}, {}
    for lp in dict.fromkeys(lock_paths):
        if lp not in paths:
            continue
        meta = ghi.request("GET", f"repos/{full}/contents/{lp}?ref={ref}", timeout=timeout)
        if not isinstance(meta, dict) or meta.get("encoding") != "base64" or not isinstance(meta.get("content"), str):
            raise ghi.Error("invalid_vendor_lock_response")
        try:
            lock = vendor_sync.validate(json.loads(base64.b64decode("".join(meta["content"].split()), validate=True)))
        except (ValueError, TypeError, KeyError, UnicodeDecodeError) as exc:
            raise ghi.Error("invalid_vendor_lock") from exc
        for entry in lock["files"]:
            dest = entry["destination"]
            key = dest.casefold()
            if key in folded and (folded[key] != dest or entries[dest] != entry):
                raise ghi.Error("conflicting_vendor_lock")
            folded[key] = dest
            entries[dest] = entry
        found.append(lp)
    return found, entries


def collect(ghi, owner, *, ignore=IGNORE, min_repos=2, lock_paths=LOCK_PATHS, timeout=30):
    """Duplicate basenames across the owner's public, non-archived, non-fork repositories.

    ``provenance`` is the lock row whose destination is the file; a copy is ``origin`` when some
    scanned lock points to it, and ``stale`` when its pinned blob differs from the scanned upstream.
    Failed repositories are listed in ``errors`` and left out of every count.
    """
    listing = ghi.list_owner_repositories(owner, timeout=timeout)
    errors = [] if listing["complete"] else [{"repository": owner, "detail": "repository_listing_truncated"}]
    scanned, locks, copies = {}, {}, {}
    for target in listing["repositories"]:
        full = target["full_name"]
        try:
            sha, files = _files(ghi, full, target["default_branch"] or "HEAD", timeout)
            found, entries = _locks(ghi, full, sha, files, lock_paths, timeout)
        except (ghi.Error, ValueError, json.JSONDecodeError) as exc:
            errors.append({"repository": full, "detail": getattr(exc, "code", str(exc))})
            continue
        scanned[full] = {"commit": sha, "files": len(files), "lock_paths": found}
        locks[full] = entries
        for path, blob in files.items():
            base = path.rsplit("/", 1)[-1]
            if any(fnmatch.fnmatchcase(base, p) or fnmatch.fnmatchcase(path, p) for p in ignore):
                continue
            copies.setdefault(base, []).append({"repository": full, "path": path, "blob_sha": blob})
    blobs = {(r["repository"], r["path"]): r["blob_sha"] for rows in copies.values() for r in rows}
    pointed = {}
    for consumer, entries in locks.items():
        for row in entries.values():
            pointed.setdefault((row["repository"], row["source"]), []).append(consumer)
    groups = []
    for base, rows in sorted(copies.items()):
        repos_in = {r["repository"] for r in rows}
        if len(repos_in) < min_repos:
            continue
        for r in rows:
            row = locks.get(r["repository"], {}).get(r["path"])
            r["provenance"] = None if row is None else {"repository": row["repository"], "source": row["source"],
                                                        "commit": row["commit"], "lock_blob_sha": row["blob_sha"]}
            r["origin"] = (r["repository"], r["path"]) in pointed
            r["consumers"] = sorted(pointed.get((r["repository"], r["path"]), []))
            current = None if row is None else blobs.get((row["repository"], row["source"]))
            r["stale"] = None if current is None else current != row["blob_sha"]
            r["matches_lock"] = None if row is None else r["blob_sha"] == row["blob_sha"]
        distinct = len({r["blob_sha"] for r in rows})
        warnings = [name for name, hit in (
            ("content_differs", distinct > 1),
            ("unknown_provenance", any(r["provenance"] is None and not r["origin"] for r in rows)),
            ("stale_pin", any(r["stale"] for r in rows)),
            ("modified_after_lock", any(r["matches_lock"] is False for r in rows))) if hit]
        groups.append({"basename": base, "repositories": len(repos_in), "copies": len(rows),
                       "distinct_contents": distinct, "identical": distinct == 1, "warnings": warnings,
                       "files": sorted(rows, key=lambda r: (r["repository"], r["path"]))})
    groups.sort(key=lambda g: (-g["repositories"], g["basename"]))
    every = [r for g in groups for r in g["files"]]
    return {"schema": "duplicate-files/1", "owner": owner, "scanned": scanned, "errors": errors,
            "complete": not errors, "ignore": list(ignore), "groups": groups,
            "counts": {"groups": len(groups), "copies": len(every),
                       "null_provenance": sum(r["provenance"] is None for r in every),
                       "null_provenance_non_origin": sum(r["provenance"] is None and not r["origin"] for r in every),
                       "stale": sum(bool(r["stale"]) for r in every),
                       "groups_with_warnings": sum(bool(g["warnings"]) for g in groups)}}


def render_markdown(report, top=30):
    c = report["counts"]
    lines = [f"### 📑 Duplicate files ({report['owner']}): {len(report['scanned'])} repositories", "",
             f"groups {c['groups']}, copies {c['copies']}, null provenance {c['null_provenance']} "
             f"(non-origin {c['null_provenance_non_origin']}), stale pins {c['stale']}, "
             f"groups with warnings {c['groups_with_warnings']}", ""]
    if report["errors"]:
        lines += [f"**INCOMPLETE: {len(report['errors'])} failed. Counts cover complete repositories only; "
                  "no duplicates or stale pins here is not an all-repository result.**", "",
                  "errors: " + ", ".join(f"{e['repository']} ({e['detail']})" for e in report["errors"]), ""]
    lines += ["| basename | repos | versions | null provenance | stale | origin | warnings |", "|---|---|---|---|---|---|---|"]
    for group in report["groups"][:max(0, top)]:
        origin = ", ".join(sorted({f["repository"].split("/", 1)[1] for f in group["files"] if f["origin"]}))
        cells = [group["basename"], group["repositories"], group["distinct_contents"],
                 sum(f["provenance"] is None for f in group["files"]), sum(bool(f["stale"]) for f in group["files"]),
                 origin, " ".join(group["warnings"])]
        lines.append("| " + " | ".join(str(x).replace("|", "\\|") for x in cells) + " |")
    return "\n".join(lines) + "\n"


def run(identity, output, summary=None, owner="myon-bioinformatics", timeout=900):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ghi = load_identity(identity)
    try:
        with ghi.operation(timeout=timeout):
            report = collect(ghi, owner, timeout=timeout)
    except (ghi.Error, ValueError, OSError) as exc:
        # The whole scan failed (listing, budget): the report says so instead of counting nothing as clean.
        report = {"schema": "duplicate-files/1", "owner": owner, "scanned": {}, "groups": [], "complete": False,
                  "errors": [{"repository": owner, "detail": getattr(exc, "code", str(exc))}], "ignore": list(IGNORE),
                  "counts": dict.fromkeys(("groups", "copies", "null_provenance", "null_provenance_non_origin",
                                           "stale", "groups_with_warnings"), 0)}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(report)
    output.with_suffix(".md").write_text(markdown, encoding="utf-8")
    failed = not report["complete"]
    if summary:
        try:
            with Path(summary).open("a", encoding="utf-8") as destination:
                destination.write(markdown + "\n")
        except OSError as exc:
            print(f"Unable to write GITHUB_STEP_SUMMARY: {exc}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--identity", required=True, help="pinned gh_identity.py used for the GitHub reads")
    parser.add_argument("--output", default="reports/duplicate-files.json", help="report JSON; Markdown is written beside it (default: %(default)s)")
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY"), help="Markdown step summary file (default: $GITHUB_STEP_SUMMARY)")
    parser.add_argument("--owner", default="myon-bioinformatics", help="GitHub user or organization (default: %(default)s)")
    parser.add_argument("--timeout", type=int, default=900, help="whole-scan budget in seconds (default: %(default)s)")
    ns = parser.parse_args(argv)
    if ns.timeout <= 0:
        parser.error("--timeout must be greater than zero")
    return run(ns.identity, ns.output, ns.summary, ns.owner, ns.timeout)


if __name__ == "__main__":
    sys.exit(main())
