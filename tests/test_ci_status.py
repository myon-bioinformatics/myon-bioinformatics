import hashlib, io, json, unittest
from contextlib import redirect_stderr, redirect_stdout; from datetime import datetime, timezone; from pathlib import Path; from unittest.mock import patch
import ci_status as ci
import vendor_consumers


class IntegrationPerformanceTests(unittest.TestCase):
    def test_six_conditions_preserve_types_null_zero_and_evidence(self):
        from scripts.unified_operations import audit_markdown

        lanes = [dict(executor=executor, skip=skip, workers=1 if executor == "serial" else 2,
                      wall_seconds=0.5, peak_tree_rss_bytes=0, estimated_energy_j=None,
                      result_match="unknown", detail="fixture only <tag>")
                 for executor in ("serial", "xdist", "nagoyaction") for skip in (False, True)]
        comparison = dict(workload="fixed input", environment="fixture", skip_condition="verified cache only",
                          rss_method="simultaneous tree RSS", energy_method=None, lanes=lanes)
        receipt = ci.integration_receipt({"performance": comparison})
        self.assertEqual(receipt["performance"], comparison)
        report = {"sha": "a" * 40, "current": False, "receipt": receipt}
        rows = [{"repository": "Aoi", "head_sha": "b" * 40, "evidence": [report]}]
        data = {"schema": "integrated-operations/1", "integrations": rows}
        md = ci.load_vendor_module("markdown")
        doc = audit_markdown(data, md.table)
        self.assertIn("性能比較（提供元報告）", doc)
        self.assertIn("未測定", doc)
        self.assertIn("&lt;tag&gt;", doc)
        self.assertIn("nagoyaction", doc)
        blocks = [b["code"] for b in md.extract_code_blocks(doc) if b["language"] == "toon"]
        self.assertEqual(len(blocks), 1)
        parsed = ci.load_vendor_module("json_structure").parse_toon(blocks[0])
        self.assertEqual(parsed["integrations"], rows)
        self.assertIsNone(parsed["integrations"][0]["evidence"][0]["receipt"]["performance"]["lanes"][0]["estimated_energy_j"])

    def test_invalid_lanes_and_missing_evidence_rejected(self):
        lane = dict(executor="serial", skip=False, workers=1, wall_seconds=None,
                    peak_tree_rss_bytes=None, estimated_energy_j=None, result_match="unknown", detail="not measured")
        comparison = dict(workload="fixture", environment="fixture", skip_condition="none",
                          rss_method="not measured", energy_method=None, lanes=[lane])
        for key, value in (("executor", "other"), ("skip", 1), ("workers", 2),
                           ("wall_seconds", float("nan")), ("wall_seconds", True),
                           ("peak_tree_rss_bytes", -1), ("peak_tree_rss_bytes", 1.2),
                           ("estimated_energy_j", 1), ("result_match", "success"), ("detail", "")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                ci.integration_receipt({"performance": dict(comparison, lanes=[dict(lane, **{key: value})])})
        with self.assertRaises(ValueError):
            ci.integration_receipt({"performance": dict(comparison, lanes=[lane, lane])})
        self.assertNotIn("performance", ci.integration_receipt({}))


class StatusTests(unittest.TestCase):
    def test_vendor_lock_provenance(self):
        root = Path(ci.__file__).resolve().parents[1]
        lock = json.loads((root / "vendor.lock.json").read_text(encoding="utf-8"))
        for item in lock["files"]:
            actual = (root / item["destination"]).read_bytes()
            self.assertEqual(hashlib.sha256(actual).hexdigest(), item["sha256"])
        self.assertIsNotNone(ci.ghi)

    def test_parallel_review_cli_uses_local_report_only(self):
        import tempfile
        report = {"schema": "fleet-ci-timing/1", "repository": "myon-bioinformatics/Aoi",
                  "head_sha": "a" * 40, "event": "push", "run_id": 7, "attempt": 1,
                  "state": "observed", "complete_job_timing": True,
                  "complete_step_timing": True, "complete_created_to_start_timing": True, "jobs": [
                      {"job_id": 8, "name": "test", "status": "completed",
                       "conclusion": "success", "execution_seconds": 100,
                       "steps": [{"number": 1, "name": "test step", "status": "completed",
                                  "conclusion": "success", "execution_seconds": 80}]}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "timing.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            output = io.StringIO()
            with patch.object(ci.ghi, "request", side_effect=AssertionError("network forbidden")), redirect_stdout(output):
                self.assertEqual(ci.main(["--parallel-review", str(path), "--min-seconds", "90"]), 0)
            data = json.loads(output.getvalue())
            self.assertEqual(data["job_candidates"][0]["job_id"], 8)
            self.assertEqual(data["step_candidates"], [])
            self.assertTrue(data["complete_supplied_reports"])

    def test_repository_normalization(self):
        self.assertEqual(ci.repository("Ironmate"), "myon-bioinformatics/Ironmate")
        for name in ("../../x", "..", "a/..", "./x", "a/."):
            with self.assertRaises(ValueError):
                ci.repository(name)

    def test_pr_progress(self):
        def fake(method, path):
            self.assertEqual(method, "GET")
            if "/pulls/7" in path:
                return {"head": {"sha": "a" * 40}}
            return {"total_count": 2, "check_runs": [
                {"id": 1, "name": "pytest", "status": "completed", "conclusion": "success"},
                {"id": 2, "name": "windows", "status": "in_progress", "conclusion": None}]}
        checks = [{"id": 1, "name": "pytest", "status": "completed", "conclusion": "success", "url": None},
                  {"id": 2, "name": "windows", "status": "in_progress", "conclusion": None, "url": None}]
        with patch.object(ci.ghi, "request", side_effect=fake), patch.object(ci.ghi, "checks_for_sha", return_value={"complete": True, "checks": checks}):
            item = ci.observe("Ironmate", 7)
        self.assertEqual((item["state"], item["completed"], item["total"]), ("RUNNING", 1, 2))

    def test_failed_check(self):
        def fake(method, path):
            self.assertEqual(method, "GET")
            if path.endswith("/repos/myon-bioinformatics/Ironmate"):
                return {"default_branch": "main"}
            if "/git/ref/heads/main" in path:
                return {"object": {"sha": "b" * 40}}
            return {"total_count": 1, "check_runs": [
                {"id": 3, "name": "test", "status": "completed", "conclusion": "failure"}]}
        checks = [{"id": 3, "name": "test", "status": "completed", "conclusion": "failure", "url": None}]
        with patch.object(ci.ghi, "request", side_effect=fake), patch.object(ci.ghi, "checks_for_sha", return_value={"complete": True, "checks": checks}):
            self.assertEqual(ci.observe("Ironmate")["state"], "FAILED")

    def test_non_green_conclusions(self):
        for conclusion in ("cancelled", "stale", "skipped", "neutral", None):
            def fake(method, path):
                self.assertEqual(method, "GET")
                if "/pulls/7" in path:
                    return {"head": {"sha": "a" * 40}}
                return {"total_count": 1, "check_runs": [
                    {"id": 1, "name": "test", "status": "completed", "conclusion": conclusion}]}
            checks = [{"id": 1, "name": "test", "status": "completed", "conclusion": conclusion, "url": None}]
            with patch.object(ci.ghi, "request", side_effect=fake), patch.object(ci.ghi, "checks_for_sha", return_value={"complete": True, "checks": checks}):
                self.assertEqual(ci.observe("Ironmate", 7)["state"], "INCOMPLETE")

    def test_default_branch_is_encoded_as_one_url_component(self):
        for branch, encoded in (("開発", "%E9%96%8B%E7%99%BA"),
                                ("release/#next", "release%2F%23next")):
            with self.subTest(branch=branch):
                base = "/repos/myon-bioinformatics/Ironmate"
                expected = base + "/git/ref/heads/" + encoded
                def fake(method, path):
                    self.assertEqual(method, "GET")
                    if path == base:
                        return {"default_branch": branch}
                    self.assertEqual(path, expected)
                    return {"object": {"sha": "b" * 40}}
                with patch.object(ci.ghi, "request", side_effect=fake) as get, patch.object(
                    ci.ghi, "checks_for_sha", return_value={"complete": True, "checks": []}
                ) as checks:
                    item = ci.observe("Ironmate")
                self.assertEqual(get.call_count, 2)
                checks.assert_called_once_with("myon-bioinformatics/Ironmate", "b" * 40)
                self.assertEqual(item["target"], branch)

    def test_a_finished_pull_request_is_marked_in_its_target(self):
        # Its checks stay green after the merge, so the target has to say that nobody is waiting on it.
        for pull, target in (({"state": "open", "merged_at": None}, "PR #7"),
                             ({"state": "closed", "merged_at": "2026-11-23T13:38:28Z"}, "PR #7 🟣merged"),
                             ({"state": "closed", "merged_at": None}, "PR #7 ⚫closed")):
            with self.subTest(target=target):
                with patch.object(ci.ghi, "request", return_value={**pull, "head": {"sha": "c" * 40}}), patch.object(
                        ci.ghi, "checks_for_sha", return_value={"complete": True, "checks": []}):
                    self.assertEqual(ci.observe("Ironmate", 7)["target"], target)

    def test_json_cli(self):
        with patch.object(ci, "observe", return_value={"repository": "o/r", "checks": []}):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(ci.main(["Ironmate", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["schema"], "ci-observation/1")

    def test_cli_observation_timestamp_is_shared_by_text_and_json(self):
        observed = datetime(2026, 10, 20, 23, 0, 1, 123456, tzinfo=timezone.utc)
        one = {"repository": "o/one", "target": "main", "head_sha": "a" * 40,
               "state": "COMPLETE", "completed": 0, "total": 0, "checks": []}
        two = dict(one, repository="o/two", state="RUNNING")
        error = RuntimeError("not included in output")
        for observations, names in [([one], "one"), ([one, two], "one,two"),
                                    ([error], "one"), ([one, error], "one,two"), ([], "")]:
            for json_mode in (False, True):
                for check_mode in (False, True):
                    with self.subTest(names=names, json=json_mode, check=check_mode):
                        rows = [row for row in observations if isinstance(row, dict)]
                        errors = [{"repository": name, "error": "RuntimeError"}
                                  for name, row in zip(names.split(","), observations)
                                  if isinstance(row, RuntimeError)]
                        argv = ["--repos", names]
                        if json_mode:
                            argv.append("--json")
                        if check_mode:
                            argv.append("--ci-check")
                        out = io.StringIO()
                        with patch.object(ci, "observe", side_effect=observations), patch.object(
                            ci.datetime, "datetime"
                        ) as clock, redirect_stdout(out):
                            clock.now.return_value = observed
                            code = ci.main(argv)
                        clock.now.assert_called_once_with(timezone.utc)
                        self.assertEqual(code, 2 if errors else 1 if check_mode and two in rows else 0)
                        if json_mode:
                            self.assertEqual(json.loads(out.getvalue()), {
                                "schema": "ci-observation/1", "observed_at": observed.isoformat(),
                                "repositories": rows, "errors": errors,
                            })
                        else:
                            lines = out.getvalue().splitlines()
                            self.assertEqual(lines[0], "Observed at: " + observed.isoformat())
                            self.assertEqual(out.getvalue().count("Observed at:"), 1)
                            self.assertEqual(len(lines), 1 + len(rows) + len(errors))
                            for row in rows:
                                self.assertIn(row["repository"] + "  main  " + row["state"]
                                              + "  0/0  aaaaaaaa", lines)
                            for failure in errors:
                                self.assertIn(failure["repository"] + "  UNKNOWN (RuntimeError)", lines)

    def test_ci_check_cli_flag(self):
        for state, expected_code in [
            ("COMPLETE", 0),
            ("NO CHECKS", 0),
            ("FAILED", 1),
            ("RUNNING", 1),
            ("INCOMPLETE", 1),
        ]:
            with self.subTest(state=state):
                mock_obs = {
                    "repository": "o/r",
                    "target": "main",
                    "head_sha": "0" * 40,
                    "state": state,
                    "completed": 0,
                    "total": 0,
                    "checks": [],
                }
                with patch.object(ci, "observe", return_value=mock_obs):
                    out = io.StringIO()
                    with redirect_stdout(out):
                        code = ci.main(["Ironmate", "--ci-check"])
                    self.assertEqual(code, expected_code)

    def test_check_contract_across_repositories_and_output_modes(self):
        def observation(name, state):
            return {"repository": name, "target": "main", "head_sha": "0" * 40,
                    "state": state, "completed": 0, "total": 0, "checks": []}

        for json_mode in (False, True):
            for check_mode in (False, True):
                for states, expected in [
                    (("COMPLETE", "NO CHECKS"), 0),
                    (("COMPLETE", "FAILED"), 1 if check_mode else 0),
                    (("FAILED", "ERROR"), 2),
                    (("ERROR", "COMPLETE"), 2),
                ]:
                    with self.subTest(json=json_mode, check=check_mode, states=states):
                        def observe(name, pr, *, ref=None):
                            state = dict(zip(("one", "two"), states))[name]
                            if state == "ERROR":
                                raise RuntimeError("API unavailable")
                            return observation(name, state)

                        argv = ["--repos", "one,two"]
                        if json_mode:
                            argv.append("--json")
                        if check_mode:
                            argv.append("--ci-check")
                        out = io.StringIO()
                        with patch.object(ci, "observe", side_effect=observe), redirect_stdout(out):
                            self.assertEqual(ci.main(argv), expected)
                        if json_mode:
                            payload = json.loads(out.getvalue())
                            self.assertEqual(payload["schema"], "ci-observation/1")
                            self.assertEqual(len(payload["errors"]), states.count("ERROR"))

    def test_brief_is_one_line_per_target_with_failed_checks_by_name(self):
        def check(name, status, conclusion):
            return {"id": 1, "name": name, "status": status, "conclusion": conclusion, "url": None}

        item = {"repository": ci.OWNER + "/Aoi", "target": "PR #251", "head_sha": "0" * 40, "state": "FAILED",
                "completed": 5, "total": 6,
                "checks": [check("lint", "completed", "success"), check("build", "in_progress", None),
                           check("pytest (Python 3.12)", "completed", "failure"), check("deploy", "completed", "skipped"),
                           check("pytest (Python 3.12)", "completed", "timed_out"), check("old", "completed", "cancelled")]}
        self.assertEqual(ci.brief(item), "Aoi PR #251 FAILED | ⏳×1 ✅×1 ⏭️×1 🚫×1 ❌pytest (Python 3.12)×2")
        self.assertEqual(ci.brief({**item, "state": "NO CHECKS", "checks": []}), "Aoi PR #251 NO CHECKS | —")

        seen = []

        def observe(name, pr, *, ref=None):
            seen.append((name, pr))
            if name == "broken":
                raise RuntimeError("API unavailable")
            return {**item, "repository": name, "target": f"PR #{pr}" if pr else "main", "state": "COMPLETE", "checks": item["checks"][:1]}

        out = io.StringIO()
        with patch.object(ci, "observe", side_effect=observe), redirect_stdout(out):
            self.assertEqual(ci.main(["--repos", "one#7,two,broken#3", "--format", "brief"]), 2)
        self.assertEqual(seen, [("one", 7), ("two", None), ("broken", 3)])  # REPO#PR picks the pull request per entry.
        self.assertEqual(out.getvalue().splitlines(),
                         ["one PR #7 COMPLETE | ✅×1", "two main COMPLETE | ✅×1", "broken UNKNOWN | ❓RuntimeError"])

    def test_retired_refresh_option_is_rejected_without_observation(self):
        err = io.StringIO()
        with patch.object(ci, "observe") as observe, redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            ci.main(["Ironmate", "--refresh"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("unrecognized arguments: --refresh", err.getvalue())
        observe.assert_not_called()

    def test_plain_check_is_not_an_alias(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            ci.main(["Ironmate", "--check"])
        self.assertEqual(raised.exception.code, 2)

if __name__ == "__main__":
    unittest.main()


PULLS = {"pull_requests": [
    {"number": 5, "title": "stack top", "state": "open", "draft": False, "head_sha": "a" * 40, "head_ref": "feat/top",
     "base_sha": "b" * 40, "base_ref": "feat/base", "updated_at": "2026-11-08T00:00:00Z", "url": "https://github.com/myon-bioinformatics/Demo/pull/5"},
    {"number": 4, "title": "base <b>", "state": "open", "draft": True, "head_sha": "c" * 40, "head_ref": "feat/base",
     "base_sha": "d" * 40, "base_ref": "main", "updated_at": "2026-11-08T00:00:00Z", "url": "https://github.com/myon-bioinformatics/Demo/pull/4"}],
    "truncated": False}
ISSUES = {"issues": [{"number": 9, "title": "an issue", "url": "https://github.com/myon-bioinformatics/Demo/issues/9",
                      "labels": ["bug"], "updated_at": "2026-11-07T00:00:00Z"}]}
CHECKS = {"complete": True, "checks": [{"id": 1, "name": "CI", "status": "completed", "conclusion": "success", "url": None},
                                       {"id": 2, "name": "copilot-pull-request-reviewer", "status": "completed", "conclusion": "failure", "url": None}]}


class AuditTests(unittest.TestCase):
    def snapshot(self, **kwargs):
        def fake_get(method, path):
            self.assertEqual(method, "GET")
            return {"mergeable": "/pulls/5" not in path, "mergeable_state": "clean"}
        with patch.object(ci.ghi, "pull_requests", return_value=PULLS), patch.object(ci.ghi, "issues", return_value=ISSUES), \
                patch.object(ci.ghi, "request", side_effect=fake_get), patch.object(ci.ghi, "checks_for_sha", return_value=CHECKS), \
                patch.object(ci, "conventions_repository", return_value=([], False)):
            return ci.audit(["Demo"], **kwargs)

    def test_audit_links_stacked_prs_conflicts_and_ignores_reviewer_checks(self):
        snap = self.snapshot()
        by_id = {r["id"]: r for r in snap["records"]}
        self.assertEqual(sorted(by_id), ["Demo#4", "Demo#5", "Demo#i9"])
        self.assertEqual(by_id["Demo#5"]["depends_on"], ["Demo#4"])
        self.assertTrue(by_id["Demo#5"]["conflict"])
        self.assertEqual(by_id["Demo#4"]["depends_on"], [])
        self.assertEqual(by_id["Demo#5"]["ci"], "COMPLETE", "the reviewer check run does not count as CI")
        self.assertEqual(by_id["Demo#i9"]["ci"], "-")
        self.assertEqual(snap["summary"], {"repositories": 1, "pull_requests": 2, "issues": 1, "ci_failed": 0,
                                           "conflicts": 1, "stacked": 1, "done": 0, "conventions": 0})
        self.assertEqual(snap["ignored_checks"], ["copilot-pull-request-reviewer"])

    def test_missing_optional_dashboard_provider_reports_pages_group(self):
        import sys

        for module in ("pswlib.page", "pswlib.views"):
            with self.subTest(module=module), patch.dict(sys.modules, {module: None}):
                with self.assertRaisesRegex(RuntimeError, "uv run --locked --group pages"):
                    ci.render_audit_html({})

    def test_audit_tabs_use_current_pswb_view_contract(self):
        from html.parser import HTMLParser

        class Views(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tabs, self.panels = [], []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if "data-ui-nav" in attrs:
                    self.tabs.append((attrs["data-ui-nav"], attrs.get("href")))
                if tag == "section" and "data-ui-view" in attrs:
                    self.panels.append((attrs["id"], "hidden" in attrs))

        snap = self.snapshot()
        html = ci.render_audit_html(snap)
        parser = Views()
        parser.feed(html)
        names = ["queue", "compare", "weekly", "rules", "done"]
        self.assertEqual(parser.tabs, [(name, "#" + name) for name in names])
        self.assertEqual(parser.panels, [(name, name != "queue") for name in names])
        self.assertIn('src="./js/views.js"', html)
        self.assertNotIn('src="./js/navigation.js"', html)

    def test_fleet_report_is_one_more_view_of_the_same_rows(self):
        fleet = {"schema": "vendor-fleet-report/1", "generated_at": "2026-11-09T00:00:00+00:00", "parent_revision": "a" * 40,
                 "counts": {"success": 0, "failure": 1, "updated": 1, "skipped": 1, "blocked": 0, "unavailable": 0},
                 "targets": {"counts": {"target": 2, "excluded": 1, "insufficient": 0}, "repositories": []},
                 "graph": {"kinds": {"vendor": 2}, "mutual": [{"repositories": ["a", "b"], "kind": "code"}], "cycles": []},
                 "plan": {"steps": [{"id": "vendor:app:vendor.lock.json:tool", "wave": 1, "auto": True, "reasons": ["vendor/tool.py: blob 1→2"],
                                     "argv": ["python", "-S", "<tools>/tools/vendor_sync.py", "update", "--only", "vendor/tool.py"]}], "waves": [["x"]]},
                 "rows": [{"id": "vendor:app:vendor/tool.py<-tool:tool.py", "kind": "vendor", "status": "updated", "reason": "blob 1→2 <b>",
                           "revision": "b" * 40, "checked_at": "2026-11-09T00:00:00+00:00"},
                          {"id": "same", "kind": "vendor", "status": "skipped", "reason": "same content", "revision": None}],
                 "stale": [{"id": "test:app:tests", "status": "success", "revision": "c" * 40, "current_revision": "d" * 40,
                            "checked_at": "2026-11-08T00:00:00+00:00"}],
                 "remaining": [{"severity": "failure", "what": "test:hub:tests", "detail": "1 failures"}],
                 "diff": {"previous_at": "2026-11-08T00:00:00+00:00", "changed": [], "new": ["x"], "gone": []}}
        snap = self.snapshot()
        snap["fleet"] = fleet
        html = ci.render_audit_html(snap)
        self.assertIn('data-ui-view="fleet"', html)
        self.assertIn("🔗 依存・更新", html)
        self.assertIn("vendor:app:vendor.lock.json:tool", html)
        self.assertIn("&lt;b&gt;", html)
        self.assertIn("古い結果", html)
        self.assertNotIn(">same<", html)  # same-content plan rows are counted, not listed
        snap["fleet"] = {"schema": "vendor-fleet-report/1", "status": "unavailable", "error": "OSError"}
        html = ci.render_audit_html(snap)
        self.assertIn("取得できませんでした", html)
        self.assertNotIn("table-fleet-rows", html)
        self.assertNotIn('data-ui-view="fleet"', ci.render_audit_html(self.snapshot()))

    def test_records_file_and_previous_snapshot(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            records = Path(directory) / "records.jsonl"
            records.write_text(json.dumps({"id": "Demo#4", "state": "done", "notes": "merged first"}) + "\n", encoding="utf-8")
            previous = {"records": [{"id": "Demo#4", "head_sha": "c" * 40, "ci": "FAILED"}, {"id": "Demo#1", "head_sha": "x", "ci": "COMPLETE"}]}
            snap = self.snapshot(records_path=records, previous=previous)
            by_id = {r["id"]: r for r in snap["records"]}
            self.assertEqual((by_id["Demo#4"]["state"], by_id["Demo#4"]["notes"]), ("done", "merged first"))
            self.assertEqual(snap["summary"]["done"], 1)
            self.assertEqual(snap["changes"], {"new": ["Demo#5", "Demo#i9"], "gone": ["Demo#1"], "changed": ["Demo#4"]})
            written = ci.write_audit_site(snap, Path(directory) / "dist")
            self.assertEqual(written, ["data.json", "index.html", "js/views.js", "js/records.js"])
            html = (Path(directory) / "dist" / "index.html").read_text(encoding="utf-8")
            self.assertIn("&lt;b&gt;", html)
            self.assertNotIn("base <b>", html)
            for view in ("queue", "compare", "weekly", "done"):
                self.assertIn(f'data-ui-view="{view}"', html)
            self.assertIn('data-ui-draft="Demo#5:notes"', html)
            self.assertIn('data-ui-records', html)
            self.assertIn("Meiryo", html)
            self.assertIn('src="./js/records.js"', html)
            self.assertNotIn("api.github.com", html, "the page never fetches: the producer did")
            data = json.loads((Path(directory) / "dist" / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(data["schema"], "parent-audit/1")

    def test_audit_reports_repository_errors_without_stopping(self):
        with patch.object(ci.ghi, "pull_requests", side_effect=RuntimeError("boom")):
            snap = ci.audit(["Demo"])
        self.assertEqual(snap["records"], [])
        self.assertEqual(snap["errors"][0]["repository"], "Demo")
        self.assertEqual(snap["errors"][0]["error"], "RuntimeError")

    def test_cli_audit_writes_site(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(ci, "audit", return_value={"schema": "parent-audit/1", "generated_at": "t", "owner": ci.OWNER, "repositories": [],
                                                         "ignored_checks": [], "records": [], "summary": {"repositories": 0, "pull_requests": 0, "issues": 0, "ci_failed": 0, "conflicts": 0, "stacked": 0, "done": 0},
                                                         "errors": [], "truncated": [], "changes": {"new": [], "gone": [], "changed": []}}) as fake:
                out = io.StringIO()
                with redirect_stdout(out):
                    code = ci.main(["--audit", "--repos", "Demo", "--out", directory, "--ignore-checks", "x,y"])
            self.assertEqual(code, 0)
            self.assertEqual(fake.call_args.kwargs["ignored_checks"], ("x", "y"))
            self.assertTrue((Path(directory) / "index.html").is_file())
            self.assertEqual(json.loads(out.getvalue())["written"][0], "data.json")


CI_TEXT = """name: Tests
on:
  pull_request:
jobs:
  changes:
    uses: ./.github/workflows/reusable-change-detection.yml
  resolve-aoi:
    runs-on: ubuntu-latest
  vendor-dispatch:
    name: vendor lock dispatch
    runs-on: ubuntu-latest
  failure-identity:
    needs: [resolve-aoi]
    uses: ./.github/workflows/reusable-junit-identity.yml
"""
PAGES_TEXT = """name: Studio Pages
on:
  workflow_run:
    workflows: ["Tests"]
jobs:
  deploy:
    steps:
      - uses: actions/deploy-pages@abc
"""
LABEL_TEXT = """name: CI failure label
on:
  workflow_run:
    workflows:
      - 'Tests'
      - 'Shared Python launcher'
jobs:
  label:
    runs-on: ubuntu-latest
"""


class ConventionTests(unittest.TestCase):
    def test_workflow_facts_without_yaml(self):
        facts = ci.workflow_facts(CI_TEXT)
        self.assertEqual(facts["name"], "Tests")
        self.assertEqual(facts["jobs"], ["changes", "resolve-aoi", "vendor-dispatch", "failure-identity"])
        self.assertEqual(facts["job_names"], {"vendor-dispatch": "vendor lock dispatch"})
        self.assertEqual(ci.workflow_facts(PAGES_TEXT)["workflow_run"], ["Tests"])
        self.assertEqual(facts["events"], ["pull_request"])
        self.assertEqual(ci.workflow_facts("name: X\non: [push, workflow_dispatch]\njobs:\n  a:\n")["events"], ["push", "workflow_dispatch"])
        self.assertEqual(ci.workflow_facts("name: X\non:\n  workflow_dispatch:\n    inputs:\n      x:\n        type: string\njobs:\n  a:\n")["events"], ["workflow_dispatch"])
        self.assertEqual(ci.workflow_facts(LABEL_TEXT)["workflow_run"], ["Tests", "Shared Python launcher"])
        self.assertEqual((facts["push"], facts["schedule"]), (None, None))

    def test_workflow_facts_push_filters_and_schedules(self):
        text = ("name: X\non:\n  push:\n    branches: [main]\n    paths-ignore:\n      - 'docs/**'\n"
                "      - \"*.md\"  # prose\n  schedule:\n    - cron: \"30 7 * * *\"\n"
                "    - cron: '30 0-6,8-23 * * *'  # the parent's hourly check\n  workflow_dispatch:\njobs:\n  a:\n")
        facts = ci.workflow_facts(text)
        self.assertEqual(facts["push"], {"filters": {"branches": ["main"], "paths-ignore": ["docs/**", "*.md"]},
                                         "complete": True})
        self.assertEqual(facts["schedule"], {"crons": ["30 7 * * *", "30 0-6,8-23 * * *"], "complete": True})
        self.assertEqual(ci.workflow_facts("on: [push, pull_request]\n")["push"], {"filters": {}, "complete": True})
        for text in ("on:\n  push:\n    branches:\n      - main\n    types: [x]\n",
                     "on:\n  push: {branches: [main]}\n",
                     "on:\n  push:\n    paths: &shared\n"):
            with self.subTest(text=text):
                self.assertFalse(ci.workflow_facts(text)["push"]["complete"])
        self.assertEqual(ci.workflow_facts("on:\n  schedule:\n    - cron: ${{ x }}\n")["schedule"],
                         {"crons": [], "complete": False})

    def test_check_conventions_reports_every_rule_once(self):
        paths = [".github/workflows/tests.yml", ".github/workflows/Studio_Pages.yml", ".github/workflows/label.yml",
                 ".github/PULL_REQUEST_TEMPLATE.md", "docs/ANCHOR_MATCHER.md", "docs/good-name.md", "docs/README.md", "README.md"]
        found = ci.check_conventions("Demo", paths, {"tests.yml": CI_TEXT, "Studio_Pages.yml": PAGES_TEXT, "label.yml": LABEL_TEXT})
        by_rule = {}
        for f in found:
            by_rule.setdefault(f["rule"], []).append((f["path"], f["found"], f["expected"]))
        self.assertEqual(by_rule["workflow-role"], [(".github/workflows/Studio_Pages.yml", "Studio_Pages.yml", "pages.yml"),
                                                    (".github/workflows/tests.yml", "tests.yml", "ci.yml")])
        self.assertEqual(by_rule["workflow-file"], [(".github/workflows/Studio_Pages.yml", "Studio_Pages.yml", "lowercase, hyphens, .yml")])
        self.assertEqual(by_rule["workflow-run"], [(".github/workflows/label.yml", "Shared Python launcher", "an existing workflow name")])
        self.assertEqual(by_rule["doc-file"], [("docs/ANCHOR_MATCHER.md", "1 file(s)", "lowercase kebab-case .md")])
        self.assertEqual(by_rule["github-file"], [(".github/PULL_REQUEST_TEMPLATE.md", ".github/PULL_REQUEST_TEMPLATE.md", ".github/pull_request_template.md")])
        self.assertNotIn("job-id", by_rule, "job ids are checked in ci.yml only")
        manual = ci.check_conventions("Demo", [], {"nano-bun-fanout.yml": "name: Nano bun fan-out\non:\n  workflow_dispatch:\n    inputs:\n      n:\n        type: number\njobs:\n  run:\n    runs-on: ubuntu-latest\n"})
        self.assertEqual([(f["rule"], f["found"]) for f in manual], [("dispatch-only", "workflow_dispatch のみ")])
        renamed = ci.check_conventions("Demo", [".github/workflows/ci.yml"], {"ci.yml": CI_TEXT.replace("name: Tests", "name: CI")})
        self.assertEqual([(f["rule"], f["found"], f["expected"]) for f in renamed],
                         [("job-id", "resolve-aoi", "resolve-vendor"), ("job-name", "vendor lock dispatch", "Vendor dispatch")])

    def test_exemptions_hub_locked_lane_and_generated_docs(self):
        hub = ci.check_conventions("myon-bioinformatics", [".github/workflows/python-tests.yml"], {"python-tests.yml": CI_TEXT.replace("name: Tests", "name: Python tests")})
        self.assertEqual(hub, [])
        locked = ci.check_conventions("flutter_navigation_basic", [], {"non-dart.yml": CI_TEXT.replace("name: Tests", "name: Non-Dart checks")})
        self.assertEqual(locked, [])
        generated = ci.check_conventions("Aoi", ["docs/cycles/C001_REPLAY.md"], {})
        self.assertEqual(generated, [])
        self.assertTrue(ci.check_conventions("Other", ["docs/cycles/C001_REPLAY.md"], {}))
        self.assertEqual(ci.check_conventions("Other", ["tests/fixtures/mini_readme.md"], {}), [], "only docs/ is held to the rule")

    def test_conventions_report_and_cli(self):
        with patch.object(ci, "conventions_repository", return_value=([{"repository": "Demo", "rule": "job-id", "path": "p", "found": "deps", "expected": "resolve-vendor"}], False)):
            report = ci.conventions(["Demo"])
            out = io.StringIO()
            with redirect_stdout(out):
                code = ci.main(["--conventions", "--repos", "Demo"])
        self.assertEqual(report["findings"][0]["expected"], "resolve-vendor")
        self.assertEqual(code, 1)
        self.assertIn("1 finding(s) across 1 repositories", out.getvalue())
        self.assertIn("deps -> resolve-vendor", out.getvalue())
        with patch.object(ci, "conventions_repository", return_value=([], False)):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ci.main(["--conventions", "--repos", "Demo"]), 0)

    def test_audit_snapshot_carries_conventions_into_the_page(self):
        def fake_get(method, path):
            self.assertEqual(method, "GET")
            return {"mergeable": True, "mergeable_state": "clean"}
        finding = [{"repository": "Demo", "rule": "job-id", "path": ".github/workflows/ci.yml#deps", "found": "deps", "expected": "resolve-vendor"}]
        with patch.object(ci.ghi, "pull_requests", return_value=PULLS), patch.object(ci.ghi, "issues", return_value=ISSUES), \
                patch.object(ci.ghi, "request", side_effect=fake_get), patch.object(ci.ghi, "checks_for_sha", return_value=CHECKS), \
                patch.object(ci, "conventions_repository", return_value=(finding, False)):
            snap = ci.audit(["Demo"])
        self.assertEqual(snap["summary"]["conventions"], 1)
        html = ci.render_audit_html(snap)
        self.assertIn('data-ui-view="rules"', html)
        self.assertIn("resolve-vendor", html)

# Graph and pin contracts, offline and compatible with python -S.
import base64


def node(key, deps=(), **fields):
    return dict(id=key, depends_on=list(deps), **fields)


class DependencyTests(unittest.TestCase):
    def test_provider_consumer_parent_and_waiting(self):
        rows = [node('parent-pin', ['consumer']), node('consumer', ['provider']),
                node('provider', state='done')]
        plan = ci.dependency_plan(rows)
        self.assertEqual(plan['order'], ['provider', 'consumer', 'parent-pin'])
        self.assertEqual(plan['ready'], ['provider'])
        self.assertEqual(plan['waiting']['consumer'], ['provider'])
        rows[-1]['merged'] = True
        self.assertEqual(ci.dependency_plan(rows)['ready'], ['consumer'])

    def test_cycle_and_descendant_are_blocked_but_independent_orders(self):
        plan = ci.dependency_plan([node('a', ['b']), node('b', ['a']),
                                   node('child', ['a']), node('independent')])
        self.assertTrue(plan['cycle'])
        self.assertEqual(plan['blocked'], ['a', 'b', 'child'])
        self.assertEqual(plan['order'], ['independent'])

    def test_missing_is_not_silently_inserted_by_graphlib(self):
        plan = ci.dependency_plan([node('a', ['absent']), node('b', ['a']), node('ok')])
        self.assertEqual(plan['missing'], {'a': ['absent']})
        self.assertEqual(plan['order'], ['ok'])
        self.assertEqual(plan['blocked'], ['a', 'b'])

    def test_empty_self_loop_duplicates_and_bad_edges(self):
        self.assertEqual(ci.dependency_plan([])['order'], [])
        self.assertEqual(ci.dependency_plan([node('x', ['x'])])['blocked'], ['x'])
        for rows in ([node('x'), node('x')], [dict(id='x', depends_on='bad')]):
            with self.assertRaises(ValueError):
                ci.dependency_plan(rows)

    def test_deterministic_diamond_and_duplicate_edges(self):
        rows = [node('d', ['b', 'c', 'b']), node('c', ['a']), node('a'), node('b', ['a'])]
        self.assertEqual(ci.dependency_plan(rows), ci.dependency_plan(list(reversed(rows))))
        self.assertEqual(ci.dependency_plan(rows)['order'], ['a', 'b', 'c', 'd'])

    def test_stacked_and_explicit_cross_repo_edges_survive(self):
        rows = [dict(id='A#1', kind='pr', repository='A', head_ref='provider', base_ref='main'),
                dict(id='A#2', kind='pr', repository='A', head_ref='consumer', base_ref='provider', depends_on=['B#1'])]
        ci.link_dependencies(rows)
        self.assertEqual(rows[1]['depends_on'], ['A#1', 'B#1'])

    def test_pin_match_difference_unknown_and_cache(self):
        entries = [dict(repository=ci.OWNER+'/source', commit=c, ref=c, destination='vendor/x')
                   for c in ('a'*40, 'b'*40, 'main')]
        content = base64.b64encode(json.dumps(dict(schema='vendor-lock/1', files=entries)).encode()).decode()
        def get(method, path):
            self.assertEqual(method, "GET")
            if '/contents/' in path:
                self.assertIn('ref='+'c'*40, path)
                return dict(content=content)
            if path.endswith('/git/ref/heads/main'):
                return dict(object=dict(sha='a'*40))
            if '/git/ref/' in path:
                return dict(object=dict(sha='c'*40))
            return dict(default_branch='trunk', private=False, visibility='public', archived=False)
        with patch.object(ci.ghi, "request", side_effect=get) as mock:
            rows = ci.observe_vendor_pins('consumer')
        self.assertEqual([r['freshness'] for r in rows], ['match', 'different', 'unknown'])
        self.assertEqual({r['compatibility'] for r in rows}, {'not_assessed'})
        self.assertEqual(sum(c.args[1].endswith('/git/ref/heads/main') for c in mock.call_args_list), 1)
        with patch.object(ci.ghi, "request", side_effect=lambda method, path: get(method, path) if '/source' not in path else (_ for _ in ()).throw(OSError())):
            self.assertEqual({r['freshness'] for r in ci.observe_vendor_pins('consumer')}, {'unknown'})

    def test_vendor_pin_audit_shares_only_successful_provider_observations(self):
        source = ci.OWNER + '/source'
        pin = 'a' * 40
        revisions = {'a': 'b' * 40, 'b': 'c' * 40, 'c': 'd' * 40}
        content = base64.b64encode(json.dumps(dict(schema='vendor-lock/1', files=[
            dict(repository=source, commit=pin, ref=pin, destination='vendor/x')])).encode()).decode()

        def get(method, path):
            self.assertEqual(method, 'GET')
            suffix = path.split('/', 3)[3]
            name, _, action = suffix.partition('/')
            if action.startswith('contents/'):
                self.assertTrue(action.endswith('?ref=' + revisions[name]))
                return dict(content=content)
            if action.startswith('git/ref/'):
                return dict(object=dict(sha=pin if name == 'source' else revisions[name]))
            return dict(default_branch='trunk', private=False, visibility='public', archived=False)

        with patch.object(ci.ghi, 'request', side_effect=get) as request:
            baseline = [row for name in revisions for row in ci.observe_vendor_pins(name)]
            self.assertEqual(request.call_count, 15)
        with (patch.object(ci.ghi, 'request', side_effect=get) as request,
              patch.object(ci, 'audit_repository', return_value=([], False))):
            snapshot = ci.audit(revisions, strict=True, with_conventions=False)
            self.assertEqual(snapshot['vendor_pins'], baseline)
            self.assertEqual(request.call_count, 11)
            ci.audit(revisions, strict=True, with_conventions=False)
            self.assertEqual(request.call_count, 22)

        transient = iter((False, True))
        def sometimes(method, path):
            if path == f'/repos/{source}/git/ref/heads/main' and not next(transient):
                raise OSError('temporarily unavailable')
            return get(method, path)

        with (patch.object(ci.ghi, 'request', side_effect=sometimes) as request,
              patch.object(ci, 'audit_repository', return_value=([], False))):
            snapshot = ci.audit(revisions, strict=True, with_conventions=False)
        self.assertEqual([row['freshness'] for row in snapshot['vendor_pins']], ['unknown', 'match', 'match'])
        self.assertEqual(request.call_count, 13)

    def test_vendor_pin_consumer_reads_overlap_and_provider_order_stays_serial(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading

        names = ['first', 'second', 'missing', 'last']
        source = ci.OWNER + '/provider'
        pin = 'a' * 40
        revisions = dict(zip(names, ('b' * 40, 'c' * 40, 'd' * 40, 'e' * 40)))
        encoded = base64.b64encode(json.dumps(dict(schema='vendor-lock/1', files=[
            dict(repository=source, commit=pin, ref=pin, destination='vendor/x')])).encode()).decode()
        caller = threading.get_ident()

        def run(parallel):
            together = threading.Barrier(2, timeout=10)
            second_ready = threading.Event()
            completed = []
            provider_calls = []

            def get(method, path):
                self.assertEqual(method, 'GET')
                name, _, action = path.split('/', 3)[3].partition('/')
                if name == 'provider':
                    self.assertEqual(threading.get_ident(), caller)
                    provider_calls.append(action)
                    if action and provider_calls.count(action) == 1:
                        raise OSError('first provider attempt unavailable')
                    if action:
                        return dict(object=dict(sha=pin))
                elif action.startswith('contents/'):
                    self.assertEqual(action, 'contents/vendor.lock.json?ref=' + revisions[name])
                    if parallel and name in ('first', 'second'):
                        together.wait()
                        if name == 'first':
                            self.assertTrue(second_ready.wait(timeout=10))
                    completed.append(name)
                    if name == 'second':
                        second_ready.set()
                    if name == 'missing':
                        raise OSError('lock unavailable')
                    return dict(content=encoded)
                elif action.startswith('git/ref/'):
                    return dict(object=dict(sha=revisions[name]))
                return dict(default_branch='trunk', private=False, visibility='public', archived=False)

            with (patch.object(ci.ghi, 'request', side_effect=get) as request,
                  patch.object(ci, 'audit_repository', return_value=([], False)),
                  ThreadPoolExecutor(max_workers=2) as pool):
                snapshot = ci.audit(names, strict=True, with_conventions=False,
                                    map_repositories=pool.map if parallel else map)
                self.assertEqual(request.call_count, 16)
            self.assertEqual(provider_calls, ['', 'git/ref/heads/main'] * 2)
            if parallel:
                self.assertLess(completed.index('second'), completed.index('first'))
            return snapshot['vendor_pins']

        serial = run(False)
        self.assertEqual(run(True), serial)
        self.assertEqual([row['repository'] for row in serial], names)
        self.assertEqual([row['freshness'] for row in serial], ['unknown', 'match', 'unknown', 'match'])
        self.assertEqual(serial[2], dict(repository='missing', freshness='unknown', compatibility='not_assessed'))
        self.assertEqual([row['lock_revision'] for row in serial if 'lock_revision' in row],
                         [revisions[name] for name in ('first', 'second', 'last')])

    def test_inaccessible_lock_is_not_an_empty_success(self):
        responses = [
            dict(default_branch="main", private=False, visibility="public", archived=False),
            dict(object=dict(sha="a" * 40)),
            ci.ghi.Error("not_found_or_inaccessible"),
        ]
        with patch.object(ci.ghi, "request", side_effect=responses) as request:
            with self.assertRaises(ci.ghi.Error):
                ci.observe_vendor_pins("consumer")
        self.assertEqual(request.call_count, 3)
        self.assertTrue(all(call.args[0] == "GET" for call in request.call_args_list))

    def test_report_escapes_and_legacy_snapshot(self):
        html = ci.render_dependency_report({'dependency_plan': {'order': ['<script>']},
                  'vendor_pins': [dict(repository='<img>', freshness='different')]})
        self.assertNotIn('<script>', html)
        self.assertNotIn('<img>', html)
        self.assertIn('互換性未評価', html)
        self.assertIn('依存順序', ci.render_dependency_report({}))

class IntegrationStatusTests(unittest.TestCase):
    def test_zero_open_prs_keeps_main_checks_and_only_merged_history(self):
        from unittest.mock import patch
        import ci_status as ci
        sha = 'a' * 40
        def get(method, path):
            self.assertEqual(method, "GET")
            if path.endswith('/Demo'):
                return {'private': False, 'visibility': 'public', 'default_branch': 'main'}
            if '/git/ref/' in path:
                return {'object': {'sha': sha}}
            return [{'number': 2, 'title': 'merged', 'html_url': 'https://github.com/o/r/pull/2',
                     'merged_at': '2026-11-09T00:00:00Z', 'merge_commit_sha': sha, 'base': {'ref': 'main'}},
                    {'number': 3, 'merged_at': None}]
        with patch.object(ci.ghi, "request", side_effect=get), patch.object(ci.ghi, 'pages', return_value=[]), patch.object(ci.ghi, 'checks_for_sha', return_value={'complete': True, 'checks': []}):
            row = ci.integration_status('Demo', 0)
        self.assertEqual(row['open_prs'], 0)
        self.assertEqual(row['ci'], 'NO CHECKS')
        self.assertEqual([p['number'] for p in row['merged']], [2])
        self.assertNotIn('depends_on', row)

    def test_moving_main_requires_retry(self):
        from unittest.mock import patch
        import ci_status as ci
        values = [{'private': False, 'visibility': 'public', 'default_branch': 'main'},
                  {'object': {'sha': 'a'*40}}, [], {'object': {'sha': 'b'*40}}]
        with patch.object(ci.ghi, "request", side_effect=values), patch.object(ci.ghi, 'pages', return_value=[]), patch.object(ci.ghi, 'checks_for_sha', return_value={'complete': True, 'checks': []}):
            with self.assertRaises(RuntimeError):
                ci.integration_status('Demo', 0)

class IntegrationExplanationTests(unittest.TestCase):
    def test_matching_pins_wait_for_exact_parent_observation(self):
        import ci_status as ci
        rows = [{'repository': 'Demo', 'head_sha': 'a'*40, 'ci': 'COMPLETE'},
                {'repository': ci.OWNER, 'head_sha': 'b'*40, 'ci': 'RUNNING'}]
        ci.explain_integrations(rows, [], {ci.repository('Demo'): {'sha': 'a'*40}})
        self.assertEqual(rows[0]['next'], '親側CIの完了待ち')
        self.assertEqual(rows[0]['references'][0]['revision'], 'b'*40)

    def test_missing_and_different_refs_and_stale_evidence(self):
        import ci_status as ci
        row = {'repository': 'Demo', 'head_sha': 'a'*40, 'ci': 'COMPLETE'}
        ci.explain_integrations([row], [], {})
        self.assertEqual(row['reference_state'], 'unknown')
        ci.explain_integrations([row], [], {ci.repository('Demo'): {'sha': 'b'*40}},
                               {'Demo': [{'sha': 'b'*40, 'result': '10 passed', 'facts': ['condition retained']}]})
        self.assertEqual(row['reference_state'], 'different')
        self.assertFalse(row['evidence'][0]['current'])
        self.assertIn('更新', row['next'])


    def test_structured_receipt_is_not_ci_proof(self):
        import ci_status as ci
        sha = 'a' * 40
        row = {'repository': 'Aoi', 'head_sha': sha, 'ci': 'COMPLETE'}
        source = 'https://github.com/myon-bioinformatics/Aoi/actions/runs/7/attempts/2'
        report = dict(sha=sha, source=source, receipt=dict(run_id=7, attempt=2, checks={
            'negative': {'status': 'pass', 'detail': 'producer rejects tampered input'}}))
        ci.explain_integrations([row], [], {}, {'Aoi': [report]})
        receipt = row['evidence'][0]['receipt']
        self.assertEqual(receipt['checks']['negative']['status'], 'pass')
        self.assertEqual(receipt['checks']['c004_other']['status'], 'unknown')
        self.assertIsNone(receipt['artifact_sha256'])
        for bad in (dict(report, source='https://private.example.test/receipt'),
                    dict(report, receipt=dict(report['receipt'], attempt=1)),
                    dict(report, receipt=dict(report['receipt'], checks={'analysis': {'status': 'pass'}})),
                    dict(report, receipt=dict(report['receipt'], artifact_sha256='short')),
                    dict(report, receipt=dict(report['receipt'], checks={'c004_other': {'status': 'na', 'detail': 'skip'}}))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ci.explain_integrations([row], [], {}, {'Aoi': [bad]})


class ProviderMainVerificationTests(unittest.TestCase):
    provider = "myon-bioinformatics/PythDRagoras"
    sha = "a" * 40

    def evidence(self, names=None):
        row = {"workflow_id": 42, "run_id": 7, "attempt": 2, "head_branch": "main",
               "head_sha": self.sha, "event": "push", "status": "completed",
               "conclusion": "success"}
        discovery = {"schema": "gh-identity-workflow-runs/1", "repository": self.provider,
                     "workflow_id": 42, "workflow_path": ".github/workflows/ci.yml",
                     "filters": {"branch": "main", "head_sha": self.sha, "event": "push"},
                     "complete": True, "truncated": False, "count": 1, "runs": [row.copy()]}
        workflow = {"id": 42, "path": ".github/workflows/ci.yml"}
        jobs = {"complete": True, "run_id": 7, "attempt": 2, "jobs": [
            {"job_id": index, "name": name, "head_sha": self.sha, "run_id": 7,
             "attempt": 2, "status": "completed", "conclusion": "success"}
            for index, name in enumerate(ci.fleet_conventions()["provider_main_jobs"]["pythdragoras"] if names is None else names, 1)]}
        jobs["count"] = len(jobs["jobs"])
        return discovery, workflow, row, jobs

    def observe(self, discovery, workflow, run, jobs):
        with patch.object(ci.ghi, "workflow_run_discovery", return_value=discovery) as query, \
             patch.object(ci.ghi, "workflow", return_value=workflow), \
             patch.object(ci.ghi, "run", return_value=run) as latest, \
             patch.object(ci.ghi, "jobs", return_value=jobs) as job_query:
            report = ci.verify_provider_main(self.provider, self.sha)
        query.assert_called_once_with(self.provider, "ci.yml", branch="main",
                                      head_sha=self.sha, event="push")
        return report, latest, job_query

    def test_exact_provider_ci_requires_actual_declared_regressions(self):
        report, latest, jobs = self.observe(*self.evidence())
        self.assertEqual(report["state"], "success")
        self.assertEqual(report["head_sha"], self.sha)
        self.assertEqual(report["required_jobs"], list(ci.fleet_conventions()["provider_main_jobs"]["pythdragoras"]))
        latest.assert_called_once_with(self.provider, 7)
        jobs.assert_called_once_with(self.provider, 7, attempt=2)

    def test_current_provider_regression_lanes_are_required_individually(self):
        # Independent observations of the actual CI job names, not generated
        # from the policy under test. No generic green job may replace a lane.
        observed = {
            "Aoi": ("pytest (Python 3.15, main)", "pytest (Python 3.15, heavy)"),
            "TalkCompress": ("pytest (Python 3.15, main)", "pytest (Python 3.15, heavy)",
                             "Python result parity", "pytest (Python 3.15, Chromium, SVG L2 pixels)"),
            "ascii_artist": ("test (3.12)", "test (3.15)", "Python result parity"),
            "MAKIMONO": ("test (3.12.15, 26.15.1, --ignore=tests/test_portable_summary.py)",
                         "test (3.15, 26.15.1, --ignore=tests/test_portable_summary.py)",
                         "test (3.12.15, 26.15.1, portable_summary)",
                         "test (3.15, 26.15.1, portable_summary)",
                         "test (3.15, 26.15.1, browser_modules, real, -k test_real_browser_modules)",
                         "test (3.15, 26.15.1, browser_modules, rest, -k 'not test_real_browser_modules')"),
            "markdown": ("test (3.15)", "Python result parity"),
            "TaxOntOy": ("test (3.x)", "Python result parity"),
            "BrowserTestKit": ("Stdlib and base package / Python 3.12",
                               "Images and development / Python 3.12", "python",
                               "Python result parity", "Python browser integration (Chromium)",
                               "Python browser integration (Firefox and WebKit)"),
            "FluidFullSpeedSimulation": ("pytest (Python 3.15)",
                                        "Compare CLI results against Python 3.15"),
        }
        for provider, names in observed.items():
            with patch.object(self, "provider", "myon-bioinformatics/" + provider):
                discovery, workflow, run, jobs = self.evidence(names + ("changes",))
                good, _, _ = self.observe(discovery, workflow, run, jobs)
                self.assertEqual(good["state"], "success")
                self.assertEqual(set(good["required_jobs"]), set(names))
                for missing in names:
                    for mutation in ("missing", "skipped", "failed", "duplicate"):
                        with self.subTest(provider=provider, job=missing, mutation=mutation):
                            discovery, workflow, run, jobs = self.evidence(names + ("changes",))
                            target = next(row for row in jobs["jobs"] if row["name"] == missing)
                            if mutation == "missing":
                                jobs["jobs"].remove(target)
                            elif mutation == "skipped":
                                target["conclusion"] = "skipped"
                            elif mutation == "failed":
                                target["conclusion"] = "failure"
                            else:
                                jobs["jobs"].append(dict(target, job_id=99))
                            jobs["count"] = len(jobs["jobs"])
                            result, _, _ = self.observe(discovery, workflow, run, jobs)
                            self.assertNotEqual(result["state"], "success")
                            if mutation in ("missing", "duplicate"):
                                self.assertEqual(result["unverified_job"], {
                                    "name": missing, "matches": 0 if mutation == "missing" else 2})
                                self.assertEqual(len(result["jobs"]), jobs["count"])

    def test_makimono_old_node_lane_cannot_replace_current_lane(self):
        with patch.object(self, "provider", "myon-bioinformatics/MAKIMONO"):
            old = ("test (3.12.15, 26.15.0)", "test (3.15, 26.15.0)",
                   "test (3.15, 26.15.0, browser_modules)")
            report, _, _ = self.observe(*self.evidence(old))
            self.assertEqual(report["state"], "unknown")
            self.assertEqual(report["unverified_job"], {
                "name": "test (3.12.15, 26.15.1, --ignore=tests/test_portable_summary.py)", "matches": 0})
            # The previous unsplit matrix is not equivalent evidence, even on the current Node pin.
            report, _, _ = self.observe(*self.evidence(tuple(name.replace("26.15.0", "26.15.1") for name in old)))
            self.assertEqual(report["state"], "unknown")
            self.assertEqual(report["unverified_job"], {
                "name": "test (3.12.15, 26.15.1, --ignore=tests/test_portable_summary.py)", "matches": 0})

    def test_all_registered_providers_have_nonempty_ci_policy(self):
        root = Path(ci.__file__).resolve().parents[1]
        registry = vendor_consumers.load_registry(root / vendor_consumers.REGISTRY_PATH)
        providers = {row["repository"].split("/", 1)[1].casefold()
                     for consumer in registry["consumers"] for row in consumer["entries"]
                     if row["repository"].split("/", 1)[0].casefold() == ci.OWNER.casefold()}
        self.assertTrue(providers)
        self.assertFalse(providers - set(ci.fleet_conventions()["provider_main_jobs"]))
        for name, jobs in ci.fleet_conventions()["provider_main_jobs"].items():
            with self.subTest(provider=name):
                self.assertTrue(jobs)
                self.assertEqual(len(jobs), len(set(jobs)))
                self.assertTrue(all(isinstance(job, str) and job.strip() for job in jobs))

    def test_missing_ambiguous_and_unrelated_runs_are_not_verified(self):
        for case in ("missing", "ambiguous", "incomplete", "wrong_branch", "wrong_sha",
                     "wrong_event", "wrong_workflow", "wrong_path"):
            with self.subTest(case=case):
                discovery, workflow, run, jobs = self.evidence()
                if case == "missing":
                    discovery.update(runs=[], count=0)
                elif case == "ambiguous":
                    discovery["runs"].append(dict(run, run_id=8))
                    discovery["count"] = 2
                elif case == "incomplete":
                    discovery["complete"] = False
                elif case == "wrong_path":
                    discovery["workflow_path"] = ".github/workflows/pages.yml"
                else:
                    key, value = {"wrong_branch": ("head_branch", "feature"),
                                  "wrong_sha": ("head_sha", "b" * 40),
                                  "wrong_event": ("event", "pull_request"),
                                  "wrong_workflow": ("workflow_id", 99)}[case]
                    discovery["runs"][0][key] = value
                report, latest, job_query = self.observe(discovery, workflow, run, jobs)
                self.assertEqual(report["state"], "unknown")
                latest.assert_not_called()
                job_query.assert_not_called()

    def test_latest_attempt_failure_skips_and_incomplete_jobs_do_not_admit(self):
        for case in ("rerun", "pending", "failed", "skipped", "missing_job",
                     "wrong_job_sha", "empty_jobs", "incomplete_jobs"):
            with self.subTest(case=case):
                discovery, workflow, run, jobs = self.evidence()
                if case == "rerun":
                    run["attempt"] = 3  # discovery success from attempt 2 is stale
                elif case == "pending":
                    run.update(status="in_progress", conclusion=None)
                elif case == "failed":
                    run["conclusion"] = "failure"
                elif case == "skipped":
                    jobs["jobs"][0]["conclusion"] = "skipped"
                elif case == "missing_job":
                    jobs["jobs"].pop()
                    jobs["count"] -= 1
                elif case == "wrong_job_sha":
                    jobs["jobs"][0]["head_sha"] = "b" * 40
                elif case == "empty_jobs":
                    jobs.update(jobs=[], count=0)
                else:
                    jobs["complete"] = False
                report, _, _ = self.observe(discovery, workflow, run, jobs)
                self.assertNotEqual(report["state"], "success")

    def test_forward_ancestry_uses_each_distinct_locked_sha_once(self):
        old, other = "b" * 40, "c" * 40
        locked = [old, other, old, self.sha]
        calls = []

        def compare(repo, base, head, **kwargs):
            calls.append((repo, base, head))
            return {"schema": "gh-identity-compare/1", "repository": repo,
                    "base": base, "head": head, "base_sha": base, "merge_base_sha": base,
                    "status": "ahead", "ahead_by": 1, "behind_by": 0}

        with patch.object(ci.ghi, "compare_refs", side_effect=compare):
            report = ci.verify_provider_advance(self.provider, self.sha, locked)
        self.assertEqual(report["state"], "success")
        self.assertEqual(set(report["verified_ancestors"]), set(locked))
        self.assertEqual(calls, [(self.provider, sha, self.sha) for sha in (old, other)])
        for status in ("behind", "diverged", "identical"):
            with self.subTest(status=status), patch.object(ci.ghi, "compare_refs",
                    return_value={"schema": "gh-identity-compare/1", "repository": self.provider,
                                  "base": old, "head": self.sha, "base_sha": old,
                                  "merge_base_sha": old, "status": status, "ahead_by": 0, "behind_by": 1}):
                report = ci.verify_provider_advance(self.provider, self.sha, [old])
                self.assertNotEqual(report["state"], "success")
                self.assertEqual(report["verified_ancestors"], [])

    def test_verified_parent_is_exact_and_never_rolls_back(self):
        parent, old = "b" * 40, "c" * 40
        commit = {"sha": self.sha, "parents": [{"sha": parent}]}
        comparison = {"schema": "gh-identity-compare/1", "repository": self.provider,
                      "base": old, "head": parent, "base_sha": old,
                      "merge_base_sha": old, "status": "ahead", "ahead_by": 3, "behind_by": 0}
        proof = {"repository": self.provider, "head_sha": parent, "event": "push",
                 "state": "success", "run_id": 8, "attempt": 1, "required_jobs": ["test"]}
        for case in ("verified", "rollback", "diverged", "merge_head", "wrong_head",
                     "already_locked", "parent_failed", "wrong_proof_sha", "empty_locks"):
            with self.subTest(case=case):
                observed = dict(commit)
                relation = dict(comparison)
                verified = dict(proof)
                locks = [old, old]
                if case == "rollback":
                    relation.update(status="behind", ahead_by=0, behind_by=1)
                elif case == "diverged":
                    relation.update(status="diverged", behind_by=1, merge_base_sha="d" * 40)
                elif case == "merge_head":
                    observed["parents"] = [{"sha": parent}, {"sha": old}]
                elif case == "wrong_head":
                    observed["sha"] = old
                elif case == "already_locked":
                    locks = [parent]
                elif case == "parent_failed":
                    verified["state"] = "failed"
                elif case == "wrong_proof_sha":
                    verified["head_sha"] = self.sha
                elif case == "empty_locks":
                    locks = []
                with patch.object(ci.ghi, "request", return_value=observed) as read, \
                     patch.object(ci.ghi, "compare_refs", return_value=relation) as compare:
                    from unittest.mock import Mock
                    verify = Mock(return_value=verified)
                    result = ci.verify_provider_parent(self.provider, self.sha, locks, verify=verify)
                self.assertEqual(result["state"], "success" if case == "verified" else "unknown")
                if case in ("verified", "parent_failed", "wrong_proof_sha"):
                    read.assert_called_once_with("GET", f"repos/{self.provider}/commits/{self.sha}")
                    compare.assert_called_once_with(self.provider, old, parent, max_items=1)
                    verify.assert_called_once_with(self.provider, parent)
                else:
                    verify.assert_not_called()

    def test_unconfigured_provider_and_transport_failure_hold(self):
        with patch.object(ci.ghi, "workflow_run_discovery") as query:
            report = ci.verify_provider_main("myon-bioinformatics/unknown-provider", self.sha)
            self.assertEqual(report["reason"], "provider_ci_policy_missing")
            query.assert_not_called()
        with patch.object(ci.ghi, "workflow_run_discovery", side_effect=ci.ghi.Error("unavailable")):
            report = ci.verify_provider_main(self.provider, self.sha)
            self.assertEqual(report["state"], "unknown")
            self.assertEqual(report["reason"], "provider_observation_error")


class ScheduledProviderAdoptionTests(unittest.TestCase):
    def test_exact_publication_and_negative_cases(self):
        for name, jobs in (
            ("myon-bioinformatics/BlueProbe", ("test (3.12)", "test (3.15)", "Python result parity")),
            ("myon-bioinformatics/PythDRagoras", ("pytest (Python 3.x)", "Python result parity")),
        ):
            with self.subTest(provider=name):
                self._check_exact_publication_and_negative_cases(name, jobs)

    def _check_exact_publication_and_negative_cases(self, name, jobs):
        from zipfile import ZipFile
        from vendor_sync import _provider_ci_admits
        head, source, tree = "a"*40, "b"*40, "c"*40
        push = dict(repository=name, head_sha=head, event="push", state="unknown",
                    reason="provider_run_missing")
        commit = dict(sha=head, parents=[dict(sha=source)],
                      commit=dict(tree=dict(sha=tree), committer=dict(date="2026-12-21T07:08:08Z")))
        meta = dict(full_name=name, private=False, visibility="public", archived=False,
                    default_branch="main", id=1418210841)
        live = dict(schema="gh-identity-ref/1", repository=name, ref="main", sha=head, root_tree_sha=tree)
        row = dict(head_branch="main", head_sha=source, event="schedule", workflow_id=42,
                   run_id=7, attempt=1, conclusion="success")
        receipt = dict(schema="follow-main/1", status="pushed", pushed=True,
                       check_runs=1, source_sha=source, base_sha=source,
                       final_commit_sha=head, validated_commit_sha=head,
                       last_check_commit_sha=head, junit_commit_sha=head,
                       validated_tree_sha=tree, final_tree_sha=tree, last_check_tree_sha=tree,
                       last_check_exit_code=0, check_history=[dict(commit_sha=head, tree_sha=tree, exit_code=0)])
        required = ("follow-main / follow-main", *jobs)
        for case in ("exact", "wrong_tree", "wrong_commit", "wrong_scope", "wrong_digest",
                     "failed_check", "skipped_job", "retried", "missing_junit", "ambiguous",
                     "changed_main", "push_failed"):
            with self.subTest(case=case):
                audit = dict(receipt)
                if case == "wrong_tree":
                    audit["validated_tree_sha"] = "d"*40
                if case == "wrong_commit":
                    audit["final_commit_sha"] = "d"*40
                if case == "wrong_scope":
                    audit["source_sha"] = "d"*40
                if case == "failed_check":
                    audit["last_check_exit_code"] = 1
                data = io.BytesIO()
                with ZipFile(data, "w") as z:
                    z.writestr("follow-main-audit.json", json.dumps(audit))
                raw = data.getvalue()
                digest = hashlib.sha256(raw).hexdigest()
                artifact = dict(name="follow-main-evidence", artifact_id=8, head_sha=source,
                                expired=False, digest="sha256:"+digest)
                junit = dict(name="junit-follow-main-1", artifact_id=9, head_sha=source,
                             expired=False, digest="sha256:"+"e"*64)
                artifacts = [artifact] + ([] if case == "missing_junit" else [junit])
                if case == "ambiguous":
                    artifacts.append(dict(artifact, artifact_id=10))
                archive = dict(repository=name, run_id=7, artifact_id=8, head_sha=source,
                               name=artifact["name"], sha256=digest, data=raw)
                if case == "wrong_digest":
                    archive["sha256"] = "e"*64
                listing = dict(schema="gh-identity-artifacts/1", repository=name, run_id=7,
                               complete=True, count=len(artifacts), artifacts=artifacts)
                def discover(repo, workflow, **kwargs):
                    scope = {k:v for k,v in kwargs.items() if k not in ("max_items", "max_pages")}
                    run = dict(row, attempt=2) if case == "retried" else row
                    return dict(schema="gh-identity-workflow-runs/1", repository=repo,
                                filters=scope, workflow_path=".github/workflows/ci.yml",
                                workflow_id=42, complete=True, truncated=False, count=1, runs=[run])
                def request(method, path):
                    return commit if path.endswith(head) else meta
                workflow = dict(state="unknown" if case == "skipped_job" else "success",
                                repository=name, head_sha=source, event="schedule",
                                run_id=7, attempt=1, required_jobs=list(required))
                with patch.object(ci, "verify_provider_main", return_value=dict(push, reason="run_did_not_pass") if case == "push_failed" else push), \
                     patch.object(ci.ghi, "request", side_effect=request), \
                     patch.object(ci.ghi, "resolve_ref", return_value=dict(live, sha="d"*40) if case == "changed_main" else live), \
                     patch.object(ci.ghi, "workflow_run_discovery", side_effect=discover) as query, \
                     patch.object(ci.ghi, "artifacts", return_value=listing), \
                     patch.object(ci.ghi, "artifact_archive", return_value=archive), \
                     patch.object(ci, "verify_workflow", return_value=workflow) as verify:
                    result = ci.verify_provider_adoption(name, head)
                self.assertEqual(_provider_ci_admits(result, name, head), case == "exact")
                if case == "exact":
                    self.assertEqual(result["event"], "schedule")
                    self.assertEqual(result["source_sha"], source)
                    self.assertEqual(result["tree_sha"], tree)
                    self.assertEqual(verify.call_args.args[6], required)
                    self.assertEqual(verify.call_args.kwargs["required_steps"], (
                        ("follow-main / follow-main", "✅ Check final candidate and push (if safe)"),
                        ("follow-main / follow-main", "📦 Upload follow-main evidence"),
                        *((job, "Verify scheduled checkout tree") for job in jobs),
                    ))
                    for key in ("source_sha", "tree_sha", "artifact_id", "zip_sha256", "junit_artifact_id"):
                        self.assertFalse(_provider_ci_admits(dict(result, **{key: None}), name, head))
                if case == "push_failed":
                    query.assert_not_called()

class HeartbeatIntegrationTests(unittest.TestCase):
    repository = "myon-bioinformatics/QueRyu"
    head = "e" * 40
    facts = dict(event_enabled=True, filters_match=True, automatic_event_delivered=True)

    def discovery(self, *rows, complete=True):
        return {"schema": "gh-identity-workflow-runs/1", "repository": self.repository,
                "workflow_id": 42, "filters": {"branch": "main", "head_sha": self.head, "event": "push"},
                "runs": list(rows), "count": len(rows), "complete": complete, "truncated": not complete}

    def heartbeat(self, facts=None, elapsed=60):
        return ci.observe_heartbeat(self.repository, 42, self.head,
                                    trigger_facts=self.facts if facts is None else facts,
                                    elapsed_seconds=elapsed, grace_seconds=60)

    def test_proven_automatic_push_suppression_does_not_fetch(self):
        with patch.object(ci.ghi, "workflow_run_discovery") as query:
            # Verified GITHUB_TOKEN push: path filters are immaterial.
            no_trigger = self.heartbeat(dict(event_enabled=True, automatic_event_delivered=False))
            unknown = self.heartbeat(dict(event_enabled=True, filters_match=True))
        query.assert_not_called()
        self.assertEqual((no_trigger["state"], no_trigger["discovery_state"]),
                         ("not_applicable", "not_requested"))
        self.assertEqual(unknown["reason"], "expectation_unknown")

    def test_exact_exhaustive_query_uses_strict_grace_boundary(self):
        with patch.object(ci.ghi, "workflow_run_discovery", return_value=self.discovery()) as query:
            self.assertEqual(self.heartbeat(elapsed=59.9)["reason"], "within_grace")
            self.assertEqual(self.heartbeat(elapsed=60)["priority"], "critical")
            self.assertEqual(self.heartbeat(elapsed=None)["reason"], "grace_unknown")
        query.assert_called_with(self.repository, 42, branch="main", head_sha=self.head,
                                 event="push", start_page=1, start_offset=0)
        with patch.object(ci.ghi, "workflow_run_discovery", return_value=self.discovery(complete=False)):
            self.assertEqual(self.heartbeat()["reason"], "observation_incomplete")

    def test_unavailable_and_invalid_facts_do_not_become_missing(self):
        with patch.object(ci.ghi, "workflow_run_discovery", side_effect=ci.ghi.Error("provider")):
            self.assertEqual(self.heartbeat()["discovery_state"], "unavailable")
        with patch.object(ci.ghi, "workflow_run_discovery") as query:
            self.assertEqual(self.heartbeat(dict(self.facts, filters_match=1))["state"], "unverifiable")
            with self.assertRaises(ValueError):
                self.heartbeat(elapsed=-1)
        query.assert_not_called()

    def test_existing_cli_reports_only_exact_main_evidence(self):
        row = dict(run_id=77, attempt=1, head_branch="main", head_sha=self.head, event="push",
                   workflow_id=42, status="completed", conclusion="success")
        cmd = ["--heartbeat", self.repository, "42", "--head-sha", self.head,
               "--trigger-facts", json.dumps(self.facts), "--grace-seconds", "60"]
        with patch.object(ci.ghi, "workflow_run_discovery", return_value=self.discovery(row)):
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(ci.main(cmd), 0)
        self.assertEqual(json.loads(stdout.getvalue())["state"], "success")
        with patch.object(ci.ghi, "workflow_run_discovery",
                          return_value=self.discovery(dict(row, event="pull_request"))):
            self.assertEqual(self.heartbeat()["reason"], "run_identity_unverified")

    def test_schedule_and_dispatch_do_not_borrow_other_run_ids(self):
        for event in ("schedule", "workflow_dispatch"):
            with self.subTest(event=event):
                old = dict(run_id=700, attempt=2, head_branch="main", head_sha=self.head, event=event,
                           workflow_id=42, status="completed", conclusion="success")
                latest = dict(old, run_id=701, attempt=1)
                scope = dict(self.discovery(old), filters={"branch": "main", "head_sha": self.head, "event": event})
                def run(occurrence):
                    return ci.observe_heartbeat(self.repository, 42, self.head, trigger_facts=self.facts,
                                                elapsed_seconds=120, grace_seconds=60, event=event,
                                                occurrence_run_id=occurrence)
                with patch.object(ci.ghi, "workflow_run_discovery", return_value=scope) as query:
                    self.assertEqual(run(None)["reason"], "occurrence_unverified")
                    query.assert_not_called()
                    missing = run(701)
                    self.assertEqual((missing["state"], missing["reason"], missing["attempts"]),
                                     ("unverifiable", "occurrence_run_unverified", []))
                scope.update(runs=[dict(old, conclusion="failure"), latest], count=2)
                with patch.object(ci.ghi, "workflow_run_discovery", return_value=scope):
                    out = run(701)
                    self.assertEqual(out["state"], "success")
                    self.assertEqual([r["run_id"] for r in out["attempts"]], [701])


class AutomaticScheduleOccurrenceTests(unittest.TestCase):
    repository = "myon-bioinformatics/QueRyu"
    head = "e" * 40
    facts = dict(event_enabled=True, filters_match=True, automatic_event_delivered=True)
    window = dict(scheduled_at="2026-12-03T06:00:00Z", window_end="2026-12-03T08:00:00Z",
                  previous_window_end="2026-12-03T05:00:00Z",
                  next_scheduled_at="2026-12-03T09:00:00Z")
    now = datetime.fromisoformat("2026-12-03T08:01:00+00:00")

    def row(self, rid=77, **kwargs):
        return dict(dict(run_id=rid, attempt=1, head_branch="main", head_sha=self.head,
                         event="schedule", workflow_id=42, status="completed", conclusion="success",
                         created_at="2026-12-03T06:20:00Z"), **kwargs)

    def discovery(self, rows, *, head=None, complete=True):
        return dict(schema="gh-identity-workflow-runs/1", repository=self.repository,
                    workflow_id=42, filters=dict(branch="main", head_sha=head, event="schedule"),
                    runs=rows, count=len(rows), complete=complete, truncated=not complete)

    def observe(self, **options):
        return ci.observe_scheduled_heartbeat(self.repository, 42, self.head, **dict(
            dict(trigger_facts=self.facts, occurrence_window=self.window, grace_seconds=7200, now=self.now),
            **options))

    def test_exact_occurrence_uses_existing_classifier_and_not_old_run(self):
        old = self.row(70, created_at="2026-12-03T04:20:00Z", conclusion="failure")
        current = self.row(77)
        retry = self.row(77, attempt=2)
        with patch.object(ci.ghi, "workflow_run_discovery", side_effect=[
                self.discovery([old, current, retry]),
                self.discovery([old, current, retry], head=self.head)]) as query:
            out = self.observe()
        self.assertEqual(out["state"], "success")
        self.assertEqual(out["occurrence_run_id"], 77)
        self.assertEqual({r["run_id"] for r in out["attempts"]}, {77})
        self.assertEqual(query.call_args_list[0].kwargs["event"], "schedule")
        self.assertNotIn("head_sha", query.call_args_list[0].kwargs)
        self.assertEqual(query.call_args_list[1].kwargs["head_sha"], self.head)

    def test_partial_ambiguous_wrong_head_and_no_run_are_never_success_or_missing(self):
        scenarios = [
            (self.discovery([], complete=False), "occurrence_observation_incomplete"),
            (self.discovery([]), "occurrence_run_unverified"),
            (self.discovery([self.row(70, created_at="2026-12-03T05:59:59Z")]), "occurrence_run_unverified"),
            (self.discovery([self.row(77), self.row(78, head_sha="a" * 40)]), "occurrence_ambiguous"),
            (self.discovery([self.row(77, head_sha="a" * 40)]), "occurrence_head_mismatch"),
            (self.discovery([self.row(77, event="pull_request")]), "occurrence_identity_unverified"),
            (self.discovery([self.row(77, created_at="2026-12-03T06:20:00")]), "occurrence_time_unverified"),
            (self.discovery([self.row(77), self.row(77)]), "occurrence_identity_unverified"),
            (self.discovery([self.row(77), self.row(77, attempt=2, created_at="2026-12-03T06:21:00Z")]), "occurrence_identity_unverified"),
        ]
        for observation, reason in scenarios:
            with self.subTest(reason=reason), patch.object(ci.ghi, "workflow_run_discovery", return_value=observation) as query:
                out = self.observe()
                self.assertEqual((out["state"], out["reason"], out["occurrence_run_id"]),
                                 ("unverifiable", reason, None))
                self.assertEqual(query.call_count, 1)

    def test_overlap_open_window_and_unknown_trigger_do_not_fetch(self):
        with patch.object(ci.ghi, "workflow_run_discovery") as query:
            self.assertEqual(self.observe(occurrence_window=dict(self.window,
                previous_window_end="2026-12-03T06:01:00Z"))["reason"], "occurrence_windows_overlap")
            self.assertEqual(self.observe(occurrence_window=dict(self.window,
                next_scheduled_at="2026-12-03T07:59:00Z"))["reason"], "occurrence_windows_overlap")
            self.assertEqual(self.observe(now=datetime.fromisoformat("2026-12-03T07:59:59+00:00"))["reason"],
                             "occurrence_window_open")
            self.assertEqual(self.observe(trigger_facts={})["reason"], "expectation_unknown")
            with self.assertRaises(ValueError):
                self.observe(occurrence_window=dict(self.window, scheduled_at="2026-12-03T06:00:00"))
        query.assert_not_called()

    def test_api_failure_is_unverifiable(self):
        with patch.object(ci.ghi, "workflow_run_discovery", side_effect=ci.ghi.Error("provider")):
            self.assertEqual(self.observe()["reason"], "occurrence_observation_unavailable")


class SubtreePublicationTests(unittest.TestCase):
    def fixture(self, *, no_push=False):
        from zipfile import ZipFile
        name = "myon-bioinformatics/Aoi"
        base, final, merged, child, old_child = (c * 40 for c in "abcde")
        old, new, root, old_root, held_tree = (c * 40 for c in "f1234")
        alpha, beta = "myon-bioinformatics/Alpha", "myon-bioinformatics/Beta"
        prepared = {"schema": "aoi-subtree-sync/1", "status": "ready", "provider_ci_policy": "required",
                    "source_sha": base, "prepared_sha": merged, "children": [
                        {"repository": alpha, "prefix": "alpha", "repository_id": 7, "status": "merged",
                         "commit_sha": child, "tree_sha": new, "previous_tree_sha": old, "merge_sha": merged,
                         "upstream_ci": {"repository": alpha, "head_sha": child, "event": "push", "state": "success",
                                         "run_id": 9, "attempt": 1, "required_jobs": ["test"]}},
                        {"repository": beta, "prefix": "beta", "repository_id": 8, "status": "held",
                         "commit_sha": old_child, "tree_sha": held_tree, "previous_tree_sha": held_tree,
                         "requested_head_sha": "5" * 40,
                         "upstream_ci": {"repository": beta, "head_sha": "5" * 40, "event": "push",
                                         "state": "unknown", "reason": "provider_run_missing"}}]}
        audit = {"schema": "follow-main/1", "source_sha": base, "base_sha": base, "prepared_commit_sha": merged,
                 "status": "pushed", "pushed": True, "preserve_history": True, "check_runs": 1,
                 "final_commit_sha": final, "validated_commit_sha": final, "last_check_commit_sha": final,
                 "junit_commit_sha": final, "validated_tree_sha": root, "final_tree_sha": root,
                 "last_check_tree_sha": root, "last_check_exit_code": 0}
        if no_push:
            audit.update(status="unchanged", pushed=False)
        registry = {"schema": "child-heads/1", "ref": "main", "heads": {
            alpha: {"repository_id": 7, "optional": {"subtree_prefix": "alpha"}},
            beta: {"repository_id": 8, "optional": {"subtree_prefix": "beta"}}}}
        def tree(sha, tree_sha, first):
            return {"schema": "gh-identity-tree/1", "repository": name, "commit_sha": sha, "tree_sha": tree_sha,
                    "depth": 1, "complete": True, "excluded_entries": 0, "count": 2,
                    "entries": [{"path": "alpha", "kind": "directory", "sha": first},
                                {"path": "beta", "kind": "directory", "sha": held_tree}]}
        previous, published = tree(base, old_root, old), tree(final, root, new)
        comparison = {"schema": "gh-identity-compare/1", "repository": name, "base": base, "head": final,
                      "base_sha": base, "merge_base_sha": base, "head_sha": final, "status": "ahead", "behind_by": 0,
                      "commits_complete": True, "commits_count": 3,
                      "commits": [{"sha": x} for x in (child, merged, final)],
                      "files_complete": True, "files": [{"filename": "alpha/a.py"}]}
        commits = {child: {"sha": child, "tree": {"sha": new}},
                   old_child: {"sha": old_child, "tree": {"sha": held_tree}},
                   merged: {"sha": merged, "parents": [{"sha": base}, {"sha": child}]}}
        stream = io.BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("follow-main-audit.json", json.dumps(audit))
            archive.writestr("follow-main-before.json", json.dumps(prepared))
        data = stream.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        listing = {"schema": "gh-identity-artifacts/1", "repository": name, "run_id": 20, "complete": True, "count": 2,
                   "artifacts": [{"name": "follow-main-evidence", "artifact_id": 21, "head_sha": base, "expired": False,
                                  "digest": "sha256:" + digest},
                                 {"name": "junit-follow-main-1", "artifact_id": 22, "head_sha": base, "expired": False}]}
        archive = {"repository": name, "run_id": 20, "artifact_id": 21, "head_sha": base, "name": "follow-main-evidence",
                   "sha256": digest, "data": data}
        return locals()

    def observe(self, f, *, attempt=1):
        from unittest.mock import Mock
        provider = Mock()
        provider.artifacts.return_value = f["listing"]
        provider.artifact_archive.return_value = f["archive"]
        provider.tree.side_effect = lambda name, ref, **kw: f["published"] if ref == "main" else f["previous"]
        provider.remote_file.return_value = {"repository": f["name"], "commit": f["base"], "path": "child-heads.json",
                                             "text": json.dumps(f["registry"])}
        provider.compare_refs.return_value = f["comparison"]
        provider.request.side_effect = lambda method, path: f["commits"][path.rsplit("/", 1)[1]]
        with patch.object(ci, "ghi", provider), patch.object(ci, "verify_workflow", return_value={"state": "success"}):
            result = ci.observe_subtree_publication(f["base"], 20, attempt)
        return result, provider

    def test_publication_uses_one_archive_one_diff_and_two_root_trees(self):
        f = self.fixture()
        report, provider = self.observe(f)
        self.assertEqual(report["state"], "verified", report)
        self.assertEqual(report["counts"], {"merged": 1, "held": 1, "unchanged": 0})
        self.assertEqual(report["current_matches"], 2)
        self.assertEqual(report["changed_paths"], 1)
        self.assertEqual(report["children"][1]["reason"], "provider_run_missing")
        provider.artifact_archive.assert_called_once()
        provider.compare_refs.assert_called_once()
        self.assertEqual(provider.tree.call_count, 2)
        self.assertEqual(provider.request.call_count, 3)

    def test_no_publication_and_retry_do_not_fetch_trees(self):
        report, provider = self.observe(self.fixture(no_push=True))
        self.assertEqual(report["state"], "not_published")
        provider.tree.assert_not_called()
        report, provider = self.observe(self.fixture(), attempt=2)
        self.assertEqual(report["reason"], "artifact_attempt_unverified")
        provider.artifacts.assert_not_called()

    def test_forged_receipts_or_git_diffs_fail_closed(self):
        for fault in ("zip", "tree", "parents", "history", "registry", "provider", "incomplete"):
            with self.subTest(fault=fault):
                f = self.fixture()
                if fault == "zip":
                    f["listing"]["artifacts"][0]["digest"] = "sha256:" + "0" * 64
                elif fault == "tree":
                    f["published"]["entries"][0]["sha"] = f["old"]
                elif fault == "parents":
                    f["commits"][f["merged"]]["parents"].pop()
                elif fault == "history":
                    f["comparison"]["commits_complete"] = False
                elif fault == "registry":
                    f["registry"]["heads"].pop(f["beta"])
                elif fault == "provider":
                    f["commits"][f["child"]]["tree"]["sha"] = f["old"]
                else:
                    f["previous"]["complete"] = False
                report, _ = self.observe(f)
                self.assertEqual(report["state"], "unverifiable", report)

    def test_historical_publication_does_not_claim_current_tree_or_complete_file_diff(self):
        from fleet_records import subtree_publication
        f = self.fixture()
        current = f["tree"]("6" * 40, "7" * 40, f["old"])
        f["comparison"]["files_complete"] = False
        report = subtree_publication(f["audit"], f["prepared"], f["registry"], f["previous"],
                                     f["published"], current, f["comparison"], f["commits"])
        self.assertEqual(report["counts"]["merged"], 1)
        self.assertEqual(report["current_matches"], 1)
        self.assertIsNone(report["changed_paths"])
