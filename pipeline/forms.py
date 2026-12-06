# -*- coding: utf-8 -*-
"""Form-aware parsing and template definitions for political funds PDFs (総務省・都道府県)."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import unicodedata

import numpy as np

from .validator import extract_amount_candidates, normalize_text


_DEFAULT_FORM_SPECS: Dict[int, Dict[str, Any]] = {
    1: {"title": "その1（表紙）", "role": "cover"},
    2: {"title": "その2（収支の総括表）", "role": "summary"},
    3: {"title": "その3（機関紙誌・事業収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    4: {"title": "その4（借入金）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks"]},
    5: {"title": "その5（交付金収入）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "remarks"]},
    6: {"title": "その6（その他の収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    7: {"title": "その7（寄附の内訳）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    8: {"title": "その8（寄附のあっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation", "remarks"]},
    9: {"title": "その9（政党匿名寄附）", "role": "detail", "left": "address", "after_date": ["remarks"]},
    10: {"title": "その10（特定パーティー収入）", "role": "detail", "left": "item_name", "after_date": ["address", "remarks"]},
    11: {"title": "その11（政治資金パーティー対価）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    12: {"title": "その12（パーティー対価あっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation", "remarks"]},
    13: {"title": "その13（支出の総括表）", "role": "summary"},
    14: {"title": "その14（経常経費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    15: {"title": "その15（政治活動費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    16: {"title": "その16（交付金支出の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    17: {"title": "その17（資産等の総括表）", "role": "asset"},
    18: {"title": "その18（資産等の項目別内訳）", "role": "asset", "left": "item_name", "after_date": ["remarks"]},
    19: {"title": "その19（不動産の利用の現況）", "role": "asset"},
    20: {"title": "その20（宣誓書・添付書類）", "role": "oath"},
    1015: {"title": "15号様式（領収書等を徴し難かった支出の明細書）", "role": "no_receipt", "left": "item_name", "after_date": ["remarks"]},
    1016: {"title": "16号様式（振込明細書に係る支出目的書）", "role": "purpose_doc", "left": "item_name", "after_date": ["item_name"]},
}


def _load_form_specs() -> Dict[int, Dict[str, Any]]:
    specs: Dict[int, Dict[str, Any]] = {k: dict(v) for k, v in _DEFAULT_FORM_SPECS.items()}
    json_path = Path(__file__).resolve().with_name("form_specs.json")
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                bundle = json.load(f)
            for k_str, entry in (bundle.get("forms") or {}).items():
                k = int(k_str)
                merged = dict(specs.get(k, {}))
                merged.update(entry)
                specs[k] = merged
        except Exception:
            pass
    return specs


FORM_SPECS: Dict[int, Dict[str, Any]] = _load_form_specs()

_SONO_X_RE = re.compile(r"[\(（]?\s*そ\s*の\s*(\d{1,2})\s*[\)）]?")
_STYLE_NO_RE = re.compile(r"第?\s*(15|16)\s*号\s*様\s*式")
_DATE_CELL_RE = re.compile(
    r"(?:(?:令和|平成|昭和|[RHS])\s*\d{1,2}\s*[年./\-]\s*\d{1,2}\s*[月./\-]\s*\d{1,2}\s*日?|\d{1,2}/\d{1,2}/\d{1,2})"
)
_ADDRESS_HINT_RE = re.compile(r"(?:北海道|東京都|(?:京都|大阪)府|.{2,3}県|[市区町村].*\d)")
_SUMMARY_ROW_RE = re.compile(r"^(?:合計|小計|ページ計|計|この頁の小計)$")

_ORG_CATEGORY_CHOICES = (
    "国会議員関係政治団体",
    "資金管理団体",
    "政党の支部",
    "政党",
    "政治資金団体",
    "政治資金規正法第18条の2第1項",
    "その他の政治団体",
)

_SONO2_KEYWORDS = (
    "収入総額",
    "前年からの繰越額",
    "本年の収入額",
    "個人の負担する党費",
    "寄附",
    "機関紙誌の発行",
    "借入金",
    "本部又は支部から供与",
    "その他の収入",
    "支出総額",
    "翌年への繰越額",
)


def parse_sono_number_from_text(text: Optional[str]) -> Optional[int]:
    """Extract form number (1..20 or 1015/1016 for 15号/16号様式) from normalized text."""
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", text)
    sm = _STYLE_NO_RE.search(norm)
    if sm:
        return 1000 + int(sm.group(1))
    m = _SONO_X_RE.search(norm)
    if m:
        num = int(m.group(1))
        if 1 <= num <= 20:
            return num
    return None


def _match_form_by_title(text: str) -> Optional[int]:
    norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    if not norm:
        return None
    if any(ex in norm for ex in ("政治資金監査報告書", "政治資金監査意見書", "監査意見書", "(別紙)", "別紙1", "別紙2", "別紙3", "確認書")):
        if "別紙" in norm or "監査報告書" in norm or "監査意見書" in norm or ("確認書" in norm and "宣誓書" not in norm):
            return None
    if "第16号様式" in norm or "16号様式" in norm or "振込明細書に係る支出目的書" in norm:
        return 1016
    if "第15号様式" in norm or "15号様式" in norm or "領収書等を徴し難かった" in norm:
        return 1015
    if "収支報告書" in norm and ("政治団体の区分" in norm or "政治団体の名称" in norm):
        return 1
    if "収支の総括表" in norm or ("収入総額" in norm and "前年からの繰越額" in norm):
        return 2
    if "寄附の内訳" in norm and "あっせん" not in norm:
        return 7
    if "あっせんによるものの内訳" in norm and "寄附" in norm:
        return 8
    if "政党匿名寄附" in norm:
        return 9
    if "特定パーティー" in norm:
        return 10
    if "政治資金パーティーの対価" in norm:
        return 12 if "あっせん" in norm else 11
    if "支出項目別金額の内訳" in norm or "支出の総括表" in norm or ("経常経費" in norm and "政治活動費" in norm and "合計" in norm and "16号" not in norm):
        return 13
    if "経常経費" in norm and "内訳" in norm:
        return 14
    if "政治活動費の内訳" in norm:
        return 15
    if "交付金に係る支出の内訳" in norm:
        return 16
    if "資産等の総括表" in norm:
        return 17
    if "資産等の項目別内訳" in norm:
        return 18
    if "不動産の利用の現況" in norm:
        return 19
    if "宣誓書" in norm or "添付書類" in norm:
        return 20
    return None


def detect_form_number(
    page_no: int,
    img_bgr: Optional[np.ndarray],
    page_text: str,
    ocr_engine: Any = None,
) -> Tuple[Optional[int], Optional[str]]:
    """Detect the political funds form number (1..20) for a page.

    - Page 1: cover (その1) when cover markers or (その1) present.
    - Page 2: summary (その2) when summary markers or (その2) present.
    - Page >= 3: OCR/scan top-left ROI for '(そのX)' first, then fall back to form title keywords.
    """
    form_no = parse_sono_number_from_text(page_text)
    if form_no is None and page_text:
        form_no = _match_form_by_title(page_text)

    if form_no is None and img_bgr is not None and ocr_engine is not None:
        h, w = img_bgr.shape[:2]
        roi = img_bgr[0 : max(32, int(h * 0.14)), 0 : max(64, int(w * 0.36))]
        cell_fn = getattr(ocr_engine, "recognize_cell", ocr_engine.recognize_region)
        roi_txt, _ = cell_fn(roi)
        form_no = parse_sono_number_from_text(roi_txt)
        if form_no is None and roi_txt:
            form_no = _match_form_by_title(roi_txt)

        if form_no is None and page_no in (1, 2):
            # Inspect upper title strip for page 1 (表紙) or page 2 (収支の総括表)
            banner = img_bgr[0 : max(48, int(h * 0.22)), 0 : w]
            b_txt, _ = cell_fn(banner)
            form_no = parse_sono_number_from_text(b_txt) or _match_form_by_title(b_txt)
            if form_no is None and page_no == 1 and ("政治" in (b_txt or "") or "団体" in (b_txt or "")):
                form_no = 1
            elif form_no is None and page_no == 2 and ("収支" in (b_txt or "") or "収入" in (b_txt or "")):
                form_no = 2

    if form_no is not None and form_no in FORM_SPECS:
        return form_no, FORM_SPECS[form_no]["title"]
    return None, None


def join_split_amount_cells(cells: List[str], allow_zero: bool = False) -> Optional[int]:
    """Combine split digit boxes (e.g. ['- 1 0', '0 0 0'] -> 10000, ['千\\n1 0', '円\\n0 0 0'] -> 10000)."""
    joined_digits: List[str] = []
    seen_yen_box = False
    raw_cells_kept: List[str] = []
    for raw in cells:
        if seen_yen_box:
            break
        raw_str = unicodedata.normalize("NFKC", raw or "").strip()
        if "円" in raw_str:
            seen_yen_box = True
        cell_digits_parts: List[str] = []
        for line in raw_str.splitlines():
            norm = unicodedata.normalize("NFKC", line or "")
            if re.fullmatch(r"\s*\d+\.\d{2,}\s*", norm) or re.fullmatch(r"\s*\(\d{2,4}\)\s*", norm):
                continue
            # Only map box-line OCR I/l -> 1 when real digits exist on the same line
            cleaned = norm.replace("I", "1").replace("l", "1") if re.search(r"\d", norm) else norm
            cleaned = re.sub(r"[\s\.,\-ー―_¥￥円/|｜\[\]\(\)\{\}'’\"`]+", "", cleaned)
            if not cleaned:
                continue
            if cleaned.isdigit():
                cell_digits_parts.append(cleaned)
            else:
                digits_only = re.sub(r"[^\d]", "", cleaned)
                if digits_only and len(digits_only) >= len(cleaned) * 0.7:
                    cell_digits_parts.append(digits_only)
        if cell_digits_parts:
            joined_digits.append("".join(cell_digits_parts))
            raw_cells_kept.append(raw_str)

    if not joined_digits:
        return None
    # A cell containing a comma-grouped integer (e.g. '161,429') is already a complete amount, never a 3-digit split box
    if len(joined_digits) >= 2:
        for d, raw_c in zip(joined_digits, raw_cells_kept):
            if re.search(r"\d{1,3}(?:,\d{3})+", raw_c) and d.isdigit() and 0 < int(d) <= 999_999_999_999:
                return int(d)
    # Filter box-border artifacts in empty high-order boxes (e.g. '1 1 1' or >3-digit noise)
    if len(joined_digits) >= 2:
        cleaned_boxes: List[str] = []
        for idx, (d, raw_c) in enumerate(zip(joined_digits, raw_cells_kept)):
            if len(d) > 3:
                continue
            is_spaced_ones = bool(re.fullmatch(r"[\s\|Iｌ]*1(?:\s+1){1,2}[\s\|]*", raw_c.replace("\n", " ")))
            if is_spaced_ones and idx < len(joined_digits) - 1 and not cleaned_boxes:
                continue
            if (
                d in {"11", "111"}
                and idx < len(joined_digits) - 1
                and len(joined_digits[idx + 1]) < 3
                and not cleaned_boxes
            ):
                continue
            cleaned_boxes.append(d)
        joined_digits = cleaned_boxes
    if not joined_digits:
        return None
    raw_joined = "".join(joined_digits)
    full_num = raw_joined.lstrip("0")
    if not full_num:
        # Only a single '0' is a valid zero amount; '00'/'000'/multi-box zeros are suspicious and rejected
        return 0 if (allow_zero and raw_joined == "0") else None
    if len(full_num) > 12:
        return None
    val = int(full_num)
    if 0 < val <= 999_999_999_999:
        return val
    return None


def is_suspicious_multi_zero_cells(cells: Sequence[str]) -> bool:
    """Return True if split/single amount cells contain 2+ zeros with no non-zero digit ('00', '000', '00|00|0')."""
    digit_chunks: List[str] = []
    seen_yen = False
    for raw in cells:
        if seen_yen:
            break
        raw_str = unicodedata.normalize("NFKC", raw or "").strip()
        if "円" in raw_str:
            seen_yen = True
        for line in raw_str.splitlines():
            norm = unicodedata.normalize("NFKC", line or "")
            cleaned = re.sub(r"[\s\.,\-ー―_¥￥円/|｜\[\]\(\)\{\}'’\"`]+", "", norm)
            if cleaned.isdigit():
                digit_chunks.append(cleaned)
    joined = "".join(digit_chunks)
    return len(joined) >= 2 and set(joined) == {"0"}


def parse_son1_cover(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> List[Dict[str, Any]]:
    """Extract organization name and category marks from page 1 (その1 表紙)."""
    all_lines: List[Tuple[str, float]] = []
    for row in recognized_grid:
        non_empty = [(normalize_text(t), c) for t, c in row if normalize_text(t)]
        if non_empty:
            joined = " | ".join(t for t, _ in non_empty if t)
            conf = float(min(c for _, c in non_empty))
            all_lines.append((joined, conf))

    if not all_lines and fallback_text:
        for ln in fallback_text.splitlines():
            nt = normalize_text(ln)
            if nt:
                all_lines.append((nt, 1.0))

    org_name: Optional[str] = None
    org_name_conf = 1.0
    categories: List[str] = []
    cat_conf = 1.0

    for idx, (line, conf) in enumerate(all_lines):
        if "政治団体の名称" in line and org_name is None:
            after = line.split("政治団体の名称", 1)[1].lstrip(" |:：")
            if after and len(after) >= 2 and "ふりがな" not in after:
                org_name = after
                org_name_conf = conf
            elif idx + 1 < len(all_lines):
                cand = all_lines[idx + 1][0]
                if "区分" not in cand and "所在地" not in cand:
                    org_name = cand
                    org_name_conf = all_lines[idx + 1][1]

        for cat in _ORG_CATEGORY_CHOICES:
            if (f"■{cat}" in line or f"■ {cat}" in line or f"☑{cat}" in line or f"●{cat}" in line) and cat not in categories:
                categories.append(cat)
                cat_conf = min(cat_conf, conf)

    out: List[Dict[str, Any]] = []
    section = FORM_SPECS[1]["title"]
    if org_name:
        out.append(
            {
                "section_type": section,
                "item_name": "政治団体の名称",
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": org_name,
                "address": None,
                "occupation": None,
                "remarks": None,
                "raw_text": f"政治団体の名称 | {org_name}",
                "confidence": org_name_conf,
            }
        )
    if categories:
        cat_str = "・".join(categories)
        out.append(
            {
                "section_type": section,
                "item_name": "政治団体の区分",
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": cat_str,
                "raw_text": f"政治団体の区分 | {cat_str}",
                "confidence": cat_conf,
            }
        )

    # Fallback: preserve informative lines if structured labels weren't matched
    if not out:
        for line, conf in all_lines[:20]:
            out.append(
                {
                    "section_type": section,
                    "item_name": line[:80],
                    "amount_candidates": [],
                    "date_str": None,
                    "payer_or_payee": None,
                    "address": None,
                    "occupation": None,
                    "remarks": None,
                    "raw_text": line,
                    "confidence": conf,
                }
            )
    return out


_SON13_KEYWORDS = (
    "経常経費",
    "人件費",
    "光熱水費",
    "備品・消耗品費",
    "備品消耗品費",
    "事務所費",
    "政治活動費",
    "組織活動費",
    "選挙関係費",
    "機関紙誌",
    "宣伝事業費",
    "パーティー開催事業費",
    "その他の事業費",
    "調査研究費",
    "寄附・交付金",
    "寄附交付金",
    "その他の経費",
    "支出総額",
    "翌年への繰越額",
)

_SON2_DUAL_RIGHT_MARKERS = (
    "II",
    "Ⅱ",
    "支出総額",
    "経常経費",
    "人件費",
    "光熱水費",
    "備品",
    "事務所費",
    "政治活動費",
    "組織活動費",
    "選挙関係費",
    "機関紙誌の発行事業費",
    "宣伝事業費",
    "政治資金パーティー開催事業費",
    "その他の事業費",
    "調査研究費",
    "寄附・交付金",
    "その他の経費",
    "翌年への繰越額",
)


def _extract_summary_half_row(
    cells: List[Tuple[str, float]],
    section: str,
    keywords: Tuple[str, ...],
) -> Optional[Dict[str, Any]]:
    texts = [normalize_text(c[0]) or "" for c in cells]
    non_empty = [t for t in texts if t]
    if not non_empty:
        return None
    conf = float(min(c[1] for c in cells if normalize_text(c[0])))

    # Pick first descriptive label (skipping bare section numbers like '1', '2', 'I', 'II', '(1)', 'ア')
    label_idx = 0
    label = non_empty[0]
    for i, t in enumerate(texts):
        if not t:
            continue
        compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", t))
        if re.fullmatch(r"(?:I{1,2}|[ⅠⅡ]|[1-6]|[ア-オ]|\(\d+\))", compact):
            continue
        label = t
        label_idx = i
        break

    amt: Optional[int] = None
    if label_idx + 1 < len(texts):
        amt = join_split_amount_cells(texts[label_idx + 1 :], allow_zero=True)
    if amt is None:
        for t in reversed(non_empty):
            cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
            if cands:
                amt = cands[-1]
                break

    compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", label))
    is_summary_key = any(kw in compact_lbl for kw in keywords)
    if not is_summary_key and amt is None:
        return None

    return {
        "section_type": section,
        "item_name": label,
        "amount_candidates": [amt] if amt is not None else [],
        "date_str": None,
        "payer_or_payee": None,
        "address": None,
        "occupation": None,
        "remarks": None,
        "raw_text": " | ".join(non_empty),
        "confidence": conf,
    }


def _find_dual_column_split(row: List[Tuple[str, float]]) -> Optional[int]:
    """Detect right-side expense start column index in a dual-column その2都 row."""
    seen_left_text = False
    for idx, (raw_txt, _conf) in enumerate(row):
        nt = normalize_text(raw_txt) or ""
        if not nt:
            continue
        compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", nt))
        if idx >= 2 and seen_left_text:
            if compact in ("II", "Ⅱ") or any(kw in compact for kw in _SON2_DUAL_RIGHT_MARKERS):
                # Include immediately preceding bare right-side section marker (e.g. '1', '2', '(1)')
                for p in range(idx - 1, max(1, idx - 3), -1):
                    pnt = normalize_text(row[p][0]) or ""
                    if not pnt:
                        continue
                    pc = re.sub(r"\s+", "", unicodedata.normalize("NFKC", pnt))
                    if re.fullmatch(r"(?:I{1,2}|[ⅠⅡ]|[1-6]|[ア-オ]|\(\d+\))", pc):
                        return p
                    break
                return idx
        seen_left_text = True
    return None


def parse_son2_summary(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Extract summary income/expense totals from その2（全国） or dual-column その2都."""
    section = FORM_SPECS[2]["title"]
    rows: List[Dict[str, Any]] = []
    income_total: Optional[int] = None
    all_keywords = _SONO2_KEYWORDS + _SON13_KEYWORDS

    for row in recognized_grid:
        split_idx = _find_dual_column_split(row)
        halves = [row[:split_idx], row[split_idx:]] if split_idx is not None else [row]
        for half in halves:
            rec = _extract_summary_half_row(half, section, all_keywords)
            if rec is None:
                continue
            compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec["item_name"] or ""))
            if "収入総額" in compact_lbl and rec["amount_candidates"]:
                income_total = rec["amount_candidates"][0]
            rows.append(rec)
    return rows, income_total


