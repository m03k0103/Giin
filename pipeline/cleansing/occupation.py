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
