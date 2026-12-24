"""Vendor registry contracts: enrollment, baselines, snapshots, packaging, renames and recreate failures."""

import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[1]
import vendor_catalog
import vendor_consumers
import vendor_consumers as consumers
import vendor_sync
import vendor_sync as sync
from test_vendor_child_bootstrap import child_fixture
from test_vendor_sync import _staging_left, entry, lock


from repo_cli import load_cli_args


_cli_args = load_cli_args()
def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


Command = _cli_args.Command
run_command = _cli_args.run_command


# ═══ · vendor adopted enrollment ═════════════════════════════════════════════════════════════════════════
# Advisory skips cannot revoke parent-registered adopted copies.


@pytest.mark.parametrize('fault', [None, 'file', 'file_and_lock', 'unregistered', 'source_failure'])
def test_skipped_adopted_copy_still_requires_source_and_child_integrity(tmp_path, monkeypatch, fault):
    parent, child, lock = child_fixture(tmp_path, monkeypatch)
    catalog_path = parent / 'vendor-catalog.toon'
    catalog = vendor_catalog.load(catalog_path)
    for row in catalog['tools']:
        row['consumers']['owner/child'] = {'enrollment': 'skipped', 'reason': 'parent_managed_tool'}
    catalog_path.write_text(vendor_catalog.dumps(catalog))
    if fault in ('file', 'file_and_lock'):
        altered = b'altered\n'
        (child / 'vendor/tool.py').write_bytes(altered)
        if fault == 'file_and_lock':
            lock['files'][0]['blob_sha'] = sync.git_blob(altered)
            lock['files'][0]['sha256'] = sync.hashlib.sha256(altered).hexdigest()
            (child / 'vendor.lock.json').write_text(json.dumps(lock))
    if fault == 'unregistered':
        lock['files'][0]['destination'] = 'vendor/unregistered.py'
        (child / 'vendor.lock.json').write_text(json.dumps(lock))
    if fault == 'source_failure':
        def fail(*args):
            raise ValueError(sync.PUBLIC_GIT_FETCH_ERROR)
        monkeypatch.setattr(sync, '_public_git_snapshot', fail)
    if fault is None:
        sync.run_child_ci(child, child / 'ref.json', 'owner/child', parent_root=parent)
    else:
        with pytest.raises(ValueError):
            sync.run_child_ci(child, child / 'ref.json', 'owner/child', parent_root=parent)


# ═══ · vendor baseline rollout ═══════════════════════════════════════════════════════════════════════════
# Keep the reviewed fleet observation baseline internally consistent.
#
# ═══ · vendor dispatch packaging ═════════════════════════════════════════════════════════════════════════
# Explicit module packaging must not make unrelated source adapters importable.

SPEC = importlib.util.spec_from_file_location("vendor_dispatch", ROOT / "pilot/vendor_dispatch.py")
dispatch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dispatch)
PROJECT = """[build-system]
requires = ["setuptools>=64"]
build-backend = "setuptools.build_meta"
[project]
name = "sample"
requires-python = ">=3.11"
dependencies = []
[tool.setuptools]
py-modules = ["xprobe"]
"""
ENV = dispatch.Env((3, 12, 0), False, False, True, 26)

class VendorDispatchTransportTests(unittest.TestCase):
    class Response(BytesIO):
        status = 200

    def test_get_recovers_connection_reset_and_wrapped_timeout(self):
        for error in (ConnectionResetError(104, "Connection reset by peer"),
                      dispatch.URLError(TimeoutError("temporary timeout"))):
            with self.subTest(error=error), patch.object(dispatch, "urlopen",
                    side_effect=[error, self.Response(b"verified")]) as fetch, \
                    patch.object(dispatch.time, "sleep") as sleep:
                self.assertEqual(dispatch.http_get("https://example.invalid/source"), (200, b"verified"))
                self.assertEqual(fetch.call_count, 2)
                self.assertEqual(fetch.call_args_list[0], fetch.call_args_list[1])
                sleep.assert_called_once_with(1)

    def test_get_recovers_response_read_reset(self):
        class Broken(self.Response):
            def read(self, *args):
                raise ConnectionResetError(104, "Connection reset by peer")
        with patch.object(dispatch, "urlopen",
                side_effect=[Broken(), self.Response(b"complete")]) as fetch, \
                patch.object(dispatch.time, "sleep"):
            self.assertEqual(dispatch.http_get("https://example.invalid/source"), (200, b"complete"))
            self.assertEqual(fetch.call_count, 2)

    def test_get_retries_transient_http_but_preserves_final_status(self):
        url = "https://example.invalid/source"
        def unavailable():
            return HTTPError(url, 503, "temporary", None, BytesIO(b"unavailable"))
        for outcomes, expected, calls in (
            ([unavailable(), self.Response(b"ok")], (200, b"ok"), 2),
            ([unavailable(), unavailable(), unavailable()], (503, b"unavailable"), 3),
        ):
            with self.subTest(calls=calls), patch.object(dispatch, "urlopen",
                    side_effect=outcomes) as fetch, patch.object(dispatch.time, "sleep") as sleep:
                self.assertEqual(dispatch.http_get(url), expected)
                self.assertEqual(fetch.call_count, calls)
                self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2][:calls-1])

    def test_get_rejects_persistent_transport_and_does_not_retry_access_or_limits(self):
        url = "https://example.invalid/source"
        reset = ConnectionResetError(104, "Connection reset by peer")
        with patch.object(dispatch, "urlopen", side_effect=reset) as fetch, \
                patch.object(dispatch.time, "sleep") as sleep:
            with self.assertRaises(ConnectionResetError):
                dispatch.http_get(url)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])
        for status in (400, 403, 404, 429):
            with self.subTest(status=status), patch.object(dispatch, "urlopen", side_effect=
                    HTTPError(url, status, "client error", None, BytesIO(b"unchanged"))) as fetch, \
                    patch.object(dispatch.time, "sleep") as sleep:
                self.assertEqual(dispatch.http_get(url), (status, b"unchanged"))
                fetch.assert_called_once()
                sleep.assert_not_called()
        with patch.object(dispatch, "urlopen", side_effect=dispatch.URLError("certificate invalid")) as fetch, \
                patch.object(dispatch.time, "sleep") as sleep:
            with self.assertRaises(dispatch.URLError):
                dispatch.http_get(url)
            fetch.assert_called_once()
            sleep.assert_not_called()
        with patch.object(dispatch, "MAX_BYTES", 2), patch.object(dispatch, "urlopen",
                return_value=self.Response(b"too large")) as fetch, patch.object(dispatch.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "response exceeds byte limit"):
                dispatch.http_get(url)
            fetch.assert_called_once()
            sleep.assert_not_called()


