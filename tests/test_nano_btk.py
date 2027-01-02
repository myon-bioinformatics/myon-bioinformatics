"""nano_node: BrowserTestKit's reviewed Node 26 dependency-only profile (fake npm; stdlib, runs under python -S)."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
import nano_node as nano
from repo_cli import load_json_structure

FIXTURE_DIRECTORY = "btk-node26-20270102"
FIXTURE = ROOT / "tests/fixtures" / (FIXTURE_DIRECTORY + ".toon")
FEATURE = "browser-test-kit-document-mirrors-node26-20270102"


def fixture_bytes(document):
    """Restore the two exact reviewed inputs, not a newly selected dependency profile."""
    commit, blobs, _, _ = nano.BTK_NODE26_PROFILES[FEATURE]
    if (type(document) is not dict
            or set(document) != {"schema", "repository", "source_commit", "directory", "files"}
            or document["schema"] != "btk-node26-fixture/1"
            or document["repository"] != nano.BTK_REPOSITORY
            or document["source_commit"] != commit
            or document["directory"] != FIXTURE_DIRECTORY
            or type(document["files"]) is not list or len(document["files"]) != len(blobs)):
        raise ValueError("invalid Node 26 fixture identity")
    restored = {}
    for row in document["files"]:
        if (type(row) is not dict or set(row) != {"name", "bytes", "sha256", "git_blob", "value"}
                or type(row["name"]) is not str or row["name"] not in blobs
                or row["name"] in restored or row["git_blob"] != blobs[row["name"]]
                or type(row["bytes"]) is not int):
            raise ValueError("invalid Node 26 fixture member")
        value = (json.dumps(row["value"], indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        if (len(value) != row["bytes"] or hashlib.sha256(value).hexdigest() != row["sha256"]
                or nano.git_blob(value) != row["git_blob"]):
            raise ValueError("Node 26 fixture bytes differ")
        restored[row["name"]] = value
    return restored


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        restored = fixture_bytes(load_json_structure().parse_toon(FIXTURE.read_bytes()))
        self.source = self.root / FIXTURE_DIRECTORY
        self.source.mkdir()
        for name, value in restored.items():
            (self.source / name).write_bytes(value)
        self.feature = nano.select_btk_node26_profile(self.source)
        self.commit, self.blobs, self.selected, self.paths = nano.BTK_NODE26_PROFILES[self.feature]
        self.manifest = json.loads((self.source / "package.json").read_bytes())
        self.lock = json.loads((self.source / "package-lock.json").read_bytes())

    def test_native_fixture_rejects_wrong_identity_and_bytes(self):
        codec = load_json_structure()
        document = codec.parse_toon(FIXTURE.read_bytes())
        for mode in ("schema", "repository", "commit", "directory", "missing", "duplicate", "path", "size", "sha", "blob", "value"):
            altered = copy.deepcopy(document)
            match mode:
                case "schema": altered["schema"] = "wrong/1"
                case "repository": altered["repository"] = "wrong"
                case "commit": altered["source_commit"] = "0" * 40
                case "directory": altered["directory"] = "../escape"
                case "missing": altered["files"].pop()
                case "duplicate": altered["files"][1] = altered["files"][0]
                case "path": altered["files"][0]["name"] = "../escape"
                case "size": altered["files"][0]["bytes"] = True
                case "sha": altered["files"][0]["sha256"] = "0" * 64
                case "blob": altered["files"][0]["git_blob"] = "0" * 40
                case "value": altered["files"][0]["value"]["name"] = "changed"
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                fixture_bytes(codec.parse_toon(codec.dump_toon(altered)))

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
            (source / name).write_bytes((self.source / name).read_bytes())
        return source

    def test_one_profile_for_the_exact_input_pair_with_thirty_records(self):
        self.assertEqual(list(nano.BTK_NODE26_PROFILES), [self.feature])
        self.assertEqual(len(self.paths), 30)
        nano.validate_original(self.manifest, self.lock, feature=self.feature)
        nano.validate_projection(self.lock, self.projected(), feature=self.feature)

    def test_retired_and_mixed_profile_blob_pairs_are_rejected(self):
        # Historical input hashes are rejection vectors only, not a registered
        # profile or another checked-in dependency fixture.
        old = ("b7701c368e9ff553efa1308192c89dbbe6b0b2d1", "b22ab5f345d640cc2dbcd32303881cfc68714a54")
        current = tuple(self.blobs[name] for name in ("package.json", "package-lock.json"))
        for pair in (old, (old[0], current[1]), (current[0], old[1])):
            with self.subTest(pair=pair), patch.object(nano, "git_blob", side_effect=pair), \
                    patch.object(nano.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "no reviewed Node 26 BTK profile"):
                    nano.select_btk_node26_profile(self.source)
                run.assert_not_called()
        with self.assertRaisesRegex(ValueError, "unsupported named feature"):
            nano.validate_original(self.manifest, self.lock, feature="browser-test-kit-document-mirrors-node26-20270101")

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
                        path.symlink_to(self.source / name)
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
                nano.select_btk_node26_profile(self.source)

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
            (source / "package.json").write_bytes((self.source / "package.json").read_bytes() + b" ")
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
            output = nano.prepare(self.source, self.root / "out", feature=self.feature, dependencies_only=True)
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
