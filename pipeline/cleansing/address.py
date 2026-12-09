# -*- coding: utf-8 -*-
"""Address cleansing, postal extraction, OCR pre-correction hook, and banchi kanji-digit conversion."""

from dataclasses import dataclass
import re
from typing import Any, Optional, Protocol, Tuple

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

_VALID_PREFS: Tuple[str, ...] = (
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
)

# Mathematically unique clipped prefecture suffixes across all 47 prefectures
# (excludes '京都' which collides with '京都市...').
_UNIQUE_CLIPPED_PREFS: Tuple[Tuple[str, str], ...] = tuple(
    sorted(
        {
            "海道": "北海道", "森県": "青森県", "手県": "岩手県", "形県": "山形県",
            "木県": "栃木県", "馬県": "群馬県", "玉県": "埼玉県", "葉県": "千葉県",
            "奈川県": "神奈川県", "潟県": "新潟県", "梨県": "山梨県", "野県": "長野県",
            "阜県": "岐阜県", "重県": "三重県", "井県": "福井県", "都府": "京都府",
            "阪府": "大阪府", "庫県": "兵庫県", "良県": "奈良県", "歌山県": "和歌山県",
            "取県": "鳥取県", "根県": "島根県", "口県": "山口県", "媛県": "愛媛県",
            "本県": "熊本県", "分県": "大分県", "児島県": "鹿児島県", "縄県": "沖縄県",
            "田県": "秋田県",
        }.items(),
        key=lambda kv: -len(kv[0]),
    )
)

# Clipped prefecture suffixes shared by multiple prefectures; strip when followed by intact municipality.
_AMBIG_CLIPPED_PREFS: Tuple[str, ...] = (
    "城県", "山県", "岡県", "島県", "崎県", "川県", "知県", "賀県",
)

_ISHIKAWA_IROHA_MARKERS: Tuple[str, ...] = (
    "石川県", "能美", "小松市", "加賀市", "白山市", "金沢市",
    "かほく市", "羽咋", "七尾市", "輪島市", "珠洲市",
)

_LEAD_AMT_DATE_NOISE_RE = re.compile(r"^[\d,.]+(?:R|令和)\d+/[0-9Il|]+/[0-9Il|]+")
_LEAD_LABEL_NOISE_RE = re.compile(r"^(?:主たる事務所の所在地|事務所の所在地|事務局?|所在地)[:：]?")
_LEAD_PUNCT_NOISE_RE = re.compile(r"^[,.;:、。・;~〜*＊'`]+")
_LEAD_STRAY_KANJI_PREF_RE = re.compile(r"^[一-龥]((?:東京都|北海道|(?:京都|大阪)府|[一-龥]{2,3}県).{2,})$")
_BLDG_PAREN_CORRUPT_RE = re.compile(r"ビ[)）][VＶ~〜1iIlレル]?")
_DIET_BLDG_1_RE = re.compile(r"^衆議院第一議員会館")
_DIET_BLDG_2_RE = re.compile(r"^衆議院第[二ニ]議員会館")
_DIET_BLDG_ANY_RE = re.compile(r"^衆議院第?議員会館")
_DIET_BLDG_UPPER_RE = re.compile(r"^参議院議員会館")
_PREF_CLIPPED_TO_RE = re.compile(r"^都(?!市|島区)[一-龥]{1,4}[区市町村]")
_INTACT_MUNI_HEAD_RE = re.compile(r"^[一-龥ぁ-んァ-ヶ]{1,7}[市区郡]")
_SINGLE_PREF_CHAR_RE = re.compile(r"^[府県](?!中市)[一-龥ぁ-んァ-ヶ]{1,7}[市区郡]")
_BANCHI_CHOME_MISREAD_RE = re.compile(r"(?<=[0-9一二三四五六七八九十])丁日")
_BANCHI_HYPHEN_TO_RE = re.compile(r"(?<=\d)[ー―−‐\-]ト(?=\d)")
_BANCHI_KANJI_TO_HYPHEN_RE = re.compile(r"(?<=[一-龥])ト(?=\d+[ー―−‐\-]\d)")
_BANCHI_DIGIT_TO_DIGIT_RE = re.compile(r"(?<=\d)ト(?=\d)")

