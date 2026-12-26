"""Dispatch shared CI evidence/handoff phases using only existing owners.

This script is fetched by the parent reusable workflow, without a caller checkout.
Ironmate owns bounded XML parsing, xprobe owns JUnit identity,
Err-o-RoadRunner diagnosis, and cli_args command execution.
"""

import sys

def expected_report_paths(raw):
    import json
    import re
    paths = json.loads(raw)
    if not isinstance(paths, list) or not 1 <= len(paths) <= 100:
        raise ValueError("expected report list required")
    if any(not isinstance(name, str) or len(name) > 240 or
           not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.xml", name) or
           any(part in (".", "..") for part in name.split("/")) for name in paths):
        raise ValueError("invalid expected report path")
    if len(set(paths)) != len(paths):
        raise ValueError("duplicate expected report path")
    return paths


def select_layout():
    import json
    import os
    import re
    exact_name = os.environ.get("RAW_ARTIFACT_NAME", "")
    require_id = os.environ.get("REQUIRE_ARTIFACT_ID") == "true" or bool(exact_name)
    if os.environ.get("LOG_ONLY") == "true":
        if require_id:
            raise SystemExit("log-only cannot select a raw artifact ID")
        try:
            empty = json.loads(os.environ.get("EXPECTED_REPORTS", "")) == []
        except (TypeError, ValueError):
            empty = False
        if not empty:
            raise SystemExit("log-only requires an explicit empty expected-reports array")
        return
    try:
        paths = expected_report_paths(os.environ.get("EXPECTED_REPORTS", ""))
        names = {path.split("/")[0] for path in paths}
        name = next(iter(names)) if len(names) == 1 else ""
    except (ValueError, TypeError):
        name = ""
        names = set()
    artifact_id = os.environ.get("RAW_ARTIFACT_ID", "")
    if require_id:
        # The pinned action converts IDs to JavaScript numbers. Reject lists,
        # partial numeric strings, unsafe integers and ambiguous layouts.
        if (not (exact_name in names if exact_name else name)
                or not re.fullmatch(r"[1-9][0-9]{0,15}", artifact_id)
                or int(artifact_id) > 2**53 - 1):
            raise SystemExit("exact selection requires a valid artifact ID and an expected artifact name")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write("single_artifact=" + name + "\n")
        if require_id:
            output.write("artifact_id=" + artifact_id + "\n")
            if exact_name:
                output.write("exact_artifact=" + exact_name + "\n")


def download_artifact():
    """Collector: fetch one exact run artifact by ID via gh_identity.artifact_archive.

    actions/download-artifact's artifact-ids mode calls listArtifacts({latest: true}),
    which deduplicates same-name rerun artifacts by highest ID and fails when a later
    attempt receives a lower artifact ID (observed in FFSS run 51302282691 attempt 2).
    """
    import hashlib
    import io
    import os
    from pathlib import Path, PurePosixPath
    import re
    import shutil
    import stat
    import tempfile
    import zipfile

    import gh_identity

    repo = os.environ.get("SOURCE_REPOSITORY", "")
    run_id = os.environ.get("SOURCE_RUN_ID", "")
    artifact_id = os.environ.get("SELECTED_ARTIFACT_ID", "")
    single = os.environ.get("SINGLE_ARTIFACT", "")
    if (not repo or not re.fullmatch(r"[1-9][0-9]{0,19}", run_id)
            or not re.fullmatch(r"[1-9][0-9]{0,15}", artifact_id)
            or int(artifact_id) > 2**53 - 1
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", single)
            or single in (".", "..")):
        raise SystemExit("invalid exact artifact download inputs")

    max_archive_bytes = 20_000_000
    max_member_bytes = 4_000_000
    max_total_bytes = 20_000_000
    max_members = 200
    try:
        with gh_identity.operation(max_pages=2, max_items=100,
                                   max_bytes=max_archive_bytes, timeout=30):
            receipt = gh_identity.artifact_archive(
                repo, int(run_id), int(artifact_id),
                max_bytes=max_archive_bytes, transport="urllib", timeout=30,
            )
    except gh_identity.Error as exc:
        raise SystemExit("exact artifact download failed: " + (getattr(exc, "code", "") or "provider_error"))
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("exact artifact download failed: provider_error")

    data = receipt.get("data")
    if (receipt.get("repository") != repo or receipt.get("run_id") != int(run_id)
            or receipt.get("artifact_id") != int(artifact_id)
            or receipt.get("name") != single
            or not isinstance(data, bytes)
            or receipt.get("sha256") != hashlib.sha256(data).hexdigest()):
        raise SystemExit("exact artifact download failed: identity_mismatch")

    reports_root = Path("reports")
    reports_root.mkdir(exist_ok=True)
    target = reports_root / single
    with tempfile.TemporaryDirectory(dir=reports_root) as folder:
        stage = Path(folder) / "extracted"
        stage.mkdir()
        stage_root = stage.resolve()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if len(infos) > max_members:
                    raise ValueError("member_limit")
                seen = set()
                total = 0
                for info in infos:
                    if info.is_dir():
                        continue
                    if stat.S_ISLNK(info.external_attr >> 16):
                        raise ValueError("symlink_member")
                    member = info.filename
                    if "\\" in member or member.startswith("/"):
                        raise ValueError("unsafe_member_path")
                    parts = PurePosixPath(member).parts
                    if not parts or any(p in ("", ".", "..") or ":" in p for p in parts):
                        raise ValueError("unsafe_member_path")
                    normalized = "/".join(parts)
                    if normalized in seen:
                        raise ValueError("duplicate_member")
                    seen.add(normalized)
                    if info.file_size > max_member_bytes:
                        raise ValueError("member_byte_limit")
                    with archive.open(info) as stream:
                        raw = stream.read(max_member_bytes + 1)
                    if len(raw) != info.file_size or len(raw) > max_member_bytes:
                        raise ValueError("member_size_mismatch")
                    total += len(raw)
                    if total > max_total_bytes:
                        raise ValueError("total_byte_limit")
                    dest = stage.joinpath(*parts)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.resolve().is_relative_to(stage_root):
                        raise ValueError("unsafe_member_path")
                    dest.write_bytes(raw)
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise SystemExit("exact artifact extraction failed: " + str(exc))
        if target.exists():
            shutil.rmtree(target)
        stage.rename(target)


