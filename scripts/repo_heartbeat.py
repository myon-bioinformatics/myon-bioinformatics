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
                      "ci_energy_rise_percent": 20, "push_grace_minutes": 60, "schedule_grace_minutes": 120}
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


def list_workflows(repo):
    """Non-deleted workflows once per run, shared by the checks that read them."""
    try:
        listing = ghi.workflows(repo, max_items=MAX_WORKFLOWS, max_pages=2)
    except (ghi.Error, OSError) as error:
        return None, failure_code(error)
    if not listing["complete"]:
        return None, "workflow_listing_incomplete"
    # GitHub's own dynamic/... workflows only ever produce runs whose event is
    # dynamic, which is skipped below, so they are not looked up.
    return [row for row in listing["workflows"]
            if row["state"] != "deleted" and not row["path"].startswith("dynamic/")], None


def observe_main_failures(context):
    repo, handoff_artifact = context["repository"], context["handoff_artifact"]
    workflows = context["workflows"]
    if workflows is None:
        return dict(unverifiable(context["workflow_reason"]), partial=True, unverified_workflows=[])
    subjects, unread = [], []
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


# Expected-run heartbeat (#502): this scheduled caller establishes trigger facts,
# grace and the exact schedule occurrence from the workflow file at the main head,
# then hands them to the unchanged ci_status/fleet_records classifiers.
CRON_FIELDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
CRON_SEARCH_MINUTES = 32 * 24 * 60  # Daily and weekly schedules; longer ones stay unverifiable.


def cron_fields(expression):
    """Five UTC cron fields as sets of numbers, or None for any form not read here."""
    parts = expression.split() if isinstance(expression, str) else []
    if len(parts) != 5:
        return None
    fields = []
    for text, (low, high) in zip(parts, CRON_FIELDS):
        values = set()
        for item in text.split(","):
            match = re.fullmatch(r"(\*|(\d+)(?:-(\d+))?)(?:/(\d+))?", item)
            if not match:
                return None
            start = low if match.group(1) == "*" else int(match.group(2))
            end = high if match.group(1) == "*" else int(match.group(3) or (high if match.group(4) else start))
            step = int(match.group(4) or 1)
            if high == 6 and end == 7:
                values.add(0)
                end = 6
            if not low <= start <= end <= high or step < 1:
                return None
            values.update(range(start, end + 1, step))
        fields.append((values, text == "*"))
    return fields


def cron_hit(fields, moment):
    (minutes, _), (hours, _), (days, any_day), (months, _), (weekdays, any_weekday) = fields
    if moment.minute not in minutes or moment.hour not in hours or moment.month not in months:
        return False
    day, weekday = moment.day in days, (moment.weekday() + 1) % 7 in weekdays
    # Both day fields restricted: either matches (cron semantics).
    return day or weekday if not any_day and not any_weekday else day and weekday


def schedule_window(crons, now, grace_seconds):
    """Latest occurrence whose grace has closed, with its neighbours, as ci_status expects."""
    parsed = [cron_fields(expression) for expression in crons]
    if not parsed or None in parsed:
        return None

    def search(moment, step):
        for _ in range(CRON_SEARCH_MINUTES):
            if any(cron_hit(fields, moment) for fields in parsed):
                return moment
            moment += step
        return None

    minute = timedelta(minutes=1)
    grace = timedelta(seconds=grace_seconds)
    start = search((now - grace).replace(second=0, microsecond=0), -minute)
    previous = start and search(start - minute, -minute)
    following = start and search(start + minute, minute)
    if previous is None or following is None:
        return None
    iso = lambda moment: moment.isoformat().replace("+00:00", "Z")
    return {"scheduled_at": iso(start), "window_end": iso(start + grace),
            "previous_window_end": iso(previous + grace), "next_scheduled_at": iso(following)}


def filter_match(patterns, value):
    """GitHub filter pattern cheat sheet: * ** ? + [] and ordered ! negation; None if unreadable."""
    matched = False
    for pattern in patterns:
        negate = pattern.startswith("!")
        body, out, index = pattern[1:] if negate else pattern, [], 0
        while index < len(body):
            if body.startswith("**", index):
                out.append(".*")
                index += 2
                continue
            char = body[index]
            out.append("[^/]*" if char == "*" else char if char in "?+[]" else re.escape(char))
            index += 1
        try:
            if re.fullmatch("".join(out), value):
                matched = not negate
        except re.error:
            return None
    return matched


