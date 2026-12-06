"""Read-only fleet plan tests with no external GitHub or network access."""
import sys
import copy, json
from pathlib import Path

import pytest

import vendor_fleet_plan


from repo_cli import load_cli_args


run_cli = load_cli_args().run_cli


def fixtures():
    tool = {"schema": "vendor-catalog/1", "tools": [{
        "repository": "owner/tool", "source": "tool.py",
        "commit": "a" * 40, "reason": "reviewed"}]}
    registry = {"schema": "vendor-consumers/1", "consumers": [
        {"repository": "owner/app", "state": "locked", "lock": "vendor.lock.json",
         "entries": [{"repository": "owner/tool", "source": "tool.py", "destination": "vendor/tool.py"}]},
        {"repository": "owner/other", "state": "locked", "lock": "vendor.lock.json", "entries": [{"repository": "owner/other-tool", "source": "other.py", "destination": "vendor/other.py"}]},
    ]}
    return tool, registry


def test_registered_and_missing_are_distinct_and_inputs_unchanged():
    cat, reg = fixtures()
    before = copy.deepcopy((cat, reg))
    result = vendor_fleet_plan.plan(cat, reg)
    assert result["schema"] == "vendor-fleet-plan/1"
    assert result["read_only"] is True
    assert result["candidate_compatibility"] == "unverified"
    assert result["counts"]["registered"] == 1
    assert result["counts"]["needs_registration"] == 0
    assert result["counts"]["skipped"] == 1
    assert result["rows"][0]["destination"] == "vendor/tool.py"
    assert result["rows"][0]["enrollment"] == "enrolled"
    assert result["rows"][0]["reason"] == "already_locked_by_consumer"
    assert result["rows"][1]["destination"] is None
    assert result["rows"][1]["reason"] == "explicit_consumer_only"
    assert (cat, reg) == before


def test_removed_registration_is_not_proposed_again():
    cat, reg = fixtures()
    reg["consumers"][0]["entries"] = copy.deepcopy(reg["consumers"][1]["entries"])
    result = vendor_fleet_plan.plan(cat, reg, active_consumers=["owner/app"])
    assert result["rows"][0]["action"] == "skipped"
    assert result["rows"][0]["destination"] is None
    cat["tools"][0]["default_enrollment"] = {
        "enrollment": "enrolled", "reason": "reviewed_tool_default"}
    assert vendor_fleet_plan.plan(cat, reg)["counts"]["needs_registration"] == 2


def test_skip_override_and_explicit_selection():
    cat, reg = fixtures()
    cat["tools"][0]["default_enrollment"] = {
        "enrollment": "skipped", "reason": "requires_external_package"}
    result = vendor_fleet_plan.plan(cat, reg, active_consumers=["OWNER/other"])
    assert len(result["rows"]) == 1
    assert result["rows"][0]["action"] == "skipped"
    cat["tools"][0]["consumers"] = {
        "owner/other": {"enrollment": "enrolled", "reason": "verified_safe_copy"}}
    result = vendor_fleet_plan.plan(cat, reg, active_consumers=["owner/other"])
    assert result["rows"][0]["action"] == "needs_registration"


def test_legacy_is_not_silently_treated_as_enrolled():
    cat, reg = fixtures()
    reg["consumers"][1] = {
        "repository": "owner/legacy", "state": "legacy", "lock": None,
        "reason": "legacy_no_lock", "legacy_provenance": ["vendor/tool.provenance.json"],
        "entries": [{"repository": "owner/tool", "source": "tool.py",
                     "destination": "vendor/tool.py"}]}
    result = vendor_fleet_plan.plan(cat, reg)
    assert result["rows"][-1]["action"] == "legacy_consumer_review"
    assert result["rows"][-1]["destination"] == "vendor/tool.py"


def test_unknown_consumer_is_error():
    cat, reg = fixtures()
    with pytest.raises(ValueError, match="unknown consumers"):
        vendor_fleet_plan.plan(cat, reg, active_consumers=["owner/missing"])


