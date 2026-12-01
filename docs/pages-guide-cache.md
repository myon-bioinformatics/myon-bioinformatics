# Weekly guide regeneration cache

`reusable-pages-static.yml` reuses a previously generated guide on a scheduled
run of the caller's default branch only when the measured inputs, uploaded
artifact, and successful browser evidence all agree. It still uploads the site,
runs `verify_pages_artifact.py` against that new upload, and deploys through the
existing gate. A failed previous deployment therefore cannot suppress the next
deployment.

The implementation is `scripts/pages_guide_cache.py` and uses only the Python
standard library. It does not add a generator, browser implementation, image
converter, cache service, permission, schedule, or browser installation.

## Existing mechanisms retained

- `setup-uv` now restores its existing dependency cache; successful default-branch
  push and schedule runs may save it. PRs restore it without saving. The existing
  `latest` uv and Python `3.15` choices remain, with `prune-cache: true`.
  Restore happens before the helper and CCCC checkouts, so their nested dependency
  files do not change the caller's existing cache key. The pinned action retains
  this same key for its post-job save.
- Output bundles use the same pinned `actions/cache/restore` and
  `actions/cache/save` already used by `.github/actions/setup-chromium`.
- CCCC `sync`, PSWB `guide_site` / `page_overlay`, BrowserTestKit's publication
  server, and the runner's Chrome keep their existing responsibilities.
- Every uploaded Pages tar still passes the existing static inspection. That
  report now includes `artifact_sha256`, measured before and after inspection;
  changing the tar during inspection is a failure.

## Input identity

The cache key is `pages-guide-v1-<SHA-256 of canonical input manifest>`.
No partial-key fallback is configured, and the Actions `cache-hit` flag does not
authorize reuse by itself.

| Input | Identity checked |
| --- | --- |
| Caller | Repository, HEAD, Git tree, every tracked file's SHA-256 and executable mode; imports, fixtures, configuration and guide assets are covered without maintaining a second dependency list |
| Workflow inputs | Every input, including output path, guide subdirectory, assets mapping and feature configuration |
| PSWB / BrowserTestKit | Resolve `main` once to complete commit SHAs; confirm installed `direct_url.json` commit identities; generation uses the exact isolated Python environment measured by the plan |
| CCCC | The actual fixed checkout used for brand assets, or the caller's own revision when the caller is CCCC; missing or inconsistent source evidence prevents reuse |
| Parent implementation | Bytes of the reusable workflow, cache helper and artifact verifier |
| Runtime | Python build, installed distributions and direct source metadata, uv, Chrome, runner architecture and image version |

The parent's complete workflow commit SHA is retained as provenance but is not
itself a cache-key input. An unrelated `child-heads.json` update therefore does
not invalidate unchanged helper and policy code. Caller HEAD is deliberately
conservative: even a caller change that proves irrelevant to this guide causes
a fresh build.

The measured generation environment is an explicit job-local venv under
`RUNNER_TEMP`, populated from the existing uv cache. Planning, generation and
candidate recording use that same interpreter; its location is execution data,
not a cache-key input. `uv run --with` may delete its temporary environment when
the command exits, so a temporary interpreter path cannot be retained for a later
workflow step. Failure to prepare or recheck the environment still falls back to
fresh generation and validation.

## Evidence and job order

1. On default-branch push/schedule, checkout the helper at the defining reusable
   workflow's exact `job.workflow_sha`, then measure inputs and the real runtime.
   The parent's own PR guide fixture also measures this path for integration
   testing; its generation is always fresh.
2. On schedule only, try restoring the exact output-cache key. Validate its input
   manifest, tar bytes and member inventory, static inspection, complete overlay
   report, and both PNG captures before changing the publication directory.
3. A miss runs the existing guide command. Only a successful overlay with
   unchanged source inputs records a candidate for caching.
4. Upload the normal Pages artifact. Run its existing verification job.
5. After that gate succeeds, bind the downloaded tar to the original run and
   build attempt and to the overlay evidence. Save a cache only if all evidence
   is complete. Only default-branch push/schedule runs publish an Actions cache.
   Saving a production cache is optional and cannot turn a successful publish
   into a failure.
6. Deploy as before. A cache hit does not bypass the new upload or its verifier.

The bundle contains `artifact.tar`, `inspection.json`, the overlay evidence and
a receipt. It contains no credentials. Overlay evidence stays outside the Pages
tree, and cached reports retain their original run provenance. The job summary
explicitly says when the browser was not rerun.

Both Pages and overlay artifact names come from the successful **build** attempt.
A verify-only retry uses those names even when its own `github.run_attempt` has
increased.

The parent's PR fixture restores its local verified bundle into a separate
checkout and asserts the hit. It uses the same guide and browser evidence just
produced by `guide-backlinks`; it does not run another browser comparison or
publish the fixture. The integration measurement covers the actual helper
plan/generation/record/inspection/save/restore path and records phase times.
It does not measure transfer between two scheduled Actions runs. Normal consumer
PRs continue to generate without looking up output caches, and no scheduled job
has been added.

## Cases that keep fresh generation and validation

PRs and manual runs always generate and validate. On scheduled runs, the
optimization also declines candidates when any of the following is present:

- Optional `build` shell commands, which can read external state or modify the
  final publication tree. Their current generation/overlay/build order is
  preserved; this change does not certify a pre-build overlay as a post-build
  browser inspection.
- A `run: true` guide step. These commands can read external state and include
  execution dates, exit codes and timings in generated output.
- Known external subresources, raw guide HTML, unresolved revisions, incomplete
  installed-package identities or unavailable browser/image identity.
