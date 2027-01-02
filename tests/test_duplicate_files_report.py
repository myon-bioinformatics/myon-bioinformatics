"""Offline regressions for the duplicate-files scan: provenance, completeness and the scheduled job."""

import base64, hashlib, json
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/vendor-lock-reconciliation.yml"
IDENTITY = ROOT / "vendor/gh_identity.py"

import duplicate_files_report as dup
g = dup.load_identity(IDENTITY)

UP_OLD, UP_NEW, OTHER = b"v1\n", b"v2\n", b"other\n"
CU, CC, CD = "a" * 40, "c" * 40, "d" * 40
OLD = "1" * 40


def lock(files):
    data = json.dumps({"schema": "vendor-lock/1", "files": files}).encode()
    return {"encoding": "base64", "content": base64.b64encode(data).decode()}


def entry(dest, data, source="tool.py", repository="me/up", commit=OLD):
    return {"repository": repository, "ref": commit, "commit": commit, "source": source, "destination": dest,
            "blob_sha": g.git_blob_sha(data), "sha256": hashlib.sha256(data).hexdigest()}


def blob(path, data):
    return {"path": path, "mode": "100644", "type": "blob", "sha": g.git_blob_sha(data)}


def inventory(files, *, truncated=False):
    # A recursive Git tree lists every ancestor directory as well as the files.
    directories = {"/".join(f["path"].split("/")[:i]) for f in files for i in range(1, f["path"].count("/") + 1)}
    return {"sha": "f" * 40, "truncated": truncated, "tree": [
        {"path": p, "mode": "040000", "type": "tree", "sha": "e" * 40} for p in sorted(directories)] + files}


LISTING = {"complete": True, "repositories": [
    {"full_name": "me/up", "default_branch": "main"},
    {"full_name": "me/consumer", "default_branch": "main"},
    {"full_name": "me/drifted", "default_branch": "dev"}]}
TREES = {
    CU: [blob("tool.py", UP_NEW), blob("README.md", b"r"), blob("LICENSE", b"l")],
    CC: [blob("vendor/tool.py", UP_OLD), blob("README.md", b"r"), blob("vendor.lock.json", b"x"), blob("only.py", b"o")],
    CD: [blob("scripts/tool.py", OTHER), blob("README.md", b"r2")],
}
NAMES = {CU: "me/up", CC: "me/consumer", CD: "me/drifted"}


def fake(method, path, **kw):
    assert method == "GET"
    table = {"repos/me/up/commits/main": {"sha": CU, "commit": {"tree": {"sha": "f" * 40}}},
             "repos/me/consumer/commits/main": {"sha": CC, "commit": {"tree": {"sha": "f" * 40}}},
             "repos/me/drifted/commits/dev": {"sha": CD, "commit": {"tree": {"sha": "f" * 40}}},
             f"repos/me/consumer/contents/vendor.lock.json?ref={CC}": lock([entry("vendor/tool.py", UP_OLD)])}
    for commit, rows in TREES.items():
        table[f"repos/{NAMES[commit]}/git/trees/" + "f" * 40 + "?recursive=1"] = inventory(rows)
    if path in table:
        return table[path]
    raise g.Error("not_found_or_inaccessible")


def scan(transport=fake, listing=LISTING, **kw):
    with patch.object(g, "list_owner_repositories", return_value=listing), patch.object(g, "request", side_effect=transport):
        with g.operation(timeout=30):
            return dup.collect(g, "me", **kw)


def test_groups_provenance_origin_and_stale():
    out = scan()
    assert set(out["scanned"]) == {"me/up", "me/consumer", "me/drifted"} and out["complete"] is True
    assert [x["basename"] for x in out["groups"]] == ["tool.py"]           # README.md / LICENSE ignored, only.py single
    group = out["groups"][0]
    assert group["repositories"] == 3 and group["distinct_contents"] == 3 and not group["identical"]
    assert set(group["warnings"]) == {"content_differs", "stale_pin"}   # a namesake with other bytes is no copy
    files = {f["repository"]: f for f in group["files"]}
    up, consumer, drifted = files["me/up"], files["me/consumer"], files["me/drifted"]
    assert consumer["provenance"] == {"repository": "me/up", "source": "tool.py", "commit": OLD,
                                      "lock_blob_sha": g.git_blob_sha(UP_OLD)}
    assert consumer["stale"] is True and consumer["matches_lock"] is True
    assert up["origin"] is True and up["consumers"] == ["me/consumer"] and up["provenance"] is None
    assert drifted["provenance"] is None and drifted["origin"] is False and drifted["stale"] is None
    assert not any(f["untracked"] for f in group["files"]) and out["stuck"] == []
    c = out["counts"]
    assert c["null_provenance"] == 2 and c["null_provenance_non_origin"] == 1 and c["stale"] == 1
    assert c["untracked_copies"] == c["stuck"] == c["subtree"] == 0


