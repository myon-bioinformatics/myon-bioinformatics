"""Offline tests for scripts/repo_heartbeat.py and its reusable workflow (fakes, no network)."""

import base64
from contextlib import redirect_stdout
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "vendor", ROOT / "scripts", ROOT / "tools"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import ci_status  # noqa: E402
import gh_identity as ghi  # noqa: E402
import repo_heartbeat as hb  # noqa: E402

REPO = "myon-bioinformatics/pilot"
API = "https://api.github.com/repos/" + REPO
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
OLD = "2026-11-01T00:00:00Z"
NEW = "2026-12-12T00:00:00Z"
STALLED = "🫀 Heartbeat: 停滞している PR"
WORKFLOW = ROOT / ".github/workflows/reusable-repo-heartbeat.yml"


def issue_row(number, title, updated=OLD, author="someone", body=None):
    return {"number": number, "title": title, "state": "open", "user": {"login": author},
            "repository_url": API, "html_url": f"https://github.com/{REPO}/issues/{number}",
            "created_at": OLD, "updated_at": updated, "labels": [], "body": body}


def run_row(run_id, workflow_id, conclusion, *, event="push", status="completed", name="CI"):
    return {"id": run_id, "run_attempt": 1, "workflow_id": workflow_id, "name": name, "status": status,
            "conclusion": conclusion, "head_sha": "a" * 40, "head_branch": "main", "event": event,
            "created_at": NEW, "updated_at": NEW, "run_started_at": NEW,
            "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}"}


def receipt(run_id, **extra):
    doc = {"schema": "ci-failure-handoff/1", "repository": REPO, "run_id": str(run_id), "attempt": "1",
           "status": "ready",
           "investigation_artifact": "failure-identity-investigation"}
    doc.update(extra)
    return {"complete": True, "text": json.dumps(doc), "sha256": "b" * 64}


class Fake:
    """GitHub REST double installed with gh_identity.request_stub."""

    def __init__(self):
        self.prs = []
        self.issues = {}
        self.runs = []
        self.attempts = {}
        self.workflows = None
        self.artifacts = {}
        self.comments = {}
        self.errors = {}
        self.posts = []
        self.create_response = None
        self.comment_body_override = None
        self.comment_get = None
        self.meta = {"private": False, "archived": False}
        self.texts = {}  # workflow path -> text at the main head; default declares neither push nor schedule
        self.suites = {}  # push run id -> (check suite before, compare files) for push filters

    def __call__(self, method, path, payload=None, **_kwargs):
        if method == "POST" and "POST " + path in self.errors:
            raise self.errors["POST " + path]
        for prefix, error in self.errors.items():
            if method == "GET" and path.startswith(prefix):
                raise error
        if method == "POST":
            self.posts.append((path, payload))
            if path == f"repos/{REPO}/issues":
                if self.create_response is not None:
                    return self.create_response
                number = 900 + len(self.posts)
                self.issues[number] = issue_row(number, payload["title"], NEW, hb.BOT, payload["body"])
                return {"number": number, "html_url": f"https://github.com/{REPO}/issues/{number}"}
            number = int(path.split("/")[4])
            cid = 5000 + len(self.posts)
            body = self.comment_body_override or payload["body"]
            self.comments.setdefault(number, []).append({"id": cid, "body": body, "user": {"login": hb.BOT}})
            self.comment_get = {"id": cid, "body": body, "issue_url": f"{API}/issues/{number}",
                                "html_url": f"https://github.com/{REPO}/issues/{number}#issuecomment-{cid}"}
            return {"id": cid}
        if path == f"repos/{REPO}":
            return self.meta
        if path == f"repos/{REPO}/commits/main":
            return {"sha": "a" * 40, "commit": {"tree": {"sha": "c" * 40}}}
        if path.startswith(f"repos/{REPO}/contents/"):
            name = path.split("/contents/", 1)[1].split("?", 1)[0]
            data = self.texts.get(name, "on: [pull_request]\n")
            if data is None:
                raise ghi.Error("not_found_or_inaccessible")
            data = data.encode()
            return {"type": "file", "sha": ghi.git_blob_sha(data), "size": len(data), "encoding": "base64",
                    "content": base64.b64encode(data).decode()}
        if path.startswith(f"repos/{REPO}/check-suites/"):
            run_id = int(path.rsplit("/", 1)[1]) - 1000
            return {"before": self.suites[run_id][0], "after": "a" * 40, "head_branch": "main"}
        if path.startswith(f"repos/{REPO}/compare/"):
            run_id = next(key for key, (before, _) in self.suites.items() if before in path)
            return {"status": "ahead", "total_commits": 1, "commits": [{"sha": "a" * 40, "commit": {}}],
                    "files": [{"filename": name, "status": "modified"} for name in self.suites[run_id][1]]}
        if path.startswith(f"repos/{REPO}/pulls?"):
            return self.prs
        if path.startswith(f"repos/{REPO}/issues?"):
            return list(self.issues.values())
        if path.startswith(f"repos/{REPO}/actions/workflows?"):
            rows = self.workflows
            if rows is None:
                rows = [{"id": wid, "name": next(r["name"] for r in self.runs if r["workflow_id"] == wid),
                         "path": f".github/workflows/{wid}.yml", "state": "active"}
                        for wid in sorted({r["workflow_id"] for r in self.runs})]
            return {"total_count": len(rows), "workflows": rows}
        if path.startswith(f"repos/{REPO}/actions/workflows/"):
            wid = int(path.split("/")[5].split("?", 1)[0])
            if "/runs" not in path:
                return {"id": wid, "name": "CI", "path": f".github/workflows/{wid}.yml", "state": "active"}
            query = {key: values[0] for key, values in parse_qs(path.split("?", 1)[1]).items()}
            rows = [r for r in self.runs if r["workflow_id"] == wid
                    and all(r[field] == query[key] for key, field in (("status", "status"), ("event", "event"),
                                                                     ("branch", "head_branch"), ("head_sha", "head_sha"))
                            if key in query)]
            size = int(query["per_page"])
            offset = (int(query["page"]) - 1) * size
            return {"total_count": len(rows), "workflow_runs": rows[offset:offset + size]}
        if path.startswith(f"repos/{REPO}/actions/runs?"):
            return {"workflow_runs": self.runs}
        if path.startswith(f"repos/{REPO}/actions/runs/"):
            run_id = int(path.split("/")[5])
            if path.count("/") == 5:
                row = next(r for r in self.runs if r["id"] == run_id)
                return dict(row, check_suite_id=1000 + run_id)
            if "/attempts/" in path:
                return self.attempts[(run_id, int(path.rsplit("/", 1)[1]))]
            rows = self.artifacts.get(run_id, [])
            return {"total_count": len(rows), "artifacts": [
                {"id": a["id"], "name": a["name"], "expired": a.get("expired", False), "digest": None,
                 "size_in_bytes": 1, "created_at": NEW, "workflow_run": {"id": run_id, "head_sha": "a" * 40}}
                for a in rows]}
        if path.startswith(f"repos/{REPO}/issues/comments/"):
            return self.comment_get
        if "/comments?" in path:
            return self.comments.get(int(path.split("/")[4]), [])
        return self.issues[int(path.split("/")[4])]


