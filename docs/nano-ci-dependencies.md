# Dependency-only CI preparation

`tools/nano_node.py --dependencies-only` prepares a private npm lock projection
from exactly two pinned inputs: `package.json` and `package-lock.json`. It does
not install packages, select tests, copy application/test source, or validate the
checkout commit. Unrelated live source edits are intentionally allowed; changed
package inputs fail closed and require a reviewed pin update. Without this flag,
the existing Ironmate/BTK full-snapshot behavior remains unchanged.

**Upgrade tradeoff:** any package manifest/lock change, including a Dependabot
update to an unused package, fails the exact-input check until the parent
selector pins are reviewed and updated and the child pins that merged parent.
An explicit profile reports expected and actual Git blobs; automatic selection
reports both actual blobs when no reviewed pair matches. This does not forbid upgrades
or change other open PRs; it requires coordinated review rather than silently
running an old lock. Do not disable the guard to make a dependency PR green.

Two initial CI consumers are planned:

| Named feature | Source directory | Original → selected lock records | Live test boundary |
| --- | --- | --- | --- |
| `browser-test-kit-document-mirrors` | BTK repository root | 221 → 30 | Existing `playwright.yml:node`, all five browser projects. Keep the full ExcelJS/XLSX browserless job unchanged. |
| `markdown-toml` | Markdown `tests/mirror` | 32 → 1 (`smol-toml`) | Existing `ci.yml:node-runtime`, all six OS/Node rows and 15 TOML tests per row. |

Markdown's new selector requires the explicit dependency-only flag. It does not
stand in for the full independent Markdown/HTML/string-width reader suite.
Counts are locked package records, not a new installation-size measurement.

The CLI returns a private directory with `receipt.json`, original `inputs/`,
and the projected project (`browser-test-kit/` or `markdown-toml/`). The receipt
records the exact input blobs, projected SHA-256 values and limited verification
scope. The official npm offline projection must preserve every retained record,
including versions, integrity hashes and reviewed optional-peer metadata.

Consumers must pin a **merged** parent commit and verify the helper's SHA-256
before execution. They install only the projected lock in private job scratch,
check the selected packages are present, then expose only `node_modules` to the
**live checkout**. Test commands, configuration, matrices, existing artifacts,
browser engines and job dependencies remain owned by the live child workflow.
Never run historical staged tests in place of current tests. In Markdown, the
existing test fixture specifically requires `tests/mirror/node_modules/smol-toml`;
a missing package must fail setup rather than turn the tests into skips.

There is no new job, cross-job node_modules artifact, shared mutable environment,
permission expansion, dependency upgrade or default runtime dependency change.
This is package preparation, not process/container isolation.

## Timing limits

The previous hosted BTK Node job's full npm install took about 2 seconds, versus
28 seconds for browser OS dependencies, 10 seconds for engine download and
44 seconds for tests (job 124728157391, run 41265671916). Markdown's six previous
Node rows installed the full reader set in 0–5 seconds (run 41277225993).
Helper download/projection/copy overhead may offset installation savings. Compare
whole setup steps and existing job durations after CI; do not infer a speedup or
parallelism improvement from package counts. No extra benchmark job is added.

Historical measured bundles retain their original helper/source hashes. The
[BTK reproduction recipe](evidence/nano-features/2026-11-01-browser-test-kit/REPRODUCE.md)
pins its historical parent checkout; these CI changes do not relabel that run.

## BTK Node 26 profiles

Additive dependency-only profiles for BTK's document mirrors (feature prefix
`browser-test-kit-document-mirrors-`). They extend the historical BTK snapshot and its
Bun recipes; neither is rewritten. Each keeps exactly 30 complete package records and
requires `--dependencies-only`; only `package.json` and `package-lock.json` are selected.

| Suffix | Exact BTK input commit | Parser versions |
| --- | --- | --- |
| `node26` | `8de4a8c145a1361c477c67e87f0e74a1c45faa50` | marked 18.1.1, linkedom 0.18.13 (root engine `>=26`) |
| `node26-marked` | `d119b57b14bd8032dd220dfda0ee613106131260` | marked 18.1.2, linkedom 0.18.13 |
| `node26-parsers` | `45a3da49ce522519817dc2a207d849c51e0328d1` | marked 18.1.2, linkedom 0.18.14; cssom 0.5.0 becomes @acemir/cssom 0.9.32, linkedom's optional canvas peer metadata kept without installing canvas |
| `node26-marked-18-3` | `56e858461c3888f0ff2756bdfad35882a30fb7e5` | marked 18.3.0, linkedom 0.18.14; same 30 paths as `node26-parsers` |

ExcelJS stays in the full lock and its separate smoke lane, not in this browser subset.
After pinning a reviewed parent revision and checking the helper SHA-256, consumers
select an approved profile by the **exact pair** of package input Git blobs:

```python
feature = nano.select_btk_node26_profile(checkout)
source_commit, source_blobs, selected, expected_paths = nano.BTK_NODE26_PROFILES[feature]
prepared = nano.prepare(checkout, output_dir, feature=feature, dependencies_only=True)
```

The selector reads only bounded, non-symlink `package.json` and `package-lock.json`.
Both hashes must match one registered profile; unknown or ambiguous pairs fail before
npm. It does not accept a compatible semver range, mix profiles, derive trusted hashes
from the checkout, or fall back to full installation. `prepare()` independently checks
the selected input blobs before npm and again after projection. The receipt records
the actual selected feature and its source commit, without claiming to verify checkout
HEAD. This also lets the unchanged main branch use its previous approved profile while
a reviewed dependency PR uses the new one.

Preparation is an offline npm lock-only projection, never an install, and
its receipt reports no installed count or bytes; consumers install with scripts disabled,
verify the installed paths and versions, and run their live checkout's tests. This is
compatibility evidence, not a benchmark.

### Reviewing the next dependency update

1. Compare both package files at an immutable child commit. Review all changed lock
   records, including transitive dependencies, integrity/resolved values and optional
   peers. Compute each Git blob with `git hash-object`; a version number alone is not
   approval.
2. Add a new named entry to `BTK_NODE26_PROFILES` with its source commit, both blobs,
   selected direct dependencies and reviewed package paths. Keep earlier profiles and
   measured recipes intact. Copy the exact package inputs to a new test fixture and
   extend the profile regression cases.
3. Run the offline regression tests and the real npm lock-only projection. Confirm
   complete retained-record equality and the exact installed paths/versions with
   `npm ci --ignore-scripts`. A closure count change requires explicit consumer review;
   the current BTK workflow still requires 30 packages.
4. Merge the parent change first. Update only the child's `NANO_PARENT_REV` and
   `NANO_HELPER_SHA256` to that merged parent revision and its helper bytes. The
   selector uses the registered pair without editing per-profile constants throughout
   the workflow. Re-run the child Node setup and its live tests.

For [BrowserTestKit #241](https://github.com/myon-bioinformatics/BrowserTestKit/pull/241),
the full lock remains 221 records and the selected environment remains 30. Only the
root `marked` declaration and the `node_modules/marked` record change. The reviewed
blobs are `e3b27cfdae16492589840a31361f80fa2f65b037` (`package.json`) and
`1f1431931704e4f7f970f793dcc9fd7ebc234ad7` (`package-lock.json`). The old profile's
rejection of these inputs is intentional and remains covered by a regression test.
