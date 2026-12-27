# Python runtime and CI setup policy

## Test on the newest 3.x (since 2026-11-29)

Across the fleet, implementation and tests follow the newest Python 3.x
(3.15 today). There is no "3.15 floor": per-version matrices, version
branches and per-version completion lists for 3.11–3.14 are retired. An older
version is confirmed by one SHA comparison against the newest result
(`python-result-parity`, below). `requires-python` and each README state the
versions with that backing (for example 3.11+ or 3.12+), next to "built and
tested on the newest 3.x", "3.12 confirmed by SHA comparison" and
"recommended: the newest 3.x". `fleet_check.python_floor` therefore accepts a
runtime matrix that starts above the declared floor, including `"3.x"`.
The rollout is tracked in #443.

The parent CI exercises Python 3.12 and 3.15. The Linux regression and desktop
portability suites use Python 3.15. The representative runtime-planner parity
case compares 3.12 with the same 3.15 reference. The existing 3.12 launcher
job and 3.15 regression job each run the stdlib smoke with python -S before
their pytest suite. This preserves offline vendor, import and workflow-trigger
checks without separate legacy runners. Older Python compatibility lanes are
retired; this CI change does not rewrite published package metadata or claim
that untested historical runtimes still work.

Those pytest jobs install the `dev` group from `pyproject.toml` and invoke
`uv run pytest`. The group lists lower bounds only. The parent's `uv.lock` is committed and
pytest workflows set `UV_LOCKED=1`, so the lock is the explicit source of resolved
versions and uv fails rather than rewriting it. The legacy unlocked launcher
probe is removed. The parent project metadata remains separate from the CI
selection until its own lock is updated. `pytest.ini`
puts the repository root on `pythonpath`, because `uv run pytest` starts the
pytest console script and does not insert the working directory the way
`python -m pytest` did. The dev group also includes `pip` so tools that resolve
requirements in the same interpreter, such as `pytest_brief.py`, still can.
`vendor_candidate.py` is started with `uv run python -S` so the pytest it
launches is the one in that environment. Stdlib smoke runs without site packages in the existing managed Python jobs.

Active parent workflows pin current official setup releases by full commit SHA,
with a version comment: setup-node v7.2.0 and setup-uv v10.4.1 (verified
2026-12-02). The uv executable uses `version: "latest"`, so it follows the latest
stable uv release at run time rather than promising an immutable tool version.
Python selectors, compatibility matrices, explicit patch pins and the parent
lock remain unchanged by that uv selection. These actions use
Node 24 and require runner v2.327.1 or newer; these jobs use GitHub-hosted
runners. Future updates must verify official release tags rather than copy
older pins from neighboring workflows.

The distributable `templates/vendor-child-ci.workflow.yml` also gets its interpreter
from setup-uv (Python 3.15, the same form as the parent workflows). Parent CI still
requires an enrolled child's copy to match the template byte for byte. At the
revisions recorded in `child-heads.json` no child carries a copy yet, so no existing
comparison changes; a child that adopts the template copies the new bytes verbatim.
This change does not retarget child locks, reusable workflows, or child-head
snapshots and does not claim that template rollout is complete. The Flutter
`non-dart.yml` that `vendor-consumers.json` approves by digest is the child's own
workflow. Flutter #235 migrated it to setup-uv with uv 0.13.3; parent #192
records that actual merge and the reviewed full-file digest. It stays unchanged
by this latest-uv update. Any later change requires coordinated child review
and a new parent-approved digest, not a template rollout or silent refresh.

The end state is uv management for every Python tool, including stdlib-only
single-file tools. A standalone copy is not a reason to leave a tool off uv.
When a standalone file is wanted, copy the file from the GitHub repo.
`pilot/vendor_dispatch.py` reads `vendor-catalog.toon` and, for an installable
repository root, runs `uv pip install` against the git URL at branch main.
Resolved commits are written back into that catalog's `commit` fields in the
CI workspace. Consumer repositories get no project file or committed lock from
this flow; the parent's own `uv.lock` above is separate.
Environments where uv does not apply (`python -S`, uv missing)
skip with a reason. `vendor.lock.json` and `child-heads.json` stay pinned. See
`docs/uv-git-source-migration.md`. That earlier uv-git-source migration did
not change child repositories or the child workflow template.

## Comparing a public result across Python versions

Keep the expected behavior and boundary assertions in the Python 3.15 suite.
For each deterministic cross-version contract, run the same input against the
same checkout on 3.15 and the supported older interpreters. The shared
`.github/actions/compare-python-results` action runs a case once under Python
3.15 and once per candidate on Linux, with separate temporary directories. Set
`candidate-versions` to `"3.12"` for the supported lower bound.
The default candidate is 3.12. The existing shared action delegates managed Python
command construction to the enrolled cli_args API (`uv_python_command`) and
installs the candidate versions in one uv call. The 3.15 driver remains the
reference; stdout is compared as exact bytes, without decoding. Each command
must exit successfully. Every
candidate is compared with the same reference length and SHA-256. For a file-producing command, give it an
`{output}` directory and set `output_tree` to true to compare relative filenames
and contents. Each command must produce evidence. A shared bug can pass this
comparison, so retain the independent expected-value tests on 3.15.

