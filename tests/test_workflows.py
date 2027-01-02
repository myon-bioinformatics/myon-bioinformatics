"""Workflow contracts: actionlint, change detection, stdlib runtime lanes, uv pytest jobs, parent-pin parsing, Claude setup, action locks, CI dependencies."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml

import fleet_check
from tests.parent_pin_workflow_cli import cli_excludes_from_shell_run

ROOT = Path(__file__).resolve().parents[1]


# ═══ · actionlint native ═════════════════════════════════════════════════════════════════════════════════
# Contract for Docker-free, checksum-pinned reusable actionlint.

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-actionlint.yml"
VERSION = "2.7.1"
DIGEST = "4aea8bb6a67b0a08820d6990a9abcede410ceff0b357d51ae6c854840a53fdbb"


def test_native_actionlint_is_pinned_and_fails_closed():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["actionlint"]["steps"]
    adapter = next(s for s in steps if s.get("name") == "Checkout workflow adapter at the calling workflow revision")
    assert adapter["with"]["repository"] == "${{ job.workflow_repository }}"
    assert adapter["with"]["ref"] == "${{ job.workflow_sha }}"
    assert adapter["with"]["persist-credentials"] is False
    assert "/vendor/cli_args.py" in adapter["with"]["sparse-checkout"]
    assert "/tools/repo_cli.py" in adapter["with"]["sparse-checkout"].splitlines()
    fetch = next(s for s in steps if s.get("name") == "Download pinned native actionlint archive")
    step = next(s for s in steps if s.get("name") == "Validate changed workflow syntax")
    assert step["if"] == fetch["if"] == "steps.files.outputs.count != '0'"
    assert "curl --fail --location --silent --show-error --retry 3" in fetch["run"]
    assert f"https://github.com/jdx/jactionlint/releases/download/v{VERSION}/jactionlint_{VERSION}_linux_amd64.tar.gz" in fetch["run"]
    assert "python3 -S -P .rfp-deps/parent/scripts/ci_actionlint.py native-syntax" in step["run"]
    assert f"--sha256 {DIGEST}" in step["run"]
    assert "runner.temp" in step["run"] and "runner.temp" in fetch["run"]
    assert steps.index(fetch) < steps.index(step)
    assert "docker run" not in step["run"]


def test_actionlint_adapter_loads_only_its_reviewed_cli_args(tmp_path):
    from scripts import ci_actionlint
    from repo_cli import load_cli_args
    assert ci_actionlint._cli is load_cli_args()
    assert Path(ci_actionlint._cli.__file__).resolve() == ROOT / "vendor/cli_args.py"
    assert ci_actionlint.Command is ci_actionlint._cli.Command
    # Exercise the real adapter from a caller directory with a conflicting vendor package.
    wrong = tmp_path / "vendor"
    wrong.mkdir()
    (wrong / "__init__.py").write_text("raise AssertionError('ambient vendor imported')\\n")
    (wrong / "cli_args.py").write_text("raise AssertionError('ambient cli_args imported')\\n")
    (tmp_path / "repo_cli.py").write_text("raise AssertionError('ambient repo_cli imported')\n")
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    result = subprocess.run([sys.executable, "-S", "-P", str(ROOT / "scripts/ci_actionlint.py"), "--help"],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "native-syntax" in result.stdout


def test_native_actionlint_reuses_verifier_before_running(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import ci_actionlint
    write(tmp_path, ".github/workflows/ci.yml")
    paths = tmp_path / "paths"
    paths.write_text(".github/workflows/ci.yml\n")
    archive = tmp_path / "jactionlint.tar.gz"
    archive.write_bytes(b"reviewed archive")
    events = []
    def verify(payload, digest, label):
        events.append("verify")
        assert payload == archive.read_bytes() and digest == DIGEST and label == archive.name
    def extract(payload, name):
        assert events == ["verify"]
        events.append("extract")
        return b"binary"
    def run(command, **kwargs):
        events.append("execute")
        assert Path(command.argv[0]).read_bytes() == b"binary"
        assert Path(command.argv[0]).name == "jactionlint"
        assert command.argv[1:] == ("--profile", "correctness", "--color", ".github/workflows/ci.yml")
        assert kwargs["cwd"] == tmp_path and kwargs["timeout"] == 120
        return SimpleNamespace(stdout="", stderr="", timed_out=False, output_limited=False, returncode=9)
    monkeypatch.setattr(ci_actionlint, "run_command", run)
    provider = SimpleNamespace(verify_bytes=verify, extract_actionlint=extract)
    assert ci_actionlint.native_syntax(tmp_path, paths, archive, DIGEST, provider) == 9
    assert events == ["verify", "extract", "execute"]
    events.clear()
    provider.verify_bytes = Mock(side_effect=ValueError("checksum mismatch"))
    with pytest.raises(ValueError, match="checksum mismatch"):
        ci_actionlint.native_syntax(tmp_path, paths, archive, DIGEST, provider)
    assert events == []


def test_collector_checkouts_are_serial_and_dispatcher_is_available_before_providers():
    workflow = ROOT / ".github/workflows/reusable-junit-identity.yml"
    data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    steps = data["jobs"]["collect"]["steps"]
    # Separate paths do not isolate runner event context. The hosted collector
    # failed when multiple checkout actions parsed that context concurrently.
    assert not any(
        member.get("uses", "").startswith("actions/checkout@")
        for step in steps for member in step.get("parallel", [])
    )
    assert not any(
        step.get("background")
        for step in steps if step.get("uses", "").startswith("actions/checkout@")
    )
    checkouts = [
        step for step in steps
        if step.get("with", {}).get("path") in {
            "shared-collector", "shared-xprobe", "shared-ironmate",
        }
    ]
    assert [step["with"]["path"] for step in checkouts] == [
        "shared-collector", "shared-xprobe", "shared-ironmate",
    ]
    assert [steps.index(step) for step in checkouts] == list(
        range(steps.index(checkouts[0]), steps.index(checkouts[0]) + 3)
    )
    for step in checkouts:
        assert step["uses"] == "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
        assert step["with"]["persist-credentials"] is False
        assert len(Path(step["with"]["path"]).parts) == 1
        assert not {"env", "run", "background", "continue-on-error"} & step.keys()
        if step["with"]["path"] == "shared-collector":
            assert "if" not in step
            assert step["with"]["repository"] == "${{ job.workflow_repository }}"
            assert step["with"]["ref"] == "${{ job.workflow_sha }}"
        else:
            assert step["if"] == "${{ !inputs.log-only }}"
    runtime = next(step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert steps.index(runtime) < steps.index(checkouts[0])
    for step_id in ("layout", "import_reports"):
        consumer = next(step for step in steps if step.get("id") == step_id)
        assert steps.index(checkouts[-1]) < steps.index(consumer)
    importer = next(step for step in steps if step.get("id") == "import_reports")
    assert importer["if"] == "${{ !inputs.log-only && always() }}"


def test_reusable_actionlint_delegates_rfp_to_reviewed_nagoyaction():
    data = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert data["on"]["workflow_call"]["inputs"]["enforce-rfp"]["default"] == "false"
    steps = data["jobs"]["actionlint"]["steps"]
    nagoya = next(s for s in steps if s.get("name") == "Checkout reviewed NagoyAction RFP checker")
    xprobe = next(s for s in steps if s.get("name") == "Checkout reviewed xprobe YAML reader")
    assert nagoya["with"]["repository"] == "myon-bioinformatics/NagoyAction"
    assert nagoya["with"]["ref"] == "1a0ea07820890a2c0d22f549ca3b4cb39760bde4"
    assert xprobe["with"]["repository"] == "myon-bioinformatics/xprobe"
    assert xprobe["with"]["ref"] == "main"
    assert nagoya["with"]["persist-credentials"] == xprobe["with"]["persist-credentials"] == "false"
    assert nagoya["with"]["sparse-checkout"] == "/nagoyaction.py"
    step = next(s for s in steps if s.get("id") == "rfp")
    assert step["if"] == "steps.files.outputs.count != '0'"
    assert step["continue-on-error"] == "${{ !inputs.enforce-rfp }}"
    assert "python -S .rfp-deps/nagoyaction/nagoyaction.py actionlint --rfp" in step["run"]
    assert "--xprobe-source .rfp-deps/xprobe/xprobe.py" in step["run"]
    assert '--paths-file "${{ runner.temp }}/actionlint-files"' in step["run"]
    assert "--rfp-report .rfp-deps/parent/rfp-findings.json" in step["run"]
    assert "NODE_PATH" in step["env"]
    report = next(s for s in steps if s.get("name") == "Report RFP migration finding")
    assert "steps.rfp.outcome == 'failure'" in report["if"]
    assert "Not enforced yet" in report["run"]
    assert data["permissions"] == {"contents": "read"}



def test_reusable_actionlint_only_transports_real_failure_evidence():
    data = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    steps = data["jobs"]["actionlint"]["steps"]
    by_name = {step.get("name"): step for step in steps}
    raw = by_name["Preserve original RFP findings"]
    fetch = by_name["Checkout pinned TalkCompress transport"]
    pack = by_name["Pack optional verified RFP findings"]
    upload = by_name["Preserve optional verified RFP transport"]
    rfp = next(step for step in steps if step.get("id") == "rfp")
    assert steps.index(rfp) < steps.index(raw) < steps.index(fetch) < steps.index(pack) < steps.index(upload)
    assert "steps.rfp.outcome == 'failure'" in raw["if"]
    assert "hashFiles('.rfp-deps/parent/rfp-findings.json') != ''" in raw["if"]
    assert raw["with"]["path"] == ".rfp-deps/parent/rfp-findings.json"
    assert raw["with"]["name"] == "rfp-findings-${{ job.check_run_id }}-${{ github.run_attempt }}"
    assert "steps.findings.outcome == 'success'" in fetch["if"]
    assert fetch["with"]["repository"] == "myon-bioinformatics/TalkCompress"
    assert fetch["with"]["ref"] == "main"
    assert fetch["with"]["sparse-checkout"].splitlines() == [
        "talkcompress.py", "RulePeerCodec/snapshot_delta.py",
        "RulePeerCodec/json_lexicon.py", "RulePeerCodec/json_packet.py"]
    assert "steps.talkcompress.outcome == 'success'" in pack["if"]
    assert "talkcompress.py pack-json --mode encode" in pack["run"]
    assert "--input .rfp-deps/parent/rfp-findings.json" in pack["run"]
    assert "--require-zlib-saving" in pack["run"] and "--fine-grained" in pack["run"]
    assert "steps.pack.outcome == 'success'" in upload["if"]
    assert "hashFiles('.rfp-deps/parent/rfp-findings.packet.json') != ''" in upload["if"]
    assert upload["with"]["name"] == "rfp-findings-transport-${{ job.check_run_id }}-${{ github.run_attempt }}"
    assert raw["with"]["include-hidden-files"] == upload["with"]["include-hidden-files"] == "true"
    for step in (raw, fetch, pack, upload):
        assert "!cancelled()" in step["if"]
        assert step["continue-on-error"] == "true"
        assert step["timeout-minutes"] == "1"
    assert rfp["continue-on-error"] == "${{ !inputs.enforce-rfp }}"
    assert data["permissions"] == {"contents": "read"}


# ═══ · actionlint selection ══════════════════════════════════════════════════════════════════════════════
# Execute the reusable workflow's Python adapter against real Git histories.

def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def write(root, name, text='name: sample\non: push\njobs: {}\n'):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def commit(root):
    git(root, 'add', '.')
    git(root, 'commit', '-qm', 'fixture')
    return git(root, 'rev-parse', 'HEAD')


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    git(root, 'init', '-q')
    git(root, 'config', 'user.name', 'Test')
    git(root, 'config', 'user.email', 'test@example.invalid')
    write(root, '.github/workflows/existing.yml')
    commit(root)
    return root


def select(root, tmp_path, **event):
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    step = next(s for s in workflow['jobs']['actionlint']['steps']
                if s.get('id') == 'files')
    selected = tmp_path / 'selected'
    output = tmp_path / 'output'
    assert "ci_actionlint.py select" in step["run"]
    env = dict(os.environ, EXPLICIT_PATHS='', EVENT_NAME='push', PR_BASE_SHA='',
               PR_HEAD_SHA='', PUSH_BEFORE_SHA='', PUSH_HEAD_SHA=git(root, 'rev-parse', 'HEAD'),
               GITHUB_OUTPUT=str(output), PYTHONPATH=str(ROOT))
    env.update(event)
    result = subprocess.run([sys.executable, "-S", "-P", str(ROOT / "scripts/ci_actionlint.py"),
                             "select", "--root", str(root), "--paths-file", str(selected)],
                            cwd=root, env=env, text=True, capture_output=True, timeout=30)
    files = selected.read_text().splitlines() if selected.exists() else []
    return result, files, output.read_text() if output.exists() else ''


def test_unavailable_before_lints_all_workflows_in_rewritten_checkout(repo, tmp_path):
    old = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'checkout', '--orphan', 'rewritten')
    # A workflow introduced before the tip must not be lost by a head-only diff.
    write(repo, '.github/workflows/earlier.yaml')
    commit(repo)
    write(repo, 'README.md', 'latest commit only changes docs\n')
    commit(repo)
    checkout = tmp_path / 'checkout'
    subprocess.run(['git', 'clone', '-q', '--depth=1', '--branch=rewritten',
                    repo.as_uri(), str(checkout)], check=True)
    assert subprocess.run(['git', '-C', str(checkout), 'cat-file', '-e', old],
                          capture_output=True).returncode != 0
    write(checkout, '.github/workflows/untracked.yml')
    result, files, output = select(checkout, tmp_path, PUSH_BEFORE_SHA=old)
    assert result.returncode == 0, result.stderr
    assert files == ['.github/workflows/earlier.yaml', '.github/workflows/existing.yml']
    assert 'count=2' in output
    assert '::warning::Push diff base is unavailable' in result.stdout


def test_available_before_docs_only_selects_nothing(repo, tmp_path):
    before = git(repo, 'rev-parse', 'HEAD')
    write(repo, 'README.md', 'docs\n')
    commit(repo)
    result, files, output = select(repo, tmp_path, PUSH_BEFORE_SHA=before)
    assert result.returncode == 0, result.stderr
    assert files == [] and 'count=0' in output
    assert '::warning::' not in result.stdout


@pytest.mark.parametrize('event', ['push', 'pull_request'])
def test_normal_diff_selects_changed_existing_files_and_skips_deletions(repo, tmp_path, event):
    before = git(repo, 'rev-parse', 'HEAD')
    (repo / '.github/workflows/existing.yml').unlink()
    write(repo, '.github/workflows/new.yaml')
    head = commit(repo)
    result, files, output = select(repo, tmp_path, EVENT_NAME=event,
                                  PUSH_BEFORE_SHA=before, PR_BASE_SHA=before, PR_HEAD_SHA=head)
    assert result.returncode == 0, result.stderr
    assert files == ['.github/workflows/new.yaml'] and 'count=1' in output


def test_new_ref_retains_root_commit_detection(repo, tmp_path):
    result, files, output = select(repo, tmp_path, PUSH_BEFORE_SHA='0' * 40)
    assert result.returncode == 0, result.stderr
    assert files == ['.github/workflows/existing.yml'] and 'count=1' in output


def test_missing_head_is_not_silently_accepted(repo, tmp_path):
    result, _, output = select(repo, tmp_path, PUSH_BEFORE_SHA='1' * 40, PUSH_HEAD_SHA='2' * 40)
    assert result.returncode != 0
    assert 'count=' not in output


def test_explicit_paths_keep_precedence(repo, tmp_path):
    result, files, output = select(repo, tmp_path, EVENT_NAME='workflow_dispatch',
                                  EXPLICIT_PATHS='.github/workflows/existing.yml missing.yml')
    assert result.returncode == 0, result.stderr
    assert files == ['.github/workflows/existing.yml'] and 'count=1' in output


def test_scheduled_workflow_inspects_tracked_files(repo, tmp_path):
    write(repo, ".github/workflows/untracked.yml")
    result, files, output = select(repo, tmp_path, EVENT_NAME="schedule")
    assert result.returncode == 0, result.stderr
    assert files == [".github/workflows/existing.yml"] and "count=1" in output


def test_synchronized_actionlint_workflow_contract():
    data = yaml.load(WORKFLOW.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    inputs = data["on"]["workflow_call"]["inputs"]
    assert inputs["require-synchronized-checkout"]["default"] == "false"
    steps = data["jobs"]["actionlint"]["steps"]
    assert steps[0]["with"]["ref"] == "${{ inputs.checkout-commit-sha }}"
    env = next(step["env"] for step in steps if step.get("id") == "files")
    assert env["REQUIRE_SYNCHRONIZED_CHECKOUT"] == "${{ inputs.require-synchronized-checkout }}"
    assert env["CHECKOUT_COMMIT_SHA"] == "${{ inputs.checkout-commit-sha }}"
    assert env["CHECKOUT_TREE_SHA"] == "${{ inputs.checkout-tree-sha }}"


@pytest.mark.parametrize("case", ["valid", "missing", "missing-tree", "missing-commit",
                                  "wrong-tree", "same-tree-wrong-commit", "wrong-event"])
def test_synchronized_actionlint_selection(repo, tmp_path, case):
    head = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    env = dict(EVENT_NAME="schedule", REQUIRE_SYNCHRONIZED_CHECKOUT="true",
               CHECKOUT_COMMIT_SHA=head, CHECKOUT_TREE_SHA=tree)
    if case == "missing":
        env.update(CHECKOUT_COMMIT_SHA="", CHECKOUT_TREE_SHA="")
    elif case == "missing-tree":
        env["CHECKOUT_TREE_SHA"] = ""
    elif case == "missing-commit":
        env["CHECKOUT_COMMIT_SHA"] = ""
    elif case == "wrong-tree":
        env["CHECKOUT_TREE_SHA"] = "1" * 40
    elif case == "same-tree-wrong-commit":
        git(repo, "commit", "--allow-empty", "-qm", "same tree")
        assert git(repo, "rev-parse", "HEAD^{tree}") == tree
    elif case == "wrong-event":
        env["EVENT_NAME"] = "push"
    result, files, output = select(repo, tmp_path, **env)
    if case == "valid":
        assert result.returncode == 0, result.stderr
        assert files == [".github/workflows/existing.yml"] and "count=1" in output
    else:
        assert result.returncode != 0 and "count=" not in output


# ═══ · change detection rollout ══════════════════════════════════════════════════════════════════════════
# Execute the actual reusable classifier with controlled Git diff output.

def classifier_script():
    doc = yaml.safe_load((ROOT / '.github/workflows/reusable-change-detection.yml').read_text())
    step = doc['jobs']['changes']['steps'][1]
    assert step['uses'] == 'myon-bioinformatics/myon-bioinformatics/.github/actions/classify-changes@main'
    action = yaml.safe_load((ROOT / '.github/actions/classify-changes/action.yml').read_text())
    return action['runs']['steps'][0]['run']


def classify(tmp_path, files, *, event='pull_request', forced='', fail=False, missing_base=False,
            push_forced=False, push_before_sha=None, suite_paths='', fail_suite_diff=False,
            broken_interpreter=False, product_paths='', action_path=None):
    paths = tmp_path / 'paths'
    paths.write_bytes(b''.join(p.encode() + b'\0' for p in files))
    git = tmp_path / 'git'
    git.write_text(
        '#!/bin/bash\n'
        'set -euo pipefail\n'
        'if [[ "$1" == "cat-file" && "$2" == "-e" ]]; then\n'
        '  [[ "${FAKE_MISSING_BASE:-}" == "1" ]] && exit 1\n'
        '  exit 0\n'
        'fi\n'
        'if [[ "$1" == "fetch" ]]; then exit 0; fi\n'
        'if [[ "$1" == "diff" ]]; then\n'
        '  [[ "${FAKE_DIFF_FAIL:-}" == "1" ]] && exit 128\n'
        '  [[ "${FAKE_SUITE_DIFF_FAIL:-}" == "1" && " $* " == *" --merge-base "* ]] && exit 128\n'
        '  cat "$FAKE_PATHS"\n'
        '  exit 0\n'
        'fi\n'
        'exit 0\n'
    )
    git.chmod(0o755)
    if broken_interpreter:
        python = tmp_path / 'python3'
        python.write_text('#!/bin/bash\nexit 1\n')
        python.chmod(0o755)
    out = tmp_path / 'output'
    before = push_before_sha if push_before_sha is not None else 'a' * 40
    env = dict(os.environ, PATH=str(tmp_path) + ':' + os.environ['PATH'],
               FAKE_PATHS=str(paths), GITHUB_OUTPUT=str(out), RUNNER_TEMP=str(tmp_path),
               ACTION_PATH=str(action_path or ROOT / '.github/actions/classify-changes'), SUITE_PATHS=suite_paths,
               PRODUCT_PATHS=product_paths,
               EVENT_NAME=event, PR_BASE_SHA='a'*40, PR_HEAD_SHA='b'*40,
               PUSH_BEFORE_SHA=before, PUSH_HEAD_SHA='b'*40, FORCE_HEAVY_PATHS=forced,
               PUSH_FORCED='true' if push_forced else 'false',
               FAKE_MISSING_BASE='1' if missing_base else '0',
               FAKE_DIFF_FAIL='1' if fail else '0',
               FAKE_SUITE_DIFF_FAIL='1' if fail_suite_diff else '0')
    result = subprocess.run(['bash', '-c', classifier_script()], env=env, capture_output=True)
    values = dict(line.split('=', 1) for line in out.read_text().splitlines()) if out.exists() else {}
    return result, values


@pytest.mark.parametrize('files,product,docs,workflow', [
    (['docs/guide.md'], False, True, False),
    (['templates/parent-pr.ref.json'], False, False, False),
    (['.github/workflows/vendor-child-ci.yml'], False, False, True),
    (['templates/parent-pr.ref.json', '.github/workflows/vendor-child-ci.yml', 'README.md'], False, False, True),
    (['vendor/tool.py'], True, False, False),
    (['vendor.lock.json'], True, False, False),
    (['requirements.txt'], True, False, False),
    (['pyproject.toml'], True, False, False),
    (['tool.py'], True, False, False),
    (['.github/workflows/ci.yml'], True, False, True),
    (['templates/parent-pr.ref.json', 'vendor/tool.py'], True, False, False),
    (['unknown.json'], True, False, False),
    (['docs/looks-safe.md\nunsafe.py'], True, False, False),
    ([], True, False, False),
])
def test_exact_rollout_paths_and_outputs(tmp_path, files, product, docs, workflow):
    result, values = classify(tmp_path, files)
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == str(product).lower()
    assert values['docs_only'] == str(docs).lower()
    assert values['workflow_changed'] == str(workflow).lower()
    assert values['run_all'] == 'true'


@pytest.mark.parametrize('event', ['pull_request', 'push'])
@pytest.mark.parametrize('files,product,lint', [
    (['.github/workflows/pages.yml'], False, True),
    (['.github/workflows/ci.yml'], True, True),
    (['docs/evidence/sample.pptx'], True, False),
    (['ironlib/sub/file.py'], True, False),
    (['tests/readme.md'], True, False),
    (['docs/nested.py'], False, False),
    (['ironmate.py'], True, False),
    (['.github/workflows/pages.yml', 'ironmate.py'], True, True),
    ([], True, True),
])
def test_explicit_product_scope_preserves_lint_and_root_paths(tmp_path, event, files, product, lint):
    paths = '*.py ironlib/* tests/* .github/workflows/ci.yml docs/evidence/sample.pptx'
    result, values = classify(tmp_path, files, event=event, product_paths=paths,
                              suite_paths='{"unit":["ironlib/"]}')
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == str(product).lower()
    assert values['workflow_changed'] == str(lint).lower()


@pytest.mark.parametrize('options', [
    {'forced': 'docs'}, {'fail': True}, {'missing_base': True},
    {'event': 'push', 'push_forced': True},
])
def test_explicit_product_scope_fails_open_or_respects_forced_paths(tmp_path, options):
    result, values = classify(tmp_path, ['docs/nested.py'], product_paths='*.py', **options)
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == 'true'


def test_force_override_and_manual_keep_product_tests(tmp_path):
    result, values = classify(tmp_path, ['templates/parent-pr.ref.json'], forced='templates')
    assert result.returncode == 0 and values['product_changed'] == 'true'
    result, values = classify(tmp_path, [], event='workflow_dispatch')
    assert result.returncode == 0
    assert values['product_changed'] == 'true'
    assert values['workflow_changed'] == 'true'


def test_all_zero_push_before_fails_open_with_workflow_lint(tmp_path):
    result, values = classify(
        tmp_path, [], event='push', push_before_sha='0' * 40,
    )
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == 'true'
    assert values['workflow_changed'] == 'true'


def test_diff_failure_cannot_claim_product_skip(tmp_path):
    result, values = classify(tmp_path, [], fail=True)
    assert result.returncode != 0
    assert values.get('product_changed') != 'false'


@pytest.mark.parametrize('files,mapping,expected,reason', [
    (['tests/check.py', 'lib/ü with space.py'], '{"smoke":["tests/check.py"],"unit":["lib/"]}',
     ['smoke', 'unit'], 'matched'),
    (['lib/check.py'], '{"unit":["lib/"],"smoke":["lib/check.py"]}', ['smoke', 'unit'], 'matched'),
    (['library/check.py'], '{"unit":["lib/"]}', [], 'unmapped_path'),
    (['lib/check.py', 'ci/shared.yml'], '{"unit":["lib/"]}', [], 'unmapped_path'),
    (['lib/odd\nname.py'], '{"unit":["lib/"]}', [], 'unreliable_diff'),
    ([], '{"unit":["lib/"]}', [], 'no_paths'),
    (['lib/check.py'], '{"unit":["../lib/"]}', [], 'invalid_mapping'),
    (['lib/check.py'], '{"unit":["other/"],"unit":["lib/"]}', [], 'invalid_mapping'),
    (['lib/check.py'], 'not JSON', [], 'invalid_mapping'),
])
def test_opt_in_suite_selection(tmp_path, files, mapping, expected, reason):
    result, values = classify(tmp_path, files, suite_paths=mapping)
    assert result.returncode == 0, result.stderr
    assert json.loads(values['selected_suites']) == expected
    assert values['run_all'] == str(not expected).lower()
    assert values['suite_selection_reason'] == reason
    assert not list(tmp_path.glob('changed-paths.*'))


def test_suite_selection_uses_relocated_action_provider_and_fails_open(tmp_path, monkeypatch):
    # Simulate GitHub's downloaded action in a different repository, with no
    # implicit imports from the caller and only the two declared source files.
    downloaded = tmp_path / 'downloaded-parent'
    action_path = downloaded / '.github/actions/classify-changes'
    action_path.mkdir(parents=True)
    selector = ROOT / '.github/actions/classify-changes/classify.py'
    (action_path / selector.name).write_bytes(selector.read_bytes())
    provider = downloaded / 'vendor/pythdragoras_conditions.py'
    provider.parent.mkdir()
    original = ROOT / 'vendor/pythdragoras_conditions.py'
    provider.write_bytes(original.read_bytes())
    caller = tmp_path / 'caller'
    (caller / 'vendor').mkdir(parents=True)
    (caller / 'vendor/pythdragoras_conditions.py').write_text(
        "raise AssertionError('caller provider must not be imported')\n")
    monkeypatch.chdir(caller)
    monkeypatch.setenv('PYTHONPATH', str(caller))
    lock = json.loads((ROOT / 'vendor.lock.json').read_text())
    entries = [row for row in lock['files']
               if row['repository'] == 'myon-bioinformatics/PythDRagoras']
    assert len(entries) == 2 and {row['ref'] for row in entries} == {'main'}
    assert len({row['commit'] for row in entries}) == 1

    for name, files, expected, reason in (
        ('covered', ['lib/a.py', 'lib/b.py'], ['unit'], 'matched'),
        ('partial', ['lib/a.py', 'outside.py'], [], 'unmapped_path'),
        ('empty', [], [], 'no_paths'),
    ):
        case = tmp_path / name
        case.mkdir()
        result, values = classify(case, files, suite_paths='{"unit":["lib/"]}',
                                  action_path=action_path)
        assert result.returncode == 0, result.stderr
        assert json.loads(values['selected_suites']) == expected
        assert values['run_all'] == str(not expected).lower()
        assert values['suite_selection_reason'] == reason

    # A predicate that cannot establish coverage must not enable a narrow suite.
    # The isolated provider copy is deliberately changed; original bytes stay intact.
    provider.write_text("def compare_condition(facts, condition): return None\n")
    case = tmp_path / 'unknown-predicate'
    case.mkdir()
    result, values = classify(case, ['lib/a.py'], suite_paths='{"unit":["lib/"]}',
                              action_path=action_path)
    assert result.returncode == 0, result.stderr
    assert values['run_all'] == 'true' and values['selected_suites'] == '[]'
    assert values['suite_selection_reason'] == 'unmapped_path'

    # An unavailable evaluator cannot turn an incomplete campaign into a skip.
    provider.unlink()
    case = tmp_path / 'missing-provider'
    case.mkdir()
    result, values = classify(case, ['lib/a.py'], suite_paths='{"unit":["lib/"]}',
                              action_path=action_path)
    assert result.returncode == 0, result.stderr
    assert values['run_all'] == 'true' and values['selected_suites'] == '[]'
    assert values['suite_selection_reason'] == 'unreliable_diff'


@pytest.mark.parametrize('options,reason', [
    ({'event': 'push'}, 'not_pull_request'),
    ({'missing_base': True}, 'unreliable_diff'),
    ({'fail': True}, 'unreliable_diff'),
    ({'fail_suite_diff': True}, 'unreliable_diff'),
    ({'forced': 'lib'}, 'forced_path'),
    ({'forced': 'lib/'}, 'forced_path'),
])
def test_suite_selection_runs_full_suite_when_diff_unreliable(tmp_path, options, reason):
    result, values = classify(tmp_path, ['lib/check.py'], suite_paths='{"unit":["lib/"]}', **options)
    assert result.returncode == 0, result.stderr
    assert values['selected_suites'] == '[]'
    assert values['run_all'] == 'true'
    assert values['suite_selection_reason'] == reason


@pytest.mark.parametrize('mapping,count,selected,reason', [
    ('{"source":["before/"],"docs":["docs/"]}', '2', ['docs', 'source'], 'matched'),
    ('', '3', [], 'no_mapping'),
])
def test_classification_counts_source_renamed_to_docs(repo, tmp_path, mapping, count, selected, reason):
    write(repo, 'before/check.py')
    base = commit(repo)
    git(repo, 'checkout', '-qb', 'feature')
    (repo / 'docs').mkdir()
    git(repo, 'mv', 'before/check.py', 'docs/check.md')
    head = commit(repo)
    git(repo, 'checkout', '-qb', 'updated-base', base)
    write(repo, 'unrelated.txt')
    updated_base = commit(repo)
    out = tmp_path / 'suite-output'
    env = dict(os.environ, GITHUB_OUTPUT=str(out), RUNNER_TEMP=str(tmp_path),
               ACTION_PATH=str(ROOT / '.github/actions/classify-changes'),
               SUITE_PATHS=mapping, FORCE_HEAVY_PATHS='',
               EVENT_NAME='pull_request', PR_BASE_SHA=updated_base, PR_HEAD_SHA=head)
    result = subprocess.run(['bash', '-c', classifier_script()], cwd=repo, env=env, capture_output=True)
    assert result.returncode == 0, result.stderr
    values = dict(line.split('=', 1) for line in out.read_text().splitlines())
    assert values['docs_only'] == 'false'
    assert values['product_changed'] == 'true'
    assert values['changed_count'] == count
    assert json.loads(values['selected_suites']) == selected
    assert values['run_all'] == str(not selected).lower()
    assert values['suite_selection_reason'] == reason


def test_missing_push_base_fails_open_with_workflow_lint(tmp_path):
    result, values = classify(tmp_path, [], event='push', missing_base=True)
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == 'true'
    assert values['workflow_changed'] == 'true'


def test_forced_push_fails_open_with_workflow_lint(tmp_path):
    result, values = classify(tmp_path, ['docs/guide.md'], event='push', push_forced=True)
    assert result.returncode == 0, result.stderr
    assert values['product_changed'] == 'true'
    assert values['workflow_changed'] == 'true'


# ═══ · reusable stdlib runtime ═══════════════════════════════════════════════════════════════════════════
# reusable-stdlib-runtime.yml: input contract and the command runner step.

REUSABLE_STDLIB_RUNTIME_WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-stdlib-runtime.yml"


def _load():
    doc = yaml.safe_load(REUSABLE_STDLIB_RUNTIME_WORKFLOW.read_text(encoding="utf-8"))
    return doc[True]["workflow_call"]["inputs"], doc["jobs"]["runtime"]


def test_inputs_and_matrix_come_from_the_caller():
    inputs, job = _load()
    assert inputs["commands"]["required"] is True
    assert inputs["python-versions"]["default"] == '["3.12","3.13","3.14"]'
    assert inputs["extra-runners"]["default"] == "[]"
    matrix = job["strategy"]["matrix"]
    assert matrix["python"] == "${{ fromJSON(inputs.python-versions) }}"
    assert matrix["include"] == "${{ fromJSON(inputs.extra-runners) }}"
    assert job["runs-on"] == "${{ matrix.os }}"


def test_commands_reach_the_shell_through_env_not_template_text():
    _, job = _load()
    step = job["steps"][-1]
    assert step["env"] == {"COMMANDS": "${{ inputs.commands }}"}
    assert "inputs." not in step["run"]


def _run(commands):
    _, job = _load()
    run = job["steps"][-1]["run"]
    return subprocess.run(
        ["bash", "-c", run], env={"COMMANDS": commands, "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=False,
    )


def test_commands_run_in_order():
    result = _run("echo one\necho two")
    assert result.returncode == 0
    assert result.stdout.split() == ["one", "two"]


def test_first_failure_stops_the_job():
    result = _run("echo one\nfalse\necho never")
    assert result.returncode != 0
    assert result.stdout.split() == ["one"]


# ═══ · stdlib runtime ci ═════════════════════════════════════════════════════════════════════════════════
# Supported interpreters share the existing setup and failure collector.

def test_stdlib_smoke_runs_in_existing_supported_python_jobs():
    workflow = yaml.load((ROOT / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    assert "stdlib-runtime" not in jobs
    assert jobs["pytest"]["strategy"]["matrix"]["python"] == ["3.15"]
    assert jobs["stdlib-floor"]["strategy"]["matrix"]["python"] == ["3.12"]
    for name in ("pytest", "stdlib-floor"):
        steps = jobs[name]["steps"]
        setup = next(step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@"))
        smoke = next(step for step in steps if step.get("name") == "Exercise stdlib without site packages")
        assert steps.index(setup) < steps.index(smoke)
        assert "python -S tests/stdlib_runtime_smoke.py" in smoke["run"]
        assert "pytest" not in smoke["run"]
        assert "if" not in smoke
        assert "if" not in jobs[name]
    check_lock = next(step for step in jobs["pytest"]["steps"] if step.get("run") == "uv lock --check")
    assert "if" not in check_lock
    reports = jobs["failure-identity"]["with"]["expected-reports"]
    match = re.fullmatch(
        r"\$\{\{ github\.event_name == 'schedule' && '([^']+)' \|\| '([^']+)' \}\}",
        reports,
    )
    assert match is not None
    scheduled_reports, routine_reports = map(json.loads, match.groups())
    assert scheduled_reports == [
        "junit-parent-py3.15/junit.xml",
        "junit-parent-py3.15/junit-long.xml",
        "junit-vendor-windows-latest-py3.15/vendor.xml",
        "junit-vendor-macos-latest-py3.15/vendor.xml",
        "junit-parent-py3.15/launcher-node.xml",
        "junit-vendor-windows-latest-py3.15/launcher-node.xml",
        "junit-vendor-macos-latest-py3.15/launcher-node.xml",
    ]
    assert routine_reports == [report for report in scheduled_reports if "macos-latest" not in report]
    # The scheduled and routine JUnit inventories must match their producer lanes.
    matrix = jobs["vendor-portability"]["strategy"]["matrix"]["include"]
    match = re.fullmatch(
        r"\$\{\{ fromJSON\(github\.event_name == 'schedule' && '([^']+)' \|\| '([^']+)'\) \}\}",
        matrix,
    )
    assert match is not None
    scheduled_lanes, routine_lanes = map(json.loads, match.groups())
    assert scheduled_lanes == [
        {"os": "windows-latest", "python": "3.15"},
        {"os": "macos-latest", "python": "3.15"},
    ]
    assert routine_lanes == scheduled_lanes[:1]
    for lanes, inventory in ((scheduled_lanes, scheduled_reports), (routine_lanes, routine_reports)):
        assert {item for item in inventory if item.startswith("junit-vendor-")} == {
            f"junit-vendor-{lane['os']}-py{lane['python']}/{report}"
            for lane in lanes
            for report in ("vendor.xml", "launcher-node.xml")
        }



def test_launchers_share_primary_ci_and_keep_runtime_evidence():
    root = Path(__file__).resolve().parents[1]
    workflows = root / ".github/workflows"
    workflow = yaml.load((workflows / "ci.yml").read_text(), Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    floor = jobs["stdlib-floor"]
    assert floor["runs-on"] == "ubuntu-latest"
    assert floor["strategy"]["matrix"]["python"] == ["3.12"]
    setup = next(s for s in floor["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@"))
    assert setup["with"]["python-version"] == "${{ matrix.python }}"
    assert not any(s.get("uses", "").startswith("actions/setup-python@") for s in floor["steps"])
    for name in ("pytest", "vendor-portability"):
        steps = jobs[name]["steps"]
        node = next(s for s in steps if s.get("id") == "launcher_node")
        assert node["with"]["node-version"] == "26.15.1"
        py = next(s for s in steps if s.get("id") == "launcher_python")
        if name == "vendor-portability":
            assert py["env"]["UV_PYTHON_PREFERENCE"] == "only-managed"
        test = next(s for s in steps if s.get("name") == "Exercise JavaScript launcher with JUnit")
        assert steps.index(node) < steps.index(py) < steps.index(test)
        assert "--test-reporter-destination=reports/launcher-node.xml" in test["run"]
        assert "tests/py_launch.test.cjs" in test["run"]
        assert any("path" in s.get("with", {}) and s["with"]["path"] == "reports/"
                   for s in steps if "upload-artifact" in s.get("uses", ""))
    assert set(jobs["failure-identity"]["needs"]) == {
        "compare", "pytest", "py-launch-catalog-network", "vendor-portability", "stdlib-floor"}
    parity = jobs["compare"]
    assert "if" not in parity
    assert workflow["on"]["schedule"]
    compare = next(s for s in parity["steps"] if s.get("uses") == "./.github/actions/compare-python-results")
    assert compare["with"]["candidate-versions"] == "3.12"
    assert json.loads(compare["with"]["case"])["script"] == "tools/runtime_plan.py"
    for event in ("pull_request", "push"):
        assert ".github/actions/compare-python-results/**" in workflow["on"][event]["paths"]



# ═══ · pytest uv ci ══════════════════════════════════════════════════════════════════════════════════════
# Parent pytest jobs run through uv. Stdlib unittest lanes stay on python -S.

WORKFLOWS = ROOT / ".github" / "workflows"
SETUP_UV = "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2"
PYTEST_WORKFLOWS = (
    "ci.yml",
    "vendor-candidate.yml",
    "vendor-parent-child-ci.yml",
    "junit-collector-test.yml",
)


def test_dev_group_matches_requirements_lower_bounds():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["requires-python"] == ">=3.12"
    assert project["project"]["dependencies"] == []
    assert project["tool"]["uv"]["package"] is False
    assert project["dependency-groups"]["pytest-only"] == ["pytest>=8"]
    assert project["dependency-groups"]["dev"] == [{"include-group": "pytest-only"}, "PyYAML>=6", "coverage>=7", "pip>=23",
                                                   {"include-group": "pages"}, {"include-group": "observe"}]
    assert not list((ROOT / "tests").glob("*requirements*.txt"))
    assert "uv.lock" not in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert lock.startswith("version = ")
    parent = next(package for package in tomllib.loads(lock)["package"]
                  if package["name"] == "myon-bioinformatics")
    groups = parent["dev-dependencies"]
    assert {item["name"] for item in groups["observe"]} == {"blueprobe", "browsertestkit"}
    assert {item["name"] for item in groups["pages"]} == {"pysaiyanweboo"}
    assert "pages-check" not in groups and "browser" not in groups
    ini = (ROOT / "pytest.ini").read_text(encoding="utf-8")
    assert "pythonpath = ." in ini


def test_retired_vendor_compatibility_lane_is_absent():
    assert not (WORKFLOWS / "vendor-consumers-compat.yml").exists()


def test_pytest_workflows_use_uv_run_pytest():
    for name in PYTEST_WORKFLOWS:
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        if name == "junit-collector-test.yml":
            assert "uv run --only-group pytest-only pytest" in text, name
        else:
            assert "uv run pytest" in text, name
        assert "python -m pytest" not in text, name
        assert "python -m pip install" not in text, name
        assert SETUP_UV in text, name
        assert 'UV_LOCKED: "1"' in text, name
    candidate = (WORKFLOWS / "vendor-candidate.yml").read_text(encoding="utf-8")
    assert "uv run python -S tools/vendor_candidate.py" in candidate
    others = [path.name for path in WORKFLOWS.glob("*.yml") if path.name not in PYTEST_WORKFLOWS]
    for name in others:
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "python -m pytest" not in text, name
        assert "uv run pytest" not in text, name


def test_parent_lockfile_change_triggers_a_real_ci_check():
    workflow = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert workflow.count('      - "uv.lock"') == 2
    assert 'UV_LOCKED: "1"' in workflow
    assert "run: uv lock --check" in workflow


def test_retired_launcher_compatibility_lane_is_absent():
    workflow = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert "--no-project" not in workflow
    assert "pytest==8.4.2" not in workflow
    assert "Verify legacy stdlib launcher floor" not in workflow


def test_stdlib_lanes_stay_on_python():
    # The shared workflow is still available to enrolled child repositories.
    _, job = _load()
    assert "bash -euo pipefail" in job["steps"][-1]["run"]
    template = (ROOT / "templates" / "vendor-child-ci.workflow.yml").read_text(encoding="utf-8")
    assert "uv run" not in template
    assert "pytest" not in template


# ═══ · parent pin workflow cli ═══════════════════════════════════════════════════════════════════════════
# Branch coverage for parent-pin-check workflow run parsing.

PARENT_REPO_COMPAT_EXCLUDE = ".github/workflows/example-historical.yml"


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ("python tools/parent_pin_check.py --exclude 'tests/**'", ["tests/**"]),
        ('python tools/parent_pin_check.py --exclude "tests/**"', ["tests/**"]),
        ("python tools/parent_pin_check.py --exclude tests/**", ["tests/**"]),
        ("python tools/parent_pin_check.py --exclude=tests/**", ["tests/**"]),
        (
            "python parent-pin-tool/tools/parent_pin_check.py \\\n"
            f'  --exclude "{PARENT_REPO_COMPAT_EXCLUDE}"',
            [PARENT_REPO_COMPAT_EXCLUDE],
        ),
        (
            "python parent-pin-tool/tools/parent_pin_check.py \\\n"
            f"  --exclude={PARENT_REPO_COMPAT_EXCLUDE}",
            [PARENT_REPO_COMPAT_EXCLUDE],
        ),
        (
            "python parent-pin-tool/tools/parent_pin_check.py \\\n"
            f"  --exclude {PARENT_REPO_COMPAT_EXCLUDE}",
            [PARENT_REPO_COMPAT_EXCLUDE],
        ),
    ],
)
def test_cli_excludes_from_shell_run_accepts_quote_styles(run: str, expected: list[str]) -> None:
    assert cli_excludes_from_shell_run(run) == expected


def test_cli_excludes_skips_blank_lines() -> None:
    run = "\n\npython tools/parent_pin_check.py --exclude 'only'\n  \n"
    assert cli_excludes_from_shell_run(run) == ["only"]


def test_cli_excludes_continues_command_across_blank_line_after_backslash() -> None:
    run = "python tools/parent_pin_check.py \\\n\n  --exclude 'joined'"
    assert cli_excludes_from_shell_run(run) == ["joined"]


def test_cli_excludes_flushes_segment_ending_with_trailing_backslash() -> None:
    run = "python tools/parent_pin_check.py --exclude 'tail' \\"
    assert cli_excludes_from_shell_run(run) == ["tail"]


def test_cli_excludes_returns_empty_when_no_parent_pin_invocation() -> None:
    assert cli_excludes_from_shell_run("set -euo pipefail\necho ok") == []


def test_cli_excludes_requires_value_for_bare_flag() -> None:
    with pytest.raises(ValueError, match="requires a value"):
        cli_excludes_from_shell_run("python tools/parent_pin_check.py --exclude")


def test_cli_excludes_collects_two_consecutive_bare_flags() -> None:
    run = "python tools/parent_pin_check.py --exclude 'a' --exclude 'b'"
    assert cli_excludes_from_shell_run(run) == ["a", "b"]


def test_cli_excludes_stops_at_first_parent_pin_segment() -> None:
    run = (
        "python tools/parent_pin_check.py --exclude 'first'\n"
        "python tools/parent_pin_check.py --exclude 'second'\n"
    )
    assert cli_excludes_from_shell_run(run) == ["first"]


# ═══ · claude env setup ══════════════════════════════════════════════════════════════════════════════════
# Offline setup failure contracts: relocated paths and fake commands only.
#
# Never execute the installer entry point or download/install real software.

SCRIPT = Path(__file__).resolve().parents[1] / "tools/claude_env_setup.sh"


def fixture(tmp_path):
    # Absolute writes/executables in the script are redirected into the fixture.
    text = SCRIPT.read_text()
    for prefix in ("/opt/node", "/usr/local", "/root", "/etc/profile.d", "/tmp/claude-env-setup.log"):
        text = text.replace(prefix, str(tmp_path) + prefix)
    script = tmp_path / "setup.sh"
    script.write_text(text)
    for name in ("bin", "usr/local/bin", "etc/profile.d"):
        (tmp_path / name).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=f"{tmp_path}/bin:/usr/bin:/bin", HOME=str(tmp_path),
               LINK_DIR=str(tmp_path / "links"), MODERN=str(tmp_path / "modern"),
               TMPDIR=str(tmp_path), FIXTURE=str(tmp_path), NODE_MAJOR="26", NPM_MAJOR="11", UPDATE="0")
    # Network/package commands must never fall back to host executables.
    for cmd in ("npm", "uv", "python3", "curl", "tar", "git", "gh", "node"):
        fake(tmp_path / "bin" / cmd, "exit 97")
    return script, env


def fake(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body + "\n")
    path.chmod(0o755)


def run(script, env, body):
    return subprocess.run(["bash", "-c", 'source "$1"; ' + body, "test", str(script)],
                          env=env, text=True, capture_output=True, timeout=10)


def test_source_has_no_setup_side_effects(tmp_path):
    script, env = fixture(tmp_path)
    result = run(script, env, "true")
    assert result.returncode == 0
    assert not (tmp_path / "tmp/claude-env-setup.log").exists()
    assert not (tmp_path / "root").exists()


def test_npm_failure_then_retry_repairs_existing_node(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    fake(tmp_path / "opt/node26/bin/node", 'echo v26.13.0')
    fake(tmp_path / "bin/npm", '''if [[ "$1" == view ]]; then echo 26.13.0; exit; fi
printf '%s\\n' "$*" >> "$FIXTURE/calls"
[[ -e "$FIXTURE/allow-npm" ]] || exit 23
[[ "$*" == *npm@11* ]] || exit 98
mkdir -p "$FIXTURE/opt/node26/lib/node_modules/npm/bin"
for n in npm npx; do
 printf '#!/bin/bash\\necho 11.21.1\\n' > "$FIXTURE/opt/node26/lib/node_modules/npm/bin/$n-cli.js"
 chmod +x "$FIXTURE/opt/node26/lib/node_modules/npm/bin/$n-cli.js"
done''')
    failed = run(script, env, "node_step")
    assert failed.returncode != 0
    assert "Node v26" not in failed.stdout
    assert not (tmp_path / "usr/local/bin/node").exists()
    (tmp_path / "allow-npm").touch()
    repaired = run(script, env, "node_step")
    assert repaired.returncode == 0, repaired.stderr
    assert "npm 11.21.1" in repaired.stdout
    count = len((tmp_path / "calls").read_text().splitlines())
    assert run(script, env, "node_step").returncode == 0
    assert len((tmp_path / "calls").read_text().splitlines()) == count
    # An executable but corrupt npx must also trigger repair on the next run.
    fake(tmp_path / "opt/node26/lib/node_modules/npm/bin/npx-cli.js", "exit 23")
    assert run(script, env, "node_step").returncode == 0
    assert len((tmp_path / "calls").read_text().splitlines()) == count + 1


def test_node_install_failure_cleans_temp_and_does_not_publish(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    fake(tmp_path / "bin/npm", '[[ "$1" == view ]] && { echo 26.13.0; exit; }; exit 23')
    assert run(script, env, "node_step").returncode != 0
    assert not list(tmp_path.glob("tmp.*"))
    assert not (tmp_path / "usr/local/bin/node").exists()


def test_python_install_failure_is_not_success(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    failed = run(script, env, "python_step")
    assert failed.returncode != 0
    assert not (tmp_path / "root").exists()


def test_uv_failure_does_not_pin_or_report_success(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    fake(tmp_path / "bin/python3", "exit 0")
    fake(tmp_path / "bin/uv", 'echo "$*" >> "$FIXTURE/uv-calls"; exit 21')
    failed = run(script, env, "python_step")
    assert failed.returncode != 0
    assert (tmp_path / "uv-calls").read_text().strip() == "python install 3.14 3.15"
    assert "Python" not in failed.stdout


def test_modern_update_failure_not_hidden_by_existing_git(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    (tmp_path / "modern/env/conda-meta").mkdir(parents=True)
    for name in "git gh go gofmt ruby gem irb bundle bundler rake jq rg pandoc ffmpeg ffprobe curl".split():
        fake(tmp_path / "modern/env/bin" / name, "exit 0")
    fake(tmp_path / "modern/bin/micromamba", 'echo "$1" > "$FIXTURE/mm-call"; exit 23')
    failed = run(script, dict(env, UPDATE="1"), "modern_step")
    assert failed.returncode != 0
    assert (tmp_path / "mm-call").read_text().strip() == "update"
    assert not (tmp_path / "etc/profile.d/modern-tools.sh").exists()


def test_partial_modern_environment_attempts_repair(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    (tmp_path / "modern/env/conda-meta").mkdir(parents=True)
    fake(tmp_path / "modern/env/bin/git", "exit 0")
    fake(tmp_path / "modern/bin/micromamba", 'echo "$1" > "$FIXTURE/mm-call"; exit 23')
    assert run(script, env, "modern_step").returncode != 0
    assert (tmp_path / "mm-call").read_text().strip() == "install"


def test_main_continues_all_stages_but_returns_failure(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    result = run(script, env, '''node_step() { echo node-stage; return 1; }
python_step() { echo python-stage; return 0; }
modern_step() { echo modern-stage; return 1; }
ver() { echo fixture; }
main''')
    assert result.returncode == 1
    assert all(s in result.stdout for s in ("node-stage", "python-stage", "modern-stage"))


def test_failed_registry_response_is_not_used(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    fake(tmp_path / "bin/npm", 'echo 26.13.0; exit 23')
    assert run(script, env, "node_step").returncode != 0
    assert not list(tmp_path.glob("tmp.*"))


def test_link_failure_is_reported(tmp_path):
    script, env = fixture(tmp_path)
    fake(tmp_path / "payload/tool", "exit 0")
    fake(tmp_path / "bin/ln", "exit 23")
    assert run(script, env, 'link_into "$FIXTURE/payload" tool').returncode != 0


def test_main_success_and_stdin_entrypoint_guard(tmp_path):
    script, env = fixture(tmp_path)
    (tmp_path / "tmp").mkdir()
    result = run(script, env, 'node_step() { :; }; python_step() { :; }; modern_step() { :; }; ver() { echo fake; }; main')
    assert result.returncode == 0
    # Execute only the exact dispatch guard, with a mock main; never the installer.
    guard = script.read_text().split('if [[ "${BASH_SOURCE[0]:-$0}"')[1]
    probe = 'main() { echo called; }; if [[ "${BASH_SOURCE[0]:-$0}"' + guard
    result = subprocess.run(["bash"], input=probe, env=env, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0 and result.stdout.strip() == "called"


# ═══ · reusable static Pages ═══════════════════════════════════════════════════════════════════════
# reusable-pages-static.yml: a guide page builds on pull requests; only the default branch deploys.

REUSABLE_PAGES_WORKFLOW = ROOT / ".github/workflows/reusable-pages-static.yml"
ON_DEFAULT_BRANCH = "github.ref_name == github.event.repository.default_branch"


def _pages():
    doc = yaml.safe_load(REUSABLE_PAGES_WORKFLOW.read_text(encoding="utf-8"))
    return doc, doc["jobs"]["build"], doc["jobs"]["deploy"]


PAGES_RUNNER = ROOT / "scripts/pages_workflow.sh"


def _pages_stage(step):
    import shlex
    parts = shlex.split(step["run"])
    assert len(parts) == 3 and parts[0] == "bash"
    assert parts[1] in (".pages-verifier/scripts/pages_workflow.sh",
                        ".pages-receipt/scripts/pages_workflow.sh", "scripts/pages_workflow.sh")
    return parts[2]


def _pages_source(step):
    # Inspect the moved implementation, not a copied shell body in test data.
    stage = _pages_stage(step)
    return PAGES_RUNNER.read_text(encoding="utf-8").split(f"# BEGIN {stage}\n", 1)[1].split(f"\n# END {stage}", 1)[0]


def _pages_command(step):
    # Execute the actual checked-in script from the fixture's working directory.
    import shlex
    return shlex.join(("bash", str(PAGES_RUNNER), _pages_stage(step)))


def test_pages_builds_on_pull_requests_only_for_a_guide_page():
    doc, build, deploy = _pages()
    deploys = f"{ON_DEFAULT_BRANCH} && (github.event_name == 'push' || inputs.build != '')"
    assert build["if"] == f"inputs.guide_page != '' || ({deploys})"
    # 🔁 a scheduled run on the default branch deploys too: a guide follows PySaiyanWeBoo@main and its code without a spec change
    scheduled = f"{ON_DEFAULT_BRANCH} && (github.event_name == 'push' || github.event_name == 'schedule' || inputs.build != '')"
    assert (deploy["if"], deploy["needs"]) == (scheduled, "verify")
    assert doc["jobs"]["verify"]["needs"] == "build"


def test_pages_artifact_must_pass_uploaded_tar_inspection_before_deployment():
    doc, build, deploy = _pages()
    gate = doc["jobs"]["verify"]
    assert build["permissions"] == {"contents": "read"}
    assert gate["permissions"] == {"contents": "read"}
    assert deploy["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
    upload = next(step for step in build["steps"] if "upload-pages-artifact" in step.get("uses", ""))
    download = next(step for step in gate["steps"] if "download-artifact" in step.get("uses", ""))
    checkout = next(step for step in gate["steps"] if "checkout@" in step.get("uses", ""))
    verify = next(step for step in gate["steps"] if step.get("name") == "Verify uploaded Pages artifact")
    assert "if" not in upload
    assert not any(step.get("id") == "artifact" for step in build["steps"])
    assert upload["with"]["name"] == build["outputs"]["artifact_name"] == "${{ format('github-pages-{0}', github.run_attempt) }}"
    assert download["with"]["name"] == gate["outputs"]["artifact_name"] == "${{ needs.build.outputs.artifact_name }}"
    assert next(s for s in deploy["steps"] if s.get("id") == "deployment")["with"]["artifact_name"] == "${{ needs.verify.outputs.artifact_name }}"
    # The report has its own retry identity. The download and deploy still use the build output asserted above.
    report = next(step for step in gate["steps"] if step.get("name") == "Upload Pages inspection report")
    assert report["with"]["name"] == "pages-inspection-${{ needs.build.outputs.artifact_name }}-${{ github.run_attempt }}"
    assert report["with"]["path"].splitlines() == ["pages-inspection.json", "guide-cache-observation.json"]
    assert (checkout["with"]["repository"], checkout["with"]["ref"]) == ("${{ job.workflow_repository }}", "${{ job.workflow_sha }}")
    assert "scripts/verify_pages_artifact.py .downloaded-pages/artifact.tar" in _pages_source(verify)
    assert not any("deploy-pages" in step.get("uses", "") for step in build["steps"] + gate["steps"])


def test_pages_guide_inputs_reach_the_shell_through_env_and_the_renderer_is_pinned_once():
    doc, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    assert guide["if"] == "inputs.guide_page != '' && steps.guide_restore.outputs.hit != 'true'" and "${{" not in _pages_source(guide)
    assert guide["env"] == {"GUIDE_PAGE": "${{ inputs.guide_page }}", "GUIDE_ASSETS": "${{ inputs.guide_assets }}",
                            "GUIDE_BRAND": "${{ inputs.guide_brand }}", "GUIDE_FEATURES": "${{ inputs.guide_features }}",
                            "GUIDE_FEATURES_CONFIG": "${{ inputs.guide_features_config }}",
                            "GUIDE_DIR": "${{ inputs.guide_dir }}",
                            "ARTIFACT_PATH": "${{ inputs.artifact_path }}",
                            "GUIDE_REPOSITORY": "${{ github.repository }}"}
    assert '"${renderer[@]}" -P -c' in _pages_source(guide) and 'from pysaiyanweboo import main' in _pages_source(guide)
    assert '--page "$GUIDE_PAGE" --site "$site" "${features[@]}"' in _pages_source(guide)   # 📘 guide_site decides the rest
    assert _pages_source(guide).count("uv run ") == 1
    # Rendering happens once; the existing verify job compares the final uploaded artifact after optional builds.
    assert "--overlay" not in _pages_source(guide) and "playwright" not in _pages_source(guide) and "$BTK" not in _pages_source(guide)
    assert guide["id"] == "guide" and build["outputs"]["pswb_commit"] == "${{ steps.guide.outputs.pswb_commit || steps.guide_restore.outputs.pswb_commit }}"
    assert 'read_text("direct_url.json")' in _pages_source(guide)
    assert doc["env"]["BTK"] == "browsertestkit @ git+https://github.com/myon-bioinformatics/BrowserTestKit@main"
    gate = doc["jobs"]["verify"]
    verify = next(s for s in gate["steps"] if s.get("name") == "Verify uploaded Pages artifact")
    assert verify["env"]["PSWB_COMMIT"] == "${{ needs.build.outputs.pswb_commit }}"
    assert verify["env"]["GUIDE_OVERLAY"] == "${{ github.event_name == 'pull_request' && 'strict' || 'report' }}"
    assert verify["env"]["GUIDE_DIR"] == "${{ inputs.guide_dir }}"
    assert '--overlay "$GUIDE_OVERLAY" --output-dir "$RUNNER_TEMP/guide-overlay"' in _pages_source(verify)
    assert 'PySaiyanWeBoo@$PSWB_COMMIT' in _pages_source(verify) and 'PySaiyanWeBoo@main' not in _pages_source(verify)
    assert 'PSWB_CHROME="$(command -v google-chrome || command -v chromium || true)"' in _pages_source(verify)
    setup = next(s for s in gate["steps"] if "setup-uv@" in s.get("uses", ""))
    assert setup["if"] == "inputs.guide_page != '' && steps.compare.outputs.match != 'true'" and setup["with"]["enable-cache"] is True
    at = gate["steps"].index(verify)
    report, pictures = gate["steps"][at + 1:at + 3]
    assert report["if"] == pictures["if"] == "always() && inputs.guide_page != ''"
    assert report["env"] == {"OVERLAY_DIR": "${{ runner.temp }}/guide-overlay"} and '>> "$GITHUB_STEP_SUMMARY"' in _pages_source(report)
    assert pictures["uses"].startswith("actions/upload-artifact@") and pictures["with"]["path"] == "${{ runner.temp }}/guide-overlay"
    assert pictures["with"]["name"] == "guide-overlay-${{ needs.build.outputs.artifact_name }}-${{ github.run_attempt }}"
    assert not any("--overlay-root" in s.get("run", "") for s in build["steps"])
    extra = next(s for s in build["steps"] if s.get("name") == "Build")
    upload = next(s for s in build["steps"] if s.get("name") == "Upload Pages artifact")
    assert build["steps"].index(guide) < build["steps"].index(extra) < build["steps"].index(upload)
    assert '--repository "$GUIDE_REPOSITORY"' in _pages_source(guide)  # 🏠 the way back comes from the pinned renderer
    assert "grep -qF 'data-ui-back' \"$site/index.html\"" in _pages_source(guide)
    assert doc["env"]["PSWB"] == "pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@main"
    # 🔁 One PySaiyanWeBoo string: the audit pages' pages group (pyproject.toml) holds the very string the guides use.
    pages = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["dependency-groups"]["pages"]
    assert pages == [doc["env"]["PSWB"]], "keep the PSWB string and the pyproject pages group equal"


def test_a_pull_request_pages_build_cannot_cancel_a_default_branch_deploy():
    doc, _, _ = _pages()
    assert doc["concurrency"]["group"] == "pages-${{ github.repository }}-${{ github.ref }}"


@pytest.mark.parametrize("change", [None, "missing", "origin", "vcs", "short", "ref"])
def test_pages_guide_records_only_the_installed_git_renderer_revision(tmp_path, change):
    """PEP 610 comes from the rendering environment; mutable refs and unrelated packages cannot identify the model."""
    _, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    code = re.search(r"-P -c '([\s\S]+?)' --page", _pages_source(guide))[1]
    source = {"url": "https://github.com/myon-bioinformatics/PySaiyanWeBoo",
              "vcs_info": {"vcs": "git", "commit_id": "b" * 40, "requested_revision": "main"}}
    if change == "origin": source["url"] += "-other"
    if change == "vcs": source["vcs_info"]["vcs"] = "svn"
    if change == "short": source["vcs_info"]["commit_id"] = "b" * 7
    if change == "ref": source["vcs_info"]["commit_id"] = "main"
    dist = Mock()
    dist.read_text.return_value = None if change == "missing" else json.dumps(source)
    renderer = Mock(main=Mock(return_value=0))
    output = tmp_path / "github-output"
    args = ["--page", "guide.page.json", "--site", "."]
    with (patch("importlib.metadata.distribution", return_value=dist) as distribution,
          patch.dict(sys.modules, {"pysaiyanweboo": renderer}),
          patch.object(sys, "argv", ["-c", *args]),
          patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)})):
        if change:
            with pytest.raises(SystemExit, match="exact Git source revision"):
                exec(code, {})
            assert not output.exists()
            renderer.main.assert_not_called()
        else:
            with pytest.raises(SystemExit) as stopped:
                exec(code, {})
            assert stopped.value.code == 0
            assert output.read_text() == "pswb_commit=" + "b" * 40 + "\n"
            renderer.main.assert_called_once_with(args)
        distribution.assert_called_once_with("pysaiyanweboo")
        dist.read_text.assert_called_once_with("direct_url.json")


@pytest.mark.parametrize("exit_code", [0, 7])
def test_pages_guide_uses_the_installed_renderer_without_checkout_shadowing(tmp_path, exit_code):
    """PSWB's own checkout must not replace the installed main whose Git metadata identifies the guide."""
    _, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    command = re.search(r'"\$\{renderer\[@\]\}" ([^\n]*?)-c \'([\s\S]+?)\' --page', _pages_source(guide))
    installed, checkout = tmp_path / "installed", tmp_path / "checkout"
    installed.mkdir()
    checkout.mkdir()
    (checkout / "pysaiyanweboo.py").write_text('raise RuntimeError("checkout shadow executed")\n')
    (installed / "pysaiyanweboo.py").write_text(
        "import json, pathlib, sys\n"
        "def main(args):\n"
        "    with pathlib.Path('calls.jsonl').open('a') as calls:\n"
        "        calls.write(json.dumps({'args': args, 'file': __file__, 'safe_path': sys.flags.safe_path}) + '\\n')\n"
        f"    return {exit_code}\n", encoding="utf-8")
    metadata = installed / "PySaiyanWeBoo-0.1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: PySaiyanWeBoo\nVersion: 0.1.0\n")
    (metadata / "direct_url.json").write_text(json.dumps({
        "url": "https://github.com/myon-bioinformatics/PySaiyanWeBoo",
        "vcs_info": {"vcs": "git", "commit_id": "c" * 40, "requested_revision": "main"}}))
    output = tmp_path / "github-output"
    args = ["--page", "docs/guide.page.json", "--site", ".", "--features", "-", "--repository", "owner/PSWB"]
    result = subprocess.run([sys.executable, *command[1].split(), "-c", command[2], *args], cwd=checkout,
                            env={**os.environ, "PYTHONPATH": str(installed), "GITHUB_OUTPUT": str(output)},
                            capture_output=True, text=True)
    assert result.returncode == exit_code, result.stderr
    calls = [json.loads(line) for line in (checkout / "calls.jsonl").read_text().splitlines()]
    assert calls == [{"args": args, "file": str(installed / "pysaiyanweboo.py"), "safe_path": True}]
    if exit_code:
        assert not output.exists()
    else:
        assert output.read_text() == "pswb_commit=" + "c" * 40 + "\n"


