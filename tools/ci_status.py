#!/usr/bin/env python3
"""Read-only GitHub CI status index. Python stdlib only.

The ``--audit`` mode takes the same observations across every open PR and Issue of
``--repos`` (default Ironmate,flutter_navigation_basic,markdown,ascii_artist), or of the
owner's non-archived repositories with ``--all-repos`` (via the vendored gh_identity), and
writes ``data.json`` plus a read-only ``index.html`` built from the pinned pysaiyanweboo
helpers (PySaiyanWeBoo, the pyproject ``pages`` group): the parent audit dashboard.

Exit codes: 0 = observation succeeded (with --ci-check, all states are COMPLETE or
NO CHECKS); 1 = --ci-check observed a non-passing state; 2 = observation or usage error.
Observation errors take precedence over --ci-check failures. --json uses the same codes.
Use --verify-workflow for exact Actions attempt evidence, --heartbeat for one main workflow,
--timing for exact attempt job/step timing, --parallel-review to rank local timing reports,
or --subtree-publication for one scheduled Aoi subtree publication.
Both output formats include the UTC observation timestamp. Exception text is omitted
unless ``--explain`` is set; that flag adds detail (token values removed) and hint.
"""
import argparse, base64, datetime, graphlib, importlib, json, math, os, re, sys, time, urllib.request
from html import escape
from pathlib import Path; from urllib.parse import quote


def _load_vendor_module(name):
    """vendor/<name>.py, loaded once through the locked cli_args."""
    from repo_cli import load_cli_args
    return load_cli_args().load_vendored("ci_status_" + name, Path(__file__).resolve().parents[1] / "vendor" / (name + ".py"))


try:
    ghi = _load_vendor_module("gh_identity")
except FileNotFoundError:  # a sparse checkout without vendor/gh_identity.py
    ghi = None

OWNER = "myon-bioinformatics"
__version__ = "0.2.0"
__all__ = ["repository", "observe", "summarize_checks", "render", "audit", "audit_repository", "link_dependencies",
           "workflow_facts", "check_conventions", "conventions", "render_conventions",
           "dependency_plan", "observe_vendor_pins", "render_dependency_report",
           "load_records", "diff_snapshots", "render_audit_html", "render_fleet_section", "write_audit_site", "main"]

def repository(name):
    if not name or "/" in name and name.count("/") != 1:
        raise ValueError("invalid repository")
    parts = (name if "/" in name else OWNER + "/" + name).split("/")
    if not all(p not in ("", ".", "..") and all(c.isascii() and (c.isalnum() or c in "-_.") for c in p) for p in parts):
        raise ValueError("invalid repository")
    return "/".join(parts)

def observe(name, pr=None, *, ref=None):
    name = repository(name)
    base = "/repos/" + name
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    if ref is not None:
        if pr is not None or not ref.strip():
            raise ValueError("explicit ref requires a nonempty ref and no PR")
        sha = ghi.resolve_ref(name, ref)["sha"]
        target = ref
    elif pr is not None:
        pull = ghi.request("GET", base + "/pulls/" + str(pr))
        sha = pull["head"]["sha"]
        target = "PR #" + str(pr)
        if pull.get("state") != "open":  # The checks of a finished pull request say nothing about whether it is still waiting.
            target += " 🟣merged" if pull.get("merged_at") else " ⚫closed"
    else:
        meta = ghi.request("GET", base)
        ref = meta["default_branch"]
        sha = ghi.request("GET", base + "/git/ref/heads/" + quote(ref, safe=""))["object"]["sha"]
        target = ref
    observation = ghi.checks_for_sha(name, sha)
    if not observation["complete"]:
        raise RuntimeError("check pagination incomplete")
    checks = observation["checks"]
    rows, state, pending = summarize_checks(checks)
    return {"repository": name, "target": target, "head_sha": sha, "state": state,
            "completed": len(rows) - pending, "total": len(rows), "checks": rows}


def summarize_checks(checks):
    """Reduce check runs to (rows, state, pending); shared by the single-target view and the audit."""
    rows = [{"id": x["id"], "name": x["name"], "status": x["status"],
             "conclusion": x.get("conclusion"), "url": x.get("url")}
            for x in checks]
    pending = sum(x["status"] != "completed" for x in rows)
    failed = sum(x["conclusion"] in ("failure", "timed_out", "action_required", "startup_failure") for x in rows)
    cancelled = sum(x["conclusion"] in ("cancelled", "stale") for x in rows)
    incomplete = sum(x["status"] == "completed" and x["conclusion"] in (None, "skipped", "neutral") for x in rows)
    state = "FAILED" if failed else "RUNNING" if pending else "INCOMPLETE" if cancelled or incomplete else "NO CHECKS" if not rows else "COMPLETE"
    return rows, state, pending


# ---------------------------------------------------------------- audit snapshot (producer)

STATE_LABEL = {"FAILED": "失敗", "RUNNING": "実行中", "INCOMPLETE": "不完全", "NO CHECKS": "チェックなし",
               "COMPLETE": "成功", "UNKNOWN": "不明", "-": "-"}
RECORD_STATES = (("", "未着手"), ("doing", "対応中"), ("waiting", "待ち"), ("done", "完了"))
# Check runs that are not this organization's CI (GitHub-side reviewers that fail where the feature is unavailable).
IGNORED_CHECKS = ("copilot-pull-request-reviewer",)


def organization_repositories(owner=OWNER):
    """Non-archived repository names of the owner (public API, one listing)."""
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    return sorted(x["full_name"].split("/", 1)[1] for x in ghi.repositories(owner)["repositories"]
                  if x.get("full_name") and not x.get("archived"))


def _record_id(repository, kind, number):
    return f"{repository.split('/', 1)[1]}#{number}" if kind == "pr" else f"{repository.split('/', 1)[1]}#i{number}"


def audit_repository(name, ignored_checks=IGNORED_CHECKS, *, strict=False):
    """Open PRs (head/base/mergeable/CI state) and Issues of one repository as audit records."""
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    full = repository(name)
    records = []
    pulls = ghi.pull_requests(full, max_items=10000, max_pages=100) if strict else ghi.pull_requests(full)
    for pr in pulls["pull_requests"]:
        detail = ghi.request("GET", f"/repos/{full}/pulls/{pr['number']}")
        if strict:
            if detail.get("state") != "open":
                raise RuntimeError("pull request changed state during observation")
            pr = {**pr, "head_sha": detail["head"]["sha"], "head_ref": detail["head"]["ref"],
                  "base_ref": detail["base"]["ref"]}
        observation = ghi.checks_for_sha(full, pr["head_sha"])
        if observation["complete"]:
            rows, state, _pending = summarize_checks([x for x in observation["checks"] if x["name"] not in ignored_checks])
        else:
            rows, state = [], "UNKNOWN"
        extra = {}
        if strict:
            if not observation["complete"]:
                raise RuntimeError("check pagination incomplete")
            statuses = ghi.pages(f"repos/{full}/commits/{pr['head_sha']}/statuses")
            latest = {}
            for status in statuses:
                latest.setdefault(status["context"], status)
            combined = rows + [{"id": x["id"], "name": x["context"],
                                "status": "in_progress" if x["state"] == "pending" else "completed",
                                "conclusion": {"success": "success", "failure": "failure", "error": "failure"}.get(x["state"]),
                                "url": x.get("target_url")} for x in latest.values()]
            rows, state, _pending = summarize_checks(combined)
            review = ghi.review_threads(full, pr["number"], max_items=1000, max_pages=20)
            if not review["complete"]:
                raise RuntimeError("review pagination incomplete")
            files = ghi.pages(f"repos/{full}/pulls/{pr['number']}/files")
            if any(not isinstance(x.get("filename"), str) for x in files):
                raise RuntimeError("invalid changed-file observation")
            if len(files) != detail.get("changed_files", len(files)):
                raise RuntimeError("changed-file pagination incomplete")
            final = ghi.request("GET", f"/repos/{full}/pulls/{pr['number']}")
            if final["head"]["sha"] != pr["head_sha"] or final.get("state") != "open":
                raise RuntimeError("pull request head/state changed during observation; retry required")
            if any(final["base"].get(k) != detail["base"].get(k) for k in ("sha", "ref")):
                raise RuntimeError("pull request base changed during observation; retry required")
            at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            extra = {"review": sum(not x["is_resolved"] for x in review["threads"]),
                     "review_complete": True, "threads": review["threads"],
                     "labels": [x["name"] for x in final.get("labels", [])],
                     "checked": at, "metadata_checked": at, "review_checked": at,
                     "base_sha": final["base"].get("sha"), "github_state": "open", "merged": False,
                     "changed_files": sorted({x["filename"] for x in files}),
                     "files_head": pr["head_sha"], "files_checked": at,
                     "workflow_checked": at, "ci_head": pr["head_sha"],
                     "ci_scope": "全ページのcheck-runsとcommit statuses。required checks指定との照合は未実施",
                     "mergeable_state_checked": at}
            detail = final
            pr = {**pr, "title": final.get("title", pr["title"]), "draft": final.get("draft", pr["draft"])}
        records.append({"id": _record_id(full, "pr", pr["number"]), "repository": full.split("/", 1)[1], "number": pr["number"],
                        "kind": "pr", "title": pr["title"], "url": pr["url"], "draft": pr["draft"],
                        "head_sha": pr["head_sha"], "head_ref": pr["head_ref"], "base_ref": pr["base_ref"],
                        "mergeable": detail.get("mergeable"), "mergeable_state": detail.get("mergeable_state"),
                        "updated_at": pr["updated_at"], "ci": state,
                        "checks": [{"name": x["name"], "conclusion": x["conclusion"], "status": x["status"], "url": x.get("url")} for x in rows], **extra})
    issues = ghi.issues(full, max_items=10000, max_pages=100) if strict else ghi.issues(full)
    for issue in issues["issues"]:
        records.append({"id": _record_id(full, "issue", issue["number"]), "repository": full.split("/", 1)[1], "number": issue["number"],
                        "kind": "issue", "title": issue["title"], "url": issue["url"], "labels": issue["labels"],
                        "updated_at": issue["updated_at"], "ci": "-", "checks": []})
    truncated = pulls["truncated"] or issues.get("truncated", False)
    return records, truncated


def link_dependencies(records):
    """Combine explicit cross-repository edges with stacked branch dependencies."""
    heads = {}
    for r in records:
        if r["kind"] == "pr":
            heads.setdefault((r["repository"], r.get("head_ref")), []).append(r["id"])
    for r in records:
        if r["kind"] == "pr":
            inferred = heads.get((r["repository"], r.get("base_ref")), [])
            r["depends_on"] = sorted(set(r.get("depends_on", [])) | {x for x in inferred if x != r["id"]})
            r["conflict"] = r.get("mergeable") is False
    return records


def dependency_plan(records):
    """Deterministic advisory order; missing/cyclic nodes never become ready.

    Like markdown_tasks_to_mermaid_flowchart, validate unknown nodes before
    TopologicalSorter: graphlib otherwise silently creates them. No markdown
    parser or vendored second graph implementation is required.
    """
    nodes = {}
    for r in records:
        if r["id"] in nodes:
            raise ValueError("duplicate dependency identity")
        deps = r.get("depends_on", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) or not d for d in deps):
            raise ValueError("depends_on must be a list of non-empty identities")
        nodes[r["id"]] = r
    graph = {k: set(v.get("depends_on", [])) for k, v in sorted(nodes.items())}
    missing = {k: sorted(ds - nodes.keys()) for k, ds in graph.items() if ds - nodes.keys()}
    sorter = graphlib.TopologicalSorter({k: sorted(ds & nodes.keys()) for k, ds in graph.items()})
    cycle = []
    try:
        sorter.prepare()
    except graphlib.CycleError as exc:
        cycle = list(exc.args[1])
    order, blocked = [], set(missing)
    unsafe_missing = set(missing)
    while True:
        prior = set(unsafe_missing)
        unsafe_missing.update(k for k, ds in graph.items() if ds & unsafe_missing)
        if prior == unsafe_missing:
            break
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        for k in ready:
            if graph[k] & blocked:
                blocked.add(k)
            if k not in blocked:
                order.append(k)
        sorter.done(*ready)
    blocked.update(nodes.keys() - set(order))
    # Open PRs wait even when CI is green. User work-state "done" is not merge evidence.
    waiting = {k: sorted(d for d in ds if d in nodes and not nodes[d].get("merged"))
               for k, ds in graph.items() if ds}
    waiting = {k: ds for k, ds in waiting.items() if ds}
    return {"engine": "graphlib.TopologicalSorter", "edges": {k: sorted(v) for k, v in graph.items()},
            "actionable_order": order, "unsafe_missing": sorted(unsafe_missing),
            "order": order, "cycle": cycle, "missing": missing,
            "blocked": sorted(blocked), "waiting": waiting,
            "ready": [k for k in order if k not in waiting and not nodes[k].get("merged")]}


def _read_vendor_lock(name):
    """Read one consumer's public lock at its observed immutable revision."""
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    full = repository(name)
    meta = ghi.request("GET", f"/repos/{full}")
    if meta.get("private") is not False or meta.get("visibility") != "public" or meta.get("archived"):
        raise ValueError("unavailable public repository")
    revision = ghi.request("GET", f"/repos/{full}/git/ref/heads/{quote(meta['default_branch'], safe='')}")["object"]["sha"]
    # GHI deliberately cannot distinguish absent from inaccessible. Do not
    # certify either case as a successfully observed empty lock.
    blob = ghi.request("GET", f"/repos/{full}/contents/vendor.lock.json?ref={revision}")
    lock = json.loads(base64.b64decode(blob["content"], validate=False))
    if lock.get("schema") != "vendor-lock/1" or not isinstance(lock.get("files"), list):
        raise ValueError("unsupported vendor lock")
    return revision, lock["files"]


