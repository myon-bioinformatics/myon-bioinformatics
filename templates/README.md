# Shared repository standards

This directory is the canonical source for repository-level agent guidance shared across `myon-bioinformatics` projects.

- `agents/<Repo>.md`: each child's whole AGENTS.md, written here: the parent AGENTS.md's common head, then the
  child's own 🎯 role and boundaries. The child locks it (`vendor.lock.json`, follows main).
- `CLAUDE.md`: imports `AGENTS.md` for Claude Code.

A child's own requirements are its 🎯 section in `agents/<Repo>.md`, written here like the shared head; a child never keeps a local override. Change the head in the parent's `AGENTS.md` and every `agents/*.md` together (`tests/test_vendor_consumers.py` checks that each opens with it).

Reusable GitHub Actions live in `.github/workflows/`:

- `reusable-actionlint.yml`: workflow syntax validation callable from other repositories. On `pull_request` and `push`, it detects only changed workflow files by default, avoiding failures caused solely by unrelated legacy workflows. `paths` may be supplied explicitly for other events.
- `reusable-evidence-commit.yml`: browser evidence that renews itself. After a caller's job uploads an artifact, it commits `files` (space-separated `REPO_PATH=ARTIFACT_PATH` pairs; a glob `ARTIFACT_PATH` takes its newest UTC-stamped match) to the default branch in one commit through `tools/gh_ops.py commit-files` (Git Data API, fast-forward only, unchanged files skipped). Or pass `gif` and `receipt` (its plan) instead: the `record` job records it here with BrowserTestKit's `evidence-gif` (`record` adds arguments such as `--guide` or `--serve _site`; `prepare` is an optional command run first), with the canonical fonts, read-only. Default branch only, never a pull request; the caller grants `contents: write`. A `GITHUB_TOKEN` commit starts no new run, so it never re-records itself.
- `reusable-pages-static.yml`: static GitHub Pages deployment callable from other repositories. `artifact_path` is required; the optional `build` input runs a shell command after checkout (with `GH_TOKEN`) to generate it. Deployment is guarded to the caller repository's default branch: a push, or a scheduled / manual run when `build` is set. For a usage guide, pass `guide_page` (a `web-ui-page/1` spec, data only) and optionally `guide_assets` (`SOURCE=NAME` pairs; a folder is copied whole and a nested `NAME` gets its folder): the workflow renders the page with the PySaiyanWeBoo commit pinned in it, then adds a common nav (ポートフォリオ and GitHub リポジトリ) derived at build time from the calling repository (`github.repository`), builds it on pull requests without deploying, and deploys only from the default branch. The back-link helper is checked out from `job.workflow_repository` at `job.workflow_sha` (the reusable workflow itself, not the caller). The parent's own audit dashboard does not pass `guide_page`, so it does not get these links. The renderer pin lives in this one file.
- `reusable-parent-pin-check.yml`: scans the caller checkout (or all public children when `fleet: true`) for commit pins to `myon-bioinformatics/myon-bioinformatics`. Audited sources are workflow `uses`/`checkout` refs, inline docs, tests, and `vendor.lock.json` (and similar JSON locks)—not `parent-pr.ref.json`, which children may omit or leave without a parent `commit` now that the checker loads the parent tool from public `main`. **Enforcement policy (default):** `schedule` and push to `main` fail CI on stale or inconsistent parent pins; `pull_request` and push to other branches emit warnings only. Passes `github.event_name` and `github.ref` into the checker automatically. Fleet observation files such as `child-heads.json` are skipped unless `skip-default-excludes` is set.
- `reusable-stdlib-runtime.yml`: the stdlib-only runtime lane. It checks out the caller, sets up the interpreter with setup-uv (`"3.x"` means the newest managed Python), and runs the caller's `commands` (newline-separated, stops at the first failure) from the repository root. `python-versions` (JSON array, default 3.12-3.14) fills the ubuntu-latest matrix and `extra-runners` (JSON array of `{"os": ..., "python": ...}`) adds other runners. Example `commands`: `python -S -m unittest discover -s tests -p test_runtime_compatibility.py -v`.