class HeartbeatCase(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / "out" / "repo-heartbeat.json"
        self.files = {}

    def artifact_file(self, _repo, artifact_id, member, **_kwargs):
        self.assertEqual(member, "handoff.json")
        value = self.files[artifact_id]
        if isinstance(value, BaseException):
            raise value
        return value

    def run_main(self, *extra, write=True):
        argv = ["--repository", REPO, "--run-id", "77", "--output", str(self.output), *extra]
        if write:
            argv.append("--write")
        with ghi.request_stub(self.fake), ci_status.ghi.request_stub(self.fake), \
                mock.patch.object(ghi, "artifact_file", self.artifact_file), redirect_stdout(io.StringIO()):
            code = hb.main(argv, now=NOW)
        return code, json.loads(self.output.read_text(encoding="utf-8"))


class QuietAndFiling(HeartbeatCase):
    def test_healthy_repository_writes_nothing(self):
        self.fake.prs = [{"number": 1, "draft": False, "updated_at": NEW},
                         {"number": 2, "draft": True, "updated_at": OLD}]
        self.fake.issues = {3: issue_row(3, "fresh", NEW)}
        self.fake.runs = [run_row(10, 1, "success"), run_row(9, 1, "failure"),
                          run_row(11, 2, None, status="in_progress"),
                          run_row(12, 3, "failure", event="pull_request"),
                          run_row(13, 4, "cancelled"), run_row(8, 4, "success")]
        code, doc = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.posts, [])
        self.assertEqual(doc["schema"], "repo-heartbeat/1")
        self.assertEqual(doc["writes_used"], 0)
        self.assertEqual(doc["thresholds"], hb.DEFAULT_THRESHOLDS)
        for check in doc["checks"].values():
            self.assertEqual((check["state"], check["issue"], check["repair_route"]),
                             ("ok", {"action": "none"}, "issue"))
        self.assertEqual(doc["checks"]["main-failures"]["window"], {"workflows": 4, "complete": True})

    def test_failure_cancel_recovery_and_dedupe(self):
        failed = run_row(20, 1, "failure")
        cancelled = run_row(21, 1, "cancelled")
        self.fake.runs = [cancelled, failed]
        self.fake.artifacts = {20: [{"id": 300, "name": "failure-identity-handoff"}]}
        self.files = {300: receipt(20)}
        code, doc = self.run_main(write=False)
        main = doc["checks"]["main-failures"]
        self.assertEqual((code, main["state"], main["keys"]), (0, "anomaly", ["1:20"]))
        self.assertEqual(main["issue"]["action"], "planned_create")
        self.assertEqual(self.fake.posts, [])
        subject = main["subjects"][0]
        self.assertEqual(subject["cancelled_attempts"], [{"run_id": 21, "attempt": 1}])
        self.assertEqual(subject["handoff"]["state"], "found")
        self.assertTrue(subject["url"].endswith("/20/attempts/1"))
        _, doc = self.run_main()
        self.assertEqual(doc["checks"]["main-failures"]["issue"]["action"], "created")
        self.fake.runs = [run_row(22, 1, "cancelled"), cancelled, failed]
        _, doc = self.run_main()
        self.assertEqual(doc["checks"]["main-failures"]["issue"]["action"], "unchanged")
        self.assertEqual(len(self.fake.posts), 1)
        self.fake.runs = [run_row(23, 1, "success"), cancelled, failed]
        _, doc = self.run_main()
        main = doc["checks"]["main-failures"]
        self.assertEqual((main["state"], main["keys"], main["issue"]), ("ok", [], {"action": "none"}))
        self.assertEqual(len(self.fake.posts), 1)

    def test_cancel_only_and_window_exhaustion_are_quiet_but_distinct(self):
        for count, reason in ((2, "cancelled_only"), (15, "cancelled_only"), (16, "latest_run_not_in_pages")):
            with self.subTest(count=count):
                self.fake.runs = [run_row(n, 1, "cancelled") for n in range(count, 0, -1)]
                code, doc = self.run_main()
                main = doc["checks"]["main-failures"]
                self.assertEqual((code, main["state"], main["partial"]), (0, "unverifiable", True))
                self.assertEqual(main["unverified_workflows"][0]["reason"], reason)
                self.assertEqual(main["issue"], {"action": "none"})
                self.assertFalse(main["window"]["complete"])
                self.assertEqual(self.fake.posts, [])

    def test_cancelled_retry_uses_original_attempt_and_never_reannounces_run(self):
        failed = run_row(20, 1, "failure")
        self.fake.runs = [failed]
        self.fake.artifacts = {20: [{"id": 300, "name": "failure-identity-handoff"}]}
        self.files = {300: receipt(20)}
        _, doc = self.run_main()
        self.assertEqual(doc["checks"]["main-failures"]["issue"]["action"], "created")
        self.fake.attempts[(20, 1)] = failed
        self.fake.runs = [dict(failed, run_attempt=2, conclusion="cancelled")]
        _, doc = self.run_main()
        main = doc["checks"]["main-failures"]
        self.assertEqual((main["keys"], main["subjects"][0]["attempt"]), (["1:20"], 1))
        self.assertEqual(main["subjects"][0]["handoff"]["state"], "found")
        self.assertEqual(main["issue"]["action"], "unchanged")
        self.fake.runs = [dict(failed, run_attempt=3)]
        _, doc = self.run_main()
        main = doc["checks"]["main-failures"]
        self.assertEqual(main["subjects"][0]["handoff"]["reason"], "receipt_attempt_unverified")
        self.assertEqual(main["issue"]["action"], "unchanged")
        self.fake.runs = [dict(failed, run_attempt=4, conclusion="success")]
        _, doc = self.run_main()
        self.assertEqual(doc["checks"]["main-failures"]["state"], "ok")
        self.assertEqual(len(self.fake.posts), 1)

    def anomalies(self):
        self.fake.prs = [{"number": 4, "draft": False, "updated_at": OLD}]
        self.fake.issues = {5: issue_row(5, "old one"), 6: issue_row(6, "old two"),
                            7: issue_row(7, STALLED, OLD, hb.BOT, "unrelated")}
        self.fake.runs = [run_row(20, 1, "failure", name="CI @x"), run_row(21, 2, "timed_out", event="schedule")]
        self.fake.artifacts = {20: [{"id": 300, "name": "failure-identity-handoff"}]}
        self.files = {300: receipt(20)}

    def test_files_one_issue_per_check_then_comments_only_on_new_keys(self):
        self.anomalies()
        pileup = ("--thresholds", '{"issue_pileup_threshold": 2}')
        code, doc = self.run_main(*pileup)
        self.assertEqual(code, 0)
        self.assertEqual([path for path, _ in self.fake.posts], [f"repos/{REPO}/issues"] * 3)
        self.assertEqual([payload["title"] for _, payload in self.fake.posts],
                         [condition["title"] for condition in hb.CONDITIONS if condition["check"] != "missing-runs"])
        bodies = [payload["body"] for _, payload in self.fake.posts]
        self.assertTrue(all("@" not in body for body in bodies))
        self.assertIn("CI ＠x", bodies[0])
        self.assertIn("<!-- repo-heartbeat:main-failures -->", bodies[0])
        self.assertIn("<!-- repo-heartbeat-keys:main-failures:1:20,2:21 -->", bodies[0])
        self.assertIn("failure-identity-handoff は ready、診断 failure-identity-investigation", bodies[0])
        self.assertIn("申し送りは missing です", bodies[0])
        self.assertIn("観測した run: https://github.com/myon-bioinformatics/pilot/actions/runs/77", bodies[0])
        self.assertIn("14 日以上更新されていない", bodies[1])
        self.assertIn("30 日以上更新されていない open issue が 2 件以上", bodies[2])
        self.assertIn("#5（最終更新 2026-11-01T00:00:00Z）", bodies[2])
        self.assertNotIn("#7", bodies[2])
        self.assertEqual(doc["writes_used"], 3)
        self.assertEqual(doc["checks"]["issue-pileup"]["keys"], ["5", "6"])
        self.assertEqual(doc["checks"]["main-failures"]["issue"]["action"], "created")
        self.assertEqual(doc["checks"]["main-failures"]["subjects"][0]["handoff"]["sha256"], "b" * 64)

        # The next run finds its own issues and stays silent.
        self.fake.posts.clear()
        code, doc = self.run_main(*pileup)
        self.assertEqual(code, 0)
        self.assertEqual(self.fake.posts, [])
        self.assertEqual({c["issue"]["action"] for k, c in doc["checks"].items() if k != "missing-runs"}, {"unchanged"})

        # A new key adds exactly one comment; a plan-only run only plans it.
        self.fake.prs.append({"number": 8, "draft": False, "updated_at": OLD})
        code, doc = self.run_main(*pileup, write=False)
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "planned_comment")
        self.assertEqual(self.fake.posts, [])
        code, doc = self.run_main(*pileup)
        self.assertEqual(code, 0)
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "commented")
        self.assertEqual(len(self.fake.posts), 1)
        self.assertIn("repo-heartbeat-keys:stalled-prs:4,8", self.fake.posts[0][1]["body"])
        self.assertIn("gh-identity:repo-heartbeat.stalled-prs.", self.fake.posts[0][1]["body"])
        code, doc = self.run_main(*pileup)
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "unchanged")
        self.assertEqual(len(self.fake.posts), 1)

    def test_plan_only_and_per_run_cap(self):
        self.anomalies()
        pileup = ("--thresholds", '{"issue_pileup_threshold": 2}')
        code, doc = self.run_main(*pileup, write=False)
        self.assertEqual(code, 0)
        self.assertEqual({c["issue"]["action"] for k, c in doc["checks"].items() if k != "missing-runs"},
                         {"planned_create"})
        self.assertEqual(doc["checks"]["missing-runs"]["issue"], {"action": "none"})
        code, doc = self.run_main(*pileup, "--max-writes", "1")
        self.assertEqual(len(self.fake.posts), 1)
        self.assertEqual([doc["checks"][c]["issue"]["action"] for c in ("main-failures", "stalled-prs", "issue-pileup")],
                         ["created", "deferred_cap", "deferred_cap"])
        code, doc = self.run_main(*pileup, "--max-writes", "1")
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "created")
        # Both existing issues gain a new key; only the first fits the cap.
        self.fake.runs.append(run_row(19, 3, "failure"))
        self.fake.prs.append({"number": 8, "draft": False, "updated_at": OLD})
        code, doc = self.run_main(*pileup, "--max-writes", "1")
        self.assertEqual(doc["checks"]["main-failures"]["issue"]["action"], "commented")
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"], {"action": "deferred_cap", "number": 902})
        self.assertEqual(doc["writes_used"], 1)

    def test_existing_issue_without_marker_is_not_reused(self):
        self.fake.prs = [{"number": 4, "draft": False, "updated_at": OLD}]
        self.fake.issues = {7: issue_row(7, STALLED, NEW, hb.BOT, None)}
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "created")


    def test_keys_in_comments_by_others_do_not_silence_the_heartbeat(self):
        self.fake.prs = [{"number": 4, "draft": False, "updated_at": OLD}]
        self.fake.issues = {7: issue_row(7, STALLED, NEW, hb.BOT,
                                         "<!-- repo-heartbeat:stalled-prs -->\n<!-- repo-heartbeat-keys:stalled-prs:3 -->")}
        spoof = hb.keys_marker("stalled-prs", ["4"])
        self.fake.comments = {7: [{"id": 1, "body": spoof, "user": {"login": "someone"}},
                                  {"id": 2, "body": spoof, "user": None}]}
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "commented")
        self.assertEqual(len(self.fake.posts), 1)
        self.fake.comments[7].append({"id": 3, "body": spoof, "user": {"login": hb.BOT}})
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"]["action"], "unchanged")
        self.assertEqual(len(self.fake.posts), 1)


