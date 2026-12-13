# 政治資金データ基盤・Giin・FundMesh アーキテクチャ & ER 設計書

> 最終更新: 2026-12-13（Drop 80 準拠 / Single-SSoT 構成）  
> 関連ドキュメント:
> - [`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md)（基本DB・全22様式・`core_*` 詳細テーブル定義）
> - [`docs/template_table_definitions.md`](file:///d:/dev/Giin/docs/template_table_definitions.md)（総務省・都道府県テンプレート様式列定義）
> - [`Drops.md`](file:///d:/dev/Giin/Drops.md)（プロジェクト横断ロードマップ / `Track [Repo-Three-Way-Split]`）

---

## 1. 3リポジトリ責務分離・ファイル連携データフロー

現在 `D:\dev\Giin` 内に整理された `[DP]`（データ基盤）および `[GI]`（国会議員ダッシュボード）と、`D:\dev\FundMesh`（`[FM]` 政治資金ネットワーク可視化）の責務境界およびデータ受け渡し契約（`GIIN_DIR` / `< 25 MiB` 配信境界）を示す。

```mermaid
flowchart LR
    subgraph SRC["一次・公認二次データソース"]
        DIET["衆議院・参議院公式 / Wikipedia・Wikidata"]
        SOUMU["総務省・47都道府県 収支報告書 PDF"]
        NTA["国税庁 法人番号全件ZIP 586万社"]
        ABR["デジタル庁 ABRジオコーダ 127.0.0.1:8013"]
    end

    subgraph GI["Giin [GI] - 国会議員属性ダッシュボード (giin/ / ルート公開資産)"]
        G_UI["Git管理 公開静的資産: index.html / app.js / style.css"]
        G_PUB["DPから出力・同期: data.js / data/giin/member_name_db.json / party_colors.js / seijishikin_summary.js / seijishikin_donors.js"]
    end

    subgraph DP["PoliticalFundsData [DP] - 政治資金データ基盤 (pipeline/ / run_batch.py)"]
        P_DIET["scraper.py / giin.wiki_client (衆参公式・Wikipedia -> base.db格納)"]
        P_ING["pipeline/ingest/ + run_batch.py 2-Pass OCR抽出"]
        P_DICT["pipeline/cleansing/dictionaries/party_colors.json (政党カラーSSoT)"]
        P_ER["scripts/audit_donation_reconciliation.py + run_embedding_er.py"]
        P_SSOT["data/private/base.db Single-SSoT (base_diet_members + 22様式 + core_* / Git除外)"]
        P_PUBDB["data/political_funds_public.db >100MB ローカルSSoT / Release配布 (Git除外)"]
    end

    subgraph FM["FundMesh [FM] - 政治資金ネットワーク可視化 (D:/dev/FundMesh)"]
        FM_EXP["scripts/export_from_giin.py (GIIN_DIR環境変数契約 / 1ファイル参照)"]
        FM_TILES["Static Assets (<25MiB): overview_R7.json / tiles_R7_index.json / tiles z=1,2"]
        FM_D1["Compact D1 WITHOUT ROWID: entity_search + node_bundles (<95k writes/日)"]
    end

    DIET --> P_DIET --> P_SSOT
    G_UI -. "静的HTML/JS描画" .-> G_PUB
    P_DICT -->|"core_parties 同期 + party_colors.js 生成"| P_SSOT
    P_DICT -->|"pipeline/exporters.py export_party_colors_js()"| G_PUB
    SOUMU --> P_ING
    NTA --> P_ING
    ABR --> P_ING
    P_ING --> P_SSOT
    P_SSOT --> P_ER --> P_SSOT
    P_SSOT -->|"v_public_* 匿名化エクスポート"| P_PUBDB
    P_SSOT -->|"exporters: data.js + member_name_db.json + summary.js + donors.js (<25MiB)"| G_PUB
    P_PUBDB -->|"GIIN_DIR/data/political_funds_public.db (parties.color_hex 内包)"| FM_EXP
    FM_EXP --> FM_TILES
    FM_EXP --> FM_D1
```

### 境界とサイズ・プライバシー制約

| 領域 | コード配置 (`testing/` 含む) | 公開・配信成果物 | サイズ / Git 境界 |
|:---|:---|:---|:---|
| **`[GI]` Giin** | `giin/`, `testing/giin/` | `index.html`, `app.js`, `data.js`, `party_colors.js`, `seijishikin_summary.js`, `seijishikin_donors.js` | Cloudflare Pages 単一ファイル `< 25 MiB`（`data.js` / `member_name_db.json` 等は `[DP]` `base.db` からの片方向エクスポートを受領・PDF直接参照なし） |
| **`[DP]` DataPipeline** | `pipeline/`, `scraper.py`, `run_batch.py`, `scripts/*.py`, `testing/dp/` | `data/political_funds_public.db`（約 `314 MiB`）, `data.js`, `data/giin/member_name_db.json`, `party_colors.js`, `seijishikin_summary.js`, `seijishikin_donors.js` | `base_diet_members` / `party_colors.json` を含め原票・辞書を一元管理。`base.db` (`data/private/`)・`public.db` (`> 100 MB`) は Git 管理外 |
| **`[FM]` FundMesh** | `D:\dev\FundMesh` | `overview_{fy}.json`, `tiles/{fy}/{z}/{tx}_{ty}.json`, Compact D1 (`entity_search`, `node_bundles`) | 入力は `GIIN_DIR` 経由の `political_funds_public.db`（1ファイルのみ、`parties.color_hex` 読込）を片方向参照 |

---

## 2. `[DP]` End-to-End 抽出・監査・名寄せ・公開出力データフロー

```mermaid
flowchart TD
    S0["Stage 0 Preflight: base.db(base_diet_members) / party_colors.json / data/r7_pages.csv / ABR Port 8013 / NTA 586万社DB 検査"]
    S12["Stage 1-3: run_batch.py 2-Pass抽出 (Pass1 見出し様式ルーティング -> Pass2 表ROI + NDLOCR-Lite/PARSEQ OpenVINO NPU)"]
    CLN["クレンジング・正規化 (pipeline/cleansing + ABR自治体名解決 + NTA 13桁法人番号 + 統一13桁エンティティ採番)"]
    BASE["base.db 原票層: pdf_files -> page_jobs -> extracted_rows -> base_reports (report_uid) + form_01..20 / 1015 / 1016 (計22様式)"]
    REC["品質監査1: scripts/audit_donation_reconciliation.py (その2 vs その7 5種目突合・不整合検知)"]
    ER["名寄せ補助: scripts/run_embedding_er.py (multilingual-e5-small ONNX + 多段構造ガード + 2行ヘッダCSV人手承認 -> merge_entities_cluster 1-hop)"]
    CORE["Stage 4: pipeline/core_etl.py build_core() (R7 core_* 10テーブル + entity_clusters / unique_entity_redirects 構築)"]
    VIEWS["匿名化ゲート: v_public_* 12ビュー (full_address / payer_address / payee_address / private_address_key / entity_id をSQL射影で物理除外, 個人office_address空文字化)"]
    OUT1["data/political_funds_public.db (pipeline/exporters.py export_public_db)"]
    OUT2["seijishikin_donors.js (pipeline/exporters.py export_donors_js)"]
    OUT3["seijishikin_summary.js (pipeline/exporters.py export_summary_js)"]
    OUT4["party_colors.js (pipeline/exporters.py export_party_colors_js)"]
    OUT5["data.js + member_name_db.json (pipeline/exporters.py export_data_js / export_member_name_db_json)"]
    AUDIT["事後整合監査: audit_ssot_and_public_db() (空entity_id=0 / 匿名化漏洩=0 / 5項目恒等式・R7単年度検査)"]

    S0 --> S12 --> CLN --> BASE
    BASE --> REC
    BASE --> ER --> BASE
    BASE --> CORE --> VIEWS
    VIEWS --> OUT1 --> AUDIT
    VIEWS --> OUT2 --> AUDIT
    VIEWS --> OUT3 --> AUDIT
    CORE -->|"party_colors.json 連動出力"| OUT4
    BASE -->|"base_diet_members 出力"| OUT5
```

---

## 3. 単一 SSoT (`base.db`) ER 図

`base.db`（`data/private/political_funds_base.db`）は、(A) 物理証跡・統一エンティティ・1-hop クラスタ層、(B) 論理報告書・22様式原票層、(C) SSoT `core_*` ・公開匿名化ビュー層の 3 群から構成される。

### 3.1 (A) 物理 PDF 証跡・統一 13 桁エンティティ・1-hop クラスタレジストリ

```mermaid
erDiagram
    base_reports ||--o{ pdf_files : "report_uid (分冊1..N)"
    pdf_files ||--o{ page_jobs : "file_id (ページ1..M)"
    page_jobs ||--o{ extracted_rows : "job_id (1ページ原子的再実行)"
    entity_sequences ||--o{ entities : "採番プレフィックス D/U/M/P"
    entities ||--o{ entity_id_aliases : "old_entity_id -> new_entity_id"
    entities ||--|| entity_clusters : "1-hop解決 unique_entity_id"
    entity_clusters ||--o{ unique_entity_redirects : "クラスタマージ旧ID追跡"
    base_diet_members ||--o{ base_diet_member_aliases : "通称・別表記保持"
    base_diet_meta ||--o{ base_diet_members : "取得メタ情報"

    base_diet_members {
        TEXT diet_member_id PK "衆参議員連番 001..712"
        TEXT name
        TEXT furigana
        TEXT house "衆議院|参議院"
        TEXT party
        TEXT gender
        INTEGER elections
        TEXT birthdate "年齢数値は非保持"
        TEXT birthplace
        TEXT school
        TEXT faculty
        TEXT profile_url
        TEXT secondary_source
        TEXT secondary_fields_json
    }
    base_diet_member_aliases {
        TEXT diet_member_id PK
        TEXT alias_name PK
        TEXT source
    }
    base_diet_meta {
        TEXT meta_key PK
        TEXT meta_value
    }

    entity_sequences {
        TEXT prefix PK "D|U|M|P"
        INTEGER next_seq
    }
    entities {
        TEXT entity_id PK "13桁 (13桁法人番号 or D/U/M/P+12桁)"
        TEXT entity_type "corporation|political_org|unidentified_corp|politician|individual|party"
        TEXT canonical_name
        TEXT entity_key
        TEXT prefecture
        TEXT pref_code
        TEXT diet_member_id
        TEXT corporate_number
        TEXT private_address_key "非公開層のみ保持"
        TEXT status "active|merged"
        TEXT merged_into_id
    }
    entity_id_aliases {
        TEXT old_entity_id PK
        TEXT new_entity_id
        TEXT reason
        TEXT merged_at
    }
    entity_clusters {
        TEXT entity_id PK "不変detail側の元ID"
        TEXT unique_entity_id "統合先代表ID (1-hop)"
        TEXT reason
        TEXT updated_at
    }
    unique_entity_redirects {
        TEXT old_unique_entity_id PK
        TEXT new_unique_entity_id
        TEXT reason
        TEXT merged_at
    }
    pdf_files {
        INTEGER file_id PK
        INTEGER report_uid FK
        INTEGER part_no
        INTEGER total_parts
        TEXT file_path UK
        TEXT file_hash
        TEXT source_pdf_url
        INTEGER is_zero_activity
        INTEGER is_enriched
    }
    page_jobs {
        INTEGER job_id PK
        INTEGER file_id FK
        INTEGER page_no
        INTEGER form_no
        TEXT status "pending|processing|done|error"
        INTEGER is_attachment
    }
    extracted_rows {
        INTEGER row_id PK
        INTEGER job_id FK
        INTEGER file_id FK
        INTEGER page_no
        TEXT section_type
        INTEGER amount
        TEXT payer_or_payee
        TEXT address
        TEXT entity_id
    }
```

### 3.2 (B) 論理報告書 (`base_reports`) と全 22 様式テーブル群

各様式テーブルはすべて `report_uid` を論理連結キー、`file_id` / `job_id` / `page_no` を物理証跡キーとして保持する（複数年度・複数分冊・訂正版 `is_active` を非破壊共存）。

```mermaid
erDiagram
    base_reports ||--o| form_01_cover : "report_uid (表紙・届出区分)"
    base_reports ||--o| form_02_summary : "report_uid (収支の総括表)"
    base_reports ||--o{ form_03_business_income : "report_uid (事業による収入)"
    base_reports ||--o{ form_04_borrowing_income : "report_uid (借入金)"
    base_reports ||--o{ form_05_other_income : "report_uid (その他の収入)"
    base_reports ||--o{ form_06_hq_branch_grants : "report_uid (本部・支部交付金)"
    base_reports ||--o{ form_07_donations : "report_uid (寄附の内訳)"
    base_reports ||--o{ form_08_mediation_donations : "report_uid (寄附のあっせん)"
    base_reports ||--o{ form_09_party_fundraiser : "report_uid (特定パーティー対価)"
    base_reports ||--o{ form_10_fundraiser_mediation : "report_uid (パーティー対価あっせん)"
    base_reports ||--o{ form_11_fundraiser_details : "report_uid (政治資金パーティー開催事業)"
    base_reports ||--o{ form_12_political_fund_org : "report_uid (政治資金団体借入等)"
    base_reports ||--o| form_13_expense_summary : "report_uid (支出の総括表)"
    base_reports ||--o{ form_14_ordinary_expenses : "report_uid (経常経費)"
    base_reports ||--o{ form_15_political_expenses : "report_uid (政治活動費)"
    base_reports ||--o{ form_16_grants_summary : "report_uid (本部・支部交付金支出)"
    base_reports ||--o{ form_17_asset_summary : "report_uid (資産等の状況)"
    base_reports ||--o{ form_18_real_estate_borrow : "report_uid (不動産・土地建物の無償使用)"
    base_reports ||--o{ form_19_tax_deduction : "report_uid (寄附金税額控除書類)"
    base_reports ||--o{ form_20_oath : "report_uid (宣誓書)"
    base_reports ||--o{ form_1015_notification_15 : "report_uid (法第19条の15届出)"
    base_reports ||--o{ form_1016_notification_16 : "report_uid (法第19条の16届出)"

    base_reports {
        INTEGER report_uid PK
        TEXT fiscal_year "R6|R7|..."
        TEXT pref_code "00..47"
        TEXT jurisdiction_type "national|prefecture"
        TEXT report_group_key UK
        TEXT org_name_listed
        TEXT org_entity_id
        TEXT filing_type "regular|dissolution|amendment"
        INTEGER revision_no
        INTEGER is_active "1=採用最新版"
    }
    form_01_cover {
        INTEGER report_uid PK
        TEXT org_name_raw
        TEXT office_address_raw
        TEXT representative_name_raw
        TEXT treasurer_name_raw
        INTEGER is_diet_clause_1
        TEXT diet_candidate_name
    }
    form_02_summary {
        INTEGER report_uid PK
        INTEGER carry_over_prev
        INTEGER income_current_year
        INTEGER total_income
        INTEGER total_expense
        INTEGER carry_over_next
    }
    form_07_donations {
        INTEGER id PK
        INTEGER report_uid FK
        INTEGER file_id FK
        INTEGER job_id FK
        TEXT donor_category
        TEXT donor_name_raw
        TEXT address_raw
        INTEGER amount
        TEXT entity_id
    }
    form_15_political_expenses {
        INTEGER id PK
        INTEGER report_uid FK
        INTEGER file_id FK
        INTEGER job_id FK
        TEXT item_category
        TEXT purpose_raw
        TEXT payee_name_raw
        TEXT address_raw
        INTEGER amount
        TEXT entity_id
    }
```

### 3.3 (C) `core_*` SSoT 10 テーブル → `v_public_*` 12 匿名化ビュー → `political_funds_public.db` → `FundMesh` Compact D1

```mermaid
erDiagram
    core_prefectures ||--o{ core_source_urls : "pref_code"
    core_parties ||--o{ core_org_party_links : "party_entity_id"
    core_politicians ||--o{ core_org_politician_links : "politician_entity_id"
    core_organizations ||--o{ core_org_party_links : "org_entity_id"
    core_organizations ||--o{ core_org_politician_links : "org_entity_id"
    core_organizations ||--o{ core_reports : "org_entity_id"
    core_reports ||--o{ core_income_lines : "report_uid"
    core_reports ||--o{ core_expense_lines : "report_uid"

    core_organizations {
        TEXT entity_id PK
        TEXT org_name
        TEXT org_category "標準7区分"
        TEXT law_clause
        TEXT pref_code
    }
    core_reports {
        INTEGER report_uid PK
        TEXT org_entity_id FK
        TEXT fiscal_year "R7"
        TEXT fiscal_year_label "令和7年"
        INTEGER carry_over_prev
        INTEGER income_current_year
        INTEGER total_income
        INTEGER total_expense
        INTEGER carry_over_next
        TEXT pdf_url
    }
    core_income_lines {
        TEXT line_uid PK
        INTEGER report_uid FK
        INTEGER form_no
        TEXT donor_entity_id "非空13桁ID"
        TEXT donor_type
        TEXT payer_name
        TEXT payer_address "v_publicでは物理除外"
        TEXT office_address "個人分はv_publicで空文字化"
        TEXT payer_prefecture
        INTEGER amount
        INTEGER is_other_aggregate
    }
    core_expense_lines {
        TEXT line_uid PK
        INTEGER report_uid FK
        INTEGER form_no
        TEXT expense_group
        TEXT category
        TEXT payee_name
        TEXT payee_address "v_publicでは物理除外"
        TEXT office_address "個人分はv_publicで空文字化"
        TEXT payee_prefecture
        TEXT recipient_type
        TEXT recipient_org_entity_id
        TEXT payee_entity_id "非空13桁ID"
        INTEGER amount
        INTEGER is_other_aggregate
    }
```

#### `v_public_*` 匿名化ビューによる物理プライバシー保護ゲート

`pipeline/core_schema.py` の `PUBLIC_VIEWS_DDL` により、`data/political_funds_public.db`（および `FundMesh` D1 / 静的 JSON）には以下の射影制約のみを通過した列が出力される：

1. **個人詳細住所・内部アドレスキーの物理除外**: `entities.private_address_key`、`core_income_lines.payer_address`、`core_expense_lines.payee_address`、`full_address`、内部用 `entity_id` は公開テーブル `entities` / `income_lines` / `expense_lines` の DDL 自体に存在しない。
2. **個人の事務所住所と職業制御**: `v_public_entities` では `entity_type = 'individual'` のときのみ `occupation` を残し、`v_public_income_lines` / `v_public_expense_lines` では個人宛・個人発の `office_address` を空文字 `''` に強制変換し、都道府県・市区町村レベルの `public_location` のみを下流へ渡す。
3. **1-hop 代表 ID 解決**: すべての公開テーブルは `entity_clusters` 経由で `unique_entity_id` へ結合済みのため、下流の `FundMesh` 側は追加のエイリアス再帰解決なしで単一ノードを描画でき、旧 ID 遷移は `unique_entity_redirects` で追跡できる。
