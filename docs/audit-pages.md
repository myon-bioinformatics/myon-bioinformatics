# 親リポジトリの監査Pages

公開先は https://myon-bioinformatics.github.io/myon-bioinformatics/ 。ポートフォリオのPagesは変更しません。

## 配置と自動更新

`.github/workflows/pages.yml` は関連ファイルのmain push、毎日06:17 JSTで検証後に `python3 -S scripts/build_audit_pages.py` を実行し、共通Pages workflowから `site/dist` を公開します。スケジュールはGitHub側で遅延する場合があります。初回はリポジトリの Settings → Pages → Source を **GitHub Actions** に設定します。GITHUB_TOKENでのPages初期有効化はGitHub側で許可されないため、管理設定を自動的に変更する処理やPATの追加は行いません。

PRではPython標準unittestを実行します（Nodeは使いません）。同一リポジトリのPRのみ、公開2リポジトリ（cli_args,xprobe）の実データで読み取り専用のビルドを追加検証します。PRからPages公開は行いません。実行時はUbuntu 26.04標準のPython 3.11以上を使用し、追加のpip/npm依存は不要です。公開jobにのみpages/id-token権限を与え、データ収集に使うGH_TOKENはGITHUB_TOKENを環境変数で渡します。GitHubトークンをブラウザへ送信しません。

## データと失敗時の動作

提供元は既存の `ci_status.py` / vendored `gh_identity.py`。公開・非archived・指定ownerのリポジトリだけを列挙し、open一覧、詳細時点のhead、そのSHAのcheck-runsとcommit statuses、未解決reviewThreadsを取得します。最後にheadとopen状態を再確認します。途中でhead/stateが変わった場合、一覧やレビューのページが欠落した場合、API制限・通信障害の場合は公開を止めます。CI自体が失敗しているPRは正常な観測結果として掲載します。

前回の `data.json` / `history.json` を公開先から読み、404だけを初回公開として許容します。403/429/5xx・壊れたJSON・サイズ超過は失敗します。失敗したビルドはPages artifactのupload/deployへ進まず、前回の公開内容を維持します。再実行はActionsから行えます。

同じビルドで `vendor_fleet_plan.py` の依存・更新レポート（対象検出、依存グラフ、更新計画、行ごとのSHAと確認日時、前回差分、残る対応）を `data.json` の `fleet` に入れ、`report.html` の「🔗 依存・更新」に表示します。取得は匿名の公開cloneだけで、失敗しても監査の公開は止めず「取得不能」と表示し、古い結果を現在の結果として出しません。残る対応は同じ事実を1件にまとめ、`FLEET-n` の番号を同じ事実に付け続けます。全依存（ノード・関係・出典）は同じ場所の `fleet.jsonld`（JSON-LD）にあります。

![依存・更新ビューと作業画面の列（2026-11-09 の実データ、Chromium）](audit-dashboard-fleet.gif)

`index.html` は 🛰️ 継続監査（下記）。🗑️ 旧「観測ページ」（`observatory_page`・`app.js`・`audit-model.js`・`style.css`・`integration.js`・`integration_plan.py`・`pswb-shell.css`）は削除しました。ビルド時の観測値だけでできる 🔀 統合後の確認は ▥ 概要ビューの表（`_integrations`）、依存順序は 🔗 監査・依存（`#dependencies`）。

「概要」ビューは同じ観測JSONの `repository_counts` と `main_workflows` から、リポジトリ別のオープンPR・純Issue件数と最新main実行の結論を1表に並べます。集計と最新runの選択は `scripts/unified_operations.py` の `repo_overview` が担い、新規の取得は行いません。main CIが失敗しているリポジトリを先頭に寄せて失敗runへのリンクをまとめます。対象は監査の取得範囲（`repository_counts` に載るリポジトリ）で、全公開リポジトリの一覧ではありません。不明な件数は「未取得」と表示し、確認済みの0件と区別します。合計は指標ごとに確認できたリポジトリ数を表示します。

