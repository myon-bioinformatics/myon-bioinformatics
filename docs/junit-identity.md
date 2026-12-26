# Shared JUnit failure identity

The reusable collector consumes `junit-*` artifacts from the current workflow run.
Report production stays in each repository. Keep pytest's exit code, disable
matrix fail-fast when collecting all jobs, and upload raw XML with `if: always()`.
Use distinct artifact names for every job/platform/Python version.

The owner's shared workflow and tools follow `main`; external Actions remain
SHA-pinned. Consumers that retain an immutable workflow pin receive changes when
they deliberately update that pin.

```yaml
  failure-identity:
    needs: [test]
    if: ${{ !cancelled() }}
    permissions:
      contents: read
      actions: read
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-junit-identity.yml@main
    with:
      expected-reports: '["junit-py3.12/pytest-3.12.xml", "junit-py3.14/pytest-3.14.xml"]'
      artifact-pattern: "junit-*"
      output-artifact: "failure-identity"
      producer-failed: ${{ contains(needs.*.result, 'failure') }}
      commit-sha: ${{ github.sha }}
```

The reusable workflow now declares the five local orchestration stages as
`python -S shared-collector/scripts/ci_failure_handoff.py <stage>`.
The parent owns the dispatch module. The workflow sparse-checks it out from
`job.workflow_repository` at `job.workflow_sha` with `persist-credentials: false`.
A new `@main` invocation still follows `main`; a partial re-run that reuses old
workflow YAML also reuses its dispatcher. Caller event data does not select the
script revision. The stage names are
`select-layout`, `import-reports`, `investigate-junit`,
`investigate-setup` and `prepare-handoff`. Their existing contracts,
artifact identities, bounds, failure states, and step conditions are unchanged.
The parent module only routes evidence: xprobe still imports JUnit, Err-o-RoadRunner
still investigates failure evidence, and cli_args still executes bounded
setup commands. The tests execute the actual module under the same CLI stage
selection, rather than evaluating a copied YAML heredoc.

The calling job still collects reports after producer failures, while cancelled
runs can stop. Keep step-level `if: always()` on raw XML and collected-evidence
uploads.

The importer, XML parser and dispatcher checkouts share one native `parallel`
group after runtime setup. Each checkout writes only its own sibling directory
(`shared-xprobe`, `shared-ironmate`, `shared-collector`); layout selection and
report import wait for the group to finish. The importer and parser retain their
`!inputs.log-only` conditions. Checkout failures still fail the group, while the
existing `always()` evidence paths preserve incomplete collection. Runtime/cache
setup and checkouts to the workspace root must stay outside this group.

`expected-reports` is required: a JSON array of exact paths after artifact
extraction, including the artifact directory and XML basename. Keep this list in
sync with the producer matrix. Only valid, non-truncated reports satisfy a slot;
zero-byte or malformed XML cannot. A valid zero-test JUnit suite is accepted.
Missing expected paths and unexpected XML both fail collection, so an extra
report cannot replace a missing matrix leg. Duplicate/empty/unsafe expectations
are rejected. The summary names missing configured paths; unexpected paths remain
hashed. The import step runs even after download failure to preserve incomplete
evidence where the pinned importer is available. This is a required-input change:
repin callers and supply the expected set together.

For a single expected artifact, download uses its exact name and an explicit
artifact subdirectory: download-artifact v8 otherwise flattens a one-artifact
match. Multi-artifact collection preserves separate directories. If only one
artifact survives a multi-artifact expectation, its flattened paths cannot
satisfy the expected set and collection remains incomplete; no artifact identity
is guessed from filenames.

