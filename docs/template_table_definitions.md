# 政治資金収支報告書 様式・テーブル定義書

> 自動生成元: `Template/総務省.xlsx` / `Template/都道府県.xlsx`  
> 再生成コマンド: `python -m pipeline.build_form_specs`  
> ランタイム定義: [`pipeline/form_specs.json`](file:///d:/dev/Giin/pipeline/form_specs.json) / パーサー実装: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)

---

## 1. 様式一覧および総務省・都道府県差分マトリクス

| 様式ID | 名称 | 種別 (`role`) | 総務省シート | 都道府県シート | レイアウト・パーサー仕様 |
|:---:|:---|:---:|:---:|:---:|:---|
| `1` | その1（表紙） | `cover` | その１ | その１ | 構造ラベル抽出（表紙・資産総括・宣誓書等） |
| `2` | その2（収支の総括表） | `summary` | その２（全国） | その２都 | 総務省: `single_column`, 都道府県: `dual_column` |
| `3` | その3（機関紙誌・事業収入） | `detail` | その３ | その３ | left=`item_name`, after_date=`['remarks']` |
| `4` | その4（借入金） | `detail` | その４ | その４ | left=`payer_or_payee`, after_date=`['remarks']` |
| `5` | その5（交付金収入） | `detail` | その５ | その５ | left=`payer_or_payee`, after_date=`['address', 'remarks']` |
| `6` | その6（その他の収入） | `detail` | その６ | その６ | left=`item_name`, after_date=`['remarks']` |
| `7` | その7（寄附の内訳） | `detail` | その７ | その７ | left=`payer_or_payee`, after_date=`['address', 'occupation', 'remarks']` |
| `8` | その8（寄附のあっせん） | `detail` | その８ | その８ | left=`payer_or_payee`, after_date=`['remarks', 'address', 'occupation', 'remarks']` |
| `9` | その9（政党匿名寄附） | `detail` | その９ | その９ | left=`address`, after_date=`['remarks']` |
| `10` | その10（特定パーティー収入） | `detail` | その10 | その10 | left=`item_name`, after_date=`['address', 'remarks']` |
| `11` | その11（政治資金パーティー対価） | `detail` | その11 | その11 | left=`payer_or_payee`, after_date=`['address', 'occupation', 'remarks']` |
| `12` | その12（パーティー対価あっせん） | `detail` | その12 | その12 | left=`payer_or_payee`, after_date=`['remarks', 'address', 'occupation', 'remarks']` |
| `13` | その13（支出の総括表） | `summary` | その13 | —（未存在） | 総務省: `single_column` |
| `14` | その14（経常経費の内訳） | `detail` | その14 | その14 | left=`item_name`, after_date=`['payer_or_payee', 'address', 'remarks']` |
| `15` | その15（政治活動費の内訳） | `detail` | その15 | その15 | left=`item_name`, after_date=`['payer_or_payee', 'address', 'remarks']` |
| `16` | その16（交付金支出の内訳） | `detail` | その16 | その16 | left=`item_name`, after_date=`['payer_or_payee', 'address', 'remarks']` |
| `17` | その17（資産等の総括表） | `asset` | その17 | その17 | 構造ラベル抽出（表紙・資産総括・宣誓書等） |
| `18` | その18（資産等の項目別内訳） | `asset` | その18 | その18 | left=`item_name`, after_date=`['remarks']` |
| `19` | その19（不動産の利用の現況） | `asset` | その19 | その19 | 構造ラベル抽出（表紙・資産総括・宣誓書等） |
| `20` | その20（宣誓書・添付書類） | `oath` | その20 | その20 | 構造ラベル抽出（表紙・資産総括・宣誓書等） |
| `1015` | 15号様式（領収書等を徴し難かった支出の明細書） | `no_receipt` | 15号様式 | 15号様式 | left=`item_name`, after_date=`['remarks']` |
| `1016` | 16号様式（振込明細書に係る支出目的書） | `purpose_doc` | 16号様式 | 16号様式 | left=`item_name`, after_date=`['item_name']` |

---

## 2. 総務省・都道府県 特殊様式の差分仕様

| 対象様式 | 差分・構造仕様 | パイプライン処理ルール |
|:---|:---|:---|
| **`その２（全国）`（総務省）** | 縦 1 カラム構成（上段: 収支の総括表 / 中段以降: 収入項目別内訳） | `parse_son2_summary()` により行単位で収入・支出総括行および収入項目別行を抽出 |
| **`その２都`（都道府県）** | **左右 2 カラム並列構成**（左側: Ⅰ収入総額・収入項目別内訳 / 右側: Ⅱ支出総額・経常経費・政治活動費） | `parse_son2_summary()` 内で右側の支出系マーカー（`Ⅱ`、`支出総額`、`経常経費`、`政治活動費` 等）を検出し、1 行を左右 2 領域に分割して両方独立抽出 |
| **`その13`（総務省のみ）** | 総務省版では支出の総括表を独立シート `その13` として記載（都道府県版は `その２都` 右側へ統合） | `parse_son13_expense_summary()` により `section_type = "その13（支出の総括表）"` で経常経費・政治活動費・合計を構造化抽出 |
| **`15号様式`** | 領収書等を徴し難かった支出の明細書（見出し 2 段: `項目` / `摘要` / `金額` / `年月日` / `領収書等を徴し難かった事情`） | `form_no = 1015` として `parse_style15_no_receipt()` へルーティングし、項目・摘要・金額・日付・事情（`remarks`）を抽出 |
| **`16号様式`** | 振込明細書に係る支出目的書（金額列なし：`項目` / `摘要` のみで経常経費・政治活動費を列挙） | `form_no = 1016` として `parse_style16_purpose()` へルーティングし、`14`/`15` 誤判定を抑止した上で金額なし目的書レコードとして抽出 |

---

## 3. 各様式の列定義テーブル（Excel 原列名 → パイプライン抽出フィールド）

### 様式 `2`: その2（収支の総括表）

- **役割**: `summary` / **left 列**: `item_name` / **after_date 列順**: `['item_name', 'amount']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 項目 | `item_name` |
| C6 | 金額 | `amount` |
| C7 | 項目 | `item_name` |
| C13 | 金額 | `amount` |

### 様式 `3`: その3（機関紙誌・事業収入）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 事業の種類 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 備考 | `remarks` |

### 様式 `4`: その4（借入金）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 借入先 | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 備考 | `remarks` |

### 様式 `5`: その5（交付金収入）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['address', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 交付金を供与した本部又は支部の名称 | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 主たる事務所の所在地 | `address` |
| C7 | 備考 | `remarks` |

### 様式 `6`: その6（その他の収入）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 摘要 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 備考 | `remarks` |

### 様式 `7`: その7（寄附の内訳）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['address', 'occupation', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 寄附者の氏名(又は名称) | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 住所(又は所在地) | `address` |
| C8 | 職業(又は代表者の氏名) | `occupation` |
| C9 | 備考 | `remarks` |

### 様式 `8`: その8（寄附のあっせん）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['remarks', 'address', 'occupation', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 寄附のあっせん者の氏名(又は名称) | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 提供年月日 | `date_str` |
| C6 | 集めた期間 | `remarks` |
| C7 | 住所(又は所在地) | `address` |
| C9 | 職業(又は代表者の氏名) | `occupation` |
| C10 | 備考 | `remarks` |

### 様式 `9`: その9（政党匿名寄附）

- **役割**: `detail` / **left 列**: `address` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 政党匿名寄附を受けた場所 | `address` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 備考 | `remarks` |

### 様式 `10`: その10（特定パーティー収入）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['address', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 特定パーティーの名称 | `item_name` |
| C2 | 対価に係る収入の金額 | `amount` |
| C3 | 対価の支払をした者の数 | `remarks` |
| C4 | 開催年月日 | `date_str` |
| C7 | 開催場所 | `address` |
| C8 | 備考 | `remarks` |

### 様式 `11`: その11（政治資金パーティー対価）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['address', 'occupation', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 対価の支払をした者の氏名(又は名称) | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 住所(又は所在地) | `address` |
| C8 | 職業(又は代表者の氏名) | `occupation` |
| C9 | 備考 | `remarks` |

### 様式 `12`: その12（パーティー対価あっせん）

- **役割**: `detail` / **left 列**: `payer_or_payee` / **after_date 列順**: `['remarks', 'address', 'occupation', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 対価の支払のあっせん者の氏名(又は名称) | `payer_or_payee` |
| C2 | 金額 | `amount` |
| C3 | 提供年月日 | `date_str` |
| C6 | 集めた期間 | `remarks` |
| C8 | 住所(又は所在地) | `address` |
| C9 | 職業(又は代表者の氏名) | `occupation` |
| C10 | 備考 | `remarks` |

### 様式 `13`: その13（支出の総括表）

- **役割**: `summary` / **left 列**: `item_name` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 項目 | `item_name` |
| C8 | 金額 | `amount` |
| C9 | 備考 | `remarks` |

### 様式 `14`: その14（経常経費の内訳）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['payer_or_payee', 'address', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 支出の目的 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 支出を受けた者の氏名(又は名称) | `payer_or_payee` |
| C8 | 支出を受けた者の住所(又は所在地) | `address` |
| C9 | 備考 | `remarks` |

### 様式 `15`: その15（政治活動費の内訳）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['payer_or_payee', 'address', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 支出の目的 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 支出を受けた者の氏名(又は名称) | `payer_or_payee` |
| C8 | 支出を受けた者の住所(又は所在地) | `address` |
| C10 | 備考 | `remarks` |

### 様式 `16`: その16（交付金支出の内訳）

- **役割**: `detail` / **left 列**: `item_name` / **after_date 列順**: `['payer_or_payee', 'address', 'remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 支出項目 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 交付金の供与を受けた本部又は支部の名称 | `payer_or_payee` |
| C8 | 主たる事務所の所在地 | `address` |
| C9 | 備考 | `remarks` |

### 様式 `18`: その18（資産等の項目別内訳）

- **役割**: `asset` / **left 列**: `item_name` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 摘要 | `item_name` |
| C2 | 金額 | `amount` |
| C3 | 年月日 | `date_str` |
| C6 | 備考 | `remarks` |

### 様式 `1015`: 15号様式（領収書等を徴し難かった支出の明細書）

- **役割**: `no_receipt` / **left 列**: `item_name` / **after_date 列順**: `['remarks']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C1 | 項目 | `item_name` |
| C2 | 摘要 | `item_name` |
| C3 | 金額 | `amount` |
| C12 | 年月日 | `date_str` |
| C15 | 領収書等を徴し難かった事情 | `remarks` |

### 様式 `1016`: 16号様式（振込明細書に係る支出目的書）

- **役割**: `purpose_doc` / **left 列**: `item_name` / **after_date 列順**: `['item_name']`

| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |
|:---:|:---|:---|
| C2 | 項目 | `item_name` |
| C4 | 摘要 | `item_name` |
