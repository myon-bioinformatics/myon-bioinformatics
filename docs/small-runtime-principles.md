# Small-runtime first: measure what ingenuity can do

The working hypothesis is that many useful tasks can be solved in a small
environment with **Python and/or Node.js commands**, standard libraries, and
reusable local source. Start there and measure how far careful algorithms and
composition can take us before adding a larger runtime or dependency stack.
This is an experiment in capability, correctness and efficiency, not primarily
a project to build a hardened security sandbox.

The initial [runtime profiles and read-only planner](runtime-profiles.md)
describe stdlib-core and optional Aoi numerical-native requirements from explicit
JSON inputs. They do not install, inspect the host, measure performance or prove
execution readiness.

This principle guides the parent, reusable child tools and cross-cutting Flutter
work. It does not require replacing Flutter/Dart, browsers, native libraries or
other necessary project runtimes. For example, inspecting Flutter source or
summarizing test evidence with Python is a different claim from building or
running the Flutter application with Python alone.

## Prefer a small, reusable solution

- Establish a simple, correct reference implementation and a representative
  input set before optimizing. Use existing stdlib or Node built-in facilities
  and reusable project helpers where they fit.
- A one-liner is a useful entry point, not a code-golf goal. Keep its inputs,
  outputs, errors and prerequisites explicit; move repeated or nontrivial logic
  into a readable, tested helper rather than duplicating opaque commands.
- Try reducing work before adding resources: select only relevant inputs,
  stream large data, reuse verified intermediates, or choose bitsets, sparse
  representations and suitable algorithms. Measure setup, conversion,
  serialization and cache costs too, not only the attractive inner loop.
- Add a dependency or richer runtime when its benefits justify it. Record the
  specific capability or measured tradeoff that the small baseline cannot meet;
  do not describe an untested alternative as impossible.

## Compare results, not just speed

Use the same task, input identities, seeds and output contract for the reference
and candidate. Separate deterministic results from variable measurements.
For an exact optimization, compare complete outputs or canonical hashes and
check failures as well as successful cases. For an approximation, explicitly
state the changed contract, quality metric, acceptable error and any omitted
work. Partial coverage or lower fidelity is not equivalent correctness.

Measure correctness, quality/completeness, wall time and memory together when
claiming an improvement. Include CPU time, startup cost, throughput, cache state
and repeated-run variation where relevant. Report regressions and unsuccessful
experiments too. Label unavailable measurements as **not measured**, rather than
using an unrelated counter as a substitute: Python allocation peaks are not
process RSS; whole-cgroup history is not a per-worker invocation peak.

The small-runtime baseline concerns available tools and dependencies. A
resource-constrained comparison is a separate dimension: record the actual
environment and any configured limits. Neither 128 MiB nor one CPU is a fixed
entitlement or universal success target. If workers run concurrently, compare
sequential and concurrent execution on the same corpus and account for both
per-worker use and aggregate host use, including orchestration and buffers.
Do not claim total memory savings from a single worker's measurement.

Exercise relevant malformed/empty inputs, missing prerequisites, stale or corrupt
cache entries, timeouts and interrupted work. Test resource exhaustion when a
resource-limit claim is in scope and the environment supports it. Distinguish
expected injected failures, unsupported capabilities, skipped work and unexpected
test failures. A failure with a useful reproduction is evidence, not a reason
to silently narrow the reported workload.

## Proportionate evidence for a relevant PR

Use this checklist for changes that claim smaller runtime requirements,
algorithmic efficiency, approximation quality or parallel throughput. A small
local comparison can be sufficient. Documentation-only and unrelated PRs do
not need a new benchmark, and this guide does not add CI gates or require every
PR to provision an isolated resource lab.

1. **Question and scope:** What useful task should work in the small environment?
   Name the Python/Node version, required commands, dependencies and any larger
   runtime still needed. State what is not being tested.
2. **Reproduction:** Give source revision/digests, input IDs or fixtures, seeds,
   commands and relevant host/limit details. Link the retained raw results.
3. **Reference versus candidate:** State the baseline, optimization or
   approximation, output contract, correctness/quality result and skipped work.
   Include relevant failure cases and their expected outcomes.
4. **Cost and tradeoffs:** Report measured time and memory with their scope and
   units; include preparation/cache costs and variation where material. For
   parallel work, include worker count and per-worker/aggregate evidence, or
   explicitly mark missing accounting. Do not claim unmeasured gains.
5. **Decision and limits:** Explain what to reuse, what did not improve and what
   remains unknown. Record independent review and applicable current-head CI;
   a skipped or untriggered job is not a pass.

The [PR template](../.github/pull_request_template.md) links here rather than
imposing this full checklist on every change. The parent keeps the common
principle; child and Flutter PRs can link to it and supply task-specific evidence
without duplicating the infrastructure or changing vendor adoption contracts.

## Boundaries

Use trusted, staged workloads. Process-level helpers do not provide hard isolation. Ordinary small-runtime experiments do
not justify claims of enforced CPU/memory/network limits; those claims require
separate OS-level configuration and evidence. No security or quota settings are
changed by adopting this principle.

Python/Node availability is not a replacement for a GPU, a model runtime, or
hardware acceleration. A mock adapter, cache replay or synthetic benchmark does
not demonstrate real model inference, equivalent quality, energy savings or
whole-project performance. State the boundary and measure the actual workload
before making those claims.


## Responsibility-first module placement (RFP)

The smallest runtime and the smallest *number of files* are different objectives.
Use **ownership and invocation contract**, not file size, line count, import
frequency or a blanket rule to merge/split source. This applies to every child
repository and also to the parent's own reusable code.

| Where | When it is the natural owner | Acceptance evidence |
| --- | --- | --- |
| `XYZ.py` | Canonical reusable primitives and a coherent public CLI. Keep it self-contained **when** copying that file alone is part of the contract. | `python -I -S XYZ.py --help` / isolated import, success and tampered-input regression |
| `XYZlib/` (or a descriptive package) | Specialized analyses, optional environments, domain adapters or features with their own release/change cadence. It may remain the **permanent** owner. | Direct canonical imports, explicit opt-in when specialized, standalone core unaffected |
| Another repository | A different owner already provides the operation (e.g., data storage versus observation versus graph query). | One authoritative implementation, cross-repo integration and source/version identity |
| Delete | An obsolete duplicate, compatibility alias or unused wrapper has no independently required contract. | Search all consumers and CI, replace references, negative regression; no silent pin/evidence rewrite |

**Single canonical CLI entrance:** Prefer one supported product CLI per repository
when its commands form a coherent interface. Repository-name/basename discovery
may normalize case and separators; documented names such as `ssis.py`,
`queryu.py` and `olnm.py` remain canonical. Route optional services and
specialists through that entrance without eager imports. Retire obsolete script
launchers, console entry aliases and duplicate parsing/execution rather than
maintain compatibility shims. Update actual callers, package entry metadata,
CI, documentation and regression tests together. Preserve imported APIs with
distinct responsibilities, test/dev tooling, frozen evidence and historical
source identities. Do not invent an executable for a component-only project.
Names are discovery hints, not evidence that a command is safe or has run.

**Decision procedure:** (1) name the owner and public API; (2) identify who
calls it and whether that operation is generic, domain-specific, or opt-in;
(3) verify `python -S`/optional imports and actual outputs; (4) choose the
simplest structure meeting that contract; (5) migrate consumers and tests
together, checking pinned SHA, provenance, non-squash subtree topology and
corrupt-input failures. Do not create a compatibility layer solely to keep old
path strings alive. Do not move a specialized module to the entry point simply
because it becomes popular, or split a coherent large entry point because it
crosses an arbitrary line count.

