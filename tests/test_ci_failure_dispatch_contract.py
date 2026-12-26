"""Stdlib contract checks for declarative reusable CI failure handoff."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/reusable-junit-identity.yml"
DISPATCHER = ROOT / "scripts/ci_failure_handoff.py"
COMMANDS = {
    "Select single-artifact layout": "select-layout",
    "Download exact raw report": "download-artifact",
    "Import bounded reports": "import-reports",
    "Investigate failing reports": "investigate-junit",
    "Investigate incomplete CI evidence": "investigate-setup",
    "Prepare repair handoff": "prepare-handoff",
    "Pack declared JSON artifacts": "pack-declared-artifacts",
}


class SharedHandoffContract(unittest.TestCase):
    def test_workflow_declares_dispatch_instead_of_embedding_processing(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        for name, command in COMMANDS.items():
            marker = "      - name: " + name + "\n"
            self.assertEqual(workflow.count(marker), 1, name)
            lane = workflow.split(marker, 1)[1].split("\n      - name: ", 1)[0]
            self.assertIn("run: python -S shared-collector/scripts/ci_failure_handoff.py " + command, lane)
            self.assertNotIn("python - <<'PY'", lane)
        self.assertEqual(workflow.count("run: python -S shared-collector/scripts/ci_failure_handoff.py"), 7)
        checkout = workflow.split("      - name: Checkout shared CI handoff dispatcher\n", 1)[1]
        checkout = checkout.split("\n      - name: ", 1)[0]
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", checkout)
        self.assertIn("repository: ${{ job.workflow_repository }}", checkout)
        self.assertIn("ref: ${{ job.workflow_sha }}", checkout)
        self.assertNotIn("github.event", checkout)
        self.assertNotIn("ref: main", checkout)
        self.assertIn("sparse-checkout: |", checkout)
        for path in ("/scripts/ci_failure_handoff.py", "/tools/ci_setup_junit.py", "/vendor/gh_identity.py", "/vendor/cli_args.py"):
            self.assertIn(path, checkout)
        self.assertIn("persist-credentials: false", checkout)
        self.assertIn("sparse-checkout-cone-mode: false", checkout)
        permissions = workflow.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(permissions.splitlines(), ["  contents: read", "  actions: read"])

    def test_dedicated_collector_covers_dispatcher_and_contract_changes(self):
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        pull, push = lane.split("\n  pull_request:\n", 1)[1].split("\n  push:\n", 1)
        push = push.split("\npermissions:\n", 1)[0]
        contract = "tests/test_ci_failure_dispatch_contract.py"
        for trigger in (pull, push):
            self.assertIn('- "scripts/ci_failure_handoff.py"', trigger)
            self.assertIn('- "tools/ci_setup_junit.py"', trigger)
            self.assertIn(f'- "{contract}"', trigger)
        self.assertIn(f"tests/test_junit_collection.py {contract} --junitxml=", lane)

    def test_collector_lane_producer_writes_receipt_and_collector_verifies_it(self):
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        producer = lane.split("\n  test:\n", 1)[1].split("\n  collect:\n", 1)[0]
        step = producer.split("      - name: Record producer receipt\n", 1)[1].split("\n      - name: ", 1)[0]
        # The producer records its own check-run ID; the collector never supplies it.
        self.assertIn("PRODUCER_JOB_ID: ${{ job.check_run_id }}", step)
        self.assertIn("run: python -S scripts/ci_failure_handoff.py producer-receipt", step)
        self.assertIn("if: always()", step)
        self.assertIn("continue-on-error: true", step)
        upload = producer.split("      - name: Preserve raw JUnit\n", 1)[1]
        self.assertIn("build/producer-receipt.json", upload)
        self.assertLess(producer.index("Record producer receipt"), producer.index("Preserve raw JUnit"))
        workflow = WORKFLOW.read_text(encoding="utf-8")
        importer = workflow.split("      - name: Import bounded reports\n", 1)[1].split("\n      - name: ", 1)[0]
        self.assertIn(":shared-collector/vendor", importer)
        self.assertIn("GH_TOKEN: ${{ github.token }}", importer)
        self.assertNotIn("producer-receipt", workflow)

    def test_recovery_writer_belongs_to_the_same_parent_revision(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        investigator = workflow.split("      - name: Fetch failure investigator\n", 1)[1].split("\n      - name: ", 1)[0]
        self.assertNotIn("ci_setup_junit.py", investigator)
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        self.assertNotIn("/scripts/ci_setup_junit.py", lane)
        self.assertNotIn("/vendor/ci_setup_junit.py", lane)
        self.assertIn('Path(__file__).resolve().parents[1] / "tools/ci_setup_junit.py"', DISPATCHER.read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "tools/ci_setup_junit.py").is_file())

    def test_dispatcher_has_no_implicit_fallback_for_unknown_command(self):
        result = subprocess.run(
            [sys.executable, "-S", str(DISPATCHER), "unexpected-operation"],
            capture_output=True, text=True, check=False, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Expected one of:", result.stderr)

    def test_artifact_layout_preserves_single_name_and_invalid_fallback(self):
        cases = (
            ('["junit-python/report.xml"]', "junit-python"),
            ('["one/a.xml","two/b.xml"]', ""),
            ("not-json", ""),
            ('["../escape.xml"]', ""),
        )
        for value, expected in cases:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "outputs"
                env = {**os.environ, "EXPECTED_REPORTS": value, "GITHUB_OUTPUT": str(output)}
                result = subprocess.run(
                    [sys.executable, "-S", str(DISPATCHER), "select-layout"],
                    cwd=folder, env=env, capture_output=True, text=True, check=False, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(output.read_text(encoding="utf-8"), "single_artifact=" + expected + "\n")

    def test_exact_artifact_layout_rejects_missing_invalid_or_ambiguous_id(self):
        cases = (
            ("123", '["one/a.xml"]', True),
            ("9007199254740991", '["one/a.xml","one/b.xml"]', True),
            ("", '["one/a.xml"]', False),
            ("0", '["one/a.xml"]', False),
            ("123,456", '["one/a.xml"]', False),
            ("123suffix", '["one/a.xml"]', False),
            ("9007199254740992", '["one/a.xml"]', False),
            ("123", '["one/a.xml","two/b.xml"]', False),
            ("123", '["../a.xml"]', False),
            ("123", '["one/../a.xml"]', False),
            ("123", '["one/./a.xml"]', False),
            ("123", '["one//a.xml"]', False),
            ("123", '["one/a.json"]', False),
            ("123", '["one/a.xml","one/a.xml"]', False),
            ("123", '["one/a.xml",1]', False),
            ("123", '["one/a b.xml"]', False),
            ("123", '["one/' + "a" * 241 + '.xml"]', False),
            ("123", '["one/a.xml","one/nested/b.xml"]', True),
        )
        for artifact_id, expected, valid in cases:
            with self.subTest(artifact_id=artifact_id, expected=expected), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "outputs"
                env = {**os.environ, "EXPECTED_REPORTS": expected, "GITHUB_OUTPUT": str(output),
                       "REQUIRE_ARTIFACT_ID": "true", "RAW_ARTIFACT_ID": artifact_id}
                result = subprocess.run(
                    [sys.executable, "-S", str(DISPATCHER), "select-layout"],
                    cwd=folder, env=env, capture_output=True, text=True, check=False, timeout=10,
                )
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                if valid:
                    self.assertEqual(output.read_text(encoding="utf-8"),
                                     "single_artifact=one\nartifact_id=" + artifact_id + "\n")
                else:
                    self.assertFalse(output.exists())

    def test_named_exact_artifact_selection_in_mixed_layout(self):
        for name, artifact_id, valid in (("vendor", "123", True), ("missing", "123", False),
                                         ("vendor", "", False), ("vendor", "123oops", False)):
            with self.subTest(name=name, artifact_id=artifact_id), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "outputs"
                env = {**os.environ, "EXPECTED_REPORTS": '["vendor/setup.xml","matrix/setup.xml"]',
                       "GITHUB_OUTPUT": str(output), "RAW_ARTIFACT_NAME": name,
                       "RAW_ARTIFACT_ID": artifact_id, "REQUIRE_ARTIFACT_ID": "true"}
                result = subprocess.run([sys.executable, "-S", str(DISPATCHER), "select-layout"],
                                        cwd=folder, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                if valid:
                    self.assertEqual(output.read_text(), "single_artifact=\nartifact_id=123\nexact_artifact=vendor\n")
                else:
                    self.assertFalse(output.exists())

    def test_exact_artifact_download_is_exclusive_and_gated(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        download = workflow.split("      - name: Download raw reports\n", 1)[1].split("\n      - name: ", 1)[0]
        exact = workflow.split("      - name: Download exact raw report\n", 1)[1].split("\n      - name: ", 1)[0]
        self.assertIn("steps.layout.outcome == 'success' && (steps.layout.outputs.artifact_id == '' || steps.layout.outputs.single_artifact == '')", download)
        self.assertNotIn("artifact-ids:", download)
        self.assertIn("digest-mismatch: error", download)
        self.assertIn("steps.layout.outcome == 'success' && steps.layout.outputs.artifact_id != ''", exact)
        self.assertIn("GH_TOKEN: ${{ github.token }}", exact)
        self.assertIn("PYTHONPATH: shared-collector/vendor", exact)
        self.assertIn("SELECTED_ARTIFACT_ID: ${{ steps.layout.outputs.artifact_id }}", exact)
        self.assertIn("SINGLE_ARTIFACT: ${{ steps.layout.outputs.exact_artifact || steps.layout.outputs.single_artifact }}", exact)
        self.assertIn("gh_identity.artifact_archive(", DISPATCHER.read_text(encoding="utf-8"))
        self.assertIn(
            "RAW_DOWNLOAD_OUTCOME: ${{ steps.layout.outputs.artifact_id != '' && steps.exact_download.outcome || steps.raw_download.outcome }}",
            workflow,
        )
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        self.assertIn("artifact-id: ${{ needs.test.outputs.junit-artifact-id }}", lane)
        self.assertIn("require-artifact-id: true", lane)

    def test_log_only_requires_no_expected_xml_and_an_actual_failed_producer(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("if: ${{ !cancelled() && (!inputs.log-only || inputs.producer-failed) }}", workflow)
        self.assertIn("inputs.log-only && steps.layout.outcome == 'success' && inputs.producer-failed", workflow)
        for raw, valid in (("[]", True), ('["job/junit.xml"]', False), ("null", False), ("", False)):
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "outputs"
                env = {**os.environ, "LOG_ONLY": "true", "EXPECTED_REPORTS": raw, "GITHUB_OUTPUT": str(output)}
                result = subprocess.run(
                    [sys.executable, "-S", str(DISPATCHER), "select-layout"],
                    cwd=folder, env=env, capture_output=True, text=True, check=False, timeout=10,
                )
                self.assertEqual(result.returncode == 0, valid, result.stderr)
                self.assertFalse(output.exists())


    def test_timing_reuses_the_same_provider_checkout_before_import(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(workflow.count("repository: myon-bioinformatics/Err-o-RoadRunner"), 1)
        self.assertLess(workflow.index("name: Fetch failure investigator"),
                        workflow.index("name: Import bounded reports"))
        self.assertIn("PYTHONPATH: shared-xprobe:shared-ironmate/ironlib:shared-erroroadrunner", workflow)
        self.assertIn("path: identity/", workflow)
        self.assertIn("junit_timing(parsed_root)", DISPATCHER.read_text(encoding="utf-8"))

    def test_existing_error_and_evidence_ownership_remain_declared(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("repository: myon-bioinformatics/xprobe", workflow)
        importer_pin = r"repository: myon-bioinformatics/xprobe\n +ref: ([0-9a-f]{40})\n"
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        import re
        actual, tested = re.findall(importer_pin, workflow), re.findall(importer_pin, lane)
        self.assertEqual(len(actual), 1)
        self.assertEqual(tested, actual)
        xml_pin = r"repository: myon-bioinformatics/Ironmate\n +ref: ([0-9a-f]{40})\n"
        actual_xml, tested_xml = re.findall(xml_pin, workflow), re.findall(xml_pin, lane)
        self.assertEqual(len(actual_xml), 1)
        self.assertEqual(tested_xml, actual_xml)
        self.assertIn("IRONMATE_XML_SOURCE: shared-ironmate/ironlib/xml_structure.py", lane)
        self.assertIn("repository: myon-bioinformatics/Err-o-RoadRunner", workflow)
        self.assertIn("PYTHONPATH: shared-collector/vendor", workflow)
        self.assertNotIn("repository: myon-bioinformatics/cli_args", workflow)
        dispatcher = DISPATCHER.read_text(encoding="utf-8")
        self.assertIn("gh_identity.jobs(", dispatcher)
        self.assertIn("gh_identity.job_log(", dispatcher)
        self.assertNotIn('["gh", "api"', dispatcher)
        self.assertIn("producer-failed:", workflow)
        self.assertIn("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", workflow)
        self.assertIn("actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333", workflow)

    def test_optional_transport_is_after_required_evidence_and_uses_same_pin(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        lane = (ROOT / ".github/workflows/junit-collector-test.yml").read_text(encoding="utf-8")
        self.assertLess(workflow.index("name: Preserve repair handoff"),
                        workflow.index("name: Fetch pinned TalkCompress transport"))
        for text in (workflow, lane):
            self.assertIn("repository: myon-bioinformatics/TalkCompress", text)
            self.assertIn("ref: main", text)
            for path in ("talkcompress.py", "RulePeerCodec/snapshot_delta.py",
                         "RulePeerCodec/json_lexicon.py", "RulePeerCodec/json_packet.py"):
                self.assertIn("            " + path, text)
        optional = workflow.split("      - name: Fetch pinned TalkCompress transport", 1)[1]
        self.assertEqual(optional.count("continue-on-error: true"), 6)
        self.assertEqual(optional.count("timeout-minutes: 1"), 5)
        for name, path in (("collection", "identity/collection.json"),
                           ("timing", "identity/timing.json"),
                           ("handoff", "handoff/handoff.json")):
            self.assertIn(f"id: pack_{name}", optional)
            self.assertIn(f"hashFiles('{path}') != ''", optional)
            self.assertIn(f"--input {path} --output transport-{name}.packet.json", optional)
            self.assertIn(f"steps.pack_{name}.outcome != 'failure'", optional)
        self.assertEqual(optional.count("python -S shared-talkcompress/talkcompress.py pack-json --mode encode"), 3)
        self.assertEqual(optional.count("--require-zlib-saving"), 3)
        self.assertEqual(optional.count("--fine-grained"), 3)
        self.assertNotIn("for source in", optional)
        self.assertNotIn(">>", optional)
        self.assertIn("    permissions:\n      contents: read\n      actions: read\n    uses:", lane)
        self.assertIn("hashFiles('transport-collection.packet.json', 'transport-timing.packet.json', 'transport-handoff.packet.json') != ''", optional)
        self.assertIn("name: ${{ inputs.output-artifact }}-transport", optional)
        self.assertNotIn("reports/", optional)
        self.assertNotIn("investigation/", optional)
        self.assertNotIn("failure-identity.jsonl", optional)
        self.assertEqual(optional.count("GH_TOKEN:"), 1)
        self.assertIn("TRANSPORT_ARTIFACTS: ${{ inputs.transport-artifacts }}", optional)
        self.assertIn("SOURCE_HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}", optional)
        self.assertIn("transport-extra/", optional)
        self.assertIn("steps.pack_extra.outcome == 'success'", optional)
        self.assertIn("timeout-minutes: 2", optional)
        self.assertIn("TALKCOMPRESS_SOURCE: shared-talkcompress", lane)


if __name__ == "__main__":
    unittest.main()
