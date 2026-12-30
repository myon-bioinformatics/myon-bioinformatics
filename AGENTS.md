# Repository guidance

<!-- Every myon-bioinformatics repository's AGENTS.md opens with this common head, written in the parent's AGENTS.md;
     its own 🎯 section follows. Each child's whole file is written in the parent as templates/agents/<Repo>.md and
     locked by the child (vendor.lock.json, follows main): change it there, never in the child. -->

## Scope

- Read the relevant documentation, source, and existing workflows before changing anything.
- Keep changes scoped to the request. Do not refactor unrelated code or upgrade dependencies without an explicit request.
- Preserve existing CI, deployment, and GitHub Pages configuration unless the task specifically requires a change.
- For review-only requests, report findings without editing files, creating commits, or opening a pull request unless implementation is requested.
- This repository's own rules and responsibility boundaries are its 🎯 section below, written in the parent with the rest of this file. Do not add a local override.

## Workflow changes

- When modifying `.github/workflows/`, ensure actionlint passes.
- Quote YAML scalar values that contain `: ` or special characters.
- Do not broaden workflow permissions or alter deployment settings without a clear need.
- Prefer reusable workflows from `myon-bioinformatics/myon-bioinformatics/.github/workflows/` when a shared workflow already covers the requirement.

## Shared data

- Do not duplicate profile, repository, project, or public endpoint facts when a canonical source already exists.
- Canonical public data lives in `myon-bioinformatics/myon-bioinformatics.github.io` (`profile.json`, `api/repos.json`, `projects.json`, `services.json`).
- Repository-specific configuration may override shared defaults only when the difference is intentional and documented.

## Validation and delivery

- Run the smallest relevant checks already supported by the repository.
- Push to `main`, or merge your pull request, once its checks pass; no separate approval is needed.
- Keep one open pull request toward `main` per repository: merge the others into its branch, then merge it once.
- 監査などのイシューは、PR1本で終わる大きさに分けて立て、閉じる条件をチェックリストで書く。
- 方針の判断が要る項目はイシューに残さず、myon への質問にする。
- 閉じる条件が全部済んだら、根拠（PR番号など）を添えて閉じる。
- In each PR, summarize the change, verification performed, and any known limitations.

## Fleet rules