A single-artifact producer may pass its existing upload action `artifact-id`
output and set `require-artifact-id: true`. The shared collector test lane uses
this mode. A missing, malformed or unavailable ID fails closed without falling
back to name/pattern; a failed or digest-mismatched download is not imported,
even if extraction left XML behind. A successful selection records
`selected_artifact_id` in collection and timing evidence. This is selection
metadata, not proof of the producer attempt or environment. Exact-ID downloads
fetch the archive directly by ID via `gh_identity.artifact_archive` (verifying
run ownership, artifact name and SHA-256 digest and extracting under bounded
path/size/member limits) rather than `actions/download-artifact`'s `artifact-ids`
input, because the action's `listArtifacts({latest: true})` filter drops rerun
artifacts whose distributed ID happens to be lower than an earlier attempt's
same-name artifact (observed in FFSS run 51302282691 attempt 2). Existing
name-based callers are unchanged.

A mixed-artifact collector can supply `exact-artifact-name` with its known
`artifact-id` for one expected artifact, such as the vendor setup job's upload
ID passed via `needs.vendor-locked.outputs`. The usual matrix download runs
first, then the same verified exact-ID extraction replaces only that named
local directory. Both downloads must succeed; a stale name match is never
imported if the exact download fails. Other matrix members retain their
existing selection and receipt semantics. Earlier artifacts on GitHub are not
deleted. EoRR run 51948702631 attempt 2 showed why this matters: successful
`junit-setup-vendor` ID 17911583805 was lower than the attempt 1 failed ID
17912680972, and name-based collection selected the failed original. The
selection name and ID are recorded separately from producer-attempt verification.

### Producer receipt (opt-in) and mixed-attempt evidence

Run-level artifacts and the collector's own `github.run_attempt` never identify
the attempt that produced a report: after a partial re-run, a collector in
attempt 2 may import XML uploaded by an unchanged producer in attempt 1. An
opt-in producer therefore records its own receipt in the job that wrote the
JUnit, before upload, and puts it in the same artifact:

```yaml
      - name: Record producer receipt
        if: always()
        continue-on-error: true
        env:
          PYTHONPATH: shared-collector/vendor   # parent gh_identity (vendor/ in the parent itself)
          RECEIPT_DIR: build/test-results       # directory holding the uploaded *.xml
          PRODUCER_JOB_ID: ${{ job.check_run_id }}
        run: python -S shared-collector/scripts/ci_failure_handoff.py producer-receipt
      # upload both build/test-results/<report>.xml and build/test-results/producer-receipt.json
```

`producer-receipt.json` (`ci-producer-receipt/1`) holds repository, run ID,
`run_attempt` and job key from gh_identity's `actions_environment_identity()`,
the producer's own check-run ID, the event SHA, the actual checkout HEAD from
gh_identity's `checkout_sha(".")` (never the event SHA or PR head) and the
SHA-256 of every `*.xml` in the directory. Runtime environment is recorded as
`not_observed`. Without a job ID, run attempt or report, nothing is written.