def test_ignore_and_identical_copies():
    assert [x["basename"] for x in scan(ignore=("tool.py",))["groups"]] == ["README.md"]
    with patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_NEW)]}):
        group = next(x for x in scan()["groups"] if x["basename"] == "tool.py")
    assert "content_differs" in group["warnings"]                          # the consumer's pinned copy still differs
    with patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_NEW)], CC: [blob("README.md", b"r")]}):
        group = scan()["groups"][0]
    assert group["identical"] is True and "content_differs" not in group["warnings"]


@pytest.mark.parametrize("failure", ["truncated", "tree_failure", "lock_failure", "missing_flag"])
def test_failed_repository_is_reported_and_left_out(failure):
    def transport(method, path, **kw):
        if path == "repos/me/consumer/git/trees/" + "f" * 40 + "?recursive=1":
            if failure == "tree_failure":
                raise g.Error("http_403")
            result = fake(method, path, **kw)
            if failure == "truncated":
                result["truncated"] = True
            elif failure == "missing_flag":
                result.pop("truncated")
            return result
        if failure == "lock_failure" and "/contents/" in path:
            raise g.Error("http_403")
        if failure == "truncated" and "/contents/" in path:
            pytest.fail("must exclude a truncated tree before reading locks")
        return fake(method, path, **kw)
    report = scan(transport)
    assert report["complete"] is False and set(report["scanned"]) == {"me/up", "me/drifted"}
    assert report["counts"]["copies"] == 2
    assert not any(f["origin"] for group in report["groups"] for f in group["files"])
    expected = {"truncated": "truncated_tree", "missing_flag": "invalid_tree_response"}.get(failure, "http_403")
    assert report["errors"] == [{"repository": "me/consumer", "detail": expected}]
    assert "INCOMPLETE: 1 failed" in dup.render_markdown(report)


def test_truncated_listing_is_incomplete():
    report = scan(listing={**LISTING, "complete": False})
    assert report["complete"] is False and report["errors"] == [{"repository": "me", "detail": "repository_listing_truncated"}]


@pytest.mark.parametrize("placement", dup.LOCK_PATHS)
def test_every_supported_lock_placement_provides_provenance(placement):
    trees = [b for b in TREES[CC] if b["path"] != "vendor.lock.json"] + [blob(placement, b"lock bytes")]
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/{placement}?ref={CC}":
            return lock([entry("vendor/tool.py", UP_OLD)])
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: trees}):
        result = scan(transport)
    row = next(f for f in result["groups"][0]["files"] if f["repository"] == "me/consumer")
    assert result["complete"] is True and result["scanned"]["me/consumer"]["lock_paths"] == [placement]
    assert row["provenance"]["commit"] == OLD and row["matches_lock"] is True and row["stale"] is True


def test_multiple_locks_merge_distinct_destinations_and_line_wrapped_base64():
    trees_up = TREES[CU] + [blob("extra.py", UP_NEW)]
    trees_consumer = TREES[CC] + [blob("python/vendor.lock.json", b"p"), blob("tool/python/vendor.lock.json", b"t"),
                                  blob("vendor/extra.py", UP_OLD)]
    locks = {"vendor.lock.json": [entry("vendor/tool.py", UP_OLD)],
             "tool/python/vendor.lock.json": [entry("vendor/extra.py", UP_OLD, source="extra.py")],
             "python/vendor.lock.json": [entry("vendor/tool.py", UP_OLD)]}
    def transport(method, path, **kw):
        for placement, entries in locks.items():
            if path == f"repos/me/consumer/contents/{placement}?ref={CC}":
                encoded = lock(entries)["content"]
                return {"encoding": "base64", "content": "\n".join(encoded[i:i + 60] for i in range(0, len(encoded), 60))}
        return fake(method, path, **kw)
    with patch.dict(TREES, {CU: trees_up, CC: trees_consumer}):
        result = scan(transport)
    assert result["complete"] is True and result["scanned"]["me/consumer"]["lock_paths"] == list(locks)
    rows = {grp["basename"]: grp for grp in result["groups"]}
    for name in ("tool.py", "extra.py"):
        found = next(f for f in rows[name]["files"] if f["repository"] == "me/consumer")
        assert found["provenance"]["source"] == name and found["stale"] is True and found["matches_lock"] is True


