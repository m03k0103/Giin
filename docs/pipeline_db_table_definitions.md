# PDF抽出パイプライン DB テーブル定義書

> 対象システム: 政治資金収支報告書 PDF バッチ抽出・クレンジング・名寄せパイプライン (`D:\dev\Giin`)  
> スキーマ定義ソース: [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py)、[`pipeline/entity_id/registry.py`](file:///d:/dev/Giin/pipeline/entity_id/registry.py)、[`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py)  
> 関連ドキュメント: [`docs/template_table_definitions.md`](file:///d:/dev/Giin/docs/template_table_definitions.md)（様式テンプレート列定義書） / [`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md)（全 22 様式別 基本DB & 統合マスターDB変換設計書）

---

## 1. SQLite 接続設定（PRAGMA）

[`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py#L26-L37) の `connect_db()` により、バッチ抽出 DB 接続時は以下の PRAGMA が自動適用されます。

| PRAGMA | 設定値 | 目的 |
|:---|:---|:---|
| `journal_mode` | `WAL` | 並列参照と 1 ページ原子的コミットの両立 |
| `synchronous` | `NORMAL` | WAL モード下での安全な書き込み性能の確保 |
| `busy_timeout` | `5000` | Windows/マルチスレッド環境でのロック待機（5,000 ms） |
| `foreign_keys` | `ON` | `CASCADE` 削除を含む外部キー整合性の強制 |

---

## 2. 第1部：Pipeline バッチ抽出 DB（全 6 テーブル）

`run_batch.py` が PDF をページ単位で OCR・テキスト抽出・クレンジング・名寄せした結果を格納する SQLite DB のテーブル定義です（`pipeline/db.py` `init_schema()` ＋ `pipeline/entity_id/registry.py` `init_entity_schema()` により構築）。

> [!NOTE]
> **次期「様式別 基本DB」との位置づけ**: 現行の `extracted_rows` は全様式を汎用 22 列へ縦持ち格納する構造です。様式固有項目（表紙の団体区分・資金管理団体/国会議員関係区分、あっせん期間、パーティー支払者数・開催場所、資産・不動産利用現況、宣誓書、15号・16号様式等）を欠落なく保持し、下流の統合マスターDBへ抜粋・集計する次期アーキテクチャは [`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md) に定義されています。

### 2.1 ER 図

```mermaid
erDiagram
    pdf_files ||--o{ page_jobs : "file_id (CASCADE)"
    page_jobs ||--o{ extracted_rows : "job_id (CASCADE)"
    pdf_files ||--o{ extracted_rows : "file_id (CASCADE)"
    entities ||--o{ extracted_rows : "entity_id (論理参照)"
    entities ||--o{ entity_id_aliases : "new_entity_id (論理参照)"

    pdf_files {
        INTEGER file_id PK
        TEXT file_path UK
        TEXT file_hash
        INTEGER total_pages
        TEXT registered_at
    }
    page_jobs {
        INTEGER job_id PK
        INTEGER file_id FK
        INTEGER page_no
        TEXT status
        INTEGER retry_count
        INTEGER needs_review
        TEXT error_message
        TEXT updated_at
    }
    extracted_rows {
        INTEGER row_id PK
        INTEGER job_id FK
        INTEGER file_id FK
        INTEGER page_no
        TEXT section_type
        TEXT item_name
        INTEGER amount
        TEXT date_str
        TEXT payer_or_payee
        TEXT address
        TEXT occupation
        TEXT remarks
        REAL confidence
        TEXT entity_id
        TEXT confidence_flags
    }
    entities {
        TEXT entity_id PK
        TEXT entity_type
        TEXT canonical_name
        TEXT entity_key
        TEXT prefecture
        TEXT pref_code
        TEXT occupation
        TEXT diet_member_id
        TEXT corporate_number
        TEXT private_address_key
        TEXT status
        TEXT merged_into_id
    }
    entity_id_aliases {
        TEXT old_entity_id PK
        TEXT new_entity_id
        TEXT reason
        TEXT merged_at
    }
    entity_sequences {
        TEXT prefix PK
        INTEGER next_seq
    }
```

---

### 2.2 `pdf_files`（PDF ファイル管理テーブル）

バッチ対象として登録された収支報告書 PDF ファイルのメタ情報と重複・改変検知用ハッシュを保持します。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `file_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | ファイル内部 ID |
| `file_path` | `TEXT` | `NOT NULL UNIQUE` | PDF ファイルのパス |
| `file_hash` | `TEXT` | `NOT NULL` | ファイル内容の SHA-256 ハッシュ |
| `total_pages` | `INTEGER` | `NOT NULL` | PDF の総ページ数 |
| `registered_at` | `TEXT` | `NOT NULL` | 登録日時（UTC ISO-8601 `YYYY-MM-DDTHH:MM:SSZ`） |

---

### 2.3 `page_jobs`（ページ単位ジョブ管理テーブル）

中断・レジューム対応のため、PDF の各ページを 1 ジョブとして処理状態・リトライ・要確認フラグを管理します。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `job_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | ジョブ ID |
| `file_id` | `INTEGER` | `NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE` | 対象 PDF ファイル ID |
| `page_no` | `INTEGER` | `NOT NULL` | 対象ページ番号（1 始まり） |
| `status` | `TEXT` | `NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'done', 'error'))` | ジョブ処理状態 |
| `retry_count` | `INTEGER` | `NOT NULL DEFAULT 0` | ゾンビ復旧・再実行回数 |
| `needs_review` | `INTEGER` | `NOT NULL DEFAULT 0` | 検算不一致や低信頼度による目視確認フラグ（`0`/`1`） |
| `error_message` | `TEXT` | `NULL` 許容 | エラー発生時の詳細メッセージ |
| `updated_at` | `TEXT` | `NOT NULL` | 最終更新日時（UTC ISO-8601） |

- **一意制約**: `UNIQUE (file_id, page_no)`
- **インデックス**:
  - `idx_page_jobs_status` (`status, file_id, page_no`)
  - `idx_page_jobs_review` (`needs_review, status`)

---

### 2.4 `extracted_rows`（抽出・クレンジング・名寄せ済み明細行テーブル）

PDF の各ページから様式パーサー（[`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)）で抽出した生データと、後処理（[`pipeline/postprocess.py`](file:///d:/dev/Giin/pipeline/postprocess.py)・`pipeline/cleansing/`・`pipeline/entity_id/`）によるクレンジング・名寄せ結果を保持します。  
※既存 DB に対しては `init_schema()` 実行時に `ALTER TABLE` による拡張 8 列の非破壊マイグレーションが自動適用されます。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `row_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | 明細行 ID |
| `job_id` | `INTEGER` | `NOT NULL REFERENCES page_jobs(job_id) ON DELETE CASCADE` | 抽出元ページジョブ ID |
| `file_id` | `INTEGER` | `NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE` | 抽出元 PDF ファイル ID |
| `page_no` | `INTEGER` | `NOT NULL` | 抽出元ページ番号 |
| `section_type` | `TEXT` | `NULL` 許容 | 様式タイトル（例: `その7（寄附の内訳）`, `その13（支出の総括表）`, `15号様式...`） |
| `item_name` | `TEXT` | `NULL` 許容 | 項目名・支出の目的・摘要・パーティー名等 |
| `amount` | `INTEGER` | `NULL` 許容 | 抽出金額（円）。`16号様式` 等金額列のない様式は `NULL` |
| `date_str` | `TEXT` | `NULL` 許容 | 年月日文字列（例: `R7/1/8`） |
| `payer_or_payee` | `TEXT` | `NULL` 許容 | 寄附者・支払先・代表者等の生の氏名／名称 |
| `address` | `TEXT` | `NULL` 許容 | 生の住所／所在地 |
| `occupation` | `TEXT` | `NULL` 許容 | 生の職業／代表者氏名 |
| `remarks` | `TEXT` | `NULL` 許容 | 備考・事情（`15号様式`）等 |
| `raw_text` | `TEXT` | `NULL` 許容 | 行内セルを ` \| ` 結合した元の認識テキスト |
| `confidence` | `REAL` | `NULL` 許容 | OCR 認識の行単位最小信頼度（`0.0〜1.0`） |
| `cleaned_payer_or_payee` | `TEXT` | `DEFAULT ''` | クレンジング・表記正規化後の氏名／名称 |
| `payer_entity_key` | `TEXT` | `DEFAULT ''` | 氏名／名称から生成した名寄せ照合キー |
| `cleaned_address` | `TEXT` | `DEFAULT ''` | ABR ジオコーダー／正規化後の住所 |
| `address_entity_key` | `TEXT` | `DEFAULT ''` | 住所から生成した名寄せ照合キー |
| `postal_code` | `TEXT` | `DEFAULT ''` | 郵便番号（取得・補完時） |
| `cleaned_occupation` | `TEXT` | `DEFAULT ''` | 正規化後の職業 |
| `entity_id` | `TEXT` | `DEFAULT ''` | 付与された 13 桁統合エンティティ ID（後述 2.8 参照） |
| `confidence_flags` | `TEXT` | `DEFAULT '[]'` | 信頼度・検証警告フラグの JSON 配列文字列 |

- **インデックス**:
  - `idx_extracted_rows_job` (`job_id`)
  - `idx_extracted_rows_file_page` (`file_id, page_no`)
  - `idx_extracted_rows_entity_id` (`entity_id`)

---

### 2.5 `entities`（統合エンティティレジストリテーブル）

法人・政治団体・未特定法人・議員・一般個人を一意に名寄せ管理するマスターテーブルです。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `entity_id` | `TEXT` | `PRIMARY KEY` | 13 桁統合エンティティ ID（2.8 参照） |
| `entity_type` | `TEXT` | `NOT NULL CHECK (entity_type IN ('corporation', 'political_org', 'unidentified_corp', 'politician', 'individual'))` | エンティティ種別 |
| `canonical_name` | `TEXT` | `NOT NULL` | 代表表記名（正規化後名称） |
| `entity_key` | `TEXT` | `NOT NULL DEFAULT ''` | 照合用正規化キー |
| `prefecture` | `TEXT` | `NOT NULL DEFAULT ''` | 都道府県名 |
| `pref_code` | `TEXT` | `NOT NULL DEFAULT '00'` | JIS 都道府県コード（`00`＝全国・総務省/不明） |
| `occupation` | `TEXT` | `NOT NULL DEFAULT ''` | 代表職業（個人の名寄せ補助等） |
| `diet_member_id` | `TEXT` | `DEFAULT ''` | 国会議員 ID（`politician` 種別時） |
| `corporate_number` | `TEXT` | `DEFAULT ''` | 国税庁 13 桁法人番号（判明時） |
| `private_address_key` | `TEXT` | `DEFAULT ''`（※**非公開 DB のみ**） | 個人詳細住所の照合キー（`init_entity_schema(..., is_private=False)` の公開 DB では列自体を生成しない） |
| `status` | `TEXT` | `NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged'))` | 有効状態（統合済みは `'merged'`） |
| `merged_into_id` | `TEXT` | `DEFAULT ''` | `status = 'merged'` 時の統合先 `entity_id` |
| `created_at` | `TEXT` | `NOT NULL` | 作成日時（UTC ISO-8601） |
| `updated_at` | `TEXT` | `NOT NULL` | 更新日時（UTC ISO-8601） |

- **インデックス**:
  - `idx_entities_type_key` (`entity_type, entity_key`)
  - `idx_entities_status` (`status`)

---

### 2.6 `entity_id_aliases`（ID 統合・昇格エイリアステーブル）

未特定法人 `U...` が国税庁法人番号へ昇格した場合や、個人 `P...` が国会議員 `M...` へ統合された場合の旧 ID → 新 ID マッピングを保持し、`resolve_entity_id()` による推移解決を可能にします。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `old_entity_id` | `TEXT` | `PRIMARY KEY` | 旧 13 桁エンティティ ID |
| `new_entity_id` | `TEXT` | `NOT NULL` | 統合先の最新 13 桁エンティティ ID |
| `reason` | `TEXT` | `NOT NULL DEFAULT ''` | 統合・昇格理由 |
| `merged_at` | `TEXT` | `NOT NULL` | 統合日時（UTC ISO-8601） |

- **インデックス**:
  - `idx_entity_aliases_new` (`new_entity_id`)

---

### 2.7 `entity_sequences`（プレフィックス別連番採番テーブル）

13 桁エンティティ ID のうち、法人番号以外の 4 種別の連番カウンタを原子的に管理します。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `prefix` | `TEXT` | `PRIMARY KEY CHECK (prefix IN ('D', 'U', 'M', 'P'))` | ID プレフィックス |
| `next_seq` | `INTEGER` | `NOT NULL DEFAULT 1` | 次回払い出す 12 桁連番の整数値 |

---

### 2.8 13 桁統合エンティティ ID 体系

| ID フォーマット | `entity_type` | 対象 | 採番・取得元 |
|:---|:---|:---|:---|
| 13 桁数字（例: `1234567890123`） | `corporation` | 法人番号が特定された法人・団体 | 国税庁 法人番号全件索引 (`nta_corp_index.db`) / Web-API |
| `D` + 12 桁ゼロ埋め連番 | `political_org` | 政治団体 | `entity_sequences` (`prefix = 'D'`) |
| `U` + 12 桁ゼロ埋め連番 | `unidentified_corp` | 法人番号未特定の法人（後続昇格対象） | `entity_sequences` (`prefix = 'U'`) |
| `M` + 12 桁ゼロ埋め連番 | `politician` | 国会議員・公職者 | `entity_sequences` (`prefix = 'M'`) |
| `P` + 12 桁ゼロ埋め連番 | `individual` | 一般個人（寄附者・支出先等） | `entity_sequences` (`prefix = 'P'`) |

---

## 3. 第2部：下流の統合マスター DB（`political_funds_private.db` / `political_funds_public.db`）

パイプラインの抽出結果や報告書一覧は、[`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py) により二層 SQLite DB（個人情報含む `political_funds_private.db` と、個人詳細住所を物理除外した `political_funds_public.db`）へ統合され、Giin および FundMesh のデータソースとして利用されます。

### 3.1 統合マスター DB（`political_funds_private.db`）ER 図

> [!NOTE]
> `political_funds_private.db`（全 11 テーブル）は **`donors.full_address`**・**`income_details.payer_address`**・**`expense_details.payee_address`** の個人詳細住所列を保持します。公開 DB（`data/political_funds_public.db`）ではこれら 3 列を物理的に除外しています。

```mermaid
erDiagram
    prefectures ||--o{ source_urls : "pref_code"
    prefectures ||--o{ politicians : "pref_code"
    prefectures ||--o{ organizations : "pref_code"
    politicians ||--o{ organizations : "politician_id"
    politicians ||--o{ organization_politician_links : "politician_id"
    organizations ||--o{ organization_politician_links : "org_id"
    organizations ||--o{ organization_party_links : "org_id"
    parties ||--o{ organization_party_links : "party_id"
    organizations ||--o{ reports : "org_id"
    organizations |o--o{ expense_details : "recipient_org_id"
    reports ||--o{ income_details : "report_id"
    donors |o--o{ income_details : "donor_id"
    reports ||--o{ expense_details : "report_id"

    prefectures {
        TEXT pref_code PK
        TEXT pref_name
        TEXT region
    }
    source_urls {
        INTEGER source_url_id PK
        TEXT pref_code FK
        TEXT fiscal_year
        TEXT category
        TEXT status
        TEXT target_url
    }
    parties {
        INTEGER party_id PK
        TEXT party_name UK
        TEXT official_name
        TEXT color_hex
    }
    politicians {
        INTEGER politician_id PK
        TEXT diet_member_id UK
        TEXT name
        TEXT house
        TEXT party
        TEXT pref_code FK
        INTEGER elections
        TEXT gender
    }
    organizations {
        INTEGER org_id PK
        TEXT org_name
        TEXT org_category
        TEXT law_clause
        TEXT representative_name
        TEXT treasurer_name
        TEXT pref_code FK
        INTEGER politician_id FK
        TEXT org_source_pdf_name
    }
    organization_party_links {
        INTEGER party_link_id PK
        INTEGER org_id FK
        INTEGER party_id FK
        TEXT link_source
        REAL confidence
        INTEGER is_verified
    }
    organization_politician_links {
        INTEGER link_id PK
        INTEGER org_id FK
        INTEGER politician_id FK
        TEXT fiscal_year
        INTEGER is_primary
        TEXT match_status
    }
    reports {
        INTEGER report_id PK
        INTEGER org_id FK
        TEXT fiscal_year
        INTEGER carry_over_prev
        INTEGER income_current_year
        INTEGER total_income
        INTEGER total_expense
        INTEGER carry_over_next
        TEXT pdf_url
        TEXT org_source_pdf_name
        TEXT parse_status
        TEXT verified_status
    }
    donors {
        INTEGER donor_id PK
        TEXT donor_key UK
        TEXT donor_type
        TEXT donor_name
        TEXT full_address
        TEXT office_address
        TEXT prefecture
        TEXT occupation_raw
        TEXT occupation_category
    }
    income_details {
        INTEGER income_id PK
        INTEGER report_id FK
        INTEGER donor_id FK
        TEXT donor_type
        TEXT category
        TEXT payer_name
        TEXT payer_address
        TEXT office_address
        TEXT payer_prefecture
        TEXT payer_occupation
        INTEGER amount
        TEXT transaction_date
    }
    expense_details {
        INTEGER expense_id PK
        INTEGER report_id FK
        TEXT expense_group
        TEXT category
        TEXT sub_category
        TEXT purpose
        TEXT payee_name
        TEXT payee_address
        TEXT office_address
        TEXT payee_prefecture
        TEXT recipient_type
        INTEGER recipient_org_id
        INTEGER is_other_aggregate
        INTEGER amount
        TEXT transaction_date
    }
```

### 3.2 公開統合 DB（`data/political_funds_public.db`）の主要テーブル一覧

| テーブル名 | 役割・主な格納内容 | 公開 DB における個人情報保護ルール |
|:---|:---|:---|
| `prefectures` | 47 都道府県＋総務省 (`00`) マスタ（`pref_code` PK, `pref_name`, `region`） | — |
| `source_urls` | 総務省・47 都道府県選管の公表一覧 URL 管理（`source_url_id` PK, `pref_code`, `fiscal_year`, `target_url`, `sub_url`, `status`） | — |
| `parties` | 政党マスタ（`party_id` PK, `party_name` UNIQUE, `official_name`, `color_hex`） | — |
| `politicians` | 国会議員マスタ（`politician_id` PK, `diet_member_id` UNIQUE, `name`, `furigana`, `office_type`, `house`, `constituency`, `party`, `pref_code`, `elections`, `gender`, `profile_url`） | — |
| `organizations` | 政治団体マスタ（`org_id` PK, `org_name`, `org_category`, `law_clause`, `representative_name`, `treasurer_name`, `pref_code`, `politician_id`, `source_pdf_name`, `org_source_pdf_name`） | — |
| `organization_party_links` | 政治団体 ↔ 政党 紐づけ管理（`party_link_id` PK, `org_id`, `party_id`, `link_source`, `confidence`, `matched_rule`, `is_verified`） | — |
| `organization_politician_links` | 政治団体 ↔ 国会議員 紐づけ管理（`link_id` PK, `org_id`, `politician_id`, `fiscal_year`, `is_primary`, `match_status`, `ocr_verified`, `source_candidate_name`, `source_pdf_name`, `org_source_pdf_name`） | — |
| `reports` | 年度別収支報告書総括（`report_id` PK, `org_id`, `fiscal_year`, `carry_over_prev`, `income_current_year`, `total_income`, `total_expense`, `carry_over_next`, `pdf_url`, `local_pdf_path`, `source_pdf_name`, `org_source_pdf_name`, `parse_status`, `verified_status`, `grant_*`, `*_reconcile_status`） | — |
| `donors` | 名寄せ済み寄附者マスタ（`donor_id` PK, `donor_key` UNIQUE, `donor_type`, `donor_name`, `office_address`, `prefecture`, `occupation_raw`, `occupation_category`, `source_pdf_name`, `org_source_pdf_name`） | `full_address` 列を物理除外し、`office_address` も個人は空文字、`prefecture` のみ保持 |
| `income_details` | 収入明細（`income_id` PK, `report_id` FK, `donor_id` FK, `donor_type`, `category`, `payer_name`, `office_address`, `payer_prefecture`, `payer_occupation`, `occupation_category`, `amount`, `transaction_date`, `source_pdf_name`, `org_source_pdf_name`） | `payer_address` 列を物理除外し、個人の詳細住所は非格納 |
| `expense_details` | 全支出明細（`expense_id` PK, `report_id` FK, `expense_group`, `category`, `sub_category`, `purpose`, `payee_name`, `office_address`, `payee_prefecture`, `recipient_type`, `recipient_org_id`, `is_other_aggregate`, `amount`, `transaction_date`, `source_pdf_name`, `org_source_pdf_name`） | `payee_address` 列を物理除外し、個人の詳細住所は非格納 |

### 3.3 主要分析ビュー（`political_funds_public.db`）

| ビュー名 | 概要 |
|:---|:---|
| `v_organization_report_overview` | 政治団体・届出先・関連国会議員・報告書収支総括・PDF URL の横断一覧 |
| `v_organization_party_politician_links` | `org_party`（1:N）・`org_politician`（1:N:N）・`unlinked` の 3 系統 UNION ALL 重複排除リンク一覧 |
| `v_donor_politician_totals` | 寄附者 × 政治家 × 政治団体 × 年度別の寄附合計・件数集計 |
| `v_politician_donor_stats` | 国会議員 × 年度 × 寄附者種別（個人/法人/政治団体）ごとのユニーク人数・総額・平均額 |
| `v_politician_yearly_summary` | 国会議員 × 年度別の関連団体数・収入/支出総括合計 |
