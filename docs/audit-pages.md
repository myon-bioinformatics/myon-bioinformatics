# 親リポジトリの監査Pages

公開先は https://myon-bioinformatics.github.io/myon-bioinformatics/ 。ポートフォリオのPagesは変更しません。

## 配置と自動更新

`.github/workflows/pages.yml` は関連ファイルのmain push、毎日06:17 JSTで検証後に `python3 -S scripts/build_audit_pages.py` を実行し、共通Pages workflowから `site/dist` を公開します。スケジュールはGitHub側で遅延する場合があります。初回はリポジトリの Settings → Pages → Source を **GitHub Actions** に設定します。GITHUB_TOKENでのPages初期有効化はGitHub側で許可されないため、管理設定を自動的に変更する処理やPATの追加は行いません。

PRではPython標準unittestとNode 26の組込みテストを実行します。同一リポジトリのPRのみ、公開2リポジトリ（cli_args,xprobe）の実データで読み取り専用のビルドを追加検証します。PRからPages公開は行いません。実行時はUbuntu 24.04標準のPython 3.11以上を使用し、追加のpip/npm依存は不要です。公開jobにのみpages/id-token権限を与え、データ収集に使うGH_TOKENはGITHUB_TOKENを環境変数で渡します。GitHubトークンをブラウザへ送信しません。

## データと失敗時の動作

提供元は既存の `ci_status.py` / vendored `gh_identity.py`。公開・非archived・指定ownerのリポジトリだけを列挙し、open一覧、詳細時点のhead、そのSHAのcheck-runsとcommit statuses、未解決reviewThreadsを取得します。最後にheadとopen状態を再確認します。途中でhead/stateが変わった場合、一覧やレビューのページが欠落した場合、API制限・通信障害の場合は公開を止めます。CI自体が失敗しているPRは正常な観測結果として掲載します。

前回の `data.json` / `history.json` を公開先から読み、404だけを初回公開として許容します。403/429/5xx・壊れたJSON・サイズ超過は失敗します。失敗したビルドはPages artifactのupload/deployへ進まず、前回の公開内容を維持します。再実行はActionsから行えます。

同じビルドで `vendor_fleet_plan.py` の依存・更新レポート（対象検出、依存グラフ、更新計画、行ごとのSHAと確認日時、前回差分、残る対応）を `data.json` の `fleet` に入れ、`report.html` の「🔗 依存・更新」と作業画面の「共通化の進捗」に表示します。取得は匿名の公開cloneだけで、失敗しても監査の公開は止めず「取得不能」と表示し、古い結果を現在の結果として出しません。残る対応は同じ事実を1件にまとめ、`FLEET-n` の番号を同じ事実に付け続けます。全依存（ノード・関係・出典）は同じ場所の `fleet.jsonld`（JSON-LD）にあります。

![依存・更新ビューと作業画面の列（2026-11-09 の実データ、Chromium）](audit-dashboard-fleet.gif)

`index.html` は `scripts/build_audit_pages.py` の `observatory_page()` がビルド時に組み立てる操作画面（手書きの `site/ui/index.html` は無し。ナビ・操作・絞り込みの一覧は同ファイルの `VIEWS` / `ACTIONS` / `FILTERS` に1回だけ書く）で、「統合後の確認」の表は同じく Python の `integration_summary()` がビルド時に書き（読む人の作業記録に依らない観測値なので JS では描かない）、配色は `<body data-ui-theme>` が指す PySaiyanWeBoo のトークンテーマ（既定 `green`、`style.css` は `--ui-*` を読むだけ）、`report.html` は共通web_uiヘルパーによる生成レポートです。すべて相対参照なのでプロジェクトPagesのサブパスでも動作します。公開成果物のルートには `assets/brand` の `favicon.ico` と `favicon.png` をコピーし、HTML から相対パスで参照します（ルート絶対パス `/favicon.ico` はポートフォリオホストを指すため使いません）。最新head、観測日時、CI失敗のcheck名とURLを表示します。再読込ボタンは公開済みJSONを読むもので、GitHub Actionsの新規実行を起動するものではありません。

「概要」ビューは同じ観測JSONの `repository_counts` と `main_workflows` から、リポジトリ別のオープンPR・純Issue件数と最新main実行の結論を1表に並べます。集計と最新runの選択は `site/ui/audit-model.js` の `repoOverview`（この観測ページ）と `scripts/unified_operations.py` の `repo_overview`（本番の 🛰️ 継続監査、同じ規則の Python 版）が担い、新規の取得は行いません。main CIが失敗しているリポジトリを先頭に寄せて失敗runへのリンクをまとめます。対象は監査の取得範囲（`repository_counts` に載るリポジトリ）で、全公開リポジトリの一覧ではありません。不明な件数は「未取得」と表示し、確認済みの0件と区別します。合計は指標ごとに確認できたリポジトリ数を表示します。

### 🛰️ 継続監査（本番の `index.html`）

![継続監査の優先確認：🕰️・⚠️・📍 で絞り、📍 を変えて ↓ JSON（392×800、Chromium）](audit-dashboard-queue.gif)

