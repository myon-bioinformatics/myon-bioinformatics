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
The error reports expected and actual Git blobs. This does not forbid upgrades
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
| `node26-marked183` | `56e858461c3888f0ff2756bdfad35882a30fb7e5` ([BTK #241](https://github.com/myon-bioinformatics/BrowserTestKit/pull/241)) | marked 18.3.0, linkedom 0.18.14; the same 30 paths, only the marked record changes |

ExcelJS stays in the full lock and its separate smoke lane, not in this browser subset.
Consumers pin a reviewed
parent revision and check the helper SHA-256 before choosing a registered profile:

```python
feature = nano.select_btk_node26_profile(checkout)
source_commit, source_blobs, selected, expected_paths = nano.BTK_NODE26_PROFILES[feature]
prepared = nano.prepare(checkout, output_dir, feature=feature, dependencies_only=True)
```

The selector matches **both input Git blobs to the same registered row**. Unknown input
pairs, mixed old/new inputs and duplicate registrations fail before npm or output creation.
It does not infer permission from a semver range, accept caller-supplied hashes, or resolve
a new dependency tree. Keep this feature and its blobs for receipt, projection and
post-install checks; never reselect after npm runs. `prepare()` rechecks the selected blobs
before and after projection, so even a change to another registered pair fails. This checks
package bytes, not the live checkout's HEAD; receipt `checkout_head_verified` remains false.
Historical named selectors and measured recipes keep their existing exact inputs.

Preparation is an offline npm lock-only projection, never an install, and
its receipt reports no installed count or bytes; consumers install with scripts disabled,
verify the installed paths and versions, and run their live checkout's tests. This is
compatibility evidence, not a benchmark.

### Reviewing the next dependency update

1. Review the proposed `package.json` and `package-lock.json` together at an exact child
   commit. Check the full lock diff, retained path closure and complete retained records,
   including integrity, resolved URLs and optional-peer metadata. An update to an excluded
   dependency still needs review because the original lock is an exact input.
2. Add one named row to `BTK_NODE26_PROFILES` with that commit, the two Git blob hashes,
   the selected direct dependencies and reviewed paths. Add the exact input bytes as a test
   fixture and include it in the existing profile tests. Do not overwrite a historical row.
3. Run the existing offline tests (`test_nano_node.py`, `test_nano_btk.py` and
   `test_workflows.py::DependencyOnlyTests`). Verify unknown pairs, input replacement during preparation
   and modified projected records still fail, then check the official npm offline projection.
4. After merging the parent change, update the child's `NANO_PARENT_REV` and
   `NANO_HELPER_SHA256` to the merged helper bytes. The generic selection and verification
   code stays unchanged; there is no need to replace four version-specific constant names.
5. Run the existing child checks. A new profile does not permit changing the fixed 30-path
   install check, enabling install scripts, skipping live tests, or adding a scheduled job.

