"""scripts/check_action_uses.py がuses の SHA 固定方針を守る。"""
import sys
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_action_uses as uses  # noqa: E402

SHA = "5fda3b95a4ea91299a34e894583c3862153e4b97"
OTHER = "1c37ad07a6a961277cf70c0d37d6f313000f5884"


def _write(root: Path, text: str) -> None:
    path = root / ".github" / "workflows" / "ci.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_live_workflows_match_parent_style():
    assert uses.style_problems(ROOT) == []


def test_tag_refs_are_rejected_for_all_actions(tmp_path):
    _write(
        tmp_path,
        "\n".join(
            [
                "jobs:",
                "  a:",
                "    steps:",
                f"      - uses: actions/checkout@{SHA}",
                "      - uses: actions/setup-python@v7",
                "      - uses: astral-sh/setup-uv@v10.3.0",
                "      - uses: actions/upload-artifact@v7.0.2",
                "      - uses: actions/checkout@v7 # movable",
                "",
            ]
        ),
    )
    found = uses.style_problems(tmp_path)
    assert len(found) == 5
    assert all("action は 40 桁 SHA と # vX.Y.Z" in item for item in found)


def test_parent_style_refs_pass(tmp_path):
    _write(
        tmp_path,
        "\n".join(
            [
                "jobs:",
                "  call:",
                "    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-actionlint.yml@"
                + SHA
                + " # actionlint v1.7.12",
                "  local:",
                "    steps:",
                f"      - uses: actions/checkout@{OTHER} # v7.0.1",
                f"      - uses: actions/cache/restore@{SHA} # v6.1.0",
                f"      - uses: actions/setup-python@{SHA} # v7.0.0",
                f"      - uses: astral-sh/setup-uv@{OTHER} # v10.3.0",
                "      - uses: ./.github/actions/local",
                "      - uses: docker://alpine:3",
                "  follow:",
                "    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-actionlint.yml@main",
                "  own:",
                "    steps:",
                "      - uses: myon-bioinformatics/some-action@main",
                "      - uses: myon-bioinformatics/myon-bioinformatics/.github/actions/classify-changes@main",
                "",
            ]
        ),
    )
    assert uses.style_problems(tmp_path) == []


def test_only_own_repositories_may_follow_main(tmp_path):
    # 🔁 @main is for the owner's own repositories; everyone else stays pinned
    _write(tmp_path, "steps:\n  - uses: actions/checkout@main\n  - uses: myon-bioinformatics/x@dev\n")
    found = uses.style_problems(tmp_path)
    assert len(found) == 2 and all("40 桁 SHA" in item for item in found)


def test_hash_mismatch_warns_on_pull_request_and_fails_when_strict(tmp_path, capsys):
    _write(tmp_path, f"steps:\n  - uses: actions/setup-python@{SHA} # v7.0.0\n")

    def resolve(repository, tag):
        assert repository == "actions/setup-python"
        assert tag == "v7.0.0"
        return OTHER

    assert uses.hash_problems(tmp_path, resolve)[0].endswith(f"commit {OTHER} と違う")
    assert uses.main(["--root", str(tmp_path), "--check-hashes", "--warn"], resolve=resolve) == 0
    assert "::warning::" in capsys.readouterr().err
    assert uses.main(["--root", str(tmp_path), "--check-hashes"], resolve=resolve) == 1


def test_matching_release_hash_passes(tmp_path, capsys):
    _write(
        tmp_path,
        "\n".join(
            [
                f"      - uses: actions/setup-python@{SHA} # v7.0.0",
                f"      - uses: actions/setup-python@{SHA} # v7.0.0",
                f"      - uses: astral-sh/setup-uv@{OTHER} # v10.3.0",
                "",
            ]
        ),
    )
    calls = []

    def resolve(repository, tag):
        calls.append((repository, tag))
        return {"actions/setup-python": SHA, "astral-sh/setup-uv": OTHER}[repository]

    assert uses.main(["--root", str(tmp_path), "--check-hashes"], resolve=resolve) == 0
    assert calls == [
        ("actions/setup-python", "v7.0.0"),
        ("astral-sh/setup-uv", "v10.3.0"),
    ]
    assert "action uses ok" in capsys.readouterr().out


