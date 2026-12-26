"""Execute the actual reusable-workflow importer against local artifacts."""
import importlib.util
import hashlib
import json, os, shutil, sys
from pathlib import Path
import pytest


from repo_cli import load_cli_args


_cli_args = load_cli_args()
Command = _cli_args.Command
run_command = _cli_args.run_command

WORKFLOW = Path(__file__).parents[1] / '.github/workflows/reusable-junit-identity.yml'
if 'XPROBE_SOURCE' not in os.environ:
    pytest.skip('Run the collector lane with its pinned XPROBE_SOURCE', allow_module_level=True)
SOURCE = Path(os.environ['XPROBE_SOURCE'])
# A declared importer without its parser is a configuration failure, not a skip.
XML_SOURCE = Path(os.environ['IRONMATE_XML_SOURCE'])


DISPATCHER = WORKFLOW.parents[2] / 'scripts/ci_failure_handoff.py'
WORKFLOW_COMMANDS = {
    'Select single-artifact layout': 'select-layout',
    'Import bounded reports': 'import-reports',
    'Investigate failing reports': 'investigate-junit',
    'Investigate incomplete CI evidence': 'investigate-setup',
    'Prepare repair handoff': 'prepare-handoff',
}


def workflow_python(step):
    # Exercise the production dispatcher rather than a copied inline Python body.
    command = WORKFLOW_COMMANDS[step]
    workflow = WORKFLOW.read_text(encoding='utf-8')
    name = '      - name: ' + step + '\n'
    lane = workflow.split(name, 1)[1].split('\n      - name: ', 1)[0]
    expected = 'run: python -S shared-collector/scripts/ci_failure_handoff.py ' + command
    assert expected in lane, f'{step}: detached from the shared dispatcher'
    return (
        'import runpy, sys\n'
        f'sys.argv = [{str(DISPATCHER)!r}, {command!r}]\n'
        f'runpy.run_path({str(DISPATCHER)!r}, run_name="__main__")\n'
    )


def investigation_outputs(tmp_path):
    return dict(line.split('=', 1) for line in (tmp_path / 'collection-output').read_text().splitlines())


def run_collection(tmp_path, reports, expected=None, commit_sha=None, *, relocated=False, trace_parse=False,
                   prelude='', extra_path=()):
    reports = {name if '/' in name else 'fixture/' + name: data for name, data in reports.items()}
    if expected is None:
        expected = list(reports)[:100] or ['fixture/report.xml']
    importer = tmp_path / ('moved probe' if relocated else 'shared-xprobe')
    parser = tmp_path / ('moved parser' if relocated else 'shared-ironmate')
    importer.mkdir()
    parser.mkdir()
    shutil.copyfile(SOURCE, importer / 'xprobe.py')
    shutil.copyfile(XML_SOURCE, parser / 'xml_structure.py')
    for name, data in reports.items():
        path = tmp_path / 'reports' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    code = prelude + workflow_python('Import bounded reports')
    if trace_parse:
        # Instrument the real provider in the child, without copying its algorithm.
        code = """
import atexit, json, xml_structure, xprobe
from pathlib import Path
parse, identify = xml_structure.parse_xml_element, xprobe.cases_from_junit
roots, identities = [], []
def observed_parse(*args, **kwargs):
    root = parse(*args, **kwargs)
    roots.append(root)
    return root
def observed_identity(root, **kwargs):
    identities.append(bool(roots) and root is roots[-1])
    return identify(root, **kwargs)
xml_structure.parse_xml_element = observed_parse
xprobe.cases_from_junit = observed_identity
atexit.register(lambda: Path("parse-observation.json").write_text(
    json.dumps({"parses": len(roots), "same_root": identities}), encoding="utf-8"))
""" + code
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(importer), str(parser), str(tmp_path / 'shared-erroroadrunner'), *map(str, extra_path))), SOURCE_REPOSITORY='owner/repo',
               EXPECTED_REPORTS=json.dumps(expected), GITHUB_OUTPUT=str(tmp_path / 'collection-output'))
    env.pop('COMMIT_SHA', None)
    if commit_sha is not None:
        env['COMMIT_SHA'] = commit_sha
    result = run_command(Command([sys.executable, '-S', '-B', '-c', code]), cwd=tmp_path, env=env,
                         timeout=30, max_output_bytes=65_536)
    summary = json.loads((tmp_path / 'identity/collection.json').read_text())
    cases = [json.loads(line) for line in (tmp_path / 'identity/failure-identity.jsonl').read_text().splitlines()]
    return result, summary, cases


def test_single_bounded_parse_and_relocated_providers(tmp_path):
    reports = {'job/a.xml': b'<testsuite><testcase name="bad"><failure/></testcase></testsuite>'}
    observations = []
    originals = (SOURCE.read_bytes(), XML_SOURCE.read_bytes())
    for relocated in (False, True):
        folder = tmp_path / ('candidate with spaces' if relocated else 'baseline')
        folder.mkdir()
        result, summary, cases = run_collection(folder, reports, relocated=relocated, trace_parse=True)
        assert result.returncode == 0 and summary['complete'], result.stderr
        assert [row['value']['test'] for row in cases] == ['bad']
        assert json.loads((folder / 'parse-observation.json').read_text()) == {
            'parses': 1, 'same_root': [True],
        }
        observations.append((summary, cases, investigation_outputs(folder)))
    assert observations[0] == observations[1]
    assert (SOURCE.read_bytes(), XML_SOURCE.read_bytes()) == originals


def test_failures_preserve_provenance_and_redact(tmp_path):
    xml = b'<testsuite><testcase classname="a" name="b[secret]"><failure message="secret">secret</failure></testcase><testcase name="c"><error>secret</error></testcase><testcase name="skip"><skipped type="pytest.xfail">secret</skipped></testcase></testsuite>'
    result, summary, cases = run_collection(tmp_path, {'job1/result.xml': xml, 'job2/result.xml': xml})
    assert result.returncode == 0, result.stderr
    assert summary['complete'] and len(cases) == 4
    assert {row['value']['kind'] for row in cases} == {'failure', 'error'}
    assert len({row['id'] for row in cases}) == 4
    assert all(row['context']['commit_sha'] is None for row in cases)
    assert 'secret' not in json.dumps([summary, cases])



@pytest.mark.parametrize('sha', ['a' * 40, 'A' * 40, 'aB09' * 16])
def test_stated_commit_sha_reaches_summary_and_every_case(tmp_path, sha):
    xml = b'<testsuite><testcase name="a"><failure/></testcase><testcase name="b"><error/></testcase></testsuite>'
    result, summary, cases = run_collection(tmp_path, {'job/a.xml': xml}, commit_sha=sha)
    assert result.returncode == 0, result.stderr
    assert summary['commit_sha'] == sha.lower()
    assert [row['context']['commit_sha'] for row in cases] == [sha.lower()] * 2
    assert all(row['id'].startswith('owner/repo@' + sha.lower() + '/') for row in cases)


def test_empty_commit_sha_keeps_null(tmp_path):
    result, summary, cases = run_collection(tmp_path, {'job/a.xml': b'<testsuite><testcase name="a"><failure/></testcase></testsuite>'}, commit_sha='')
    assert result.returncode == 0 and summary['commit_sha'] is None
    assert cases[0]['context']['commit_sha'] is None and '@unmeasured/' in cases[0]['id']