The parent's [AGENTS.md](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/AGENTS.md) and [small-runtime principles](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md) bind every repository: declarative CI (宣言型CI以外NG), specialist reuse, CI composition and delegation, Python import order, queue and worker boundaries, acquisition and evidence handoff, bounded parallelism. Read the relevant section before changing CI, placement or tests. Each repository's role is one row of the [30-repository responsibility table](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/fleet-records.md#30%E3%83%AA%E3%83%9D%E3%82%B8%E3%83%88%E3%83%AA%E3%81%AE%E5%BD%B9%E5%89%B2%E3%81%A8%E9%81%A9%E7%94%A8%E6%9D%A1%E4%BB%B6).

## RFP: cross-repository capability reuse and handoff

Apply [Responsibility-First Placement (RFP)](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#responsibility-first-module-placement-rfp) before implementing a feature or fulfilling a natural-language request.

1. Decompose the requested outcome into capabilities, inputs, outputs, constraints and acceptance checks.
2. Search relevant public, non-archived sibling repositories for *real* implemented APIs, source, tests and callers. Record their revisions; names, plans and unmerged PRs are not proof of availability.
3. Identify the canonical owner of each capability. Reuse or extend that API, keeping specialized adapters at their proper consumer boundary; do not recreate shared algorithms locally.
4. Where functionality overlaps, migrate verified consumers, imports, CLI and CI to the chosen owner and delete obsolete copies/aliases. Never retain both old and new APIs, import paths, CLI spellings or `sys.modules` registrations merely to maintain fleet compatibility; fix all callers instead, including follow-up failures. Do not add extra dependencies or wrappers for the transition. Preserve legitimate format, input and integrity checks.
5. Validate actual integration, negative inputs and provenance, respecting fixed SHA, subtree and evidence contracts.

For every feature PR, include a concise **RFP / responsibility placement** note: requested capability, canonical owners/API links and revisions, reused vs. missing work, duplicates retired, consumer/tests checked and unverified limitations. Leave enough detail for the next AI to continue without rediscovering or reimplementing the same function.


## Portable rich Markdown (HTML and rich terminals)

Apply the [portable rich Markdown policy](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#portable-rich-markdown-html-and-rich-terminals) whenever producing or consuming rich documents, figures or interactions. Keep Markdown + TOON and provider-owned semantic data independent of the display target. Prefer current HTML Living Standard / standard Web APIs, native terminal capabilities, and existing sibling APIs over custom CSS/JS, terminal engines or duplicate renderers. Extend only the responsible upstream owner for missing generic capabilities; preserve meaningful text and operations when a target lacks a visual feature. Verify actual HTML and terminal projections and semantic round trips, not pixel equivalence or unsupported behavior.

## 🎯 myon-bioinformatics: own role and boundaries

- 🎯 Role: fleet governance and policy; this common head and every child's AGENTS.md (`templates/agents/<Repo>.md`); the approved registry (`vendor-consumers.json`, `child-heads.json`), source-pin checks and the existing reusable workflow distribution (`fleet_records`, `vendor_fleet_plan.py query`).
- ✅ Required when: cross-repository policy or the registry is verified or distributed.
- 📏 Change the head here and a child's rules in its `templates/agents/<Repo>.md`. Every child file opens with this head byte for byte (tested); children follow main.
- 🚫 Not here: generic algorithms, runners or statistics. Delegate them to their specialist owners.

## Mandatory declarative CI (RFP)

**Non-declarative CI is prohibited (宣言型CI以外NG).** Apply the
[mandatory RFP CI rule](docs/small-runtime-principles.md#mandatory-declarative-ci-rfp)
to all workflows and child consumers, not just this repository.

- The primary CI file is `.github/workflows/ci.yml`; safely migrate
  legacy primary filenames, preserving required checks, path filters,
  locked-CI digests and references. Keep distinct-purpose workflows separate.
- Declare `needs`, `if`, `uses`, `with`, matrices, permissions, caches
  and evidence. Invoke canonical CLIs; no new embedded implementation.
  Move generic processing to its owner and remove the obsolete copy.
- **NagoyAction** leads generic CI/pipeline orchestration and workflow
  validation (`doctor/show/run`, `localci`, `actionlint`); extend it
  upstream rather than build another runner or checker. Parent governance,
  reusable workflow distribution and source-pin verification remain here.
- Check **olnm** (OneLaunchNumerousModules) for existing one-command
  invocations, **QueRyu** for verified acquisition/cache/provenance and
  **CCCC** (CaChereCyCle) for reusable verified assets/byte primitives and
  nano_apt. Reuse relevant tools, including cli_args and yourself, rather
  than implement equivalents; record a reason for skipping an applicable
  candidate. Do not add unnecessary launcher/runtime dependencies.
- Applicable shared JUnit collectors MUST declare
  `producer-failed: ${{ contains(needs.*.result, 'failure') }}`, include
  relevant producer jobs, and dispatch on observed failure even before
  JUnit exists. Keep exact expected reports, SHA, permissions, cancellation
  behavior and separate recovery evidence. Update incompatible pins first.
- Review non-declarative CI as a violation; extend NagoyAction's existing
  inspection path and distribute enforcement through existing parent CI,
  with real positive/negative tests. Until a gate is actually enabled, do
  not claim automatic enforcement. New exceptions/duplicate engines are
  not an alternative to upstream implementation.

## Specialist reuse across active repositories

Apply the [specialist reuse baseline](docs/small-runtime-principles.md#at-least-one-specialist-reuse-per-active-repository): at least one real, regression-tested sibling capability per public non-archived repository beyond cli_args and generic fleet/launcher checks. Count existing calls before adding anything; prefer removing duplicate processing. Do not add an unused vendored file, compatibility layer or extra workflow to satisfy the target.

Apply [role and proposition based CI](docs/fleet-records.md#role-and-proposition-based-ci)
when changing CI or its tests: declare roles, unique propositions and execution
prerequisites; preserve unknown evidence and mandatory gates regardless of
weight; report success, coverage and density with their actual populations.
Use only applicable providers from the 30-repository responsibility table;
API availability is not proof of rollout or execution.

## CI composition and delegation (RFP)

Apply [CI composition and responsibility boundaries](docs/small-runtime-principles.md#ci-composition-and-responsibility-boundaries-rfp)
when adding or changing a shared workflow. Record whether to combine,
keep separate, delegate or retain it and why. Reuse the smallest native
job/step/canonical-CLI boundary that preserves triggers, permissions, failure
and cancellation behavior, real execution SHA, artifact contracts and
required checks. Do not concentrate generic processing in the parent,
force every workflow through NagoyAction, or merge independently triggered,
privileged, specialized-runtime or post-failure evidence jobs merely to
reduce YAML count. Reuse existing specialist owners, migrate actual callers
through verified pins. When a new path supersedes an old workflow, replace
its callers and remove the obsolete workflow in the same PR. Owner approval
(2026-12-03): do not wait for or rerun the retired workflow merely to obtain
its successful conclusion. Verify the replacement path at its actual head,
including required behavior, negative cases, evidence and permissions; retain
historical runs and independently required checks. No duplicate compatibility
lane or manual dispatch. Parent fleet governance and source-pin policy stay here.

## Parent-owned vendor CI (self-contained in this repository)

All fleet governance lives in **this parent repository only** (`myon-bioinformatics/myon-bioinformatics`): `vendor_sync.py`, `child-heads.json`, parent CI workflows, the distributable child workflow template (`templates/vendor-child-ci.workflow.yml`), and `templates/parent-pr.ref.json`. Do not split tooling across other repositories.

- **Monitored repositories**: only **public** (`visibility == public` and `private == false`), **non-archived** repositories under the `myon-bioinformatics` account (via GitHub API). Private and internal repositories are never monitored, even when an API token could read them. Their names, SHAs, and file contents must not appear in CI logs, `child-heads.json`, pull request bodies, or autofix commits. Stale private entries in `child-heads.json` are dropped silently (count only, no names).
- **Parent CI** (`run-parent-child-ci`): copies the parent `vendor.lock.json` (and `vendor/`) into a temporary workspace for an offline `check`, verifies monitored children copied `templates/vendor-child-ci.workflow.yml` verbatim to `.github/workflows/vendor-child-ci.yml` when present, independently verifies registered adopted source Git blobs and child files at recorded SHAs (including the **parent’s own** `vendor.lock.json` source pins via the same merged-into-default check), and reports branches whose tips are not merged into monitored child default branches (**report only**; does not fail CI).
- **Pending enrollment** (`--base-registry`, pull requests only): entries a PR only adds to an existing locked child in `vendor-consumers.json` are reported, not validated, at PR time only while absent from the immutable child lock recorded in `child-heads.json`; already adopted additions retain the complete topology, source and byte audit; they are validated by the child PR that adopts them, and push/schedule runs stay strict (red until the child lock includes them).
  Pure additions are compared after normalization: license shorthand that expands to a new LICENSE entry is an addition; changes to existing normalized entries remain strict.
- **Identity matching** uses SHA (primary) and GitHub repository id (required). Pull number is required for `parent-pr.ref.json` resolution and optional on `child-heads.json` entries. Other metadata (`created_at`, etc.) may be recorded under `optional` but must never fail CI on its own.
- **Auto-fix (pushes to `main`, 2026-11-29)**: on schedule, a write-capable job runs the full audit and commits the refreshed `child-heads.json` straight to `main` (`--autofix`): no branch and no pull request, so it does not depend on the repository setting that lets GitHub Actions create pull requests. The commit is made only onto the bytes the run read (if `main` moved, the run fails and the next one retries) and only when the file changes. When a child's new head changes which files it vendors, the same commit also writes that child's row in `vendor-consumers.jsonl` from its lock (registry first, then heads), but only if the full source and byte audit passes with the new row (2026-12-23). A lock whose sources do not verify, a changed workflow, parent reference, repository identity, or new enrollment is still held back: that head keeps its recorded value, the run fails, and a deliberate parent baseline review is required. Pull-request validation uses a read-only job without `--autofix`; schedule runs use the autofix job alone.
- **🔁 Follow main (2026-11-28)**: rows, `uses:` and git dependencies from the owner's own `myon-bioinformatics/*` repositories may follow `main` (`ref: "main"`, `@main`); `commit` still records the bytes placed. External sources stay SHA-pinned. See `docs/vendor-automation.md` "Follow main".
- **Children / Issue #56 compatibility**: retain the adopted `vendor-lock/1` and `ref=commit SHA` contract (own repositories may use `ref: "main"`, above). This PR does **not** authorize deleting child locks, retargeting existing reusable workflow pins, or promoting catalog recommendations. `vendor-catalog.toon` remains advisory. Parent `vendor-consumers.json` describes topology; `child-heads.json` anchors the immutable child revision whose adopted lock supplies commit/blob/SHA-256 and LICENSE/helper expectations. A lock change requires a reviewed parent baseline update; it is never silently accepted from the child under test.
- **Optional child workflow rollout**: copy `templates/vendor-child-ci.workflow.yml` byte-for-byte to `.github/workflows/vendor-child-ci.yml`, and add `templates/parent-pr.ref.json` with `pull_number`, `repository_id`, and the explicit full `commit` SHA. This PR changes only the parent; no child rollout is performed. Existing child checks (including nested locks) stay in place. The bootstrap verifies the PR number, base repository ID/name and selected SHA before fetching or executing parent code. Open PRs must originate in the parent repository; their heads can move, so a push requires an explicit reviewed SHA update or CI fails. Prefer a merged PR for a stable reference. Runtime checks use the same parent checkout, never a second mutable PR resolution. Reusable workflow refs cannot use `@pr/N` or `refs/pull/*`.

- Vendor lock `commit` values must lie on each source repository default branch **first-parent** history. **Guaranteed:** squash-merge commits and merge commits on `main` are accepted when on that line; no-fast-forward merge **intermediate** commits (for example github.io #39 / web-ui `77ff511` before merge commit `349b1f5`) are rejected. **Not guaranteed:** GitHub **rebase merge** replays pull-request commits onto `main`, so those intermediate commits can appear on first-parent history and pass this check—pin the squash or merge commit when stricter provenance is required.

Consumers may explicitly register an existing locked verification workflow via
optional `locked_ci` (`workflow`, full-file `sha256`) in `vendor-consumers/1`.
Parent CI verifies its regular Git blob at the recorded child SHA, while the
existing adopted source/file audit remains mandatory. An absent optional child
template is intentional for that consumer only if the approved workflow is
present and unchanged. Missing/modified approved workflows fail the audit and
block autofix; updating the approved digest requires parent review. Other
consumers retain the optional-template behavior. See the Flutter decision in
`docs/parent-child-ci-decision.md` for the acceptance conditions and boundaries.

## Placement by responsibility
- Shared apt preparation is owned by CCCC `ci/nano_apt.py` (Linux-specific specialist). Parent tooling owns vendor enrollment and SHA verification only, not an apt implementation or old-source fallback.

When considering an `XYZ.py` entry point, `XYZlib/` specialist modules, a
cross-repository transfer or deletion, follow
[the parent placement policy](docs/small-runtime-principles.md#responsibility-first-module-placement-rfp).
Do not use line counts or import frequencies as relocation thresholds. Preserve
canonical ownership, no new compatibility shims, existing dependency/SHA locks
and non-squash subtree history; validate real consumers and corrupt inputs.
The [inventory](docs/module-placement-inventory.toon) is advisory, not an
automatic migration authorization.

## Python import and module initialization order

Apply the [canonical Python layout](docs/small-runtime-principles.md#python-import-and-module-initialization-order)
to maintained Python sources. Check initialization precedence and public
exports, including `__all__` immediately after the completed import header.
Preserve vendor and frozen evidence, and verify actual behavior before merging.

## Queue and worker boundaries (RFP)

Apply [local task queues and worker control](docs/small-runtime-principles.md#local-task-queues-worker-control-and-handoff-rfp).
QueRyu can hold tasks/results independently; NagoyAction coordinates execution
and may consume the same durable queue contract without duplicating it.
Use native standard-library queues/Futures directly for simple local work.
Fenced attempts, explicit recovery and existing diagnosis/evidence handoff
remain mandatory where applicable; no mandatory pipeline or provider cycle.

## Workflow acquisition and evidence handoff (RFP)

Where applicable, use the [finite acquisition/execution/evidence route](docs/small-runtime-principles.md#acquisition-execution-and-evidence-handoff-rfp):
QueRyu obtains verified inputs, NagoyAction supplies applicable local
execution control, QueRyu obtains/records actual results where needed,
and existing checks judge them. Confirmed failure reaches Err-o-RoadRunner
via the existing collector; unknown evidence stays unknown or enters
evidence recovery. Keep GitHub Actions native scheduling, transport and
conclusions, gh_identity identity observation and owner-specific verification.
No circular imports, cyclic needs, automatic unbounded retry, or universal
mandatory wrapper around jobs.

## Long-running work and bounded parallelism (RFP)

Apply [bounded parallelism and measured work reduction](docs/small-runtime-principles.md#bounded-parallelism-and-measured-work-reduction-rfp).
Use exact attempt timing to identify candidates; verify independence, reuse
verified cache/output first, then choose native Actions matrices or bounded
stdlib local execution. NagoyAction owns shared local orchestration; yourself
owns fresh resource facts, cli_args owns commands, and existing evidence/JUnit
handoff remains mandatory. Python 3.15-only CI specialists are allowed;
preserve lower-version public contracts. Never assume a long task is
parallel-safe or report an unmeasured improvement. Use merged verified source
pins, not unmerged proposals.

## Cross-repository capability discovery and RFP handoff

Natural-language requests describe **outcomes**, not permission to reimplement each
step locally. Before adding a feature, use the responsibility-first placement
policy linked above:

1. **Decompose** the request into required capabilities, inputs, outputs,
   constraints, external permissions and acceptance tests.
2. **Discover** existing implementations across the owner's relevant public,
   non-archived repositories. Inspect README/docs, actual source, public API,
   tests, and real callers; confirm the checked revision. Repository names and
   unmerged PR descriptions alone are not proof of implemented capability.
3. **Place** each capability with its canonical owner. Prefer invoking or
   extending that owner's API over a second local implementation. Keep
   domain-specific adapters at their consuming boundary. Distinguish
   **implemented**, **partially implemented**, and **missing** capabilities.
   Treat each public, non-archived repository's canonical root Python entry
   (normally named for the repository) as a reusable capability candidate for
   tests and CI. Use the existing fleet/placement/catalog observations, then
   select only relevant APIs. A genuinely unused optional capability may be
   skipped with a reason; a required selected capability that cannot be loaded,
   executed or verified must fail or remain explicitly unverified, never pass.
   Apply this to production code, tests, fixtures and CI helpers alike. When a
   generic operation is missing or already implemented locally, contribute it to
   the canonical upstream owner first; update the consumer through its existing
   verified vendor/subtree mechanism and delete the superseded local code. See
   [upstream-first reuse](docs/small-runtime-principles.md#upstream-first-reuse-for-implementation-and-tests).
4. **Converge** overlapping implementations: choose the owner explicitly,
   migrate callers/imports/CLI/CI/tests, and remove obsolete copies and
   compatibility aliases. Prefer one canonical API throughout the fleet:
   **do not maintain old and new imports, CLI flags, paths, re-exports,
   `sys.modules` aliases or fallbacks solely for cross-repository backwards
   compatibility**. A temporary integration failure is preferable to an
   indefinite shim: fix the actual consumers at the source. Do not add
   dependencies, wrappers or packages solely to avoid checking the real owner.
   Before using a stale run log, local shell snippet or assumed runtime, check
   the actual execution boundary: **cli_args** already owns structured argv
   construction and bounded child-process execution (`Command`,
   `run_command`, `run_cli`); **yourself.py** owns read-only observation of
   OS/runtime/tool and CI-runner facts (`collect`, `diagnose`,
   `runtime_facts`, `session_facts`, `runner_fingerprint`). Collect
   environment facts on the host/job that will execute the command, at that
   attempt, rather than copying old CI image/version assumptions. Consumers
   decide which action is needed and what success means. Do not create another
   shell/process wrapper, cache an environment report as if it were current, or
   make yourself.py install/repair tools. Use explicit approvals for external
   mutations and retain the existing vendor/provenance contracts.
5. **Verify** the end-to-end call path, negative/corrupt cases and source
   identity, including fixed SHA, subtree, provenance and existing evidence
   contracts where applicable. Do not silently change those contracts. For
   test/error evidence, check the existing **xprobe** case/boundary, retired
   import and native pytest/JUnit observation APIs; retain the original child
   exit status and distinguish a successfully imported failure report from
   successful tests. For generated HTML, reuse **BlueProbe** on the actual
   output as a static DOM observer; use **BrowserTestKit** for browser/visual
   execution, not a second local HTML parser. A test that never ran or a
   missing report cannot certify success. External service changes require
   their own authorization; proposing a plan does not authorize executing it.

In feature PRs, add a brief **RFP / responsibility placement** section that
answers: what outcome is requested; which canonical repositories/APIs (with
links/revisions) already deliver each capability; what is reused versus truly
missing; which duplicates or old paths are removed; which consumers and
cross-repository tests were checked; and what remains unverified. Keep the
section concise and factual. Leave the next agent a reproducible invocation
or concrete next step rather than an abstract list of repositories.

### Procuring components and handing off timeline features

- **Start with the fleet, not a new implementation.** Use the
  [30-repository responsibility table](docs/fleet-records.md) to shortlist
  actual providers before designing new code. Verify each selected API against
  its source, tests and at least one real caller or CLI invocation at a named
  revision. Record what can be used as-is, what needs the upstream owner to
  take it on, and what is genuinely absent.
- **Separate the contracts.** FFSS owns simulation, domain state transitions
  and observation-point selection. ascii_artist owns presentation of ordered
  frames, checklists and display durations, not physical time. DRAgoWing owns
  graph and coordinate rendering; use ONTO for graph structure and
  connectivity. Markdown and PSWB document and assemble the output from those
  contracts; do not infer missing observations, redo the calculation, or
  duplicate a renderer there. Use existing specialists for reusable math and
  validation rather than growing the simulator or presentation layer.
- **Finish the handoff.** Put a missing shared capability and its unit
  tests in the canonical provider. Consumers use the established fixed-SHA
  distribution path, perform only local composition/adaptation and end-to-end
  checks, and remove the superseded implementation once the real callers
  pass. Verify the installed or vendored artifact against that exact upstream
  revision, not merely the import name or a green provider badge.
- **Prove the outputs are preserved.** For a behavior-preserving handoff,
  compare generated manuscripts byte for byte and exercise every affected
  fixture frame in HTML and the terminal. Check order, highlighted state and
  display-duration bounds (individual and total) independently of the
  simulation's time/step/turn axis. Document intentional output changes and
  their acceptance checks; keep counts and receipts in the PR, not in this
  standing rule. See the [provider handoff](https://github.com/myon-bioinformatics/ascii_artist/pull/254)
  and [consumer verification](https://github.com/myon-bioinformatics/FluidFullSpeedSimulation/pull/178)
  as a worked example.

## Parent CI enforcement boundary

- Enforcement boundary: parent CI audits recorded revisions; it is not a required check on every child PR. Missing/uninstalled child workflows remain explicitly unenforced. Do not describe green parent CI as preventing child merges or as independent reviewer approval. See `docs/parent-child-ci-decision.md`.

- Child verification uses parent registry topology for adopted enrollment. Catalog `skipped` controls future recommendations and never invalidates an existing registered copy; source provenance and byte checks remain required.

## Cross-repository CI observation ledger (hourly monitoring)

- Reuse the existing SSIS/Aoi hourly monitor's observed GitHub metadata and
  verified producer evidence, and the parent's existing audit Pages build
  (`scripts/build_audit_pages.py`, `scripts/unified_operations.py`). Sites
  prototype hosting, databases, credentials, API writes and read-back are
  not operating dependencies. Do not add another schedule, workflow, scanner,
  or trigger tests or Pages publication merely to copy observations.
- Scope: registered public, non-archived repositories only. Preserve canonical
  repository identity, observed default-branch SHA, workflow ID, run ID,
  attempt (unknown if not returned), event, status/conclusion, source URL and
  observation time. Bounded or failed queries remain partial/unknown; historic
  and other-head runs remain separate. A green older head, Pages build or
  unrelated inbox workflow does not substitute for a required test.
- Preserve repository/run/attempt identity (null is unknown, never attempt 1).
  Reuse existing collection and exact SHA/run/attempt joins. Do not create a
  second persistent ledger or duplicate artifact bytes.
- CI metadata is not proof of individual assertions. Aoi owns actual cross-
  repository integration tests including C004; NagoyAction owns CI/evidence
  collection and failure receipts; each specialist owns its computation or
  rendering and relevant unit/contract tests. Record artifact SHA, observed
  source SHA, scope, same/different run, numeric/negative/compression/frame
  results separately and only when independently evidenced. Use the existing
  public producer-report TOON block in `docs/audit-pages.md` and immutable
  public source links; no inferred success. Update only that block. PSWB renders
  the existing overview and the consolidated `audit.md` exports the same data.
  Do not recreate retired JSON inputs or duplicate MD/JSON exports.
- Private Site records, credentials, unpublished artifacts and manual notes
  are not copied into the public repository. Keep unavailable evidence
  explicitly unknown. See `docs/audit-pages.md` for the receipt contract.