def test_annotated_tag_resolves_to_inner_commit(monkeypatch):
    seen = []

    def fake(url):
        seen.append(url)
        if url.endswith("/tags/v1"):
            return {"object": {"type": "tag", "sha": "b" * 40, "url": "https://example.test/tag"}}
        return {"object": {"type": "commit", "sha": "c" * 40}}

    monkeypatch.setattr(uses, "_github_json", fake)
    assert uses.github_tag_commit("anthropics/claude-code-action", "v1") == "c" * 40
    assert seen[0].endswith("/git/ref/tags/v1")


def test_api_failure_exits_two_even_when_warn(tmp_path, capsys):
    _write(tmp_path, f"steps:\n  - uses: actions/setup-python@{SHA} # v7.0.0\n")

    def resolve(repository, tag):
        raise uses.HashCheckError("GitHub API HTTP 403 for tags")

    assert uses.main(["--root", str(tmp_path), "--check-hashes"], resolve=resolve) == 2
    assert uses.main(["--root", str(tmp_path), "--check-hashes", "--warn"], resolve=resolve) == 2
    err = capsys.readouterr().err
    assert "::error::" in err
    assert err.count("::error::") == 2


def test_short_sha_is_rejected(tmp_path):
    _write(tmp_path, f"steps:\n  - uses: actions/checkout@{SHA[:7]} # v7.0.1\n")
    found = uses.style_problems(tmp_path)
    assert len(found) == 1
    assert "40 桁 SHA" in found[0]


def test_third_party_tag_is_rejected(tmp_path):
    _write(tmp_path, "steps:\n  - uses: anthropics/claude-code-action@v1\n")
    assert len(uses.style_problems(tmp_path)) == 1


def test_third_party_sha_needs_version_comment(tmp_path):
    _write(tmp_path, f"steps:\n  - uses: example/action@{SHA}\n")
    assert len(uses.style_problems(tmp_path)) == 1


@pytest.mark.parametrize("key", ["uses", "'uses'", '"uses"', "uses "])
def test_quoted_block_keys_cannot_hide_tag_refs(tmp_path, key):
    _write(tmp_path, f"steps:\n  - {key}: actions/checkout@v7\n")
    assert len(uses.style_problems(tmp_path)) == 1
    _write(tmp_path, f"steps:\n  - {key}: actions/checkout@{SHA} # v7.0.1\n")
    assert uses.style_problems(tmp_path) == []


@pytest.mark.parametrize("key", ["uses", "'uses'", '"uses"'])
def test_flow_mapping_is_explicitly_rejected(tmp_path, key):
    _write(tmp_path, f"steps:\n  - {{{key}: actions/checkout@v7}}\n")
    found = uses.style_problems(tmp_path)
    assert len(found) == 1 and "flow mapping" in found[0]
    assert uses.main(["--root", str(tmp_path)]) == 1


@pytest.mark.parametrize("value", ["", ">-", "|"])
def test_empty_or_multiline_uses_is_not_silently_approved(tmp_path, value):
    _write(tmp_path, f"steps:\n  - uses: {value}\n      actions/checkout@v7\n")
    assert len(uses.style_problems(tmp_path)) == 1


def test_run_block_scalar_text_is_not_an_action(tmp_path):
    _write(tmp_path, "steps:\n  - run: |\n      echo '{uses: example/action@v1}'\n"
                    "      uses: example/documentation@v1\n"
                    "  - uses: actions/checkout@v7\n")
    found = uses.style_problems(tmp_path)
    assert len(found) == 1 and "checkout@v7" in found[0]


@pytest.mark.parametrize("header", ["name: |", "name: >-", "run: |"])
def test_sequence_scalar_does_not_hide_sibling_uses(tmp_path, header):
    _write(tmp_path, f"steps:\n  - {header}\n      example\n"
                    "    uses: actions/checkout@v7\n")
    found = uses.style_problems(tmp_path)
    assert len(found) == 1 and "checkout@v7" in found[0]


@pytest.mark.parametrize("text", [
    '  - name: "example {uses: example/action@v1}"\n',
    "  - name: 'example {uses: example/action@v1}'\n",
    "  - name: example {uses: example/action@v1}\n",
    "  - name: example # {uses: example/action@v1}\n",
    '  - {name: "example {uses: example/action@v1}", run: echo ok}\n',
    "  - {name: example, run: echo ok} # {uses: example/action@v1}\n",
])
def test_flow_looking_scalar_or_comment_is_not_an_action(tmp_path, text):
    _write(tmp_path, "steps:\n" + text)
    assert uses.style_problems(tmp_path) == []