def producer_receipt():
    """Producer job: record its own attempt and check-run ID beside its JUnit.

    Opt-in lanes run this in the job that wrote the reports, before upload.
    It binds the exact report bytes (SHA-256) to this job's Actions identity
    and the actual checkout HEAD. Runtime environment is not observed here.
    A missing identity writes no receipt, so the collector keeps unknown.
    """
    import hashlib
    import json
    import os
    from pathlib import Path
    import re

    import gh_identity

    folder = Path(os.environ["RECEIPT_DIR"])
    identity = gh_identity.actions_environment_identity()
    job_id = os.environ.get("PRODUCER_JOB_ID", "")
    reports = {}
    for path in sorted(folder.glob("*.xml"))[:100]:
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            raw = stream.read(4_000_001)
        if len(raw) <= 4_000_000:
            reports[path.name] = hashlib.sha256(raw).hexdigest()
    try:
        head = gh_identity.checkout_sha(".")
    except (gh_identity.GitInspectionError, OSError, ValueError, RuntimeError):
        head = None
    if (not reports or not re.fullmatch(r"[1-9][0-9]{0,19}", job_id)
            or None in (identity["repository"], identity["run_id"], identity["run_attempt"])):
        print("::warning title=Producer receipt::not written; producer attempt stays unknown")
        return
    doc = {"schema": "ci-producer-receipt/1", "repository": identity["repository"],
           "run_id": identity["run_id"], "run_attempt": identity["run_attempt"],
           "job": identity["job"], "job_id": int(job_id), "event": identity["event"],
           "event_sha": identity["event_sha"], "checkout_sha": head, "reports": reports,
           "runtime_environment": "not_observed"}
    (folder / "producer-receipt.json").write_text(json.dumps(doc, sort_keys=True, indent=2), encoding="utf-8")


