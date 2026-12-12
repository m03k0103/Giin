# -*- coding: utf-8 -*-
"""Multi-stage structural token guards and attribute cross-checking for Entity Resolution (CR-ER-01)."""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import unicodedata

from ..cleansing.address import _normalize_banchi, correct_address_ocr_errors
from ..cleansing.name import clean_name
from ..cleansing.preprocess import preprocess_common

_PREFECTURES: Tuple[str, ...] = (
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
)

# Longest-first profession/industry tokens so '歯科医師' is matched before '医師'
_PROFESSION_TOKENS: Tuple[str, ...] = (
    "社会保険労務士", "土地家屋調査士", "柔道整復師", "理学療法士",
    "公認会計士", "歯科医師", "行政書士", "司法書士", "看護師",
    "建築士", "税理士", "会計士", "薬剤師", "獣医師", "弁護士",
    "医師", "看護", "介護",
)

# Canonical corporate form categories (long forms and abbreviations map to same canonical type)
_CORP_TYPE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("kabushiki", re.compile(r"(?:株式会社|\(株\)|㈱)")),
    ("yugen", re.compile(r"(?:有限会社|\(有\)|㈲)")),
    ("godo", re.compile(r"(?:合同会社|\(同\))")),
    ("kyodo", re.compile(r"協同組合")),
    ("zaidan", re.compile(r"(?:一般財団法人|公益財団法人|財団法人|\(一財\)|\(公財\))")),
    ("shadan", re.compile(r"(?:一般社団法人|公益社団法人|社団法人|\(一社\)|\(公社\))")),
    ("npo", re.compile(r"(?:特定非営利活動法人|NPO法人)")),
    ("iryo", re.compile(r"医療法人")),
    ("gakko", re.compile(r"学校法人")),
    ("shukyo", re.compile(r"宗教法人")),
    ("rodo", re.compile(r"労働組合")),
)

_KOENKAI_SUFFIX_RE = re.compile(r"(?:後援会|を励ます会|を囲む会|を支える会|応援団|の会)$")

# Municipality tokens (require non-prefecture suffix match; strip electoral district / branch terms first)
_MUNI_RE = re.compile(r"([一-龥ぁ-んァ-ヶ]{1,8}?[市区町村郡])")
_ELECTORAL_DISTRICT_TERM_RE = re.compile(
    r"(?:第?\s*[0-9一二三四五六七八九十]+\s*(?:選挙)?区|比例(?:代表)?区|選挙区|特別区|ブロック)"
)

# District / branch number patterns (Arabic or Kanji numerals attached to 区/支部/第...)
_KANJI_DIGIT_MAP = {
    "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
    "六": "6", "七": "7", "八": "8", "九": "9", "〇": "0",
}
_DISTRICT_NUM_RE = re.compile(
    r"(?:第\s*([0-9一二三四五六七八九十]+)\s*(?:区|選挙区|支部|ブロック)?|([0-9一二三四五六七八九十]+)\s*(?:区|支部))"
)


def _norm_for_guard(name: str) -> str:
    s = unicodedata.normalize("NFKC", str(name or ""))
    return re.sub(r"[\s\u3000・･]+", "", s).strip()


def _extract_prefectures(s: str) -> Set[str]:
    return {p for p in _PREFECTURES if p in s}


def _extract_municipalities(s: str) -> Set[str]:
    # Strip full prefecture names and electoral district phrases ('第4選挙区', '比例区' etc.) first
    stripped = _ELECTORAL_DISTRICT_TERM_RE.sub(" ", s)
    for p in _PREFECTURES:
        stripped = stripped.replace(p, " ")
    hits: Set[str] = set()
    for m in _MUNI_RE.finditer(stripped):
        tok = m.group(1)
        if tok in ("地区", "市区", "町村", "市町村", "選挙区", "特別区", "全区", "比例区", "支部"):
            continue
        if tok.endswith(("選挙区", "比例区")) or tok.startswith("第"):
            continue
        hits.add(tok)
    return hits


def _extract_admin_levels(s: str, prefs: Set[str], munis: Set[str]) -> Set[str]:
    levels: Set[str] = set()
    if prefs or re.search(r"[一-龥]{2,3}[都道府県](?:支部|連盟|協会|本部|連合会|協議会|医師|歯科|薬剤|看護|税理|建築|宅建)", s):
        levels.add("pref")
    if munis:
        levels.add("muni")
    return levels