The `import-reports` stage then verifies `reports/<artifact>/producer-receipt.json`
for each expected artifact. `verified` requires the same repository and run,
a receipt attempt not after the collection attempt, report digests equal to
the `collected_sha256` of the exact imported bytes (no extra or missing
reports), `checkout_sha` equal to the caller-stated `commit-sha`, and exactly
one completed job with that ID in gh_identity's `jobs(run, attempt=<receipt
attempt>)` listing. Otherwise the status is `missing`, `invalid`,
`identity_mismatch`, `attempt_mismatch`, `digest_mismatch`,
`checkout_unstated`, `checkout_mismatch`, `job_mismatch`,
`job_listing_unavailable` or `verifier_unavailable`, and `producer_attempt`
stays `null`. Only a verified receipt fills `producer_attempt` and
`producer_job_id` in timing rows; `producer_attempts_verified` is true only
when every expected report is verified and collection is complete. The
collection attempt is never substituted. Receipt status is evidence and does
not change collection success. Historical runs without receipts stay unknown.

Opted in: the parent's own collector lane (`junit-collector-test.yml`) and
FluidFullSpeedSimulation's `pytest (Python 3.15)` lane.

**Recording a real partial re-run.** No manual re-run is started for this.
When a natural partial re-run happens on an opted-in lane (for example
"Re-run failed jobs" after a flaky runtime leg, where the producer job is
reused), the collector of the new attempt records it automatically:
`<output-artifact>/collection.json` → `producer_receipts.<artifact>` with
`status: verified`, `producer_attempt` (earlier) and `producer_job_id`, and
`timing.json` with that `producer_attempt` beside a different
`collection_attempt`. The same step emits a `Mixed-attempt producer receipt`
notice annotation and a 🔁 job-summary line naming both attempts, so the
evidence can be found from the check-run annotations of the collector job.
Until such a run is observed, the mixed-attempt path is covered by the
collector tests only (`tests/test_junit_collection.py`, real gh_identity
attempt checks with a replaced transport).

The collector obtains xprobe and Ironmate's XML parser from explicitly pinned,
verified provider revisions. It parses each bounded report once with Ironmate
and passes the resulting ElementTree to xprobe, routing and optional timing.
It never checks out or executes the caller's code.
Raw reports stay separate; the identity artifact contains only compact failure
identities and collection completeness.
Messages, tracebacks, parameter labels, arbitrary report paths and system output
are omitted. Failure and error remain distinct; skip/xfail are not promoted to
failures. This collector does not infer skip versus xfail details from XML.

Repository context is the caller's `github.repository`. The commit SHA is what the
caller states in the optional `commit-sha` input: the full SHA of the checkout that
produced the reports (normally `${{ github.sha }}`; on `pull_request` that is the
merge commit actually tested, not the PR head). The collector never guesses it:
empty keeps `commit_sha: null` (identities say `@unmeasured`), and anything other
than a full 40- or 64-hex SHA fails collection with `invalid_commit_sha`. The same
value appears in `collection.json` and in every case's context and identity.
Hashed relative artifact paths distinguish reports, including equal filenames
from different matrix artifacts. Inputs needed to reproduce a failure are not
reconstructable from JUnit and must be attached separately.

At most 100 XML reports, 4 MB per report, 20 MB total, and 1000 failure identities
per report are consumed. Missing XML, invalid input and truncation produce a
nonzero collector exit and a `complete: false` collection summary. Successful
collection of failing tests returns zero; the producer job remains failed.
`if: always()` preserves compact evidence even when collection is incomplete.
Artifact extraction occurs before these XML parsing limits; GitHub artifact
download limits are separate. Raw JUnit is never added to Pages by this workflow.

## Investigation after a failure

The provider workflow selects expected, regular, readable JUnit files within its
existing byte limits. XML must have a JUnit root, contain no DTD or entity
declarations, and stay within Ironmate's depth ceiling and a 100,000-node limit
(including comments and processing instructions); truncated identity reports and
files resolving outside the report directory are excluded. A failure or error under a
testcase, or a collection error directly under a testsuite, triggers investigation.
The selection recognizes XML namespaces without changing xprobe's identity
format or completeness decisions. For example, a namespaced report that xprobe
cannot import still leaves collection incomplete even when Err can diagnose it.

Only when such a failure is present does the shared workflow fetch
Err-o-RoadRunner `main`, once, and call its integrated entry point:

```sh
python -S shared-erroroadrunner/erroroadrunner.py squad \
  --offline --squads none --format short --summary \
  --report-json investigation/report.json --junit REPORT.xml
```

The actual call passes every selected expected report with a separate `--junit`
argument, including passing matrix legs. An incomplete collection can therefore
produce a diagnosis of the available evidence while retaining its original
`complete: false` result. Unexpected XML cannot trigger or enter the diagnosis.
When all reports pass, Err is neither fetched nor invoked.

Err analyzes the saved evidence without rerunning tests. It provides triage,
failure records, error groups, matrix comparisons, and evidence-based hypotheses.
The caller's source and Git history are absent, so the invocation uses an empty
temporary project directory and disables code/history/web squads with
`--squads none --offline`. It does not mistake a provider checkout for the failing
project. Runtime environment facts describe this collector's environment, not
the test producer's environment.

The separate **`<output-artifact>-investigation`** artifact contains `report.json`
and `summary.txt`, and a human summary is appended to the Actions job summary.
These outputs contain redacted failure details; the compact identity artifact
continues to omit messages and tracebacks. Raw JUnit artifacts remain separate.
Investigator checkout, execution, and artifact upload are best effort with
timeouts; execution is limited to 90 seconds. Their failure does not replace
the collector result or the original test job's exit status. No consumer runtime
dependency, vendored Err copy, or additional workflow permissions are required.

Local tests execute the workflow's actual Python body:

```sh
XPROBE_SOURCE=/path/to/xprobe.py IRONMATE_XML_SOURCE=/path/to/ironlib/xml_structure.py \
  ERROROADRUNNER_SOURCE=/path/to/Err-o-RoadRunner \
  uv run pytest -q tests/test_junit_collection.py