def test_subactions_resolve_one_repository_tag(tmp_path):
    _write(tmp_path, f"steps:\n  - uses: actions/cache/restore@{SHA} # v6.1.0\n"
                    f"  - uses: actions/cache/save@{SHA} # v6.1.0\n")
    calls = []
    def resolve(repository, tag):
        calls.append((repository, tag))
        return SHA
    assert uses.hash_problems(tmp_path, resolve) == []
    assert calls == [("actions/cache", "v6.1.0")]


def test_workflow_lint_lane_checks_hashes_strict_on_main_and_schedule():
    import yaml  # Test dependency only; production scanner stays stdlib.
    workflow = yaml.load((ROOT / ".github/workflows/actionlint.yml").read_text(),
                         Loader=yaml.BaseLoader)
    for event in ("pull_request", "push"):
        paths = workflow["on"][event]["paths"]
        assert ".github/workflows/**" in paths
        assert "scripts/check_action_uses.py" in paths
        assert "tests/test_action_uses.py" in paths
        assert "templates/*.workflow.yml" in paths
    assert "schedule" in workflow["on"]
    assert not (ROOT / ".github/workflows/actions-lock-pilot.yml").exists()
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["action-uses"]
    steps = {s["name"]: s for s in job["steps"] if "name" in s}
    style = steps["Check action pin style"]
    strict = steps["Verify release hashes on main and schedule"]
    warn = steps["Report release hash drift before integration"]
    assert style["run"] == "python3 -S scripts/check_action_uses.py" and "if" not in style
    assert strict["run"] == style["run"] + " --check-hashes"
    assert warn["run"] == strict["run"] + " --warn"
    assert strict["if"] == "${{ github.event_name == 'schedule' || (github.event_name == 'push' && github.ref == 'refs/heads/main') }}"
    assert warn["if"] == "${{ github.event_name != 'schedule' && (github.event_name != 'push' || github.ref != 'refs/heads/main') }}"
    assert strict["env"] == warn["env"] == {"GITHUB_TOKEN": "${{ github.token }}"}
    assert list(steps).index("Check action pin style") < list(steps).index("Verify release hashes on main and schedule")
    assert "Verify adopted action lockfile with official generator" not in steps
    assert not (ROOT / ".github/workflows/actions.lock").exists()
    assert workflow["jobs"]["actionlint"]["with"]["enforce-rfp"] == "true"
    assert job["steps"][0]["with"]["persist-credentials"] == "false"
    assert "env" not in job and "permissions" not in job


def test_workflow_templates_are_checked(tmp_path):
    path = tmp_path / "templates" / "child.workflow.yml"
    path.parent.mkdir(parents=True)
    path.write_text("steps:\n  - uses: actions/checkout@v7\n", encoding="utf-8")
    found = uses.style_problems(tmp_path)
    assert len(found) == 1
    assert found[0].startswith("templates/child.workflow.yml:2:")