def _extract_professions(s: str) -> Set[str]:
    found: Set[str] = set()
    masked = s
    for tok in _PROFESSION_TOKENS:
        if tok in masked:
            found.add(tok)
            masked = masked.replace(tok, " ")
    return found


def _kanji_num_to_ascii(tok: str) -> str:
    if tok.isdigit():
        return str(int(tok))
    if tok == "十":
        return "10"
    if len(tok) == 2 and tok.startswith("十") and tok[1] in _KANJI_DIGIT_MAP:
        return "1" + _KANJI_DIGIT_MAP[tok[1]]
    if len(tok) == 2 and tok[0] in _KANJI_DIGIT_MAP and tok.endswith("十"):
        return _KANJI_DIGIT_MAP[tok[0]] + "0"
    if len(tok) == 3 and tok[1] == "十" and tok[0] in _KANJI_DIGIT_MAP and tok[2] in _KANJI_DIGIT_MAP:
        return _KANJI_DIGIT_MAP[tok[0]] + _KANJI_DIGIT_MAP[tok[2]]
    mapped = "".join(_KANJI_DIGIT_MAP.get(ch, ch) for ch in tok)
    return str(int(mapped)) if mapped.isdigit() else mapped


def _extract_district_numbers(s: str) -> Set[str]:
    nums: Set[str] = set()
    for m in _DISTRICT_NUM_RE.finditer(s):
        raw_num = m.group(1) or m.group(2)
        if raw_num:
            nums.add(_kanji_num_to_ascii(raw_num))
    return nums


def _extract_corp_types(s: str) -> Set[str]:
    found: Set[str] = set()
    for code, pat in _CORP_TYPE_PATTERNS:
        if pat.search(s):
            found.add(code)
    return found


def check_structural_conflict(name_a: str, name_b: str) -> Optional[str]:
    """Return a conflict reason code if name_a and name_b denote structurally distinct entities, else None."""
    sa = _norm_for_guard(name_a)
    sb = _norm_for_guard(name_b)
    if not sa or not sb:
        return "empty_name"

    # 1. Explicit prefecture mismatch
    prefs_a = _extract_prefectures(sa)
    prefs_b = _extract_prefectures(sb)
    if prefs_a and prefs_b and prefs_a != prefs_b:
        return "prefecture_mismatch"

    # 2. Municipality / admin-level mismatch (e.g., '県' vs '市', '札幌市' vs '旭川市')
    munis_a = _extract_municipalities(sa)
    munis_b = _extract_municipalities(sb)
    if munis_a and munis_b and munis_a != munis_b:
        return "admin_level_mismatch"
    levels_a = _extract_admin_levels(sa, prefs_a, munis_a)
    levels_b = _extract_admin_levels(sb, prefs_b, munis_b)
    if levels_a and levels_b and levels_a != levels_b:
        return "admin_level_mismatch"

    # 3. Profession / industry mismatch (e.g., '医師連盟' vs '歯科医師連盟')
    profs_a = _extract_professions(sa)
    profs_b = _extract_professions(sb)
    if (profs_a or profs_b) and profs_a != profs_b:
        return "profession_mismatch"

    # 4. Chamber mismatch ('参議院' vs '衆議院' or one-sided chamber qualifier)
    has_upper_a = "参議院" in sa
    has_upper_b = "参議院" in sb
    has_lower_a = "衆議院" in sa
    has_lower_b = "衆議院" in sb
    if (has_upper_a != has_upper_b) or (has_lower_a != has_lower_b):
        return "chamber_mismatch"

    # 5. Electoral district / branch number mismatch (e.g., '第一区' vs '第二区')
    dnums_a = _extract_district_numbers(sa)
    dnums_b = _extract_district_numbers(sb)
    if (dnums_a or dnums_b) and dnums_a != dnums_b:
        return "district_number_mismatch"

    # 6. Corporate legal entity form mismatch (e.g., 株式会社 vs 有限会社)
    ctypes_a = _extract_corp_types(sa)
    ctypes_b = _extract_corp_types(sb)
    if ctypes_a and ctypes_b and ctypes_a != ctypes_b:
        return "corp_type_mismatch"

    # 7. Koenkai / support-group core person mismatch
    if _KOENKAI_SUFFIX_RE.search(sa) and _KOENKAI_SUFFIX_RE.search(sb):
        core_a = _KOENKAI_SUFFIX_RE.sub("", sa)
        core_b = _KOENKAI_SUFFIX_RE.sub("", sb)
        if core_a and core_b:
            ratio = difflib.SequenceMatcher(None, core_a, core_b).ratio()
            if ratio < 0.70:
                return "koenkai_person_mismatch"

    return None


