# -*- coding: utf-8 -*-
"""Occupation cleansing with Levenshtein-1 unique dictionary correction and boundary-guarded repeat carry-forward."""

import re
from typing import List, Optional, Tuple

from .loader import load_dictionary
from .models import CleansedField
from .preprocess import preprocess_common


def levenshtein_distance(a: str, b: str) -> int:
    """Compute classic Wagner-Fischer Levenshtein edit distance between two strings."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    if la < lb:
        a, b = b, a
        la, lb = lb, la

    prev = list(range(lb + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


_PAREN_NOISE_RE = re.compile(r"^[\(（]\d{1,4}[\)）]$")
_ASCII_WORDS_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_OCC_VALID_KEYWORD_RE = re.compile(
    r"(?:議員|職員|公務員|会社|役員|自営|医師|歯科|弁護士|税理士|教授|教員|農業|酪農|林業|漁業|商業|"
    r"無職|主婦|主夫|学生|団体|代表|社長|会長|副社長|専務|常務|理事|部長|課長|顧問|相談役|"
    r"僧侶|神職|牧師|薬剤師|建築士|司法書士|行政書士|公認会計士|社会保険労務士|経営者|事業主|"
    r"パート|アルバイト|年金|コンサルタント|フリーランス|記者|作家|デザイナー|エンジニア|自由業)"
)
_OCC_STRICT_STREET_RE = re.compile(
    r"(?:[0-9０-９一二三四五六七八九十]+丁目|[0-9０-９]+番地?|[0-9０-９]+[-‐ー－−][0-9０-９]+|"
    r"〒\d{3}|番[0-9０-９]+号|[0-9０-９]+号室?|[0-9０-９]+階|[0-9０-９]+F\b)"
)
_OCC_MUNI_TAIL_RE = re.compile(r"(?:市|区|町|村|郡)$")


def is_address_like_occupation(
    text: Optional[str],
    address_raw: Optional[str] = None,
) -> bool:
    """Return True when an occupation string appears to be a street address or address continuation."""
    preprocessed = preprocess_common("" if text is None else str(text))
    compact = re.sub(r"[\s　]+", "", preprocessed)
    if not compact:
        return False
    if _OCC_VALID_KEYWORD_RE.search(compact):
        return False
    master_list: Tuple[str, ...] = tuple(load_dictionary("occupations.json").get("occupations", ()))
    if compact in master_list:
        return False
    if _OCC_STRICT_STREET_RE.search(compact):
        return True
    if address_raw is not None:
        addr_comp = re.sub(r"[\s　]+", "", preprocess_common(str(address_raw)))
        if addr_comp and _OCC_MUNI_TAIL_RE.search(addr_comp) and not re.search(r"[0-9０-９]", addr_comp):
            if re.search(r"[0-9０-９]", compact):
                return True
    return False


def clean_occupation(
    raw_text: Optional[str],
    prev_occupation: Optional[str] = None,
    is_page_head: bool = False,
    is_table_start: bool = False,
) -> CleansedField:
    """Cleanse an occupation string with master-dictionary distance-1 matching and strict repeat guards."""
    raw = "" if raw_text is None else str(raw_text)
    preprocessed = preprocess_common(raw)
    flags: List[str] = []

    if not preprocessed:
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=[],
            extra={"match_type": "empty"},
        )

    misreads = load_dictionary("ocr_misreads.json")
    repeat_markers = set(misreads.get("repeat_markers", ["〃", "同上", "同", "ー"]))
    compact = re.sub(r"[\s　]+", "", preprocessed)

    # 1. Repeat marker handling with mandatory page-head & table-start guard
    if compact in repeat_markers:
        if is_page_head or is_table_start or not prev_occupation:
            return CleansedField(
                raw_text=raw,
                cleaned_text="",
                entity_key="",
                confidence_flags=["OCC_REPEAT_AT_BOUNDARY"],
                extra={"match_type": "repeat_blocked"},
            )
        return CleansedField(
            raw_text=raw,
            cleaned_text=prev_occupation,
            entity_key=prev_occupation,
            confidence_flags=[],
            extra={"match_type": "repeat_inherited"},
        )

    # 2. Pure numeric / OCR symbol noise rejection (e.g. '0', '0,', '(2)', '$1', '$1,,,')
    if (
        re.fullmatch(r"[\$\d,\.\-\s]+", compact)
        or "$" in compact
        or _PAREN_NOISE_RE.match(compact)
        or compact.count("(1)") >= 2
        or re.search(r",{2,}", compact)
        or (not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", preprocessed) and len(_ASCII_WORDS_RE.findall(preprocessed)) >= 3)
    ):
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=["OCC_NUMERIC_OR_NOISE"],
            extra={"match_type": "noise"},
        )

    # 2b. Reject street addresses / address continuations leaked into occupation column
    if is_address_like_occupation(compact):
        addr_flags = ["OCC_ADDRESS_REJECTED"]
        if len(compact) >= 15:
            addr_flags.append("OCC_UNMATCHED_TOO_LONG")
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=addr_flags,
            extra={"match_type": "address_rejected"},
        )

    master_list: Tuple[str, ...] = tuple(load_dictionary("occupations.json").get("occupations", ()))
    if compact in master_list:
        return CleansedField(
            raw_text=raw,
            cleaned_text=compact,
            entity_key=compact,
            confidence_flags=[],
            extra={"match_type": "exact"},
        )

    # 3. Distance-1 unique auto-correction against occupation master dictionary
    dist1_candidates = [occ for occ in master_list if abs(len(occ) - len(compact)) <= 1 and levenshtein_distance(compact, occ) == 1]
    if len(dist1_candidates) == 1:
        corrected = dist1_candidates[0]
        return CleansedField(
            raw_text=raw,
            cleaned_text=corrected,
            entity_key=corrected,
            confidence_flags=[],
            extra={"match_type": "fuzzy_dist1", "corrected_from": compact},
        )

    # 4. Unmatched occupation checks
    if len(compact) >= 15:
        flags.append("OCC_UNMATCHED_TOO_LONG")

    return CleansedField(
        raw_text=raw,
        cleaned_text=compact,
        entity_key=compact,
        confidence_flags=flags,
        extra={"match_type": "unmatched"},
    )
