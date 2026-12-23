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
        "ImageOS": "ubuntu26",
        "ImageVersion": "20261215.1",
    }
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    identity = {"ID": "ubuntu", "VERSION_ID": "24.04"}
    monkeypatch.setattr(chromium.platform, "freedesktop_os_release", lambda: identity)

    def resolve(cli, profile="shell", debs=False):
        chromium.resolve(cli, profile)
        lines = (tmp_path / "output").read_text().splitlines()
        if debs:
            output = dict(line.split("=", 1) for line in lines[-6:-3])
            assert set(output) == {"debs-key", "debs-path", "debs-prefix"}
            assert output["debs-key"].startswith(output["debs-prefix"])
            assert output["debs-path"] == str(tmp_path / "playwright-debs")
            return output["debs-key"]
        output = dict(line.split("=", 1) for line in lines[-3:])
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


def test_debs_are_keyed_by_runner_image_playwright_version_and_dependency_target(runner, monkeypatch):
    resolve, identity = runner
    version = "Version 1.64.1\n"
    monkeypatch.setattr(chromium.subprocess, "check_output", lambda args, *, text: version)
    warm = resolve(["playwright"], debs=True)
    assert warm == "playwright-debs-v2-linux-X64-ubuntu-24.04-ubuntu26-20261215.1-1.64.1-chromium-headless-shell"
    assert resolve(["playwright"], "full", debs=True) != warm
    monkeypatch.setenv("ImageVersion", "20261222.2")
    assert resolve(["playwright"], debs=True) != warm
    monkeypatch.setenv("ImageVersion", "20261215.1")
    version = "Version 1.65.0\n"
    assert resolve(["playwright"], debs=True) != warm
    monkeypatch.setenv("ImageVersion", "bad version")
    with pytest.raises(ValueError, match="runner image"):
        resolve(["playwright"], debs=True)


