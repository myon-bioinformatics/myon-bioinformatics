# Shared tooling contracts and policies

## Shared Git observations

[gh_identity](https://github.com/myon-bioinformatics/gh_identity) is the sole owner of local Git observations and repository identity. This repository uses its locked provider; call the `git_*` APIs directly.

### File churn history

`git_log_numstat(root, since=None, max_count=10000, max_bytes=1000000)` returns
`{"commits": [...], "truncated": false}`. Each commit contains its observed
`commit` hash, committer `date` (`%cs`) and a `files` list. Each file contains
`path`, `orig_path` (null unless renamed), `added` and `deleted` (integers,
or both null for binary changes). Filenames use NUL-delimited Git output;
tabs, newlines and Unicode remain filename data. Empty commits remain visible.

Git's default history, merge and rename-detection behavior is retained. A
rename is reported under its destination with the original name recorded
separately, replacing ambiguous human `old => new` notation. `since` is passed
as one `--since=VALUE` argument; no arbitrary Git argv is exposed. Diff/textconv
helpers are disabled.

The operation observes at most `max_count + 1` commits to detect the count
limit, publishes at most `max_count` complete commits and sets `truncated`
when count or byte limits are reached. It omits a byte-truncated final commit
in full. Consumers must check `truncated` before presenting totals as complete.
Missing Git, invalid Git dates or non-worktrees raise `GitInspectionError`;
they do not become empty successful observations.

This API enables the Wave 2 repo_overview migration without a consumer-local
numstat/NUL parser. Consumers must vendor only after merge and pin the resulting
commit with provenance. It does not change the existing `git_log()` contract.

## Repository prerequisites

The parent owns this small connection between its already-adopted `gh_identity`
readers and optional JSON from `yourself.collect()`. It uses the Python standard
library and does not modify vendor enrollment or pins.

```sh
python -S /path/to/yourself.py --format json > /tmp/runtime-facts.json
python -S tools/preflight.py --root /path/to/checkout --require git --python-min 3.11 --runtime-facts /tmp/runtime-facts.json
python -S tools/preflight.py --root /path/to/checkout --require git --require gh --require-clean --require-token
```

It reports ghi capabilities and bounded Git status counts, without file paths or
identities. It only runs ghi's existing fixed version/status probes; no GitHub
API requests, installation, remote fetch, credential printing, or supplied code
execution. Token presence does not prove authentication, permission, or GitHub
availability. A truncated status cannot satisfy `--require-clean`.

The optional yourself JSON must use `collect()` schema version 1, not a runner
fingerprint or a diagnose report. Only OS/runtime fields survive; host and
directory facts are discarded. Reads are bounded to 64 KiB. Supplied facts are
labelled `freshness: not_verified` and do not decide the current Python check.
Run yourself again to compare local and CI environments; the tool does not claim
that a receipt belongs to the current checkout or runtime.

Exit 0 means the explicitly requested checks passed (an empty check list is not
an application readiness claim); exit 1 means a requested prerequisite failed;
exit 2 means invalid input or an unavailable observation, including a non-Git
root. No application or pipeline step is run.

For NagoyAction, run its existing project-specific doctor after these environment
observations, rather than inferring readiness from generic capabilities:

```sh
python -S /path/to/NagoyAction/nagoyaction.py doctor /path/to/pipeline.toml --offline
```

The c001 Aoi example correctly reported missing cached fetch manifests in this
checkout (exit 1) despite usable Python and Git. Missing optional `gh` was a
warning. This is evidence of a blocked offline run, not a completed pipeline.

## Discover files and production entry points by convention

Find lock validation, identity verification and pin collection entry points across parent tooling.

Use a sibling xprobe checkout with the convention-discovery API from
[xprobe PR #28](https://github.com/myon-bioinformatics/xprobe/pull/28).
For a fresh checkout, select this tested revision:

```sh
git clone https://github.com/myon-bioinformatics/xprobe.git ../xprobe
git -C ../xprobe checkout --detach 045b54dd35baf43758a484e458712ed5ad47ba24
```

The commands below run from this repository root. If xprobe is elsewhere,
replace `../xprobe/xprobe.py` with that checkout's path. They use Python's
standard library and work with `python -S`.

```sh
python -S ../xprobe/xprobe.py --symbols . --include vendor_sync.py --include 'tools/*.py' --symbol-pattern 'validate*' --symbol-pattern 'verify*' --symbol-pattern 'collect*' --brief
python -S ../xprobe/xprobe.py --discover --root . --include '*.yml' --include '*.toml' --include-hidden --brief
```

Repeat `--symbol-pattern` or `--include` to inject different naming conventions;
alternatives are ORed. `--symbol-kind class` (also `function`, `async_function`)
filters the selected definitions. For example, replace the name rules with
`--symbol-pattern '*Adapter' --symbol-pattern '*Reader' --symbol-kind class`
to look for class families. There is no required `tests/` path or `test_*` prefix.

Filename patterns match basenames or relative paths; symbol patterns match
short or lexical dotted names. Both are case-sensitive. Wildcard `*` spans
slashes/dots, so a parent-name match also selects nested definitions. Repeated
source definitions remain separate. This is a source inventory, not a count of
callable runtime members or an import/plugin registration mechanism.

JSON is the default for further processing; omit `--brief`. Exit status 0 means
complete matches, 1 means none, and 2 means errors, skipped inputs or truncated
output. Default bounds are 5,000 matched files, 1 MB per source and 1,000 symbols;
set `--max-files`, `--max-bytes`, `--max-matches` when needed. Hidden paths are
opt-in; dependency/build directories are excluded by default. Targets are parsed
without importing them. No `.gitignore` interpretation is implied.

### Observed trial

On 2026-10-21 at `2192ff22acafdd09e80ac722df91ee937aaedd5e`, the first command parsed
4 files and found 12 definitions with no errors, skips or
truncation. Examples:

- `vendor_sync.py`: `collect_lock_pins`
- `vendor_sync.py`: `collect_workflow_pins`
- `vendor_sync.py`: `validate`
- `vendor_sync.py`: `validate_child_heads`

The second command selected 24 YAML/TOML files at the same revision.
These are observations for that snapshot, not future expected counts. Full
query options, source SHA-256 values and results are recorded in xprobe's
[`docs/evidence/convention-discovery.json`](https://github.com/myon-bioinformatics/xprobe/blob/045b54dd35baf43758a484e458712ed5ad47ba24/docs/evidence/convention-discovery.json).

This is an explicit developer checkout, separate from existing vendored copies.
Existing vendor locks and CI/deployment configuration are unchanged; promoting
these APIs to an installed consumer requires its normal source-pin review.

## `pytest_brief.py`

`pytest_brief.py` is a stdlib-only parent tool (ported from `browser-test-kit`). It installs only the
missing test dependencies and prints just the important part of a pytest run: failures, coverage and
the final counts. Consumer repositories vendor this file from here.

### What it does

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

### Usage

Separate `pytest_brief.py` options from pytest's own options with `--`:

```sh
python -S tools/pytest_brief.py [pytest_brief_options] -- [pytest_options]

python -S tools/pytest_brief.py -- --cov=xprobe --cov-branch --cov-report=term --cov-fail-under=90
python -S tools/pytest_brief.py --requirements tool/python/requirements.txt -- tool/python/tests
```

#### Options

- `--requirements PATH`: dependency file (default: `tests/requirements.txt` if present; this repository has none).
- `--tail N`: number of trailing output lines shown when something fails without a summary (default 15).
  It applies to both cases: a failed `pip install` (its stdout and stderr) and a pytest run that did
  not start or finish normally.
- `--python PATH`: interpreter used for pip and pytest (default: `sys.executable`).
- `--json`: print `{ok, exit_code, installed, lines, hint}` instead of text lines.
  Dependency failures use exit 3 and include an `error` field; the pip tail stays on stderr.
  A pytest startup/internal error can also return 3, without the dependency `error` field.

### Exit status

- `0`: all tests passed (or were skipped)
- `1`: test failures, or startup errors reported with this code by older pytest versions
- `3`: dependency analysis/installation failed, or pytest reported an internal error
- `4`: pytest usage error, including an explicitly requested plugin that cannot be found (pytest 9.2+)
- anything else: pytest's own exit code, passed through

## Shared TypeScript compiler direction

Decision: 2026-10-09. For repositories that need TypeScript type-checking or
compilation, adopt the stable Go-native TypeScript compiler line (TypeScript 7+),
using a reviewed exact package version and the consumer's lockfile. Python remains
the default for Python tooling; JavaScript-only/stdlib repositories do not acquire
a TypeScript build just to conform.

Microsoft's [TypeScript 7.0 announcement](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/)
dated 2026-07-08 confirms a stable Go-native port distributed through the normal
typescript package and tsc executable. This policy targets that stable line, not
the historical native-preview package or an unpinned nightly. Do not infer the
latest patch from the announcement; resolve and record it at adoption time.

The native implementation accelerates compiler/tooling work. It does not mean
browser JavaScript runs as Go or that Deno automatically uses this compiler.
Preserve browser output targets and runtime compatibility separately.

### Consumer adoption

- Inventory tsconfig, TypeScript package/lock, CI commands and compiler-API users.
- Select a current stable compatible native release, pin it and record tsc --version.
- Run existing type-check/build/runtime checks at the same head before merging.
- If a tool requires the old TypeScript compiler API, retain an explicit scoped
  compatibility path rather than pretending it migrated. The 7.0 announcement
  documents a separate TypeScript 6 compatibility package and aliasing approach;
  recheck the current release's API availability during implementation.
- Keep web-ui consumers build-free unless they already require a compilation
  step; generated browser assets remain versioned and managed through existing
  vendor ownership.

This PR records the cross-repository rule. It does not claim consumer package
upgrades, compatibility checks, runtime benchmarks or a completed rollout.
Each consumer migration should identify its pinned release and validation result.

## npm Git distribution for shared Node tools

The parent repository is also a **minimal npm Git package**. It remains
`"private": true` to prevent accidental npm registry publication; this flag
does **not** prevent installation via an HTTPS Git dependency. Only
`py_launch.cjs` and LICENSE are distributed. Node >=26 is required; the parent's npm Git distribution CI runs on Node 26.
Node 24 is no longer covered by the parent launcher matrix.
The existing single-file `vendor/py_launch.cjs` usage is still supported.

For a child repository with `package.json`, add a **reviewed full commit SHA**
to its dependency map (substitute an actual 40-hex released parent commit):

```json
{
  "dependencies": {
    "@myon-bioinformatics/portable-tools": "git+https://github.com/myon-bioinformatics/myon-bioinformatics.git#<40-hex-commit>"
  }
}
```

Then **generate and commit** the child's `package-lock.json` once using
`npm install --package-lock-only`. CI must run `npm ci`, not an unconstrained
`npm install`; Git dependencies in the lock resolve to a specific commit.

```js
const pyLaunch = require("@myon-bioinformatics/portable-tools/py_launch");
// pyLaunch.run(scriptPath, argv, { noSite: true })
```

Do not add npm dependencies just to execute built-in Node functionality.
Do not replace direct imports of `vendor/py_launch.cjs` until each consumer
has updated its entry points, proven the same runtime/error contract, and
successfully run its complete CI. Keep the old vendor pin until that migration
is complete; afterwards remove that specific entry from `vendor.lock.json`
and its vendored bytes as a separate, reviewable change.

The parent `npm-git-package.yml` runs `npm ci`, packages the root through
`npm pack`, and installs that tarball into an unrelated temporary consumer
**offline**, verifying its exported API. It does not claim a live Git-hosted
install was tested. `uv.lock` is for the parent's Python test/dev environment;
`vendor.lock.json` still validates *unmigrated* raw copied files. This npm
metadata does not turn the parent's `pyproject.toml` into an installable
Python distribution.

## Browser evidence: parent-owned contract (Issue #56)

The `Browser capture evidence` workflow draws the 🛰️ dashboard from the checked-in
`site/evidence/observations.json.gz` (`scripts/unified_operations.py`, the Pages build's own `write_workspace`),
captures it with each SDK, waits for its open records to render and publishes separate PNG
and manifest pairs. Both engines are Python SDKs (`playwright`, `stagehand`), imported only by
`browser_evidence.capture`; the Stagehand lane uses a local SDK browser session and
requires no model credentials. Run either engine locally with its SDK over the existing pages and observe groups,
after starting the page you want to capture (`CHROME_BIN` picks the browser binary):

```sh
uv run --locked --only-group pages --only-group observe --with stagehand==4.2.0 python tools/browser_evidence.py capture --engine stagehand \
  --url 'http://localhost:8000/index.html#queue' --root build/browser --run-id run-123 --ready '#queue-list > article:not([hidden])'
```

For a local static site, the existing `capture-site` command uses BrowserTestKit's
`serve_static()` from the locked `observe` dependency group, rather than its
own HTTP server. Use the same groups as the browser evidence workflow:

```sh
uv run --locked --only-group pages --only-group observe --with playwright==1.64.0 \
  python tools/browser_evidence.py capture-site --engine playwright --site evidence-site \
  --root build/browser --run-id 123 --head-sha "$GITHUB_SHA"
```

The `record` command delegates to the existing locked BrowserTestKit `record_screenshot()` API.
It needs the `observe` group, not the `pages` group or either browser SDK.

Use a new output directory per run. `--ready` waits for a page-specific selector.
Each engine publishes its subdirectory only after the PNG and the manifest
validate. The manifest records the actual local checkout SHA (`--head-sha` overrides it).

- 🧾 `record` uses BrowserTestKit’s stdlib-only receipt API, accepts one existing PNG screenshot
  produced by either engine, and records engine, run ID, checkout SHA, relative
  path, size and SHA-256 in `browser-screenshot-evidence/1`.
- 📸 `capture` (and `capture()`) shoots with the engine's own SDK and calls the same BTK receipt API; Node callers reach it through `py_launch.cjs`.
- Playwright and Stagehand run **independently**. Neither is a prerequisite for
  the other; no paired screenshots, visual equivalence or double-pass gate.
- Engine-specific dependencies, prompts and launch options remain separate.
- The shared contract owns metadata and safe root-relative evidence paths, not
  visual assertions.
- Flutter/Dart/navigation behavior stays in the Flutter consumer.
- Do not delete consumer implementations until a parent engine runner exists,
  equivalent tests pass and the actual screenshot artifacts are inspected.

Example (after an engine produced `build/browser/shot.png`):

```sh
uv run --locked --only-group observe python tools/browser_evidence.py record --engine playwright --root build/browser \
  --screenshot build/browser/shot.png --run-id 123 --head-sha "$GITHUB_SHA" \
  --output build/browser/evidence.json
```
