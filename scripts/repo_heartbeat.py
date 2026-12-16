#!/usr/bin/env python3
"""Per-repository scheduled heartbeat: stalled PRs, piled-up issues and failures on main.

The parent's reusable-repo-heartbeat.yml fetches this file into each repository's
own scheduled CI; nothing here walks the fleet. GitHub reads and writes go through
the vendored gh_identity. A failed main run is described with the
ci-failure-handoff/1 receipt that the parent collector and Err-o-RoadRunner already
attached to that run; this file never diagnoses it again. Each check owns at most
one open issue, found by its title and marker. A comment is added only when keys
appear that the issue has not announced yet; otherwise nothing is written.
"""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

import gh_identity as ghi
import heartbeat_energy as energy

SCHEMA = "repo-heartbeat/1"
BOT = "github-actions[bot]"
MAX_WRITES = 5
# Thresholds are constants here; a caller overrides them with --thresholds JSON.
DEFAULT_THRESHOLDS = {"stalled_pr_days": 14, "issue_stale_days": 30, "issue_pileup_threshold": 10,
                      "ci_energy_rise_percent": 20}
FAILED = ("failure", "timed_out", "startup_failure")
SKIPPED_EVENTS = ("pull_request", "pull_request_target", "dynamic")
KEYS = re.compile(r"<!-- repo-heartbeat-keys:([a-z-]+):([0-9:,]*) -->")


def marker(check):
    return f"<!-- repo-heartbeat:{check} -->"


def keys_marker(check, keys):
    return f"<!-- repo-heartbeat-keys:{check}:{','.join(keys)} -->"


def announced(check, texts):
    seen = set()
    for text in texts:
        for name, values in KEYS.findall(text or ""):
            if name == check:
                seen.update(value for value in values.split(",") if value)
    return seen