class WriteFailures(HeartbeatCase):
    def setUp(self):
        super().setUp()
        self.fake.prs = [{"number": 4, "draft": False, "updated_at": OLD}]

    def test_uncertain_create(self):
        self.fake.create_response = {}
        code, doc = self.run_main()
        self.assertEqual((code, doc["checks"]["stalled-prs"]["issue"]["action"]), (1, "write_uncertain"))

    def test_failed_create(self):
        self.fake.errors["POST " + f"repos/{REPO}/issues"] = ghi.Error("permission_or_rate_limit")
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"],
                         {"action": "write_failed", "reason": "permission_or_rate_limit"})
        self.assertEqual(code, 1)

    def test_unverified_comment(self):
        self.fake.issues = {7: issue_row(7, STALLED, NEW, hb.BOT,
                                         "<!-- repo-heartbeat:stalled-prs -->\n<!-- repo-heartbeat-keys:stalled-prs:3 -->")}
        self.fake.comment_body_override = "changed"
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["issue"],
                         {"action": "write_failed", "reason": "verification_mismatch", "number": 7})
        self.assertEqual(code, 1)


class Unverifiable(HeartbeatCase):
    def test_read_errors_are_never_healthy(self):
        self.fake.errors = {f"repos/{REPO}/pulls?": ghi.Error("gh_failed"),
                            f"repos/{REPO}/issues?": OSError("down"),
                            f"repos/{REPO}/actions/workflows": ghi.Error("operation_timeout")}
        code, doc = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual({k: (v["state"], v["reason"]) for k, v in doc["checks"].items()},
                         {"main-failures": ("unverifiable", "operation_timeout"),
                          "missing-runs": ("unverifiable", "operation_timeout"),
                          "stalled-prs": ("unverifiable", "gh_failed"),
                          "issue-pileup": ("unverifiable", "OSError")})

    def test_anomaly_without_issue_listing_is_not_filed(self):
        self.fake.errors = {f"repos/{REPO}/issues?": ghi.Error("gh_failed")}
        self.fake.runs = [run_row(20, 1, "failure")]
        code, doc = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(doc["checks"]["main-failures"]["issue"], {"action": "skipped", "reason": "dedupe_unavailable"})
        self.assertEqual(self.fake.posts, [])

    def test_incomplete_listings_and_bad_times(self):
        with mock.patch.object(ghi, "pull_requests", return_value={"complete": False}), \
                mock.patch.object(ghi, "issues", return_value={"complete": False}):
            code, doc = self.run_main()
        self.assertEqual(doc["checks"]["stalled-prs"]["reason"], "pull_request_listing_incomplete")
        self.assertEqual(doc["checks"]["issue-pileup"]["reason"], "issue_listing_incomplete")
        self.fake.prs = [{"number": 1, "draft": False, "updated_at": "2026-12-01T00:00:00"}]
        self.fake.issues = {2: issue_row(2, "x", "not a time")}
        code, doc = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(doc["checks"]["stalled-prs"]["reason"], "pull_request_time_unverified")
        self.assertEqual(doc["checks"]["issue-pileup"]["reason"], "issue_time_unverified")

    def test_announced_keys_belong_to_their_own_check(self):
        texts = [hb.keys_marker("issue-pileup", ["5"]), None, hb.keys_marker("stalled-prs", ["4", "8"])]
        self.assertEqual(hb.announced("stalled-prs", texts), {"4", "8"})
        self.assertEqual(hb.announced("main-failures", texts), set())

    def test_unreadable_workflows_are_recorded_without_failing_the_job(self):
        self.fake.runs = [run_row(10, 1, "success"), run_row(11, 2, "failure")]
        self.fake.errors = {f"repos/{REPO}/actions/workflows/1/runs": ghi.Error("operation_timeout")}
        code, doc = self.run_main()
        self.assertEqual(code, 0)
        main = doc["checks"]["main-failures"]
        self.assertEqual((main["state"], main["issue"]["action"], main["partial"]), ("anomaly", "created", True))
        self.assertEqual(main["unverified_workflows"],
                         [{"workflow_id": 1, "workflow": ".github/workflows/1.yml", "reason": "operation_timeout"}])
        self.fake.runs = [run_row(10, 1, "success")]
        self.fake.posts.clear()
        code, doc = self.run_main()
        main = doc["checks"]["main-failures"]
        self.assertEqual(code, 0)
        self.assertEqual((main["state"], main["reason"], main["partial"]),
                         ("unverifiable", "workflow_runs_unverified", True))
        self.assertEqual(main["window"], {"workflows": 1, "complete": False})
        self.assertEqual(self.fake.posts, [])

    def test_workflow_listing_failures_are_recorded_without_failing_the_job(self):
        self.fake.errors = {f"repos/{REPO}/actions/workflows?": ghi.Error("bytes_limit")}
        code, doc = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual((doc["checks"]["main-failures"]["state"], doc["checks"]["main-failures"]["reason"]),
                         ("unverifiable", "bytes_limit"))
        with mock.patch.object(ghi, "workflows", return_value={"complete": False, "workflows": []}):
            code, doc = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(doc["checks"]["main-failures"]["reason"], "workflow_listing_incomplete")


