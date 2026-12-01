"""Regression tests for the shared explicit directed-link audit."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/mottainai.py"
spec = importlib.util.spec_from_file_location("parent_mottainai", SOURCE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class LinkAuditTests(unittest.TestCase):
    def test_missing_unavailable_unlinked(self):
        graph = {"nodes": [{"id": "a"}, {"id": "b", "available": False}, {"id": "c"}],
                 "edges": [{"source": "a", "relation": "supports", "target": "c"}]}
        expected = [{"source": "a", "relation": "supports", "target": key}
                    for key in ("c", "b", "missing", "c")]
        expected.append({"source": "c", "relation": "supports", "target": "a"})
        findings = audit.link_gaps(graph, expected)
        self.assertEqual([(r["target"], r["kind"]) for r in findings],
                         [("b", "unavailable-endpoint"), ("missing", "missing-endpoint"),
                          ("a", "unlinked")])
        self.assertEqual(audit.link_gaps(graph, expected[:1]), [])
        self.assertEqual(len(graph["edges"]), 1)

    def test_cli_and_override(self):
        graph = {"nodes": [{"id": "a"}, {"id": "b"}], "edges": [],
                 "expected_links": [{"source": "a", "relation": "uses", "target": "b"}]}
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp) / "expected.json"
            override.write_text("[]\n", encoding="utf-8")
            command = [sys.executable, "-S", str(SOURCE), "-"]
            failed = subprocess.run(command, input=json.dumps(graph), text=True, capture_output=True)
            clean = subprocess.run([*command, "--expected", str(override)],
                                   input=json.dumps(graph), text=True, capture_output=True)
            self.assertEqual(failed.returncode, 1, failed.stderr)
            self.assertEqual(json.loads(failed.stdout)[0]["kind"], "unlinked")
            self.assertEqual(clean.returncode, 0, clean.stderr)
            self.assertEqual(json.loads(clean.stdout), [])

    def test_malformed_fails_closed(self):
        failed = subprocess.run([sys.executable, "-S", str(SOURCE), "-"],
                                input="{}", text=True, capture_output=True)
        self.assertEqual(failed.returncode, 2)


if __name__ == "__main__":
    unittest.main()
