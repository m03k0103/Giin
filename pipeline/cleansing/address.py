# -*- coding: utf-8 -*-
"""Address cleansing, postal extraction, OCR pre-correction hook, and banchi kanji-digit conversion."""

from dataclasses import dataclass
import re
from typing import Optional, Protocol, Tuple

from .loader import load_dictionary
from .models import CleansedField
from .preprocess import preprocess_common

_POSTAL_RE = re.compile(r"〒?\s*(\d{3})\s*[-ー―−‐－]\s*(\d{4})")
_POSTAL_ONLY_PREFIX_RE = re.compile(r"^〒\s*")

# Dash variants normalized strictly inside banchi (house-number) part
_BANCHI_DASH_TRANS = str.maketrans({"ー": "-", "―": "-", "−": "-", "‐": "-", "－": "-"})

_KANJI_DIGITS = {
    "〇": 0,
    "零": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_KANJI_UNITS = {"十": 10, "百": 100, "千": 1000}
_KANJI_NUM_RE = re.compile(r"[〇零一二三四五六七八九十百千]+")

# Initial minimal OCR-specific prefix error corrections applied strictly before ABR geocoding.
# Expand incrementally based on live ABR results against real OCR outputs.
_ADDRESS_OCR_PREFIX_FIXES: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^東京部(?=.{2,})"), "東京都"),
    (re.compile(r"^(?:大阪行|大坂府)(?=.{2,})"), "大阪府"),
    (re.compile(r"^京都行(?=.{2,})"), "京都府"),
)


def correct_address_ocr_errors(compact_addr: str) -> str:
    """Correct OCR-specific character misreads immediately before querying Digital Agency ABR.

    This hook isolates OCR noise repair from administrative boundary resolution so ABR receives
    cleaner input without reviving rule-based prefecture/municipality guessing.
    """
    s = compact_addr or ""
    if not s:
        return s
    for pattern, replacement in _ADDRESS_OCR_PREFIX_FIXES:
        s = pattern.sub(replacement, s)
    return s


def _kanji_to_int_str(token: str) -> str:
    """Convert Japanese kanji numeral token in a banchi string into Arabic digits."""
    if not token:
        return token
    # Positional notation when pure single digits without unit characters (e.g. 三五 -> 35, 一〇二 -> 102)
    if not any(u in token for u in _KANJI_UNITS):
        return "".join(str(_KANJI_DIGITS[ch]) for ch in token)

    total = 0
    current = 0
    for ch in token:
        if ch in _KANJI_DIGITS:
            current = _KANJI_DIGITS[ch]
        elif ch in _KANJI_UNITS:
            unit = _KANJI_UNITS[ch]
            total += (current if current != 0 else 1) * unit
            current = 0
    total += current
    return str(total)


@dataclass
class ParsedAddressParts:
    prefecture: str
    municipality: str
    town: str
    banchi: str


class AddressResolverProtocol(Protocol):
    """Swappable interface for Digital Agency ABR geocoder (or unit-test stub injection)."""

    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        ...


_DEFAULT_ABR_RESOLVER: Optional[AddressResolverProtocol] = None


def _get_default_resolver() -> AddressResolverProtocol:
    """Return the default live ABR REST resolver (no rule-based fallback)."""
    global _DEFAULT_ABR_RESOLVER
    if _DEFAULT_ABR_RESOLVER is None:
        from .abr_geocoder import AbrGeocoderResolver

        _DEFAULT_ABR_RESOLVER = AbrGeocoderResolver(mode="rest")
    return _DEFAULT_ABR_RESOLVER


def _normalize_banchi(banchi: str, for_key: bool = False) -> str:
    """Normalize dashes and kanji numbers strictly within the banchi part."""
    if not banchi:
        return ""
    b = banchi.translate(_BANCHI_DASH_TRANS)
    b = _KANJI_NUM_RE.sub(lambda m: _kanji_to_int_str(m.group(0)), b)
    if for_key:
        b = re.sub(r"(?:丁目|番地|番|号|の)", "-", b)
        b = re.sub(r"-{2,}", "-", b).strip("-")
    return b


def clean_address(
    raw_text: Optional[str],
    resolver: Optional[AddressResolverProtocol] = None,
    hint_prefecture: str = "",
) -> CleansedField:
    """Cleanse an address OCR string via OCR pre-correction -> ABR geocoder -> banchi normalization."""
    _ = hint_prefecture  # Retained in signature for caller compatibility; resolution uses strict ABR
    raw = "" if raw_text is None else str(raw_text)
    preprocessed = preprocess_common(raw)
    flags = []

    if not preprocessed:
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=["ADDR_NO_MUNICIPALITY", "ADDR_NO_NUMBER"],
            extra={
                "postal_code": None,
                "prefecture": "",
                "municipality": "",
                "town": "",
                "banchi": "",
                "abr_input": "",
                "ocr_corrected": False,
            },
        )

    # 1. Separate postal code cleanly
    postal_code: Optional[str] = None
    m_postal = _POSTAL_RE.search(preprocessed)
    body = preprocessed
    if m_postal:
        postal_code = f"{m_postal.group(1)}-{m_postal.group(2)}"
        body = (preprocessed[: m_postal.start()] + " " + preprocessed[m_postal.end() :]).strip()
    body = _POSTAL_ONLY_PREFIX_RE.sub("", body)

    # 2. Collapse spaces and apply OCR-specific pre-ABR correction hook
    compact_body = re.sub(r"\s+", "", body)
    abr_input = correct_address_ocr_errors(compact_body)

    # 3. Resolve strictly via ABR (or explicitly injected unit-test stub); no rule-based fallback
    active_resolver = resolver if resolver is not None else _get_default_resolver()
    parts = active_resolver.resolve(abr_input)

    banchi_clean = _normalize_banchi(parts.banchi, for_key=False)
    banchi_key = _normalize_banchi(parts.banchi, for_key=True)

    cleaned_text = f"{parts.prefecture}{parts.municipality}{parts.town}{banchi_clean}"

    variants = load_dictionary("variant_kanji.json").get("variants", {})
    key_raw = f"{parts.prefecture}{parts.municipality}{parts.town}{banchi_key}"
    entity_key = key_raw.translate(str.maketrans(variants)) if variants else key_raw

    if not parts.municipality:
        flags.append("ADDR_NO_MUNICIPALITY")
    if not re.search(r"\d", banchi_clean):
        flags.append("ADDR_NO_NUMBER")

    return CleansedField(
        raw_text=raw,
        cleaned_text=cleaned_text,
        entity_key=entity_key,
        confidence_flags=flags,
        extra={
            "postal_code": postal_code,
            "prefecture": parts.prefecture,
            "municipality": parts.municipality,
            "town": parts.town,
            "banchi": banchi_clean,
            "abr_input": abr_input,
            "ocr_corrected": abr_input != compact_body,
        },
    )