class LatestMainRun(HeartbeatCase):
    def lookup(self, pages):
        self.pages = list(pages)
        self.paths = []

        def request(method, path, **_kwargs):
            self.paths.append(path)
            value = self.pages.pop(0)
            if isinstance(value, BaseException):
                raise value
            return value

        with mock.patch.object(ghi, "request", request):
            return hb.latest_main_run(REPO, 7)

    def run_(self, run_id, **extra):
        row = {"id": run_id, "workflow_id": 7, "head_branch": "main", "status": "completed",
               "event": "push", "conclusion": "success", "run_attempt": 1, "head_sha": "a" * 40}
        row.update(extra)
        return row

    def test_incomplete_identity_cannot_prove_recovery(self):
        for fields in ({"head_sha": None}, {"head_sha": "a" * 39}, {"head_sha": "z" * 40},
                       {"event": " "}, {"event": []}):
            with self.subTest(fields=fields):
                rows = [self.run_(2, **fields), self.run_(1, conclusion="failure")]
                self.assertEqual(self.lookup([{"workflow_runs": rows}]),
                                 (None, "run_identity_unverified"))

    def test_pages_and_skips(self):
        found = self.lookup([{"workflow_runs": [self.run_(1, event="pull_request"), self.run_(2)]}])
        self.assertEqual(found[0]["id"], 2)
        self.assertEqual(self.paths, [f"repos/{REPO}/actions/workflows/7/runs"
                                      "?branch=main&status=completed&per_page=5&page=1"])
        prs = [self.run_(n, event="dynamic") for n in range(1, 6)]
        found = self.lookup([{"workflow_runs": prs}, {"workflow_runs": [self.run_(9)]}])
        self.assertEqual(found[0]["id"], 9)
        self.assertTrue(self.paths[1].endswith("page=2"))
        self.assertEqual(self.lookup([{"workflow_runs": [self.run_(n, event="dynamic")
                                                        for n in range(start, start + 5)]}
                                      for start in (11, 6, 1)]), (None, "latest_run_not_in_pages"))
        self.assertEqual(self.lookup([{"workflow_runs": []}]), (None, None))

    def test_cancellation_looks_back_across_pages_without_crossing_success(self):
        cancels = [self.run_(n, conclusion="cancelled") for n in range(10, 5, -1)]
        for conclusion in ("failure", "timed_out", "startup_failure", "success"):
            with self.subTest(conclusion=conclusion):
                row, reason = self.lookup([{"workflow_runs": cancels},
                                           {"workflow_runs": [self.run_(5, conclusion=conclusion),
                                                              self.run_(4, conclusion="failure")]}])
                self.assertIsNone(reason)
                self.assertEqual((row["id"], row["conclusion"]), (5, conclusion))
                self.assertEqual(len(row["cancelled_attempts"]), 5)
                self.assertEqual(len(self.paths), 2)

    def test_retry_success_failure_and_shared_read_budget(self):
        for conclusion in ("success", "failure"):
            with self.subTest(conclusion=conclusion):
                row, reason = self.lookup([{"workflow_runs": [self.run_(9, run_attempt=2, conclusion="cancelled"),
                                                               self.run_(8, conclusion="failure")]},
                                           self.run_(9, conclusion=conclusion)])
                self.assertIsNone(reason)
                self.assertEqual((row["id"], row["run_attempt"], row["conclusion"]), (9, 1, conclusion))
                self.assertTrue(self.paths[1].endswith("/9/attempts/1"))
        # One list and two exact-attempt reads, never a fourth API request.
        found = self.lookup([{"workflow_runs": [self.run_(9, run_attempt=4, conclusion="cancelled")]},
                             self.run_(9, run_attempt=3, conclusion="cancelled"),
                             self.run_(9, run_attempt=2, conclusion="cancelled")])
        self.assertEqual(found, (None, "run_attempt_window_exhausted"))
        self.assertEqual(len(self.paths), hb.MAX_RUN_PAGES)
        # Failed lookup cannot be bypassed by the older run on the same page.
        found = self.lookup([{"workflow_runs": [self.run_(9, run_attempt=2, conclusion="cancelled"),
                                                self.run_(8, conclusion="failure")]}, ghi.Error("bytes_limit")])
        self.assertEqual(found, (None, "bytes_limit"))
        for prior in (self.run_(9, conclusion="failure", head_sha="b" * 40),
                      self.run_(9, conclusion="failure", workflow_id=8),
                      self.run_(9, conclusion="failure", status="in_progress")):
            with self.subTest(prior=prior):
                self.assertEqual(self.lookup([{"workflow_runs": [self.run_(9, run_attempt=2, conclusion="cancelled")]},
                                              prior]), (None, "run_attempt_identity_unverified"))
        # A cancelled first attempt also permits looking at older distinct runs.
        row, reason = self.lookup([{"workflow_runs": [self.run_(9, run_attempt=2, conclusion="cancelled"),
                                                       self.run_(8, conclusion="failure")]},
                                   self.run_(9, conclusion="cancelled")])
        self.assertIsNone(reason)
        self.assertEqual(row["id"], 8)
        self.assertEqual(len(row["cancelled_attempts"]), 2)

    def test_incomplete_or_unknown_history_is_not_recovery(self):
        cancelled = self.run_(9, conclusion="cancelled")
        self.assertEqual(self.lookup([{"total_count": 2, "workflow_runs": [cancelled]}]),
                         (None, "run_listing_incomplete"))
        self.assertEqual(self.lookup([{"workflow_runs": [self.run_(9, conclusion="neutral"),
                                                         self.run_(8, conclusion="failure")]}]),
                         (None, "run_conclusion_unverified"))
        self.assertEqual(self.lookup([{"workflow_runs": [dict(cancelled, run_attempt=None)]}]),
                         (None, "run_identity_unverified"))
        full = [self.run_(n, conclusion="cancelled") for n in range(9, 4, -1)]
        self.assertEqual(self.lookup([{"workflow_runs": full}, {"workflow_runs": [full[-1]]}]),
                         (None, "run_listing_changed"))

    def test_unreadable_or_unverified_listings(self):
        self.assertEqual(self.lookup([ghi.Error("bytes_limit")]), (None, "bytes_limit"))
        self.assertEqual(self.lookup([[]]), (None, "invalid_run_listing"))
        self.assertEqual(self.lookup([{"workflow_runs": None}]), (None, "invalid_run_listing"))
        for bad in ("x", self.run_(1, workflow_id=8), self.run_(1, head_branch="topic"),
                    self.run_(1, status="in_progress"), dict(self.run_(1), id="1")):
            with self.subTest(bad=bad):
                self.assertEqual(self.lookup([{"workflow_runs": [bad]}]), (None, "run_identity_unverified"))

    def test_deleted_and_dynamic_workflows_are_not_looked_up(self):
        self.fake.workflows = [{"id": 3, "name": "old", "path": ".github/workflows/old.yml", "state": "deleted"},
                               {"id": 4, "name": "Dependabot", "path": "dynamic/dependabot/update-graph",
                                "state": "active"}]
        code, doc = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(doc["checks"]["main-failures"]["window"], {"workflows": 0, "complete": True})

    def test_when(self):
        self.assertIsNone(hb.when(None))
        self.assertIsNone(hb.when("nope"))
        self.assertIsNone(hb.when("2026-12-01T00:00:00"))
        self.assertEqual(hb.when(OLD), datetime(2026, 11, 1, tzinfo=timezone.utc))


