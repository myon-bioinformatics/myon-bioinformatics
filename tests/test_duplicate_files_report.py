"""Offline end-to-end regressions for the scheduled duplicate-files adapter."""

import importlib.util
import sys
import json, os
from pathlib import Path

import pytest
import yaml


def load_vendored(name, relpath):
    """Load a vendored file by path under a repo-unique name (cli_args README: Loading a vendored copy)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / relpath)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


run_cli = load_vendored("myon_bioinformatics_cli_args", "vendor/cli_args.py").run_cli

SCRIPT = Path(__file__).resolve().parents[1] / "duplicate_files_report.py"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/vendor-lock-reconciliation.yml"

# Fake pinned collector runs as a real child process; its renderer is imported
# separately by the adapter after the CLI's stdout has been written to disk.
FAKE_IDENTITY = '''import os, sys, time

def render_duplicates_markdown(report, top=30):
    if os.getenv("FAKE_RENDER_FAIL") == "1":
        raise RuntimeError("renderer failed")
    return "### Duplicate files (fake)\\n"

if __name__ == "__main__":
    sys.stdout.write(os.getenv("FAKE_JSON", ""))
    sys.stdout.flush()
    sys.stderr.write("collector diagnostic\\n")
    sys.stderr.flush()
    if os.getenv("FAKE_HANG") == "1":
        time.sleep(60)
    sys.exit(int(os.getenv("FAKE_EXIT", "0")))
'''


@pytest.fixture
def execute(tmp_path):
    identity = tmp_path / ".gh-identity" / "gh_identity.py"
    identity.parent.mkdir()
    identity.write_text(FAKE_IDENTITY, encoding="utf-8")
    output = tmp_path / "reports" / "duplicate-files.json"
    summary = tmp_path / "step-summary.md"

    def invoke(payload, collector_exit=0, render_fail=False, hang=False, timeout=900):
        env = os.environ.copy()
        env.update(FAKE_JSON=payload, FAKE_EXIT=str(collector_exit),
                   FAKE_RENDER_FAIL="1" if render_fail else "0",
                   FAKE_HANG="1" if hang else "0")
        result = run_cli(SCRIPT, "--identity", identity, "--output", output, "--summary", summary,
                         "--owner", "fake", "--timeout", str(timeout), python_options=("-S",), env=env)
        return result, output, output.with_suffix(".md"), summary
    return invoke


def payload(complete, errors=None):
    return json.dumps({"schema": "gh-identity-duplicate-files/1", "complete": complete,
                       "errors": [] if errors is None else errors, "groups": [], "counts": {}})


def test_complete_success(execute):
    result, raw, markdown, summary = execute(payload(True))
    assert result.returncode == 0
    assert json.loads(raw.read_text())["complete"] is True
    assert markdown.read_text() == summary.read_text().strip() + "\n"
    assert "### Duplicate files" in summary.read_text()
    assert "INCOMPLETE" not in summary.read_text()


def test_incomplete_preserves_json_and_collector_status(execute):
    errors = [{"repository": "myon-bioinformatics/a", "detail": "truncated_tree"},
              {"repository": "myon-bioinformatics/b", "detail": "http_403"}]
    result, raw, markdown, summary = execute(payload(False, errors), collector_exit=1)
    assert result.returncode == 1
    assert json.loads(raw.read_text())["errors"] == errors
    assert "INCOMPLETE" in summary.read_text()
    assert "myon-bioinformatics/a" in summary.read_text()
    assert "truncated_tree" in markdown.read_text()
    assert "http_403" in summary.read_text()
    assert "Collector exit status: `1`" in markdown.read_text()
    assert raw.with_suffix(".stderr.log").read_text() == "collector diagnostic\n"


def test_wall_clock_timeout_keeps_partial_output_and_diagnostics(execute):
    partial = '{"schema": "gh-identity-duplicate-files/1",'
    result, raw, markdown, summary = execute(partial, hang=True, timeout=1)
    assert result.returncode == 124
    assert raw.read_text() == partial
    assert raw.with_suffix(".stderr.log").read_text() == "collector diagnostic\n"
    assert "INCOMPLETE" in summary.read_text()
    assert "wall-clock timeout" in markdown.read_text()
    assert "Collector exit status: `124`" in markdown.read_text()


@pytest.mark.parametrize("timeout", [0, -1])
def test_nonpositive_timeout_is_rejected_before_collection(execute, timeout):
    result, raw, _, _ = execute(payload(True), timeout=timeout)
    assert result.returncode == 2
    assert "--timeout must be greater than zero" in result.stderr
    assert not raw.exists()


@pytest.mark.parametrize("invalid", ["", "{bad json", "[]"])
def test_malformed_json_fails_and_keeps_raw_evidence(execute, invalid):
    result, raw, markdown, summary = execute(invalid)
    assert result.returncode != 0
    assert raw.read_text() == invalid
    assert "INCOMPLETE" in summary.read_text()
    assert "Report JSON" in markdown.read_text()


def test_markdown_render_failure_keeps_json_and_reports_error(execute):
    valid = payload(True)
    result, raw, markdown, summary = execute(valid, render_fail=True)
    assert result.returncode == 1
    assert raw.read_text() == valid
    assert "Markdown report generation failed" in summary.read_text()
    assert "renderer failed" in markdown.read_text()


def test_legacy_pin_missing_complete_rejected(execute):
    legacy = json.dumps({"errors": [], "groups": [], "counts": {}})
    result, raw, markdown, summary = execute(legacy)
    assert result.returncode == 1
    assert raw.read_text() == legacy
    assert "lacks the #60 completeness contract" in summary.read_text()
    assert "INCOMPLETE" in markdown.read_text()
    assert "### Duplicate files" not in summary.read_text()


def test_status_inconsistency_is_error(execute):
    assert execute(payload(False, [{"repository": "fake/a", "detail": "truncated_tree"}]))[0].returncode == 1
    assert execute(payload(True), collector_exit=3)[0].returncode == 3


def test_workflow_runs_offline_regressions_and_uploads_even_on_failure():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "tests/test_duplicate_files_report.py" in workflow
    job = workflow.split("\n  duplicate-files:\n", 1)[1]
    assert "duplicate_files_report.py" in job
    assert "--identity vendor/gh_identity.py" in job
    assert "vendor_sync.py check --manifest vendor.lock.json" in job
    assert "GH_IDENTITY_SHA" not in job
    assert "repository: myon-bioinformatics/gh_identity" not in job
    assert "if: always()" in job.split("- name: Upload duplicate-files report", 1)[1]
    assert "reports/duplicate-files.json" in job
    assert "reports/duplicate-files.md" in job
    assert "reports/duplicate-files.stderr.log" in job
    assert "--timeout 900" in job
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1" in job


def test_weekly_scan_event_and_permission_boundaries():
    workflow = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["on"]["schedule"] == [{"cron": "30 0 * * 1"}]
    assert "workflow_dispatch" not in workflow["on"]  # Scheduled only: no manual runs.
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["duplicate-files"]
    assert job["if"] == "github.event_name == 'schedule'"
    assert "needs" not in job  # A separate reconciliation failure cannot suppress the scan.
    assert "permissions" not in job  # Inherit the read-only boundary.
    assert int(job["timeout-minutes"]) * 60 > 900  # Leave time to render and upload evidence.
    for step in job["steps"]:
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] == "false"
    upload = job["steps"][-1]
    assert upload["if"] == "always()"
    assert upload["with"]["retention-days"] == "14"


@pytest.mark.parametrize("truncated", [False, True])
def test_locked_collector_preserves_nested_provenance_and_completeness(monkeypatch, truncated):
    """Exercise the actual dependency selected for the scheduled parent adapter."""
    import base64
    import hashlib
    import importlib.util

    root = SCRIPT.parent
    spec = importlib.util.spec_from_file_location("locked_collector", root / "vendor/gh_identity.py")
    ghi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ghi)
    upstream, consumer, old = "a" * 40, "b" * 40, "c" * 40
    upstream_tree, consumer_tree = "d" * 40, "e" * 40
    old_bytes, new_bytes = b"old\n", b"new\n"
    row = {
        "repository": "sample/upstream", "ref": old, "commit": old,
        "source": "tool.py", "destination": "python/vendor/tool.py",
        "blob_sha": ghi.git_blob_sha(old_bytes),
        "sha256": hashlib.sha256(old_bytes).hexdigest(),
    }
    def blob(path, data):
        return {"path": path, "type": "blob", "mode": "100644", "sha": ghi.git_blob_sha(data)}

    def directory(path, sha):
        return {"path": path, "type": "tree", "mode": "040000", "sha": sha}

    routes = {
        "repos/sample/upstream": {"default_branch": "main", "visibility": "public"},
        "repos/sample/consumer": {"default_branch": "main", "visibility": "public"},
    }
    for name, commit, tree_sha, entries, incomplete in (
        ("upstream", upstream, upstream_tree, [blob("tool.py", new_bytes)], False),
        ("consumer", consumer, consumer_tree, [
            blob("vendor.lock.json", b"root"),
            directory("python", "f" * 40),
            blob("python/vendor.lock.json", b"nested"),
            directory("python/vendor", "1" * 40),
            blob("python/vendor/tool.py", old_bytes),
        ], truncated),
    ):
        routes[f"repos/sample/{name}/commits/main"] = {
            "sha": commit, "commit": {"tree": {"sha": tree_sha}}}
        response = {"sha": tree_sha, "tree": entries, "truncated": incomplete}
        # GitHub's tree endpoint accepts either a commit or a tree SHA. Model
        # both addresses of the same tree, with distinct commit/tree identities.
        for ref in (commit, tree_sha):
            routes[f"repos/sample/{name}/git/trees/{ref}?recursive=1"] = response
    for placement, entries in (("vendor.lock.json", [row]), ("python/vendor.lock.json", [row])):
        routes[f"repos/sample/consumer/contents/{placement}?ref={consumer}"] = {
            "encoding": "base64", "content": base64.b64encode(
                json.dumps({"schema": "vendor-lock/1", "files": entries}).encode()).decode()}

    def request(method, path, **kwargs):
        assert method == "GET"
        return routes[path]

    monkeypatch.setattr(ghi, "request", request)
    report = ghi.duplicate_files("sample", repos=["upstream", "consumer"])
    assert report["complete"] is (not truncated)
    if truncated:
        assert report["errors"] == [{"repository": "sample/consumer", "detail": "truncated_tree"}]
        assert "sample/consumer" not in report["scanned"]
    else:
        assert report["errors"] == []
        assert report["scanned"]["sample/consumer"]["lock_paths"] == [
            "vendor.lock.json", "python/vendor.lock.json"]
        found = next(f for f in report["groups"][0]["files"] if f["repository"] == "sample/consumer")
        assert found["provenance"]["commit"] == old
        assert found["matches_lock"] is True
        assert found["stale"] is True