# 📘 Stands in for PySaiyanWeBoo's guide_site (--page FILE --site DIR): it writes DIR/index.html holding the arguments it was given.
_RENDERER = ("#!/bin/sh\nall=\"$*\"\n"
             "while [ $# -gt 0 ]; do [ \"$1\" = --site ] && site=\"$2\"; shift; done\n"
             "mkdir -p \"$site\"\nprintf '<main class=\"ui-page\"><nav data-ui-back>%s</nav></main>' \"$all\" > \"$site/index.html\"\n"
             "printf 'pswb_commit=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\\n' >> \"$GITHUB_OUTPUT\"\n")


@pytest.mark.parametrize("guide_dir", ["", "nested/guide folder"])
@pytest.mark.parametrize("mode, expected_exit", [("strict", 1), ("report", 0)])
def test_pages_overlay_checks_the_downloaded_artifact_once_and_preserves_failure(tmp_path, guide_dir, mode, expected_exit):
    """The shell passes only the final tar, pinned renderer and guide path; strict keeps evidence before exiting."""
    doc, _, _ = _pages()
    gate = doc["jobs"]["verify"]
    verify = next(s for s in gate["steps"] if s.get("name") == "Verify uploaded Pages artifact")
    (tmp_path / ".downloaded-pages").mkdir()
    (tmp_path / ".downloaded-pages/artifact.tar").write_bytes(b"post-build artifact")
    (tmp_path / "bin").mkdir()
    runner = tmp_path / "bin/uv"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "def arg(name): return args[args.index(name) + 1]\n"
        "assert '--site' not in args and '--page' not in args\n"
        "assert args[args.index('python') + 1] == '.pages-verifier/scripts/verify_pages_artifact.py'\n"
        "archive = pathlib.Path(args[args.index('python') + 2])\n"
        "assert archive.read_bytes() == b'post-build artifact'\n"
        "out = pathlib.Path(arg('--output-dir'))\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'overlay.md').write_text('asset failure from final artifact')\n"
        "with (out / 'calls.jsonl').open('a') as calls: calls.write(json.dumps(args) + '\\n')\n"
        "raise SystemExit(1 if arg('--overlay') == 'strict' else 0)\n", encoding="utf-8")
    runner.chmod(0o755)
    runner_temp = tmp_path / "runner temp"
    env = {**os.environ, **doc["env"], "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
           "GUIDE_PAGE": "guide.page.json", "GUIDE_DIR": guide_dir, "PSWB_COMMIT": "a" * 40,
           "GUIDE_OVERLAY": mode, "RUNNER_TEMP": str(runner_temp)}
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(verify)], cwd=tmp_path,
                            env=env, capture_output=True, text=True)
    assert result.returncode == expected_exit, result.stderr
    out = runner_temp / "guide-overlay"
    calls = [json.loads(line) for line in (out / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(calls) == 1
    args = calls[0]
    assert args[args.index("--guide-dir") + 1] == guide_dir
    assert args[args.index("--overlay") + 1] == mode and doc["env"]["BTK"] in args
    assert "pysaiyanweboo @ git+https://github.com/myon-bioinformatics/PySaiyanWeBoo@" + "a" * 40 in args
    assert (tmp_path / ".downloaded-pages/artifact.tar").read_bytes() == b"post-build artifact"
    report = next(s for s in gate["steps"] if s.get("name") == "Report the guide overlay")
    summary = tmp_path / "summary.md"
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(report)], cwd=tmp_path,
                   env={**env, "OVERLAY_DIR": str(out), "GITHUB_STEP_SUMMARY": str(summary)}, check=True)
    assert summary.read_text(encoding="utf-8") == "asset failure from final artifact"