def test_pr_workflow_does_not_warn_away_style_failure(tmp_path):
    import os
    import subprocess
    import yaml
    workflow = yaml.load((ROOT / ".github/workflows/actionlint.yml").read_text(),
                         Loader=yaml.BaseLoader)
    run = next(s["run"] for s in workflow["jobs"]["action-uses"]["steps"] if s.get("name") == "Check action pin style")
    _write(tmp_path, "steps:\n  - uses: anthropics/claude-code-action@v1\n")
    script = tmp_path / "scripts/check_action_uses.py"
    script.parent.mkdir()
    script.write_text((ROOT / "scripts/check_action_uses.py").read_text())
    env = {key: value for key, value in os.environ.items()
           if key not in {"GITHUB_TOKEN", "GH_TOKEN"}}
    env.update(GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/187/merge")
    result = subprocess.run(run.split(), cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 1
    assert "action は 40 桁 SHA" in result.stderr
    assert "::warning::" not in result.stderr


def _lock(root, workflow='.github/workflows/ci.yml', commit=SHA, owner=1):
    p = root / '.github/workflows/actions.lock'
    p.write_text(f"""version: 'v0.0.3'
workflows:
    '{workflow}':
        - 'actions/checkout@v7.0.1'
dependencies:
    'actions/checkout@v7.0.1':
        ref: 'v7.0.1'
        commit: 'sha1-{commit}'
        owner_id: {owner}
        repo_id: 2
""")


def test_lock_is_scoped_and_hash_and_identity_are_verified(tmp_path):
    _write(tmp_path, 'steps:\n  - uses: actions/checkout@v7.0.1\n')
    _lock(tmp_path)
    assert uses.style_problems(tmp_path) == []
    assert uses.hash_problems(tmp_path, lambda repo, tag: SHA, lambda repo: (1, 2)) == []
    other = tmp_path / '.github/workflows/other.yml'
    other.write_text('steps:\n  - uses: actions/checkout@v7.0.1\n')
    assert len(uses.style_problems(tmp_path)) == 1
    _write(tmp_path, 'steps:\n  - uses: actions/setup-python@v7.0.1\n')
    assert any('missing from workflow lock' in x for x in uses.style_problems(tmp_path))


def test_lock_provenance_failures_are_not_waived(tmp_path):
    _write(tmp_path, 'steps:\n  - uses: actions/checkout@v7.0.1\n')
    _lock(tmp_path)
    with pytest.raises(uses.HashCheckError, match='commit mismatch'):
        uses.hash_problems(tmp_path, lambda repo, tag: OTHER, lambda repo: (1, 2))
    with pytest.raises(uses.HashCheckError, match='identity mismatch'):
        uses.hash_problems(tmp_path, lambda repo, tag: SHA, lambda repo: (99, 2))


@pytest.mark.parametrize('replacement', [
    ("version: 'v0.0.3'", "version: 'v0.0.99'"),
    ("owner_id: 1", "owner_id: true"),
    ("owner_id: 1", "owner_id: 0"),
    ("owner_id: 1", "owner_id: 1\n        owner_id: 1"),
    ("commit: 'sha1-", "commit: 'sha256-"),
    ("ref: 'v7.0.1'", "ref: 'main'"),
    ("'.github/workflows/ci.yml'", "'templates/ci.workflow.yml'"),
    ("repo_id: 2", "repo_id: &id 2"),
])
def test_malformed_lock_never_exempts_tags(tmp_path, replacement):
    _write(tmp_path, 'steps:\n  - uses: actions/checkout@v7.0.1\n')
    _lock(tmp_path)
    p = tmp_path / '.github/workflows/actions.lock'
    p.write_text(p.read_text().replace(*replacement))
    assert uses.style_problems(tmp_path)
    with pytest.raises(uses.HashCheckError):
        uses.hash_problems(tmp_path, lambda repo, tag: SHA)


def test_lock_identity_failure_remains_error_under_warn(tmp_path):
    _write(tmp_path, 'steps:\n  - uses: actions/checkout@v7.0.1\n')
    _lock(tmp_path)
    assert uses.main(['--root', str(tmp_path), '--check-hashes', '--warn'],
                     resolve=lambda repo, tag: SHA,
                     identity=lambda repo: (99, 2)) == 2


def test_reusable_workflow_cannot_be_exempted_by_lock(tmp_path):
    _write(tmp_path, 'jobs:\n  x:\n    uses: actions/checkout/.github/workflows/ci.yml@v7.0.1\n')
    _lock(tmp_path)
    p = tmp_path / '.github/workflows/actions.lock'
    p.write_text(p.read_text().replace('actions/checkout@', 'actions/checkout/.github/workflows/ci.yml@'))
    assert uses.style_problems(tmp_path)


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
        [sys.executable, "-S", str(ROOT / "vendor_fleet_plan.py"), "--out", str(out_plan)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert done_plan.returncode == 0, done_plan.stderr
    assert out_plan.is_file()
    assert "Registration statuses:" in done_plan.stdout
    assert json.loads(out_plan.read_text(encoding="utf-8"))["schema"] == "vendor-fleet-plan/1"

    summary = tmp_path / "summary.md"
    out_graph = tmp_path / "reports/graph.json"
    done_graph = subprocess.run(
        [sys.executable, "-S", str(ROOT / "vendor_fleet_plan.py"), "graph",
         "--check", "--format", "markdown", "--out", str(out_graph), "--github-summary"],
        cwd=ROOT, env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
        capture_output=True, text=True, check=False,
    )
    assert done_graph.returncode == 0, done_graph.stderr
    assert out_graph.is_file() and summary.is_file() and summary.read_text(encoding="utf-8").strip()

