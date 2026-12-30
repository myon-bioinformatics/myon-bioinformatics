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

## 🎯 DRAgoWing: own role and boundaries

- 🎯 Role: figures, axes, units, legends, labels, annotations, layout and visual tracking of graphs, execution paths, trends and spatial trajectories (`dragowing.py`: `graph_figure`, `graph_lane_positions`, `series_figure`, `matrix_figure`, `bar_figure`, `spatial_figure`; specialists in `dragolib/`), the owner of `dragolib/static_svg.py`, its own standard-library static SVG renderer for Plotly-format figure JSON that every repository locks from here (full Plotly operations plus DRAgoWing's own extras; no Kaleido or Chrome), and the owner of `dragolib/png.py`, the stdlib PNG/APNG stand-in that consumers lock from here.
- ✅ Required when: interpreted graphs or numbers are shown.
- 🚫 Not here: relation strength or critical-path judgments, physical/numerical simulation, duplicated coordinate/curve solvers (taken as input), document parsing or page assembly (Ironmate/markdown/PySaiyanWeBoo as appropriate).

### Spatial figures and time-varying scenes

- Use SSIS's canonical `ssislib/spatial_paths.py` for compact geometric definitions (anchors, offsets, straight lines, polygons, Bézier curves and supported circles/ellipses); use the existing PythDRagoras/SSIS/FFSS numerical APIs when their roles fit. Do not duplicate their mathematics or infer unobserved samples just for a figure. DRAgoWing owns the figure contract and presentation, not only the final drawing call.
- Prefer one shared 2D/3D coordinate scene: fixed geometry (e.g. an inclined flow channel) defined once, with an optional explicit validity interval, and moving entities (water/noodles, particles, linked bodies) identified across frames by their coordinates/paths and observations. Keep the spatial axes and camera separate from the progression axis; retain the reference geometry while advancing moving entities. Do not create per-frame cross-section renderers when a shared scene suffices. A cross-section is optional when it conveys distinct information.
- Accept explicit progression values, ordering, labels and units (seconds, simulation steps, turns, rounds, or other domain units); do not infer physical seconds from frame index or playback delay. Reuse existing state/transition and player contracts (including QueRyu and PySaiyanWeBoo where applicable), not a separate clock, scheduler or player. Preserve missing observations, stable entity identity and the meaning of state/transition boundaries.
- Present velocity, flow rate, accumulated quantity and other observations with distinct units and legends; do not treat them as interchangeable. Keep caller-supplied values and provenance intact. In portable Markdown/TOON, hand off compact figure data instead of pushing per-figure calculation or drawing logic into the manuscript parser. Use the existing Plotly host for interactive 3D and meaningful static/text projections where supported; do not claim pixel-equivalent or dynamic 3D support where the renderer cannot provide it.
- When implementing this direction, verify static geometry across updates, the ordering and identity of moving observations, nonuniform time/step values, missing values, units/legend, pause/seek/replay and the supported output targets. Prefer the reusable primitives and minimal extensions, not literal recreation of the illustrative scene.
