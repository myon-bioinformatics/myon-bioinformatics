# Fleet records: identifiers, relations, basis and time (minimal spec)

`fleet_records.py` links the records the repositories already keep, so two questions get a direct answer:

- **What changed → where must it be updated, retested or rechecked** (変更の影響先 / 再テストが必要な対象 / 再検証が必要な記録)
- **What is a judgement based on** (判断の根拠)

It is owned by the parent (AGENTS.md: fleet tooling lives here only) and runs inside the existing entry point,
`vendor_fleet_plan.py` (`impact`, `report`, `graph --format jsonld`, `query why|reverify`). It reads records and
never rewrites them; it adds no database, no RDF/OWL store, no network beyond what `--fetch` already does, and no
LLM. Python 3.12+ standard library only (`tomllib`, `ast`, `json`, `hashlib`).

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

### Repository metabolism: four quadrants and nine regions

`vendor_fleet_plan.py report --metabolism-map FILE --sak-revision SHA` is an
explicit, local advisory analysis. It does not re-run workloads, infer runtime
calls from delivery, publish an issue, or change the normal Pages build.
Use a reviewed, successful SakAnalytics revision that exports
`paired_band_summary` (for example #149, `818b20d1549e276614eb9cce0cd59fa3facadd9f`).
The optional JSONL input has one window row followed by one repository row for
each member of the comparable cohort. For example, **synthetic only**:

```jsonl
{"kind":"window","schema":"fleet-metabolism-map/1","start":"2026-12-01","end":"2026-12-08","update_scope":"merged_prs","usage_scope":"same declared workload and complete ordinary frame-entry coverage","usage_cuts":[1,5],"update_cuts":[1,5]}
{"kind":"repository","repository":"ONTO","merged_prs":6,"merged_prs_evidence":"synthetic update receipt","function_entries":0,"function_entries_evidence":"synthetic trace receipt","eligible_opportunities":2,"eligible_opportunities_evidence":"synthetic applicability receipt"}
```

The window is UTC, start inclusive and end exclusive. Counts are nonnegative
integers; null or omitted is unobserved, including missing or partial
coverage. Known counts (including zero) require a reference. Before supplying
rows, the caller must reconcile authentic run/attempt/revision/artifact
evidence, deduplicate repeated observations, and ensure comparable workload,
coverage and time windows. This local adapter checks shape and active inventory
membership, not the authenticity of supplied references. It uses ordinary
Python frame entries only, not native calls, resumes or GitHub tool calls.
Merged PRs exclude direct pushes. The cohort is the explicitly supplied rows,
not the entire fleet; report the number outside it. Update and usage counts
cover the same period. The opportunity count is a separate applicability
measure, not a denominator for frame entries.

SakAnalytics computes the two independent bands and matrix; omitted cuts use
inclusive sample terciles of complete pairs with at least three observations.
Explicit cuts preserve a reference for comparisons. Equal boundaries and
ties stay in the middle. No artificial separation, imputation or loss
estimation. DRAgoWing consumes the existing series figure recipe (six guides,
dashed central axes; coincident guides collapse), and the report's Markdown
can use the existing rich figure fence. PythDRagoras evaluates the named
low-usage, zero-usage and applicability predicates. The parent assigns
NW/N/NE, W/C/E, SW/S/SE advisory policies. Missing axes remain unclassified.
Low or observed-zero use with positive eligible opportunities requests
investigation; missing applicability requests verification; zero eligible
opportunities does not request adoption. The review is not an automatic
deletion, issue, or CI-failure decision. A changed cohort/cuts can change a
relative region without any individual activity change, so use fixed cuts
and comparable evidence for transitions. Physical loss is not inferred from
these counts or their ratio; retain separately measured costs or explicit
FFSS what-if parameters.

#### Reuse existing CI observations without rerunning tests

`vendor_fleet_plan.py report --fetch --onto-reuse-run 48279818592 --reuse-python 3.15 --format json`
reads the existing ONTO resolver coverage artifact through locked gh_identity.
The result is a separate `metabolism.ci_observation` receipt, not an automatic
fleet-wide usage count or a new observation window. Select exactly one
Python matrix environment; 3.12 and 3.15 are separate parity executions,
not two independent utilization opportunities.

The collector requires a successful first-attempt push run, successful
test/upload steps, unique non-expired artifact, exact run/head/member
identity, advertised archive SHA-256 and receipt SHA-256. It verifies the
historical consumer lock, both source blobs and file digests at their
immutable revisions. The current ONTO receipt does not identify the
producer attempt independently, so rerun attempts are deliberately rejected.
Fetch the run identity again to reject an attempt change during collection.
A missing, expired or unverifiable receipt is unavailable, never zero.
No extra CI run, persistent file or automatic issue publication is required.

The verified example from ONTO #82 is run 48279818592, artifact 16272100251
(Python 3.15.2), with 672 ordinary function entries and 294 resumable entries.
The comparable 3.12.16 artifact 16269474929 has the same counts and must
not be added to it. This is scoped to the resolver test module/current
thread. Artifact retention expires on 2026-12-23 UTC; the example is a
historical receipt, not a permanent guarantee of availability. Complete
cohort/window reconciliation remains necessary before map classification.

For a closed UTC date interval, use `--onto-reuse-window 2026-12-09 2026-12-10 --reuse-python 3.15 --fetch` instead of `--onto-reuse-run`.
The existing gh_identity workflow discovery enumerates ONTO's main push runs
created in the half-open interval, with at most 32 runs and two pages.
Revalidate the same discovery after acquisition. A complete window with every
run verified supplies scoped totals; any missing, expired, failed or retried
receipt leaves the totals null and the window partial. An empty listing is
not an observed zero. Duplicate run/artifact identities, mismatched head or
scope, truncated discovery and a changing listing are rejected. Only one
Python environment is counted. Retain per-run evidence and the expected and
observed run counts in the same report (`metabolism.ci_window`); no separate
ledger or test execution. These are workload-specific CI counts, not total
repository use. Changed test workloads still need comparability review
before mapping to the nine regions. No automatic fleet-wide classification
or issue creation is performed from this restricted window.

#### Comparable regional history and activity

Pass the previous report using the existing `--previous` option and retain the
new report with `--out`. The local map keeps at most 32 adjacent, equal-duration
UTC windows, the cohort, scopes, fixed cuts, statistics-provider SHA and each
input digest. Original evidence remains in the caller's input records; no
additional persistent ledger is introduced. Replaying an identical window
does not count it twice. A gap, overlap, conflicting replay, different cohort,
provider revision, scope or cuts starts a new explicitly incomparable segment;
automatic terciles do not qualify for movement comparisons. The preceding
report remains the record of the earlier segment. Unknown endpoints never
become movements or zeros. The report lists changed, unchanged and unknown
latest transitions; the raw observations remain available for further review.

With `--ssis-revision SHA` (for example the verified SSIS #189 main
`11809057696c832154743783d4070a03cd2b2b31`), reuse `signal_energy`,
`rms_amplitude` and `magnitude_spectrum`. Ordinary frame-entry counts and
merged-PR counts form separate signals; both use the same complete, equally
spaced windows. A missing sample makes that axis unobserved, and fewer than
two windows are insufficient. Spectrum magnitudes are returned only for
power-of-two lengths of at least four, with bin k corresponding to k/N cycles
per window (divide by window_days for cycles per day). There is no padding,
interpolation, significance claim, or physical energy conversion.
The count-squared sum is a descriptive concentration measure, not joules,
calories, economic loss or proof of wasted development.

For a **hypothetical** decay experiment, the existing
`--reuse-scenario FILE --ffss-revision SHA` accepts an FFSS spec with finite
stock, a decay valve and an explicit loss sink, e.g. a tank called "available"
with volume 20, an empty "loss" tank, a valve from available to loss with
tau 10, dt 1 and t_end 10 (model units only). The FFSS engine owns integration
and its native conservation receipt. The scenario is kept separate from the
observed signal; neither the decay parameter nor loss stock is inferred from
region counts. The input and receipts are not automatically published.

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
| identifiers, relation vocabulary, basis / compare / state, impact and basis walks | parent: `fleet_records.py`, `vendor_fleet_plan.py` | read `fleet.jsonld`; MAKIMONO `fleet_query` passes through |
| generic key promotion and representative cycle detection | ONTO: `ontology.py`, `knowledgegraph.py` | pinned sources in `vendor/`; parent only calls them |
| proofs between rules (exclusive, implies), rule classes | PythDRagoras `bitwise_surrogate.py` | Aoi takes it by subtree |
| ledgers that shorten text, round trip, cost with the codebook | TalkCompress | the parent's compressed facts and `rule_graph`'s listing reuse the idea, not the code |
| GitHub reads (runs, attempts, heads) | gh_identity | `ci_state` takes its rows |
| a record's own format | the repository that writes it | the parent adds a reader in section 3, never a writer |

New graph logic goes to the owner of its row; a new row is added here before a second copy appears anywhere.

## 2. Relations

Every relation is an edge **from what is depended on (`source`) to what must be rechecked when it changes
(`target`)**. One breadth-first walk is the impact; the reverse walk is the basis. The dependency edges of the
fleet graph (`vendor`, `launcher`, `license`, `workflow-pin`, `subtree`, `heads`, `catalog`)
keep their meaning; the evidence relations are:

| Relation | Code | Reads as | Found by (method) | Applies to |
| --- | --- | --- | --- | --- |
| `tested_by` | `tb` | source is exercised by the test or workflow target | `ast-import` (observed), `workflow` (observed), `text-mention` (derived), `locked_ci` (registry) | vendored copies, generated files and their generators |
| `produced_by` | `pb` | target is generated by source (`prov:wasGeneratedBy`) | `generator-marker`: "Generated by X" in the first 5 lines; `*.generated.json` `source`/`generator` | Ironmate slides, TalkCompress tense matrix, flutter `.g.dart`, MAKIMONO mocks and catalog |
| `derived_from` | `df` | target was computed or recorded from source (`prov:wasDerivedFrom`) | `sha256`, `git-blob`, `sha256-index` (derived), `ledger`, `receipt`, `receipt-url` (derived), `junit-corpus` | ledgers, input bundles, provenance and source receipts, browser receipts, corpus goldens |
| `observed_in` | `oi` | target was captured from the run source | `junit-corpus` | Err-o-RoadRunner JUnit failure corpus |
| `verified_by` | `vb` | source is checked by the record target | `receipt` | browser evidence receipts (`btk-evidence-gif/*`) |
| `supports` / `contradicts` | `sp` / `cd` | source (a judgement) supports / contradicts target (the verdict) | `ledger` | proposition ledgers (Supported / Refuted; Inconclusive is `pending`, neither) |
| `depends_on` | `pd` | target waits for source to merge | `audit-snapshot` (`ci_status` stacked PRs) | `--audit data.json` |

Each relation carries `lock` (the record asserting it), `basis`, `method`, and when they apply `compare`,
`state`, `pin` (recorded commit), `sha256`, `observed_at`, `value` (verdict, classification, counts, history).
Dependency edges additionally carry `registered`: whether `vendor-consumers.jsonl` registers that copy.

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
- 自動更新後の `follow-main/1` 証跡については `tools/vendor_sync.py` の `follow_main_tree_matches(head_sha, tree_sha, receipt)` で既存のpush/検証済みtreeの同一性を照合できる。ただし元Artifact、run/attempt/job、成功した検査範囲との照合が別途必要であり、独立CI成功には置き換えない。新しい監視・記録形式や診断エンジンは作らない。
- Evidence graphs need not be DAGs: ONTO's `graph_algorithms.relation_cycles` reports cycles and the walk continues for the rest;
  `graphlib` orders only the update plan.

## 3. Record adapters (existing formats, recognised by content)

Candidates by format name conventions (`RECORD_PATTERNS`), then by content. Nothing is rewritten.

| Record | Relations | Checked | Stays unknown |
| --- | --- | --- | --- |
| `vendor.lock.json` | vendor/launcher/license (+ `registered`) | content by blob, commit by pin | compatibility (tests) |
| Generator markers, `*.generated.json` | `produced_by` | generator path exists (`generator-missing` otherwise) | whether the output is current (regenerate and diff) |
| `docs/evidence/*.json` `btk-evidence-gif/*` | `verified_by` image→receipt, `derived_from` page→receipt, encoder pin | five separate layers: exists · digest · format (GIF/PNG header) · operation (shots, summary) · commit | visual expectation (`not_collected`: no review record exists) |
| `tests/fixtures/corpus.jsonl` (XML rows only) | `observed_in` run→case, `derived_from` case→golden | JUnit keys, tree paths, and explicitly recorded classifications; local goldens provide separate FOUND / NOT FOUND / HINT counts | unknown attempt, classification, or content is not inferred; non-JUnit rows are counted separately |
| `cycles/*/outputs/ledger.jsonl` | `derived_from` data→judgement (by sha256 in the cycle), definition→judgement (TOML entry at `code_version` vs now), `supports` / `contradicts` | data hash, definition entry | definitions not present at `code_version` (moved histories) |
| Input bundles, provenance and source receipts (`path`/`sha256`/`git_blob`/`repository`/`revision`) | `derived_from` file→record, in the repository the item names | sha256 or blob against that repository's current tree; logical names by hash | paths the record does not place in any repository (installed packages, exports) |
| `vendor-consumers.jsonl` `locked_ci` | `tested_by` copy→workflow | workflow sha256 | — |
| `ci_status` `parent-audit/1` (`--audit`) | `depends_on` PR→PR, CI state per head | current head only | runs not observed for that head |

Relations naming a repository outside the public, non-archived inventory are dropped and only counted
(`outside_inventory`, per record). Only identifiers, hashes, commits, counts and verdicts are copied; no log
text, environment description or secret from the records reaches the report, the page or `fleet.jsonld`.
Limits: 4000 relations per run (`dropped` counts the rest), 600 entries per record, sorted output. Corpus coverage counts all XML rows before that cap and reports the remainder as `truncated`. Trees recorded before the single ledger was published still use their historical classification record; a present but unreadable ledger is not replaced by stale observations.

## 4. Answers

```sh
python -S tools/vendor_fleet_plan.py impact py_launch.cjs --checkouts ..                       # all answers, CLI
python -S tools/vendor_fleet_plan.py impact Aoi:cycles/c001-chunichi/outputs/season.jsonl --checkouts .. --format json
python -S tools/vendor_fleet_plan.py report --checkouts .. --audit site/dist/data.json          # + PR dependencies, CI per head
python -S tools/vendor_fleet_plan.py query why "Aoi:cycles/c001-chunichi/outputs/ledger.jsonl#P1"   # published graph only
python -S tools/vendor_fleet_plan.py query reverify PySaiyanWeBoo:web_ui.py
```

`impact` returns `rows` (unchanged fields: `node`, `depth`, `kind`, `via`; added: `group`, `basis`) and
`view`: **変更の影響先** (`affected`: repository, direct or indirect, relation groups), **判断の根拠**
(`basis`: record, method, basis, pin / blob / sha256, compare, state, registered), **再テストが必要な対象**
(`retest`: test or workflow, for which file, method), **再検証が必要な記録** (`recheck`: judgements, receipts,
goldens, records), **再テスト対応が未登録** (`unregistered`: reached files no test, workflow or `locked_ci`
names), **候補** (hypotheses, not walked). With checkouts, `impact` also reads the reached repositories' tests for
files no record links yet. The Pages dashboard shows the same per repository ("判断の根拠・再テスト") and links
`fleet.jsonld`; the MCP tool `fleet_query` (MAKIMONO) answers `why` and `reverify` from it.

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
| MAKIMONO | `catalog.generated.json`, generated mocks, provenance JSON | `produced_by` to the server/export modules; `fleet_query` gains `why` / `reverify` |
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
tests, not an operator procedure; its scheduled caller is the `missing-runs`
check of each repository's heartbeat below.

When a verified follow-main push used GitHub's `GITHUB_TOKEN`, automatic push CI
is not expected: record `automatic_event_delivered: false` *only* after checking the
originating workflow/run/attempt and exact final commit/tree. A bot commit author
is not proof. A validated follow-main candidate is separate evidence and is not
classified as independent main CI success. No new scheduler, network client or
diagnosis path is added.


### Each repository's scheduled heartbeat

Each repository calls [reusable-repo-heartbeat.yml](../.github/workflows/reusable-repo-heartbeat.yml)
from its own scheduled CI; the parent is not the centre (#502). `scripts/repo_heartbeat.py` reads,
through the vendored gh_identity, the repository's open PRs, open issues and workflows,
and evaluates the rows of `CONDITIONS`: `main-failures` (for each non-deleted workflow outside GitHub's `dynamic/` ones, the latest decisive
completed main run/attempt failed, timed out or failed to start), `stalled-prs` (non-draft open PRs not updated for
`stalled_pr_days`) and `issue-pileup` (at least `issue_pileup_threshold` open issues not updated
for `issue_stale_days`). Thresholds are the `DEFAULT_THRESHOLDS` constants; a caller overrides
them with the `thresholds` JSON input. A new condition adds one `CONDITIONS` row, its observe
function and its threshold key.

Run history uses `branch=main&status=completed&per_page=5` in API run order. A
cancelled run/attempt is not recovery: inspect earlier attempts of that run with
`gh_identity.run` before older runs, stopping at the first success or failure.
The original maximum of three run metadata reads per workflow is shared by list
pages and exact-attempt lookups. Exhausted cancellation-only history is
`cancelled_only`; incomplete windows, inconsistent identities or unrecognized
conclusions remain unverifiable, not healthy. A selected failure retains its run
and attempt URL and the intervening `cancelled_attempts` in the observation.

A failed main run is described with the `ci-failure-handoff/1` receipt already in its
`failure-identity-handoff` artifact (Err-o-RoadRunner's diagnosis, routed by
`reusable-junit-identity.yml`); the receipt must match repository, run ID and attempt.
A missing, mismatched or unreadable receipt is reported as such, never as a
diagnosis. Each workflow read is a few KB, so it stays far below gh_identity's per-operation
byte and time limits. Workflows whose runs cannot be read are listed in `unverified_workflows`
with their reason; if none failed, `main-failures` is then `unverifiable`
(`workflow_runs_unverified`), never `ok`, but that alone does not fail the job. `window`
counts the looked-up workflows. Each condition owns at most one open issue opened by `github-actions[bot]`, found by
its exact title and the `<!-- repo-heartbeat:CHECK -->` marker. Its keys (PR or issue numbers,
`workflow_id:run_id`) are recorded in a `repo-heartbeat-keys` marker. Retries and
intervening cancellations do not change the key.
Only keys in the issue body and in comments by `github-actions[bot]` count. A later run comments only
when a key appears that the issue and its comments have not announced, with a gh_identity comment
marker so that a retry cannot post twice. Normal and recovered states write nothing. At most
`max-writes` (1 to 5) creations and comments happen per run; the rest are `deferred_cap`. Pull
requests pass `write: false` and only plan. An unverifiable observation of PRs or issues, or a failed write, fails
the job, so the caller's failure-identity job routes it to Err-o-RoadRunner as a producer failure.
The `repo-heartbeat/1` JSON is uploaded as the `repo-heartbeat` artifact for the caller's
`transport-artifacts`.

`missing-runs` (#502) connects `observe_heartbeat()` / `observe_scheduled_heartbeat()` to this
scheduled caller, so no one runs the CLI. Only public, non-archived repositories are observed. It
resolves the latest main commit and tree, reads each listed workflow file at that commit and takes
its `push` filters and `schedule` crons from `ci_status.workflow_facts`. A push is delivered only
when some workflow has a push run on that head; its check suite's `before`/`after` give the pushed
diff for `paths`/`paths-ignore` (GitHub's pattern rules, ordered `!` negation). Without such a run,
as after a `GITHUB_TOKEN` (bot) push, delivery stays unverifiable and nothing is claimed missing.
Elapsed time runs from the earliest push run of the head. A schedule's occurrence is the latest one
whose grace has closed; the adjacent occurrences come from the crons (UTC, numeric fields, at most
32 days back), and overlapping windows, other or several candidate runs and another head stay
unverifiable. Grace is `push_grace_minutes` (60) and `schedule_grace_minutes` (120) in
`DEFAULT_THRESHOLDS`; a caller changes them with the `thresholds` input. `expected_run_missing`,
`required_verification_missing` (all attempts cancelled, skipped or neutral) and
`schedule_disabled_inactivity` (GitHub stopped the schedule) are anomalies with the key
`workflow_id:run_id`, the run being the push evidence or the schedule occurrence (0 if none).
Failed runs stay with `main-failures` and its Err-o-RoadRunner receipt. Every per-workflow
observation, the head, its push evidence and the grace are kept in the artifact; unverifiable
expectations are listed with their reason and never fail the job. A follow-main candidate is not
read here, so a bot-pushed head is not treated as independently verified.


### Observe CI time and estimated energy in heartbeat (opt-in)

Set `energy-workflow-id` to the ID of a main workflow producing the existing
NagoyAction `localci-budget` artifact; default 0 leaves existing heartbeat traffic unchanged.
`energy-event` defaults to push; schedule can be chosen explicitly, but a schedule
that skips the producer has missing evidence. The latest two completed runs of the
selected event are read in one five-row page, with at most two bounded artifact
reads; missing evidence, failed/cancelled runs or retries are not replaced by a
more convenient older baseline. Provenance includes exact repository/run/attempt,
head SHA, artifact ZIP/member hashes, workload and runner facts. Probe, tests,
dependency lock and runner observation provider must match, as must the runner
label, measured CPU count, CPU limit, image, Python, and shard plan. The CPU model
is not observed by this producer; these are estimates, not metered electricity.

The existing NagoyAction estimator and strict rise comparator are used independently
for child CPU-seconds and all-vCPU wall-seconds of the sampled intervals. Neither
includes preparation or measures the whole workflow. The result retains both
time totals and medians by worker count inside each accepted run, without blending
CPU and wall estimates. `ci_energy_rise_percent` (20 by default) is a reporting
threshold, not a rejection of faster execution: a CPU rise and a wall reduction
can coexist. Exact equality at the threshold is not anomalous. Missing or
incompatible evidence is unverifiable and quiet; an exceeded threshold files or
plans through the existing issue dedupe and cap using the workflow and two run IDs.
X-ray and retry-ledger observations need separately verified scopes before use.

### Observe exact CI timing

`python -S tools/ci_status.py --timing OWNER/REPO --head-sha FULL_SHA --event push --run-id RUN_ID --attempt ATTEMPT` reads the existing gh_identity run and paginated jobs observation. `fleet_records.ci_timing` returns `fleet-ci-timing/1`: separate job execution, created-to-start delay (not pure runner queue time), step durations, measured workload sum and complete first-job-to-last-job span. Skip rows are excluded from execution sums. No dependency critical path is inferred from display names or timing alone. Partial pages, mismatched SHA/attempt, running jobs and missing/reversed timestamps are never reported as complete. The job span is not the entire workflow lifecycle; parallel durations are not summed as wall clock. Older gh_identity vendor revisions leave step/creation times unknown until the reviewed provider update is installed.


### Review long-running work across supplied CI attempts

Save exact `ci_status.py --timing` outputs, then run locally:

```sh
python -S tools/ci_status.py --parallel-review reports/*.json --min-seconds 60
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


### Fleet parallel review — 2026-12-26

Public, non-archived fleet only (30/30). The latest successful main-push
`ci.yml` attempt available at collection was read for each repository;
all returned job rows agreed on the recorded head SHA and attempt number.
This is an observation of a successful historical attempt, not proof that
the current main head is green. The current primary workflow declarations
were reviewed separately; no timing is inferred from their display names.
`job_seconds` is the longest observed successful job's execution duration,
not queue time or a critical-path duration.

```toon
observations[30]{repository,head_sha,run_id,attempt,job_id,job_seconds,state}:
  Aoi,8b63671d5424f6baa4da0370ae89833545e562f7,51909350507,2,160493855401,140,review-only
  ascii_artist,6932dfe2a2365c92021374c323983f1ff43f66e3,51908248532,1,160487793978,70,review-only
  BlueProbe,0c8f9848d0a8bc034cc230ac390cc6f22b258642,51910362875,1,160494088908,48,review-only
  BrowserTestKit,7aa4fc5a550621263a35651796701ed4cdcb2f11,51906437124,1,160481549095,227,review-only
  CaChereCyCle,2949d8c99a2230386f49bed0099da6b781cf3fd4,51808467499,1,160167704488,38,review-only
  cli_args,92e76c7882f021bc30d2e34eacd19b2daf35717d,51810516183,1,160175641247,75,review-only
  DRAgoWing,7ce34f0df3b4eaa6e30950d5ea3c0b50dfda37f1,51911110264,1,160496443773,57,review-only
  Err-o-RoadRunner,adcc30789a2ba4a98f1d0ff7d4d604d7f733747f,51895830361,1,160448074531,157,merged
  FluidFullSpeedSimulation,9b9a412748a25eb17dd1ac23b22a3d7611067b54,51911134153,1,160496507426,77,review-only
  gh_identity,bb3a521a9cb51b7548ae94e12c60eaf8e95d9cca,51897031071,1,160451685291,64,review-only
  Ironmate,62d962c57501baa71777a6e06cac078ef1475395,51908137277,1,160486990751,89,review-only
  MAKIMONO,2f276b73e6e3f5bf9f9c2113f46cc055f4837304,51909254613,1,160490559104,212,merged
  markdown,e214b35c387486a455d3a05da00a1531349a6267,51907355337,1,160484700154,61,review-only
  myon-bioinformatics,a92c1d5fc1d832d0e3524698cc282a98187a84ef,51909212528,1,160490356694,107,review-only
  myon-bioinformatics.github.io,f320d45f399b1db0858a5ac5f660c7c4fbd2e66d,51909269054,1,160490868414,294,review-only
  NagoyAction,e3bec642cd25ecf64e65347369aee357a73a6cdc,51906462857,1,160482015792,81,review-only
  nvd_nist_known_vulns,c8a3df657375dc5b36b13ee5622b95b9e06ba706,51906442003,1,160482105787,36,review-only
  OneLaunchNumerousModules,82eec261583e00ca5393051879451c172e3fb9a2,51908265130,1,160487340411,89,review-only
  OnTautoLogy,b5cda49a52b1ab102a891e1e39b0c24a30a112b1,51908707120,1,160488795189,86,review-only
  ONTO,04ae56ae68a7645fe029ebc64bb038d3cf3c9e74,51908712630,1,160488751117,149,review-only
  PySaiyanWeBoo,1eef40dd3caf4f14d72bd2288b737fc82ffee712,51911346222,1,160497219153,59,review-only
  PythDRagoras,b078327961f266f2f7ca31946d62e7b2d2342749,51908269313,1,160487490963,55,review-only
  QueRyu,867716962b78f4a7945de604aa1ef9c46f63e503,51908261180,1,160487502958,46,review-only
  SakAnalytics,b7f9be0f455a0062e394f99dfc4e8f5b08cbec19,51908242569,1,160487388259,71,review-only
  SciSeqInfSuites,11d1bfa151f3b537014eebed0308ca2bf95d41f1,51899150570,1,160458269581,89,review-only
  TalkCompress,088846a27fdf7c910226dc2819b1ee415644da03,51911277569,1,160496969136,120,review-only
  TaxOntOy,361062865d5f2f48499a61d6e4929bc11165c236,51908695918,1,160488700261,48,review-only
  TopOntoLogy,75cdcda8d02ae53780998ca55e1887d6c4a70ea7,51908701217,1,160488716229,52,review-only
  xprobe,fb50ed7fc2988f21cf2b247d326ddeda15d3217a,51899447416,1,160459631707,79,review-only
  yourself,61d16890a617e50f183714a42a41658db2192a92,51812934320,1,160182002041,67,review-only
```

The first implementation wave is [MAKIMONO #438](https://github.com/myon-bioinformatics/MAKIMONO/pull/438)
(native ESM browser check as a disjoint matrix lane; required JUnit and browser
receipts preserved) and [Err-o-RoadRunner #287](https://github.com/myon-bioinformatics/Err-o-RoadRunner/pull/287)
(three bounded, isolated fixed-commit provider checkouts; deterministic
receipt order and acquisition failure regression; PR CI [51912008335](https://github.com/myon-bioinformatics/Err-o-RoadRunner/actions/runs/51912008335) succeeded before merge to `1e38de42180ec35ab5c04ef73a28795af80dff7a`). `review-only` means
observed, not exhausted or proven optimal. Existing Aoi, NagoyAction, BTK,
OLNM and parent parallel lanes are retained. Necessary artifact transfers,
scheduled exact-tree gates and serialized publication must not be removed.
Portfolio and ONTO have concurrent work and are next review candidates;
do not overwrite active branches. No new dependency or CI workflow.

Integration evidence, 2026-12-26 JST:

- MAKIMONO #438 passed [PR CI 51912427207](https://github.com/myon-bioinformatics/MAKIMONO/actions/runs/51912427207) and was merged as `d24fae4ecd9bb4787fdd22d2542c03495b686e65`. The 175 browser JUnit identities and outcomes matched the [prior main run](https://github.com/myon-bioinformatics/MAKIMONO/actions/runs/51909254613), with no overlap across the new 1 real, 8 native and 166 rest cases. The rest test step was 157 s on the prior push and 149 s on the PR. The new native step took 16 s. The real step was 106 s and 195 s respectively. The push/PR timings are reference observations. [Merged main CI](https://github.com/myon-bioinformatics/MAKIMONO/actions/runs/51914591496) and [JSONL archive portability](https://github.com/myon-bioinformatics/MAKIMONO/actions/runs/51914591300) are tracked at the merge SHA.
- Err-o-RoadRunner #287 passed [merged main CI 51912442618](https://github.com/myon-bioinformatics/Err-o-RoadRunner/actions/runs/51912442618). Against the single [prior push run](https://github.com/myon-bioinformatics/Err-o-RoadRunner/actions/runs/51895830361), failure-identity collector execution was 22 → 15 s, setup-identity collector execution 13 → 13 s and overall elapsed 349 → 238 s. This sample includes runner availability and other job changes.

Owner direction: lack of controlled attribution of the wall-time improvement
is not a reason to hold a structurally justified independent change.
Actual test coverage, output equivalence, source identity, negative cases,
required CI and evidence gates remain mandatory; unmeasured speedup, memory
and energy remain unmeasured. Follow the existing review and CI merge route.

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


## Role and proposition based CI

この節は2026-12-05の責務整理と受入契約である。全30リポジトリの既存能力を調べ、必要な正規提供元を選んで既存CIへ接続する。**全30リポジトリへの新方式の展開は完了していない。** APIの存在、ローカルの統合試験、hosted CIでの実行、全利用側への導入は別々の証跡で判断する。

### 概念と実装の境界

ファイルの個数を検査対象の同一性にしない。役割には明示した関数の集合を結びつけ、一つの関数も複数の役割を担える。関数の場所・配布SHAは実装を特定するための情報であり、役割そのものではない。

| 概念 | 宣言・照合する内容 | 正規の責務 |
| --- | --- | --- |
| Role / Implementation | 安定した役割IDと関数locatorの多対多対応 | ONTOの型付きグラフ。呼出側が対応を宣言する |
| Proposition | 一意な命題ID、関係する役割、必須か否か、非負の集計重み | ドメインが命題を定義し、PythDRagorasが観測値の比較条件を評価する |
| TestCase | 一意なケースID、検査する命題と条件、前提ケース、優先度の要因 | NagoyActionの既存依存処理と役割計画 |
| Attempt / Observation | 検証済みscope、計画SHA、ケースID、実行状態、観測値 | 実行元が記録し、gh_identity等の既存経路で来歴を検証する |
| Metric / View | 一意な命題の成否・未確定数・重み・単位付き密度、表示用グラフ | SakAnalyticsが計算し、DRAgoWing・PSWB等が表示する |

宣言された関数locatorは、実際にその関数が呼ばれた証拠ではない。実呼出の確認には既存の試験・観測・変異証跡が必要である。関数名やファイル名の変更で役割を自動的に新設せず、役割・命題の意味を変更するときは定義を更新する。
scopeやSHAの文字列一致だけでは出典を認証できない。呼出側が既存のsource・run・artifact照合で来歴を確認してから、役割reportへ渡す。

実行前提の `needs` と、`implemented_by`・`checks`・`constrains` 等の意味関係を分ける。NagoyActionの役割計画では `test -> prerequisite` が `needs` の向きである。既存fleetの `prerequisite -> affected target` と接続するときは、意味を確認したadapterが向きを変換する。意味グラフに循環があっても実行DAGの循環とは限らず、ONTOの `concept_view` / `concept_memberships` は表示用の投影として扱う。

### 受入命題

以下は受入命題の定義であり、文書に書いただけでは実行済み・証明済みにならない。各利用側は対象revisionと具体的なケースを結びつけ、正例・負例の観測を残す。

| 命題ID | 成立させる条件 | 反例・不足の扱い |
| --- | --- | --- |
| `canonical_owner` | 同じ汎用能力の正規提供元を一つに決め、利用側は検証済みの提供元を使う | 配布済みvendorを名前だけで独自重複と判断しない。別実装・旧経路は実利用側の移行後に削除する |
| `unique_obligation` | 集計単位は宣言された一意な命題IDである | 同じ命題を複数の役割・ケースから参照しても、全体の命題数を増やさない |
| `dependency_satisfied` | 各ケースの必要な前提が、完了または独立検証済み復元で満たされる | 前提の欠測・失敗・未検証復元では下流を検証済みにしない。前提IDが重複した場合は到達する下流も未検証に戻す |
| `unknown_preserved` | 欠測と明示的な失敗、skip、blocked、cancelled、timeoutを区別する | 未観測を0秒、0件の失敗、成功へ変換しない。不正値は不明値と区別して拒否する |
| `required_gate` | 必須命題がすべて成立し、必要な前提とID照合も有効である | 重み0の必須命題もゲート対象。必須命題が無い計画や未検証の必須命題は成功にしない |
| `same_definition_attempt` | 比較対象の計画・重み・命題定義と実行scopeが明示されている | 異なるattempt・SHA・計画の観測を一つの試験結果へ混ぜない。定義変更は履歴上の変更として残す |
| `lossless_evidence` | 圧縮前後の完全復元と出典・内容digestを検証できる | 圧縮量やtoken数だけでは証跡の正しさを認めない |
| `single_execution` | 一つの役割契約を検証したnative結果から証跡を得る | JUnit生成や件数増加を目的に同じ全テストを繰り返さない。異なる環境・契約・revisionの試験は条件を明記する |

PythDRagorasの `compare_condition(facts, condition)` は単一条件を `True`・`False`・`None` で返す。NagoyActionは、一つの命題に宣言された各条件を次のANDとして集約する。

- 満たされたケースで一つでも条件が偽なら、命題は偽である。
- 一つ以上の条件があり、すべてが検証済みの真なら、命題は真である。
- 偽と確定した条件がなく、条件が無い、観測が無い、依存照合が不成立、または真だけでは確定できない場合は未確定である。

失敗・未検証のケースに真の数値が残っていても、そのケースから命題の成立を認定しない。この処理は**宣言した観測条件の照合**であり、数学的定理の証明や、未試験の入力すべてに対する正しさの証明とは呼ばない。任意の論理式や推論を追加する必要が生じたら、PythDRagoras / OnTautoLogyの正規提供元を拡張する。

### 一度の観測と複数命題の評価（RFP）

同じ取得・解析・計算を命題ごとに繰り返す代わりに、観測を一度だけ行い、その結果から独立した複数の命題を評価する。共有できるかどうか自体も命題とする。

\[ R = I \land E \land D \land C \land S \]

| 条件 | 共有前に確認する証拠 | 共有しない例 |
| --- | --- | --- |
| I（入力） | 同じ実入力、内容digest、対象集合と順序 | 同名ファイルの内容変更、変異入力 |
| E（環境） | 同じ関連runtime・設定・権限・資源/分離条件 | Python版違い、別の権限、独立プロセス試験 |
| D（依存） | 同じ実行コード・固定SHA・依存と前提の成立 | 未統合提供元、異なるtree、前提欠落 |
| C（観測契約） | 同じ取得範囲・精度・出力・失敗契約、各命題に必要な事実が揃う | 部分観測、異なる精度、異なる失敗条件 |
| S（副作用と順序） | 状態・順序・鮮度・独立再現要件が共有を許す | 書き込み、外部状態変更、独立反復を要求する試験 |

R は全条件が検証済みの真のときだけ真とする。偽があれば偽、それ以外の欠測・未検証は未確定とする。偽・未確定では元の必要な観測を個別に行うか、取得不能なら未検証とする。値の偶然の一致や名前・SHA文字列の一致だけを共有の証明としない。共有は必要な独立反復を省かず、負例、変異入力、異なる環境、異なるproducer attemptを同じ観測に混ぜない。観測失敗は成功した空集合に変えない。

同一の検証済み観測IDに複数の命題IDを結びつけ、各命題の真・偽・未確定、反例、出典、必須ゲートを別々に残す。共有結果は読み取り専用または必要に応じ独立したコピーとして渡す。意味関係と実行依存を分け、必要な前提が未完了なら観測の準備ができたとは扱わない。collection attempt と producer attempt を混同しない。

既存の責務を使う。ONTO/TaxOntOy は概念と分類、TopOntoLogy は依存構造の観測、PythDRagoras は個別比較、OnTautoLogy は必要な論理評価、NagoyAction は実行順序と条件の照合、gh_identity/yourself は出典と環境、QueRyu/CCCC は必要時のみ検証済み取得・保管、xprobe は変異と負例、SakAnalytics は評価指標、Err-o-RoadRunner は失敗証跡、DRAgoWing は表示。すべてを一つの依存鎖にしない。単一プロセスの単純な共有なら既存fixtureや標準ライブラリを使い、新しい永続キャッシュを作らない。

受入検査は、共有前後の全命題結果・反例・失敗/欠測・必須ゲートの同値性と実際の観測呼出回数、各条件を崩した負例を含む。観測回数、命題数、テスト数、同条件の時間/メモリ、自前コード純減を別々に記録する。回数の削減をそのまま時間の短縮と呼ばない。既存の自動CIで確認し、未検証の実装や配布を成功としない。

### 優先度の区間とクリティカルパス

時間だけで検査の重みを決めない。候補となる要因には、影響する役割・命題の範囲、前提の集中、関係の強さ、変更範囲、変異検出の不足、観測の不足、実測された時間・資源費用がある。因果関係・依存強度・時間上のクリティカルパスは別の量であり、次数や関数参照数だけから同一視しない。

呼出側が要因 `j` の非負係数 `a_j` と、ケース `t` の正規化済み観測 `x_tj` を宣言する。観測値の範囲は `[0, 1]`、未観測は `None` とする。既知の要因集合を `K_t`、未知の集合を `U_t` とすると、優先度の下限・上限は次の通りである。

$$
L_t = \sum_{j \in K_t} a_j x_{tj}, \qquad
H_t = L_t + \sum_{j \in U_t} a_j
$$

これは未知の値も宣言した範囲内にあるという前提での**優先度区間**であり、所要時間の推定区間や統計的信頼区間ではない。未知を既知の0として保存しない。単位・正規化方法・係数の根拠は呼出側が記録し、欠測の多さだけで改善を装わない。

`role_test_plan` は既存の `dependency_batches` によるready layerの中で、必須の前提を含むケースを先に、次に `H_t` 降順・`L_t` 降順・ID順で並べる。すべてのケースを残し、前提を越えて並べ替えない。**このAPIは実行・並列化・テスト省略を行わない。** 必須集合は命題の必須宣言と前提の閉包から決まり、集計重みや優先係数が0でも消えない。

時間上のクリティカルパスを要因に入れる場合、実際の実行DAG・attempt・時間の意味を確認した外部観測を渡す。NagoyActionの役割計画は、意味グラフやこの優先度区間からクリティカルパスを計算したとは主張しない。実行順・並列数・資源制約の判断は既存のネイティブCI / 実行制御に残す。

### 成功率、被覆率、密度の母数

宣言された一意な命題の集合を `P`、そのうち真偽が確定した集合を `C`、真になった集合を `S` とする。`N = |P|`、`n = |C|`、`k = |S|` である。

$$
\text{conditional success} = \frac{k}{n}, \qquad
\text{observation coverage} = \frac{n}{N}
$$

前者は**確定した命題の中の成功率**、後者は**宣言した全命題に対する観測被覆率**である。成功率だけを見せない。分子・分母・全体数・未確定数 `N - n` を一緒に保存する。分母が0なら値は `None` であり、0%や100%に置き換えない。テスト選択後の観測集合へ全体の母数を縮めない。

宣言した非負の命題重みを `w_p` とすると、加重版は次の通りである。

$$
\text{weighted success} =
\frac{\sum_{p \in S} w_p}{\sum_{p \in C} w_p}, \qquad
\text{weight coverage} =
\frac{\sum_{p \in C} w_p}{\sum_{p \in P} w_p}
$$

SakAnalyticsの `weighted_observed_proportion` は件数と重みを別々に返す。重み0の命題も件数に残り、未確定質量は未知の各重みから直接加算する。加重率は浮動小数点演算であり、正確な整数件数の代わりにはしない。重みは集計の政策であり、必須命題の合否を免除しない。

密度は明示した計数 `K` と観測量 `E` について `D = K / E` と定義する。SakAnalyticsの `observed_density` は密度が1を超えることを許し、`E=None` と `E=0` を別の理由付き未定義値にする。現在の役割reportは `unique_propositions/declared_role` を単位とし、予定命題密度と成立命題密度を分ける。一つの命題が複数の役割を制約していても、全体の分子では一度だけ数える。時間当たり・token当たり等へ変える場合は、単位・対象・観測期間を改めて宣言する。

ケース件数、subtest件数、命題件数、実行回数は別の母数である。ONTOの今回のローカル検証（Python 3.12.16）では、pytest 9.1.1が **119個の一意な `<testcase>` と627個のsubtest** を報告し、XMLの `testsuite tests` 属性は746だった。同じ数を別名で合算しない。再試行も別attemptとして保管してから比較する。`role_test_report.status_counts` は `observed_rows_before_id_reconciliation` であり、重複を含み得る診断件数である。命題の成功率はID照合後の一意な集合から計算する。

### ログ圧縮と表示の評価

TalkCompressが担当するのは可逆な記録・伝送と費用測定であり、圧縮率からテストの正しさや結びつきの強さを推測しない。次の量を同じ条件で別々に測る。

| 量 | 測る対象と条件 |
| --- | --- |
| UTF-8 bytes | 元ログと、実際に渡す直列化済みpacket全体のバイト列 |
| 全封筒の費用 | payloadに加え、文法・辞書・コードブック・manifest・digest・escape等を含む実際の伝送全体 |
| 実token数 | tokenizer名・版・encodingを固定して実際の入力文字列をencodeした個数。未導入なら `None` |
| 完全復元 | 復元した元バイト列とdigestの一致。復元不能や欠落を件数減少として扱わない |
| 時間・資源 | 同じ入力と実行条件で測ったencode/decode/観測の時間・メモリ。byte削減とは別の観測 |

共有文法を複数記録へ配賦する場合は、その文法を相手が検証済みで保持していること、対象件数、初回配布費用を記録する。初回費用を消したpayloadだけの比較を全費用と呼ばない。byte数の削減、token数の削減、CI所要時間の短縮は相互に推論しない。

DRAgoWingの `graph_figure` / `series_figure` / `matrix_figure` 等へ、判定済みの数値・関係種別・単位・出典・未知状態を渡す。PSWBは既存画面に組み立てる。色や線幅の見た目を関係強度の根拠にせず、模式例を実測の傾向として表示しない。新しい公開ページや描画エンジンは必要条件ではない。

### 30リポジトリの役割と適用条件

以下は2026-12-05の実ファイル監査を基に、実装更新時に該当する確認SHAを更新する能力・責務表であり、別の配布registryではない。実際の採用SHA・配布経路・来歴は既存のvendor/subtree契約で管理する。各リポジトリの AGENTS.md の 🎯 節（親の `AGENTS.md` と `templates/agents/<Repo>.md`）は、この行をそのリポジトリの作業者向けに書き下したもので、子は自分の分を固定して受け取る。全30リポジトリが役割CIへ接続済みとは数えない。すべてのjobに30個をimportさせず、対象の役割で必要な提供元を選ぶ。未選択は適用外の理由、選択したのに取得・実行・検証できない能力は未検証または失敗として残す。

| リポジトリ・確認ソース | 既存API/経路 | CI構想での責務 | 必須になる条件 |
| --- | --- | --- | --- |
| [ONTO @ 9f867d6](https://github.com/myon-bioinformatics/ONTO/blob/9f867d692146c008012ca06365d6a18b735f7730/ontolib/typed_graph.py) | Graph / execution_conformance | 役割・工程・前提・証跡の型と照合 | 複数工程の実行計画、欠落・重複・復元証跡を照合するとき |
| [TaxOntOy @ 230310c](https://github.com/myon-bioinformatics/TaxOntOy/blob/230310c5fb5af9654ad3610fd93b7eb255c79b28/taxontoy.py) | validate_document / cover_waves / property_violations | 役割語彙・分類・関係のdomain/range | 分類や未分類・除外の根拠を監査するとき |
| [TopOntoLogy @ 123a5df](https://github.com/myon-bioinformatics/TopOntoLogy/blob/123a5dfc54874325bace952bf0f634517136f063/topontology.py) | summarize / series_report / impact_report | 構造の推移、深さ、到達影響範囲 | 構造変更と影響先を選ぶとき。次数だけで実行時間を断定しない |
| [OnTautoLogy @ 0a0cac8](https://github.com/myon-bioinformatics/OnTautoLogy/blob/0a0cac8fd2d022c1c5487e092d166aab8e3abaf3/ontautology.py) | check / reach / why / order / evaluate_facts / entailment | 根拠の段階と論理関係、部分観測の推論 | 仮説・導出・観測・証明を分け、関係を横断して説明するとき |
| [PythDRagoras @ 97ecc8f](https://github.com/myon-bioinformatics/PythDRagoras/blob/97ecc8fed11dd89bdd64e2073c6aae93509b4010/pythlib/conditions.py) | compare_condition | 命題の比較条件、欠測を残す三値判定 | 観測値を明示した受入命題に照合するとき。season固有Polars処理は汎用CIに導入しない |
| [SakAnalytics @ 6d2a497](https://github.com/myon-bioinformatics/SakAnalytics/blob/6d2a4975cc087eb332a22e0574c2618cc1520387/sakanalytics.py) | observed_proportion / weighted_observed_proportion / observed_density / describe | 成功率、未観測数、時間等の統計 | 同一母集団を集計するとき。重みや合否の政策は呼出側が宣言 |
| [NagoyAction @ 1c44ca2](https://github.com/myon-bioinformatics/NagoyAction/blob/1c44ca26d6226825bb5d5da633d08818b9c11151/nagoyaction.py) | 既存pipeline/localci / actionlint --rfp | 実行順・依存・停止境界・宣言型CI | CIの役割計画を組み立てて実行・評価するとき |
| [xprobe @ 8ce48e0](https://github.com/myon-bioinformatics/xprobe/blob/8ce48e0bc651fa0e877150f061ed6f05e1264f3a/xprobe.py) | probe_reference_mutations / verify_reference_mutation_receipt / pytest_receipt | 意図した欠陥・名前変更の試験と生の観測 | 契約/削除/配置変更の反例を試すとき。検出率の計算はSakAnalytics、値を出さない設定・環境の検出はnvd_nist_known_vulns |
| [Err-o-RoadRunner @ d63aea0](https://github.com/myon-bioinformatics/Err-o-RoadRunner/blob/d63aea073afbb39b17055ffc12072f05906de7e4/errlib/triage.py) | triage / artifact digest / junit_timing | 失敗の診断と申し送り、JUnit時間の観測 | 実行失敗または解釈不能な証跡があるとき。失敗時receipt不在を成功にしない |
| [yourself @ 39753c3](https://github.com/myon-bioinformatics/yourself/blob/39753c368e7194080b6794200187797d07d2731f/yourself.py) | runtime_facts / resource_facts / session_facts / runner_fingerprint | そのattemptの環境・資源の観測 | 実行条件や比較可能性を記録するとき |
| [cli_args @ 40cd9a3](https://github.com/myon-bioinformatics/cli_args/blob/40cd9a35391283228592c7a670e6cc558266e4f6/cli_args.py) | Command / run_command / run_cli | 構造化argvと子プロセスの結果保持 | 外部CLIを実行するとき。終了値・timeout・出力を上書きしない |
| [gh_identity @ 9dd25cb](https://github.com/myon-bioinformatics/gh_identity/blob/9dd25cb21f8708b92479d3deb7908f8d654b153c/gh_identity.py) | source_identity / checks_for_sha / run / jobs / job_log / artifacts | GitHubのSHA・run・attempt・job・artifactの同定 | GitHubから実行履歴や成果物を読むとき |
| [QueRyu @ f7d4f99](https://github.com/myon-bioinformatics/QueRyu/blob/f7d4f99af6ec97b87239950271dc7e994ec895e7/queryu.py) | Cache / acquire_required / fetch_many / verify_cache / export_bundle | 必要入力の取得・来歴・キャッシュ照合 | ネットワーク取得や保存済み観測の再利用が必要なとき |
| [CaChereCyCle @ 3683c4b](https://github.com/myon-bioinformatics/CaChereCyCle/blob/3683c4bfea78ed476352f073bb80329744a6aebd/cacherecycle.py) | verify_stream / BinaryCache / inflate_verified / archive_write | バイト完全性・検証付き保管・アーカイブ | キャッシュ復元や成果物の保管/配布時 |
| [TalkCompress @ 146d04d](https://github.com/myon-bioinformatics/TalkCompress/blob/146d04d86066740ce62e507d5edfb082ee382249/talkcompress.py) | make_update / apply_update / replay_updates / pack_json / measure_snapshot_matrix | 順序付き履歴と自己完結JSONの可逆伝送、実トークン計測 | 全封筒込みの費用を測り、復元を照合できるとき |
| [DRAgoWing @ 3d1a3d2](https://github.com/myon-bioinformatics/DRAgoWing/blob/3d1a3d2751c438909882e7e46e5f40ff7fe5b4d3/dragowing.py) | graph_figure / graph_lane_positions / series_figure / matrix_figure / bar_figure / spatial_figure | 役割グラフ・実行経路・傾向・空間座標の可視化、軸・凡例・注釈 | 解釈済みのグラフ/数値を見せるとき。関係強度やcritical判定・物理計算は入力。固定図形／時系列の移動観測を共通座標へ載せる方針は[専用AGENTS](../templates/agents/DRAgoWing.md)に記載（動的3Dの実装状況とは区別） |
| [ascii_artist @ ae580cd](https://github.com/myon-bioinformatics/ascii_artist/blob/ae580cd3fe9cf80ea90510e8d1afe5ef5a64f4ea/ascii_artist.py) | Diagram / figure_template / make_figure / figure_html、TOON `ui-mock`（2026-12-31時点で129例、`chart`/`formula`/`code`/`flow`/`box` 部品と表の `foot`/`tones`） | 構造の表現と厳格な図仕様（数値行列集計はSakAnalytics、DAG構造集計はONTO） | 模式図・チェックリスト・数直線等を既存の図契約で示すとき、画面モックをTOONで描くとき |
| [markdown @ 4ba84a3](https://github.com/myon-bioinformatics/markdown/blob/4ba84a33c442e31fa83fd218aae9bf1a0920700a/markdown.py) | markdown_to_html / extract_code_blocks / table | 説明文・命題・証跡リンクの文書化 | 既存Markdown/レポートを表示・変換するとき。判定エンジンにしない |
| [PySaiyanWeBoo @ d3d0911](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/d3d0911a850280198034724a4b0271e524e7b5af/pysaiyanweboo.py) | render_document / page_document / repository_diagnostics_page / guide_site | 表示するページ・共通UIの組立 | 既存画面へ診断や指標を表示するとき。新規公開ページは必須でない |
| [BlueProbe @ 237baf2](https://github.com/myon-bioinformatics/BlueProbe/blob/237baf2b4d17e051baf16bc31713b34a8478bebb/blueprobe.py) | HtmlTree.css / classify_document / inspect_snapshots / assets.observe | 生成HTMLと保存済みDOMの観測 | HTML/URL/静的構造を受入検証するとき |
| [BrowserTestKit @ 19649d9](https://github.com/myon-bioinformatics/BrowserTestKit/blob/19649d9e37013c3a299bc6c754928e1cbfc0ba3a/README.md) | btklib.evidence_gif / btk.py observe, check-capture-evidence | 実ブラウザ・幾何・相互作用と画像証跡 | JS/CSS/重なり/はみ出しを確かめるとき。静的HTMLのみでブラウザ成功にしない |
| [OneLaunchNumerousModules @ e088fd2](https://github.com/myon-bioinformatics/OneLaunchNumerousModules/blob/e088fd24a2cd2866f7dd7bb6c5a19195e559080e/olnm.py) | tools / show / run / doctor | 既存の道具を発見して起動 | 利用者やCI入口に適合する1コマンドが既にあるとき。必須ランナー化しない |
| [Aoi @ ae816d0](https://github.com/myon-bioinformatics/Aoi/blob/ae816d063b24d1fd24464082916eac2ccb9a8e4a/aoi.py) | environment / command / launch | 兄弟機能を使う実利用経路と研究統合 | 複数提供元の組合せ・移設・環境経路を統合回帰するとき |
| [myon-bioinformatics @ dd5350d](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/dd5350d36668dcda79c7c73d549852a338dc19c7/fleet_records.py) | collect / ci_timing / ci_state、vendor_fleet_plan.py query | 30repoの対象・所有者・source pin・履歴の統治 | 横断方針と既存registryの検証/配布時。汎用集計器/runnerを親に再実装しない |
| [myon-bioinformatics.github.io @ f5108f5](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/blob/f5108f50da05f8af5fd5d17072a9c4b25613afb6/scripts/project_pages.py) | render / operations_panel / record_flow、front_page.py document | 公開された統合UIと利用者目線の受入 | 公開物のSHA照合、画面・Worker・複数部品の統合が対象のとき |
| [Ironmate @ 0802279](https://github.com/myon-bioinformatics/Ironmate/blob/0802279b09fde22ef584895f16b8316d8c886d4c/ironmate.py) | xml / inspect / layout / xlsx の正規CLI、[parse_json / iter_jsonl](https://github.com/myon-bioinformatics/Ironmate/blob/0802279b09fde22ef584895f16b8316d8c886d4c/ironlib/json_structure.py) | XML全般の構造解析・観測・変換・編集・比較、OOXMLの参照解決と実構造・識別子・編集可能性の受入、JSON・JSONLの構文と数値の検証 | XML・Officeの構造を扱う場合や、JSONの重複キー・非有限数・不正な文字、JSONLのエラー行番号を共通に扱う場合。文書や計算の意味、容量、空行の扱いは利用側が決める |
| [MAKIMONO @ 13b2c5c](https://github.com/myon-bioinformatics/MAKIMONO/blob/13b2c5c666662323bbff32281c25448064ba3f0a/src/mcp_toolcall_lab/catalog.py) | dispatch_tool / shared tool catalog | 道具呼出プロトコル・空結果とエラーの受入 | MCPの引数・返却契約や通信経路が対象のとき。offline mockと実HTTPを区別 |
| [nvd_nist_known_vulns @ c8a3df6](https://github.com/myon-bioinformatics/nvd_nist_known_vulns/blob/c8a3df657375dc5b36b13ee5622b95b9e06ba706/nvd_nist_known_vulns.py) | format_cve_data / fetch_cves / parse_jsonl / read_jsonl、CPE/CVSS API、inspect_text / scan_config / inspect_environment（CLI: --scan-config / --env-report） | CVEに結び付く公的な既知問題・対象製品・更新時点・対処参照の知識取得と再利用、CVSS計算。値を出さない設定・環境の観測（xprobeから移管） | 製品・依存の既知問題や対処を判断するとき。references/configurationsを要約・CLI・JSONL readerまで保持し、CVE0件・取得失敗・未評価を区別する。設定を値なしで観測するとき（走査はxprobeのsearch_filesを渡す） |
| [SciSeqInfSuites @ add2fef](https://github.com/myon-bioinformatics/SciSeqInfSuites/blob/add2fef33a971262c4befc5b6f6ef4ea5352666f/seqlib/vacuum_reference.py) | isolated_pair_reference、vacuum_model.vacuum_evaluate、structure_tools.parse_structure | 科学計算の独立解析値・構造/数値の受入 | 科学系提供機能が影響するとき。CIの一般的critical pathを分子モデルから推定しない |
| [FluidFullSpeedSimulation @ 74d6dcb](https://github.com/myon-bioinformatics/FluidFullSpeedSimulation/blob/74d6dcbee11cfbbb8d64df2e030874ddda2d648c/fluidfullspeedsimulation.py) | run_experiment / verify_all | 保存則・遅延・離散化の科学的受入 | FFSS利用側や数値実験が影響するとき。流れの模式図とCI実測を区別 |

### NVDによる既知問題・対処情報の再利用

NVDの役割には、公的に整理済みのソフトウェアの既知問題を取得し、対象製品・版・影響条件と、ベンダーの修正や回避策への参照を再利用することを含める。同じ問題について毎回独自調査を始める負担を減らし、利用側は自分の構成への適用条件と必要な確認に集中する。[NISTの説明](https://nvd.nist.gov/general)では、NVDは公開CVEにCVSS・CWE・CPE等を付加するデータ源であり、脆弱性試験そのものは行わない。[参照情報](https://nvd.nist.gov/vuln/Vulnerability-Detail-Pages)には `Vendor Advisory` や `Patch` 等の分類がある。対処内容・修正版の根拠はリンク先のベンダー告知等までたどる。

この役割をCIへ接続するときの受入命題は、次のように定義する。欠けた根拠は未確定として残す。

- **出典を追跡できる**: CVE ID、取得元、対象製品・版、元の参照URLを取得結果から追跡できる。
- **更新時点を説明できる**: CVEの `published` / `lastModified` と取得時刻を区別し、どの時点の知識を使ったか示せる。[CVE APIと変更履歴API](https://nvd.nist.gov/developers/vulnerabilities)の更新情報はCVE記録のものであり、一般の最新製品リリースを表すとは限らない。
- **適用条件を確認できる**: 自分の製品・版・構成と影響条件の照合根拠を保持する。製品名の類似やCPE文字列の構文検査だけでは成立しない。
- **対処候補に根拠がある**: 修正・更新・回避策を示す一次資料と、その適用条件を保持する。候補の存在と実際の適用成功は別の命題にする。

`api_call` / `iter_cve_pages` のraw応答に含まれる `references`（URL・source・tags）と `configurations` は、`format_cve_data` → `fetch_cves` → CLIの `nvd-cve-summary/2` → `parse_jsonl` / `read_jsonl` まで保持する。元のフィールドが欠けていれば要約にも追加せず、明示された `[]` はそのまま残す。正規化とJSONL readerは、明示的な `null` や保持対象の構造・型の不正を `ValueError` として拒否する。正規化では両フィールドをdeepcopyし、参照の順序・拡張情報、configurationsのAND/OR・否定・CPE条件・版の境界を保ち、元データと変更可能な入れ子を共有しない。

summaryは `/2` のみを受け入れ、`kind` の省略補完と未知のkindを無視する処理を撤去した。`parse_jsonl` と直接の `select_cpe_records` 呼出は同じrecord検証を使い、CPEを選択する前に全入力のschema・kind・query・ID・件数・保持メタデータを確認する。旧schema、不正な行、booleanやfloatの件数は `ValueError` になる。有効なfiltered行はunfilteredの測定に含めず、完了証跡の欠落・件数不一致は `not_measured`、正規の0件完了だけが測定済み0件になる。

欠けた応答配列や不正なCVE行・IDを黙って捨てて0件へ変換しない。CLIでは取得失敗を終了値1で返し、そのCPEの完了証跡を出さず、atomicな `--output` は既存ファイルを保持する。

`query_complete` は指定queryの取得完了と件数の証跡であり、参照先の内容、対処の成功、製品への適用性を保証しない。`select_cpe_records` は完了証跡を確認してID・件数を集計する既存APIであり、詳細はreaderが返すCVEレコードで読む。`parse_cpe_name` も構文・属性の解析までで、適用性の照合は行わない。NVDへの掲載をソフトウェア品質の格付けや推奨と解釈せず、一般のリリース情報はその製品の公式リリース資料から取得する。

現行の[consumer registry](../vendor-consumers.jsonl)にNVDの外部runtime consumerは登録されていない。[catalog](../vendor-catalog.toon)の旧Ironmate利用は `no_runtime_consumer` として除外され、[Ironmateのテスト](https://github.com/myon-bioinformatics/Ironmate/blob/d5a9250cc6350fce9af8dcae598eba8725318fd5/tests/test_tooling.py)もNVDのvendor・旧fixtureの撤去を確認する。今回の受入範囲は正規提供元のAPI・CLI・JSONL readerまでで、別repoへの導入済みとは数えない。実consumerが採用する際に、その利用経路と既存の配布・来歴契約で回帰確認する。

NVDのCIは、Linuxの2環境とWindows/macOSの3環境で重複していたunittest実行を撤去し、各環境のpytestを1回にした。標準ライブラリだけで実CLIが動く命題は、既存の `CliProcessTests` が一時ディレクトリから `python -S` を起動して検証する。親の [`fleet_check.python_floor` @ e997e71](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/e997e717976cd19a3a97957ad809617a04057a78/fleet_check.py) もrunner名の固定を撤去し、project/lock/matrixの版整合性と失敗を隠さない契約に責任を限定した。NVDはその正規ソースを既存vendor経路で採用している。vendor検証が成功していれば独立したGHI検査の失敗後もnative pytestを実行し、元の失敗とJUnitを既存collectorへ渡す。未検証vendor・キャンセルでは実行しない。実行回数の削減から未測定の速度倍率を主張しない。

### 実装状況と次の展開

- SakAnalyticsの [`weighted_observed_proportion` / `observed_density` はmain `6d2a497`](https://github.com/myon-bioinformatics/SakAnalytics/blob/6d2a4975cc087eb332a22e0574c2618cc1520387/sakanalytics.py) にある。計算だけを提供し、命題の政策・実行・証跡認証は引き受けない。
- NagoyActionの [main `6a77195` の `nagoyalib/role_tests.py`](https://github.com/myon-bioinformatics/NagoyAction/blob/6a7719505f763558ec1198d01cebd73a68a3afb8/nagoyalib/role_tests.py) は `role_test_plan` / `role_test_report` のconsumer実装を担当する。呼出側が検証済みONTO `Graph` / `execution_conformance`、PythDRagoras `compare_condition`、SakAnalyticsの二つの数値APIを渡す。新しい兄弟import探索・scheduler・テスト実行器を加えない。既存RFPのPython 3.12・3.15行列で、xprobe・DRAgoWing・TalkCompressを含む26件の統合契約を一度ずつ実行し、native JUnitを既存failure collectorへ渡す。条件を満たした独立検査は先行失敗後も続行する。fixtureは模式入力と明記し、実CI性能や実token削減の測定とは数えない。利用側が導入するときには、この正規SHAを既存の配布経路に記録する。
- ONTOの [main `38d622f` のCI](https://github.com/myon-bioinformatics/ONTO/blob/38d622f905dff2489e38c976fa5cb809b47c5d0b/.github/workflows/ci.yml) は、source unittest・source pytest・installed pytestの3回の全件実行を、installed consumerの1回に整理した。既存の `-I` / `-S` 契約試験とRDF/SHACLの任意依存検証を維持し、native `consumer.xml` を収集する。前提が満たされた独立検証は先行失敗後も実行し、元の失敗は保持する。実行回数の削減から未測定の速度倍率を主張しない。
- xprobeは変異・receipt照合を、ONTOはグラフ・実行照合を所有する。削除済みの率計算をxprobeへ戻したり、同じグラフ処理を親や利用側に再実装したりしない。DRAgoWing等に残る重複候補は、実callersと正規提供元の契約を確認してから置き換える。

展開は、対象CIの役割・必須命題・前提・一意IDを既存の宣言場所に記録し、現在のnative観測へ照合するところから進める。改変した計画SHA、重複前提、欠測・blocked、必須重み0、独立分岐の複数失敗、未検証キャッシュ復元を負例として確認する。Python版間の比較は、同じ計画定義・入力・測定条件の対応を示し、attempt自体は分ける。役割・命題reportを実運用の合否に接続していない段階では、自動強制・全30導入・性能改善を達成したとは報告しない。

## エージェント設計パターンの呼び名

作業の記録に「どのパターンで進めたか」を書くための呼び名の一覧である。名前と1行の定義だけを置き、新しい記録形式・コード・判定は加えない。

| 呼び名 | 定義 |
| --- | --- |
| プロンプトチェーン | 処理を順番に並んだ段階に分け、前の段階の出力を次の段階の入力にする |
| ルーティング | 入力を分類し、種類に応じた処理先へ振り分ける |
| 並列化 | 独立した作業を同時に進め、結果をあとでまとめる |
| オーケストレーター | 中央の担当が作業を分解して複数の作業者に割り振り、戻った結果を統合する |
| 評価ループ | 生成した結果を評価し、基準を満たすまで修正と評価を繰り返す |
| ハンドオフ | 作業と必要な文脈を、別の担当へ引き渡す |
| 人の確認 | 重要な判断や実行の前に、人が内容を確かめて続行の可否を決める |
| フォールバック | 第一の経路が使えない、または確信が足りないとき、代わりの経路へ切り替える |
| リトライ | 失敗した処理を、条件を確かめて再度実行する |
| マップリデュース | 入力を分けて各部分を処理し（マップ）、部分結果を一つの結果にまとめる（リデュース） |
| 多数決 | 複数の独立した判断を集め、多数を占めた結論を採る |
| サブエージェント | 担当のエージェントが作業の一部を別のエージェントに任せ、その結果を受け取る |

既存の対応:

- ルーティングとフォールバック: MAKIMONO の Jev の [`jev_router`](https://github.com/myon-bioinformatics/MAKIMONO/blob/abe20889ac6273cc03330f52d6b697110c40d93a/makimonolib/jev_router.py) は、要求を道具の系統（`github`・`wikipedia`・`pokeapi`・`mock`・`none`）へ振り分けるルーティングを行う。確信度がしきい値未満、系統が不明、または「道具が必要」と「系統なし」が矛盾するときは `fallback_reason` を記録し、既存の LLM の経路へ戻すフォールバックになる（[Jev router contract の Fallback](https://github.com/myon-bioinformatics/MAKIMONO/blob/abe20889ac6273cc03330f52d6b697110c40d93a/docs/jev-router.md#fallback-and-confusion-matrix)）。直接呼んだ道具が失敗したときも、呼出側が渡した既存の LLM の流れを使う（[Jev-assisted GitHub routing の Execution failure behavior](https://github.com/myon-bioinformatics/MAKIMONO/blob/abe20889ac6273cc03330f52d6b697110c40d93a/docs/jev-github-routing.md#execution-failure-behavior)）。
- guarded writes: gh_identity の書き込み（`comment`・`variable-set`・`labels` など）は `--write` を付けたときだけ実行し、付けないときは計画（`planned`）を出すだけで何も変えない。書き込みのあと読み戻して照合し、書き込みが成立したか判断できないときは `mutation_uncertain` として残し、自動で再実行しない（[gh_identity の Write receipts and CLI exit codes](https://github.com/myon-bioinformatics/gh_identity/blob/061779b9819b9652fc843d658b8861ca7f7f009f/README.md#write-receipts-and-cli-exit-codes)、[`git-switch` の planned unless `--write`](https://github.com/myon-bioinformatics/gh_identity/blob/061779b9819b9652fc843d658b8861ca7f7f009f/README.md#local-branch-switching-git-switch)）。
