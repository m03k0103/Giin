# 国会議員 属性データ可視化ダッシュボード

衆議院公式ウェブサイトおよび参議院公式ウェブサイトを**一次情報源**とし、中立・網羅的なオープンデータである **Wikipedia / Wikidata を公認二次情報源（フォールバック）** として、日本の国会議員のデータ（生年月（日）、性別、当選回数、出身地、出身校等）を収集し、Webブラウザ上でアクセス当日時点の満年齢や各種属性を動的に計算・可視化・分析するダッシュボードです。

- **公開URL (Cloudflare Pages)**: [https://giin.sibw.dev/](https://giin.sibw.dev/)

## 構成ファイル（`[GI]` Giin / `[DP]` 政治資金データ基盤）
- `start.bat`: ローカルWebサーバーを自動起動し、既定ブラウザでダッシュボードを開く起動スクリプトです（デフォルトポート `8007`、フォールバックポート `8057`、二重起動防止・ポート状態記録機能付き）。
- `scraper.py`: 衆議院・参議院の公式ウェブサイトから基本情報および生年月（日）をスクレイピングし、`data.js` を生成する CLI です。**年齢そのものはデータとして保持せず、生年月（日）のみを保存します。** 公式サイト障害時や欠損時は Wikipedia / Wikidata へ自動フォールバックします。
- `update_seijishikin_year.py`: 総務省公表「国会議員関係政治団体の収支報告書一覧」URL からダウンロード・OCR 名寄せ・収支総額抽出・複数年度統合 (`seijishikin_summary.js`) を一気通貫で実行する CLI です。
- `giin/`: `[GI]` Giin ドメインモジュール群（`parsers.py`, `storage.py`, `wiki_client.py`, `soumu_crawler.py`, `member_mapper.py`, `finance_summary.py`, `member_name_db.py`）。
- `data/giin/`: `[GI]` 名寄せ辞書・紐づけ結果 JSON/CSV（`member_name_db.json`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`）。
- `pipeline/`・`run_batch.py`: `[DP]` 政治資金収支報告書 PDF 収集・OpenVINO 2-Pass OCR・クレンジング・ABR/NTA 名寄せ・Single-SSoT (`base.db` `core_*` + `v_public_*`) 構築・公開 DB/JS 出力モジュール群。
- `testing/giin/`・`testing/dp/`・`testing/run_test_suite.py`: 領域別回帰テストスイートおよび Design Quality Gate（`--scope {all,giin,dp}`）。
- `docs/ssot_architecture_and_er.md`: 3リポジトリ責務分離・Single-SSoT データフロー図・ER図。
- `requirements.txt`: 実行に必要なPython依存パッケージです。
- `index.html`, `app.js`, `style.css`, `data.js`, `party_colors.js`, `seijishikin_summary.js`, `seijishikin_donors.js`: `[GI]` フロントエンド公開アセット群。
- `Drops.md`: 継続的改善ロードマップおよび実施記録を一元管理するマスタードキュメントです。
- `AGENTS.md`: プロジェクト固有のドメイン規約および運用ルールです。
- `README.md`: 本ドキュメントです。

## 動作要件
- Python 3.8以上
- モダンブラウザ (Chrome, Edge, Firefox, Safari等)

## セットアップと実行手順

1. **Pythonパッケージのインストール**
```bash
pip install -r requirements.txt
```

2. **データ収集スクリプトの実行**

- **テスト実行（衆議院・参議院 各5名ずつ迅速に取得）:**
```bash
python scraper.py --test
# または短縮形
python scraper.py -t
```
> サーバ側への負荷軽減と動作確認のため、各議院5名（計10名）のみを高速に取得します。

- **全件取得（全議員 約700名超）:**
```bash
python scraper.py
```
> サーバーへの負荷軽減（robots.txtおよびマナー遵守）のため、リクエスト間に1秒以上のスリープ（`time.sleep(1.0)`）を設けています。そのため、全議員の取得には約15分〜20分を要します。インテリジェントマージルールにより、二次ソース補完属性（性別、生年月日の月日、出身地等）は自動的に整合性を保って継承されます。

- **件数指定実行:**
```bash
python scraper.py --limit 10
# または短縮形
python scraper.py -l 10
```

- **指定IDのデータのみ更新（個別更新）:**
```bash
# 単一のIDを指定して更新
python scraper.py -i 001

# 複数のIDをカンマ区切りで指定して更新
python scraper.py -i 001,006,010
```
> 指定した議員のみのプロフィールページを直接再取得して最新のパース結果（生年月日、出身地、出身校、学部名等）で `data.js` を高速に更新します（公式取得障害や属性欠損時は Wikipedia / Wikidata へ自動フォールバック）。

- **Wikipedia / Wikidata による欠損属性補完 (`--wiki-enrich`):**
```bash
# 全件の「不明」属性を自動補完
python scraper.py --wiki-enrich

# 特定IDのみ補完
python scraper.py --wiki-enrich -i 056,226
```
> 公式プロフィールに出身地や生年月日（月日）が記載されていない議員レコードに対し、Wikipedia / Wikidata から安全に属性を照会・補完します（生年のフォント色は通常色のまま維持し、補完された月日・日および出身地のみをオレンジ色フォント表示。インテリジェントマージにより確定済み属性は安全に保護・継承）。

- **全件データの復元（テスト実行後に全件データへ戻す場合）:**
```bash
python scraper.py --restore
# または短縮形
python scraper.py -r
```
> テスト実行（`--test`）時に既存の全件データがある場合、自動的に `data_full.js` へ退避されます。`--restore` を実行することで、再スクレイピング不要で即座に全件データを復元できます。

3. **Webページの閲覧**
以下のいずれかの方法で閲覧できます。

- **方法A：`start.bat` からワンクリック起動（推奨・最も簡単）**
  `start.bat` をダブルクリック（またはコマンドラインから実行）するだけで、ローカルサーバーが自動起動し、既定ブラウザでダッシュボードが開きます。
  - デフォルトポート `8007`（衝突時は自動でフォールバックポート `8057`）を使用します。
  - すでにサーバーが稼働中の場合は二重起動せず、既存のサーバーを開きます。

- **方法B：直接ブラウザで開く（ファイル直開き）**
  エクスプローラー等から `index.html` をダブルクリックしてブラウザで開くだけで、データが正常に表示されます（Webサーバーの起動は不要です）。

- **方法C：手動でローカルWebサーバーを起動して開く**
```bash
python -m http.server 8007
```
  ブラウザで `http://localhost:8007` にアクセスしてください。

## 主な機能
- **動的年齢計算**: 保存された「生年月（日）」データを元に、フロントエンド（JavaScript）側で**アクセス当日時点**の満年齢を動的に計算します。
- **サマリー**: 衆議院・参議院ごとの平均年齢・中央値・最高年齢・女性議員数（比率）と、日本国民（全体）との比較が可能です。
- **会派別データ**: 各政党・会派ごとの平均年齢・中央値・最高年齢・所属人数を一覧表示します。
- **出身地別データ（棒グラフ）**: 都道府県別・日本国外の議員数を横棒グラフで視覚化します（不明は0件前提で非表示）。議院別（全体/衆議院/参議院）、性別表示切替（色分けあり/なし）、並び順（デフォルト：地域順 / 議員数順 / 女性比率が高い順・低い順）、表示対象（出身者がいる地域のみ/上位20地域/全国47都道府県＋日本国外）の切り替え、各地域の「女性比率バッジ」の常時表示に対応しています。
- **年代別データ（棒グラフ）**: 20代から80代までの各世代の議員数を横棒グラフで視覚化します。議院別（全体/衆議院/参議院）の絞り込み、並び順（若い順/高い順/議員数順/女性比率が高い順・低い順）の変更に加え、「性別の色分けあり（男性・女性スタックバー＋凡例表示）」と「性別の色分けなし（単色バー）」の切り替え、各世代の「女性比率バッジ」の常時表示に対応しています。
- **個別リスト**: 全議員のID、氏名、議院、会派、当選回数、生年月日、年齢、性別、出身地、出身校、政治団体、収入額（本年の収入額）、支出額（支出総額）の全13列を一覧表示します（最大幅 `1520px` のワイドレイアウト＆見切れ・縦折り返し抑制）。「議院」「性別」「会派」「出身地」「出身校」による複合絞り込みと、**「収支年度」切替（デフォルト最新年度）**、および「ID」「氏名」「会派」「当選回数」「年齢」「性別」「出身地」「出身校」「R○収入額」「R○支出額」列での昇順・降順ソートが可能です（収支未該当 `-` は昇順・降順問わず常に末尾に配置）。複数の国会議員関係政治団体を保有する議員は、団体名を改行並記し、金額を合算表示します。氏名をクリックすると詳細ポップアップ（ふりがな・学部名を含む全属性、関係政治団体の団体別収支内訳・合計行・総務省PDFリンク・複数年度時ポップアップ内年度切替タブ、公式プロフィールリンク）が表示され、氏名横の `🔗` アイコンから直接公式プロフィールページを開くことができます。

## 情報源
- **一次情報源**:
  - 衆議院公式ウェブサイト（https://www.shugiin.go.jp/）
  - 参議院公式ウェブサイト（https://www.sangiin.go.jp/）
- **公認二次情報源（フォールバック）**:
  - Wikipedia 日本語版（https://ja.wikipedia.org/）
  - Wikidata（https://www.wikidata.org/）
- **日本国民年齢データ（参考情報）**:
  - 国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8「都道府県別人口の平均年齢，中位数年齢および年齢構造指数：2022年」（https://www.ipss.go.jp/syoushika/tohkei/Popular/P_Detail2024.asp?fname=T12-08.htm）に基づく
- **国会議員関係政治団体 政治資金収支報告書データ（総務省公表資料）**:
  - 出典：総務省ホームページ「定期公表 総務大臣届出の国会議員関係政治団体の収支報告書」（令和6年分：https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20251128/SG/index.html）
  - 公共データ利用規約（第1.0版）に基づき出典を記載のうえ、PDF 1枚目の「公職の候補者の氏名」による名寄せ ID 紐づけデータ（`data/giin/seijishikin_member_map.json` / `data/giin/seijishikin_member_map.csv`）および 2ページ目「収支の総括表」から抽出した年度別集計データ（複数年度対応 `seijishikin_summary.js`）を収録しています（都道府県選挙管理委員会届出分は対象外。PDF 本体格納先 `seijishikin_reports/` は `.gitignore` 対象）。

## 政治資金収支報告書 PDF 取得・名寄せ DB・次年度データ更新

次年度の収支報告書一覧 URL が公開された際は、ワンストップ CLI `update_seijishikin_year.py` により過去年度を保持したまま一括反映できます（詳細手順は [docs/seijishikin-annual-update.md](docs/seijishikin-annual-update.md) を参照）。

1. **次年度データの一括取得〜OCR〜複数年度反映（推奨）**
   ```bash
   python update_seijishikin_year.py \
     --url "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html" \
     --fiscal-year "令和7年"
   ```
   - `giin/soumu_crawler.py` → `giin/member_mapper.py` → `giin/finance_summary.py` を一気通貫で実行し、既存年度を保持したまま `seijishikin_summary.js` を更新します。
   - 自動検算未確定 PDF がある場合は `seijishikin_reports/<公開ID>/review_pending.json` と `review_sheet_*.png` を自動出力するため、年度別補正ファイル（`seijishikin_overrides/<公開ID>.json`）へ確定値を追記後に `--rebuild-only` を実行してください。

2. **個別スクリプトによる段階実行・保守**
   ```bash
   # 名寄せマスター DB 更新
   python -m giin.member_name_db
   # 指定 URL の PDF ダウンロード
   python -m giin.soumu_crawler --url "<SG_INDEX_URL>" --delay 0.7
   # PDF 1枚目 OCR & ID 紐づけ
   python -m giin.member_mapper --reports-dir seijishikin_reports/<公開ID> --fiscal-year "<令和○年>"
   # 2ページ目 収支抽出 & キャッシュ・オーバーライドからの再構築
   python -m giin.finance_summary --rebuild-only
   ```

## セキュリティスキャン (OWASP ZAP DAST)

GitHub Actions (`.github/workflows/zap-dast.yml`) により、PR / `main` プッシュ時のベースラインスキャンおよび定期フルスキャンを実施します。ローカル再現手順・`.zap/rules.tsv` の調整方法は [docs/security-scan.md](docs/security-scan.md) を参照してください。