class Handoff(HeartbeatCase):
    def handoff(self, artifacts=None, files=None, error=None, *, attempt=1):
        self.fake.artifacts = {20: artifacts or []}
        self.files = files or {}
        self.fake.errors = {} if error is None else {f"repos/{REPO}/actions/runs/20/artifacts": error}
        with ghi.request_stub(self.fake), mock.patch.object(ghi, "artifact_file", self.artifact_file):
            return hb.handoff(REPO, 20, "failure-identity-handoff", attempt=attempt)

    def test_states(self):
        one = [{"id": 300, "name": "failure-identity-handoff"}]
        self.assertEqual(self.handoff(), {"state": "missing", "reason": None})
        self.assertEqual(self.handoff(error=ghi.Error("gh_failed")), {"state": "unavailable", "reason": "gh_failed"})
        self.assertEqual(self.handoff(one * 2)["state"], "ambiguous")
        self.assertEqual(self.handoff([dict(one[0], expired=True)])["state"], "expired")
        self.assertEqual(self.handoff(one, {300: ghi.Error("artifact_expired")}),
                         {"state": "unavailable", "reason": "artifact_expired"})
        for bad in ({"complete": False, "text": None, "sha256": None},
                    {"complete": True, "text": None, "sha256": None},
                    {"complete": True, "text": "{", "sha256": "c"},
                    receipt(21), receipt(20, schema="other"), receipt(20, repository="x/y")):
            with self.subTest(bad=bad):
                self.assertEqual(self.handoff(one, {300: bad})["state"], "unreadable")
        found = self.handoff(one, {300: receipt(20, investigation_artifact=None, status="needs_evidence")})
        self.assertEqual((found["state"], found["receipt_status"]), ("found", "needs_evidence"))
        with mock.patch.object(ghi, "artifacts", return_value={"complete": False, "artifacts": []}):
            self.assertEqual(hb.handoff(REPO, 20, "x", attempt=1), {"state": "unavailable", "reason": "artifact_listing_incomplete"})

    def test_receipt_must_belong_to_selected_attempt(self):
        one = [{"id": 300, "name": "failure-identity-handoff"}]
        for attempt in (None, "1", "3"):
            with self.subTest(attempt=attempt):
                result = self.handoff(one, {300: receipt(20, attempt=attempt)}, attempt=2)
                self.assertEqual((result["state"], result["reason"]),
                                 ("unreadable", "receipt_attempt_unverified"))
        self.assertEqual(self.handoff(one, {300: receipt(20, attempt="2")}, attempt=2)["state"], "found")

    def test_found_without_diagnosis_is_described(self):
        subject = {"workflow": "CI", "run_id": 1, "url": "u", "conclusion": "failure", "head_sha": "a",
                   "handoff": {"state": "found", "receipt_status": "partial", "investigation_artifact": None}}
        self.assertTrue(hb.describe("main-failures", subject, "h").endswith("h は partial、診断 なし"))