def push_trigger(push, files):
    """(event_enabled, filters_match) for a push to main; None where not established."""
    if push is None:
        return False, None
    filters = push["filters"]
    if (not push["complete"] or {"branches", "branches-ignore"} <= set(filters)
            or {"paths", "paths-ignore"} <= set(filters)):
        return None, None
    if "branches" in filters:
        enabled = filter_match(filters["branches"], "main")
    elif "branches-ignore" in filters:
        enabled = filter_match(filters["branches-ignore"], "main")
        enabled = None if enabled is None else not enabled
    else:
        # Only tags declared: pushes to branches do not trigger it.
        enabled = not ({"tags", "tags-ignore"} & set(filters))
    if "paths" not in filters and "paths-ignore" not in filters:
        return enabled, True
    files = files()
    if files is None:
        return enabled, None
    hits = [filter_match(filters.get("paths") or filters["paths-ignore"], name) for name in files]
    if None in hits:
        return enabled, None
    return enabled, any(hits) if "paths" in filters else not all(hits)


def push_files(repo, head_sha, run_id):
    """Changed files of the delivered push, from the check suite of its push run; None if not proven."""
    try:
        run = ghi.request("GET", f"repos/{repo}/actions/runs/{run_id}")
        suite_id = run.get("check_suite_id") if isinstance(run, dict) else None
        if run.get("head_sha") != head_sha or run.get("event") != "push" or type(suite_id) is not int:
            return None
        suite = ghi.request("GET", f"repos/{repo}/check-suites/{suite_id}")
        before = suite.get("before") if isinstance(suite, dict) else None
        if (suite.get("after") != head_sha or suite.get("head_branch") != "main" or not isinstance(before, str)
                or not re.fullmatch(r"[0-9a-f]{40}", before) or set(before) == {"0"}):
            return None
        diff = ghi.compare_refs(repo, before, head_sha, max_items=250)
    except (ghi.Error, OSError, ValueError, AttributeError):
        return None
    if diff["status"] != "ahead" or not diff["files_complete"] or diff["head_sha"] != head_sha:
        return None
    return sorted({name for row in diff["files"] for name in (row["filename"], row["previous_filename"]) if name})


def push_delivery(repo, head_sha):
    """Independent evidence that GitHub delivered the push of head_sha: any push run on it."""
    try:
        listing = ghi.run_history(repo, max_items=100, max_pages=1, head_sha=head_sha, branch="main", event="push")
    except (ghi.Error, OSError) as error:
        return {"delivered": None, "reason": failure_code(error)}
    rows = sorted((when(row["created_at"]), row["run_id"]) for row in listing["runs"]
                  if when(row["created_at"]) is not None and type(row["run_id"]) is int)
    if not rows:
        # Absence alone cannot tell a GITHUB_TOKEN (bot) push from a lost event.
        return {"delivered": None, "reason": "push_delivery_unverified" if listing["complete"]
                else "push_history_incomplete"}
    return {"delivered": True, "reason": None, "at": rows[0][0], "run_id": rows[0][1]}