def when(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def unverifiable(reason):
    return {"state": "unverifiable", "reason": reason, "subjects": [], "keys": []}


def observed(subjects, keys, anomaly):
    return {"state": "anomaly" if anomaly else "ok", "reason": None, "subjects": subjects, "keys": keys}


def failure_code(error):
    return getattr(error, "code", None) or type(error).__name__


def observe_stalled_prs(context):
    repo, now, days = context["repository"], context["now"], context["thresholds"]["stalled_pr_days"]
    try:
        listing = ghi.pull_requests(repo, "open", max_items=1000, max_pages=10)
    except (ghi.Error, OSError) as error:
        return unverifiable(failure_code(error))
    if not listing["complete"]:
        return unverifiable("pull_request_listing_incomplete")
    cutoff = now - timedelta(days=days)
    subjects = []
    for row in listing["pull_requests"]:
        updated = when(row["updated_at"])
        if updated is None:
            return unverifiable("pull_request_time_unverified")
        if not row["draft"] and updated <= cutoff:
            subjects.append({"number": row["number"], "updated_at": row["updated_at"]})
    subjects.sort(key=lambda row: row["number"])
    return observed(subjects, [str(row["number"]) for row in subjects], bool(subjects))


def list_issues(repo):
    try:
        listing = ghi.issues(repo, "open", max_items=1000, max_pages=10)
    except (ghi.Error, OSError) as error:
        return None, failure_code(error)
    if not listing["complete"]:
        return None, "issue_listing_incomplete"
    return listing["issues"], None


def observe_issue_pileup(context):
    rows, now = context["issues"], context["now"]
    days, threshold = context["thresholds"]["issue_stale_days"], context["thresholds"]["issue_pileup_threshold"]
    if rows is None:
        return unverifiable(context["issue_reason"])
    cutoff = now - timedelta(days=days)
    subjects = []
    for row in rows:
        if row["author"] == BOT and row["title"] in TITLES:
            continue
        updated = when(row["updated_at"])
        if updated is None:
            return unverifiable("issue_time_unverified")
        if updated <= cutoff:
            subjects.append({"number": row["number"], "updated_at": row["updated_at"]})
    subjects.sort(key=lambda row: row["number"])
    return observed(subjects, [str(row["number"]) for row in subjects], len(subjects) >= threshold)


def handoff(repo, run_id, name, *, attempt):
    """Route to the existing receipt; its report belongs to Err-o-RoadRunner."""
    try:
        listing = ghi.artifacts(repo, run_id)
    except (ghi.Error, OSError) as error:
        return {"state": "unavailable", "reason": failure_code(error)}
    matches = [row for row in listing["artifacts"] if row["name"] == name]
    if not matches:
        return {"state": "missing" if listing["complete"] else "unavailable",
                "reason": None if listing["complete"] else "artifact_listing_incomplete"}
    if len(matches) > 1:
        return {"state": "ambiguous", "reason": "duplicate_artifact_name"}
    artifact = matches[0]
    if artifact["expired"]:
        return {"state": "expired", "reason": None, "artifact_id": artifact["artifact_id"]}
    try:
        member = ghi.artifact_file(repo, artifact["artifact_id"], "handoff.json", max_bytes=1_000_000)
    except (ghi.Error, OSError) as error:
        return {"state": "unavailable", "reason": failure_code(error)}
    try:
        doc = json.loads(member["text"]) if member["complete"] and member["text"] is not None else None
    except ValueError:
        doc = None
    if (not isinstance(doc, dict) or doc.get("schema") != "ci-failure-handoff/1"
            or doc.get("repository") != repo or str(doc.get("run_id")) != str(run_id)):
        return {"state": "unreadable", "reason": "receipt_identity_unverified",
                "artifact_id": artifact["artifact_id"]}
    if str(doc.get("attempt")) != str(attempt):
        return {"state": "unreadable", "reason": "receipt_attempt_unverified",
                "artifact_id": artifact["artifact_id"]}
    return {"state": "found", "reason": None, "artifact_id": artifact["artifact_id"],
            "sha256": member["sha256"], "receipt_status": doc.get("status"),
            "investigation_artifact": doc.get("investigation_artifact")}


RUN_PAGE = 5  # Latest runs of one workflow on main; a few KB, far below gh_identity's limits.
MAX_RUN_PAGES = 3  # Shared cap on listing pages and exact-attempt reads per workflow.
MAX_WORKFLOWS = 200


def latest_main_run(repo, workflow_id):
    """Newest decisive completed main run, in API run order and descending attempt order.

    Cancellation neither proves recovery nor constitutes a failure. A previous
    attempt of a cancelled retry must be checked before moving to an older run.
    The existing three-read budget covers both listing pages and attempt reads.
    Returns (run, None), or (None, reason) if a verdict cannot be established.
    """
    reads_left = MAX_RUN_PAGES
    cancelled = []
    seen = set()
    total = None
    for page in range(1, MAX_RUN_PAGES + 1):
        if not reads_left:
            break
        reads_left -= 1
        try:
            data = ghi.request("GET", f"repos/{repo}/actions/workflows/{workflow_id}/runs"
                                      f"?branch=main&status=completed&per_page={RUN_PAGE}&page={page}")
        except (ghi.Error, OSError) as error:
            return None, failure_code(error)
        rows = data.get("workflow_runs") if isinstance(data, dict) else None
        if not isinstance(rows, list) or len(rows) > RUN_PAGE:
            return None, "invalid_run_listing"
        count = data.get("total_count")
        if type(count) is int:
            if count < len(seen) + len(rows) or (total is not None and count != total):
                return None, "run_listing_changed"
            total = count
        for row in rows:
            if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] < 1
                    or row.get("workflow_id") != workflow_id or row.get("head_branch") != "main"
                    or row.get("status") != "completed"):
                return None, "run_identity_unverified"
            if row["id"] in seen:
                return None, "run_listing_changed"
            seen.add(row["id"])
            if not isinstance(row.get("event"), str) or not row["event"].strip():
                return None, "run_identity_unverified"
            if row["event"] in SKIPPED_EVENTS:
                continue
            attempt = row.get("run_attempt")
            if (type(attempt) is not int or attempt < 1
                    or not isinstance(row.get("head_sha"), str)
                    or not re.fullmatch(r"[0-9a-f]{40}", row["head_sha"])):
                return None, "run_identity_unverified"
            conclusion = row.get("conclusion")
            while conclusion == "cancelled":
                cancelled.append({"run_id": row["id"], "attempt": attempt})
                if attempt == 1:
                    break
                if not reads_left:
                    return None, "run_attempt_window_exhausted"
                reads_left -= 1
                attempt -= 1
                try:
                    prior = ghi.run(repo, row["id"], attempt=attempt)
                except (ghi.Error, OSError) as error:
                    return None, failure_code(error)
                if (prior.get("repository") != repo or prior.get("run_id") != row["id"]
                        or prior.get("attempt") != attempt or prior.get("workflow_id") != workflow_id
                        or prior.get("head_sha") != row["head_sha"]
                        or prior.get("event") != row["event"] or prior.get("status") != "completed"):
                    return None, "run_attempt_identity_unverified"
                conclusion = prior.get("conclusion")
            if conclusion == "cancelled":
                continue
            if conclusion == "success" or conclusion in FAILED:
                return dict(row, run_attempt=attempt, conclusion=conclusion,
                            cancelled_attempts=cancelled), None
            return None, "run_conclusion_unverified"
        if total is not None and len(seen) == total:
            return None, "cancelled_only" if cancelled else None
        if len(rows) < RUN_PAGE:
            if total is not None and len(seen) != total:
                return None, "run_listing_incomplete"
            return None, "cancelled_only" if cancelled else None
    return None, "latest_run_not_in_pages"


