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

## 🎯 Ironmate: own role and boundaries

- 🎯 Role: the canonical provider of markup structure (HTML, XML, MathML, SVG, OOXML and more): generation, parsing, normalization, conversion, structural validation and serialization; XML observation, extraction, interchange, editing and comparison, including PubMed and JUnit; OPC package relationships and Office identifiers/editability (`ironmate.py`: canonical `xml` / `inspect` / `layout` / `xlsx` CLIs; `ironlib/xml_structure.py`, `ironlib/html_structure.py`, `ironlib/mathml.py`, `ironlib/svg_dsl.py` and format specialists). Not limited to Office documents.
- Shared structured input includes strict JSON and JSON Lines in `ironlib/json_structure.py` (`parse_json`, `iter_jsonl`). Use the native number mode for calculations and preserve original number tokens for lossless interchange. Callers own size budgets, blank-line policy, schemas and domain errors. 📜 TOON originals are read and written only through `parse_toon` / `dump_toon` in the same module (pinned `toon-format/toon-python` under `vendor/toon_format/`): studio save/load files and `xml to-toon` / `from-toon`, where a tree that does not round-trip is refused. Markdown keeps its own grammar.
- 🏷 Consumers take these modules as fixed-SHA vendor copies (`vendor.lock.json`), e.g. PySaiyanWeBoo `vendor/ironlib/html_structure.py` and `vendor/ironlib/mathml.py` (called as `ironlib.*`), TalkCompress `shared/svg_dsl.py`, and `ironlib/xml_structure.py` (bounded XML and OOXML reading) in BrowserTestKit, Err-o-RoadRunner, PySaiyanWeBoo, SciSeqInfSuites and the portfolio. Structure tests live here; consumers keep only their own integration tests.
- ✅ Required when: XML structure or package relationships are inspected, parsed, transformed or edited, or Office output/copied subtrees are affected. Reuse its bounded XML parsing policy; domain semantics and test verdicts stay with their owners. Migrate callers only after the receiving API is verified. When generic markup processing turns up in another repository, consider transferring it here; use-specific processing may stay with its owner.
- 🚫 Not here: UI components and browser embedding (PySaiyanWeBoo), compression and restoration (TalkCompress), browser evidence (BrowserTestKit), static DOM observation (BlueProbe).