## Calling reusable workflows

Pin cross-repository reusable workflows to a full 40-character commit SHA (policy since 2026-10-31; tags are not used). Do not use `@main` in long-lived consumers because changes to the shared repository would otherwise propagate to every consumer without an explicit upgrade.

Example (replace `FULL_COMMIT_SHA` with the parent commit you want to consume):

```yaml
jobs:
  lint-workflows:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-actionlint.yml@FULL_COMMIT_SHA

  deploy-pages:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-pages-static.yml@FULL_COMMIT_SHA
    with:
      artifact_path: "dist"

  guide-page:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-pages-static.yml@FULL_COMMIT_SHA
    with:
      artifact_path: "_site"
      guide_page: "docs/guide.page.toon"
      guide_assets: "docs/brand/icon.png=icon.png docs/brand/favicon.png=favicon.png"

  parent-pins:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-parent-pin-check.yml@FULL_COMMIT_SHA
    # Default policy: enforce on schedule + push to main; warn only on pull_request and non-main pushes.

  runtime:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-stdlib-runtime.yml@FULL_COMMIT_SHA
    with:
      python-versions: '["3.11","3.12","3.13","3.14"]'
      extra-runners: '[{"os":"windows-latest","python":"3.11"}]'
      commands: python -S -m unittest discover -s tests -p test_runtime_compatibility.py -v
```

For `reusable-pages-static.yml`, always pass the actual built/static output directory; do not expose the repository root. Callers must not combine these reusable workflows with `pull_request_target` plus checkout/execution of untrusted fork code.

## Workflow file and display names across repositories

Children name a workflow by its role, not by its tooling, so the same job
is found under the same file name and `name:` in every repository
(unified fleet-wide on 2026-11-07):

| Role | File | `name:` |
| --- | --- | --- |
| Main test lane (the one `changes` / `failure-identity` hang off) | `ci.yml` | `CI` |
| Workflow syntax validation (standalone) | `actionlint.yml` | `Validate GitHub Actions` |
| GitHub Pages build and deploy | `pages.yml` | `Pages` |
| Published-platform matrix | `platform-matrix.yml` | `Platform matrix` |
| Shared Python / Node launcher tests | `ci.yml` | Existing main and portability jobs |
| Open WebUI Docker smoke | `openwebui-docker-smoke.yml` | `OpenWebUI Docker smoke` |

Job ids inside the main lane follow the same rule (unified 2026-11-08):

| Role | Job id | `name:` |
| --- | --- | --- |
| Path filter (reusable-change-detection) | `changes` | (default) |
| Resolve the dependency SHAs for later jobs (latest main) | `resolve-vendor` | (default) |
| Run the checked-in vendor baseline (`vendor.lock.json`) | `vendor-locked` | `Vendor locked baseline` |
| Verify the vendor lock only | `vendor-lock` | `Vendor lock` |
| Main test matrix | `test` | `pytest (...)` / `unittest (...)` |
| JUnit collector (reusable-junit-identity) | `failure-identity` | (default) |
| Dispatch the vendor refresh | `vendor-dispatch` | `Vendor dispatch` |

Markdown files under `docs/` are lowercase kebab-case (`docs/vendor-automation.md`);
`README.md`, `AGENTS.md`, `CLAUDE.md` and other repository-level files keep
their conventional upper-case names.

📜 The drift check (`tools/ci_status.py --conventions`) reads these tables from
`docs/fleet-conventions.toon` (`naming`); edit both together.

Rules of thumb: file names are lowercase with hyphens (no underscores);
`name:` is a short title-case label; `workflow_run` triggers reference the
`name:` value, so rename both together. Repository-specific lanes keep their
own descriptive names. The parent uses `ci.yml` for the primary suite and both launchers; no separate launcher workflows are required.

Canonical public data is maintained separately in `myon-bioinformatics/myon-bioinformatics.github.io`:

- `profile.json`
- `api/repos.json`
- `projects.json`
- `services.json`

This split keeps data ownership and operational templates independent while still providing one authoritative source per concern.