def observe_vendor_pins(name, *, provider_tips=None):
    """Observe lock bytes against the first successful provider tips in this audit.

    Only provider observations are shared; consumer revisions and later
    freshness rechecks still use their original uncached requests.
    """
    return _vendor_pin_rows(name, _read_vendor_lock(name), provider_tips=provider_tips)


def _vendor_pin_rows(name, observed, *, provider_tips=None):
    """Resolve provider tips in consumer/entry order, sharing only successful tips."""
    revision, entries = observed
    tips, rows = {}, []
    shared = {} if provider_tips is None else provider_tips
    for entry in entries:
        source = repository(entry["repository"])
        # Restrict sources to the same public owner; do not expose unavailable sources.
        if source in shared:
            tips[source] = shared[source]
        elif source not in tips:
            try:
                if source.split('/')[0] != OWNER:
                    raise ValueError("outside public scope")
                info = ghi.request("GET", f"/repos/{source}")
                if info.get("private") is not False or info.get("visibility") != "public" or info.get("archived"):
                    raise ValueError("unavailable source")
                tip = ghi.request("GET", f"/repos/{source}/git/ref/heads/main")["object"]["sha"]
                tips[source] = tip
                if isinstance(tip, str) and re.fullmatch(r"[0-9a-fA-F]{40}", tip):
                    shared[source] = tip
            except (OSError, ValueError, KeyError, RuntimeError):
                tips[source] = None
        pin = entry.get("commit")
        valid = isinstance(pin, str) and re.fullmatch(r"[0-9a-fA-F]{40}", pin) and entry.get("ref") == pin
        tip = tips[source]
        rows.append({"repository": name, "lock_revision": revision,
                     "destination": entry.get("destination", ""),
                     "source_repository": source if tip else "unavailable",
                     "commit": pin if tip else None, "main_sha": tip,
                     "freshness": "unknown" if not valid or not tip else "match" if pin.lower() == tip.lower() else "different",
                     "compatibility": "not_assessed"})
    return rows


def load_records(path):
    """User-maintained state/notes per record id from a JSON Lines file (one object per line)."""
    out = {}
    if path is None or not Path(path).is_file():
        return out
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        out[row["id"]] = {k: row[k] for k in ("state", "notes", "next", "blocker") if k in row}
    return out


def diff_snapshots(current, previous):
    """Records that are new, gone, or whose head/CI changed since the previous snapshot."""
    if not previous:
        return {"new": [], "gone": [], "changed": []}
    before = {r["id"]: r for r in previous.get("records", [])}
    after = {r["id"]: r for r in current}
    changed = [rid for rid in after if rid in before and (after[rid].get("head_sha") != before[rid].get("head_sha")
                                                             or after[rid].get("ci") != before[rid].get("ci"))]
    return {"new": sorted(set(after) - set(before)), "gone": sorted(set(before) - set(after)), "changed": sorted(changed)}


def _timed_repository(timings, section, name, observe):
    """Run one repository observation, recording its wall-clock if asked."""
    if timings is None:
        return observe()
    clock = getattr(timings, "clock", time.perf_counter)
    start = clock()
    try:
        return observe()
    finally:
        timings.record_repository(section, name, clock() - start)


def audit(repos=None, *, records_path=None, previous=None, ignored_checks=IGNORED_CHECKS, with_conventions=True, strict=False, dependency_path=None, timings=None, map_repositories=map):
    """Cross-repository audit snapshot; the optional ordered map is for independent read-only repository observations.

    Consumer lock reads may overlap, but provider-tip observations remain serial:
    their first successful result is shared in input order.
    """
    names = list(repos) if repos else organization_repositories()
    records, errors, truncated, findings = [], [], [], []
    def observe(name):
        rows, found = [], []
        partial = tree_partial = False
        error = None
        try:
            rows, partial = _timed_repository(
                timings, "audit_repository", name,
                lambda: audit_repository(name, ignored_checks, strict=True) if strict else audit_repository(name, ignored_checks))
            if with_conventions:
                found, tree_partial = _timed_repository(
                    timings, "conventions_repository", name, lambda: conventions_repository(name))
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            error = {"repository": name, "error": type(exc).__name__, "detail": _detail(exc)}
        # Preserve earlier successful rows even when conventions fails.
        return name, rows, found, partial or tree_partial, error

    for name, rows, found, partial, error in map_repositories(observe, names):
        records.extend(rows)
        findings.extend(found)
        if partial:
            truncated.append(name)
        if error is not None:
            errors.append(error)
    link_dependencies(records)
    config = json.loads(Path(dependency_path).read_text(encoding="utf-8")) if dependency_path and Path(dependency_path).is_file() else {}
    if not isinstance(config, dict):
        raise ValueError("dependency configuration must be an object")
    edges = config.get("edges", {})
    if not isinstance(edges, dict) or any(not isinstance(ds, list) or any(not isinstance(d, str) or not d for d in ds) for ds in edges.values()):
        raise ValueError("dependency edges must contain lists of identities")
    for r in records:
        r["depends_on"] = sorted(set(r.get("depends_on", [])) | set(edges.get(r["id"], [])))
    tasks = config.get("tasks", [])
    if not isinstance(tasks, list):
        raise ValueError("dependency tasks must be a list")
    for task in tasks:
        if not isinstance(task, dict) or not isinstance(task.get("id"), str) or not task["id"]:
            raise ValueError("dependency task requires a non-empty identity")
        if not isinstance(task.get("depends_on", []), list):
            raise ValueError("task dependencies must be a list")
        # Configuration represents planned work, never proof that a PR merged.
        if task.get("merged"):
            raise ValueError("configured tasks cannot assert merge evidence")
        task["depends_on"] = task.get("depends_on", []) + edges.get(task["id"], [])
    # Unknown edge owners are retained as findings, never silently ignored.
    graph_records = [r for r in records if r["kind"] == "pr"] + tasks
    plan = dependency_plan(graph_records)
    plan["unknown_owners"] = sorted(set(edges) - {r["id"] for r in graph_records})
    pins = []
    if strict:
        provider_tips = {}
        clock = getattr(timings, "clock", time.perf_counter)

        def read_consumer(name):
            start = clock()
            try:
                observed = _read_vendor_lock(name)
            except (ValueError, KeyError, RuntimeError, OSError):
                observed = None
            return name, observed, clock() - start

        # Lock acquisition is independent; the ordered map can finish reads
        # concurrently without racing the shared provider-tip cache.
        for name, observed, read_seconds in map_repositories(read_consumer, names):
            start = clock()
            try:
                if observed is None:
                    pins.append({"repository": name, "freshness": "unknown", "compatibility": "not_assessed"})
                else:
                    pins.extend(_vendor_pin_rows(name, observed, provider_tips=provider_tips))
            except (ValueError, KeyError, RuntimeError, OSError):
                pins.append({"repository": name, "freshness": "unknown", "compatibility": "not_assessed"})
            finally:
                if timings is not None:
                    # Sum active acquisition + resolution time, not the wait
                    # for other consumers' reads. Phase wall is separate.
                    timings.record_repository("vendor_pins", name, read_seconds + clock() - start)
    notes = load_records(records_path)
    for r in records:
        r.update({"state": "", "notes": "", **notes.get(r["id"], {})})
    records.sort(key=lambda r: (r["repository"].lower(), r["kind"], -r["number"]))
    prs = [r for r in records if r["kind"] == "pr"]
    summary = {"repositories": len(names), "pull_requests": len(prs), "issues": len(records) - len(prs),
               "ci_failed": sum(r["ci"] == "FAILED" for r in prs), "conflicts": sum(r.get("conflict") for r in prs),
               "stacked": sum(bool(r.get("depends_on")) for r in prs), "done": sum(r["state"] == "done" for r in records),
               "conventions": len(findings)}
    return {"schema": "parent-audit/1", "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "owner": OWNER, "repositories": names, "ignored_checks": list(ignored_checks), "records": records, "summary": summary,
            "conventions": findings, "dependency_plan": plan, "dependency_tasks": tasks, "vendor_pins": pins,
            "errors": errors, "truncated": truncated, "changes": diff_snapshots(records, previous)}


def integration_status(name, open_prs):
    """Default-branch checks and a bounded merged history, independent of open PRs.

    The history is observational; chronological order never creates dependency edges.
    A moving default branch invalidates this observation instead of certifying old checks.
    """
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    full = repository(name)
    info = ghi.request("GET", f"/repos/{full}")
    if info.get("private") is not False or info.get("visibility") != "public" or info.get("archived"):
        raise ValueError("unavailable public repository")
    branch = info["default_branch"]
    ref = f"/repos/{full}/git/ref/heads/{quote(branch, safe='')}"
    sha = ghi.request("GET", ref)["object"]["sha"]
    checks = ghi.checks_for_sha(full, sha)
    if not checks["complete"]:
        raise RuntimeError("incomplete default branch checks")
    statuses = ghi.pages(f"repos/{full}/commits/{sha}/statuses")
    latest = {}
    for status in statuses:
        latest.setdefault(status["context"], status)
    combined = [x for x in checks["checks"] if x["name"] not in IGNORED_CHECKS]
    combined += [{"id": x["id"], "name": x["context"],
                  "status": "in_progress" if x["state"] == "pending" else "completed",
                  "conclusion": {"success": "success", "failure": "failure", "error": "failure"}.get(x["state"]),
                  "url": x.get("target_url")} for x in latest.values()]
    rows, state, _ = summarize_checks(combined)
    recent = ghi.request("GET", f"/repos/{full}/pulls?state=closed&sort=updated&direction=desc&per_page=30")
    merged = [{"number": p["number"], "title": p["title"], "url": p["html_url"],
               "merged_at": p["merged_at"], "merge_commit_sha": p.get("merge_commit_sha")}
              for p in recent if p.get("merged_at") and p["base"]["ref"] == branch]
    merged.sort(key=lambda p: (p["merged_at"], p["number"]))
    if ghi.request("GET", ref)["object"]["sha"] != sha:
        raise RuntimeError("default branch moved during observation")
    return {"repository": name, "branch": branch, "head_sha": sha, "open_prs": open_prs,
            "ci": state, "checks": rows, "merged": merged,
            "history_scope": "recently updated closed PRs: at most 30; default branch only",
            "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "next": "CI失敗を修正" if state == "FAILED" else "既定ブランチCI待ち" if state == "RUNNING"
                    else "固定SHA・vendor参照の更新要否を確認（未評価）" if state == "COMPLETE"
                    else "既定ブランチの検証状況を確認"}


# Public producer receipt contract. Projection only, not another test runner.
INTEGRATION_CHECKS = (
    "source_sha", "artifact_hash", "scope", "run_relation", "analysis", "negative",
    "compression", "frames", "c004_same", "c004_other", "regression", "failure_evidence",
)


def _integration_performance(value):
    """Validate producer-reported comparison lanes, not the benchmark itself."""
    fields = {"workload", "environment", "skip_condition", "rss_method", "energy_method", "lanes"}
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError("invalid performance comparison fields")
    for key in ("workload", "environment", "skip_condition", "rss_method"):
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError(f"missing performance {key}")
    energy_method = value["energy_method"]
    if energy_method is not None and (not isinstance(energy_method, str) or not energy_method.strip()):
        raise ValueError("invalid energy method")
    if not isinstance(value["lanes"], list) or not value["lanes"]:
        raise ValueError("performance lanes must be a nonempty list")
    lane_fields = {"executor", "skip", "workers", "wall_seconds", "peak_tree_rss_bytes",
                   "estimated_energy_j", "result_match", "detail"}
    seen = set()
    for lane in value["lanes"]:
        if not isinstance(lane, dict) or lane.keys() != lane_fields:
            raise ValueError("invalid performance lane fields")
        executor, skip, workers = lane["executor"], lane["skip"], lane["workers"]
        if executor not in ("serial", "xdist", "nagoyaction") or type(skip) is not bool:
            raise ValueError("invalid performance condition")
        if type(workers) is not int or workers < 1 or (executor == "serial" and workers != 1):
            raise ValueError("invalid worker count")
        identity = executor, skip, workers
        if identity in seen:
            raise ValueError("duplicate performance condition")
        seen.add(identity)
        for key in ("wall_seconds", "estimated_energy_j"):
            number = lane[key]
            if number is not None and (type(number) not in (int, float) or
                                       number < 0 or (type(number) is float and not math.isfinite(number))):
                raise ValueError(f"invalid performance metric {key}")
        rss = lane["peak_tree_rss_bytes"]
        if rss is not None and (type(rss) is not int or rss < 0):
            raise ValueError("invalid process-tree peak RSS")
        if lane["estimated_energy_j"] is not None and energy_method is None:
            raise ValueError("estimated energy requires a method")
        if lane["result_match"] not in ("pass", "fail", "unknown"):
            raise ValueError("invalid performance result match")
        if not isinstance(lane["detail"], str) or not lane["detail"].strip():
            raise ValueError("performance lane requires evidence or unmeasured reason")
    return value


