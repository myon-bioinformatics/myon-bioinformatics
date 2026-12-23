"""Resolve and install the Chromium profile for an already configured Playwright CLI."""

import argparse
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import time

PROFILES = {"shell": ("--only-shell",), "full": ()}
DEPS = {"shell": "chromium-headless-shell", "full": "chromium"}


def append(path: str, contents: str) -> None:
    with open(path, "a", encoding="utf-8") as stream:
        stream.write(contents)


def resolve(cli: list[str], profile: str) -> None:
    if os.environ["RUNNER_OS"] != "Linux":
        raise ValueError("setup-chromium supports Linux runners")
    distro = platform.freedesktop_os_release()
    target = f'{os.environ["RUNNER_ARCH"]}-{distro["ID"]}-{distro.get("VERSION_ID", "unknown")}'
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", target):
        raise ValueError("unsupported runner identity")

    version_text = subprocess.check_output([*cli, "--version"], text=True).strip()
    found = re.fullmatch(r"Version (\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.+-]+)?)", version_text)
    if found is None:
        raise ValueError(f"unexpected Playwright version output: {version_text!r}")
    version = found[1]

    # 📦 Debs fetched for this exact runner image and Playwright dependency list (the version fixes Playwright's list).
    image = f'{os.environ.get("ImageOS", "unknown")}-{os.environ.get("ImageVersion", "unknown")}'
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", image):
        raise ValueError("unsupported runner image identity")
    debs = f"playwright-debs-v2-linux-{target}-"
    append(os.environ["GITHUB_OUTPUT"], f"debs-key={debs}{image}-{version}-{DEPS[profile]}\n"
                                        f"debs-path={debs_path()}\ndebs-prefix={debs}\n")

    prefix = f"playwright-chromium-v1-linux-{target}-{profile}-"
    key = f"{prefix}{version}"
    path = Path(os.environ["RUNNER_TEMP"]) / "playwright-browsers" / key
    append(os.environ["GITHUB_OUTPUT"], f"key={key}\npath={path}\nrestore-prefix={prefix}\n")
    append(os.environ["GITHUB_ENV"], f"PLAYWRIGHT_BROWSERS_PATH={path}\n")
    print(f"Playwright {version}: Chromium {profile} on {target}")


def timed(cli: list[str], label: str, *args: str) -> None:
    start = time.monotonic()
    try:
        subprocess.run([*cli, *args], check=True)
    finally:
        print(f"{label}: {time.monotonic() - start:.2f}s", flush=True)


def debs_path() -> Path:
    return Path(os.environ["RUNNER_TEMP"]) / "playwright-debs"


def missing(cli: list[str], target: str) -> list[str] | None:
    """Packages Playwright's own `apt-get install -s` would install or upgrade; None when its report is unreadable."""
    report = subprocess.run([*cli, "install-deps", "--dry-run", target], capture_output=True, text=True).stdout
    if "All system dependencies are installed." in report:
        return []
    if "Missing system dependencies" not in report:
        return None
    return [line.strip() for line in report.splitlines() if line.startswith("  ") and line.strip()]


def apt(archive: Path, *args: str, limits: tuple[int | None, ...] = (None,)) -> None:
    """Run apt-get on the cached archive; a slow mirror connection is dropped after each limit and retried."""
    sudo = ["sudo"] if os.geteuid() else []
    command = [*sudo, "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-o", "Acquire::Retries=3",
               "-o", "Acquire::http::Timeout=20", "-o", f"Dir::Cache::Archives={archive}", *args]
    for limit in limits:
        with subprocess.Popen(command) as process:
            try:
                if process.wait(timeout=limit) == 0:
                    return
            except subprocess.TimeoutExpired:
                process.terminate()  # sudo relays SIGTERM, and apt keeps partial files for the next try
                process.wait()
                print(f"apt-get {args[0]} took over {limit}s; retrying on a new connection", flush=True)
    raise subprocess.CalledProcessError(process.returncode, command)


def install_deps(cli: list[str], target: str, archive: Path, hit: bool) -> None:
    (archive / "partial").mkdir(parents=True, exist_ok=True)
    debs = sorted(str(deb) for deb in archive.glob("*.deb"))
    if hit:
        # ⚡ Same image and dependency list: install the saved debs without touching the mirror.
        try:
            if debs:
                apt(archive, "install", "-y", "--no-install-recommends", "--no-download", *debs)
            if missing(cli, target) == []:
                return
        except subprocess.CalledProcessError:
            pass
        print("Saved debs did not complete the dependencies; fetching from the mirror", flush=True)
    apt(archive, "update", limits=(60, 60, None))
    packages = missing(cli, target)
    if packages is None:
        subprocess.run([*cli, "install-deps", target], check=True)
    elif packages:
        apt(archive, "install", "-y", "--no-install-recommends", "--download-only", *packages, limits=(60, 60, None))
        apt(archive, "install", "-y", "--no-install-recommends", *packages)
    # 🧹 Keep only the debs now installed, owned by the runner user so the cache can save them.
    # The file's architecture can name the archive variant (amd64v3) rather than dpkg's (amd64), so match name_version.
    installed = set(subprocess.check_output(
        ["dpkg-query", "-W", "-f", "${Package}_${Version}\n"], text=True).replace(":", "%3a").split())
    sudo = ["sudo"] if os.geteuid() else []
    stale = [str(path) for path in archive.iterdir() if path.name.rsplit("_", 1)[0] not in installed]
    if stale:
        subprocess.run([*sudo, "rm", "-rf", *stale], check=True)
    subprocess.run([*sudo, "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(archive)], check=True)


def install(cli: list[str], profile: str) -> None:
    install_deps_option = os.environ["CHROMIUM_INSTALL_DEPS"]
    if install_deps_option not in {"true", "false"}:
        raise ValueError("install-deps must be true or false")
    if install_deps_option == "true":
        start = time.monotonic()
        try:
            install_deps(cli, DEPS[profile], debs_path(), os.environ.get("CHROMIUM_DEBS_HIT") == "true")
        finally:
            print(f"Chromium OS libraries: {time.monotonic() - start:.2f}s", flush=True)
    # The CLI performs its own revision checks and registers the caller's package on cache hits.
    timed(cli, "Chromium browser assets", "install", *PROFILES[profile], "chromium")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("resolve", "install"))
    args = parser.parse_args()
    profile = os.environ["CHROMIUM_PROFILE"]
    cli = shlex.split(os.environ["CHROMIUM_CLI"])
    if profile not in PROFILES or not cli:
        parser.error("a Playwright CLI and Chromium profile (shell or full) are required")
    if args.phase == "resolve":
        resolve(cli, profile)
    else:
        install(cli, profile)


if __name__ == "__main__":
    main()