`scripts/unified_operations.py` の `dashboard_page()` がビルド時に PySaiyanWeBoo の部品だけで描きます。独自の JS・CSS・テンプレートはありません。

- 🧰 `views_html`：🏠 `#home` と 🔎 `#queue`・▥ `#overview`・🔗 `#audit`・▶️ `#ops`・🧬 `#research`・📝 `#records`・📋 `#plan`・📦 `#artifacts`・🗂️ `#tasks`。開くまで `<template>` のまま。
- 🗂️ records ボード（`pswb-records.js`）：🔎 文字・📍 状態・🏷️ 分類（📦 リポジトリ・⚠️ リスク・🕰️ 過去も）で同じ一覧を絞る。
- 📍 状態と ➡️ 次アクションはブラウザ内の下書き。↓ JSON で持ち出し、↑ JSON で戻す（🔎 優先確認・▶️ 実行手順）。
- 判定（`summarize`・`open_membership`・`repo_overview`）は Python。テストはブラウザなしで読める（`tests/test_unified_operations.py`）。
- 📱 `DashboardTests.test_dashboard_in_a_phone_browser`：Playwright があれば 392×800 で全ビューの横はみ出しと絞り込み・↓ JSON を確かめる。`PSWB_GIFS=フォルダ` で GIF を残す。

## CI失敗の根拠

「優先確認」のmain失敗行とPR詳細の実行イベントから、該当するErr-o-RoadRunnerの収録ケースを開けます。「失敗コーパスの履歴」では、現在の監査対象に出ていない過去のrunもリポジトリ名・run ID・ケース名で検索できます。JUnit、保存済みトリアージ、原本欠損の台帳はコーパスのコミットに固定したリンクで参照します。トリアージの判定は保存済み出力に基づきます。

照合の起点は `repository`（大文字小文字を区別しない `owner/name`）と `run_id` です。現行の観測と一致する表示には、コーパス側とGitHubの実行側のattemptと40桁のhead SHAがともに一致する必要があります。旧SHA、履歴記録、情報不足は履歴参照になります。コーパス取り込みでGitHubのCI結論は変わりません。

ビルドは観測済みのErr-o-RoadRunner main SHAからコーパスを読み、固定した `case-graph`（Err-o-RoadRunner #113）と `audit-links`（ONTO #27）を実行します。既存の `ontautology-snapshot.json` にはPR・リポジトリの観測の `evidence` と `gaps` に参照と件数を出力します。ONTOの `unavailable-endpoint`（取得不能）、`missing-endpoint`（ノード未登録）、`unlinked`（リンク欠落）は別々に保持します。実行一覧から外れたrunでも、これらの指摘はリポジトリ単位で残ります。コーパス全体を取得できない場合は「取得不能」を表示します。XML、トリアージ本文、グラフ本体は公開成果物に含めません。

## 公開Artifactの横断リンク検証

配備に使った `github-pages` または `github-pages-<attempt>` のArtifactをダウンロードし、展開された `artifact.tar` をサイトの公開URLと対応づける。GitHub ActionsのZIPを手動で取得した場合は、内側の `artifact.tar` を取り出す。マニフェストには検証対象の公開サイトをすべて登録する。未取得のサイトにも `base_url` を指定すると、同じホストのルートサイトに誤って割り当てずに済む。

```json
{
  "sites": [
    {
      "repository": "myon-bioinformatics.github.io",
      "base_url": "https://myon-bioinformatics.github.io/",
      "archive": "portfolio/artifact.tar"
    },
    {
      "repository": "Ironmate",
      "base_url": "https://myon-bioinformatics.github.io/Ironmate/",
      "archive": null
    }
  ]
}
```

`archive` の相対パスはマニフェストの置き場所が基準。`head_sha` と `artifact_url` を指定するとJSONとダッシュボードに証跡が残る。ローカルパスは公開JSONに含まれない。

```sh
python3 -S scripts/audit_pages_links.py sites.json --report pages-links-audit.json
uv run --locked --only-group pages python scripts/build_audit_pages.py --pages-links-manifest sites.json
```

横断検証のCLIはローカルArtifactだけを読み、マニフェストに登録した公開URLのうち最も長く一致するパスを参照先として使う。HTMLの `href`、`src`、`srcset` から他サイトへの参照と、検査対象サイト内の絶対参照を照合する。同一サイト内の通常の相対参照は単体検査で扱う。ファイルの欠落、HTMLアンカーの欠落、Artifactの未取得、HTMLを解析できずアンカーが未検証の場合をJSONで区別する。配信時のHTTP応答やJavaScriptで追加されるアンカーの判定にはブラウザが必要。

CLIの終了コードは、確認済みの不整合なし・全Artifact検査済みが `0`、不整合ありが `1`、入力や出力のエラーが `2`、不整合の確認なし・検査範囲に未取得または一部検証を含む場合が `3`。監査ダッシュボードのビルドに指定すると「公開Artifact」タブと `unified-data.json` に結果が出る。ダッシュボードでは不整合も観測結果として掲載する。

## 共通スクロール操作

