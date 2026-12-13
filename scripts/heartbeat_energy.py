"""Bounded, provenance-gated reader of NagoyAction's localci-budget ledger.

Never substitute elapsed Actions time for a missing energy observation. The
localci producer measures child CPU time, not the entire job. X-ray and retry
ledger wall estimates are distinct scopes and are not auto-discovered here.
"""
from collections import Counter
import hashlib
import json
import math
import re
from statistics import median

import gh_identity as ghi

ARTIFACT = "localci-budget"
MEMBER = "localci-budget.json"
MAX_BYTES = 1_000_000
RUN_PAGE = 5
EVENTS = ("push", "schedule")
SCOPE = "localci-budget/linkcheck-child-cpu/1"


class Unverified(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Unverified(reason)


def positive(value):
    return type(value) is int and value > 0


def nonnegative(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def sha(value, size):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % size, value) is not None


def stable_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def run_pair(repo, workflow_id, event="push"):
    require(event in EVENTS, "energy_event_unsupported")
    # One bounded request, not a scan of every workflow or of old artifacts.
    data = ghi.request("GET", f"repos/{repo}/actions/workflows/{workflow_id}/runs"
                              f"?branch=main&status=completed&event={event}&per_page={RUN_PAGE}&page=1")
    rows = data.get("workflow_runs") if isinstance(data, dict) else None
    require(isinstance(rows, list) and len(rows) <= RUN_PAGE, "invalid_energy_run_listing")
    selected = []
    ids = set()
    for row in rows:
        require(isinstance(row, dict) and positive(row.get("id"))
                and row.get("workflow_id") == workflow_id and row.get("head_branch") == "main"
                and row.get("status") == "completed" and row["id"] not in ids,
                "energy_run_identity_unverified")
        ids.add(row["id"])
        require(row.get("event") == event, "energy_event_mismatch")
        selected.append(row)
        if len(selected) == 2:
            break
    require(len(selected) == 2, "energy_observation_window_insufficient")
    current, previous = selected
    return previous, current


def read_ledger(repo, row):
    run_id = row["id"]
    listing = ghi.artifacts(repo, run_id, max_items=100, max_pages=1)
    require(listing.get("complete") is True, "energy_artifact_listing_incomplete")
    matches = [item for item in listing["artifacts"] if item.get("name") == ARTIFACT]
    require(len(matches) == 1, "energy_artifact_missing" if not matches else "energy_artifact_ambiguous")
    item = matches[0]
    require(item.get("expired") is False, "energy_artifact_expired_or_unverified")
    require(positive(item.get("artifact_id")) and item.get("head_sha") == row["head_sha"],
            "energy_artifact_identity_unverified")
    digest = item.get("digest")
    require(isinstance(digest, str) and digest.startswith("sha256:") and sha(digest[7:], 64),
            "energy_artifact_digest_missing")
    member = ghi.artifact_file(repo, item["artifact_id"], MEMBER, max_bytes=MAX_BYTES)
    require(member.get("complete") is True and isinstance(member.get("text"), str), "energy_artifact_unreadable")
    require(member.get("repository") == repo and member.get("run_id") == run_id
            and member.get("artifact_id") == item["artifact_id"] and member.get("head_sha") == row["head_sha"]
            and member.get("name") == ARTIFACT and member.get("member") == MEMBER,
            "energy_artifact_identity_unverified")
    require(member.get("zip_sha256") == digest[7:]
            and sha(member.get("sha256"), 64)
            and hashlib.sha256(member["text"].encode()).hexdigest() == member["sha256"],
            "energy_artifact_digest_mismatch")
    doc = json.loads(member["text"])
    evidence = {"run_id": run_id, "run_attempt": row["run_attempt"], "head_sha": row["head_sha"],
                "event": row["event"], "artifact_id": item["artifact_id"],
                "zip_sha256": member["zip_sha256"], "member_sha256": member["sha256"]}
    return doc, evidence


def observation(doc, repo, row, provider):
    """Validate the existing ledger and produce one scope-bound observation."""
    require(isinstance(doc, dict) and doc.get("github_event_sha") == row["head_sha"],
            "energy_document_identity_unverified")
    require(doc.get("acceptance") is True and doc.get("unsharded_parity") is True,
            "energy_workload_incomplete")
    facts = doc.get("runner_cpu_facts")
    require(isinstance(facts, dict) and set(facts) == {"cpus", "usable_cpus", "cpu_limit"},
            "energy_runner_facts_missing")
    require(all(facts[key] is None or positive(facts[key]) for key in ("cpus", "usable_cpus"))
            and (facts["cpu_limit"] is None or (nonnegative(facts["cpu_limit"]) and facts["cpu_limit"] > 0)),
            "energy_runner_facts_invalid")
    count = facts["usable_cpus"] or facts["cpus"]
    require(positive(count), "energy_runner_count_unverified")
    identity = doc.get("run_identity")
    require(isinstance(identity, dict), "energy_attempt_identity_missing")
    require(identity == {"repository": repo, "run_id": str(row["id"]), "run_attempt": str(row["run_attempt"]),
                         "event": row["event"], "job": "local-ci"}, "energy_attempt_identity_mismatch")
    context = doc.get("measurement_context")
    require(isinstance(context, dict) and context.get("scope") == SCOPE
            and all(sha(context.get(k), 64) for k in ("probe_sha256", "test_source_sha256",
                                                    "dependency_lock_sha256", "runner_provider_sha256")),
            "energy_measurement_context_missing")
    runner_keys = ("runner_os", "runner_arch", "image_os", "image_version", "python_version")
    require(all(isinstance(context.get(k), str) and context[k].strip() for k in runner_keys),
            "energy_runner_context_missing")
    require(context["runner_os"] == "Linux" and context["runner_arch"] == "X64", "energy_runner_context_unsupported")
    oracle = doc.get("unsharded_oracle")
    require(isinstance(oracle, list) and oracle and all(isinstance(c, list) and len(c) == 3
            and all(isinstance(x, str) for x in c) and c[2] == "pass" for c in oracle), "energy_oracle_unverified")
    expected = Counter(tuple(c) for c in oracle)
    require(len(expected) == len(oracle) and doc.get("baseline_check_count") == len(oracle)
            and type(doc.get("seed")) is int and positive(doc.get("rounds")), "energy_workload_unverified")
    require(isinstance(doc.get("preparation"), str) and doc["preparation"].startswith("excluded from runs;")
            and nonnegative(doc.get("sample_delay_seconds")), "energy_measurement_scope_missing")
    runs = doc.get("runs")
    require(isinstance(runs, list) and 1 <= len(runs) <= 32, "energy_rows_missing")
    values, cpu_times, wall_times, wall_values, workers = [], [], [], [], []
    runner, shard_plan, samples_by_workers = None, None, {}
    for sample in runs:
        require(isinstance(sample, dict) and positive(sample.get("workers"))
                and sample["workers"] <= doc["rounds"], "energy_sample_invalid")
        require(sample.get("energy_time_basis") == "cpu", "energy_basis_scope_mismatch")
        require(sample.get("vcpus_source") == "measured" and sample.get("vcpus") == count
                and type(sample.get("vcpus")) is int and isinstance(sample.get("runner_label"), str),
                "energy_runner_count_unverified")
        runner_tuple = (sample["runner_label"], sample["vcpus"], sample["vcpus_source"])
        require(runner is None or runner == runner_tuple, "energy_mixed_runner_conditions")
        runner = runner_tuple
        shards = sample.get("shards")
        require(isinstance(shards, dict) and len(shards) == doc["rounds"]
                and all(str(i) in shards for i in range(1, len(shards) + 1))
                and all(isinstance(cs, list) and all(isinstance(c, list) and len(c) == 3
                    and all(isinstance(x, str) for x in c) for c in cs) for cs in shards.values()),
                "energy_shards_unverified")
        require(Counter(tuple(c) for cs in shards.values() for c in cs) == expected
                and sample.get("outcomes") == {"pass": len(oracle)}, "energy_workload_incomplete")
        require(shard_plan is None or shard_plan == shards, "energy_shard_plan_mismatch")
        shard_plan = shards
        seconds, joules = sample.get("child_cpu_seconds"), sample.get("estimated_joules")
        require(nonnegative(seconds) and nonnegative(joules), "energy_value_missing_or_invalid")
        # Verify the ledger used the same estimator; do not reproduce its formula.
        estimate = provider.ci_energy_estimate(runner[0], cpu_seconds=seconds, measured_vcpus=count)
        require(all(sample.get(k) == v for k, v in estimate.items()), "energy_estimator_mismatch")
        wall = sample.get("wall_seconds")
        require(nonnegative(wall) and wall > 0, "energy_wall_time_missing_or_invalid")
        wall_estimate = provider.ci_energy_estimate(runner[0], wall_seconds=wall, measured_vcpus=count)
        require(wall_estimate.get("energy_time_basis") == "wall"
                and nonnegative(wall_estimate.get("estimated_joules")), "energy_wall_estimator_invalid")
        wall_joules = wall_estimate["estimated_joules"]
        workers.append(sample["workers"])
        values.append(joules)
        cpu_times.append(seconds)
        wall_times.append(wall)
        wall_values.append(wall_joules)
        samples_by_workers.setdefault(sample["workers"], []).append((wall, seconds, joules, wall_joules))
    scope = {"scope": SCOPE, "probe_sha256": context["probe_sha256"],
             "test_source_sha256": context["test_source_sha256"],
             "dependency_lock_sha256": context["dependency_lock_sha256"],
             "runner_provider_sha256": context["runner_provider_sha256"], "seed": doc["seed"],
             "rounds": doc["rounds"], "workers": workers, "oracle": oracle, "shards": shard_plan,
             "preparation": doc["preparation"], "sample_delay_seconds": doc["sample_delay_seconds"]}
    conditions = {**{k: context[k] for k in runner_keys}, "runner_label": runner[0],
                  "vcpus": runner[1], "vcpus_source": runner[2], "runner_cpu_facts": facts}
    total = math.fsum(values)
    cpu_seconds, wall_seconds, wall_joules = map(math.fsum, (cpu_times, wall_times, wall_values))
    require(all(nonnegative(v) for v in (total, cpu_seconds, wall_seconds, wall_joules)),
            "energy_value_missing_or_invalid")
    # Within one accepted ledger, worker count is the deliberate treatment;
    # report medians separately, never average unlike worker configurations.
    parallel = [{"workers": n, "samples": len(group),
                 **dict(zip(("median_wall_seconds", "median_cpu_seconds", "median_cpu_joules",
                             "median_wall_joules"), map(median, zip(*group))))}
                for n, group in sorted(samples_by_workers.items())]
    return {"basis": "cpu", "scope": SCOPE, "scope_sha256": stable_digest(scope),
            "runner": conditions, "sample_count": len(values), "check_count": len(oracle),
            "estimated_joules": total, "cpu_seconds": cpu_seconds, "wall_seconds": wall_seconds,
            "wall_estimated_joules": wall_joules, "parallel_samples": parallel}


def wall_observation(observation):
    """The same sampled intervals, but a distinct all-vCPU wall estimate."""
    return {**observation, "basis": "wall", "scope": "localci-budget/linkcheck-wall/1",
            "estimated_joules": observation["wall_estimated_joules"]}


def compare(previous, current, threshold, provider):
    """Compare only normalized observations of the same basis, scope and runner."""
    require(previous.get("basis") in ("cpu", "wall") and previous.get("basis") == current.get("basis"),
            "energy_basis_mismatch")
    require(isinstance(previous.get("scope"), str) and previous["scope"] == current.get("scope")
            and sha(previous.get("scope_sha256"), 64) and previous["scope_sha256"] == current.get("scope_sha256"),
            "energy_scope_mismatch")
    require(isinstance(previous.get("runner"), dict) and bool(previous["runner"])
            and previous["runner"] == current.get("runner"), "energy_runner_mismatch")
    require(nonnegative(previous.get("estimated_joules")) and nonnegative(current.get("estimated_joules")),
            "energy_value_missing_or_invalid")
    return provider.ci_energy_rise_exceeds(previous["estimated_joules"], current["estimated_joules"],
                                           threshold_percent=threshold)


def observe(repo, workflow_id, threshold, provider=None, *, event="push"):
    result = {"workflow_id": workflow_id, "event": event, "threshold_percent": threshold,
              "comparison": None, "wall_comparison": None, "time": None,
              "previous": None, "current": None, "reason": None}
    try:
        previous, current = run_pair(repo, workflow_id, event)
        for name, row in (("previous", previous), ("current", current)):
            result[name] = {"run_id": row["id"], "run_attempt": row.get("run_attempt"),
                            "head_sha": row.get("head_sha"), "event": row["event"],
                            "conclusion": row.get("conclusion")}
        # Never shop for an older, more favorable baseline when the nearest pair
        # has a different trigger, a failure, a retry, or missing evidence.
        require(previous["event"] == current["event"], "energy_event_mismatch")
        require(all(row.get("conclusion") == "success" for row in (previous, current)), "energy_run_not_successful")
        require(all(type(row.get("run_attempt")) is int and row["run_attempt"] == 1 for row in (previous, current)),
                "energy_retry_or_attempt_unverified")
        require(all(sha(row.get("head_sha"), 40) for row in (previous, current)), "energy_head_sha_unverified")
        # The provider is checked out at a fixed NagoyAction SHA in the existing
        # reusable workflow; importing it is unnecessary for other checks.
        if provider is None:
            import nagoyaction as provider
        # Read both selected artifacts even when the first is incomparable, so
        # the report retains the available evidence and the specific reason.
        for name, row in (("previous", previous), ("current", current)):
            try:
                doc, evidence = read_ledger(repo, row)
                result[name].update(evidence)
                result[name]["observation"] = observation(doc, repo, row, provider)
            except (ghi.Error, OSError, ValueError, KeyError, TypeError, OverflowError) as error:
                reason = str(error) if isinstance(error, Unverified) else getattr(error, "code", None) or type(error).__name__
                result[name]["reason"] = reason
        errors = [result[name]["reason"] for name in ("previous", "current") if "reason" in result[name]]
        require(not errors, errors[0] if errors else "energy_unverified")
        prior, latest = result["previous"]["observation"], result["current"]["observation"]
        cpu = compare(prior, latest, threshold, provider)
        wall = compare(wall_observation(prior), wall_observation(latest), threshold, provider)
        result.update(comparison=cpu, wall_comparison=wall,
                      time={"previous_wall_seconds": prior["wall_seconds"],
                            "current_wall_seconds": latest["wall_seconds"],
                            "saved_wall_seconds": prior["wall_seconds"] - latest["wall_seconds"],
                            "speedup": prior["wall_seconds"] / latest["wall_seconds"],
                            "previous_cpu_seconds": prior["cpu_seconds"],
                            "current_cpu_seconds": latest["cpu_seconds"]})
    except (ghi.Error, OSError, ValueError, KeyError, TypeError, OverflowError, ImportError) as error:
        result["reason"] = str(error) if isinstance(error, Unverified) else getattr(error, "code", None) or type(error).__name__
    return result
