# -*- coding: utf-8 -*-
"""Full-width/half-width normalization, subset-sum reconciliation, and needs_review rules."""

import re
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

import pandas as pd


_AMOUNT_TOKEN_RE = re.compile(r"[¥￥]?\s*\d[\d,]*(?:\s*円)?")
_UNREADABLE_TOKENS = {"", "-", "ー", "―", "‐", "none", "null", "nan", "n/a", "?", "？", "□"}
STRIKE_TAG_RE = re.compile(r"⟦STRIKE:(.*?)⟧", re.DOTALL)


def strip_strikethrough_tags(text: Optional[str]) -> str:
    """Remove structured ⟦STRIKE:...⟧ segments, leaving only unstruck content."""
    if not text:
        return ""
    return STRIKE_TAG_RE.sub(" ", str(text))


def split_unstruck_and_struck(text: Optional[str]) -> Tuple[str, str]:
    """Split a cell string into (unstruck_text, struck_text) around ⟦STRIKE:...⟧ markers."""
    if not text:
        return "", ""
    s = str(text)
    struck_parts = [m.group(1) for m in STRIKE_TAG_RE.finditer(s) if m.group(1).strip()]
    unstruck = STRIKE_TAG_RE.sub(" ", s)
    return unstruck, "\n".join(struck_parts)


def normalize_text(text: Optional[str]) -> Optional[str]:
    """Normalize Japanese full-width digits/symbols and strip empty/unreadable placeholders.

    Returns None rather than guessing when empty or unreadable.
    """
    if text is None:
        return None
    s = unicodedata.normalize("NFKC", strip_strikethrough_tags(str(text)))
    s = re.sub(r"\s+", " ", s).strip()
    if s.lower() in _UNREADABLE_TOKENS:
        return None
    # If the cell contains only placeholder punctuation / question marks, do not guess
    if re.fullmatch(r"[\?\.\-_=~*・\s]+", s):
        return None
    return s


def extract_amount_candidates(
    raw_text: Optional[str],
    require_currency_or_hundreds: bool = False,
) -> List[int]:
    """Extract unique positive integer amount candidates from a cell string.

    Handles full-width digits, commas, yen symbols, and multiple lines/tokens
    produced by strikethrough / double-line corrections.
    When require_currency_or_hundreds is True (heuristic unlabelled columns),
    bare 1-2 digit tokens without commas/yen markers are ignored to avoid
    picking up row indices or form numbers like '(その7)'.
    Returns [] if no valid integer candidate can be parsed.
    """
    if raw_text is None:
        return []
    unstruck_raw, struck_raw = split_unstruck_and_struck(str(raw_text))
    candidates: List[int] = []
    seen = set()

    for segment in (unstruck_raw, struck_raw):
        if not segment.strip():
            continue
        normalized = unicodedata.normalize("NFKC", segment)
        # Replace line breaks with separators so multiple corrected amounts stay distinct
        normalized = normalized.replace("\r", "\n")

        for line in normalized.splitlines():
            line_clean = line.strip()
            if not line_clean:
                continue
            # Remove spaces around commas (e.g. "123 , 450") without merging distinct space-separated numbers
            line_compact = re.sub(r"(?<=\d)\s+(?=,)|(?<=,)\s+(?=\d)", "", line_clean)
            for m in _AMOUNT_TOKEN_RE.finditer(line_compact):
                token = m.group(0)
                digits = re.sub(r"[^\d]", "", token)
                if not digits or len(digits) > 12:
                    continue
                val = int(digits)
                if require_currency_or_hundreds and val < 100 and not any(ch in token for ch in ("円", "¥", "￥", ",")):
                    continue
                if 0 < val <= 999_999_999_999 and val not in seen:
                    seen.add(val)
                    candidates.append(val)

    return candidates


def resolve_amounts_subset_sum(
    row_candidates: List[List[int]],
    page_total: Optional[int],
    max_branch_rows: int = 12,
    max_states: int = 4096,
) -> Tuple[List[Optional[int]], bool]:
    """Resolve multi-candidate (strikethrough) amount cells against page_total via subset-sum search.

    Returns (chosen_amounts, total_matched):
    - If a row has exactly 1 candidate, that candidate is used (unless empty -> None).
    - If page_total is given and rows have multiple candidates, searches within guarded
      limits (max_branch_rows, max_states) for a combination summing to page_total.
    - Never guesses for unreadable/unresolved ambiguous rows (sets None when unresolved).
    """
    n = len(row_candidates)
    if n == 0:
        return [], (page_total is None or page_total == 0)

    # Check if any row has 0 candidates (unreadable)
    has_unreadable = any(len(c) == 0 for c in row_candidates)
    chosen: List[Optional[int]] = [c[0] if len(c) == 1 else None for c in row_candidates]

    if page_total is None:
        # No total to reconcile against: keep unambiguous amounts, leave multi-candidate ambiguous as None
        return chosen, False

    if has_unreadable:
        return chosen, False

    fixed_sum = sum(c[0] for c in row_candidates if len(c) == 1)
    ambiguous_indices = [i for i, c in enumerate(row_candidates) if len(c) > 1]

    if not ambiguous_indices:
        return chosen, (fixed_sum == page_total)

    if len(ambiguous_indices) > max_branch_rows:
        return chosen, False

    target_rem = page_total - fixed_sum
    if target_rem < 0:
        return chosen, False

    # Suffix min/max pruning bounds for fast DFS
    m = len(ambiguous_indices)
    suffix_min = [0] * (m + 1)
    suffix_max = [0] * (m + 1)
    for k in range(m - 1, -1, -1):
        cands = row_candidates[ambiguous_indices[k]]
        suffix_min[k] = suffix_min[k + 1] + min(cands)
        suffix_max[k] = suffix_max[k + 1] + max(cands)

    states_visited = 0
    solution: List[int] = [0] * m

    def _dfs(pos: int, acc: int) -> bool:
        nonlocal states_visited
        states_visited += 1
        if states_visited > max_states:
            return False
        if acc + suffix_min[pos] > target_rem or acc + suffix_max[pos] < target_rem:
            return False
        if pos == m:
            return acc == target_rem
        for cand in row_candidates[ambiguous_indices[pos]]:
            solution[pos] = cand
            if _dfs(pos + 1, acc + cand):
                return True
        return False

    if _dfs(0, 0):
        for k, idx in enumerate(ambiguous_indices):
            chosen[idx] = int(solution[k])
        return chosen, True

    return chosen, False


