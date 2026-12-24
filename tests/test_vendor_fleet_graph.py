"""Fleet entry point on synthetic local Git repositories: discovery, graph, plan, tests, report.

Standard library only (runs under ``python -S -m unittest``); no network: every
repository is a local clone, and nothing is fetched.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import vendor_consumers as consumers  # noqa: E402
import vendor_fleet_plan as fleet  # noqa: E402


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli

OWNER = fleet.OWNER
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
TEST_OK = '''import os, sys, unittest
import helper

class AppTests(unittest.TestCase):
    def test_value(self):
        self.assertEqual(helper.NAME, "{name}")

    def test_environment_is_clean(self):
        self.assertNotIn("PYTHONPATH", os.environ)
        self.assertNotIn("PYTEST_ADDOPTS", os.environ)
        self.assertFalse(any(p.rstrip("/").endswith("myon-bioinformatics") for p in sys.path if p))
'''
TEST_FAIL = '''import unittest

class Broken(unittest.TestCase):
    def test_fails(self):
        self.assertEqual(1, 2)
'''


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def commit(path, files, message="init"):
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        git(path, "init", "-q", "-b", "main")
    for name, data in files.items():
        target = path / name
        if data is None:
            target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode())
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", message)
    return git(path, "rev-parse", "HEAD")


def row(repository, source, destination, sha, data):
    return {"repository": f"{OWNER}/{repository}", "ref": sha, "commit": sha, "source": source, "destination": destination,
            "blob_sha": blob(data), "sha256": hashlib.sha256(data).hexdigest()}


def lock(*rows):
    return json.dumps({"schema": "vendor-lock/1", "files": list(rows)}, indent=1) + "\n"


class FleetFixture(unittest.TestCase):
    """tool → app → relay (an indirect chain), a hub with one subtree child and an unrecorded consumer."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.checkouts = base / "checkouts"
        self.parent = base / "parent"
        v1 = b"VALUE = 1\n"
        self.tool_v1 = commit(self.checkouts / "tool", {"tool.py": v1, "LICENSE": "MIT\n"})
        self.app = commit(self.checkouts / "app", {
            "vendor.lock.json": lock(row("tool", "tool.py", "vendor/tool.py", self.tool_v1, v1)),
            "vendor/tool.py": v1, "tests/helper.py": 'NAME = "app"\n', "tests/test_app.py": TEST_OK.format(name="app")})
        self.relay = commit(self.checkouts / "relay", {
            "vendor.lock.json": lock(row("app", "vendor/tool.py", "vendor/tool.py", self.app, v1)),
            "vendor/tool.py": v1, "tests/helper.py": 'NAME = "relay"\n', "tests/test_relay.py": TEST_OK.format(name="relay")})
        self.child = commit(self.checkouts / "child", {"README.md": "child\n"})
        self.hub = commit(self.checkouts / "hub", {
            "child-heads.json": json.dumps({"schema": "child-heads/1", "ref": "main", "heads": {
                f"{OWNER}/child": {"sha": self.child, "repository_id": 7, "optional": {"subtree_prefix": "child"}}}}),
            "child/README.md": "child\n", "tests/test_hub.py": TEST_FAIL})
        commit(self.checkouts / "stray", {"vendor.lock.json": lock(row("tool", "tool.py", "vendor/tool.py", self.tool_v1, v1)),
                                          "vendor/tool.py": v1})
        registry = {"schema": "vendor-consumers/1", "consumers": [
            {"repository": f"{OWNER}/app", "lock": "vendor.lock.json",
             "entries": [{"repository": f"{OWNER}/tool", "source": "tool.py", "destination": "vendor/tool.py"}]},
            {"repository": f"{OWNER}/relay", "lock": "vendor.lock.json",
             "entries": [{"repository": f"{OWNER}/app", "source": "vendor/tool.py", "destination": "vendor/tool.py"}]},
            {"repository": f"{OWNER}/hub", "lock": "vendor.lock.json",
             "entries": [{"repository": f"{OWNER}/tool", "source": "tool.py", "destination": "vendor/tool.py"}]}]}
        heads = {"schema": "child-heads/1", "ref": "main", "heads": {
            f"{OWNER}/app": {"sha": self.app, "repository_id": 1}, f"{OWNER}/relay": {"sha": self.relay, "repository_id": 2},
            f"{OWNER}/hub": {"sha": self.hub, "repository_id": 3}}}
        catalog = {"schema": "vendor-catalog/1", "tools": [
            {"repository": f"{OWNER}/tool", "source": "tool.py", "commit": self.tool_v1, "reason": "reviewed"}]}
        commit(self.parent, {consumers.REGISTRY_PATH: consumers.dumps_jsonl(registry), "child-heads.json": json.dumps(heads),
                             "vendor-catalog.toon": fleet._sibling("vendor_catalog").dumps(catalog),
                             ".github/workflows/ci.yml": "name: CI\non: [push]\njobs:\n  a:\n    runs-on: x\n    steps: []\n"})

    def tearDown(self):
        self.tmp.cleanup()

    def fleet(self, **kwargs):
        return fleet.Fleet(self.parent, self.checkouts, **kwargs)

    def analysed(self, **kwargs):
        f = self.fleet(**kwargs)
        records = fleet.load_records(f)
        discovery = fleet.discover(f, records)
        return f, discovery, fleet.build_graph(f, discovery, records)