Examples observed on 2026-12-02: QueRyu's `queryu.py` owns verified cache/tar;
`queryulib` retains question/graph-specific work. CaChereCyCle's
`cccc.py` (renamed from `cacherecycle.py` in [CCCC #85](https://github.com/myon-bioinformatics/CaChereCyCle/pull/85)) is the store/spell owner, not a second QueRyu cache.
Linux package installation is an optional CI specialist owned by CCCC
`ci/nano_apt.py`; it is not imported into the copyable `cccc.py`,
while parent governance owns only strict distribution and source pins.
BlueProbe retains domain parsers in `probelib`; NagoyAction's `nagoyalib`
contains optional inbox/research work; DRAgoWing's `dragolib` contains native
overlap while stdlib rendering remains in `dragowing.py`. The large FFSS entry
is not a violation by its size. SSIS now exposes MCP/webhook service through
`ssis.py service` (merged #155); QueRyu exposes its optional specialists through
`queryu.py` (merged #125). Their libraries remain separate;
Ironmate now delegates its Office CLI through `ironmate.py` into specialist
`ironlib/` and is **not** a standalone one-file distribution. The location
reflects ownership rather than a mandatory one-root-file quota. Pending
TopOntoLogy/TaxOntOy package PRs should follow the same decision process
without assuming a merge.

The [read-only placement inventory](module-placement-inventory.toon) records a
first wave of 16 current public Python trees with explicitly documented
decisions; it is **not** an automatic placement or migration instruction.
To audit checked-out owners without network or dependency installation:

```sh
python -S scripts/check_module_placement.py --checkout QueRyu=../QueRyu --checkout BlueProbe=../BlueProbe
```

A missing checkout is unverified, **not** a pass. The checker verifies only
explicitly recorded entry files, specialist directories and forbidden eager
imports in the supplied checkout. It does not infer semantic responsibility,
verify remote current heads, or overwrite any source, lock, or evidence. A
change in responsibilities still needs human review and real tests.

### Python import and module initialization order

Owner-approved machine-oriented layout for maintained Python sources in all
public, non-archived development repositories (2026-12-06). This is a project
contract, not PEP 8 formatting or a physical line-number requirement.

1. Optional shebang and encoding declaration; then the module docstring.
2. `from __future__ import ...` when required.
3. Standard-library imports: one direct `import a, b, c` statement, then
   one `from ... import ...` statement per provider.
4. External dependencies: the same direct-import and from-import order.
5. Project-owned modules, including relative imports: the same order.
6. `__all__`, if declared, immediately after the completed module import
   header, before other module metadata (such as `__version__`), constants,
   types, functions, classes and execution entry points.
7. Remaining metadata, definitions and initialization in dependency order;
   explicit execution entry points last.

Within each group, order module/provider names and imported member names A–Z
(casefold, with original spelling as a tie-breaker); keep aliases. Use one
physical line per direct-import group and per from-import provider; do not
join different from-import statements with semicolons. Omit empty groups.
No arbitrary line-length limit. Wildcard imports are forbidden in maintained
code. Remove genuinely redundant imports, not required side-effect imports.

Prefer one explicit, static list or tuple of public export names for
`__all__`. Preserve the existing export set and ordering contract, including
re-exports. Do not add an empty export list to a module merely for formatting.
If a computed export list or a required bootstrap must run later, declare
its actual prerequisites; restructure only with evidence that behavior is
preserved. Never promote function-local, optional, conditional or
TYPE_CHECKING-only imports to eager module initialization just for layout.

Propositions to verify separately: ordered blocks; evidence-backed group
classification; sorting and single-line grouping; explicit non-wildcard
imports; unique intended bindings; export declaration placement and valid
public names after initialization; required initialization precedence;
unchanged behavior and public API. Unknown classifications or initialization
dependencies are unverified, not success. Keep original vendor/subtree
provenance and frozen research/negative fixtures; normalize providers first.

Use xprobe's canonical AST observations and mutation facilities instead of
a second parser per repository; the parent owns the policy, ONTO and
PythDRagoras own applicable dependency/proposition reasoning, and
NagoyAction owns applicable CI execution. Reuse only integrated, verified
capabilities. Test the observer against noncanonical inputs (reordered,
combined, aliased, wildcard, nested and guarded imports). Format compliance
does not establish semantic equivalence. This policy defines the target;
it does not claim that a full automatic gate or fleet rollout already exists.

### At least one specialist reuse per active repository

For each public, non-archived repository owned by this account, aim for at
least one verified, useful reuse of another sibling's canonical specialist
capability beyond `cli_args`, generic launchers, and baseline fleet/CI checks.
An existing product, build, test or CI call counts when it actually exercises
the capability; a vendored file, documentation link or unused import alone
does not. Count existing integrations first and migrate only real overlap.

Record the consumer, owner, canonical file/API, source revision or verified
checkout, actual caller and successful regression evidence. A missing
observation is unverified rather than a pass. Prioritize gaps and remove
superseded implementations in the same migration. Preserve standalone
entry-point contracts; use test/build-only adoption when a runtime dependency
would undermine them. Do not introduce placeholder calls, extra workflow
files, cyclic runtime dependencies or compatibility layers merely to meet
the minimum. If no useful integration is found, record the gap and inspect
the next candidate rather than add dead code.

### Mandatory declarative CI (RFP)

**Non-declarative CI is not allowed (宣言型CI以外NG).** This is a MUST
for the parent and all public, non-archived child repositories, including
core tools, tests, release and Pages workflows. YAML and pipeline definitions
declare what to execute and under which conditions; they must not become
another implementation of the tools. This is a responsibility rule, not a
line-count target or a requirement to force every command onto one physical
line.

- **Declare:** triggers, dependencies (`needs`), predicates (`if`),
  matrices, inputs/outputs, `uses`/`with`, narrowly scoped permissions,
  timeouts, cache keys and evidence paths. A direct CLI invocation (including
  multiline argument formatting), or minimal platform-required bootstrap,
  is acceptable. Do not put new shell/Python/JS programs, loops, ad hoc
  parsing, retry/cache algorithms, duplicate validation or diagnostics into
  workflow YAML. Move existing embedded implementations to the canonical
  owner, then remove the old copies. A missing owner capability is a reason
  to extend its API, not a reason to embed an independent implementation.
- **Name consistently:** the primary CI workflow file is
  `.github/workflows/ci.yml` (lowercase). Converge legacy names such as
  `python-tests.yml` when they are the primary CI. Distinct Pages, release,
  scheduled and reusable workflows retain descriptive names; do not combine
  unrelated triggers/permissions merely to reduce file count. Before a
  rename, update path filters, references, tests, documented links, protected
  check requirements and locked-CI digests through their approved mechanisms.
  Preserve job/check identities and remove obsolete paths after migration.
  A rename with an unverified required-check or lock impact is incomplete.
- **NagoyAction leads generic CI/workflow orchestration and validation.**
  Reuse [its canonical CLI](https://github.com/myon-bioinformatics/NagoyAction)
  (`nagoyaction.py doctor/show/run` for declared TOML pipelines,
  `localci` and `actionlint` for workflow validation). Extend NagoyAction
  upstream when a reusable scheduling, pipeline execution, workflow
  inspection or declarative-CI validation feature is missing. Do not recreate
  these features in every child or assume NagoyAction already implements a
  GitHub Actions runner. The parent still owns fleet governance, vendor
  registration/pins and GitHub-specific reusable workflow distribution;
  GitHub Actions retains native triggers, permissions and job scheduling.
  Domain jobs remain with their owners.
- **Reuse the single-command entry points first.**
  [OneLaunchNumerousModules (olnm)](https://github.com/myon-bioinformatics/OneLaunchNumerousModules)
  is the unified human/agent CLI entry, not a second implementation. It
  already delegates `actionlint` to NagoyAction and supports pinned tools,
  offline/cache operation and Python one-liners. Prefer its existing
  non-interactive command when it fits the runner and pin contract; a direct
  canonical CLI is also valid and avoids unnecessary launcher dependencies.
  Do not require shell initialization, a global install, or mutable latest
  sources solely to invoke one tool. Add missing generic operations to the
  correct owner and expose them through olnm where useful.
- **Separate acquisition, assets and execution.**
  [QueRyu](https://github.com/myon-bioinformatics/QueRyu) owns fetching,
  conditional GET, cache/provenance, verified bytes and offline retrieval
  (`PoliteFetcher.get_bytes`, `Cache.put_bytes`, `queryu.py blob`).
  [CaChereCyCle (CCCC)](https://github.com/myon-bioinformatics/CaChereCyCle)
  owns verified reusable assets/derived bytes (`cccc.py get/sync`,
  `verify_stream`, archive primitives) and its optional `ci/nano_apt.py`.
  Reuse these before inventing curl/download/cache/asset generation logic.
  Keep GitHub artifact transport and native dependency caches where they
  already serve their platform contract; an external cache hit must not
  substitute for required source identity, freshness or test evidence.
  Do not publish credentials, private input, logs or private artifacts into
  the public CCCC store. Cache only what the selected owner can verify;
  recompute when identity, inputs or required evidence do not match.
  cli_args owns command execution; yourself owns fresh runtime facts;
  xprobe, BlueProbe, BrowserTestKit and Err-o-RoadRunner retain their
  established verification, browser and diagnosis responsibilities.
- **Required JUnit failure handoff.** Every applicable producer collector
  using the parent's reusable JUnit workflow must declare
  `producer-failed: ${{ contains(needs.*.result, 'failure') }}`.
  Include every relevant setup/vendor/test producer in `needs`, and allow
  the collector to run after failure even if a change-detection output is
  absent or no JUnit was generated. Keep cancellation, exact expected
  reports, tested SHA, read-only permissions and original failure status.
  Use Err-o-RoadRunner's distinct recovery tickets for pre-JUnit failure;
  never invent product-test success, or mix deliberately failing regression
  evidence into the normal product collector. Update an obsolete reusable
  workflow pin through the verified rollout before passing a new input.
  If a repository uses a different evidence mechanism, document and verify
  the equivalent failure handoff or migrate it; a missing report is not a pass.

**Review gate:** Reject new or modified non-declarative workflow logic;
existing violations are migration work, not precedents or permanent
exceptions. Record the owner/API, source revision, direct invocation,
existing alternatives evaluated, removed duplication, and success/failure/
missing-evidence tests in the RFP section of the PR. A genuinely irrelevant
tool may be skipped with a concrete reason; do not indiscriminately install
every tool. A required capability that cannot be verified remains a failure
or explicitly unverified, not a pass.

Extend the existing NagoyAction workflow inspection/actionlint path to
enforce this policy mechanically (and use the parent's existing validation
workflows to distribute the check). Cover embedded imperative logic,
primary CI naming, producer handoff wiring, and explicit platform bootstrap
boundaries with positive and negative regression cases. Do not introduce a
second independent lint engine or a monitoring service. Roll out across
existing workflows using the current registry and real consumers; distinguish
policy adoption from actual per-repository enforcement. Until the check is
implemented and enabled, review is required and enforcement is **not**
automated. Preserve external Action SHA pins, reviewed source identities,
subtree topology and artifact provenance throughout.

### Bounded parallelism and measured work reduction (RFP)

For all applicable public, non-archived repositories, review long-running CI,
tests and generation against their exact run/attempt and source revision.
Independent work should not wait for unrelated work; this is a review rule,
not a blanket requirement to create a pool in every module.

- Start from the parent's existing [CI timing observations](fleet-records.md#observe-exact-ci-timing)
  (`ci_status.py --timing` / `fleet_records.ci_timing`). Rank measured job and
  step durations separately, retain incomplete observations, and inspect real
  callers and declared prerequisites. A long step is only a review candidate;
  timing and source names do not establish independence or a critical path.
  No private repository inventory, log publication or new collector.
- First avoid work with verified identical inputs or reusable outputs
  (QueRyu acquisition/cache, CCCC assets, native Actions caches as applicable).
  Then parallelize independently verified units. Never omit required tests,
  provenance, failure reports, or coverage to make a faster result look green.
- Use GitHub Actions native job/matrix/`needs` scheduling for hosted jobs.
  For local tasks, use stdlib directly when simple; NagoyAction is the canonical
  upstream for shared bounded local execution control and declared dependency
  planning. Its optional specialist is `nagoyalib/parallel.py` (Python 3.12+
  DAG execution, Python 3.15+ native parallel map). The parent's
  `vendor_fleet_plan.execute` and update waves use the locked NagoyAction source
  at [783606a](https://github.com/myon-bioinformatics/NagoyAction/commit/783606a184d5893d86d1a45982de1514b4fa250a)
  ([main CI](https://github.com/myon-bioinformatics/NagoyAction/actions/runs/47648908610)).
  Fleet-specific scope, hold/status and evidence construction remain at the
  consumer boundary; the provider owns bounded completion-driven execution
  and DAG layers. Preserve the root single-file distribution; do not create
  a second scheduler in a child. No unconditional migration of simple stdlib calls.
- CI/development-only features may use Python 3.15 native facilities:
  `ThreadPoolExecutor` for I/O, `InterpreterPoolExecutor` for compatible
  isolated CPU tasks, `ProcessPoolExecutor` for process isolation,
  `map(buffersize=...)` to bound pending input, `os.process_cpu_count()`,
  and `graphlib.TopologicalSorter` for declared dependencies. Choose modes
  explicitly; do not assume all callbacks, native extensions, filesystems
  or shared browser objects are parallel-safe. Public lower-version
  contracts remain separately tested. No fallback layer solely for obsolete APIs.
- Use fresh yourself resource observations, explicit worker/queue caps and
  measured per-worker costs; account for quota, memory, API throttling,
  nested pools, oversubscription and runner-minute costs. cli_args owns
  subprocess execution and its timeout/output contract. Isolate temporary
  paths and browser contexts per worker; do not share mutable output or
  publish before successful aggregation. Thread timeouts cannot forcibly
  stop running threads; process termination does not guarantee descendant cleanup.
- Remove proven duplicate initialization before adding concurrency. Review the
  existing 30-repository inventory, not merely the repository where a duplicate
  was found. Reuse an interpreter, immutable parsed input, or browser process
  only inside a finite execution scope with identical initialization options.
  Do not share mutable document/profile state, process-global configuration
  that changes the observation, credentials, or stale environment receipts.
  A no-change result is valid when the runtime is already reused or its
  initialization is necessary; do not add a cache, wrapper, workflow, or
  runtime merely to touch every repository.
- BrowserTestKit owns real browser observation. Feed complete provider-produced
  HTML with its original publication root and assets to the existing preview
  path; batch same-engine previews with a fresh disposable browser context for
  each target when supported by the locked revision. Preserve order, errors,
  source and artifact identity, timeout and release. Keep independent launches
  for cross-engine/option comparisons, process isolation, or other conditions
  that require them. Compare named CSS regions using BTK's raw geometry and
  overlays; thresholds and propositions remain with the existing responsible
  provider. Geometry agreement is not proof of clickability, content equivalence,
  animation parity or correct network/storage behavior.
- Use independent execution as the correctness reference. Compare identical
  inputs, options, viewport and budget in repeated matched trials. Reuse
  yourself for resource measurements, NagoyAction for the existing estimated
  compute-joule model, and SakAnalytics for paired summaries. Distinguish
  largest individual RSS, simultaneous process-tree memory and host/cgroup
  memory; label estimates, scope and missing observations. A faster aggregate
  is not a RAM reduction unless the comparable memory observation decreases.
- Compare serial and parallel outputs (order or canonical digest), negative
  cases, cancellation/cleanup, peak aggregate resources and wall time in
  comparable environments. Keep all failures visible to the existing JUnit
  and Err-o-RoadRunner handoff; no retries or skips disguised as success.
  Record unmeasured speedups as unmeasured. Rank candidates mechanically,
  but require evidence of independence before enabling concurrency.

### Acquisition, execution and evidence handoff (RFP)

For workflows that actually require input acquisition and result collection,
prefer an explicit, finite **QueRyu → NagoyAction → QueRyu** route. GitHub
Actions is still the hosted execution substrate and the authority for native
job order, permissions, artifact upload/download and conclusions. Do not
require these tools for jobs that do not need their capabilities.

1. **Acquire:** QueRyu (`queryu.py blob`, `PoliteFetcher.get_bytes`,
   `Cache.put_bytes`) obtains needed inputs at a verified identity, reuses
   valid cached bytes and records acquisition provenance. gh_identity owns
   GitHub-specific API/run/attempt/artifact identity and observation; QueRyu
   must not implement a second GitHub client or bypass its throttling.
2. **Execute:** GitHub Actions runs declared jobs; NagoyAction supplies
   applicable local pipeline execution, explicit prerequisites and bounded
   parallel work. cli_args owns command invocation; yourself owns fresh
   resource observations. Preserve the original exit status, source
   identity and output evidence, even on failure.
3. **Collect:** Return actual produced bytes or references to QueRyu where
   verified acquisition/storage is needed. Preserve producer SHA, exact
   run/attempt/job identity, hashes and collection completeness. Do not
   replace native Actions artifact transport or the parent's existing
   JUnit/evidence contracts with a new cache or receipt schema. An output
   missing before JUnit exists is a missing observation, not a fabricated
   product test. Private logs/artifacts remain at their authorized boundary.
4. **Judge:** Existing domain checks, xprobe, ONTO or the native job
   conclusion supply the appropriate judgement. Verified bytes alone do
   not prove the test passed. Success proceeds to normal consumers;
   confirmed execution/verification failure goes to Err-o-RoadRunner
   through the existing parent collector and
   `ci-failure-handoff/1` receipt. Incomplete or unavailable evidence
   goes to evidence recovery/needs_evidence, preserving any original
   failure. Cancellation and skipped work are distinct; an inconclusive
   or false scientific proposition is not itself a broken CI run.

The two QueRyu stages are distinct invocations (input and result), not a
circular package import, a cyclic GitHub `needs` graph, or an unbounded
automatic repair loop. Declare actual dependencies only. Independent
branches may run in parallel; collect failures as well as successful
outputs. Repair/re-test is a separate bounded attempt retaining history.
Use existing [QueRyu byte acquisition](https://github.com/myon-bioinformatics/QueRyu/blob/main/docs/binary-acquisition.md),
[NagoyAction](https://github.com/myon-bioinformatics/NagoyAction),
and [Err-o-RoadRunner evidence investigation](https://github.com/myon-bioinformatics/Err-o-RoadRunner/blob/main/docs/sentinel-squads.md).
A consumer missing a generic capability should extend the owning provider,
not add duplicate fetching, execution, judgement or diagnosis. Verify the
actual caller and its source pins before integrating. This is a composition
principle, not an assertion that every existing workflow already follows it.

### Local task queues, worker control and handoff (RFP)

QueRyu and NagoyAction may each expose usable queue capabilities independently;
do not turn the acquisition/execution route into a mandatory linear pipeline
or introduce a provider cycle. Keep one authoritative implementation for a
shared durable queue contract, with optional execution adapters and direct
standard-library queues where appropriate.

- **QueRyu** owns local durable task descriptors, priority/FIFO holding,
  claim/lease/acknowledgement, result receipts and attempt history. Merged
  [QueRyu #120](https://github.com/myon-bioinformatics/QueRyu/pull/120) supplies
  the standalone `queryulib/task_queue.py` using SQLite. Consumers may use
  the storage primitive without NagoyAction. Keep large verified source
  and result bytes in the existing Cache; pass stable data references.
- **NagoyAction** owns worker allocation, execution modes, bounded
  dispatch, supervision and explicitly declared dependencies; reuse the
  queue contract rather than duplicate its persistence or require QueRyu
  for simple in-memory work. The existing `nagoyalib/parallel.py` and
  research-specific `worker.py` remain distinct. Use a verified source
  pin only after integration. Live workers, processes, threads and Future
  handles stay in their owning runtime; handoff is by task/attempt/input/
  output/receipt identity, not by serializing live handles.
- Use standard-library `queue.Queue`, `PriorityQueue`,
  `multiprocessing.Queue`, `asyncio.Queue`, `Future`, `threading.Event`,
  `sqlite3`, and `graphlib.TopologicalSorter` wherever they fit actual
  lifetime, isolation and durability requirements. These are allowed
  primitives, not a requirement to wrap or use every one of them.
- Expired or lost ownership means interrupted/unverified, not safe retry
  or success. Fence stale completion; retain original failure and attempt
  history. A local lease does not prove worker liveness or exactly-once
  external effects. Replay only after explicit verification of safety.
  Err-o-RoadRunner remains the diagnostic/handoff owner; xprobe and domain
  checks remain the judgement owners. Never publish queue tokens/private
  payloads or substitute a local queue for native hosted Actions scheduling,
  artifact transport or existing failure collectors.
- Roll out through existing vendor/subtree and evidence contracts; prefer
  optional capabilities and small direct APIs over compulsory imports.
  No central daemon, distributed broker or mandatory new infrastructure
  unless independently required and verified.

### Reusable tool composition and browser UI (RFP)

MAKIMONO now supplies reusable tool connections and build-time browser entry
modules. Recheck its actual API before placing that work in PSWB or a consuming
site. The verified implementation at
[`cd7a07627787fd57957aef7364d4e87da3b1a608`](https://github.com/myon-bioinformatics/MAKIMONO/tree/cd7a07627787fd57957aef7364d4e87da3b1a608)
includes [`makimono.browser_entry`](https://github.com/myon-bioinformatics/MAKIMONO/blob/cd7a07627787fd57957aef7364d4e87da3b1a608/src/makimono/browser_entry.py)
(`entry_module`, symbolic `js` calls, `new` and `await_`) and the
[canonical browser-module recipes](https://github.com/myon-bioinformatics/MAKIMONO/blob/cd7a07627787fd57957aef7364d4e87da3b1a608/tools/build/browser-modules/build.py),
including the Tone build formerly maintained in PSWB.
[Integrated CI 47756120191](https://github.com/myon-bioinformatics/MAKIMONO/actions/runs/47756120191)
verified Python 3.12/3.15 and the existing optional real-browser module lane.

| Capability | Owner and boundary |
| --- | --- |
| Tool behavior, algorithms and engine exports | The original provider; MAKIMONO does not reimplement the engine. |
| Reusable tool connections, entry-module source and shared build recipes | MAKIMONO; use native imports and existing dependency locks/build tools. |
| HTML/CSS, local module embedding, controls and UI bindings | PSWB; the existing player and product-specific interaction remain here. |
| Acquisition and source identity | Existing QueRyu, js-adopt, vendor and gh_identity contracts. |
| Retained bytes, restoration and cache verification | CaChereCyCle; no second cache/catalog in the composition layer. |
| Browser observation and interaction evidence | BrowserTestKit; the consumer declares expected behavior and thresholds. |
| Site content, presets, placement and publication | The consuming application. |

Python-generated JavaScript is source for the selected runtime, not evidence
that it executed. Validate generated bytes and actual browser behavior
separately. A direct provider call or a single consumer's small initializer
does not need a MAKIMONO wrapper. Do not force every repository into a linear
chain. Migrate verified callers to the integrated fixed SHA, compare outputs
and side effects, then remove the superseded recipe/import/entry; retain no
compatibility shim or duplicate build path. Preserve existing schedules,
workflow boundaries, frozen evidence and independent parallel work.

### AR-ready input and shared operations (RFP)

Owner direction (2026-12-31): across Portfolio and the shared application
components, every live camera route is optional **local input** or derived
observation, not a display of raw images of people or places. This includes
scanning and background controls, not only tracking. Explicitly selected
image or document files are a separate user-authored input. The goal of
tracking is accessible manipulation of virtual objects, not recognition of a
human hand. Apply the same established operation contract to touch, mouse,
keyboard, single-pointer placement and coordinate input from hands,
assistive devices, tools or other controllers.

- Keep authored geometry, dimensions, source data and print scale separate
  from placement and in-progress operations. Reuse the same selection,
  hold/move/rotate/scale/place, drawing and undo/restore contracts in 2D,
  3D, images/slides, video, PDF and application top-level views. Centralize
  tracking configuration and calibration in the AR workshop, not each consumer.
- Live camera use, tracking and voice are explicitly enabled, with visible
  status and a camera-free keyboard/single-pointer alternative (WCAG 2.5.7).
  Process only necessary derived camera information locally; never display,
  record, retain or transmit raw camera frames. Stop all camera tracks on
  disable, navigation,
  backgrounding, permission withdrawal or a late grant after cancellation.
  Loss of tracking cancels the uncommitted operation, preserving the original
  and last committed state. Recognized handwriting remains a candidate until
  confirmed; do not silently overwrite document input.
- Reuse PSWB's shared controls, input adapters and camera lifecycle;
  MAKIMONO owns reviewed external module adoption, licenses and pinned
  assets. Consumers compose the existing controls; use Aoi/SSIS/DRAgoWing
  for existing math, geometry and rendering, and BrowserTestKit for actual
  interaction, lifecycle, accessibility and communication evidence. Do not add
  an independent tracker, renderer or history manager in each workshop.
- Verify synthetic coordinates and real browser behavior first, and distinguish
  them from device-camera evidence. Check local-only processing, authorization,
  no-camera alternatives and preserved exports before adoption. No additional
  dependency or page is implied by this policy.

Implementation and acceptance tracking remain in
[parent #907](https://github.com/myon-bioinformatics/myon-bioinformatics/issues/907)
and its responsibility-specific issues:
[PSWB #885](https://github.com/myon-bioinformatics/PySaiyanWeBoo/issues/885),
[MAKIMONO #499](https://github.com/myon-bioinformatics/MAKIMONO/issues/499),
[BTK #519](https://github.com/myon-bioinformatics/BrowserTestKit/issues/519),
[Portfolio #1141](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/1141).
These are planned capabilities, not proof of implementation or device support.

### CI composition and responsibility boundaries (RFP)

**Centralize reusable contracts, not all implementations or all workflows.**
The parent supplies the smallest useful GitHub Actions integration surface
and fleet governance. GitHub Actions remains the actual hosted scheduler
and permission/artifact boundary. NagoyAction owns reusable pipeline
execution, inspection and local preflight, not a second hosted runner or a
mandatory intermediary for native `uses`, `needs`, `if` or matrices.
Specialist repositories own their reusable processing. Each consumer owns
its domain-specific checks, inputs and acceptance criteria.

Review every proposed new shared workflow, consolidation, or delegation:

1. **Combine** repeated declarations or preparation when their trigger and
   lifecycle, trust context, permissions, runner/runtime, failure and
   cancellation semantics, outputs and retry requirements are compatible.
   Reuse an existing job-level workflow for a real job boundary, a
   composite action for steps sharing a job, or a canonical CLI for reusable
   processing. Prefer the smallest of those surfaces that preserves the
   contract; do not force a single giant workflow or a second wrapper.
2. **Keep separate** when a workflow/job is independently triggered, needs
   a distinct permission or deployment environment, isolates an optional
   runtime, fans out across independent runners, or must still execute
   when its producer fails before setup/JUnit. In particular, do not
   collapse post-failure collection into a test step that cannot run after
   runner/setup failure. Read-only PR checks must not inherit write or
   deployment rights. Keep independent schedules, concurrency groups and
   required check identities unless a reviewed migration proves equivalence.
3. **Delegate** generic processing to the real owner, even if the parent
   currently implements it: NagoyAction for reusable orchestration and
   inspection; gh_identity for GitHub identity/log retrieval; cli_args for
   commands; yourself for current environment facts; QueRyu for verified
   acquisition and provenance; CCCC for reusable assets, bytes and nano_apt;
   xprobe for test/JUnit evidence; Err-o-RoadRunner for diagnosis and
   recovery tickets; PSWB and BrowserTestKit for their respective web
   generation and browser-verification contracts. Use the existing olnm
   entry point where useful. Preserve native Actions artifact/cache
   transport; do not route platform-native operations through an extra
   framework just to standardize calls. Parent fleet governance, vendor
   source pins and reviewed promotion remain parent-owned.
4. **Replace and verify**: inventory actual callers and source revisions,
   compare triggers, rights, job graph, artifact paths, real checkout SHA,
   failures and required checks before/after. Exercise successful, failed,
   skipped, cancelled, setup-failure/no-JUnit and stale/corrupt-evidence
   paths as applicable, with actual consumers and supported runtimes.
   A skipped or inaccessible check is not a pass. Migrate using existing
   pin/subtree contracts and delete superseded workflows, duplicate
   implementations and wrappers in the same migration PR. Per owner approval
   (2026-12-03), success of the retired workflow is not a prerequisite: do not
   wait for its result, dispatch it, or rerun it solely to retire it. Evaluate
   the replacement's automatic CI on the exact proposed head and its current
   base, preserving independently required coverage and historical evidence.
   Do not remove a unique check or bypass branch protection; migrate actual
   required-check contracts explicitly. No compatibility shim or new runtime
   dependency solely for this reorganization. Measure runner setup/time or maintenance reduction
   if claiming gains. Never merge incompatible jobs just to reduce YAML
   count.

#### Initial workflow triage (observed 2026-12-03)

The following eight parent `reusable-*.yml` files were inspected at
[`3620e382`](https://github.com/myon-bioinformatics/myon-bioinformatics/tree/3620e382f584b0929ae094c54a032984206296d8/.github/workflows).
This is an initial review, not authorization to remove files or proof of
all caller compatibility. Use existing fleet records and actual caller
sources for a migration; do not maintain another dependency registry.

| Existing workflow | Initial decision / next boundary to verify |
| --- | --- |
| `reusable-change-detection.yml` | Keep the early job/output contract. It already calls the shared classify-changes action; consolidate repeated step preparation only if callers keep the same suite selection, full-run fallback and downstream gates. |
| `reusable-actionlint.yml` | Keep native syntax checks and read-only job; reuse NagoyAction inspection, not another RFP checker. Coordinate with [#490](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/490). |
| `reusable-junit-identity.yml` | Keep independent downstream collection with exact expected reports and producer failure gate. Move generic evidence and log processing to xprobe/gh_identity, diagnosis to Err-o-RoadRunner; retain the common GitHub transport. Coordinate with [#488](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/488), not another collector. |
| `reusable-stdlib-runtime.yml` | Candidate for shared runtime/test preparation with compatible Python jobs; preserve isolated `-S` contracts, platform matrix and independent check identities. Do not assume arbitrary shell command strings are the desired final declarative API. |
| `reusable-parent-pin-check.yml` | Keep source pin policy and verification under parent governance; reuse verified generic acquisition/identity and command helpers rather than duplicating those implementations. |
| `reusable-follow-main.yml` | Keep write-capable source adoption separate from ordinary read-only validation. Delegate generic execution/acquisition; preserve reviewed candidate checks, provenance and safe push conditions. |
| `reusable-pages-static.yml` | Keep build/verify/deploy job and permission boundaries, including protected deployment environment. Reuse PSWB generation, BrowserTestKit verification and verified CCCC/cache primitives; remove duplicate logic only after exact artifact/deployment evidence is verified. |
| `reusable-lean-verify.yml` | Keep the opt-in pinned Lean runtime and theorem-evidence contract separate from general Python CI. Inspect the existing `lean_verify.py` and actual formal consumers before deciding whether a specialist owner should take additional reusable logic. |

Record the merge/separate/delegate/retain decision and its reason in relevant
RFP PRs. When ownership is unclear or multiple independent callers may be
affected, request cross-owner review rather than creating a permanent
exception or a speculative transfer. NagoyAction's existing inspection path
may later enforce mechanically observable contracts; semantic placement
still requires review and actual consumer evidence.

### Shared spine, independent branches

For CI and test selection, apply the
[role and proposition contract](fleet-records.md#role-and-proposition-based-ci).
Bind stable roles to their canonical functions, declare unique obligations,
and keep execution dependencies separate from semantic relations. Priority
weights do not waive required tests; success, evidence coverage and density
retain their populations, units and unknowns. The linked contract records
all 30 repositories' specialist roles and the current deployment boundary.

The cross-repository architecture is a **responsibility-first graph**, not a
single framework into which all implementations must be folded. A small
canonical capability can support many independent consumers. Keep domain work
at the branches; put only independently reusable operations at their real
owner. A shared component should not import its downstream domain consumers
solely to provide convenience or compatibility. The goal is less duplicated
implementation and maintenance, not fewer repositories or a graph with one
mandatory central node.

Use existing [fleet records](fleet-records.md), `vendor-consumers.json` and
recorded source identities to find the actual edges. Registry enrollment
expresses intended placement, not proof of a live runtime import. Evidence
relations, optional adapters, execution dependencies, candidate edges and
display geometry have different meanings. Do not introduce another manual
dependency ledger or treat a visually central node as an owner.

When evaluating a transfer, record the number of independent implementations
before/after, consumers migrated, old paths removed, and verification targets
from the existing impact/basis queries. A high fan-out can be a benefit of
reuse, but also increases the impact of a change; keep the API small and verify
the real dependent paths. A cycle in evidence is not itself a runtime import
cycle. Unmeasured maintenance savings are not a measured reduction.

```sh
python -S tools/vendor_fleet_plan.py query deps DRAgoWing
python -S tools/vendor_fleet_plan.py query reverify 'markdown:markdown.py'
```

The commands use the existing published fleet graph (or an explicitly supplied
graph snapshot); they do not perform a fresh full-fleet audit. Render selected
nodes and existing edges through DRAgoWing rather than reimplementing graph
drawing in the parent. The proposed explicit spine layout in
[DRAgoWing #121](https://github.com/myon-bioinformatics/DRAgoWing/pull/121)
is a display view only, not a new dependency assertion. The caller selects its
axes; retain disconnected nodes and cross-links rather than fabricate a tree.

### Reuse-first rich Markdown and figures

**Functional coverage comes before pixel-perfect reproduction.** An illustrative
diagram, screenshot or rich Markdown example describes the information to
convey, not a request to reproduce every visual detail or to build another
renderer. For each request, write down the must-preserve semantics (e.g.,
statuses and evidence, labels, actual graph edges, inclusive/exclusive bounds)
and treat incidental typography, spacing, colors and icon shapes as optional.
Explicitly state when the output is an approximation or when a renderer does
not support a particular appearance.

Select the smallest existing capability that meets those semantics, in this
order **where applicable**:

1. Ordinary Markdown headings, links, tables, code, lists, task lists and
   display-math extraction in the canonical
   [markdown](https://github.com/myon-bioinformatics/markdown) module.
2. Existing Mermaid or DOT conversions, or
   [ascii_artist](https://github.com/myon-bioinformatics/ascii_artist)'s
   graph/card-flow rendering when the source is structural rather than a
   photograph.
3. Existing ascii_artist `ascii-artist-figure/1` composition: `flow`,
   `axis`, `checklist`, `figure_template()`, `make_figure()`, `figure_html()`
   and `figure_fence_html()`. Use markdown's already-supported
   `markdown_to_html(..., fence_renderers={"ascii-figure": figure_fence_html})`
   to opt in. Markdown must not import a figure-specific renderer, parse
   provider JSON, or fetch files to reinterpret a fence. For screen-shaped
   material, use ascii_artist's TOON `ui-mock` parts instead of a bespoke
   page: the catalogue in its `docs/ui-mocks.md` held 129 examples at
   2026-12-31, including the `chart`/`formula`/`code`/`flow`/`box` parts
   and the table `foot`/`tones` extensions added in
   [ascii_artist #349](https://github.com/myon-bioinformatics/ascii_artist/pull/349),
   rendered to HTML (SVG) and to the terminal. Values are drawn as
   supplied; calculation and judgement stay with their producers, and
   real-browser appearance of the examples remains unverified.
4. DRAgoWing's existing Plotly/interactive figure functions when interaction
   or specialty visualization is actually required. Domain judgments and
   evidence stay with their producers; storage/cache retrieval belongs to
   its existing owner.

This is a **capability-selection guide, not a mandatory conversion ladder**.
If an ordinary Markdown table conveys a status report, stop there: do not
invent an elaborate JSON graph. If a currently pinned consumer lacks the
needed API, record the precise gap and its existing source SHA before
deciding whether to update that consumer's approved pin. Do not silently
bypass a lock, add an in-place copied renderer, or create old/new API aliases.

Only add a reusable primitive when the existing implementations cannot express
a required meaning and the missing contract is demonstrably generic. Place it
with its responsible owner, update the smallest affected surface, exercise
invalid inputs and actual consumers, and record the difference between
**rendered successfully**, **semantically accurate**, and **visually identical**.
Never claim a browser's visual match without browser/pixel evidence.

Reusable JSON figures should be authored from valid scratch templates or
Python dictionaries, not by maintaining a second hand-written spec. The
application may supply bytes from stdin, a temporary file or an existing cache
path; ascii_artist validates/renders supplied data while storage and caching
stay external. An unknown fenced language stays an escaped code block rather
than triggering speculative rendering. No new runtime dependencies or
compatibility layers for this convenience alone.

### Portable rich Markdown: HTML and rich terminals

Owner direction (2026-12-13): Markdown + TOON is the shared authoring
surface for rich HTML and rich terminal output, not just a browser-specific
format. Reuse the existing Markdown document/fence contract and
provider-owned structured values; do not add a second document model or
new syntax when these already carry the required meaning. Preserve stable
identities, text, data, relationships, state and the intent of interactions.
Rendering, input methods and capabilities remain target-specific.

- **Standards first:** use the current [WHATWG HTML Living Standard](https://html.spec.whatwg.org/) and relevant standard CSS/Web APIs rather than waiting for a numbered “HTML6” release. Prefer semantic elements, native disclosure (`details`/`summary`), dialog, popover, links, forms, SVG/MathML and native controls where applicable. For shared-element motion, prefer the [View Transition API](https://developer.mozilla.org/en-US/docs/Web/API/View_Transition_API) in a trusted host that supports it; do not require motion to operate the document. Respect reduced motion, focus, keyboard use and the existing scriptless/sandboxed preview boundary. Add only minimal shared styling or behavior when native functionality and existing APIs are insufficient; no bespoke animation engine or per-document script requirement.
- **Terminal projection:** inspect markdown, ascii_artist and existing BrowserTestKit terminal observation APIs before implementing anything new. Prefer existing text/Unicode/ANSI rendering and terminal capability observation; reuse applicable specialist figure and math data. Use explicit text, tables, disclosure headings or accessible keyboard interaction appropriate to the host; do not require a browser, JavaScript, color, mouse or terminal graphics protocol for basic meaning. Unknown or unsupported rich records remain readable source or an explicit text representation. Do not invent a separate terminal-only schema.
- **Responsibility-first reuse:** markdown owns parsing/authoring and delegated fences; the existing TOON codec owns decoding/encoding; ascii_artist and DRAgoWing own their figure structures and applicable projections; Ironmate owns generic markup conversion; PSWB/RenderMarket owns HTML composition and shared UI. MAKIMONO provides applicable existing external modules, BlueProbe static HTML observation, BrowserTestKit actual browser/terminal execution evidence, and Portfolio exercises the existing viewer. Inspect actual APIs and source pins before assigning or extending a capability; this list is not proof that any proposed terminal renderer already exists. Contribute missing generic functionality upstream and adopt it through existing verified distribution; no new dependency, page, workflow or compatibility renderer merely to reproduce an illustration.
- **Bidirectional contract:** aim for rich HTML ↔ shared semantic document/records ↔ rich terminal, not lossless reconstruction of arbitrary HTML/ANSI screen bytes. The same source and declared operations should have equivalent meaning in both projections; retain authored source or structured records when exporting cannot recover a feature. Keep target-specific presentation and transient animation out of canonical data. Report unsupported/irreversible conversions explicitly; never fabricate successful round trips.
- **Acceptance:** exercise the existing viewer, a real terminal where applicable, and the ordinary Markdown/text fallback with shared valid and invalid input. Verify text/IDs/relationships/numeric values, open/close or navigation intent, keyboard access, width/theme handling, escaping and security, and meaningful round-trip invariants. Use actual execution evidence and report HTML and terminal capabilities separately. Native UI motion is optional, and an unobserved terminal or browser is not a passing test.

### Consolidate evidence without losing its contract

Owner direction (2026-12-21): across the public, non-archived parent, child
and descendant repositories, consolidate redundant Markdown/JSON evidence
into an existing canonical document or record stream, and retire superseded
files in the same reviewed change. Prefer fewer maintained originals, not
fewer files at the cost of information, correctness or independent evidence.

- For human-readable history, merge short explanations and related measurements
  into the existing README or purpose-specific Markdown, with descriptive
  headings, a usable contents link, source/run SHAs and retained provenance.
  Embed structured values as TOON using the existing Ironmate/markdown codec
  and Rich Markdown/PSWB preview path. For like machine-consumed records,
  prefer an existing compatible JSONL stream; migrate real callers rather
  than inventing a wrapper, parser, duplicate source or a new page.
- Before deleting anything, inspect the exact current trees, open PRs, code,
  tests, CI, Pages/navigation/relative links, external consumers and locked
  vendor or subtree ownership. Keep lockfiles, required interface JSON,
  schemas, configurations, fixtures, original evidence or licence/attribution
  when they have a distinct contract. Do not rewrite historical SHAs or
  distributed copies; change the canonical source and synchronize through
  its existing provenance mechanism. Unknown usage means retain pending
  verification, not delete.
- Verify the original and canonical representation round-trip without losing
  value, type, order, null, identity, source or links. Exercise migrated
  readers, rendered headings/links and relevant CI; report file counts and
  byte totals including increases, applicable skips and remaining consumers.
  Merge only with current-head required checks and track post-merge CI.
  Reuse existing records and audit comments rather than adding a new ledger.

The parent [#744](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/744)
is an example of applying this rule, not a claim that all descendant files
have been reviewed or consolidated. Aoi's existing audit remains the owner
of its canonical evidence updates; do not regenerate retired duplicate
parent Markdown/JSON. Coordinate with concurrent owners before editing.

### GIF-first temporal images and semantic color

Owner direction (2026-12-14): make the progression visible by default to
both users and developers. Treat a static image as a single state and a
sequence as ordered states with timing. Prefer GIF as the default **image
presentation/export for temporal content** (operation guides, UI behavior,
simulation progression, and visual regression evidence); do not require
arbitrary photographs, logos, vector figures, precision images, or source
measurements to be transcoded to GIF. Never invent intermediate observations
or animate a static image merely to meet a format preference.

- Retain original inputs, source identity, ordered frames or provider-owned
  states, timing, relevant captions and numeric evidence independently of the
  GIF. GIF is a portable presentation, not the canonical scientific record
  or proof of events between sampled frames. Preserve exact color and alpha
  in the original when quantization, compositing or frame reduction is lossy.
  For imported GIFs distinguish encoded patches/disposal and the composited
  visible frames; keep original bytes when exact re-export is required.
- Reuse PSWB's existing GIF encoder/composer/recorder and maker, and
  BrowserTestKit's existing screenshot/GIF evidence capture and receipts.
  Reuse ascii_artist's static frames and text/ANSI projections, DRAgoWing's
  figure data, the existing Markdown + TOON dispatch, and verified cache
  and compression providers where applicable. First inspect actual APIs
  and pins; extend the responsible owner only for missing generic behavior
  (e.g., bounded animated input decoding or frame analysis). Prefer supported
  native media APIs; unsupported decoding is explicit, not a silent first
  frame or a successful full-sequence observation. No new player, clock,
  renderer, page, workflow, or dependency solely for this policy.
- Provide a static key frame or ordered stills plus text and timing as the
  non-animated projection; respect reduced motion, accessible controls and
  scriptless previews. Do not require a terminal to support image graphics.
  Prefer change-driven recording, identical-frame reuse and existing byte
  budgets; report frame reductions, duration rounding and quantization.
  Use measured size/time and memory budgets, not GIF at any cost.
- Treat colors as data: distinguish observed RGB/RGBA (including alpha),
  semantic roles, theme-derived values and numeric color scales. Keep the
  original palette and values independently of the theme and use the same
  declared numeric range when comparing figures. Reuse PSWB's theme palette,
  contrast and pixel-grid functions, and DRAgoWing's color-scale functions;
  use text, symbols or patterns so color is never the only status signal.
  Do not apply a theme conversion to original scientific/image pixels.
- Acceptance for applicable changes: actual GIF playback/frame order,
  variable duration, repeated states, transparency and disposal, palette
  limits, damaged input and resource bounds; original data and source/run
  identity retained; light/dark and color-free terminal projections;
  real browser observations at narrow and desktop widths. Reuse existing
  BTK and specialist tests and distinguish exact versus lossy outputs,
  unsupported capabilities and unobserved behavior. No claim of fleet-wide
  rollout or automatic enforcement until actual consumers and checks pass.

### Upstream-first reuse for implementation and tests

Local ownership is not evidence that a capability is domain-specific. When a
consumer already has a generic helper (including a test-only parser, fixture
builder, assertion runner, cache or CLI helper), inspect the existing provider
and its real consumers first. If its public API is missing the capability,
contribute the smallest generalizable change and regression tests to that
provider; then update the consumer's canonical dependency or verified vendor
snapshot/subtree and remove the duplicate. Do not patch vendored bytes only,
maintain an indefinite local fallback, or import a production dependency just
to avoid using an existing test-only entry point.

For example, BlueProbe owns HTML/DOM observations, xprobe owns reusable case
execution and boundary inputs, and BrowserTestKit owns browser rendering and
interaction evidence. Consumers own their domain-specific fixtures, expected
results and acceptance criteria. Use the existing APIs first; a missing
assertion or observation primitive should be contributed to the appropriate
owner, not copied into each consumer. Reuse stdlib primitives directly where
no shared contract is needed. A parser observation is not proof of HTML5
conformance, visual fidelity or browser behavior.

Keep the existing source identity and lock/subtree governance: verify the
upstream revision and behavior, adopt the accepted source through the existing
mechanism, verify the real downstream call path including failures, and retire
superseded code and tests that exist only for compatibility. Candidate source
used in test-only integration must be distinguished from an adopted vendor
revision. Record the owner, upstream change, consumer adoption, deleted local
implementation and verified/remaining tests in the RFP handoff. Do not create
another distribution mechanism or generic wrapper merely to enforce this rule.

### Command execution and environment freshness

A consumer deciding *what* to do is not a reason to own another process
launcher. [cli_args](https://github.com/myon-bioinformatics/cli_args) already
provides `Command` (ordered argv without shell interpolation), `run_command`
(bounded timeout/output, exit status, stdout/stderr, env/cwd, dry-run) and
`run_cli` for Python scripts. When a real child process is needed, reuse the
canonical supported API and fix the calling tests/CI after changing its
interface; do not preserve independent `subprocess.run` wrappers merely
because they already exist. A plain stdlib operation needs no CLI process at
all. The consumer still owns domain commands, authorization, ordering and
acceptance criteria. No generic workflow runner is implied.

[yourself](https://github.com/myon-bioinformatics/yourself) is the
read-only owner of observed execution context, not the owner of commands,
installs or repairs. Prefer its existing `collect()`, `diagnose()`,
`runtime_facts()`, `session_facts()` and (in GitHub Actions)
`runner_fingerprint()` to assumptions copied from an old README, CI log,
container image or another machine. Observations are local to the actual
host, interpreter and collection time. `session_facts()` already reports
local observation time; runner fingerprints report image metadata when
available. Capture the observation in the **same job/attempt**, before
choosing version-dependent commands, and correlate it with the source SHA
and run identity in the consumer's existing evidence mechanism. A snapshot
from a different host or earlier run is historical evidence, not proof of
the current execution environment. Unknown/unavailable observations must
stay unknown; do not invent a version or silently treat a missing tool as
absent on every platform.

The minimal handoff is: **observe actual environment -> select existing
canonical program/argv -> execute through cli_args -> validate real
result and record provenance**. `cli_args` must not reimplement environment
probing, and `yourself.py` must not acquire arbitrary command execution,
installation, repair or shell scripting. Do not introduce extra local
compatibility shims or vendor copies. Honor existing code ownership,
pinned blobs and non-squash subtree synchronization; keep actual failures
visible rather than hiding them behind a fallback. This rule does not authorize
external changes that were not already requested.

### Error and HTML evidence: connect the actual producers

Shared tools cannot detect failures they are not passed. The reusable
[xprobe](https://github.com/myon-bioinformatics/xprobe) APIs include
`run_cases`, `boundary_cases`, `discover_import_references`, the
`pytest_receipt` validator and `cases_from_junit`. They help test a real
consumer's explicit inputs, identify retired imports and interpret test
outcomes. A clean static scan is not proof that the module imports, that pytest
collected the intended tests or that the generated HTML is correct.
`cases_from_junit` can successfully import **failed** test records; its
success return value is not the child process result. An expected failure
passes only when the consumer explicitly specified it and the observed
failure/exit code matches. Missing/truncated/uncollected receipts must not be
silently treated as green. `xprobe` is not the process launcher or the
error-diagnosis owner; `cli_args` handles executing the child and its
stdout/stderr/returncode, while Err-o-RoadRunner handles investigation.

[BlueProbe](https://github.com/myon-bioinformatics/BlueProbe) provides
`HtmlTree`, `HtmlSource` and DOM/HTML observation. It can examine the
**actual Markdown/ascii_artist/DRAgoWing/PSWB HTML output** using known
selectors and compare observed structure, text, attributes, escaped content
and omitted unsafe nodes against **consumer-owned** expectations. Its static
`html.parser` model is intentionally not HTML5/browser fidelity, nor a
second Markdown renderer. Use BrowserTestKit for JS, CSS, geometry and
interaction evidence. Do not write a new local HTML parser simply because
BlueProbe is not in the consumer's runtime dependencies: reuse approved
test-only sources and preserve their Git SHA/blob identity.

The reusable acceptance chain for a relevant HTML/CLI migration is:
`yourself` records the **current** runner/interpreter; `cli_args`
executes the real command and keeps its status/stdout/stderr; `xprobe`
runs real positive/negative cases and examines available complete test
evidence; `BlueProbe` inspects the emitted static HTML; BrowserTestKit
checks browser behavior where needed; the consumer asserts domain success
and attaches actual source/runner/test identities. Every stage must be
either verified or explicitly recorded as **not run**. The presence of
these APIs alone is not proof that a particular CI workflow invoked them.

Concrete adopted consumer: [PSWB RenderMarket integration](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/main/tests/test_render_market_integration.py)
uses test-only, pinned sources for `cli_args.run_cli`, `xprobe.run_cases`,
`BlueProbe.HtmlTree` and current-job `yourself` observations. [PSWB #378](https://github.com/myon-bioinformatics/PySaiyanWeBoo/pull/378)
places the optional composition API in `pswlib/render_market.py`, removes
tracked `examples/` and the demo CLI, and assembles reports in the existing
CI regression using canonical providers. Markdown owns parsing; ascii_artist
and DRAgoWing own figure rendering; PSWB owns UI composition. The
[main CI run 47571209237](https://github.com/myon-bioinformatics/PySaiyanWeBoo/actions/runs/47571209237)
succeeded at commit `19d176a45562fc166587d47655f5f2f3cc443adb`; that observation
is not proof of a future run or an adopted runtime dependency.

### OLNM source checkout entry points

Each of the 29 public non-archived providers other than OLNM declares its existing callable in `pyproject.toml` under `[project.entry-points."olnm.checkout"]`. Use the PEP 621 entry-point syntax, for example `ssis = "ssis:main"`. The source checkout group is specifically resolved from a trusted `OLNM_CHECKOUTS` directory. It neither installs a console script nor requires packaging a website, research checkout or fleet repository. Installed `project.scripts` remain available where supported; the same command name must resolve to the same callable in both declarations. Preserve canonical module ownership and put reusable implementation in the provider's library. Do not add wrappers purely for OLNM. Use the shared OLNM delegation test and targeted provider smoke checks to verify metadata, argument and exit-code forwarding, missing entries, and mismatches; retain specialist correctness tests at the owning repository. The hourly fleet monitor reconciles coverage with public inventory and verifies changed entries. The checkout resolver must fail clearly on missing metadata instead of guessing a filename or silently selecting another version.

### Canonical root entries as shared test and CI candidates

Assume a public, non-archived repository's canonical root entry is a candidate
for reuse by any relevant consumer, including tests and CI. It is not limited
to its own CLI or unit tests. Discover names case-insensitively and tolerate
hyphen/underscore spelling differences as hints; respect explicit names and
abbreviations in the existing module placement inventory and vendor catalog.
Do not invent a root module for component-oriented or multi-entry projects.

The existing `vendor_fleet_plan.py targets` report now includes `entry_points`
per repository, drawn from the same observed Git tree (no extra checkout or
import). It records candidate paths, Git blob where available, discovery basis
and declared layout. `standalone: not_checked` is deliberately not a successful
isolated import. A missing checkout is `not_collected`; an excluded repository
or observed tree with no matching root entry is skipped with its reason.
No new catalog, dependency ledger, vendor enrollment or automatic execution.

Before writing a generic test/helper, check these candidates and real APIs.
Stage only selected test-only sources through the existing verified mechanism,
run the actual relevant operation (cli_args), observe the current environment
(yourself), and assert the consumer's expectations with the appropriate owner.
An unneeded capability or explicitly optional unavailable environment can skip
with a reason. Once selected as required, missing source, import failure,
invalid evidence or failed behavior must not be converted into a skip/pass.
Do not install all tools or run every CLI on every job just to satisfy a name
convention. Preserve actual exit status and distinguish inventory from tests.


### RFP監査結果の可逆伝送

既存 `reusable-actionlint.yml` は、固定SHAの
[NagoyAction](https://github.com/myon-bioinformatics/NagoyAction/blob/5ce303c2c1b332bdad43f0b2411324e2bdb8084c/nagoyaction.py) の
`actionlint --rfp --rfp-report` で、標準出力と同じ構造化監査結果を一度だけ生成する。
違反・未検証の結果が実際に存在するときだけ、原本を `rfp-findings-<check run id>-<attempt>` に保存する。
その後、[TalkCompress](https://github.com/myon-bioinformatics/TalkCompress/blob/a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5/talkcompress.py)
の `pack-json --fine-grained --require-zlib-saving` を固定SHAで呼び、辞書・SHA-256・全封筒込みで有利な場合のみ
別のtransport成果物を保存する。成功した通常の監査では追加checkout・upload・圧縮を行わない。
監査自体は再実行せず、enforce-rfpの失敗判定、読み取り権限、標準出力を維持する。
成果物は個別のcheck runとattemptで区別し、指定した2ファイル以外のhidden filesを収集しない。
パケットはあくまで任意の追加伝送であり、原本・監査の合否を置換しない。


### Enforcing retired implementation ownership

`docs/implementation-ownership.toon` records reviewed canonical sources, required
locked vendor symbols and retired paths/symbols. The existing
`reusable-actionlint.yml` job checks the registered calling repository before
workflow-file selection, including code-only changes when the job runs.
Registered violations fail independently of the workflow RFP audit setting.
Unregistered repositories emit `not-enrolled`, not a claim of verified
ownership. Explicit offline `--checkout OWNER/REPO=PATH` requests reject
unknown repositories. AST duplicate discovery remains advisory.
Reviewed retirement globs beginning with `tests/` also check those selected
test helpers, applying only the test-specific rules. Unregistered tests and
the existing dependency, vendor, documentation and report exclusions remain
unaffected. AST clone discovery keeps its existing exclusions.
