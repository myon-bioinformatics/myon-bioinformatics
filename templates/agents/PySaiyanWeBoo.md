# Repository guidance

<!-- Every myon-bioinformatics repository's AGENTS.md opens with this common head, written in the parent's AGENTS.md;
     its own 🎯 section follows. Each child's whole file is written in the parent as templates/agents/<Repo>.md and
     locked by the child (vendor.lock.json, follows main): change it there, never in the child. -->

## Scope

- Read the relevant documentation, source, and existing workflows before changing anything.
- Keep changes scoped to the request. Do not refactor unrelated code or upgrade dependencies without an explicit request.
- Preserve existing CI, deployment, and GitHub Pages configuration unless the task specifically requires a change.
- For review-only requests, report findings without editing files, creating commits, or opening a pull request unless implementation is requested.
- This repository's own rules and responsibility boundaries are its 🎯 section below, written in the parent with the rest of this file. Do not add a local override.

## Workflow changes

- When modifying `.github/workflows/`, ensure actionlint passes.
- Quote YAML scalar values that contain `: ` or special characters.
- Do not broaden workflow permissions or alter deployment settings without a clear need.
- Prefer reusable workflows from `myon-bioinformatics/myon-bioinformatics/.github/workflows/` when a shared workflow already covers the requirement.

## Shared data

- Do not duplicate profile, repository, project, or public endpoint facts when a canonical source already exists.
- Canonical public data lives in `myon-bioinformatics/myon-bioinformatics.github.io` (`profile.json`, `api/repos.json`, `projects.json`, `services.json`).
- Repository-specific configuration may override shared defaults only when the difference is intentional and documented.

## Validation and delivery

- Run the smallest relevant checks already supported by the repository.
- Push to `main`, or merge your pull request, once its checks pass; no separate approval is needed.
- Keep one open pull request toward `main` per repository: merge the others into its branch, then merge it once.
- 監査などのイシューは、PR1本で終わる大きさに分けて立て、閉じる条件をチェックリストで書く。
- 方針の判断が要る項目はイシューに残さず、myon への質問にする。
- 閉じる条件が全部済んだら、根拠（PR番号など）を添えて閉じる。
- In each PR, summarize the change, verification performed, and any known limitations.

## Fleet rules

The parent's [AGENTS.md](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/AGENTS.md) and [small-runtime principles](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md) bind every repository: declarative CI (宣言型CI以外NG), specialist reuse, CI composition and delegation, Python import order, queue and worker boundaries, acquisition and evidence handoff, bounded parallelism. Read the relevant section before changing CI, placement or tests. Each repository's role is one row of the [30-repository responsibility table](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/fleet-records.md#30%E3%83%AA%E3%83%9D%E3%82%B8%E3%83%88%E3%83%AA%E3%81%AE%E5%BD%B9%E5%89%B2%E3%81%A8%E9%81%A9%E7%94%A8%E6%9D%A1%E4%BB%B6).

## RFP: cross-repository capability reuse and handoff

Apply [Responsibility-First Placement (RFP)](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#responsibility-first-module-placement-rfp) before implementing a feature or fulfilling a natural-language request.

1. Decompose the requested outcome into capabilities, inputs, outputs, constraints and acceptance checks.
2. Search relevant public, non-archived sibling repositories for *real* implemented APIs, source, tests and callers. Record their revisions; names, plans and unmerged PRs are not proof of availability.
3. Identify the canonical owner of each capability. Reuse or extend that API, keeping specialized adapters at their proper consumer boundary; do not recreate shared algorithms locally.
4. Where functionality overlaps, migrate verified consumers, imports, CLI and CI to the chosen owner and delete obsolete copies/aliases. Never retain both old and new APIs, import paths, CLI spellings or `sys.modules` registrations merely to maintain fleet compatibility; fix all callers instead, including follow-up failures. Do not add extra dependencies or wrappers for the transition. Preserve legitimate format, input and integrity checks.
5. Validate actual integration, negative inputs and provenance, respecting fixed SHA, subtree and evidence contracts.

For every feature PR, include a concise **RFP / responsibility placement** note: requested capability, canonical owners/API links and revisions, reused vs. missing work, duplicates retired, consumer/tests checked and unverified limitations. Leave enough detail for the next AI to continue without rediscovering or reimplementing the same function.


## Portable rich Markdown (HTML and rich terminals)

Apply the [portable rich Markdown policy](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#portable-rich-markdown-html-and-rich-terminals) whenever producing or consuming rich documents, figures or interactions. Keep Markdown + TOON and provider-owned semantic data independent of the display target. Prefer current HTML Living Standard / standard Web APIs, native terminal capabilities, and existing sibling APIs over custom CSS/JS, terminal engines or duplicate renderers. Extend only the responsible upstream owner for missing generic capabilities; preserve meaningful text and operations when a target lacks a visual feature. Verify actual HTML and terminal projections and semantic round trips, not pixel equivalence or unsupported behavior.

## 🎯 PySaiyanWeBoo: own role and boundaries

- 🎯 Role: pages and shared UI assembled from Python (`pysaiyanweboo.py`: `render_document`, `page_document`, `repository_diagnostics_page`, `guide_site`).
- ✅ Required when: diagnostics or metrics are shown on an existing screen. A new public page is never required.
- 📏 Reusable supporting modules live in `pswlib/`; keep `pysaiyanweboo.py` standalone, without mandatory imports of optional providers. Grow the Python side rather than adding `.js`, `.mjs`, `.cjs` or `.css` files. No tracked `examples/` or standalone demo/report scripts: compose reports from canonical providers in existing workflows and their regression tests, with test inputs only in `tests/fixtures/`. No old-path compatibility modules.
- 🏷 Treat every destination in `vendor.lock.json` as a fixed-SHA provider copy: edit its declared source in the owning repository and use the existing vendor sync. The lock is the authoritative list, including this generated `AGENTS.md`; do not maintain a second list here.
- 📦 The checked-in `workbench/studio.js` and `workbench/style.css` are generated distribution assets, not authored UI modules. Keep the distribution and regenerate the pair from `workbench_static_assets()` (CSS through `workbench_css()`); never hand-edit them. The existing `tests/test_workbench_distribution.py` checks byte equality.
- 📜 Keep `vendor/crunch-code-LICENSE` with the adapted `sfx.js` primitives. It is the tracked MIT notice for the extraction from `balaena01/crunch-code` at `ace2f05c45c03162a3ccb73d67b9f8a412a8be68`, not a separately auto-synced vendor input. Update the notice and provenance together if the extraction changes.
- 🚫 Not here: generic markup structure generation, validation or serialization (Ironmate), asset bundling, runtimes, plotting engines (DRAgoWing), static DOM observation (BlueProbe), browser verification (BrowserTestKit).