@pytest.mark.parametrize("code", [0, 1])
def test_pages_without_a_guide_keep_the_single_stdlib_gate(tmp_path, code):
    doc, _, _ = _pages()
    verify = next(s for s in doc["jobs"]["verify"]["steps"] if s.get("name") == "Verify uploaded Pages artifact")
    (tmp_path / ".pages-verifier/scripts").mkdir(parents=True)
    (tmp_path / ".pages-verifier/scripts/verify_pages_artifact.py").write_text(
        "import json, pathlib, sys\n"
        "assert sys.flags.no_site\n"
        "pathlib.Path('calls.json').write_text(json.dumps(sys.argv[1:]))\n"
        f"raise SystemExit({code})\n", encoding="utf-8")
    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin/uv"
    uv.write_text("#!/bin/sh\ntouch unexpected-browser-setup\nexit 93\n", encoding="utf-8")
    uv.chmod(0o755)
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(verify)], cwd=tmp_path,
                            env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                 "GUIDE_PAGE": "", "PSWB_COMMIT": "not-needed"}, capture_output=True, text=True)
    assert result.returncode == code, result.stderr
    assert json.loads((tmp_path / "calls.json").read_text()) == [
        ".downloaded-pages/artifact.tar", "--report", "pages-inspection.json"]
    assert not (tmp_path / "unexpected-browser-setup").exists()


