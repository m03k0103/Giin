# -*- coding: utf-8 -*-
"""
pipeline/org_matching.py - 政治団体区分判定・収支検証ステータス・国会議員候補照合・エンティティ補助解決
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import unicodedata

from giin import member_name_db as mndb

from .cleansing.name import clean_name, strip_ocr_edge_symbols
from .domain import (
    CORP_RECIPIENT_RE,
    PARTY_MATCH_RULES,
    POLITICAL_RECIPIENT_RE,
    REPO_ROOT,
    infer_party_from_text,
    strip_pdf_noise,
)

LOCAL_GOV_KEYWORDS: Tuple[str, ...] = (
    "都道府県知事", "知事", "都道府県議会", "県議会", "府議会", "都議会", "道議会",
    "県議", "府議", "都議", "道議", "市議会", "区議会", "町議会", "村議会",
    "市議", "区議", "町議", "村議", "市長", "区長", "町長", "村長",
)

_PART_SUFFIX_RE = re.compile(
    r"(?:[（(]\s*[０-９\d]+\s*[／/_]\s*[０-９\d]+\s*[）)]"
    r"|[（(]その\s*[０-９\d]+[）)]"
    r"|〔[^〕]*(?:収入|支出|表紙|総括)[^〕]*〕)\s*$"
)
_STAGING_ID_SUFFIX_RE = re.compile(r"__\d+$")
_PREF_PREFIX_SPLIT_RE = re.compile(
    r"^\d{4}_(?:北海道|青森県|岩手県|宮城県|秋田県|山形県|福島県|茨城県|栃木県|群馬県|埼玉県|千葉県|東京都|神奈川県|"
    r"新潟県|富山県|石川県|福井県|山梨県|長野県|岐阜県|静岡県|愛知県|三重県|滋賀県|京都府|大阪府|兵庫県|奈良県|和歌山県|"
    r"鳥取県|島根県|岡山県|広島県|山口県|徳島県|香川県|愛媛県|高知県|福岡県|佐賀県|長崎県|熊本県|大分県|宮崎県|鹿児島県|沖縄県|総務省)_"
)
_LEADING_MUNI_CODE_RE = re.compile(r"^\d{3,5}_(?=\S)")
_DUPLICATE_LATIN_UNDERSCORE_RE = re.compile(r"^([a-zA-Z0-9]+)_\1$")
_TRAILING_PDF_CODE_RES: Tuple[re.Pattern[str], ...] = (
    re.compile(r"_\d+teiki\d+(?:_\d+)?$", re.IGNORECASE),
    re.compile(r"_r\d+-\d+$", re.IGNORECASE),
    re.compile(r"_file_\d+(?:_\d+)?$", re.IGNORECASE),
    re.compile(r"_\d+-r\d+-[0-9a-zA-Z]+$", re.IGNORECASE),
    re.compile(r"_(?=[0-9a-zA-Z]*\d)[0-9a-zA-Z]{4,}(?:_\d+)?$"),
    re.compile(r"_unnamed$", re.IGNORECASE),
    re.compile(r"_\d{1,3}$"),
    re.compile(r"[（(]\d{5,6}[）)]\s*$"),
)
_TRAILING_OITA_MARKER_RE = re.compile(r"[（(]資[）)]\s*$")
_JP_CHAR_CLS = r"\u3005\u3006\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff\u4e00-\u9fff"
_JP_OCR_SPACE_RE_1 = re.compile(rf"(?<=[{_JP_CHAR_CLS}0-9])[\s\u3000]+(?=[{_JP_CHAR_CLS}])")
_JP_OCR_SPACE_RE_2 = re.compile(r"(?<=第)[\s\u3000]+(?=\d)")
_OCR_PARTY_KAKU_RE = re.compile(
    r"(自由民主|立憲民主|国民民主|日本共産|社会民主|公明|参政|日本保守|自民|社民)覚"
)
_OCR_SENKYOKU_TYPO_RE = re.compile(r"選挙[又団]")
_OCR_FU_TYPO_RE = re.compile(r"(京都|大阪)付")
_OLD_KANJI_TRANS = str.maketrans({
    "奧": "奥", "黑": "黒", "靑": "青", "戶": "戸", "齒": "歯",
    "澤": "沢", "濱": "浜", "櫻": "桜", "淺": "浅", "德": "徳",
    "國": "国", "學": "学", "齊": "斉", "齋": "斎", "廣": "広",
    "餘": "余", "吳": "呉", "產": "産", "藏": "蔵", "ヶ": "ケ", "ヵ": "カ",
})
_KANSUJI_OCR_1_RE = re.compile(r"([二三四五六七八九])一([一二三四五六七八九])")
_KANSUJI_OCR_2_RE = re.compile(r"第一([二三四五六七八九])(?=(?:選挙|区|支|総|比))")
_KANSUJI_OCR_3_RE = re.compile(r"第([二三四五六七八九])([一二三四五六七八九])(?=(?:選挙|区|支|総|比))")
_KANSUJI_OCR_4_RE = re.compile(r"第([二三四五六七八九])一(?=(?:支部|総支部))")
_RECONCILE_NOISE_RE = re.compile(r"[\s\u3000\u200b\u200c\u200d\ufeff、,\.。・\*」\)）\(（!]+")
_RECONCILE_SENKYOKU_RE = re.compile(r"(?:選挙|連挙|選拳|選局|陸挙)(?=(?:区|支|総))")


def normalize_compact_text(text: str) -> str:
    """NFKC 正規化の上、空白文字を除去した文字列を返す。"""
    return re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", text or ""))


def build_unambiguous_member_tokens(member_db: Dict[str, Any], min_len: int = 3) -> Dict[str, str]:
    """member_name_db.json から曖昧性のない国会議員トークン（氏名・ふりがな・異体字・通称）を構築する。"""
    token_hits: Dict[str, Set[str]] = {}
    for mem in member_db.get("members") or []:
        mid = str(mem.get("id") or "").strip()
        if not mid:
            continue
        candidates = (
            [mem.get("normalized_name", ""), mem.get("official_name", ""), mem.get("normalized_furigana", "")]
            + list(mem.get("aliases") or [])
            + list(mem.get("variant_names") or [])
        )
        for cand in candidates:
            compact = normalize_compact_text(cand)
            if len(compact) >= min_len:
                token_hits.setdefault(compact, set()).add(mid)
    return {tok: next(iter(mids)) for tok, mids in token_hits.items() if len(mids) == 1}


def match_org_name_member_hint(org_name: str, unambig_tokens: Dict[str, str]) -> Optional[Tuple[str, str]]:
    """
    団体名に含まれる最長の一意議員トークン `(token, diet_member_id)` を返す。
    短い表記が別人物フルネームの部分文字列になるケースを避けるため最長一致を優先し、
    直後が一般接尾辞でない 1 文字漢字名連結を抑制する。
    """
    compact_org = normalize_compact_text(org_name)
    if not compact_org:
        return None
    sorted_tokens = sorted(unambig_tokens.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    for tok, mid in sorted_tokens:
        idx = compact_org.find(tok)
        if idx < 0:
            continue
        after_idx = idx + len(tok)
        if len(tok) <= 3 and after_idx < len(compact_org):
            next_ch = compact_org[after_idx]
            if re.match(r"^[\u4e00-\u9fff]$", next_ch):
                tail = compact_org[after_idx + 1 :]
                if any(tail.startswith(sfx) for sfx in ("後援会", "事務所", "応援", "と歩む", "を支える", "君", "先生")):
                    continue
        return tok, mid
    return None


_OVERRIDE_OPTIONAL_BREAKDOWN_COLS: Tuple[str, ...] = (
    "dues_amount",
    "donation_individual",
    "donation_corp",
    "donation_political_org",
    "donation_anonymous",
    "donation_subtotal",
    "donation_total",
    "business_income_total",
    "loan_income_total",
    "grant_income_total",
    "other_income_total",
    "ordinary_expense_total",
    "political_expense_total",
)


def load_seijishikin_overrides_map(overrides_dir: Optional[str] = None) -> Dict[Tuple[str, str], Dict[str, Optional[int]]]:
    """手動確認済みの収支総括 5 項目（＋任意の内訳列）オーバーライドを (fiscal_year_tag, key) で読み込む。"""
    target_dir = Path(overrides_dir) if overrides_dir else REPO_ROOT / "seijishikin_overrides"
    out: Dict[Tuple[str, str], Dict[str, Optional[int]]] = {}
    if not target_dir.exists():
        return out
    for jpath in sorted(target_dir.glob("*.json")):
        try:
            stem_u = jpath.stem.upper()
            fy_tag = "R6" if ("SS2025" in stem_u or stem_u.startswith("R6")) else ("R7" if ("SS2026" in stem_u or stem_u.startswith("R7")) else "")
            obj = json.loads(jpath.read_text(encoding="utf-8"))
            if not isinstance(obj, dict):
                continue
            for pdf_key, entry in obj.items():
                if not isinstance(entry, dict):
                    continue
                if any(
                    entry.get(k) is None
                    for k in ("carried_over_prev", "income_current_year", "income_total", "expenditure_total", "carried_over_next")
                ):
                    continue
                payload: Dict[str, Optional[int]] = {
                    "carry_over_prev": int(entry["carried_over_prev"]),
                    "income_current_year": int(entry["income_current_year"]),
                    "total_income": int(entry["income_total"]),
                    "total_expense": int(entry["expenditure_total"]),
                    "carry_over_next": int(entry["carried_over_next"]),
                }
                for opt_col in _OVERRIDE_OPTIONAL_BREAKDOWN_COLS:
                    if opt_col in entry:
                        payload[opt_col] = int(entry[opt_col]) if entry[opt_col] is not None else 0
                norm_key = Path(str(pdf_key)).name
                out[(fy_tag, norm_key)] = payload
                if entry.get("report_uid") is not None:
                    out[(fy_tag, f"uid:{int(entry['report_uid'])}")] = payload
        except Exception:
            continue
    return out


_load_seijishikin_overrides_map = load_seijishikin_overrides_map


def strip_benchmark_suffix_filename(pdf_name: Optional[str]) -> str:
    s = Path(str(pdf_name or "")).name
    if not s:
        return ""
    stem = re.sub(r"__\d+$", "", Path(s).stem)
    return f"{stem}{Path(s).suffix}"


_strip_benchmark_suffix_filename = strip_benchmark_suffix_filename


def clean_listed_org_name(raw_name: Optional[str]) -> str:
    """ファイル名接頭辞・自治体連番・末尾PDFコード・分冊/PDF容量表記を除いた正規団体名を返す。"""
    s = unicodedata.normalize("NFKC", str(raw_name or "")).strip()
    if not s:
        return ""
    s = _STAGING_ID_SUFFIX_RE.sub("", s).strip()
    s = _PREF_PREFIX_SPLIT_RE.sub("", s).strip()
    s = _LEADING_MUNI_CODE_RE.sub("", s).strip()
    s = strip_pdf_noise(s)
    dup_m = _DUPLICATE_LATIN_UNDERSCORE_RE.match(s)
    if dup_m:
        s = dup_m.group(1)
    for _ in range(4):
        prev = s
        s = _PART_SUFFIX_RE.sub("", s).strip()
        for pat in _TRAILING_PDF_CODE_RES:
            cand = pat.sub("", s).strip()
            if cand:
                s = cand
        cand_oita = _TRAILING_OITA_MARKER_RE.sub("", s).strip()
        if cand_oita:
            s = cand_oita
        if s == prev:
            break
    return re.sub(r"\s+", " ", s).strip()


_clean_listed_org_name = clean_listed_org_name


def strip_japanese_ocr_spaces(text: Optional[str]) -> str:
    """日本語文字間や「第 1」等に混入した OCR 分断空白のみを除去する（英単語間の空白は保持）。"""
    s = unicodedata.normalize("NFKC", str(text or "")).strip()
    if not s:
        return ""
    # Apply twice to collapse single-char runs like "選 挙 区"
    s = _JP_OCR_SPACE_RE_1.sub("", s)
    s = _JP_OCR_SPACE_RE_1.sub("", s)
    s = _JP_OCR_SPACE_RE_2.sub("", s)
    return re.sub(r"[\s\u3000]+", " ", s).strip()


def normalize_political_org_ocr_name(text: Optional[str]) -> str:
    """相手先政治団体名の OCR 空白・前後記号・代表的な誤読文字（覚→党・自臼→自由・連合金→連合会・選挙又/団→選挙区等）を補正する。"""
    s = strip_japanese_ocr_spaces(text)
    if not s:
        return ""
    s = strip_ocr_edge_symbols(s)
    if not s:
        return ""
    s = s.replace("自臼民主党", "自由民主党")
    s = s.replace("目田民主", "自由民主")
    s = s.replace("目田氏王", "自由民主")
    s = s.replace("總支部", "総支部")
    s = s.replace("總連合", "総連合")
    s = s.replace("連合金", "連合会")
    s = s.replace("政覚", "政党")
    s = s.replace("共產党", "共産党")
    s = _OCR_PARTY_KAKU_RE.sub(r"\1党", s)
    s = _OCR_SENKYOKU_TYPO_RE.sub("選挙区", s)
    s = _OCR_FU_TYPO_RE.sub(r"\1府", s)
    return s


def build_political_org_reconcile_key(text: Optional[str]) -> str:
    """名寄せ照合用に OCR 誤読・旧字体・漢数字 OCR 誤読（「二一八」→「二十八」等）・句読点ノイズを正規化したキーを返す。"""
    s = normalize_political_org_ocr_name(text)
    if not s:
        return ""
    s = s.translate(_OLD_KANJI_TRANS)
    s = _KANSUJI_OCR_1_RE.sub(r"\1十\2", s)
    s = _KANSUJI_OCR_2_RE.sub(r"第十\1", s)
    s = _KANSUJI_OCR_3_RE.sub(r"第\1十\2", s)
    s = _KANSUJI_OCR_4_RE.sub(r"第\1十", s)
    s = _RECONCILE_NOISE_RE.sub("", s)
    s = _RECONCILE_SENKYOKU_RE.sub("選挙区", s)
    s = s.replace("選挙区区", "選挙区")
    s = s.replace("参議員", "参議院")
    s = s.replace("総支部連合金", "総支部連合会")
    s = s.replace("支部連合金", "支部連合会")
    s = s.replace("支部連支部連合会", "支部連合会")
    return s


_BRANCH_SUFFIXES: Tuple[str, ...] = ("支部", "総支部", "支部連合会", "都道府県委員会", "地区委員会", "都委員会", "府委員会", "県委員会", "道委員会")


def infer_org_classification(
    cover_row: Optional[Dict[str, Any]],
    org_name: str = "",
    has_politician_link: bool = False,
    is_party_hq: bool = False,
    mic_registry: Optional[Dict[str, Any]] = None,
) -> Tuple[str, int, int, str]:
    """MECE 4区分 (`org_category`) と直交2属性 (`is_fund_management_org`, `is_diet_member_related_org`, `law_clause`) を判定する。

    総務省公式政治団体名簿 (`mic_registry`) を最優先の正本とし、表紙チェック誤読による
    「政党」「政治資金団体」への誤分類を防止する。
    """
    from .mic_registry import CLAUSE_ORDER, merge_clause_strings, normalize_registry_name

    norm_name = normalize_registry_name(org_name)

    # 1. Clause merge (MIC registry + cover row)
    cover_clauses: List[str] = []
    if cover_row:
        if cover_row.get("is_diet_clause_1") == 1:
            cover_clauses.append("1号")
        if cover_row.get("is_diet_clause_2") == 1:
            cover_clauses.append("2号")
        if cover_row.get("is_diet_clause_3") == 1:
            cover_clauses.append("3号")
        if cover_row.get("is_diet_deemed") == 1:
            cover_clauses.append("みなし1号")

    reg_parties = mic_registry.get("parties", frozenset()) if mic_registry else frozenset()
    reg_fund_orgs = mic_registry.get("political_fund_orgs", frozenset()) if mic_registry else frozenset()
    reg_branches = mic_registry.get("party_branches", frozenset()) if mic_registry else frozenset()
    reg_other_orgs = mic_registry.get("other_orgs", {}) if mic_registry else {}
    reg_fm_orgs = mic_registry.get("fund_mgmt_orgs", frozenset()) if mic_registry else frozenset()
    reg_diet_orgs = mic_registry.get("diet_related_orgs", {}) if mic_registry else {}

    mic_clause = str(reg_diet_orgs.get(norm_name, "") or "") if norm_name in reg_diet_orgs else ""
    law_clause = merge_clause_strings(mic_clause, "・".join(cover_clauses))

    # 2. Orthogonal attribute: 資金管理団体 (0 or 1)
    is_fm = 0
    if norm_name and (
        norm_name in reg_fm_orgs
        or int((reg_other_orgs.get(norm_name) or {}).get("is_fund_mgmt", 0)) == 1
    ):
        is_fm = 1
    elif cover_row and (
        cover_row.get("is_fund_mgmt_org") == 1
        or bool(str(cover_row.get("fund_mgmt_notifier_name") or "").strip())
    ):
        is_fm = 1

    # 3. Orthogonal attribute: 国会議員関係政治団体 (0 or 1)
    has_cover_diet = bool(
        cover_row
        and (
            cover_clauses
            or str(cover_row.get("diet_candidate_name") or "").strip()
            or str(cover_row.get("diet_candidates_json") or "").strip()
        )
    )
    is_diet = 1 if (law_clause or (norm_name in reg_diet_orgs) or has_cover_diet or has_politician_link) else 0

    # 4. MECE 4-way org_category (政党 / 政党の支部 / 政治資金団体 / その他の政治団体)
    # Match reg_parties without stripping parenthetical distinguishers (prevents e.g. 日本保守党(石濱 哲信) -> 政党)
    exact_party_key = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", org_name or ""))
    if is_party_hq or (exact_party_key and exact_party_key in reg_parties):
        return "政党", is_fm, is_diet, law_clause
    if norm_name and norm_name in reg_fund_orgs:
        return "政治資金団体", is_fm, is_diet, law_clause

    in_mic_other = bool(norm_name and norm_name in reg_other_orgs)
    if norm_name and norm_name in reg_branches:
        return "政党の支部", is_fm, is_diet, law_clause
    if not in_mic_other:
        comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", org_name or ""))
        has_party_kw = any(kw in comp for _, kws in PARTY_MATCH_RULES for kw in kws)
        if cover_row and cover_row.get("is_cat_party_branch") == 1:
            return "政党の支部", is_fm, is_diet, law_clause
        if has_party_kw and (comp.endswith(_BRANCH_SUFFIXES) or ("支部" in comp and not comp.endswith(("後援会", "の会")))):
            return "政党の支部", is_fm, is_diet, law_clause

    return "その他の政治団体", is_fm, is_diet, law_clause


def infer_org_category_and_clause(
    cover_row: Optional[Dict[str, Any]],
    org_name: str = "",
    has_politician_link: bool = False,
    is_party_hq: bool = False,
    mic_registry: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Optional[str]]:
    """Backward-compatible wrapper returning (MECE org_category, law_clause or None)."""
    cat, _is_fm, _is_diet, law_clause = infer_org_classification(
        cover_row,
        org_name=org_name,
        has_politician_link=has_politician_link,
        is_party_hq=is_party_hq,
        mic_registry=mic_registry,
    )
    return cat, (law_clause or None)


def compute_report_verified_status(summary_row: Dict[str, Any]) -> str:
    prev_co = summary_row.get("carry_over_prev")
    cur_inc = summary_row.get("income_current_year")
    tot_inc = summary_row.get("total_income")
    tot_exp = summary_row.get("total_expense")
    next_co = summary_row.get("carry_over_next")

    f2_flags = str(summary_row.get("form02_consistency_flags") or "")
    has_bad_flag = any(
        tag in f2_flags
        for tag in ("SUMMARY_INCOME_MISMATCH", "SUMMARY_CARRYOVER_MISMATCH", "SUSPICIOUS_MULTI_ZERO")
    )
    all5_present = all(v is not None for v in (prev_co, cur_inc, tot_inc, tot_exp, next_co))
    if all5_present and not has_bad_flag:
        if int(prev_co) + int(cur_inc) == int(tot_inc) and int(tot_inc) - int(tot_exp) == int(next_co):
            return "exact"
    if any(v is not None for v in (cur_inc, tot_inc, tot_exp)):
        return "partial"
    return "unverified"


_compute_report_verified_status = compute_report_verified_status


def _is_edit_dist_one(a: str, b: str) -> bool:
    """編集距離が厳密に 1 かどうかを配列確保なしで高速判定する。"""
    la, lb = len(a), len(b)
    if la == lb:
        for i in range(la):
            if a[i] != b[i]:
                return a[i + 1 :] == b[i + 1 :]
        return False
    if la == lb + 1:
        for i in range(lb):
            if a[i] != b[i]:
                return a[i + 1 :] == b[i:]
        return True
    if lb == la + 1:
        for i in range(la):
            if b[i] != a[i]:
                return b[i + 1 :] == a[i:]
        return True
    return False


_VARIANT_CHAR_TABLE = str.maketrans({
    "髙": "高",
    "﨑": "崎",
    "濱": "浜",
    "濵": "浜",
    "澤": "沢",
    "邊": "辺",
    "邉": "辺",
    "齋": "斉",
    "齊": "斉",
    "斎": "斉",
    "國": "国",
    "廣": "広",
    "惠": "恵",
    "德": "徳",
    "實": "実",
    "眞": "真",
    "榮": "栄",
    "櫻": "桜",
    "龍": "竜",
    "郞": "郎",
    "條": "条",
    "奧": "奥",
    "萬": "万",
    "學": "学",
    "彌": "弥",
    "澁": "渋",
})

_LOCAL_OFFICE_RE = re.compile(
    r"(?:都道府県|県議|府議|都議|道議|市議|区議|町議|村議|市会|県会|府会|知事|市長|区長|町長|村長)"
)
_DIET_OFFICE_RE = re.compile(
    r"(?:衆議|参議|參議|衆院|参院|衆議完|参議完|衆議員|参議員)"
)


def norm_person_key(s: Optional[str]) -> str:
    t = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", str(s or "")))
    return t.translate(_VARIANT_CHAR_TABLE)


_norm_person_key = norm_person_key


def _clean_candidate_ocr_noise(cand: Optional[str]) -> List[str]:
    """表紙 OCR の候補氏名末尾の枠線・記号誤読を除いたクリーン候補リストを返す。"""
    raw = unicodedata.normalize("NFKC", str(cand or "")).strip()
    comp = re.sub(r"[\s\u3000]+", "", raw)
    if not comp:
        return []
    out: List[str] = []

    def _add(v: str) -> None:
        v2 = v.strip("_")
        if v2 and len(v2) >= 2 and v2 not in out:
            out.append(v2)

    trimmed = re.sub(r"^[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", comp)
    trimmed = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+$", "", trimmed)
    _add(trimmed)

    if re.search(r"[\u4e00-\u9fff][-ー]+$", comp):
        c_ichi = re.sub(r"[-ー]+$", "一", comp)
        c_ichi = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", c_ichi)
        _add(c_ichi)

    if len(trimmed) >= 4 and re.search(r"[\u4e00-\u9fff][ノ曰ニ一・]$", trimmed):
        _add(trimmed[:-1])

    stripped = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", comp)
    _add(stripped)
    return out


def _is_local_public_office(office_str: Optional[str]) -> bool:
    s = unicodedata.normalize("NFKC", str(office_str or "")).strip()
    if not s:
        return False
    return bool(_LOCAL_OFFICE_RE.search(s)) and not bool(_DIET_OFFICE_RE.search(s))


def _has_party_conflict(org_name: str, pol_party: str) -> bool:
    """団体名に明示政党が含まれる場合、議員所属政党と矛盾するか判定（立憲/公明->中道のみ互換）。"""
    org_party, _ = infer_party_from_text(org_name or "")
    p_party = str(pol_party or "").strip()
    if not org_party or not p_party:
        return False
    if org_party == p_party:
        return False
    if org_party in ("立憲", "公明") and p_party == "中道":
        return False
    return True


def load_soumu_index_meta_lookup(
    member_db: Optional[Dict[str, Any]],
    by_dmid: Dict[str, int],
    exact_norm_names: set,
    giin_root: Optional[str] = None,
) -> Tuple[Dict[str, Tuple[Optional[int], str]], set]:
    """総務省公式 index_meta.json（Reports/2025, 2024 優先・旧 SS20261127/SS20251128 フォールバック）から公式候補照合テーブル・非現職セットを構築する。"""
    root = giin_root or str(REPO_ROOT)
    r7_candidates = (
        os.path.join(root, "Reports", "2025", "index_meta.json"),
        os.path.join(root, "seijishikin_reports", "SS20261127", "index_meta.json"),
    )
    r6_candidates = (
        os.path.join(root, "Reports", "2024", "index_meta.json"),
        os.path.join(root, "seijishikin_reports", "SS20251128", "index_meta.json"),
    )
    r7_meta_path = next((p for p in r7_candidates if os.path.exists(p)), r7_candidates[0])
    r6_meta_path = next((p for p in r6_candidates if os.path.exists(p)), r6_candidates[0])

    by_pdf: Dict[str, Tuple[Optional[int], str]] = {}
    non_incumbent: set = set()

    for idx_path, is_r7 in ((r7_meta_path, True), (r6_meta_path, False)):
        if not os.path.exists(idx_path):
            continue
        try:
            with open(idx_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            continue
        for e in payload.get("entries") or []:
            if not isinstance(e, dict):
                continue
            fn = str(e.get("pdf_filename") or "").strip()
            ic = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(e.get("index_candidate_name") or ""))).strip()
            off = str(e.get("office_type") or "")
            h = "衆議院" if "衆議院" in off else ("参議院" if "参議院" in off else None)
            pid_resolved: Optional[int] = None
            if ic and member_db is not None:
                hit = mndb.lookup_member(ic, house=h, db=member_db, allow_furigana=False)
                if hit and str(hit.get("id") or "") in by_dmid:
                    pid_resolved = by_dmid[str(hit["id"])]
            if pid_resolved is None and ic:
                nk = norm_person_key(ic)
                if nk and nk not in exact_norm_names:
                    non_incumbent.add(re.sub(r"[\s\u3000]+", "", ic))
                    non_incumbent.add(nk)
            if is_r7:
                val = (pid_resolved, ic)
                if fn:
                    by_pdf.setdefault(fn, val)
                raw_org = str(e.get("org_name") or "").strip()
                if raw_org:
                    by_pdf.setdefault(f"2025_総務省_{raw_org}.pdf", val)
                    clean_org = re.sub(
                        r"[\s\u3000]*[\(（]\s*略字にて表記しています\s*[\)）]\s*$",
                        "",
                        strip_pdf_noise(raw_org),
                    ).strip()
                    if clean_org and clean_org != raw_org:
                        by_pdf.setdefault(f"2025_総務省_{clean_org}.pdf", val)
                src_url = str(e.get("source_url") or "").strip()
                if src_url:
                    url_fn = os.path.basename(src_url.split("?")[0].replace("\\", "/")).strip()
                    if url_fn:
                        by_pdf.setdefault(url_fn, val)

    return by_pdf, non_incumbent


_load_soumu_index_meta_lookup = load_soumu_index_meta_lookup


def _synthesize_politician_meta_fallback(
    by_compact_name: Dict[str, Tuple[int, str]],
    kanji_keys: Optional[List[Tuple[str, int, str]]],
) -> Dict[int, Dict[str, Any]]:
    meta: Dict[int, Dict[str, Any]] = {}
    for comp, (pid, orig) in by_compact_name.items():
        nm = unicodedata.normalize("NFKC", orig or comp).strip()
        parts = nm.split()
        ent = meta.setdefault(
            pid,
            {
                "pid": pid,
                "dmid": "",
                "name": nm,
                "furigana": "",
                "house": "",
                "party": "",
                "pref_code": "",
                "surname": parts[0] if parts else "",
                "given": parts[1] if len(parts) >= 2 else "",
                "furi_full": "",
                "furi_surname": "",
                "furi_given": "",
                "aliases": set(),
                "aliases_norm": set(),
            },
        )
        if comp:
            nk_c = norm_person_key(comp)
            ent["aliases"].add(comp)
            ent["aliases"].add(nk_c)
            if nk_c:
                ent["aliases_norm"].add(nk_c)
    for kname, kpid, khouse in kanji_keys or ():
        ent = meta.setdefault(
            kpid,
            {
                "pid": kpid,
                "dmid": "",
                "name": kname,
                "furigana": "",
                "house": khouse or "",
                "party": "",
                "pref_code": "",
                "surname": "",
                "given": "",
                "furi_full": "",
                "furi_surname": "",
                "furi_given": "",
                "aliases": set(),
                "aliases_norm": set(),
            },
        )
        if khouse and not ent["house"]:
            ent["house"] = khouse
        if kname:
            nk_k = norm_person_key(kname)
            ent["aliases"].add(kname)
            ent["aliases"].add(nk_k)
            if nk_k:
                ent["aliases_norm"].add(nk_k)
    return meta


def match_member_candidates_from_cover(
    cover_row: Optional[Dict[str, Any]],
    org_name: str,
    member_db: Optional[Dict[str, Any]],
    by_dmid: Dict[str, int],
    by_compact_name: Dict[str, Tuple[int, str]],
    kanji_keys: Optional[List[Tuple[str, int, str]]] = None,
    *,
    politician_meta: Optional[Dict[int, Dict[str, Any]]] = None,
    non_incumbent_names: Optional[set] = None,
    index_meta_by_pdf: Optional[Dict[str, Tuple[Optional[int], str]]] = None,
    source_pdf_names: Sequence[str] = (),
    report_pref_code: str = "",
    norm_to_pid: Optional[Dict[str, int]] = None,
    kanji_keys_norm: Optional[List[Tuple[str, int, str]]] = None,
) -> List[Tuple[int, str, str]]:
    """
    form_01_cover・公式総務省 index_meta・団体名から関連国会議員候補
    [(politician_id, match_status, candidate_name), ...] を抽出する。
    """
    matches: List[Tuple[int, str, str]] = []
    seen_pids = set()
    pmeta = politician_meta if politician_meta is not None else _synthesize_politician_meta_fallback(by_compact_name, kanji_keys)
    non_inc = non_incumbent_names or set()
    org_comp = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", org_name or ""))
    org_norm = norm_person_key(org_name or "")

    if norm_to_pid is None:
        norm_to_pid = {}
        for pid_k, info_k in pmeta.items():
            for nk in info_k.get("aliases_norm") or ():
                if nk and nk not in norm_to_pid:
                    norm_to_pid[nk] = pid_k
            if not info_k.get("aliases_norm"):
                for a in info_k["aliases"]:
                    nk = norm_person_key(a)
                    if nk and nk not in norm_to_pid:
                        norm_to_pid[nk] = pid_k

    if kanji_keys_norm is None and kanji_keys:
        kanji_keys_norm = [(norm_person_key(kn), kpid, khouse) for kn, kpid, khouse in kanji_keys]

    soumu_official_non_incumbent = False
    if index_meta_by_pdf and source_pdf_names:
        for fn in source_pdf_names:
            bn = os.path.basename(str(fn or "").replace("\\", "/")).strip()
            if not bn or bn not in index_meta_by_pdf:
                continue
            off_pid, ic_name = index_meta_by_pdf[bn]
            if off_pid is not None:
                if off_pid not in seen_pids:
                    seen_pids.add(off_pid)
                    matches.append((off_pid, "index_meta_exact", ic_name))
                return matches
            if ic_name:
                soumu_official_non_incumbent = True

    def _house_from_office(off: Optional[str]) -> Optional[str]:
        s = str(off or "")
        if "衆議院" in s:
            return "衆議院"
        if "参議院" in s:
            return "参議院"
        return None

    cover_field_entries: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    if cover_row:
        dc_json = cover_row.get("diet_candidates_json")
        if dc_json:
            try:
                parsed = json.loads(dc_json)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and item.get("name"):
                            cover_field_entries.append(("dc", str(item["name"]), item.get("office"), "cover_diet_candidates_json"))
            except Exception:
                pass
        if cover_row.get("diet_candidate_name"):
            cover_field_entries.append(("dc", str(cover_row["diet_candidate_name"]), cover_row.get("diet_public_office"), "cover_diet_candidate"))
        if cover_row.get("fund_mgmt_notifier_name"):
            cover_field_entries.append(("fm", str(cover_row["fund_mgmt_notifier_name"]), cover_row.get("fund_mgmt_public_office"), "cover_fund_mgmt_notifier"))
        if cover_row.get("representative_name_raw"):
            cover_field_entries.append(("rep", str(cover_row["representative_name_raw"]), None, "cover_representative"))

    def _resolve_exact_only(cand: str, house_hint: Optional[str] = None) -> Optional[int]:
        nm = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", cand or "")).strip()
        if not nm or len(re.sub(r"\s+", "", nm)) < 2:
            return None
        if member_db is not None:
            hit = mndb.lookup_member(nm, house=house_hint, db=member_db, allow_furigana=False)
            if hit and str(hit.get("id") or "") in by_dmid:
                return by_dmid[str(hit["id"])]
        for cc in _clean_candidate_ocr_noise(cand):
            if member_db is not None:
                hit2 = mndb.lookup_member(cc, house=house_hint, db=member_db, allow_furigana=False)
                if hit2 and str(hit2.get("id") or "") in by_dmid:
                    return by_dmid[str(hit2["id"])]
            if cc in by_compact_name:
                return by_compact_name[cc][0]
            nk = norm_person_key(cc)
            if nk in norm_to_pid:
                return norm_to_pid[nk]
        return None

    def _org_contains_member_strong(pid_cand: int) -> bool:
        info = pmeta.get(pid_cand)
        if not info:
            return False
        aliases_norm_set = info.get("aliases_norm") or {norm_person_key(a) for a in info["aliases"]}
        for an in aliases_norm_set:
            if len(an) >= 3 and an in org_norm:
                return True
        ff = info.get("furi_full") or ""
        if len(ff) >= 4 and ff in org_comp:
            return True
        sur = norm_person_key(info.get("surname") or "")
        fg = info.get("furi_given") or ""
        fs = info.get("furi_surname") or ""
        if fg and len(fg) >= 2 and ((sur and sur in org_norm) or (len(fs) >= 2 and fs in org_comp)) and fg in org_comp:
            return True
        return False

    def _is_corroborated_fuzzy_match(
        pid_cand: int,
        field_tag: str,
        field_idx: int,
        cand_clean: str,
        *,
        is_anagram: bool,
    ) -> bool:
        info = pmeta.get(pid_cand)
        if not info:
            return False
        aliases_norm = info.get("aliases_norm") or {norm_person_key(a) for a in info["aliases"] if a}
        cand_norm = norm_person_key(cand_clean)
        org_confirms_strong = _org_contains_member_strong(pid_cand)

        if _has_party_conflict(org_name, info.get("party") or ""):
            return False

        sur_norm_chk = norm_person_key(info.get("surname") or "")
        furi_given_chk = str(info.get("furi_given") or "").strip()
        if sur_norm_chk and len(furi_given_chk) >= 2 and sur_norm_chk in org_norm:
            m_kana_given = re.search(
                re.escape(sur_norm_chk)
                + r"([ぁ-ん]{2,8})(?:後援会|政経|政治|を育てる|と未来|連合会|支部|の会|事務所|フォーラム)",
                org_norm,
            )
            if m_kana_given and m_kana_given.group(1) != furi_given_chk:
                return False

        if soumu_official_non_incumbent:
            return False

        is_dup_char_ocr = (
            len(cand_norm) >= 4
            and any(
                len(cand_norm) == len(a) + 1
                and any(
                    (cand_norm[:i] + cand_norm[i + 1 :]) == a and cand_norm[i] in a
                    for i in range(len(cand_norm))
                )
                for a in aliases_norm
            )
        )
        if field_tag == "rep" and not is_anagram and not org_confirms_strong and not is_dup_char_ocr:
            return False

        if cand_norm.endswith("氏") and len(cand_norm) <= 3:
            return False

        is_missing_char_substring = (
            len(cand_norm) >= 2
            and any(len(a) == len(cand_norm) + 1 and cand_norm in a for a in aliases_norm)
        )

        if (cand_clean in non_inc or cand_norm in non_inc) and cand_norm not in aliases_norm:
            if not (org_confirms_strong and is_missing_char_substring):
                return False

        if len(cand_norm) >= 3 and cand_norm in org_norm and cand_norm not in aliases_norm:
            if not org_confirms_strong:
                return False

        if is_anagram:
            return True

        other_exact_or_ana = False
        other_diff_ocr = False
        other_supplies_missing = False
        same_non_incumbent_count = 0

        for idx_o, (_otag, oval, _ooff, _ostatus) in enumerate(cover_field_entries):
            if idx_o == field_idx:
                continue
            ep = _resolve_exact_only(oval, _house_from_office(_ooff))
            if ep == pid_cand:
                other_exact_or_ana = True
                break
            for oc_raw in _clean_candidate_ocr_noise(oval):
                oc_norm = norm_person_key(oc_raw)
                if not oc_norm:
                    continue
                if any(len(a) >= 4 and len(oc_norm) == len(a) and sorted(oc_norm) == sorted(a) for a in aliases_norm):
                    other_exact_or_ana = True
                    break
                if oc_norm == cand_norm or (len(oc_norm) == len(cand_norm) and sorted(oc_norm) == sorted(cand_norm)):
                    same_non_incumbent_count += 1
                elif len(oc_norm) >= 2 and any(oc_norm in a and oc_norm not in cand_norm for a in aliases_norm):
                    other_supplies_missing = True
                elif 3 <= len(oc_norm) <= 6 and any(abs(len(oc_norm) - len(a)) <= 1 and _is_edit_dist_one(oc_norm, a) for a in aliases_norm):
                    other_diff_ocr = True
            if other_exact_or_ana:
                break

        if same_non_incumbent_count > 0 and not org_confirms_strong and not is_missing_char_substring:
            return False

        if other_exact_or_ana or other_diff_ocr or other_supplies_missing or org_confirms_strong or is_dup_char_ocr:
            return True

        given_norm = norm_person_key(info.get("given") or "")
        if given_norm and len(given_norm) >= 2 and given_norm in org_norm:
            return True

        pol_pref = str(info.get("pref_code") or "").zfill(2) if info.get("pref_code") else ""
        rep_pref = str(report_pref_code or "").zfill(2) if report_pref_code else ""
        if field_tag == "dc" and pol_pref and rep_pref and pol_pref != "00" and rep_pref != "00" and pol_pref == rep_pref:
            sur_norm = norm_person_key(info.get("surname") or "")
            if is_missing_char_substring or (sur_norm and len(sur_norm) >= 2 and (sur_norm in cand_norm or cand_norm in sur_norm)):
                return True
            if given_norm and len(given_norm) >= 2 and given_norm in cand_norm:
                return True

        if field_tag == "dc" and 0 <= field_idx < len(cover_field_entries) and same_non_incumbent_count == 0:
            foff_str = unicodedata.normalize("NFKC", str(cover_field_entries[field_idx][2] or ""))
            if _DIET_OFFICE_RE.search(foff_str) and any(
                re.search(r"[\u3040-\u309f\u30a0-\u30ff]", a) for a in aliases_norm
            ):
                return True

        return False

    def _resolve_name(
        cand: str,
        house_hint: Optional[str] = None,
        *,
        field_tag: str = "dc",
        field_idx: int = -1,
        allow_fuzzy: bool = True,
        allow_anagram: bool = False,
    ) -> Optional[int]:
        exact_pid = _resolve_exact_only(cand, house_hint=house_hint)
        if exact_pid is not None:
            return exact_pid
        if not allow_fuzzy:
            return None

        cleaned_list = _clean_candidate_ocr_noise(cand)
        if not cleaned_list:
            return None
        comp = cleaned_list[0]
        comp_norm = norm_person_key(comp)
        if not (3 <= len(comp_norm) <= 6 and re.search(r"[\u4e00-\u9fff]", comp_norm)):
            return None

        if allow_anagram and len(comp_norm) >= 4 and kanji_keys_norm:
            sorted_c = sorted(comp_norm)
            len_c = len(comp_norm)
            ana_pids = set()
            for kn, kpid, khouse in kanji_keys_norm:
                if len(kn) == len_c and sorted(kn) == sorted_c:
                    if house_hint and khouse and house_hint != khouse:
                        continue
                    ana_pids.add(kpid)
            if len(ana_pids) == 1:
                cand_pid = next(iter(ana_pids))
                if _is_corroborated_fuzzy_match(cand_pid, field_tag, field_idx, comp, is_anagram=True):
                    return cand_pid

        if kanji_keys_norm:
            dist1_pids = set()
            len_c = len(comp_norm)
            for kn, kpid, khouse in kanji_keys_norm:
                if abs(len_c - len(kn)) > 1:
                    continue
                if _is_edit_dist_one(comp_norm, kn):
                    if house_hint and khouse and house_hint != khouse:
                        continue
                    dist1_pids.add(kpid)
            if len(dist1_pids) == 1:
                cand_pid = next(iter(dist1_pids))
                if _is_corroborated_fuzzy_match(cand_pid, field_tag, field_idx, comp, is_anagram=False):
                    return cand_pid

        return None

    for idx_f, (ftag, cname, foff, mstatus) in enumerate(cover_field_entries):
        if ftag in ("dc", "fm") and _is_local_public_office(foff):
            continue
        pid = _resolve_name(
            cname,
            _house_from_office(foff),
            field_tag=ftag,
            field_idx=idx_f,
            allow_fuzzy=True,
            allow_anagram=True,
        )
        if pid is not None and pid not in seen_pids:
            seen_pids.add(pid)
            matches.append((pid, mstatus, cname))

    if not matches and org_name:
        name_hits: List[Tuple[int, int, str]] = []
        seen_hit_pids = set()
        for nk, pid_n in norm_to_pid.items():
            if len(nk) >= 3 and nk in org_norm and pid_n not in seen_hit_pids:
                orig_nm = pmeta[pid_n]["name"] if pid_n in pmeta else nk
                name_hits.append((len(nk), pid_n, orig_nm))
                seen_hit_pids.add(pid_n)
        if not name_hits and kanji_keys_norm:
            for kn_norm, kpid, _khouse in kanji_keys_norm:
                if len(kn_norm) >= 3 and kn_norm in org_norm and kpid not in seen_hit_pids:
                    orig_nm = pmeta[kpid]["name"] if kpid in pmeta else kn_norm
                    name_hits.append((len(kn_norm), kpid, orig_nm))
                    seen_hit_pids.add(kpid)
        if len(name_hits) == 1:
            _, pid, orig_name = name_hits[0]
            if pid not in seen_pids:
                seen_pids.add(pid)
                matches.append((pid, "org_name_member_match", orig_name))

    return matches


_match_member_candidates_from_cover = match_member_candidates_from_cover


def infer_donor_type(raw_cat: Optional[str], entity_id: str, name: str) -> str:
    s = unicodedata.normalize("NFKC", str(raw_cat or "")).strip()
    if "政治団体" in s or "政党" in s:
        return "政治団体"
    if "法人" in s or "その他の団体" in s:
        return "法人その他の団体"
    if "個人" in s:
        base_t = "個人"
    elif entity_id.startswith("D"):
        base_t = "政治団体"
    elif entity_id.startswith("U") or (len(entity_id) == 13 and entity_id.isdigit()):
        base_t = "法人その他の団体"
    elif entity_id.startswith(("P", "M")):
        base_t = "個人"
    else:
        nm_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))
        if any(k in nm_comp for k in ("株式会社", "有限会社", "合同会社", "一般社団法人", "一般財団法人", "労働組合", "組合", "協議会", "協会", "(株)", "㈱")):
            base_t = "法人その他の団体"
        elif any(k in nm_comp for k in ("後援会", "支部", "政党", "政治連盟", "連盟", "政治団体")):
            base_t = "政治団体"
        else:
            base_t = "個人"

    nm_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))
    if base_t == "個人":
        if CORP_RECIPIENT_RE.search(nm_comp) or clean_name(nm_comp).extra.get("is_organization"):
            if POLITICAL_RECIPIENT_RE.search(nm_comp) or any(
                k in nm_comp for k in ("後援会", "支部", "政党", "政治団体", "連盟", "研究会", "研究所", "懇話会", "懇和会", "同友会", "部会", "みんなの会")
            ):
                return "政治団体"
            return "法人その他の団体"
        if POLITICAL_RECIPIENT_RE.search(nm_comp):
            return "政治団体"
    return base_t


_infer_donor_type = infer_donor_type


def normalize_expense_category(exp_group: str, raw_cat: Optional[str]) -> str:
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(raw_cat or "")))
    if exp_group == "経常経費":
        if "人件" in s:
            return "人件費"
        if "光熱" in s or "水費" in s:
            return "光熱水費"
        if "備品" in s or "消耗品" in s:
            return "備品・消耗品費"
        return "事務所費"
    if "選挙" in s:
        return "選挙関係費"
    if "機関紙" in s or "宣伝" in s or "パーティ" in s or "事業費" in s:
        return "機関紙誌の発行その他の事業費"
    if "調査" in s or "研究" in s:
        return "調査研究費"
    if "寄附" in s or "交付金" in s:
        return "寄附・交付金"
    if "その他の経費" in s or "その他経費" in s or "の他の経費" in s:
        return "その他の経費"
    if "組織" in s:
        return "組織活動費"
    return "その他の経費" if not s else "組織活動費"


_normalize_expense_category = normalize_expense_category


def load_entity_alias_cache(conn: sqlite3.Connection) -> Dict[str, str]:
    alias_map: Dict[str, str] = {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "entity_id_aliases" in tables:
        for r in conn.execute("SELECT old_entity_id, new_entity_id FROM entity_id_aliases").fetchall():
            old_id = str(r[0] or "").strip()
            new_id = str(r[1] or "").strip()
            if old_id and new_id:
                alias_map[old_id] = new_id
    if "entities" in tables:
        for r in conn.execute("SELECT entity_id, merged_into_id FROM entities WHERE COALESCE(merged_into_id, '') != ''").fetchall():
            eid = str(r[0] or "").strip()
            merged = str(r[1] or "").strip()
            if eid and merged and eid not in alias_map:
                alias_map[eid] = merged
    return alias_map


_load_entity_alias_cache = load_entity_alias_cache


def resolve_entity_id_cached(raw_eid: str, alias_map: Dict[str, str]) -> str:
    cur = str(raw_eid or "").strip()
    if not cur:
        return ""
    seen = {cur}
    for _ in range(16):
        nxt = alias_map.get(cur)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


_resolve_entity_id_cached = resolve_entity_id_cached
