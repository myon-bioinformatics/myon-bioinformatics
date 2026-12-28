"""Offline runtime behavior checks; run with python -S on Python 3.12/3.15."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
import vendor_sync


class StdlibRuntimeTests(unittest.TestCase):
    def cpython_release(self):
        version = sys.version_info
        if (sys.implementation.name != "cpython" or version[:2] not in {(3, 12), (3, 15)}
                or version.releaselevel != "final"):
            self.skipTest("expectations are defined for final CPython 3.12 and 3.15 versions")
        return version[:3]

    def test_parity_file_digest_covers_the_whole_output(self):
        from tools.compare_python_results import digest

        data = b"prefixpayload"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output"
            path.write_bytes(data)
            self.assertEqual(digest(path), hashlib.sha256(data).hexdigest())

    def test_cpython_file_digest_bytesio_respects_the_patch_boundary(self):
        # gh-155419 was backported to the 3.15 branch for 3.15.3.
        honors_position = self.cpython_release() >= (3, 15, 3)
        data = b"prefixpayload"
        with io.BytesIO(data) as stream:
            for offset in (1, 6, len(data) - 1, len(data), len(data) + 1, 0):
                with self.subTest(python=sys.version.split()[0], offset=offset):
                    stream.seek(offset)
                    expected = hashlib.sha256(data[offset:] if honors_position else data)
                    actual = hashlib.file_digest(stream, "sha256")
                    self.assertEqual(actual.digest(), expected.digest())

    def test_cpython_fromisoformat_day_zero_patch_boundary(self):
        version = self.cpython_release()
        # gh-162306 keeps valid end-of-day timestamps and rejects day zero.
        cases = (
            ("2009-04-00T24:00:00+00:00",
             "2009-04-01T00:00:00+00:00" if (3, 15, 0) <= version < (3, 15, 3) else None),
            ("2009-04-30T24:00:00+00:00",
             "2009-05-01T00:00:00+00:00" if version >= (3, 15, 0) else None),
            ("2009-05-01T00:00:00+00:00", "2009-05-01T00:00:00+00:00"),
        )
        for stamp, expected in cases:
            with self.subTest(stamp=stamp):
                if expected is None:
                    with self.assertRaises(ValueError):
                        datetime.fromisoformat(stamp)
                else:
                    self.assertEqual(datetime.fromisoformat(stamp).isoformat(), expected)

    def test_runtime_plan_only_compares_declared_facts(self):
        from tools import runtime_plan
        manifest = runtime_plan.load_profiles(ROOT / "tests/fixtures/runtime_plan/profiles.toon")
        fixture = runtime_plan.load_json(ROOT / "tests/fixtures/runtime_plan/synthetic-debian13-amd64.json")
        result = runtime_plan.plan(manifest, "native-lapack-example", fixture)
        self.assertEqual(result["static_requirements_status"], "requirements_match")
        self.assertFalse(result["execution_ready"])
        self.assertFalse(result["measured"])
        fixture["facts"] = {}
        self.assertEqual(runtime_plan.plan(manifest, "stdlib-core", fixture)["static_requirements_status"], "unknown")

    def test_fleet_check_imports_follows_stdlib_tools(self):
        import fleet_check
        found = fleet_check.check_imports(ROOT / "tools", "vendor_sync.py")
        self.assertIn("vendor_sync.py", found["modules"])
        self.assertEqual(found["external"], {})

    def test_optional_audit_renderer_keeps_stdlib_boundary(self):
        from unittest.mock import patch
        import ci_status
        with patch.dict(sys.modules, {"pswlib": None}):
            self.assertEqual(ci_status.render_fleet_section(None, None), "")
            self.assertIn("取得できませんでした", ci_status.render_fleet_section(None, {"status": "unavailable"}))
            with self.assertRaisesRegex(RuntimeError, "uv run --locked --group pages"):
                ci_status.render_audit_html({})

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

if __name__ == "__main__":
    print(f"Python {sys.version.split()[0]}", flush=True)
    unittest.main()