def test_checked_in_fleet_and_cli_read_only(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cat = json.loads((root / "vendor-catalog.json").read_text(encoding="utf-8"))
    reg = json.loads((root / "vendor-consumers.json").read_text(encoding="utf-8"))
    result = vendor_fleet_plan.plan(cat, reg, active_consumers=["myon-bioinformatics/Ironmate"])
    assert result["rows"]
    assert result["candidate_compatibility"] == "unverified"
    assert all(r["consumer"] == "myon-bioinformatics/Ironmate" for r in result["rows"])
    out = run_cli(root / "vendor_fleet_plan.py", "--catalog", root / "vendor-catalog.json",
                  "--registry", root / "vendor-consumers.json", "--consumer", "myon-bioinformatics/Ironmate",
                  python_options=("-S",), cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.json()["read_only"]
    assert not list(tmp_path.iterdir())


def test_canonical_owner_is_excluded_without_self_vendor():
    cat, reg = fixtures()
    cat["tools"].append({
        "repository": "owner/app", "commit": "b" * 40,
        "source": "app.py", "reason": "owned canonical source",
    })
    result = vendor_fleet_plan.plan(cat, reg, active_consumers=["owner/app"])
    assert len(result["rows"]) == 1
    assert result["rows"][0]["tool_repository"] == "owner/tool"


def test_strict_mode_detects_missing_without_mutation(tmp_path):
    cat, reg = fixtures()
    cat["tools"][0]["consumers"] = {
        "owner/other": {"enrollment": "enrolled", "reason": "reviewed_consumer_use"}}
    catalog = tmp_path / "catalog.json"
    registry = tmp_path / "registry.json"
    catalog.write_text(json.dumps(cat), encoding="utf-8")
    registry.write_text(json.dumps(reg), encoding="utf-8")
    root = Path(__file__).resolve().parents[1]
    args = [root / "vendor_fleet_plan.py", "--catalog", catalog, "--registry", registry,
            "--consumer", "owner/other", "--fail-on-missing"]
    result = run_cli(*args, python_options=("-S",), cwd=tmp_path)
    assert result.returncode == 1
    assert result.json()["counts"]["needs_registration"] == 1
    assert run_cli(*args[:-1], python_options=("-S",), cwd=tmp_path).returncode == 0
    assert json.loads(catalog.read_text(encoding="utf-8")) == cat
    assert json.loads(registry.read_text(encoding="utf-8")) == reg


def test_fleet_workflow_main_push_tracks_imported_validators():
    """Validator-only changes on main must refresh the advisory report."""
    workflow = (Path(__file__).resolve().parents[1]
                / ".github/workflows/vendor-fleet-plan.yml").read_text(encoding="utf-8")
    pr_section = workflow.split("  pull_request:\n", 1)[1].split("  push:\n", 1)[0]
    push_section = workflow.split("  push:\n", 1)[1].split("  workflow_dispatch:", 1)[0]
    for filename in ("vendor_catalog.py", "vendor_consumers.py"):
        entry = '      - "' + filename + '"'
        assert entry in pr_section
        assert entry in push_section


def test_execute_keeps_fleet_evidence_and_selection():
    from types import SimpleNamespace

    # Deliberately shuffle the jobs; only selected dependency IDs participate.
    graph = {"child": ["hold", "error", "external"], "ok_child": ["skip", "updated"],
             "hold": [], "error": [], "skip": [], "updated": [], "independent": ["external"],
             "grandchild": ["child"], "failure": [], "failure_child": ["failure"]}
    jobs = {key: {"id": key, "kind": "test", "repository": "Z" if key == "skip" else "a",
                  "deps": deps, "argv_display": ["{python}", "fixture.py"], "revision": "a" * 40}
            for key, deps in graph.items()}
    fleet = SimpleNamespace(display=lambda value: value)
    called = []
    def run(job):
        key = job["id"]
        called.append(key)
        if key == "error":
            raise OSError("broken runner")
        status = {"hold": "skipped", "skip": "skipped", "updated": "updated",
                  "failure": "failure"}.get(key, "success")
        return vendor_fleet_plan._row(fleet, job, status, "observed", hold=key == "hold")
    rows = vendor_fleet_plan.execute(fleet, jobs, workers=2, run_job=run)
    by_id = {row["id"]: row for row in rows}
    assert sorted(called) == ["error", "failure", "hold", "independent", "ok_child", "skip", "updated"]
    assert list(by_id) == sorted(jobs, key=lambda k: (jobs[k]["repository"].casefold(), k))
    assert by_id["child"]["reason"] == "waits for hold (skipped), error (unavailable)"
    assert by_id["child"]["deps"] == ["hold", "error", "external"]
    assert by_id["grandchild"]["reason"] == "waits for child (blocked)"
    assert by_id["failure_child"]["reason"] == "waits for failure (failure)"
    assert by_id["error"]["status"] == "unavailable"
    assert by_id["error"]["reason"] == "OSError: broken runner"
    assert by_id["error"]["argv"] == ["python", "fixture.py"]
    assert by_id["error"]["revision"] == "a" * 40
    assert by_id["ok_child"]["status"] == by_id["independent"]["status"] == "success"


def test_plan_waves_preserve_sorted_order():
    graph = {"finish": ["left", "right"], "right": ["start"], "start": [],
             "left": ["start"], "independent": []}
    assert vendor_fleet_plan._parallel().dependency_batches(dict(sorted(graph.items()))) == [
        ["independent", "start"], ["left", "right"], ["finish"]]