固定した PSWB（`pyproject.toml` の `pages` グループ）の `css_source('tokens.css')`（配色トークン）と `css_source('shell.css')` から、
ビルド時に `pswb-shell.css` を生成します。`ui-shell-scroll` を上部ナビ・操作列・
フッターナビ・表へ適用し、共通CSSを手書きで複製しません。生成物は
`pages-source.zip` にも同梱します。vendorの固定SHAやlockの変更は不要です。

横幅が足りない領域には左右ボタンとスクロールバーを表示します。
ヘッダーとフッターには同じ画面切替を置き、現在の画面を同期表示します。
フッターから切り替えると、監査結果へフォーカスと表示位置を移します。
表の上部バーと表本体の横位置は双方向に同期し、バー幅が異なっても右端が一致します。
長い表は画面高の64%までの領域内で縦にスクロールし、列見出しを固定表示します。
フィルタ・画面切替・比較ダイアログで再生成された表にも自動適用します。

各スクロール領域をTabで選び、左右矢印・Home・Endで移動できます。
テキスト入力やselect内部のキー操作は横取りせず、タッチ操作もネイティブのままです。
JavaScriptによる補助が動かない場合もCSSの横スクロールを利用できます。
ブラウザ用の追加パッケージ・CDN・GitHubへの書込みはありません。

確認済み: Chromiumで320 / 390 / 768pxのiframeとデスクトップ表示を使用し、
ページの横はみ出し、ヘッダー・フッターの右端到達、上下バーの右端一致、
固定見出し、比較ダイアログ、検索後の表の再生成、依存画面の3表を確認しました。
下の画像はプレビューで公開済みの2026-11-09観測JSONを読み込んだ証跡です。
ほかのブラウザ・実機のタッチ操作は未検証です。

![比較表の上部バーと表本体を右端まで同期した画面](audit-dashboard-scroll.jpg)

## 週次記録と手入力

サイドナビの「週次計測台帳」は、[`site/nano-environment-benchmarks.md`](../site/nano-environment-benchmarks.md) を
固定した Markdown プロジェクトの `markdown_to_html()` で変換して公開します。
件数・容量・セットアップ時間の前後値、比較条件、未計測・悪化、公開 PR とログの出典を掲載します。
数値の3列は表示側で右揃えにし、広い表は既存のスクロール操作を使います。
更新する場合は公開証跡を確認した行を Markdown に追記すると、main の次回 Pages ビルドで反映されます。

毎週最初の正常生成をISO週・JST基準で `history.json` に保存し、直近13週を次回公開へ引き継ぎます。同じ週の再実行ではその週の基準値を上書きしません。最新の一覧は毎回更新します。完了した項目がopen一覧から消えた場合、ブラウザの完了記録には前回の観測として残し、現行の作業キューには再混入させません。観測一覧からの消失はmerged/closedと断定しません。初回の週次履歴は1件です。

個人の状態・メモ・優先度・完了日・共通化進捗はブラウザのlocalStorageに保存し、観測JSONの更新で上書きしません。SitesとGitHub Pagesは別originのため、Sites画面で「記録を書出し」、Pages画面で「JSON読込」を行うと移行できます。端末間の移行も同じです。共通web_uiレポートのJSON形式は既存 `gh_ops.py records-import` で `site/records.jsonl` に取り込めます。共通化は証拠を確認して手動更新し、タイトルから抽出する監査軸を適合判定と混同しないでください。

## ローカル検証

```sh
python3 -S -m unittest discover -s tests -p test_ci_status.py
python3 -S -m unittest discover -s tests -p test_audit_pages.py
node --test tests/test_audit_model.cjs
node --check site/ui/app.js
# GH_TOKENを環境変数に設定した上で実データを検証する場合
python3 -S scripts/build_audit_pages.py --repos cli_args,xprobe --previous '' --previous-history ''
# 依存・更新だけ（GitHub APIもトークンも不要）
python3 -S vendor_fleet_plan.py report --fetch --format markdown
```

全件の公開は `--repos` を指定せず行います。初回公開後はPages workflowの成功と `data.json` のgenerated_atを確認してください。

## 依存グラフと固定SHA監査

`graphlib.TopologicalSorter` を使用する。markdown.py のタスク検証と同じく、
未知ノードを先に検出する（graphlib の暗黙ノード追加を欠損と混同しない）。
Markdownの解析・Mermaid生成は持ち込まず、標準ライブラリを直接再利用する。

同一リポジトリの base/head 一致に加え、`site/dependencies.json` で
提供元→利用側→親の固定SHA更新を明示できる。依存はタイトルから推測しない。
例（説明用ID。実際の観測IDに置き換える）:

```json
{
  "edges": {"consumer#12": ["provider#34"]},
  "tasks": [{"id": "parent-pin-update", "kind": "pin-update", "depends_on": ["consumer#12"]}]
}
```