class DiscoveryAndGraph(FleetFixture):
    def test_targets_excluded_and_insufficient_come_from_existing_records(self):
        _f, discovery, _g = self.analysed()
        by = {r["repository"]: r for r in discovery["repositories"]}
        self.assertEqual(by["app"]["category"], "target")
        self.assertEqual(by["child"]["category"], "target")  # declared by the hub's own child-heads.json
        self.assertEqual(by["child"]["hubs"]["hub"]["prefix"], "child")
        self.assertEqual(by["hub"]["category"], "insufficient")
        self.assertIn("registered lock missing: vendor.lock.json", by["hub"]["reasons"])
        self.assertEqual(by["stray"]["category"], "insufficient")
        self.assertIn("lock outside every hub", by["stray"]["reasons"][0])

    def test_root_entry_discovery_reuses_observed_tree_and_placement(self):
        # Files deliberately raise if imported. Discovery must only observe paths.
        revision = commit(self.checkouts / "app", {
            "App.py": 'raise AssertionError("must not execute")\n',
            "tests/app.py": "raise AssertionError('nested file')\n",
            "vendor/app.py": "raise AssertionError('vendor copy')\n",
            "special.py": "raise AssertionError('explicit root entry')\n",
            "legacy.py": "raise AssertionError('not declared')\n",
        })
        commit(self.parent, {"docs/module-placement-inventory.toon": fleet._sibling("repo_cli").load_json_structure().dump_toon({
            "schema": "responsibility-placement/1",
            "repositories": [{"name": "app", "layout": "core-plus-specialists",
                              "entries": ["special.py", "missing.py", "tests/app.py"]}],
        })})
        f = self.fleet()
        d = fleet.discover(f)
        by = {r["repository"]: r for r in d["repositories"]}
        entries = by["app"]["entry_points"]
        self.assertEqual(by["app"]["revision"], revision)
        self.assertEqual(entries["status"], "candidate")
        self.assertEqual(entries["layout"], "core-plus-specialists")
        self.assertEqual([c["path"] for c in entries["candidates"]], ["App.py", "special.py"])
        self.assertEqual(entries["candidates"][0]["basis"], ["repository-name"])
        self.assertEqual(entries["candidates"][1]["basis"], ["placement-inventory"])
        self.assertEqual(entries["candidates"][0]["blob"], f.files("app", revision)["App.py"])
        self.assertTrue(all(c["standalone"] == "not_checked" for c in entries["candidates"]))
        self.assertEqual(by["tool"]["entry_points"]["candidates"][0]["basis"],
                         ["repository-name", "vendor-catalog"])
        self.assertEqual(by["child"]["entry_points"]["status"], "skipped")
        shown = fleet.render({"targets": d}, sections=fleet.SECTIONS["targets"])
        self.assertIn("root Python entry candidates", shown)
        self.assertIn("special.py", shown)
        # No implicit vendor registration or rewriting of the source tree.
        self.assertEqual(git(self.checkouts / "app", "status", "--porcelain"), "")

    def test_entry_candidates_do_not_guess_nested_or_missing_paths(self):
        entries = fleet._entry_candidates("Err-o-RoadRunner", {
            "erroroadrunner.py": "a" * 40, "errlib/erroroadrunner.py": "b" * 40,
            "other.py": "c" * 40,
        }, {}, [{"repository": OWNER + "/Err-o-RoadRunner", "source": "removed.py"}])
        self.assertEqual([c["path"] for c in entries], ["erroroadrunner.py"])
        self.assertEqual(entries[0]["standalone"], "not_checked")
        self.assertEqual(fleet._entry_candidates("TalkCompress", {"RulePeerCodec/codec.py": "d" * 40},
                                                {"entries": []}, []), [])

    def test_graph_edges_indirect_impact_and_no_cycle(self):
        _f, _d, graph = self.analysed()
        pairs = {(e["source"], e["target"], e["kind"]) for e in graph["edges"]}
        self.assertIn(("tool:tool.py", "app:vendor/tool.py", "vendor"), pairs)
        self.assertIn(("app:vendor/tool.py", "relay:vendor/tool.py", "vendor"), pairs)
        self.assertIn(("hub:child/", "child:", "subtree"), pairs)
        self.assertIn(("tool:tool.py", f"{fleet.PARENT}:vendor-catalog.toon", "catalog"), pairs)
        self.assertEqual(graph["cycles"], [])
        self.assertLess(graph["order"].index("app:vendor/tool.py"), graph["order"].index("relay:vendor/tool.py"))
        reach = fleet.impact(graph, ["tool:tool.py"])
        depth = {r["node"]: r["depth"] for r in reach["rows"]}
        self.assertEqual(depth["app:vendor/tool.py"], 1)
        self.assertEqual(depth["relay:vendor/tool.py"], 2)
        self.assertEqual(reach["repositories"]["relay"], {"direct": False, "indirect": True})
        self.assertEqual(fleet.impact(graph, ["nowhere:x.py"])["unknown"], ["nowhere:x.py"])

    def test_mutual_reference_is_information_but_a_file_cycle_is_an_error(self):
        data = b"VALUE = 1\n"
        commit(self.checkouts / "tool", {"vendor.lock.json": lock(row("app", "vendor/tool.py", "tool.py", self.app, data))})
        _f, _d, graph = self.analysed()
        self.assertIn(["app", "tool"], [m["repositories"] for m in graph["mutual"] if m["kind"] == "code"])
        self.assertTrue(graph["cycles"])  # tool.py feeds app's copy, which feeds tool.py again
        self.assertEqual(graph["order"], [])

    def test_heads_mode_reads_the_recorded_revisions(self):
        commit(self.checkouts / "app", {"README.md": "after the recorded head\n"})
        _f, discovery, _g = self.analysed(at="heads")
        by = {r["repository"]: r for r in discovery["repositories"]}
        self.assertEqual(by["app"]["revision"], self.app)
        self.assertEqual(by["tool"]["revision"], self.tool_v1)  # not recorded: its main
        self.assertEqual(by[fleet.PARENT]["revision"], fleet.WORKTREE)

    def test_reads_are_cached_within_one_run(self):
        f, discovery, _g = self.analysed()
        calls = f.stats["git_calls"]
        fleet.build_graph(f, discovery)
        self.assertEqual(f.stats["git_calls"], calls)
        self.assertGreater(f.stats["cache_hits"], 0)


    def test_fixed_commit_checks_are_reused_only_for_the_same_repository_and_run(self):
        from unittest.mock import patch

        f = self.fleet()
        sha = self.tool_v1
        with patch.object(f, "run", wraps=f.run) as observed:
            self.assertEqual(f.blob_at("tool", sha, "tool.py"), blob(b"VALUE = 1\n"))
            self.assertEqual(f.blob_at("tool", sha, "LICENSE"), blob(b"MIT\n"))
            self.assertIsNone(f.blob_at("tool", sha, "missing"))
            # A different repository does not gain possession of this object.
            self.assertIsNone(f.blob_at("app", sha, "tool.py"))
            # A failed observation is not promoted to a positive commit cache.
            git(self.checkouts / "app", "fetch", "--no-tags", str(self.checkouts / "tool"), sha)
            self.assertEqual(f.blob_at("app", sha, "LICENSE"), blob(b"MIT\n"))
            checks = [call.args[:4] for call in observed.call_args_list
                      if call.args[1:3] == ("cat-file", "-e")]
            self.assertEqual(checks, [
                (self.checkouts / "tool", "cat-file", "-e", sha + "^{commit}"),
                (self.checkouts / "app", "cat-file", "-e", sha + "^{commit}"),
                (self.checkouts / "app", "cat-file", "-e", sha + "^{commit}"),
            ])
        changed = commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        self.assertEqual(f.blob_at("tool", changed, "tool.py"), blob(b"VALUE = 2\n"))
        self.assertEqual(f.blob_at("tool", sha, "tool.py"), blob(b"VALUE = 1\n"))
        other = self.fleet()
        with patch.object(other, "run", wraps=other.run) as observed:
            self.assertEqual(other.blob_at("tool", sha, "tool.py"), blob(b"VALUE = 1\n"))
            self.assertTrue(any(c.args[1:3] == ("cat-file", "-e") for c in observed.call_args_list))
        # Symbolic refs are not treated as immutable commit identities.
        with patch.object(f, "run", wraps=f.run) as observed:
            self.assertTrue(f._fetch_commit("tool", "HEAD"))
            self.assertTrue(f._fetch_commit("tool", "HEAD"))
            self.assertEqual(sum(c.args[1:3] == ("cat-file", "-e") for c in observed.call_args_list), 2)

    def test_blob_at_reuses_fixed_tree_blobs_but_keeps_git_fallback(self):
        from unittest.mock import patch

        sha = commit(self.checkouts / "tool", {"nested/leaf.py": "VALUE = 3\n"})
        f = self.fleet()
        self.assertEqual(f.files("tool", sha)["nested/leaf.py"], blob(b"VALUE = 3\n"))
        with patch.object(f, "run", wraps=f.run) as observed:
            self.assertEqual(f.blob_at("tool", sha, "nested/leaf.py"), blob(b"VALUE = 3\n"))
            self.assertEqual(f.blob_at("tool", sha, "tool.py"), blob(b"VALUE = 1\n"))
            self.assertEqual(f.blob_at("tool", sha, "nested"),
                             git(self.checkouts / "tool", "rev-parse", sha + ":nested"))
            self.assertIsNone(f.blob_at("tool", sha, "no-such-file"))
            checks = [c.args[-1] for c in observed.call_args_list if c.args[1] == "rev-parse"]
            self.assertEqual(checks, [sha + ":nested", sha + ":no-such-file"])
            self.assertEqual(sum(c.args[1:3] == ("cat-file", "-e") for c in observed.call_args_list), 1)

    def test_successful_fetch_is_reused_but_failed_fetch_can_retry(self):
        from unittest.mock import patch

        sha = self.tool_v1
        git(self.checkouts / "app", "remote", "add", "origin", str(self.checkouts / "absent"))
        f = self.fleet(fetch=True)
        with patch.object(f, "run", wraps=f.run) as observed:
            self.assertFalse(f._fetch_commit("app", sha))
            git(self.checkouts / "app", "remote", "set-url", "origin", str(self.checkouts / "tool"))
            self.assertTrue(f._fetch_commit("app", sha))
            self.assertEqual(f.blob_at("app", sha, "tool.py"), blob(b"VALUE = 1\n"))
            self.assertEqual(f.blob_at("app", sha, "LICENSE"), blob(b"MIT\n"))
            self.assertEqual(f.stats["fetches"], 2)
            self.assertEqual(sum(c.args[1:3] == ("cat-file", "-e") for c in observed.call_args_list), 4)

    def test_prefetch_remembers_blobs_per_repository(self):
        """⏱ A blob id shared by two blob-less clones (a vendored copy) is fetched into each, not lazily one by one."""
        from unittest.mock import patch

        f = self.fleet(fetch=True)
        shared = blob(b"VALUE = 1\n")
        with patch.object(f, "_cached_clone", return_value=True), \
                patch.object(f, "files", return_value={"vendor/tool.py": shared}), \
                patch.object(f, "run") as run:
            for repo in ("app", "tool", "app"):
                f.prefetch(repo, "main", ["vendor/tool.py"])
        fetched = [(c.args[0], c.args[-1]) for c in run.call_args_list]
        self.assertEqual(fetched, [(f.location("app"), shared), (f.location("tool"), shared)])
        self.assertEqual(f.stats["fetches"], 2)


