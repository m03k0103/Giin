# -*- coding: utf-8 -*-
"""Form-aware parsing and template definitions for political funds PDFs (総務省・都道府県)."""

import re
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

import numpy as np

from .validator import extract_amount_candidates, normalize_text


# Template column specifications derived from D:\dev\Giin\Template\総務省.xlsx & 都道府県.xlsx
FORM_SPECS: Dict[int, Dict[str, Any]] = {
    1: {"title": "その1（表紙）", "role": "cover"},
    2: {"title": "その2（収支の総括表）", "role": "summary"},
    3: {"title": "その3（機関紙誌・事業収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    4: {"title": "その4（借入金）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks"]},
    5: {"title": "その5（交付金収入）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "remarks"]},
    6: {"title": "その6（その他の収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    7: {"title": "その7（寄附の内訳）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    8: {"title": "その8（寄附のあっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation"]},
    9: {"title": "その9（政党匿名寄附）", "role": "detail", "left": "address", "after_date": ["remarks"]},
    10: {"title": "その10（特定パーティー収入）", "role": "detail", "left": "item_name", "after_date": ["address", "remarks"]},
    11: {"title": "その11（政治資金パーティー対価）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    12: {"title": "その12（パーティー対価あっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation"]},
    13: {"title": "その13（支出の総括表）", "role": "summary"},
    14: {"title": "その14（経常経費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    15: {"title": "その15（政治活動費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    16: {"title": "その16（交付金支出の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    17: {"title": "その17（資産等の総括表）", "role": "asset"},
    18: {"title": "その18（資産等の項目別内訳）", "role": "asset"},
    19: {"title": "その19（不動産の利用の現況）", "role": "asset"},
    20: {"title": "その20（宣誓書・添付書類）", "role": "oath"},
}

_SONO_X_RE = re.compile(r"[\(（]?\s*そ\s*の\s*(\d{1,2})\s*[\)）]?")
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
    """Extract form number X (1..20) from '(そのX)' markers in normalized text."""
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", text)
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
    if "支出項目別金額の内訳" in norm or "支出の総括表" in norm:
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


def join_split_amount_cells(cells: List[str]) -> Optional[int]:
    """Combine split digit boxes (e.g. ['- 1 0', '0 0 0'] -> 10000, ['千\\n1 0', '円\\n0 0 0'] -> 10000)."""
    joined_digits: List[str] = []
    for raw in cells:
        for line in (raw or "").splitlines():
            norm = unicodedata.normalize("NFKC", line or "")
            # Replace common box-separator OCR noise inside digit boxes
            cleaned = norm.replace("I", "1").replace("l", "1")
            cleaned = re.sub(r"[\s\.,\-ー―_¥￥円/|｜\[\]\(\)\{\}'’\"`]+", "", cleaned)
            if not cleaned:
                continue
            if cleaned.isdigit():
                joined_digits.append(cleaned)
            else:
                digits_only = re.sub(r"[^\d]", "", cleaned)
                if digits_only and len(digits_only) >= len(cleaned) * 0.7:
                    joined_digits.append(digits_only)

    if not joined_digits:
        return None
    full_num = "".join(joined_digits).lstrip("0")
    if not full_num or len(full_num) > 12:
        return None
    val = int(full_num)
    if 0 < val <= 999_999_999_999:
        return val
    return None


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


def parse_son2_summary(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Extract summary income/expense totals from その2 (or その13 支出の総括表)."""
    section = FORM_SPECS[2]["title"]
    rows: List[Dict[str, Any]] = []
    income_total: Optional[int] = None

    for row in recognized_grid:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue
        conf = float(min(c[1] for c in row if normalize_text(c[0]))) if any(normalize_text(c[0]) for c in row) else 1.0
        label = non_empty[0]

        amt: Optional[int] = None
        if len(non_empty) > 1:
            amt = join_split_amount_cells(texts[1:])
        if amt is None:
            for t in reversed(non_empty):
                cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
                if cands:
                    amt = cands[-1]
                    break

        is_summary_key = any(kw in label.replace(" ", "") for kw in _SONO2_KEYWORDS)
        if not is_summary_key and amt is None:
            continue

        if "収入総額" in label.replace(" ", "") and amt is not None:
            income_total = amt

        rows.append(
            {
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
        )
    return rows, income_total


def _is_row_index_token(tok: str) -> bool:
    s = (tok or "").strip()
    return s.isdigit() and len(s) <= 3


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
    if name_a and name_b:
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
        rows, tot = parse_son2_summary(recognized_grid)
        for r in rows:
            r["section_type"] = section
        return rows, tot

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
        if "十億" in joined_compact and any(k in joined_compact for k in ("百万", "千", "円")):
            continue
        if any(h in joined_compact for h in ("寄附者の氏名", "支出の目的", "寄附の内訳", "政治活動費の内訳", "経常経費")):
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

        # Identify left label (skipping optional leading 1-3 digit row number cell)
        start_c = 0
        if _is_row_index_token(texts[0]) and len(texts) > 1:
            start_c = 1
        left_val = None
        left_col = start_c
        for idx in range(start_c, len(texts)):
            if texts[idx] and (date_col is None or idx < date_col):
                left_val = texts[idx]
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