@pytest.mark.parametrize("commit", ["", "main", "a" * 39, "a" * 40 + "\nother=value"])
def test_pages_overlay_refuses_a_missing_or_malformed_build_revision(tmp_path, commit):
    doc, _, _ = _pages()
    verify = next(s for s in doc["jobs"]["verify"]["steps"] if s.get("name") == "Verify uploaded Pages artifact")
    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin/uv"
    uv.write_text("#!/bin/sh\ntouch unexpected-browser-setup\nexit 93\n", encoding="utf-8")
    uv.chmod(0o755)
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(verify)], cwd=tmp_path,
                            env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                 "GUIDE_PAGE": "page.json", "PSWB_COMMIT": commit}, capture_output=True, text=True)
    assert result.returncode == 1 and "Missing or invalid PSWB renderer revision" in result.stderr
    assert not (tmp_path / "unexpected-browser-setup").exists()


def test_pages_guide_step_renders_the_spec_and_copies_named_assets(tmp_path):
    _, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text(  # stands in for the renderer; it echoes the arguments it was given
        _RENDERER, encoding="utf-8")
    (tmp_path / "bin/uv").chmod(0o755)
    (tmp_path / "icon.png").write_bytes(b"icon")
    (tmp_path / "docs/demos").mkdir(parents=True)
    (tmp_path / "docs/demos/D01.gif").write_bytes(b"gif")
    (tmp_path / "docs/guide.page.json").write_text('{"schema": "pswb-page/1", "title": "W", "icon": "./icon.png"}', encoding="utf-8")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "PSWB": "pinned",
           "GITHUB_OUTPUT": str(tmp_path / "github-output"),
           "GUIDE_PAGE": "docs/guide.page.json", "ARTIFACT_PATH": "_site",
           "GUIDE_ASSETS": "icon.png=favicon.png icon.png=assets/brand/icon.png docs/demos=demos",
           "GUIDE_REPOSITORY": "example/widget"}
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env=env, check=True)
    html = (tmp_path / "_site/index.html").read_text(encoding="utf-8")
    # 📘 the renderer gets the spec and the site; it writes the guide, its spec and (with an icon) the home-screen files there
    assert "--with pinned python -P -c" in html
    assert "--page docs/guide.page.json --site _site --repository example/widget" in html
    assert (tmp_path / "_site/favicon.png").read_bytes() == b"icon"
    assert (tmp_path / "_site/assets/brand/icon.png").read_bytes() == b"icon"  # A nested NAME gets its folder.
    assert (tmp_path / "_site/demos/D01.gif").read_bytes() == b"gif"  # A folder SOURCE is copied whole.
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env={**env, "GUIDE_ASSETS": ""}, check=True)
    (tmp_path / "bin/uv").write_text(_RENDERER.replace("<nav data-ui-back>%s</nav>", "%s"), encoding="utf-8")   # no way back: fails
    assert subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env=env).returncode != 0