def integration_receipt(value):
    """Keep producer facts separate from observed CI; never infer a test pass."""
    if not isinstance(value, dict):
        raise ValueError("integration receipt must be an object")
    fields = {"run_id", "attempt", "artifact_run_id", "artifact_attempt", "scope",
              "artifact_scope", "artifact_source_sha", "artifact_sha256", "checks", "performance"}
    if value.keys() - fields:
        raise ValueError("unknown integration receipt field")
    result = {}
    for key in ("run_id", "attempt", "artifact_run_id", "artifact_attempt"):
        item = value.get(key)
        if item is not None and (type(item) is not int or item < 1):
            raise ValueError(f"invalid integration receipt {key}")
        result[key] = item
    for key in ("scope", "artifact_scope"):
        item = value.get(key)
        if item is not None and (not isinstance(item, str) or not item.strip()):
            raise ValueError(f"invalid integration receipt {key}")
        result[key] = item
    for key, size in (("artifact_source_sha", 40), ("artifact_sha256", 64)):
        item = value.get(key)
        if item is not None and (not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{%d}" % size, item)):
            raise ValueError(f"invalid integration receipt {key}")
        result[key] = item
    checks = value.get("checks", {})
    if not isinstance(checks, dict) or checks.keys() - set(INTEGRATION_CHECKS):
        raise ValueError("unknown integration check")
    result["checks"] = {}
    for key in INTEGRATION_CHECKS:
        check = checks.get(key, {"status": "unknown"})
        if not isinstance(check, dict) or check.keys() - {"status", "detail"} or check.get("status") not in ("pass", "fail", "unknown", "na"):
            raise ValueError(f"invalid integration check {key}")
        detail = check.get("detail")
        if detail is not None and not isinstance(detail, str):
            raise ValueError(f"invalid integration check detail {key}")
        if check["status"] != "unknown" and not (detail and detail.strip()):
            raise ValueError(f"integration check {key} requires producer evidence or reason")
        if key in ("c004_same", "c004_other") and check["status"] == "na":
            raise ValueError("C004 check cannot be declared not applicable; omit for other tests")
        result["checks"][key] = {"status": check["status"], "detail": detail}
    if "performance" in value:
        result["performance"] = _integration_performance(value["performance"])
    return result


def explain_integrations(rows, pins, parent_heads, evidence=None):
    """Deterministic explanations from observed refs, never compatibility inference.

    parent_heads is read at the observed parent default-branch SHA, not the build
    checkout (which may be a PR). Evidence is a producer report, not CI proof.
    """
    evidence = evidence or {}
    parent = next((r for r in rows if r["repository"] == OWNER), None)
    for row in rows:
        name, sha = row["repository"], row.get("head_sha")
        refs = [{"kind": "vendor", "consumer": p.get("repository"), "sha": p.get("commit"),
                 "revision": p.get("lock_revision")}
                for p in pins if p.get("source_repository") == repository(name)]
        full = repository(name)
        if full in parent_heads:
            refs.append({"kind": "parent-baseline", "consumer": OWNER,
                         "sha": parent_heads[full].get("sha"),
                         "revision": parent.get("head_sha") if parent else None})
        for ref in refs:
            ref["state"] = "unknown" if not sha or not ref["sha"] else "match" if ref["sha"] == sha else "different"
        row["references"] = refs
        row["explanations"] = []
        if any(r["state"] == "different" for r in refs):
            row["reference_state"] = "different"
            row["explanations"].append("参照先が現在の先端と相違。更新候補あり（互換性は未評価）")
        elif refs and all(r["state"] == "match" for r in refs):
            row["reference_state"] = "match"
            row["explanations"].append("観測できた固定SHAは現在の先端と一致")
        else:
            row["reference_state"] = "unknown"
            row["explanations"].append("参照の登録なし、または観測不足。更新不要とは判定しない")
        if row["reference_state"] == "match":
            row["explanations"].append("親CI: " + STATE_LABEL.get((parent or {}).get("ci"), "未取得")
                                       + "。親子の互換性は未評価")
        if row.get("ci") == "COMPLETE":
            row["next"] = ("参照差分を確認して更新・再検証" if row["reference_state"] == "different"
                           else "親側CIの完了待ち" if row["reference_state"] == "match" and (parent or {}).get("ci") == "RUNNING"
                           else "親側CIの失敗を確認" if row["reference_state"] == "match" and (parent or {}).get("ci") == "FAILED"
                           else "観測した子・親CIは成功。互換性・完了条件を確認" if row["reference_state"] == "match" and (parent or {}).get("ci") == "COMPLETE"
                           else "参照と親側の検証状況を確認")
        reports = evidence.get(name, [])
        row["evidence"] = []
        for report in reports:
            if not isinstance(report, dict) or not re.fullmatch(r"[0-9a-f]{40}", str(report.get("sha", ""))):
                raise ValueError("integration evidence requires a full SHA")
            if not isinstance(report.get("facts", []), list) or not all(isinstance(x, str) for x in report.get("facts", [])):
                raise ValueError("integration evidence facts must be strings")
            record = {"sha": report["sha"], "current": bool(sha and report["sha"] == sha),
                      "command": str(report.get("command", "")), "result": str(report.get("result", "")),
                      "facts": report.get("facts", []), "source": str(report.get("source", ""))}
            if "receipt" in report:
                # Public immutable commit/file or exact Actions attempt, not a Site URL.
                if not re.fullmatch(r"https://github\.com/myon-bioinformatics/[A-Za-z0-9_.-]+/(?:blob/[0-9a-f]{40}/[^\s?#]+|commit/[0-9a-f]{40}|actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*)", record["source"]):
                    raise ValueError("integration receipt requires an immutable public evidence URL")
                record["receipt"] = integration_receipt(report["receipt"])
                action = re.fullmatch(r"https://github\.com/myon-bioinformatics/([^/]+)/actions/runs/([1-9][0-9]*)/attempts/([1-9][0-9]*)", record["source"])
                if action and (action[1].casefold() != name.casefold() or
                               int(action[2]) != record["receipt"]["run_id"] or
                               int(action[3]) != record["receipt"]["attempt"]):
                    raise ValueError("integration receipt Actions URL identity mismatch")
            row["evidence"].append(record)
    return rows


def load_previous(source):
    """Previous data.json from a path or an HTTPS URL (the deployed page); missing is not an error."""
    if not source:
        return None
    if source.startswith("https://"):
        try:
            with urllib.request.urlopen(source, timeout=30) as response:  # noqa: S310 - explicit https only
                return json.loads(response.read(2_000_000).decode("utf-8"))
        except (OSError, ValueError):
            return None
    path = Path(source)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


# ---------------------------------------------------------------- naming conventions (fleet-wide drift check)

# Mirrors the table in templates/README.md ("Workflow file and display names across repositories").
CONVENTIONS = {
    "workflow_names": {"ci.yml": "CI", "actionlint.yml": "Validate GitHub Actions", "pages.yml": "Pages",
                       "platform-matrix.yml": "Platform matrix", "openwebui-docker-smoke.yml": "OpenWebUI Docker smoke"},
    # A workflow whose display name says it plays one of these roles belongs in the canonical file.
    "role_by_name": {"ci": "ci.yml", "tests": "ci.yml", "test": "ci.yml", "pages": "pages.yml"},
    "job_ids": {"test-locked": "vendor-locked", "junit-identity": "failure-identity", "resolve-aoi": "resolve-vendor",
                "deps": "resolve-vendor", "aoi": "resolve-vendor", "pytest": "test", "unittest": "test"},
    "job_names": {"vendor-locked": "Vendor locked baseline", "vendor-lock": "Vendor lock", "vendor-dispatch": "Vendor dispatch"},
    "github_files": {".github/PULL_REQUEST_TEMPLATE.md": ".github/pull_request_template.md"},
    # Generated document trees that keep their own naming (cycle logs, pattern catalogues).
    "docs_exempt": {"Aoi": ("docs/",), "flutter_navigation_basic": ("docs/",)},
    # The hub keeps several test lanes instead of one ci.yml; a child's second lane that the parent locks by digest stays.
    "ci_exempt": ("myon-bioinformatics",),
    "ci_exempt_files": {"flutter_navigation_basic": ("non-dart.yml",)},
}
_WORKFLOW_FILE = re.compile(r"[a-z0-9][a-z0-9-]*\.yml\Z")
_DOC_FILE = re.compile(r"[a-z0-9][a-z0-9.-]*\.md\Z")


def workflow_facts(text):
    """name:, job ids (2-space keys under jobs:) and workflow_run names from one workflow file, without YAML."""
    name = re.search(r"^name:\s*(.+?)\s*$", text, re.M)
    jobs = []
    in_jobs = False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line) if in_jobs else None
        if m:
            jobs.append(m.group(1))
    job_names = dict(re.findall(r"^  ([A-Za-z0-9_-]+):\s*\n(?:    .*\n)*?    name:\s*(.+?)\s*$", text, re.M))
    triggers = []
    run = re.search(r"^\s+workflow_run:\s*\n((?:\s{4,}.*\n)+)", text, re.M)
    if run:
        body = run.group(1)
        inline = re.search(r"workflows:\s*\[([^\]]*)\]", body)
        if inline:
            triggers = [x.strip().strip("'\"") for x in inline.group(1).split(",") if x.strip()]
        else:
            listed = re.search(r"workflows:\s*\n((?:\s+-\s*.+\n)+)", body)
            if listed:
                triggers = [re.sub(r"^\s*-\s*", "", x).strip().strip("'\"") for x in listed.group(1).splitlines()]
    on_block = re.search(r"^(?:on|\"on\"|'on'|true):[ \t]*(.*)\n((?:  \S.*\n|[ \t]*\n|\s{3,}.*\n)*)", text, re.M)
    events = []
    bodies = {}
    if on_block:
        inline = on_block.group(1).strip()
        if inline:
            events = [x.strip() for x in inline.strip("[]").split(",") if x.strip()]
            bodies = {event: ("", []) for event in events}
        else:
            events = re.findall(r"^  ([A-Za-z_]+):", on_block.group(2), re.M)
            current = None
            for line in on_block.group(2).splitlines():
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                for cut in (m.start() for m in re.finditer(r"\s#", line)):
                    if line[:cut].count('"') % 2 == 0 and line[:cut].count("'") % 2 == 0:
                        line = line[:cut].rstrip()
                        break
                head = re.match(r"^  ([A-Za-z_]+):[ \t]*(.*)$", line)
                if head:
                    current = head.group(1)
                    bodies[current] = (head.group(2).strip(), [])
                elif current is not None:
                    bodies[current][1].append(line)
    return {"name": name.group(1).strip().strip("'\"") if name else None, "jobs": jobs, "job_names": job_names,
            "workflow_run": triggers, "events": events,
            "push": _push_filters(*bodies["push"]) if "push" in bodies else None,
            "schedule": _schedule_crons(*bodies["schedule"]) if "schedule" in bodies else None}


_PUSH_FILTERS = ("branches", "branches-ignore", "tags", "tags-ignore", "paths", "paths-ignore")


def _push_filters(inline, lines):
    """push filters of one ``on:`` block; complete is False for any form not read here."""
    filters, key, complete = {}, None, inline in ("", "{}", "null", "~")
    for line in lines:
        entry = re.match(r"^    ([a-z-]+):[ \t]*(.*)$", line)
        item = re.match(r"^\s{6,}-\s*(.+?)\s*$", line)
        if entry and entry.group(1) in _PUSH_FILTERS and entry.group(1) not in filters:
            key, value = entry.group(1), entry.group(2).strip()
            filters[key] = [x.strip().strip("'\"") for x in value[1:-1].split(",") if x.strip()] \
                if value.startswith("[") and value.endswith("]") else []
            complete = complete and (not value or value.startswith("["))
        elif item and key is not None:
            filters[key].append(item.group(1).strip("'\""))
        else:
            complete = False
    return {"filters": filters, "complete": complete}


def _schedule_crons(inline, lines):
    """cron strings of one ``schedule:`` list; complete is False for any other form."""
    crons = []
    complete = inline == ""
    for line in lines:
        match = re.match(r"^\s+-\s*cron:\s*([\"'])(.+?)\1\s*$", line)
        if match:
            crons.append(match.group(2))
        else:
            complete = False
    return {"crons": crons, "complete": complete and bool(crons)}


def check_conventions(repo, paths, workflows):
    """Findings for one repository: paths = tracked file paths, workflows = {file name: text}."""
    rules = CONVENTIONS
    found = []
    def add(rule, path, current, expected):
        found.append({"repository": repo, "rule": rule, "path": path, "found": current, "expected": expected})
    names = {}
    for file, text in sorted(workflows.items()):
        facts = workflow_facts(text)
        names[facts["name"]] = file
        if not _WORKFLOW_FILE.fullmatch(file):
            add("workflow-file", f".github/workflows/{file}", file, "lowercase, hyphens, .yml")
        if facts["events"] == ["workflow_dispatch"]:
            add("dispatch-only", f".github/workflows/{file}", "workflow_dispatch のみ", "削除候補（手動専用）か、トリガーを足す")
        canonical = rules["workflow_names"].get(file)
        if canonical and facts["name"] != canonical:
            add("workflow-name", f".github/workflows/{file}", facts["name"], canonical)
        role = rules["role_by_name"].get((facts["name"] or "").lower())
        if not role and "actions/deploy-pages@" in text:
            role = "pages.yml"
        if not role and "ci.yml" not in workflows and file not in rules["workflow_names"] \
                and "reusable-junit-identity.yml" in text and "pull_request" in text:
            role = "ci.yml"  # no main lane yet: a junit-reporting PR lane is the candidate
        exempt_ci = role == "ci.yml" and (repo in rules["ci_exempt"] or file in rules["ci_exempt_files"].get(repo, ()))
        if role and file != role and not file.startswith("reusable-") and not exempt_ci:
            add("workflow-role", f".github/workflows/{file}", file, role)
        if file == "ci.yml":
            for job in facts["jobs"]:
                if job in rules["job_ids"]:
                    add("job-id", f".github/workflows/{file}#{job}", job, rules["job_ids"][job])
                wanted = rules["job_names"].get(job)
                if wanted and facts["job_names"].get(job) not in (None, wanted):
                    add("job-name", f".github/workflows/{file}#{job}", facts["job_names"].get(job), wanted)
    for file, text in sorted(workflows.items()):
        for target in workflow_facts(text)["workflow_run"]:
            if target not in names:
                add("workflow-run", f".github/workflows/{file}", target, "an existing workflow name")
    exempt = rules["docs_exempt"].get(repo, ())
    odd = [p for p in paths if p.startswith("docs/") and p.endswith(".md") and not p.startswith(exempt)
           and p.rsplit("/", 1)[1] != "README.md" and not _DOC_FILE.fullmatch(p.rsplit("/", 1)[1])]
    if odd:
        add("doc-file", ", ".join(odd[:5]) + (f" … (+{len(odd) - 5})" if len(odd) > 5 else ""), f"{len(odd)} file(s)", "lowercase kebab-case .md")
    for path, expected in rules["github_files"].items():
        if path in paths:
            add("github-file", path, path, expected)
    return found


