# Cross-repository use cases and verification status

Records the roles of the 23 public, non-archived repositories observed on 2026-10-21.
Following the 3 in the previous wave, the remaining 20 were also advanced to implementation or offline verification using existing inputs and outputs.
This does not mean every command, live service, or automatic connection is complete. Manual bridging and unconfirmed scope are recorded too.

Machine-readable observations are in the [TOON block below](#machine-readable-observations), read through Ironmate's `parse_toon` (`vendor/json_structure.py`),
and the tests and connection evidence for reproducing them are in the [verification record](cross-repository-verification-20261021.md).
README blobs and measured verification results are **historical observations** from 2026-10-21, not fresh results. `observed_head` records the revision observed then. The QueRyu CLI command was independently refreshed on 2026-12-04 at the fixed SHA in `entrypoint_source_sha`; no previous measurement or verification count was rewritten.

## Use cases and connections

Working directory, dependencies, and input conditions follow each README. `<...>` stands for user input.
Running DRAgoWing as a module assumes the parent-directory layout described in its README.

| Repository | When to use | Entry point | Connection and scope |
| --- | --- | --- | --- |
| [Aoi](https://github.com/myon-bioinformatics/Aoi/blob/main/README.md) | Select child projects' Python sources and survey how dependencies are used | `python -S scripts/survey_third_party.py --match 'blueprobe/*' --list` | Keeps dependency declarations and local names from all roots, and passes the selected sources to the existing survey |
| [ascii_artist](https://github.com/myon-bioinformatics/ascii_artist/blob/main/README.md) | Draw processing relationships in a terminal or text report | `diagram(...) / render_diagram(...)` | Formats a selected execution plan into a lightweight text diagram |
| [BlueProbe](https://github.com/myon-bioinformatics/BlueProbe/blob/main/README.md) | Record structure and unextracted parts from fetched HTML | `blueprobe.py / HtmlSource / inspect_queryu_cache` | Takes QueRyu's selected cache as observation input |
| [browser-test-kit](https://github.com/myon-bioinformatics/BrowserTestKit/blob/main/README.md) | Carry page/environment target selection through comparison and summary | `scripts/app_comparison.py / scripts/app_digest.py --list` | Calls Ironmate's selection API and does not decode out-of-scope PNGs |
| [cli_args](https://github.com/myon-bioinformatics/cli_args/blob/main/README.md) | Share argument validation and dry-runs of planned execution | `python -S examples/run_cli.py --format json --dry-run -- git status --short` | Passes selected targets explicitly to existing commands |
| [DRAgoWing](https://github.com/myon-bioinformatics/DRAgoWing/blob/main/README.md) | Select saved results by ID, column, and condition and display them | `python -m dragowing <DIR> --out <OUT> --id <ID>` | Passes selected results to the existing HTML view and its own Markdown report. An additional web-ui adapter is unverified |
| [Err-o-RoadRunner](https://github.com/myon-bioinformatics/Err-o-RoadRunner/blob/main/README.md) | Collect stderr, exit codes, and JUnit only on failure | `python3 -S triage.py digest <artifacts.zip> --limit 5` | Passes selected failure evidence together with ghi run/job identifiers |
| [flutter_navigation_basic](https://github.com/myon-bioinformatics/flutter_navigation_basic/blob/main/README.md) | Extract screen responsibilities, reachability, and unclassified states | `python -S python/pattern_responsibility_audit.py --pattern '00?' --json --check` | Narrows the ID/state/responsibility display after auditing all 198 items. Keeps overall errors and the check result |
| [gh_identity](https://github.com/myon-bioinformatics/gh_identity/blob/main/README.md) | Check the checkout, Git/gh availability, and target PR/SHA/CI | `gh_identity.capabilities() / git_status() via parent preflight.py` | Uses the parent's adopted ghi to observe Git/gh/Python/token presence and worktree state |
| [Ironmate](https://github.com/myon-bioinformatics/Ironmate/blob/main/README.md) | Select pages and environments and generate image comparison sheets | `python -S browser_matrix.py <ROOT> --page 'flutter-*' --env 'Linux-*' --list` | Receives the same selection from browser-test-kit's comparison and summary |
| [markdown](https://github.com/myon-bioinformatics/markdown/blob/main/README.md) | Round-trip convert and diff only the needed conversion cases | `python -S -m scripts.converter_contract_audit --list` | Selects by typed case key and records the partial-evaluation scope in the report |
| [mcp-toolcall-lab](https://github.com/myon-bioinformatics/MAKIMONO/blob/main/README.md) | Select offline fixtures by name and replay them | `python -m mcp_toolcall_lab.prompt_experiment replay --list` | Uses a shared selection for both replays; listing does no loading, replay, or output |
| [myon-bioinformatics](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/README.md) | Keep checking use cases, entry points, connections, and verification status | `python -S tools/preflight.py --root . --require git --python-min 3.11` | Adds yourself's OS/Python JSON to the adopted ghi prerequisite check, and records use cases, implementation, and verification in this list |
| [myon-bioinformatics.github.io](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/blob/main/README.md) | Import verified lab public exports into tool links with publication IDs | `python -S scripts/import_lab_pages.py --source <EXPORT>` | Browsed from the existing Tools & Demos. Listing in project search needs manual curation of projects.json |
| [NagoyAction](https://github.com/myon-bioinformatics/NagoyAction/blob/main/README.md) | Check defined processing with doctor/show before running | `python nagoyaction.py doctor <pipeline.toml>` | Checks ghi/yourself environment observations first, then separately detects pipeline-specific gaps with doctor |
| [nvd_nist_known_vulns](https://github.com/myon-bioinformatics/nvd_nist_known_vulns/blob/main/README.md) | Fetch CVE information for an explicit CPE and version | `python nvd_nist_known_vulns.py --cpe '<CPE23>'` | Uses the entry point that matches by explicit CPE. The caller provides the package→CPE mapping; CVEs are never concluded from a package name alone |
| [PythDRagoras](https://github.com/myon-bioinformatics/PythDRagoras/blob/main/README.md) | Compare condition candidates and keep counterexamples | `pythdragoras.py / littlebit_approx.py` | Evaluates condition candidates from selected result data |
| [QueRyu](https://github.com/myon-bioinformatics/QueRyu/blob/main/README.md) | Select caches by group/key/time and share them | `python queryu.py share --cache <CACHE> query --group <GROUP>` | Passes the selected cache to BlueProbe without refetching |
| [SakAnalytics](https://github.com/myon-bioinformatics/SakAnalytics/blob/main/README.md) | Build metrics from observation JSONL and a config | `python sakanalytics.py --games <JSONL> --config <TOML> --out <OUT>` | Aggregates selected observations according to a generic config |
| [search_seq_including_spaces](https://github.com/myon-bioinformatics/SciSeqInfSuites/blob/main/README.md) | Select sequence candidates by format, compression extension, and name | `python -S sequence_tool.py discover <ROOT> --format fasta --pattern 'sample*'` | Passes candidate JSON to the existing read, validate, and analyze commands |
| [web-ui](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/main/README.md) | Reuse shared UI and HTML generation for report screens | `from web_ui import render_document` | Displays selected tables, graphs, and reports in a single HTML page |
| [xprobe](https://github.com/myon-bioinformatics/xprobe/blob/main/README.md) | Find files, Python symbols, and settings by rules | `python -S xprobe.py --symbols <ROOT> --symbol-pattern '*Adapter' --brief` | Discovers candidates statically, distinct from runtime registration or full proof of behavior |
| [yourself](https://github.com/myon-bioinformatics/yourself/blob/main/README.md) | Check observed OS, Python, and runner values | `python -S yourself.py --format json` | Passes collect()'s OS/runtime JSON to the parent preflight, discarding host and directory |

## Implementations added this time

- [Aoi #110](https://github.com/myon-bioinformatics/Aoi/pull/110): adds `--match`, `--exclude`, and `--list` to the existing dependency survey. Local modules outside the selection are still classified as local, and dependency declarations reference all roots. 8 tests pass. Listed 34 blueprobe paths with `python -S`. The scope of other inventories and shrink generation is unchanged.
- [Flutter #217](https://github.com/myon-bioinformatics/flutter_navigation_basic/pull/217): adds `--pattern`, `--status`, and `--owner` to the existing audit. All 198 items are still audited and errors/receipt are kept; only the display is narrowed. 34 tests pass, and the output and exit values of 4 default CLI cases match the pre-change ones. `--check` still fails when an excluded ID is missing.
- [Parent #131](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/131): a [prerequisite check](preflight.md) connecting the adopted ghi and yourself JSON. 3 related tests, a real `python -S` connection, and the existing stdlib smoke pass. The fix rejecting deep JSON with exit 2 was also independently rechecked. The parent's full test suite: 1294 passed, 64 skipped, 50 subtests passed.

Each implementation was independently reviewed by a separate agent. Feature CI and the final head were checked, and all 3 were merged to main.
A Copilot automatic review that hit a service error is not treated as a successful review. Vendor locks, registrations, and workflow permissions are unchanged.

## Use cases confirmed with existing entry points

QueRyu→BlueProbe→SakAnalytics, PythDRagoras's saved-result comparison, and DRAgoWing's own Markdown report ran with existing inputs and outputs.
These 5 pass 190 tests. ascii_artist's text diagrams, cli_args's explicit argv, failure digests, static symbol search, sequence candidates through analysis, and web-ui's HTML generation were also confirmed.
Details, pinned heads, test selections, input provenance, and limits are in the verification record and JSON.

The portfolio import works as tool links with publication IDs. Project search cards rely on manual curation of `projects.json`; automatic registration from the importer is not implemented.
For NVD, explicit CPEs and offline basic processing were confirmed; automatic CPE inference from package names and real CVE applicability decisions are not done.

## Previous wave merges

| Implementation | Merge commit on main | Feature CI passed | Default skips |
| --- | --- | --- | --- |
| browser-test-kit #110 | [b353700](https://github.com/myon-bioinformatics/BrowserTestKit/commit/b35370057de2d21e0306629787ad3d6668847fee) | 23 | 0 |
| mcp-toolcall-lab #148 | [8a60c11](https://github.com/myon-bioinformatics/MAKIMONO/commit/8a60c116237ede6deeeafbf4bea16e5b3f8845ee) | 8 | 0 |
| markdown #117 | [0c818f1](https://github.com/myon-bioinformatics/markdown/commit/0c818f116659adebaa2d4042d3b356e5f3094f14) | 24 | 2 |

The previous wave checked 64, 57, and 25 related tests respectively, plus the post-merge tree and real commands. The connection to Ironmate's comparison and summary was completed in browser-test-kit #110, so the same implementation is not added again.

## Merge record for this time

| Implementation | Merge commit on main | Feature CI passed | Default skips |
| --- | --- | --- | --- |
| Aoi #110 | [cadc40a](https://github.com/myon-bioinformatics/Aoi/commit/cadc40a4a52eb0165fb98543a089fcfaab5f3359) | 18 | 1 |
| Flutter #217 | [eed4780](https://github.com/myon-bioinformatics/flutter_navigation_basic/commit/eed47808c22282adb54a20b788c64dab4cfa2022) | 13 | 13 |
| Parent preflight #131 | [611e127](https://github.com/myon-bioinformatics/myon-bioinformatics/commit/611e127b38001be4aab5425e259575a8420d2ab6) | 15 | 1 |

The merged trees match the trees of the independently reviewed heads. After merging, the related tests (Aoi 8, Flutter 34, preflight 3) and real commands were rechecked. For Aoi, the listing of 34 paths matched the survey selection count, and the existing full evidence check passed. Flutter kept all 198 items with 0 errors even when displaying 2. preflight accepted real yourself JSON, met the Git/Python requirements, and showed the supplied receipt as unverified.

After #131, parent main received an automatic update touching only 2 statistics image files, [94218fa](https://github.com/myon-bioinformatics/myon-bioinformatics/commit/94218fa5c4f0f2585fbd306435545a00ba5766f8). This verification record is based on the tree after that update and keeps the image update. For Aoi and Flutter, main and unresolved review threads were also rechecked right before merging.

## Machine-readable observations

One TOON document (`cross-repository-use-cases/1`), the data model of the former `cross-repository-use-cases.json`: read with `parse_toon` and write with `dump_toon` from the locked Ironmate `vendor/json_structure.py`.

```toon
schema: cross-repository-use-cases/1
observed_date: 2026-10-21
scope: 23 observed public non-archived repositories; repository search and visibility checks; no vendor enrollment or pin promotion
entries[23]:
  - repository: myon-bioinformatics/Aoi
    stage: 実行前確認
    use_case: 子プロジェクトのPythonソースを選び依存の利用面を調べる
    entrypoint: python -S scripts/survey_third_party.py --match 'blueprobe/*' --list
    connection: 全rootの依存宣言とlocal名を維持して選択ソースを既存surveyへ渡す
    status: integrated
    verification: 8 focused tests passed before and after merge; 34 listed paths equal survey selection; full committed inventory check passed; all five Python CI versions and JUnit collector passed
    readme_blob: 338a3884bd5a027c977821e3cb960c37d84629bf
    source_url: "https://github.com/myon-bioinformatics/Aoi/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/Aoi/pull/110"
    limitations: Only dependency survey is scoped; shrink generation and other inventories are unchanged.
    merge_commit: cadc40a4a52eb0165fb98543a089fcfaab5f3359
    observed_head: cadc40a4a52eb0165fb98543a089fcfaab5f3359
    focused_tests_passed: 8
    functional_checks_succeeded: 18
    functional_checks_skipped: 1
    independent_review: no_remaining_findings_final_remote_tree_verified
    copilot_review: service_error_no_code_review
  - repository: myon-bioinformatics/ascii_artist
    stage: 文字による図示
    use_case: 端末やテキスト報告に処理関係を描く
    entrypoint: diagram(...) / render_diagram(...)
    connection: 選択した実行計画を軽量な文字図へ整形する
    status: validated_existing
    verification: selected three-step plan rendered and JSON roundtrip preserved
    readme_blob: c0cbc23720f1f92f7ac5f79d3c8bdc76c7902a39
    source_url: "https://github.com/myon-bioinformatics/ascii_artist/blob/main/README.md"
    observed_head: d5bb656df3ecb71beee45532562e5fad8eecd90c
    focused_tests_passed: 39
    limitations: Caller constructs diagram nodes/edges; no automatic pipeline parser.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/BlueProbe
    stage: 観測
    use_case: 取得済みHTMLから構造と未抽出箇所を記録する
    entrypoint: blueprobe.py / HtmlSource / inspect_queryu_cache
    connection: QueRyuの選択キャッシュを観測入力へ渡す
    status: validated_existing
    verification: verified selected QueRyu cache observed offline; NPB extraction validated
    readme_blob: 286e14a9232691c4f446db91556ad53492edd867
    source_url: "https://github.com/myon-bioinformatics/BlueProbe/blob/main/README.md"
    observed_head: b1f138ef06f40c81c61adfb02092e7531ef984ef
    focused_tests_passed: 24
    limitations: Saved c001 fixture input; no new acquisition or browser run.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/browser-test-kit
    stage: 比較・要約
    use_case: ページ・環境の対象選択を比較と要約まで通す
    entrypoint: scripts/app_comparison.py / scripts/app_digest.py --list
    connection: Ironmateの選択APIを呼び、対象外PNGをデコードしない
    status: integrated
    verification: "64 focused tests, actionlint, real Ironmate stdlib integration and final functional CI passed"
    readme_blob: 9e09f55ca5a514d1a9e96d405a386c25769499f6
    source_url: "https://github.com/myon-bioinformatics/BrowserTestKit/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/BrowserTestKit/pull/110"
    merge_commit: b35370057de2d21e0306629787ad3d6668847fee
    functional_checks_succeeded: 23
    functional_checks_skipped: 0
    independent_review: no_remaining_findings_final_remote_blobs_verified
    copilot_review: service_error_no_code_review
  - repository: myon-bioinformatics/cli_args
    stage: 入力・実行
    use_case: 引数検証と実行予定のdry-runを共通化する
    entrypoint: python -S examples/run_cli.py --format json --dry-run -- git status --short
    connection: 選択した対象を既存コマンドへ明示的に渡す
    status: validated_existing
    verification: spaced target argv preserved under dry-run; executed=false; 1 test skipped
    readme_blob: ac2544fb3e3e5e51c23b20c2316de6c4db2eee19
    source_url: "https://github.com/myon-bioinformatics/cli_args/blob/main/README.md"
    observed_head: 761f7347566abb061e954167f1fe9e7c6dadc2f6
    focused_tests_passed: 17
    limitations: Explicit argv bridge; no subprocess executed in the smoke.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/DRAgoWing
    stage: 可視化
    use_case: 保存結果をID・列・条件で選んで表示する
    entrypoint: python -m dragowing <DIR> --out <OUT> --id <ID>
    connection: 選択結果を既存HTML表示と独自Markdown報告へ渡す。追加web-ui adapterは未検証
    status: validated_existing
    verification: c001 selected P1 HTML/native-stdlib parity; actual custom Markdown produces 51 reports under -S
    readme_blob: 4f0abe73df8f88e3fadf2bfd016871f1670ee4d2
    source_url: "https://github.com/myon-bioinformatics/DRAgoWing/blob/main/README.md"
    observed_head: 4b2826e21b049c5ac026653c5c8d23e0c4693cea
    focused_tests_passed: 8
    limitations: Markdown report path verified; an extra web-ui adapter was not implemented or tested.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/Err-o-RoadRunner
    stage: 失敗調査
    use_case: 失敗時だけstderr・終了コード・JUnitをまとめる
    entrypoint: python3 -S triage.py digest <artifacts.zip> --limit 5
    connection: 選んだ失敗証跡をghiのrun/job識別子と一緒に渡す
    status: validated_existing
    verification: selected ZIP failure digest retains supplied run_id/job_id/head_sha; expected exit 1
    readme_blob: 852ff549a35ae77cb9470792dc3e608f44768b4a
    source_url: "https://github.com/myon-bioinformatics/Err-o-RoadRunner/blob/main/README.md"
    observed_head: f43159e25727537192dd2e5d57743e14dbfe84ea
    focused_tests_passed: 11
    limitations: Caller supplies receipt identity; digest does not fetch or verify GitHub identity.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/flutter_navigation_basic
    stage: 画面監査
    use_case: 画面の責務・到達性・未分類状態を抽出する
    entrypoint: python -S python/pattern_responsibility_audit.py --pattern '00?' --json --check
    connection: 全198件監査後にID・状態・責務の表示を絞る。全体のerrorsとcheck合否を保持する
    status: integrated
    verification: 34 focused tests passed; four default CLI modes byte-identical; excluded missing ID still fails check
    readme_blob: 8511cd64d065a32000b27f15b8ac3d44f71ff627
    source_url: "https://github.com/myon-bioinformatics/flutter_navigation_basic/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/flutter_navigation_basic/pull/217"
    merge_commit: eed47808c22282adb54a20b788c64dab4cfa2022
    functional_checks_succeeded: 13
    functional_checks_skipped: 13
    independent_review: no_remaining_findings_final_remote_tree_verified
    copilot_review: service_error_no_code_review
    observed_head: eed47808c22282adb54a20b788c64dab4cfa2022
  - repository: myon-bioinformatics/gh_identity
    stage: 前提条件確認
    use_case: checkout・Git/gh有無・対象PR/SHA/CIを確認する
    entrypoint: gh_identity.capabilities() / git_status() via parent preflight.py
    connection: 親の採用済みghiでGit/gh/Python/tokenの存在とworktree状態を観測する
    status: validated_existing
    verification: Real adopted ghi used by python -S preflight; current upstream source reviewed; no vendor pin changed
    readme_blob: 0cb68c0e01aaf5e9f5087ba9bbfc71fc20da4c86
    source_url: "https://github.com/myon-bioinformatics/gh_identity/blob/main/README.md"
    observed_head: d292823fba2723036ae09a2efd56d9654e97335d
    runtime_blob: 4649b64d103cac838cef6df6ad77efca30f3bc97
    limitations: "Token presence is not authentication/permissions; runtime uses the existing adopted pin, not upstream main."
  - repository: myon-bioinformatics/BrowserTestKit
    stage: 成果物変換
    use_case: ページ・環境を選んで画像比較シートを生成する
    entrypoint: python -S -m btklib.browser_matrix <ROOT> --page 'flutter-*' --env 'Linux-*' --list
    connection: browser-test-kitの比較・要約から同じ選択を渡す
    status: integrated
    verification: "Prior wave: 64 consumer tests plus actual Ironmate stdlib comparison/digest passed; remote merge rechecked"
    readme_blob: 88719ff18c8634735ea7617513a38712f99a1dfa
    source_url: "https://github.com/myon-bioinformatics/Ironmate/blob/main/README.md"
    observed_head: e77d2a3f7b66f37c899832b261450b2bcd29f3dc
    implementation_pr: "https://github.com/myon-bioinformatics/BrowserTestKit/pull/110"
    merge_commit: b35370057de2d21e0306629787ad3d6668847fee
    limitations: "Implementation lives in BrowserTestKit; use its current btklib.browser_matrix module. Prior test and merge evidence below/above is historical, not a new execution of the current entrypoint."
  - repository: myon-bioinformatics/markdown
    stage: 比較・整形
    use_case: 必要な変換ケースだけ往復変換・差分比較する
    entrypoint: python -S -m scripts.converter_contract_audit --list
    entrypoint_source_sha: 75b2309a577b86e6785f90770af4c9b35002bb3c
    entrypoint_checked_at: 2026-12-05
    limitations: "Current entrypoint and schema 4 inspected at the cited commit; original implementation PR, test counts and verification below are historical evidence, not a new CI result."
    connection: 種別付きcase keyで選択し、部分評価の範囲を報告へ残す
    status: integrated
    verification: "25 focused tests, standalone CLI/default JSON compatibility and final functional CI passed"
    readme_blob: 436faa95a5c18ba2622e44da1c858d035d504f7d
    source_url: "https://github.com/myon-bioinformatics/markdown/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/markdown/pull/117"
    merge_commit: 0c818f116659adebaa2d4042d3b356e5f3094f14
    functional_checks_succeeded: 24
    functional_checks_skipped: 2
    independent_review: no_remaining_findings_final_remote_blobs_verified
    copilot_review: service_error_no_code_review
  - repository: myon-bioinformatics/mcp-toolcall-lab
    stage: 実験選択
    use_case: offline fixtureを名前で選んで再生する
    entrypoint: python -m mcp_toolcall_lab.prompt_experiment replay --list
    connection: 両replayで共通選択を使い、一覧時は読込・再生・出力をしない
    status: integrated
    verification: "57 focused tests, standalone CLI/default compatibility and final functional CI passed"
    readme_blob: 01e8fda732cf838b68a5680528b36b2f8d311076
    source_url: "https://github.com/myon-bioinformatics/MAKIMONO/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/MAKIMONO/pull/148"
    merge_commit: 8a60c116237ede6deeeafbf4bea16e5b3f8845ee
    functional_checks_succeeded: 8
    functional_checks_skipped: 0
    independent_review: no_remaining_findings_final_remote_blobs_verified
    copilot_review: service_error_no_code_review
  - repository: myon-bioinformatics/myon-bioinformatics
    stage: 横断管理
    use_case: 用途・入口・接続先・検証状態を継続して照合する
    entrypoint: python -S tools/preflight.py --root . --require git --python-min 3.12
    connection: 採用済みghiの前提確認にyourselfのOS/Python JSONを添え、用途・実装・検証を本一覧へ残す
    status: integrated
    verification: "3 focused preflight tests; 1294 full tests plus 50 subtests passed, 64 skipped; existing stdlib runtime smoke passed; independent review passed"
    readme_blob: 41b562b6dc3c9810a4e5fdb95338c6b5823215bc
    source_url: "https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/README.md"
    implementation_pr: "https://github.com/myon-bioinformatics/myon-bioinformatics/pull/131"
    limitations: Only explicitly requested prerequisites determine ready; no application steps run.
    merge_commit: 611e127b38001be4aab5425e259575a8420d2ab6
    functional_checks_succeeded: 15
    functional_checks_skipped: 1
    independent_review: no_remaining_findings_final_remote_tree_verified
    copilot_review: service_error_no_code_review
    observed_head: 94218fa5c4f0f2585fbd306435545a00ba5766f8
  - repository: myon-bioinformatics/myon-bioinformatics.github.io
    stage: 公開導線
    use_case: 検証済みlab公開exportを出版ID付きのツール導線へ取り込む
    entrypoint: python -S scripts/import_lab_pages.py --source <EXPORT>
    connection: 既存Tools & Demosから閲覧する。プロジェクト検索への登録はprojects.jsonの手動curationが必要
    status: validated_existing
    verification: "allowlisted lab import, publication identity and portal links passed"
    readme_blob: 29e862c1d21bdcb17d67ad5e25c181fc66a1b1c4
    source_url: "https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/blob/main/README.md"
    observed_head: e2e4c70639c4b1c3ab8962d2760308f7470342b4
    focused_tests_passed: 12
    limitations: Importer does not update projects.json or the project search index; cards remain curated.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/NagoyAction
    stage: 実行計画
    use_case: 定義済み処理を実行前にdoctor/showで確認する
    entrypoint: python nagoyaction.py doctor <pipeline.toml>
    connection: ghi/yourselfの環境観測を先に確認し、別途doctorでpipeline固有の不足を検出する
    status: validated_existing
    verification: doctor tests passed; Aoi c001 offline doctor correctly returned 1 for missing cached fetch manifests
    readme_blob: 6cd163dc1370cce8194d2699fab583123d81abe4
    source_url: "https://github.com/myon-bioinformatics/NagoyAction/blob/main/README.md"
    observed_head: 4c89c4a89454acb816e20145c8892717b874644f
    focused_tests_passed: 3
    limitations: Environment preflight and project doctor remain separate commands; no pipeline steps executed.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/nvd_nist_known_vulns
    stage: 依存情報照合
    use_case: 明示されたCPEとバージョンでCVE情報を取得する
    entrypoint: python nvd_nist_known_vulns.py --cpe '<CPE23>'
    connection: 明示CPEで照合する入口を利用する。package→CPE対応表は呼出側で用意し、パッケージ名だけでCVEを断定しない
    status: validated_existing
    verification: "explicit CPE helpers, CVSS 9.8 and complete-zero versus unmeasured; 342 subtests"
    readme_blob: bd76c9055a1de39d7b9f98095f53998effe001af
    source_url: "https://github.com/myon-bioinformatics/nvd_nist_known_vulns/blob/main/README.md"
    observed_head: d6e2c2d04714df04e522023c80cec716be2f063f
    focused_tests_passed: 51
    limitations: "Offline primitives only. No live CVE retrieval, applicability verdict, or automatic package-to-CPE mapping."
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/PythDRagoras
    stage: 仮説検証
    use_case: 条件候補を比較し反例を残す
    entrypoint: pythdragoras.py / littlebit_approx.py
    connection: 選択した結果データから条件候補を評価する
    status: validated_existing
    verification: "c001 comparison: 156 units, 17 existing and 16 derived candidates; best MCC 0.8207826816681233"
    readme_blob: c8ba59ce75ab8a83b6f09255291f99ab4ab86b2b
    source_url: "https://github.com/myon-bioinformatics/PythDRagoras/blob/main/README.md"
    observed_head: 4961d0cd039efb0195061aa4af6f04e74b914823
    focused_tests_passed: 15
    limitations: "Exploratory comparison, not independent confirmation of improvement."
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/QueRyu
    stage: 取得・共有
    use_case: キャッシュをgroup/key/timeで選んで共有する
    entrypoint: python queryu.py share --cache <CACHE> query --group <GROUP>
    entrypoint_checked_at: 2026-12-04
    entrypoint_source_sha: 22fee9ced062c723dc717053f60c6a6c002ff9a2
    connection: 再取得せず選択キャッシュをBlueProbeへ渡す
    status: validated_existing
    verification: "query/snapshot selection feeds BlueProbe; excluded corrupt cache unread, selected corrupt cache rejected"
    readme_blob: bcd4f6bcae1199774ffcb0ea81241b4f14f3b81a
    source_url: "https://github.com/myon-bioinformatics/QueRyu/blob/main/README.md"
    observed_head: 3c5cbc0863b0391846ec6969018fa7b236ba7e9d
    focused_tests_passed: 49
    limitations: Caller passes explicit selected records; no refetch.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/SakAnalytics
    stage: 集計
    use_case: 観測JSONLと設定から指標を作る
    entrypoint: python sakanalytics.py --games <JSONL> --config <TOML> --out <OUT>
    connection: 汎用設定に従って選択観測を集計する
    status: validated_existing
    verification: "QueRyu→BlueProbe observations aggregate to Chunichi RF4 RA3 W1 L0, opponent inverse"
    readme_blob: f139be2761af3aceb8be24f5b2f80abe50fa229c
    source_url: "https://github.com/myon-bioinformatics/SakAnalytics/blob/main/README.md"
    observed_head: 7ada1f4412e5c6d7e2528281d5228b9605b6b246
    focused_tests_passed: 94
    limitations: Existing offline fixtures and explicit configuration; not a current season result.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/search_seq_including_spaces
    stage: 入力探索
    use_case: 形式・圧縮拡張子・名前から配列候補を選ぶ
    entrypoint: python -S sequence_tool.py discover <ROOT> --format fasta --pattern 'sample*'
    connection: 候補JSONを既存の読み取り・検証・解析コマンドへ渡す
    status: validated_existing
    verification: two discovered FASTA paths including spaces and gzip passed to nucleotide-features
    readme_blob: b2c552ec864af16426391efc80c370bdd0fcc83e
    source_url: "https://github.com/myon-bioinformatics/SciSeqInfSuites/blob/main/README.md"
    observed_head: 1a852fa0f41246ba7768b9dc5e297650ba3d0a5c
    focused_tests_passed: 6
    limitations: Caller parses candidate JSON and supplies ROOT/path as explicit argv.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/PySaiyanWeBoo
    stage: 表示
    use_case: 共通UIとHTML生成を報告画面へ再利用する
    entrypoint: from web_ui import render_document
    connection: 選択済みの表・グラフ・報告を一枚のHTMLへ表示する
    status: validated_existing
    verification: "selected table, escaped text diagram and inline SVG rendered into one HTML; 62 subtests"
    readme_blob: 3bd50be4beb6bb74258d4a06393b77a34993d062
    source_url: "https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/main/README.md"
    observed_head: 859132ebecb491553dd053acf52964c9ba2f89c8
    focused_tests_passed: 13
    limitations: Caller authors and escapes HTML; trusted_html is not a sanitizer.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/xprobe
    stage: ソース探索
    use_case: ファイル・Pythonシンボル・設定を規則で探す
    entrypoint: python -S xprobe.py --symbols <ROOT> --symbol-pattern '*Adapter' --brief
    connection: 候補を静的に発見し、実行時登録や完全な動作証明とは区別する
    status: validated_existing
    verification: OfflineAdapter statically discovered without executing module side effect
    readme_blob: 850cf0e42d00cb000d3ed3e27491299c25ee340b
    source_url: "https://github.com/myon-bioinformatics/xprobe/blob/main/README.md"
    observed_head: 0dab0a415da10db42adb5001a73bcb44f9760ae7
    focused_tests_passed: 30
    limitations: Static discovery does not prove runtime registration or execution.
    verification_record: cross-repository-verification-20261021.md
  - repository: myon-bioinformatics/yourself
    stage: 実行環境確認
    use_case: OS・Python・runnerの観測値を確認する
    entrypoint: python -S yourself.py --format json
    connection: collect()のOS/runtime JSONを親preflightへ渡し、hostとdirectoryは破棄する
    status: validated_existing
    verification: Current yourself.py blob matched; actual -S collect JSON accepted by parent preflight
    readme_blob: 5224e16b7127753afb20e4a29a87417f1e5f2aaf
    source_url: "https://github.com/myon-bioinformatics/yourself/blob/main/README.md"
    observed_head: cd83e088ba56ab28640874bf6e4e2814c9da7382
    limitations: Supplied runtime receipt freshness is not verified; runner-fingerprint/diagnose JSON is a different schema.
verification_scope: "Remaining 20 roles reviewed: existing offline reuse and explicit bridges verified; source/fixture and automation limits recorded. Not every possible command or live integration was executed."
```
