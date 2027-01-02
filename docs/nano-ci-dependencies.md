# Dependency-only CI preparation

`tools/nano_node.py --dependencies-only` prepares a private npm lock projection
from exactly two pinned inputs: `package.json` and `package-lock.json`. It does
not install packages, select tests, copy application/test source, or validate the
checkout commit. Unrelated live source edits are intentionally allowed; changed
package inputs fail closed and require a reviewed pin update. The flag is required;
there is no full-snapshot mode.

**Upgrade tradeoff:** any package manifest/lock change, including a Dependabot
update to an unused package, fails the exact-input check until the parent
selector pins are reviewed and updated and the child pins that merged parent.
An explicit profile reports expected and actual Git blobs; automatic selection
reports both actual blobs when no reviewed pair matches. This does not forbid upgrades
or change other open PRs; it requires coordinated review rather than silently
running an old lock. Do not disable the guard to make a dependency PR green.

The only consumer is BrowserTestKit's Node job (`scripts/ci_checks.py prepare-nano-node`):
its document mirrors keep 30 of 118 locked records; ExcelJS stays in the full lock and its
separate smoke lane. Counts are locked package records, not an installation-size measurement.

The CLI returns a private directory with `receipt.json`, original `inputs/`,
and the projected `browser-test-kit/` project. The receipt
records the exact input blobs, projected SHA-256 values and limited verification
scope. The official npm offline projection must preserve every retained record,
including versions, integrity hashes and reviewed optional-peer metadata.

Consumers must pin a **merged** parent commit and verify the helper's SHA-256
before execution. They install only the projected lock in private job scratch,
check the selected packages are present, then expose only `node_modules` to the
**live checkout**. Test commands, configuration, matrices, existing artifacts,
browser engines and job dependencies remain owned by the live child workflow.
Never run staged tests in place of current tests.

There is no new job, cross-job node_modules artifact, shared mutable environment,
permission expansion, dependency upgrade or default runtime dependency change.
This is package preparation, not process/container isolation.

## BTK Node 26 profile

`BTK_NODE26_PROFILES` holds one entry per reviewed input pair. The current live
`browser-test-kit-document-mirrors-node26-20270101` profile combines the reviewed
versions from BrowserTestKit #529–531: markdown-it 15.2.2, marked 18.4.4,
Playwright 1.66.1, linkify-it 6.1.3 and argparse 3.0.5. The full 118-record
lock retains exactly 30 browser records. BrowserTestKit #532 has merged and its
full post-merge CI passed, so the superseded `20270101`-prior input pair is no
longer accepted by this helper. Historical reproduction remains available at the
[immutable previous helper and fixtures](https://github.com/myon-bioinformatics/myon-bioinformatics/tree/a797cfa8bb0ee0b4ffc449cc49534ed9bfec68fc).

`browser-test-kit-document-mirrors-node26-20270102` updates only `markdown-it`
from `15.2.2` to `15.3.0` (`GHSA-h3w3-h3f6-6jhg`, source commit
`9957be8613fd07b5b02a414e1fd4c3ee072403b7`); all 6 transitive dependencies and
all other 29 retained browser records are unchanged. It is registered alongside
`20270101` until BrowserTestKit's live migration merges and passes CI.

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
HEAD.

Preparation is an offline npm lock-only projection, never an install, and
its receipt reports no installed count or bytes; consumers install with scripts disabled,
verify the installed paths and versions, and run their live checkout's tests. This is
compatibility evidence, not a benchmark.

### Reviewing the next dependency update

1. Compare both package files at an immutable child commit. Review all changed lock
   records, including transitive dependencies, integrity/resolved values and optional
   peers. Compute each Git blob with `git hash-object`; a version number alone is not
   approval.
2. Register the new immutable source commit and both blobs, selected direct
   dependencies and reviewed package paths in `BTK_NODE26_PROFILES`. Add exact
   fixture inputs and reject mixed pairs; retain any existing live profile until
   its consumer is migrated.
3. Run the offline regression tests and the real npm lock-only projection. Confirm
   complete retained-record equality and the exact installed paths/versions with
   `npm ci --ignore-scripts`. A closure count change requires explicit consumer review;
   the current BTK workflow still requires 30 packages.
4. Merge the parent change first. Update only the child's `NANO_PARENT_REV` and
   `NANO_HELPER_SHA256` to that merged parent revision and its helper bytes. The
   selector uses the registered pair without editing per-profile constants throughout
   the workflow. Re-run the child Node setup and its live tests.