class Plans(FleetFixture):
    def test_moved_commit_with_identical_content_is_skipped(self):
        commit(self.checkouts / "tool", {"README.md": "docs only\n"})
        f, d, g = self.analysed()
        planned = fleet.plan_updates(f, g, d)
        rows = {r["id"]: r for r in planned["rows"]}
        app = rows["vendor:app:vendor/tool.py<-tool:tool.py"]
        self.assertEqual(app["status"], "skipped")
        self.assertIn("same content", app["reason"])
        self.assertFalse([s for s in planned["steps"] if s["phase"] == "vendor"])

    def test_changed_source_orders_vendor_verify_then_downstream_and_records(self):
        new = commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        f, d, g = self.analysed()
        planned = fleet.plan_updates(f, g, d, changed=["tool:tool.py"])
        steps = {s["id"]: s for s in planned["steps"]}
        first = steps["vendor:app:vendor.lock.json:tool"]
        self.assertTrue(first["auto"])
        self.assertEqual(first["argv"][3:], ["update", "--root", "<checkouts>/app", "--manifest", "vendor.lock.json",
                                             "--only", "vendor/tool.py", "--to-ref", new])
        self.assertEqual(first["argv"][2], "<tools>/tools/vendor_sync.py")
        downstream = steps["vendor:relay:vendor.lock.json:app"]
        self.assertEqual(downstream["deps"], ["verify:app"])
        self.assertFalse(downstream["auto"])
        self.assertLess(first["wave"], steps["verify:app"]["wave"])
        self.assertLess(steps["verify:app"]["wave"], downstream["wave"])
        self.assertIn("verify:relay", steps[f"record:{fleet.PARENT}:child-heads"]["deps"])
        self.assertEqual(steps["record:catalog"]["phase"], "record")

    def test_apply_holds_dependents_of_manual_steps(self):
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        f, d, g = self.analysed()
        planned = fleet.plan_updates(f, g, d, changed=["tool:tool.py"])
        for step in planned["steps"]:  # no network here: make every automatic step manual
            step["auto"] = False
        rows = {r["id"]: r for r in fleet.apply_plan(f, planned, d)}
        self.assertEqual(rows["vendor:app:vendor.lock.json:tool"]["status"], "skipped")
        self.assertEqual(rows["verify:app"]["status"], "blocked")
        self.assertIn("waits for vendor:app:vendor.lock.json:tool", rows["verify:app"]["reason"])


    def test_uv_git_pins_follow_the_parent_reference_best_effort(self):
        """📦 ✅ the parent's uv.lock commit · 🟡 behind it on main · ❌ a commit off main (first-parent)."""
        def uv_lock(sha):
            return f'[[package]]\nname = "tool"\nsource = {{ git = "https://github.com/{OWNER}/tool?rev={sha}#{sha}" }}\n'
        v2 = commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        git(self.checkouts / "tool", "checkout", "-q", "-b", "side")
        side = commit(self.checkouts / "tool", {"tool.py": "VALUE = 3\n"}, "side")
        git(self.checkouts / "tool", "checkout", "-q", "main")
        commit(self.parent, {"uv.lock": uv_lock(v2)})
        commit(self.checkouts / "app", {"uv.lock": uv_lock(self.tool_v1)})
        commit(self.checkouts / "relay", {"uv.lock": uv_lock(side)})
        commit(self.checkouts / "hub", {"uv.lock": uv_lock(v2)})
        self.assertEqual(fleet.uv_git_pins(uv_lock(v2)), [("tool", v2)])
        f, d, g = self.analysed()
        rows = {r["repository"]: r for r in fleet.plan_updates(f, g, d)["rows"] if r["kind"] == "uv-git"}
        self.assertEqual(rows["hub"]["status"], "skipped")
        self.assertIn("✅", rows["hub"]["reason"])
        self.assertEqual(rows["app"]["status"], "updated")
        self.assertIn("🟡", rows["app"]["reason"])
        self.assertNotIn("not checked", rows["app"]["reason"])     # a full local history answers offline
        self.assertEqual(rows["relay"]["status"], "failure")
        self.assertIn("❌", rows["relay"]["reason"])
        self.assertFalse([x for x in g["findings"] if x["kind"] == "shape"])


class CrossRepositoryTests(FleetFixture):
    def run_tests(self, **kwargs):
        f, d, _g = self.analysed()
        return {r["id"]: r for r in fleet.execute(f, fleet.test_jobs(f, d, **kwargs), workers=4, timeout=120)}

    def test_same_named_tests_packages_run_isolated_and_in_parallel(self):
        rows = self.run_tests(repos=["app", "relay"])
        self.assertEqual(rows["check:app"]["status"], "success")
        self.assertEqual(rows["test:app:tests"]["status"], "success", rows["test:app:tests"])
        self.assertEqual(rows["test:relay:tests"]["status"], "success", rows["test:relay:tests"])
        self.assertEqual(rows["test:app:tests"]["summary"]["run"], 2)
        self.assertEqual(rows["test:app:tests"]["revision"], self.app)
        self.assertEqual(rows["test:app:tests"]["argv"][:4], ["python", "-I", "-S", "<tools>/tools/vendor_fleet_plan.py"])
        self.assertEqual(git(self.checkouts / "app", "worktree", "list").count("\n"), 0)  # disposable worktrees are gone

    def test_failed_prerequisite_blocks_and_failures_are_not_passes(self):
        commit(self.checkouts / "app", {"vendor/tool.py": "edited\n"})
        rows = self.run_tests(repos=["app", "hub"])
        self.assertEqual(rows["check:app"]["status"], "failure")
        self.assertEqual(rows["test:app:tests"]["status"], "blocked")
        self.assertIn("check:app (failure)", rows["test:app:tests"]["reason"])
        self.assertEqual(rows["test:hub:tests"]["status"], "failure")

    def test_selection_by_name_pattern_list_and_zero_tests(self):
        rows = self.run_tests(repos=["app"], keywords=["environment"], checks=False)
        self.assertEqual(rows["test:app:tests"]["summary"]["run"], 1)
        listed = self.run_tests(repos=["app"], list_only=True)
        self.assertEqual(listed["test:app:tests"]["summary"]["ids"], ["test_app.AppTests.test_environment_is_clean",
                                                                      "test_app.AppTests.test_value"])
        self.assertNotIn("check:app", listed)
        none = self.run_tests(repos=["app"], keywords=["no_such_test"], checks=False)
        self.assertEqual(none["test:app:tests"]["status"], "skipped")
        missing = self.run_tests(repos=["child"])
        self.assertEqual(missing["test:child"]["status"], "skipped")

    def test_missing_checkout_remains_expected_without_expanding_selection(self):
        (self.checkouts / "app").rename(self.parent.parent / "unavailable-app")
        f = self.fleet()
        # An explicit inventory exclusion remains distinct from an unreadable target.
        discovery = fleet.discover(f, listing=[{"name": "app"}, {"name": "relay"}])
        for list_only in (False, True):
            with self.subTest(list_only=list_only):
                jobs = fleet.test_jobs(f, discovery, repos=["app", "relay", "hub"], list_only=list_only)
                rows = {r["id"]: r for r in fleet.execute(f, jobs, timeout=120)}
                self.assertEqual(set(rows), set(jobs))
                missing = rows["test:app"]
                self.assertEqual(missing["status"], "unavailable")
                self.assertIsNone(missing["revision"])
                self.assertIn("no checkout", missing["reason"])
                self.assertEqual(missing["argv"], [])
                self.assertNotIn("summary", missing)
                self.assertNotIn("duration_s", missing)
                self.assertFalse(any(row["repository"] == "hub" for row in rows.values()))
                self.assertEqual(rows["test:relay:tests"]["status"], "success")
                self.assertEqual(rows["test:relay:tests"]["summary"]["selected" if list_only else "run"], 2)
                unselected = fleet.test_jobs(f, discovery, repos=["relay"], list_only=list_only)
                self.assertTrue(unselected)
                self.assertEqual({job["repository"] for job in unselected.values()}, {"relay"})

    def test_missing_recorded_revision_remains_unavailable(self):
        heads = json.loads((self.parent / "child-heads.json").read_text())
        heads["heads"][f"{OWNER}/app"]["sha"] = "f" * 40
        commit(self.parent, {"child-heads.json": json.dumps(heads)})
        f = self.fleet(at="heads")
        jobs = fleet.test_jobs(f, fleet.discover(f), repos=["app"])
        self.assertEqual(set(jobs), {"test:app"})
        rows = fleet.execute(f, jobs)
        self.assertEqual(rows[0]["status"], "unavailable")
        self.assertIsNone(rows[0]["revision"])
        self.assertEqual(rows[0]["reason"], "requested revision not available locally")
        self.assertEqual(git(self.checkouts / "app", "rev-parse", "HEAD"), self.app)

    def test_environment_overrides_do_not_leak(self):
        old = {k: os.environ.get(k) for k in ("PYTHONPATH", "PYTEST_ADDOPTS")}
        os.environ.update(PYTHONPATH=str(ROOT), PYTEST_ADDOPTS="-x")
        try:
            rows = self.run_tests(repos=["app"], checks=False)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual(rows["test:app:tests"]["status"], "success", rows["test:app:tests"])