@pytest.mark.parametrize("failure,expected", [
    ("conflicting_sha", "conflicting_vendor_lock"),
    ("conflicting_case", "conflicting_vendor_lock"),
    ("fetch_failure", "http_403"),
    ("invalid_response", "invalid_vendor_lock_response"),
    ("malformed_lock", "invalid_vendor_lock"),
    ("short_commit", "invalid_vendor_lock"),       # the parent's vendor_sync.validate rejects what a loose reader would not
])
def test_lock_conflicts_and_failed_reads_exclude_the_repository(failure, expected):
    trees = TREES[CC] + [blob("python/vendor.lock.json", b"lock")]
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/vendor.lock.json?ref={CC}":
            return lock([entry("vendor/tool.py", UP_OLD)])
        if path == f"repos/me/consumer/contents/python/vendor.lock.json?ref={CC}":
            if failure == "fetch_failure":
                raise g.Error("http_403")
            if failure == "invalid_response":
                return {"encoding": "none"}
            if failure == "malformed_lock":
                return {"encoding": "base64", "content": "not-base64"}
            if failure == "conflicting_case":
                return lock([entry("VENDOR/tool.py", UP_NEW)])
            if failure == "short_commit":
                return lock([{**entry("vendor/tool.py", UP_OLD), "commit": "abc1234"}])
            return lock([entry("vendor/tool.py", UP_NEW)])
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: trees}):
        result = scan(transport)
    assert result["complete"] is False and result["errors"] == [{"repository": "me/consumer", "detail": expected}]
    assert all(f["repository"] != "me/consumer" for group in result["groups"] for f in group["files"])


def test_modified_copy_is_reported_beside_its_provenance():
    trees = [b for b in TREES[CC] if b["path"] != "vendor.lock.json"] + [blob("python/vendor.lock.json", b"lock")]
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/python/vendor.lock.json?ref={CC}":
            return lock([entry("vendor/tool.py", UP_NEW)])
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: trees}):
        group = next(grp for grp in scan(transport)["groups"] if grp["basename"] == "tool.py")
    row = next(f for f in group["files"] if f["repository"] == "me/consumer")
    assert row["provenance"]["lock_blob_sha"] == g.git_blob_sha(UP_NEW)
    assert row["matches_lock"] is False and row["stale"] is False
    assert "modified_after_lock" in group["warnings"]


def test_untracked_copy_is_identical_bytes_with_no_lock_row_or_origin():
    # 📎 drifted holds the upstream's current bytes with no lock row: a copy nobody tracks (both sides flagged)
    with patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_NEW)]}):
        report = scan()
    files = {f["repository"]: f for f in report["groups"][0]["files"]}
    assert files["me/drifted"]["untracked"] is True
    assert files["me/up"]["untracked"] is False                     # the upstream is origin: the consumer's lock points at it
    assert files["me/consumer"]["untracked"] is False               # locked, even though stale
    assert "untracked_copy" in report["groups"][0]["warnings"] and report["counts"]["untracked_copies"] == 1
    md = dup.render_markdown(report)
    assert "- 📎 tool.py: `me/drifted:scripts/tool.py`" in md
    # two unlocked repositories with the same bytes, and nobody pointing at either: both are untracked
    with patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_OLD)], CC: [blob("tool.py", UP_OLD)]}):
        files = scan()["groups"][0]["files"]
    assert {f["repository"]: f["untracked"] for f in files} == {"me/consumer": True, "me/drifted": True, "me/up": False}


