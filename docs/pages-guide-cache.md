# Weekly Pages guide cache

The schedule, artifact upload, static verification and Pages deployment run as before. The shared workflow uses the existing pinned Actions cache and uv dependency cache. No caller configuration or additional job is needed.

| Scheduled condition | Generation | Browser overlay on the final uploaded tar |
| --- | --- | --- |
| Exact input manifest and complete prior evidence, with no executable guide inputs | Restore the verified site | Reuse only after comparing the final upload |
| Feature discovery, including implicit modules selected by PSWB | Run every time | Reuse only when both inputs and all final file paths, modes and SHA-256 values match |
| Dated runbook, changed inputs, missing evidence, unavailable identity, external resources or custom build | Generate | Run on the downloaded final tar |
| Pull request or manual run | Generate | Run on the downloaded final tar |

The manifest covers the caller's Git HEAD, tracked file contents and modes (including guide spec, assets, configuration and transitive feature sources), all workflow inputs, and the actual reusable workflow, helper and verifier bytes. PSWB and BrowserTestKit are resolved to exact commits and checked against installed distribution metadata. Branding includes the pinned CCCC checkout, or its own checkout for CCCC. Python, installed packages, uv, Chrome and runner image versions are measured.

Each immutable bundle key contains the SHA-256 of the complete input manifest and the SHA-256 of the output inventory. Lookup selects the last stored candidate for that exact manifest. The helper independently validates its manifest, inspection JSON, tar, member inventory, PNGs at 360×800 and 1280×800, and successful final overlay tied to the same source, renderer, run and build attempt. Failures or incomplete evidence in report mode can still deploy under existing policy but cannot seed a bundle. Reuse is an optimization of validation and generation. Deployment is retried even if a previous deployment failed.

On a cacheable miss, the build transfers its measured generation plan to the verifier using the build attempt's artifact name. The verifier compares its actual Python/browser environment to the plan before saving a candidate. On a match it reports the original browser run separately and still inspects the new tar. The two example callers, yourself and TalkCompress, execute runbook commands. PSWB writes the current UTC date to each executed step, so two weekly outputs differ even for identical Git inputs. For these guides, planning stops at the spec before hashing the checkout, resolving dependencies or accessing the output cache. The existing uv cache remains available in build and verify. A caller may disable output reuse with `guide_cache: false`.

## Time and maintenance costs

The [post-integration hosted fixture run](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/46633890379/job/142595457928) measured one generation and strict final browser check, then restored the successful bundle in a separate checkout on the same run.

| Phase | Seconds |
| --- | ---: |
| Resolve inputs and prepare generation runtime | 8.304 |
| Generate guide | 0.248 |
| Browser overlay on final upload | 19.857 |
| Save verified bundle locally | 0.014 |
| Restore and check locally, including Python startup | 0.204 |

The first two required checks saved on a static hit took 20.105 s on this fixture. Local restore took 0.204 s. The current upload must also match the stored inventory. The fixture logs that comparison separately. Cache-service transfer, queue, checkouts, uploads, static inspection and deployment are outside the comparison. The example callers with dated runbooks benefit only from uv cache reuse. No inter-week speedup for those callers was measured.

There is one short-lived generation-plan artifact per eligible fresh build, one cache entry for each retained input/output combination, and hashing proportional to checkout and artifact size. No separate feature-source manifest, scheduled job, cache service, dependency or workflow permission is needed. Missing or evicted bundles cause a fresh check. For sites that almost always change, opting out avoids planning and output cache I/O while retaining uv dependency reuse.