class RepositoryMetabolism(unittest.TestCase):
    def setUp(self):
        self.discovery = {"repositories": [
            {"repository": name, "category": "target", "revision": "a" * 40,
             "roles": ["source"], "previous_names": ["old-tool"] if name == "tool" else []}
            for name in ("tool", "app", "hub", "child", "unused")
        ] + [{"repository": "outside", "category": "excluded", "revision": None}]}
        self.graph = {"edges": [
            {"kind": "vendor", "source": "tool:tool.py", "target": "app:vendor/tool.py"},
            {"kind": "vendor", "source": "old-tool:other.py", "target": "app:vendor/other.py"},
            {"kind": "workflow-pin", "source": "tool:ci.yml", "target": "app:.github/workflows/ci.yml"},
            {"kind": "subtree", "source": "hub:child/", "target": "child:"},
            {"kind": "vendor", "source": "tool:tool.py", "target": "hub:child/vendor/tool.py"},
            {"kind": "vendor", "source": "tool:tool.py", "target": "child:vendor/tool.py"},
            {"kind": "vendor", "source": "tool:tool.py", "target": "tool:copy.py"},
            {"kind": "vendor", "source": "tool:tool.py", "target": "outside:copy.py"},
            {"kind": "vendor", "source": "unused:README.md", "target": "app:README.md"},
            {"kind": "license", "source": "unused:LICENSE", "target": "app:LICENSE"},
            {"kind": "heads", "source": "unused:", "target": "hub:child-heads.json"},
            {"kind": "catalog", "source": "unused:unused.py", "target": "hub:vendor-catalog.toon"},
        ], "findings": []}

    def test_distinct_delivery_pairs_and_runtime_unknown(self):
        before = json.dumps([self.discovery, self.graph], sort_keys=True)
        report = fleet.repository_metabolism(self.discovery, self.graph, full_inventory=True)
        rows = {row["repository"]: row for row in report["rows"]}
        self.assertEqual(report["readable_repositories"], 5)
        self.assertTrue(report["declared_inventory_complete"])
        self.assertEqual(rows["tool"]["declared_consumers"], ["app", "child"])
        self.assertEqual(rows["tool"]["declared_consumer_count"], 2)
        self.assertEqual(rows["child"]["declared_consumers"], ["hub"])
        self.assertEqual(rows["hub"]["declared_providers"], ["child"])
        self.assertEqual(rows["unused"]["declared_consumer_count"], 0)
        self.assertEqual(rows["unused"]["adoption_review"], "verify_reuse_opportunities")
        self.assertNotIn("outside", rows)
        for row in rows.values():
            self.assertIsNone(row["runtime_calls"])
            self.assertIsNone(row["activity_energy_eu"])
            self.assertEqual(row["runtime_state"], "not_collected")
        self.assertEqual(json.dumps([self.discovery, self.graph], sort_keys=True), before)

    def test_partial_inventory_is_not_nonuse(self):
        for full_inventory in (False, True):
            with self.subTest(full_inventory=full_inventory):
                self.discovery["repositories"][0]["category"] = "insufficient"
                self.discovery["repositories"][0]["revision"] = None
                report = fleet.repository_metabolism(self.discovery, self.graph, full_inventory=full_inventory)
                rows = {row["repository"]: row for row in report["rows"]}
                self.assertFalse(report["declared_inventory_complete"])
                self.assertEqual(report["readable_repositories"], 4)
                self.assertEqual(rows["unused"]["adoption_review"], "insufficient_inventory")
                self.assertIsNone(rows["unused"]["runtime_calls"])

    def test_graph_findings_prevent_complete_static_review(self):
        self.graph["findings"].append({"kind": "lock-unreadable"})
        report = fleet.repository_metabolism(self.discovery, self.graph, full_inventory=True)
        self.assertFalse(report["declared_inventory_complete"])
        self.assertNotIn("verify_reuse_opportunities", {row["adoption_review"] for row in report["rows"]})


class MetabolismScenario(unittest.TestCase):
    def test_delegates_to_exact_revision_and_keeps_hypothesis_separate(self):
        # Stub only the external API boundary, not the FFSS solver. Its actual
        # allocation/conservation regression belongs to FFSS.
        with tempfile.TemporaryDirectory() as directory:
            checkouts = Path(directory)
            ffss = checkouts / "FluidFullSpeedSimulation"
            spec = {"dt": 1, "t_end": 10, "tanks": [{"name": "opportunities", "area": 1, "volume": 20}],
                    "links": []}
            native = {"steps": 10, "total_q": "20", "conservation_error_q": 0,
                      "volumes_q": {"opportunities": "20"}}
            sha = commit(ffss, {
                "fluidlib/__init__.py": "",
                "fluidlib/moniac_engine.py": (
                    "def simulate(spec):\n"
                    f"    assert spec == {spec!r}\n"
                    f"    return {native!r}\n"),
                "fluidlib/fixedq.py": "def from_q(value):\n    assert value == 20\n    return 20.0\n",
            })
            dirty = ffss / "fluidlib/moniac_engine.py"
            dirty.write_text("raise AssertionError('dirty checkout must not run')\n", encoding="utf-8")
            f = fleet.Fleet(checkouts=checkouts)
            result = fleet.metabolism_scenario(f, spec, revision=sha)
            self.assertEqual(result["status"], "success", result)
            self.assertEqual(result["basis"], "hypothetical_scenario")
            self.assertEqual(result["revision"], sha)
            self.assertEqual(result["result"], {**native, "stocks": {"opportunities": 20.0}})
            self.assertNotIn("runtime_calls", result)
            self.assertIn("dirty checkout must not run", dirty.read_text(encoding="utf-8"))
            # Unavailable commit never falls back to a different revision.
            missing = fleet.metabolism_scenario(f, spec, revision="f" * 40)
            self.assertEqual(missing["status"], "unavailable")
            self.assertNotIn("result", missing)
            with self.assertRaises(ValueError):
                fleet.metabolism_scenario(f, spec, revision="main")
            with self.assertRaises(ValueError):
                fleet.metabolism_scenario(f, {"dt": float("nan")}, revision=sha)