### 🛰️ 継続監査（本番の `index.html`）

![継続監査の優先確認：🕰️・⚠️・📍 で絞り、📍 を変えて ↓ JSON（392×800、Chromium）](audit-dashboard-queue.gif)

`scripts/unified_operations.py` の `dashboard_page()` がビルド時に PySaiyanWeBoo の部品だけで描きます。独自の JS・CSS・テンプレートはありません。`prepare_queue()` は既存の `summarize()` を観測ごとに一度だけ実行し、従来画面と `unified-data.json` の `queue`（順序・優先度・状態・次アクション・判定根拠）へ共有します。Portfolio側で判定を再計算する必要はありません。作業状態の手入力はGitHub状態とは別です。

- 🧰 `add_site_chrome`（`site_chrome()`）：サイトの 5 ページ（🛰️ 継続監査・📄 レポート・🗃️ フォーマットラボ・🗜️ 圧縮・📏 ベンチ）に、ほかのサイトと同じ共通ヘッダー（戻り道の 🏠 ポートフォリオ・🐙 GitHub リポジトリ、⭐ ⚙️ 🌐、☰ そのページの見出し）と、フッターの 🚪（5 ページの一覧。いまのページに印。続いて 🏠 🐙）。ページの一覧は `SITE_PAGES` に 1 回だけ書き、どのページも独自のリンク列を持ちません。
  📱 `PublicationTests.test_btk_walks_every_site_page_in_a_phone_browser`：組み上げた 5 ページを BrowserTestKit（`route_trail.run_plan`、392×800、`page_checks`）が巡り、共通ヘッダーが立ち上がること・ページのエラーがないこと・横はみ出しがないことを確かめる。ブラウザなしで毎回走る側は BlueProbe（`HtmlTree`）が組み上げた DOM を読み、共通ヘッダーと 🚪 が 1 つずつ・🚪 がどこからでもサイトの全ページへ届き今のページに印・どのページの表もそれぞれ横スクロール箱の中、を確かめる。

  ![サイト共通のヘッダーと 🚪：5 ページを巡り、フォーマットラボから 🚪 でベンチへ、🚪 で継続監査へ（392×800、Chromium）](site-chrome-walk.gif)
  🎞️ 撮り直しも BrowserTestKit：`site/dist` を組んでから `uv run --group pages --group browser --with playwright==1.64.0 python -m btklib.evidence_gif docs/site-chrome-walk.gif --serve site/dist --shot "🛰️|/index.html|392x800" --shot "🗃️|/tools/format-lab/index.html|392x800" --shot "📏|/nano-environment-benchmarks.html|392x800" --force`。

- 🧰 `views_html`：🏠 `#home` と 🔎 `#queue`・▥ `#overview`・🔗 `#audit`・▶️ `#ops`・🧬 `#research`・📝 `#records`・📋 `#plan`・📦 `#artifacts`・🗂️ `#tasks`。開くまで `<template>` のまま。
- 🗂️ records ボード（`pswb-records.js`）：🔎 文字・📍 状態・🏷️ 分類（📦 リポジトリ・⚠️ リスク・🕰️ 過去も）で同じ一覧を絞る。
- 📍 状態と ➡️ 次アクションはブラウザ内の下書き。↓ JSON で持ち出し、↑ JSON で戻す（🔎 優先確認・▶️ 実行手順）。
- 判定（`summarize`・`open_membership`・`repo_overview`）は Python。テストはブラウザなしで読める（`tests/test_unified_operations.py`）。
- 📱 `DashboardTests.test_dashboard_in_a_phone_browser`：Playwright があれば 392×800 で全ビューの横はみ出しと絞り込み・↓ JSON を確かめる。`PSWB_GIFS=フォルダ` で GIF を残す。

### 🗃️ フォーマットラボ（`tools/format-lab/`）

![フォーマットラボ：benchmark.json を読み、PNG不足・SHA-256不一致を弾き、全ページ照合（392×800、Chromium）](format-lab-deck.gif)

