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
`cacherecycle.py` is the store/spell owner, not a second QueRyu cache.
BlueProbe retains domain parsers in `probelib`; NagoyAction's `nagoyalib`
contains optional inbox/research work; DRAgoWing's `draglib` contains native
overlap while stdlib rendering remains in `dragowing.py`. The large FFSS entry
is not a violation by its size. SSIS retains distinct public CLI and
MCP/webhook-service entry points even with the service under `seqlib/`;
Ironmate now delegates its Office CLI through `ironmate.py` into specialist
`ironlib/` and is **not** a standalone one-file distribution. The location
reflects ownership rather than a mandatory one-root-file quota. Pending
TopOntoLogy/TaxOntOy package PRs should follow the same decision process
without assuming a merge.

The [read-only placement inventory](module-placement-inventory.json) records a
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

### Shared spine, independent branches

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
python -S vendor_fleet_plan.py query deps DRAgoWing
python -S vendor_fleet_plan.py query reverify 'markdown:markdown.py'
```

The commands use the existing published fleet graph (or an explicitly supplied
graph snapshot); they do not perform a fresh full-fleet audit. Render selected
nodes and existing edges through DRAgoWing rather than reimplementing graph
drawing in the parent. The proposed explicit spine layout in
[DRAgoWing #121](https://github.com/myon-bioinformatics/DRAgoWing/pull/121)
is a display view only, not a new dependency assertion. The caller selects its
axes; retain disconnected nodes and cross-links rather than fabricate a tree.
