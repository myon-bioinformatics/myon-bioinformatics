"""GitHub runner adapter for the existing Lean proof verifier.

Only CI input validation, initial evidence, pinned toolchain setup and bounded
invocation belong here. lean_verify.py owns proof results; cli_args owns argv
construction and subprocess execution. No proof or compression algorithm here.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lean_verify import THEOREM_NAME, _write_report

_spec = importlib.util.spec_from_file_location("_parent_lean_ci_cli_args", ROOT / "vendor/cli_args.py")
_cli = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _cli
_spec.loader.exec_module(_cli)
Command, run_command = _cli.Command, _cli.run_command


def directory(env):
    return Path(env["RUNNER_TEMP"]) / "lean-verification"


def initialize(env):
    _write_report(directory(env) / "report.json", json.dumps({
        "schema": "lean-verification/1", "status": "unverified", "required": True,
        "reason": "verification_not_started", "results": [],
    }))


def validate(env):
    consumer = (Path(env["GITHUB_WORKSPACE"]) / "consumer").resolve(strict=True)
    project_input = Path(env["LEAN_PROJECT_DIRECTORY"])
    if project_input.is_absolute():
        raise ValueError("project-directory must be relative to the caller checkout")
    project = (consumer / project_input).resolve(strict=True)
    if not project.is_dir() or not project.is_relative_to(consumer):
        raise ValueError("project-directory must stay inside the caller checkout")
    proof_input = Path(env["LEAN_PROOF"])
    if proof_input.is_absolute():
        raise ValueError("proof must be relative to project-directory")
    proof = (project / proof_input).resolve(strict=True)
    if not proof.is_relative_to(project) or not proof.is_file() or proof.suffix != ".lean":
        raise ValueError("proof must be a .lean file inside project-directory")
    toolchain_file = (project / "lean-toolchain").resolve(strict=True)
    if not toolchain_file.is_relative_to(project) or not toolchain_file.is_file():
        raise ValueError("lean-toolchain must stay inside project-directory")
    toolchain = toolchain_file.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"leanprover/lean4:v[0-9]+\.[0-9]+\.[0-9]+", toolchain):
        raise ValueError("lean-toolchain must pin leanprover/lean4:vX.Y.Z")
    theorems = [line.strip() for line in env["LEAN_THEOREMS"].splitlines() if line.strip()]
    if not theorems or any(not THEOREM_NAME.fullmatch(name) for name in theorems):
        raise ValueError("theorems must contain ASCII Lean declaration names, one per line")
    timeout = float(env["LEAN_TIMEOUT_SECONDS"])
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout-seconds must be positive and finite")
    lake = env["LEAN_USE_LAKE"]
    if lake not in {"true", "false"}:
        raise ValueError("lake must be true or false")
    config = {"project": str(project), "proof": str(proof), "theorems": theorems,
              "toolchain": toolchain, "timeout": timeout, "lake": lake == "true"}
    _write_report(directory(env) / "inputs.json", json.dumps(config))
    print(f"Validated {len(theorems)} theorem(s) with {toolchain}")


def configuration(env):
    return json.loads((directory(env) / "inputs.json").read_text(encoding="utf-8"))


def execute(command, *, config, env, timeout=None):
    result = run_command(command, cwd=config["project"], env=env, timeout=timeout)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.timed_out or result.returncode is None:
        return 1
    return result.returncode


def install_toolchain(env):
    return execute(Command(("lean", "--version")), config=configuration(env), env=env, timeout=600)


def verify_selected(env):
    config = configuration(env)
    verifier = Path(env["GITHUB_WORKSPACE"]) / ".lean-verifier" / "lean_verify.py"
    command = Command((sys.executable, "-S", str(verifier), "--cwd", config["project"],
                       "--required", "--json-output", str(directory(env) / "report.json"),
                       "--timeout", str(config["timeout"])))
    command = command.flag("--lake", config["lake"]).repeated("--theorem", config["theorems"])
    return execute(command.positional(config["proof"]), config=config, env=env)


def self_test(env):
    config = configuration(env)
    verifier = Path(env["GITHUB_WORKSPACE"]) / ".lean-verifier"
    command = Command((sys.executable, "-S", "-m", "unittest", "discover",
                       "-s", str(verifier / "tests"), "-p", "test_lean_verify_integration.py", "-v"))
    return execute(command, config=config, env=dict(env, PYTHONPATH=str(verifier)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = {"init": initialize, "validate": validate, "install-toolchain": install_toolchain,
                "verify": verify_selected, "self-test": self_test}
    parser.add_argument("stage", choices=tuple(commands))
    args = parser.parse_args(argv)
    try:
        return commands[args.stage](os.environ) or 0
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.exit(2, f"Lean CI: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
