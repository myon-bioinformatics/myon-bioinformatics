# Fleet records: identifiers, relations, basis and time (minimal spec)

`fleet_records.py` links the records the repositories already keep, so two questions get a direct answer:

- **What changed → where must it be updated, retested or rechecked** (変更の影響先 / 再テストが必要な対象 / 再検証が必要な記録)
- **What is a judgement based on** (判断の根拠)

It is owned by the parent (AGENTS.md: fleet tooling lives here only) and runs inside the existing entry point,
`vendor_fleet_plan.py` (`impact`, `report`, `graph --format jsonld`, `query why|reverify`). It reads records and
never rewrites them; it adds no database, no RDF/OWL store, no network beyond what `--fetch` already does, and no
LLM. Python 3.11+ standard library only (`tomllib`, `ast`, `json`, `hashlib`).

### Review each repository's public entry point

The existing fleet graph uses the root Python candidates already discovered from
repository-name/basename (case and separator normalization), placement inventory
and vendor catalog. It now includes every observed candidate in the **same**
`tests_for` scan as vendor copies and generated files. Each
`coverage[repository].entry_points` row carries revision, blob, discovery basis,
test/workflow references, and existing declared cross-repository consumers with
pins, registration state, consumer revision and source lock. A repository can both provide and consume tools;
this does not impose a one-directional execution DAG.

`reference_observed` means a static import or workflow text reference;
`mention_only` is weaker, and `no_reference_observed` is a review candidate,
not proof of nonuse. Workflow path filters and comments can be references.
All rows retain `execution: not_checked` and `standalone: not_checked` until
actual separate evidence establishes those contracts. No candidate is imported
or run solely because its basename matches. Package/site repositories without
a root candidate are not required to invent one. Unavailable repositories retain
`not_collected`, distinct from an observed tree with no root candidate.
Existing Pages/fleet reporting
already receives the public non-archived inventory; no new workflow or registry
is needed for this review. Use actual consumer inputs, tests and fixed pins
before migrating or retiring a caller.

## 1. Identifiers

| Class | Node string | Identity |
| --- | --- | --- |
| Repository | `Repo:` | GitHub `repository_id` from `child-heads.json`; a name is a label. Previous names (`optional.previous_names`) resolve to the current name everywhere, records included. |
| Directory | `Repo:prefix/` | a hub's subtree prefix, or a directory a record names as its scope |
| File / Workflow / Record | `Repo:path` | path at one revision (commit SHA, or the parent's working tree) |
| Entry | `Repo:path#key` | one entry of a record: `propositions.toml#P1`, `ledger.jsonl#P1@<recorded_at>` (one judgement), `ledger.jsonl#P1` (the verdict in that ledger) |
| Run | `Repo:actions/runs/N[/attempts/M]` | a GitHub Actions run, or one attempt |
| PullRequest | `Repo:#N` | repository-qualified, so `app#5` and `relay#5` never meet |

Versions are commit SHAs, Git blob ids, sha256 digests or a TOML entry's content at a commit. Times are the
record's own (`recorded_at`, `recorded`, `date`, a snapshot's `generated_at`); the time of the run that read
them is `checkedAt` and is never presented as an observation time.

### From handle to key (鍵の昇格)

A relational table fixes its primary key first. Here identity is a claim that is settled last and can be
withdrawn: a thing gets a handle at once and a key only when the observations support one.

| Step | What happens | Here |
| --- | --- | --- |
| 1 🏷️ handle | give a name that carries no claim | `R1`, a row number, a path, a repository name |
| 2 👁️ observe | add attributes and relations, each with its record, time and basis | section 2 |
| 3 🧩 group | put what cannot be told apart into one class; "indistinguishable" is not "the same" | `rule_graph` classes (PythDRagoras), `sha256-index` |
| 4 ✂️ split | one new observation may split a class; nothing is merged for good | a new row splits a rule class |
| 5 🔑 promote | an attribute set that is complete and unique, and survives change, becomes the key; old handles stay as aliases | `repository_id` over the name, `previous_names` |
| 6 🚨 demote | a key that collides is reported, never overwritten | `duplicate-id`, identity conflict of a repository |