class Arguments(HeartbeatCase):
    def test_rejections(self):
        base = ["--repository", REPO, "--run-id", "1", "--output", "x"]
        for extra in (["--max-writes", "6"], ["--max-writes", "0"], ["--thresholds", "{"],
                      ["--thresholds", "[]"], ["--thresholds", '{"energy_rise_percent": 5}'],
                      ["--thresholds", '{"stalled_pr_days": 0}'], ["--thresholds", '{"stalled_pr_days": true}']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                hb.parse(base + extra)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            hb.parse(["--repository", "not-a-repo", "--run-id", "1", "--output", "x"])
        self.assertEqual(hb.parse(base + ["--thresholds", '{"stalled_pr_days": 21}']).thresholds,
                         {**hb.DEFAULT_THRESHOLDS, "stalled_pr_days": 21})

    def test_script_entry_uses_argv_and_clock(self):
        argv = ["repo_heartbeat.py", "--repository", REPO, "--run-id", "5", "--output", str(self.output)]
        with ghi.request_stub(self.fake), ci_status.ghi.request_stub(self.fake), mock.patch.object(sys, "argv", argv), \
                redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(str(ROOT / "scripts/repo_heartbeat.py"), run_name="__main__")
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn("stalled-prs: ok / none", out.getvalue())
        self.assertFalse(json.loads(self.output.read_text(encoding="utf-8"))["write"])


PUSH = "on:\n  push:\n    branches: [main]\n"
PATHS = "on:\n  push:\n    branches: [main]\n    paths:\n      - 'src/**'\n"
DAILY = "on:\n  schedule:\n    - cron: '0 6 * * *'  # daily, the owner's choice\n"
HOURLY = "on:\n  schedule:\n    - cron: '0 * * * *'\n"


def workflow_row(wid, state="active"):
    return {"id": wid, "name": f"W{wid}", "path": f".github/workflows/{wid}.yml", "state": state}


class ExpectedRuns(HeartbeatCase):
    """#502: the scheduled caller establishes trigger facts, grace and the schedule occurrence."""

    def setUp(self):
        super().setUp()
        self.fake.workflows = [workflow_row(1), workflow_row(2)]
        self.fake.texts = {".github/workflows/1.yml": PUSH, ".github/workflows/2.yml": PUSH}
        self.fake.runs = [run_row(10, 1, "success")]  # the push of the head reached workflow 1

    def missing(self, *extra):
        code, doc = self.run_main(*extra, write=False)
        self.assertEqual(code, 0)
        return doc["checks"]["missing-runs"]

    def test_normal_push_is_quiet_and_records_the_head(self):
        self.fake.runs.append(run_row(11, 2, "success"))
        check = self.missing()
        self.assertEqual((check["state"], check["issue"]), ("ok", {"action": "none"}))
        self.assertEqual(check["head"], {"sha": "a" * 40, "tree": "c" * 40, "push_run_id": 10,
                                         "push_delivery": "observed"})
        self.assertEqual(check["grace_seconds"], {"push": 3600, "schedule": 7200})
        self.assertEqual({(o["workflow_id"], o["state"], o["reason"]) for o in check["observations"]},
                         {(1, "success", "main_run_observed"), (2, "success", "main_run_observed")})

    def test_missing_push_run_after_grace_is_filed_once(self):
        check = self.missing()
        self.assertEqual((check["state"], check["keys"], check["issue"]["action"]),
                         ("anomaly", ["2:10"], "planned_create"))
        self.assertEqual(check["subjects"][0]["reason"], "expected_run_missing")
        code, doc = self.run_main()
        self.assertEqual(doc["checks"]["missing-runs"]["issue"]["action"], "created")
        body = self.fake.posts[0][1]["body"]
        self.assertIn("<!-- repo-heartbeat-keys:missing-runs:2:10 -->", body)
        self.assertIn("push 60 分・schedule 120 分", body)
        self.assertIn("expected_run_missing", body)
        _, doc = self.run_main()
        self.assertEqual(doc["checks"]["missing-runs"]["issue"]["action"], "unchanged")
        self.assertEqual(len(self.fake.posts), 1)

    def test_within_grace_and_explicit_threshold(self):
        recent = "2026-12-12T11:30:00Z"
        self.fake.runs = [dict(run_row(10, 1, "success"), created_at=recent)]
        self.assertEqual(self.missing()["state"], "ok")
        self.assertIn((2, "pending", "within_grace"),
                      {(o["workflow_id"], o["state"], o["reason"]) for o in self.missing()["observations"]})
        check = self.missing("--thresholds", '{"push_grace_minutes": 20}')
        self.assertEqual((check["state"], check["keys"]), ("anomaly", ["2:10"]))

    def test_paths_filter_uses_the_delivered_push_diff(self):
        self.fake.texts[".github/workflows/2.yml"] = PATHS
        self.fake.suites = {10: ("b" * 40, ["docs/readme.md"])}
        check = self.missing()
        self.assertEqual(check["state"], "ok")
        self.assertIn((2, "not_applicable", "trigger_not_expected"),
                      {(o["workflow_id"], o["state"], o["reason"]) for o in check["observations"]})
        self.fake.suites = {10: ("b" * 40, ["docs/readme.md", "src/app.py"])}
        self.assertEqual(self.missing()["keys"], ["2:10"])

    def test_unproven_delivery_or_filters_stay_unverifiable(self):
        self.fake.texts[".github/workflows/2.yml"] = PATHS
        self.fake.errors = {f"repos/{REPO}/check-suites/": ghi.Error("permission_or_rate_limit")}
        check = self.missing()
        self.assertEqual((check["state"], check["partial"], check["issue"]), ("unverifiable", True, {"action": "none"}))
        self.assertEqual(check["unverified_workflows"],
                         [{"workflow_id": 2, "workflow": ".github/workflows/2.yml", "event": "push",
                           "reason": "push_filters_unverified"}])
        # A GITHUB_TOKEN (bot) push starts no push run anywhere: never a confirmed gap.
        self.fake.errors = {}
        self.fake.runs = [run_row(10, 1, "success", event="schedule")]
        check = self.missing()
        self.assertEqual(check["state"], "unverifiable")
        self.assertEqual({u["reason"] for u in check["unverified_workflows"]}, {"push_delivery_unverified"})
        self.assertEqual(check["head"]["push_delivery"], "push_delivery_unverified")

    def test_all_cancelled_push_run_is_missing_verification(self):
        self.fake.runs.append(run_row(11, 2, "cancelled"))
        check = self.missing()
        self.assertEqual((check["state"], check["keys"]), ("anomaly", ["2:10"]))
        self.assertEqual(check["subjects"][0]["reason"], "required_verification_missing")

    def test_api_denial_and_partial_reads_are_unverifiable(self):
        self.fake.errors = {f"repos/{REPO}/commits/main": ghi.Error("permission_or_rate_limit")}
        check = self.missing()
        self.assertEqual((check["state"], check["reason"], check["partial"]),
                         ("unverifiable", "permission_or_rate_limit", True))
        # ci_status reads through its own gh_identity copy, so its errors are that copy's.
        self.fake.errors = {f"repos/{REPO}/actions/workflows/2/runs?per_page=100": ci_status.ghi.Error("operation_timeout")}
        check = self.missing()
        self.assertEqual(check["state"], "unverifiable")
        self.assertIn({"workflow_id": 2, "workflow": ".github/workflows/2.yml", "event": "push",
                       "reason": "observation_scope_unverified"}, check["unverified_workflows"])
        self.fake.errors = {f"repos/{REPO}/contents/.github/workflows/2.yml": ghi.Error("operation_timeout")}
        self.assertIn({"workflow_id": 2, "workflow": ".github/workflows/2.yml", "reason": "operation_timeout"},
                      self.missing()["unverified_workflows"])

    def test_scope_and_absent_files(self):
        self.fake.texts[".github/workflows/2.yml"] = None
        check = self.missing()
        self.assertEqual(check["state"], "ok")
        self.assertIn((2, "not_applicable", "workflow_file_absent"),
                      {(o["workflow_id"], o["state"], o["reason"]) for o in check["observations"]})
        for meta in ({"private": True, "archived": False}, {"private": False, "archived": True}):
            with self.subTest(meta=meta):
                self.fake.meta = meta
                check = self.missing()
                self.assertEqual((check["state"], check["reason"]), ("ok", "out_of_scope"))

    def schedule(self, *runs, text=DAILY, state="active", extra=()):
        self.fake.workflows = [workflow_row(3, state)]
        self.fake.texts = {".github/workflows/3.yml": text}
        self.fake.runs = [dict(run_row(run_id, 3, conclusion, event="schedule"), created_at=created, **more)
                          for run_id, conclusion, created, more in runs]
        return self.missing(*extra)

    def test_schedule_occurrence_is_matched_by_its_exact_run(self):
        check = self.schedule((30, "success", "2026-12-12T06:04:00Z", {}),
                              (29, "success", "2026-12-11T06:03:00Z", {}))
        self.assertEqual(check["state"], "ok")
        self.assertEqual([(o["event"], o["state"], o["run_id"]) for o in check["observations"]],
                         [("schedule", "success", 30)])
        check = self.schedule((30, "cancelled", "2026-12-12T06:04:00Z", {}))
        self.assertEqual((check["state"], check["keys"]), ("anomaly", ["3:30"]))
        self.assertEqual(check["subjects"][0]["reason"], "required_verification_missing")

    def test_schedule_without_a_unique_occurrence_run_is_unverifiable(self):
        cases = {"occurrence_run_unverified": [(29, "success", "2026-12-11T06:03:00Z", {})],
                 "occurrence_ambiguous": [(30, "success", "2026-12-12T06:04:00Z", {}),
                                          (31, "success", "2026-12-12T07:10:00Z", {})],
                 "occurrence_head_mismatch": [(30, "success", "2026-12-12T06:04:00Z", {"head_sha": "d" * 40})]}
        for reason, runs in cases.items():
            with self.subTest(reason=reason):
                check = self.schedule(*runs)
                self.assertEqual((check["state"], check["issue"]), ("unverifiable", {"action": "none"}))
                self.assertEqual(check["unverified_workflows"][0]["reason"], reason)
        check = self.schedule((30, "success", "2026-12-12T11:01:00Z", {}), text=HOURLY)
        self.assertEqual(check["unverified_workflows"][0]["reason"], "occurrence_windows_overlap")
        check = self.schedule((30, "success", "2026-12-12T11:01:00Z", {}), text=HOURLY,
                              extra=("--thresholds", '{"schedule_grace_minutes": 30}'))
        self.assertEqual([(o["state"], o["run_id"]) for o in check["observations"]], [("success", 30)])

    def test_schedule_disabled_by_inactivity_is_reported(self):
        check = self.schedule(state="disabled_inactivity")
        self.assertEqual((check["state"], check["keys"]), ("anomaly", ["3:0"]))
        self.assertEqual(check["subjects"][0]["reason"], "schedule_disabled_inactivity")
        self.assertEqual(self.schedule(state="disabled_manually")["observations"], [])


class TriggerFacts(unittest.TestCase):
    def test_filter_patterns(self):
        for patterns, value, expected in ((["main"], "main", True), (["releases/**"], "main", False),
                                          (["**", "!main"], "main", False), (["src/**"], "src/a/b.py", True),
                                          (["*.md"], "docs/a.md", False), (["**.md"], "docs/a.md", True),
                                          (["v[12].?"], "v1.", True), (["(["], "x", None)):
            with self.subTest(patterns=patterns, value=value):
                self.assertEqual(hb.filter_match(patterns, value), expected)

    def test_push_trigger(self):
        files = lambda: ["src/a.py"]  # noqa: E731
        for filters, expected in (({}, (True, True)), ({"branches-ignore": ["main"]}, (False, True)),
                                  ({"tags": ["v*"]}, (False, True)), ({"paths-ignore": ["src/**"]}, (True, False)),
                                  ({"branches": ["main"], "branches-ignore": ["x"]}, (None, None))):
            with self.subTest(filters=filters):
                self.assertEqual(hb.push_trigger({"filters": filters, "complete": True}, files), expected)
        self.assertEqual(hb.push_trigger({"filters": {}, "complete": False}, files), (None, None))
        self.assertEqual(hb.push_trigger({"filters": {"paths": ["src/**"]}, "complete": True}, lambda: None),
                         (True, None))

    def test_cron_and_window(self):
        self.assertIsNone(hb.cron_fields("0 6 * * MON"))
        self.assertIsNone(hb.cron_fields("61 * * * *"))
        weekly = hb.cron_fields("7 15 * * 0")
        self.assertTrue(hb.cron_hit(weekly, datetime(2026, 12, 13, 15, 7, tzinfo=timezone.utc)))
        self.assertFalse(hb.cron_hit(weekly, datetime(2026, 12, 14, 15, 7, tzinfo=timezone.utc)))
        either = hb.cron_fields("0 0 1 * 1")  # day 1 or Monday
        self.assertTrue(hb.cron_hit(either, datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)))
        self.assertTrue(hb.cron_hit(either, datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)))
        self.assertEqual(hb.schedule_window(["0 6 * * *"], NOW, 7200),
                         {"scheduled_at": "2026-12-12T06:00:00Z", "window_end": "2026-12-12T08:00:00Z",
                          "previous_window_end": "2026-12-11T08:00:00Z", "next_scheduled_at": "2026-12-13T06:00:00Z"})
        self.assertIsNone(hb.schedule_window(["0 0 1 1 *"], NOW, 7200))
        self.assertIsNone(hb.schedule_window(["bad"], NOW, 7200))


