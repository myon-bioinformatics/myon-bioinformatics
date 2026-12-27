# Weekly Pages guide cache

The schedule, artifact upload, static verification and Pages deployment run as before. The shared workflow uses the existing pinned Actions cache and uv dependency cache. No caller configuration or additional job is needed.

| Scheduled condition | Generation | Browser overlay on the final uploaded tar |
| --- | --- | --- |
| Exact input manifest and complete prior evidence, with no executable guide inputs | Restore the verified site | Reuse only after comparing the final upload |
| Feature discovery, including implicit modules selected by PSWB | Run every time | Reuse only when both inputs and all final file paths, modes and SHA-256 values match |
| Dated runbook, changed inputs, missing evidence, unavailable identity, external resources, non-raster guide assets or custom build | Generate | Run on the downloaded final tar |
| Pull request or manual run | Generate | Run on the downloaded final tar |

The manifest covers the caller's Git HEAD, tracked file contents and modes (including guide spec, assets, configuration and transitive feature sources), all workflow inputs, and the actual reusable workflow, helper and verifier bytes. PSWB and BrowserTestKit are resolved to exact commits and checked against installed distribution metadata. Branding includes the pinned CCCC checkout, or its own checkout for CCCC. Python, installed packages, uv, Chrome and runner image versions are measured. Platform identity includes OS, CPU architecture, libc and distribution/version. Host kernel names can differ between Azure and AWS jobs on the same image and are excluded; changes to the measured user-space environment still invalidate reuse.

Caller-supplied `guide_assets` are reusable only for PNG, GIF, JPEG, WebP, AVIF and ICO files, with both the source and destination suffixes checked. HTML, JavaScript, CSS, SVG and other assets take the normal generation/verification path before dependency probing. Their code can construct an external URL at runtime, which a source SHA or a regular expression cannot fully attest to. PSWB continues to own generated HTML and scripts; all assets remain supported by normal builds.

Each immutable bundle key includes the input and output hashes plus its verifying run and attempt. After deployment succeeds, a short receipt for the publishing run and attempt points to that exact bundle. A scheduled, eligible guide looks up the most recent github-pages deployment, its latest successful status and its completed job using up to three public GitHub API reads. It requires the exact deployment receipt for the same caller HEAD and input digest. An input sequence A → B → A, an unmeasured publication, restricted metadata, an API timeout, or an evicted receipt causes fresh verification. The helper independently validates its manifest, inspection JSON, tar, member inventory, PNGs at 360×800 px and 1280×800 px, and successful final overlay tied to the same source, renderer, run and build attempt. Failures or incomplete evidence in report mode can still deploy under existing policy but cannot seed a bundle. Reuse is an optimization of validation and generation. Deployment is retried even if a previous deployment failed.

Restore destinations are checked before replacing any files. Browser evidence must be restored outside the source workspace and input cache, and the site destination must not overlap the input cache. These checks resolve parent symlinks and reject equal, ancestor and descendant paths. An invalid destination is reported as a cache miss without changing source files or the input bundle.

On a cacheable miss, the build transfers its measured generation plan to the verifier using the build attempt's artifact name. The verifier compares its actual Python/browser environment to the plan before saving a candidate. A newly generated guide can reuse browser evidence only after that plan was successfully downloaded and its input key, run and build attempt were checked. Missing, malformed or mismatched generation evidence keeps the normal browser verification enabled even if the output bytes match. On a match it reports the original browser run separately and still inspects the new tar. The two example callers, yourself and TalkCompress, execute runbook commands. PSWB writes the current UTC date to each executed step, so two weekly outputs differ even for identical Git inputs. For these guides, planning stops at the spec before hashing the checkout, resolving dependencies or accessing the output cache. The existing uv cache remains available in build and verify. A caller may disable output reuse with `guide_cache: false`.

## Time and maintenance costs

The parent PR benchmark runs only for `tests/fixtures/guide-backlinks/guide.page.toon` with `guide_cache: true` and no custom build. Opted-out guides, other guide specs and custom builds keep their normal generation and verification without requiring benchmark evidence. The dedicated fixture still fails when its generation plan, saved bundle or successful restore measurement is missing.

The [hosted fixture run](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/46651329708/job/142656232868), at revision `681ce46c967217b772814ecc4a1a4081aa9f093c`, measured one generation and strict final browser check, then restored the successful bundle in a separate checkout on the same run.

| Phase | Seconds |
| --- | ---: |
| Resolve inputs and prepare generation runtime | 5.190 |
| Generate guide | 0.268 |
| Browser overlay on final upload | 4.830 |
| Save verified bundle locally | 0.019 |
| Restore locally, including Python startup | 0.257 |
| Compare final file inventory, including Python startup | 0.087 |

Generation and the final browser check took 5.098 s; local restore plus inventory comparison took 0.344 s (93.24% less for these phases). Adding the same measured planning cost to both sides gives 10.287 s versus 5.534 s (46.20% less). Cache-service transfer, publication lookup, queue, checkouts, uploads, static inspection and deployment are outside this comparison. This is one same-run experiment, not an observed reduction in complete weekly CI time.

