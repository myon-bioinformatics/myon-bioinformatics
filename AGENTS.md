# Repository guidance

<!-- Canonical source: parent templates/AGENTS.md. Root copies are identical. -->

This guidance applies to every public, non-archived repository in the myon-bioinformatics fleet, including the parent. Edit the canonical template in the parent; the parent root and all child root copies must be byte-identical. Children use the existing verified vendor distribution and follow-main mechanism. Do not add repository-local agent policy, overrides, or another synchronization mechanism. Repository-specific technical contracts belong in documentation; their centrally assigned responsibility boundaries are binding for the relevant repository only.

## Scope

- Read the relevant documentation, source, and existing workflows before changing anything.
- Keep changes scoped to the request. Do not refactor unrelated code or upgrade dependencies without an explicit request.
- Preserve existing CI, deployment, and GitHub Pages configuration unless the task specifically requires a change.
- For review-only requests, report findings without editing files, creating commits, or opening a pull request unless implementation is requested.

## Workflow changes

- When modifying `.github/workflows/`, ensure actionlint passes.
- Quote YAML scalar values that contain `: ` or special characters.
- Do not broaden workflow permissions or alter deployment settings without a clear need.

- Prefer existing parent reusable workflows when they already cover the requirement.

## Shared data and repository responsibilities

