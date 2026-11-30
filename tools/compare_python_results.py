"""Compare an offline CLI fixture against one Python reference result."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def output_manifest(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("output directory is missing or is a symlink")
    manifest = {}

    def raise_error(exc):
        raise exc

    for base, directories, files in os.walk(directory, onerror=raise_error):
        for name in directories + files:
            path = Path(base) / name
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise ValueError(f"expected regular output file: {path.relative_to(directory)!s}")
            manifest[path.relative_to(directory).as_posix()] = digest(path)
    if not manifest:
        raise ValueError("empty output tree")
    return manifest


def exercise(case, executable, work, timeout):
    work.mkdir()
    scratch = work / "tmp"
    scratch.mkdir()
    output = work / "output"
    args = [str(output) if arg == "{output}" else arg for arg in case["args"]]
    env = dict(os.environ, TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch),
               PYTHONHASHSEED="0", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    entry = "-c" if case["script"] == "-c" else str(Path(case["script"]).resolve())
    stdout = work / "stdout"
    with stdout.open("wb") as out, (work / "stderr").open("w+b") as err:
        result = subprocess.run(
            [executable, "-B", "-S", entry, *args],
            input=case.get("stdin", "").encode("utf-8"), stdout=out, stderr=err,
            env=env, timeout=timeout,
        )
        if result.returncode:
            err.seek(0)
            message = err.read(2048).decode("utf-8", errors="replace")
            raise ValueError(f"exit {result.returncode}, stderr={message!r}")
    files = output_manifest(output) if case.get("output_tree") else {}
    size = stdout.stat().st_size
    if not size and not files:
        raise ValueError("empty stdout and no output files")
    return size, digest(stdout), files


def compare(case, reference, candidate, timeout, *, additional_candidates=()):
    executables = {"reference": reference, "candidate": candidate}
    executables.update((f"candidate-{number}", exe)
                       for number, exe in enumerate(additional_candidates, 2))
    with tempfile.TemporaryDirectory(prefix="python-results-") as tmp, ThreadPoolExecutor(2) as pool:
        runs = {
            name: pool.submit(exercise, case, exe, Path(tmp) / name, timeout)
            for name, exe in executables.items()
        }
        def result(name):
            try:
                return runs[name].result()
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                raise ValueError(f"{name} failed: {exc} ({executables[name]})") from exc

        size, stdout_sha, files = result("reference")
        for name in list(runs)[1:]:
            other_size, other_sha, other_files = result(name)
            label = f"{name} ({executables[name]})"
            if (size, stdout_sha) != (other_size, other_sha):
                raise ValueError(f"stdout differs (reference {size} bytes {stdout_sha}, "
                                 f"{label} {other_size} bytes {other_sha})")
            for path in sorted(files.keys() | other_files.keys()):
                if files.get(path) != other_files.get(path):
                    raise ValueError(f"output file {path!r} differs "
                                     f"(reference {files.get(path, 'missing')}, {label} {other_files.get(path, 'missing')})")
        return {"stdout_bytes": size, "stdout_sha256": stdout_sha, "output_files": len(files)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_json", help="JSON object with script, args and optional stdin/output_tree")
    parser.add_argument("--reference", default="python3.15")
    parser.add_argument("--candidate", action="append", help="older interpreter to compare (repeatable; default: python3.12)")
    parser.add_argument("--timeout", type=int, default=120, help="seconds per command")
    args = parser.parse_args(argv)
    try:
        case = json.loads(args.case_json)
        if not isinstance(case, dict) or not isinstance(case.get("script"), str) or not case["script"]:
            raise ValueError("case must specify a script")
        if not isinstance(case.get("args"), list) or not all(isinstance(arg, str) for arg in case["args"]):
            raise ValueError("args must be an array of strings")
        if not isinstance(case.get("stdin", ""), str) or not isinstance(case.get("output_tree", False), bool):
            raise ValueError("stdin must be a string and output_tree must be boolean")
        if bool(case.get("output_tree")) != ("{output}" in case["args"]):
            raise ValueError("output_tree requires a matching {output} argument")
        if args.timeout <= 0:
            raise ValueError("--timeout must be positive")
        candidate, *others = args.candidate or ["python3.12"]
        print(json.dumps(compare(case, args.reference, candidate, args.timeout, additional_candidates=others)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"comparison failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
