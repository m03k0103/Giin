# -*- coding: utf-8 -*-
"""Form-aware parsing and template definitions for political funds PDFs (総務省・都道府県)."""

import itertools
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import unicodedata

import numpy as np

from .validator import extract_amount_candidates, normalize_text, split_unstruck_and_struck, strip_strikethrough_tags


_DEFAULT_FORM_SPECS: Dict[int, Dict[str, Any]] = {
    1: {"title": "その1（表紙）", "role": "cover"},
    2: {"title": "その2（収支の総括表）", "role": "summary"},
    3: {"title": "その3（機関紙誌・事業収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    4: {"title": "その4（借入金）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks"]},
    5: {"title": "その5（交付金収入）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "remarks"]},
    6: {"title": "その6（その他の収入）", "role": "detail", "left": "item_name", "after_date": ["remarks"]},
    7: {"title": "その7（寄附の内訳）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    8: {"title": "その8（寄附のあっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation", "remarks"]},
    9: {"title": "その9（政党匿名寄附）", "role": "detail", "left": "address", "after_date": ["remarks"]},
    10: {"title": "その10（特定パーティー収入）", "role": "detail", "left": "item_name", "after_date": ["address", "remarks"]},
    11: {"title": "その11（政治資金パーティー対価）", "role": "detail", "left": "payer_or_payee", "after_date": ["address", "occupation", "remarks"]},
    12: {"title": "その12（パーティー対価あっせん）", "role": "detail", "left": "payer_or_payee", "after_date": ["remarks", "address", "occupation", "remarks"]},
    13: {"title": "その13（支出の総括表）", "role": "summary"},
    14: {"title": "その14（経常経費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    15: {"title": "その15（政治活動費の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    16: {"title": "その16（交付金支出の内訳）", "role": "detail", "left": "item_name", "after_date": ["payer_or_payee", "address", "remarks"]},
    17: {"title": "その17（資産等の総括表）", "role": "asset"},
    18: {"title": "その18（資産等の項目別内訳）", "role": "asset", "left": "item_name", "after_date": ["remarks"]},
    19: {"title": "その19（不動産の利用の現況）", "role": "asset"},
    20: {"title": "その20（宣誓書・添付書類）", "role": "oath"},
    1015: {"title": "15号様式（領収書等を徴し難かった支出の明細書）", "role": "no_receipt", "left": "item_name", "after_date": ["remarks"]},
    1016: {"title": "16号様式（振込明細書に係る支出目的書）", "role": "purpose_doc", "left": "item_name", "after_date": ["item_name"]},
}


def _load_form_specs() -> Dict[int, Dict[str, Any]]:
    specs: Dict[int, Dict[str, Any]] = {k: dict(v) for k, v in _DEFAULT_FORM_SPECS.items()}
    json_path = Path(__file__).resolve().with_name("form_specs.json")
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                bundle = json.load(f)
            for k_str, entry in (bundle.get("forms") or {}).items():
                k = int(k_str)
                merged = dict(specs.get(k, {}))
                merged.update(entry)
                specs[k] = merged
        except Exception:
            pass
    return specs


FORM_SPECS: Dict[int, Dict[str, Any]] = _load_form_specs()

_SONO_X_RE = re.compile(r"[\(（]?\s*そ\s*の\s*(20|1[0-9]|[1-9])(?![0-9０-９])\s*[\)）]?")
_STYLE_NO_RE = re.compile(r"第?\s*(15|16)\s*号\s*様\s*式")
_DATE_CELL_RE = re.compile(
    r"(?:"
    r"(?:令和|平成|昭和|[RHS])\s*\d{1,2}\s*[年./\-]\s*\d{1,2}\s*[月./\-]\s*\d{1,2}\s*日?"
    r"|(?:19|20)\d{2}\s*[年./\-]\s*\d{1,2}\s*[月./\-]\s*\d{1,2}\s*日?"
    r"|(?<!\d)(?:202\d)\s*[./]\s*(?:1[0-2]|0?[1-9])(?=\s*$)"
    r"|(?<!\d)\d{1,2}/\d{1,2}/\d{1,2}"
    r")"
)
_ADDRESS_HINT_RE = re.compile(r"(?:北海道|東京都|(?:京都|大阪)府|.{2,3}県|[市区町村].*\d)")
_SUMMARY_ROW_RE = re.compile(r"^(?:合計|小計|ページ計|計|この頁の小計)$")

_ORG_CATEGORY_CHOICES = (
    "国会議員関係政治団体",
    "資金管理団体",
    "政党の支部",
    "政党",
    "政治資金団体",
    "政治資金規正法第18条の2第1項",
    "その他の政治団体",
)

_SONO2_KEYWORDS = (
    "収入総額",
    "前年からの繰越額",
    "本年の収入額",
    "個人の負担する党費",
    "寄附",
    "機関紙誌の発行",
    "借入金",
    "本部又は支部から供与",
    "その他の収入",
    "支出総額",
    "支出額",
    "翌年への繰越額",
)


def parse_sono_number_from_text(text: Optional[str]) -> Optional[int]:
    """Extract form number (1..20 or 1015/1016 for 15号/16号様式) from normalized text."""
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", text)
    # Ignore cross-reference remarks like '(その7)に内訳を記載' inside summary tables
    norm = re.sub(r"[\(（]?\s*そ\s*の\s*\d{1,2}\s*[\)）]?\s*に(?:内訳|項目|記載)", "", norm)
    # Normalize OCR confusion 'I'/'l' for leading digit '1' inside '(そのI5)' -> '(その15)'
    norm = re.sub(r"(そ\s*の\s*)[Il](\d?)", r"\g<1>1\2", norm)
    sm = _STYLE_NO_RE.search(norm)
    if sm:
        return 1000 + int(sm.group(1))
    m = _SONO_X_RE.search(norm)
    if m:
        num = int(m.group(1))
        if 1 <= num <= 20:
            return num
    return None


def _match_form_by_title(text: str) -> Optional[int]:
    norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    if not norm:
        return None
    # Check その20 (宣誓書) BEFORE attachment keywords because その20 lists '政治資金監査報告書'/'確認書' in attachments
    if "宣誓書" in norm or ("添付書類" in norm and "領収書等の写し" in norm):
        return 20
    if any(ex in norm for ex in ("政治資金監査報告書", "政治資金監査意見書", "監査意見書", "(別紙)", "別紙1", "別紙2", "別紙3", "確認書")):
        if "別紙" in norm or "監査報告書" in norm or "監査意見書" in norm or ("確認書" in norm and "宣誓書" not in norm):
            return None
    if re.search(r"第16号様式|16号様式|振込明細書に係る支出目的書", norm):
        return 1016
    if re.search(r"第15号様式|15号様式|(?:領|潮|徴)収書等を.{0,6}(?:難|新)かった", norm):
        return 1015
    if "収支報告書" in norm and ("政治団体の区分" in norm or "政治団体の名称" in norm):
        return 1
    if "収支の総括表" in norm or ("収入総額" in norm and "前年からの繰越額" in norm):
        return 2
    if "機関紙誌の発行その他の事業による収入" in norm:
        return 3
    if "借入金" in norm and "資産等" not in norm and "100万円を超える借入金" not in norm and "収入総額" not in norm:
        return 4
    if "本部又は支部から供与された交付金に係る収入" in norm:
        return 5
    if "その他の収入" in norm and "収入総額" not in norm:
        return 6
    if ("寄附の内訳" in norm or "寄附者の氏名" in norm) and "あっせん" not in norm:
        return 7
    if "あっせんによるものの内訳" in norm and "寄附" in norm:
        return 8
    if "政党匿名寄附" in norm:
        return 9
    if "特定パーティー" in norm:
        return 10
    if "政治資金パーティーの対価" in norm:
        return 12 if "あっせん" in norm else 11
    if ("収支の総括表" not in norm and re.search(r"支出項目別金額の内訳|支.{0,3}の?総.{1,2}表", norm)) or (
        (
            "経常経費" in norm
            or sum(1 for k in ("人件費", "光熱水費", "水費", "備品", "事務所費", "事務費") if k in norm) >= 2
        )
        and any(k in norm for k in ("人件費", "光熱水費", "水費", "備品", "事務所費", "事務費"))
        and any(k in norm for k in ("政治活動費", "政費", "組織活動費", "調査研究費", "小計"))
        and "収入総額" not in norm
        and not any(k in norm for k in ("経常経費の内訳", "政治活動費の内訳", "寄附の内訳", "資産等の項目別内訳"))
        and "16号" not in norm
    ):
        return 13
    if "経常経費の内訳" in norm or ("経常経費" in norm and "内訳" in norm and "支出項目別" not in norm):
        return 14
    if re.search(r"政治活動.{0,2}の内訳", norm):
        return 15
    if "交付金に係る支出の内訳" in norm or "本部又は支部に対して供与した交付金" in norm:
        return 16
    if "資産等の総括表" in norm or "資産等の有無" in norm or "資産等の項目別区分" in norm:
        return 17
    if "資産等の項目別内訳" in norm:
        return 18
    if "不動産の利用の現況" in norm:
        return 19
    return None


def detect_form_number(
    page_no: int,
    img_bgr: Optional[np.ndarray],
    page_text: str,
    ocr_engine: Any = None,
) -> Tuple[Optional[int], Optional[str]]:
    """Detect the political funds form number (1..20) for a page.

    - Page 1: always cover (その1) in single/first-part PDF.
    - Page >= 2: OCR/scan top-left ROI and title strip without allowing spurious その1 matches.
    """
    form_no = parse_sono_number_from_text(page_text)
    if page_no > 1 and form_no == 1:
        form_no = None
    if form_no == 16 and page_text:
        pt_norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", page_text))
        if "政治活動費の内訳" in pt_norm:
            form_no = 15
        elif not any(k in pt_norm for k in ("交付金", "本部", "支部", "供与")):
            form_no = _match_form_by_title(page_text) or None
    if form_no is None and page_text:
        form_no = _match_form_by_title(page_text)
    if page_no > 1 and form_no == 1:
        form_no = None

    if form_no is None and img_bgr is not None and ocr_engine is not None:
        h, w = img_bgr.shape[:2]
        roi = img_bgr[0 : max(32, int(h * 0.14)), 0 : max(64, int(w * 0.36))]
        cell_fn = getattr(ocr_engine, "recognize_cell", ocr_engine.recognize_region)
        roi_txt, _ = cell_fn(roi)
        form_no = parse_sono_number_from_text(roi_txt)
        if page_no > 1 and form_no == 1:
            form_no = None
        if form_no is None and roi_txt:
            form_no = _match_form_by_title(roi_txt)

        if form_no is None or (form_no == 16 and not any(k in (roi_txt or "") for k in ("交付金", "本部", "支部"))):
            banner = img_bgr[0 : max(48, int(h * 0.22)), 0 : w]
            b_txt, _ = cell_fn(banner)
            b_norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", b_txt or ""))
            if form_no == 16:
                if "政治活動費の内訳" in b_norm:
                    form_no = 15
                elif not any(k in b_norm for k in ("交付金", "本部", "支部", "供与")):
                    form_no = _match_form_by_title(b_txt) or None
            else:
                form_no = parse_sono_number_from_text(b_txt) or _match_form_by_title(b_txt)
                if page_no > 1 and form_no == 1:
                    form_no = None
                if form_no is None and page_no == 1 and ("政治" in (b_txt or "") or "団体" in (b_txt or "")):
                    form_no = 1
                elif form_no is None and page_no == 2 and ("収支" in (b_txt or "") or "収入" in (b_txt or "")):
                    form_no = 2
                elif form_no is None and b_txt and "資産等の有無" in b_norm:
                    form_no = 17

    if form_no is not None and form_no in FORM_SPECS:
        return form_no, FORM_SPECS[form_no]["title"]
    return None, None


_EMPTY_MILLION_HDR_RE = re.compile(
    r"^(?:百万|万百|百百|日力|日\)|自力|白力|白カ|白人|白!|白石|西天|日方|日乃|自分|日本|西|百)$"
)
_CELL_HEADER_NOISE_RE = re.compile(r"(?:行番号|号番号|金額|年月日|単位|\^)|(?<![一-龥])[金額](?![一-龥])")
_TRAILING_LABEL_OR_REMARK_RE = re.compile(r"(?:[費計頁備考員数うち支出収入+＋~〜=＝]|^\s*[(（])")
_MULTI_NUM_TOKEN_RE = re.compile(
    r"\d{4,7}(?:,\s*\d{3})+|\d{1,3}(?:[,\.]\s*\d{3})+?(?=[,\.]\s+\d{1,3}[,\.]\d{3}|\s|$)|\d{1,3}-\d{3}(?:-\d{3})*|\d{4,}"
)


def _split_jammed_or_noisy_two_numbers(norm_no_unit: str) -> List[int]:
    """Split two formatted/plain numbers fused without delimiter in one OCR cell (e.g. '497.20406,700', '564855542,055')."""
    s = (norm_no_unit or "").strip()
    if not s:
        return []
    if "/" in s and re.search(r"\d{1,3}[,\.]\s*\d{3}", s):
        s_slash = re.sub(r"\b(\d{1,3})/(\d{3})\b", r"\1,\2", s)
        toks_sl = _MULTI_NUM_TOKEN_RE.findall(s_slash)
        if len(toks_sl) >= 2:
            vals = [int(re.sub(r"[^\d]", "", tk)) for tk in toks_sl if re.sub(r"[^\d]", "", tk).isdigit()]
            return [v for v in vals if 0 < v <= 999_999_999_999]
    m_jam = re.search(r"(?<!\d)(\d{1,3}(?:[,\.]\d{3})*[,\.])(\d{5,6})([,\.]\d{3}(?:[,\.]\d{3})*)(?!\d)", s)
    if m_jam:
        head_d = re.sub(r"[^\d]", "", m_jam.group(1))
        mid = m_jam.group(2)
        tail_d = re.sub(r"[^\d]", "", m_jam.group(3))
        if len(mid) == 6:
            v1, v2 = int(head_d + mid[:3]), int(mid[3:] + tail_d)
        else:
            v1, v2 = int(head_d + mid[:2]) * 10, int(mid[2:] + tail_d)
        return [v for v in (v1, v2) if 0 < v <= 999_999_999_999]
    m_jam2 = re.fullmatch(r"(\d{5,6})(\d{3}[,\.]\d{3})", s)
    if m_jam2:
        v1 = int(m_jam2.group(1))
        v2 = int(re.sub(r"[^\d]", "", m_jam2.group(2)))
        return [v for v in (v1, v2) if 0 < v <= 999_999_999_999]
    return []


def _is_trailing_remark_or_label_cell(raw_str: str) -> bool:
    s = unicodedata.normalize("NFKC", raw_str or "").strip()
    if not s:
        return False
    comp = re.sub(r"[\s\|｜'\"]+", "", s)
    if comp in ("円", "千円", "千", "万", "万円", "百万", "十億", "千億"):
        return False
    if _TRAILING_LABEL_OR_REMARK_RE.search(s):
        return True
    s_no_unit = re.sub(r"(?:千億|十億|百万|万円|[百千万千億円一])", "", comp)
    if re.search(r"[\u3040-\u9fff]{2,}", s_no_unit) and not re.search(r"^\d[\d,.\s]*$", s_no_unit):
        return True
    return False


def _split_multi_number_cell_candidates(raw: str) -> List[int]:
    """Extract individual non-concatenated numbers when a single cell packs multiple numbers."""
    raw_str = unicodedata.normalize("NFKC", strip_strikethrough_tags(raw or "")).strip()
    if not raw_str:
        return []
    out: List[int] = []
    for line in raw_str.splitlines():
        norm = unicodedata.normalize("NFKC", line or "").strip()
        if not norm:
            continue
        norm = _CELL_HEADER_NOISE_RE.sub(" ", norm)
        norm = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", norm)
        norm = re.sub(r"(\d{1,3},\s*)0{4}(?!\d)", r"\g<1>000", norm)
        norm = re.sub(r"(\d{1,3}(?:,\s*\d{3})+)\.00(?!\d)", r"\1", norm)
        norm = re.sub(r"(\d{1,3}(?:,\s*\d{3}){2,}),\s*00(?!\d)", r"\1", norm)
        norm_no_unit = re.sub(r"(?:千億|十億|十例|百万|万百|日力|日\)|[百千万干チ円])", " ", norm)
        for jv in _split_jammed_or_noisy_two_numbers(norm_no_unit):
            if jv not in out:
                out.append(jv)
        m_sp = re.match(r"^((?:\d{1,2}\s+){2,}\d{1,2})\s+(\d{5,})\s*$", norm_no_unit.strip())
        if m_sp:
            for g in (m_sp.group(1), m_sp.group(2)):
                dg = re.sub(r"[^\d]", "", g)
                if dg.isdigit() and 0 < int(dg) <= 999_999_999_999 and int(dg) not in out:
                    out.append(int(dg))
            continue
        toks = _MULTI_NUM_TOKEN_RE.findall(norm_no_unit)
        if len(toks) >= 2:
            comma_toks: List[int] = []
            for tk in toks:
                dg = re.sub(r"[^\d]", "", tk)
                if dg.isdigit() and 0 < int(dg) <= 999_999_999_999:
                    val_tk = int(dg)
                    if val_tk not in out:
                        out.append(val_tk)
                    if "," in tk:
                        comma_toks.append(val_tk)
            if len(comma_toks) >= 2 and len(set(comma_toks)) >= 2 and sum(comma_toks) <= 999_999_999_999:
                if sum(comma_toks) not in out:
                    out.append(sum(comma_toks))
    return out


def _extract_digits_from_cell(raw: str, strip_units: bool = True) -> Optional[str]:
    raw_str = unicodedata.normalize("NFKC", strip_strikethrough_tags(raw)).strip()
    if not raw_str:
        return None
    cell_digits_parts: List[str] = []
    for line in raw_str.splitlines():
        norm = unicodedata.normalize("NFKC", line or "")
        if (
            re.fullmatch(r"\s*\d+\.\d{2,}\s*", norm)
            or re.fullmatch(r"\s*\(\d{2,4}\)\s*", norm)
            or re.fullmatch(r"\s*(?:0|1|10),\s*00\s*|\s*0,\s*|\s*\$+\d[,\.]\d{2,4},?\s*", norm)
            or re.fullmatch(r"\s*1\s+001\s+0\s+00\.00\s*", norm)
            or re.search(r"(?:^|\s)[01]\s+00\.00\s*$", norm)
            or (re.fullmatch(r"\s*[1Il|｜/\s]+\s*", norm) and (norm.count("/") + norm.count("|") + norm.count("｜")) >= 3)
            or (
                "円" not in norm
                and "¥" not in norm
                and "￥" not in norm
                and (len(re.findall(r"[A-Za-z]{3,}", norm)) >= 2 or re.search(r"[A-Za-z]{6,}", norm))
            )
            or re.search(r"\d\s*[+＋~〜=＝]\s*\d|-{3,}|\){3,}", norm)
            or re.fullmatch(r"\s*\d{1,2}(?:\s*[+\-＋]\s*\d{1,2})+\s*", norm)
        ):
            continue
        # Truncate trailing member-count after '円' (e.g. '388,000 円 127 人' or '196,0000 円 270 人')
        norm = re.sub(r"^([^\n]*?\d[\d,\.\s]*\s*円)\s+\d[\d,\.\s]*\s*人.*$", r"\1", norm)
        # Drop trailing member count after 4-zero typo (e.g. '94, 5000 226' -> '94, 5000')
        norm = re.sub(r"^\s*(\d{1,3},\s*0{4}|\d{1,3},\s*\d0{3})\s+\d{1,4}\s*$", r"\1", norm)
        # Fix common scanner typos inside numbers: 35)608 -> 35,608; 10,0000,000 -> 10,000,000; 8,000,00000 -> 8,000,000; 211, 200,0000 -> 211,200,000
        norm = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", norm)
        norm = re.sub(r"(?<=\d)\s*,\s*(?=\d)", ",", norm)
        norm = re.sub(r"(\d{1,3},\s*)0{4,5}(?=\s*,\s*\d{3})", r"\g<1>000", norm)
        norm = re.sub(r"((?:\d{1,3},\s*)+)0{4,5}(?!\d)", r"\g<1>000", norm)
        norm = re.sub(r"(\d,\s*)(\d)\2{3}(?=\s*,\s*\d{3})", r"\g<1>\2\2\2", norm)
        norm = re.sub(r"(\d{1,3}(?:,\s*\d{3})+)\.00(?!\d)", r"\1", norm)
        norm = re.sub(r"(\d{1,3}(?:,\s*\d{3}){2,}),\s*00(?!\d)", r"\1", norm)
        norm = re.sub(r"^\s*(?:\$?[01][,\.]00|\d{1,3},\s*00)\s+(?=\d{1,3}[,\.]\d{3}|\d{4,})", "", norm)
        norm_clean = _CELL_HEADER_NOISE_RE.sub(" ", norm) if strip_units else norm
        norm_clean = re.sub(r"(?:千億|十億|十例|百万|万百|日力|日\)|[百千万干チ円])", " ", norm_clean) if strip_units else norm_clean
        # Never concatenate multiple comma/dot/dash-grouped or multi-digit numbers on the same line
        jam_vals = _split_jammed_or_noisy_two_numbers(norm_clean)
        if jam_vals:
            cell_digits_parts.append(str(jam_vals[0]))
            continue
        m_sh = re.match(r"^\s*(\d{4,})\s*[-/]+\s*(\d[\d,\.\s/-]*)\s*$", norm_clean)
        if m_sh:
            cell_digits_parts.append(m_sh.group(1))
            continue
        m_sp3 = re.match(r"^\s*(\d{4,})\s+(\d{1,2})\s+(\d{2,3})\s*$", norm_clean)
        if m_sp3:
            cell_digits_parts.append(m_sp3.group(1))
            continue
        multi_toks = _MULTI_NUM_TOKEN_RE.findall(norm_clean)
        if len(multi_toks) >= 2:
            cell_digits_parts.append(re.sub(r"[^\d]", "", multi_toks[0]))
            continue
        m_fmt_trailing = re.search(r"(\d{1,3}(?:[,\.]\s*\d{3})+)(?:\s+\d+(?:\s+\d+)*\s*$)", norm_clean)
        if m_fmt_trailing:
            cell_digits_parts.append(re.sub(r"[^\d]", "", m_fmt_trailing.group(1)))
            continue
        m_sp_multi = re.match(r"^((?:\d{1,2}\s+){2,}\d{1,2})\s+(\d{5,})\s*$", norm_clean.strip())
        if m_sp_multi:
            cell_digits_parts.append(re.sub(r"[^\d]", "", m_sp_multi.group(1)))
            continue
        if strip_units:
            norm = _CELL_HEADER_NOISE_RE.sub(" ", norm)
            norm = re.sub(r"(?:千億|十億|十例|百万|万百|日力|日\)|[百千万干チ円])", "", norm)
            norm = re.sub(r"^(?:[HTf日白])\s+(?=\d)", "", norm.strip())
        # Only map box-line OCR I/l -> 1 when real digits exist on the same line
        cleaned = norm.replace("I", "1").replace("l", "1") if re.search(r"\d", norm) else norm
        cleaned = re.sub(r"[\s\.,\-ー―_¥￥円/|｜\[\]\(\)\{\}'’\"`]+", "", cleaned)
        if not cleaned:
            continue
        if cleaned.isdigit():
            cell_digits_parts.append(cleaned)
        else:
            digits_only = re.sub(r"[^\d]", "", cleaned)
            if digits_only and len(digits_only) >= len(cleaned) * 0.7:
                cell_digits_parts.append(digits_only)
    if (
        len(cell_digits_parts) >= 2
        and "," not in raw_str
        and len(cell_digits_parts[0]) == 3
        and sum(len(p) for p in cell_digits_parts) > 3
    ):
        return cell_digits_parts[0]
    return "".join(cell_digits_parts) if cell_digits_parts else None


def join_split_amount_cells(cells: List[str], allow_zero: bool = False) -> Optional[int]:
    """Combine split digit boxes (e.g. ['- 1 0', '0 0 0'] -> 10000, ['千\\n1 0', '円\\n0 0 0'] -> 10000)."""
    joined_digits: List[str] = []
    seen_yen_box = False
    raw_cells_kept: List[str] = []
    clean_cells = [unicodedata.normalize("NFKC", strip_strikethrough_tags(r)).strip() for r in cells]
    for idx_c, raw_str in enumerate(clean_cells):
        if seen_yen_box:
            break
        if not raw_str:
            continue
        if joined_digits and _is_trailing_remark_or_label_cell(raw_str):
            break
        # Stop before right-margin remark amounts like '600,000円' / '4.261,000円' or OCR box-corner '1,00'/'0,00'/'10,00' noise
        if (
            (len(joined_digits) >= 2 or (len(joined_digits) == 1 and len(joined_digits[0]) >= 4 and "円" not in raw_cells_kept[0]))
            and not any("," in rc for rc in raw_cells_kept)
            and re.fullmatch(r"[¥￥\s]*\d{1,3}(?:[,\.]\s*\d{3})+\s*円\s*", raw_str)
        ):
            break
        if not joined_digits and re.fullmatch(r"(?:0|1|10),\s*00|10\.00", raw_str):
            continue
        if joined_digits and re.fullmatch(r"(?:0|1|10),\s*00", raw_str):
            break
        if allow_zero and not joined_digits and re.fullmatch(r"[\s゜\u309a°〇○|｜]+", raw_str) and (
            raw_str.count("゜") + raw_str.count("\u309a") + raw_str.count("°") + raw_str.count("〇") + raw_str.count("○") == 1
        ):
            return 0
        d_str = _extract_digits_from_cell(raw_str, strip_units=True)
        # Do not let header/border noise '1円' in an empty 百万 box stop reading right-side digit boxes
        if not joined_digits and re.fullmatch(r"1\s*円", raw_str.strip()):
            continue
        if "円" in raw_str and (
            len(joined_digits) >= 1
            or "," in raw_str
            or (d_str is not None and len(d_str) >= 3)
            or (re.search(r"\d\s*円", raw_str) and not re.fullmatch(r"1\s*円", raw_str.strip()))
        ):
            seen_yen_box = True
        # An empty 百万/unit-header cell clears spurious border digits leaked from the left 十億 box
        hdr_comp = re.sub(r"[\s\|｜\(\)（）'\"]+", "", raw_str)
        if not d_str and _EMPTY_MILLION_HDR_RE.match(hdr_comp):
            joined_digits.clear()
            raw_cells_kept.clear()
            continue
        if not d_str and any(int(x) > 0 for x in joined_digits if x.isdigit()):
            # Map trailing '○ ○ ○' / '〇〇〇' in 3-digit low box only after a non-zero higher box
            maru_cnt = raw_str.count("○") + raw_str.count("〇")
            if maru_cnt in (2, 3) and re.fullmatch(r"[\s○〇|｜]+", raw_str):
                d_str = "0" * maru_cnt
        if d_str:
            # 3-digit subcolumn stop rules:
            # 1) Standalone '0' is never followed by right-margin footnote digits ('0 | 1 2' -> 0)
            if joined_digits == ["0"]:
                break
            # 2) Allow split low-order 3-digit box (e.g. '00'+'0'='000', or split '9 5' | '8' = '958'), else stop at <3-digit note noise
            if (
                len(joined_digits) >= 2
                and any(len(x) == 3 and set(x) != {"1"} for x in joined_digits[:-1])
                and len(joined_digits[-1]) in (1, 2)
                and len(d_str) == 3 - len(joined_digits[-1])
                and "," not in raw_str
            ):
                joined_digits[-1] = joined_digits[-1] + d_str
                raw_cells_kept[-1] = f"{raw_cells_kept[-1]} {raw_str}"
                if "円" in raw_str:
                    seen_yen_box = True
                continue
            if (
                len(joined_digits) >= 2
                and any(len(x) == 3 for x in joined_digits)
                and len(joined_digits[-1]) == 3
                and len(d_str) < 3
                and "," not in raw_str
                and "円" not in raw_str
                and not all(
                    x in ("100", "111", "196", "197", "198", "199", "200", "202") and not re.search(r"\d\s+\d", rc)
                    for x, rc in zip(joined_digits, raw_cells_kept)
                )
            ):
                if set(d_str) == {"0"} and len(d_str) == 2 and seen_yen_box is False:
                    joined_digits.append(d_str)
                    raw_cells_kept.append(raw_str)
                    continue
                if seen_yen_box is False and len(d_str) in (1, 2):
                    nxt_raw = next((c for c in clean_cells[idx_c + 1 :] if c), None)
                    if nxt_raw and re.fullmatch(r"[\d\s\|Iｌ円]+", nxt_raw) and not _EMPTY_MILLION_HDR_RE.match(re.sub(r"\s+", "", nxt_raw)):
                        nxt_d = _extract_digits_from_cell(nxt_raw, strip_units=True)
                        if nxt_d and len(d_str) + len(nxt_d) == 3:
                            joined_digits.append(d_str)
                            raw_cells_kept.append(raw_str)
                            continue
                break
            if (
                len(joined_digits) >= 2
                and len(joined_digits[-1]) == 3
                and d_str == "0000"
                and "," not in raw_str
            ):
                break
            joined_digits.append(d_str)
            raw_cells_kept.append(raw_str)
            if d_str == "0" and len(joined_digits) == 1:
                break

    if not joined_digits:
        return None
    # A cell containing a comma-grouped integer (e.g. '161,429' or border-tainted '2,938,2098') is a complete amount
    for d, raw_c in zip(joined_digits, raw_cells_kept):
        raw_c_clean = _CELL_HEADER_NOISE_RE.sub(" ", raw_c.strip())
        if re.search(r"-{3,}|\){3,}", raw_c_clean):
            continue
        raw_c_clean = re.sub(r"^([^\n]*?\d[\d,\.\s]*\s*円)\s+\d[\d,\.\s]*\s*人.*$", r"\1", raw_c_clean)
        raw_c_clean = re.sub(r"^\s*(\d{1,3},\s*(?:0{4}|\d0{3}))\s+\d{1,4}\s*$", r"\1", raw_c_clean)
        raw_c_clean = re.sub(r"(\d{1,3}(?:,\s*\d{3})+)\.00(?!\d)", r"\1", raw_c_clean)
        raw_c_clean = re.sub(r"(\d{1,3}(?:,\s*\d{3}){2,}),\s*00(?!\d)", r"\1", raw_c_clean)
        m_rep3_2 = re.fullmatch(r"[¥￥□\s]*(\d{3}),\s*(\d{3}),\s*(\d{2})[)\]\s円]*", raw_c_clean)
        if m_rep3_2 and m_rep3_2.group(1) == m_rep3_2.group(2) and m_rep3_2.group(1) != "000":
            return int(m_rep3_2.group(1) + m_rep3_2.group(3) + "0")
        m_rep4 = re.fullmatch(
            r"[¥￥□\s]*(\d{1,3}),\s*(\d{3}),\s*(\d{3}),\s*(\d{3})[)\]\s円]*",
            raw_c_clean,
        )
        if m_rep4:
            g0, g1, g2, g3 = m_rep4.groups()
            if g1 == g2 and g1 != "000":
                return int(g0 + g1 + g3)
            if g2 == g3 and g2 != "000":
                return int(g0 + g1 + g2)
        m_tail4_single = re.fullmatch(r"[¥￥\s円]*(\d{1,3}),\s*0{4}[¥￥\s円]*", raw_c_clean)
        if m_tail4_single and len(joined_digits) == 1:
            return int(m_tail4_single.group(1) + "000")
        m_trim = re.search(r"(\d{1,3}(?:,\s*\d{3})*),\s*(\d{3})\d+$", raw_c_clean)
        if m_trim:
            val_trim = int((m_trim.group(1) + m_trim.group(2)).replace(",", "").replace(" ", ""))
            if 0 < val_trim <= 999_999_999_999:
                return val_trim
        # Clipped rightmost digit after comma (e.g. '61,60' -> 61,600) ONLY for standalone 1-cell amounts
        if len(joined_digits) == 1:
            m_clip = re.fullmatch(r"[¥￥\s円]*(\d{1,3}(?:,\s*\d{3})*,\s*\d{2})\s*", raw_c_clean)
            if m_clip:
                v_clip = int(re.sub(r"[^\d]", "", m_clip.group(1)))
                if 0 < v_clip * 10 <= 999_999_999_999:
                    return v_clip * 10
        if (
            len(joined_digits) >= 2
            and not (raw_c_clean.strip() == "1,000" and len(joined_digits) >= 3 and len(joined_digits[-1]) == 3)
            and re.search(r"\d{1,3}(?:,\s*\d{3})+", raw_c_clean)
            and d.isdigit()
            and 0 < int(d) <= 999_999_999_999
        ):
            return int(d)
    # Filter box-border artifacts in empty high-order boxes (e.g. '1 1 1', '100', '196'..'199', or >3-digit noise)
    if len(joined_digits) >= 2:
        cleaned_boxes: List[str] = []
        cleaned_raw_kept: List[str] = []
        for idx, (d, raw_c) in enumerate(zip(joined_digits, raw_cells_kept)):
            if len(d) > 3:
                if idx > 0 and d.startswith("000"):
                    d = "000"
                elif (
                    len(d) == 4
                    and idx == len(joined_digits) - 1
                    and bool(cleaned_boxes)
                    and re.fullmatch(r"[\s\|]*\d{3}\s+[1Iｌ][\s\|]*", unicodedata.normalize("NFKC", raw_c))
                ):
                    d = d[:3]
                elif (
                    len(d) == 4
                    and d[0] in ("1", "4")
                    and set(d) != {"1"}
                    and (
                        (idx == len(joined_digits) - 2 and len(joined_digits[-1]) == 3 and not cleaned_boxes)
                        or (idx == len(joined_digits) - 1 and bool(cleaned_boxes))
                    )
                ):
                    d = d[1:]
                elif idx == len(joined_digits) - 2 and len(joined_digits[-1]) == 3:
                    m_tail_sp = re.search(
                        r"\d+[,\.]\d\s+([1-9](?:\s+\d){0,2})\s*$",
                        unicodedata.normalize("NFKC", raw_c),
                    )
                    if m_tail_sp:
                        d = re.sub(r"\s+", "", m_tail_sp.group(1))
                    else:
                        continue
                elif (
                    len(d) == 6
                    and idx == len(joined_digits) - 1
                    and bool(cleaned_boxes)
                    and not (set(d) <= {"0"})
                    and "," not in raw_c
                    and "." not in raw_c
                ):
                    cleaned_boxes.append(d[:3])
                    cleaned_raw_kept.append(raw_c)
                    cleaned_boxes.append(d[3:])
                    cleaned_raw_kept.append(raw_c)
                    continue
                elif (
                    4 <= len(d) <= 12
                    and set(d) != {"1"}
                    and idx == len(joined_digits) - 1
                    and "\n" not in raw_c
                    and all(x in ("1", "11", "111") for x in joined_digits[:idx])
                ):
                    cleaned_boxes = [d]
                    cleaned_raw_kept = [raw_c]
                    continue
                else:
                    continue
            is_3_ones = bool(re.fullmatch(r"[\s\|Iｌ]*1(?:\s+1){2,}[\s\|]*", raw_c.replace("\n", " ")))
            is_2_ones = bool(re.fullmatch(r"[\s\|Iｌ]*1\s+1[\s\|]*", raw_c.replace("\n", " ")))
            if is_3_ones and idx < len(joined_digits) - 1 and not cleaned_boxes:
                continue
            if is_2_ones and idx < len(joined_digits) - 1 and not cleaned_boxes and (
                idx <= len(joined_digits) - 3 or len(joined_digits[idx + 1]) < 3
            ):
                continue
            if (
                d in {"11", "111"}
                and idx < len(joined_digits) - 1
                and len(joined_digits[idx + 1]) < 3
                and not cleaned_boxes
            ):
                continue
            cleaned_boxes.append(d)
            cleaned_raw_kept.append(raw_c)
        # Drop leading comma noise '1,000' on 3+ split-box rows (e.g. '1,000 | 5 | 407 | 476')
        if (
            len(cleaned_boxes) >= 3
            and cleaned_raw_kept[0].strip() == "1,000"
            and len(cleaned_boxes[-1]) == 3
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        # Drop leading single-cell border '1'/'11'/'111' on 5+ box sums (e.g. '1 | 10 | 402 | 987 | 543')
        if (
            len(cleaned_boxes) >= 5
            and cleaned_boxes[0] in ("1", "11", "111")
            and all(len(x) == 3 for x in cleaned_boxes[-3:])
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        # Reject rows composed solely of unspaced empty-box noise ('10', '100', '196'..'199')
        if len(cleaned_boxes) >= 2 and all(
            b in ("10", "100", "196", "197", "198", "199") and not re.search(r"\d\s+\d", rc)
            for b, rc in zip(cleaned_boxes, cleaned_raw_kept)
        ):
            return None
        # Drop leading '10 | 10' empty-box noise before 2+ spaced 3-digit money boxes (e.g. '10 | 10 | 9 2 6 | 6 5 4')
        if (
            len(cleaned_boxes) >= 4
            and cleaned_boxes[0] == "10"
            and cleaned_boxes[1] == "10"
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and not re.search(r"\d\s+\d", cleaned_raw_kept[1])
            and all(len(x) == 3 and bool(re.search(r"\d\s+\d", rc)) for x, rc in zip(cleaned_boxes[2:], cleaned_raw_kept[2:]))
        ):
            cleaned_boxes = cleaned_boxes[2:]
            cleaned_raw_kept = cleaned_raw_kept[2:]
        # Drop leading short decimal cell before 2+ 3-digit boxes (e.g. '11.5 | 1 0 2 | 0 0 0')
        if (
            len(cleaned_boxes) >= 3
            and re.fullmatch(r"\d{1,2}\.\d", cleaned_raw_kept[0].strip())
            and all(len(x) == 3 for x in cleaned_boxes[1:])
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        # Drop leading '111' unspaced box noise before 2+ spaced/clean boxes on 3+ box rows (e.g. '111 | 170 | 0 | 00')
        if (
            len(cleaned_boxes) == 3
            and cleaned_boxes[0] == "111"
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and all(len(x) == 3 for x in cleaned_boxes[1:])
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        # Drop leading unspaced empty-box OCR noise '100'/'196'..'199' (and leading '10' before it) at high-order 4+ box positions
        popped_hi_noise = False
        if (
            len(cleaned_boxes) >= 4
            and cleaned_boxes[0] == "10"
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and cleaned_boxes[1] in ("100", "196", "197", "198", "199")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[1])
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
            popped_hi_noise = True
        while (
            len(cleaned_boxes) >= 4
            and cleaned_boxes[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and set("".join(cleaned_boxes[1:])) != {"0"}
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
            popped_hi_noise = True
        if (
            popped_hi_noise
            and len(cleaned_boxes) >= 3
            and cleaned_boxes[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and set("".join(cleaned_boxes[1:])) != {"0"}
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        if (
            len(cleaned_boxes) == 3
            and cleaned_boxes[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and cleaned_boxes[1] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and not re.search(r"\d\s+\d", cleaned_raw_kept[1])
        ):
            cleaned_boxes = cleaned_boxes[2:]
            cleaned_raw_kept = cleaned_raw_kept[2:]
        elif (
            len(cleaned_boxes) == 3
            and cleaned_boxes[0] in ("196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[0])
            and any(len(b) == 3 and bool(re.search(r"\d\s+\d", rc)) for b, rc in zip(cleaned_boxes[1:], cleaned_raw_kept[1:]))
        ):
            cleaned_boxes.pop(0)
            cleaned_raw_kept.pop(0)
        # Drop trailing unspaced '100'/'111'/'196'..'199' right-margin box hallucination after spaced 3-digit money boxes
        if (
            len(cleaned_boxes) >= 3
            and cleaned_boxes[-1] in ("100", "111", "196", "197", "198", "199")
            and not re.search(r"\d\s+\d", cleaned_raw_kept[-1])
            and any(len(b) == 3 and bool(re.search(r"\d\s+\d", rc)) for b, rc in zip(cleaned_boxes[:-1], cleaned_raw_kept[:-1]))
        ):
            cleaned_boxes.pop()
            cleaned_raw_kept.pop()
        joined_digits = cleaned_boxes
    if not joined_digits:
        return None
    raw_joined = "".join(joined_digits)
    full_num = raw_joined.lstrip("0")
    if not full_num:
        # Only a single '0' is a valid zero amount; '00'/'000'/multi-box zeros are suspicious and rejected
        return 0 if (allow_zero and raw_joined == "0") else None
    if len(full_num) > 12:
        return None
    val = int(full_num)
    if 0 < val <= 999_999_999_999:
        return val
    return None


def extract_row_amount_candidates(
    cells: Sequence[str],
    allow_zero: bool = True,
    include_summary_trims: bool = True,
) -> List[int]:
    """Generate ordered unique amount candidates for equation-constrained reconciliation."""
    cands: List[int] = []

    def _add(val: Optional[int]) -> None:
        if val is None or val < 0 or val > 999_999_999_999:
            return
        if val == 0 and not allow_zero:
            return
        if val not in cands:
            cands.append(val)

    raw_cell_list = list(cells)
    cell_list = [strip_strikethrough_tags(c) for c in raw_cell_list]
    _add(join_split_amount_cells(cell_list, allow_zero=allow_zero))

    # Collect formatted amounts within each cell (handles double-strikethrough multi-value and clipped/typo comma cells)
    clean_cell_list: List[str] = []
    for raw in cell_list:
        for mv in _split_multi_number_cell_candidates(raw):
            _add(mv)
        raw_s = unicodedata.normalize("NFKC", raw or "").strip()
        if not raw_s:
            continue
        if clean_cell_list and _is_trailing_remark_or_label_cell(raw_s):
            break
        hdr_comp = re.sub(r"[\s\|｜\(\)（）'\"]+", "", raw_s)
        if _EMPTY_MILLION_HDR_RE.match(hdr_comp):
            clean_cell_list.clear()
        clean_cell_list.append(raw_s)
        # Skip right-margin remark '○○○円' / '4.261,000円' cell if previous cells already formed split boxes
        if (
            (len(clean_cell_list) >= 3 or (len(clean_cell_list) == 2 and len(re.sub(r"[^\d]", "", clean_cell_list[0])) >= 4))
            and re.fullmatch(r"[¥￥\s]*\d{1,3}(?:[,\.]\s*\d{3})+\s*円\s*", raw_s)
        ):
            continue
        raw_s = _CELL_HEADER_NOISE_RE.sub(" ", raw_s)
        raw_s = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", raw_s)
        raw_s = re.sub(r"(?<=\d)\s*,\s*(?=\d)", ",", raw_s)
        # Handle mid-number 4..5-zero / 4-repeated-digit comma typo (e.g. '3,0000, 000' -> 3,000,000; '8,000,00000' -> 8,000,000)
        if re.search(r",\s*0{4,5}\s*(?:,|$)", raw_s):
            fixed_mid = re.sub(r"(\d{1,3},\s*)0{4,5}(?=\s*,\s*\d{3})", r"\g<1>000", raw_s)
            fixed_mid = re.sub(r"((?:\d{1,3},\s*)+)0{4,5}(?!\d)", r"\g<1>000", fixed_mid)
            if not include_summary_trims:
                raw_s = fixed_mid
            else:
                d_fm = re.sub(r"[^\d]", "", fixed_mid)
                if d_fm.isdigit():
                    _add(int(d_fm))
        if re.search(r"(\d),\s*(\d)\2{3}\s*,\s*\d{3}", raw_s):
            fixed_rep = re.sub(r"(\d,\s*)(\d)\2{3}(?=\s*,\s*\d{3})", r"\g<1>\2\2\2", raw_s)
            if not include_summary_trims:
                raw_s = fixed_rep
            else:
                d_fr = re.sub(r"[^\d]", "", fixed_rep)
                if d_fr.isdigit():
                    _add(int(d_fr))
        if re.search(r"(?:^|\s)\d{1,3}(?:\s+\d{3})*\s+(\d)\1{3}(?=\s|$)", raw_s):
            fixed_sp_rep = re.sub(r"(\d{1,3}(?:\s+\d{3})*\s+)(\d)\2{3}(?=\s|$)", r"\g<1>\2\2\2", raw_s)
            d_fsr = re.sub(r"[^\d]", "", fixed_sp_rep)
            if d_fsr.isdigit():
                _add(int(d_fsr))
        # Handle clipped rightmost digit after comma (e.g. '61,60' -> 61600, 6160)
        for mc in re.finditer(r"(?<!\d)(\d{1,3}(?:,\s*\d{3})*,\s*\d{2})(?!\d)", raw_s):
            vc = int(re.sub(r"[^\d]", "", mc.group(1)))
            _add(vc * 10)
            _add(vc)
        # Handle ungrouped 4..7-digit prefix before ',ddd' (e.g. '42599,136' -> 42599136, '4954,379' -> 4954379)
        for mu in re.finditer(r"(?<!\d)(\d{4,7},\s*\d{3}(?:,\s*\d{3})*)(?!\d)", raw_s):
            _add(int(re.sub(r"[,\s]", "", mu.group(1))))
        # Handle 4-digit middle comma group with doubled/tripled stutter digit (e.g. '37,6444,757' -> 37644757)
        for ms in re.finditer(r"(?<!\d)(\d{1,3}),\s*(\d{4}),\s*(\d{3}(?:,\s*\d{3})*)(?!\d)", raw_s):
            g_mid = ms.group(2)
            for idx_d in range(3):
                if g_mid[idx_d] == g_mid[idx_d + 1]:
                    fixed_mid3 = g_mid[:idx_d] + g_mid[idx_d + 1 :]
                    _add(int(ms.group(1) + fixed_mid3 + re.sub(r"[,\s]", "", ms.group(3))))
        comma_vals: List[int] = []
        for m in re.finditer(r"(\d{1,3}(?:[,\.]\s*\d{3})+?(?=[,\.]\s+\d{1,3}[,\.]\d{3}|\s|$))(?:(\d+))?", raw_s):
            base_val = int(re.sub(r"[,\.\s]", "", m.group(1)))
            _add(base_val)
            comma_vals.append(base_val)
            parts_c = [re.sub(r"\s+", "", p) for p in re.split(r"[,\.]", m.group(1)) if re.sub(r"\s+", "", p)]
            if len(parts_c) == 3 and all(p.isdigit() for p in parts_c):
                g0, g1, g2 = parts_c
                if g0 == g1 and g0 != "000":
                    if len(g2) == 2:
                        _add(int(g0 + g2 + "0"))
                    _add(int(g0 + g2))
                if g1 == g2 and g1 != "000":
                    _add(int(g0 + g1))
            if len(parts_c) == 4 and all(p.isdigit() for p in parts_c):
                g0, g1, g2, g3 = parts_c
                if g1 == g2 and g1 != "000":
                    _add(int(g0 + g1 + g3))
                    _add(int(g1 + g3))
                if g2 == g3 and g2 != "000":
                    _add(int(g0 + g1 + g2))
            if m.group(2) and not _split_multi_number_cell_candidates(raw_s):
                _add(int(re.sub(r"[,\.\s]", "", m.group(0))))
        if len(comma_vals) >= 2 and len(set(comma_vals)) >= 2:
            _add(sum(comma_vals))
        if re.search(r"0{4,5}", raw_s):
            fixed_zero = re.sub(r"0{4,5}", "000", raw_s)
            d_fz = re.sub(r"[^\d]", "", fixed_zero)
            if d_fz.isdigit():
                _add(int(d_fz))
            m_tail4 = re.fullmatch(r"[¥￥\s円]*(\d{1,3}),\s*0{4}(?!0)[¥￥\s円]*", raw_s.strip())
            if m_tail4:
                _add(int(m_tail4.group(1) + "0000"))
                _add(int(m_tail4.group(1) + "000000"))

    # Alternate split-box joins: with leading box kept (e.g. '11' in 11,031,361) and without leading '1'/'11'/'111'
    boxes: List[str] = []
    box_raws: List[str] = []
    seen_yen = False
    for raw in clean_cell_list:
        if seen_yen:
            break
        rs = unicodedata.normalize("NFKC", raw or "").strip()
        if len(boxes) >= 2 and re.fullmatch(r"[¥￥\s]*\d{1,3}(?:,\s*\d{3})+\s*円\s*", rs):
            break
        if boxes and re.fullmatch(r"(?:0|1|10),\s*00", rs):
            break
        d = _extract_digits_from_cell(rs, strip_units=True)
        if not boxes and re.fullmatch(r"1\s*円", rs):
            continue
        if "円" in rs and (
            len(boxes) >= 1
            or "," in rs
            or (d is not None and len(d) >= 3)
            or (re.search(r"\d\s*円", rs) and not re.fullmatch(r"1\s*円", rs))
        ):
            seen_yen = True
        if not d and any(int(x) > 0 for x in boxes if x.isdigit()):
            mc = rs.count("○") + rs.count("〇")
            if mc in (2, 3) and re.fullmatch(r"[\s○〇|｜]+", rs):
                d = "0" * mc
        if d:
            if (
                len(boxes) >= 2
                and len(boxes[-1]) in (1, 2)
                and len(d) == 3 - len(boxes[-1])
                and "," not in rs
            ):
                boxes[-1] = boxes[-1] + d
                box_raws[-1] = f"{box_raws[-1]} {rs}"
                seen_yen = True
                continue
            if (
                len(boxes) >= 2
                and any(len(x) == 3 for x in boxes)
                and len(boxes[-1]) == 3
                and len(d) < 3
                and "," not in rs
                and "円" not in rs
                and not all(
                    x in ("100", "111", "196", "197", "198", "199", "200", "202") and not re.search(r"\d\s+\d", rc)
                    for x, rc in zip(boxes, box_raws)
                )
            ):
                if set(d) == {"0"} and len(d) == 2:
                    boxes.append(d)
                    box_raws.append(rs)
                    continue
                boxes_nxt = None
                cur_pos = clean_cell_list.index(raw) if raw in clean_cell_list else -1
                if cur_pos >= 0:
                    for c_after in clean_cell_list[cur_pos + 1 :]:
                        cn = unicodedata.normalize("NFKC", c_after or "").strip()
                        if cn:
                            boxes_nxt = cn
                            break
                if (
                    boxes_nxt
                    and re.fullmatch(r"[\d\s\|Iｌ円]+", boxes_nxt)
                    and not _EMPTY_MILLION_HDR_RE.match(re.sub(r"\s+", "", boxes_nxt))
                ):
                    nxt_d2 = _extract_digits_from_cell(boxes_nxt, strip_units=True)
                    if nxt_d2 and len(d) + len(nxt_d2) == 3:
                        boxes.append(d)
                        box_raws.append(rs)
                        continue
                break
            if (
                len(boxes) >= 2
                and len(boxes[-1]) == 3
                and d == "0000"
                and "," not in rs
            ):
                break
            boxes.append(d)
            box_raws.append(rs)
    if len(boxes) >= 2 and all(len(b) <= 3 for b in boxes):
        joined_boxes = "".join(boxes).lstrip("0")
        if joined_boxes:
            _add(int(joined_boxes))
        if any("百万" in r and re.search(r"百万\s*1(?:\s|$)", r) for r in box_raws):
            alt_boxes = [b for b, r in zip(boxes, box_raws) if not ("百万" in r and b == "1")]
            if alt_boxes:
                rem_u = "".join(alt_boxes).lstrip("0")
                if rem_u:
                    _add(int(rem_u))
        if box_raws and re.fullmatch(r"百\d", box_raws[0].strip()):
            rem_hyaku = "".join(boxes[1:]).lstrip("0")
            if rem_hyaku:
                _add(int(rem_hyaku))
        for drop_k in (1, 2):
            is_border_box0 = (
                boxes[0] == "111"
                or (boxes[0] == "11" and (include_summary_trims or len(boxes) >= 3 or len(boxes[1]) < 3))
                or (
                    drop_k == 1
                    and len(boxes) >= 3
                    and len(boxes[-1]) == 3
                    and len(boxes[-2]) == 3
                    and len(boxes[0]) <= 2
                    and boxes[0].startswith(("1", "4"))
                )
                or (include_summary_trims and set(boxes[0]) == {"1"})
            )
            if len(boxes) > drop_k and is_border_box0:
                rem = "".join(boxes[drop_k:]).lstrip("0")
                if rem:
                    _add(int(rem))
        if len(boxes) >= 4:
            left_main = "".join(boxes[:-2]).lstrip("0")
            if left_main:
                _add(int(left_main))
        if len(boxes) >= 3 and boxes[-1] in ("100", "111", "196", "197", "198", "199") and not re.search(r"\d\s+\d", box_raws[-1]):
            trim_r = "".join(boxes[:-1]).lstrip("0")
            if trim_r:
                _add(int(trim_r))
        b_hi, br_hi = list(boxes), list(box_raws)
        popped_hi = False
        while (
            len(b_hi) >= 3
            and b_hi[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", br_hi[0])
            and set("".join(b_hi[1:])) != {"0"}
        ):
            b_hi.pop(0)
            br_hi.pop(0)
            popped_hi = True
            rem_hi = "".join(b_hi).lstrip("0")
            if rem_hi:
                _add(int(rem_hi))
            if len(b_hi) >= 3 and b_hi[-1] in ("100", "111", "196", "197", "198", "199") and not re.search(r"\d\s+\d", br_hi[-1]):
                rem_hi2 = "".join(b_hi[:-1]).lstrip("0")
                if rem_hi2:
                    _add(int(rem_hi2))
        if (
            popped_hi
            and len(b_hi) >= 3
            and b_hi[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", br_hi[0])
            and set("".join(b_hi[1:])) != {"0"}
        ):
            b_hi.pop(0)
            br_hi.pop(0)
            rem_hi3 = "".join(b_hi).lstrip("0")
            if rem_hi3:
                _add(int(rem_hi3))
        if (
            len(boxes) >= 3
            and boxes[0] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and boxes[1] in ("100", "111", "196", "197", "198", "199", "200", "202")
            and not re.search(r"\d\s+\d", box_raws[0])
            and not re.search(r"\d\s+\d", box_raws[1])
            and set("".join(boxes[2:])) != {"0"}
        ):
            rem_hi4 = "".join(boxes[2:]).lstrip("0")
            if rem_hi4:
                _add(int(rem_hi4))
        if include_summary_trims:
            if len(boxes[0]) >= 2 and boxes[0].startswith(("1", "4")):
                alt_first = boxes[0][1:]
                rem = (alt_first + "".join(boxes[1:])).lstrip("0")
                if rem:
                    _add(int(rem))
    elif len(boxes) >= 2 and len(boxes[0]) == 4 and len(boxes[1]) == 3 and boxes[0].startswith(("1", "4")) and set(boxes[0]) != {"1"}:
        rem4 = (boxes[0][1:] + "".join(boxes[1:])).lstrip("0")
        if rem4:
            _add(int(rem4))
    elif (
        include_summary_trims
        and len(boxes) >= 2
        and len(boxes[-1]) in (4, 5)
        and "1" in boxes[-1]
        and all(len(b) <= 3 for b in boxes[:-1])
    ):
        last_b = boxes[-1]
        ones_pos = [idx_1 for idx_1, ch_1 in enumerate(last_b) if ch_1 == "1"]
        drop_cnt = len(last_b) - 3
        if len(ones_pos) >= drop_cnt:
            for idxs in itertools.combinations(ones_pos, drop_cnt):
                idx_set = set(idxs)
                alt3 = "".join(ch_c for idx_c, ch_c in enumerate(last_b) if idx_c not in idx_set)
                rem_mid1 = ("".join(boxes[:-1]) + alt3).lstrip("0")
                if rem_mid1:
                    _add(int(rem_mid1))
                if len(boxes) >= 3 and set(boxes[0]) == {"1"}:
                    rem_trim0 = ("".join(boxes[1:-1]) + alt3).lstrip("0")
                    if rem_trim0:
                        _add(int(rem_trim0))

    if (
        include_summary_trims
        and len(boxes) >= 3
        and all(len(b) <= 3 for b in boxes[:-1])
        and len(boxes[-2]) == 3
        and len(boxes[-1]) >= 4
    ):
        trim_r4 = "".join(boxes[:-1]).lstrip("0")
        if trim_r4:
            _add(int(trim_r4))

    if include_summary_trims:
        for base_v in list(cands):
            if base_v >= 100:
                _add(base_v // 10)
        if any("⟦STRIKE:" in str(rc or "") for rc in raw_cell_list):
            alt_struck_cells: List[str] = []
            for rc in raw_cell_list:
                unst, st = split_unstruck_and_struck(str(rc or ""))
                alt_struck_cells.append(st if st.strip() else unst)
            _add(join_split_amount_cells(alt_struck_cells, allow_zero=allow_zero))
    return cands


def is_suspicious_multi_zero_cells(cells: Sequence[str]) -> bool:
    """Return True if split/single amount cells contain 2+ zeros with no non-zero digit ('00', '000', '00|00|0')."""
    digit_chunks: List[str] = []
    seen_yen = False
    for raw in cells:
        if seen_yen:
            break
        raw_str = unicodedata.normalize("NFKC", raw or "").strip()
        if "円" in raw_str:
            seen_yen = True
        for line in raw_str.splitlines():
            norm = unicodedata.normalize("NFKC", line or "")
            cleaned = re.sub(r"[\s\.,\-ー―_¥￥円/|｜\[\]\(\)\{\}'’\"`]+", "", norm)
            if cleaned.isdigit():
                digit_chunks.append(cleaned)
    joined = "".join(digit_chunks)
    return len(joined) >= 2 and set(joined) == {"0"}


def parse_son1_cover(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> List[Dict[str, Any]]:
    """Extract organization name and category marks from page 1 (その1 表紙)."""
    all_lines: List[Tuple[str, float]] = []
    for row in recognized_grid:
        non_empty = [(normalize_text(t), c) for t, c in row if normalize_text(t)]
        if non_empty:
            joined = " | ".join(t for t, _ in non_empty if t)
            conf = float(min(c for _, c in non_empty))
            all_lines.append((joined, conf))

    if not all_lines and fallback_text:
        for ln in fallback_text.splitlines():
            nt = normalize_text(ln)
            if nt:
                all_lines.append((nt, 1.0))

    org_name: Optional[str] = None
    org_name_conf = 1.0
    categories: List[str] = []
    cat_conf = 1.0

    for idx, (line, conf) in enumerate(all_lines):
        if "政治団体の名称" in line and org_name is None:
            after = line.split("政治団体の名称", 1)[1].lstrip(" |:：")
            if after and len(after) >= 2 and "ふりがな" not in after:
                org_name = after
                org_name_conf = conf
            elif idx + 1 < len(all_lines):
                cand = all_lines[idx + 1][0]
                if "区分" not in cand and "所在地" not in cand:
                    org_name = cand
                    org_name_conf = all_lines[idx + 1][1]

        for cat in _ORG_CATEGORY_CHOICES:
            if (f"■{cat}" in line or f"■ {cat}" in line or f"☑{cat}" in line or f"●{cat}" in line) and cat not in categories:
                categories.append(cat)
                cat_conf = min(cat_conf, conf)

    out: List[Dict[str, Any]] = []
    section = FORM_SPECS[1]["title"]
    if org_name:
        out.append(
            {
                "section_type": section,
                "item_name": "政治団体の名称",
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": org_name,
                "address": None,
                "occupation": None,
                "remarks": None,
                "raw_text": f"政治団体の名称 | {org_name}",
                "confidence": org_name_conf,
            }
        )
    if categories:
        cat_str = "・".join(categories)
        out.append(
            {
                "section_type": section,
                "item_name": "政治団体の区分",
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": cat_str,
                "raw_text": f"政治団体の区分 | {cat_str}",
                "confidence": cat_conf,
            }
        )

    # Fallback: preserve informative lines if structured labels weren't matched
    if not out:
        for line, conf in all_lines[:20]:
            out.append(
                {
                    "section_type": section,
                    "item_name": line[:80],
                    "amount_candidates": [],
                    "date_str": None,
                    "payer_or_payee": None,
                    "address": None,
                    "occupation": None,
                    "remarks": None,
                    "raw_text": line,
                    "confidence": conf,
                }
            )
    return out


_SON13_KEYWORDS = (
    "経常経費",
    "人件費",
    "光熱水費",
    "備品・消耗品費",
    "備品消耗品費",
    "事務所費",
    "政治活動費",
    "組織活動費",
    "選挙関係費",
    "機関紙誌",
    "宣伝事業費",
    "パーティー開催事業費",
    "その他の事業費",
    "調査研究費",
    "寄附・交付金",
    "寄附交付金",
    "その他の経費",
    "支出総額",
    "翌年への繰越額",
)

_SON2_DUAL_RIGHT_MARKERS = (
    "II",
    "Ⅱ",
    "支出総額",
    "支出額",
    "経常経費",
    "人件費",
    "(1)費",
    "光熱水費",
    "(2)水費",
    "備品",
    "事務所費",
    "(4)所費",
    "政治活動費",
    "組織活動費",
    "選挙関係費",
    "機関紙誌の発行事業費",
    "宣伝事業費",
    "政治資金パーティー開催事業費",
    "その他の事業費",
    "調査研究費",
    "寄附・交付金",
    "その他の経費",
    "翌年への繰越額",
)

_KANAGAWA_CODE_RE = re.compile(r"^(?:0[1-9]|1\d|2[0-5])$")
_KANAGAWA_ZERO_CODE_RE = re.compile(r"^0[1-9]$")


def _detect_pref_code_layout(recognized_grid: List[List[Tuple[str, float]]]) -> Dict[str, bool]:
    """Detect page-level Kanagawa (01..25), Chiba (0|[1-9]|0), or Osaka (0|1|0|0..9|0|0|0) code columns."""
    kanagawa_zero_codes: set = set()
    chiba_codes: set = set()
    osaka_codes: set = set()
    for row in recognized_grid or []:
        comps = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", c[0] or "")) for c in row]
        row_joined = "".join(comps)
        has_jp = bool(re.search(r"[\u3040-\u9fff]", row_joined))
        if not has_jp and not any(_KANAGAWA_ZERO_CODE_RE.fullmatch(cp) for cp in comps):
            continue
        for idx, cp in enumerate(comps):
            if _KANAGAWA_ZERO_CODE_RE.fullmatch(cp):
                kanagawa_zero_codes.add(cp)
                break
        for idx in range(len(comps) - 3):
            c0, c1, c2, c3 = comps[idx], comps[idx + 1], comps[idx + 2], comps[idx + 3]
            if (
                c0 in ("0", "1", "2")
                and len(c1) == 1 and c1.isdigit()
                and c2 == "0"
                and len(c3) == 1 and c3.isdigit()
                and 1 <= int(c0 + c1) <= 25
            ) or (c0 in ("8", "9") and c1 == "0" and c2 in ("0", "1") and c3 == "0"):
                osaka_codes.add((c0, c1, c2, c3))
                break
        for idx in range(len(comps) - 2):
            c0, c1, c2 = comps[idx], comps[idx + 1], comps[idx + 2]
            if c0 in ("0", "1", "2") and len(c1) == 1 and c1.isdigit() and c2 == "0":
                code_num = int(c0 + c1)
                if 1 <= code_num <= 25:
                    chiba_codes.add(code_num)
                    break
    is_osaka4 = len(osaka_codes) >= 4 and len(osaka_codes) >= len(chiba_codes) - 2
    return {
        "osaka4": is_osaka4,
        "kanagawa": len(kanagawa_zero_codes) >= 4,
        "chiba": (not is_osaka4) and len(chiba_codes) >= 4,
    }


def _strip_pref_code_from_row(
    cells: List[Tuple[str, float]],
    pref_layout: Optional[Dict[str, bool]],
) -> List[Tuple[str, float]]:
    """Strip Kanagawa/Chiba/Osaka4 row-code cells from a row while preserving preceding labels and trailing amounts."""
    if not pref_layout or not cells:
        return cells
    comps = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", c[0] or "")) for c in cells]
    if pref_layout.get("osaka4"):
        for idx in range(len(comps) - 3):
            c0, c1, c2, c3 = comps[idx], comps[idx + 1], comps[idx + 2], comps[idx + 3]
            if (
                c0 in ("0", "1", "2")
                and len(c1) == 1 and c1.isdigit()
                and c2 == "0"
                and len(c3) == 1 and c3.isdigit()
                and 1 <= int(c0 + c1) <= 25
            ) or (c0 in ("8", "9") and c1 == "0" and c2 in ("0", "1") and c3 == "0"):
                kept = [c for c in cells[:idx] if re.search(r"[\u3040-\u9fff]", unicodedata.normalize("NFKC", c[0] or ""))]
                return kept + list(cells[idx + 4 :])
    if pref_layout.get("chiba"):
        for idx in range(len(comps) - 2):
            c0, c1, c2 = comps[idx], comps[idx + 1], comps[idx + 2]
            if c0 in ("0", "1", "2") and len(c1) == 1 and c1.isdigit() and c2 == "0":
                if 1 <= int(c0 + c1) <= 25:
                    kept = [c for c in cells[:idx] if re.search(r"[\u3040-\u9fff]", unicodedata.normalize("NFKC", c[0] or ""))]
                    return kept + list(cells[idx + 3 :])
    if pref_layout.get("kanagawa"):
        for idx, cp in enumerate(comps):
            if not _KANAGAWA_CODE_RE.fullmatch(cp):
                continue
            # Ensure we do not strip a legitimate 2-digit amount after multi-box money cells already started
            if any(("," in (cells[p][0] or "") or "円" in (cells[p][0] or "") or len(re.sub(r"\D", "", comps[p])) >= 3 and re.search(r"\d\s+\d", unicodedata.normalize("NFKC", cells[p][0] or ""))) for p in range(idx)):
                break
            kept = [c for c in cells[:idx] if re.search(r"[\u3040-\u9fff]", unicodedata.normalize("NFKC", c[0] or ""))]
            return kept + list(cells[idx + 1 :])
    return cells


def _extract_summary_half_row(
    cells: List[Tuple[str, float]],
    section: str,
    keywords: Tuple[str, ...],
    pref_layout: Optional[Dict[str, bool]] = None,
) -> Optional[Dict[str, Any]]:
    raw_row_text = " | ".join(normalize_text(c[0]) or "" for c in cells if normalize_text(c[0]))
    if pref_layout:
        cells = _strip_pref_code_from_row(cells, pref_layout)
    texts = [normalize_text(c[0]) or "" for c in cells]
    non_empty = [t for t in texts if t]
    if not non_empty:
        return None
    conf = float(min(c[1] for c in cells if normalize_text(c[0])))

    # Pick first descriptive label and accumulate split multi-cell label tokens before amount columns
    label_idx = 0
    label = non_empty[0]
    for i, t in enumerate(texts):
        if not t:
            continue
        compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", t))
        if re.fullmatch(r"(?:I{1,2}|[ⅠⅡ]|[1-6]|[ア-オ]|\(\d+\))", compact):
            continue
        label_parts = [t]
        amt_start_idx = i + 1
        for j in range(i + 1, len(texts)):
            tj = texts[j]
            if not tj:
                amt_start_idx = j + 1
                continue
            tc = re.sub(r"\s+", "", unicodedata.normalize("NFKC", tj))
            if (
                re.search(r"\d{2,}|\d,\s*\d", tc)
                or re.fullmatch(r"[0-9゜\u309a°〇○|｜]+", tc)
                or bool(re.match(r"^\d+(?:\s|$)", unicodedata.normalize("NFKC", tj).strip()))
                or "円" in tc
                or _EMPTY_MILLION_HDR_RE.match(tc)
                or tc in ("十億", "千", "千億", "千円")
                or (re.search(r"\d", tc) and not re.search(r"[\u3040-\u9fff\)]", tc))
            ):
                break
            label_parts.append(tj)
            amt_start_idx = j + 1
        label = " ".join(label_parts)
        label_idx = amt_start_idx - 1
        break

    amt: Optional[int] = None
    cands_out: List[int] = []
    if label_idx + 1 < len(texts):
        amt = join_split_amount_cells(texts[label_idx + 1 :], allow_zero=True)
        if amt is not None:
            cands_out.append(amt)
        raw_tail_cells = [str(c[0] or "") for c in cells[label_idx + 1 :]]
        if any("⟦STRIKE:" in rc for rc in raw_tail_cells):
            for cv in extract_row_amount_candidates(raw_tail_cells, allow_zero=True, include_summary_trims=True):
                if cv not in cands_out:
                    cands_out.append(cv)
    if amt is None:
        for t in reversed(non_empty):
            t_norm = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", unicodedata.normalize("NFKC", t))
            cands = extract_amount_candidates(t_norm, require_currency_or_hundreds=True)
            if cands:
                amt = cands[-1]
                break
            m_dot = re.search(r"\b(\d{1,3}(?:\.\s*\d{3})+)\b", t_norm)
            if m_dot:
                amt = int(re.sub(r"[\.\s]", "", m_dot.group(1)))
                break
        if amt is None and any(re.fullmatch(r"[\s゜\u309a°〇○]+", unicodedata.normalize("NFKC", t)) for t in texts[label_idx + 1 :]):
            amt = 0

    compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", label))
    is_summary_key = any(kw in compact_lbl for kw in keywords)
    if not is_summary_key and amt is None:
        return None

    return {
        "section_type": section,
        "item_name": label,
        "amount_candidates": cands_out if cands_out else ([amt] if amt is not None else []),
        "date_str": None,
        "payer_or_payee": None,
        "address": None,
        "occupation": None,
        "remarks": None,
        "raw_text": raw_row_text or " | ".join(non_empty),
        "cleaned_raw_text": " | ".join(non_empty),
        "confidence": conf,
    }


def _find_dual_column_split(row: List[Tuple[str, float]]) -> Optional[int]:
    """Detect right-side expense start column index in a dual-column その2都 row."""
    seen_left_text = False
    for idx, (raw_txt, _conf) in enumerate(row):
        nt = normalize_text(raw_txt) or ""
        if not nt:
            continue
        compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", nt))
        if idx >= 2 and seen_left_text:
            if compact in ("II", "Ⅱ") or ("小計" in compact and "(ア" not in compact and "ア)" not in compact) or any(kw in compact for kw in _SON2_DUAL_RIGHT_MARKERS):
                # Include immediately preceding bare right-side section marker (e.g. '1', '2', '(1)')
                for p in range(idx - 1, max(1, idx - 3), -1):
                    pnt = normalize_text(row[p][0]) or ""
                    if not pnt:
                        continue
                    pc = re.sub(r"\s+", "", unicodedata.normalize("NFKC", pnt))
                    if re.fullmatch(r"(?:I{1,2}|[ⅠⅡ]|[1-6]|[ア-オ]|\(\d+\))", pc):
                        return p
                    break
                return idx
        seen_left_text = True
    return None


def parse_son2_summary(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Extract summary income/expense totals from その2（全国） or dual-column その2都."""
    section = FORM_SPECS[2]["title"]
    rows: List[Dict[str, Any]] = []
    income_total: Optional[int] = None
    all_keywords = _SONO2_KEYWORDS + _SON13_KEYWORDS + ("小計", "合計")
    pref_layout = _detect_pref_code_layout(recognized_grid)

    pending_prev_amount: Optional[int] = None
    for row in recognized_grid:
        split_idx = _find_dual_column_split(row)
        halves = [row[:split_idx], row[split_idx:]] if split_idx is not None else [row]
        if split_idx is None:
            row_for_amt = _strip_pref_code_from_row(row, pref_layout)
            texts_only = [normalize_text(c[0]) or "" for c in row_for_amt if normalize_text(c[0])]
            joined_s = " ".join(texts_only)
            if texts_only and not re.search(r"[\u3040-\u9fff]", joined_s):
                cand_amt = join_split_amount_cells(texts_only, allow_zero=True)
                if cand_amt is not None and not any(kw in joined_s for kw in all_keywords):
                    pending_prev_amount = cand_amt
                    continue
        for half in halves:
            rec = _extract_summary_half_row(half, section, all_keywords, pref_layout=pref_layout)
            if rec is None:
                continue
            if (not rec["amount_candidates"] or rec["amount_candidates"] == [0]) and pending_prev_amount is not None and pending_prev_amount > 0:
                rec["amount_candidates"] = [pending_prev_amount]
                pending_prev_amount = None
            elif not rec["amount_candidates"] and pending_prev_amount is not None:
                rec["amount_candidates"] = [pending_prev_amount]
                pending_prev_amount = None
            else:
                pending_prev_amount = None
            compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec["item_name"] or ""))
            if "収入総額" in compact_lbl and rec["amount_candidates"]:
                income_total = rec["amount_candidates"][0]
            rows.append(rec)
    return rows, income_total


def parse_son13_expense_summary(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Extract expense summary items and total from その13（支出の総括表）."""
    section = FORM_SPECS[13]["title"]
    rows: List[Dict[str, Any]] = []
    expense_total: Optional[int] = None
    keywords = _SON13_KEYWORDS + ("小計", "合計")
    pref_layout = _detect_pref_code_layout(recognized_grid)

    pending_prev_amount: Optional[int] = None
    for row in recognized_grid:
        row_for_amt = _strip_pref_code_from_row(row, pref_layout)
        texts_only = [normalize_text(c[0]) or "" for c in row_for_amt if normalize_text(c[0])]
        joined_s = " ".join(texts_only)
        if texts_only and not re.search(r"[\u3040-\u9fff]", joined_s):
            cand_amt = join_split_amount_cells(texts_only, allow_zero=True)
            if cand_amt is not None and not any(kw in joined_s for kw in keywords):
                pending_prev_amount = cand_amt
                continue
        rec = _extract_summary_half_row(row, section, keywords, pref_layout=pref_layout)
        if rec is None:
            continue
        if (not rec["amount_candidates"] or rec["amount_candidates"] == [0]) and pending_prev_amount is not None and pending_prev_amount > 0:
            rec["amount_candidates"] = [pending_prev_amount]
            pending_prev_amount = None
        elif not rec["amount_candidates"] and pending_prev_amount is not None:
            rec["amount_candidates"] = [pending_prev_amount]
            pending_prev_amount = None
        else:
            pending_prev_amount = None
        compact_lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec["item_name"] or ""))
        if ("合計" in compact_lbl or "支出総額" in compact_lbl) and rec["amount_candidates"]:
            expense_total = rec["amount_candidates"][0]
        rows.append(rec)
    return rows, expense_total


def parse_style15_no_receipt(
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse 15号様式（領収書等を徴し難かった支出の明細書）."""
    section = FORM_SPECS[1015]["title"]
    out: List[Dict[str, Any]] = []

    for row in recognized_grid:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue
        joined_compact = "".join(non_empty).replace(" ", "")
        if any(
            h in joined_compact
            for h in ("支出の目的", "領収書等を徴し難かった事情", "政治団体の名称", "会計責任者の氏名", "(注")
        ):
            continue
        if joined_compact in ("項目摘要", "項目金額年月日"):
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        conf = float(min(confs)) if confs else 1.0

        date_col: Optional[int] = None
        for idx, t in enumerate(texts):
            if t and _DATE_CELL_RE.search(t):
                date_col = idx
                break

        left_parts: List[str] = []
        amt_cands: List[int] = []
        scan_end = date_col if date_col is not None else len(texts)
        for idx in range(scan_end):
            t = texts[idx]
            if not t:
                continue
            if _is_row_index_token(t) and idx == 0:
                continue
            cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
            if cands and not _JP_CHARS_RE.search(t):
                amt_cands = cands
            elif not left_parts or (len(left_parts) == 1 and not amt_cands and not re.fullmatch(r"[\d,\.]+", t)):
                left_parts.append(t)
            else:
                amt_join = join_split_amount_cells(texts[idx:scan_end])
                if amt_join is not None and not amt_cands:
                    amt_cands = [amt_join]
                    break

        if not amt_cands and date_col is not None:
            joined_amt = join_split_amount_cells(texts[1:date_col])
            if joined_amt is not None:
                amt_cands = [joined_amt]

        item_name = " / ".join(left_parts) if left_parts else None
        date_str = texts[date_col] if date_col is not None else None
        remarks = " ".join(t for t in texts[date_col + 1 :] if t) if date_col is not None else None

        if not item_name and not amt_cands and not date_str:
            continue
        out.append(
            {
                "section_type": section,
                "item_name": item_name,
                "amount_candidates": amt_cands,
                "date_str": date_str,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": remarks or None,
                "raw_text": " | ".join(non_empty),
                "confidence": conf,
            }
        )
    return out, None


def parse_style16_purpose(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse 16号様式（振込明細書に係る支出目的書：金額列なし）."""
    section = FORM_SPECS[1016]["title"]
    out: List[Dict[str, Any]] = []

    source_rows = recognized_grid
    if not source_rows and fallback_text:
        source_rows = [[(ln, 1.0)] for ln in fallback_text.splitlines() if ln.strip()]

    for row in source_rows:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue
        joined_compact = "".join(non_empty).replace(" ", "")
        if any(
            h in joined_compact
            for h in ("振込明細書に係る支出目的書", "第16号様式", "第１６号様式", "支出の目的", "政治団体の名称", "会計責任者の氏名", "(注")
        ):
            continue
        if joined_compact in ("項目摘要", "項目", "摘要"):
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        conf = float(min(confs)) if confs else 1.0
        item_name = non_empty[0]
        remarks = " / ".join(non_empty[1:]) if len(non_empty) > 1 else None
        out.append(
            {
                "section_type": section,
                "item_name": item_name,
                "amount_candidates": [],
                "date_str": None,
                "payer_or_payee": None,
                "address": None,
                "occupation": None,
                "remarks": remarks,
                "raw_text": " | ".join(non_empty),
                "confidence": conf,
            }
        )
    return out, None


def _is_row_index_token(tok: str) -> bool:
    s = unicodedata.normalize("NFKC", tok or "").strip()
    s_clean = re.sub(r"[.\*・,、。]+$", "", s)
    if s_clean.isdigit() and len(s_clean) <= 5:
        return True
    parts = [re.sub(r"[.\*・,、。]+$", "", p) for p in s.split()]
    return bool(parts) and all(p.isdigit() and len(p) <= 4 for p in parts)


_TAIL_PUNCT_RE = re.compile(r"[\s、,\.\-・〃]+$")
_NAME_TAIL_BORDER_NOISE_RE = re.compile(r"(?<=[\u3040-\u30ff\u4e00-\u9fffA-Za-z\)）])\s+[1Iｌ\|/／\(（]+$")
_UNMATCHED_TAIL_DELIM_RE = re.compile(r"[/／\|｜\(（]+$")
_NOISY_PAREN_NUM_RE = re.compile(r"^[\(（]\d{1,4}[\)）]$")
_ASCII_WORDS_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_JP_CHARS_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def _clean_field_tail(val: Optional[str], field_name: Optional[str] = None) -> Optional[str]:
    """Strip trailing OCR punctuation/border/ditto artifacts from extracted text fields."""
    if not val:
        return val
    s = _TAIL_PUNCT_RE.sub("", val.strip()).strip()
    if field_name in ("payer_or_payee", "address"):
        s = _UNMATCHED_TAIL_DELIM_RE.sub("", s).strip()
    if field_name == "payer_or_payee":
        s = _NAME_TAIL_BORDER_NOISE_RE.sub("", s).strip()
        s = _UNMATCHED_TAIL_DELIM_RE.sub("", s).strip()
    s = _TAIL_PUNCT_RE.sub("", s).strip()
    return s or None


_DITTO_ONLY_TOKENS = frozenset({
    "〃", '"', "”", "“", "″", "′", "'", "''", "’", "‘", "〝", "〞",
    "!!", "!", "同上", "上同", "同上通り", "同左",
})
_DITTO_ONLY_RE = re.compile(r"^[〃\"””“″′'’‘〝〞,、・!\?]+$")


def _is_standalone_ditto(val: Optional[str]) -> bool:
    """Return True when a cell value is solely a ditto mark / repeat token."""
    comp = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", val or ""))
    if not comp:
        return False
    if comp in _DITTO_ONLY_TOKENS:
        return True
    return bool(_DITTO_ONLY_RE.fullmatch(comp))


def _is_noisy_field_value(field: str, val: Optional[str]) -> bool:
    """Return True when an extracted field value is recognizable OCR noise rather than real data."""
    if not val:
        return True
    s = val.strip()
    if not s or _is_standalone_ditto(s):
        return True
    if _NOISY_PAREN_NUM_RE.match(s):
        return True
    if s.count("(1)") >= 2 or s.count("（1）") >= 2:
        return True
    if re.search(r"\$\d*,{2,}", s) or re.search(r",{3,}", s) or re.search(r"(?:一一\s*){2,}", s):
        return True
    if not _JP_CHARS_RE.search(s) and len(_ASCII_WORDS_RE.findall(s)) >= 3:
        return True
    if field == "occupation" and (re.fullmatch(r"\d+", s) or (s.startswith(("(", "（")) and not s.endswith((")", "）")))):
        return True
    return False


def _same_entity_hint(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Heuristic similarity between two rows belonging to the same donor/payee subtotal group."""
    from difflib import SequenceMatcher
    from .entity_resolution.guards import _extract_municipalities, _extract_prefectures, check_structural_conflict

    name_a = re.sub(r"\s+", "", _clean_field_tail(a.get("payer_or_payee")) or "")
    name_b = re.sub(r"\s+", "", _clean_field_tail(b.get("payer_or_payee")) or "")
    is_num_a = bool(name_a and re.fullmatch(r"[\d\.\*\-,、・]+", name_a))
    is_num_b = bool(name_b and re.fullmatch(r"[\d\.\*\-,、・]+", name_b))
    valid_name_a = bool(name_a and not is_num_a and not _is_standalone_ditto(name_a))
    valid_name_b = bool(name_b and not is_num_b and not _is_standalone_ditto(name_b))

    # Never merge structurally distinct entities (e.g. different prefectures/municipalities/districts/koenkai names)
    if valid_name_a and valid_name_b:
        if check_structural_conflict(name_a, name_b) is not None:
            return False

    addr_a = re.sub(r"\s+", "", _clean_field_tail(a.get("address")) or "")
    addr_b = re.sub(r"\s+", "", _clean_field_tail(b.get("address")) or "")
    if len(addr_a) >= 4 and len(addr_b) >= 4:
        prefs_a = _extract_prefectures(addr_a)
        prefs_b = _extract_prefectures(addr_b)
        if prefs_a and prefs_b and prefs_a != prefs_b:
            return False
        munis_a = _extract_municipalities(addr_a)
        munis_b = _extract_municipalities(addr_b)
        if munis_a and munis_b and munis_a != munis_b:
            return False

    if len(addr_a) >= 6 and len(addr_b) >= 6:
        if addr_a == addr_b or SequenceMatcher(None, addr_a, addr_b).ratio() >= 0.78:
            if not (valid_name_a and valid_name_b):
                return True
            char_overlap = len(set(name_a) & set(name_b)) / max(1, len(set(name_a) | set(name_b)))
            if SequenceMatcher(None, name_a, name_b).ratio() >= 0.55 or char_overlap >= 0.60:
                return True

    if valid_name_a and valid_name_b:
        if name_a == name_b:
            return True
        if SequenceMatcher(None, name_a, name_b).ratio() >= 0.88:
            return True
    return False


def _is_connected_entity_group(rows: List[Dict[str, Any]]) -> bool:
    """Return True if all rows form a single connected component under _same_entity_hint."""
    if len(rows) < 2:
        return True
    visited = {0}
    queue = [0]
    while queue:
        cur = queue.pop()
        for nxt in range(len(rows)):
            if nxt not in visited and _same_entity_hint(rows[cur], rows[nxt]):
                visited.add(nxt)
                queue.append(nxt)
    return len(visited) == len(rows)


def consolidate_subtotal_group(group_rows: List[Dict[str, Any]]) -> None:
    """Unify payer_or_payee, address, and occupation across a subtotal group by confidence-weighted voting."""
    if len(group_rows) < 2:
        return

    for field in ("payer_or_payee", "address", "occupation"):
        stats: Dict[str, Dict[str, Any]] = {}
        for row in group_rows:
            cleaned = _clean_field_tail(row.get(field))
            if _is_noisy_field_value(field, cleaned):
                continue
            assert cleaned is not None
            canon_key = re.sub(r"[\s　〃]+", "", cleaned)
            if not canon_key:
                continue
            if field == "payer_or_payee" and re.fullmatch(r"[\d\.\*\-,、・]+", canon_key):
                continue
            conf = float(row.get("confidence") or 0.0)
            entry = stats.setdefault(canon_key, {"count": 0, "sum_conf": 0.0, "best_val": cleaned, "best_score": (-1.0, -1)})
            entry["count"] += 1
            entry["sum_conf"] += conf
            variant_score = (conf, len(cleaned))
            if variant_score > entry["best_score"]:
                entry["best_score"] = variant_score
                entry["best_val"] = cleaned

        if not stats:
            continue

        winner = max(
            stats.values(),
            key=lambda e: (e["count"], round(e["sum_conf"], 4), len(e["best_val"])),
        )
        canonical_val = winner["best_val"]
        for row in group_rows:
            row[field] = canonical_val


def _first_row_amount(row: Dict[str, Any]) -> Optional[int]:
    if row.get("amount") is not None:
        return int(row["amount"])
    cands = row.get("amount_candidates") or []
    return int(cands[0]) if cands else None


def _expand_merged_detail_rows(
    recognized_grid: List[List[Tuple[str, float]]],
) -> List[List[Tuple[str, float]]]:
    """Expand single super-cells containing multiple stacked dates+amounts into individual grid rows."""
    expanded: List[List[Tuple[str, float]]] = []
    for row in recognized_grid or []:
        date_cidx: Optional[int] = None
        date_matches: List[str] = []
        for idx, (txt, _cf) in enumerate(row):
            nt = unicodedata.normalize("NFKC", strip_strikethrough_tags(txt))
            ms = _DATE_CELL_RE.findall(nt)
            if len(ms) >= 2:
                date_cidx = idx
                date_matches = ms
                break
        if date_cidx is None:
            expanded.append(row)
            continue

        # Locate preceding amount cell(s) containing exactly len(date_matches) comma-formatted numbers
        amt_cidx: Optional[int] = None
        amt_tokens: List[str] = []
        for idx in range(date_cidx - 1, -1, -1):
            nt = unicodedata.normalize("NFKC", strip_strikethrough_tags(row[idx][0]))
            nt = re.sub(r"(\d{1,3},\s*)0{4}(?!\d)", r"\g<1>000", nt)
            nums = re.findall(r"\d{1,3}(?:,\s*\d{3})+", nt)
            if len(nums) == len(date_matches):
                amt_cidx = idx
                amt_tokens = nums
                break
        if amt_cidx is None:
            expanded.append(row)
            continue

        # Also split line-aligned cells if line counts match, otherwise keep shared label text
        n_items = len(date_matches)
        idx_cidx = 0 if date_cidx > 0 else None
        for k in range(n_items):
            syn_row: List[Tuple[str, float]] = []
            for idx, (txt, cf) in enumerate(row):
                if idx == idx_cidx and idx < amt_cidx:
                    nt_idx = unicodedata.normalize("NFKC", txt or "")
                    # Prefer purpose/label text stripped of stacked leading row indices '行番号 1 2 ...'
                    cleaned_lbl = re.sub(r"^(?:行番号|号番号)\s*(?:\d+\s+)+", "", nt_idx).strip()
                    syn_row.append((str(k + 1), cf))
                    if amt_cidx - idx == 1 and cleaned_lbl:
                        syn_row.append((cleaned_lbl, cf))
                elif idx == amt_cidx:
                    syn_row.append((amt_tokens[k], cf))
                elif idx == date_cidx:
                    syn_row.append((date_matches[k], cf))
                else:
                    lines = [ln.strip() for ln in str(txt or "").splitlines() if ln.strip()]
                    if len(lines) == n_items:
                        syn_row.append((lines[k], cf))
                    else:
                        syn_row.append((txt, cf))
            expanded.append(syn_row)
    return expanded


def _is_pure_noise_detail_label(val: Optional[str]) -> bool:
    if not val:
        return True
    s = unicodedata.normalize("NFKC", val).strip()
    if not s or s in ("〃", "円", "し", "f", "「", "△", "Δ"):
        return True
    if re.fullmatch(r"[\d\s\.,\-/|Iｌ'\"()（）・\*]+", s):
        return True
    return False


def extract_detail_header_text(recognized_grid: List[List[Tuple[str, float]]]) -> str:
    """Collect header text strictly above detail column-header/data rows so detail text does not leak."""
    hdr_parts: List[str] = []
    col_header_markers = (
        "行番号",
        "寄附者の氏名",
        "支払をした者の氏名",
        "あっせんをした者の氏名",
        "支出の目的",
        "主たる事務所の所在地",
        "団体にあっては",
        "団体にあつては",
    )
    for row in recognized_grid[:6]:
        row_txts = [str(c[0] or "").strip() for c in row if c and str(c[0] or "").strip()]
        if not row_txts:
            continue
        row_joined = " ".join(row_txts)
        row_comp = re.sub(r"[\s\|｜]+", "", unicodedata.normalize("NFKC", row_joined))
        if any(mk in row_comp for mk in col_header_markers):
            break
        if any(_DATE_CELL_RE.search(t) for t in row_txts):
            break
        if any(re.fullmatch(r"[1-9]\d?", re.sub(r"\s+", "", t)) for t in row_txts[:1]) and len(row_txts) >= 3:
            break
        hdr_parts.append(row_joined)
    if hdr_parts:
        return " ".join(hdr_parts)
    return " ".join(
        str(c[0] or "") for r in recognized_grid[:2] for c in r if c and c[0]
    )


def classify_detail_page_category(form_no: int, text: str) -> Optional[str]:
    """Infer page-level category label from top header text for detail forms (その7/8/11/12/14/15)."""
    if not text:
        return None
    norm = unicodedata.normalize("NFKC", strip_strikethrough_tags(str(text)))
    # Strip anything at or after detail table column headers
    norm_head = re.split(
        r"(?:行番号|寄附者の氏名|支払をした者の氏名|あっせんをした者の氏名|支出の目的|主たる事務所の所在地|[（(][^）)]{0,12}にあって)",
        norm,
        maxsplit=1,
    )[0]
    if not norm_head.strip():
        norm_head = norm
    cleaned = re.sub(r"[（(][^）)]{0,32}にあって[^）)]*[）)]", "", norm_head)
    comp = re.sub(r"[\s\|｜・･,，\.。()（）\[\]]+", "", cleaned)
    if not comp:
        return None

    if form_no in (7, 8, 11, 12):
        target = comp
        for anchor in ("寄附者の区分", "あっせんをした者の区分", "支払をした者の区分", "区分"):
            if anchor in comp:
                idx_a = comp.find(anchor)
                target = comp[idx_a : idx_a + 64]
                break

        has_ind = ("個人" in target and "個人の住所" not in target) or bool(re.search(r"1[\.\s・]*個[ノ人]?", target))
        has_corp = ("法人" in target or "その他の団" in target or bool(re.search(r"2[\.\s・]*法", target)))
        has_pol = ("政治団体" in target or "政治巳" in target or bool(re.search(r"3[\.\s・]*政", target)))

        if (int(has_ind) + int(has_corp) + int(has_pol)) >= 2:
            # Printed template showing multiple choices: only pick when uniquely circled
            m_circ = re.findall(r"[①②③]", norm_head)
            if len(set(m_circ)) == 1:
                return {"①": "個人", "②": "法人その他の団体", "③": "政治団体"}[m_circ[0]]
            circle_hits: List[str] = []
            if re.search(r"[○◯●◎]\s*(?:1[\.\s・]*)?個", norm_head):
                circle_hits.append("個人")
            if re.search(r"[○◯●◎]\s*(?:2[\.\s・]*)?法人", norm_head):
                circle_hits.append("法人その他の団体")
            if re.search(r"[○◯●◎]\s*(?:3[\.\s・]*)?政治", norm_head):
                circle_hits.append("政治団体")
            if len(circle_hits) == 1:
                return circle_hits[0]
            return None

        if has_pol or "政党" in target:
            return "政治団体"
        if has_corp:
            return "法人その他の団体"
        if has_ind:
            return "個人"

        # Single-option full header fallback when '区分' label was truncated
        has_ind_c = ("個人からの" in comp or re.search(r"(?:^|[^\u3040-\u9fff])個人(?:$|[^\u3040-\u9fff])", cleaned) is not None or bool(re.search(r"1[\.\s・]*個[ノ人]?", comp)))
        has_corp_c = ("法人" in comp or "その他の団体" in comp or "その他の団休" in comp or bool(re.search(r"2[\.\s・]*法", comp)))
        has_pol_c = ("政治団体" in comp or "政治巳" in comp or bool(re.search(r"3[\.\s・]*政", comp)))
        if (int(has_ind_c) + int(has_corp_c) + int(has_pol_c)) >= 2:
            return None
        if has_pol_c:
            return "政治団体"
        if has_corp_c:
            return "法人その他の団体"
        if has_ind_c:
            return "個人"
        return None

    if form_no == 14:
        has_util = ("光熱水費" in comp or ("光熱" in comp and "水費" in comp))
        has_sup = ("備品" in comp or "消耗品" in comp)
        has_off = ("事務所費" in comp or re.search(r"[34][\.\s・]*事務所", comp) is not None)
        if (int(has_util) + int(has_sup) + int(has_off)) >= 2:
            m_circ14 = re.findall(r"[①②③]", norm_head)
            if len(set(m_circ14)) == 1:
                c14 = m_circ14[0]
                if c14 == "①" and has_util:
                    return "光熱水費"
                if c14 == "②" and has_sup:
                    return "備品・消耗品費"
                if c14 == "③" and has_off:
                    return "事務所費"
            hits14: List[str] = []
            if re.search(r"[○◯●◎]\s*(?:1[\.\s・]*)?光熱", norm_head):
                hits14.append("光熱水費")
            if re.search(r"[○◯●◎]\s*(?:2[\.\s・]*)?(?:備品|消耗)", norm_head):
                hits14.append("備品・消耗品費")
            if re.search(r"[○◯●◎]\s*(?:3[\.\s・]*)?事務所", norm_head):
                hits14.append("事務所費")
            if len(hits14) == 1:
                return hits14[0]
            return None
        if has_off:
            return "事務所費"
        if has_sup:
            return "備品・消耗品費"
        if has_util:
            return "光熱水費"
        return None

    if form_no == 15:
        target15 = comp
        if "項目別区分" in comp:
            target15 = comp.split("項目別区分", 1)[1][:64]
        elif "項目別" in comp:
            target15 = comp.split("項目別", 1)[1][:64]
        flags15 = {
            "org": ("組織活動" in target15 or ("組織" in target15 and "活動費" in target15)),
            "elec": ("選挙関係" in target15 or ("選挙" in target15 and "関係費" in target15)),
            "res": ("調査研究" in target15 or ("調査" in target15 and "研究費" in target15)),
            "grt": ("寄附" in target15 or "交付金" in target15),
            "oth": ("その他の経費" in target15 or "その他経費" in target15 or "の他の経費" in target15),
            "biz": any(k in target15 for k in ("宣伝", "パーティ", "機関紙", "紙誌", "その他の事業")),
        }
        if sum(1 for v in flags15.values() if v) >= 2:
            return None
        if flags15["org"]:
            return "組織活動費"
        if flags15["elec"]:
            return "選挙関係費"
        if flags15["res"]:
            return "調査研究費"
        if flags15["grt"]:
            return "寄附・交付金"
        if flags15["oth"]:
            return "その他の経費"
        if flags15["biz"] or "事業費" in target15:
            sub = "機関紙誌の発行事業費"
            if "宣伝" in target15:
                sub = "宣伝事業費"
            elif "パーティ" in target15 or "パーテイ" in target15:
                sub = "政治資金パーティー開催事業費"
            elif "その他の事業" in target15 or "その他事業" in target15:
                sub = "その他の事業費"
            return f"機関紙誌の発行その他の事業費|{sub}"
        return None

    return None


def parse_form_detail_grid(
    form_no: int,
    recognized_grid: List[List[Tuple[str, float]]],
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse detail tables (その3〜19) using the form's template column layout."""
    spec = FORM_SPECS.get(form_no, {"title": f"その{form_no}", "role": "detail", "left": "item_name", "after_date": ["remarks"]})
    section = spec["title"]
    if spec.get("role") == "oath":
        return [], None
    if form_no == 13:
        return parse_son13_expense_summary(recognized_grid)
    if form_no == 1015:
        return parse_style15_no_receipt(recognized_grid)
    if form_no == 1016:
        return parse_style16_purpose(recognized_grid)

    left_field = spec.get("left", "item_name")
    after_fields: List[str] = list(spec.get("after_date", ["remarks"]))

    raw_rows: List[Dict[str, Any]] = []
    page_total: Optional[int] = None
    category_total: Optional[int] = None
    seen_other_agg_on_page = False
    other_agg_indices: List[int] = []
    last_group_boundary = 0

    work_grid = _expand_merged_detail_rows(recognized_grid)

    for row in work_grid:
        texts = [normalize_text(c[0]) or "" for c in row]
        non_empty = [t for t in texts if t]
        if not non_empty:
            continue

        joined_compact = "".join(non_empty).replace(" ", "")
        clean_all = re.sub(r"[\s\|｜]+", "", unicodedata.normalize("NFKC", joined_compact))
        first_cell_comp = re.sub(r"[\s\|｜]+", "", unicodedata.normalize("NFKC", non_empty[0]))
        skip_date_detection = (
            form_no in (3, 6)
            or first_cell_comp in ("合計", "総計", "小計", "この頁の小計", "この計", "計")
        )
        # Detect date column index first, preferring standalone date cells over prose containing an event date
        date_matches_cols: List[Tuple[int, int, int]] = []
        if not skip_date_detection:
            for idx, t in enumerate(texts):
                if t:
                    md = _DATE_CELL_RE.search(t)
                    if md:
                        rem_len = len(re.sub(r"\s+", "", t[: md.start()] + t[md.end() :]))
                        date_matches_cols.append((0 if rem_len == 0 else 1, rem_len, idx))
            if not date_matches_cols:
                for idx in range(1, len(texts)):
                    t = texts[idx]
                    if t and re.match(r"^\s*/\d{1,2}/\d{1,2}(?:\s|$)", t):
                        date_matches_cols.append((0 if re.fullmatch(r"\s*/\d{1,2}/\d{1,2}\s*", t) else 1, len(t), idx))
        date_col: Optional[int] = min(date_matches_cols)[2] if date_matches_cols else None

        has_date_or_digits = date_col is not None or any(re.search(r"[RSH令和\d０-９]{2,}", t) for t in non_empty)
        if ("十億" in clean_all or "千億" in clean_all) and any(k in clean_all for k in ("百万", "千", "円")) and not has_date_or_digits:
            continue
        if any(h in clean_all for h in ("寄附者の氏名", "支出の目的", "寄附の内訳", "政治活動費の内", "政治活助", "経常経費の内", "項目別区分", "団体にあっては", "団体にあつては", "主たる事務所の所在地")) and date_col is None:
            continue
        if re.fullmatch(r"[\(（]?その\d{1,2}[\)）]?", clean_all) or clean_all in ("円", "目項", "別区分", "行番号", "号番号"):
            continue
        if date_col is None and any(clean_all.startswith(p) for p in ("(注", "（注", "注1", "注2")) and "その他の" not in clean_all and "合計" not in clean_all:
            continue

        confs = [c[1] for c in row if normalize_text(c[0])]
        row_conf = float(min(confs)) if confs else 1.0
        raw_joined = " | ".join(non_empty)

        clean_head = re.sub(r"[\s\|｜\(\)（）\[\]‘’'\"ヽヾ]+", "", unicodedata.normalize("NFKC", "".join(texts[:6])))
        is_merged_oth_total = (
            date_col is None
            and "計" in clean_all
            and "そ" in clean_all
            and "他" in clean_all
            and "この" not in clean_all
            and (("寄" in clean_all and "附" in clean_all) or ("支" in clean_all and "出" in clean_all))
            and not any(kw in clean_all for kw in ("その他の寄附", "その他の支出", "その寄附", "その支出"))
        )
        if is_merged_oth_total:
            comma_nums = [int(re.sub(r"[^\d]", "", m.group(0))) for m in re.finditer(r"\d{1,3}(?:,\s*\d{3})+", raw_joined)]
            has_zero_mark = bool(re.search(r"[゜\u309a°〇○]|(?<![\d,])0(?![\d,])", unicodedata.normalize("NFKC", raw_joined)))
            has_detail_rows = any(r.get("row_kind", "detail") == "detail" and r.get("amount_candidates") for r in raw_rows)
            if comma_nums:
                category_total = comma_nums[-1]
                last_group_boundary = len(raw_rows)
                if has_zero_mark and len(comma_nums) == 1 and has_detail_rows:
                    oth_lbl = "その他の寄附" if form_no in (7, 8) else "その他の支出"
                    raw_rows.append({
                        "section_type": section,
                        "row_kind": "other_aggregate",
                        "item_name": oth_lbl if form_no not in (7, 8) else None,
                        "amount_candidates": [0],
                        "date_str": None,
                        "payer_or_payee": oth_lbl if form_no in (7, 8) else None,
                        "address": None,
                        "occupation": None,
                        "remarks": None,
                        "raw_text": raw_joined,
                        "confidence": row_conf,
                    })
                    seen_other_agg_on_page = True
                    other_agg_indices.append(len(raw_rows) - 1)
                    last_group_boundary = len(raw_rows)
                elif len(comma_nums) >= 2 or not has_detail_rows:
                    oth_lbl = "その他の寄附" if form_no in (7, 8) else "その他の支出"
                    raw_rows.append({
                        "section_type": section,
                        "row_kind": "other_aggregate",
                        "item_name": oth_lbl if form_no not in (7, 8) else None,
                        "amount_candidates": [comma_nums[0]],
                        "date_str": None,
                        "payer_or_payee": oth_lbl if form_no in (7, 8) else None,
                        "address": None,
                        "occupation": None,
                        "remarks": None,
                        "raw_text": raw_joined,
                        "confidence": row_conf,
                    })
                    seen_other_agg_on_page = True
                    other_agg_indices.append(len(raw_rows) - 1)
                    last_group_boundary = len(raw_rows)
                continue

        is_other_agg = date_col is None and (
            any(
                kw in clean_all
                for kw in (
                    "その他の寄附", "の他の寄附", "そ他寄附", "その他寄附", "その寄附", "他寄附",
                    "その他の支出", "の他の支出", "そ他支出", "その他支出", "その支出", "他支出",
                    "1件10万円未満", "1件5万円未満",
                )
            )
            or any(kw in clean_head for kw in ("その寄附", "その支出", "他寄附", "他支出"))
        )
        is_page_total = (not is_other_agg) and date_col is None and (
            any(
                kw in clean_head
                for kw in (
                    "この頁の小計", "この頁計", "この頁の計", "この小計", "この計",
                    "頁の小計", "頁の計", "頁の小", "頁の小叶", "この頁の小叶", "の頁の小叶",
                    "頁計", "ページ計", "の頁の小", "小言十",
                )
            )
            or any(kw in clean_all for kw in ("この頁の小", "の頁の小", "小言十"))
            or (clean_head == "計" and not seen_other_agg_on_page)
        )
        is_category_total = (not is_other_agg) and (not is_page_total) and date_col is None and (
            any(kw in clean_head for kw in ("合計", "総計", "合合計", "計合計", "△計", "Δ計"))
            or (
                seen_other_agg_on_page
                and not any(nf in clean_all for nf in ("記載すること", "最後の頁", "寄附した者", "又は政治団体"))
            )
            or (
                len(non_empty) >= 2
                and re.sub(r"\s+", "", unicodedata.normalize("NFKC", non_empty[0])) in ("合計", "合", "△", "Δ")
                and ("計" in clean_head or seen_other_agg_on_page)
            )
        )
        is_group_subtotal = (not is_other_agg) and (not is_page_total) and (not is_category_total) and (
            "小計" in clean_head or "小言十" in clean_head or clean_head in ("この小", "この小計")
        )

        if is_page_total or is_category_total or is_group_subtotal:
            amt_cells_raw = texts[1:] if date_col is None else texts[1:date_col]
            amt_cells: List[str] = []
            for ac in amt_cells_raw:
                ac_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", ac))
                if any(nf in ac_comp for nf in ("(注", "最後の頁", "項目別区分", "記載", "万円")):
                    break
                amt_cells.append(ac)
            tot_val = join_split_amount_cells(amt_cells, allow_zero=True)
            if tot_val is None:
                for t in reversed(amt_cells or non_empty):
                    cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
                    if cands:
                        tot_val = cands[-1]
                        break

            if is_category_total:
                if tot_val is not None:
                    category_total = tot_val
                last_group_boundary = len(raw_rows)
            elif is_page_total:
                if tot_val is not None:
                    page_total = tot_val
                last_group_boundary = len(raw_rows)
            else:
                matched_group: Optional[List[Dict[str, Any]]] = None
                summed_from_zero = False
                if tot_val is not None and len(raw_rows) - last_group_boundary >= 2:
                    running_sum = 0
                    for start_idx in range(len(raw_rows) - 1, last_group_boundary - 1, -1):
                        row_amt = _first_row_amount(raw_rows[start_idx])
                        if row_amt is None:
                            break
                        running_sum += row_amt
                        if running_sum == tot_val:
                            if len(raw_rows) - start_idx >= 2:
                                candidate = raw_rows[start_idx:]
                                if _is_connected_entity_group(candidate):
                                    matched_group = candidate
                            if start_idx == 0:
                                summed_from_zero = True
                            break
                        if running_sum > tot_val:
                            break

                if matched_group is None and len(raw_rows) - last_group_boundary >= 2:
                    # Cross-page split subtotal fallback: collect trailing contiguous same-entity rows via BFS
                    sub_pool = raw_rows[last_group_boundary:]
                    n = len(sub_pool)
                    visited = {n - 1}
                    queue = [n - 1]
                    while queue:
                        cur = queue.pop()
                        for nxt in range(n):
                            if nxt not in visited and _same_entity_hint(sub_pool[cur], sub_pool[nxt]):
                                visited.add(nxt)
                                queue.append(nxt)
                    min_idx = min(visited)
                    if visited == set(range(min_idx, n)) and (n - min_idx) >= 2:
                        if tot_val is None or min_idx > 0 or last_group_boundary == 0:
                            if not summed_from_zero:
                                matched_group = sub_pool[min_idx:]

                if matched_group is not None:
                    consolidate_subtotal_group(matched_group)
                elif summed_from_zero and page_total is None and tot_val is not None:
                    # Sheet subtotal spanning different entities from row 0 acts as page_total
                    page_total = tot_val
                last_group_boundary = len(raw_rows)
            continue

        # Identify left label (skipping optional leading row number cell and numeric noise)
        start_c = 0
        if _is_row_index_token(texts[0]) and len(texts) > 1:
            start_c = 1
        left_val = None
        left_col = start_c
        max_left_col = date_col if date_col is not None else len(texts)
        if is_other_agg:
            left_val = (
                "その他の寄附"
                if form_no in (7, 8)
                else ("その他の収入" if form_no in (3, 4, 5, 6, 10, 11, 12) else "その他の支出")
            )
            # Advance left_col past label fragments ONLY before amounts or '(注...' notes
            for idx, ct in enumerate(texts):
                ct_c = re.sub(r"\s+", "", unicodedata.normalize("NFKC", ct))
                if not ct_c:
                    continue
                if re.search(r"1件\d*万?円?未満", ct_c) or (
                    any(k in ct_c for k in ("寄附", "支出", "収入", "その他", "の他", "附", "未満", "もの", "そ", "の", "他"))
                    and not re.search(r"\d{1,3}(?:,\d{3})+|\d{3,}", ct_c)
                ):
                    left_col = idx
                    continue
                if re.search(r"\d", ct_c) or any(nf in ct_c for nf in ("(注", "（注", "記載", "最後の頁", "万円")):
                    break
        else:
            for idx in range(start_c, max_left_col):
                cand = (texts[idx] or "").strip()
                if not cand:
                    continue
                if re.fullmatch(r"[¥￥\s円]*\d{1,3}(?:,\s*\d{3})+[¥￥\s円]*", unicodedata.normalize("NFKC", cand)):
                    break
                if left_field == "payer_or_payee" and _is_row_index_token(cand) and idx + 1 < max_left_col:
                    continue
                if left_field == "payer_or_payee":
                    cand = re.sub(r"^\d{1,4}[\.\*・\s]+(?=[^\d\s\.\*\-,、・])", "", unicodedata.normalize("NFKC", cand)).strip()
                    if re.fullmatch(r"[\d\.\*\-,、・]+", cand.replace(" ", "")):
                        cand = ""
                if cand:
                    left_val = cand
                    left_col = idx
                    break

        record: Dict[str, Any] = {
            "section_type": section,
            "item_name": None,
            "amount_candidates": [],
            "date_str": None,
            "payer_or_payee": None,
            "address": None,
            "occupation": None,
            "remarks": None,
            "raw_text": raw_joined,
            "confidence": row_conf,
        }
        if is_other_agg:
            record["row_kind"] = "other_aggregate"
        if left_val:
            record[left_field] = (
                _clean_field_tail(left_val, field_name=left_field)
                if left_field in ("payer_or_payee", "address", "occupation")
                else left_val
            )

        if is_other_agg:
            # Extract amount ONLY from cells before trailing '(注1)...' instruction notes
            raw_after = texts[left_col + 1 :]
            amt_slice_oth: List[str] = []
            for ac in raw_after:
                ac_norm = unicodedata.normalize("NFKC", ac).strip()
                ac_c = re.sub(r"\s+", "", ac_norm)
                if any(
                    nf in ac_c
                    for nf in (
                        "(注", "（注", "1万円", "5万円", "10万円", "記載", "最後の頁",
                        "区分ごと", "他の寄附", "他の支出", "政治団体の", "名寄せ",
                    )
                ):
                    break
                # Ignore garbled '(注3)' / '(注4)' note-number cells like '13. 1 34 -', but keep '2. 5 7' first non-empty amount box
                if not re.search(r"[,，円千百万]", ac_norm) and (
                    ac_norm.endswith("-") or (any(x.strip() for x in amt_slice_oth) and re.search(r"\d+\.\s+\d", ac_norm))
                ):
                    break
                amt_slice_oth.append(ac)
            oth_cands = extract_row_amount_candidates(amt_slice_oth, allow_zero=True, include_summary_trims=False)
            if oth_cands:
                # If raw cell is spaced identical single digits ('4 4 4', '1 1 1') or '1 1 0' without commas/units, keep 0 candidate
                amt_raw_join = " ".join(amt_slice_oth).strip()
                if not re.search(r"[,，円千百万]", amt_raw_join):
                    if re.fullmatch(r"[\s\|Iｌ]*(\d)(?:\s+\1){1,2}[\s\|]*", amt_raw_join) or re.fullmatch(r"[\s\|Iｌ]*1\s+1\s+0[\s\|]*", amt_raw_join):
                        if 0 not in oth_cands:
                            oth_cands.append(0)
                record["amount_candidates"] = [oth_cands[0]] if len(oth_cands) == 1 else oth_cands
            seen_other_agg_on_page = True
            other_agg_indices.append(len(raw_rows))
            raw_rows.append(record)
            last_group_boundary = len(raw_rows)
            continue

        amt_start = (left_col + 1) if (left_val is not None or is_other_agg) else start_c
        if date_col is not None:
            m_date = _DATE_CELL_RE.search(texts[date_col]) or re.match(r"^\s*(/\d{1,2}/\d{1,2})(?:\s|$)", texts[date_col])
            date_prefix = texts[date_col][: m_date.start()].strip() if m_date else ""
            matched_date = m_date.group(1 if m_date.lastindex else 0).strip() if m_date else texts[date_col]
            date_suffix = texts[date_col][m_date.end() :].strip() if m_date else ""

            record["date_str"] = matched_date
            amt_slice = list(texts[amt_start : date_col])
            is_western_century_split = (
                date_prefix in ("19", "20")
                and bool(re.match(r"^[0129]\d[./\-]", matched_date))
            )
            if date_prefix and re.search(r"\d", date_prefix) and not is_western_century_split:
                amt_slice.append(date_prefix)
            row_cands = extract_row_amount_candidates(amt_slice, allow_zero=False, include_summary_trims=False)
            if row_cands:
                record["amount_candidates"] = row_cands
            else:
                for t in amt_slice:
                    cands = extract_amount_candidates(t, require_currency_or_hundreds=True)
                    if cands:
                        record["amount_candidates"] = cands
                        break

            # Map columns after date positionally so empty occupation cells do not pull remarks left
            tail_raw = list(texts[date_col + 1 :])
            if date_suffix:
                suf_body = re.sub(r"[\s\|｜/／'\"`’‘.,、。()（）\[\]\-+*0-9]+", "", unicodedata.normalize("NFKC", date_suffix))
                if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]|[A-Za-z]{2,}", suf_body):
                    tail_raw = [date_suffix] + tail_raw
            while tail_raw and re.fullmatch(
                r"[\s\|｜/／1Iｌ'\"`’‘.,、。()（）\[\]\-+*]*",
                unicodedata.normalize("NFKC", tail_raw[0] or ""),
            ):
                tail_raw.pop(0)
            for f_idx, fname in enumerate(after_fields):
                if f_idx < len(tail_raw):
                    raw_val = tail_raw[f_idx]
                    if not raw_val:
                        continue
                    if fname in ("payer_or_payee", "address", "occupation"):
                        if _is_standalone_ditto(raw_val):
                            prev_val = next(
                                (
                                    r.get(fname)
                                    for r in reversed(raw_rows)
                                    if r.get(fname) and not _is_standalone_ditto(str(r.get(fname)))
                                ),
                                None,
                            )
                            if prev_val:
                                record[fname] = prev_val
                        else:
                            cleaned_val = _clean_field_tail(raw_val, field_name=fname)
                            if fname == "occupation" and _is_noisy_field_value("occupation", cleaned_val):
                                cleaned_val = None
                            record[fname] = cleaned_val
                    else:
                        record[fname] = raw_val
            if after_fields == ["payer_or_payee", "address", "remarks"]:
                addr_v = record.get("address") or ""
                rem_v = record.get("remarks") or ""
                if rem_v and not _ADDRESS_HINT_RE.search(addr_v) and _ADDRESS_HINT_RE.search(str(rem_v)):
                    p_cur = record.get("payer_or_payee") or ""
                    combined_p = f"{p_cur} {addr_v}".strip() if addr_v else p_cur
                    record["payer_or_payee"] = _clean_field_tail(combined_p, field_name="payer_or_payee")
                    record["address"] = _clean_field_tail(str(rem_v), field_name="address")
                    record["remarks"] = None
                p_cur2 = record.get("payer_or_payee") or ""
                if (
                    p_cur2
                    and not record.get("address")
                    and _ADDRESS_HINT_RE.search(p_cur2)
                    and re.search(r"(?:\d+[-‐ー－]\d+|\d+丁目|\d+番地|無番地)", p_cur2)
                    and not any(k in p_cur2 for k in ("株式会社", "有限会社", "合同会社", "支部", "後援会", "ホテル", "研究所", "協会", "会"))
                ):
                    record["address"] = _clean_field_tail(p_cur2, field_name="address")
                    record["payer_or_payee"] = None
            elif "address" in after_fields and "occupation" in after_fields and "remarks" in after_fields:
                addr_v = str(record.get("address") or "").strip()
                occ_v = str(record.get("occupation") or "").strip()
                rem_v = str(record.get("remarks") or "").strip()
                if addr_v and occ_v and rem_v:
                    from .cleansing.occupation import is_address_like_occupation

                    rem_norm = unicodedata.normalize("NFKC", rem_v).strip()
                    is_non_occ_rem = bool(
                        re.search(
                            r"(?:無償提供|無償貸与|寄附|滞在費|調査研究広報|領収書|按分|振込|現金|小切手|備考|注\d|[※＊])",
                            rem_norm,
                        )
                        or re.fullmatch(r"[\d,.\-/\s]+", rem_norm)
                    )
                    if (
                        is_address_like_occupation(occ_v, address_raw=addr_v)
                        and not is_non_occ_rem
                        and not is_address_like_occupation(rem_norm)
                    ):
                        combined_addr = addr_v if occ_v in addr_v else f"{addr_v}{occ_v}"
                        record["address"] = _clean_field_tail(combined_addr, field_name="address")
                        cleaned_occ = _clean_field_tail(rem_norm, field_name="occupation")
                        if cleaned_occ and _is_noisy_field_value("occupation", cleaned_occ):
                            cleaned_occ = None
                        record["occupation"] = cleaned_occ
                        record["remarks"] = None
        else:
            # No date column (e.g. その3/4/6/17/18): merge numeric cells after left_col (or start_c if label missing)
            amt_slice = texts[amt_start :]
            row_cands = extract_row_amount_candidates(amt_slice, allow_zero=False, include_summary_trims=False)
            if row_cands:
                record["amount_candidates"] = row_cands
            for t in amt_slice:
                if _ADDRESS_HINT_RE.search(t) and record["address"] is None:
                    record["address"] = _clean_field_tail(t)

            # Drop empty/border-noise/header/subcategory lines that have neither date nor valid item/address
            can_ditto_left = bool(
                left_val
                and _is_standalone_ditto(left_val)
                and any(r.get(left_field) and not _is_standalone_ditto(str(r.get(left_field))) for r in raw_rows)
            )
            if record["address"] is None and not (can_ditto_left and record["amount_candidates"]):
                if _is_pure_noise_detail_label(left_val):
                    continue
                if re.fullmatch(r"[1一Iｌ\|\s,\.\"'\"()（）\[\]]+", clean_all):
                    continue
                if "no." in clean_all.lower() and not re.search(r"[,，円]", raw_joined):
                    continue
                if any(hdr in clean_all for hdr in ("組織活動費", "選挙関係費", "調査研究費", "寄附・交付金", "その他の経費", "大会費", "渉外費", "行事・会議費", "旅費交通費", "交際費")) and not record["amount_candidates"]:
                    continue
                if form_no in (5, 7, 8, 9, 10, 11, 12, 14, 15, 16) and (
                    not record["amount_candidates"]
                    or (len(re.sub(r"\s+", "", str(left_val or ""))) <= 2 and not can_ditto_left)
                    or (
                        form_no in (7, 14, 15)
                        and (
                            record["amount_candidates"][0] < 100
                            or any(tok in clean_all for tok in ("HMEN", "久山口", "山山", "項目", "区分", "寄附金"))
                        )
                    )
                ):
                    continue

        # Carry forward standalone ditto left label when any previous row had a valid value
        if left_val and _is_standalone_ditto(left_val):
            prev_left = next(
                (
                    r.get(left_field)
                    for r in reversed(raw_rows)
                    if r.get(left_field) and not _is_standalone_ditto(str(r.get(left_field)))
                ),
                None,
            )
            if prev_left:
                record[left_field] = prev_left

        raw_rows.append(record)

    # Post-loop reconciliation using category_total ('合計') on the same sheet
    if category_total is not None and other_agg_indices:
        oth_idx = other_agg_indices[-1]
        oth_rec = raw_rows[oth_idx]
        detail_only_rows = [r for i, r in enumerate(raw_rows) if i != oth_idx and r.get("row_kind", "detail") == "detail"]
        if not detail_only_rows and not oth_rec["amount_candidates"] and category_total > 0 and page_total is None:
            oth_rec["amount_candidates"] = [category_total]
        elif detail_only_rows and 0 in oth_rec["amount_candidates"]:
            det_sum = sum(_first_row_amount(r) or 0 for r in detail_only_rows)
            if det_sum == category_total and oth_rec["amount_candidates"][0] != 0:
                oth_rec["amount_candidates"] = [0] + [c for c in oth_rec["amount_candidates"] if c != 0]

    if page_total is None and category_total is not None:
        detail_only_rows = [r for r in raw_rows if r.get("row_kind", "detail") == "detail"]
        oth_sum = sum(_first_row_amount(raw_rows[i]) or 0 for i in other_agg_indices)
        if detail_only_rows and all(r.get("amount_candidates") for r in detail_only_rows) and category_total >= oth_sum:
            if any(len(r["amount_candidates"]) > 1 for r in detail_only_rows):
                page_total = category_total - oth_sum

    # Without page_total/category_total, keep primary candidate on detail rows so validator won't NULL ambiguous cells
    if page_total is None:
        for r in raw_rows:
            if r.get("row_kind", "detail") == "detail" and len(r.get("amount_candidates") or []) > 1:
                r["amount_candidates"] = [r["amount_candidates"][0]]
    for idx_o in other_agg_indices:
        oc = raw_rows[idx_o].get("amount_candidates") or []
        if len(oc) > 1:
            raw_rows[idx_o]["amount_candidates"] = [oc[0]]

    header_preview = extract_detail_header_text(recognized_grid)
    page_cat = classify_detail_page_category(form_no, header_preview)
    if page_cat:
        for r in raw_rows:
            if not r.get("page_category"):
                r["page_category"] = page_cat

    return raw_rows, page_total


# ---------------------------------------------------------------------------
# Structured parsers for Base DB fixed-schema forms (その1 / その2 / その13 / その17 / その20)
# ---------------------------------------------------------------------------

_CHECKED_GLYPHS = ("■", "☑", "✔", "✓", "●", "◆", "◉", "⬛", "☒", "回", "図", "◇", "四")
_UNCHECKED_GLYPHS = ("□", "☐", "○", "◯")
_CHECKBOX_STRIP_CHARS = "回図◇四□■☑☒✔✓●◆◉⬛☐○◯口ロ 　:：|｜"


def _clean_cover_person_name(raw: Optional[str]) -> Optional[str]:
    """Clean a person name from form_01_cover, stripping leaked checkbox glyphs and placeholders."""
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", raw).strip()
    s = re.split(r"\s+(?:2以上の|入\s*2|資金管)", s)[0]
    s = re.sub(r"[（(]\s*(?:姓|名|ふりがな|フリガナ|現職|候補者|現職・候補者の別)\s*[）)]", " ", s)
    s = re.sub(r"^\s*(?:\([1-3１-３]人目\)|[（(][^）)]{1,4}[）)])\s*", "", s)
    s = re.sub(r"^[回図◇四□■☑☒✔✓●◆◉⬛☐○◯口ロ]+\s*", "", s)
    s = re.sub(r"\s+[回図◇四□■☑☒✔✓●◆◉⬛☐○◯口ロ]+$", "", s)
    s = re.sub(r"[回図◇四□■☑☒✔✓●◆◉⬛☐○◯]+$", "", s)
    s = re.sub(r"\s+", " ", s).strip(_CHECKBOX_STRIP_CHARS + "[]【】")
    comp_n = re.sub(r"\s+", "", s)
    if not comp_n or re.fullmatch(r"[\d\.\-、。,()（）\[\]\|｜]+", comp_n):
        return None
    if re.search(r"[\dA-Za-z]", comp_n) or len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]", comp_n)) < 2:
        return None
    if re.search(r"(?:をし|した|出を|者の|この)", comp_n):
        return None
    if any(lbl in comp_n for lbl in ("資金管理団体", "公職の種類", "候補者", "現職", "指定の期間", "届出", "氏名", "団体名", "以下")):
        return None
    # Strip garbled prefix '寺' standing in for '等' before a full 3+ kanji name (e.g. '寺大森江里子')
    s = re.sub(r"^寺(?=[\u4e00-\u9fff]{3,5}$)", "", s).strip()
    return s or None


def _clean_cover_value(raw: Optional[str]) -> Optional[str]:
    """Normalize cover field text and return None if empty or pure boilerplate."""
    if not raw:
        return None
    s = unicodedata.normalize("NFKC", raw).strip()
    s = re.sub(r"[（(]\s*(?:姓|名|ふりがな|フリガナ)\s*[）)]", " ", s)
    s = re.sub(r"^(?:ふりがな|団体コード)\s*[:：]?\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" 　:：|｜[]【】")
    if re.fullmatch(r"[\(（\)）\]\[、。,.\-]+", s):
        return None
    return s or None


def _extract_value_after_label(lines: List[str], label_patterns: Tuple[str, ...], stop_patterns: Tuple[str, ...] = ()) -> Optional[str]:
    """Find label in sequential lines and return inline value or subsequent value line(s)."""
    for i, raw_line in enumerate(lines):
        norm = unicodedata.normalize("NFKC", raw_line or "").strip()
        compact = re.sub(r"\s+", "", norm)
        matched_pat = None
        for pat in label_patterns:
            if re.search(pat, compact):
                matched_pat = pat
                break
        if not matched_pat:
            continue
        # Try inline text after label (allow loose spaces inside label)
        inline = ""
        if not any(ch in matched_pat for ch in r".*+?[](){}|\^$"):
            cand_inline = re.sub(r"^.*?" + r"\s*".join(list(matched_pat)) + r"[\)）]*", "", norm).strip(" 　:：")
            if cand_inline != norm.strip(" 　:："):
                inline = cand_inline
        # Inline fallback for OCR-garbled labels
        if not inline:
            for alt_kw in (
                r"団\s*体\s*の\s*名\s*称",
                r"事\s*務\s*所\s*の\s*所\s*在\s*地",
                r"代\s*表\s*者[^\s\d()（）]{0,2}\s*の\s*氏\s*名",
                r"責\s*任\s*者\s*の\s*氏\s*名",
                r"担\s*当\s*者\s*の\s*氏\s*名",
            ):
                m_tail = re.search(alt_kw, norm)
                if m_tail:
                    cand_in = norm[m_tail.end() :].strip(" 　:：")
                    if cand_in:
                        inline = cand_in
                        break
        if not inline:
            m_tail = re.search(matched_pat, norm)
            if not m_tail and "氏名" in matched_pat:
                m_tail = re.search(r"氏\s*名[\s\}\{]*", norm)
            if m_tail:
                cand_in = norm[m_tail.end() :].strip(" 　:：")
                if cand_in:
                    inline = cand_in
        if not inline:
            for kw in ("政治団体の名称", "団体の名称", "主たる事務所の所在地", "代表者の氏名", "会計責任者の氏名", "責任者の氏名", "事務担当者の氏名", "電話番号", "電話", "指定年月日", "公職の種類", "公職の候補者の氏名", "団体コード"):
                pos = compact.find(kw)
                if pos >= 0 and len(compact) > pos + len(kw):
                    stripped = re.sub(r"^(?:.*?(?:" + kw + r"))[\s:：]*", "", norm.strip())
                    if stripped:
                        inline = stripped
                        break
        if inline and not any(re.search(sp, re.sub(r"\s+", "", inline)) for sp in stop_patterns):
            cleaned = _clean_cover_value(inline)
            if cleaned and not re.fullmatch(r"(?:[（(]?[姓氏北名楚][）)]?\s*)+", re.sub(r"\s+", "", cleaned)):
                return cleaned
        # Otherwise check next 1-3 lines until a stop label appears
        for j in range(i + 1, min(i + 4, len(lines))):
            nxt = unicodedata.normalize("NFKC", lines[j] or "").strip()
            nxt_compact = re.sub(r"\s+", "", nxt)
            if not nxt_compact:
                continue
            if any(re.search(sp, nxt_compact) for sp in stop_patterns):
                break
            if any(re.search(lp, nxt_compact) for lp in label_patterns):
                continue
            # Skip standalone name-placeholder lines like "(北) (名)", "(姓) 名)", "名)"
            if re.fullmatch(r"(?:[（(]?[姓氏北名楚][）)]?\s*)+", nxt_compact) or re.fullmatch(r"(?:[（(][^）)]{1,4}[）)]\s*)+", nxt_compact):
                continue
            cleaned = _clean_cover_value(nxt)
            if cleaned and not re.fullmatch(r"(?:[（(]?[姓氏北名楚][）)]?\s*)+", re.sub(r"\s+", "", cleaned)):
                return cleaned
    return None


def _detect_checkbox_in_texts(
    texts: List[str],
    target_regex: str,
    exclude_regex: Optional[str] = None,
    checkbox_hints: Optional[Dict[str, int]] = None,
    hint_key: Optional[str] = None,
) -> Optional[int]:
    """Return 1 (checked), 0 (unchecked), or None (undetected) using pixel hints or mark-before-label."""
    if checkbox_hints and hint_key and checkbox_hints.get(hint_key) in (0, 1):
        return int(checkbox_hints[hint_key])

    pat = re.compile(target_regex)
    ex_pat = re.compile(exclude_regex) if exclude_regex else None
    found_state: Optional[int] = None

    # Expand multi-line cells into individual lines first so neighboring lines do not bleed into prefix
    expanded_texts: List[str] = []
    for raw in texts:
        if raw and "\n" in raw:
            expanded_texts.extend(ln for ln in raw.splitlines() if ln and ln.strip())
        if raw:
            expanded_texts.append(raw)

    for raw in expanded_texts:
        norm = unicodedata.normalize("NFKC", raw or "")
        compact = re.sub(r"\s+", "", norm)
        for m in pat.finditer(compact):
            if ex_pat and ex_pat.search(compact[max(0, m.start() - 12) : m.end() + 4]):
                continue
            prefix = compact[max(0, m.start() - 24) : m.start()]
            # Truncate prefix right after any previous completed option label so prior box does not bleed
            for end_tok in ("団体", "区域等", "区域内", "政党", "支部"):
                pos_t = prefix.rfind(end_tok)
                if pos_t >= 0:
                    prefix = prefix[pos_t + len(end_tok) :]
            has_checked = any(g in prefix for g in _CHECKED_GLYPHS) or ("▽" in prefix)
            has_unchecked = any(g in prefix for g in _UNCHECKED_GLYPHS)
            if not has_unchecked and re.search(r"(?:^|[|\s\(（\d\.])(?:口|ロ)(?=[^\u3040-\u9fff]|政|そ|第|有|無|2|同)", prefix + compact[m.start() : m.start() + 1]):
                has_unchecked = True
            # OCR sometimes outputs '☑'/'■' on left as '区' on "区一の都道府県の区域内" or 'レ'
            if not has_checked and not has_unchecked and re.search(r"(?:^|[\s|｜])レ$", prefix):
                has_checked = True
            if has_checked and not has_unchecked:
                return 1
            if has_checked and has_unchecked:
                all_c_idxs = [prefix.rfind(g) for g in _CHECKED_GLYPHS + ("▽",)]
                all_u_idxs = [prefix.rfind(g) for g in _UNCHECKED_GLYPHS + ("口", "ロ")]
                last_c = max(all_c_idxs, default=-1)
                last_u = max(all_u_idxs, default=-1)
                return 1 if last_c > last_u else 0
            if has_unchecked:
                found_state = 0
    return found_state


def parse_son1_cover_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
    left_lines: Optional[List[str]] = None,
    checkbox_hints: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Parse その1 (cover sheet) into structured form_01_cover columns with 0/1/NULL semantics."""
    flat_grid_texts: List[str] = []
    confs: List[float] = []
    for row in recognized_grid or []:
        row_parts: List[str] = []
        for txt, conf in row:
            if txt and "\n" in str(txt):
                for raw_ln in str(txt).splitlines():
                    nln = normalize_text(raw_ln)
                    if nln:
                        flat_grid_texts.append(nln)
            nt = normalize_text(txt)
            if nt:
                flat_grid_texts.append(nt)
                row_parts.append(nt)
                confs.append(float(conf))
        if row_parts:
            flat_grid_texts.append(" ".join(row_parts))

    fb_lines = [unicodedata.normalize("NFKC", ln).strip() for ln in (fallback_text or "").splitlines() if ln and ln.strip()]
    # Prefer clean left-half OCR lines over horizontally interleaved fallback_text
    left_seq: List[str] = list(left_lines or []) if left_lines else fb_lines
    if not left_seq:
        left_seq = list(flat_grid_texts)
    seq_lines: List[str] = list(left_lines or []) + fb_lines
    if not seq_lines:
        seq_lines = list(flat_grid_texts)

    # Prefer well-segmented right-grid cells; fall back to fb_lines only if grid empty
    all_option_texts = flat_grid_texts + (fb_lines if not flat_grid_texts else [])

    stop_labels = (
        "政治団体の名称", r"政.{0,2}団体の名称", "主たる事務所", "たる事務所", "代表者の氏名", r"代表者.{0,2}の氏名", "会計責任者の氏名", r"会.?責任者の氏名",
        "事務担当者の氏名", r"事務担\s*当", "務担当者の氏名", "電話番号", "電話", "政治団体の区分", "活動区域", "資金管理団体", "国会議員関係",
        "令和", "総務大臣", "選挙管理委員会",
    )

    org_name_raw = _extract_value_after_label(
        left_seq,
        (
            "政治団体の名称",
            r"政.{0,2}団体の名称",
            "団体の名称",
            r"^1?\s*政治(?:団体)?(?:の)?(?:名[称、,]|主\s*称|科|種)",
            r"政治の名称",
        ),
        stop_labels,
    )
    if org_name_raw:
        org_name_raw = re.sub(r"^(?:1\s*)?政.{0,8}?(?:名\s*[称、,]?|主\s*称|科|種)\s*", "", org_name_raw).strip(" 　:：") or None
    org_name_kana = _extract_value_after_label(left_seq, ("ふりがな", "フリガナ"), ("政治団体の名称", r"政.{0,2}団体の名称", "主たる事務所", "たる事務所"))
    if not org_name_kana and left_seq:
        for ln in left_seq:
            c_ln = re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", ln))
            if re.fullmatch(r"[ぁ-んー]{4,}", c_ln):
                org_name_kana = _clean_cover_value(ln)
                break
    # Positional anchor fallback right after ふりがな and before 主たる事務所
    if not org_name_raw and left_seq:
        furi_idx = None
        for idx_l, ln in enumerate(left_seq):
            if "ふりがな" in re.sub(r"\s+", "", unicodedata.normalize("NFKC", ln)):
                furi_idx = idx_l
                break
        if furi_idx is not None:
            for ln in left_seq[furi_idx + 1 : furi_idx + 3]:
                cand_org = unicodedata.normalize("NFKC", ln).strip()
                comp_org = re.sub(r"\s+", "", cand_org)
                if any(st in comp_org for st in ("主たる事務所", "たる事務所", "代表者", "所在地")):
                    break
                cand_org = re.sub(r"^(?:1\s*)?(?:政\s*治\s*(?:団\s*体\s*)?(?:の\s*)?(?:名\s*[称、,]?|主\s*称|科|種)|団\s*体\s*の\s*名\s*[称、,]?)\s*", "", cand_org).strip(" 　:：")
                cand_clean = _clean_cover_value(cand_org)
                if cand_clean and len(cand_clean) >= 2 and cand_clean != org_name_kana:
                    org_name_raw = cand_clean
                    break
    # Strip right-column checkbox fragments / trailing punctuation and fix kana-confirmed prefix omissions
    if org_name_raw:
        org_name_raw = re.split(r"\s+(?:[X□■☑☒口ロ](?:\s|$)|政\s*党\s*の\s*支\s*部)", org_name_raw)[0]
        org_name_raw = re.sub(r"[,\.\-、。]+$", "", org_name_raw).strip() or None
    if org_name_raw and org_name_kana:
        kana_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", org_name_kana))
        if kana_comp.startswith(("ぜいりしによる", "いりしによる")):
            org_name_raw = re.sub(
                r"^(?:理士|理二|理土|胎理士|税理二|税理土)による",
                "税理士による",
                org_name_raw,
            )
    # Remove any leaked kana prefix from org_name_raw if identical
    if org_name_raw and org_name_raw == org_name_kana:
        org_name_raw = None

    org_code = _extract_value_after_label(seq_lines, ("団体コード",), stop_labels)
    if org_code and not re.search(r"\d", org_code):
        org_code = None

    office_address_raw = _extract_value_after_label(
        left_seq,
        ("主たる事務所の所在地", "事務所の所在地"),
        ("代表者の氏名", r"代表者.{0,2}の氏名", "会計責任者の氏名", r"会.?責任者の氏名", "事務担当者の氏名", "務担当者の氏名", "政治団体の区分", "活動区域"),
    )
    if office_address_raw:
        office_address_raw = re.split(r"(?:電話番号|電話\s*0\d|TEL)", office_address_raw)[0].strip() or None
        if office_address_raw and re.fullmatch(r"[（(]?\s*(?:都道府県|市区町村).*?[）)]?", office_address_raw):
            office_address_raw = None

    representative_name_raw = _extract_value_after_label(
        left_seq,
        ("代表者の氏名", r"代表者.{0,2}の氏名", r"代.{0,2}表.{0,2}者.{0,2}の.{0,2}氏.{0,2}名"),
        ("会計責任者の氏名", r"会.?責任者の氏名", "事務担当者の氏名", "務担当者の氏名", "電話番号", "活動区域", "資金管理団体"),
    )
    representative_name_raw = _clean_cover_person_name(representative_name_raw) if representative_name_raw else None
    treasurer_name_raw = _extract_value_after_label(
        left_seq,
        (
            "会計責任者の氏名",
            r"会.{0,5}任.{0,5}の.{0,2}氏名",
            r"4[^\d\n]{0,10}任.{0,5}の氏名",
            r"4[^\n]{0,10}者の氏名",
        ),
        ("事務担当者の氏名", r"事務担\s*当", "務担当者の氏名", "電話番号", "電話", "資金管理団体", "国会議員関係"),
    )
    if treasurer_name_raw:
        treasurer_name_raw = re.split(r"\s+(?:資金管|2以上の|有\s*$)", treasurer_name_raw)[0].strip(" 　{}") or None

    staff_name_raw = _extract_value_after_label(
        left_seq,
        ("事務担当者の氏名", r"事務担\s*当\s*者の氏名", "務担当者の氏名", "事務担当者"),
        ("資金管理団体", "国会議員関係", "活動区域"),
    )
    office_phone: Optional[str] = None
    for ln in left_seq:
        norm = unicodedata.normalize("NFKC", ln)
        m_tel = re.search(r"(?:電話(?:番号)?|電舌|TEL)?\s*(0\d{1,4}[-‐ー－]\d{1,4}[-‐ー－]\d{3,4}|0\d{9,10})", norm)
        if m_tel:
            office_phone = re.sub(r"[‐ー－]", "-", m_tel.group(1))
            break
    if staff_name_raw:
        staff_name_raw = re.sub(r"(?:電話(?:番号)?|TEL)?\s*0\d{1,4}[-‐ー－]?\d{1,4}[-‐ー－]?\d{3,4}", "", staff_name_raw).strip()
        staff_name_raw = re.sub(r"\s+", " ", staff_name_raw).strip(" 　:：") or None

    # Checkboxes: template wording (0 / 1 / None)
    is_cat_party = _detect_checkbox_in_texts(all_option_texts, r"政党$", r"政党の支部", checkbox_hints, "is_cat_party")
    is_cat_party_branch = _detect_checkbox_in_texts(all_option_texts, r"(?:政党の)?支部", r"その他の政治団体の支部", checkbox_hints, "is_cat_party_branch")
    is_cat_fund_org = _detect_checkbox_in_texts(all_option_texts, r"政治資金団体", None, checkbox_hints, "is_cat_fund_org")
    is_cat_law18_2 = _detect_checkbox_in_texts(all_option_texts, r"第18条の2第1項", None, checkbox_hints, "is_cat_law18_2")
    is_cat_other_branch = _detect_checkbox_in_texts(all_option_texts, r"その他の政治団体の支部", None, checkbox_hints, "is_cat_other_branch")
    is_cat_other = _detect_checkbox_in_texts(all_option_texts, r"その他の政治団体(?!の支部)", r"その他の政治団体の支部", checkbox_hints, "is_cat_other")

    is_area_multi_pref = _detect_checkbox_in_texts(all_option_texts, r"2以上の都道府県の区域等", None, checkbox_hints, "is_area_multi_pref")
    is_area_single_pref = _detect_checkbox_in_texts(all_option_texts, r"(?:同一の|一の|司一の)?都道府県の区域内", r"2以上", checkbox_hints, "is_area_single_pref")
    if is_area_single_pref is None and any(re.search(r"[▽区図レ✓✔回]\s*(?:同一の|一の|司一の)?都道府県の区域内", re.sub(r"\s+", "", t)) for t in all_option_texts):
        is_area_single_pref = 1
    if is_area_multi_pref == 1 and is_area_single_pref is None and any("都道府県の区域内" in re.sub(r"\s+", "", t) for t in all_option_texts):
        is_area_single_pref = 0
    if is_area_single_pref == 1 and is_area_multi_pref is None and any("2以上の都道府県" in re.sub(r"\s+", "", t) for t in all_option_texts):
        is_area_multi_pref = 0

    fund_yes = _detect_checkbox_in_texts(all_option_texts, r"(?<!の)有(?=$|[□■☑☐口ロ|｜日])", None, checkbox_hints, "fund_yes")
    fund_no = _detect_checkbox_in_texts(all_option_texts, r"(?<!の)無(?=$|[□■☑☐口ロ|｜])", None, checkbox_hints, "fund_no")
    if checkbox_hints and checkbox_hints.get("is_fund_mgmt_org") in (0, 1):
        is_fund_mgmt_org: Optional[int] = int(checkbox_hints["is_fund_mgmt_org"])
    elif fund_yes == 1 and fund_no != 1:
        is_fund_mgmt_org = 1
    elif fund_no == 1 and fund_yes != 1:
        is_fund_mgmt_org = 0
    else:
        is_fund_mgmt_org = None

    is_diet_clause_1 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第1号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_1")
    is_diet_clause_2 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第2号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_2")
    is_diet_clause_3 = _detect_checkbox_in_texts(all_option_texts, r"(?:第19条の7第1項)?第3号に係る国会議員関係政治団体", None, checkbox_hints, "is_diet_clause_3")
    is_diet_deemed = _detect_checkbox_in_texts(all_option_texts, r"みなし国会議員関係政治団体|第19条の7第2項|第19条の16の3", None, checkbox_hints, "is_diet_deemed")

    # Fallback: OCR often splits checkbox line and clause-number line across 2 lines
    joined_all = "\n".join(unicodedata.normalize("NFKC", t) for t in all_option_texts)
    _chk_cls = r"[■☑✔✓●◆◉⬛☒回図◇四]"
    if is_diet_clause_1 is None and any(
        re.search(rf"{_chk_cls}\s*(?:政治資金規正)?法第19条の7第1項$", re.sub(r"\s+", "", unicodedata.normalize("NFKC", t)))
        for t in all_option_texts
    ):
        is_diet_clause_1 = 1
    if is_diet_clause_1 is None and re.search(rf"{_chk_cls}\s*(?:政治資金規正)?法第19条の7第1項[\s\n]*第1号", joined_all):
        is_diet_clause_1 = 1
    if is_diet_clause_2 is None and re.search(rf"{_chk_cls}\s*(?:政治資金規正)?法第19条の7第1項[\s\n]*第2号", joined_all):
        is_diet_clause_2 = 1

    # Fund-mgmt & Diet candidate metadata: build clean column-separated streams when grid has >=2 cols
    fund_mgmt_office_type: Optional[str] = None
    fund_mgmt_notifier_name: Optional[str] = None
    fund_mgmt_designation_date: Optional[str] = None
    diet_candidates: List[Dict[str, Optional[str]]] = []

    desig_val = _extract_value_after_label(all_option_texts, ("指定年月日",), ("国会議員関係", "公職の種類"))
    if desig_val and re.search(r"[令和平成昭和\d]", desig_val):
        fund_mgmt_designation_date = desig_val

    left_col_lines: List[str] = []
    right_col_lines: List[str] = []
    for row in recognized_grid or []:
        raw_non_e = [str(c[0] or "") for c in row if normalize_text(c[0])]
        if not raw_non_e:
            continue
        if len(raw_non_e) >= 2:
            for ln_raw in raw_non_e[0].splitlines():
                nt_ln = normalize_text(ln_raw)
                if nt_ln:
                    left_col_lines.append(nt_ln)
            for cell_r in raw_non_e[1:]:
                for ln_raw in cell_r.splitlines():
                    nt_ln = normalize_text(ln_raw)
                    if nt_ln:
                        right_col_lines.append(nt_ln)
        elif len(row) >= 2 and not normalize_text(row[0][0]):
            for ln_raw in raw_non_e[0].splitlines():
                nt_ln = normalize_text(ln_raw)
                if nt_ln:
                    right_col_lines.append(nt_ln)
        else:
            for ln_raw in raw_non_e[0].splitlines():
                nt_ln = normalize_text(ln_raw)
                if nt_ln:
                    left_col_lines.append(nt_ln)
                    right_col_lines.append(nt_ln)

    # 1) Extract fund_mgmt_notifier_name & fund_mgmt_public_office from left column stream (fallback: all_option_texts)
    fund_stream = left_col_lines or [
        ln.strip() for t in all_option_texts for ln in str(t).splitlines() if ln and ln.strip()
    ]
    pending_notifier_lbl = False
    for ln in fund_stream:
        nt = unicodedata.normalize("NFKC", ln).strip()
        comp = re.sub(r"\s+", "", nt)
        if "候補者" in comp and "公職の種類" in comp:
            continue
        if fund_mgmt_office_type is None and (
            "公職の種類" in comp or re.search(r"公\s*職.?(?:の\s*種)?\s*類", comp)
        ):
            val_off = _clean_cover_value(re.sub(r"^.*?公\s*職(?:\s*の\s*種)?\s*類\s*(?:等)?", "", nt))
            if val_off and not any(bad in re.sub(r"\s+", "", val_off) for bad in ("候補者", "資金管理団体", "届出", "氏名", "該当なし", "現職・候補")):
                fund_mgmt_office_type = val_off
        if (
            "資金管理団体の届" in comp
            or "届出をした" in comp
            or "した者の氏名" in comp
            or "した者の比名" in comp
            or (
                re.search(r"^者\s*の\s*(?:氏\s*名|比\s*名)", nt) is not None
                and not any(k in comp for k in ("代表者", "責任者", "担当者", "会計", "事務", "候補者"))
            )
        ):
            if "候補者" in comp:
                continue
            m_noti = re.search(r"(?:した者の\s*(?:氏名|比名)|届出をした者の\s*(?:氏名|比名)|者\s*の\s*(?:氏\s*名|比\s*名))\s*(.*)$", nt)
            tail_n = _clean_cover_person_name(re.split(r"\s*(?:資金管理|公\s*職|[\(（]現職)", m_noti.group(1))[0]) if m_noti else None
            if tail_n and len(re.sub(r"\s+", "", tail_n)) >= 2:
                if fund_mgmt_notifier_name is None:
                    fund_mgmt_notifier_name = tail_n
                pending_notifier_lbl = False
            else:
                pending_notifier_lbl = True
            continue
        if pending_notifier_lbl:
            if any(st in comp for st in ("資金管理団体の指定", "指定の期間", "国会議員関係", "から", "まで", "電話", "現職")):
                pending_notifier_lbl = False
            elif re.fullmatch(r"(?:[（(]?[姓氏北名楚史挺][）)]?\s*)+", comp):
                continue
            else:
                tail_n = _clean_cover_person_name(re.split(r"\s*(?:資金管理|公\s*職|[\(（]現職)", nt)[0])
                if tail_n and len(re.sub(r"\s+", "", tail_n)) >= 2 and fund_mgmt_notifier_name is None:
                    fund_mgmt_notifier_name = tail_n
                pending_notifier_lbl = False

    if is_fund_mgmt_org is None and fund_no != 1 and (
        fund_mgmt_office_type or fund_mgmt_notifier_name or fund_mgmt_designation_date
    ):
        is_fund_mgmt_org = 1

    # 2) Extract diet_candidates (supports multi-line split '公職の候補者' / 'の氏名等(1人目)氏名' / '等氏名')
    cand_stream = right_col_lines or [
        ln.strip() for t in all_option_texts for ln in str(t).splitlines() if ln and ln.strip()
    ]
    expecting_cand_line = False
    pending_cand_idx: Optional[int] = None
    for ln in cand_stream:
        nt = unicodedata.normalize("NFKC", ln).strip()
        comp = re.sub(r"\s+", "", nt)
        if not comp:
            continue
        if "資金管理団体の" in comp and "候補者" not in comp and "国会議員" not in comp:
            continue
        if "国会議員関係政治団体" in comp or "特例の適用期間" in comp or "指定の期間" in comp:
            expecting_cand_line = False
            if "特例の適用期間" in comp:
                break
        if "公職の候補者" in comp:
            expecting_cand_line = True
            m_inline_c = re.search(r"候補者の?(?:氏\s*名|比\s*名|名)?\s*等?\s*(?:[\(（]\s*[1-3１-３]人目\s*[\)）])?\s*(.*)$", nt)
            tail_c = re.split(r"\s*(?:公\s*職\s*(?:の\s*種)?\s*類|[\(（]現職|[\(（]19)", m_inline_c.group(1))[0] if m_inline_c else ""
            if re.search(r"[（(]\s*[23２３]人目\s*[）)]", comp) and not _clean_cover_person_name(re.sub(r"^.*?[23２３]人目[）)]", "", nt)):
                continue
            cleaned_c = _clean_cover_person_name(tail_c)
            if cleaned_c and len(re.sub(r"\s+", "", cleaned_c)) >= 2 and not re.search(r"公職の種類|国会議員|選挙区|比例|現職", cleaned_c):
                if not any(c.get("name") == cleaned_c for c in diet_candidates):
                    diet_candidates.append({"name": cleaned_c, "office": None})
                    pending_cand_idx = len(diet_candidates) - 1
                expecting_cand_line = False
            continue

        # Multi-line candidate name line: 'の氏名等(1人目)阿部俊子', 'の氏名等坂井学', 'の 名本田 太郞', '等平沢 勝栄'
        m_name_ln = re.search(
            r"^(?:の\s*(?:氏\s*名|比\s*名|名)\s*等?|等)\s*(?:[\(（]\s*[1-3１-３]人目\s*[\)）])?\s*(.*)$",
            nt,
        )
        if m_name_ln and (expecting_cand_line or "の氏名" in comp or "1人目" in comp):
            if re.search(r"[23２３]人目", comp):
                after_num = re.sub(r"^.*?[23２３]人目[）)]\s*", "", nt)
                tail_m = re.split(r"\s*(?:公\s*職\s*(?:の\s*種)?\s*類|[\(（]現職|[\(（]19)", after_num)[0]
                cleaned_c = _clean_cover_person_name(tail_m)
            else:
                tail_m = re.split(r"\s*(?:公\s*職\s*(?:の\s*種)?\s*類|[\(（]現職|[\(（]19)", m_name_ln.group(1))[0]
                cleaned_c = _clean_cover_person_name(tail_m)
            if cleaned_c and len(re.sub(r"\s+", "", cleaned_c)) >= 2 and not re.search(r"公職の種類|国会議員|選挙区|比例|現職", cleaned_c):
                if not any(c.get("name") == cleaned_c for c in diet_candidates):
                    diet_candidates.append({"name": cleaned_c, "office": None})
                    pending_cand_idx = len(diet_candidates) - 1
            expecting_cand_line = False
            continue

        if ("公職の種類" in comp or re.search(r"公\s*職(?:\s*の\s*種)?\s*類", comp)) and pending_cand_idx is not None:
            val_off = _clean_cover_value(re.sub(r"^.*?公\s*職(?:\s*の\s*種)?\s*類\s*(?:等)?", "", nt))
            if val_off and not any(bad in re.sub(r"\s+", "", val_off) for bad in ("候補者", "資金管理団体", "届出", "氏名", "該当なし")):
                if not diet_candidates[pending_cand_idx].get("office"):
                    diet_candidates[pending_cand_idx]["office"] = val_off
                pending_cand_idx = None

    diet_candidates_json = json.dumps(diet_candidates, ensure_ascii=False) if diet_candidates else None
    postal_code: Optional[str] = None
    if office_address_raw:
        m_zip = re.search(r"〒?\s*(\d{3}-\d{4})", office_address_raw)
        if m_zip:
            postal_code = m_zip.group(1)

    fiscal_year_era: Optional[str] = None
    m_era = re.search(r"((?:令和|平成|昭和)\s*\d{1,2}\s*年)\s*分", joined_all)
    if m_era:
        fiscal_year_era = re.sub(r"\s+", "", m_era.group(1))

    return {
        "org_name_raw": org_name_raw,
        "org_name_furigana": org_name_kana,
        "postal_code": postal_code,
        "office_address_raw": office_address_raw,
        "representative_name_raw": representative_name_raw,
        "treasurer_name_raw": treasurer_name_raw,
        "fiscal_year_era": fiscal_year_era,
        "fiscal_year": None,
        "org_code": org_code,
        "carry_over_prev_cover": None,
        "clerk_name_raw": staff_name_raw,
        "phone_number_raw": office_phone,
        "is_cat_party": is_cat_party,
        "is_cat_party_branch": is_cat_party_branch,
        "is_cat_fund_org": is_cat_fund_org,
        "is_cat_law18_2": is_cat_law18_2,
        "is_cat_other": is_cat_other,
        "is_cat_other_branch": is_cat_other_branch,
        "is_area_multi_pref": is_area_multi_pref,
        "is_area_single_pref": is_area_single_pref,
        "is_fund_mgmt_org": is_fund_mgmt_org,
        "fund_mgmt_public_office": fund_mgmt_office_type,
        "fund_mgmt_office_status": None,
        "fund_mgmt_notifier_name": fund_mgmt_notifier_name,
        "fund_mgmt_period_start": fund_mgmt_designation_date,
        "fund_mgmt_period_end": None,
        "is_diet_clause_1": is_diet_clause_1,
        "is_diet_clause_2": is_diet_clause_2,
        "is_diet_clause_3": is_diet_clause_3,
        "is_diet_deemed": is_diet_deemed,
        "diet_candidate_name": diet_candidates[0].get("name") if diet_candidates else None,
        "diet_public_office": diet_candidates[0].get("office") if diet_candidates else None,
        "diet_office_status": None,
        "diet_candidates_json": diet_candidates_json,
        "diet_special_period_start": None,
        "diet_special_period_end": None,
        "admin_stamps_json": None,
        "confidence": float(min(confs)) if confs else None,
        "raw_text": "\n".join(seq_lines) if seq_lines else None,
    }


def parse_son2_summary_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Dict[str, Any]:
    """Parse その2 into structured form_02_summary columns, preserving detected 0 vs undetected NULL."""
    rows, _inc = parse_son2_summary(recognized_grid)
    out: Dict[str, Any] = {
        "total_income": None,
        "carry_over_prev": None,
        "income_current_year": None,
        "total_expense": None,
        "carry_over_next": None,
        "dues_amount": None,
        "dues_member_count": None,
        "donation_individual": None,
        "donation_specified": None,
        "donation_corp": None,
        "donation_political_org": None,
        "donation_subtotal": None,
        "donation_mediated": None,
        "donation_anonymous": None,
        "donation_total": None,
        "donation_remarks": None,
        "business_income_total": None,
        "specified_party_income": None,
        "party_over200k_income": None,
        "party_mediated_income": None,
        "loan_income_total": None,
        "grant_income_total": None,
        "other_income_total": None,
        "other_income_under100k": None,
        "other_income_over100k": None,
        "ordinary_expense_total": None,
        "exp_personnel": None,
        "exp_utility": None,
        "exp_supplies": None,
        "exp_office": None,
        "political_expense_total": None,
        "exp_org_activity": None,
        "exp_election": None,
        "exp_business_total": None,
        "exp_business_media": None,
        "exp_business_pr": None,
        "exp_business_party": None,
        "exp_business_other": None,
        "exp_research": None,
        "exp_grants": None,
        "exp_other": None,
        "expense_remarks": None,
        "confidence": None,
        "raw_text": None,
    }

    label_to_col = (
        ("収入総額", "total_income"),
        ("入総額", "total_income"),
        ("前年からの繰越額", "carry_over_prev"),
        ("前年からの", "carry_over_prev"),
        ("本年の収入額", "income_current_year"),
        ("本年の収入", "income_current_year"),
        ("本年収入", "income_current_year"),
        ("支出総額", "total_expense"),
        ("出総額", "total_expense"),
        ("支総額", "total_expense"),
        ("支出額", "total_expense"),
        ("翌年への繰越額", "carry_over_next"),
        ("具年への繰越額", "carry_over_next"),
        ("年への繰越額", "carry_over_next"),
        ("年の額", "carry_over_next"),
        ("個人の負担する党費又は会費", "dues_amount"),
        ("党費又は会費", "dues_amount"),
        ("うち特定寄附", "donation_specified"),
        ("うちあっせんに係るもの", "donation_mediated"),
        ("寄附のあっせんによるもの", "donation_mediated"),
        ("政党匿名寄附", "donation_anonymous"),
        ("政治団体からの寄附", "donation_political_org"),
        ("政治団体からの寄付", "donation_political_org"),
        ("政治寸体からの寄附", "donation_political_org"),
        ("法人その他の団体からの寄附", "donation_corp"),
        ("法人その他の団体からの寄付", "donation_corp"),
        ("法人その他の寸体からの寄付", "donation_corp"),
        ("個人からの寄附", "donation_individual"),
        ("個人が寄附", "donation_individual"),
        ("個人か寄附", "donation_individual"),
        ("(ア)個人からの", "donation_individual"),
        ("寄附の合計", "donation_total"),
        ("寄附合計", "donation_total"),
        ("合計(ア", "donation_total"),
        ("計(ア+", "donation_total"),
        ("計(ア十", "donation_total"),
        ("(ア+イ", "donation_total"),
        ("(ア十イ", "donation_total"),
        ("合(ア", "donation_total"),
        ("合(アイ", "donation_total"),
        ("合(アーイ", "donation_total"),
        ("寄附小計", "donation_subtotal"),
        ("小計(ア", "donation_subtotal"),
        ("小記(ア", "donation_subtotal"),
        ("小((ア)", "donation_subtotal"),
        ("(ア)+(イ)", "donation_subtotal"),
        ("(ア)十(イ)", "donation_subtotal"),
        (")ア(+", "donation_subtotal"),
        ("小計(イ)+(ウ)", "donation_subtotal"),
        ("特定パーティー", "specified_party_income"),
        ("機関紙誌の発行その他の事業による収入", "business_income_total"),
        ("借入金", "loan_income_total"),
        ("本部又は支部から供与された交付金に係る収入", "grant_income_total"),
        ("その他の収入", "other_income_total"),
        ("経常経費の合計", "ordinary_expense_total"),
        ("経常経費", "ordinary_expense_total"),
        ("人件費", "exp_personnel"),
        ("(1)費", "exp_personnel"),
        ("光熱水費", "exp_utility"),
        ("(2)水費", "exp_utility"),
        ("備品・消耗品費", "exp_supplies"),
        ("備品消耗品費", "exp_supplies"),
        ("事務所費", "exp_office"),
        ("(4)所費", "exp_office"),
        ("政治活動費の合計", "political_expense_total"),
        ("政治活動費", "political_expense_total"),
        ("組織活動費", "exp_org_activity"),
        ("選挙関係費", "exp_election"),
        ("機関紙誌の発行その他の事業費", "exp_business_total"),
        ("機関紙誌の発行事業費", "exp_business_media"),
        ("宣伝事業費", "exp_business_pr"),
        ("政治資金パーティー開催事業費", "exp_business_party"),
        ("その他の事業費", "exp_business_other"),
        ("調査研究費", "exp_research"),
        ("寄附・交付金", "exp_grants"),
        ("その他の経費", "exp_other"),
    )

    def _row_zero_marker(raw_row: List[Tuple[str, float]]) -> bool:
        comps = [re.sub(r"[\s\.・¥￥円,]+", "", unicodedata.normalize("NFKC", txt or "")) for txt, _ in raw_row[1:]]
        digit_only = [c for c in comps if c.isdigit()]
        if digit_only:
            joined = "".join(digit_only)
            return joined == "0"
        # Single zero/deg marker when no real positive digits appear in the row
        non_empty_c = [c for c in comps if c]
        if len(non_empty_c) >= 1 and all(c in ("〇", "○", "゜", "\u309a", "°") for c in non_empty_c):
            return True
        return any(c in ("〇", "○", "゜", "\u309a", "°") for c in comps) and not any(re.search(r"[1-9]", c) for c in comps)

    multi_zero_flags: List[str] = []
    confs: List[float] = []
    raw_lines: List[str] = []
    cands_by_col: Dict[str, List[int]] = {}

    def _add_col_cands(col_name: str, vals: Sequence[int]) -> None:
        bucket = cands_by_col.setdefault(col_name, [])
        for v in vals:
            if v is not None and int(v) not in bucket:
                bucket.append(int(v))

    prev_carry_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        if rec.get("confidence") is not None:
            confs.append(float(rec["confidence"]))
        if rec.get("raw_text"):
            raw_lines.append(str(rec["raw_text"]))
        lbl = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        cands = list(rec.get("amount_candidates") or [])
        cand_src = rec.get("cleaned_raw_text") or rec.get("raw_text")
        if cand_src:
            raw_parts = str(cand_src).split(" | ")[1:]
            for cv in extract_row_amount_candidates(raw_parts or [str(cand_src)], allow_zero=True):
                if cv not in cands:
                    cands.append(cv)
        amt = int(cands[0]) if cands else None
        if amt is None and re.search(r"[|｜]\s*[〇○]\s*$", unicodedata.normalize("NFKC", rec.get("raw_text") or "")):
            amt = 0
            cands.insert(0, 0)
        for kw, col in label_to_col:
            if kw in lbl:
                if col == "dues_amount" and ("員数" in lbl or "納入した人の" in lbl) and "金額" not in lbl:
                    continue
                if col == "carry_over_prev":
                    prev_carry_idx = idx_r
                _add_col_cands(col, cands)
                if out[col] is None and amt is not None:
                    out[col] = amt
                break
        if ("党費" in lbl or "会費" in lbl) and "金額" in lbl and "員数" in lbl and len(cands) >= 2:
            if out["dues_amount"] is None:
                out["dues_amount"] = int(cands[0])
            if out["dues_member_count"] is None:
                out["dues_member_count"] = int(cands[1])
        if ("党費" in lbl or "会費" in lbl or "員数" in lbl) and out["dues_member_count"] is None:
            raw_t = unicodedata.normalize("NFKC", rec.get("raw_text") or "")
            m_cnt = re.search(r"(\d[0-9,]*)\s*人", raw_t)
            if m_cnt:
                out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))
            elif "員数" in lbl and "金額" not in lbl and cands:
                out["dues_member_count"] = int(cands[0])
        if idx_r > 0 and ("員数" in lbl or "納入した人の" in lbl or "人数" in lbl or "三数" in lbl) and out["dues_amount"] is None:
            prev_rec = rows[idx_r - 1]
            prev_lbl = re.sub(r"[\s\.・:：|｜]+", "", unicodedata.normalize("NFKC", prev_rec.get("item_name") or ""))
            if re.match(r"^金[額類頼領頭顔]", prev_lbl) and "寄附" not in prev_lbl and "区分" not in prev_lbl:
                prev_cands = list(prev_rec.get("amount_candidates") or [])
                prev_src = prev_rec.get("cleaned_raw_text") or prev_rec.get("raw_text")
                if prev_src:
                    for cv in extract_row_amount_candidates(str(prev_src).split(" | ")[1:] or [str(prev_src)], allow_zero=True):
                        if cv not in prev_cands:
                            prev_cands.append(cv)
                if prev_cands:
                    _add_col_cands("dues_amount", prev_cands)
                    out["dues_amount"] = int(prev_cands[0])

    # Positional top-5 anchoring around (前年からの繰越額) when garbled OCR damaged '収入総額'/'支出総額'
    if prev_carry_idx is not None:
        for offset, col_name in ((-1, "total_income"), (1, "income_current_year"), (2, "total_expense"), (3, "carry_over_next")):
            pos = prev_carry_idx + offset
            if 0 <= pos < len(rows):
                c_pos = list(rows[pos].get("amount_candidates") or [])
                if rows[pos].get("raw_text"):
                    for cv in extract_row_amount_candidates(str(rows[pos]["raw_text"]).split(" | ")[1:], allow_zero=True):
                        if cv not in c_pos:
                            c_pos.append(cv)
                if c_pos:
                    _add_col_cands(col_name, c_pos)
                    if out[col_name] is None:
                        out[col_name] = int(c_pos[0])

    # Scan raw recognized_grid (split dual-column halves and strip pref code cols first)
    in_dues_block = False
    in_donation_block = False
    seen_core5_end = False
    exp_section: Optional[str] = None
    core5_set = {"carry_over_prev", "income_current_year", "total_income", "total_expense", "carry_over_next"}
    pref_layout2 = _detect_pref_code_layout(recognized_grid)
    for r_idx, orig_grid_row in enumerate(recognized_grid or []):
        split_idx = _find_dual_column_split(orig_grid_row)
        grid_halves = [orig_grid_row[:split_idx], orig_grid_row[split_idx:]] if split_idx is not None else [orig_grid_row]
        for half_idx, raw_grid_row in enumerate(grid_halves):
            grid_row = _strip_pref_code_from_row(raw_grid_row, pref_layout2)
            row_texts = [normalize_text(c[0]) or "" for c in grid_row]
            row_text = " ".join(t for t in row_texts if t)
            row_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", row_text))
            if not row_comp:
                continue
            if "経常経費" in row_comp or any(k in row_comp for k in ("人件費", "光熱水費", "備品", "事務所費")):
                exp_section = "ordinary"
            elif "政治活動費" in row_comp or any(k in row_comp for k in ("組織活動費", "選挙関係費", "調査研究費", "寄附・交付金", "その他の経費")):
                exp_section = "political"
            if any(k in row_comp for k in ("翌年への繰越額", "翌年への繰越", "繰越額")) and "前年" not in row_comp:
                seen_core5_end = True
            if ("寄附" in row_comp and ("区分" in row_comp or "除く" in row_comp)) or "(2)寄附" in row_comp or "2)寄附" in row_comp:
                in_dues_block = False
                in_donation_block = True
            if ("党費" in row_comp or "会費" in row_comp) and "員数" not in row_comp:
                in_dues_block = True
                if _row_zero_marker(grid_row) and out["dues_amount"] is None:
                    out["dues_amount"] = 0
                elif out["dues_amount"] is None and is_suspicious_multi_zero_cells(row_texts[1:]):
                    multi_zero_flags.append("SUSPICIOUS_MULTI_ZERO_AMOUNT:dues_amount")
                window_rows = recognized_grid[r_idx : min(len(recognized_grid), r_idx + 3)]
                window_txt = " ".join(normalize_text(c[0]) or "" for r in window_rows for c in r)
                if out["dues_member_count"] is None:
                    m_cnt = re.search(r"(\d[0-9,]*)\s*人", unicodedata.normalize("NFKC", window_txt))
                    if m_cnt:
                        out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))
            elif (
                in_dues_block
                or (
                    not in_donation_block
                    and seen_core5_end
                    and re.match(r"^(?:金[額類頼領頭顔]|[・\.]*金額)", row_comp)
                    and "区分" not in row_comp
                    and "備考" not in row_comp
                )
                or re.fullmatch(r"金[額類頼領頭顔]", re.sub(r"\s+", "", unicodedata.normalize("NFKC", row_texts[0] if row_texts else "")))
            ) and half_idx == 0:
                in_dues_block = True
                if (
                    re.match(r"^(?:金[額類頼領頭顔]|[・\.]*金額|[類頼領頭]・)", row_comp)
                    or (row_comp.startswith("金") and "・" in row_comp)
                ) and out["dues_amount"] is None:
                    if _row_zero_marker(grid_row):
                        out["dues_amount"] = 0
                    elif is_suspicious_multi_zero_cells(row_texts[1:]):
                        multi_zero_flags.append("SUSPICIOUS_MULTI_ZERO_AMOUNT:dues_amount")
                    else:
                        amt_d = join_split_amount_cells(row_texts[1:], allow_zero=True)
                        dues_rc = extract_row_amount_candidates([str(c[0] or "") for c in grid_row[1:]], allow_zero=True)
                        if amt_d is not None:
                            _add_col_cands("dues_amount", [amt_d])
                        if dues_rc:
                            _add_col_cands("dues_amount", dues_rc)
                        if amt_d is not None:
                            out["dues_amount"] = amt_d
                        elif dues_rc:
                            out["dues_amount"] = dues_rc[0]
                        if "員数" in row_comp and out["dues_member_count"] is None and len(dues_rc) >= 2:
                            out["dues_member_count"] = dues_rc[1]
                elif ("員数" in row_comp or re.match(r"^[員長貝三]数", row_comp)) and out["dues_member_count"] is None:
                    if _row_zero_marker(grid_row):
                        out["dues_member_count"] = 0
                    else:
                        for ct in row_texts[1:]:
                            nc = re.sub(r"[\s\.・人()（）,]+", "", unicodedata.normalize("NFKC", ct))
                            if nc.isdigit():
                                out["dues_member_count"] = int(nc)
                                break

            if in_donation_block and half_idx == 0 and out["donation_individual"] is None:
                first_c_comp = re.sub(r"[\s\.・:：()（）]+", "", unicodedata.normalize("NFKC", row_texts[0] if row_texts else ""))
                if first_c_comp and not any(
                    bad in first_c_comp for bad in ("寄附の区分", "除く", "特定", "法人", "政治団体", "小計", "あっせん", "匿名", "合計", "区分")
                ):
                    lookahead_txt = "".join(
                        re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(c[0] or "")))
                        for lr in (recognized_grid or [])[r_idx + 1 : min(len(recognized_grid or []), r_idx + 3)]
                        for c in lr
                    )
                    if "特定寄附" in lookahead_txt or "特定寄付" in lookahead_txt:
                        if _row_zero_marker(grid_row):
                            _add_col_cands("donation_individual", [0])
                            out["donation_individual"] = 0
                        elif not is_suspicious_multi_zero_cells(row_texts[1:]):
                            rc_ind = [
                                int(v)
                                for v in extract_row_amount_candidates([str(c[0] or "") for c in grid_row[1:]], allow_zero=True)
                                if 0 <= int(v) < 100_000_000_000
                            ]
                            if rc_ind:
                                _add_col_cands("donation_individual", rc_ind)
                                out["donation_individual"] = rc_ind[0]

            if ("小計" in row_comp or row_comp == "計") and "(ア" not in row_comp and "ア)" not in row_comp and (half_idx == 1 or exp_section in ("ordinary", "political")):
                sub_col = "ordinary_expense_total" if exp_section == "ordinary" else "political_expense_total"
                if _row_zero_marker(grid_row):
                    _add_col_cands(sub_col, [0])
                    if out[sub_col] is None:
                        out[sub_col] = 0
                elif is_suspicious_multi_zero_cells(row_texts[1:]):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{sub_col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                else:
                    rc = extract_row_amount_candidates([str(c[0] or "") for c in grid_row[1:]], allow_zero=True)
                    if rc:
                        _add_col_cands(sub_col, rc)
                        if out[sub_col] is None:
                            out[sub_col] = rc[0]

            matched_cols_in_row: List[str] = []
            for kw, col in label_to_col:
                if kw not in row_comp:
                    continue
                if col == "dues_amount" and ("員数" in row_comp or "納入した人の" in row_comp) and "金額" not in row_comp:
                    continue
                if col in matched_cols_in_row:
                    continue
                if _row_zero_marker(grid_row):
                    _add_col_cands(col, [0])
                    if out[col] is None:
                        out[col] = 0
                elif is_suspicious_multi_zero_cells(row_texts[1:]):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                else:
                    row_cands = extract_row_amount_candidates([str(c[0] or "") for c in grid_row[1:]], allow_zero=True)
                    if row_cands:
                        _add_col_cands(col, row_cands)
                        if out[col] is None:
                            pick_idx = min(len(matched_cols_in_row), len(row_cands) - 1) if len(row_cands) > len(matched_cols_in_row) else 0
                            out[col] = row_cands[pick_idx]
                matched_cols_in_row.append(col)
                if col not in core5_set:
                    break

    # Safe fallback from fallback_text ONLY for explicit single-0 / 〇 / ゜ or multi-digit formatted amounts
    fb_lines = [unicodedata.normalize("NFKC", ln).strip() for ln in (fallback_text or "").splitlines() if ln and ln.strip()]
    prev_fb_cands: List[int] = []
    in_dues_fb = False
    in_donation_fb = False
    seen_core5_end_fb = False
    for fb_idx, ln in enumerate(fb_lines):
        ln_norm = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", ln)
        comp = re.sub(r"\s+", "", ln_norm)
        if any(k in comp for k in ("翌年への繰越額", "翌年への繰越")) and "前年" not in comp:
            seen_core5_end_fb = True
        if ("寄附" in comp and ("区分" in comp or "除く" in comp)) or "(2)寄附" in comp or "2)寄附" in comp:
            in_dues_fb = False
            in_donation_fb = True
        if ("党費又は会費" in comp or "個人の負担する党費" in comp) and "員数" not in comp:
            in_dues_fb = True
        elif (in_dues_fb or (not in_donation_fb and seen_core5_end_fb)) and re.match(r"^(?:金[|｜\s・\.]*[額類頼領頭顔]|金額)", comp) and "区分" not in comp and "備考" not in comp and out["dues_amount"] is None:
            in_dues_fb = True
            tail_d = re.sub(r"^金[|｜\s・\.]*[額類頼領頭顔]?", "", comp)
            if re.match(r"^(?:[・\.\|｜:：]*0(?:[円|｜]|$)(?!0)|[・\.\|｜:：]*[〇○゜\u309a°])", tail_d):
                _add_col_cands("dues_amount", [0])
                out["dues_amount"] = 0
            else:
                cells_d = [c.strip() for c in ln_norm.split("|") if c.strip()]
                amt_dj = join_split_amount_cells(cells_d[1:], allow_zero=True) if len(cells_d) > 1 else None
                dues_rc_fb = extract_row_amount_candidates(cells_d[1:], allow_zero=True) if len(cells_d) > 1 else []
                if dues_rc_fb:
                    _add_col_cands("dues_amount", dues_rc_fb)
                dues_c = [amt_dj] if amt_dj is not None else extract_amount_candidates(tail_d, require_currency_or_hundreds=True)
                if dues_c:
                    _add_col_cands("dues_amount", [int(dues_c[-1])])
                    out["dues_amount"] = int(dues_c[-1])
        if in_donation_fb and out["donation_individual"] is None:
            cells_fb = [c.strip() for c in ln_norm.split("|") if c.strip()]
            first_fb_comp = re.sub(r"[\s\.・:：()（）]+", "", cells_fb[0]) if cells_fb else ""
            if (
                first_fb_comp
                and len(cells_fb) >= 2
                and not any(
                    bad in first_fb_comp for bad in ("寄附の区分", "除く", "特定", "法人", "政治団体", "小計", "あっせん", "匿名", "合計", "区分")
                )
            ):
                la_fb = "".join(re.sub(r"\s+", "", x) for x in fb_lines[fb_idx + 1 : min(len(fb_lines), fb_idx + 3)])
                if "特定寄附" in la_fb or "特定寄付" in la_fb:
                    rc_fb_ind = [
                        int(v)
                        for v in extract_row_amount_candidates(cells_fb[1:], allow_zero=True)
                        if 0 <= int(v) < 100_000_000_000
                    ]
                    if rc_fb_ind:
                        _add_col_cands("donation_individual", rc_fb_ind)
                        out["donation_individual"] = rc_fb_ind[0]
        if ("党費" in comp or "会費" in comp or "納入員数" in comp or "員数" in comp) and out["dues_member_count"] is None:
            m_cnt = re.search(r"(\d[0-9,]*)\s*人", ln_norm)
            if m_cnt:
                out["dues_member_count"] = int(m_cnt.group(1).replace(",", ""))
        if not re.search(r"[\u3040-\u9fff]", ln_norm):
            pc = extract_amount_candidates(ln_norm, require_currency_or_hundreds=True)
            if pc:
                prev_fb_cands = pc
                continue
        matched_fb = False
        for kw, col in label_to_col:
            if kw in comp:
                if col == "dues_amount" and ("員数" in comp or "納入した人の" in comp) and "金額" not in comp:
                    continue
                matched_fb = True
                m_kw = re.search(re.escape(kw), comp)
                tail = comp[m_kw.end() :] if m_kw else ""
                if tail and re.match(r"^(?:[|｜:：()（）人]*0(?:[人円(]|$)(?!0)|[〇○゜\u309a°])", tail) and not prev_fb_cands:
                    _add_col_cands(col, [0])
                    if out[col] is None:
                        out[col] = 0
                elif tail and re.match(r"^[|｜:：]*0{2,}(?:[円|｜]|$)", tail):
                    flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                    if flag not in multi_zero_flags:
                        multi_zero_flags.append(flag)
                elif tail and re.search(r"\d", tail):
                    cands = extract_amount_candidates(tail, require_currency_or_hundreds=True)
                    if cands:
                        _add_col_cands(col, [int(c) for c in cands])
                        if out[col] is None:
                            out[col] = int(cands[-1])
                elif prev_fb_cands:
                    _add_col_cands(col, [int(c) for c in prev_fb_cands])
                    if out[col] is None:
                        out[col] = int(prev_fb_cands[-1])
                break
        prev_fb_cands = [] if matched_fb else []

    # Add sub-income category sum candidates (e.g. donation_total + dues + business + loan + grant + other)
    don_cands: List[int] = []
    for dk in ("donation_total", "donation_subtotal"):
        dv0 = out.get(dk)
        if dv0 is not None and int(dv0) not in don_cands:
            don_cands.append(int(dv0))
        for dv in cands_by_col.get(dk) or []:
            if int(dv) not in don_cands:
                don_cands.append(int(dv))
    if not don_cands:
        don_cands = [0]
    other_cats = sum(
        int(out.get(k) or 0)
        for k in ("dues_amount", "business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
    )
    for dv in don_cands:
        sub_inc = int(dv) + other_cats
        if sub_inc > 0:
            _add_col_cands("income_current_year", [sub_inc])

    reconcile_son2_with_identities(out, cands_by_col)

    # Repair dues_amount inflated by leading stray border box when core5 income_current_year is confirmed
    ic_solved = out.get("income_current_year")
    dues_cur = out.get("dues_amount")
    if ic_solved is not None and int(ic_solved) > 0 and dues_cur is not None and int(dues_cur) > int(ic_solved):
        don_used = out.get("donation_total")
        if don_used is None:
            don_used = out.get("donation_subtotal")
        other_inc = sum(
            int(v or 0)
            for v in (
                don_used,
                out.get("business_income_total"),
                out.get("loan_income_total"),
                out.get("grant_income_total"),
                out.get("other_income_total"),
            )
        )
        dues_cands = [int(c) for c in (cands_by_col.get("dues_amount") or []) if 0 <= int(c) <= int(ic_solved)]
        dues_target = int(ic_solved) - other_inc
        if other_inc <= int(ic_solved) and dues_target in dues_cands:
            out["dues_amount"] = dues_target
        elif dues_cands:
            suffix_cands = [c for c in dues_cands if str(int(dues_cur)).endswith(str(c))]
            if other_inc <= int(ic_solved):
                fit = [c for c in (suffix_cands or dues_cands) if c <= dues_target]
                if fit:
                    out["dues_amount"] = max(fit)
            elif suffix_cands:
                out["dues_amount"] = max(suffix_cands)

    # Deterministic donation & zero propagation on その2
    don_keys = ("donation_individual", "donation_corp", "donation_political_org", "donation_subtotal", "donation_anonymous", "donation_total")
    if out["income_current_year"] == 0 and all(out.get(k) in (None, 0) for k in don_keys):
        out["donation_subtotal"] = 0
        out["donation_total"] = 0
    if out["total_expense"] == 0 and out.get("ordinary_expense_total") in (None, 0) and out.get("political_expense_total") in (None, 0):
        out["ordinary_expense_total"] = 0
        out["political_expense_total"] = 0

    d_ind, d_corp, d_pol = out.get("donation_individual"), out.get("donation_corp"), out.get("donation_political_org")
    d_anon = out.get("donation_anonymous")
    if any(v is not None for v in (d_ind, d_corp, d_pol)):
        calc_sub = int(d_ind or 0) + int(d_corp or 0) + int(d_pol or 0)
        has_don_mz = any("donation_" in f for f in multi_zero_flags)
        cur_sub = out.get("donation_subtotal")
        cur_tot = out.get("donation_total")
        if cur_sub is None and (not has_don_mz) and (
            all(v is not None for v in (d_ind, d_corp, d_pol))
            or (cur_tot is not None and calc_sub + int(d_anon or 0) == int(cur_tot))
            or (out.get("income_current_year") is not None and calc_sub <= int(out["income_current_year"]))
        ):
            out["donation_subtotal"] = calc_sub
        elif (
            cur_sub is not None
            and calc_sub > 0
            and calc_sub > int(cur_sub)
            and (
                str(calc_sub).startswith(str(cur_sub))
                or (calc_sub in (cands_by_col.get("donation_subtotal") or []) and str(calc_sub).endswith(str(cur_sub)))
            )
            and (out.get("income_current_year") is None or calc_sub <= int(out["income_current_year"]))
        ):
            out["donation_subtotal"] = calc_sub
        cur_sub2 = out.get("donation_subtotal")
        if cur_sub2 is not None and d_anon in (None, 0) and not has_don_mz:
            is_tail_clipped_tot = (
                cur_tot is not None
                and cur_tot > 0
                and int(cur_sub2) > int(cur_tot)
                and (
                    str(cur_sub2).startswith(str(cur_tot))
                    or (int(cur_sub2) in (cands_by_col.get("donation_total") or []) and str(cur_sub2).endswith(str(cur_tot)))
                    or (int(cur_tot) * 10 <= int(cur_sub2) < int(cur_tot) * 10 + 10)
                    or (int(cur_tot) == int(cur_sub2) // 10)
                    or (int(cur_tot) % 10 == 0 and int(cur_tot) // 10 == int(cur_sub2) // 10)
                )
            )
            if cur_tot is None or is_tail_clipped_tot:
                out["donation_total"] = int(cur_sub2)
            elif (
                cur_tot is not None
                and calc_sub > 0
                and cur_tot > 0
                and calc_sub > int(cur_tot)
                and calc_sub == int(cur_sub2)
                and (str(calc_sub).startswith(str(cur_tot)) or str(calc_sub).endswith(str(cur_tot)))
            ):
                out["donation_total"] = calc_sub
    if (
        out.get("donation_subtotal") is not None
        and out.get("donation_total") is not None
        and int(out["donation_subtotal"]) == int(out["donation_total"]) > 0
        and int(out.get("donation_corp") or 0) == 0
        and int(out.get("donation_political_org") or 0) == 0
        and out.get("donation_individual") is not None
        and int(out["donation_individual"]) > int(out["donation_subtotal"])
        and str(int(out["donation_individual"])).endswith(str(int(out["donation_subtotal"])))
    ):
        out["donation_individual"] = int(out["donation_subtotal"])
    elif out.get("donation_subtotal") is not None and d_anon in (None, 0):
        cur_sub2 = int(out["donation_subtotal"])
        cur_tot = out.get("donation_total")
        if cur_tot is None or (
            cur_tot > 0
            and cur_sub2 > int(cur_tot)
            and (
                str(cur_sub2).startswith(str(cur_tot))
                or (int(cur_tot) % 10 == 0 and int(cur_tot) // 10 == int(cur_sub2) // 10)
            )
        ):
            out["donation_total"] = cur_sub2
    elif out.get("donation_total") is not None and d_anon in (None, 0) and out.get("donation_subtotal") is None:
        out["donation_subtotal"] = int(out["donation_total"])

    # Repair single OCR-inflated donation component when donation_subtotal == donation_total is confirmed
    if (
        out.get("donation_subtotal") is not None
        and out.get("donation_total") is not None
        and int(out["donation_subtotal"]) == int(out["donation_total"]) > 0
        and out.get("donation_anonymous") in (None, 0)
    ):
        sub_v = int(out["donation_subtotal"])
        don_cat_cols = ("donation_individual", "donation_corp", "donation_political_org")
        cur_sum_3 = sum(int(out.get(k) or 0) for k in don_cat_cols)
        if cur_sum_3 != sub_v:
            rep_cands: List[Tuple[str, int]] = []
            for k in don_cat_cols:
                others = [out.get(o) for o in don_cat_cols if o != k]
                if any(o is None for o in others):
                    continue
                other_s = sum(int(o) for o in others if o is not None)
                rem = sub_v - other_s
                if rem < 0:
                    continue
                kv = out.get(k)
                if kv is not None and int(kv) > rem:
                    kvs, rs = str(int(kv)), str(rem)
                    if (
                        (rem == 0 and int(kv) < 1000)
                        or rem in (cands_by_col.get(k) or [])
                        or (rem > 0 and len(rs) >= 4 and (kvs.endswith(rs[-4:]) or kvs.startswith(rs[:4]) or rs in kvs))
                    ):
                        rep_cands.append((k, rem))
            if len(rep_cands) == 1:
                out[rep_cands[0][0]] = rep_cands[0][1]

    # If その2都 already confirmed total_expense and ordinary_expense_total, infer political_expense_total when unambiguous
    if out.get("total_expense") is not None:
        te = int(out["total_expense"])
        oe = out.get("ordinary_expense_total")
        pe = out.get("political_expense_total")
        if oe is not None and pe is None and 0 <= int(oe) <= te:
            out["political_expense_total"] = te - int(oe)
        elif pe is not None and oe is None and 0 <= int(pe) <= te:
            out["ordinary_expense_total"] = te - int(pe)

    out["confidence"] = float(min(confs)) if confs else None
    out["raw_text"] = "\n".join(raw_lines) if raw_lines else (fallback_text.strip() or None)
    if multi_zero_flags:
        out["_multi_zero_flags"] = multi_zero_flags
    return out


def reconcile_son2_with_identities(
    out: Dict[str, Any],
    cands_by_col: Dict[str, List[int]],
) -> None:
    """Reconcile the 5 core summary totals on その2 using exact arithmetic equations and OCR candidate lists."""
    core_cols = ("carry_over_prev", "income_current_year", "total_income", "total_expense", "carry_over_next")
    present_cnt = sum(1 for col in core_cols if out.get(col) is not None or bool(cands_by_col.get(col)))
    if present_cnt < 3:
        return

    p0 = out.get("carry_over_prev")
    c0 = out.get("income_current_year")
    i0 = out.get("total_income")
    e0 = out.get("total_expense")
    n0 = out.get("carry_over_next")
    if (
        p0 is not None and c0 is not None and i0 is not None and e0 is not None and n0 is not None
        and int(p0) + int(c0) == int(i0) and int(i0) - int(e0) == int(n0)
    ):
        return

    # Pass A: Search over OCR candidate combinations for exact satisfaction of BOTH identities
    opts: Dict[str, List[Tuple[int, int, int]]] = {}  # (val, is_primary, rank_penalty)
    for col in core_cols:
        prim = out.get(col)
        col_cands: List[int] = []
        if prim is not None:
            col_cands.append(int(prim))
        for cv in cands_by_col.get(col) or []:
            if int(cv) not in col_cands and len(col_cands) < 6:
                col_cands.append(int(cv))
        opts[col] = [
            (val, 1 if (prim is not None and val == int(prim) and idx == 0) else 0, idx)
            for idx, val in enumerate(col_cands)
        ]

    if all(opts[col] for col in core_cols):
        # Quick lookup map for total_income and carry_over_next to keep search O(N^3) ~ <500 checks
        i_map = {v: (is_p, rk) for v, is_p, rk in opts["total_income"]}
        n_map = {v: (is_p, rk) for v, is_p, rk in opts["carry_over_next"]}
        best_score: Optional[Tuple[int, int]] = None
        best_tuple: Optional[Tuple[int, int, int, int, int]] = None
        tie = False
        for vp, pp, rp in opts["carry_over_prev"]:
            for vc, pc, rc in opts["income_current_year"]:
                vi = vp + vc
                if vi not in i_map:
                    continue
                pi, ri = i_map[vi]
                for ve, pe, re_ in opts["total_expense"]:
                    vn = vi - ve
                    if vn < 0 or vn not in n_map:
                        continue
                    pn, rn = n_map[vn]
                    prim_hits = pp + pc + pi + pe + pn
                    if prim_hits < 2:
                        continue
                    if vi == 0 and prim_hits < 3:
                        continue
                    score = (prim_hits, -(rp + rc + ri + re_ + rn))
                    if best_score is None or score > best_score:
                        best_score = score
                        best_tuple = (vp, vc, vi, ve, vn)
                        tie = False
                    elif score == best_score and best_tuple != (vp, vc, vi, ve, vn):
                        tie = True
        if best_tuple is not None and not tie:
            for col, val in zip(core_cols, best_tuple):
                out[col] = val
            return

    # Pass B: Check if 4 of 5 fields satisfy identities; first fill a single missing (None) field,
    # then safely repair a single corrupted non-zero field (never overwrite explicit 0 or break ties arbitrarily).
    def _solve_single_field(only_missing: bool) -> Optional[Tuple[int, int, int, int, int]]:
        best_sc: Optional[Tuple[int, int, int]] = None
        best_res: Optional[Tuple[int, int, int, int, int]] = None
        tie = False

        def _consider(
            target_col: str,
            solved_val: int,
            ph: int,
            rank_sum: int,
            cand_tuple: Tuple[int, int, int, int, int],
        ) -> None:
            nonlocal best_sc, best_res, tie
            cur_v = out.get(target_col)
            if only_missing:
                if cur_v is not None or ph < 2:
                    return
                suffix_match = 0
            else:
                if cur_v is None or int(cur_v) == 0:
                    return
                cur_s = str(int(cur_v))
                sol_s = str(int(solved_val))
                min_len = min(len(cur_s), len(sol_s))
                suffix_match = (
                    1
                    if (
                        int(cur_v) > 0
                        and solved_val > 0
                        and min_len >= 3
                        and (
                            sol_s.endswith(cur_s)
                            or cur_s.endswith(sol_s)
                            or sol_s.startswith(cur_s)
                            or cur_s.startswith(sol_s)
                            or (len(cur_s) >= 4 and len(sol_s) >= len(cur_s) and cur_s[0] == sol_s[0] and sol_s.endswith(cur_s[-3:]))
                            or (len(sol_s) >= 4 and len(cur_s) >= len(sol_s) and sol_s[0] == cur_s[0] and cur_s.endswith(sol_s[-3:]))
                        )
                    )
                    else 0
                )
                if not (ph >= 3 or (ph >= 2 and suffix_match == 1)):
                    return
            sc = (ph, suffix_match, -rank_sum)
            if best_sc is None or sc > best_sc:
                best_sc = sc
                best_res = cand_tuple
                tie = False
            elif sc == best_sc and best_res != cand_tuple:
                tie = True

        # Case 1: total_income = p + c, matching e + n
        if opts["carry_over_prev"] and opts["income_current_year"] and opts["total_expense"] and opts["carry_over_next"]:
            e_plus_n: Dict[int, Tuple[int, int, int, int]] = {}
            for ve, pe, re_ in opts["total_expense"]:
                for vn, pn, rn in opts["carry_over_next"]:
                    s_en = ve + vn
                    sc_en = (pe + pn, -(re_ + rn))
                    if s_en not in e_plus_n or sc_en > (e_plus_n[s_en][2], -e_plus_n[s_en][3]):
                        e_plus_n[s_en] = (ve, vn, pe + pn, re_ + rn)
            for vp, pp, rp in opts["carry_over_prev"]:
                for vc, pc, rc in opts["income_current_year"]:
                    vi = vp + vc
                    if vi > 0 and vi in e_plus_n:
                        ve, vn, pen, ren = e_plus_n[vi]
                        _consider("total_income", vi, pp + pc + pen, rp + rc + ren, (vp, vc, vi, ve, vn))
        # Case 2: carry_over_prev = i - c, with i - e == n
        if opts["total_income"] and opts["total_expense"] and opts["carry_over_next"] and opts["income_current_year"]:
            for vi, pi, ri in opts["total_income"]:
                if vi <= 0:
                    continue
                for ve, pe, re_ in opts["total_expense"]:
                    vn = vi - ve
                    for vn2, pn, rn in opts["carry_over_next"]:
                        if vn != vn2:
                            continue
                        for vc, pc, rc in opts["income_current_year"]:
                            if 0 <= vc <= vi:
                                vp = vi - vc
                                _consider("carry_over_prev", vp, pi + pe + pn + pc, ri + re_ + rn + rc, (vp, vc, vi, ve, vn))
        # Case 3: income_current_year = i - p, with i - e == n
        if opts["total_income"] and opts["total_expense"] and opts["carry_over_next"] and opts["carry_over_prev"]:
            for vi, pi, ri in opts["total_income"]:
                if vi <= 0:
                    continue
                for ve, pe, re_ in opts["total_expense"]:
                    vn = vi - ve
                    for vn2, pn, rn in opts["carry_over_next"]:
                        if vn != vn2:
                            continue
                        for vp, pp, rp in opts["carry_over_prev"]:
                            if 0 <= vp <= vi:
                                vc = vi - vp
                                _consider("income_current_year", vc, pi + pe + pn + pp, ri + re_ + rn + rp, (vp, vc, vi, ve, vn))
        # Case 4: total_expense = i - n, with p + c == i
        if opts["carry_over_prev"] and opts["income_current_year"] and opts["total_income"] and opts["carry_over_next"]:
            i_set = {vi: (pi, ri) for vi, pi, ri in opts["total_income"] if vi > 0}
            for vp, pp, rp in opts["carry_over_prev"]:
                for vc, pc, rc in opts["income_current_year"]:
                    vi = vp + vc
                    if vi not in i_set:
                        continue
                    pi, ri = i_set[vi]
                    for vn, pn, rn in opts["carry_over_next"]:
                        if 0 <= vn <= vi:
                            ve = vi - vn
                            _consider("total_expense", ve, pp + pc + pi + pn, rp + rc + ri + rn, (vp, vc, vi, ve, vn))
        # Case 5: carry_over_next = i - e, with p + c == i
        if opts["carry_over_prev"] and opts["income_current_year"] and opts["total_income"] and opts["total_expense"]:
            i_set = {vi: (pi, ri) for vi, pi, ri in opts["total_income"] if vi > 0}
            for vp, pp, rp in opts["carry_over_prev"]:
                for vc, pc, rc in opts["income_current_year"]:
                    vi = vp + vc
                    if vi not in i_set:
                        continue
                    pi, ri = i_set[vi]
                    for ve, pe, re_ in opts["total_expense"]:
                        if 0 <= ve <= vi:
                            vn = vi - ve
                            _consider("carry_over_next", vn, pp + pc + pi + pe, rp + rc + ri + re_, (vp, vc, vi, ve, vn))
        return best_res if (best_res is not None and not tie) else None

    solved = _solve_single_field(only_missing=True)
    if solved is None:
        solved = _solve_single_field(only_missing=False)
    if solved is not None:
        for col, val in zip(core_cols, solved):
            out[col] = val
        return

    # Pass C: Strong dual-equation recovery for income_current_year when carry-over subtraction
    # (total_income - total_expense == carry_over_next) holds exactly and 0 <= carry_over_prev <= total_income,
    # ONLY when income_current_year is missing, zero, corroborated by breakdown sum, or heavily truncated (>= 50% diff).
    if (
        p0 is not None
        and i0 is not None
        and e0 is not None
        and n0 is not None
        and int(i0) > 0
        and int(e0) >= 0
        and int(n0) >= 0
        and (int(i0) - int(e0) == int(n0))
        and 0 <= int(p0) <= int(i0)
        and (c0 is None or int(p0) + int(c0) != int(i0))
    ):
        solved_c = int(i0) - int(p0)
        if (
            c0 is None
            or int(c0) == 0
            or solved_c in (cands_by_col.get("income_current_year") or [])
            or abs(solved_c - int(c0)) >= max(solved_c // 2, 100_000)
        ):
            out["income_current_year"] = solved_c


_SON13_KEY_MAP: Tuple[Tuple[str, str], ...] = (
    ("経常経費", "ordinary_expense_total"),
    ("人件費", "exp_personnel"),
    ("光熱水費", "exp_utility"),
    ("水費", "exp_utility"),
    ("備品・消耗品費", "exp_supplies"),
    ("備品消耗品費", "exp_supplies"),
    ("(3)品費", "exp_supplies"),
    ("政治活動費", "political_expense_total"),
    ("事務所費", "exp_office"),
    ("組織活動費", "exp_org_activity"),
    ("選挙関係費", "exp_election"),
    ("機関紙誌の発行その他の事業費", "exp_business_total"),
    ("機関紙誌の発行事業費", "exp_business_media"),
    ("宣伝事業費", "exp_business_pr"),
    ("政治資金パーティー開催事業費", "exp_business_party"),
    ("その他の事業費", "exp_business_other"),
    ("調査研究費", "exp_research"),
    ("寄附・交付金", "exp_grants"),
    ("(5)金", "exp_grants"),
    ("その他の経費", "exp_other"),
    ("合計", "expense_grand_total"),
    ("合言", "expense_grand_total"),
    ("支出総額", "expense_grand_total"),
)


def parse_son13_expense_summary_structured(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Dict[str, Any]:
    """Parse その13 into a single form_13_expense_summary dict preserving 0 vs NULL."""
    rows, _tot = parse_son13_expense_summary(recognized_grid)
    out: Dict[str, Any] = {col: None for _kw, col in _SON13_KEY_MAP}
    out["remarks_json"] = "{}"
    out["confidence"] = None
    out["raw_text"] = None

    confs: List[float] = []
    raw_lines: List[str] = []
    cands13: Dict[str, List[int]] = {}

    def _add13(col_name: str, vals: Sequence[int]) -> None:
        b = cands13.setdefault(col_name, [])
        for v in vals:
            if v is not None and int(v) not in b:
                b.append(int(v))

    util_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        if rec.get("confidence") is not None:
            confs.append(float(rec["confidence"]))
        if rec.get("raw_text"):
            raw_lines.append(str(rec["raw_text"]))
        lbl_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        cands = list(rec.get("amount_candidates") or [])
        cand_src13 = rec.get("cleaned_raw_text") or rec.get("raw_text")
        if cand_src13:
            for cv in extract_row_amount_candidates(str(cand_src13).split(" | ")[1:], allow_zero=True):
                if cv not in cands:
                    cands.append(cv)
        amt = int(cands[0]) if cands else None
        if amt is None and re.search(r"[|｜]\s*[〇○゜\u309a°]\s*$", unicodedata.normalize("NFKC", rec.get("raw_text") or "")):
            amt = 0
            cands.insert(0, 0)
        for pat, col in _SON13_KEY_MAP:
            if pat not in lbl_comp:
                continue
            # Do not let section header rows shared with sub-item labels lock 経常経費/政治活動費 totals
            if pat == "経常経費":
                if any(k in lbl_comp for k in ("人件費", "光熱水費", "水費", "備品", "事務所費", "事務費")):
                    continue
                if any(k in lbl_comp for k in ("(1)", "(I)", "1)")):
                    col = "exp_personnel"
            if pat == "政治活動費":
                if any(k in lbl_comp for k in ("組織活動費", "選挙関係費", "機関紙誌", "宣伝", "パーティー", "調査研究費", "寄附", "その他の経費")):
                    continue
                if any(k in lbl_comp for k in ("(1)", "(I)", "1)")):
                    col = "exp_org_activity"
            if col == "exp_utility":
                util_idx = idx_r
            _add13(col, cands)
            if out[col] is None and amt is not None:
                out[col] = amt
            break

    # Positional fallback for (1) 人件費 right before (2) 光熱水費
    if util_idx is not None and util_idx - 1 >= 0:
        c_pers = list(rows[util_idx - 1].get("amount_candidates") or [])
        if c_pers:
            _add13("exp_personnel", c_pers)
            if out["exp_personnel"] is None:
                out["exp_personnel"] = int(c_pers[0])

    # Positional fallback for 経常経費小計 (before political section) and 政治活動費小計 (after political section)
    pol_start_idx: Optional[int] = None
    for idx_r, rec in enumerate(rows):
        lbl_r = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rec.get("item_name") or ""))
        if any(k in lbl_r for k in ("政治活動費", "組織活動費", "選挙関係費", "調査研究費", "その他の経費")):
            pol_start_idx = idx_r
            break

    ord_start = util_idx + 1 if util_idx is not None else 0
    ord_end = pol_start_idx if pol_start_idx is not None and pol_start_idx > ord_start else len(rows)

    def _is_son13_subtotal_row(lbl_comp: str, raw_line: str = "") -> bool:
        if any(k in lbl_comp for k in ("この頁", "頁の小", "その他の支出")):
            return False
        if (
            "小計" in lbl_comp
            or ("小" in lbl_comp and "計" in lbl_comp)
            or "ノ計" in lbl_comp
            or "ノ言" in lbl_comp
            or "ノ」、計" in lbl_comp
            or lbl_comp == "小"
            or bool(re.match(r"^(?:小|ノ)[、」,\.\s・]*(?:[|｜])?(?:計|言|1|\(1\)|[（(]1[)）])", lbl_comp))
        ):
            return True
        if raw_line and re.match(r"^(?:ノ|小)[、」,\.\s・]*(?:[|｜]\s*)?(?:計|言|1)\b", unicodedata.normalize("NFKC", raw_line.strip())):
            return True
        return False

    for j in range(ord_start, ord_end):
        lbl_j = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rows[j].get("item_name") or ""))
        src_j = rows[j].get("cleaned_raw_text") or rows[j].get("raw_text") or ""
        if _is_son13_subtotal_row(lbl_j, str(src_j)):
            cj = list(rows[j].get("amount_candidates") or [])
            if src_j:
                parts_j = str(src_j).split(" | ")
                for pslice in (parts_j[1:], parts_j[2:]):
                    if pslice:
                        for cv in extract_row_amount_candidates(pslice, allow_zero=True):
                            if cv not in cj:
                                cj.append(cv)
            if cj:
                _add13("ordinary_expense_total", cj)
                has_item_kw_j = any(k in lbl_j for k in ("事務所費", "所費", "人件費", "光熱", "水費", "備品"))
                multi_sub_j = _split_multi_number_cell_candidates(" ".join(str(src_j or "").split(" | ")[1:])) if has_item_kw_j else []
                if len(multi_sub_j) >= 2:
                    pick_j = multi_sub_j[-1]
                elif has_item_kw_j and len(cj) >= 2 and cj[0] < cj[1] <= 999_999_999_999:
                    pick_j = cj[1]
                else:
                    pick_j = cj[0]
                out["ordinary_expense_total"] = int(pick_j)
            if j + 1 < len(rows) and out["exp_org_activity"] is None and rows[j + 1].get("amount_candidates"):
                out["exp_org_activity"] = int(rows[j + 1]["amount_candidates"][0])
            break

    pol_search_start = pol_start_idx if pol_start_idx is not None else ord_start
    for j in range(len(rows) - 1, pol_search_start - 1, -1):
        lbl_j = re.sub(r"\s+", "", unicodedata.normalize("NFKC", rows[j].get("item_name") or ""))
        src_j = rows[j].get("cleaned_raw_text") or rows[j].get("raw_text") or ""
        if _is_son13_subtotal_row(lbl_j, str(src_j)):
            cj = list(rows[j].get("amount_candidates") or [])
            if src_j:
                parts_j = str(src_j).split(" | ")
                for pslice in (parts_j[1:], parts_j[2:]):
                    if pslice:
                        for cv in extract_row_amount_candidates(pslice, allow_zero=True):
                            if cv not in cj:
                                cj.append(cv)
            if cj:
                _add13("political_expense_total", cj)
                has_item_kw_j = any(k in lbl_j for k in ("その他の経費", "調査研究費", "寄附", "選挙", "組織", "事業費"))
                multi_sub_j = _split_multi_number_cell_candidates(" ".join(str(src_j or "").split(" | ")[1:])) if has_item_kw_j else []
                if len(multi_sub_j) >= 2:
                    pick_j = multi_sub_j[-1]
                elif has_item_kw_j and len(cj) >= 2 and cj[0] < cj[1] <= 999_999_999_999:
                    pick_j = cj[1]
                else:
                    pick_j = cj[0]
                out["political_expense_total"] = int(pick_j)
            break

    multi_zero_flags: List[str] = []
    prev_fb13: List[int] = []
    fb13_sec: Optional[str] = None
    for ln in (fallback_text or "").splitlines():
        norm = re.sub(r"(\d)\)\s*(\d{3})", r"\1,\2", unicodedata.normalize("NFKC", ln).strip())
        if not norm:
            continue
        comp = re.sub(r"\s+", "", norm)
        if "経常経費" in comp or any(k in comp for k in ("人件費", "光熱水費", "備品", "事務所費")):
            fb13_sec = "ordinary"
        elif "政治活動費" in comp or any(k in comp for k in ("組織活動費", "選挙関係費", "調査研究費", "その他の経費")):
            fb13_sec = "political"
        if not re.search(r"[\u3040-\u9fff]", norm):
            pc = extract_amount_candidates(norm, require_currency_or_hundreds=True)
            if not pc:
                m_dot = re.search(r"\b(\d{1,3}(?:\.\s*\d{3})+)\b", norm)
                if m_dot:
                    pc = [int(re.sub(r"[\.\s]", "", m_dot.group(1)))]
            if pc:
                prev_fb13 = pc
                continue
        matched13 = False
        if _is_son13_subtotal_row(comp, norm) and fb13_sec in ("ordinary", "political"):
            sub_col13 = "ordinary_expense_total" if fb13_sec == "ordinary" else "political_expense_total"
            matched13 = True
            tail_sub = re.split(r"[|｜]", norm, maxsplit=1)[1] if "|" in norm or "｜" in norm else ""
            sub_cands = extract_amount_candidates(tail_sub, require_currency_or_hundreds=True) if tail_sub else []
            if prev_fb13:
                _add13(sub_col13, [int(c) for c in prev_fb13])
                if out[sub_col13] is None or out[sub_col13] == 0:
                    out[sub_col13] = int(prev_fb13[-1])
            elif sub_cands:
                _add13(sub_col13, [int(c) for c in sub_cands])
                if out[sub_col13] is None or out[sub_col13] == 0:
                    out[sub_col13] = int(sub_cands[-1])
            elif re.search(r"0|[〇○゜\u309a°]", comp):
                _add13(sub_col13, [0])
                if out[sub_col13] is None:
                    out[sub_col13] = 0
        for pat, col in _SON13_KEY_MAP:
            if matched13:
                break
            if pat not in comp:
                continue
            if pat == "経常経費":
                if any(k in comp for k in ("人件費", "光熱水費", "水費", "備品", "事務所費", "事務費")):
                    continue
                if any(k in comp for k in ("(1)", "(I)", "1)")):
                    col = "exp_personnel"
            if pat == "政治活動費":
                if any(k in comp for k in ("組織活動費", "選挙関係費", "機関紙誌", "宣伝", "パーティー", "調査研究費", "寄附", "その他の経費")):
                    continue
                if any(k in comp for k in ("(1)", "(I)", "1)")):
                    col = "exp_org_activity"
            matched13 = True
            m_kw = re.search(re.escape(pat), comp)
            tail = comp[m_kw.end() :] if m_kw else ""
            if tail and re.match(r"^(?:[|｜:：]*0(?:円|$)(?!0)|[〇○゜\u309a°])", tail) and not prev_fb13:
                _add13(col, [0])
                if out[col] is None:
                    out[col] = 0
            elif tail and re.match(r"^[|｜:：]*0{2,}(?:[円|｜]|$)", tail):
                flag = f"SUSPICIOUS_MULTI_ZERO_AMOUNT:{col}"
                if flag not in multi_zero_flags:
                    multi_zero_flags.append(flag)
            elif tail and re.search(r"\d", tail):
                cands = extract_amount_candidates(tail, require_currency_or_hundreds=True)
                if not cands:
                    m_dot = re.search(r"(\d{1,3}(?:\.\s*\d{3})+)", tail)
                    if m_dot:
                        cands = [int(re.sub(r"[\.\s]", "", m_dot.group(1)))]
                if cands:
                    _add13(col, [int(c) for c in cands])
                    if out[col] is None:
                        out[col] = int(cands[-1])
            elif prev_fb13:
                _add13(col, [int(c) for c in prev_fb13])
                if out[col] is None or (col == "expense_grand_total" and int(out[col]) not in prev_fb13):
                    out[col] = int(prev_fb13[-1])
            break
        if matched13 or prev_fb13:
            prev_fb13 = []

    # Internal equation reconciliation: ordinary_expense_total + political_expense_total == expense_grand_total
    reconcile_son13_with_summary2(out, None, cands13)

    out["confidence"] = float(min(confs)) if confs else None
    out["raw_text"] = "\n".join(raw_lines) if raw_lines else (fallback_text.strip() or None)
    if cands13:
        out["_cands"] = cands13
    if multi_zero_flags:
        out["_multi_zero_flags"] = multi_zero_flags
    return out


def reconcile_son13_with_summary2(
    out: Dict[str, Any],
    s2_total_expense: Optional[int],
    cands13: Optional[Dict[str, List[int]]] = None,
) -> None:
    """Reconcile その13 subtotals and grand total against internal sums and その2 total_expense."""
    prim_map = out.setdefault(
        "_prim",
        {
            "ordinary_expense_total": out.get("ordinary_expense_total"),
            "political_expense_total": out.get("political_expense_total"),
            "expense_grand_total": out.get("expense_grand_total"),
        },
    )
    for k_p, v_p in prim_map.items():
        out[k_p] = v_p

    cands = cands13 if cands13 is not None else (out.get("_cands") or {})

    ord_parts = [out.get(c) for c in ("exp_personnel", "exp_utility", "exp_supplies", "exp_office")]
    calc_ord = sum(int(v or 0) for v in ord_parts) if any(v is not None for v in ord_parts) else None
    pol_parts = [
        out.get(c)
        for c in ("exp_org_activity", "exp_election", "exp_business_total", "exp_research", "exp_grants", "exp_other")
    ]
    calc_pol = sum(int(v or 0) for v in pol_parts) if any(v is not None for v in pol_parts) else None

    def _opts(col: str, extra: Optional[int] = None) -> List[int]:
        res: List[int] = []
        if out.get(col) is not None:
            res.append(int(out[col]))
        for v in cands.get(col) or []:
            if int(v) not in res and len(res) < 6:
                res.append(int(v))
        if extra is not None and extra > 0 and extra not in res and len(res) < 6:
            res.append(int(extra))
        return res

    o_opts = _opts("ordinary_expense_total", calc_ord)
    p_opts = _opts("political_expense_total", calc_pol)
    g_opts = _opts("expense_grand_total")

    o_cur = prim_map["ordinary_expense_total"]
    p_cur = prim_map["political_expense_total"]
    g_cur = prim_map["expense_grand_total"]

    if s2_total_expense is not None:
        exp_target = int(s2_total_expense)
        if o_cur is not None and p_cur is not None:
            f13_sum = int(o_cur) + int(p_cur)
            if 0 < f13_sum < 1_000_000_000 and exp_target >= 1_000_000_000 and str(exp_target).endswith(str(f13_sum)):
                out["expense_grand_total"] = f13_sum
                return
        if exp_target == 0 and g_cur is None and (o_cur in (None, 0)) and (p_cur in (None, 0)):
            out["expense_grand_total"] = 0
            return
        # Guard against synthesizing phantom >=500M その13 totals from an unanchored corrupted その2 total_expense
        f13_known_vals = [
            int(v)
            for v in (o_cur, p_cur, g_cur, calc_ord, calc_pol)
            if v is not None and 0 < int(v) < 500_000_000
        ]
        max_f13_known = max(f13_known_vals) if f13_known_vals else 0
        s2_anchored_on_f13 = (
            (exp_target in g_opts)
            or ((o_cur is not None or p_cur is not None) and int(o_cur or 0) + int(p_cur or 0) == exp_target)
            or any(ov + pv == exp_target for ov in o_opts for pv in p_opts)
        )
        if (
            exp_target >= 500_000_000
            and not s2_anchored_on_f13
            and (max_f13_known == 0 or exp_target >= 10 * max_f13_known)
        ):
            return
        anchored = (
            (exp_target in g_opts)
            or ((o_cur is not None or p_cur is not None) and int(o_cur or 0) + int(p_cur or 0) == exp_target)
            or (exp_target in o_opts and p_cur in (None, 0))
            or (exp_target in p_opts and o_cur in (None, 0))
            or any(ov + pv == exp_target for ov in o_opts for pv in p_opts)
        )
        def _is_digits_clipped_or_suffix(corrupt_v: Optional[int], target_v: int) -> bool:
            if corrupt_v is None or int(corrupt_v) == 0:
                return False
            cs = str(int(corrupt_v))
            ts = str(int(target_v))
            return (
                (len(cs) >= 2 and (ts.startswith(cs) or ts.endswith(cs)))
                or (len(cs) >= 3 and len(ts) >= len(cs) and cs[0] == ts[0] and ts.endswith(cs[-2:]))
            )

        if anchored:
            out["expense_grand_total"] = exp_target
            o_search = o_opts if o_opts else ([0] if o_cur is None else [])
            p_search = p_opts if p_opts else ([0] if p_cur is None else [])
            best_pair_sc: Optional[Tuple[int, int]] = None
            best_pair: Optional[Tuple[int, int]] = None
            pair_tie = False
            for idx_o, ov in enumerate(o_search):
                for idx_p, pv in enumerate(p_search):
                    if ov + pv == exp_target:
                        sc = (
                            int(idx_o == 0 and o_cur is not None) + int(idx_p == 0 and p_cur is not None),
                            -(idx_o + idx_p),
                        )
                        if best_pair_sc is None or sc > best_pair_sc:
                            best_pair_sc = sc
                            best_pair = (ov, pv)
                            pair_tie = False
                        elif sc == best_pair_sc and best_pair != (ov, pv):
                            pair_tie = True
            if best_pair is not None and not pair_tie:
                if o_opts or o_cur is not None or best_pair[0] > 0:
                    out["ordinary_expense_total"] = best_pair[0]
                if p_opts or p_cur is not None or best_pair[1] > 0:
                    out["political_expense_total"] = best_pair[1]
                return
            elif o_cur is not None and p_cur is None and 0 <= int(o_cur) <= exp_target:
                out["political_expense_total"] = exp_target - int(o_cur)
                return
            elif p_cur is not None and o_cur is None and 0 <= int(p_cur) <= exp_target:
                out["ordinary_expense_total"] = exp_target - int(p_cur)
                return
            # Inside anchored: allow repairing missing/clipped/impossible political_expense_total without disturbing ordinary_expense_total
            if (
                o_cur is not None
                and 0 <= int(o_cur) <= exp_target
                and (
                    p_cur is None
                    or (
                        int(o_cur) + int(p_cur) != exp_target
                        and (
                            _is_digits_clipped_or_suffix(p_cur, exp_target - int(o_cur))
                            or (calc_pol is not None and calc_pol == exp_target - int(o_cur))
                            or (calc_ord is not None and calc_ord == int(o_cur) and calc_pol is not None and int(p_cur) < calc_pol <= exp_target - int(o_cur))
                            or (
                                int(p_cur) > exp_target
                                and (
                                    str(exp_target - int(o_cur)) in str(int(p_cur))
                                    or int(p_cur) >= 10 * max(exp_target, 1)
                                    or (calc_ord is not None and calc_ord == int(o_cur))
                                )
                            )
                        )
                    )
                )
            ):
                out["ordinary_expense_total"] = int(o_cur)
                out["political_expense_total"] = exp_target - int(o_cur)
                return
            if (
                p_cur is not None
                and 0 <= int(p_cur) <= exp_target
                and o_cur is not None
                and (
                    (calc_pol is not None and calc_pol == int(p_cur) and calc_ord is not None and int(o_cur) < calc_ord <= exp_target - int(p_cur))
                    or (
                        int(o_cur) > exp_target
                        and (
                            str(exp_target - int(p_cur)) in str(int(o_cur))
                            or int(o_cur) >= 10 * max(exp_target, 1)
                            or (calc_pol is not None and calc_pol == int(p_cur))
                        )
                    )
                )
            ):
                out["ordinary_expense_total"] = exp_target - int(p_cur)
                out["political_expense_total"] = int(p_cur)
                return
            return
        # Recover missing/mismatched/impossible political_expense_total when その2 total_expense & ordinary_expense_total are both valid

        if (
            o_cur is not None
            and 0 <= int(o_cur) <= exp_target
            and (
                p_cur is None
                or (int(p_cur) == 0 and int(o_cur) < exp_target and (g_cur is None or int(g_cur) != exp_target))
                or (
                    int(o_cur) + int(p_cur) != exp_target
                    and (
                        _is_digits_clipped_or_suffix(p_cur, exp_target - int(o_cur))
                        or (calc_pol is not None and calc_pol == exp_target - int(o_cur))
                        or (calc_ord is not None and calc_ord == int(o_cur) and calc_pol is not None and int(p_cur) < calc_pol <= exp_target - int(o_cur))
                        or (
                            int(p_cur) > exp_target
                            and (
                                str(exp_target - int(o_cur)) in str(int(p_cur))
                                or int(p_cur) >= 10 * max(exp_target, 1)
                                or (calc_ord is not None and calc_ord == int(o_cur))
                            )
                        )
                    )
                )
            )
        ):
            out["ordinary_expense_total"] = int(o_cur)
            out["political_expense_total"] = exp_target - int(o_cur)
            out["expense_grand_total"] = exp_target
            return
        # Mirror recovery when その2 total_expense & political_expense_total are valid but ordinary_expense_total was clipped/impossible
        if (
            p_cur is not None
            and 0 <= int(p_cur) <= exp_target
            and o_cur is not None
            and int(o_cur) + int(p_cur) != exp_target
            and (
                _is_digits_clipped_or_suffix(o_cur, exp_target - int(p_cur))
                or (calc_ord is not None and calc_ord == exp_target - int(p_cur))
                or (calc_pol is not None and calc_pol == int(p_cur) and calc_ord is not None and int(o_cur) < calc_ord <= exp_target - int(p_cur))
                or (
                    int(o_cur) > exp_target
                    and (
                        str(exp_target - int(p_cur)) in str(int(o_cur))
                        or int(o_cur) >= 10 * max(exp_target, 1)
                        or (calc_pol is not None and calc_pol == int(p_cur))
                    )
                )
            )
        ):
            out["ordinary_expense_total"] = exp_target - int(p_cur)
            out["political_expense_total"] = int(p_cur)
            out["expense_grand_total"] = exp_target
            return

    if o_cur is not None and p_cur is not None and g_cur is not None and int(o_cur) + int(p_cur) == int(g_cur):
        return

    if o_opts and p_opts and g_opts:
        g_set = {gv: idx for idx, gv in enumerate(g_opts)}
        best_sc: Optional[Tuple[int, int]] = None
        best_tri: Optional[Tuple[int, int, int]] = None
        tri_tie = False
        for idx_o, ov in enumerate(o_opts):
            for idx_p, pv in enumerate(p_opts):
                gv = ov + pv
                if gv in g_set:
                    if gv == 0 and (o_cur not in (None, 0) or p_cur not in (None, 0)):
                        continue
                    prim_hits = (
                        int(idx_o == 0 and o_cur is not None)
                        + int(idx_p == 0 and p_cur is not None)
                        + int(g_set[gv] == 0 and g_cur is not None)
                    )
                    if prim_hits < 2:
                        continue
                    sc = (prim_hits, -(idx_o + idx_p + g_set[gv]))
                    if best_sc is None or sc > best_sc:
                        best_sc = sc
                        best_tri = (ov, pv, gv)
                        tri_tie = False
                    elif sc == best_sc and best_tri != (ov, pv, gv):
                        tri_tie = True
        if best_tri is not None and not tri_tie:
            out["ordinary_expense_total"], out["political_expense_total"], out["expense_grand_total"] = best_tri
            return

    # Cross-infer single missing total when 2 of 3 primary values exist
    if g_cur is not None and g_cur > 0:
        if o_cur is not None and p_cur is None and 0 <= int(o_cur) <= int(g_cur):
            out["political_expense_total"] = int(g_cur) - int(o_cur)
        elif p_cur is not None and o_cur is None and 0 <= int(p_cur) <= int(g_cur):
            out["ordinary_expense_total"] = int(g_cur) - int(p_cur)

    # Fix clipped/single-char OCR drop on expense_grand_total when ord + pol differs by edit distance <= 1 (e.g. 144721023 vs 14472023)
    if (
        s2_total_expense is None
        and o_cur is not None
        and p_cur is not None
        and g_cur is not None
        and int(o_cur) + int(p_cur) != int(g_cur)
    ):
        sum_op = int(o_cur) + int(p_cur)
        s_sum = str(sum_op)
        s_g = str(int(g_cur))
        is_dist1 = False
        if abs(len(s_sum) - len(s_g)) == 1 and min(len(s_sum), len(s_g)) >= 5:
            longer, shorter = (s_sum, s_g) if len(s_sum) > len(s_g) else (s_g, s_sum)
            for k in range(len(longer)):
                if longer[:k] + longer[k + 1 :] == shorter:
                    is_dist1 = True
                    break
        if is_dist1:
            out["expense_grand_total"] = sum_op


_SON17_TEMPLATE_ITEMS: Tuple[Tuple[str, str, str], ...] = (
    ("ア", "土地", r"土地(?!の賃借権)"),
    ("イ", "建物", r"建物(?!の所有)"),
    ("ウ", "建物の所有を目的とする地上権又は土地の賃借権", r"地上権|賃借権"),
    ("エ", "取得の価額が100万円を超える動産", r"動産|^[工エ]取"),
    ("オ", "預金又は貯金", r"預金|貯金|普通預金|当金|^[オォす]損?預?金"),
    ("カ", "金銭信託", r"金銭信託|金.*信託|[カ力]金"),
    ("キ", "証券会社等に預託している有価証券", r"有価証券|証\s*券|証\s*巻"),
    ("ク", "出資による権利", r"出資による権利|出.*権利"),
    ("ケ", "貸付先ごとの残高が100万円を超える貸付金", r"貸付金"),
    ("コ", "支払われた金額が100万円を超える敷金", r"敷金"),
    ("サ", "取得の価額が100万円を超える施設の利用に関する権利", r"施設の利用|利用に関する[権程]|政科の価値"),
    ("シ", "借入先ごとの残高が100万円を超える借入金", r"借入金"),
)

_SON17_EMPTY_BOX_TOKENS = frozenset({"", "□", "☐", "ロ", "口", ".", "・", "-"})
_SON17_MARKED_BOX_OCR_TOKENS = frozenset({
    "■", "☑", "☒", "✓", "✔", "●", "◆", "レ",
    "囚", "図", "回", "四", "同", "困", "固", "目",
    "51", "15", "5", "IZ", "Z", "IV", "V",
})


def parse_son17_asset_summary(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
    asset_hints: Optional[Dict[str, int]] = None,
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse その17（資産等の状況）checklist (ア〜シ) without mistaking 有/無 checkboxes for yen amounts."""
    section = FORM_SPECS[17]["title"]
    rows: List[Dict[str, Any]] = []
    seen = set()

    # Locate 有 / 無 column indices from table header row (or infer columns 1/2 when square marks present)
    col_yes: Optional[int] = None
    col_no: Optional[int] = None
    for grid_row in recognized_grid or []:
        texts = [re.sub(r"\s+", "", unicodedata.normalize("NFKC", c[0] or "")) for c in grid_row]
        if "有" in texts and "無" in texts:
            col_yes = texts.index("有")
            col_no = texts.index("無")
            break
    if col_yes is None:
        box_tokens = _SON17_EMPTY_BOX_TOKENS | _SON17_MARKED_BOX_OCR_TOKENS
        for grid_row in recognized_grid or []:
            if len(grid_row) >= 3:
                c0 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[0][0] or ""))
                c1 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[1][0] or ""))
                c2 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", grid_row[2][0] or ""))
                if (c0.startswith(("ア", "イ", "ウ")) or "土地" in c0) and (c1 in box_tokens and c2 in box_tokens) and (c1 != "" or c2 != ""):
                    col_yes, col_no = 1, 2
                    break

    def _scan_line(texts_in_row: List[str], conf: Optional[float]) -> None:
        raw_joined = " | ".join(t for t in texts_in_row if t)
        comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw_joined))
        if not comp:
            return
        for ikey, iname, pat in _SON17_TEMPLATE_ITEMS:
            if ikey in seen:
                continue
            if re.match(rf"^(?:\({ikey}\)|{ikey}[.\s　])", comp) or re.search(pat, comp):
                has_asset: Optional[int] = None
                if col_yes is not None and col_no is not None and max(col_yes, col_no) < len(texts_in_row):
                    y_tok = re.sub(r"\s+", "", unicodedata.normalize("NFKC", texts_in_row[col_yes] or ""))
                    n_tok = re.sub(r"\s+", "", unicodedata.normalize("NFKC", texts_in_row[col_no] or ""))
                    y_checked = any(g in y_tok for g in _CHECKED_GLYPHS)
                    n_checked = any(g in n_tok for g in _CHECKED_GLYPHS)
                    if y_checked and not n_checked:
                        has_asset = 1
                    elif n_checked and not y_checked:
                        has_asset = 0
                    elif y_tok in _SON17_EMPTY_BOX_TOKENS and n_tok in _SON17_MARKED_BOX_OCR_TOKENS:
                        has_asset = 0
                    elif n_tok in _SON17_EMPTY_BOX_TOKENS and y_tok in _SON17_MARKED_BOX_OCR_TOKENS:
                        has_asset = 1
                else:
                    if re.search(r"[■☑✔✓●◆]\s*有", comp):
                        has_asset = 1
                    elif re.search(r"[■☑✔✓●◆]\s*無", comp):
                        has_asset = 0
                if has_asset is None and asset_hints and asset_hints.get(ikey) in (0, 1):
                    has_asset = int(asset_hints[ikey])
                seen.add(ikey)
                rows.append({
                    "section_type": section,
                    "item_key": ikey,
                    "item_name": iname,
                    "has_asset": has_asset,
                    "amount_candidates": [],
                    "date_str": None,
                    "payer_or_payee": None,
                    "address": None,
                    "occupation": None,
                    "remarks": f"{ikey} {iname}: " + ("有" if has_asset == 1 else "無" if has_asset == 0 else "未判定"),
                    "raw_text": raw_joined,
                    "confidence": conf,
                })
                break

    for grid_row in recognized_grid or []:
        texts = [normalize_text(c[0]) or "" for c in grid_row]
        confs = [float(c[1]) for c in grid_row if normalize_text(c[0])]
        _scan_line(texts, float(min(confs)) if confs else None)

    for ln in (fallback_text or "").splitlines():
        nt = normalize_text(ln)
        if nt:
            _scan_line([nt], None)

    return rows, None


def parse_son20_oath(
    recognized_grid: List[List[Tuple[str, float]]],
    fallback_text: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """Parse その20（宣誓書）metadata into both extracted_rows format and structured fields."""
    section = FORM_SPECS[20]["title"]
    lines: List[str] = []
    confs: List[float] = []
    for r in recognized_grid or []:
        parts = []
        for txt, cf in r:
            nt = normalize_text(txt)
            if nt:
                parts.append(nt)
                confs.append(float(cf))
        if parts:
            lines.append(" ".join(parts))
    for ln in (fallback_text or "").splitlines():
        nt = normalize_text(ln)
        if nt and nt not in lines:
            lines.append(nt)

    joined = "\n".join(lines)
    norm_all = unicodedata.normalize("NFKC", joined)
    submission_date_raw: Optional[str] = None
    treasurer_name_raw: Optional[str] = None
    authority_name_raw: Optional[str] = None
    oath_statement: Optional[str] = None

    m_date = re.search(r"((?:令和|平成|昭和)?\s*\d{1,2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)", norm_all)
    if m_date:
        submission_date_raw = re.sub(r"\s+", "", m_date.group(1))
    m_auth = re.search(r"([^\s\n]+(?:総務大臣|選挙管理委員会))", norm_all)
    if m_auth:
        authority_name_raw = m_auth.group(1).strip()
    m_treas = re.search(r"会計責任者(?:の氏名)?\s*[:：]?\s*([^\n]+)", norm_all)
    if m_treas:
        treasurer_name_raw = _clean_cover_value(m_treas.group(1))
    attach_receipts = _detect_checkbox_in_texts(lines, r"領収書等の写し")
    attach_audit_opinion = _detect_checkbox_in_texts(lines, r"監査意見書")
    attach_political_audit_report = _detect_checkbox_in_texts(lines, r"政治資金監査報告書")
    attach_confirmation_doc = _detect_checkbox_in_texts(lines, r"確認書")

    m_org = re.search(r"政治団体の名称\s*[:：]?\s*([^\n]+)", norm_all)
    org_name_raw = _clean_cover_value(m_org.group(1)) if m_org else None
    m_rep = re.search(r"代表者(?:の氏名)?\s*[:：]?\s*([^\n]+)", norm_all)
    representative_name_raw = _clean_cover_value(m_rep.group(1)) if m_rep else None

    conf_val = float(min(confs)) if confs else None
    summary_row = {
        "section_type": section,
        "item_name": "宣誓書",
        "amount_candidates": [],
        "date_str": submission_date_raw,
        "payer_or_payee": treasurer_name_raw,
        "address": None,
        "occupation": None,
        "remarks": authority_name_raw,
        "raw_text": joined or None,
        "confidence": conf_val,
        "_structured_son20": {
            "attach_receipts": attach_receipts,
            "attach_audit_opinion": attach_audit_opinion,
            "attach_political_audit_report": attach_political_audit_report,
            "attach_confirmation_doc": attach_confirmation_doc,
            "oath_date_str": submission_date_raw,
            "oath_date_iso": None,
            "org_name_raw": org_name_raw,
            "treasurer_name_raw": treasurer_name_raw,
            "has_treasurer_seal": None,
            "representative_name_raw": representative_name_raw,
            "has_representative_seal": None,
            "confidence": conf_val,
            "raw_text": joined or None,
        },
    }
    return ([summary_row] if (joined or submission_date_raw or treasurer_name_raw or authority_name_raw) else []), None

