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

## 🎯 TalkCompress: own role and boundaries

- 🎯 Role: reversible ordered history and self-contained JSON transport, with real token measurement (`talkcompress.py`: `make_update`, `apply_update`, `replay_updates`, `pack_json`, `measure_snapshot_matrix`).
- ✅ Required when: the full cost including envelopes is measured and recovery can be checked.
- 📏 `talkcompress.py` delegates and never implements a second codec. Keep the minimal pinned file set for each capability, not a whole checkout or an unused vendor dependency.
  - `RulePeerCodec/snapshot_delta.py`: exact UTF-8 full/delta encoding, verified replay of an explicitly ordered digest manifest, packet limits. No CI vocabulary, graph semantics, storage, cache policy, network I/O, checkpoint scheduling or repository discovery.
  - `RulePeerCodec/json_lexicon.py`: the JSON lexical dictionary and reversible transforms; `json_packet.py` composes a self-contained envelope and chooses it only on measured saving. No second dictionary or JSON codec.
  - `RulePeerCodec/session_cost.py`: setup, framing, resend and message cost. `talklib/snapshot_session.py` evaluates snapshot sequences through the existing codecs and accounting. `talklib/tokenizer.py` is the real tokenizer provider; estimates stay in TokenCostHeuristic.
  - `shared/hist_state.py` and `shared/keep_check.py` are natural-language summary/retention checks. They cannot certify original-byte recovery.
- 📏 Before moving or renaming a source, inventory live imports, CLI, sparse vendor file lists, locks, docs, tests and workflows; move the consumers to the single canonical implementation with reviewed pins, then remove superseded implementations, launchers, aliases and old contract tests. Keep original research evidence and verified historical pins. Reuse xprobe's relocation and fault-detection machinery in tests. Require isolated imports, exact roundtrip, negative tests and Python 3.12/3.15 parity.
- 🏷 `shared/svg_dsl.py` is a fixed-SHA vendor copy of Ironmate's `ironlib/svg_dsl.py` (DSL structure, normalization, validation); TalkCompress keeps SVG rendering, L3 and fidelity on top of it.
- 🚫 Not here: generic markup structure (Ironmate), graph structure and conformance (ONTO), fleet history, identity and manifests (parent), execution receipts (NagoyAction), cache and storage (CaChereCyCle), retrieval (QueRyu), generic negative probes (xprobe), failure diagnosis (Err-o-RoadRunner).
