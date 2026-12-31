# Shared public vendor placement and CI updates

`vendor_sync.py` is a single-file, stdlib-only tool. Consumers keep an explicit
`vendor-lock/1` allowlist; there is no automatic directory discovery or dependency
resolver. Include LICENSE files alongside code. A commit is always a full SHA.
`ref` is used only by `update`/`promote`, never by locked
`materialize`/`check`/`enroll`.

Each file has `repository` (owner/repo), `ref`, `commit`, `source`, `destination`,
`blob_sha` (Git blob SHA-1), and `sha256`. Paths are relative POSIX paths. One
repository/ref is resolved once per update, so related files share the same
candidate commit. Unrelated upstream commits with unchanged selected bytes do
not churn existing pins. Group coupled contract/generator files under the same
repository/ref. Include every imported upstream sibling explicitly.

A file entry has exactly these fields. The former optional `bundle` object
(`minpy-bundle/1`) is rejected since 2026-11-23: nothing is bundled any more,
and single files are vendored as they are.

```json
{
  "schema": "vendor-lock/1",
  "files": [
    {
      "repository": "myon-bioinformatics/xprobe",
      "ref": "main",
      "commit": "326acd667e13b21bf53ccc1590af960edf8cbf6c",
      "source": "scripts/xprobe_pytest.py",
      "destination": "vendor/xprobe_pytest.py",
      "blob_sha": "70fac53151e97f5f28d23f9961d3837b7a885ea8",
      "sha256": "c0ea71f9d971bf47a9f5f1794ef8a7f641dd17694ea8e7f29795d326c5229285"
    }
  ]
}
```

This minimal schema example is not a complete consumer manifest: add the upstream
LICENSE with its independently verified hashes before adoption.

## Recreating the locked files in CI

`python -S tools/vendor_sync.py recreate --manifest vendor.lock.json` (or `recreate(manifest, root)` from
Python) is the CI step that proves every checked-in copy can be fetched again from GitHub. It checks
the checkout copies, materializes the lock into an empty staging directory under the root (nothing in
the checkout can satisfy it), checks the staged bytes, moves them over the checkout copies one file at
a time, and checks again. A failed download or digest leaves the checked-in files in place, unlike
the inline "unlink every destination, then materialize" step it replaces. Placement is atomic per
file, not a transaction across the batch. It prints `{"schema", "mode": "recreate", "changed_paths",
"recreated"}`; `changed_paths` stays empty because the recreated bytes are the locked bytes.

Recreation must run in an isolated checkout. It rechecks the original manifest and checkout
bytes after downloads and each destination immediately before replacement, rejecting edits it
observes. This is not locking or compare-and-swap: writes racing the final verification and
replacement are unsupported. A failure during placement may leave earlier files replaced, and a
failure of the final check does not roll them back. Staging is removed in either case. Inspect the
checkout and preserve any concurrent edits; after resolving the cause and verifying the intended
lock state, rerun `recreate`. Do not delete the checkout copies as a recovery step.