def test_renamed_copy_is_found_by_its_bytes():
    # 🔀 drifted holds the upstream's bytes under another name, with no lock row: untracked, grouped by content
    with patch.dict(TREES, {CD: [blob("scripts/renamed.py", UP_NEW)]}):
        report = scan()
    renamed = [g_ for g_ in report["groups"] if g_["renamed"]]
    assert [g_["basename"] for g_ in renamed] == ["renamed.py ≡ tool.py"]
    files = {f["repository"]: f for f in renamed[0]["files"]}
    assert set(files) == {"me/up", "me/drifted"}                    # the consumer's older bytes are not this content
    assert files["me/drifted"]["untracked"] is True and files["me/up"]["untracked"] is False
    assert {"renamed_copy", "untracked_copy"} <= set(renamed[0]["warnings"])
    c = report["counts"]
    assert c["renamed_groups"] == 1 and c["untracked_copies"] == 1
    assert c["copies"] == 3                                          # up:tool.py is in both groupings, counted once
    assert "- 📎🔀 renamed.py ≡ tool.py: `me/drifted:scripts/renamed.py`" in dup.render_markdown(report)
    # a renamed copy with a lock row is ordinary vendoring, and a tiny file is no copy at all
    def renamed_lock(method, path, **kw):
        if path == f"repos/me/consumer/contents/vendor.lock.json?ref={CC}":
            return lock([entry("vendor/renamed.py", UP_NEW)])
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: [blob("vendor/renamed.py", UP_NEW), blob("vendor.lock.json", b"x")]}):
        assert not any(g_["renamed"] for g_ in scan(renamed_lock)["groups"])
    with patch.dict(TREES, {CD: [{**blob("scripts/renamed.py", UP_NEW), "size": 3}]}):
        assert not any(g_["renamed"] for g_ in scan()["groups"])


def test_stored_guide_gifs_are_pinned_provenance():
    # 🎞 the Portfolio stores a guide GIF pinned to its source blob (docs/guide-demos.jsonl): tracked, never followed
    gif = b"GIF89a" + b"x" * 80
    records = [{"repository": "drifted", "revision": OLD, "count": 1,
                "stored": [{"source": "docs/evidence/browser.gif", "blob_sha": g.git_blob_sha(gif), "bytes": 86}]},
               {"repository": "up", "revision": OLD, "count": 2, "source_prefix": "a/", "published_prefix": "b/"}]
    data = "\n".join(json.dumps(r) for r in records).encode()
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/docs/guide-demos.jsonl?ref={CC}":
            return {"encoding": "base64", "content": base64.b64encode(data).decode()}
        return fake(method, path, **kw)
    trees = {CC: TREES[CC] + [blob("docs/guide-demos.jsonl", b"j"), blob("media/guide-demos/drifted/01.gif", gif)],
             CD: [blob("docs/evidence/browser.gif", gif)]}
    with patch.dict(TREES, trees):
        report = scan(transport)
    assert not any(g_["renamed"] for g_ in report["groups"]) and report["counts"]["untracked_copies"] == 0
    assert [s["path"] for s in report["stale"]] == ["vendor/tool.py"]     # only the older tool.py lags; the GIF is current
    with patch.dict(TREES, {**trees, CD: [blob("docs/evidence/browser.gif", gif + b"!")]}):  # the source GIF moved on
        assert "media/guide-demos/drifted/01.gif` ← me/drifted:docs/evidence/browser.gif" in dup.render_markdown(scan(transport))
    with patch.dict(TREES, trees):                                                         # a bad registry fails the repository
        broken = scan(lambda m, path, **kw: lock([]) if "guide-demos.jsonl" in path else transport(m, path, **kw))
    assert {"repository": "me/consumer", "detail": "invalid_guide_demos"} in broken["errors"]


def test_stale_renamed_pin_is_reported_without_a_duplicate_group():
    dest = "vendor/unique_name.py"

    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/vendor.lock.json?ref={CC}":
            return lock([entry(dest, UP_OLD)])
        return fake(method, path, **kw)

    with patch.dict(TREES, {CC: [blob(dest, UP_OLD), blob("vendor.lock.json", b"x")], CD: []}):
        report = scan(transport)
    assert report["complete"] and report["groups"] == []
    assert report["counts"]["copies"] == report["counts"]["untracked_copies"] == 0
    assert report["counts"]["stale"] == 1
    row, = report["stale"]
    assert (row["repository"], row["path"], row["provenance"]["source"]) == ("me/consumer", dest, "tool.py")
    assert f"- ⏳ me/consumer `{dest}` ← me/up:tool.py (locked {OLD[:7]})" in dup.render_markdown(report)
    assert "1 more in the JSON report" in dup.render_markdown(report, top=0)