- An output path containing tracked source files, or unsafe paths, symlinks,
  submodules, dirty tracked inputs or unmeasured untracked inputs. Reuse must not
  delete source files while replacing generated output.
- Missing/old/malformed receipts; changed/missing/additional cached bytes;
  failed or unmeasured overlay results; missing, malformed or incorrectly sized
  captures; or an inspection that is not tied to the same tar, source and run.

Successful captures must be complete PNGs at **360×800** and **1280×800**. All
dimensions are multiples of eight. A `report`-mode command exiting zero with an
overlay warning is not successful cache evidence.

Set the `guide_cache: false` workflow input to require fresh generation when
feature discovery intentionally reads external state. Dependency-cache reuse
is still enabled.

Feature discovery remains PSWB's responsibility and can execute repository code.
The source/runtime fingerprint does not prove arbitrary programs deterministic.
Guides that intentionally read external state through feature discovery require
fresh generation with that explicit opt-out; this implementation must not be presented as a cache
for unspecified external inputs.

These exclusions are material: the observed BrowserTestKit and markdown guides
have `run: true` steps and additional build commands; CCCC has an additional
build command. They retain fresh generation in this change and benefit from
dependency-cache reuse. There is no claim that all current weekly guides skip
regeneration.

## Measurement, 2026-12-01

Successful runs using the parent workflow after #458 provide a baseline:

| Repository / run | Guide step | Build job | Verify job | Deploy job |
| --- | ---: | ---: | ---: | ---: |
| [BrowserTestKit 46584632187](https://github.com/myon-bioinformatics/BrowserTestKit/actions/runs/46584632187) | 21 s | 30 s | 9 s | PR: skipped |
| [markdown 46578471769](https://github.com/myon-bioinformatics/markdown/actions/runs/46578471769) | 14 s | 25 s | 6 s | 9 s |
| [CaChereCyCle 46582297980](https://github.com/myon-bioinformatics/CaChereCyCle/actions/runs/46582297980) | 25 s | 33 s | 9 s | PR: skipped |

The guide step includes dependency acquisition, generation and overlay; these
values do not isolate browser time. They are old-run measurements, not measured
savings from this patch. In particular, the exclusions above still apply to
these three callers.

An isolated local comparison ran the existing guide Bash six times, omitting
only its three overlay arguments because this environment had no working Chrome
binary and the Playwright browser download returned HTTP 403. Each cold/warm
pair used the same fixed source archives and a dedicated uv cache.

| Local condition, three runs each | Median | Range |
| --- | ---: | ---: |
| Empty uv cache, dependencies plus guide generation, no overlay | 14.042 s | 14.016–17.308 s |
| Reused uv cache after `uv cache prune --ci`, same generation | 9.489 s | 6.500–12.272 s |
| Difference of medians | **4.553 s / 32.4%** | |

The six generated trees were byte-identical and all passed the artifact verifier
(median 0.050 s). Python 3.15.2, uv 0.13.9 and Playwright 1.65.2 were used, with
PSWB `0f5bf32c182e417ccb17e36e725f69ba0ae056ab` and BrowserTestKit
`81b03101f33176d192b1865c2723ec6c9050bbe7` from identical local source archives.
The installed Python download was excluded. The pruned cache was 2,323,783 bytes;
PSWB/BTK wheel builds were reused, while Playwright's 51.0 MiB wheel was still
downloaded on warm runs.

This is a measured dependency-cache effect, **not a total CI reduction rate**.
New CI runs must include helper checkout, setup, revision/runtime resolution,
cache transfer, hash verification, generation/overlay, upload, verification and
deployment in the comparison. Runtime setup happens in the plan for eligible
guides; reporting only the now-shorter generation step would double-count a
cost moved into that plan. Hosted browser and helper measurements are separate
from this local comparison and are recorded by the parent's PR fixture in
`guide-cache-measurement.json` and its job log.

A separate local microbenchmark used the byte-verified historical fixture tar
and overlay captures from [run 46565973333](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/46565973333).
Its input manifest and run identity were explicitly synthetic. With the final
helper and Python 3.15.2, three trials measured median CLI time of **0.091 s to
save** and **0.134 s to validate and restore** an 81,920-byte tar / 189,949-byte
bundle. All restored bytes matched. The old inspection report without
`artifact_sha256` was rejected before creating any cache; a freshly executed
static inspection of the benchmark copy supplied the binding for this test.
These figures include local validation/copy/extraction and process startup,
but exclude revision/runtime measurement and cache network transfer. The
synthetic bundles are not production evidence and must not be used by CI.

## Regression checks

```sh
uv run --no-project --python 3.15 --with pytest --with pyyaml python -m pytest -q \
  tests/test_pages_guide_cache.py tests/test_pages_artifact.py tests/test_workflows.py
```

The tests cover input/dependency/policy invalidation; damaged, missing and
unmeasured evidence; safe restore and fallback; the extra-build/runbook boundary;
independent build-attempt naming; and preservation of upload, verification and
deployment gates. `actionlint` must also pass using the existing repository's
documented version and ignores for GitHub's current job context and runner label.

Validation of this patch: **244 passed and 11 subtests passed** on each of Python
3.15.2 and Python 3.12.14. This includes 99 cache-specific regression cases and
the actual offline uv environment-lifetime regression.
`actionlint` 1.7.12 and `git diff --check` also pass. Python 3.12 reported one
environment/plugin deprecation warning from `anyio`'s pytest
integration; there were no test failures. These local results do not claim a
hosted workflow success; the PR checks and its measurement artifact provide that
separate evidence when executed.
