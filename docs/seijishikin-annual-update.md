# 総務省 政治資金収支報告書 次年度データ更新手順書

総務省ホームページで次年度（例: 令和7年分・令和8年公表）の「国会議員関係政治団体の収支報告書一覧」URL が公開された際、**本プロジェクトで URL と対象年度を共有するだけで一括反映・複数年度公開**できるように構成されています。

---

## 1. 事前準備（確認事項）

次年度データを取り込む前に、以下の2点をご用意ください（AI エージェントへ連携する場合はチャットで両方をお伝えください）：

1. **総務省 国会議員関係政治団体一覧 URL**:
   - 例: `https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html`
   - URL パス内の `/SSYYYYMMDD/` から公開 ID（例: `SS20261127`）が自動抽出され、保存先フォルダおよび補正ファイル名が自動決定されます。
2. **対象収支年度表記**:
   - 例: `令和7年`（フロントエンド上では「令和7年分」および「R7収入額」「R7支出額」として表示されます）。

※ 現職国会議員データ（`data.js`）に新当選議員が増えている場合は、先に [`scraper.py`](../scraper.py) で `data.js` を更新した上で `python -m giin.member_name_db` を実行し、名寄せマスター DB (`data/giin/member_name_db.json`) を最新化しておくことを推奨します。

---

## 2. ワンストップ一括更新コマンド（`update_seijishikin_year.py`）

```bash
python update_seijishikin_year.py \
  --url "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html" \
  --fiscal-year "令和7年"
```

このコマンド1本で、以下の処理が順番に自動実行されます：

1. **PDF ダウンロード（[giin/soumu_crawler.py](../giin/soumu_crawler.py)）**:
   - `seijishikin_reports/<公開ID>/pdfs/` に PDF を直列・間隔ガード付き（`--delay 0.7` 秒）で保存します（`.gitignore` 対象）。
   - `seijishikin_reports/<公開ID>/index_meta.json` に一覧メタデータと `release_id` を保存します。
2. **PDF 1枚目 OCR・議員 ID 紐づけ（[giin/member_mapper.py](../giin/member_mapper.py)）**:
   - 1ページ目「公職の候補者の氏名」欄を WinRT OCR で読み取り、`data/giin/member_name_db.json` と照合します。
   - 結果を `seijishikin_reports/<公開ID>/member_map.json` / `.csv` に出力します。
3. **2ページ目収支総額抽出 & 検算（[giin/finance_summary.py](../giin/finance_summary.py)）**:
   - 2ページ目「収支の総括表」（未記載時は 3/4 ページ目フォールバック）から「本年の収入額」「支出総額」を抽出し、2つの会計恒等式で自動検算します。
   - `seijishikin_overrides/<公開ID>.json` が存在する場合、登録済みの目視確定値を優先適用します。
4. **複数年度データ統合（[seijishikin_summary.js](../seijishikin_summary.js)）**:
   - 既存の過去年度（例: `令和6年`）データをそのまま保持し、新年度を追加した複数年度版 `window.SEIJISHIKIN_DATA` をアトミック生成します（最新年度が `default_year` になり、個別リスト・詳細ポップアップ双方の「収支年度」切替から過去年度も閲覧できます）。
   - 最新年度となった場合は `data/giin/seijishikin_member_map.json` / `.csv` も同期更新されます。

---

## 3. 自動検算で未確定（`partial` / `unverified`）が残った場合の確認フロー

手書き訂正・二重線・特殊なマス目印字等により自動検算をパスしなかった PDF が残った場合、`update_seijishikin_year.py` は中断せずに以下を自動生成して案内を表示します：

- 未確定リスト JSON: `seijishikin_reports/<公開ID>/review_pending.json`
- 目視確認用コンタクトシート画像: `seijishikin_reports/<公開ID>/review_sheet_1.png`, ...

### 対応手順
1. AI エージェント（または担当者）が `review_sheet_*.png`（および必要に応じ元 PDF）を確認し、2つの会計恒等式：
   - `income_total == carried_over_prev + income_current_year`
   - `income_total - expenditure_total == carried_over_next`
   を満たす確定値を読み取ります。
2. `seijishikin_overrides/<公開ID>.json` を作成・追記します（書式は [seijishikin_overrides/SS20251128.json](../seijishikin_overrides/SS20251128.json) と同一）：
   ```json
   {
     "100740_0007.pdf": {
       "income_total": 5000000,
       "carried_over_prev": 3000000,
       "income_current_year": 2000000,
       "expenditure_total": 0,
       "carried_over_next": 5000000,
       "page_used": 2,
       "note": "手書き二重線訂正確認"
     }
   }
   ```
3. `--rebuild-only` 付きで再実行すると、PDF 再取得・再 OCR なしで即座に再検証・`seijishikin_summary.js` 再生成が完了します：
   ```bash
   python update_seijishikin_year.py \
     --url "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html" \
     --fiscal-year "令和7年" \
     --rebuild-only
   ```

---

## 4. 検証と反映

更新後は必ずテストスイートを実行し、`review_pending` が 0 件（全件検算確定）であることおよびフロントエンド描画が正常であることを確認してからコミット・プッシュしてください：

```bash
python testing/run_test_suite.py --scope giin
python -m unittest testing/giin/test_seijishikin.py -v
```