def test_pages_guide_features_pass_the_given_files_or_none_and_the_renderer_guesses_the_rest(tmp_path):
    """🧩 A guide_features list passes each file, - passes -, guide_features_config passes the config; empty passes nothing, and
    PySaiyanWeBoo's guide_site reads the repository's own module (feature_modules) and runs the run: true steps itself."""
    _, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text(_RENDERER, encoding="utf-8")
    (tmp_path / "bin/uv").chmod(0o755)
    (tmp_path / "guide.page.json").write_text('{"schema": "pswb-page/1", "title": "W"}', encoding="utf-8")
    (tmp_path / "err_o_roadrunner.py").write_text('"""Demo."""\n', encoding="utf-8")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "PSWB": "pinned",
           "GITHUB_OUTPUT": str(tmp_path / "github-output"),
           "GUIDE_PAGE": "guide.page.json", "ARTIFACT_PATH": "_site", "GUIDE_ASSETS": "", "GUIDE_BRAND": "",
           "GUIDE_REPOSITORY": "example/Err-o-RoadRunner"}

    def args(**changes):
        subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env={**env, **changes}, check=True)
        return (tmp_path / "_site/index.html").read_text(encoding="utf-8")

    assert "--site _site --repository" in args(GUIDE_FEATURES="")                          # the renderer finds err_o_roadrunner.py
    assert "--features a.py --features tools/b.py --repository" in args(GUIDE_FEATURES="a.py tools/b.py")
    assert "--site _site --features - --repository" in args(GUIDE_FEATURES="-")

    assert "--features-config docs/guide.features.json --repository" in args(
        GUIDE_FEATURES="", GUIDE_FEATURES_CONFIG="docs/guide.features.json")
    conflict = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path,
                              env={**env, "GUIDE_FEATURES": "a.py", "GUIDE_FEATURES_CONFIG": "docs/guide.features.json"},
                              capture_output=True, text=True)
    assert conflict.returncode != 0
    assert "Specify only one" in conflict.stderr


def test_pages_guide_dir_keeps_the_front_page_and_puts_the_guide_one_folder_down(tmp_path):
    """📘 guide_dir: the guide, its spec, brand and home-screen files go under that folder; the front page stays."""
    _, build, _ = _pages()
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text(_RENDERER, encoding="utf-8")
    (tmp_path / "bin/uv").chmod(0o755)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/index.html").write_text("front", encoding="utf-8")
    (tmp_path / "docs/guide.page.json").write_text('{"schema": "pswb-page/1", "title": "W", "icon": "./icon.png"}', encoding="utf-8")
    (tmp_path / "icon.png").write_bytes(b"icon")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "PSWB": "pinned",
           "GITHUB_OUTPUT": str(tmp_path / "github-output"),
           "GUIDE_PAGE": "docs/guide.page.json", "ARTIFACT_PATH": "docs", "GUIDE_ASSETS": "icon.png=icon.png", "GUIDE_BRAND": "",
           "GUIDE_FEATURES": "-", "GUIDE_DIR": "guide", "GUIDE_REPOSITORY": "example/widget"}
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env=env, check=True)
    assert (tmp_path / "docs/index.html").read_text(encoding="utf-8") == "front"
    page = (tmp_path / "docs/guide/index.html").read_text(encoding="utf-8")
    assert "--page docs/guide.page.json --site docs/guide --features - --repository example/widget" in page
    assert (tmp_path / "docs/guide/icon.png").read_bytes() == b"icon"
    for bad in ("../out", "/tmp/out"):
        assert subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env={**env, "GUIDE_DIR": bad},
                              capture_output=True).returncode != 0


@pytest.mark.parametrize("module", ["cacherecycle", "cccc"])
def test_pages_guide_brand_reads_the_store_and_leaves_no_index(tmp_path, module):
    """♻️ guide_brand writes icon.png, favicon.png and the square sizes from CaChereCyCle main."""
    doc, build, _ = _pages()
    store = next(s for s in build["steps"] if s.get("with", {}).get("repository") == "myon-bioinformatics/CaChereCyCle")
    assert store["if"] == "inputs.guide_brand != '' && github.repository != 'myon-bioinformatics/CaChereCyCle'"
    assert store["with"]["ref"] == "main" and "CACHERECYCLE" not in doc["env"]
    assert store["with"]["path"] == ".cacherecycle"
    guide = next(s for s in build["steps"] if s.get("name") == "Build the guide")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text(_RENDERER, encoding="utf-8")
    (tmp_path / "bin/uv").chmod(0o755)
    (tmp_path / ".cacherecycle").mkdir()
    provider = tmp_path / ".cacherecycle"
    declaration = f'[project.scripts]\ncacherecycle = "{module}:main"\n'
    (provider / "pyproject.toml").write_text(declaration, encoding="utf-8")
    (provider / f"{module}.py").write_text(  # stands in for sync: each NAME holds its SPEC
        "import sys, pathlib\ndef main():\n"
        "    args = sys.argv[2:]\n    out = pathlib.Path(args[args.index('--cache') + 1])\n"
        "    for item in args[:args.index('--cache')]:\n        name, spec = item.split('=')\n        (out / name).write_text(spec)\n"
        "    (out / '.cacherecycle.json').write_text('{}')\n", encoding="utf-8")
    (tmp_path / "guide.page.json").write_text('{"schema": "pswb-page/1", "title": "W", "icon": "./icon.png"}', encoding="utf-8")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "PSWB": "pinned",
           "GITHUB_OUTPUT": str(tmp_path / "github-output"),
           "GUIDE_PAGE": "guide.page.json", "ARTIFACT_PATH": "_site", "GUIDE_ASSETS": "", "GUIDE_BRAND": "Err-o-RoadRunner",
           "GUIDE_REPOSITORY": "example/widget"}
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path, env=env, check=True)
    site = tmp_path / "_site"
    assert (site / "icon.png").read_text() == "Err-o-RoadRunner.icon" and (site / "favicon.png").read_text() == "Err-o-RoadRunner.favicon"
    assert [(site / f"icon-{s}.png").read_text() for s in (180, 192, 512)] == [f"Err-o-RoadRunner.icon@{s}:opaque" for s in (180, 192, 512)]
    assert not (site / ".cacherecycle.json").exists()                       # the cache index is not published

    # The store repository itself must use the checked-out revision, not its old external pin.
    (provider / "pyproject.toml").rename(tmp_path / "pyproject.toml")
    (provider / f"{module}.py").rename(tmp_path / f"{module}.py")
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", _pages_command(guide)], cwd=tmp_path,
                   env={**env, "GUIDE_BRAND": "CaChereCyCle", "GUIDE_REPOSITORY": "myon-bioinformatics/CaChereCyCle"}, check=True)
    assert (site / "icon.png").read_text() == "CaChereCyCle.icon"
    assert (site / "favicon.png").read_text() == "CaChereCyCle.favicon"
    assert not (site / ".cacherecycle.json").exists()


def test_pages_parent_checkout_is_only_for_the_cache_helper():
    """PSWB still owns generation/navigation; the exact parent checkout supplies cache policy only."""
    _, build, _ = _pages()
    parents = [s for s in build['steps'] if s.get('with', {}).get('repository') == '${{ job.workflow_repository }}']
    assert len(parents) == 1
    assert parents[0]['with']['ref'] == '${{ job.workflow_sha }}'
    assert parents[0]['with']['persist-credentials'] is False
    guide = next(s for s in build['steps'] if s.get('name') == 'Build the guide')
    assert 'add_back_nav' not in _pages_source(guide) and '.reusable-pages-static' not in _pages_source(guide)