A terminal HTTP 502/503/504 during the CLI call emits one GitHub Actions error
annotation with the HTTP status and allowlisted response host (otherwise `unknown`).
Retries, exit status, mandatory checks, and lock verification are unchanged. The
annotation excludes response bodies, URL paths, query strings and credentials.
[EoRR run 51948702631, attempt 1](https://github.com/myon-bioinformatics/Err-o-RoadRunner/actions/runs/51948702631/attempts/1)
showed `HTTP Error 503: Backend.max_conn reached` in this `recreate` step: the
setup JUnit identified the failed step, the test failure-identity had four missing
reports, and the sentinel did not run. The original host was not recorded; do
not infer it retrospectively. The annotation is intended to make the next actual
occurrence distinguishable from a test failure without changing retry behavior.

## Central consumer topology

`vendor-consumers.jsonl` is the parent-owned machine-readable registry of
cross-repository vendor placement intent. It answers **which repository consumes
which upstream source at which destination**. It deliberately does not repeat
commit, Git blob, or SHA-256 identity: the consumer's `vendor-lock/1` remains the
authority for the exact bytes actually adopted.

Source/consumer is a relationship per artifact, not a permanent repository
classification. A repository can own one shared artifact and consume another.
A repository must not enroll its own canonical artifact merely to make layouts
uniform. For example, `xprobe` owns `xprobe.py`; downstream repositories may
enroll it, but xprobe does not create a redundant self-consumer entry for
`xprobe.py`.

The canonical JSONL registry uses `vendor-consumers-jsonl/1`. Its decoded topology uses `vendor-consumers/1`:

- `repository`: the consumer repository.
- `lock`: the consumer's `vendor-lock/1` path; its topology should match the registry.
- `locked_ci` (optional): an approved locked verification workflow and its digest.
- `entries`: exactly `repository`, `source`, and `destination`. Exact
  commit/ref/blob/SHA-256 values stay in each consumer lock.
- Duplicate consumers or destinations, unsafe paths, and self-vendor entries are
  rejected.

The live registry contains the parent itself and the actively tracked
consumers in `child-heads.json`. Every consumer has a `vendor-lock/1`; the former
`state`/`legacy` fields (consumers without a lock) are retired and rejected.

Validate the central topology, or compare one checked-out consumer lock without
network access:

```sh
python -S tools/vendor_consumers.py validate
python -S tools/vendor_consumers.py compare \
  --consumer myon-bioinformatics/yourself \
  --lock path/to/yourself/vendor.lock.json
```

The CLI exits 0 for a match (or valid registry), 1 for topology drift, and 2
for input/schema/I/O errors. Drift still emits the full comparison JSON.

### Parent-owned inventory observation

`python -S tools/vendor_consumers.py observe --root . --commit SHA` reads the
canonical registry, catalog and child heads from the same exact local Git commit,
validates each through the existing owner module, and emits a deduplicated
`vendor-parent-observation/1` JSON document to stdout. A missing or malformed
record fails without partial output. No observation file is checked in.
The read-only gh_identity inventory accepts this document with
`repo-name-files OWNER --parent-observation -` (stdin), after its coordinated
[#185](https://github.com/myon-bioinformatics/gh_identity/pull/185) integration.
The GitHub scanner does not need to fetch or interpret parent storage formats.

### Canonical JSONL normalization

`python -S tools/vendor_consumers.py normalize` emits the canonical normalized JSONL to stdout without writing or updating the registry.
The header declares `vendor-consumers-jsonl/1` and may declare a shared
`default_lock` path. A consumer may omit `lock` only when the header supplies
that default; explicit paths still take precedence. Placement rows define one
exact source/destination/license mapping, and consumer rows reference those
definitions in their original order, retaining lock paths and locked CI
metadata. The content-derived 96-bit placement key is an index, not a
provenance digest. Conflicting or duplicate definitions, dangling or unused
references, duplicate destinations and invalid topology are rejected. The
existing validator and lock comparison still establish the same contracts.

Do not check in a second registry or accept legacy JSON as the current registry.
Only an explicitly selected immutable Git revision may read its historical
`vendor-consumers.json` record; selecting a revision with both or neither record
is an error. This preserves baseline comparisons across the cutover without a
live fallback. Keep `child-heads.json` and consumer locks as independent
observation/byte evidence. The catalog's recommendations must not be promoted
merely by changing serialization.


A comparison checks only repository/source/destination topology. It never
promotes a recommendation or treats the parent registry as evidence of the exact
bytes in a consumer checkout.

Keep the three ownership layers distinct:

1. `vendor-consumers.jsonl` — intended consumer/source/destination topology.
2. `vendor-catalog.toon` — reviewed recommended upstream baselines and
   enrollment policy.
3. Consumer `vendor.lock.json` — exact adopted commit/blob/SHA-256 identity.

Changing one layer does not silently rewrite either of the others. Consumer
migration and promotion remain explicit reviewed operations.

## Commands

```sh
python tools/vendor_sync.py --help
python tools/vendor_sync.py check --root . --manifest vendor.lock.json
python tools/vendor_sync.py enroll --root . --manifest vendor.lock.json
python tools/vendor_sync.py materialize --root . --manifest vendor.lock.json
python tools/vendor_sync.py update --root . --manifest vendor.lock.json
python tools/vendor_sync.py promote --root . --manifest vendor.lock.json
python tools/vendor_sync.py evidence --root . --manifest vendor.lock.json --runtime-evidence vendor-promotion.json
python tools/vendor_sync.py follow-main --root . --manifest vendor.lock.json
```

### Node launcher for vendored Python CLIs (`py_launch.cjs`)

Parent-owned `py_launch.cjs` is a single CommonJS module (Node >= 26, `node:`
builtins only) that spawns a stdlib Python script with argv passthrough, inherited
stdio, and exit-code forwarding (exit code 2 on spawn failure, missing
interpreter, signal, or a Node older than 26). A signal prints its name on
stderr. Set `jsonErrors: true` or `PY_LAUNCH_ERROR_FORMAT=json` to emit one
stderr object `{ok:false, code, message, hint, exit_code}` for those launcher
failures. The switch does not read argv, so the child tool keeps its own
`--json`. Library callers use `run(scriptPath, args, { python,
input, timeout, maxBuffer, maxInputBytes, responseMaxBytes, env, noSite, isolated, envVar })`
with `spawnSync`, surfacing stderr on failure. `maxBuffer` and `responseMaxBytes`
are mutually exclusive; `env` merges over `process.env` without injecting
`PYTHONUTF8` / `PYTHONIOENCODING`. Requires Node 26+. Interpreter resolution
order: explicit `python`, `process.env[envVar]`
(for example Ironmate's `IRONMATE_PYTHON`), `PYTHON`, `python3`, `python`, and
on Windows `py -3`. Python older than 3.9 is rejected with a clear message (exit
2). Explicit `python` or a set `envVar` rejects Windows `.cmd`/`.bat` paths (exit 2).
Non-strict `PYTHON` pointing at a batch shim is skipped with a warning so later
candidates (`python3`, `python`, `py -3`) can run. `-S` is optional per tool via
`noSite: true`
(default off). `-I` is optional via `isolated: true` (default off). CPython
treats `-I` as `-E` plus `-s` plus `-P`: every `PYTHON*` environment variable is
ignored (including `PYTHONPATH` set through `env`), user site is disabled, and
the script directory is not placed on `sys.path`, so sibling-module imports fail
unless the script inserts its own directory (for example
`sys.path.insert(0, os.path.dirname(__file__))`, as Ironmate `flow_workspace`
did when invoking `python -I -S` directly).

Add the `vendor-catalog.toon` recommendation only after the launcher is on
default branch (merge commit pin), then enroll with `vendor_sync.py` like any
other catalog source (`destination`: `vendor/py_launch.cjs`, plus `blob_sha`
and `sha256` from `inspect_source` or `vendor_catalog.py verify`). Thin
consumer wrapper (three lines):

```js
"use strict";
const { main } = require("./vendor/py_launch.cjs");
if (require.main === module) main(__dirname + "/your_tool.py", { envVar: "MY_TOOL_PYTHON", noSite: true });
```

Optional `package.json` `"bin"` can point at that wrapper for `npx
github:owner/repo#commit` style invocation; the vendored launcher stays shared.

Without a wrapper, call the vendored launcher directly:

```sh
node vendor/py_launch.cjs [--env-var MY_TOOL_PYTHON] [--site] [--] your_tool.py ARGS...
```

`--env-var NAME` (or `--env-var=NAME`) lets `NAME` choose the Python
interpreter. By default Python runs with `-S` (`noSite: true`): `site` is not
loaded, so the script must not depend on site-packages. `--site` drops `-S`
for tools that need site-packages (for example Playwright). Options go before
`your_tool.py`; everything after it is passed to the script unchanged. A lone `--`
ends the options, so the next argument is the script even if it starts with `-`.
If an option is repeated, the last one wins (`--site` twice is the same as once).

#### Calling a function or class by name (`call`, `--call`)

`call(scriptPath, target, args, opts)` imports `SCRIPT.py` from its path (its
`__name__` is the file stem, so the `if __name__ == "__main__":` block never
runs), resolves `target` as a dotted name, calls it, and returns the JSON-decoded
result. `args` is a positional array or `{ args, kwargs, init }`; `init` holds
constructor arguments when `target` is `Klass.method`. A bare class target
constructs the object and returns its fields. Return values are serialized as
JSON: dataclasses and plain objects become their fields, `set` / `tuple` become
lists, anything else (for example `Path`) becomes `str`. During the call `print`
goes to stderr so stdout stays one JSON document; `sys.argv` is `[SCRIPT.py]`, so
an argparse-style `main()` sees no stray arguments. The script directory is put
first on `sys.path` even under `isolated`, so sibling imports work. A Python
exception is a failed run (exit 1, traceback in `err.stderr`); `callRaw` returns
the `spawnSync` result instead of parsing it. Options are the same as `run()`
except `input`, which the request already uses.

```js
const { call } = require("./vendor/py_launch.cjs");
const info = call(__dirname + "/yourself.py", "collect", { kwargs: { include_host: true } });
const n = call(__dirname + "/tool.py", "Counter.add", { init: [100], args: [5] });
```

```sh
node vendor/py_launch.cjs --call collect yourself.py            # {"schema_version": 1, ...}
node vendor/py_launch.cjs --call add tool.py 2 3                # each ARG is JSON if it parses, else a string
node vendor/py_launch.cjs --call main tool.py '["--format","json"]'
```

### Shared child contract checks (`fleet_check.py`)

Parent-owned `fleet_check.py` (stdlib, Python 3.9+) replaces the per-child copies of
`test_vendor_lock.py`, `test_canonical_node_sources.py`, `test_parent_workflow_pins.py`,
`test_ci_python_setup.py`, the benchmark `-O` guards and the `*_node_entry.py` parity and launcher tests.
A child vendors it as `vendor/fleet_check.py` and keeps one `tests/test_fleet.py`:

```python
from vendor import fleet_check as fleet
ROOT = fleet.repo_root(__file__)

def test_vendor_lock():
    fleet.check_lock(ROOT, commits={"vendor/py_launch.cjs": "384f5dd…"})

def test_parent_pins():
    assert set(fleet.parent_refs(ROOT, skip=(".vendor-sync-tools",))) == {PARENT_WORKFLOW_PIN}
```

| Function | Returns / checks |
| --- | --- |
| `check_lock(root, lock, commits, sources)` | vendor-lock/1 rows: full-SHA `ref == commit`, placed bytes match `blob_sha` and `sha256`; `commits` pins chosen destinations; `sources` maps destinations to `(repository, source)` and a repository named there has no unlisted row |
| `sibling_uses(root, sibling_dirs, allowed, skip_dirs, exclude)` | `(file, use)` pairs for an Aoi subproject's no-sibling-imports test: top-level imports outside the stdlib and `allowed` (`import:<name>`) and string constants naming a sibling directory or a path under it (`path:<value>`); the child subtracts its reviewed exceptions |
| `check_actions(root, pins, workflow)` | every `uses: owner/repo@ref` is a full 40-hex SHA with a `# vN[.N[.N]]` comment (the parent's reusable workflows pass on the SHA alone); `pins` maps each action to its reviewed `"sha"` or `"sha # version"`; returns `(action, sha, version)` rows |
| `parent_refs(root, skip, only)` | every `uses: PARENT/…@ref` and parent checkout `ref:` (mutable refs kept, `None` when missing); checkouts at a `skip` path left out; `only` returns just the refs of the checkouts at those paths |
| `workflow_job(root, job, workflow, node_floor, setup, inputs, dispatch_lock)` | one top-level job's body. `node_floor=26`: the job requires a real unconditional, non-ignored `actions/setup-node@` step with a literal Node version at least 26 (all such setup steps must meet the floor) (runtime enforcement stays in `fleet_check.node(minimum=26)`; no imperative bash `node_major` guard is required). `setup="astral-sh/setup-uv@"`: exactly one such `uses:` step, before the first `python`/`python3`/`uv` command, holding every string of `inputs`. `dispatch_lock="vendor.lock.json"`: the vendor-dispatch verification (parent repository id, `git ls-remote` of `refs/heads/main`, `pilot/vendor_dispatch.py --manifest LOCK`, no `--record` or `-S`) |
| `python_floor(root, job, workflow)` | `(floor, versions)`: `[project] requires-python` is `>=FLOOR` and equals `uv.lock`; the `runtime` job of `runtime-compatibility.yml` lists versions that never go below the floor (`"3.x"` is the newest 3.x; the list may start above the floor), `include` rows stay inside the list, and it runs `python -S -m unittest` without `continue-on-error` |
| `vendor_staging(root, tool)` | every `Stage canonical vendor evidence` step runs `if: always()`, fails closed and is uploaded; with the parent checkout's `vendor_stage.py` each command is run on a copy of the locked bytes plus a newly enrolled row (exact members and SHA-256; a corrupt file exits 2 with no output); returns the commands |
| `sentinel_gate(job, suite, timeout, silence, deps, observation, junit, lane, runner, action)` | 🐺🎭 the job runs `suite` once under Err-o-RoadRunner's sentinel: one `stage: fetch` step of the parent's `sentinel` action before it, the folded `run: >-` exactly the sentinel command (`--timeout`, `finishes`/`not_hung` required, `keeps_talking` expected, then `-- suite`; no `\|\| true` or `--exit-mode`), and the next step of the action is `stage: gate` under the `hashFiles(...)` condition, never `continue-on-error`, with the `lane` scope and `sentinel-<lane>` artifact; `path:`/`observation:` only where they differ from the action's defaults; returns the three steps |
| `run_main(root, script, patch, optimized)` | `main()` in a fresh `python -S` (`-O` too); `patch` runs first with `g` = main's globals |
| `launcher_contract(root, env_var)` | the child's own `vendor/py_launch.cjs` bytes: missing interpreter → exit 2, argv/stdin/exit passthrough under `-S`, JSON `ENOINTERPRETER` line (env and `jsonErrors`), `assertNodeVersion` floor 26 without an upper bound, interpreter prefix kept before `-S -I`, no `sitecustomize` during discovery, library `resolvePython`/`run`/`main` honor `noSite`/`isolated` independently against a hostile `sitecustomize` (unprotected: "not suitable"), POSIX forwarding of SIGINT and SIGTERM in both orders, direct and after repeated acknowledged signals: exit 2, empty stdout, exactly one stderr line (text, or JSON `ESIGNAL` with `ok: false`) ending in `terminated by signal NAME` |
| `node()` / `node_parity(root, tool, env_var, *args, input)` | Node 26+ or `None` (an `AssertionError` in the GitHub Actions job named in `ci_jobs`, default `test`; `ci_jobs=None` means every GitHub Actions job); `(rc, stdout, stderr)` via `vendor/py_launch.cjs` and via `python -S` |

Children lock older `py_launch.cjs` bytes than the parent worktree, so each child runs
`launcher_contract` against its own vendored copy instead of keeping the per-child launcher tests. Enroll the catalog row after this module is on the default branch.
Python starts Node through the locked `cli_args.py` (`resolve_node`, `node_command`, `run_node`); there is no parent Python→Node launcher.

`--help` exits before filesystem/network activity. `check` is offline and fails
on missing or mismatching files. `materialize` reuses verified local copies or
fetches raw bytes at the locked commit, verifies both hashes, then places them.
It never resolves `ref`. `update` resolves the explicit upstream refs and checks
GitHub file metadata against downloaded Git blob hashes, records SHA-256, then
places the candidate files and updates the lock. It first checks every current
file against the old lock, rejecting missing files or local edits before any
network call. Use `materialize` explicitly if restoring missing/incorrect locked
copies is intended; updates never silently repair local edits. `materialize`,
`update` and `enroll` validate the whole download batch before writing;
placements are atomic per file, not a
filesystem transaction. `promote` is the explicit reviewed-baseline operation:
it uses the same update resolver, verifies the promoted baseline offline, and
prints a deterministic `vendor-promotion/1` receipt containing old/new commit,
Git blob SHA and SHA-256 identities. Promotion backs up the locked manifest and
all locked destination bytes and rolls them back if update or verification
fails. It never commits, pushes, opens a PR, or writes to GitHub. Run updates in a disposable clean checkout. Network,
missing-file and verification failures are nonzero (CLI exit 2).

### Enrolling new destinations

Use `enroll` after adding reviewed exact commit/blob/SHA-256 entries, including
the source's LICENSE, to a consumer lock. The complete lock and destination
paths are validated first. Every existing destination must already match its
locked bytes; a mismatch fails before any network call or placement. Only the
destinations missing at this initial check are selected for download, at their
locked commits. Enrollment never resolves `ref`, rewrites the lock, repairs a
local edit, or writes to GitHub. Repeated enrollment is a no-op.

All missing downloads and both digests are verified before placement, then
existing destinations are checked again. A file created during downloads is
left untouched if exact; a mismatch aborts before any new placement. Each new
file is staged and installed using a hard link, so a destination created even
at the final installation boundary cannot be overwritten. An exact file that
appears at that boundary is a no-op; a mismatch is an error. The destination
filesystem must support hard links; there is no overwrite fallback. Enrollment
finishes with ordinary offline `check`, and `changed_paths` lists only the
destinations this invocation created.

This is a verified download batch, not a filesystem transaction. An I/O error
during placement, or a conflicting file created after the final batch check,
can leave earlier verified new files installed. After resolving the error,
rerun `enroll`: completed exact files are retained and only missing files are
selected. Use an isolated checkout; concurrent changes to directories or the
manifest are unsupported. Observed destination and parent symlinks are rejected
before placement.

For a newly enrolled consumer, run `enroll` and then `check` before its usual
locked/candidate test sequence. Pin a canonical tool revision that supports
`enroll`; an initial `check` alone must still reject missing destinations.

For locked `materialize` and `enroll`, raw HTTP 403/429 also uses the anonymous public Git
fallback at the exact locked commit. Snapshots are cached by repository and
commit, so mixed historical pins remain independent. Returned commit/blob and
downloaded SHA-256 must match the existing lock; the lock is never rewritten.
Enrollment's fallback reads only sources selected as initially missing; already
verified local files are excluded from the snapshot request.
Other HTTP errors remain failures, and the whole batch is verified before writes.

Existing file permissions are retained; new files default to 0644. Manifest
collisions and duplicate destinations are checked case-insensitively.
The updater never imports candidate code or installs runtime dependencies. Upstream selection is not a compatibility guarantee: consumer CI evaluates the candidate in its disposable checkout. Files over 8 MiB are rejected; the scope is
small public shared Python modules and their licenses, not models or packages.
Only **public upstream repositories** are supported. Raw downloads and metadata
calls are anonymous; no environment token is read or sent. Anonymous API rate
limits apply to updates. HTTP 403/429 switches to anonymous public Git fetch
in a temporary bare object store, reading the same allowlisted regular files
and verifying their Git blob identities. Git must be available for this path
(as it is on Actions runners). User credential helpers/config are disabled.
If metadata already resolved a full SHA, the Git fetch uses and verifies that
exact SHA. No consumer Git changes or remote writes occur. Other download
errors, failed Git reads and digest mismatches remain nonzero; old bytes are
never substituted to make CI pass. Slash-containing refs are encoded as a `sha` query parameter on the
lightweight commit-list endpoint (`per_page=1`), which omits commit patches;
an empty result is an explicit error.

## CI-only updates

Consumer CI first uses `check` and `materialize` at the recorded full commits,
then runs `update`, `check` and the existing tests automatically. No human
manual-dispatch step is required. An ALM agent can use the same CLI sequence in
its checkout. A dispatch input `vendor-mode` may select `locked` for an explicit
baseline run; ordinary push/PR events and default dispatches use `update`.
Resolve each allowlisted upstream ref once per command and record the resulting
full SHA/blob/SHA-256 before testing. The executable updater itself stays pinned.

Updates modify source/license/lock files only in the disposable CI checkout.
They do not persist to main, create branches, push, open PRs or auto-merge. The
former reusable PR-proposal workflow and dedicated token/enable-flag contract
are removed. No additional token or repository secret is required. CI checkout
permissions remain read-only, and vendor tool checkouts disable persisted Git
credentials. Shared-tool pin changes remain explicit infrastructure changes.

### 🔁 Follow main (2026-11-28)

自分の `myon-bioinformatics/*` 由来は固定せず main を追う。外部（actions/checkout など）は SHA 固定のまま Dependabot。

| 🎯 | 🔁 main へ | 📌 そのまま |
|---|---|---|
| 📦 vendor.lock.json | 自分の行 `ref: "main"`、`commit` は最後に置いた main（`check` は今まで通りバイト照合） | 他人の行 `ref == commit` |
| ⚙️ `uses:` / checkout | `myon-bioinformatics/…@main`、`repository: myon-bioinformatics/…` の `ref: main` | 外部 action `@40桁SHA # vX.Y.Z` |
| 🐍 pyproject | `git+https://github.com/myon-bioinformatics/…@main`、`branch = "main"` | 他人の git 依存 |

- `vendor_sync.py follow-main` が上をまとめて書き換え、`uv_upgrade`（`uv lock --upgrade-package` に渡す名前）を JSON で返す。
- `update --to-ref main`（`--only` なし）は全行の ref を main にする。バイトが同じなら commit は動かさない。
- 📜 毎時: 子は `agents-check-cron` に毎時の cron を渡す。その回は親の `templates/agents/<Repo>.md` と自分の `AGENTS.md` が違うときだけ follow-main を走らせる（同じなら数秒で終わる、読めなければ走らせる）。親で AGENTS.md を変えると1時間以内に子へ届く。
- 🔒 lockの自動採用は二段階: `ci_status.verify_provider_main` が提供元の `main` / exact SHA / push / 最新attempt / 明示された必須回帰ジョブ（📜 `docs/fleet-conventions.toon` の `provider_main_jobs`）の成功を既存 `gh_identity` と `verify_workflow` で確認し、その候補だけを `vendor_sync` に渡す。通常は提供元ごとにSHA解決・CI判定は一回。承認後は同じSHAから取得し、blobとSHA-256を照合する。既存の利用側check/pushは別の必須段階として残す。
- 現main自身のCIが成功した場合も、直接の親を選んだ場合と同じ `verify_provider_advance` で全旧pinからの祖先関係を確認する。後退・分岐・観測不能ならproviderグループを保持する。祖先証跡はSHAごとに一度取得し、push直前には最新利用側mainの全旧pinを包含するか相対補集合で照合する。古い承認による巻き戻しは拒否する。
- push直前にも最新のmainを基準として、実際のroot vendor lockの新規採用行と承認済みのrepository/SHA/source/destination/blob/SHA-256を完全照合する。rebase前の証跡は同一行だけに再利用し、生成処理による未承認の差し替えは拒否する。既存のoffline lock検査も実行する。
- 提供元のCI未実行・失敗・取消・必須ジョブskip・別SHA・途中の観測・未登録のCI条件は採用不可。他の正常な提供元の更新は続ける。既存の `follow.json` に `upstream_ci`（repository、head_sha、decision、run/attempt/必須ジョブの検証結果）を残す。すでに採用済みの同一SHAは再取得・再判定しない。
- 🚚 CI承認済みの固定SHAでsourceが消えた場合は、同じSHAの完全なtreeで一意の同一blob、次に一意の同名通常ファイルを移設候補にする（`repointed`）。同名は意味的同一性の証明ではない。候補のblob・SHA-256を照合し、利用側の回帰検査と最終承認行照合を通す。sourceが変わる場合はバイトが同一でも新SHAを記録する。
- 🧊 行き先が決まらない場合は提供元グループ全体の旧lockとバイトを維持し、`stuck` に記録する。ほかの検証済み更新をpushした後、従来どおり実行を赤にする。部分的なvendor採用は行わない。
- 提供元CIの必須ジョブ名は親の `ci_status.py` に宣言する。未登録時は保留する。既存の定期laneは同じ親ツールSHAのobserverとlocked gh_identity/cli_argsを一時領域へ配置する。新しい更新ワークフローは作らない。
- 現mainのpush runが完全な検索で未発見の場合だけ、直接の単一親SHAを候補にする。親自身の必須CI成功と全旧lockからの祖先関係（後退なし）が必要。現mainを検証済みとは扱わない。`requested_head_sha` と `parent_selection` を既存の証跡に記録する。失敗・実行中・skip・観測不能からは遡らない。
- このゲートは `follow-main` の自動vendor lock採用とAoiの既存subtree同期が対象。BlueProbe・QueRyu・SakAnalyticsは、通常push CIが完全な検索で未発見の場合に限り、`verify_provider_adoption` が実際の直接親のschedule run（生成時刻前2時間、attempt 1）と既存の `follow-main-evidence` ZIPのdigest・候補commit/tree・check履歴、JUnit識別情報、必須ジョブのscheduled checkout tree検査を照合する。成功は `event=schedule` / `evidence_kind=scheduled_publication` として記録し、push CIと混同しない。未登録の提供元、欠測、通常pushの失敗などはこれで上書きしない。DRAgoWingのPages生成コミットは別の証跡契約であり、この経路では保留する。明示的な候補作成用update/promoteや、既存のworkflow/uvのlive `@main` 参照はこのゲートの対象外。
- 📌 workflow の行に `📌` を書いた固定（データのスナップショットなど、わざと固定するもの）は書き換えない。
- `.github/workflows/reusable-follow-main.yml`: ⏰ schedule（自動）だけで follow-main（手動実行はしない） → `uv lock` → `after` → commit → `check` → 最新mainへrebase → 必要時のみ再生成・再check → 非強制push。PRではpreview/checkのみ。
- `check` 未指定で差分がある場合は **push禁止**。変更がなければcheck・pushとも省略。`after` は生成物を更新する呼び出し側の責務で、rebase時は `uv lock` と `after` を再実行する。
- `before` を宣言した履歴付き同期は、検査前に main を再取得し、競合時は最新の main から隔離 worktree でネイティブな準備・生成をやり直す。古い subtree を rebase せず、以前の計画・JUnit は `follow-main-attempts/` へ退避する。root workflow の変更や履歴の非祖先関係は拒否し、再計画後は新しい commit の全検査を実行する。`history_replans`、`check_history`、`check_elapsed_ms`、`precheck_remote_sha`、`conflict_phase` で再計画・実検査時間・検査前後の競合を区別する。ネイティブ再計画入口が無い履歴付き候補は検査前の競合を拒否し、既に実行した検査の証跡は保持する。この段階では検査単位の再利用はしない。
- `follow-main/1` の `check_publication` は実検査の件数・経過msを `published_exact`（公開commitそのもの）、`published_tree_only`（過去の履歴なしtree再利用を読むための区分。新しい検査では0件）、`not_published`（この実行では公開につながらなかった検査）、`preview`（意図した非公開検査）に排他的に分ける。全区分の合計は `check_history` の合計と一致する。再計画ごとの `history_replans` は該当候補だけの件数・時間・検査SHAを持つ。未検査候補へ以前の検査を転記しない。未公開時間は短縮可能時間の推定ではなく観測値であり、tree-only はcommitの検証証明ではない。
- `scripts/follow_main_guard.py` は新規生成ファイルもstageするが、`.github/workflows` の変更はGitHub tokenでpushできないため検証前に除外し、差分をArtifactに残す。不要な未追跡ファイルが混入しないよう生成先や.gitignoreを管理する。
- 検証前後のworktree変更を拒否し、検証済みGit commit SHA・tree SHAとpush候補の両方を一致させる。同時main更新の場合は非強制pushとrebase・再生成を最大3回試み、commitまたはtreeが変われば再checkする。
- checkはGit履歴やコミットSHAへ依存し得るため、tree一致でもcommitが異なる場合は再検証する。JUnitは実際に検査したcommitだけに紐付ける。
- 通常CIが `.vendor-sync-tools/tools/vendor_stage.py` による証跡stagingを宣言している場合、follow-mainも同じ親SHAの `vendor_sync.py`・`vendor_stage.py` をignoredな作業領域に用意してから候補を検査する。ツールを候補treeへ混入させず、検査省略もしない。
- `GITHUB_TOKEN` のpushでは後続push CIは起動しない。`follow-main-evidence` Artifact（14日）に `follow-main/1` JSON・更新元SHA・共通ツール取得元SHA・検証済みcommit/tree SHA・最終commit/tree SHA・check回数・push成否・失敗理由を記録する。失敗時も保存する。 監視側は `status == pushed`、`pushed == true`、`check_runs > 0`、`final_commit_sha == 現main SHA`、`validated_tree_sha == final_tree_sha == 現main tree SHA` をすべて照合した場合のみ、その更新を候補検証済みと扱う。独立したpush CI成功とは区別し、証跡欠落・不一致は未確認とする。
- pytestを使うfollow-main呼出元は `junit-report: true` と `--junitxml="$RUNNER_TEMP/follow-main-junit.xml"` を宣言できる。候補checkごとに古いJUnitを消し、失敗時はattempt固有名 `junit-follow-main-<attempt>` で保存する。監査JSONには最後にcheckしたcommit/tree/exit codeと、worktreeが変化していない場合に限ったJUnitの候補SHAを記録する。親のREADME定期laneでは別のread-only `failure-identity` が `producer-failed` とこの候補SHAを既存collectorに渡す（不明時は空、イベントSHAで代用しない）。JUnit生成前の失敗は従来のErr診断・受付票に接続する。異なるattemptの証跡を原本の代わりに使わない。ほかの利用側は同じ宣言で順次接続する。
- 回帰テスト: `python -S -m unittest discover -s tests -p test_follow_main_guard.py -v`。

## Current-main audit, 2026-10-03

Read all eleven supplied repositories' main trees and open PRs. No vendor-update
automation PR was present. Provenance uses several existing shapes; migrate each
consumer's provenance tests/readers deliberately to the lock, rather than
guessing field aliases or overwriting legacy provenance behind their back.

| Repository | Existing copies / current overlap | Rollout order |
| --- | --- | --- |
| yourself | vendor/xprobe_pytest + LICENSE; JUnit #7 merged; thin-main #5 separate | First small placement/CI update pilot |
| nvd_nist_known_vulns | Same adapter provenance shape as yourself | Reuse tested pilot |
| convert_img_fmt_to_webp-CUI- | Adapter under scripts; different provenance fields | Adapt paths and provenance checks |
| ascii_artist | Five shared metadata/resolver/inspector modules; JUnit #27 merged | Group related source files |
| markdown | Same five modules; JUnit #88 merged; identity #86 open | Avoid overlap with #86 |
| mcp-toolcall-lab | Seven vendor modules; JUnit #95 open | Preserve test-only boundary; coordinate #95 |
| Ironmate | vendor modules plus root provenance helper; identity #57 open | Avoid overlap with #57 |
| browser-test-kit | browser-test and evidence scripts; gh_ops removed in favor of parent | Coordinate consumer lock updates with parent registry |
| web-ui | tool/vendor grouped metadata provenance + LICENSE | Preserve grouped-source contract |
| xprobe | Parent LICENSE snapshot only (`vendor/myon-bioinformatics-LICENSE`) | Upstream source of `xprobe.py`; locked consumer of the parent LICENSE only, no self-consumer entry |
| myon-bioinformatics | Shared inspector/workflow source, no vendor directory | Own public placement/update tool |

The older JUnit report's missing `artifact-pattern` concern is already addressed
in yourself's merged #7 (`test-report-*`). A commit looking old does not by itself
prove byte drift: xprobe #7 changed tests/docs/CI, not the adapter source. The
child `-c os.devnull`/rootdir concern and CLI/import/README issues remain separate
checks; this automation PR does not claim they are all resolved.

For each consumer: adopt a complete lock preserving current bytes first, migrate
provenance checks, verify offline local tests, then wire CI placement and automatic updates
to a reviewed shared-tool commit. Verify locked and candidate test runs. Current deployment/Pages and
runtime dependency policies are unchanged.


The offline `evidence` mode derives `vendor-evidence/1` locked paths from the validated lock and manifest. Generated runtime receipts are passed with repeatable `--runtime-evidence` and remain separate; path collisions fail. This operation does not access the network or require receipt files to exist.


## Canonical artifact staging (#44)

`vendor_stage.py` lives beside `vendor_sync.py` in the parent repository. Fetch
both via a full-commit pinned checkout and invoke the shared script directly:

```sh
python -S .vendor-sync-tools/tools/vendor_stage.py --root . \
  --manifest vendor.lock.json --output build/vendor-evidence
```

Upload the generated directory. The lock alone defines the locked membership;
adding an enrolled source or license requires no staging path-list edit.
`--runtime-evidence` names required supplemental files.

The generated `vendor-evidence.json` holds `vendor-evidence/1` locked and runtime
arrays and a `sha256` map for every copied file. Runtime paths cannot
collide with lock members or the generated manifest. Required inputs, regular-file paths, byte
identities, case-insensitive collisions, path ancestry, and output paths are checked
before creating the directory. Existing output, symlink components (including
in-root and dangling links), traversal, metadata-name collisions, and source/output
overlap are rejected. Source bytes are read once, verified against the lock, and
then copied; a copy failure removes the partially staged directory. The command is
offline, stdlib-only, and never imports vendor modules. Use an isolated checkout;
concurrent directory/manifest changes are unsupported, as in `vendor_sync`.

## Recommended baseline catalog (#46, first phase)

`vendor-catalog.toon` is a separate, explicit recommendation, not a consumer
lock or an alias for development main. `vendor_catalog.py` (stdlib-only, beside
canonical `vendor_sync.py` in this repository) provides read-only operations:

```sh
python tools/vendor_catalog.py validate
python tools/vendor_catalog.py compare --lock vendor.lock.json --consumer owner/consumer
python tools/vendor_catalog.py verify
```

The parent `vendor-catalog.toon` and consumer-held catalog snapshots must
always declare `source` explicitly. Missing paths are rejected; callers must
migrate their data rather than infer a path from the repository name.

`validate` and `compare` are offline. `verify` reads public Git objects into a
throwaway bare repository through `vendor_sync.inspect_source`; it requires Git.
It verifies the full resolved commit, regular-file tree mode and Git blob against
retrieved bytes, and computes SHA-256. It never imports the source. Output is JSON;
invalid input or retrieval errors exit 2. No command places consumer files,
rewrites locks, promotes, commits, pushes, or creates PRs. Verification is identity
evidence, not candidate compatibility CI or an import-safety assessment.

### Contract: vendor-catalog/1

The top-level fields are exactly `schema` and nonempty `tools`. Each tool has
`repository` (`owner/repository`), `commit` (40 lowercase hex characters),
`source` (relative POSIX path to the recommended file), and nonempty audit
`reason`. Omitted `source` is rejected; there is no repository-name default.
Each repository name must normalize to a valid Python identifier by lowercasing
and replacing `-` and `.` with `_`, rejecting Python keywords; two different
repositories (even under different owners) whose names normalize to the same
module identity are rejected so independent `vendor/<module>.py` paths cannot
collide. Repository strings that differ only by case refer to the same consumer
and do not trigger a normalization collision. A stdlib min artifact is a second
tool on the same repository, with `source` `<stem>_min.py`, not a second
repository (normalized repository module names therefore do not collide).
Optional `consumers` records per-consumer policy exceptions or explicit enroll
decisions. Unknown fields and duplicate repository/source pairs are rejected.
The recommendation unit is an independent source artifact,
identified by repository/source, rather than an entire repository release.
Different sources from the same repository are intentionally allowed for
standalone helpers; each carries its own explicit recommended commit. This does
not express coupled-file dependencies, a shared-commit constraint, compatibility
between sources, or atomic multi-file promotion. Coupled artifacts need a future
explicit grouping contract; multiple entries alone must not imply such guarantees.
A future incompatible contract needs a new schema version.

```json
{
  "schema": "vendor-catalog/1",
  "tools": [{
    "repository": "owner/shared_helpers",
    "commit": "1111111111111111111111111111111111111111",
    "source": "helpers/standalone.py",
    "reason": "Illustrative override, not a live recommendation",
    "consumers": {
      "owner/selected_consumer": {
        "enrollment": "enrolled", "reason": "reviewed_consumer_use"
      },
      "owner/incompatible_consumer": {
        "enrollment": "skipped", "reason": "requires_external_package"
      }
    }
  }]
}
```

Enrollment decisions use one shared rule: an explicit `consumers` decision takes
precedence over the tool's explicit `default_enrollment`. Both accept `enrolled`
or `skipped` with a machine-readable lowercase snake_case reason. With neither
setting, an already adopted source remains `enrolled` with
`reason: already_locked_by_consumer`; an unadopted source is `skipped` with
`reason: explicit_consumer_only`. Comparison reads adoption from the supplied
lock; the fleet registration plan reads it from `vendor-consumers.jsonl` and only
plans for registered consumer repositories. A catalog recommendation alone does
not propose a new copy or reintroduce a removed copy. New enrollment requires an
explicit consumer decision or an explicit tool default, and removing unused
copies does not require per-consumer skip exceptions.

Enrollment here is **policy**, not proof of placement, runtime use, safety, or
passing tests. Catalog maintainers must assess the Issue #46 inert single-file/
stdlib threshold before publishing a recommendation. Existing adopted copies
continue to receive candidate comparisons unless explicitly skipped. Skip neither
removes existing locked entries nor hides their comparison, and the registry's
adopted topology, source provenance and byte audits remain mandatory. LICENSE
remains separately and explicitly locked under the existing vendor rules; this catalog is not a complete
placement manifest. Source overrides do not infer source renames in old locks.
Changing a source path, even at the same commit, intentionally reports `missing`
when no lock entry matches that new repository/source. Treat it as a new artifact:
explicitly review its source identity, LICENSE and destination before enrollment.
The old lock entry remains independent; this read-only comparison neither maps
the old source to the new one nor removes or rewrites it.

Comparison matches repository (case-insensitive) and exact source path, retaining
all matching lock entries including their destinations, commit/blob/SHA-256 and
ref. `missing`, `at_recommended`, and `different` describe commit pin equality
only, without assuming ancestry or claiming byte parity. Unrelated entries such
as LICENSE are outside that tool's comparison. Even identical source bytes at
different commits report `different`; malformed locks fail existing
`vendor_sync.validate` unchanged. Consumer locks remain authoritative for all
existing materialize/check/enroll operations.

Initial recommendations deliberately retain the parent's existing gh_identity
pin and the previously adopted xprobe JUnit bridge baseline, not today's moving
main. A later recommendation is a reviewed catalog commit. Development heads,
consumer locks, and catalog commits advance independently. Candidate CI,
fleet compatibility receipts, automatic PR creation and coordinated promotion
remain future phases; the candidate CI connection below does not change existing
development-head CI update behavior.

## Recommended candidate CI (#46, second phase)

`vendor_candidate.py` reuses the catalog, consumer registry and canonical
`vendor_sync` Git snapshot/digest/check operations. The first connected consumer
is this parent repository; the proving artifact is `gh_identity.py` and its
explicitly locked LICENSE. `.github/workflows/vendor-candidate.yml` automatically
runs on relevant PRs/main pushes, and supports manual dispatch, on development/test Python 3.11
and 3.14 with read-only permissions and no persisted checkout credentials.

```sh
python -S tools/vendor_candidate.py --root . \
  --consumer myon-bioinformatics/myon-bioinformatics \
  --repository myon-bioinformatics/gh_identity --source gh_identity.py \
  --test tests/test_gh_ops.py --output ../candidate-results
```

The output directory must be new, outside the consumer root and without symlink
components. The registered lock topology and all locked source bytes are checked
before fetching. The catalog selects a full commit, independently of `ref` or
upstream main. Source and LICENSE are fetched together from that exact Git
snapshot; resolved commit, regular-file mode, Git blob and SHA-256 are checked
before placement. Candidate metadata uses the verified source bytes, never an
unverified catalog digest. Files and a temporary candidate lock are placed only
in a disposable copy of the consumer. Other locked artifacts retain their pins.
The original consumer lock, source files, catalog and registry are never written.

Tests are explicit trusted consumer Python paths supplied by the workflow/operator;
they are not catalog-provided commands. `tests/test_gh_ops.py` exercises the actual
parent gh_identity loader and its callers, rather than testing only upstream code.
Candidate integrity is checked again after tests. This copy isolates accidental
relative writes; it is **not a security sandbox** for malicious tests. Concurrent
input changes and coupled multi-source recommendation groups are unsupported.

`verification.json` uses `vendor-candidate-verification/1`:

- `success` / `candidate_compatible`: identity checks and selected tests passed,
  with nonempty JUnit and no skipped cases. This is compatibility evidence only
  for the named tests and Python environment, never promotion authorization.
- `mismatch`: locked/candidate identity mismatch or test failure. The original
  lock remains unchanged.
- `unverified`: retrieval/runner/input failure, explicit skip, missing enrollment,
  absent tests, missing/invalid/empty JUnit, or skipped cases. Never treated as a pass.

The receipt records the consumer/tool, selected recommended commit, original lock
SHA-256, normalized catalog/registry SHA-256, locked and candidate file identities,
selected test paths, test exit status/output, JUnit SHA-256 and `promoted: false`.
Successful CLI exit is 0; all other outcomes exit 2. Candidate JUnit is retained
when produced, including failed tests. Actions uploads diagnostic JSON/JUnit even
when verification fails, plus the offline verifier regression JUnit. The artifact's
workflow run/head provides the consumer revision identity. Output creation errors
exit before verification; otherwise input errors produce an unverified receipt.

This phase neither updates recommendations nor promotes/commits/pushes/opens PRs
from CI. Baseline recommendation remains a separate reviewed catalog change.
Fleet fan-out, consumer-specific test selection contracts, reusable compatibility
receipt validation, release-train aggregation and coordinated promote remain
follow-up work. Existing development-head CI update behavior is unchanged.

### First live candidate result

On 2026-10-11 the parent lock used gh_identity `c950ed3882f05668575b7298a67bc811e9cf925a`,
while the catalog recommended `fc2c527257b12eb99c00637bbae74f8988fd6bf4`.
Exact candidate retrieval/digests passed, but the parent tests produced 123 passed
and one failure: `test_default_open_prs_uses_bounded_canonical_search` needs
`gh_identity.search`, absent from the recommended revision. The receipt reports
`mismatch` / `tests_failed`; the candidate Actions job is intentionally nonzero
until a separate reviewed recommendation or consumer compatibility change.
Do not suppress this test, advance the catalog implicitly, or promote this candidate.

### Explicit compatible recommendation

The earlier reviewed recommendation was gh_identity
`c950ed3882f05668575b7298a67bc811e9cf925a`, the then-installed parent baseline
providing the required canonical search API. On 2026-12-04 the catalog candidate
was advanced to merged `bc31ba5598c5e7e3ad14be29d2f47bdbd5f72841`
([upstream push CI](https://github.com/myon-bioinformatics/gh_identity/actions/runs/47224160514))
to validate the strict commit/tree identity contract after the failed follow-main
run 47242476761. The existing candidate workflow now tests both gh_ops and the
duplicate-files adapter. This recommendation is not promotion; the runtime
`vendor.lock.json` and vendored source/LICENSE are not changed by this review.

`docs/vendor-catalog-verification.json` and the initial coverage report are historical
snapshots of the earlier catalog, not verification receipts for this recommendation.
Current compatibility evidence comes from the candidate workflow for this commit.

Equal recommended and installed commits do not skip verification: source and LICENSE
are still fetched from the exact commit, their identities checked, and the real
consumer tests run in the disposable copy. Fetch or test failures remain non-success.

## Read-only fleet registration plan (#46)

`vendor_fleet_plan.py` combines the reviewed recommendation catalog and
parent-owned consumer topology into a **read-only** registration worklist:

```sh
python -S tools/vendor_fleet_plan.py --consumer myon-bioinformatics/Ironmate
python -S tools/vendor_fleet_plan.py
```

It emits `vendor-fleet-plan/1` JSON with one row per selected consumer and
catalog tool: `registered`, `needs_registration`, or `skipped`.
A missing registration has a null destination:
the planner does not invent a placement path or copy any bytes. Skips include
their explicit policy reason, and an existing enrolled relationship is
reported even if a newer catalog default skips it. An optional repeatable
`--consumer` limits the report to known registered consumers.

This is **not** a replacement for `vendor_consumers.py compare` (which
compares an actual lock), `vendor_catalog.py compare` (which compares
recommended commit pins) or `vendor_sync.py check` (which verifies bytes).
`candidate_compatibility: unverified` is always explicit: a registration
plan never means tested, safe to promote, or fully installed. Only the
existing registered fleet is covered here; repository discovery is the
`targets` command below. The registration plan makes no network calls, imports
no candidate source, and performs no filesystem writes.

Parent CI automatically emits the read-only JSON report as the
`vendor-fleet-plan` artifact when the catalog/registry/planner changes
and also supports manual dispatch. Since existing registrations may
intentionally be incomplete, this report is **advisory** and does not
silently fail the workflow for every candidate. `--fail-on-missing`
provides an explicit strict exit-1 check for a selected consumer cohort.
Canonical source artifacts owned by the consumer itself are excluded,
because self-vendoring is forbidden by the registry contract. For a new
registration request, add a reviewed catalog entry or explicit consumer
relationship in the parent; this alone does **not** mutate the child's
lock or place files. An eventual parent-led candidate PR still requires
source/LICENSE verification and the consumer's CI gates.

### Fleet entry point: discover, graph, plan, test, report

The same file is the one entry point for cross-repository work, the way
`python -m unittest discover` is for tests. Without a command it prints the
registration plan above, unchanged. With a command it discovers its targets from
records that already exist and aggregates one result:

```sh
python -S tools/vendor_fleet_plan.py targets --checkouts ..          # 🎯 target / 🚫 excluded / ❔ insufficient
python -S tools/vendor_fleet_plan.py graph   --checkouts .. --check  # 🔗 edges, 🔁 mutual repositories, ⭕ execution cycles
python -S tools/vendor_fleet_plan.py impact  py_launch.cjs --checkouts ..
python -S tools/vendor_fleet_plan.py plan    --checkouts ..          # 🌊 dry-run (default)
python -S tools/vendor_fleet_plan.py plan    --changed py_launch.cjs --checkouts .. --apply
python -S tools/vendor_fleet_plan.py test    --checkouts .. --repos cli_args,xprobe -p 'test_*.py' -k runtime --jobs 4
python -S tools/vendor_fleet_plan.py report  --fetch --previous old.json --format markdown --out new.json
python -S tools/vendor_fleet_plan.py graph   --checkouts .. --format jsonld > fleet.jsonld
python -S tools/vendor_fleet_plan.py query   deps Ironmate            # 🔎 from the published fleet.jsonld, no checkouts
python -S tools/vendor_fleet_plan.py query   who web-ui               # name, previous name or repository_id → identity
python -S tools/vendor_fleet_plan.py query   facts xprobe --severity updated
python -S tools/vendor_fleet_plan.py query   why 'Aoi:cycles/c001-chunichi/outputs/ledger.jsonl#P1'  # 判断の根拠
python -S tools/vendor_fleet_plan.py query   reverify PySaiyanWeBoo:web_ui.py   # 影響先・再テスト・再検証
```

`--checkouts DIR` holds clones named like the repositories (worktree or bare
`NAME.git`); the parent is read from its working tree, so a local edit of the
registry or a shared file is what gets planned. `--fetch` clones a missing public
repository once, anonymously, bare, blob-less and depth 1, and fetches the blobs
a run needs in one batch per repository. Every tree and blob is read once per run
(`♻️` line). Without `--fetch` nothing touches the network.

| Need | Already there (reused) | Added here |
| --- | --- | --- |
| Targets | `vendor-consumers.jsonl`, `child-heads.json` (parent and Aoi), `vendor-catalog.toon`, each lock, `vendor_consumers.compare` | One classification with reasons: archived/source-only are 🚫, a consumer without a head, a head without topology, registry ≠ lock, a lock outside every hub are ❔ |
| Graph | Lock rows, `vendor_sync.collect_workflow_pins`, hubs' `subtree_prefix` | File-level edges (`vendor`, `launcher`, `license`, `workflow-pin`, `heads`, `subtree`, `catalog`), `graphlib.TopologicalSorter` order; 🔁 repository-level mutual references are information, ⭕ file-level cycles are errors |
| Impact and plan | `vendor_sync.py update` (no-churn), `refresh-child-heads`, `pilot/vendor_dispatch.py --record`, `gh_ops.py subtree-push`, `tools/parent_pin_check.py` | Direct/indirect consumers; ordered waves vendor → regenerate → verify → record; identical bytes are ⏭️ even when the source commit moved; `vendor_sync.py update --only DEST --to-ref SHA` updates only the planned entries |
| Tests | `unittest.TestLoader`, each repository's `uv.lock`, the [2026-11-03 recipes](unittest-discovery.md) | Per repository: offline `vendor_sync.py check` first, then unittest groups (`loadTestsFromNames`, `testNamePatterns`) or one pytest group in `uv run --locked`; disposable detached worktree per job, cleaned environment, graphlib order, parallel `--jobs`; a failed check blocks its tests |
| Results | `ci_status.py --audit` snapshot, Pages workbench and `report.html` | `vendor-fleet-report/1`: ✅ success / ❌ failure / 🔄 updated / ⏭️ skipped / ⛔ blocked / ❔ unavailable, SHA and time per row, carried rows only while the SHA is unchanged (otherwise 🕰️ stale), diff to the previous report, remaining actions as numbered facts |
| Knowledge graph | `child-heads.json` `repository_id`, lock rows as provenance | One codebook (classes, relations, domain/range, PROV parents), identity and shape checks, JSON-LD export, compressed facts |

How each piece decides:

- **Locks.** `vendor.lock.json` rows are vendor edges from `repository:source` to
  `consumer:destination`; a lock under a hub's subtree prefix is relative to that
  prefix. `vendor-lock/1` is the only lock format (the retired `shared-tools.lock.json`
  and `html-import-vendor/1` formats are no longer read).
  The same dependency recorded in two locks counts once; different pins are a finding.
- **Pins.** A reusable workflow `uses: …@SHA` depends on that parent workflow file.
  A pinned whole-repository checkout depends on the parent files the workflow then
  uses under its `path:`; one that nothing uses is reported, not modelled. The
  parent checking out its own older commit is a historical fixture, and the parent
  recording its own head in `child-heads.json` is not a dependency.
- **Plan rows.** Content is compared by Git blob (sha256 for sha256-only records).
  A source path removed at main is ❌ (re-point or drop); a source that is excluded
  is ⏭️ with the reason; an unreadable in-scope source is ❔. An update that needs an
  intermediate repository (parent → Aoi → NagoyAction) waits for that repository's
  verify step; a subtree child receives the copy with the hub's subtree push.
  Only `vendor` and `verify` steps are 🤖 automatic; records, pins, subtree pushes
  and anything after a merge are 👤 and hold their dependents under `--apply`.
- **Tests.** Test files are `test*.py` (or `-p`) under a `tests`/`test` directory.
  A file with a `TestCase` and no pytest import runs in one `unittest-worker`
  subprocess per directory (`python -I -S`, or `uv run --locked python -I` when it
  imports a third-party package); everything else runs as one pytest group in
  `uv run --locked`. `--related TEXT` keeps files that mention TEXT (used by plan
  verify steps). Zero selected tests is ⏭️, never ✅. Exit 0 needs no ❌/⛔.

Real-data check (2026-11-09, 24 public repositories): local clones and fresh
anonymous `--fetch` clones gave the same result: 22 🎯, 15 🚫 (archived catalog
sources, one legacy consumer), 2 ❔ (BrowserTestKit and PySaiyanWeBoo removed
vendored gh_identity/gh_ops copies that the registry still lists; at `--at heads`
both are 🎯, so refreshing their heads needs a registry update first), 392
edges, 0 cycles, 6 code-level mutual pairs, 71 steps in 3 waves; 14 ❌ rows are
Ironmate/github.io copies of PySaiyanWeBoo flow/JS files removed at main. The
graph also found the Aoi `shared-tools.lock.json` gaps (QueRyu's `numpy_min.py`,
Ironmate's `fetch_module.py`) and an unused pinned parent checkout in
BrowserTestKit `runtime-compatibility.yml`. `test --runner unittest --jobs 8`
ran 1888 tests in 23 repositories in 2 minutes (49 ✅, 2 groups re-run in their
`uv.lock` environment because a local module imports polars; NagoyAction ❔: it
needs packages but has no `uv.lock`, its tests run inside Aoi). pytest groups
in `uv run --locked` passed for gh_identity (1176), xprobe (673) and yourself
(264); cli_args, TalkCompress and ascii_artist failed only on network access or a
module their CI downloads separately (`xprobe`), which the first error line shows.

#### Evidence: tests, generators, receipts, ledgers, PRs

`impact` and `report` also walk the relations the repositories' own records support — `tested_by`, `produced_by`,
`derived_from`, `observed_in`, `verified_by`, `supports` / `contradicts`, PR `depends_on` — and answer
変更の影響先 / 判断の根拠 / 再テストが必要な対象 / 再検証が必要な記録 / 再テスト対応が未登録 with the record each answer
rests on. Plan rows split `content` (match/different), `commit` (same/different) and `compatibility`
(not_assessed until tests run), so a moved commit is never read as outdated. `query why|reverify` answers the
same from `fleet.jsonld`. Spec, adapters and real-data examples: [fleet-records.md](fleet-records.md).

#### Ontology and knowledge graph

The graph has one codebook, `CLASSES` and `RELATIONS` in `vendor_fleet_plan.py`,
that every part reads: planning (`UPDATE_KINDS` are the relations whose phase is
`vendor`), mutual references (`code` vs `record` group), icons, shape checks and
the export. Each relation reads "target *relation* source".

| Code | Relation | Domain → range | Group | Plan phase | PROV |
| --- | --- | --- | --- | --- | --- |
| `vd` 📥 | vendor | File → File | code | vendor | `prov:wasDerivedFrom` |
| `ln` 🚀 | launcher | File → File | code | vendor | `prov:wasDerivedFrom` |
| `lc` ⚖️ | license | File → File | code | vendor | `prov:wasDerivedFrom` |
| `wp` 📌 | workflow-pin | File / Workflow / Repository → Workflow | code | regenerate | `prov:used` |
| `st` 🌿 | subtree | Directory → Repository | code | regenerate | `prov:wasDerivedFrom` |
| `hd` 🧷 | heads | Repository → Record | record | record | `prov:used` |
| `ct` 📚 | catalog | File → Record | record | record | `prov:used` |
| `in` ↳ | implied | File … → Directory / Repository | structure | — | — |

- **Identity.** A repository is identified by the `repository_id` its hubs record
  (parent and Aoi `child-heads.json`); the name is a label. One id under two names
  (`same-repository-two-names`) and one name with two ids (`identity conflict`) are
  findings, so a rename never silently splits a node.
- **Shapes.** `check_shapes` is a small SHACL-like check of the codebook: domain and
  range per relation, exactly one origin per copy (`two-sources`), and every
  repository an edge names is known (`unknown-repository`).
- **Provenance.** Every edge keeps the record that asserts it (`assertedBy`: the
  lock, workflow or hub record), its pin and blob, and the time of observation.
- **Export.** `--format jsonld` (and `fleet.jsonld` next to the Pages `data.json`)
  is the graph as JSON-LD: the codebook is the `@context`, classes and relations
  are in the graph with `rdfs:domain`/`rdfs:range`/`rdfs:subPropertyOf`, every
  node has its class and identity, and every edge is a `Dependency` statement
  with provenance. On the 2026-11-09 fleet it expands to 4114 RDF triples (checked
  with pyld). Agents can load it instead of surveying the repositories again.
  The remaining actions are in it too, as `Fact` nodes (`FLEET-n`, key, severity,
  detail, repositories).
- **Query.** `query deps|who|facts` answers from that document alone (the
  published URL by default, `--graph FILE` for a local one): what one repository
  depends on grouped by relation (hub records about it included), which
  repository a name, a previous name or a `repository_id` is, and which remaining
  actions mention a text. `query(kind, term, graph=…)` is one function, so Node
  (`node tools/py_launch.cjs vendor_fleet_plan.py query facts xprobe --format json`)
  and the MCP wrapper in MAKIMONO's `github_ops_server.py` (`fleet_query`)
  reach the same code. Exit 1 when nothing matches. Previous names come from `child-heads.json`
  `optional.previous_names`; `refresh-child-heads` fills it when a registry name
  changes but the `repository_id` is already recorded under the old name.

#### Compressed facts (ideas reused from TalkCompress)

Many rows say one thing ("xprobe.py 7595fe5→9d9071f" in six repositories). The
report groups them into facts with the TalkCompress rules, reimplemented in a few
lines rather than imported (TalkCompress is not a vendor source of the parent):

| TalkCompress | Here |
| --- | --- |
| Only a public, fixed codebook; no ad-hoc abbreviations | `RELATIONS`/`CLASSES` and `PATH_CODES` (`⚙️` = `.github/workflows/`) are the only codes; the JSON-LD `@context` publishes them |
| Shared ledger: send the rules once | A fact keeps the fields its rows share once; rows keep only what differs; derivable fields (row id, repository) are rebuilt |
| Round trip | `expand_facts(compress_rows(rows)) == rows`, checked in every report (`roundtrip ✅`) |
| keep-check (`shared/keep_check.py`): identifiers must survive | `kept_identifiers` checks every repository, target path and source in the rendered remaining list after expanding path codes |
| Count the whole cost, codebook included | `🗜️ 367 rows → 100 facts · 209,656 B → 110,522 B (+ codebook 1,802 B)` |

A fact is one decision: a record relation groups by the record ("child-heads.json
behind main"), a failure groups by the source repository ("PySaiyanWeBoo: 14
source paths removed"), an update groups by the source file and its new blob, so
version skew stays visible (`markdown.py →d87f394: Aoi ←9294cab, Ironmate
←3fc9edd`). Remaining actions are these facts, numbered `FLEET-n` with the fact
key as the common identifier; a number stays with its key across reports (via
`--previous`), new keys take the next number. On real data the list went from 90
lines to 24. `gh_ops.py fleet-issues fleet.json --repo OWNER/HUB` files them as
Issues, one per fact, matched by the key ([details](gh-ops.md#fleet-facts-as-issues-fleet-issues)).

CI keeps the two kinds apart. `vendor-fleet-plan.yml` (pull request / push of the
records or the planner) runs the offline graph of the parent's records with
`--check` and the synthetic-repository tests under `python -S -m unittest`; the
planner's pytest coverage stays in `ci.yml`. The latest-source audit is
part of the daily Pages build (`pages.yml`): `scripts/build_audit_pages.py` adds the
report for the public inventory to `data.json`, shown as **🔗 依存・更新** in
`report.html` and per repository in the workbench. A failed analysis is published
as unavailable and never blocks the PR audit. Clones are anonymous; no token,
local path or private name reaches the JSON or the page.

![Fleet view in report.html and the workbench column, real data 2026-11-09](audit-dashboard-fleet.gif)

## Compact license references

A registry entry may use one local path instead of repeating a LICENSE entry:

```json
{"repository": "owner/tool", "source": "tool.py", "destination": "vendor/tool.py", "license": "vendor/tool-LICENSE"}
```

`vendor_consumers.validate` expands `license` to the same repository's upstream
`LICENSE` and that local destination before the existing topology checks. It does
not mutate the input. An absent locked LICENSE or duplicate/unsafe destination
still fails. Put a shared license on one source entry only. A nonstandard upstream
license filename or a license-only enrollment uses the existing explicit entry.
The separately verified `vendor-lock/1` commit/blob/SHA-256 records remain intact;
this is a shorter registry representation, not a weaker license check. MIT text
and copyright notices remain unchanged. Aoi manages subtree children in its own
child registry; the account parent remains responsible for its direct consumer
baselines. Whole-subtree synchronization and single-file vendoring are
separate mechanisms.

### 2026-11-09 親PR統合時のmcp-toolcall-lab基準更新

#223のweb_ui登録は、旧基準1184ba449e146cb8f101aaa743449eb71a1afeb9では未採用だった。
公開・非archived・repository_id=1374450603を確認し、子mainの
31ff99fbe4c13b3feb570ae3ba1fc7cf972f8a16を明示的に再確認した。
11件すべてについて、各sourceの記録済みcommitにあるGit blob SHA・SHA-256と、
この子revisionの配置ファイルのバイト一致を読み取り検証した。
web_ui.py/対応LICENSEの2件追加に加え、markdown.py/node_launch.pyの採用pin更新を含む。
子のロックやファイルを置換する処理ではない。親child-headsの1項目のみ更新した。
ソースがdefault branchへ統合済みかどうかと配置バイトの独立監査は、既存の親CIで継続する。

オンライン監査でmarkdown.pyの旧pin be468a6がソースmain第一親履歴にないことを検出した。
子PR #202で同一blobを持つmainのmerge commit 2af2b6646af5663aa1761be08ee7e0c048c3f680へ
ref/commitのみ修正し、vendorのバイト・blob_sha・SHA-256は維持した。子main統合後の11件の
ロックを再確認して本基準に採用した。他の採用pinは変更していない。

### Reusable root entry candidates

```sh
python -S tools/vendor_fleet_plan.py targets --checkouts .. --format json
```

Read `targets.repositories[].entry_points` alongside the existing revision and
category. Candidate paths come from the observed tree, matching the repository
name or existing placement/catalog entries. This is advisory discovery for
choosing relevant test/CI helpers, not an import check or a new vendor lock.
Unused optional capabilities may skip; missing required ones must not count as
successful tests. The same offline fleet regression suite exercises this
selection without importing target code. See the [RFP policy](small-runtime-principles.md#canonical-root-entries-as-shared-test-and-ci-candidates).


### follow-main の監査・計画の可逆伝送

既存の安全な更新ゲートと原本 `follow-main-evidence` の保存が終わった後だけ、
統合済み [TalkCompress公開CLI](https://github.com/myon-bioinformatics/TalkCompress/blob/a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5/talkcompress.py) を
固定SHAの4ファイルで取得する。既存の `follow-main-audit.json` と `follow.json` のうち、
対応する生成ステップが成功したJSONのみ `pack-json --fine-grained --require-zlib-saving` で比較する。
UTF-8とzlibの両方で有利でバイト完全復元が検証済みの場合にだけ、
`follow-main-transport-<attempt>` にパケットを保存する。前版は不要。元のJSON・commit SHA・patch・JUnit・
更新ゲート・押し戻し可否・終了状態は変更しない。圧縮に失敗しても既存の判定は維持する。
追加処理は各1分の任意ステップ、更新完了後のみ行う。実際の削減率はログに記録される容量から確認する。

### Shared change detection: proposition-based suite coverage

The downloaded `classify-changes` action reuses the parent's locked
`vendor/pythdragoras_conditions.py` (not the caller's copy). The required
changed-path set must be nonempty and fully covered by the suite mappings
(`covers_nonempty`); incomplete or unavailable selection runs the full suite.
The same action step is one call, `classify.py` (2026-12-26, formerly an embedded shell script plus
`select_suites.py`): it observes the diff once, counts paths, and judges each gate as a declared condition
with the same three-valued `compare_condition` (`docs_only`: no path outside docs; `product_changed` and
`workflow_changed`: at least one such path). A count that could not be observed (no reliable diff base,
forced push, failed diff, empty diff) is unknown, and an unknown verdict keeps heavy jobs enabled.
The PythDRagoras source and LICENSE retain `ref: main` in the existing
vendor lock, with immutable adopted commit/blob/SHA-256 identities. They use the
parent's existing scheduled `update-readme-stats.yml` / `follow-main` candidate
check, not a second updater. Its full pytest check includes the actual shared
action and missing-provider regression. Candidate verification is distinct
from independently observed upstream CI.

### History-preserving follow-main preparation (2026-12-04)

The existing reusable follow-main workflow accepts an optional `before` command
for a clean, full-history checkout. A registered subtree consumer can fetch an
exact child commit and use native non-squash subtree merge before ordinary vendor
sync, then check the combined candidate. The consumer owns its registry, tree
identity and domain checks. Local preparation must never push; the common gate
validates the final tree and publishes it only on a scheduled main run. It checks
even a subtree-only commit, refuses committed root-workflow edits, and stops on
concurrent main changes instead of rebasing away merge parents. The next existing
schedule starts again from main. No new workflow, trigger or permission is needed.
The optional local preparation report can be preserved at
`$RUNNER_TEMP/follow-main-before.json` in the existing follow-main evidence artifact.
