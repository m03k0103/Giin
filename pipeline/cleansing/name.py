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
_PRE_CORP_EDGE_NOISE_RE = re.compile(
    r"""^[\s\u3000"'`´‘’“”.,、。・:;?/\\|_~〜‐\-–—―+\*=<>＜＞\[\]{}〈〉《》■□●○▲△▼▽◆◇★☆※†‡§¶]+"""
    r"""|[\s\u3000"'`´‘’“”,、。・:;?/\\|_~〜‐\-–—―+\*=<>＜＞\[\]{}〈〉《》■□●○▲△▼▽◆◇★☆※†‡§¶]+$"""
)
_LEAD_STRAY_SYMBOL_RE = re.compile(
    r"""^[\s\u3000"'`´‘’“”.,、。・:;?/\\|_~〜‐\-–—―+\*=<>＜＞\[\]{}〈〉《》■□●○▲△▼▽◆◇★☆※†‡§¶\)\]）】」』〕]+"""
)
_TRAIL_STRAY_SYMBOL_RE = re.compile(
    r"""[\s\u3000"'`´‘’“”,、。・:;?/\\|_~〜‐\-–—―+\*=<>＜＞\[\]{}〈〉《》■□●○▲△▼▽◆◇★☆※†‡§¶\(\[（【「『〔]+$"""
)
_TRAIL_DOT_NON_ASCII_RE = re.compile(r"(?<![A-Za-z])\.+$")
_ORG_TRAIL_LINE_NOISE_RE = re.compile(
    r"(株式会社|合同会社|有限会社|合資会社|合名会社|本部|総支部連合会|支部連合会|総支部|支部|"
    r"委員会|協議会|事務所|後援会|連盟|組合|協会|学会|銀行|金庫|病院|大学|学校|"
    r"公明党|参政党|自民党|自由民主党|立憲民主党|国民民主党|社会民主党|日本維新の会|日本保守党|れいわ新選組|チームみらい|日本共産党)"
    r"[\s\u3000]*[ノ一]+$"
)
_JP_CHAR_CLASS = r"\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\u3005\u3006\u3007\u30fc\uff10-\uff19\uff21-\uff3a\uff41-\uff5a"
_JP_INTERNAL_SPACE_RE = re.compile(rf"([{_JP_CHAR_CLASS}])[\s\u3000]+([{_JP_CHAR_CLASS}])")
_LEADING_DITTO_PREFIX_RE = re.compile(r"^(?:[〃\"”“″′]|同上|上同)[\s\u3000]+(?=[\u4e00-\u9fff\u3040-\u30ffA-Za-z（(])")
_TRAIL_STANDALONE_ICHI_RE = re.compile(r"[\s\u3000]+一$")
_LEAD_PARTY_INDEX_RE = re.compile(
    r"^\d{1,3}[\s\u3000]*(?=(?:自由民主党|立憲民主党|公明党|日本共産党|国民民主党|日本維新の会|参政党|れいわ新選組|社会民主党|日本保守党|チームみらい))"
)
_TRAIL_KOFUKIN_RE = re.compile(r"(本部|総支部連合会|支部連合会|総支部|支部)交付金$")
_TRAIL_SHIBUCHO_RE = re.compile(r"(支部)支部長[\u4e00-\u9fff\u3040-\u30ff]{2,8}$")
_TRAIL_FILE_SUFFIX_RE = re.compile(r"(?:_(?:\d*teiki\d*(?:_\d+)?|unnamed)|\([0-9]{5,}\))$", re.IGNORECASE)
_BALANCED_BRACKET_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("(", ")"),
    ("（", "）"),
    ("「", "」"),
    ("『", "』"),
    ("【", "】"),
    ("〔", "〕"),
)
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


def _has_matching_close(rest: str, op: str, cl: str) -> bool:
    bal = 0
    for ch in reversed(rest):
        if ch == cl:
            bal += 1
        elif ch == op:
            bal = max(0, bal - 1)
    return bal > 0


def _has_matching_open(prefix: str, op: str, cl: str) -> bool:
    bal = 0
    for ch in prefix:
        if ch == op:
            bal += 1
        elif ch == cl:
            bal = max(0, bal - 1)
    return bal > 0


def strip_ocr_edge_symbols(text: Optional[str]) -> str:
    """Strip leading/trailing OCR border/bracket/symbol noise while preserving balanced pairs and English abbreviations."""
    s = "" if text is None else str(text).strip()
    if not s:
        return ""
    for _ in range(8):
        prev = s
        s = _LEAD_STRAY_SYMBOL_RE.sub("", s).strip()
        s = _TRAIL_STRAY_SYMBOL_RE.sub("", s).strip()
        s = _TRAIL_DOT_NON_ASCII_RE.sub("", s).strip()
        s = _ORG_TRAIL_LINE_NOISE_RE.sub(r"\1", s).strip()
        for op, cl in _BALANCED_BRACKET_PAIRS:
            if s.startswith(op) and not _has_matching_close(s[len(op) :], op, cl):
                s = s[len(op) :].strip()
            if s.endswith(cl) and not _has_matching_open(s[: -len(cl)], op, cl):
                s = s[: -len(cl)].strip()
        if s == prev:
            break
    return s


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