def observe_missing_runs(context):
    """Expected push/schedule runs at the main head: missing, unverified or disabled."""
    repo, now, thresholds = context["repository"], context["now"], context["thresholds"]
    workflows = context["workflows"]
    if workflows is None:
        return dict(unverifiable(context["workflow_reason"]), partial=True, unverified_workflows=[])
    import ci_status  # The parent's classifiers; fetched beside this file by the reusable workflow.
    try:
        meta = ghi.request("GET", f"repos/{repo}")
        head = ghi.resolve_ref(repo, "main", include_tree=True)
    except (ghi.Error, OSError) as error:
        return dict(unverifiable(failure_code(error)), partial=True, unverified_workflows=[])
    if not isinstance(meta, dict) or meta.get("private") is not False or meta.get("archived") is not False:
        # Public, non-archived development repositories only.
        return dict(observed([], [], False), reason="out_of_scope", unverified_workflows=[])
    sha = head["sha"]
    cache = {}
    # ci_status loads its own gh_identity copy; its errors are provider errors too.
    errors = (ghi.Error, OSError, ValueError, *((ci_status.ghi.Error,) if ci_status.ghi else ()))

    def once(key, compute):
        if key not in cache:
            cache[key] = compute()
        return cache[key]

    subjects, unread, observations = [], [], []
    push_grace, schedule_grace = thresholds["push_grace_minutes"] * 60, thresholds["schedule_grace_minutes"] * 60
    for workflow in workflows:
        wid, path = workflow["id"], workflow["path"]
        try:
            text = ghi.remote_file(repo, path, sha)["text"]
        except (ghi.Error, OSError, ValueError) as error:
            if failure_code(error) == "not_found_or_inaccessible":
                # Listed by GitHub but absent from this public head: it cannot be triggered.
                observations.append({"workflow_id": wid, "workflow": path, "event": None, "head_sha": sha,
                                     "state": "not_applicable", "reason": "workflow_file_absent", "run_id": None})
            else:
                unread.append({"workflow_id": wid, "workflow": path, "reason": failure_code(error)})
            continue
        facts = ci_status.workflow_facts(text or "")

        def record(event, run_id, result):
            row = {"workflow_id": wid, "workflow": path, "event": event, "head_sha": sha,
                   "state": result["state"], "reason": result["reason"],
                   "run_id": result.get("occurrence_run_id") or run_id}
            observations.append(row)
            if result["state"] == "not_collected":
                subjects.append(dict(row, key=f"{wid}:{row['run_id'] or 0}"))
            elif result["state"] == "unverifiable":
                unread.append({"workflow_id": wid, "workflow": path, "event": event, "reason": result["reason"]})

        if facts["push"] is not None:
            delivery = once("delivery", lambda: push_delivery(repo, sha))
            enabled, matched = push_trigger(facts["push"], lambda: once("files", lambda: delivery["delivered"] and push_files(
                repo, sha, delivery["run_id"]) or None))
            if workflow["state"] != "active":
                enabled = False  # Disabled by its owner: not expected.
            trigger = {key: value for key, value in (("event_enabled", enabled), ("filters_match", matched),
                                                     ("automatic_event_delivered", delivery["delivered"]))
                       if value is not None}
            elapsed = (now - delivery["at"]).total_seconds() if delivery["delivered"] else None
            try:
                result = ci_status.observe_heartbeat(repo, wid, sha, trigger_facts=trigger,
                                                     elapsed_seconds=elapsed, grace_seconds=push_grace)
            except errors as error:
                result = {"state": "unverifiable", "reason": failure_code(error)}
            if result["reason"] == "expectation_unknown":
                # Name the fact that was not established instead of the generic verdict.
                result = dict(result, reason="push_trigger_unverified" if enabled is None
                              else delivery["reason"] if not delivery["delivered"] else "push_filters_unverified")
            record("push", delivery.get("run_id"), result)
        if facts["schedule"] is not None and workflow["state"] == "disabled_inactivity":
            # GitHub itself stopped delivering this schedule.
            record("schedule", None, {"state": "not_collected", "reason": "schedule_disabled_inactivity"})
        elif facts["schedule"] is not None and workflow["state"] == "active":
            window = facts["schedule"]["complete"] and schedule_window(facts["schedule"]["crons"], now,
                                                                       schedule_grace)
            if not window:
                result = {"state": "unverifiable", "reason": "schedule_window_unverified"}
            else:
                try:
                    result = ci_status.observe_scheduled_heartbeat(
                        repo, wid, sha, trigger_facts={"event_enabled": True, "filters_match": True,
                                                       "automatic_event_delivered": True},
                        occurrence_window=window, grace_seconds=schedule_grace, now=now)
                except errors as error:
                    result = {"state": "unverifiable", "reason": failure_code(error)}
            record("schedule", None, result)
    subjects.sort(key=lambda row: (row["workflow_id"], row["event"]))
    keys = [row.pop("key") for row in subjects]
    if subjects:
        result = observed(subjects, keys, True)
    elif unread:
        result = unverifiable("expected_runs_unverified")
    else:
        result = observed(subjects, keys, False)
    # Unverifiable expectations are recorded, never healthy, but alone they do not fail the job.
    return dict(result, partial=True, unverified_workflows=unread, observations=observations,
                head={"sha": sha, "tree": head["root_tree_sha"], **({"push_run_id": cache["delivery"].get("run_id"),
                      "push_delivery": cache["delivery"]["reason"] or "observed"} if "delivery" in cache else {})},
                grace_seconds={"push": push_grace, "schedule": schedule_grace})


# One row per issue condition, in write-priority order. A new condition (for
# example an energy rise over the previous period) adds a row, an observe
# function returning observed()/unverifiable(), and its threshold above.
CONDITIONS = (
    {"check": "main-failures", "title": "🫀 Heartbeat: main の失敗", "observe": observe_main_failures,
     "intro": "main で未解消の失敗が観測された workflow があります。"},
    {"check": "missing-runs", "title": "🫀 Heartbeat: 期待した実行の欠落", "observe": observe_missing_runs,
     "intro": "main の最新 commit で期待された実行が猶予（push {push_grace_minutes} 分・schedule {schedule_grace_minutes} 分）を過ぎても観測できない、"
              "または検証が成立していない workflow があります。"},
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


def describe(check, subject, handoff_artifact, repository=None):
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
    if check == "missing-runs":
        run = subject["run_id"]
        evidence = f"、根拠 run [{run}](https://github.com/{repository}/actions/runs/{run})" if run else ""
        return (f"- [{subject['workflow']}](https://github.com/{repository}/blob/{subject['head_sha']}/{subject['workflow']})"
                f"（{subject['event']}、{subject['head_sha']}）: {subject['reason']}{evidence}")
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
    lines += [describe(check, subject, args.handoff_artifact, args.repository) for subject in result["subjects"]]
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
    workflows, workflow_reason = list_workflows(args.repository)
    context = {"repository": args.repository, "now": now, "thresholds": args.thresholds,
               "issues": rows, "issue_reason": reason, "handoff_artifact": args.handoff_artifact,
               "workflows": workflows, "workflow_reason": workflow_reason,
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