def observe_main_failures(context):
    repo, handoff_artifact = context["repository"], context["handoff_artifact"]
    try:
        listing = ghi.workflows(repo, max_items=MAX_WORKFLOWS, max_pages=2)
    except (ghi.Error, OSError) as error:
        return dict(unverifiable(failure_code(error)), partial=True, unverified_workflows=[])
    if not listing["complete"]:
        return dict(unverifiable("workflow_listing_incomplete"), partial=True, unverified_workflows=[])
    subjects, unread = [], []
    # GitHub's own dynamic/... workflows only ever produce runs whose event is
    # dynamic, which is skipped below, so they are not looked up.
    workflows = [row for row in listing["workflows"]
                 if row["state"] != "deleted" and not row["path"].startswith("dynamic/")]
    for workflow in workflows:
        row, reason = latest_main_run(repo, workflow["id"])
        if reason is not None:
            unread.append({"workflow_id": workflow["id"], "workflow": workflow["path"], "reason": reason})
        elif row is not None and row.get("conclusion") in FAILED:
            subjects.append({"workflow_id": workflow["id"], "workflow": workflow["name"], "run_id": row["id"],
                             "attempt": row["run_attempt"], "conclusion": row["conclusion"],
                             "head_sha": row.get("head_sha"),
                             "url": f"https://github.com/{repo}/actions/runs/{row['id']}/attempts/{row['run_attempt']}",
                             "cancelled_attempts": row["cancelled_attempts"],
                             "handoff": handoff(repo, row["id"], handoff_artifact, attempt=row["run_attempt"])})
    keys = [f"{row['workflow_id']}:{row['run_id']}" for row in subjects]
    if subjects:
        result = observed(subjects, keys, True)
    elif unread:
        result = unverifiable("workflow_runs_unverified")
    else:
        result = observed(subjects, keys, False)
    # Unreadable workflows are recorded, but alone they do not fail the job.
    result["partial"] = bool(unread)
    result["unverified_workflows"] = unread
    result["window"] = {"workflows": len(workflows), "complete": not unread}
    return result


# One row per issue condition, in write-priority order. A new condition (for
# example an energy rise over the previous period) adds a row, an observe
# function returning observed()/unverifiable(), and its threshold above.
CONDITIONS = (
    {"check": "main-failures", "title": "🫀 Heartbeat: main の失敗", "observe": observe_main_failures,
     "intro": "main で未解消の失敗が観測された workflow があります。"},
    {"check": "stalled-prs", "title": "🫀 Heartbeat: 停滞している PR", "observe": observe_stalled_prs,
     "intro": "{stalled_pr_days} 日以上更新されていない、ドラフトでない open PR があります。"},
    {"check": "issue-pileup", "title": "🫀 Heartbeat: 溜まっている issue", "observe": observe_issue_pileup,
     "intro": "{issue_stale_days} 日以上更新されていない open issue が {issue_pileup_threshold} 件以上あります。"},
)


def observe_ci_energy(context):
    outcome = energy.observe(context["repository"], context["energy_workflow_id"],
                             context["thresholds"]["ci_energy_rise_percent"],
                             event=context.get("energy_event", "push"))
    if outcome["reason"] is not None:
        # Missing/noncomparable performance evidence must never file an issue
        # or make otherwise healthy CI fail; preserve the reason in the artifact.
        return dict(unverifiable(outcome["reason"]), partial=True, energy=outcome)
    exceeded = outcome["comparison"]["exceeded"] or outcome["wall_comparison"]["exceeded"]
    key = f"{outcome['workflow_id']}:{outcome['previous']['run_id']}:{outcome['current']['run_id']}"
    subject = {"repository": context["repository"], **outcome}
    return dict(observed([subject] if exceeded else [], [key] if exceeded else [], exceeded), energy=outcome)