@pytest.mark.parametrize('sha', ['abc123', 'g' * 40, 'a' * 41, 'refs/heads/main', 'a' * 39 + '\n'])
def test_invalid_commit_sha_fails_closed(tmp_path, sha):
    result, summary, cases = run_collection(tmp_path, {'job/a.xml': b'<testsuite><testcase name="a"><failure/></testcase></testsuite>'}, commit_sha=sha)
    assert result.returncode == 1 and summary['error'] == 'invalid_commit_sha'
    assert summary['commit_sha'] is None and all(row['context']['commit_sha'] is None for row in cases)


@pytest.mark.parametrize('sha', ['A' * 40, 'aB09' * 16, ''])
@pytest.mark.parametrize('whitespace', [' ', '\n', '\t', '\r\n', '\u00a0'])
@pytest.mark.parametrize('position', ['before', 'after'])
def test_commit_sha_whitespace_fails_closed(tmp_path, sha, whitespace, position):
    sha = whitespace + sha if position == 'before' else sha + whitespace
    xml = b'<testsuite><testcase name="a"><failure/></testcase></testsuite>'
    result, summary, cases = run_collection(tmp_path, {'job/a.xml': xml}, commit_sha=sha)
    assert result.returncode == 1 and summary['error'] == 'invalid_commit_sha'
    assert not summary['complete'] and summary['commit_sha'] is None
    assert len(cases) == 1 and cases[0]['context']['commit_sha'] is None
    assert '@unmeasured/' in cases[0]['id']

def test_no_report_is_not_success(tmp_path):
    result, summary, cases = run_collection(tmp_path, {})
    assert result.returncode == 1 and summary['error'] == 'no_reports' and cases == []


def test_malformed_and_oversized_are_not_silent(tmp_path):
    result, summary, cases = run_collection(tmp_path, {'a.xml': b'not XML secret', 'b.xml': b'x' * 4_000_001})
    assert result.returncode == 1 and not summary['complete'] and cases == []
    assert all(not row['measured'] for row in summary['reports'])
    assert all("collected_sha256" not in row for row in summary["reports"])
    assert 'secret' not in json.dumps(summary)


def test_large_valid_matrix_reports_are_not_missing(tmp_path):
    # Real mcp-toolcall-lab reports are about 2.31 MB each; a long parameter
    # label is valid XML, not an indication of a failed or absent report.
    xml = (b'<testsuite><testcase name="ok[' + b'x' * 2_312_428
           + b']"/></testsuite>')
    result, summary, cases = run_collection(tmp_path, {'job1/a.xml': xml, 'job2/b.xml': xml})
    assert result.returncode == 0, result.stderr
    assert summary['complete'] and not summary['missing_reports'] and not cases
    assert all(row['measured'] for row in summary['reports'])


def test_report_byte_limit_boundary_and_total_budget(tmp_path):
    prefix, suffix = b'<testsuite>', b'</testsuite>'
    xml = prefix + b' ' * (4_000_000 - len(prefix) - len(suffix)) + suffix
    result, summary, _ = run_collection(tmp_path, {'job/a.xml': xml})
    assert result.returncode == 0 and summary['complete']
    # Use independent directories so the collector fixtures do not overlap.
    aggregate = tmp_path / 'aggregate'
    aggregate.mkdir()
    result, summary, _ = run_collection(aggregate, {f'job/{i}.xml': xml for i in range(6)})
    assert result.returncode == 1 and not summary['complete'] and summary['missing_reports']


def test_truncated_cases_are_recorded(tmp_path):
    xml = b'<testsuite>' + b'<testcase name="b"><failure/></testcase>' * 1001 + b'</testsuite>'
    result, summary, cases = run_collection(tmp_path, {'a.xml': xml})
    assert result.returncode == 1 and summary['reports'][0]['truncated'] and len(cases) == 1000


def test_report_count_is_bounded(tmp_path):
    result, summary, cases = run_collection(tmp_path, {f'{i}.xml': b'<testsuite/>' for i in range(101)})
    assert result.returncode == 1 and summary['limit'] == 'report_count'
    assert len(summary['reports']) == 100 and not cases


def test_partial_matrix_is_incomplete(tmp_path):
    expected = [f'junit-py3.{i}/pytest-3.{i}.xml' for i in range(9, 15)]
    result, summary, _ = run_collection(tmp_path, {name: b'<testsuite><testcase name="ok"/></testsuite>' for name in expected[:-1]}, expected)
    assert result.returncode == 1 and not summary['complete']
    assert summary['missing_reports'] == [expected[-1]]


def test_full_matrix_is_complete(tmp_path):
    expected = [f'junit-py3.{i}/pytest-3.{i}.xml' for i in range(9, 15)]
    result, summary, _ = run_collection(tmp_path, {name: b'<testsuite><testcase name="ok"/></testsuite>' for name in expected}, expected)
    assert result.returncode == 0 and summary['complete']
    assert summary['missing_reports'] == summary['unexpected_reports'] == []


def test_extra_cannot_replace_missing_report(tmp_path):
    result, summary, _ = run_collection(tmp_path, {'job1/a.xml': b'<testsuite/>', 'stray/b.xml': b'<testsuite/>'}, ['job1/a.xml', 'job2/b.xml'])
    assert result.returncode == 1 and summary['missing_reports'] == ['job2/b.xml']
    assert len(summary['unexpected_reports']) == 1
    assert 'stray' not in json.dumps(summary)


def test_extra_with_complete_expected_set_still_fails(tmp_path):
    result, summary, _ = run_collection(tmp_path, {'job/a.xml': b'<testsuite/>', 'job/b.xml': b'<testsuite/>'}, ['job/a.xml'])
    assert result.returncode == 1 and not summary['missing_reports']
    assert len(summary['unexpected_reports']) == 1


@pytest.mark.parametrize('expected', [[], ['job/a.xml', 'job/a.xml'], ['../a.xml'], ['job/../a.xml'], 'job/a.xml', None])
def test_invalid_expectation_fails_closed(tmp_path, expected):
    # JSON null is supplied explicitly instead of invoking helper defaults.
    if expected is None:
        expected = {'unexpected': 'shape'}
    result, summary, _ = run_collection(tmp_path, {'job/a.xml': b'<testsuite/>'}, expected)
    assert result.returncode == 1 and summary['error'] == 'invalid_expected_reports'


@pytest.mark.parametrize('xml', [b'', b'<bad/>', b'<testsuite>' + b'<testcase><failure/></testcase>' * 1001 + b'</testsuite>'])
def test_invalid_or_truncated_report_does_not_fill_slot(tmp_path, xml):
    result, summary, _ = run_collection(tmp_path, {'job/a.xml': xml}, ['job/a.xml'])
    assert result.returncode == 1 and summary['missing_reports'] == ['job/a.xml']


@pytest.mark.parametrize('expected,name', [(['one/a.xml'], 'one'), (['one/a.xml', 'one/b.xml'], 'one'), (['one/a.xml', 'two/a.xml'], '')])
def test_artifact_layout_uses_exact_name_only_for_one_artifact(tmp_path, expected, name):
    code = workflow_python('Select single-artifact layout')
    output = tmp_path / 'output'
    env = dict(os.environ, EXPECTED_REPORTS=json.dumps(expected), GITHUB_OUTPUT=str(output))
    result = run_command(Command([sys.executable, '-c', code]), env=env)
    assert result.returncode == 0
    assert output.read_text() == 'single_artifact=' + name + '\n'