jactionlint --profile correctness --color .github/workflows/reusable-junit-identity.yml .github/workflows/junit-collector-test.yml
```

The existing shared syntax job uses checksum-pinned
[jactionlint 2.7.1](https://github.com/jdx/jactionlint/releases/tag/v2.7.1), whose
correctness profile validates native parallel steps without ignoring unknown
workflow fields. NagoyAction continues to own the separate declarative RFP check.

The collector's dedicated CI lane checks out Err to exercise the real integration
against local test fixtures, including passing and failing matrix evidence.


## Repair handoff (including missing JUnit)

A missing report is not a successful test. If collection is incomplete, or the caller passes `producer-failed: true` from
its actual producer job results, the workflow also fetches the reviewed cli_args command runner and asks the Actions
API for the exact current run attempt's completed failed jobs. It investigates
at most three available failed-job logs with Err-o-RoadRunner's existing
`squad --actions-log` entry. Each command and log is bounded; raw logs remain
temporary, and no producer code or repair command is executed. Missing logs,
query limits and diagnostic failures stay visible.

The workflow publishes an additional `<output-artifact>-handoff` receipt and a
warning annotation / job summary even when the collection or investigator
failed. The receipt points to the exact run and attempt, caller-stated tested
commit, available investigation files and missing reports. States:
`ready` (complete collection with diagnosis and no unresolved requested recovery), `partial` (available diagnosis
but incomplete collection), or `needs_evidence` (no verified diagnosis).
These are repair-preparation states, not repair success or confirmed causes.
The receipt carries no raw logs. Existing identity, investigation and producer
failure statuses remain intact. Successful collection without failures does
not fetch the investigator or create a handoff.

This applies when the collector itself runs; cancelled workflows, failure
before dispatching the collector, and workflows without this shared lane
require a separate monitoring/notification path. A warning and artifact do not
guarantee personal notification or agent pickup. An agent or operator should
consume the handoff, repair the owning repository, and verify the next CI run.


### Recovery JUnit intake ticket

The recovery path invokes the parent-owned `ci_setup_junit.py` from the same
verified workflow revision as the dispatcher (no dependency on the investigator's
vendor layout)
with `--error-type EvidenceMissing` for an observed collection failure, and
`--error-type CIJobError` for confirmed failed job IDs and conclusions from the
exact run attempt. `ci.recovery.run-<id>.attempt-<n>` distinguishes the suite from
real product tests. Even if the job listing or job logs are unavailable, an
observed failed collection can still produce `evidence.xml`; do not invent a
failed job ID. `jobs.xml` covers observed failed jobs including those beyond the
bounded diagnosis limit. Publish them as `<output-artifact>-recovery-junit`,
separate from the original expected-report set; link only successfully uploaded
files in the handoff. Missing originals remain missing. Do not add ticket case
counts to product-test statistics. No raw logs, fabricated product testcases,
or new JUnit writer. If the provider/runner is unavailable, the existing JSON
handoff still records the evidence gap.


### Lanes that do not produce JUnit

An intentionally non-JUnit lane may pass `log-only: true` and
`expected-reports: '[]'`, with `producer-failed` derived from failed `needs`.
The reusable job does not run for successful, skipped or cancelled producers.
It does not download product JUnit, emit product identities or report that a
JUnit file is missing. Existing Err-o-RoadRunner log investigation and recovery
tickets apply to confirmed failed jobs in the exact attempt. If the jobs or
logs cannot be retrieved, the handoff records that evidence gap. A log-only
receipt does not certify product tests.


## Optional TalkCompress transport (all primary CI consumers)

The same reusable collector is called by all 30 public, non-archived
repositories' primary CI as observed 2026-12-03: 28 through `@main`, the parent
locally, and Portfolio through a reviewed immutable pin. A pin update is needed
for a consumer that still selects an older reusable workflow revision.

After original collection, investigation and repair-handoff uploads, the
collector checks out only the four files required by the merged
[TalkCompress public CLI](https://github.com/myon-bioinformatics/TalkCompress/blob/a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5/talkcompress.py).
It invokes `pack-json --mode encode --fine-grained --require-zlib-saving` on the fixed allowlist
`identity/collection.json`, `identity/timing.json`, `handoff/handoff.json`.
No raw JUnit, raw logs, investigation bodies or JSONL are input.
The existing redaction, artifact identity, status, run/attempt association,
permissions and required collection/repair contracts are unchanged. The
log-only path can use its already-published handoff if present.

Every result includes dictionary, escaping, header and SHA-256 costs.
The opt-in fine-grained search compares at most 16 distinct ranked dictionary
candidates (including the previous coarse candidates); it does not add any
checkouts, tokenizers, jobs or artifact uploads. Existing one-minute timeouts
bound the optional work. The measured byte totals and Actions step durations
are evidence for evaluation, not a guaranteed CI speedup. Each eligible JSON
is selected independently, so one run may produce several packets.
A self-contained packet is emitted only when its UTF-8 length and its complete
zlib-compressed length strictly beat the original, and byte-exact restoration
has been verified. No previous run or external dictionary is needed.
The 256 KiB bound, no-saving and unavailable paths retain the original.
Size-only measurements are printed in the three declarative CLI step logs; no
payload is printed. If any optional step fails or no packet is produced, no new transport
artifact is required. Successful packets are uploaded to
`<output-artifact>-transport` (14 days); existing artifacts remain
authoritative. This is an additional consumer transport, not a replacement for
GitHub's already-ZIP-compressed artifacts or a measured CI speedup.

Decode a packet with the same four files at `a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5`:

```sh
python -S shared-talkcompress/talkcompress.py pack-json --mode decode \
  --input transport-collection.packet.json --output restored-collection.json