def verify_producer_receipt(artifact, members, collected, commit_sha):
    """Collector: accept a producer receipt only when bytes, checkout and job agree.

    Any gap returns a non-verified status; the collector's own attempt is
    never substituted for the producer's.
    """
    import json
    import os
    from pathlib import Path
    import re

    repo = os.environ["SOURCE_REPOSITORY"]
    run_id = os.environ.get("SOURCE_RUN_ID") or ""
    collection_attempt = os.environ.get("SOURCE_RUN_ATTEMPT") or ""
    root = Path("reports").absolute()
    path = Path("reports") / artifact / "producer-receipt.json"
    if not path.exists() and not path.is_symlink():
        return {"status": "missing"}
    try:
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise ValueError("non_regular")
        with path.open("rb") as stream:
            raw = stream.read(65_537)
        if len(raw) > 65_536:
            raise ValueError("byte_limit")
        doc = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return {"status": "invalid"}
    if not isinstance(doc, dict) or doc.get("schema") != "ci-producer-receipt/1":
        return {"status": "invalid"}
    attempt, job_id, listed = doc.get("run_attempt"), doc.get("job_id"), doc.get("reports")
    if (doc.get("repository") != repo or doc.get("run_id") != run_id or not run_id.isdecimal()
            or not isinstance(attempt, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", attempt)
            or type(job_id) is not int or job_id < 1 or not isinstance(listed, dict)):
        return {"status": "identity_mismatch"}
    if not collection_attempt.isdecimal() or int(attempt) > int(collection_attempt):
        return {"status": "attempt_mismatch"}
    expected = {member.split("/", 1)[1]: collected.get(member) for member in members}
    if None in expected.values() or listed != expected:
        return {"status": "digest_mismatch"}
    if commit_sha is None:
        return {"status": "checkout_unstated"}
    if doc.get("checkout_sha") != commit_sha:
        return {"status": "checkout_mismatch"}
    try:
        import gh_identity
    except ImportError:
        return {"status": "verifier_unavailable"}
    try:
        with gh_identity.operation(max_pages=2, max_items=100, max_bytes=2_000_000, timeout=15):
            observed = gh_identity.jobs(repo, int(run_id), attempt=int(attempt), transport="urllib", timeout=15)
    except gh_identity.Error as exc:
        return {"status": "attempt_mismatch" if getattr(exc, "code", "") == "attempt_mismatch"
                else "job_listing_unavailable"}
    except (OSError, ValueError, TypeError, KeyError):
        return {"status": "job_listing_unavailable"}
    matches = [job for job in observed.get("jobs", []) if job.get("job_id") == job_id]
    if (observed.get("complete") is not True or len(matches) != 1
            or matches[0].get("attempt") != int(attempt) or matches[0].get("status") != "completed"):
        return {"status": "job_mismatch"}
    if attempt != collection_attempt:
        # A natural partial rerun: record it where later audits can find it.
        note = (f"producer attempt {attempt} job {job_id}, collection attempt {collection_attempt}")
        print(f"::notice title=Mixed-attempt producer receipt::{artifact}: {note}")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
                handle.write(f"\n- 🔁 Mixed-attempt producer receipt verified for `{artifact}`: {note}\n")
    return {"status": "verified", "producer_attempt": int(attempt), "producer_job_id": job_id}


def import_reports():
    import hashlib
    import itertools
    import json
    import os
    from pathlib import Path
    import re
    import sys
    # Both providers are checked out at explicit verified commits; caller code is never executed.
    from xml_structure import parse_xml_element
    import xprobe

    # Optional performance evidence uses the same trusted Err checkout as
    # failure diagnosis. Unavailable timing never changes failure identity.
    try:
        from errlib.triage import junit_timing
    except ImportError:
        junit_timing = None
    timing_rows = []
    timing_errors = []

    def contains_failure(root):
        # Route already bounded evidence to Err, including namespaced and suite-level errors.
        if root.tag.split("}")[-1] not in ("testsuite", "testsuites"):
            raise ValueError("not JUnit")
        for element in root.iter():
            tag = element.tag.split("}")[-1]
            kinds = {child.tag.split("}")[-1] for child in element}
            if tag == "testcase" and kinds & {"failure", "error"}:
                return True
            if tag == "testsuite" and "error" in kinds:
                return True
        return False

    output = Path("identity")
    output.mkdir(exist_ok=True)
    summary = {"reports": [], "complete": True, "commit_sha": None}
    # The caller states which checkout it tested; nothing is guessed here.
    commit_sha = os.environ.get("COMMIT_SHA", "") or None
    if commit_sha is not None and not re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", commit_sha):
        commit_sha = None
        summary.update(complete=False, error="invalid_commit_sha")
    elif commit_sha is not None:
        commit_sha = commit_sha.lower()
    summary["commit_sha"] = commit_sha
    expected = []
    try:
        expected = expected_report_paths(os.environ.get("EXPECTED_REPORTS", ""))
    except (ValueError, TypeError):
        expected = []
        summary.update(complete=False, error="invalid_expected_reports")
    valid = set()
    unexpected = []
    cases = []
    count = 0
    total_bytes = 0
    # The observed 2.31 MB pytest reports are valid; keep a shared bounded budget.
    report_byte_limit = 4_000_000
    investigation_reports = []
    has_failures = False
    report_root = Path("reports").absolute()
    require_id = os.environ.get("REQUIRE_ARTIFACT_ID") == "true"
    selected_id = os.environ.get("SELECTED_ARTIFACT_ID") or None
    exact_name = os.environ.get("SELECTED_ARTIFACT_NAME") or None
    exact_failed = require_id and (not selected_id or os.environ.get("RAW_DOWNLOAD_OUTCOME") != "success"
                                    or (os.environ.get("REQUIRE_COMMON_DOWNLOAD") == "true"
                                        and os.environ.get("COMMON_DOWNLOAD_OUTCOME") != "success"))
    if require_id:
        summary["selected_artifact_id"] = None if exact_failed else selected_id
        if exact_name:
            summary["selected_artifact_name"] = exact_name
    # A digest mismatch may leave extracted files behind. Never import them
    # in exact-ID mode, and never replace a missing ID with a name match.
    paths = () if exact_failed else Path("reports").rglob("*.xml")
    collected = {}
    row_reports = {}
    for path in itertools.islice(paths, 101):
        count += 1
        if count > 100:
            summary["complete"] = False
            summary["limit"] = "report_count"
            break
        # Hash paths rather than publishing arbitrary artifact/file names.
        relative = path.relative_to("reports").as_posix()
        report_id = "junit-" + hashlib.sha256(relative.encode()).hexdigest()
        if relative not in expected:
            unexpected.append(report_id)
            summary["complete"] = False
        item = {"report_id": report_id, "measured": False}
        parsed_root = None
        try:
            if (path.is_symlink() or not path.is_file()
                    or not path.resolve().is_relative_to(report_root)):
                raise ValueError("non_regular")
            with path.open("rb") as stream:
                raw = stream.read(report_byte_limit + 1)
            total_bytes += len(raw)
            if total_bytes > 20_000_000 or len(raw) > report_byte_limit:
                raise ValueError("byte_limit")
            parsed_root = parse_xml_element(raw, max_bytes=report_byte_limit, max_nodes=100_000)
            report = xprobe.cases_from_junit(
                parsed_root, repository=os.environ["SOURCE_REPOSITORY"],
                commit_sha=commit_sha, report_id=report_id,
            )
            item.update(measured=True, truncated=report["truncated"], failures=len(report["cases"]))
            cases.extend(report["cases"])
            if report["truncated"]:
                summary["complete"] = False
            elif relative in expected:
                valid.add(relative)
                # Bind the exact bounded bytes already parsed, not a second read.
                # This is collector evidence, not a producer attempt attestation.
                item["collected_sha256"] = hashlib.sha256(raw).hexdigest()
                collected[relative] = item["collected_sha256"]
        except (OSError, ValueError, UnicodeError, RuntimeError) as error:
            item["error"] = type(error).__name__
            summary["complete"] = False
        if relative in expected and parsed_root is not None and not item.get("truncated"):
            try:
                failed = contains_failure(parsed_root)
            except ValueError:
                pass
            else:
                investigation_reports.append(relative)
                has_failures = has_failures or failed
                if junit_timing is not None and relative in valid:
                    try:
                        # Run-level artifact selection may include reports from
                        # earlier producer attempts after a partial rerun.
                        timing_rows.append({"report_id": report_id, **junit_timing(parsed_root),
                                            "collected_sha256": item["collected_sha256"],
                                            "producer_attempt": None, "producer_job_id": None})
                        row_reports[report_id] = relative
                    except (ValueError, TypeError, OverflowError, RuntimeError) as exc:
                        timing_errors.append({"report_id": report_id, "error": type(exc).__name__})
        summary["reports"].append(item)
        if total_bytes > 20_000_000:
            break
    if not count:
        summary.update(complete=False, error="exact_artifact_download_failed" if exact_failed else "no_reports")
    summary["missing_reports"] = sorted(set(expected) - valid)
    summary["unexpected_reports"] = unexpected
    if summary["missing_reports"]:
        summary["complete"] = False
    # Producer attempt comes only from the producer's own receipt, bound to
    # these bytes and confirmed by the Actions jobs API; never from this job.
    receipts = {}
    for relative in expected:
        artifact = relative.split("/", 1)[0]
        receipts.setdefault(artifact, []).append(relative)
    receipts = {artifact: verify_producer_receipt(artifact, members, collected, commit_sha)
                for artifact, members in sorted(receipts.items())}
    summary["producer_receipts"] = receipts
    for artifact, row in receipts.items():
        print(f"🧾 producer receipt {artifact}: {row['status']}"
              + (f" (attempt {row['producer_attempt']}, job {row['producer_job_id']})" if "producer_job_id" in row else ""))
    producer_verified = (summary["complete"] and bool(receipts)
                         and all(row["status"] == "verified" for row in receipts.values()))
    summary["producer_attempts_verified"] = producer_verified
    for row in timing_rows:
        receipt = receipts.get(row_reports[row["report_id"]].split("/", 1)[0], {})
        if receipt.get("status") == "verified":
            row.update(producer_attempt=receipt["producer_attempt"],
                       producer_job_id=receipt["producer_job_id"])
    (output / "failure-identity.jsonl").write_text(xprobe.corpus_to_json(cases, jsonl=True), encoding="utf-8")
    (output / "collection.json").write_text(json.dumps(summary, sort_keys=True, indent=2), encoding="utf-8")
    # Preserve performance evidence even when provider or report timing is
    # unavailable. It is observational, not an alternative success gate.
    timing_complete = (junit_timing is not None and summary["complete"] and bool(timing_rows)
                       and len(timing_rows) == len(expected) and not timing_errors
                       and all(row["complete"] for row in timing_rows))
    timing = {"schema": "erroroadrunner-junit-timing/1", "unit": "seconds",
              "scope": "reported_testcase_durations_not_wall_clock",
              "repository": os.environ["SOURCE_REPOSITORY"], "commit_sha": commit_sha,
              "run_id": os.environ.get("SOURCE_RUN_ID") or None,
              "collection_attempt": os.environ.get("SOURCE_RUN_ATTEMPT") or None,
              "producer_attempts_verified": producer_verified and len(timing_rows) == len(expected),
              "complete": timing_complete, "provider_available": junit_timing is not None,
              "collection_complete": summary["complete"], "reports": timing_rows,
              "errors": timing_errors, "missing_reports": summary["missing_reports"]}
    if require_id:
        timing["selected_artifact_id"] = summary["selected_artifact_id"]
        if exact_name:
            timing["selected_artifact_name"] = exact_name
    (output / "timing.json").write_text(json.dumps(timing, sort_keys=True, indent=2, allow_nan=False),
                                        encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        try:
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
                handle.write("has_failures=" + str(has_failures).lower() + "\n")
                handle.write("investigation_reports=" + json.dumps(sorted(investigation_reports)) + "\n")
        except OSError:
            print("Optional investigation dispatch unavailable; collection evidence is preserved.", file=sys.stderr)
    sys.exit(0 if summary["complete"] else 1)


def investigate_junit():
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    import tempfile

    paths = json.loads(os.environ["INVESTIGATION_REPORTS"])
    entry = Path("shared-erroroadrunner/erroroadrunner.py").resolve()
    output = Path("investigation").resolve()
    output.mkdir(exist_ok=True)
    command = [sys.executable, "-S", str(entry), "squad", "--offline", "--squads", "none",
               "--format", "short", "--summary", "--report-json", str(output / "report.json")]
    for path in paths:
        command.extend(["--junit", str((Path("reports") / path).resolve())])
    # No caller source is available: never treat the provider checkout as
    # the failing project. Err only reads the supplied JUnit evidence.
    with tempfile.TemporaryDirectory(prefix="erroroadrunner-project-") as project:
        command.extend(["--project-root", project])
        with (output / "summary.txt").open("w", encoding="utf-8") as log:
            try:
                result = subprocess.run(command, cwd=project, stdout=log,
                                        stderr=subprocess.STDOUT, timeout=90, check=False)
                code = result.returncode
            except subprocess.TimeoutExpired:
                log.write("Err-o-RoadRunner investigation timed out after 90 seconds.\n")
                code = 124
    print((output / "summary.txt").read_text(encoding="utf-8"))
    sys.exit(code)


def investigate_setup():
    import json
    import os
    from pathlib import Path
    import re
    import sys
    import tempfile

    from cli_args import Command, run_command
    import gh_identity

    repo = os.environ["SOURCE_REPOSITORY"]
    run_id = os.environ["SOURCE_RUN_ID"]
    attempt = os.environ["SOURCE_RUN_ATTEMPT"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not (
            run_id.isdecimal() and attempt.isdecimal()):
        raise SystemExit("Invalid run identity")
    output = Path("investigation").resolve()
    output.mkdir(exist_ok=True)
    entry = Path("shared-erroroadrunner/erroroadrunner.py").resolve()
    recovery = {"jobs": [], "complete": False, "reason": None, "ticket_errors": []}
    writer = Path(__file__).resolve().parents[1] / "tools/ci_setup_junit.py"
    tickets = Path("recovery-junit").resolve()
    suite = f"ci.recovery.run-{run_id}.attempt-{attempt}"

    def invoke(argv, timeout=15, cwd=None, env=None):
        try:
            result = run_command(Command(tuple(argv)), timeout=timeout, cwd=cwd, env=env,
                                 max_output_bytes=2_000_000)
        except OSError:
            return None
        if result.returncode != 0 or result.timed_out or result.output_limited:
            return None
        return result.stdout

    def ticket(name, error_type, observations):
        # Only known CI job/collection outcomes; never fabricate product-test results.
        if not observations:
            return
        target = tickets / name
        result = invoke([sys.executable, "-S", str(writer), "recovery", str(target),
                         "--suite-name", suite, "--error-type", error_type],
                        env={**os.environ, "SETUP_OUTCOMES": "\n".join(observations)})
        if result is None or not target.is_file():
            target.unlink(missing_ok=True)
            recovery["ticket_errors"].append(name)

    # A collection failure is itself an observed failure, not proof of a failed test.
    log_only = os.environ.get("LOG_ONLY") == "true"
    if not log_only and os.environ["COLLECTION_OUTCOME"] != "success":
        ticket("evidence.xml", "EvidenceMissing", ["collect expected JUnit evidence=failure"])

    def error_code(exc):
        # Only a provider-defined identifier, never raw stderr or a signed URL.
        code = getattr(exc, "code", "")
        return code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) else "provider_error"

    # Exact attempt, not the latest run, previous retry, or another runner's logs.
    # The enrolled provider owns authentication, pagination and job identity.
    try:
        with gh_identity.operation(max_pages=2, max_items=100, max_bytes=2_000_000, timeout=15):
            observed = gh_identity.jobs(repo, int(run_id), attempt=int(attempt),
                                        transport="urllib", timeout=15)
        jobs = observed["jobs"]
        if not observed["complete"] or len(jobs) > 100:
            raise ValueError("incomplete job listing")
        recovery["complete"] = True
        failed = {job["job_id"]: job["conclusion"] for job in jobs
                  if job["status"] == "completed"
                  and job["conclusion"] in ("failure", "timed_out", "startup_failure")}
        # Record even jobs whose logs are unavailable or outside the diagnosis budget.
        ticket("jobs.xml", "CIJobError",
               [f"job-{job_id} ({conclusion})=failure" for job_id, conclusion in sorted(failed.items())])
        # Inspect a bounded number; all remaining failed job links are still handed off.
        with tempfile.TemporaryDirectory(prefix="erroroadrunner-logs-") as folder:
            for index, job_id in enumerate(sorted(failed)):
                row = {"job_id": job_id, "status": "not_investigated_limit"}
                recovery["jobs"].append(row)
                if index >= 3:
                    continue
                try:
                    receipt = gh_identity.job_log(repo, int(run_id), job_id, attempt=int(attempt),
                                                  max_bytes=2_000_000, transport="urllib", timeout=15)
                except gh_identity.Error as exc:
                    row.update(status="log_unavailable", log_reason=error_code(exc))
                    continue
                log = receipt.get("text")
                if (receipt.get("schema") != "gh-identity-job-log/1"
                        or receipt.get("repository") != repo
                        or receipt.get("run_id") != int(run_id)
                        or receipt.get("job_id") != job_id
                        or receipt.get("attempt") != int(attempt)):
                    row.update(status="log_unavailable", log_reason="identity_mismatch")
                    continue
                if receipt.get("complete") is not True or receipt.get("truncated") is not False:
                    row.update(status="log_unavailable", log_reason="incomplete_log")
                    continue
                if not isinstance(log, str) or not log.strip():
                    row.update(status="log_unavailable", log_reason="empty_log")
                    continue
                path = Path(folder) / f"{job_id}.log"
                path.write_text(log, encoding="utf-8")
                report = output / f"setup-{job_id}.json"
                result = invoke([sys.executable, "-S", str(entry), "squad", "--offline",
                                 "--squads", "none", "--format", "short", "--project-root", folder,
                                 "--actions-log", str(path), "--report-json", str(report)],
                                timeout=20, cwd=folder)
                if result is not None and report.is_file() and report.stat().st_size <= 2_000_000:
                    try:
                        doc = json.loads(report.read_text(encoding="utf-8"))
                        if (doc.get("schema") != "sentinel-report/v1" or doc.get("mode") != "evidence"
                                or doc.get("command", {}).get("argv") != []
                                or not doc.get("evidence", {}).get("actions_log_path")):
                            raise ValueError("invalid investigation")
                    except (OSError, ValueError, TypeError, AttributeError):
                        pass
                    else:
                        row.update(status="investigated", report=report.name)
                        continue
                report.unlink(missing_ok=True)
                row["status"] = "investigation_unavailable"
    except gh_identity.Error as exc:
        recovery.update(complete=False, reason="job_listing_unavailable", job_listing_error=error_code(exc))
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        recovery.update(complete=False, reason="job_listing_unavailable")
    if (os.environ.get("PRODUCER_FAILED") == "true" and not recovery["jobs"]
            and (log_only or os.environ["COLLECTION_OUTCOME"] == "success")):
        ticket("evidence.xml", "EvidenceMissing", ["locate confirmed producer failure=failure"])
    # No raw logs or untrusted stderr are published.
    (output / "recovery.json").write_text(json.dumps(recovery, indent=2, sort_keys=True), encoding="utf-8")


def prepare_handoff():
    import json
    import os
    from pathlib import Path
    import re

    def read(path):
        try:
            p = Path(path)
            if not p.is_file() or p.is_symlink():
                return {}
            with p.open("rb") as stream:
                raw = stream.read(2_000_001)
            if len(raw) > 2_000_000:
                return {}
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else {}
        except (OSError, ValueError):
            return {}

    repo = os.environ["SOURCE_REPOSITORY"]
    run = os.environ["SOURCE_RUN_ID"]
    attempt = os.environ["SOURCE_RUN_ATTEMPT"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not (run.isdecimal() and attempt.isdecimal()):
        raise SystemExit("Invalid run identity")
    url = f"https://github.com/{repo}/actions/runs/{run}/attempts/{attempt}"
    log_only = os.environ.get("LOG_ONLY") == "true"
    collection = {} if log_only else read("identity/collection.json")
    complete = collection.get("complete") is True and os.environ["COLLECTION_OUTCOME"] == "success"
    recovery = read("investigation/recovery.json")
    reports = []
    jobs = []
    paths = [] if log_only else [(Path("investigation/report.json"), None)]
    recovery_jobs = recovery.get("jobs", [])
    for row in (recovery_jobs[:100] if isinstance(recovery_jobs, list) else []):
        if not isinstance(row, dict) or type(row.get("job_id")) is not int or row["job_id"] <= 0:
            continue
        job_id = row["job_id"]
        status = row.get("status")
        if status not in ("investigated", "log_unavailable", "investigation_unavailable", "not_investigated_limit"):
            status = "unknown"
        job = {"job_id": job_id, "status": status,
               "url": f"https://github.com/{repo}/actions/runs/{run}/job/{job_id}"}
        log_reason = row.get("log_reason")
        if status == "log_unavailable" and isinstance(log_reason, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", log_reason):
            job["log_reason"] = log_reason
        jobs.append(job)
        if status == "investigated":
            paths.append((Path(f"investigation/setup-{job_id}.json"), job_id))
    for path, job_id in paths:
        doc = read(path)
        if (doc.get("schema") == "sentinel-report/v1" and doc.get("mode") == "evidence"
                and isinstance(doc.get("triage"), dict)
                and isinstance(doc.get("next_investigation_steps"), list)
                and (job_id is not None or os.environ["INVESTIGATION_OUTCOME"] == "success")):
            reports.append({"file": path.name, "job_id": job_id})
    missing = collection.get("missing_reports", [])
    missing = [name for name in missing[:100] if isinstance(name, str)
               and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.xml", name)
               and len(name) <= 240] if isinstance(missing, list) else []
    recovered = recovery.get("complete") is True and (bool(jobs) or not log_only) and all(row["status"] == "investigated" for row in jobs)
    required_recovery = os.environ.get("PRODUCER_FAILED") == "true" or not complete
    ready = recovered if log_only else complete and (not required_recovery or recovered)
    status = "ready" if reports and ready else "partial" if reports else "needs_evidence"
    artifact = os.environ["OUTPUT_ARTIFACT"]
    ticket_files = [name for name in ("evidence.xml", "jobs.xml")
                    if (Path("recovery-junit") / name).is_file()
                    and os.environ.get("RECOVERY_UPLOAD_OUTCOME") == "success"]
    # The report is owned by Err-o-RoadRunner; this receipt only routes it.
    doc = {"schema": "ci-failure-handoff/1", "repository": repo, "run_id": run, "attempt": attempt,
           "run_url": url, "event_sha": os.environ["SOURCE_EVENT_SHA"],
           "tested_commit_sha": collection.get("commit_sha"), "status": status,
           "collection_complete": complete, "missing_reports": missing,
           "producer_failed": os.environ.get("PRODUCER_FAILED") == "true",
           "investigation_artifact": artifact + "-investigation" if reports else None,
           "identity_artifact": None if log_only else artifact, "diagnoses": reports, "failed_jobs": jobs,
           "recovery_junit_artifact": artifact + "-recovery-junit" if ticket_files else None,
           "recovery_junit_files": ticket_files,
           "job_listing_complete": recovery.get("complete"),
           "next_action": ("Review the Err-o-RoadRunner report, then repair and re-test the original checkout."
                           if reports else "Recover the failed step logs and producer environment from the original run; do not treat missing reports as passing tests.")}
    if log_only:
        doc["evidence_mode"] = "logs_only"
    output = Path("handoff")
    output.mkdir(exist_ok=True)
    (output / "handoff.json").write_text(json.dumps(doc, sort_keys=True, indent=2), encoding="utf-8")
    summary = ["## 🚑 CI failure handoff", f"- Status: **{status}**",
               f"- [Original run / attempt]({url})", ("- Product JUnit: not expected" if log_only else f"- Collection complete: {complete}"),
               f"- Missing report count: {len(missing)}", f"- Diagnosis count: {len(reports)}",
               f"- Recovery JUnit intake tickets: {len(ticket_files)} (not product-test results)",
               f"- Next: {doc['next_action']}"]
    summary.extend(f"- [Failed job {row['job_id']}]({row['url']}): {row['status']}" for row in jobs)
    if reports:
        summary.append("- Use the investigation artifact attached to this run for findings, hypotheses and fix candidates.")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
        handle.write("\n" + "\n".join(summary) + "\n")
    print(f"::warning title=CI failure handoff::{status}; original run {url}")



def pack_declared_artifacts():
    """Pack only caller-declared JSON members of already uploaded run artifacts."""
    import hashlib
    import io
    import json
    import os
    from pathlib import Path
    import re
    import stat
    import tempfile
    import time
    import zipfile

    import gh_identity
    from talkcompress import pack_json, unpack_json, MAX_SNAPSHOT_BYTES

    repo = os.environ["SOURCE_REPOSITORY"]
    run = int(os.environ["SOURCE_RUN_ID"])
    attempt = int(os.environ["SOURCE_RUN_ATTEMPT"])
    head = os.environ["SOURCE_HEAD_SHA"]
    # Artifact metadata identifies the run, but not the producing retry.
    if attempt != 1:
        print('{"status":"unmeasured","reason":"artifact_attempt_not_attested"}')
        return
    spec = json.loads(os.environ["TRANSPORT_ARTIFACTS"])
    component = re.compile(r"[A-Za-z0-9_.-]{1,160}")
    if (not isinstance(spec, list) or len(spec) > 16
            or not re.fullmatch(r"[0-9a-f]{40}", head)):
        raise ValueError("invalid transport declaration")
    groups = {}
    for item in spec:
        if not isinstance(item, str) or len(item) > 512:
            raise ValueError("invalid transport member")
        parts = item.split("/")
        if (len(parts) < 2 or not item.endswith(".json")
                or any(not component.fullmatch(p) or p in (".", "..") for p in parts)):
            raise ValueError("expected exact artifact-name/member.json paths")
        name, member = parts[0], "/".join(parts[1:])
        members = groups.setdefault(name, [])
        if member in members:
            raise ValueError("duplicate transport member")
        members.append(member)
    if not groups:
        return
    if len(groups) > 4:
        raise ValueError("at most four artifact archives per collector")

    rows = []
    # Reuse only unsuccessful compression searches for byte-identical small
    # members in this collection. At most 16 keys of 64 KiB each.
    no_saving = {}
    remaining = 8 * 1024 * 1024
    with gh_identity.operation(max_pages=3, max_items=300,
                               max_bytes=16 * 1024 * 1024, timeout=45):
        listing = gh_identity.artifacts(repo, run, max_items=200, max_pages=2,
                                        transport="urllib", timeout=15)
        if (not listing["complete"] or listing["repository"] != repo
                or listing["run_id"] != run):
            print('{"status":"unmeasured","reason":"incomplete_artifact_listing"}')
            return
        with tempfile.TemporaryDirectory(dir=".") as folder:
            stage = Path(folder) / "extra"
            stage.mkdir()
            for name, members in groups.items():
                matches = [r for r in listing["artifacts"] if r["name"] == name]
                rowset = [{"artifact": name, "member": m, "status": "unavailable"}
                          for m in members]
                rows.extend(rowset)
                if len(matches) != 1:
                    continue
                record = matches[0]
                size = record["size_in_bytes"]
                if (record["expired"] is not False or record["head_sha"] != head
                        or type(size) is not int or not 0 < size <= remaining):
                    continue
                try:
                    receipt = gh_identity.artifact_archive(
                        repo, run, record["artifact_id"], max_bytes=remaining,
                        transport="urllib", timeout=15)
                    data = receipt["data"]
                    remaining -= len(data)
                    if (receipt["repository"] != repo or receipt["run_id"] != run
                            or receipt["artifact_id"] != record["artifact_id"]
                            or receipt["name"] != name or receipt["head_sha"] != head
                            or remaining < 0
                            or receipt["sha256"] != hashlib.sha256(data).hexdigest()):
                        raise ValueError("artifact identity mismatch")
                    with zipfile.ZipFile(io.BytesIO(data)) as archive:
                        infos = archive.infolist()
                        if len(infos) > 4096:
                            raise ValueError("artifact member limit")
                        for index, row in enumerate(rowset, len(rows) - len(rowset)):
                            row.update(artifact_id=record["artifact_id"],
                                       archive_sha256=receipt["sha256"])
                            selected = [i for i in infos if i.filename == row["member"]]
                            if len(selected) != 1:
                                row["status"] = "missing_or_duplicate"
                                continue
                            info = selected[0]
                            if (info.is_dir() or stat.S_ISLNK(info.external_attr >> 16)
                                    or info.file_size > MAX_SNAPSHOT_BYTES):
                                row["status"] = "unsupported_member"
                                continue
                            started = time.monotonic()
                            try:
                                with archive.open(info) as stream:
                                    raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
                                if len(raw) != info.file_size:
                                    raise ValueError("member size mismatch")
                                if raw in no_saving:
                                    row.update(no_saving[raw], search_reused=True)
                                    continue
                                report, packet = pack_json(
                                    raw, fine_grained=True, require_zlib_saving=True)
                                row.update(status=report["status"],
                                           source_sha256=hashlib.sha256(raw).hexdigest(),
                                           source_utf8_bytes=len(raw),
                                           source_zlib_bytes=report["source_zlib_bytes"],
                                           candidates=len(report["candidates"]))
                                if (packet is None and report["status"] == "no_saving"
                                        and len(raw) <= 64 * 1024):
                                    no_saving[raw] = {key: row[key] for key in (
                                        "status", "source_sha256", "source_utf8_bytes",
                                        "source_zlib_bytes", "candidates")}
                                if packet is not None:
                                    if unpack_json(packet) != raw:
                                        raise ValueError("packet roundtrip mismatch")
                                    filename = f"{index:02d}.packet.json"
                                    (stage / filename).write_bytes(packet)
                                    row.update(packet=filename,
                                               packet_sha256=hashlib.sha256(packet).hexdigest(),
                                               selected=report["selected"])
                            except (ValueError, TypeError, OSError, RuntimeError,
                                    zipfile.BadZipFile, RecursionError):
                                row["status"] = "invalid_or_unavailable_member"
                            finally:
                                row["elapsed_ms"] = round((time.monotonic() - started) * 1000)
                except (gh_identity.Error, ValueError, TypeError, KeyError,
                        OSError, zipfile.BadZipFile):
                    # Do not log raw provider errors or signed download URLs.
                    continue
            manifest = {"schema": "talkcompress-declared-artifacts/1",
                        "repository": repo, "run_id": run, "run_attempt": attempt,
                        "run_head_sha": head, "results": rows}
            print(json.dumps(manifest, sort_keys=True))
            if any("packet" in row for row in rows):
                (stage / "manifest.json").write_text(
                    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                stage.rename("transport-extra")


COMMANDS = {
    "select-layout": select_layout,
    "download-artifact": download_artifact,
    "producer-receipt": producer_receipt,
    "import-reports": import_reports,
    "investigate-junit": investigate_junit,
    "investigate-setup": investigate_setup,
    "prepare-handoff": prepare_handoff,
    "pack-declared-artifacts": pack_declared_artifacts,
}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print("Expected one of: " + ", ".join(COMMANDS), file=sys.stderr)
        return 2
    COMMANDS[sys.argv[1]]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