@pytest.mark.parametrize('outcome', ['failure', 'skipped', ''])
def test_exact_artifact_failed_download_does_not_import_extracted_xml(tmp_path, monkeypatch, outcome):
    monkeypatch.setenv('REQUIRE_ARTIFACT_ID', 'true')
    monkeypatch.setenv('SELECTED_ARTIFACT_ID', '123')
    monkeypatch.setenv('RAW_DOWNLOAD_OUTCOME', outcome)
    result, summary, cases = run_collection(
        tmp_path, {'job/a.xml': b'<testsuite><testcase name="bad"><failure/></testcase></testsuite>'})
    assert result.returncode == 1 and not summary['complete']
    assert summary['error'] == 'exact_artifact_download_failed'
    assert summary['selected_artifact_id'] is None
    assert summary['missing_reports'] == ['job/a.xml']
    assert not cases and not summary['reports']


def test_exact_artifact_success_does_not_attest_producer_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv('REQUIRE_ARTIFACT_ID', 'true')
    monkeypatch.setenv('SELECTED_ARTIFACT_ID', '123')
    monkeypatch.setenv('RAW_DOWNLOAD_OUTCOME', 'success')
    result, summary, _ = run_collection(
        tmp_path, {'job/a.xml': b'<testsuite><testcase name="ok"/></testsuite>'})
    assert result.returncode == 0 and summary['complete']
    assert summary['selected_artifact_id'] == '123'
    timing = json.loads((tmp_path / 'identity/timing.json').read_text())
    assert timing['selected_artifact_id'] == '123'
    assert timing['producer_attempts_verified'] is False


@pytest.mark.parametrize("raw_outcome,exact_outcome,complete", [("success", "success", True),
    ("failure", "success", False), ("success", "failure", False)])
def test_named_exact_mixed_collection_refuses_unverified_downloads(tmp_path, monkeypatch, raw_outcome, exact_outcome, complete):
    for key, value in {"REQUIRE_ARTIFACT_ID": "true", "SELECTED_ARTIFACT_ID": "17911583805",
                       "SELECTED_ARTIFACT_NAME": "junit-setup-vendor", "RAW_DOWNLOAD_OUTCOME": exact_outcome,
                       "COMMON_DOWNLOAD_OUTCOME": raw_outcome, "REQUIRE_COMMON_DOWNLOAD": "true"}.items():
        monkeypatch.setenv(key, value)
    reports = {"junit-setup-vendor/setup.xml": b'<testsuite><testcase name="ok"/></testsuite>',
               "junit-setup-py3.15-rest/setup.xml": b'<testsuite><testcase name="ok"/></testsuite>'}
    result, summary, cases = run_collection(tmp_path, reports)
    assert (result.returncode == 0) == complete and summary["complete"] == complete
    assert summary["selected_artifact_name"] == "junit-setup-vendor"
    assert summary["selected_artifact_id"] == ("17911583805" if complete else None)
    assert len(summary["reports"]) == (2 if complete else 0) and not cases


def test_successful_reports_do_not_request_investigator(tmp_path):
    result, summary, _ = run_collection(tmp_path, {'job/a.xml': b'<testsuite><testcase name="ok"/></testsuite>'})
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == 0 and summary['complete']
    assert outputs['has_failures'] == 'false'


def test_collected_digest_binds_exact_bytes_not_path_or_parsed_values(tmp_path):
    original = b'<testsuite><testcase name="ok" time="2.5"/></testsuite>'
    digests = []
    ids = []
    for i, raw in enumerate((original, original + b'\n')):
        folder = tmp_path / str(i)
        folder.mkdir()
        result, summary, cases = run_collection(folder, {"job/a.xml": raw}, trace_parse=True)
        assert result.returncode == 0 and summary["complete"] and cases == []
        row = summary["reports"][0]
        assert row["collected_sha256"] == hashlib.sha256(raw).hexdigest()
        assert json.loads((folder / "parse-observation.json").read_text()) == {
            "parses": 1, "same_root": [True],
        }
        digests.append(row["collected_sha256"])
        ids.append(row["report_id"])
    assert ids[0] == ids[1] and digests[0] != digests[1]


def test_timing_provider_unavailable_does_not_change_failure_identity(tmp_path):
    result, summary, cases = run_collection(tmp_path, {
        "job/a.xml": b'<testsuite><testcase name="ok" time="2.5"/></testsuite>',
    })
    timing = json.loads((tmp_path / "identity/timing.json").read_text())
    assert result.returncode == 0 and summary["complete"] and cases == []
    assert not timing["provider_available"] and not timing["complete"]
    assert timing["reports"] == []


