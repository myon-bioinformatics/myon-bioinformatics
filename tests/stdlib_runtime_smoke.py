"""Offline runtime behavior checks; run with python -S on Python 3.12/3.15."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import vendor_sync


class StdlibRuntimeTests(unittest.TestCase):
    def test_parity_file_digest_covers_the_whole_output(self):
        from tools.compare_python_results import digest

        data = b"prefixpayload"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output"
            path.write_bytes(data)
            self.assertEqual(digest(path), hashlib.sha256(data).hexdigest())

    def test_cpython_file_digest_bytesio_respects_the_patch_boundary(self):
        version = sys.version_info
        if (sys.implementation.name != "cpython" or version[:2] not in {(3, 12), (3, 15)}
                or version.releaselevel != "final"):
            self.skipTest("expectations are defined for final CPython 3.12 and 3.15 versions")

        # gh-155419 was backported to the 3.15 branch for 3.15.3.
        honors_position = version[:3] >= (3, 15, 3)
        data = b"prefixpayload"
        with io.BytesIO(data) as stream:
            for offset in (1, 6, len(data) - 1, len(data), len(data) + 1, 0):
                with self.subTest(python=sys.version.split()[0], offset=offset):
                    stream.seek(offset)
                    expected = hashlib.sha256(data[offset:] if honors_position else data)
                    actual = hashlib.file_digest(stream, "sha256")
                    self.assertEqual(actual.digest(), expected.digest())

    def test_runtime_plan_only_compares_declared_facts(self):
        from tools import runtime_plan
        manifest = runtime_plan.load_json(ROOT / "runtime-profiles.json")
        fixture = runtime_plan.load_json(ROOT / "tests/fixtures/runtime_plan/synthetic-debian13-amd64.json")
        result = runtime_plan.plan(manifest, "aoi-numeric-native", fixture)
        self.assertEqual(result["static_requirements_status"], "requirements_match")
        self.assertFalse(result["execution_ready"])
        self.assertFalse(result["measured"])
        fixture["facts"] = {}
        self.assertEqual(runtime_plan.plan(manifest, "stdlib-core", fixture)["static_requirements_status"], "unknown")

    def test_fleet_check_imports_follows_stdlib_tools(self):
        import fleet_check
        found = fleet_check.check_imports(ROOT, "vendor_sync.py")
        self.assertIn("vendor_sync.py", found["modules"])
        self.assertEqual(found["external"], {})

    def test_vendor_materialization_and_rejection(self):
        data = b"VALUE = 42\n"
        entry = dict(repository="example/runtime", ref="main", commit="a" * 40,
                     source="runtime.py", destination="vendor/runtime.py",
                     blob_sha=vendor_sync.git_blob(data),
                     sha256=hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "vendor.lock.json").write_text(json.dumps(
                {"schema": vendor_sync.SCHEMA, "files": [entry]}), encoding="utf-8")
            result = vendor_sync.synchronize("vendor.lock.json", root, "materialize", get=lambda url: data)
            self.assertEqual(result["changed_paths"], ["vendor/runtime.py"])
            self.assertEqual((root / "vendor/runtime.py").read_bytes(), data)
            vendor_sync.synchronize("vendor.lock.json", root, "check")
            (root / "vendor/runtime.py").write_bytes(b"tampered\n")
            with self.assertRaises(ValueError):
                vendor_sync.synchronize("vendor.lock.json", root, "check")

    def test_workflow_trigger_behavior(self):
        import gh_workflow
        self.assertIs(gh_workflow._dispatch_trigger("on: workflow_dispatch\n"), True)
        self.assertIs(gh_workflow._dispatch_trigger("on: push\n"), False)
        self.assertIsNone(gh_workflow._dispatch_trigger("on: {workflow_dispatch: {}}\n"))
        with self.assertRaises(ValueError):
            gh_workflow._text("--unsafe", "repository")


if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}", flush=True)
    unittest.main()
