"""nano_node: BrowserTestKit's reviewed Node 26 dependency-only profile (fake npm; stdlib, runs under python -S)."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
import nano_node as nano
SOURCE = ROOT / "tests/fixtures/btk-node26-20270101"  # exact current package inputs
UPDATED = ROOT / "tests/fixtures/btk-node26-20270102"


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.feature = nano.select_btk_node26_profile(SOURCE)
        self.commit, self.blobs, self.selected, self.paths = nano.BTK_NODE26_PROFILES[self.feature]
        self.manifest = json.loads((SOURCE / "package.json").read_bytes())
        self.lock = json.loads((SOURCE / "package-lock.json").read_bytes())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def projected(self):
        value = copy.deepcopy(self.lock)
        value["name"] = "browser-test-kit"
        value["packages"] = {k: v for k, v in value["packages"].items() if not k or k in self.paths}
        value["packages"][""]["devDependencies"] = self.selected
        value["packages"][""]["engines"] = {"node": ">=26"}
        return value

    def copy_source(self):
        source = self.root / "source"
        source.mkdir(exist_ok=True)
        for name in ("package.json", "package-lock.json"):
            (source / name).write_bytes((SOURCE / name).read_bytes())
        return source

    def test_one_profile_for_the_exact_input_pair_with_thirty_records(self):
        self.assertIn(self.feature, nano.BTK_NODE26_PROFILES)
        self.assertEqual(len(self.paths), 30)
        nano.validate_original(self.manifest, self.lock, feature=self.feature)
        nano.validate_projection(self.lock, self.projected(), feature=self.feature)

    def test_updated_exact_pair_keeps_thirty_records_and_rejects_mixed_inputs(self):
        feature = nano.select_btk_node26_profile(UPDATED)
        self.assertEqual(feature, "browser-test-kit-document-mirrors-node26-20270102")
        self.assertEqual(set(nano.BTK_NODE26_PROFILES), {self.feature, feature})
        _, blobs, selected, paths = nano.BTK_NODE26_PROFILES[feature]
        snapshot = nano.read_snapshot(UPDATED, blobs=blobs)
        manifest, lock = (json.loads(snapshot[n]) for n in ("package.json", "package-lock.json"))
        self.assertEqual(paths, self.paths)
        self.assertEqual(len(paths), 30)
        self.assertEqual(lock["packages"].keys(), self.lock["packages"].keys())
        self.assertEqual(
            {p for p in paths if lock["packages"][p] != self.lock["packages"][p]},
            {"node_modules/markdown-it"},
        )
        nano.validate_original(manifest, lock, feature=feature)
        projected = self.projected()
        projected["packages"].update({p: lock["packages"][p] for p in paths})
        projected["packages"][""]["devDependencies"] = selected
        nano.validate_projection(lock, projected, feature=feature)
        source = self.copy_source()
        for name in snapshot:
            path = source / name
            original = path.read_bytes()
            path.write_bytes(snapshot[name])
            with self.assertRaisesRegex(ValueError, "no reviewed Node 26 BTK profile"):
                nano.select_btk_node26_profile(source)
            path.write_bytes(original)

    def test_retired_and_mixed_profile_blob_pairs_are_rejected(self):
        # Historical input hashes are rejection vectors only, not a registered
        # profile or another checked-in dependency fixture.
        old = ("b7e2f2c68a7cb171a5431e65b63e2f30821b74c2", "7737df9a5806789c1cff16ba0bfffed4b39642ee")
        current = tuple(self.blobs[name] for name in ("package.json", "package-lock.json"))
        for pair in (old, (old[0], current[1]), (current[0], old[1])):
            with self.subTest(pair=pair), patch.object(nano, "git_blob", side_effect=pair), \
                    patch.object(nano.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "no reviewed Node 26 BTK profile"):
                    nano.select_btk_node26_profile(SOURCE)
                run.assert_not_called()
        with self.assertRaisesRegex(ValueError, "unsupported named feature"):
            nano.validate_original(self.manifest, self.lock, feature="browser-test-kit-document-mirrors-node26")

    def test_changed_mixed_missing_or_symlinked_inputs_fail_before_npm(self):
        source = self.copy_source()
        for name in ("package.json", "package-lock.json"):
            path = source / name
            original = path.read_bytes()
            for mode in ("changed", "missing", "oversized", "symlink"):
                with self.subTest(file=name, mode=mode), patch.object(nano.subprocess, "run") as run:
                    path.unlink()
                    if mode == "changed":
                        path.write_bytes(original + b" ")
                    elif mode == "oversized":
                        path.write_bytes(b" " * (nano.MAX_INPUT_BYTES + 1))
                    elif mode == "symlink":
                        path.symlink_to(SOURCE / name)
                    with self.assertRaises(ValueError) as raised:
                        nano.select_btk_node26_profile(source)
                    if mode == "changed":
                        self.assertIn("parent commit/helper SHA-256", str(raised.exception))
                    run.assert_not_called()
                    path.unlink(missing_ok=True)
                    path.write_bytes(original)

    def test_ambiguous_registration_fails_instead_of_using_dictionary_order(self):
        with patch.dict(nano.BTK_NODE26_PROFILES, {"duplicate": nano.BTK_NODE26_PROFILES[self.feature]}):
            with self.assertRaisesRegex(ValueError, "ambiguous reviewed Node 26 BTK profiles"):
                nano.select_btk_node26_profile(SOURCE)

    def test_changed_versions_peer_engine_or_extra_package_rejected(self):
        for mode in ("version", "peer", "engines", "extra"):
            projected = self.projected()
            if mode == "version":
                projected["packages"]["node_modules/marked"]["version"] = "0.0.1"
            if mode == "peer":
                projected["packages"]["node_modules/linkedom"]["peerDependenciesMeta"]["canvas"]["optional"] = False
            if mode == "engines":
                projected["packages"][""]["engines"] = {"node": ">=24"}
            if mode == "extra":
                projected["packages"]["node_modules/canvas"] = {}
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                nano.validate_projection(self.lock, projected, feature=self.feature)
        manifest = copy.deepcopy(self.manifest)
        manifest["engines"] = {"node": ">=24"}
        with self.assertRaisesRegex(ValueError, "Node 26 engines"):
            nano.validate_original(manifest, self.lock, feature=self.feature)
        with self.assertRaisesRegex(ValueError, "unsupported named feature"):
            nano.validate_original(self.manifest, self.lock, feature="ironmate-pptx")

    def test_requires_dependency_only_and_later_input_changes_fail(self):
        source = self.copy_source()
        with patch.object(nano.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "requires --dependencies-only"):
                nano.prepare(source, self.root / "out", feature=self.feature)
            (source / "package.json").write_bytes((SOURCE / "package.json").read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "blob mismatch"):
                nano.prepare(source, self.root / "out", feature=self.feature, dependencies_only=True)
            run.assert_not_called()

    def test_prepare_receipt_without_installation_or_source_copy(self):
        def fake_npm(argv, **kwargs):
            if argv[1:] == ["--version"]:
                return subprocess.CompletedProcess(argv, 0, "11.9.0-test\n", "")
            self.assertEqual(argv[1:7], ["install", "--package-lock-only", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"])
            project = Path(kwargs["cwd"])
            self.assertEqual({p.name for p in project.iterdir()}, {"package.json", "package-lock.json"})
            (project / "package-lock.json").write_text(json.dumps(self.projected()))
            return subprocess.CompletedProcess(argv, 0, "", "")
        with patch.object(nano.shutil, "which", return_value=sys.executable), \
                patch.object(nano.subprocess, "run", side_effect=fake_npm):
            output = nano.prepare(SOURCE, self.root / "out", feature=self.feature, dependencies_only=True)
        receipt = json.loads((output / "receipt.json").read_text())
        self.assertEqual((receipt["feature"], receipt["source_commit"], receipt["source_git_blobs"]),
                         (self.feature, self.commit, self.blobs))
        self.assertEqual(receipt["candidate_locked_package_records"], 30)
        self.assertIs(receipt["dependencies_only"], True)
        self.assertIs(receipt["application_source_staged"], False)
        self.assertIsNone(receipt["installed_bytes"])
        self.assertFalse((output / "browser-test-kit/node_modules").exists())


if __name__ == "__main__":
    unittest.main()