def test_real_timing_provider_reuses_bounded_reports(tmp_path):
    if not os.environ.get("ERROROADRUNNER_SOURCE"):
        pytest.skip("Set ERROROADRUNNER_SOURCE to the provider Err checkout")
    source = Path(os.environ["ERROROADRUNNER_SOURCE"]).resolve()
    if "def junit_timing(" not in (source / "errlib/triage.py").read_text():
        pytest.skip("Provider revision does not yet support timing evidence")
    provider = tmp_path / "shared-erroroadrunner"
    provider.mkdir()
    shutil.copytree(source / "errlib", provider / "errlib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(source / "pyproject.toml", provider / "pyproject.toml")
    result, summary, cases = run_collection(tmp_path, {
        "job/a.xml": b'<testsuite><testcase classname="a.B" name="slow" time="2.5"/></testsuite>',
    })
    timing = json.loads((tmp_path / "identity/timing.json").read_text())
    assert result.returncode == 0 and summary["complete"] and cases == []
    assert timing["provider_available"] and timing["complete"]
    assert timing["reports"][0]["report_id"] == summary["reports"][0]["report_id"]
    assert timing["reports"][0]["case_seconds"] == 2.5


def test_partial_rerun_does_not_attest_producer_attempt(tmp_path, monkeypatch):
    # Simulate the run-level download: matrix A was not rerun, B was.
    # Untrusted XML must not make either report authoritative for an attempt.
    provider = tmp_path / "shared-erroroadrunner" / "errlib"
    provider.mkdir(parents=True)
    (provider / "triage.py").write_text(
        "def junit_timing(root):\n"
        "    return {'complete': True, 'case_seconds': float(root[0].attrib['time'])}\n"
    )
    monkeypatch.setenv("SOURCE_RUN_ID", "77")
    monkeypatch.setenv("SOURCE_RUN_ATTEMPT", "2")
    proc, collection, _ = run_collection(tmp_path, {
        "matrix-a/junit.xml": b'<testsuite><testcase name="old" time="1" attempt="1"/></testsuite>',
        "matrix-b/junit.xml": b'<testsuite><testcase name="rerun" time="2" attempt="2"/></testsuite>',
    })
    assert proc.returncode == 0 and collection["complete"]
    timing = json.loads((tmp_path / "identity/timing.json").read_text())
    assert timing["run_id"] == "77" and timing["collection_attempt"] == "2"
    assert timing["complete"] and timing["producer_attempts_verified"] is False
    assert "attempt" not in timing
    assert {row["report_id"]: row["collected_sha256"] for row in timing["reports"]} == {
        row["report_id"]: row["collected_sha256"] for row in collection["reports"]
    }
    assert sorted((row["case_seconds"], row["producer_attempt"]) for row in timing["reports"]) == [
        (1.0, None), (2.0, None),
    ]


VENDOR = WORKFLOW.parents[2] / "vendor"
RECEIPT_XML = b'<testsuite><testcase name="ok" time="1.5"/></testsuite>'
# Replace only GitHub transport; gh_identity's own attempt/job checks still run.
JOBS_TRANSPORT = r"""
import json, os
import gh_identity as ghi
def request(method, path, **kwargs):
    assert method == "GET" and kwargs["transport"] == "urllib"
    rows = json.loads(os.environ["FAKE_JOBS"])
    attempt = path.split("/attempts/", 1)[1].split("/", 1)[0]
    assert path == f"repos/owner/repo/actions/runs/77/attempts/{attempt}/jobs?per_page=100&page=1", path
    return {"total_count": len(rows), "jobs": [
        {"id": job_id, "run_id": 77, "run_attempt": job_attempt, "head_sha": "e" * 40,
         "status": "completed", "conclusion": "success", "steps": []} for job_id, job_attempt in rows]}
ghi.request = request
"""


def write_producer_receipt(folder, *, attempt="1", job_id="555", env_extra=None):
    """Run the actual producer stage in a real Git checkout, as the producer job does."""
    folder.mkdir(parents=True, exist_ok=True)
    git = lambda *args: run_command(Command(["git", *args]), cwd=folder, timeout=30, max_output_bytes=65_536)
    git("init", "-q")
    (folder / "build").mkdir()
    (folder / "build/pytest.xml").write_bytes(RECEIPT_XML)
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x")
    head = git("rev-parse", "HEAD").stdout.strip()
    env = dict(os.environ, PYTHONPATH=str(VENDOR), RECEIPT_DIR="build", PRODUCER_JOB_ID=job_id,
               GITHUB_REPOSITORY="owner/repo", GITHUB_RUN_ID="77", GITHUB_RUN_ATTEMPT=attempt,
               GITHUB_JOB="test", GITHUB_EVENT_NAME="pull_request", GITHUB_SHA="e" * 40)
    env.update(env_extra or {})
    result = run_command(Command([sys.executable, "-S", str(DISPATCHER), "producer-receipt"]), cwd=folder,
                         env=env, timeout=30, max_output_bytes=65_536)
    assert result.returncode == 0, result.stderr
    path = folder / "build/producer-receipt.json"
    return head, (json.loads(path.read_text()) if path.exists() else None)


def collect_with_receipt(tmp_path, monkeypatch, receipt, head, *, collection_attempt="2", jobs=((555, 1),),
                         xml=RECEIPT_XML):
    provider = tmp_path / "shared-erroroadrunner" / "errlib"
    provider.mkdir(parents=True)
    (provider / "triage.py").write_text(
        "def junit_timing(root):\n"
        "    return {'complete': True, 'case_seconds': float(root[0].attrib['time'])}\n")
    if receipt is not None:
        target = tmp_path / "reports/junit-py/producer-receipt.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(receipt))
    monkeypatch.setenv("SOURCE_RUN_ID", "77")
    monkeypatch.setenv("SOURCE_RUN_ATTEMPT", collection_attempt)
    monkeypatch.setenv("FAKE_JOBS", json.dumps(jobs))
    summary_file = tmp_path / "step-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    result, collection, _ = run_collection(tmp_path, {"junit-py/pytest.xml": xml}, commit_sha=head,
                                           prelude=JOBS_TRANSPORT, extra_path=(VENDOR,))
    timing = json.loads((tmp_path / "identity/timing.json").read_text())
    return result, collection, timing, summary_file


def test_producer_receipt_binds_report_digest_job_and_actual_checkout(tmp_path):
    head, receipt = write_producer_receipt(tmp_path / "producer")
    assert receipt == {
        "schema": "ci-producer-receipt/1", "repository": "owner/repo", "run_id": "77", "run_attempt": "1",
        "job": "test", "job_id": 555, "event": "pull_request", "event_sha": "e" * 40,
        "checkout_sha": head, "reports": {"pytest.xml": hashlib.sha256(RECEIPT_XML).hexdigest()},
        "runtime_environment": "not_observed"}
    # Actual HEAD, never the event SHA supplied by Actions.
    assert receipt["checkout_sha"] != receipt["event_sha"]


@pytest.mark.parametrize("missing", ["PRODUCER_JOB_ID", "GITHUB_RUN_ATTEMPT"])
def test_producer_receipt_is_not_written_without_identity(tmp_path, missing):
    _, receipt = write_producer_receipt(tmp_path / "producer", env_extra={missing: ""})
    assert receipt is None


def test_mixed_attempt_receipt_verifies_producer_without_collector_attempt(tmp_path, monkeypatch):
    head, receipt = write_producer_receipt(tmp_path / "producer", attempt="1")
    result, collection, timing, summary = collect_with_receipt(tmp_path / "collector", monkeypatch, receipt, head)
    assert result.returncode == 0 and collection["complete"], result.stderr
    assert collection["producer_receipts"] == {
        "junit-py": {"status": "verified", "producer_attempt": 1, "producer_job_id": 555}}
    assert collection["producer_attempts_verified"] is True
    assert timing["collection_attempt"] == "2" and timing["producer_attempts_verified"] is True
    assert [(row["producer_attempt"], row["producer_job_id"]) for row in timing["reports"]] == [(1, 555)]
    assert "Mixed-attempt producer receipt" in result.stdout
    assert "🧾 producer receipt junit-py: verified (attempt 1, job 555)" in result.stdout
    assert "producer attempt 1 job 555, collection attempt 2" in summary.read_text()


def test_same_attempt_receipt_verifies_without_mixed_notice(tmp_path, monkeypatch):
    head, receipt = write_producer_receipt(tmp_path / "producer", attempt="2")
    result, collection, timing, summary = collect_with_receipt(
        tmp_path / "collector", monkeypatch, receipt, head, jobs=((555, 2),))
    assert collection["producer_receipts"]["junit-py"]["producer_attempt"] == 2
    assert timing["producer_attempts_verified"] is True
    assert "Mixed-attempt" not in result.stdout and not summary.exists()


@pytest.mark.parametrize("case, status", [
    ("missing", "missing"),
    ("digest", "digest_mismatch"),
    ("extra_report", "digest_mismatch"),
    ("future_attempt", "attempt_mismatch"),
    ("api_attempt", "attempt_mismatch"),
    ("job", "job_mismatch"),
    ("checkout", "checkout_mismatch"),
    ("repository", "identity_mismatch"),
    ("schema", "invalid"),
])
def test_unverified_receipt_keeps_producer_attempt_unknown(tmp_path, monkeypatch, case, status):
    head, receipt = write_producer_receipt(tmp_path / "producer", attempt="1")
    jobs, xml, stated = ((555, 1),), RECEIPT_XML, head
    if case == "missing":
        receipt = None
    elif case == "digest":
        xml = RECEIPT_XML + b"\n"  # mutated after the producer hashed it
    elif case == "extra_report":
        receipt["reports"]["other.xml"] = "0" * 64
    elif case == "future_attempt":
        receipt["run_attempt"] = "3"
    elif case == "api_attempt":
        jobs = ((555, 2),)  # the listing for attempt 1 reports another attempt
    elif case == "job":
        jobs = ((556, 1),)
    elif case == "checkout":
        stated = "f" * 40
    elif case == "repository":
        receipt["repository"] = "other/repo"
    else:
        receipt["schema"] = "ci-producer-receipt/0"
    result, collection, timing, _ = collect_with_receipt(
        tmp_path / "collector", monkeypatch, receipt, stated, jobs=jobs, xml=xml)
    # Receipt verification is evidence; it never changes collection success.
    assert result.returncode == 0 and collection["complete"], result.stderr
    assert collection["producer_receipts"] == {"junit-py": {"status": status}}
    assert collection["producer_attempts_verified"] is False
    assert timing["producer_attempts_verified"] is False and timing["collection_attempt"] == "2"
    assert [(row["producer_attempt"], row["producer_job_id"]) for row in timing["reports"]] == [(None, None)]
    assert "Mixed-attempt" not in result.stdout
    assert f"🧾 producer receipt junit-py: {status}\n" in result.stdout