Each consumer owns its case in its own CI. The parent calls the shared action
from the `compare` job in `.github/workflows/ci.yml`, on relevant PRs and main
pushes, and on its existing schedule. It does not need an independent workflow
or manual run.
Choose a bounded offline input and keep writes inside the assigned temporary
directory. For version-specific, dependency-specific or platform-specific
behavior, retain its own test. Retire an older-version assertion when the
comparison exercises its observable contract. For local reproduction from the
consumer root, pass its workflow's case JSON to the parent tool:

```sh
python3.15 /path/to/parent/tools/compare_python_results.py "$CASE_JSON" \
  --candidate python3.12
```

### CPython 3.15.3 digest check

The existing stdlib smoke jobs record the actual Python patch version and
assert the SHA-256 of an ordinary output file through the parent parity helper.
They also check `hashlib.file_digest()` on `io.BytesIO` at the start, in the
middle, at EOF and beyond EOF.

- Before the update, CPython 3.12 and 3.15.2 hash the entire in-memory buffer.
- After uv supplies the final CPython 3.15.3 (scheduled for 2026-12-08) or a
  later 3.15 patch, the same check expects the remaining bytes, including an
  empty input at or beyond EOF. The ordinary output file still has the same
  digest on both interpreters. Check the actual 3.15 patch version in the
  smoke log and the existing runtime-planner comparison result.

The [CPython backport](https://github.com/python/cpython/pull/163081) defines
the stream behavior. [PEP 790](https://peps.python.org/pep-0790/#bugfix-releases)
tracks the release date. GitHub Actions owns the schedule, the parent smoke
test owns these expectations, and the shared parity action compares the
runtime-planner result once the two managed interpreters are available.

The same smoke lanes check the `datetime.fromisoformat()` boundary in
[CPython gh-162306](https://github.com/python/cpython/pull/163161). Python 3.15.2
accepts day zero with `24:00`; Python 3.12 and the patched 3.15 release must
raise `ValueError`. Valid `24:00` still rolls over on 3.15. Use next-day
`00:00` for shared fixtures. Check that rejected timestamps yield missing
durations in the fleet timing report.

## Explicit product scope

Use optional `product_paths` on the reusable change detection workflow or its
action to declare a product gate separately from workflow lint. Space/newline
separated Bash path globs match changed paths; bare patterns such as `*.py`
match root files only. A pattern such as `src/*` matches nested source paths.
Omit this input to retain the default product policy. Forced paths, ambiguous
names and unreliable/empty diffs still run product CI. Consumers should reuse
the same job outputs for product gates and suite selection instead of computing
a second Git diff.

## Selecting suites for a pull request

To opt in, pass a JSON `suite_paths` map to `reusable-change-detection.yml`
or directly to the `classify-changes` action. A path ending in `/` matches
everything below that directory. Other paths match individual files.

```yaml
with:
  suite_paths: '{"parser":["tests/test_option_suggestions.py"],"docs":["docs/"]}'
```

On a pull request, `selected_suites` is a JSON array to match against fixed
test commands. The selector and other job gates use the paths changed since
the pull request's merge base. Every changed path must match at least one
suite. A rename checks both paths. A path may select multiple suites when
they cover the same shared library. Omit shared configuration and fixtures
from the map to require a full run when they change.

Run only selected suites when `run_all` is exactly `false`. Run the full suite
in all other cases, including default pushes, manual runs, invalid maps, unmapped
paths and diffs the action cannot reliably inspect.
`suite_selection_reason` explains which branch was taken. Public repositories may set
`select_push: true` alongside `suite_paths`. The action uses the caller's
latest successful push among 30 recent runs on the same branch as the
base for all gates. The base must be an ancestor of the previous tip.
Cancelled and failed pushes never advance it. Public API failures, force
pushes and missing evidence require full CI. Keep a separate concurrency
group for scheduled full runs. The existing documentation, product, and workflow outputs remain available to callers.


The Linux pytest and desktop vendor-portability jobs run the `py_launch.cjs` suite on Python 3.15 and Node 26, sharing setup and JUnit upload (Python starts Node through cli_args, which owns its own tests). The Linux stdlib-floor job runs the stdlib smoke on 3.12 only. The redundant cross-product of older Python and latest Node is removed; desktop coverage uses the current interpreter. All produced reports are collected by the existing failure-identity job.


## Ubuntu-first routine CI

Ubuntu is the primary development and CI platform. Routine PR and push checks retain the full applicable Ubuntu product tests, the supported Python floor (3.12) and latest tested interpreter (3.15), Node 26, required gates and evidence. Generic macOS repetitions belong in existing scheduled full runs; keep targeted macOS checks on relevant platform, filesystem, architecture, browser, packaging or native-runtime changes where those contracts actually differ. Do not eliminate a platform-specific acceptance condition or a required check by changing a matrix. Keep Windows coverage unchanged unless its own evidence justifies a separate reduction. Do not introduce new workflows or a runner engine for this separation.

For the parent Python CI, the existing weekly schedule (`0 14 * * 1`, Mondays at 14:00 UTC) retains the Windows and macOS vendor/launcher lanes; PRs and pushes retain Windows and the Ubuntu checks. Each event's JUnit expected-reports list must match its selected matrix. Confirm actual scheduled macOS execution separately rather than inferring it from a successful Ubuntu PR. Measure wall clock, runner sum and queue separately, with unchanged test commands and candidate SHA scope.