def parse_son13_expense_summary(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Extract expense summary items and total from その13（支出の総括表）."""
    section = FORM_SPECS[13]["title"]
    rows: List[Dict[str, Any]] = []
    expense_total: Optional[int] = None
    keywords = _SON13_KEYWORDS + ("小計", "合計")

    for row in recognized_grid:
        rec = _extract_summary_half_row(row, section, keywords)
        if rec is None:
            continue
        compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec["item_name"] or ""))
        if ("合計" in compact_lbl or "支出総額" in compact_lbl) and rec["amount_candidates"]:
            expense_total = rec["amount_candidates"][0]
        rows.append(rec)
    return rows, expense_total


def parse_style15_no_receipt(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse 15号様式（領収書等を徴し難かった支出の明細書）."""
    section = FORM_SPECS[1015]["title"]
    out: List[Dict[str, Any]] = []

    for row in recognized_grid:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue
        joined_compact = "".join(non_empty).replace(" ", "")
        if any(
            h in joined_compact
            for h in ("支出の目的", "領収書等を徴し難かった事情", "政治団体の名称", "会計責任者の氏名", "(注")
        ):
            continue
        if joined_compact in ("項目摘要", "項目金額年月日"):
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        conf = float(min(confs)) if confs else 1.0

        date_col: Optional[int] = None
        for idx, t in enumerate(texts):
            if t and _DATE_CELL_RE.search(t):
                date_col = idx
                break

        left_parts: List[str] = []
        amt_cands: List[int] = []
        scan_end = date_col if date_col is not None else len(texts)
        for idx in range(scan_end):
            t = texts[idx]
            if not t:
                continue
            if _is_row_index_token(t) and idx == 0:
                continue
            cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
            if cands and not _JP_CHARS_RE.search(t):
                amt_cands = cands
            elif not left_parts or (len(left_parts) == 1 and not amt_cands and not re.fullmatch(r"[\d,\.]+", t)):
                left_parts.append(t)
            else:
                amt_join = join_split_amount_cells(texts[idx:scan_end])
                if amt_join is not None and not amt_cands:
                    amt_cands = [amt_join]
                    break

        if not amt_cands and date_col is not None:
            joined_amt = join_split_amount_cells(texts[1:date_col])
            if joined_amt is not None:
                amt_cands = [joined_amt]

        item_name = " / ".join(left_parts) if left_parts else None
        date_str = texts[date_col] if date_col is not None else None
        remarks = " ".join(t for t in texts[date_col + 1 :] if t) if date_col is not None else None

        if not item_name and not amt_cands and not date_str:
            continue
        out.append(
            {
                "section_type": section,
                "item_name": item_name,
                "amount_candidates": amt_cands,
                "date_str": date_str,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": remarks or None,
                "raw_text": " | ".join(non_empty),
                "confidence": conf,
            }
        )
    return out, None


def parse_style16_purpose(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse 16号様式（振込明細書に係る支出目的書：金額列なし）."""
    section = FORM_SPECS[1016]["title"]
    out: List[Dict[str, Any]] = []

    source_rows = recognized_grid
    if not source_rows and fallback_text:
        source_rows = [[(ln, 1.0)] for ln in fallback_text.splitlines() if ln.strip()]

    for row in source_rows:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue
        joined_compact = "".join(non_empty).replace(" ", "")
        if any(
            h in joined_compact
            for h in ("振込明細書に係る支出目的書", "第16号様式", "第１６号様式", "支出の目的", "政治団体の名称", "会計責任者の氏名", "(注")
        ):
            continue
        if joined_compact in ("項目摘要", "項目", "摘要"):
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        conf = float(min(confs)) if confs else 1.0
        item_name = non_empty[0]
        remarks = " / ".join(non_empty[1:]) if len(non_empty) > 1 else None
        out.append(
            {
                "section_type": section,
                "item_name": item_name,
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": remarks,
                "raw_text": " | ".join(non_empty),
                "confidence": conf,
            }
        )
    return out, None


def _is_row_index_token(tok: str) -> bool:
    s = unicodedata.normalize("NFKC", tok or "").strip()
    s_clean = re.sub(r"[.\*・,、。]+$", "", s)
    if s_clean.isdigit() and len(s_clean) <= 5:
        return True
    parts = [re.sub(r"[.\*・,、。]+$", "", p) for p in s.split()]
    return bool(parts) and all(p.isdigit() and len(p) <= 4 for p in parts)


_TAIL_PUNCT_RE = re.compile(r"[\s、,\.\-・〃]+$")
_NOISY_PAREN_NUM_RE = re.compile(r"^[\(（]\d{1,4}[\)）]$")
_ASCII_WORDS_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_JP_CHARS_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def _clean_field_tail(val: Optional[str]) -> Optional[str]:
    """Strip trailing OCR punctuation/ditto artifacts from extracted text fields."""
    if not val:
        return val
    s = _TAIL_PUNCT_RE.sub("", val.strip()).strip()
    return s or None


def _is_noisy_field_value(field: str, val: Optional[str]) -> bool:
    """Return True when an extracted field value is recognizable OCR noise rather than real data."""
    if not val:
        return True
    s = val.strip()
    if not s or s == "〃":
        return True
    if _NOISY_PAREN_NUM_RE.match(s):
        return True
    if s.count("(1)") >= 2 or s.count("（1）") >= 2:
        return True
    if re.search(r"\$\d*,{2,}", s) or re.search(r",{3,}", s) or re.search(r"(?:一一\s*){2,}", s):
        return True
    if not _JP_CHARS_RE.search(s) and len(_ASCII_WORDS_RE.findall(s)) >= 3:
        return True
    if field == "occupation" and (re.fullmatch(r"\d+", s) or (s.startswith(("(", "（")) and not s.endswith((")", "）")))):
        return True
    return False


def _same_entity_hint(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Heuristic similarity between two rows belonging to the same donor/payee subtotal group."""
    from difflib import SequenceMatcher

    addr_a = re.sub(r"\s+", "", _clean_field_tail(a.get("address")) or "")
    addr_b = re.sub(r"\s+", "", _clean_field_tail(b.get("address")) or "")
    if len(addr_a) >= 6 and len(addr_b) >= 6:
        if addr_a == addr_b or SequenceMatcher(None, addr_a, addr_b).ratio() >= 0.72:
            return True

    name_a = re.sub(r"\s+", "", _clean_field_tail(a.get("payer_or_payee")) or "")
    name_b = re.sub(r"\s+", "", _clean_field_tail(b.get("payer_or_payee")) or "")
    is_num_a = bool(name_a and re.fullmatch(r"[\d\.\*\-,、・]+", name_a))
    is_num_b = bool(name_b and re.fullmatch(r"[\d\.\*\-,、・]+", name_b))
    if name_a and name_b and not is_num_a and not is_num_b:
        if name_a == name_b:
            return True
        if SequenceMatcher(None, name_a, name_b).ratio() >= 0.65:
            return True
    return False


def _is_connected_entity_group(rows: List[Dict[str, Any]]) -> bool:
    """Return True if all rows form a single connected component under _same_entity_hint."""
    if len(rows) < 2:
        return True
    visited = {0}
    queue = [0]
    while queue:
        cur = queue.pop()
        for nxt in range(len(rows)):
            if nxt not in visited and _same_entity_hint(rows[cur], rows[nxt]):
                visited.add(nxt)
                queue.append(nxt)
    return len(visited) == len(rows)


def consolidate_subtotal_group(group_rows: List[Dict[str, Any]]) -> None:
    """Unify payer_or_payee, address, and occupation across a subtotal group by confidence-weighted voting."""
    if len(group_rows) < 2:
        return

    for field in ("payer_or_payee", "address", "occupation"):
        stats: Dict[str, Dict[str, Any]] = {}
        for row in group_rows:
            cleaned = _clean_field_tail(row.get(field))
            if _is_noisy_field_value(field, cleaned):
                continue
            assert cleaned is not None
            canon_key = re.sub(r"[\s　〃]+", "", cleaned)
            if not canon_key:
                continue
            if field == "payer_or_payee" and re.fullmatch(r"[\d\.\*\-,、・]+", canon_key):
                continue
            conf = float(row.get("confidence") or 0.0)
            entry = stats.setdefault(canon_key, {"count": 0, "sum_conf": 0.0, "best_val": cleaned, "best_score": (-1.0, -1)})
            entry["count"] += 1
            entry["sum_conf"] += conf
            variant_score = (conf, len(cleaned))
            if variant_score > entry["best_score"]:
                entry["best_score"] = variant_score
                entry["best_val"] = cleaned

        if not stats:
            continue

        winner = max(
            stats.values(),
            key=lambda e: (e["count"], round(e["sum_conf"], 4), len(e["best_val"])),
        )
        canonical_val = winner["best_val"]
        for row in group_rows:
            row[field] = canonical_val


def _first_row_amount(row: Dict[str, Any]) -> Optional[int]:
    if row.get("amount") is not None:
        return int(row["amount"])
    cands = row.get("amount_candidates") or []
    return int(cands[0]) if cands else None


def parse_form_detail_grid(
    form_no: int,
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse detail tables (その3〜19) using the form's template column layout."""
    spec = FORM_SPECS.get(form_no, {"title": f"その{form_no}", "role": "detail", "left": "item_name", "after_date": ["remarks"]})
    section = spec["title"]
    if spec.get("role") == "oath":
        return [], None
    if form_no == 13:
        return parse_son13_expense_summary(recognized_grid)
    if form_no == 1015:
        return parse_style15_no_receipt(recognized_grid)
    if form_no == 1016:
        return parse_style16_purpose(recognized_grid)

    left_field = spec.get("left", "item_name")
    after_fields: List[str] = list(spec.get("after_date", ["remarks"]))

    raw_rows: List[Dict[str, Any]] = []
    page_total: Optional[int] = None
    last_group_boundary = 0

    for row in recognized_grid:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue

        joined_compact = "".join(non_empty).replace(" ", "")
        # Skip pure unit-header lines ONLY if there is no date/donor/amount data on the same row
        has_date_or_digits = any(re.search(r"[RSH令和\d０-９]{2,}", t) for t in non_empty)
        if ("十億" in joined_compact or "千億" in joined_compact) and any(k in joined_compact for k in ("百万", "千", "円")) and not has_date_or_digits:
            continue
        if any(h in joined_compact for h in ("寄附者の氏名", "支出の目的", "寄附の内訳", "政治活動費の内訳")) and not has_date_or_digits:
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        row_conf = float(min(confs)) if confs else 1.0
        raw_joined = " | ".join(non_empty)

        # Detect date column index if present
        date_col: Optional[int] = None
        for idx, t in enumerate(texts):
            if t and _DATE_CELL_RE.search(t):
                date_col = idx
                break

        # Detect page total vs entity subtotal rows
        head_str = "".join(texts[:3]).replace(" ", "")
        is_page_total = (
            ("合計" in head_str)
            or ("ページ計" in head_str)
            or ("この頁" in head_str)
            or ("の頁" in head_str)
            or ("頁の小計" in head_str)
            or head_str in ("計",)
        )
        is_group_subtotal = ("小計" in head_str) and not is_page_total

        if is_page_total or is_group_subtotal:
            amt_cells = texts[1:] if date_col is None else texts[1:date_col]
            tot_val = join_split_amount_cells(amt_cells)
            if tot_val is None:
                for t in reversed(non_empty):
                    cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
                    if cands:
                        tot_val = cands[-1]
                        break

            if is_page_total:
                if tot_val is not None:
                    page_total = tot_val
            else:
                matched_group: Optional[List[Dict[str, Any]]] = None
                summed_from_zero = False
                if tot_val is not None and len(raw_rows) - last_group_boundary >= 2:
                    running_sum = 0
                    for start_idx in range(len(raw_rows) - 1, last_group_boundary - 1, -1):
                        row_amt = _first_row_amount(raw_rows[start_idx])
                        if row_amt is None:
                            break
                        running_sum += row_amt
                        if running_sum == tot_val:
                            if len(raw_rows) - start_idx >= 2:
                                candidate = raw_rows[start_idx:]
                                if _is_connected_entity_group(candidate):
                                    matched_group = candidate
                            if start_idx == 0:
                                summed_from_zero = True
                            break
                        if running_sum > tot_val:
                            break

                if matched_group is None and len(raw_rows) - last_group_boundary >= 2:
                    # Cross-page split subtotal fallback: collect trailing contiguous same-entity rows via BFS
                    sub_pool = raw_rows[last_group_boundary:]
                    n = len(sub_pool)
                    visited = {n - 1}
                    queue = [n - 1]
                    while queue:
                        cur = queue.pop()
                        for nxt in range(n):
                            if nxt not in visited and _same_entity_hint(sub_pool[cur], sub_pool[nxt]):
                                visited.add(nxt)
                                queue.append(nxt)
                    min_idx = min(visited)
                    if visited == set(range(min_idx, n)) and (n - min_idx) >= 2:
                        if tot_val is None or min_idx > 0 or last_group_boundary == 0:
                            if not summed_from_zero:
                                matched_group = sub_pool[min_idx:]

                if matched_group is not None:
                    consolidate_subtotal_group(matched_group)
                elif summed_from_zero and page_total is None and tot_val is not None:
                    # Sheet subtotal spanning different entities from row 0 acts as page_total
                    page_total = tot_val
                last_group_boundary = len(raw_rows)
            continue

        # Identify left label (skipping optional leading row number cell and numeric noise)
        start_c = 0
        if _is_row_index_token(texts[0]) and len(texts) > 1:
            start_c = 1
        left_val = None
        left_col = start_c
        max_left_col = date_col if date_col is not None else len(texts)
        for idx in range(start_c, max_left_col):
            cand = (texts[idx] or "").strip()
            if not cand:
                continue
            if left_field == "payer_or_payee" and _is_row_index_token(cand) and idx + 1 < max_left_col:
                continue
            if left_field == "payer_or_payee":
                cand = re.sub(r"^\d{1,4}[\.\*・\s]+(?=[^\d\s\.\*\-,、・])", "", unicodedata.normalize("NFKC", cand)).strip()
                if re.fullmatch(r"[\d\.\*\-,、・]+", cand.replace(" ", "")):
                    cand = ""
            if cand:
                left_val = cand
                left_col = idx
                break

        record: Dict[str, Any] = {
            "section_type": section,
            "item_name": None,
            "amount_candidates": [],
            "date_str": None,
            "payer_or_payee": None,
            "address": None,
            "occupation": None,
            "remarks": None,
            "raw_text": raw_joined,
            "confidence": row_conf,
        }
        if left_val:
            record[left_field] = _clean_field_tail(left_val) if left_field in ("payer_or_payee", "address", "occupation") else left_val

        if date_col is not None:
            record["date_str"] = texts[date_col]
            amt_slice = texts[left_col + 1 : date_col]
            joined_amt = join_split_amount_cells(amt_slice)
            if joined_amt is not None:
                record["amount_candidates"] = [joined_amt]
            else:
                for t in amt_slice:
                    cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
                    if cands:
                        record["amount_candidates"] = cands
                        break

            # Map columns after date positionally so empty occupation cells do not pull remarks left
            tail_raw = texts[date_col + 1 :]
            for f_idx, fname in enumerate(after_fields):
                if f_idx < len(tail_raw):
                    raw_val = tail_raw[f_idx]
                    if not raw_val:
                        continue
                    if fname in ("payer_or_payee", "address", "occupation"):
                        if raw_val.strip() == "〃" and raw_rows and raw_rows[-1].get(fname):
                            record[fname] = raw_rows[-1][fname]
                        else:
                            cleaned_val = _clean_field_tail(raw_val)
                            if fname == "occupation" and _is_noisy_field_value("occupation", cleaned_val):
                                cleaned_val = None
                            record[fname] = cleaned_val
                    else:
                        record[fname] = raw_val
        else:
            # No date column (e.g. その3/4/6/17/18): merge numeric cells after left_col
            amt_slice = texts[left_col + 1 :]
            joined_amt = join_split_amount_cells(amt_slice)
            if joined_amt is not None:
                record["amount_candidates"] = [joined_amt]
            for t in amt_slice:
                if _ADDRESS_HINT_RE.search(t) and record["address"] is None:
                    record["address"] = _clean_field_tail(t)

        # Carry forward standalone ditto left label when previous row had a value
        if left_val and left_val.strip() == "〃" and raw_rows and raw_rows[-1].get(left_field):
            record[left_field] = raw_rows[-1][left_field]

        # Non-detail trailing section lines (e.g. 'その他の寄附') mark a subtotal boundary
        is_boundary_marker = record["date_str"] is None and any(
            kw in str(record.get("payer_or_payee") or "") for kw in ("その他の寄附", "の他の寄附")
        )
        raw_rows.append(record)
        if is_boundary_marker:
            last_group_boundary = len(raw_rows)

    return raw_rows, page_total


# ---------------------------------------------------------------------------
# Structured parsers for Base DB fixed-schema forms (その1 / その2 / その13 / その17 / その20)
# ---------------------------------------------------------------------------

_CHECKED_GLYPHS = ("■", "☑", "✔", "✓", "●", "◆", "◉", "⬛")
_UNCHECKED_GLYPHS = ("□", "☐", "○", "◯")


def _clean_cover_value(raw: Optional[str]) -> Optional[str]:
    """Normalize cover field text and return None if empty or pure boilerplate."""
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", raw).strip()
    s = re.sub(r"[（(]\s*(?:姓|名|ふりがな|フリガナ)\s*[）)]", " ", s)
    s = re.sub(r"^(?:ふりがな|団体コード)\s*[:：]?\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" 　:：|｜[]【】")
    return s or None


def _extract_value_after_label(lines: List[str], label_patterns: Tuple[str, ...], stop_patterns: Tuple[str, ...] = ()) -> Optional[str]:
    """Find label in sequential lines and return inline value or subsequent value line(s)."""
    for i, raw_line in enumerate(lines):
        norm = unicodedata.normalize("NFKC", raw_line or "").strip()
        compact = re.sub(r"\s+", "", norm)
        matched_pat = None
        for pat in label_patterns:
            if re.search(pat, compact):
                matched_pat = pat
                break
        if not matched_pat:
            continue
        # Try inline text after label (allow loose spaces inside label)
        inline = ""
        if not any(ch in matched_pat for ch in r".*+?[](){}|\^$"):
            cand_inline = re.sub(r"^.*?" + r"\s*".join(list(matched_pat)), "", norm).strip(" 　:：")
            if cand_inline != norm.strip(" 　:："):
                inline = cand_inline
        # Inline fallback for OCR-garbled labels
        if not inline:
            for alt_kw in (
                r"団\s*体\s*の\s*名\s*称",
                r"事\s*務\s*所\s*の\s*所\s*在\s*地",
                r"代\s*表\s*者[^\s\d()（）]{0,2}\s*の\s*氏\s*名",
                r"責\s*任\s*者\s*の\s*氏\s*名",
                r"担\s*当\s*者\s*の\s*氏\s*名",
            ):
                m_tail = re.search(alt_kw, norm)
                if m_tail:
                    cand_in = norm[m_tail.end() :].strip(" 　:：")
                    if cand_in:
                        inline = cand_in
                        break
        if not inline:
            m_tail = re.search(matched_pat, norm)
            if m_tail:
                cand_in = norm[m_tail.end() :].strip(" 　:：")
                if cand_in:
                    inline = cand_in
        if not inline:
            for kw in ("政治団体の名称", "団体の名称", "主たる事務所の所在地", "代表者の氏名", "会計責任者の氏名", "責任者の氏名", "事務担当者の氏名", "電話番号", "電話", "指定年月日", "公職の種類", "公職の候補者の氏名", "団体コード"):
                pos = compact.find(kw)
                if pos >= 0 and len(compact) > pos + len(kw):
                    stripped = re.sub(r"^(?:.*?(?:" + kw + r"))[\s:：]*", "", norm.strip())
                    if stripped:
                        inline = stripped
                        break
        if inline and not any(re.search(sp, re.sub(r"\s+", "", inline)) for sp in stop_patterns):
            cleaned = _clean_cover_value(inline)
            if cleaned and not re.fullmatch(r"(?:[（(][^）)]{1,4}[）)]\s*)+", cleaned):
                return cleaned
        # Otherwise check next 1-3 lines until a stop label appears
        for j in range(i + 1, min(i + 4, len(lines))):
            nxt = unicodedata.normalize("NFKC", lines[j] or "").strip()
            nxt_compact = re.sub(r"\s+", "", nxt)
            if not nxt_compact:
                continue
            if any(re.search(sp, nxt_compact) for sp in stop_patterns):
                break
            if any(re.search(lp, nxt_compact) for lp in label_patterns):
                continue
            # Skip standalone name-placeholder lines like "(北) (名)" / "(姓) (名)"
            if re.fullmatch(r"(?:[（(][^）)]{1,4}[）)]\s*)+", nxt_compact):
                continue
            cleaned = _clean_cover_value(nxt)
            if cleaned:
                return cleaned
    return None


def _detect_checkbox_in_texts(
    texts: List[str],
    target_regex: str,
    exclude_regex: Optional[str] = None,
    checkbox_hints: Optional[Dict[str, int]] = None,
    hint_key: Optional[str] = None,
) -> Optional[int]:
    """Return 1 (checked), 0 (unchecked), or None (undetected) using pixel hints or mark-before-label."""
    if checkbox_hints and hint_key and checkbox_hints.get(hint_key) in (0, 1):
        return int(checkbox_hints[hint_key])

    pat = re.compile(target_regex)
    ex_pat = re.compile(exclude_regex) if exclude_regex else None
    found_state: Optional[int] = None
    for raw in texts:
        norm = unicodedata.normalize("NFKC", raw or "")
        compact = re.sub(r"\s+", "", norm)
        m = pat.search(compact)
        if not m:
            continue
        if ex_pat and ex_pat.search(compact):
            prefix = compact[max(0, m.start() - 10) : m.start()]
        else:
            prefix = compact[max(0, m.start() - 12) : m.start()]
        has_checked = any(g in prefix for g in _CHECKED_GLYPHS) or any(
            g in prefix for g in ("▽", "図")
        )
        has_unchecked = any(g in prefix for g in _UNCHECKED_GLYPHS)
        # OCR sometimes outputs '☑'/'■' on left as '区' on "区一の都道府県の区域内" or 'レ'
        if not has_checked and not has_unchecked and re.search(r"(?:^|[\s|｜])レ$", prefix):
            has_checked = True
        if has_checked and not has_unchecked:
            return 1
        if has_checked and has_unchecked:
            # Prefer the mark closest to the target label
            last_c = max((prefix.rfind(g) for g in _CHECKED_GLYPHS), default=-1)
            last_u = max((prefix.rfind(g) for g in _UNCHECKED_GLYPHS), default=-1)
            return 1 if last_c > last_u else 0
        if has_unchecked:
            found_state = 0
    return found_state


def parse_son1_cover_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
    left_lines: Optional[List[str]] = None,
    checkbox_hints: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Parse その1 (cover sheet) into structured form_01_cover columns with 0/1/NULL semantics."""
    flat_grid_texts: List[str] = []
    confs: List[float] = []
    for row in recognized_grid or []:
        row_parts: List[str] = []
        for txt, conf in row:
            nt = normalize_text(txt)
            if nt:
                flat_grid_texts.append(nt)
                row_parts.append(nt)
                confs.append(float(conf))
        if row_parts:
            flat_grid_texts.append(" ".join(row_parts))

    fb_lines = [unicodedata.normalize("NFKC", ln).strip() for ln in (fallback_text or "").splitlines() if ln and ln.strip()]
    # Prefer clean left-half OCR lines over horizontally interleaved fallback_text
    left_seq: List[str] = list(left_lines or []) if left_lines else fb_lines
    if not left_seq:
        left_seq = list(flat_grid_texts)
    seq_lines: List[str] = list(left_lines or []) + fb_lines
    if not seq_lines:
        seq_lines = list(flat_grid_texts)

    # Prefer well-segmented right-grid cells; fall back to fb_lines only if grid empty
    all_option_texts = flat_grid_texts + (fb_lines if not flat_grid_texts else [])

    stop_labels = (
        "政治団体の名称", r"政.{0,2}団体の名称", "主たる事務所", "たる事務所", "代表者の氏名", r"代表者.{0,2}の氏名", "会計責任者の氏名", r"会.?責任者の氏名",
        "事務担当者の氏名", r"事務担\s*当", "務担当者の氏名", "電話番号", "電話", "政治団体の区分", "活動区域", "資金管理団体", "国会議員関係",
        "令和", "総務大臣", "選挙管理委員会",
    )

    org_name_raw = _extract_value_after_label(left_seq, ("政治団体の名称", r"政.{0,2}団体の名称", "団体の名称"), stop_labels)
    org_name_kana = _extract_value_after_label(left_seq, ("ふりがな", "フリガナ"), ("政治団体の名称", r"政.{0,2}団体の名称", "主たる事務所", "たる事務所"))
    if not org_name_kana and left_seq:
        for idx, ln in enumerate(left_seq[:-1]):
            c_ln = re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", ln))
            if re.fullmatch(r"[ぁ-んー]{4,}", c_ln) and org_name_raw and idx + 1 < len(left_seq):
                org_name_kana = _clean_cover_value(ln)
                break
    # Remove any leaked kana prefix from org_name_raw if identical
    if org_name_raw and org_name_raw == org_name_kana:
        org_name_raw = None

    org_code = _extract_value_after_label(seq_lines, ("団体コード",), stop_labels)
    if org_code and not re.search(r"\d", org_code):
        org_code = None

    office_address_raw = _extract_value_after_label(
        left_seq,
        ("主たる事務所の所在地", "事務所の所在地"),
        ("代表者の氏名", r"代表者.{0,2}の氏名", "会計責任者の氏名", r"会.?責任者の氏名", "事務担当者の氏名", "務担当者の氏名", "政治団体の区分", "活動区域"),
    )
    if office_address_raw:
        office_address_raw = re.split(r"(?:電話番号|電話\s*0\d|TEL)", office_address_raw)[0].strip() or None
        if office_address_raw and re.fullmatch(r"[（(]?\s*(?:都道府県|市区町村).*?[）)]?", office_address_raw):
            office_address_raw = None

    representative_name_raw = _extract_value_after_label(
        left_seq,
        ("代表者の氏名", r"代表者.{0,2}の氏名", r"代.{0,2}表.{0,2}者.{0,2}の.{0,2}氏.{0,2}名"),
        ("会計責任者の氏名", r"会.?責任者の氏名", "事務担当者の氏名", "務担当者の氏名", "電話番号", "活動区域", "資金管理団体"),
    )
    treasurer_name_raw = _extract_value_after_label(
        left_seq,
        ("会計責任者の氏名", r"会.?責任者の氏名"),
        ("事務担当者の氏名", r"事務担\s*当", "務担当者の氏名", "電話番号", "電話", "資金管理団体", "国会議員関係"),
    )

    staff_name_raw = _extract_value_after_label(
        left_seq,
        ("事務担当者の氏名", r"事務担\s*当\s*者の氏名", "務担当者の氏名", "事務担当者"),
        ("資金管理団体", "国会議員関係", "活動区域"),
    )
    office_phone: Optional[str] = None
    for ln in left_seq:
        norm = unicodedata.normalize("NFKC", ln)
        m_tel = re.search(r"(?:電話(?:番号)?|電舌|TEL)?\s*(0\d{1,4}[-‐ー－]\d{1,4}[-‐ー－]\d{3,4}|0\d{9,10})", norm)
        if m_tel:
            office_phone = re.sub(r"[‐ー－]", "-", m_tel.group(1))
            break
    if staff_name_raw:
        staff_name_raw = re.sub(r"(?:電話(?:番号)?|TEL)?\s*0\d{1,4}[-‐ー－]?\d{1,4}[-‐ー－]?\d{3,4}", "", staff_name_raw).strip()
        staff_name_raw = re.sub(r"\s+", " ", staff_name_raw).strip(" 　:：") or None

    # Checkboxes: template wording (0 / 1 / None)
    is_cat_party = _detect_checkbox_in_texts(all_option_texts, r"政党$", r"政党の支部", checkbox_hints, "is_cat_party")
    is_cat_party_branch = _detect_checkbox_in_texts(all_option_texts, r"政党の支部", None, checkbox_hints, "is_cat_party_branch")
    is_cat_fund_org = _detect_checkbox_in_texts(all_option_texts, r"政治資金団体", None, checkbox_hints, "is_cat_fund_org")
    is_cat_law18_2 = _detect_checkbox_in_texts(all_option_texts, r"第18条の2第1項", None, checkbox_hints, "is_cat_law18_2")
    is_cat_other_branch = _detect_checkbox_in_texts(all_option_texts, r"その他の政治団体の支部", None, checkbox_hints, "is_cat_other_branch")
    is_cat_other = _detect_checkbox_in_texts(all_option_texts, r"その他の政治団体(?!の支部)", r"その他の政治団体の支部", checkbox_hints, "is_cat_other")

    cat_vals = [is_cat_party, is_cat_party_branch, is_cat_fund_org, is_cat_law18_2, is_cat_other, is_cat_other_branch]
    if any(v == 1 for v in cat_vals):
        # Any other detected option line present without checked mark defaults cleanly to 0 if unlabeled None vs explicit
        pass

    is_area_multi_pref = _detect_checkbox_in_texts(all_option_texts, r"2以上の都道府県の区域等", None, checkbox_hints, "is_area_multi_pref")
    is_area_single_pref = _detect_checkbox_in_texts(all_option_texts, r"(?:同一の|一の)?都道府県の区域内", r"2以上", checkbox_hints, "is_area_single_pref")
    if is_area_single_pref is None and any(re.search(r"[▽区図レ✓✔]\s*(?:同一の|一の)?都道府県の区域内", re.sub(r"\s+", "", t)) for t in all_option_texts):
        is_area_single_pref = 1
    if is_area_multi_pref == 1 and is_area_single_pref is None and any("都道府県の区域内" in re.sub(r"\s+", "", t) for t in all_option_texts):
        is_area_single_pref = 0
    if is_area_single_pref == 1 and is_area_multi_pref is None and any("2以上の都道府県" in re.sub(r"\s+", "", t) for t in all_option_texts):
        is_area_multi_pref = 0

    fund_yes = _detect_checkbox_in_texts(all_option_texts, r"(?<!の)有(?=$|[□■☑☐|｜])", None, checkbox_hints, "fund_yes")
    fund_no = _detect_checkbox_in_texts(all_option_texts, r"(?<!の)無(?=$|[□■☑☐|｜])", None, checkbox_hints, "fund_no")
    if checkbox_hints and checkbox_hints.get("is_fund_mgmt_org") in (0, 1):
        is_fund_mgmt_org: Optional[int] = int(checkbox_hints["is_fund_mgmt_org"])
    elif fund_yes == 1 and fund_no != 1:
        is_fund_mgmt_org = 1
    elif fund_no == 1 and fund_yes != 1:
        is_fund_mgmt_org = 0
    else:
        is_fund_mgmt_org = None

    is_diet_clause_1 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第1号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_1")
    is_diet_clause_2 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第2号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_2")
    is_diet_clause_3 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第3号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_3")
    is_diet_deemed = _detect_checkbox_in_texts(all_option_texts, r"みなし国会議員関係政治団体|第19条の7第2項", None, checkbox_hints, "is_diet_deemed")

    # Fallback: OCR often splits "■ 政治資金規正法第19条の7第1項" and "第1号に係る国会議員関係政治団体" across 2 lines
    joined_all = "\n".join(unicodedata.normalize("NFKC", t) for t in all_option_texts)
    # Check split R09 text where '■政治資金規正法第19条の7第1項' lost '第1号...' line
    if is_diet_clause_1 is None and any(
        re.search(r"[■☑✔✓]\s*(?:政治資金規正)?法第19条の7第1項$", re.sub(r"\s+", "", unicodedata.normalize("NFKC", t)))
        for t in all_option_texts
    ):
        is_diet_clause_1 = 1
    if is_diet_clause_1 is None and re.search(r"[■☑✔✓]\s*(?:政治資金規正)?法第19条の7第1項[\s\n]*第1号", joined_all):
        is_diet_clause_1 = 1
    if is_diet_clause_2 is None and re.search(r"[■☑✔✓]\s*(?:政治資金規正)?法第19条の7第1項[\s\n]*第2号", joined_all):
        is_diet_clause_2 = 1

    # Fund-mgmt & Diet candidate metadata
    fund_mgmt_office_type: Optional[str] = None
    fund_mgmt_designation_date: Optional[str] = None
    diet_candidates: List[Dict[str, Optional[str]]] = []

    desig_val = _extract_value_after_label(all_option_texts, ("指定年月日",), ("国会議員関係", "公職の種類"))
    if desig_val and re.search(r"[令和平成昭和\d]", desig_val):
        fund_mgmt_designation_date = desig_val

    # Scan candidate / office lines in right half / full text
    in_fund_sec = False
    in_diet_sec = False
    pending_cand_name: Optional[str] = None
    for t in all_option_texts:
        nt = unicodedata.normalize("NFKC", t).strip()
        comp = re.sub(r"\s+", "", nt)
        if "資金管理団体" in comp:
            in_fund_sec = True
            in_diet_sec = False
        elif "国会議員関係政治団体" in comp:
            in_diet_sec = True
            in_fund_sec = False
        if "公職の種類" in comp:
            val = _clean_cover_value(re.sub(r"^.*?公職の種類\s*", "", nt))
            if val and "候補者" not in val:
                if in_fund_sec and not in_diet_sec and fund_mgmt_office_type is None:
                    fund_mgmt_office_type = val
                elif in_diet_sec:
                    if pending_cand_name:
                        diet_candidates.append({"name": pending_cand_name, "office": val})
                        pending_cand_name = None
                    elif diet_candidates and not diet_candidates[-1].get("office"):
                        diet_candidates[-1]["office"] = val
        elif "公職の候補者の氏名" in comp or "候補者の氏名" in comp:
            val = _clean_cover_value(re.sub(r"^.*?(?:公職の)?候補者の氏名\s*", "", nt))
            if val and not re.search(r"公職の種類|国会議員|選挙区|比例", val):
                if in_diet_sec:
                    if not any(c.get("name") == val for c in diet_candidates):
                        diet_candidates.append({"name": val, "office": None})
                        pending_cand_name = val

    diet_candidates_json = json.dumps(diet_candidates, ensure_ascii=False) if diet_candidates else None
    postal_code: Optional[str] = None
    if office_address_raw:
        m_zip = re.search(r"〒?\s*(\d{3}-\d{4})", office_address_raw)
        if m_zip:
            postal_code = m_zip.group(1)

    fiscal_year_era: Optional[str] = None
    m_era = re.search(r"((?:令和|平成|昭和)\s*\d{1,2}\s*年)\s*分", joined_all)
    if m_era:
        fiscal_year_era = re.sub(r"\s+", "", m_era.group(1))

    return {
        "org_name_raw": org_name_raw,
        "org_name_furigana": org_name_kana,
        "postal_code": postal_code,
        "office_address_raw": office_address_raw,
        "representative_name_raw": representative_name_raw,
        "treasurer_name_raw": treasurer_name_raw,
        "fiscal_year_era": fiscal_year_era,
        "fiscal_year": None,
        "org_code": org_code,
        "carry_over_prev_cover": None,
        "clerk_name_raw": staff_name_raw,
        "phone_number_raw": office_phone,
        "is_cat_party": is_cat_party,
        "is_cat_party_branch": is_cat_party_branch,
        "is_cat_fund_org": is_cat_fund_org,
        "is_cat_law18_2": is_cat_law18_2,
        "is_cat_other": is_cat_other,
        "is_cat_other_branch": is_cat_other_branch,
        "is_area_multi_pref": is_area_multi_pref,
        "is_area_single_pref": is_area_single_pref,
        "is_fund_mgmt_org": is_fund_mgmt_org,
        "fund_mgmt_public_office": fund_mgmt_office_type,
        "fund_mgmt_office_status": None,
        "fund_mgmt_notifier_name": None,
        "fund_mgmt_period_start": fund_mgmt_designation_date,
        "fund_mgmt_period_end": None,
        "is_diet_clause_1": is_diet_clause_1,
        "is_diet_clause_2": is_diet_clause_2,
        "is_diet_clause_3": is_diet_clause_3,
        "is_diet_deemed": is_diet_deemed,
        "diet_candidate_name": diet_candidates[0].get("name") if diet_candidates else None,
        "diet_public_office": diet_candidates[0].get("office") if diet_candidates else None,
        "diet_office_status": None,
        "diet_candidates_json": diet_candidates_json,
        "diet_special_period_start": None,
        "diet_special_period_end": None,
        "admin_stamps_json": None,
        "confidence": float(min(confs)) if confs else None,
        "raw_text": "\n".join(seq_lines) if seq_lines else None,
    }


def parse_son2_summary_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Dict[str, Any]:
    """Parse その2 into structured form_02_summary columns, preserving detected 0 vs undetected NULL."""
    rows, _inc = parse_son2_summary(recognized_grid)
    out: Dict[str, Any] = {
        "total_income": None,
        "carry_over_prev": None,
        "income_current_year": None,
        "total_expense": None,
        "carry_over_next": None,
        "dues_amount": None,
        "dues_member_count": None,
        "donation_individual": None,
        "donation_specified": None,
        "donation_corp": None,
        "donation_political_org": None,
        "donation_subtotal": None,
        "donation_mediated": None,
        "donation_anonymous": None,
        "donation_total": None,
        "donation_remarks": None,
        "business_income_total": None,
        "specified_party_income": None,
        "party_over200k_income": None,
        "party_mediated_income": None,
        "loan_income_total": None,
        "grant_income_total": None,
        "other_income_total": None,
        "other_income_under100k": None,
        "other_income_over100k": None,
        "ordinary_expense_total": None,
        "exp_personnel": None,
        "exp_utility": None,
        "exp_supplies": None,
        "exp_office": None,
        "political_expense_total": None,
        "exp_org_activity": None,
        "exp_election": None,
        "exp_business_total": None,
        "exp_business_media": None,
        "exp_business_pr": None,
        "exp_business_party": None,
        "exp_business_other": None,
        "exp_research": None,
        "exp_grants": None,
        "exp_other": None,
        "expense_remarks": None,
        "confidence": None,
        "raw_text": None,
    }

    label_to_col = (
        ("収入総額", "total_income"),
        ("前年からの繰越額", "carry_over_prev"),
        ("本年の収入額", "income_current_year"),
        ("支出総額", "total_expense"),
        ("翌年への繰越額", "carry_over_next"),
        ("具年への繰越額", "carry_over_next"),
        ("個人の負担する党費又は会費", "dues_amount"),
        ("党費又は会費", "dues_amount"),
        ("うち特定寄附", "donation_specified"),
        ("うちあっせんに係るもの", "donation_mediated"),
        ("寄附のあっせんによるもの", "donation_mediated"),
        ("政党匿名寄附", "donation_anonymous"),
        ("政治団体からの寄附", "donation_political_org"),
        ("法人その他の団体からの寄附", "donation_corp"),
        ("個人からの寄附", "donation_individual"),
        ("個人が寄附", "donation_individual"),
        ("寄附の合計", "donation_total"),
        ("寄附合計", "donation_total"),
        ("合(ア", "donation_total"),
        ("合(アイ", "donation_total"),
        ("寄附小計", "donation_subtotal"),
        ("小計(ア)+(イ)+(ウ)", "donation_subtotal"),
        ("小計(イ)+(ウ)", "donation_subtotal"),
        ("特定パーティー", "specified_party_income"),
        ("機関紙誌の発行その他の事業による収入", "business_income_total"),
        ("借入金", "loan_income_total"),
        ("本部又は支部から供与された交付金に係る収入", "grant_income_total"),
        ("その他の収入", "other_income_total"),
        ("経常経費の合計", "ordinary_expense_total"),
        ("経常経費", "ordinary_expense_total"),
        ("人件費", "exp_personnel"),
        ("光熱水費", "exp_utility"),
        ("備品・消耗品費", "exp_supplies"),
        ("備品消耗品費", "exp_supplies"),
        ("事務所費", "exp_office"),
        ("政治活動費の合計", "political_expense_total"),
        ("政治活動費", "political_expense_total"),
        ("組織活動費", "exp_org_activity"),
        ("選挙関係費", "exp_election"),
        ("機関紙誌の発行その他の事業費", "exp_business_total"),
        ("機関紙誌の発行事業費", "exp_business_media"),
        ("宣伝事業費", "exp_business_pr"),
        ("政治資金パーティー開催事業費", "exp_business_party"),
        ("その他の事業費", "exp_business_other"),
        ("調査研究費", "exp_research"),
        ("寄附・交付金", "exp_grants"),
        ("その他の経費", "exp_other"),
    )

    def _row_zero_marker(raw_row: List[Tuple[str, float]]) -> bool:
        comps = [re.sub(r"[\s\.・¥￥円,]+", "", unicodedata.normalize("NFKC", txt or "")) for txt, _ in raw_row[1:]]
        digit_only = [c for c in comps if c.isdigit()]
        if digit_only:
            joined = "".join(digit_only)
            return joined == "0"
        return any(c in ("〇", "○") for c in comps)

    multi_zero_flags: List[str] = []
    confs: List[float] = []
    raw_lines: List[str] = []
    prev_carry_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        if rec.get("confidence") is not None:
            confs.append(float(rec["confidence"]))
        if rec.get("raw_text"):
            raw_lines.append(str(rec["raw_text"]))
        lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        cands = rec.get("amount_candidates") or []
        amt = int(cands[0]) if cands else None
        if amt is None and re.search(r"[|｜]\s*[〇○]\s*$", unicodedata.normalize("NFKC", rec.get("raw_text") or "")):
            amt = 0
        for kw, col in label_to_col:
            if kw in lbl:
                if col == "carry_over_prev":
                    prev_carry_idx = idx_r
                if out[col] is None and amt is not None:
                    out[col] = amt
                break
        if ("党費" in lbl or "会費" in lbl) and out["dues_member_count"] is None:
            raw_t = unicodedata.normalize("NFKC", rec.get("raw_text") or "")
            m_cnt = re.search(r"([0-9,]+)\s*人", raw_t)
            if m_cnt:
                out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))

    # Positional top-5 anchoring around (前年からの繰越額) when garbled OCR damaged '収入総額'/'支出総額'
    if prev_carry_idx is not None:
        if prev_carry_idx - 1 >= 0 and out["total_income"] is None:
            c0 = rows[prev_carry_idx - 1].get("amount_candidates") or []
            if c0:
                out["total_income"] = int(c0[0])
        if prev_carry_idx + 1 < len(rows) and out["income_current_year"] is None:
            c1 = rows[prev_carry_idx + 1].get("amount_candidates") or []
            if c1:
                out["income_current_year"] = int(c1[0])
        if prev_carry_idx + 2 < len(rows) and out["total_expense"] is None:
            c2 = rows[prev_carry_idx + 2].get("amount_candidates") or []
            if c2:
                out["total_expense"] = int(c2[0])
        if prev_carry_idx + 3 < len(rows) and out["carry_over_next"] is None:
            c3 = rows[prev_carry_idx + 3].get("amount_candidates") or []
            if c3:
                out["carry_over_next"] = int(c3[0])

    # Scan raw recognized_grid for 〇/single-0 cells, multi-zero anomalies, and 金額/員数 sub-rows
    in_dues_block = False
    for r_idx, grid_row in enumerate(recognized_grid or []):
        row_texts = [normalize_text(c[0]) or "" for c in grid_row]
        row_text = " ".join(t for t in row_texts if t)
        row_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", row_text))
        if not row_comp:
            continue
        if "寄附" in row_comp and "区分" in row_comp:
            in_dues_block = False
        if ("党費" in row_comp or "会費" in row_comp) and "員数" not in row_comp:
            in_dues_block = True
            if _row_zero_marker(grid_row) and out["dues_amount"] is None:
                out["dues_amount"] = 0
            elif out["dues_amount"] is None and is_suspicious_multi_zero_cells(row_texts[1:]):
                multi_zero_flags.append("SUSPICIOUS_MULTI_ZERO_AMOUNT:dues_amount")
            window_rows = recognized_grid[r_idx : min(len(recognized_grid), r_idx + 3)]
            window_txt = " ".join(normalize_text(c[0]) or "" for r in window_rows for c in r)
            if out["dues_member_count"] is None:
                m_cnt = re.search(r"([0-9,]+)\s*人", unicodedata.normalize("NFKC", window_txt))
                if m_cnt:
                    out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))
        elif in_dues_block:
            if row_comp.startswith("金額") and out["dues_amount"] is None:
                if _row_zero_marker(grid_row):
                    out["dues_amount"] = 0
                elif is_suspicious_multi_zero_cells(row_texts[1:]):
                    multi_zero_flags.append("SUSPICIOUS_MULTI_ZERO_AMOUNT:dues_amount")
                else:
                    amt_d = join_split_amount_cells(row_texts[1:], allow_zero=True)
                    if amt_d is not None:
                        out["dues_amount"] = amt_d
            elif "員数" in row_comp and out["dues_member_count"] is None:
                if _row_zero_marker(grid_row):
                    out["dues_member_count"] = 0
                else:
                    for ct in row_texts[1:]:
                        nc = re.sub(r"[\s\.・人()（）]+", "", unicodedata.normalize("NFKC", ct))
                        if nc.isdigit():
                            out["dues_member_count"] = int(nc)
                            break

        for kw, col in label_to_col:
            if kw in row_comp and out[col] is None:
                if _row_zero_marker(grid_row):
                    out[col] = 0
                elif is_suspicious_multi_zero_cells(row_texts[1:]):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                else:
                    amt_r = join_split_amount_cells(row_texts[1:], allow_zero=True)
                    if amt_r is not None:
                        out[col] = amt_r
                break

    # Safe fallback from fallback_text ONLY for explicit single-0 / 〇 or multi-digit formatted amounts
    fb_lines = [unicodedata.normalize("NFKC", ln).strip() for ln in (fallback_text or "").splitlines() if ln and ln.strip()]
    for ln in fb_lines:
        comp = re.sub(r"\s+", "", ln)
        if ("党費" in comp or "会費" in comp or "納入員数" in comp or "員数" in comp) and out["dues_member_count"] is None:
            m_cnt = re.search(r"([0-9,]+)\s*人", ln)
            if m_cnt:
                out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))
        for kw, col in label_to_col:
            if kw in comp and out[col] is None:
                m_kw = re.search(re.escape(kw), comp)
                tail = comp[m_kw.end() :] if m_kw else ""
                if re.match(r"^(?:[|｜:：()（）人]*0(?:[人円(]|$)(?!0)|〇|○)", tail):
                    out[col] = 0
                elif re.match(r"^[|｜:：]*0{2,}(?:[円|｜]|$)", tail):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                elif tail:
                    cands = extract_amount_candidates(tail, require_currency_or_hundreds=True)
                    if cands:
                        out[col] = int(cands[-1])
                break

    out["confidence"] = float(min(confs)) if confs else None
    out["raw_text"] = "\n".join(raw_lines) if raw_lines else (fallback_text.strip() or None)
    if multi_zero_flags:
        out["_multi_zero_flags"] = multi_zero_flags
    return out


_SON13_KEY_MAP: Tuple[Tuple[str, str], ...] = (
    ("経常経費", "ordinary_expense_total"),
    ("人件費", "exp_personnel"),
    ("光熱水費", "exp_utility"),
    ("水費", "exp_utility"),
    ("備品・消耗品費", "exp_supplies"),
    ("備品消耗品費", "exp_supplies"),
    ("(3)品費", "exp_supplies"),
    ("政治活動費", "political_expense_total"),
    ("事務所費", "exp_office"),
    ("組織活動費", "exp_org_activity"),
    ("選挙関係費", "exp_election"),
    ("機関紙誌の発行その他の事業費", "exp_business_total"),
    ("機関紙誌の発行事業費", "exp_business_media"),
    ("宣伝事業費", "exp_business_pr"),
    ("政治資金パーティー開催事業費", "exp_business_party"),
    ("その他の事業費", "exp_business_other"),
    ("調査研究費", "exp_research"),
    ("寄附・交付金", "exp_grants"),
    ("(5)金", "exp_grants"),
    ("その他の経費", "exp_other"),
    ("合計", "expense_grand_total"),
    ("支出総額", "expense_grand_total"),
)


def parse_son13_expense_summary_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Dict[str, Any]:
    """Parse その13 into a single form_13_expense_summary dict preserving 0 vs NULL."""
    rows, _tot = parse_son13_expense_summary(recognized_grid)
    out: Dict[str, Any] = {col: None for _kw, col in _SON13_KEY_MAP}
    out["remarks_json"] = "{}"
    out["confidence"] = None
    out["raw_text"] = None

    confs: List[float] = []
    raw_lines: List[str] = []
    util_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        if rec.get("confidence") is not None:
            confs.append(float(rec["confidence"]))
        if rec.get("raw_text"):
            raw_lines.append(str(rec["raw_text"]))
        lbl_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        cands = rec.get("amount_candidates") or []
        amt = int(cands[0]) if cands else None
        if amt is None and re.search(r"[|｜]\s*[〇○]\s*$", unicodedata.normalize("NFKC", rec.get("raw_text") or "")):
            amt = 0
        for pat, col in _SON13_KEY_MAP:
            if pat in lbl_comp:
                if col == "exp_utility":
                    util_idx = idx_r
                if out[col] is None and amt is not None:
                    out[col] = amt
                break

    # Positional fallback for (1) 人件費 right before (2) 光熱水費
    if util_idx is not None and util_idx - 1 >= 0 and out["exp_personnel"] is None:
        c_pers = rows[util_idx - 1].get("amount_candidates") or []
        if c_pers:
            out["exp_personnel"] = int(c_pers[0])

    # Positional fallback for 経常経費小計 (before political section) and 政治活動費小計 (after political section)
    pol_start_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        lbl_r = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        if any(k in lbl_r for k in ("政治活動費", "組織活動費", "選挙関係費", "調査研究費", "その他の経費")):
            pol_start_idx = idx_r
            break

    ord_start = util_idx + 1 if util_idx is not None else 0
    ord_end = pol_start_idx if pol_start_idx is not None and pol_start_idx > ord_start else len(rows)
    for j in range(ord_start, ord_end):
        lbl_j = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rows[j].get("item_name") or ""))
        if "小計" in lbl_j:
            if out["ordinary_expense_total"] is None and rows[j].get("amount_candidates"):
                out["ordinary_expense_total"] = int(rows[j]["amount_candidates"][0])
            if j + 1 < len(rows) and out["exp_org_activity"] is None and rows[j + 1].get("amount_candidates"):
                out["exp_org_activity"] = int(rows[j + 1]["amount_candidates"][0])
            break

    pol_search_start = pol_start_idx if pol_start_idx is not None else ord_start
    for j in range(len(rows) - 1, pol_search_start - 1, -1):
        lbl_j = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rows[j].get("item_name") or ""))
        if "小計" in lbl_j and out["political_expense_total"] is None and rows[j].get("amount_candidates"):
            out["political_expense_total"] = int(rows[j]["amount_candidates"][0])
            break

    multi_zero_flags: List[str] = []
    for ln in (fallback_text or "").splitlines():
        norm = unicodedata.normalize("NFKC", ln).strip()
        if not norm:
            continue
        comp = re.sub(r"\s+", "", norm)
        for pat, col in _SON13_KEY_MAP:
            if pat in comp and out[col] is None:
                m_kw = re.search(re.escape(pat), comp)
                tail = comp[m_kw.end() :] if m_kw else ""
                if re.match(r"^(?:[|｜:：]*0(?:円|$)(?!0)|〇|○)", tail):
                    out[col] = 0
                elif re.match(r"^[|｜:：]*0{2,}(?:[円|｜]|$)", tail):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                elif tail:
                    cands = extract_amount_candidates(tail, require_currency_or_hundreds=True)
                    if cands:
                        out[col] = int(cands[-1])
                break

    out["confidence"] = float(min(confs)) if confs else None
    out["raw_text"] = "\n".join(raw_lines) if raw_lines else (fallback_text.strip() or None)
    if multi_zero_flags:
        out["_multi_zero_flags"] = multi_zero_flags
    return out


_SON17_TEMPLATE_ITEMS: Tuple[Tuple[str, str, str], ...] = (
    ("ア", "土地", r"土地(?!の賃借権)"),
    ("イ", "建物", r"建物(?!の所有)"),
    ("ウ", "建物の所有を目的とする地上権又は土地の賃借権", r"地上権|賃借権"),
    ("エ", "取得の価額が100万円を超える動産", r"動産"),
    ("オ", "預金又は貯金", r"預金|貯金|普通預金|当金"),
    ("カ", "金銭信託", r"金銭信託|金.*信託|力金"),
    ("キ", "証券会社等に預託している有価証券", r"有価証券|証\s*券|証\s*巻"),
    ("ク", "出資による権利", r"出資による権利|出.*権利"),
    ("ケ", "貸付先ごとの残高が100万円を超える貸付金", r"貸付金"),
    ("コ", "支払われた金額が100万円を超える敷金", r"敷金"),
    ("サ", "取得の価額が100万円を超える施設の利用に関する権利", r"施設の利用|利用に関する権"),
    ("シ", "借入先ごとの残高が100万円を超える借入金", r"借入金"),
)


def parse_son17_asset_summary(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse その17（資産等の状況）checklist (ア〜シ) without mistaking 有/無 checkboxes for yen amounts."""
    section = FORM_SPECS[17]["title"]
    rows: List[Dict[str, Any]] = []
    seen = set()

    # Locate 有 / 無 column indices from table header row (or infer columns 1/2 when square marks present)
    col_yes: Optional[int] = None
    col_no: Optional[int] = None
    for grid_row in recognized_grid or []:
        texts = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", c[0] or "")) for c in grid_row]
        if "有" in texts and "無" in texts:
            col_yes = texts.index("有")
            col_no = texts.index("無")
            break
    if col_yes is None:
        for grid_row in recognized_grid or []:
            if len(grid_row) >= 3:
                c0 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[0][0] or ""))
                c1 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[1][0] or ""))
                c2 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[2][0] or ""))
                if (c0.startswith("ア") or "土地" in c0) and (c1 in ("□", "■", "☐", "ロ", "口") or c2 in ("■", "□", "51", "15", "同", "四")):
                    col_yes, col_no = 1, 2
                    break

    def _scan_line(texts_in_row: List[str], conf: Optional[float]) -> None:
        raw_joined = " | ".join(t for t in texts_in_row if t)
        comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw_joined))
        if not comp:
            return
        for ikey, iname, pat in _SON17_TEMPLATE_ITEMS:
            if ikey in seen:
                continue
            if re.match(rf"^(?:\({ikey}\)|{ikey}[.\s　])", comp) or re.search(pat, comp):
                has_asset: Optional[int] = None
                if col_yes is not None and col_no is not None and max(col_yes, col_no) < len(texts_in_row):
                    y_tok = re.sub(r"\s+", "", unicodedata.normalize("NFKC", texts_in_row[col_yes] or ""))
                    n_tok = re.sub(r"\s+", "", unicodedata.normalize("NFKC", texts_in_row[col_no] or ""))
                    y_checked = any(g in y_tok for g in _CHECKED_GLYPHS)
                    n_checked = any(g in n_tok for g in _CHECKED_GLYPHS)
                    if y_checked and not n_checked:
                        has_asset = 1
                    elif n_checked and not y_checked:
                        has_asset = 0
                    elif y_tok in ("□", "☐", "ロ", "口") and n_tok in ("51", "15", "同", "四", "5", "レ"):
                        # Checked '無' square rendered as 2-char OCR artifact while '有' stays empty square
                        has_asset = 0
                    elif n_tok in ("□", "☐", "ロ", "口") and y_tok in ("51", "15", "同", "四", "5", "レ"):
                        has_asset = 1
                else:
                    if re.search(r"[■☑✔✓●◆]\s*有", comp):
                        has_asset = 1
                    elif re.search(r"[■☑✔✓●◆]\s*無", comp):
                        has_asset = 0
                seen.add(ikey)
                rows.append({
                    "section_type": section,
                    "item_key": ikey,
                    "item_name": iname,
                    "has_asset": has_asset,
                    "amount_candidates": [],
                    "date_str": None,
                    "payer_or_payee": None,
                    "address": None,
                    "occupation": None,
                    "remarks": f"{ikey} {iname}: " + ("有" if has_asset == 1 else "無" if has_asset == 0 else "未判定"),
                    "raw_text": raw_joined,
                    "confidence": conf,
                })
                break

    for grid_row in recognized_grid or []:
        texts = [normalize_text(c[0]) or "" for c in grid_row]
        confs = [float(c[1]) for c in grid_row if normalize_text(c[0])]
        _scan_line(texts, float(min(confs)) if confs else None)

    for ln in (fallback_text or "").splitlines():
        nt = normalize_text(ln)
        if nt:
            _scan_line([nt], None)

    return rows, None