For context, the first successful main-push publications after weekly scheduling was enabled took 26/8/11 s for build/verify/deploy in [yourself](https://github.com/myon-bioinformatics/yourself/actions/runs/46595181655), and 28/10/10 s in [TalkCompress](https://github.com/myon-bioinformatics/TalkCompress/actions/runs/46595142354). Their guide-plus-overlay steps took 14 and 13 s in the older workflow. Both guides execute dated runbooks and benefit only from dependency cache reuse. There were no successful scheduled publications to compare on 2026-12-01, so these totals are baselines, not before/after measurements.

There is one short-lived generation-plan artifact per eligible fresh build, one output bundle per eligible fresh verification and one small receipt per successful cacheable deployment, and hashing proportional to checkout and artifact size. No separate feature-source manifest, scheduled job, cache service, dependency or workflow permission is needed. Missing or evicted bundles cause a fresh check. For sites that almost always change, opting out avoids planning and output cache I/O while retaining uv dependency reuse.

GitHub's [default eviction policy](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#usage-limits-and-eviction-policy) removes caches that have not been accessed for over seven days. A weekly-only guide can therefore miss after a delayed run or storage eviction even when its inputs are unchanged. Cache availability is not assumed: receipt or bundle loss follows the normal generation and verification path. The workflow does not add a keep-alive schedule.

For dated guides, a local dependency-only comparison used Python 3.15 and the same PSWB/BrowserTestKit revisions as the hosted fixture. Each of two pairs began with a separate empty uv cache, installed/imported the dependencies, ran `uv cache prune --ci`, and repeated the install/import. Build dependencies took 28.993/25.672 s cold and 0.449/0.623 s warm. Verification dependencies took 26.867/25.087 s cold and 11.986/10.040 s warm. These measurements exclude cache transfer, generation, browser and deployment. Separately, one local three-request lookup successfully identified yourself's published run 46595181655, attempt 1, in 15.010 s. Eligible scheduled runs pay this network cost at the runner's own latency. Dated guides bypass the lookup.


## Observing real weekly runs

On a scheduled guide run, the existing `pages-inspection-*` artifact also includes
`guide-cache-observation.json`. This does not add a job, cache entry, dependency,
or artifact upload. The verify job summary shows the measured phases when available.

The record distinguishes `site-and-browser-reused`,
`site-restored-browser-rechecked`, `generated-browser-reused`, and
`generated-browser-checked`. `verification: incomplete` / `mode: unverified`
means the inspection report is missing or invalid; it must not count as a successful
cache hit. Unknown timings are `null`, never estimated as zero. The observation
step is non-gating: existing uploaded-tar and browser checks remain authoritative.

For a complete *weekly CI* comparison, collect at least two completed `schedule`
runs for the same caller and compare their actual build, verify and deploy job
durations using GitHub Actions (or its jobs API), alongside each observation's
input identity and cache mode. Report `generated`, `reused`, `fallback` and
`unverified` separately. Do not conflate the same-run PR local restore benchmark,
individual phase durations, queue time or external cache transfer with measured
full-run savings. Each new renderer or workflow revision changes the cache input
identity, so the first run after this change can legitimately miss.


## Build/verify runner-image drift

A hosted runner may provide a different `ImageVersion` between the **build**
and **verify** jobs even when both use `ubuntu-26.04`. A final guide's browser
inspection and byte-verified artifact must still run; report the runtime drift,
never fabricate an exact match. The verifier now distinguishes
`runtime_matches_plan=true` (exact image) from
`runtime_verification=cross-image-checked` with the verifier's actual
`verification_image`. In the latter case it **must** have checked exact Python,
installed package versions and source commits, platform/libc, Chrome and uv,
plus matching `ImageOS` and `RUNNER_ARCH`. Only the hosted image release
label may differ. Missing/unknown image labels, package changes, unverified
browser inspection and unequal artifact SHA remain hard failures.

The cache key still includes the build-side `ImageVersion`: a build on a new
image is not an unchanged-input cache hit. The cache receipt retains **both**
images, and a real browser overlay is required on the final uploaded artifact.


## Optional verified report transport

After the original inspection report is uploaded, the existing verify job invokes the merged [TalkCompress public entry](https://github.com/myon-bioinformatics/TalkCompress/blob/a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5/talkcompress.py) from a four-file, fixed-SHA checkout. Only `pages-inspection.json` and the existing scheduled `guide-cache-observation.json` are eligible. The existing `--fine-grained --require-zlib-saving` call compares at most 16 distinct dictionary candidates per eligible file; no extra checkout or tokenizer is required. The full envelope must strictly reduce both raw UTF-8 and local zlib bytes, and restore the exact original bytes; otherwise no packet is emitted. The original report, Pages tar, overlay pictures, plan, cache bundle and receipt remain authoritative. Packets are optional attempt-scoped transport; they do not replace final verification or claim a deployment speedup. Each added transport step is limited to one minute and cannot convert an original failure into success.

The existing embedded Pages shell bodies now live in the Pages-specific `scripts/pages_workflow.sh` (direct stage commands). Its bytes participate in the existing cache identity along with the shared workflow and verifier. Guide builds fetch the defining workflow's sparse helper checkout even if guide output caching is disabled; custom-only builds do not fetch the guide helper. Artifact naming is a build-job expression retained through downstream retries. A successful deployment fetches only the receipt writer at the defining SHA when a verified bundle exists; that job now declares contents read in addition to its existing Pages/OIDC permissions, with no persisted checkout credentials. Receipt failure means no reusable publication receipt, not a successful cache validation. The parent fixture and regression tests execute the moved script directly and still verify the final uploaded tar and cache identity.