def test_failure_investigation_keeps_passing_matrix_legs(tmp_path):
    reports = {
        'junit-py3.11/junit.xml': b'<testsuite><testcase name="a"><failure/></testcase></testsuite>',
        'junit-py3.15/junit.xml': b'<testsuite><testcase name="a"/></testsuite>',
    }
    result, summary, _ = run_collection(tmp_path, reports)
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == 0 and summary['complete']
    assert outputs['has_failures'] == 'true'
    assert json.loads(outputs['investigation_reports']) == sorted(reports)


@pytest.mark.parametrize('xml', [
    b'<testsuite><testcase><failure/></testcase>',
    b'<testsuite>\xff</testsuite>',
    b'<testsuite>' + b'<nested>' * 257 + b'</nested>' * 257 + b'</testsuite>',
    b'<!DOCTYPE testsuite [<!ENTITY x "failure">]><testsuite><testcase><failure>&x;</failure></testcase></testsuite>',
    b'<testsuite><testcase><failure/></testcase></testsuite>' + b' ' * 4_000_001,
    b'<testsuite>' + b'<testcase name="b"><failure/></testcase>' * 1001 + b'</testsuite>',
], ids=['malformed', 'invalid-utf8', 'depth-limit', 'doctype', 'oversized', 'truncated'])
def test_invalid_or_truncated_evidence_cannot_start_investigation(tmp_path, xml):
    result, _, _ = run_collection(tmp_path, {'job/a.xml': xml})
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == 1
    assert outputs['has_failures'] == 'false'
    assert json.loads(outputs['investigation_reports']) == []


def test_unexpected_failure_cannot_start_investigation(tmp_path):
    result, _, _ = run_collection(tmp_path, {
        'job/a.xml': b'<testsuite/>',
        'unexpected/b.xml': b'<testsuite><testcase><failure/></testcase></testsuite>',
    }, expected=['job/a.xml'])
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == 1
    assert outputs['has_failures'] == 'false'
    assert json.loads(outputs['investigation_reports']) == ['job/a.xml']


def test_incomplete_collection_still_investigates_available_valid_reports(tmp_path):
    result, summary, _ = run_collection(tmp_path, {
        'job/a.xml': b'<testsuite><testcase><error/></testcase></testsuite>',
        'job/b.xml': b'<testsuite/>',
    }, expected=['job/a.xml', 'job/b.xml', 'missing/c.xml'])
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == 1 and not summary['complete']
    assert outputs['has_failures'] == 'true'
    assert json.loads(outputs['investigation_reports']) == ['job/a.xml', 'job/b.xml']


@pytest.mark.parametrize('xml,collector_code', [
    (b'<testsuite xmlns="urn:junit"><testcase name="a"><failure/></testcase></testsuite>', 1),
    (b'<testsuite tests="0" errors="1"><error message="ImportError: cannot collect tests"/></testsuite>', 0),
])
def test_namespace_and_collection_failures_reach_err_without_changing_identity_contract(tmp_path, xml, collector_code):
    result, summary, cases = run_collection(tmp_path, {'job/a.xml': xml})
    outputs = investigation_outputs(tmp_path)
    assert result.returncode == collector_code
    assert summary['complete'] is (collector_code == 0)
    assert cases == []
    assert outputs['has_failures'] == 'true'
    assert json.loads(outputs['investigation_reports']) == ['job/a.xml']