def parse_son20_oath(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse その20（宣誓書）metadata into both extracted_rows format and structured fields."""
    section = FORM_SPECS[20]["title"]
    lines: List[str] = []
    confs: List[float] = []
    for r in recognized_grid or []:
        parts = []
        for txt, cf in r:
            nt = normalize_text(txt)
            if nt:
                parts.append(nt)
                confs.append(float(cf))
        if parts:
            lines.append(" ".join(parts))
    for ln in (fallback_text or "").splitlines():
        nt = normalize_text(ln)
        if nt and nt not in lines:
            lines.append(nt)

    joined = "\n".join(lines)
    norm_all = unicodedata.normalize("NFKC", joined)
    submission_date_raw: Optional[str] = None
    treasurer_name_raw: Optional[str] = None
    authority_name_raw: Optional[str] = None
    oath_statement: Optional[str] = None

    m_date = re.search(r"((?:令和|平成|昭和)?\s*\d{1,2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)", norm_all)
    if m_date:
        submission_date_raw = re.sub(r"\s+", "", m_date.group(1))
    m_auth = re.search(r"([^\s\n]+(?:総務大臣|選挙管理委員会))", norm_all)
    if m_auth:
        authority_name_raw = m_auth.group(1).strip()
    m_treas = re.search(r"会計責任者(?:の氏名)?\s*[:：]?\s*([^\n]+)", norm_all)
    if m_treas:
        treasurer_name_raw = _clean_cover_value(m_treas.group(1))
    attach_receipts = _detect_checkbox_in_texts(lines, r"領収書等の写し")
    attach_audit_opinion = _detect_checkbox_in_texts(lines, r"監査意見書")
    attach_political_audit_report = _detect_checkbox_in_texts(lines, r"政治資金監査報告書")
    attach_confirmation_doc = _detect_checkbox_in_texts(lines, r"確認書")

    m_org = re.search(r"政治団体の名称\s*[:：]?\s*([^\n]+)", norm_all)
    org_name_raw = _clean_cover_value(m_org.group(1)) if m_org else None
    m_rep = re.search(r"代表者(?:の氏名)?\s*[:：]?\s*([^\n]+)", norm_all)
    representative_name_raw = _clean_cover_value(m_rep.group(1)) if m_rep else None

    conf_val = float(min(confs)) if confs else None
    summary_row = {
        "section_type": section,
        "item_name": "宣誓書",
        "amount_candidates": [],
        "date_str": submission_date_raw,
        "payer_or_payee": treasurer_name_raw,
        "address": None,
        "occupation": None,
        "remarks": authority_name_raw,
        "raw_text": joined or None,
        "confidence": conf_val,
        "_structured_son20": {
            "attach_receipts": attach_receipts,
            "attach_audit_opinion": attach_audit_opinion,
            "attach_political_audit_report": attach_political_audit_report,
            "attach_confirmation_doc": attach_confirmation_doc,
            "oath_date_str": submission_date_raw,
            "oath_date_iso": None,
            "org_name_raw": org_name_raw,
            "treasurer_name_raw": treasurer_name_raw,
            "has_treasurer_seal": None,
            "representative_name_raw": representative_name_raw,
            "has_representative_seal": None,
            "confidence": conf_val,
            "raw_text": joined or None,
        },
    }
    return ([summary_row] if (joined or submission_date_raw or treasurer_name_raw or authority_name_raw) else []), None