def validate_page_rows(
    raw_rows: List[Dict[str, Any]],
    page_total: Optional[int],
    has_red_stamp: bool = False,
    min_confidence: float = 0.65,
) -> Tuple[List[Dict[str, Any]], int]:
    """Normalize raw page rows with pandas, reconcile amounts, and compute needs_review flag."""
    if not raw_rows:
        needs_review = 1 if (has_red_stamp or (page_total is not None and page_total > 0)) else 0
        return [], needs_review

    df = pd.DataFrame(raw_rows)
    text_cols = [
        "section_type",
        "item_name",
        "date_str",
        "payer_or_payee",
        "address",
        "occupation",
        "remarks",
        "raw_text",
    ]
    for col in text_cols:
        if col not in df.columns:
            df[col] = None
        df[col] = df[col].apply(lambda v: normalize_text(None if pd.isna(v) else str(v)))

    if "confidence" not in df.columns:
        df["confidence"] = 1.0
    df["confidence"] = pd.to_numeric(df["confidence"], errors="coerce").fillna(0.0)

    if "amount_candidates" in df.columns:
        row_cands = [
            list(c) if isinstance(c, (list, tuple)) else extract_amount_candidates(None if pd.isna(c) else str(c))
            for c in df["amount_candidates"].tolist()
        ]
    elif "amount_raw" in df.columns:
        row_cands = [extract_amount_candidates(None if pd.isna(v) else str(v)) for v in df["amount_raw"].tolist()]
    else:
        row_cands = [[] for _ in range(len(df))]

    def _is_empty_table_header_row(idx: int) -> bool:
        if row_cands[idx]:
            return False
        r = raw_rows[idx]
        if r.get("date_str") or r.get("payer_or_payee"):
            return False
        lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(r.get("item_name") or "")))
        return (
            not lbl
            or lbl in ("行番号", "種類", "摘要", "金額", "借入先", "事業の種類")
            or (bool(re.fullmatch(r"\(\d+\)[^0-9]*", lbl)) and len(lbl) <= 25)
        )

    is_header_mask = [_is_empty_table_header_row(i) for i in range(len(raw_rows))]

    # Keep 'その他の寄附' / 'その他の支出' separate from 'この頁の小計' (which totals numbered detail rows only),
    # and exclude empty table header rows so they don't abort multi-candidate subset-sum DFS.
    is_other_mask = [
        (str(r.get("row_kind") or "") == "other_aggregate")
        or (
            not r.get("date_str")
            and any(
                kw in str(r.get("payer_or_payee") or r.get("item_name") or "").replace(" ", "")
                for kw in ("その他の寄附", "の他の寄附", "そ他寄附", "その他の支出", "の他の支出", "そ他支出", "1件10万円未満", "1件5万円未満")
            )
        )
        for r in raw_rows
    ]
    if page_total is not None and (any(is_other_mask) or any(is_header_mask)):
        detail_indices = [
            i for i in range(len(row_cands)) if not is_other_mask[i] and not is_header_mask[i]
        ]
        detail_cands = [row_cands[i] for i in detail_indices]
        detail_resolved, total_matched = resolve_amounts_subset_sum(detail_cands, page_total) if detail_indices else ([], True)
        resolved_amounts: List[Optional[int]] = [None] * len(row_cands)
        for d_pos, orig_idx in enumerate(detail_indices):
            resolved_amounts[orig_idx] = detail_resolved[d_pos]
        for i, is_oth in enumerate(is_other_mask):
            if is_oth:
                resolved_amounts[i] = row_cands[i][0] if row_cands[i] else None
    else:
        resolved_amounts, total_matched = resolve_amounts_subset_sum(row_cands, page_total)

    final_rows: List[Dict[str, Any]] = []
    any_low_conf = False
    any_missing_amount = False

    records = df.to_dict(orient="records")
    for idx, rec in enumerate(records):
        amt = resolved_amounts[idx]
        conf = float(rec["confidence"])
        if conf < min_confidence:
            any_low_conf = True
        if amt is None and not is_other_mask[idx] and not is_header_mask[idx]:
            any_missing_amount = True
        row_out: Dict[str, Any] = {
            "section_type": rec["section_type"],
            "item_name": rec["item_name"],
            "amount": int(amt) if amt is not None else None,
            "date_str": rec["date_str"],
            "payer_or_payee": rec["payer_or_payee"],
            "address": rec["address"],
            "occupation": rec["occupation"],
            "remarks": rec["remarks"],
            "raw_text": rec["raw_text"],
            "confidence": round(conf, 4),
        }
        if raw_rows[idx].get("row_kind"):
            row_out["row_kind"] = raw_rows[idx]["row_kind"]
        if raw_rows[idx].get("page_category"):
            row_out["page_category"] = normalize_text(str(raw_rows[idx]["page_category"]))
        final_rows.append(row_out)

    total_mismatch = page_total is not None and not total_matched
    needs_review = 1 if (has_red_stamp or total_mismatch or any_low_conf or any_missing_amount) else 0
    return final_rows, needs_review