class VendorCICheckoutTests(unittest.TestCase):
    def test_verified_checkout_and_runtime(self):
        env = ENV
        sha = "a" * 40
        with patch.object(dispatch.subprocess, "check_output", return_value=sha + "\n") as git:
            dispatch.verify_ci_checkout(sha, env)
            self.assertEqual(git.call_args.args[0], [
                "git", "-C", str(dispatch.ROOT), "rev-parse", "--verify", "HEAD^{commit}"])
            self.assertEqual(git.call_args.kwargs["timeout"], 30)
            with self.assertRaisesRegex(SystemExit, "SHA mismatch"):
                dispatch.verify_ci_checkout("b" * 40, env)
        with patch.object(dispatch.subprocess, "check_output", side_effect=OSError("missing git")):
            with self.assertRaisesRegex(SystemExit, "cannot verify"):
                dispatch.verify_ci_checkout(sha, env)

    def test_invalid_runtime_and_sha_fail_before_git(self):
        env = ENV
        with patch.object(dispatch.subprocess, "check_output") as git:
            for invalid in (env._replace(python=(3, 11, 0)), env._replace(no_site=True), env._replace(offline=True),
                            env._replace(node=None), env._replace(node=25), env._replace(uv=False)):
                with self.subTest(env=invalid), self.assertRaises(SystemExit):
                    dispatch.verify_ci_checkout("a" * 40, invalid)
            with self.assertRaises(SystemExit):
                dispatch.verify_ci_checkout("abc", env)
            git.assert_not_called()


def test_ci_lock_mode_cannot_skip_or_rewrite(tmp_path, monkeypatch):
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps({"schema": dispatch.LOCK_SCHEMA, "files": []}), encoding="utf-8")
    args = ["--manifest", str(lock), "--verify-ci-lock", "a" * 40]
    monkeypatch.setattr(dispatch, "current_env", lambda *_: ENV)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    with patch.object(dispatch, "verify_ci_checkout") as verify, patch.object(dispatch, "dispatch", return_value=[]) as run:
        for flags in (["--record"], ["--offline"], ["--dry-run"], ["--assume-python", "3.15"],
                      ["--resolve-ref", "main"], ["--preserve-missing-catalog-sources"]):
            with pytest.raises(SystemExit):
                dispatch.main(args + flags)
        verify.assert_not_called()
        run.assert_not_called()
        assert dispatch.main(args) == 0
        verify.assert_called_once()
        run.assert_called_once()
        lock.write_text(json.dumps({"schema": dispatch.CATALOG_SCHEMA, "tools": []}), encoding="utf-8")
        with pytest.raises(SystemExit, match="requires vendor-lock/1"):
            dispatch.main(args)
        assert run.call_count == 1


class ExplicitModules(unittest.TestCase):
    def test_installed_module_uses_uv(self):
        self.assertEqual(dispatch.classify("xprobe.py", ENV, dispatch.Probe(PROJECT, None)).action, "uv")
        below = dispatch.classify("xprobe.py", ENV._replace(python=(3, 11, 0)), dispatch.Probe(PROJECT, None))
        self.assertEqual((below.action, "floor 3.12" in below.reason), ("skip", True))

    def test_adapter_uses_verified_fetch(self):
        self.assertEqual(dispatch.classify("scripts/xprobe_pytest.py", ENV, dispatch.Probe(PROJECT, None)).action, "fetch")

    def test_missing_explicit_metadata_keeps_existing_import_check(self):
        project = PROJECT.split("[tool.setuptools]")[0]
        self.assertEqual(dispatch.classify("adapter.py", ENV, dispatch.Probe(project, None)).action, "uv")

    def test_offline_and_no_site_do_not_fetch(self):
        for env in (ENV._replace(offline=True), ENV._replace(no_site=True)):
            self.assertEqual(dispatch.classify("scripts/xprobe_pytest.py", env, dispatch.Probe(PROJECT, None)).action, "skip")

    def test_discovery_root_retains_original_source(self):
        project = PROJECT + 'package-dir = { "" = "tools" }\n'
        probe = dispatch.Probe(project, None)
        self.assertEqual(dispatch.classify("tools/xprobe.py", ENV, probe).action, "uv")
        for source in ("scripts/xprobe.py", "tools/nested/xprobe.py", "tools/unlisted.py"):
            with self.subTest(source=source):
                self.assertEqual(dispatch.classify(source, ENV, probe).action, "fetch")

    def test_multiple_package_roots_do_not_guess(self):
        project = PROJECT.split("[tool.setuptools]")[0] + '[tool.setuptools]\npackage-dir = { "" = "tools", "other" = "scripts" }\n'
        self.assertEqual(dispatch.classify("scripts/other.py", ENV, dispatch.Probe(project, None)).action, "fetch")

    def test_nested_package_sources_use_verified_fetch(self):
        project = PROJECT.split("[tool.setuptools]")[0].replace("setuptools.build_meta", "hatchling.build")
        sources = ["pkg/github_public_resolver.py", "pkg/adapters/html_snapshot.py"]
        catalog = {"schema": dispatch.CATALOG_SCHEMA, "tools": [
            {"repository": "example/toolkit", "source": source, "commit": "a" * 40}
            for source in sources
        ]}
        with (patch.object(dispatch, "load_probe", return_value=dispatch.Probe(project, None)),
              patch.object(dispatch, "fetch_digests", return_value=("b" * 40, "c" * 64, "d" * 40)) as fetch):
            rows = dispatch.dispatch(catalog, ENV, "main", None, lambda *a: self.fail("must not install"))
        self.assertEqual([call.args[2] for call in fetch.call_args_list], sources)
        self.assertEqual([(row["action"], row["commit"], row["sha256"]) for row in rows],
                         [("fetch", "b" * 40, "c" * 64)] * len(sources))

    def test_fetch_not_install_and_failure_not_hidden(self):
        catalog = {"schema": "vendor-catalog/1", "tools": [{"repository": "example/xprobe", "source": "scripts/xprobe_pytest.py", "commit": "a"*40}]}
        with patch.object(dispatch, "load_probe", return_value=dispatch.Probe(PROJECT, None)), patch.object(dispatch, "fetch_digests", return_value=("a"*40, "b"*64, "c"*40)) as fetch:
            rows = dispatch.dispatch(catalog, ENV, None, None, lambda *a: self.fail("must not install"))
        self.assertEqual(rows[0]["action"], "fetch")
        self.assertEqual(rows[0]["sha256"], "b"*64)
        fetch.assert_called_once()
        with patch.object(dispatch, "load_probe", return_value=dispatch.Probe(PROJECT, None)), patch.object(dispatch, "fetch_digests", side_effect=RuntimeError("bad source")):
            rows = dispatch.dispatch(catalog, ENV, None, None, lambda *a: self.fail("must not install"))
        self.assertEqual(rows[0]["action"], "error")


