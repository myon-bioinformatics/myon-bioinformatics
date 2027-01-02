"""📑 Copies across one owner's public repositories (same basename or same bytes), with vendor-lock/1 provenance (read only).

GitHub reads go through the pinned gh_identity (``--identity``): its public listing, Git tree
inventory and contents API, inside one bounded operation. Each repository's locks are checked
with this repository's ``vendor_sync.validate``; a root ``child-heads.json`` with ``subtree_prefix``
(Aoi's subtrees) is provenance too, and so is a root ``docs/guide-demos.jsonl`` (the Portfolio's stored
guide GIFs, pinned to their source revision and Git blob on purpose, so ⏳ lists them but nothing follows them). A copy renamed on the way (same bytes, another basename) is found too,
and every ⏳ stale pin (the upstream's main moved past the locked bytes) is listed by name. The JSON report is written even when the scan is incomplete;
a Markdown summary goes beside it and to ``$GITHUB_STEP_SUMMARY``. Exit 0 only for a complete scan
with no 📎 untracked copy (bytes another repository also holds, with no lock row or subtree) and no
🧊 stuck lock row (its source is gone from the scanned upstream).
"""

import argparse, base64, fnmatch, importlib.util, json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vendor_sync

IGNORE = ("README.md", "LICENSE", "LICENSE.md", "LICENSE.txt", "__init__.py", "conftest.py",
          "pyproject.toml", ".gitignore", ".gitattributes", "requirements.txt", "uv.lock",
          "package.json", "package-lock.json", "index.html", "index.md", "CHANGELOG.md",
          "*.png", "*.webp", "*.jpg", "*.svg", "*.ico", "*-LICENSE", ".github/*", "ci.yml",
          "actionlint.yml", "claude.yml", "pages.yml", "vendor.lock.json",
          # The one-line CLAUDE.md, version pins, and test snapshots of siblings frozen on purpose (AGENTS.md is locked
          # to the parent's template, or a repository's own).
          "CLAUDE.md", ".python-version", "fixtures/repos/sources/*", "tests/fixtures/siblings/*")
# This audit inventories the whole fleet in one bounded operation.
# 2027-01-02: 30 public repositories required 15,778 tree entries, plus
# the owner listing. Keep a finite 20,000-item limit with headroom for growth.
FLEET_MAX_ITEMS = 20_000
LOCK_PATHS = ("vendor.lock.json", "tool/python/vendor.lock.json", "python/vendor.lock.json")
GUIDE_DEMOS = "docs/guide-demos.jsonl"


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
    files = [e for e in inventory["entries"] if e["kind"] == "file"]
    return inventory["commit_sha"], {e["path"]: e["sha"] for e in files}, {e["path"]: e["size"] for e in files if "size" in e}


def _json(ghi, full, ref, path, timeout, what, lines=False):
    """The file's JSON document, or with ``lines`` its JSON Lines records; a bad read fails the repository."""
    meta = ghi.request("GET", f"repos/{full}/contents/{path}?ref={ref}", timeout=timeout)
    if not isinstance(meta, dict) or meta.get("encoding") != "base64" or not isinstance(meta.get("content"), str):
        raise ghi.Error(f"invalid_{what}_response")
    try:
        text = base64.b64decode("".join(meta["content"].split()), validate=True).decode()
        return [json.loads(line) for line in text.splitlines() if line.strip()] if lines else json.loads(text)
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        raise ghi.Error(f"invalid_{what}") from exc


def _guide_demos(ghi, full, ref, paths, timeout):
    """{destination: pinned row} for the Portfolio's stored guide GIFs: ``media/guide-demos/<repository>/NN.gif``."""
    if GUIDE_DEMOS not in paths:
        return {}
    owner, found = full.split("/")[0], {}
    try:
        for record in _json(ghi, full, ref, GUIDE_DEMOS, timeout, "guide_demos", lines=True):
            name, revision = record["repository"], record["revision"]
            for i, stored in enumerate(record.get("stored") or [], 1):
                found[f"media/guide-demos/{name.lower()}/{i:02d}.gif"] = {
                    "repository": f"{owner}/{name}", "source": stored["source"], "commit": revision,
                    "blob_sha": stored["blob_sha"]}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ghi.Error("invalid_guide_demos") from exc
    return found


def _subtrees(ghi, full, ref, paths, timeout):
    """{prefix: child} from a root child-heads.json's ``subtree_prefix``; a bad record fails the repository."""
    if "child-heads.json" not in paths:
        return {}
    record = _json(ghi, full, ref, "child-heads.json", timeout, "child_heads")
    heads = record.get("heads") if isinstance(record, dict) else None
    if not isinstance(heads, dict):
        raise ghi.Error("invalid_child_heads")
    found = {}
    for child, row in heads.items():
        optional = row.get("optional") if isinstance(row, dict) else None
        prefix = optional.get("subtree_prefix") if isinstance(optional, dict) else None
        if prefix is None:
            continue
        if not isinstance(prefix, str) or not prefix or "/" in prefix or prefix in found or child.count("/") != 1:
            raise ghi.Error("invalid_child_heads")
        found[prefix] = child
    return found


