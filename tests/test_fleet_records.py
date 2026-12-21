"""Evidence layer (fleet_records + vendor_fleet_plan impact/why/reverify) on synthetic local repositories.

Each test states a judgement the layer must get right — not how it is computed: what a change reaches, on which
record that rests, what must be retested or rechecked, and what stays unknown. Standard library only, no network.
Set FLEET_CHECKOUTS to a directory of real clones to also run the cross-repository check at the end.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_vendor_fleet_graph import FleetFixture, commit, fleet  # noqa: E402

import fleet_records as records  # noqa: E402
from vendor_sync import follow_main_tree_matches

GIF = b"GIF89a" + b"\x01\x00\x01\x00\x00\x00\x00" + b"\x3b"
PROPOSITIONS = '''[[proposition]]
id = "P1"
statement = "a"
if = [{ col = "x", op = ">", value = 0 }]

[[proposition]]
id = "P2"
statement = "b"
if = [{ col = "y", op = ">", value = 0 }]
'''


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def judged(pid, at, data, code, verdict, counterexamples=0):
    return {"recorded_at": at, "id": pid, "definition_sha256": "d" * 64, "data_sha256": sha(data), "code_version": code,
            "objection": False, "forms": {"original": {"verdict": verdict, "n": 10, "counterexamples": counterexamples}}}


def receipt(image, **extra):
    data = {"schema": "btk-evidence-gif/2", "gif": "browser.gif", "bytes": len(image), "sha256": sha(image), "recorded": "2026-11-01",
            "commit": "a" * 40, "shots": [{"label": "home", "url": "/site/index.html", "status": "pass"}], "summary": {"pass": 1, "fail": 0}}
    data.update(extra)
    return json.dumps(data)


class OntoActivityEvidence(FleetFixture):
    def setUp(self):
        super().setUp()
        from types import SimpleNamespace
        self.SimpleNamespace = SimpleNamespace
        source = b"def compare_condition(): return True\n"
        self.pin = commit(self.checkouts / "PythDRagoras", {"pythlib/conditions.py": source})
        blob = fleet.git_blob(source)
        row = {"repository": "myon-bioinformatics/PythDRagoras", "ref": "main",
               "commit": self.pin, "source": "pythlib/conditions.py",
               "destination": "vendor/pythdragoras_conditions.py",
               "blob_sha": blob, "sha256": sha(source)}
        self.head = commit(self.checkouts / "ONTO", {
            row["destination"]: source,
            "vendor.lock.json": json.dumps({"schema": "vendor-lock/1", "files": [row]}),
        })
        self.local = fleet.Fleet(self.parent, self.checkouts)
        self.repository = "myon-bioinformatics/ONTO"
        self.run_receipt = {"schema": "gh-identity-run/1", "repository": self.repository,
                    "run_id": 51, "attempt": 1, "head_sha": self.head,
                    "event": "push", "status": "completed", "conclusion": "success"}
        self.job = {"name": "consumer (3.15)", "job_id": 71, "run_id": 51, "attempt": 1,
                    "head_sha": self.head, "status": "completed", "conclusion": "success",
                    "steps": [{"name": name, "conclusion": "success"} for name in
                              ("Test all API roles once and publish native JUnit",
                               "Preserve raw JUnit (including failed tests)")]}
        self.jobs = {"schema": "gh-identity-jobs/1", "repository": self.repository,
                     "run_id": 51, "attempt": 1, "complete": True, "count": 1, "jobs": [self.job]}
        self.activity = {"basis": "cpython_trace_call_events", "scope": "test_onto_path_current_thread",
                         "consumer": self.repository, "provider": row["repository"],
                         "source": row["source"], "destination": row["destination"],
                         "provider_revision": self.pin, "blob_sha": blob, "sha256": row["sha256"],
                         "function_entries": 7, "resumable_entries": 3}
        self.doc = {"schema": "onto-resolver-coverage/1", "python": "3.15.2",
                    "specialist_activity": self.activity}
        self.selected = {"artifact_id": 91, "name": "junit-py3.15", "expired": False,
                         "head_sha": self.head, "digest": "sha256:" + "a" * 64}
        self.listing = {"schema": "gh-identity-artifacts/1", "repository": self.repository,
                        "run_id": 51, "complete": True, "count": 1, "artifacts": [self.selected]}

    def member(self):
        content = json.dumps(self.doc)
        return {"schema": "gh-identity-artifact-file/1", "repository": self.repository,
                "run_id": 51, "head_sha": self.head, "artifact_id": 91, "name": "junit-py3.15",
                "member": "onto-resolver-coverage.json", "complete": True, "text": content,
                "sha256": sha(content), "zip_sha256": "a" * 64}

    def verify(self, **overrides):
        args = dict(fleet=self.local, run=self.run_receipt, jobs=self.jobs, listing=self.listing,
                    artifact=self.member(), run_id=51, python="3.15")
        return records.onto_activity_receipt(**dict(args, **overrides))

    def test_real_historical_bytes_and_single_runtime_are_preserved(self):
        # A later main update must not be substituted for the observed SHA.
        commit(self.checkouts / "PythDRagoras", {"pythlib/conditions.py": "changed\n"})
        outcome = self.verify()
        self.assertEqual(outcome["status"], "success", outcome)
        self.assertEqual(outcome["activity"], self.activity)
        self.assertEqual(outcome["python"], "3.15.2")
        self.assertEqual(outcome["artifact_id"], 91)
        self.assertEqual(outcome["attempt"], 1)
        self.assertNotIn("runtime_calls", outcome)

    def test_reject_wrong_run_attempt_artifact_and_digest(self):
        for changes in (
            {"run": dict(self.run_receipt, attempt=2)},
            {"run": dict(self.run_receipt, conclusion="failure")},
            {"jobs": dict(self.jobs, jobs=[dict(self.job, attempt=2)])},
            {"jobs": dict(self.jobs, jobs=[dict(self.job, steps=[])])},
            {"listing": dict(self.listing, complete=False)},
            {"listing": dict(self.listing, artifacts=[self.selected, self.selected], count=2)},
            {"listing": dict(self.listing, artifacts=[dict(self.selected, expired=True)])},
            {"artifact": dict(self.member(), head_sha="f" * 40)},
            {"artifact": dict(self.member(), zip_sha256="b" * 64)},
            {"artifact": dict(self.member(), sha256="b" * 64)},
            {"python": "3.12"},
        ):
            with self.subTest(changes=changes):
                result = self.verify(**changes)
                self.assertEqual(result["status"], "unavailable", result)
                self.assertNotIn("activity", result)

    def test_invalid_or_unattributable_counts_do_not_become_zero(self):
        for key, value in (("function_entries", True), ("resumable_entries", -1),
                           ("provider_revision", "f" * 40), ("sha256", "f" * 64),
                           ("destination", "other.py")):
            old = self.activity[key]
            self.activity[key] = value
            try:
                result = self.verify()
                self.assertEqual(result["status"], "unavailable", result)
                self.assertNotIn("activity", result)
            finally:
                self.activity[key] = old

    def test_acquisition_delegates_and_checks_run_did_not_change(self):
        from unittest.mock import Mock
        class IdentityError(Exception):
            pass
        identity = self.SimpleNamespace(
            Error=IdentityError, run=Mock(side_effect=[self.run_receipt, self.run_receipt]),
            jobs=Mock(return_value=self.jobs), artifacts=Mock(return_value=self.listing),
            artifact_file=Mock(return_value=self.member()),
        )
        # Local Git fixtures remain offline even when the acquisition flag is set.
        self.assertEqual(fleet.collect_onto_activity(self.local, 51, python="3.15",
                                                    identity=identity)["status"], "unavailable")
        identity.run.assert_not_called()
        from unittest.mock import patch
        with patch.object(self.local, "fetch", True):
            result = fleet.collect_onto_activity(self.local, 51, python="3.15", identity=identity)
        self.assertEqual(result["status"], "success", result)
        identity.artifact_file.assert_called_once_with(self.repository, 91, "onto-resolver-coverage.json",
                                                       max_bytes=1_000_000, timeout=30)
        identity.run.side_effect = [self.run_receipt, dict(self.run_receipt, attempt=2)]
        with patch.object(self.local, "fetch", True):
            result = fleet.collect_onto_activity(self.local, 51, python="3.15", identity=identity)
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("activity", result)


class OntoActivityWindow(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        self.Mock = Mock
        self.local = SimpleNamespace(fetch=True)
        self.repository = "myon-bioinformatics/ONTO"
        self.start, self.end = "2020-01-01", "2020-01-03"
        self.rows = [{"run_id": rid, "attempt": 1, "workflow_id": 8,
                      "head_sha": str(rid) * 40, "head_branch": "main", "event": "push",
                      "status": "completed", "conclusion": "success",
                      "created_at": f"2020-01-0{rid}T01:00:00Z"} for rid in (1, 2)]
        self.discovery = {"schema": "gh-identity-workflow-runs/1", "repository": self.repository,
                          "workflow_id": 8, "workflow_path": ".github/workflows/ci.yml",
                          "complete": True, "truncated": False, "count": 2, "runs": self.rows,
                          "filters": {"branch": "main", "event": "push", "head_sha": None,
                                      "created_from": self.start + "T00:00:00Z",
                                      "created_before": self.end + "T00:00:00Z"}}
        class IdentityError(Exception):
            pass
        self.identity = SimpleNamespace(Error=IdentityError,
                                       workflow_run_discovery=Mock(return_value=self.discovery))
        self.receipts = [self.receipt(row) for row in self.rows]
        self.collect = Mock(side_effect=self.receipts)

    def receipt(self, row):
        return {"status": "success", "repository": self.repository, "run_id": row["run_id"],
                "head_sha": row["head_sha"], "attempt": 1, "python_series": "3.15",
                "scope": "test_onto_path_current_thread", "artifact_id": row["run_id"] + 20,
                "created_at": row["created_at"],
                "activity": {"provider": "myon-bioinformatics/PythDRagoras",
                             "function_entries": row["run_id"] * 7, "resumable_entries": 3}}

    def evaluate(self, **options):
        return fleet.collect_onto_window(self.local, self.start, self.end, python="3.15",
                                         identity=self.identity, collect=self.collect, **options)

    def test_complete_window_uses_each_run_once_in_selected_environment(self):
        report = self.evaluate()
        self.assertEqual(report["status"], "success", report)
        self.assertEqual((report["expected_runs"], report["observed_runs"]), (2, 2))
        self.assertEqual((report["function_entries"], report["resumable_entries"]), (21, 6))
        self.assertEqual(report["observations"], self.receipts)
        self.assertEqual(self.identity.workflow_run_discovery.call_count, 2)
        self.assertEqual([call.args[1] for call in self.collect.call_args_list], [1, 2])
        self.assertTrue(all(call.kwargs["python"] == "3.15" for call in self.collect.call_args_list))
        self.assertNotIn("runtime_calls", report)

    def test_incomplete_receipt_or_failed_attempt_never_yields_window_total(self):
        self.collect.side_effect = [self.receipts[0], {"run_id": 2, "status": "unavailable"}]
        result = self.evaluate()
        self.assertEqual(result["status"], "partial")
        self.assertEqual((result["expected_runs"], result["observed_runs"]), (2, 1))
        self.assertIsNone(result["function_entries"])
        self.rows[1]["attempt"] = 2
        self.collect.reset_mock(side_effect=True)
        self.collect.return_value = self.receipts[0]
        result = self.evaluate()
        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["resumable_entries"])
        self.collect.assert_called_once()

    def test_incomplete_duplicate_or_out_of_window_listing_is_rejected(self):
        for listing in (
            dict(self.discovery, complete=False, truncated=True),
            dict(self.discovery, runs=[self.rows[0], self.rows[0]]),
            dict(self.discovery, runs=[self.rows[0], dict(self.rows[1], created_at=self.end + "T00:00:00Z")]),
            dict(self.discovery, filters=dict(self.discovery["filters"], branch="other")),
        ):
            self.identity.workflow_run_discovery.return_value = listing
            result = self.evaluate()
            self.assertEqual(result["status"], "unavailable", result)
            self.assertIsNone(result["function_entries"])
        self.collect.assert_not_called()

    def test_empty_window_is_not_observed_zero_and_offline_does_not_fetch(self):
        self.identity.workflow_run_discovery.return_value = dict(self.discovery, runs=[], count=0)
        report = self.evaluate()
        self.assertEqual(report["status"], "empty")
        self.assertEqual(report["expected_runs"], 0)
        self.assertIsNone(report["function_entries"])
        self.collect.assert_not_called()
        self.identity.workflow_run_discovery.reset_mock()
        self.local.fetch = False
        self.assertEqual(self.evaluate()["status"], "unavailable")
        self.identity.workflow_run_discovery.assert_not_called()

    def test_duplicate_artifact_and_changed_listing_are_rejected(self):
        self.collect.side_effect = [self.receipts[0], dict(self.receipts[1], artifact_id=21)]
        result = self.evaluate()
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["function_entries"])
        self.collect.side_effect = self.receipts
        changed = dict(self.discovery, runs=[self.rows[0], dict(self.rows[1], attempt=2)])
        self.identity.workflow_run_discovery.side_effect = [self.discovery, changed]
        result = self.evaluate()
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["function_entries"])


class CorpusIdentity(unittest.TestCase):
    def test_generic_implementations_are_not_exposed_locally(self):
        self.assertFalse(hasattr(records, "key_report"))
        self.assertFalse(hasattr(records, "relation_cycles"))

    def test_corpus_identity_includes_entries_without_id(self):
        class EmptyFleet:
            def files(self, *_args):
                return []
        rel = records.Relations()
        records._corpus(rel, EmptyFleet(), "repo", "rev", "cases.json", [{"id": "a"}, {"source_file": "b.xml"}], {})
        identity = rel.coverage["repo"]["corpus:cases.json"]["identity"]["id"]
        self.assertEqual((identity["verdict"], identity["missing"]), ("incomplete", 1))


class CorpusLedger(unittest.TestCase):
    @staticmethod
    def collect(data, *, extra=None):
        fixture = "tests/fixtures/"
        paths = {
            fixture + "junit_corpus/cases/a.xml": None,
            fixture + "junit_corpus/golden/a.out": None,
            fixture + "junit_corpus/classification.json": b'[{"id":"legacy","xml":"cases/a.xml","run_id":99}]',
            fixture + "unrelated.jsonl": b'not a corpus',
            **(extra or {}),
        }
        if data is not ...:
            paths[records.CORPUS_LEDGER] = data

        class PartialTree:
            def files(self, *_args):
                return paths

            def blobs_local(self, _repo):
                return False

            def prefetch(self, _repo, _rev, files):
                assert not any("/cases/" in path or "/golden/" in path for path in files)

            def read(self, _repo, _rev, path):
                assert path in (records.CORPUS_LEDGER, fixture + "junit_corpus/classification.json")
                return paths[path]

        discovery = {"repositories": [{"repository": "lab", "category": "target", "revision": "fixed"}]}
        return records.collect(PartialTree(), discovery, [], registry_path="unused")

    def test_projects_only_xml_and_does_not_fetch_goldens(self):
        rows = [
            {"id": "shared", "repo": "myon-bioinformatics/old", "run_id": 5, "attempt": 2,
             "xml": "cases/a.xml", "golden": "golden/a.out", "artifact": "junit"},
            {"id": "shared", "data": "cases/a.jsonl", "run_id": 5, "source_file": "b\u2028c"},
        ]
        result = self.collect(("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)).encode())
        coverage = result["coverage"]["lab"]
        corpus = coverage["corpus:" + records.CORPUS_LEDGER]
        self.assertEqual((corpus["cases"], corpus["non_junit_rows"], corpus["read"]), (1, 1, 0))
        self.assertEqual(corpus["identity"]["id"]["collisions"], 0)
        self.assertEqual(corpus["goldens"], "not_collected")
        self.assertNotIn("corpus:" + records.CORPUS_CLASSIFICATION, coverage)
        observed, derived = (next(e for e in result["relations"] if e["kind"] == kind)
                             for kind in ("observed_in", "derived_from"))
        self.assertEqual(observed["source"], "old:actions/runs/5/attempts/2")
        self.assertEqual(observed["target"], "lab:tests/fixtures/junit_corpus/cases/a.xml")
        self.assertEqual(derived["target"], "lab:tests/fixtures/junit_corpus/golden/a.out")
        self.assertEqual(derived["lock"], "lab:" + records.CORPUS_LEDGER)
        self.assertNotIn("classification", derived.get("value", {}))

    def test_invalid_or_unacquired_new_ledger_never_uses_stale_classification(self):
        for data, state in ((None, "not_collected"), (b'{"id":"a","xml":"../a.xml"}\n', "unverifiable"),
                            (b'{"xml":"a","data":"b"}\n', "unverifiable"), (b"[]\n", "unverifiable")):
            with self.subTest(data=data):
                result = self.collect(data)
                self.assertEqual(result["coverage"]["lab"]["corpus:" + records.CORPUS_LEDGER]["state"], state)
                self.assertFalse(result["relations"])
        historical = self.collect(...)
        self.assertEqual(historical["coverage"]["lab"]["corpus:" + records.CORPUS_CLASSIFICATION]["cases"], 1)


class EvidenceFixture(FleetFixture):
    """The tool → app → relay chain plus a research ledger (lab), a browser receipt (web) and generated files (gen)."""

    def setUp(self):
        super().setUp()
        self.season, self.other = "season rows\n", "other rows\n"
        lab = self.checkouts / "lab"
        self.lab_v1 = commit(lab, {"cycles/c1/propositions.toml": PROPOSITIONS, "README.md": "lab\n",
                                   "cycles/c1/outputs/season.jsonl": self.season, "cycles/c1/outputs/other.jsonl": self.other})
        ledger = [judged("P1", "2026-10-01T00:00:00+00:00", self.season, self.lab_v1, "Refuted", counterexamples=3),
                  judged("P1", "2026-10-02T00:00:00+00:00", self.season, self.lab_v1, "Supported"),
                  judged("P2", "2026-10-02T00:00:00+00:00", self.other, self.lab_v1, "Inconclusive")]
        commit(lab, {"cycles/c1/outputs/ledger.jsonl": "".join(json.dumps(r) + "\n" for r in ledger)})
        commit(self.checkouts / "web", {"docs/evidence/browser.json": receipt(GIF), "docs/evidence/browser.gif": GIF,
                                        "site/index.html": "<p>home</p>\n"})
        commit(self.checkouts / "gen", {"scripts/make.py": "print('x')\n", "docs/out.md": "<!-- Generated by `scripts/make.py` -->\n",
                                        "docs/bad.md": "Generated by scripts/gone.py — do not edit\n",
                                        "tests/test_make.py": "import unittest\nimport make\n"})

    def graph(self, **kwargs):
        f = self.fleet()
        recs = fleet.load_records(f)
        discovery = fleet.discover(f, recs)
        return f, discovery, fleet.build_graph(f, discovery, recs, **kwargs)

    def _tests_of(self, f, discovery):
        revisions = {r["repository"]: r["revision"] for r in discovery["repositories"] if r["revision"]}
        return lambda repo, paths: records.tests_for(f, repo, revisions[repo], [p for p in paths if p in f.files(repo, revisions[repo])])


class ImpactAndBasis(EvidenceFixture):
    def test_root_entry_review_uses_existing_graph_without_executing_candidates(self):
        # A root tool without a catalog or consumer still deserves a review.
        revision = commit(self.checkouts / "app", {
            "app.py": 'raise AssertionError("not safe to execute")\n',
            "tests/test_app.py": "import app\n",
            ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: python app.py --help\n",
            "tests/test_mention.py": '# app.py is only a mention\n',
        })
        _f, _d, graph = self.graph()
        coverage = graph["evidence"]["coverage"]
        row, = coverage["app"]["entry_points"]["entries"]
        self.assertEqual((row["path"], row["revision"], row["state"]),
                         ("app.py", revision, "reference_observed"))
        self.assertEqual(row["execution"], "not_checked")
        self.assertEqual(row["standalone"], "not_checked")
        self.assertEqual({(r["path"], r["method"]) for r in row["references"]}, {
            ("tests/test_app.py", "ast-import"), (".github/workflows/ci.yml", "workflow"),
            ("tests/test_mention.py", "text-mention"),
        })
        self.assertIn(("app:app.py", "app:tests/test_app.py"),
                      {(e["source"], e["target"]) for e in graph["evidence"]["relations"]})
        tool, = coverage["tool"]["entry_points"]["entries"]
        consumer, = [r for r in tool["declared_consumers"] if r["repository"] == "app"]
        self.assertEqual((consumer["lock"], consumer["revision"], consumer["pin"]),
                         ("app:vendor.lock.json", revision, self.tool_v1))
        self.assertEqual(tool["execution"], "not_checked")

    def test_root_entry_review_distinguishes_missing_reference_and_mention(self):
        commit(self.checkouts / "app", {"app.py": "VALUE = 1\n"})
        _f, _d, graph = self.graph()
        row, = graph["evidence"]["coverage"]["app"]["entry_points"]["entries"]
        self.assertEqual(row["state"], "no_reference_observed")
        self.assertEqual(row["references"], [])
        commit(self.checkouts / "app", {"tests/test_app.py": "# app.py\n"})
        _f, _d, graph = self.graph()
        row, = graph["evidence"]["coverage"]["app"]["entry_points"]["entries"]
        self.assertEqual(row["state"], "mention_only")
        self.assertEqual(row["execution"], "not_checked")

    def test_entry_review_preserves_unavailable_repository_state(self):
        discovery = {"repositories": [
            {"repository": "unfetched", "category": "insufficient", "revision": None},
            {"repository": "excluded", "category": "excluded", "revision": None},
        ]}
        coverage = records.collect(None, discovery, [])["coverage"]
        self.assertEqual(coverage["unfetched"]["entry_points"],
                         {"state": "not_collected", "entries": []})
        self.assertNotIn("excluded", coverage)

    def test_direct_and_indirect_consumers_carry_their_lock_pin_and_registration(self):
        _f, _d, graph = self.graph()
        view = fleet.impact(graph, ["tool:tool.py"])["view"]
        by = {a["repository"]: a for a in view["affected"]}
        self.assertTrue(by["app"]["direct"])
        self.assertFalse(by["relay"]["direct"])  # reached through app's copy
        basis = {b["node"]: b for b in view["basis"]}
        app = basis["app:vendor/tool.py"]
        self.assertEqual((app["lock"], app["pin"], app["registered"]), ("app:vendor.lock.json", self.tool_v1, True))
        self.assertEqual(basis["relay:vendor/tool.py"]["from"], "app:vendor/tool.py")
        self.assertEqual(basis["stray:vendor/tool.py"]["registered"], False)  # a lock the registry does not know

    def test_no_test_link_is_reported_as_unregistered_until_one_exists(self):
        f, d, graph = self.graph()
        view = fleet.impact(graph, ["tool:tool.py"], tests=self._tests_of(f, d))["view"]
        self.assertIn("app:vendor/tool.py", view["unregistered"])
        commit(self.checkouts / "app", {"tests/test_tool.py": "import unittest\nfrom vendor import tool\n"})
        f, d, graph = self.graph()
        view = fleet.impact(graph, ["tool:tool.py"], tests=self._tests_of(f, d))["view"]
        self.assertNotIn("app:vendor/tool.py", view["unregistered"])
        self.assertIn({"test": "app:tests/test_tool.py", "for": "app:vendor/tool.py", "method": "ast-import", "basis": "observed"},
                      view["retest"])

    def test_changed_data_or_definition_selects_only_the_judgements_built_on_it(self):
        _f, _d, graph = self.graph()
        ledger = "lab:cycles/c1/outputs/ledger.jsonl"

        def rechecked(node):
            return sorted(r["record"] for r in fleet.impact(graph, [node])["view"]["recheck"] if r["kind"] == "derived_from")
        self.assertEqual(rechecked("lab:cycles/c1/outputs/season.jsonl"), [f"{ledger}#P1@2026-10-02T00:00:00+00:00"])
        self.assertEqual(rechecked("lab:cycles/c1/outputs/other.jsonl"), [f"{ledger}#P2@2026-10-02T00:00:00+00:00"])
        self.assertEqual(rechecked("lab:cycles/c1/propositions.toml#P2"), [f"{ledger}#P2@2026-10-02T00:00:00+00:00"])

    def test_an_unrelated_change_asks_for_nothing(self):
        _f, _d, graph = self.graph()
        reach = fleet.impact(graph, ["lab:README.md"])
        self.assertEqual((reach["rows"], reach["view"]["recheck"], reach["view"]["retest"]), ([], [], []))

    def test_generator_change_reaches_its_output_and_a_missing_generator_is_a_finding(self):
        _f, _d, graph = self.graph()
        rows = fleet.impact(graph, ["gen:scripts/make.py"])["rows"]
        self.assertIn(("gen:docs/out.md", "produced_by"), [(r["node"], r["kind"]) for r in rows])
        self.assertIn(("gen:scripts/make.py", "gen:tests/test_make.py"),
                      [(e["source"], e["target"]) for e in graph["evidence"]["relations"] if e["kind"] == "tested_by"])
        found = {(f["kind"], f["subject"]) for f in graph["evidence"]["findings"]}
        self.assertIn(("generator-missing", "docs/bad.md"), found)

    def test_pins_compare_against_the_repository_they_name(self):
        tool = (self.checkouts / "tool" / "tool.py").read_bytes()
        bundle = {"schema": 1, "sha256": {"season": sha(self.season), "lost": "e" * 64}}
        receipt_doc = {"files": [
            {"repository": f"{fleet.OWNER}/tool", "revision": self.tool_v1, "path": "tool.py", "git_blob": fleet.git_blob(tool)},
            {"repository": f"{fleet.OWNER}/tool", "revision": self.tool_v1, "path": "gone.py", "sha256": "f" * 64},
            {"path": "install-results.json", "sha256": "0" * 64}]}
        commit(self.checkouts / "lab", {"cycles/c1/input-bundles/v1.json": json.dumps(bundle),
                                        "docs/evidence/source-receipt.json": json.dumps(receipt_doc)})
        _f, _d, graph = self.graph()
        relations = graph["evidence"]["relations"]
        into = {(e["source"], e["method"], e["compare"]) for e in relations if e["target"] == "lab:cycles/c1/input-bundles/v1.json"}
        self.assertEqual(into, {("lab:cycles/c1/outputs/season.jsonl", "sha256-index", "match")})  # a logical name, found by hash
        into = {(e["source"], e["compare"], e.get("pin")) for e in relations if e["target"] == "lab:docs/evidence/source-receipt.json"}
        self.assertEqual(into, {("tool:tool.py", "match", self.tool_v1)})
        cover = graph["evidence"]["coverage"]["lab"]
        self.assertEqual((cover["record:cycles/c1/input-bundles/v1.json"]["unknown"], cover["record:docs/evidence/source-receipt.json"]["unknown"]),
                         (1, 2))  # the lost hash and the gone path stay unknown; the package file is no finding
        found = {(f["kind"], f["subject"]) for f in graph["evidence"]["findings"]}
        self.assertIn(("pinned-path-gone", "docs/evidence/source-receipt.json#tool:gone.py"), found)
        self.assertFalse([f for f in found if "install-results" in f[1]])
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 3\n"})
        _f, _d, graph = self.graph()
        self.assertIn(("tool:tool.py", "different"), {(e["source"], e["compare"]) for e in graph["evidence"]["relations"]
                                                     if e["target"] == "lab:docs/evidence/source-receipt.json"})

    def test_why_walks_back_to_the_records_a_verdict_rests_on(self):
        _f, _d, graph = self.graph()
        basis = fleet.why(graph["evidence"]["relations"], "lab:cycles/c1/outputs/ledger.jsonl#P1")
        sources = {(r["kind"], r["source"]) for r in basis["rows"]}
        judgement = "lab:cycles/c1/outputs/ledger.jsonl#P1@2026-10-02T00:00:00+00:00"
        self.assertIn(("supports", judgement), sources)
        self.assertIn(("derived_from", "lab:cycles/c1/outputs/season.jsonl"), sources)
        self.assertIn(("derived_from", "lab:cycles/c1/propositions.toml#P1"), sources)


class StatesAndHistory(EvidenceFixture):
    def test_a_moved_commit_with_the_same_content_is_not_called_different_content(self):
        commit(self.checkouts / "tool", {"LICENSE": "MIT (reworded)\n"})  # tool.py itself unchanged
        f, d, graph = self.graph()
        rows = {r["id"]: r for r in fleet.plan_updates(f, graph, d)["rows"]}
        app = rows["vendor:app:vendor/tool.py<-tool:tool.py"]
        self.assertEqual((app["status"], app["content"], app["commit"], app["compatibility"]),
                         ("skipped", "match", "different", "not_assessed"))
        commit(self.checkouts / "tool", {"tool.py": "VALUE = 2\n"})
        f, d, graph = self.graph()
        app = {r["id"]: r for r in fleet.plan_updates(f, graph, d)["rows"]}["vendor:app:vendor/tool.py<-tool:tool.py"]
        self.assertEqual((app["status"], app["content"], app["state"], app["compatibility"]),
                         ("updated", "different", "pending", "not_assessed"))  # a difference, not a verdict

    def test_definition_comparison_follows_the_toml_entry_not_the_file(self):
        commit(self.checkouts / "lab", {"cycles/c1/propositions.toml": PROPOSITIONS.replace('"y", op = ">"', '"y", op = "<"')})
        _f, _d, graph = self.graph()
        compare = {e["target"].split("#")[1].split("@")[0]: e["compare"] for e in graph["evidence"]["relations"]
                   if e["kind"] == "derived_from" and e["source"].endswith(("#P1", "#P2"))}
        self.assertEqual(compare, {"P1": "match", "P2": "different"})

    def test_a_newer_verdict_keeps_the_older_counterexamples(self):
        _f, _d, graph = self.graph()
        edge = next(e for e in graph["evidence"]["relations"] if e["kind"] == "derived_from" and e["source"].endswith("#P1"))
        self.assertEqual(edge["value"]["verdict"], "Supported")
        self.assertEqual([h["verdict"] for h in edge["value"]["history"]], ["Refuted", "Supported"])
        self.assertEqual(edge["value"]["rows_with_counterexamples"], 1)
        p2 = next(e for e in graph["evidence"]["relations"] if e["kind"] == "derived_from" and e["source"].endswith("#P2"))
        self.assertEqual(p2["state"], "pending")  # inconclusive: no supports, no contradicts
        self.assertFalse([e for e in graph["evidence"]["relations"] if e["kind"] in ("supports", "contradicts") and "#P2" in e["target"]])

    def test_receipt_layers_are_separate_checks(self):
        layers = records.receipt_layers(json.loads(receipt(GIF)), GIF, "b" * 40)
        self.assertEqual(layers, {"exists": "success", "digest": "match", "format": "success", "operation": "success",
                                  "visual": "not_collected", "commit": "different"})
        broken = b"PK" + GIF[2:]
        layers = records.receipt_layers(json.loads(receipt(broken)), broken, "a" * 40)
        self.assertEqual((layers["digest"], layers["format"], layers["operation"], layers["commit"]),
                         ("match", "failure", "success", "same"))  # recorded faithfully, still not an image
        failed = json.loads(receipt(GIF))
        failed["shots"][0]["status"] = "fail"
        self.assertEqual(records.receipt_layers(failed, GIF)["operation"], "failure")
        self.assertEqual(records.receipt_layers({"shots": []}, None),
                         {"exists": "failure", "digest": "unknown", "format": "not_collected", "operation": "not_collected",
                          "visual": "not_collected", "commit": "unknown"})

    def test_receipt_in_a_repository_links_its_image_and_page(self):
        _f, _d, graph = self.graph()
        edges = {(e["kind"], e["source"]) for e in graph["evidence"]["relations"] if e["target"] == "web:docs/evidence/browser.json"}
        self.assertIn(("verified_by", "web:docs/evidence/browser.gif"), edges)
        self.assertIn(("derived_from", "web:site/index.html"), edges)
        self.assertEqual(graph["evidence"]["coverage"]["web"]["receipt:docs/evidence/browser.json"]["visual"], "not_collected")

    def test_states_stay_distinct(self):
        self.assertEqual(records.ci_state("b" * 40, [])["state"], "not_collected")
        self.assertEqual(records.ci_state("b" * 40, [{"head_sha": "b" * 40, "name": "t", "run_id": 1, "attempt": 1,
                                                      "status": "in_progress", "conclusion": None}])["state"], "running")
        self.assertEqual(records.ci_state("b" * 40, [{"head_sha": "b" * 40, "name": "t", "run_id": 1, "attempt": 1,
                                                      "status": "completed", "conclusion": "weird"}])["state"], "unverifiable")
        self.assertEqual(set(records.STATES), {"not_collected", "running", "success", "failure", "not_applicable", "unverifiable", "pending"})


class RunsAndPullRequests(unittest.TestCase):
    def test_old_head_success_is_not_used_for_the_new_head(self):
        runs = [{"head_sha": "a" * 40, "name": "ci", "run_id": 1, "attempt": 1, "status": "completed", "conclusion": "success"}]
        state = records.ci_state("b" * 40, runs)
        self.assertEqual((state["state"], state["other_heads"]), ("not_collected", 1))

    def test_a_retry_keeps_the_first_failure_and_jobs_stay_separate(self):
        head = "c" * 40
        runs = [{"head_sha": head, "name": "py3.11", "run_id": 9, "attempt": 1, "status": "completed", "conclusion": "failure"},
                {"head_sha": head, "name": "py3.11", "run_id": 9, "attempt": 2, "status": "completed", "conclusion": "success"},
                {"head_sha": head, "name": "py3.12", "run_id": 9, "attempt": 2, "status": "completed", "conclusion": "success"}]
        state = records.ci_state(head, runs)
        self.assertEqual((state["state"], state["retried_after_failure"], len(state["attempts"])), ("success", True, 3))
        runs.append({"head_sha": head, "name": "windows", "run_id": 10, "attempt": 1, "status": "completed", "conclusion": "failure"})
        self.assertEqual(records.ci_state(head, runs)["state"], "failure")

    def test_equal_numbers_in_two_repositories_and_a_renamed_repository(self):
        rel = records.Relations()
        snapshot = {"generated_at": "2026-11-09T00:00:00+00:00", "records": [
            {"id": "app#5", "kind": "pr", "head_sha": "1" * 40, "depends_on": ["tool#5"], "checks": []},
            {"id": "relay#5", "kind": "pr", "head_sha": "2" * 40, "depends_on": [], "checks": []},
            {"id": "app-old#6", "kind": "pr", "head_sha": "3" * 40, "depends_on": ["app#5"], "checks": []}]}
        names = records.canonical_names({"repositories": [
            {"repository": "app", "previous_names": ["myon-bioinformatics/app-old"]}, {"repository": "tool"}, {"repository": "relay"}]})
        records.pr_relations(rel, snapshot, names)
        edges = sorted((e["source"], e["target"]) for e in rel.edges)
        self.assertEqual(edges, [("app:#5", "app:#6"), ("tool:#5", "app:#5")])
        self.assertEqual(rel.coverage["relay"]["pr:#5"]["ci"], "not_collected")  # no check rows observed for its head

    def test_check_rows_of_the_current_head_give_the_pr_its_ci_state(self):
        rel = records.Relations()
        head = "4" * 40
        snapshot = {"records": [{"id": "app#7", "kind": "pr", "head_sha": head, "depends_on": [], "checks": [
            {"name": "py3.11", "status": "completed", "conclusion": "failure", "url": "https://github.com/o/app/actions/runs/11/job/1"},
            {"name": "py3.12", "status": "completed", "conclusion": "success", "url": "https://github.com/o/app/actions/runs/11/job/2"}]}]}
        records.pr_relations(rel, snapshot, {"app": "app"})
        self.assertEqual(rel.coverage["app"]["pr:#7"], {"head_sha": head, "ci": "failure"})

    def test_expected_runs_without_a_result_are_not_success(self):
        compared = records.compare_runs(["check:a", "test:a:tests", "test:b"], [{"id": "check:a"}, {"id": "extra"}])
        self.assertEqual(compared["missing"], [{"id": "test:a:tests", "state": "not_collected"}, {"id": "test:b", "state": "not_collected"}])
        self.assertEqual(compared["unexpected"], ["extra"])


    def test_heartbeat_distinguishes_missing_due_from_not_expected_or_unavailable(self):
        head = "d" * 40
        discovery = {"schema": "gh-identity-workflow-runs/1", "repository": "owner/repo",
                     "workflow_id": 42, "filters": {"branch": "main", "head_sha": head, "event": "push"},
                     "runs": [], "count": 0, "complete": True, "truncated": False}
        def check(doc=discovery, **kwargs):
            options = dict(expected=True, overdue=True, complete_from_start=True)
            options.update(kwargs)
            return records.ci_heartbeat("owner/repo", 42, head, doc, **options)
        self.assertEqual(check()["reason"], "expected_run_missing")
        self.assertEqual(check()["priority"], "critical")
        self.assertEqual(check(overdue=False)["state"], "pending")
        self.assertEqual(check(expected=False)["state"], "not_applicable")
        self.assertEqual(check(expected=None)["reason"], "expectation_unknown")
        for doc in (None, dict(discovery, complete=False, truncated=True),
                    dict(discovery, repository="owner/other"), dict(discovery, workflow_id=43),
                    dict(discovery, filters=dict(discovery["filters"], head_sha="a" * 40))):
            self.assertEqual(check(doc)["state"], "unverifiable")
            self.assertIsNone(check(doc)["priority"])
        self.assertEqual(check(complete_from_start=False)["reason"], "observation_incomplete")

    def test_heartbeat_never_uses_pr_other_workflow_or_old_head(self):
        head = "d" * 40
        row = {"workflow_id": 42, "run_id": 7, "attempt": 1, "head_branch": "main",
               "head_sha": head, "event": "push", "status": "completed", "conclusion": "success"}
        discovery = {"schema": "gh-identity-workflow-runs/1", "repository": "owner/repo",
                     "workflow_id": 42, "filters": {"branch": "main", "head_sha": head, "event": "push"},
                     "count": 1, "complete": True, "truncated": False}
        def check(*rows):
            return records.ci_heartbeat("owner/repo", 42, head,
                       dict(discovery, runs=list(rows), count=len(rows)),
                       expected=True, overdue=True, complete_from_start=True)
        self.assertEqual(check(row)["state"], "success")
        for invalid in (dict(row, event="pull_request"), dict(row, workflow_id=43),
                        dict(row, head_sha="a"*40), dict(row, head_branch="other"),
                        dict(row, attempt=None)):
            self.assertEqual(check(invalid)["reason"], "run_identity_unverified")
        self.assertEqual(check(row, row)["reason"], "duplicate_run_identity")
        self.assertEqual(check(dict(row, status="in_progress", conclusion=None))["state"], "running")
        self.assertEqual(check(dict(row, conclusion="failure"))["priority"], "urgent")
        for conclusion in ("cancelled", "neutral", "skipped"):
            out = check(dict(row, conclusion=conclusion))
            self.assertEqual((out["reason"], out["priority"]), ("required_verification_missing", "critical"))
        retried = check(dict(row, conclusion="failure"), dict(row, attempt=2))
        self.assertEqual(retried["state"], "success")
        self.assertTrue(retried["retried_after_failure"])
        self.assertEqual(len(retried["attempts"]), 2)

    def test_follow_main_tree_identity_is_not_a_direct_ci_success(self):
        head, tree = "d" * 40, "e" * 40
        proof = {"schema": "follow-main/1", "status": "pushed", "pushed": True,
                 "check_runs": 1, "final_commit_sha": head, "validated_tree_sha": tree,
                 "final_tree_sha": tree}
        self.assertTrue(follow_main_tree_matches(head, tree, proof))
        for key, value in (("schema", "other/1"), ("status", "unchanged"), ("pushed", 1),
                           ("check_runs", 0), ("check_runs", True), ("final_commit_sha", "c"*40),
                           ("validated_tree_sha", "f"*40), ("final_tree_sha", None)):
            self.assertFalse(follow_main_tree_matches(head, tree, dict(proof, **{key: value})))
        self.assertFalse(follow_main_tree_matches(head, tree, None))
        self.assertFalse(follow_main_tree_matches(head, "bad", proof))
        self.assertEqual(records.ci_state(head, [])["state"], "not_collected")


class ShapesCyclesLimits(unittest.TestCase):
    def test_duplicate_and_missing_references_and_wrong_shapes_are_findings(self):
        class Tree:  # the minimum Fleet surface the corpus adapter reads
            def files(self, repo, rev):
                return {"c/classification.json": None, "c/cases/a.xml": None, "c/golden/a.out": None}

            def read(self, repo, rev, path):
                return b"FOUND: x\nNOT FOUND: y\nHINT: z\n"
        rel = records.Relations()
        items = [{"id": "a", "repo": "x/r", "run_id": 1, "xml": "cases/a.xml", "golden": "golden/a.out"},
                 {"id": "a", "repo": "x/r", "run_id": 2, "xml": "cases/a.xml", "golden": "golden/a.out"},
                 {"id": "b", "repo": "x/r", "run_id": 3, "xml": "cases/missing.xml"}]
        records._corpus(rel, Tree(), "lab", "r", "c/classification.json", items, {})
        result = rel.result()
        kinds = {(f["kind"], f["subject"]) for f in result["findings"]}
        self.assertIn(("duplicate-id", "c/classification.json#a"), kinds)
        self.assertIn(("missing-reference", "c/classification.json#b"), kinds)
        runs = sorted(e["source"] for e in result["relations"] if e["kind"] == "observed_in")
        self.assertEqual(runs, ["x/r:actions/runs/1", "x/r:actions/runs/2"])  # same message, two runs: two observations
        golden = next(e for e in result["relations"] if e["kind"] == "derived_from")
        self.assertEqual({k: golden["value"][k] for k in ("found", "not_found", "hint")}, {"found": 1, "not_found": 1, "hint": 1})
        wrong = [{"kind": "observed_in", "source": "lab:file.txt", "target": "lab:x.xml", "lock": "lab:c.json"}]
        self.assertEqual([f["kind"] for f in fleet.check_shapes(wrong, {"repositories": [{"repository": "lab"}]})], ["shape"])

    def test_corpus_distinguishes_repeats_from_other_ids_collisions(self):
        class EmptyFleet:
            def files(self, *_args):
                return []

        rows = [{"id": "repeat", "source_file": "same.xml"}] * 2
        for index in range(7):  # More collisions than the five displayed examples.
            rows.extend({"id": f"conflict-{index}", "source_file": source}
                        for source in ("first.xml", "second.xml"))
        rel = records.Relations()
        records._corpus(rel, EmptyFleet(), "repo", "rev", "cases.json", rows, {})
        findings = {f["subject"]: f for f in rel.findings
                    if f["kind"] in ("repeated-entry", "duplicate-id")}
        self.assertEqual(findings["cases.json#repeat"]["kind"], "repeated-entry")
        self.assertIn("identical fields", findings["cases.json#repeat"]["detail"])
        for index in range(7):
            self.assertEqual(findings[f"cases.json#conflict-{index}"]["kind"], "duplicate-id")
            self.assertIn("different fields", findings[f"cases.json#conflict-{index}"]["detail"])
        identity = rel.coverage["repo"]["corpus:cases.json"]["identity"]["id"]
        self.assertEqual((identity["repeats"], identity["collisions"]), (1, 7))

    def test_cycles_are_reported_and_the_rest_is_still_walked(self):
        relations = [{"kind": "derived_from", "source": "a:x", "target": "a:y", "lock": "a:r"},
                     {"kind": "derived_from", "source": "a:y", "target": "a:x", "lock": "a:r"},
                     {"kind": "derived_from", "source": "b:p", "target": "b:q", "lock": "b:r"}]
        observed = records.Relations()
        for edge in relations:
            observed.add(edge["kind"], edge["source"], edge["target"], edge["lock"], method="ledger")
        self.assertEqual(observed.result()["cycles"], [["a:x", "a:y", "a:x"]])
        graph = {"edges": [], "prefixes": {}, "evidence": {"relations": relations}}
        self.assertEqual([r["node"] for r in fleet.impact(graph, ["a:x"])["rows"]], ["a:y"])
        self.assertEqual([r["node"] for r in fleet.impact(graph, ["b:p"])["rows"]], ["b:q"])

    def test_cycle_witness_limit_preserves_all_evidence(self):
        observed = records.Relations()
        for index in reversed(range(7)):
            node = f"a:{index}"
            observed.add("derived_from", node, node, "a:receipt", method="ledger")
        observed.add("derived_from", "b:input", "b:output", "b:receipt", method="ledger")
        result = observed.result()
        self.assertEqual(result["cycles"], [[f"a:{i}", f"a:{i}"] for i in range(5)])
        self.assertEqual((len(result["relations"]), result["dropped"], result["findings"]), (8, 0, []))

    def test_hypotheses_are_candidates_not_reverification(self):
        relations = [{"kind": "derived_from", "source": "w:", "target": "a:receipt.json", "lock": "a:receipt.json", "basis": "hypothesis"}]
        reach = fleet.impact({"edges": [], "prefixes": {}, "evidence": {"relations": relations}}, ["w:"])
        self.assertEqual((reach["rows"], [c["node"] for c in reach["view"]["candidates"]]), ([], ["a:receipt.json"]))

    def test_output_is_deterministic_and_capped(self):
        def build(limit):
            rel = records.Relations(limit)
            for n in (3, 1, 2):
                rel.add("derived_from", f"a:in{n}", "a:out", "a:r", method="sha256")
            return rel.result()
        self.assertEqual(json.dumps(build(10)), json.dumps(build(10)))
        capped = build(2)
        self.assertEqual(([e["source"] for e in capped["relations"]], capped["dropped"]), (["a:in1", "a:in2"], 1))


class Compatibility(EvidenceFixture):
    def test_partial_corpus_collision_reaches_audit_and_retains_coverage(self):
        from scripts.build_audit_pages import split_fleet
        class EmptyFleet:
            def files(self, *_args):
                return []
        rel = records.Relations()
        rows = [{"id": "a", "source_file": "one.xml"}, {"id": "a", "source_file": "two.xml"}, {}]
        records._corpus(rel, EmptyFleet(), "lab", "rev", "cases.json", rows, {})
        result = fleet.report(self.fleet())
        edges = list(result["graph"]["edges"])
        result["graph"]["evidence"] = rel.result()
        todo = fleet.remaining(result)
        self.assertTrue(any(r["key"] == "duplicate-id:lab:cases.json#a" for r in todo))
        section, document = split_fleet(result)
        identity = section["graph"]["evidence"]["coverage"]["lab"]["corpus:cases.json"]["identity"]["id"]
        self.assertEqual((identity["verdict"], identity["collisions"], identity["missing"]), ("collides", 1, 1))
        self.assertTrue(any(f["kind"] == "duplicate-id" for f in section["graph"]["evidence"]["findings"]))
        self.assertEqual(result["graph"]["edges"], edges)
        json.dumps(document)  # evidence and dependency output remain JSON serializable

    def test_cli_impact_keeps_its_fields_and_exit_code_and_no_evidence_restores_the_old_graph(self):
        out = Path(self.tmp.name) / "impact.json"
        argv = ["impact", "--root", str(self.parent), "--checkouts", str(self.checkouts), "--format", "json", "--out", str(out)]
        with open(os.devnull, "w") as sink:
            stdout, sys.stdout = sys.stdout, sink
            try:
                code = fleet.main(argv + ["tool:tool.py"])
            finally:
                sys.stdout = stdout
        result = json.loads(out.read_text())
        self.assertEqual(code, 0)
        self.assertLessEqual({"changed", "rows", "repositories", "unknown"}, set(result["impact"]))
        self.assertTrue(set(r["status"] for r in fleet.plan_updates(*self._plan_args())["rows"]) <= set(fleet.STATUSES))
        f, d, plain = self.graph(evidence=False)
        _f, _d, full = self.graph()
        self.assertNotIn("evidence", plain)
        self.assertEqual(plain["edges"], full["edges"])  # evidence never changes the dependency edges or their order
        self.assertEqual(plain["order"], full["order"])

    def _plan_args(self):
        f, d, g = self.graph()
        return f, g, d

    def test_jsonld_answers_why_and_reverify_without_checkouts(self):
        f = self.fleet()
        result = fleet.report(f)
        document = json.loads(json.dumps(fleet.to_jsonld(result)))
        why = fleet.query("why", "lab:cycles/c1/outputs/ledger.jsonl#P1", document=document)["rows"]
        self.assertIn("supports", {r["relation"] for r in why})
        again = fleet.query("reverify", "lab:cycles/c1/outputs/season.jsonl", document=document)["rows"]
        self.assertIn("recheck", {r["answer"] for r in again})
        self.assertEqual(json.dumps(fleet.to_jsonld(fleet.report(self.fleet())))[:0], "")  # rebuilds without error


@unittest.skipUnless(os.environ.get("FLEET_CHECKOUTS"), "set FLEET_CHECKOUTS to a directory of real clones")
class RealCheckouts(unittest.TestCase):
    """Real records across repositories: the shared launcher reaches consumers with their locks and tests."""

    def test_launcher_change_reaches_consumers_with_basis_and_tests(self):
        f = fleet.Fleet(fleet.ROOT, os.environ["FLEET_CHECKOUTS"])
        recs = fleet.load_records(f)
        discovery = fleet.discover(f, recs)
        graph = fleet.build_graph(f, discovery, recs)
        view = fleet.impact(graph, ["py_launch.cjs"])["view"]
        self.assertTrue(any(b["kind"] == "launcher" and b.get("lock", "").endswith("vendor.lock.json") for b in view["basis"]))
        self.assertTrue(view["retest"])
        kinds = graph["evidence"]["kinds"]
        self.assertTrue({"tested_by", "derived_from"} <= set(kinds))



class CITimingTests(unittest.TestCase):
    def inputs(self):
        identity = {"repository": "o/r", "run_id": 7, "attempt": 2}
        run = dict(identity, schema="gh-identity-run/1", head_sha="a" * 40,
                   event="push", status="completed", conclusion="success")
        def job(job_id, start, end):
            stamp = lambda sec: f"2026-12-03T00:00:{sec:02d}Z"
            return {"job_id": job_id, "run_id": 7, "attempt": 2, "head_sha": "a" * 40,
                    "created_at": stamp(0), "started_at": stamp(start), "completed_at": stamp(end),
                    "status": "completed", "conclusion": "success",
                    "steps": [{"number": 1, "status": "completed", "conclusion": "success",
                               "started_at": stamp(start), "completed_at": stamp(end)}]}
        obs = dict(identity, schema="gh-identity-jobs/1", complete=True, count=3,
                   jobs=[job(1, 5, 20), job(2, 10, 30),
                         dict(job(3, 0, 0), conclusion="skipped")])
        return run, obs

    def timing(self, run, obs):
        return records.ci_timing("o/r", "a" * 40, "push", 7, 2, run, obs)

    def test_parallel_jobs_are_not_wall_time_and_skipped_excluded(self):
        run, obs = self.inputs()
        out = self.timing(run, obs)
        self.assertEqual(out["state"], "observed")
        self.assertEqual(out["actual_jobs"], 2)
        self.assertEqual(out["sum_measured_job_seconds"], 35)
        self.assertEqual(out["job_span_seconds"], 25)
        self.assertEqual(out["jobs"][0]["created_to_start_seconds"], 5)
        self.assertEqual(out["jobs"][1]["steps"][0]["execution_seconds"], 20)
        self.assertIsNone(out["jobs"][2]["execution_seconds"])

    def test_missing_reversed_and_running_measurements_are_partial(self):
        run, obs = self.inputs()
        del obs["jobs"][0]["created_at"]
        del obs["jobs"][0]["steps"][0]["started_at"]
        obs["jobs"][1]["completed_at"] = "2026-12-03T00:00:01Z"
        out = self.timing(run, obs)
        self.assertEqual(out["state"], "partial")
        self.assertIsNone(out["job_span_seconds"])
        self.assertEqual(out["sum_measured_job_seconds"], 15)
        self.assertFalse(out["complete_step_timing"])
        self.assertFalse(out["complete_created_to_start_timing"])
        run["status"] = "in_progress"
        obs["jobs"][0]["status"] = "in_progress"
        self.assertIsNone(self.timing(run, obs)["sum_measured_job_seconds"])

    def test_end_of_day_input_preserves_timing_availability(self):
        for stamp in ("2026-12-00T24:00:00Z", "2026-12-01T00:00:00Z"):
            with self.subTest(stamp=stamp):
                run, obs = self.inputs()
                job = obs["jobs"][0]
                job.update(created_at="2026-12-01T00:00:00Z", started_at=stamp,
                           completed_at="2026-12-01T00:00:20Z")
                job["steps"][0].update(started_at=stamp, completed_at=job["completed_at"])
                try:
                    datetime.fromisoformat(stamp)
                except ValueError:
                    seconds, state = None, "partial"
                else:
                    seconds, state = 20, "observed"
                out = self.timing(run, obs)
                self.assertEqual(out["state"], state)
                self.assertEqual(out["complete_job_timing"], seconds is not None)
                self.assertEqual(out["jobs"][0]["execution_seconds"], seconds)
                self.assertEqual(out["jobs"][0]["steps"][0]["execution_seconds"], seconds)

    def test_parallel_review_preserves_identity_and_partial_coverage(self):
        run, obs = self.inputs()
        first = self.timing(run, obs)
        run2, obs2 = self.inputs()
        run2["run_id"], obs2["run_id"] = 8, 8
        for row in obs2["jobs"]:
            row["run_id"] = 8
        del obs2["jobs"][0]["steps"][0]["started_at"]
        second = records.ci_timing("o/r", "a" * 40, "push", 8, 2, run2, obs2)
        missing = dict(first, repository="o/other", run_id=9, state="unverifiable",
                       jobs=[])
        excluded = dict(first, repository="o/outside", run_id=10)
        out = records.parallel_review([second, excluded, first, missing],
            allowed_repositories={"o/r", "o/other"}, min_seconds=15)
        self.assertEqual(out["excluded_count"], 1)
        self.assertNotIn("outside", json.dumps(out))
        self.assertFalse(out["complete_supplied_reports"])
        self.assertEqual([(r["run_id"], r["job_id"], r["execution_seconds"])
                          for r in out["job_candidates"]],
                         [(7, 2, 20), (8, 2, 20), (7, 1, 15), (8, 1, 15)])
        self.assertEqual([(r["run_id"], r["job_id"]) for r in out["step_candidates"]],
                         [(7, 2), (8, 2), (7, 1)])
        self.assertEqual(next(r for r in out["coverage"] if r["run_id"] == 8)["unknown_steps"], 1)
        self.assertEqual(next(r for r in out["coverage"] if r["run_id"] == 9)["state"], "unverifiable")
        only = records.parallel_review([first], allowed_repositories={"o/r"}, min_seconds=15)
        self.assertTrue(only["complete_supplied_reports"])
        self.assertEqual(only["job_candidates"][0]["head_sha"], "a" * 40)

    def test_parallel_review_rejects_ambiguous_and_invalid_inputs(self):
        run, obs = self.inputs()
        first = self.timing(run, obs)
        with self.assertRaisesRegex(ValueError, "duplicate timing"):
            records.parallel_review([first, first], allowed_repositories={"o/r"})
        first["jobs"][0]["execution_seconds"] = float("nan")
        with self.assertRaisesRegex(ValueError, "execution seconds"):
            records.parallel_review([first], allowed_repositories={"o/r"})
        with self.assertRaises(ValueError):
            records.parallel_review([], allowed_repositories={"o/r"}, min_seconds=0)
        self.assertFalse(records.parallel_review([], allowed_repositories={"o/r"})["complete_supplied_reports"])

    def test_wrong_attempt_head_partial_page_and_duplicate_id_are_unverifiable(self):
        for defect in ("attempt", "head", "page", "duplicate"):
            with self.subTest(defect=defect):
                run, obs = self.inputs()
                if defect == "attempt": obs["attempt"] = 1
                if defect == "head": obs["jobs"][0]["head_sha"] = "b" * 40
                if defect == "page": obs["count"] = 4
                if defect == "duplicate": obs["jobs"][1]["job_id"] = 1
                self.assertEqual(self.timing(run, obs)["state"], "unverifiable")

    def test_existing_positive_discovery_row_avoids_another_run_read(self):
        run, obs = self.inputs()
        row = {k: v for k, v in run.items() if k not in ("schema", "repository")}
        row.update(workflow_id=11, head_branch="main")
        discovery = {"schema": "gh-identity-workflow-runs/1", "repository": "o/r",
                     "workflow_id": 11, "count": 1, "complete": False, "runs": [row],
                     "filters": {"head_sha": "a" * 40, "event": "push", "branch": "main"}}
        out = self.timing(discovery, obs)
        self.assertEqual(out["state"], "observed")
        self.assertEqual(out["run_source"], "workflow_run_discovery")
        self.assertFalse(out["discovery_complete"])
        self.assertEqual(out["job_span_seconds"], self.timing(run, obs)["job_span_seconds"])
        for defect in ("filter", "branch", "duplicate", "count", "attempt"):
            with self.subTest(defect=defect):
                bad = json.loads(json.dumps(discovery))
                if defect == "filter": bad["filters"]["event"] = "pull_request"
                if defect == "branch": bad["runs"][0]["head_branch"] = "topic"
                if defect == "duplicate":
                    bad["runs"].append(dict(bad["runs"][0]))
                    bad["count"] = 2
                if defect == "count": bad["count"] = 2
                if defect == "attempt": bad["runs"][0]["attempt"] = 1
                self.assertEqual(self.timing(bad, obs)["state"], "unverifiable")


class JUnitTimingReceiptTests(unittest.TestCase):
    def fixture(self):
        row = {"report_id": "junit-" + "f" * 64, "cases": 573, "timed_cases": 573,
               "missing_duration": 0, "invalid_duration": 0, "under_10ms": 507,
               "case_seconds": 19.627, "complete": True, "producer_attempt": None,
               "slow_cases": [{"case": "PRIVATE INPUT LABEL", "seconds": 1.96}] +
                             [{"case": f"PRIVATE CASE {i}", "seconds": 0.1} for i in range(19)]}
        return {"schema": "erroroadrunner-junit-timing/1", "unit": "seconds",
                "scope": "reported_testcase_durations_not_wall_clock", "repository": "o/r",
                "commit_sha": "a" * 40, "run_id": "7", "collection_attempt": "2",
                "complete": True, "provider_available": True, "collection_complete": True,
                "producer_attempts_verified": False, "errors": [], "missing_reports": [],
                "reports": [row]}

    def receipt(self, doc, **updates):
        text = json.dumps(doc)
        return {"repository": "o/r", "head_sha": "a" * 40, "run_id": 7,
                "artifact_id": 17, "member": "timing.json", "complete": True,
                "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest(), **updates}

    def observe(self, artifact):
        return records.ci_junit_timing_receipt(artifact, repository="o/r", head_sha="a" * 40,
                                               run_id=7, attempt=2)

    def test_real_shape_retains_counts_without_claiming_producer_attempt(self):
        out = self.observe(self.receipt(self.fixture()))
        self.assertEqual(out["state"], "recorded")
        self.assertEqual(out["collection_attempt"], 2)
        self.assertFalse(out["producer_attempts_verified"])
        self.assertEqual(out["reports"][0]["case_seconds"], 19.627)
        self.assertEqual(out["reports"][0]["slow_case_timing_state"], "recorded")
        self.assertEqual(out["reports"][0]["slow_case_seconds"], [1.96] + [0.1] * 19)
        self.assertNotIn("PRIVATE", json.dumps(out))

    def test_partial_collection_is_not_success_and_missing_is_not_zero(self):
        doc = self.fixture()
        doc.update(complete=False, collection_complete=False, missing_reports=["private/path"])
        row = doc["reports"][0]
        row.update(cases=1, timed_cases=0, missing_duration=1, under_10ms=0, case_seconds=None,
                   complete=False, slow_cases=[])
        out = self.observe(self.receipt(doc))
        self.assertEqual(out["state"], "partial")
        self.assertEqual(out["missing_reports_count"], 1)
        self.assertIsNone(out["reports"][0]["case_seconds"])
        self.assertEqual(out["reports"][0]["slow_case_timing_state"], "recorded")
        self.assertEqual(out["reports"][0]["slow_case_seconds"], [])
        self.assertNotIn("private/path", json.dumps(out))

    def test_rank_absence_and_invalid_rank_do_not_claim_measured_cases(self):
        for defect in ("absent", "null", "short", "long", "reversed", "negative", "nan",
                       "boolean", "missing_seconds", "sum_exceeds_total"):
            with self.subTest(defect=defect):
                doc = self.fixture()
                row = doc["reports"][0]
                ranked = row["slow_cases"]
                if defect == "absent": row.pop("slow_cases")
                if defect == "null": row["slow_cases"] = None
                if defect == "short": ranked.pop()
                if defect == "long": ranked.append(dict(ranked[-1]))
                if defect == "reversed": ranked.reverse()
                if defect == "negative": ranked[-1]["seconds"] = -1
                if defect == "nan": ranked[0]["seconds"] = float("nan")
                if defect == "boolean": ranked[0]["seconds"] = True
                if defect == "missing_seconds": ranked[0].pop("seconds")
                if defect == "sum_exceeds_total": ranked[0]["seconds"] = 20
                result = self.observe(self.receipt(doc))["reports"][0]
                self.assertEqual(result["case_seconds"], 19.627)
                self.assertIsNone(result["slow_case_seconds"])
                self.assertEqual(result["slow_case_timing_state"],
                                 "not_collected" if defect == "absent" else "unverifiable")

    def test_full_rank_must_account_for_measured_sum_and_fast_count(self):
        for seconds, fast in ((2.0, 0), (3.0, 1)):
            with self.subTest(seconds=seconds, fast=fast):
                doc = self.fixture()
                doc["reports"][0].update(cases=2, timed_cases=2, under_10ms=fast, case_seconds=3,
                    slow_cases=[{"seconds": seconds - 1}, {"seconds": 1}])
                row = self.observe(self.receipt(doc))["reports"][0]
                self.assertEqual(row["slow_case_timing_state"], "unverifiable")
                self.assertIsNone(row["slow_case_seconds"])

    def test_rank_retains_measured_zero_and_ties_without_case_labels(self):
        doc = self.fixture()
        doc["reports"][0].update(cases=3, timed_cases=3, under_10ms=3, case_seconds=0,
                                 slow_cases=[{"case": "PRIVATE", "seconds": 0}] * 3)
        result = self.observe(self.receipt(doc))["reports"][0]
        self.assertEqual(result["slow_case_timing_state"], "recorded")
        self.assertEqual(result["slow_case_seconds"], [0, 0, 0])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_mismatched_and_malformed_receipts_fail_closed(self):
        for defect in ("digest", "attempt", "commit", "artifact", "count", "duplicate", "nan", "flags"):
            with self.subTest(defect=defect):
                doc = self.fixture()
                fields = {}
                if defect == "digest": fields["sha256"] = "0" * 64
                if defect == "attempt": doc["collection_attempt"] = "1"
                if defect == "commit": doc["commit_sha"] = "b" * 40
                if defect == "artifact": fields["run_id"] = 8
                if defect == "count": doc["reports"][0]["timed_cases"] = 572
                if defect == "duplicate": doc["reports"].append(dict(doc["reports"][0]))
                if defect == "nan": doc["reports"][0]["case_seconds"] = float("nan")
                if defect == "flags": doc["complete"] = False
                with self.assertRaises(ValueError): self.observe(self.receipt(doc, **fields))


if __name__ == "__main__":
    unittest.main()