- Read the applicable row of the [fleet responsibility table](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/fleet-records.md#30リポジトリの役割と適用条件) and the [repository-specific boundaries](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/fleet-records.md#repository-specific-boundaries) before choosing an implementation or test location. The parent owns policy; providers own their actual domain implementation. No local agent policy may supersede the centrally defined responsibility.
- Canonical public facts live in the Portfolio (`profile.json`, `api/repos.json`, `projects.json`, `services.json`); do not duplicate them.
- Prefer standard-library implementation and minimal verified source sets. Keep the supported Python 3.12 public contract and test newer Python 3.15 where applicable; actual runtime-specific requirements remain with their providers. Do not add tracked examples or standalone demo/report CLIs for new features; compose in existing CI and keep fixed test inputs in fixtures. Do not introduce a new page, workflow, dependency, or wrapper merely to demonstrate reuse.

## Mandatory declarative CI (RFP)

**Non-declarative CI is prohibited (宣言型CI以外NG).** Apply the
[mandatory RFP CI rule](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#mandatory-declarative-ci-rfp)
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
  reusable workflow distribution and source-pin verification remain with the parent.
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

Apply the [specialist reuse baseline](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#at-least-one-specialist-reuse-per-active-repository): at least one real, regression-tested sibling capability per public non-archived repository beyond cli_args and generic fleet/launcher checks. Count existing calls before adding anything; prefer removing duplicate processing. Do not add an unused vendored file, compatibility layer or extra workflow to satisfy the target.

Apply [role and proposition based CI](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/fleet-records.md#role-and-proposition-based-ci)
when changing CI or its tests: declare roles, unique propositions and execution
prerequisites; preserve unknown evidence and mandatory gates regardless of
weight; report success, coverage and density with their actual populations.
Use only applicable providers from the 30-repository responsibility table;
API availability is not proof of rollout or execution.

## CI composition and delegation (RFP)

Apply [CI composition and responsibility boundaries](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#ci-composition-and-responsibility-boundaries-rfp)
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
lane or manual dispatch. Parent fleet governance and source-pin policy stay with the parent.

## Parent-owned vendor CI (applies to the parent and its consumer contracts)

All fleet governance lives in **the parent repository only** (`myon-bioinformatics/myon-bioinformatics`): `vendor_sync.py`, `child-heads.json`, parent CI workflows, the distributable child workflow template (`templates/vendor-child-ci.workflow.yml`), and `templates/parent-pr.ref.json`. Do not split tooling across other repositories.

- **Monitored repositories**: only **public** (`visibility == public` and `private == false`), **non-archived** repositories under the `myon-bioinformatics` account (via GitHub API). Private and internal repositories are never monitored, even when an API token could read them. Their names, SHAs, and file contents must not appear in CI logs, `child-heads.json`, pull request bodies, or autofix commits. Stale private entries in `child-heads.json` are dropped silently (count only, no names).
- **Parent CI** (`run-parent-child-ci`): copies the parent `vendor.lock.json` (and `vendor/`) into a temporary workspace for an offline `check`, verifies monitored children copied `templates/vendor-child-ci.workflow.yml` verbatim to `.github/workflows/vendor-child-ci.yml` when present, independently verifies registered adopted source Git blobs and child files at recorded SHAs (including the **parent’s own** `vendor.lock.json` source pins via the same merged-into-default check), and reports branches whose tips are not merged into monitored child default branches (**report only**; does not fail CI).
- **Pending enrollment** (`--base-registry`, pull requests only): entries a PR only adds to an existing locked child in `vendor-consumers.json` are reported, not validated, at PR time only while absent from the immutable child lock recorded in `child-heads.json`; already adopted additions retain the complete topology, source and byte audit; they are validated by the child PR that adopts them, and push/schedule runs stay strict (red until the child lock includes them).
  Pure additions are compared after normalization: license shorthand that expands to a new LICENSE entry is an addition; changes to existing normalized entries remain strict.
- **Identity matching** uses SHA (primary) and GitHub repository id (required). Pull number is required for `parent-pr.ref.json` resolution and optional on `child-heads.json` entries. Other metadata (`created_at`, etc.) may be recorded under `optional` but must never fail CI on its own.
- **Auto-fix (pushes to `main`, 2026-11-29)**: on schedule, a write-capable job runs the full audit and commits the refreshed `child-heads.json` straight to `main` (`--autofix`): no branch and no pull request, so it does not depend on the repository setting that lets GitHub Actions create pull requests. The commit is made only onto the bytes the run read (if `main` moved, the run fails and the next one retries) and only when the file changes. A changed lock, workflow, parent reference, repository identity, or new enrollment is still held back: that head keeps its recorded value, the run fails, and a deliberate parent baseline review is required. Pull-request validation uses a read-only job without `--autofix`; schedule runs use the autofix job alone.
- **🔁 Follow main (2026-11-28)**: rows, `uses:` and git dependencies from the owner's own `myon-bioinformatics/*` repositories may follow `main` (`ref: "main"`, `@main`); `commit` still records the bytes placed. External sources stay SHA-pinned. See [`docs/vendor-automation.md`](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/vendor-automation.md) "Follow main".
- **Children / Issue #56 compatibility**: retain the adopted `vendor-lock/1` and `ref=commit SHA` contract (own repositories may use `ref: "main"`, above). Do not infer authorization to delete child locks, retarget reusable workflow pins, or promote catalog recommendations from a governance change. `vendor-catalog.json` remains advisory. Parent `vendor-consumers.json` describes topology; `child-heads.json` anchors the immutable child revision whose adopted lock supplies commit/blob/SHA-256 and LICENSE/helper expectations. A lock change requires a reviewed parent baseline update; it is never silently accepted from the child under test.
- **Optional child workflow rollout**: copy `templates/vendor-child-ci.workflow.yml` byte-for-byte to `.github/workflows/vendor-child-ci.yml`, and add `templates/parent-pr.ref.json` with `pull_number`, `repository_id`, and the explicit full `commit` SHA. Existing child checks (including nested locks) stay in place. The bootstrap verifies the PR number, base repository ID/name and selected SHA before fetching or executing parent code. Open PRs must originate in the parent repository; their heads can move, so a push requires an explicit reviewed SHA update or CI fails. Prefer a merged PR for a stable reference. Runtime checks use the same parent checkout, never a second mutable PR resolution. Reusable workflow refs cannot use `@pr/N` or `refs/pull/*`.

- Vendor lock `commit` values must lie on each source repository default branch **first-parent** history. **Guaranteed:** squash-merge commits and merge commits on `main` are accepted when on that line; no-fast-forward merge **intermediate** commits (for example github.io #39 / web-ui `77ff511` before merge commit `349b1f5`) are rejected. **Not guaranteed:** GitHub **rebase merge** replays pull-request commits onto `main`, so those intermediate commits can appear on first-parent history and pass this check—pin the squash or merge commit when stricter provenance is required.

Consumers may explicitly register an existing locked verification workflow via
optional `locked_ci` (`workflow`, full-file `sha256`) in `vendor-consumers/1`.
Parent CI verifies its regular Git blob at the recorded child SHA, while the
existing adopted source/file audit remains mandatory. An absent optional child
template is intentional for that consumer only if the approved workflow is
present and unchanged. Missing/modified approved workflows fail the audit and
block autofix; updating the approved digest requires parent review. Other
consumers retain the optional-template behavior. See the Flutter decision in
[`docs/parent-child-ci-decision.md`](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/parent-child-ci-decision.md) for the acceptance conditions and boundaries.

## Placement by responsibility
- Shared apt preparation is owned by CCCC `ci/nano_apt.py` (Linux-specific specialist). Parent tooling owns vendor enrollment and SHA verification only, not an apt implementation or old-source fallback.

When considering an `XYZ.py` entry point, `XYZlib/` specialist modules, a
cross-repository transfer or deletion, follow
[the parent placement policy](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#responsibility-first-module-placement-rfp).
Do not use line counts or import frequencies as relocation thresholds. Preserve
canonical ownership, no new compatibility shims, existing dependency/SHA locks
and non-squash subtree history; validate real consumers and corrupt inputs.
The [inventory](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/module-placement-inventory.json) is advisory, not an
automatic migration authorization.

## Python import and module initialization order

Apply the [canonical Python layout](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#python-import-and-module-initialization-order)
to maintained Python sources. Check initialization precedence and public
exports, including `__all__` immediately after the completed import header.
Preserve vendor and frozen evidence, and verify actual behavior before merging.

## Tests and loose coupling (RFP)

- Increase meaningful propositions and negative/boundary observations without duplicating generic execution or fixture machinery. PythDRagoras owns proposition generation and evaluation, xprobe owns generic mutation and observation, NagoyAction owns orchestration, and consumers declare domain expectations. Extend the owning API when missing; do not reproduce it locally.
- Verify renamed or retired paths and imports, isolated execution and real caller integration; detect accidental dependence on names rather than adding compatibility aliases. Preserve exact evidence and measure actual work reduction.

## Queue and worker boundaries (RFP)

Apply [local task queues and worker control](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#local-task-queues-worker-control-and-handoff-rfp).
QueRyu can hold tasks/results independently; NagoyAction coordinates execution
and may consume the same durable queue contract without duplicating it.
Use native standard-library queues/Futures directly for simple local work.
Fenced attempts, explicit recovery and existing diagnosis/evidence handoff
remain mandatory where applicable; no mandatory pipeline or provider cycle.

## Workflow acquisition and evidence handoff (RFP)

Where applicable, use the [finite acquisition/execution/evidence route](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#acquisition-execution-and-evidence-handoff-rfp):
QueRyu obtains verified inputs, NagoyAction supplies applicable local
execution control, QueRyu obtains/records actual results where needed,
and existing checks judge them. Confirmed failure reaches Err-o-RoadRunner
via the existing collector; unknown evidence stays unknown or enters
evidence recovery. Keep GitHub Actions native scheduling, transport and
conclusions, gh_identity identity observation and owner-specific verification.
No circular imports, cyclic needs, automatic unbounded retry, or universal
mandatory wrapper around jobs.

## Long-running work and bounded parallelism (RFP)

Apply [bounded parallelism and measured work reduction](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#bounded-parallelism-and-measured-work-reduction-rfp).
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
   [upstream-first reuse](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#upstream-first-reuse-for-implementation-and-tests).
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

## Validation and delivery

- Run the smallest relevant checks already supported by the repository.
- Work on a feature branch and open a pull request; do not merge without explicit approval.
- In each PR, summarize the change, verification performed, and any known limitations.

- Enforcement boundary: parent CI audits recorded revisions; it is not a required check on every child PR. Missing/uninstalled child workflows remain explicitly unenforced. Do not describe green parent CI as preventing child merges or as independent reviewer approval. See [`docs/parent-child-ci-decision.md`](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/parent-child-ci-decision.md).

- Child verification uses parent registry topology for adopted enrollment. Catalog `skipped` controls future recommendations and never invalidates an existing registered copy; source provenance and byte checks remain required.