def test_parent_audit_dashboard_does_not_render_a_guide_page():
    doc = yaml.safe_load((ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8"))
    deploy = doc["jobs"]["deploy"]
    assert deploy["uses"] == "./.github/workflows/reusable-pages-static.yml"
    assert deploy["with"] == {"artifact_path": "site/dist", "build": "uv run --locked --only-group pages python scripts/build_audit_pages.py"}
    assert "guide_page" not in deploy["with"]
    assert doc["jobs"]["deploy"]["if"] == "github.event_name != 'pull_request'"


def test_parent_validates_guide_backlinks_by_calling_the_reusable_workflow(tmp_path):
    from pswlib.guide import guide_site

    pages = ROOT / ".github/workflows/pages.yml"
    source = pages.read_text(encoding="utf-8")
    assert "workflow_dispatch" not in source
    doc = yaml.safe_load(source)
    job = doc["jobs"]["guide-backlinks"]
    assert job["if"] == "github.event_name == 'pull_request'"
    assert job["uses"] == "./.github/workflows/reusable-pages-static.yml"
    assert job.get("permissions") == {"contents": "read", "pages": "write", "id-token": "write"}
    assert job["with"] == {
        "artifact_path": "_site",
        "guide_page": "tests/fixtures/guide-backlinks/guide.page.toon",
    }
    fixture = ROOT / job["with"]["guide_page"]
    assert fixture.is_file()
    assert "myon-bioinformatics.github.io" not in fixture.read_text(encoding="utf-8")
    assert "https://github.com/" not in fixture.read_text(encoding="utf-8")
    site = tmp_path / "guide"
    guide_site(fixture, site, repository="myon-bioinformatics/myon-bioinformatics", features=["-"], root=ROOT)
    rendered = (site / "index.html").read_text(encoding="utf-8")
    assert 'type="file" id="capacity-file"' in rendered
    assert 'id="capacity-result"' in rendered and "bindFileCapacity(" in rendered



def test_readme_sync_is_python_and_writes_the_four_blocks():
    """🔁 sync-readme.yml runs scripts/sync_readme.py (no Node): the blocks come from the portfolio's native TOON and derived metadata, between their markers."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync_readme", ROOT / "scripts/sync_readme.py")
    sync_readme = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync_readme)
    workflow = (ROOT / ".github/workflows/sync-readme.yml").read_text(encoding="utf-8")
    assert "python3 -S scripts/sync_readme.py" in workflow and "setup-node" not in workflow
    profile = {"headline": "H", "about": "a\nb", "motto": "m", "skills": [{"category": "C", "items": [{"name": "Py", "level": 90}]}],
               "career": [{"year": 2026, "title": "T", "desc": "D"}], "currentFocus": ["F"], "links": {"twitter": "https://x.test/me"}}
    repos = {"repos": [{"name": n, "url": f"https://github.com/o/{n}", "description": ""} for n in ("o", "zz", "a-b", "a_b", "Aoi", "feat")]}
    registry = {"owner": "o", "services": {"account": {"github": {"url": "https://github.com/o/"}}, "portfolio": {"pages": {"url": "https://o.github.io"}}}}
    blocks = sync_readme.readme_blocks(profile, [{"name": "feat", "topics": ["t"]}], repos, registry)
    assert "### [feat](https://github.com/o/feat)\n\nNo description.\n\n`t`" in blocks["PROJECTS"]
    assert "* [a_b](https://github.com/o/a_b)\n* [a-b](https://github.com/o/a-b)\n* [Aoi](https://github.com/o/Aoi)\n* [zz]" in blocks["PROJECTS"]   # localeCompare's order
    assert "a  \nb" in blocks["PROFILE"] and "[Twitter](https://x.test/me)" in blocks["PROFILE"] and 'o.github.io</a>' in blocks["FOOTER"]
    assert "blob/main/docs/front-profile-projects.toon" in blocks["PROFILE"] and "https://o.github.io/profile.json" in blocks["PROFILE"]
    assert "blob/main/docs/front-profile-projects.toon" in blocks["PROJECTS"] and "https://o.github.io/projects.json" in blocks["PROJECTS"]
    readme = "".join(f"x<!-- {n}:START -->old<!-- {n}:END -->" for n in blocks) + "y"
    assert sync_readme.sync(readme, blocks).count("old") == 0 and sync_readme.sync(readme, blocks).endswith("<!-- FOOTER:END -->y")
    with pytest.raises(ValueError):
        sync_readme.sync("no markers", blocks)

def test_readme_sync_fetches_front_toon_from_one_immutable_revision(monkeypatch):
    import importlib.util
    import io
    from repo_cli import load_json_structure

    spec = importlib.util.spec_from_file_location("sync_readme", ROOT / "scripts/sync_readme.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._codec is load_json_structure()
    assert Path(module._codec.__file__).resolve() == ROOT / "vendor/json_structure.py"
    dump_toon = module._codec.dump_toon
    sha = "a" * 40
    pin = f"{module.RAW}/{sha}"
    profile = {"headline": "見出し", "career": [], "skills": []}
    projects = [{"name": "repo", "topics": ["日本語", "python"]}]
    repos, registry = {"repos": []}, {"owner": "owner"}
    doc = {"schema": "portfolio-front/1", "profile": profile, "projects": projects}
    responses = {
        module.MAIN_REF: json.dumps({"ref": "refs/heads/main", "object": {"type": "commit", "sha": sha}}).encode(),
        f"{pin}/{module.FRONT}": dump_toon(doc).encode(),
        f"{pin}/api/repos.json": json.dumps(repos).encode(),
        f"{pin}/services.json": json.dumps(registry).encode(),
    }
    asked = []

    def fetch(request, timeout):
        assert timeout == 30
        asked.append(request.full_url)
        return io.BytesIO(responses[request.full_url])

    monkeypatch.setattr(module.urllib.request, "urlopen", fetch)
    assert module.fetch_canonical() == {"profile": profile, "projects": projects, "repos": repos, "registry": registry}
    assert asked == list(responses)  # never mutable /main paths or retired tracked JSON mirrors
    for wrong in ({**doc, "schema": "wrong"}, {**doc, "projects": [{"name": "repo", "topics": "python"}]}):
        responses[f"{pin}/{module.FRONT}"] = dump_toon(wrong).encode()
        with pytest.raises(ValueError):
            module.fetch_canonical()
    responses[f"{pin}/{module.FRONT}"] = b"x" * (module.MAX_SOURCE_BYTES + 1)
    with pytest.raises(ValueError, match="size limit"):
        module.fetch_canonical()
    asked.clear()
    responses[module.MAIN_REF] = b'{"ref":"refs/heads/main","object":{"type":"commit","sha":"main"}}'
    with pytest.raises(ValueError, match="main commit"):
        module.fetch_canonical()
    assert asked == [module.MAIN_REF]

PARENT_GUIDE_PR = ("inputs.guide_cache && inputs.build == '' && "
                   "inputs.guide_page == 'tests/fixtures/guide-backlinks/guide.page.toon' && "
                   "github.event_name == 'pull_request' && github.repository == job.workflow_repository")


@pytest.mark.parametrize('changes,plan_expected,measurement_expected', [
    ({}, True, True),
    ({'inputs.guide_cache': False}, False, False),
    ({'inputs.build': 'python custom_build.py'}, False, False),
    ({'inputs.guide_page': 'docs/guide.page.json'}, False, False),
    ({'github.repository': 'example/child'}, False, False),
    ({'github.event_name': 'workflow_dispatch', 'github.ref_name': 'main'}, False, False),
    ({'github.event_name': 'schedule', 'github.ref_name': 'main'}, True, False),
    ({'github.event_name': 'push', 'github.ref_name': 'main',
      'inputs.guide_page': 'docs/guide.page.json'}, True, False),
    ({'github.event_name': 'schedule', 'github.ref_name': 'main',
      'github.repository': 'example/child', 'inputs.guide_page': 'docs/guide.page.json'}, True, False),
    ({'github.event_name': 'schedule'}, False, False),
])
def test_parent_cache_benchmark_is_limited_to_its_enabled_pr_fixture(changes, plan_expected, measurement_expected):
    """Opt-out and ordinary guides must not fail because the benchmark has no plan."""
    doc, build, _ = _pages()
    context = {'inputs.guide_cache': True, 'inputs.build': '',
               'inputs.guide_page': 'tests/fixtures/guide-backlinks/guide.page.toon',
               'github.event_name': 'pull_request', 'github.repository': 'example/parent',
               'job.workflow_repository': 'example/parent', 'github.ref_name': 'feature',
               'github.event.repository.default_branch': 'main',
               'needs.build.outputs.guide_cache_key': 'measured-inputs',
               'steps.guide_save.outputs.saved': 'true', **changes}

    def applies(step):
        expression = step['if'].replace('always()', 'True')
        for name, value in context.items():
            expression = expression.replace(name, repr(value))
        expression = expression.replace('&&', ' and ').replace('||', ' or ')
        return eval(expression, {'__builtins__': {}}, {})

    checkout = next(s for s in build['steps'] if s.get('name') == 'Checkout guide cache helper at reusable workflow SHA')
    assert checkout['if'] == "inputs.guide_page != ''"
    plan_steps = ('Resolve guide inputs and runtime',)
    for name in plan_steps:
        assert applies(next(s for s in build['steps'] if s.get('name') == name)) is plan_expected, name
    measurement_steps = ('Checkout caller source for parent PR cache measurement',
                         'Measure verified guide restore on the parent PR',
                         'Upload parent PR guide cache measurement')
    for name in measurement_steps:
        step = next(s for s in doc['jobs']['verify']['steps'] if s.get('name') == name)
        assert applies(step) is measurement_expected, name

def test_parent_pr_cache_measurement_restores_an_isolated_checkout_without_another_browser():
    doc, build, _ = _pages()
    gate = doc['jobs']['verify']['steps']
    checkout = next(s for s in gate if s.get('name') == 'Checkout caller source for parent PR cache measurement')
    assert checkout['if'] == PARENT_GUIDE_PR + " && needs.build.outputs.guide_cache_key != '' && steps.guide_save.outputs.saved == 'true'"
    assert checkout['with'] == {'ref': '${{ github.event.pull_request.head.sha }}', 'path': '.guide-cache-fixture',
                                'persist-credentials': False}
    measure = next(s for s in gate if s.get('name') == 'Measure verified guide restore on the parent PR')
    # Missing plan/save evidence must execute the measurement check and fail, not skip green.
    assert measure['if'] == PARENT_GUIDE_PR
    assert 'continue-on-error' not in measure and '${{' not in _pages_source(measure)
    assert 'cache.TOOL_FILES' in _pages_source(measure) and "'--workspace', str(fixture)" in _pages_source(measure)
    assert 'pysaiyanweboo' not in _pages_source(measure) and 'playwright' not in _pages_source(measure)
    assert build['outputs']['guide_plan_seconds'] == '${{ steps.guide_plan.outputs.plan_seconds }}'
    assert build['outputs']['guide_plan_reason'] == '${{ steps.guide_plan.outputs.reason }}'
    artifact = next(s for s in gate if s.get('name') == 'Upload parent PR guide cache measurement')
    assert artifact['if'] == 'always() && ' + PARENT_GUIDE_PR
    assert artifact['with']['path'] == 'guide-cache-measurement.json'
    assert artifact['with']['name'] == 'guide-cache-measurement-${{ github.run_attempt }}'
    assert gate.index(measure) > next(i for i, s in enumerate(gate) if s.get('id') == 'guide_save')


@pytest.mark.parametrize('failure', ['', 'plan', 'save', 'restore'])
def test_parent_pr_cache_measurement_fails_on_missing_evidence_and_records_real_outcomes(tmp_path, failure):
    """Exercise the workflow shell boundary; the cache helper itself has separate behavioral tests."""
    doc, _, _ = _pages()
    measure = next(s for s in doc['jobs']['verify']['steps'] if s.get('name') == 'Measure verified guide restore on the parent PR')
    tools = tmp_path / '.pages-verifier'
    helper = tools / 'scripts/pages_guide_cache.py'
    helper.parent.mkdir(parents=True)
    helper.write_text(
        "import json, os, sys\nfrom pathlib import Path\n"
        "TOOL_FILES = ('.github/workflows/reusable-pages-static.yml', 'scripts/pages_guide_cache.py', 'scripts/verify_pages_artifact.py')\n"
        "def read_json(path): return json.loads(Path(path).read_text())\n"
        "if __name__ == '__main__':\n"
        "    if sys.argv[1] == 'compare':\n"
        "        assert sys.argv[-1] == 'inventory-hash'\n"
        "        print(json.dumps({'match': True})); sys.exit(0)\n"
        "    assert sys.argv[1] == 'restore'\n"
        "    assert 'GITHUB_OUTPUT' not in os.environ and 'GITHUB_ENV' not in os.environ\n"
        "    root = Path(sys.argv[sys.argv.index('--workspace') + 1])\n"
        "    assert root.name == '.guide-cache-fixture'\n"
        "    assert all((root / '.pages-verifier' / name).is_file() for name in TOOL_FILES)\n"
        "    hit = os.environ['RESTORE_HIT'] == 'true'\n"
        "    if hit:\n"
        "        (root / '_site').mkdir(parents=True)\n"
        "        (root / '_site/index.html').write_text('restored fixture')\n"
        "    print(json.dumps({'hit': hit, 'inventory_sha': 'inventory-hash', 'previous_run_id': os.environ['GITHUB_RUN_ID'], 'restore_seconds': 0.25, 'reason': 'fixture receipt outcome'}))\n",
        encoding='utf-8')
    write(tools, '.github/workflows/reusable-pages-static.yml')
    write(tools, 'scripts/verify_pages_artifact.py', '# verifier fixture\n')
    write(tmp_path, 'pages-inspection.json', json.dumps({'overlay_seconds': 8.5}))
    write(tmp_path, 'runner-temp/guide-generation/cache-plan.json', json.dumps({
        'key': 'measured-key', 'provenance': {'run_id': '123', 'run_attempt': '1', 'workflow_sha': 'a' * 40},
        'manifest': {'source': {'head': 'b' * 40}}, 'generation_seconds': 10.5}))
    write(tmp_path, '_site/index.html', 'original output must stay untouched')
    fixture = tmp_path / '.guide-cache-fixture'
    fixture.mkdir()
    runner_temp = tmp_path / 'runner-temp'
    runner_temp.mkdir(exist_ok=True)
    actions_output, actions_env = tmp_path / 'actions-output', tmp_path / 'actions-env'
    actions_output.write_text('production=true\n')
    actions_env.write_text('KEEP=original\n')
    summary = tmp_path / 'summary'
    env = {**os.environ, 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '2',
           'GITHUB_OUTPUT': str(actions_output), 'GITHUB_ENV': str(actions_env), 'GITHUB_STEP_SUMMARY': str(summary),
           'RUNNER_TEMP': str(runner_temp), 'GUIDE_CACHE_KEY': '' if failure == 'plan' else 'measured-key',
           'GUIDE_CACHE_SAVED': 'false' if failure == 'save' else 'true', 'SAVED_CACHE_KEY': 'measured-key',
           'PLAN_SECONDS': '2.0', 'SAVE_SECONDS': '0.5', 'PLAN_REASON': 'plan unavailable', 'SAVE_REASON': 'save unavailable',
           'RESTORE_HIT': 'false' if failure == 'restore' else 'true'}
    result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', _pages_command(measure)], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=20)
    assert (result.returncode == 0) is (failure == ''), result.stderr
    report = json.loads((tmp_path / 'guide-cache-measurement.json').read_text())
    assert report['mode'] == 'pr-local-roundtrip' and report['same_run'] is True
    assert report['status'] == ('unmeasured' if failure else 'success')
    assert json.loads(result.stdout) == report
    assert actions_output.read_text() == 'production=true\n' and actions_env.read_text() == 'KEEP=original\n'
    assert (tmp_path / '_site/index.html').read_text() == 'original output must stay untouched'
    assert 'not a cache hit between two workflow runs' in summary.read_text()
    if not failure:
        assert (fixture / '_site/index.html').read_text() == 'restored fixture'
        assert report['generation_attempt'] == '1' and report['measurement_attempt'] == '2'
        assert report['times_seconds']['plan'] == 2.0
        assert report['times_seconds']['generation'] == 10.5
        assert report['times_seconds']['save'] == 0.5 and report['times_seconds']['restore'] == 0.25
    else:
        assert 'reason' in report and not (fixture / '_site').exists()


def test_pages_reuses_existing_uv_and_actions_cache_without_new_browser_installs():
    doc, build, _ = _pages()
    setup = next(s for s in build['steps'] if s.get('uses', '').startswith('astral-sh/setup-uv@'))
    assert setup['with']['enable-cache'] is True and setup['with']['prune-cache'] is True
    assert setup['with']['version'] == 'latest' and setup['with']['python-version'] == '3.15'
    assert setup['with']['save-cache'] == ("${{ github.ref_name == github.event.repository.default_branch "
                                         "&& (github.event_name == 'push' || github.event_name == 'schedule') }}")
    chromium = yaml.safe_load((ROOT / '.github/actions/setup-chromium/action.yml').read_text())
    existing = {s['uses'] for s in chromium['runs']['steps'] if s.get('uses', '').startswith('actions/cache/')}
    added = {s['uses'] for job in doc['jobs'].values() for s in job.get('steps', [])
             if s.get('uses', '').startswith('actions/cache/')}
    assert added == existing
    assert not any('playwright install' in s.get('run', '') for s in build['steps'])


def test_pages_restores_existing_uv_cache_before_nested_checkout_changes_its_key():
    """setup-uv hashes dependency files recursively, including otherwise identical helper checkouts."""
    _, build, _ = _pages()
    steps = build['steps']
    setup = next(i for i, step in enumerate(steps) if step.get('uses', '').startswith('astral-sh/setup-uv@'))
    for i, step in enumerate(steps):
        if step.get('uses', '').startswith('actions/checkout@') and step.get('with', {}).get('path'):
            assert setup < i, 'nested dependencies must not invalidate the existing uv cache identity'


def test_schedule_requires_receipt_and_final_inventory_before_browser_reuse():
    doc, build, deploy = _pages()
    steps = {s.get('id', s.get('name')): s for s in build['steps']}
    gate = {s.get('id', s.get('name')): s for s in doc['jobs']['verify']['steps']}
    assert "github.event_name == 'schedule'" in steps['previous']['if']
    assert "steps.guide_restore.outputs.hit != 'true'" in steps['guide']['if']
    assert steps['guide_cache']['with']['key'] == '${{ steps.published.outputs.bundle }}'
    assert 'restore-keys' not in steps['guide_cache']['with']
    assert steps['published']['if'] == "steps.publication.outputs.cache-hit == 'true'"
    assert steps['publication']['with']['key'] == '${{ steps.previous.outputs.publication }}'
    assert 'needs.build.outputs.inventory_sha' in gate['compare']['if']
    assert "github.event_name == 'schedule'" in gate['compare']['if']
    assert "steps.compare.outputs.match == 'true'" in gate['Verify uploaded Pages artifact']['env']['REUSED_RUN']
    save = gate['Save verified guide using existing Actions cache']
    assert "steps.guide_save.outputs.saved == 'true'" in gate['bundle']['if']
    assert "steps.guide_save.outputs.key == needs.build.outputs.guide_cache_key" in gate['bundle']['if']
    assert "github.event_name == 'pull_request'" not in save['if']
    assert 'steps.guide_save.outputs.inventory_sha' in gate['bundle']['env']['SITE_SHA']
    assert deploy['needs'] == 'verify'
    assert deploy['steps'][-1]['with']['key'] == 'guide-published-v2-${{ github.run_id }}-${{ github.run_attempt }}'
    assert deploy['steps'][-1]['if'] == "needs.verify.outputs.published_bundle != '' && steps.receipt.outcome == 'success'"


@pytest.mark.parametrize('event,reused,download,inventory,expected', [
    ('schedule', 'false', 'success', 'same-site', True),
    ('schedule', 'false', 'failure', 'same-site', False),
    ('schedule', 'false', 'skipped', 'same-site', False),
    ('schedule', 'true', 'skipped', 'same-site', True),
    ('schedule', 'true', 'success', '', False),
    ('push', 'true', 'success', 'same-site', False),
    ('pull_request', 'true', 'success', 'same-site', False),
    ('workflow_dispatch', 'true', 'success', 'same-site', False),
])
def test_browser_reuse_requires_download_outcome_for_fresh_generation(event, reused, download, inventory, expected):
    """An uploaded artifact name survives a failed download; it is not fresh evidence."""
    doc, _, _ = _pages()
    gate = {s.get('id', s.get('name')): s for s in doc['jobs']['verify']['steps']}
    assert gate['generation_plan']['continue-on-error'] is True
    context = {
        'github.event_name': event,
        'needs.build.outputs.guide_reused': reused,
        'needs.build.outputs.inventory_sha': inventory,
        'needs.build.outputs.guide_plan_name': 'github-pages-1',
        'steps.generation_plan.outcome': download,
        # continue-on-error reports a successful conclusion even after a failed download.
        'steps.generation_plan.conclusion': 'success' if download == 'failure' else download,
    }
    expression = gate['compare']['if']
    for name, value in context.items():
        expression = expression.replace(name, repr(value))
    expression = expression.replace('&&', ' and ').replace('||', ' or ')
    assert eval(expression, {'__builtins__': {}}, {}) is expected


@pytest.mark.parametrize('case', [
    'valid_retry', 'static_without_plan', 'missing', 'broken_json', 'wrong_plan_key',
    'wrong_input_key', 'missing_timing', 'wrong_run', 'wrong_build_attempt', 'changed_files',
])
def test_final_comparison_requires_valid_fresh_generation_evidence(tmp_path, case):
    """Execute the actual workflow shell and helper with an identical final tar."""
    import io
    import tarfile
    from scripts import pages_guide_cache as cache

    doc, _, _ = _pages()
    compare = next(s for s in doc['jobs']['verify']['steps'] if s.get('id') == 'compare')
    assert compare['env']['PAGES_ARTIFACT_NAME'] == '${{ needs.build.outputs.artifact_name }}'
    assert compare['env']['INPUT_KEY'] == '${{ needs.build.outputs.guide_cache_key }}'
    assert compare['env']['GUIDE_REUSED'] == '${{ needs.build.outputs.guide_reused }}'
    assert '${{' not in _pages_source(compare)
    write(tmp_path, '.pages-verifier/scripts/pages_guide_cache.py',
          (ROOT / 'scripts/pages_guide_cache.py').read_text(encoding='utf-8'))
    archive = tmp_path / '.downloaded-pages/artifact.tar'
    archive.parent.mkdir()
    data = b'<html><body><main>Measured fixture</main></body></html>'
    with tarfile.open(archive, 'w') as tar:
        member = tarfile.TarInfo('index.html')
        member.size = len(data)
        member.mode = 0o644
        tar.addfile(member, io.BytesIO(data))
    inventory = hashlib.sha256(cache.canonical(cache.archive_inventory(archive))).hexdigest()
    manifest = {'schema': cache.SCHEMA, 'requires_generation': True,
                'source': {'head': 'a' * 40}, 'inputs': {'artifact_path': '_site'}}
    key = cache.PREFIX + hashlib.sha256(cache.canonical(manifest)).hexdigest()
    measured = {'schema': cache.SCHEMA, 'eligible': True, 'key': key, 'manifest': manifest,
                'generation_seconds': 0.5, 'provenance': {'run_id': '123', 'run_attempt': '1'}}
    if case == 'wrong_plan_key':
        measured['key'] = cache.PREFIX + 'f' * 64
    elif case == 'missing_timing':
        measured.pop('generation_seconds')
    elif case == 'wrong_run':
        measured['provenance']['run_id'] = '122'
    runner_temp = tmp_path / 'runner-temp'
    runner_temp.mkdir()
    if case not in ('missing', 'static_without_plan'):
        write(runner_temp, 'guide-generation/cache-plan.json',
              '{broken' if case == 'broken_json' else json.dumps(measured))
    output = tmp_path / 'actions-output'
    env = {**os.environ, 'RUNNER_TEMP': str(runner_temp), 'GITHUB_OUTPUT': str(output),
           'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '2',
           'PAGES_ARTIFACT_NAME': 'github-pages-2' if case == 'wrong_build_attempt' else 'github-pages-1',
           'INVENTORY_SHA': '0' * 64 if case == 'changed_files' else inventory,
           'INPUT_KEY': cache.PREFIX + 'f' * 64 if case == 'wrong_input_key' else key,
           'GUIDE_REUSED': 'true' if case == 'static_without_plan' else 'false'}
    result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', _pages_command(compare)], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    expected = case in ('valid_retry', 'static_without_plan')
    assert json.loads(result.stdout)['match'] is expected
    assert f'match={str(expected).lower()}' in output.read_text().splitlines()
    # Missing evidence leaves the normal browser verification enabled, without failing the job.
    setup = next(s for s in doc['jobs']['verify']['steps'] if s.get('uses', '').startswith('astral-sh/setup-uv@'))
    assert setup['if'] == "inputs.guide_page != '' && steps.compare.outputs.match != 'true'"


def test_scheduled_cache_observation_is_evidence_only_and_uses_existing_artifact():
    doc, build, _ = _pages()
    gate = doc["jobs"]["verify"]
    observe = next(s for s in gate["steps"] if s.get("name") == "Record actual scheduled guide cache outcome")
    assert observe["if"] == "always() && github.event_name == 'schedule' && inputs.guide_page != ''"
    assert observe["continue-on-error"] is True
    assert "pages_guide_cache.py observe" in observe["run"] and "python3 -S" in observe["run"]
    assert "pages-inspection.json" in observe["run"]
    assert "guide-cache-observation.json" in observe["run"]
    assert "needs.build.outputs.guide_reused" in observe["env"]["GUIDE_REUSED"]
    assert "steps.compare.outputs.match" in observe["env"]["FINAL_MATCH"]
    assert "steps.guide_save.outputs.saved" in observe["env"]["BUNDLE_SAVED"]
    for phase in ("PLAN", "GENERATION", "RESTORE", "COMPARE"):
        assert observe["env"][phase + "_SECONDS"].startswith("$")
    assert "steps.guide.outputs.generation_seconds" in build["outputs"]["guide_generation_seconds"]
    assert "steps.guide_restore.outputs.restore_seconds" in build["outputs"]["guide_restore_seconds"]
    report = next(s for s in gate["steps"] if s.get("name") == "Upload Pages inspection report")
    assert gate["steps"].index(observe) < gate["steps"].index(report)
    assert report["if"] == "always()"
    assert set(doc["jobs"]) == {"build", "verify", "deploy"}
    assert gate["permissions"] == {"contents": "read"}


def test_follow_main_failure_routes_attempt_scoped_candidate_evidence_to_shared_collector():
    caller = yaml.safe_load((ROOT / ".github/workflows/update-readme-stats.yml").read_text())
    shared = yaml.safe_load((ROOT / ".github/workflows/reusable-follow-main.yml").read_text())
    producer = caller["jobs"]["follow-main"]
    collector = caller["jobs"]["failure-identity"]
    assert producer["uses"] == "./.github/workflows/reusable-follow-main.yml"
    assert producer["with"]["junit-report"] is True
    assert '--junitxml="$RUNNER_TEMP/follow-main-junit.xml"' in producer["with"]["check"]
    assert collector["needs"] == ["follow-main"]
    failed = "${{ contains(needs.*.result, 'failure') }}"
    assert collector["if"] == "${{ !cancelled() && contains(needs.*.result, 'failure') }}"
    assert collector["uses"] == "./.github/workflows/reusable-junit-identity.yml"
    assert collector["permissions"] == {"contents": "read", "actions": "read"}
    assert collector["with"]["producer-failed"] == failed
    assert collector["with"]["commit-sha"] == "${{ needs.follow-main.outputs.tested-commit-sha }}"
    assert "github.run_attempt" in collector["with"]["expected-reports"]
    assert "github.run_attempt" in collector["with"]["output-artifact"]
    job = shared["jobs"]["follow-main"]
    assert job["outputs"]["tested_commit_sha"] == "${{ steps.gate.outputs.tested_commit_sha }}"
    upload = next(s for s in job["steps"] if s.get("name") == "Preserve candidate JUnit")
    assert upload["if"] == "${{ !cancelled() && inputs.junit-report && (failure() || steps.gate.outputs.tested_commit_sha != '') }}"
    assert upload["with"]["name"] == "junit-follow-main-${{ github.run_attempt }}"
    assert upload["with"]["path"] == "${{ runner.temp }}/follow-main-junit.xml"
    assert upload["with"]["if-no-files-found"] == "warn"

def test_parent_child_audit_automatically_hands_off_failed_non_junit_lanes():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load(
        (root / ".github/workflows/vendor-parent-child-ci.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    jobs = workflow["jobs"]
    handoff = jobs["failure-handoff"]
    assert set(handoff["needs"]) == set(jobs) - {"failure-handoff"}
    assert handoff["if"] == "${{ !cancelled() && contains(needs.*.result, 'failure') }}"
    assert handoff["uses"] == "./.github/workflows/reusable-junit-identity.yml"
    assert handoff["permissions"] == {"contents": "read", "actions": "read"}
    assert handoff["with"] == {
        "log-only": "true", "expected-reports": "[]",
        "output-artifact": "parent-child-audit-failure",
        "producer-failed": "${{ contains(needs.*.result, 'failure') }}",
        "commit-sha": "${{ github.sha }}",
    }
    assert workflow["on"]["schedule"] == [{"cron": "0 7 * * *"}]
    assert jobs["autofix"]["permissions"] == {"contents": "write"}


def test_pages_transport_uses_only_original_inspection_and_observation_after_upload():
    doc, build, deploy = _pages()
    gate = doc["jobs"]["verify"]["steps"]
    by_id = {step.get("id"): step for step in gate}
    raw, fetch = by_id["inspection_upload"], by_id["talkcompress"]
    upload = next(step for step in gate if step.get("name") == "Preserve optional Pages evidence transport")
    assert gate.index(raw) < gate.index(fetch)
    assert raw["with"]["path"].splitlines() == ["pages-inspection.json", "guide-cache-observation.json"]
    assert "steps.inspection_upload.outcome == 'success'" in fetch["if"]
    assert fetch["with"]["ref"] == "main"
    assert fetch["with"]["persist-credentials"] is False
    for name, source in (("inspection", "pages-inspection.json"), ("observation", "guide-cache-observation.json")):
        step = by_id["pack_" + name]
        assert f"hashFiles('{source}') != ''" in step["if"]
        assert "steps.talkcompress.outcome == 'success'" in step["if"]
        assert f"--input {source}" in step["run"] and "--require-zlib-saving" in step["run"]
        assert "--fine-grained" in step["run"]
        assert step["continue-on-error"] is True and step["timeout-minutes"] == 1
    assert upload["with"]["path"].splitlines() == [".pages-transport/inspection.packet.json", ".pages-transport/observation.packet.json"]
    assert upload["with"]["name"] == "pages-inspection-transport-${{ needs.build.outputs.artifact_name }}-${{ github.run_attempt }}"
    assert upload["with"]["include-hidden-files"] is True
    assert fetch["continue-on-error"] is upload["continue-on-error"] is True
    assert not any("talkcompress" in step.get("run", "").lower() for step in build["steps"] + deploy["steps"])
    assert doc["jobs"]["verify"]["permissions"] == {"contents": "read"}


def test_pages_moved_stages_are_direct_commands_and_cache_identity_includes_them():
    from scripts import pages_guide_cache
    doc, build, deploy = _pages()
    assert "scripts/pages_workflow.sh" in pages_guide_cache.TOOL_FILES
    expected = {"guide", "compare", "verify", "overlay", "save", "bundle", "measure", "receipt"}
    stages = {_pages_stage(step) for job in doc["jobs"].values() for step in job["steps"]
              if "pages_workflow.sh" in step.get("run", "")}
    assert stages == expected
    for stage in stages:
        assert f"# BEGIN {stage}\n" in PAGES_RUNNER.read_text()
    caller = (ROOT / ".github/workflows/pages.yml").read_text()
    assert caller.count("- scripts/pages_workflow.sh") == 2
    assert "bash scripts/pages_workflow.sh parent-tests" in caller
    assert "bash scripts/pages_workflow.sh parent-smoke" in caller
    validation = PAGES_RUNNER.read_text().split("# BEGIN parent-tests\n", 1)[1].split("# END parent-tests", 1)[0]
    assert "uv run --locked --only-group pages --only-group observe python -m unittest discover -s tests -p test_audit_pages.py" in validation
    assert all(f"uv run --locked --only-group pages python -m unittest discover -s tests -p test_{name}.py" in validation
               for name in ("ci_status", "unified_operations"))
    assert "pages-check" not in validation
    receipt = next(step for step in deploy["steps"] if step.get("id") == "receipt")
    assert "steps.receipt_tools.outcome == 'success'" in receipt["if"]
    checkout = next(step for step in deploy["steps"] if step.get("id") == "receipt_tools")
    assert checkout["with"]["ref"] == "${{ job.workflow_sha }}"
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["sparse-checkout"] == "scripts/pages_workflow.sh"
    assert deploy["steps"][-1]["if"].endswith("steps.receipt.outcome == 'success'")
    result = subprocess.run(["bash", "-n", str(PAGES_RUNNER)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_follow_main_optional_transport_preserves_the_safe_push_and_original_evidence():
    shared = yaml.safe_load((ROOT / ".github/workflows/reusable-follow-main.yml").read_text())
    steps = shared["jobs"]["follow-main"]["steps"]
    assert shared[True]["workflow_call"]["inputs"]["before"]["default"] == ""
    assert steps[0]["with"]["fetch-depth"] == "${{ inputs.before != '' && '0' || '1' }}"
    by_id = {step.get("id"): step for step in steps}
    assert by_id["follow"]["env"]["BEFORE"] == "${{ inputs.before }}"
    assert by_id["gate"]["env"]["BEFORE"] == "${{ inputs.before }}"
    raw = by_id["original_evidence"]
    fetch = by_id["talkcompress"]
    audit, plan = by_id["pack_audit"], by_id["pack_plan"]
    upload = next(step for step in steps if step.get("name") == "Preserve optional follow-main transport")
    assert steps.index(by_id["gate"]) < steps.index(by_id["evidence"]) < steps.index(raw) < steps.index(fetch)
    assert raw["if"] == "always()" and raw["with"]["name"] == "follow-main-evidence"
    assert raw["with"]["path"].splitlines() == [
        "${{ runner.temp }}/follow-main-audit.json", "${{ runner.temp }}/follow.json",
        "${{ runner.temp }}/follow-main-source.txt", "${{ runner.temp }}/follow-main-tool-sha.txt",
        "${{ runner.temp }}/follow-main-workflows.patch", "${{ runner.temp }}/follow-main-before.json",
        "${{ runner.temp }}/follow-main-attempts/"]
    assert "steps.original_evidence.outcome == 'success'" in fetch["if"]
    assert fetch["with"]["ref"] == "main"
    assert fetch["with"]["repository"] == "myon-bioinformatics/TalkCompress"
    assert fetch["with"]["persist-credentials"] is False
    assert fetch["with"]["sparse-checkout"].splitlines() == [
        "talkcompress.py", "RulePeerCodec/snapshot_delta.py", "RulePeerCodec/json_lexicon.py",
        "RulePeerCodec/json_packet.py"]
    for step, source, output, producer in ((audit, "follow-main-audit.json", "audit", "evidence"),
                                           (plan, "follow.json", "plan", "follow")):
        assert f"steps.{producer}.outcome == 'success'" in step["if"]
        assert "steps.talkcompress.outcome == 'success'" in step["if"]
        assert "talkcompress.py pack-json --mode encode" in step["run"]
        assert f'--input "$RUNNER_TEMP/{source}"' in step["run"]
        assert f"--output .follow-main-transport/{output}.packet.json" in step["run"]
        assert "--require-zlib-saving" in step["run"] and "--fine-grained" in step["run"]
    assert upload["with"]["path"].splitlines() == [
        ".follow-main-transport/audit.packet.json", ".follow-main-transport/plan.packet.json"]
    assert upload["with"]["name"] == "follow-main-transport-${{ github.run_attempt }}"
    assert upload["with"]["include-hidden-files"] is True
    for step in (fetch, audit, plan, upload):
        assert step["continue-on-error"] is True and step["timeout-minutes"] == 1
        assert "!cancelled()" in step["if"] and "env" not in step
    assert "hashFiles('.follow-main-transport/audit.packet.json', '.follow-main-transport/plan.packet.json') != ''" in upload["if"]
    assert shared["permissions"] == shared["jobs"]["follow-main"]["permissions"] == {"contents": "write"}
    assert "workflow_dispatch:" not in (ROOT / ".github/workflows/reusable-follow-main.yml").read_text()


def test_wrapper_coverage_is_in_primary_ci_without_retired_duplicate_lane():
    assert not (WORKFLOWS / "workflow-wrapper-tests.yml").exists()
    primary = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    steps = primary["jobs"]["pytest"]["steps"]
    assert any("py_compile" in s.get("run", "") and "gh_ops.py" in s["run"] for s in steps)
    # The whole suite still runs once: the long files beside the rest, every test file in exactly one of the two.
    suite = next(s for s in steps if s.get("name") == "Run tests with JUnit")
    # 🐺 Err-o-RoadRunner's sentinel wraps the suite and returns pytest's exit code; the propositions are declared on the command.
    rest = suite["run"].split(" -- ")[1].split()
    long = next(s for s in steps if s.get("id") == "pytest_long")
    files = [a for a in long["run"].split() if a.startswith("tests/")]
    assert long["background"] is True and "if" not in long and len(set(files)) == len(files) >= 1
    assert all((ROOT / f).is_file() for f in files)
    assert long["run"].split() == ["uv", "run", "pytest", "-q", *files, "--junitxml=reports/junit-long.xml"]
    assert rest == ["uv", "run", "pytest", "-q", *(f"--ignore={f}" for f in files), "--junitxml=reports/junit.xml"]
    assert steps[steps.index(long) + 2] == {"wait": "pytest_long"}
    assert steps.index(long) + 2 < next(i for i, s in enumerate(steps) if "upload-artifact" in s.get("uses", ""))
    assert set(suite) == {"name", "run"} and steps[steps.index(suite) - 1] is long
    # 🎭 The shared action gates that observation once the long files have joined, and keeps it (PythDRagoras judges).
    # Not junit-*: the collector's expected reports and the reports/ artifact stay as they are.
    wired = fleet_check.sentinel_gate(fleet_check.workflow_job(ROOT, "pytest"), " ".join(rest), timeout=600, silence=300,
                                      deps=".rfp-deps", junit="reports/junit.xml", runner="python -S",
                                      action="./.github/actions/sentinel")
    gate = steps[steps.index(suite) + 2]
    assert gate["name"] == wired["gate"].splitlines()[0].removeprefix("name: ") and set(gate) == {"name", "if", "uses", "with"}
    fetch = next(s for s in steps if s.get("name") == "Fetch the sentinel and its gate providers")
    assert fetch["name"] == wired["fetch"].splitlines()[0].removeprefix("name: ") and steps.index(fetch) < steps.index(long)
    for event in ("push", "pull_request"):
        assert ".github/actions/sentinel/**" in primary.get("on", primary.get(True))[event]["paths"]


def test_shared_sentinel_action_fetches_main_providers_and_gates_the_callers_observation():
    action = yaml.safe_load((ROOT / ".github/actions/sentinel/action.yml").read_text(encoding="utf-8"))
    assert action["runs"]["using"] == "composite" and action["inputs"]["stage"]["required"] is True
    assert {k: v.get("default") for k, v in action["inputs"].items()} == {
        "stage": None, "path": "build/sentinel-deps", "observation": "build/sentinel", "scope": "", "artifact": "",
        "nagoyaction-ref": "main", "pythdragoras-path": ""}
    steps = action["runs"]["steps"]
    sparse = {"Err-o-RoadRunner": ["/erroroadrunner.py", "/errlib/", "/pyproject.toml"],
              "NagoyAction": ["/nagoyaction.py", "/nagoyalib/__init__.py", "/nagoyalib/role_tests.py",
                              "/nagoyalib/parallel.py", "/vendor/cli_args.py"],
              "ONTO": ["/onto.py"], "PythDRagoras": ["/pythlib/conditions.py"], "SakAnalytics": ["/sakalib/metrics.py"]}
    for fetched, (repository, files) in zip(steps[:5], sparse.items(), strict=True):
        assert fetched["uses"].startswith("actions/checkout@")
        # 📌 The gate follows main unless the caller pins it; a caller that staged PythDRagoras itself skips this fetch.
        ref = "${{ inputs.nagoyaction-ref }}" if repository == "NagoyAction" else "main"
        assert fetched["if"] == "inputs.stage == 'fetch'" + (" && inputs.pythdragoras-path == ''" if repository == "PythDRagoras" else "")
        assert fetched["with"] == {
            "repository": f"myon-bioinformatics/{repository}", "ref": ref,
            "path": "${{ inputs.path }}/" + repository.lower().replace("-", ""), "persist-credentials": False,
            "sparse-checkout": "".join(f"{f}\n" for f in files), "sparse-checkout-cone-mode": False}
    gate, kept = steps[5:]
    assert gate["if"] == "inputs.stage == 'gate'" and gate["shell"] == "bash" and "continue-on-error" not in gate
    # Inputs reach the shell as environment values, never as script text.
    assert gate["env"] == {"SENTINEL_DEPS": "${{ inputs.path }}", "SENTINEL_OBSERVATION": "${{ inputs.observation }}",
                           "SENTINEL_SCOPE": "${{ inputs.scope }}",
                           "SENTINEL_PYTH": "${{ inputs.pythdragoras-path || format('{0}/pythdragoras', inputs.path) }}"} and "${{" not in gate["run"]
    assert gate["run"].split() == [
        "python", "-S", '"$SENTINEL_DEPS/nagoyaction/nagoyaction.py"', "role-report",
        '"$SENTINEL_OBSERVATION/sentinel-facts.json"',
        "--observation", '"run=$SENTINEL_OBSERVATION/sentinel-facts.json"', "--scope", '"$SENTINEL_SCOPE"',
        "--onto-source", '"$SENTINEL_DEPS/onto/onto.py"',
        "--pyth-source", '"$SENTINEL_PYTH/pythlib/conditions.py"',
        "--saka-source", '"$SENTINEL_DEPS/sakanalytics/sakalib/metrics.py"',
        "--report", '"$SENTINEL_OBSERVATION/role-report.json"']
    # A failed gate still leaves the observation behind.
    assert kept["if"] == "${{ !cancelled() && inputs.stage == 'gate' }}" and "continue-on-error" not in kept
    assert kept["uses"].startswith("actions/upload-artifact@")
    assert kept["with"] == {"name": "${{ inputs.artifact }}", "path": "${{ inputs.observation }}/",
                            "if-no-files-found": "error", "retention-days": 14}


def test_adopted_action_lockfile_generator_step_stays_retired():
    assert "Verify adopted action lockfile with official generator" not in (WORKFLOWS / "actionlint.yml").read_text()


def test_launcher_catalog_network_lane_does_not_repeat_entire_suite():
    primary = yaml.load((WORKFLOWS / "ci.yml").read_text(), Loader=yaml.BaseLoader)
    lane = primary["jobs"]["py-launch-catalog-network"]
    step = next(s for s in lane["steps"] if "Verify the py_launch" in s.get("name", ""))
    assert step["run"] == "uv run --only-group pytest-only pytest -q -m network tests/test_py_launch_catalog.py"
    assert step["continue-on-error"] == "${{ github.event_name == 'pull_request' }}"
    assert "for attempt" not in step["run"]
    assert "def _retry_transient_public_fetch(" in (ROOT / "tools/vendor_sync.py").read_text()


def test_action_uses_lane_runs_nagoyaction_strict_on_main_and_schedule():
    workflow = yaml.load((WORKFLOWS / "actionlint.yml").read_text(), Loader=yaml.BaseLoader)
    for event in ("pull_request", "push"):
        paths = workflow["on"][event]["paths"]
        assert ".github/workflows/**" in paths and "templates/*.workflow.yml" in paths
    assert "schedule" in workflow["on"] and workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["action-uses"]
    steps = {s["name"]: s for s in job["steps"] if "name" in s}
    owner = steps["Check out NagoyAction (uses policy owner)"]["with"]
    assert owner["repository"] == "myon-bioinformatics/NagoyAction" and owner["ref"] == "main"
    style = steps["Check action pin style"]
    strict = steps["Verify release hashes on main and schedule"]
    warn = steps["Report release hash drift before integration"]
    assert style["run"] == "python3 -S .nagoyaction/nagoyaction.py uses --root ." and "if" not in style
    assert strict["run"] == style["run"] + " --check-hashes" and warn["run"] == strict["run"] + " --warn"
    assert strict["if"] == "${{ github.event_name == 'schedule' || (github.event_name == 'push' && github.ref == 'refs/heads/main') }}"
    assert warn["if"] == "${{ github.event_name != 'schedule' && (github.event_name != 'push' || github.ref != 'refs/heads/main') }}"
    assert strict["env"] == warn["env"] == {"GITHUB_TOKEN": "${{ github.token }}"}
    assert workflow["jobs"]["actionlint"]["with"]["enforce-rfp"] == "true"
    assert job["steps"][0]["with"]["persist-credentials"] == "false"
    assert "env" not in job and "permissions" not in job


def test_parent_workflows_use_shared_tools_without_legacy_setup_python_or_raw_apt():
    live = (ROOT / ".github/workflows/live-pages-guide-smoke.yml").read_text(encoding="utf-8")
    assert "actions/setup-python@" not in live
    assert "pip install" not in live
    assert "astral-sh/setup-uv@" in live
    assert "uv run --no-project --with playwright==1.64.0" in live

    browser = (ROOT / ".github/workflows/browser-evidence.yml").read_text(encoding="utf-8")
    assert "sudo apt-get" not in browser
    assert "myon-bioinformatics/CaChereCyCle" in browser
    assert "nano_apt.py --list ci/apt-fonts.txt --install --strict" in browser
    assert (ROOT / "ci/apt-fonts.txt").is_file()

    pin = (ROOT / ".github/workflows/reusable-parent-pin-check.yml").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com" not in pin
    assert "curl " not in pin
    assert "--from-env --root-prefix consumer" in pin


def test_parent_pin_check_from_env_and_vendor_fleet_plan_out(tmp_path, monkeypatch):
    import json
    import os
    import subprocess
    import sys

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "README.md").write_text("clean\n", encoding="utf-8")
    env = dict(
        os.environ,
        PARENT_REPOSITORY="myon-bioinformatics/myon-bioinformatics",
        CHECK_ROOT=".",
        EXCLUDE_GLOBS="tests/**\n\ndocs/**",
        SKIP_DEFAULT_EXCLUDES="false",
        RUN_FLEET="false",
    )
    done = subprocess.run(
        [sys.executable, "-S", str(ROOT / "tools/parent_pin_check.py"),
         "--from-env", "--root-prefix", str(consumer), "--skip-api"],
        cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr

    out_plan = tmp_path / "reports/plan.json"
    done_plan = subprocess.run(
        [sys.executable, "-S", str(ROOT / "tools/vendor_fleet_plan.py"), "--out", str(out_plan)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert done_plan.returncode == 0, done_plan.stderr
    assert out_plan.is_file()
    assert "Registration statuses:" in done_plan.stdout
    assert json.loads(out_plan.read_text(encoding="utf-8"))["schema"] == "vendor-fleet-plan/1"

    summary = tmp_path / "summary.md"
    out_graph = tmp_path / "reports/graph.json"
    done_graph = subprocess.run(
        [sys.executable, "-S", str(ROOT / "tools/vendor_fleet_plan.py"), "graph",
         "--check", "--format", "markdown", "--out", str(out_graph), "--github-summary"],
        cwd=ROOT, env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
        capture_output=True, text=True, check=False,
    )
    assert done_graph.returncode == 0, done_graph.stderr
    assert out_graph.is_file() and summary.is_file() and summary.read_text(encoding="utf-8").strip()


def test_follow_main_checks_agents_drift_on_the_callers_hourly_cron():
    shared = yaml.safe_load((ROOT / ".github/workflows/reusable-follow-main.yml").read_text())
    assert shared[True]["workflow_call"]["inputs"]["agents-check-cron"]["default"] == ""
    drift, follow = shared["jobs"]["agents-drift"], shared["jobs"]["follow-main"]
    assert drift["permissions"] == {"contents": "read"}
    outputs = shared[True]["workflow_call"]["outputs"]
    assert outputs["result-commit-sha"]["value"] == "${{ jobs.follow-main.outputs.result_commit_sha || jobs.agents-drift.outputs.result_commit_sha }}"
    # 📜 a failed drift check still follows (fail open); only an explicit "false" skips
    assert follow["needs"] == "agents-drift"
    assert follow["if"] == "${{ !cancelled() && needs.agents-drift.outputs.follow != 'false' }}"
    assert drift["steps"][-1]["run"] == 'bash "$FOLLOW_MAIN_TOOLS/scripts/follow_main_workflow.sh" agents-drift'
    assert "templates/agents" in drift["steps"][-2]["run"]


def test_follow_main_agents_drift_only_skips_an_unchanged_template_on_the_check_cron(tmp_path):
    tools = tmp_path / "parent"
    (tools / "templates/agents").mkdir(parents=True)
    (tools / "templates/agents/Repo.md").write_text("same\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("same\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "t"], cwd=repo, check=True)

    def follow(event, schedule):
        out = tmp_path / "out"
        out.write_text("")
        env = {**os.environ, "GITHUB_EVENT_NAME": event, "SCHEDULE": schedule, "CHECK_CRON": "7 0-6 * * *",
               "REPO_NAME": "Repo", "FOLLOW_MAIN_TOOLS": str(tools), "GITHUB_OUTPUT": str(out),
               "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
        subprocess.run(["bash", str(ROOT / "scripts/follow_main_workflow.sh"), "agents-drift"],
                       cwd=repo, env=env, check=True)
        return out.read_text().strip()

    unchanged = follow("schedule", "7 0-6 * * *").splitlines()
    assert unchanged[-1] == "follow=false" and unchanged[0].startswith("result_commit_sha=")   # 📜 callers see an unchanged checkout
    assert follow("schedule", "7 7 * * *") == "follow=true"
    assert follow("push", "") == "follow=true"
    (tools / "templates/agents/Repo.md").write_text("moved\n")
    assert follow("schedule", "7 0-6 * * *") == "follow=true"


def test_explicit_inventory_includes_workflows_from_interrupted_push(repo, tmp_path):
    result, files, _ = select(repo, tmp_path, EVENT_NAME="push", EXPLICIT_PATHS="*")
    assert result.returncode == 0, result.stderr
    assert files == [".github/workflows/existing.yml"]


def test_push_selection_since_success(repo, tmp_path, monkeypatch, capsys):
    import runpy

    action = ROOT / ".github/actions/classify-changes"
    base = git(repo, "rev-parse", "HEAD")
    write(repo, "world/test.py")
    before = commit(repo)
    write(repo, "front/test.py")
    head = commit(repo)
    monkeypatch.chdir(repo)
    path = ".github/workflows/ci.yml"
    for key, value in dict(GITHUB_REPOSITORY="owner/site", GITHUB_REF="refs/heads/main",
                           GITHUB_WORKFLOW_REF=f"owner/site/{path}@refs/heads/main",
                           PUSH_BEFORE_SHA=before, PUSH_HEAD_SHA=head).items():
        monkeypatch.setenv(key, value)
    adapter = runpy.run_path(str(action / "push_base.py"))
    ghi = runpy.run_path(str(ROOT / "vendor/gh_identity.py"))
    runs = [dict(id=i, run_attempt=1, workflow_id=10, event="push", head_branch="main",
                 head_sha=sha, status="completed", conclusion=conclusion)
            for i, (sha, conclusion) in enumerate(
                [(before, "cancelled"), (before, "failure"), (base, "success")], 1)]
    responses = [{"path": path, "id": 10}, {"workflow_runs": runs}]
    with patch.dict(adapter["main"].__globals__, run_path=lambda _: ghi):
        token = ghi["_REQUEST"].set(Mock(side_effect=responses))
        try:
            adapter["main"]()
        finally:
            ghi["_REQUEST"].reset(token)
    baseline = capsys.readouterr().out.strip()
    assert baseline == base
    for change in ({"event": "pull_request"}, {"head_branch": "other"}, {"head_sha": head},
                   {"head_sha": "bad"}, {"status": "in_progress"}):
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            adapter["push_base"]({"workflow_path": path, "runs": [runs[-1] | change]},
                                 path, "main", before, head)
    # Exercise the real classifier and Git diff with a controlled history lookup: a downloaded action
    # whose push_base.py is replaced, since the real one asks GitHub.
    downloaded = tmp_path / "downloaded-parent"
    stub = downloaded / ".github/actions/classify-changes"
    stub.mkdir(parents=True)
    (stub / "classify.py").write_bytes((action / "classify.py").read_bytes())
    (downloaded / "vendor").mkdir()
    (downloaded / "vendor/pythdragoras_conditions.py").write_bytes((ROOT / "vendor/pythdragoras_conditions.py").read_bytes())
    (stub / "push_base.py").write_text(f"def main():\n    print('{baseline}')\n")
    out = tmp_path / "output"
    env = dict(os.environ, GITHUB_OUTPUT=str(out), RUNNER_TEMP=str(tmp_path), ACTION_PATH=str(stub),
               SUITE_PATHS='{"world":["world/"],"front":["front/"]}', FORCE_HEAVY_PATHS="",
               EVENT_NAME="push", PUSH_FORCED="false", SELECT_PUSH="true")
    subprocess.run(["bash", "-c", classifier_script()], env=env, check=True)
    assert 'selected_suites=["front","world"]' in out.read_text()
    assert "run_all=false" in out.read_text()
    for broken in ("def main():\n    raise SystemExit(1)\n", "def main():\n    print('not a sha')\n"):
        out.unlink()
        (stub / "push_base.py").write_text(broken)
        subprocess.run(["bash", "-c", classifier_script()], env=env, check=True)
        assert "run_all=true" in out.read_text() and "workflow_changed=true" in out.read_text()


def test_broken_interpreter_fails_the_step_and_claims_nothing(tmp_path):
    result, values = classify(tmp_path, ['docs/guide.md'], broken_interpreter=True)
    assert result.returncode != 0 and values == {}


def test_classifier_gates_are_three_valued_and_unknown_stays_open(tmp_path):
    import random
    import runpy

    module = runpy.run_path(str(ROOT / '.github/actions/classify-changes/classify.py'))
    judge, count, declared = module['judge'], module['classify'], module['OUTPUTS']
    compare = runpy.run_path(str(ROOT / 'vendor/pythdragoras_conditions.py'))['compare_condition']
    open_values = {name: str(unknown).lower() for name, (_, unknown) in declared.items()}
    assert open_values == dict(docs_only='false', product_changed='true', workflow_changed='true')
    # Nothing observed, or a judge that cannot be loaded: every verdict is unknown and every gate stays open.
    assert judge({}) == judge(dict(outside_docs=None, product=None, workflows=None)) == open_values
    for name, (condition, _) in declared.items():
        assert compare({}, condition) is None and compare({condition['col']: None}, condition) is None
    # The boundary is the count itself: 0 and 1 decide, and each condition is read exactly at its edge.
    assert judge(dict(outside_docs=0, product=0, workflows=0)) == dict(
        docs_only='true', product_changed='false', workflow_changed='false')
    assert judge(dict(outside_docs=1, product=1, workflows=1)) == dict(
        docs_only='false', product_changed='true', workflow_changed='true')
    assert judge(dict(outside_docs=0, product=None, workflows=0))['product_changed'] == 'true'
    # An empty diff shows nothing: its counts are unknown, not zero.
    assert count([], [], [])[0] == dict(outside_docs=None, product=None, workflows=0)
    assert count([], ['*.py'], [])[0] == dict(outside_docs=None, product=None, workflows=None)
    # Random diffs: the three gates always agree with a direct reading of the paths.
    rng = random.Random(20261226)
    pool = ['docs/a.md', 'README.md', 'notes.rst', 'tool.py', 'lib/x.py', '.github/workflows/ci.yml',
            '.github/workflows/vendor-child-ci.yml', 'templates/parent-pr.ref.json', 'docs/x.py', 'a\nb.md']
    docs = {'docs/a.md', 'README.md', 'notes.rst', 'docs/x.py'}
    governance = {'.github/workflows/vendor-child-ci.yml', 'templates/parent-pr.ref.json'}
    for _ in range(200):
        files = rng.sample(pool, rng.randint(1, len(pool)))
        verdict = judge(count(files, [], [])[0])
        assert verdict['docs_only'] == str(all(f in docs for f in files)).lower()
        assert verdict['product_changed'] == str(any(f not in docs | governance for f in files)).lower()
        assert verdict['workflow_changed'] == str(any(f.startswith('.github/workflows/') for f in files)).lower()


def test_consolidated_document_changes_trigger_existing_checks():
    """Documentation-only changes must still exercise the exact data and npm contracts."""
    for name, required in (
        ("ci.yml", {"docs/cross-repository-use-cases.md", "docs/tooling-policy.md"}),
        ("npm-git-package.yml", {"docs/tooling-policy.md"}),
        ("pages.yml", {"docs/audit-pages.md"}),
    ):
        workflow = yaml.load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        triggers = workflow["on"]
        for event in ("pull_request", "push"):
            paths = triggers[event]["paths"]
            assert required <= set(paths)
            assert "docs/npm-git-source-migration.md" not in paths


# ═══ · reusable evidence commit ═══════════════════════════════════════════════════════════════════════
# reusable-evidence-commit.yml: the only write-capable job commits named artifact files through gh_ops, default branch only.

def test_reusable_evidence_commit_writes_only_through_gh_ops_on_the_default_branch():
    doc = yaml.safe_load((ROOT / ".github/workflows/reusable-evidence-commit.yml").read_text(encoding="utf-8"))
    assert doc["permissions"] == {}
    assert set(doc[True]["workflow_call"]["inputs"]) == {"artifact", "artifact_secondary", "files", "artifact_source_sha", "gif", "receipt", "record", "prepare", "node", "message"}
    record, job = doc["jobs"]["record"], doc["jobs"]["commit"]
    # 🎞️ Recording runs the caller's code read-only; only the commit job can write, and never on a pull request.
    assert record["permissions"] == {"contents": "read"} and job["permissions"] == {"contents": "write"}
    for gate in (record["if"], job["if"]):
        assert "default_branch" in gate and "github.event_name != 'pull_request'" in gate
    assert job["needs"] == "record" and "inputs.gif == ''" in job["if"]
    shot = record["steps"][-2]["run"]
    assert "evidence-gif" in shot and '--plan "$RECEIPT"' in shot and "git push" not in shot
    assert record["steps"][-1]["with"]["path"] == "${{ runner.temp }}/evidence/"
    tools = job["steps"][0]["with"]
    assert tools["ref"] == "${{ job.workflow_sha }}" and tools["persist-credentials"] is False
    assert set(tools["sparse-checkout"].split()) == {"tools/gh_ops.py", "vendor/cli_args.py", "vendor/gh_identity.py"}
    refuse, primary, secondary = job["steps"][-6:-3]
    assert all(guard in refuse["if"] for guard in ("inputs.artifact_secondary != ''", "inputs.gif != ''", "inputs.artifact == ''", "inputs.artifact == inputs.artifact_secondary"))
    assert refuse["run"] == "exit 1"
    assert primary["with"]["path"] == "${{ runner.temp }}/evidence"
    assert secondary["uses"] == primary["uses"]
    assert secondary["if"] == "${{ inputs.artifact_secondary != '' }}"
    assert secondary["with"] == {"name": "${{ inputs.artifact_secondary }}", "path": "${{ runner.temp }}/evidence-secondary"}
    direct, artifact, guarded = job["steps"][-3:]
    assert "format('{0}={0} {1}={1}', inputs.gif, inputs.receipt)" in direct["env"]["FILES"]
    for writer in (direct, artifact, guarded):
        run = writer["run"]
        assert "commit-files" in run and "--allow-default-branch --write" in run and "git push" not in run

def test_reusable_evidence_commit_guards_direct_recording_and_opt_in_artifacts():
    workflow = ROOT / ".github/workflows/reusable-evidence-commit.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["commit"]["steps"]
    direct, artifact, guarded = steps[-3:]
    assert direct["if"] == "${{ inputs.gif != '' }}"
    assert direct["env"]["FILES"] == "${{ format('{0}={0} {1}={1}', inputs.gif, inputs.receipt) }}"
    assert "--expect-head \"$GITHUB_SHA\"" in direct["run"]
    assert "--skip-if-head-moved" in direct["run"]
    assert artifact["if"] == "${{ inputs.gif == '' && inputs.artifact_source_sha == '' }}"
    assert guarded["if"] == "${{ inputs.gif == '' && inputs.artifact_source_sha != '' }}"
    assert artifact["env"]["FILES"] == guarded["env"]["FILES"] == "${{ inputs.files }}"
    assert guarded["env"]["ARTIFACT_SOURCE_SHA"] == "${{ inputs.artifact_source_sha }}"
    assert "--expect-head" not in artifact["run"] and "--skip-if-head-moved" not in artifact["run"]
    assert '--expect-head "$ARTIFACT_SOURCE_SHA" --skip-if-head-moved' in guarded["run"]
    for step in (direct, artifact, guarded):
        assert step["run"].startswith('python3 -S "$GH_OPS" --format json commit-files ')
        assert "--allow-default-branch --write" in step["run"]


@pytest.mark.parametrize("producer", ["", "a" * 40])
def test_reusable_artifact_writer_passes_only_explicit_producer_guard(tmp_path, producer):
    workflow = ROOT / ".github/workflows/reusable-evidence-commit.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["commit"]["steps"]
    writer = steps[-1] if producer else steps[-2]
    fake = tmp_path / "gh_ops.py"
    fake.write_text("import json, sys; print(json.dumps(sys.argv[1:]))")
    env = {**os.environ, "GH_OPS": str(fake), "GITHUB_REPOSITORY": "octo/demo", "GITHUB_REF_NAME": "main",
           "FILES": "docs/evidence.gif=sample.gif", "MESSAGE": "evidence", "ARTIFACT_SOURCE_SHA": producer}
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", writer["run"]], env=env,
                            check=True, capture_output=True, text=True)
    expected = ["--format", "json", "commit-files", "octo/demo", "--branch", "main",
                "--files", "docs/evidence.gif=sample.gif", "--message", "evidence"]
    if producer:
        expected += ["--expect-head", producer, "--skip-if-head-moved"]
    assert json.loads(result.stdout) == expected + ["--allow-default-branch", "--write"]


def test_scheduled_checkout_action_accepts_only_follow_mains_exact_commit_and_tree(tmp_path):
    # 🕒 Callers name this step "Verify scheduled checkout tree" (tools/ci_status.py requires that name on schedule runs).
    action = yaml.safe_load((ROOT / ".github/actions/scheduled-checkout/action.yml").read_text(encoding="utf-8"))
    assert action["runs"]["using"] == "composite" and set(action["inputs"]) == {"commit-sha", "tree-sha"}
    (check,) = action["runs"]["steps"]
    assert check["shell"] == "bash" and check["env"] == {
        "EXPECTED_COMMIT": "${{ inputs.commit-sha }}", "EXPECTED_TREE": "${{ inputs.tree-sha }}"}
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q"); (tmp_path / "a").write_text("a")
    git("add", "a"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
    commit, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    (tmp_path / "b").write_text("b")
    git("add", "b"); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "b")
    newer, newer_tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    run = lambda c, t: subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", check["run"]], cwd=tmp_path,
                                      env={**os.environ, "EXPECTED_COMMIT": c, "EXPECTED_TREE": t}, capture_output=True).returncode
    assert run(newer, newer_tree) == 0
    for c, t in (("", newer_tree), (newer, ""), (commit, newer_tree), (newer, tree)):
        assert run(c, t) != 0, (c, t)