# ═══ · vendor integration baselines ══════════════════════════════════════════════════════════════════════
# Keep the Aoi and Flutter source/LICENSE topology together across integration.


def test_explicit_source_validation_keeps_network_pin_verification(monkeypatch):
    document = {"schema": "vendor-catalog/1", "tools": [{
        "repository": "owner/tool", "source": "tool.py", "commit": "a" * 40,
        "reason": "reviewed fixture",
    }]}
    checked = []
    monkeypatch.setattr(
        vendor_sync,
        "public_commit_exists",
        lambda repo, commit, **kwargs: checked.append((repo, commit, kwargs.get("entry_label"))),
    )
    vendor_catalog.validate(document, verify_pins=True)
    assert checked == [("owner/tool", "a" * 40, "tool.py@" + ("a" * 40)[:7])]
    document["tools"][0].pop("source")
    with pytest.raises(ValueError, match="source required"):
        vendor_catalog.validate(document, verify_pins=True)
    assert len(checked) == 1


# ═══ · vendor pending enrollment ═════════════════════════════════════════════════════════════════════════
# PR-added registry entries are pending enrollment until the child adopts them.

CHILD = "owner/child"


def _registry(*extra):
    entries = [{"repository": "owner/tool", "source": "tool.py", "destination": "vendor/tool.py"}]
    entries += list(extra)
    return {"schema": "vendor-consumers/1", "consumers": [
        {"repository": CHILD, "lock": "vendor.lock.json", "entries": entries},
        {"repository": sync.PARENT_REPOSITORY, "lock": "vendor.lock.json",
         "entries": [{"repository": "owner/tool", "source": "tool.py", "destination": "vendor/tool.py"}]},
    ]}


NEW = {"repository": "owner/other", "source": "x.py", "destination": "vendor/x.py"}


def test_pure_addition_is_pending():
    pending = sync.pending_enrollments(_registry(NEW), _registry())
    assert pending == [{"consumer": CHILD, **NEW}]
    stripped = sync._registry_without_pending(_registry(NEW), pending)
    assert stripped == _registry()


def test_no_base_change_has_no_pending():
    assert sync.pending_enrollments(_registry(), _registry()) == []


def test_license_only_addition_is_removed_from_normalized_audit_registry():
    base = _registry()
    head = copy.deepcopy(base)
    head["consumers"][0]["entries"][0]["license"] = "vendor/tool-LICENSE"
    original = copy.deepcopy(head)
    pending = sync.pending_enrollments(head, base)
    assert pending == [{"consumer": CHILD, "repository": "owner/tool",
                        "source": "LICENSE", "destination": "vendor/tool-LICENSE"}]
    assert sync._registry_without_pending(head, pending) == base
    assert head == original


def test_modified_entry_is_not_pending():
    head = _registry(NEW)
    head["consumers"][0]["entries"][0]["destination"] = "vendor/renamed.py"
    assert sync.pending_enrollments(head, _registry()) == []


def test_removed_entry_is_not_pending():
    base = _registry(NEW)
    assert sync.pending_enrollments(_registry(), base) == []


def test_new_consumer_and_parent_entries_are_not_pending():
    base = _registry()
    head = copy.deepcopy(base)
    head["consumers"][1]["entries"].append(NEW)
    head["consumers"].append({"repository": "owner/new", "lock": "vendor.lock.json", "entries": [NEW]})
    assert sync.pending_enrollments(head, base) == []


def _run(monkeypatch, tmp_path, registry, *, adopted=None, **kwargs):
    seen = {}
    adopted = _registry() if adopted is None else adopted
    def load_recorded(registry, document, name, **kwargs):
        assert name == CHILD
        assert document["heads"][CHILD]["sha"] == "1" * 40
        return {"files": adopted["consumers"][0]["entries"]}
    monkeypatch.setattr(sync, "_load_recorded_child_lock", load_recorded)
    sha = "1" * 40
    head = {"sha": sha, "repository_id": 5}
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "vendor-child-ci.workflow.yml").write_text("name: stub\n")
    monkeypatch.setattr(sync, "monitored_repositories", lambda *a, **k: [CHILD])
    monkeypatch.setattr(sync, "fetch_child_head_record", lambda *a, **k: dict(head))
    monkeypatch.setattr(sync, "validate_child_heads", lambda d: d)
    monkeypatch.setattr(sync, "verify_repository_id_identity", lambda **k: None)
    monkeypatch.setattr(sync, "_split_extra_heads", lambda *a, **k: ([], 0))
    monkeypatch.setattr(sync, "_copy_parent_vendor_baseline", lambda *a: tmp_path)
    monkeypatch.setattr(sync, "_offline_parent_vendor_check", lambda *a: {})

    def audit(audit_registry, *a, **k):
        seen["registry"] = audit_registry
        normalized = vendor_consumers.validate(audit_registry)
        child = [c for c in normalized["consumers"] if c["repository"] == CHILD][0]
        ok = child["entries"] == vendor_consumers.validate(adopted)["consumers"][0]["entries"]
        failures = [] if ok else [{"repository": CHILD, "message": "consumer topology mismatch against parent registry"}]
        return [], {"failures": [], "missing": []}, {"checked": [], "failures": failures,
                                                     "failure_count": len(failures)}
    monkeypatch.setattr(sync, "_baseline_audit_blocked", audit)
    document = {"schema": sync.CHILD_HEADS_SCHEMA, "ref": "main", "heads": {CHILD: dict(head)}}
    return sync.run_parent_child_ci(registry, document, parent_root=tmp_path,
                                    skip_source_diff=True, **kwargs), seen


def test_pr_validation_with_base_reports_pending_and_passes(monkeypatch, tmp_path):
    report, _ = _run(monkeypatch, tmp_path, _registry(NEW), pr_validation=True,
                     base_registry=_registry())
    assert report["pending_enrollment_count"] == 1
    assert report["failure_count"] == 0


