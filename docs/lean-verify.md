# Lean 形式検証

共通ラッパー `lean_verify.py` と再利用可能な CI を親リポジトリで管理します。
利用側は証明、固定した `lean-toolchain`、短い CI 呼び出しを管理します。
通常実行の依存は Python 標準ライブラリだけです。Lean は形式検証の専用レーンにのみ
追加し、各リポジトリの通常テストや実行時依存を変更しません。

導入先、対象の証明と接続テスト、実装 PR は [Lean 導入先と実装 PR の索引](#lean-rollout) を参照してください。

## 三種類の証跡

| 方法 | 確認する対象 | 限界 |
| --- | --- | --- |
| 数値実験・回帰テスト | 実装の具体的な入出力と既存の期待値 | 調べた入力以外を証明しない |
| 境界条件・反例探索 | 不変条件が壊れる具体例、最小量、上限、端数など | 有限探索で反例がないことは全入力の証明ではない |
| Lean の形式証明 | 明記した仮定から命題が導かれること | Python がその数式どおり動くことは別の課題 |

FFSS の導入例では、Q48 の量を整数として扱う保存則と非負性の命題を証明し、
実際の `Network.step` と `DelayLine.push` を通常の Python テストから検査します。
xprobe を利用するプロジェクトでは同じ接続点の反例探索を拡張できます。
この変更で xprobe 自体を改修したり、Python 全体を形式検証済みとすることはありません。

## ローカルで実行する

Python 3.12 以上で実行します。以下は利用側リポジトリのルートから、隣に配置した
親リポジトリのラッパーを呼び出す例です。

```sh
python -S ../myon-bioinformatics/lean_verify.py \
  --cwd formal \
  --theorem Example.conservation \
  --json-output build/lean-verification.json \
  Conservation.lean
```

- `--cwd`: Lean の作業ディレクトリ。相対的な証明パスと `lean-toolchain` の基準。
- `--theorem`: 公理を監査する宣言名。単一の証明エントリーポイントに対して複数指定可能。
  名前空間を含む ASCII 識別子を受け付け、末尾の `'` も使用可能。
- `--required`: ツール未導入・ツールチェーン利用不可も非ゼロ終了にする。
- `--timeout`: 各サブプロセスの制限秒数。既定値 120 秒、正の有限値。
- `--json-output`: 標準出力と同じ JSON を保存。相対パスは呼び出し元のディレクトリ基準。
- `--lake`: `lake env lean` で実行。Lake のプロジェクト設定とビルド済み依存が必要。

Lean のみを使う場合は、`formal/lean-toolchain` を次のように固定します。

```text
leanprover/lean4:v4.36.0
```

Mathlib は必須ではありません。利用する場合は利用側で Lake の依存と版を固定し、
必要なビルドを実施してください。この共通 CI は Mathlib の取得・キャッシュ・ビルドを
自動化するものではありません。

`--theorem` を付けない複数ファイルのコンパイル確認もできますが、その場合は
`axiom_audit: not_requested` と記録します。専用 CI は対象名の指定を必須にしています。
複数モジュールを検査する場合は一つのエントリーポイントから import し、対象名を列挙します。

## 判定と終了コード

| 結果 | JSON `status` | 通常モード | `--required` |
| --- | --- | --- | --- |
| Lean の検査と指定した公理監査に成功 | `passed` | 0 | 0 |
| Lean/Lake 未導入、選択したツールチェーン利用不可 | `unverified` | 0 | 1 |
| 証明失敗・警告・公理監査失敗・タイムアウト・実行エラー | `failed` | 1 | 1 |
| 証明ファイル不在・設定不正 | `failed` または CLI 引数エラー | 非ゼロ | 非ゼロ |

通常モードの未検証は成功した証明を意味しません。集約する側は終了コードだけでなく
JSON の `status` を確認します。複数結果は `failed`、`unverified`、`passed` の順で集約します。

レポートの schema は `lean-verification/1`。各結果に `reason`、元の証明の SHA-256、
Lean のバージョン、実行コマンド、終了コード、標準出力・標準エラー、診断、公理一覧を記録します。
ファイル出力は一時ファイルから置換し、保存失敗も非ゼロ終了です。
元ソースのスナップショットを `--stdin` で渡すため、監査用に証明ファイルを書き換えません。
POSIX ではタイムアウトした Lake/Lean のプロセスグループを終了します。

## 未完の証明を成功扱いしない

Lean は通常 `sorry` を警告付きで受け入れるため、`-DwarningAsError=true` を付けます。
さらに JSON の警告・エラーを確認し、ソース側で警告のエラー化を解除した場合も失敗させます。
指定した各宣言に `#print axioms` を追加し、依存公理を監査します。

許可するのは標準の `propext`、`Classical.choice`、`Quot.sound` のみです。
`sorryAx`、任意の追加公理、監査出力の欠落は失敗します。
これにより、import したコンパイル済みモジュールの未完の証明も検出します。
公理を追加したい場合は、先に命題と前提をレビューしてください。

これはレビューされた Lean ソースを通常のツールチェーンで検証する仕組みです。
任意コードのサンドボックス、Lean のカーネルの独立再実装、自然言語の要求との同一性検証ではありません。
ハッシュは入力エントリーポイントのものです。依存グラフ全体の内容証明ではないため、
再現時は CI のリビジョン・toolchain・Lake の依存ロックも確認します。
実装が定理の前提を満たすかは、通常のテストとレビューで別途確認します。

## 利用側の専用 CI

`.github/workflows/reusable-lean-verify.yml` をレビュー済みの親コミットの完全な SHA で
呼び出します。下の `PARENT_COMMIT_SHA` はその SHA に置換してください。

```yaml
name: Lean verification
on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
jobs:
  verify:
    uses: myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-lean-verify.yml@PARENT_COMMIT_SHA
    with:
      project-directory: formal
      proof: Conservation.lean
      theorems: |
        Example.conservation
        Example.nonnegative
```

共通ワークフローは、自分を定義したリポジトリと SHA からラッパーを取得します。
利用側にラッパーのコピーや第二の可変参照を置きません。読み取り権限だけを使い、
Elan の配布物を固定版と SHA-256 で検査してから、利用側の固定した Lean を導入します。
証明ファイル・対象名・toolchain の不備も CI 失敗です。

結果は `lean-verification` artifact の `report.json` に保存します。
セットアップに失敗して検証を開始できなかった場合も `unverified` の初期レポートを残し、
ジョブの失敗を維持します。ブランチ保護の必須チェック設定は変更しません。

親の `Lean verification` ワークフローは実際の Lean を使い、正常な証明に加えて、
偽の命題・直接の `sorry`・警告設定の解除・独自公理・import した `sorryAx`・Lake 経由を検査します。
`LEAN_VERIFY_REQUIRE=1` により、このレーンでは Lean 未導入時にテストをスキップできません。
通常の unittest/pytest では実 Lean の統合テストを未検証として明示的にスキップでき、
ラッパーの状態判定・タイムアウト・JSON 出力は Lean なしで検査します。

一次資料: [Lean の証明検証と公理](https://lean-lang.org/doc/reference/latest/ValidatingProofs/)、
[Elan によるツールチェーン管理](https://lean-lang.org/doc/reference/latest/Build-Tools-and-Distribution/Managing-Toolchains-with-Elan/)。

## 検証結果の可逆な伝送

共通 `reusable-lean-verify.yml` は検証結果の原本 `lean-verification/report.json` を
必ず先に保存し、その保存が成功した場合のみ、統合済みTalkCompressの
[公開CLI](https://github.com/myon-bioinformatics/TalkCompress/blob/a92e309ffabbc0cf69dc2280c6b47e6b4e0ca1f5/talkcompress.py) を固定SHAで取得する。
`pack-json --mode encode --fine-grained --require-zlib-saving` で辞書・SHA-256・全封筒込みの容量を比較し、
UTF-8とzlibの双方で有利かつバイト完全復元が成立する場合に限り
`lean-verification-transport` を追加保存する。前版は不要で、証明の合否・公理・入力の同一性は
変化しない。上限超過や小さな報告は原文を利用する。実トークン数やZIPサイズの削減は未計測。
圧縮処理は任意であり、成功・失敗・未検証の判定や原本の保存を置換しない。

RFP監査への適合のため、既存の埋め込みPythonを `scripts/lean_ci.py` の明示CLIへ移し、
固定Elanインストール手順を `scripts/install_lean_elan.sh` へ移した。
Leanの証明・公理監査は従来どおり `lean_verify.py` が担当し、argv実行には既存の
vendored cli_argsを使う。定義元の固定SHA checkout直後に初期の未検証レポートを作るので、
以降のcaller取得、入力検証、インストール失敗時にも原本が残る。
定義元checkout自体が失敗した場合は初期レポートを生成できず、原本アップロードも失敗する。
この場合を証明成功または検証済みとは扱わない。
新規workflow、追加ライブラリ、手動実行なし。

## Lean rollout

共通ラッパーを使う **12 リポジトリ・65 公開定理**の索引です。
実装 PR と検証対象をたどるための記録であり、マージ状況やブランチ保護の状態を示すものではありません。
各リポジトリの役割を保ち、固有の命題と Python の接続テストを追加します。

### 共通基盤

- 親の実装 PR: [myon-bioinformatics #401](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/401)。
- 共通ラッパー: `lean_verify.py`。専用 CI: `.github/workflows/reusable-lean-verify.yml`。
- 利用側が参照する親の固定 SHA: `6c2558c4251698c50bc07bad86fb49f902b2738f`。
- 各 `formal/lean-toolchain`: `leanprover/lean4:v4.36.0`。今回の証明は Lean 付属の `Std` を使い、Mathlib は不要。
- 各 caller は `.github/workflows/lean-verification.yml` に、証明ファイルと名前空間付きの監査対象名を列挙する。

通常実行・通常の Python テストに Lean 依存を追加しません。Lean 未導入は `unverified` と記録し、
`--required` を使う専用 CI では未検証・証明失敗・公理監査失敗を失敗として扱います。
起動方法、JSON の判定、公理の監査条件は本原稿の前半を参照してください。

### 導入一覧

パスは各リポジトリのルートからの相対パスです。対象のリビジョンと変更内容は実装 PR で確認します。
定理数は caller が明示的に監査する公開定理の数で、private な補題と親の検証用 fixture は含みません。

| リポジトリ | 実装 PR | 証明ファイル | 公開定理 | Python 接続テスト |
| --- | --- | --- | ---: | --- |
| FluidFullSpeedSimulation | [#64](https://github.com/myon-bioinformatics/FluidFullSpeedSimulation/pull/64) | `formal/Conservation.lean` | 5 | `tests/test_formal_bridge.py` |
| TalkCompress | [#220](https://github.com/myon-bioinformatics/TalkCompress/pull/220) | `formal/Budget.lean` | 6 | `tests/test_formal_budget_bridge.py` |
| PythDRagoras | [#76](https://github.com/myon-bioinformatics/PythDRagoras/pull/76) | `formal/RuleSoundness.lean` | 7 | `tests/test_formal_bridge.py` |
| Aoi | [#276](https://github.com/myon-bioinformatics/Aoi/pull/276) | `formal/RequestSelection.lean` | 6 | `tests/test_formal_request_selection.py` |
| xprobe | [#81](https://github.com/myon-bioinformatics/xprobe/pull/81) | `formal/Coverage.lean` | 3 | `tests/test_formal_coverage_bridge.py` |
| OnTautoLogy | [#75](https://github.com/myon-bioinformatics/OnTautoLogy/pull/75) | `formal/TruthTableSoundness.lean` | 8 | `tests/test_formal_bridge.py` |
| ONTO | [#32](https://github.com/myon-bioinformatics/ONTO/pull/32) | `formal/GraphProjection.lean` | 6 | `tests/test_formal_graph_projection.py` |
| TopOntoLogy | [#36](https://github.com/myon-bioinformatics/TopOntoLogy/pull/36) | `formal/PropertyWitnesses.lean` | 7 | `tests/test_formal_bridge.py` |
| CaChereCyCle | [#15](https://github.com/myon-bioinformatics/CaChereCyCle/pull/15) | `formal/Ownership.lean` | 2 | `tests/test_formal_ownership_bridge.py` |
| BrowserTestKit | [#207](https://github.com/myon-bioinformatics/BrowserTestKit/pull/207) | `formal/EvidenceReduction.lean` | 6 | `tests/stdlib/test_formal_evidence_reduction.py` |
| markdown | [#182](https://github.com/myon-bioinformatics/markdown/pull/182) | `formal/FenceRoundtrip.lean` | 7 | `tests/test_formal_bridge.py` |
| DRAgoWing | [#90](https://github.com/myon-bioinformatics/DRAgoWing/pull/90) | `formal/OverlapPartition.lean` | 2 | `tests/test_formal_overlap_partition.py` |
| **合計** | **12 利用側 PR** | **12 証明ファイル** | **65** | |

### 証明の範囲と境界

| リポジトリ | 証明するモデルの性質 | この証明だけでは保証しないこと |
| --- | --- | --- |
| FluidFullSpeedSimulation | Q48 の量を整数として扱う移送・遅延キューの保存則と、上限条件下の非負性 | 物理モデル、浮動小数点変換、全入力での配分アルゴリズム |
| TalkCompress | 候補数の上限、評価済み候補の最短選択、結果の文字数が増えないこと | 意味保持、実 tokenizer の予算、必ず目標文字数へ到達すること |
| PythDRagoras | AND・NOT・正の OR 節の充足性、含意の肯定判定、結合と排他性 | 一般の DNF、三値論理、実データで割当が実現できること |
| Aoi | 登録・実行可能な候補の選択、停止・終端状態の除外、選択順序 | 状態の読み込みや更新全体、実行結果の品質 |
| xprobe | 選択済みマスクの正確なペア被覆と、追加候補の新規被覆 | 貪欲選択の大域最適性、全候補の完全被覆、消費側の正しさ |
| OnTautoLogy | 有限個の Boolean 特徴の全割当、等価性、反例、矛盾した前提と含意の区別 | 自然言語の同義性、一階論理の一般妥当性、Python 構文解析 |
| ONTO | N3 token の statement から JSON グラフへの投影、端点・述語の保持、集合比較の対応 | RDF/N3 パーサー、DB 動作、RDF の意味論的同値、任意の JSON→TTL 変換 |
| TopOntoLogy | 関係の反例の健全性、分類の和集合の対称性、自己ループを補った関係の推移性 | 反例探索全体、通常の推移性との無条件の同一視、分類の意味の妥当性 |
| CaChereCyCle | 旧 manifest 内の不要な削除可能名だけを削除し、他を保持。所有名を要求名へ更新した後、同じ要求での削除段階は無変更 | manifest の真正性、書き込み段階の alias、並行 I/O、原子的な更新 |
| BrowserTestKit | 1 実行分の phase 集約、失敗優先、欠落を成功にしないこと、集計の二重加算防止 | 実行 identity のグループ化、画像内容、ブラウザ実行や観測の真実性 |
| markdown | 適応フェンスが本文で早閉じせず、行単位の本文と後続を保持すること | info string の解析、LF 以外の改行のバイト保持、HTML の安全性全体 |
| DRAgoWing | membership signature による領域分割と、各入力行の一度だけの所属 | membership の算出全体、幾何配置、Plotly の描画結果 |

詳細な仮定と実行方法は各リポジトリの `docs/formal-verification.md`、
Aoi は `formal/README.md` に記載します。

Lean が証明するのは明示したモデルの命題です。表の Python テストは実装との接続を有限の入力で検査し、
既存の回帰テスト・数値実験・反例探索と併用します。Lean 成功と Python テスト成功は別々の証跡です。
ONTO の RDF I/O 接続には既存の optional `exchange` 依存を使う部分があり、未導入時の skip を
RDF 往復の成功とは数えません。

### 検証から派生した修正

後続の runtime 修正は、それぞれの実装 PR と回帰テストで検証します。

| リポジトリ | 修正 PR | 修正対象 |
| --- | --- | --- |
| ONTO | [#33](https://github.com/myon-bioinformatics/ONTO/pull/33) | RDF literal の lexical form の保持 |
| CaChereCyCle | [#16](https://github.com/myon-bioinformatics/CaChereCyCle/pull/16) | 出力先の leaf link を介する書き込みの分離 |
| markdown | [#183](https://github.com/myon-bioinformatics/markdown/pull/183) | code block の info string とフェンスの境界 |
| BrowserTestKit | [#208](https://github.com/myon-bioinformatics/BrowserTestKit/pull/208) | 実行 identity の区別と summary 判定条件 |

これらの修正だけで、この索引の証明範囲が広がることはありません。対象定理を変更・追加するときは、
証明ファイル、caller の監査名、接続テスト、この表の件数を合わせて確認します。