`dependency_plan` に決定的な推奨順序、代表的な循環経路、欠損参照、順序計算不能な
ノード（循環の下流を含む）、直接の統合待ちを保存する。欠損・循環の影響を
受けない独立した部分は順序を計算できる。ready は依存関係だけの判定で、
CI・レビュー・競合を許可する意味ではない。手入力のdoneはマージ証拠ではない。
設定ファイルによるmerged宣言は拒否する。統合済みPRはopen一覧から消えるため、
残った依存は欠損として表示する。次回監査時にGitHubのマージ証拠を確認し、
依存設定を整理する必要がある。自動的な統合済みPRの追跡は今回の範囲外。

Pagesビルド（strict監査）は各公開リポジトリのdefault branchをSHAへ解決し、
その不変リビジョンのルート `vendor.lock.json` を取得する。vendor-lock/1 の
files[].commit/ref（完全40桁SHA）と提供元のmain先端を比較し、match / different /
unknown を出す。ロックが404なら対象なし、通信失敗・非対応スキーマ等は確認不能。
mainがない場合も確認不能。取得失敗はpinのunknownとして残り、既存のPR・CI観測の
公開停止条件は変更しない。各レコードにlock_revisionを残す。子のロックも同じ処理。
ネストしたロック、pyprojectのGit依存、child-heads.jsonは今回自動収集しない。

不一致は「main先端と違う」だけで、祖先・分岐・互換性違反を意味しない。
互換性は常にnot_assessed。固定SHAの更新やvendorファイルの置換は行わない。
`dependencies.html` と生成レポートに表示し、操作画面からリンクする。
従来の優先度、手入力記録、13週の履歴保存はそのまま維持する。

検証:

```sh
python3 -S -m unittest discover -s tests -p test_ci_status.py
python3 -S -c "import unittest; r=unittest.TextTestRunner().run(unittest.TestLoader().discover('tests', pattern='test_ci_status.py')); raise SystemExit(not r.wasSuccessful())"
```

## 統合作業画面（2026-11-09）

SitesとPagesで `site/ui/` の同じ画面・データ境界を使用する。
CI失敗または未解決レビューのある項目は、手入力の優先度より先にP1表示する。
bugラベル・実競合をP2とし、タイトル中の「失敗」等をCI結果とは扱わない。
依存・統合順序・固定SHAタブでは、計算済み順序、直接の統合待ち、
循環・欠損と固定SHA/main先端の比較を表示する。
PR詳細の依存・競合・統合順序メモは観測された依存グラフとは別に保存する。
手入力の確認日は `noted_at`、GitHubの観測日時は `checked` とし、後者を編集しない。
完了記録は元の観測を保存し、一覧から消えた後も完了画面に残す。

前週差分は現在の観測と前週以前の最後の自動保存を比較し、
head・CI・レビュー件数・base・競合状態・タイトル・ラベルの変化を数える。
毎回変わる観測日時や個人メモだけでは更新に数えない。
前週基準がなければ比較不能と表示する。
最新main採用手順とpyproject共通化には、確認日・採用SHA・PRリンク・
残作業を記録する根拠欄を用意する。進捗は証拠を確認して入力する。

## Sitesの統合判断画面の反映

`site/ui/integration.js` と配布用 `site/ui/integration_plan.py` を共通UIとして使用する。
CI失敗・未解決レビュー・mergeable=falseは手入力の優先度より先にP1表示する。
同じリポジトリのPR変更パスを比較し、重複ファイルと共通workflowを列挙する。
重複パスは実際の内容競合を意味しない。変更パスは全ページ取得し、PR詳細の件数と
照合する。取得途中のhead・base SHA/ref変更やページ欠落は公開を止める。
最新headのCIはcheck-runsとcommit statusesを全ページ集計し、required checksの指定との
照合は未実施と明記する。base/head SHA、mergeable_state、取得日時を比較画面に表示する。

状態には保留・ブロッカー・統合済みを追加。再検証記録はhead/base両方が取得済みの
場合にのみ保存し、観測SHAが変われば「再検証必要」とする。証跡は手入力の確認記録であり、
GitHubへの書込み・CI起動・マージを意味しない。既存のfleetレポートと自動更新は維持する。

手入力した依存を計画へ反映するには「計算用JSONを書出し」とPythonスクリプトを取得し、
`python integration_plan.py integration-input.json --out integration-result.json` を実行して
結果をJSON読込する。Python 3.11+・標準ライブラリのみ。明示的な依存タスクも引き継ぐ。
closed未統合PRを明示依存した場合は欠損影響として扱い、merged PRは統合済みとして扱う。
GitHub観測と個人の判断記録を分離し、SitesからのJSON記録も同じ形式で読み込める。

## 統合後の確認

`data.json` の `integrations` は、open PRが0件のリポジトリも保持する。
既定ブランチの正確なSHA、check-runsとcommit statuses、確認日時、次の作業を表示する。
収集中に先端が動いた場合や取得失敗は「取得不能」とし、前回の成功で補わない。
CI成功は観測したチェックの成功であり、required checks充足や親の互換性を保証しない。
固定SHA・vendor参照の更新要否は未評価として残す。

