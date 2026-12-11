# Giin / FundMesh / 政治資金データ基盤 改善・開発マスタードキュメント (Drops.md)

<<<<<<< HEAD
> 最終更新: 2026-12-08  
=======
> 最終更新: 2026-12-10  
>>>>>>> main
> 運用規約は [`GLOBAL_RULES.md`](file:///C:/Users/m03k0/.gemini/antigravity/rules/GLOBAL_RULES.md) 第3章7項、および [`AGENTS.md`](file:///d:/dev/Giin/AGENTS.md) に準拠します。  
> 未着手の将来構想テーマは **「Track（トラック）」** として管理し、着手・完了した個別施策単位にはその時点の最新連番を付与して **「Drop（ドロップ）」** としてアーカイブ化します。  
> **運用ルール**: 実装完了した Track は `3. 実装済 Drop一覧` へ記載した上で、`1. 今後の改善・開発構想` および `2. 各Trackの詳細` から削除します（Track 完了時に毎回実施）。  
> 本ドキュメントは、**`[DP]`（政治資金データ基盤）**・**`[FM]`（FundMesh：政治資金ネットワーク可視化）**・**`[GI]`（Giin：国会議員属性ダッシュボード）** の3領域を横断管理する親マスタードキュメントです。

> [!NOTE]
> **現在の開発優先度方針（2026-12-05 改定）**:
> - **優先度 1（最優先）**: `[DP]` **OCR精度向上基盤**（ABRジオコーダー・法人番号API・OpenCV罫線分割、Drop 46 〜 継続強化）。
> - **優先度 2**: `[DP]` **データ基盤 Phase 1**（R7 全支出明細データ化＋総務省全件＆都道府県主要団体の整備、Drop 44 完了済・精度再検証中）。
> - **公開・保守位置づけ**: `[FM]` FundMesh v1.0 公開基盤（Drop 45 ローカル検証済・本番公開は明示指示待ち）／`[DP]` Phase 2（47都道府県全団体約5.2万件拡充）／`[GI]` Giin は保守運用（データ更新時のみ同期）。

---

## 1. 今後の改善・開発構想（Tracks ロードマップ）

| Track ID | 構想テーマ | 主な対象・内容 | 到達目標・期待価値 | ステータス |
|:---:|:---|:---|:---|:---:|
| **Track [DP-Expense-And-Prefecture]** | **`[DP]` 全支出明細データ化（経常経費＋政治活動費）& 47都道府県データ拡充** | **R7 全費目支出抽出・支出先名寄せ・段階的都道府県拡充**<br>- **Phase 1（完了・Drop 44）**: R7 分を最優先とし、`(その14)` 経常経費明細＋`(その15)` 政治活動費の全費目を4並列OCRで抽出・検算（`192,451件`: 総務省 `67,246`＋都道府県 `125,205`）、`political_funds_public.db` (`84.71 MB`) へ反映完了<br>- **Phase 2（公開後拡充）**: 47都道府県全団体（約5.2万件 PDF）の寄附・全支出へ段階拡充 | 政治資金データ基盤の「収入＋全支出」および「総務省＋都道府県」の網羅化、FundMesh・Giin双方への高品質データ供給 | **Phase 1 完了 (Drop 44) / Phase 2 構想** |
| **Track [FM-Public-Launch]** | **`[FM]` FundMesh v1.0 公開基盤（実名/全匿名分離・3カラム政党縦レーン・重なり回避・全支出可視化・本番公開）** | **ローカル実名／公開版全個人匿名化分離・3カラム配置・政党縦レーン・重なり解消・誤投入防止ガード・D1本番デプロイ**<br>- **ローカルD1**: 全個人を実名保持・表示（`seed_batches_local/`）／**公開版D1（Cloudflare）**: 100万円以上寄附者および支出先個人を含め**全個人を匿名化**（`個人（<都道府県>・<職業>）` 等、`seed_batches_public/`）、`seed_d1.py --remote` マニフェスト検証で誤投入を遮断<br>- 左（純粋な出し手）・中（政党・議員・政治団体［片側フロー外部政治団体含む］・両面法人）・右（純粋な受け取り手：全費用支出先含む）の3カラム分類と $O(N)$ 空間グリッド重なり解消<br>- 政党グループ固定＋規模順の縦レーン配置（自民→維新→国民…）＆複数政党跨ぎノードの加重重心Y配置<br>- 支出区分フィルタ・詳細パネル内訳・出典/匿名化ポリシー表示・Cloudflare Workers + D1 本番公開<br>- **Drop 61（完了・`CR-FM-11`）**: 13桁統合 `entity_id` による収支横断ノード名寄せ統合（両面法人の中央カラム統合・報告政治団体間の直接リンク）および `is_other_aggregate=1` の `other_exp:{oid}` 集計順修正 | プライバシー保護と政治資金（収入・全支出）の透明性を両立したネットワーク可視化アプリの一般公開 | **ローカル実装・検証済 (Drop 45, 61) / 本番公開待ち** |
| **Track [FM-Static-No-DB]** | **`[FM]` FundMesh DBなし構成（静的ファイル配信）への移行** | **D1/Worker API を事前生成の静的JSON（タイル分割・検索インデックス・近傍シャード）へ置換**<br>- 1年度あたり約20万件規模を想定し、全件一括JSONではなく地図タイル方式（`overview.json`＋`tiles/{z}/{x}_{y}.json`）でビューポート内のみ取得<br>- 検索は軽量インデックス（ID・名称のみ）、ノードクリック時の近傍は `adj/{hash}.json` シャードから取得<br>- 事前に20万件ダミーデータで静的タイル版／単一JSON版／D1版の初回表示・FPS・検索速度・モバイル動作を実測し移行判断 | Worker・D1・シード投入を不要化し「JSON生成→デプロイ」だけの更新運用、CDNキャッシュによる高速化・無料枠依存の解消 | **構想（実測検証 → 移行判断）** |
| **Track [GI-Data-Sync-Maintenance]** | **`[GI]` Giin データ基盤同期メンテナンス運用** | **データ基盤更新時の適宜反映 & 品質ゲート維持**<br>- `[DP]` データ基盤更新時に `seijishikin_summary.js` / `seijishikin_donors.js` 等を再生成・同期<br>- `testing/run_test_suite.py`（Gate 1〜4）による既存ダッシュボードの整合性維持 | 新規開発工数を抑制しつつ、データ基盤の最新化成果を Giin にも継続反映 | **低優先（随時同期）** |
| **Track [DP-Embedding-Entity-Resolution]** | **`[DP]` NPU/iGPU Embedding 活用 名寄せ補助＆多段偽陽性フィルタ基盤** | **自動統合禁止（候補提示専用）＋多段偽陽性排除ガード＋公的マスタ・人手レビュー連携**<br>- Phase 2 PoC（`CR-OQ-06`）の知見に基づき、NPU/iGPU Embedding による Top-K 候補抽出の後段に ①属性クロスチェック（住所番地・代表者名）、②構造トークン不一致ガード（`県/市`・`医師/歯科医師`・`参議院`・選挙区番号等）、③公的マスタ照合（法人番号 API / ABR ジオコーダー）、④人手レビュー承認→`donor_overrides.json` / `donor_name_aliases.json` 昇格を組み合わせた名寄せ補助基盤を整備 | ルールベースで取りこぼす表記ゆれ候補を誤統合リスクなしで回収し、寄附者・政治団体マスタの名寄せ網羅率を向上 | **構想（Phase 2 PoC 完了・偽陽性対策前提）** |
| **Track [Search-Filter-UX]** | **`[GI]` フリーワード検索（漢字・ふりがな）& 出身地フィルタ拡張** | **氏名/ふりがなインクリメンタル検索 & 出身地フィルタ（グラフ連動）**<br>- 氏名・ふりがなによるリアルタイムインクリメンタル検索ボックスの実装<br>- 出身地ドロップダウンフィルタの追加および棒グラフ行クリック時の連動絞り込み | 特定議員の即時検索、出身地軸での議員探索UXの大幅向上 | **低優先（保留）** |
| **Track [Analytics-Expansion]** | **`[GI]` 属性分析チャートの拡充（学歴・当選回数・年代別）** | **出身校上位ランキング・当選回数分布・年代別ヒストグラム**<br>- 年代別（20代〜80代）の棒グラフ可視化 & 性別色分け切替機能<br>- 出身校別（トップ20等）の棒グラフ可視化<br>- 当選回数別の構成比チャート（新人・中堅・ベテラン比率） | 多角的な議会デモグラフィックス分析ダッシュボードへの進化 | **一部完了(Drop 14) / 低優先（保留）** |
| **Track [Repo-Three-Way-Split]** | **`[DP]` / `[GI]` / `[FM]` 3リポジトリ責務分離 & 公開DB 100MB上限対応** | **Phase 2・公開DB 100MB到達を契機とした3リポジトリ独立化と配布基盤整備**<br>- 将来の Phase 2（47都道府県全団体約5.2万件拡充）または `data/political_funds_public.db`（現在 `84.7 MB`）の GitHub 単一ファイル上限（`100 MB`）到達をトリガーに、現行2リポジトリ構成（`Giin`［`[DP]`+`[GI]`］＋`FundMesh`［`[FM]`］）を 3 リポジトリ（`PoliticalFundsData`［`[DP]`］／`Giin`［`[GI]`］／`FundMesh`［`[FM]`］）へ責務分離<br>- 公開 DB バイナリの Git 管理外化（GitHub Releases / R2 配信または静的 JSON 分割）と、各アプリからの参照パス統一（`GIIN_DIR` / `DATA_REPO_DIR` 等の環境変数契約） | 1リポジトリ＝1責務の明確化、`Giin` GitHub Pages 公開リポジトリの軽量化、GitHub 100MB 上限による運用停止リスクの解消 | **構想（DB 100MB到達 / Phase 2 着手時に移行判断）** |
| **Track [DP-Pref-Org-Category]** | **`[DP]` 都道府県分 政治団体区分（表紙「(その1)」）の正規化 & 入口ラベル混入防止** | **`organizations.org_category` に残存するクロール入口ラベル（`全4区分入口（サブページへ分岐）` 等）の一括置換と恒久ガード**<br>- 都道府県選管クロール時に入口ページ区分（`source_urls.category`）がそのまま `organizations.org_category` へ登録されており、`political_funds_public.db` 7,673件・FundMesh R7 3,946件（例：`小渕優子後援会`）で正規の7区分以外が表示されている<br>- 別セッションで進行中の基本DB・統合DB更新完了後に、`classify_org_categories.py` で収支報告書表紙「(その1)」から正規7区分を取得・更新し、FundMesh 静的JSON / D1 へ反映する | すべての都道府県政治団体の区分を総務省分と同じ収支報告書「(その1)」準拠の7区分へ統一 | **構想（別セッションのDB更新完了後に着手）** |

---

## 2. 各Trackの詳細

### 【Track: Search-Filter-UX】`[GI]` フリーワード検索（漢字・ふりがな）& 出身地フィルタ拡張

> [!NOTE]
> `[GI]` Giin の新規UI機能開発は当面 **低優先（保留）** としています。

議員一覧テーブルの探索性と利便性を向上させる。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-SF-1** | フリーワード検索 | **氏名・ふりがなリアルタイムインクリメンタル検索の実装**<br>データ内に保持されている `furigana` および `name` を対象にした検索インプットを追加し、即時絞り込みを実現 | `index.html`<br>`app.js`<br>`style.css` | 低優先（保留） |
| **CR-SF-2** | 出身地フィルタ | **出身地ドロップダウンフィルタ新設 & 棒グラフクリック連動**<br>47都道府県・外国・不明の出身地フィルタを選択可能にし、さらに棒グラフの地域バーをクリックした際にもテーブルが該当地域で自動絞り込まれるインタラクションを追加 | `index.html`<br>`app.js` | **一部完了(Drop 10)**<br>(フィルタ配備済・残低優先保留) |
| **CR-SF-3** | ソート項目拡張 | **氏名・会派・学部名のテーブルソート機能新設**<br>個別リストテーブルにおいて、氏名（五十音/漢字順）、会派名、学部名（空欄末尾制御）での昇順・降順ソートを可能にし、回遊性を向上 | `index.html`<br>`app.js` | **完了(Drop 10)** |
| **CR-SF-4** | 性別属性拡張 | **性別（男性/女性）属性の追加 & ソート・フィルタ & サマリー比率表示**<br>Wikipedia/Wikidata より全議員の性別を100%収集し、個別リストへの性別列追加（指定順序配置）、性別フィルタ、性別ソート、サマリー女性比率表示を実装 | `wiki_client.py`<br>`scraper.py`<br>`data.js`<br>`index.html`<br>`app.js` | **完了(Drop 11)** |

---

### 【Track: Analytics-Expansion】`[GI]` 属性分析チャートの拡充（学歴・当選回数・年代別）

> [!NOTE]
> `[GI]` Giin の新規UI機能開発は当面 **低優先（保留）** としています。

「国会議員 属性データ可視化ダッシュボード」として、より多面的な統計インサイトを提供する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-AE-1** | 学歴ランキング | **出身大学・学校別の上位ランキング棒グラフ**<br>議員数の多い出身校上位20校の分布と構成比を可視化 | `index.html`<br>`app.js` | 低優先（保留） |
| **CR-AE-2** | 世代構成分析 | **年代別（20代〜80代）ヒストグラム & 当選回数別構成比**<br>衆参両院・会派別の世代別分布および当選回数階層（1〜3回、4〜7回、8回以上等）の構成比を表示 | `index.html`<br>`app.js` | 低優先（保留） |

---

### 【Track: DP-Expense-And-Prefecture】`[DP]` 全支出明細データ化（経常経費＋政治活動費）& 47都道府県データ拡充

FundMesh 公開および政治資金全体の透明化に向けて、これまで寄附（収入・寄附交付金）中心だったデータ抽出を全支出明細（経常経費・政治活動費の全費目）へ拡張し、あわせて総務省届出分に加えて都道府県選管届出分を段階的にデータ化する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-DP-01** | 全支出明細抽出（R7最優先） | **経常経費（その14）・政治活動費（その15）の全費目抽出 & 集約補完**<br>令和7年（R7）分を対象に個別明細全費目を4並列 WinRT OCR＋キャッシュで抽出・検算し、明細外（人件費・光熱水費・記載基準未満等）を「その他の支出」集約レコード (`is_other_aggregate=1`) として補完 | `extract_expenses.py`<br>`political_funds_db.py`<br>`testing/test_extract_expenses.py` | **完了 (Drop 44)** |
| **CR-DP-02** | 支出先名寄せ・統合ビュー | **支出先法人・団体の名寄せ & `expense_details` / `v_org_fund_flows` 統合**<br>`expense_group` / `infer_recipient_type()` / `upsert_all_expenses()` を実装し、全費目 `192,451件` を `expense_details` ＆ `v_org_fund_flows` へ統合（`payee_address` 公開DB物理除外維持） | `donor_name_normalizer.py`<br>`political_funds_db.py` | **完了 (Drop 44)** |
| **CR-DP-03** | 都道府県主要団体（Phase 1） | **47都道府県 R7 主要団体（国会議員関係・政党支部等）の寄附・全支出データ化**<br>総務省全件（`67,246件`）に加え、都道府県優先対象 `7,146件` を4並列走査して `125,205件` の支出明細を抽出し、`data/political_funds_public.db`（`organizations: 12,217`, `reports: 12,636`, `expense_details: 192,451`）へ同期完了 | `extract_expenses.py`<br>`political_funds_db.py`<br>`data/political_funds_public.db` | **完了 (Drop 44)** |
| **CR-DP-04** | 全国全団体拡充（Phase 2） | **47都道府県 全団体（約5.2万件 PDF）の寄附・全支出データ化**<br>FundMesh v1.0 公開後の Phase 2 として、残余の都道府県選管届出全団体（約5.2万件）へ寄附・全支出抽出と名寄せを段階的に拡大する | `extract_prefecture_r7.py`<br>`political_funds_db.py` | 構想（Phase 2） |

---

### 【Track: FM-Public-Launch】`[FM]` FundMesh v1.0 公開基盤（実名/全匿名分離・3カラム政党縦レーン・重なり回避・全支出可視化・本番公開）

`D:\dev\Giin\data\political_funds_public.db` をソースとし、ローカル環境での実名検証と公開環境での完全匿名化（100万円以上寄附者・支出先個人を含む全個人）の両立、および視認性の高いネットワークレイアウト（左＝純粋な出し手、中＝政党・議員・政治団体・両面法人、右＝純粋な受け取り手、政党別縦レーン配置、ノード重なり解消）を備えた上で Cloudflare Workers + D1 へ本番公開する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-FM-01** | 個人情報保護・ローカル/公開分離 | **ローカルDB実名表示 & 公開版D1（Cloudflare）全個人匿名化・誤投入防止ガード**<br>`export_from_giin.py` へ `--target {local, public}` を導入。`local`（`seed_batches_local/`）は全個人を実名保持し、`public`（`seed_batches_public/`）は100万円以上寄附する個人および支出先個人（`indiv_exp:*`）を含め**全個人を匿名化**（`個人（<都道府県>・<職業>）` 等）。さらに `seed_d1.py --remote` に `manifest.json` 検証ガードを組み込み、ローカル用実名バッチのリモート誤投入を遮断 | `d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\scripts\seed_d1.py`<br>`d:\dev\FundMesh\scripts\test_export_from_giin.py` | **完了 (Drop 45)** |
| **CR-FM-02** | 3カラム役割配置 | **左（出し手）・中（政治団体等）・右（受け取り手）の3カラム分類**<br>非政治団体の純粋な資金提供者を左列、政党・国会議員・政治団体（外部政治団体含む）および両面法人を中央列、非政治団体の純粋な支出先（全費目対象）を右列へ配置し、`MultiDirectedGraph` で多重エッジを描画 | `d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\src\App.tsx` | **完了 (Drop 45)** |
| **CR-FM-03** | 政党別縦レーン配置 | **政党グループ固定順＋規模順の縦レーン配置 & 跨ぎノード加重重心Y**<br>中央列を `自民 → 維新 → 国民 → 立憲 → 公明 → 参政 → 共産 → いのち → 保守 → 社民 → みらい → その他/無所属` の縦レーンで配置し、複数政党跨ぎノードを金額加重重心Yへ配置 | `d:\dev\FundMesh\scripts\export_from_giin.py` | **完了 (Drop 45)** |
| **CR-FM-04** | ノード重なり回避 | **$O(N)$ 空間ハッシュグリッド反発によるノード完全重なり防止**<br>各カラム内で描画半径＋余白を考慮した空間グリッド衝突解消（`_resolve_overlaps`）を実行し、10万ノード規模でも高速にノード重なりを解消 | `d:\dev\FundMesh\scripts\export_from_giin.py` | **完了 (Drop 45)** |
| **CR-FM-05** | UI機能・ポリシー明示 | **支出区分フィルタ・詳細パネル内訳・出典/免責/匿名化ポリシー表示**<br>支出区分フィルタ（`寄附・交付金` / `政治活動費` / `経常経費` / `その他の支出`）、`DetailPopup` の支出区分表示、左下出典・匿名化方針・免責表示を実装（凡例の「外部政治団体」表記は削除済） | `d:\dev\FundMesh\src\` | **完了 (Drop 45)** |
| **CR-FM-06** | 本番デプロイ・公開 | **Cloudflare Workers + D1 本番構築・シード投入・v1.0 公開**<br>`migrations/seed_batches_public/` を Cloudflare 本番 D1 へ投入・Workers デプロイを実施し、FundMesh v1.0 を公開する（※ユーザーの明示指示後に実施） | `d:\dev\FundMesh\wrangler.jsonc`<br>`d:\dev\FundMesh\scripts\seed_d1.py` | **最優先（本番公開待ち）** |
| **CR-FM-07** | 描画・段階読込軽量化 | **Phase A（Sigma.js 描画設定・ホバー部分更新・直接ノード参照）& B-1（初期自動読込 Tier 1〜2 限定＋Tier 3 オンデマンド展開）**<br>Sigma.js の `zIndex: false`・`enableEdgeEvents: false`・`hideEdgesOnMove/hideLabelsOnMove`・非選択エッジ線描画化・選択中ホバー部分更新・`getNodeById` 直接参照を実装。あわせて初期自動読込を Tier 1〜2 で停止し、Tier 3（小口・個人）はノード選択時の `/neighbors` 1-hop 展開またはヘッダーの「全詳細読込 (Tier 3)」ボタンでオンデマンド取得へ変更（ローカル検証結果: R7 初期読込 `99,794 → 25,044ノード (-74.9%)` / `116,468 → 28,937エッジ (-75.2%)`、R6 `6,775 → 2,323ノード (-65.7%)` / `6,863 → 2,396エッジ (-65.1%)`） | `d:\dev\FundMesh\src\components\GraphStage.tsx`<br>`d:\dev\FundMesh\src\App.tsx`<br>`d:\dev\FundMesh\src\components\HeaderBar.tsx`<br>`d:\dev\FundMesh\src\components\DetailPopup.tsx` | ローカル実装・検証済（`master` マージ済） |
| **CR-FM-08** | その他収支ポップアップ移行 | **「その他収支」のグラフノード廃止・詳細ポップアップ専用表示への移行**<br>`other_income` / `other_expense` ノードおよび対応エッジを `/api/graph`・`/api/search`・グラフ描画・ヘッダーフィルタ（「その他収支」チェックボックス／「その他の支出」区分）から除外し、政治団体選択時に `/api/node/:id/neighbors` で取得する `other_income_amount` / `other_expense_amount` を詳細ポップアップの KPI 直下「その他収支（総括表との差額）」セクションへ表示（ローカル検証結果: R7 Tier 1〜2 `25,044 → 23,923ノード (-1,121)` / `28,937 → 27,816エッジ (-1,121)`、R6 `2,323 → 1,490ノード (-833)` / `2,396 → 1,563エッジ (-833)`） | `d:\dev\FundMesh\worker\index.ts`<br>`d:\dev\FundMesh\src\types\graph.ts`<br>`d:\dev\FundMesh\src\App.tsx`<br>`d:\dev\FundMesh\src\components\HeaderBar.tsx`<br>`d:\dev\FundMesh\src\components\GraphStage.tsx`<br>`d:\dev\FundMesh\src\components\DetailPopup.tsx` | ローカル実装・検証済（`master` マージ済） |
| **CR-FM-09** | 静的スナップショット化・フルスキャン回避 | **初期表示・メタ・検索（案 2a：遅延ロード全ノード検索インデックス）の静的JSON配信化 & クリック時オンデマンド D1 検索**<br>`export_from_giin.py` で事前計算済みの `public/data/*.json`（`meta.json`, `graph_{fy}_t1.json`, `graph_{fy}_t2.json`, `search_{fy}_all.json`, `manifest.json`）をカラム＋配列形式で出力し（`.gitignore` 管理）、初期表示・検索での D1 フルスキャンを撤廃（検索欄フォーカス時に `search_{fy}_all.json` を1回のみ遅延取得してクライアント内でフィルタリング、SPAフォールバック時は Content-Type 検査で既存 `/api/*` へ自動フォールバック）。政治団体クリック時のみ `GET /api/node/:id/neighbors` で D1 インデックス検索（`idx_edges_fy_src` / `idx_edges_fy_tgt` + 主キー検索）を実行（R7 実測: `graph_R7_t1.json` `3.64 MB`, `graph_R7_t2.json` `9.36 MB`, `search_R7_all.json` `11.69 MB`, Tier 1〜2 `23,923ノード / 27,816エッジ`） | `d:\dev\FundMesh\.gitignore`<br>`d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\scripts\test_export_from_giin.py`<br>`d:\dev\FundMesh\src\lib\api.ts`<br>`d:\dev\FundMesh\src\lib\__tests__\staticSnapshot.test.ts`<br>`d:\dev\FundMesh\src\App.tsx`<br>`d:\dev\FundMesh\src\components\HeaderBar.tsx` | ローカル実装・検証済（`main` マージ済） |
| **CR-FM-10** | 将来課題：D1 FTS5 サーバー検索 | **【将来の検討課題】D1 SQLite FTS5（案 2b）によるサーバーサイド全文検索**<br>将来 1 年度あたりノード数が数十万件規模へ拡大し、クライアント側遅延ロード方式（案 2a: `search_{fy}_all.json`）のファイルサイズ（Cloudflare Workers Assets 25 MiB 上限）やブラウザメモリ負荷が課題となった場合に検討する案。D1 側へ SQLite `FTS5` 仮想テーブル（`trigram` トークナイザ）を追加し、部分一致でもフルスキャンを回避して上位件数のみ返却する構成とする（`trigram` が対象外となる日本語 1〜2 文字検索「岸田」「自民」「東京」等向けのフォールバック設計を前提とする） | `d:\dev\FundMesh\migrations/`<br>`d:\dev\FundMesh\worker\index.ts` | 構想（将来の検討課題） |
| **CR-FM-11** | 13桁統合ID名寄せ・差額集計修正 | **13桁統合 `entity_id` による収支横断ノード統合 & `is_other_aggregate` 集計順修正**<br>`income_details.donor_entity_id` / `donors.entity_id` / `expense_details.payee_entity_id` / `organizations.entity_id` / `entities` / `entity_id_aliases` を推移解決し、同一企業・外部政治団体・個人の収入/支出ノード共通化（両面法人の中央列自動配置・報告団体 `org:{oid}` 直接エッジ化）を実装する。あわせて未付与 DB への後方互換を維持しつつ、D1 用 `other_exp:{oid}` の `is_other_aggregate=1` 加算順序を是正する | `d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\scripts\test_export_from_giin.py`<br>`Drops.md` | **完了 (Drop 61)** |

---

### 【Track: FM-Static-No-DB】`[FM]` FundMesh DBなし構成（静的ファイル配信）への移行

> [!NOTE]
> 現行 v1.0 は Cloudflare Workers + D1 構成（`https://fundmesh.m03k0103.workers.dev`）。現行フロントは Tier 3 まで全件をブラウザへ読み込むため、1年度あたり約20万件規模ではD1有無にかかわらず「全件読み込み」方式自体が限界となる。本 Track ではビューポート単位の静的タイル配信へ移行し、DBなし運用の可否を実測で判断する。

座標・LOD を事前計算済みである特性を活かし、`export_from_giin.py` の出力を D1 用 SQL から静的 JSON 群（全体俯瞰・空間タイル・検索インデックス・近傍シャード）へ切り替え、Workers Static Assets（または GitHub Pages）のみで配信可能な構成を検証・実装する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-FS-01** | 規模実測・移行判断 | **20万件ダミーデータによる3方式比較ベンチマーク**<br>静的タイル版・単一JSON版・現行D1版について、初回表示時間、タイル追加読込の体感、描画FPS、検索応答、モバイル動作、転送量（brotli圧縮後）を実測し移行可否を判断する（「20万件」が明細件数かノード数かも確定させる） | `d:\dev\FundMesh\scripts/`（ベンチ用生成スクリプト） | 構想 |
| **CR-FS-02** | 静的エクスポート | **全体俯瞰＋空間タイル JSON 生成**<br>`overview.json`（上位数千ノード）および `tiles/{z}/{x}_{y}.json`（ズームレベル別空間タイル）を年度別に生成し、1ファイル 25MiB（Workers Static Assets 上限）を十分下回るよう分割する | `d:\dev\FundMesh\scripts\export_from_giin.py` | 構想 |
| **CR-FS-03** | 検索・近傍取得 | **軽量検索インデックス＆近傍シャード**<br>ID・名称のみの検索インデックス（または読み先頭文字別シャード）と、ノードIDハッシュ先頭による `adj/{hash}.json`（256分割程度）の近傍シャードを生成し、`/api/search`・`/api/node/:id/neighbors` を置換する | `d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\src\lib\api.ts` | 構想 |
| **CR-FS-04** | フロント改修 | **ビューポート連動タイル読込**<br>Sigma.js カメラ移動・ズームに応じて表示範囲のタイルのみ取得・破棄する読込制御へ改修し、現行の Progressive LOD（Tier 1→3 全件読込）を置換する | `d:\dev\FundMesh\src\App.tsx`<br>`d:\dev\FundMesh\src\components\GraphStage.tsx` | 構想 |
| **CR-FS-05** | 配信・運用切替 | **Worker/D1 撤去と静的配信への切替**<br>`wrangler.jsonc` から D1 バインディング・Worker API を撤去（または静的アセットのみ構成へ変更）し、データ更新手順を「`npm run sync:giin` → `npm run deploy`」へ簡素化、README を更新する。個人詳細住所の非公開・100万円未満匿名化ルールは静的JSONでも維持する | `d:\dev\FundMesh\wrangler.jsonc`<br>`d:\dev\FundMesh\worker\index.ts`<br>`d:\dev\FundMesh\README.md` | 構想 |

---

### 【Track: GI-Data-Sync-Maintenance】`[GI]` Giin データ基盤同期メンテナンス運用

Giin（国会議員 属性データ可視化ダッシュボード）は当面新規機能開発を行わず低優先（保守運用）とし、`[DP]` データ基盤側の更新（全支出データ・都道府県データ・次年度更新等）が行われた際に、既存の同期生成物および品質ゲートを維持する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-GI-01** | データ同期・品質維持 | **データ基盤更新時の Giin 向け JS 再生成・ゲート検証**<br>`[DP]` の更新時に `seijishikin_summary.js` / `seijishikin_donors.js` 等を適宜再生成して Giin へ反映し、`testing/run_test_suite.py`（Gate 1〜4）および `test_seijishikin.py` の全合格を維持する | `political_funds_db.py`<br>`seijishikin_summary.js`<br>`seijishikin_donors.js`<br>`testing/run_test_suite.py` | 低優先（随時同期） |

---

### 【Track: DP-Embedding-Entity-Resolution】`[DP]` NPU/iGPU Embedding 活用 名寄せ補助＆多段偽陽性フィルタ基盤

> [!NOTE]
> Phase 2 PoC（`CR-OQ-06`）において、汎用日本語 Embedding（`intfloat/multilingual-e5-small`）単体のコサイン類似度閾値では、短文の政治団体・法人名で別団体（`県/市`・`医師/歯科医師`・`参議院` 有無・選挙区番号・1字違いの後援会・関連会社）も `cos = 0.97〜0.996` で高スコア化することを確認済みです。そのため本 Track では **Embedding 単体での自動統合を全面禁止（候補提示専用）** とし、後段の多段偽陽性排除ガードと公的マスタ照合・人手レビュー承認を前提として設計します。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-ER-01** | 構造ガード＆属性照合 | **構造トークン不一致ガード & 属性クロスチェックの実装**<br>・`県/府/都/道` vs `市/区/町/村`、`医師` vs `歯科医師`、`参議院` の有無、選挙区番号（第一 vs 第二 等）、法人格位置等の決定的差異語が異なるペアを機械的に除外する構造トークンガードを実装<br>・同一都道府県に加え、住所（番地レベル正規化一致）または代表者名の一致による属性クロスチェックを併用 | `donor_name_normalizer.py`<br>`pipeline/cleansing/` | 構想 |
| **CR-ER-02** | Embedding 候補抽出 | **NPU/iGPU Embedding Top-K 候補抽出 & 公的マスタ連携**<br>ルールベース（`difflib < 0.90`）で未統合となった団体・法人を NPU（`0.2%` CPU 負荷）または Intel iGPU（`3.11x` 高速）でベクトル化し、Top-K 類似候補へ `CR-ER-01` の構造ガードと法人番号 API（`CR-OQ-02`）・ABR ジオコーダー（`CR-OQ-01`）照合を適用して高精度候補リストを生成 | `scripts/poc_npu_embedding_bench.py`<br>`donor_name_normalizer.py` | 構想 |
| **CR-ER-03** | レビュー＆辞書昇格 | **人手レビュー承認 & オーバーライド/エイリアス辞書昇格ワークフロー**<br>抽出された表記ゆれ候補をレビュー用シートとして出力し、人間が承認した確定ペアのみを `donor_overrides.json` / `donor_name_aliases.json` へ安全に登録・永続化する（自動マージは実施しない） | `donor_overrides.json`<br>`donor_name_aliases.json` | 構想 |

---

### 【Track: Repo-Three-Way-Split】`[DP]` / `[GI]` / `[FM]` 3リポジトリ責務分離 & 公開DB 100MB上限対応

現行の 2 フォルダ（2 リポジトリ）構成（`Giin`［`[DP]`+`[GI]`］＋`FundMesh`［`[FM]`］）について、当面はインターフェース契約の明文化・環境変数化で疎結合を維持しつつ、将来の Phase 2（47都道府県全団体約5.2万件拡充）または `data/political_funds_public.db`（現在 `84.7 MB`）の GitHub 単一ファイル上限（`100 MB`）到達を契機として、データ基盤（`PoliticalFundsData`）・国会議員ダッシュボード（`Giin`）・資金フロー可視化（`FundMesh`）の 3 リポジトリへ責務分離する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-RS-01** | 前提整備・インターフェース疎結合化 | **`FundMesh/AGENTS.md` 新設 & `export_from_giin.py` の `GIIN_DIR` 対応**<br>・`D:\dev\FundMesh\AGENTS.md` を新設し、親マスター文書（`D:\dev\Giin\Drops.md`）との連携および SSoT 参照契約（`data/political_funds_public.db`, `party_colors.js` の 2 ファイルのみ片方向参照）を明文化<br>・`export_from_giin.py` のハードコードされた `D:\dev\Giin` 参照を環境変数 `GIIN_DIR`（デフォルトは兄弟フォルダ `../Giin`）および CLI 引数（`--giin-dir`, `--palette`）対応へ改修 | `d:\dev\FundMesh\AGENTS.md`<br>`d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\scripts\test_export_from_giin.py` | **完了 (Drop 50)** |
| **CR-RS-02** | データ基盤リポジトリ独立 | **3リポジトリ構成（`PoliticalFundsData` / `Giin` / `FundMesh`）への責務分離**<br>`D:\dev\Giin` から `[DP]`（Python OCR・収集パイプライン・`pipeline/`・`political_funds_db.py`・`party_colors.js`・`Drops.md` 等）をデータ基盤リポジトリ（仮称 `PoliticalFundsData`）へ分離し、`Giin` を `[GI]` 静的ダッシュボード専用リポジトリへスリム化する | `D:\dev\Giin\`<br>新データ基盤リポジトリ | 構想 |
| **CR-RS-03** | 公開DB 100MB上限対応・配信基盤化 | **公開 DB の Git 管理外化（Releases / R2 / 静的分割）と同期コマンド統一**<br>`political_funds_public.db` の Git 直接コミットを廃止し、GitHub Releases / Cloudflare R2 / 静的分割ファイル等での配布へ移行するとともに、`Giin`・`FundMesh` 双方からの同期スクリプトを統一する | `political_funds_db.py`<br>`d:\dev\FundMesh\scripts\export_from_giin.py` | **一部完了 (Drop 65)**<br>(公開DB Git管理外化済・ローカルSSoT運用) |

---

### 【Track: DP-Pref-Org-Category】`[DP]` 都道府県分 政治団体区分（表紙「(その1)」）の正規化 & 入口ラベル混入防止

> [!NOTE]
> 現在（2026-12-06 時点）、別セッションで基本DB・データベース更新作業が進行中のため、本 Track の実DB更新は**別セッションの DB 更新完了後に着手**する。

都道府県選管の公開ページクロール時に管理用テーブル（`source_urls.category`）に付与していたポータル入口ラベル（例: `全4区分入口（サブページへ分岐）`、`政党・資金管理・その他入口`、`14支所入口（札幌市以外）` 等）が `organizations.org_category` にそのまま残存している（2026-12-06 調査時点：`political_funds_public.db` 全 12,217 団体のうち都道府県分 **7,673 件**、FundMesh R7 表示対象 6,155 団体のうち **3,946 件**、例: `小渕優子後援会` 等）。総務省分（`pref_code = '00'`）と同じく、収支報告書表紙「(その1)」の記載内容から政治資金規正法上の正規 7 区分（`政党`, `政党の支部`, `政治資金団体`, `政治資金規正法第18条の2第1項の規定による政治団体`, `資金管理団体`, `国会議員関係政治団体`, `その他の政治団体`）を取得・正規化する。

| CR ID | 分類 | 内容 | 対象ファイル | 状態 |
|:---:|:---:|:---|:---|:---:|
| **CR-PC-01** | 表紙「(その1)」一括判定・DB更新 | **都道府県 PDF 表紙「(その1)」からの 7 区分判定 & `org_category` 一括正規化**<br>`classify_org_categories.py`（テキスト層＋WinRT OCR＋チェックボックス判定）を `Reports/2025/` の都道府県 PDF へ適用し、未正規化 `organizations.org_category`（7,673 件）を正規 7 区分へ更新する（あわせて FundMesh の静的 JSON・D1 を再同期） | `classify_org_categories.py`<br>`political_funds_db.py`<br>`d:\dev\FundMesh\scripts\export_from_giin.py` | **構想（別セッションDB更新待ち）** |
| **CR-PC-02** | 入口ラベル混入の再発防止 | **クロール入口メモの `org_category` 登録禁止・登録時正規化ガード**<br>`download_seijishikin.py` 等でクロール入口名（`〜入口（〜へ分岐）` 等）を団体区分として DB へ登録しないよう登録前バリデーションまたは表紙 `(その1)` / 基本DB `form_01_cover` からの正引き一本化を導入し、再発を防止する | `download_seijishikin.py`<br>`political_funds_db.py`<br>`pipeline/base_db.py` | **構想（別セッションDB更新待ち）** |

---

## 3. 実装済 Drop一覧（Drop 1 〜 Drop 66）

| Drop ID | 完了日 | 施策名 | 主な変更対象 | 到達成果・定量数値 | ステータス |
|:---:|:---:|:---|:---|:---|:---:|
| **Drop 66** | **2026-12-11** | **`[DP]`/`[FM]` Phase 1 本番データ刷新基盤（コア先行2パス・`その2`収支0円即スキップ・9様式並列抽出・公開DB Git管理外化）** | `.gitignore`<br>`data/political_funds_public.db` (`git rm --cached`)<br>`pipeline/db.py`<br>`pipeline/ov_backend.py`<br>`pipeline/extractor.py`<br>`pipeline/base_db.py`<br>`pipeline/master_etl.py`<br>`run_batch.py`<br>`scripts/run_phase1_refresh.py` (新規)<br>`testing/test_pipeline_batch.py`<br>`testing/test_master_etl.py`<br>`FundMesh/scripts/export_from_giin.py`<br>`Drops.md` | 1. **公開DB Git追跡除外 (`CR-RS-03` 一部完了)**: `data/political_funds_public.db`（ローカル SSoT 維持）および WAL/SHM を `.gitignore` へ追加し `git rm --cached` 完了。<br>2. **高速・2パス並列基盤**: `run_batch.py`（`--workers` `NPU+GPU.0+CPU`・`--pdf-list`・`--forms-mode fundmesh` 9様式限定・`--son2-zero-skip`・`pending=0` ワーカー起動省略）、`pipeline/db.py`（`page_no=2` 先行取得＋0円団体残頁 `is_skipped=1` 一括スキップ）、`pipeline/extractor.py` / `ov_backend.py`（`GPU.0` iGPU 対応・`structured_json` 保存による `base_db.py` 二重 OCR 排除）、`pipeline/master_etl.py`（`SS20261127.json` / `donor_overrides.json` 優先・`replace_fiscal_years=['R7']` による R6 非破壊置換）、および `scripts/run_phase1_refresh.py`（全 `54,946` PDF インベントリ・Pass 1 コア `13,008` PDF/`188,548` 頁＋Pass 2 `N1(C)` 発見抽出）を実装。<br>3. **定量成果（Step 65-A / Stage 1〜3 完了）**: 30件実PDFパイロット検証済。本番 Stage 1〜3 は `15,304` PDF・`220,713` 頁をエラー `0` 件で完了。Stage 4 名寄せガード反映・再同期待ち。 | **【Step 65-A / Stage 1〜3 完了 / Stage 4 実行待ち】** |
| **Drop 65** | **2026-12-10** | **`[GI]` Cloudflare Pages (`https://giin.sibw.dev/`) 独自サブドメイン公開対応 & 寄附先参照タブ非表示化** | `_headers` (新規)<br>`scripts/build_pages_dist.py` (新規)<br>`.gitignore`<br>`index.html`<br>`style.css`<br>`app.js`<br>`functions/_middleware.js`<br>`scripts/generate_ogp_image.py`<br>`ogp.png`<br>`testing/test_render_runtime.js`<br>`testing/run_test_suite.py`<br>`Drops.md` | 1. **Cloudflare Pages 25 MiB 上限対策 (`scripts/build_pages_dist.py`)**: 84.71 MiB の `data/political_funds_public.db` 等を公開対象から除外し、Web 公開必須 9 ファイル（合計 `5.26 MiB`・最大 `seijishikin_donors.js` `3.98 MiB < 25 MiB`）のみを `dist/` へコピー・サイズ検査するビルドスクリプトを新設（`.gitignore` へ `dist/` 追加）。<br>2. **`giin.sibw.dev` 統一・`*.pages.dev` 検索除外・ポータル導線**: `index.html`（`canonical`, `og:url`, `og:image`, `twitter:image`）、`app.js`、`ogp.png` を `https://giin.sibw.dev/` 基準へ統一し、`_headers`（`https://:project.pages.dev/*`）および `functions/_middleware.js` 双方で `*.pages.dev` に対して `X-Robots-Tag: noindex, nofollow` を付与。フッターにポータル `https://sibw.dev` 導線を追加し、PMHub リンクを `https://pmhub.sibw.dev/` へ更新。<br>3. **「寄附者（個人・団体）別 寄附先参照」タブ非表示化**: `#tab-btn-donor-lookup` を `hidden` 化（`.data-tab-btn[hidden]` CSS 非表示・`app.js` 3タブ限定・`?donor=` モーダル復元抑止・ミドルウェア `donor-lookup` 分岐削除）。`run_test_suite.py`（Gate 1〜4）全合格および本番 `https://giin.sibw.dev/` 疎通確認。 | **【完了】** |
| **Drop 64** | **2026-12-07** | **ABR 投入前 OCR 誤読補正フック（`correct_address_ocr_errors`）7系統拡充 & 誤爆防止ガード** | `pipeline/cleansing/address.py`<br>`testing/test_cleansing.py`<br>`docs/legacy_rule_based_address_logic.md`<br>`Drops.md` | 1. **実データ実測に基づく 7 系統拡充（`address.py`）**: ルールベース推測を一切復活させず、①先頭ラベル・隣接列金額日付（`847,567R7/l1/10`）・先頭記号・付着1漢字除去、②`ビ)V`/`ビノレ`→`ビル` 補正＆非対称括弧・`~` 除去（`_strip_unbalanced_parens`: 正常対括弧 `(電気工事組合内)` は維持）、③衆参議員会館番地前置、④`東凩都`/`東尽都`/`北海道市` 補正、⑤47都道府県一意29接尾辞＋条件付`都`復元および曖昧8接尾辞（`川県`/`島県`等）の破損接頭辞除去→ABR委譲、⑥`十代出区`/`文頁区`/`新宿正`/`横浜行`/`戸塚又`/`徳島円`/`福井テ`/`山口戸`/`取行`/`頁かがわ`・一意1文字欠落自治体復元（`央区`/`田区`/`地行`/`妙円寺`/`大正区`/`二又町`/`京都市` 明示除外）、⑦`丁日`→`丁目`・`ト`→`1-` 補正（石川県イロハ地番除外）＆未解決文字列での `_normalize_banchi`（`千→1000`）抑止を実装。<br>2. **定量成果**: ライブ ABR（Port `8013`）実測にて `standard60`（ユニーク `1,094` 件 / `2,624` 行）の都道府県解決 **`1,036 → 1,065 / 1,094 (94.7% → 97.3%)`**・市区町村解決 **`1,028 → 1,065 / 1,094 (94.0% → 97.3%)`**（全行 `2,556 / 2,624 [97.4%]`, 発火 `49` 件, **退行 `0` 件**）を達成。`political_funds_private.db` `income_details` の従来 `'不明'`（`977` 種 / `1,569` 行）では **`524 / 977` 種 (`53.6%`) / `1,077 / 1,569` 行 (`68.6%`)** を都道府県解決。`quick20`（20件/228頁/`490.99s`）は Drop 63 比 **`improved=0, regressed=0`**（`all5=95.0%`, `form_15` では `台場2-3-3サントリーリー)Vド` を `None→東京都` 救済し `'1'..'4'` 誤一致4件を抑止）。`test_cleansing.py` 8/8 および `testing/run_test_suite.py`（Gate 1〜4・`5,968` `.py` 構文・`21` テスト計 `179` 件）全合格。 | **【完了】** |
| **Drop 63** | **2026-12-07** | **Track [Political-Funds-OCR-Quality] 完了: デジタル庁 ABR ジオコーダー (`mt_town_all.csv.zip`) 本番一本化・FundMesh 連動自動起動・OCR誤読補正フック・全フォールバック廃止 Fail-Fast 化 (`CR-OQ-08`)** | `docs/legacy_rule_based_address_logic.md` (新規)<br>`scripts/build_abr_db_from_mt_town.mjs` (新規)<br>`scripts/start_abr_server.py` (新規)<br>`start_abr.bat` (新規)<br>`pipeline/cleansing/abr_geocoder.py`<br>`pipeline/cleansing/address.py`<br>`pipeline/cleansing/loader.py`<br>`pipeline/cleansing/dictionaries/admin_areas.json` (削除)<br>`pipeline/base_db.py`<br>`pipeline/master_etl.py`<br>`pipeline/extractor.py`<br>`pipeline/entity_id/resolver.py`<br>`political_funds_db.py`<br>`run_batch.py`<br>`scripts/eval_base_db_benchmark.py`<br>`testing/`<br>`FundMesh/scripts/ensure_abr_server.py` (新規)<br>`FundMesh/start.bat`<br>`FundMesh/package.json`<br>`FundMesh/scripts/export_from_giin.py`<br>`FundMesh/scripts/seed_d1.py`<br>`Orchestration/ports.json`<br>`Orchestration/port_manager.py`<br>`Drops.md` | 1. **ローカル閉域 ABR (`mt_town_all.csv.zip`) 構築 & 連動起動**: `D:\dev\Giin\data\private\mt_town_all.csv.zip` (`11,548,614 bytes`) から公式 `@digital-go-jp/abr-geocoder` (`v2.3.1` + Node `v22.23.5`) DB・54 Trie キャッシュを完全オフライン構築（**47都道府県 / 1,892市区町村 / 727,405町字 / `194.24s`**）。Port **`8013`** (`AbrGeocoder`) へ登録し、`FundMesh` (`start.bat`, `npm run dev/preview`) 起動時に事前自動起動＋未起動時即時停止を統合。<br>2. **OCR誤読補正フック・既存ロジックアーカイブ・ルールベース廃止**: 削除前のルールベースロジック・`admin_areas.json` 規模（1,955市区町村・897一意町名）を [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md) に記録。ABR 前段に専用フック [`correct_address_ocr_errors()`](file:///d:/dev/Giin/pipeline/cleansing/address.py)（最小実装：`東京部`→`東京都`・`大阪行`→`大阪府`・`京都行`→`京都府`）を新設し、都道府県/市区町村アンカー欠落の町名単独誤爆（`花園町1-1` / `中央通り`）を防ぐ `_has_admin_anchor_in_input` ガードを `AbrGeocoderResolver.resolve()` に配備した上で `DefaultAdminAddressResolver` と `admin_areas.json` を完全削除。<br>3. **全ローカルサービス/マスタ横断 Fail-Fast 化 & 定量検証**: ABR ほか必須8対象（辞書 loader / DEIM・PARSEQ ONNX / NTA索引・政党シード / `data.js` / `pages.csv` / Base DB・`political_funds_public.db` / `entity_id` 列 / FundMesh SSoT・`manifest.json`）で暗黙フォールバックを撤廃し `RequiredResourceUnavailableError` 等で即時停止。ライブ ABR 経由 `quick20`（20件/228頁/`544.41s`）で **`all5=95.0%`・`org_name=100.0%`・`その2↔その7=100.0%`（Drop 62 比 `improved=0, regressed=0`）**、`abr_cache_v2` `375/389 (96.4%)` 解決、`form_07` 住所記載行 **`22/22` (100%)**・`form_05` `10/10`・`form_14` `58/60`・`form_15` `199/216`・`form_01` `13/20` を確認（`quick20` 後追加の `_has_admin_anchor_in_input` により曖昧9件を `'不明'` へ安全戻し）。`run_test_suite.py`（**Gate 1〜4**・全 **5,968** Python ファイル・21テスト計 **178** 件）および `FundMesh` Python **18/18**・Vitest **5/5**・`vite build` 0エラーに完全合格（本Dropをもって `Track [Political-Funds-OCR-Quality]` 全 `CR-OQ-01`〜`12` 完了）。 | **【完了】** |
| **Drop 62** | **2026-12-07** | **Track [Political-Funds-OCR-Quality]: FundMesh 表示項目特化 OCR・構造抽出・名寄せ精度向上 (`CR-OQ-12`)** | `pipeline/cleansing/dictionaries/admin_areas.json`<br>`pipeline/cleansing/dictionaries/ocr_misreads.json`<br>`pipeline/cleansing/address.py`<br>`pipeline/cleansing/name.py`<br>`pipeline/extractor.py`<br>`pipeline/forms.py`<br>`pipeline/postprocess.py`<br>`pipeline/base_db.py`<br>`pipeline/master_etl.py`<br>`political_funds_db.py`<br>`testing/test_cleansing.py`<br>`testing/test_base_db.py`<br>`testing/test_master_etl.py`<br>`Drops.md` | 1. **対象切り分け (`docs/fundmesh_data_lineage_matrix.xlsx`)**: 4シート（画面表示45項目・D1カラム39列・22様式採用状況・個人情報フィルタ）に基づき FundMesh 画面表示項目（`その1/2/5/7/11/13/14/15/16` の主要項目）に特化して6項目の改善を実施（`その3/4/6/8/9/10/12/17〜20/1015/1016`・非公開詳細は変更対象外・非退行維持）。<br>2. **6項目の改善実装**: ①国税庁索引由来の全国 **1,955** 市区町村郡・**897** 一意町村・同名異県2市（`伊達市`, `府中市`）辞書構築＋`大阪行`/`東京部` 補正＋Base DB / Master DB 共通解決（`hint_prefecture` 付）、②`その1` 表紙の隣接セル・余白チェック枠検出・チェック記号（`回図◇四☒`）追加・セル内改行保持・2行分割 `diet_candidate_name`/`fund_mgmt_notifier_name` 抽出・構造的 `is_fund_mgmt_org` 推論・`member_name_db` 異体字/通称含む1文字編集距離唯一一致＆4文字唯一アナグラム照合＆`政党の支部` 優先判定、③明細 `extract_detail_header_text`・3択併記ヘッダ一意丸印ガード・ページ連続伝播＋総括表残額セクション部分和ソルバ、④明細 `date_suffix`/先頭罫線ノイズ `'1'` による右列ズレ抑止・`_clean_field_tail` 末尾記号除去・2行店舗名時の住所欄自動復帰、⑤`(樹`/`(梱`/`昧JR...` 補正・法人/労組/ホテル/研究機関キーワード拡充・法人/政治団体ページの `is_org` 強制と個人職業欄クリア、⑥総括表末尾4〜5桁セル内罫線 `'1'` 除去3桁候補（`'317 3 1'→'373'`）追加。<br>3. **定量検証**: `quick20`（20件/228頁）で **`その2` 5項目全一致 `90.0%→95.0%`**・`その13` 支出総額 `85.0%→90.0%`（`improved=7, regressed=0`）。`standard60`（60件/872頁）で **`その2` 5項目全一致 `93.3%→96.7% (58/60)`**・`income_current_year 95.0%→98.3%`・`total_expense 96.7%→98.3%`・`その2↔その7 96.7%→98.3%`・`その13 78.3%→80.0%`（**`improved=11, regressed=0`**）。`drop60_master_etl` 比 `drop62_master_etl`（隔離同期）では、**関連議員 GT 一致 `10/23 (43.5%) → 21/23 (91.3%)`**、**収入都道府県判明 `192/298 (64.4%) → 298/300 (99.3%)`**、**法人/政治団体の個人(`P`/個人)誤分類 `73 → 0` 件**、**非個人職業欄混入 `31 → 0` 件**、支出明細 `その14` 3費目（639/329/60）・`その15` 6費目（841/161/94/86/24/4）分化、日付ノイズ `payee_name` `9 → 3` 件、`FundMesh` `build_graph_for_year("R7")` 正常生成（`1,194` ノード / `1,381` エッジ / 公開DB詳細住所列 `0` 件）を確認。`run_test_suite.py`（**Gate 1〜4**・全 **5,967** Python ファイル・21テスト計 **177** 件）および `FundMesh/scripts/test_export_from_giin.py`（**15/15**）全合格。 | **【完了】** |
| **Drop 61** | **2026-12-07** | **Track [FM-Public-Launch]: FundMesh 13桁統合 `entity_id` 収支横断ノード統合 & `is_other_aggregate` 集計順修正 (`CR-FM-11`)** | `d:\dev\FundMesh\scripts\export_from_giin.py`<br>`d:\dev\FundMesh\scripts\test_export_from_giin.py`<br>`Drops.md` | 1. **13桁統合 `entity_id` による収支横断名寄せ統合 (`export_from_giin.py`)**: `_table_columns` 動的検査による旧スキーマ後方互換を維持しつつ、`entity_id_aliases` / `entities.merged_into_id` の循環安全推移解決（`_resolve_eid`）と `active_org_by_eid`（`organizations.entity_id -> canon_oid`）を実装。報告政治団体の `entity_id` 一致時は収支とも既存 `org:{oid}` へ直接エッジ接続（`total_in`/`total_out` 非重複加算）し、外部法人・団体・個人は収入・支出共通プレフィックス（`corp:{eid}` / `extorg:{eid}` / `indiv:{eid}`）へ統一して両面法人の中央列自動配置と `--target public` 時全個人匿名ラベル維持（`ensure_node` 安全補完付）を実装。<br>2. **`is_other_aggregate = 1` 集計順修正 (`export_from_giin.py`)**: `if er['is_other_aggregate']: continue` を `itemized_exp += amt` の直前へ移動し、`rem_exp = max(0, om['eff_exp'] - itemized_exp)` から D1 用 `other_exp:{oid}` ノード・エッジを生成（静的 JSON からの除外仕様は維持）。<br>3. **定量検証**: `test_export_from_giin.py` **15/15 合格**（既存 11 件＋新規 `EntityIdUnificationTest` 4 件）、`npm test`（Vitest **5/5**）、`npm run build`（`tsc -b && vite build` 0 エラー）をすべて通過。Drop 60 隔離ドライラン DB（`standard60` 60 団体）実測で `corp: 570 → 496 (-74ノード統合)`・`dual_corp: 1`・`other_expense: 0 → 48`・個人非匿名 `0` 件を確認し、現行本番 `data/political_funds_public.db`（R7: `org_count=6,155`, `node_count=104,959`, `edge_count=121,633`）でも後方互換・エラー 0 件を確認。 | **【完了（ローカル検証済）】** |
| **Drop 60** | **2026-12-07** | **Track [DP-Base-DB-Architecture] 完了: 基本DB→統合マスターDB ETL・13桁ID連動・2層匿名化・2行ヘッダCSV (`CR-BD-03`)** | `pipeline/master_etl.py` (新規)<br>`pipeline/base_db.py`<br>`pipeline/forms.py`<br>`pipeline/validator.py`<br>`pipeline/db.py`<br>`political_funds_db.py`<br>`run_batch.py`<br>`testing/test_master_etl.py` (新規)<br>`testing/test_political_funds_db.py`<br>`Drops.md` | 1. **上流カテゴリ補完 & `org_entity_id` 連携 (`db.py`, `validator.py`, `forms.py`, `base_db.py`)**: `extracted_rows.page_category` の追加保存、`classify_detail_page_category` による頁ヘッダ区分判定、`_reconcile_report_cross_forms` による単一残差費目自動付与、および `form_01_cover.org_entity_id` / `base_reports.org_entity_id` の 13 桁統合 ID 登録・確定を実装。<br>2. **基本DB → 統合マスターDB 2層ETL (`master_etl.py`, `political_funds_db.py`, `run_batch.py`)**: `sync_base_db_to_master_db` を新設し、`is_active=1` かつ分冊完遂・未完了 0 頁ゲート、既存他年度（R6 等）非破壊共存、7 区分正規化（入口ラベル禁止）、`entities` / `entity_id_aliases` 同期・`resolve_entity_id()` 13 桁推移解決＋議員 `M` ID 付与、`form_05`+`07`+`11` 収入詳細、`form_14`+`15`+`16` 支出詳細＋グループ/総計予算上限付き `is_other_aggregate=1` 差額補完（`item_category IS NULL` 明細との二重計上抑止）、`recipient_org_id` 連結、`seijishikin_donors.js` 出力、および `export_public_db`（秘密 4 列物理除外・個人 `office_address` 空文字）を統合。あわせて `political_funds_db.py` の `export_db_to_csv` を 2 行ヘッダ＋`NULL`/`0` 明示仕様へ統一し、`--sync-from-base-db`・`run_batch.py --master-private-db / --master-public-db` CLI を実装（これをもって `Track [DP-Base-DB-Architecture]` 全 7 CR が完了）。<br>3. **定量検証**: 単体・結合テスト `test_master_etl.py`（**3/3**）・`test_political_funds_db.py`（**8/8**）・`test_base_db.py`（**18/18**）・`test_pipeline_batch.py`（**18/18**）および `testing/run_test_suite.py`（**Gate 1〜4 全合格**、Gate 2 全 `5,967` Python ファイル構文検査・21 テストファイル・**174 件**合格）を通過。`standard60`（60 件・隔離ディレクトリ）ドライランで **`reports_synced = 60/60`・`v_base_report_summary` 5 項目全一致 `60/60`（不一致 0 件）**、個人情報除外 4 列残存 `0` 件・個人/集約 `office_address` `0` 件、厳格日付違反 `0` 件、非正金額 `0` 件、不正団体区分 `0` 件、`verified_status`（`exact: 55, partial: 5`）、支出総額一致 `51/60`、`public.db` 7 分析ビュー全件応答・2 行ヘッダ CSV 21 ファイル（`NULL` 7,345 セル / `0` 5,416 セル）を確認（既存 `data/political_funds_public.db` 非改変）。 | **【完了】** |
| **Drop 59** | **2026-12-07** | **Track [Political-Funds-OCR-Quality]: 取り消し訂正線認識 & 非抹消段抽出機構 (`CR-OQ-11`)** | `pipeline/extractor.py`<br>`pipeline/forms.py`<br>`pipeline/validator.py`<br>`scripts/eval_base_db_benchmark.py`<br>`data/strikethrough_gt_overrides.json`<br>`testing/test_pipeline_batch.py`<br>`testing/test_base_db.py`<br>`testing/test_eval_benchmark.py`<br>`Drops.md` | 1. **単段セル非干渉・2段以上訂正セル限定抽出 (`extractor.py`)**: `_split_horizontal_text_bands` に癒着バンド分割を追加し、`NdlOcrEngine.recognize_cell` で `width>=48` かつ非単位テキスト2段以上（`_UNIT_ONLY_BAND_RE` 除外）・`compute_band_strikethrough_score`（`max_sc>=0.72` かつ `max_sc-min_sc>=0.22`）を満たす場合のみ抹消段へ `⟦STRIKE:...⟧` を付与（広幅テキスト折り返し末尾の狭小最終行誤検知ガード付）。`src=text` ページでも水平ベクトル罫線の文字貫通を検出し、`extract_page_raw` の `has_red_stamp` へ反映。<br>2. **非抹消段優先パース＆清潔セル保護 (`validator.py`, `forms.py`)**: `strip_strikethrough_tags` / `split_unstruck_and_struck` を導入し、非抹消段を主候補・抹消段を総括表フォールバック候補として分離。`_extract_digits_from_cell` 単一単位誤字 (`日`/`白`) 除去＋3桁分割ガード（`==3` 厳格化による `RID=30121` 保護）、`join_split_amount_cells` の先行3桁枠限定2セル円枠結合（`RID=3007` の `'9 5'\|'8'` 結合と `RID=43810`/`52347` 非退行の両立）、および明細訂正行の2行誤展開抑止を実装。<br>3. **定量結果**: 単体テスト **48/48 合格**・`testing/run_test_suite.py`（Gate 1〜4）全合格。Drop 58 比の標準DB GT 回帰評価で **`quick20`（20件/228頁・`533.38秒`）`improved=0, regressed=0`**、`standard60`（60件/872頁・`1938.25秒`）**`improved=1, regressed=0`**（`その2`5項目全一致 `93.3% [56/60]`、`その2↔その7` `96.7%`、`政治活動費↔その15` `91.7%`）を達成し、正常帳票の認識率非低下を確認。さらに `--gt-overrides`（[`strikethrough_gt_overrides.json`](file:///d:/dev/Giin/data/strikethrough_gt_overrides.json)）によるPDF原本訂正後GT評価では `quick20` **`その2` 5項目全一致 `95.0% (19/20)`**（`+5.0pt`）・`その13` 支出総額 `90.0%`（`improved=7, regressed=0`）、`standard60` **`その2` 5項目全一致 `96.7% (58/60)`**（`+3.34pt`）・`その13` 支出総額 `80.0%`（`+1.67pt`, `improved=12, regressed=0`）を記録（`RID=2922`, `RID=3007` の様式2・13訂正値一致を確認）。 | **【完了】** |
| **Drop 58** | **2026-12-07** | **Track [DP-Base-DB-Architecture]: `その7`・`その15` 残差ギャップ解消 (`CR-BD-07`)** | `pipeline/extractor.py`<br>`pipeline/forms.py`<br>`pipeline/base_db.py`<br>`testing/test_base_db.py`<br>`Drops.md` | 1. **様式検出・2Dグリッド改善 (`extractor.py`, `forms.py`)**: `(そのI5)` OCR表記・`その13`見出し/分割`小計`セル結合を拡張し、`extractor.py`のOCR全グリッドタイトル判定・`base_db.py`全行ヒント再判定を追加。`src=text` 2Dグリッドの`anchor_cy`非ドリフト＋`y_tol`（`max(6.2, max*0.60)`）、`その15`単独日付優先・`/11/26`補完・`の頁の小叶`小計化・金額トークン`left_val`誤消費防止・0明細頁`そ今ロの他支計出`の`other_aggregate`確定を実装。<br>2. **金額正規化・ソルバー・様式間修復 (`forms.py`, `base_db.py`)**: `1円`ヘッダノイズ/`1 1`末尾`IndexError`/3桁枠誤分割2候補抑制（3箱百万枠/`百\d`のみ別候補）/`2. 5 7|5 4 0`/`3,0000, 000`単一候補化/`19,4 1 2|円370`・`1|12 0 0`抽出を整備。`その2`単一破損項目＆`m_clip`末尾ゼロ補完、`その13`アンカー内`political_expense_total`回復、`base_db.py`の差替重複頁抑止・`*1000`桁補正・`その7`頁なしゼロ補完・`form_13`部分配列回復を実装。<br>3. **定量結果**: `quick20`（20件/228頁・`493.03秒`）で **`その2↔その7` `100.0% (20/20)`**、**`政治活動費↔その15` `90.0% → 95.0% (19/20)`**、**`両方一致` `90.0% → 95.0% (19/20)`**、`その13`支出総額 `80.0% → 85.0%`（`improved=1, regressed=0`）。`standard60`（60件/872頁・`1777.47秒`）で **`その2↔その7` `81.67% → 96.67% (58/60)`**、**`政治活動費↔その15` `66.67% → 91.67% (55/60)`**、**`両方一致` `65.00% → 90.00% (54/60)`**、`その2`5項目全一致 `91.67% → 93.33% (56/60)`、`その13`支出総額 `73.33% → 78.33% (47/60)`、`v_base_report_summary` 支出総額 `95.00% → 96.67% (58/60)`（`improved=5, regressed=0`；総務省`exact` `その2↔その7` `100.0%` / `政治活動費↔その15` `93.33%`、都道府県 双方 `96.67%`）。`unittest`（46/46）および `run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 57** | **2026-12-06** | **Track [DP-Base-DB-Architecture]: `その7`（寄附の内訳）・`その15`（政治活動費の内訳）明細抽出＆様式間突合是正 (`CR-BD-06`)** | `pipeline/extractor.py`<br>`pipeline/validator.py`<br>`pipeline/forms.py`<br>`pipeline/base_db.py`<br>`scripts/eval_base_db_benchmark.py`<br>`testing/test_base_db.py`<br>`testing/test_eval_benchmark.py`<br>`Drops.md` | 1. **表・OCR・グリッド前処理 (`extractor.py`)**: 薄罫線・破線行の復元（オリジナル右余白 `x_inset_right` は `23826 p2 r0` 検証に基づき維持）、取り消し線誤ドロップ解除、非チェックボックス様式含む `(cid:)`/`■` 破損テキストページの OCR 自動フォールバック、`src=text` 2Dグリッドの日付境界分割＆単語結合許容縮小（`14.0→7.5`）を実装。<br>2. **詳細明細・総括表パーサー (`forms.py`, `validator.py`)**: `゜`/`○` ゼロ記号・`35)608→35,608` 括弧補正・`3桁/日/。` サブカラム終端停止・1セル切れ端数 `m_clip` 復元、`other_aggregate` 分離計算と `この頁の小計` 部分和解決、結合セル多行展開（`_expand_merged_detail_rows`）、`(注)` 脚注スキャン遮断、`[金額][日付][支出先]` 分離、同一頁 `category_total` 突合、および `その13`/`その2都` 右列小計・見出し同居行誤ロック防止を実装。<br>3. **基本DB 様式間突合 & ベンチマーク拡張 (`base_db.py`, `eval_base_db_benchmark.py`)**: `_reconcile_report_cross_forms`（候補部分和での明細金額確定、`その2`/`その13` 未設定合計の小計/0補完、`CROSS_FORM_*_MISMATCH` 検証フラグ）と `son2_vs_son7_donation_match` / `son2_13_vs_son15_political_match` / `both_son7_son15_match` 指標を統合。<br>4. **定量結果**: `quick20`（20件/228頁・`474.64秒`）で Drop 56 比 `その2↔その7` **`40.0% (8/20) → 100.0% (20/20)`**、`政治活動費↔その15` **`30.0% (6/20) → 90.0% (18/20)`**、`両方一致` **`25.0% (5/20) → 90.0% (18/20)`**、`その13` 支出総額 `65.0% → 80.0%`、`v_base_report_summary` 支出総額 `90.0% → 95.0%`（**`improved=3`, `regressed=0`**）。`standard60`（60件/872頁・`1780.66秒`）で `その2` 5項目全一致 `91.7% (55/60)`、`その1` 団体名 `100.0% (60/60)`、`その2↔その7` **`81.7% (49/60)`**（都道府県 `90.0%`, 総務省exact `80.0%`）、`政治活動費↔その15` **`66.7% (40/60)`**（都道府県 `90.0%`, 総務省exact `60.0%`）を達成。`test_base_db.py`/`test_eval_benchmark.py`/`test_pipeline_batch.py`/`test_r7_pipeline.py` および `run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 56** | **2026-12-06** | **Track [DP-Base-DB-Architecture]: 残課題一括対応 Step C（ダウンローダー正規化・ファイル名団体名正答化・`その17`/`その13`/`その20`/`その2`改修）(`CR-BD-05`)** | `download_seijishikin.py`<br>`build_r7_download_list.py`<br>`download_r7_reports.py`<br>`pipeline/base_db.py`<br>`pipeline/extractor.py`<br>`pipeline/forms.py`<br>`scripts/eval_base_db_benchmark.py`<br>`testing/test_r7_pipeline.py`<br>`testing/test_base_db.py`<br>`Drops.md` | 1. **ダウンロード処理ファイル名正規化 & 団体名正答化**: `strip_pdf_noise` / `normalize_pdf_filename` を `download_seijishikin.py` / `build_r7_download_list.py` / `download_r7_reports.py`（`build_round_robin_queue`・`_download_one`・`sync_csv_download_flags`）へ統合し、保存・CSV同期時に末尾の `(PDF 83.6KB)` / `(PDF形式)` 等を自動除去。`base_db.py`・`eval_base_db_benchmark.py` で正規化ファイル名由来団体名を正答採用（兵庫 `(010735)` や分冊 `(その1)` は維持）。<br>2. **5領域の抽出・解決是正**: ①`その17` の `囚`/`図`/`IZ`/空欄判定＆双子列幅 `w*0.26`＋内枠ホール画素判定、②表紙 `16px` 空白分割・`会計責任者`ラベル拡張・ふりがな先頭補完、③`その13` `支上の総括表`/`潮収書等→1015`＆`src=text` 先行金額行ペアリング＆`v_base_report_summary` 統合支出参考指標追加、④`その20` `is_attachment` 保護＆末尾余白 `0` 確定・DP桁昇格条件厳格化、⑤`その2` `startswith` 接頭辞一致修復（`5225406→52254064`）を実装。<br>3. **ベンチマーク実測 (`quick20`: 20件 / 228頁・`484.61秒` / `2.125秒/頁`)**: **Drop 55 比 `improved = 13` / `regressed = 0`**、**Drop 54 比 `improved = 64` / `regressed = 0`**。`form_02_summary` 5項目全一致率 `85.0% → 90.0%`（総務省 exact `100.0%` [5/5], 都道府県 `100.0%` [10/10]）、`form_01_cover` 団体名一致 **`50.0% → 100.0%` (20/20)**（NULL率 `0.0%`、所在地 `100.0%`・代表者 `95.0%`・会計責任者 `90.0%`）、`form_13` 支出総額一致 `60.0% → 65.0%`（統合ビュー `v_base_report_summary` 支出総額一致 **`90.0%`** [18/20]）、`form_17` 有無確定 **`50.2% → 96.1%` (197/205)**、`form_20` 検出 **`85.0% → 100.0%` (20/20)**、未分類頁率 **`0.9% → 0.0%` (0/228)**。単体テスト 44/44 件・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 55** | **2026-12-06** | **Track [DP-Base-DB-Architecture]: 構造的抽出精度改善 Step B（昇順様式シーケンス解決・2Dグリッド・表紙ROI・`その17`画素判定・会計恒等式ソルバー）(`CR-BD-04`)** | `pipeline/base_db.py`<br>`pipeline/forms.py`<br>`pipeline/extractor.py`<br>`pipeline/db.py`<br>`run_batch.py`<br>`testing/test_base_db.py`<br>`Drops.md` | 1. **5項目の構造的抽出・解決改修**: ①`resolve_report_page_forms` による論理報告書（複数分冊連結対応）の先頭=`その1`固定・後続誤上書き遮断・`その1〜20`単調昇順解決＋`その20`宣誓書添付リスト誤除外修正、②`src=text` 用 `_build_2d_text_grid_from_plumber_page` 2D座標グリッド化＆デジタルテキスト優先維持、③表紙 `その1` 左半面ラベル縦罫線分割ROI＋`(ふりがな)`位置補完、④`その17` OpenCVセル黒画素密度 `有`/`無` 判定、⑤`その2`/`その13` 複数金額候補＋`_solve_single_field` / `reconcile_son13_with_summary2`（`0`保護・`その2`支出総額アンカー保持）を実装。<br>2. **ベンチマーク実測 (`quick20`: 20件 / 228頁・`481.18秒` / `2.11秒/頁`、Drop 54 ベースライン比較)**: 退行ゲート **`improved = 51` チェック / `regressed = 0`** 合格。`form_02_summary` 5項目全一致率 **`25.0% → 85.0%`**（17/20；総務省 exact `0.0% → 80.0%`、総務省 manual `0.0% → 60.0%`、都道府県 `50.0% → 100.0%`）、項目別 `carry_over_prev 75.0%→85.0%` / `income_current_year 70.0%→95.0%` / `total_income 45.0%→90.0%` / `total_expense 65.0%→95.0%` / `carry_over_next 60.0%→90.0%`。`form_01_cover` 団体名一致 **`15.0% → 50.0%`**（NULL率 `60.0% → 5.0%`）、`form_13` 支出総額一致 **`40.0% → 60.0%`**、`form_17` 有無確定 **`25.8% → 50.2%`**、`form_20` 検出 **`5.0% → 85.0%`**、未分類頁率 **`18.0% → 0.9%`**。単体テスト 33/33 件・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 54** | **2026-12-06** | **Track [Political-Funds-OCR-Quality]: 既存R7検算確定データ（693件）活用 自動採点ベンチマーク＆パレート分析・退行検知ハーネス (`CR-OQ-10`)** | `scripts/eval_base_db_benchmark.py` (新規)<br>`testing/test_eval_benchmark.py` (新規)<br>`Drops.md` | 1. **自動採点・層化抽出・退行検知CLI実装 (`scripts/eval_base_db_benchmark.py`)**: `data/political_funds_public.db`（R7 確定済 `693`件：総務省 `exact` `338`件・`manual_verified` `136`件・都道府県 `219`件［36都道府県］）および `index_meta.json` を正解ラベルとし、シード固定の層化プリセット（`quick20` / `standard60` / `all`）、`--pages-mode {all,core}`、`--reuse-base-db`、失敗要因パレート順位表、および `--compare` / `--fail-on-regression` 退行検知ゲートを実装。<br>2. **Drop 53時点ベースライン実測 (`quick20`: 20件 / 228頁・398.38秒・1.747秒/頁)**: `form_02_summary` 5項目全一致率 **`25.0%`**（5/20；総務省 `0/10`, 都道府県 `5/10`）、項目別一致率は `carry_over_prev 75.0%` / `income_current_year 70.0%` / `total_income 45.0%` / `total_expense 65.0%` / `carry_over_next 60.0%`。`form_01_cover` 団体名一致 **`15.0%`**（NULL率 `60.0%`）、`form_13` 支出総額一致 **`40.0%`**、`form_17` 有無確定 **`25.8%`**、`form_20` 検出 **`5.0%`**、未分類頁率 **`18.0%`**。パレート上位原因は `FORM20_NOT_DETECTED` (`95%`)、`UNCLASSIFIED_PAGES_PRESENT` (`95%`)、`FORM17_HAS_ASSET_UNDECIDED` (`65%`)、`FORM01_ORG_NAME_NULL` (`60%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`60%`)、`FORM02_DIGIT_SCALE_OR_BORDER` (`45%`) であることを定量特定。`test_eval_benchmark.py`（2/2）・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 53** | **2026-12-06** | **Track [DP-Base-DB-Architecture]: 全22様式 基本DB実装（`NULL`/`0`厳密区別）・2行ヘッダCSV出力・表紙/総括/明細/資産抽出精度是正 (`CR-BD-02`)** | `pipeline/base_db.py` (新規)<br>`pipeline/forms.py`<br>`pipeline/extractor.py`<br>`pipeline/ov_backend.py`<br>`pipeline/db.py`<br>`run_batch.py`<br>`testing/test_base_db.py` (新規)<br>`docs/base_db_table_definitions.md`<br>`AGENTS.md`<br>`Drops.md` | 1. **基本DB 28テーブル＋ビュー＋2行ヘッダCSV実装 (`pipeline/base_db.py`)**: `base_reports`〜`form_1016_transfer_purpose` 全28テーブルと `v_base_report_summary`、`sync_batch_db_to_base_db`、および `AGENTS.md` 第6章準拠の2行ヘッダ（1行目物理名・2行目日本語論理名・UTF-8 BOM・SQL `NULL`→`"NULL"`文字列/`0`→`"0"`・0件テーブルもヘッダ出力）`export_base_db_to_csv` を実装し、`run_batch.py` へ `--base-db-path`/`--export-base-csv-dir` を統合。<br>2. **表紙 (`その1`)・総括表 (`その2`/`その13`)・資産 (`その17`)・明細 (`その7`等) & 横書きLTR固定/多桁ゼロ検知・検算是正**: `PARSEQ.preprocess` の縦書き90度左回転（`h > w * 0.8` による「木下→下木」転倒・`8`→`00`誤読）を `_preprocess_horizontal_ltr()` / `OpenVinoParseqRecognizer.preprocess()` で横書き左→右（LTR）に固定し、`join_split_amount_cells()` / `is_suspicious_multi_zero_cells()` により単一 `'0'` のみを `0` 許容・`'00'`/`'000'` 連続ゼロを `NULL` 拒否＋`SUSPICIOUS_MULTI_ZERO_AMOUNT` 検知・`validate_form02_consistency()` / `validate_form13_consistency()` による寄附小計/合計・支出小計/合計の不整合検知を実装。表紙左半面OCR・団体区分/活動区域（`同一の都道府県の区域内`）/資金管理/国会議員関係 `0/1` フラグ化、カンマ付き完全数値と備考 `0` の分離、先行 `1 1 1` 枠線ノイズ・円枠後続トークン・行番号氏名混入・監査報告書除外も完備し、`test_base_db.py`（9/9）・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 52** | **2026-12-06** | **`[GI]` SNSシェア対応（URLパラメータ直リンク共有・OGP/Twitter Card・Cloudflare Pages Functions 動的OGP・フッター相互送客導線）** | `index.html`<br>`app.js`<br>`style.css`<br>`scripts/generate_ogp_image.py` (新規)<br>`ogp.png` (新規)<br>`functions/_middleware.js` (新規)<br>`testing/test_render_runtime.js`<br>`testing/test_ogp_middleware.js` (新規)<br>`testing/run_test_suite.py`<br>`Drops.md` | 1. **URLパラメータ双方向同期・初期復元 & コピーUI**: タブ（`tab`）・議員/寄附者詳細モーダル（`member`, `donor`）・議員一覧フィルタ/ソート（`house`, `gender`, `party`, `birthplace`, `school`, `fy`, `sort`, `dir`）・サマリーグラフ/寄附者分析・逆引きパラメータのリアルタイム `history.replaceState` 同期（`file://` 安全ガード付）、初期表示・`popstate` 復元、動的 `document.title` 更新、ヘッダー・モーダル内「URLをコピー」ボタン（`#share-url-btn`, `.modal-share-btn`）＋トースト通知（`#share-toast`）を実装。<br>2. **OGP / Twitter Card & 静的/動的OGP**: `index.html` へ `summary_large_image` 等メタタグを設定し、`generate_ogp_image.py` により 1200×630px 静的画像 `ogp.png` を生成。Cloudflare Pages 向け軽量 `HTMLRewriter` ミドルウェア `functions/_middleware.js`（外部依存・フォントバンドルなし）で SNS クローラアクセス時の `title` / `og:title` / `og:description` / `og:url` / `twitter:*` 動的書き換えを実装。<br>3. **制作者・姉妹ツールフッター導線**: `#site-footer` へ `m03k0103`（GitHub）および `PMHub`・`World Blocs` 導線を追加（Light/Dark 両テーマ対応）。`test_render_runtime.js`・`test_ogp_middleware.js`・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 51** | **2026-12-06** | **Track [DP-Base-DB-Architecture]: 全22様式 基本DBテーブル定義書 & 基本DB→統合マスターDB変換アーキテクチャ設計 (`CR-BD-01`)** | `docs/base_db_table_definitions.md` (新規)<br>`docs/pipeline_db_table_definitions.md`<br>`Drops.md` | 1. **全22様式 基本DB定義策定**: `Template/総務省.xlsx`（22シート）・`Template/都道府県.xlsx`（21シート）および `pipeline/form_specs.json` に基づき、共通管理6テーブル（複数年度・分冊PDF・訂正/解散対応の論理親 `base_reports`［`report_uid`］・`pdf_files`・`page_jobs`・`entities`・`entity_id_aliases`・`entity_sequences`）＋様式別22テーブル（`form_01_cover`〜`form_20_oath`, `form_1015_no_receipt_expenses`, `form_1016_transfer_purpose`）、共通メタ10列（`report_uid` 主連結＋`file_id`/`job_id` 物理証跡）・`row_kind` 二重計上防止・名寄せ8列の完全定義とER図を策定。<br>2. **差分吸収・ETLマッピング定義**: 総務省 `その2（全国）`＋`その13` vs 都道府県 `その2都` の差分および分冊完遂チェックを統合ビュー `v_base_report_summary` で吸収し、下流統合マスターDB 11テーブル＋分析ビューへのカラム単位抜粋・集計・`is_other_aggregate` 補完・二層個人情報除外仕様を明文化。 | **【完了】** |
| **Drop 50** | **2026-12-06** | **Track [Repo-Three-Way-Split]: `FundMesh/AGENTS.md` 新設 & `export_from_giin.py` の `GIIN_DIR` 疎結合化 (`CR-RS-01`)** | `FundMesh/AGENTS.md` (新規)<br>`FundMesh/scripts/export_from_giin.py`<br>`FundMesh/scripts/test_export_from_giin.py`<br>`FundMesh/README.md`<br>`Drops.md` | 1. **リポジトリ間契約の明文化**: `D:\dev\FundMesh\AGENTS.md` を新設し、`D:\dev\Giin\Drops.md` を親マスター文書とする運用および `Giin` からの片方向 2 ファイル参照契約（`data/political_funds_public.db`, `party_colors.js`）を明文化。<br>2. **`GIIN_DIR` 環境変数・CLI 引数対応**: `export_from_giin.py` へ `resolve_giin_dir()` / `resolve_giin_paths()` および `--giin-dir` / `--palette` 引数を追加し、ハードコードされていた `D:\dev\Giin` 絶対パスを「引数 → `GIIN_DIR` → 兄弟フォルダ `../Giin`」の動的解決へ変更。`test_export_from_giin.py`（8/8）・`npm test`・`npm run build` 全合格。 | **【完了】** |
| **Drop 49** | **2026-12-06** | **Track [Political-Funds-OCR-Quality]: OCR高精度化（小計統一・外周罫線除去・列別制約）＋FundMeshクレンジング＋ABR＋国税庁586万件ローカル索引・13桁統合ID 本番統合 (`CR-OQ-01`, `02`, `04`)** | `pipeline/extractor.py`<br>`pipeline/forms.py`<br>`pipeline/db.py`<br>`pipeline/column_constraints.py` (新規)<br>`pipeline/postprocess.py` (新規)<br>`pipeline/cleansing/` (新規一式)<br>`pipeline/entity_id/` (新規一式)<br>`political_funds_db.py`<br>`run_batch.py`<br>`testing/test_cleansing.py`<br>`testing/test_entity_id.py`<br>`testing/test_abr_and_nta_api.py`<br>`testing/test_pipeline_integration.py` | 1. **OCR前段高精度化 & 列別語彙制約 (`CR-OQ-04`)**: スキャナゴミ除去・外周切り残り罫線白塗り・日付列以降の固定位置マッピングにより「矢作 彰」職業誤読 (`0` → `会社役員`) を解消し、`(小計)`・ページ跨ぎ同一人物グループ統一を実装。さらに `PARSEQ` ONNX出力ロジットへの列別語彙マスク (`amount`/`date`/`occupation`、追加遅延 `+0.47ms/セル`、希少職業安全弁付) を本番統合。<br>2. **FundMeshクレンジング & ABRジオコーダー (`CR-OQ-01`)**: `raw_text` 非破壊のまま住所（郵便番号分離・番地のみ漢数字/ハイフン変換）・氏名（法人格統一・異体字 `entity_key`）・職業（編集距離1一意補正・ページ/表境界引継ぎガード）・同一報告書横断異常値検知を実装。`AbrGeocoderResolver`（SQLiteキャッシュ＋サーキットブレーカ付自動フォールバック）を統合。<br>3. **国税庁586万件ローカル索引 & 13桁統合ID (`CR-OQ-02`)**: `00_zenkoku_all_20261130.zip` より最新 **5,860,838件** をストリーミング索引化（`77.97s`）し、法人番号（13桁）・非法人政治団体 (`D`)・未特定法人 (`U`)・国会議員 (`M`)・個人 (`P`) の5系統13桁IDおよび昇格エイリアス管理を `extracted_rows` / 二層DBへ統合。実PDF 25ページ検証（**98.15s / 3.93秒/p**）で主要寄附者全件の `P` ID 名寄せ・職業統一を確認し、`pytest`（**17/17**）・`run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 48** | **2026-12-05** | **Track [Political-Funds-OCR-Quality]: 本番パイプライン ハイブリッド NPU 統合（`CR-OQ-07`）& Phase 1/2 NPU PoC（`CR-OQ-05`/`06`）** | `pipeline/ov_backend.py` (新規)<br>`pipeline/extractor.py`<br>`run_batch.py`<br>`requirements.txt`<br>`testing/test_pipeline_batch.py`<br>`scripts/poc_npu_ocr_bench.py`<br>`scripts/poc_npu_embedding_bench.py` | 1. **本番ハイブリッド NPU 統合 (`CR-OQ-07`)**: `OpenVinoDeimDetector` (`CPU`, 静的 `N=1`) ＋ `OpenVinoParseqRecognizer` (`NPU`, `.ov_cache/ndlocr_npu` 永続キャッシュ) を実装し、`NdlOcrEngine` / `run_batch.py` の `--device {auto,npu,cpu}`（デフォルト `auto`：NPU 不可時は ORT CPU へ自動フォールバック）を統合。実 PDF `001010_0026.pdf`（`--limit 3`）で `cpu` (`16.292s`) vs `npu` (`8.187s` = **1.99x**) / `auto` (`8.045s`) 全 **35/35 行 100% 一致**、`test_pipeline_batch.py`（**17/17**）および `run_test_suite.py`（Gate 1〜4）全合格。<br>2. **Phase 1/2 NPU PoC (`CR-OQ-05`/`06`)**: OCR 単体ベンチマーク（12頁/465行クロップ）で `ov_npu` ハイブリッドが **3.01x**（`12.227s`・`58.9 pages/min`・システムCPU `7.1%`・完全一致 `100.0%`）を達成。Embedding 検証（`multilingual-e5-small` 10,000件）で `ov_npu_b16` `37.652s`（**1.55x**・CPU `0.2%`）・`ov_gpu_b16` `18.810s`（**3.11x**）を確認しつつ、汎用 Embedding 単体自動名寄せは偽陽性のため不適（候補検索限定）と判定。 | **【完了】** |
| **Drop 47** | **2026-12-05** | **リポジトリ棚卸・不要資材/デッドコード削除・`storage.py` 修正・統合テスト網羅性強化** | `style.css`<br>`storage.py`<br>`political_funds_db.py`<br>`scraper.py`<br>`extract_expenses.py`<br>`extract_expense_grants.py`<br>`pipeline/extractor.py`<br>`test_wiki_client.py`<br>`testing/test_storage.py` (新規)<br>`testing/test_charts_and_date.js` (統合)<br>`testing/run_test_suite.py`<br>`requirements.txt`<br>`AGENTS.md` | 1. **不要資材削除**: 旧 Colab/単発スクリプト 3件（`political_funds_colab_pipeline.py`, `generate_download_list.py`, `fetch_yamanashi.py`）、`scratch/` 一式（19件）、`data/private/` 検証用一時ファイル 8件（別プロセス使用中 3件は除外）を削除。<br>2. **デッドコード整理・潜在バグ修正**: `style.css` 未使用クラス 2件削除、`political_funds_db.py` 旧バックフィル関数 3件（約180行）削除、各ファイルの未使用インポート/定数削除、`storage.py` の `import sys` 欠落バグ修正および `os.replace()` リトライ追加。<br>3. **テスト・設定・ドキュメント整理**: JS チャート/日付テスト 4ファイルをソート順アサーション付の `test_charts_and_date.js` へ統合、`test_storage.py` 新設、`test_wiki_client.py` のライブ通信テストを環境変数オプトイン分離、`run_test_suite.py` の Gate 2 を全 `.py` 構文検査＋全単体テスト（`.venv` 経由 `test_pipeline_batch.py` 含む）へ拡張。`requirements.txt` および `AGENTS.md`（旧 `manualLock` 記述撤去）を最新化。 | **【完了】** |
| **Drop 46** | **2026-12-05** | **Track [Political-Funds-OCR-Quality]: 商用OSS SQLite WAL レジューム対応 政治資金PDF抽出パイプライン (`CR-OQ-03`)** | `pipeline/db.py` (新規)<br>`pipeline/extractor.py` (新規)<br>`pipeline/validator.py` (新規)<br>`run_batch.py` (新規)<br>`testing/test_pipeline_batch.py` (新規) | Windows ローカル環境で数千ページ規模を安全処理できるよう、`pypdfium2` / `pdfplumber` / `opencv-python-headless` / `ndlocr-lite` (v2.0 CPU) / `pandas` / `sqlite3` WAL（GPL/AGPL 完全排除）によるページ単位抽出・検算パイプラインを構築。起動時ゾンビジョブ回収（`processing`→`pending`）、1ページ原子的コミット（`DELETE→INSERT→done`）、`Ctrl+C` Graceful Shutdown、`SetThreadExecutionState(0x80000002)` スリープ抑止、`PdfDocument` キャッシュ、HSV赤色訂正印検知、部分和検算（状態数ガード付）を実装。`test_pipeline_batch.py`（実スキャンPDF中断→再開・部分和検算・`--retry-errors`/`--retry-review` 含む **7/7 合格**）、実PDF `001010_0026.pdf`（`--limit 2` で41行抽出）、および `testing/run_test_suite.py`（Gate 1〜4＋21テスト）全合格。 | **【完了】** |
| **Drop 45** | **2026-12-05** | **Track [FM-Public-Launch]: FundMesh ローカル実名／公開全匿名分離・3列政党縦レーン・重なり回避・支出区分UI (`CR-FM-01`〜`05`)** | `FundMesh/scripts/export_from_giin.py`<br>`FundMesh/scripts/seed_d1.py`<br>`FundMesh/scripts/test_export_from_giin.py`<br>`FundMesh/package.json`<br>`FundMesh/src/App.tsx`<br>`FundMesh/src/components/` | 1. **ローカル/公開DB分離 & 誤投入防止**: `export_from_giin.py` へ `--target {local, public}` を導入し、`local` は全個人実名（ローカルD1 `individual` `70,732件` 全件実名確認済）、`public` は100万円以上寄附者・支出先個人を含め全個人匿名化（非匿名 `0件` 確認済）。`seed_d1.py --remote` に `manifest.json` 検証ガードを実装しローカルバッチ誤投入を拒否。<br>2. **3列配置・政党縦レーン・重なり回避・UI**: 左（資金提供者）・中（政党・議員・外部含む全政治団体・両面法人）・右（支出先）の3列配置、11党＋その他縦レーン、$O(N)$ 空間ハッシュグリッド重なり解消、多重エッジ用 `MultiDirectedGraph` 化、支出区分フィルタ・詳細内訳・ポリシー表示を実装（凡例「外部政治団体」削除済）。ローカル D1（`106,569` ノード / `123,331` エッジ）投入、実ブラウザ `http://localhost:8012`（コンソールエラー0件）、Python `6/6`・Vitest `2/2`・`npm run build` 全合格。 | **【完了（ローカル検証済）】** |
| **Drop 44** | **2026-12-04** | **Track [DP-Expense-And-Prefecture] Phase 1: R7 全支出明細（経常経費＋政治活動費）4並列OCR抽出 & 公開DB統合 (`CR-DP-01`〜`03`)** | `extract_expenses.py`<br>`political_funds_db.py`<br>`testing/test_extract_expenses.py`<br>`testing/test_political_funds_db.py`<br>`data/political_funds_public.db` | `(その14)` 経常経費明細および `(その15)` 政治活動費全費目の抽出・検算を `--workers 4` 並列OCR・レポートキャッシュ対応で実装し、総務省 R7 全件（`67,246件`）および都道府県優先対象 `7,146件`（`125,205件`）を完了・集約補完。公開用 DB `data/political_funds_public.db`（`84.71 MB`：`organizations: 12,217`, `organization_party_links: 8,868`, `reports: 12,636`, `donors: 11,039`, `income_details: 24,431`, `expense_details: 192,451`, `payee_address` 非存在確認済）へ同期・push (`c2b5720`)。単体テスト25件および `testing/run_test_suite.py`（Gate 1〜4）全合格。 | **【完了】** |
| **Drop 43** | **2026-12-05** | **`[GI]` / `[FM]` 政党別カラーパレット一元管理（`party_colors.js` 1箇所定義）＆視認性向上アップデート** | `party_colors.js` (新規)<br>`index.html`<br>`app.js`<br>`political_funds_db.py`<br>`testing/test_render_runtime.js`<br>`data/political_funds_public.db`<br>`FundMesh/scripts/export_from_giin.py`<br>`Drops.md` | 従来 `Giin/app.js`・`Giin/political_funds_db.py`・`FundMesh/scripts/export_from_giin.py` の3箇所に重複定義されていた政党カラーを [`party_colors.js`](file:///D:/dev/Giin/party_colors.js)（`window.PARTY_COLOR_MAP`）の1箇所へ統合し、Giin（フロントエンド・SQLite DB `parties.color_hex`）および FundMesh のすべてがそこから自動引き継ぎする構成へ統一。13政党（自民 `#D32F2F`、維新 `#6FBA2C`、国民 `#FBC02D`、公明 `#F48FB1`、立憲 `#1565C0`、参政 `#EF6C00`、民主改革の会 `#5C6BC0`、チームみらい `#00BFA5`、共産 `#8E24AA`、いのち `#D81B60`、社民 `#29B6F6`、日本保守党 `#1A237E`、中道改革連合 `#607D8B`）へ更新。`test_render_runtime.js`（全13政党カラー検証）、`run_test_suite.py`（Gate 1〜4）、`test_political_funds_db.py`（8件）、FundMesh `test_export_from_giin.py`（6件）・`npm test`・`npm run build` 全合格。 | **【完了】** |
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

### 【Drop 65】Phase 1 本番データ刷新基盤（コア先行2パス・その2収支0円即スキップ・9様式並列抽出・公開DB Git管理外化）（2026-12-08）
- **背景・課題**: Drop 46〜64 で整備した OCR 精度向上基盤（ABR ジオコーダー・国税庁 586 万件索引・13 桁統合 `entity_id`・OpenVINO ハイブリッド推論・取り消し線検出）を用い、FundMesh v1.0 公開に向けて総務省および 47 都道府県の「国政政党・国会議員・国会議員関係政治団体」および寄附接続政治団体データを最新パイプラインで刷新する必要があった。全 `54,946` PDF を単一プロセス・全 22 様式で走査する従来の手順では計算コストが過大であり、さらに 13 桁 ID 列追加により [`data/political_funds_public.db`](file:///d:/dev/Giin/data/political_funds_public.db)（`84.71 MB`）が GitHub 単一ファイル上限（`100 MB`）を超過する見込みであった。
- **技術的変更内容**:
  1. **公開 DB の Git 管理外化（`CR-RS-03` 一部完了）**: `.gitignore` に `data/political_funds_public.db` 等を追加し `git rm --cached data/political_funds_public.db` を実施（ローカル SSoT ファイルは保持）。
  2. **2 パス・9 様式・`その2` 0 円即スキップ・マルチワーカー並列化（`pipeline/db.py`, `ov_backend.py`, `extractor.py`, `base_db.py`, `run_batch.py`）**: `pdf_files.is_zero_activity`・`page_jobs.structured_json` / `is_skipped` を追加し、`claim_next_pending_job(prefer_son2_first=True)` で物理 2 頁目 `その2` を先行 OCR して `income_current_year == 0` かつ `total_expense == 0` 時に同一ファイル残頁を一括 `is_skipped = 1` 化。`extract_page_raw(..., forms_mode='fundmesh')` で FundMesh 使用 9 様式（`その1/2/5/7/11/13/14/15/16`）以外の明細 OCR をスキップし、`structured_json` 保存によって `base_db.sync_batch_db_to_base_db()` の二重 OCR を排除。`run_batch.py` で OpenVINO `NPU` ＋ `GPU.0` (iGPU) ＋ 複数 CPU ワーカー並列処理（`pending=0` 時ワーカー起動スキップ付）に対応。
  3. **マスター DB 置換互換・2 パスオーケストレータ・FundMesh 列互換修正（`master_etl.py`, `scripts/run_phase1_refresh.py`, `FundMesh/scripts/export_from_giin.py`）**: `master_etl.py` へ `(fiscal_year, pdf_filename)` キーの `seijishikin_overrides` / `donor_overrides` 優先適用および SQL サブクエリ削除による `replace_fiscal_years=['R7']`（既存 `R6` 非破壊保持＋入口ラベル残骸一掃）を実装。`scripts/run_phase1_refresh.py` に Pass 1 コア抽出（`13,008` PDF / `188,548` 頁）・表紙テキスト層即時判定＋並列トリアージ・Pass 2 寄附接続政治団体 `N1(C)` 発見抽出・非公開/公開二層監査を組み込み、`FundMesh/scripts/export_from_giin.py` の `parties.official_name` 参照不整合（旧 `party_full_name`）を是正。
- **定量成果（Step 65-A 検証完了・本番未改変）**:
  - **単体テスト & 品質ゲート**: `testing.test_pipeline_batch` + `testing.test_master_etl` **24/24 合格（70.918s）**、`testing/run_test_suite.py` **Gate 1〜4 全項目合格**（`5,969` `.py` ファイル構文・21 テストスイート・`data.js` 712 名整合性・Node.js UI テスト 3 本）。
  - **30 件実 PDF 2 パスパイロット（4 ワーカー）**: `39 files / 1,515 pages`, `error=0`, `skipped=148`, `100030_0007.pdf`（`7p`）で p2 のみ OCR 実行・残 6 頁完全スキップ実証、`overrides_applied=5`, `non_standard_org_category=0`, `R6` 保持（非公開 `672`・公開 `441`）、個人住所漏洩 `0`、`entity_id` 付与確認（実測スループット `1.042 頁/秒`）。
  - **8 ワーカー実測 & FundMesh 隔離エクスポート**: 6 PDF（`110 頁`）を **`63.55s`（`1.731 頁/秒`、約 1.66 倍高速化）**で処理。パイロット公開 DB からの `export_from_giin` 実行で `R6`（`426` 団体 / `6,775` ノード）・`R7`（`29` 団体 / `4,584` ノード）・`sql_files=17`・`static_files=8`・`indiv_nodes=7,985`・`indiv_leaks=0`・`oversized=0`、および `FundMesh` `npm test`（`Vitest 5/5`）合格を確認。

### 【Drop 64】ABR 投入前 OCR 誤読補正フック（`correct_address_ocr_errors`）7系統拡充 & 誤爆防止ガード（2026-12-07）
- **背景・課題**: Drop 63 で導入した最小 `correct_address_ocr_errors()`（3規則）の状態で実 PDF 住所（`standard60` ユニーク `1,094` 件および `political_funds_private.db` `93,433` 件）をライブ ABR へ投入した結果、表左罫線による都道府県・市区町村の先頭 1〜2 文字欠落、非対称括弧 `)` / `~` による ABR パーサーの `unknown` 化、市区町村漢字の OCR 誤読、議員会館の所在地略記、および未解決文字列での `_normalize_banchi()` による `千→1000` 誤変換が残存していた。
- **技術的変更内容**:
  1. **[`pipeline/cleansing/address.py`](file:///d:/dev/Giin/pipeline/cleansing/address.py)**: `correct_address_ocr_errors()` を 7 系統へ拡充し（①先頭ラベル・隣接列金額日付・記号・付着1漢字除去、②ビル名誤読 `ビ)V`/`ビノレ` 修正と対括弧維持型の非対称 `(`/`)`/`~` 除去、③衆参議員会館番地前置、④`東凩都`/`東尽都`/`北海道市` 補正、⑤47都道府県一意29接尾辞＋条件付`都`復元と曖昧8接尾辞除去→ABR委譲、⑥`十代出区`/`文頁区`/`新宿正`/`横浜行`/`戸塚又`/`徳島円`/`福井テ`/`山口戸`/`取行`/`頁かがわ` 等と ABR 全 1,892 市区町村で一意な先頭1文字欠落復元、⑦`丁日`→`丁目`・石川県イロハ除外付き `ト`→`1-` 補正）、さらに `clean_address()` で未解決文字列に対する `_normalize_banchi()` 非適用ガードを追加。
  2. **[`testing/test_cleansing.py`](file:///d:/dev/Giin/testing/test_cleansing.py) / [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md)**: 7 系統正例および実在地名（`地行`/`高円寺`/`妙円寺`/`大正区`/`二又町`/石川県 `湯谷町ト185`/`京都市`/`央区`/`田区`）・正常対括弧・`千→1000` 非変換の回帰テスト（`test_drop64_pre_abr_ocr_error_corrections_and_false_positive_guards`）を追加し、アーカイブ文書第5章に設計比較を追記。
- **定量成果**: ライブ ABR 評価にて `standard60`（`1,094` 種 / `2,624` 行）の都道府県解決率が `1,036→1,065/1,094 (94.7%→97.3%)`、市区町村解決率が `1,028→1,065/1,094 (94.0%→97.3%)`（全行 `97.4%`、発火 `49` 件、**退行 `0` 件**）へ上昇。`income_details` 従来 `'不明'` 住所 `977` 種（`1,569` 行）では **`524/977` 種（`53.6%`）・`1,077/1,569` 行（`68.6%`）** を解決。`quick20`（`490.99s`）は Drop 63 比 `improved=0, regressed=0`、`run_test_suite.py`（Gate 1〜4・`5,968` `.py`・`21` テスト計 `179` 件）全合格。

### 【Drop 63】Track [Political-Funds-OCR-Quality] 完了: デジタル庁 ABR ジオコーダー (`mt_town_all.csv.zip`) 本番一本化・FundMesh 連動自動起動・OCR誤読補正フック・全フォールバック廃止 Fail-Fast 化 (`CR-OQ-08`)（2026-12-07）
- **背景・課題**: Drop 62 まで住所正規化は国税庁索引由来の暫定ルールベース辞書（`DefaultAdminAddressResolver` / `admin_areas.json`）へフォールバックする構成であり、デジタル庁アドレス・ベース・レジストリ（`@digital-go-jp/abr-geocoder` ＋ `mt_town_all.csv.zip`）の厳密な町字階層照合との乖離や、ABR/NTA/ONNX/DB 等ローカル必須サービス・マスタ欠損時に暗黙フォールバックして気づかず不完全データで継続するリスクが課題であった。
- **技術的変更内容**:
  1. **ローカル閉域 ABR 環境構築 & `FundMesh` 連動自動起動**: `D:\dev\Giin\data\private\abr_geocoder\runtime\` へポータブル Node.js `v22.23.5` + `@digital-go-jp/abr-geocoder@2.3.1` を閉域配備し、[`scripts/build_abr_db_from_mt_town.mjs`](file:///d:/dev/Giin/scripts/build_abr_db_from_mt_town.mjs) によりローカル [`data/private/mt_town_all.csv.zip`](file:///d:/dev/Giin/data/private/mt_town_all.csv.zip)（`11,548,614 bytes`）のみから `common.sqlite`（**47都道府県・1,892市区町村・727,405町字**）＋54 Trie キャッシュを完全オフライン生成。`Orchestration/ports.json` に `AbrGeocoder`（Port `8013`）を登録し、[`scripts/start_abr_server.py`](file:///d:/dev/Giin/scripts/start_abr_server.py)・[`start_abr.bat`](file:///d:/dev/Giin/start_abr.bat)・[`FundMesh/scripts/ensure_abr_server.py`](file:///d:/dev/FundMesh/scripts/ensure_abr_server.py) 経由で `FundMesh` 起動時（`start.bat`, `npm run dev/preview`）に自動共起動（未準備時は即時エラー停止）。
  2. **OCR誤読補正フック新設・既存ロジックアーカイブ・ルールベース全面廃止**: 削除前の `DefaultAdminAddressResolver` / `admin_areas.json` 仕様・比較用 `git show dcc4e5f` コマンドを [`docs/legacy_rule_based_address_logic.md`](file:///d:/dev/Giin/docs/legacy_rule_based_address_logic.md) に保存。[`pipeline/cleansing/address.py`](file:///d:/dev/Giin/pipeline/cleansing/address.py) へ ABR 前段フック [`correct_address_ocr_errors()`](file:///d:/dev/Giin/pipeline/cleansing/address.py)（初期最小実装：`東京部`→`東京都`・`大阪行`→`大阪府`・`京都行`→`京都府`）を新設。[`pipeline/cleansing/abr_geocoder.py`](file:///d:/dev/Giin/pipeline/cleansing/abr_geocoder.py) を v2.3.1 JSON・`abr_cache_v2`・`preflight_check()`・町名単独誤爆防止 `_has_admin_anchor_in_input`（入力に都道府県名・市区町村/郡名のいずれも存在しない場合 `不明` とするガード）へ全面刷新し、`DefaultAdminAddressResolver` と `admin_areas.json` を完全削除。
  3. **横断 Fail-Fast 徹底**: ABR・辞書ローダ・DEIM/PARSEQ ONNX・NTA 586万件索引・政党シード・`data.js`/`pages.csv`・Base DB/`political_funds_public.db`・`entity_id` 列チェック・`FundMesh` SSoT/`manifest.json` の全暗黙フォールバックを廃止し、欠損・異常時は即時例外送出・終了コード 1 で停止する構成へ統一。
- **定量成果**: ライブ ABR（Port `8013`）接続状態での `quick20` ベンチマーク（20件/228頁/`544.41s`）にて **`その2` 5項目全一致 `95.0%`・`その1` 団体名 `100.0%`・`その2↔その7=100.0%`・Drop 62 比 `improved=0, regressed=0`** を達成（`_has_admin_anchor_in_input` により380件中9件の町名単独誤認のみ抑止）。`testing/run_test_suite.py`（Gate 1〜4・全 5,968 Python ファイル・21テスト 178件）および `FundMesh` Python `18/18`・Vitest `5/5`・`npm run build` すべて合格（本 Drop 完了により `Track [Political-Funds-OCR-Quality]` は全 CR 完了につき構想・詳細からアーカイブへ移行）。

### 【Drop 56】Track [DP-Base-DB-Architecture]: 残課題一括対応 Step C（ダウンローダー正規化・ファイル名団体名正答化・`その17`/`その13`/`その20`/`その2`改修）（2026-12-06）
- **背景・課題**: Drop 55 時点で残存していた `FORM17_HAS_ASSET_UNDECIDED` (`55%`)、`FORM01_ORG_NAME_MISMATCH` (`45%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`40%`)、`FORM20_NOT_DETECTED` (`15%`)、`UNCLASSIFIED_PAGES_PRESENT` (`10%`)、および `form_02_summary` 残余 3 件の課題を一括解消するとともに、保存ファイル名および団体名正答から末尾の `(PDF 83.6KB)` / `(PDF形式)` 等ノイズを除去し、ファイル名由来団体名を正答として統一する要件に対応した。
- **技術的変更内容**:
  1. **[`download_seijishikin.py`](file:///d:/dev/Giin/download_seijishikin.py) / [`build_r7_download_list.py`](file:///d:/dev/Giin/build_r7_download_list.py) / [`download_r7_reports.py`](file:///d:/dev/Giin/download_r7_reports.py)**: 半角・全角両対応の `strip_pdf_noise` / `normalize_pdf_filename` を共通実装し、PDF ダウンロード時（`_download_one`・`build_round_robin_queue`・`sync_csv_download_flags`・`run_crawler`）にファイル名・CSV 保存パスから `(PDF 83.6KB)`・`(PDF形式)`・`（ＰＤＦ形式 197キロバイト）` 等を自動除去するよう組み込み（兵庫県 `(010735)` や分冊 `(その1)` 等は保持）。
  2. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) / [`scripts/eval_base_db_benchmark.py`](file:///d:/dev/Giin/scripts/eval_base_db_benchmark.py)**: 構造化ファイル名から抽出した正規化団体名を `form_01_cover.org_name_raw` およびベンチマーク正解の基準値として採用。`resolve_report_page_forms` の `その20` 誤除外遮断・DP 単桁昇格順序ガード・末尾余白頁 `0` 分類を実装。`eval_base_db_benchmark.py` へ参考指標として `v_base_report_summary.total_expense` 統合支出総額一致率を追加。
  3. **[`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py) / [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)**: `その17` の `囚`/`図`/`IZ`/空欄対比と双子列幅 `w*0.26`＋内枠ホール画素比較、表紙左半面 16px 空白分割・`会計責任者` ラベル拡張・ふりがな先頭補完、`その13` `支上の総括表`/`潮収書等→1015`・2D X非重複行統合・先行金額行ペアリング、`その2` 接頭辞一致修復（`5225406→52254064`）を実装。
  4. **[`testing/test_r7_pipeline.py`](file:///d:/dev/Giin/testing/test_r7_pipeline.py) / [`testing/test_base_db.py`](file:///d:/dev/Giin/testing/test_base_db.py)**: PDF容量/形式ノイズ除去、ダウンロード先正規化リネーム、Step C 各パーサー・ソルバーの単体テストを追加。
- **定量成果**: `quick20`（20件 / 228頁 / `484.61秒`）にて Drop 55 比 **`improved = 13` / `regressed = 0`**、Drop 54 比 **`improved = 64` / `regressed = 0`**。`form_02_summary` 5項目全一致 `90.0%`、`form_01_cover` 団体名一致 `100.0%`、`form_13` 支出総額一致 `65.0%`（`v_base_report_summary` 統合 `90.0%`）、`form_17` 有無確定 `96.1%`、`form_20` 検出 `100.0%`、未分類頁 `0.0%`。単体テスト 44/44 件・`run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 55】Track [DP-Base-DB-Architecture]: 構造的抽出精度改善 Step B（昇順様式解決・2Dグリッド・表紙ROI・`その17`画素判定・会計恒等式ソルバー）（2026-12-06）
- **背景・課題**: Drop 54 の自動採点ベンチマーク（`quick20`: 20件 / 228頁）において、`FORM20_NOT_DETECTED` (`95%`)、`UNCLASSIFIED_PAGES_PRESENT` (`95%`)、`FORM17_HAS_ASSET_UNDECIDED` (`65%`)、`FORM01_ORG_NAME_NULL` (`60%`)、`FORM13_GRAND_TOTAL_MISMATCH` (`60%`)、`FORM02_DIGIT_SCALE_OR_BORDER` (`45%`) の 6 項目が上位失敗要因として特定され、個別チューニングではなく文書構造・表座標・会計制約に基づく一括改善（Step B）が必要であった。
- **技術的変更内容**:
  1. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) / [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py) / [`run_batch.py`](file:///d:/dev/Giin/run_batch.py)**: `page_jobs` へ `detected_form_no` / `is_attachment` を非破壊追加し、分冊メタデータ解析（`（１／４）〔...〕`, `(その1) (PDF ...)`, `_1/_2` 識別および兵庫県 6 桁識別子 `(011025)` 保持）と `resolve_report_page_forms`（先頭頁=`その1` 固定・後続頁での表紙誤上書き禁止・`その1〜20` 単調昇順 DP・`15` 以降の `7→17` 補正・跨ページ明細継続伝播）を実装。
  2. **[`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py)**: `その20` 宣誓書の添付書類チェックリスト内文言（「政治資金監査報告書」）による誤除外を解消し、テキスト埋め込み PDF 向け `_build_2d_text_grid_from_plumber_page`（X/Y 座標投影グリッド化＋デジタルテキスト保持）、表紙 `その1` 左半面の縦罫線（`label_div_x`）項目/値分割 ROI、および `その17` OpenCV セル黒画素密度判定（`_inspect_son17_asset_hints`）を実装。
  3. **[`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)**: `extract_row_amount_candidates` による複数金額候補生成（3桁区切り枠外桁切り捨て・二重線消去候補・分割セル枠線 `'1'`/`'11'`/`'111'`/`'○○○'`・収入区分小計和）と、`reconcile_son2_with_identities` / `reconcile_son13_with_summary2`（明示 `0` 非上書き・接尾辞桁欠落修復優先・タイ時非変更・`その2` 支出総額アンカー保持）、表紙 `(ふりがな)` 位置フォールバックを実装。
  4. **[`testing/test_base_db.py`](file:///d:/dev/Giin/testing/test_base_db.py)**: 分冊連結＆昇順シーケンス・`その20` 非除外・複数候補恒等式ソルバー・`その17` 画素判定・`0` 非上書き＆`その13` アンカー保護の各単体テストを追加（計 14 件合格）。
- **定量成果**: `quick20`（20件 / 228頁 / `481.18秒`）にて Drop 54 ベースライン比 **`improved = 51` チェック / `regressed = 0`** で退行ゲート合格。`form_02_summary` 5項目全一致 `25.0% → 85.0%`、`form_01_cover` 団体名一致 `15.0% → 50.0%`（NULL率 `60.0% → 5.0%`）、`form_13` 支出総額一致 `40.0% → 60.0%`、`form_17` 有無確定率 `25.8% → 50.2%`、`form_20` 検出率 `5.0% → 85.0%`、未分類頁率 `18.0% → 0.9%`。`testing/run_test_suite.py`（Gate 1〜4）全合格。

### 【Drop 53】Track [DP-Base-DB-Architecture]: 全22様式 基本DB実装（`NULL`/`0`厳密区別）・2行ヘッダCSV出力・抽出精度是正（2026-12-06）
- **背景・課題**: 実PDF検証により、①`form_01_cover` 左半面（所在地・代表者・会計責任者・事務担当者）の表検出漏れおよび活動区域 OCR 誤読（「一の都道府県の区域内」）とチェックボックス多値保持、②`その2` の党費/会費 `0`・納入員数 `0`・`〇` の欠落、③`その7` 1行目ドロップ・行番号の氏名混入・空枠 `1 1 1` ノイズ、④`その17` 有無マークの誤金額化・`政治資金監査報告書` の `16号様式` 誤分類、⑤未検知 `NULL` と原本 `0` の明確区別および2行ヘッダCSV出力対応が必要となった。
- **技術的変更内容**:
  1. **[`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py) 新設 & [`run_batch.py`](file:///d:/dev/Giin/run_batch.py) 統合**: 全28テーブル＋`v_base_report_summary` を `DEFAULT NULL` 基準で生成し、`sync_batch_db_to_base_db` と 2行ヘッダ＋`"NULL"`/`"0"` 明示 CSV エクスポート（`export_base_db_to_csv`）を実装。
  2. **[`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py) / [`pipeline/extractor.py`](file:///d:/dev/Giin/pipeline/extractor.py) / [`pipeline/db.py`](file:///d:/dev/Giin/pipeline/db.py) 改修**: 表紙左半面オープンレイアウト用水平/垂直罫線除去バンド分割・`0/1/NULL` チェックボックス正規化・`allow_zero=True` & 先行 `1 1 1` / 円枠後続/小数点アートファクト除外・`その17`/`その20` 構造化抽出・付随監査報告書除外を実装。
  3. **検証結果**: `testing/test_base_db.py`（7/7）・`testing/run_test_suite.py`（Gate 1〜4）全合格、および実PDF 2件（`2025_総務省_新時代政策研究会(髙市 早苗).pdf` 161p・`2025_奈良県_高市早苗連合後援会.pdf` 9p）での29 CSV 出力を検証完了。

### 【Drop 51】Track [DP-Base-DB-Architecture]: 全22様式 基本DBテーブル定義書 & 基本DB→統合マスターDB変換アーキテクチャ設計（2026-12-06）
- **背景・課題**: 現行の汎用バッチ抽出 DB（`extracted_rows`：22列縦持ち）では、表紙（`その1`）の政治団体区分・活動区域・資金管理団体/国会議員関係政治団体区分・事務担当者情報、総括表（`その2`・`その13`）の収支細目、寄附・パーティーあっせん期間（`その8`・`その12`）、特定パーティー支払者数・開催場所（`その10`）、資産・不動産利用現況（`その17`〜`その19`）、宣誓書・添付確認（`その20`）、`15号様式`・`16号様式` の固有項目をそのまま保持できず、下流統合マスターDBとの責務境界の設計明文化が必要であった。
- **技術的変更内容**:
  1. **[`docs/base_db_table_definitions.md`](file:///d:/dev/Giin/docs/base_db_table_definitions.md) 新設**:
     - `PDF → Pipeline → 基本DB (data/private/political_funds_base.db) → 抜粋・集計・名寄せ・検算 ETL → 統合マスターDB（非公開/公開二層） → Giin / FundMesh` の全体アーキテクチャと各層の機微情報ポリシーを定義。
     - 共通管理・名寄せ基盤 6 テーブル（`base_reports`［`report_uid` 主連結］, `pdf_files`［`part_no`/`total_parts` 分冊対応］, `page_jobs`, `entities`, `entity_id_aliases`, `entity_sequences`）および全 22 様式テーブル（`form_01_cover`〜`form_20_oath`, `form_1015_no_receipt_expenses`, `form_1016_transfer_purpose`）の共通メタ 10 列・全固有列・制約・インデックス・ER図を策定（複数年度蓄積・1年度N分冊・訂正/解散・`row_kind` による小計/合計/その他一括の分離＋原票 `*_raw` 非破壊保持）。
     - 総務省（`その2（全国）`＋`その3〜6`＋`その13`）と都道府県（`その2都` 左右2カラム並列）の差異および分冊完遂チェックを統合する `v_base_report_summary` ビュー SQL、会計恒等式・年次連続性検算・`is_other_aggregate = 1` 補完算出式、統合マスター DB 11 テーブル＋分析ビューへの `report_uid` / `is_active = 1` 単位マッピング・個人情報物理除外仕様を定義。
  2. **[`docs/pipeline_db_table_definitions.md`](file:///d:/dev/Giin/docs/pipeline_db_table_definitions.md)・[`Drops.md`](file:///d:/dev/Giin/Drops.md) 連携更新**: 現行抽出 DB と次期基本DBの関係注記および `Track [DP-Base-DB-Architecture]`（`CR-BD-01`〜`03`）を追加。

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
