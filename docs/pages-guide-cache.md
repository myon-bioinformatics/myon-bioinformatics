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

Each immutable bundle key includes the input and output hashes plus its verifying run and attempt. After deployment succeeds, a short receipt for the publishing run and attempt points to that exact bundle. A scheduled, eligible guide looks up the most recent github-pages deployment, its latest successful status and its completed job using up to three public GitHub API reads. It requires the exact deployment receipt for the same caller HEAD and input digest. An input sequence A → B → A, an unmeasured publication, restricted metadata, an API timeout, or an evicted receipt causes fresh verification. The helper independently validates its manifest, inspection JSON, tar, member inventory, PNGs at 360×800 and 1280×800, and successful final overlay tied to the same source, renderer, run and build attempt. Failures or incomplete evidence in report mode can still deploy under existing policy but cannot seed a bundle. Reuse is an optimization of validation and generation. Deployment is retried even if a previous deployment failed.

On a cacheable miss, the build transfers its measured generation plan to the verifier using the build attempt's artifact name. The verifier compares its actual Python/browser environment to the plan before saving a candidate. A newly generated guide can reuse browser evidence only after that plan was successfully downloaded and its input key, run and build attempt were checked. Missing, malformed or mismatched generation evidence keeps the normal browser verification enabled even if the output bytes match. On a match it reports the original browser run separately and still inspects the new tar. The two example callers, yourself and TalkCompress, execute runbook commands. PSWB writes the current UTC date to each executed step, so two weekly outputs differ even for identical Git inputs. For these guides, planning stops at the spec before hashing the checkout, resolving dependencies or accessing the output cache. The existing uv cache remains available in build and verify. A caller may disable output reuse with `guide_cache: false`.

## Time and maintenance costs

The [post-integration hosted fixture run](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/46634837869/job/142598708547), at revision `a83a9a9df48c139eff20ffce8751058cd741a56a`, measured one generation and strict final browser check, then restored the successful bundle in a separate checkout on the same run.

| Phase | Seconds |
| --- | ---: |
| Resolve inputs and prepare generation runtime | 6.218 |
| Generate guide | 0.362 |
| Browser overlay on final upload | 12.006 |
| Save verified bundle locally | 0.018 |
| Restore locally, including Python startup | 0.225 |
| Compare final file inventory, including Python startup | 0.065 |

Generation and the final browser check took 12.368 s; local restore plus inventory comparison took 0.291 s (97.65% less for these phases). Adding the same measured planning cost to both sides gives 18.586 versus 6.509 s (64.98% less). Cache-service transfer, publication lookup, queue, checkouts, uploads, static inspection and deployment are outside this comparison. This is one same-run experiment, not an observed reduction in complete weekly CI time.

For context, the first successful main-push publications after weekly scheduling was enabled took 26/8/11 s for build/verify/deploy in [yourself](https://github.com/myon-bioinformatics/yourself/actions/runs/46595181655), and 28/10/10 s in [TalkCompress](https://github.com/myon-bioinformatics/TalkCompress/actions/runs/46595142354). Their guide-plus-overlay steps took 14 and 13 s in the older workflow. Both guides execute dated runbooks and benefit only from dependency cache reuse. There were no successful scheduled publications to compare on 2026-12-01, so these totals are baselines, not before/after measurements.

There is one short-lived generation-plan artifact per eligible fresh build, one output bundle per eligible fresh verification and one small receipt per successful cacheable deployment, and hashing proportional to checkout and artifact size. No separate feature-source manifest, scheduled job, cache service, dependency or workflow permission is needed. Missing or evicted bundles cause a fresh check. For sites that almost always change, opting out avoids planning and output cache I/O while retaining uv dependency reuse.

For dated guides, a local dependency-only comparison used Python 3.15 and the same PSWB/BrowserTestKit revisions as the hosted fixture. Each of two pairs began with a separate empty uv cache, installed/imported the dependencies, ran `uv cache prune --ci`, and repeated the install/import. Build dependencies took 28.993/25.672 s cold and 0.449/0.623 s warm. Verification dependencies took 26.867/25.087 s cold and 11.986/10.040 s warm. These measurements exclude cache transfer, generation, browser and deployment. Separately, one local three-request lookup successfully identified yourself's published run 46595181655, attempt 1, in 15.010 s. Eligible scheduled runs pay this network cost at the runner's own latency. Dated guides bypass the lookup.
