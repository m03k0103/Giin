# -*- coding: utf-8 -*-
"""Address cleansing, postal extraction, swappable admin resolver, and banchi kanji-digit conversion."""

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
    """Swappable interface for external address dictionary or ABR geocoder integration."""

    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        ...


class DefaultAdminAddressResolver:
    """Built-in prefecture, designated-city, Tokyo-23-ward, nationwide municipality, and town/banchi splitter."""

    def __init__(self) -> None:
        areas = load_dictionary("admin_areas.json")
        self.prefectures = tuple(areas["prefectures"])
        self.designated_cities = dict(areas["designated_cities"])
        self.tokyo_23_wards = tuple(areas["tokyo_23_wards"])
        self.municipalities = dict(areas.get("municipalities") or {})
        self.ambiguous_municipalities = dict(areas.get("ambiguous_municipalities") or {})
        self.towns_unique = dict(areas.get("towns_unique") or {})

        self._muni_lengths = sorted({len(k) for k in self.municipalities}, reverse=True)
        self._ambig_lengths = sorted({len(k) for k in self.ambiguous_municipalities}, reverse=True)
        self._town_lengths = sorted({len(k) for k in self.towns_unique}, reverse=True)

        pref_alt = "|".join(re.escape(p) for p in self.prefectures)
        self._pref_re = re.compile(f"^({pref_alt})")

        city_alt = "|".join(re.escape(c) for c in sorted(self.designated_cities.keys(), key=len, reverse=True))
        self._designated_re = re.compile(f"^({city_alt})")

        ward_alt = "|".join(re.escape(w) for w in sorted(self.tokyo_23_wards, key=len, reverse=True))
        self._ward_re = re.compile(f"^({ward_alt})")

        # Municipality patterns following prefecture (which is already stripped above):
        # 1) Designated city + optional ward (e.g. 京都市西京区, 横浜市青葉区, 札幌市中央区)
        # 2) County + town/village (e.g. 邑楽郡大泉町, 北葛城郡広陵町, 天塩郡天塩町)
        # 3) Standard city/ward/town/village (allows '都/府/県' kanji inside city names like 宇都宮市, 防府市, 甲府市)
        self._muni_re = re.compile(
            f"^(?:"
            f"(?:(?:{city_alt})(?:[^市区町村]{{1,6}}?区)?)"
            f"|(?:[^郡市区町村]{{1,6}}?郡[^市区町村]{{1,8}}?[町村])"
            f"|(?:(?:四日市|廿日市|十日町|市川|市原|町田)[市町])"
            f"|(?:[^市区町村]{{1,10}}?[市区町村])"
            f")"
        )
        # Boundary where the banchi (street/building number) starts after town name
        self._banchi_start_re = re.compile(
            r"(?="
            r"\d"
            r"|(?:[〇零一二三四五六七八九十百千]+(?:丁目|番地|番(?!町)|号|[ー―−‐\-]|の(?=[〇零一二三四五六七八九十\d])))"
            r")"
        )

    @staticmethod
    def _lookup_prefix(s: str, table: dict, lengths: list) -> Tuple[str, Optional[object]]:
        slen = len(s)
        for ln in lengths:
            if ln <= slen:
                cand = s[:ln]
                if cand in table:
                    return cand, table[cand]
        return "", None

    def resolve(self, compact_addr: str, hint_prefecture: str = "") -> ParsedAddressParts:
        s = re.sub(r"^東京部(?=.{2,})", "東京都", compact_addr)
        s = re.sub(r"^(?:大阪行|大坂府)(?=.{2,})", "大阪府", s)
        s = re.sub(r"^京都行(?=.{2,})", "京都府", s)
        prefecture = ""
        m_pref = self._pref_re.match(s)
        if m_pref:
            prefecture = m_pref.group(1)
            s = s[len(prefecture) :]
        else:
            m_city = self._designated_re.match(s)
            if m_city:
                prefecture = self.designated_cities[m_city.group(1)]
            else:
                m_ward = self._ward_re.match(s)
                if m_ward:
                    prefecture = "東京都"
                else:
                    _km, pref_hit = self._lookup_prefix(s, self.municipalities, self._muni_lengths)
                    if isinstance(pref_hit, str) and pref_hit:
                        prefecture = pref_hit
                    else:
                        _ka, prefs_hit = self._lookup_prefix(s, self.ambiguous_municipalities, self._ambig_lengths)
                        if isinstance(prefs_hit, list) and hint_prefecture and hint_prefecture in prefs_hit:
                            prefecture = hint_prefecture
                        elif not _ka:
                            _kt, town_pref = self._lookup_prefix(s, self.towns_unique, self._town_lengths)
                            if isinstance(town_pref, str) and town_pref:
                                prefecture = town_pref

        municipality = ""
        m_muni = self._muni_re.match(s)
        muni_regex = m_muni.group(0) if m_muni else ""
        muni_dict, _ = self._lookup_prefix(s, self.municipalities, self._muni_lengths)
        if not muni_dict:
            muni_dict, _ = self._lookup_prefix(s, self.ambiguous_municipalities, self._ambig_lengths)
        if muni_dict and len(muni_dict) > len(muni_regex):
            municipality = muni_dict
        elif muni_regex:
            municipality = muni_regex
        elif not muni_dict:
            muni_town, _ = self._lookup_prefix(s, self.towns_unique, self._town_lengths)
            if muni_town:
                municipality = muni_town

        if municipality:
            s = s[len(municipality) :]

        # Split town vs banchi ONLY when municipality (or prefecture) was parsed; fallback otherwise
        m_split = self._banchi_start_re.search(s)
        if m_split:
            idx = m_split.start()
            town = s[:idx]
            banchi = s[idx:]
        else:
            town = s
            banchi = ""

        return ParsedAddressParts(
            prefecture=prefecture,
            municipality=municipality,
            town=town,
            banchi=banchi,
        )


_DEFAULT_RESOLVER: Optional[DefaultAdminAddressResolver] = None


def _get_default_resolver() -> DefaultAdminAddressResolver:
    global _DEFAULT_RESOLVER
    if _DEFAULT_RESOLVER is None:
        _DEFAULT_RESOLVER = DefaultAdminAddressResolver()
    return _DEFAULT_RESOLVER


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
    """Cleanse an address OCR string, split postal code & banchi, and flag anomalies."""
    raw = "" if raw_text is None else str(raw_text)
    preprocessed = preprocess_common(raw)
    flags = []

    if not preprocessed:
        return CleansedField(
            raw_text=raw,
            cleaned_text="",
            entity_key="",
            confidence_flags=["ADDR_NO_MUNICIPALITY", "ADDR_NO_NUMBER"],
            extra={"postal_code": None, "prefecture": "", "municipality": ""},
        )

    # 1. Separate postal code cleanly
    postal_code: Optional[str] = None
    m_postal = _POSTAL_RE.search(preprocessed)
    body = preprocessed
    if m_postal:
        postal_code = f"{m_postal.group(1)}-{m_postal.group(2)}"
        body = (preprocessed[: m_postal.start()] + " " + preprocessed[m_postal.end() :]).strip()
    body = _POSTAL_ONLY_PREFIX_RE.sub("", body)

    # Collapse internal spaces in Japanese address strings and normalize small variant ケ/ヶ
    compact_body = re.sub(r"\s+", "", body)

    active_resolver = resolver or _get_default_resolver()
    if hint_prefecture and isinstance(active_resolver, DefaultAdminAddressResolver):
        parts = active_resolver.resolve(compact_body, hint_prefecture=hint_prefecture)
    else:
        parts = active_resolver.resolve(compact_body)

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
        },
    )
