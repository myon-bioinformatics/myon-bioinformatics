# `pytest_brief.py`

`pytest_brief.py` is a stdlib-only parent tool (ported from `browser-test-kit`). It installs only the
missing test dependencies and prints just the important part of a pytest run: failures, coverage and
the final counts. Consumer repositories vendor this file from here.

## What it does

1. **Minimal dependency install**
   - Reads `--requirements`. Without it, the default `tests/requirements.txt` is used only when that file exists; this repository no longer has one, so pass `--requirements` explicitly.
   - Uses the target Python's `pip` (>= 23.0) `--dry-run --report` to find packages that are not
     installed yet, so nothing is reinstalled needlessly.
   - Detects PEP 668 `EXTERNALLY-MANAGED` interpreters and adds `--break-system-packages` only there
     (never inside a venv).
2. **Run pytest and extract the summary**
   - Runs `python -m pytest -q -rfE -p no:cacheprovider`.
   - Prints only `FAILED` / `ERROR` lines, coverage lines (`TOTAL ...`, `Required test coverage ...`)
     and the final summary line (`X passed, Y failed in ...`).
   - When pytest fails before reporting results, prints the last `--tail` lines, including startup
     tracebacks reported with exit 1 by older pytest versions.
3. **Stdlib only**: runs as `python -S tools/pytest_brief.py`, loosely coupled to the pytest and pip it drives.

## Usage

Separate `pytest_brief.py` options from pytest's own options with `--`:

```sh
python -S tools/pytest_brief.py [pytest_brief_options] -- [pytest_options]

python -S tools/pytest_brief.py -- --cov=xprobe --cov-branch --cov-report=term --cov-fail-under=90
python -S tools/pytest_brief.py --requirements tool/python/requirements.txt -- tool/python/tests
```

### Options

- `--requirements PATH`: dependency file (default: `tests/requirements.txt` if present; this repository has none).
- `--tail N`: number of trailing output lines shown when something fails without a summary (default 15).
  It applies to both cases: a failed `pip install` (its stdout and stderr) and a pytest run that did
  not start or finish normally.
- `--python PATH`: interpreter used for pip and pytest (default: `sys.executable`).
- `--json`: print `{ok, exit_code, installed, lines, hint}` instead of text lines.
  Dependency failures use exit 3 and include an `error` field; the pip tail stays on stderr.
  A pytest startup/internal error can also return 3, without the dependency `error` field.

## Exit status

- `0`: all tests passed (or were skipped)
- `1`: test failures, or startup errors reported with this code by older pytest versions
- `3`: dependency analysis/installation failed, or pytest reported an internal error
- `4`: pytest usage error, including an explicitly requested plugin that cannot be found (pytest 9.2+)
- anything else: pytest's own exit code, passed through
