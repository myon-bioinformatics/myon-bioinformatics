"""Offline regressions for heartbeat energy: no API writes or network."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "vendor", ROOT / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import heartbeat_energy as energy  # noqa: E402
import repo_heartbeat as hb  # noqa: E402

REPO = "owner/repository"
WID = 7


def run(number, **overrides):
    return {"id": number, "workflow_id": WID, "head_branch": "main", "status": "completed",
            "event": "push", "conclusion": "success", "run_attempt": 1,
            "head_sha": f"{number:040x}", **overrides}


def ledger(row, joules):
    case = ["tests.test_linkcheck", "test_one", "pass"]
    return {"github_event_sha": row["head_sha"], "acceptance": True, "unsharded_parity": True,
            "run_identity": {"repository": REPO, "run_id": str(row["id"]), "run_attempt": str(row["run_attempt"]),
                             "event": row["event"], "job": "local-ci"},
            "measurement_context": {"scope": energy.SCOPE, "probe_sha256": "a" * 64, "test_source_sha256": "e" * 64,
                                    "dependency_lock_sha256": "d" * 64, "runner_provider_sha256": "f" * 64,
                                    "runner_os": "Linux",
                                    "runner_arch": "X64", "image_os": "ubuntu24", "image_version": "v1",
                                    "python_version": "3.15.0"},
            "runner_cpu_facts": {"cpus": 4, "usable_cpus": 4, "cpu_limit": None},
            "seed": 7, "rounds": 1, "unsharded_oracle": [case], "baseline_check_count": 1,
            "preparation": "excluded from runs; setup", "sample_delay_seconds": 0.02,
            "runs": [{"workers": 1, "energy_time_basis": "cpu", "runner_label": "ubuntu-latest",
                      "vcpus": 4, "vcpus_source": "measured", "child_cpu_seconds": joules, "wall_seconds": 10.0,
                      "estimated_joules": joules, "shards": {"1": [case]}, "outcomes": {"pass": 1}}]}


def provider(exceeded=False):
    api = mock.Mock()
    # Test the consumer's routing rather than duplicating the provider's formula.
    def estimate(runner_label, *, cpu_seconds=None, wall_seconds=None, measured_vcpus):
        return {"estimated_joules": cpu_seconds if cpu_seconds is not None else wall_seconds * measured_vcpus,
                "energy_time_basis": "cpu" if cpu_seconds is not None else "wall", "runner_label": runner_label,
                "vcpus": measured_vcpus, "vcpus_source": "measured"}
    api.ci_energy_estimate.side_effect = estimate
    api.ci_energy_rise_exceeds.return_value = {"exceeded": exceeded, "rise_percent": 20.1 if exceeded else 20,
                                            "threshold_percent": 20}
    return api


class EnergyTest(unittest.TestCase):
    def setUp(self):
        self.previous, self.current = run(10), run(11)
        self.docs = {10: ledger(self.previous, 100), 11: ledger(self.current, 120)}
        self.rows = [self.current, self.previous]
        self.api = provider()
        self.listing_calls = []
        self.member_calls = []

    def listing(self, repo, run_id, **kwargs):
        self.assertEqual(repo, REPO)
        self.assertEqual(kwargs, {"max_items": 100, "max_pages": 1})
        self.listing_calls.append(run_id)
        return {"complete": True, "artifacts": [{"name": energy.ARTIFACT, "artifact_id": run_id,
                 "head_sha": f"{run_id:040x}", "expired": False, "digest": "sha256:" + "b" * 64}]}

    def member(self, repo, artifact_id, member, **kwargs):
        self.assertEqual(kwargs, {"max_bytes": energy.MAX_BYTES})
        self.member_calls.append(artifact_id)
        text = json.dumps(self.docs[artifact_id])
        return {"complete": True, "repository": repo, "run_id": artifact_id, "artifact_id": artifact_id,
                "name": energy.ARTIFACT, "member": member, "head_sha": f"{artifact_id:040x}",
                "text": text, "zip_sha256": "b" * 64, "sha256": hashlib.sha256(text.encode()).hexdigest()}

    def observe(self, *, listing=None, member=None):
        with mock.patch.object(energy.ghi, "request", return_value={"workflow_runs": self.rows}) as request, \
                mock.patch.object(energy.ghi, "artifacts", side_effect=listing or self.listing), \
                mock.patch.object(energy.ghi, "artifact_file", side_effect=member or self.member):
            result = energy.observe(REPO, WID, 20, self.api)
            request.assert_called_once_with("GET", f"repos/{REPO}/actions/workflows/{WID}/runs"
                                            "?branch=main&status=completed&event=push&per_page=5&page=1")
        return result

    def test_boundary_forwarded_and_verified_evidence_retained(self):
        result = self.observe()
        self.assertIsNone(result["reason"])
        self.assertEqual(result["comparison"]["exceeded"], False)
        self.assertEqual(self.api.ci_energy_rise_exceeds.call_args_list,
                         [mock.call(100.0, 120.0, threshold_percent=20),
                          mock.call(40.0, 40.0, threshold_percent=20)])
        self.assertEqual(result["current"]["observation"]["parallel_samples"][0]["median_wall_seconds"], 10.0)
        self.assertEqual(result["current"]["observation"]["basis"], "cpu")
        self.assertEqual(result["current"]["artifact_id"], 11)
        self.assertEqual(result["current"]["zip_sha256"], "b" * 64)
        self.assertEqual(self.listing_calls, [10, 11])
        self.assertEqual(self.member_calls, [10, 11])

    def test_above_boundary_calls_provider_and_heartbeat_uses_same_pair_key(self):
        self.docs[11] = ledger(self.current, 120.1)
        self.api = provider(True)
        result = self.observe()
        self.assertEqual(self.api.ci_energy_rise_exceeds.call_args_list,
                         [mock.call(100.0, 120.1, threshold_percent=20),
                          mock.call(40.0, 40.0, threshold_percent=20)])
        context = {"repository": REPO, "energy_workflow_id": WID, "thresholds": {"ci_energy_rise_percent": 20}}
        with mock.patch.object(energy, "observe", return_value=result):
            first = hb.observe_ci_energy(context)
            second = hb.observe_ci_energy(context)
        self.assertEqual(first["state"], "anomaly")
        self.assertEqual(first["keys"], ["7:10:11"])
        self.assertEqual(first["keys"], second["keys"])
        self.assertEqual(hb.announced("ci-energy-rise", [hb.keys_marker("ci-energy-rise", first["keys"])]),
                         set(first["keys"]))
        self.assertIn("120.1 J", hb.describe("ci-energy-rise", first["subjects"][0], "ignored"))

    def test_faster_wall_and_more_cpu_are_distinct(self):
        self.docs[11] = ledger(self.current, 130)
        self.docs[11]["runs"][0]["wall_seconds"] = 6.0
        self.api.ci_energy_rise_exceeds.side_effect = [
            {"exceeded": True, "rise_percent": 30.0, "threshold_percent": 20},
            {"exceeded": False, "rise_percent": -40.0, "threshold_percent": 20}]
        result = self.observe()
        self.assertIsNone(result["reason"])
        self.assertTrue(result["comparison"]["exceeded"])
        self.assertFalse(result["wall_comparison"]["exceeded"])
        self.assertEqual(result["time"]["saved_wall_seconds"], 4.0)
        self.assertAlmostEqual(result["time"]["speedup"], 10.0 / 6.0)
        self.assertEqual(self.api.ci_energy_rise_exceeds.call_args_list,
                         [mock.call(100.0, 130.0, threshold_percent=20),
                          mock.call(40.0, 24.0, threshold_percent=20)])
        with mock.patch.object(energy, "observe", return_value=result):
            check = hb.observe_ci_energy({"repository": REPO, "energy_workflow_id": WID,
                                          "thresholds": {"ci_energy_rise_percent": 20}})
        self.assertEqual(check["state"], "anomaly")
        self.assertIn("実行時間 10 秒 → 6 秒", hb.describe("ci-energy-rise", check["subjects"][0], "ignored"))

    def test_wall_only_rise_is_reported(self):
        self.docs[11]["runs"][0]["wall_seconds"] = 13.0
        self.api.ci_energy_rise_exceeds.side_effect = [
            {"exceeded": False, "rise_percent": 20.0, "threshold_percent": 20},
            {"exceeded": True, "rise_percent": 30.0, "threshold_percent": 20}]
        result = self.observe()
        self.assertIsNone(result["reason"])
        with mock.patch.object(energy, "observe", return_value=result):
            check = hb.observe_ci_energy({"repository": REPO, "energy_workflow_id": WID,
                                          "thresholds": {"ci_energy_rise_percent": 20}})
        self.assertEqual(check["state"], "anomaly")
        self.assertEqual(check["keys"], ["7:10:11"])

    def test_missing_and_incomparable_are_not_ok_and_do_not_call_comparator(self):
        changes = [
            ("energy_runner_facts_missing", lambda d: d.pop("runner_cpu_facts")),
            ("energy_attempt_identity_missing", lambda d: d.pop("run_identity")),
            ("energy_attempt_identity_mismatch", lambda d: d["run_identity"].update(run_attempt="2")),
            ("energy_runner_context_missing", lambda d: d["measurement_context"].update(image_version=None)),
            ("energy_runner_mismatch", lambda d: d["measurement_context"].update(image_version="v2")),
            ("energy_scope_mismatch", lambda d: d.update(seed=8)),
            ("energy_scope_mismatch", lambda d: d["measurement_context"].update(probe_sha256="c" * 64)),
            ("energy_scope_mismatch", lambda d: d["measurement_context"].update(test_source_sha256="c" * 64)),
            ("energy_basis_scope_mismatch", lambda d: d["runs"][0].update(energy_time_basis="wall")),
            ("energy_runner_count_unverified", lambda d: d["runs"][0].update(vcpus_source="table")),
            ("energy_value_missing_or_invalid", lambda d: d["runs"][0].update(estimated_joules=None)),
            ("energy_wall_time_missing_or_invalid", lambda d: d["runs"][0].pop("wall_seconds")),
            ("energy_wall_time_missing_or_invalid", lambda d: d["runs"][0].update(wall_seconds=0)),
            ("energy_measurement_context_missing", lambda d: d["measurement_context"].pop("dependency_lock_sha256")),
            ("energy_scope_mismatch", lambda d: d["measurement_context"].update(runner_provider_sha256="c" * 64)),
            ("energy_value_missing_or_invalid", lambda d: d["runs"][0].update(estimated_joules=float("nan"))),
            ("energy_estimator_mismatch", lambda d: d["runs"][0].update(estimated_joules=121)),
            ("energy_workload_incomplete", lambda d: d["runs"][0].update(outcomes={"pass": 0})),
        ]
        for reason, change in changes:
            with self.subTest(reason=reason):
                self.docs[11] = ledger(self.current, 120)
                change(self.docs[11])
                result = self.observe()
                self.assertEqual(result["reason"], reason)
                self.assertIsNone(result["comparison"])
        self.api.ci_energy_rise_exceeds.assert_not_called()

    def test_missing_artifact_digest_and_member_identity(self):
        for reason, listing, member in [
            ("energy_artifact_missing", lambda *_a, **_k: {"complete": True, "artifacts": []}, None),
            ("energy_artifact_listing_incomplete", lambda *_a, **_k: {"complete": False}, None),
            ("energy_artifact_digest_mismatch", None, lambda *a, **k: {**self.member(*a, **k), "zip_sha256": "c" * 64}),
            ("energy_artifact_identity_unverified", None, lambda *a, **k: {**self.member(*a, **k), "run_id": 99}),
        ]:
            with self.subTest(reason=reason):
                self.assertEqual(self.observe(listing=listing, member=member)["reason"], reason)
        self.api.ci_energy_rise_exceeds.assert_not_called()

    def test_no_fallback_to_older_run_on_retry_failure_event_or_short_window(self):
        for reason, rows in [
            ("energy_retry_or_attempt_unverified", [run(11, run_attempt=2), run(10), run(9)]),
            ("energy_run_not_successful", [run(11, conclusion="cancelled"), run(10), run(9)]),
            ("energy_event_mismatch", [run(11, event="schedule"), run(10), run(9, event="schedule")]),
            ("energy_observation_window_insufficient", [run(11)]),
        ]:
            with self.subTest(reason=reason):
                self.rows = rows
                self.assertEqual(self.observe()["reason"], reason)
        self.assertEqual(self.listing_calls, [])
        self.api.ci_energy_rise_exceeds.assert_not_called()

    def test_same_wall_basis_can_be_compared_only_after_separate_scope_normalization(self):
        prior = {"basis": "wall", "scope": "verified-retry-ledger/1", "scope_sha256": "a" * 64,
                 "runner": {"label": "ubuntu-latest", "vcpus": 4, "source": "table"}, "estimated_joules": 100}
        current = {**prior, "estimated_joules": 120}
        energy.compare(prior, current, 20, self.api)
        self.api.ci_energy_rise_exceeds.assert_called_once_with(100, 120, threshold_percent=20)
        with self.assertRaisesRegex(energy.Unverified, "energy_basis_mismatch"):
            energy.compare(prior, {**current, "basis": "cpu"}, 20, self.api)
        with self.assertRaisesRegex(energy.Unverified, "energy_scope_mismatch"):
            energy.compare(prior, {**current, "scope": "xray/job/1"}, 20, self.api)
        self.assertEqual(self.api.ci_energy_rise_exceeds.call_count, 1)

    def test_unverified_heartbeat_is_quiet(self):
        context = {"repository": REPO, "energy_workflow_id": WID, "thresholds": {"ci_energy_rise_percent": 20}}
        with mock.patch.object(energy, "observe", return_value={"reason": "energy_artifact_missing"}):
            result = hb.observe_ci_energy(context)
        self.assertEqual((result["state"], result["partial"], result["keys"]), ("unverifiable", True, []))

    def test_real_provider_boundary_when_checked_out(self):
        try:
            import nagoyaction
        except ImportError:
            self.skipTest("existing pinned NagoyAction checkout not on PYTHONPATH")
        base = {"basis": "cpu", "scope": energy.SCOPE, "scope_sha256": "a" * 64,
                "runner": {"label": "ubuntu-latest"}, "estimated_joules": 100}
        self.assertFalse(energy.compare(base, {**base, "estimated_joules": 120}, 20, nagoyaction)["exceeded"])
        self.assertTrue(energy.compare(base, {**base, "estimated_joules": 120.000001}, 20, nagoyaction)["exceeded"])


if __name__ == "__main__":
    unittest.main()