def conventions_repository(name):
    """Fetch the tree and workflow texts of one repository and check them (public API)."""
    if ghi is None:
        raise RuntimeError("GHI unavailable")
    full = repository(name)
    branch = ghi.request("GET", f"/repos/{full}")["default_branch"]
    tree = ghi.request("GET", f"/repos/{full}/git/trees/{branch}?recursive=1")
    paths = [x["path"] for x in tree.get("tree", []) if x.get("type") == "blob"]
    workflows = {}
    for path in paths:
        if path.startswith(".github/workflows/") and path.count("/") == 2 and path.endswith((".yml", ".yaml")):
            blob = ghi.request("GET", f"/repos/{full}/contents/{path}?ref={branch}")
            workflows[path.rsplit("/", 1)[1]] = base64.b64decode(blob.get("content") or "").decode("utf-8", "replace")
    return check_conventions(name, paths, workflows), tree.get("truncated", False)


def conventions(repos=None):
    """Fleet-wide drift report: {"repositories", "findings", "errors"}; empty findings means everything matches."""
    names = list(repos) if repos else organization_repositories()
    findings, errors = [], []
    for name in names:
        try:
            rows, truncated = conventions_repository(name)
            findings.extend(rows)
            if truncated:
                errors.append({"repository": name, "error": "TruncatedTree", "detail": "tree listing truncated; findings may be incomplete"})
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            errors.append({"repository": name, "error": type(exc).__name__, "detail": _detail(exc)})
    return {"repositories": names, "findings": findings, "errors": errors}


def render_conventions(report):
    lines = [f"{len(report['findings'])} finding(s) across {len(report['repositories'])} repositories"]
    for f in report["findings"]:
        lines.append(f"  {f['repository']:28} {f['rule']:14} {f['path']}: {f['found']!s} -> {f['expected']}")
    for e in report["errors"]:
        lines.append(f"  ! {e['repository']}: {e['error']} {e['detail']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- audit page (consumer, read-only)

def _load_pysaiyanweboo():
    """📦 The pinned PySaiyanWeBoo (pyproject ``pages`` group): ``uv run --group pages``."""
    try:
        return importlib.import_module("pysaiyanweboo")
    except ImportError as exc:
        raise RuntimeError("pysaiyanweboo is not installed: run with `uv run --locked --group pages`") from exc


def _wide_table(ui, headers, rows, *, caption, **table):
    """↔️ A ``ui.table`` in its own sideways scroll box (PSWB ``scroll_html``), named by its caption, so a wide report
    never widens a phone's page."""
    return ui.scroll_html(ui.table(headers, rows, caption=caption, **table), label=caption, kind="table")


def _link(ui, text, url):
    return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(text)}</a>'


def _record_row(ui, r, index):
    ci = ui.badge(STATE_LABEL.get(r["ci"], r["ci"]))
    flags = []
    if r.get("conflict"):
        flags.append(ui.badge("競合"))
    for dep in r.get("depends_on", []):
        flags.append(ui.badge("先行 " + dep))
    if r.get("draft"):
        flags.append(ui.badge("draft"))
    branch = f'{r.get("head_ref", "")} → {r.get("base_ref", "")}' if r["kind"] == "pr" else ", ".join(r.get("labels", []))
    return (_link(ui, f'{r["repository"]} #{r["number"]}', r["url"]), escape(r["title"]), escape(branch), ci, " ".join(flags),
            ui.draft_select(RECORD_STATES, key=r["id"] + ":state", id=f"state-{index}", label="状態", selected=r["state"] if r["state"] in dict(RECORD_STATES) else ""),
            ui.draft_textarea(key=r["id"] + ":notes", id=f"notes-{index}", label="メモ", value=r["notes"], rows=2))


def render_dependency_report(snapshot):
    """Escaped shared report for both Pages entry points (PSWB's table, in its own scroll box)."""
    ui = _load_pysaiyanweboo()
    plan = snapshot.get("dependency_plan", {})
    labels = {"match": "一致", "different": "不一致（互換性未評価）", "unknown": "確認不能"}
    pins = snapshot.get("vendor_pins", [])
    rows = [tuple(str(value) for value in (r.get("repository", ""), r.get("destination", ""), r.get("source_repository", ""),
                                          r.get("commit", ""), r.get("main_sha", ""), labels[r["freshness"]])) for r in pins]
    return ('<section class="card"><h2>依存順序・固定SHA</h2>'
            '<p>順序は構造上の推奨です。CI・レビュー・競合は別途確認してください。SHA不一致は古さや互換性違反を断定しません。</p>'
            + ''.join(f'<p>{label}: {escape(json.dumps(plan.get(key, []), ensure_ascii=False))}</p>'
                      for label, key in (("推奨統合順序", "order"), ("循環（代表経路）", "cycle"),
                                         ("存在しない参照", "missing"), ("統合待ち", "waiting"),
                                         ("順序計算不能", "blocked"), ("不明な依存元", "unknown_owners")))
            + _wide_table(ui, ("利用側", "配置先", "提供元", "固定SHA", "main SHA", "一致判定"), rows,
                          caption=f"固定SHA（{len(rows)}件）") + '</section>')


def render_audit_html(snapshot, *, asset_base=".", title="Repository audit — myon-bioinformatics"):
    """Read-only dashboard from a snapshot: queue / compare / weekly / done views built with web_ui helpers."""
    ui = _load_pysaiyanweboo()
    records = snapshot["records"]
    summary = snapshot["summary"]
    columns = ("記録", "件名", "ブランチ / ラベル", "CI", "状態フラグ", "状態", "メモ")
    rows = {rid: _record_row(ui, r, i) for i, (rid, r) in enumerate((r["id"], r) for r in records)}
    def table(name, selected, caption):
        chosen = [r for r in records if selected(r)]
        return _wide_table(ui, columns, [rows[r["id"]] for r in chosen], id=f"table-{name}", caption=f"{caption}（{len(chosen)}件）",
                             trusted_html=True, row_ids=tuple(r["id"] for r in chosen))
    changes = snapshot.get("changes", {})
    changed = set(changes.get("new", [])) | set(changes.get("changed", []))
    fleet = snapshot.get("fleet")
    views = (("queue", "◫ 作業キュー"), ("compare", "⇄ 依存・競合"), ("weekly", "▦ 週次差分"), ("rules", "⚖ 規約ずれ"),
             *((("fleet", "🔗 依存・更新"),) if fleet else ()), ("done", "✓ 完了"))
    tiles = ui.stat_tiles((("リポジトリ", summary["repositories"]), ("オープンPR", summary["pull_requests"]), ("Issue", summary["issues"]),
                           ("CI失敗", summary["ci_failed"], "最新 head の check-runs"), ("競合", summary["conflicts"], "mergeable=false"),
                           ("積み上げPR", summary["stacked"], "base が他 PR の head"), ("規約ずれ", summary.get("conventions", 0), "名前の規約との差"),
                           ("完了記録", summary["done"])))
    notice = "読み取り専用の公開 API 観測（gh_identity 経由、親の ci_status.py --audit が生成）。状態・メモはこのブラウザの下書きで、JSON 書き出しを site/records.jsonl に取り込むと次回の生成に反映されます。"
    errors = "".join(f"<li>{escape(e['repository'])}: {escape(e['error'])}</li>" for e in snapshot.get("errors", []))
    head = (f'<header class="ui-panel"><h1>{escape(title)}</h1><p class="ui-muted">生成 {escape(snapshot["generated_at"])} · '
            f'{escape(snapshot["owner"])}</p>{ui.view_tabs(views)}</header>'
            f'<p class="ui-muted">{escape(notice)}</p>{tiles}'
            + (f'<details class="ui-panel"><summary>取得できなかったリポジトリ</summary><ul>{errors}</ul></details>' if errors else ""))
    bar = (f'<div class="ui-records-bar">{ui.filter_input("table-queue", id="filter-queue", label="絞り込み", count_id="count-queue")}'
           f'<span id="count-queue" class="ui-muted"></span>{ui.records_io(filename="records.json")}</div>')
    queue = f'<section id="queue" data-ui-view="queue">{bar}{table("queue", lambda r: r["state"] != "done", "未完了の PR / Issue")}</section>'
    compare = (f'<section id="compare" data-ui-view="compare" hidden><p class="ui-muted">base が他のオープン PR の head と一致するものを依存候補、GitHub の mergeable=false を競合として表示します。</p>'
               f'{render_dependency_report(snapshot)}{table("compare", lambda r: r["kind"] == "pr" and (r.get("depends_on") or r.get("conflict")), "依存・競合のある PR")}</section>')
    weekly = (f'<section id="weekly" data-ui-view="weekly" hidden><p class="ui-muted">前回の公開スナップショットと比べて新規・head/CI 変化のあった記録。消えた記録: '
              f'{escape(", ".join(changes.get("gone", [])) or "なし")}</p>{table("weekly", lambda r: r["id"] in changed, "変化した記録")}</section>')
    findings = snapshot.get("conventions", [])
    rules = (f'<section id="rules" data-ui-view="rules" hidden><p class="ui-muted">templates/README.md の命名規約（ci.yml=CI、pages.yml=Pages、resolve-vendor / vendor-locked / failure-identity、docs/ はケバブケース）との差。'
             f'直すときは該当リポジトリに 1 PR（リネームだけなら他 PR より先にマージ）。</p>'
             + _wide_table(ui, ("リポジトリ", "規約", "対象", "現状", "期待"), [(f["repository"], f["rule"], f["path"], str(f["found"]), f["expected"]) for f in findings],
                             id="table-rules", caption=f"規約ずれ（{len(findings)}件）") + "</section>")
    done = f'<section id="done" data-ui-view="done" hidden>{table("done", lambda r: r["state"] == "done", "完了記録")}</section>'
    body = ui.records_board(head + queue + compare + weekly + rules + render_fleet_section(ui, fleet) + done, id="audit")
    return ui.render_document(trusted_html=f'<main class="ui-page">{body}</main>', title=title, css=ui.bundled_css(),
                              scripts=ui.shared_scripts(asset_base, names=("views.js", "records.js")))


FLEET_LABEL = {"success": "✅ 成功", "failure": "❌ 失敗", "updated": "🔄 内容相違（更新候補）", "skipped": "⏭️ スキップ",
               "blocked": "⛔ ブロック", "unavailable": "❔ 取得不能", "insufficient": "❔ 情報不足"}


FLEET_FACET = {"match": "一致", "same": "同じ", "different": "相違", "unknown": "不明", "not_applicable": "—",
               "not_assessed": "未評価", "not_collected": "未取得", "unverifiable": "検証不能", "success": "成功",
               "failure": "失敗", "pending": "未判定", "running": "実行中"}


def _fleet_evidence_rows(coverage):
    """One row per repository from vendor_fleet_plan's evidence coverage: 判断の根拠 and 再テスト at a glance."""
    f = FLEET_FACET
    rows = []
    for repo, cover in sorted(coverage.items()):
        parts = []
        for key, value in sorted(cover.items()):
            kind, _, path = key.partition(":")
            if kind == "receipt" and isinstance(value, dict):
                parts.append(f"受領記録 {path}: 存在 {f.get(value['exists'])}・ハッシュ {f.get(value['digest'])}・形式 {f.get(value['format'])}")
                parts.append(f"　操作 {f.get(value['operation'])}・画面期待 {f.get(value['visual'])}・記録時コミット {f.get(value['commit'])}")
            elif kind == "receipt":
                parts.append("受領記録: " + f.get(value, value) + "（ブラウザ検証キットを使うが受領記録なし。成功扱いしない）")
            elif kind == "ledger":
                d = value["definition"]
                parts.append(f"台帳 {path}:")
                parts.append(f"　命題 {value['propositions']}（{value['rows']}行）・データ一致 {value['data_match']}・"
                             f"定義 一致{d['match']}/相違{d['different']}/不明{d['unknown']}・反例を含む {value['with_counterexamples']}")
            elif kind == "corpus":
                parts.append(f"失敗事例 {path}: {value['cases']}件（FOUND {value['found']} / NOT FOUND {value['not_found']} / HINT {value['hint']}）")
            elif kind == "record" and value.get("pins"):
                parts.append(f"固定 {path}: {value['pins']}件（一致 {value['match']}・相違 {value['different']}・不明 {value['unknown']}）")
            elif kind == "pr":
                parts.append(f"{path}: CI {f.get(value['ci'], value['ci'])}（head {str(value.get('head_sha') or '')[:8]}）")
        retest = cover.get("retest") or {}
        generated = cover.get("generated", "—")
        # Trusted cells: every value is escaped here; one fact per line keeps the repository column readable.
        rows.append((escape(repo), f"{retest.get('registered', 0)}/{retest.get('subjects', 0)}", str(retest.get("unregistered_count", 0)),
                     escape(f.get(generated, generated) if isinstance(generated, str) else str(generated)),
                     "<br>".join(escape(x) for x in parts) or "—"))
    return rows


