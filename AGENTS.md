# 国会議員ダッシュボード & 政治資金データ基盤 開発規約 (AGENTS.md)

本ドキュメントは、`d:\dev\Giin`（Data Platform `[DP]` ＋ 国会議員ダッシュボード `[GI]`）で作業するすべての AI Agent（Gemini 4 Neon 推論層 / Carbon 実行層 含む）に対する **アーキテクチャ境界・不変条件・検証ゲート** を定めたものです。

> [!IMPORTANT]
> **共通規範と詳細設計（Progressive Disclosure）**:
> - 共通行動規範（Implementation Plan 事前承認・コマンド自律実行・Git ブランチ/即時 Push・`Drops.md` 運用・客観的表現・Windows UTF-8 対策）は [`GLOBAL_RULES.md`](file:///C:/Users/m03k0/.gemini/antigravity/rules/GLOBAL_RULES.md) を遵守してください。
> - 詳細仕様は必要時のみ以下を参照し、本ファイルとコード・テスト間の二重定義を増やさないこと：
>   - 全体構成・データフロー・ER 図: [`docs/ssot_architecture_and_er.md`](file:///d:/dev/Giin/docs/ssot_architecture_and_er.md)
>   - 基本DB・22様式・`core_*` 詳細定義: [`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md)
>   - 総務省・都道府県テンプレート列定義: [`docs/template_table_definitions.md`](file:///d:/dev/Giin/docs/template_table_definitions.md)
>   - 横断ロードマップ・履歴: [`Drops.md`](file:///d:/dev/Giin/Drops.md)

---

## 1. リポジトリ責務と単一 SSoT 境界（完全片方向契約）

`d:\dev\Giin` 内の `[DP]`（Data Platform）がすべての原票・辞書を一元管理し、`[GI]`（Giin）および外部 `[FM]`（`D:\dev\FundMesh`）へ **片方向でのみ** エクスポートする（`[DP]` から `[GI]` 側出力ファイルへの逆参照、および `[GI]` 側からの PDF/OCR 直接参照は禁止）。

| 領域 | コード・入力正本 | 主な生成成果物 | 配信境界・制約 |
|:---|:---|:---|:---|
| **`[DP]` Data Platform** | `pipeline/`, `scraper.py`, `run_batch.py`, `scripts/`<br>正本: [`pipeline/paths.py`](file:///d:/dev/Giin/pipeline/paths.py)（`GIIN_PRIVATE_DATA_DIR` / `.local_paths.json` 経由、`D:\local_data\Giin\private\phase1_r7_refresh\base.db` 等・未設定時は `data/private/`）＋ [`party_colors.json`](file:///d:/dev/Giin/pipeline/cleansing/dictionaries/party_colors.json) | `data/political_funds_public.db`（12テーブル）<br>[`data.js`](file:///d:/dev/Giin/data.js)・[`member_name_db.json`](file:///d:/dev/Giin/data/giin/member_name_db.json)<br>[`party_colors.js`](file:///d:/dev/Giin/party_colors.js)・[`seijishikin_summary.js`](file:///d:/dev/Giin/seijishikin_summary.js)・[`seijishikin_donors.js`](file:///d:/dev/Giin/seijishikin_donors.js) | `base.db`（外部配置推奨）および `public.db`（`> 100 MB`）は Git 管理外（`seijishikin_reports/` も同様） |
| **`[GI]` Giin UI** | `giin/`, `index.html`, `app.js`, `style.css`, `functions/`, `testing/giin/` | `dist/`（Cloudflare Pages `https://giin.sibw.dev/` 用 9 ファイル） | `file://` 直接閲覧と Cloudflare Pages 両立のため `data.js`（`window.DIET_DATA`・`data.json` 廃止）等すべて **単一ファイル `< 25 MiB`** を維持 |
| **`[FM]` FundMesh** | `D:\dev\FundMesh`（別リポジトリ） | 空間タイル JSON＋Compact D1 | `GIIN_DIR/data/political_funds_public.db` **1 ファイルのみ**を片方向読取（`parties.color_hex` 内包・`party_colors.js` 参照禁止） |

---

## 2. 絶対不変条件（Hard Invariants / Deterministic-First 推測禁止境界）

AI による推測補完・暗黙フォールバックによるデータ汚染を防ぐため、以下を絶対不変条件とする：

1. **国会議員属性のソース制限・動的年齢計算（`[DP]` / `[GI]`）**
   - **情報源**: 一次情報源は衆議院・参議院公式サイトのみ。欠損補完の公認二次情報源は **Wikipedia / Wikidata のみ**とし、特定政党サイトや推測での補完は禁止する。
   - **生年月日の月日補完・性別表示**: 年（および月）が一次情報源と一致する場合にのみ月日を補完し、`secondary_fields`（`birthdate_day` / `birthdate_month_day` / `gender` 等）へ記録する。UI 上で二次情報源由来箇所および性別（`"男性"` / `"女性"`）は `.source-wiki` で識別表示する。
   - **年齢数値の非保持**: `base_diet_members` および `data.js` には生年月（日）のみ保持し年齢数値は保存しない。年齢は [`app.js`](file:///d:/dev/Giin/app.js) の `calculateAge(birthdate, refDate)` がアクセス当日基準で動的算出する（未判明時は `-`）。
   - **参考国民統計**: 国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8（2022年データ：平均 **48.2歳** / 中央値 **49.4歳**）を公認出典とし、有権者統計は掲載しない。
   - **正規化とインテリジェントマージ**: 属人フラグ `manualLock` は廃止済み。属性抽出（会派・都道府県/`日本国外`/`不明`・学校名・職歴除外・当選回数）の詳細仕様は [`giin/parsers.py`](file:///d:/dev/Giin/giin/parsers.py) および [`testing/giin/test_parsers.py`](file:///d:/dev/Giin/testing/giin/test_parsers.py) を正本とし、`scraper.py` 再取得時は二次補完属性・`base_diet_member_aliases` を非破壊で継承する。

2. **政治資金・名寄せの推測禁止境界（`[DP]`）**
   - **住所解決**: ローカルデジタル庁 ABR ジオコーダ REST サーバー（Port `8013`）のみを使用し、廃止済みのルールベース自治体推測を復活させない。
   - **名寄せ統合**: Embedding ER（[`pipeline/entity_resolution/`](file:///d:/dev/Giin/pipeline/entity_resolution)）は候補提示のみ行い、自動マージは禁止する（`merge_entities_cluster()` は人手承認済み CSV `decision == 'approve'` 経由でのみ実行）。
   - **収支金額の補正**: `seijishikin_overrides/<公開ID>.json` への記録は、原本 PDF 目視および会計恒等式検証を経た確定値のみ許可する。

3. **個人情報保護（匿名化ゲート）・Fail-Fast・アトミック永続化**
   - **匿名化ゲート**: `v_public_*` ビューから公開用 DB を出力する際、秘密列（`full_address`, `payer_address`, `payee_address`, `private_address_key`, `entity_id`）を SQL 射影で物理除外し、個人の `office_address` は空文字化する。
   - **Fail-Fast**: 必須リソース（`base.db`、`base_diet_members`、ABR Port `8013`、NTA 586 万社索引、[`party_colors.json`](file:///d:/dev/Giin/pipeline/cleansing/dictionaries/party_colors.json)）が不在・空・異常な場合はフォールバックせず即停止する。
   - **アトミック永続化と分割コミット**: 配信 JS/JSON は一時ファイル `.tmp` 経由で `os.replace()` 置換する。`base.db` 同期（`sync_batch_db_to_base_db`）および PDF 登録（`register_pdf_files`）は既定 **50 件分割コミット**（途中異常時は未確定バッチのみロールバック）を維持する。

---

## 3. 4 層パイプライン運用原則（L0〜L3）と主要 CLI

### 3.1 全体再 OCR 回避原則（L0〜L3 分離）

```text
[L0: 画像OCR層 (batch.db)]               ← 完了済（全体再実行しない）
   ↓ (未エンリッチの相手先行のみ: 数十秒)
[L1: 差分ENRICH層 (batch.db)]            ← 相手先様式 未エンリッチ行のみ対象
   ↓ (テキスト再パース・恒等式検算: 数分 / OCRゼロ)
[L2: 構造化・自動検算ゲート (base.db)]   ← base.db で不一致パターン一括監査
   ↓ (名寄せ・公開DB・JS・ローカルD1: 数分 / OCRゼロ)
[L3: 公開成果物 / FundMesh ローカルD1]   ← 本番反映前に実画面・数値検証
```

- **L0（画像 OCR 層）**: パーサや名寄せ・集計ロジック改修のために全体再 OCR を行わない（新規様式やセル分割異常の特定 `job_id` のみに限定）。
- **L1（差分 ENRICH 層）**: 住所・法人番号・Entity ID 付与は相手先情報を持つ様式（`その4, 5, 7, 8, 11, 12, 14, 15, 16`）の未エンリッチ行のみを対象とし、他様式や既エンリッチ行を再処理しない。
- **L2（構造化・自動検算ゲート）**: 下流再構築前に `base.db` 全体で会計恒等式チェック（`INCOME_BREAKDOWN_MISMATCH`, `SUMMARY_*_MISMATCH`, `CROSS_FORM_*`）を監査し、保存済み `raw_text` と決定的ルールで潰し込む。
- **L3（ローカル UI・検証層）**: 本番リモート反映前に `exporters.py`・`build_pages_dist.py`・FundMesh ローカル連携で数値と実画面を確認する。

### 3.2 主要 CLI コマンド早見表

| 用途 | コマンド例 | 補足 |
|:---|:---|:---|
| 国会議員 全件取得→`base.db` 格納＆出力 | `python scraper.py` | テスト時は `-t`（本番 `base.db` 非汚染・`data_full.js` 退避）、`-r` で復元 |
| 国会議員 指定ID更新 / Wiki補完 | `python scraper.py -i 001,006` / `--wiki-enrich` | 欠損補完は `--wiki-enrich -i 056,226`、DB 格納のみは `--no-export` |
| `base.db` → 公開成果物 個別出力 | `python -m pipeline.exporters --public-db ... --data-js data.js --member-name-db data/giin/member_name_db.json --party-colors-js party_colors.js --summary-js seijishikin_summary.js --donors-js seijishikin_donors.js` | 必要な出力フラグのみ指定可（[`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py)） |
| Stage 4 SSoT 一括再構築＆監査 | `python scripts/run_phase1_refresh.py --production --stage4-only` | Stage 0 整合ガード（[`pipeline/db_guard.py`](file:///d:/dev/Giin/pipeline/db_guard.py)）後に `core_*` 再構築＋全成果物出力＋整合監査を実行 |
| 安全スナップショット取得 | `python scripts/backup_private_dbs.py` | WAL 非依存の `backup()` で検証済スナップショット作成（`--include-all` / `--upload-gdrive` 対応） |
| Cloudflare Pages `dist/` 生成・検査 | `python scripts/build_pages_dist.py` | 全配信ファイルの `< 25 MiB` 上限を検証 |

---

## 4. 検証ゲート & 並列エージェント運用規約（Neon / Carbon 最適化）

### 4.1 変更スコープ別の最小十分検証ゲート

変更内容に応じて過剰な全件再実行を避けつつ、該当スコープのゲートを必ず全通過させること：

| 変更領域 | 必須検証コマンド | 合格基準 |
|:---|:---|:---|
| **`[GI]` UI・パーサー・静的資産のみ** | `.venv\Scripts\python.exe testing/run_test_suite.py --scope giin` | Gate 1・Gate 2 (`testing/giin/*`)・Gate 3・Gate 4 全合格（ABR 不要・数秒） |
| **`[DP]` SSoT・エクスポータ単体変更** | `.venv\Scripts\python.exe -m unittest testing/dp/test_core_ssot.py testing/dp/test_abr_and_nta_api.py -v` | 変更領域関連の単体テスト全合格 |
| **全体統合・マージ前最終検証** | `.venv\Scripts\python.exe scripts/start_abr_server.py` 後に `.venv\Scripts\python.exe testing/run_test_suite.py` | Gate 1〜4（`scope=all`）および `py_compile` 全項目 Exit `0` |

### 4.2 並列エージェント・Worktree 安全規約

1. **既存 WIP がある場合の隔離 (`git worktree`)**: `git status` 上に他タスクの未コミット変更（例: 継続中のパイプライン改修やデータ抽出結果）が存在する場合、作業ツリーへ直接上書き・一括 `git add` を行わず、専用 `git worktree` で隔離実装・検証・Push すること。
2. **共有ローカルサービス（ABR Port `8013`）の保護**: `scripts/start_abr_server.py --stop` は他セッションまたはバックグラウンドのバッチ抽出・テストプロセスが ABR を利用中の場合に障害を引き起こすため、共有環境では無断停止しないこと。
3. **排他と非破壊原則**: `data/private/phase1_r7_refresh/base.db` への接続は WAL モード・`timeout=30.0` 以上・50 件分割コミットを前提とし、既存テーブルの破壊的マイグレーションを単発スクリプトで無断実行しないこと。

---

## 5. DB エクスポート CSV フォーマット標準規約

SQLite DB（基本 DB・バッチ抽出 DB・公開 DB 等）のテーブルまたはビューを CSV へエクスポートする際は、以下を標準仕様とする：

1. **ヘッダ行構成（必須）**:
   - **1 行目**: カラム物理名（英語識別子。例: `report_uid`, `fiscal_year`, `org_name_raw`）
   - **2 行目**: カラム論理名（テーブル定義書準拠の日本語名称。例: `論理報告書ID`, `対象会計年度`, `政治団体の名称_原文`）
   - **3 行目以降**: データ行（0 件の空テーブルでも 1・2 行目は必ず出力）
2. **DB の `NULL` と `0` の判別（必須）**:
   - 原本から未検知の項目は空文字や `0` で補完せず **`NULL`** として登録・出力し、原本に **`0`**（数値 `0`・チェックなし `0`）がある項目は **`0`** のまま出力する。
3. **文字コード**: Excel 文字化け防止と Python 連携の両立のため、**UTF-8 with BOM（`encoding='utf-8-sig'`）** で出力する。
