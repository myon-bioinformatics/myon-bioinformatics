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

![継続監査の優先確認：🕰️・⚠️・📍 で絞り、📍 を変えて ↓ JSON（392×800 px、Chromium）](audit-dashboard-queue.gif)

`scripts/unified_operations.py` の `dashboard_page()` がビルド時に PySaiyanWeBoo の部品だけで描きます。独自の JS・CSS・テンプレートはありません。`prepare_queue()` は既存の `summarize()` を観測ごとに一度だけ実行し、従来画面と `audit.md` のTOONの `queue`（順序・優先度・状態・次アクション・判定根拠）へ共有します。Portfolio側で判定を再計算する必要はありません。作業状態の手入力はGitHub状態とは別です。

- 🧰 `add_site_chrome`（`site_chrome()`）：サイトの 5 ページ（🛰️ 継続監査・📄 レポート・🗃️ フォーマットラボ・🗜️ 圧縮・📏 ベンチ）に、ほかのサイトと同じ共通ヘッダー（戻り道の 🏠 ポートフォリオ・🐙 GitHub リポジトリ、⭐ ⚙️ 🌐、☰ そのページの見出し）と、フッターの 🚪（5 ページの一覧。いまのページに印。続いて 🏠 🐙）。ページの一覧は `SITE_PAGES` に 1 回だけ書き、どのページも独自のリンク列を持ちません。
  📱 `PublicationTests.test_btk_walks_every_site_page_in_a_phone_browser`：組み上げた 5 ページを BrowserTestKit（`route_trail.run_plan`、392×800 px、`page_checks`）が巡り、共通ヘッダーが立ち上がること・ページのエラーがないこと・横はみ出しがないことを確かめる。ブラウザなしで毎回走る側は BlueProbe（`HtmlTree`）が組み上げた DOM を読み、共通ヘッダーと 🚪 が 1 つずつ・🚪 がどこからでもサイトの全ページへ届き今のページに印・どのページの表もそれぞれ横スクロール箱の中、を確かめる。

  ![サイト共通のヘッダーと 🚪：5 ページを巡り、フォーマットラボから 🚪 でベンチへ、🚪 で継続監査へ（392×800 px、Chromium）](site-chrome-walk.gif)
  🎞️ 撮り直しも BrowserTestKit：`site/dist` を組んでから `uv run --group pages --group browser --with playwright==1.64.0 python -m btklib.evidence_gif docs/site-chrome-walk.gif --serve site/dist --shot "🛰️|/index.html|392x800" --shot "🗃️|/tools/format-lab/index.html|392x800" --shot "📏|/nano-environment-benchmarks.html|392x800" --force`。

- 🧰 `views_html`：🏠 `#home` と 🔎 `#queue`・▥ `#overview`・🔗 `#audit`・▶️ `#ops`・🧬 `#research`・📝 `#records`・📋 `#plan`・📦 `#artifacts`・🗂️ `#tasks`。開くまで `<template>` のまま。
- 🗂️ records ボード（`pswb-records.js`）：🔎 文字・📍 状態・🏷️ 分類（📦 リポジトリ・⚠️ リスク・🕰️ 過去も）で同じ一覧を絞る。
- 📍 状態と ➡️ 次アクションはブラウザ内の下書き。↓ JSON で持ち出し、↑ JSON で戻す（🔎 優先確認・▶️ 実行手順）。
- 判定（`summarize`・`open_membership`・`repo_overview`）は Python。テストはブラウザなしで読める（`tests/test_unified_operations.py`）。
- 📱 `DashboardTests.test_dashboard_in_a_phone_browser`：Playwright があれば 392×800 px で全ビューの横はみ出しと絞り込み・↓ JSON を確かめる。`PSWB_GIFS=フォルダ` で GIF を残す。

### 🗃️ フォーマットラボ（`tools/format-lab/`）

- 📝 ページは Markdown＋TOON の原稿 `tools/format-lab/index.md` 1 枚。`scripts/build_audit_pages.py` の `publish_markdown()` が 📏 ベンチ台帳と同じ道で描く：文章は `vendor/markdown.py`、```` ```toon ```` の表・リンク・バッジは PySaiyanWeBoo の `render_market`（ページ部品）。独自の JS・CSS・パーサーはなく、ページは何も実行しない。
- 🖥️ `rich_markdown(..., terminal=True)` で同じ原稿をリッチ端末にも描く（`render_market.terminal_fence_renderers`）。
- 🧰 CLI（`inspect_format.py`・`pptx_bench.py`・`verify.py`）はページの横に置き、📦 `format-lab.zip` は原稿と 3 つの CLI。`python verify.py result/benchmark.json --source slides.md --pages result/slide-*.png`（シェルが展開しない場合は各PNGを指定）で原稿・全ページの SHA-256 と順序、計測段階を照合できる。`match` は内容照合であり、PNGのデコード・表示やPPTXの再描画を証明しない。
- ✅ `tests/test_format_lab_pptx.py`：受領証の段階・`reason` を原稿の TOON と `verify.py` で突き合わせ、ページ・ZIP・端末が同じ原稿から出ることを確かめる。📱 ページはサイト巡回（`test_btk_walks_every_site_page_in_a_phone_browser`）が 392×800 px で通る。


## 横断試験監査（Sites試作からの移管）

既存の「▥ リポジトリ概要」→「🔀 統合後の確認」に統合する。ページ・JS・CSS・CI・データベースは追加しない。
Sites の `worker/logic.js` / `worker/ci-ui.js` の判定境界を取り込み、保存・描画・取得処理は親の既存監査と PSWB へ委譲する。
数値比較、ハッシュの再計算、圧縮復元、フレームの実照合、C004 の検証はそれぞれの提供元が実行する。
例えば Aoi の `scripts/c004_evidence.py` は同じrun/attemptとソースを確認し、JUnitと原本ハッシュの全件照合を担う。
親側は再実行せず、その公開証跡を参照する。CIとの照合は既に取得した run の repository・run ID・attempt・head SHA に限り、
最新mainの判定を過去のrunで補わない。null attempt・欠落・重複・不一致を成功と扱わない。

本書末尾の正規入力「公開結合試験証跡」の TOON 内の repo 別 report（sha, command, result, facts, source）に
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

出力は単一の `audit.md`（[継続監査・Markdown＋TOON](https://myon-bioinformatics.github.io/myon-bioinformatics/audit.md)）である。旧MD・JSONの重複出力は廃止する。
Markdownは総括・リポジトリ別の記録数と次の対応、C004提供元ステップを示し、詳細は同じ文書の単一TOONブロックに収録する。
TOONは既存Ironmate固定版 `vendor/json_structure.py` の `dump_toon` / `parse_toon` を使用し、
`schema: integrated-operations/1` の監査データ全体（queue・run・証跡・履歴・欠測を含む）を返す。
値・null・履歴・全根拠を保持し、集約表示の記録数を合格数として扱わない。
生のTOONが必要な場合も同じ `audit.md` の単一ブロックを既存Markdownパーサーの `extract_code_blocks()` で取り出す。完全な監査データの別ファイルを重複公開しない。
大きな重複明細表は不要。HTMLは既存PSWBの監査表示を維持し、別責務の提供元・原本契約は維持する。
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
- 並列化×計算省略の初回実測は [Aoi #523](https://github.com/myon-bioinformatics/Aoi/pull/523) の[固定版証跡](https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221.md) を本書末尾の正規TOONの2環境・12条件行に採録した。36試行・108 JUnit結果一致、123命題の出力ダイジェスト一致。CPython 3.12/3.15 ともこのC003の3検査では直列＋再利用が最速（3.12: 4.726→1.826秒、3.15: 4.955→1.956秒）。全プロセス合計ピークRSSの標本値、CPU依存の推定J、xdist・NagoyActionとの比較も同じTOONに含める。実電力・他の検査・全CI性能は未測定。計測時のPRのshaとその後のマージ・CIは別記し、最新mainの検査成功へ転用しない。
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

CLIの終了コードは、確認済みの不整合なし・全Artifact検査済みが `0`、不整合ありが `1`、入力や出力のエラーが `2`、不整合の確認なし・検査範囲に未取得または一部検証を含む場合が `3`。監査ダッシュボードのビルドに指定すると「公開Artifact」タブと `audit.md` のTOONに結果が出る。ダッシュボードでは不整合も観測結果として掲載する。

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

同一リポジトリの base/head 一致に加え、📜 `site/dependencies.toon` で
提供元→利用側→親の固定SHA更新を明示できる。依存はタイトルから推測しない。
例（説明用ID。実際の観測IDに置き換える）:

```toon
edges:
  "consumer#12"[1]: provider#34
tasks[1]:
  - id: parent-pin-update
    kind: pin-update
    depends_on[1]: consumer#12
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

Pagesで `site/ui/` の画面・データ境界を使用する。旧Sitesは運用終了。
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

本書末尾の `toon integration-evidence` ブロックのみを正規入力とする。`schema: integration-evidence/1` の `reports` はリポジトリ名をキー、記録の配列を値とする。欠落・重複・不正TOONを空集合で代替しない。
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
🗜️ 圧縮の継続検証は `compaction.html`。中身は 📜 `site/ui/compaction.page.toon`（`pswb-page/1` のデータの TOON 原本）で、Pagesビルドが PSWB の `page_document` で描く（独自の HTML・JS なし）。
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

`index.html#research` は 🛰️ 継続監査の 🧬 ビュー（🔎・📍・✅ 完了も で絞る）。`site/ui/research-audit.toon` の保存済み観測を、一般監査のビルド時刻と分けて表示する。登録状態・理由・構造化根拠、E/P契約、JSONL/表示/cache整合、成立率/判例不変、Q5原文/span・undetermined・理由コード・三経路・cache迂回をケース単位で確認する。

- PR #42のDraft・未マージ・main未導入は2026-10-16時点の履歴。後継#46のマージと現mainの祖先包含は別イベント。
- CI成功はケース専用実行や研究の独立確認を意味しない。保存済み監査mainと一般監査で観測したAoi mainが異なる場合は再検証を表示し、一般監査のmainが未取得なら明示する。
- 5状態・検索・表・横スクロールは既存UIを再利用。TOON原本を公開し、従来の公開 `research-audit.json` は同じTOONから生成する機械用の派生形式として維持する。PSWB追加API・依存追加は不要。研究データは一般PR一覧の件数へ加算しない。
- 更新時は一次資料と対象SHAを固定しTOONのケース/共通証跡を更新する。形式の移行だけでは2026-11-14の観測日時・対象SHA・判定を更新しない。Pagesの一般監査ビルドはケース実験を自動再実行しない。


## OnTautoLogy設計と連携JSON

「監査・依存」内の「オントロジー設計」は15エンティティ・11関係の対応と、Python/Node/GraphQL/Rustの境界を表示する。既存Pages・PSWBの表/スクロールを使用し、新しい監査ページは作らない。グラフ計算はOnTautoLogyの責務、GitHub固有の収集と状態は親の責務とする。OnTautoLogy では汎用の芯が `ontautology.py`、この監査（`integration-audit/3` の読み取り・plan・diff・Turtle・移管台帳）が `tautolib/gh_audit.py` に分かれており、監査の拡張は `tautolib/gh_audit.py` に足す。

`ontautology-snapshot.json` は同じビルドの既存観測から生成する `integration-audit/3`。`audit.md` のTOONの `aoi_integration` と同じ内容を配信・保存する。OnTautoLogy の `audit` 入力との互換を固定headで確認するが、未マージのコードをvendorしたりPagesで実行したりしない。OnTautoLogy のチェックアウトでの利用例:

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

## 公開結合試験証跡（正規TOON）

旧入力JSONの40件を値・型・順序・欠測を保持して集約した。今後はこのブロックだけを更新する。公開根拠のない判定や旧SHAからの昇格は禁止。