- 🧩 ページは PySaiyanWeBoo の `formatlab` 部品。`tools/format-lab/build.py` が CLI と 📦 オフライン ZIP を並べて書く。
- 📦 オフライン ZIP の既存 `verify.py` でも、`python verify.py result/benchmark.json --source slides.md --pages result/slide-*.png`（シェルが展開しない場合は各PNGを指定）で原稿・全ページの SHA-256 と順序、計測段階を照合できる。`match` は内容照合であり、PNGのデコード・表示やPPTXの再描画を証明しない。従来の `python verify.py workspace.json` はそのまま利用できる。
- 📱 `PptxBenchmarkTests.test_format_lab_in_a_phone_browser`：公開版と ZIP 版で 🔗 危険なリンクを落とすプレビュー、📦 `pptx_bench.py` の記録と PNG の照合を確かめる。既存 Browser capture evidence の Playwright レーンでサイト巡回とともに実行し、skip は失敗とする（通常 pytest の任意ブラウザ依存は増やさない）。`PSWB_GIFS=フォルダ` で GIF を残す。


## 横断試験監査（Sites試作からの移管）

既存の「▥ リポジトリ概要」→「🔀 統合後の確認」に統合する。ページ・JS・CSS・CI・データベースは追加しない。
Sites の `worker/logic.js` / `worker/ci-ui.js` の判定境界を取り込み、保存・描画・取得処理は親の既存監査と PSWB へ委譲する。
数値比較、ハッシュの再計算、圧縮復元、フレームの実照合、C004 の検証はそれぞれの提供元が実行する。
例えば Aoi の `scripts/c004_evidence.py` は同じrun/attemptとソースを確認し、JUnitと原本ハッシュの全件照合を担う。
親側は再実行せず、その公開証跡を参照する。CIとの照合は既に取得した run の repository・run ID・attempt・head SHA に限り、
最新mainの判定を過去のrunで補わない。null attempt・欠落・重複・不一致を成功と扱わない。

既存の任意入力 `site/integration-evidence.json` の repo 別 report（sha, command, result, facts, source）に
`receipt` を任意追加できる。既存の report はそのまま読める。新規専用台帳は不要。
`sha` はその repo の観測対象コミット、`artifact_source_sha` は成果物に記録されたコミット、
`artifact_sha256` は成果物内容のSHA-256である。ハッシュの書式確認や一致は内容の再ハッシュではない。
`run_id`、`attempt`、`artifact_run_id`、`artifact_attempt` は正整数またはnull、
`scope`、`artifact_scope` は元の実行範囲（未取得はnull）。
`source` は公開の固定コミット・ファイルまたは正確なActions attemptのURLを使う。
個別の `checks` は提供元の報告（pass/fail/unknown/na）と根拠の `detail`。unknown以外には根拠・理由が必要。
C004専用項目は対象試験で省略しない。通常試験では値を作らず省略しunknownとして保持する。

構造の説明用TOON（実測ではない。JSONのreceiptと同じキー）:

```toon
run_id: null
attempt: null
artifact_run_id: null
artifact_attempt: null
scope: null
artifact_scope: null
artifact_source_sha: null
artifact_sha256: null
checks:
  source_sha:
    status: unknown
  artifact_hash:
    status: unknown
  scope:
    status: unknown
  run_relation:
    status: unknown
  analysis:
    status: unknown
  negative:
    status: unknown
  compression:
    status: unknown
  frames:
    status: unknown
  c004_same:
    status: unknown
  c004_other:
    status: unknown
  regression:
    status: unknown
  failure_evidence:
    status: unknown
```