class MetabolismObservation(FleetFixture):
    def setUp(self):
        super().setUp()
        # Mock the upstream receipt boundary only. xprobe owns the actual
        # trace-event regression; these tests exercise attribution and isolation.
        tracer = (
            "import json, os, runpy, sys\n"
            "from pathlib import Path\n"
            "option, branches, targets, script = sys.argv[1:]\n"
            "assert option.startswith('--entry-counts=')\n"
            "assert json.loads(targets) == ['vendor/tool.py']\n"
            "runpy.run_path(script, run_name='__main__')\n"
            "Path(branches).write_text('{}')\n"
            "receipt = {'basis':'cpython_trace_call_events', 'scope':'current_thread', "
            "'outcome':'returned', 'entries':{os.path.realpath('vendor/tool.py'):"
            "{'function':{'1:f':3}, 'resumable':{'2:g':2}}}}\n"
            "Path(option.split('=',1)[1]).write_text(json.dumps(receipt), encoding='utf-8')\n"
        )
        self.observer = commit(self.checkouts / "xprobe", {"scripts/branch_trace.py": tracer})
        self.app_revision = commit(self.checkouts / "app", {
            "probe.py": "from pathlib import Path\nassert Path('vendor/tool.py').read_bytes() == b'VALUE = 1\\n'\n",
            "mutate.py": "from pathlib import Path\nPath('vendor/tool.py').write_bytes(b'changed')\n",
        })

    def observe(self, script="probe.py"):
        f, discovery, graph = self.analysed()
        return fleet.observe_reuse(f, discovery, graph, "app", script, observer_revision=self.observer)

    def test_attribution_and_scope(self):
        dirty = self.checkouts / "app" / "probe.py"
        dirty.write_text("raise AssertionError('dirty checkout')\n", encoding="utf-8")
        result = self.observe()
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(result["scope"], "one_workload_current_thread")
        self.assertEqual(result["revision"], self.app_revision)
        self.assertEqual(result["observer_revision"], self.observer)
        self.assertEqual(result["matched_files"], 1)
        self.assertEqual(result["rows"], [{
            "repository": "tool", "function_entries": 3, "resumable_entries": 2,
            "files": [{"path": "vendor/tool.py", "source": "tool.py", "pin": self.tool_v1,
                       "sha256": hashlib.sha256(b"VALUE = 1\n").hexdigest()}],
        }])
        self.assertNotIn(str(self.checkouts), json.dumps(result))
        self.assertNotIn("runtime_calls", result)
        self.assertIn("dirty checkout", dirty.read_text(encoding="utf-8"))

    def test_changed_source_and_missing_receipt_do_not_earn_credit(self):
        changed = self.observe("mutate.py")
        self.assertEqual(changed["status"], "unavailable")
        self.assertNotIn("rows", changed)
        commit(self.checkouts / "app", {"vendor/tool.py": "VALUE = 2\n"})
        unmatched = self.observe()
        self.assertEqual(unmatched["status"], "unavailable")
        self.assertEqual(unmatched["matched_files"], 0)
        self.assertNotIn("rows", unmatched)


class MetabolismRegions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.checkouts = Path(self.temp.name)
        self.window = {"kind": "window", "schema": "fleet-metabolism-map/1",
                       "start": "2026-12-01", "end": "2026-12-08",
                       "update_scope": "merged_prs", "usage_scope": "synthetic comparable workloads",
                       "usage_cuts": [1, 5], "update_cuts": [1, 5]}
        bands = ["low", "middle", "high"]
        self.records = [self.window]
        rows = []
        for j, y in enumerate((0, 3, 6)):
            for i, x in enumerate((0, 3, 6)):
                name = f"repo-{j}-{i}"
                opportunities = (0, None, 2)[j]
                record = {"kind": "repository", "repository": name,
                          "merged_prs": y, "merged_prs_evidence": "synthetic update receipt",
                          "function_entries": x, "function_entries_evidence": "synthetic trace receipt",
                          "eligible_opportunities": opportunities}
                if opportunities is not None:
                    record["eligible_opportunities_evidence"] = "synthetic eligibility receipt"
                self.records.append(record)
                rows.append({"id": name, "x": x, "y": y, "x_band": bands[i],
                             "y_band": bands[j], "state": "classified"})
        self.records.append({"kind": "repository", "repository": "unknown",
                             "merged_prs": 0, "merged_prs_evidence": "synthetic update receipt"})
        rows.append({"id": "unknown", "x": None, "y": 0, "x_band": None,
                     "y_band": None, "state": "unobserved"})
        self.metabolism = {"rows": [{"repository": r["repository"]} for r in self.records[1:]]
                           + [{"repository": "outside-cohort"}]}
        axis = {"lower": 1, "center": 3.0, "upper": 5, "basis": "fixed"}
        self.summary = {"rows": rows, "bands": bands, "matrix": [[1, 1, 1]] * 3,
                        "x_axis": axis, "y_axis": axis, "classified_pairs": 9, "matched_pairs": 9,
                        "total_pairs": 10, "matrix_order": "y_ascending_x_ascending",
                        "coverage": {"numerator": 9, "denominator": 10, "total": 10, "rate": 0.9}}
        expected = {"pairs": [[r["id"], r["x"], r["y"]] for r in rows],
                    "x_cuts": [1, 5], "y_cuts": [1, 5]}
        self.revision = commit(self.checkouts / "SakAnalytics", {
            "sakanalytics.py": ("def paired_band_summary(**request):\n"
                                f"    assert request == {expected!r}\n"
                                f"    return {self.summary!r}\n"),
        })
        self.fleet = fleet.Fleet(checkouts=self.checkouts)

    def evaluate(self, records=None):
        return fleet.metabolism_regions(self.fleet, self.metabolism,
                                        self.records if records is None else records,
                                        revision=self.revision)

    def test_nine_regions_policy_and_figure_recipe(self):
        dirty = self.checkouts / "SakAnalytics" / "sakanalytics.py"
        dirty.write_text("raise AssertionError('dirty checkout')\n", encoding="utf-8")
        report = self.evaluate()
        self.assertEqual(report["status"], "success", report)
        self.assertEqual(report["cohort_size"], 10)
        self.assertEqual(report["outside_cohort"], 1)
        summary = report["summary"]
        self.assertEqual(summary["matrix"], [[1, 1, 1]] * 3)
        self.assertEqual([row["region"] for row in summary["rows"]],
                         ["SW", "S", "SE", "W", "C", "E", "NW", "N", "NE", None])
        rows = {row["id"]: row for row in summary["rows"]}
        self.assertEqual(rows["repo-2-0"]["review_request"], "investigate_reuse_gap")
        self.assertEqual(rows["repo-1-0"]["review_request"], "verify_reuse_opportunities")
        self.assertEqual(rows["repo-0-0"]["review_request"], "no_applicable_opportunities")
        self.assertIsNone(rows["repo-0-2"]["review_request"])
        self.assertIsNone(rows["unknown"]["region"])
        self.assertIsNone(rows["unknown"]["predicates"]["zero_usage"])
        self.assertEqual(rows["unknown"]["recommendation"], "collect_comparable_evidence")
        args = report["figure_recipe"]["args"]
        self.assertEqual(args["x_guides"], [1, 3.0, 5])
        self.assertEqual(args["y_guides"], [1, 3.0, 5])
        self.assertEqual(len(args["point_labels"]), 9)
        self.assertNotIn("unknown", args["point_labels"])
        self.assertIn("dirty checkout", dirty.read_text(encoding="utf-8"))
        self.assertNotIn("runtime_calls", report)

    def test_missing_and_invalid_evidence_is_not_classified_as_zero(self):
        for change in (
            {"function_entries_evidence": ""},
            {"function_entries": -1},
            {"function_entries": True},
            {"repository": "not-in-inventory"},
            {"repository": "repo-0-1"},
        ):
            with self.subTest(change=change):
                records = [self.records[0], dict(self.records[1], **change), *self.records[2:]]
                with self.assertRaises(ValueError):
                    self.evaluate(records)
        with self.assertRaises(ValueError):
            self.evaluate([dict(self.window, end=self.window["start"]), *self.records[1:]])
        unavailable = fleet.metabolism_regions(self.fleet, self.metabolism, self.records,
                                               revision="f" * 40)
        self.assertEqual(unavailable["status"], "unavailable")
        self.assertNotIn("summary", unavailable)