def collapse_japanese_internal_spaces(text: Optional[str]) -> str:
    """Collapse whitespace between Japanese characters (including personal surname/given name) while preserving ASCII word spaces."""
    s = "" if text is None else str(text)
    if not s:
        return ""
    s = re.sub(r"[\s\u3000]+", " ", s).strip()
    for _ in range(8):
        nxt = _JP_INTERNAL_SPACE_RE.sub(r"\1\2", s)
        if nxt == s:
            break
        s = nxt
    return s.strip()


def strip_wave1_name_noise(text: Optional[str]) -> str:
    """Remove deterministic prefix/suffix OCR noise before space collapse and stutter deduplication."""
    s = "" if text is None else str(text).strip()
    if not s:
        return ""
    for _ in range(4):
        prev = s
        s = _LEADING_DITTO_PREFIX_RE.sub("", s).strip()
        s = _TRAIL_STANDALONE_ICHI_RE.sub("", s).strip()
        s = _LEAD_PARTY_INDEX_RE.sub("", s).strip()
        s = _TRAIL_FILE_SUFFIX_RE.sub("", s).strip()
        s = _TRAIL_KOFUKIN_RE.sub(r"\1", s).strip()
        s = _TRAIL_SHIBUCHO_RE.sub(r"\1", s).strip()
        if s == prev:
            break
    return s


def collapse_stuttered_name(text: Optional[str]) -> str:
    """Collapse exact doubled names (X X / XX) and 3+ repeated OCR stutter prefixes containing JP text."""
    s = "" if text is None else str(text).strip()
    if not s:
        return ""
    # Exact spaced repeat: e.g. "株式会社ジートラスト 株式会社ジートラスト"
    parts = s.split(" ")
    if len(parts) >= 2 and len(parts) % 2 == 0:
        half = len(parts) // 2
        if parts[:half] == parts[half:] and len("".join(parts[:half])) >= 3:
            s = " ".join(parts[:half]).strip()

    # Exact concatenated repeat: e.g. "小西さくら小西さくら" (ignore single-char filler like "ああああ...")
    compact = re.sub(r"[\s\u3000]+", "", s)
    if (
        len(compact) >= 6
        and len(compact) % 2 == 0
        and len(set(compact)) >= 2
        and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", compact)
    ):
        mid = len(compact) // 2
        if compact[:mid] == compact[mid:]:
            s = compact[:mid]
            compact = s

    # 3+ repeated OCR stutter prefix (e.g. "国民民主党本部国民民主党本部 198国民民主党本部 198...")
    if len(compact) >= 12 and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]{2}", compact):
        for k in range(min(24, len(compact) // 3), 3, -1):
            pref = compact[:k]
            if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff]{2}", pref):
                continue
            # Ensure prefix is not itself trivially repetitive (e.g. "AAAA")
            if len(set(pref)) <= 1:
                continue
            if compact.count(pref) >= 3:
                return pref
    return s


def normalize_wave1_display_name(raw_text: Optional[str]) -> str:
    """Apply full Wave 1 deterministic normalization safely to an existing display/canonical name."""
    s = strip_ocr_edge_symbols(raw_text)
    s = strip_wave1_name_noise(s)
    s = collapse_japanese_internal_spaces(s)
    s = collapse_stuttered_name(s)
    s = strip_ocr_edge_symbols(s)
    return s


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

    s = _PRE_CORP_EDGE_NOISE_RE.sub("", preprocessed).strip()

    # 1. Normalize malformed corporate designators before keyword check
    for item in misreads.get("corp_patterns", []):
        s = re.sub(item["pattern"], item["replacement"], s)

    # 2. Repair kanji-adjacent single-katakana visual misreads
    kana_map: Dict[str, str] = misreads.get("kanji_adjacent_kana", {})
    if kana_map:
        s = _fix_kanji_adjacent_kana(s, kana_map)

    # 3. Strip honorifics, OCR edge symbols, Wave 1 noise, JP internal spaces, and stutters
    s = _HONORIFIC_TAIL_RE.sub("", s).strip()
    s = strip_ocr_edge_symbols(s)
    s = strip_wave1_name_noise(s)
    s = collapse_japanese_internal_spaces(s)
    s = collapse_stuttered_name(s)
    s = strip_ocr_edge_symbols(s)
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
