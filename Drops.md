# Giin / FundMesh / 政治資金データ基盤 改善・開発マスタードキュメント (Drops.md)

> 最終更新: 2026-12-19  
> 運用規約は [`GLOBAL_RULES.md`](file:///C:/Users/m03k0/.gemini/antigravity/rules/GLOBAL_RULES.md) 第3章7項、および [`AGENTS.md`](file:///d:/dev/Giin/AGENTS.md) に準拠します。  
> 未着手の将来構想テーマは **「Track（トラック）」** として管理し、着手・完了した個別施策単位にはその時点の最新連番を付与して **「Drop（ドロップ）」** としてアーカイブ化します。  
> **運用ルール**: 実装完了した Track および CR ID は `1. 今後の改善・開発構想` と `2. 各Trackの詳細` から削除し、必要に応じて `3. 実装済 Drop一覧`（`Drop ID`・`完了日`・`施策名` のみ）および `4. アーカイブ：実装済み一覧（詳細）`（`主な変更対象`・`到達成果・定量数値`・補足事項）へ記録します。  
> 本ドキュメントは、**`[DP]`（政治資金データ基盤）**・**`[FM]`（FundMesh：政治資金ネットワーク可視化）**・**`[GI]`（Giin：国会議員属性ダッシュボード）** の3領域を横断管理する親マスタードキュメントです。

> [!NOTE]
> **現在の開発優先度・進行方針（2026-12-14 改定）**:
> - **Step 1〜3（完了・Drop 87）**: `[DP]` 10億円以上の残存 11 件＋偽巨大ノードのクリーンアップ、Git 統合、および本番環境（`fundmesh.sibw.dev`＋`giin.sibw.dev`）への一括反映を完了。
> - **Step 4（継続品質向上）**: 本番公開後の継続強化として、① Embedding 名寄せ Rank A 残余確認・データ精度向上（Drop 88〜92 段階推進）、② `CR-US-02/03` 全国 47 都道府県＋総務省の出典 PDF リンク切れ一括検査・差分再 OCR 同期、③ `[DP]` Phase 2（47都道府県残余約4万団体拡充）を段階推進する（`[GI]` Giin は保守運用・データ更新時のみ同期）。

---

## 1. 今後の改善・開発構想（Tracks ロードマップ）

| Track ID | 構想テーマ | 主な対象・内容 | 到達目標・期待価値 | ステータス |
|:---:|:---|:---|:---|:---:|
| **Track [DP-Expense-And-Prefecture]** | **`[DP]` 全支出明細データ化（経常経費＋政治活動費）& 47都道府県データ拡充** | **47都道府県 全団体（Phase 2）の寄附・全支出データ拡充**<br>- 47都道府県全団体（約5.2万件 PDF）への寄附・全支出抽出および名寄せ段階拡充 | 政治資金データ基盤の「収入＋全支出」および「総務省＋都道府県」の網羅化、FundMesh・Giin双方への高品質データ供給 | **構想（Phase 2）** |
| **Track [GI-Data-Sync-Maintenance]** | **`[GI]` Giin データ基盤同期メンテナンス運用** | **データ基盤更新時の適宜反映 & 品質ゲート維持**<br>- `[DP]` データ基盤更新時に `seijishikin_summary.js` / `seijishikin_donors.js` 等を再生成・同期<br>- `testing/run_test_suite.py`（Gate 1〜4）による既存ダッシュボードの整合性維持 | 新規開発工数を抑制しつつ、データ基盤の最新化成果を Giin にも継続反映 | **低優先（随時同期）** |
| **Track [Search-Filter-UX]** | **`[GI]` フリーワード検索（漢字・ふりがな）& 出身地フィルタ連動拡張** | **氏名/ふりがなインクリメンタル検索 & 棒グラフクリック連動フィルタ**<br>- 氏名・ふりがなによるリアルタイムインクリメンタル検索ボックスの実装<br>- 出身地別棒グラフの地域バークリック時のテーブル連動絞り込み | 特定議員の即時検索、出身地軸での議員探索UXの大幅向上 | **低優先（保留）** |
| **Track [Analytics-Expansion]** | **`[GI]` 属性分析チャートの拡充（学歴・当選回数）** | **出身校上位ランキング・当選回数分布構成比チャート**<br>- 出身校別（トップ20等）の棒グラフ可視化<br>- 当選回数別の構成比チャート（新人・中堅・ベテラン比率） | 多角的な議会デモグラフィックス分析ダッシュボードへの進化 | **低優先（保留）** |
| **Track [Repo-Three-Way-Split]** | **`[DP]` / `[GI]` / `[FM]` 物理3リポジトリ分離 & 公開DB 配布基盤整備** | **物理 3 リポジトリ独立化と配布基盤整備**<br>- 将来の Phase 2（47都道府県全団体約5.2万件拡充）等に合わせた物理 3 リポジトリ（`PoliticalFundsData`［`[DP]`］／`Giin`［`[GI]`］／`FundMesh`［`[FM]`］）切り出しと `GIIN_DIR` / `DATA_REPO_DIR` 契約の本番適用<br>- 公開 DB 外部配布基盤（GitHub Releases / R2）は、単一ローカル PC 運用が前提の間は保留（CI 自動化または外部 DB 配布を行う際の前提タスク） | 1リポジトリ＝1責務の明確化、`Giin` 公開リポジトリの軽量化、将来の CI/外部配布対応 | **物理3分割待ち / 配布基盤は保留** |
| **Track [DP-Source-URL-And-Correction-Sync]** | **`[DP]` 自治体公開 PDF リンク切れ検知・差し替え URL 再同期 & 訂正報告書差分再 OCR 基盤** | **公開後差し替えに伴うファイル名変更・404 化の自動定期検知と差分再取得・再 OCR 同期**<br>- 全国 47 都道府県＋総務省の定期一括リンク切れ検査<br>- 差し替え検知 PDF の自動再ダウンロード・ハッシュ比較・差分再 OCR・`base.db` 反映 | 一次出典 PDF リンク切れの迅速解消、訂正報告書・差し替え分のデータ鮮度維持と OCR 誤読の事後補完 | **構想（未着手）** |
| **Track [DP-FM-Party-Consolidated-Finance]** | **`[DP]`/`[FM]` 政党本部・支部間 内部資金移動の相殺（連結収支化）& 政党全体収支可視化** | **本部↔支部・支部↔支部間の内部取引相殺と政党単位の純額収支可視化**<br>- 同一政党内の本部↔支部間・支部↔支部間の交付金・寄附（内部資金移動）を特定・相殺消去し、二重計上を排除した連結収支（グロス／内部相殺額／ネット純額）を算出<br>- 政党全体としての外部収入源・外部支出構成および内部フロー展開/相殺切替を可視化 | 政党内部の資金循環による二重計上を排除し、各政党の実際の資金調達規模・外部支出構造を客観的に把握可能にする | **構想（未着手）** |
| **Track [DP-FM-MECE-Org-Category]** | **`[DP]`/`[FM]` 政治団体区分の MECE 4区分化 & 直交2属性フラグ管理** | **現行 `org_category`（7区分・非MECE）の再設計と総務省公式名簿突合**<br>- `CR-OC-01/02`（ローカル完了）: 総務省 `2025/12/31` 公式名簿 8 PDF 突合＋MECE 4区分・直交2属性フラグ・号数判定・FundMesh `DetailPopup` バッジ実装<br>- `CR-OC-03`（残）: FundMesh/Giin 検索・フィルタ UI（4区分＋2属性トグル）・本番反映 | 重複・排他漏れのない統計集計、誤分類の解消、資金管理団体・国会議員関係政治団体の横断フィルタ分析の実現 | **進行中（ローカル完了・フィルタUI/本番残）** |
| **Track [DP-Balance-Adjustment-Elimination]** | **`[DP]`/`[FM]` 「データ調整中」段階的解消（属性優先順）** | **本年収支 ≠ カテゴリ内訳計の解消を重要度順に推進**<br>- Priority 1: `資金管理=1 ／ 国会議員関係=1`（初期 `293/921` → **`0/921 (0.0%)` 完了**）<br>- Priority 2: 残りの `国会議員関係=1`（`791/1,994`）・`資金管理=1`（`699/1,526`）<br>- Priority 3: `資金管理=0 ／ 国会議員関係=0`（`4,284/8,992`）<br>- 報告形式は 4 表（MECE 4区分・属性フラグ・クロス・号数別）を標準化 | 政治資金透明化の中核となる国会議員・資金管理団体のデータ信頼度 100% 化、全体の調整中率低減 | **進行中（Priority 1 完了・Priority 2 次着手）** |
| **Track [FM-UI-UX]** | **`[FM]` 政治資金フロー可視化ツール UI/UX 改善** | **視認性・探索性・モバイル対応の段階的改善（`CR-FMUX-01`〜`11`）**<br>- 全 11 項目完了: ヘッダー/ポップアップ/ズーム/凡例/クイックジャンプ非重なり・タイトル整理（`政治資金フロー可視化ツール`）・「データ調整中」重複整理（ワーニングバナーのみ維持）・25件打ち切り解消＋インライン絞り込み・戻る/進む履歴＆URL同期・政党クイックジャンプ・リストホバー連動強調・キーボードショートカット＆フィルタリセット・選択時ラベル抑制・コンパクト億円表記＆構成比バー＆0円折りたたみ・凡例網羅化・モバイルボトムシート対応 | グラフ描画領域と操作性の向上、全件閲覧・共有・探索体験の改善 | **完了（CR-FMUX-01〜11 全完了）** |

---

## 2. 各Trackの詳細

### 【Track: Search-Filter-UX】`[GI]` フリーワード検索（漢字・ふりがな）& 出身地フィルタ連動拡張

> [!NOTE]
> `[GI]` Giin の新規UI機能開発は当面 **低優先（保留）** としています。

議員一覧テーブルの探索性と利便性を向上させる。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-SF-1** | フリーワード検索 | **氏名・ふりがなリアルタイムインクリメンタル検索の実装**<br>データ内に保持されている `furigana` および `name` を対象にした検索インプットを追加し、即時絞り込みを実現 | `index.html`<br>`app.js`<br>`style.css` | 低優先（保留） |
| **CR-SF-2** | 出身地グラフ連動 | **出身地別棒グラフクリック時のテーブル連動絞り込み（残工程）**<br>棒グラフの地域バーをクリックした際にも一覧テーブルが該当地域で自動絞り込まれるインタラクションを追加 | `index.html`<br>`app.js` | 低優先（保留） |

---

### 【Track: Analytics-Expansion】`[GI]` 属性分析チャートの拡充（学歴・当選回数）

> [!NOTE]
> `[GI]` Giin の新規UI機能開発は当面 **低優先（保留）** としています。

「国会議員 属性データ可視化ダッシュボード」として、より多面的な統計インサイトを提供する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-AE-1** | 学歴ランキング | **出身大学・学校別の上位ランキング棒グラフ**<br>議員数の多い出身校上位20校の分布と構成比を可視化 | `index.html`<br>`app.js` | 低優先（保留） |
| **CR-AE-2** | 当選回数・世代補完分析 | **当選回数別構成比チャート & 追加集計**<br>衆参両院・会派別の当選回数階層（1〜3回、4〜7回、8回以上等）の構成比を表示 | `index.html`<br>`app.js` | 低優先（保留） |

---

### 【Track: DP-Expense-And-Prefecture】`[DP]` 47都道府県 全団体データ拡充（Phase 2）

総務省届出分および都道府県主要団体に続き、残余の都道府県選管届出全団体へ寄附・全支出明細の抽出と名寄せを段階的に拡大する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-DP-04** | 全国全団体拡充（Phase 2） | **47都道府県 全団体（約5.2万件 PDF）の寄附・全支出データ化**<br>FundMesh v1.0 公開後の Phase 2 として、残余の都道府県選管届出全団体（約5.2万件）へ寄附・全支出抽出と名寄せを段階的に拡大する | `extract_prefecture_r7.py`<br>`political_funds_db.py` | 構想（Phase 2） |

---

### 【Track: GI-Data-Sync-Maintenance】`[GI]` Giin データ基盤同期メンテナンス運用

Giin（国会議員 属性データ可視化ダッシュボード）は当面新規機能開発を行わず低優先（保守運用）とし、`[DP]` データ基盤側の更新（全支出データ・都道府県データ・次年度更新等）が行われた際に、既存の同期生成物および品質ゲートを維持する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-GI-01** | データ同期・品質維持 | **データ基盤 (`base.db`) 更新時の Giin 向け JS 再生成・ゲート検証**<br>`[DP]` の更新時に `pipeline/exporters.py` (`export_summary_js` / `export_donors_js`) で `seijishikin_summary.js` / `seijishikin_donors.js` を再生成して Giin へ反映し、`testing/run_test_suite.py`（Gate 1〜4）および `test_member_name_db.py` の全合格を維持する | `pipeline/exporters.py`<br>`seijishikin_summary.js`<br>`seijishikin_donors.js`<br>`testing/run_test_suite.py` | 低優先（随時同期） |

---

### 【Track: Repo-Three-Way-Split】`[DP]` / `[GI]` / `[FM]` 物理3リポジトリ分離 & 公開DB 配布基盤整備

将来の Phase 2（47都道府県全団体約5.2万件拡充）等に向けて、データ基盤（`PoliticalFundsData`）・国会議員ダッシュボード（`Giin`）・資金フロー可視化（`FundMesh`）の物理 3 リポジトリ独立化と大容量公開 DB の配布基盤を整備する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-RS-02** | 物理 3 リポジトリ分離 | **3リポジトリ構成（`PoliticalFundsData` / `Giin` / `FundMesh`）への物理切り出し**<br>`PoliticalFundsData` リポジトリの独立化とローカル `GIIN_DIR` / `DATA_REPO_DIR` 契約の本番適用 | `giin/`・`pipeline/`<br>`testing/giin/`・`testing/dp/`<br>新データ基盤リポジトリ | **物理3分割待ち** |
| **CR-RS-03** | 公開 DB 配布基盤化 | **公開 DB の外部配布基盤（GitHub Releases / R2）と同期コマンド統一（残工程）**<br>CI 自動化または外部 DB 配布を行う際の前提タスク（単一ローカル PC 運用が前提の間は保留。現行は `.gitignore` 除外＋`GIIN_DIR` ローカル参照で完結済み） | `pipeline/exporters.py`<br>`FundMesh/scripts/export_from_giin.py` | **保留（CI/外部配布時）** |

---

### 【Track: DP-Source-URL-And-Correction-Sync】`[DP]` 自治体公開 PDF リンク切れ検知・差し替え URL 再同期 & 訂正報告書差分再 OCR 基盤

都道府県選挙管理委員会・総務省のウェブサイトでは、初回公開後に訂正・ファイル差し替え等が行われた際、PDF URL（ファイル名）が変更されて旧 URL が `404 Not Found` になる事例が発生する。これに対し、全国の定期リンク切れ検査・新 URL 自動同期と、差し替え済み PDF の差分再取得・再 OCR 反映を段階的に整備する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-US-02** | 全国一括検査 | **47 都道府県＋総務省の定期一括リンク切れ・差し替え検査**<br>`--all` による全ソース横断の定期検査（自治体別 `ambiguous` / `unmatched` 解消・区分併用での同姓同名団体突合強化を含む）を整備し、リンク切れ残存をゼロ維持する | `scripts/sync_pdf_source_urls.py` | 構想（未着手） |
| **CR-US-03** | 差分再取得・再OCR | **差し替え検知 PDF の自動再ダウンロード・ハッシュ比較・差分再 OCR**<br>URL 監査 CSV（`needs_re_ocr=1`）を入力として新 URL から PDF を再ダウンロードし、既存 `pdf_files.file_hash` と差分がある報告書のページ再 OCR・`base.db`（`report_uid=1735` の `自由民主党本部民主` OCR 誤読再検証含む）および下流公開 DB/JSON への再同期を自動化する | `pipeline/ingest/download_r7_reports.py`<br>`scripts/run_phase1_refresh.py` | 構想（未着手） |

---

### 【Track: DP-FM-Party-Consolidated-Finance】`[DP]`/`[FM]` 政党本部・支部間 内部資金移動の相殺（連結収支化）& 政党全体収支可視化

現行の単純合算では、同一政党内における「政党本部↔都道府県連・選挙区支部間」および「支部↔支部間」の交付金・寄附が送金側・受取側の双方で計上され、政党全体の収支規模が実際より大きく見える（二重計上）。これを企業会計の連結消去にならい相殺し、政党全体としての純収入・純支出（ネット連結収支）を算出・可視化する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-PC-01** | 連結相殺集計基盤 | **政党内 本部↔支部・支部↔支部 内部取引の特定・相殺消去と連結収支ビュー構築**<br>`core_org_party_links`・`is_headquarters`・`core_inter_org_reconciliation` を基に、同一政党所属団体間の交付金・寄附（収入 `その5/7/11` vs 支出 `その15`）を内部取引として判定・相殺消去し、政党別の「単純合算額（グロス）」「内部相殺額」「純額（ネット連結収支）」「片側未突合残差」を算出するテーブル／ビューを整備 | `pipeline/core_schema.py`<br>`pipeline/core_etl.py`<br>`pipeline/exporters.py` | 未着手 |
| **CR-PC-02** | 政党全体収支可視化 UI | **政党連結収支ダッシュボード／内部フロー相殺切替 UI の実装**<br>政党ごとの「グロス vs 内部相殺 vs ネット連結収支」比較、外部収入内訳（政党交付金・個人・法人・その他）と外部支出内訳（経常経費・政治活動費）、および本部↔支部・支部↔支部フローの相殺表示／展開表示の切替機能を実装 | `FundMesh/scripts/export_from_giin.py`<br>`FundMesh/src/`<br>（必要に応じ `Giin` UI） | 未着手 |

---

### 【Track: DP-FM-MECE-Org-Category】`[DP]`/`[FM]` 政治団体区分の MECE 4区分化 & 直交2属性フラグ管理

現行の `org_category` は「政治資金規正法第18条の2第1項の規定による政治団体」「資金管理団体」「国会議員関係政治団体」が「政党」「政党の支部」「政治資金団体」「その他の政治団体」と同一列に混在しており MECE ではない（また表紙 `その1` のチェックボックス誤読により、支部・後援会が `政党`・`政治資金団体` へ誤分類されている事例がある）。これを **MECE な 4 区分** と **独立した 2 属性フラグ** へ分離・再設計する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-OC-01** | スキーマ再設計 | **MECE 4区分＋直交2属性フラグの DB/公開スキーマ拡張**<br>- `org_category`（MECE 4区分）: `政党` ／ `政党の支部` ／ `政治資金団体` ／ `その他の政治団体`<br>- 属性フラグ（`1`/`0`）: `is_fund_management_org`（資金管理団体）・`is_diet_member_related_org`（国会議員関係政治団体）＋ `law_clause`（1号/2号/3号/みなし1号） | `pipeline/domain.py`<br>`pipeline/core_schema.py`<br>`pipeline/core_etl.py`<br>`pipeline/exporters.py` | **ローカル完了（2026-12-19）** |
| **CR-OC-02** | 公式名簿突合・是正 | **総務省 `2025/12/31` 公式政治団体名簿（8 PDF・都道府県分含む）パーサ＋突合判定**<br>`Reports/List/20251231` の全 8 種（`政党=14`, `政治資金団体=3`, `政党の支部=157`, `その他の政治団体=2,925`, `資金管理団体=522`, `国会議員関係_資金管理団体=597`, `国会議員関係_政治団体（総務省）=816`, `国会議員関係_政治団体（都道府県）=総務539＋都道府県1,370`）を 100% 抽出し、`mic_org_registry_20251231.json` へキャッシュ化。括弧付き別団体（`日本保守党(石濱 哲信)`等）の誤マッチガード込みで `政党=13`, `政治資金団体=3`, `政党の支部=7,869`, `その他の政治団体=5,548`、`law_clause` 付与 `2,060 / 2,915` 団体（`1号=1,005`, `1号・2号=722`, `2号=263`, `3号=50` 等） | `pipeline/mic_registry.py`<br>`pipeline/org_matching.py`<br>`testing/dp/test_mece_org_category.py` | **ローカル完了（2026-12-19）** |
| **CR-OC-03** | UI・フィルタ連携 | **FundMesh / Giin 側での 4区分・2属性フィルタおよび表示対応**<br>- 済（ローカル）: `DetailPopup` バッジ表示（`資金管理団体`・`国会議員関係政治団体（号数）`）、D1/静的JSON連携<br>- 残: 検索・フィルタ UI の 4区分＋2属性トグル、本番反映 | `FundMesh/scripts/export_from_giin.py`<br>`FundMesh/src/components/DetailPopup.tsx`<br>`FundMesh/src/` | **進行中（バッジ済・フィルタ残）** |

---

### 【Track: DP-Balance-Adjustment-Elimination】`[DP]`/`[FM]` 「データ調整中」段階的解消（属性優先順）

FundMesh 上で「データ調整中」（`本年の収入 ≠ 収入内訳計` または `本年の支出 ≠ 支出内訳計`）となる報告書を、政治資金の透明性・注目度が高い属性の組み合わせから優先的に解消する。

| CR ID | 優先度 | 対象・内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-BA-01** | Priority 1 | **`資金管理=1 ／ 国会議員関係=1` の完全解消**<br>初期 `293 / 921 (31.8%)` 団体・`306 / 970 (31.5%)` 報告書 → NPU 再 OCR＋目視 30 件＋Muse 259 件（Issue #2）反映により **`0 / 921 (0.0%)` 団体・`0 / 970 (0.0%)` 報告書** 達成 | `scripts/recover_missing_form13.py`<br>`scripts/reocr_100m_targets.py`<br>`scripts/sync_muse_sheet_overrides.py`<br>`seijishikin_overrides/R7_verified.json` | **完了（0.0%）** |
| **CR-BA-02** | Priority 2 | **残りの `国会議員関係=1` および `資金管理=1` の段階解消**<br>`資金管理=0 ／ 国会議員関係=1`（残 `791 / 1,994` 団体）および `資金管理=1 ／ 国会議員関係=0`（残 `699 / 1,526` 団体） | 同上 | 未着手 |
| **CR-BA-03** | Priority 3 | **`資金管理=0 ／ 国会議員関係=0` の L2 横展開＋再 OCR 削減**<br>`政党の支部`・`その他の政治団体` の一般残差（初期 `4,284 / 8,992` 団体） | `pipeline/base_db.py`<br>`scripts/reocr_100m_targets.py` | 未着手 |

#### 標準進捗報告フォーマット（本 Track 共通・更新時は必ず 4 表すべてを**団体ベースのみ**で報告／報告書ベース不要）

> **最新スナップショット（2026-12-19 時点・Priority 1 完了：Muse 398〜656 行目 259 件［Issue #2］反映後）**
> - 全体 `0円完全一致`: `7,702` → `7,749` → **`8,008` 件（基準比 `+306` 件 / 今回 `+259` 件）**（調整中: `6,147` → **`5,841` 件**）
> - `資金管理=1 ／ 国会議員関係=1`: `293 / 921 (31.8%)` → **`0 / 921 (0.0%)`** 団体、`306 / 970 (31.5%)` → **`0 / 970 (0.0%)`** 報告書（**完全ゼロ化達成**）

1. **MECE 4 区分（`org_category`）別**

| 区分（`org_category`） | 調整中（ユニーク団体単位） | 調整中（報告書単位） |
| :--- | ---: | ---: |
| 政党の支部 | 3,888 / 7,869 (49.4%) | 3,948 / 8,172 (48.3%) |
| その他の政治団体 | 1,886 / 5,548 (34.0%) | 1,893 / 5,660 (33.4%) |
| 政党 | 0 / 13 (0.0%) | 0 / 14 (0.0%) |
| 政治資金団体 | 0 / 3 (0.0%) | 0 / 3 (0.0%) |
| **合計** | **5,774 / 13,433 (43.0%)** | **5,841 / 13,849 (42.2%)** |

2. **属性フラグ別（`資金管理団体`・`国会議員関係政治団体`）**

| 属性 | 調整中（ユニーク団体単位） | 調整中（報告書単位） |
| :--- | ---: | ---: |
| 資金管理団体 = 1（はい） | 699 / 2,447 (28.6%) | 705 / 2,538 (27.8%) |
| 資金管理団体 = 0（いいえ） | 5,075 / 10,986 (46.2%) | 5,136 / 11,311 (45.4%) |
| 国会議員関係政治団体 = 1（はい） | 791 / 2,915 (27.1%) | 802 / 3,002 (26.7%) |
| 国会議員関係政治団体 = 0（いいえ） | 4,983 / 10,518 (47.4%) | 5,039 / 10,847 (46.5%) |

3. **`資金管理団体` × `国会議員関係政治団体` クロス**

| 組み合わせ | 調整中（ユニーク団体単位） | 調整中（報告書単位） |
| :--- | ---: | ---: |
| **資金管理=1 ／ 国会議員関係=1** | **0 / 921 (0.0%)** | **0 / 970 (0.0%)** |
| 資金管理=1 ／ 国会議員関係=0 | 699 / 1,526 (45.8%) | 705 / 1,568 (45.0%) |
| 資金管理=0 ／ 国会議員関係=1 | 791 / 1,994 (39.7%) | 802 / 2,032 (39.5%) |
| 資金管理=0 ／ 国会議員関係=0 | 4,284 / 8,992 (47.6%) | 4,334 / 9,279 (46.7%) |

4. **`国会議員関係政治団体 = 1` の号数区分（`law_clause`）別**

| 号数区分（`law_clause`） | 調整中（ユニーク団体単位） | 調整中（報告書単位） |
| :--- | ---: | ---: |
| 1号 | 356 / 1,005 (35.4%) | 361 / 1,028 (35.1%) |
| 1号・2号 | 29 / 722 (4.0%) | 30 / 769 (3.9%) |
| 2号 | 82 / 263 (31.2%) | 83 / 267 (31.1%) |
| 3号 | 13 / 50 (26.0%) | 13 / 50 (26.0%) |
| みなし1号 | 8 / 12 (66.7%) | 8 / 12 (66.7%) |
| 1号・3号 / 1号・2号・3号 / みなし複合 | 4 / 8 (50.0%) | 4 / 9 (44.4%) |
| （号数空） | 299 / 855 (35.0%) | 303 / 867 (34.9%) |

> *(参考: 初期基準 2026-12-19 Drop 95 + MECE 8 PDF 時点は `合計 6,067 / 13,433 (45.2%) | 6,147 / 13,849 (44.4%)`、`資金管理=1 ／ 国会議員関係=1: 293 / 921 (31.8%) | 306 / 970 (31.5%)`)*

---
### 【Track: FM-UI-UX】`[FM]` 政治資金フロー可視化ツール UI/UX 改善

UI の視認性・レイアウト整合・探索性を段階的に改善する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-FMUX-01** | レイアウト整合 | **上部ヘッダー・DetailPopup・右下ズームボタン・左下凡例の重なり解消**<br>ヘッダーを「タイトル＋検索＋主要アクション」1行に整理（詳細フィルタ折りたたみ）、`ResizeObserver` で `DetailPopup` 開始位置をヘッダー実高さ連動化、ポップアップ展開時はズームボタンを左へオフセット | `src/components/HeaderBar.tsx`<br>`src/components/DetailPopup.tsx`<br>`src/components/GraphStage.tsx`<br>`src/App.tsx` | 完了 |
| **CR-FMUX-02** | 表示整理 | **タイトル統一と「データ調整中」重複整理・凡例折りたたみ化**<br>ヘッダー・`<title>` を「政治資金フロー可視化ツール」へ統一（プロジェクト名 `FundMesh` は非表示）。上部バッジと下部「データ調整中」文言を削除して黄色ワーニングバナーのみ維持し、左下凡例を折りたたみ可能化 | `index.html`<br>`src/components/HeaderBar.tsx`<br>`src/App.tsx` | 完了 |
| **CR-FMUX-03** | 全件閲覧 | **DetailPopup「主な収入元・主な支出先・関係・所属」25件打ち切り解消**<br>各セクションに「さらに表示（+25件）」「すべて表示」ボタンとインライン絞り込み入力欄を追加 | `src/components/DetailPopup.tsx` | 完了 |
| **CR-FMUX-04** | ナビゲーション | **ノード遷移の「戻る／進む」履歴と URL 同期**<br>`DetailPopup` ヘッダーへの戻る・進むボタン追加、`?year=&node=&party=&flow=&min=` クエリ同期 | `src/App.tsx`<br>`src/components/DetailPopup.tsx` | 完了 |
| **CR-FMUX-05** | 空間移動 | **政党クイックジャンプバー**<br>他政党を非表示にせず各政党ハブへカメラ移動できるカラーピルナビ（`#party-jump-rail`） | `src/App.tsx`<br>`src/components/GraphStage.tsx` | 完了 |
| **CR-FMUX-06** | 連動強調 | **DetailPopup リスト項目ホバー ↔ キャンバス強調連動**<br>収入元・支出先・関係/所属ホバー時に対象相手ノード・接続エッジをハイライト | `src/components/DetailPopup.tsx`<br>`src/components/GraphStage.tsx` | 完了 |
| **CR-FMUX-07** | 操作性 | **キーボードショートカット & フィルタ一括リセット**<br>`Esc` で閉じる、`/`・`Ctrl+K` で検索フォーカス、検索候補の `↑`/`↓`＋`Enter` 選択、適用中フィルタ一括リセット | `src/App.tsx`<br>`src/components/HeaderBar.tsx` | 完了 |
| **CR-FMUX-08** | 視認性 | **選択中ノード周辺のラベル重なり抑制**<br>選択ノード＋金額上位 8 件の隣接ノードのみ常時ラベル表示（ホバー・リスト連動時は強制表示） | `src/components/GraphStage.tsx` | 完了 |
| **CR-FMUX-09** | 情報デザイン | **収支内訳のミニ構成比バー & 億円補助表記**<br>KPI カードへのコンパクト表記併記、内訳割合バー（3px）、`0円` 項目の折りたたみ切替 | `src/components/DetailPopup.tsx` | 完了 |
| **CR-FMUX-10** | 凡例改善 | **凡例の網羅化（政党・議員・政治団体の区別）**<br>政党（各党色・大円）・議員・政党系団体（各党色）・その他の政治団体（グレー）を凡例に追加 | `src/App.tsx` | 完了 |
| **CR-FMUX-11** | レスポンシブ | **モバイル・狭幅ウィンドウ対応**<br>`sm` 未満での `DetailPopup` ボトムシート化（`.detail-popup-sheet`）と凡例自動退避 | `src/index.css`<br>`src/components/DetailPopup.tsx`<br>`src/App.tsx` | 完了 |

---

## 3. 実装済 Drop一覧（Drop 1 〜 Drop 95）

| Drop ID | 完了日 | 施策名 |
|:---:|:---:|:---|
| **Drop 95** | 2026-12-19 | **`[DP]`/`[FM]` 3種別（`政党`・`政治資金団体`・`第18条の2第1項`）の「データ調整中」完全ゼロ化（汎用 L2 Pattern J/K 修復＋27件原本PDF目視確定・ローカル反映）** |
| **Drop 94** | 2026-12-19 | **`[DP]`/`[FM]` 目視レビュー（83件）横断品質改善 Wave 1〜3 完了（和文空白除去・ノイズ遮断・政党リンク・議員統合・重度誤読8件統合・確定値反映・FundMesh ローカル再同期）** |
| **Drop 93** | 2026-12-19 | **`[DP]` Stage 4 再構築高速化（副次インデックス後構築・正規化キャッシュ・6種並列エクスポート・`DISTINCT`監査）& `repair_split_address_occupation` `--stage4-only` 既定スキップ化 (`perf/stage4-rebuild-optimization`)** |
| **Drop 92** | 2026-12-14 | **Priority 3A (Pattern I L2)＋Priority 1 (`支出 =100%` `その13` 1頁復旧)＋Priority 2 (`1,000万〜1億円未満` NPU再OCR・分母0退行防止)** |
| **Drop 91** | 2026-12-14 | **分母0（`∞`）全件 L2 恒等式救済＋`その2` 1頁限定NPU再OCR＋高額分母0（1,000万円以上 `37`件）原本PDF目視確定** |
| **Drop 90** | 2026-12-14 | **1億〜10億円未満 136件の階層別L2是正＋対象限定NPU再OCR＋原本PDF目視確定** |
| **Drop 89** | 2026-12-14 | **`[DP]` 大阪府空枠OCRノイズ・`その13` `小計` 欠落・党費先頭枠誤読の L2 横展開修正 (`feature/drop89-osaka-and-exp-bd-l2`)** |
| **Drop 88** | 2026-12-14 | **`[DP]` Step 4① `core_inter_org_reconciliation` 決定的 L2 修復・`CR-IR-04` 解消・Embedding 名寄せ Rank A 第1弾適用 (`121`件)・`共產党→共産党`＆前後記号ノイズ正規化** |
| **Drop 87** | 2026-12-14 | **`[DP]`/`[FM]` Step 1（10億円超 11 件＋偽巨大ノード・明細外れ値最終クリーンアップ）・Step 2（`Giin`/`FundMesh` `origin/main` 統合・Stage 4・全検証ゲート通過）・Step 3（本番一括反映）** |
| **Drop 86** | 2026-12-13 | **`[DP]` 政治団体間 収支突合テーブル (`core_inter_org_reconciliation`)・自動トリアージ & 2行ヘッダ CSV 出力 (`CR-IR-01..03`)** |
| **Drop 85** | 2026-12-13 | **`[DP]`/`[FM]` 改良版 Cycle 3（Step A `10億円超`・党本部修正＋Step B 比率膨張解消＋Step C `form_13` 欠損 `149` 件ピンポイント復旧）** |
| **Drop 84** | 2026-12-13 | **`[DP]`/`[FM]` 総括表最大乖離 TOP 10 解消 Cycle 2（大阪4列コード・PARSEQ 4連重複・連結明細・熊本様式年月分離・`form_03..06` 復旧）** |
| **Drop 83** | 2026-12-13 | **`[DP]`/`[FM]` `base.db` 同一 `(report_uid, file_hash)` 重複 PDF 424 件クリーンアップ・再発防止ガード & 同額往復エッジ監査** |
| **Drop 82** | 2026-12-13 | **`[DP]`/`[FM]` 総括表（本年収入/支出 vs 内訳計）最大乖離 TOP10 原因調査 & 決定的パーサ/検算横展開修正** |
| **Drop 81** | 2026-12-13 | **`[DP]`/`[FM]` 政治団体ポップアップの収支カテゴリ内訳・主体別合算・支出目的表示** |
| **Drop 80** | 2026-12-13 | **`[DP]`/`[GI]` 国会議員マスタ（`data.js` / `member_name_db.json`）の基本DB (`base.db`) SSoT 移管 & 片方向エクスポート化 (`Track [Repo-Three-Way-Split]`)** |
| **Drop 79** | 2026-12-13 | **`[DP]` 大量 PDF OCR・DB 登録の 50 件分割コミット化（`base.db` 同期・PDF スキャン登録）** |
| **Drop 78** | 2026-12-13 | **`[DP]`/`[FM]` 政党カラー (`party_colors`) の Data Platform SSoT 移管 & FundMesh 側の `Giin/party_colors.js` 依存廃止 (`Track [Repo-Three-Way-Split]`)** |
| **Drop 77** | 2026-12-13 | **`[DP]`/`[GI]` Giin 直接 PDF 参照フロー廃止 & 基本DB (`base.db`) からの `seijishikin_summary.js` 生成一本化 (`Track [Repo-Three-Way-Split]`)** |
| **Drop 76** | 2026-12-13 | **`[DP]`/`[GI]` 3リポジトリ責務分離に向けたフォルダ整理・共通基盤リファクタリング・テスト再編・SSoT ER/データフロー設計更新 (`Track [Repo-Three-Way-Split]`)** |
| **Drop 75** | 2026-12-13 | **`[FM]` 空間タイル静的配信＋1日完遂 Compact D1（Hybrid H1）& Local限定 H3 目視レビュー基盤 (`Track [FM-Static-No-DB]`)** |
| **Drop 74** | 2026-12-13 | **`[FM]` FundMesh v1.0 公開基盤完了（`Track [FM-Public-Launch]` クローズ）& UI・レイアウト改善** |
| **Drop 73** | 2026-12-13 | **`[GI]` / `[FM]` 関連ツールリンクの `sibw.dev` ドメイン統一** |
| **Drop 72** | 2026-12-13 | **`[DP]` NPU/iGPU Embedding 活用 名寄せ補助＆多段偽陽性フィルタ基盤 (`CR-ER-01..03`)** |
| **Drop 71** | 2026-12-12 | **`[FM]` 単一 SSoT 化 Stage 4: D1 差分ハッシュ台帳（`--diff`）・新キー本番切替（`--reset`）＆ Workers デプロイ・09:30 JST 日次再開** |
| **Drop 70** | 2026-12-12 | **`[FM]` 単一 SSoT 化 Stage 3: FundMesh 新キー（`unique_entity_id`・`report_uid`・`#other_in`/`#other_out`）・R7-only エクスポート対応** |
| **Drop 69** | 2026-12-12 | **`[DP]` 単一 SSoT 化 Stage 2: `base.db` `core_*` 統合・1-hop `entity_clusters` 導入・公開 DB/donors.js R7-only 刷新・`private.db` 廃止準備** |
| **Drop 68** | 2026-12-12 | **`[DP]` 単一 SSoT 化 Stage 1: 統一キー基盤（`pipeline/keys.py`）・政党エンティティ型・base.db 年度コード移行** |
| **Drop 67** | 2026-12-12 | **`[DP]`/`[FM]` R7 報告書 出典 PDF URL のローカルパス混入修正（`download_list.csv` 原本 URL 解決・再発防止監査）** |
| **Drop 66** | 2026-12-11 | **`[DP]`/`[GI]`/`[FM]` Phase 1 R7 本番データ刷新（2-Pass 並列抽出・国会議員誤紐づけガード・都道府県7区分統一・25 MiB 分割・D1 10万/日分割投入・本番公開）** |
| **Drop 65** | 2026-12-10 | **`[GI]` Cloudflare Pages (`https://giin.sibw.dev/`) 独自サブドメイン公開対応 & 寄附先参照タブ非表示化** |
| **Drop 64** | 2026-12-07 | **ABR 投入前 OCR 誤読補正フック（`correct_address_ocr_errors`）7系統拡充 & 誤爆防止ガード** |
| **Drop 63** | 2026-12-07 | **Track [Political-Funds-OCR-Quality] 完了: デジタル庁 ABR ジオコーダー (`mt_town_all.csv.zip`) 本番一本化・FundMesh 連動自動起動・OCR誤読補正フック・全フォールバック廃止 Fail-Fast 化 (`CR-OQ-08`)** |
| **Drop 62** | 2026-12-07 | **Track [Political-Funds-OCR-Quality]: FundMesh 表示項目特化 OCR・構造抽出・名寄せ精度向上 (`CR-OQ-12`)** |
| **Drop 61** | 2026-12-07 | **Track [FM-Public-Launch]: FundMesh 13桁統合 `entity_id` 収支横断ノード統合 & `is_other_aggregate` 集計順修正 (`CR-FM-11`)** |
| **Drop 60** | 2026-12-07 | **Track [DP-Base-DB-Architecture] 完了: 基本DB→統合マスターDB ETL・13桁ID連動・2層匿名化・2行ヘッダCSV (`CR-BD-03`)** |
| **Drop 59** | 2026-12-07 | **Track [Political-Funds-OCR-Quality]: 取り消し訂正線認識 & 非抹消段抽出機構 (`CR-OQ-11`)** |
| **Drop 58** | 2026-12-07 | **Track [DP-Base-DB-Architecture]: `その7`・`その15` 残差ギャップ解消 (`CR-BD-07`)** |
| **Drop 57** | 2026-12-06 | **Track [DP-Base-DB-Architecture]: `その7`（寄附の内訳）・`その15`（政治活動費の内訳）明細抽出＆様式間突合是正 (`CR-BD-06`)** |
| **Drop 56** | 2026-12-06 | **Track [DP-Base-DB-Architecture]: 残課題一括対応 Step C（ダウンローダー正規化・ファイル名団体名正答化・`その17`/`その13`/`その20`/`その2`改修）(`CR-BD-05`)** |
| **Drop 55** | 2026-12-06 | **Track [DP-Base-DB-Architecture]: 構造的抽出精度改善 Step B（昇順様式シーケンス解決・2Dグリッド・表紙ROI・`その17`画素判定・会計恒等式ソルバー）(`CR-BD-04`)** |
| **Drop 54** | 2026-12-06 | **Track [Political-Funds-OCR-Quality]: 既存R7検算確定データ（693件）活用 自動採点ベンチマーク＆パレート分析・退行検知ハーネス (`CR-OQ-10`)** |
| **Drop 53** | 2026-12-06 | **Track [DP-Base-DB-Architecture]: 全22様式 基本DB実装（`NULL`/`0`厳密区別）・2行ヘッダCSV出力・表紙/総括/明細/資産抽出精度是正 (`CR-BD-02`)** |
| **Drop 52** | 2026-12-06 | **`[GI]` SNSシェア対応（URLパラメータ直リンク共有・OGP/Twitter Card・Cloudflare Pages Functions 動的OGP・フッター相互送客導線）** |
| **Drop 51** | 2026-12-06 | **Track [DP-Base-DB-Architecture]: 全22様式 基本DBテーブル定義書 & 基本DB→統合マスターDB変換アーキテクチャ設計 (`CR-BD-01`)** |
| **Drop 50** | 2026-12-06 | **Track [Repo-Three-Way-Split]: `FundMesh/AGENTS.md` 新設 & `export_from_giin.py` の `GIIN_DIR` 疎結合化 (`CR-RS-01`)** |
| **Drop 49** | 2026-12-06 | **Track [Political-Funds-OCR-Quality]: OCR高精度化（小計統一・外周罫線除去・列別制約）＋FundMeshクレンジング＋ABR＋国税庁586万件ローカル索引・13桁統合ID 本番統合 (`CR-OQ-01`, `02`, `04`)** |
| **Drop 48** | 2026-12-05 | **Track [Political-Funds-OCR-Quality]: 本番パイプライン ハイブリッド NPU 統合（`CR-OQ-07`）& Phase 1/2 NPU PoC（`CR-OQ-05`/`06`）** |
| **Drop 47** | 2026-12-05 | **リポジトリ棚卸・不要資材/デッドコード削除・`storage.py` 修正・統合テスト網羅性強化** |
| **Drop 46** | 2026-12-05 | **Track [Political-Funds-OCR-Quality]: 商用OSS SQLite WAL レジューム対応 政治資金PDF抽出パイプライン (`CR-OQ-03`)** |
| **Drop 45** | 2026-12-05 | **Track [FM-Public-Launch]: FundMesh ローカル実名／公開全匿名分離・3列政党縦レーン・重なり回避・支出区分UI (`CR-FM-01`〜`05`)** |
| **Drop 44** | 2026-12-04 | **Track [DP-Expense-And-Prefecture] Phase 1: R7 全支出明細（経常経費＋政治活動費）4並列OCR抽出 & 公開DB統合 (`CR-DP-01`〜`03`)** |
| **Drop 43** | 2026-12-05 | **`[GI]` / `[FM]` 政党別カラーパレット一元管理（`party_colors.js` 1箇所定義）＆視認性向上アップデート** |
| **Drop 42** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: `v_organization_party_politician_links` 重複排除・関係別分離（1:N / 1:N:N）** |
| **Drop 41** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: 政治団体×政党×国会議員 統合ビュー（`v_organization_party_politician_links`）& CSV出力** |
| **Drop 40** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: 政党マスタ（`parties`）& 政治団体×政党 紐づけ管理テーブル（`organization_party_links`）新設** |
| **Drop 39** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 人数ベース／金額ベース切替 & デフォルト政党色分け設定** |
| **Drop 38** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 政党別色分け表示トグル（公式政党カラー適用）** |
| **Drop 37** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析の政党（会派）別 横並び傾向比較ビュー追加** |
| **Drop 36** | 2026-12-03 | **Track [Donor-Analytics-And-Privacy-DB]: `(その7)` OCR列境界キャリブレーション是正・法人類似度クラスタリング統合 & `office_address`/全CSV再出力** |
| **Drop 35** | 2026-12-02 | **Track [Donor-Analytics-And-Privacy-DB]: 収支報告書 表紙「(その1)」OCR による政治団体マスタ 7 区分判定・登録** |
| **Drop 34** | 2026-12-02 | **Track [Donor-Analytics-And-Privacy-DB]: 寄附・交付金 収支突合DB基盤整備（`(その13)` vs `(その15)` 突合 & `v_org_fund_flows` 統合ビュー）** |
| **Drop 33** | 2026-12-02 | **Track [UI-UX]: サマリー・個別リスト・寄附者分析・寄附先参照の4タブ統合（ヘッダー直下配置）** |
| **Drop 32** | 2026-12-02 | **Track [Donor-Analytics-And-Privacy-DB]: 寄附明細 OCR 誤抽出根絶（横展開是正）& 寄附者別参照 1団体1行化＋寄附先詳細モーダル新設** |
| **Drop 31** | 2026-12-02 | **Track [Nationwide-Political-Funds-R7]: 令和7年分 全国・都道府県 政治資金データベース構築＆複数年度可視化統合** |
| **Drop 30** | 2026-12-01 | **Track [Donor-Analytics-And-Privacy-DB]: 二層SQLite DB（非公開/公開分離）・寄附明細抽出・寄附者分析＆個人/団体別逆引きUI** |
| **Drop 29** | 2026-12-01 | **Track [Nationwide-Political-Funds-R7]: 全国（総務省＋47都道府県）令和7年分 政治資金収支報告書 PDF 収集パイプライン構築・全件取得完了** |
| **Drop 28** | 2026-11-28 | **Track [UI-Wide-And-Annual-Funds]: 13列見切れ解消（ワイドレイアウト）& 次年度URL連携・複数年度切替対応・性別データ精査是正** |
| **Drop 27** | 2026-11-28 | **Track [UI-Political-Funds-List]: 政治団体名・令和6年収支額抽出・個別リスト合算表示・ポップアップ内訳表示** |
| **Drop 26** | 2026-11-28 | **Track [UI-Birthplace-Chart]: 出身地別グラフのデフォルト地域順化・「日本国外」表現統一・「不明」非表示化** |
| **Drop 25** | 2026-11-28 | **Track [UI-Member-Modal]: 議員詳細ポップアップ実装・外部リンクアイコン維持・一覧から学部名削除** |
| **Drop 24** | 2026-11-28 | **Track [Political-Funds-Data]: 総務省 収支報告書 PDF 取得・名寄せマスターDB構築・OCR ID紐づけ** |
| **Drop 23** | 2026-11-20 | **Track [Security-ZAP-DAST]: 脆弱性スキャン（OWASP ZAP DAST）パイプライン配備 & セキュリティ防御強化** |
| **Drop 22** | 2026-11-18 | **Track [Design-Harness]: 統合デザインハーネス準拠改修 & Design Quality Gate 統合テスト配備** |
| **Drop 21** | 2026-11-08 | **ローカルサーバー自動起動スクリプト (`start.bat`) 配備 & ポート 8007/8057 統合** |
| **Drop 20** | 2026-11-07 | **リファクタリングPhase 3（バックエンドモジュール分離 & 回帰テスト基盤）** |
| **Drop 19** | 2026-11-07 | **Track [Refactoring] (Phase 2): フロントエンド共通化・一覧描画高速化・サニタイズ** |
| **Drop 18** | 2026-11-07 | **Track [Refactoring] (Phase 1): バグ解消・初期ソートUI同期・CSS重複排除・コード衛生化** |
| **Drop 17** | 2026-10-23 | **Track [UI-Theme]: Wikipedia補完情報のフォント色および凡例のオレンジ色化** |
| **Drop 16** | 2026-10-22 | **Track [Dynamic-Age]: 年齢計算基準日およびヘッダー表示の「当日時点」リアルタイム化** |
| **Drop 15** | 2026-10-22 | **Track [Analytics-Expansion]: 出身地別棒グラフ 男女色分け表示 & 地域別女性比率可視化** |
| **Drop 14** | 2026-10-21 | **Track [Analytics-Expansion]: 年代別棒グラフ追加 & 性別色分け表示・年代別女性比率可視化** |
| **Drop 13** | 2026-10-21 | **Track [Secondary-Source-Wikipedia] (Part 3): 旧手動保護33名のWikipedia補完精査** |
| **Drop 12** | 2026-10-21 | **Track [Data-Integrity]: manualLock 完全撤廃 & インテリジェントマージ自動ガード化** |
| **Drop 11** | 2026-10-21 | **Track [Attribute-Expansion]: 性別属性追加 & 指定列順UI・ソート・フィルタ・比率表示** |
| **Drop 10** | 2026-10-21 | **Track [UI-UX]: 出身地フィルタ新設 & 氏名・会派・学部名ソート拡張** |
| **Drop 9** | 2026-10-21 | **Track [Secondary-Source-Wikipedia] (Part 2)**<br>(生年月日月日補完 & 生年通常色維持・月日色分けUI) |
| **Drop 8** | 2026-10-21 | **Track [Secondary-Source-Wikipedia]**<br>(Wikipedia/Wikidata 二次ソース連携・欠損補完) |
| **Drop 7** | 2026-10-18 | **Track [Data-Integrity]**<br>(`data.js`一本化・手動保護・アトミック保存・衛生化) |
| **Drop 6** | 2026-10-18 | **開発運用規約整備**<br>(`Drops.md`・`Agent.md` 策定 & `GLOBAL_RULES.md` 連携) |
| **Drop 5** | 2026-10-04 | **公開基盤整備 & 名称・出典改訂**<br>(GitHub Pages・人口統計資料集2024・名称変更) |
| **Drop 4** | 2026-08-16 | **属性抽出拡張 & 出身校パーサー正規化**<br>(当選回数取得・1/1基準日・学歴クレンジング) |
| **Drop 3** | 2026-08-16 | **出身地データ可視化 & 出身地特定強化**<br>(出身地別棒グラフ・市区町村辞書・不明精査) |
| **Drop 2** | 2026-08-16 | **パーサー強化 & 個別ID更新機能**<br>(生年月日パーサー改修・`-i` オプション) |
| **Drop 1** | 2026-08-16 | **初期基盤構築**<br>(衆参全712名データ収集・Web可視化) |

---
## 4. アーカイブ：実装済み一覧（詳細）

### 【Drop 95】`[DP]`/`[FM]` 3種別（`政党`・`政治資金団体`・`第18条の2第1項`）の「データ調整中」完全ゼロ化（2026-12-19）
- **主な変更対象**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), `Drops.md`
- **到達成果・定量数値**:
  1. **汎用 L2 ルール横展開 (`pipeline/base_db.py`)**:
     - **Pattern J**（`AUTO_REPAIRED_F13_EMPTY_BOX_NOISE`）: `form_02_summary.total_expense == form_13_expense_summary.political_expense_total` かつ `ordinary_expense_total` が空枠ノイズ値（`{1,10,11,100,111,196..202}`）で `form_14` 明細 0 件の行を `0` 化（全区分で **11 件**修復、対象 `1226`, `12032`）。
     - **Pattern K**（`AUTO_REPAIRED_DONATION_IND_X1000_FROM_TOTAL`）: 単独 `donation_individual * 1000 == donation_total` が `income_current_year` と 1 円一致する桁脱落を復元（全区分で **3 件**修復、対象 `11845`）。
     - `base.db` 全 `13,328` 件適用結果: 計 **108 アクション**（Pattern H `86+3` 件含む）。対象 29 件のうち `11845`・`12032` が即座に 1 円完全一致。
  2. **原本 PDF 目視確定 (`R7_verified.json`)**:
     - 残存 27 件すべての原本 PDF（`その2`・`その3〜7`・`その13`）を目視確認し、1 円完全一致の確定値を [`R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json)（計 `561` 件）へアトミック反映（原本自体の計算誤記は `0` 件）。`org_category` は今回変更せず、将来の **`Track [DP-FM-MECE-Org-Category]`** として起票。
  3. **Stage 4 再構築 & 監査結果 (`political_funds_public.db`)**:
     - `政党`: `4/17 (23.5%)` → **`0/17 (0.0%)`**（団体単位 `0/16`）
     - `政治資金団体`: `10/29 (34.5%)` → **`0/29 (0.0%)`**（団体単位 `0/27`）
     - `政治資金規正法第18条の2第1項の規定による政治団体`: `15/26 (57.7%)` → **`0/26 (0.0%)`**（団体単位 `0/26`）
     - 全体合計: 報告書単位 `6,186 → 6,147 / 13,849 (44.4%, -39件)`、**`0円完全一致: 7,663 → 7,702件 (+39件)`**、`overrides_applied=722`。
  4. **検証・反映範囲**: `test_summary_top10_fixes.py` + `test_core_ssot.py` **`31/31 OK`**。ユーザー指定に従い **ローカル反映までで停止**（Git Push・本番リモートデプロイ未実施）。

### 【Drop 94】`[DP]`/`[FM]` 目視レビュー（83件）横断品質改善 Wave 1〜3 完了（2026-12-19）
- **主な変更対象**: [`pipeline/cleansing/name.py`](file:///d:/dev/Giin/pipeline/cleansing/name.py), [`pipeline/core_schema.py`](file:///d:/dev/Giin/pipeline/core_schema.py), [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py), [`scripts/clean_entities_wave1_l2.py`](file:///d:/dev/Giin/scripts/clean_entities_wave1_l2.py), [`pipeline/cleansing/dictionaries/donor_name_aliases.json`](file:///d:/dev/Giin/pipeline/cleansing/dictionaries/donor_name_aliases.json), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`testing/dp/test_wave1_name_cleanup.py`](file:///d:/dev/Giin/testing/dp/test_wave1_name_cleanup.py), [`testing/dp/test_wave2_party_and_politician_links.py`](file:///d:/dev/Giin/testing/dp/test_wave2_party_and_politician_links.py), [`D:\dev\FundMesh\scripts\export_from_giin.py`](file:///D:/dev/FundMesh/scripts/export_from_giin.py), `Drops.md`
- **到達成果・定量数値**:
  1. **Wave 1（`CR-VR-01`・名寄せ・ノイズ横展開）**: 和文間空白除去（個人姓・名間含む）・二重反復/吃音縮約・接頭/接尾ノイズ除去・拡張同上継承＆ゴミノード遮断・政党本部重複統合を実装・実行（`detail_names_normalized=207,716`, `entities_normalized=79,555`, `entities_merged=22,565`, `ditto_inherited=236`, `garbage_detail_nulled=5,807`, `garbage_entities_deactivated=3,927`）。`一般財団法人国民政治協会` 重複ルート 8 件も統合済み。
  2. **Wave 2（`CR-VR-02`・政党色・議員紐付）**: `v_public_entities` へ `WHERE e.status = 'active'` を追加、政党名付き相手先団体への `org_party_links` 自動付与（`+4,448` 件・今回再構築 `+4,446` 件）、個人寄附者↔国会議員の安全条件付き統合（`421` 件：職業一致 `225`・都道府県一致 `196`）、および FundMesh `export_from_giin.py` 連携を実装。
  3. **Wave 3（`CR-VR-03`・重度誤読・個別確定値・ローカル再同期）**:
     - `donor_name_aliases.json` へ重度 OCR 誤読 8 件を追記し、`base.db` にて 8 エンティティ（`D000000010201`, `D000000010202`, `D000000028519`, `D000000014285`, `U000000006469`, `U000000006470`, `D000000014465`, `D000000014466`）を正準ルートへ統合、`D000000007373` を `広島県柔道整復師連盟` へリネーム。
     - 明細 3 行（`#25` `form_05` `id=45012`: `2 → 200,000`, `#34` `form_05` `id=39423`: `590,000 → 1,025,000`, `#36` `form_15` `id=415673`: `NULL → 277,750`）を修正し、`R7_verified.json`（計 `534` 件）へ 1 円完全一致オーバーライド 3 件（`uid=6209`, `3200`, `8063`）を追加（`#28` `uid=12128` 及び `#64` `P000000118040` は解消済）。
     - Stage 4 再構築完了（`151.03s`, `overrides_applied=695`, **`0円完全一致: 7,660 → 7,663件`**, `1億円以上: 0件`, `public.db entities=209,880`）。
     - FundMesh ローカル再エクスポート（`orgs=12,276`, `nodes=204,515`, `edges=275,574`, 静的 JSON `184` ファイル / `131.61 MB`, SQL バッチ `567`）・ローカル D1 リシード（`27s`, `entity_search=184,504`, `node_bundles=34,205`, `ocr_feedback=0` アーカイブ済維持）・`dist/` 再ビルド＆再起動（Port `8012`・`meta.json` / `overview_R7.json` HTTP `200` 疎通確認済）。
  4. **検証**: `test_wave1_name_cleanup.py` / `test_wave2_party_and_politician_links.py` `8/8 OK`、`public.db` 統合済み 8 ID 不在・確定値反映確認済み。

### 【Drop 93】`[DP]` Stage 4 再構築高速化 & `repair_split_address_occupation` 実行条件適正化（2026-12-19）
- **主な変更対象**: [`pipeline/core_schema.py`](file:///d:/dev/Giin/pipeline/core_schema.py), [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py), [`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py), [`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py), [`testing/dp/test_core_ssot.py`](file:///d:/dev/Giin/testing/dp/test_core_ssot.py), `Drops.md`
- **変更内容**:
  1. **`repair_split_address_occupation()` 実行条件の適正化**: `--repair-occupation` オプションを追加し、フル更新（Stage 1〜3 経由）時は自動実行、`--stage4-only` 時は既定スキップ（明示指定時のみ実行）へ変更（実測で `--stage4-only` 時の `281,055` 行スキャン・更新 `0` 件を回避）。
  2. **バルク投入時の副次インデックス後構築 & SQLite PRAGMA 最適化**: `pipeline/core_schema.py` に `CORE_INDEX_NAMES` / `CORE_INDEX_STATEMENTS`（10 本）および `PUBLIC_DB_TABLES_DDL` / `PUBLIC_DB_INDEXES_DDL` / `PUBLIC_INDEX_NAMES`（6 本）を分離定義。`build_core()` ではトランザクション内で `conn.execute()` により 10 本を `DROP INDEX IF EXISTS` → 全件投入後に一括再作成し（`executescript` 不使用）、`export_public_db()` では 12 テーブル全件投入後に 6 本を一括作成。あわせて `PRAGMA cache_size = -131072` / `PRAGMA temp_store = MEMORY` を適用。
  3. **`build_core()` ホットパスのキャッシュ化・事前計算**: `clean_name` / `build_political_org_reconcile_key` に `lru_cache(maxsize=65536)` を適用。`reconcile_political_org_clusters()` で `c_pref_nm` / `c_places` を事前計算して候補ループ内の再計算を排除。`_AbrCacheOnlyResolver` に `PRAGMA cache_size = -65536` を設定。
  4. **エクスポート 6 種の並列実行**: `build_core()` 完了後の `?mode=ro` 読取特性を活かし、`ThreadPoolExecutor(max_workers=6)` で `public_db` / `data_js` / `member_name_db` / `party_colors_js` / `summary_js` / `donors_js` を並列実行。各タスクおよびフェーズ別所要時間（`stage_timings_sec`）を `refresh_summary.json` へ記録。
  5. **監査クエリの `SELECT DISTINCT` 化**: `audit_ssot_and_public_db()` の非集約 `entity_id` 検証を `SELECT DISTINCT` へ変更（空文字・NULL・不正 ID の検出条件は同一）。
  6. **Stage 0 補助 DB チェック最適化**: `--stage4-only` 時は正本 `base.db` の `PRAGMA quick_check` を必須維持しつつ、`batch.db` / `abr_geocode_cache.db` の `quick_check` を既定スキップ（`--full-health-check` で強制実行可能）。
- **検証結果**:
  - `testing/dp/test_core_ssot.py` + `testing/dp/test_base_db.py`: **`32 tests OK`**（`skipped=1`: worktree に Git 管理外 CSV 不在のため）。
  - `testing/run_test_suite.py --scope giin`: Gate 1〜4 全合格。
  - 本番規模 `base.db`（`13,849` 報告書 / 約 `76.7` 万明細行）での `[CORE_ETL]` ループ単体実測: **`56.7s`**（既存 WIP 側の `wave1` 変更マージ後に同一条件での全体 Before/After 再計測を実施予定）。

### 【Drop 92】Priority 3A (Pattern I L2)＋Priority 1 (`支出 =100%` `その13` 1頁復旧)＋Priority 2 (`1,000万〜1億円未満` NPU再OCR・分母0退行防止)（2026-12-14）
- **主な変更対象**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/recover_missing_form13.py`](file:///d:/dev/Giin/scripts/recover_missing_form13.py), [`scripts/reocr_100m_targets.py`](file:///d:/dev/Giin/scripts/reocr_100m_targets.py), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), [`testing/dp/test_recover_missing_form13.py`](file:///d:/dev/Giin/testing/dp/test_recover_missing_form13.py), `Drops.md`
- **到達成果・定量数値**: ・**Priority 3A（OCRゼロ L2 Pattern I）**: `repair_form02_summary_identities()` に **Pattern I**（5列繰越恒等式成立下の単一収入内訳桁膨張是正：`I1` 二重計上 / `I2` 明細・`form_07` 区分一致 / `I3` 先頭/末尾トリム）および 11 内訳列 `UPDATE form_02_summary` を追加し `40/813` 件修復<br>・**Priority 1（`支出 =100%` 1頁限定 NPU 復旧）**: `recover_missing_form13.py` を拡張（`ord=0/NULL AND pol=0/NULL` 空 `form_13` 対象化、Pass A/B 2段階プローブ、東京都 `layout_variant='prefecture'` 非退行 `SAVEPOINT` フォールバック）し `253/1,085` 件を復旧（`exp =100%`: `1,115 → 864 → 最終 826`）<br>・**Priority 2（`1,000万〜1億円未満` NPU再OCR＋分母0退行ガード）**: `reocr_100m_targets.py --min-diff 10000000 --max-diff 100000000 --device npu` で `357/711` 件改善（乖離低減計 `8,756,428,773` 円）。新規分母0退行 `8` 件の発覚を受け `_try_apply_form02_candidate()` の `no_new_zero` ガードを通常採用パスへ常時適用（回帰テスト追加）、`UID 9013` を再OCRで解消し残 `7` 件（`4202, 4248, 6062, 6637, 7774, 9618, 10404`）を原本PDF目視確定のうえ `R7_verified.json`（全 `142` 件）へ反映<br>・**結果（`13,899`件・Stage 4 後）**: **`0%` 完全一致 `7,095 (51.0%) → 7,294 (52.5%, +199)`**、`either_mismatch` **`6,804 → 6,605 (-199)`**（収入 `5,916 → 5,830`, 支出 `2,480 → 2,190`）、**`支出 =100%` `1,115 → 826 (-289, -25.9%)`**、**`1,000万〜1億円未満` `774 → 518 (-256, -33.1%)`**、`1億円以上` `0` 件維持、単側 `>=1,000万円` 分母0 `0` 件、最大残差 `99,998,900 → 97,288,280` 円（`>=5,000万円: 73件`, `>=3,000万円: 168件`）。`testing/run_test_suite.py` (`scope=all` Gate 1〜4) & `build_pages_dist.py` (`9` ファイル `10.34 MiB < 25 MiB`) 全合格

### 【Drop 91】分母0（`∞`）全件 L2 恒等式救済＋`その2` 1頁限定NPU再OCR＋高額分母0（1,000万円以上 `37`件）原本PDF目視確定（2026-12-14）
- **主な変更対象**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/reocr_100m_targets.py`](file:///d:/dev/Giin/scripts/reocr_100m_targets.py), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), `Drops.md`
- **到達成果・定量数値**: ・**OCRゼロ L2 是正 (`base.db`)**: `repair_form02_summary_identities()` に **Pattern G**（`total_income - carry_over_prev == inc_bd` 等から `income_current_year=0/NULL` 復元）および **Pattern H**（`total_income - carry_over_next == exp_bd` / 確定 `form_13` から `total_expense=0/NULL` 復元）を追加し `16` 件を即時修復（`915 → 899` 件）<br>・**`その2` 1頁限定 NPU 再OCR (`reocr_100m_targets.py`)**: `--zero-denom-only --form02-only` により残存 `899` 件の `その2` 1頁のみ再OCR（`567` 件改善・乖離低減計 `757,820,686` 円・分母0 `915 → 553` 件）<br>・**高額分母0（`>=1,000万円` `37`件）目視確定**: 同一PDF重複 `1858/1859` 含む全 `37` 件を原本PDF目視確定し `R7_verified.json` へ反映（`36` 件が収支とも1円完全一致、`UID 4478` は原本手書き `504,170` vs `8,996,413` の不整合 `200,000` 円を注記付で原本通り記録）<br>・**結果（`13,899`件・Stage 4 後）**: **分母0（`max`）`915 → 516 件`（-43.6%）**（収入 `830 → 438`, 支出 `112 → 98`）、**高額分母0（`>=1,000万円`）`37 → 0 件`**、**`0%` 完全一致 `6,845 (49.2%) → 7,095 (51.0%, +250)`**、`1億円以上` 乖離 **`0` 件維持**、`testing/run_test_suite.py` (`scope=all` Gate 1〜4) & `build_pages_dist.py` (`9` ファイル `10.36 MiB < 25 MiB`) 全合格

### 【Drop 90】1億〜10億円未満 136件の階層別L2是正＋対象限定NPU再OCR＋原本PDF目視確定（2026-12-14）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py), [`scripts/reocr_100m_targets.py`](file:///d:/dev/Giin/scripts/reocr_100m_targets.py), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`seijishikin_overrides/SS20261127.json`](file:///d:/dev/Giin/seijishikin_overrides/SS20261127.json), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py)
- **到達成果・定量数値**: ・**Tier-1/Phase 2A L2**: 空枠連結除去 / `/`抹消・英語誤認識抑止 / `Pattern E/F`・`form_13`半列重複除去 / `<100M`逆流ガード追加<br>・**対象限定再OCR**: OpenVINO NPU Dual-Pass 再OCR（`108`件中`85`件改善）＋広域 `form_13` スキャン（`4`件復旧）＋`extract_structured_form_page` 4px内部インク判定導入<br>・**原本PDF目視確定**: 残存`39`件＋8桁切詰`2`件を目視確定（`37`件1円完全一致、原本自体に計算差がある`4`件も確定値反映）<br>・**結果（`13,899`件）**: **`1億〜10億円未満` `136 → 0 件`（-100%）**・**`1億円以上` 完全ゼロ化**・完全一致 `6,804 → 6,845 件`・最大残差 `5.33億 → 99,998,900円`

### 【Drop 89】`[DP]` 大阪府空枠OCRノイズ・`その13` `小計` 欠落・党費先頭枠誤読の L2 横展開修正 (`feature/drop89-osaka-and-exp-bd-l2`)（2026-12-14）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), `Drops.md`
- **到達成果・定量数値**: **再 OCR ゼロ（L2 `raw_text` 非退行再パース＋Stage 4 再構築）で大阪府空枠ノイズ・`その13` `exp_bd=0`・党費先頭誤読を横展開修復**:<br>1. **決定的パーサ横展開 (`pipeline/forms.py`)**: `join_split_amount_cells()` / `extract_row_amount_candidates()` で大阪府様式等の空枠 OCR ノイズ（`"100"`, `"111"`, `"196".."202"`）および末尾 `111` 除去を拡張し、全空枠ノイズ先頭接頭辞に限り `<3桁` サブ列停止例外を許可（`["100","100","16","5 5 8","20"] → 16,558` 等、`["100","0 0 0"] → 100,000` は保全）。`parse_son13_expense_summary_structured()` に `_is_son13_subtotal_row()`（`ノ\|計`・`ノ言`・`小 1`・`小(1)~(4)`・単独 `小`・`小小計` および 2 セル分割両候補）を、`reconcile_son13_with_summary2()` に `calc_ord/calc_pol` 部分回復（`UID 8859` 型）と `s2_total_expense` 欠損時の編集距離 1 復元（`UID 3279` 支出 `144,721,023` 円一致化）を追加。`parse_son2_summary_structured()` で `cands_by_col["dues_amount"]` 登録を補完し `dues_amount > income_current_year` 時の先頭誤読を接尾復元（`UID 7808`: `182,108,400 → 2,108,400`）。<br>2. **L2 再パース & Stage 4 再構築結果 (`political_funds_public.db` `13,899` 件)**: 非退行再パース（`612` 件＋対象 `635` UID 差分 `69` 件）と Stage 4 再構築（`138.45s`, `public_db=291.08 MB`, `income_lines=430,356`, `expense_lines=342,980`）により、**完全一致 `6,729 → 6,804` 件（`49.0%`, `+75`）**、`either_mismatch` **`7,170 → 7,095`（`-75`）**、`inc_mismatch` `6,263 → 6,226`（`-37`）、`exp_mismatch` **`2,728 → 2,600`（`-128`）**、`1億〜10億円未満` **`160 → 136`（`-24`, 大阪府 `51 → 45`）**、`1,000万〜1億円未満` `821 → 786`（`-35`）、`100万〜1,000万円未満` `1,440 → 1,403`（`-37`）、`10万〜100万円未満` `1,918 → 1,887`（`-31`）、`exp_bd==0 (te>0)` `1,206 → 1,171`（`-35`, 大阪府 `299 → 294`）へ改善。<br>3. **検証**: `testing/run_test_suite.py`（`scope=all`・Gate 1〜4・Python `5,988` ファイル・`26` モジュール `224` テスト、うち `test_summary_top10_fixes.py` `16/16`）および `build_pages_dist.py`（`9` ファイル `10.36 MiB`, 最大 `seijishikin_donors.js` `8.05 MiB < 25 MiB`）全合格。

### 【Drop 88】`[DP]` Step 4① `core_inter_org_reconciliation` 決定的 L2 修復・`CR-IR-04` 解消・Embedding 名寄せ Rank A 第1弾適用 (`121`件)・`共產党→共産党`＆前後記号ノイズ正規化（2026-12-14）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/cleansing/name.py`](file:///d:/dev/Giin/pipeline/cleansing/name.py), [`pipeline/org_matching.py`](file:///d:/dev/Giin/pipeline/org_matching.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py), [`pipeline/entity_resolution/review_workflow.py`](file:///d:/dev/Giin/pipeline/entity_resolution/review_workflow.py), [`scripts/repair_inter_org_and_roundtrip_l2.py`](file:///d:/dev/Giin/scripts/repair_inter_org_and_roundtrip_l2.py) (新規), [`scripts/strip_entity_edge_symbols_l2.py`](file:///d:/dev/Giin/scripts/strip_entity_edge_symbols_l2.py) (新規), [`testing/dp/test_inter_org_and_roundtrip_fixes.py`](file:///d:/dev/Giin/testing/dp/test_inter_org_and_roundtrip_fixes.py) (新規), [`testing/dp/test_cleansing.py`](file:///d:/dev/Giin/testing/dp/test_cleansing.py), `Drops.md`
- **到達成果・定量数値**: **再 OCR ゼロで団体間突合の 5 大決定的バグ・`CR-IR-04` 単一 PDF 誤判定を一括修復し、Embedding ER Rank A 人手指定分の昇格と `共產党→共産党`・前後 OCR 記号ノイズ除去を実施**:<br>1. **パーサ・名寄せ・クレンジング・ETL ガード (`forms.py`, `name.py`, `org_matching.py`, `base_db.py`, `core_etl.py`)**: `_same_entity_hint()` の異支部/異県統合遮断（文字重複 `>=0.60` / 構造ガード）、西暦 `202X/MM/DD` 先頭 `20` 金額誤読防止、`0{4,5}` 膨張修復、小計リーク（`小言十`/`この頁*`/`合合計`）除外、同上記号（`〃`/`同上`）前行継承、`別紙明細書` `is_other=1` 隔離、`連合金→連合会`・`總支部→総支部`・`共產党→共産党`（`_OLD_KANJI_TRANS` `產→産`/`藏→蔵` 含）および `<党名>本部↔<党名>`（`_HQ_ORG_TO_PARTY`）正規化、`strip_ocr_edge_symbols()`（前後孤立記号・罫線由来の末尾 `ノ`/`一` を除去しつつ対括弧・英字略称 `G.K.` 等・`!`・`タカノ` を保護）と `resolve_report_page_forms()` の合冊第2表紙＆黒塗り補足その7排除を実装。<br>2. **L2 修復 (`repair_inter_org_and_roundtrip_l2.py`, `724.04s` ＋ `strip_entity_edge_symbols_l2.py`)**: `phase_a`（黒塗り `13`・重複その7 `5`・合冊第2表紙 `19`・記載例注記 `7`・誤分類その13復旧 `4`・誤分類その7移行 `33`頁 `184`行）、`phase_b` 過結合復元 **`14,154` 件**、`phase_c` 西暦20誤読復元 **`20,306` 件**、`phase_d` 小計再分類 `55` / 外れ値 `149` 処置、`phase_e` 同上継承 **`10,580` 件**、`共產党→共産党` 一括置換（`entities: 35`, `form_05: 63`, `form_15: 4`, `form_16: 27`・残存 `0`）、さらに前後記号除去（`entities: 5,387`, 明細 `cleaned_name: 6,739`, `core_organizations` 非吸収ガード付完全一致統合 **`1,195` 件** / `1,196` エンティティ再割当）を実施。<br>3. **`CR-IR-04` 完了 (`roundtrip_audit_R7.csv`)**: 単一PDF内同額往復を **`119 → 90` 件**へ削減し、全 `90` 件を決定分類（`statutory_in_kind_donation=60`, `distinct_date_reciprocal_tx=19`, `loan_repayment_or_refund=6`, `statutory_in_kind_same_date=5`, **`needs_manual_check=0`**｜`Track [DP-InterOrg-Reconciliation]` 全 `CR-IR-01..04` 完了・アーカイブ済）。<br>4. **Embedding ER 抽出＆人手承認昇格 (`review_workflow.py`)**: `run_embedding_er.py extract`（`ov_GPU.0` + `"query: "` prefix + NTA索引、`81,033` 体、`712.83s`）で `96,666` 件抽出（**Rank A `7,573`**, Rank B `37,973`, Rank C `51,120`）。`apply_approved_merges()` を A 列の明示ターゲットID/名称指定＆複数社連結ノイズ安全ガード対応へ拡張し、[`er_rank_a_review.csv`](file:///d:/dev/Giin/data/private/er_rank_a_review.csv) の人手更新分から **安全統合 `121` 件**を適用（複数社連結・不一致 6 対象 / 10 件ガード除外、`unresolved_targets=0`）。Stage 4 再構築（`138.61s`, `public_db=291.02 MB`, `entities=232,827`, `redirects=6,586`, `pol_org_reconcile.total_merged=5,246`, `chained_clusters=0`）後、`core_inter_org_reconciliation` は `29,559` ペア（**`matched: 1,823 → 2,096 (+273)`**, `amount_mismatch=3,865`, `sender_only=12,969`, `receiver_only=10,629`, `counterparty_report_missing=7,476`｜旧 TOP13 `日本共產党中央委員会→北海道委員会` 2.02億円の未報告擬似ペアは解消）。<br>5. **検証**: `test_cleansing.py` **`10/10`**、`test_inter_org_and_roundtrip_fixes.py` **`7/7`**、`testing/run_test_suite.py`（Gate 1〜4・Python `5,988` ファイル・全 `26` モジュール `223` テスト）および `build_pages_dist.py`（9 ファイル `10.36 MiB < 25 MiB`）全合格。
- **補足**: 【一部適用済（Rank A 残余確認待ち）】

### 【Drop 87】`[DP]`/`[FM]` Step 1（10億円超 11 件＋偽巨大ノード・明細外れ値最終クリーンアップ）・Step 2（`Giin`/`FundMesh` `origin/main` 統合・Stage 4・全検証ゲート通過）・Step 3（本番一括反映）（2026-12-14）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`pipeline/org_matching.py`](file:///d:/dev/Giin/pipeline/org_matching.py), [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py), [`scripts/reparse_summary_from_raw.py`](file:///d:/dev/Giin/scripts/reparse_summary_from_raw.py), [`seijishikin_overrides/R7_verified.json`](file:///d:/dev/Giin/seijishikin_overrides/R7_verified.json), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), `Drops.md`
- **到達成果・定量数値**: **Step 1（L2 決定的パーサ・明細異常値サニタイズ＋原本 PDF 目視確定オーバーライド `61` 件）、Step 2（両リポジトリ `origin/main` 統合・全ゲート通過）、Step 3（`fundmesh.sibw.dev` & `giin.sibw.dev` 本番反映）を完了**:<br>1. **L2 決定的パーサ・サニタイズ拡張 (`forms.py`, `base_db.py`, `core_etl.py`)**: 党費 `金額` ルックバック補完、`(ア)` 欠落 `"附"` 認識、総括表 2 恒等式 `income_current_year` 回復、無区切 4〜7 桁カンマ（`42599,136` / `4954,379`）・4 桁中央重複（`37,6444,757`）対応、`reconcile_son13_with_summary2()` 偽巨大値合成防止、`202X/MM/DD` 先頭 `20` 分離、`sanitize_form02_impossible_amounts()` 全 14 支出細目列＋`donation_specified/mediated` 拡張、および `repair_and_sanitize_detail_outliers()`（日付枠連結分離・PARSEQ 3 桁重複縮小・2 重表記分離・空欄ノイズ除外）＋ `core_etl.py` ガードを実装。<br>2. **原本 PDF 目視確定オーバーライド (`R7_verified.json`, `61` 件)**: 自由民主党本部・公明党・立憲民主党・日本共産党中央委員会・日本維新の会・国民民主党・参政党（`3,085,436,733` 円訂正手書数値反映）・れいわ新選組・社会民主党・日本保守党・チームみらいの国政主要 11 党本部、残存 `>= 10億円` 11 件、および都道府県偽巨大ノードを 1 円一致検証済み確定値へ収束。<br>3. **定量成果 (`political_funds_public.db` 全 `13,899` 件)**: **10億円以上の乖離 `11 → 0` 件**（100億円以上 `1 → 0`, 10億〜100億円未満 `10 → 0`）、`exact_zero=6,729`（`48.4%`）・`either_mismatch=7,170`（`inc=6,263`, `exp=2,728`）・最大残差 **`139.1億円 → 5.33億円 (-96.2%)`**（`UID 3199`）、未検証 `>= 3億円` 偽巨大総括表 `0` 件、7 明細テーブル `>= 3億円` 破損行 `1,177 → 0` 件、`core_expense_sum` `1.04兆円 → 2,160億円` へ正常化（`core_income_sum=803億円`）。<br>4. **3-Way 統合＆全検証ゲート**: `Giin` (`feature/drop87-outlier-cleanup-and-sync`, Drop 80 統合済) で Stage 4（`reports=13,899`, `income_lines=430,175`, `expense_lines=343,516`）・`reconcile_inter_org_flows.py`（`29,415` ペア）・`testing/run_test_suite.py`（Gate 1〜4・Python `5,985` ファイル・25 テスト `215` 件）・`build_pages_dist.py`（9 ファイル `10.35 MiB < 25 MiB`）全合格。`FundMesh` (`feature/fm-drop81-87-breakdown-sync`, Drop 78 統合済・`party_colors.js` 参照 `0` 件) で `public`（`orgs=12,475`, `nodes=221,923`, `edges=285,092`, Compact D1 `78,213` writes）・`local` D1 シード（`605/605`）・Python `36/36`・Vitest `19/19`・`npm run build`・`verify_public_assets.py`（`140` ファイル・`131,824` 匿名確認）・Port `8012` 起動確認（HTTP `200`）を完了。<br>5. **Step 3 本番環境一括反映**: `Giin main`（`eba3cb6`）＆ `FundMesh main`（`690ba78`）Fast-Forward マージ・Push。`FundMesh` `npm run deploy`（Version ID `f7bd3519-5149-4749-8a02-8b5a75f6b981`, `147` 資産アップロード）後、`seed_d1.py --remote --reset` で **Compact D1 全 `216/216` バッチ（挿入 `78,213` 行・実測 D1 書込 `78,222 < 95,000` / 1 UTC日）** を完遂。本番 `https://fundmesh.sibw.dev/`（`/`, `/data/meta.json`, `/data/tiles_R7_index.json`, `/data/overview_R7.json`, `/api/meta`, `自由民主党本部`・`参政党`・`自由民主党兵庫県第三選挙区支部（関 芳弘）` の `breakdown` 11列・支出目的・個人匿名化、`/api/feedback` `403` 遮断）および `https://giin.sibw.dev/`（Pages `0d660a1b`, `seijishikin_summary.js` `1.66 MiB` SHA-256 一致・`seijishikin_donors.js` `8.04 MiB` LF正規化一致）の全本番疎通確認完了。

### 【Drop 86】`[DP]` 政治団体間 収支突合テーブル (`core_inter_org_reconciliation`)・自動トリアージ & 2行ヘッダ CSV 出力 (`CR-IR-01..03`)（2026-12-13）
- **主な変更対象**: [`pipeline/core_schema.py`](file:///d:/dev/Giin/pipeline/core_schema.py), [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py), [`scripts/reconcile_inter_org_flows.py`](file:///d:/dev/Giin/scripts/reconcile_inter_org_flows.py) (新規), [`testing/dp/test_inter_org_reconciliation.py`](file:///d:/dev/Giin/testing/dp/test_inter_org_reconciliation.py) (新規), `Drops.md`
- **到達成果・定量数値**: **送金側支出（`その15/16`）と受取側収入（`その5/7/11`）を `unique_entity_id` 単位で突合・多段階トリアージし、原本 PDF URL 付の 2 行ヘッダ検証用 CSV を構築**:<br>1. **`core_inter_org_reconciliation` & ETL 統合**: `core_schema.py` へテーブル・索引を新設し、`build_core()` 内の `build_inter_org_reconciliation()`（自己ループ除外・`entity_clusters` 経由名寄せ・`core_reports` `pdf_url`/`parse_status` 付与）で自動構築。`match_status`（`matched`, `amount_mismatch`, `sender_only`, `receiver_only`）および `triage_category`（`matched`, `below_50k_threshold` [5万円以下], `counterparty_report_missing`, `both_parsed_omission_or_ocr_suspect`, `both_parsed_amount_mismatch`）を決定的に付与。<br>2. **R7 全量実測結果 & 検証**: Stage 4 再構築にて **`29,430` 団体間ペア**を突合（`matched=1,800`、`amount_mismatch=2,587`、`sender_only=12,829`、`receiver_only=12,214`｜トリアージ：`below_50k_threshold=9,782`、`counterparty_report_missing=8,087`、`both_parsed_omission_or_ocr_suspect=7,174`、`both_parsed_amount_mismatch=2,587`）。`reconcile_inter_org_flows.py` で `AGENTS.md` §5 準拠 2 行ヘッダ UTF-8 BOM CSV（`inter_org_reconciliation_R7.csv`）を出力し、単体テスト `test_inter_org_reconciliation.py` + `test_core_ssot.py` **`6/6`** 合格（`1.341s`）。

### 【完了済 CR（Drop未採番）】CR-US-01: 自治体公開 PDF リンク切れ検知・差し替え URL 再同期基盤 & 埼玉県 9 件適用（2026-12-13）
- **主な変更対象**: [`scripts/sync_pdf_source_urls.py`](file:///d:/dev/Giin/scripts/sync_pdf_source_urls.py), [`testing/dp/test_sync_pdf_source_urls.py`](file:///d:/dev/Giin/testing/dp/test_sync_pdf_source_urls.py)
- **到達成果・定量数値**: `data/r7_pages.csv` の再クロール＋`HostRateLimiter` 準拠の `HEAD`/Range `GET` 検証により、旧 URL 破損（`404 Not Found`）かつ新 URL `200 OK (PDF)` の差し替えのみ単一トランザクションで `base.db` / `political_funds_public.db` / `2025_download_list.csv` / `seijishikin_summary.js` へ反映し、2行ヘッダ＋`NULL` 明示監査 CSV を出力する基盤を整備。`sync_pdf_source_urls.py --pref 埼玉県`（`343` 報告書照合）で **リンク切れ差し替え `9` 件**（例: `自由民主党埼玉県第七選挙区支部` `report_uid=1735` 旧 `07_003820.pdf` → 新 `jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf` `200 OK`）を検知・更新し、同名別 URL が並存する `1` 件（`竜の会`, `report_uid=12146`, 旧 URL `200 OK`）を安全ガードで非破壊保護。
- **補足**: 旧 `2. 各Trackの詳細`（`Track: DP-Source-URL-And-Correction-Sync`）から完了済セクションとして移動。なお `report_uid=1735` の収入明細内 `自由民主党本部民主` 誤読の差分再 OCR / 補正は `CR-US-03` へ継続。

### 【Drop 85】`[DP]`/`[FM]` 改良版 Cycle 3（Step A `10億円超`・党本部修正＋Step B 比率膨張解消＋Step C `form_13` 欠損 `149` 件ピンポイント復旧）（2026-12-13）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/recover_missing_form13.py`](file:///d:/dev/Giin/scripts/recover_missing_form13.py) (新規), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), [`testing/dp/test_recover_missing_form13.py`](file:///d:/dev/Giin/testing/dp/test_recover_missing_form13.py) (新規), `Drops.md`
- **到達成果・定量数値**: **「10億円以上＋倍率膨張（`>=10x`）」の L2 決定的横展開（再 OCR ゼロ）と、欠損 `その13` 限定のピンポイント復旧（`149` 件）により、`exact_zero=6,677` (`48.0%`)・`either_mismatch=7,222` へ到達**:<br>1. **Step A+B 決定的横展開 (`pipeline/forms.py`, `base_db.py`)**: 分割 `1+2` 桁結合時の `seen_yen_box=True` 誤停止バグ修正＆6桁 `千 円 4 5 0 6 8 5` 分割（`UID 9691` 自由民主党本部 `total_income: 42,380 → 42,380,450,685`、`donation_total: 3,053,620 → 3,053,620,225`）、`政治寸体`/`法人その他の寸体`/`支総額`/`小記` 等ラベル揺れ吸収、員数併記（`円 N 人`）切断、`376,376,00` 等 3 連 PARSEQ 重複解消、`1,00`/`10.00`/`10\|10`/`11.5`/`111` 空枠ノイズ除去、`---`/`)))` 除外を実装。`base_db.py` ではセル単位マッチング型 `_extract_split_amount_date_from_raw()` 拡張・比率外れ値（`> income_current_year`）`form_03..06` 再パース＆置換を追加。L2 再パースで **`305` 件更新**（`bd >= 10x ic`: `1,107 → 1,030`→公開DB `1,011`、`UID 6261`: `110.2億円 → 5,921円`、`UID 921`: `10.1億円 → 840,900円`、`UID 1802`: `14.4億円 → 9.01億円`）。<br>2. **Step C `form_13` 欠損ピンポイント復旧 (`recover_missing_form13.py`)**: `〔収入(N)〕` 分割PDF除外・`form_no IN (14,15)` 境界直前優先・テキストPDF全頁検査＋OpenVINO NPU ヘッダ限定プローブ＋非退行 `SAVEPOINT` & 50 件分割コミットを実装。テキスト層 `44` 件（`UID 9410` 一般財団法人国民政治協会 `28.28億円 → 差額 0円` 含む）＋ 支出 100 万円以上スキャン PDF `105/333` 件の計 **`149` 件**を復旧（`form_13`: `10,774 → 10,923`）。<br>3. **最終品質・検証**: Stage 4（`162.75s`）後 [`political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db)（`13,899` 件）は **`exact_zero=6,677`, `inc_mismatch=6,314`, `exp_mismatch=2,728`, `either_mismatch=7,222`, `ge_1B=11`, `bd_ge_10x_ic=1,011`**（`UID 9410` `diff=0`）。`py_compile`・DP 単体 **`87/87`**（`13.030s`）・`FundMesh` ローカル同期（`nodes=221,656, edges=284,859`, D1 `605/605`）・Vitest **`19/19`**・`test_export_from_giin.py` **`35/35`**・`npm run build`・`start.bat --restart --no-browser` 全合格。

### 【Drop 84】`[DP]`/`[FM]` 総括表最大乖離 TOP 10 解消 Cycle 2（大阪4列コード・PARSEQ 4連重複・連結明細・熊本様式年月分離・`form_03..06` 復旧）（2026-12-13）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/reparse_summary_from_raw.py`](file:///d:/dev/Giin/scripts/reparse_summary_from_raw.py), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py), `Drops.md`
- **到達成果・定量数値**: **再 OCR ゼロ（L2 `raw_text` 非退行再パース 2 パス＋Stage 4 再構築）で Cycle 2 最大乖離 `739.9 億円 → 139.1 億円 (-81.2%)` を達成し、Cycle 2 当初 TOP 10 全件を `98.6%〜100%` 縮小（3件が完全一致 `0` 円化）**:<br>1. **決定的パーサ横展開修正 (`pipeline/forms.py`)**: `osaka4` 4列コードレイアウト自動除去、PARSEQ 4群 3桁重複（`12,688,688,709 → 12,688,709` 等）の単一セル統合回復、`_split_jammed_or_noisy_two_numbers()`・数式/空枠ノイズ（`.00`, `,00`, `1+2-3`, `1,000`, `0000` 末尾枠）・二重取消線セパレータ除外、4ボックス末尾ノイズ候補 `trim_r4`（`4｜626｜269｜1191`）、`_SON13_KEY_MAP` `"合言"` 別名、`form_03/06` 日付列誤認スキップ＆`その13` `この頁` フッタ除外を追加。<br>2. **L2 明細復旧・様式年月分離・異常値遮断 (`pipeline/base_db.py`, `scripts/reparse_summary_from_raw.py`)**: `repair_income_detail_forms_from_raw()` を新設し `form_03..06` のヘッダ混入削除・`合計`/`小計` 再分類・NULL 金額復旧および `form_05` 分割枠金額+日付分離（熊本県等の `3｜0｜0｜0｜0｜0｜7｜6｜17 → 300,000` 等）を実装。`validate_income_breakdown_consistency()` による `>=10億円` 汚損カテゴリの明細計上書き、Pattern C 接頭桁除去、`sanitize_form02_impossible_amounts()` の `form_13.expense_grand_total` 拡張、`reparse_summary_from_raw.py` の `BEGIN IMMEDIATE` 化・`OperationalError` 再送出を実施。<br>3. **定量成果 & 検証**: Pass 1（`updated=1,219`, `either_mismatch: 7,470 → 7,203`）＋ Drop 83 後 Pass 2（`updated=261`, `either_mismatch: 7,394 → 7,312` in `base.db`）＋ Stage 4 再構築（`reports=13,899`, `entities=233,702`, `income_lines=429,661`, `expense_lines=344,423`）により、Cycle 2 当初 TOP 10（`2277`, `6706`, `7536`, `1606`, `3827`, `432`, `9532`, `8942`, `12434`, `5283`）は **`6706`/`7536`/`5283` が `0` 円、`2277`/`3827`/`432`/`12434` が数千〜216万円、`1606` `3,616万円`、`9532` `8,594万円`、`8942` `2.12億円`**へ縮小（Pass 2 対象 `1647`/`11812` も `0` 円、熊本 `8163`/`8184`/`8225` も 99.6%〜99.99% 縮小）。[`political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db) 全体は `inc_mismatch=6,340`、`exp_mismatch=2,869`、`either_mismatch=7,328`、次期最大残差 `13,912,975,280` 円。`py_compile`・DP 単体テスト **`83/83`**（`58.173s`）・FundMesh ローカル同期/D1 シード（`605/605`、`nodes=221,500`, `edges=284,688`）・Vitest **`19/19`**・`test_export_from_giin.py` **`35/35`**・`npm run build`・`start.bat --restart --no-browser` 全合格。

### 【Drop 83】`[DP]`/`[FM]` `base.db` 同一 `(report_uid, file_hash)` 重複 PDF 424 件クリーンアップ・再発防止ガード & 同額往復エッジ監査（2026-12-13）
- **主な変更対象**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/deduplicate_base_pdf_files.py`](file:///d:/dev/Giin/scripts/deduplicate_base_pdf_files.py) (新規), [`testing/dp/test_pdf_dedup.py`](file:///d:/dev/Giin/testing/dp/test_pdf_dedup.py) (新規), `Drops.md`
- **到達成果・定量数値**: **同一 SHA-256 PDF の別パス二重登録による同額往復エッジ（`1,183` 件）を解消し、物理制約と同期再利用ガードを導入**:<br>1. **事象・原因調査**: `ヴォストーク合同会社`（法人番号 `8011003012486`）が `日本誠真会`（`report_uid=11741`）に対し同額（`51,041,843円` / 10件）の収入・支出往復になっていた事象を調査し、同一 `file_hash` の PDF が旧パス（`file_id=12041`, 旧 `form_07` 誤抽出）と新パス（`file_id=13947`, `form_15` 正抽出）で二重登録されていたことを特定。`base.db` 全体で **`424` 報告書**に同種重複（`form_07 × form_15`: `63` 報告書 / `840` 頁、`form_07 × form_14`: `38` 報告書 / `184` 頁）を検知。<br>2. **クリーンアップ & 再発防止ガード**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) に `deduplicate_pdf_files()`（`(done_pages, file_id)` 最大を残し `ON DELETE CASCADE` で旧頁/旧22様式行を削除・URL 継承・50件分割コミット）、部分ユニーク索引 `idx_pdf_files_report_hash_unique`（`init_base_db_schema()` にも組込）、および `sync_batch_db_to_base_db()` の `(report_uid, file_hash)` 既存 `file_id` 再利用ガードを実装。<br>3. **適用・検証結果**: `test_pdf_dedup.py` + `test_base_db.py` **`24/24` 合格**（`0.666s`）。本番 `base.db` へ適用し `424` 件を削除（重複 `0` 件化・`11741` は `form_07=0` / `form_15=10`）、`run_phase1_refresh.py --production --stage4-only`（`210.98s`）で [`political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db)（`290.48 MB`, `income_lines=429,314`, `expense_lines=344,417`、`ヴォストーク合同会社` `income=0 / expense=10`）を再構築。`FundMesh` ローカル反映（`nodes=221,386 / edges=284,564`＝`-3,997` ノード / `-9,200` エッジ、D1 `603/603` バッチ）とブラウザ検証（`本年の収入: 51,041,843円`・`本年の支出: 0円`・エラー `0` 件）を完了。残余非重複往復 `112` 件（公開 DB `119` 件）は現物寄附 `53`・借入返済 `6`・様式誤判定疑い/実取引 `53` に分類（`CR-IR-04` へ記録）。

### 【Drop 82】`[DP]`/`[FM]` 総括表（本年収入/支出 vs 内訳計）最大乖離 TOP10 原因調査 & 決定的パーサ/検算横展開修正（2026-12-13）
- **主な変更対象**: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py), [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py), [`scripts/reparse_summary_from_raw.py`](file:///d:/dev/Giin/scripts/reparse_summary_from_raw.py) (新規), [`testing/dp/test_summary_top10_fixes.py`](file:///d:/dev/Giin/testing/dp/test_summary_top10_fixes.py) (新規), `Drops.md`
- **到達成果・定量数値**: **再 OCR ゼロ（L2 `raw_text` 非退行再パース 2 周＋Stage 4 再構築）で R7 全 13,899 団体の 1,000億円超外れ値を 0 件化し、`either_mismatch` を `9,268 → 7,474 (-1,794)` へ削減**:<br>1. **決定的パーサ・検算横展開修正 (`pipeline/forms.py`)**: 同一セル内複数数値連結（ピリオド/スペース/ハイフン区切り・重複数値・`5 1 2 8 11210055` 等）防止と `_split_multi_number_cell_candidates()` 拡充、東京 `その2都` 2 列右分割マーカー（`支出額`, `(1)費`, `(2)水費`, `(4)所費`）追加、神奈川（`01..25`）＆千葉（`0\|[1-9]\|0`）ページ単位行コード列自動除去、党費 `員数` の `dues_amount` 誤割当防止＆単立 `金額` 補完、`その13` 合体 `小計` 行および `reconcile_son13_with_summary2()` による `> 支出総額` 不可能小計の自動回復、`5箱枠線1`/`100`/`196..199` 空枠ノイズ・`1,00` 末尾枠ノイズ除去を実装。<br>2. **L2 異常値流入防止 & サニタイズ強化 (`pipeline/base_db.py`)**: `validate_income_breakdown_consistency()` に `>=100B` や `income_current_year < 1B` 時の `>=1B` 汚損明細計コピー禁止ガードを追加し、`sanitize_form02_impossible_amounts()` を全内訳列・`core5`・`form_13_expense_summary`（`form_02_summary` 欠損報告含む）へ拡張。<br>3. **L2 非退行 `raw_text` 再パース (`scripts/reparse_summary_from_raw.py`)**: `SAVEPOINT` による厳格改善判定（`new_score < old_score` 等）＆ 50 件分割コミットで Pass 1（`3,838` 件更新）・Pass 2（`150` 件更新）・`f2` 欠損補完（`26` 件更新）を実施。当初 TOP 10（5,133億〜9,682億円乖離）を `0` 円 3 件（`6526`, `13597`, `8636`）・99.9%+ 縮小（最大 `3.22億円` へ低減）させ、公開 DB（`13,899` 件）全体で `inc_mismatch`: `8,525 → 6,706 (-1,819)`、`exp_mismatch`: `3,272 → 2,692 (-580)`、`either_mismatch`: `9,268 → 7,474 (-1,794)`、最大残差 `73,990,008,594` 円（`-92.4%`）・1,000億円超 `0` 件を達成。DP 単体テスト `72/72` 合格（`1.590s`）、FundMesh ローカル同期・D1 シード・ビルド・再起動・全テスト検証完了。

### 【Drop 81】政治団体ポップアップの収支カテゴリ内訳・主体別合算・支出目的表示（2026-12-13）
- **主な変更対象**: `pipeline/core_schema.py`, `pipeline/core_etl.py`, `testing/dp/test_core_ssot.py`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/worker/index.ts`, `FundMesh/src/types/graph.ts`, `FundMesh/src/lib/api.ts`, `FundMesh/src/App.tsx`, `FundMesh/src/components/DetailPopup.tsx`, `FundMesh/src/lib/__tests__/staticSnapshot.test.ts`, `Drops.md`
- **到達成果・定量数値（要約）**: **収支内訳 11 列の SSoT 連携・`（支出の目的）` 匿名化保護付与・ポップアップ表示順刷新を実装（Drop 87 Step 3 で本番反映完了）**:<br>1. **`[DP]` `core_reports` / 公開 DB スキーマ拡張（OCR/L1/L2 再実行ゼロ）**: [`pipeline/core_schema.py`](file:///d:/dev/Giin/pipeline/core_schema.py)・[`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py) で `core_reports`・`v_public_reports`・`reports` へ収入 9 列（`dues_amount`, `donation_*`, `business_income_total`, `loan_income_total`, `grant_income_total`, `other_income_total`）＋支出 2 列（`ordinary_expense_total`, `political_expense_total`）と非破壊 `ALTER TABLE` マイグレーション `ensure_core_reports_columns()` を実装。Stage 4 再構築にて `reports=13,899`（`report_uid=586` 自由民主党兵庫県第三選挙区支部: 収入内訳計 `84,983,338` 円・支出内訳計 `52,046,371` 円）を [`political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db)（`314.09 MiB`）へ反映。<br>2. **`[FM]` バンドル第 6 要素化 & 支出目的の個人情報サニタイズ**: [`FundMesh/scripts/export_from_giin.py`](file:///d:/dev/FundMesh/scripts/export_from_giin.py) で `organization` ノードの `node_bundles.bundle_json` 第 6 要素へ 11 内訳数値を格納し、`expense_lines.purpose` をノイズ除外・個人宛て公開時個人名除去（`_clean_expense_purpose`）付きで `経常経費/事務所費（代表目的 ほかN件）` 形式へ付与（`local`: `nodes=225,393`, `edges=293,775`, `node_bundles=33,131`）。<br>3. **`[FM]` Worker・主体別合算・ポップアップ刷新**: [`FundMesh/worker/index.ts`](file:///d:/dev/FundMesh/worker/index.ts) で `breakdown` を展開し、[`FundMesh/src/lib/api.ts`](file:///d:/dev/FundMesh/src/lib/api.ts) に `aggregateCounterpartyFlows()`（主体別 1 行合算＋収入種別統合・支出 `ほかN件` 再計算）と 11 列対応 `checkOrganizationBalance()` を実装。[`FundMesh/src/components/DetailPopup.tsx`](file:///d:/dev/FundMesh/src/components/DetailPopup.tsx) で見出し（`収入（IN）: 本年の収入`／`支出（OUT）: 本年の支出`）、表示順（`収入内訳 → 主な収入元 → 支出内訳 → 主な支出先`）を更新し、旧 `その他収支（総括表との差額）` 枠を廃止。
- **背景・課題**: 詳細ポップアップで収入・支出の大項目内訳（党費・会費、寄附3区分、事業収入、借入金、交付金、その他の収入、経常経費、政治活動費）が確認できず、また同一の相手先に対する明細が費目・取引種別ごとに複数行に分かれ、支出先に対する「（支出の目的）」も表示されていなかった。
- **変更内容**:
  - **SSoT `core_reports` / `reports` 11 列追加 (`core_schema.py` / `core_etl.py`)**: 既存の `base.db`（`form_02_summary` / `v_base_report_summary` / `seijishikin_overrides`）から 11 列を取り込み、`ensure_core_reports_columns()` による非破壊 `ALTER TABLE` マイグレーションと `v_public_reports` / `PUBLIC_DB_DDL` 出力を実装（L0〜L2 再実行ゼロ）。
  - **Compact D1 バンドル拡張 & 支出目的サニタイズ (`export_from_giin.py`)**: `organization` ノードのみ `node_bundles.bundle_json` の第 6 要素へ 11 要素配列を追加し、空間タイルや `entity_search` の容量を増加させずに内訳を配信。`expense_lines.purpose` は金額最大行からノイズ記号（`!!` / `〃` 等）を除外して抽出し、公開モード（`anonymize_individuals=True`）の個人宛て支出では目的文字列内の個人名表記を自動除去するガードを実装。
  - **主体別 1 行合算 & UI 刷新 (`worker/index.ts` / `api.ts` / `DetailPopup.tsx`)**: 政治団体ノードのみ見出しを `収入（IN）: 本年の収入`／`支出（OUT）: 本年の支出` とし、`収入内訳`（8 項目＋`>0` 時のみ `政党匿名寄附`）→`主な収入元`（主体別合算・`寄附・政治資金パーティー対価` 等連結）→`支出内訳`（`経常経費`・`政治活動費`）→`主な支出先`（主体別合算・`経常経費/事務所費（支出の目的）` 等表示）の順へ刷新し、旧 `その他収支（総括表との差額）` 枠を廃止。
- **検証実績**:
  - `[DP]` `test_core_ssot.py` ＋ `test_abr_and_nta_api.py` **`10/10 OK`**（`16.319s`）、Stage 4 再構築完了（`report_uid=586`: 収入内訳計 `84,983,338` 円＝本年の収入、支出内訳計 `52,046,371` 円＝本年の支出）。
  - `[FM]` `test_export_from_giin.py` **`34/34 OK`**、Vitest **`19/19 OK`**、`tsc -b && vite build` **`OK`**。ローカル D1（`619` バッチ、`31.2s`）およびローカルサーバー（`http://localhost:8012/`）へ反映済み（Drop 87 Step 3 にて本番リモート D1 反映完了）。

### 【Drop 80】`[DP]`/`[GI]` 国会議員マスタ（`data.js` / `member_name_db.json`）の基本DB (`base.db`) SSoT 移管 & 片方向エクスポート化 (`Track [Repo-Three-Way-Split]`)（2026-12-13）
- **主な変更対象**: `pipeline/diet_members_db.py` (新規), `giin/member_name_db.py`, `pipeline/domain.py`, `pipeline/base_db.py`, `pipeline/core_schema.py`, `pipeline/core_etl.py`, `pipeline/exporters.py`, `scripts/run_phase1_refresh.py`, `scraper.py`, `testing/dp/test_core_ssot.py`, `testing/dp/test_abr_and_nta_api.py`, `docs/ssot_architecture_and_er.md`, `docs/base_db_table_definitions.md`, `AGENTS.md`・`Drops.md`
- **到達成果・定量数値**: **衆議院・参議院・Wikipedia/Wikidata 由来の国会議員属性と通称エイリアスを `base.db` に格納し、`data.js` / `member_name_db.json` を `base.db` からの片方向エクスポートへ統一**:<br>1. **`base.db` 国会議員原票層新設 (`pipeline/diet_members_db.py`)**: `base_diet_members`・`base_diet_member_aliases`・`base_diet_meta` を追加（`init_base_db_schema` / `init_core_schema` 自動初期化）。既存 `data.js`（`712` 名）および `member_name_db.json`（`24` 名分 `50` 件の通称エイリアス）を移行し、[`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py) に `export_data_js()`・`export_member_name_db_json()`（`--data-js` / `--member-name-db`）を新設。往復エクスポート比較にて `712` 名全属性・`3,895` `lookup_index` キーの一致を確認。<br>2. **スクレイパー・ETL・Stage 4 の `base.db` 直接連携**: [`scraper.py`](file:///d:/dev/Giin/scraper.py) が全件・`-i`・`--wiki-enrich`・`--enrich-gender` の結果を `base.db` へ格納後に自動エクスポートするよう改修。[`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py)（`build_core` 既定）および [`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py) Stage 0/4 は `base.db` 内部テーブルを直接参照し、`[DP]` から `[GI]` ファイルへの逆依存を解消。

### 【Drop 79】大量 PDF OCR・DB 登録の 50 件分割コミット化（2026-12-13）
- **主な変更対象**: `pipeline/base_db.py`, `pipeline/db.py`, `run_batch.py`, `testing/dp/test_base_db.py`, `testing/dp/test_pipeline_batch.py`, `Drops.md`
- **到達成果・定量数値（要約）**: **`sync_batch_db_to_base_db()` の末尾一括コミットを廃止し、既定 `50` 件単位の分割コミット・途中クラッシュ時ロールバック保全へ改修**:<br>1. **`base.db` 同期分割コミット (`pipeline/base_db.py`)**: `sync_batch_db_to_base_db()` に `commit_batch_size: int = 50`（`>= 1` 検証付）を追加し、エンティティ複製直後・`base_reports`/`pdf_files` 登録ループ（50件ごと＋端数）・`grouped_files` 報告書同期ループ（50件ごと＋端数）で `t_conn.commit()` を実行して `stats["commits"]` を集計。例外時は `t_conn.rollback()` により未確定バッチのみ破棄し、既コミット済みバッチを保持。<br>2. **PDF スキャン登録 50 件統一 (`pipeline/db.py`)**: `register_pdf_files()` の固定 `chunk_size = 200` を引数 `chunk_size: int = 50`（`>= 1` 検証付）へ変更。<br>3. **CLI/バッチ連携 & 回帰テスト**: `run_batch()` に `commit_batch_size: int = 50` および `--commit-batch-size` CLI 引数を追加。分割コミット回数・途中クラッシュ時部分ロールバック・境界値検証テストを追加。
- **背景・課題**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) の `sync_batch_db_to_base_db()` は全報告書の同期完了後に末尾で 1 回のみ `t_conn.commit()` を実行していたため、大量 PDF の処理中に中断・異常終了した場合に全件がロールバックされ長時間処理の進捗が失われる課題があった。また [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py) の `register_pdf_files()` は `chunk_size = 200` 固定であった。
- **変更内容**:
  - [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py): `sync_batch_db_to_base_db(..., commit_batch_size: int = 50)` を導入し、`commit_batch_size < 1` に対する `ValueError` ガード、`stats["commits"]` カウント、`_copy_entities_to_base()` 後・`pdf_rows` 登録ループ（`commit_batch_size` 件ごと）・`grouped_files` 報告書同期ループ（`commit_batch_size` 件ごと）の分割コミット、および例外時 `t_conn.rollback()` を実装。
  - [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py): `register_pdf_files(..., chunk_size: int = 50)` へ変更し、`200` 件固定を `50` 件単位の分割コミットへ統一。
  - [`run_batch.py`](file:///d:/dev/Giin/run_batch.py): `run_batch(..., commit_batch_size: int = 50)` および `--commit-batch-size` CLI オプションを追加し、`register_pdf_files()`・`sync_batch_db_to_base_db()` へ伝播。
  - [`testing/dp/test_base_db.py`](file:///d:/dev/Giin/testing/dp/test_base_db.py)・[`testing/dp/test_pipeline_batch.py`](file:///d:/dev/Giin/testing/dp/test_pipeline_batch.py): 分割コミット回数検証、4件目クラッシュ時の既コミット済み2件保持・未コミットバッチロールバック検証、`<= 0` バリデーション検証を追加。

### 【Drop 78】`[DP]`/`[FM]` 政党カラー (`party_colors`) の Data Platform SSoT 移管 & FundMesh 側の `Giin/party_colors.js` 依存廃止 (`Track [Repo-Three-Way-Split]`)（2026-12-13）
- **主な変更対象**: `pipeline/cleansing/dictionaries/party_colors.json` (新規), `pipeline/domain.py`, `pipeline/exporters.py`, `scripts/run_phase1_refresh.py`, `testing/dp/test_abr_and_nta_api.py`, `testing/dp/test_core_ssot.py`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/bench_static_no_db.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/AGENTS.md`, `docs/ssot_architecture_and_er.md`, `docs/base_db_table_definitions.md`, `Drops.md`
- **到達成果・定量数値**: **政党カラーパレットの管理責務を Data Platform (`[DP]`) に集約し、`FundMesh` から `Giin/party_colors.js` への参照を撤去**:<br>1. **`[DP]` 側 SSoT 化と `[GI]` 配信出力 (`refactor/dp-party-colors-ssot`)**: [`pipeline/cleansing/dictionaries/party_colors.json`](file:///d:/dev/Giin/pipeline/cleansing/dictionaries/party_colors.json)（`29` キー）を新設し、[`pipeline/domain.py`](file:///d:/dev/Giin/pipeline/domain.py) `load_party_colors()` の既定参照先を同 JSON へ変更。[`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py) に `export_party_colors_js()`（および `--party-colors-js` CLI）を追加し、[`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py) Stage 4 へ統合して `[GI]` 向け [`party_colors.js`](file:///d:/dev/Giin/party_colors.js) を自動生成する経路を構築。<br>2. **`[FM]` 側 1 ファイル参照化 (`refactor/fm-party-colors-from-public-db`, `d09411c`)**: [`FundMesh/scripts/export_from_giin.py`](file:///d:/dev/FundMesh/scripts/export_from_giin.py) から `DEFAULT_GIIN_PALETTE_JS`・`load_giin_party_colors()`・モジュール定数 `PARTY_COLORS`・`--palette` 引数・`resolve_giin_paths()` の `palette` 返却を撤去し、`resolve_public_db_path()`＋`load_party_colors_from_db(conn)` により公開 SQLite DB `parties` テーブル（`party_name` / `official_name` / `color_hex`、空/欠落時は Fail-Fast）から取得するよう統一。[`FundMesh/AGENTS.md`](file:///d:/dev/FundMesh/AGENTS.md) §2 の連携契約を `data/political_funds_public.db` **1 ファイル限定参照**へ改定。<br>3. **両リポジトリ品質検証**: `FundMesh` Python 単体 `31/31`（skipped `0`）・Vitest `15/15`・`npm run build` 合格および `scripts/*.py` 内 `party_colors.js` 参照 `0` 件を確認後、`origin/refactor/fm-party-colors-from-public-db` (`d09411c`) へプッシュ。
- **補足**: 完了済 CR 記録: `CR-RS-01` 更新（政党カラー SSoT 移管により `[DP]`→`[FM]` の参照契約を `data/political_funds_public.db` 1ファイル限定へ統合）。

### 【Drop 77】`[DP]`/`[GI]` Giin 直接 PDF 参照フロー廃止 & 基本DB (`base.db`) からの `seijishikin_summary.js` 生成一本化 (`Track [Repo-Three-Way-Split]`)（2026-12-13）
- **主な変更対象**: `pipeline/exporters.py`, `pipeline/domain.py`, `scripts/run_phase1_refresh.py`, `seijishikin_overrides/SS20261127.json`, `seijishikin_summary.js`, `index.html`・`app.js`, `testing/giin/test_member_name_db.py` (改編), `testing/giin/test_render_runtime.js`, `testing/dp/test_core_ssot.py`, `testing/run_test_suite.py`, `docs/ssot_architecture_and_er.md`, `docs/base_db_table_definitions.md`, `AGENTS.md`・`README.md`・`Drops.md`
- **到達成果・定量数値**: **Giin が収支報告書 PDF を直接取得・OCR する旧第1世代フローを廃止し、`base.db`（`v_public_*`）を単一正本とするエクスポートへ統一（`refactor/giin-summary-from-base-db`）**:<br>1. **`[DP]` `export_summary_js()` 実装と精度保全**: [`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py) に `export_summary_js()` および単体 CLI を新設し、[`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py) Stage 4 へ統合。対象範囲を総務省＋47都道府県（政党本部 `org_category='政党'` / `is_headquarters=1` は除外）、収載年度を `base.db` 正本（現在 `R7`＝`令和7年`）へ統一し、廃止前の `seijishikin_member_map.json` の検算確定値 **`72` 件**を `SS20261127.json`（計 `208` 件）・`core_reports` へ引き継ぎ後、[`seijishikin_summary.js`](file:///d:/dev/Giin/seijishikin_summary.js)（`1.669 MiB`・**`608` 議員 / `1,652` 団体**・非 HTTP `source_url` 混入 `0` 件・政党本部 `0` 件）を出力。<br>2. **`[GI]` 直接 PDF/OCR モジュール・中間データの削除**: `update_seijishikin_year.py`、`giin/soumu_crawler.py`、`giin/member_mapper.py`、`giin/finance_summary.py`、`data/giin/seijishikin_member_map.{json,csv}`、`docs/seijishikin-annual-update.md` の計 **`7` ファイル**を削除。[`giin/`](file:///d:/dev/Giin/giin) 配下の PDF/OCR 依存を `0` 化。<br>3. **UI 注記・テスト・設計図更新**: [`index.html`](file:///d:/dev/Giin/index.html)・[`app.js`](file:///d:/dev/Giin/app.js) の出典注記を総務省＋都道府県選管公表準拠へ更新。[`testing/giin/test_member_name_db.py`](file:///d:/dev/Giin/testing/giin/test_member_name_db.py)・[`test_render_runtime.js`](file:///d:/dev/Giin/testing/giin/test_render_runtime.js)・[`test_core_ssot.py`](file:///d:/dev/Giin/testing/dp/test_core_ssot.py) および [`docs/ssot_architecture_and_er.md`](file:///d:/dev/Giin/docs/ssot_architecture_and_er.md)（§1 構成図・§2 データフロー図）を更新し、Gate 1〜4 全合格を確認。

### 【Drop 76】`[DP]`/`[GI]` 3リポジトリ責務分離に向けたフォルダ整理・共通基盤リファクタリング・テスト再編・SSoT ER/データフロー設計更新 (`Track [Repo-Three-Way-Split]`)（2026-12-13）
- **主な変更対象**: `giin/` (新設), `pipeline/io_utils.py` (新設), `pipeline/domain.py` (新設), `pipeline/org_matching.py` (新設), `pipeline/ingest/` (新設), `pipeline/cleansing/dictionaries/`, `data/giin/`・`data/r7_pages.csv`, `testing/giin/`・`testing/dp/`, `testing/run_test_suite.py`, `docs/ssot_architecture_and_er.md` (新設), `docs/base_db_table_definitions.md`, `docs/seijishikin-annual-update.md`, `README.md`・`AGENTS.md`・`Drops.md`
- **到達成果・定量数値**: **将来の 3 リポジトリ分離（`PoliticalFundsData` / `Giin` / `FundMesh`）を見据え、インリポジトリの物理分離・重複排除・不要資材整理・設計図刷新を実施（`refactor/repo-three-way-split-prep`）**:<br>1. **パッケージ・データ物理分離 (`[GI]` vs `[DP]`)**: `[GI]` モジュール（`parsers`, `storage`, `wiki_client`, `soumu_crawler`, `member_mapper`, `finance_summary`, `member_name_db`）を [`giin/`](file:///d:/dev/Giin/giin) へ、辞書/マッピング出力を `data/giin/` へ移設。`build_r7_download_list.py` / `download_r7_reports.py` を `pipeline/ingest/`、`R7_Pages.csv` を `data/r7_pages.csv`、`donor_*.json` を `pipeline/cleansing/dictionaries/` へ整理（`scraper.py` / `update_seijishikin_year.py` / `run_batch.py` のルート CLI 契約・`FundMesh GIIN_DIR` 契約・Cloudflare Pages 公開構造は維持）。<br>2. **不要資材・旧世代ロジックの削除**: 第1世代 WinRT/`political_funds_private.db` 参照スクリプト 8 本、完了済一回限り移行・NPU PoC 4 本、旧 1 行ヘッダ `data/csv/*.csv` 18 本、旧設計書 1 本の計 **`31` 追跡ファイル**＋重複/旧世代テスト **`9` ファイル**の計 **`40` 追跡ファイル**を削除。加えて `data/private/` 内の不要となった `political_funds_private.db`（`485.56 MiB`）・`.corrupt.bak`（`101.45 MiB`）・旧 CSV/検証 DB 計 **`655.61 MiB`** を削除。`run_batch.py` / `scripts/run_phase1_refresh.py` / `pipeline/donor_normalizer.py` から旧 `private.db` 引数・未使用関数を削除。<br>3. **共通基盤モジュールの統合**: [`pipeline/io_utils.py`](file:///d:/dev/Giin/pipeline/io_utils.py)（UTC ISO 時刻・Windows リトライ付原子的置換・2行ヘッダ＋`NULL`明示 CSV 出力）、[`pipeline/domain.py`](file:///d:/dev/Giin/pipeline/domain.py)（ドメイン定数・PDF/日付/職業正規化）、[`pipeline/org_matching.py`](file:///d:/dev/Giin/pipeline/org_matching.py)（区分優先判定・総務省 `index_meta` 照合・裏付け付きファジー議員照合・キャッシュ補助解決）へ重複ロジックを統合。<br>4. **テスト再編・品質ゲート分離・設計ドキュメント更新**: テストを [`testing/giin/`](file:///d:/dev/Giin/testing/giin)（`7` ファイル）と [`testing/dp/`](file:///d:/dev/Giin/testing/dp)（`15` ファイル、`test_org_matching.py` 新設）へ再編し、[`testing/run_test_suite.py`](file:///d:/dev/Giin/testing/run_test_suite.py) へ `--scope {all,giin,dp}` を導入。[`docs/ssot_architecture_and_er.md`](file:///d:/dev/Giin/docs/ssot_architecture_and_er.md)（3リポジトリ連携データフロー・パイプラインフロー・Single-SSoT ER図 3面）を新設し、[`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md) 等の設計書を更新。

### 【Drop 75】空間タイル静的配信＋1日完遂 Compact D1（Hybrid H1）& Local限定 H3 目視レビュー基盤（2026-12-13）
- **主な変更対象**: `FundMesh/migrations/0001_init.sql`, `FundMesh/migrations/0002_local_feedback.sql`, `FundMesh/worker/index.ts`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/d1_ledger.py`, `FundMesh/scripts/seed_d1.py`, `FundMesh/scripts/verify_public_assets.py`, `FundMesh/scripts/export_ocr_feedback.py`, `FundMesh/scripts/bench_static_no_db.py`, `FundMesh/src/lib/tileManager.ts`, `FundMesh/src/App.tsx`, `FundMesh/src/components/DetailPopup.tsx`, `FundMesh/wrangler.jsonc`, `Drops.md`
- **到達成果・定量数値（要約）**: **Hybrid H1＋Local限定 H3 を実装し、Drop 87 Step 3 にて本番環境一括反映完了**:<br>1. **4方式ベンチマーク (`CR-FS-01`)**: R7 `209,421` 可視ノード/`282,189` 可視エッジに対し、Hybrid H1 は静的 `208` ファイル（`overview_R7.json` `10.36 MiB` raw / `1.96 MiB` gz、空間タイル `z=1` [`4×8`] + `z=2` [`8×24`] 計 `205` 枚・平均 `552.0 KiB` raw / `64.4 KiB` gz・最大 `11,385.6 KiB` raw `< 25 MiB`）、Compact D1 (`public`) は `entity_search=50,871`＋`node_bundles=35,386`＝計 **`86,258` writes（`< 95,000` = 1 UTC 日完遂）**・SQL 最大文 `75,085 bytes`・SQLite in-mem 検索 `2.88ms` / PK近傍 `0.081ms`。<br>2. **公開保護 & 誤デプロイ防止**: `verify_public_assets.py` が `public/data`（`208` ファイル・個人匿名化 `135,705` 件確認）を合格させ、`local` ビルド（`dist/data`）は exit `1` で物理遮断。<br>3. **Local限定 H3 & E2E/本番検証**: `ocr_feedback` API（`cf-ray`/非localhost `Host`/`Origin` は `403`）、`d1:seed:local`（`632` バッチ `35.7s`）再投入時の `ocr_feedback` 非破壊保持、2行ヘッダ UTF-8 BOM CSV 出力を確認。Python `30/30`・Vitest `11/11`・`vite build`・ブラウザ E2E 全合格、Drop 87 Step 3 で本番リモート D1 (`216/216` バッチ・`78,222` writes) へ切替完了。
- **背景・目的**: 1年度あたり約 20 万件規模の資金フロー（R7: `228,829` 全ノード / `209,421` 可視ノード / `301,597` 全エッジ / `282,189` 可視エッジ）に対し、従来の Progressive LOD 全量読込（初期約 `37.02 MiB`）と旧 D1 全件シード（約 `1,744,000` writes / 約 19 UTC 日消費）の両制約を解消しつつ、ローカル確認中の OCR・名寄せ異常を DB に蓄積して `[DP]` 修正へ還元できる運用基盤を構築する。
- **変更内容**:
  - **空間タイル静的エクスポート (`export_from_giin.py` / `verify_public_assets.py`)**: `overview_{fy}.json`（Tier 1: `19,313` ノード / `26,265` エッジ）、`tiles_{fy}_index.json`、自己完結型空間タイル `tiles/{fy}/{z}/{tx}_{ty}.json`（`z=1`: `4×8 / max_ratio=0.28`, `z=2`: `8×24 / max_ratio=0.075`、20 MiB 分割上限付）を出力する構成へ刷新し、`verify_public_assets.py`（`target != 'public'`・`anonymize_individuals != True`・`>= 25 MiB`・非匿名 `individual` 検出時 exit `1`）を `npm run deploy` へ組み込んだ。
  - **1日完遂 Compact D1 (`0001_init.sql` / `d1_ledger.py` / `seed_d1.py` / `worker/index.ts`)**: `WITHOUT ROWID`・副次インデックス 0 本テーブル `entity_search`（PK `(fiscal_year, neg_volume, node_id)`）・`node_bundles`（PK `(fiscal_year, node_id)`、`75 KB` 上限バンドル）へ刷新して書き込み倍率を `1.0 write/row` 化。`d1_ledger.py` も `(fiscal_year, neg_volume, node_id)` 変化時の旧行 `DELETE`＋`INSERT OR REPLACE` 最小差分に対応。
  - **ビューポート連動タイル管理 (`tileManager.ts` / `GraphStage.tsx` / `App.tsx` / `HeaderBar.tsx`)**: Sigma `setCustomBBox` で全体ワールド座標を固定し、参照カウント付き `GraphSourceManager`、`selectIntersectingTiles`（中心距離優先・`35,000` ノード予算上限・`marginRatio=0.05`）、並列上限 3 プール＋マイクロタスク解放でズームに応じた動的タイルロード／範囲外破棄を実装。旧 Tier 3 全読込ボタンを `#viewport-lod-badge` へ置換。
  - **Localhost 限定 H3 目視レビュー蓄積 (`0002_local_feedback.sql` / `DetailPopup.tsx` / `export_ocr_feedback.py` / `wrangler.jsonc`)**: `0001_init.sql` が削除しない独立テーブル `ocr_feedback` と `/api/feedback`（`cf-ray` 存在・非 localhost `Host`/`X-Forwarded-Host`/`Origin` は `403`、`wrangler.jsonc` にローカル開発用 `"dev": { "host": "localhost", "port": 8788 }` 設定）を実装。`export_ocr_feedback.py` にて JSON および `AGENTS.md` §6 準拠の 2 行ヘッダ UTF-8 BOM CSV（`NULL` 明示）を出力。
- **検証実績**:
  - **4 方式ベンチマーク (`npm run bench:arch`)**:
    - `[1] Single All-in-One JSON`: `118.49 MiB` raw / `10.08 MiB` gz（`25 MiB` 上限超過）
    - `[2] Legacy Full D1`: `~1,744,000` D1 writes（約 `19` UTC 日）、初期読込 `37.02 MiB` raw / `5.99 MiB` gz
    - `[3] Pure Static (256 adj)`: `adj_files=256`, `110.73 MiB` raw / `12.50 MiB` gz, `max_shard_raw=623.2 KiB`
    - `[4] Adopted Hybrid H1`: 静的 `208` ファイル、`overview_R7.json` `10.36 MiB` raw / `1.96 MiB` gz、タイル `205` 枚（平均 `552.0 KiB` raw / `64.4 KiB` gz、最大 `11,385.6 KiB` raw）、Compact D1 (`public`) `entity_search=50,871` ＋ `node_bundles=35,386` ＝ **`86,258` writes（`< 95,000` = 1 UTC 日以内）**、最大 SQL 文 `75,085 bytes`（`< 100,000`）、in-mem SQLite `seed=4.77s` / `search_20=2.88ms` / `pk_bundle=0.081ms`。
  - **単体・ビルド・公開ガード**: `test_export_from_giin.py` **`30/30 OK` (`1.513s`)**、Vitest **`11/11 OK`**、`tsc -b && vite build` **`OK` (`15.98s`)**。`verify_public_assets.py` は `public/data`（`208` ファイル、個人匿名化 `135,705` 件）を合格させ、`local` ビルド `dist/data` は exit `1` でブロック。
  - **ローカル API・非破壊再シード・Browser E2E**: `/api/feedback` は `127.0.0.1` / `localhost` で `200`、`cf-ray` / `Origin: https://fundmesh.sibw.dev` / `X-Forwarded-Host: fundmesh.sibw.dev` で `403`。`npm run d1:seed:local`（`632` バッチ / `35.7s`）再実行後も `ocr_feedback` テスト行が非破壊保持されることを確認し、CSV 出力（UTF-8 BOM ＋ 2 行ヘッダ）後に一時テストデータをクリーンアップ完了。`http://127.0.0.1:5178/` のブラウザ E2E にて、①初期俯瞰（`19,313ノード / 26,265エッジ`・`データ調整中`・コンソールエラー 0 件）、②Zoom Tier 2（`z=1` 4タイル取得・`19,984ノード / 30,669エッジ`）→ Tier 3（`z=2` 4タイル取得・`20,289ノード / 31,363エッジ`）→ リセット解放（`19,313ノード` 復帰）、③`とかしきなおみ後援会` 検索（`/api/search` 200）・近傍取得（`/api/node/D000000004552/neighbors` 200）、④`ocr_feedback` 投稿（`POST` 201）・リロード後永続表示（`GET` 200）を確認。

### 【Drop 74】`[FM]` FundMesh v1.0 公開基盤完了（`Track [FM-Public-Launch]` クローズ）& UI・レイアウト改善（2026-12-13）
- **主な変更対象**: `FundMesh/src/components/GraphStage.tsx`, `FundMesh/src/components/DetailPopup.tsx`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/start.bat`, `Drops.md`
- **到達成果・定量数値**: [`https://fundmesh.sibw.dev/`](https://fundmesh.sibw.dev/) 本番公開（`CR-FM-06`）完了および `FundMesh main`（`031ffb7`）までの改善を統合し、`Track [FM-Public-Launch]`（`CR-FM-01..09, 11`）をクローズ。<br>- **非重なりレイアウト強化（`aa4bf06` / `031ffb7`）**: カラム帯域幅拡張＋グラフ座標系でのノード半径スケーリングにより重なり 0 件化。<br>- **詳細ポップアップ整合・操作性改善（`7397199` / `bdad525`）**: グラフ読込済エッジの DetailPopup マージ表示および同一送受ペア重複排除を実装。<br>- **起動スクリプト堅牢化（`faa2408`）**: `start.bat` の `is_http_alive` にて古いビルド・404 応答を検知し自動再起動する処理を追加。

### 【Drop 73】`[GI]` / `[FM]` 関連ツールリンクの `sibw.dev` ドメイン統一（2026-12-13）
- **主な変更対象**: `index.html`, `README.md`, `testing/run_test_suite.py`, `FundMesh/src/components/HeaderBar.tsx`, `Drops.md`
- **到達成果・定量数値**: 1. **Giin フッター姉妹ツール・README 更新**: [`index.html`](file:///D:/dev/Giin/index.html) の `#site-footer` 姉妹ツールリンクで `World Blocs` を `https://blocs.sibw.dev/` へ更新し、`FundMesh`（`https://fundmesh.sibw.dev/`）を追加（`PMHub` `https://pmhub.sibw.dev/` は維持）。[`README.md`](file:///D:/dev/Giin/README.md) 冒頭の公開URLを `https://giin.sibw.dev/` へ更新。<br>2. **FundMesh ヘッダ・テスト更新**: [`FundMesh/src/components/HeaderBar.tsx`](file:///D:/dev/FundMesh/src/components/HeaderBar.tsx) の `Giin` リンクを `https://giin.sibw.dev/` へ更新し、[`testing/run_test_suite.py`](file:///D:/dev/Giin/testing/run_test_suite.py) の Gate 1 検査を更新。`Giin` Gate 1〜4・`FundMesh` `npm test` / `npm run build` 全合格。

### 【Drop 72】`[DP]` NPU/iGPU Embedding 活用 名寄せ補助＆多段偽陽性フィルタ基盤 (`CR-ER-01..03`)（2026-12-13）
- **主な変更対象**: `pipeline/entity_resolution/`, `scripts/run_embedding_er.py`, `testing/test_embedding_er.py`, `Drops.md`
- **到達成果・定量数値**: **自動統合ゼロの候補提示＋多段構造ガード＆人手レビュー昇格基盤を実装（`Giin main` `f18f5e9` マージ済）**:<br>1. [`guards.py`](file:///D:/dev/Giin/pipeline/entity_resolution/guards.py) (`CR-ER-01`): 都道府県・自治体階級（`県` vs `市` 等）・職種（`医師` vs `歯科医師`）・議院（`参議院`/`衆議院`）・選挙区番号・法人格位置・後援会中核人物・異なる検証済法人番号（`corp_no_conflict`）の多段ガードとオフライン住所正規化/NTAローカル索引照合/A・B・Cランク付けを実装。<br>2. [`embedder.py`](file:///D:/dev/Giin/pipeline/entity_resolution/embedder.py) + [`candidate_finder.py`](file:///D:/dev/Giin/pipeline/entity_resolution/candidate_finder.py) (`CR-ER-02`): `multilingual-e5-small` ONNX（`OpenVINO GPU/NPU/CPU` → `ORT CPU`）による都道府県ブロッキング Top-K 候補抽出を実装（読取専用・自動マージ禁止）。<br>3. [`review_workflow.py`](file:///D:/dev/Giin/pipeline/entity_resolution/review_workflow.py) + [`run_embedding_er.py`](file:///D:/dev/Giin/scripts/run_embedding_er.py) (`CR-ER-03`): 2行ヘッダ UTF-8 BOM + `NULL` 明示レビュー CSV 出力と `decision=='approve'` 限定 `merge_entities_cluster()` 適用 CLI（`dry-run` 既定）を実装。<br>4. **検証**: [`testing/test_embedding_er.py`](file:///D:/dev/Giin/testing/test_embedding_er.py) **6/6 OK**、`base.db` 実データ 3,000 件スモーク（`ov_GPU.0`, `11.07s`）で閾値超過 1,554 件のうち 1,547 件を多段構造/`corp_no_conflict` ガードで除外し Rank A 候補 4 件（自動マージ 0 件）を抽出。

### 【Drop 71】単一 SSoT 化 Stage 4: D1 差分ハッシュ台帳（`--diff`）・新キー本番切替（`--reset`）＆ Workers デプロイ・09:30 JST 日次再開（2026-12-12）
- **主な変更対象**: `FundMesh/scripts/d1_ledger.py` (新規), `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/seed_d1.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/.gitignore`, `FundMesh/package.json`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **D1 差分投入基盤（`d1_ledger.py`, `--diff`）**: [`d1_ledger.py`](file:///d:/dev/FundMesh/scripts/d1_ledger.py) に `ledger_meta` / `ledger_years` / `ledger_nodes` / `ledger_edges` を新設。`export_from_giin.py --diff` で `unique_entity_redirects` を参照し消滅旧ノード・旧エッジの `DELETE` と変更分 `INSERT OR REPLACE` のみを生成（通常時は `ledger_target.sqlite` を同時保存）。`seed_d1.py --diff` は成功バッチごとに `batch_deltas.json` 単位で台帳更新し、全件完了時に `d1_ledger.sqlite` を自動確定。<br>2. **1 件修正ベンチマーク & テスト**: Python `28/28`（`D1DiffLedgerTest` 3件追加）・Vitest `7/7`・`npm run build` 全合格。本番グラフ（`228,829` ノード / `301,597` エッジ）実測にて、ゼロ差分 **`3.99s`（変更 `0` 件）**、1 件金額修正差分 **`3.45s`（`upsert_nodes=2`, `upsert_edges=1`, `upsert_metas=1`, `sql_batches=1`）** を達成。<br>3. **本番デプロイ & D1 新キー切替・日次 cron 再開**: [`https://fundmesh.sibw.dev/`](https://fundmesh.sibw.dev/) デプロイ完了（Version ID `d1e3b9e6-2913-4cd4-8f77-b58578511fa7`）。`2026-12-12 UTC` 残枠内（`--max-writes 4500`）でリモート `0001_init.sql` 再作成＋`3/1,116` バッチ（`3,015 rows_written`）投入し、`/data/meta.json`・`/api/meta`・`/api/node/D000000028460/neighbors?year=R7`・`/api/node/D000000023696/neighbors?year=R7` 全 HTTP 200（`report_uid` 有効）を確認。`09:30 JST` 日次 cron 再登録済（`FundMesh main` `9af1018`）。
- **背景・目的**: Stage 1〜3 で統一した `base.db` SSoT / `unique_entity_id` / `report_uid` を本番 Cloudflare D1 へ切り替えつつ、以後の更新時に 100 万件超の D1 全件再投入を回避し変更分・統合消滅分のみを最小書込で反映する差分投入基盤（`d1_ledger.sqlite` + `--diff`）を構築する。
- **変更内容**:
  - [`FundMesh/scripts/d1_ledger.py`](file:///d:/dev/FundMesh/scripts/d1_ledger.py) (新規): `ledger_meta`, `ledger_years`, `ledger_nodes`, `ledger_edges` テーブルの SHA-256[:16] 行ハッシュ台帳管理、`write_full_ledger_snapshot()`, `install_ledger_snapshot()`, `compute_diff(..., redirects=...)`, `apply_batch_delta()` を実装。
  - [`FundMesh/scripts/export_from_giin.py`](file:///d:/dev/FundMesh/scripts/export_from_giin.py): 通常出力時の `ledger_target.sqlite` 生成、`write_diff_sql_batches()`（`DELETE FROM graph_edges` → `DELETE FROM graph_nodes` → `INSERT OR REPLACE INTO graph_nodes` → `graph_edges` → `meta_years` 安全順および `batch_deltas.json` 出力）、`--diff` / `--ledger` CLI を実装。
  - [`FundMesh/scripts/seed_d1.py`](file:///d:/dev/FundMesh/scripts/seed_d1.py): `DEFAULT_MULT_NODES = 3.0`（`idx_nodes_report_uid` 反映）、`count_sql_statements()` の `DELETE FROM ...` 対応、`--diff` / `--ledger`（成功バッチごとの `apply_batch_delta`・差分 0 件時正常終了）、全件完了時の `ledger_target.sqlite` 自動確定を実装。
  - [`FundMesh/.gitignore`](file:///d:/dev/FundMesh/.gitignore) / [`package.json`](file:///d:/dev/FundMesh/package.json) / [`test_export_from_giin.py`](file:///d:/dev/FundMesh/scripts/test_export_from_giin.py): 差分ディレクトリ・台帳 SQLite を Git 除外し、`sync:giin:public:diff` / `d1:seed:remote:diff` を追加、`D1DiffLedgerTest` 3 件を追加。
- **検証 & 本番切替実績**:
  - **単体・ビルド・ベンチマーク**: Python `28/28`・Vitest `7/7`・`npm run build`（`2.08s`）全合格。本番規模（`228,829` ノード / `301,597` エッジ）ベンチマークでゼロ差分 **`3.99s`（変更 `0` 件）**、1 件金額変更（+1,000円）差分 **`3.45s`（`upsert_nodes=2`, `upsert_edges=1`, `upsert_metas=1`, `sql_batches=1`）** を実測。
  - **本番デプロイ & D1 新キー切替**: `npm run deploy` 完了（Version ID `d1e3b9e6-2913-4cd4-8f77-b58578511fa7`）。`2026-12-12 UTC` 既消費枠（`94,344`）を考慮し `--remote --reset --max-writes 4500` で `0001_init.sql` 適用＋`3/1,116` バッチ（`3,015 rows_written`, 残 `1,113` バッチ）を投入。[`https://fundmesh.sibw.dev/data/meta.json`](https://fundmesh.sibw.dev/data/meta.json)・`/api/meta`（`years=['R7']`）・`/api/node/D000000028460/neighbors?year=R7`・`/api/node/D000000023696/neighbors?year=R7`（`report_uid=9691`）全 HTTP 200 を確認。`09:30 JST` 日次 cron を再開済（`FundMesh main` `9af1018`）。

### 【Drop 70】単一 SSoT 化 Stage 3: FundMesh 新キー（`unique_entity_id`・`report_uid`・`#other_in`/`#other_out`）・R7-only エクスポート対応（2026-12-12）
- **主な変更対象**: `FundMesh/scripts/keys.py` (新規), `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/migrations/0001_init.sql`, `FundMesh/worker/index.ts`, `FundMesh/src/types/graph.ts`, `FundMesh/src/App.tsx`, `FundMesh/src/lib/__tests__/staticSnapshot.test.ts`, `FundMesh/src/data/meta_summary.json`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **自己完結型統一キーモジュール & D1 スキーマ追従**: [`scripts/keys.py`](file:///d:/dev/FundMesh/scripts/keys.py) を新設（`make_node_id` / `make_edge_id` / `is_valid_node_id`、`Giin/pipeline/keys.py` 契約一致検証済）。[`0001_init.sql`](file:///d:/dev/FundMesh/migrations/0001_init.sql) の `graph_nodes` / `graph_edges` へ `report_uid` 列および `idx_nodes_report_uid` を追加し、[`worker/index.ts`](file:///d:/dev/FundMesh/worker/index.ts)・[`src/App.tsx`](file:///d:/dev/FundMesh/src/App.tsx) のその他収支フィルタを `other_inc:`/`other_exp:` から `#other_in`/`#other_out` へ完全移行。<br>2. **SSoT 公開 DB 直読エクスポータ (`export_from_giin.py`)**: 入力を `income_lines` / `expense_lines` / `org_politician_links` / `org_party_links` / `unique_entity_redirects` へ全面移行し、全 `node_id` を `unique_entity_id` 化（`edge_id` は `R7:{src}>{tgt}:{edge_type}:{sha1(cat)[:8]}`、`--years` 既定値 `R7`）。<br>3. **本番 R7-only 静的 JSON & SQL バッチ生成・品質検証**: `orgs=12,744`、`nodes=228,829`、`edges=301,597`、`inc=57,050,513,767,946円`、`exp=8,415,302,974,345円`、SQL バッチ **`1,116`** ファイル（`years: ["R7"]`）、静的 JSON **`9`** ファイル（合計 **`61.51 MiB`**、最大 `search_R7_all_p1.json` **`20.00 MiB < 25 MiB`**）、不正ノード/エッジ `0` 件、個人（`133,759` 名）実名漏洩 `0` 件を確認。Python `25/25`・Vitest `7/7`・`npm run build` 全合格、`FundMesh main`（`d7ba345`）マージ完了。
- **背景・目的**: Stage 2（Drop 69）で刷新された単一 SSoT 公開 DB（[`political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db): R7-only、`report_uid`・`unique_entity_id` 系）へ `FundMesh` の D1 スキーマ・Worker API・フロントエンド型定義・[`export_from_giin.py`](file:///d:/dev/FundMesh/scripts/export_from_giin.py) を全面追従させる（リモート D1 投入・本番デプロイは Stage 4 で実施）。
- **変更内容**:
  - [`FundMesh/scripts/keys.py`](file:///d:/dev/FundMesh/scripts/keys.py) (新規): リポジトリ間独立性を保ちつつ [`pipeline/keys.py`](file:///d:/dev/Giin/pipeline/keys.py) / [`pipeline/entity_id/validator.py`](file:///d:/dev/Giin/pipeline/entity_id/validator.py) と同一仕様の `is_valid_entity_id`, `make_node_id`, `make_edge_id`, `fiscal_year_label` 等を定義（契約テストで完全一致を確認）。
  - [`FundMesh/migrations/0001_init.sql`](file:///d:/dev/FundMesh/migrations/0001_init.sql) / [`worker/index.ts`](file:///d:/dev/FundMesh/worker/index.ts) / [`src/types/graph.ts`](file:///d:/dev/FundMesh/src/types/graph.ts) / [`src/App.tsx`](file:///d:/dev/FundMesh/src/App.tsx): `graph_nodes` / `graph_edges` へ `report_uid` 列と `idx_nodes_report_uid` を追加し、旧接頭辞（`other_inc:` / `other_exp:`）依存をサフィックス判定（`#other_in` / `#other_out`）と `node_type` 判定へ全面置換。
  - [`FundMesh/scripts/export_from_giin.py`](file:///d:/dev/FundMesh/scripts/export_from_giin.py): `income_lines` / `expense_lines` / `org_politician_links` / `org_party_links` / `unique_entity_redirects` 直読へ刷新。政党専用 `D` ID・政治団体・議員・法人・個人（匿名化対象も含め `P` ID 維持・ラベルのみ匿名化）を統一 13 桁 `unique_entity_id` で出力し、合成ノードを `{org_uid}#other_in` / `{org_uid}#other_out`、エッジ ID を `make_edge_id()` へ統一。Wave 0 書き込み予算式を新インデックス数に合わせて `3*nodes + 4*edges` へ更新。
  - [`FundMesh/scripts/test_export_from_giin.py`](file:///d:/dev/FundMesh/scripts/test_export_from_giin.py) / [`src/lib/__tests__/staticSnapshot.test.ts`](file:///d:/dev/FundMesh/src/lib/__tests__/staticSnapshot.test.ts): SSoT 公開 DB 模擬データおよび新キー仕様テスト、`KeyContractTest`（`Giin/pipeline/keys.py` との契約一致検証）を追加・刷新。
- **検証 & 本番 R7 エクスポート実績**:
  - **単体・ビルド検証**: Python 単体テスト **`25/25`**、Vitest **`7/7`**、`npm run build`（`tsc -b && vite build` `1.97s`）全合格。
  - **本番公開 DB エクスポート実測**: `orgs=12,744`, `nodes=228,829`, `edges=301,597`, `inc=57,050,513,767,946円`, `exp=8,415,302,974,345円`、SQL バッチ **`1,116`** ファイル（`years: ["R7"]`）、静的 JSON **`9`** ファイル / **`61.51 MiB`**（最大 `search_R7_all_p1.json` **`20.00 MiB < 25 MiB`**）、全ノード・エッジ ID 形式検証エラー `0` 件、公開 JSON・SQL バッチ双方で個人（`133,759` 名）の実名漏洩 `0` 件を確認。`FundMesh main`（`d7ba345`）マージ＆リモート push 完了。

### 【Drop 69】単一 SSoT 化 Stage 2: `base.db` `core_*` 統合・1-hop `entity_clusters`・公開 DB/donors.js R7-only 刷新（2026-12-12）
- **主な変更対象**: `pipeline/entity_id/registry.py`, `pipeline/core_schema.py` (新規), `pipeline/core_etl.py` (新規), `pipeline/exporters.py` (新規), `scripts/run_phase1_refresh.py`, `testing/test_core_ssot.py` (新規), `testing/test_political_funds_db.py`, `testing/run_test_suite.py`, `seijishikin_donors.js`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **`base.db` 単一 SSoT (`core_*` 10 テーブル + `v_public_*` 12 ビュー) & 1-hop `entity_clusters`**: `pipeline/core_schema.py` / `pipeline/core_etl.py` により R7 専用 `core_*` を単一トランザクションで構築（`build_core` `424.61s` / Stage 4 全体 **`469.43s`**、旧 ETL 約 `4,356s` 比 **約 9.3 倍高速化**、`base.db` **`892.15 MiB`**）。`entity_clusters`（`236,541` `entity_id` → **`236,516`** ユニーク `unique_entity_id`, `unique_entity_redirects` `25` 件）および `registry.py` 同姓同名議員（例: 鬼木誠 `103`/`526`）非衝突ガードを実装。<br>2. **相手先 `entity_id` 空 0 件化 & R7-only エクスポート**: 非集約明細の空 ID を完全に解消（収入 `24,873 → 0`、支出非集約 `51,964 → 0`、相手先不明 `3,011` 件は収入 `is_other_aggregate=1` 化）。[`data/political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db) は **`421.86 MiB → 314.36 MiB`**（`reports`: `13,899`, `income_lines`: `456,330` [`53,040,296,541,926円`], `expense_lines`: `392,211` [`47,960,000,817,949円`], `entities`: `236,516`、`R6=0`、生詳細住所/旧キー列完全除外）、[`seijishikin_donors.js`](file:///d:/dev/Giin/seijishikin_donors.js) は **`8.81 MiB`**（`available_years: ["令和7年"]`, `42,084` 寄附者 / `45,040` 件）。<br>3. **政党本部リンク (`is_headquarters=1`) 診断 & レガシー棚卸し & 全テスト合格**: `日本共産党中央委員会` 含む `12` 件の `is_headquarters=1` リンク構築を確認（なお一部政党本部の `form_02` 総括表では 10 桁以上の金額 OCR 桁欠落を検知）。`political_funds_private.db` 参照レガシー 8 スクリプトを棚卸しし、`testing/run_test_suite.py`（Gate 1〜4・全 `5,980` `.py` 構文・25 単体テストスイート）全合格。
- **背景・目的**: Stage 1（Drop 68）で整備した統一キー基盤・`'party'` 型・`R7` コード統一を土台に、[`base.db`](file:///d:/dev/Giin/data/private/phase1_r7_refresh/base.db) 単体へ分析・公開用 SSoT 層（`core_*` 10 テーブル・`v_public_*` 12 ビュー）を内包し、名寄せ統合時に明細行の `entity_id` を書き換えずに済む 1-hop 参照（`entity_clusters`: 内部不変 `entity_id` → 公開/集計キー `unique_entity_id` ＋ `unique_entity_redirects`）および相手先 `entity_id` 空 0 件化（R7-only 刷新、`political_funds_private.db` 廃止準備）を実現する。
- **変更内容**:
  - [`pipeline/entity_id/registry.py`](file:///d:/dev/Giin/pipeline/entity_id/registry.py): `init_cluster_schema`, `resolve_unique_entity_id`, `sync_clusters_from_entities`, `merge_entities_cluster`（初出 `unique_entity_id` 維持・1-hop 付け替え・`unique_entity_redirects` 記録）を実装し、`register_or_get_entity` を連携。さらに `politician` 検索で `diet_member_id` 指定時は同姓同名別議員（例: 鬼木誠 `103` 衆・`526` 参）を混同しないよう修正。
  - [`pipeline/core_schema.py`](file:///d:/dev/Giin/pipeline/core_schema.py) (新規): `STD_7_ORG_CATEGORIES`、`core_*` DDL（10 テーブル・インデックス）、`v_public_*`（12 ビュー：全 ID を `entity_clusters` 経由で `unique_entity_id` 解決し、個人詳細住所・内部 `entity_id` を物理除外）、`PUBLIC_DB_DDL` を定義。
  - [`pipeline/core_etl.py`](file:///d:/dev/Giin/pipeline/core_etl.py) (新規): `_AbrCacheOnlyResolver`（`abr_geocode_cache.db` のみを用いるオフライン住所補完・ルールベース推測禁止）、`_EntityIndex`、`build_core()` を実装（単一トランザクション・一括 `executemany`・相手先 `entity_id` 空 0 件化・相手先不明行の `is_other_aggregate=1` 化・`is_headquarters=1` リンク構築）。
  - [`pipeline/exporters.py`](file:///d:/dev/Giin/pipeline/exporters.py) (新規): `export_public_db()`, `export_donors_js()`, `audit_ssot_and_public_db()` を実装（`.tmp`＋`os.replace` アトミック保存、個人詳細住所・生 `entity_id`・R6 残存 0 件・非集約空 ID 0 件・`entity_id` 再採番なし監査）。
  - [`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py): `--stage4-only` を単一 SSoT パイプライン（`build_core` → `export_public_db` → `export_donors_js` → `audit_ssot_and_public_db`）へ切替え、事前バックアップ（`backup_pre_ssot/political_funds_private.db`, `political_funds_public.db`）退避と Stage 0 ABR/NTA スキップを実装。
  - [`testing/test_core_ssot.py`](file:///d:/dev/Giin/testing/test_core_ssot.py) (新規) / [`testing/test_political_funds_db.py`](file:///d:/dev/Giin/testing/test_political_funds_db.py) / [`testing/run_test_suite.py`](file:///d:/dev/Giin/testing/run_test_suite.py): クラスタ統合不変性・E2E `build_core` / エクスポート / 監査テスト・同姓同名議員テストを追加し、ライブ公開 DB 整合検証を新 SSoT スキーマ（旧スキーマ互換維持）へ対応。
- **実行実績 & 旧 vs 新 R7 比較**:
  - **処理時間**: `build_core` **`424.61s`** / Stage 4 全体 **`469.43s`**（旧 `master_etl.py` Stage 4 実測約 `4,356s` 比 **約 9.3 倍高速化**）。
  - **サイズ**: `base.db` **`892.15 MiB`**（1.5 GB 閾値以内）、[`data/political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db) **`421.86 MiB → 314.36 MiB`**（R6 破棄＋新キー化）、[`seijishikin_donors.js`](file:///d:/dev/Giin/seijishikin_donors.js) **`8.81 MiB`**（`< 25 MiB`, `available_years: ["令和7年"]`, `42,084` 寄附者 / `45,040` 件）。
  - **R7 件数・総額・空 ID 解消**: `reports` `13,899` 件（不変）、`income_lines` **`456,330` 件 / `53,040,296,541,926円`**（うち非集約 `453,319` 件の空 ID `24,873 → 0` 件、相手先不明 `3,011` 件は `is_other_aggregate=1` として保持）、`expense_lines` **`392,211` 件 / `47,960,000,817,949円`**（非集約空 ID `51,964 → 0` 件、`is_other_aggregate=1` `55,456 → 105,716` 件）。`entities` `236,541` 件 → `entity_clusters` **`236,516`** ユニーク `unique_entity_id`（`redirects=25`）。
  - **政党本部リンク (`is_headquarters=1`) 診断**: `日本共産党中央委員会` → `共産`（`D000000028467`）を含む `12` 件を接続確認。一部本部（`立憲民主党`・`自由民主党本部` 等）の `form_02` 収入・`公明党` 支出等で 10 桁以上の総括表 OCR 桁欠落を確認（Stage 2 時点では根拠なき手動上書きを行わず事実診断に留める）。
  - **レガシー `political_funds_private.db` 参照スクリプト棚卸し**: [`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py)、[`pipeline/master_etl.py`](file:///d:/dev/Giin/pipeline/master_etl.py)、[`classify_org_categories.py`](file:///d:/dev/Giin/classify_org_categories.py)、[`extract_expense_grants.py`](file:///d:/dev/Giin/extract_expense_grants.py)、[`extract_expenses.py`](file:///d:/dev/Giin/extract_expenses.py)、[`extract_prefecture_r7.py`](file:///d:/dev/Giin/extract_prefecture_r7.py)、[`extract_seijishikin_donors.py`](file:///d:/dev/Giin/extract_seijishikin_donors.py)、[`scripts/poc_npu_embedding_bench.py`](file:///d:/dev/Giin/scripts/poc_npu_embedding_bench.py)（Gate 2 既存テスト互換のため現状維持）。
- **テスト結果**: [`testing/test_core_ssot.py`](file:///d:/dev/Giin/testing/test_core_ssot.py)（`2/2`）、[`testing/test_political_funds_db.py`](file:///d:/dev/Giin/testing/test_political_funds_db.py)（`8/8`）、および [`testing/run_test_suite.py`](file:///d:/dev/Giin/testing/run_test_suite.py)（Gate 1〜4・全 `5,980` Python ファイル構文・25 単体テストスイート・Node.js 3 本）全合格。

### 【Drop 68】単一 SSoT 化 Stage 1: 統一キー基盤（`pipeline/keys.py`）・政党エンティティ型・base.db 年度コード移行（2026-12-12）
- **主な変更対象**: `pipeline/keys.py` (新規), `pipeline/entity_id/registry.py`, `pipeline/entity_id/validator.py`, `pipeline/base_db.py`, `scripts/migrate_base_ssot_stage1.py` (新規), `testing/test_keys.py` (新規), `testing/test_entity_registry_party.py` (新規), `testing/test_base_db.py`, `testing/run_test_suite.py`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **統一キー仕様モジュール (`pipeline/keys.py`)**: `fiscal_year_code()` / `fiscal_year_label()` / `make_line_uid()` / `make_node_id()` / `make_edge_id()` と検証ロジック（`R\d+`, 13 桁 `entity_id`, SHA-1 先頭 8 桁決定ハッシュ）を集約。<br>2. **政党エンティティ型 `'party'` 対応 (`registry.py`)**: `entities.entity_type` CHECK 制約へ `'party'` を追加（新規・既存テーブル移行関数 `ensure_entities_allow_party()` 実装）し、党本部 `political_org` と分離した政党専用 `D` ID 採番関数 `register_party_entity()` を追加。<br>3. **`base.db` 移行 & 検証**: `_parse_pdf_metadata()` を `R7` 形式へ更新し、`migrate_base_ssot_stage1.py` で事前バックアップ（[`base_stage1_20261212_072959Z.db`](file:///d:/dev/Giin/data/private/backup_pre_ssot/base_stage1_20261212_072959Z.db)）作成後に単一トランザクションで `base_reports` **`13,899`** 件の `fiscal_year` / `report_group_key` を `R7` 化・`entities` **`232,060`** 件の CHECK 制約を再構築（件数不変・`report_group_key` 全件一意・`令和%` 残存 `0` 件確認）。`test_keys.py` (`4/4`)・`test_entity_registry_party.py` (`2/2`)・`test_base_db.py` (`19/19`)・`run_test_suite.py`（Gate 1〜4・全 `5,976` Python ファイル構文・24 テスト）全合格。
- **背景・目的**: 3 層 DB（基本 DB / Giin DB / FundMesh D1）を基本 DB 単一 SSoT へ段階統合するための第 1 段階として、統一キー生成規則のコード化・政党専用エンティティ型 `'party'` のスキーマ対応・`base_reports.fiscal_year` の `R7` コード統一を実施。
- **変更内容・移行実績**:
  - [`pipeline/keys.py`](file:///d:/dev/Giin/pipeline/keys.py): `fiscal_year_code`, `fiscal_year_label`, `make_line_uid`, `make_node_id`, `make_edge_id` を新設。
  - [`pipeline/entity_id/registry.py`](file:///d:/dev/Giin/pipeline/entity_id/registry.py): `init_entity_schema` の CHECK 制約へ `'party'` を追加し、既存テーブル安全移行 `ensure_entities_allow_party()` および政党専用 `D` ID 採番 `register_party_entity()`（本部団体 `political_org` と別 ID）を実装。
  - [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py): `_parse_pdf_metadata()` が `fiscal_year` を `R7` コードで返すよう変更。
  - [`scripts/migrate_base_ssot_stage1.py`](file:///d:/dev/Giin/scripts/migrate_base_ssot_stage1.py): バックアップ `D:\dev\Giin\data\private\backup_pre_ssot\base_stage1_20261212_072959Z.db` 取得後、`base_reports` `13,899` 件を `R7` / `R7|...` へ更新し、`entities`（`232,060` 件）を再構築（事後検証全項目クリア）。
- **テスト結果**: [`testing/test_keys.py`](file:///d:/dev/Giin/testing/test_keys.py)（`4/4`）、[`testing/test_entity_registry_party.py`](file:///d:/dev/Giin/testing/test_entity_registry_party.py)（`2/2`）、[`testing/test_base_db.py`](file:///d:/dev/Giin/testing/test_base_db.py)（`19/19`）、および [`testing/run_test_suite.py`](file:///d:/dev/Giin/testing/run_test_suite.py)（Gate 1〜4・`5,976` Python ファイル・24 テスト）全合格。

### 【Drop 67】R7 報告書 出典 PDF URL のローカルパス混入修正 & 再発防止監査（2026-12-12）
- **主な変更対象**: `pipeline/base_db.py`, `pipeline/master_etl.py`, `scripts/run_phase1_refresh.py`, `scripts/backfill_pdf_source_urls.py` (新規), `testing/test_source_pdf_url.py` (新規), `seijishikin_donors.js`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **事象**: FundMesh の出典表示（例: 恵政会）が原本 URL ではなく `2025_東京都_恵政会.pdf` 等のローカルファイル名となっていた。公開 DB の R7 `reports` `13,899` 件中 `13,496` 件で `pdf_url` にローカルパスが格納されていた。<br>2. **原因**: `_parse_pdf_metadata()` が総務省 `index_meta.json` 由来ファイルにのみ `source_url` を付与しており、`Reports/2025_download_list.csv` 由来（総務省一般・47都道府県）の `pdf_files.source_pdf_url` が NULL のまま、`master_etl.py` が `local_pdf` へフォールバックしていた。<br>3. **修正**: `lookup_download_list_url()`（`保存ファイル名`／`保存先パス` basename・`__N` 接尾辞対応、http(s) のみ採用）を新設し `_parse_pdf_metadata()` へ統合。`master_etl.py` のローカルパスフォールバックを廃止し、未解決時は空文字＋`missing_source_url` 計上に変更。`backfill_pdf_source_urls.py` で `base.db` `pdf_files` `13,773` 件を更新（未解決 `0`）し、`run_phase1_refresh.py --production --stage4-only` でマスター DB を再同期。<br>4. **再発防止ガード & 横展開**: `_audit_master_dbs` へ `reports.pdf_url` の非 http 混入で `AUDIT-FAIL`・空値で `AUDIT-WARN` を出す監査を追加し、`master_etl.py` 内の他 `local_pdf` 経路にも波及がないことを確認。R7 `pdf_url` は private / public とも http **`13,899 / 13,899`**・空 `0`・ローカルパス `0`（全年度 private `14,571` / public `14,340`）、R6（public `441` / private `672`）不変、恵政会 → `https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01`。`test_source_pdf_url.py` 2/2・`run_test_suite.py`（Gate 1〜4）全合格。
- **事象・原因**: FundMesh で「恵政会」等の出典が原本 URL ではなく `2025_東京都_恵政会.pdf` のみの表示になっていた。調査の結果、公開 DB `reports`（R7 全 `13,899` 件）のうち `13,496` 件で `pdf_url` にローカルパス（`D:\dev\Giin\Reports\2025\...`）が入っていた。原因は `_parse_pdf_metadata()` が総務省 `index_meta.json` のみに `source_url` を付与し、`Reports/*_download_list.csv` 由来の PDF に対して NULL のまま、`master_etl.py` が `local_pdf` へフォールバックしていたため。
- **修正・再発防止**: [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) に `lookup_download_list_url()` を実装して `_parse_pdf_metadata()` へ統合し、[`pipeline/master_etl.py`](file:///d:/dev/Giin/pipeline/master_etl.py) のローカルパスフォールバックを廃止した（横展開確認により `local_pdf` の他使用箇所に `pdf_url` 混入がないことも確認）。さらに [`scripts/run_phase1_refresh.py`](file:///d:/dev/Giin/scripts/run_phase1_refresh.py) の `_audit_master_dbs()` に非 http `pdf_url` 混入時の `AUDIT-FAIL` ガードを追加。[`scripts/backfill_pdf_source_urls.py`](file:///d:/dev/Giin/scripts/backfill_pdf_source_urls.py) で既存 `base.db` `13,773` 件を補完（未解決 `0` 件）後、`--stage4-only` でマスター DB を再同期した。
- **検証結果**: public / private 双方で R7 `pdf_url` http `13,899 / 13,899`・空 `0`・ローカルパス `0`（恵政会 → `https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01`）、R6 件数不変（public `441`, private `672`）、`test_source_pdf_url.py` `2/2` および `run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 66】Phase 1 令和7年分 2-Pass 本番データ刷新・国会議員誤紐づけガード・都道府県7区分統一・Cloudflare 25 MiB 上限対応・FundMesh 同期（2026-12-11）
- **主な変更対象**: `.gitignore`, `data/political_funds_public.db` (`git rm --cached`), `app.js`, `political_funds_db.py`, `seijishikin_donors.js`, `pipeline/db.py`, `pipeline/ov_backend.py`, `pipeline/extractor.py`, `pipeline/base_db.py`, `pipeline/master_etl.py`, `pipeline/cleansing/abr_geocoder.py`, `run_batch.py`, `scripts/run_phase1_refresh.py` (新規), `testing/test_pipeline_batch.py`, `testing/test_master_etl.py`, `FundMesh/wrangler.jsonc`, `FundMesh/migrations/0001_init.sql`, `FundMesh/package.json`, `FundMesh/README.md`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/seed_d1.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/src/lib/api.ts`, `FundMesh/src/lib/__tests__/staticSnapshot.test.ts`, `FundMesh/src/data/meta_summary.json`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **Phase 1 R7 本番 2-Pass 抽出 & 統合マスター DB 刷新 (`Track [DP-Pref-Org-Category]` 完了)**: 全 `54,946` PDF インベントリから Pass 1 コア `13,008` PDF・Pass 2 寄附接続団体 `2,296` PDF の計 **`15,304` PDF / `220,713` 頁（`errors=0`, `skipped=48,164`, `zero_files=890`, 異常住所記録スキップ `12,373` 件）**を処理し、Stage 4 ETL を完了（`private.db` `531.93 MB` [`R6=672`, `R7=13,899`, `organizations=14,122`]・`public.db` **`467.16 MB`** [`R6=441`, `R7=13,899`, `organizations=14,003`, **`non_standard_org_category=0`**, `income_details=463,904`, `expense_details=392,212`, `entities=232,771`, `politician_links=1,688` (R7)/`2,129` (計)]）。<br>2. **国会議員名寄せ偽陽性ガード & 公開 R6 整合維持**: `master_etl.py` に総務省 `SS20261127/SS20251128` `index_meta.json` 最優先照合・非現職ブラックリスト・裏付け付き 1 文字編集距離／アナグラム照合・同姓ひらがな名不一致ガード・`_is_edit_dist_one` 高速化を実装し、`export_public_db()` の未解析 `pending` 行混入を修正。<br>3. **Cloudflare `< 25 MiB` 分割 & D1 10万件/日分割投入・`fundmesh.sibw.dev` 公開**: `seijishikin_donors.js` 重複除去（`10.08 MiB`, `42,070` 寄附者）・`Giin dist/`（9 ファイル `11.36 MiB`）を `main` マージし `https://giin.sibw.dev/` 反映確認（HTTP 200）。`FundMesh` を `sibw.dev` アカウント（`fundmesh.sibw.dev` カスタムドメイン・新 `fundmesh-db`）へ移行し、`20 MiB` 自動チャンク分割＋ローカル URL サニタイズにより **`12` 静的 JSON（`60.83 MB`、最大 `20.00 MiB`）**および `WITHOUT ROWID`＋4 インデックス＋MVP コア先行インターリーブ **1,170 SQL バッチ**（計 `1,744,046 writes`・全件完遂見込 **19 UTC 日**、R7: `orgs=12,905`, `nodes=230,223`, `edges=310,650`／R6: `orgs=426`, `nodes=6,775`, `edges=6,862`、実名漏洩 `0` 件）を出力してデプロイ。`seed_d1.py --remote` で Day 1 MVP コア（**`65/1170` バッチ・`94,345 rows_written < 100,000`・`meta_cnt=2`, `node_cnt=14,743`, `edge_cnt=16,211`**）を投入し、`https://fundmesh.sibw.dev/` および政党・団体・議員 `/neighbors` API の HTTP 200 応答を確認。`Giin` Gate 1〜4（182 テスト）および `FundMesh` Python `22/22`・Vitest `6/6`・`npm run build` 全合格。
- **背景・課題**: Drop 46〜64 で整備した OCR 精度向上基盤（ABR ジオコーダー・国税庁 586 万件索引・13 桁統合 `entity_id`・OpenVINO ハイブリッド推論・取り消し線検出）を用い、FundMesh v1.0 公開に向けて総務省および 47 都道府県の「国政政党・国会議員・国会議員関係政治団体」および寄附接続政治団体データを最新パイプラインで刷新する必要があった。全 `54,946` PDF を単一プロセス・全 22 様式で走査する従来の手順では計算コストが過大であり、13 桁 ID 列および全件データ格納により [`data/political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db)（`467.16 MB`）が GitHub 単一ファイル上限（`100 MB`）を超過するとともに、`seijishikin_donors.js` および `FundMesh` の静的 JSON スナップショット（`graph_R7_t2.json`, `search_R7_all.json`）が Cloudflare Pages / Workers Assets 単一ファイル上限（`25 MiB`）に達するため配信軽量化と自動分割が必須となった。また、本番初回 Stage 4 監査にて R6 公開件数の変動（期待 `441` → 実測 `448` 件）および 1 文字編集距離名寄せによる非現職／同姓別人誤紐づけが検出された。
- **技術的変更内容**:
  1. **公開 DB の Git 管理外化（`CR-RS-03` 一部完了）**: `.gitignore` に `data/political_funds_public.db` および `*.db-wal`/`*.db-shm` を追加し `git rm --cached data/political_funds_public.db` を実施（ローカル SSoT ファイルは保持）。
  2. **2 パス・9 様式・`その2` 0 円即スキップ・異常データ記録スキップ・マルチワーカー並列化（`pipeline/db.py`, `ov_backend.py`, `extractor.py`, `base_db.py`, `abr_geocoder.py`, `run_batch.py`）**: `pdf_files.is_zero_activity`・`page_jobs.structured_json` / `is_skipped` を追加し、`claim_next_pending_job(prefer_son2_first=True)` で物理 2 頁目 `その2` を先行 OCR して `income_current_year == 0` かつ `total_expense == 0` 時に同一ファイル残頁を一括 `is_skipped = 1` 化。`extract_page_raw(..., forms_mode='fundmesh')` で FundMesh 使用 9 様式（`その1/2/5/7/11/13/14/15/16`）以外の明細 OCR をスキップし、`structured_json` 保存によって二重 OCR を排除。`run_batch.py` で OpenVINO `NPU`＋`GPU.0`＋CPU 8 ワーカー並列処理に対応し、ABR タイムアウト／異常文字列を `data/private/irregular_records.jsonl` へ記録スキップする耐障害ガードを追加。
  3. **国会議員誤紐づけガード・7 区分統一・公開 R6 整合維持（`pipeline/master_etl.py`, `political_funds_db.py`, `scripts/run_phase1_refresh.py`）**: `master_etl.py` へ総務省 `SS20261127`/`SS20251128` `index_meta.json` 最優先照合、非現職ブラックリスト、政党・同姓ひらがな名矛盾ガード、地方公職除外、独立裏付け付き 1 文字編集距離／アナグラム照合、`_is_edit_dist_one` 高速化、`aliases_norm`・`donor_cache`・`alias_cache` 事前ロードを実装し、`form_01_cover` 由来の正規 7 区分（`Track [DP-Pref-Org-Category]` `CR-PC-01`/`02` 完了）へ全団体を統一。`export_public_db()` の `reports` 抽出を解析／検算済行のみへ限定し、未解析 R6 `pending` 行の混入を防止。`run_phase1_refresh.py` に `--stage4-only` 再同期モードを追加。
  4. **Cloudflare `25 MiB` 上限対応 & `FundMesh` 自動分割同期 & `fundmesh.sibw.dev` 移行・MVP 先行 D1 分割シード（`political_funds_db.py`, `app.js`, `FundMesh/index.html`, `FundMesh/wrangler.jsonc`, `FundMesh/migrations/0001_init.sql`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/seed_d1.py`, `FundMesh/src/lib/api.ts`）**: `export_donors_js()` の重複配列を廃止して `seijishikin_donors.js` を `10.08 MiB` へ削減し、`app.js` を対応。`FundMesh` を `sibw.dev` アカウント（カスタムドメイン `https://fundmesh.sibw.dev/`・新規 `fundmesh-db`）へ移行し、`write_static_snapshots(..., max_chunk_bytes=20 MiB)`（25 MiB Fail-Fast 検査・UTF-8 バイト予算分割・`_safe_http_url`）と `api.ts` の並列チャンク結合を実装。さらに `0001_init.sql` を `WITHOUT ROWID`＋4 インデックスへ最適化、`write_sql_batches(batch_size=500, mvp_write_budget=88000)` を自己完結 MVP コア（政党・全国会議員・関連/主要政治団体＋所属＋主要資金フロー）先頭＆残余 `2,500` エッジ単位ノード/エッジ交互出力（`1,170` バッチ・計 `1,744,046 rows_written`）へ再編し、`seed_d1.py` へ `rows_written` 実績監視＋`95,000 writes/日` 自動停止＆`.remote_seed_state.json` レジューム機能を実装。
- **定量成果（本番 Phase 1 完了・`main` マージ・`giin.sibw.dev` / `fundmesh.sibw.dev` 本番公開・Day 1 MVP 投入完了）**:
  - **Stage 1〜3 本番 2-Pass バッチ**: `54,946` PDF インベントリから Pass 1 コア `13,008` PDF＋Pass 2 寄附接続団体 `2,296` PDF の計 **`15,304` PDF / `220,713` 頁を `error = 0` 件で完了**（`skipped=48,164`, `zero_files=890`, `irregular_records.jsonl=12,373` 件記録）。
  - **Stage 4 統合マスター DB 監査**: `private.db` `531.93 MB`（`R6=672`, `R7=13,899`, `organizations=14,122`・正規 7 区分外 `0` 件）、`public.db` **`467.16 MB`**（`R6=441`, `R7=13,899`, `organizations=14,003`・**正規 7 区分外 `0` 件**, `politician_links=1,688` [R7] / `2,129` [計], `income_details=463,904`, `expense_details=392,212`, `entities=232,771`）。
  - **`Giin` 配信・品質ゲート**: [`seijishikin_donors.js`](file:///d:/dev/Giin/seijishikin_donors.js) **`10.08 MiB`**（`42,070` 寄附者 / `45,036` 件）、`dist/` 全 9 ファイル合計 `11.36 MiB`（全件 `< 25 MiB`）。`testing/run_test_suite.py`（**Gate 1〜4**・全 `5,970` `.py` 構文・22 テスト 計 `182` 件、`test_political_funds_db` スキップなし `8/8`、Node.js UI テスト 3 本）全合格、`main` マージ後 [`https://giin.sibw.dev/`](https://giin.sibw.dev/) HTTP 200 確認。
  - **`FundMesh` 同期・`fundmesh.sibw.dev` 公開 & Day 1 MVP シード**: R7 `orgs=12,905, nodes=230,223, edges=310,650`, R6 `orgs=426, nodes=6,775, edges=6,862`。`public/data/`・`dist/data/` 全 12 ファイル（`60.83 MB`, 最大 `search_R7_all_p1.json` **`20.00 MiB < 25.00 MiB`**）、`individual` `149,640` 件実名漏洩 `0` 件、Python 単体 `22/22`・Vitest `6/6`・`npm run build`（`1.95s`）全合格。[`https://fundmesh.sibw.dev/`](https://fundmesh.sibw.dev/) デプロイ後、Day 1 MVP シード **`65/1170` バッチ（`94,345 rows_written` < `100,000`/日・`meta_cnt=2`, `node_cnt=14,743`, `edge_cnt=16,211`）**を完了し、`party:自民`（`400` 接続）・`自由民主党本部`（`55` フロー）・`pol:374`（`5` 接続）の実 API HTTP 200 応答を確認（全件完遂まで計約 19 UTC 日、残 `1,105` バッチは `npm run d1:seed:remote` で毎日自動再開）。

### 【Drop 65】Cloudflare Pages (`https://giin.sibw.dev/`) 独自サブドメイン公開対応 & 寄附先参照タブ非表示化（2026-12-10）
- **主な変更対象**: `_headers` (新規), `scripts/build_pages_dist.py` (新規), `.gitignore`, `index.html`, `style.css`, `app.js`, `functions/_middleware.js`, `scripts/generate_ogp_image.py`, `ogp.png`, `testing/test_render_runtime.js`, `testing/run_test_suite.py`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **Cloudflare Pages 25 MiB 上限対策 (`scripts/build_pages_dist.py`)**: 84.71 MiB の `data/political_funds_public.db` 等を公開対象から除外し、Web 公開必須 9 ファイル（合計 `5.26 MiB`・最大 `seijishikin_donors.js` `3.98 MiB < 25 MiB`）のみを `dist/` へコピー・サイズ検査するビルドスクリプトを新設（`.gitignore` へ `dist/` 追加）。<br>2. **`giin.sibw.dev` 統一・`*.pages.dev` 検索除外・ポータル導線**: `index.html`（`canonical`, `og:url`, `og:image`, `twitter:image`）、`app.js`、`ogp.png` を `https://giin.sibw.dev/` 基準へ統一し、`_headers`（`https://:project.pages.dev/*`）および `functions/_middleware.js` 双方で `*.pages.dev` に対して `X-Robots-Tag: noindex, nofollow` を付与。フッターにポータル `https://sibw.dev` 導線を追加し、PMHub リンクを `https://pmhub.sibw.dev/` へ更新。<br>3. **「寄附者（個人・団体）別 寄附先参照」タブ非表示化**: `#tab-btn-donor-lookup` を `hidden` 化（`.data-tab-btn[hidden]` CSS 非表示・`app.js` 3タブ限定・`?donor=` モーダル復元抑止・ミドルウェア `donor-lookup` 分岐削除）。`run_test_suite.py`（Gate 1〜4）全合格および本番 `https://giin.sibw.dev/` 疎通確認。
- **内容**: Cloudflare Pages 独自の `https://giin.sibw.dev/` 運用に向けて 25 MiB 上限対策ビルド [`scripts/build_pages_dist.py`](file:///d:/dev/Giin/scripts/build_pages_dist.py) を新設し、`_headers` および `functions/_middleware.js` による `*.pages.dev` 検索インデックス除外（`X-Robots-Tag: noindex, nofollow`）、OGP / canonical URL の `giin.sibw.dev` 統一、フッターのポータル `https://sibw.dev` 導線追加、および「寄附者別 寄附先参照」タブ（`#tab-btn-donor-lookup`）の非表示化を実施。`run_test_suite.py`（Gate 1〜4）全合格および本番疎通確認完了。

### 【Drop 64】ABR 投入前 OCR 誤読補正フック（`correct_address_ocr_errors`）7系統拡充 & 誤爆防止ガード（2026-12-07）
- **主な変更対象**: `pipeline/cleansing/address.py`, `testing/test_cleansing.py`, `docs/legacy_rule_based_address_logic.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **実データ実測に基づく 7 系統拡充（`address.py`）**: ルールベース推測を一切復活させず、①先頭ラベル・隣接列金額日付（`847,567R7/l1/10`）・先頭記号・付着1漢字除去、②`ビ)V`/`ビノレ`→`ビル` 補正＆非対称括弧・`~` 除去（`_strip_unbalanced_parens`: 正常対括弧 `(電気工事組合内)` は維持）、③衆参議員会館番地前置、④`東凩都`/`東尽都`/`北海道市` 補正、⑤47都道府県一意29接尾辞＋条件付`都`復元および曖昧8接尾辞（`川県`/`島県`等）の破損接頭辞除去→ABR委譲、⑥`十代出区`/`文頁区`/`新宿正`/`横浜行`/`戸塚又`/`徳島円`/`福井テ`/`山口戸`/`取行`/`頁かがわ`・一意1文字欠落自治体復元（`央区`/`田区`/`地行`/`妙円寺`/`大正区`/`二又町`/`京都市` 明示除外）、⑦`丁日`→`丁目`・`ト`→`1-` 補正（石川県イロハ地番除外）＆未解決文字列での `_normalize_banchi`（`千→1000`）抑止を実装。<br>2. **定量成果**: ライブ ABR（Port `8013`）実測にて `standard60`（ユニーク `1,094` 件 / `2,624` 行）の都道府県解決 **`1,036 → 1,065 / 1,094 (94.7% → 97.3%)`**・市区町村解決 **`1,028 → 1,065 / 1,094 (94.0% → 97.3%)`**（全行 `2,556 / 2,624 [97.4%]`, 発火 `49` 件, **退行 `0` 件**）を達成。`political_funds_private.db` `income_details` の従来 `'不明'`（`977` 種 / `1,569` 行）では **`524 / 977` 種 (`53.6%`) / `1,077 / 1,569` 行 (`68.6%`)** を都道府県解決。`quick20`（20件/228頁/`490.99s`）は Drop 63 比 **`improved=0, regressed=0`**（`all5=95.0%`, `form_15` では `台場2-3-3サントリーリー)Vド` を `None→東京都` 救済し `'1'..'4'` 誤一致4件を抑止）。`test_cleansing.py` 8/8 および `testing/run_test_suite.py`（Gate 1〜4・`5,968` `.py` 構文・`21` テスト計 `179` 件）全合格。
- **背景・課題**: Drop 63 で導入した最小 `correct_address_ocr_errors()`（3規則）の状態で実 PDF 住所（`standard60` ユニーク `1,094` 件および `political_funds_private.db` `93,433` 件）をライブ ABR へ投入した結果、表左罫線による都道府県・市区町村の先頭 1〜2 文字欠落、非対称括弧 `)` / `~` による ABR パーサーの `unknown` 化、市区町村漢字の OCR 誤読、議員会館の所在地略記、および未解決文字列での `_normalize_banchi()` による `千→1000` 誤変換が残存していた。
- **技術的変更内容**:
  1. **[`pipeline/cleansing/address.py`](file:///d:/dev/Giin/pipeline/cleansing/address.py)**: `correct_address_ocr_errors()` を 7 系統へ拡充し（①先頭ラベル・隣接列金額日付・記号・付着1漢字除去、②ビル名誤読 `ビ)V`/`ビノレ` 修正と対括弧維持型の非対称 `(`/`)`/`~` 除去、③衆参議員会館番地前置、④`東凩都`/`東尽都`/`北海道市` 補正、⑤47都道府県一意29接尾辞＋条件付`都`復元と曖昧8接尾辞除去→ABR委譲、⑥`十代出区`/`文頁区`/`新宿正`/`横浜行`/`戸塚又`/`徳島円`/`福井テ`/`山口戸`/`取行`/`頁かがわ` 等と ABR 全 1,892 市区町村で一意な先頭1文字欠落復元、⑦`丁日`→`丁目`・石川県イロハ除外付き `ト`→`1-` 補正）、さらに `clean_address()` で未解決文字列に対する `_normalize_banchi()` 非適用ガードを追加。
  2. **[`testing/test_cleansing.py`](file:///d:/dev/Giin/testing/test_cleansing.py) / [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md)**: 7 系統正例および実在地名（`地行`/`高円寺`/`妙円寺`/`大正区`/`二又町`/石川県 `湯谷町ト185`/`京都市`/`央区`/`田区`）・正常対括弧・`千→1000` 非変換の回帰テスト（`test_drop64_pre_abr_ocr_error_corrections_and_false_positive_guards`）を追加し、アーカイブ文書第5章に設計比較を追記。
- **定量成果**: ライブ ABR 評価にて `standard60`（`1,094` 種 / `2,624` 行）の都道府県解決率が `1,036→1,065/1,094 (94.7%→97.3%)`、市区町村解決率が `1,028→1,065/1,094 (94.0%→97.3%)`（全行 `97.4%`、発火 `49` 件、**退行 `0` 件**）へ上昇。`income_details` 従来 `'不明'` 住所 `977` 種（`1,569` 行）では **`524/977` 種（`53.6%`）・`1,077/1,569` 行（`68.6%`）** を解決。`quick20`（`490.99s`）は Drop 63 比 `improved=0, regressed=0`、`run_test_suite.py`（Gate 1〜4・`5,968` `.py`・`21` テスト計 `179` 件）全合格。

### 【Drop 63】Track [Political-Funds-OCR-Quality] 完了: デジタル庁 ABR ジオコーダー (`mt_town_all.csv.zip`) 本番一本化・FundMesh 連動自動起動・OCR誤読補正フック・全フォールバック廃止 Fail-Fast 化 (`CR-OQ-08`)（2026-12-07）
- **主な変更対象**: `docs/legacy_rule_based_address_logic.md` (新規), `scripts/build_abr_db_from_mt_town.mjs` (新規), `scripts/start_abr_server.py` (新規), `start_abr.bat` (新規), `pipeline/cleansing/abr_geocoder.py`, `pipeline/cleansing/address.py`, `pipeline/cleansing/loader.py`, `pipeline/cleansing/dictionaries/admin_areas.json` (削除), `pipeline/base_db.py`, `pipeline/master_etl.py`, `pipeline/extractor.py`, `pipeline/entity_id/resolver.py`, `political_funds_db.py`, `run_batch.py`, `scripts/eval_base_db_benchmark.py`, `testing/`, `FundMesh/scripts/ensure_abr_server.py` (新規), `FundMesh/start.bat`, `FundMesh/package.json`, `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/seed_d1.py`, `Orchestration/ports.json`, `Orchestration/port_manager.py`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **ローカル閉域 ABR (`mt_town_all.csv.zip`) 構築 & 連動起動**: `D:\dev\Giin\data\private\mt_town_all.csv.zip` (`11,548,614 bytes`) から公式 `@digital-go-jp/abr-geocoder` (`v2.3.1` + Node `v22.23.5`) DB・54 Trie キャッシュを完全オフライン構築（**47都道府県 / 1,892市区町村 / 727,405町字 / `194.24s`**）。Port **`8013`** (`AbrGeocoder`) へ登録し、`FundMesh` (`start.bat`, `npm run dev/preview`) 起動時に事前自動起動＋未起動時即時停止を統合。<br>2. **OCR誤読補正フック・既存ロジックアーカイブ・ルールベース廃止**: 削除前のルールベースロジック・`admin_areas.json` 規模（1,955市区町村・897一意町名）を [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md) に記録。ABR 前段に専用フック [`correct_address_ocr_errors()`](file:///d:/dev/Giin/pipeline/cleansing/address.py)（最小実装：`東京部`→`東京都`・`大阪行`→`大阪府`・`京都行`→`京都府`）を新設し、都道府県/市区町村アンカー欠落の町名単独誤爆（`花園町1-1` / `中央通り`）を防ぐ `_has_admin_anchor_in_input` ガードを `AbrGeocoderResolver.resolve()` に配備した上で `DefaultAdminAddressResolver` と `admin_areas.json` を完全削除。<br>3. **全ローカルサービス/マスタ横断 Fail-Fast 化 & 定量検証**: ABR ほか必須8対象（辞書 loader / DEIM・PARSEQ ONNX / NTA索引・政党シード / `data.js` / `pages.csv` / Base DB・`political_funds_public.db` / `entity_id` 列 / FundMesh SSoT・`manifest.json`）で暗黙フォールバックを撤廃し `RequiredResourceUnavailableError` 等で即時停止。ライブ ABR 経由 `quick20`（20件/228頁/`544.41s`）で **`all5=95.0%`・`org_name=100.0%`・`その2↔その7=100.0%`（Drop 62 比 `improved=0, regressed=0`）**、`abr_cache_v2` `375/389 (96.4%)` 解決、`form_07` 住所記載行 **`22/22` (100%)**・`form_05` `10/10`・`form_14` `58/60`・`form_15` `199/216`・`form_01` `13/20` を確認（`quick20` 後追加の `_has_admin_anchor_in_input` により曖昧9件を `'不明'` へ安全戻し）。`run_test_suite.py`（**Gate 1〜4**・全 **5,968** Python ファイル・21テスト計 **178** 件）および `FundMesh` Python **18/18**・Vitest **5/5**・`vite build` 0エラーに完全合格（本Dropをもって `Track [Political-Funds-OCR-Quality]` 全 `CR-OQ-01`〜`12` 完了）。
- **背景・課題**: Drop 62 まで住所正規化は国税庁索引由来の暫定ルールベース辞書（`DefaultAdminAddressResolver` / `admin_areas.json`）へフォールバックする構成であり、デジタル庁アドレス・ベース・レジストリ（`@digital-go-jp/abr-geocoder` ＋ `mt_town_all.csv.zip`）の厳密な町字階層照合との乖離や、ABR/NTA/ONNX/DB 等ローカル必須サービス・マスタ欠損時に暗黙フォールバックして気づかず不完全データで継続するリスクが課題であった。
- **技術的変更内容**:
  1. **ローカル閉域 ABR 環境構築 & `FundMesh` 連動自動起動**: `D:\dev\Giin\data\private\abr_geocoder\runtime\` へポータブル Node.js `v22.23.5` + `@digital-go-jp/abr-geocoder@2.3.1` を閉域配備し、[`scripts/build_abr_db_from_mt_town.mjs`](file:///d:/dev/Giin/scripts/build_abr_db_from_mt_town.mjs) によりローカル [`data/private/mt_town_all.csv.zip`](file:///d:/dev/Giin/data/private/mt_town_all.csv.zip)（`11,548,614 bytes`）のみから `common.sqlite`（**47都道府県・1,892市区町村・727,405町字**）＋54 Trie キャッシュを完全オフライン生成。`Orchestration/ports.json` に `AbrGeocoder`（Port `8013`）を登録し、[`scripts/start_abr_server.py`](file:///d:/dev/Giin/scripts/start_abr_server.py)・[`start_abr.bat`](file:///d:/dev/Giin/start_abr.bat)・[`FundMesh/scripts/ensure_abr_server.py`](file:///d:/dev/FundMesh/scripts/ensure_abr_server.py) 経由で `FundMesh` 起動時（`start.bat`, `npm run dev/preview`）に自動共起動（未準備時は即時エラー停止）。
  2. **OCR誤読補正フック新設・既存ロジックアーカイブ・ルールベース全面廃止**: 削除前の `DefaultAdminAddressResolver` / `admin_areas.json` 仕様・比較用 `git show dcc4e5f` コマンドを [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md) に保存。[`pipeline/cleansing/address.py`](file:///d:/dev/Giin/pipeline/cleansing/address.py) へ ABR 前段フック [`correct_address_ocr_errors()`](file:///d:/dev/Giin/pipeline/cleansing/address.py)（初期最小実装：`東京部`→`東京都`・`大阪行`→`大阪府`・`京都行`→`京都府`）を新設。[`pipeline/cleansing/abr_geocoder.py`](file:///d:/dev/Giin/pipeline/cleansing/abr_geocoder.py) を v2.3.1 JSON・`abr_cache_v2`・`preflight_check()`・町名単独誤爆防止 `_has_admin_anchor_in_input`（入力に都道府県名・市区町村/郡名のいずれも存在しない場合 `不明` とするガード）へ全面刷新し、`DefaultAdminAddressResolver` と `admin_areas.json` を完全削除。
  3. **横断 Fail-Fast 徹底**: ABR・辞書ローダ・DEIM/PARSEQ ONNX・NTA 586万件索引・政党シード・`data.js`/`pages.csv`・Base DB/`political_funds_public.db`・`entity_id` 列チェック・`FundMesh` SSoT/`manifest.json` の全暗黙フォールバックを廃止し、欠損・異常時は即時例外送出・終了コード 1 で停止する構成へ統一。
- **定量成果**: ライブ ABR（Port `8013`）接続状態での `quick20` ベンチマーク（20件/228頁/`544.41s`）にて **`その2` 5項目全一致 `95.0%`・`その1` 団体名 `100.0%`・`その2↔その7=100.0%`・Drop 62 比 `improved=0, regressed=0`** を達成（`_has_admin_anchor_in_input` により380件中9件の町名単独誤認のみ抑止）。`testing/run_test_suite.py`（Gate 1〜4・全 5,968 Python ファイル・21テスト 178件）および `FundMesh` Python `18/18`・Vitest `5/5`・`npm run build` すべて合格（本 Drop 完了により `Track [Political-Funds-OCR-Quality]` は全 CR 完了につき構想・詳細からアーカイブへ移行）。

### 【Drop 62】Track [Political-Funds-OCR-Quality]: FundMesh 表示項目特化 OCR・構造抽出・名寄せ精度向上 (`CR-OQ-12`)（2026-12-07）
- **主な変更対象**: `pipeline/cleansing/dictionaries/admin_areas.json`, `pipeline/cleansing/dictionaries/ocr_misreads.json`, `pipeline/cleansing/address.py`, `pipeline/cleansing/name.py`, `pipeline/extractor.py`, `pipeline/forms.py`, `pipeline/postprocess.py`, `pipeline/base_db.py`, `pipeline/master_etl.py`, `political_funds_db.py`, `testing/test_cleansing.py`, `testing/test_base_db.py`, `testing/test_master_etl.py`, `Drops.md`
- **到達成果・定量数値**: 1. **対象切り分け (`docs/fundmesh_data_lineage_matrix.xlsx`)**: 4シート（画面表示45項目・D1カラム39列・22様式採用状況・個人情報フィルタ）に基づき FundMesh 画面表示項目（`その1/2/5/7/11/13/14/15/16` の主要項目）に特化して6項目の改善を実施（`その3/4/6/8/9/10/12/17〜20/1015/1016`・非公開詳細は変更対象外・非退行維持）。<br>2. **6項目の改善実装**: ①国税庁索引由来の全国 **1,955** 市区町村郡・**897** 一意町村・同名異県2市（`伊達市`, `府中市`）辞書構築＋`大阪行`/`東京部` 補正＋Base DB / Master DB 共通解決（`hint_prefecture` 付）、②`その1` 表紙の隣接セル・余白チェック枠検出・チェック記号（`回図◇四☒`）追加・セル内改行保持・2行分割 `diet_candidate_name`/`fund_mgmt_notifier_name` 抽出・構造的 `is_fund_mgmt_org` 推論・`member_name_db` 異体字/通称含む1文字編集距離唯一一致＆4文字唯一アナグラム照合＆`政党の支部` 優先判定、③明細 `extract_detail_header_text`・3択併記ヘッダ一意丸印ガード・ページ連続伝播＋総括表残額セクション部分和ソルバ、④明細 `date_suffix`/先頭罫線ノイズ `'1'` による右列ズレ抑止・`_clean_field_tail` 末尾記号除去・2行店舗名時の住所欄自動復帰、⑤`(樹`/`(梱`/`昧JR...` 補正・法人/労組/ホテル/研究機関キーワード拡充・法人/政治団体ページの `is_org` 強制と個人職業欄クリア、⑥総括表末尾4〜5桁セル内罫線 `'1'` 除去3桁候補（`'317 3 1'→'373'`）追加。<br>3. **定量検証**: `quick20`（20件/228頁）で **`その2` 5項目全一致 `90.0%→95.0%`**・`その13` 支出総額 `85.0%→90.0%`（`improved=7, regressed=0`）。`standard60`（60件/872頁）で **`その2` 5項目全一致 `93.3%→96.7% (58/60)`**・`income_current_year 95.0%→98.3%`・`total_expense 96.7%→98.3%`・`その2↔その7 96.7%→98.3%`・`その13 78.3%→80.0%`（**`improved=11, regressed=0`**）。`drop60_master_etl` 比 `drop62_master_etl`（隔離同期）では、**関連議員 GT 一致 `10/23 (43.5%) → 21/23 (91.3%)`**、**収入都道府県判明 `192/298 (64.4%) → 298/300 (99.3%)`**、**法人/政治団体の個人(`P`/個人)誤分類 `73 → 0` 件**、**非個人職業欄混入 `31 → 0` 件**、支出明細 `その14` 3費目（639/329/60）・`その15` 6費目（841/161/94/86/24/4）分化、日付ノイズ `payee_name` `9 → 3` 件、`FundMesh` `build_graph_for_year("R7")` 正常生成（`1,194` ノード / `1,381` エッジ / 公開DB詳細住所列 `0` 件）を確認。`run_test_suite.py`（**Gate 1〜4**・全 **5,967** Python ファイル・21テスト計 **177** 件）および `FundMesh/scripts/test_export_from_giin.py`（**15/15**）全合格。

### 【Drop 61】Track [FM-Public-Launch]: FundMesh 13桁統合 `entity_id` 収支横断ノード統合 & `is_other_aggregate` 集計順修正 (`CR-FM-11`)（2026-12-07）
- **主な変更対象**: `d:\dev\FundMesh\scripts\export_from_giin.py`, `d:\dev\FundMesh\scripts\test_export_from_giin.py`, `Drops.md`
- **到達成果・定量数値**: 1. **13桁統合 `entity_id` による収支横断名寄せ統合 (`export_from_giin.py`)**: `_table_columns` 動的検査による旧スキーマ後方互換を維持しつつ、`entity_id_aliases` / `entities.merged_into_id` の循環安全推移解決（`_resolve_eid`）と `active_org_by_eid`（`organizations.entity_id -> canon_oid`）を実装。報告政治団体の `entity_id` 一致時は収支とも既存 `org:{oid}` へ直接エッジ接続（`total_in`/`total_out` 非重複加算）し、外部法人・団体・個人は収入・支出共通プレフィックス（`corp:{eid}` / `extorg:{eid}` / `indiv:{eid}`）へ統一して両面法人の中央列自動配置と `--target public` 時全個人匿名ラベル維持（`ensure_node` 安全補完付）を実装。<br>2. **`is_other_aggregate = 1` 集計順修正 (`export_from_giin.py`)**: `if er['is_other_aggregate']: continue` を `itemized_exp += amt` の直前へ移動し、`rem_exp = max(0, om['eff_exp'] - itemized_exp)` から D1 用 `other_exp:{oid}` ノード・エッジを生成（静的 JSON からの除外仕様は維持）。<br>3. **定量検証**: `test_export_from_giin.py` **15/15 合格**（既存 11 件＋新規 `EntityIdUnificationTest` 4 件）、`npm test`（Vitest **5/5**）、`npm run build`（`tsc -b && vite build` 0 エラー）をすべて通過。Drop 60 隔離ドライラン DB（`standard60` 60 団体）実測で `corp: 570 → 496 (-74ノード統合)`・`dual_corp: 1`・`other_expense: 0 → 48`・個人非匿名 `0` 件を確認し、現行本番 `data/political_funds_public.db`（R7: `org_count=6,155`, `node_count=104,959`, `edge_count=121,633`）でも後方互換・エラー 0 件を確認。

### 【Drop 60】Track [DP-Base-DB-Architecture] 完了: 基本DB→統合マスターDB ETL・13桁ID連動・2層匿名化・2行ヘッダCSV (`CR-BD-03`)（2026-12-07）
- **主な変更対象**: `pipeline/master_etl.py` (新規), `pipeline/base_db.py`, `pipeline/forms.py`, `pipeline/validator.py`, `pipeline/db.py`, `political_funds_db.py`, `run_batch.py`, `testing/test_master_etl.py` (新規), `testing/test_political_funds_db.py`, `Drops.md`
- **到達成果・定量数値**: 1. **上流カテゴリ補完 & `org_entity_id` 連携 (`db.py`, `validator.py`, `forms.py`, `base_db.py`)**: `extracted_rows.page_category` の追加保存、`classify_detail_page_category` による頁ヘッダ区分判定、`_reconcile_report_cross_forms` による単一残差費目自動付与、および `form_01_cover.org_entity_id` / `base_reports.org_entity_id` の 13 桁統合 ID 登録・確定を実装。<br>2. **基本DB → 統合マスターDB 2層ETL (`master_etl.py`, `political_funds_db.py`, `run_batch.py`)**: `sync_base_db_to_master_db` を新設し、`is_active=1` かつ分冊完遂・未完了 0 頁ゲート、既存他年度（R6 等）非破壊共存、7 区分正規化（入口ラベル禁止）、`entities` / `entity_id_aliases` 同期・`resolve_entity_id()` 13 桁推移解決＋議員 `M` ID 付与、`form_05`+`07`+`11` 収入詳細、`form_14`+`15`+`16` 支出詳細＋グループ/総計予算上限付き `is_other_aggregate=1` 差額補完（`item_category IS NULL` 明細との二重計上抑止）、`recipient_org_id` 連結、`seijishikin_donors.js` 出力、および `export_public_db`（秘密 4 列物理除外・個人 `office_address` 空文字）を統合。あわせて `political_funds_db.py` の `export_db_to_csv` を 2 行ヘッダ＋`NULL`/`0` 明示仕様へ統一し、`--sync-from-base-db`・`run_batch.py --master-private-db / --master-public-db` CLI を実装（これをもって `Track [DP-Base-DB-Architecture]` 全 7 CR が完了）。<br>3. **定量検証**: 単体・結合テスト `test_master_etl.py`（**3/3**）・`test_political_funds_db.py`（**8/8**）・`test_base_db.py`（**18/18**）・`test_pipeline_batch.py`（**18/18**）および `testing/run_test_suite.py`（**Gate 1〜4 全合格**、Gate 2 全 `5,967` Python ファイル構文検査・21 テストファイル・**174 件**合格）を通過。`standard60`（60 件・隔離ディレクトリ）ドライランで **`reports_synced = 60/60`・`v_base_report_summary` 5 項目全一致 `60/60`（不一致 0 件）**、個人情報除外 4 列残存 `0` 件・個人/集約 `office_address` `0` 件、厳格日付違反 `0` 件、非正金額 `0` 件、不正団体区分 `0` 件、`verified_status`（`exact: 55, partial: 5`）、支出総額一致 `51/60`、`public.db` 7 分析ビュー全件応答・2 行ヘッダ CSV 21 ファイル（`NULL` 7,345 セル / `0` 5,416 セル）を確認（既存 `data/political_funds_public.db` 非改変）。

### 【Drop 59】Track [Political-Funds-OCR-Quality]: 取り消し訂正線認識 & 非抹消段抽出機構 (`CR-OQ-11`)（2026-12-07）
- **主な変更対象**: `pipeline/extractor.py`, `pipeline/forms.py`, `pipeline/validator.py`, `scripts/eval_base_db_benchmark.py`, `data/strikethrough_gt_overrides.json`, `testing/test_pipeline_batch.py`, `testing/test_base_db.py`, `testing/test_eval_benchmark.py`, `Drops.md`
- **到達成果・定量数値**: 1. **単段セル非干渉・2段以上訂正セル限定抽出 (`extractor.py`)**: `_split_horizontal_text_bands` に癒着バンド分割を追加し、`NdlOcrEngine.recognize_cell` で `width>=48` かつ非単位テキスト2段以上（`_UNIT_ONLY_BAND_RE` 除外）・`compute_band_strikethrough_score`（`max_sc>=0.72` かつ `max_sc-min_sc>=0.22`）を満たす場合のみ抹消段へ `⟦STRIKE:...⟧` を付与（広幅テキスト折り返し末尾の狭小最終行誤検知ガード付）。`src=text` ページでも水平ベクトル罫線の文字貫通を検出し、`extract_page_raw` の `has_red_stamp` へ反映。<br>2. **非抹消段優先パース＆清潔セル保護 (`validator.py`, `forms.py`)**: `strip_strikethrough_tags` / `split_unstruck_and_struck` を導入し、非抹消段を主候補・抹消段を総括表フォールバック候補として分離。`_extract_digits_from_cell` 単一単位誤字 (`日`/`白`) 除去＋3桁分割ガード（`==3` 厳格化による `RID=30121` 保護）、`join_split_amount_cells` の先行3桁枠限定2セル円枠結合（`RID=3007` の `'9 5'\|'8'` 結合と `RID=43810`/`52347` 非退行の両立）、および明細訂正行の2行誤展開抑止を実装。<br>3. **定量結果**: 単体テスト **48/48 合格**・`testing/run_test_suite.py`（Gate 1〜4）全合格。Drop 58 比の標準DB GT 回帰評価で **`quick20`（20件/228頁・`533.38秒`）`improved=0, regressed=0`**、`standard60`（60件/872頁・`1938.25秒`）**`improved=1, regressed=0`**（`その2`5項目全一致 `93.3% [56/60]`、`その2↔その7` `96.7%`、`政治活動費↔その15` `91.7%`）を達成し、正常帳票の認識率非低下を確認。さらに `--gt-overrides`（[`strikethrough_gt_overrides.json`](file:///d:/dev/Giin/data/strikethrough_gt_overrides.json)）によるPDF原本訂正後GT評価では `quick20` **`その2` 5項目全一致 `95.0% (19/20)`**（`+5.0pt`）・`その13` 支出総額 `90.0%`（`improved=7, regressed=0`）、`standard60` **`その2` 5項目全一致 `96.7% (58/60)`**（`+3.34pt`）・`その13` 支出総額 `80.0%`（`+1.67pt`, `improved=12, regressed=0`）を記録（`RID=2922`, `RID=3007` の様式2・13訂正値一致を確認）。

### 【Drop 58】Track [DP-Base-DB-Architecture]: `その7`・`その15` 残差ギャップ解消 (`CR-BD-07`)（2026-12-07）
- **主な変更対象**: `pipeline/extractor.py`, `pipeline/forms.py`, `pipeline/base_db.py`, `testing/test_base_db.py`, `Drops.md`
- **到達成果・定量数値**: 1. **様式検出・2Dグリッド改善 (`extractor.py`, `forms.py`)**: `(そのI5)` OCR表記・`その13`見出し/分割`小計`セル結合を拡張し、`extractor.py`のOCR全グリッドタイトル判定・`base_db.py`全行ヒント再判定を追加。`src=text` 2Dグリッドの`anchor_cy`非ドリフト＋`y_tol`（`max(6.2, max*0.60)`）、`その15`単独日付優先・`/11/26`補完・`の頁の小叶`小計化・金額トークン`left_val`誤消費防止・0明細頁`そ今ロの他支計出`の`other_aggregate`確定を実装。<br>2. **金額正規化・ソルバー・様式間修復 (`forms.py`, `base_db.py`)**: `1円`ヘッダノイズ/`1 1`末尾`IndexError`/3桁枠誤分割2候補抑制（3箱百万枠/`百\d`のみ別候補）/`2. 5 7|5 4 0`/`3,0000, 000`単一候補化/`19,4 1 2|円370`・`1|12 0 0`抽出を整備。`その2`単一破損項目＆`m_clip`末尾ゼロ補完、`その13`アンカー内`political_expense_total`回復、`base_db.py`の差替重複頁抑止・`*1000`桁補正・`その7`頁なしゼロ補完・`form_13`部分配列回復を実装。<br>3. **定量結果**: `quick20`（20件/228頁・`493.03秒`）で **`その2↔その7` `100.0% (20/20)`**、**`政治活動費↔その15` `90.0% → 95.0% (19/20)`**、**`両方一致` `90.0% → 95.0% (19/20)`**、`その13`支出総額 `80.0% → 85.0%`（`improved=1, regressed=0`）。`standard60`（60件/872頁・`1777.47秒`）で **`その2↔その7` `81.67% → 96.67% (58/60)`**、**`政治活動費↔その15` `66.67% → 91.67% (55/60)`**、**`両方一致` `65.00% → 90.00% (54/60)`**、`その2`5項目全一致 `91.67% → 93.33% (56/60)`、`その13`支出総額 `73.33% → 78.33% (47/60)`、`v_base_report_summary` 支出総額 `95.00% → 96.67% (58/60)`（`improved=5, regressed=0`；総務省`exact` `その2↔その7` `100.0%` / `政治活動費↔その15` `93.33%`、都道府県 双方 `96.67%`）。`unittest`（46/46）および `run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 57】Track [DP-Base-DB-Architecture]: `その7`（寄附の内訳）・`その15`（政治活動費の内訳）明細抽出＆様式間突合是正 (`CR-BD-06`)（2026-12-06）
- **主な変更対象**: `pipeline/extractor.py`, `pipeline/validator.py`, `pipeline/forms.py`, `pipeline/base_db.py`, `scripts/eval_base_db_benchmark.py`, `testing/test_base_db.py`, `testing/test_eval_benchmark.py`, `Drops.md`
- **到達成果・定量数値**: 1. **表・OCR・グリッド前処理 (`extractor.py`)**: 薄罫線・破線行の復元（オリジナル右余白 `x_inset_right` は `23826 p2 r0` 検証に基づき維持）、取り消し線誤ドロップ解除、非チェックボックス様式含む `(cid:)`/`■` 破損テキストページの OCR 自動フォールバック、`src=text` 2Dグリッドの日付境界分割＆単語結合許容縮小（`14.0→7.5`）を実装。<br>2. **詳細明細・総括表パーサー (`forms.py`, `validator.py`)**: `゜`/`○` ゼロ記号・`35)608→35,608` 括弧補正・`3桁/日/。` サブカラム終端停止・1セル切れ端数 `m_clip` 復元、`other_aggregate` 分離計算と `この頁の小計` 部分和解決、結合セル多行展開（`_expand_merged_detail_rows`）、`(注)` 脚注スキャン遮断、`[金額][日付][支出先]` 分離、同一頁 `category_total` 突合、および `その13`/`その2都` 右列小計・見出し同居行誤ロック防止を実装。<br>3. **基本DB 様式間突合 & ベンチマーク拡張 (`base_db.py`, `eval_base_db_benchmark.py`)**: `_reconcile_report_cross_forms`（候補部分和での明細金額確定、`その2`/`その13` 未設定合計の小計/0補完、`CROSS_FORM_*_MISMATCH` 検証フラグ）と `son2_vs_son7_donation_match` / `son2_13_vs_son15_political_match` / `both_son7_son15_match` 指標を統合。<br>4. **定量結果**: `quick20`（20件/228頁・`474.64秒`）で Drop 56 比 `その2↔その7` **`40.0% (8/20) → 100.0% (20/20)`**、`政治活動費↔その15` **`30.0% (6/20) → 90.0% (18/20)`**、`両方一致` **`25.0% (5/20) → 90.0% (18/20)`**、`その13` 支出総額 `65.0% → 80.0%`、`v_base_report_summary` 支出総額 `90.0% → 95.0%`（**`improved=3`, `regressed=0`**）。`standard60`（60件/872頁・`1780.66秒`）で `その2` 5項目全一致 `91.7% (55/60)`、`その1` 団体名 `100.0% (60/60)`、`その2↔その7` **`81.7% (49/60)`**（都道府県 `90.0%`, 総務省exact `80.0%`）、`政治活動費↔その15` **`66.7% (40/60)`**（都道府県 `90.0%`, 総務省exact `60.0%`）を達成。`test_base_db.py`/`test_eval_benchmark.py`/`test_pipeline_batch.py`/`test_r7_pipeline.py` および `run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 56】Track [DP-Base-DB-Architecture]: 残課題一括対応 Step C（ダウンローダー正規化・ファイル名団体名正答化・`その17`/`その13`/`その20`/`その2`改修）（2026-12-06）
- **主な変更対象**: `download_seijishikin.py`, `build_r7_download_list.py`, `download_r7_reports.py`, `pipeline/base_db.py`, `pipeline/extractor.py`, `pipeline/forms.py`, `scripts/eval_base_db_benchmark.py`, `testing/test_r7_pipeline.py`, `testing/test_base_db.py`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **ダウンロード処理ファイル名正規化 & 団体名正答化**: `strip_pdf_noise` / `normalize_pdf_filename` を `download_seijishikin.py` / `build_r7_download_list.py` / `download_r7_reports.py`（`build_round_robin_queue`・`_download_one`・`sync_csv_download_flags`）へ統合し、保存・CSV同期時に末尾の `(PDF 83.6KB)` / `(PDF形式)` 等を自動除去。`base_db.py`・`eval_base_db_benchmark.py` で正規化ファイル名由来団体名を正答採用（兵庫 `(010735)` や分冊 `(その1)` は維持）。<br>2. **5領域の抽出・解決是正**: ①`その17` の `囚`/`図`/`IZ`/空欄判定＆双子列幅 `w*0.26`＋内枠ホール画素判定、②表紙 `16px` 空白分割・`会計責任者`ラベル拡張・ふりがな先頭補完、③`その13` `支上の総括表`/`潮収書等→1015`＆`src=text` 先行金額行ペアリング＆`v_base_report_summary` 統合支出参考指標追加、④`その20` `is_attachment` 保護＆末尾余白 `0` 確定・DP桁昇格条件厳格化、⑤`その2` `startswith` 接頭辞一致修復（`5225406→52254064`）を実装。<br>3. **ベンチマーク実測 (`quick20`: 20件 / 228頁・`484.61秒` / `2.125秒/頁`)**: **Drop 55 比 `improved = 13` / `regressed = 0`**、**Drop 54 比 `improved = 64` / `regressed = 0`**。`form_02_summary` 5項目全一致率 `85.0% → 90.0%`（総務省 exact `100.0%` [5/5], 都道府県 `100.0%` [10/10]）、`form_01_cover` 団体名一致 **`50.0% → 100.0%` (20/20)**（NULL率 `0.0%`、所在地 `100.0%`・代表者 `95.0%`・会計責任者 `90.0%`）、`form_13` 支出総額一致 `60.0% → 65.0%`（統合ビュー `v_base_report_summary` 支出総額一致 **`90.0%`** [18/20]）、`form_17` 有無確定 **`50.2% → 96.1%` (197/205)**、`form_20` 検出 **`85.0% → 100.0%` (20/20)**、未分類頁率 **`0.9% → 0.0%` (0/228)**。単体テスト 44/44 件・`run_test_suite.py`（Gate 1〜4）全合格。
- **背景・課題**: Drop 55 時点で残存していた `FORM17_HAS_ASSET_UNDECIDED` (`55%`)、`FORM01_ORG_NAME_MISMATCH` (`45%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`40%`)、`FORM20_NOT_DETECTED` (`15%`)、`UNCLASSIFIED_PAGES_PRESENT` (`10%`)、および `form_02_summary` 残余 3 件の課題を一括解消するとともに、保存ファイル名および団体名正答から末尾の `(PDF 83.6KB)` / `(PDF形式)` 等ノイズを除去し、ファイル名由来団体名を正答として統一する要件に対応した。
- **技術的変更内容**:
  1. **[`download_seijishikin.py`](file:///d:/dev/Giin/download_seijishikin.py) / [`build_r7_download_list.py`](file:///d:/dev/Giin/build_r7_download_list.py) / [`download_r7_reports.py`](file:///d:/dev/Giin/download_r7_reports.py)**: 半角・全角両対応の `strip_pdf_noise` / `normalize_pdf_filename` を共通実装し、PDF ダウンロード時（`_download_one`・`build_round_robin_queue`・`sync_csv_download_flags`・`run_crawler`）にファイル名・CSV 保存パスから `(PDF 83.6KB)`・`(PDF形式)`・`（ＰＤＦ形式 197キロバイト）` 等を自動除去するよう組み込み（兵庫県 `(010735)` や分冊 `(その1)` 等は保持）。
  2. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) / [`scripts/eval_base_db_benchmark.py`](file:///d:/dev/Giin/scripts/eval_base_db_benchmark.py)**: 構造化ファイル名から抽出した正規化団体名を `form_01_cover.org_name_raw` およびベンチマーク正解の基準値として採用。`resolve_report_page_forms` の `その20` 誤除外遮断・DP 単桁昇格順序ガード・末尾余白頁 `0` 分類を実装。`eval_base_db_benchmark.py` へ参考指標として `v_base_report_summary.total_expense` 統合支出総額一致率を追加。
  3. **[`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py) / [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)**: `その17` の `囚`/`図`/`IZ`/空欄対比と双子列幅 `w*0.26`＋内枠ホール画素比較、表紙左半面 16px 空白分割・`会計責任者` ラベル拡張・ふりがな先頭補完、`その13` `支上の総括表`/`潮収書等→1015`・2D X非重複行統合・先行金額行ペアリング、`その2` 接頭辞一致修復（`5225406→52254064`）を実装。
  4. **[`testing/test_r7_pipeline.py`](file:///d:/dev/Giin/testing/test_r7_pipeline.py) / [`testing/test_base_db.py`](file:///d:/dev/Giin/testing/test_base_db.py)**: PDF容量/形式ノイズ除去、ダウンロード先正規化リネーム、Step C 各パーサー・ソルバーの単体テストを追加。
- **定量成果**: `quick20`（20件 / 228頁 / `484.61秒`）にて Drop 55 比 **`improved = 13` / `regressed = 0`**、Drop 54 比 **`improved = 64` / `regressed = 0`**。`form_02_summary` 5項目全一致 `90.0%`、`form_01_cover` 団体名一致 `100.0%`、`form_13` 支出総額一致 `65.0%`（`v_base_report_summary` 統合 `90.0%`）、`form_17` 有無確定 `96.1%`、`form_20` 検出 `100.0%`、未分類頁 `0.0%`。単体テスト 44/44 件・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 55】Track [DP-Base-DB-Architecture]: 構造的抽出精度改善 Step B（昇順様式解決・2Dグリッド・表紙ROI・`その17`画素判定・会計恒等式ソルバー）（2026-12-06）
- **主な変更対象**: `pipeline/base_db.py`, `pipeline/forms.py`, `pipeline/extractor.py`, `pipeline/db.py`, `run_batch.py`, `testing/test_base_db.py`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **5項目の構造的抽出・解決改修**: ①`resolve_report_page_forms` による論理報告書（複数分冊連結対応）の先頭=`その1`固定・後続誤上書き遮断・`その1〜20`単調昇順解決＋`その20`宣誓書添付リスト誤除外修正、②`src=text` 用 `_build_2d_text_grid_from_plumber_page` 2D座標グリッド化＆デジタルテキスト優先維持、③表紙 `その1` 左半面ラベル縦罫線分割ROI＋`(ふりがな)`位置補完、④`その17` OpenCVセル黒画素密度 `有`/`無` 判定、⑤`その2`/`その13` 複数金額候補＋`_solve_single_field` / `reconcile_son13_with_summary2`（`0`保護・`その2`支出総額アンカー保持）を実装。<br>2. **ベンチマーク実測 (`quick20`: 20件 / 228頁・`481.18秒` / `2.11秒/頁`、Drop 54 ベースライン比較)**: 退行ゲート **`improved = 51` チェック / `regressed = 0`** 合格。`form_02_summary` 5項目全一致率 **`25.0% → 85.0%`**（17/20；総務省 exact `0.0% → 80.0%`、総務省 manual `0.0% → 60.0%`、都道府県 `50.0% → 100.0%`）、項目別 `carry_over_prev 75.0%→85.0%` / `income_current_year 70.0%→95.0%` / `total_income 45.0%→90.0%` / `total_expense 65.0%→95.0%` / `carry_over_next 60.0%→90.0%`。`form_01_cover` 団体名一致 **`15.0% → 50.0%`**（NULL率 `60.0% → 5.0%`）、`form_13` 支出総額一致 **`40.0% → 60.0%`**、`form_17` 有無確定 **`25.8% → 50.2%`**、`form_20` 検出 **`5.0% → 85.0%`**、未分類頁率 **`18.0% → 0.9%`**。単体テスト 33/33 件・`run_test_suite.py`（Gate 1〜4）全合格。
- **背景・課題**: Drop 54 の自動採点ベンチマーク（`quick20`: 20件 / 228頁）において、`FORM20_NOT_DETECTED` (`95%`)、`UNCLASSIFIED_PAGES_PRESENT` (`95%`)、`FORM17_HAS_ASSET_UNDECIDED` (`65%`)、`FORM01_ORG_NAME_NULL` (`60%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`60%`)、`FORM02_DIGIT_SCALE_OR_BORDER` (`45%`) の 6 項目が上位失敗要因として特定され、個別チューニングではなく文書構造・表座標・会計制約に基づく一括改善（Step B）が必要であった。
- **技術的変更内容**:
  1. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) / [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py) / [`run_batch.py`](file:///d:/dev/Giin/run_batch.py)**: `page_jobs` へ `detected_form_no` / `is_attachment` を非破壊追加し、分冊メタデータ解析（`（１／４）〔...〕`, `(その1) (PDF ...)`, `_1/_2` 識別および兵庫県 6 桁識別子 `(011025)` 保持）と `resolve_report_page_forms`（先頭頁=`その1` 固定・後続頁での表紙誤上書き禁止・`その1〜20` 単調昇順 DP・`15` 以降の `7→17` 補正・跨ページ明細継続伝播）を実装。
  2. **[`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py)**: `その20` 宣誓書の添付書類チェックリスト内文言（「政治資金監査報告書」）による誤除外を解消し、テキスト埋め込み PDF 向け `_build_2d_text_grid_from_plumber_page`（X/Y 座標投影グリッド化＋デジタルテキスト保持）、表紙 `その1` 左半面の縦罫線（`label_div_x`）項目/値分割 ROI、および `その17` OpenCV セル黒画素密度判定（`_inspect_son17_asset_hints`）を実装。
  3. **[`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)**: `extract_row_amount_candidates` による複数金額候補生成（3桁区切り枠外桁切り捨て・二重線消去候補・分割セル枠線 `'1'`/`'11'`/`'111'`/`'○○○'`・収入区分小計和）と、`reconcile_son2_with_identities` / `reconcile_son13_with_summary2`（明示 `0` 非上書き・接尾辞桁欠落修復優先・タイ時非変更・`その2` 支出総額アンカー保持）、表紙 `(ふりがな)` 位置フォールバックを実装。
  4. **[`testing/test_base_db.py`](file:///d:/dev/Giin/testing/test_base_db.py)**: 分冊連結＆昇順シーケンス・`その20` 非除外・複数候補恒等式ソルバー・`その17` 画素判定・`0` 非上書き＆`その13` アンカー保護の各単体テストを追加（計 14 件合格）。
- **定量成果**: `quick20`（20件 / 228頁 / `481.18秒`）にて Drop 54 ベースライン比 **`improved = 51` チェック / `regressed = 0`** で退行ゲート合格。`form_02_summary` 5項目全一致 `25.0% → 85.0%`、`form_01_cover` 団体名一致 `15.0% → 50.0%`（NULL率 `60.0% → 5.0%`）、`form_13` 支出総額一致 `40.0% → 60.0%`、`form_17` 有無確定率 `25.8% → 50.2%`、`form_20` 検出率 `5.0% → 85.0%`、未分類頁率 `18.0% → 0.9%`。`testing/run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 54】Track [Political-Funds-OCR-Quality]: 既存R7検算確定データ（693件）活用 自動採点ベンチマーク＆パレート分析・退行検知ハーネス (`CR-OQ-10`)（2026-12-06）
- **主な変更対象**: `scripts/eval_base_db_benchmark.py` (新規), `testing/test_eval_benchmark.py` (新規), `Drops.md`
- **到達成果・定量数値**: 1. **自動採点・層化抽出・退行検知CLI実装 (`scripts/eval_base_db_benchmark.py`)**: `data/political_funds_public.db`（R7 確定済 `693`件：総務省 `exact` `338`件・`manual_verified` `136`件・都道府県 `219`件［36都道府県］）および `index_meta.json` を正解ラベルとし、シード固定の層化プリセット（`quick20` / `standard60` / `all`）、`--pages-mode {all,core}`、`--reuse-base-db`、失敗要因パレート順位表、および `--compare` / `--fail-on-regression` 退行検知ゲートを実装。<br>2. **Drop 53時点ベースライン実測 (`quick20`: 20件 / 228頁・398.38秒・1.747秒/頁)**: `form_02_summary` 5項目全一致率 **`25.0%`**（5/20；総務省 `0/10`, 都道府県 `5/10`）、項目別一致率は `carry_over_prev 75.0%` / `income_current_year 70.0%` / `total_income 45.0%` / `total_expense 65.0%` / `carry_over_next 60.0%`。`form_01_cover` 団体名一致 **`15.0%`**（NULL率 `60.0%`）、`form_13` 支出総額一致 **`40.0%`**、`form_17` 有無確定 **`25.8%`**、`form_20` 検出 **`5.0%`**、未分類頁率 **`18.0%`**。パレート上位原因は `FORM20_NOT_DETECTED` (`95%`)、`UNCLASSIFIED_PAGES_PRESENT` (`95%`)、`FORM17_HAS_ASSET_UNDECIDED` (`65%`)、`FORM01_ORG_NAME_NULL` (`60%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`60%`)、`FORM02_DIGIT_SCALE_OR_BORDER` (`45%`) であることを定量特定。`test_eval_benchmark.py`（2/2）・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 53】Track [DP-Base-DB-Architecture]: 全22様式 基本DB実装（`NULL`/`0`厳密区別）・2行ヘッダCSV出力・抽出精度是正（2026-12-06）
- **主な変更対象**: `pipeline/base_db.py` (新規), `pipeline/forms.py`, `pipeline/extractor.py`, `pipeline/ov_backend.py`, `pipeline/db.py`, `run_batch.py`, `testing/test_base_db.py` (新規), `docs/base_db_table_definitions.md`, `AGENTS.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **基本DB 28テーブル＋ビュー＋2行ヘッダCSV実装 (`pipeline/base_db.py`)**: `base_reports`〜`form_1016_transfer_purpose` 全28テーブルと `v_base_report_summary`、`sync_batch_db_to_base_db`、および `AGENTS.md` 第6章準拠の2行ヘッダ（1行目物理名・2行目日本語論理名・UTF-8 BOM・SQL `NULL`→`"NULL"`文字列/`0`→`"0"`・0件テーブルもヘッダ出力）`export_base_db_to_csv` を実装し、`run_batch.py` へ `--base-db-path`/`--export-base-csv-dir` を統合。<br>2. **表紙 (`その1`)・総括表 (`その2`/`その13`)・資産 (`その17`)・明細 (`その7`等) & 横書きLTR固定/多桁ゼロ検知・検算是正**: `PARSEQ.preprocess` の縦書き90度左回転（`h > w * 0.8` による「木下→下木」転倒・`8`→`00`誤読）を `_preprocess_horizontal_ltr()` / `OpenVinoParseqRecognizer.preprocess()` で横書き左→右（LTR）に固定し、`join_split_amount_cells()` / `is_suspicious_multi_zero_cells()` により単一 `'0'` のみを `0` 許容・`'00'`/`'000'` 連続ゼロを `NULL` 拒否＋`SUSPICIOUS_MULTI_ZERO_AMOUNT` 検知・`validate_form02_consistency()` / `validate_form13_consistency()` による寄附小計/合計・支出小計/合計の不整合検知を実装。表紙左半面OCR・団体区分/活動区域（`同一の都道府県の区域内`）/資金管理/国会議員関係 `0/1` フラグ化、カンマ付き完全数値と備考 `0` の分離、先行 `1 1 1` 枠線ノイズ・円枠後続トークン・行番号氏名混入・監査報告書除外も完備し、`test_base_db.py`（9/9）・`run_test_suite.py`（Gate 1〜4）全合格。
- **背景・課題**: 実PDF検証により、①`form_01_cover` 左半面（所在地・代表者・会計責任者・事務担当者）の表検出漏れおよび活動区域 OCR 誤読（「一の都道府県の区域内」）とチェックボックス多値保持、②`その2` の党費/会費 `0`・納入員数 `0`・`〇` の欠落、③`その7` 1行目ドロップ・行番号の氏名混入・空枠 `1 1 1` ノイズ、④`その17` 有無マークの誤金額化・`政治資金監査報告書` の `16号様式` 誤分類、⑤未検知 `NULL` と原本 `0` の明確区別および2行ヘッダCSV出力対応が必要となった。
- **技術的変更内容**:
  1. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) 新設 & [`run_batch.py`](file:///d:/dev/Giin/run_batch.py) 統合**: 全28テーブル＋`v_base_report_summary` を `DEFAULT NULL` 基準で生成し、`sync_batch_db_to_base_db` と 2行ヘッダ＋`"NULL"`/`"0"` 明示 CSV エクスポート（`export_base_db_to_csv`）を実装。
  2. **[`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py) / [`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py) / [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py) 改修**: 表紙左半面オープンレイアウト用水平/垂直罫線除去バンド分割・`0/1/NULL` チェックボックス正規化・`allow_zero=True` & 先行 `1 1 1` / 円枠後続/小数点アートファクト除外・`その17`/`その20` 構造化抽出・付随監査報告書除外を実装。
  3. **検証結果**: `testing/test_base_db.py`（7/7）・`testing/run_test_suite.py`（Gate 1〜4）全合格、および実PDF 2件（`2025_総務省_新時代政策研究会(髙市 早苗).pdf` 161p・`2025_奈良県_高市早苗連合後援会.pdf` 9p）での29 CSV 出力を検証完了。

### 【Drop 52】`[GI]` SNSシェア対応（URLパラメータ直リンク共有・OGP/Twitter Card・Cloudflare Pages Functions 動的OGP・フッター相互送客導線）（2026-12-06）
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `scripts/generate_ogp_image.py` (新規), `ogp.png` (新規), `functions/_middleware.js` (新規), `testing/test_render_runtime.js`, `testing/test_ogp_middleware.js` (新規), `testing/run_test_suite.py`, `Drops.md`
- **到達成果・定量数値**: 1. **URLパラメータ双方向同期・初期復元 & コピーUI**: タブ（`tab`）・議員/寄附者詳細モーダル（`member`, `donor`）・議員一覧フィルタ/ソート（`house`, `gender`, `party`, `birthplace`, `school`, `fy`, `sort`, `dir`）・サマリーグラフ/寄附者分析・逆引きパラメータのリアルタイム `history.replaceState` 同期（`file://` 安全ガード付）、初期表示・`popstate` 復元、動的 `document.title` 更新、ヘッダー・モーダル内「URLをコピー」ボタン（`#share-url-btn`, `.modal-share-btn`）＋トースト通知（`#share-toast`）を実装。<br>2. **OGP / Twitter Card & 静的/動的OGP**: `index.html` へ `summary_large_image` 等メタタグを設定し、`generate_ogp_image.py` により 1200×630px 静的画像 `ogp.png` を生成。Cloudflare Pages 向け軽量 `HTMLRewriter` ミドルウェア `functions/_middleware.js`（外部依存・フォントバンドルなし）で SNS クローラアクセス時の `title` / `og:title` / `og:description` / `og:url` / `twitter:*` 動的書き換えを実装。<br>3. **制作者・姉妹ツールフッター導線**: `#site-footer` へ `m03k0103`（GitHub）および `PMHub`・`World Blocs` 導線を追加（Light/Dark 両テーマ対応）。`test_render_runtime.js`・`test_ogp_middleware.js`・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 51】Track [DP-Base-DB-Architecture]: 全22様式 基本DBテーブル定義書 & 基本DB→統合マスターDB変換アーキテクチャ設計（2026-12-06）
- **主な変更対象**: `docs/base_db_table_definitions.md` (新規), `docs/pipeline_db_table_definitions.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 1. **全22様式 基本DB定義策定**: `Template/総務省.xlsx`（22シート）・`Template/都道府県.xlsx`（21シート）および `pipeline/form_specs.json` に基づき、共通管理6テーブル（複数年度・分冊PDF・訂正/解散対応の論理親 `base_reports`［`report_uid`］・`pdf_files`・`page_jobs`・`entities`・`entity_id_aliases`・`entity_sequences`）＋様式別22テーブル（`form_01_cover`〜`form_20_oath`, `form_1015_no_receipt_expenses`, `form_1016_transfer_purpose`）、共通メタ10列（`report_uid` 主連結＋`file_id`/`job_id` 物理証跡）・`row_kind` 二重計上防止・名寄せ8列の完全定義とER図を策定。<br>2. **差分吸収・ETLマッピング定義**: 総務省 `その2（全国）`＋`その13` vs 都道府県 `その2都` の差分および分冊完遂チェックを統合ビュー `v_base_report_summary` で吸収し、下流統合マスターDB 11テーブル＋分析ビューへのカラム単位抜粋・集計・`is_other_aggregate` 補完・二層個人情報除外仕様を明文化。
- **背景・課題**: 現行の汎用バッチ抽出 DB（`extracted_rows`：22列縦持ち）では、表紙（`その1`）の政治団体区分・活動区域・資金管理団体/国会議員関係政治団体区分・事務担当者情報、総括表（`その2`・`その13`）の収支細目、寄附・パーティーあっせん期間（`その8`・`その12`）、特定パーティー支払者数・開催場所（`その10`）、資産・不動産利用現況（`その17`〜`その19`）、宣誓書・添付確認（`その20`）、`15号様式`・`16号様式` の固有項目をそのまま保持できず、下流統合マスターDBとの責務境界の設計明文化が必要であった。
- **技術的変更内容**:
  1. **[`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md) 新設**:
     - `PDF → Pipeline → 基本DB (data/private/political_funds_base.db) → 抜粋・集計・名寄せ・検算 ETL → 統合マスターDB（非公開/公開二層） → Giin / FundMesh` の全体アーキテクチャと各層の機微情報ポリシーを定義。
     - 共通管理・名寄せ基盤 6 テーブル（`base_reports`［`report_uid` 主連結］, `pdf_files`［`part_no`/`total_parts` 分冊対応］, `page_jobs`, `entities`, `entity_id_aliases`, `entity_sequences`）および全 22 様式テーブル（`form_01_cover`〜`form_20_oath`, `form_1015_no_receipt_expenses`, `form_1016_transfer_purpose`）の共通メタ 10 列・全固有列・制約・インデックス・ER図を策定（複数年度蓄積・1年度N分冊・訂正/解散・`row_kind` による小計/合計/その他一括の分離＋原票 `*_raw` 非破壊保持）。
     - 総務省（`その2（全国）`＋`その3〜6`＋`その13`）と都道府県（`その2都` 左右2カラム並列）の差異および分冊完遂チェックを統合する `v_base_report_summary` ビュー SQL、会計恒等式・年次連続性検算・`is_other_aggregate = 1` 補完算出式、統合マスター DB 11 テーブル＋分析ビューへの `report_uid` / `is_active = 1` 単位マッピング・個人情報物理除外仕様を定義。
  2. **[`docs/pipeline_db_table_definitions.md`](file:///d:/dev/Giin/docs/pipeline_db_table_definitions.md)・[`Drops.md`](file:///d:/dev/Giin/Drops.md) 連携更新**: 現行抽出 DB と次期基本DBの関係注記および `Track [DP-Base-DB-Architecture]`（`CR-BD-01`〜`03`）を追加。

### 【Drop 50】Track [Repo-Three-Way-Split]: `FundMesh/AGENTS.md` 新設 & `export_from_giin.py` の `GIIN_DIR` 疎結合化 (`CR-RS-01`)（2026-12-06）
- **主な変更対象**: `FundMesh/AGENTS.md` (新規), `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/README.md`, `Drops.md`
- **到達成果・定量数値**: 1. **リポジトリ間契約の明文化**: `D:\dev\FundMesh\AGENTS.md` を新設し、`D:\dev\Giin\Drops.md` を親マスター文書とする運用および `Giin` からの片方向 2 ファイル参照契約（`data/political_funds_public.db`, `party_colors.js`）を明文化。<br>2. **`GIIN_DIR` 環境変数・CLI 引数対応**: `export_from_giin.py` へ `resolve_giin_dir()` / `resolve_giin_paths()` および `--giin-dir` / `--palette` 引数を追加し、ハードコードされていた `D:\dev\Giin` 絶対パスを「引数 → `GIIN_DIR` → 兄弟フォルダ `../Giin`」の動的解決へ変更。`test_export_from_giin.py`（8/8）・`npm test`・`npm run build` 全合格。
- **補足**: 完了済 CR 記録: `CR-RS-01`（`FundMesh/AGENTS.md` 新設 & `export_from_giin.py` の `GIIN_DIR` 対応）。

### 【Drop 49】Track [Political-Funds-OCR-Quality]: OCR高精度化（小計統一・外周罫線除去・列別制約）＋FundMeshクレンジング＋ABR＋国税庁586万件ローカル索引・13桁統合ID 本番統合 (`CR-OQ-01`, `02`, `04`)（2026-12-06）
- **主な変更対象**: `pipeline/extractor.py`, `pipeline/forms.py`, `pipeline/db.py`, `pipeline/column_constraints.py` (新規), `pipeline/postprocess.py` (新規), `pipeline/cleansing/` (新規一式), `pipeline/entity_id/` (新規一式), `political_funds_db.py`, `run_batch.py`, `testing/test_cleansing.py`, `testing/test_entity_id.py`, `testing/test_abr_and_nta_api.py`, `testing/test_pipeline_integration.py`
- **到達成果・定量数値**: 1. **OCR前段高精度化 & 列別語彙制約 (`CR-OQ-04`)**: スキャナゴミ除去・外周切り残り罫線白塗り・日付列以降の固定位置マッピングにより「矢作 彰」職業誤読 (`0` → `会社役員`) を解消し、`(小計)`・ページ跨ぎ同一人物グループ統一を実装。さらに `PARSEQ` ONNX出力ロジットへの列別語彙マスク (`amount`/`date`/`occupation`、追加遅延 `+0.47ms/セル`、希少職業安全弁付) を本番統合。<br>2. **FundMeshクレンジング & ABRジオコーダー (`CR-OQ-01`)**: `raw_text` 非破壊のまま住所（郵便番号分離・番地のみ漢数字/ハイフン変換）・氏名（法人格統一・異体字 `entity_key`）・職業（編集距離1一意補正・ページ/表境界引継ぎガード）・同一報告書横断異常値検知を実装。`AbrGeocoderResolver`（SQLiteキャッシュ＋サーキットブレーカ付自動フォールバック）を統合。<br>3. **国税庁586万件ローカル索引 & 13桁統合ID (`CR-OQ-02`)**: `00_zenkoku_all_20261130.zip` より最新 **5,860,838件** をストリーミング索引化（`77.97s`）し、法人番号（13桁）・非法人政治団体 (`D`)・未特定法人 (`U`)・国会議員 (`M`)・個人 (`P`) の5系統13桁IDおよび昇格エイリアス管理を `extracted_rows` / 二層DBへ統合。実PDF 25ページ検証（**98.15s / 3.93秒/p**）で主要寄附者全件の `P` ID 名寄せ・職業統一を確認し、`pytest`（**17/17**）・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 48】Track [Political-Funds-OCR-Quality]: 本番パイプライン ハイブリッド NPU 統合（`CR-OQ-07`）& Phase 1/2 NPU PoC（`CR-OQ-05`/`06`）（2026-12-05）
- **主な変更対象**: `pipeline/ov_backend.py` (新規), `pipeline/extractor.py`, `run_batch.py`, `requirements.txt`, `testing/test_pipeline_batch.py`, `scripts/poc_npu_ocr_bench.py`, `scripts/poc_npu_embedding_bench.py`
- **到達成果・定量数値**: 1. **本番ハイブリッド NPU 統合 (`CR-OQ-07`)**: `OpenVinoDeimDetector` (`CPU`, 静的 `N=1`) ＋ `OpenVinoParseqRecognizer` (`NPU`, `.ov_cache/ndlocr_npu` 永続キャッシュ) を実装し、`NdlOcrEngine` / `run_batch.py` の `--device {auto,npu,cpu}`（デフォルト `auto`：NPU 不可時は ORT CPU へ自動フォールバック）を統合。実 PDF `001010_0026.pdf`（`--limit 3`）で `cpu` (`16.292s`) vs `npu` (`8.187s` = **1.99x**) / `auto` (`8.045s`) 全 **35/35 行 100% 一致**、`test_pipeline_batch.py`（**17/17**）および `run_test_suite.py`（Gate 1〜4）全合格。<br>2. **Phase 1/2 NPU PoC (`CR-OQ-05`/`06`)**: OCR 単体ベンチマーク（12頁/465行クロップ）で `ov_npu` ハイブリッドが **3.01x**（`12.227s`・`58.9 pages/min`・システムCPU `7.1%`・完全一致 `100.0%`）を達成。Embedding 検証（`multilingual-e5-small` 10,000件）で `ov_npu_b16` `37.652s`（**1.55x**・CPU `0.2%`）・`ov_gpu_b16` `18.810s`（**3.11x**）を確認しつつ、汎用 Embedding 単体自動名寄せは偽陽性のため不適（候補検索限定）と判定。

### 【Drop 47】リポジトリ棚卸・不要資材/デッドコード削除・`storage.py` 修正・統合テスト網羅性強化（2026-12-05）
- **主な変更対象**: `style.css`, `storage.py`, `political_funds_db.py`, `scraper.py`, `extract_expenses.py`, `extract_expense_grants.py`, `pipeline/extractor.py`, `test_wiki_client.py`, `testing/test_storage.py` (新規), `testing/test_charts_and_date.js` (統合), `testing/run_test_suite.py`, `requirements.txt`, `AGENTS.md`
- **到達成果・定量数値**: 1. **不要資材削除**: 旧 Colab/単発スクリプト 3件（`political_funds_colab_pipeline.py`, `generate_download_list.py`, `fetch_yamanashi.py`）、`scratch/` 一式（19件）、`data/private/` 検証用一時ファイル 8件（別プロセス使用中 3件は除外）を削除。<br>2. **デッドコード整理・潜在バグ修正**: `style.css` 未使用クラス 2件削除、`political_funds_db.py` 旧バックフィル関数 3件（約180行）削除、各ファイルの未使用インポート/定数削除、`storage.py` の `import sys` 欠落バグ修正および `os.replace()` リトライ追加。<br>3. **テスト・設定・ドキュメント整理**: JS チャート/日付テスト 4ファイルをソート順アサーション付の `test_charts_and_date.js` へ統合、`test_storage.py` 新設、`test_wiki_client.py` のライブ通信テストを環境変数オプトイン分離、`run_test_suite.py` の Gate 2 を全 `.py` 構文検査＋全単体テスト（`.venv` 経由 `test_pipeline_batch.py` 含む）へ拡張。`requirements.txt` および `AGENTS.md`（旧 `manualLock` 記述撤去）を最新化。

### 【Drop 46】Track [Political-Funds-OCR-Quality]: 商用OSS SQLite WAL レジューム対応 政治資金PDF抽出パイプライン (`CR-OQ-03`)（2026-12-05）
- **主な変更対象**: `pipeline/db.py` (新規), `pipeline/extractor.py` (新規), `pipeline/validator.py` (新規), `run_batch.py` (新規), `testing/test_pipeline_batch.py` (新規)
- **到達成果・定量数値**: Windows ローカル環境で数千ページ規模を安全処理できるよう、`pypdfium2` / `pdfplumber` / `opencv-python-headless` / `ndlocr-lite` (v2.0 CPU) / `pandas` / `sqlite3` WAL（GPL/AGPL 完全排除）によるページ単位抽出・検算パイプラインを構築。起動時ゾンビジョブ回収（`processing`→`pending`）、1ページ原子的コミット（`DELETE→INSERT→done`）、`Ctrl+C` Graceful Shutdown、`SetThreadExecutionState(0x80000002)` スリープ抑止、`PdfDocument` キャッシュ、HSV赤色訂正印検知、部分和検算（状態数ガード付）を実装。`test_pipeline_batch.py`（実スキャンPDF中断→再開・部分和検算・`--retry-errors`/`--retry-review` 含む **7/7 合格**）、実PDF `001010_0026.pdf`（`--limit 2` で41行抽出）、および `testing/run_test_suite.py`（Gate 1〜4＋21テスト）全合格。

### 【Drop 45】Track [FM-Public-Launch]: FundMesh ローカル実名／公開全匿名分離・3列政党縦レーン・重なり回避・支出区分UI (`CR-FM-01`〜`05`)（2026-12-05）
- **主な変更対象**: `FundMesh/scripts/export_from_giin.py`, `FundMesh/scripts/seed_d1.py`, `FundMesh/scripts/test_export_from_giin.py`, `FundMesh/package.json`, `FundMesh/src/App.tsx`, `FundMesh/src/components/`
- **到達成果・定量数値**: 1. **ローカル/公開DB分離 & 誤投入防止**: `export_from_giin.py` へ `--target {local, public}` を導入し、`local` は全個人実名（ローカルD1 `individual` `70,732件` 全件実名確認済）、`public` は100万円以上寄附者・支出先個人を含め全個人匿名化（非匿名 `0件` 確認済）。`seed_d1.py --remote` に `manifest.json` 検証ガードを実装しローカルバッチ誤投入を拒否。<br>2. **3列配置・政党縦レーン・重なり回避・UI**: 左（資金提供者）・中（政党・議員・外部含む全政治団体・両面法人）・右（支出先）の3列配置、11党＋その他縦レーン、$O(N)$ 空間ハッシュグリッド重なり解消、多重エッジ用 `MultiDirectedGraph` 化、支出区分フィルタ・詳細内訳・ポリシー表示を実装（凡例「外部政治団体」削除済）。ローカル D1（`106,569` ノード / `123,331` エッジ）投入、実ブラウザ `http://localhost:8012`（コンソールエラー0件）、Python `6/6`・Vitest `2/2`・`npm run build` 全合格。

### 【Drop 44】Track [DP-Expense-And-Prefecture] Phase 1: R7 全支出明細（経常経費＋政治活動費）4並列OCR抽出 & 公開DB統合 (`CR-DP-01`〜`03`)（2026-12-04）
- **主な変更対象**: `extract_expenses.py`, `political_funds_db.py`, `testing/test_extract_expenses.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`
- **到達成果・定量数値**: `(その14)` 経常経費明細および `(その15)` 政治活動費全費目の抽出・検算を `--workers 4` 並列OCR・レポートキャッシュ対応で実装し、総務省 R7 全件（`67,246件`）および都道府県優先対象 `7,146件`（`125,205件`）を完了・集約補完。公開用 DB `data/political_funds_public.db`（`84.71 MB`：`organizations: 12,217`, `organization_party_links: 8,868`, `reports: 12,636`, `donors: 11,039`, `income_details: 24,431`, `expense_details: 192,451`, `payee_address` 非存在確認済）へ同期・push (`c2b5720`)。単体テスト25件および `testing/run_test_suite.py`（Gate 1〜4）全合格。
- **補足**: 完了済 CR 記録: `CR-DP-01`（全支出明細抽出 R7最優先）、`CR-DP-02`（支出先名寄せ・統合ビュー）、`CR-DP-03`（都道府県主要団体 Phase 1）。

### 【Drop 43】`[GI]` / `[FM]` 政党別カラーパレット一元管理（`party_colors.js` 1箇所定義）＆視認性向上アップデート（2026-12-05）
- **主な変更対象**: `party_colors.js` (新規), `index.html`, `app.js`, `political_funds_db.py`, `testing/test_render_runtime.js`, `data/political_funds_public.db`, `FundMesh/scripts/export_from_giin.py`, `Drops.md`
- **到達成果・定量数値**: 従来 `Giin/app.js`・`Giin/political_funds_db.py`・`FundMesh/scripts/export_from_giin.py` の3箇所に重複定義されていた政党カラーを [`party_colors.js`](file:///D:/dev/Giin/party_colors.js)（`window.PARTY_COLOR_MAP`）の1箇所へ統合し、Giin（フロントエンド・SQLite DB `parties.color_hex`）および FundMesh のすべてがそこから自動引き継ぎする構成へ統一。13政党（自民 `#D32F2F`、維新 `#6FBA2C`、国民 `#FBC02D`、公明 `#F48FB1`、立憲 `#1565C0`、参政 `#EF6C00`、民主改革の会 `#5C6BC0`、チームみらい `#00BFA5`、共産 `#8E24AA`、いのち `#D81B60`、社民 `#29B6F6`、日本保守党 `#1A237E`、中道改革連合 `#607D8B`）へ更新。`test_render_runtime.js`（全13政党カラー検証）、`run_test_suite.py`（Gate 1〜4）、`test_political_funds_db.py`（8件）、FundMesh `test_export_from_giin.py`（6件）・`npm test`・`npm run build` 全合格。

### 【Drop 42】Track [Donor-Analytics-And-Privacy-DB]: `v_organization_party_politician_links` 重複排除・関係別分離（1:N / 1:N:N）（2026-12-03）
- **主な変更対象**: `political_funds_db.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`, `data/csv/organization_party_links.csv`, `data/csv/v_organization_party_politician_links.csv`, `Drops.md`
- **到達成果・定量数値**: `organization_party_links` から `fiscal_year` を撤去して `UNIQUE (org_id, party_id)` 化（`party_link_fiscal_year` 列削除）。`v_organization_party_politician_links` を①`org_party`（`政治団体:政党 = 1:N`・国会議員 `NULL`）、②`org_politician`（`政治団体:国会議員:政党 = 1:N:N`・国会議員と政党 1:1・`GROUP BY org_id, politician_id`）、③`unlinked`（未紐づけ団体）の3系統 `UNION ALL` へ再設計し重複を完全に排除（非公開DB重複 **0件**）。公開CSV `v_organization_party_politician_links.csv` は `2,866行 → 1,555行`（`org_party: 228`, `org_politician: 1,324`, `unlinked: 3`）、非公開CSVは `53,903行`、公開・非公開全18CSVをスキップなしで出力。単体テスト57件・Gate 1〜4 全合格。

### 【Drop 41】Track [Donor-Analytics-And-Privacy-DB]: 政治団体×政党×国会議員 統合ビュー（`v_organization_party_politician_links`）& CSV出力（2026-12-03）
- **主な変更対象**: `political_funds_db.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`, `data/csv/v_organization_party_politician_links.csv`, `Drops.md`
- **到達成果・定量数値**: 政党・国会議員が未紐づけの政治団体も含めて一望できる統合ビュー `v_organization_party_politician_links`（`organizations` を起点に `organization_party_links`/`parties`・`organization_politician_links`/`politicians` を `LEFT JOIN`）を追加。`data/csv/v_organization_party_politician_links.csv`（2,866行・公開全18ファイル完全出力）およびローカル全件 `data/private/csv/v_organization_party_politician_links.csv`（55,214行・うち未紐づけ43,683行含む）を生成。単体テスト57件・Gate 1〜4 全合格。

### 【Drop 40】Track [Donor-Analytics-And-Privacy-DB]: 政党マスタ（`parties`）& 政治団体×政党 紐づけ管理テーブル（`organization_party_links`）新設（2026-12-03）
- **主な変更対象**: `political_funds_db.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`, `data/csv/parties.csv`, `data/csv/organization_party_links.csv`, `Drops.md`
- **到達成果・定量数値**: 従来存在しなかった「政治団体 ↔ 政党」の紐づけ管理用テーブルとして、`parties`（政党マスタ・公式名・公式HEXカラー保持）および `organization_party_links`（`org_id`, `party_id`, `fiscal_year`, `link_source`, `confidence`, `matched_rule`, `is_verified`）を新設。`sync_organization_party_links()` により①議員紐づけ経由（`politician_link`: 1,713件）、②団体カテゴリ表記（`org_category`: 712件）、③団体名キーワード（`org_name_match`: 8,184件）の3段階で自動紐づけし（`manual`/`is_verified` 保護付）、非公開DBへ **10,609件**、公開DBへ **1,941件**（`parties: 15`）および `data/csv/`（`parties.csv` / `organization_party_links.csv`）を出力。単体テスト57件・Gate 1〜4 全合格。

### 【Drop 39】Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 人数ベース／金額ベース切替 & デフォルト政党色分け設定（2026-12-03）
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値**: `#donor-analytics-section` へ集計基準切替 `#donor-metric-mode`（`count`: 人数ベース（寄附者数） / `amount`: 金額ベース（寄附総額））を追加し、`#donor-party-color-mode` のデフォルトを `color`（あり（政党別色分け））へ変更。`computeDonorAnalytics()`・`renderDonorRatioChart()`・`computeDonorPartyComparison()` が人数比と金額比（`amountByParty` / `partyOrderByAmount` / `amountRatio`）の両方を算出・描画し、`.donor-bar-chart .bar-row` 右値欄を `185px` + `white-space: nowrap` へ拡張して `1,047,053,752円 (55.7%)` 等を1行表示化。下段政党比較カードも `（人数比）` / `（金額比）` に連動。`Gate 1〜4` 全合格および実ブラウザ（Light / Dark 両テーマ・折り返し/見切れ/重なり 0件・コンソールエラー 0件）を検証完了。

### 【Drop 38】Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析 政党別色分け表示トグル（公式政党カラー適用）（2026-12-03）
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値**: `#donor-analytics-section` へ `#donor-party-color-mode`（`なし（単色）` / `あり（政党別色分け）`）および `#donor-party-color-legend` を新設。`computeDonorAnalytics()` へ寄附者単位の主寄附政党別内訳（`byParty`）・`partyOrder` を追加し、ユーザー指定の公式政党 HEX パレット（`自民: #3CA324`, `維新: #6FBA2C`, `国民: #F8BC00`, `公明: #F55881`, `立憲: #004098`, `参政: #D85D0F`, `民主改革の会: #1FACE0`, `みらい: #66FFCC`, `共産: #DB001C`, `いのち/れいわ: #E4027E`, `社民: #01A8EC`, `保守: #0A82DC`, `中道: #0073BD`）を `PARTY_COLOR_MAP` に定義。職業別/都道府県別スタック色分け棒グラフ（`background-image: none` で単色グラデーション上書き解消）と下段政党比較カードの上辺アクセント・ドット・ミニバー色を連動させ、`Gate 1〜4` 全合格および実ブラウザ（Light / Dark 両テーマ・11政党カード・職業106/都道府県141セグメント・コンソールエラー 0件）を検証完了。

### 【Drop 37】Track [Donor-Analytics-And-Privacy-DB]: 政治資金 寄附者分析の政党（会派）別 横並び傾向比較ビュー追加（2026-12-03）
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値**: `#donor-analytics-section` 下部へ `#donor-party-comparison-wrap`（政党別横並び比較カードグリッド）を新設。`computeDonorPartyComparison()` により全11政党・会派の「寄附総額・寄附者数・平均額」「寄附者区分構成スタックバー（個人／法人その他の団体／政治団体）」「主な職業（上位3）」「主な都道府県（上位3）」を集計し、並び順切替（寄附総額／寄附者数／平均寄附額／個人寄附比率）および政党名クリックによる上段グラフ連動ドリルダウンを実装（`BAN-09`/`BAN-10` 準拠）。実ブラウザ検証で判明したカード内金額桁あふれ・重なりを2段メトリクスグリッド（上段全幅: 寄附総額 / 下段2列: 寄附者数・平均額）へ改修し、Light / Dark 両テーマ 11/11 カードで重なり 0件・コンソールエラー 0件、および `Gate 1〜4` 全合格を確認。

### 【Drop 36】Track [Donor-Analytics-And-Privacy-DB]: `(その7)` OCR列境界キャリブレーション是正・法人類似度クラスタリング統合 & `office_address`/全CSV再出力（2026-12-03）
- **主な変更対象**: `extract_seijishikin_donors.py`, `donor_name_normalizer.py`, `political_funds_db.py`, `parsers.py`, `testing/test_donor_name_normalizer.py`, `testing/test_extract_donors.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`, `seijishikin_donors.js`, `data/csv/`
- **到達成果・定量数値**: 1. **WinRT OCR 1文字トークン列校正 & 差替判定ガード**: `_calibrate_son7_columns()` にて1文字分割見出し（`'住'`+`'所'`, `'職'`+`'業'`, `'備'`+`'考'`, `y<=0.218` の `'都'`+`'道'/'府'/'県'`）を検出するよう修正し、都道府県欠落と職業先頭文字の住所混入を解消。`deduplicate_amended_son7_pages()` へ名称文字集合一致率（`>=40%`）ガードを追加し、毎月定額引落寄附の誤削除（+2,708件）を復元（全534件再パースで `income_details = 24,431` 件）。`CITY_TO_PREF`（多摩・神奈川主要市）も拡充。<br>2. **法人・政治団体の複合類似度クラスタリング & `office_address` 出力**: `cluster_and_merge_donors_by_similarity()`（Union-Find 異県ブリッジ防止＆汎用欠損名ガード付）で `409` クラスタ統合・重複 `1,142` 件削減（異県マージ 0件）。公開DB/CSVへ法人・政治団体のみの `office_address`（個人は空文字非公開維持）を追加し、`data/csv/` 全15ファイル・`data/private/csv/` 全15ファイルを更新。単体テスト56件・Gate 1〜4 全合格。

### 【Drop 35】Track [Donor-Analytics-And-Privacy-DB]: 収支報告書 表紙「(その1)」OCR による政治団体マスタ 7 区分判定・登録（2026-12-02）
- **主な変更対象**: `classify_org_categories.py`, `political_funds_db.py`, `testing/test_classify_org_categories.py`, `data/political_funds_public.db`, `Drops.md`
- **到達成果・定量数値**: 1. **表紙 `(その1)` 7区分判定パイプライン (`classify_org_categories.py`)**: 収支報告書表紙を `1800px` で WinRT 描画・OCR し、チェックボックス記号（`■`/`☑`/`回`/`ロ` 欠落検出）＋ Pillow チェックボックス内黒画素密度（相対比較）＋ X 空白/チェック記号による 2 段サブカラム分離を組み合わせ、指定 7 区分（`政党` / `政党の支部` / `政治資金団体` / `政治資金規正法第18条の2第1項の規定による政治団体` / `資金管理団体` / `国会議員関係政治団体` / `その他の政治団体`）を判定する仕組みを構築。<br>2. **マスタ一括登録 (`update_organization_categories`) & 実績**: 総務省 R7 全 **2,791 団体** を判定・登録（`政党: 21`, `政党の支部: 124`, `政治資金団体: 41`, `政治資金規正法第18条の2第1項の規定による政治団体: 375`, `資金管理団体: 492`, `国会議員関係政治団体: 144`, `その他の政治団体: 1,594`）し、公開 DB へ反映。全単体テスト 44 件・`Gate 1〜4` 全合格。

### 【Drop 34】Track [Donor-Analytics-And-Privacy-DB]: 寄附・交付金 収支突合DB基盤整備（`(その13)` vs `(その15)` 突合 & `v_org_fund_flows` 統合ビュー）（2026-12-02）
- **主な変更対象**: `political_funds_db.py`, `extract_expense_grants.py`, `testing/test_expense_grants.py`, `testing/test_political_funds_db.py`, `data/political_funds_public.db`, `Drops.md`
- **到達成果・定量数値**: 1. **DB スキーマ・マイグレーション＆統合ビュー整備**: `political_funds_db.py` の `reports` へ `grant_expense_total` / `grant_expense_itemized_total` / `grant_expense_other_total` / `grant_reconcile_status`、`expense_details` へ `recipient_type` / `recipient_org_id` / `is_other_aggregate` を非破壊追加（`_ensure_schema_migrations`）。突合ビュー `v_grant_reconciliation`（`grant_diff` 算出）および将来の資金フロー可視化向け `v_org_fund_flows`（収入・支出統合ビュー）を新設し、公開 DB エクスポート時も `payee_address` を物理除外。<br>2. **`(その13)` / `(その15)` 抽出・突合パイプライン (`extract_expense_grants.py`)**: 組織活動費・調査研究費等の他区分 `(その15)` を厳密除外しつつ、寄附・交付金明細および「その他の寄附・交付金（明細記載基準未満）」集約行を抽出・突合する再開可能パイプラインを実装。実 PDF スモークテスト（`日本看護連盟`）で **`556,769,720円` 完全突合（`grant_diff = 0`, `exact`）** を達成し、総務省 R7 先行 200 団体バッチから `2,769` 件の寄附・交付金明細を抽出（公開 DB `7.79 MB`）。単体テスト 37 件および `Gate 1〜4` 全合格。

### 【Drop 33】Track [UI-UX]: サマリー・個別リスト・寄附者分析・寄附先参照の4タブ統合（ヘッダー直下配置）（2026-12-02）
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値**: ヘッダー（「国会議員 属性データ可視化ダッシュボード」）直下へ `#data-tabs-bar`（`role="tablist"` / WAI-ARIA `aria-selected` / `ArrowLeft`/`ArrowRight` キー対応）を配置し、「サマリー・統計（`#summary-tab-panel`：年齢サマリー・会派別・出身地別・年代別）」「議員 個別リスト（`#members-section`）」「政治資金 寄附者分析（`#donor-analytics-section`）」「寄附者（個人・団体）別 寄附先参照（`#donor-lookup-section`）」を4タブで切替表示する UI を実装し、縦スクロール長を大幅圧縮。標準 Slate & Blue トークン（Light / Dark 両対応）および `Gate 1〜4` 完全合格。

### 【Drop 32】Track [Donor-Analytics-And-Privacy-DB]: 寄附明細 OCR 誤抽出根絶（横展開是正）& 寄附者別参照 1団体1行化＋寄附先詳細モーダル新設（2026-12-02）
- **主な変更対象**: `extract_seijishikin_donors.py`, `index.html`, `app.js`, `style.css`, `data/political_funds_public.db`, `seijishikin_donors.js`, `testing/test_extract_donors.py`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値**: 1. **スキャナ文字化けテキスト層誤読・ドット枠境界ズレの根絶**: `102455_0026.pdf`（俊風会）において縦罫線が数字間に `I`/`i` として埋め込まれ `日本看護連盟 = 2,151,001,010円` と誤認されていた不具合に対し、`is_garbled_scanner_text()`（R6 `1件`・R7総務省 `15件`・R7都道府県 `1件` を画像 OCR へ自動フォールバック）、`_calibrate_son7_columns()` 動的境界補正＋`_parse_amount()` ドット枠 `ー` 正規化（`104010_0017.pdf` / `100390_0023.pdf` 等救済）、`deduplicate_amended_son7_pages()`（斜線訂正ページ重複除去：`103780_0021.pdf` 等）、検算済み `income_current_year` 上限ガードを実装。再抽出の結果、DB 全 `21,710件` 中の超過異常値を 0件化し、`日本看護連盟 → 俊風会` を `2,250,000円（25万円×9回）` へ是正（公開 DB `7.10 MB`・`seijishikin_donors.js` `4.18 MB`、`令和7年: 7,443者`、`令和6年: 5,294者`）。<br>2. **1団体1行化＋寄附先詳細モーダル新設**: `#donor-lookup-table` からインラインチップを撤去して1団体1行（`寄附先政党数` / `寄附先議員数` 列）へスリム化し、寄附者名クリックで政党別・政治家別寄附先一覧を表示する `#donor-detail-modal`（`openDonorModal` / `closeDonorModal`、議員詳細モーダル連動）を新設。全単体テスト・Gate 1〜4 全合格。

### 【Drop 31】Track [Nationwide-Political-Funds-R7]: 令和7年分 全国・都道府県 政治資金データベース構築＆複数年度可視化統合（2026-12-02）
- **主な変更対象**: `political_funds_db.py`, `extract_seijishikin_donors.py`, `extract_prefecture_r7.py`, `app.js`, `seijishikin_overrides/SS20261127.json`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`, `seijishikin_summary.js`, `seijishikin_donors.js`, `data/political_funds_public.db`, `testing/test_political_funds_db.py`, `testing/test_render_runtime.js`, `testing/test_prefecture_r7.py`, `Drops.md`
- **到達成果・定量数値**: 3段階計画で令和7年分（2025年）データベースを構築：<br>① **Stage 1（全国一覧台帳＆公開DB軽量化）**: `2025_download_list.csv` `54,283`件を非公開 DB へ取込（`organizations: 53,771`, `reports: 54,348`）。公開 DB 抽出に `linked_or_parsed_only=True` を導入。<br>② **Stage 2（総務省 R7 100%検算＋寄附明細＆複数年度対応）**: `SS20261127` 全 665件中 `474`団体（`326`名）を紐づけ、`SS20261127.json`（136件目視訂正）と合わせて **474/474件 100% 会計恒等式検算確定**（`exact: 285`, `exact_zero_inferred: 46`, `manual_verified: 136`, `exact_cross_variant: 7`）。`(その7)` 1,526ページから R7 総務省寄附明細 `7,965`件（`153`団体）を抽出し、`seijishikin_summary.js`・`seijishikin_donors.js`・`app.js` を `令和7年` / `令和6年` 複数年度切替に対応。<br>③ **Stage 3（47都道府県 R7 抽出統合）**: `extract_prefecture_r7.py` により都道府県優先対象 `1,720`件を走査し、国会議員関係 **`818`団体（ユニーク `314`名）**を同定（2P収支検算確定 `219`件・`(その7)` `681`ページから R7 都道府県寄附明細 **`2,584`件**［`116`団体］を抽出）。<br>④ **最終データベース実績**: 公開 DB `data/political_funds_public.db`（`6.14 MB`・詳細住所カラム物理除外確認済：`organizations: 1,322`, `organization_politician_links: 1,733`, `reports: 1,741`, `donors: 9,826`, `income_details: 20,284`, 48ソース網羅）、`seijishikin_donors.js`（`3.19 MB`、`令和7年: 5,154者 / 5,184件`、`令和6年: 4,932者 / 4,948件`）。単体テスト 47件および Gate 1〜4 全合格。

### 【Drop 30】Track [Donor-Analytics-And-Privacy-DB]: 二層SQLite DB（非公開/公開分離）・寄附明細抽出・寄附者分析＆個人/団体別逆引きUI（2026-12-01）
- **主な変更対象**: `.gitignore`, `political_funds_db.py`, `extract_seijishikin_donors.py`, `data/political_funds_public.db`, `seijishikin_donors.js`, `index.html`, `app.js`, `style.css`, `testing/test_political_funds_db.py`, `testing/test_extract_donors.py`, `testing/test_render_runtime.js`, `Drops.md`
- **到達成果・定量数値（要約）**: 詳細住所保持の非公開 DB（`data/private/political_funds_private.db`, `3.62 MB`, `.gitignore` 除外）と詳細住所カラム物理除外の公開 DB（`data/political_funds_public.db`, `3.01 MB`）＋ `seijishikin_donors.js`（`1.02 MB`）の二層運用を確立。総務省 R6 441 団体の「(その7) 寄附の内訳」1,469ページから寄附明細 `9,735` 件・ユニーク寄附者 `4,932` 者（`個人: 4,027`, `政治団体: 454`, `法人その他の団体: 451`・総額 `1,472,704,909円`・平均 `298,602円`・対象 `146` 名）を抽出。Web 上に政治家全体/政党別/政治家別分析（ユニーク人数・平均寄附額・職業割合・都道府県割合）・個人/団体別寄附先逆引き検索・モーダル内訳を実装（詳細住所非表示・`escapeHtml` 72箇所・Dark対応）。単体テスト 42件・Gate 1〜4・実ブラウザ検証全合格。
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
- **主な変更対象**: `.gitignore`, `build_r7_download_list.py`, `audit_existing_reports.py`, `download_r7_reports.py`, `testing/test_r7_pipeline.py`, `DROPS.md`
- **到達成果・定量数値（要約）**: 総務省（`SS20261127`）＋全47都道府県選管の 48ソースからエラー 0件でユニーク URL `54,283` 件の一覧（`2025_download_list.csv`）を生成。既存ファイル精査で過年度報告書 `383` 件を `Reports/2019`〜`2024` へ移動、対象外・破損 `125` 件を削除し `2025_全国_` 2,799件を `2025_総務省_` へ正規化。ラウンドロビン DL＋東京都 CloudFront 一時 HTTP 404 再試行（232件完全回収）により、一覧 `54,283` 件中 **`54,281` 件（`99.996%`）を取得完了**（未取得 2件は対応不要の神奈川リンク切れ 1・鳥取非報告書 1）、`Reports/2025` 計 `54,885` 件。`test_r7_pipeline.py`（9件）含む `unittest` 全件および `run_test_suite.py`（Gate 1〜4）全合格。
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
- **主な変更対象**: `style.css`, `index.html`, `app.js`, `data.js`, `wiki_client.py`, `update_seijishikin_year.py`, `download_seijishikin.py`, `map_seijishikin_members.py`, `extract_seijishikin_finance.py`, `seijishikin_overrides/SS20251128.json`, `seijishikin_summary.js`, `docs/seijishikin-annual-update.md`, `testing/test_seijishikin.py`, `testing/test_render_runtime.js`, `AGENTS.md`, `README.md`, `Drops.md`
- **到達成果・定量数値（要約）**: `.header-container`/`.container` を `1520px` へ拡張し、`#members-table` の余白・文字サイズ・短い属性列の `white-space: nowrap` 最適化により 13列の見切れ・縦文字折り返しを解消（実ブラウザ `1440px`/`1520px` で横スクロールゼロ検証）。令和6年分 138件オーバーライド外出し、公開ID・年度引数化、複数年度スキーマ対応 `seijishikin_summary.js`、一括更新 CLI `update_seijishikin_year.py`、未確定レビューシート出力、年度切替 UI、手順書を配備。さらに全712名 Wikidata `P21` 横展開監査により、Wikipedia 曖昧さ回避ページ起因の性別誤判定 4名（`215 鈴木 貴子`・`122 金子 恵美`・`466 青木 愛`・`564 小林 さやか`）を `女性` へ是正し、`wiki_client.py` へ `redirects=1` ＋ `(政治家)` 再試行再発防止ガードを実装。`test_seijishikin.py`（26件）・`run_test_suite.py`（Gate 1〜4）全合格。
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
- **主な変更対象**: `extract_seijishikin_finance.py`, `seijishikin_summary.js`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`, `index.html`, `app.js`, `style.css`, `testing/test_seijishikin.py`, `testing/test_render_runtime.js`, `README.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 紐づけ済 441 団体（299 名）の収支報告書 PDF 2ページ目（「収支の総括表」）等から令和6年「本年の収入額」「支出総額」を全件抽出・2つの会計恒等式により **441/441 件 100% 検算確定**（`exact`: 261, `manual_verified`: 138, `exact_zero_inferred`: 25, `exact_cross_variant`: 17、`partial`/`unverified` 0 件）。`seijishikin_summary.js`（`matched_member_count: 299`, `matched_org_count: 441`）をアトミック生成し、個別リストを 10列→13列（`政治団体`, `R6収入額`, `R6支出額`）へ拡張。複数団体保有議員（112 名）の団体名改行並記＋合算額表示、金額ソート時の未該当 `-` 末尾固定、詳細ポップアップ内での団体別収支テーブル・`合計` 行・総務省 PDF 直リンク表示（Light/Dark 両対応）を実装。`run_test_suite.py`（Gate 1〜4）・`test_seijishikin.py`（22 件）全件合格。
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
- **主な変更対象**: `index.html`, `app.js`, `parsers.py`, `data.js`, `test_parsers.py`, `testing/test_birthplace_chart.js`, `AGENTS.md`, `README.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 出身地別棒グラフ（`#birthplace-sort`）のデフォルト並び順を `geo`（地域順：北海道〜沖縄・日本国外）へ変更。出身地属性・パーサー（`extract_birthplace`）・既存 `data.js` 4件および UI 全体の「外国」表記を「日本国外」へ統一（`normalizeBirthplace` による後方互換正規化を実装）。棒グラフ・フィルタ・`PREFECTURE_ORDER`（48区分）から「不明」（0件）を除外。`test_birthplace_chart.js`（デフォルト地域順・`all` 48行・`外国`/`不明` 非表示検証）および `run_test_suite.py`（Gate 1〜4）・`test_seijishikin.py`（15件）全件合格。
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
- **主な変更対象**: `index.html`, `app.js`, `style.css`, `testing/test_render_runtime.js`, `testing/run_test_suite.py`, `Drops.md`, `README.md`
- **到達成果・定量数値（要約）**: 一覧テーブルから「学部名」列を削除（11列→10列）。氏名クリックで詳細ポップアップモーダル（`#member-detail-modal`：ふりがな・学部名を含む全10項目・Wikipedia出典色分け維持）を表示し、公式プロフィール外部リンク（`🔗`）を分離維持。属性フォーマット関数 `formatMemberAttributes()` の共通化によるコード重複解消。Light/Dark 両テーマ対応、`run_test_suite.py`（Gate 1〜4）・`test_render_runtime.js`・`test_seijishikin.py` 全件合格。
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
- **主な変更対象**: `.gitignore`, `member_name_db.py`, `member_name_db.json`, `download_seijishikin.py`, `map_seijishikin_members.py`, `seijishikin_member_map.json`, `seijishikin_member_map.csv`, `testing/test_seijishikin.py`, `README.md`, `Drops.md`
- **到達成果・定量数値（要約）**: 総務省 SS20251128 国会議員関係政治団体 PDF 全 672 件取得（失敗 0 件、`seijishikin_reports/` は `.gitignore` 除外済）。名寄せ DB (`member_name_db.json`) へ 712 名・24 名の戸籍名/通称名 `aliases`・3,895 キー登録。PDF 1枚目 WinRT OCR 照合（`exact`: 556 件 / 82.7%, `partial`: 66 件 / 9.8%, 計 92.6%）および ID 紐づけ完了（紐づけ済 441 件・ユニーク 299 名、内 `matched_official_name`: 388, `matched_alias`: 39, `matched_variant_name`: 13, `matched_pdf_ocr_override`: 1［`103520_0055.pdf` → `611 辻元 清美`］、未該当 231 件）。`test_seijishikin.py` 15 件 OK・`run_test_suite.py` Gate 1〜4 全 PASS。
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
- **主な変更対象**: `.github/workflows/zap-dast.yml`, `.zap/evaluate_zap_report.py`, `.zap/rules.tsv`, `.zap/.gitignore`, `docs/security-scan.md`, `scripts/`, `README.md`, `Drops.md`
- **到達成果・定量数値（要約）**: OWASP ZAP DAST 自動スキャンワークフロー（PR/push: baseline, 週次: full）新設、High リスク 0 件のゲート通過判定、非ローカル URL スキャン拒否安全ガード（`--validate-target`）、静的ホスティング向けルール制御（`rules.tsv` によるノイズ除外および CSP/SRI 等の WARN 管理）、ローカル Docker 再現スクリプト（PowerShell/Bash）および詳細仕様書（`docs/security-scan.md`）配備、`BAN-10`（`escapeHtml` 網羅適用）と連携した多層防御の確立、`test_zap_config.py` 合格。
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
- **主な変更対象**: `style.css`, `index.html`, `app.js`, `testing/run_test_suite.py`
- **到達成果・定量数値（要約）**: `Design.md` 準拠の標準 Slate & Blue トークン体系への移行、`[data-theme="dark"]` & テーマ切替ボタン（`localStorage` 永続化）、Sticky グラスモーフィズムヘッダー、初期ソート（`id` 昇順）・ヘッダー（`ID ▲`）の100%一致、件数ステータスバーのテーブル直上配置、0件選択肢除外（`BAN-02`）、全動的埋め込みへの `escapeHtml` 適用（`BAN-10`）、4段階品質ゲートを検証する `testing/run_test_suite.py` の配備（Gate 1〜4 完全合格）。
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
- **主な変更対象**: `start.bat`, `.gitignore`, `README.md`
- **到達成果・定量数値（要約）**: 全プロジェクトポート規約準拠の `start.bat` 新設、ポート 8007/8057 自動探索、多重起動防止、状態記録ファイル (`.server_port`, `.server_pid`) の配備および `README.md` 更新。
- **背景・課題**: 全プロジェクト横断のポート規約（Orchestration）において、Giin にデフォルトポート `8007`、フォールバックポート `8057` が割り当てられた。ローカルサーバー起動の簡易化、ポート衝突時の自動回避、二重起動防止（起動済みの場合はブラウザを開くだけにする）、および稼働状態ファイル（`.server_port`, `.server_pid`）の記録が求められた。
- **技術的変更内容**:
  1. `start.bat` を新設（Polyglot 構成によりバッチ単体でバックグラウンド起動・排他制御・HTTP疎通確認・ブラウザ自動起動を完結）。
  2. ポート自動探索ロジック（`8007` → `8057` → `8058..8099`）および多重起動防止（ヘルスチェック `/index.html` 応答時は既存サーバー再利用）を配備。
  3. バックグラウンド起動時の PID およびポートを `.server_pid`、`.server_port` に書き込み、Orchestration (`port_manager.py`) と完全連携。
  4. `.gitignore` に `.server_port` および `.server_pid` を追加。
  5. `README.md` の起動手順をポート `8007` に更新し、ワンクリック起動（`start.bat`）の案内を追記。
- **定量成果**: `start.bat` による1クリック起動実現、二重起動防止100%成功、フォールバックポート `8057` 自動切り替え検証完了、`port_manager.py` 連携100%達成。

### 【Drop 20】リファクタリングPhase 3：バックエンドモジュール分離 & 回帰テスト基盤（2026-11-07）
- **主な変更対象**: `scraper.py`, `parsers.py`, `storage.py`, `test_parsers.py`
- **到達成果・定量数値（要約）**: `scraper.py` から `parsers.py`（属性抽出正規化）および `storage.py`（アトミック保存・退避復元）を分離し、`test_parsers.py`（21ケース）を新設。
- **背景・課題**: `scraper.py` が 680行超に肥大化し、スクレイピング通信制御、属性正規化パーサー、ストレージ保存処理が混在していた。保守性向上とパーサー改修時の回帰バグ防止のため、責務の分離と単体テストスイートの構築が必要であった。
- **技術的変更内容**:
  1. `parsers.py` を新設し、生年月日、会派、出身地、学歴、当選回数等の正規化抽出関数を移管・純粋関数化。
  2. `storage.py` を新設し、`data.js` のアトミック保存（一時ファイル経由 `os.replace`）およびテストデータ退避・復元機能を分離。
  3. `scraper.py` を通信とパイプライン統合に特化（約300行へスリム化）。
  4. `test_parsers.py` を新設し、過去の全エッジケース（特殊校名、教職除外、漢数字、和暦併記、市町村解決等）を網羅する21件の単体テストを配備。
- **定量成果**: `scraper.py` コード量 約50% 削減、パーサー単体テスト21件 100% 合格、モジュール責務の完全分離。

### 【Drop 19】Track [Refactoring] (Phase 2): フロントエンド共通化・一覧描画高速化・サニタイズ（2026-11-07）
- **主な変更対象**: `app.js`
- **到達成果・定量数値（要約）**: 出身地別・年代別棒グラフ描画ロジックの汎用コンポーネント化（`renderBarChartRows` 新設・約150行の重複排除）、一覧テーブル・会派テーブル描画の `DocumentFragment` 一括挿入によるリフロー削減・高速化、`escapeHtml` サニタイズ関数の配備
- **背景・課題**: 出身地別棒グラフと年代別棒グラフにおいて、トラック生成、スタックバー幅計算、ツールチップ、数値・割合・女性比率バッジ生成の約150行のコードが二重管理されていた。また、全712名の議員一覧描画において `tbody.appendChild` が毎回実行されることによるDOMリフロー負荷、およびサニタイズ処理の未配備が課題となっていた。
- **技術的変更内容**:
  1. `app.js`: 汎用横棒グラフレンダラー `renderBarChartRows(container, chartData, options)` を新設。出身地別（`renderBirthplaceChart`）および年代別（`renderGenerationChart`）の描画ロジックを1関数に集約し、約150行の重複コードを完全に排除。
  2. `app.js`: `renderMembersList` および `renderPartyTable`、`renderBarChartRows` において `document.createDocumentFragment` によるメモリ上での一括構築・一括挿入へ最適化。712行のテーブル再描画およびグラフ更新時のDOMアクセス回数を最小化。
  3. `app.js`: XSS防御ヘルパー `escapeHtml(str)` を配備。
- **定量成果**: 重複描画コード約150行削減、DOMアクセス回数の劇的低減（712回 $\to$ 1回）、全DOMモックテスト100%合格、描画パフォーマンス向上。

### 【Drop 18】Track [Refactoring] (Phase 1): バグ解消・初期ソートUI同期・CSS重複排除・コード衛生化（2026-11-07）
- **主な変更対象**: `scraper.py`, `app.js`, `style.css`, `AGENTS.md`, `README.md`
- **到達成果・定量数値（要約）**: `scraper.py` の `kanji_to_int` 二重定義解消（4桁漢数字対応に一本化）、初期ソート（年齢降順）とヘッダー表示（`年齢 ▼`）のUI同期、`style.css` のチャート共通スタイル一本化（約70行削減）、旧コメント修正および `AGENTS.md` リネーム反映
- **背景・課題**: システムの機能拡充に伴い、バックエンドにおける潜在的な関数二重定義、フロントエンド初期ロード時のソート状態とテーブルヘッダーの乖離、およびCSSにおける約70行に及ぶ重複コードなどの技術的負債が蓄積していた。全機能の完全互換を維持したまま基盤を健全化するリファクタリングが求められた。
- **技術的変更内容**:
  1. `scraper.py`: L80 と L229 に重複定義されていた `kanji_to_int` を解消。4桁漢数字（例: `一九八八` $\to$ 1988）および十進漢数字（`二十三` $\to$ 23）の双方に完全対応した高機能版（L80）に一本化し、潜在的なパース不具合を未然に防止。
  2. `app.js`: 初期ロード（`fetchData`）において、年齢降順ソート直後に `currentSort = { field: 'age', direction: -1 }; updateSortHeaders();` を明示的に実行。初期表示におけるヘッダー表示（`年齢 ▼`）と実際のテーブル並び順を完全同期。また、旧仕様の「青色」コメントを「オレンジ色」へ更新。
  3. `style.css`: `#birthplace-chart` と `#generation-chart` で完全重複していた数値・内訳・バッジ行スタイル（約70行）を `.bar-chart-container` の共通クラスへ一本化。列幅の個別指定（`80px` vs `60px`）のみをIDセレクタに残してCSSコードをスリム化。
  4. `AGENTS.md` / `README.md`: プロジェクト固有規約ファイル名の `AGENTS.md` へのリネーム差分およびドキュメント内リンクを整理・同期。
- **定量成果**: 重複コード約70行削減、単体テスト・DOMモックテスト100%合格、初期ソート状態のUI完全一致、漢数字パースの信頼性向上。

### 【Drop 17】Track [UI-Theme]: Wikipedia補完情報のフォント色および凡例のオレンジ色化（2026-10-23）
- **主な変更対象**: `style.css`, `index.html`, `Agent.md`, `README.md`
- **到達成果・定量数値（要約）**: Wikipedia/Wikidata 由来の補完データ（生年月日の月日・性別・出身地・出身校）の文字色（`.source-wiki`）および凡例バッジ色を青色から視認性に優れたオレンジ色（`#c2410c` / `#ea580c`）へ変更
- **背景・課題**: 二次情報源（Wikipedia / Wikidata）から補完された属性（生年月日の月日、性別、出身地、出身校等）は青色フォント（`.source-wiki`）で識別表示されていたが、「Wikipediaから取得した情報のフォント色はオレンジにしてください」というユーザーからの要望が寄せられた。
- **技術的変更内容**:
  1. `style.css` において、`.source-wiki` の文字色を `#2563eb`（青）から白背景での視認性・コントラスト比に優れた濃いめのオレンジ色（`#c2410c`）、凡例バッジ（`.legend-badge.wiki`）の背景色を鮮明なオレンジ色（`#ea580c`）へ変更。
  2. `index.html` の会派別セクションおよび個別リストセクションの出典凡例テキストを「青色文字」から「オレンジ色文字」へ更新。
  3. `Agent.md`（二次ソース表記規約）および `README.md`（補完説明）の仕様記述を「オレンジ色フォント」へ同期改訂。
- **定量成果**: Wikipedia補完データの全表示セル（性別712名、出身地21名、月日補完14名等）のフォント色がオレンジ色へ統一され、公式Web由来の通常色（黒）との識別性と可読性が両立。

### 【Drop 16】Track [Dynamic-Age]: 年齢計算基準日およびヘッダー表示の「当日時点」リアルタイム化（2026-10-22）
- **主な変更対象**: `app.js`, `Agent.md`, `README.md`
- **到達成果・定量数値（要約）**: 年齢基準日を固定の「当年1月1日時点」からアクセス時の「当日時点」へ移行、ヘッダーに「年齢基準日: YYYY年M月D日時点」と当日日付を表示、誕生日を迎えた議員の満年齢・平均・中央値・年代分布を即時自動反映
- **背景・課題**: これまで「当年1月1日時点」を固定基準日として満年齢および統計値を算出していたが、「年齢基準日: 2026年1月1日時点を当日時点にしてください」というユーザーからの要望が寄せられた。アクセスした当日のリアルタイムな満年齢を即時算出する仕様への移行が求められた。
- **技術的変更内容**:
  1. `app.js` の `fetchData()` において、基準日 `refDate` を `new Date(now.getFullYear(), 0, 1)` から `new Date(now.getFullYear(), now.getMonth(), now.getDate())` へ変更。
  2. `updateHeader()` を改修し、ヘッダーの基準日表示を `${refDate.getFullYear()}年${refDate.getMonth() + 1}月${refDate.getDate()}日時点` に更新（例: 「年齢基準日: 2026年10月22日時点」）。
  3. `calculateAge()` により、当日時点で誕生日を迎えた議員（全712名中569名）の満年齢を1歳加算してリアルタイム反映。サマリーカードの平均年齢・中央値・最高年齢、年代別棒グラフ（60代が221名で最多年代へ推移）、個別一覧テーブルのソートに完全自動連動。
  4. `Agent.md`（第1章3項）および `README.md` の仕様記述を「当日時点」へ同期改訂。
- **定量成果**: 当日時点（2026年10月22日）の満年齢リアルタイム算出完了（全体平均年齢: 56.4歳 / 衆議院: 56.4歳 / 参議院: 56.6歳 / 最多年代: 60代 221名）。

### 【Drop 15】Track [Analytics-Expansion]: 出身地別棒グラフ 男女色分け表示 & 地域別女性比率可視化（2026-10-22）
- **主な変更対象**: `index.html`, `app.js`, `style.css`
- **到達成果・定量数値（要約）**: 出身地別グラフへの性別表示（色分けあり/なし切替）、男性・女性スタックバー＋凡例、地域別女性比率バッジ常時表示、女性比率順ソート（降順/昇順）、トラック右端整列グリッドを配備
- **背景・課題**: Drop 14 で年代別棒グラフに導入された「男女色分け表示（スタックバー＋凡例）」および「女性比率可視化」について、出身地別データ（棒グラフ）においても同様に男女で色分け表示できるようにしたいという要望が寄せられた。
- **技術的変更内容**:
  1. `index.html` の「出身地別データ（棒グラフ）」セクション（`#birthplace-section`）に「性別表示（色分けあり/なし）」切替コントロール（`#birthplace-gender-mode`）および凡例エリア（`#birthplace-legend`）を追加。並び順に「女性比率が高い順 / 低い順」を追加。
  2. `app.js` の `renderBirthplaceChart()` を拡張。各地域（47都道府県＋外国・不明）の男女別人数・女性比率を集計し、色分けモード時は男性（青系）・女性（ピンク系）のスタックバーおよび凡例を描画。単色モード時も女性比率バッジを常時表示。
  3. `style.css` に `#birthplace-chart .bar-row` の固定グリッド幅（`80px 1fr 340px`）および等幅数字（`tabular-nums`）を適用し、グレー背景トラックの右端および右側数値情報の縦列整列を完全保証。
- **定量成果**: 出身地別データにおける男女色分け・女性比率可視化を完備（最多出身地: 東京都 105名[男81/女24, 22.9%]、女性比率上位: 青森県 42.9%[3/7名]、宮城県 41.2%[7/17名]、広島県・三重県・長崎県 37.5%）。

### 【Drop 14】Track [Analytics-Expansion]: 年代別棒グラフ追加 & 性別色分け表示・年代別女性比率可視化（2026-10-21）
- **主な変更対象**: `index.html`, `app.js`, `style.css`
- **到達成果・定量数値（要約）**: 20代〜80代の各世代棒グラフ（全712名完全対応）、年代別女性比率バッジ（単色/色分け共通）、女性比率順ソート（降順/昇順）、性別の色分け表示（スタックバー＋凡例）と色分けなし（単色バー）の切替UIを新設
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
- **主な変更対象**: `wiki_client.py`, `data.js`
- **到達成果・定量数値（要約）**: 旧manualLock33名全件精査、若林健太氏（長野県・1/11）および他14名（計15名）の属性（日・月日・生年月日・出身校）をWikipediaから安全補完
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
- **主な変更対象**: `scraper.py`, `data.js`, `Agent.md`, `README.md`
- **到達成果・定量数値（要約）**: 33名全員の公式Web抽出差分ゼロ確認、`manualLock: true` 完全撤廃（0件化）、再クロール時にも二次ソース補完属性（性別・月日・出身地）を完全自動継承するインテリジェントマージ配備
- **背景・課題**: Drop 7 で導入された手動保護フラグ（`manualLock: true`）は、初期開発時のパース例外から33名のデータを保護していたが、「手動フラグを外して、次回クロールしても破損しないようにクロールルールを修正できないか」というユーザーからの自律化要望が寄せられた。パーサーの信頼性を再検証し、特定個人に依存しない全議員共通の自律的データ保護ルールへの昇華が求められた。
- **技術的変更内容**:
  1. **パーサー信頼性の完全実機検証**: 33名全員（赤澤亮正氏、浮島智子氏、上川陽子氏、鈴木大地氏等）に対し、現行の抽出関数（`extract_elections`, `parse_japanese_birthdate`, `extract_birthplace`, `extract_school_and_faculty`）を直接実行。33名全員が現在の確定データと「差分ゼロ（100%完全一致）」で自動抽出されることを実証。
  2. **インテリジェントマージルールの配備（CR-DI-5）**: `scraper.py` の全件クロールおよび個別ID更新（`-i`）処理を改修。公式Webから取得できる一次ソース属性（議院、会派、当選回数、URL、一次生年月（日））を最新化しつつ、公式Webに存在しない二次ソース補完属性（性別、生年月日の月日補完、出身地補完、出身校補完）は、公式側の生年・月一致バリデーションおよび欠損判定を経て安全に引き継ぐインテリジェントマージを実装。
  3. **`manualLock: true` フラグの完全撤廃**: `data.js` 内の33名すべての `"manualLock": true` を削除（0件化）。`scraper.py -i 006,036,070,126,546,594,633` 等の実機再クロールテストを行い、手動フラグ無しでも1項目も破損・欠損しないことを完全実証。
- **定量成果**: `manualLock: true` 件数 33件 $	o$ **0件（完全撤廃）**、全712名のデータ整合性・指定列順UI・DOM結合テスト100%維持、クロール自律性の確立。

### 【Drop 11】Track [Attribute-Expansion]: 性別属性追加 & 指定列順UI・ソート・フィルタ・比率表示（2026-10-21）
- **主な変更対象**: `wiki_client.py`, `scraper.py`, `data.js`, `index.html`, `app.js`
- **到達成果・定量数値（要約）**: Wikipedia/Wikidataより全712名の性別100%特定（男性574/女性138）、指定列順（ID〜年齢・性別・出身地〜学部名）配備、性別ソート・フィルタ・女性比率サマリー（衆14.2%/参29.1%）実装
- **補足**: 完了済 CR 記録: `CR-SF-4`（性別属性拡張・ソート・フィルタ・女性比率表示）。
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
- **主な変更対象**: `index.html`, `app.js`
- **到達成果・定量数値（要約）**: 個別リストへの出身地（地域順49区分・人数表示）フィルタ新設、氏名・会派・学部名（未設定末尾制御）ソート実装、全項目連動検証完了
- **補足**: 完了済 CR 記録: `CR-SF-3`（氏名・会派・学部名ソート拡張）、および `CR-SF-2` のうち出身地ドロップダウンフィルタ配備分を含む。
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
- **主な変更対象**: `wiki_client.py`, `scraper.py`, `app.js`, `index.html`, `data.js`, `Agent.md`
- **到達成果・定量数値（要約）**: 生年月日の月日・日補完（年・月一致バリデーション）、生年の通常色維持＋補完月日（日）のみ青色フォント表示UI実装、手動保護33名完全堅持
- **背景・課題**: 衆参公式Webの議員プロフィールでは、生年月日が「昭和29年6月生」「1965年生」のように年または年月のみ記載されているケースが約340名超存在していた。ユーザーからの要望に基づき、Wikipediaから月日・日を補完しつつ、「生年のフォント色は通常色のまま維持し、補完した月日・日のみを青色フォントで表示する」UI表現が求められた。
- **技術的変更内容**:
  1. **政治家曖昧さ回避 & 年月一致バリデーション（CR-SW-4）**: `wiki_client.py` を強化し、同姓同名記事（例: 青山周平氏、東徹氏）に対する `(政治家)` 優先解決を実装。さらに `validate_and_extract_birthdate_supplement()` を新設し、公式データの年（および月）と Wikipedia の生年月が完全一致する場合にのみ月日の補完を承認する厳格なバリデーションガードを導入。
  2. **月日補完パイプライン統合**: `scraper.py` の `--wiki-enrich` を拡張し、`birthdate_day`（日のみ補完）または `birthdate_month_day`（月日補完）の属性単位メタデータを `secondary_fields` に記録。手動確定した `manualLock: true`（33名）は完全保護。
  3. **生年通常色維持・月日色分けUI**: `app.js` の議員一覧テーブル描画ロジックにおいて、正規表現による文字列分割を行い、公式由来の生年 `YYYY年`（および公式月 `M月`）は通常色（黒）のまま描画し、補完された `D日` または `M月D日` のみを `<span class="source-wiki" title="...より補完">...</span>` で青色フォント表示。年齢数値も生年に基づくため通常色を維持。凡例を `index.html` に更新。
- **定量成果**: 約300名超の生年月日月日を Wikipedia から安全補完、生年フォント色維持および補完月日のみの青色フォント表示を 100% 達成、手動保護33名完全堅持。

### 【Drop 8】Track [Secondary-Source-Wikipedia]: Wikipedia / Wikidata 二次データソース連携基盤（2026-10-21）
- **主な変更対象**: `wiki_client.py`, `test_wiki_client.py`, `scraper.py`, `data.js`, `Agent.md`, `README.md`
- **到達成果・定量数値（要約）**: Wikipedia/Wikidata 公認二次ソース連携クライアント新設、公式障害時自動フォールバックおよび欠損補完（`--wiki-enrich`）実装、公式記載なしの出身地「不明」21名・生年月日2名を全件解決、手動保護33名完全堅持
- **背景・課題**: 衆議院・参議院の公式サイトを唯一の情報源として運用してきたが、公式サーバーの一時的な通信障害や、公式プロフィールにそもそも出身地や生年月日が記載されていない議員（出身地「不明」21名等）が存在し、自動パイプラインのみではデータが欠損したままとなっていた。特定政党に偏らない客観的かつ網羅的な二次データソースの公認連携が求められた。
- **技術的変更内容**:
  1. **連携クライアント新設（CR-SW-1）**: `wiki_client.py` を新規作成。Wikipedia MediaWiki API（`ja.wikipedia.org`）による Infobox 政治家・導入部抽出と、Wikidata SPARQL API（`P569` 生年月日、`P19` 出生地、`P69` 出身校）のハイブリッド連携を実装。Wikitextのクレンジング、通称名検索、既存のドメイン正規化関数（`extract_birthplace`, `extract_school_and_faculty`）との完全統合を実現。単体テスト `test_wiki_client.py`（合格率100%）を整備。
  2. **自動フォールバック & 補完機能 & UI出典色分け（CR-SW-2）**: `scraper.py` に公式取得障害時および属性欠損時の自動フォールバックロジック、全件欠損属性を一括補完する `--wiki-enrich` コマンドを追加。手動確定した `manualLock: true` レコード（33名）は最優先でスキップ・保護し、二次ソース補完時には `secondary_source: "wikipedia"` および `secondary_fields: ["birthplace"]` 等の属性別メタデータを記録。さらにフロントエンド（`index.html`, `app.js`, `style.css`）において、一次情報源由来（通常色）と Wikipedia 由来（青文字 `.source-wiki`、ツールチップ付）を明確に識別できる凡例およびスタイルを配備。
  3. **規約・マスタードキュメント同期（CR-SW-3）**: `Agent.md` の情報源原則を「一次情報源（衆参公式）＋公認二次情報源（Wikipedia/Wikidata）」に改訂し、`README.md`、`Drops.md` を更新。
- **定量成果**: 出身地「不明」21名（井原巧氏、世耕弘成氏、上野宏史氏等）および生年月日欠損2名（大島敦氏、高山聡史氏）を Wikipedia / Wikidata より 100% 補完特定、`data.js` 整合性 712名および `manualLock` 33名完全維持。

### 【Drop 7】Track [Data-Integrity]: data.js 一本化・manualLock 保護・アトミック保存・リポジトリ整理（2026-10-18）
- **主な変更対象**: `scraper.py`, `app.js`, `data.js`, `.gitignore`, `README.md`, `Agent.md`
- **到達成果・定量数値（要約）**: 33名の手動修正レコード `manualLock: true` 保護、`data.json` 廃止と `data.js` への一本化（重複600KB+削減）、一時ファイルアトミック置換（`os.replace`）、退避ファイルGit除外、標準Chrome 128ヘッダー適用
- **背景・課題**: `scraper.py` での全件再スクレイピング時に、これまで手動で調査・修正した33名の議員属性データが公式ページの記述によって上書き・消失する危険があった。また、`data.json` と `data.js` の二重管理による容量冗長性、保存中断時のJSON/JS破損リスク、手元退避ファイル（`data_full.*`）がGit管理下に置かれていた衛生上の問題が存在していた。
- **技術的変更内容**:
  1. **手動修正データ保護（CR-DI-1）**: 過去に手動で調整した33名の議員レコードに `"manualLock": true` フラグを付与。`scraper.py` の全件再取得・更新時に `manualLock: true` の既存レコードを完全保持して自動上書きを防止する保護マージロジックを実装。
  2. **`data.js` 一本化 & アトミック保存（CR-DI-2）**: 利用実態とローカル `file://` / GitHub Pages 双方での動作安定性に基づき、`data.json` を完全廃止して `data.js`（`window.DIET_DATA`）のみに一本化。`app.js` のフェッチ処理を直接グローバル変数参照へ簡素化。`scraper.py` に `atomic_save_diet_data()` を新設し、一時ファイル（`.tmp`）へ全量書き出し後に `os.replace` でアトミック置換することで保存中断時の破損を防止。
  3. **リポジトリ整理 & 衛生化（CR-DI-3）**: `data.json`, `data_full.json`, `data_test.json` を削除。作業退避用の `data_full.js`, `data_test.js` および `*.tmp` を Git 管理から除外し `.gitignore` に追加。コミット対象を公開用 `data.js` のみに集約してリポジトリサイズを大幅削減。
  4. **標準ヘッダー & 安全性維持（CR-DI-4）**: `scraper.py` の全HTTPリクエストに最新標準ブラウザ（Chrome 128相当）の User-Agent およびヘッダー群（`DEFAULT_HEADERS`）を適用し、1.0秒以上のアクセス待機を維持。
- **定量成果**: 手動保護対象 33名 100% ロック付与、データファイル一本化による重複リソース600KB超削減、アトミック書き込み導入による破損リスクゼロ化、`data.js` の712名データ整合性確認。

### 【Drop 6】開発運用規約整備（`Drops.md`・`Agent.md` 策定 & `GLOBAL_RULES.md` 連携）（2026-10-18）
- **主な変更対象**: `Drops.md`, `Agent.md`
- **到達成果・定量数値（要約）**: `GLOBAL_RULES.md` §3-7 に完全準拠した `Drops.md`（標準4大構成）の新設、共通規範を `GLOBAL_RULES.md` へ完全委譲しプロジェクト固有ドメイン規約に特化した `Agent.md` の新設
- **背景・課題**: プロジェクトの継続的改善ロードマップおよび実施記録を一元管理する `Drops.md`、ならびに本プロジェクト固有のドメイン規約を定義する `Agent.md` が未整備であった。またコードベース評価により抽出された改善課題を体系的に管理する必要があった。
- **技術的変更内容**:
  1. `d:\dev\Giin\Drops.md` を新規作成し、`GLOBAL_RULES.md` §3-7 の標準4大構成に従って将来構想5大 Track（データ保護、テスト基盤、UI整合性/高速化、検索拡張、分析チャート拡充）および過去 Drop 1〜6 の実績を体系化。
  2. `d:\dev\Giin\Agent.md` を新規作成し、共通規範（コミュニケーション、文字コード、Implementation Plan事前承認、Gitブランチ運用、2大責務等）は `GLOBAL_RULES.md` へ完全委譲し、本プロジェクト固有のデータ保持・動的年齢計算原則、`data.json` と `data.js` の完全同期原則、会派略称・出身地・出身校の抽出正規化ルール、および CLI オプション運用規約を定義。
- **定量成果**: `Drops.md`（5大将来Track、Change Request 12項目、過去実績6件）および `Agent.md`（4大ドメイン規約）の配備完了。

### 【Drop 5】公開基盤整備 & 名称・出典改訂（2026-10-04）
- **主な変更対象**: `index.html`, `README.md`, Git リポジトリ
- **到達成果・定量数値（要約）**: GitHub リポジトリ開設 & GitHub Pages 公開、日本国民参考データの国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8（平均48.2歳・中央値49.4歳）同期、システム名称の「国会議員 属性データ可視化ダッシュボード」変更
- **背景・課題**: ローカルのみで閲覧されていたシステムを GitHub Pages 上で一般公開し、参考情報の日本国民統計を公的資料に合わせる必要があった。また機能の多面化に伴いシステム名称を実態に合わせる要望があった。
- **技術的変更内容**:
  1. Git リポジトリ初期化・`.gitignore` 作成・コミットを実施し、`gh repo create` により GitHub リポジトリ（`m03k0103/Giin`）へプッシュ、GitHub Pages を有効化。
  2. 国立社会保障・人口問題研究所「人口統計資料集(2024)」表12-8（2022年データ）に基づき、日本国民の平均年齢を **48.2歳**、中央値（中位数年齢）を **49.4歳** に更新し、出典リンクを掲載。有権者行を削除。
  3. システム名称を「国会議員 年齢データ可視化システム」から **「国会議員 属性データ可視化ダッシュボード」** へ変更し、`index.html`（title, h1）および `README.md` に反映。
- **定量成果**: GitHub Pages 公開完了（[https://m03k0103.github.io/Giin/](https://m03k0103.github.io/Giin/)）、公的統計資料リンク配備、名称変更完了。

### 【Drop 4】属性抽出拡張 & 出身校パーサー正規化（2026-08-16）
- **主な変更対象**: `scraper.py`, `index.html`, `app.js`
- **到達成果・定量数値（要約）**: 当選回数（`elections`）取得・ソート対応、年齢計算基準日の「当年1月1日時点」統一、出身校フィルタ（所属人数順）新設、大学略称展開・旧字体統一・接頭辞除去・現校名括弧書き対応・教職除外（延べ80名超正常化）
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
- **主な変更対象**: `scraper.py`, `index.html`, `app.js`, `style.css`
- **到達成果・定量数値（要約）**: 出身地別棒グラフ（議院別・ソート・表示モード切替）新設、市区町村逆引き（`CITY_TO_PREF`）・都府県省略対応、出身地「不明/外国」37名の全件精査により14名の国内都道府県を特定
- **背景・課題**: 都道府県別の議員分布をグラフで把握したいという要望、および経歴から出身地が「不明/外国」と誤判定されている議員の是正が必要であった。
- **技術的変更内容**:
  1. `index.html` および `app.js`、`style.css` に横棒グラフによる出身地別データセクションを新設（全体/衆/参切り替え、人数順/地域順ソート、表示対象切替、割合表示対応）。
  2. `scraper.py` の `extract_birthplace()` に政令市・主要市町村辞書（`CITY_TO_PREF`）と都府県省略パターン（「東京に誕生」「熊本生まれ」等）を配備。
  3. 出身地が「不明」または「外国」と判定されていた全37名を1名ずつ精査し、14名を国内都道府県に是正（4名は公式記述通り外国出身、残り21名は公式経歴に出身地記載なし）。
- **定量成果**: 出身地横棒グラフ配備、不明/外国判定者 37名中14名の都道府県特定完了。

### 【Drop 2】パーサー強化 & 個別ID更新機能（2026-08-16）
- **主な変更対象**: `scraper.py`
- **到達成果・定量数値（要約）**: 指定IDピンポイント再取得（`-i` / `--id`）新設、生年のみ表記（「1965年」等）・和暦西暦併記・漢数字パース対応（ID 649, 065 等）、25歳未満誤判定の解消
- **背景・課題**: 全件スクレイピング（約700名）には15〜20分を要するため、パーサー改修時に特定議員のみを即座に再取得・検証できる機能が必要であった。また、生年月日が未取得となる議員や、生年のみ・和暦西暦併記のパース漏れが存在していた。
- **技術的変更内容**:
  1. `scraper.py` に `-i` / `--id` オプションを新設し、単一・カンマ区切り指定IDの議員ページのみを直接再取得して `data.json` / `data.js` を数秒で更新・同期するロジックを実装。
  2. `parse_japanese_birthdate()` を強化し、生年のみのプロフィール（「1965年」）、和暦と西暦の併記、漢数字表記を適切に解析して生年月日を補足。
- **定量成果**: 個別ID更新処理（所要時間約1〜2秒/人）の実現、生年月日未取得・誤判定ゼロ化。

### 【Drop 1】初期基盤構築（2026-08-16）
- **主な変更対象**: `scraper.py`, `index.html`, `app.js`, `style.css`
- **到達成果・定量数値（要約）**: 衆議院465名・参議院247名（計712名）の生年月（日）データ取得基盤、年齢サマリー、会派別データ、全議員ソート・絞り込みテーブル構築、テスト取得（`-t`）・復元（`-r`）実装
- **背景・課題**: 日本の国会議員（衆議院・参議院）の年齢・基本情報を公式ウェブサイトのみを情報源として収集し、中立・客観的に可視化するツールの構築が求められた。
- **技術的変更内容**:
  1. `scraper.py` を実装し、衆議院・参議院の公式議員一覧および個別プロフィールから氏名、ふりがな、会派、生年月（日）をスクレイピングするパイプラインを構築。サーバー負荷軽減のため 1.0秒のスリープを設置。
  2. テストモード（`-t` / `--test`、各院5名取得）および全件データ自動退避・即時復元（`-r` / `--restore`）機能を実装。
  3. フロントエンド（`index.html`, `app.js`, `style.css`）を Vanilla JS で構築し、当年年齢計算、サマリーカード、会派別集計、全議員ソート・絞り込みテーブルを実装。
- **定量成果**: 衆議院465名・参議院247名（計712名）の初期データ収集完了、動的年齢計算ダッシュボードの構築完了。