@pytest.mark.parametrize(("profile", "deps", "commands"), [
    ("shell", "false", [("install", "--only-shell", "chromium")]),
    ("full", "false", [("install", "chromium")]),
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
    _, restore, _, install, save, _ = action["runs"]["steps"]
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


class FakeRunner:
    """apt, dpkg and Playwright's dry-run report as a runner image would answer them."""

    MIRROR = {"fonts-ipafont-gothic": "fonts-ipafont-gothic_00303-23ubuntu1_all.deb",
              "fonts-tlwg-loma-otf": "fonts-tlwg-loma-otf_1%3a0.7.3-1build1_all.deb",
              "libpango-1.0-0": "libpango-1.0-0_1.57.0-1ubuntu0.1_amd64v3.deb"}

    def __init__(self, monkeypatch, archive, slow=0, report=None):
        self.archive, self.slow, self.calls, self.installed = archive, slow, [], {"bash_5.3-1_amd64.deb"}
        self.report = report
        monkeypatch.setattr(chromium.os, "geteuid", lambda: 1001)
        monkeypatch.setattr(chromium.subprocess, "Popen", self.popen)
        monkeypatch.setattr(chromium.subprocess, "run", self.run)
        monkeypatch.setattr(chromium.subprocess, "check_output", self.check_output)

    def missing(self):
        return sorted(name for name, deb in self.MIRROR.items() if deb not in self.installed)

    def run(self, args, check=False, **kwargs):
        self.calls.append(tuple(args))
        if args[:3] == ["sudo", "rm", "-rf"]:
            for path in map(Path, args[3:]):
                path.rmdir() if path.is_dir() else path.unlink()
        stdout = ""
        if args[-2:-1] == ["--dry-run"]:
            missing = self.missing()
            stdout = self.report if self.report is not None else (
                "Missing system dependencies (%d):\n%s\n" % (len(missing), "\n".join(f"  {p}" for p in missing))
                if missing else "All system dependencies are installed.\n")
        return subprocess.CompletedProcess(args, 0, stdout=stdout)

    def check_output(self, args, text):
        assert args[0] == "dpkg-query"
        assert args[-1] == "${Package}_${Version}\n"
        return "\n".join(deb.replace("%3a", ":").rsplit("_", 1)[0] for deb in self.installed)

    def popen(self, command):
        options = command[command.index("apt-get") + 1:]
        assert command[:3] == ["sudo", "env", "DEBIAN_FRONTEND=noninteractive"]
        assert options[:5] == ["-o", "Acquire::Retries=3", "-o", "Acquire::http::Timeout=20", "-o"]
        assert options[5] == f"Dir::Cache::Archives={self.archive}"
        args = options[6:]
        self.calls.append(tuple(args))
        runner, code, slow = self, 0, False
        if args[0] == "install" and "--download-only" in args and self.slow:
            self.slow, slow = self.slow - 1, True
        elif args[0] == "install" and "--download-only" in args:
            for name in args[4:]:
                (self.archive / self.MIRROR[name]).write_text(name)
        elif args[0] == "install" and "--no-download" in args:
            names = [Path(deb).name for deb in args[4:]]
            code = 0 if all(name in self.MIRROR.values() for name in names) else 100
            if not code:
                self.installed.update(names)
        elif args[0] == "install":
            assert all((self.archive / self.MIRROR[name]).exists() for name in args[3:])
            self.installed.update(self.MIRROR[name] for name in args[3:])

        class Process:
            returncode = code

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def wait(self, timeout=None):
                if slow and timeout is not None:
                    raise subprocess.TimeoutExpired(command, timeout)
                return code

            def terminate(self):
                runner.calls.append(("terminate",))

        return Process()


def test_cache_miss_fetches_playwright_list_with_retries_and_keeps_only_installed_debs(tmp_path, monkeypatch):
    archive = tmp_path / "playwright-debs"
    archive.mkdir()
    (archive / "fonts-ipafont-gothic_00303-22_all.deb").write_text("older image")
    fake = FakeRunner(monkeypatch, archive, slow=1)
    chromium.install_deps(["playwright"], "chromium", archive, hit=False)
    apt = [call for call in fake.calls if call[0] in {"update", "install", "terminate"}]
    packages = ("fonts-ipafont-gothic", "fonts-tlwg-loma-otf", "libpango-1.0-0")
    assert apt == [
        ("update",),
        ("install", "-y", "--no-install-recommends", "--download-only", *packages),
        ("terminate",),
        ("install", "-y", "--no-install-recommends", "--download-only", *packages),
        ("install", "-y", "--no-install-recommends", *packages),
    ]
    assert fake.missing() == []
    assert sorted(path.name for path in archive.iterdir()) == sorted(FakeRunner.MIRROR.values())
    assert ("sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(archive)) in fake.calls


def test_cache_hit_installs_saved_debs_without_the_mirror(tmp_path, monkeypatch):
    archive = tmp_path / "playwright-debs"
    archive.mkdir()
    for deb in FakeRunner.MIRROR.values():
        (archive / deb).write_text(deb)
    fake = FakeRunner(monkeypatch, archive)
    chromium.install_deps(["playwright"], "chromium-headless-shell", archive, hit=True)
    debs = sorted(str(archive / deb) for deb in FakeRunner.MIRROR.values())
    assert [call for call in fake.calls if call[0] in {"update", "install"}] == [
        ("install", "-y", "--no-install-recommends", "--no-download", *debs)]
    assert fake.missing() == []


def test_unusable_cache_or_unreadable_report_falls_back_to_the_mirror_or_playwright(tmp_path, monkeypatch):
    archive = tmp_path / "playwright-debs"
    archive.mkdir()
    (archive / "fonts-ipafont-gothic_00303-22_all.deb").write_text("older image")
    fake = FakeRunner(monkeypatch, archive)
    chromium.install_deps(["playwright"], "chromium", archive, hit=True)
    assert ("update",) in fake.calls and fake.missing() == []

    fake = FakeRunner(monkeypatch, archive, report="Cannot install dependencies for this host\n")
    chromium.install_deps(["playwright"], "chromium", archive, hit=False)
    assert ("playwright", "install-deps", "chromium") in fake.calls


def test_debs_cache_follows_install_deps_and_saves_misses_on_default_branch_pushes():
    action = yaml.safe_load((ACTION / "action.yml").read_text())
    steps = action["runs"]["steps"]
    _, _, restore, install, _, save = steps
    assert restore["uses"] == steps[1]["uses"] and save["uses"] == steps[4]["uses"]
    assert restore["if"] == "inputs.install-deps == 'true'" and save["if"].startswith("inputs.install-deps == 'true' && ")
    assert restore["with"] == {
        "path": "${{ steps.browser.outputs.debs-path }}",
        "key": "${{ steps.browser.outputs.debs-key }}",
        "restore-keys": "${{ steps.browser.outputs.debs-prefix }}\n",
    }
    assert save["with"] == {"path": "${{ steps.browser.outputs.debs-path }}", "key": "${{ steps.browser.outputs.debs-key }}"}
    assert restore["continue-on-error"] is save["continue-on-error"] is True
    assert install["env"]["CHROMIUM_DEBS_HIT"] == "${{ steps.debs.outputs.cache-hit }}"
    assert "steps.debs.outputs.cache-hit != 'true'" in save["if"]
    assert save["if"].endswith(steps[4]["if"].removeprefix("inputs.cache == 'true' && steps.restore.outputs.cache-hit != 'true'"))
