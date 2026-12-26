# Organization-wide single-file catalog coverage

Surveyed 36 accessible repositories on 2026-10-08. Public results and selected
source/commit identities are in `vendor-target-inventory.toon`; two private
repositories were inspected but their details are not published here.

Root-level standalone Python entrypoints are candidates even if the filename
differs from the repository name (for example `web-ui` → `web_ui.py`) or the
application has external dependencies. Multiple root modules forming an
application, test modules and vendored copies are not independent shared tools.
The parent repository's common CLI modules are included with explicit `source`
paths. The inventory records repositories with no standalone root tool rather
than silently dropping them. The active source list was updated on 2026-12-04
to remove the retired parent `git_inspector.py` shim; the historical verification
receipt remains unchanged.

ONTO's canonical `onto.py` combines the CLI entry with standalone typed Graph
structure/basic operations and execution conformance. Its Graph API and help
work with this file alone; specialized CLI routes require the `ontolib` package.
The domain implementations `ontolib/ontology.py` and `ontolib/knowledgegraph.py`
retain their independently used contracts. Generic graph algorithms in
`ontolib/graph_algorithms.py` use `onto.py` and are not a standalone single-file
offering. `ontolib/onto_path.py` is
internal checkout wiring and is excluded from the public catalog and new
enrollment recommendations. Existing TaxOntOy/TopOntoLogy lock and registry
entries retain the provenance of copies already used internally. This
distinction does not grant those copies a public API contract. Current graph
structure adoptions use `onto.py`; historical verification
receipts and fixed research snapshots retain their recorded paths and SHAs.

Every catalog tool must declare `source` explicitly. Repository names normalize
to a Python module stem by lowercasing and mapping `-` and `.` to `_`; normalized
name collisions between different repositories fail validation.

The catalog expands coverage to yourself, cli_args, markdown, ascii_artist,
nvd_nist_known_vulns, web-ui (`web_ui.py`), BlueProbe (`blueprobe.py`), and the
parent's shared tools. `web_ui.py` uses `skipped(pending_explicit_enrollment)`
by default; only consumers with an existing locked copy (Aoi and github.io) or an
explicit registry entry (MAKIMONO, which adopts it for the shared
source panel) are `enrolled` explicitly. BlueProbe is an Aoi subtree child (see Aoi's
`child-heads.json`); the catalog still lists `blueprobe.py` for organization-wide
coverage with `skipped(requires_sibling_module)` like QueRyu and PythDRagoras,
not as a parent `vendor-consumers.json` lock. QueRyu (`queryu.py`) and PythDRagoras (`pythdragoras.py`) use
`skipped(requires_external_package)`. All catalog entries, including child snapshots, must explicitly declare
`source`; missing paths are rejected. Existing
gh_identity/xprobe recommended pins remain unchanged. Newly added entries select
an exact inspected default-branch SHA explicitly; this is not automatic
development-head promotion.

`default_enrollment` is an optional `{enrollment, reason}` decision. A consumer
entry overrides it. Without either, existing adoption remains enrolled and
unadopted sources are skipped until explicitly selected; catalog coverage alone
does not request new copies in consumer repositories.
Archived repositories use `skipped(archived_repository)`; external-library apps
use `skipped(requires_external_package)`; vendor_sync/catalog/stage remain
`skipped(parent_managed_tool)`. ci_status requires its sibling vendor/gh_identity layout and uses `skipped(requires_companion_tool)`. These files are discoverable targets, not promises
of portable execution. The inventory's import scan is static evidence, not an
exhaustive dependency or import-side-effect proof.

Verify source identity with `python -S tools/vendor_catalog.py verify`; it delegates to
vendor_sync and never imports the sources. Compare an existing consumer lock with
`python -S tools/vendor_catalog.py compare --lock <path> --consumer owner/repository`.
Neither command changes the lock or places a file. Catalog skips do not delete
already locked files. Consumer enrollment/promotion remains an explicit operation.

This PR registers organization-wide targets. It does not claim that every consumer
has already adopted them. Ironmate's separate test-only xprobe checkout remains
valid until an explicit locked enrollment change is made.