```

The packet hash is an integrity check, not authentication. Actual run/attempt
and artifact origin must still be verified by existing consumers.
The existing collector test workflow uses the same provider pin, exercises
actual collector output, tests a synthetic positive compression case and
checks raw fallback. No new workflow or runtime dependency.

### Declared JSON from existing artifacts (opt-in)

A caller may declare reviewed JSON files by exact artifact name and archive-relative member name.
Example for Ironmate's existing native OOXML before/after fixture, distinct from Marp observations:

```yaml
transport-artifacts: '["marp-openxml-observations/pptx-web-review/review-manifest.json","marp-openxml-observations/marp-openxml-inspection.json","marp-openxml-observations/marp-openxml/manifest.json","marp-openxml-observations/marp-mermaid-observation.json"]'
```

Confirm the archive-relative names and data suitability before enabling the input.
The shared collector uses its existing gh_identity checkout and the pinned TalkCompress API;
each named archive is downloaded at most once (four archives, 16 members, 8 MiB compressed total).
Artifact metadata does not identify the producing attempt on retries, so only attempt 1 is eligible.
Exact run/head SHA, archive digest, unique bounded members and verified byte roundtrip are required.
Source payloads are not printed or extracted to archive paths. Costs and dispositions are logged;
profitable packets and their provenance manifest join the existing optional transport artifact.
Missing, invalid or unprofitable members keep their original artifact. No declaration adds no archive reads.
This remains optional, bounded byte transport; it does not prove token savings or CI acceleration.