def render_fleet_section(ui, fleet):
    """The vendor_fleet_plan report embedded in the snapshot: same rows as its CLI, JSON and Markdown."""
    if not fleet:
        return ""
    if fleet.get("status") == "unavailable":
        return (f'<section id="fleet" data-ui-view="fleet" hidden><p class="ui-muted">依存・更新の解析は今回取得できませんでした'
                f'（{escape(str(fleet.get("error", "")))}）。前回までの結果を現在の結果として表示しません。</p></section>')
    counts, targets, graph, plan = fleet["counts"], fleet["targets"]["counts"], fleet["graph"], fleet["plan"]
    code = sum(m["kind"] == "code" for m in graph.get("mutual", []))
    tiles = ui.stat_tiles((("🎯 対象", targets["target"]), ("🚫 除外", targets["excluded"]), ("❔ 情報不足", targets["insufficient"]),
                           ("🔗 依存", sum(graph["kinds"].values()), "ファイル単位の辺"), ("🔁 相互参照", code, "コード同士（情報）"),
                           ("⭕ 循環", len(graph["cycles"]), "実行順で解けない"), ("🌊 手順", len(plan["steps"]), f"{len(plan['waves'])} 段"),
                           *((FLEET_LABEL[k], counts[k]) for k in ("failure", "updated", "blocked", "unavailable"))))
    notice = (f'生成 {escape(fleet["generated_at"])} · 親 {escape((fleet.get("parent_revision") or "—")[:8])} · '
              f'各行の SHA と確認日時は観測時点のもの。リポジトリが進んだ行は「古い結果」に分け、現在の結果として表示しません。'
              f' 同じ内容は CLI <code>python -S tools/vendor_fleet_plan.py report</code> で再現できます。')
    steps = _wide_table(ui, ("段", "手順", "", "理由", "コマンド"),
                          [(str(x.get("wave", "")), x["id"], "🤖" if x["auto"] else "👤", "; ".join(x["reasons"])[:200],
                            " ".join(x.get("argv") or ["(手動)"])) for x in plan["steps"]], id="table-fleet-steps",
                          caption=f"更新・再生成・検証・記録の順序（{len(plan['steps'])}件、dry-run）")
    rows = [r for r in fleet["rows"] if r["status"] != "skipped" or r.get("kind") in ("check", "test")]
    facets = lambda r: " / ".join(FLEET_FACET.get(r.get(k), "—") for k in ("content", "commit", "compatibility")) if "content" in r else "—"
    results = _wide_table(ui, ("状態", "対象", "SHA", "確認", "内容 / コミット / 互換性", "理由"),
                            [(FLEET_LABEL[r["status"]], r["id"], (r.get("revision") or "—")[:8], r.get("checked_at") or "",
                              facets(r), str(r["reason"])[:200]) for r in rows], id="table-fleet-rows",
                            caption=f"結果（{len(rows)}件、内容が同じでスキップした {len(fleet['rows']) - len(rows)} 件は省略）")
    left = _wide_table(ui, ("区分", "番号", "内容", "詳細"), [(FLEET_LABEL.get(x["severity"], x["severity"]), x.get("no", ""), x["what"],
                                                          x["detail"]) for x in fleet.get("remaining", [])], id="table-fleet-remaining",
                         caption=f"残る対応（{len(fleet.get('remaining', []))}件、同じ事実はまとめて1件。番号は同じ事実に付き続けます）")
    packed = fleet.get("compression")
    if packed:
        notice += (f' 🗜️ {packed["rows"]}行 → {packed["facts"]}事実（往復 {"✅" if packed["roundtrip"] else "❌"}・'
                   f'識別子 {"✅" if not packed["missing_identifiers"] else "❌"}）。全依存は <a href="fleet.jsonld">fleet.jsonld</a>（JSON-LD）。')
    stale = fleet.get("stale") or []
    old = (_wide_table(ui, ("状態", "対象", "確認時 SHA", "現在 SHA", "確認"),
                         [(FLEET_LABEL[r["status"]], r["id"], (r.get("revision") or "")[:8], (r.get("current_revision") or "")[:8],
                           r.get("checked_at") or "") for r in stale], id="table-fleet-stale", caption=f"古い結果（{len(stale)}件）")
           if stale else "")
    diff = fleet.get("diff") or {}
    changed = (f'<p class="ui-muted">前回（{escape(diff["previous_at"])}）から 状態変化 {len(diff["changed"])} · 新規 {len(diff["new"])} · '
               f'消失 {len(diff["gone"])}</p>') if diff.get("previous_at") else ""
    evidence = graph.get("evidence") or {}
    proof = ""
    if evidence:
        kinds = " · ".join(f"{k} {v}" for k, v in sorted((evidence.get("kinds") or {}).items()))
        proof = (f'<p class="ui-muted">判断の根拠: {escape(kinds) or "—"}（関係ごとの記録・根拠の種類・一致判定は '
                 f'<a href="fleet.jsonld">fleet.jsonld</a>）。変更の影響先と再テスト・再検証の対象は '
                 f'<code>python -S tools/vendor_fleet_plan.py impact Repo:path</code>、公開グラフだけなら '
                 f'<code>query reverify Repo:path</code> / <code>query why Repo:path</code>。'
                 f'内容やコミットの相違は古さ・非互換を意味しません（互換性はテストで判定）。</p>'
                 + _wide_table(ui, ("リポジトリ", "再テスト登録済み", "未登録", "生成物", "記録と検証証拠"),
                                 _fleet_evidence_rows(evidence.get("coverage") or {}), id="table-fleet-evidence", trusted_html=True,
                                 caption=f"判断の根拠・再テスト（自動、{len(evidence.get('coverage') or {})}件）"))
    return (f'<section id="fleet" data-ui-view="fleet" hidden><p class="ui-muted">{notice}</p>{tiles}{changed}{left}{steps}{results}{proof}{old}</section>')