def _locks(ghi, full, ref, paths, lock_paths, timeout):
    """Every present lock merged by destination; a bad read or a conflicting destination fails the repository."""
    found, entries, folded = [], {}, {}
    for lp in dict.fromkeys(lock_paths):
        if lp not in paths:
            continue
        try:
            lock = vendor_sync.validate(_json(ghi, full, ref, lp, timeout, "vendor_lock"))
        except (ValueError, TypeError, KeyError) as exc:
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


def collect(ghi, owner, *, ignore=IGNORE, min_repos=2, lock_paths=LOCK_PATHS, timeout=30, min_renamed_bytes=64):
    """Duplicate basenames across the owner's public, non-archived, non-fork repositories.

    ``provenance`` is the lock row (or stored guide GIF) whose destination is the file, or the subtree that mirrors it; a copy
    is ``origin`` when some scanned lock or subtree points to it, ``stale`` when its pin (or mirror) differs
    from the scanned upstream, and ``untracked`` when it has neither but another repository holds the same
    bytes (under any name). Same bytes under different basenames form a ``renamed`` group only when one
    of them is untracked (a locked rename is ordinary vendoring); a file Git reports smaller than
    ``min_renamed_bytes`` never does. ``stuck`` lists lock rows whose source is gone from the scanned upstream.
    Failed repositories are listed in ``errors`` and left out of every count.
    """
    listing = ghi.list_owner_repositories(owner, timeout=timeout)
    errors = [] if listing["complete"] else [{"repository": owner, "detail": "repository_listing_truncated"}]
    scanned, locks, subtrees, copies, blobs, sizes = {}, {}, {}, {}, {}, {}
    for target in listing["repositories"]:
        full = target["full_name"]
        try:
            sha, files, size = _files(ghi, full, target["default_branch"] or "HEAD", timeout)
            found, entries = _locks(ghi, full, sha, files, lock_paths, timeout)
            entries = {**_guide_demos(ghi, full, sha, files, timeout), **entries}
            mirrors = _subtrees(ghi, full, sha, files, timeout)
        except (ghi.Error, ValueError, json.JSONDecodeError) as exc:
            errors.append({"repository": full, "detail": getattr(exc, "code", str(exc))})
            continue
        scanned[full] = {"commit": sha, "files": len(files), "lock_paths": found}
        locks[full], subtrees[full] = entries, mirrors
        for path, blob in files.items():
            blobs[(full, path)] = blob
            if path in size:
                sizes[(full, path)] = size[path]
            base = path.rsplit("/", 1)[-1]
            if any(fnmatch.fnmatchcase(base, p) or fnmatch.fnmatchcase(path, p) for p in ignore):
                continue
            copies.setdefault(base, []).append({"repository": full, "path": path, "blob_sha": blob})
    named = {full.casefold(): full for full in scanned}

    def upstream(repository, source):
        """(scanned repository, source) or None when the upstream was not scanned."""
        full = named.get(repository.casefold())
        return None if full is None else (full, source)

    def mirror(full, path):
        prefix, _, rest = path.partition("/")
        child = subtrees.get(full, {}).get(prefix) if rest else None
        return None if child is None else (child, rest, prefix)

    pointed = {}
    tracked = set()
    for consumer, entries in locks.items():
        for dest, row in entries.items():
            if (consumer, dest) in blobs:
                tracked.add((consumer, dest))
            pointed.setdefault(upstream(row["repository"], row["source"]) or (row["repository"], row["source"]), []).append(consumer)
    for full, path in blobs:
        found = mirror(full, path)
        if found:
            tracked.add((full, path))
            pointed.setdefault(upstream(*found[:2]) or found[:2], []).append(full)
    historical = {}

    def lost(consumer, dest, row):
        source = upstream(row["repository"], row["source"])
        if source is None or source in blobs:
            return False
        # An immutable fixture need not exist on today's default branch. Verify
        # its original bytes; a missing or inaccessible pin is not a success.
        if row.get("ref") != row["commit"]:
            return True
        key = (source[0], row["commit"], source[1])
        if key not in historical:
            try:
                historical[key] = ghi.remote_file(key[0], key[2], key[1], timeout=timeout)
            except (ghi.Error, ValueError) as exc:
                historical[key] = getattr(exc, "code", str(exc))
        proof = historical[key]
        if isinstance(proof, str):
            errors.append({"repository": consumer, "detail": "pinned_source_unverified",
                           "destination": dest, "source": row["source"], "reason": proof})
        elif (proof["commit"], proof["blob_sha"], proof["sha256"], blobs.get((consumer, dest))) != (
                row["commit"], row["blob_sha"], row["sha256"], row["blob_sha"]):
            errors.append({"repository": consumer, "detail": "pinned_source_identity_mismatch",
                           "destination": dest, "source": row["source"]})
        return False

    stuck = [{"repository": consumer, "destination": dest, "source": f"{row['repository']}:{row['source']}"}
             for consumer, entries in sorted(locks.items()) for dest, row in sorted(entries.items())
             if lost(consumer, dest, row)]
    gone = {(s["repository"], s["destination"]) for s in stuck}
    holders = {}
    for rows in copies.values():
        for r in rows:
            holders.setdefault(r["blob_sha"], set()).add(r["repository"])

    def annotate(r):
        row = locks.get(r["repository"], {}).get(r["path"])
        sub = None if row else mirror(r["repository"], r["path"])
        if row:
            r["provenance"] = {"repository": row["repository"], "source": row["source"],
                               "commit": row["commit"], "lock_blob_sha": row["blob_sha"]}
            source, pinned = upstream(row["repository"], row["source"]), row["blob_sha"]
        elif sub:
            r["provenance"] = {"repository": sub[0], "source": sub[1], "subtree": sub[2]}
            source, pinned = upstream(sub[0], sub[1]), r["blob_sha"]
        else:
            r["provenance"], source, pinned = None, None, None
        r["origin"] = (r["repository"], r["path"]) in pointed
        r["consumers"] = sorted(set(pointed.get((r["repository"], r["path"]), [])))
        current = None if source is None else blobs.get(source)
        r["stale"] = None if current is None else current != pinned
        r["matches_lock"] = None if row is None else r["blob_sha"] == row["blob_sha"]
        r["untracked"] = r["provenance"] is None and not r["origin"] and len(holders.get(r["blob_sha"], set()) - {r["repository"]}) > 0

    def group(name, rows, renamed=False):
        distinct = len({r["blob_sha"] for r in rows})
        # 📎 here: untracked, and this group itself shows the other holder (a renamed holder gets its own group)
        shared = [r for r in rows if r["untracked"] and any(
            o["blob_sha"] == r["blob_sha"] and o["repository"] != r["repository"] for o in rows)]
        warnings = [w for w, hit in (
            ("renamed_copy", renamed),
            ("content_differs", distinct > 1),
            ("untracked_copy", bool(shared)),
            ("stuck_source", any((r["repository"], r["path"]) in gone for r in rows)),
            ("stale_pin", any(r["stale"] for r in rows)),
            ("modified_after_lock", any(r["matches_lock"] is False for r in rows))) if hit]
        return {"basename": name, "repositories": len({r["repository"] for r in rows}), "copies": len(rows),
                "distinct_contents": distinct, "identical": distinct == 1, "warnings": warnings, "renamed": renamed,
                "untracked": sorted(f"{r['repository']}:{r['path']}" for r in shared),
                "files": sorted(rows, key=lambda r: (r["repository"], r["path"]))}

    for rows in copies.values():
        for r in rows:
            annotate(r)
    seen = {(r["repository"], r["path"]) for rows in copies.values() for r in rows}
    pins = [r for rows in copies.values() for r in rows if r["provenance"]]
    # Ignore patterns scope duplicate groups, not the inventory of tracked stale files.
    for consumer, dest in tracked - seen:
        pins.append({"repository": consumer, "path": dest, "blob_sha": blobs[(consumer, dest)]})
        annotate(pins[-1])
    stale = [{"repository": r["repository"], "path": r["path"], "provenance": r["provenance"]}
             for r in sorted(pins, key=lambda r: (r["repository"], r["path"])) if r["stale"]]
    groups = [group(base, rows) for base, rows in sorted(copies.items())
              if len({r["repository"] for r in rows}) >= min_repos]
    by_bytes = {}
    for rows in copies.values():
        for r in rows:
            by_bytes.setdefault(r["blob_sha"], []).append(r)
    for rows in by_bytes.values():                      # 🔀 one content under several basenames
        names = sorted({r["path"].rsplit("/", 1)[-1] for r in rows})
        if (len(names) > 1 and len({r["repository"] for r in rows}) >= min_repos and any(r["untracked"] for r in rows)
                and all(sizes.get((r["repository"], r["path"]), min_renamed_bytes) >= min_renamed_bytes for r in rows)):
            groups.append(group(" ≡ ".join(names), rows, renamed=True))
    groups.sort(key=lambda g: (-g["repositories"], g["basename"]))
    every = list({(r["repository"], r["path"]): r for g in groups for r in g["files"]}.values())
    return {"schema": "duplicate-files/1", "owner": owner, "scanned": scanned, "errors": errors,
            "complete": not errors, "ignore": list(ignore), "groups": groups, "stuck": stuck, "stale": stale,
            "counts": {"groups": len(groups), "copies": len(every),
                       "null_provenance": sum(r["provenance"] is None for r in every),
                       "null_provenance_non_origin": sum(r["provenance"] is None and not r["origin"] for r in every),
                       "subtree": sum(bool(r["provenance"] and "subtree" in r["provenance"]) for r in every),
                       "untracked_copies": sum(r["untracked"] for r in every),
                       "stuck": len(stuck),
                       "stale": len(stale),
                       "renamed_groups": sum(g["renamed"] for g in groups),
                       "groups_with_warnings": sum(bool(g["warnings"]) for g in groups)}}


