# Actions dependency lockfile verification

The isolated candidate-generation pilot was used to review the first lock and
has been retired. `Validate GitHub Actions` automatically verifies the committed
lock and its onboarded workflows on pull requests, relevant pushes and the
existing daily schedule. It runs both the official online provenance check and
the offline coverage check using the same reviewed installer. Neither check
generates or publishes a new lockfile, and no manual Actions run is needed.

The original pilot evidence is recorded in [run 41441021443](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/41441021443).
To propose a lock change, use the reviewed official generator on a branch,
review the resulting workflow and lockfile together, and let the existing
automatic verification check the proposed pair. Never hand-edit a lock.

## Review before adoption

- Compare each generated action commit with the current reviewed 40-character
  SHA. Investigate any difference before adoption, including transitive actions.
- Inspect repository and owner IDs and the generated workflow diff.
- Parent `scripts/check_action_uses.py` still requires full SHA references with
  version comments for workflows without an adopted lockfile. The integration
  below permits exact version tags only for individually onboarded workflows
  whose dependencies are validated by both the scanner and the official tool.
- Lockfiles do not lock reusable workflow calls, runner images, input versions
  (such as uv `version: latest`), downloaded programs, or container images.
- Reusable workflow calls retain their existing full-SHA pins. The parent/child
  vendor registry and child enrollment remain separate from action dependency locks.
- Only after review should the generated candidate be adopted with a verification
  check and a successful actual run of the onboarded workflow. Artifact generation
  alone does not demonstrate runner-side lockfile enforcement or Dependabot updates.

References:
- https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles
- https://github.com/github/gh-actions-lock/tree/04b7a1a4d00b339dd3ff903bb4d78d4066b2bac7

## Historical adoption (retired)

The separate wrapper test lane and its sole adopted lockfile were retired in favor of the primary `ci.yml` full pytest/JUnit lane. The official generator experiment below is historical; no live workflow currently adopts its generated lock. Full-SHA pin checking and the lock parser/generator regression tests remain available.


The generated lockfile from successful pilot run 41441021443 is adopted for
`workflow-wrapper-tests.yml` only. Its three action commits match the previously
reviewed full SHAs. The workflow uses the exact version tags recorded by that
machine-generated lockfile. Lock-only changes also trigger its Python 3.15 test run. The main Python workflow covers the wrapper across 3.11–3.15.

`scripts/check_action_uses.py` accepts tagged actions only when that exact
reference is recorded for that exact workflow in `actions.lock`. All other
workflows and child templates retain the full-SHA and release-comment policy.
Reusable workflow references cannot use the action-lock exemption.

The stdlib scanner accepts only the official v0.0.3 YAML formatting observed in
the generated artifact. Unsupported formatting, duplicate keys, missing records,
invalid commit/ID values and unknown versions fail closed. Regenerate with the
reviewed official tool; do not hand-edit the lockfile. A future generator/schema
change may require updating this deliberately restricted reader.

Online audit checks each locked dependency's release commit, repository ID and
owner ID, including recorded transitive dependencies. A mismatch or API error
cannot be waived with `--warn`. The official tool also verifies every onboarded
workflow in CI, checking dependency coverage and upstream provenance; this is
required in addition to the lightweight stdlib audit. The offline audit alone
does not inspect upstream composite-action contents or prove dependency closure.

The first actual onboarded CI run and artifact preservation must succeed before
merging. Dependabot's future lock regeneration remains a separate observation.

## Updating without duplicating settings

The official tool version, annotated tag SHA and underlying commit SHA are held
once in `actions-lock-tool.json`. Both generation and verification call
`scripts/install_actions_lock.py`, which validates that manifest and verifies
the upstream objects before installing the release. Update the three reviewed
source values and the reviewed Linux amd64 binary SHA-256 together in one PR; no repository-variable settings need a separate edit.
The existing verification job is triggered when the manifest or installer changes.

The installer additionally hashes the installed `linux-amd64` executable before
any `gh actions-lock` invocation. A missing binary, digest mismatch, unsupported
platform, or installation failure stops the job. The digest in the manifest was
reviewed from the official immutable v0.4.1 release asset (9,416,866 bytes):
https://github.com/github/gh-actions-lock/releases/tag/v0.4.1 . Git object checks
alone do not authenticate release binary bytes; both gates are required. This
byte pin is not a claim of a reproducible build or independent source attestation.