_PREF_AND_MUNI_OCR_RULES: Tuple[Tuple[re.Pattern[str], Any], ...] = (
    # 4. Prefecture OCR character misreads
    (re.compile(r"^(?:東京部|東[凩尽]都)(?=.{2,})"), "東京都"),
    (re.compile(r"^(?:大阪行|大坂府)(?=.{2,})"), "大阪府"),
    (re.compile(r"^京都行(?=.{2,})"), "京都府"),
    (re.compile(r"^北海道市(?=(?:中央|北|東|白石|豊平|南|西|厚別|手稲|清田)区)"), "北海道札幌市"),
    # 6. Municipality / ward OCR misreads & unique 1-char clipped municipalities
    (re.compile(r"^(?:東京都)?(?:二代田区|代田区|十代出区|千代[日玉]区)"), "東京都千代田区"),
    (re.compile(r"(?<=千代田区)水田町"), "永田町"),
    (re.compile(r"^(?:東京都)?文頁区"), "東京都文京区"),
    (re.compile(r"^(?:東京都)?新宿正(?=[一-龥])"), "東京都新宿区"),
    (re.compile(r"^宿区(?=[一-龥])"), "東京都新宿区"),
    (re.compile(r"^黒区(?=[一-龥])"), "東京都目黒区"),
    (re.compile(r"^馬区(?=[一-龥])"), "東京都練馬区"),
    (re.compile(r"^並区(?=[一-龥])"), "東京都杉並区"),
    (re.compile(r"^古屋市(?=[一-龥])"), "愛知県名古屋市"),
    (re.compile(r"^葉市(?=[一-龥])"), "千葉県千葉市"),
    (re.compile(r"^幌市(?=[一-龥])"), "北海道札幌市"),
    (re.compile(r"^台市(?=[一-龥])"), "宮城県仙台市"),
    (re.compile(r"^浜市(?=(?:鶴見|神奈川|西|中|南|港南|保土ケ谷|保土ヶ谷|旭|磯子|金沢|港北|戸塚|緑|青葉|都筑|泉|栄)区)"), "神奈川県横浜市"),
    (re.compile(r"^阪市(?=[一-龥]{1,4}区)"), "大阪府大阪市"),
    (re.compile(r"^都市(?=(?:北|上京|左京|中京|東山|下京|南|右京|伏見|山科|西京)区)"), "京都府京都市"),
    (re.compile(r"^(神奈川県)?横浜行"), lambda m: (m.group(1) or "") + "横浜市"),
    (re.compile(r"(?<=横浜市)戸塚又"), "戸塚区"),
    (re.compile(r"^(広島県)?広島行(?=[中東南西]|安佐|安芸|佐伯)"), lambda m: (m.group(1) or "広島県") + "広島市"),
    (re.compile(r"^(徳島県)?徳島円(?=[^寺])"), "徳島県徳島市"),
    (re.compile(r"^(福井県)?福井テ(?=[一-龥])"), "福井県福井市"),
    (re.compile(r"^(山口県)?山口戸(?=[一-龥])"), "山口県山口市"),
    (re.compile(r"^(鳥取県)?取行(?=[一-龥])"), "鳥取県鳥取市"),
    (re.compile(r"^香川県頁かがわ(?:市|干)"), "香川県東かがわ市"),
    (re.compile(r"^(大阪府)?富[士王]林市"), "大阪府富田林市"),
)


def _strip_unbalanced_parens(s: str) -> str:
    """Remove only unmatched '(' or ')' while preserving balanced '(...)' pairs."""
    stack = []
    remove_idx = set()
    for i, ch in enumerate(s):
        if ch == "(":
            stack.append(i)
        elif ch == ")":
            if stack:
                stack.pop()
            else:
                remove_idx.add(i)
    remove_idx.update(stack)
    if not remove_idx:
        return s
    return "".join(ch for i, ch in enumerate(s) if i not in remove_idx)