def test_symlinked_artifact_directory_cannot_supply_diagnostic_evidence(tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    reports = tmp_path / 'reports'
    reports.mkdir()
    (reports / 'job').symlink_to(outside, target_is_directory=True)
    run_collection(tmp_path, {'job/a.xml': b'<testsuite><testcase><failure/></testcase></testsuite>'})
    outputs = investigation_outputs(tmp_path)
    assert outputs['has_failures'] == 'false'
    assert json.loads(outputs['investigation_reports']) == []


def run_investigation(tmp_path):
    outputs = investigation_outputs(tmp_path)
    env = dict(os.environ, INVESTIGATION_REPORTS=outputs['investigation_reports'],
               GITHUB_STEP_SUMMARY=str(tmp_path / 'step-summary'))
    return run_command(Command([sys.executable, '-c', workflow_python('Investigate failing reports')]),
                       cwd=tmp_path, env=env)


def test_diagnostic_failure_does_not_replace_collection_evidence(tmp_path):
    result, summary, cases = run_collection(tmp_path, {
        'job/a.xml': b'<testsuite><testcase name="a"><failure/></testcase></testsuite>',
    })
    identity_before = {p.name: p.read_bytes() for p in (tmp_path / 'identity').iterdir()}
    provider = tmp_path / 'shared-erroroadrunner'
    provider.mkdir()
    (provider / 'erroroadrunner.py').write_text('print("investigator unavailable")\nraise SystemExit(7)\n')
    diagnosis = run_investigation(tmp_path)
    assert diagnosis.returncode == 7
    assert result.returncode == 0 and summary['complete'] and len(cases) == 1
    assert identity_before == {p.name: p.read_bytes() for p in (tmp_path / 'identity').iterdir()}
    assert 'investigator unavailable' in (tmp_path / 'investigation/summary.txt').read_text()


def test_real_err_entry_receives_saved_matrix_without_caller_checkout(tmp_path):
    if 'ERROROADRUNNER_SOURCE' not in os.environ:
        pytest.skip('Set ERROROADRUNNER_SOURCE to the provider Err checkout for integration coverage')
    source = Path(os.environ['ERROROADRUNNER_SOURCE']).resolve()
    provider = tmp_path / 'shared-erroroadrunner'
    provider.mkdir()
    for name in ('erroroadrunner.py', 'pyproject.toml'):
        shutil.copyfile(source / name, provider / name)
    shutil.copytree(source / 'errlib', provider / 'errlib', ignore=shutil.ignore_patterns('__pycache__'))
    result, summary, _ = run_collection(tmp_path, {
        'junit-py3.11/junit.xml': b'<testsuite><testcase classname="tests.test_example" name="case"><failure message="AssertionError: mismatch"/></testcase></testsuite>',
        'junit-py3.15/junit.xml': b'<testsuite><testcase classname="tests.test_example" name="case"/></testsuite>',
    })
    diagnosis = run_investigation(tmp_path)
    assert result.returncode == diagnosis.returncode == 0, diagnosis.stderr
    assert summary['complete']
    report = json.loads((tmp_path / 'investigation/report.json').read_text())
    assert report['mode'] == 'evidence'
    assert report['command']['argv'] == []
    assert report['outcome']['exit_code'] is None
    assert report['outcome']['junit_failure'] is True
    assert report['squads'] == []
    assert report['matrix']['total'] == 2
    assert report['matrix']['failing'] == 1
    assert report['records'][0]['error_type'] == 'AssertionError'
    assert Path(report['command']['cwd']).parent != tmp_path
    assert (tmp_path / 'step-summary').is_file()


def run_handoff(tmp_path, *, collection_outcome="failure", investigation_outcome="skipped", recovery_upload_outcome="skipped", log_only=False):
    env = dict(os.environ, SOURCE_REPOSITORY="owner/repo", SOURCE_RUN_ID="123",
               SOURCE_RUN_ATTEMPT="2", SOURCE_EVENT_SHA="a" * 40,
               COLLECTION_OUTCOME=collection_outcome, INVESTIGATION_OUTCOME=investigation_outcome,
               PRODUCER_FAILED=str(log_only).lower(), LOG_ONLY=str(log_only).lower(),
               RECOVERY_UPLOAD_OUTCOME=recovery_upload_outcome,
               OUTPUT_ARTIFACT="failure-identity", GITHUB_STEP_SUMMARY=str(tmp_path / "step-summary"))
    result = run_command(Command([sys.executable, "-c", workflow_python("Prepare repair handoff")]),
                         cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    return json.loads((tmp_path / "handoff/handoff.json").read_text())


def test_missing_junit_does_not_interrupt_handoff(tmp_path):
    result, summary, _ = run_collection(tmp_path, {})
    assert result.returncode == 1
    receipt = run_handoff(tmp_path)
    assert receipt["status"] == "needs_evidence" and not receipt["collection_complete"]
    assert receipt["missing_reports"] == summary["missing_reports"]
    assert receipt["run_url"].endswith("/runs/123/attempts/2")
    assert not receipt["diagnoses"] and receipt["investigation_artifact"] is None
    assert "do not treat missing reports as passing tests" in receipt["next_action"]


def test_valid_report_and_partial_setup_evidence_reach_repair_handoff(tmp_path):
    run_collection(tmp_path, {}, commit_sha="b" * 40)
    out = tmp_path / "investigation"
    out.mkdir()
    report = {"schema": "sentinel-report/v1", "mode": "evidence",
              "triage": {"found": ["redacted details stay in investigation"]},
              "next_investigation_steps": ["inspect failing setup"]}
    (out / "setup-456.json").write_text(json.dumps(report))
    (out / "recovery.json").write_text(json.dumps({"complete": True, "jobs": [
        {"job_id": 456, "status": "investigated"}, {"job_id": 789, "status": "log_unavailable"}]}))
    receipt = run_handoff(tmp_path)
    assert receipt["status"] == "partial" and not receipt["collection_complete"]
    assert receipt["tested_commit_sha"] == "b" * 40 and receipt["event_sha"] == "a" * 40
    assert receipt["diagnoses"] == [{"file": "setup-456.json", "job_id": 456}]
    assert receipt["failed_jobs"][1]["status"] == "log_unavailable"
    assert "redacted details" not in json.dumps(receipt)
    assert receipt["investigation_artifact"] == "failure-identity-investigation"


def test_failed_investigator_cannot_pass_off_stale_report(tmp_path):
    run_collection(tmp_path, {"job/a.xml": b'<testsuite><testcase name="a"><failure/></testcase></testsuite>'})
    out = tmp_path / "investigation"
    out.mkdir()
    (out / "report.json").write_text(json.dumps({"schema": "sentinel-report/v1", "mode": "evidence",
                                                 "triage": {}, "next_investigation_steps": []}))
    receipt = run_handoff(tmp_path, collection_outcome="success", investigation_outcome="failure")
    assert receipt["status"] == "needs_evidence" and receipt["diagnoses"] == []


@pytest.mark.parametrize("log_only", [False, True])
@pytest.mark.parametrize("jobs_available", [True, False])
@pytest.mark.parametrize("log_failure", ["unavailable", "truncated"])
def test_setup_log_recovery_uses_exact_attempt_and_real_investigator(tmp_path, jobs_available, log_only, log_failure):
    if "ERROROADRUNNER_SOURCE" not in os.environ:
        pytest.skip("Set ERROROADRUNNER_SOURCE to the provider Err checkout")
    source = Path(os.environ["ERROROADRUNNER_SOURCE"]).resolve()
    provider = tmp_path / "shared-erroroadrunner"
    provider.mkdir()
    for name in ("erroroadrunner.py", "pyproject.toml"):
        shutil.copyfile(source / name, provider / name)
    shutil.copytree(source / "errlib", provider / "errlib", ignore=shutil.ignore_patterns("__pycache__"))
    # The recovery writer is owned by this parent checkout, not the investigator.
    assert not (provider / "scripts").exists()
    assert not (provider / "vendor").exists()
    # Use the enrolled provider and command runner; replace only the external
    # GitHub transport so exact attempt/job/SHA checks execute in gh_identity.
    cli = WORKFLOW.parents[2] / "vendor"
    transport = r'''
import os
import gh_identity as ghi

def request(method, path, **kwargs):
    assert method == "GET" and kwargs["transport"] == "urllib"
    if path == "repos/owner/repo/actions/runs/123/attempts/2":
        return {"id": 123, "run_attempt": 2, "head_sha": "a" * 40}
    if path == "repos/owner/repo/actions/runs/123/attempts/2/jobs?per_page=100&page=1":
        if os.environ["JOBS_AVAILABLE"] != "true":
            raise ghi.Error("permission_or_rate_limit")
        return {"total_count": 3, "jobs": [
            {"id": job_id, "run_id": 123, "run_attempt": 2, "head_sha": "a" * 40,
             "status": "completed", "conclusion": conclusion, "steps": []}
            for job_id, conclusion in ((456, "timed_out"), (789, "failure"), (999, "success"))
        ]}
    raise AssertionError(path)

def download(path, **kwargs):
    assert kwargs["transport"] == "urllib" and kwargs["max_bytes"] == 2_000_000
    if path == "repos/owner/repo/actions/jobs/456/logs":
        return {"complete": True, "truncated": False, "text":
            "2000-01-01T00:00:00.0000000Z ##[group]Run Install dependencies\n"
            "2000-01-01T00:00:01.0000000Z ##[endgroup]\n"
            "2000-01-01T00:00:02.0000000Z ##[error]The action 'Install dependencies' has timed out after 15 minutes.\n"}
    if path == "repos/owner/repo/actions/jobs/789/logs":
        if os.environ["LOG_FAILURE"] == "truncated":
            return {"complete": False, "truncated": True, "text": None}
        raise ghi.Error("not_found_or_inaccessible")
    raise AssertionError(path)

ghi.request = request
ghi._download_job_log = download
'''
    if not log_only:
        run_collection(tmp_path, {})
    env = dict(os.environ, PYTHONPATH=str(cli), SOURCE_REPOSITORY="owner/repo", SOURCE_RUN_ID="123",
               SOURCE_RUN_ATTEMPT="2", COLLECTION_OUTCOME="skipped" if log_only else "failure",
               PRODUCER_FAILED="true", LOG_ONLY=str(log_only).lower(),
               JOBS_AVAILABLE=str(jobs_available).lower(), LOG_FAILURE=log_failure)
    result = run_command(Command([sys.executable, "-c", transport + workflow_python("Investigate incomplete CI evidence")]),
                         cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    recovery = json.loads((tmp_path / "investigation/recovery.json").read_text())
    from xml.etree import ElementTree as ET
    assert recovery["ticket_errors"] == []
    if not log_only or not jobs_available:
        evidence = ET.parse(tmp_path / "recovery-junit/evidence.xml").getroot()
        assert evidence.attrib["name"] == "ci.recovery.run-123.attempt-2"
        assert evidence.find("./testcase/error").get("type") == "EvidenceMissing"
    if not log_only:
        original = json.loads((tmp_path / "identity/collection.json").read_text())
        assert not original["complete"] and original["missing_reports"] == ["fixture/report.xml"]
    else:
        assert not (tmp_path / "identity").exists()
        if jobs_available:
            assert not (tmp_path / "recovery-junit/evidence.xml").exists()
    assert not (tmp_path / "reports/fixture/report.xml").exists()
    receipt = run_handoff(tmp_path, recovery_upload_outcome="success", log_only=log_only)
    if log_only:
        assert receipt["evidence_mode"] == "logs_only" and not receipt["collection_complete"]
        assert receipt["missing_reports"] == [] and receipt["identity_artifact"] is None
    assert receipt["recovery_junit_artifact"] == "failure-identity-recovery-junit"
    if not jobs_available:
        assert not recovery["complete"] and recovery["jobs"] == []
        assert recovery["job_listing_error"] == "permission_or_rate_limit"
        assert not (tmp_path / "recovery-junit/jobs.xml").exists()
        assert receipt["status"] == "needs_evidence"
        assert receipt["recovery_junit_files"] == ["evidence.xml"]
        return
    jobs = ET.parse(tmp_path / "recovery-junit/jobs.xml").getroot()
    assert [case.get("name") for case in jobs.findall("./testcase")] == ["job-456 (timed_out)", "job-789 (failure)"]
    assert all(error.get("type") == "CIJobError" for error in jobs.findall("./testcase/error"))
    assert jobs.get("errors") == "2" and jobs.get("failures") == "0"
    assert receipt["recovery_junit_files"] == (["jobs.xml"] if log_only else ["evidence.xml", "jobs.xml"])
    assert recovery["complete"]
    reason = "incomplete_log" if log_failure == "truncated" else "not_found_or_inaccessible"
    assert recovery["jobs"] == [
        {"job_id": 456, "status": "investigated", "report": "setup-456.json"},
        {"job_id": 789, "status": "log_unavailable", "log_reason": reason},
    ]
    assert receipt["failed_jobs"][1]["log_reason"] == reason
    report = json.loads((tmp_path / "investigation/setup-456.json").read_text())
    assert report["mode"] == "evidence" and not report["outcome"]["junit_failure"]
    assert any("Install dependencies" in line for line in report["triage"]["found"])
    assert not list((tmp_path / "investigation").glob("*.log"))
    assert receipt["status"] == "partial"
    assert receipt["diagnoses"] == [{"file": "setup-456.json", "job_id": 456}]



def _talkcompress_cli(tmp_path, mode, source, output):
    provider = os.environ.get("TALKCOMPRESS_SOURCE")
    if not provider:
        pytest.skip("Set TALKCOMPRESS_SOURCE to the reviewed provider checkout")
    entry = Path(provider).resolve() / "talkcompress.py"
    args = [sys.executable, "-S", str(entry), "pack-json", "--mode", mode,
            "--input", str(source), "--output", str(output)]
    if mode == "encode":
        args.extend(["--fine-grained", "--require-zlib-saving"])
    result = run_command(Command(args), cwd=tmp_path, timeout=25)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_transport_on_real_collector_output_preserves_original(tmp_path):
    xml = b'<testsuite><testcase classname="suite" name="case[SECRET]"><failure>SECRET</failure></testcase></testsuite>'
    result, summary, _ = run_collection(tmp_path, {"job/report.xml": xml})
    assert result.returncode == 0, result.stderr
    source = tmp_path / "identity/collection.json"
    raw = source.read_bytes()
    packet = tmp_path / "transport-collection.packet.json"
    report = _talkcompress_cli(tmp_path, "encode", source, packet)
    assert report["source_utf8_bytes"] == len(raw)
    assert report["require_zlib_saving"] and report["fine_grained"]
    assert len(report["candidates"]) <= 16
    assert "SECRET" not in json.dumps(report)
    assert source.read_bytes() == raw
    if packet.exists():
        assert report["status"] == "verified_packet" and report["roundtrip_verified"]
        restored = tmp_path / "restored.json"
        _talkcompress_cli(tmp_path, "decode", packet, restored)
        assert restored.read_bytes() == raw
    else:
        assert report["status"] == "no_saving"


def test_transport_can_win_against_zlib_with_bounded_shared_lexemes(tmp_path):
    # Synthetic long-distance repetitions exceed the DEFLATE window.
    # This is a positive codec/transport test, not a production savings rate.
    import random
    import string
    import zlib

    rng = random.Random(42)
    alphabet = string.ascii_letters + string.digits
    def sample(n):
        return "".join(rng.choices(alphabet, k=n))
    term = sample(3200)
    rows = [{"subject": term, "detail": sample(35000)} for _ in range(5)]
    source = tmp_path / "timing.json"
    raw = (json.dumps(rows, ensure_ascii=False, indent=2) + "\r\n").encode()
    source.write_bytes(raw)
    packet = tmp_path / "transport-timing.packet.json"
    report = _talkcompress_cli(tmp_path, "encode", source, packet)
    assert report["status"] == "verified_packet"
    assert report["roundtrip_verified"] is True
    assert report["fine_grained"] and len(report["candidates"]) <= 16
    wire = packet.read_bytes()
    assert len(wire) < len(raw)
    assert len(zlib.compress(wire)) < len(zlib.compress(raw))
    restored = tmp_path / "restored.json"
    _talkcompress_cli(tmp_path, "decode", packet, restored)
    assert restored.read_bytes() == raw
    assert source.read_bytes() == raw

@pytest.mark.parametrize("attempt", ["1", "2"])
def test_declared_transport_exact_members_and_one_archive(tmp_path, monkeypatch, capsys, attempt):
    import hashlib
    import io
    import random
    import types
    import zipfile
    from contextlib import nullcontext

    provider = os.environ.get("TALKCOMPRESS_SOURCE")
    if not provider:
        pytest.skip("Set TALKCOMPRESS_SOURCE to the reviewed provider checkout")
    monkeypatch.syspath_prepend(str(Path(provider).resolve()))
    from talkcompress import unpack_json
    rng = random.Random(42)
    def term(n):
        return "".join(rng.choices("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", k=n))
    repeated = term(3200)
    raw = (json.dumps([{"subject": repeated, "detail": term(35000)} for _ in range(4)],
                      ensure_ascii=False, indent=2) + "\r\n").encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("pptx-web-review/review-manifest.json", raw)
        archive.writestr("small.json", b"{}")
        archive.writestr("same.json", b"{}")
        archive.writestr("other.json", b"[]")
        archive.writestr("invalid.json", b"not json")
    data = stream.getvalue()
    head = "a" * 40
    repo = "myon-bioinformatics/Ironmate"
    calls = []
    fake = types.SimpleNamespace(
        Error=RuntimeError,
        operation=lambda **kwargs: nullcontext(),
        artifacts=lambda *args, **kwargs: {"complete": True, "repository": repo, "run_id": 123,
            "artifacts": [{"name": "marp-openxml-observations", "artifact_id": 4,
                           "head_sha": head, "expired": False, "size_in_bytes": len(data)}]},
    )
    def archive(*args, **kwargs):
        calls.append(args)
        return {"repository": repo, "run_id": 123, "artifact_id": 4,
                "name": "marp-openxml-observations", "head_sha": head,
                "sha256": hashlib.sha256(data).hexdigest(), "data": data}
    fake.artifact_archive = archive
    monkeypatch.setitem(sys.modules, "gh_identity", fake)
    spec = importlib.util.spec_from_file_location("declared_transport_dispatcher", DISPATCHER.resolve())
    dispatcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dispatcher)
    monkeypatch.chdir(tmp_path)
    for key, value in {
        "SOURCE_REPOSITORY": repo, "SOURCE_RUN_ID": "123", "SOURCE_RUN_ATTEMPT": attempt,
        "SOURCE_HEAD_SHA": head, "TRANSPORT_ARTIFACTS": json.dumps([
            "marp-openxml-observations/pptx-web-review/review-manifest.json",
            "marp-openxml-observations/small.json",
            "marp-openxml-observations/invalid.json",
            "marp-openxml-observations/missing.json",
            "marp-openxml-observations/same.json",
            "marp-openxml-observations/other.json"]),
    }.items():
        monkeypatch.setenv(key, value)
    dispatcher.pack_declared_artifacts()
    report = json.loads(capsys.readouterr().out)
    if attempt == "2":
        assert report["reason"] == "artifact_attempt_not_attested"
        assert not calls and not Path("transport-extra").exists()
        return
    assert len(calls) == 1
    rows = report["results"]
    assert rows[0]["status"] == "verified_packet"
    assert rows[0]["source_sha256"] == hashlib.sha256(raw).hexdigest()
    assert unpack_json((Path("transport-extra") / rows[0]["packet"]).read_bytes()) == raw
    assert rows[1]["status"] == "no_saving"
    assert rows[2]["status"] == "invalid_or_unavailable_member"
    assert rows[3]["status"] == "missing_or_duplicate"
    assert rows[4]["search_reused"] and rows[4]["status"] == "no_saving"
    assert rows[4]["member"] == "same.json"
    assert rows[4]["source_sha256"] == rows[1]["source_sha256"]
    assert "elapsed_ms" in rows[4]
    assert "search_reused" not in rows[5]
    assert rows[5]["source_sha256"] != rows[1]["source_sha256"]
    assert len(list(Path("transport-extra").glob("*.packet.json"))) == 1
    assert repeated not in json.dumps(report)


def _zip_bytes(entries):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, content in entries:
            if isinstance(content, tuple):
                info = zipfile.ZipInfo(name)
                info.external_attr = content[0]
                archive.writestr(info, content[1])
            else:
                archive.writestr(name, content)
    return buf.getvalue()


def test_download_artifact_fetches_exact_id_and_extracts_bounded(tmp_path, monkeypatch):
    from contextlib import nullcontext
    import types

    data = _zip_bytes([
        ("pytest-3.15.xml", b'<testsuite tests="1"><testcase classname="t" name="a"/></testsuite>'),
        ("producer-receipt.json", b'{"schema":"ci-producer-receipt/1"}'),
    ])
    repo = "myon-bioinformatics/FluidFullSpeedSimulation"
    seen = []
    fake = types.SimpleNamespace(
        Error=type("Err", (RuntimeError,), {"__init__": lambda self, code: (RuntimeError.__init__(self, code), setattr(self, "code", code)) and None}),
        operation=lambda **kwargs: nullcontext(),
        artifact_archive=lambda r, run_id, artifact_id, **kwargs: (
            seen.append((r, run_id, artifact_id, kwargs.get("transport"))) or {
                "repository": r, "run_id": run_id, "artifact_id": artifact_id,
                "name": "junit-py3.15", "sha256": hashlib.sha256(data).hexdigest(), "data": data,
            }
        ),
    )
    monkeypatch.setitem(sys.modules, "gh_identity", fake)
    spec = importlib.util.spec_from_file_location("exact_download_dispatcher", DISPATCHER.resolve())
    dispatcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dispatcher)
    monkeypatch.chdir(tmp_path)
    for key, value in {
        "SOURCE_REPOSITORY": repo, "SOURCE_RUN_ID": "51302282691",
        "SELECTED_ARTIFACT_ID": "17648854625", "SINGLE_ARTIFACT": "junit-py3.15",
    }.items():
        monkeypatch.setenv(key, value)
    # A duplicate old name may have been extracted by the normal matrix download.
    old = tmp_path / "reports/junit-py3.15/old.xml"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"<testsuite><error/></testsuite>")
    unchanged = tmp_path / "reports/junit-other/pytest.xml"
    unchanged.parent.mkdir(parents=True)
    unchanged.write_bytes(b"<testsuite/>")
    dispatcher.download_artifact()
    assert not old.exists() and unchanged.read_bytes() == b"<testsuite/>"
    assert seen == [(repo, 51302282691, 17648854625, "urllib")]
    assert (tmp_path / "reports/junit-py3.15/pytest-3.15.xml").read_bytes().startswith(b"<testsuite")
    assert (tmp_path / "reports/junit-py3.15/producer-receipt.json").is_file()