def test_pr_validation_without_base_stays_strict(monkeypatch, tmp_path):
    report, _ = _run(monkeypatch, tmp_path, _registry(NEW), pr_validation=True)
    assert report["pending_enrollment_count"] == 0
    assert report["failure_count"] == 1


def test_license_only_pr_addition_is_report_only(monkeypatch, tmp_path):
    head = _registry()
    head["consumers"][0]["entries"][0]["license"] = "vendor/tool-LICENSE"
    report, seen = _run(monkeypatch, tmp_path, head, pr_validation=True,
                        base_registry=_registry())
    assert report["pending_enrollment_count"] == 1
    assert report["failure_count"] == 0
    assert seen["registry"] == _registry()


def test_license_only_addition_without_pr_base_stays_strict(monkeypatch, tmp_path):
    head = _registry()
    head["consumers"][0]["entries"][0]["license"] = "vendor/tool-LICENSE"
    report, _ = _run(monkeypatch, tmp_path, head)
    assert report["pending_enrollment_count"] == 0
    assert report["failure_count"] == 1


def test_modified_entry_stays_strict_with_base(monkeypatch, tmp_path):
    head = _registry(NEW)
    head["consumers"][0]["entries"][0]["destination"] = "vendor/renamed.py"
    report, _ = _run(monkeypatch, tmp_path, head, pr_validation=True, base_registry=_registry(NEW))
    assert report["failure_count"] == 1


