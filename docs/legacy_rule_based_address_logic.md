# 既存ルールベース住所処理ロジック アーカイブ記録（Drop 63 / CR-OQ-08 移行前）

> 作成日: 2026-12-07  
> 目的: Drop 63（`CR-OQ-08`）におけるルールベース住所フォールバック完全廃止およびデジタル庁 ABR ジオコーダー（[`mt_town_all.csv.zip`](file:///D:/dev/Giin/data/private/mt_town_all.csv.zip) 基盤）一本化にあたり、削除・改修前の既存住所正規化・都道府県解決ロジックおよび辞書仕様を保存し、後から比較検討・`correct_address_ocr_errors()` 拡充時の参照資料として利用できるようにする。

---

## 1. Git アーカイブ参照・復元コマンド

- **Drop 62 マージ時点（廃止直前）の `main` コミットハッシュ**: `dcc4e5fcd25dce61891651faa0d317f7de8c1794`
- **廃止・改修対象ファイル**:
  - [`pipeline/cleansing/address.py`](file:///d:/dev/Giin/pipeline/cleansing/address.py)（`DefaultAdminAddressResolver`）
  - `pipeline/cleansing/dictionaries/admin_areas.json`（物理削除）
  - [`pipeline/cleansing/abr_geocoder.py`](file:///d:/dev/Giin/pipeline/cleansing/abr_geocoder.py)（旧 v1 パーサ・サーキットブレーカ・`self.fallback`）
  - [`political_funds_db.py`](file:///d:/dev/Giin/political_funds_db.py)（`normalize_prefecture_from_address()`）
  - [`pipeline/base_db.py`](file:///d:/dev/Giin/pipeline/base_db.py)（`L1469-1479` のフォールバック補完）

```bash
# 廃止直前の辞書およびコードを参照・復元する例
git show dcc4e5fcd25dce61891651faa0d317f7de8c1794:pipeline/cleansing/dictionaries/admin_areas.json
git show dcc4e5fcd25dce61891651faa0d317f7de8c1794:pipeline/cleansing/address.py
git show dcc4e5fcd25dce61891651faa0d317f7de8c1794:pipeline/cleansing/abr_geocoder.py
```

---

## 2. 新旧パイプライン構造比較

| 処理段階 | 旧パイプライン（Drop 62 まで） | 新パイプライン（Drop 63 / CR-OQ-08 以降） |
|---|---|---|
| ① 文字・郵便番号前処理 | `preprocess_common()` + `_POSTAL_RE` による郵便番号抽出・空白圧縮 (`compact_body`) | 同左（`preprocess_common()` + 郵便番号分離 + 空白圧縮 `compact_body`） |
| ② OCR 特有誤読補正 | `DefaultAdminAddressResolver.resolve()` 冒頭に3件の正規表現のみ混在 | 独立フック関数 **`correct_address_ocr_errors(compact_addr)`** を新設し ABR 投入直前に実行 |
| ③ 行政区画・町字解決 | `AbrGeocoderResolver` (`mode="auto"`) → 失敗・低一致時は **`DefaultAdminAddressResolver`**（正規表現＋`admin_areas.json` 辞書）へ無言フォールバック | **`AbrGeocoderResolver`**（`mt_town_all.csv.zip` 構築ローカル REST サーバー必須）。未稼働・通信失敗時は **`AbrGeocoderUnavailableError`** で即時停止（単体テストの明示 `resolver=` スタブ注入のみ許可） |
| ④ 番地・名寄せキー生成 | `_normalize_banchi()`（漢数字→算用数字変換、記号統一）+ `variant_kanji.json` 置換 | 同左 |
| ⑤ DB 同期・可視化層 | `base_db.py` は引数なし `clean_address()` でルールベース呼出。`political_funds_db.py` は `except Exception: pass` ＋ `_TOKYO_WARDS` / `CITY_TO_PREF` / `_SHORT_PREF_PREFIX` の独自フォールバック | すべて ABR 経由の解決に統一（例外握り潰し・独自市区町村辞書フォールバックを撤廃、国内未一致のみ外国語判定→`不明`） |

---

## 3. 既存実装と辞書の詳細記録

### 3-1. `pipeline/cleansing/dictionaries/admin_areas.json` の構成と件数
削除前の辞書（計 2,964 行）は以下の 6 キーで構成されていた：

| キー | 型 | 件数 | 内容と用途 |
|---|---:|---:|---|
| `prefectures` | `list` | 47 | 北海道〜沖縄県の47都道府県名リスト |
| `designated_cities` | `dict` | 20 | 20政令指定都市名 → 都道府県名マッピング（札幌市〜熊本市） |
| `tokyo_23_wards` | `list` | 23 | 東京23区名リスト（千代田区〜江戸川区） |
| `municipalities` | `dict` | 1,955 | 一意な市区町村・郡名 → 都道府県名マッピング |
| `ambiguous_municipalities` | `dict` | 2 | 同名市（`伊達市: [北海道, 福島県]`, `府中市: [広島県, 東京都]`）候補リスト |
| `towns_unique` | `dict` | 897 | 市区町村名の先頭表記を欠落し町名のみ記載された住所の逆引き辞書（`parsers.py` / Drop 62 整備） |

### 3-2. `DefaultAdminAddressResolver` (`pipeline/cleansing/address.py`) の旧処理ロジック
1. **先頭 OCR 誤読の応急補正（3パターンのみ）**:
   - `^東京部(?=.{2,})` → `東京都`
   - `^(?:大阪行|大坂府)(?=.{2,})` → `大阪府`
   - `^京都行(?=.{2,})` → `京都府`
2. **都道府県名の解決順（フォールバック階層）**:
   - Step 1: 先頭 47 都道府県（`_pref_re`）の一致
   - Step 2: 20 政令指定都市（`_designated_re`）の前方一致
   - Step 3: 東京 23 区（`_ward_re`）の前方一致 → `東京都`
   - Step 4: 最長前方一致で `municipalities`（1,955件）を引く
   - Step 5: 最長前方一致で `ambiguous_municipalities`（`伊達市`, `府中市`）に一致し、かつ `hint_prefecture` が候補に含まれる場合のみ `hint_prefecture` を採用
   - Step 6: 上記で一致しなければ `towns_unique`（897件）を前方一致し都道府県とみなす
3. **市区町村名の切り出し**:
   - 正規表現 `_muni_re`（政令市+区／`郡`+町村／`四日市|廿日市|十日町|市川|市原|町田`+`市町`／一般市区町村）と辞書前方一致 `municipalities` / `ambiguous_municipalities` のうち**長い方**を採用。未一致なら `towns_unique` キーを `municipality` とみなす。
4. **町字と番地の分割**:
   - 境界正規表現 `_banchi_start_re`（先頭のアラビア数字 `\d` または漢数字+`丁目|番地|番(?!町)|号|ー|の[数字]` の直前）で `town` と `banchi` を分割。

```python
# 参考: 旧 DefaultAdminAddressResolver の主要正規表現定義 (dcc4e5f 時点)
self._muni_re = re.compile(
    f"^(?:"
    f"(?:(?:{city_alt})(?:[^市区町村]{{1,6}}?区)?)"
    f"|(?:[^郡市区町村]{{1,6}}?郡[^市区町村]{{1,8}}?[町村])"
    f"|(?:(?:四日市|廿日市|十日町|市川|市原|町田)[市町])"
    f"|(?:[^市区町村]{{1,10}}?[市区町村])"
    f")"
)
self._banchi_start_re = re.compile(
    r"(?="
    r"\d"
    r"|(?:[〇零一二三四五六七八九十百千]+(?:丁目|番地|番(?!町)|号|[ー―−‐\-]|の(?=[〇零一二三四五六七八九十\d])))"
    r")"
)
```

### 3-3. `AbrGeocoderResolver` (`pipeline/cleansing/abr_geocoder.py`) の旧フォールバック機構
- モード: `auto`, `rest`, `cli`, `off` を持ち、デフォルトは `auto`。
- `self.fallback = DefaultAdminAddressResolver()` を常に保持。
- `_rest_disabled` / `_cli_disabled` フラグにより、一度通信エラー・コマンド不在が起きると以降の全リクエストを無言でスキップし `self.fallback.resolve()` を返していた。
- さらに `abr_res.match_level >= self.min_match_level`（デフォルト `2`）または `abr_res.city` が空だった場合も `self.fallback.resolve()` へフォールバックしていた。
- JSON パースは旧 v1 スキーマ前提（数値 `match_level`、単一文字列 `city`, `town`, `block`, `addr1`, `other`）であり、v2.3.1 の `county`/`ward`/`oaza_cho`/`chome`/`koaza`/`others` 配列には未対応だった。

### 3-4. `political_funds_db.py` (`normalize_prefecture_from_address`) の旧処理ロジック
1. 全文から 47 都道府県名の部分一致検索（`if pref in s: return pref`）※住所本文途中の町名等に県名が含まれる誤検知リスクあり
2. `try: clean_address(...) except Exception: pass` で例外を無言握り潰し
3. `_TOKYO_WARDS`（23区前方一致）
4. `parsers.CITY_TO_PREF` の部分一致検索（`if city in s: return pref`）
5. `_SHORT_PREF_PREFIX`（`北海道/東京/大阪/京都/青森..沖縄` の前方一致）
6. `FOREIGN_COUNTRIES` または英字4文字以上 `[A-Za-z]{4,}` なら `'日本国外'`、それ以外は `'不明'`

### 3-5. `pipeline/base_db.py` (`L1469-1479`) の旧処理ロジック
```python
if not pref and (caddr or addr):
    resolved_pref = str(
        clean_address(caddr or addr, hint_prefecture=hint_prefecture).extra.get("prefecture") or ""
    ).strip()
    if resolved_pref:
        pref = resolved_pref
if not pref and caddr:
    for pname in PREF_NAME_TO_CODE:
        if pname != "総務省" and caddr.startswith(pname):
            pref = pname
            break
```
- `resolver` 引数を渡さずに `clean_address()` を呼んでいたため、実際には常にルールベースの `DefaultAdminAddressResolver` を経由していた。

---

## 4. 今後の比較検討・`correct_address_ocr_errors()` 拡充に向けた観点

実 PDF（`quick20` / `standard60` / 都道府県選管分）に対する ABR 実測結果を見ながら、今後以下を比較・検証する：

1. **OCR 文字誤読の吸収 (`correct_address_ocr_errors()`)**:
   - ABR のトライ探索は都道府県名・市区町村名・町名の先頭文字一致に依存するため、`東京部`→`東京都`、`大阪行`→`大阪府`、`大坂府`→`大阪府`、`京都行`→`京都府` 以外にどのような OCR 誤読（例：`区`/`町`/`村`/`市` の崩れ、`ケ`/`ヶ`/`ノ`/`の`、濁点欠落、`丁目` の誤読、番地・ビル名の事前干渉等）が ABR 不一致を起こすかログ収集し、`correct_address_ocr_errors()` へ段階的に拡充する。
2. **都道府県省略かつ同名市区町村（`府中市`, `伊達市`, `港区`, `中央区`, `北区`, `西区`, `南区`, `東区`, `旭区`, `緑区` 等）の扱い**:
   - 旧ルールベースでは `hint_prefecture` を `DefaultAdminAddressResolver` 内の `ambiguous_municipalities` 解決にのみ使用していた。ABR 単体では都道府県省略の `港区...`（東京都 vs 大阪市港区 vs 名古屋市港区）、`府中市...`（東京都 vs 広島県）などで曖昧性が残る場合があるため、今後 `mt_town_all.csv.zip` に基づく ABR 応答で未解決・複数候補となるパターンが出た場合、`hint_prefecture` を ABR クエリ前段に補うべきか等の設計比較に本記録を活用する。
3. **町名のみ・略記住所（旧 `towns_unique` 対象ケース）のヒット率比較**:
   - 収支報告書の原本で市区町村すら記載されず町名のみ（例：`永田町1-7-1` 等）がどの程度存在し、ABR でどこまで解決できるか（あるいは `correct_address_ocr_errors()` や前処理でどこまで補助が必要か）を比較する。

---

## 5. Drop 64 における `correct_address_ocr_errors()` 拡充内容と旧ルールベースとの比較

Drop 64 にて、`standard60`（全 60 報告書・ユニーク住所 `1,094` 件 / `2,624` 行）および `political_funds_private.db`（ユニーク住所 `93,433` 件、うち `income_details` 未解決 `977` 種）の実測分析に基づき、[`correct_address_ocr_errors()`](file:///d:/dev/Giin/pipeline/cleansing/address.py) を最小 3 規則から **7 系統**へ拡充した。

### 5-1. 旧ルールベースとの役割比較（非復活原則の維持）
- **旧ルールベース (`DefaultAdminAddressResolver` / `admin_areas.json`)**: `clean_address()` 内で都道府県・市区町村・町名の行政境界判定そのものを独自辞書（1,955 市区町村・897 一意町名）で行っていた。
- **Drop 64 (`correct_address_ocr_errors()` + ABR)**: 都道府県・市区町村の推測補完は復活させず、OCR 文字化け・罫線欠け・ABR パーサー停止記号の整形のみを実施し、全住所の行政区画解決はデジタル庁 ABR サーバー（`mt_town_all.csv.zip`）のみが担当する。

### 5-2. 実装した 7 系統の補正ルールと誤爆防止ガード
1. **先頭ラベル・隣接列金額日付・記号・付着 1 文字ゴミ除去**: `847,567R7/l1/10...`、`事務局?`、`所在地`、先頭句読点・記号（`;` 等）、有効都道府県名直前の付着単一漢字（`日東京都...`）。
2. **ビル名誤読修正 & 非対称括弧/チルダ除去**: `ビ[)）]...`/`ビノレ`→`ビル`、および正常な対括弧 `(電気工事組合内)` を保持したまま単独 `(` / `)`・`~` のみ除去（ABR `unknown`/誤一致の原因解消）。
3. **議員会館略記補完**: `東京都`/`千代田区`/`永田町` 未記載時の `衆議院第一/第二議員会館`・`参議院議員会館` へ番地前置。
4. **都道府県文字誤読補正**: `東[凩尽]都`→`東京都`、`北海道市(?=<札幌10区>)`→`北海道札幌市` 等。
5. **表左罫線による都道府県先頭欠落**: 全 47 都道府県で数学的に一意な 29 接尾辞＋条件付 `都`（`京都` 除外）を復元。複数県に跨る曖昧 8 接尾辞（`川県`/`島県` 等）は推測せず破損接頭辞のみ除去して ABR へ委譲。
6. **市区町村・特別区の OCR 誤読 & 一意 1 文字欠落**: `十代出区`/`文頁区`/`新宿正`/`横浜行`/`戸塚又`/`徳島円`/`福井テ`/`山口戸`/`取行`/`頁かがわ` 等および ABR 1,892 市区町村で一意な `代田区`/`宿区`/`黒区`/`馬区`/`並区`/`古屋市`/`葉市`/`幌市`/`台市`＋所属区確定 `浜市`/`阪市`/`都市` を復元（全国重複する `央区`/`田区`/`島市`/`地行`/`妙円寺`/`大正区`/`二又町` 等は明示除外）。
7. **番地表記誤読補正 & 未解決文字列の `千→1000` 防止**: `丁日`→`丁目`、ハイフン番地内 `ト`→`-1-`/`1-`（石川県イロハ地番地帯を除外）、および ABR 未解決文字列に対する `_normalize_banchi()` 非適用ガード。

### 5-3. 実測改善数値
- `standard60`（ライブ ABR `clean_address()`）:
  - ユニーク住所（`1,094` 件）: 都道府県 `1,036 → 1,065 (94.7% → 97.3%)`、市区町村 `1,028 → 1,065 (94.0% → 97.3%)`、退行 **`0`** 件（補正発火 `49` 件）。
  - 全行（`2,624` 行）: 都道府県・市区町村とも `2,556 / 2,624 (97.4%)`。
- `political_funds_private.db` `income_details` の従来 `'不明'` レコード（`977` 種 / `1,569` 行）:
  - 都道府県解決: **`524 / 977` 種 (`53.6%`) / `1,077 / 1,569` 行 (`68.6%`)**（うち市区町村解決 `506 / 977` 種）。