def correct_address_ocr_errors(compact_addr: str) -> str:
    """Correct OCR-specific character misreads immediately before querying Digital Agency ABR.

    This hook isolates OCR noise repair from administrative boundary resolution so ABR receives
    cleaner input without reviving rule-based prefecture/municipality guessing.
    """
    s = compact_addr or ""
    if not s:
        return s

    # 1. Strip leading adjacent-column / label / punctuation / single-kanji noise
    s = _LEAD_AMT_DATE_NOISE_RE.sub("", s)
    s = _LEAD_LABEL_NOISE_RE.sub("", s)
    s = _LEAD_PUNCT_NOISE_RE.sub("", s)
    if not s.startswith(_VALID_PREFS):
        m_lead_pref = _LEAD_STRAY_KANJI_PREF_RE.match(s)
        if m_lead_pref and m_lead_pref.group(1).startswith(_VALID_PREFS):
            s = m_lead_pref.group(1)

    # 2. Repair building OCR corruptions and strip unbalanced parentheses / tildes that break ABR
    s = _BLDG_PAREN_CORRUPT_RE.sub("ビル", s)
    s = s.replace("ビノレ", "ビル")
    s = _strip_unbalanced_parens(s)
    s = s.replace("~", "")

    # 3. Expand Diet Members' Office Buildings shorthand
    if not any(p in s for p in ("東京都", "千代田区", "永田町")):
        if _DIET_BLDG_1_RE.match(s):
            s = "東京都千代田区永田町2-2-1" + s
        elif _DIET_BLDG_2_RE.match(s):
            s = "東京都千代田区永田町2-1-2" + s
        elif _DIET_BLDG_ANY_RE.match(s):
            s = "東京都千代田区永田町2丁目" + s
        elif _DIET_BLDG_UPPER_RE.match(s):
            s = "東京都千代田区永田町2-1-1" + s

    # 4 & 5. Prefecture OCR fixes & left-border clipped prefecture handling
    for idx in range(4):
        pattern, replacement = _PREF_AND_MUNI_OCR_RULES[idx]
        s = pattern.sub(replacement, s)

    if not s.startswith(_VALID_PREFS):
        replaced_pref = False
        for suf, full_pref in _UNIQUE_CLIPPED_PREFS:
            if s.startswith(suf) and len(s) >= len(suf) + 2:
                s = full_pref + s[len(suf) :]
                replaced_pref = True
                break
        if not replaced_pref:
            if _PREF_CLIPPED_TO_RE.match(s):
                s = "東京都" + s[1:]
            else:
                stripped_ambig = False
                for amb in _AMBIG_CLIPPED_PREFS:
                    if s.startswith(amb) and _INTACT_MUNI_HEAD_RE.match(s[len(amb) :]):
                        s = s[len(amb) :]
                        stripped_ambig = True
                        break
                if not stripped_ambig and _SINGLE_PREF_CHAR_RE.match(s):
                    s = s[1:]

    # 6. Municipality / ward OCR misreads & unique 1-char clipped municipalities
    for pattern, replacement in _PREF_AND_MUNI_OCR_RULES[4:]:
        s = pattern.sub(replacement, s)

    # 7. Banchi OCR misreads ('丁日' -> '丁目', '1-' -> 'ト' outside Ishikawa iroha chiban)
    s = _BANCHI_CHOME_MISREAD_RE.sub("丁目", s)
    s = _BANCHI_HYPHEN_TO_RE.sub("-1-", s)
    if not any(k in s for k in _ISHIKAWA_IROHA_MARKERS):
        s = _BANCHI_DIGIT_TO_DIGIT_RE.sub("-1-", s)
        s = _BANCHI_KANJI_TO_HYPHEN_RE.sub("1-", s)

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
    skip_reason = getattr(active_resolver, "last_skip_reason", None)
    if skip_reason:
        flags.append(f"ADDR_IRREGULAR_SKIPPED:{skip_reason}")

    if parts.prefecture or parts.municipality:
        banchi_clean = _normalize_banchi(parts.banchi, for_key=False)
        banchi_key = _normalize_banchi(parts.banchi, for_key=True)
    else:
        # Unresolved strings place full text in parts.banchi; skip kanji-to-digit conversion (e.g. 千葉 -> 1000葉)
        banchi_clean = parts.banchi
        banchi_key = parts.banchi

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