2026-10-17 gap fill: files that consumers already lock but that were absent from
the catalog are now listed with explicit `source` values, because the default
`<repository>.py` guess does not match them (web-ui `web_ui.py`, xprobe
`scripts/xprobe_pytest.py`, browser-test-kit `scripts/check_evidence.py`,
`scripts/jsonl_digest.py`, `scripts/check_png.py`, mcp-toolcall-lab
`src/mcp_toolcall_lab/github_public_resolver.py` and
`src/mcp_toolcall_lab/adapters/html_snapshot.py`). Each pin is the commit locked by
the most consumers registered in `vendor-consumers.json`. They use
`default_enrollment: skipped(explicit_consumer_only)` with explicit `enrolled`
overrides for the repositories that already lock them, so no new registration is
requested from other consumers.

2026-12-07 rename: mcp-toolcall-lab became MAKIMONO (`src/mcp_toolcall_lab` became `src/makimono`). The two entries above now name MAKIMONO `src/makimono/github_public_resolver.py` and `src/makimono/adapters/html_snapshot.py`, both pinned at `fcbabd06a3aff4f2294574fbebcccfbbe8442e6e` (the rename merge, #294); the 2026-10-17 text above is kept as the record of that gap fill.

2026-12-09 move: MAKIMONO moved `src/makimono/` to `makimonolib/`. Both entries now name `makimonolib/github_public_resolver.py` and `makimonolib/adapters/html_snapshot.py` at the commits their consumers lock (ascii_artist, markdown and the portfolio, whose chat lab, wave pin and MAKIMONO checkout moved too); the rows had been stuck on the old path.

2026-12-26 move: MAKIMONO #431 flattened `makimonolib/adapters/`; the portfolio #849 now locks `makimonolib/html_snapshot.py` at `8e929d953126378b6400f991f6281a03b1c4b7d6`. The blob is unchanged; no new consumer is enrolled.

2026-10-17 btk ownership (parent registry): `image_diff.py` and
`scripts/interaction.mjs` are catalogued under browser-test-kit with explicit
sources (image_diff: `skipped(requires_external_package)`, flutter only;
interaction.mjs: `skipped(explicit_consumer_only)`, flutter only). The new parent-owned tools are staged as described below; no fleet-wide enrollment is requested.

2026-10-22 pillow_min catalog (Ironmate #153): browser-test-kit `scripts/image_diff.py`
is pinned to main merge `2ee9b584` (PR #112) and uses vendored `pillow_min` only;
default enrollment is `skipped(requires_companion_tool)` because consumers must
also lock Ironmate `pillow_min.py` at `b45ccd3e5` (PR #154). The Ironmate stdlib
module is catalogued with `explicit_consumer_only` and enrolled overrides for
browser-test-kit, flutter_navigation_basic, and myon-bioinformatics.github.io.

### Staged acceptance of the new parent tools

PR #96 introduces `py_matrix.py`, `pytest_brief.py`, and `publish_check.py` without recommending an unmerged intermediate commit. PR #95 adds their catalog entries only after #96 merges, using its full first-parent main merge SHA. None has registered consumers yet. Flutter #197 keeps its reviewed parent `gh_ops.py` pin `1eda992aa6fa31a902e2c06428e53ab17e8fe3c1`; a later adoption of the new git-commit implementation must verify and materialize the accepted parent merge commit, never the PR head.

`py_launch.cjs` landed in parent PR #145; catalog pins advanced with PR #149 and PR #151 (`isolated` mode), then PR #171 (interpreter-probe isolation and repeated signal forwarding). The catalog entry uses accepting main
merge `1116d5c4f55d25af4d21cfe9b3c88f49d3a476fa`. `tests/test_py_launch_catalog.py`
checks the pin commit and verifies Git blob/SHA-256 via `vendor_sync.inspect_source`.
This recommendation refresh leaves all consumer locks, enrollment decisions and recorded child baselines unchanged. Grandchildren continue to adopt through their immediate parent after its accepting main merge.

2026-10-17 acceptance completed: Flutter #197 was squash-merged at
`a9b19253fd9923ee4799e5178fd07b20de5a6ed4`; the reviewed lock and workflow
blobs are unchanged. Parent #96 was merge-committed at
`09831b992dc91d83b15c44861a788e03b1e654c4` after all six workflows passed.
The three new parent tool catalog entries now use that accepted main commit,
with explicit source and `skipped(explicit_consumer_only)`. No consumer lock
was promoted to the new git-commit implementation. Aoi retains its web-ui
source/LICENSE pin `573b4ca07a916c4a44695dbd5739da36b902d8f2`; Flutter retains
its parent gh_ops/LICENSE pin `1eda992aa6fa31a902e2c06428e53ab17e8fe3c1`.
The btk legacy-copy retirement remains a separate, uncompleted migration.