class WorkflowContract(unittest.TestCase):
    def test_reusable_workflow_is_called_from_each_repository_with_minimal_permissions(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("  workflow_call:\n", text)
        for forbidden in ("workflow_dispatch", "schedule:", "pull_request_target", "ref: main", "contents: write"):
            self.assertNotIn(forbidden, text)
        permissions = text.split("\npermissions:\n", 1)[1].split("\n\n", 1)[0].split("\n")
        self.assertEqual(permissions, ["  contents: read", "  actions: read", "  issues: write", "  pull-requests: read"])
        self.assertIn("repository: ${{ job.workflow_repository }}", text)
        self.assertIn("ref: ${{ job.workflow_sha }}", text)
        self.assertIn("python -S shared-heartbeat/scripts/repo_heartbeat.py", text)
        # The expected-run classifiers come from the same pinned parent commit.
        for name in ("/tools/ci_status.py", "/tools/fleet_records.py", "/vendor/queryu.py"):
            self.assertIn(f"            {name}\n", text)
        self.assertIn("PYTHONPATH: shared-heartbeat/vendor:shared-heartbeat/tools:", text)
        self.assertIn("${{ inputs.write && '--write' || '' }}", text)
        for line in text.splitlines():
            if "uses: " in line:
                self.assertRegex(line.split("@", 1)[1], r"^[0-9a-f]{40} # v\d")


if __name__ == "__main__":
    unittest.main()