マージ履歴は直近更新されたclosed PR最大30件から、既定ブランチへマージ済みのものだけを抽出する。
全履歴ではない。時刻・PR番号・マージコミットを保存し、実際のマージ順に並べる。
その順序を `graphlib` の依存辺に変換しない。ローカルテスト結果も推測しない。
この情報は既存の毎日のPages生成・週次スナップショットにも含まれる。

### 説明文の自動判定

固定SHAの参照は既存の `vendor_pins` と、観測した親mainのSHAに固定して取得した
`child-heads.json` から照合する。ビルド用PRブランチの台帳をmainの状態として扱わない。
一致・相違・観測不足を区別し、子CI成功時は参照更新候補、親CI待ち、親CI失敗などを定型文で表示する。
一致やCI成功だけで互換性・作業完了とは判定しない。未登録も更新不要とは判定しない。

任意の `site/integration-evidence.json` はリポジトリ名をキー、記録の配列を値とする。
各記録は完全な40桁 `sha`、`command`、`result`、文字列配列 `facts`、出典 `source` を持つ。
テスト実行側がこの形式を出力・保存すれば、説明文に機械的に反映される（AI不要）。
例: `{"Demo":[{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command":"uv run pytest","result":"10 passed","facts":["往復ゲートはnlのみ"],"source":"CI artifact/test report"}]}`。
記録は報告値として表示するだけで、観測CIの判定を書き換えない。SHAが違う記録は過去の記録と明示する。
この変更では子リポジトリからの記録生成・親への自動送信までは実装していない。

## 利用導線と責務移管

別画面の `component-ops/` は、エラー調査から取得・抽出・分析・描画までの手順と移管判断を示します。表示は2026-11-11時点の確認に基づく静的な資料で、GitHubの最新状態を自動取得しません。公開時に `site/component-ops/` を同じPages artifactへコピーし、監査画面のサイドナビから参照します。更新時は根拠と確認日時を見直してください。


## GitHub検証証跡ビュー

`evidence.html` を監査画面から開く。Issue・PRのstatus sync、コメント、レビュー対象SHA、
head/main SHA、run/attempt/job、supersessionの記載、closureを同じ対象IDで確認する。
依存・競合・統合順序は既存画面を再利用する。検索、条件別フィルタ、時系列、比較、
確認順序、5状態の作業記録、次アクション、完了記録、週次差分、JSON保存・読込に対応する。

Pagesビルドは `scripts/build_audit_pages.py` の証跡生成処理 で公開時の `parent-audit/1` と
`site/evidence/observations.json.gz`（公開リポジトリから取得済みの証跡）を結合する。
保存済み証跡の最新取得範囲はPSWB #134。全リポジトリのコメント・レビューや全attemptを
再取得する機能ではない。現在の公開在庫に含まれないリポジトリは出力しない。
生成した `evidence-data.json` は公開artifactのみへ出力し、取得済み入力と再生成コードは
Pagesソースアーカイブへ収録する。追加依存やworkflow権限の変更はない。

新しいheadの観測では過去CIを履歴として残し、現headのCIへ昇格させない。
実行日時がないcheckには観測日時のみを表示する。base SHAをmain SHAとして扱わず、
main以外の既定ブランチもmainと呼ばない。現行一覧からの消失、本文のsupersedes、
手入力の完了だけではGitHub closureを推定しない。マージ後成功は観測対象と
merge commitが完全一致する場合だけ記録する。CI成功はrequired checksの充足や承認を意味しない。

作業記録はoriginごとのlocalStorageに保存する。Sitesから移す場合は証跡ビューの
JSON書出し・読込を使用する。週次記録は最大8件の比較用要約を保持し、追加・更新・消失IDを表示する。
GitHubへの書込み、マージ、CI起動は行わない。取得範囲の不足は画面に明示する。


## 証跡ビューの継続運用

`evidence.html` の「集計・前回差分」はリポジトリ別の純Issue・open PR（Draft込み）を表示します。producerにrepository_countsがある場合だけAPI集計値を使用し、ない場合は監査一覧の件数とAPI未取得を区別します。前回値は保存済み証跡を基準にSHA・状態・マージ情報を比較し、消失をclosureとしません。

CIのhistorical・superseded・後続attemptを現行判定から除外し、レビューは同じ投稿者の最新状態を使用します。競合・未解決レビュー・CI失敗を優先表示。状態・期待SHA・次アクション・完了記録・週次記録は従来の端末内保存とJSON移行を維持します。承認証跡なしは承認必須の断定ではありません。


## 重複画面の整理

依存・統合順序は `index.html#dependencies` に統一しました。従来の `dependencies.html` は同じタブへの案内として残し、別の依存表を生成しません。作業状態は調査中・着手中・完了・保留・ブロッカーに統一し、既存の保存値は読込時に移行します。GitHubのopen/closedとは別です。

PSWB #134へ5状態の手順カードとフィルタを還元しました。採用先のvendor pin更新はPSWBのmain統合後に行います。証跡ビューはレビューSHA/run/attempt/job、運用ガイドは実行手順を扱うため、現段階では役割の異なる画面として維持します。監査のPR一覧・依存計算の複製は追加しません。

## PSWB 運用部品