def test_ignored_subtree_mirror_is_reported_without_a_duplicate_group():
    dest = "drifted/README.md"
    trees = {CU: [], CC: [blob("child-heads.json", b"h"), blob(dest, UP_OLD)],
             CD: [blob("README.md", UP_NEW)]}
    record = {"me/drifted": {"repository_id": 1, "optional": {"subtree_prefix": "drifted"}}}

    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/child-heads.json?ref={CC}":
            return heads(record)
        return fake(method, path, **kw)

    with patch.dict(TREES, trees):
        report = scan(transport)
    assert report["complete"] and report["groups"] == []
    assert report["counts"]["copies"] == report["counts"]["untracked_copies"] == 0
    assert report["counts"]["stale"] == 1
    assert report["stale"] == [{
        "repository": "me/consumer", "path": dest,
        "provenance": {"repository": "me/drifted", "source": "README.md", "subtree": "drifted"},
    }]
    assert f"- ⏳ me/consumer `{dest}` ← me/drifted:README.md (🌳 drifted)" in dup.render_markdown(report)


def test_stale_pins_are_listed_by_name():
    md = dup.render_markdown(scan())
    assert f"- ⏳ me/consumer `vendor/tool.py` ← me/up:tool.py (locked {OLD[:7]})" in md
    assert "more in the JSON report" in dup.render_markdown(scan(), top=0)


def test_lock_row_whose_source_left_the_upstream_is_stuck():
    # 🧊 the upstream moved tool.py away: the consumer's row has nothing to follow
    def following(method, path, **kw):
        if path == f"repos/me/consumer/contents/vendor.lock.json?ref={CC}":
            return lock([{**entry("vendor/tool.py", UP_OLD), "ref": "main"}])
        return fake(method, path, **kw)
    with patch.dict(TREES, {CU: [blob("lib/tool.py", UP_NEW), blob("README.md", b"r")]}):
        report = scan(following)
    assert report["stuck"] == [{"repository": "me/consumer", "destination": "vendor/tool.py", "source": "me/up:tool.py"}]
    group = report["groups"][0]
    assert "stuck_source" in group["warnings"] and report["counts"]["stuck"] == 1
    consumer = next(f for f in group["files"] if f["repository"] == "me/consumer")
    assert consumer["stale"] is None and not consumer["untracked"]
    assert "- 🧊 me/consumer `vendor/tool.py` ← me/up:tool.py" in dup.render_markdown(report)
    # an upstream outside the scan (someone else's repository) is never reported stuck
    def foreign(method, path, **kw):
        if path == f"repos/me/consumer/contents/vendor.lock.json?ref={CC}":
            return lock([entry("vendor/tool.py", UP_OLD, repository="other/up")])
        return fake(method, path, **kw)
    assert scan(foreign)["stuck"] == []


@pytest.mark.parametrize("historical_state", ["verified", "unavailable", "wrong_hash", "modified_copy"])
def test_removed_main_path_with_immutable_fixture(historical_state):
    dest = "vendor/tool.py"
    pinned = entry(dest, UP_OLD)
    proof = {"commit": OLD, "blob_sha": pinned["blob_sha"], "sha256": pinned["sha256"]}
    if historical_state == "wrong_hash":
        proof["sha256"] = hashlib.sha256(OTHER).hexdigest()
    source_error = g.Error("http_403") if historical_state == "unavailable" else None
    consumer_tree = TREES[CC]
    if historical_state == "modified_copy":
        consumer_tree = [blob(dest, OTHER) if item["path"] == dest else item for item in consumer_tree]
    with patch.dict(TREES, {CU: [blob("lib/tool.py", UP_NEW)], CC: consumer_tree}), \
         patch.object(g, "remote_file", return_value=proof, side_effect=source_error) as read:
        report = scan()
    read.assert_called_once_with("me/up", "tool.py", OLD, timeout=30)
    assert report["stuck"] == []
    assert report["complete"] is (historical_state == "verified")
    if historical_state != "verified":
        expected = "pinned_source_unverified" if source_error else "pinned_source_identity_mismatch"
        assert report["errors"][0]["detail"] == expected