def _norm_person_or_rep(val: str) -> str:
    s = unicodedata.normalize("NFKC", str(val or ""))
    return re.sub(r"[\s\u3000・･]+", "", s).strip()


def _norm_address_for_match(addr: str) -> str:
    raw = str(addr or "").strip()
    if not raw:
        return ""
    s = preprocess_common(raw)
    s = re.sub(r"^〒?\s*\d{3}\s*[-ー―−‐－]\s*\d{4}\s*", "", s)
    s = re.sub(r"\s+", "", s)
    s = correct_address_ocr_errors(s)
    # Normalize kanji/chome-banchi-go part offline without requiring external ABR server
    m_num = re.search(r"[0-9一二三四五六七八九十百千]", s)
    if m_num:
        prefix = s[: m_num.start()]
        banchi = _normalize_banchi(s[m_num.start() :], for_key=True)
        return (prefix + banchi).strip()
    return s.strip()


def compute_attribute_evidence(
    rec_a: Dict[str, Any],
    rec_b: Dict[str, Any],
    nta_index: Any = None,
) -> Dict[str, Any]:
    """Compute cross-check evidence (address, representative name, NTA corporate number) and priority rank."""
    tags: List[str] = []

    corp_a = str(rec_a.get("corporate_number") or "").strip()
    corp_b = str(rec_b.get("corporate_number") or "").strip()
    name_a = str(rec_a.get("canonical_name") or "")
    name_b = str(rec_b.get("canonical_name") or "")
    pref_a = str(rec_a.get("prefecture") or "").strip()
    pref_b = str(rec_b.get("prefecture") or "").strip()
    addr_a = str(rec_a.get("address") or "").strip()
    addr_b = str(rec_b.get("address") or "").strip()
    rep_a = str(rec_a.get("representative_name") or "").strip()
    rep_b = str(rec_b.get("representative_name") or "").strip()

    if nta_index is not None:
        if not corp_a and name_a:
            try:
                corp_a = str(nta_index.resolve_corporate_number(name_a, pref_a, addr_a) or "").strip()
            except Exception:
                pass
        if not corp_b and name_b:
            try:
                corp_b = str(nta_index.resolve_corporate_number(name_b, pref_b, addr_b) or "").strip()
            except Exception:
                pass

    corp_no_match = bool(corp_a and corp_b and corp_a == corp_b)
    corp_no_conflict = bool(corp_a and corp_b and corp_a != corp_b)
    if corp_no_match:
        tags.append("corp_no_match")
    elif corp_no_conflict:
        tags.append("corp_no_conflict")
    elif corp_a or corp_b:
        tags.append("nta_single_hit")

    na = _norm_address_for_match(addr_a)
    nb = _norm_address_for_match(addr_b)
    # Require digit in normalized address to avoid prefecture-only false matches
    address_exact_match = bool(na and nb and na == nb and re.search(r"\d", na))
    if address_exact_match:
        tags.append("address_exact_match")

    ra = _norm_person_or_rep(rep_a)
    rb = _norm_person_or_rep(rep_b)
    rep_name_match = bool(ra and rb and ra == rb)
    if rep_name_match:
        tags.append("rep_name_match")

    ekey_a = clean_name(name_a).entity_key
    ekey_b = clean_name(name_b).entity_key
    if ekey_a and ekey_b and ekey_a == ekey_b:
        tags.append("entity_key_match")

    cos_sim = float(rec_a.get("_pair_cos_sim") or rec_b.get("_pair_cos_sim") or 0.0)
    difflib_ratio = float(rec_a.get("_pair_difflib") or rec_b.get("_pair_difflib") or 0.0)

    if corp_no_match or address_exact_match:
        rank = "A"
    elif rep_name_match or (cos_sim >= 0.96 and difflib_ratio >= 0.75) or (not corp_no_conflict and "nta_single_hit" in tags):
        rank = "B"
    else:
        rank = "C"

    return {
        "corp_no_a": corp_a,
        "corp_no_b": corp_b,
        "corp_no_match": corp_no_match,
        "corp_no_conflict": corp_no_conflict,
        "address_exact_match": address_exact_match,
        "rep_name_match": rep_name_match,
        "evidence_tags": "|".join(tags) if tags else "embedding_only",
        "priority_rank": rank,
    }