📌 PSWB は `pyproject.toml` の `pages` グループで main のコミットに固定し、`reusable-pages-static.yml` の `PSWB` と同じ文字列にそろえる（`tests/test_workflows.py`）。動かすときは両方を書き換えて `uv lock`。
見出し・観測日時・ビルド時の観測JSON保存・横スクロールは PSWB を利用します。
横スクロールさせたい行・表は markup に `data-ui-scroll="row"` / `"table"` を書き、PSWB の `pswb-scroll.js` がそのまま拾います（以前の接続用 `scroll-controls.js` は削除）。
生成する `pswb-scroll.js` / `pswb-records.js` / `pswb-shell.css` は同じ固定の PSWB から出力し、ソースZIPにも収録します。
旧 `component-ops/` は `operations.html` への案内になったため、見出しは差し込みません。
ブラウザの作業記録JSONとビルド時の観測JSONは別です。取得・CI判定・依存計算は親側に残します。

## 運用ページの責務整理

`workspace.html` は確認順序と各ページの入口です。依存・固定SHA・vendor参照は
既存の `index.html#dependencies` を再利用し、別の表を作りません。
`evidence.html` は既存の公開時生成 `evidence-data.json` を使用します。
ローカル確認用の固定スナップショットは新たに公開しません。

`operations.html` はREADME確認日とmain SHAを持つ9工程を案内します。
コマンドは未実行であり、READMEの期待出力と実測結果は区別します。
ErrorRoadRunnerのcheckout入口はtriage.py、配布入口はerroroadrunnerです。
BlueProbeのURL取得・cache生成とQueRyuの条件付き取得・cache履歴を区別します。
旧component-ops/は新ページへの案内です。

`records.html` が証跡・運用の手動完了記録と比較用週次記録を扱います。
両ページの保存先はmyon-workspace-v2、5状態と次アクションを共通化しました。
監査ビルドが生成する13週の観測履歴は従来どおりhistory.jsonに保持します。
旧originからはJSONで移行します。同originの旧記録移行は元データを削除せず、
既存IDを上書きしません。監査独自チェック・旧historyは元のJSONで保持します。
手入力の完了はGitHub closureやマージ許可、CI成功を意味しません。

workspace.js/CSSはPSWBへの還元候補です。PSWBのvendor pinや子リポジトリは
この変更では更新しません。Node 26・Python 3.11+・既存setup-uv方針を維持し、
追加のnpm/Python実行依存やworkflow権限はありません。

### 2026-11-13 継続監査の反映

既存の `workspace.html` を使用し、5状態・検索・表・保存・週次記録を再利用する。PSWBに追加する汎用APIはない。`site/evidence/observations.json.gz` のコメント・レビュー・run/attempt/jobを更新し、固定mainのREADMEから実行手順を照合した。必須チェック規則・期待SHA・独立承認は未確認のまま表示する。

ビルド時に既定ブランチの直近30 runを追加取得する。workflow/eventごとの最新を選び、現main SHAの失敗・bot・旧SHAを分離する。失敗jobは現mainの最新attemptのみを最大100件取得し、欠損・取得エラーを表示する。既定ブランチが取得中に動いた場合は現mainの証拠にしない。ログ本文は取得しない。既存の日次更新・Pages設定は維持する。



## 直前の公開との差分

統合運用の「優先確認」に直前の正常公開との差分を表示します。
既存ビルドが取得する前回の `data.json` と今回の監査値を比較し、
open PR（Draft込み）、追加・更新・一覧からの不在、Issue/PR件数の変化を
「記録・差分」で確認できます。取得日時だけの更新は差分に数えません。
不在をclosed/mergedに読み替えず、閉鎖は既存の明示的な証跡で確認します。
初回は比較元なしと表示し、JSTの週次基準値・13週保存は従来どおりです。

5状態・検索・保存・横スクロールは既存の表示とPSWBを再利用します。
GitHub固有の差分計算は親に保持し、PSWBのAPI追加・vendor pin更新・
公開設定の変更は行いません。公開時にGitHubを再取得するため、
確認版HTMLの固定データは複製しません。

## PSWB #141 統合順序

親Pagesの「PSWB #141 統合順序」から、利用側6件・PSWB #141・親 #262を確認する。
全体ビルドではclosed PRも番号指定で再取得し、head/base/main/merge SHA、各SHAのActions、
mainへの包含、固定mainのvendor-consumers.jsonと各main lockのsource/destinationを照合する。
部分ビルドでは対象8リポジトリがすべて収集範囲にある場合だけ取得する。
取得不能・SHA移動・100runを超える部分取得は完了にしない。skip/取消は成功と分離する。
#141のローカル7失敗はPR本文による既知報告として保持し、独立再現・Actions成功とは区別する。
表示・JSON保存・横スクロールは採用済みPSWBのtable/download_json/scroll_htmlを使用する。
新規の共通UI、PSWB変更、依存・vendor pin・公開設定変更は不要。


## 単一の継続監査入口

`index.html` に既存の統合運用ビューを配置する。`workspace.html`・`evidence.html`・
`dependencies.html`・`operations.html`・`records.html`・`component-ops/` は同じ入口の
対応タブへ案内し、独立した一覧を公開しない。既存のhashと端末内の記録は保持する。