@pytest.mark.parametrize("case,override,entries", [
    ("name_mismatch", {"name": "other-artifact"}, [("a.xml", b"<testsuite/>")]),
    ("run_mismatch", {"run_id": 999}, [("a.xml", b"<testsuite/>")]),
    ("sha_mismatch", {"sha256": "0" * 64}, [("a.xml", b"<testsuite/>")]),
    ("zip_slip", {}, [("../escape.xml", b"<testsuite/>")]),
    ("symlink", {}, [("link.xml", (0o120777 << 16, b"target"))]),
    ("provider_error", "error", []),
])
def test_download_artifact_rejects_bad_identity_and_archives_without_leaking_files(
    tmp_path, monkeypatch, case, override, entries
):
    from contextlib import nullcontext
    import types

    data = _zip_bytes(entries) if entries else b""
    repo = "myon-bioinformatics/FluidFullSpeedSimulation"
    class FakeErr(RuntimeError):
        def __init__(self, code):
            super().__init__(code)
            self.code = code

    def fetch(r, run_id, artifact_id, **kwargs):
        if override == "error":
            raise FakeErr("artifact_digest_mismatch")
        receipt = {
            "repository": r, "run_id": run_id, "artifact_id": artifact_id,
            "name": "junit-py3.15", "sha256": hashlib.sha256(data).hexdigest(), "data": data,
        }
        receipt.update(override)
        return receipt

    fake = types.SimpleNamespace(Error=FakeErr, operation=lambda **kwargs: nullcontext(), artifact_archive=fetch)
    monkeypatch.setitem(sys.modules, "gh_identity", fake)
    spec = importlib.util.spec_from_file_location("exact_download_neg_" + case, DISPATCHER.resolve())
    dispatcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dispatcher)
    monkeypatch.chdir(tmp_path)
    for key, value in {
        "SOURCE_REPOSITORY": repo, "SOURCE_RUN_ID": "51302282691",
        "SELECTED_ARTIFACT_ID": "17648854625", "SINGLE_ARTIFACT": "junit-py3.15",
    }.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit):
        dispatcher.download_artifact()
    assert not (tmp_path / "reports/junit-py3.15").exists()
    assert not (tmp_path / "reports/escape.xml").exists()