`ONTO/ontology.py:key_report(items, candidates)` (the parent's verified vendor) is step 5 and 6 for any list of entries: per candidate it says `key`, `repeat`
(the same entry twice), `collides` or `incomplete`, for those entries only. On the Err-o-RoadRunner corpus
(458 entries): `id` collides for 7 ids; the colliding entries differ in `source_file` and `sha256`;
`id+source_file` is unique where present but 101 entries lack it, so it is `incomplete` and not promoted.

`collides` takes precedence over `incomplete`, then `repeat`, then `key`. Missing entries and collision
groups are counted independently, so a partial observation never hides a known collision. Empty observations
are `incomplete`. `distinct`, `repeats` and `collisions` count complete value groups (a group with differing
entries is a collision, not a repeat); `missing` counts entries. Missing means absent, null or empty string;
zero and false are values. All dictionary entries in a corpus participate, including entries without `id`.
Values and complete entries are compared as canonical JSON: number `1`, string `"1"`, boolean `true` and
number `1.0` are distinct; object member order is irrelevant. Non-finite numbers are rejected. Candidate
field sets must be nonempty, with distinct nonempty names without `+` (reserved for report labels).
Composite values are grouped as tuples, never by joining display strings. Existing output fields and the
five-example cap are preserved; examples are display labels only. Input iterators are read once for all
candidates. Reports are snapshots, not a persistent identity registry: rerun on new observations to demote
a previous key; previously returned reports are unchanged. A `repeat` is not a promoted `key`.

A surrogate key plus a unique constraint added later is the same idea in a table (steps 1 and 5). What a
fixed schema has no place for is steps 3 and 4 — "not yet known to be the same" and "may split later".

### Who owns which logic

One owner per kind of logic; the others call it or read its output, and nothing is copied.

| Logic | Owner | Others |
| --- | --- | --- |
| identifiers, relation vocabulary, basis / compare / state, impact and basis walks | parent: `fleet_records.py`, `vendor_fleet_plan.py` | read `fleet.jsonld`; mcp-toolcall-lab `fleet_query` passes through |
| generic key promotion and representative cycle detection | ONTO: `ontology.py`, `knowledgegraph.py` | pinned sources in `vendor/`; parent only calls them |
| proofs between rules (exclusive, implies), rule classes | PythDRagoras `bitwise_surrogate.py` | Aoi takes it by subtree |
| ledgers that shorten text, round trip, cost with the codebook | TalkCompress | the parent's compressed facts and `rule_graph`'s listing reuse the idea, not the code |
| GitHub reads (runs, attempts, heads) | gh_identity | `ci_state` takes its rows |
| a record's own format | the repository that writes it | the parent adds a reader in section 3, never a writer |

New graph logic goes to the owner of its row; a new row is added here before a second copy appears anywhere.

## 2. Relations

Every relation is an edge **from what is depended on (`source`) to what must be rechecked when it changes
(`target`)**. One breadth-first walk is the impact; the reverse walk is the basis. The dependency edges of the
fleet graph (`vendor`, `launcher`, `license`, `workflow-pin`, `subtree`, `shared-tools`, `heads`, `catalog`)
keep their meaning; the evidence relations are:

| Relation | Code | Reads as | Found by (method) | Applies to |
| --- | --- | --- | --- | --- |
| `tested_by` | `tb` | source is exercised by the test or workflow target | `ast-import` (observed), `workflow` (observed), `text-mention` (derived), `locked_ci` (registry) | vendored copies, generated files and their generators |
| `produced_by` | `pb` | target is generated by source (`prov:wasGeneratedBy`) | `generator-marker`: "Generated by X" in the first 5 lines; `*.generated.json` `source`/`generator` | Ironmate slides, TalkCompress tense matrix, flutter `.g.dart`, mcp-toolcall-lab mocks and catalog |
| `derived_from` | `df` | target was computed or recorded from source (`prov:wasDerivedFrom`) | `sha256`, `git-blob`, `sha256-index` (derived), `ledger`, `receipt`, `receipt-url` (derived), `junit-corpus` | ledgers, input bundles, provenance and source receipts, browser receipts, corpus goldens |
| `observed_in` | `oi` | target was captured from the run source | `junit-corpus` | Err-o-RoadRunner JUnit failure corpus |
| `verified_by` | `vb` | source is checked by the record target | `receipt` | browser evidence receipts (`btk-evidence-gif/*`) |
| `supports` / `contradicts` | `sp` / `cd` | source (a judgement) supports / contradicts target (the verdict) | `ledger` | proposition ledgers (Supported / Refuted; Inconclusive is `pending`, neither) |
| `depends_on` | `pd` | target waits for source to merge | `audit-snapshot` (`ci_status` stacked PRs) | `--audit data.json` |

Each relation carries `lock` (the record asserting it), `basis`, `method`, and when they apply `compare`,
`state`, `pin` (recorded commit), `sha256`, `observed_at`, `value` (verdict, classification, counts, history).
Dependency edges additionally carry `registered`: whether `vendor-consumers.json` registers that copy.

### Basis, comparison, state

- `basis`: **observed** (read from a record or the tree) · **derived** (a fixed rule over records, e.g. a
  file-name mention or a hash found in a directory) · **hypothesis** (a candidate, e.g. a receipt naming an
  encoder module that resolves to no file). Hypotheses are listed as 候補 and never walked by `impact`.
- `compare`: **match** · **different** · **unknown**, and for commits **same** · **different** · **unknown**.
  A different commit or blob is never called old, incompatible or "must update". Plan rows say it separately:
  `content` (bytes), `commit` (pin vs source), `compatibility` (`not_assessed` until a test run says otherwise).
- `state`: **not_collected** 未取得 · **running** 実行中 · **success** 成功 · **failure** 失敗 ·
  **not_applicable** 対象外 · **unverifiable** 検証不能 · **pending** 未判定. A missing receipt, report or
  result is `not_collected`, never success.

### History is kept, not overwritten

- Observations at different commits or times are separate statements (dedup key includes `pin` and
  `observed_at`); one identifier with two contents is a `duplicate-id` finding, the first is kept.
- A ledger's newest judgement per proposition is the current one; its `value.history` keeps the earlier rows
  (last 8 inline, all counted) and `rows_with_counterexamples`, so a newer Supported never hides an older Refuted.
- CI per head (`ci_state`): only rows for the current head count; every attempt is kept; a retry that passed
  sets `retried_after_failure`; separate jobs (environments) stay separate.
- CI生存確認: `ci_heartbeat(repository, workflow_id, head_sha, discovery, expected=…, overdue=…, complete_from_start=…)` は既存 `gh_identity.workflow_run_discovery` の厳密な main・SHA・event・workflow ID 検索結果を `ci_state` に渡す。期待した実行で猶予を過ぎ、先頭から完全に取得してもrunが無い場合のみ `not_collected / expected_run_missing / critical` とする。全attemptが取消・skip・neutralのまま猶予を過ぎた場合は `required_verification_missing` と区別する。発火条件が不明、途中ページ・取得不能・別SHA/PR専用CIは `unverifiable` であり成功や停止確定ではない。呼出元が workflow 定義と差分から期待条件・猶予を決める。定期実行の時刻・回次の検証は呼出元の責務で、このhead限定APIはcronを評価しない。
- 自動更新後の `follow-main/1` 証跡については `follow_main_tree_matches(head_sha, tree_sha, receipt)` で既存のpush/検証済みtreeの同一性を照合できる。ただし元Artifact、run/attempt/job、成功した検査範囲との照合が別途必要であり、独立CI成功には置き換えない。新しい監視・記録形式や診断エンジンは作らない。
- Evidence graphs need not be DAGs: ONTO's `knowledgegraph.relation_cycles` reports cycles and the walk continues for the rest;
  `graphlib` orders only the update plan.

## 3. Record adapters (existing formats, recognised by content)

Candidates by format name conventions (`RECORD_PATTERNS`), then by content. Nothing is rewritten.

| Record | Relations | Checked | Stays unknown |
| --- | --- | --- | --- |
| `vendor.lock.json`, `shared-tools.lock.json`, `html-import-vendor/1` | vendor/launcher/license (+ `registered`) | content by blob, commit by pin | compatibility (tests) |
| Generator markers, `*.generated.json` | `produced_by` | generator path exists (`generator-missing` otherwise) | whether the output is current (regenerate and diff) |
| `docs/evidence/*.json` `btk-evidence-gif/*` | `verified_by` image→receipt, `derived_from` page→receipt, encoder pin | five separate layers: exists · digest · format (GIF/PNG header) · operation (shots, summary) · commit | visual expectation (`not_collected`: no review record exists) |
| `*/junit_corpus/classification.json` | `observed_in` run→case, `derived_from` case→golden | case/golden present, duplicate ids, FOUND / NOT FOUND / HINT counts (observed / absent / hypothesis) | run attempts (the corpus does not record them) |
| `cycles/*/outputs/ledger.jsonl` | `derived_from` data→judgement (by sha256 in the cycle), definition→judgement (TOML entry at `code_version` vs now), `supports` / `contradicts` | data hash, definition entry | definitions not present at `code_version` (moved histories) |
| Input bundles, provenance and source receipts (`path`/`sha256`/`git_blob`/`repository`/`revision`) | `derived_from` file→record, in the repository the item names | sha256 or blob against that repository's current tree; logical names by hash | paths the record does not place in any repository (installed packages, exports) |
| `vendor-consumers.json` `locked_ci` | `tested_by` copy→workflow | workflow sha256 | — |
| `ci_status` `parent-audit/1` (`--audit`) | `depends_on` PR→PR, CI state per head | current head only | runs not observed for that head |

Relations naming a repository outside the public, non-archived inventory are dropped and only counted
(`outside_inventory`, per record). Only identifiers, hashes, commits, counts and verdicts are copied; no log
text, environment description or secret from the records reaches the report, the page or `fleet.jsonld`.
Limits: 4000 relations per run (`dropped` counts the rest), 600 entries per record, sorted output.

## 4. Answers

```sh
python -S vendor_fleet_plan.py impact py_launch.cjs --checkouts ..                       # all answers, CLI
python -S vendor_fleet_plan.py impact Aoi:cycles/c001-chunichi/outputs/season.jsonl --checkouts .. --format json
python -S vendor_fleet_plan.py report --checkouts .. --audit site/dist/data.json          # + PR dependencies, CI per head
python -S vendor_fleet_plan.py query why "Aoi:cycles/c001-chunichi/outputs/ledger.jsonl#P1"   # published graph only
python -S vendor_fleet_plan.py query reverify PySaiyanWeBoo:web_ui.py
```

`impact` returns `rows` (unchanged fields: `node`, `depth`, `kind`, `via`; added: `group`, `basis`) and
`view`: **変更の影響先** (`affected`: repository, direct or indirect, relation groups), **判断の根拠**
(`basis`: record, method, basis, pin / blob / sha256, compare, state, registered), **再テストが必要な対象**
(`retest`: test or workflow, for which file, method), **再検証が必要な記録** (`recheck`: judgements, receipts,
goldens, records), **再テスト対応が未登録** (`unregistered`: reached files no test, workflow or `locked_ci`
names), **候補** (hypotheses, not walked). With checkouts, `impact` also reads the reached repositories' tests for
files no record links yet. The Pages dashboard shows the same per repository ("判断の根拠・再テスト") and links
`fleet.jsonld`; the MCP tool `fleet_query` (mcp-toolcall-lab) answers `why` and `reverify` from it.

Real data, 2026-11-09 (all 24 public checkouts at main, parent at this branch):

| Input | Answer |
| --- | --- |
| `report` | 2,325 relations: tested_by 346 · derived_from 1,415 · observed_in 451 · supports 55 · contradicts 44 · produced_by 8 · verified_by 6; 69 plan rows `content: match`, `commit: different` (a moved commit, same bytes); 7 duplicate corpus ids in Err-o-RoadRunner |
| `impact py_launch.cjs` | 14 repositories affected (11 direct), each with its lock, pin, blob and registration; 84 tests and workflows; 5 browser receipts as candidates only |
| `impact Aoi:…/outputs/season.jsonl` | 155 records to recheck (the c001 judgements whose `data_sha256` is this file), definitions `match` for all 114 current judgements |
| `impact PySaiyanWeBoo:web_ui.py` | 5 repositories, 71 tests/workflows, `Aoi:vendor/web_ui.py` unregistered |
| `impact Err-o-RoadRunner:triage.py` | no record names it; 14 tests and workflows found by reading the tree |

## 5. Where this applies (per repository)

| Repository | Existing records used | Result |
| --- | --- | --- |
| myon-bioinformatics | registry, child-heads, catalog, locks, workflow pins, audit snapshot, `docs/evidence` receipts | dependency basis + `registered`; nano-feature source receipts linked to the named repositories |
| Err-o-RoadRunner | JUnit corpus, goldens | runs→cases→goldens, FOUND/NOT FOUND/HINT kept apart, duplicate ids found |
| BrowserTestKit, Ironmate, PySaiyanWeBoo, TalkCompress, ascii_artist, Aoi | `docs/evidence/browser.json` | receipt layers; consumers of the kit without a receipt are `not_collected` |
| xprobe, yourself, gh_identity | locks; xprobe `docs/experiments/*.json` producer commit | tests per vendored copy; commit same/different. GitHub fetching stays in gh_identity: `ci_state` takes its `run_history` rows (run, attempt, head) or the audit snapshot's check rows |
| Aoi (QueRyu, BlueProbe, SakAnalytics, PythDRagoras, NagoyAction, DRAgoWing as subtrees) | ledgers, propositions, input bundles, evidence JSON | judgements ← data and definitions; verdict history; bundle pins by hash. The six children keep their own records; no extra format was needed |
| TalkCompress | browser receipt, `docs/*-replay.json`, results provenance, `tense_matrix.md` marker | commits recorded per result; generator link. Meaning/compression quality is not inferred from links |
| mcp-toolcall-lab | `catalog.generated.json`, generated mocks, provenance JSON | `produced_by` to the server/export modules; `fleet_query` gains `why` / `reverify` |
| flutter_navigation_basic, myon-bioinformatics.github.io | `.g.dart` markers, vendored web_ui | generator links, retest registration gaps listed |
| PySaiyanWeBoo, markdown, cli_args, nvd_nist_known_vulns, search_seq_including_spaces, ascii_artist | locks | tests per vendored copy; no domain records to add (no change in those repositories) |

A CVE lookup, a coordinate system or a rendering setting is not modelled: those repositories keep no record
of that kind yet, and an empty lookup must not read as "no vulnerability". Add an adapter here when a record
appears, not before.

### Observe one actual main workflow

`ci_status.py --heartbeat OWNER/REPO WORKFLOW_ID --head-sha FULL_SHA --event push
--trigger-facts '{"event_enabled":true,"filters_match":true,"automatic_event_delivered":true}'
--elapsed-seconds 180 --grace-seconds 120` is read-only. Use the **current numeric workflow ID**
and assert only independently verified facts. Omitted/non-Boolean facts are unknown.
OnTautoLogy evaluates whether the event, filters and delivery all require a run;
PythDRagoras compares the elapsed time with the declared grace; QueRyu acquires only
needed observations; gh_identity observes GitHub; fleet_records keeps evidence and
classifies it. For schedules and manual dispatch, pass `--run-id` only after independently tying
that ID to the actual occurrence. On an unchanged head, other run IDs and retries
are not evidence for this occurrence. Without the ID or observable matching run,
the CLI reports unverifiable; it does not prove a schedule was missed. If elapsed
time is unknown, an absent push run is not a confirmed gap.

For the automatic caller, `observe_scheduled_heartbeat()` (or the existing
`--heartbeat --event schedule --schedule-window JSON` entry) resolves an
independently established, non-overlapping occurrence automatically. The JSON
contains offset-aware `scheduled_at`, exclusive `window_end`,
`previous_window_end`, and `next_scheduled_at`. Adjacent bounds must be proven
from the actual schedule and a justified delivery-delay bound; the two-hour
grace alone is not such proof. The window must have closed. The existing
gh_identity workflow query searches all main SHAs to detect competing run IDs,
and passes the uniquely matched ID to the unchanged exact-head heartbeat
classifier. Missing, ambiguous, partial, unavailable, or wrong-head results
stay unverifiable. The bounded history may be incomplete for frequent
schedules. This API does not evaluate cron, establish its own trigger facts,
or prove a scheduled occurrence was missed. It is for automatic callers and
tests, not an operator procedure; full scheduled caller integration remains
tracked in #502.

When a verified follow-main push used GitHub's `GITHUB_TOKEN`, automatic push CI
is not expected: record `automatic_event_delivered: false` *only* after checking the
originating workflow/run/attempt and exact final commit/tree. A bot commit author
is not proof. A validated follow-main candidate is separate evidence and is not
classified as independent main CI success. No new scheduler, network client or
diagnosis path is added.


### Observe exact CI timing

`python -S ci_status.py --timing OWNER/REPO --head-sha FULL_SHA --event push --run-id RUN_ID --attempt ATTEMPT` reads the existing gh_identity run and paginated jobs observation. `fleet_records.ci_timing` returns `fleet-ci-timing/1`: separate job execution, created-to-start delay (not pure runner queue time), step durations, measured workload sum and complete first-job-to-last-job span. Skip rows are excluded from execution sums. No dependency critical path is inferred from display names or timing alone. Partial pages, mismatched SHA/attempt, running jobs and missing/reversed timestamps are never reported as complete. The job span is not the entire workflow lifecycle; parallel durations are not summed as wall clock. Older gh_identity vendor revisions leave step/creation times unknown until the reviewed provider update is installed.


### Review long-running work across supplied CI attempts

Save exact `ci_status.py --timing` outputs, then run locally:

```sh
python -S ci_status.py --parallel-review reports/*.json --min-seconds 60
```

This uses the existing parent public child-heads inventory (plus the parent),
not a fresh visibility query, and drops outside-inventory input identities
with a count. Supply only reviewed public, non-archived records. It ranks
measured jobs and measured steps separately, descending by duration, retaining
repository, head SHA, event, run, attempt, job/step IDs and conclusion.
Duplicate attempts, malformed or nonfinite durations and ambiguous IDs are
rejected. Running or missing measurements remain unknown; skipped rows are
not counted as work. Partial/unverifiable reports retain coverage; exit 2
indicates incomplete supplied observations. No new GitHub reads, background
monitor, log publication or scheduler. This is a local review result only.
The input reports must already be trusted; this command does not independently
reverify their origin or freshness. Completeness refers to supplied reports,
not the whole fleet. Long duration alone does not show independence,
critical-path contribution or achievable speedup. Review actual prerequisites,
resource limits, repeated work and serial/parallel equivalence before changes.


### Reuse timing in the existing operation view

For a positive exact attempt already returned by `gh_identity.workflow_run_discovery()`, pass that actual envelope to `ci_timing` with the existing complete jobs observation. This avoids a duplicate run API read. Partial discovery is explicitly recorded; it proves the matching observed row only, never complete fleet coverage. The existing exact-run input remains valid.

`ci_junit_timing_receipt(artifact, repository=..., head_sha=..., run_id=..., attempt=...)` reads the existing `timing.json` member returned by gh_identity.artifact_file. It checks member/digest, repository/SHA/run/collection-attempt, counts and completeness. It publishes only measured counts and seconds with original artifact identity, never case names, error paths or raw logs. The existing Err-o-RoadRunner `slow_cases` ranking is projected per report as `slow_case_seconds` (at most 20 measured values in original descending order), with `slow_case_timing_state` (`recorded`, `not_collected`, or `unverifiable`). Missing or invalid ranking evidence is null independently of valid aggregate counts/seconds; measured zero and an empty measured-case ranking remain distinct from missing evidence. The ordinal within that artifact/report is not a stable testcase ID across attempts. Producer attempt provenance is not inferred from the collection attempt. No additional XML aggregation or network client is introduced.

### Design target: execution history and self-adversarial CI

This section is an implementation/acceptance contract, not a claim that the
entire fleet already emits these observations. Extend the existing fleet
records and operation view; do not add another dashboard, registry, scheduler,
workflow per repository, or independent graph implementation.

**Objective:** one automatically triggered CI attempt should report as many
independent deficiencies as its available evidence permits, including gaps in
its own detectors. A failed prerequisite may block a dependent operation, but
must not hide independent checks or be recorded as their success. Do not
publish invalid outputs or bypass a safety gate to obtain more observations.

#### Planned graph, observed graph, and history

Keep the declared design and observations separate. The design comes from
reviewed workflow/pipeline definitions and explicit capability contracts, not
from inferring dependencies from a successful run or display names. Use the
existing fleet identifiers, basis/state/compare conventions and append-only
observations.

| Class | Identity / evidence |
| --- | --- |
| Capability | reviewed owner, canonical API or explicitly missing capability, acceptance contract |
| Workflow revision / expected job or step | repository identity, commit/tree, workflow path, declared job/step ID, matrix axes when applicable |
| Attempt / observed job or step | repository identity, head SHA, event, run ID, attempt, actual job ID and step number |
| Artifact / checkpoint | producer attempt, content digest, inputs and declared output identity; a cache hit alone is not verification |
| Probe / mutation | target revision, operator, seed and candidate identity, source and mutant digests, expected result, actual observation |
| Finding / resolution | explicit rule ID, evidence references, affected capability and owner, fix revision and later regression observation |

Represent expected dependency, responsibility, verification, production and
derivation relations separately; retain their asserting records. Use the
existing fleet impact edge direction (prerequisite to affected target); the
adapter to ONTO execution conformance must reverse that direction for the
explicit dependent-to-prerequisite predicate. Do not pass the entire fleet
relation graph as an execution DAG. The expected graph is scoped to the
actual event, conditions, matrix and reviewed revision. Preserve unresolved
mappings and ambiguous ordering as incomplete, not guessed. Concurrent
independent jobs may finish in either order; equal timestamps do not prove
an execution order. A rerun or a later SHA adds observations, never rewrites
the prior attempt or silently combines it with another.

#### One-attempt collection and terminal gate

1. Build the expected plan once from the reviewed declarations. Record
   required capabilities, probes, outputs and source identities.
2. Execute independent work and bounded negative probes in the existing CI.
   Preserve fail-fast only where execution cannot safely continue. Record
   blocked, skipped, cancelled, timed-out, missing and uncollected evidence
   distinctly; retain actual producer conclusions.
3. Collect already-produced native job observations, JUnit, receipts, and
   artifact identities even after a preceding failure where the runner allows
   it. Reuse the existing failure-identity / producer-failed handoff.
4. Check run identity, exact source/inputs/output digest, dependencies and
   verified restorations. Do not equate an expired artifact, absent receipt,
   missing page, no selected tests or failed setup with a clean result.
5. Aggregate *all available* findings once, then fail the existing final
   verification gate for required unsatisfied or incomplete obligations.
   Report implementation failure, detection gap (surviving fault), detector
   error, missing required capability, missing/ambiguous evidence, blocked
   work, and non-applicability separately. A gap is a candidate unless its
   acceptance contract and observation actually establish the missing
   behavior. A lost/cancelled runner can prevent collection; the next
   automatic observation must preserve the incomplete attempt.
6. Link findings to the existing fleet report / operation view, with
   drill-down from capability to expected step, actual attempt, probe and
   original evidence. Link later repair and regression evidence instead of
   deleting the finding. No green status may depend on suppressing a finding.

#### Adversarial checks against our own mechanisms

Use xprobe for mutation generation and receipt verification through
`python_ast_mutation_catalog`, `probe_reference_mutations` and
`verify_reference_mutation_receipt`. Use NagoyAction `reconcile_evidence_ids`
to compare the independently declared evidence IDs with observations, and
SakAnalytics `observed_proportion` for numeric proportions (zero observed
denominator yields null). The caller declares acceptance thresholds and
expected behavior; missing, duplicate, substituted, unexecuted and erroneous
observations cannot certify completeness. Keep historical records unchanged. In disposable, bounded
fixtures/checkouts with no publication, credentials or persistent state,
first verify the unchanged baseline and then inject:

| Injected condition | Required observable outcome |
| --- | --- |
| Removed/reversed dependency or unknown/duplicate step ID | design/observation mismatch; affected dependent work cannot be certified |
| Renamed/moved provider, retired import or alternate independent implementation | migration/coupling finding, or an explicitly supported independent arrangement |
| Wrong run/attempt/SHA, mismatched artifact digest or stale checkpoint | provenance/restoration rejected, no inherited success |
| Missing/empty/truncated JUnit or setup failure before report creation | incomplete or producer failure, never a pass |
| Disabled assertion, inverted detector predicate, swallowed exception, fabricated green result | independent known-positive control fails or mutation survives; record a detector gap/error |
| Normal fixture and equivalent/no-op mutation | no fabricated fault detection; equivalent/unselected/inconclusive cases separately counted |
| Several independent injected faults in one attempt | all selected conclusive findings retained, with separately identified blocked checks |
| Repair and replay of a previous surviving mutant | new detection evidence linked to original finding, original history unchanged |

Use independently specified positive and negative controls rather than letting
a mutated detector validate its own output. Test the collector/aggregator and
final gate too. Candidate coverage and conclusive detection rates must both
be shown; an incomplete mutation campaign cannot certify the whole required
scope. Preserve seed, bounds, unselected candidates and observation coverage.
Use small required suites on changed contracts, with broader coverage in
existing automatic scheduled workflows; do not create another manual lane.

#### Responsibility-first placement and first integration

- ONTO owns reusable graph structure and dependency conformance:
  [typed_graph.py at 9f867d6](https://github.com/myon-bioinformatics/ONTO/blob/9f867d692146c008012ca06365d6a18b735f7730/ontolib/typed_graph.py).
  Its existing `execution_conformance` accepts caller-verified completion
  observations and verified restoration IDs; it does not independently verify
  run identity, artifact bytes or cache contents. Extend generic behavior
  there only if an acceptance test demonstrates a missing generic operation.
- [xprobe at 2d947f2](https://github.com/myon-bioinformatics/xprobe/blob/2d947f2d5e0122a7b5592a1ac28dc452f2065ece/README.md)
  owns the fault catalog, mutation and source/plan-bound receipt verification,
  not numerical aggregation. Reuse the existing source-pin mechanism; do not
  implement new mutation logic here.
- [SakAnalytics at 2ba6c0e](https://github.com/myon-bioinformatics/SakAnalytics/blob/2ba6c0e643d671801143a78c8603268a97f7b28e/README.md)
  owns generic observed proportions, not detector policy or evidence validation.
- [NagoyAction at 8f69dbc](https://github.com/myon-bioinformatics/NagoyAction/blob/8f69dbcda08aeeac0a889d024389818f369168c8/README.md)
  owns general declarative orchestration and evidence ID reconciliation;
  native Actions owns matrices and needs. gh_identity owns GitHub observation reads; CaChereCyCle
  owns cache policy/verification within its actual supported contracts.
- Err-o-RoadRunner owns failure diagnosis and existing failure handoffs,
  not workflow execution or speculative repairs. BrowserTestKit / BlueProbe
  own their respective browser and structural checks.
- The parent owns fleet-specific vocabulary, receipt adapters, source pins,
  cross-repository aggregation and existing Pages publication. Integrate into
  `fleet_records.py`, `ci_status.py`, `vendor_fleet_plan.py` and existing
  operation view only as required; PSWB/DRAgoWing render, not diagnose.
  Actual domain contracts and raw observations stay with their producers.

First acceptance slice: one existing CI workflow, with two independent
branches and a dependent join; exact run/attempt evidence; a verified
restoration and a rejected one; multiple seeded faults; one deliberately
weakened detector; a final aggregate that retains every available finding.
Pin and register the needed ONTO/xprobe provider files via the existing
reviewed distribution mechanism before calling them from production.
Validate on Python 3.12 and 3.15, compare equivalent results, and exercise
real existing CI before expanding to the public non-archived fleet.
The existing parent vendor does not yet include `typed_graph.py` at the
reviewed snapshot; this design does not claim that integration is complete.