def heads(mapping):
    data = json.dumps({"schema": "child-heads/1", "ref": "main", "heads": mapping}).encode()
    return {"encoding": "base64", "content": base64.b64encode(data).decode()}


def test_subtree_mirror_is_provenance_and_its_child_is_origin():
    # 🌳 consumer mirrors me/drifted under drifted/ (Aoi's subtrees): tracked by the holder, not untracked
    trees = TREES[CC] + [blob("child-heads.json", b"h"), blob("drifted/scripts/tool.py", OTHER)]
    record = {"me/drifted": {"repository_id": 1, "optional": {"subtree_prefix": "drifted"}},
              "me/up": {"repository_id": 2}}                      # no prefix: an ordinary head, not a subtree
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/child-heads.json?ref={CC}":
            return heads(record)
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: trees}):
        report = scan(transport)
    files = {(f["repository"], f["path"]): f for f in report["groups"][0]["files"]}
    mirror, child = files[("me/consumer", "drifted/scripts/tool.py")], files[("me/drifted", "scripts/tool.py")]
    assert mirror["provenance"] == {"repository": "me/drifted", "source": "scripts/tool.py", "subtree": "drifted"}
    assert mirror["stale"] is False and mirror["matches_lock"] is None and not mirror["untracked"]
    assert child["origin"] is True and child["consumers"] == ["me/consumer"] and not child["untracked"]
    assert report["counts"]["subtree"] == 1 and report["counts"]["untracked_copies"] == 0
    with patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_NEW)], CC: trees}):   # the child moved on: the mirror lags
        lagging = scan(transport)
    assert next(f for f in lagging["groups"][0]["files"] if f["path"] == "drifted/scripts/tool.py")["stale"] is True


@pytest.mark.parametrize("record", [
    [], {"me/drifted": {"optional": {"subtree_prefix": "a/b"}}}, {"me/drifted": {"optional": {"subtree_prefix": ""}}},
    {"drifted": {"optional": {"subtree_prefix": "d"}}},
    {"me/a": {"optional": {"subtree_prefix": "d"}}, "me/b": {"optional": {"subtree_prefix": "d"}}}])
def test_malformed_child_heads_fails_the_repository(record):
    trees = TREES[CC] + [blob("child-heads.json", b"h")]
    def transport(method, path, **kw):
        if path == f"repos/me/consumer/contents/child-heads.json?ref={CC}":
            return heads(record) if isinstance(record, dict) else {"encoding": "base64",
                                                                   "content": base64.b64encode(b"[]").decode()}
        return fake(method, path, **kw)
    with patch.dict(TREES, {CC: trees}):
        report = scan(transport)
    assert report["complete"] is False and report["errors"] == [{"repository": "me/consumer", "detail": "invalid_child_heads"}]


def test_markdown_table():
    md = dup.render_markdown(scan(), top=5)
    assert md.startswith("### 📑 Duplicate files (me): 3 repositories")
    assert "| tool.py | 3 | 3 | 0 | 1 | up | content_differs stale_pin |" in md


@pytest.mark.parametrize("complete", [True, False])
def test_run_writes_json_markdown_and_summary_and_exits_by_completeness(tmp_path, complete):
    def transport(method, path, **kw):
        if not complete and path.startswith("repos/me/drifted/git/trees/"):
            raise g.Error("http_403")
        return fake(method, path, **kw)
    output, summary = tmp_path / "reports/duplicate-files.json", tmp_path / "summary.md"
    with patch.object(dup, "load_identity", return_value=g), \
         patch.object(g, "list_owner_repositories", return_value=LISTING), patch.object(g, "request", side_effect=transport):
        assert dup.run(IDENTITY, output, summary, "me", 60) == (0 if complete else 1)
    with patch.object(dup, "load_identity", return_value=g), patch.dict(TREES, {CD: [blob("scripts/tool.py", UP_NEW)]}), \
         patch.object(g, "list_owner_repositories", return_value=LISTING), patch.object(g, "request", side_effect=fake):
        assert dup.run(IDENTITY, tmp_path / "untracked.json", None, "me", 60) == 1   # 📎 complete but red
    assert json.loads(output.read_text())["complete"] is complete
    assert output.with_suffix(".md").read_text() == summary.read_text().removesuffix("\n")
    assert ("INCOMPLETE" in summary.read_text()) is not complete


