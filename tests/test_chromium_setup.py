import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest
import yaml


ACTION = Path(__file__).resolve().parents[1] / ".github/actions/setup-chromium"
SPEC = importlib.util.spec_from_file_location("chromium_setup", ACTION / "chromium.py")
chromium = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(chromium)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    environ = {
        "RUNNER_OS": "Linux",
        "RUNNER_ARCH": "X64",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_ENV": str(tmp_path / "env"),
    }
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    identity = {"ID": "ubuntu", "VERSION_ID": "24.04"}
    monkeypatch.setattr(chromium.platform, "freedesktop_os_release", lambda: identity)

    def resolve(cli, profile="shell"):
        chromium.resolve(cli, profile)
        output = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines()[-3:])
        assert set(output) == {"key", "path", "restore-prefix"}
        assert output["restore-prefix"].endswith("-")
        assert output["key"].startswith(output["restore-prefix"])
        assert output["key"] != output["restore-prefix"]
        assert (tmp_path / "env").read_text().splitlines()[-1] == f'PLAYWRIGHT_BROWSERS_PATH={output["path"]}'
        assert Path(output["path"]).is_relative_to(tmp_path)
        assert Path(output["path"]).name == output["key"]
        return output["key"]

    return resolve, identity


def test_exact_version_runner_and_profile_identify_the_same_assets_for_python_and_node(runner, monkeypatch):
    resolve, identity = runner
    version = "Version 1.64.1\n"
    commands = []

    def check_output(args, *, text):
        assert text and args[-1] == "--version"
        commands.append(args[:-1])
        return version

    monkeypatch.setattr(chromium.subprocess, "check_output", check_output)
    python = ["uv", "run", "--locked", "python", "-m", "playwright"]
    node = ["npx", "--no-install", "playwright"]
    warm = resolve(python)
    assert resolve(node) == warm
    assert commands == [python, node]
    assert resolve(node, "full") != warm
    monkeypatch.setenv("RUNNER_ARCH", "ARM64")
    assert resolve(node) != warm
    monkeypatch.setenv("RUNNER_ARCH", "X64")
    identity["VERSION_ID"] = "26.04"
    assert resolve(node) != warm
    identity["VERSION_ID"] = "24.04"
    version = "Version 1.64.2\n"
    assert resolve(node) != warm
    version = "Version unknown\n"
    with pytest.raises(ValueError, match="unexpected Playwright version"):
        resolve(node)


@pytest.mark.parametrize(("profile", "deps", "commands"), [
    ("shell", "false", [("install", "--only-shell", "chromium")]),
    ("shell", "true", [("install-deps", "chromium-headless-shell"), ("install", "--only-shell", "chromium")]),
    ("full", "true", [("install-deps", "chromium"), ("install", "chromium")]),
])
def test_install_preserves_browser_profile_and_dependency_option(tmp_path, profile, deps, commands):
    cli = tmp_path / "test cli.py"
    log = tmp_path / "commands"
    cli.write_text(
        "import os, sys\n"
        "with open(sys.argv[1], 'a', encoding='utf-8') as f:\n"
        "    print('|'.join(sys.argv[2:]), os.environ['PLAYWRIGHT_BROWSERS_PATH'], sep='@', file=f)\n"
    )
    browser_path = tmp_path / "browser path"
    env = {**os.environ, "CHROMIUM_CLI": shlex.join([sys.executable, str(cli), str(log)]),
           "CHROMIUM_PROFILE": profile, "CHROMIUM_INSTALL_DEPS": deps, "PLAYWRIGHT_BROWSERS_PATH": str(browser_path)}
    subprocess.run([sys.executable, str(ACTION / "chromium.py"), "install"], env=env, check=True)
    assert log.read_text().splitlines() == [f"{'|'.join(step)}@{browser_path}" for step in commands]


def test_cache_restores_exact_or_prefix_archive_and_saves_on_default_branch_pushes():
    action = yaml.safe_load((ACTION / "action.yml").read_text())
    assert action["inputs"]["cache"]["default"] == "false"
    _, restore, install, save = action["runs"]["steps"]
    assert restore["uses"].startswith("actions/cache/restore@")
    assert save["uses"].startswith("actions/cache/save@")
    assert restore["with"] == {
        "path": "${{ steps.browser.outputs.path }}",
        "key": "${{ steps.browser.outputs.key }}",
        "restore-keys": "${{ steps.browser.outputs.restore-prefix }}\n",
    }
    assert save["with"] == {"path": "${{ steps.browser.outputs.path }}", "key": "${{ steps.browser.outputs.key }}"}
    assert restore["continue-on-error"] is save["continue-on-error"] is True
    assert action["outputs"]["cache-hit"]["value"] == "${{ steps.restore.outputs.cache-hit == 'true' }}"
    assert "cache-hit" not in install.get("if", "")
    assert "steps.restore.outputs.cache-hit != 'true'" in save["if"]
    assert "github.event_name == 'push'" in save["if"]
    assert "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)" in save["if"]
