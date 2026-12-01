"""nano_btk: snapshot contracts and the Node26-only profiles and parser updates (stdlib only, runs under python -S)."""

import concurrent.futures
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


# ═══ · nano btk ══════════════════════════════════════════════════════════════════════════════════════════
# Fixed BTK graph/failure tests; fake npm, no installs or browser execution.

SPEC = importlib.util.spec_from_file_location("nano_node_btk", Path(__file__).parents[1] / "tools/nano_node.py")
nano = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nano)


class BtkNodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source, self.output = self.root / "source", self.root / "out"
        self.source.mkdir()
        self.manifest = {"private": True, "engines": {"node": ">=24"},
                         "devDependencies": {**nano.BTK_SELECTED, "exceljs": "^4.4.0"},
                         "overrides": {"uuid": "^14.0.3", "minimatch": "^11.0.1"}}
        self.lock = {"name": "dep-browser-test-kit", "lockfileVersion": 3, "requires": True,
                     "packages": {"": {"devDependencies": self.manifest["devDependencies"],
                                           "engines": {"node": ">=24"}}}}
        for path in nano.BTK_EXPECTED_PATHS | {"node_modules/exceljs"}:
            self.lock["packages"][path] = {"version": "1.0.0", "dev": True,
                "resolved": "https://registry.npmjs.org/test/-/test-1.0.0.tgz", "integrity": "sha512-fixture"}
        self.lock["packages"]["node_modules/linkedom"].update(
            peerDependencies={"canvas": ">= 2"}, peerDependenciesMeta={"canvas": {"optional": True}})
        data = {"package.json": json.dumps(self.manifest).encode(),
                "package-lock.json": json.dumps(self.lock).encode(), "LICENSE": b"test license\n"}
        for name, content in data.items():
            (self.source / name).write_bytes(content)
        self.hashes = {name: nano.git_blob(content) for name, content in data.items()}
        self.patcher = patch.object(nano, "BTK_SOURCE_BLOBS", self.hashes)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.npm = self.root / "npm"
        self.fake()

    def fake(self, mode="good"):
        script = '''#!/usr/bin/env python3
import json, pathlib, sys
if sys.argv[1:] == ["--version"]:
    print("11.9.0-test"); sys.exit(0)
assert "--offline" in sys.argv and "--package-lock-only" in sys.argv
assert "--ignore-scripts" in sys.argv
if MODE == "fail": sys.exit(2)
p=pathlib.Path("package-lock.json")
d=json.loads(p.read_text()); d["name"]="browser-test-kit"
d["packages"]={k:v for k,v in d["packages"].items() if not k or k in PATHS}
d["packages"][""]["devDependencies"]=SELECTED
if MODE == "peer": d["packages"]["node_modules/linkedom"]["peerDependenciesMeta"]["canvas"]["optional"]=False
if MODE == "missing": del d["packages"]["node_modules/marked"]
if MODE == "version": d["packages"]["node_modules/markdown-it"]["version"]="99.0.0"
if MODE == "canvas": d["packages"]["node_modules/canvas"]={"version":"3.0.0"}
p.write_text(json.dumps(d))
'''
        script = script.replace("import json, pathlib, sys", "import json, pathlib, sys\nMODE=" + repr(mode)
                                + "\nPATHS=" + repr(set(nano.BTK_EXPECTED_PATHS)) + "\nSELECTED=" + repr(nano.BTK_SELECTED))
        self.npm.write_text(script)
        self.npm.chmod(0o755)

    def prepare(self):
        return nano.prepare(self.source, self.output, str(self.npm), feature=nano.BTK_FEATURE)

    def test_success_retains_both_readers_runner_and_exact_optional_peer(self):
        result = self.prepare()
        r = json.loads((result / "receipt.json").read_text())
        projected = json.loads((result / "browser-test-kit/package-lock.json").read_text())
        self.assertEqual(r["candidate_locked_package_records"], 30)
        self.assertEqual(r["source_commit"], nano.BTK_COMMIT)
        self.assertEqual(r["feature"], nano.BTK_FEATURE)
        self.assertIsNone(r["installed_bytes"])
        self.assertEqual(projected["packages"][""]["devDependencies"], nano.BTK_SELECTED)
        self.assertEqual(projected["packages"]["node_modules/linkedom"], self.lock["packages"]["node_modules/linkedom"])
        self.assertNotIn("node_modules/canvas", projected["packages"])
        self.assertFalse((result / "browser-test-kit/node_modules").exists())
        self.assertEqual(r["preserved_overrides"], self.manifest["overrides"])

    def test_wrong_blob_rejected_before_output(self):
        (self.source / "LICENSE").write_text("changed")
        with self.assertRaisesRegex(ValueError, "blob mismatch"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_dependency_only_ignores_but_never_stages_live_source(self):
        # A later live test/source edit must neither become a historical staged
        # test nor require a parent manifest-pin refresh.
        (self.source / "LICENSE").write_text("changed live checkout")
        (self.source / "tests").mkdir()
        (self.source / "tests/new.spec.ts").write_text("throw new Error('do not execute')")
        result = nano.prepare(self.source, self.output, str(self.npm),
                              feature=nano.BTK_FEATURE, dependencies_only=True)
        self.assertEqual({p.name for p in (result / "browser-test-kit").iterdir()},
                         {"package.json", "package-lock.json"})
        receipt = json.loads((result / "receipt.json").read_text())
        self.assertEqual(set(receipt["source_git_blobs"]), {"package.json", "package-lock.json"})
        self.assertTrue(receipt["dependencies_only"])
        self.assertFalse(receipt["application_source_staged"])
        with self.assertRaisesRegex(ValueError, "blob mismatch"):
            self.prepare()  # The existing full-snapshot default stays strict.

    def test_dependency_only_still_rejects_changed_package_inputs(self):
        (self.source / "package.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "blob mismatch"):
            nano.prepare(self.source, self.output, str(self.npm),
                         feature=nano.BTK_FEATURE, dependencies_only=True)
        self.assertFalse(self.output.exists())

    def test_only_exact_linkedom_optional_canvas_peer_allowed(self):
        for mode in ("required", "version", "extra", "foreign", "canvas", "dev"):
            value = json.loads(json.dumps(self.lock))
            link = value["packages"]["node_modules/linkedom"]
            if mode == "required": link["peerDependenciesMeta"]["canvas"]["optional"] = False
            if mode == "version": link["peerDependencies"]["canvas"] = ">= 3"
            if mode == "extra": link["peerDependencies"]["other"] = "*"
            if mode == "foreign": value["packages"]["node_modules/marked"]["peerDependencies"] = {"canvas": ">= 2"}
            if mode == "canvas": value["packages"]["node_modules/canvas"] = dict(value["packages"]["node_modules/marked"])
            if mode == "dev": link["dev"] = False
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                nano.validate_original(self.manifest, value, feature=nano.BTK_FEATURE)

    def test_projection_change_or_failure_cleans_own_output(self):
        for mode in ("fail", "peer", "missing", "version", "canvas"):
            self.fake(mode)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.prepare()
            self.assertEqual(list(self.output.iterdir()), [])

    def test_parallel_calls_are_isolated(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.prepare(), range(2)))
        self.assertNotEqual(*results)
        self.assertEqual(set(self.output.iterdir()), set(results))

    def test_unknown_feature_rejected_before_output(self):
        with self.assertRaisesRegex(ValueError, "unsupported named feature"):
            nano.prepare(self.source, self.output, str(self.npm), feature="all-peers")
        self.assertFalse(self.output.exists())


# ═══ · nano btk node26 ═══════════════════════════════════════════════════════════════════════════════════
# Node26-only snapshot contracts; fake npm, no installs or network.

NANO_BTK_NODE26_SPEC = importlib.util.spec_from_file_location('nano_node26', ROOT / 'tools/nano_node.py')
nano_nano_btk_node26 = importlib.util.module_from_spec(NANO_BTK_NODE26_SPEC)
NANO_BTK_NODE26_SPEC.loader.exec_module(nano_nano_btk_node26)
SOURCE = ROOT / 'tests/fixtures/btk-node26'


class Node26Tests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((SOURCE / 'package.json').read_bytes())
        self.lock = json.loads((SOURCE / 'package-lock.json').read_bytes())

    def projected(self):
        value = copy.deepcopy(self.lock)
        value['name'] = 'browser-test-kit'
        value['packages'] = {k: v for k, v in value['packages'].items() if not k or k in nano_nano_btk_node26.BTK_NODE26_EXPECTED_PATHS}
        value['packages']['']['devDependencies'] = nano_nano_btk_node26.BTK_NODE26_SELECTED
        return value

    def test_exact_inputs_and_unchanged_dependency_versions(self):
        nano_nano_btk_node26.read_snapshot(SOURCE, blobs=nano_nano_btk_node26.BTK_NODE26_SOURCE_BLOBS)
        nano_nano_btk_node26.validate_original(self.manifest, self.lock, feature=nano_nano_btk_node26.BTK_NODE26_FEATURE)
        self.assertEqual(nano_nano_btk_node26.BTK_NODE26_SELECTED, nano_nano_btk_node26.BTK_SELECTED)
        self.assertEqual(nano_nano_btk_node26.BTK_NODE26_EXPECTED_PATHS, nano_nano_btk_node26.BTK_EXPECTED_PATHS)
        self.assertEqual(len(nano_nano_btk_node26.BTK_NODE26_EXPECTED_PATHS), 30)
        self.assertEqual(self.lock['packages']['node_modules/marked']['version'], '18.1.1')
        self.assertEqual(self.lock['packages']['node_modules/linkedom']['version'], '0.18.13')
        self.assertEqual(self.lock['packages']['node_modules/exceljs']['version'], '4.4.0')

    def test_historical_selector_remains_exact_and_rejects_node26_metadata(self):
        self.assertEqual(nano_nano_btk_node26.BTK_SOURCE_BLOBS['package.json'], '9dbada6ad25af5051818d4399796d8d2cfc400c6')
        self.assertEqual(nano_nano_btk_node26.BTK_SOURCE_BLOBS['package-lock.json'], 'b0191e266c3516596cb4c6a9ad69b47628551145')
        with self.assertRaisesRegex(ValueError, 'blob mismatch'):
            nano_nano_btk_node26.read_snapshot(SOURCE, blobs={k: nano_nano_btk_node26.BTK_SOURCE_BLOBS[k] for k in nano_nano_btk_node26.BTK_NODE26_SOURCE_BLOBS})

    def test_projection_preserves_full_records_and_node26_floor(self):
        projected = self.projected()
        nano_nano_btk_node26.validate_projection(self.lock, projected, feature=nano_nano_btk_node26.BTK_NODE26_FEATURE)
        self.assertEqual(projected['packages']['']['engines'], {'node': '>=26'})
        for path, value in projected['packages'].items():
            if path:
                self.assertEqual(value, self.lock['packages'][path])

    def test_changed_versions_peer_or_engine_rejected(self):
        for mode in ('version', 'peer', 'engines', 'extra'):
            projected = self.projected()
            if mode == 'version': projected['packages']['node_modules/marked']['version'] = '18.1.2'
            if mode == 'peer': projected['packages']['node_modules/linkedom']['peerDependenciesMeta']['canvas']['optional'] = False
            if mode == 'engines': projected['packages']['']['engines'] = {'node': '>=24'}
            if mode == 'extra': projected['packages']['node_modules/canvas'] = {}
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                nano_nano_btk_node26.validate_projection(self.lock, projected, feature=nano_nano_btk_node26.BTK_NODE26_FEATURE)

    def test_original_node_floor_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        manifest['engines'] = {'node': '>=24'}
        with self.assertRaisesRegex(ValueError, 'Node 26 engines'):
            nano_nano_btk_node26.validate_original(manifest, self.lock, feature=nano_nano_btk_node26.BTK_NODE26_FEATURE)

    def test_requires_dependency_only_and_ignores_no_guard(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nano_nano_btk_node26.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'requires --dependencies-only'):
                nano_nano_btk_node26.prepare(SOURCE, Path(tmp), feature=nano_nano_btk_node26.BTK_NODE26_FEATURE)
            run.assert_not_called()

    def test_prepare_receipt_retains_real_source_and_no_install_claim(self):
        def fake_npm(argv, **kwargs):
            if argv[1:] == ['--version']:
                return subprocess.CompletedProcess(argv, 0, '11.9.0-test\n', '')
            self.assertEqual(argv[1:7], ['install', '--package-lock-only', '--offline', '--ignore-scripts', '--no-audit', '--no-fund'])
            project = Path(kwargs['cwd'])
            self.assertEqual({p.name for p in project.iterdir()}, {'package.json', 'package-lock.json'})
            (project / 'package-lock.json').write_text(json.dumps(self.projected()))
            return subprocess.CompletedProcess(argv, 0, '', '')
        with tempfile.TemporaryDirectory() as tmp, patch.object(nano_nano_btk_node26.shutil, 'which', return_value=sys.executable), patch.object(nano_nano_btk_node26.subprocess, 'run', side_effect=fake_npm):
            output = nano_nano_btk_node26.prepare(SOURCE, Path(tmp), feature=nano_nano_btk_node26.BTK_NODE26_FEATURE, dependencies_only=True)
            receipt = json.loads((output / 'receipt.json').read_text())
            self.assertEqual(receipt['source_commit'], '8de4a8c145a1361c477c67e87f0e74a1c45faa50')
            self.assertEqual(receipt['npm_root_metadata_changes']['engines'], {'node': '>=26'})
            self.assertEqual(receipt['candidate_locked_package_records'], 30)
            self.assertIsNone(receipt['installed_bytes'])
            self.assertFalse(receipt['application_source_staged'])
            self.assertFalse((output / 'browser-test-kit/node_modules').exists())


# ═══ · nano btk node26 parser updates ════════════════════════════════════════════════════════════════════
# Additive Node26 parser profiles: exact inputs and fail-closed projections.

NANO_BTK_NODE26_PARSER_UPDATES_SPEC = importlib.util.spec_from_file_location('nano_parser_updates', ROOT / 'tools/nano_node.py')
nano_nano_btk_node26_parser_updates = importlib.util.module_from_spec(NANO_BTK_NODE26_PARSER_UPDATES_SPEC)
NANO_BTK_NODE26_PARSER_UPDATES_SPEC.loader.exec_module(nano_nano_btk_node26_parser_updates)

class ParserProfileTests(unittest.TestCase):
    def profiles(self):
        for label, feature in [
            ('marked', nano_nano_btk_node26_parser_updates.BTK_NODE26_MARKED_FEATURE),
            ('parsers', nano_nano_btk_node26_parser_updates.BTK_NODE26_PARSERS_FEATURE),
            ('marked-18-3', nano_nano_btk_node26_parser_updates.BTK_NODE26_MARKED_18_3_FEATURE),
        ]:
            source = ROOT / 'tests/fixtures' / ('btk-node26-' + label)
            manifest = json.loads((source / 'package.json').read_bytes())
            lock = json.loads((source / 'package-lock.json').read_bytes())
            commit, blobs, selected, paths = nano_nano_btk_node26_parser_updates.BTK_NODE26_PROFILES[feature]
            yield label, feature, source, manifest, lock, commit, blobs, selected, paths

    @staticmethod
    def projected(lock, selected, paths):
        result = copy.deepcopy(lock)
        result['name'] = 'browser-test-kit'
        result['packages'] = {k: v for k, v in result['packages'].items() if not k or k in paths}
        result['packages']['']['devDependencies'] = selected
        return result

    def test_exact_snapshots_and_closures(self):
        for label, feature, source, manifest, lock, commit, blobs, selected, paths in self.profiles():
            with self.subTest(profile=label):
                self.assertRegex(commit, r'^[0-9a-f]{40}$')
                nano_nano_btk_node26_parser_updates.read_snapshot(source, blobs=blobs)
                nano_nano_btk_node26_parser_updates.validate_original(manifest, lock, feature=feature)
                self.assertEqual(len(paths), 30)
                self.assertEqual(manifest['engines'], {'node': '>=26'})
                self.assertEqual(lock['packages']['node_modules/marked']['version'],
                                 '18.3.0' if label == 'marked-18-3' else '18.1.2')
                self.assertEqual(lock['packages']['node_modules/linkedom']['version'],
                                 '0.18.13' if label == 'marked' else '0.18.14')
                self.assertEqual(lock['packages']['node_modules/exceljs']['version'], '4.4.0')
                self.assertNotIn('node_modules/exceljs', paths)
                self.assertNotIn('node_modules/canvas', paths)
                self.assertEqual('node_modules/@acemir/cssom' in paths, label != 'marked')
                self.assertEqual('node_modules/cssom' in paths, label == 'marked')
                projected = self.projected(lock, selected, paths)
                nano_nano_btk_node26_parser_updates.validate_projection(lock, projected, feature=feature)
                for path in paths:
                    self.assertEqual(projected['packages'][path], lock['packages'][path])

    def test_changed_inputs_and_wrong_profile_are_rejected(self):
        for label, feature, source, manifest, lock, commit, blobs, selected, paths in self.profiles():
            with self.subTest(profile=label), tempfile.TemporaryDirectory() as tmp:
                changed = Path(tmp)
                for name in blobs:
                    (changed / name).write_bytes((source / name).read_bytes())
                with (changed / 'package.json').open('a') as stream:
                    stream.write(' ')
                with self.assertRaisesRegex(ValueError, 'blob mismatch'):
                    nano_nano_btk_node26_parser_updates.read_snapshot(changed, blobs=blobs)
                with self.assertRaisesRegex(ValueError, 'blob mismatch'):
                    nano_nano_btk_node26_parser_updates.read_snapshot(source, blobs=nano_nano_btk_node26_parser_updates.BTK_NODE26_SOURCE_BLOBS)

    def test_projection_rejects_mutated_retained_records(self):
        for label, feature, source, manifest, lock, commit, blobs, selected, paths in self.profiles():
            for mode in ('version', 'integrity', 'resolved', 'dependencies', 'peer', 'engine', 'extra', 'missing', 'same-count'):
                projected = self.projected(lock, selected, paths)
                if mode == 'version': projected['packages']['node_modules/marked']['version'] = '18.1.1'
                if mode == 'integrity': projected['packages']['node_modules/marked']['integrity'] = 'sha512-wrong'
                if mode == 'resolved': projected['packages']['node_modules/marked']['resolved'] += '?changed'
                if mode == 'dependencies': projected['packages']['node_modules/marked']['dependencies'] = {'canvas': '*'}
                if mode == 'peer': projected['packages']['node_modules/linkedom']['peerDependenciesMeta']['canvas']['optional'] = False
                if mode == 'engine': projected['packages']['']['engines'] = {'node': '>=24'}
                if mode == 'extra': projected['packages']['node_modules/canvas'] = {}
                if mode == 'missing': del projected['packages']['node_modules/marked']
                if mode == 'same-count': projected['packages']['node_modules/canvas'] = projected['packages'].pop('node_modules/marked')
                with self.subTest(profile=label, mode=mode), self.assertRaises(ValueError):
                    nano_nano_btk_node26_parser_updates.validate_projection(lock, projected, feature=feature)

    def test_original_rejects_wrong_engine_and_peer(self):
        for label, feature, source, manifest, lock, commit, blobs, selected, paths in self.profiles():
            for mode in ('engine', 'peer', 'direct', 'manifest-lock'):
                m, l = copy.deepcopy(manifest), copy.deepcopy(lock)
                if mode == 'engine': m['engines'] = {'node': '>=24'}
                if mode == 'peer': l['packages']['node_modules/linkedom']['peerDependencies']['canvas'] = '*'
                if mode == 'direct':
                    m['devDependencies']['canvas'] = '*'
                    l['packages']['']['devDependencies']['canvas'] = '*'
                if mode == 'manifest-lock': l['packages']['']['devDependencies']['marked'] = '^99.0.0'
                with self.subTest(profile=label, mode=mode), self.assertRaises(ValueError):
                    nano_nano_btk_node26_parser_updates.validate_original(m, l, feature=feature)

    def test_dependency_only_required_before_npm(self):
        for label, feature, source, *_ in self.profiles():
            with self.subTest(profile=label), tempfile.TemporaryDirectory() as tmp, patch.object(nano_nano_btk_node26_parser_updates.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'requires --dependencies-only'):
                    nano_nano_btk_node26_parser_updates.prepare(source, Path(tmp), feature=feature)
                run.assert_not_called()

    def test_prepare_receipts_do_not_claim_install_or_copy_source(self):
        for label, feature, source, manifest, lock, commit, blobs, selected, paths in self.profiles():
            def fake_npm(argv, **kwargs):
                if argv[1:] == ['--version']:
                    return subprocess.CompletedProcess(argv, 0, '11.9.0-test\n', '')
                self.assertEqual(argv[1:7], ['install', '--package-lock-only', '--offline', '--ignore-scripts', '--no-audit', '--no-fund'])
                project = Path(kwargs['cwd'])
                self.assertEqual({p.name for p in project.iterdir()}, {'package.json', 'package-lock.json'})
                (project / 'package-lock.json').write_text(json.dumps(self.projected(lock, selected, paths)))
                return subprocess.CompletedProcess(argv, 0, '', '')
            with self.subTest(profile=label), tempfile.TemporaryDirectory() as tmp, patch.object(nano_nano_btk_node26_parser_updates.shutil, 'which', return_value=sys.executable), patch.object(nano_nano_btk_node26_parser_updates.subprocess, 'run', side_effect=fake_npm):
                live = Path(tmp) / 'checkout'
                live.mkdir()
                snapshot = {name: (source / name).read_bytes() for name in blobs}
                for name, data in snapshot.items():
                    (live / name).write_bytes(data)
                (live / 'tests').mkdir()
                (live / 'tests/live.spec.ts').write_text("throw new Error('never copy or execute')")
                (live / '.npmrc').write_text('registry=https://invalid.example')
                selected_feature = nano_nano_btk_node26_parser_updates.select_btk_node26_profile(live)
                output = nano_nano_btk_node26_parser_updates.prepare(live, Path(tmp) / 'out', feature=selected_feature, dependencies_only=True)
                receipt = json.loads((output / 'receipt.json').read_text())
                self.assertEqual(receipt['feature'], feature)
                self.assertEqual(receipt['source_commit'], commit)
                self.assertEqual(receipt['source_git_blobs'], blobs)
                self.assertEqual(receipt['candidate_locked_package_records'], 30)
                self.assertEqual(receipt['npm_root_metadata_changes']['engines'], {'node': '>=26'})
                self.assertIsNone(receipt['installed_package_count'])
                self.assertIsNone(receipt['installed_bytes'])
                self.assertFalse(receipt['checkout_head_verified'])
                self.assertTrue(receipt['dependencies_only'])
                self.assertFalse(receipt['application_source_staged'])
                self.assertFalse((output / 'browser-test-kit/node_modules').exists())
                self.assertEqual({p.name for p in (output / 'browser-test-kit').iterdir()}, {'package.json', 'package-lock.json'})
                self.assertEqual(nano_nano_btk_node26_parser_updates.read_snapshot(live, blobs=blobs), snapshot)
                self.assertEqual({p.name: p.read_bytes() for p in (output / 'inputs').iterdir()}, snapshot)


class ReviewedProfileSelectionTests(unittest.TestCase):
    def setUp(self):
        self.nano = nano_nano_btk_node26_parser_updates
        self.fixture = ROOT / 'tests/fixtures/btk-node26-marked-18-3'
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.copy_inputs(self.fixture)

    def copy_inputs(self, fixture):
        for name in ('package.json', 'package-lock.json'):
            (self.source / name).write_bytes((fixture / name).read_bytes())

    def test_selects_new_and_historical_profiles_by_exact_input_pair(self):
        fixtures = [
            ('btk-node26', self.nano.BTK_NODE26_FEATURE),
            ('btk-node26-marked', self.nano.BTK_NODE26_MARKED_FEATURE),
            ('btk-node26-parsers', self.nano.BTK_NODE26_PARSERS_FEATURE),
            ('btk-node26-marked-18-3', self.nano.BTK_NODE26_MARKED_18_3_FEATURE),
        ]
        for folder, feature in fixtures:
            with self.subTest(fixture=folder):
                self.assertEqual(self.nano.select_btk_node26_profile(ROOT / 'tests/fixtures' / folder), feature)

    def test_selection_ignores_live_application_and_checkout_npm_config(self):
        (self.source / 'test.js').write_text('throw new Error("live source")')
        (self.source / '.npmrc').write_text('registry=https://invalid.example')
        self.assertEqual(self.nano.select_btk_node26_profile(self.source),
                         self.nano.BTK_NODE26_MARKED_18_3_FEATURE)

    def test_each_input_is_byte_checked_and_unregistered_pair_is_rejected(self):
        for name in ('package.json', 'package-lock.json'):
            path = self.source / name
            original = path.read_bytes()
            for replacement in (original + b' ', (ROOT / 'tests/fixtures/btk-node26-parsers' / name).read_bytes()):
                with self.subTest(file=name, mixed=replacement != original + b' '), patch.object(self.nano.subprocess, 'run') as run:
                    path.write_bytes(replacement)
                    with self.assertRaisesRegex(ValueError, 'no reviewed Node 26 BTK profile') as raised:
                        self.nano.select_btk_node26_profile(self.source)
                    for input_name in ('package.json', 'package-lock.json'):
                        self.assertIn(input_name, str(raised.exception))
                        self.assertIn(self.nano.git_blob((self.source / input_name).read_bytes()),
                                      str(raised.exception))
                    self.assertIn('parent commit/helper SHA-256', str(raised.exception))
                    run.assert_not_called()
                path.write_bytes(original)

    def test_missing_oversized_or_symlink_inputs_are_rejected_before_selection(self):
        for name in ('package.json', 'package-lock.json'):
            path = self.source / name
            original = path.read_bytes()
            for mode in ('missing', 'oversized', 'symlink'):
                with self.subTest(file=name, mode=mode), patch.object(self.nano.subprocess, 'run') as run:
                    path.unlink()
                    if mode == 'oversized':
                        path.write_bytes(b' ' * (self.nano.MAX_INPUT_BYTES + 1))
                    elif mode == 'symlink':
                        path.symlink_to(self.fixture / name)
                    with self.assertRaises(ValueError):
                        self.nano.select_btk_node26_profile(self.source)
                    run.assert_not_called()
                    if path.exists() or path.is_symlink():
                        path.unlink()
                    path.write_bytes(original)

    def test_ambiguous_registration_fails_instead_of_using_dictionary_order(self):
        duplicate = self.nano.BTK_NODE26_PROFILES[self.nano.BTK_NODE26_MARKED_18_3_FEATURE]
        with patch.dict(self.nano.BTK_NODE26_PROFILES, {'duplicate-profile': duplicate}):
            with self.assertRaisesRegex(ValueError, 'ambiguous reviewed Node 26 BTK profiles'):
                self.nano.select_btk_node26_profile(self.source)

    def test_selected_profile_does_not_authorize_later_changed_inputs(self):
        feature = self.nano.select_btk_node26_profile(self.source)
        for name in ('package.json', 'package-lock.json'):
            path = self.source / name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            output = self.root / 'prepared'
            with self.subTest(file=name), patch.object(self.nano.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'blob mismatch'):
                    self.nano.prepare(self.source, output, feature=feature, dependencies_only=True)
                run.assert_not_called()
                self.assertFalse(output.exists())
            path.write_bytes(original)

    def test_old_parser_profile_still_rejects_marked_18_3_inputs_before_npm(self):
        output = self.root / 'prepared'
        with patch.object(self.nano.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'blob mismatch'):
                self.nano.prepare(self.source, output, feature=self.nano.BTK_NODE26_PARSERS_FEATURE,
                                  dependencies_only=True)
            run.assert_not_called()
        self.assertFalse(output.exists())

    def test_unreviewed_excluded_record_or_direct_dependency_fails_before_preparation(self):
        for mode in ('excluded-record', 'extra-direct'):
            with self.subTest(mode=mode):
                self.copy_inputs(self.fixture)
                lock_path = self.source / 'package-lock.json'
                lock = json.loads(lock_path.read_bytes())
                if mode == 'excluded-record':
                    lock['packages']['node_modules/exceljs']['integrity'] = 'sha512-unreviewed'
                else:
                    manifest_path = self.source / 'package.json'
                    manifest = json.loads(manifest_path.read_bytes())
                    manifest['devDependencies']['canvas'] = '*'
                    lock['packages']['']['devDependencies']['canvas'] = '*'
                    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
                lock_path.write_text(json.dumps(lock, indent=2) + '\n')
                before = {p.name: p.read_bytes() for p in self.source.iterdir()}
                output = self.root / 'prepared'
                with patch.object(self.nano.subprocess, 'run') as run:
                    with self.assertRaisesRegex(ValueError, 'no reviewed Node 26 BTK profile'):
                        feature = self.nano.select_btk_node26_profile(self.source)
                        self.nano.prepare(self.source, output, feature=feature, dependencies_only=True)
                    run.assert_not_called()
                self.assertFalse(output.exists())
                self.assertEqual({p.name: p.read_bytes() for p in self.source.iterdir()}, before)

    def test_selected_profile_rejects_a_switch_to_another_reviewed_pair(self):
        feature = self.nano.select_btk_node26_profile(self.source)
        self.copy_inputs(ROOT / 'tests/fixtures/btk-node26-parsers')
        self.assertEqual(self.nano.select_btk_node26_profile(self.source), self.nano.BTK_NODE26_PARSERS_FEATURE)
        output = self.root / 'prepared'
        with patch.object(self.nano.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'blob mismatch'):
                self.nano.prepare(self.source, output, feature=feature, dependencies_only=True)
            run.assert_not_called()
        self.assertFalse(output.exists())

    def test_preparation_rejects_npm_mutation_and_cleans_only_its_output(self):
        for mode in ('retained-record', 'same-count-paths', 'source-pair'):
            with self.subTest(mode=mode):
                self.copy_inputs(self.fixture)
                feature = self.nano.select_btk_node26_profile(self.source)
                _, blobs, selected, paths = self.nano.BTK_NODE26_PROFILES[feature]
                snapshot = self.nano.read_snapshot(self.source, blobs=blobs)
                original = json.loads(snapshot['package-lock.json'])
                projected = ParserProfileTests.projected(original, selected, paths)
                output = self.root / 'prepared'
                output.mkdir(exist_ok=True)
                keep = output / 'keep'
                keep.write_text('unrelated output')

                def fake_npm(argv, **kwargs):
                    if argv[1:] == ['--version']:
                        return subprocess.CompletedProcess(argv, 0, '11.9.0-test\n', '')
                    self.assertEqual(argv[1:7], ['install', '--package-lock-only', '--offline', '--ignore-scripts', '--no-audit', '--no-fund'])
                    if mode == 'retained-record':
                        projected['packages']['node_modules/marked']['integrity'] = 'sha512-changed'
                    if mode == 'same-count-paths':
                        projected['packages']['node_modules/canvas'] = projected['packages'].pop('node_modules/marked')
                    if mode == 'source-pair':
                        self.copy_inputs(ROOT / 'tests/fixtures/btk-node26-parsers')
                    (Path(kwargs['cwd']) / 'package-lock.json').write_text(json.dumps(projected))
                    return subprocess.CompletedProcess(argv, 0, '', '')

                with patch.object(self.nano.shutil, 'which', return_value=sys.executable), patch.object(self.nano.subprocess, 'run', side_effect=fake_npm):
                    with self.assertRaises(ValueError):
                        self.nano.prepare(self.source, output, feature=feature, dependencies_only=True)
                self.assertEqual(list(output.iterdir()), [keep])
                self.assertEqual(keep.read_text(), 'unrelated output')
                if mode != 'source-pair':
                    self.assertEqual(self.nano.read_snapshot(self.source, blobs=blobs), snapshot)


if __name__ == "__main__":
    unittest.main()