def write_audit_site(snapshot, directory):
    """Write data.json, index.html and the browser modules under directory; returns the written paths."""
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    (out / "data.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "index.html").write_text(render_audit_html(snapshot), encoding="utf-8")
    ui = _load_pysaiyanweboo()
    (out / "js").mkdir(exist_ok=True)
    for name in ("views.js", "records.js"):
        (out / "js" / name).write_text(ui.js_source(name), encoding="utf-8", newline="\n")
    return ["data.json", "index.html", "js/views.js", "js/records.js"]

def _detail(exc):
    """Exception text for callers, with token values removed."""
    text = str(exc).replace("\n", " ")
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        secret = os.environ.get(name)
        if secret:
            text = text.replace(secret, "***")
    return text[:500]


def brief(item):
    """One line for one target: ⏳ running, ✅ passed, ⏭️ skipped, 🚫 cancelled as counts, then each failed check by name."""
    counts, failed = {}, {}
    for check in item["checks"]:
        conclusion = check["conclusion"]
        if conclusion in ("failure", "timed_out", "action_required", "startup_failure"):
            failed[check["name"]] = failed.get(check["name"], 0) + 1
            continue
        icon = ("⏳" if check["status"] != "completed" else "✅" if conclusion == "success"
                else "🚫" if conclusion in ("cancelled", "stale") else "⏭️")
        counts[icon] = counts.get(icon, 0) + 1
    parts = [f"{icon}×{counts[icon]}" for icon in ("⏳", "✅", "⏭️", "🚫") if icon in counts]
    parts += [f"❌{name}×{number}" for name, number in failed.items()]
    name = item["repository"].removeprefix(OWNER + "/")
    return f'{name} {item["target"]} {item["state"]} | {" ".join(parts) or "—"}'


def render(rows):
    for item in rows:
        print(f'{item["repository"]}  {item["target"]}  {item["state"]}  {item["completed"]}/{item["total"]}  {item["head_sha"][:8]}')
        for check in item["checks"]:
            print(f'  {check["status"]:10} {str(check["conclusion"] or "-"):12} {check["name"]}')
            
def verify_workflow(name, workflow, head_sha, event, run_id, attempt, required_jobs=(),
                    *, ref=None, required_steps=(), latest_attempt=False):
    """Read-only proof for one expected workflow and one explicitly chosen attempt.

    Automatic adoption also requires the discovered attempt to remain the latest.
    """
    name = repository(name)
    if ref is not None and (not isinstance(ref, str) or not ref.strip()):
        raise ValueError("expected a nonempty ref")
    if head_sha is None and ref is None:
        raise ValueError("supply --ref or --head-sha")
    if head_sha is not None and not re.fullmatch(r"[0-9a-fA-F]{40}", head_sha):
        raise ValueError("expected a full head SHA")
    if not re.fullmatch(r"(?:[1-9][0-9]*|[A-Za-z0-9_.-]+\.ya?ml)", workflow):
        raise ValueError("expected a workflow ID or YAML filename")
    if not re.fullmatch(r"[a-z_]+", event) or run_id < 1 or attempt < 1:
        raise ValueError("invalid event, run ID or attempt")
    if len(set(required_jobs)) != len(required_jobs) or any(not job.strip() for job in required_jobs):
        raise ValueError("required job names must be nonempty and unique")
    steps_by_job = {}
    for job_name, step_name in required_steps:
        steps = steps_by_job.setdefault(job_name, [])
        if not job_name.strip() or not step_name.strip() or step_name in steps:
            raise ValueError("required job/step pairs must be nonempty and unique")
        steps.append(step_name)
    sha = head_sha.lower() if head_sha is not None else None
    report = dict(repository=name, workflow=workflow, head_sha=sha, event=event,
                  run_id=run_id, attempt=attempt, required_jobs=list(required_jobs),
                  observed_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    def finish(state, reason):
        return dict(report, state=state, reason=reason)
    try:
        if ghi is None:
            return finish("unknown", "observer_unavailable")
        if ref is not None:
            report["ref"] = ref
            resolved = ghi.resolve_ref(name, ref)
            report["ref_sha"] = resolved["sha"]
            if sha is not None and sha != resolved["sha"]:
                return finish("unknown", "ref_sha_mismatch")
            sha = report["head_sha"] = resolved["sha"]
        w = ghi.workflow(name, workflow)
        wid = w.get("id")
        path = w.get("path")
        if (type(wid) is not int or wid < 1 or not isinstance(path, str)
                or (str(wid) != workflow if workflow.isdigit() else Path(path).name != workflow)):
            return finish("unknown", "workflow_identity_mismatch")
        report.update(workflow_id=wid, workflow_path=path)
        observed = ghi.run(name, run_id) if latest_attempt else ghi.run(name, run_id, attempt=attempt)
        if (observed.get("workflow_id"), observed.get("run_id"), observed.get("attempt"),
                observed.get("head_sha"), observed.get("event")) != (wid, run_id, attempt, sha, event):
            report["observed_run"] = {key: observed.get(key) for key in
                                      ("workflow_id", "run_id", "attempt", "head_sha", "event", "status", "conclusion")}
            return finish("unknown", "run_identity_mismatch")
        report.update(run_status=observed.get("status"), run_conclusion=observed.get("conclusion"))
        jobs = ghi.jobs(name, run_id, attempt=attempt)
        rows = jobs.get("jobs")
        if (jobs.get("complete") is not True or not isinstance(rows, list) or not rows
                or jobs.get("count") != len(rows)
                or (jobs.get("run_id"), jobs.get("attempt")) != (run_id, attempt)):
            return finish("unknown", "incomplete_jobs")
        if any((job.get("run_id"), job.get("attempt"), job.get("head_sha")) !=
               (run_id, attempt, sha) for job in rows):
            return finish("unknown", "job_identity_mismatch")
        report["jobs"] = [{key: job.get(key) for key in ("job_id", "name", "status", "conclusion", "url")}
                          for job in rows]
        selected = []
        step_evidence = []
        if steps_by_job:
            report["required_steps"] = [{"job": job, "name": step}
                                        for job, names in steps_by_job.items() for step in names]
            report["steps"] = step_evidence
        for job_name in dict.fromkeys([*required_jobs, *steps_by_job]):
            matches = [job for job in rows if job.get("name") == job_name]
            if len(matches) != 1:
                report["unverified_job"] = {"name": job_name, "matches": len(matches)}
                return finish("unknown", "required_job_missing_or_ambiguous")
            job = matches[0]
            selected.append(job)
            for step_name in steps_by_job.get(job_name, ()):
                matches = [step for step in job.get("steps", []) if step.get("name") == step_name]
                if len(matches) != 1:
                    return finish("unknown", "required_step_missing_or_ambiguous")
                step = matches[0]
                url = ghi.step_url_from_jobs(jobs, job["job_id"], step.get("number"))
                step_evidence.append(dict(step, job=job_name, job_id=job["job_id"], url=url))
        if observed.get("status") != "completed":
            return finish("unknown", "run_not_completed")
        conclusion = observed.get("conclusion")
        failed = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
        if conclusion in failed:
            return finish("failed", "run_did_not_pass")
        if conclusion != "success":
            return finish("unknown", "run_success_unverified")
        if any(job.get("status") != "completed" or not job.get("conclusion") for job in rows):
            return finish("unknown", "job_completion_unverified")
        if any(job.get("status") == "completed" and job.get("conclusion") in failed for job in selected):
            return finish("failed", "required_job_did_not_pass")
        if any((job.get("status"), job.get("conclusion")) != ("completed", "success") for job in selected):
            return finish("unknown", "required_job_success_unverified")
        for step in step_evidence:
            if step.get("status") == "completed" and step.get("conclusion") in failed:
                return finish("failed", "required_step_did_not_pass")
        if any((step.get("status"), step.get("conclusion")) != ("completed", "success") for step in step_evidence):
            return finish("unknown", "required_step_success_unverified")
        if any(job.get("conclusion") not in ("success", "skipped") for job in rows):
            return finish("unknown", "unexpected_job_conclusion")
        if not any(job.get("conclusion") == "success" for job in rows):
            return finish("unknown", "no_successful_job_observed")
        return finish("success", None)
    except (RuntimeError, ValueError, OSError, AttributeError, TypeError):
        return finish("unknown", "observation_error")


# Provider CI policy: actual regression jobs, not merely any green check.
# New/renamed providers require an explicit declaration here. The common
# verifier and follow-main updater never infer success from a job-name pattern.
_PROVIDER_MAIN_JOBS = {
    "aoi": ("pytest (Python 3.15, main)", "pytest (Python 3.15, heavy)"),
    "ascii_artist": ("test (3.12)", "test (3.15)", "Python result parity"),
    "blueprobe": ("test (3.12)", "test (3.15)"),
    "browsertestkit": ("Stdlib and base package / Python 3.12",
                       "Images and development / Python 3.12", "python", "Python result parity",
                       "Python browser integration (Chromium)",
                       "Python browser integration (Firefox and WebKit)"),
    "cacherecycle": ("unittest (ubuntu-latest, Python 3.x)", "Python result parity"),
    "cli_args": ("test (3.15)", "Python result parity"),
    "dragowing": ("pytest (Python 3.12)", "pytest (Python 3.15)"),
    "err-o-roadrunner": ("pytest (Python 3.15)", "Python result parity"),
    # macOS portability remains in the daily full schedule (FFSS #188);
    # this policy verifies the exact main-push run, never a schedule at another SHA.
    "fluidfullspeedsimulation": ("pytest (Python 3.15)", "Compare CLI results against Python 3.15",
                                 "runtime (test_e*.py) / runtime (ubuntu-latest, 3.12)",
                                 "runtime (test_e*.py) / runtime (windows-latest, 3.15)",
                                 "runtime (test_[!e]*.py) / runtime (ubuntu-latest, 3.12)",
                                 "runtime (test_[!e]*.py) / runtime (windows-latest, 3.15)"),
    "gh_identity": ("test", "Python result parity"),
    "ironmate": ("test",),
    "makimono": ("test (3.12.15, 26.15.1, --ignore=tests/test_portable_summary.py)",
                 "test (3.15, 26.15.1, --ignore=tests/test_portable_summary.py)",
                 "test (3.12.15, 26.15.1, portable_summary)",
                 "test (3.15, 26.15.1, portable_summary)",
                 "test (3.15, 26.15.1, browser_modules, real, -k test_real_browser_modules)",
                 "test (3.15, 26.15.1, browser_modules, rest, -k 'not test_real_browser_modules')"),
    "markdown": ("test (3.15)", "Python result parity"),
    "myon-bioinformatics": ("pytest (3.15)", "Stdlib floor (Python 3.12)"),
    "myon-bioinformatics.github.io": ("static", "Python result parity"),
    "nagoyaction": ("pytest (Python 3.12)", "pytest (Python 3.15)"),
    "ontautology": ("test (3.15)",),
    "onto": ("consumer (3.12)", "consumer (3.15)"),
    "pysaiyanweboo": ("tooling", "python-floor-page-contract"),
    "pythdragoras": ("pytest (Python 3.x)", "Python result parity"),
    "queryu": ("pytest (Python 3.12)", "pytest (Python 3.15)"),
    "sakanalytics": ("pytest (Python 3.x)", "Python result parity"),
    "sciseqinfsuites": ("unittest (Python 3.12, stdlib only)", "unittest (Python 3.15, stdlib only)"),
    "talkcompress": ("pytest (Python 3.15, main)", "pytest (Python 3.15, heavy)",
                     "Python result parity", "pytest (Python 3.15, Chromium, SVG L2 pixels)"),
    "xprobe": ("pytest (ubuntu-latest, Python 3.15)", "Python result parity"),
    "yourself": ("pytest (ubuntu-latest, Python 3.15)", "Python result parity"),
}


def verify_provider_main(name, head_sha):
    """Discover and verify the provider's required main-push CI at one exact SHA.

    No fallback to PR-only checks, another SHA, skipped test jobs, an older
    attempt, or an unrelated successful workflow. This selects an observation;
    verify_workflow remains the sole verifier of the run/jobs themselves.
    """
    name = repository(name)
    if not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise ValueError("expected a full lowercase provider SHA")
    owner, provider = name.casefold().split("/")
    required = _PROVIDER_MAIN_JOBS.get(provider) if owner == OWNER.casefold() else None
    workflow = "ci.yml"
    report = dict(repository=name, head_sha=head_sha, event="push", workflow=workflow,
                  required_jobs=list(required or ()), observed_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    def unknown(reason):
        return dict(report, state="unknown", reason=reason)
    if not required:
        return unknown("provider_ci_policy_missing")
    if ghi is None:
        return unknown("observer_unavailable")
    scope = {"branch": "main", "head_sha": head_sha, "event": "push"}
    try:
        with ghi.operation(max_pages=10, max_items=1000, max_bytes=5000000, timeout=30):
            observed = ghi.workflow_run_discovery(name, workflow, **scope)
            rows = observed.get("runs")
            wid = observed.get("workflow_id")
            if (observed.get("schema") != "gh-identity-workflow-runs/1"
                    or observed.get("repository") != name
                    or observed.get("workflow_path") != ".github/workflows/" + workflow
                    or type(wid) is not int or wid < 1
                    or observed.get("filters") != scope or not isinstance(rows, list)
                    or observed.get("complete") is not True or observed.get("truncated") is not False
                    or type(observed.get("count")) is not int or observed["count"] != len(rows)):
                return unknown("provider_run_discovery_unverified")
            if len(rows) != 1:
                return unknown("provider_run_missing" if not rows else "provider_run_ambiguous")
            row = rows[0]
            if (not isinstance(row, dict)
                    or (row.get("workflow_id"), row.get("head_branch"), row.get("head_sha"), row.get("event"))
                       != (wid, "main", head_sha, "push")
                    or type(row.get("run_id")) is not int or row["run_id"] < 1
                    or type(row.get("attempt")) is not int or row["attempt"] < 1):
                return unknown("provider_run_identity_mismatch")
            return verify_workflow(name, str(wid), head_sha, "push", row["run_id"], row["attempt"],
                                   required, latest_attempt=True)
    except (RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError):
        return unknown("provider_observation_error")


# Only lanes with independently observed exact scheduled checkout verification
# are eligible. Other providers retain their existing push-only admission.
_SCHEDULED_PROVIDER_JOBS = {
    "blueprobe": ("test (3.12)", "test (3.15)", "Python result parity"),
    "queryu": ("pytest (Python 3.12)", "pytest (Python 3.15)", "Python result parity"),
    "sakanalytics": ("pytest (Python 3.x)", "Python result parity"),
}


def verify_provider_adoption(name, head_sha):
    """Prefer exact push CI; admit separately authenticated scheduled publication.

    Search only the single direct Git parent within a bounded publication window.
    A run on that parent is not itself evidence for the candidate: its archive
    and actual required jobs must identify the exact published commit and tree.
    """
    push = verify_provider_main(name, head_sha)
    name = repository(name)
    required = _SCHEDULED_PROVIDER_JOBS.get(name.split("/")[1].casefold())
    if (name.split("/")[0].casefold() != OWNER.casefold() or not required
            or push.get("reason") != "provider_run_missing" or ghi is None):
        return push
    from vendor_sync import follow_main_tree_matches
    from hashlib import sha256
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile

    def hold(reason):
        return dict(push, scheduled_reason=reason)

    try:
        with ghi.operation(max_pages=40, max_items=2500, max_bytes=8_000_000, timeout=60):
            commit = ghi.request("GET", f"repos/{name}/commits/{head_sha}")
            parents = commit.get("parents")
            if (commit.get("sha") != head_sha or not isinstance(parents, list)
                    or len(parents) != 1 or not re.fullmatch(r"[0-9a-f]{40}", parents[0]["sha"])):
                return hold("scheduled_parent_unverified")
            source = parents[0]["sha"]
            tree = commit["commit"]["tree"]["sha"]
            meta = ghi.request("GET", f"repos/{name}")
            if (meta.get("full_name") != name or meta.get("private") is not False
                    or meta.get("visibility") != "public" or meta.get("archived") is not False
                    or meta.get("default_branch") != "main" or type(meta.get("id")) is not int):
                return hold("scheduled_repository_unverified")
            live = ghi.resolve_ref(name, "main", include_tree=True)
            if ((live.get("schema"), live.get("repository"), live.get("ref"), live.get("sha"), live.get("root_tree_sha"))
                    != ("gh-identity-ref/1", name, "main", head_sha, tree)):
                return hold("scheduled_main_changed")
            stamp = datetime.datetime.fromisoformat(commit["commit"]["committer"]["date"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                return hold("scheduled_commit_time_unverified")
            since = (stamp - datetime.timedelta(hours=2)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            until = (stamp + datetime.timedelta(seconds=1)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            scope = dict(branch="main", head_sha=source, event="schedule", created_from=since, created_before=until)
            discovery = ghi.workflow_run_discovery(name, "ci.yml", **scope, max_items=12, max_pages=1)
            rows = discovery.get("runs")
            wid = discovery.get("workflow_id")
            if (discovery.get("schema") != "gh-identity-workflow-runs/1"
                    or discovery.get("repository") != name or discovery.get("filters") != scope
                    or discovery.get("workflow_path") != ".github/workflows/ci.yml"
                    or discovery.get("complete") is not True or discovery.get("truncated") is not False
                    or type(wid) is not int or not isinstance(rows, list)
                    or discovery.get("count") != len(rows)):
                return hold("scheduled_discovery_unverified")
            proofs = []
            producer = "follow-main / follow-main"
            for row in rows:
                run_id = row.get("run_id")
                if ((row.get("head_branch"), row.get("head_sha"), row.get("event"), row.get("workflow_id"))
                        != ("main", source, "schedule", wid) or type(run_id) is not int or run_id < 1):
                    return hold("scheduled_run_identity_unverified")
                if row.get("attempt") != 1 or row.get("conclusion") != "success":
                    continue
                listing = ghi.artifacts(name, run_id)
                artifacts = listing.get("artifacts")
                if (listing.get("schema") != "gh-identity-artifacts/1" or listing.get("complete") is not True
                        or (listing.get("repository"), listing.get("run_id")) != (name, run_id)
                        or not isinstance(artifacts, list) or listing.get("count") != len(artifacts)):
                    return hold("scheduled_artifact_listing_unverified")
                evidence = [a for a in artifacts if a.get("name") == "follow-main-evidence"]
                if not evidence:
                    continue
                if len(evidence) != 1:
                    return hold("scheduled_artifact_ambiguous")
                a = evidence[0]
                aid = a.get("artifact_id")
                if a.get("expired") is not False or a.get("head_sha") != source or type(aid) is not int or aid < 1:
                    continue
                archive = ghi.artifact_archive(name, run_id, aid, max_bytes=2_000_000)
                digest = sha256(archive["data"]).hexdigest()
                if ((archive.get("repository"), archive.get("run_id"), archive.get("artifact_id"),
                     archive.get("head_sha"), archive.get("name"), archive.get("sha256"))
                        != (name, run_id, aid, source, "follow-main-evidence", digest)
                        or a.get("digest") != "sha256:" + digest):
                    return hold("scheduled_artifact_digest_mismatch")
                with ZipFile(BytesIO(archive["data"])) as z:
                    members = [i for i in z.infolist() if i.filename == "follow-main-audit.json"]
                    if len(members) != 1 or members[0].file_size > 1_000_000:
                        return hold("scheduled_receipt_member_invalid")
                    with z.open(members[0]) as stream:
                        audit = json.loads(stream.read(1_000_001))
                if audit.get("final_commit_sha") != head_sha:
                    continue
                if (not follow_main_tree_matches(head_sha, tree, audit)
                        or audit.get("source_sha") != source or audit.get("base_sha") != source
                        or audit.get("validated_commit_sha") != head_sha
                        or audit.get("last_check_commit_sha") != head_sha
                        or audit.get("junit_commit_sha") != head_sha
                        or audit.get("last_check_tree_sha") != tree
                        or type(audit.get("last_check_exit_code")) is not int or audit["last_check_exit_code"] != 0
                        or not any((h.get("commit_sha"), h.get("tree_sha"), h.get("exit_code"))
                                   == (head_sha, tree, 0) and type(h.get("exit_code")) is int
                                   for h in audit.get("check_history", []))):
                    return hold("scheduled_candidate_unverified")
                junit = [a for a in artifacts if a.get("name") == "junit-follow-main-1"]
                if (len(junit) != 1 or junit[0].get("head_sha") != source
                        or junit[0].get("expired") is not False
                        or type(junit[0].get("artifact_id")) is not int
                        or not re.fullmatch(r"sha256:[0-9a-f]{64}", junit[0].get("digest") or "")):
                    return hold("scheduled_junit_unverified")
                steps = ((producer, "✅ Check final candidate and push (if safe)"),
                         (producer, "📦 Upload follow-main evidence"),
                         *((job, "Verify scheduled checkout tree") for job in required))
                proof = verify_workflow(name, str(wid), source, "schedule", run_id, 1,
                                        (producer, *required), required_steps=steps, latest_attempt=True)
                if proof.get("state") != "success":
                    return hold("scheduled_required_jobs_unverified")
                proofs.append(dict(proof, head_sha=head_sha, source_sha=source, tree_sha=tree,
                                   repository_id=meta["id"], artifact_id=aid, zip_sha256=digest,
                                   junit_artifact_id=junit[0]["artifact_id"],
                                   evidence_kind="scheduled_publication", reason="verified_scheduled_publication"))
            if len(proofs) != 1:
                return hold("scheduled_publication_missing_or_ambiguous")
            return proofs[0]
    except (RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError, BadZipFile):
        return hold("scheduled_observation_error")


def verify_provider_advance(name, head_sha, locked_commits):
    """Prove that an exact candidate does not regress any existing provider pin."""
    name = repository(name)
    report = {"repository": name, "head_sha": head_sha, "verified_ancestors": [],
              "ancestry": [], "state": "unknown", "reason": None}

    def hold(reason):
        return dict(report, reason=reason)

    if (not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha)
            or not isinstance(locked_commits, (list, tuple, set, frozenset)) or not locked_commits
            or any(not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha)
                   for sha in locked_commits)):
        return hold("advance_identity_invalid")
    if ghi is None:
        return hold("observer_unavailable")
    try:
        with ghi.operation(max_pages=10, max_items=1000, max_bytes=5000000, timeout=30):
            for locked in sorted(set(locked_commits)):
                if locked != head_sha:
                    comparison = ghi.compare_refs(name, locked, head_sha, max_items=1)
                    evidence = {key: comparison.get(key) for key in
                                ("schema", "repository", "base", "head", "status",
                                 "base_sha", "merge_base_sha", "ahead_by", "behind_by")}
                    report["ancestry"].append(evidence)
                    if (evidence["schema"] != "gh-identity-compare/1"
                            or (evidence["repository"], evidence["base"], evidence["head"]) != (name, locked, head_sha)
                            or evidence["base_sha"] != locked or evidence["merge_base_sha"] != locked
                            or evidence["status"] != "ahead"
                            or type(evidence["behind_by"]) is not int or evidence["behind_by"] != 0
                            or type(evidence["ahead_by"]) is not int or evidence["ahead_by"] < 1):
                        return hold("would_rollback_or_ancestry_unknown")
                report["verified_ancestors"].append(locked)
        return dict(report, state="success", reason="verified_forward_ancestry")
    except (RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError):
        return hold("advance_observation_error")


def verify_provider_parent(name, head_sha, locked_commits, *, verify=verify_provider_main):
    """Try just the direct parent of a main head with no observed push run.

    The caller establishes that the head's push run is absent. Never search
    past a failed, pending or ambiguous run, and never move an existing lock
    backwards. The chosen parent must independently pass the exact CI gate.
    """
    name = repository(name)
    report = {"repository": name, "requested_head_sha": head_sha, "parent_sha": None,
              "advance": None, "verification": None, "state": "unknown", "reason": None}

    def hold(reason):
        return dict(report, reason=reason)

    if (not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha)
            or not locked_commits or any(not isinstance(sha, str)
                or not re.fullmatch(r"[0-9a-f]{40}", sha) for sha in locked_commits)):
        return hold("parent_selection_identity_invalid")
    if ghi is None:
        return hold("observer_unavailable")
    try:
        with ghi.operation(max_pages=10, max_items=1000, max_bytes=5000000, timeout=30):
            commit = ghi.request("GET", f"repos/{name}/commits/{head_sha}")
            parents = commit.get("parents")
            if (commit.get("sha") != head_sha or not isinstance(parents, list)
                    or len(parents) != 1 or not isinstance(parents[0], dict)):
                return hold("direct_parent_unverified")
            parent = parents[0].get("sha")
            if not isinstance(parent, str) or not re.fullmatch(r"[0-9a-f]{40}", parent) or parent == head_sha:
                return hold("direct_parent_unverified")
            report["parent_sha"] = parent
            if all(sha == parent for sha in locked_commits):
                return hold("parent_already_locked")
        advance = verify_provider_advance(name, parent, locked_commits)
        report["advance"] = advance
        if advance["state"] != "success":
            return hold("parent_would_rollback_or_ancestry_unknown")
        # Separate bounded observation scopes; never repeat ancestry for the parent.
        proof = verify(name, parent)
        report["verification"] = proof
        if (not isinstance(proof, dict) or
                (proof.get("repository"), proof.get("head_sha"), proof.get("event"), proof.get("state"))
                != (name, parent, "push", "success")):
            return hold("parent_ci_unverified")
        return dict(report, state="success", reason="verified_direct_parent")
    except (RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError):
        return hold("parent_observation_error")


def _verify_workflow_cli(argv):
    p = argparse.ArgumentParser(prog="ci_status.py --verify-workflow",
                                description="Verify one exact Actions attempt. Exit 0 success, 1 failed, 2 unknown or invalid.")
    p.add_argument("repository", help="owner/repository")
    p.add_argument("workflow", help="workflow numeric ID or YAML filename")
    p.add_argument("--head-sha", help="expected Actions head SHA (40 hex characters)")
    p.add_argument("--ref", help="resolve a branch or tag once; with --head-sha require both to match")
    p.add_argument("--event", required=True, help="expected Actions event, e.g. pull_request or push")
    p.add_argument("--run-id", required=True, type=int, help="exact Actions run ID")
    p.add_argument("--attempt", required=True, type=int, help="exact attempt, not the latest attempt")
    p.add_argument("--require-job", action="append", default=[], help="exact required job name (repeatable)")
    p.add_argument("--require-step", nargs=2, action="append", default=[], metavar=("JOB", "STEP"),
                   help="require this exact job and its named step to pass (repeatable)")
    a = p.parse_args(argv)
    try:
        report = verify_workflow(a.repository, a.workflow, a.head_sha, a.event, a.run_id, a.attempt,
                                 a.require_job, ref=a.ref, required_steps=a.require_step)
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))
    return {"success": 0, "failed": 1, "unknown": 2}[report["state"]]


_HEARTBEAT_TRIGGER = ["AND", "event_enabled", "filters_match", "automatic_event_delivered"]


def observe_heartbeat(name, workflow_id, head_sha, *, trigger_facts, elapsed_seconds,
                      grace_seconds, event="push", occurrence_run_id=None):
    """Read one exact workflow only when its trigger is supported by the supplied facts."""
    from fleet_records import ci_heartbeat
    evaluate_facts = _load_vendor_module("ontautology").evaluate_facts
    compare_condition = _load_vendor_module("pythdragoras_conditions").compare_condition
    acquire_required = _load_vendor_module("queryu").acquire_required

    name = repository(name)
    trigger = evaluate_facts(_HEARTBEAT_TRIGGER, trigger_facts)
    expected = {"holds": True, "violated": False, "unknown": None}[trigger["verdict"]]
    if compare_condition({"seconds": grace_seconds}, {"col": "seconds", "op": ">=", "value": 0}) is not True:
        raise ValueError("grace_seconds must be nonnegative")
    nonnegative = compare_condition({"seconds": elapsed_seconds}, {"col": "seconds", "op": ">=", "value": 0})
    if nonnegative is False:
        raise ValueError("elapsed_seconds must be nonnegative")
    overdue = compare_condition({"seconds": elapsed_seconds}, {"col": "seconds", "op": ">=", "value": grace_seconds})

    # Validate the exact observation scope before making any external read.
    base = ci_heartbeat(name, workflow_id, head_sha, None, expected=expected,
                        overdue=overdue is True, event=event, occurrence_run_id=occurrence_run_id)
    key = "workflow_runs"
    source = f"https://github.com/{name}/actions/workflows/{workflow_id}"

    def select(_observations):
        return [key] if expected is True and base["reason"] != "occurrence_unverified" else []

    def fetch(_key):
        if ghi is None:
            return {"state": "unavailable", "reason": "provider_unavailable", "source": source}
        try:
            value = ghi.workflow_run_discovery(name, workflow_id, branch="main", head_sha=head_sha,
                                               event=event, start_page=1, start_offset=0)
        except (ghi.Error, OSError):
            return {"state": "unavailable", "reason": "workflow_query_failed", "source": source}
        return {"state": "observed", "value": value, "source": source}

    acquired = acquire_required(select, fetch, max_requests=1)
    observation = acquired["observations"].get(key)
    if observation and observation["state"] == "observed":
        base = ci_heartbeat(name, workflow_id, head_sha, observation["value"], expected=expected,
                            overdue=overdue is True, event=event, complete_from_start=True,
                            occurrence_run_id=occurrence_run_id)
        if overdue is None and base["reason"] == "within_grace":
            base.update(state="unverifiable", reason="grace_unknown")
    return dict(base, trigger=trigger, grace_known=overdue is not None,
                discovery_state=observation["state"] if observation else "not_requested",
                discovery_source=observation["source"] if observation else None)


def _occurrence_time(value):
    """Require explicit offset-aware evidence, never the runner's local time."""
    if not isinstance(value, str):
        raise ValueError("occurrence time must be an ISO-8601 string")
    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("occurrence time requires an offset")
    return parsed.astimezone(datetime.timezone.utc)


def observe_scheduled_heartbeat(name, workflow_id, head_sha, *, trigger_facts,
                                occurrence_window, grace_seconds, now=None):
    """Resolve one independently established schedule window before exact classification.

    The caller supplies the actual declared occurrence and proven bounds on delivery
    delay, including adjacent occurrences. This does not infer cron, invent a run,
    or treat the grace interval itself as proof of a maximum delivery delay.
    """
    required = {"scheduled_at", "window_end", "previous_window_end", "next_scheduled_at"}
    if not isinstance(occurrence_window, dict) or set(occurrence_window) != required:
        raise ValueError("schedule window requires scheduled_at, window_end and adjacent bounds")
    start, end, previous, following = (_occurrence_time(occurrence_window[key]) for key in
                                       ("scheduled_at", "window_end", "previous_window_end", "next_scheduled_at"))
    if end <= start:
        raise ValueError("schedule window must have positive duration")
    current = datetime.datetime.now(datetime.timezone.utc) if now is None else now
    if not isinstance(current, datetime.datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("observation time requires an offset")
    elapsed = max(0.0, (current - start).total_seconds())
    name = repository(name)
    base = observe_heartbeat(name, workflow_id, head_sha, trigger_facts=trigger_facts,
                             elapsed_seconds=elapsed, grace_seconds=grace_seconds, event="schedule")
    base["schedule_window"] = dict(occurrence_window)
    if base["reason"] != "occurrence_unverified":
        return base
    if previous > start or following < end:
        return dict(base, reason="occurrence_windows_overlap")
    if current < end:
        return dict(base, reason="occurrence_window_open")
    if ghi is None:
        return dict(base, reason="occurrence_observation_unavailable")
    try:
        # Search across all main SHAs: a competing occurrence on a different
        # head must not disappear behind a head_sha server filter.
        history = ghi.workflow_run_discovery(name, workflow_id, branch="main", event="schedule",
                                             start_page=1, start_offset=0, max_items=1000, max_pages=10)
    except (ghi.Error, OSError):
        return dict(base, reason="occurrence_observation_unavailable")
    scope = {"branch": "main", "head_sha": None, "event": "schedule"}
    if (not isinstance(history, dict) or history.get("schema") != "gh-identity-workflow-runs/1"
            or history.get("repository") != name or history.get("workflow_id") != workflow_id
            or history.get("filters") != scope or not isinstance(history.get("runs"), list)):
        return dict(base, reason="occurrence_scope_unverified")
    rows = history["runs"]
    if (history.get("complete") is not True or history.get("truncated") is not False
            or type(history.get("count")) is not int or history["count"] != len(rows)):
        return dict(base, reason="occurrence_observation_incomplete")
    identities, attempts = {}, set()
    for row in rows:
        if (not isinstance(row, dict) or row.get("head_branch") != "main"
                or row.get("workflow_id") != workflow_id or row.get("event") != "schedule"
                or not isinstance(row.get("head_sha"), str)
                or not re.fullmatch(r"[0-9a-f]{40}", row["head_sha"])
                or type(row.get("run_id")) is not int or row["run_id"] < 1
                or type(row.get("attempt")) is not int or row["attempt"] < 1):
            return dict(base, reason="occurrence_identity_unverified")
        try:
            created = _occurrence_time(row.get("created_at"))
        except ValueError:
            return dict(base, reason="occurrence_time_unverified")
        key = (row["run_id"], row["attempt"])
        identity = (created, row["head_sha"])
        if key in attempts or identities.get(row["run_id"], identity) != identity:
            return dict(base, reason="occurrence_identity_unverified")
        attempts.add(key)
        identities[row["run_id"]] = identity
    candidates = {rid: sha for rid, (created, sha) in identities.items() if start <= created < end}
    if len(candidates) != 1:
        return dict(base, reason="occurrence_ambiguous" if candidates else "occurrence_run_unverified")
    run_id, sha = next(iter(candidates.items()))
    if sha != head_sha:
        return dict(base, reason="occurrence_head_mismatch")
    result = observe_heartbeat(name, workflow_id, head_sha, trigger_facts=trigger_facts,
                               elapsed_seconds=elapsed, grace_seconds=grace_seconds, event="schedule",
                               occurrence_run_id=run_id)
    return dict(result, schedule_window=dict(occurrence_window))


def _heartbeat_cli(argv):
    p = argparse.ArgumentParser(prog="ci_status.py --heartbeat",
                                description="Classify a single main workflow using independently verified trigger facts.")
    p.add_argument("repository", help="owner/repository")
    p.add_argument("workflow_id", type=int, help="current numeric workflow ID")
    p.add_argument("--head-sha", required=True, help="exact main head SHA")
    p.add_argument("--event", choices=("push", "schedule", "workflow_dispatch"), default="push")
    p.add_argument("--run-id", type=int, help="independently matched run ID for a scheduled or dispatched occurrence")
    p.add_argument("--schedule-window", type=json.loads, help="independently verified non-overlapping occurrence bounds as JSON; automatically match a schedule run")
    p.add_argument("--trigger-facts", type=json.loads, default="{}", help="JSON object of independently verified facts")
    p.add_argument("--elapsed-seconds", type=float)
    p.add_argument("--grace-seconds", required=True, type=float)
    a = p.parse_args(argv)
    try:
        if a.schedule_window is not None:
            if a.event != "schedule" or a.run_id is not None or a.elapsed_seconds is not None:
                raise ValueError("--schedule-window requires schedule, without --run-id or --elapsed-seconds")
            out = observe_scheduled_heartbeat(a.repository, a.workflow_id, a.head_sha,
                                              trigger_facts=a.trigger_facts, occurrence_window=a.schedule_window,
                                              grace_seconds=a.grace_seconds)
        else:
            out = observe_heartbeat(a.repository, a.workflow_id, a.head_sha, trigger_facts=a.trigger_facts,
                                    elapsed_seconds=a.elapsed_seconds, grace_seconds=a.grace_seconds, event=a.event,
                                    occurrence_run_id=a.run_id)
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(out, ensure_ascii=False))
    return 2 if out["state"] == "unverifiable" else 1 if out["state"] in ("failure", "not_collected") else 0


def _timing_cli(argv):
    from fleet_records import ci_timing
    p = argparse.ArgumentParser(prog="ci_status.py --timing",
                                description="Read exact Actions attempt job/step timing, without modifying CI.")
    p.add_argument("repository")
    p.add_argument("--head-sha", required=True)
    p.add_argument("--event", required=True)
    p.add_argument("--run-id", required=True, type=int)
    p.add_argument("--attempt", required=True, type=int)
    a = p.parse_args(argv)
    name = repository(a.repository)
    # Validate the expected identity before any network read.
    try:
        ci_timing(name, a.head_sha, a.event, a.run_id, a.attempt, None, None)
    except ValueError as exc:
        p.error(str(exc))
    try:
        if ghi is None:
            raise RuntimeError("observer_unavailable")
        run = ghi.run(name, a.run_id, attempt=a.attempt)
        jobs = ghi.jobs(name, a.run_id, attempt=a.attempt)
        out = ci_timing(name, a.head_sha, a.event, a.run_id, a.attempt, run, jobs)
    except (RuntimeError, ValueError, OSError, AttributeError, TypeError):
        out = ci_timing(name, a.head_sha, a.event, a.run_id, a.attempt, None, None)
        out["reason"] = "observation_error"
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["state"] == "observed" else 2


def _parallel_review_cli(argv):
    from fleet_records import parallel_review
    p = argparse.ArgumentParser(prog="ci_status.py --parallel-review",
                                description="Rank existing local timing reports, not a parallel-safety verdict.")
    p.add_argument("reports", nargs="+", type=Path)
    p.add_argument("--min-seconds", type=float, default=60)
    a = p.parse_args(argv)
    try:
        # Use the parent's existing recorded public inventory, not a new
        # registry or a visibility inference from supplied report names.
        registry = json.loads(Path(__file__).resolve().parents[1].joinpath("child-heads.json").read_text(encoding="utf-8"))
        allowed = set(registry["heads"]) | {OWNER + "/" + OWNER}
        out = parallel_review((json.loads(path.read_text(encoding="utf-8")) for path in a.reports),
                              allowed_repositories=allowed, min_seconds=a.min_seconds)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error("invalid or unreadable timing input: " + type(exc).__name__)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["complete_supplied_reports"] else 2


def observe_subtree_publication(head_sha, run_id, attempt=1):
    """Read one existing scheduled Aoi artifact; no re-run or new ledger."""
    from fleet_records import subtree_publication
    from hashlib import sha256
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile

    name = OWNER + "/Aoi"
    result = {"schema": "fleet-subtree-publication/1", "repository": name,
              "head_sha": head_sha, "run_id": run_id, "attempt": attempt,
              "state": "unverifiable", "reason": None}

    def fail(reason):
        return dict(result, reason=reason)

    if (not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha)
            or type(run_id) is not int or run_id < 1 or type(attempt) is not int or attempt < 1):
        raise ValueError("invalid scheduled run identity")
    # The existing evidence archive is not attempt-named. Do not attribute an
    # overwritten artifact to any attempt of a retried run.
    if attempt != 1 or ghi is None:
        return fail("artifact_attempt_unverified" if attempt != 1 else "observer_unavailable")
    job = "follow-main / follow-main"
    try:
        proof = verify_workflow(name, "shared-tools-lock.yml", head_sha, "schedule", run_id, attempt,
                                (job,), latest_attempt=True, required_steps=(
                                    (job, "✅ Check final candidate and push (if safe)"),
                                    (job, "📦 Upload follow-main evidence")))
        if proof.get("state") != "success":
            return fail("scheduled_producer_unverified")
        listing = ghi.artifacts(name, run_id)
        if (listing.get("schema") != "gh-identity-artifacts/1" or listing.get("complete") is not True
                or (listing.get("repository"), listing.get("run_id")) != (name, run_id)
                or listing.get("count") != len(listing["artifacts"])):
            return fail("artifact_listing_incomplete")
        evidence = [a for a in listing["artifacts"] if a.get("name") == "follow-main-evidence"]
        if len(evidence) != 1:
            return fail("artifact_missing_or_ambiguous")
        meta = evidence[0]
        if (meta.get("expired") is not False or meta.get("head_sha") != head_sha
                or type(meta.get("artifact_id")) is not int or meta["artifact_id"] < 1):
            return fail("artifact_identity_unverified")
        archive = ghi.artifact_archive(name, run_id, meta["artifact_id"], max_bytes=2_000_000)
        digest = sha256(archive["data"]).hexdigest()
        if ((archive.get("repository"), archive.get("run_id"), archive.get("artifact_id"),
             archive.get("head_sha"), archive.get("name"), archive.get("sha256"))
                != (name, run_id, meta["artifact_id"], head_sha, meta["name"], digest)
                or meta.get("digest") != "sha256:" + digest):
            return fail("artifact_digest_or_identity_mismatch")
        result.update(artifact_id=meta["artifact_id"], zip_sha256=digest)
        with ZipFile(BytesIO(archive["data"])) as z:
            def read(member):
                entries = [i for i in z.infolist() if i.filename == member]
                if len(entries) != 1 or entries[0].file_size > 1_000_000:
                    raise ValueError("receipt_member_missing_ambiguous_or_too_large")
                with z.open(entries[0]) as stream:
                    data = stream.read(1_000_001)
                if len(data) > 1_000_000:
                    raise ValueError("receipt_member_too_large")
                return json.loads(data)
            audit = read("follow-main-audit.json")
            if audit.get("schema") != "follow-main/1" or audit.get("source_sha") != head_sha:
                return fail("run_receipt_identity_mismatch")
            if audit.get("status") == "unchanged" and audit.get("pushed") is False:
                return dict(result, state="not_published", reason="unchanged_candidate")
            if audit.get("status") != "pushed" or audit.get("pushed") is not True:
                return fail("publication_not_verified")
            prepared = read("follow-main-before.json")
        base, final = audit["base_sha"], audit["final_commit_sha"]
        if not all(isinstance(s, str) and re.fullmatch(r"[0-9a-f]{40}", s) for s in (base, final)):
            return fail("invalid_commit_identity")
        # Bind the original candidate JUnit metadata, not the collector's attempt.
        junit = [a for a in listing["artifacts"] if a.get("name") == "junit-follow-main-1"]
        if len(junit) != 1 or junit[0].get("head_sha") != head_sha or junit[0].get("expired") is not False:
            return fail("candidate_junit_unverified")
        result["junit_artifact_id"] = junit[0]["artifact_id"]
        if base != head_sha and verify_provider_advance(name, base, [head_sha])["state"] != "success":
            return fail("replanned_base_unverified")
        current = ghi.tree(name, "main", depth=1)
        if current["commit_sha"] != final and verify_provider_advance(name, current["commit_sha"], [final])["state"] != "success":
            return fail("publication_not_on_observed_main")
        published = current if current["commit_sha"] == final else ghi.tree(name, final, depth=1)
        previous = ghi.tree(name, base, depth=1)
        registry_file = ghi.remote_file(name, "child-heads.json", base)
        if (registry_file.get("repository"), registry_file.get("commit"), registry_file.get("path")) != (name, base, "child-heads.json"):
            return fail("registry_identity_mismatch")
        registry = json.loads(registry_file["text"])
        comparison = ghi.compare_refs(name, base, final, max_items=250)
        # Both the source commit and each native merge are immutable Git objects;
        # deduplicate lookups even if two receipt rows reference one object.
        shas = {r["commit_sha"] for r in prepared["children"]} | {
            r["merge_sha"] for r in prepared["children"] if r.get("status") == "merged"}
        if len(shas) > 2 * len(registry["heads"]) or any(not isinstance(s, str) or not re.fullmatch(r"[0-9a-f]{40}", s) for s in shas):
            return fail("invalid_child_commit_identity")
        commits = {sha: ghi.request("GET", f"repos/{name}/git/commits/{sha}") for sha in sorted(shas)}
        try:
            judgement = subtree_publication(audit, prepared, registry, previous, published, current, comparison, commits)
        except ValueError as exc:
            return fail(str(exc))
        return dict(result, **judgement)
    except (RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError, BadZipFile) as exc:
        return fail("observation_or_receipt_error:" + type(exc).__name__)


def _subtree_publication_cli(argv):
    p = argparse.ArgumentParser(prog="ci_status.py --subtree-publication",
                                description="Verify one scheduled Aoi subtree publication from existing receipts.")
    p.add_argument("--head-sha", required=True)
    p.add_argument("--run-id", required=True, type=int)
    p.add_argument("--attempt", required=True, type=int)
    a = p.parse_args(argv)
    try:
        out = observe_subtree_publication(a.head_sha, a.run_id, a.attempt)
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["state"] in ("verified", "not_published") else 2


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--subtree-publication":
        return _subtree_publication_cli(argv[1:])
    if argv and argv[0] == "--verify-workflow":
        return _verify_workflow_cli(argv[1:])
    if argv and argv[0] == "--heartbeat":
        return _heartbeat_cli(argv[1:])
    if argv and argv[0] == "--timing":
        return _timing_cli(argv[1:])
    if argv and argv[0] == "--parallel-review":
        return _parallel_review_cli(argv[1:])
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repository", nargs="?",help="OWNER/REPO or REPO#PR (default: the all-repositories view of --repos)")
    target = p.add_mutually_exclusive_group()
    target.add_argument("--pr", type=int,help="PR number in REPOSITORY")
    target.add_argument("--ref", help="observe checks at the resolved branch, tag or commit")
    p.add_argument("--refresh", action="store_true", help="Accepted for compatibility; observation is always fresh")
    p.add_argument("--format", choices=("text", "brief", "json"), default="text",
                   help="output format (default: text). brief prints one line per target: counts by icon and the failed checks by name")
    p.add_argument("--json", action="store_const", const="json", dest="format",help="print JSON instead of text")
    p.add_argument("--explain", action="store_true",
                   help="include detail and hint on observation errors; default omits exception text")
    p.add_argument("--ci-check", action="store_true", help="Exit with 1 if any observed repository state is not COMPLETE or NO CHECKS")
    p.add_argument("--repos", default="Ironmate,flutter_navigation_basic,markdown,ascii_artist",
                   help="Comma-separated repositories for the all-repositories view; REPO#PR observes that pull request")
    p.add_argument("--audit", action="store_true",
                   help="Snapshot every open PR/Issue of the organization (or --repos when --all-repos is not given) into data.json and a read-only index.html")
    p.add_argument("--all-repos", action="store_true", help="With --audit: enumerate the owner's non-archived repositories instead of --repos")
    p.add_argument("--records", metavar="JSONL", help="With --audit: user state/notes per record id (JSON Lines)")
    p.add_argument("--previous", metavar="PATH_OR_URL", help="With --audit: previous data.json for the weekly diff")
    p.add_argument("--out", metavar="DIR", help="With --audit: write data.json, index.html and js/ here")
    p.add_argument("--ignore-checks", default=",".join(IGNORED_CHECKS), metavar="NAMES",
                   help="With --audit: comma-separated check-run names that do not count as CI")
    p.add_argument("--conventions", action="store_true",
                   help="Report naming drift (workflow files / names, ci.yml job ids, docs/*.md) against templates/README.md; exit 1 when any")
    a = p.parse_args(argv)
    if a.ref is not None and (not a.ref.strip() or not a.repository or a.audit or a.conventions):
        p.error("--ref requires a repository in check observation mode")
    if a.conventions and not a.audit:
        names = None if a.all_repos else [x.strip() for x in a.repos.split(",") if x.strip()]
        report = conventions(names)
        print(json.dumps(report, ensure_ascii=False, indent=2) if a.format == "json" else render_conventions(report))
        return 2 if report["errors"] else 1 if report["findings"] else 0
    if a.audit:
        names = None if a.all_repos else [x.strip() for x in a.repos.split(",") if x.strip()]
        ignored = tuple(x.strip() for x in a.ignore_checks.split(",") if x.strip())
        snapshot = audit(names, records_path=a.records, previous=load_previous(a.previous), ignored_checks=ignored)
        if a.out:
            written = write_audit_site(snapshot, a.out)
            print(json.dumps({"schema": snapshot["schema"], "generated_at": snapshot["generated_at"], "summary": snapshot["summary"],
                              "written": written, "errors": snapshot["errors"]}, ensure_ascii=False))
        else:
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return 2 if snapshot["errors"] else 0
    if a.pr is not None and (a.pr < 1 or not a.repository):
        p.error("--pr requires a repository and positive PR number")
    names = [a.repository] if a.repository else [x.strip() for x in a.repos.split(",") if x.strip()]
    rows = []
    errors = []
    for name in names:
        name, _, number = name.partition("#")  # REPO#PR: several pull requests in one call
        try:
            rows.append(observe(name, int(number) if number else a.pr, ref=a.ref))
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            item = {"repository": name, "error": type(exc).__name__}
            if a.explain:
                item["detail"] = _detail(exc)
                item["hint"] = ("Observation failed before a CI state was known. Exit 2 wins over --ci-check. "
                                "detail is the exception text with token values removed.")
            errors.append(item)
    output = {"schema": "ci-observation/1",
              "observed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "repositories": rows, "errors": errors}
    if a.format == "json":
        print(json.dumps(output, ensure_ascii=False, indent=2))
    elif a.format == "brief":
        for item in rows:
            print(brief(item))
        for error in errors:
            print(f'{error["repository"]} UNKNOWN | ❓{error["error"]}')
    else:
        print(f'Observed at: {output["observed_at"]}')
        render(rows)
        for error in errors:
            print(f'{error["repository"]}  UNKNOWN ({error["error"]})')
            if a.explain:
                print(f'  detail: {error["detail"]}')
                print(f'  hint: {error["hint"]}')
    if errors:
        return 2
    if a.ci_check and any(r["state"] not in ("COMPLETE", "NO CHECKS") for r in rows):
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
