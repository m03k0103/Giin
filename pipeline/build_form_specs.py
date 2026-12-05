# -*- coding: utf-8 -*-
"""Generate pipeline/form_specs.json and docs/template_table_definitions.md from Template/*.xlsx."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

import openpyxl

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOUMU_XLSX = ROOT_DIR / "Template" / "総務省.xlsx"
DEFAULT_PREF_XLSX = ROOT_DIR / "Template" / "都道府県.xlsx"
DEFAULT_JSON_OUT = ROOT_DIR / "pipeline" / "form_specs.json"
DEFAULT_MD_OUT = ROOT_DIR / "docs" / "template_table_definitions.md"

_CANON_ROLES: Dict[int, Tuple[str, str]] = {
    1: ("その1（表紙）", "cover"),
    2: ("その2（収支の総括表）", "summary"),
    3: ("その3（機関紙誌・事業収入）", "detail"),
    4: ("その4（借入金）", "detail"),
    5: ("その5（交付金収入）", "detail"),
    6: ("その6（その他の収入）", "detail"),
    7: ("その7（寄附の内訳）", "detail"),
    8: ("その8（寄附のあっせん）", "detail"),
    9: ("その9（政党匿名寄附）", "detail"),
    10: ("その10（特定パーティー収入）", "detail"),
    11: ("その11（政治資金パーティー対価）", "detail"),
    12: ("その12（パーティー対価あっせん）", "detail"),
    13: ("その13（支出の総括表）", "summary"),
    14: ("その14（経常経費の内訳）", "detail"),
    15: ("その15（政治活動費の内訳）", "detail"),
    16: ("その16（交付金支出の内訳）", "detail"),
    17: ("その17（資産等の総括表）", "asset"),
    18: ("その18（資産等の項目別内訳）", "asset"),
    19: ("その19（不動産の利用の現況）", "asset"),
    20: ("その20（宣誓書・添付書類）", "oath"),
    1015: ("15号様式（領収書等を徴し難かった支出の明細書）", "no_receipt"),
    1016: ("16号様式（振込明細書に係る支出目的書）", "purpose_doc"),
}

_HEADER_KEYWORDS = (
    "金額",
    "年月日",
    "氏名",
    "名称",
    "目的",
    "住所",
    "所在地",
    "職業",
    "備考",
    "事情",
    "項目",
    "摘要",
    "場所",
    "期間",
    "借入先",
    "事業の種類",
)


def _norm_compact(text: Any) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text)))


def _norm_clean(text: Any) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(text))).strip()


def sheet_name_to_form_no(sheet_name: str) -> Optional[int]:
    """Map an Excel sheet name in Template/*.xlsx to its canonical numeric form_no."""
    compact = _norm_compact(sheet_name)
    if "15号様式" in compact:
        return 1015
    if "16号様式" in compact:
        return 1016
    m = re.match(r"その(\d{1,2})", compact)
    if m:
        num = int(m.group(1))
        if 1 <= num <= 20:
            return num
    return None


def map_header_to_field(header_compact: str) -> str:
    """Map an Excel column header string to a canonical pipeline extraction field."""
    h = header_compact
    if h in ("年", "月", "日") or "年月日" in h:
        return "date_str"
    if "金額" in h:
        return "amount"
    if "職業" in h:
        return "occupation"
    if "氏名" in h or "借入先" in h or ("本部又は支部" in h and "名称" in h) or "供与を受けた" in h:
        return "payer_or_payee"
    if "場所" in h or "住所" in h or "所在地" in h:
        return "address"
    if "備考" in h or "事情" in h or "支払をした者の数" in h or "集めた期間" in h:
        return "remarks"
    if any(k in h for k in ("支出の目的", "事業の種類", "支出項目", "特定パーティーの名称", "摘要", "項目")):
        return "item_name"
    return "remarks"


def _detect_summary_layout(ws: Any) -> str:
    """Detect whether a summary sheet places income and expense side-by-side (dual_column)."""
    for row in ws.iter_rows(max_row=20, values_only=True):
        cells = [_norm_compact(v) for v in row]
        has_inc = any("収入総額" in c or "前年からの繰越額" in c for c in cells)
        has_exp = any("支出総額" in c or "経常経費" in c for c in cells)
        if has_inc and has_exp:
            return "dual_column"
    return "single_column"


def _extract_columns_from_sheet(ws: Any, form_no: int) -> List[Dict[str, Any]]:
    """Extract ordered table column definitions from the top rows of a template sheet."""
    if form_no in (1, 17, 19, 20):
        return []
    if form_no in (2, 13):
        # Scan header row if present (e.g. その13 has 項目 | 金額 | 備考; その2都 has 区分 | 金額)
        for r_idx, row in enumerate(ws.iter_rows(max_row=8, values_only=True), 1):
            non_empty = [(c_idx, _norm_compact(v)) for c_idx, v in enumerate(row, 1) if _norm_compact(v)]
            if any(h in ("項目", "金額", "備考") for _, h in non_empty):
                return [
                    {"col_index": c_idx, "header": h, "field": map_header_to_field(h)}
                    for c_idx, h in non_empty
                ]
        return []

    rows_cache: List[Tuple[int, List[Tuple[int, str]]]] = []
    for r_idx, row in enumerate(ws.iter_rows(max_row=12, values_only=True), 1):
        vals = [(c_idx, _norm_compact(v)) for c_idx, v in enumerate(row, 1) if _norm_compact(v)]
        if vals:
            rows_cache.append((r_idx, vals))

    # Find best header row (excluding page title/note rows starting with '(3)' etc.)
    best_idx = -1
    best_score = 0
    for idx, (_r_idx, vals) in enumerate(rows_cache):
        joined = "".join(v for _, v in vals)
        if re.match(r"^\(\d+\)", joined) or "いずれかに" in joined or "資金管理団体" in joined:
            continue
        score = sum(1 for _, v in vals if any(kw in v for kw in _HEADER_KEYWORDS))
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx < 0:
        return []

    raw_cols = list(rows_cache[best_idx][1])

    # Handle 15号様式 & 16号様式 split sub-header row (R05: 支出の目的... / R06: 項目 | 摘要)
    if form_no in (1015, 1016) and best_idx + 1 < len(rows_cache):
        next_vals = rows_cache[best_idx + 1][1]
        next_joined = "".join(v for _, v in next_vals)
        if "項目" in next_joined and "摘要" in next_joined:
            if form_no == 1016:
                raw_cols = next_vals
            else:
                # Replace outer '支出の目的' at C1 with sub-columns '項目' and '摘要', keeping remaining cols
                tail = [(c, v) for c, v in raw_cols if "支出の目的" not in v]
                raw_cols = next_vals + tail

    # Collapse consecutive split 年 | 月 | 日 columns (seen in その16) into a single 年月日 column
    merged_cols: List[Dict[str, Any]] = []
    i = 0
    while i < len(raw_cols):
        c_idx, hdr = raw_cols[i]
        if (
            hdr == "年"
            and i + 2 < len(raw_cols)
            and raw_cols[i + 1][1] == "月"
            and raw_cols[i + 2][1] == "日"
        ):
            merged_cols.append({"col_index": c_idx, "header": "年月日", "field": "date_str"})
            i += 3
            continue
        merged_cols.append({"col_index": c_idx, "header": hdr, "field": map_header_to_field(hdr)})
        i += 1

    return merged_cols


def _derive_left_and_after_date(form_no: int, columns: List[Dict[str, Any]]) -> Tuple[str, List[str]]:
    """Derive `left` field and ordered `after_date` field list from parsed template columns."""
    if not columns:
        if form_no == 1016:
            return "item_name", ["remarks"]
        return "item_name", ["remarks"]

    left_field = columns[0]["field"]
    if left_field in ("amount", "date_str"):
        left_field = "item_name"

    date_pos: Optional[int] = None
    amt_pos: Optional[int] = None
    for idx, col in enumerate(columns):
        if col["field"] == "date_str" and date_pos is None:
            date_pos = idx
        if col["field"] == "amount" and amt_pos is None:
            amt_pos = idx

    if date_pos is not None:
        after_cols = columns[date_pos + 1 :]
    elif amt_pos is not None:
        after_cols = columns[amt_pos + 1 :]
    else:
        after_cols = columns[1:]

    after_fields = [c["field"] for c in after_cols] or ["remarks"]
    return left_field, after_fields


def build_specs_from_templates(
    soumu_xlsx: Path = DEFAULT_SOUMU_XLSX,
    pref_xlsx: Path = DEFAULT_PREF_XLSX,
) -> Dict[str, Any]:
    """Read 総務省.xlsx and 都道府県.xlsx and build structured form specifications."""
    sources = [("soumu", soumu_xlsx), ("pref", pref_xlsx)]
    forms_acc: Dict[int, Dict[str, Any]] = {}

    for auth_key, path in sources:
        if not path.exists():
            raise FileNotFoundError(f"Template workbook not found: {path}")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet_name in wb.sheetnames:
                form_no = sheet_name_to_form_no(sheet_name)
                if form_no is None:
                    continue
                ws = wb[sheet_name]
                title, role = _CANON_ROLES[form_no]
                entry = forms_acc.setdefault(
                    form_no,
                    {
                        "form_no": form_no,
                        "title": title,
                        "role": role,
                        "authorities": [],
                        "sheet_names": {},
                        "summary_layout": {},
                        "columns": [],
                        "left": "item_name",
                        "after_date": ["remarks"],
                    },
                )
                if auth_key not in entry["authorities"]:
                    entry["authorities"].append(auth_key)
                entry["sheet_names"][auth_key] = sheet_name

                if role == "summary":
                    entry["summary_layout"][auth_key] = _detect_summary_layout(ws)

                cols = _extract_columns_from_sheet(ws, form_no)
                if cols and (not entry["columns"] or len(cols) > len(entry["columns"])):
                    entry["columns"] = cols
        finally:
            wb.close()

    for form_no, entry in forms_acc.items():
        left_field, after_fields = _derive_left_and_after_date(form_no, entry["columns"])
        entry["left"] = left_field
        entry["after_date"] = after_fields

    ordered = {str(k): forms_acc[k] for k in sorted(forms_acc.keys())}
    return {
        "sources": {
            "soumu": str(soumu_xlsx.relative_to(ROOT_DIR)).replace("\\", "/"),
            "pref": str(pref_xlsx.relative_to(ROOT_DIR)).replace("\\", "/"),
        },
        "forms": ordered,
    }


def render_table_definitions_md(spec_bundle: Dict[str, Any]) -> str:
    """Render Markdown table definitions document (テーブル定義書) from extracted specs."""
    forms: Dict[str, Dict[str, Any]] = spec_bundle["forms"]
    lines: List[str] = [
        "# 政治資金収支報告書 様式・テーブル定義書",
        "",
        f"> 自動生成元: `{spec_bundle['sources']['soumu']}` / `{spec_bundle['sources']['pref']}`  ",
        "> 再生成コマンド: `python -m pipeline.build_form_specs`  ",
        "> ランタイム定義: [`pipeline/form_specs.json`](file:///d:/dev/Giin/pipeline/form_specs.json) / パーサー実装: [`pipeline/forms.py`](file:///d:/dev/Giin/pipeline/forms.py)",
        "",
        "---",
        "",
        "## 1. 様式一覧および総務省・都道府県差分マトリクス",
        "",
        "| 様式ID | 名称 | 種別 (`role`) | 総務省シート | 都道府県シート | レイアウト・パーサー仕様 |",
        "|:---:|:---|:---:|:---:|:---:|:---|",
    ]

    for k, entry in forms.items():
        soumu_s = entry["sheet_names"].get("soumu", "—（未存在）")
        pref_s = entry["sheet_names"].get("pref", "—（未存在）")
        notes: List[str] = []
        if entry["role"] == "summary":
            for auth, lay in entry.get("summary_layout", {}).items():
                lbl = "総務省" if auth == "soumu" else "都道府県"
                notes.append(f"{lbl}: `{lay}`")
        elif entry["columns"]:
            notes.append(f"left=`{entry['left']}`, after_date=`{entry['after_date']}`")
        else:
            notes.append("構造ラベル抽出（表紙・資産総括・宣誓書等）")
        lines.append(
            f"| `{k}` | {entry['title']} | `{entry['role']}` | {soumu_s} | {pref_s} | {', '.join(notes)} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 2. 総務省・都道府県 特殊様式の差分仕様",
            "",
            "| 対象様式 | 差分・構造仕様 | パイプライン処理ルール |",
            "|:---|:---|:---|",
            "| **`その２（全国）`（総務省）** | 縦 1 カラム構成（上段: 収支の総括表 / 中段以降: 収入項目別内訳） | `parse_son2_summary()` により行単位で収入・支出総括行および収入項目別行を抽出 |",
            "| **`その２都`（都道府県）** | **左右 2 カラム並列構成**（左側: Ⅰ収入総額・収入項目別内訳 / 右側: Ⅱ支出総額・経常経費・政治活動費） | `parse_son2_summary()` 内で右側の支出系マーカー（`Ⅱ`、`支出総額`、`経常経費`、`政治活動費` 等）を検出し、1 行を左右 2 領域に分割して両方独立抽出 |",
            "| **`その13`（総務省のみ）** | 総務省版では支出の総括表を独立シート `その13` として記載（都道府県版は `その２都` 右側へ統合） | `parse_son13_expense_summary()` により `section_type = \"その13（支出の総括表）\"` で経常経費・政治活動費・合計を構造化抽出 |",
            "| **`15号様式`** | 領収書等を徴し難かった支出の明細書（見出し 2 段: `項目` / `摘要` / `金額` / `年月日` / `領収書等を徴し難かった事情`） | `form_no = 1015` として `parse_style15_no_receipt()` へルーティングし、項目・摘要・金額・日付・事情（`remarks`）を抽出 |",
            "| **`16号様式`** | 振込明細書に係る支出目的書（金額列なし：`項目` / `摘要` のみで経常経費・政治活動費を列挙） | `form_no = 1016` として `parse_style16_purpose()` へルーティングし、`14`/`15` 誤判定を抑止した上で金額なし目的書レコードとして抽出 |",
            "",
            "---",
            "",
            "## 3. 各様式の列定義テーブル（Excel 原列名 → パイプライン抽出フィールド）",
            "",
        ]
    )

    for k, entry in forms.items():
        cols = entry.get("columns") or []
        if not cols:
            continue
        lines.append(f"### 様式 `{k}`: {entry['title']}")
        lines.append("")
        lines.append(f"- **役割**: `{entry['role']}` / **left 列**: `{entry['left']}` / **after_date 列順**: `{entry['after_date']}`")
        lines.append("")
        lines.append("| Excel 列番号 | テンプレート列名（正規化後） | パイプライン抽出フィールド |")
        lines.append("|:---:|:---|:---|")
        for col in cols:
            lines.append(f"| C{col['col_index']} | {col['header']} | `{col['field']}` |")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    for attempt in range(5):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate form_specs.json and template table definitions from Template/*.xlsx")
    parser.add_argument("--soumu", type=Path, default=DEFAULT_SOUMU_XLSX)
    parser.add_argument("--pref", type=Path, default=DEFAULT_PREF_XLSX)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    args = parser.parse_args()

    bundle = build_specs_from_templates(args.soumu, args.pref)
    _atomic_write_text(args.json_out, json.dumps(bundle, ensure_ascii=False, indent=2) + "\n")
    _atomic_write_text(args.md_out, render_table_definitions_md(bundle))
    print(f"Generated {args.json_out} and {args.md_out} ({len(bundle['forms'])} forms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