class MetabolismHistory(unittest.TestCase):
    @staticmethod
    def snapshot(day, usage, region, *, scope="same workload", fixed=True):
        start = datetime.date(2026, 12, 1) + datetime.timedelta(days=day)
        end = start + datetime.timedelta(days=1)
        axis = {"lower": 1, "center": 2.0, "upper": 3,
                "basis": "fixed" if fixed else "inclusive_terciles"}
        return {"status": "success", "window": {"start": start.isoformat(),
                "end": end.isoformat(), "timezone": "UTC"}, "provider_revision": "a" * 40,
                "input_sha256": hashlib.sha256(f"{day}:{usage}:{region}".encode()).hexdigest(),
                "update_scope": "merged_prs", "usage_scope": scope,
                "summary": {"x_axis": axis, "y_axis": axis,
                            "rows": [{"id": "a", "x": usage, "y": 1, "region": region},
                                     {"id": "b", "x": None, "y": 0, "region": None}]}}

    def append(self, day, usage, region, previous=None, **options):
        current = self.snapshot(day, usage, region, **options)
        current["history"] = fleet.metabolism_history(current, previous)
        return current

    def test_transitions_replay_and_missing_do_not_invent_movement(self):
        first = self.append(0, 0, "W")
        self.assertEqual(first["history"]["state"], "initial")
        second = self.append(1, 2, "C", first)
        history = second["history"]
        self.assertEqual(history["state"], "continued")
        self.assertEqual(history["window_days"], 1)
        self.assertEqual(history["transitions"], [
            {"repository": "a", "from": "W", "to": "C", "state": "moved"},
            {"repository": "b", "from": None, "to": None, "state": "unknown"},
        ])
        replay = self.append(1, 2, "C", second)["history"]
        self.assertEqual(replay["state"], "replayed")
        self.assertEqual(replay["frames"], history["frames"])
        third = self.append(2, 2, "C", second)
        self.assertEqual(third["history"]["transitions"][0]["state"], "unchanged")

    def test_changed_reference_gap_and_conflicting_replay_start_new_segment(self):
        first = self.append(0, 0, "W")
        for current in (
            self.append(2, 2, "C", first),
            self.append(0, 2, "C", first),
            self.append(1, 2, "C", first, scope="other workload"),
            self.append(1, 2, "C", first, fixed=False),
        ):
            history = current["history"]
            self.assertEqual(history["state"], "incomparable")
            self.assertEqual(len(history["frames"]), 1)
            self.assertEqual(history["transitions"], [])
        for invalid in ([], {"reference": {}, "frames": []}):
            bad = dict(first, history=invalid)
            with self.assertRaises(ValueError):
                self.append(1, 2, "C", bad)

    def test_history_retains_only_the_latest_32_adjacent_windows(self):
        last = None
        for day in range(34):
            last = self.append(day, 2, "C", last)
        self.assertEqual(len(last["history"]["frames"]), 32)
        self.assertEqual(last["history"]["frames"][0]["window"]["start"], "2026-12-03")
        self.assertEqual(last["history"]["frames"][-1]["window"]["end"], "2027-01-04")

    def test_activity_delegates_complete_sequences_and_does_not_pad(self):
        with tempfile.TemporaryDirectory() as temporary:
            checkouts = Path(temporary)
            # The real SSIS numerical kernels have upstream regressions;
            # this fixture verifies the exact adapter call/selection contract.
            provider = (
                "def signal_energy(samples):\n"
                "    return {(0, 2): 4, (1, 1): 2, (0, 0): 0, "
                "(0, 2, 0): 4, (1, 1, 1): 3, (0, 0, 0): 0, "
                "(0, 2, 0, 2): 8, (1, 1, 1, 1): 4, (0, 0, 0, 0): 0}[tuple(samples[0])]\n"
                "def rms_amplitude(samples):\n"
                "    return {(0, 2): 1.4142135623730951, (1, 1): 1, (0, 0): 0, "
                "(0, 2, 0): 1.1547005383792515, (1, 1, 1): 1, (0, 0, 0): 0, "
                "(0, 2, 0, 2): 1.4142135623730951, (1, 1, 1, 1): 1, (0, 0, 0, 0): 0}[tuple(samples[0])]\n"
                "def magnitude_spectrum(samples):\n"
                "    return [{(0, 2, 0, 2): [4, 0, 4], (1, 1, 1, 1): [4, 0, 0], "
                "(0, 0, 0, 0): [0, 0, 0]}[tuple(samples[0])]]\n"
            )
            revision = commit(checkouts / "SciSeqInfSuites", {
                "ssislib/__init__.py": "", "ssislib/signal.py": provider,
            })
            f = fleet.Fleet(checkouts=checkouts)
            last = None
            for day, value in enumerate((0, 2, 0, 2)):
                last = self.append(day, value, "C" if value else "W", last)
                report = fleet.metabolism_activity(f, last["history"], revision=revision)
                self.assertEqual(report["status"], "success", report)
                self.assertEqual(report["windows"], day + 1)
                a, b = report["rows"]
                self.assertEqual(b["usage"]["state"], "unobserved")
                self.assertIsNone(b["usage"]["energy"])
                if day == 0:
                    self.assertEqual(a["usage"]["state"], "insufficient_windows")
                if day < 3:
                    self.assertIsNone(a["usage"]["spectrum"])
            self.assertEqual(a["usage"]["energy"], 8)
            self.assertEqual(a["usage"]["spectrum"], [4, 0, 4])
            self.assertEqual(a["updates"]["energy"], 4)
            self.assertEqual(b["updates"]["energy"], 0)
            missing = fleet.metabolism_activity(f, last["history"], revision="f" * 40)
            self.assertEqual(missing["status"], "unavailable")
            self.assertNotIn("rows", missing)