def render_markdown(report, top=30):
    c = report["counts"]
    lines = [f"### 📑 Duplicate files ({report['owner']}): {len(report['scanned'])} repositories", "",
             f"groups {c['groups']}, copies {c['copies']}, 📎 untracked copies {c['untracked_copies']}, "
             f"🧊 stuck lock rows {c['stuck']}, ⏳ stale pins {c['stale']}, 🌳 subtree mirrors {c['subtree']}, "
             f"null provenance {c['null_provenance']} (non-origin {c['null_provenance_non_origin']}), "
             f"groups with warnings {c['groups_with_warnings']}", ""]
    if report["errors"]:
        lines += [f"**INCOMPLETE: {len(report['errors'])} failed. Counts cover complete repositories only; "
                  "no duplicates or stale pins here is not an all-repository result.**", "",
                  "errors: " + ", ".join(f"{e['repository']} ({e['detail']})" for e in report["errors"]), ""]
    for row in report["stuck"][:max(0, top)]:
        lines.append(f"- 🧊 {row['repository']} `{row['destination']}` ← {row['source']} (gone from upstream main)")
    for group in report["groups"]:
        untracked = group["untracked"]
        if untracked:
            lines.append(f"- 📎{'🔀' if group.get('renamed') else ''} {group['basename']}: " + ", ".join(f"`{x}`" for x in untracked))
    stale = report["stale"]
    for f in stale[:max(0, top)]:
        p = f["provenance"]
        lines.append(f"- ⏳ {f['repository']} `{f['path']}` ← {p['repository']}:{p['source']}"
                     + (f" (locked {p['commit'][:7]})" if "commit" in p else f" (🌳 {p['subtree']})"))
    if len(stale) > max(0, top):
        lines.append(f"- ⏳ … {len(stale) - max(0, top)} more in the JSON report")
    if lines[-1] != "":
        lines.append("")
    lines += ["| basename | repos | versions | untracked | stale | origin | warnings |", "|---|---|---|---|---|---|---|"]
    for group in report["groups"][:max(0, top)]:
        origin = ", ".join(sorted({f["repository"].split("/", 1)[1] for f in group["files"] if f["origin"]}))
        cells = [group["basename"], group["repositories"], group["distinct_contents"],
                 len(group["untracked"]), sum(bool(f["stale"]) for f in group["files"]),
                 origin, " ".join(group["warnings"])]
        lines.append("| " + " | ".join(str(x).replace("|", "\\|") for x in cells) + " |")
    return "\n".join(lines) + "\n"


def run(identity, output, summary=None, owner="myon-bioinformatics", timeout=900):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ghi = load_identity(identity)
    try:
        with ghi.operation(max_items=FLEET_MAX_ITEMS, timeout=timeout):
            report = collect(ghi, owner, timeout=timeout)
    except (ghi.Error, ValueError, OSError) as exc:
        # The whole scan failed (listing, budget): the report says so instead of counting nothing as clean.
        report = {"schema": "duplicate-files/1", "owner": owner, "scanned": {}, "groups": [], "stuck": [], "stale": [],
                  "complete": False, "errors": [{"repository": owner, "detail": getattr(exc, "code", str(exc))}],
                  "ignore": list(IGNORE),
                  "counts": dict.fromkeys(("groups", "copies", "null_provenance", "null_provenance_non_origin", "subtree",
                                           "untracked_copies", "stuck", "stale", "groups_with_warnings"), 0)}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(report)
    output.with_suffix(".md").write_text(markdown, encoding="utf-8")
    # Red until every copy is tracked (a lock row or a subtree) and every lock row still has its source.
    failed = not report["complete"] or bool(report["counts"]["untracked_copies"] or report["counts"]["stuck"])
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
