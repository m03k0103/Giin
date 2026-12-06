# 政治資金収支報告書 基本DBテーブル定義書 & 統合マスターDB変換アーキテクチャ設計

> 対象システム: 政治資金収支報告書 PDF バッチ抽出・基本DB・統合マスターDB パイプライン (`D:\dev\Giin`)  
> 原票テンプレート: `Template/総務省.xlsx`（全 22 シート）・`Template/都道府県.xlsx`（全 21 シート）  
> 関連ドキュメント:
> - [`docs/template_table_definitions.md`](file:///d:/dev/Giin/docs/template_table_definitions.md)（様式テンプレート列定義書）
> - [`docs/pipeline_db_table_definitions.md`](file:///d:/dev/Giin/docs/pipeline_db_table_definitions.md)（現行汎用抽出 DB 6 テーブル & 統合マスター DB 11 テーブル定義書）
> - [`pipeline/form_specs.json`](file:///d:/dev/Giin/pipeline/form_specs.json) / [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py) / [`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py)

---

## 1. 全体アーキテクチャとデータベース層の責務

### 1.1 データ処理フロー（PDF → 基本DB → 統合マスターDB → 利用アプリ）

政治資金収支報告書 PDF に記載・報告されたすべての項目を欠落なく保持する **基本DB（Base DB）** を上流の唯一的原票データストアとして配置し、下流の **統合マスターDB（非公開／公開二層）** は基本DBから分析・可視化・公開に必要な項目を抜粋・集計・名寄せして生成するアーキテクチャを採用する。

```mermaid
flowchart LR
    PDF["収支報告書 PDF<br>(総務省 / 47都道府県)"]
    PIPE["Pipeline<br>(OCR / 様式パーサー / クレンジング / ABR / NTA 586万件 / 13桁ID)"]
    BASE["基本DB (非公開・原票全項目保持)<br>data/private/political_funds_base.db<br>共通管理5テーブル + 全22様式テーブル"]
    ETL["抜粋・集計・名寄せ・検算 ETL"]
    PRIV["統合マスターDB (非公開)<br>data/private/political_funds_private.db<br>11テーブル (個人詳細住所あり)"]
    PUB["統合マスターDB (公開)<br>data/political_funds_public.db<br>11テーブル (個人詳細住所3列物理除外) + 分析ビュー"]
    APP["Giin / FundMesh"]

    PDF --> PIPE --> BASE --> ETL --> PRIV --> PUB --> APP
```

### 1.2 データベース層ごとの責務・配置パス・公開ポリシー

| 層 | DB ファイル（標準パス） | 主な構成 | Git 管理 | 個人情報・機微情報ポリシー |
|:---|:---|:---|:---:|:---|
| **基本DB** | `data/private/political_funds_base.db` | 共通管理・名寄せ基盤 **5 テーブル**＋様式別 **22 テーブル**＋統合ビュー `v_base_report_summary` | 対象外<br>（`data/private/`） | **原票全項目非破壊保持**。個人詳細住所、`raw_text`、表紙の事務担当者氏名・電話番号、受付審査スタンプ、宣誓書押印、資産・借入・不動産詳細まで全量保持。 |
| **統合マスターDB<br>（非公開）** | `data/private/political_funds_private.db` | 統合マスター **11 テーブル**＋分析ビュー | 対象外<br>（`data/private/`） | 基本DBから抜粋・集計・名寄せした分析用マスター。個人詳細住所（`donors.full_address`, `income_details.payer_address`, `expense_details.payee_address`）および `entities.private_address_key` を保持。 |
| **統合マスターDB<br>（公開）** | `data/political_funds_public.db` | 公開 **11 テーブル**＋公開分析ビュー | 管理対象<br>（※将来 100MB 超過対応予定） | 非公開 DB から**個人詳細住所 3 列および `private_address_key` を物理除外**し、個人 `office_address` を空文字化した公開用 DB。`Giin` / `FundMesh` の単一ソース（SSoT）。 |

### 1.3 SQLite 接続設定（PRAGMA）

[`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py#L26-L37) と同一の WAL 設定を基本DB接続時にも適用し、ページ単位の並列表処理・レジューム・下流 ETL からの参照を両立する。

| PRAGMA | 設定値 | 目的 |
|:---|:---|:---|
| `journal_mode` | `WAL` | 並列参照と 1 ページ原子的コミットの両立 |
| `synchronous` | `NORMAL` | WAL モード下での書き込み性能と耐障害性の両立 |
| `busy_timeout` | `5000` | Windows・マルチスレッド環境でのロック待機（5,000 ms） |
| `foreign_keys` | `ON` | `ON DELETE CASCADE` を含む外部キー整合性の強制 |

---

## 2. 共通管理・名寄せ基盤テーブル（5テーブル）および共通列規約

### 2.1 共通管理・名寄せ基盤テーブル定義（現行 `pipeline/db.py` 拡張）

#### (a) `pdf_files`（PDF ファイル・報告書メタ管理テーブル）

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `file_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | ファイル内部 ID |
| `file_path` | `TEXT` | `NOT NULL UNIQUE` | PDF ファイルパス |
| `file_hash` | `TEXT` | `NOT NULL` | SHA-256 ハッシュ |
| `total_pages` | `INTEGER` | `NOT NULL` | PDF 総ページ数 |
| `jurisdiction_type` | `TEXT` | `NOT NULL DEFAULT 'national' CHECK (jurisdiction_type IN ('national', 'prefecture'))` | 届出先区分（`national`＝総務省 / `prefecture`＝都道府県選管） |
| `pref_code` | `TEXT` | `NOT NULL DEFAULT '00'` | JIS 都道府県コード（`'00'`＝総務省、`'01'`..`'47'`＝都道府県） |
| `fiscal_year` | `TEXT` | `DEFAULT ''` | 対象年度（例: `令和7年`） |
| `source_pdf_url` | `TEXT` | `DEFAULT ''` | 総務省・都道府県公表 PDF URL |
| `registered_at` | `TEXT` | `NOT NULL` | 登録日時（UTC ISO-8601） |

- **インデックス**: `idx_pdf_files_scope` (`jurisdiction_type, pref_code, fiscal_year`)

#### (b) `page_jobs`（ページ単位ジョブ・様式ルーティング管理テーブル）

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `job_id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | ジョブ ID |
| `file_id` | `INTEGER` | `NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE` | 対象 PDF ファイル ID |
| `page_no` | `INTEGER` | `NOT NULL` | ページ番号（1 始まり） |
| `form_no` | `INTEGER` | `NULL` 許容 | 判定された様式番号（`1..20`, `1015`, `1016`） |
| `layout_variant` | `TEXT` | `DEFAULT 'standard' CHECK (layout_variant IN ('standard', 'single_column', 'dual_column'))` | レイアウト種別（`その2（全国）`=`single_column` / `その2都`=`dual_column`） |
| `status` | `TEXT` | `NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'done', 'error'))` | ジョブ処理状態 |
| `retry_count` | `INTEGER` | `NOT NULL DEFAULT 0` | ゾンビ復旧・再実行回数 |
| `needs_review` | `INTEGER` | `NOT NULL DEFAULT 0` | 検算不一致・低信頼度による要目視フラグ（`0`/`1`） |
| `error_message` | `TEXT` | `NULL` 許容 | エラー詳細 |
| `updated_at` | `TEXT` | `NOT NULL` | 最終更新日時（UTC ISO-8601） |

- **一意制約**: `UNIQUE (file_id, page_no)`
- **インデックス**: `idx_page_jobs_status` (`status, file_id, page_no`)、`idx_page_jobs_review` (`needs_review, status`)、`idx_page_jobs_form` (`form_no, file_id`)

#### (c) 名寄せレジストリ 3 テーブル（`entities`, `entity_id_aliases`, `entity_sequences`）

[`pipeline/entity_id/registry.py`](file:///d:/dev/Giin/pipeline/entity_id/registry.py) で定義される 3 テーブルを基本DBへそのまま内包する（基本DBは非公開層のため `init_entity_schema(conn, is_private=True)` とし、`entities.private_address_key` 列を保持する）。詳細列定義は [`docs/pipeline_db_table_definitions.md`](file:///d:/dev/Giin/docs/pipeline_db_table_definitions.md#L171-L234) に準拠する。

| テーブル名 | PK | 主な役割 |
|:---|:---|:---|
| `entities` | `entity_id` (`TEXT`) | 13 桁統合エンティティマスター（`entity_type`: `corporation` / `political_org` / `unidentified_corp` / `politician` / `individual`, `canonical_name`, `entity_key`, `prefecture`, `pref_code`, `occupation`, `diet_member_id`, `corporate_number`, `private_address_key`, `status`, `merged_into_id`） |
| `entity_id_aliases` | `old_entity_id` (`TEXT`) | `U...` → 13桁法人番号昇格、および `P...` → `M...` 昇格の旧ID→最新ID推移解決テーブル |
| `entity_sequences` | `prefix` (`'D'/'U'/'M'/'P'`) | 法人番号以外の 4 プレフィックスの原子的 12 桁連番カウンタ |

### 2.2 全 22 様式テーブル 共通メタ列・行種別・クレンジング列規約

#### (a) 全 22 様式テーブル 共通トレーサビリティ列（必須 9 列）

第 4 章の個別テーブル定義では可読性のため略記（`[共通メタ 9 列]`）するが、全 22 テーブルの先頭・末尾に以下の 9 列を必ず持つ。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | 様式別レコード固有 ID |
| `file_id` | `INTEGER` | `NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE` | 抽出元 PDF ファイル ID |
| `job_id` | `INTEGER` | `NOT NULL REFERENCES page_jobs(job_id) ON DELETE CASCADE` | 抽出元ページジョブ ID |
| `page_no` | `INTEGER` | `NOT NULL` | 抽出元ページ番号（1 始まり） |
| `row_index` | `INTEGER` | `NOT NULL DEFAULT 0` | 同一ページ・様式内での出現行連番（0 始まり） |
| `confidence` | `REAL` | `NULL` 許容 | OCR 認識の行最小信頼度（`0.0〜1.0`） |
| `confidence_flags` | `TEXT` | `NOT NULL DEFAULT '[]'` | 警告・異常値検知フラグの JSON 配列 |
| `raw_text` | `TEXT` | `DEFAULT ''` | 当該行・項目群の元の認識テキスト（` \| ` 区切り結合等、非破壊保持） |
| `extracted_at` | `TEXT` | `NOT NULL` | 抽出・保存日時（UTC ISO-8601） |

#### (b) 明細様式 共通行種別列 (`row_kind`)

明細表形式（`その3`〜`その12`, `その14`〜`その16`, `その18`, `15号様式`）には、`この頁の小計`・`その他の寄附`・`その他の支出`・`1件10万円未満のもの`・`合計` 行が紙面に印字されている。これらをロスなく基本DBに保存しつつ下流集計での二重計上を構造的に防止するため、対象テーブルには以下の `row_kind` 列を設ける。

| `row_kind` 値 | 紙面上の対応行 | 下流集計（`income_details` / `expense_details`）での扱い |
|:---|:---|:---|
| `'detail'` | 個別明細行 | 個別取引レコードとしてそのまま抽出 |
| `'page_subtotal'` | `この頁の小計` | ページ検算専用。下流明細には**取り込まない** |
| `'other_aggregate'` | `その他の寄附` / `その他の支出` / `1件10万円未満のもの` | 報告書の小口一括行。実計上の基準値または検算検証に利用 |
| `'total'` | `合計` | 項目別・様式別合計突合専用。下流明細には**取り込まない** |

#### (c) 人物・法人・住所を持つ様式の共通クレンジング・名寄せ列（略記 `[名寄せ 8 列]`）

人物・団体名や住所を持つ様式（`その4`, `その5`, `その7`, `その8`, `その11`, `その12`, `その14`, `その15`, `その16`）は、原票値（`*_raw`）を非破壊保持した上で、後処理（`pipeline/cleansing/` + `AbrGeocoderResolver` + `nta_corp_index.db` + `EntityRegistry`）による正規化結果を同一行に併存させる。

| 列名 | データ型 | 制約 / デフォルト | 説明 |
|:---|:---|:---|:---|
| `cleaned_name` | `TEXT` | `NOT NULL DEFAULT ''` | 法人格統一・表記正規化後の氏名／名称 |
| `name_entity_key` | `TEXT` | `NOT NULL DEFAULT ''` | 異体字統一済み氏名照合キー |
| `cleaned_address` | `TEXT` | `NOT NULL DEFAULT ''` | ABR ジオコーダー・正規化後の住所／所在地 |
| `address_entity_key` | `TEXT` | `NOT NULL DEFAULT ''` | 住所照合キー |
| `postal_code` | `TEXT` | `NOT NULL DEFAULT ''` | 郵便番号（取得・補完時） |
| `prefecture` | `TEXT` | `NOT NULL DEFAULT '不明'` | 正規化都道府県（47都道府県 / `日本国外` / `不明`） |
| `cleaned_occupation` | `TEXT` | `NOT NULL DEFAULT ''` | 正規化後の職業（職業列がない様式では空文字） |
| `entity_id` | `TEXT` | `NOT NULL DEFAULT ''` | 付与された 13 桁統合エンティティ ID（`entities.entity_id` 論理参照） |

---

## 3. 全 22 様式テーブル一覧および基本DB ER 図

### 3.1 全 22 様式テーブル総覧

| `form_no` | 様式名称 | テーブル物理名 | `role` | 総務省シート | 都道府県シート | 下流 統合マスターDB 主連携先 |
|:---:|:---|:---|:---:|:---:|:---:|:---|
| `1` | その1（表紙） | `form_01_cover` | `cover` | その１ | その１ | `organizations`, `organization_politician_links`, `reports` (`carry_over_prev`) |
| `2` | その2（収支の総括表） | `form_02_summary` | `summary` | その２（全国） | その２都 | `reports`（収支総括5項目、都道府県は支出総括・収入小項目も供給） |
| `3` | その3（機関紙誌・事業収入） | `form_03_business_income` | `detail` | その３ | その３ | `reports`（収入検算）／事業収入集計 |
| `4` | その4（借入金） | `form_04_loans` | `detail` | その４ | その４ | 借入金一覧（基本DB保持・将来分析拡張対象） |
| `5` | その5（交付金収入） | `form_05_grant_income` | `detail` | その５ | その５ | `income_details`（本部支部交付金収入）, `donors` |
| `6` | その6（その他の収入） | `form_06_other_income` | `detail` | その６ | その６ | `reports`（収入検算）／その他収入集計 |
| `7` | その7（寄附の内訳） | `form_07_donations` | `detail` | その７ | その７ | `income_details`（寄附明細）, `donors` |
| `8` | その8（寄附のあっせん） | `form_08_donation_mediation` | `detail` | その８ | その８ | `income_details`（あっせん寄附）または将来あっせん集計 |
| `9` | その9（政党匿名寄附） | `form_09_anonymous_donations` | `detail` | その９ | その９ | `reports`（収入検算）／政党匿名寄附集計 |
| `10` | その10（特定パーティー収入） | `form_10_specified_parties` | `detail` | その10 | その10 | 特定パーティー開催集計・検算 |
| `11` | その11（政治資金パーティー対価） | `form_11_party_payments` | `detail` | その11 | その11 | `income_details`（パーティー対価）, `donors` |
| `12` | その12（パーティー対価あっせん） | `form_12_party_mediation` | `detail` | その12 | その12 | パーティー対価あっせん分析・検算 |
| `13` | その13（支出の総括表） | `form_13_expense_summary` | `summary` | その13 | —（`その2都`右側へ統合） | `reports`（`grant_expense_total`・支出費目別総括・`is_other_aggregate`算出基準） |
| `14` | その14（経常経費の内訳） | `form_14_ordinary_expenses` | `detail` | その14 | その14 | `expense_details` (`expense_group='経常経費'`) |
| `15` | その15（政治活動費の内訳） | `form_15_political_expenses` | `detail` | その15 | その15 | `expense_details` (`expense_group='政治活動費'`) |
| `16` | その16（交付金支出の内訳） | `form_16_grant_expenses` | `detail` | その16 | その16 | `expense_details` (`category='寄附・交付金'` / 交付金支出) |
| `17` | その17（資産等の総括表） | `form_17_asset_summary` | `asset` | その17 | その17 | 基本DB保持（資産保有有無の証跡） |
| `18` | その18（資産等の項目別内訳） | `form_18_asset_details` | `asset` | その18 | その18 | 基本DB保持（資産・借入残高詳細） |
| `19` | その19（不動産の利用の現況） | `form_19_real_estate_usage` | `asset` | その19 | その19 | 基本DB保持（資金管理団体不動産利用明細） |
| `20` | その20（宣誓書・添付書類） | `form_20_oath` | `oath` | その20 | その20 | 監査報告書・確認書提出有無・報告日付検証 |
| `1015` | 15号様式（領収書等を徴し難かった支出の明細書） | `form_1015_no_receipt_expenses` | `no_receipt` | 15号様式 | 15号様式 | 基本DB保持（`その14`/`その15` との支出目的突合・証憑分析） |
| `1016` | 16号様式（振込明細書に係る支出目的書） | `form_1016_transfer_purpose` | `purpose_doc` | 16号様式 | 16号様式 | 基本DB保持（振込明細対応の支出目的補助） |

### 3.2 基本DB ER 図

```mermaid
erDiagram
    pdf_files ||--o{ page_jobs : "file_id (CASCADE)"
    pdf_files ||--|| form_01_cover : "file_id"
    pdf_files ||--o| form_02_summary : "file_id"
    pdf_files ||--o| form_13_expense_summary : "file_id"
    pdf_files ||--o{ form_03_business_income : "file_id"
    pdf_files ||--o{ form_04_loans : "file_id"
    pdf_files ||--o{ form_05_grant_income : "file_id"
    pdf_files ||--o{ form_06_other_income : "file_id"
    pdf_files ||--o{ form_07_donations : "file_id"
    pdf_files ||--o{ form_08_donation_mediation : "file_id"
    pdf_files ||--o{ form_09_anonymous_donations : "file_id"
    pdf_files ||--o{ form_10_specified_parties : "file_id"
    pdf_files ||--o{ form_11_party_payments : "file_id"
    pdf_files ||--o{ form_12_party_mediation : "file_id"
    pdf_files ||--o{ form_14_ordinary_expenses : "file_id"
    pdf_files ||--o{ form_15_political_expenses : "file_id"
    pdf_files ||--o{ form_16_grant_expenses : "file_id"
    pdf_files ||--o{ form_17_asset_summary : "file_id"
    pdf_files ||--o{ form_18_asset_details : "file_id"
    pdf_files ||--o{ form_19_real_estate_usage : "file_id"
    pdf_files ||--o{ form_20_oath : "file_id"
    pdf_files ||--o{ form_1015_no_receipt_expenses : "file_id"
    pdf_files ||--o{ form_1016_transfer_purpose : "file_id"
    page_jobs ||--o{ form_07_donations : "job_id (CASCADE)"
    page_jobs ||--o{ form_14_ordinary_expenses : "job_id (CASCADE)"
    page_jobs ||--o{ form_15_political_expenses : "job_id (CASCADE)"
    entities ||--o{ entity_id_aliases : "new_entity_id (論理参照)"
    entities ||--o{ form_01_cover : "org_entity_id (論理参照)"
    entities ||--o{ form_04_loans : "entity_id (論理参照)"
    entities ||--o{ form_05_grant_income : "entity_id (論理参照)"
    entities ||--o{ form_07_donations : "entity_id (論理参照)"
    entities ||--o{ form_08_donation_mediation : "entity_id (論理参照)"
    entities ||--o{ form_11_party_payments : "entity_id (論理参照)"
    entities ||--o{ form_12_party_mediation : "entity_id (論理参照)"
    entities ||--o{ form_14_ordinary_expenses : "entity_id (論理参照)"
    entities ||--o{ form_15_political_expenses : "entity_id (論理参照)"
    entities ||--o{ form_16_grant_expenses : "entity_id (論理参照)"

    pdf_files {
        INTEGER file_id PK
        TEXT file_path UK
        TEXT file_hash
        INTEGER total_pages
        TEXT jurisdiction_type
        TEXT pref_code
        TEXT fiscal_year
    }
    page_jobs {
        INTEGER job_id PK
        INTEGER file_id FK
        INTEGER page_no
        INTEGER form_no
        TEXT layout_variant
        TEXT status
        INTEGER needs_review
    }
    entities {
        TEXT entity_id PK
        TEXT entity_type
        TEXT canonical_name
        TEXT entity_key
        TEXT prefecture
        TEXT pref_code
        TEXT corporate_number
        TEXT diet_member_id
        TEXT private_address_key
        TEXT status
    }
    entity_id_aliases {
        TEXT old_entity_id PK
        TEXT new_entity_id
        TEXT reason
    }
    entity_sequences {
        TEXT prefix PK
        INTEGER next_seq
    }
```

> [!NOTE]
> 上図では可読性のため `page_jobs`・`entities` からの代表参照線のみを抜粋描画していますが、第 4 章の全 22 テーブルすべてが `file_id REFERENCES pdf_files(file_id) ON DELETE CASCADE` および `job_id REFERENCES page_jobs(job_id) ON DELETE CASCADE` を保持します。

---

## 4. 様式ID別テーブル定義（全 22 テーブル完全仕様）

各テーブルは §2.2(a) の **`[共通メタ 9 列]`**（`id` PK, `file_id` FK, `job_id` FK, `page_no`, `row_index`, `confidence`, `confidence_flags`, `raw_text`, `extracted_at`）を共通保持する。

---

### 4.1 様式 `1`：`form_01_cover`（その1：表紙）

`Template/総務省.xlsx`・`都道府県.xlsx` シート `その１` の全記載項目（基本情報・政治団体の区分・活動区域・資金管理団体・国会議員関係政治団体・選管処理欄）を 1 報告書あたり 1 行で保持する。

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | `UNIQUE (file_id)` | 共通トレーサビリティ列（1 PDF につき 1 行） |
| `org_name_raw` | `TEXT` | `NOT NULL DEFAULT ''` | 政治団体の名称（1） |
| `org_name_furigana` | `TEXT` | `DEFAULT ''` | (ふりがな) |
| `postal_code` | `TEXT` | `DEFAULT ''` | 〒（郵便番号） |
| `office_address_raw` | `TEXT` | `DEFAULT ''` | 主たる事務所の所在地（2） |
| `cleaned_office_address` | `TEXT` | `DEFAULT ''` | ABR ジオコーダー／正規化後の事務所所在地 |
| `office_prefecture` | `TEXT` | `DEFAULT '不明'` | 所在地都道府県 |
| `representative_name_raw` | `TEXT` | `DEFAULT ''` | 代表者の氏名（3） |
| `treasurer_name_raw` | `TEXT` | `DEFAULT ''` | 会計責任者の氏名（4） |
| `fiscal_year_era` | `TEXT` | `DEFAULT ''` | 対象年表記（5：令和○年分 原文） |
| `fiscal_year` | `TEXT` | `DEFAULT ''` | 正規化年度（例: `令和7年`） |
| `org_code` | `TEXT` | `DEFAULT ''` | 団体コード |
| `carry_over_prev_cover` | `INTEGER` | `NULL` 許容 | 前年繰越額（円：表紙欄記載額） |
| `clerk_name_raw` | `TEXT` | `DEFAULT ''` | 事務担当者の氏名（※基本DB非公開限定） |
| `phone_number_raw` | `TEXT` | `DEFAULT ''` | 電話番号（※基本DB非公開限定） |
| `org_category_type` | `TEXT` | `DEFAULT ''` | 政治団体の区分チェック結果（`政党` / `政党の支部` / `政治資金団体` / `政治資金規正法第18条の2第1項の規定による政治団体` / `その他の政治団体` / `その他の政治団体の支部` / `''`） |
| `activity_area_type` | `TEXT` | `DEFAULT ''` | 活動区域の区分（`全国（２都道府県以上）` / `都道府県内` / 原文） |
| `is_fund_mgmt_org` | `INTEGER` | `NULL` 許容 | 資金管理団体の指定の有無（`1`=有, `0`=無, `NULL`=不明） |
| `fund_mgmt_public_office` | `TEXT` | `DEFAULT ''` | 資金管理団体：公職の種類 |
| `fund_mgmt_office_status` | `TEXT` | `DEFAULT ''` | 資金管理団体：（現・候）区分（`現` / `候` / `''`） |
| `fund_mgmt_notifier_name` | `TEXT` | `DEFAULT ''` | 資金管理団体の届出をした者の氏名 |
| `fund_mgmt_period_start` | `TEXT` | `DEFAULT ''` | （※）資金管理団体の指定の期間（から） |
| `fund_mgmt_period_end` | `TEXT` | `DEFAULT ''` | （※）資金管理団体の指定の期間（まで） |
| `diet_related_clause` | `TEXT` | `DEFAULT ''` | 国会議員関係政治団体の区分（`第19条の7第1項第1号` / `第2号` / `第3号` / `第19条の16の3第1項（みなし）` / `''`） |
| `diet_candidate_name` | `TEXT` | `DEFAULT ''` | 公職の候補者の氏名等 |
| `diet_public_office` | `TEXT` | `DEFAULT ''` | 公職の種類等 |
| `diet_office_status` | `TEXT` | `DEFAULT ''` | 公職の種類等：（現・候）区分（`現` / `候` / `''`） |
| `diet_special_period_start` | `TEXT` | `DEFAULT ''` | （※）国会議員関係政治団体に関する特例の適用期間（から） |
| `diet_special_period_end` | `TEXT` | `DEFAULT ''` | （※）国会議員関係政治団体に関する特例の適用期間（まで） |
| `admin_stamps_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | 選管処理欄（`受付`, `審査`, `確認`, `消込`, `パンチ`, `照合`）の OCR 読取 JSON |
| `org_entity_id` | `TEXT` | `NOT NULL DEFAULT ''` | 当該政治団体に付与された 13 桁統合 `entity_id`（`D...` / 法人番号等） |

- **インデックス**: `idx_f01_org_name` (`org_name_raw`)、`idx_f01_org_entity` (`org_entity_id`)、`idx_f01_diet_candidate` (`diet_candidate_name`)

---

### 4.2 様式 `2`：`form_02_summary`（その2：収支の総括表［全国 / 都道府県 両対応］）

総務省版 `その２（全国）`（縦1カラム：収支総括＋党費会費＋寄附内訳）と都道府県版 `その２都`（左右2カラム並列：左側 収入項目1〜6＋右側 Ⅱ支出総括＋Ⅲ翌年繰越額）の**全項目を単一テーブルに保持**する。総務省版に存在しない都道府県専用欄（`3〜6` 収入小項目および右側支出総括欄）は `NULL` 許容とする。

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | `UNIQUE (file_id)` | 共通トレーサビリティ列（複数ページの場合は後続統合または `page_no` 含め制御） |
| `layout_variant` | `TEXT` | `NOT NULL DEFAULT 'national' CHECK (layout_variant IN ('national', 'prefecture'))` | `national`=`その2（全国）` / `prefecture`=`その2都` |
| `total_income` | `INTEGER` | `NULL` 許容 | 収入総額（`Ⅰ 収入総額`） |
| `carry_over_prev` | `INTEGER` | `NULL` 許容 | （前年からの繰越額） |
| `income_current_year` | `INTEGER` | `NULL` 許容 | （本年の収入額） |
| `total_expense` | `INTEGER` | `NULL` 許容 | 支出総額（`Ⅱ 支出総額` ※総務省版は `その2（全国）` R8） |
| `carry_over_next` | `INTEGER` | `NULL` 許容 | 翌年への繰越額（`Ⅲ 翌年への繰越額 (Ⅰ-Ⅱ)`） |
| `dues_amount` | `INTEGER` | `NULL` 許容 | (1) 個人の負担する党費又は会費：金額 |
| `dues_member_count` | `INTEGER` | `NULL` 許容 | 員数（党費又は会費を納入した人の数：人） |
| `donation_individual` | `INTEGER` | `NULL` 許容 | (ｱ) 個人からの寄附 |
| `donation_specified` | `INTEGER` | `NULL` 許容 | （うち特定寄附） |
| `donation_corp` | `INTEGER` | `NULL` 許容 | (ｲ) 法人その他の団体からの寄附 |
| `donation_political_org` | `INTEGER` | `NULL` 許容 | (ｳ) 政治団体からの寄附 |
| `donation_subtotal` | `INTEGER` | `NULL` 許容 | 小計 `(ｱ)＋(ｲ)＋(ｳ)` |
| `donation_mediated` | `INTEGER` | `NULL` 許容 | （寄附のうち寄附のあっせんによるもの） |
| `donation_anonymous` | `INTEGER` | `NULL` 許容 | イ 政党匿名寄附 |
| `donation_total` | `INTEGER` | `NULL` 許容 | 寄附合計（`ア＋イ` / `その2都` `2 寄附 (1)~(2)の計`） |
| `donation_remarks` | `TEXT` | `DEFAULT ''` | 収入・寄附備考欄（総務省 `その2（全国）` C4 備考等） |
| `business_income_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】3 機関紙誌の発行その他の事業による収入 |
| `specified_party_income` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】3(1) うち特定パーティーの対価に係る収入 |
| `party_over200k_income` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】3(2) うち政治資金パーティーの対価に係る収入（1人20万円超） |
| `party_mediated_income` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】うち対価の支払いのあっせんによるもの |
| `loan_income_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】4 借入金 |
| `grant_income_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】5 本部又は支部から供与された交付金に係る収入 |
| `other_income_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】6 その他の収入 `(1)~(2)の計` |
| `other_income_under100k` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】6(1) 10万円未満のものの計 |
| `other_income_over100k` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都`】6(2) 10万円以上のものの計 |
| `ordinary_expense_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】1 経常経費の合計 `(1)~(4)の計` |
| `exp_personnel` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(1) 人件費 |
| `exp_utility` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(2) 光熱水費 |
| `exp_supplies` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(3) 備品・消耗品費 |
| `exp_office` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(4) 事務所費 |
| `political_expense_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】2 政治活動費の合計 `(1)~(6)の計` |
| `exp_org_activity` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(1) 組織活動費 |
| `exp_election` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(2) 選挙関係費 |
| `exp_business_total` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(3) 機関紙誌の発行その他の事業費 `ア~エの計` |
| `exp_business_media` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】ア 機関紙誌の発行事業費 |
| `exp_business_pr` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】イ 宣伝事業費 |
| `exp_business_party` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】ウ 政治資金パーティー開催事業費 |
| `exp_business_other` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】エ その他の事業費 |
| `exp_research` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(4) 調査研究費 |
| `exp_grants` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(5) 寄附・交付金 |
| `exp_other` | `INTEGER` | `NULL` 許容 | 【都道府県 `その2都` 右側】(6) その他の経費 |
| `expense_remarks` | `TEXT` | `DEFAULT ''` | 【都道府県 `その2都` 右側】備考欄（R23 C8 備考） |

- **インデックス**: `idx_f02_layout` (`layout_variant, file_id`)

---

### 4.3 様式 `3`：`form_03_business_income`（その3：機関紙誌の発行その他の事業による収入）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別（`detail` / `この頁の小計` / `合計`） |
| `business_type` | `TEXT` | `DEFAULT ''` | 事業の種類（C1） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C3） |

- **インデックス**: `idx_f03_file_kind` (`file_id, row_kind`)

---

### 4.4 様式 `4`：`form_04_loans`（その4：借入金）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別（`detail` / `この頁の小計` / `合計`） |
| `lender_name_raw` | `TEXT` | `DEFAULT ''` | 借入先（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C3） |
| `cleaned_name` | `TEXT` | `NOT NULL DEFAULT ''` | クレンジング後借入先名 |
| `name_entity_key` | `TEXT` | `NOT NULL DEFAULT ''` | 借入先照合キー |
| `entity_id` | `TEXT` | `NOT NULL DEFAULT ''` | 13 桁統合エンティティ ID |

- **インデックス**: `idx_f04_file_kind` (`file_id, row_kind`)、`idx_f04_entity` (`entity_id`)

---

### 4.5 様式 `5`：`form_05_grant_income`（その5：本部又は支部から供与された交付金に係る収入）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `grantor_name_raw` | `TEXT` | `DEFAULT ''` | 交付金を供与した本部又は支部の名称（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3 原票文字列） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日（`YYYY-MM-DD`） |
| `office_address_raw` | `TEXT` | `DEFAULT ''` | 主たる事務所の所在地（C6 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C7） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id`（主たる事務所所在地を基準に解決） |

- **インデックス**: `idx_f05_file_kind` (`file_id, row_kind`)、`idx_f05_entity` (`entity_id`)

---

### 4.6 様式 `6`：`form_06_other_income`（その6：その他の収入）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total'))` | 行種別（`other_aggregate` = `1件10万円未満のもの` R22） |
| `summary_text` | `TEXT` | `DEFAULT ''` | 摘要（C1） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C3） |

- **インデックス**: `idx_f06_file_kind` (`file_id, row_kind`)

---

### 4.7 様式 `7`：`form_07_donations`（その7：寄附の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total'))` | 行種別（`other_aggregate` = `その他の寄附` R22） |
| `donor_category` | `TEXT` | `DEFAULT ''` | 寄附者の区分（R4 見出し：`1.個人` / `2.法人・その他の団体` / `3.政治団体`） |
| `donor_name_raw` | `TEXT` | `DEFAULT ''` | 寄附者の氏名(又は名称)（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3 原票文字列） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日（`YYYY-MM-DD`） |
| `address_raw` | `TEXT` | `DEFAULT ''` | 住所(又は所在地)（C6 原票表記） |
| `occupation_raw` | `TEXT` | `DEFAULT ''` | 職業(又は代表者の氏名)（C8 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C9） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`, `name_entity_key`, `cleaned_address`, `address_entity_key`, `postal_code`, `prefecture`, `cleaned_occupation`, `entity_id` |

- **インデックス**: `idx_f07_file_kind` (`file_id, row_kind`)、`idx_f07_entity` (`entity_id`)、`idx_f07_donor_cat` (`donor_category, prefecture`)

---

### 4.8 様式 `8`：`form_08_donation_mediation`（その8：寄附のうち寄附のあっせんによるものの内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total'))` | 行種別（`other_aggregate` = `その他の寄附` R22） |
| `mediator_category` | `TEXT` | `DEFAULT ''` | あっせん者の区分（R4 見出し：`1.個人` / `2.法人・その他の団体` / `3.政治団体`） |
| `mediator_name_raw` | `TEXT` | `DEFAULT ''` | 寄附のあっせん者の氏名(又は名称)（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `provided_date_str` | `TEXT` | `DEFAULT ''` | 提供年月日（C3 原票文字列） |
| `provided_date_iso` | `TEXT` | `DEFAULT ''` | 提供年月日（西暦 `YYYY-MM-DD`） |
| `collection_period` | `TEXT` | `DEFAULT ''` | **集めた期間（C6 様式固有列）** |
| `address_raw` | `TEXT` | `DEFAULT ''` | 住所(又は所在地)（C7 原票表記） |
| `occupation_raw` | `TEXT` | `DEFAULT ''` | 職業(又は代表者の氏名)（C9 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C10） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id` |

- **インデックス**: `idx_f08_file_kind` (`file_id, row_kind`)、`idx_f08_entity` (`entity_id`)

---

### 4.9 様式 `9`：`form_09_anonymous_donations`（その9：政党匿名寄附の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `location_raw` | `TEXT` | `DEFAULT ''` | 政党匿名寄附を受けた場所（C1 原票表記） |
| `cleaned_address` | `TEXT` | `NOT NULL DEFAULT ''` | ABR 正規化後の開催・受領場所住所 |
| `prefecture` | `TEXT` | `NOT NULL DEFAULT '不明'` | 都道府県名 |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C6） |

- **インデックス**: `idx_f09_file_kind` (`file_id, row_kind`)

---

### 4.10 様式 `10`：`form_10_specified_parties`（その10：特定パーティーの対価に係る収入）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `party_name` | `TEXT` | `DEFAULT ''` | 特定パーティーの名称（C1） |
| `amount` | `INTEGER` | `NULL` 許容 | 対価に係る収入の金額（C2） |
| `payer_count` | `INTEGER` | `NULL` 許容 | **対価の支払をした者の数（C3 様式固有列）** |
| `event_date_str` | `TEXT` | `DEFAULT ''` | 開催年月日（C4） |
| `event_date_iso` | `TEXT` | `DEFAULT ''` | 開催年月日（西暦 `YYYY-MM-DD`） |
| `venue_raw` | `TEXT` | `DEFAULT ''` | 開催場所（C7 原票表記） |
| `cleaned_address` | `TEXT` | `NOT NULL DEFAULT ''` | ABR 正規化後の開催場所 |
| `prefecture` | `TEXT` | `NOT NULL DEFAULT '不明'` | 開催都道府県名 |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C8） |

- **インデックス**: `idx_f10_file_kind` (`file_id, row_kind`)、`idx_f10_party` (`party_name`)

---

### 4.11 様式 `11`：`form_11_party_payments`（その11：政治資金パーティーの対価に係る収入の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `party_name` | `TEXT` | `DEFAULT ''` | 政治資金パーティーの名称（R4 見出し欄） |
| `payer_category` | `TEXT` | `DEFAULT ''` | 対価の支払をした者の区分（R5 見出し：`1.個人` / `2.法人・その他の団体` / `3.政治団体`） |
| `payer_name_raw` | `TEXT` | `DEFAULT ''` | 対価の支払をした者の氏名(又は名称)（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `address_raw` | `TEXT` | `DEFAULT ''` | 住所(又は所在地)（C6 原票表記） |
| `occupation_raw` | `TEXT` | `DEFAULT ''` | 職業(又は代表者の氏名)（C8 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C9） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id` |

- **インデックス**: `idx_f11_file_kind` (`file_id, row_kind`)、`idx_f11_entity` (`entity_id`)

---

### 4.12 様式 `12`：`form_12_party_mediation`（その12：パーティー対価の支払のあっせんによるものの内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `party_name` | `TEXT` | `DEFAULT ''` | 政治資金パーティーの名称（R4 見出し欄） |
| `mediator_category` | `TEXT` | `DEFAULT ''` | あっせん者の区分（R5 見出し：`1.個人` / `2.法人・その他の団体` / `3.政治団体`） |
| `mediator_name_raw` | `TEXT` | `DEFAULT ''` | 対価の支払のあっせん者の氏名(又は名称)（C1 原票表記） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `provided_date_str` | `TEXT` | `DEFAULT ''` | 提供年月日（C3） |
| `provided_date_iso` | `TEXT` | `DEFAULT ''` | 提供年月日（西暦 `YYYY-MM-DD`） |
| `collection_period` | `TEXT` | `DEFAULT ''` | **集めた期間（C6 様式固有列）** |
| `address_raw` | `TEXT` | `DEFAULT ''` | 住所(又は所在地)（C8 原票表記） |
| `occupation_raw` | `TEXT` | `DEFAULT ''` | 職業(又は代表者の氏名)（C9 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C10） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id` |

- **インデックス**: `idx_f12_file_kind` (`file_id, row_kind`)、`idx_f12_entity` (`entity_id`)

---

### 4.13 様式 `13`：`form_13_expense_summary`（その13：支出の総括表［総務省専用］）

総務省版 PDF の独立様式 `その13`（支出項目別金額の総括表）を 1 報告書 1 行で保持する。各費目の金額と備考欄（特に `その16` 該当時の支出項目別金額内訳注記を含む）をロスなく格納する。

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | `UNIQUE (file_id)` | 共通トレーサビリティ列 |
| `ordinary_expense_total` | `INTEGER` | `NULL` 許容 | 1 経常経費 小計（R10） |
| `exp_personnel` | `INTEGER` | `NULL` 許容 | 1(1) 人件費（R6） |
| `exp_utility` | `INTEGER` | `NULL` 許容 | 1(2) 光熱水費（R7） |
| `exp_supplies` | `INTEGER` | `NULL` 許容 | 1(3) 備品・消耗品費（R8） |
| `exp_office` | `INTEGER` | `NULL` 許容 | 1(4) 事務所費（R9） |
| `political_expense_total` | `INTEGER` | `NULL` 許容 | 2 政治活動費 小計（R22） |
| `exp_org_activity` | `INTEGER` | `NULL` 許容 | 2(1) 組織活動費（R12） |
| `exp_election` | `INTEGER` | `NULL` 許容 | 2(2) 選挙関係費（R13） |
| `exp_business_total` | `INTEGER` | `NULL` 許容 | 2(3) 機関紙誌の発行その他の事業費 `ア~エの計`（R14） |
| `exp_business_media` | `INTEGER` | `NULL` 許容 | ア 機関紙誌の発行事業費（R15） |
| `exp_business_pr` | `INTEGER` | `NULL` 許容 | イ 宣伝事業費（R16） |
| `exp_business_party` | `INTEGER` | `NULL` 許容 | ウ 政治資金パーティー開催事業費（R17） |
| `exp_business_other` | `INTEGER` | `NULL` 許容 | エ その他の事業費（R18） |
| `exp_research` | `INTEGER` | `NULL` 許容 | 2(4) 調査研究費（R19） |
| `exp_grants` | `INTEGER` | `NULL` 許容 | 2(5) 寄附・交付金（R20） |
| `exp_other` | `INTEGER` | `NULL` 許容 | 2(6) その他の経費（R21） |
| `expense_grand_total` | `INTEGER` | `NULL` 許容 | 合計（1 経常経費 + 2 政治活動費、R23） |
| `remarks_json` | `TEXT` | `NOT NULL DEFAULT '{}'` | 各費目行 C9 備考（`その16` 支出項目別内訳注記を含む費目キー別辞書 JSON） |

- **インデックス**: `idx_f13_file` (`file_id`)

---

### 4.14 様式 `14`：`form_14_ordinary_expenses`（その14：経常経費（人件費を除く。）の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total'))` | 行種別（`other_aggregate` = `その他の支出` R22） |
| `item_category` | `TEXT` | `DEFAULT ''` | 項目別区分（R4 見出し：`1.光熱水費` / `2.備品・消耗品費` / `3.事務所費`） |
| `purpose_raw` | `TEXT` | `DEFAULT ''` | 支出の目的（C1） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `payee_name_raw` | `TEXT` | `DEFAULT ''` | 支出を受けた者の氏名(又は名称)（C6 原票表記） |
| `address_raw` | `TEXT` | `DEFAULT ''` | 支出を受けた者の住所(又は所在地)（C8 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C9） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id`（`cleaned_occupation` は空文字） |

- **インデックス**: `idx_f14_file_cat` (`file_id, item_category, row_kind`)、`idx_f14_entity` (`entity_id`)

---

### 4.15 様式 `15`：`form_15_political_expenses`（その15：政治活動費の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total'))` | 行種別（`other_aggregate` = `その他の支出` R22） |
| `item_category` | `TEXT` | `DEFAULT ''` | 項目別区分（R4 見出し：`組織活動費` / `選挙関係費` / `機関紙誌の発行事業費` / `宣伝事業費` / `政治資金パーティー開催事業費` / `その他の事業費` / `調査研究費` / `寄附・交付金` / `その他の経費`） |
| `sub_category` | `TEXT` | `DEFAULT ''` | 補助細目区分（`その15` 括弧内または小費目注記） |
| `purpose_raw` | `TEXT` | `DEFAULT ''` | 支出の目的（C1） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `payee_name_raw` | `TEXT` | `DEFAULT ''` | 支出を受けた者の氏名(又は名称)（C6 原票表記） |
| `address_raw` | `TEXT` | `DEFAULT ''` | 支出を受けた者の住所(又は所在地)（C8 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C10） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id`（`cleaned_occupation` は空文字） |

- **インデックス**: `idx_f15_file_cat` (`file_id, item_category, row_kind`)、`idx_f15_entity` (`entity_id`)

---

### 4.16 様式 `16`：`form_16_grant_expenses`（その16：本部又は支部に対して供与した交付金に係る支出の内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `expense_item_raw` | `TEXT` | `DEFAULT ''` | 支出項目（C1：例 `組織活動費`、`寄附・交付金` 等） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3/C4/C5 結合表記） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `recipient_name_raw` | `TEXT` | `DEFAULT ''` | 交付金の供与を受けた本部又は支部の名称（C6 原票表記） |
| `office_address_raw` | `TEXT` | `DEFAULT ''` | 主たる事務所の所在地（C8 原票表記） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C9） |
| `[名寄せ 8 列]` | — | — | `cleaned_name`〜`entity_id` |

- **インデックス**: `idx_f16_file_kind` (`file_id, row_kind`)、`idx_f16_entity` (`entity_id`)

---

### 4.17 様式 `17`：`form_17_asset_summary`（その17：資産等の総括表）

シート `その17` の 12 項目別区分（`ア` 土地 〜 `シ` 借入先ごとの残高が100万円を超える借入金）を 1 項目 1 行で保持する。

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | `UNIQUE (file_id, asset_code)` | 共通トレーサビリティ列 |
| `asset_code` | `TEXT` | `NOT NULL CHECK (asset_code IN ('ア','イ','ウ','エ','オ','カ','キ','ク','ケ','コ','サ','シ'))` | 記号区分（C1：`ア`〜`シ`） |
| `asset_category_name` | `TEXT` | `NOT NULL DEFAULT ''` | 資産等の項目別区分（C2：`土地`, `建物`, `地上権・賃借権`, `100万円超動産`, `預貯金(普通除く)`, `金銭信託`, `有価証券`, `出資による権利`, `100万円超貸付金`, `100万円超敷金`, `100万円超施設利用権`, `100万円超借入金`） |
| `has_asset` | `INTEGER` | `NULL` 許容 | 有無チェック結果（C4/C5：`1`=有, `0`=無, `NULL`=未判定） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C6） |

- **インデックス**: `idx_f17_file_code` (`file_id, asset_code`)

---

### 4.18 様式 `18`：`form_18_asset_details`（その18：資産等の項目別内訳）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `asset_category` | `TEXT` | `DEFAULT ''` | 項目別区分（R4 見出し：`ア 土地` 〜 `シ 借入金`） |
| `summary_text` | `TEXT` | `DEFAULT ''` | 摘要（C1：所在・面積・構造・口座種別・証券銘柄・相手先等） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C2） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C3） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（C6） |

- **インデックス**: `idx_f18_file_cat` (`file_id, asset_category`)

---

### 4.19 様式 `19`：`form_19_real_estate_usage`（その19：不動産の利用の現況）

資金管理団体が 12 月 31 日時点で保有する不動産の利用現況（2 段ヘッダ全列）をそのまま保持する。

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `asset_category` | `TEXT` | `DEFAULT ''` | 項目別区分（R4 見出し：`ア 土地` / `イ 建物` / `ウ 地上権又は土地の賃借権`） |
| `summary_text` | `TEXT` | `DEFAULT ''` | 摘要（C1） |
| `usage_purpose` | `TEXT` | `DEFAULT ''` | 利用の現況：用途（C2） |
| `user_relationship` | `TEXT` | `DEFAULT ''` | 事務所外用途：使用者と当該資金管理団体及びその代表者との関係（C3） |
| `user_purpose` | `TEXT` | `DEFAULT ''` | 事務所外用途：使用者ごとの用途（C4） |
| `user_area_text` | `TEXT` | `DEFAULT ''` | 事務所外用途：使用者ごとの使用面積（C5） |
| `user_consideration_text` | `TEXT` | `DEFAULT ''` | 事務所外用途：使用者ごとの使用の対価の価格（C6） |

- **インデックス**: `idx_f19_file_cat` (`file_id, asset_category`)

---

### 4.20 様式 `20`：`form_20_oath`（その20：宣誓書・添付書類）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | `UNIQUE (file_id)` | 共通トレーサビリティ列 |
| `attach_receipts` | `INTEGER` | `NULL` 許容 | 添付書類 1：領収書等の写し（`1`=チェック有, `0`=無） |
| `attach_audit_opinion` | `INTEGER` | `NULL` 許容 | 添付書類 2：監査意見書（政党本部及び政治資金団体） |
| `attach_political_audit_report` | `INTEGER` | `NULL` 許容 | 添付書類 3：政治資金監査報告書（国会議員関係政治団体） |
| `attach_confirmation_doc` | `INTEGER` | `NULL` 許容 | 添付書類 4：確認書（国会議員関係政治団体） |
| `oath_date_str` | `TEXT` | `DEFAULT ''` | 宣誓年月日（R15 原文文字列） |
| `oath_date_iso` | `TEXT` | `DEFAULT ''` | 宣誓年月日（西暦 `YYYY-MM-DD`） |
| `org_name_raw` | `TEXT` | `DEFAULT ''` | 政治団体の名称（R17） |
| `treasurer_name_raw` | `TEXT` | `DEFAULT ''` | 会計責任者の氏名（R19） |
| `has_treasurer_seal` | `INTEGER` | `NULL` 許容 | 会計責任者 押印・署名有無（`1`/`0`） |
| `representative_name_raw` | `TEXT` | `DEFAULT ''` | 代表者の氏名（R22：解散年のみ記載） |
| `has_representative_seal` | `INTEGER` | `NULL` 許容 | 代表者 押印・署名有無（`1`/`0`） |

- **インデックス**: `idx_f20_file` (`file_id`)

---

### 4.21 様式 `1015`：`form_1015_no_receipt_expenses`（15号様式：領収書等を徴し難かった支出の明細書）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `row_kind` | `TEXT` | `NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total'))` | 行種別 |
| `item_category` | `TEXT` | `DEFAULT ''` | 支出の目的：項目（C1：例 `組織活動費`, `宣伝事業費`, `寄附・交付金`） |
| `summary_text` | `TEXT` | `DEFAULT ''` | 支出の目的：摘要（C2：`その14`/`その15` の支出の目的） |
| `amount` | `INTEGER` | `NULL` 許容 | 金額（C3） |
| `date_str` | `TEXT` | `DEFAULT ''` | 年月日（C12） |
| `date_iso` | `TEXT` | `DEFAULT ''` | 西暦正規化日 |
| `reason_no_receipt` | `TEXT` | `DEFAULT ''` | 領収書等を徴し難かった事情（C15） |
| `org_name_raw` | `TEXT` | `DEFAULT ''` | 政治団体の名称（下部署名欄 R20） |
| `treasurer_name_raw` | `TEXT` | `DEFAULT ''` | 会計責任者の氏名（下部署名欄 R21） |

- **インデックス**: `idx_f1015_file_cat` (`file_id, item_category`)

---

### 4.22 様式 `1016`：`form_1016_transfer_purpose`（16号様式：振込明細書に係る支出目的書）

| 列名 | データ型 | 制約 / デフォルト | Excel 原項目名 / 説明 |
|:---|:---|:---|:---|
| `[共通メタ 9 列]` | — | — | 共通トレーサビリティ列 |
| `expense_group` | `TEXT` | `DEFAULT ''` | 支出大区分（`経常経費` / `政治活動費`） |
| `item_category` | `TEXT` | `DEFAULT ''` | 項目（C2：`1.光熱水費`〜`3.事務所費` / `1.組織活動費`〜`9.その他の経費` の該当番号・名称） |
| `summary_text` | `TEXT` | `DEFAULT ''` | 摘要（C4：`その14`/`その15` の支出の目的） |
| `org_name_raw` | `TEXT` | `DEFAULT ''` | 政治団体の名称（下部 R24） |
| `remarks` | `TEXT` | `DEFAULT ''` | 備考（用紙下部記載事項・補記） |

- **インデックス**: `idx_f1016_file_group` (`file_id, expense_group`)

---

## 5. 総務省 vs 都道府県の様式差分吸収仕様 & 会計検算ルール

### 5.1 収支総括情報の格納場所の違いと統合ビュー `v_base_report_summary`

| 情報区分 | 総務省版 PDF の格納元 | 都道府県版 PDF の格納元 |
|:---|:---|:---|
| 収入総額 / 前年繰越 / 本年収入 / 支出総額 / 翌年繰越 | `form_02_summary` (`layout_variant='national'`) | `form_02_summary` (`layout_variant='prefecture'`) |
| 収入項目 `(1)` 党費会費・`(2)` 寄附内訳 | `form_02_summary` | `form_02_summary` |
| 収入項目 `(3)`〜`(6)`（事業・借入・交付金・その他収入計） | 各様式テーブル `form_03`〜`form_06` の `row_kind='total'` 行 | `form_02_summary` 左側下段の合計列（および `form_03`〜`form_06`） |
| 支出の総括表（経常経費4費目・政治活動費6費目＋事業費4内訳） | **`form_13_expense_summary`（独立シート `その13`）** | **`form_02_summary` 右側カラム（`その2都`）** |

下流 ETL が届出先を意識せず単一クエリで総括値を取得できるよう、基本DB内に統合ビュー `v_base_report_summary` を定義する。

```sql
CREATE VIEW IF NOT EXISTS v_base_report_summary AS
SELECT
    f.file_id,
    f.jurisdiction_type,
    f.pref_code,
    f.fiscal_year,
    f1.org_name_raw,
    f1.org_category_type,
    f1.org_entity_id,
    f1.representative_name_raw,
    f1.treasurer_name_raw,
    COALESCE(f2.carry_over_prev, f1.carry_over_prev_cover, 0) AS carry_over_prev,
    f2.income_current_year,
    f2.total_income,
    COALESCE(f13.expense_grand_total, f2.total_expense) AS total_expense,
    f2.carry_over_next,
    COALESCE(f13.ordinary_expense_total, f2.ordinary_expense_total) AS ordinary_expense_total,
    COALESCE(f13.exp_personnel, f2.exp_personnel) AS exp_personnel,
    COALESCE(f13.exp_utility, f2.exp_utility) AS exp_utility,
    COALESCE(f13.exp_supplies, f2.exp_supplies) AS exp_supplies,
    COALESCE(f13.exp_office, f2.exp_office) AS exp_office,
    COALESCE(f13.political_expense_total, f2.political_expense_total) AS political_expense_total,
    COALESCE(f13.exp_org_activity, f2.exp_org_activity) AS exp_org_activity,
    COALESCE(f13.exp_election, f2.exp_election) AS exp_election,
    COALESCE(f13.exp_business_total, f2.exp_business_total) AS exp_business_total,
    COALESCE(f13.exp_business_media, f2.exp_business_media) AS exp_business_media,
    COALESCE(f13.exp_business_pr, f2.exp_business_pr) AS exp_business_pr,
    COALESCE(f13.exp_business_party, f2.exp_business_party) AS exp_business_party,
    COALESCE(f13.exp_business_other, f2.exp_business_other) AS exp_business_other,
    COALESCE(f13.exp_research, f2.exp_research) AS exp_research,
    COALESCE(f13.exp_grants, f2.exp_grants) AS exp_grants,
    COALESCE(f13.exp_other, f2.exp_other) AS exp_other
FROM pdf_files f
LEFT JOIN form_01_cover f1 ON f1.file_id = f.file_id
LEFT JOIN form_02_summary f2 ON f2.file_id = f.file_id
LEFT JOIN form_13_expense_summary f13 ON f13.file_id = f.file_id;
```

### 5.2 会計恒等式・明細突合検算＆未記載集約補完ルール

1. **総括表の会計恒等式（`verified_status` 判定根拠）**:
   - `carry_over_prev + income_current_year == total_income`
   - `total_income - total_expense == carry_over_next`
   - `ordinary_expense_total == exp_personnel + exp_utility + exp_supplies + exp_office`
   - `political_expense_total == exp_org_activity + exp_election + exp_business_total + exp_research + exp_grants + exp_other`
2. **明細合計との突合と `is_other_aggregate = 1` 補完（支出全費目対象）**:
   - 経常経費（`form_14_ordinary_expenses`）・政治活動費（`form_15_political_expenses`）・交付金支出（`form_16_grant_expenses`）の `row_kind = 'detail'` 合計額を費目別に集計し、`v_base_report_summary` の対応費目総括額と比較する。
   - 紙面上に `row_kind = 'other_aggregate'`（`その他の支出`）行が存在する場合はその金額を照合・採用し、総括額と個別明細計の差額（`summary_amount - itemized_sum`）が正で人件費・光熱水費・記載基準未満（5万円未満等）に相当する場合は、下流 `expense_details` 生成時に **`is_other_aggregate = 1`** レコードとして生成して総額と 100% 一致させる。

---

## 6. 基本DB → 統合マスターDB（非公開/公開二層）変換・抜粋・集計マッピング

統合マスター DB（[`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py) 全 11 テーブル）は、基本DBの各様式テーブルおよび外部マスタ（`data.js`、`source_urls` CSV、`party_colors.js`）から以下のルールで抜粋・集計・名寄せ生成される。

### 6.1 テーブル・カラム単位の対応マッピング

| 統合マスターDB テーブル | 主な供給元（基本DB / 外部マスタ） | 抜粋・集計・変換ルール |
|:---|:---|:---|
| **`prefectures`** | 固定マスタ (`00` 総務省, `01..47` 都道府県) | 固定 48 レコード投入（基本DB依存なし） |
| **`source_urls`** | 収集台帳 (`Reports/2025_download_list.csv` 等) ＋ `pdf_files.source_pdf_url` | 公表一覧 URL の台帳管理（`UNIQUE (pref_code, fiscal_year, target_url)`） |
| **`parties`** | [`party_colors.js`](file:///d:/dev/Giin/party_colors.js) ＋ `political_funds_db.py` `PARTIES` | 政党略称・正式名・公式 HEX カラーを同期 |
| **`politicians`** | `data.js`（国会議員マスタ）＋ 基本DB `entities` (`entity_type='politician'`) | `diet_member_id` で直結し、`entity_id` に `entities` の `M...` 13 桁 ID を付与 |
| **`organizations`** | **基本DB `form_01_cover`** ＋ `pdf_files` (`pref_code`) | ・`org_name` ← `form_01_cover.org_name_raw`（ファイル名フォールバック含む）<br>・`org_category` ← `form_01_cover.org_category_type`（`資金管理団体` / `国会議員関係政治団体` 等優先判定）<br>・`law_clause` ← `form_01_cover.diet_related_clause`<br>・`representative_name` ← `form_01_cover.representative_name_raw`<br>・`treasurer_name` ← `form_01_cover.treasurer_name_raw`<br>・`entity_id` ← `resolve_entity_id(form_01_cover.org_entity_id)` 経由で推移解決後の最新 `D...` / 法人番号 |
| **`organization_politician_links`** | **基本DB `form_01_cover`** ＋ `politicians` ＋ 既存 `member_name_db` / `seijishikin_member_map` | `form_01_cover.diet_candidate_name`・`fund_mgmt_notifier_name`・`representative_name_raw` を議員マスタ・別名辞書と照合し、年度別多対多リンクを生成（`UNIQUE (org_id, politician_id, fiscal_year)`） |
| **`organization_party_links`** | `organizations` (`org_category`, `org_name`) ＋ `organization_politician_links` ＋ `parties` | 議員紐づけ経由・団体区分・団体名ルール（`PARTY_MATCH_RULES`）で `org_id × party_id` の重複なし紐づけを生成 |
| **`reports`** | **基本DB `v_base_report_summary`**（`pdf_files` + `form_01_cover` + `form_02_summary` + `form_13_expense_summary`）＋ `page_jobs` | ・`carry_over_prev`, `income_current_year`, `total_income`, `total_expense`, `carry_over_next` ← `v_base_report_summary`（会計恒等式検証後）<br>・`grant_expense_total` ← `v_base_report_summary.exp_grants`<br>・`grant_expense_itemized_total` ← `SUM(form_15[item_category='寄附・交付金', row_kind='detail'].amount)` + `form_16[row_kind='detail']`<br>・`grant_expense_other_total` ← `form_15` の `other_aggregate` または差額補完値<br>・`verified_status` / `*_reconcile_status` ← §5.2 突合結果および `page_jobs.needs_review` 集約 |
| **`donors`** | **基本DB `form_07_donations`** / **`form_05_grant_income`** / **`form_11_party_payments`**（`row_kind='detail'`）＋ `entities` | ・**13 桁統合 ID 優先集約**: `resolve_entity_id(row.entity_id)` で推移解決した最新 ID ごとに `entities.canonical_name`, `prefecture`, `occupation` と統合し、`donor_key` を一意生成<br>・`full_address`（非公開のみ）← `row.cleaned_address`<br>・`office_address` ← 法人・政治団体のみ `row.cleaned_address`、個人は `''`（空文字）<br>・`occupation_raw` / `occupation_category` ← `row.cleaned_occupation` および `normalize_occupation()` |
| **`income_details`** | **基本DB `form_07_donations`**（主対象）、**`form_05_grant_income`**、**`form_11_party_payments`**（必要に応じ `form_08`）※ **`WHERE row_kind = 'detail'`** | ・`donor_type` ← `form_07.donor_category` / `form_11.payer_category`（`form_05` は `'政治団体'`）<br>・`category` ← 様式別区分（`個人からの寄附` / `法人・その他の団体からの寄附` / `政治団体からの寄附` / `本部・支部交付金収入` / `パーティー対価` 等）<br>・`payer_name` / `org_payer_name` ← `cleaned_name` / `*_name_raw`<br>・`payer_address`（非公開のみ）← `cleaned_address`（※公開 DB では列を物理除外）<br>・`payer_prefecture` ← `prefecture`<br>・`payer_occupation` / `occupation_category` ← `cleaned_occupation` / `normalize_occupation()`<br>・`amount` / `transaction_date` ← `amount` / `date_str`（or `date_iso`）<br>・`donor_entity_id` ← `resolve_entity_id(entity_id)` |
| **`expense_details`** | **基本DB `form_14_ordinary_expenses`** (`'経常経費'`)、**`form_15_political_expenses`** (`'政治活動費'`)、**`form_16_grant_expenses`** (`'政治活動費'` 交付金)、＋ `v_base_report_summary` 差額補完 | ・個別行: `WHERE row_kind = 'detail'` のみ抜粋（`page_subtotal`/`total` 除外で二重計上防止）<br>・集約行: `row_kind = 'other_aggregate'`（`その他の支出`）および §5.2 差額補完（人件費・光熱水費・5万円未満等）を `is_other_aggregate = 1` として投入<br>・`expense_group` ← `form_14`=`'経常経費'` / `form_15`,`form_16`=`'政治活動費'`<br>・`category` / `sub_category` ← `item_category` / `sub_category`<br>・`purpose` ← `purpose_raw`（`form_16` は `expense_item_raw`）<br>・`payee_name` / `org_payee_name` ← `cleaned_name` / `payee_name_raw`（`recipient_name_raw`）<br>・`payee_address`（非公開のみ）← `cleaned_address`（※公開 DB では列を物理除外）<br>・`recipient_org_id` ← 支出先が `organizations` に一致する政治団体の場合に解決<br>・`payee_entity_id` ← `resolve_entity_id(entity_id)` |

### 6.2 二層 DB 個人情報保護ルール & 基本DB限定保持項目

1. **非公開統合 DB → 公開統合 DB の物理除外（既存規約維持）**:
   - `build_ddl_script(include_private_columns=False)` により、`political_funds_public.db` では **`donors.full_address`・`income_details.payer_address`・`expense_details.payee_address`・`entities.private_address_key` の 4 列を DDL 上から物理的に除外**する。
   - `donors.office_address`・`income_details.office_address`・`expense_details.office_address` は `donor_type = '個人'` / `recipient_type = '個人'` の場合 `''`（空文字）とし、法人・政治団体の事務所所在地のみ格納する。
2. **基本DBにのみ保持し統合マスターDBへは抜粋しない項目**:
   - 表紙（`form_01_cover`）の `clerk_name_raw`（事務担当者氏名）、`phone_number_raw`（電話番号）、`admin_stamps_json`（選管受付スタンプ）、指定/特例適用期間詳細。
   - 明細テーブルの小計行（`row_kind = 'page_subtotal'`）・合計行（`row_kind = 'total'`）・行生テキスト（`raw_text`）・OCR 信頼度（`confidence`, `confidence_flags`）。
   - `form_04_loans`（借入金詳細）、`form_08_donation_mediation`（集めた期間等）、`form_12_party_mediation`、`form_17`〜`form_19`（資産・不動産利用詳細）、`form_20_oath`（押印有無・添付確認詳細）、`form_1015`（徴し難かった事情）、`form_1016`（振込明細目的書）。※これらは将来の分析機能拡張や証憑監査時に基本DBから直接参照・再集計する。

### 6.3 公開統合 DB 分析ビューへの到達経路

公開統合 DB（`data/political_funds_public.db`）の主要分析ビュー（[`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py#L496-L750)）は、上記 6.1 の抜粋・集計結果を経由して以下の経路で基本DBと接続される。

| 公開 DB 分析ビュー | 参照元統合テーブル | 実質的な基本DB原票供給元 |
|:---|:---|:---|
| `v_politician_yearly_summary` | `politicians`, `organization_politician_links`, `organizations`, `reports`, `prefectures` | `form_01_cover` ＋ `v_base_report_summary`（`form_02_summary` / `form_13_expense_summary`） |
| `v_organization_report_overview` | `organizations`, `prefectures`, `reports`, `organization_politician_links`, `politicians` | `form_01_cover` ＋ `v_base_report_summary` |
| `v_donor_politician_totals` | `income_details`, `donors`, `reports`, `organizations`, `organization_politician_links`, `politicians` | `form_07_donations` / `form_05_grant_income` / `form_11_party_payments` ＋ `entities` |
| `v_politician_donor_stats` | `v_donor_politician_totals` | 同上（ユニーク人数・総額・平均寄附額集計） |
| `v_grant_reconciliation` | `reports`, `organizations`, `expense_details` | `v_base_report_summary.exp_grants` vs `form_15` / `form_16` 明細集計 |
| `v_org_fund_flows` | `income_details`, `expense_details`, `reports`, `organizations` | 収入系（`form_05`/`07`/`11`）＋支出系（`form_14`/`15`/`16`）＋差額集約 |
| `v_organization_party_politician_links` | `organizations`, `organization_party_links`, `parties`, `organization_politician_links`, `politicians` | `form_01_cover` ＋ 政党・議員紐づけルール |
