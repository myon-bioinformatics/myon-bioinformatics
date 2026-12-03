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
    "Import bounded reports": "import-reports",
    "Investigate failing reports": "investigate-junit",
    "Investigate incomplete CI evidence": "investigate-setup",
    "Prepare repair handoff": "prepare-handoff",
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
        self.assertEqual(workflow.count("run: python -S shared-collector/scripts/ci_failure_handoff.py"), 5)
        checkout = workflow.split("      - name: Checkout shared CI handoff dispatcher\n", 1)[1]
        checkout = checkout.split("\n      - name: ", 1)[0]
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", checkout)
        self.assertIn("repository: myon-bioinformatics/myon-bioinformatics", checkout)
        self.assertIn("sparse-checkout: scripts/ci_failure_handoff.py", checkout)
        self.assertIn("persist-credentials: false", checkout)
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", checkout)
        self.assertIn("github.event.pull_request.head.sha)) || 'main'", checkout)
        self.assertIn("github.event_name == 'push' && github.ref != 'refs/heads/main' && github.sha", checkout)
        self.assertIn("github.repository == 'myon-bioinformatics/myon-bioinformatics'", checkout)
        self.assertIn("sparse-checkout-cone-mode: false", checkout)
        self.assertIn("      contents: read\n      actions: read", workflow)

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

    def test_existing_error_and_evidence_ownership_remain_declared(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("repository: myon-bioinformatics/xprobe", workflow)
        self.assertIn("repository: myon-bioinformatics/Err-o-RoadRunner", workflow)
        self.assertIn("repository: myon-bioinformatics/cli_args", workflow)
        self.assertIn("ref: 3490b9c696bb515994474ea0de31b59c40cb47ff", workflow)
        self.assertIn("producer-failed:", workflow)
        self.assertIn("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", workflow)
        self.assertIn("actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333", workflow)


if __name__ == "__main__":
    unittest.main()