PSWB #141の利用側6件・親 #262・#141は、監査と同じrepo/PR番号で結合する。
閉鎖後も統合工程・台帳・main包含・head/merge/mainのActionsを同じPR行と詳細で確認できる。
取得失敗は現在の証跡へ昇格させず、統合ブロッカーは完了済みPRでも優先表示する。
ローカル7失敗は既知報告としてActionsから分離する。

表の横スクロールは採用済みPSWBの`scroll.js`と`pswb-shell.css`を使用する。
圧縮の継続検証は `compaction.html` に集約し、PSWBの `records.js` でケース検索を行う。
圧縮固有の条件一致・指標検証・履歴移行は `compaction-review.js` が所有する。
有効・無効・辞退と実行状態を分離し、異なるモデル・dataset・tokenizer・template・context・runtime・設定は比較しない。
従来の `compaction-lab-v1` は初回にv2へ移行し、元の保存値を保持する。JSON v1/v2も読込可能。
履歴的なGGUF数値は既存レビューの報告値であり、再計測ではない。クラス別回帰・辞退を含む分母を明示する。
lab #213で対応済みの安全性仕様と、未解消のGGUF実行手順・未実測の実MCP経路を分けて表示する。
既存の独自スクロールボタンは不要。PSWB API・vendor pin・追加依存・Pages設定は変更しない。
公開時の既存producerで最新データを取得し、確認版HTMLの固定スナップショットは公開しない。


REST件数は親側の `collect_repository_counts()` でリポジトリ情報・GET /issues・GET /pullsを独立取得する。両一覧をページ末尾まで読み、PR属性の有無で純Issueを分離する。部分取得は件数を未確認に保ち、合算差はそのまま表示する。追加依存・PSWB変更は不要。

現行PR/Issueと移行8件のコメント・レビュー・現headのrun/attempt/jobも読み取り専用で再取得する。
各集合は最大1000件、Actionsはworkflow/eventごとに最新run・最新attemptを採用する。
取得失敗・途中のhead/state移動は網羅済みにしない。過去attempt・必須チェック規則・ログ本文は別確認。
承認待ちは承認必須が明示されたPRだけに表示し、承認証跡なしと区別する。
生成カタログは観測した親mainの内容を取得し、利用側での採用・再生成とは分けて表示する。
追加のPSWB API・依存・公開設定変更は不要。

## olnm・TalkCompressの利用導線

既存の `index.html#ops` に統合する。olnmのカードIDは維持し、計算・uv tool install / uvx・更新・削除を同じカードで表示する。ErrorRoadRunnerへの接続案は未検証として残す。TalkCompressは代表CLIと期待値、過去の検証記録と今回の確認範囲を分けて表示する。カードのコピー対象は最短例だけで、削除等の任意操作は詳細内へ分ける。

親READMEは短い入口、子READMEと既存olnm Pagesは詳細の正とする。標準ライブラリによる基本実行と開発・ブラウザ・tokenizer依存を区別する。PSWBの採用済みCSS・スクロール・状態・保存UIをそのまま再利用し、vendor/lock・Node 26・setup-uv・公開構成は変更しない。

## Aoi研究監査

`index.html#research` は 🛰️ 継続監査の 🧬 ビュー（🔎・📍・✅ 完了も で絞る）。`site/ui/research-audit.json` の保存済み観測を、一般監査のビルド時刻と分けて表示する。登録状態・理由・構造化根拠、E/P契約、JSONL/表示/cache整合、成立率/判例不変、Q5原文/span・undetermined・理由コード・三経路・cache迂回をケース単位で確認する。

- PR #42のDraft・未マージ・main未導入は2026-10-16時点の履歴。後継#46のマージと現mainの祖先包含は別イベント。
- CI成功はケース専用実行や研究の独立確認を意味しない。保存済み監査mainとビルドmainが異なる場合は再検証を表示する。
- 5状態・検索・表・横スクロール・JSON書出しは既存UIを再利用。PSWB追加API・依存追加は不要。研究データは一般PR一覧の件数へ加算しない。
- 更新時は一次資料と対象SHAを固定しJSONのケース/共通証跡を更新する。Pagesの一般監査ビルドはケース実験を自動再実行しない。


## OnTautoLogy設計と連携JSON

「監査・依存」内の「オントロジー設計」は15エンティティ・11関係の対応と、Python/Node/GraphQL/Rustの境界を表示する。既存Pages・PSWBの表/スクロールを使用し、新しい監査ページは作らない。グラフ計算はOnTautoLogyの責務、GitHub固有の収集と状態は親の責務とする。OnTautoLogy では汎用の芯が `ontautology.py`、この監査（`integration-audit/3` の読み取り・plan・diff・Turtle・移管台帳）が `gh_audit/gh_audit.py` に分かれており、監査の拡張は `gh_audit/` に足す。