@pytest.mark.parametrize(("entries", "complete"), [(11_000, True), (15_808, True), (20_001, False)])
def test_run_keeps_a_bounded_fleet_wide_item_budget(tmp_path, entries, complete):
    files = [blob(f"extra_{i}.txt", str(i).encode()) for i in range(entries)]
    output = tmp_path / "duplicate-files.json"
    requests = []

    def transport(method, path, **kw):
        if path == f"repos/me/up/contents/tool.py?ref={OLD}":
            requests.append(path)
            return {"type": "file", "sha": g.git_blob_sha(UP_OLD), "size": len(UP_OLD),
                    "encoding": "base64", "content": base64.b64encode(UP_OLD).decode()}
        return fake(method, path, **kw)

    # Check the deliberately retained fixture only after the fleet inventory.
    # The provider's same cumulative budget must still apply to this read.
    with patch.object(dup, "load_identity", return_value=g), \
         patch.dict(TREES, {CU: [blob("lib/tool.py", UP_NEW)], CD: files}), \
         patch.object(g, "list_owner_repositories", return_value=LISTING), \
         patch.object(g, "request", side_effect=transport):
        assert dup.run(IDENTITY, output, None, "me", 60) == (0 if complete else 1)
    report = json.loads(output.read_text())
    assert report["complete"] is complete
    assert report["stuck"] == []
    if complete:
        assert report["scanned"]["me/drifted"]["files"] == entries
        assert requests == [f"repos/me/up/contents/tool.py?ref={OLD}"]
        assert report["errors"] == []
    else:
        assert not requests
        assert report["errors"] == [
            {"repository": "me/drifted", "detail": "items_limit"},
            {"repository": "me/consumer", "detail": "pinned_source_unverified",
             "destination": "vendor/tool.py", "source": "tool.py", "reason": "items_limit"},
        ]


def test_whole_scan_failure_still_writes_an_incomplete_report(tmp_path):
    output = tmp_path / "duplicate-files.json"
    with patch.object(dup, "load_identity", return_value=g), \
         patch.object(g, "list_owner_repositories", side_effect=g.Error("http_403")):
        assert dup.run(IDENTITY, output, None, "me", 60) == 1
    report = json.loads(output.read_text())
    assert report["complete"] is False and report["errors"] == [{"repository": "me", "detail": "http_403"}]


@pytest.mark.parametrize("timeout", ["0", "-1"])
def test_nonpositive_timeout_is_rejected(timeout):
    with pytest.raises(SystemExit):
        dup.main(["--identity", str(IDENTITY), "--timeout", timeout])


def test_workflow_runs_the_scan_and_uploads_even_on_failure():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "tests/test_duplicate_files_report.py" in workflow
    job = workflow.split("\n  duplicate-files:\n", 1)[1]
    assert "duplicate_files_report.py" in job and "--identity vendor/gh_identity.py" in job
    assert "vendor_sync.py check --manifest vendor.lock.json" in job
    assert "if: always()" in job.split("- name: Upload duplicate-files report", 1)[1]
    assert "reports/duplicate-files.json" in job and "reports/duplicate-files.md" in job
    assert "--timeout 900" in job
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1" in job


def test_daily_scan_event_and_permission_boundaries():
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["on"]["schedule"] == [{"cron": "30 0 * * *"}]   # daily, after the children's follow-main runs
    assert "workflow_dispatch" not in workflow["on"]  # Scheduled only: no manual runs.
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["duplicate-files"]
    assert job["if"] == "github.event_name == 'schedule'"
    assert "needs" not in job  # A separate reconciliation failure cannot suppress the scan.
    assert "permissions" not in job  # Inherit the read-only boundary.
    assert int(job["timeout-minutes"]) * 60 > 900  # Leave time to render and upload evidence.
    for step in job["steps"]:
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] == "false"
    upload = job["steps"][-1]
    assert upload["if"] == "always()"
    assert upload["with"]["retention-days"] == "14"
