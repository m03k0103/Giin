# -*- coding: utf-8 -*-
"""Person and organization name cleansing, corporate normalization, local misread repair, and entity keys."""

import re
from typing import Dict, List, Optional, Tuple

from .loader import load_dictionary
from .models import CleansedField
from .preprocess import preprocess_common

_KANJI_RE = r"\u4e00-\u9fff"
_KANA_RE = r"\u30a1-\u30f6\u30fc"

_HONORIFIC_TAIL_RE = re.compile(r"(?:\s*[\(（]?\s*(?:様|殿)\s*[\)）]?)+$")
_NAME_INVALID_SYMBOL_RE = re.compile(r"[$%#@!*+=?<>\\/|{}\[\]~;:,\^`\"']")
_ASCII_WORDS_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_CORP_BRAND_PREFIX_RE = re.compile(
    r"(?:^|[^A-Za-z])"
    r"(?:NTT|JR|ANA|JAL|NHK|JTB|TKC|KDDI|NEC|ENEOS|SONY|CANON|RICOH|FUJITSU|HITACHI|"
    r"TOSHIBA|PANASONIC|SHARP|YAMAHA|HONDA|TOYOTA|NISSAN|SUZUKI|LEXUS|BMW|MAZDA|DAIHATSU|SUBARU|"
    r"AEON|LAWSON|FAMILYMART|SOFTBANK|RAKUTEN|YAHOO|GOOGLE|AMAZON|APPLE|META|LINE|MICROSOFT)"
    r"(?:[^a-z]|$)"
)
_CORP_MIXED_SHOP_RE = re.compile(
    r"(?:ビル(?:ディング)?$|ガス(?:会社|株式会社|事業|供給|料金|代)|"
    r"^(?:東京|大阪|東邦|西部|北海道|京葉|広島|仙台|静岡|日本|中部)ガス|"
    r"(?:TAXI|HOTEL|CAFE|RESORT|STORE|SHOP|STUDIO|OFFICE|GROUP|CORP|INC|LTD|LLC)\b|"
    r"^(?:the\s+[a-z]|(?:[A-Za-z]{4,}|[A-Za-z]+\s+[A-Za-z]+)(?:[\u4e00-\u9fff]{1,6}(?:橋|口|駅|店|堂|亭|屋|館))?)$)",
    re.IGNORECASE,
)


def _fix_kanji_adjacent_kana(text: str, kana_map: Dict[str, str]) -> str:
    """Repair isolated 1-char visual OCR confusion adjacent to kanji without corrupting katakana words."""
    chars = list(text)
    n = len(chars)
    out = list(chars)

    def _is_kanji(ch: str) -> bool:
        return "\u4e00" <= ch <= "\u9fff"

    def _is_kana(ch: str) -> bool:
        return ("\u30a1" <= ch <= "\u30f6") or ch == "\u30fc"

    for i, ch in enumerate(chars):
        left = chars[i - 1] if i > 0 else ""
        right = chars[i + 1] if i + 1 < n else ""

        # Katakana char mistaken inside kanji (e.g. ロ->口, カ->力, ニ->二, エ->工)
        if ch in kana_map and ch != "夕":
            adj_kanji = _is_kanji(left) or _is_kanji(right)
            adj_kana = _is_kana(left) or _is_kana(right)
            if adj_kanji and not adj_kana:
                out[i] = kana_map[ch]
        # Kanji '夕' mistaken inside katakana word (e.g. セン夕ー -> センター)
        elif ch == "夕" and "夕" in kana_map:
            adj_kana = _is_kana(left) or _is_kana(right)
            adj_kanji = _is_kanji(left) or _is_kanji(right)
            if adj_kana and not adj_kanji:
                out[i] = kana_map["夕"]

    return "".join(out)


def clean_name(raw_text: Optional[str]) -> CleansedField:
    """Cleanse person or organization name, normalize corp forms, compute entity_key, and flag anomalies."""
    raw = "" if raw_text is None else str(raw_text)
    preprocessed = preprocess_common(raw)
    flags: List[str] = []

    if not preprocessed:
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=["NAME_EMPTY"],
            extra={"is_organization": False},
        )

    misreads = load_dictionary("ocr_misreads.json")
    variants = load_dictionary("variant_kanji.json").get("variants", {})

    s = preprocessed

    # 1. Normalize malformed corporate designators before keyword check
    for item in misreads.get("corp_patterns", []):
        s = re.sub(item["pattern"], item["replacement"], s)

    # 2. Repair kanji-adjacent single-katakana visual misreads
    kana_map: Dict[str, str] = misreads.get("kanji_adjacent_kana", {})
    if kana_map:
        s = _fix_kanji_adjacent_kana(s, kana_map)

    # 3. Strip honorifics and clean display spacing
    s = _HONORIFIC_TAIL_RE.sub("", s).strip()
    s = re.sub(r"\s+", " ", s).strip()
    cleaned_text = s

    # 4. Detect corporate/organization entity
    compact = re.sub(r"[\s　]+", "", cleaned_text)
    corp_keywords: Tuple[str, ...] = tuple(misreads.get("corp_keywords", ()))
    is_org = (
        any(kw in compact for kw in corp_keywords)
        or bool(_CORP_BRAND_PREFIX_RE.search(cleaned_text))
        or bool(_CORP_MIXED_SHOP_RE.search(cleaned_text))
    )

    # 5. Build unified entity_key (space-free + variant kanji unified)
    entity_key = compact.translate(str.maketrans(variants)) if variants else compact

    # 6. Anomaly flags
    if not entity_key:
        flags.append("NAME_EMPTY")
    else:
        if len(entity_key) == 1:
            flags.append("NAME_TOO_SHORT")
        max_len = 40 if is_org else 20
        if len(entity_key) >= max_len:
            flags.append("NAME_TOO_LONG")
        if not is_org and re.search(r"\d", cleaned_text):
            flags.append("NAME_CONTAINS_DIGIT")
        if _NAME_INVALID_SYMBOL_RE.search(cleaned_text) or (
            not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", cleaned_text)
            and len(_ASCII_WORDS_RE.findall(cleaned_text)) >= 3
        ):
            flags.append("NAME_INVALID_SYMBOL")

    return CleansedField(
        raw_text=raw,
        cleaned_text=cleaned_text,
        entity_key=entity_key,
        confidence_flags=flags,
        extra={"is_organization": is_org},
    )