~~~toon integration-evidence
schema: integration-evidence/1
reports:
  Aoi[71]:
    - sha: e564b04d0741051bbb886822165ef371a7b42d1c
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Historical Aoi main SHA; not the currently observed main."
      facts[9]: "Verified tree cbb336a1d47c536f8607b7d351a6d1549f4ea3cb. External fixed refs: SSIS 40ca898aef7441c72c6cd69520ce6bdaa1d79b0b; FFSS 493e4babc8d1d8a1297bfa4ae331554bae4f5df0; OnTautoLogy 3a05bbbba21b13f872557a2257d9db701a5af26c; TalkCompress 031ebd863e5c149c79a8607f6902d343c5786a3e.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/job/155833840023","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/artifacts/17316116886","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/artifacts/17316251496","GitHub artifact metadata: nonexpired at 2026-12-20 JST; expiry 2027-03-19T15:19:51Z. Archive digest was independently verified against the downloaded ZIP on 2026-12-20 JST.","Source: https://github.com/myon-bioinformatics/Aoi/blob/e564b04d0741051bbb886822165ef371a7b42d1c/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/e564b04d0741051bbb886822165ef371a7b42d1c/scripts/c004_evidence.py",Observed 2026-12-20 JST; later main df874b5683e06d3276fbc7cce2c9aaaca2e922d1 has no observed dedicated C004 run in queried push/schedule/workflow_dispatch events. Do not transfer these pass verdicts to that SHA.,"Independent archive inspection on 2026-12-20 JST: Python 3.12, SHA-256 equals GitHub digest; ZIP CRC valid; 12 distinct evidence indexes, 92 referenced payload files with matching size and SHA-256, zero missing/extra payload files; separate embedded JUnit has 16 testcase elements, suite tests=118, errors=failures=skipped=0. Every index identifies the original Aoi commit/tree, run 50504119176 attempt 1 and the same four external checkout commit/tree records. No claim of latest-main test execution.",Saved analytic comparison has 81 consecutive observations (steps 0–80); all stored energy and gradient verdicts true. Maximum absolute energy difference 4.440892098500626e-16 kJ/mol; maximum gradient difference 2.4868995751603507e-14 kJ/(mol nm). Final distance difference 2.8959170117470734e-08 nm. Archive inspection is not a new physics calculation or browser replay.
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/attempts/1"
      receipt:
        run_id: 50504119176
        attempt: 1
        artifact_run_id: 50504119176
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: e564b04d0741051bbb886822165ef371a7b42d1c
        artifact_sha256: 34c20ad85ff205d7d0c6613bdd1847071ed78dfe085ed18f35e06833e89ef914
        checks[12:]{status,detail}:
          source_sha: pass,Producer verifier printed exact commit and tree; artifact metadata also identifies the same run head.
          scope: pass,"Producer verifier reconciled required JUnit case IDs and external fixed checkout SHAs. Independent archive inspection confirms 12 distinct indexes, 92 payloads and embedded JUnit. No exact workflow scope label is stored in index; artifact_scope remains null."
          regression: pass,16 passed and 102 subtests passed; verifier confirmed all 12 required C004 cases with no failed/skipped required cases.
          analysis: pass,"Fixed isolated two-atom fixture: stride-one accepted states, independent SSIS radial energy/gradient, midpoint, final minimum and convergence assertions."
          negative: pass,Required bad PDB/forcefield and nine tampered-receipt subcases reject before later output; not a claim about every possible invalid input.
          compression: pass,"Required TalkCompress case checks exact restored source bytes, corrupt packet rejection, and identical replay verdict for the tested records."
          frames: pass,"All recorded stride-one frames, graph nodes and embedded HTML observation arrays matched; no claim of actual browser playback."
          run_relation: pass,Saved-run replay and different-run negative are required and passed.
          c004_same: pass,Saved same-run proposition replay preserves original verdict bytes; energy-decrease proposition is asserted in the real pipeline.
          c004_other: pass,"Identical observations from distinct runs yield reason different_run, verdict null and observation null."
          artifact_hash: pass,"Downloaded original ZIP; independently recomputed SHA-256 equals published digest, CRC valid, all 92 indexed file lengths and digests match (12 indexes)."
          failure_evidence: unknown,Successful producer run retained original receipts and negative-case diagnostics; actual failing CI attempt and retry retention not observed.
    - sha: e564b04d0741051bbb886822165ef371a7b42d1c
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Historical Aoi main SHA; not the currently observed main."
      facts[9]: "Verified tree cbb336a1d47c536f8607b7d351a6d1549f4ea3cb. External fixed refs: SSIS 40ca898aef7441c72c6cd69520ce6bdaa1d79b0b; FFSS 493e4babc8d1d8a1297bfa4ae331554bae4f5df0; OnTautoLogy 3a05bbbba21b13f872557a2257d9db701a5af26c; TalkCompress 031ebd863e5c149c79a8607f6902d343c5786a3e.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/job/155833839982","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/artifacts/17316620876","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/artifacts/17316207939","GitHub artifact metadata: nonexpired at 2026-12-20 JST; expiry 2027-03-19T15:19:51Z. Archive digest was independently verified against the downloaded ZIP on 2026-12-20 JST.","Source: https://github.com/myon-bioinformatics/Aoi/blob/e564b04d0741051bbb886822165ef371a7b42d1c/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/e564b04d0741051bbb886822165ef371a7b42d1c/scripts/c004_evidence.py",Observed 2026-12-20 JST; later main df874b5683e06d3276fbc7cce2c9aaaca2e922d1 has no observed dedicated C004 run in queried push/schedule/workflow_dispatch events. Do not transfer these pass verdicts to that SHA.,"Independent archive inspection on 2026-12-20 JST: Python 3.15, SHA-256 equals GitHub digest; ZIP CRC valid; 12 distinct evidence indexes, 92 referenced payload files with matching size and SHA-256, zero missing/extra payload files; separate embedded JUnit has 16 testcase elements, suite tests=118, errors=failures=skipped=0. Every index identifies the original Aoi commit/tree, run 50504119176 attempt 1 and the same four external checkout commit/tree records. No claim of latest-main test execution.",Saved analytic comparison has 81 consecutive observations (steps 0–80); all stored energy and gradient verdicts true. Maximum absolute energy difference 4.440892098500626e-16 kJ/mol; maximum gradient difference 2.4868995751603507e-14 kJ/(mol nm). Final distance difference 2.8959170117470734e-08 nm. Archive inspection is not a new physics calculation or browser replay.
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50504119176/attempts/1"
      receipt:
        run_id: 50504119176
        attempt: 1
        artifact_run_id: 50504119176
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: e564b04d0741051bbb886822165ef371a7b42d1c
        artifact_sha256: 1baf353a2879ba0f2ff288839770e8de0e291303920d39788198fe19994792f3
        checks[12:]{status,detail}:
          source_sha: pass,Producer verifier printed exact commit and tree; artifact metadata also identifies the same run head.
          scope: pass,"Producer verifier reconciled required JUnit case IDs and external fixed checkout SHAs. Independent archive inspection confirms 12 distinct indexes, 92 payloads and embedded JUnit. No exact workflow scope label is stored in index; artifact_scope remains null."
          regression: pass,16 passed and 102 subtests passed; verifier confirmed all 12 required C004 cases with no failed/skipped required cases.
          analysis: pass,"Fixed isolated two-atom fixture: stride-one accepted states, independent SSIS radial energy/gradient, midpoint, final minimum and convergence assertions."
          negative: pass,Required bad PDB/forcefield and nine tampered-receipt subcases reject before later output; not a claim about every possible invalid input.
          compression: pass,"Required TalkCompress case checks exact restored source bytes, corrupt packet rejection, and identical replay verdict for the tested records."
          frames: pass,"All recorded stride-one frames, graph nodes and embedded HTML observation arrays matched; no claim of actual browser playback."
          run_relation: pass,Saved-run replay and different-run negative are required and passed.
          c004_same: pass,Saved same-run proposition replay preserves original verdict bytes; energy-decrease proposition is asserted in the real pipeline.
          c004_other: pass,"Identical observations from distinct runs yield reason different_run, verdict null and observation null."
          artifact_hash: pass,"Downloaded original ZIP; independently recomputed SHA-256 equals published digest, CRC valid, all 92 indexed file lengths and digests match (12 indexes)."
          failure_evidence: unknown,Successful producer run retained original receipts and negative-case diagnostics; actual failing CI attempt and retry retention not observed.
    - sha: 29c7e1d5c7b711fd344a75351592f8baebcbc026
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Same Aoi main at observation; external providers use older fixed refs."
      facts[7]: "Verified tree 4e0b29847ccde754706ebba72ef455be32ab6e4c. External fixed refs: SSIS 40ca898aef7441c72c6cd69520ce6bdaa1d79b0b; FFSS 493e4babc8d1d8a1297bfa4ae331554bae4f5df0; OnTautoLogy 3a05bbbba21b13f872557a2257d9db701a5af26c; TalkCompress 031ebd863e5c149c79a8607f6902d343c5786a3e. These are not the observed latest provider main SHAs.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/job/155988253713","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/artifacts/17336372968","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/artifacts/17336372964","Independent archive inspection on 2026-12-20 JST: 185169 bytes; archive SHA-256 matches GitHub digest; CRC valid; 12 indexes, 92 indexed payloads; embedded JUnit 16 testcase elements, suite tests=118, errors=failures=skipped=0; 20.319 s. All indexes agree on Aoi commit/tree, external checkouts and run 50553260011 attempt 1. Expiry 2027-03-19T23:22:25Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/29c7e1d5c7b711fd344a75351592f8baebcbc026/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/29c7e1d5c7b711fd344a75351592f8baebcbc026/scripts/c004_evidence.py","81 saved observations (steps 0–80); all stored verdicts true. Recomputed differences from recorded actual/reference values: maximum energy 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm). Final distance difference 2.8959170117470734e-08 nm; no new simulation or browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/attempts/1"
      receipt:
        run_id: 50553260011
        attempt: 1
        artifact_run_id: 50553260011
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 29c7e1d5c7b711fd344a75351592f8baebcbc026
        artifact_sha256: 5f90933d5f269b971e717644f825e0eebc3e1b3521e85efc6afb2682933a8c25
        checks[12:]{status,detail}:
          source_sha: pass,Producer verifier prints exact commit/tree; all 12 original indexes and artifact metadata agree with the tested main SHA and four fixed checkout commit/tree pairs.
          scope: pass,"Producer reconciled required JUnit case IDs and receipts. Independent ZIP inspection confirms 12 distinct indexes, 92 payloads, 16 testcase elements; aggregate 118, errors/failures/skipped 0. Exact scope label absent from the original index; artifact_scope remains null."
          regression: pass,"16 tests and 102 subtests passed; required 12/12 C004 cases verified; stored exam provider grid lists 53 cases, return code 0."
          analysis: pass,"Fixed isolated two-atom model: 81 consecutive recorded accepted states with energy and gradient compared to independent SSIS reference; midpoint, minimum, convergence assertions passed. Archived values rechecked, not independently recomputed physics."
          negative: pass,"Required bad PDB/forcefield and nine tampered receipt cases passed, as did equal-energy and missing-provenance cases."
          compression: pass,Required actual TalkCompress roundtrip/replay and corrupt-packet test passed; archived original and restored proposition bytes independently match.
          frames: pass,Required all recorded frame/graph/HTML observation comparisons passed. No actual browser playback claimed.
          run_relation: pass,"Same-run replay and different-run negative passed; archived mixed verdict has reason different_run, verdict and observation null."
          c004_same: pass,Actual pipeline energy-decrease assertion and saved-run replay passed; preserved restored proposition bytes match original.
          c004_other: pass,Different-run negative passed; archived mixed verdict and observation are null.
          artifact_hash: pass,Downloaded original ZIP independently matches published SHA-256; CRC valid; all 92 indexed payload lengths and digests match; no missing or extra files beyond 12 indexes and embedded JUnit.
          failure_evidence: unknown,Successful run preserved original receipts and negative diagnostics. Actual failed CI attempt and retry retention not observed.
    - sha: 29c7e1d5c7b711fd344a75351592f8baebcbc026
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Same Aoi main at observation; external providers use older fixed refs."
      facts[7]: "Verified tree 4e0b29847ccde754706ebba72ef455be32ab6e4c. External fixed refs: SSIS 40ca898aef7441c72c6cd69520ce6bdaa1d79b0b; FFSS 493e4babc8d1d8a1297bfa4ae331554bae4f5df0; OnTautoLogy 3a05bbbba21b13f872557a2257d9db701a5af26c; TalkCompress 031ebd863e5c149c79a8607f6902d343c5786a3e. These are not the observed latest provider main SHAs.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/job/155988253714","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/artifacts/17336377614","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/artifacts/17336142836","Independent archive inspection on 2026-12-20 JST: 185136 bytes; archive SHA-256 matches GitHub digest; CRC valid; 12 indexes, 92 indexed payloads; embedded JUnit 16 testcase elements, suite tests=118, errors=failures=skipped=0; 22.189 s. All indexes agree on Aoi commit/tree, external checkouts and run 50553260011 attempt 1. Expiry 2027-03-19T23:22:25Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/29c7e1d5c7b711fd344a75351592f8baebcbc026/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/29c7e1d5c7b711fd344a75351592f8baebcbc026/scripts/c004_evidence.py","81 saved observations (steps 0–80); all stored verdicts true. Recomputed differences from recorded actual/reference values: maximum energy 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm). Final distance difference 2.8959170117470734e-08 nm; no new simulation or browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50553260011/attempts/1"
      receipt:
        run_id: 50553260011
        attempt: 1
        artifact_run_id: 50553260011
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 29c7e1d5c7b711fd344a75351592f8baebcbc026
        artifact_sha256: 4d46aeacf5bae036b8a3cdc591ecfccc03c464f673aecafb369ce9f5ea19fff1
        checks[12:]{status,detail}:
          source_sha: pass,Producer verifier prints exact commit/tree; all 12 original indexes and artifact metadata agree with the tested main SHA and four fixed checkout commit/tree pairs.
          scope: pass,"Producer reconciled required JUnit case IDs and receipts. Independent ZIP inspection confirms 12 distinct indexes, 92 payloads, 16 testcase elements; aggregate 118, errors/failures/skipped 0. Exact scope label absent from the original index; artifact_scope remains null."
          regression: pass,"16 tests and 102 subtests passed; required 12/12 C004 cases verified; stored exam provider grid lists 53 cases, return code 0."
          analysis: pass,"Fixed isolated two-atom model: 81 consecutive recorded accepted states with energy and gradient compared to independent SSIS reference; midpoint, minimum, convergence assertions passed. Archived values rechecked, not independently recomputed physics."
          negative: pass,"Required bad PDB/forcefield and nine tampered receipt cases passed, as did equal-energy and missing-provenance cases."
          compression: pass,Required actual TalkCompress roundtrip/replay and corrupt-packet test passed; archived original and restored proposition bytes independently match.
          frames: pass,Required all recorded frame/graph/HTML observation comparisons passed. No actual browser playback claimed.
          run_relation: pass,"Same-run replay and different-run negative passed; archived mixed verdict has reason different_run, verdict and observation null."
          c004_same: pass,Actual pipeline energy-decrease assertion and saved-run replay passed; preserved restored proposition bytes match original.
          c004_other: pass,Different-run negative passed; archived mixed verdict and observation are null.
          artifact_hash: pass,Downloaded original ZIP independently matches published SHA-256; CRC valid; all 92 indexed payload lengths and digests match; no missing or extra files beyond 12 indexes and embedded JUnit.
          failure_evidence: unknown,Successful run preserved original receipts and negative diagnostics. Actual failed CI attempt and retry retention not observed.
    - sha: 57bf595e09499be9a4fd6aaf7846dfc77ee16cfa
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Aoi main after #495; all four external pins match observed provider main on 2026-12-20 JST."
      facts[7]: Verified Aoi tree 5975662ed7af1293e11cdc38200ffa8fee9380f1. External refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS a0f0b8b9709b2aaa30fa049a9710ccedca5b3a73; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/job/156024101255","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/artifacts/17340484534","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/artifacts/17340827692","Independent archive inspection 2026-12-20 JST: 185141 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; 16 testcase elements, aggregate 118, zero errors/failures/skips; 28.963 s. All indexes agree on Aoi and external identity and run 50565035236/1. Expiry 2027-03-20T01:28:08Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/57bf595e09499be9a4fd6aaf7846dfc77ee16cfa/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/57bf595e09499be9a4fd6aaf7846dfc77ee16cfa/scripts/c004_evidence.py","81 observations steps 0–80: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. No new independent simulation or real browser playback. Scientific grid 53 cases; no claim of complete later-model coverage."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/attempts/1"
      receipt:
        run_id: 50565035236
        attempt: 1
        artifact_run_id: 50565035236
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 57bf595e09499be9a4fd6aaf7846dfc77ee16cfa
        artifact_sha256: 48a8bf2a055d7153893a648a81488ed9b9fe39c38fdab0e007663cecc0f85102
        checks[12:]{status,detail}:
          source_sha: pass,"Producer log verifies exact Aoi commit/tree; all 12 indexes agree on Aoi identity, run/attempt and four external checkout identities; checked out refs match observed provider main. Tree identities are producer observations."
          scope: pass,"Producer matched required cases and original receipts. Independent archive inspection found 12 indexes and 92 indexed payloads; embedded and separately uploaded JUnit byte-identical, 16 testcase elements, suite tests=118, errors=failures=skipped=0. Original index does not have explicit scope label."
          regression: pass,"16 tests and 102 subtests passed; required 12/12 C004 cases verified; stored scientific provider grid 53/53, errors/failures/skipped=0."
          analysis: pass,"81 recorded states of fixed isolated two-atom model; every saved energy/gradient verdict true, minimum comparison true. Recomputed differences between archived actual/reference values, not independent new physics execution."
          negative: pass,"Required invalid PDB/forcefield, nine tampered receipts, missing provenance, equal energy and different-run cases passed."
          compression: pass,Actual TalkCompress roundtrip/replay regression passed. Independently compared archived original and restored proposition bytes.
          frames: pass,Required recorded frame/graph/HTML observation regression passed; actual browser playback not verified.
          run_relation: pass,"Actual saved-run replay and different-run case passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived actual pipeline energy-decrease verdict true; saved-run replay test passed.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded original and JUnit ZIPs match GitHub digests; CRC valid; 92 indexed payload lengths and SHA-256 match; no missing or additional archive files beyond 12 indexes and JUnit.
          failure_evidence: unknown,Negative test receipts present on successful run; actual failed CI and retry retention not observed.
    - sha: 57bf595e09499be9a4fd6aaf7846dfc77ee16cfa
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Aoi main after #495; all four external pins match observed provider main on 2026-12-20 JST."
      facts[7]: Verified Aoi tree 5975662ed7af1293e11cdc38200ffa8fee9380f1. External refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS a0f0b8b9709b2aaa30fa049a9710ccedca5b3a73; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/job/156024101283","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/artifacts/17340393189","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/artifacts/17340443064","Independent archive inspection 2026-12-20 JST: 185121 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; 16 testcase elements, aggregate 118, zero errors/failures/skips; 23.553 s. All indexes agree on Aoi and external identity and run 50565035236/1. Expiry 2027-03-20T01:28:08Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/57bf595e09499be9a4fd6aaf7846dfc77ee16cfa/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/57bf595e09499be9a4fd6aaf7846dfc77ee16cfa/scripts/c004_evidence.py","81 observations steps 0–80: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. No new independent simulation or real browser playback. Scientific grid 53 cases; no claim of complete later-model coverage."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50565035236/attempts/1"
      receipt:
        run_id: 50565035236
        attempt: 1
        artifact_run_id: 50565035236
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 57bf595e09499be9a4fd6aaf7846dfc77ee16cfa
        artifact_sha256: 31bc860d30d89d711ec9483a7abe60aee02c093cb8a1bfe78be73cb514c1afb8
        checks[12:]{status,detail}:
          source_sha: pass,"Producer log verifies exact Aoi commit/tree; all 12 indexes agree on Aoi identity, run/attempt and four external checkout identities; checked out refs match observed provider main. Tree identities are producer observations."
          scope: pass,"Producer matched required cases and original receipts. Independent archive inspection found 12 indexes and 92 indexed payloads; embedded and separately uploaded JUnit byte-identical, 16 testcase elements, suite tests=118, errors=failures=skipped=0. Original index does not have explicit scope label."
          regression: pass,"16 tests and 102 subtests passed; required 12/12 C004 cases verified; stored scientific provider grid 53/53, errors/failures/skipped=0."
          analysis: pass,"81 recorded states of fixed isolated two-atom model; every saved energy/gradient verdict true, minimum comparison true. Recomputed differences between archived actual/reference values, not independent new physics execution."
          negative: pass,"Required invalid PDB/forcefield, nine tampered receipts, missing provenance, equal energy and different-run cases passed."
          compression: pass,Actual TalkCompress roundtrip/replay regression passed. Independently compared archived original and restored proposition bytes.
          frames: pass,Required recorded frame/graph/HTML observation regression passed; actual browser playback not verified.
          run_relation: pass,"Actual saved-run replay and different-run case passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived actual pipeline energy-decrease verdict true; saved-run replay test passed.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded original and JUnit ZIPs match GitHub digests; CRC valid; 92 indexed payload lengths and SHA-256 match; no missing or additional archive files beyond 12 indexes and JUnit.
          failure_evidence: unknown,Negative test receipts present on successful run; actual failed CI and retry retention not observed.
    - sha: eb528d6755b8306b26cd0535d022e868e57aebbb
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Post-merge Aoi #496 with FFSS #223 adopted. FFSS #224 subsequently changed only tests/test_ttl.py; that newer SHA was not the external checkout."
      facts[7]: "Aoi tree 70c52ddd4148315d602284eaba576d49f5ff3b0e. Recorded external refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main observed at 3c75aacc9f73f9274b4f5fa6e7ea75d030f74c0a (test-only change, not the tested pin).","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/job/156058755366","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/artifacts/17345940179","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/artifacts/17344678839","Independent archive inspection 2026-12-20 JST: 185145 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; 16 testcase elements, aggregate 118, zero errors/failures/skips; 23.493 s. All indexes agree on source identity and run 50576033045/1. Expiry 2027-03-20T03:31:30Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/eb528d6755b8306b26cd0535d022e868e57aebbb/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/eb528d6755b8306b26cd0535d022e868e57aebbb/scripts/c004_evidence.py","81 saved observations: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. Etch reference visibility 0.8 then 0.64; SVG opacities 0.6400 and 1.0000. Scientific grid 53/53. No independent new physics simulation, ASCII or full browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/attempts/1"
      receipt:
        run_id: 50576033045
        attempt: 1
        artifact_run_id: 50576033045
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: eb528d6755b8306b26cd0535d022e868e57aebbb
        artifact_sha256: 033fdc1587b6eb0b87e370e1e20382d18d0e46084774e47bee0757e15ad7fb1c
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and four external checkout identities; FFSS pin checked out in job log and matches #496; provider FFSS #224 is not this tested SHA.
          scope: pass,"Producer required-case verification step succeeded; original archive has 12 indexes, 92 indexed payloads, embedded/separate JUnit byte-identical, 16 testcase elements, aggregate 118 with no failures/errors/skips. Original index does not have explicit scope label."
          regression: pass,16 tests and 102 subtests passed; required 12/12 C004 cases; stored scientific provider grid 53/53 with zero errors/failures/skips.
          analysis: pass,81 recorded states for fixed two-atom model. Recomputed actual/reference differences from archived values; no new independent physics execution.
          negative: pass,"Required invalid PDB/forcefield, nine tampered receipts, missing provenance, equal energy and different-run tests passed."
          compression: pass,Actual TalkCompress regression passed; independently compared archived original and restored proposition bytes.
          frames: pass,Recorded frame/graph/HTML and Etch SVG regression passed; full browser playback and ASCII not verified.
          run_relation: pass,"Actual saved-run replay passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived pipeline energy-decrease verdict true.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded original and JUnit ZIPs match GitHub digests; CRC valid; 92 indexed file lengths and SHA-256 match; no extra archive files beyond indexes and JUnit.
          failure_evidence: unknown,Negative receipts present on successful run; actual failed CI and retry retention not observed.
    - sha: eb528d6755b8306b26cd0535d022e868e57aebbb
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Post-merge Aoi #496 with FFSS #223 adopted. FFSS #224 subsequently changed only tests/test_ttl.py; that newer SHA was not the external checkout."
      facts[7]: "Aoi tree 70c52ddd4148315d602284eaba576d49f5ff3b0e. Recorded external refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main observed at 3c75aacc9f73f9274b4f5fa6e7ea75d030f74c0a (test-only change, not the tested pin).","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/job/156058755310","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/artifacts/17345880624","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/artifacts/17345144624","Independent archive inspection 2026-12-20 JST: 185177 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; 16 testcase elements, aggregate 118, zero errors/failures/skips; 18.834 s. All indexes agree on source identity and run 50576033045/1. Expiry 2027-03-20T03:31:30Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/eb528d6755b8306b26cd0535d022e868e57aebbb/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/eb528d6755b8306b26cd0535d022e868e57aebbb/scripts/c004_evidence.py","81 saved observations: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. Etch reference visibility 0.8 then 0.64; SVG opacities 0.6400 and 1.0000. Scientific grid 53/53. No independent new physics simulation, ASCII or full browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50576033045/attempts/1"
      receipt:
        run_id: 50576033045
        attempt: 1
        artifact_run_id: 50576033045
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: eb528d6755b8306b26cd0535d022e868e57aebbb
        artifact_sha256: 8113ebcb01f490b3611f64e59640bd7d7a50643d089674783ef62edfd1489849
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and four external checkout identities; FFSS pin checked out in job log and matches #496; provider FFSS #224 is not this tested SHA.
          scope: pass,"Producer required-case verification step succeeded; original archive has 12 indexes, 92 indexed payloads, embedded/separate JUnit byte-identical, 16 testcase elements, aggregate 118 with no failures/errors/skips. Original index does not have explicit scope label."
          regression: pass,16 tests and 102 subtests passed; required 12/12 C004 cases; stored scientific provider grid 53/53 with zero errors/failures/skips.
          analysis: pass,81 recorded states for fixed two-atom model. Recomputed actual/reference differences from archived values; no new independent physics execution.
          negative: pass,"Required invalid PDB/forcefield, nine tampered receipts, missing provenance, equal energy and different-run tests passed."
          compression: pass,Actual TalkCompress regression passed; independently compared archived original and restored proposition bytes.
          frames: pass,Recorded frame/graph/HTML and Etch SVG regression passed; full browser playback and ASCII not verified.
          run_relation: pass,"Actual saved-run replay passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived pipeline energy-decrease verdict true.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded original and JUnit ZIPs match GitHub digests; CRC valid; 92 indexed file lengths and SHA-256 match; no extra archive files beyond indexes and JUnit.
          failure_evidence: unknown,Negative receipts present on successful run; actual failed CI and retry retention not observed.
    - sha: b0d53f1680d5642bae1c29a4b38c0880a0525ecc
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Aoi #497 main. New provider mains and range-screen additions are not this tested configuration."
      facts[7]: Aoi tree fc311470869daef38f5b1ae73f20cfebd2aed862. Recorded external refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Observed SSIS main 697169195dbbaa7a9c01ceb2e24cd838276c18b9 and FFSS main 24d080c7fb9f9d621977d82c18b4f6a2555bbdeb are not tested pins. PythDRagoras #155 and DRAW #270 main blobs differ from Aoi subtree blobs.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/job/156073160531","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/artifacts/17347491902","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/artifacts/17347397171","Independent archive inspection 2026-12-20 JST: 185165 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; aggregate 118 with zero errors/failures/skips; 22.286 s. All indexes in lane agree on source identity and run 50580730859/1. Expiry 2027-03-20T04:26:12Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/b0d53f1680d5642bae1c29a4b38c0880a0525ecc/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/b0d53f1680d5642bae1c29a4b38c0880a0525ecc/scripts/c004_evidence.py","81 saved observations per lane: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. Etch reference visibility 0.8 then 0.64; SVG opacities 0.6400 and 1.0000. Scientific grid 53 tests, OK. No independent new physics simulation, ASCII or full browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/attempts/1"
      receipt:
        run_id: 50580730859
        attempt: 1
        artifact_run_id: 50580730859
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: b0d53f1680d5642bae1c29a4b38c0880a0525ecc
        artifact_sha256: bf70241acc55edc2562cad349970c67a6ea2ee620200ca09f720ddddb49983a0
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identities; provider pins are not all current provider main.
          scope: pass,"Required-case verification succeeded; archive has 12 indexes, 92 indexed payloads, embedded/separate JUnit byte-identical, aggregate 118 with no failures/errors/skips. Index lacks an explicit scope label."
          regression: pass,16 tests and 102 subtests passed; required 12/12 C004 cases; archived scientific grid ran 53 tests and reported OK.
          analysis: pass,"81 recorded states for fixed two-atom model. Recomputed actual/reference differences from archived values, not a new physics execution."
          negative: pass,"Required invalid PDB/forcefield, tampered receipts, missing provenance, equal energy and different-run tests passed."
          compression: pass,Actual TalkCompress regression passed; archived original and restored proposition bytes matched.
          frames: pass,Recorded frame regression and Etch SVG result passed; full browser playback and ASCII not verified.
          run_relation: pass,"Saved-run replay passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived pipeline energy-decrease verdict true.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded evidence and JUnit ZIPs matched GitHub digests; CRC valid; all 92 indexed lengths and SHA-256 match; no extra archive files beyond indexes and JUnit.
          failure_evidence: unknown,C004 negative receipts on successful run only; actual C004 failed CI and retry retention not observed.
    - sha: b0d53f1680d5642bae1c29a4b38c0880a0525ecc
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "Producer verified 12 required cases; 16 passed, 102 subtests passed. Aoi #497 main. New provider mains and range-screen additions are not this tested configuration."
      facts[7]: Aoi tree fc311470869daef38f5b1ae73f20cfebd2aed862. Recorded external refs SSIS 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e; FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Observed SSIS main 697169195dbbaa7a9c01ceb2e24cd838276c18b9 and FFSS main 24d080c7fb9f9d621977d82c18b4f6a2555bbdeb are not tested pins. PythDRagoras #155 and DRAW #270 main blobs differ from Aoi subtree blobs.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/job/156073160506","Original evidence archive: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/artifacts/17347511725","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/artifacts/17346798973","Independent archive inspection 2026-12-20 JST: 185176 bytes, SHA-256 and CRC valid, 12 indexes, 92 payloads, embedded/separate JUnit identical; aggregate 118 with zero errors/failures/skips; 24.378 s. All indexes in lane agree on source identity and run 50580730859/1. Expiry 2027-03-20T04:26:12Z.","Source: https://github.com/myon-bioinformatics/Aoi/blob/b0d53f1680d5642bae1c29a4b38c0880a0525ecc/tests/test_ssis_vacuum_real_integration.py ; verifier: https://github.com/myon-bioinformatics/Aoi/blob/b0d53f1680d5642bae1c29a4b38c0880a0525ecc/scripts/c004_evidence.py","81 saved observations per lane: max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance difference 2.8959170117470734e-08 nm. Etch reference visibility 0.8 then 0.64; SVG opacities 0.6400 and 1.0000. Scientific grid 53 tests, OK. No independent new physics simulation, ASCII or full browser playback."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50580730859/attempts/1"
      receipt:
        run_id: 50580730859
        attempt: 1
        artifact_run_id: 50580730859
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: b0d53f1680d5642bae1c29a4b38c0880a0525ecc
        artifact_sha256: a2e6f5c82f05f3321917a9262893da1e844292bc80378b5c80ef198a5574ab1f
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identities; provider pins are not all current provider main.
          scope: pass,"Required-case verification succeeded; archive has 12 indexes, 92 indexed payloads, embedded/separate JUnit byte-identical, aggregate 118 with no failures/errors/skips. Index lacks an explicit scope label."
          regression: pass,16 tests and 102 subtests passed; required 12/12 C004 cases; archived scientific grid ran 53 tests and reported OK.
          analysis: pass,"81 recorded states for fixed two-atom model. Recomputed actual/reference differences from archived values, not a new physics execution."
          negative: pass,"Required invalid PDB/forcefield, tampered receipts, missing provenance, equal energy and different-run tests passed."
          compression: pass,Actual TalkCompress regression passed; archived original and restored proposition bytes matched.
          frames: pass,Recorded frame regression and Etch SVG result passed; full browser playback and ASCII not verified.
          run_relation: pass,"Saved-run replay passed; archived mixed verdict and observation null, reason different_run."
          c004_same: pass,Archived pipeline energy-decrease verdict true.
          c004_other: pass,"Archived mixed verdict and observation null, reason different_run."
          artifact_hash: pass,Downloaded evidence and JUnit ZIPs matched GitHub digests; CRC valid; all 92 indexed lengths and SHA-256 match; no extra archive files beyond indexes and JUnit.
          failure_evidence: unknown,C004 negative receipts on successful run only; actual C004 failed CI and retry retention not observed.
    - sha: 85d5bf15a6b45577eeb36021971f8d3f9ef40716
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed after #499; no inference for new provider revisions."
      facts[6]: "Aoi tree 5ac1a3c0339e608cde0cec3d8b936b64b2c75265; actual SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS pins are older than the observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/job/156090663731","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/artifacts/17350295226","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/artifacts/17349414514","Independent archive inspection 2026-12-20 JST: 185161 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 18.933 s. Expiry 2027-03-20T05:32:20Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/attempts/1"
      receipt:
        run_id: 50586426724
        attempt: 1
        artifact_run_id: 50586426724
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 85d5bf15a6b45577eeb36021971f8d3f9ef40716
        artifact_sha256: 6517683348456eb230f24b75e28c985125accb18993f594dad71c8a43e9d7e7d
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; older provider pins explicit.
          scope: pass,"Required 12 cases verified, no explicit artifact scope label; embedded and standalone JUnit match."
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"81 saved observations compared, not a new independent simulation."
          negative: pass,"Required invalid-input, tamper and provenance regression passed."
          compression: pass,Actual regression passed; original/restored proposition bytes independently match. Restored input files not present in archive.
          frames: pass,Recorded frame and Etch regression passed; browser and ASCII unverified.
          run_relation: pass,Saved-run regression passed; mixed reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,Mixed-run case reports different_run; required regression passed.
          artifact_hash: pass,Both ZIPs match GitHub digests and CRC; 92 indexed payloads match hashes and lengths.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved.
    - sha: 85d5bf15a6b45577eeb36021971f8d3f9ef40716
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed after #499; no inference for new provider revisions."
      facts[6]: "Aoi tree 5ac1a3c0339e608cde0cec3d8b936b64b2c75265; actual SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS pins are older than the observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/job/156090663703","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/artifacts/17350021817","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/artifacts/17350021811","Independent archive inspection 2026-12-20 JST: 185174 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 26.224 s. Expiry 2027-03-20T05:32:20Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50586426724/attempts/1"
      receipt:
        run_id: 50586426724
        attempt: 1
        artifact_run_id: 50586426724
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 85d5bf15a6b45577eeb36021971f8d3f9ef40716
        artifact_sha256: 286a5ccda00554173816f9c63697eb63f7c3dbe435a620a1da744cbfca3b2254
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; older provider pins explicit.
          scope: pass,"Required 12 cases verified, no explicit artifact scope label; embedded and standalone JUnit match."
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"81 saved observations compared, not a new independent simulation."
          negative: pass,"Required invalid-input, tamper and provenance regression passed."
          compression: pass,Actual regression passed; original/restored proposition bytes independently match. Restored input files not present in archive.
          frames: pass,Recorded frame and Etch regression passed; browser and ASCII unverified.
          run_relation: pass,Saved-run regression passed; mixed reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,Mixed-run case reports different_run; required regression passed.
          artifact_hash: pass,Both ZIPs match GitHub digests and CRC; 92 indexed payloads match hashes and lengths.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved.
    - sha: 4f6995b974bc67cfb2cff42e77cdc02df637b3f7
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed at Aoi #503; no inference for new provider revisions or unpublished follow-main candidate."
      facts[6]: "Aoi tree f92ee837835f833c771e40d3ac9ec29bec29969b, scope SHA-256 8935a16307416b6693d87c603be387482c8506ea38fd3312aefb806e213201c5; actual SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS older than observed main; PythDRagoras and DRAW subtree trees remain older than the unpublished follow-main candidate.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/job/156113860047","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/artifacts/17352747227","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/artifacts/17353120730","Independent archive inspection 2026-12-20 JST: 185200 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 19.269 s. Expiry 2027-03-20T06:59:36Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/attempts/1"
      receipt:
        run_id: 50593962706
        attempt: 1
        artifact_run_id: 50593962706
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 4f6995b974bc67cfb2cff42e77cdc02df637b3f7
        artifact_sha256: 0423cc6245d2bb7059d6dbc9f3d8e51c5138f518382655ad9ea48e595ad53497
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; older provider pins explicit.
          scope: pass,"Required 12 cases verified, no explicit artifact scope label; embedded and standalone JUnit match."
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"81 saved observations compared, not a new independent simulation."
          negative: pass,"Required invalid-input, tamper and provenance regression passed."
          compression: pass,Actual regression passed; original/restored proposition bytes independently match. Restored input files not present in archive.
          frames: pass,Recorded frame and Etch regression passed; browser and ASCII unverified.
          run_relation: pass,Saved-run regression passed; mixed reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,Mixed-run case reports different_run; required regression passed.
          artifact_hash: pass,Both ZIPs match GitHub digests and CRC; 92 indexed payloads match hashes and lengths.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved. Separate Aoi follow-main candidate collection failure 50591390636 is not C004 evidence.
    - sha: 4f6995b974bc67cfb2cff42e77cdc02df637b3f7
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed at Aoi #503; no inference for new provider revisions or unpublished follow-main candidate."
      facts[6]: "Aoi tree f92ee837835f833c771e40d3ac9ec29bec29969b, scope SHA-256 8935a16307416b6693d87c603be387482c8506ea38fd3312aefb806e213201c5; actual SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS older than observed main; PythDRagoras and DRAW subtree trees remain older than the unpublished follow-main candidate.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/job/156113860067","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/artifacts/17352971706","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/artifacts/17353295134","Independent archive inspection 2026-12-20 JST: 185206 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 27.167 s. Expiry 2027-03-20T06:59:36Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50593962706/attempts/1"
      receipt:
        run_id: 50593962706
        attempt: 1
        artifact_run_id: 50593962706
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 4f6995b974bc67cfb2cff42e77cdc02df637b3f7
        artifact_sha256: 270781a58da1bfc1e40018f52843235d2180cab1fd1e0bafa50ca64a3c5a9a18
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; older provider pins explicit.
          scope: pass,"Required 12 cases verified, no explicit artifact scope label; embedded and standalone JUnit match."
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"81 saved observations compared, not a new independent simulation."
          negative: pass,"Required invalid-input, tamper and provenance regression passed."
          compression: pass,Actual regression passed; original/restored proposition bytes independently match. Restored input files not present in archive.
          frames: pass,Recorded frame and Etch regression passed; browser and ASCII unverified.
          run_relation: pass,Saved-run regression passed; mixed reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,Mixed-run case reports different_run; required regression passed.
          artifact_hash: pass,Both ZIPs match GitHub digests and CRC; 92 indexed payloads match hashes and lengths.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved. Separate Aoi follow-main candidate collection failure 50591390636 is not C004 evidence.
    - sha: 171f8c1daecc3f1b56f1a702762fc243d60f8101
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed on latest observed Aoi main; no inference for newer providers."
      facts[6]: "Aoi tree 2379f6d062230d089f6f15edef9dad0839c097e4, scope SHA-256 2c1d9edbe4af92f75ff9e91a25aea78403e1556d54100986eaabee1466062f21; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS pins older than observed main; PythDRagoras and DRAW subtree provenance needs separate adoption verification.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/job/156126905599","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/artifacts/17355045627","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/artifacts/17354552552","Independent archive inspection 2026-12-20 JST: 185235 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 25.913 s. Expiry 2027-03-20T07:46:49Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/attempts/1"
      receipt:
        run_id: 50598159651
        attempt: 1
        artifact_run_id: 50598159651
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 171f8c1daecc3f1b56f1a702762fc243d60f8101
        artifact_sha256: 35cc3d2d72e5ce1757d8a1fe9d0514c5d9cc04d8da48757f943cd32d7b8f0a6c
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; actual SSIS and FFSS are older than observed main.
          scope: pass,Producer matched all 12 required cases to this checkout; embedded and standalone JUnit byte-identical. No explicit artifact scope label.
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"All 81 archived observations compared against saved independent references, not a newly executed simulation."
          negative: pass,"Required invalid-input, tamper and provenance regressions passed."
          compression: pass,Actual regression passed; original and restored proposition bytes match. Restored input files not present in archive.
          frames: pass,Recorded frames and Etch handoff regression passed; browser and ASCII replay unverified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,"Mixed-run verdict null, reason different_run."
          artifact_hash: pass,ZIP digests match GitHub and CRC checks; 92 indexed payloads match hashes and lengths; no extraneous or missing files.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved; previous separate follow-main candidate failure is not C004 evidence.
    - sha: 171f8c1daecc3f1b56f1a702762fc243d60f8101
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases verified, 16 tests and 102 subtests passed on latest observed Aoi main; no inference for newer providers."
      facts[6]: "Aoi tree 2379f6d062230d089f6f15edef9dad0839c097e4, scope SHA-256 2c1d9edbe4af92f75ff9e91a25aea78403e1556d54100986eaabee1466062f21; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS pins older than observed main; PythDRagoras and DRAW subtree provenance needs separate adoption verification.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/job/156126905589","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/artifacts/17354811642","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/artifacts/17354995807","Independent archive inspection 2026-12-20 JST: 185214 bytes; SHA-256 and CRC match; 12 indexes, 92 payloads; embedded and standalone JUnit byte-identical, aggregate 118, no skips/errors/failures, 27.349 s. Expiry 2027-03-20T07:46:49Z.","81 archived states, max energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. No new simulation or full browser replay."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50598159651/attempts/1"
      receipt:
        run_id: 50598159651
        attempt: 1
        artifact_run_id: 50598159651
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 171f8c1daecc3f1b56f1a702762fc243d60f8101
        artifact_sha256: 40129e03864b2b84ac5cc342a21d2249e0728d4ab620bc8b4eb1bec5c28c106b
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and external checkout identity; actual SSIS and FFSS are older than observed main.
          scope: pass,Producer matched all 12 required cases to this checkout; embedded and standalone JUnit byte-identical. No explicit artifact scope label.
          regression: pass,"16 tests, 102 subtests; scientific grid 53/53 without skips."
          analysis: pass,"All 81 archived observations compared against saved independent references, not a newly executed simulation."
          negative: pass,"Required invalid-input, tamper and provenance regressions passed."
          compression: pass,Actual regression passed; original and restored proposition bytes match. Restored input files not present in archive.
          frames: pass,Recorded frames and Etch handoff regression passed; browser and ASCII replay unverified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy-decrease verdict true.
          c004_other: pass,"Mixed-run verdict null, reason different_run."
          artifact_hash: pass,ZIP digests match GitHub and CRC checks; 92 indexed payloads match hashes and lengths; no extraneous or missing files.
          failure_evidence: unknown,Actual failed C004 run and retry retention unobserved; previous separate follow-main candidate failure is not C004 evidence.
    - sha: fc5b52a53ef3eadb8f5a33377c6bae0be53d5c9d
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases verified; JUnit 16 testcase elements, aggregate 118, no skips/failures/errors. Applies to the recorded checkout only."
      facts[7]: "Aoi tree 06bef1777360d21109609f0f5a30c36b6b69bd86; scope SHA-256 ddb2d8ab11c71e2acab9ec11a6e1dbab60be3f3b557dd77b43b87178047e48f2; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS older than observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/job/156146589259","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/artifacts/17357680077","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/artifacts/17357680068","Independent inspection 2026-12-20 JST: 185198 bytes, SHA-256/CRC match, 12 indexes and 92 payloads; embedded and standalone JUnit identical; aggregate 118, no skips/errors/failures, 25.629 s. Expiry 2027-03-20T08:55:20Z.","81 archived states: maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","Producer environment/worker identity not recorded in these indexes; see https://github.com/myon-bioinformatics/Aoi/issues/507. Job identity does not establish producer process identity."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/attempts/1"
      receipt:
        run_id: 50604448207
        attempt: 1
        artifact_run_id: 50604448207
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: fc5b52a53ef3eadb8f5a33377c6bae0be53d5c9d
        artifact_sha256: 952a0f321d3b4d3c63268357de64697abdbb859d7ace0f8a3adcd57567ec5fa9
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and four external checkout identities; SSIS and FFSS pins older than observed main.
          scope: pass,C004 checkout/case gate succeeded; embedded and standalone JUnit match. Actual producer worker environment not observed (#507); no explicit artifact scope label.
          regression: pass,"JUnit 16 testcase elements, aggregate 118, no skips/failures/errors; scientific grid 53/53."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Required bad-input, tampered receipt and mixed-run cases passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes match; no additional unindexed payloads.
          failure_evidence: unknown,Real failed C004 run and retry retention unobserved; producer environment/worker identity absent (#507).
    - sha: fc5b52a53ef3eadb8f5a33377c6bae0be53d5c9d
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases verified; JUnit 16 testcase elements, aggregate 118, no skips/failures/errors. Applies to the recorded checkout only."
      facts[7]: "Aoi tree 06bef1777360d21109609f0f5a30c36b6b69bd86; scope SHA-256 ddb2d8ab11c71e2acab9ec11a6e1dbab60be3f3b557dd77b43b87178047e48f2; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS older than observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/job/156146589329","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/artifacts/17357177952","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/artifacts/17357675039","Independent inspection 2026-12-20 JST: 185145 bytes, SHA-256/CRC match, 12 indexes and 92 payloads; embedded and standalone JUnit identical; aggregate 118, no skips/errors/failures, 17.421 s. Expiry 2027-03-20T08:55:20Z.","81 archived states: maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","Producer environment/worker identity not recorded in these indexes; see https://github.com/myon-bioinformatics/Aoi/issues/507. Job identity does not establish producer process identity."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50604448207/attempts/1"
      receipt:
        run_id: 50604448207
        attempt: 1
        artifact_run_id: 50604448207
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: fc5b52a53ef3eadb8f5a33377c6bae0be53d5c9d
        artifact_sha256: 50e9553b29a437902f65aadd6fd173515508b2c38fff2db071f7ccf1bbfe4132
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on Aoi commit/tree and four external checkout identities; SSIS and FFSS pins older than observed main.
          scope: pass,C004 checkout/case gate succeeded; embedded and standalone JUnit match. Actual producer worker environment not observed (#507); no explicit artifact scope label.
          regression: pass,"JUnit 16 testcase elements, aggregate 118, no skips/failures/errors; scientific grid 53/53."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Required bad-input, tampered receipt and mixed-run cases passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes match; no additional unindexed payloads.
          failure_evidence: unknown,Real failed C004 run and retry retention unobserved; producer environment/worker identity absent (#507).
    - sha: 5369f734c2147f376d4403186dbe96dea6acb84b
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases and 4 producer receipts verified; JUnit 18 testcase elements, aggregate 120, no skips/failures/errors. Applies to recorded checkout only."
      facts[7]: "Aoi tree 0544ecf750420e95389bcd991c4206bddf50578f (archived scope); scope SHA-256 bd581bacdad5a2039f1699cef850d79754b1d3e7085b0f0287a0a21d29a9bb6b; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS older than observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/job/156166019419","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/artifacts/17358829847","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/artifacts/17358919337","Independent inspection 2026-12-20 JST: 189973 bytes, SHA-256/CRC match, 12 indexes, 92 payloads and 4 referenced producer receipts; embedded and standalone JUnit identical; aggregate 120, no skips/errors/failures, 26.374 s. Expiry 2027-03-20T09:59:56Z.","81 archived states: maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","Aoi #509: 4 distinct producer receipts cover 4/3/3/2 cases, CPython 3.12.16, 4 usable CPUs. Receipt hashes, scope and run/attempt match; Yourself digest bd1f71947927a8712b0c3bc5611e3825631cf185d9a37e9f7e9d934d55b447c9 matches fixed vendor.lock.json. Producer-scoped initialization, not child process instrumentation or aggregate peak RAM measurement. https://github.com/myon-bioinformatics/Aoi/pull/509"
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/attempts/1"
      receipt:
        run_id: 50610611083
        attempt: 1
        artifact_run_id: 50610611083
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 5369f734c2147f376d4403186dbe96dea6acb84b
        artifact_sha256: 5466142c121d29aaa37c64ac7871ee4c2a700f921d1d5d92b79b307f48fc828f
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and four external checkout identities; SSIS and FFSS pins older than observed main.
          scope: pass,Actual C004 case gate succeeded; embedded and standalone JUnit match. Four producer references match archived source and run/attempt; Python matrix and locked Yourself digest agree. No explicit artifact scope label.
          regression: pass,"JUnit 18 testcase elements, aggregate 120, no skips/failures/errors; scientific grid 53/53. Both added producer tests executed."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed run, producer scope/receipt/path/provider negative tests passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes and 4 producer references match; JUnit separately verified.
          failure_evidence: unknown,Real failed C004 run and same-candidate retry retention unobserved. Producer receipts now observed on both push matrix lanes; follow-main after #509 and child-process environment not observed.
    - sha: 5369f734c2147f376d4403186dbe96dea6acb84b
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases and 4 producer receipts verified; JUnit 18 testcase elements, aggregate 120, no skips/failures/errors. Applies to recorded checkout only."
      facts[7]: "Aoi tree 0544ecf750420e95389bcd991c4206bddf50578f (archived scope); scope SHA-256 bd581bacdad5a2039f1699cef850d79754b1d3e7085b0f0287a0a21d29a9bb6b; SSIS pin 0d3d1ccc67c897b3caf4545406d8d1d8ee9dff9e, FFSS 8f61e1a6a60f132b20b4b7730c32fc918e1eb14d, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS older than observed main.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/job/156166019403","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/artifacts/17360091337","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/artifacts/17359294470","Independent inspection 2026-12-20 JST: 189968 bytes, SHA-256/CRC match, 12 indexes, 92 payloads and 4 referenced producer receipts; embedded and standalone JUnit identical; aggregate 120, no skips/errors/failures, 21.429 s. Expiry 2027-03-20T09:59:56Z.","81 archived states: maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","Aoi #509: 4 distinct producer receipts cover 4/3/3/2 cases, CPython 3.15.3, 4 usable CPUs. Receipt hashes, scope and run/attempt match; Yourself digest bd1f71947927a8712b0c3bc5611e3825631cf185d9a37e9f7e9d934d55b447c9 matches fixed vendor.lock.json. Producer-scoped initialization, not child process instrumentation or aggregate peak RAM measurement. https://github.com/myon-bioinformatics/Aoi/pull/509"
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50610611083/attempts/1"
      receipt:
        run_id: 50610611083
        attempt: 1
        artifact_run_id: 50610611083
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 5369f734c2147f376d4403186dbe96dea6acb84b
        artifact_sha256: a3850f08504fd9f6d8e6640645e2d2960e1568c33fb963d06adde5b7089d2814
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and four external checkout identities; SSIS and FFSS pins older than observed main.
          scope: pass,Actual C004 case gate succeeded; embedded and standalone JUnit match. Four producer references match archived source and run/attempt; Python matrix and locked Yourself digest agree. No explicit artifact scope label.
          regression: pass,"JUnit 18 testcase elements, aggregate 120, no skips/failures/errors; scientific grid 53/53. Both added producer tests executed."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed run, producer scope/receipt/path/provider negative tests passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes and 4 producer references match; JUnit separately verified.
          failure_evidence: unknown,Real failed C004 run and same-candidate retry retention unobserved. Producer receipts now observed on both push matrix lanes; follow-main after #509 and child-process environment not observed.
    - sha: 3699157f4d78311ea95e059b5f856e34383f44a4
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases and 4 producer receipts verified; JUnit 18 testcase elements, aggregate 120, no skips/failures/errors. Applies to recorded checkout only."
      facts[8]: "Aoi tree 34508db2aa7b1892e543dad309e154ca3c3a416c (archived scope); scope SHA-256 2e09ab2b24268184b275c5a70dac7cc270b6b94f24a03bd35e567c05f5f267bc; SSIS pin 6c779478ede2e193354f17b6e0252b6fe9f60f27, FFSS ac35a4b36c87a1c830ee1a1a192c3019aca631b3, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. #510 pins exercised; SSIS/FFSS again older than observed main 1052e927/96861d94.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/job/156191673156","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/artifacts/17362503642","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/artifacts/17362379360","Independent inspection 2026-12-20 JST: 189955 bytes, SHA-256/CRC match, 12 indexes, 92 payloads and 4 referenced producer receipts; embedded and standalone JUnit identical; aggregate 120, no skips/errors/failures, 25.770 s. Expiry 2027-03-20T11:24:25Z.","81 archived states (step 0–80): maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","4 distinct producer receipts cover 4/3/3/2 cases, CPython 3.12.16, 4 usable CPUs. Receipt hashes, scope and run/attempt agree; Yourself digest bd1f71947927a8712b0c3bc5611e3825631cf185d9a37e9f7e9d934d55b447c9 matches fixed vendor.lock.json. No aggregate peak RAM or child-process measurement.",Aoi #511 real AFIR/Poisson/Fresnel crosschecks skipped in general JUnit artifact 17363267227; mock/local checks are not real integration. Aoi #512 proposes adoption and required real checks; not yet verified.
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/attempts/1"
      receipt:
        run_id: 50618828489
        attempt: 1
        artifact_run_id: 50618828489
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 3699157f4d78311ea95e059b5f856e34383f44a4
        artifact_sha256: 4f6db4dc3b8703d341a63734c32b30bcb5ae82b9567662e4a713c8f34338c4dd
        checks[12:]{status,detail}:
          source_sha: pass,"All 12 indexes agree on archived Aoi commit/tree and four external checkout identities; #510 pins exercised, not latest SSIS/FFSS."
          scope: pass,Actual C004 case gate succeeded; embedded and standalone JUnit match. Four producer references match archived source and run/attempt; Python matrix and locked Yourself digest agree. No explicit artifact scope label.
          regression: pass,"JUnit 18 testcase elements, aggregate 120, no skips/failures/errors; scientific grid 53/53. Not coverage of the three new research crosschecks."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed run, producer scope/receipt/path/provider negative tests passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes and 4 producer references match; JUnit separately verified.
          failure_evidence: unknown,Real failed C004 and same-candidate retry retention unobserved. Producer receipts observed on push matrix lanes; follow-main after #509 and child-process environment not verified.
    - sha: 3699157f4d78311ea95e059b5f856e34383f44a4
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases and 4 producer receipts verified; JUnit 18 testcase elements, aggregate 120, no skips/failures/errors. Applies to recorded checkout only."
      facts[8]: "Aoi tree 34508db2aa7b1892e543dad309e154ca3c3a416c (archived scope); scope SHA-256 2e09ab2b24268184b275c5a70dac7cc270b6b94f24a03bd35e567c05f5f267bc; SSIS pin 6c779478ede2e193354f17b6e0252b6fe9f60f27, FFSS ac35a4b36c87a1c830ee1a1a192c3019aca631b3, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. #510 pins exercised; SSIS/FFSS again older than observed main 1052e927/96861d94.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/job/156191673239","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/artifacts/17362977731","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/artifacts/17362813420","Independent inspection 2026-12-20 JST: 189953 bytes, SHA-256/CRC match, 12 indexes, 92 payloads and 4 referenced producer receipts; embedded and standalone JUnit identical; aggregate 120, no skips/errors/failures, 20.666 s. Expiry 2027-03-20T11:24:25Z.","81 archived states (step 0–80): maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Scientific grid 53/53. Not a new simulation or browser replay.","4 distinct producer receipts cover 4/3/3/2 cases, CPython 3.15.3, 4 usable CPUs. Receipt hashes, scope and run/attempt agree; Yourself digest bd1f71947927a8712b0c3bc5611e3825631cf185d9a37e9f7e9d934d55b447c9 matches fixed vendor.lock.json. No aggregate peak RAM or child-process measurement.",Aoi #511 real AFIR/Poisson/Fresnel crosschecks skipped in general JUnit artifact 17363267227; mock/local checks are not real integration. Aoi #512 proposes adoption and required real checks; not yet verified.
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50618828489/attempts/1"
      receipt:
        run_id: 50618828489
        attempt: 1
        artifact_run_id: 50618828489
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 3699157f4d78311ea95e059b5f856e34383f44a4
        artifact_sha256: 488777dbf0eb75dd0c4b36e6c753d4a245ae82cbaaf83f8f3c4465f3ffe2bcda
        checks[12:]{status,detail}:
          source_sha: pass,"All 12 indexes agree on archived Aoi commit/tree and four external checkout identities; #510 pins exercised, not latest SSIS/FFSS."
          scope: pass,Actual C004 case gate succeeded; embedded and standalone JUnit match. Four producer references match archived source and run/attempt; Python matrix and locked Yourself digest agree. No explicit artifact scope label.
          regression: pass,"JUnit 18 testcase elements, aggregate 120, no skips/failures/errors; scientific grid 53/53. Not coverage of the three new research crosschecks."
          analysis: pass,81 archived observations compared against saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed run, producer scope/receipt/path/provider negative tests passed."
          compression: pass,Recorded original and restored verdict bytes identical; restored input files not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition true; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Archived mixed run verdict null, different_run."
          artifact_hash: pass,ZIP SHA-256 and CRC verified; 92 indexed payload lengths/hashes and 4 producer references match; JUnit separately verified.
          failure_evidence: unknown,Real failed C004 and same-candidate retry retention unobserved. Producer receipts observed on push matrix lanes; follow-main after #509 and child-process environment not verified.
    - sha: adccbc883615a7dccd7d1bdf4ecee4f730f13cb6
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases, 3 research crosschecks (AFIR, Poisson, Fresnel) and 4 producer receipts verified; JUnit 21 testcase elements, aggregate 123, no skips/failures/errors. Applies to recorded checkout only."
      facts[8]: "Archived Aoi tree 85954ae28e9c304d8ef04e48f9fd492d5ba4c3d3; scope SHA-256 7f1dd1f1af4b3c6a191a322dcd1a854a9b99e587ca28d3f5b0a56cc9695a33b9; SSIS 1052e927e05673267926009ef0f9a5c4d8c62f3a, FFSS 96861d94c9d306853af213aa5ed39da5f0960ad8, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS observed main 625c6a57/a2ca06a7 not adopted yet.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/job/156216949093","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/artifacts/17366785757","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/artifacts/17366631366","Independent inspection 2026-12-20 JST: 190086 bytes, ZIP SHA-256/CRC match; 12 indexes, 92 payloads and 4 producer references; standalone and embedded JUnit identical; aggregate 123, no skips/errors/failures, 26.211 s. Expiry 2027-03-20T12:45:47Z.","81 archived states step 0–80, max energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance 2.8959170117470734e-08 nm; final energy 1.270095140171179e-13 kJ/mol. Science grid 53/53; not a fresh simulation.","Four producer receipts cover 4/3/3/2 cases; CPython 3.12.16, 4 usable CPUs. No aggregate peak RAM or child-process measurements.","Aoi #512's three real crosschecks passed in both dedicated JUnits. Aoi #513 sphere, falling-chain/illustrative and free-packet real crosschecks were skipped in ordinary JUnit artifact 17366427102 and absent in dedicated JUnit; #515 proposes wiring the existing methods to current pins, CI pending."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/attempts/1"
      receipt:
        run_id: 50626939761
        attempt: 1
        artifact_run_id: 50626939761
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: adccbc883615a7dccd7d1bdf4ecee4f730f13cb6
        artifact_sha256: 73a8d512b629ec1465d13d52faff97b5e3fd833ae9557cf30e55cc124a99367e
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and external checkouts; not current SSIS/FFSS main.
          scope: pass,"Dedicated job succeeded, 12 evidence indexes and 4 producer hashes match; producer run/attempt/SHA and Python matrix agree. No explicit artifact scope label."
          regression: pass,"21 testcase elements, aggregate 123; 0 skips/failures/errors; scientific grid 53/53 and three #512 real crosschecks. Not #513 new crosschecks."
          analysis: pass,81 archived observations compared to saved references; no new simulation.
          negative: pass,"Bad inputs, tampered receipts, mixed run and producer mismatch contract tests passed."
          compression: pass,Original and restored verdict bytes match; restored input not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition test passed; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Mixed run verdict null, different_run."
          artifact_hash: pass,"ZIP SHA-256 and CRC, 92 indexed payload lengths/hashes, four producer references and embedded/standalone JUnit match."
          failure_evidence: unknown,Actual failed C004 and same-candidate retry retention unobserved; follow-main producer receipts and child-process environment not verified.
    - sha: adccbc883615a7dccd7d1bdf4ecee4f730f13cb6
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases, 3 research crosschecks (AFIR, Poisson, Fresnel) and 4 producer receipts verified; JUnit 21 testcase elements, aggregate 123, no skips/failures/errors. Applies to recorded checkout only."
      facts[8]: "Archived Aoi tree 85954ae28e9c304d8ef04e48f9fd492d5ba4c3d3; scope SHA-256 7f1dd1f1af4b3c6a191a322dcd1a854a9b99e587ca28d3f5b0a56cc9695a33b9; SSIS 1052e927e05673267926009ef0f9a5c4d8c62f3a, FFSS 96861d94c9d306853af213aa5ed39da5f0960ad8, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS/FFSS observed main 625c6a57/a2ca06a7 not adopted yet.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/job/156216949125","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/artifacts/17366053533","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/artifacts/17365988148","Independent inspection 2026-12-20 JST: 190008 bytes, ZIP SHA-256/CRC match; 12 indexes, 92 payloads and 4 producer references; standalone and embedded JUnit identical; aggregate 123, no skips/errors/failures, 23.479 s. Expiry 2027-03-20T12:45:47Z.","81 archived states step 0–80, max energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance 2.8959170117470734e-08 nm; final energy 1.270095140171179e-13 kJ/mol. Science grid 53/53; not a fresh simulation.","Four producer receipts cover 4/3/3/2 cases; CPython 3.15.3, 4 usable CPUs. No aggregate peak RAM or child-process measurements.","Aoi #512's three real crosschecks passed in both dedicated JUnits. Aoi #513 sphere, falling-chain/illustrative and free-packet real crosschecks were skipped in ordinary JUnit artifact 17366427102 and absent in dedicated JUnit; #515 proposes wiring the existing methods to current pins, CI pending."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50626939761/attempts/1"
      receipt:
        run_id: 50626939761
        attempt: 1
        artifact_run_id: 50626939761
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: adccbc883615a7dccd7d1bdf4ecee4f730f13cb6
        artifact_sha256: 9bf3d691924ceaa2ca37e3089f49bd24be17f6d184497abc55796fbd9ec46872
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and external checkouts; not current SSIS/FFSS main.
          scope: pass,"Dedicated job succeeded, 12 evidence indexes and 4 producer hashes match; producer run/attempt/SHA and Python matrix agree. No explicit artifact scope label."
          regression: pass,"21 testcase elements, aggregate 123; 0 skips/failures/errors; scientific grid 53/53 and three #512 real crosschecks. Not #513 new crosschecks."
          analysis: pass,81 archived observations compared to saved references; no new simulation.
          negative: pass,"Bad inputs, tampered receipts, mixed run and producer mismatch contract tests passed."
          compression: pass,Original and restored verdict bytes match; restored input not independently replayed.
          frames: pass,Recorded pair and Etch handoff cases passed; full browser/ASCII replay not verified.
          run_relation: pass,Saved-run proposition test passed; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Mixed run verdict null, different_run."
          artifact_hash: pass,"ZIP SHA-256 and CRC, 92 indexed payload lengths/hashes, four producer references and embedded/standalone JUnit match."
          failure_evidence: unknown,Actual failed C004 and same-candidate retry retention unobserved; follow-main producer receipts and child-process environment not verified.
    - sha: 803f597e66b9392bcc90c551610ec2387ecad5ba
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required cases, six research crosschecks (AFIR, Poisson, Fresnel, sphere, five experiments, free packet) and four producer references verified; JUnit 24 testcase elements, aggregate 126, zero skips/failures/errors. Applies to the recorded checkout only."
      facts[8]: "Archived Aoi tree d2a7aaf6d16fd7040733092b32c7f24ce4a51717; scope SHA-256 ab37e898f4b7e8a9dd60dd40ce264ca679cf3162bfaa5a89e85dda19acf98676; SSIS 625c6a571906aee7a0db29b49afedb09fdc6d7cf, FFSS a2ca06a7755f5999b0c148734246a7103373c30a, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Current SSIS e67d59a1 / FFSS ca28ee39 not adopted; #519 pending.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/job/156241338071","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/artifacts/17369597461","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/artifacts/17369855944","Independent inspection 2026-12-20 JST: 190150 bytes, ZIP SHA-256/CRC match; 12 indexes, 92 payloads, four producer references; standalone and embedded JUnit identical; 24 testcase elements, aggregate 126, no skips/errors/failures, 20.030 s. Expiry 2027-03-20T14:02:00Z.","81 archived states step 0–80, max energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance 2.8959170117470734e-08 nm; final energy 1.270095140171179e-13 kJ/mol. Science grid 53/53; not a fresh simulation.",Four producer receipts cover 4/3/3/2 cases; CPython 3.12.16. No aggregate peak RAM or child-process measurements.,"Six real research crosschecks passed. Golden spiral, rotational damping and nine physics-root real crosschecks skipped in ordinary JUnit 17369642479, absent in dedicated JUnit; #519 proposes selecting the existing methods with newer pins. No per-research C004 receipt claimed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/attempts/1"
      receipt:
        run_id: 50634720311
        attempt: 1
        artifact_run_id: 50634720311
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 803f597e66b9392bcc90c551610ec2387ecad5ba
        artifact_sha256: 5c3213dce6e430a6f546d492e628cbff7c86a0379b5ed4f0be93067980e9b678
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and external checkout identities; not current SSIS/FFSS main.
          scope: pass,Dedicated job succeeded; 12 evidence indexes and four producer reference hashes match. No explicit artifact scope label.
          regression: pass,"24 testcase elements, aggregate 126, 0 skips/errors/failures; science grid 53/53 and six real crosschecks, not golden/rotor/physics-root."
          analysis: pass,81 archived observations independently compared to saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed-run and producer mismatch tests passed in original JUnit."
          compression: pass,Original and restored verdict bytes match; restored input not independently replayed.
          frames: pass,Recorded pair and Etch handoff tests passed; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run proposition test passed; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Mixed run verdict null, different_run."
          artifact_hash: pass,"ZIP SHA-256/CRC, 92 indexed payload lengths/hashes, four producer reference hashes and embedded/standalone JUnit match."
          failure_evidence: unknown,Actual failed C004 and same-candidate retry retention unobserved; follow-main producer receipts and child-process environment not verified.
    - sha: 803f597e66b9392bcc90c551610ec2387ecad5ba
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required cases, six research crosschecks (AFIR, Poisson, Fresnel, sphere, five experiments, free packet) and four producer references verified; JUnit 24 testcase elements, aggregate 126, zero skips/failures/errors. Applies to the recorded checkout only."
      facts[8]: "Archived Aoi tree d2a7aaf6d16fd7040733092b32c7f24ce4a51717; scope SHA-256 ab37e898f4b7e8a9dd60dd40ce264ca679cf3162bfaa5a89e85dda19acf98676; SSIS 625c6a571906aee7a0db29b49afedb09fdc6d7cf, FFSS a2ca06a7755f5999b0c148734246a7103373c30a, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Current SSIS e67d59a1 / FFSS ca28ee39 not adopted; #519 pending.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/job/156241338041","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/artifacts/17368824019","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/artifacts/17369666185","Independent inspection 2026-12-20 JST: 190125 bytes, ZIP SHA-256/CRC match; 12 indexes, 92 payloads, four producer references; standalone and embedded JUnit identical; 24 testcase elements, aggregate 126, no skips/errors/failures, 20.405 s. Expiry 2027-03-20T14:02:00Z.","81 archived states step 0–80, max energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance 2.8959170117470734e-08 nm; final energy 1.270095140171179e-13 kJ/mol. Science grid 53/53; not a fresh simulation.",Four producer receipts cover 4/3/3/2 cases; CPython 3.15.3. No aggregate peak RAM or child-process measurements.,"Six real research crosschecks passed. Golden spiral, rotational damping and nine physics-root real crosschecks skipped in ordinary JUnit 17369642479, absent in dedicated JUnit; #519 proposes selecting the existing methods with newer pins. No per-research C004 receipt claimed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50634720311/attempts/1"
      receipt:
        run_id: 50634720311
        attempt: 1
        artifact_run_id: 50634720311
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 803f597e66b9392bcc90c551610ec2387ecad5ba
        artifact_sha256: adb8316b77a045946d7a8c5671e8b1b64bfa5bdfb48342addda8c313c57a10ec
        checks[12:]{status,detail}:
          source_sha: pass,All 12 indexes agree on archived Aoi commit/tree and external checkout identities; not current SSIS/FFSS main.
          scope: pass,Dedicated job succeeded; 12 evidence indexes and four producer reference hashes match. No explicit artifact scope label.
          regression: pass,"24 testcase elements, aggregate 126, 0 skips/errors/failures; science grid 53/53 and six real crosschecks, not golden/rotor/physics-root."
          analysis: pass,81 archived observations independently compared to saved references; no new simulation.
          negative: pass,"Bad input, tampered receipts, mixed-run and producer mismatch tests passed in original JUnit."
          compression: pass,Original and restored verdict bytes match; restored input not independently replayed.
          frames: pass,Recorded pair and Etch handoff tests passed; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run proposition test passed; mixed run reason different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,"Mixed run verdict null, different_run."
          artifact_hash: pass,"ZIP SHA-256/CRC, 92 indexed payload lengths/hashes, four producer reference hashes and embedded/standalone JUnit match."
          failure_evidence: unknown,Actual failed C004 and same-candidate retry retention unobserved; follow-main producer receipts and child-process environment not verified.
    - sha: 7197638398a429e035407a69f95599ee094ad325
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "12 required evidence cases; 11 real SSIS research crosschecks including physics-root groups 2 and 3; 29 JUnit testcase elements, aggregate 131, no skips/errors/failures. Only the archived checkout is verified."
      facts[8]: Archived tree 858b0ef2b00ae4ce21a07e508a33b13fdd1f06f2; scope SHA-256 20e2d911a6ec4cda1635b64de4d4ad7a544d9af8f69a8dcd0b1168e1e99f196f. SSIS 9f31a5cd85095412364dd42c1dd6de08043435bb; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS main have advanced; their newer snapshots are not covered.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/job/156291470894","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/artifacts/17376295541","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/artifacts/17376056154","Independent inspection 2026-12-21 JST: 190279 bytes, ZIP SHA-256/CRC match, all 12 indexes agree on scope and checkout identities, 92 payload lengths/hashes, four producer reference hashes, embedded and standalone JUnit identical. 29 testcase elements, aggregate 131, no skips/errors/failures, 26.095 seconds. API expiry 2027-03-20T16:31:18Z.","81 archived states step 0–80; maximum energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance difference 2.8959170117470734e-08 nm; final energy difference 1.270095140171179e-13 kJ/mol. 53 science grid cases. Recomparison of recorded values, not a fresh simulation.",Four producer references cover 4/3/3/2 cases; CPython 3.12.16; source/run/attempt match. No new aggregate RSS or child-process resource measurement.,"Ordinary JUnit 17376211926 skips seven real SSIS crosschecks absent from the dedicated selection, including wave interface and physics-root 4. Aoi #526 addresses those two. Their execution and the newer SSIS pin remain unverified; no separate C004 receipt claimed for individual research crosschecks."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/attempts/1"
      receipt:
        run_id: 50650708819
        attempt: 1
        artifact_run_id: 50650708819
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 7197638398a429e035407a69f95599ee094ad325
        artifact_sha256: 024a28d128c53c49c2cd96f886bd0345ced3c3b4e66dbf434ec3bc9eb66deb90
        checks[12:]{status,detail}:
          source_sha: pass,"API artifact head SHA and 12 index/producer source identities agree; archived tree recorded, not independently fetched through commit tree API."
          scope: pass,Dedicated job/verify-c004 succeeded; index scopes and producer references match.
          regression: pass,"29 testcase elements, aggregate 131; 12 indexed cases, 53 science-grid cases, 11 real research crosschecks; no skips/errors/failures. Seven ordinary-only real crosschecks remain outside the dedicated selection."
          analysis: pass,All 81 archived observations independently compared to saved references; no new simulation.
          negative: pass,"JUnit confirms bad input, tampered receipt, mixed-run and producer mismatch tests."
          compression: pass,Original and restored proposition bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests passed; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run proposition true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,Mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC, 92 payload lengths/hashes, four producer reference hashes and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and producer-attempt binding unverified; previous follow-main candidate failed at an older SSIS pin.
    - sha: 7197638398a429e035407a69f95599ee094ad325
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "12 required evidence cases; 11 real SSIS research crosschecks including physics-root groups 2 and 3; 29 JUnit testcase elements, aggregate 131, no skips/errors/failures. Only the archived checkout is verified."
      facts[8]: Archived tree 858b0ef2b00ae4ce21a07e508a33b13fdd1f06f2; scope SHA-256 20e2d911a6ec4cda1635b64de4d4ad7a544d9af8f69a8dcd0b1168e1e99f196f. SSIS 9f31a5cd85095412364dd42c1dd6de08043435bb; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. SSIS and FFSS main have advanced; their newer snapshots are not covered.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/job/156291470920","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/artifacts/17376440342","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/artifacts/17375961401","Independent inspection 2026-12-21 JST: 190187 bytes, ZIP SHA-256/CRC match, all 12 indexes agree on scope and checkout identities, 92 payload lengths/hashes, four producer reference hashes, embedded and standalone JUnit identical. 29 testcase elements, aggregate 131, no skips/errors/failures, 29.157 seconds. API expiry 2027-03-20T16:31:18Z.","81 archived states step 0–80; maximum energy difference 4.440892098500626e-16 kJ/mol; gradient 2.4868995751603507e-14 kJ/(mol nm); final distance difference 2.8959170117470734e-08 nm; final energy difference 1.270095140171179e-13 kJ/mol. 53 science grid cases. Recomparison of recorded values, not a fresh simulation.",Four producer references cover 4/3/3/2 cases; CPython 3.15.3; source/run/attempt match. No new aggregate RSS or child-process resource measurement.,"Ordinary JUnit 17376211926 skips seven real SSIS crosschecks absent from the dedicated selection, including wave interface and physics-root 4. Aoi #526 addresses those two. Their execution and the newer SSIS pin remain unverified; no separate C004 receipt claimed for individual research crosschecks."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50650708819/attempts/1"
      receipt:
        run_id: 50650708819
        attempt: 1
        artifact_run_id: 50650708819
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 7197638398a429e035407a69f95599ee094ad325
        artifact_sha256: 7a68f01c2cbe2302f35bc12a6fb22cd97e86970b9d03dfe39fa9aeaca901cfb0
        checks[12:]{status,detail}:
          source_sha: pass,"API artifact head SHA and 12 index/producer source identities agree; archived tree recorded, not independently fetched through commit tree API."
          scope: pass,Dedicated job/verify-c004 succeeded; index scopes and producer references match.
          regression: pass,"29 testcase elements, aggregate 131; 12 indexed cases, 53 science-grid cases, 11 real research crosschecks; no skips/errors/failures. Seven ordinary-only real crosschecks remain outside the dedicated selection."
          analysis: pass,All 81 archived observations independently compared to saved references; no new simulation.
          negative: pass,"JUnit confirms bad input, tampered receipt, mixed-run and producer mismatch tests."
          compression: pass,Original and restored proposition bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests passed; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run proposition true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease true.
          c004_other: pass,Mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC, 92 payload lengths/hashes, four producer reference hashes and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and producer-attempt binding unverified; previous follow-main candidate failed at an older SSIS pin.
    - sha: c0c111d4379b94ea974647335d7e5457253b822f
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed. Archived push checkout only."
      facts[7]: "Recorded tree c0742120c4acdad6c0bcacd6adbcc38eebd4c58e; scope SHA-256 c9393e779eff3e31ff3025b31a25c7b432498dfd8873753acbfa5a80166b1505. External checkouts: SSIS b91e7ec5e03f3f36c1be564331b6f2ba460c8f8b, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main ad935442 is not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/job/156304805639","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/artifacts/17377274465","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/artifacts/17377762738","Independent inspection 2026-12-21 JST: 190263 bytes, ZIP SHA-256 and CRC match; 12 indexes, 92 indexed payload lengths/hashes, 4 unique producer reference hashes match. Embedded and standalone JUnit identical. 31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed. 15.886 seconds (JUnit suite time). API expiry 2027-03-20T17:11:19Z.","81 archived states per archive; max absolute energy error 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Recomparison of archived reference and observation, not new simulation.","CPython 3.12.16; shared producer receipt references only, not aggregate RAM or power. Provider checkout identities recorded in archive; separate newer follow-main candidate is not covered."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/attempts/1"
      receipt:
        run_id: 50654970188
        attempt: 1
        artifact_run_id: 50654970188
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: c0c111d4379b94ea974647335d7e5457253b822f
        artifact_sha256: 2fefe41ec792e319333d76fe760ba38e1595fbc2723d68d970526452e462acd2
        checks[12:]{status,detail}:
          source_sha: pass,API artifact head and 12 indexes agree on archived source identity.
          scope: pass,Dedicated job and verify-c004 succeeded; 12 index/producer references agree.
          regression: pass,"31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed."
          analysis: pass,All 81 archived observations recomputed against saved reference; no new simulation.
          negative: pass,"Native JUnit confirms bad input, tampered receipts and mixed-run tests; full malformed input coverage not claimed."
          compression: pass,Original and restored verdict bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests pass; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run verdict true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease verdict true.
          c004_other: pass,Archived mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC and 92 indexed payload lengths/hashes, 4 producer hashes match. Embedded and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and mixed-attempt producer binding still unverified.
    - sha: c0c111d4379b94ea974647335d7e5457253b822f
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed. Archived push checkout only."
      facts[7]: "Recorded tree c0742120c4acdad6c0bcacd6adbcc38eebd4c58e; scope SHA-256 c9393e779eff3e31ff3025b31a25c7b432498dfd8873753acbfa5a80166b1505. External checkouts: SSIS b91e7ec5e03f3f36c1be564331b6f2ba460c8f8b, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main ad935442 is not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/job/156304805602","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/artifacts/17377518556","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/artifacts/17377922269","Independent inspection 2026-12-21 JST: 190228 bytes, ZIP SHA-256 and CRC match; 12 indexes, 92 indexed payload lengths/hashes, 4 unique producer reference hashes match. Embedded and standalone JUnit identical. 31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed. 28.417 seconds (JUnit suite time). API expiry 2027-03-20T17:11:19Z.","81 archived states per archive; max absolute energy error 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Recomparison of archived reference and observation, not new simulation.","CPython 3.15.3; shared producer receipt references only, not aggregate RAM or power. Provider checkout identities recorded in archive; separate newer follow-main candidate is not covered."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50654970188/attempts/1"
      receipt:
        run_id: 50654970188
        attempt: 1
        artifact_run_id: 50654970188
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: c0c111d4379b94ea974647335d7e5457253b822f
        artifact_sha256: fc48c27364805efabf096ce0d462876650dcbe9240c02f23c7deb56a4539a7ed
        checks[12:]{status,detail}:
          source_sha: pass,API artifact head and 12 indexes agree on archived source identity.
          scope: pass,Dedicated job and verify-c004 succeeded; 12 index/producer references agree.
          regression: pass,"31 testcase elements (aggregate tests=133), 0 failures/errors/skips; 12 C004 required cases and 13 real SSIS crosschecks passed."
          analysis: pass,All 81 archived observations recomputed against saved reference; no new simulation.
          negative: pass,"Native JUnit confirms bad input, tampered receipts and mixed-run tests; full malformed input coverage not claimed."
          compression: pass,Original and restored verdict bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests pass; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run verdict true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease verdict true.
          c004_other: pass,Archived mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC and 92 indexed payload lengths/hashes, 4 producer hashes match. Embedded and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and mixed-attempt producer binding still unverified.
    - sha: 6eb4fe1b968d58f204cae616ec1da83a566cd0e4
      command: follow-main / candidate full pytest (Python 3.15)
      result: "Native JUnit 2,943 testcase elements (aggregate tests=3,749), 0 failures/errors, 34 skipped; 12 C004 and 13 real SSIS crosschecks passed; five other SSIS crosschecks skipped. Candidate test/JUnit/publication SHA equal; workflow event SHA is the older base, not the candidate."
      facts[7]: "Recorded tree 80a2c8605066be943079b7df7d81aa438185a999; scope SHA-256 73b3a42379aecc96d0719407bec69614ea909bae293a9b7678619171b9003f90. External checkouts: SSIS b91e7ec5e03f3f36c1be564331b6f2ba460c8f8b, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy 235b2bb6075bf9361ed5949d23d654a563f4ddd9, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main ad935442 is not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50656421582/job/156309390033","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50656421582/artifacts/17378123836","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50656421582/artifacts/17378308604","Independent inspection 2026-12-21 JST: 213527 bytes, ZIP SHA-256 and CRC match; 12 indexes, 92 indexed payload lengths/hashes, 1 unique producer reference hashes match. Native JUnit separately verified; no embedded XML in candidate ZIP. Native JUnit 2,943 testcase elements (aggregate tests=3,749), 0 failures/errors, 34 skipped; 12 C004 and 13 real SSIS crosschecks passed; five other SSIS crosschecks skipped. 112.04 seconds (candidate check wall). API expiry 2027-01-03T17:29:32Z (native JUnit one second earlier).","81 archived states per archive; max absolute energy error 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Recomparison of archived reference and observation, not new simulation.","CPython 3.15.3; shared producer receipt references only, not aggregate RAM or power. Candidate external checkout remote/repository not observed; do not infer. Event/API artifact head SHA c0c111d4379b94ea974647335d7e5457253b822f; internal candidate check/JUnit/final SHA 6eb4fe1b968d58f204cae616ec1da83a566cd0e4. No retry, check_runs=1, exit=0, published=true. Python 3.12 at candidate SHA unobserved."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50656421582/attempts/1"
      receipt:
        run_id: 50656421582
        attempt: 1
        artifact_run_id: 50656421582
        artifact_attempt: 1
        scope: follow-main / candidate full pytest (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 6eb4fe1b968d58f204cae616ec1da83a566cd0e4
        artifact_sha256: 3166c72776f23a791d14204021813c0662932859d54ff07315c313e0101bfd3e
        checks[12:]{status,detail}:
          source_sha: pass,"Internal candidate commit/tree, all 12 indexes and audit last-check/JUnit/final SHA agree. API event head is older base; CI join must preserve this distinction."
          scope: pass,Existing follow-main job and audit report candidate executed; no candidate Python 3.12 evidence or explicit artifact scope label.
          regression: pass,"Native JUnit 2,943 testcase elements (aggregate tests=3,749), 0 failures/errors, 34 skipped; 12 C004 and 13 real SSIS crosschecks passed; five other SSIS crosschecks skipped."
          analysis: pass,All 81 archived observations recomputed against saved reference; no new simulation.
          negative: pass,"Native JUnit confirms bad input, tampered receipts and mixed-run tests; full malformed input coverage not claimed."
          compression: pass,Original and restored verdict bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests pass; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run verdict true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease verdict true.
          c004_other: pass,Archived mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC and 92 indexed payload lengths/hashes, 1 producer hashes match. Separate native JUnit ZIP verified."
          failure_evidence: unknown,Actual same-candidate retry and mixed-attempt producer binding still unverified.
    - sha: f7003b64130190dca3f0edc34e136e654125ab77
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only."
      facts[7]: "Recorded tree 8d6470171027c005e9bf8eac67e0cb140c599e6f; scope SHA-256 ac3dc287b0864906185f58253b2b7d033f4018fbaf3a6fcd4aee27bb1684b1f9. External checkouts: SSIS 84c830209d6306c178fbbb643ba3be80255301fe, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main ad935442 and TalkCompress main 75ceb97c are not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/job/156412650936","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/artifacts/17390843862","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/artifacts/17391875664","Independent inspection 2026-12-21 JST: 190315 bytes, ZIP SHA-256 and CRC match; 12 indexes, 92 indexed payload lengths/hashes, 4 unique producer reference hashes match. Embedded and standalone JUnit identical. 35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only. 19.730 seconds (JUnit suite time). API expiry 2027-03-20T22:34:38Z.","81 archived states per archive; max absolute energy error 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Recomparison of archived reference and observation, not new simulation.","CPython 3.12.16; shared producer receipt references only, not aggregate RAM or power. Provider checkout identities recorded in archive. No independent browser replay or decoding."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/attempts/1"
      receipt:
        run_id: 50689289397
        attempt: 1
        artifact_run_id: 50689289397
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: f7003b64130190dca3f0edc34e136e654125ab77
        artifact_sha256: 62a8edfe88828c4fec853a7e928b43f4d70d18bd947f179f4673121f1187c8bf
        checks[12:]{status,detail}:
          source_sha: pass,API artifact head and 12 indexes agree on archived source identity.
          scope: pass,Dedicated job and verify-c004 succeeded; 12 index/producer references agree.
          regression: pass,"35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only."
          analysis: pass,All 81 archived observations recomputed against saved reference; no new simulation.
          negative: pass,"Native JUnit confirms bad input, tampered receipts and mixed-run tests; full malformed input coverage not claimed."
          compression: pass,Original and restored verdict bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests pass; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run verdict true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease verdict true.
          c004_other: pass,Archived mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC and 92 indexed payload lengths/hashes, 4 producer hashes match. Embedded and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and mixed-attempt producer binding still unverified.
    - sha: f7003b64130190dca3f0edc34e136e654125ab77
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only."
      facts[7]: "Recorded tree 8d6470171027c005e9bf8eac67e0cb140c599e6f; scope SHA-256 ac3dc287b0864906185f58253b2b7d033f4018fbaf3a6fcd4aee27bb1684b1f9. External checkouts: SSIS 84c830209d6306c178fbbb643ba3be80255301fe, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS main ad935442 and TalkCompress main 75ceb97c are not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/job/156412650926","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/artifacts/17391518127","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/artifacts/17391776643","Independent inspection 2026-12-21 JST: 190374 bytes, ZIP SHA-256 and CRC match; 12 indexes, 92 indexed payload lengths/hashes, 4 unique producer reference hashes match. Embedded and standalone JUnit identical. 35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only. 20.476 seconds (JUnit suite time). API expiry 2027-03-20T22:34:38Z.","81 archived states per archive; max absolute energy error 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Recomparison of archived reference and observation, not new simulation.","CPython 3.15.3; shared producer receipt references only, not aggregate RAM or power. Provider checkout identities recorded in archive. No independent browser replay or decoding."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50689289397/attempts/1"
      receipt:
        run_id: 50689289397
        attempt: 1
        artifact_run_id: 50689289397
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: f7003b64130190dca3f0edc34e136e654125ab77
        artifact_sha256: 9ebd2b96d812f3fb51e6edadba367f1a79932a3e3f0c5d4e2cca48f3c6d5bf21
        checks[12:]{status,detail}:
          source_sha: pass,API artifact head and 12 indexes agree on archived source identity.
          scope: pass,Dedicated job and verify-c004 succeeded; 12 index/producer references agree.
          regression: pass,"35 testcase elements (aggregate tests=137), 0 failures/errors/skips; 12 C004 required cases and 17 real SSIS crosschecks passed; 53 exam provider tests passed. Archived push checkout only."
          analysis: pass,All 81 archived observations recomputed against saved reference; no new simulation.
          negative: pass,"Native JUnit confirms bad input, tampered receipts and mixed-run tests; full malformed input coverage not claimed."
          compression: pass,Original and restored verdict bytes match; independent decoding/reexecution not performed.
          frames: pass,Recorded pair and Etch handoff tests pass; full browser/ASCII replay not independently verified.
          run_relation: pass,Saved-run verdict true; mixed run null/different_run.
          c004_same: pass,Archived energy decrease verdict true.
          c004_other: pass,Archived mixed run null/different_run.
          artifact_hash: pass,"ZIP SHA-256/CRC and 92 indexed payload lengths/hashes, 4 producer hashes match. Embedded and standalone JUnit match."
          failure_evidence: unknown,Actual same-candidate retry and mixed-attempt producer binding still unverified.
    - sha: 540d541888149aa0b1f5b7ba3c0a30caf431a907
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "39 passed, 102 subtests passed, 0 failed/skipped; 12 required C004 cases verified. Historical source identity is retained."
      facts[8]: "Observed 2026-12-21 JST. Exact run 50781747062 attempt 1, checkout tree bfb63d3517a39edfb6bc0b68bec0377f94a0b046; SSIS fixed at 1714a408b9a6a99ac7d506a360f91cb7ba33f525, not later SSIS #329. FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/job/156709749946","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/artifacts/17429356630","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/artifacts/17428927327","Producer log: 22.94 seconds. Independent original ZIP inspection: 190984 bytes; SHA-256 and CRC matched; 12 indexes, 92 indexed payload lengths and hashes, four distinct producer reference files matched. Embedded and standalone JUnit byte-identical. Artifact metadata expiration 2027-03-21T10:35:50Z.","81 consecutive archived states (0–80); maximum absolute energy difference 4.440892098500626e-16 kJ/mol; gradient difference 2.4868995751603507e-14 kJ/(mol nm); final distance difference 2.8959170117470734e-08 nm; final energy difference 1.270095140171179e-13 kJ/mol; energy nonincreasing. Archived reference comparison, not a new simulation.","Mixed-run verdict null with reason different_run. Original and restored proposition bytes match. No independent browser replay, fresh decoding or actual failed-attempt retention measurement.","Source: https://github.com/myon-bioinformatics/Aoi/blob/540d541888149aa0b1f5b7ba3c0a30caf431a907/tests/test_ssis_vacuum_real_integration.py"
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/attempts/1"
      receipt:
        run_id: 50781747062
        attempt: 1
        artifact_run_id: 50781747062
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 540d541888149aa0b1f5b7ba3c0a30caf431a907
        artifact_sha256: 4f611018d0d56a4464f73c2363f4e1386a03c7e2d5965c38e6567b0eb8188d35
        checks[12:]{status,detail}:
          source_sha: pass,Producer printed checkout commit/tree; all 12 archive indexes agree.
          scope: pass,"Producer verify-c004 and embedded JUnit confirm 12 required cases; independent file hashes and producer references match. Exact artifact scope label is not stored in index, so artifact_scope remains null."
          regression: pass,"39 passed and 102 subtests passed; 12 required C004 cases individually checked, no required skips/failures."
          analysis: pass,Recomputed differences for all 81 saved reference/observation pairs and final minimum; no independent new numerical simulation.
          negative: pass,Native JUnit required bad PDB/forcefield and tampered receipt cases passed; no universal malformed-input claim.
          compression: pass,Required producer test passed; independently confirmed restored and original proposition bytes match. No new decoding.
          frames: unknown,Producer recorded-pair/Etch tests passed; all real browser/ASCII playback frames not independently checked.
          run_relation: pass,Native required replay and mixed-run cases passed; archived mixed verdict null/different_run.
          c004_same: pass,Required energy-decrease and saved-run proposition tests passed.
          c004_other: pass,Archived mixed.json has null verdict and different_run.
          artifact_hash: pass,"Independent ZIP SHA-256/CRC, all 92 indexed lengths/hashes and 4 distinct producer file hashes, embedded versus standalone JUnit bytes match."
          failure_evidence: unknown,Actual failing CI attempt and mixed retry retention not observed.
    - sha: 540d541888149aa0b1f5b7ba3c0a30caf431a907
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "39 passed, 102 subtests passed, 0 failed/skipped; 12 required C004 cases verified. Historical source identity is retained."
      facts[8]: "Observed 2026-12-21 JST. Exact run 50781747062 attempt 1, checkout tree bfb63d3517a39edfb6bc0b68bec0377f94a0b046; SSIS fixed at 1714a408b9a6a99ac7d506a360f91cb7ba33f525, not later SSIS #329. FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/job/156709749891","Original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/artifacts/17429371652","JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/artifacts/17428777636","Producer log: 21.30 seconds. Independent original ZIP inspection: 191005 bytes; SHA-256 and CRC matched; 12 indexes, 92 indexed payload lengths and hashes, four distinct producer reference files matched. Embedded and standalone JUnit byte-identical. Artifact metadata expiration 2027-03-21T10:35:50Z.","81 consecutive archived states (0–80); maximum absolute energy difference 4.440892098500626e-16 kJ/mol; gradient difference 2.4868995751603507e-14 kJ/(mol nm); final distance difference 2.8959170117470734e-08 nm; final energy difference 1.270095140171179e-13 kJ/mol; energy nonincreasing. Archived reference comparison, not a new simulation.","Mixed-run verdict null with reason different_run. Original and restored proposition bytes match. No independent browser replay, fresh decoding or actual failed-attempt retention measurement.","Source: https://github.com/myon-bioinformatics/Aoi/blob/540d541888149aa0b1f5b7ba3c0a30caf431a907/tests/test_ssis_vacuum_real_integration.py"
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50781747062/attempts/1"
      receipt:
        run_id: 50781747062
        attempt: 1
        artifact_run_id: 50781747062
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 540d541888149aa0b1f5b7ba3c0a30caf431a907
        artifact_sha256: d20ff579fe3fca19da7eb987442b54efb9a78199da010e4013b47ff759963e12
        checks[12:]{status,detail}:
          source_sha: pass,Producer printed checkout commit/tree; all 12 archive indexes agree.
          scope: pass,"Producer verify-c004 and embedded JUnit confirm 12 required cases; independent file hashes and producer references match. Exact artifact scope label is not stored in index, so artifact_scope remains null."
          regression: pass,"39 passed and 102 subtests passed; 12 required C004 cases individually checked, no required skips/failures."
          analysis: pass,Recomputed differences for all 81 saved reference/observation pairs and final minimum; no independent new numerical simulation.
          negative: pass,Native JUnit required bad PDB/forcefield and tampered receipt cases passed; no universal malformed-input claim.
          compression: pass,Required producer test passed; independently confirmed restored and original proposition bytes match. No new decoding.
          frames: unknown,Producer recorded-pair/Etch tests passed; all real browser/ASCII playback frames not independently checked.
          run_relation: pass,Native required replay and mixed-run cases passed; archived mixed verdict null/different_run.
          c004_same: pass,Required energy-decrease and saved-run proposition tests passed.
          c004_other: pass,Archived mixed.json has null verdict and different_run.
          artifact_hash: pass,"Independent ZIP SHA-256/CRC, all 92 indexed lengths/hashes and 4 distinct producer file hashes, embedded versus standalone JUnit bytes match."
          failure_evidence: unknown,Actual failing CI attempt and mixed retry retention not observed.
    - sha: f27459c61070c69f4aa3088e4f746f461343c8bd
      command: C003 four-factor performance / CPython 3.12.16
      result: "18/18 trials, 54 passing named JUnit cases, all 123-proposition outputs equal. Serial reuse fastest (1.826 s vs 4.726 s); historical PR checkout, not current Aoi main or whole CI."
      facts[8]: "Source: https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221.md","Raw JSONL: https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl","Heavy job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/job/156260763078","Artifact: https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/artifacts/17371464984",Actual PR merge checkout f27459c61070c69f4aa3088e4f746f461343c8bd; artifact metadata head is e76b5cc0cc3b6f34dd29a25366f7bda574cf9716; provider documents identical tree. Measurement run overall did not pass (unrelated temporary workflow-step count guard); cleanup merge bc9a842c6a330b738a7997a49269e79d2f0b997f post-merge CI succeeded.,All 18 trials share output digest 0fb606c7554d64784f26bb6117afea8f51d0ca7acda9e011dccdad1b0a45b332; exact medians independently recomputed from committed rows. 2205/2212 RSS snapshots complete; incomplete snapshots excluded. Source report compared 40 JSONL rows to job log.,"Artifact metadata SHA-256 sha256:02a469ce617f16b37a2b449a6304c158d47c17675b212f9806ff8c2a63a67c5d; archive not independently rehashed in this parent update. Producer did compare downloaded artifact records to job log; raw numeric evidence preserved in Aoi.","NagoyAction API execute_dependencies; serial evaluates 3→1, parallel worker-local reuse 3→2. RSS is sampled sum of concurrently visible command tree with shared pages counted per process; observer excluded. Energy is CPU-based estimate, not measured power. No fleet-wide or full CI performance claim."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/attempts/1"
      receipt:
        run_id: 50640905066
        attempt: 1
        artifact_run_id: 50640905066
        artifact_attempt: 1
        scope: "C003 performance, 3 named read-only pytest cases, Python 3.12 and 3.15, six conditions × three repetitions per version (heavy job)"
        artifact_scope: "C003 performance, 3 named read-only pytest cases, Python 3.12 and 3.15, six conditions × three repetitions per version (heavy job)"
        artifact_source_sha: f27459c61070c69f4aa3088e4f746f461343c8bd
        artifact_sha256: 02a469ce617f16b37a2b449a6304c158d47c17675b212f9806ff8c2a63a67c5d
        checks[4:]{status,detail}:
          source_sha: pass,Committed source context and exact historical merge SHA; provider reports the same measurement-head tree; not current main.
          artifact_hash: unknown,GitHub archive digest metadata observed; ZIP not independently rehashed here. Provider matched downloaded records to log.
          scope: pass,"18 trials, six lanes × three repeats in this Python version, three exact named JUnit cases per trial."
          regression: pass,54 passing JUnit cases and full 123-proposition digest identical; this is not the overall CI conclusion.
        performance:
          workload: "Aoi C003: same three read-only proposition tests; same 123-proposition output digest"
          environment: "CPython 3.12.16; Ubuntu 26.04, 4 usable vCPUs, pytest 9.1.1, xdist 3.9.0, 2 workers, thread limits 1; cache/autoload disabled; n=3 medians per lane; NagoyAction execute_dependencies; actual checkout f27459c61070c69f4aa3088e4f746f461343c8bd"
          skip_condition: Reuse one module-scoped evaluation per worker for identical immutable inputs; no test is skipped.
          rss_method: "Median of each trial sampled simultaneous command+descendant RSS sum peak; 20 ms requested sleep; 2205/2212 complete snapshots; shared pages per-process, observer excluded; transient peaks may be missed."
          energy_method: "NagoyAction ci_energy_estimate: 4.26 J per waited-child CPU core-second; not measured power or whole-runner CPU."
          lanes[6]{executor,skip,workers,wall_seconds,peak_tree_rss_bytes,estimated_energy_j,result_match,detail}:
            serial,false,1,4.725739011999991,475095040,20.406179579999996,pass,"3 repetitions; median CPU 4.790183 core-s; 3 evaluations; 1 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
            serial,true,1,1.8264889259999961,455581696,7.804903620000013,pass,"3 repetitions; median CPU 1.832137 core-s; 1 evaluations; 1 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
            nagoyaction,false,2,3.596366544999995,904040448,23.663222219999994,pass,"3 repetitions; median CPU 5.554747 core-s; 3 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
            nagoyaction,true,2,2.1509695909999778,900603904,17.4887697,pass,"3 repetitions; median CPU 4.105345 core-s; 2 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
            xdist,false,2,3.7928331770000057,923840512,24.651124739999986,pass,"3 repetitions; median CPU 5.786649 core-s; 3 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
            xdist,true,2,2.365678279000008,925536256,18.634969559999988,pass,"3 repetitions; median CPU 4.374406 core-s; 2 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.12.jsonl"
    - sha: f27459c61070c69f4aa3088e4f746f461343c8bd
      command: C003 four-factor performance / CPython 3.15.3
      result: "18/18 trials, 54 passing named JUnit cases, all 123-proposition outputs equal. Serial reuse fastest (1.956 s vs 4.955 s); historical PR checkout, not current Aoi main or whole CI."
      facts[8]: "Source: https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221.md","Raw JSONL: https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl","Heavy job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/job/156260763078","Artifact: https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/artifacts/17371464984",Actual PR merge checkout f27459c61070c69f4aa3088e4f746f461343c8bd; artifact metadata head is e76b5cc0cc3b6f34dd29a25366f7bda574cf9716; provider documents identical tree. Measurement run overall did not pass (unrelated temporary workflow-step count guard); cleanup merge bc9a842c6a330b738a7997a49269e79d2f0b997f post-merge CI succeeded.,All 18 trials share output digest 0fb606c7554d64784f26bb6117afea8f51d0ca7acda9e011dccdad1b0a45b332; exact medians independently recomputed from committed rows. 2362/2372 RSS snapshots complete; incomplete snapshots excluded. Source report compared 40 JSONL rows to job log.,"Artifact metadata SHA-256 sha256:02a469ce617f16b37a2b449a6304c158d47c17675b212f9806ff8c2a63a67c5d; archive not independently rehashed in this parent update. Producer did compare downloaded artifact records to job log; raw numeric evidence preserved in Aoi.","NagoyAction API parallel_map(process); serial evaluates 3→1, parallel worker-local reuse 3→2. RSS is sampled sum of concurrently visible command tree with shared pages counted per process; observer excluded. Energy is CPU-based estimate, not measured power. No fleet-wide or full CI performance claim."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50640905066/attempts/1"
      receipt:
        run_id: 50640905066
        attempt: 1
        artifact_run_id: 50640905066
        artifact_attempt: 1
        scope: "C003 performance, 3 named read-only pytest cases, Python 3.12 and 3.15, six conditions × three repetitions per version (heavy job)"
        artifact_scope: "C003 performance, 3 named read-only pytest cases, Python 3.12 and 3.15, six conditions × three repetitions per version (heavy job)"
        artifact_source_sha: f27459c61070c69f4aa3088e4f746f461343c8bd
        artifact_sha256: 02a469ce617f16b37a2b449a6304c158d47c17675b212f9806ff8c2a63a67c5d
        checks[4:]{status,detail}:
          source_sha: pass,Committed source context and exact historical merge SHA; provider reports the same measurement-head tree; not current main.
          artifact_hash: unknown,GitHub archive digest metadata observed; ZIP not independently rehashed here. Provider matched downloaded records to log.
          scope: pass,"18 trials, six lanes × three repeats in this Python version, three exact named JUnit cases per trial."
          regression: pass,54 passing JUnit cases and full 123-proposition digest identical; this is not the overall CI conclusion.
        performance:
          workload: "Aoi C003: same three read-only proposition tests; same 123-proposition output digest"
          environment: "CPython 3.15.3; Ubuntu 26.04, 4 usable vCPUs, pytest 9.1.1, xdist 3.9.0, 2 workers, thread limits 1; cache/autoload disabled; n=3 medians per lane; NagoyAction parallel_map(process); actual checkout f27459c61070c69f4aa3088e4f746f461343c8bd"
          skip_condition: Reuse one module-scoped evaluation per worker for identical immutable inputs; no test is skipped.
          rss_method: "Median of each trial sampled simultaneous command+descendant RSS sum peak; 20 ms requested sleep; 2362/2372 complete snapshots; shared pages per-process, observer excluded; transient peaks may be missed."
          energy_method: "NagoyAction ci_energy_estimate: 4.26 J per waited-child CPU core-second; not measured power or whole-runner CPU."
          lanes[6]{executor,skip,workers,wall_seconds,peak_tree_rss_bytes,estimated_energy_j,result_match,detail}:
            serial,false,1,4.954593321000004,482529280,21.243371820000025,pass,"3 repetitions; median CPU 4.986707 core-s; 3 evaluations; 1 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
            serial,true,1,1.955805837000014,466649088,8.296626899999989,pass,"3 repetitions; median CPU 1.947565 core-s; 1 evaluations; 1 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
            nagoyaction,false,2,3.8143140280000125,1002135552,25.46593068,pass,"3 repetitions; median CPU 5.977918 core-s; 3 evaluations; 6 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
            nagoyaction,true,2,2.355379078999988,1018355712,19.348306559999997,pass,"3 repetitions; median CPU 4.541856 core-s; 2 evaluations; 6 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
            xdist,false,2,3.9191912170000194,944017408,25.93766603999996,pass,"3 repetitions; median CPU 6.088654 core-s; 3 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
            xdist,true,2,2.526868188999998,956567552,19.497206339999988,pass,"3 repetitions; median CPU 4.576809 core-s; 2 evaluations; 3 sampled peak processes; identical JUnit/output; https://github.com/myon-bioinformatics/Aoi/blob/bc9a842c6a330b738a7997a49269e79d2f0b997f/docs/evidence/c003-performance-20261221-3.15.jsonl"
    - sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "40 passed, 102 subtests passed; 12 required C004 cases individually verified, no failures/errors/skips; only this checkout."
      facts[6]: "Observed 2026-12-21 JST. Archived exact Aoi commit/tree 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183 / 0fba2cac79553fdfb7e68964dbd8c97c702e1243; scope SHA-256 968048e70e5d1a486b2ac0b06571e2e903bccdb17bf98e5cbc4a507200bf1567. Run 50806300421 attempt 1, push.","External checkout identities in all indexes: SSIS e71fc7506631bf181becf34860696d68b15474ed, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS and TalkCompress observed newer main are not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/job/156793006473; original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/artifacts/17440501734; standalone JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/artifacts/17439957007.","Independent archive inspection: 191099 bytes, both ZIP digests match GitHub metadata; CRC valid. 12 indexes, 92 payload sizes and SHA-256 values, four distinct producer receipt SHA-256 values, all run/attempt and source identities match; no unindexed members beyond original indexes, producers and JUnit. Embedded and standalone JUnit byte-identical. JUnit 40 testcase elements / aggregate 142, errors/failures/skips=0; suite time 27.321 s. Artifact expiry 2027-03-21T13:01:21Z.","All 81 consecutive saved observations (0–80) re-compared; all recorded verdicts true, actual energy nonincreasing; maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Not a new physics simulation.","Native JUnit includes real Kelvin crosscheck without skip. Archived mixed verdict null/different_run; original and restored proposition bytes independently match. Full browser/ASCII replay, fresh decoding and failed attempt retention not independently verified."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/attempts/1"
      receipt:
        run_id: 50806300421
        attempt: 1
        artifact_run_id: 50806300421
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
        artifact_sha256: a7e1af681621f75682fc009cb8836f96c9b5e0bbb726b38b6e1eaed8feed8515
        checks[12:]{status,detail}:
          source_sha: pass,Exact checkout commit/tree printed by producer verifier; all original indexes and producer records agree on SHA and run/attempt. External checkouts from archived scope.
          scope: pass,"Dedicated execution and required-case gate succeeded; all 12 indexed test names present in native JUnit, four producer references match. No explicit artifact scope label."
          regression: pass,"40 testcase elements, 102 subtests, no failures/errors/skips; includes actual Kelvin crosscheck."
          analysis: pass,Recomputed differences of recorded actual/reference values for all 81 consecutive observations; no new simulation.
          negative: pass,"Required native JUnit bad input, tampered receipts and mixed run tests passed; not universal malformed-input coverage."
          compression: pass,Actual producer regression passed; archived original and restored proposition bytes match; no fresh decoding.
          frames: unknown,Recorded pair and Etch handoff tests passed; real full-frame browser and ASCII replay not independently checked.
          run_relation: pass,Required saved run and different-run cases passed; archived mixed result null/different_run.
          c004_same: pass,Actual pipeline energy-decrease and saved-run tests passed.
          c004_other: pass,Archived mixed.json reports null verdict and null observation with reason different_run.
          artifact_hash: pass,Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer hashes match; embedded/native JUnit bytes equal.
          failure_evidence: unknown,Actual failing C004 attempt and mixed retry retention unobserved.
    - sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "40 passed, 102 subtests passed; 12 required C004 cases individually verified, no failures/errors/skips; only this checkout."
      facts[6]: "Observed 2026-12-21 JST. Archived exact Aoi commit/tree 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183 / 0fba2cac79553fdfb7e68964dbd8c97c702e1243; scope SHA-256 968048e70e5d1a486b2ac0b06571e2e903bccdb17bf98e5cbc4a507200bf1567. Run 50806300421 attempt 1, push.","External checkout identities in all indexes: SSIS e71fc7506631bf181becf34860696d68b15474ed, FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60, OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10, TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. FFSS and TalkCompress observed newer main are not covered.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/job/156793006533; original: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/artifacts/17438763495; standalone JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/artifacts/17439881713.","Independent archive inspection: 191028 bytes, both ZIP digests match GitHub metadata; CRC valid. 12 indexes, 92 payload sizes and SHA-256 values, four distinct producer receipt SHA-256 values, all run/attempt and source identities match; no unindexed members beyond original indexes, producers and JUnit. Embedded and standalone JUnit byte-identical. JUnit 40 testcase elements / aggregate 142, errors/failures/skips=0; suite time 22.888 s. Artifact expiry 2027-03-21T13:01:21Z.","All 81 consecutive saved observations (0–80) re-compared; all recorded verdicts true, actual energy nonincreasing; maximum energy difference 4.440892098500626e-16 kJ/mol, gradient 2.4868995751603507e-14 kJ/(mol nm), final distance 2.8959170117470734e-08 nm, final energy 1.270095140171179e-13 kJ/mol. Not a new physics simulation.","Native JUnit includes real Kelvin crosscheck without skip. Archived mixed verdict null/different_run; original and restored proposition bytes independently match. Full browser/ASCII replay, fresh decoding and failed attempt retention not independently verified."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300421/attempts/1"
      receipt:
        run_id: 50806300421
        attempt: 1
        artifact_run_id: 50806300421
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
        artifact_sha256: 81698515f8083cfa9285a3efb11d9f58e48ed478e18bf05ce553550988a78409
        checks[12:]{status,detail}:
          source_sha: pass,Exact checkout commit/tree printed by producer verifier; all original indexes and producer records agree on SHA and run/attempt. External checkouts from archived scope.
          scope: pass,"Dedicated execution and required-case gate succeeded; all 12 indexed test names present in native JUnit, four producer references match. No explicit artifact scope label."
          regression: pass,"40 testcase elements, 102 subtests, no failures/errors/skips; includes actual Kelvin crosscheck."
          analysis: pass,Recomputed differences of recorded actual/reference values for all 81 consecutive observations; no new simulation.
          negative: pass,"Required native JUnit bad input, tampered receipts and mixed run tests passed; not universal malformed-input coverage."
          compression: pass,Actual producer regression passed; archived original and restored proposition bytes match; no fresh decoding.
          frames: unknown,Recorded pair and Etch handoff tests passed; real full-frame browser and ASCII replay not independently checked.
          run_relation: pass,Required saved run and different-run cases passed; archived mixed result null/different_run.
          c004_same: pass,Actual pipeline energy-decrease and saved-run tests passed.
          c004_other: pass,Archived mixed.json reports null verdict and null observation with reason different_run.
          artifact_hash: pass,Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer hashes match; embedded/native JUnit bytes equal.
          failure_evidence: unknown,Actual failing C004 attempt and mixed retry retention unobserved.
    - sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
      command: Portfolio / PSWB Gradio / BrowserTestKit real integration (Python 3.12)
      result: "4 passed, 14 subtests passed (67.18 s, CI log); real Chromium/Gradio/Portfolio operations. 3.15 Gradio lane skipped by design. Exact attempt unavailable in this observation."
      facts[6]: "2026-12-21 JST follow-up audit. Canonical package integration push run 50806300113; Python 3.12 job https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300113/job/156792815896. Run and artifact metadata identify Aoi main 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183. Connector does not expose attempt; do not infer it.","Actual checkout logs: Portfolio 2bd4e601deac54caf0bc43055b6f43607aa01b2f, PSWB a0fc7424594b2e9cdc4e5b0a2c4315779ddcef29, BrowserTestKit 8768bd7aef9e75c246c6adba48659c499845e240. These are the tested pins, not a claim of latest provider main.","Actual pytest log: test_manuscript_and_editor, test_preview_startup_under_script_delay_failure_and_reload, test_provider_editor_and_chart_operations, test_saved_code_fragments all passed; generated native JUnit; 4 passed, 14 subtests passed in 67.18 s. Python 3.15 job https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300113/job/156792815459 skips the Gradio steps; not a Gradio pass.","Artifact https://github.com/myon-bioinformatics/Aoi/actions/runs/50806300113/artifacts/17438988949; 38696 bytes, not expired at observation, expires 2027-01-04T13:03:17Z. Upload log and GitHub artifact metadata agree on digest cc37eb420368c5e2e6ad847356c4f4c780cc519f539c3bc74c2b60d588de8b9e. No fresh original ZIP download or rehash in this follow-up.","Prior audit reported 7/7 saved DOM / visible text / BTK extracted matches, six operation images, 67.186 s JUnit time and independent ZIP hash/CRC match for this artifact. These are prior observations, not newly reproduced here.","Migration history: https://github.com/myon-bioinformatics/Aoi/issues/533#issuecomment-7912258444 records the verified d361c9316a31bbd686ce810926624c252c3164db candidate and PSWB deletion. No new Gradio implementation or duplicate test is needed. Pylab-specific opt-in and C004 full physical frame verification are separate scopes."
      source: "https://github.com/myon-bioinformatics/Aoi/blob/04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183/tests/test_portfolio_gradio.py"
      receipt:
        run_id: 50806300113
        attempt: null
        artifact_run_id: 50806300113
        artifact_attempt: null
        scope: Canonical package integration / Portfolio Gradio actual operations / Python 3.12
        artifact_scope: null
        artifact_source_sha: 04f48ea2a80a28c1c0a0bb8439be3ce3a2d7e183
        artifact_sha256: cc37eb420368c5e2e6ad847356c4f4c780cc519f539c3bc74c2b60d588de8b9e
        checks[7:]{status,detail}:
          source_sha: pass,"Run queried by exact SHA, artifact workflow_run head SHA agrees, all three provider checkouts verified in job log."
          scope: pass,Actual Python 3.12 Gradio/Chromium/Portfolio step and artifact upload succeeded; 3.15 Gradio steps skipped by design.
          regression: pass,Actual log lists all four named tests and 14 passing subtests; JUnit generated.
          negative: pass,Actual named startup delay/failure/reload test passed; this is not universal malformed input coverage.
          artifact_hash: unknown,Upload and artifact metadata digests agree; previous audit reported independent verification; original bytes not re-fetched here.
          frames: unknown,Actual UI operations passed; this is not an all-physical-frame C004 check.
          run_relation: unknown,Exact run attempt not exposed; no inference.
    - sha: 8fec4c540b39d37451678989ce55d06e1770a490
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "40 passed, 102 subtests passed (21.77 s, CI log); producer verified 12 required cases at exact archived Aoi checkout. Not new independent artifact-byte verification."
      facts[4]: "Observed 2026-12-21 JST; C004 verifier printed exact checkout 8fec4c540b39d37451678989ce55d06e1770a490, tree c4de627b645cf923c27f9d62b77400e7b220de60. Push run 50816190896 attempt 1.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/job/156826868040; original receipt: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/artifacts/17443909109; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/artifacts/17443628096.","Job checkout log: SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. No claim for newer provider revisions.","Producer verification, upload and artifact metadata agree on SHA/run; digest in job upload agrees with API. Original ZIP/JUnit bytes not retrieved, scope label not independently extracted. Source test runtime is not a parallel/reuse benchmark; all-process peak RSS/estimated J not measured."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/attempts/1"
      receipt:
        run_id: 50816190896
        attempt: 1
        artifact_run_id: 50816190896
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 8fec4c540b39d37451678989ce55d06e1770a490
        artifact_sha256: 1f11057a729f92dfd990ba94061d1050e960a7e8de003501ca6e591c7cb26e31
        checks[12:]{status,detail}:
          source_sha: pass,Exact producer verifier commit/tree and artifact API event head agree; archival internal content was not re-read.
          artifact_hash: unknown,Upload digest equals artifact API digest; ZIP bytes not downloaded or rehashed.
          scope: pass,Dedicated real offline C004 and required-case verification steps passed; exact job and attempt recorded.
          regression: pass,"CI log: 40 passed, 102 subtests passed; producer gate verified all 12 required cases, none skipped."
          analysis: pass,Producer verified required named recorded-pair SSIS independent-reference test; archived numerical values were not independently recomputed in this audit.
          negative: pass,Producer verified named bad PDB/forcefield and tampered-receipt rejection cases; not general malformed-input coverage.
          compression: pass,Producer verified required TalkCompress proposition round-trip case; archive bytes and compression before/after not independently measured.
          frames: unknown,Producer verified recorded-pair and Etch handoff cases; full DRAW/BTK browser/ASCII frame replay was not observed.
          run_relation: pass,Producer verified saved-run reuse and identical rerun unknown case; this is not evidence for arbitrary mixed attempts.
          c004_same: pass,Producer verified pipeline and saved-run cases in required-case gate.
          c004_other: pass,Producer verified identical-rerun-unknown case in required-case gate.
          failure_evidence: unknown,Actual failed C004 attempt and mixed retry retention not observed.
    - sha: 8fec4c540b39d37451678989ce55d06e1770a490
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "40 passed, 102 subtests passed (20.37 s, CI log); producer verified 12 required cases at exact archived Aoi checkout. Not new independent artifact-byte verification."
      facts[4]: "Observed 2026-12-21 JST; C004 verifier printed exact checkout 8fec4c540b39d37451678989ce55d06e1770a490, tree c4de627b645cf923c27f9d62b77400e7b220de60. Push run 50816190896 attempt 1.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/job/156826867733; original receipt: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/artifacts/17443971838; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/artifacts/17443228473.","Job checkout log: SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. No claim for newer provider revisions.","Producer verification, upload and artifact metadata agree on SHA/run; digest in job upload agrees with API. Original ZIP/JUnit bytes not retrieved, scope label not independently extracted. Source test runtime is not a parallel/reuse benchmark; all-process peak RSS/estimated J not measured."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190896/attempts/1"
      receipt:
        run_id: 50816190896
        attempt: 1
        artifact_run_id: 50816190896
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 8fec4c540b39d37451678989ce55d06e1770a490
        artifact_sha256: 4a130527af50023f6ead6d49c370f51bc8682d9f92270aba572a5cfb00cc7fa0
        checks[12:]{status,detail}:
          source_sha: pass,Exact producer verifier commit/tree and artifact API event head agree; archival internal content was not re-read.
          artifact_hash: unknown,Upload digest equals artifact API digest; ZIP bytes not downloaded or rehashed.
          scope: pass,Dedicated real offline C004 and required-case verification steps passed; exact job and attempt recorded.
          regression: pass,"CI log: 40 passed, 102 subtests passed; producer gate verified all 12 required cases, none skipped."
          analysis: pass,Producer verified required named recorded-pair SSIS independent-reference test; archived numerical values were not independently recomputed in this audit.
          negative: pass,Producer verified named bad PDB/forcefield and tampered-receipt rejection cases; not general malformed-input coverage.
          compression: pass,Producer verified required TalkCompress proposition round-trip case; archive bytes and compression before/after not independently measured.
          frames: unknown,Producer verified recorded-pair and Etch handoff cases; full DRAW/BTK browser/ASCII frame replay was not observed.
          run_relation: pass,Producer verified saved-run reuse and identical rerun unknown case; this is not evidence for arbitrary mixed attempts.
          c004_same: pass,Producer verified pipeline and saved-run cases in required-case gate.
          c004_other: pass,Producer verified identical-rerun-unknown case in required-case gate.
          failure_evidence: unknown,Actual failed C004 attempt and mixed retry retention not observed.
    - sha: 8fec4c540b39d37451678989ce55d06e1770a490
      command: Portfolio / PSWB Gradio / BrowserTestKit real integration (Python 3.12)
      result: "4 passed, 14 subtests passed in 80.39 s (actual CI log); Chromium/Gradio/Portfolio operations. The Python 3.15 Gradio lane was skipped by design."
      facts[4]: Observation 2026-12-21 JST; run 50816190233 attempt 1 at exact push head 8fec4c540b39d37451678989ce55d06e1770a490.,"Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190233/job/156826671711; artifact: https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190233/artifacts/17443309758.","Reviewed checkouts in job log: Portfolio 2bd4e601deac54caf0bc43055b6f43607aa01b2f; PSWB a0fc7424594b2e9cdc4e5b0a2c4315779ddcef29; BrowserTestKit 8768bd7aef9e75c246c6adba48659c499845e240.","Actual tests: manuscript/editor; preview startup under script delay/failure/reload; provider editor/chart operations; saved code fragments. Artifact upload digest equals API digest; original archive not downloaded. This is not full physical-frame replay or performance comparison."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50816190233/attempts/1"
      receipt:
        run_id: 50816190233
        attempt: 1
        artifact_run_id: 50816190233
        artifact_attempt: null
        scope: Canonical package integration / Portfolio Gradio actual operations / Python 3.12
        artifact_scope: null
        artifact_source_sha: 8fec4c540b39d37451678989ce55d06e1770a490
        artifact_sha256: 72dcfad2884a318584792ed6591c17189e461fb7993f22f0ba1fa79af6f9b85c
        checks[7:]{status,detail}:
          source_sha: pass,Exact workflow head and artifact metadata agree; all three provider checkouts printed in CI log.
          scope: pass,Python 3.12 actual operations step and artifact upload passed; 3.15 Gradio deliberately skipped.
          regression: pass,Four named tests and 14 subtests passed in job log.
          negative: pass,Startup script delay/failure/reload regression passed; not universal malformed-input coverage.
          artifact_hash: unknown,Upload and API digests agree; original archive bytes not downloaded.
          run_relation: unknown,Workflow attempt is 1; artifact attempt not independently encoded or recovered.
          frames: unknown,"Actual BTK/Chromium UI operations passed, not a complete DRAW physical-frame replay."
    - sha: 3de454429de6c59cad61a0101957047012f51095
      command: follow-main / candidate full pytest (Python 3.15)
      result: "2939 passed, 33 skipped, 829 subtests passed, 6 warnings in 109.57 s (CI log); 12 C004 required cases verified at prepared candidate SHA. Candidate was observed as Aoi main after the scheduled run; workflow event/metadata SHA is older base."
      facts[6]: "Observation 2026-12-21 JST. Prepared SHA 3de454429de6c59cad61a0101957047012f51095; C004 verifier printed same candidate/tree 7facf8d94a6ae2ab1398949c9f1aacf20f1a7199. Workflow event SHA 8fec4c540b39d37451678989ce55d06e1770a490, so this is not an exact-head push CI receipt.","Run 50821494860 attempt 1, successful follow-main job: https://github.com/myon-bioinformatics/Aoi/actions/runs/50821494860/job/156845082621; evidence: https://github.com/myon-bioinformatics/Aoi/actions/runs/50821494860/artifacts/17445089591; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/50821494860/artifacts/17445209596.","Candidate test and C004 producer gate actually ran; 33 skips are not passes. At the initial observation only upload and API digests were compared; API artifact head is event base.","TalkCompress existing evidence-packet measurement (job log): 29,644 B raw / 3,402 B zlib and 19,399 B raw / 2,618 B zlib, both status no_saving, no packet selected, roundtrip_verified null. These are separate follow-main evidence packets, not C004 proposition compression metrics.","No candidate Python 3.12 dedicated push run observed; no independent physical recalculation, full DRAW/BTK replay, actual failed attempt, aggregate RAM, estimated energy or matched serial/xdist/NagoyAction benchmark at this candidate.","Independent archive observation 2026-12-22 JST: original ZIP 214582 B and native JUnit ZIP 65766 B SHA-256 both equal GitHub artifact metadata, CRC clean; all 12 C004 indices, 92 indexed files (size and SHA-256), producer references, 14 Aoi Git paths, 4 pinned provider commit/tree pairs and 12 unique non-skipped JUnit cases agree. Internal candidate SHA and producer run/attempt match; event SHA remains older. JUnit archive SHA-256 38a1464bca1cbb554a365ecf51676fc4d561b4bfec0c23a446abf332a2bbee65. Both expire 2027-01-04 UTC; archived same-run replay and restored verdict match original bytes; mixed run verdict null with reason different_run. No independent packet decoding or browser rerun."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/50821494860/attempts/1"
      receipt:
        run_id: 50821494860
        attempt: 1
        artifact_run_id: 50821494860
        artifact_attempt: 1
        scope: follow-main / candidate full pytest (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 3de454429de6c59cad61a0101957047012f51095
        artifact_sha256: 9ff3e4d4526415a88973f10de3e925729fcfb5908a8f2616be6b4d04fd3a2ef1
        checks[12:]{status,detail}:
          source_sha: pass,"All 12 archive indices name candidate SHA/tree; 14 Aoi path IDs and four provider commit/tree pairs match independent GitHub reads. Workflow event SHA is still older."
          scope: pass,"Candidate check, full pytest and C004 verifier ran successfully; candidate Python 3.12 not observed."
          regression: pass,"CI log reports 2939 passed, 829 passing subtests and 33 skipped; 12 required C004 cases verified."
          artifact_hash: pass,"Both ZIP SHA-256 and CRC match; 92 indexed file sizes and SHA-256 values plus producer references independently verified."
          run_relation: pass,"All 12 indices and producer record agree on run 50821494860 attempt 1; artifact API event head remains older base. Exact artifact scope label is not independently established."
          analysis: unknown,12 required producer cases verified; independent numeric archive comparison not run.
          negative: unknown,Producer gate passed; specific negative-test records not independently inspected.
          compression: unknown,"Archived C004 restored-verdict.json equals proposition.json byte-for-byte; two source packet receipts report verified roundtrip. Packet decoding not independently executed; separate follow-main evidence packets had no_saving."
          frames: unknown,Full DRAW/BTK frame replay not independently observed.
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; proposition verdict true."
          c004_other: pass,"Archived mixed.json has verdict null and reason different_run."
          failure_evidence: unknown,Actual failed attempt/retry retention not observed.
    - sha: 15a77a7cebe82ff3a844de44f424bfdde725f640
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (18.75 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51863481608 attempt 1; verifier and all 12 archived evidence indices name Aoi 15a77a7cebe82ff3a844de44f424bfdde725f640, tree 51b2fda8097b655624086150cdd52cd59e772b7e. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/job/160343827985; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/artifacts/17878773269; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/artifacts/17878513547. Both expire 2027-03-25T23:21:11Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191308 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest 051ea5177ca7e3170362e06247a4a7a5a377c5b35bc6ac5a57b079b07beb87e1; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/attempts/1"
      receipt:
        run_id: 51863481608
        attempt: 1
        artifact_run_id: 51863481608
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 15a77a7cebe82ff3a844de44f424bfdde725f640
        artifact_sha256: 4ff8011c0f691fc07ae547a18d896101ba834523e32a078572f0708b73f2a159
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 18.75 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 15a77a7cebe82ff3a844de44f424bfdde725f640
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (23.78 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51863481608 attempt 1; verifier and all 12 archived evidence indices name Aoi 15a77a7cebe82ff3a844de44f424bfdde725f640, tree 51b2fda8097b655624086150cdd52cd59e772b7e. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/job/160343827976; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/artifacts/17879360517; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/artifacts/17879196322. Both expire 2027-03-25T23:21:11Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191353 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest a60f14b9093b2cbb9ac23f6d8fefd3355aa93373e2ff3d87c08532b1bfda3a40; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51863481608/attempts/1"
      receipt:
        run_id: 51863481608
        attempt: 1
        artifact_run_id: 51863481608
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 15a77a7cebe82ff3a844de44f424bfdde725f640
        artifact_sha256: 5d7dbb3f1f219f7f69cfe27712dc2d438e4fec04632161344c859b71ce663138
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 23.78 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 3eebdeea318d1a24e40b0f942d77996b64618ed1
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (28.04 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51883934862 attempt 1; verifier and all 12 archived evidence indices name Aoi 3eebdeea318d1a24e40b0f942d77996b64618ed1, tree b58dab7056dde6884302ceb6b9e7f6517adb5d10. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/job/160409757150; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/artifacts/17887171425; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/artifacts/17886996997. Both expire 2027-03-26T02:27:30Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191386 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest b4d2897ae544753ba9d70be32efbc90b16d1f2bd88fa10ce97871086a3a95502; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/attempts/1"
      receipt:
        run_id: 51883934862
        attempt: 1
        artifact_run_id: 51883934862
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 3eebdeea318d1a24e40b0f942d77996b64618ed1
        artifact_sha256: e2ad5cfb40ef7a12bc67c0600814fbb8ab7251273a07ca962c5060ee3dc76b04
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 28.04 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 3eebdeea318d1a24e40b0f942d77996b64618ed1
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (28.20 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51883934862 attempt 1; verifier and all 12 archived evidence indices name Aoi 3eebdeea318d1a24e40b0f942d77996b64618ed1, tree b58dab7056dde6884302ceb6b9e7f6517adb5d10. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/job/160409757192; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/artifacts/17886513861; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/artifacts/17887465202. Both expire 2027-03-26T02:27:30Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191409 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest 8b1a36aeef39e36fef52925741a03886d36ad1a903fac4a310b5fc562848df16; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51883934862/attempts/1"
      receipt:
        run_id: 51883934862
        attempt: 1
        artifact_run_id: 51883934862
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 3eebdeea318d1a24e40b0f942d77996b64618ed1
        artifact_sha256: 56971cdc9191f9961ce1a3eea2569b6ac9848f827ef71bf5e8bd96d4933e6a8a
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 28.20 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: ef44035737b97603dd1366128d9d87759d3ce5c3
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (23.26 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51892976619 attempt 1; verifier and all 12 archived evidence indices name Aoi ef44035737b97603dd1366128d9d87759d3ce5c3, tree ea3cb2314caf3a3400fadd18a54c60ba9e73a495. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/job/160438728084; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/artifacts/17890382537; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/artifacts/17890642392. Both expire 2027-03-26T03:52:16Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191381 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest 80f75b13432648e4f4b8037c1e8725fd8ec0d4e05bc52555f85a0a49f5e6d3df; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/attempts/1"
      receipt:
        run_id: 51892976619
        attempt: 1
        artifact_run_id: 51892976619
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: ef44035737b97603dd1366128d9d87759d3ce5c3
        artifact_sha256: 2bd44a89102b58c8ba778739a2e008024b6efd641a3ccd3d0ee83ea9bfdeb9a0
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 23.26 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: ef44035737b97603dd1366128d9d87759d3ce5c3
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (23.52 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51892976619 attempt 1; verifier and all 12 archived evidence indices name Aoi ef44035737b97603dd1366128d9d87759d3ce5c3, tree ea3cb2314caf3a3400fadd18a54c60ba9e73a495. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/job/160438728083; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/artifacts/17890960259; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/artifacts/17890461554. Both expire 2027-03-26T03:52:16Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. These are tested pins, not current provider main claims.","Independent archive read: original 191368 B and native JUnit ZIP SHA-256 and CRC agree with GitHub metadata; native JUnit digest 36f276ea4ff2cff27320464b25a8eaaf8140c046386c1505a7155c796da09507; embedded and native JUnit XML bytes equal. All 12 unique required JUnit cases have no failure/error/skip, all 92 indexed payload lengths and SHA-256 and four producer reference hashes match, no extra or missing indexed payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original proposition. Independent physics recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51892976619/attempts/1"
      receipt:
        run_id: 51892976619
        attempt: 1
        artifact_run_id: 51892976619
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: ef44035737b97603dd1366128d9d87759d3ce5c3
        artifact_sha256: 7ae6c096a06de4bbd1f273c30864e598e977ab931083d049033e09f0d3545c5f
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier checkout/tree, archive source identity and artifact metadata agree; provider checkout logs agree with archived pins."
          scope: pass,"Dedicated real offline C004 and required-case verification succeeded; 12 distinct archived indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 23.52 s in CI; archived JUnit has zero failures/errors/skips and 12 required cases."
          artifact_hash: pass,"Both original and native JUnit ZIP SHA-256 and CRC match; 92 indexed payload lengths/digests and four producer reference hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (27.02 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51906457774 attempt 1; verifier and all 12 archived evidence indices name Aoi cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b, tree 3bb2f4f8f9c60b5d3d9ffaf81f45b35d195ee2d0. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/job/160481720903; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/artifacts/17894554990; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/artifacts/17895492242. Both expire 2027-03-26T06:01:44Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191386 B; original and native JUnit ZIP SHA-256 and CRC verified; native JUnit digest 456507343d4e225751968ee61aa4deca893dd56b5e02ffa74d685c6d60a40fdc; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips, 12 unique required cases; 92 payload lengths and hashes and four distinct producer hashes match, no extra or missing payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/attempts/1"
      receipt:
        run_id: 51906457774
        attempt: 1
        artifact_run_id: 51906457774
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b
        artifact_sha256: 3bfb905cbb8136c196fcde1135d78bc20036c74959324fd60c1795736ce27004
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree, archived identity and checkout pins agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 27.02 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (23.42 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact-main push run 51906457774 attempt 1; verifier and all 12 archived evidence indices name Aoi cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b, tree 3bb2f4f8f9c60b5d3d9ffaf81f45b35d195ee2d0. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/job/160481720938; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/artifacts/17896395134; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/artifacts/17896185987. Both expire 2027-03-26T06:01:44Z (GitHub metadata).","Checkout log and archived indices agree on SSIS e71fc7506631bf181becf34860696d68b15474ed; FFSS ca28ee39e8a4266358d288bee63e90f4aab74b60; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191373 B; original and native JUnit ZIP SHA-256 and CRC verified; native JUnit digest bf23015de240668ee25fe9fbedc9be23e0dfe219ce960c4784886d54a8e2a372; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips, 12 unique required cases; 92 payload lengths and hashes and four distinct producer hashes match, no extra or missing payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51906457774/attempts/1"
      receipt:
        run_id: 51906457774
        attempt: 1
        artifact_run_id: 51906457774
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: cfb18ff72712d7cd1a7d5722fd6328eb93c96d0b
        artifact_sha256: 0e7f6751c69fb579af1f4a93a495e6bd0ecd2716817ca22289d4e61ca6d81509
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree, archived identity and checkout pins agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 23.42 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 709fb73b318be248f5f4e16a23269597f296642a
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (28.24 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact queried main push run 51930715117 attempt 1; verifier and all 12 archived evidence indices identify Aoi 709fb73b318be248f5f4e16a23269597f296642a, tree 771ca34d029a9f63c9e7bb9e6b5b04e6b0a7786f. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/job/160558944287; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/artifacts/17904998148; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/artifacts/17905885502. Both expire 2027-03-26T09:51:25Z (GitHub metadata).","Archived external identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191467 B; both ZIP digests match GitHub metadata and CI upload logs; CRC passes; native JUnit digest fccb483d48385b7ccc91ce8ffb9cf03f30327b752d9b22ae699c0afa5afe6013; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips; 12 unique required cases match after removing the JUnit tests. module prefix; 92 indexed payload lengths and hashes and four distinct producer hashes match; no extra payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/attempts/1"
      receipt:
        run_id: 51930715117
        attempt: 1
        artifact_run_id: 51930715117
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 709fb73b318be248f5f4e16a23269597f296642a
        artifact_sha256: 4b1772762e8ce7c56ef78d137407ad32da1f1ccf0b892f2ac4857066e3292cc7
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 28.24 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 709fb73b318be248f5f4e16a23269597f296642a
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (20.54 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact queried main push run 51930715117 attempt 1; verifier and all 12 archived evidence indices identify Aoi 709fb73b318be248f5f4e16a23269597f296642a, tree 771ca34d029a9f63c9e7bb9e6b5b04e6b0a7786f. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/job/160558944146; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/artifacts/17904369524; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/artifacts/17905102104. Both expire 2027-03-26T09:51:25Z (GitHub metadata).","Archived external identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191410 B; both ZIP digests match GitHub metadata and CI upload logs; CRC passes; native JUnit digest e1fc3e5cbb99e6e95bf04adb593c9d2418d41b0e4c0fddf36196c4488325b57f; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips; 12 unique required cases match after removing the JUnit tests. module prefix; 92 indexed payload lengths and hashes and four distinct producer hashes match; no extra payloads. All 12 indices agree on source identity and run/attempt.","Archived proposition true, replay bytes equal original, mixed verdict null with reason different_run, restored-verdict bytes equal original. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51930715117/attempts/1"
      receipt:
        run_id: 51930715117
        attempt: 1
        artifact_run_id: 51930715117
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 709fb73b318be248f5f4e16a23269597f296642a
        artifact_sha256: 91d174f0353f0f0a76c65c8f53fc024f0bcda2da15117bedb65787d2d8e758d4
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match required JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 20.54 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte; verdict true."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 6367ab080998ad4859c620e84c811ba43a4b70a8
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "41 passed, 102 subtests passed (25.53 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact queried main push run 51948770953 attempt 1; verifier and all 12 archived evidence indices identify Aoi 6367ab080998ad4859c620e84c811ba43a4b70a8, tree da80778a192cef3e7be04e1be9fad7d1c1badf88. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/job/160615904746; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/artifacts/17912675874; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/artifacts/17911479514. Both expire 2027-03-26T12:37:32Z (GitHub metadata).","Archived external identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191471 B; both ZIP digests match GitHub metadata and CI upload logs; CRC passes; native JUnit digest 47a15a18b762194210f93f2cf7180483c9724e98df7824c771e132621eda6b73; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips; 12 unique required indices match passing JUnit cases after removing the tests. prefix; 92 indexed payload lengths and hashes and four distinct producer hashes match; no extra payloads. All 12 indices agree on source identity and run/attempt.","Archived replay bytes equal proposition, mixed verdict null with reason different_run, restored-verdict bytes equal proposition. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/attempts/1"
      receipt:
        run_id: 51948770953
        attempt: 1
        artifact_run_id: 51948770953
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 6367ab080998ad4859c620e84c811ba43a4b70a8
        artifact_sha256: 72c12a7a04190da6e800f06da4711dc4673173877dc94ff731ee77b49e397920
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match passing JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 25.53 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: 6367ab080998ad4859c620e84c811ba43a4b70a8
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "41 passed, 102 subtests passed (27.63 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-26 JST. Exact queried main push run 51948770953 attempt 1; verifier and all 12 archived evidence indices identify Aoi 6367ab080998ad4859c620e84c811ba43a4b70a8, tree da80778a192cef3e7be04e1be9fad7d1c1badf88. No claim for later revisions.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/job/160615904732; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/artifacts/17912875816; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/artifacts/17912008201. Both expire 2027-03-26T12:37:32Z (GitHub metadata).","Archived external identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191428 B; both ZIP digests match GitHub metadata and CI upload logs; CRC passes; native JUnit digest ca62005b2b119c6c659b1af18cf2c228bfcced7ec5168cde490152ab56264c52; embedded/native XML bytes equal. 41 testcase elements, 143 suite tests including subtests, zero failures/errors/skips; 12 unique required indices match passing JUnit cases after removing the tests. prefix; 92 indexed payload lengths and hashes and four distinct producer hashes match; no extra payloads. All 12 indices agree on source identity and run/attempt.","Archived replay bytes equal proposition, mixed verdict null with reason different_run, restored-verdict bytes equal proposition. Independent numerical recalculation, actual packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51948770953/attempts/1"
      receipt:
        run_id: 51948770953
        attempt: 1
        artifact_run_id: 51948770953
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 6367ab080998ad4859c620e84c811ba43a4b70a8
        artifact_sha256: 40f92b1974982c26faf9ddeaec13ce7afda8e943222178a6281b59e918565fde
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match passing JUnit cases."
          regression: pass,"41 passed and 102 subtests passed in 27.63 s in CI; archived JUnit has zero failures/errors/skips."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload lengths/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference producer test passed; no independent numerical recomputation in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt tests passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: a33643b5f1727be6bdfcb09bd6c3d980e8e9c07d
      command: Follow-main candidate pytest / verify-c004
      result: "3174 passed, 897 subtests passed, 47 skipped (118.12 s, CI log); 12 required C004 cases independently matched to passing JUnit; published candidate equals observed main."
      facts[5]: "Observed 2026-12-27 JST. Scheduled run 51974741141 started at Aoi 98ce43a181c5ea5739b567f1a6553092219c82d7; follow-main audit records one published_exact check, no retries, pushed true, and matching final, checked and JUnit commit a33643b5f1727be6bdfcb09bd6c3d980e8e9c07d, tree 45e57bacb60d7716c4438e9d44105611f2cebd7f. This is not a direct push run.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/51974741141/job/160697521020; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/51974741141/artifacts/17922228360 (214803 B, expiry 2027-01-09T16:28:32Z); JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/51974741141/artifacts/17922203568 (71026 B, expiry 2027-01-09T16:28:30Z).","Archived external identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. External checkout repository is null and remote_reason no_remote. No claim for current provider heads.","Both ZIP SHA-256 and CRC independently checked; JUnit SHA-256 d0b98db37333f87fbafaeebbae66a75dd5769e532e98fcee96bc1f30e06907e0. JUnit suite tests 4118 including subtests, 47 skipped, zero failures/errors. 12 distinct evidence indices match passing JUnit testcases; 92 indexed payload sizes/digests and one distinct producer hash match, no unindexed attempt files. All indices agree on source identity, run and attempt.","Archived replay bytes equal proposition, mixed verdict null with reason different_run, restored-verdict bytes equal proposition. Independent numerical recomputation, packet decoding, full browser frame replay, failed C004 attempt, matched four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/51974741141/attempts/1"
      receipt:
        run_id: 51974741141
        attempt: 1
        artifact_run_id: 51974741141
        artifact_attempt: 1
        scope: Follow-main candidate pytest / verify-c004
        artifact_scope: null
        artifact_source_sha: a33643b5f1727be6bdfcb09bd6c3d980e8e9c07d
        artifact_sha256: aa7ca92795d7b83a96446d237a6461fa8eb8f35300a25575bb4690f0b3cceef1
        checks[12:]{status,detail}:
          source_sha: pass,"Candidate verifier, archived final/check/JUnit commit and observed main SHA agree; tree agrees in audit and indices."
          scope: pass,"Follow-main gate and C004 verifier succeeded; 12 distinct indices match passing JUnit testcases."
          regression: pass,"CI log: 3174 passed, 897 subtests passed, 47 skipped, 6 warnings in 118.12 s; JUnit zero failures/errors; all 12 indexed cases passed."
          artifact_hash: pass,"Both original and JUnit ZIP digests and CRC verified; 92 payload sizes/digests and one distinct producer hash match."
          analysis: unknown,"Independent numerical recomputation not executed."
          negative: pass,"Archived bad PDB/forcefield case passed; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 indices agree on source identity, run and attempt."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"This run succeeded; failed C004 attempt and mixed retry retention not observed."
    - sha: ec786597555f504413bfde69a14924f19de6188d
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, 1 optional skip (20.32 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-27 JST. Exact queried main push run 52035862223 attempt 1; verifier and all 12 archived evidence indices identify Aoi ec786597555f504413bfde69a14924f19de6188d, tree 778d639abd26e3668f38122c619d6cad07eb21e0. No claim for later revision a7a2f245.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/job/160893114029; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/artifacts/17946098865; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/artifacts/17945514937. Both expire 2027-03-27T01:07:30Z (GitHub metadata).","Actual checkout logs (Python 3.12 lane): SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191624 B; original and native JUnit ZIP SHA-256 match GitHub metadata and upload logs; CRC passes; native JUnit digest d175c9f2eed34a50c9f1592c5ce4cf0f9824925f8b9b146970c23122f99b1c33; embedded/native XML bytes equal. 43 testcase elements, 145 suite tests including 102 subtests, 1 optional Matsynth skip, zero failures/errors; all 12 required indices match passing JUnit cases. 92 indexed payload lengths and hashes and four distinct producer hashes match; no unindexed files. All 12 indices agree on source identity and run/attempt.","Archived replay bytes equal proposition; mixed verdict null with reason different_run; restored-verdict bytes equal proposition. Independent numerical recalculation, packet decoding, full browser frame replay, failed C004 attempt, four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/attempts/1"
      receipt:
        run_id: 52035862223
        attempt: 1
        artifact_run_id: 52035862223
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: ec786597555f504413bfde69a14924f19de6188d
        artifact_sha256: 665a8028ff809e8db284974f0d4a6bb3d4f28a8031a76ac7be0bb05fb0df9c81
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, 1 optional Matsynth skip in 20.32 s in CI; archived JUnit has zero failures/errors; all 12 required cases passed."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload sizes/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference case passed; independent numerical recomputation not executed in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt cases passed; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"This run succeeded; actual failed C004 attempt and mixed retry retention not observed."
    - sha: ec786597555f504413bfde69a14924f19de6188d
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, 1 optional skip (29.20 s, CI log); 12 required cases verified; original and native JUnit archives independently checked."
      facts[5]: "Observed 2026-12-27 JST. Exact queried main push run 52035862223 attempt 1; verifier and all 12 archived evidence indices identify Aoi ec786597555f504413bfde69a14924f19de6188d, tree 778d639abd26e3668f38122c619d6cad07eb21e0. No claim for later revision a7a2f245.","Job: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/job/160893114087; original ZIP: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/artifacts/17946585671; native JUnit: https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/artifacts/17946072084. Both expire 2027-03-27T01:07:30Z (GitHub metadata).","Actual checkout logs (Python 3.15 lane): SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not current provider main claims.","Independent archive read: original 191604 B; original and native JUnit ZIP SHA-256 match GitHub metadata and upload logs; CRC passes; native JUnit digest 0591d9561d04eeceeab00c4042c92ba0d4fcbfcb7c4d392867c9e8ffcfe93cd3; embedded/native XML bytes equal. 43 testcase elements, 145 suite tests including 102 subtests, 1 optional Matsynth skip, zero failures/errors; all 12 required indices match passing JUnit cases. 92 indexed payload lengths and hashes and four distinct producer hashes match; no unindexed files. All 12 indices agree on source identity and run/attempt.","Archived replay bytes equal proposition; mixed verdict null with reason different_run; restored-verdict bytes equal proposition. Independent numerical recalculation, packet decoding, full browser frame replay, failed C004 attempt, four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52035862223/attempts/1"
      receipt:
        run_id: 52035862223
        attempt: 1
        artifact_run_id: 52035862223
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: ec786597555f504413bfde69a14924f19de6188d
        artifact_sha256: 8f7de05731d79f84c8f8c292a31bf6a52cf01f750d7ebd444a43cdbd6802a957
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and archived source identity agree."
          scope: pass,"Dedicated real offline C004 and verifier succeeded; 12 distinct indices match passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, 1 optional Matsynth skip in 29.20 s in CI; archived JUnit has zero failures/errors; all 12 required cases passed."
          artifact_hash: pass,"Original and native JUnit ZIP SHA-256 and CRC verified; 92 indexed payload sizes/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: unknown,"Named independent-reference case passed; independent numerical recomputation not executed in this audit."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt cases passed; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; packet decoding not independently executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run and attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"This run succeeded; actual failed C004 attempt and mixed retry retention not observed."
    - sha: 0015a8f1eab1df9d4c1f57c973844517ebccc931
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, 1 optional skip (22.425 s, JUnit); 12 required cases verified; archive and isolated-pair all 81 frames independently checked."
      facts[5]: "Observed 2026-12-27 JST. Exact merged push SHA 0015a8f1eab1df9d4c1f57c973844517ebccc931, tree a59e7f162b39edcb9164b4bcb903bd7204e0b20d, original archived run 52048030772 attempt 1 (not later main d87f9154). Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/job/160936869904.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/artifacts/17950969002 (191552 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/artifacts/17950897914 (SHA-256 3e7ec5b14f9873fa03fbc43b9a3b7bf3378fdf2509e9bb463e929dd1e2647b5e); metadata expiry 2027-03-27T03:03:04Z. Both archive SHA-256 values match metadata and upload logs; CRC and embedded/native XML equality verified. 43 testcase elements, 145 suite tests including subtests, one optional Matsynth skip, no errors/failures. All 12 required indices match unique passing JUnit cases, 92 payload lengths/digests and four distinct producer hashes match, no extra payloads.","Archived source identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not latest provider main claims.","Independent stdlib recomputation limited to the isolated pair fixture: exact Aoi PDB raw SHA-256 16a2c24adee8f029468d0853519f4c1ed67af5fa735566ba0b0d4c0c7533b875 and canonical forcefield SHA-256 4e0aef7d14b6854d9565212e0450ddfbd66616c335536faaf274b0f71bc02b1c match saved report. The raw fixture Git blobs also match. Coulomb constant 138.935458 from pinned SSIS vacuum_model.py; charges +/-0.05 e, sigma 0.3 nm, epsilon 0.2 kJ/mol. Evaluated closed-form Coulomb + 12-6 LJ energy and radial gradient independently for all 81 saved frames with angstrom to nm conversion. Max energy error 4.440892098500626e-16 kJ/mol (tolerance 1e-9); max gradient error 2.6201263381153694e-14 kJ/mol/nm (tolerance 1e-8); energy nonincreasing. Bisection on [0.3,1.0] nm gives minimum 0.32081400906170854 nm, -1.259921283680622 kJ/mol; final distance error 2.8959170117470734e-8 nm, energy error 1.270095140171179e-13 kJ/mol. Other fixtures and models not independently recalculated.","Archived replay and restored-verdict bytes equal proposition; mixed verdict null, reason different_run. Actual independent packet decoding, full browser frame replay, actual failed C004 attempt, four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/attempts/1"
      receipt:
        run_id: 52048030772
        attempt: 1
        artifact_run_id: 52048030772
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 0015a8f1eab1df9d4c1f57c973844517ebccc931
        artifact_sha256: ee9441bda1ded0e5d6a61d04e77f6120fa9482461a830f308adbc457413bced9
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and all 12 archived source identities agree."
          scope: pass,"Dedicated real C004 and verifier succeeded; 12 distinct indices match unique passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, 1 optional Matsynth skip; JUnit duration 22.425 s, zero failures/errors; all 12 required cases passed."
          artifact_hash: pass,"Original/native JUnit ZIP digests and CRC verified; 92 indexed payload sizes/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: pass,"Scoped isolated pair only: matching PDB and canonical forcefield hashes; independently recalculated all 81 saved frames and minimum; energy and gradient errors within existing tolerances. Other fixtures not independently recalculated."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt cases passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; independent packet decoding not executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 indices agree on run/attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not independently observed."
    - sha: 0015a8f1eab1df9d4c1f57c973844517ebccc931
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, 1 optional skip (27.720 s, JUnit); 12 required cases verified; archive and isolated-pair all 81 frames independently checked."
      facts[5]: "Observed 2026-12-27 JST. Exact merged push SHA 0015a8f1eab1df9d4c1f57c973844517ebccc931, tree a59e7f162b39edcb9164b4bcb903bd7204e0b20d, original archived run 52048030772 attempt 1 (not later main d87f9154). Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/job/160936869464.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/artifacts/17951606123 (191573 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/artifacts/17951157996 (SHA-256 1907a7edfb502430df40bee7b2da043d186d662ac98ff7036a049536dd1d681a); metadata expiry 2027-03-27T03:03:04Z. Both archive SHA-256 values match metadata and upload logs; CRC and embedded/native XML equality verified. 43 testcase elements, 145 suite tests including subtests, one optional Matsynth skip, no errors/failures. All 12 required indices match unique passing JUnit cases, 92 payload lengths/digests and four distinct producer hashes match, no extra payloads.","Archived source identities: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Tested pins, not latest provider main claims.","Independent stdlib recomputation limited to the isolated pair fixture: exact Aoi PDB raw SHA-256 16a2c24adee8f029468d0853519f4c1ed67af5fa735566ba0b0d4c0c7533b875 and canonical forcefield SHA-256 4e0aef7d14b6854d9565212e0450ddfbd66616c335536faaf274b0f71bc02b1c match saved report. The raw fixture Git blobs also match. Coulomb constant 138.935458 from pinned SSIS vacuum_model.py; charges +/-0.05 e, sigma 0.3 nm, epsilon 0.2 kJ/mol. Evaluated closed-form Coulomb + 12-6 LJ energy and radial gradient independently for all 81 saved frames with angstrom to nm conversion. Max energy error 4.440892098500626e-16 kJ/mol (tolerance 1e-9); max gradient error 2.6201263381153694e-14 kJ/mol/nm (tolerance 1e-8); energy nonincreasing. Bisection on [0.3,1.0] nm gives minimum 0.32081400906170854 nm, -1.259921283680622 kJ/mol; final distance error 2.8959170117470734e-8 nm, energy error 1.270095140171179e-13 kJ/mol. Other fixtures and models not independently recalculated.","Archived replay and restored-verdict bytes equal proposition; mixed verdict null, reason different_run. Actual independent packet decoding, full browser frame replay, actual failed C004 attempt, four-condition performance, aggregate RSS and estimated J not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52048030772/attempts/1"
      receipt:
        run_id: 52048030772
        attempt: 1
        artifact_run_id: 52048030772
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 0015a8f1eab1df9d4c1f57c973844517ebccc931
        artifact_sha256: 09edb1e46182295a4e9402cbee254ab3335ef295fdd7de4613897136cc518e79
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA, verifier tree and all 12 archived source identities agree."
          scope: pass,"Dedicated real C004 and verifier succeeded; 12 distinct indices match unique passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, 1 optional Matsynth skip; JUnit duration 27.720 s, zero failures/errors; all 12 required cases passed."
          artifact_hash: pass,"Original/native JUnit ZIP digests and CRC verified; 92 indexed payload sizes/digests and four distinct producer hashes match; embedded/native XML equal."
          analysis: pass,"Scoped isolated pair only: matching PDB and canonical forcefield hashes; independently recalculated all 81 saved frames and minimum; energy and gradient errors within existing tolerances. Other fixtures not independently recalculated."
          negative: pass,"Named bad PDB/forcefield and tampered-receipt cases passed in archived JUnit; not universal malformed-input coverage."
          compression: unknown,"Archived restored-verdict equals proposition bytes; independent packet decoding not executed."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 indices agree on run/attempt and source identity."
          c004_same: pass,"Archived replay.json equals proposition.json byte-for-byte."
          c004_other: pass,"Archived mixed.json reports null verdict and reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not independently observed."
    - sha: a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (22.691 s JUnit); 12 required indexed cases passed; original archives independently verified; zlib transport sizes independently reproduced."
      facts[5]: "Observed 2026-12-27 JST. Queried exact main push SHA a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9; archived scope tree 1dc5c58d31283285cb1a36b419877e4428d4d607; run 52064553314 attempt 1 recorded in archive indices and artifact names; job https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/job/160985147464.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/artifacts/17957793255 (191565 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/artifacts/17958325534 (SHA-256 b6ab3a6835a157c86a5ef8f064bff26bf69329849b88df0adf2b7d36dbc688c2); expiry 2027-03-27T05:45:17Z. Both independently hashed against registered digest and upload logs; CRC and embedded/native JUnit bytes agree. 43 testcase elements, 145 suite tests, 42 passed, 102 subtests passed, one optional Matsynth skip, zero failures/errors; 12 unique indexed cases passed; 92 indexed payload lengths/digests and four producer digests match; no extra ZIP entries.","Archived checkout pins: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Job checkout logs agree on abbreviated SHA; not latest provider main.","Independently measured archived UTF-8 bytes: evidence 6440 -> 3499 B; relax 3676 -> 3456 B; proposition 735 B retained without packet (no_saving). Python stdlib zlib default reproduces saved measurements: evidence 916 -> 1053 B; relax 1303 -> 1450 B. Both packets enlarge zlib transport; require_zlib_saving=false. Original source SHA-256 matches measurements. 2026-12-27 independent replay on Python 3.13.5 using manually extracted unchanged decoder definitions from the fixed TalkCompress source (json_packet.py blob 69f87ffb888fe12a74f77b34f6b55456f5b4d103; json_lexicon.py blob 7c78b28206fe63dc982b05503fe5c1ce6e4bef1c; snapshot_delta.py blob eefcc3f491b2151147f33abb03e9ef29677b1bf1). Both packets restored their original bytes exactly (2/2); 20/20 mutated packets rejected (digest, size, bool size, bad reference, malformed marker, duplicate entry, schema, duplicate field, truncation, invalid UTF-8). Archive SHA-256 and CRC rechecked. Saved restored-verdict equals proposition; no fresh proposition execution. Full provider checkout/import and source extraction hash verification not performed; compression remains unknown for full provider integration.","Archived replay and restored-verdict match proposition bytes; mixed verdict and observation null, reason different_run. Current run independent physical recalculation, full provider checkout/API replay, all-frame browser replay, actual failed C004 attempt and four-condition performance not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/attempts/1"
      receipt:
        run_id: 52064553314
        attempt: 1
        artifact_run_id: 52064553314
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9
        artifact_sha256: 67c931ce48981eb02a9f623f7f77edfd3a726228cf39bbf14a6becea8b74a2c2
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA agrees with all 12 archived source identities; checkout logs agree with archived provider pins. Archived root tree recorded; independent Git tree retrieval not performed."
          scope: pass,"Dedicated real C004 and required-case verifier steps succeeded; 12 distinct indices match unique passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, one optional skip, 22.691 s JUnit, zero failures/errors."
          artifact_hash: pass,"Both ZIP digests and CRC agree; 92 payload sizes/digests and four producer digests match; embedded and native JUnit equal; no extra entries."
          analysis: unknown,"Independent physical calculation not repeated for this run; prior fixed-run evidence retained separately."
          negative: pass,"Named bad PDB/forcefield and tampered receipt cases passed; not exhaustive malformed-input coverage."
          compression: unknown,"Independently measured archived UTF-8 bytes: evidence 6440 -> 3499 B; relax 3676 -> 3456 B; proposition 735 B retained without packet (no_saving). Python stdlib zlib default reproduces saved measurements: evidence 916 -> 1053 B; relax 1303 -> 1450 B. Both packets enlarge zlib transport; require_zlib_saving=false. Original source SHA-256 matches measurements. 2026-12-27 independent replay on Python 3.13.5 using manually extracted unchanged decoder definitions from the fixed TalkCompress source (json_packet.py blob 69f87ffb888fe12a74f77b34f6b55456f5b4d103; json_lexicon.py blob 7c78b28206fe63dc982b05503fe5c1ce6e4bef1c; snapshot_delta.py blob eefcc3f491b2151147f33abb03e9ef29677b1bf1). Both packets restored their original bytes exactly (2/2); 20/20 mutated packets rejected (digest, size, bool size, bad reference, malformed marker, duplicate entry, schema, duplicate field, truncation, invalid UTF-8). Archive SHA-256 and CRC rechecked. Saved restored-verdict equals proposition; no fresh proposition execution. Full provider checkout/import and source extraction hash verification not performed; compression remains unknown for full provider integration."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run, attempt and source identity."
          c004_same: pass,"Archived replay equals proposition byte-for-byte."
          c004_other: pass,"Archived mixed verdict and observation null with reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (27.703 s JUnit); 12 required indexed cases passed; original archives independently verified; zlib transport sizes independently reproduced."
      facts[5]: "Observed 2026-12-27 JST. Queried exact main push SHA a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9; archived scope tree 1dc5c58d31283285cb1a36b419877e4428d4d607; run 52064553314 attempt 1 recorded in archive indices and artifact names; job https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/job/160985147416.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/artifacts/17956864704 (191584 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/artifacts/17957173781 (SHA-256 e14a0c5bbaa5238e88fe3e9a67e5774ffb99e63cb7b102ca7a27aa26622d6733); expiry 2027-03-27T05:45:17Z. Both independently hashed against registered digest and upload logs; CRC and embedded/native JUnit bytes agree. 43 testcase elements, 145 suite tests, 42 passed, 102 subtests passed, one optional Matsynth skip, zero failures/errors; 12 unique indexed cases passed; 92 indexed payload lengths/digests and four producer digests match; no extra ZIP entries.","Archived checkout pins: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Job checkout logs agree on abbreviated SHA; not latest provider main.","Independently measured archived UTF-8 bytes: evidence 6440 -> 3499 B; relax 3676 -> 3456 B; proposition 735 B retained without packet (no_saving). Python stdlib zlib default reproduces saved measurements: evidence 915 -> 1051 B; relax 1302 -> 1449 B. Both packets enlarge zlib transport; require_zlib_saving=false. Original source SHA-256 matches measurements. 2026-12-27 independent replay on Python 3.13.5 using manually extracted unchanged decoder definitions from the fixed TalkCompress source (json_packet.py blob 69f87ffb888fe12a74f77b34f6b55456f5b4d103; json_lexicon.py blob 7c78b28206fe63dc982b05503fe5c1ce6e4bef1c; snapshot_delta.py blob eefcc3f491b2151147f33abb03e9ef29677b1bf1). Both packets restored their original bytes exactly (2/2); 20/20 mutated packets rejected (digest, size, bool size, bad reference, malformed marker, duplicate entry, schema, duplicate field, truncation, invalid UTF-8). Archive SHA-256 and CRC rechecked. Saved restored-verdict equals proposition; no fresh proposition execution. Full provider checkout/import and source extraction hash verification not performed; compression remains unknown for full provider integration.","Archived replay and restored-verdict match proposition bytes; mixed verdict and observation null, reason different_run. Current run independent physical recalculation, full provider checkout/API replay, all-frame browser replay, actual failed C004 attempt and four-condition performance not observed."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52064553314/attempts/1"
      receipt:
        run_id: 52064553314
        attempt: 1
        artifact_run_id: 52064553314
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: a7c31cd1e9c00da82e3c4ded9443b6ef935f0df9
        artifact_sha256: 115191d84ad3fbf0c314e5d9567d40cb334bedd7ee7270586e32c368c1526555
        checks[12:]{status,detail}:
          source_sha: pass,"Exact queried push SHA agrees with all 12 archived source identities; checkout logs agree with archived provider pins. Archived root tree recorded; independent Git tree retrieval not performed."
          scope: pass,"Dedicated real C004 and required-case verifier steps succeeded; 12 distinct indices match unique passing JUnit cases."
          regression: pass,"42 passed, 102 subtests passed, one optional skip, 27.703 s JUnit, zero failures/errors."
          artifact_hash: pass,"Both ZIP digests and CRC agree; 92 payload sizes/digests and four producer digests match; embedded and native JUnit equal; no extra entries."
          analysis: unknown,"Independent physical calculation not repeated for this run; prior fixed-run evidence retained separately."
          negative: pass,"Named bad PDB/forcefield and tampered receipt cases passed; not exhaustive malformed-input coverage."
          compression: unknown,"Independently measured archived UTF-8 bytes: evidence 6440 -> 3499 B; relax 3676 -> 3456 B; proposition 735 B retained without packet (no_saving). Python stdlib zlib default reproduces saved measurements: evidence 915 -> 1051 B; relax 1302 -> 1449 B. Both packets enlarge zlib transport; require_zlib_saving=false. Original source SHA-256 matches measurements. 2026-12-27 independent replay on Python 3.13.5 using manually extracted unchanged decoder definitions from the fixed TalkCompress source (json_packet.py blob 69f87ffb888fe12a74f77b34f6b55456f5b4d103; json_lexicon.py blob 7c78b28206fe63dc982b05503fe5c1ce6e4bef1c; snapshot_delta.py blob eefcc3f491b2151147f33abb03e9ef29677b1bf1). Both packets restored their original bytes exactly (2/2); 20/20 mutated packets rejected (digest, size, bool size, bad reference, malformed marker, duplicate entry, schema, duplicate field, truncation, invalid UTF-8). Archive SHA-256 and CRC rechecked. Saved restored-verdict equals proposition; no fresh proposition execution. Full provider checkout/import and source extraction hash verification not performed; compression remains unknown for full provider integration."
          frames: unknown,"Full DRAW/BTK/ASCII physical-frame replay not independently observed."
          run_relation: pass,"All 12 archived indices agree on run, attempt and source identity."
          c004_same: pass,"Archived replay equals proposition byte-for-byte."
          c004_other: pass,"Archived mixed verdict and observation null with reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and mixed retry retention not observed."
    - sha: adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (20.756 s JUnit); 12 required indexed cases passed; original and native JUnit ZIP independently verified."
      facts[4]: "Observed 2026-12-27 JST. Exact merged push SHA adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0; verifier and all 12 archived indices agree on Aoi root tree 9a6d7943da0efb646e9c9bd3d3b0dfd4f041adea. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/job/161070126427; run 52091149467 attempt 1 from archived indices, producer records and artifact name.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/artifacts/17968727336 (191542 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/artifacts/17968043551 (SHA-256 b7a13248ec61820d2227509d0e63c455c2588bbfafaf662b0411d5c2e8bfa4da); expiry 2027-03-27T09:55:12Z. Both ZIP digests agree with registered metadata and upload logs, CRC valid, embedded and native XML identical. 43 testcase elements, suite tests 145, 42 passed, 102 subtests passed, 1 optional Matsynth skip, zero failures/errors. All 12 distinct indexed cases have a passing JUnit entry. All 92 payload sizes and SHA-256 values match, 12 producer references to four distinct files match their hashes; no missing or extra ZIP entries.","Archived checkout pins and job checkout logs agree: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Fixed tested pins, not latest provider main.","Archived same-run replay and restored-verdict bytes equal their original propositions. Mixed report verdict and observation null, reason different_run. Independent physics calculation, full provider decoding, browser replay, actual failed C004 attempt and four-condition performance not performed for this run."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/attempts/1"
      receipt:
        run_id: 52091149467
        attempt: 1
        artifact_run_id: 52091149467
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0
        artifact_sha256: 36ef07497511303add227ecc99c7872cf5d98206f61db333d6303be82588bf63
        checks[12:]{status,detail}:
          source_sha: pass,"Exact push SHA, verifier tree, archived identities and producer event SHAs agree. Independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 execution and verifier succeeded; 12 indexed cases match passing JUnit entries."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 20.756 s; zero errors/failures."
          artifact_hash: pass,"Both ZIP hashes and CRC match; 92 payload lengths/digests and four distinct producer file hashes agree; native/embedded XML equal; no extra entries."
          analysis: unknown,"Independent physical recalculation not repeated for this run."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Archived restored verdict matches original; no independent packet decoding of this run."
          frames: unknown,"Full physical-frame browser replay not independently observed."
          run_relation: pass,"All 12 archived indices and producer identities agree on run and attempt."
          c004_same: pass,"Archived replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null; reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (28.890 s JUnit); 12 required indexed cases passed; original and native JUnit ZIP independently verified."
      facts[4]: "Observed 2026-12-27 JST. Exact merged push SHA adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0; verifier and all 12 archived indices agree on Aoi root tree 9a6d7943da0efb646e9c9bd3d3b0dfd4f041adea. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/job/161070126442; run 52091149467 attempt 1 from archived indices, producer records and artifact name.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/artifacts/17968264953 (191591 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/artifacts/17968762271 (SHA-256 eeab33a07259e302fa01a3f2393229468faffa7147014c6f89d3cadc787315c6); expiry 2027-03-27T09:55:12Z. Both ZIP digests agree with registered metadata and upload logs, CRC valid, embedded and native XML identical. 43 testcase elements, suite tests 145, 42 passed, 102 subtests passed, 1 optional Matsynth skip, zero failures/errors. All 12 distinct indexed cases have a passing JUnit entry. All 92 payload sizes and SHA-256 values match, 12 producer references to four distinct files match their hashes; no missing or extra ZIP entries.","Archived checkout pins and job checkout logs agree: SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634. Fixed tested pins, not latest provider main.","Archived same-run replay and restored-verdict bytes equal their original propositions. Mixed report verdict and observation null, reason different_run. Independent physics calculation, full provider decoding, browser replay, actual failed C004 attempt and four-condition performance not performed for this run."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52091149467/attempts/1"
      receipt:
        run_id: 52091149467
        attempt: 1
        artifact_run_id: 52091149467
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: adc56b82b9857d6a06ca7da7eec6e3ef831a6ae0
        artifact_sha256: c19524f9d7ec234012125054925f5c08e0d9192f7249552a734c459f739e49f5
        checks[12:]{status,detail}:
          source_sha: pass,"Exact push SHA, verifier tree, archived identities and producer event SHAs agree. Independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 execution and verifier succeeded; 12 indexed cases match passing JUnit entries."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 28.890 s; zero errors/failures."
          artifact_hash: pass,"Both ZIP hashes and CRC match; 92 payload lengths/digests and four distinct producer file hashes agree; native/embedded XML equal; no extra entries."
          analysis: unknown,"Independent physical recalculation not repeated for this run."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Archived restored verdict matches original; no independent packet decoding of this run."
          frames: unknown,"Full physical-frame browser replay not independently observed."
          run_relation: pass,"All 12 archived indices and producer identities agree on run and attempt."
          c004_same: pass,"Archived replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null; reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 1565e02a2398c2f8cc606b985255683cbe6764e6
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (28.321 s JUnit); 12 required indexed cases passed; independent ZIP verification and 33 coupled-mode sample analytical comparisons passed."
      facts[4]: "Observed 2026-12-27 JST; exact tested merge SHA 1565e02a2398c2f8cc606b985255683cbe6764e6, not current Aoi main c02293a0. Run 52109463298 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/job/161128935891; all 12 index root trees equal c3113597cdf3edae0506233cb6d382810625363b.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/artifacts/17975593876 (191559 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/artifacts/17976780172 (SHA-256 2f9f671bbaf3d293ad61927e126e2d827729b801bc8f5363760d822c9b9ed168); expiry 2027-03-27T12:36:06Z. Independent ZIP SHA-256 and CRC matched, embedded and native XML identical; 12 indexed cases matched passing JUnit elements, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout log pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib closed-form calculation on all 33 saved coupled-mode samples, t=0..4 s, step 0.125 s, using fixed SSIS coupled_modes_reference.py defaults m=1 kg, wall k=16 N/m, coupling k=1 N/m, asymmetric recorded initial conditions. Maximum x1/x2 errors 2.412159e-6/1.571773e-6 m, v1/v2 errors 1.146303e-5/6.445170e-6 m/s, energy error 2.915364e-6 J, all within existing limits 5e-6 m, 2e-5 m/s, 5e-6 J. Other models not independently recalculated for this run; no full provider decode, browser replay, or new performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/attempts/1"
      receipt:
        run_id: 52109463298
        attempt: 1
        artifact_run_id: 52109463298
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 1565e02a2398c2f8cc606b985255683cbe6764e6
        artifact_sha256: 45d91a5a08f26c84965c2cc5fde1f264be0608591cdead64e86cbe907340e6bd
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, verifier tree, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 28.321 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Independent closed-form verification of 33 coupled-mode samples passed all existing position, velocity, energy and time limits; full-model independent analysis remains unverified."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Saved restored verdict equals proposition; independent packet decode of this run not performed."
          frames: unknown,"Both saved GIF hashes agree; actual full-frame replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 1565e02a2398c2f8cc606b985255683cbe6764e6
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (18.687 s JUnit); 12 required indexed cases passed; independent ZIP verification and 33 coupled-mode sample analytical comparisons passed."
      facts[4]: "Observed 2026-12-27 JST; exact tested merge SHA 1565e02a2398c2f8cc606b985255683cbe6764e6, not current Aoi main c02293a0. Run 52109463298 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/job/161128935988; all 12 index root trees equal c3113597cdf3edae0506233cb6d382810625363b.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/artifacts/17975937677 (191541 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/artifacts/17975894170 (SHA-256 d53578a7ea6bc0ba2009c69d9aca515a2d3664b93ebffd0a77414386fe2670cb); expiry 2027-03-27T12:36:06Z. Independent ZIP SHA-256 and CRC matched, embedded and native XML identical; 12 indexed cases matched passing JUnit elements, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout log pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib closed-form calculation on all 33 saved coupled-mode samples, t=0..4 s, step 0.125 s, using fixed SSIS coupled_modes_reference.py defaults m=1 kg, wall k=16 N/m, coupling k=1 N/m, asymmetric recorded initial conditions. Maximum x1/x2 errors 2.412159e-6/1.571773e-6 m, v1/v2 errors 1.146303e-5/6.445170e-6 m/s, energy error 2.915364e-6 J, all within existing limits 5e-6 m, 2e-5 m/s, 5e-6 J. Other models not independently recalculated for this run; no full provider decode, browser replay, or new performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52109463298/attempts/1"
      receipt:
        run_id: 52109463298
        attempt: 1
        artifact_run_id: 52109463298
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 1565e02a2398c2f8cc606b985255683cbe6764e6
        artifact_sha256: cad500d69f111acfa1774e624af9496a2dfcea359a6657e879596a7339587b8a
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, verifier tree, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 18.687 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Independent closed-form verification of 33 coupled-mode samples passed all existing position, velocity, energy and time limits; full-model independent analysis remains unverified."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Saved restored verdict equals proposition; independent packet decode of this run not performed."
          frames: unknown,"Both saved GIF hashes agree; actual full-frame replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (26.581 s JUnit); 12 required indexed cases passed; independent ZIP verification and 14 angular model energy/gradient sample comparisons passed."
      facts[4]: "Observed 2026-12-27 JST; tested Aoi main SHA 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb; run 52118681614 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/job/161160238224; all 12 archived root trees equal 5c9d5a76aece9014904a0521d3b4a104efbc9bb2.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/artifacts/17979488192 (191587 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/artifacts/17979004686 (SHA-256 475d8040e5feeed6799f3e621574dc3201ad7ba0f30ae3115331ee3ffb1ac2f9); expiry 2027-03-27T13:54:14Z. Independently checked both ZIP digests and CRC, embedded/native XML equality, 12 indexed passing cases, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib angle, signed dihedral, periodic torsion and wrapped improper energy on all 14 saved angular-four-points frames (steps 0,5,...,60,61); fixed PDB and canonical parameter hashes independently matched. Central differences h=1e-6 nm; maximum energy error 7.106e-15 kJ/mol, maximum absolute-gradient error 4.648e-9 kJ/mol/nm, final force component error 4.568e-9 kJ/mol/nm, final energy term error 2.221e-16 kJ/mol. Audit-only thresholds 1e-8 energy and 1e-4 gradient/force; not provider tolerance changes. Energy 23.416368871448448 to 1.6890537299194943 kJ/mol, nonincreasing; energy-plateau, converged false, 61 accepted steps. No full trajectory reintegration, exhaustive model analysis, provider decode, browser replay or performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/attempts/1"
      receipt:
        run_id: 52118681614
        attempt: 1
        artifact_run_id: 52118681614
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb
        artifact_sha256: bca8a6cf6ce523fb204c4bc2fbc0832b799d55295039a454835237c71abca95c
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, verifier tree, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 26.581 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Independent energy and numerical gradient comparisons of all 14 angular samples passed the stated audit thresholds; full-model independent analysis remains unverified; converged false."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Saved restored verdict equals proposition; independent packet decode of this run not performed."
          frames: unknown,"Actual full-frame browser replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (23.144 s JUnit); 12 required indexed cases passed; independent ZIP verification and 14 angular model energy/gradient sample comparisons passed."
      facts[4]: "Observed 2026-12-27 JST; tested Aoi main SHA 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb; run 52118681614 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/job/161160238536; all 12 archived root trees equal 5c9d5a76aece9014904a0521d3b4a104efbc9bb2.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/artifacts/17979512430 (191594 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/artifacts/17978929177 (SHA-256 7f5b15dee487227539dd8f8655376fc9c4001198bb899abf7940f6ff536ea1e2); expiry 2027-03-27T13:54:14Z. Independently checked both ZIP digests and CRC, embedded/native XML equality, 12 indexed passing cases, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib angle, signed dihedral, periodic torsion and wrapped improper energy on all 14 saved angular-four-points frames (steps 0,5,...,60,61); fixed PDB and canonical parameter hashes independently matched. Central differences h=1e-6 nm; maximum energy error 7.106e-15 kJ/mol, maximum absolute-gradient error 4.648e-9 kJ/mol/nm, final force component error 4.568e-9 kJ/mol/nm, final energy term error 2.221e-16 kJ/mol. Audit-only thresholds 1e-8 energy and 1e-4 gradient/force; not provider tolerance changes. Energy 23.416368871448448 to 1.6890537299194943 kJ/mol, nonincreasing; energy-plateau, converged false, 61 accepted steps. No full trajectory reintegration, exhaustive model analysis, provider decode, browser replay or performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52118681614/attempts/1"
      receipt:
        run_id: 52118681614
        attempt: 1
        artifact_run_id: 52118681614
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 5004e2a13030d0db6d6c7581b0597bbb3bbf24cb
        artifact_sha256: e1f30f9912db094ea9edb378bf6be9f7a363dcdba6880c4b600048ba561f9c8f
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, verifier tree, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 passed, 102 subtests passed, one optional skip; JUnit 23.144 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Independent energy and numerical gradient comparisons of all 14 angular samples passed the stated audit thresholds; full-model independent analysis remains unverified; converged false."
          negative: pass,"Named bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: unknown,"Saved restored verdict equals proposition; independent packet decode of this run not performed."
          frames: unknown,"Actual full-frame browser replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 5db3c35ff734115bdb03a2b8667e25eaea67a386
      command: C004 vacuum real integration (Python 3.12) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (28.165 s JUnit); 12 indexed required cases passed; independent ZIP and two saved JSON packet byte restorations passed."
      facts[4]: "Observed 2026-12-28 JST; tested Aoi main SHA 5db3c35ff734115bdb03a2b8667e25eaea67a386; run 52126464830 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/job/161183358970; all 12 archived root trees equal 98fde6d2a3ae5bf3442f215913c5b039ba2541d8.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/artifacts/17982478028 (191680 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/artifacts/17982947910 (SHA-256 fb81d3dc1d56bdf45b1f15751785fedf6f3fc95e09820117f286a0e9cc8ccafd); expiry 2027-03-27T14:58:18Z. Independently checked both ZIP digests and CRC, embedded/native XML equality, 12 indexed passing cases, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib expansion of saved JSON lexicon references restored evidence.json 6440 B from 3499 B and relax.json 3676 B from 3456 B byte-for-byte; declared size and SHA-256 agree. Default zlib compressed source→packet bytes respectively 915→1055, 1303→1452; packet alone smaller but zlib-compressed packet larger. Saved restored verdict equals proposition; no complete provider checkout decoder, independent proposition recomputation, exhaustive malformed packet test, full-model analysis, browser replay or performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/attempts/1"
      receipt:
        run_id: 52126464830
        attempt: 1
        artifact_run_id: 52126464830
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.12)
        artifact_scope: null
        artifact_source_sha: 5db3c35ff734115bdb03a2b8667e25eaea67a386
        artifact_sha256: b6411ed65e96953ecb8bd68da98d802c2c3098e42a5fa1f5ee848216782207e5
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 ordinary passing elements, 102 subtests by reported total difference, one optional skip; JUnit 28.165 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Full-model independent analysis not performed this run."
          negative: pass,"Indexed bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: pass,"Two saved JSON lexicon packets independently expanded with byte, size and hash equality; saved restored verdict equals proposition. Full checkout decode and proposition recalculation unverified."
          frames: unknown,"Actual full-frame browser replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
    - sha: 5db3c35ff734115bdb03a2b8667e25eaea67a386
      command: C004 vacuum real integration (Python 3.15) / verify-c004
      result: "42 passed, 102 subtests passed, one optional skip (21.235 s JUnit); 12 indexed required cases passed; independent ZIP and two saved JSON packet byte restorations passed."
      facts[4]: "Observed 2026-12-28 JST; tested Aoi main SHA 5db3c35ff734115bdb03a2b8667e25eaea67a386; run 52126464830 attempt 1 from archived indices and producer actions. Job https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/job/161183358999; all 12 archived root trees equal 98fde6d2a3ae5bf3442f215913c5b039ba2541d8.","Original ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/artifacts/17982597460 (191608 B); native JUnit ZIP https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/artifacts/17983275412 (SHA-256 6f9a5a5b7055f8d8a012b654c10bf83049e1d0b9a654933aa320e68ddaedd844); expiry 2027-03-27T14:58:18Z. Independently checked both ZIP digests and CRC, embedded/native XML equality, 12 indexed passing cases, 92 payload lengths and hashes, four distinct producer hashes and no extra entries.","Actual checkout pins SSIS 11d1bfa151f3b537014eebed0308ca2bf95d41f1; FFSS ca0fd570edd49c1d046db6dc1bacd147580e72c4; OnTautoLogy eebe80c31750f3d08feb7cf4b9fccc55fb595c10; TalkCompress 1c2428305a28609f58d61405929bc64d9412e634; not latest provider main.","Independent stdlib expansion of saved JSON lexicon references restored evidence.json 6440 B from 3499 B and relax.json 3676 B from 3456 B byte-for-byte; declared size and SHA-256 agree. Default zlib compressed source→packet bytes respectively 917→1054, 1302→1448; packet alone smaller but zlib-compressed packet larger. Saved restored verdict equals proposition; no complete provider checkout decoder, independent proposition recomputation, exhaustive malformed packet test, full-model analysis, browser replay or performance measurement."
      source: "https://github.com/myon-bioinformatics/Aoi/actions/runs/52126464830/attempts/1"
      receipt:
        run_id: 52126464830
        attempt: 1
        artifact_run_id: 52126464830
        artifact_attempt: 1
        scope: C004 vacuum real integration (Python 3.15)
        artifact_scope: null
        artifact_source_sha: 5db3c35ff734115bdb03a2b8667e25eaea67a386
        artifact_sha256: e4ebd7427d708b6402e71cb0a156be7c7b482511eafa7e13adab418a35ad6646
        checks[12:]{status,detail}:
          source_sha: pass,"Queried push SHA, archived indices and producer event identities agree; independent Git tree retrieval not performed."
          scope: pass,"Dedicated C004 and verifier succeeded; all 12 indexed cases match passing JUnit elements."
          regression: pass,"42 ordinary passing elements, 102 subtests by reported total difference, one optional skip; JUnit 21.235 s; no failure/error."
          artifact_hash: pass,"Both ZIP digests and CRC match; 92 payload sizes/hashes and four producer digests agree; embedded/native XML equal; no extra entries."
          analysis: unknown,"Full-model independent analysis not performed this run."
          negative: pass,"Indexed bad PDB/forcefield and tampered receipt JUnit cases passed; not exhaustive coverage."
          compression: pass,"Two saved JSON lexicon packets independently expanded with byte, size and hash equality; saved restored verdict equals proposition. Full checkout decode and proposition recalculation unverified."
          frames: unknown,"Actual full-frame browser replay not independently observed."
          run_relation: pass,"All 12 indices and producer action identities agree on run and attempt."
          c004_same: pass,"Saved replay equals proposition byte-for-byte."
          c004_other: pass,"Mixed verdict and observation null, reason different_run."
          failure_evidence: unknown,"Actual failed C004 attempt and retry retention not independently observed."
~~~