ENERGY_CONDITION = {"check": "ci-energy-rise", "title": "🫀 Heartbeat: CI の推定エネルギー増加",
                    "observe": observe_ci_energy,
                    "intro": "同等の観測条件でCPU基準またはwall基準の推定エネルギーが {ci_energy_rise_percent}% を超えて増加しました。時間短縮とのトレードオフを確認してください（実測電力ではありません）。"}
TITLES = tuple(condition["title"] for condition in (*CONDITIONS, ENERGY_CONDITION))


def describe(check, subject, handoff_artifact):
    if check == "ci-energy-rise":
        p, c = subject["previous"], subject["current"]
        root = f"https://github.com/{subject['repository']}/actions/runs"
        rise = subject["comparison"]["rise_percent"]
        percent = "上限なし" if rise is None else f"{rise:.6g}%"
        before, after = p["observation"], c["observation"]
        wall_rise = subject["wall_comparison"]["rise_percent"]
        wall_percent = "上限なし" if wall_rise is None else f"{wall_rise:.6g}%"
        return (f"- [{p['run_id']}]({root}/{p['run_id']}) → [{c['run_id']}]({root}/{c['run_id']}): "
                f"CPU基準 {before['estimated_joules']:.9g} J → {after['estimated_joules']:.9g} J ({percent})、"
                f"wall基準 {before['wall_estimated_joules']:.9g} J → {after['wall_estimated_joules']:.9g} J "
                f"({wall_percent})、実行時間 {before['wall_seconds']:.6g} 秒 → {after['wall_seconds']:.6g} 秒 "
                f"（{after['scope']}、計測区間のみ）")
    if check != "main-failures":
        return f"- #{subject['number']}（最終更新 {subject['updated_at']}）"
    line = (f"- [{subject['workflow']} の run {subject['run_id']}]({subject['url']})"
            f"（{subject['conclusion']}、{subject['head_sha']}）: ")
    evidence = subject["handoff"]
    if evidence["state"] == "found":
        return line + (f"Err-o-RoadRunner の申し送り {handoff_artifact} は {evidence['receipt_status']}、"
                       f"診断 {evidence['investigation_artifact'] or 'なし'}")
    return line + f"申し送りは {evidence['state']} です。元の run から証跡を回収してください"


def render(condition, result, args, run_url):
    check = condition["check"]
    lines = [condition["intro"].format(**args.thresholds), ""]
    lines += [describe(check, subject, args.handoff_artifact) for subject in result["subjects"]]
    lines += ["", f"観測した run: {run_url}", keys_marker(check, result["keys"])]
    # Generated text never carries an active mention.
    return "\n".join(lines).replace("@", "＠")


def existing_issue(repo, condition, rows):
    check = condition["check"]
    for row in sorted(rows, key=lambda item: item["number"]):
        if row["author"] == BOT and row["title"] == condition["title"]:
            doc = ghi.issue(repo, row["number"])
            if marker(check) in (doc["body"] or ""):
                return doc
    return None