出力は既存 `unified-data.json` と `integration-audit.md`（[横断試験監査](https://myon-bioinformatics.github.io/myon-bioinformatics/integration-audit.md)）である。
Markdownは総括・リポジトリ別の記録数と次の対応、C004提供元ステップを示し、詳細は同じ文書の単一TOONブロックに収録する。
TOONは既存Ironmate固定版 `vendor/json_structure.py` の `dump_toon` / `parse_toon` を使用し、
`schema: integration-audit-markdown/1`、`built_at`、`integrations`、`c004_producer_steps` を返す。
同じ公開 `unified-data.json` の値・型・null・履歴・全根拠を保持し、集約表示の記録数を合格数として扱わない。
大きな重複明細表は不要。HTMLは既存PSWBの監査表示を維持し、互換用途の既存JSONも生成する。
独自TOON/CSV/TSV/Base64デコーダーは移植しない。
生のExcel・添付・Base64・原本は提供元の成果物として維持する。私的なSites台帳の内容は公開しない。
古いSitesのD1/R2・認証・12 repo固定ホワイトリスト・専用UI・同期APIは親への移管対象外。
観測範囲は既存の公開非archived repo監査に従う。監視やPages生成がSitesアクセス不能で止まってはならない。


### 並列化 × 計算省略（提供元の比較証跡）

既存reportの `receipt.performance` にのみ記録する。同じ公開証跡の範囲内で、
処理対象・実行環境・省略条件を固定した対照比較である。既存のMarkdown＋TOON出力と
PSWBの「参照・検証記録」に同じ条件別明細を表示し、別ページ・台帳・履歴は作らない。
各行は serial / xdist / nagoyaction と skip（無/有）、workers の組で区別し、
serialとの2×2対照を各並列方式で比較する。未実行の行は追加不要であり、
値が未測定なら null（ゼロとは区別）。結果一致は時間短縮やCI成功から推定しない。

```toon
workload: 固定入力・処理範囲
environment: 固定SHA・Python・OS・CPU・キャッシュ状態
skip_condition: 同一条件で検証済み結果を再利用可能な場合だけ
rss_method: 全対象プロセスの同時RSS合計のピークを観測
energy_method: null
lanes[1]:
  - executor: serial
    skip: false
    workers: 1
    wall_seconds: null
    peak_tree_rss_bytes: null
    estimated_energy_j: null
    result_match: unknown
    detail: 測定未実施（説明用、実データではない）
```

- Aoiで対象処理、独立な解析・結果一致を検証する。既存 `nagoyaction.workflow_cache_replay` と
  `nagoyalib.parallel.execute_dependencies` の実行境界は[Aoi固定SHAのREADME](https://github.com/myon-bioinformatics/Aoi/blob/d812476df9dbbabb7b7fc6c641f1f0f12988604d/nagoyaction/README.md)を参照する。
  xdistは既に導入された環境でのみ比較し、新規依存を追加しない。
- [Aoiの既存nano計測](https://github.com/myon-bioinformatics/Aoi/blob/d812476df9dbbabb7b7fc6c641f1f0f12988604d/scripts/nano/benchmark.py) の
  RSSはバリア時点の合計や個々のプロセスの最大値を区別する。個別ピークの単純加算を
  全プロセス同時ピークに転用しない。対象ツリー全体の同時観測がなければ null。
- 推定Jには推定方法が必須。測定対象・反復数・集約方法・原本の実行識別子（run/attempt等）・
  出力照合の根拠または欠測理由は detail と固定sourceに残す。実測値と推定値を混同しない。
- 親は各行をそのまま比較表示し、異なるworkload・環境・計測法の値から速度比や省エネ率を算出しない。
  提供元の結果一致（pass/fail/unknown）、現在SHA、CI、計測値は独立。
  実計測がない場合は成功扱いせず「未測定」と表示する。

### 2026-12-21 移管総括

- [親 #677](https://github.com/myon-bioinformatics/myon-bioinformatics/pull/677) は統合済み（`8693e6d68853dbc144a1e237e76c7af3af7f3bcc`）。[統合後Pages CI](https://github.com/myon-bioinformatics/myon-bioinformatics/actions/runs/50074885681) は成功。試作の判定境界は吸収済みであり、再移植しない。
- 比較基準：親main [`de703cc2`](https://github.com/myon-bioinformatics/myon-bioinformatics/commit/de703cc2c1dbd71c867763f06432689febf183bf) の `site/integration-evidence.json` にはAoiの33件の公開証跡（receiptあり）が存在する。履歴・未検証を含み、全件現行main成功ではない。
- 今後の単一運用入口は親GitHub Pages・Markdown+TOON・公開提供元証跡。Aoiが結合試験、NagoyActionが実行・証跡保持、SSIS/FFSS/PythDRagorasが計算、OnTautoLogyが関係付け、DRAW/BTKが描画・実描画確認、親が観測と表示を担う。
- 定期監視では旧Sitesへの同期・読出し・認証・再公開を一切行わない。私的記録の公開移管は行わず、試作の再取得ができない場合も正規提供元と既存台帳のみで継続する。旧試作は運用終了し、今後公開・再利用しない。所有者の承認により閉鎖してよい。
- 並列化×計算省略の初回実測は [Aoi #523](https://github.com/myon-bioinformatics/Aoi/pull/523) の[固定版証跡](https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221.md) を既存 `site/integration-evidence.json` の2環境・12条件行に採録した。36試行・108 JUnit結果一致、123命題の出力ダイジェスト一致。CPython 3.12/3.15 ともこのC003の3検査では直列＋再利用が最速（3.12: 4.726→1.826秒、3.15: 4.955→1.956秒）。全プロセス合計ピークRSSの標本値、CPU依存の推定J、xdist・NagoyActionとの比較も同じTOONに含める。実電力・他の検査・全CI性能は未測定。計測時のPRのshaとその後のマージ・CIは別記し、最新mainの検査成功へ転用しない。
- 残る作業は、現行SHAでの必須結合試験、独立解析・反例・同一run/別run・圧縮復元・全フレーム、並列化×計算省略の時間/CPU/全ツリーRSS/推定Jの確認。機能完了と証拠完了を区別し、未計測を成功と扱わない。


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

横に長い表・行は PSWB の `scroll_html`（`data-ui-scroll`）と `pswb-scroll.js`。🛰️ 継続監査・📏 週次計測台帳とも CSS はページに埋め込み、`pswb-shell.css` は生成しません。`pswb-scroll.js` / `pswb-records.js` は固定の PSWB から出力し、`pages-source.zip` にも同梱します。

## 週次記録と手入力

サイドナビの「週次計測台帳」は、[`site/nano-environment-benchmarks.md`](../site/nano-environment-benchmarks.md) を
固定した Markdown プロジェクトの `markdown_to_html(heading_ids=True)` で変換して公開します。
同じ原稿から `table_of_contents()` で週次の見出しへ移動する目次を生成します。別の目次原稿・HTMLページは管理しません。
件数・容量・セットアップ時間の前後値、比較条件、未計測・悪化、公開 PR とログの出典を掲載します。
数値の3列は表示側で右揃えにし、広い表は既存のスクロール操作を使います。
更新する場合は公開証跡を確認した行を Markdown に追記すると、main の次回 Pages ビルドで反映されます。

毎週最初の正常生成をISO週・JST基準で `history.json` に保存し、直近13週を次回公開へ引き継ぎます。同じ週の再実行ではその週の基準値を上書きしません。最新の一覧は毎回更新します。完了した項目がopen一覧から消えた場合、ブラウザの完了記録には前回の観測として残し、現行の作業キューには再混入させません。観測一覧からの消失はmerged/closedと断定しません。初回の週次履歴は1件です。

個人の状態・メモ・優先度・完了日・共通化進捗はブラウザのlocalStorageに保存し、観測JSONの更新で上書きしません。過去に保存済みの手入力記録JSONはPagesの「JSON読込」で復元できます。旧サービスへのアクセスは不要です。端末間の移行も同じです。共通web_uiレポートのJSON形式は既存 `gh_ops.py records-import` で `site/records.jsonl` に取り込めます。共通化は証拠を確認して手動更新し、タイトルから抽出する監査軸を適合判定と混同しないでください。

## ローカル検証

```sh
python3 -S -m unittest discover -s tests -p test_ci_status.py
python3 -S -m unittest discover -s tests -p test_audit_pages.py
python3 -S -m unittest discover -s tests -p test_unified_operations.py
# GH_TOKENを環境変数に設定した上で実データを検証する場合
python3 -S scripts/build_audit_pages.py --repos cli_args,xprobe --previous '' --previous-history ''
# 依存・更新だけ（GitHub APIもトークンも不要）
python3 -S tools/vendor_fleet_plan.py report --fetch --format markdown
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
🛰️ 継続監査の 🔗 監査・依存（`index.html#audit`）と生成レポートに表示する。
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

## 統合判断（producer）

同じリポジトリのPR変更パスを比較し、重複ファイルと共通workflowを列挙する。重複パスは実際の内容競合を意味しない。変更パスは全ページ取得し、PR詳細の件数と照合する。取得途中のhead・base SHA/ref変更やページ欠落は公開を止める。最新headのCIはcheck-runsとcommit statusesを全ページ集計し、required checksの指定との照合は未実施と明記する。依存順序は `ci_status.dependency_plan`（graphlib）で計算し、🔗 監査・依存に表示する。旧 `integration.js`・`integration_plan.py`（ブラウザで依存を書き換えて再計算する画面）は削除した。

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

## GitHub検証証跡（`evidence-data.json`）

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

🛰️ 表示は継続監査の 🔎 優先確認（カードの 🔍）。


## 重複画面の整理

依存・統合順序は `index.html#dependencies` に統一し、別の依存表を生成しません。作業状態は調査中・着手中・完了・保留・ブロッカーに統一し、既存の保存値は読込時に移行します。GitHubのopen/closedとは別です。

PSWB #134へ5状態の手順カードとフィルタを還元しました。採用先のvendor pin更新はPSWBのmain統合後に行います。証跡ビューはレビューSHA/run/attempt/job、運用ガイドは実行手順を扱うため、現段階では役割の異なる画面として維持します。監査のPR一覧・依存計算の複製は追加しません。

## PSWB 運用部品

📌 PSWB は `pyproject.toml` の `pages` グループで main のコミットに固定し、`reusable-pages-static.yml` の `PSWB` と同じ文字列にそろえる（`tests/test_workflows.py`）。動かすときは両方を書き換えて `uv lock`。
見出し・観測日時・ビルド時の観測JSON保存・横スクロールは PSWB を利用します。
横スクロールさせたい行・表は markup に `data-ui-scroll="row"` / `"table"` を書き、PSWB の `pswb-scroll.js` がそのまま拾います（以前の接続用 `scroll-controls.js` は削除）。
生成する `pswb-scroll.js` / `pswb-records.js` は同じ固定の PSWB から出力し、ソースZIPにも収録します。
ブラウザの作業記録JSONとビルド時の観測JSONは別です。取得・CI判定・依存計算は親側に残します。

## 🗑️ 旧ページの整理

`workspace.html`・`evidence.html`・`operations.html`・`records.html`・`component-ops/` と、その JS・CSS（`workspace.js`・`evidence.js`・`evidence-model.js`・`operations.js`・`records.js`・`hub.js` ほか）は削除しました。🛰️ 継続監査（PySaiyanWeBoo の views・records）が同じ役目を持ちます。旧ページ名の ↪️ 案内ページも書きません（`dependencies.html` を含め、各ビューは `index.html#queue`・`#audit`・`#ops`・`#records`）。📍 状態・➡️ 次アクションはボードごとの下書き（↓↑ JSON）で、旧 `myon-workspace-v2` の記録は移しません。

### 2026-11-13 継続監査の反映

🛰️ 継続監査（当時は `workspace.html`）で5状態・検索・表・保存を使う。`site/evidence/observations.json.gz` のコメント・レビュー・run/attempt/jobを更新し、固定mainのREADMEから実行手順を照合した。必須チェック規則・期待SHA・独立承認は未確認のまま表示する。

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


## Portfolio監査の引き継ぎ

この節は [親 #690](https://github.com/myon-bioinformatics/myon-bioinformatics/issues/690) の監査索引。2026-12-20 の確認時点を記録し、現行サイトの全項目を再検査したという意味ではない。

| 範囲 | 確認した記録 | 継続する場所 |
| --- | --- | --- |
| HTML・アクセシビリティ | [Portfolio #616](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/616) は終了。HTML属性のインラインイベント69件は、スクリプト内の代入を拾った誤検出と[訂正](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/616#issuecomment-7865321447)されている。 | 言語混在・画像の実表示などは [Portfolio #627](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/627)。 |
| メタタグ・重複CSS | [Portfolio #624](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/pull/624) はトップと `/tools/` のメタタグを追加。 [#621の終了記録](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/621#issuecomment-7866788126)では、非推奨 `align=` は誤検出、重複CSSは削減されたが `!important` がゼロになったわけではない。 | 29プロジェクト共通テンプレートのメタタグは別範囲。 |
| Wave Record Lab | [Portfolio #608](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/608) の6契約は設計段階。Aoiによる統合実証とは区別する。 | [横断ユースケース](cross-repository-use-cases.md#wave-record-lab-portfolio-608)。 |
| 固定版 | ファイル単位のロックと生成資産のロックは区別する。 | [Portfolioの固定版記録](vendor-lock-reconciliation.md#portfolio-lock-observation-2026-12-20)。 |

## 単一の継続監査入口

`write_workspace` が `index.html` に 🛰️ 継続監査を直接書く。旧ページ名（`workspace.html`・`evidence.html`・
`dependencies.html`・`operations.html`・`records.html`・`component-ops/`）は公開しない。

PSWB #141の利用側6件・親 #262・#141は、監査と同じrepo/PR番号で結合する。
閉鎖後も統合工程・台帳・main包含・head/merge/mainのActionsを同じPR行と詳細で確認できる。
取得失敗は現在の証跡へ昇格させず、統合ブロッカーは完了済みPRでも優先表示する。
ローカル7失敗は既知報告としてActionsから分離する。

表の横スクロールは採用済みPSWBの`scroll.js`を使用する。
🗜️ 圧縮の継続検証は `compaction.html`。中身は `site/ui/compaction.page.json`（`web-ui-page/1` のデータ）で、Pagesビルドが PSWB の `page_document` で描く（独自の HTML・JS なし）。
6 つのタブ（優先候補・測定ケース・モデル別・説明差分・🧾 時系列・採用条件）と、PSWB の 🧾 `journal`：型つきの記録（実行完了のときだけ測定値、正解 ≤ 判定可能、辞退 ≤ 試行）、🎯 精度・🙅 辞退率、🆚 同じ条件の無効／有効の最新どうしの比較、✏️ 🗑️ ↓↑ JSON。記録はブラウザの `ui-journal:compaction`。旧 `compaction-lab-v1/v2` の記録は移さない。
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

「監査・依存」内の「オントロジー設計」は15エンティティ・11関係の対応と、Python/Node/GraphQL/Rustの境界を表示する。既存Pages・PSWBの表/スクロールを使用し、新しい監査ページは作らない。グラフ計算はOnTautoLogyの責務、GitHub固有の収集と状態は親の責務とする。OnTautoLogy では汎用の芯が `ontautology.py`、この監査（`integration-audit/3` の読み取り・plan・diff・Turtle・移管台帳）が `tautolib/gh_audit.py` に分かれており、監査の拡張は `tautolib/gh_audit.py` に足す。

`ontautology-snapshot.json` は同じビルドの既存観測から生成する `integration-audit/3`。`unified-data.json.aoi_integration` と同じ内容を配信・保存する。OnTautoLogy の `audit` 入力との互換を固定headで確認するが、未マージのコードをvendorしたりPagesで実行したりしない。OnTautoLogy のチェックアウトでの利用例:

```sh
python -S tautolib/gh_audit.py audit ontautology-snapshot.json -o graph.json
python -S tautolib/gh_audit.py plan graph.json
```

run ID/attempt/SHAはrun観測自身の値。check-run IDをActions runへ変換せず、jobのrun/attempt/SHAが一致する時だけ結合する。現headとfiles_headが一致する変更パスのみ出力する。未知属性はsource_recordへ残す。required checks・生成物バイト・main包含などの不足はgapsに保持し、SHAの不一致だけでmain未導入としない。ブラウザの手入力完了は輸出しない。`same_as`/`supersedes` は設計語彙であり、自動推論・既存スキーマの改名はしない。

統合画面の依存順は、親の `ci_status.dependency_plan` に集約する。循環・その下流・欠損依存はblockedへ残し、独立成分は順序を出す。depends_onとchanged_filesは同じビルドの監査観測から証跡レコードへ結合し、取得済みの設定依存を落とさない。完了・前回差分は既存の記録ビューを使用する。PSWBには汎用部品の不足がないため変更しない。


### 最小JSON入口の受入検証

`python -S tautolib/gh_audit.py audit -` にUTF-8 JSONを渡せる。`plan -`も同じ入力方式。標準入力は1コマンドに1回だけで、引数のない自動ネットワーク取得は行わない。Pythonからは `from tautolib import gh_audit` の `audit([snapshot])` / `plan(graph)` を直接呼ぶ。

Nodeから呼ぶ場合は OnTautoLogy の `vendor/py_launch.cjs`（親の起動役を SHA 固定で vendor したもの）を通し、`node vendor/py_launch.cjs -- tautolib/gh_audit.py audit -` とする。標準 `child_process.spawnSync` で直接呼ぶ場合はPython実行ファイルと `['-S', 'tautolib/gh_audit.py', 'audit', '-']` を引数配列で渡す。`input`は保存したスナップショットのバイト、`shell`は使わず、`timeout`・`maxBuffer`を設定し、起動エラーと終了コードを保持する。0は回答、1は入力エラー、2は循環・欠損等の要確認で、2でもstdoutの回答を捨てない。

受入ケースは、通常の依存順、循環＋下流＋独立成分、未観測の依存先、日本語を含むJSON、不正JSON。Python直接とNode経由で同じ入力・出力・終了コードを比較する。順序と循環の表現は入力配列の並びやPython hash seedに左右されないことを確認する。GraphQL/Rustは実装・性能測定済みと表示しない。GraphQLは取得側、Rustは同じJSON契約の背後で将来差し替える計算層。


### 収束ボードとOnTautoLogy

既存の「監査・依存」内で収束ボードと観測グラフを表示する。別ページは生成しない。`ontautology-snapshot.json` はPRだけでなくリポジトリ別mainのrun・取得済みjob・固定SHA・Issue・証跡不足を `inventory` に保持し、open PRが0件でも観測を残す。前回差分・完了記録・main失敗は既存の記録・優先確認を利用する。生成物の内容、required checks、コピー一致は未検証のままとする。

#### Flutterアーカイブ前後の未吸収台帳

正本はOnTautoLogyの `examples/flutter-absorption.json`。Pagesビルドは観測済みOTL main SHAで台帳を読み、同じ収束ボードと `ontautology-snapshot.json` へ渡す。台帳未取得は未吸収ゼロと区別する。元のFlutterがactive監査の対象から外れても、OTLに保存した元SHA・ファイル・移管先・受入条件・証跡を残す。これはアーカイブ済みrepoのactive CI監視への再登録ではない。

吸収済みは台帳の状態とし、`python -S tautolib/gh_audit.py transfers ontautology-snapshot.json` で検証SHA・受入条件・main反映記録の整合性を確認する。CI成功・main包含・機能同等性は独立再検証する。台帳のOTL main導入後に再ビルドすると表示される。新しいページ、Flutterの変更、アーカイブ操作、CI権限変更は不要。