class Reports(FleetFixture):
    def test_cli_unknown_test_selection_fails_before_running_any_tests(self):
        marker = self.parent.parent / "test-imported"
        commit(self.checkouts / "app", {"tests/test_app.py":
               f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n" + TEST_OK.format(name="app")})
        for selected in ("typo", "app,typo"):
            for list_only in (False, True):
                for strict in (False, True):
                    with self.subTest(selected=selected, list_only=list_only, strict=strict):
                        options = (["--list"] if list_only else []) + (["--check"] if strict else [])
                        out = run_cli(ROOT / "tools/vendor_fleet_plan.py", "test", "--repos", selected, *options,
                                      "--root", self.parent, "--checkouts", self.checkouts, "--format", "json",
                                      python_options=("-S",))
                        self.assertEqual(out.returncode, 2, out.stderr)
                        self.assertIn("unknown test repositories: typo", out.stderr)
                        self.assertEqual(out.stdout, "")
                        self.assertFalse(marker.exists(), "invalid selection must not import or run a known test")

    def test_cli_missing_selected_checkout_preserves_unavailable_and_strict_exit(self):
        (self.checkouts / "app").rename(self.parent.parent / "unavailable-app")
        for list_only in (False, True):
            for strict in (False, True):
                with self.subTest(list_only=list_only, strict=strict):
                    options = (["--list"] if list_only else []) + (["--check"] if strict else [])
                    out = run_cli(ROOT / "tools/vendor_fleet_plan.py", "test", "--repos", "app", *options,
                                  "--root", self.parent, "--checkouts", self.checkouts, "--format", "json",
                                  python_options=("-S",))
                    self.assertEqual(out.returncode, 1 if strict else 0, out.stderr)
                    result = out.json()
                    self.assertEqual(result["counts"]["unavailable"], 1)
                    self.assertEqual(result["counts"]["success"], 0)
                    self.assertEqual(len(result["rows"]), 1)
                    self.assertEqual(result["rows"][0]["status"], "unavailable")
                    self.assertEqual(result["runs"], {"matched": ["test:app"], "missing": [], "unexpected": []})

    def test_report_does_not_carry_old_success_when_current_revision_is_unavailable(self):
        f = self.fleet()
        first = fleet.report(f, tests=fleet.execute(f, fleet.test_jobs(f, fleet.discover(f), repos=["app"])))
        (self.checkouts / "app").rename(self.parent.parent / "unavailable-app")
        f = self.fleet()
        current = fleet.execute(f, fleet.test_jobs(f, fleet.discover(f), repos=["app"]))
        result = fleet.report(f, previous=first, tests=current)
        rows = [r for r in result["rows"] if r["repository"] == "app" and r["kind"] in ("check", "test")]
        self.assertEqual([(r["id"], r["status"]) for r in rows], [("test:app", "unavailable")])
        self.assertEqual(result["counts"]["success"], 0)
        self.assertTrue(any(item["what"] == "test:app" and item["severity"] == "unavailable"
                            for item in result["remaining"]))
        stale = {r["id"]: r for r in result["stale"]}
        self.assertEqual(set(stale), {"check:app", "test:app:tests"})
        for row in stale.values():
            self.assertEqual(row["status"], "success")
            self.assertEqual(row["revision"], self.app)
            self.assertIsNone(row["current_revision"])
            self.assertTrue(row["stale"])
            self.assertEqual(row["carried_from"], first["generated_at"])
        # A restored checkout must not inherit the old unavailable placeholder either.
        (self.parent.parent / "unavailable-app").rename(self.checkouts / "app")
        f = self.fleet()
        current = fleet.execute(f, fleet.test_jobs(f, fleet.discover(f), repos=["app"]))
        recovered = fleet.report(f, previous=result, tests=current)
        rows = [r for r in recovered["rows"] if r["repository"] == "app" and r["kind"] in ("check", "test")]
        self.assertEqual({r["id"]: r["status"] for r in rows},
                         {"check:app": "success", "test:app:tests": "success"})
        self.assertEqual([(r["id"], r["status"]) for r in recovered["stale"]], [("test:app", "unavailable")])

    def test_report_rows_staleness_diff_and_no_machine_paths(self):
        f = self.fleet()
        first = fleet.report(f, tests=fleet.execute(f, fleet.test_jobs(f, fleet.discover(f), repos=["relay"], checks=False)))
        self.assertEqual(first["schema"], fleet.REPORT_SCHEMA)
        self.assertEqual(first["metabolism"]["basis"], "static_dependency_graph")
        self.assertFalse(first["metabolism"]["full_inventory"])
        self.assertTrue(all(row["runtime_calls"] is None for row in first["metabolism"]["rows"]))
        self.assertIn("Repository metabolism: declared delivery (not runtime calls)", fleet.render(first, "markdown"))
        self.assertEqual(set(first["counts"]), set(fleet.STATUSES))
        self.assertTrue(any(r["id"] == "test:relay:tests" and r["status"] == "success" for r in first["rows"]))
        text = json.dumps(first)
        self.assertNotIn(str(self.checkouts), text)
        self.assertNotIn(str(self.parent), text)
        # Same revision: the test row is carried over. Moved revision: it becomes stale, never current.
        carried = fleet.report(self.fleet(), previous=first)
        self.assertTrue(any(r["id"] == "test:relay:tests" and r.get("carried_from") for r in carried["rows"]))
        commit(self.checkouts / "relay", {"README.md": "moved\n"})
        moved = fleet.report(self.fleet(), previous=first)
        self.assertFalse(any(r["id"] == "test:relay:tests" for r in moved["rows"]))
        self.assertTrue(any(r["id"] == "test:relay:tests" and r["stale"] for r in moved["stale"]))
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 3\n"})
        later = fleet.report(self.fleet(), previous=moved)
        self.assertIn({"id": "vendor:app:vendor/tool.py<-tool:tool.py", "from": "skipped", "to": "updated"},
                      later["diff"]["changed"])
        self.assertTrue(any(x["what"] == "📥 tool:tool.py" and x["no"].startswith("FLEET-") for x in later["remaining"]))
        for fmt in ("text", "markdown"):
            self.assertIn("🎯", fleet.render(later, fmt))

    def test_cli_exit_codes_and_formats(self):
        def cli(*args):
            return run_cli(ROOT / "tools/vendor_fleet_plan.py", *args, "--root", str(self.parent),
                           "--checkouts", str(self.checkouts), python_options=("-S",))
        self.assertEqual(cli("graph").returncode, 0)
        self.assertEqual(cli("targets", "--check").returncode, 1)  # hub and stray are insufficient
        out = cli("impact", "tool:tool.py", "--format", "json")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["impact"]["repositories"]["relay"]["indirect"], True)
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        self.assertEqual(cli("plan", "--check").returncode, 1)
        self.assertEqual(cli("test", "--repos", "hub").returncode, 1)
        self.assertEqual(cli("plan", "--at", "nope").returncode, 2)
        # Evidence findings are visible and actionable, but do not redefine the structural graph check.
        commit(self.checkouts / "app", {"vendor.lock.json": lock(row("ghost", "tool.py", "vendor/tool.py", self.tool_v1,
                                                                     b"VALUE = 1\n"))})
        checked = cli("graph", "--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn("unknown-repository", checked.stdout)


class Ontology(FleetFixture):
    def test_node_classes_and_codebook_drive_the_graph(self):
        self.assertEqual([fleet.node_class(n) for n in ("app:", "hub:child/", "app:vendor.lock.json", "app:.github/workflows/ci.yml",
                                                         "app:vendor/tool.py")], ["Repository", "Directory", "Record", "Workflow", "File"])
        self.assertEqual(fleet.UPDATE_KINDS, ("vendor", "launcher", "license"))
        self.assertEqual(len({r[0] for r in fleet.RELATIONS.values()}), len(fleet.RELATIONS))  # one code per relation
        _f, discovery, graph = self.analysed()
        self.assertEqual([f for f in graph["findings"] if f["kind"] in ("shape", "two-sources", "unknown-repository")], [])
        by = {r["repository"]: r for r in discovery["repositories"]}
        self.assertEqual((by["app"]["repository_id"], by["child"]["repository_id"]), (1, 7))

    def test_shapes_find_two_origins_unknown_repositories_and_split_identities(self):
        v1 = b"VALUE = 1\n"
        commit(self.checkouts / "app", {"tools.lock/vendor.lock.json": lock(row("ghost", "tool.py", "vendor/tool.py", self.tool_v1, v1))})
        heads = json.loads((self.checkouts / "hub" / "child-heads.json").read_text())
        heads["heads"][f"{OWNER}/app-renamed"] = {"sha": self.app, "repository_id": 1}
        heads["heads"][f"{OWNER}/relay"] = {"sha": self.relay, "repository_id": 99}
        commit(self.checkouts / "hub", {"child-heads.json": json.dumps(heads)})
        _f, discovery, graph = self.analysed()
        kinds = {(f["kind"], f["repository"]) for f in graph["findings"]}
        self.assertIn(("two-sources", "app"), kinds)  # vendor/tool.py from tool and from ghost
        self.assertIn(("unknown-repository", "ghost"), kinds)
        self.assertIn(("same-repository-two-names", "app"), kinds)  # repository_id 1 as app and app-renamed
        relay = next(r for r in discovery["repositories"] if r["repository"] == "relay")
        self.assertIn("identity conflict: repository_id 2 ≠ 99", relay["reasons"])

    def test_facts_are_lossless_keep_identifiers_and_keep_their_numbers(self):
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        commit(self.checkouts / "stray", {"README.md": "x\n"})
        first = fleet.report(self.fleet())
        packed = first["compression"]
        self.assertTrue(packed["roundtrip"])
        self.assertEqual(packed["missing_identifiers"], [])
        self.assertLess(packed["fact_bytes"], packed["raw_bytes"])
        rows = [r for r in first["rows"] if r["status"] == "updated"]
        self.assertEqual(fleet.expand_facts(fleet.compress_rows(rows)), rows)
        self.assertIn("vendor/tool.py", fleet.kept_identifiers(rows, "nothing here"))
        self.assertEqual(fleet.kept_identifiers([{"target": "a:.github/workflows/ci.yml"}], "a (⚙️ci.yml)"), [])
        item = next(x for x in first["remaining"] if x["what"] == "📥 tool:tool.py")
        self.assertIn("app (vendor/tool.py)", item["detail"])
        number = item["no"]
        new = commit(self.checkouts / "relay", {"README.md": "moved\n"})
        self.assertTrue(new)
        second = fleet.report(self.fleet(), previous=first)
        again = next(x for x in second["remaining"] if x["key"] == item["key"])
        self.assertEqual(again["no"], number)
        used = {x["no"] for x in second["remaining"]}
        self.assertEqual(len(used), len(second["remaining"]))

    def test_jsonld_carries_the_ontology_nodes_and_provenance(self):
        result = fleet.report(self.fleet())
        doc = fleet.to_jsonld(result)
        context, graph = doc["@context"], doc["@graph"]
        for code, *_ in fleet.RELATIONS.values():
            self.assertEqual(context[code]["@type"], "@id")
        terms = {g["@id"]: g for g in graph if g.get("@type") in ("rdfs:Class", "rdf:Property")}
        self.assertEqual(terms[fleet.VOCAB + "vendor"]["subPropertyOf"], "prov:wasDerivedFrom")
        nodes = {g["@id"]: g for g in graph if "repository" in g and g.get("@type") != "Dependency"}
        self.assertEqual(nodes["app/vendor/tool.py"]["vd"], ["tool/tool.py"])
        self.assertEqual(nodes["app/"]["repositoryId"], 1)
        statement = next(g for g in graph if g.get("@type") == "Dependency" and g["target"] == "app/vendor/tool.py")
        self.assertEqual((statement["relation"], statement["assertedBy"], statement["pin"]), ("vd", "app/vendor.lock.json", self.tool_v1))
        text = json.dumps(doc)
        self.assertNotIn(str(self.checkouts), text)
        self.assertNotIn(str(self.parent), text)


class Queries(FleetFixture):
    def document(self):
        heads = json.loads((self.parent / "child-heads.json").read_text())
        heads["heads"][f"{OWNER}/app"]["optional"] = {"previous_names": [f"{OWNER}/old-app"]}
        commit(self.parent, {"child-heads.json": json.dumps(heads)}, "record a previous name")
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        return fleet.to_jsonld(fleet.report(self.fleet()))

    def test_who_resolves_names_previous_names_and_ids(self):
        doc = self.document()
        by_name = fleet.query_who(doc, "app")
        self.assertEqual((by_name[0]["repository"], by_name[0]["repository_id"], by_name[0]["matched_by"]), ("app", 1, "name"))
        self.assertEqual(by_name[0]["previous_names"], ["old-app"])
        self.assertEqual(fleet.query_who(doc, f"{OWNER}/old-app")[0]["matched_by"], "previous name")
        self.assertEqual(fleet.query_who(doc, "7")[0]["repository"], "child")
        self.assertEqual(fleet.query_who(doc, "nobody"), [])

    def test_deps_group_by_relation_and_accept_a_previous_name(self):
        doc = self.document()
        rows = fleet.query_deps(doc, "old-app")
        self.assertEqual([(r["relation"], r["source"], r["target"]) for r in rows if r["relation"] == "vendor"],
                         [("vendor", "tool/tool.py", "app/vendor/tool.py")])
        self.assertTrue(any(r["relation"] == "heads" and r.get("note") for r in rows))
        self.assertEqual(rows[0]["asserted_by"], f"{fleet.PARENT}/child-heads.json")

    def test_facts_filter_by_text_and_severity_and_query_dispatches(self):
        doc = self.document()
        facts = fleet.query_facts(doc, "tool.py")
        self.assertTrue(facts and all(f["no"].startswith("FLEET-") for f in facts))
        self.assertEqual(fleet.query_facts(doc, "tool.py", severity="failure"), [])
        result = fleet.query("facts", "tool", document=doc)
        self.assertEqual((result["schema"], result["kind"], len(result["rows"]) > 0), ("vendor-fleet-query/1", "facts", True))
        with self.assertRaises(ValueError):
            fleet.query("nope", document=doc)
        for fmt in ("text", "markdown", "json"):
            self.assertIn("FLEET-", fleet.render_query(result, fmt))

    def test_cli_reads_a_file_and_exits_1_when_nothing_matches(self):
        doc = self.document()
        path = Path(self.tmp.name) / "fleet.jsonld"
        path.write_text(json.dumps(doc), encoding="utf-8")
        out = run_cli(ROOT / "tools/vendor_fleet_plan.py", "query", "deps", "app", "--graph", str(path), python_options=("-S",))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("tool/tool.py", out.stdout)
        none = run_cli(ROOT / "tools/vendor_fleet_plan.py", "query", "who", "nobody", "--graph", str(path), python_options=("-S",))
        self.assertEqual(none.returncode, 1)


class Worker(unittest.TestCase):
    def test_worker_uses_loader_names_and_name_patterns(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tests").mkdir()
            (Path(tmp) / "tests" / "test_w.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
            out = run_cli(ROOT / "tools/vendor_fleet_plan.py", "unittest-worker",
                          "--start", "tests", "--module", "test_w", "-k", "test_b", python_options=("-I", "-S"), cwd=tmp)
            self.assertEqual(out.returncode, 0, out.stderr)
            summary = json.loads(out.stdout.split(fleet.RESULT_MARK, 1)[1])
            self.assertEqual((summary["run"], summary["selected"]), (1, 1))
            missing = run_cli(ROOT / "tools/vendor_fleet_plan.py", "unittest-worker",
                              "--start", "tests", "--module", "test_missing", python_options=("-I", "-S"), cwd=tmp)
            self.assertEqual(missing.returncode, 1)
            self.assertTrue(json.loads(missing.stdout.split(fleet.RESULT_MARK, 1)[1])["load_errors"])

    def test_only_a_missing_third_party_module_triggers_the_environment_rerun(self):
        self.assertEqual(fleet._missing_package([{"stderr": "ModuleNotFoundError: No module named 'polars'"}]), "polars")
        self.assertIsNone(fleet._missing_package([{"stderr": "ModuleNotFoundError: No module named 'json.missing'"}]))
        self.assertIsNone(fleet._missing_package([{"stdout": "AssertionError: 1 != 2"}]))

    def test_classification_does_not_import(self):
        self.assertEqual(fleet._classify("import unittest\nclass A(unittest.TestCase): pass\n", set()), ("unittest", False))
        self.assertEqual(fleet._classify("import pytest\ndef test_x(): pass\n", set()), ("pytest", True))
        self.assertEqual(fleet._classify("import yaml, unittest\nclass A(unittest.TestCase): pass\n", set()), ("unittest", True))
        self.assertEqual(fleet._classify("import helper, unittest\nclass A(unittest.TestCase): pass\n", {"helper"}),
                         ("unittest", False))


if __name__ == "__main__":
    unittest.main()