`ontautology-snapshot.json` は同じビルドの既存観測から生成する `integration-audit/3`。`unified-data.json.aoi_integration` と同じ内容を配信・保存する。OnTautoLogy の `audit` 入力との互換を固定headで確認するが、未マージのコードをvendorしたりPagesで実行したりしない。OnTautoLogy のチェックアウトでの利用例:

```sh
python -S gh_audit/gh_audit.py audit ontautology-snapshot.json -o graph.json
python -S gh_audit/gh_audit.py plan graph.json
```

run ID/attempt/SHAはrun観測自身の値。check-run IDをActions runへ変換せず、jobのrun/attempt/SHAが一致する時だけ結合する。現headとfiles_headが一致する変更パスのみ出力する。未知属性はsource_recordへ残す。required checks・生成物バイト・main包含などの不足はgapsに保持し、SHAの不一致だけでmain未導入としない。ブラウザの手入力完了は輸出しない。`same_as`/`supersedes` は設計語彙であり、自動推論・既存スキーマの改名はしない。

統合画面の依存順は、親の `ci_status.dependency_plan` に集約する。循環・その下流・欠損依存はblockedへ残し、独立成分は順序を出す。depends_onとchanged_filesは同じビルドの監査観測から証跡レコードへ結合し、取得済みの設定依存を落とさない。完了・前回差分は既存の記録ビューを使用する。PSWBには汎用部品の不足がないため変更しない。


### 最小JSON入口の受入検証

`python -S gh_audit/gh_audit.py audit -` にUTF-8 JSONを渡せる。`plan -`も同じ入力方式。標準入力は1コマンドに1回だけで、引数のない自動ネットワーク取得は行わない。Pythonからは `from gh_audit import gh_audit` の `audit([snapshot])` / `plan(graph)` を直接呼ぶ。

Nodeから呼ぶ場合は OnTautoLogy の `vendor/py_launch.cjs`（親の起動役を SHA 固定で vendor したもの）を通し、`node vendor/py_launch.cjs -- gh_audit/gh_audit.py audit -` とする。標準 `child_process.spawnSync` で直接呼ぶ場合はPython実行ファイルと `['-S', 'gh_audit/gh_audit.py', 'audit', '-']` を引数配列で渡す。`input`は保存したスナップショットのバイト、`shell`は使わず、`timeout`・`maxBuffer`を設定し、起動エラーと終了コードを保持する。0は回答、1は入力エラー、2は循環・欠損等の要確認で、2でもstdoutの回答を捨てない。

受入ケースは、通常の依存順、循環＋下流＋独立成分、未観測の依存先、日本語を含むJSON、不正JSON。Python直接とNode経由で同じ入力・出力・終了コードを比較する。順序と循環の表現は入力配列の並びやPython hash seedに左右されないことを確認する。GraphQL/Rustは実装・性能測定済みと表示しない。GraphQLは取得側、Rustは同じJSON契約の背後で将来差し替える計算層。

親に未マージのOnTautoLogyコードを複製しない。OnTautoLogy #11（`gh_audit/` への分離）がmainへ入った後に取り込み元SHAを固定して再検証する。画面の追加ページ・PSWBの追加APIは不要。


### 収束ボードとOnTautoLogy

既存の「監査・依存」内で収束ボードと観測グラフを表示する。別ページは生成しない。`ontautology-snapshot.json` はPRだけでなくリポジトリ別mainのrun・取得済みjob・固定SHA・Issue・証跡不足を `inventory` に保持し、open PRが0件でも観測を残す。前回差分・完了記録・main失敗は既存の記録・優先確認を利用する。生成物の内容、required checks、コピー一致は未検証のままとする。

```sh
python -S gh_audit/gh_audit.py audit ontautology-snapshot.json -o graph.json
python -S gh_audit/gh_audit.py plan graph.json
node vendor/py_launch.cjs -- gh_audit/gh_audit.py audit ontautology-snapshot.json
```

CLIはOnTautoLogy側の `gh_audit/gh_audit.py` を使う（本体 `ontautology.py` は汎用の芯で、監査グラフの check・reach・why なども `gh_audit/gh_audit.py` から呼ぶ）。ツールごとの `.mjs` は置かない。Nodeは同じCLIを呼び、GraphQLは収集層のみ、Rust置換は同じJSON契約の計算境界だけを対象とする。

#### Flutterアーカイブ前後の未吸収台帳

正本はOnTautoLogyの `examples/flutter-absorption.json`。Pagesビルドは観測済みOTL main SHAで台帳を読み、同じ収束ボードと `ontautology-snapshot.json` へ渡す。台帳未取得は未吸収ゼロと区別する。元のFlutterがactive監査の対象から外れても、OTLに保存した元SHA・ファイル・移管先・受入条件・証跡を残す。これはアーカイブ済みrepoのactive CI監視への再登録ではない。

吸収済みは台帳の状態とし、`python -S gh_audit/gh_audit.py transfers ontautology-snapshot.json` で検証SHA・受入条件・main反映記録の整合性を確認する。CI成功・main包含・機能同等性は独立再検証する。台帳のOTL main導入後に再ビルドすると表示される。新しいページ、Flutterの変更、アーカイブ操作、CI権限変更は不要。