def file_or_comment(repo, condition, result, rows, args, run_url, budget):
    """Plan or perform at most one write for this condition."""
    check = condition["check"]
    body = render(condition, result, args, run_url)
    try:
        doc = existing_issue(repo, condition, rows)
        if doc is None:
            if budget["left"] < 1:
                return {"action": "deferred_cap"}
            if not args.write:
                return {"action": "planned_create"}
            budget["left"] -= 1
            created = ghi.request("POST", f"repos/{repo}/issues",
                                  {"title": condition["title"], "body": marker(check) + "\n" + body}, mutating=True)
            if not isinstance(created, dict) or type(created.get("number")) is not int:
                return {"action": "write_uncertain"}
            return {"action": "created", "number": created["number"], "url": created.get("html_url")}
        comments = ghi.pages(f"repos/{repo}/issues/{doc['number']}/comments")
        seen = announced(check, [doc["body"], *(
            row.get("body") for row in comments if (row.get("user") or {}).get("login") == BOT)])
        if set(result["keys"]) <= seen:
            return {"action": "unchanged", "number": doc["number"], "url": doc["url"]}
        if budget["left"] < 1:
            return {"action": "deferred_cap", "number": doc["number"]}
        if not args.write:
            return {"action": "planned_comment", "number": doc["number"]}
        budget["left"] -= 1
        digest = hashlib.sha256(",".join(result["keys"]).encode()).hexdigest()[:16]
        posted = ghi.post_comment(repo, doc["number"], body, write=True,
                                  marker=f"<!-- gh-identity:repo-heartbeat.{check}.{digest} -->")
    except (ghi.Error, OSError) as error:
        return {"action": "write_failed", "reason": failure_code(error)}
    if posted["status"] != "verified":
        return {"action": "write_failed", "reason": posted["status"], "number": doc["number"]}
    return {"action": "commented", "number": doc["number"], "url": posted.get("url")}


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def thresholds(value):
    try:
        doc = json.loads(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("thresholds must be a JSON object") from error
    if not isinstance(doc, dict):
        raise argparse.ArgumentTypeError("thresholds must be a JSON object")
    for key, number in doc.items():
        if key not in DEFAULT_THRESHOLDS:
            raise argparse.ArgumentTypeError(f"unknown threshold: {key}")
        if type(number) is not int or number < 1:
            raise argparse.ArgumentTypeError(f"{key} must be a positive integer")
    return doc


def parse(argv):
    p = argparse.ArgumentParser(prog="repo_heartbeat.py", description=__doc__.splitlines()[0])
    p.add_argument("--repository", required=True, help="owner/repository observed by its own CI")
    p.add_argument("--run-id", required=True, type=positive, help="this workflow run, cited in issues")
    p.add_argument("--output", required=True, type=Path, help="repo-heartbeat/1 JSON destination")
    p.add_argument("--write", action="store_true", help="file or comment; otherwise plan only")
    p.add_argument("--thresholds", type=thresholds, default={},
                   help="JSON object overriding DEFAULT_THRESHOLDS, e.g. {\"stalled_pr_days\": 21}")
    p.add_argument("--energy-workflow-id", type=int, default=0,
                   help="explicit main workflow producing localci-budget; 0 disables energy observation")
    p.add_argument("--energy-event", choices=energy.EVENTS, default="push",
                   help="compare only this trigger; push avoids follow-main-only schedules")
    p.add_argument("--max-writes", type=positive, default=MAX_WRITES)
    p.add_argument("--handoff-artifact", default="failure-identity-handoff",
                   help="artifact holding the ci-failure-handoff/1 receipt of a failed main run")
    args = p.parse_args(argv)
    if args.energy_workflow_id < 0:
        p.error("--energy-workflow-id must be nonnegative")
    if args.max_writes > MAX_WRITES:
        p.error(f"--max-writes is at most {MAX_WRITES}")
    args.thresholds = {**DEFAULT_THRESHOLDS, **args.thresholds}
    try:
        args.repository = ghi.repo(args.repository)
    except ValueError as error:
        p.error(str(error))
    return args


def main(argv=None, now=None):
    args = parse(sys.argv[1:] if argv is None else argv)
    now = datetime.now(timezone.utc) if now is None else now
    run_url = f"https://github.com/{args.repository}/actions/runs/{args.run_id}"
    rows, reason = list_issues(args.repository)
    context = {"repository": args.repository, "now": now, "thresholds": args.thresholds,
               "issues": rows, "issue_reason": reason, "handoff_artifact": args.handoff_artifact,
               "energy_workflow_id": args.energy_workflow_id, "energy_event": args.energy_event}
    conditions = (*CONDITIONS, ENERGY_CONDITION) if args.energy_workflow_id else CONDITIONS
    results = {condition["check"]: condition["observe"](context) for condition in conditions}
    budget = {"left": args.max_writes}
    for condition in conditions:
        result = results[condition["check"]]
        # Owner-approved quiet path: normal or unverifiable checks write nothing.
        if result["state"] != "anomaly":
            result["issue"] = {"action": "none"}
        elif rows is None:
            result["issue"] = {"action": "skipped", "reason": "dedupe_unavailable"}
        else:
            result["issue"] = file_or_comment(args.repository, condition, result, rows, args, run_url, budget)
        # Later steps may add a pull_request route for fixable checks.
        result["repair_route"] = "issue"
    doc = {"schema": SCHEMA, "repository": args.repository, "run_id": args.run_id,
           "observed_at": now.isoformat(), "write": args.write, "thresholds": args.thresholds,
           "max_writes": args.max_writes,
           "writes_used": args.max_writes - budget["left"], "checks": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    checks = [condition["check"] for condition in conditions]
    failed = [check for check in checks
              if (results[check]["state"] == "unverifiable" and not results[check].get("partial"))
              or results[check]["issue"]["action"] in ("write_failed", "write_uncertain", "skipped")]
    for check in checks:
        print(f"{check}: {results[check]['state']} / {results[check]['issue']['action']}")
    # Monitoring that could not observe or write is never reported as healthy.
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
