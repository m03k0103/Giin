# 国会議員 属性データ可視化ダッシュボード 改善・機能拡充マスタードキュメント (Drops.md)

> 最終更新: 2026-12-03  
> 運用規約は [`GLOBAL_RULES.md`](file:///C:/Users/m03k0/.gemini/antigravity/rules/GLOBAL_RULES.md) 第3章7項、および [`AGENTS.md`](file:///d:/dev/Giin/AGENTS.md) に準拠します。  
> 未着手の将来構想テーマは **「Track（トラック）」** として管理し、着手・完了した個別施策単位にはその時点の最新連番を付与して **「Drop（ドロップ）」** としてアーカイブ化します。  
> 本ドキュメントは、国会議員 属性データ可視化ダッシュボードの継続的改善ロードマップおよび実施記録を一元管理するマスタードキュメントです。

---

## 1. 今後の改善・開発構想（Tracks ロードマップ）

| Track ID | 構想テーマ | 主な対象・内容 | 到達目標・期待価値 | ステータス |
|:---:|:---|:---|:---|:---:|
| **Track [Secondary-Source-Wikipedia]** | **公認二次データソース（Wikipedia/Wikidata）連携基盤** | **公式障害時フォールバック & 属性欠損自動補完**<br>- `wiki_client.py`（Wikidata SPARQL & Wikipedia MediaWiki API）の新設<br>- `scraper.py` の公式取得障害時自動フォールバックおよび欠損補完（`--wiki-enrich`）<br>- `manualLock: true` 最優先保護と補完メタデータ（`secondary_source`）の付与 | 公式サイト通信障害時の事業継続性確保、出身地・生年月日欠損レコードの客観的解決 | **【完了】 (Drop 8)** |
| **Track [Data-Integrity]** | **データ保護・保存堅牢化・リポジトリ整理** | **`manualLock` 対応・アトミック保存・重複ファイル整理・標準ヘッダー**<br>- `scraper.py` の手動修正データ保護フラグ（`manualLock: true`）対応<br>- `data.json` 廃止と `data.js` への一本化・一時ファイル経由アトミック書き込み（`os.replace`）<br>- Git 管理対象からの重複バックアップ（`data_full.*`）除外・`.gitignore` 整備<br>- 標準ブラウザヘッダー（Chrome 128相当）およびレートリミット（0.35〜1.0秒）の厳格適用 | スクレイピング再取得時の手動修正データ保護、保存中断によるファイル破損防止、リポジトリ軽量化 | **【完了】 (Drop 7)** |
| **Track [Testing]** | **統合テストスイート・Design Quality Gate 構築** | **`testing/run_test_suite.py` の新設・4段階品質ゲート網羅**<br>- Gate 1（静的CSS/DOM/XSS検査）、Gate 2（パーサー21件単体回帰テスト）、Gate 3（712名データ整合性検査）、Gate 4（フロントエンド描画検証）の一括自動実行 | パーサー改修時の回帰バグ防止、Design Quality Gate による品質自動保証 | **【完了】 (Drop 22)** |
| **Track [UI-Consistency-Perf]** | **初回ソート整合・DOM最適化・XSS保護・デザインハーネス準拠** | **ソート状態のUI完全同期 & `DocumentFragment` 一括描画 & `escapeHtml` 徹底 & Slate & Blue CSS トークン・Light/Dark テーマ対応**<br>- 初回読み込み時のソート状態（`currentSort = { field: 'id', direction: 1 }`）と静的マークアップ（`ID ▲`）の100%一致<br>- 件数ステータスバーのテーブル直上配置・0件項目除外（`BAN-02`）<br>- 全テーブル描画における `escapeHtml()` の網羅適用（`BAN-10`）<br>- `Design.md` §1.1 準拠の標準 Slate & Blue CSS トークン体系および `[data-theme="dark"]` / テーマ切替ボタン | 初期表示の完全整合、一覧テーブル描画高速化、堅牢なセキュリティ、統合デザインハーネス準拠 | **【完了】 (Drop 22)** |
| **Track [Security-ZAP-DAST]** | **脆弱性スキャン（OWASP ZAP DAST）導入 & セキュリティ強化** | **CI/CD 自動スキャン・検出脆弱性管理・ローカル安全制約・多層防御**<br>- `.github/workflows/zap-dast.yml` による DAST 自動実行（PR/push: baseline, 週次: full）<br>- `.zap/evaluate_zap_report.py`（High リスクゲート判定 & 非ローカル拒否安全ガード）<br>- `.zap/rules.tsv` による誤検知ノイズ制御および静的ホスティングヘッダー管理<br>- `docs/security-scan.md` およびローカル Docker 実行スクリプト（`scripts/`）の配備<br>- `BAN-10`（`escapeHtml` 網羅適用）と連携した DOM-based XSS 防止 | CI/CD 自動脆弱性検出、High リスク混入防止、静的ホスティング特性に応じた適切なアラート管理、安全なローカル検証環境の確立 | **【完了】 (Drop 23)** |
| **Track [Political-Funds-Data]** | **国会議員関係政治団体 収支報告書 PDF 取得 & ID 紐づけ基盤** | **総務省公表 PDF 取得・名寄せマスター DB・PDF 1枚目 OCR 解析・管理出力**<br>- `download_seijishikin.py` による SS20251128 国会議員関係政治団体 PDF 全件取得（`seijishikin_reports/` は `.gitignore` 除外）<br>- `member_name_db.py` / `member_name_db.json` による 712 名の公式表記・異体字・通称名/ひらがなマスター管理<br>- `map_seijishikin_members.py` による PDF 1枚目画像抽出（JBIG2 フォールバック付）・WinRT OCR 読み取り・増分キャッシュ・ID 紐づけ<br>- `seijishikin_member_map.json` / `.csv` の生成と検証テスト基盤 | 政治資金収支報告書データを用いた分析基盤の構築、通称名・異体字・戸籍名の持続的な名寄せ再利用 | **【完了】 (Drop 24)** |
| **Track [UI-Member-Modal]** | **議員詳細ポップアップモーダル & 一覧列スリム化** | **氏名クリック詳細表示・外部リンク分離・学部名列のポップアップ移行**<br>- 一覧テーブルから「学部名」列を削除（11列→10列）<br>- 氏名クリックで詳細ポップアップ（`#member-detail-modal`：ふりがな・学部名含む全10項目）を表示、公式プロフィール外部リンク（🔗）を分離維持<br>- `Design.md` 標準トークン準拠（Light / Dark 両テーマ対応、`BAN-10` サニタイズ） | テーブルの横幅圧縮と詳細情報（学部名・ふりがな）の視認性確保、一覧からの公式ページ遷移の両立 | **【完了】 (Drop 25)** |
| **Track [UI-Birthplace-Chart]** | **出身地別グラフの地域順デフォルト化 & 日本国外表現統一** | **地域順デフォルト設定・「日本国外」表現統一・「不明」0件前提非表示化**<br>- 出身地別棒グラフのデフォルト並び順を `geo`（地域順：北海道〜沖縄・日本国外）へ変更<br>- 属性値・パーサー（`extract_birthplace`）・既存データ（4件）・UI表記を「外国」から「日本国外」へ統一（再発防止・互換正規化を含む）<br>- 棒グラフおよびフィルタから「不明」（0件）を非表示化（47都道府県＋日本国外の48区分） | 都道府県並びの視認性向上、海外出身表記の統一、0件「不明」項目の除外によるグラフ整理 | **【完了】 (Drop 26)** |
| **Track [UI-Political-Funds-List]** | **個別リスト 政治団体名・令和6年収支額表示 & ポップアップ内訳** | **総務省公表PDF 2ページ目収支抽出・13列一覧表示・合算/団体別内訳表示**<br>- `extract_seijishikin_finance.py` による紐づけ済 441 団体すべての「本年の収入額」「支出総額」抽出・会計恒等式 100% 検算・`seijishikin_summary.js`（299名）生成<br>- 個別リストへ「政治団体」「R6収入額」「R6支出額」列追加（10列→13列、金額ソート、`null`/`-` 末尾固定）<br>- 複数団体保有議員（112名）の団体名改行並記＋合算金額表示、詳細ポップアップ内での団体別内訳・合計行・総務省PDFリンク表示 | 国会議員の政治資金収支（令和6年分）の透過的可視化と複数団体内訳の透明性確保 | **【完了】 (Drop 27)** |
| **Track [UI-Wide-And-Annual-Funds]** | **13列見切れ解消（ワイドレイアウト）& 次年度URL連携・複数年度切替対応** | **ワイドテーブル最適化・年度切替UI・次年度URLワンストップ反映パイプライン**<br>- `.container`/`.header-container` 最大幅 `1520px` 化・13列セル余白/改行最適化により PC 表示の見切れ・縦折り返しを解消<br>- `seijishikin_summary.js` 複数年度スキーマ化（`years`・`available_years`・`default_year`）& 一覧/詳細ポップアップ双方の年度切替 UI 配備<br>- `update_seijishikin_year.py`・`seijishikin_overrides/<公開ID>.json` 外出し・未確定レビューシート自動生成・`docs/seijishikin-annual-update.md` 配備 | 13列一覧の完全可視化と、次年度公開時にURL連携だけで即座・安全にデータ反映できる継続運用基盤の確立 | **【完了】 (Drop 28)** |
| **Track [Nationwide-Political-Funds-R7]** | **全国（総務省＋47都道府県選管）令和7年分 政治資金収支報告書収集・Giin反映** | **全国48ソース収集・年度監査・OCR名寄せ・収支抽出＆ダッシュボード反映**<br>- 全国48ソース（総務省＋47都道府県選管）URL一覧生成（`build_r7_download_list.py`）<br>- 既存 `Reports/2025` 年度精査・過年度フォルダー移動・対象外削除（`audit_existing_reports.py`）<br>- ラウンドロビン PDF 収集（`download_r7_reports.py`・`retry_on_404`/`--source`/ロック耐性）<br>- 全国 R7 データベース構築（`political_funds_db.py`・総務省 `SS20261127` 100%検算・47都道府県 `extract_prefecture_r7.py`）＆複数年度 UI 切替反映 | 総務大臣届出分に加え都道府県選管届出分を含む全国政治資金収支報告書の網羅収集と、国会議員ダッシュボードへの令和7年分データ透過的可視化 | **【完了】 (Drop 31)** |
| **Track [Donor-Analytics-And-Privacy-DB]** | **二層SQLite DB（非公開/公開分離）・寄附者統計分析・個人/団体別 寄附先逆引き UI** | **詳細住所非公開分離 & 全体/政党別/政治家別 寄附者分析 & 逆引き参照**<br>- `data/private/political_funds_private.db`（`.gitignore`除外・詳細住所保持）と `data/political_funds_public.db`（詳細住所カラム物理除外）＋ `seijishikin_donors.js` の二層運用確立<br>- `extract_seijishikin_donors.py` による総務省R6 441団体「(その7)寄附の内訳」抽出＆名寄せ<br>- 政治家全体/政党ごと/政治家ごとのユニーク人数・平均寄附額・職業割合・都道府県割合分析＆個人/団体別逆引き検索＆モーダル内訳表示 | 個人情報保護と政治資金の透明性の両立、寄附構造（職業・地域・大口/分散支援）の多角的可視化 | **【完了】 (Drop 30)** |
| **Track [Search-Filter-UX]** | **フリーワード検索（漢字・ふりがな）& 出身地フィルタ拡張** | **氏名/ふりがなインクリメンタル検索 & 出身地フィルタ（グラフ連動）**<br>- 氏名・ふりがなによるリアルタイムインクリメンタル検索ボックスの実装<br>- 出身地ドロップダウンフィルタの追加および棒グラフ行クリック時の連動絞り込み | 特定議員の即時検索、出身地軸での議員探索UXの大幅向上 | 構想 |
| **Track [Analytics-Expansion]** | **属性分析チャートの拡充（学歴・当選回数・年代別）** | **出身校上位ランキング・当選回数分布・年代別ヒストグラム**<br>- 年代別（20代〜80代）の棒グラフ可視化 & 性別色分け切替機能<br>- 出身校別（トップ20等）の棒グラフ可視化<br>- 当選回数別の構成比チャート（新人・中堅・ベテラン比率） | 多角的な議会デモグラフィックス分析ダッシュボードへの進化 | **一部完了(Drop 14)**<br>(年代別グラフ配備済) |
| **Track [Political-Funds-OCR-Quality]** | **政治資金収支報告書 OCR精度向上・公的API照合・罫線セル分割基盤** | **ABRジオコーダー住所正規化・法人番号API照合・OpenCV罫線セル分割＆列別プロンプト（Feasibility調査）**<br>- デジタル庁「ABRジオコーダー」（`https://github.com/digital-go-jp/abr-geocoder`）によるOCR住所の自治体名・町字の誤読/表記ゆれ検証・正規化<br>- 国税庁「法人番号システム Web-API」による法人寄附者の商号・所在地照合および読み取り誤り補正<br>- OpenCVモルフォロジー変換（水平・垂直罫線抽出・`findContours` セル切り出し）によるデータの切れ目物理固定のFeasibility調査<br>- 切り出しセル単位の列別プロンプト（「氏名/法人名のみ」「職業のみ」）適用・異常値検出のFeasibility調査 | OCR誤読・隣接列文字混入の構造的抑止、公的マスタ照合による住所・法人名の高精度正規化 | 構想 |

---

## 2. 各Trackの詳細

### 【Track: Secondary-Source-Wikipedia】公認二次データソース（Wikipedia/Wikidata）連携基盤

衆議院・参議院公式サイトの通信障害や公式プロフィールにおける属性記載の欠損に対し、中立かつ網羅的なオープンデータである Wikipedia / Wikidata から安全に属性をフォールバック・補完する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-SW-1** | 二次ソース連携 | **Wikipedia / Wikidata 連携クライアントモジュール（`wiki_client.py`）の新設**<br>Wikidata SPARQL クエリおよび Wikipedia MediaWiki API（Infobox/導入部）から生年月日・出身地・出身校を取得し、ドメインパーサーと連携して正規化するクライアントを実装 | `wiki_client.py`<br>`test_wiki_client.py` | **【完了】 (Drop 8)** |
| **CR-SW-2** | フォールバック統合 & UI識別 | **`scraper.py` 欠損補完（`--wiki-enrich`）& UIフォント色分けによる出典識別**<br>公式障害時フォールバックと欠損補完コマンド新設。手動保護（`manualLock`）堅持の上、属性別メタデータ（`secondary_fields`）を記録。フロントエンドテーブルにて Wikipedia 由来データを青文字（`.source-wiki`）および凡例で明示 | `scraper.py`<br>`app.js`<br>`index.html`<br>`style.css`<br>`data.js` | **【完了】 (Drop 8)** |
| **CR-SW-3** | 規約・ドキュメント | **公認二次データソース運用の明文化**<br>`Agent.md` の情報源原則を一次（衆参公式）＋公認二次（Wikipedia/Wikidata）に改訂し、`README.md` に CLI オプションを追記 | `Agent.md`<br>`README.md`<br>`Drops.md` | **【完了】 (Drop 8)** |
| **CR-SW-4** | 生年月日月日補完 & 色分け | **生年月日の月日・日部分のWikipedia補完 & 生年通常色維持・月日のみ色分けUI**<br>公式プロフィールで年または年月のみ記載の議員に対し、Wikipediaから月日・日を安全補完（年・月一致バリデーション）。UI上は生年を通常色維持し、補完された月日（日）のみを青色フォント（`.source-wiki`）表示 | `wiki_client.py`<br>`scraper.py`<br>`app.js`<br>`index.html`<br>`data.js` | **【完了】 (Drop 9)** |

---

### 【Track: Data-Integrity】データ保護・保存堅牢化・リポジトリ整理

`scraper.py` による自動更新時の安全性、手動修正データの非破壊性、およびリポジトリ衛生管理を確立する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-DI-1** | データ保護 | **手動修正データ保護フラグ（`manualLock: true`）の導入**<br>個別ID更新や手動調整を行った議員レコード（33名）に `manualLock: true` を付与し、全件スクレイピング再取得時でも上書き・消失しない保護マージロジックを実装 | `scraper.py`<br>`data.js` | **【完了】 (Drop 7)** |
| **CR-DI-5** | 自律マージ化 | **`manualLock` 完全撤廃 & クロールルールのインテリジェントマージ化**<br>パーサーの恒久進化と検証により33名の差分ゼロ（100%一致）を確認。属人的な `manualLock` を完全全廃（0件化）し、二次ソース補完属性を自動継承するインテリジェントマージルールへ昇華 | `scraper.py`<br>`data.js`<br>`Agent.md` | **完了(Drop 12)** |
| **CR-DI-2** | アトミック保存 | **`data.js` のアトミック書き込み（`os.replace`）& `data.json` 廃止**<br>データリソースを `data.js` 1本に集約して `data.json` を廃止。一時ファイル（`.tmp`）へ全量書き出しを行ってからアトミック置換し、保存中断時の破損を防止 | `scraper.py`<br>`app.js` | **【完了】 (Drop 7)** |
| **CR-DI-3** | リポジトリ整理 | **退避ファイル（`data_full.js`, `data_test.js`）のGit管理除外**<br>手元作業用退避ファイルを `.gitignore` に追加し、コミット対象を公開用 `data.js` のみに集約してリポジトリを軽量化 | `.gitignore` | **【完了】 (Drop 7)** |
| **CR-DI-4** | 通信ヘッダー | **最新標準ブラウザヘッダー（Chrome 128相当）およびレートリミット厳格化**<br>`GLOBAL_RULES.md` §4 に準拠した標準ヘッダーの適用と、1.0秒以上のアクセススロットリングを維持 | `scraper.py` | **【完了】 (Drop 7)** |

---

### 【Track: Testing】統合テストスイート・パーサー回帰テスト基盤構築

正規表現パーサーの変更による既存データの破壊を防ぎ、データ整合性を自動検証する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-TS-1** | パーサー回帰テスト | **生年月日・出身地・出身校抽出パーサーの単体回帰テスト作成**<br>これまでに調整・対応した全例外パターン（ID 036, 070, 234, 315, 477, 546, 591, 594, 621, 633 等）の入力テキストと期待抽出結果を辞書化し、1コマンドで検証するテストを新設 | `testing/test_parsers.py` | 構想 |
| **CR-TS-2** | 統合テストランナー | **統合テストスイート `testing/run_test_suite.py` の構築**<br>Python構文チェック、データ整合性検証（712名・生年月日形式・欠損チェック）、パーサー回帰テスト、HTML/JSスモークテストを一括実行するランナーを新設 | `testing/run_test_suite.py` | 構想 |

---

### 【Track: UI-Consistency-Perf】初回ソート不整合是正・DOM描画最適化・XSS保護

フロントエンド描画の初期整合性を担保し、レンダリングパフォーマンスとセキュリティを強化する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-UI-1** | ソート整合性 | **初回ソート状態とUIヘッダー表示の完全一致**<br>`currentSort`（初期値 `id` 昇順）と初期データ描画時のソート処理を統一し、ヘッダーのソートマークと実際の表示順の不整合を解消 | `app.js` | 構想 |
| **CR-UI-2** | レンダリング最適化 | **`DocumentFragment` による全議員テーブル一括描画**<br>712件の `<tr>` 要素生成をループ内で都度 `tbody.appendChild` せず、`DocumentFragment` に蓄積して1回のDOM挿入で完了させ、リフローと再描画コストを削減 | `app.js` | 構想 |
| **CR-UI-3** | セキュリティ | **動的文字列出力のHTMLサニタイズ・エスケープ処理徹底**<br>議員名、会派名、出身校等の動的生成箇所において XSS を防止する安全な出力処理を適用 | `app.js` | 構想 |

---

### 【Track: Security-ZAP-DAST】脆弱性スキャン（OWASP ZAP DAST）導入 & セキュリティ強化

Web アプリケーションのセキュリティ品質を客観的・継続的に担保するため、OWASP ZAP（`ghcr.io/zaproxy/zaproxy:stable`）を用いた動的アプリケーションセキュリティテスト（DAST）パイプラインを構築し、静的ホスティング環境（GitHub Pages 等）特有のアラート管理および多層防御を確立する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-SEC-01** | CI/CD パイプライン | **GitHub Actions DAST ワークフロー新設**<br>PR および `main` ブランチプッシュ時のベースラインスキャン（パッシブスキャン中心）、および日曜週次定期フルスキャン（アクティブスキャンを含む詳細診断）を自動実行。High リスク検出時のみ CI 失敗とする判定ゲートを構築 | `.github/workflows/zap-dast.yml` | **【完了】 (Drop 23)** |
| **CR-SEC-02** | レポート判定 & 安全制約 | **判定スクリプト配備 & 非ローカルスキャン拒否ガード**<br>ZAP レポート（JSON）を集計して High / Medium / Low / Informational を分類判定する `evaluate_zap_report.py` を配備。`--validate-target` オプションにより、`127.0.0.1` / `localhost` / `host.docker.internal` 以外の外部・本番 URL に対する誤スキャンを物理的に拒否するフェイルセーフを実装 | `.zap/evaluate_zap_report.py` | **【完了】 (Drop 23)** |
| **CR-SEC-03** | ルール制御・チューニング | **スキャンルール制御ファイル（`rules.tsv`）の策定**<br>ローカル一時サーバー特有の無害な検出（Timestamp Disclosure 等）を `IGNORE` 設定し、GitHub Pages などの本番静的ホスティング側で管理されるべきセキュリティヘッダー（CSP, X-Frame-Options, HSTS 等）を `WARN` に設定してノイズを抑制 | `.zap/rules.tsv` | **【完了】 (Drop 23)** |
| **CR-SEC-04** | ローカル実行支援 | **ローカル Docker 再現スクリプトの配備**<br>Windows PowerShell（`scripts/run-zap-scan.ps1`）および Bash（`scripts/run-zap-scan.sh`）により、ローカル Docker 環境で ZAP スキャンを 1 コマンドで再現・検証可能化 | `scripts/run-zap-scan.ps1`<br>`scripts/run-zap-scan.sh` | **【完了】 (Drop 23)** |
| **CR-SEC-05** | ドキュメント & ガイド | **セキュリティスキャン仕様書の整備 & README 連携**<br>パイプライン仕様、ローカル実行手順、ルール調整ガイドをまとめた `docs/security-scan.md` を作成し、`README.md` にセクションおよびリンクを追加 | `docs/security-scan.md`<br>`README.md`<br>`.zap/.gitignore` | **【完了】 (Drop 23)** |
| **CR-SEC-06** | XSS 脆弱性防御 (`BAN-10`) | **DOM-based XSS 対策の網羅徹底（既存連携）**<br>Drop 19〜22 にて `app.js` 内の全 20 箇所の動的文字列埋め込みに `escapeHtml()` を適用済み。`testing/run_test_suite.py`（Gate 1）によりエスケープ漏れ 0 件を静的検査で常時担保 | `app.js`<br>`testing/run_test_suite.py` | **【完了】 (Drop 22)** |

#### 検出アラートの分類と対応方針

ZAP DAST スキャンにより検出される主要なセキュリティアラートに対し、本プロジェクトの構成（静的 HTML/JS/CSS + GitHub Pages ホスティング）を踏まえた対応方針を以下のように定義・実装している：

1. **High リスク (Risk Code 3)**:
   - **検出実績**: **0 件**。
   - **対応方針**: High リスクが検出された場合は CI を即時失敗（`exit 1`）とし、脆弱性が解消されるまでマージをブロックする。
2. **Medium リスク (Risk Code 2)**:
   - **`90003` (Sub Resource Integrity Attribute Missing)**: Google Fonts 等の外部動的 CDN CSS 読み込みに対する警告。CDN 側で動的にレスポンスが生成されるためハッシュ固定の SRI 付与は行わず、`.zap/rules.tsv` にて管理。
   - **`10038` (Content Security Policy (CSP) Header Not Set)**: HTTP レスポンスヘッダーによる CSP 未設定に対する警告。静的ホスティング（GitHub Pages）ではサーバー側ヘッダー制御が制限されるため、`.zap/rules.tsv` で `WARN` 設定とし、将来的な `<meta http-equiv="Content-Security-Policy">` タグ導入の検討項目として整理。
   - **`10020` (Anti-clickjacking Header - X-Frame-Options)**: クリックジャッキング防止ヘッダー未設定に対する警告。GitHub Pages 基盤側で管理されるため、CI 上のローカルサーバーでは `.zap/rules.tsv` にて `WARN` 扱いとする。
3. **Low / Informational リスク (Risk Code 0〜1)**:
   - **`10021` (X-Content-Type-Options Header Missing)**, **`10035` (Strict-Transport-Security Header Not Set)**, **`10063` (Permissions-Policy Header Not Set)**, **`90004` (Cross-Domain Misconfiguration)**: 静的ホスティング・CDN プロキシ層で付与・管理されるべきセキュリティヘッダー。`.zap/rules.tsv` にて `WARN` 設定。
   - **`10096` (Timestamp Disclosure)**, **`10027` (Information Disclosure - Suspicious Comments)**, **`10049` (Storable and Cacheable Content)**, **`10050` (Retrieved from Cache)**: ローカル開発・CI 検証用の Python `http.server` に起因する無害なノイズ。`.zap/rules.tsv` にて `IGNORE` 設定。
4. **XSS 対策 (`BAN-10`)**:
   - DAST スキャンの重要対象である Cross-Site Scripting (XSS) に対し、フロントエンド側で全動的データ埋め込み（議員名、会派名、プロフィールURL、生年月日、出身地、出身校等）を `escapeHtml()` でサニタイズ処理。DOM-based XSS の侵入経路を完全に遮断。

---

### 【Track: Political-Funds-Data】国会議員関係政治団体 収支報告書 PDF 取得 & ID 紐づけ基盤

総務省公開の政治資金収支報告書（国会議員関係政治団体）PDF をローカル環境へ収集（GitHub 非公開管理）し、PDF 1枚目の候補者情報 OCR 解析と事前構築した国会議員名寄せマスターデータベースの照合を通じて、資料と国会議員 ID の紐づけ管理データを整備する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-PF-01** | GitHub除外 | **ダウンロード資料の Git 管理除外**<br>`.gitignore` に `seijishikin_reports/` を登録し、収集した PDF 群・キャッシュが GitHub にアップロードされないよう制御 | `.gitignore` | **【完了】 (Drop 24)** |
| **CR-PF-02** | 名寄せマスターDB | **国会議員名寄せマスター DB（`member_name_db.json`）の新設**<br>`data.js` 全 712 名の公式表記名・ふりがな・異体字・通称名・戸籍名（24名の `aliases`）を一元管理し、非破壊更新と同姓同名（議院識別）の検索インデックスを構築 | `member_name_db.py`<br>`member_name_db.json` | **【完了】 (Drop 24)** |
| **CR-PF-03** | PDF クローラー | **総務省 SS20251128 PDF クローラーの新設**<br>利用規約・`robots.txt` 確認の上、同一ドメイン直列・0.7 秒間隔（最小 0.35 秒ガード）・最新標準ブラウザヘッダー・`403`/`429` 即時中断・アトミック保存・レジューム対応により 672 件すべてを取得 | `download_seijishikin.py` | **【完了】 (Drop 24)** |
| **CR-PF-04** | PDF OCR・ID紐づけ | **PDF 1枚目 OCR 解析・増分キャッシュ・国会議員 ID 紐づけ出力**<br>ページ回転正規化・水平罫線除去・デュアルクロップ（+ JBIG2 用 `Windows.Data.Pdf` フォールバック）・WinRT OCR バッチ処理および公式一覧クロスチェックを実施。`seijishikin_member_map.json` / `.csv` を出力 | `map_seijishikin_members.py`<br>`seijishikin_member_map.json`<br>`seijishikin_member_map.csv` | **【完了】 (Drop 24)** |
| **CR-PF-05** | テスト & 仕様文書 | **単体・統合テストおよび利用ガイド・出典記載**<br>クローラー・名寄せDB・OCRパーサー・`.gitignore` 除外・ID参照整合性を検証する単体テストとドキュメント整備 | `testing/test_seijishikin.py`<br>`README.md`<br>`Drops.md` | **【完了】 (Drop 24)** |

---

### 【Track: UI-Member-Modal】議員詳細ポップアップモーダル & 一覧列スリム化

一覧テーブルの可読性向上のため、学部名列を一覧テーブルから削除して議員詳細ポップアップモーダルへ集約し、氏名クリックによる詳細閲覧と外部リンクアイコンによる公式プロフィール遷移を両立させる。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-MM-01** | 一覧テーブル簡素化 | **一覧テーブルからの学部名列削除（11列→10列）**<br>`#members-table` のヘッダー・行セル・ソート処理から `faculty` 列を除外 | `index.html`<br>`app.js` | **【完了】 (Drop 25)** |
| **CR-MM-02** | 詳細ポップアップ実装 | **氏名クリック詳細モーダル（`#member-detail-modal`）& 外部リンクアイコン維持**<br>氏名ボタンクリックでふりがな・学部名含む全10項目を表示（`formatMemberAttributes` 共通化、`×`/背景/`Escape` で閉じる）。横の `🔗` で公式ページ遷移を維持 | `index.html`<br>`app.js`<br>`style.css` | **【完了】 (Drop 25)** |
| **CR-MM-03** | テスト & 品質ゲート | **モーダル描画・列数テスト追加 & Design Quality Gate 検証**<br>`test_render_runtime.js` に 10 列検証・開閉テストを追加、`run_test_suite.py` に DOM 存在・非存在チェックを追加 | `testing/test_render_runtime.js`<br>`testing/run_test_suite.py` | **【完了】 (Drop 25)** |

---

### 【Track: UI-Birthplace-Chart】出身地別グラフの地域順デフォルト化 & 日本国外表現統一

出身地別データ（棒グラフ）および出身地表示全般において、デフォルト並び順を地域順とし、「外国」の表記を「日本国外」に統一するとともに、0件である「不明」項目を非表示とする。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-BC-01** | 並び順デフォルト | **出身地別棒グラフの地域順デフォルト化**<br>`#birthplace-sort` の初期選択を `geo`（地域順：北海道〜沖縄・日本国外）へ変更 | `index.html`<br>`app.js` | **【完了】 (Drop 26)** |
| **CR-BC-02** | 表現統一・再発防止 | **「外国」→「日本国外」への表現統一（パーサー・データ・UI）**<br>`extract_birthplace()` の返却値を `"日本国外"` に変更（再発防止）、`data.js` の既存 4 件をアトミック置換、`PREFECTURE_ORDER`・選択肢・フィルタ・詳細表示を「日本国外」へ統一し `normalizeBirthplace()` 互換正規化を実装 | `parsers.py`<br>`data.js`<br>`index.html`<br>`app.js`<br>`AGENTS.md` | **【完了】 (Drop 26)** |
| **CR-BC-03** | 不明非表示 & テスト | **「不明」0件前提非表示化 & 回帰テスト拡充**<br>`PREFECTURE_ORDER`（47都道府県＋日本国外の48区分）および棒グラフ・フィルタ描画から「不明」を除外し、`test_parsers.py`・`test_birthplace_chart.js` で地域順・48行表示・非表示を検証 | `app.js`<br>`test_parsers.py`<br>`testing/test_birthplace_chart.js`<br>`README.md` | **【完了】 (Drop 26)** |

---

### 【Track: UI-Political-Funds-List】個別リスト 政治団体名・令和6年収支額表示 & ポップアップ内訳

総務省公表令和6年分政治資金収支報告書 PDF の2ページ目（「収支の総括表」）から「本年の収入額」「支出総額」を全件抽出し、個別リストへの政治団体名・令和6年収支額表示（複数団体は改行並記＋合算表示）および議員詳細ポップアップ内の団体別内訳表示を実現する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-PF-01** | 収支抽出・検算パイプライン | **PDF 2ページ目「収支の総括表」WinRT OCR 抽出 & 会計恒等式100%検算**<br>傾き補正・桁マス罫線除去・帯連結画像 OCR・複数バリエーション交差検証・3/4/5ページ目フォールバック・精査済オーバライド辞書により紐づけ済 441 団体（299 名）すべてを 100% 検算確定し、`seijishikin_summary.js` および `seijishikin_member_map.json` / `.csv` をアトミック生成 | `extract_seijishikin_finance.py`<br>`seijishikin_summary.js`<br>`seijishikin_member_map.json`<br>`seijishikin_member_map.csv` | **【完了】 (Drop 27)** |
| **CR-PF-02** | 個別リスト列拡張 | **一覧テーブル 13列化（「政治団体」「R6収入額」「R6支出額」）& ソート機能**<br>一覧テーブルヘッダー・データ行へ 3 列を追加し、出典注記を掲示。複数団体保有議員（112名）は団体名を `.org-name-list` で改行並記し金額を合算表示。R6収入額/支出額ソート時は未該当 `-` (`null`) を昇順/降順問わず末尾固定 | `index.html`<br>`app.js`<br>`style.css` | **【完了】 (Drop 27)** |
| **CR-PF-03** | ポップアップ内訳表示 | **議員詳細ポップアップ内の団体別収支テーブル & PDF 外部リンク実装**<br>`openMemberModal` / `buildModalFinanceSection()` に団体別の令和6年収入額・支出額・総務省 PDF 直リンク・2団体以上の `合計` 行（未該当時は注記）を追加。Light / Dark 両トークン対応・`escapeHtml` 適用 | `app.js`<br>`style.css` | **【完了】 (Drop 27)** |
| **CR-PF-04** | 単体・描画回帰テスト | **数値抽出・空白誤読ガード・検算・合算・13列/ソート/モーダルテスト拡充**<br>`test_seijishikin.py` に `TestFinanceExtraction`（7ケース）、`test_render_runtime.js` に 13 列・複数団体並記・ソート・ポップアップ内訳検証を追加し、Design Quality Gate（Gate 1〜4）全合格 | `testing/test_seijishikin.py`<br>`testing/test_render_runtime.js`<br>`README.md`<br>`Drops.md` | **【完了】 (Drop 27)** |

---

### 【Track: UI-Wide-And-Annual-Funds】13列見切れ解消（ワイドレイアウト）& 次年度URL連携・複数年度切替対応

個別リスト 13 列の右端見切れ・縦文字折り返しを解消するとともに、総務省ホームページで次年度（令和7年分等）の収支報告書一覧 URL が公開された際に、既存過去年度を保持したまま URL 連携1コマンド（＋未確定 PDF の目視確認シート出力・再ビルド）で反映・年度切替閲覧できるよう整備する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-WA-01** | ワイドレイアウト・見切れ解消 | **最大幅 `1520px` 拡張 & 13列セル余白/改行最適化**<br>`.header-container`/`.container` を `1520px` へ拡張、`#members-table` のセル余白・文字サイズ・短い属性列の `white-space: nowrap`・`出身校`/`政治団体` 折り返し上限幅を調整し PC 画面の見切れ・縦折り返しを解消 | `style.css` | **【完了】 (Drop 28)** |
| **CR-WA-02** | 次年度URL一括更新基盤 | **年度別補正 JSON 外出し & URL 連携ワンストップ CLI (`update_seijishikin_year.py`) 新設**<br>`SS20251128.json`（138件）外出し、`download_seijishikin.py`/`map_seijishikin_members.py`/`extract_seijishikin_finance.py` の公開ID・年度引数化、複数年度マージ、未確定レビューシート（`review_pending.json` / `review_sheet_*.png`）出力を実装 | `update_seijishikin_year.py`<br>`seijishikin_overrides/SS20251128.json`<br>`download_seijishikin.py`<br>`map_seijishikin_members.py`<br>`extract_seijishikin_finance.py` | **【完了】 (Drop 28)** |
| **CR-WA-03** | 複数年度切替 UI | **複数年度 `seijishikin_summary.js` 対応 & フィルタ/モーダル内年度切替**<br>`#filter-fiscal-year`（デフォルト最新年度）および動的ヘッダー（`R○収入額`/`R○支出額`）・出典注記・詳細ポップアップ内 `.modal-finance-year-tabs` を実装 | `index.html`<br>`app.js`<br>`style.css`<br>`seijishikin_summary.js` | **【完了】 (Drop 28)** |
| **CR-WA-04** | 手順書・回帰テスト拡充 | **次年度運用ガイド整備 & 複数年度・公開ID・レビュー出力テスト追加**<br>`docs/seijishikin-annual-update.md` 新設、`AGENTS.md` §5 追記、`test_seijishikin.py`（26件）・`test_render_runtime.js` 複数年度切替テスト拡充 | `docs/seijishikin-annual-update.md`<br>`AGENTS.md`<br>`testing/test_seijishikin.py`<br>`testing/test_render_runtime.js`<br>`README.md`<br>`Drops.md` | **【完了】 (Drop 28)** |

---

### 【Track: Nationwide-Political-Funds-R7】全国（総務省＋47都道府県選管）令和7年分 政治資金収支報告書収集・Giin反映

総務省（`SS20261127`）および全47都道府県選挙管理委員会の公式公表ページ（`R7_Pages.csv`）から令和7年（2025年）分政治資金収支報告書 PDF を負荷分散（ラウンドロビン・ホスト直列レート制御）かつ重複・過年度整理付きで網羅収集し、段階的に国会議員名寄せ・収支額抽出を経て Giin ダッシュボードへ反映する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-NPF-01** | 一覧生成・既存照合 | **全国48ソース URL一覧生成 & 既ダウンロード照合（`build_r7_download_list.py`）**<br>`DIRECT`/`HOP1`/`KVIEWER`（岩手県）・北海道14支所2ホップ・東京都 Liferay `/documents/d/senkyo/`・佐賀県部分一致に対応し、`2025_download_list.csv`（54,283件）と既存一致照合（`2025_全国_` → `2025_総務省_` 正規化含む）を実装 | `build_r7_download_list.py`<br>`R7_Pages.csv` | **【完了】 (Drop 29)** |
| **CR-NPF-02** | 既存ファイル年度精査 | **過年度報告書退避・非報告書/破損削除（`audit_existing_reports.py`）**<br>リスト外 1,112件に対し `pypdf` テキスト抽出＋分割画像対応ページ全体 WinRT レンダリング・OCR（分冊判定含む）を実施し、過年度 383件を `Reports/<YYYY>/` へ移動、対象外・破損 125件を削除 | `audit_existing_reports.py` | **【完了】 (Drop 29)** |
| **CR-NPF-03** | ラウンドロビン PDF収集 | **ホスト分散ダウンロード・一時404再試行・CSVロック耐性（`download_r7_reports.py`）**<br>48ソース ラウンドロビンキュー、`HostRateLimiter`（`delay >= 0.35s`）、`retry_on_404`（東京都 CloudFront 一時 404 232件を完全回収）、`--source` 絞込、CSV ロック耐性、単体テスト 9件および `.gitignore`（`Reports/` 除外）を整備 | `download_r7_reports.py`<br>`.gitignore`<br>`testing/test_r7_pipeline.py` | **【完了】 (Drop 29)** |
| **CR-NPF-04** | OCR・名寄せ・DB化 | **全国令和7年分（総務省＋47都道府県選管）PDF の国会議員 ID 名寄せ・DB統合**<br>総務省 `SS20261127`（474団体・326名）＋47都道府県 R7 優先対象 1,720件から国会議員関係 818団体（314名）を名寄せし、非公開/公開 SQLite DB（`political_funds_db.py`）へ統合 | `extract_prefecture_r7.py`<br>`political_funds_db.py`<br>`member_name_db.json` | **【完了】 (Drop 31)** |
| **CR-NPF-05** | 収支・寄附抽出＆UI反映 | **令和7年分 収支検算・(その7)寄附明細抽出・複数年度 JS/UI 切替反映**<br>総務省 R7 474件を `seijishikin_overrides/SS20261127.json`（136件）含む 100% 検算確定（7,965件寄附明細）、都道府県 R7 219件2P検算＋2,584件寄附明細を抽出し、`seijishikin_summary.js` / `seijishikin_donors.js` / `app.js` 複数年度切替に反映 | `extract_seijishikin_donors.py`<br>`seijishikin_overrides/SS20261127.json`<br>`seijishikin_summary.js`<br>`seijishikin_donors.js`<br>`app.js` | **【完了】 (Drop 31)** |

---

### 【Track: Donor-Analytics-And-Privacy-DB】二層SQLite DB（非公開/公開分離）・寄附者統計分析・個人/団体別 寄附先逆引き UI

政治資金収支報告書（その7 寄附の内訳）の寄附者情報を、詳細住所（市区町村以下）を保持する**非公開用 SQLite DB**（`data/private/`・Git除外）と、詳細住所カラムを物理除外した**公開用 SQLite DB**（`data/political_funds_public.db`）および Web 配信用データ（`seijishikin_donors.js`）に厳格分離し、Web 上で政治家全体／政党別／政治家別の寄附者分析（ユニーク人数・平均寄附額・職業割合・都道府県割合）および個人・団体別の寄附先逆引き参照を実現する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-DA-01** | 二層SQLite DB基盤 | **非公開DB・公開DB分離設計 & 詳細住所物理除外エクスポート**<br>`political_funds_db.py` に `donors` / `organization_politician_links` / `income_details` / `expense_details` および集計ビューを整備。詳細住所ベースの匿名名寄せキー（`donor_key`）、都道府県・職業正規化、公開用 DB 作成時における `full_address`/`payer_address`/`payee_address` 物理除外、`data/private/` の `.gitignore` 除外を実装 | `.gitignore`<br>`political_funds_db.py`<br>`data/political_funds_public.db`<br>`seijishikin_donors.js` | **【完了】 (Drop 30)** |
| **CR-DA-02** | R6 寄附明細抽出 | **総務省 R6 441団体 PDF「(その7) 寄附の内訳」自動抽出 & 名寄せ登録**<br>`extract_seijishikin_donors.py` を新設し、`(その8)` 以降スキップのプログレッシブウィンドウ WinRT 描画・OCR（ワード座標＋2行折り返し結合＋誤認識合計/個人上限異常値除外）で `9,735` 件の寄附明細・`4,934` 名寄せ寄附者を抽出 | `extract_seijishikin_donors.py` | **【完了】 (Drop 30)** |
| **CR-DA-03** | 寄附者分析 & 逆引きUI | **全体/政党/政治家別分析・個人/団体逆引き検索・モーダル内訳表示**<br>`index.html`/`app.js`/`style.css` に `#donor-analytics-section`（KPI4カード・職業割合/都道府県割合棒グラフ）、`#donor-lookup-section`（逆引き検索＆議員リンク）、`#member-detail-modal` 寄附者内訳を追加（`escapeHtml` 72箇所・Light/Dark両対応・詳細住所非表示） | `index.html`<br>`app.js`<br>`style.css` | **【完了】 (Drop 30)** |
| **CR-DA-04** | 検証テスト一式 | **DB個人情報除外・抽出パーサー・描画・実ブラウザ検証**<br>`test_political_funds_db.py`（5件）、`test_extract_donors.py`（3件）、`test_render_runtime.js`、Gate 1〜4 および実ブラウザ（Light/Dark/逆引き/モーダル）で検証 | `testing/test_political_funds_db.py`<br>`testing/test_extract_donors.py`<br>`testing/test_render_runtime.js` | **【完了】 (Drop 30)** |

---

### 【Track: Search-Filter-UX】フリーワード検索（漢字・ふりがな）& 出身地フィルタ拡張

議員一覧テーブルの探索性と利便性を向上させる。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-SF-1** | フリーワード検索 | **氏名・ふりがなリアルタイムインクリメンタル検索の実装**<br>データ内に保持されている `furigana` および `name` を対象にした検索インプットを追加し、即時絞り込みを実現 | `index.html`<br>`app.js`<br>`style.css` | 構想 |
| **CR-SF-2** | 出身地フィルタ | **出身地ドロップダウンフィルタ新設 & 棒グラフクリック連動**<br>47都道府県・外国・不明の出身地フィルタを選択可能にし、さらに棒グラフの地域バーをクリックした際にもテーブルが該当地域で自動絞り込まれるインタラクションを追加 | `index.html`<br>`app.js` | **一部完了(Drop 10)**<br>(フィルタ配備済) |
| **CR-SF-3** | ソート項目拡張 | **氏名・会派・学部名のテーブルソート機能新設**<br>個別リストテーブルにおいて、氏名（五十音/漢字順）、会派名、学部名（空欄末尾制御）での昇順・降順ソートを可能にし、回遊性を向上 | `index.html`<br>`app.js` | **完了(Drop 10)** |
| **CR-SF-4** | 性別属性拡張 | **性別（男性/女性）属性の追加 & ソート・フィルタ & サマリー比率表示**<br>Wikipedia/Wikidata より全議員の性別を100%収集し、個別リストへの性別列追加（指定順序配置）、性別フィルタ、性別ソート、サマリー女性比率表示を実装 | `wiki_client.py`<br>`scraper.py`<br>`data.js`<br>`index.html`<br>`app.js` | **完了(Drop 11)** |

---

### 【Track: Analytics-Expansion】属性分析チャートの拡充（学歴・当選回数・年代別）

「国会議員 属性データ可視化ダッシュボード」として、より多面的な統計インサイトを提供する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-AE-1** | 学歴ランキング | **出身大学・学校別の上位ランキング棒グラフ**<br>議員数の多い出身校上位20校の分布と構成比を可視化 | `index.html`<br>`app.js` | 構想 |
| **CR-AE-2** | 世代構成分析 | **年代別（20代〜80代）ヒストグラム & 当選回数別構成比**<br>衆参両院・会派別の世代別分布および当選回数階層（1〜3回、4〜7回、8回以上等）の構成比を表示 | `index.html`<br>`app.js` | 構想 |

---

### 【Track: Political-Funds-OCR-Quality】政治資金収支報告書 OCR精度向上・公的API照合・罫線セル分割基盤

政治資金収支報告書の「寄附の内訳」等において、個人は「氏名・住所・職業」、法人は「名称・主たる事務所の所在地・代表者の氏名」が表形式で記載される特性を踏まえ、公的マスタ照合（ABRジオコーダー・国税庁 法人番号システム Web-API）および OpenCV 罫線抽出による物理セル分割・列別プロンプトの適用可能性（Feasibility）を検証・実装し、OCR 読み取り誤りや隣接列への文字混入を構造的に抑止する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-OQ-01** | 住所正規化（ABRジオコーダー） | **デジタル庁「ABRジオコーダー」によるOCR住所の検証・正規化**<br>デジタル庁の住所正規化ツール「ABRジオコーダー」（`https://github.com/digital-go-jp/abr-geocoder`）を利用し、OCR結果に含まれる自治体名・町字の誤読や表記ゆれを検証・正規化する | `political_funds_db.py`<br>`extract_seijishikin_donors.py` | 構想 |
| **CR-OQ-02** | 法人照合・補正（法人番号API） | **国税庁「法人番号システム Web-API」による商号・所在地照合と読み取り誤り補正**<br>寄附者等が法人（`法人その他の団体` 等）の場合、国税庁「法人番号システム Web-API」を通じて商号および所在地を照合し、OCRによる法人名・所在地の読み取り誤りを補正する | `donor_name_normalizer.py`<br>`political_funds_db.py` | 構想 |
| **CR-OQ-03** | 罫線認識・セル分割【Feasibility調査】 | **OpenCV モルフォロジー変換による罫線抽出とセル切り出しの Feasibility 調査**<br>スキャンPDF（画像）に対し、以下の手順でデータの切れ目を物理的に固定できるか技術検証（Feasibility調査）を行う：<br>1. 画像をグレースケール化および二値化する<br>2. 横長の構造要素（カーネル）で収縮（`erode`）・膨張（`dilate`）を適用し水平線を抽出、縦長の構造要素で垂直線を抽出する<br>3. 抽出した罫線の交点や輪郭（`findContours`）から各セルの矩形座標を算出し、セル単位または行単位で画像を切り出して OCR または Vision モデルへ渡す | `extract_seijishikin_donors.py` | 構想（Feasibility調査予定） |
| **CR-OQ-04** | 列別プロンプト・異常値検出【Feasibility調査】 | **列単位のコンテキスト限定プロンプト適用と異常値検出の Feasibility 調査**<br>罫線で切り出したセルごとに「氏名（または法人名）のみ」「職業のみ」と抽出対象を限定する列別プロンプトを適用して読み取らせることで、隣接列の文字や記号の混入を抑制できるか技術検証（Feasibility調査）を行う | `extract_seijishikin_donors.py` | 構想（Feasibility調査予定） |

---

## 3. 実装済 Drop一覧（Drop 1 〜 Drop 42）

| Drop ID | 完了日 | 施策名 | 主な変更対象 | 到達成果・定量数値 | ステータス |
|:---:|:---:|:---|:---|:---|:---:|
| **Drop 42** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: `v_organization_party_politician_links` 重複排除・関係別分離（1:N / 1:N:N）** | `political_funds_db.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db`<br>`data/csv/organization_party_links.csv`<br>`data/csv/v_organization_party_politician_links.csv`<br>`Drops.md` | `organization_party_links` から `fiscal_year` を撤去して `UNIQUE (org_id, party_id)` 化（`party_link_fiscal_year` 列削除）。`v_organization_party_politician_links` を①`org_party`（`政治団体:政党 = 1:N`・国会議員 `NULL`）、②`org_politician`（`政治団体:国会議員:政党 = 1:N:N`・国会議員と政党 1:1・`GROUP BY org_id, politician_id`）、③`unlinked`（未紐づけ団体）の3系統 `UNION ALL` へ再設計し重複を完全に排除（非公開DB重複 **0件**）。公開CSV `v_organization_party_politician_links.csv` は `2,866行 → 1,555行`（`org_party: 228`, `org_politician: 1,324`, `unlinked: 3`）、非公開CSVは `53,903行`、公開・非公開全18CSVをスキップなしで出力。単体テスト57件・Gate 1〜4 全合格。 | **【完了】** |
| **Drop 41** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: 政治団体×政党×国会議員 統合ビュー（`v_organization_party_politician_links`）& CSV出力** | `political_funds_db.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db`<br>`data/csv/v_organization_party_politician_links.csv`<br>`Drops.md` | 政党・国会議員が未紐づけの政治団体も含めて一望できる統合ビュー `v_organization_party_politician_links`（`organizations` を起点に `organization_party_links`/`parties`・`organization_politician_links`/`politicians` を `LEFT JOIN`）を追加。`data/csv/v_organization_party_politician_links.csv`（2,866行・公開全18ファイル完全出力）およびローカル全件 `data/private/csv/v_organization_party_politician_links.csv`（55,214行・うち未紐づけ43,683行含む）を生成。単体テスト57件・Gate 1〜4 全合格。 | **【完了】** |
| **Drop 40** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: 政党マスタ（`parties`）& 政治団体×政党 紐づけ管理テーブル（`organization_party_links`）新設** | `political_funds_db.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db`<br>`data/csv/parties.csv`<br>`data/csv/organization_party_links.csv`<br>`Drops.md` | 従来存在しなかった「政治団体 ↔ 政党」の紐づけ管理用テーブルとして、`parties`（政党マスタ・公式名・公式HEXカラー保持）および `organization_party_links`（`org_id`, `party_id`, `fiscal_year`, `link_source`, `confidence`, `matched_rule`, `is_verified`）を新設。`sync_organization_party_links()` により①議員紐づけ経由（`politician_link`: 1,713件）、②団体カテゴリ表記（`org_category`: 712件）、③団体名キーワード（`org_name_match`: 8,184件）の3段階で自動紐づけし（`manual`/`is_verified` 保護付）、非公開DBへ **10,609件**、公開DBへ **1,941件**（`parties: 15`）および `data/csv/`（`parties.csv` / `organization_party_links.csv`）を出力。単体テスト57件・Gate 1〜4 全合格。 | **【完了】** |
| **Drop 39** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 人数ベース／金額ベース切替 & デフォルト政党色分け設定** | `index.html`<br>`app.js`<br>`style.css`<br>`testing/test_render_runtime.js`<br>`Drops.md` | `#donor-analytics-section` へ集計基準切替 `#donor-metric-mode`（`count`: 人数ベース（寄附者数） / `amount`: 金額ベース（寄附総額））を追加し、`#donor-party-color-mode` のデフォルトを `color`（あり（政党別色分け））へ変更。`computeDonorAnalytics()`・`renderDonorRatioChart()`・`computeDonorPartyComparison()` が人数比と金額比（`amountByParty` / `partyOrderByAmount` / `amountRatio`）の両方を算出・描画し、`.donor-bar-chart .bar-row` 右値欄を `185px` + `white-space: nowrap` へ拡張して `1,047,053,752円 (55.7%)` 等を1行表示化。下段政党比較カードも `（人数比）` / `（金額比）` に連動。`Gate 1〜4` 全合格および実ブラウザ（Light / Dark 両テーマ・折り返し/見切れ/重なり 0件・コンソールエラー 0件）を検証完了。 | **【完了】** |
| **Drop 38** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 政党別色分け表示トグル（公式政党カラー適用）** | `index.html`<br>`app.js`<br>`style.css`<br>`testing/test_render_runtime.js`<br>`Drops.md` | `#donor-analytics-section` へ `#donor-party-color-mode`（`なし（単色）` / `あり（政党別色分け）`）および `#donor-party-color-legend` を新設。`computeDonorAnalytics()` へ寄附者単位の主寄附政党別内訳（`byParty`）・`partyOrder` を追加し、ユーザー指定の公式政党 HEX パレット（`自民: #3CA324`, `維新: #6FBA2C`, `国民: #F8BC00`, `公明: #F55881`, `立憲: #004098`, `参政: #D85D0F`, `民主改革の会: #1FACE0`, `みらい: #66FFCC`, `共産: #DB001C`, `いのち/れいわ: #E4027E`, `社民: #01A8EC`, `保守: #0A82DC`, `中道: #0073BD`）を `PARTY_COLOR_MAP` に定義。職業別/都道府県別スタック色分け棒グラフ（`background-image: none` で単色グラデーション上書き解消）と下段政党比較カードの上辺アクセント・ドット・ミニバー色を連動させ、`Gate 1〜4` 全合格および実ブラウザ（Light / Dark 両テーマ・11政党カード・職業106/都道府県141セグメント・コンソールエラー 0件）を検証完了。 | **【完了】** |
| **Drop 37** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析の政党（会派）別 横並び傾向比較ビュー追加** | `index.html`<br>`app.js`<br>`style.css`<br>`testing/test_render_runtime.js`<br>`Drops.md` | `#donor-analytics-section` 下部へ `#donor-party-comparison-wrap`（政党別横並び比較カードグリッド）を新設。`computeDonorPartyComparison()` により全11政党・会派の「寄附総額・寄附者数・平均額」「寄附者区分構成スタックバー（個人／法人その他の団体／政治団体）」「主な職業（上位3）」「主な都道府県（上位3）」を集計し、並び順切替（寄附総額／寄附者数／平均寄附額／個人寄附比率）および政党名クリックによる上段グラフ連動ドリルダウンを実装（`BAN-09`/`BAN-10` 準拠）。実ブラウザ検証で判明したカード内金額桁あふれ・重なりを2段メトリクスグリッド（上段全幅: 寄附総額 / 下段2列: 寄附者数・平均額）へ改修し、Light / Dark 両テーマ 11/11 カードで重なり 0件・コンソールエラー 0件、および `Gate 1〜4` 全合格を確認。 | **【完了】** |
| **Drop 36** | **2026-12-03** | **Track [Donor-Analytics-And-Privacy-DB]: `(その7)` OCR列境界キャリブレーション是正・法人類似度クラスタリング統合 & `office_address`/全CSV再出力** | `extract_seijishikin_donors.py`<br>`donor_name_normalizer.py`<br>`political_funds_db.py`<br>`parsers.py`<br>`testing/test_donor_name_normalizer.py`<br>`testing/test_extract_donors.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db`<br>`seijishikin_donors.js`<br>`data/csv/` | 1. **WinRT OCR 1文字トークン列校正 & 差替判定ガード**: `_calibrate_son7_columns()` にて1文字分割見出し（`'住'`+`'所'`, `'職'`+`'業'`, `'備'`+`'考'`, `y<=0.218` の `'都'`+`'道'/'府'/'県'`）を検出するよう修正し、都道府県欠落と職業先頭文字の住所混入を解消。`deduplicate_amended_son7_pages()` へ名称文字集合一致率（`>=40%`）ガードを追加し、毎月定額引落寄附の誤削除（+2,708件）を復元（全534件再パースで `income_details = 24,431` 件）。`CITY_TO_PREF`（多摩・神奈川主要市）も拡充。<br>2. **法人・政治団体の複合類似度クラスタリング & `office_address` 出力**: `cluster_and_merge_donors_by_similarity()`（Union-Find 異県ブリッジ防止＆汎用欠損名ガード付）で `409` クラスタ統合・重複 `1,142` 件削減（異県マージ 0件）。公開DB/CSVへ法人・政治団体のみの `office_address`（個人は空文字非公開維持）を追加し、`data/csv/` 全15ファイル・`data/private/csv/` 全15ファイルを更新。単体テスト56件・Gate 1〜4 全合格。 | **【完了】** |
| **Drop 35** | **2026-12-02** | **Track [Donor-Analytics-And-Privacy-DB]: 収支報告書 表紙「(その1)」OCR による政治団体マスタ 7 区分判定・登録** | `classify_org_categories.py`<br>`political_funds_db.py`<br>`testing/test_classify_org_categories.py`<br>`data/political_funds_public.db`<br>`Drops.md` | 1. **表紙 `(その1)` 7区分判定パイプライン (`classify_org_categories.py`)**: 収支報告書表紙を `1800px` で WinRT 描画・OCR し、チェックボックス記号（`■`/`☑`/`回`/`ロ` 欠落検出）＋ Pillow チェックボックス内黒画素密度（相対比較）＋ X 空白/チェック記号による 2 段サブカラム分離を組み合わせ、指定 7 区分（`政党` / `政党の支部` / `政治資金団体` / `政治資金規正法第18条の2第1項の規定による政治団体` / `資金管理団体` / `国会議員関係政治団体` / `その他の政治団体`）を判定する仕組みを構築。<br>2. **マスタ一括登録 (`update_organization_categories`) & 実績**: 総務省 R7 全 **2,791 団体** を判定・登録（`政党: 21`, `政党の支部: 124`, `政治資金団体: 41`, `政治資金規正法第18条の2第1項の規定による政治団体: 375`, `資金管理団体: 492`, `国会議員関係政治団体: 144`, `その他の政治団体: 1,594`）し、公開 DB へ反映。全単体テスト 44 件・`Gate 1〜4` 全合格。 | **【完了】** |
| **Drop 34** | **2026-12-02** | **Track [Donor-Analytics-And-Privacy-DB]: 寄附・交付金 収支突合DB基盤整備（`(その13)` vs `(その15)` 突合 & `v_org_fund_flows` 統合ビュー）** | `political_funds_db.py`<br>`extract_expense_grants.py`<br>`testing/test_expense_grants.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db`<br>`Drops.md` | 1. **DB スキーマ・マイグレーション＆統合ビュー整備**: `political_funds_db.py` の `reports` へ `grant_expense_total` / `grant_expense_itemized_total` / `grant_expense_other_total` / `grant_reconcile_status`、`expense_details` へ `recipient_type` / `recipient_org_id` / `is_other_aggregate` を非破壊追加（`_ensure_schema_migrations`）。突合ビュー `v_grant_reconciliation`（`grant_diff` 算出）および将来の資金フロー可視化向け `v_org_fund_flows`（収入・支出統合ビュー）を新設し、公開 DB エクスポート時も `payee_address` を物理除外。<br>2. **`(その13)` / `(その15)` 抽出・突合パイプライン (`extract_expense_grants.py`)**: 組織活動費・調査研究費等の他区分 `(その15)` を厳密除外しつつ、寄附・交付金明細および「その他の寄附・交付金（明細記載基準未満）」集約行を抽出・突合する再開可能パイプラインを実装。実 PDF スモークテスト（`日本看護連盟`）で **`556,769,720円` 完全突合（`grant_diff = 0`, `exact`）** を達成し、総務省 R7 先行 200 団体バッチから `2,769` 件の寄附・交付金明細を抽出（公開 DB `7.79 MB`）。単体テスト 37 件および `Gate 1〜4` 全合格。 | **【完了】** |
| **Drop 33** | **2026-12-02** | **Track [UI-UX]: サマリー・個別リスト・寄附者分析・寄附先参照の4タブ統合（ヘッダー直下配置）** | `index.html`<br>`app.js`<br>`style.css`<br>`testing/test_render_runtime.js`<br>`Drops.md` | ヘッダー（「国会議員 属性データ可視化ダッシュボード」）直下へ `#data-tabs-bar`（`role="tablist"` / WAI-ARIA `aria-selected` / `ArrowLeft`/`ArrowRight` キー対応）を配置し、「サマリー・統計（`#summary-tab-panel`：年齢サマリー・会派別・出身地別・年代別）」「議員 個別リスト（`#members-section`）」「政治資金 寄附者分析（`#donor-analytics-section`）」「寄附者（個人・団体）別 寄附先参照（`#donor-lookup-section`）」を4タブで切替表示する UI を実装し、縦スクロール長を大幅圧縮。標準 Slate & Blue トークン（Light / Dark 両対応）および `Gate 1〜4` 完全合格。 | **【完了】** |
| **Drop 32** | **2026-12-02** | **Track [Donor-Analytics-And-Privacy-DB]: 寄附明細 OCR 誤抽出根絶（横展開是正）& 寄附者別参照 1団体1行化＋寄附先詳細モーダル新設** | `extract_seijishikin_donors.py`<br>`index.html`<br>`app.js`<br>`style.css`<br>`data/political_funds_public.db`<br>`seijishikin_donors.js`<br>`testing/test_extract_donors.py`<br>`testing/test_render_runtime.js`<br>`Drops.md` | 1. **スキャナ文字化けテキスト層誤読・ドット枠境界ズレの根絶**: `102455_0026.pdf`（俊風会）において縦罫線が数字間に `I`/`i` として埋め込まれ `日本看護連盟 = 2,151,001,010円` と誤認されていた不具合に対し、`is_garbled_scanner_text()`（R6 `1件`・R7総務省 `15件`・R7都道府県 `1件` を画像 OCR へ自動フォールバック）、`_calibrate_son7_columns()` 動的境界補正＋`_parse_amount()` ドット枠 `ー` 正規化（`104010_0017.pdf` / `100390_0023.pdf` 等救済）、`deduplicate_amended_son7_pages()`（斜線訂正ページ重複除去：`103780_0021.pdf` 等）、検算済み `income_current_year` 上限ガードを実装。再抽出の結果、DB 全 `21,710件` 中の超過異常値を 0件化し、`日本看護連盟 → 俊風会` を `2,250,000円（25万円×9回）` へ是正（公開 DB `7.10 MB`・`seijishikin_donors.js` `4.18 MB`、`令和7年: 7,443者`、`令和6年: 5,294者`）。<br>2. **1団体1行化＋寄附先詳細モーダル新設**: `#donor-lookup-table` からインラインチップを撤去して1団体1行（`寄附先政党数` / `寄附先議員数` 列）へスリム化し、寄附者名クリックで政党別・政治家別寄附先一覧を表示する `#donor-detail-modal`（`openDonorModal` / `closeDonorModal`、議員詳細モーダル連動）を新設。全単体テスト・Gate 1〜4 全合格。 | **【完了】** |
| **Drop 31** | **2026-12-02** | **Track [Nationwide-Political-Funds-R7]: 令和7年分 全国・都道府県 政治資金データベース構築＆複数年度可視化統合** | `political_funds_db.py`<br>`extract_seijishikin_donors.py`<br>`extract_prefecture_r7.py`<br>`app.js`<br>`seijishikin_overrides/SS20261127.json`<br>`seijishikin_member_map.json`<br>`seijishikin_member_map.csv`<br>`seijishikin_summary.js`<br>`seijishikin_donors.js`<br>`data/political_funds_public.db`<br>`testing/test_political_funds_db.py`<br>`testing/test_render_runtime.js`<br>`testing/test_prefecture_r7.py`<br>`Drops.md` | 3段階計画で令和7年分（2025年）データベースを構築：<br>① **Stage 1（全国一覧台帳＆公開DB軽量化）**: `2025_download_list.csv` `54,283`件を非公開 DB へ取込（`organizations: 53,771`, `reports: 54,348`）。公開 DB 抽出に `linked_or_parsed_only=True` を導入。<br>② **Stage 2（総務省 R7 100%検算＋寄附明細＆複数年度対応）**: `SS20261127` 全 665件中 `474`団体（`326`名）を紐づけ、`SS20261127.json`（136件目視訂正）と合わせて **474/474件 100% 会計恒等式検算確定**（`exact: 285`, `exact_zero_inferred: 46`, `manual_verified: 136`, `exact_cross_variant: 7`）。`(その7)` 1,526ページから R7 総務省寄附明細 `7,965`件（`153`団体）を抽出し、`seijishikin_summary.js`・`seijishikin_donors.js`・`app.js` を `令和7年` / `令和6年` 複数年度切替に対応。<br>③ **Stage 3（47都道府県 R7 抽出統合）**: `extract_prefecture_r7.py` により都道府県優先対象 `1,720`件を走査し、国会議員関係 **`818`団体（ユニーク `314`名）**を同定（2P収支検算確定 `219`件・`(その7)` `681`ページから R7 都道府県寄附明細 **`2,584`件**［`116`団体］を抽出）。<br>④ **最終データベース実績**: 公開 DB `data/political_funds_public.db`（`6.14 MB`・詳細住所カラム物理除外確認済：`organizations: 1,322`, `organization_politician_links: 1,733`, `reports: 1,741`, `donors: 9,826`, `income_details: 20,284`, 48ソース網羅）、`seijishikin_donors.js`（`3.19 MB`、`令和7年: 5,154者 / 5,184件`、`令和6年: 4,932者 / 4,948件`）。単体テスト 47件および Gate 1〜4 全合格。 | **【完了】** |
| **Drop 30** | **2026-12-01** | **Track [Donor-Analytics-And-Privacy-DB]: 二層SQLite DB（非公開/公開分離）・寄附明細抽出・寄附者分析＆個人/団体別逆引きUI** | `.gitignore`<br>`political_funds_db.py`<br>`extract_seijishikin_donors.py`<br>`data/political_funds_public.db`<br>`seijishikin_donors.js`<br>`index.html`<br>`app.js`<br>`style.css`<br>`testing/test_political_funds_db.py`<br>`testing/test_extract_donors.py`<br>`testing/test_render_runtime.js`<br>`Drops.md` | 詳細住所保持の非公開 DB（`data/private/political_funds_private.db`, `3.62 MB`, `.gitignore` 除外）と詳細住所カラム物理除外の公開 DB（`data/political_funds_public.db`, `3.01 MB`）＋ `seijishikin_donors.js`（`1.02 MB`）の二層運用を確立。総務省 R6 441 団体の「(その7) 寄附の内訳」1,469ページから寄附明細 `9,735` 件・ユニーク寄附者 `4,932` 者（`個人: 4,027`, `政治団体: 454`, `法人その他の団体: 451`・総額 `1,472,704,909円`・平均 `298,602円`・対象 `146` 名）を抽出。Web 上に政治家全体/政党別/政治家別分析（ユニーク人数・平均寄附額・職業割合・都道府県割合）・個人/団体別寄附先逆引き検索・モーダル内訳を実装（詳細住所非表示・`escapeHtml` 72箇所・Dark対応）。単体テスト 42件・Gate 1〜4・実ブラウザ検証全合格。 | **【完了】** |
| **Drop 29** | **2026-12-01** | **Track [Nationwide-Political-Funds-R7]: 全国（総務省＋47都道府県）令和7年分 政治資金収支報告書 PDF 収集パイプライン構築・全件取得完了** | `.gitignore`<br>`build_r7_download_list.py`<br>`audit_existing_reports.py`<br>`download_r7_reports.py`<br>`testing/test_r7_pipeline.py`<br>`DROPS.md` | 総務省（`SS20261127`）＋全47都道府県選管の 48ソースからエラー 0件でユニーク URL `54,283` 件の一覧（`2025_download_list.csv`）を生成。既存ファイル精査で過年度報告書 `383` 件を `Reports/2019`〜`2024` へ移動、対象外・破損 `125` 件を削除し `2025_全国_` 2,799件を `2025_総務省_` へ正規化。ラウンドロビン DL＋東京都 CloudFront 一時 HTTP 404 再試行（232件完全回収）により、一覧 `54,283` 件中 **`54,281` 件（`99.996%`）を取得完了**（未取得 2件は対応不要の神奈川リンク切れ 1・鳥取非報告書 1）、`Reports/2025` 計 `54,885` 件。`test_r7_pipeline.py`（9件）含む `unittest` 全件および `run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 28** | **2026-11-28** | **Track [UI-Wide-And-Annual-Funds]: 13列見切れ解消（ワイドレイアウト）& 次年度URL連携・複数年度切替対応・性別データ精査是正** | `style.css`<br>`index.html`<br>`app.js`<br>`data.js`<br>`wiki_client.py`<br>`update_seijishikin_year.py`<br>`download_seijishikin.py`<br>`map_seijishikin_members.py`<br>`extract_seijishikin_finance.py`<br>`seijishikin_overrides/SS20251128.json`<br>`seijishikin_summary.js`<br>`docs/seijishikin-annual-update.md`<br>`testing/test_seijishikin.py`<br>`testing/test_render_runtime.js`<br>`AGENTS.md`<br>`README.md`<br>`Drops.md` | `.header-container`/`.container` を `1520px` へ拡張し、`#members-table` の余白・文字サイズ・短い属性列の `white-space: nowrap` 最適化により 13列の見切れ・縦文字折り返しを解消（実ブラウザ `1440px`/`1520px` で横スクロールゼロ検証）。令和6年分 138件オーバーライド外出し、公開ID・年度引数化、複数年度スキーマ対応 `seijishikin_summary.js`、一括更新 CLI `update_seijishikin_year.py`、未確定レビューシート出力、年度切替 UI、手順書を配備。さらに全712名 Wikidata `P21` 横展開監査により、Wikipedia 曖昧さ回避ページ起因の性別誤判定 4名（`215 鈴木 貴子`・`122 金子 恵美`・`466 青木 愛`・`564 小林 さやか`）を `女性` へ是正し、`wiki_client.py` へ `redirects=1` ＋ `(政治家)` 再試行再発防止ガードを実装。`test_seijishikin.py`（26件）・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 27** | **2026-11-28** | **Track [UI-Political-Funds-List]: 政治団体名・令和6年収支額抽出・個別リスト合算表示・ポップアップ内訳表示** | `extract_seijishikin_finance.py`<br>`seijishikin_summary.js`<br>`seijishikin_member_map.json`<br>`seijishikin_member_map.csv`<br>`index.html`<br>`app.js`<br>`style.css`<br>`testing/test_seijishikin.py`<br>`testing/test_render_runtime.js`<br>`README.md`<br>`Drops.md` | 紐づけ済 441 団体（299 名）の収支報告書 PDF 2ページ目（「収支の総括表」）等から令和6年「本年の収入額」「支出総額」を全件抽出・2つの会計恒等式により **441/441 件 100% 検算確定**（`exact`: 261, `manual_verified`: 138, `exact_zero_inferred`: 25, `exact_cross_variant`: 17、`partial`/`unverified` 0 件）。`seijishikin_summary.js`（`matched_member_count: 299`, `matched_org_count: 441`）をアトミック生成し、個別リストを 10列→13列（`政治団体`, `R6収入額`, `R6支出額`）へ拡張。複数団体保有議員（112 名）の団体名改行並記＋合算額表示、金額ソート時の未該当 `-` 末尾固定、詳細ポップアップ内での団体別収支テーブル・`合計` 行・総務省 PDF 直リンク表示（Light/Dark 両対応）を実装。`run_test_suite.py`（Gate 1〜4）・`test_seijishikin.py`（22 件）全件合格。 | **【完了】** |
| **Drop 26** | **2026-11-28** | **Track [UI-Birthplace-Chart]: 出身地別グラフのデフォルト地域順化・「日本国外」表現統一・「不明」非表示化** | `index.html`<br>`app.js`<br>`parsers.py`<br>`data.js`<br>`test_parsers.py`<br>`testing/test_birthplace_chart.js`<br>`AGENTS.md`<br>`README.md`<br>`Drops.md` | 出身地別棒グラフ（`#birthplace-sort`）のデフォルト並び順を `geo`（地域順：北海道〜沖縄・日本国外）へ変更。出身地属性・パーサー（`extract_birthplace`）・既存 `data.js` 4件および UI 全体の「外国」表記を「日本国外」へ統一（`normalizeBirthplace` による後方互換正規化を実装）。棒グラフ・フィルタ・`PREFECTURE_ORDER`（48区分）から「不明」（0件）を除外。`test_birthplace_chart.js`（デフォルト地域順・`all` 48行・`外国`/`不明` 非表示検証）および `run_test_suite.py`（Gate 1〜4）・`test_seijishikin.py`（15件）全件合格。 | **【完了】** |
| **Drop 25** | **2026-11-28** | **Track [UI-Member-Modal]: 議員詳細ポップアップ実装・外部リンクアイコン維持・一覧から学部名削除** | `index.html`<br>`app.js`<br>`style.css`<br>`testing/test_render_runtime.js`<br>`testing/run_test_suite.py`<br>`Drops.md`<br>`README.md` | 一覧テーブルから「学部名」列を削除（11列→10列）。氏名クリックで詳細ポップアップモーダル（`#member-detail-modal`：ふりがな・学部名を含む全10項目・Wikipedia出典色分け維持）を表示し、公式プロフィール外部リンク（`🔗`）を分離維持。属性フォーマット関数 `formatMemberAttributes()` の共通化によるコード重複解消。Light/Dark 両テーマ対応、`run_test_suite.py`（Gate 1〜4）・`test_render_runtime.js`・`test_seijishikin.py` 全件合格。 | **【完了】** |
| **Drop 24** | **2026-11-28** | **Track [Political-Funds-Data]: 総務省 収支報告書 PDF 取得・名寄せマスターDB構築・OCR ID紐づけ** | `.gitignore`<br>`member_name_db.py`<br>`member_name_db.json`<br>`download_seijishikin.py`<br>`map_seijishikin_members.py`<br>`seijishikin_member_map.json`<br>`seijishikin_member_map.csv`<br>`testing/test_seijishikin.py`<br>`README.md`<br>`Drops.md` | 総務省 SS20251128 国会議員関係政治団体 PDF 全 672 件取得（失敗 0 件、`seijishikin_reports/` は `.gitignore` 除外済）。名寄せ DB (`member_name_db.json`) へ 712 名・24 名の戸籍名/通称名 `aliases`・3,895 キー登録。PDF 1枚目 WinRT OCR 照合（`exact`: 556 件 / 82.7%, `partial`: 66 件 / 9.8%, 計 92.6%）および ID 紐づけ完了（紐づけ済 441 件・ユニーク 299 名、内 `matched_official_name`: 388, `matched_alias`: 39, `matched_variant_name`: 13, `matched_pdf_ocr_override`: 1［`103520_0055.pdf` → `611 辻元 清美`］、未該当 231 件）。`test_seijishikin.py` 15 件 OK・`run_test_suite.py` Gate 1〜4 全 PASS。 | **【完了】** |
| **Drop 23** | **2026-11-20** | **Track [Security-ZAP-DAST]: 脆弱性スキャン（OWASP ZAP DAST）パイプライン配備 & セキュリティ防御強化** | `.github/workflows/zap-dast.yml`<br>`.zap/evaluate_zap_report.py`<br>`.zap/rules.tsv`<br>`.zap/.gitignore`<br>`docs/security-scan.md`<br>`scripts/`<br>`README.md`<br>`Drops.md` | OWASP ZAP DAST 自動スキャンワークフロー（PR/push: baseline, 週次: full）新設、High リスク 0 件のゲート通過判定、非ローカル URL スキャン拒否安全ガード（`--validate-target`）、静的ホスティング向けルール制御（`rules.tsv` によるノイズ除外および CSP/SRI 等の WARN 管理）、ローカル Docker 再現スクリプト（PowerShell/Bash）および詳細仕様書（`docs/security-scan.md`）配備、`BAN-10`（`escapeHtml` 網羅適用）と連携した多層防御の確立、`test_zap_config.py` 合格。 | **【完了】** |
| **Drop 22** | **2026-11-18** | **Track [Design-Harness]: 統合デザインハーネス準拠改修 & Design Quality Gate 統合テスト配備** | `style.css`<br>`index.html`<br>`app.js`<br>`testing/run_test_suite.py` | `Design.md` 準拠の標準 Slate & Blue トークン体系への移行、`[data-theme="dark"]` & テーマ切替ボタン（`localStorage` 永続化）、Sticky グラスモーフィズムヘッダー、初期ソート（`id` 昇順）・ヘッダー（`ID ▲`）の100%一致、件数ステータスバーのテーブル直上配置、0件選択肢除外（`BAN-02`）、全動的埋め込みへの `escapeHtml` 適用（`BAN-10`）、4段階品質ゲートを検証する `testing/run_test_suite.py` の配備（Gate 1〜4 完全合格）。 | **【完了】** |
| **Drop 21** | **ローカルサーバー自動起動スクリプト (`start.bat`) 配備 & ポート 8007/8057 統合** | **2026-11-08** | 全プロジェクトポート規約準拠の `start.bat` 新設、ポート 8007/8057 自動探索、多重起動防止、状態記録ファイル (`.server_port`, `.server_pid`) の配備および `README.md` 更新。 |
| **Drop 20** | **リファクタリングPhase 3（バックエンドモジュール分離 & 回帰テスト基盤）** | **2026-11-07** | `scraper.py` から `parsers.py`（属性抽出正規化）および `storage.py`（アトミック保存・退避復元）を分離し、`test_parsers.py`（21ケース）を新設。 |
| **Drop 19** | 2026-11-07 | **Track [Refactoring] (Phase 2): フロントエンド共通化・一覧描画高速化・サニタイズ** | `app.js` | 出身地別・年代別棒グラフ描画ロジックの汎用コンポーネント化（`renderBarChartRows` 新設・約150行の重複排除）、一覧テーブル・会派テーブル描画の `DocumentFragment` 一括挿入によるリフロー削減・高速化、`escapeHtml` サニタイズ関数の配備 | **【完了】** |
| **Drop 18** | 2026-11-07 | **Track [Refactoring] (Phase 1): バグ解消・初期ソートUI同期・CSS重複排除・コード衛生化** | `scraper.py`, `app.js`, `style.css`, `AGENTS.md`, `README.md` | `scraper.py` の `kanji_to_int` 二重定義解消（4桁漢数字対応に一本化）、初期ソート（年齢降順）とヘッダー表示（`年齢 ▼`）のUI同期、`style.css` のチャート共通スタイル一本化（約70行削減）、旧コメント修正および `AGENTS.md` リネーム反映 | **【完了】** |
| **Drop 17** | 2026-10-23 | **Track [UI-Theme]: Wikipedia補完情報のフォント色および凡例のオレンジ色化** | `style.css`, `index.html`, `Agent.md`, `README.md` | Wikipedia/Wikidata 由来の補完データ（生年月日の月日・性別・出身地・出身校）の文字色（`.source-wiki`）および凡例バッジ色を青色から視認性に優れたオレンジ色（`#c2410c` / `#ea580c`）へ変更 | **【完了】** |
| **Drop 16** | 2026-10-22 | **Track [Dynamic-Age]: 年齢計算基準日およびヘッダー表示の「当日時点」リアルタイム化** | `app.js`, `Agent.md`, `README.md` | 年齢基準日を固定の「当年1月1日時点」からアクセス時の「当日時点」へ移行、ヘッダーに「年齢基準日: YYYY年M月D日時点」と当日日付を表示、誕生日を迎えた議員の満年齢・平均・中央値・年代分布を即時自動反映 | **【完了】** |
| **Drop 15** | 2026-10-22 | **Track [Analytics-Expansion]: 出身地別棒グラフ 男女色分け表示 & 地域別女性比率可視化** | `index.html`, `app.js`, `style.css` | 出身地別グラフへの性別表示（色分けあり/なし切替）、男性・女性スタックバー＋凡例、地域別女性比率バッジ常時表示、女性比率順ソート（降順/昇順）、トラック右端整列グリッドを配備 | **【完了】** |
| **Drop 14** | 2026-10-21 | **Track [Analytics-Expansion]: 年代別棒グラフ追加 & 性別色分け表示・年代別女性比率可視化** | `index.html`, `app.js`, `style.css` | 20代〜80代の各世代棒グラフ（全712名完全対応）、年代別女性比率バッジ（単色/色分け共通）、女性比率順ソート（降順/昇順）、性別の色分け表示（スタックバー＋凡例）と色分けなし（単色バー）の切替UIを新設 | **【完了】** |
| **Drop 13** | 2026-10-21 | **Track [Secondary-Source-Wikipedia] (Part 3): 旧手動保護33名のWikipedia補完精査** | `wiki_client.py`, `data.js` | 旧manualLock33名全件精査、若林健太氏（長野県・1/11）および他14名（計15名）の属性（日・月日・生年月日・出身校）をWikipediaから安全補完 | **【完了】** |
| **Drop 12** | 2026-10-21 | **Track [Data-Integrity]: manualLock 完全撤廃 & インテリジェントマージ自動ガード化** | `scraper.py`, `data.js`, `Agent.md`, `README.md` | 33名全員の公式Web抽出差分ゼロ確認、`manualLock: true` 完全撤廃（0件化）、再クロール時にも二次ソース補完属性（性別・月日・出身地）を完全自動継承するインテリジェントマージ配備 | **【完了】** |
| **Drop 11** | 2026-10-21 | **Track [Attribute-Expansion]: 性別属性追加 & 指定列順UI・ソート・フィルタ・比率表示** | `wiki_client.py`, `scraper.py`, `data.js`, `index.html`, `app.js` | Wikipedia/Wikidataより全712名の性別100%特定（男性574/女性138）、指定列順（ID〜年齢・性別・出身地〜学部名）配備、性別ソート・フィルタ・女性比率サマリー（衆14.2%/参29.1%）実装 | **【完了】** |
| **Drop 10** | 2026-10-21 | **Track [UI-UX]: 出身地フィルタ新設 & 氏名・会派・学部名ソート拡張** | `index.html`, `app.js` | 個別リストへの出身地（地域順49区分・人数表示）フィルタ新設、氏名・会派・学部名（未設定末尾制御）ソート実装、全項目連動検証完了 | **【完了】** |
| **Drop 9** | 2026-10-21 | **Track [Secondary-Source-Wikipedia] (Part 2)**<br>(生年月日月日補完 & 生年通常色維持・月日色分けUI) | `wiki_client.py`, `scraper.py`, `app.js`, `index.html`, `data.js`, `Agent.md` | 生年月日の月日・日補完（年・月一致バリデーション）、生年の通常色維持＋補完月日（日）のみ青色フォント表示UI実装、手動保護33名完全堅持 | **【完了】** |
| **Drop 1** | 2026-08-16 | **初期基盤構築**<br>(衆参全712名データ収集・Web可視化) | `scraper.py`, `index.html`, `app.js`, `style.css` | 衆議院465名・参議院247名（計712名）の生年月（日）データ取得基盤、年齢サマリー、会派別データ、全議員ソート・絞り込みテーブル構築、テスト取得（`-t`）・復元（`-r`）実装 | 【完了】 |
| **Drop 2** | 2026-08-16 | **パーサー強化 & 個別ID更新機能**<br>(生年月日パーサー改修・`-i` オプション) | `scraper.py` | 指定IDピンポイント再取得（`-i` / `--id`）新設、生年のみ表記（「1965年」等）・和暦西暦併記・漢数字パース対応（ID 649, 065 等）、25歳未満誤判定の解消 | 【完了】 |
| **Drop 3** | 2026-08-16 | **出身地データ可視化 & 出身地特定強化**<br>(出身地別棒グラフ・市区町村辞書・不明精査) | `scraper.py`, `index.html`, `app.js`, `style.css` | 出身地別棒グラフ（議院別・ソート・表示モード切替）新設、市区町村逆引き（`CITY_TO_PREF`）・都府県省略対応、出身地「不明/外国」37名の全件精査により14名の国内都道府県を特定 | 【完了】 |
| **Drop 4** | 2026-08-16 | **属性抽出拡張 & 出身校パーサー正規化**<br>(当選回数取得・1/1基準日・学歴クレンジング) | `scraper.py`, `index.html`, `app.js` | 当選回数（`elections`）取得・ソート対応、年齢計算基準日の「当年1月1日時点」統一、出身校フィルタ（所属人数順）新設、大学略称展開・旧字体統一・接頭辞除去・現校名括弧書き対応・教職除外（延べ80名超正常化） | 【完了】 |
| **Drop 5** | 2026-10-04 | **公開基盤整備 & 名称・出典改訂**<br>(GitHub Pages・人口統計資料集2024・名称変更) | `index.html`, `README.md`, Git リポジトリ | GitHub リポジトリ開設 & GitHub Pages 公開、日本国民参考データの国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8（平均48.2歳・中央値49.4歳）同期、システム名称の「国会議員 属性データ可視化ダッシュボード」変更 | 【完了】 |
| **Drop 6** | 2026-10-18 | **開発運用規約整備**<br>(`Drops.md`・`Agent.md` 策定 & `GLOBAL_RULES.md` 連携) | `Drops.md`, `Agent.md` | `GLOBAL_RULES.md` §3-7 に完全準拠した `Drops.md`（標準4大構成）の新設、共通規範を `GLOBAL_RULES.md` へ完全委譲しプロジェクト固有ドメイン規約に特化した `Agent.md` の新設 | 【完了】 |
| **Drop 7** | 2026-10-18 | **Track [Data-Integrity]**<br>(`data.js`一本化・手動保護・アトミック保存・衛生化) | `scraper.py`, `app.js`, `data.js`, `.gitignore`, `README.md`, `Agent.md` | 33名の手動修正レコード `manualLock: true` 保護、`data.json` 廃止と `data.js` への一本化（重複600KB+削減）、一時ファイルアトミック置換（`os.replace`）、退避ファイルGit除外、標準Chrome 128ヘッダー適用 | 【完了】 |
| **Drop 8** | 2026-10-21 | **Track [Secondary-Source-Wikipedia]**<br>(Wikipedia/Wikidata 二次ソース連携・欠損補完) | `wiki_client.py`, `test_wiki_client.py`, `scraper.py`, `data.js`, `Agent.md`, `README.md` | Wikipedia/Wikidata 公認二次ソース連携クライアント新設、公式障害時自動フォールバックおよび欠損補完（`--wiki-enrich`）実装、公式記載なしの出身地「不明」21名・生年月日2名を全件解決、手動保護33名完全堅持 | **【完了】** |

---

## 4. アーカイブ：実装済み一覧（詳細）

### 【Drop 30】Track [Donor-Analytics-And-Privacy-DB]: 二層SQLite DB（非公開/公開分離）・寄附明細抽出・寄附者分析＆個人/団体別逆引きUI（2026-12-01）
- **背景・課題**: `political_funds_colab_pipeline.py` のスキーマを発展させ、政治団体×国会議員の紐づけおよび収入・支出管理を行う SQLite DB を整備するとともに、Web ダッシュボード上で「政治家全体・政党ごと・政治家ごとの寄附者人数・平均寄附額・職業割合・都道府県割合」と「個人・団体ごとの政党別/政治家別寄附逆引き」を可視化することが求められた。あわせて個人情報保護のため、詳細住所（市区町村以下）は非公開用 DB のみに保持し、公開用 DB および Web サイトには一切露出させない仕組みが必要であった。
- **技術的変更内容**:
  1. **二層 SQLite DB 設計 & プライバシー物理分離（`political_funds_db.py`, `.gitignore`）**:
     - `.gitignore` へ `data/private/` を追加し、旧単一 `data/political_funds.db` を削除。非公開用 DB（`data/private/political_funds_private.db`）と公開用 DB（`data/political_funds_public.db`）へ分離。
     - `donors` テーブル・`organization_politician_links`（多対多）・`v_donor_politician_totals`・`v_politician_donor_stats` を追加し、詳細住所ベースの SHA-256 匿名キー `make_donor_key()` により同姓同名×別住所を厳密分離しつつ複数回寄附を名寄せ統合。
     - `normalize_prefecture_from_address()` および `normalize_occupation()`（会社役員・会社員・医師・医療・弁護士・士業・団体役員・職員・自営業・個人事業・公務員・議員・農林水産業・無職等）を実装。
     - `export_public_db()` で `full_address`/`payer_address`/`payee_address` カラムを公開用 DB のテーブル定義から物理除外し、`export_donors_js()` で詳細住所非含有の `seijishikin_donors.js` をアトミック生成。
  2. **総務省 R6 441団体「(その7) 寄附の内訳」抽出パイプライン（`extract_seijishikin_donors.py`）**:
     - `pypdf` テキスト抽出＋プログレッシブウィンドウ WinRT ページ描画/OCR（`(その8)` 以降到達で後続ページを打ち切る高速スキャン）および増分キャッシュ `donors_ocr_cache.json` を実装。
     - 列 X 座標自動キャリブレーション＋行アンカーベース結合（上下2行折り返し住所統合・和文不要空白除去・`この頁の小計`/誤認識 `ロ 計`/個人上限異常値除外）により、441団体 1,469ページから `9,735` 件の寄附明細を抽出。
  3. **寄附者分析・逆引き・モーダル連動 UI（`index.html`, `app.js`, `style.css`）**:
     - `#donor-analytics-section`（政治家全体/政党ごと/政治家ごと・寄附者区分フィルタ、KPI 4カード、職業割合・都道府県割合横棒グラフ）および `#donor-lookup-section`（検索・区分・ソート・政党別/政治家別寄附チップ＋クリック連動モーダル・100件単位ロードモア）を実装。
     - `openMemberModal` 内 `buildModalDonorSection()` に当該議員のユニーク寄附者数・平均寄附額・職業/都道府県上位割合・上位寄附者一覧（都道府県・職業のみ、詳細住所非表示）を追加し、`escapeHtml()`（72箇所）と Slate & Blue Dark テーマを完全適用。
- **定量成果**: 非公開 DB `3,796,992 bytes`（`donors: 4,934`, `income_details: 9,735`）、公開 DB `3,158,016 bytes`（詳細住所カラム 0件）、`seijishikin_donors.js` `1,073,403 bytes`（公開寄附者 `4,932` 者 / 集計対象 `146` 議員 / 総額 `1,472,704,909円` / 平均 `298,602円`）。単体テスト（`test_political_funds_db.py` 5件, `test_extract_donors.py` 3件, `test_r7_pipeline.py` 9件, `test_seijishikin.py` 26件 = 計43件）および `run_test_suite.py`（Gate 1〜4）全合格、実ブラウザ（Light/Dark/逆引き/モーダル）正常確認完了。

### 【Drop 29】Track [Nationwide-Political-Funds-R7]: 全国（総務省＋47都道府県）令和7年分 政治資金収支報告書 PDF 収集パイプライン構築・全件取得完了（2026-12-01）
- **背景・課題**: これまで `seijishikin_reports/` で扱っていた総務大臣届出分に加え、全国の都道府県選挙管理委員会が公表する令和7年（2025年）分政治資金収支報告書 PDF を網羅的にローカル（`Reports/2025/`）へ収集し、今後 `Giin` ダッシュボードへデータ反映するための基盤整備が求められた。既存の暫定取得ディレクトリ（`Reports/2025`）には過年度（令和6年分以前）報告書・概要資料・破損ファイル・命名揺れ（`2025_全国_*.pdf`）が混在しており、正確な一覧作成、既存資産の整理・再利用、およびサーバー負荷を抑えたラウンドロビン収集が必要であった。
- **技術的変更内容**:
  1. **全国 48 ソース URL 一覧生成 & 既存照合（`build_r7_download_list.py`）**:
     - `R7_Pages.csv`（47都道府県）の `DIRECT` / `HOP1` / `KVIEWER`（岩手県 REST API ＋ `/public/file/download/`）および総務省 `SS20261127`（`SF`/`SL`/`SC`/`SS`/`SO`/`SG` 138サブページ）の計48ソースに対応。
     - 北海道14支所2ホップポータル、東京都 Liferay `/documents/d/senkyo/` PDF 拡張子なしリンク、佐賀県 `title_prefix` 部分一致、PDF 容量サフィックス除去を実装し、重複除外後のユニーク URL `54,283` 件を `Reports/2025_download_list.csv`（旧 Colab 版はバックアップ退避）へアトミック出力。既存の `2025_全国_*.pdf` 2,799件は `2025_総務省_*.pdf` へ正規化し、既存ダウンロード済みファイル（`%PDF-` 検証）との照合・スキップを実現。
  2. **既存ファイル年度精査・移動・削除（`audit_existing_reports.py`）**:
     - `Reports/2025` 内 `8,195` 件のうちリスト外 `1,112` 件について、`pypdf` テキスト抽出＋テキスト不足 913件への WinRT OCR 判定を実施。分割スキャン画像 PDF（`imgs_p0 != 1`, 435件）は単一画像抽出ではなくページ全体 WinRT レンダリングへ切り替え、分冊（`その2`等）判定・OCR 年次誤読（`R9` 除外）ガードを組み込んだ上で `--apply` を実行。
     - 過年度報告書 `383` 件を年別フォルダ（`Reports/2019`〜`2024`）へ退避し、破損・非報告書・対象外資料計 `125` 件を削除、`keep_r7_unlisted` `604` 件を保持。
  3. **ラウンドロビン PDF 収集 & 耐障害強化（`download_r7_reports.py`, `build_r7_download_list.py`, `.gitignore`, `testing/test_r7_pipeline.py`）**:
     - 全48ソースを交互に巡回する `build_round_robin_queue` とホスト別直列ロック `HostRateLimiter`（最小 `0.35s` ガード、標準ブラウザヘッダー、403/429 即時ホスト停止）により、1回目の全件実行（47,186件）で `46,952` 件を回収。
     - 終盤の単一ホスト連続アクセス等で発生した東京都（CloudFront + Liferay）の一時的 HTTP 404（232件）に対し、`HostRateLimiter.fetch()` へ `retry_on_404`（Cookie クリア＋バックオフ再試行）を追加、`--source` 絞込オプションと CSV ロック（`WinError 5`）代替出力・継続ガードを実装し、2段階の再取得（120件＋112件）で東京都残件を `0` 件へ完全回収。
     - `Reports/` を `.gitignore` へ追加し、`testing/test_r7_pipeline.py`（9件）を新設。
- **定量成果**: 全48ソース エラー 0件、ユニーク URL `54,283` 件中 **`54,281` 件（`99.996%`）取得完了**（残 2件は対応不要の神奈川県リンク切れ 1件・鳥取県非報告書バナー 1件）、`2025_download_list.csv` および `download_failed.csv` 同期完了、`Reports/2025` 総ファイル数 `54,885` 件、`test_r7_pipeline.py`（9件）・`test_seijishikin.py`（26件）・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 28】Track [UI-Wide-And-Annual-Funds]: 13列見切れ解消（ワイドレイアウト）& 次年度URL連携・複数年度切替対応（2026-11-28）
- **背景・課題**: 個別リスト 13 列化（Drop 27）に伴い、標準 PC 幅（`max-width: 1200px` 制限）では右端列（`R6支出額`）の見切れおよび議院・会派・年齢・性別等の縦文字折り返しが発生していた。また、総務省ホームページで次年度（令和7年分等）の一覧 URL が公開された際、年1回自動化に依らず URL 連携のみで既存年度を保持したままスムーズに反映・年度切替閲覧できる運用基盤が要望された。
- **技術的変更内容**:
  1. **見切れ・縦折り返し解消（`style.css`）**:
     - `.header-container` および `.container` の `max-width` を `1200px` → `1520px` へ拡張。
     - `#members-table` のセル余白（`10px 8px`）・フォントサイズ（`0.875rem` / `th: 0.8125rem`）・列別 `white-space: nowrap`（列 1〜9, 12, 13）および `出身校`/`政治団体` 列の上限幅調整により、13列すべてを横切れ・縦文字割れなく整列表示。
  2. **次年度 URL 連携・複数年度パイプライン（`update_seijishikin_year.py`, `seijishikin_overrides/SS20251128.json`, `download_seijishikin.py`, `map_seijishikin_members.py`, `extract_seijishikin_finance.py`）**:
     - `SS20251128` 分の 138 件目視補正値を `seijishikin_overrides/SS20251128.json` へ外出しし、`load_verified_overrides()` で会計恒等式チェックを自動適用。
     - 各スクリプトの `SS20251128` / `令和6年` 固定値を引数化（`extract_release_id_from_url`, `fiscal_year_to_short_label`, `merge_multi_year_summary_payload`, `--url`, `--fiscal-year`, `--rebuild-only`）。
     - `update_seijishikin_year.py` を新設し、URL と対象年度を指定するだけで取得〜OCR名寄せ〜収支抽出〜複数年度マージを一気通貫で実行可能に。自動検算未確定分がある場合は `review_pending.json` と `review_sheet_*.png` を自動生成して目視補正＆`--rebuild-only` 再反映を支援。
  3. **複数年度保持・年度切替 UI（`seijishikin_summary.js`, `index.html`, `app.js`, `style.css`）**:
     - `window.SEIJISHIKIN_DATA` を `years` / `available_years` / `default_year` 構造へ拡張しつつトップレベル互換を維持（令和6年分 441/441 件 検算値を完全保持）。
     - フィルタ欄へ常設「収支年度」セレクト（`#filter-fiscal-year`）を追加し、一覧の `政治団体`/金額・ソートヘッダー（`R○収入額`/`R○支出額`）・出典注記・詳細ポップアップ内タブ（`.modal-finance-year-tabs`）を連動切替（`escapeHtml` 40 箇所完全適用）。
  4. **手順書・テスト拡充（`docs/seijishikin-annual-update.md`, `AGENTS.md`, `README.md`, `testing/test_seijishikin.py`, `testing/test_render_runtime.js`）**:
     - 次年度公開時の標準手順書 `docs/seijishikin-annual-update.md` および `AGENTS.md` §5 を整備し、公開ID抽出・年度ラベル・複数年度マージ・オーバーライド読込・確認シート出力・フロント年度切替テストを追加。
  5. **性別データ精査是正・曖昧さ回避再発防止ガード（`data.js`, `wiki_client.py`）**:
     - ご指摘の `215 鈴木 貴子` のほか、全 712 名 Wikidata `P21` 横展開監査で同一原因（Wikipedia 曖昧さ回避ページで `P21` 欠落→デフォルト `男性` フォールバック）により誤分類されていた 3 名（`122 金子 恵美`, `466 青木 愛`, `564 小林 さやか`）を検出・アトミックに `女性` へ修正（計 4 名是正、女性議員数 142 名）。
     - `wiki_client.py` の `GENDER_OVERRIDE_BY_ID` へ 4 名を追加し、`resolve_all_members_gender()` へ `redirects=1` 正規化解決と未解決時の `<氏名> (政治家)` 再試行ガードを実装。
- **定量成果**: `seijishikin_summary.js`（`令和6年` 299名 / 441団体 100% 検算維持）、性別 4名是正（女性 142名 / 男性 570名）、`test_seijishikin.py`（26件 OK）、`testing/run_test_suite.py`（Gate 1〜4 全合格）。

### 【Drop 27】Track [UI-Political-Funds-List]: 政治団体名・令和6年収支額抽出・個別リスト合算表示・ポップアップ内訳表示（2026-11-28）
- **背景・課題**: 個別リストに各議員の保有政治団体名および令和6年分政治資金収支報告書（通常2ページ目「収支の総括表」の本年の収入額・支出総額）を表示すること、また複数団体を保有する議員は一覧上で「団体名を改行並記＋金額を合算表示」し詳細ポップアップに団体別の内訳を表示することが要望された。
- **技術的変更内容**:
  1. `extract_seijishikin_finance.py`, `seijishikin_summary.js`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`:
     - 紐づけ済み 441 団体（299 名）の PDF（JBIG2・マルチ画像含む）に対し、`Windows.Data.Pdf` レンダリング＋傾き推定補正・桁マス罫線除去・水平コンテキストアンカー付帯画像生成＋WinRT `ja` OCR を適用し、2つの会計恒等式（`収入総額 == 前年繰越 + 本年収入`、`収入総額 - 支出総額 == 翌年繰越`）で検算を実施。
     - `[blank]` 3行以上の別表備考欄等による `all-0` 偽確定ガード、3桁カンマ整合チェック、非ゼロ 4/5 逆算禁止、2〜5ページ目フォールバック非数値ノイズ除外、バリエーション交差統合、精査済目視オーバライド辞書 `VERIFIED_FINANCE_OVERRIDES`（138 件）を組み合わせ、441 件すべてを 100% 検算確定。
     - フロントエンド静的読込用の `seijishikin_summary.js`（`window.SEIJISHIKIN_DATA`）を `os.replace()` でアトミック生成し、`seijishikin_member_map.json` / `.csv` も更新。
  2. `index.html`, `style.css`, `app.js`:
     - `#members-table` ヘッダーへ `政治団体`、`R6収入額`、`R6支出額` を追加（10列→13列）、`.source-legend` 直下へ出典注記を追加。
     - `fetchData()` で `window.SEIJISHIKIN_DATA.by_member_id` を各議員へ結合し、`renderMembersList()` で複数団体保有議員（112 名）の団体名を `.org-name-list` で改行並記・合算金額を `.num-cell` へ右寄せ表示（全項目 `escapeHtml()` 適用）。
     - `handleTableSort` / `updateSortHeaders` に `income`・`expenditure` ソートを追加し、`null`（`-`）を昇順・降順問わず常に最下段へ固定。
     - `openMemberModal()` / `buildModalFinanceSection()` にて、団体別収支テーブル・`合計` 行（2団体以上）・総務省 PDF リンク（未該当時は `.modal-finance-empty` 注記）を表示（Light / Dark 両トークン対応）。
  3. `testing/test_seijishikin.py`, `testing/test_render_runtime.js`, `README.md`, `Drops.md`:
     - `TestFinanceExtraction`（7 ケース）および 13 列・並記・合算・ソート・ポップアップ内訳の描画回帰テストを追加。
- **定量成果**: 441/441 団体検算確定（`exact`: 261, `manual_verified`: 138, `exact_zero_inferred`: 25, `exact_cross_variant`: 17、`partial`/`unverified` 0 件）、紐づけ議員 299 名（複数団体保有 112 名）。`testing/run_test_suite.py`（Gate 1〜4）・`testing/test_seijishikin.py`（22 件）全件合格。

### 【Drop 26】Track [UI-Birthplace-Chart]: 出身地別グラフのデフォルト地域順化・「日本国外」表現統一・「不明」非表示化（2026-11-28）
- **背景・課題**: 出身地別データ（棒グラフ）において、デフォルトの並び順を北から南への地域順とすること、また「外国」という表現を「日本国外」へ統一し、データ上 0 件となっている「不明」項目を棒グラフから非表示とすることが要望された。
- **技術的変更内容**:
  1. `parsers.py`, `data.js`, `test_parsers.py`:
     - `extract_birthplace()` の海外出身返却値を `"外国"` から `"日本国外"` へ変更し、今後の再スクレイピング時の再発防止を実装（`test_parsers.py` 2ケース更新）。
     - `data.js` 内の既存 `"birthplace": "外国"` 4件を `"日本国外"` へアトミック置換（`os.replace`）。全712名中 `"不明"` は 0件であることを確認。
  2. `index.html`:
     - `#birthplace-sort` の先頭選択肢を `geo`（`地域順 (北海道〜沖縄・日本国外)`、デフォルト選択）へ変更。
     - `#birthplace-display-mode` の `all` オプション表記を `全国47都道府県＋日本国外` に更新。
  3. `app.js`:
     - `PREFECTURE_ORDER` から `'不明'` を削除し、`'外国'` を `'日本国外'` に置換（計48区分）。
     - `normalizeBirthplace(bp)` ヘルパーを追加し、`renderBirthplaceChart()`、`populateBirthplaceFilter()`、`formatMemberAttributes()`、`renderMembersList()` で旧値 `'外国'` を受けた場合も `'日本国外'` として統一処理。
     - `renderBirthplaceChart()`（`nonzero` / `top20` / `all` の全表示モード）および `populateBirthplaceFilter()` から `'不明'` を非表示化。
  4. `testing/test_birthplace_chart.js`, `AGENTS.md`, `README.md`:
     - `test_birthplace_chart.js` にデフォルト `geo` 地域順（先頭 `北海道`・末尾 `日本国外`）、`all` モード48行確認、`外国`/`不明` 非含確認を追加。
     - `AGENTS.md` §3-2 および `README.md` の出身地仕様説明を更新。
- **定量成果**: `PREFECTURE_ORDER` 48区分構成（47都道府県＋`日本国外`）、`data.js` 対象4件置換、`testing/run_test_suite.py`（Gate 1〜4）・`testing/test_birthplace_chart.js`・`testing/test_seijishikin.py`（15件）全件合格。

### 【Drop 25】Track [UI-Member-Modal]: 議員詳細ポップアップ実装・外部リンクアイコン維持・一覧から学部名削除（2026-11-28）
- **背景・課題**: 議員個別リストの横幅を抑えつつ各議員の詳細属性（ふりがな、学部名等）を確認しやすくするため、一覧テーブルから「学部名」列を削除してポップアップ表示へ移行し、氏名クリックで詳細モーダルを表示しつつ外部リンクアイコン（🔗）による公式プロフィール遷移を維持する UI 改善が要望された。
- **技術的変更内容**:
  1. `index.html`:
     - `#members-table` のヘッダーから `sort-faculty`（学部名列）を削除（11列→10列）。
     - `#member-detail-modal`（モーダルヘッダー・本文・フッター）を新規配備。
  2. `app.js`:
     - 一覧テーブルの氏名セルを、詳細モーダル起動ボタン（`.member-name-btn`）と公式プロフィールへの外部リンクアイコン（`.profile-link-icon`）の分離構成へ変更。
     - `formatMemberAttributes(m)` ヘルパー関数を抽出し、一覧テーブル描画とモーダル内表示の双方で Wikipedia 補完色分け（`.source-wiki`）および `escapeHtml()` サニタイズ（`BAN-10`）を共通化。
     - `initMemberModal()`, `openMemberModal(memberId)`, `closeMemberModal()` を実装し、イベント委譲起動および閉じるボタン・背景クリック・`Escape` キーによる閉じ操作に対応。
     - `updateSortHeaders()` および `renderMembersList()` から学部名ソート・学部名セル出力を削除。
  3. `style.css`:
     - `Design.md` §1.1 の標準トークン（`--bg-input`, `--bg-secondary`, `--border-color-strong`, `--shadow-modal`, `--accent-primary` 等）を用いた `.member-name-cell`, `.member-name-btn`, `.profile-link-icon`, `.modal-overlay`, `.modal-dialog`, `.modal-detail-grid` 等のスタイルを定義し、Light / Dark 両テーマおよびレスポンシブ幅に対応。
  4. `testing/test_render_runtime.js`, `testing/run_test_suite.py`:
     - 一覧テーブルの 10 列構成検証、`.member-name-btn` / `.profile-link-icon` 共存検証、`openMemberModal('001')` / `closeMemberModal()` の実行時テスト、および Gate 1（`member-detail-modal` 存在確認・`sort-faculty` 非存在確認）を追加。
- **定量成果**: 一覧テーブル列数を 11 列から 10 列へ削減、モーダル内全 10 項目（学部名・ふりがな含む）表示実装、`testing/run_test_suite.py`（Gate 1〜4）および `testing/test_seijishikin.py`（15 件）全件合格。

### 【Drop 24】Track [Political-Funds-Data]: 総務省 収支報告書 PDF 取得・名寄せマスターDB構築・OCR ID紐づけ（2026-11-28）
- **背景・課題**: 今後の資金・属性分析の下地として、総務省公開の「令和7年11月28日公表（令和6年分 定期公表）国会議員関係政治団体の収支報告書（`SS20251128`）」PDF を収集・保管し（GitHub にはアップロードしない運用）、各 PDF 1枚目（「収支報告書（その1）」右下の「国会議員関係政治団体の区分」内「公職の候補者の氏名」）を読み取って `data.js` の国会議員 ID と紐づける管理基盤が求められた。PDF にはテキスト層が存在しないスキャン画像が多く、回転角（0/90/180/270度）や複数様式、JBIG2 圧縮、さらには国会議員の戸籍名と通称名・ひらがな表記の差異への対応が必要であった。また、毎回の照合処理を避けるため、国会議員 ID・衆参表記名・名寄せ用通称名/ひらがなを管理するマスターデータベースの構築が求められた。
- **技術的変更内容**:
  1. `.gitignore`（更新）:
     - ダウンロード先フォルダ `seijishikin_reports/` を Git 管理対象から除外。
  2. `member_name_db.py`, `member_name_db.json`（新設）:
     - `data.js` の全 712 名から `id`, `house`, `official_name`, `furigana`, 異体字展開（`variant_names`）, 通称名・戸籍名（`aliases`）を管理するマスター DB を構築（`lookup_index` 3,895 キー、同姓同名 `鬼木誠` や同音異字 `いとうたかえ` 等 5 件の衝突安全管理を実装）。
     - 既存 `aliases` の非破壊引き継ぎ、アトミック保存を実装。総務省名簿および Wikipedia 裏取りにより確認した 24 名分の通称名・戸籍名ペア（`石﨑聖子`→`橋本聖子`, `橋本英子`→`自見はなこ`, `小川惠里子`→`山谷えり子`, `三好雅子`→`森まさこ`, `下村清`→`中条きよし`, `土肥理緒`→`友納理緒`, `井之上智子`→`浮島智子`, `大塚珠代`→`丸川珠代`, `森千里`→`森下千里`, `保岡広武`→`保岡宏武`, `川崎秀人`→`川崎ひでと`, `犬童周作`→`いんどう周作`, `釜萢敏`→`かまやち敏`, `小鑓隆史`→`こやり隆史`, `郡山玲`→`郡山りょう`, `田村麻美`→`田村まみ`, `永江孝子`→`ながえ孝子`, `森裕子`→`森ゆうこ`, `阿部俊子`→`あべ俊子`, `安藤高夫`→`安藤たかお`, `上野蛍`→`上野ほたる`, `福島瑞穂`→`福島みずほ`, `三原順子`→`三原じゅん子`, `英利アリフェヤー`→`英利アルフィヤ`）を登録。
  3. `download_seijishikin.py`（新設）:
     - 総務省 `robots.txt` および公共データ利用規約（第1.0版）を確認の上、`GLOBAL_RULES.md` §4 に準拠したクローラーを構築（`Chrome/156` 標準ヘッダー、`--delay 0.7` / 最小 `0.35` 秒ガード、`403`/`429` 即時中断、`.tmp` アトミック保存、レジューム対応）。
     - `D:\dev\Giin\seijishikin_reports\SS20251128\pdfs\` へ全 672 件の PDF を取得、`index_meta.json` を保存。
  4. `map_seijishikin_members.py`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`（新設）:
     - `pypdf` による 1 ページ目画像抽出・回転角正規化、少数（約 3〜5%）の JBIG2 圧縮 PDF に対する `Windows.Data.Pdf.PdfDocument` 一括レンダリングフォールバック、NumPy 高速水平罫線除去・デュアルクロップ、Windows 標準 `Windows.Media.Ocr`（`ja`）バッチ処理、`ocr_cache.json` による増分・差分 OCR 処理を実装。
     - 標準様式・右寄りラベル・縦2行分割ラベル・上段ヘッダー配置等の複数帳票様式に対応する位置ベースパーサー（`parse_ocr_candidate_box`）および `resolve_member_match` を実装し、公式一覧名と PDF 実体が異なる `103520_0055.pdf`（一覧: `津島 淳` / PDF 実体: `辻元 清美`）については PDF 1 枚目記載実体に基づき `611 辻元 清美`（`matched_pdf_ocr_override`）へ紐づけ。
     - 紐づけ管理ファイル `seijishikin_member_map.json` および `seijishikin_member_map.csv`（UTF-8 BOM 付）を出力（出典・公共データ利用規約第1.0版準拠・編集加工済である旨を明記）。
  5. `testing/test_seijishikin.py`, `README.md`（新設・更新）:
     - クローラー制約、名寄せ DB、OCR パーサー、`.gitignore` 除外、出力ファイル参照整合性を検証する 15 件の単体・統合テストを配備。
- **定量成果**:
  - 取得 PDF 数: **672 / 672 件**（`downloaded_valid_pdfs: 672`, `pending_download_pdfs: 0`, 取得失敗 `0` 件）。
  - PDF 1枚目 OCR 照合: `exact` **556 件** (82.7%)、`partial` **66 件** (9.8%)、計 **622 / 672 件 (92.6%)** を OCR 抽出氏名で照合検証（`index_fallback` 38 件、`mismatch_or_fallback` 12 件）。
  - 国会議員 ID 紐づけ: 紐づけ成功レコード **441 件** (65.6%)・ユニーク現職議員 **299 名**（`matched_official_name`: 388、`matched_alias`: 39、`matched_variant_name`: 13、`matched_pdf_ocr_override`: 1）。現行 `data.js` 非該当レコード **231 件** (34.4%, 前職・落選・引退議員・候補者等)。
  - テスト検証: `testing/test_seijishikin.py` **15 件 OK**、`testing/run_test_suite.py`（Gate 1〜4・パーサー 21 件テスト・Node.js 5 スクリプト）**すべて PASS**。

### 【Drop 23】Track [Security-ZAP-DAST]: 脆弱性スキャン（OWASP ZAP DAST）パイプライン配備 & セキュリティ防御強化（2026-11-20）
- **背景・課題**: 国会議員ダッシュボードの公開運用に伴い、Web アプリケーションとしてのセキュリティ堅牢性を客観的・自動的に担保する体制が求められていた。特に、静的サイト環境における潜在的な動的脆弱性（DOM-based XSS、安全でない外部リソース読み込み、セキュリティヘッダー不備等）を CI/CD で自動検出し、High リスクの混入を未然に防止する動的脆弱性スキャン（DAST）基盤の導入が必要であった。また、CI 上で一時起動するローカル HTTP サーバー環境特有の無害なアラートと本番環境におけるセキュリティ課題を明確に分類・管理するルール設定、および外部サーバーに対する意図しない誤スキャンを物理的に防ぐ安全制約の実装が課題であった。
- **技術的変更内容**:
  1. `.github/workflows/zap-dast.yml`（新設）:
     - PR および `main` ブランチプッシュ時の `zap-baseline.py`（パッシブスキャン中心・高速チェック）、および毎週日曜 04:00 JST の `zap-full-scan.py`（アクティブスキャンを含む包括診断）を自動実行する GitHub Actions ワークフローを配備。
     - CI 環境内で `python3 -m http.server 8007 --bind 127.0.0.1` を一時起動し、`http://127.0.0.1:8007/index.html` に対して ZAP DAST を実行。
     - スキャン結果の Artifact 保管（HTML / JSON / Markdown）、GitHub Actions Job Summary へのサマリー出力、PR への自動コメント連携を実装。
  2. `.zap/evaluate_zap_report.py`（新設）:
     - ZAP の JSON レポートをパースし、High (`riskcode == 3`), Medium (`riskcode == 2`), Low (`riskcode == 1`), Informational (`riskcode == 0`) を分類・集計する判定エンジンを配備。
     - High リスク検出時のみ CI を失敗（`exit 1`）とし、Medium / Low は警告として通過させるゲート判定を実装。
     - 安全制約ガード（`--validate-target`）: 対象 URL が `127.0.0.1`, `localhost`, `host.docker.internal` 以外の外部ホストまたは本番ドメインである場合、スキャン実行前に例外を送出して処理を即時中断するフェイルセーフを実装。
  3. `.zap/rules.tsv`（新設）:
     - ローカル一時サーバー特有の無害な検出（`10096` Timestamp Disclosure, `10027` Suspicious Comments, `10049` Storable Content, `10050` Cached Content）を `IGNORE` に設定し、CI ノイズを抑制。
     - GitHub Pages などの静的ホスティング基盤層で管理されるべきセキュリティヘッダー（`10038` CSP, `10020` X-Frame-Options, `10021` X-Content-Type-Options, `10035` HSTS, `10063` Permissions-Policy, `90004` Cross-Domain）および動的 CDN リソースの SRI（`90003`）を `WARN` に設定して追跡管理。
  4. `scripts/run-zap-scan.ps1`, `scripts/run-zap-scan.sh`（新設）:
     - 開発者がローカル環境で Docker を用いて CI と同一の ZAP DAST スキャンを即座に再現・検証できるスクリプトを配備。
  5. `docs/security-scan.md`, `README.md`（新設・更新）:
     - パイプライン仕様、ローカル実行手順、安全制約、ルール調整方法をまとめた詳細ドキュメント `docs/security-scan.md` を作成。
     - `README.md` に「セキュリティスキャン (OWASP ZAP DAST)」セクションを追加し、仕様書への導線を設置。
  6. XSS 多層防御連携（`BAN-10` 既存強化）:
     - DAST スキャンの重要検査項目である DOM-based XSS に対し、Drop 19〜22 で配備した `escapeHtml()` サニタイズ処理（`app.js` 全 20 箇所）によりスクリプトインジェクション耐性を確立。静的テスト（`testing/run_test_suite.py` Gate 1）と動的スキャン（ZAP DAST）の多層防御を実現。
- **成果**: OWASP ZAP DAST 自動スキャンパイプラインの導入完了。High リスク 0 件（PASS）を確認。Orchestration 側の統合テスト（`D:\dev\Orchestration\zap\test_zap_config.py`）全 6 件合格、Giin 統合テスト（`testing/run_test_suite.py` Gate 1〜4）全件合格。

### 【Drop 22】Track [Design-Harness]: 統合デザインハーネス準拠改修 & Design Quality Gate 統合テスト配備（2026-11-18）
- **背景・課題**: `D:\dev\Orchestration\Design.md`（統合デザインハーネス仕様書）および `GLOBAL_RULES.md` §6 に準拠するため、独自 CSS 変数（`--bg-color`, `--text-color`, `--card-bg` 等）の標準 Slate & Blue トークン体系への統一、Light / Dark 両対応、Sticky グラスモーフィズムヘッダーの導入が求められた。また、初回表示時のソートヘッダー（`ID ▲`）と実際の描画順の乖離解消、件数表示のテーブル直上への配置、0件選択肢の非露出（`BAN-02`）、全動的文字列埋め込みに対する `escapeHtml()` の徹底適用（`BAN-10`）、および Design Quality Gate 4段階を一括検証する統合テスト基盤（`testing/run_test_suite.py`）の配備が必要であった。
- **技術的変更内容**:
  1. `style.css`:
     - `:root, [data-theme="light"]` に `Design.md` §1.1 の標準トークン（`--bg-primary`, `--bg-secondary`, `--bg-card`, `--bg-glass`, `--border-color`, `--text-primary`, `--text-secondary`, `--accent-primary`, `--color-wiki` 等）を完全配備。
     - `[data-theme="dark"]` セレクタおよび対応するダークカラートークンを定義。
     - `header`: Sticky グラスモーフィズム仕様（`position: sticky; top: 0; z-index: 100; background: var(--bg-glass); backdrop-filter: blur(14px);`）を適用。
     - テーマ切替ボタン（`.theme-toggle-btn`）およびステータスバー（`.status-bar`）のスタイルを配備。
     - Wikipedia補完情報（`.source-wiki`）および凡例ドットに `--color-wiki`（Light: `#c2410c` / Dark: `#fb923c`）を割り当て、両テーマで高コントラストを維持。
  2. `index.html`:
     - ヘッダー右端にテーマ切替ボタン（`<button id="theme-toggle" class="theme-toggle-btn">`）を新設。
     - フィルターバー直下・テーブル直上に `<div id="status-bar" class="status-bar"><span id="pagination-info" class="pagination-info">表示: - 名 / 全 - 名</span></div>` を配置（下部から移動）。
     - 初期ソートヘッダー（`<th class="sortable" id="sort-id">ID ▲</th>`）の整合。
  3. `app.js`:
     - `initTheme()` / `applyTheme()` / `getStoredTheme()` / `setStoredTheme()` を実装し、`localStorage` によるテーマ状態永続化（デフォルト `'light'`）および即時安全適用を配備。
     - 初期ソートを `currentSort = { field: 'id', direction: 1 }` に設定し、データ配列を数値 ID 昇順でソート、ヘッダー表示と 100% 完全同期。
     - `populatePartyFilter`, `populateBirthplaceFilter`, `populateSchoolFilter`: 人数 `count > 0` の項目のみを動的に追加し、0件選択肢を完全非表示（`BAN-02`）。
     - `renderMembersList`: `m.id`, `m.name`, `m.house`, `m.party`, `m.profile_url`, `m.birthdate`, `m.birthplace`, `m.school`, `m.faculty`, `m.gender` 等のすべての動的文字列埋め込みに `escapeHtml()` を適用（`BAN-10`）。`DocumentFragment` による一括描画を維持。
  4. `testing/run_test_suite.py`（新設）:
     - Gate 1: 静的CSS/DOM/XSS検査（インライン `<style>` 0件、必須UI要素存在、標準トークン存在、`escapeHtml` 網羅、`DocumentFragment` 使用）
     - Gate 2: バックエンド構文・パーサー回帰テスト（`py_compile`、`test_parsers.py` 21件単体テスト実行）
     - Gate 3: 国会議員データ整合性検査（`data.js` 712件の必須属性欠損0件検証）
     - Gate 4: フロントエンド描画・計算回帰テスト（Node.js による `test_render_runtime.js`、`test_chart.js`、`test_birthplace_chart.js`、`test_today.js`、`test_female_ratio.js` の一括実行）
- **成果**: `Design.md` の4層デザインハーネスに完全準拠。Design Quality Gate 4段階すべて合格（PASS）。UI整合性、描画速度、アクセシビリティ、セキュリティの全方位向上を達成。

### 【Drop 21】ローカルサーバー起動自動化 (`start.bat`) & ポート 8007/8057 統合（2026-11-08）
- **背景・課題**: 全プロジェクト横断のポート規約（Orchestration）において、Giin にデフォルトポート `8007`、フォールバックポート `8057` が割り当てられた。ローカルサーバー起動の簡易化、ポート衝突時の自動回避、二重起動防止（起動済みの場合はブラウザを開くだけにする）、および稼働状態ファイル（`.server_port`, `.server_pid`）の記録が求められた。
- **技術的変更内容**:
  1. `start.bat` を新設（Polyglot 構成によりバッチ単体でバックグラウンド起動・排他制御・HTTP疎通確認・ブラウザ自動起動を完結）。
  2. ポート自動探索ロジック（`8007` → `8057` → `8058..8099`）および多重起動防止（ヘルスチェック `/index.html` 応答時は既存サーバー再利用）を配備。
  3. バックグラウンド起動時の PID およびポートを `.server_pid`、`.server_port` に書き込み、Orchestration (`port_manager.py`) と完全連携。
  4. `.gitignore` に `.server_port` および `.server_pid` を追加。
  5. `README.md` の起動手順をポート `8007` に更新し、ワンクリック起動（`start.bat`）の案内を追記。
- **定量成果**: `start.bat` による1クリック起動実現、二重起動防止100%成功、フォールバックポート `8057` 自動切り替え検証完了、`port_manager.py` 連携100%達成。

### 【Drop 20】リファクタリングPhase 3：バックエンドモジュール分離 & 回帰テスト基盤（2026-11-07）
- **背景・課題**: `scraper.py` が 680行超に肥大化し、スクレイピング通信制御、属性正規化パーサー、ストレージ保存処理が混在していた。保守性向上とパーサー改修時の回帰バグ防止のため、責務の分離と単体テストスイートの構築が必要であった。
- **技術的変更内容**:
  1. `parsers.py` を新設し、生年月日、会派、出身地、学歴、当選回数等の正規化抽出関数を移管・純粋関数化。
  2. `storage.py` を新設し、`data.js` のアトミック保存（一時ファイル経由 `os.replace`）およびテストデータ退避・復元機能を分離。
  3. `scraper.py` を通信とパイプライン統合に特化（約300行へスリム化）。
  4. `test_parsers.py` を新設し、過去の全エッジケース（特殊校名、教職除外、漢数字、和暦併記、市町村解決等）を網羅する21件の単体テストを配備。
- **定量成果**: `scraper.py` コード量 約50% 削減、パーサー単体テスト21件 100% 合格、モジュール責務の完全分離。

### 【Drop 19】Track [Refactoring] (Phase 2): フロントエンド共通化・一覧描画高速化・サニタイズ（2026-11-07）
- **背景・課題**: 出身地別棒グラフと年代別棒グラフにおいて、トラック生成、スタックバー幅計算、ツールチップ、数値・割合・女性比率バッジ生成の約150行のコードが二重管理されていた。また、全712名の議員一覧描画において `tbody.appendChild` が毎回実行されることによるDOMリフロー負荷、およびサニタイズ処理の未配備が課題となっていた。
- **技術的変更内容**:
  1. `app.js`: 汎用横棒グラフレンダラー `renderBarChartRows(container, chartData, options)` を新設。出身地別（`renderBirthplaceChart`）および年代別（`renderGenerationChart`）の描画ロジックを1関数に集約し、約150行の重複コードを完全に排除。
  2. `app.js`: `renderMembersList` および `renderPartyTable`、`renderBarChartRows` において `document.createDocumentFragment` によるメモリ上での一括構築・一括挿入へ最適化。712行のテーブル再描画およびグラフ更新時のDOMアクセス回数を最小化。
  3. `app.js`: XSS防御ヘルパー `escapeHtml(str)` を配備。
- **定量成果**: 重複描画コード約150行削減、DOMアクセス回数の劇的低減（712回 $\to$ 1回）、全DOMモックテスト100%合格、描画パフォーマンス向上。

### 【Drop 18】Track [Refactoring] (Phase 1): バグ解消・初期ソートUI同期・CSS重複排除・コード衛生化（2026-11-07）
- **背景・課題**: システムの機能拡充に伴い、バックエンドにおける潜在的な関数二重定義、フロントエンド初期ロード時のソート状態とテーブルヘッダーの乖離、およびCSSにおける約70行に及ぶ重複コードなどの技術的負債が蓄積していた。全機能の完全互換を維持したまま基盤を健全化するリファクタリングが求められた。
- **技術的変更内容**:
  1. `scraper.py`: L80 と L229 に重複定義されていた `kanji_to_int` を解消。4桁漢数字（例: `一九八八` $\to$ 1988）および十進漢数字（`二十三` $\to$ 23）の双方に完全対応した高機能版（L80）に一本化し、潜在的なパース不具合を未然に防止。
  2. `app.js`: 初期ロード（`fetchData`）において、年齢降順ソート直後に `currentSort = { field: 'age', direction: -1 }; updateSortHeaders();` を明示的に実行。初期表示におけるヘッダー表示（`年齢 ▼`）と実際のテーブル並び順を完全同期。また、旧仕様の「青色」コメントを「オレンジ色」へ更新。
  3. `style.css`: `#birthplace-chart` と `#generation-chart` で完全重複していた数値・内訳・バッジ行スタイル（約70行）を `.bar-chart-container` の共通クラスへ一本化。列幅の個別指定（`80px` vs `60px`）のみをIDセレクタに残してCSSコードをスリム化。
  4. `AGENTS.md` / `README.md`: プロジェクト固有規約ファイル名の `AGENTS.md` へのリネーム差分およびドキュメント内リンクを整理・同期。
- **定量成果**: 重複コード約70行削減、単体テスト・DOMモックテスト100%合格、初期ソート状態のUI完全一致、漢数字パースの信頼性向上。

### 【Drop 17】Track [UI-Theme]: Wikipedia補完情報のフォント色および凡例のオレンジ色化（2026-10-23）
- **背景・課題**: 二次情報源（Wikipedia / Wikidata）から補完された属性（生年月日の月日、性別、出身地、出身校等）は青色フォント（`.source-wiki`）で識別表示されていたが、「Wikipediaから取得した情報のフォント色はオレンジにしてください」というユーザーからの要望が寄せられた。
- **技術的変更内容**:
  1. `style.css` において、`.source-wiki` の文字色を `#2563eb`（青）から白背景での視認性・コントラスト比に優れた濃いめのオレンジ色（`#c2410c`）、凡例バッジ（`.legend-badge.wiki`）の背景色を鮮明なオレンジ色（`#ea580c`）へ変更。
  2. `index.html` の会派別セクションおよび個別リストセクションの出典凡例テキストを「青色文字」から「オレンジ色文字」へ更新。
  3. `Agent.md`（二次ソース表記規約）および `README.md`（補完説明）の仕様記述を「オレンジ色フォント」へ同期改訂。
- **定量成果**: Wikipedia補完データの全表示セル（性別712名、出身地21名、月日補完14名等）のフォント色がオレンジ色へ統一され、公式Web由来の通常色（黒）との識別性と可読性が両立。

### 【Drop 16】Track [Dynamic-Age]: 年齢計算基準日およびヘッダー表示の「当日時点」リアルタイム化（2026-10-22）
- **背景・課題**: これまで「当年1月1日時点」を固定基準日として満年齢および統計値を算出していたが、「年齢基準日: 2026年1月1日時点を当日時点にしてください」というユーザーからの要望が寄せられた。アクセスした当日のリアルタイムな満年齢を即時算出する仕様への移行が求められた。
- **技術的変更内容**:
  1. `app.js` の `fetchData()` において、基準日 `refDate` を `new Date(now.getFullYear(), 0, 1)` から `new Date(now.getFullYear(), now.getMonth(), now.getDate())` へ変更。
  2. `updateHeader()` を改修し、ヘッダーの基準日表示を `${refDate.getFullYear()}年${refDate.getMonth() + 1}月${refDate.getDate()}日時点` に更新（例: 「年齢基準日: 2026年10月22日時点」）。
  3. `calculateAge()` により、当日時点で誕生日を迎えた議員（全712名中569名）の満年齢を1歳加算してリアルタイム反映。サマリーカードの平均年齢・中央値・最高年齢、年代別棒グラフ（60代が221名で最多年代へ推移）、個別一覧テーブルのソートに完全自動連動。
  4. `Agent.md`（第1章3項）および `README.md` の仕様記述を「当日時点」へ同期改訂。
- **定量成果**: 当日時点（2026年10月22日）の満年齢リアルタイム算出完了（全体平均年齢: 56.4歳 / 衆議院: 56.4歳 / 参議院: 56.6歳 / 最多年代: 60代 221名）。

### 【Drop 15】Track [Analytics-Expansion]: 出身地別棒グラフ 男女色分け表示 & 地域別女性比率可視化（2026-10-22）
- **背景・課題**: Drop 14 で年代別棒グラフに導入された「男女色分け表示（スタックバー＋凡例）」および「女性比率可視化」について、出身地別データ（棒グラフ）においても同様に男女で色分け表示できるようにしたいという要望が寄せられた。
- **技術的変更内容**:
  1. `index.html` の「出身地別データ（棒グラフ）」セクション（`#birthplace-section`）に「性別表示（色分けあり/なし）」切替コントロール（`#birthplace-gender-mode`）および凡例エリア（`#birthplace-legend`）を追加。並び順に「女性比率が高い順 / 低い順」を追加。
  2. `app.js` の `renderBirthplaceChart()` を拡張。各地域（47都道府県＋外国・不明）の男女別人数・女性比率を集計し、色分けモード時は男性（青系）・女性（ピンク系）のスタックバーおよび凡例を描画。単色モード時も女性比率バッジを常時表示。
  3. `style.css` に `#birthplace-chart .bar-row` の固定グリッド幅（`80px 1fr 340px`）および等幅数字（`tabular-nums`）を適用し、グレー背景トラックの右端および右側数値情報の縦列整列を完全保証。
- **定量成果**: 出身地別データにおける男女色分け・女性比率可視化を完備（最多出身地: 東京都 105名[男81/女24, 22.9%]、女性比率上位: 青森県 42.9%[3/7名]、宮城県 41.2%[7/17名]、広島県・三重県・長崎県 37.5%）。

### 【Drop 14】Track [Analytics-Expansion]: 年代別棒グラフ追加 & 性別色分け表示・年代別女性比率可視化（2026-10-21）
- **背景・課題**: 出身地別データ（横棒グラフ）と同様に、議会の世代構成を直感的に把握できる「年代別データ（棒グラフ）」セクションの新設、各年代における男女構成の「性別色分け表示」と「色分けなし（単色表示）」の切り替え、および各世代における「年代別女性比率の明示的把握」が求められた。
- **技術的変更内容**:
  1. `index.html` に「年代別データ（棒グラフ）」セクション（`#generation-section`）を新設。議院フィルタ（全体/衆/参）、性別表示切替（色分けあり/なし）、並び順（若い順/高い順/人数降順/人数昇順/女性比率降順/女性比率昇順）の各種UIコントロールおよび凡例エリアを配備。
  2. `app.js` に `renderGenerationChart()` を実装。當年1月1日基準で計算された満年齢を「20代、30代、40代、50代、60代、70代、80代」の7区分に集計（全712名が例外なく7区分に完全包含）。
     - **年代別女性比率バッジ（`.bar-female-badge`）**: 色分けあり・色分けなし双方のモードにおいて、各世代行に「女性比率 ○%」を独立バッジとして明示。
     - **女性比率ソート（`female_desc` / `female_asc`）**: 各世代の女性比率の高低に応じた並び替えを実装（同率時は人数降順）。
     - **色分けあり（color）**: 凡例を表示し、同一バー内に男性（青系）と女性（ピンク系）をスタック（横並び）配置。数値欄には総数・全体比率に加え、男女内訳 `(男:○ 女:○)` と女性比率バッジを表示。
     - **色分けなし（mono）**: 凡例を非表示とし、単色バーとともに世代人数・全体比率・女性比率バッジを描画。
     - サマリー欄に最多年代および女性比率最高年代のハイライト情報を表示。
  3. `style.css` にスタックバー（`.bar-track.stacked`）、男女別グラデーション（`.bar-fill.male`, `.bar-fill.female`）、凡例（`.generation-legend`）、女性比率バッジ（`.bar-female-badge`）のスタイルを定義。
- **定量成果**: 全712名の年代別可視化および年代別女性比率の明示化完了（全体女性比率: 20代 33.3%, 40代 26.9%, 30代 22.5%, 50代 19.4%, 70代 14.5%, 60代 14.5%, 80代 0.0% / 参議院40代は52.0%で過半数）。色分け有無に関わらず女性比率が一目で判別可能に。

### 【Drop 13】Track [Secondary-Source-Wikipedia] (Part 3): 旧手動保護33名のWikipedia補完精査（2026-10-21）
- **背景・課題**: Drop 12 で `manualLock: true` を完全撤廃したことに伴い、これまで手動保護フラグによって二次ソース補完（`--wiki-enrich`）がスキップされていた33名について、「若林健太氏の出身地不明の解消」および「他の32名に対するWikipedia補完可能データの精査」の要望が寄せられた。
- **技術的変更内容**:
  1. **若林健太議員（ID 453）の補完**: Wikipedia より出身地「長野県（長野市）」および生年月日の日「11日（1964年1月11日）」を特定・補完。生年は公式通常色、補完日および出身地は青色フォント表示。
  2. **英語Infoboxフィールド・Ublist対応（CR-SW-5）**: `wiki_client.py` を拡張し、`birth_date`、`birth_place`、`alma_mater` および `{{Ublist|...}}` リストテンプレートの展開に対応。鈴木大地氏等のアスリート出身議員の記事からの属性抽出精度を向上。
  3. **他32名の全件精査 & 14名補完**:
     - 日・月日補完（12名）: 伊佐進一氏、勝目康氏、上川陽子氏、神田潤一氏、黄川田仁志氏、国光あやの氏、鈴木馨祐氏、津島淳氏、豊田真由子氏、西銘恒三郎氏、深作ヘスス氏、朝日健太郎氏。
     - 生年月日全量・出身校補完（2名）: 鈴木大地氏（1967年3月10日 / 順天堂大学）、寺田静氏（1975年3月23日）。
     - 残り18名はすでに全属性が充足していることを確認。
- **定量成果**: 旧保護対象33名中15名の属性補完完了、データセットの生年月日完全化率・出身校充足率のさらなる向上、単体テスト・DOMテスト100%合格。

### 【Drop 12】Track [Data-Integrity]: manualLock 完全撤廃 & インテリジェントマージ自動ガード化（2026-10-21）
- **背景・課題**: Drop 7 で導入された手動保護フラグ（`manualLock: true`）は、初期開発時のパース例外から33名のデータを保護していたが、「手動フラグを外して、次回クロールしても破損しないようにクロールルールを修正できないか」というユーザーからの自律化要望が寄せられた。パーサーの信頼性を再検証し、特定個人に依存しない全議員共通の自律的データ保護ルールへの昇華が求められた。
- **技術的変更内容**:
  1. **パーサー信頼性の完全実機検証**: 33名全員（赤澤亮正氏、浮島智子氏、上川陽子氏、鈴木大地氏等）に対し、現行の抽出関数（`extract_elections`, `parse_japanese_birthdate`, `extract_birthplace`, `extract_school_and_faculty`）を直接実行。33名全員が現在の確定データと「差分ゼロ（100%完全一致）」で自動抽出されることを実証。
  2. **インテリジェントマージルールの配備（CR-DI-5）**: `scraper.py` の全件クロールおよび個別ID更新（`-i`）処理を改修。公式Webから取得できる一次ソース属性（議院、会派、当選回数、URL、一次生年月（日））を最新化しつつ、公式Webに存在しない二次ソース補完属性（性別、生年月日の月日補完、出身地補完、出身校補完）は、公式側の生年・月一致バリデーションおよび欠損判定を経て安全に引き継ぐインテリジェントマージを実装。
  3. **`manualLock: true` フラグの完全撤廃**: `data.js` 内の33名すべての `"manualLock": true` を削除（0件化）。`scraper.py -i 006,036,070,126,546,594,633` 等の実機再クロールテストを行い、手動フラグ無しでも1項目も破損・欠損しないことを完全実証。
- **定量成果**: `manualLock: true` 件数 33件 $	o$ **0件（完全撤廃）**、全712名のデータ整合性・指定列順UI・DOM結合テスト100%維持、クロール自律性の確立。

### 【Drop 11】Track [Attribute-Expansion]: 性別属性追加 & 指定列順UI・ソート・フィルタ・比率表示（2026-10-21）
- **背景・課題**: 衆議院および参議院の公式プロフィールページには「性別」という直接の項目表記がないため、これまでダッシュボード上で性別データが提供されていなかった。公認二次情報源である Wikipedia / Wikidata から客観的な性別情報を補完し、ユーザー指定の列構成での一覧表示・ソート・フィルタ、および議院別男女構成比率の可視化が求められた。
- **技術的変更内容**:
  1. **Wikidata (P21) / Wikipedia バッチ取得（CR-SF-4）**: `wiki_client.py` に `resolve_all_members_gender()` を実装。Wikipedia API (`prop=pageprops`) で Wikibase QID を一括取得し、Wikidata API (`wbgetentities`, `claims.P21`) より性別（`Q6581097`=男性, `Q6581072`=女性）をバッチ解決。さらに同姓同名・通称名（77名）に対するID別確定辞書を整備し、全712名で性別未設定0件（100%解決）を達成。
  2. **性別補完パイプライン統合 & アトミック保存**: `scraper.py` に `--enrich-gender` オプションおよび `enrich_members_gender()` を配備。`secondary_fields` に `'gender'` を記録し、`manualLock: true`（33名）の既存レコードを完全保持した上で `data.js` へアトミック保存。
  3. **ユーザー指定列構成 & フロントエンドUI**:
     - 個別リストテーブルの列順をユーザー指定通りに配置：`ID | 氏名 | 議院 | 会派 | 当選回数 | 生年月日 | 年齢 | 性別 | 出身地 | 出身校 | 学部名`。
     - 「性別」列を `<th class="sortable" id="sort-gender">` として追加し、昇順（▲）・降順（▼）ソートに対応。
     - 二次情報源ルールに従い、性別セルを `<span class="source-wiki" title="Wikipedia（二次情報源）より取得">男性/女性</span>` で青色フォント表示。
     - コントロール部に「性別（すべて / 男性 / 女性）」ドロップダウンフィルタを追加し、他フィルタと完全連動。
     - サマリーカードに女性議員数および女性比率（衆議院: 66名 14.2%、参議院: 72名 29.1%）を表示。
- **定量成果**: 全712名の性別判明率100%（男性574名、女性138名）、手動保護33名完全維持、指定列順・ソート・フィルタ・DOM結合テスト100%合格。

### 【Drop 10】Track [UI-UX]: 個別リスト出身地フィルタ新設 & 氏名・会派・学部名ソート拡張（2026-10-21）
- **背景・課題**: 議員個別リストにおいて、議院・会派・出身校での絞り込みや、ID・年齢・出身地・出身校・当選回数でのソートは提供されていたが、「出身地でのフィルタリング」および「氏名・会派・学部名でのソート」が行えず、特定の都道府県出身議員の一覧表示や、会派別・学部別の整理が困難であった。
- **技術的変更内容**:
  1. **出身地フィルタ新設（CR-SF-2）**: `index.html` に `filter-birthplace` セレクトボックスを追加。`app.js` に `populateBirthplaceFilter()` を実装し、`PREFECTURE_ORDER` に準拠した地域順（北海道〜沖縄・外国・不明）で各地域の該当議員数（例: `東京都 (105名)`）を表示。`renderMembersList()` 内で議院・会派・出身校フィルタとAND連動するよう統合。
  2. **氏名・会派・学部名ソート新設（CR-SF-3）**: `index.html` の `<th>氏名</th>`, `<th>会派</th>`, `<th>学部名</th>` を `class="sortable"` に改修し、昇順（▲）・降順（▼）トグルイベントを実装。
     - 氏名（`name`）: 日本語辞書順（`localeCompare(..., 'ja')`）ソート、IDタイブレーク。
     - 会派（`party`）: 会派名順（`localeCompare(..., 'ja')`）ソート、IDタイブレーク。
     - 学部名（`faculty`）: 学部名順ソート。未設定（`-` / `N/A` / 空文字）の議員は昇順・降順問わず常に末尾へ配置し、一覧視認性を最大化。
  3. **結合検証 & DOMテスト整備**: モックDOM環境テストスクリプトにより、49地域の生成、東京都105名の完全一致フィルタリング、全ソート順のトグル、および既存の生年月日色分けロジックの非破壊性を自動検証。
- **定量成果**: 出身地49地域・全712名の完全フィルタリング実現、3列（氏名・会派・学部名）のソート機能追加、既存テスト・レンダリング整合性100%維持。

### 【Drop 9】Track [Secondary-Source-Wikipedia] (Part 2): 生年月日月日補完 & 生年通常色維持・月日色分けUI（2026-10-21）
- **背景・課題**: 衆参公式Webの議員プロフィールでは、生年月日が「昭和29年6月生」「1965年生」のように年または年月のみ記載されているケースが約340名超存在していた。ユーザーからの要望に基づき、Wikipediaから月日・日を補完しつつ、「生年のフォント色は通常色のまま維持し、補完した月日・日のみを青色フォントで表示する」UI表現が求められた。
- **技術的変更内容**:
  1. **政治家曖昧さ回避 & 年月一致バリデーション（CR-SW-4）**: `wiki_client.py` を強化し、同姓同名記事（例: 青山周平氏、東徹氏）に対する `(政治家)` 優先解決を実装。さらに `validate_and_extract_birthdate_supplement()` を新設し、公式データの年（および月）と Wikipedia の生年月が完全一致する場合にのみ月日の補完を承認する厳格なバリデーションガードを導入。
  2. **月日補完パイプライン統合**: `scraper.py` の `--wiki-enrich` を拡張し、`birthdate_day`（日のみ補完）または `birthdate_month_day`（月日補完）の属性単位メタデータを `secondary_fields` に記録。手動確定した `manualLock: true`（33名）は完全保護。
  3. **生年通常色維持・月日色分けUI**: `app.js` の議員一覧テーブル描画ロジックにおいて、正規表現による文字列分割を行い、公式由来の生年 `YYYY年`（および公式月 `M月`）は通常色（黒）のまま描画し、補完された `D日` または `M月D日` のみを `<span class="source-wiki" title="...より補完">...</span>` で青色フォント表示。年齢数値も生年に基づくため通常色を維持。凡例を `index.html` に更新。
- **定量成果**: 約300名超の生年月日月日を Wikipedia から安全補完、生年フォント色維持および補完月日のみの青色フォント表示を 100% 達成、手動保護33名完全堅持。

### 【Drop 8】Track [Secondary-Source-Wikipedia]: Wikipedia / Wikidata 二次データソース連携基盤（2026-10-21）
- **背景・課題**: 衆議院・参議院の公式サイトを唯一の情報源として運用してきたが、公式サーバーの一時的な通信障害や、公式プロフィールにそもそも出身地や生年月日が記載されていない議員（出身地「不明」21名等）が存在し、自動パイプラインのみではデータが欠損したままとなっていた。特定政党に偏らない客観的かつ網羅的な二次データソースの公認連携が求められた。
- **技術的変更内容**:
  1. **連携クライアント新設（CR-SW-1）**: `wiki_client.py` を新規作成。Wikipedia MediaWiki API（`ja.wikipedia.org`）による Infobox 政治家・導入部抽出と、Wikidata SPARQL API（`P569` 生年月日、`P19` 出生地、`P69` 出身校）のハイブリッド連携を実装。Wikitextのクレンジング、通称名検索、既存のドメイン正規化関数（`extract_birthplace`, `extract_school_and_faculty`）との完全統合を実現。単体テスト `test_wiki_client.py`（合格率100%）を整備。
  2. **自動フォールバック & 補完機能 & UI出典色分け（CR-SW-2）**: `scraper.py` に公式取得障害時および属性欠損時の自動フォールバックロジック、全件欠損属性を一括補完する `--wiki-enrich` コマンドを追加。手動確定した `manualLock: true` レコード（33名）は最優先でスキップ・保護し、二次ソース補完時には `secondary_source: "wikipedia"` および `secondary_fields: ["birthplace"]` 等の属性別メタデータを記録。さらにフロントエンド（`index.html`, `app.js`, `style.css`）において、一次情報源由来（通常色）と Wikipedia 由来（青文字 `.source-wiki`、ツールチップ付）を明確に識別できる凡例およびスタイルを配備。
  3. **規約・マスタードキュメント同期（CR-SW-3）**: `Agent.md` の情報源原則を「一次情報源（衆参公式）＋公認二次情報源（Wikipedia/Wikidata）」に改訂し、`README.md`、`Drops.md` を更新。
- **定量成果**: 出身地「不明」21名（井原巧氏、世耕弘成氏、上野宏史氏等）および生年月日欠損2名（大島敦氏、高山聡史氏）を Wikipedia / Wikidata より 100% 補完特定、`data.js` 整合性 712名および `manualLock` 33名完全維持。

### 【Drop 7】Track [Data-Integrity]: data.js 一本化・manualLock 保護・アトミック保存・リポジトリ整理（2026-10-18）
- **背景・課題**: `scraper.py` での全件再スクレイピング時に、これまで手動で調査・修正した33名の議員属性データが公式ページの記述によって上書き・消失する危険があった。また、`data.json` と `data.js` の二重管理による容量冗長性、保存中断時のJSON/JS破損リスク、手元退避ファイル（`data_full.*`）がGit管理下に置かれていた衛生上の問題が存在していた。
- **技術的変更内容**:
  1. **手動修正データ保護（CR-DI-1）**: 過去に手動で調整した33名の議員レコードに `"manualLock": true` フラグを付与。`scraper.py` の全件再取得・更新時に `manualLock: true` の既存レコードを完全保持して自動上書きを防止する保護マージロジックを実装。
  2. **`data.js` 一本化 & アトミック保存（CR-DI-2）**: 利用実態とローカル `file://` / GitHub Pages 双方での動作安定性に基づき、`data.json` を完全廃止して `data.js`（`window.DIET_DATA`）のみに一本化。`app.js` のフェッチ処理を直接グローバル変数参照へ簡素化。`scraper.py` に `atomic_save_diet_data()` を新設し、一時ファイル（`.tmp`）へ全量書き出し後に `os.replace` でアトミック置換することで保存中断時の破損を防止。
  3. **リポジトリ整理 & 衛生化（CR-DI-3）**: `data.json`, `data_full.json`, `data_test.json` を削除。作業退避用の `data_full.js`, `data_test.js` および `*.tmp` を Git 管理から除外し `.gitignore` に追加。コミット対象を公開用 `data.js` のみに集約してリポジトリサイズを大幅削減。
  4. **標準ヘッダー & 安全性維持（CR-DI-4）**: `scraper.py` の全HTTPリクエストに最新標準ブラウザ（Chrome 128相当）の User-Agent およびヘッダー群（`DEFAULT_HEADERS`）を適用し、1.0秒以上のアクセス待機を維持。
- **定量成果**: 手動保護対象 33名 100% ロック付与、データファイル一本化による重複リソース600KB超削減、アトミック書き込み導入による破損リスクゼロ化、`data.js` の712名データ整合性確認。

### 【Drop 6】開発運用規約整備（`Drops.md`・`Agent.md` 策定 & `GLOBAL_RULES.md` 連携）（2026-10-18）
- **背景・課題**: プロジェクトの継続的改善ロードマップおよび実施記録を一元管理する `Drops.md`、ならびに本プロジェクト固有のドメイン規約を定義する `Agent.md` が未整備であった。またコードベース評価により抽出された改善課題を体系的に管理する必要があった。
- **技術的変更内容**:
  1. `d:\dev\Giin\Drops.md` を新規作成し、`GLOBAL_RULES.md` §3-7 の標準4大構成に従って将来構想5大 Track（データ保護、テスト基盤、UI整合性/高速化、検索拡張、分析チャート拡充）および過去 Drop 1〜6 の実績を体系化。
  2. `d:\dev\Giin\Agent.md` を新規作成し、共通規範（コミュニケーション、文字コード、Implementation Plan事前承認、Gitブランチ運用、2大責務等）は `GLOBAL_RULES.md` へ完全委譲し、本プロジェクト固有のデータ保持・動的年齢計算原則、`data.json` と `data.js` の完全同期原則、会派略称・出身地・出身校の抽出正規化ルール、および CLI オプション運用規約を定義。
- **定量成果**: `Drops.md`（5大将来Track、Change Request 12項目、過去実績6件）および `Agent.md`（4大ドメイン規約）の配備完了。

### 【Drop 5】公開基盤整備 & 名称・出典改訂（2026-10-04）
- **背景・課題**: ローカルのみで閲覧されていたシステムを GitHub Pages 上で一般公開し、参考情報の日本国民統計を公的資料に合わせる必要があった。また機能の多面化に伴いシステム名称を実態に合わせる要望があった。
- **技術的変更内容**:
  1. Git リポジトリ初期化・`.gitignore` 作成・コミットを実施し、`gh repo create` により GitHub リポジトリ（`m03k0103/Giin`）へプッシュ、GitHub Pages を有効化。
  2. 国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8（2022年データ）に基づき、日本国民の平均年齢を **48.2歳**、中央値（中位数年齢）を **49.4歳** に更新し、出典リンクを掲載。有権者行を削除。
  3. システム名称を「国会議員 年齢データ可視化システム」から **「国会議員 属性データ可視化ダッシュボード」** へ変更し、`index.html`（title, h1）および `README.md` に反映。
- **定量成果**: GitHub Pages 公開完了（[https://m03k0103.github.io/Giin/](https://m03k0103.github.io/Giin/)）、公的統計資料リンク配備、名称変更完了。

### 【Drop 4】属性抽出拡張 & 出身校パーサー正規化（2026-08-16）
- **背景・課題**: 当選回数の表示・ソート対応、満年齢計算基準日の「当年1月1日時点」への変更、および出身校フィルタ新設の要望があった。また出身校抽出において、年号プレフィックス（「同五十六年」）、前置詞（「を受け」）、略称（「法政大卒」）、現校名括弧表記（「現大阪大学」）、教職記述の誤認など、多数のパース例外が存在していた。
- **技術的変更内容**:
  1. `scraper.py` に `extract_elections()` を実装し、当選回数の数値抽出およびテーブルソート対応。
  2. `app.js` の年齢計算関数を更新し、当年1月1日時点の満年齢を算出するよう統一。
  3. 出身校ドロップダウンフィルタを新設し、所属人数順でソート表示。
  4. 出身校パーサー（`clean_school_name`, `extract_school_and_faculty`）を大幅強化：
     - `私立`、`ICU` 等の接頭辞除去、`慶応`→`慶應` の正規化。
     - `〇〇大学(現△△大学□□学部)` の在籍当時校名抽出（ID 036: 大阪外国語大学、ID 594: 城西歯科大学）。
     - `ラ・サール高校` の表記統一（ID 633）。
     - `教鞭`、`教授`、`客員研究員`、`コーチ` などの職歴・教職記述の除外（ID 591: 不明化）。
     - 養護学校高等部等の特殊支援学校パターンの学部 `N/A` 対応。
- **定量成果**: 当選回数取得 100% 反映、当年1/1基準年齢計算適用、延べ80名超の出身校データ正常化。

### 【Drop 3】出身地データ可視化 & 出身地特定強化（2026-08-16）
- **背景・課題**: 都道府県別の議員分布をグラフで把握したいという要望、および経歴から出身地が「不明/外国」と誤判定されている議員の是正が必要であった。
- **技術的変更内容**:
  1. `index.html` および `app.js`、`style.css` に横棒グラフによる出身地別データセクションを新設（全体/衆/参切り替え、人数順/地域順ソート、表示対象切替、割合表示対応）。
  2. `scraper.py` の `extract_birthplace()` に政令市・主要市町村辞書（`CITY_TO_PREF`）と都府県省略パターン（「東京に誕生」「熊本生まれ」等）を配備。
  3. 出身地が「不明」または「外国」と判定されていた全37名を1名ずつ精査し、14名を国内都道府県に是正（4名は公式記述通り外国出身、残り21名は公式経歴に出身地記載なし）。
- **定量成果**: 出身地横棒グラフ配備、不明/外国判定者 37名中14名の都道府県特定完了。

### 【Drop 2】パーサー強化 & 個別ID更新機能（2026-08-16）
- **背景・課題**: 全件スクレイピング（約700名）には15〜20分を要するため、パーサー改修時に特定議員のみを即座に再取得・検証できる機能が必要であった。また、生年月日が未取得となる議員や、生年のみ・和暦西暦併記のパース漏れが存在していた。
- **技術的変更内容**:
  1. `scraper.py` に `-i` / `--id` オプションを新設し、単一・カンマ区切り指定IDの議員ページのみを直接再取得して `data.json` / `data.js` を数秒で更新・同期するロジックを実装。
  2. `parse_japanese_birthdate()` を強化し、生年のみのプロフィール（「1965年」）、和暦と西暦の併記、漢数字表記を適切に解析して生年月日を補足。
- **定量成果**: 個別ID更新処理（所要時間約1〜2秒/人）の実現、生年月日未取得・誤判定ゼロ化。

### 【Drop 1】初期基盤構築（2026-08-16）
- **背景・課題**: 日本の国会議員（衆議院・参議院）の年齢・基本情報を公式ウェブサイトのみを情報源として収集し、中立・客観的に可視化するツールの構築が求められた。
- **技術的変更内容**:
  1. `scraper.py` を実装し、衆議院・参議院の公式議員一覧および個別プロフィールから氏名、ふりがな、会派、生年月（日）をスクレイピングするパイプラインを構築。サーバー負荷軽減のため 1.0秒のスリープを設置。
  2. テストモード（`-t` / `--test`、各院5名取得）および全件データ自動退避・即時復元（`-r` / `--restore`）機能を実装。
  3. フロントエンド（`index.html`, `app.js`, `style.css`）を Vanilla JS で構築し、当年年齢計算、サマリーカード、会派別集計、全議員ソート・絞り込みテーブルを実装。
- **定量成果**: 衆議院465名・参議院247名（計712名）の初期データ収集完了、動的年齢計算ダッシュボードの構築完了。