def test_base_registry_requires_pr_validation(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        _run(monkeypatch, tmp_path, _registry(NEW), base_registry=_registry())


def test_workflow_passes_base_registry_only_for_pull_requests():
    from pathlib import Path
    import yaml
    workflow = yaml.load((Path(__file__).resolve().parents[1] /
                          ".github/workflows/vendor-parent-child-ci.yml").read_text(),
                         Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    assert jobs["validate"]["if"] == "github.event_name == 'pull_request'"
    step = next(s for s in jobs["validate"]["steps"] if "--pr-validation" in s.get("run", ""))
    assert step["env"]["PR_BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    assert '--pr-base-sha "$PR_BASE_SHA"' in step["run"]
    assert "--pr-base-sha" not in jobs["autofix"]["steps"][-1]["run"]


def test_parent_ci_scope_and_base_registry_are_exact(monkeypatch, tmp_path):
    import vendor_sync as sync
    sha = "a" * 40
    calls = []
    def git(argv, **kwargs):
        calls.append(argv)
        if "ls-tree" in argv:
            return (consumers.REGISTRY_PATH + "\0").encode()
        if "show" in argv:
            return consumers.dumps_jsonl(_registry()).encode()
        return b'docs/a.md\0vendor/x.py\0'
    monkeypatch.setattr(sync, "_git_run", git)
    assert sync.parent_child_ci_scope(tmp_path, sha)
    assert sync.parent_ci_base_registry(tmp_path, sha) == _registry()
    assert sha + "...HEAD" in calls[0] and "--no-renames" in calls[0]
    assert "ls-tree" in calls[1] and sha in calls[1]
    assert sha + ":" + consumers.REGISTRY_PATH in calls[2]
    with pytest.raises(ValueError):
        sync.parent_child_ci_scope(tmp_path, "main")
    monkeypatch.setattr(sync, "_git_run", lambda *a, **k: b"docs/readme.md\0")
    output = tmp_path / "output"
    assert sync.main(["parent-child-ci-scope", "--root", str(tmp_path),
                      "--pr-base-sha", sha, "--scope-output", str(output)]) == 0
    assert output.read_text() == "run=false\n"
    monkeypatch.setattr(sync, "_git_run", lambda *a, **k: b"vendor/x.py")
    with pytest.raises(ValueError):
        sync.parent_child_ci_scope(tmp_path, sha)


def test_pr_addition_already_in_recorded_lock_remains_audited(monkeypatch, tmp_path):
    report, seen = _run(monkeypatch, tmp_path, _registry(NEW), adopted=_registry(NEW),
                        pr_validation=True, base_registry=_registry())
    assert report["pending_enrollment_count"] == 0
    assert report["failure_count"] == 0
    assert seen["registry"] == _registry(NEW)


def test_partial_adoption_only_defers_absent_entries(monkeypatch, tmp_path):
    other = {"repository": "owner/other", "source": "y.py", "destination": "vendor/y.py"}
    report, seen = _run(monkeypatch, tmp_path, _registry(NEW, other), adopted=_registry(NEW),
                        pr_validation=True, base_registry=_registry())
    assert report["pending_enrollment_count"] == 1
    assert report["failure_count"] == 0
    assert seen["registry"] == _registry(NEW)


def test_failed_recorded_lock_read_does_not_defer_validation(monkeypatch):
    def fail(*args, **kwargs):
        raise ValueError("child repository id mismatch")
    monkeypatch.setattr(sync, "_load_recorded_child_lock", fail)
    pending = sync.pending_enrollments(_registry(NEW), _registry())
    assert sync._unadopted_pending_enrollments(_registry(NEW), {}, pending, [CHILD]) == []


def test_unmonitored_pending_consumer_is_not_fetched_or_reported(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("unmonitored repository fetched")
    monkeypatch.setattr(sync, "_load_recorded_child_lock", fail)
    pending = sync.pending_enrollments(_registry(NEW), _registry())
    assert sync._unadopted_pending_enrollments(_registry(NEW), {}, pending, []) == []


def test_present_but_changed_source_is_not_mistaken_for_adoption(monkeypatch, tmp_path):
    wrong = {**NEW, "source": "wrong.py"}
    report, _ = _run(monkeypatch, tmp_path, _registry(NEW), adopted=_registry(wrong),
                     pr_validation=True, base_registry=_registry())
    assert report["failure_count"] == 1


# ═══ · vendor snapshot cache ═════════════════════════════════════════════════════════════════════════════
# Count actual snapshot requests while retaining immutable revision boundaries.

SHA = 'a' * 40


def test_overlapping_subsets_share_blobs_but_not_across_audits(monkeypatch):
    calls = []
    def read(repo, ref, paths, *, remote=None):
        calls.append((repo, ref, tuple(paths), remote))
        return ref, {p: ('b' * 40, p.encode()) for p in paths}
    monkeypatch.setattr(sync, '_read_public_git_snapshot', read)
    @sync._parent_fetch_scope
    def audit():
        _, first = sync._public_git_snapshot('owner/repo', SHA, ['a', 'LICENSE'])
        first.clear()  # Caller changes cannot alter the cache.
        _, second = sync._public_git_snapshot('owner/repo', SHA, ['a', 'b'])
        assert second['a'][1] == b'a'
        assert sync._public_git_snapshot('owner/repo', SHA, ['LICENSE'])[1]['LICENSE'][1] == b'LICENSE'
    audit()
    audit()
    assert [c[2] for c in calls] == [('LICENSE', 'a'), ('b',), ('LICENSE', 'a'), ('b',)]
    assert sync._PARENT_FETCH_CACHE.get() is None


@pytest.mark.parametrize('failure', ['exception', 'revision', 'missing'])
def test_incomplete_snapshot_is_not_cached(monkeypatch, failure):
    calls = []
    def read(repo, ref, paths, *, remote=None):
        calls.append(1)
        if len(calls) == 1:
            if failure == 'exception':
                raise ValueError('fetch failed')
            if failure == 'revision':
                return 'c' * 40, {'a': ('b' * 40, b'wrong')}
            return ref, {}
        return ref, {'a': ('b' * 40, b'right')}
    monkeypatch.setattr(sync, '_read_public_git_snapshot', read)
    @sync._parent_fetch_scope
    def audit():
        with pytest.raises((ValueError, KeyError)):
            sync._public_git_snapshot('owner/repo', SHA, ['a'])
        assert sync._public_git_snapshot('owner/repo', SHA, ['a'])[1]['a'][1] == b'right'
    audit()
    assert len(calls) == 2


def test_cache_key_separates_repository_revision_and_remote(monkeypatch):
    calls = []
    def read(repo, ref, paths, *, remote=None):
        calls.append((repo, ref, remote))
        return ref, {'a': ('b' * 40, str(calls[-1]).encode())}
    monkeypatch.setattr(sync, '_read_public_git_snapshot', read)
    @sync._parent_fetch_scope
    def audit():
        for repo, ref, remote in [('o/a', SHA, None), ('o/b', SHA, None),
                                  ('o/a', 'c' * 40, None), ('o/a', SHA, '/local')]:
            sync._public_git_snapshot(repo, ref, ['a'], remote=remote)
    audit()
    assert len(calls) == 4


def test_moving_refs_and_unscoped_calls_are_never_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(sync, '_read_public_git_snapshot',
                        lambda *a, **kw: calls.append(a) or (SHA, {}))
    for _ in range(2):
        sync._public_git_snapshot('o/r', SHA, [])
    @sync._parent_fetch_scope
    def audit():
        for _ in range(2):
            sync._public_git_snapshot('o/r', 'main', [])
    audit()
    assert len(calls) == 4


def test_real_git_batch_tree_preserves_literal_paths_modes_sizes_and_bytes(tmp_path, monkeypatch):
    import subprocess
    repo = tmp_path / 'source'
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()
    git('init', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    paths = ['a.py', 'nested/日本語.py', 'literal[1].py', 'with space.py']
    for name in paths:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(('data: ' + name + '\n').encode())
    git('add', '.')
    git('update-index', '--chmod=+x', 'a.py')
    git('commit', '-m', 'fixture')
    commit = git('rev-parse', 'HEAD')
    calls = []
    original = subprocess.run
    def run(argv, **kwargs):
        calls.append(argv)
        return original(argv, **kwargs)
    monkeypatch.setattr(sync.subprocess, 'run', run)
    resolved, files = sync._read_public_git_snapshot('public/fixture', commit, paths, remote=repo.as_uri())
    assert resolved == commit and set(files) == set(paths)
    for name in paths:
        data = (repo / name).read_bytes()
        assert files[name] == (sync.git_blob(data), data)
    assert sum('ls-tree' in c for c in calls) == 1
    assert sum('cat-file' in c for c in calls) == len(paths)
    assert not any('cat-file' in c and '-s' in c for c in calls)
    assert next(c for c in calls if 'ls-tree' in c).count('--literal-pathspecs') == 1


@pytest.mark.parametrize('oversized', [False, True])
def test_real_promisor_snapshot_sizes_missing_blobs(tmp_path, monkeypatch, oversized):
    import subprocess
    repo = tmp_path / 'source'
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args],
                                       stderr=subprocess.DEVNULL).decode().strip()
    git('init', '-b', 'main')
    git('config', 'user.name', 'Fixture')
    git('config', 'user.email', 'fixture@example.invalid')
    git('config', 'uploadpack.allowFilter', 'true')
    (repo / 'a.py').write_bytes(b'content\n')
    (repo / 'LICENSE').write_bytes(b'license\n')
    git('add', '.')
    git('commit', '-m', 'fixture')
    commit = git('rev-parse', 'HEAD')
    missing_before, content_reads = [], []
    original = subprocess.run
    def run(argv, **kwargs):
        if 'cat-file' in argv and 'blob' in argv:
            content_reads.append(argv)
        if 'ls-tree' in argv:
            prefix = argv[:argv.index('--literal-pathspecs')]
            result = original(prefix + ['rev-list', '--objects', '--missing=print', 'FETCH_HEAD'],
                              env=kwargs['env'], capture_output=True, timeout=10)
            assert result.returncode == 0
            missing_before.extend(line for line in result.stdout.splitlines() if line.startswith(b'?'))
        return original(argv, **kwargs)
    monkeypatch.setattr(sync.subprocess, 'run', run)
    if oversized:
        monkeypatch.setattr(sync, 'MAX_BYTES', 3)
        with pytest.raises(ValueError, match='byte limit'):
            sync._read_public_git_snapshot('public/fixture', commit, ['a.py', 'LICENSE'], remote=repo.as_uri())
    else:
        resolved, files = sync._read_public_git_snapshot('public/fixture', commit,
                                                        ['a.py', 'LICENSE'], remote=repo.as_uri())
        assert resolved == commit
        assert files['a.py'] == (sync.git_blob(b'content\n'), b'content\n')
        assert files['LICENSE'] == (sync.git_blob(b'license\n'), b'license\n')
    assert len(content_reads) == (0 if oversized else 2)
    assert len(missing_before) == 2  # Proves the server actually honored blob:none.


# ═══ · vendor sync ghi wrappers ══════════════════════════════════════════════════════════════════════════
# vendor_sync identity wrappers delegate to the vendored gh_identity.

def test_vendored_gh_identity_loads_under_python_S():
    code = ("import sys; sys.path.insert(0, %r); import vendor_sync as s; g = s._gh_identity(); "
            "print(all(hasattr(g, n) for n in ('list_owner_repositories', 'commit_pulls', 'request_stub', 'operation')))"
            % str(ROOT / "tools"))
    out = run_command(Command([sys.executable, "-S", "-c", code]), cwd=ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True"


def test_wrapper_is_read_only():
    g = sync._gh_identity()
    with pytest.raises(ValueError, match="read-only"):
        sync._ghi_call(g.request, "POST", "repos/x/y", fetch=lambda url: pytest.fail("network"))


def test_lookup_child_main_pull_number_uses_commit_pulls(monkeypatch):
    seen = []
    def fake_json(url, token=None):
        seen.append(url)
        return [{"number": 12, "merged_at": "t", "base": {"ref": "main"}, "head": {"sha": "a" * 40}}]
    monkeypatch.setattr(sync, "_github_json", fake_json)
    assert sync._lookup_child_main_pull_number("owner/tool", "a" * 40, "token") == 12
    assert seen and "/repos/owner/tool/commits/" + "a" * 40 + "/pulls" in seen[0]


def test_lookup_child_main_pull_number_http_error_is_none(monkeypatch):
    def fake_json(url, token=None):
        raise HTTPError(url, 404, "nf", None, None)
    monkeypatch.setattr(sync, "_github_json", fake_json)
    assert sync._lookup_child_main_pull_number("owner/tool", "a" * 40, "token") is None


def test_list_account_repositories_keeps_forks_and_rejects_truncation(monkeypatch):
    rows = [{"full_name": "acct/fork", "visibility": "public", "private": False, "archived": False, "fork": True},
            {"full_name": "other/x", "visibility": "public", "private": False, "archived": False}]
    monkeypatch.setattr(sync, "_github_api", lambda m, url, token=None, body=None: rows)
    assert sync.list_org_repositories("acct", token="token") == ["acct/fork"]
    full = [{"full_name": "acct/r%d" % i, "visibility": "public", "private": False, "archived": False}
            for i in range(100)]
    monkeypatch.setattr(sync, "_github_api", lambda m, url, token=None, body=None: full)
    with pytest.raises(ValueError, match="truncated"):
        sync.list_org_repositories("acct", token="token")


def test_bare_fetch_first_parent_delegates_to_gh_identity(tmp_path, monkeypatch):
    up = tmp_path / "up"
    up.mkdir()
    def run(*a):
        return subprocess.run(["git", "-C", str(up), "-c", "user.email=t@e", "-c", "user.name=t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    run("init", "-q", "-b", "main"); (up / "f").write_text("1"); run("add", "f"); run("commit", "-qm", "1")
    run("switch", "-q", "-c", "pr"); (up / "g").write_text("2"); run("add", "g"); run("commit", "-qm", "2")
    inter = run("rev-parse", "HEAD")
    run("switch", "-q", "main"); run("merge", "-q", "--no-ff", "-m", "m", "pr")
    merge = run("rev-parse", "HEAD")
    g = sync._gh_identity()
    seen = []
    real = g.first_parent_check
    def spy(*a, **k):
        seen.append(k)
        return real(*a, **k)
    monkeypatch.setattr(g, "first_parent_check", spy)
    remotes = {"owner/tool": str(up)}
    assert sync._commit_merged_via_git_bare_fetch("owner/tool", merge, remotes=remotes) is True
    with pytest.raises(ValueError, match="not merged"):
        sync._commit_merged_via_git_bare_fetch("owner/tool", inter, remotes=remotes)
    with pytest.raises(ValueError) as error:
        sync._commit_merged_via_git_bare_fetch("owner/tool", "1" * 40, remotes=remotes)
    assert str(error.value) == sync.PUBLIC_GIT_FETCH_ERROR
    assert seen and all(k["git_runner"] is sync._parent_git_runner and k["exact"] for k in seen)


# ═══ · njs observation transitions ═══════════════════════════════════════════════════════════════════════
# Retired on 2026-11-14 once the merged children were re-observed: the frozen locks stay as evidence.

def load(p): return json.loads((ROOT/p).read_text())


# ═══ · pswb consumer migration ═══════════════════════════════════════════════════════════════════════════
# Canonical PSWB consumers keep old observations strict and new locks exact.


load_pswb_consumer_migration = lambda path: json.loads((ROOT / path).read_text())


# ═══ · repository rename bridge ══════════════════════════════════════════════════════════════════════════
# Retired aliases fail closed; current source provenance checks stay strict.

PAIRS = [
    ('myon-bioinformatics/web-ui', ('myon-bioinformatics/PySaiyanWeBoo', 1382466695)),
    ('myon-bioinformatics/browser-test-kit', ('myon-bioinformatics/BrowserTestKit', 1384313653)),
    ('myon-bioinformatics/search_seq_including_spaces', ('myon-bioinformatics/SciSeqInfSuites', 537015703)),
    ('myon-bioinformatics/mcp-toolcall-lab', ('myon-bioinformatics/MAKIMONO', 1374450603)),
]
DATA = b'approved source\n'


def documents(source):
    row = {'repository': source, 'source': 'tool.py', 'destination': 'vendor/tool.py'}
    registry = {'schema': consumers.SCHEMA, 'consumers': [{
        'repository': 'owner/app', 'lock': 'vendor.lock.json',
        'entries': [dict(row)],
    }]}
    lock = {'schema': sync.SCHEMA, 'files': [dict(row, ref='1'*40, commit='1'*40,
        blob_sha=sync.git_blob(DATA), sha256=hashlib.sha256(DATA).hexdigest())]}
    return registry, lock


@pytest.mark.parametrize('old,pair', PAIRS)
@pytest.mark.parametrize('registry_new,lock_new', [(False,False),(False,True),(True,False),(True,True)])
def test_names_compare_exactly_without_network(monkeypatch, old, pair, registry_new, lock_new):
    new, _ = pair
    registry, _ = documents(new if registry_new else old)
    _, lock = documents(new if lock_new else old)
    before = copy.deepcopy((registry, lock))
    def forbidden(*args, **kwargs):
        pytest.fail('comparison must not resolve repository aliases')
    monkeypatch.setattr(sync, 'fetch_repository_record', forbidden)
    assert consumers.compare(registry, lock, 'owner/app')['matches'] == (registry_new == lock_new)
    assert (registry, lock) == before


@pytest.mark.parametrize('old,pair', PAIRS)
@pytest.mark.parametrize('wrong_id', [False, True])
def test_redirect_is_rejected_even_with_expected_id(monkeypatch, old, pair, wrong_id):
    canonical, rid = pair
    html = (f'<meta name="octolytics-dimension-repository_id" content="{rid + int(wrong_id)}">'
            f'<meta name="octolytics-dimension-repository_nwo" content="{canonical}">'
            '<meta name="octolytics-dimension-repository_public" content="true">').encode()
    monkeypatch.setattr(sync, '_public_http_get', lambda url: html)
    with pytest.raises(ValueError, match='name mismatch'):
        sync.public_repository_page_record(old)
    assert sync.public_repository_page_record(canonical)['full_name'] == canonical


@pytest.mark.parametrize('old,pair', PAIRS)
@pytest.mark.parametrize('use_new', [False, True])
def test_exact_self_vendoring_remains_rejected(old, pair, use_new):
    name = pair[0] if use_new else old
    registry, lock = documents(name)
    registry['consumers'][0]['repository'] = name
    with pytest.raises(ValueError, match='own canonical artifact'):
        consumers.compare(registry, lock, name)


def test_current_registration_has_no_retired_identities():
    """A retired name never identifies anything: not a consumer, a source, a head key or a catalog tool.

    The one place it may appear is ``optional.previous_names`` of a child head, which is history
    attached to the current name (the repository_id is the identity) so ``vendor_fleet_plan.py
    query who OLD-NAME`` can answer; nothing fetches or matches by it.
    """
    root = Path(__file__).resolve().parents[1]
    old = {pair[0].casefold() for pair in PAIRS}
    registry = consumers.load_registry(root / consumers.REGISTRY_PATH)
    heads = json.loads((root / 'child-heads.json').read_text())
    catalog = vendor_catalog.load(root / 'vendor-catalog.toon')
    def check(value, history=False):
        if isinstance(value, dict):
            for k, v in value.items():
                assert k.casefold() not in old
                check(v, history=(k == 'previous_names'))
        elif isinstance(value, list):
            for v in value:
                check(v, history=history)
        elif isinstance(value, str) and not history:
            assert value.casefold() not in old
    for doc in (registry, heads, catalog):
        check(doc)
    recorded = {name.casefold() for entry in heads['heads'].values()
                for name in (entry.get('optional') or {}).get('previous_names', [])}
    assert recorded == old  # the two known renames are recorded as history, under their current names


@pytest.mark.parametrize('fault', [None,'unmerged','source_blob','source_bytes','child_bytes'])
def test_adopted_audit_retains_provenance_and_bytes(monkeypatch, fault):
    old, (new, _) = PAIRS[0]
    registry, _ = documents(new)
    _, lock = documents(new)
    monkeypatch.setattr(sync, '_load_recorded_child_lock', lambda *a, **k: copy.deepcopy(lock))
    # This fixture tests provenance/byte auditing with fake commits, not live repository metadata.
    monkeypatch.setattr(sync, '_ensure_public_source_repository', lambda *a, **k: None)
    seen = []
    def merged(repository, revision, **kwargs):
        seen.append((repository,revision))
        if fault == 'unmerged':
            raise ValueError(sync.PIN_NOT_MERGED_ERROR)
    monkeypatch.setattr(sync, 'commit_merged_into_default', merged)
    def snapshot(repository, revision, paths):
        child = repository == 'owner/app'
        data = b'tampered' if fault == ('child_bytes' if child else 'source_bytes') else DATA
        blob = '0'*40 if fault == 'source_blob' and not child else sync.git_blob(DATA)
        return revision, {path:(blob,data) for path in paths}
    monkeypatch.setattr(sync, '_public_git_snapshot', snapshot)
    report = sync.audit_adopted_child_files(registry, {'heads':{'owner/app':{'sha':'2'*40}}}, ['owner/app'])
    assert seen == [(new,'1'*40)]
    assert report['failure_count'] == (0 if fault is None else 1)
    assert lock['files'][0]['ref'] == lock['files'][0]['commit'] == '1'*40


# ═══ · recreate failure review ═══════════════════════════════════════════════════════════════════════════
# Failure-injection characterization of recreate; every filesystem is temporary.

def setup(root):
    path, value = lock(root, [entry(), entry(b'two\n', source='scripts/two.py', destination='vendor/two.py')])
    (root / 'vendor').mkdir()
    (root / 'vendor/adapter.py').write_bytes(b'old\n')
    (root / 'vendor/two.py').write_bytes(b'two\n')
    return path, value


def get(url):
    return b'two\n' if url.endswith('/two.py') else b'old\n'


def test_middle_replace_failure_is_partial_but_rerunnable(tmp_path, monkeypatch):
    path, _ = setup(tmp_path)
    first, second = tmp_path/'vendor/adapter.py', tmp_path/'vendor/two.py'
    before = first.stat().st_ino, second.stat().st_ino
    real = sync.os.replace
    def replace(src, dst):
        if Path(dst) == second:
            raise OSError('injected second replacement failure')
        return real(src, dst)
    with monkeypatch.context() as m:
        m.setattr(sync.os, 'replace', replace)
        assert sync.main(['recreate', '--root', str(tmp_path), '--manifest', path.name], get=get) == 2
    assert first.stat().st_ino != before[0] and second.stat().st_ino == before[1]
    assert first.read_bytes() == b'old\n' and second.read_bytes() == b'two\n'
    assert _staging_left(tmp_path) == []
    assert sync.recreate(path.name, tmp_path, get=get)['recreated'] == ['vendor/adapter.py', 'vendor/two.py']


def test_final_check_failure_does_not_rollback(tmp_path, monkeypatch):
    path, _ = setup(tmp_path)
    original = sync.synchronize
    root_checks = 0
    def synchronize(manifest, root, mode, **kwargs):
        nonlocal root_checks
        if Path(root) == tmp_path and mode == 'check':
            root_checks += 1
            if root_checks == 3:
                (tmp_path/'vendor/adapter.py').write_bytes(b'concurrent final edit\n')
        return original(manifest, root, mode, **kwargs)
    monkeypatch.setattr(sync, 'synchronize', synchronize)
    with pytest.raises(ValueError, match='digest mismatch'):
        sync.recreate(path.name, tmp_path, get=get)
    assert (tmp_path/'vendor/adapter.py').read_bytes() == b'concurrent final edit\n'
    assert _staging_left(tmp_path) == []


def test_edit_during_download_is_preserved(tmp_path):
    path, _ = setup(tmp_path)
    def download(url):
        (tmp_path/'vendor/adapter.py').write_bytes(b'user edit\n')
        return get(url)
    with pytest.raises(ValueError, match='digest mismatch'):
        sync.recreate(path.name, tmp_path, get=download)
    assert (tmp_path/'vendor/adapter.py').read_bytes() == b'user edit\n'


def test_manifest_edit_during_download_is_rejected(tmp_path):
    path, value = setup(tmp_path)
    def download(url):
        path.write_text(json.dumps(value, indent=2)+'\n')
        return get(url)
    with pytest.raises(ValueError, match='manifest changed'):
        sync.recreate(path.name, tmp_path, get=download)
    assert path.read_text() == json.dumps(value, indent=2)+'\n'


def test_edit_to_later_target_after_first_replace_is_preserved(tmp_path, monkeypatch):
    path, _ = setup(tmp_path)
    real = sync.os.replace
    def replace(src, dst):
        result = real(src, dst)
        if Path(dst) == tmp_path/'vendor/adapter.py':
            (tmp_path/'vendor/two.py').write_bytes(b'concurrent second edit\n')
        return result
    monkeypatch.setattr(sync.os, 'replace', replace)
    with pytest.raises(ValueError, match='digest mismatch'):
        sync.recreate(path.name, tmp_path, get=get)
    assert (tmp_path/'vendor/two.py').read_bytes() == b'concurrent second edit\n'
    assert _staging_left(tmp_path) == []


def test_write_inside_replace_window_remains_unsupported(tmp_path, monkeypatch):
    """No compare-and-swap guarantee: the last check cannot close this race."""
    path, _ = setup(tmp_path)
    real = sync.os.replace
    def replace(src, dst):
        if Path(dst) == tmp_path/'vendor/adapter.py':
            Path(dst).write_bytes(b'edit after last verification\n')
        return real(src, dst)
    monkeypatch.setattr(sync.os, 'replace', replace)
    sync.recreate(path.name, tmp_path, get=get)
    assert (tmp_path/'vendor/adapter.py').read_bytes() == b'old\n'


if __name__ == "__main__":
    unittest.main()


def test_canonical_registry_reader_preserves_raw_topology_and_rejects_duplicate_keys(tmp_path):
    source = ROOT / consumers.REGISTRY_PATH
    original = consumers.loads_jsonl(source.read_text(encoding="utf-8"))
    assert consumers.load_registry(source) == original
    assert consumers.parse_registry(source.read_bytes()) == original
    bad = tmp_path / "registry.jsonl"
    bad.write_text('{"schema":"vendor-consumers-jsonl/1","schema":"vendor-consumers-jsonl/1"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON field"):
        consumers.load_registry(bad)
    with pytest.raises(UnicodeError):
        consumers.parse_registry(b"\xff")


def test_parent_observation_uses_only_one_immutable_revision(monkeypatch, capsys):
    sha = "b" * 40
    paths = (consumers.REGISTRY_PATH, "vendor-catalog.toon", "child-heads.json")
    reads = []

    def git(argv):
        reads.append(argv)
        if "ls-tree" in argv:
            assert sha in argv
            return (consumers.REGISTRY_PATH + "\0").encode()
        revision, path = argv[-1].split(":", 1)
        assert revision == sha and path in paths
        assert argv[0] == "git" and argv[-2] == "show"
        return (ROOT / path).read_bytes()

    monkeypatch.setattr(sync, "_git_run", git)
    result = consumers.parent_observation(ROOT, sha)
    assert result["schema"] == "vendor-parent-observation/1"
    assert result["repository"] == sync.PARENT_REPOSITORY
    assert result["ref"] == result["commit"] == sha and not result["errors"]
    registry = consumers.validate(consumers.load_registry(ROOT / consumers.REGISTRY_PATH))
    expected = {(entry["repository"], entry["source"], consumers.REGISTRY_PATH)
                for row in registry["consumers"] for entry in row["entries"]}
    assert {tuple(row) for row in result["consumed"]} == expected
    assert len(result["consumed"]) == len(expected)
    assert [args[-1] for args in reads if "show" in args] == [sha + ":" + path for path in paths]
    assert len([args for args in reads if "ls-tree" in args]) == 1
    assert consumers.main(["observe", "--root", str(ROOT), "--commit", sha]) == 0
    assert json.loads(capsys.readouterr().out) == result
    before = len(reads)
    with pytest.raises(ValueError):
        consumers.parent_observation(ROOT, "main")
    assert len(reads) == before


def test_parent_observation_invalid_source_fails_without_partial_evidence(monkeypatch, capsys):
    def git(argv):
        if "ls-tree" in argv:
            return (consumers.REGISTRY_PATH + "\0").encode()
        path = argv[-1].split(":", 1)[1]
        return b"{}" if path == "vendor-catalog.toon" else (ROOT / path).read_bytes()

    monkeypatch.setattr(sync, "_git_run", git)
    assert consumers.main(["observe", "--root", str(ROOT), "--commit", "c" * 40]) == 2
    output = capsys.readouterr()
    assert not output.out and "vendor-consumers:" in output.err


def test_legacy_registry_is_only_read_at_an_immutable_revision(tmp_path, monkeypatch):
    sha = "d" * 40
    data = json.dumps(_registry()).encode("utf-8")
    calls = []

    def git(argv):
        calls.append(argv)
        if "ls-tree" in argv:
            assert sha in argv
            return (consumers.HISTORICAL_REGISTRY_PATH + "\0").encode()
        assert argv[-2:] == ["show", sha + ":" + consumers.HISTORICAL_REGISTRY_PATH]
        return data

    monkeypatch.setattr(sync, "_git_run", git)
    assert sync.parent_ci_base_registry(tmp_path, sha) == _registry()
    assert len(calls) == 2
    with pytest.raises(ValueError, match="vendor-consumers-jsonl/1"):
        consumers.parse_registry(data)
    with pytest.raises(ValueError):
        consumers.read_git_registry(tmp_path, "main")
    assert len(calls) == 2


@pytest.mark.parametrize("paths", [[], [consumers.REGISTRY_PATH, consumers.HISTORICAL_REGISTRY_PATH]])
def test_revision_registry_selection_rejects_missing_and_duplicate_authority(paths):
    with pytest.raises(ValueError, match="exactly one registry"):
        consumers.revision_registry_path(paths)

