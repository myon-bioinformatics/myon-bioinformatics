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


def install(cli: list[str], profile: str) -> None:
    install_deps = os.environ["CHROMIUM_INSTALL_DEPS"]
    if install_deps not in {"true", "false"}:
        raise ValueError("install-deps must be true or false")
    if install_deps == "true":
        target = "chromium-headless-shell" if profile == "shell" else "chromium"
        timed(cli, "Chromium OS libraries", "install-deps", target)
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
