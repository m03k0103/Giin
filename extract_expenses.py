# -*- coding: utf-8 -*-
"""
extract_expenses.py - 政治資金収支報告書 PDF「(その13) 支出項目別金額の内訳」および
「(その14) 経常経費の内訳」「(その15) 政治活動費の内訳」全費目抽出・検算・二層 DB 反映パイプライン

- 対象費目:
  1) 経常経費 (`expense_group = '経常経費'`): 人件費 / 光熱水費 / 備品・消耗品費 / 事務所費
  2) 政治活動費 (`expense_group = '政治活動費'`):
     組織活動費 / 選挙関係費 / 機関紙誌の発行その他の事業費 (ア〜エ) / 調査研究費 / 寄附・交付金 / その他の経費
- 人件費・光熱水費など明細記載対象外費目、および記載基準未満（5万円未満等）の少額支出は
  (その13) との突合差額から「その他の支出」集約レコード (`is_other_aggregate=1`) として補完し、
  報告書全体の支出総額と検算する。
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader

from download_seijishikin import is_valid_existing_pdf
from extract_expense_grants import (
    _assign_son15_col,
    _calibrate_son15_columns,
    _extract_footer_totals_from_words,
    _extract_son15_header_text,
    _group_words_into_lines,
    _is_ditto,
    _is_noise_payee,
    _load_ocr_cache,
    _norm_compact,
    _normalize_date_text,
    _parse_summary_amount,
    _render_pages_winrt_highres,
    _resolve_report_pdf,
    extract_son15_sub_category,
    is_post_son15_section,
    reconcile_grant_expenses,
)
from extract_seijishikin_donors import (
    _clean_field,
    _parse_amount,
    _render_pages_winrt,
    is_garbled_scanner_text,
)
from map_seijishikin_members import DEFAULT_REPORTS_DIR, run_winrt_ocr_batch
from member_name_db import atomic_write_json
import political_funds_db as pfdb

if sys.platform == 'win32':
    if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
        try:
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ALL_EXPENSES_OCR_CACHE_DIR = os.path.join(DEFAULT_REPORTS_DIR, 'r7_all_expenses_ocr_cache')
DEFAULT_ALL_EXPENSES_OCR_CACHE = DEFAULT_ALL_EXPENSES_OCR_CACHE_DIR

KEIJO_CATEGORIES: Tuple[str, ...] = (
    '人件費',
    '光熱水費',
    '備品・消耗品費',
    '事務所費',
)

SEIJI_CATEGORIES: Tuple[str, ...] = (
    '組織活動費',
    '選挙関係費',
    '機関紙誌の発行その他の事業費',
    '調査研究費',
    '寄附・交付金',
    'その他の経費',
)

ALL_EXPENSE_CATEGORIES: Tuple[str, ...] = KEIJO_CATEGORIES + SEIJI_CATEGORIES
NO_ITEMIZATION_CATEGORIES = {'人件費', '光熱水費'}

_LOW_QUALITY_OCR_RE = re.compile(r'(?:メロ\s*計|ノ刀|ゞの頁|^\s*゜\s*$|[僻洵腑味陳腕棘][ァ-ヶ一-龠])', re.MULTILINE)


def is_low_quality_embedded_text(text: str) -> bool:
    """pypdf 埋め込みテキスト層がスキャン由来の低品質 OCR テキストか判定する。"""
    if not text or len(text.strip()) < 40:
        return True
    if is_garbled_scanner_text(text):
        return True
    if _LOW_QUALITY_OCR_RE.search(text):
        return True
    # 1文字・1単語ごとに改行分割された低品質 Acrobat OCR テキスト層を検出
    non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(non_empty) >= 25:
        avg_len = sum(len(ln) for ln in non_empty) / len(non_empty)
        if avg_len < 12.0:
            return True
    return False


def _is_zero_token(token: str) -> bool:
    comp = _norm_compact(token)
    if comp in ('0', '゜', '°', 'O', 'o', '〇', '-', 'ー', '―', '−'):
        return True
    return False


def _extract_amount_and_paren(text: str) -> Tuple[Optional[int], Optional[int]]:
    """右欄テキストから `(本体金額, 括弧内明細小計)` を抽出する。"""
    paren_m = re.search(r'[（(]\s*([\d,，]+)\s*[）)]', text)
    itemized_val = _parse_summary_amount(paren_m.group(1)) if paren_m else None
    main_part = text[:paren_m.start()] if paren_m else text
    # 数字の間にかな・漢字・英小文字等の文字化けが混在しているセル（例: '0っ8ワ991', '1c..06041'）を誤認識しない
    cleaned_main = re.sub(r'[円¥￥\\＼,，.\s]', '', unicodedata.normalize('NFKC', main_part or ''))
    if re.search(r'[a-km-zA-HJ-Zぁ-んァ-ヶ一-龠]', cleaned_main):
        return None, itemized_val
    main_val = _parse_summary_amount(main_part)
    if main_val is None and _is_zero_token(main_part):
        main_val = 0
    return main_val, itemized_val


def _match_son13_row_kind(label_comp: str, current_group: str) -> Optional[Tuple[str, str]]:
    """
    (その13) の行ラベルから `(kind, key)` を判定する。
    kind: 'cat' | 'sub_jigyo' | 'keijo_subtotal' | 'seiji_subtotal' | 'grand_total'
    """
    if not label_comp:
        return None
    if '人件費' in label_comp:
        return ('cat', '人件費')
    if '光熱水費' in label_comp or '光水費' in label_comp or ('光熱' in label_comp and '水費' in label_comp):
        return ('cat', '光熱水費')
    if '備品' in label_comp or '消耗品' in label_comp:
        return ('cat', '備品・消耗品費')
    if '事務所費' in label_comp or '事所費' in label_comp:
        return ('cat', '事務所費')
    if '組織活動費' in label_comp:
        return ('cat', '組織活動費')
    if '選挙関係費' in label_comp:
        return ('cat', '選挙関係費')
    if (
        '機関紙誌の発行その他の事業費' in label_comp
        or '機誌そ他の費' in label_comp
        or ('機関紙誌' in label_comp and 'その他の事業費' in label_comp)
        or ('機' in label_comp and '誌' in label_comp and '他' in label_comp and '費' in label_comp)
    ):
        return ('cat', '機関紙誌の発行その他の事業費')
    if '機関紙誌の発行事業費' in label_comp or re.match(r'^ア機', label_comp):
        return ('sub_jigyo', '機関紙誌の発行事業費')
    if '宣伝事業費' in label_comp:
        return ('sub_jigyo', '宣伝事業費')
    if 'パーティー' in label_comp or '開催事業費' in label_comp or '開催費' in label_comp:
        return ('sub_jigyo', '政治資金パーティー開催事業費')
    if 'その他の事業費' in label_comp or 'その他の事費' in label_comp:
        return ('sub_jigyo', 'その他の事業費')
    if '調査研究費' in label_comp:
        return ('cat', '調査研究費')
    if ('寄附' in label_comp and '交付' in label_comp) or (
        re.search(r'(?:\(|（)?5(?:\)|）)?', label_comp) and ('寄附' in label_comp or '交付' in label_comp)
    ):
        return ('cat', '寄附・交付金')
    if 'その他の経費' in label_comp:
        return ('cat', 'その他の経費')
    if '小計' in label_comp:
        return ('seiji_subtotal' if current_group == '政治活動費' else 'keijo_subtotal', '小計')
    if '合計' in label_comp or label_comp in ('計', 'メロ計'):
        return ('grand_total', '合計')
    return None


def parse_son13_all_summary(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    「(その13) 3 支出項目別金額の内訳」から経常経費4費目・政治活動費6費目・小計・合計を抽出する。
    """
    comp = _norm_compact(text)
    if not (
        'その13' in comp
        or '支出項目別金額の内訳' in comp
        or ('支出の総括表' in comp and '資産等の総括表' not in comp)
    ):
        return None

    categories: Dict[str, Dict[str, Any]] = {}
    for c in KEIJO_CATEGORIES:
        categories[c] = {'total': None, 'itemized': None, 'expense_group': '経常経費'}
    for c in SEIJI_CATEGORIES:
        categories[c] = {'total': None, 'itemized': None, 'expense_group': '政治活動費'}

    sub_jigyo_sum = 0
    sub_jigyo_seen = False
    keijo_subtotal: Optional[int] = None
    seiji_subtotal: Optional[int] = None
    grand_total: Optional[int] = None
    current_group = '経常経費'
    matched_rows = 0

    def _apply_row(kind: str, key: str, main_val: Optional[int], item_val: Optional[int]):
        nonlocal sub_jigyo_sum, sub_jigyo_seen, keijo_subtotal, seiji_subtotal, grand_total, matched_rows
        if main_val is None:
            return
        matched_rows += 1
        if kind == 'cat':
            if categories[key]['total'] is None:
                categories[key]['total'] = main_val
            if item_val is not None and categories[key]['itemized'] is None:
                categories[key]['itemized'] = item_val
        elif kind == 'sub_jigyo':
            sub_jigyo_sum += main_val
            sub_jigyo_seen = True
        elif kind == 'keijo_subtotal' and keijo_subtotal is None:
            keijo_subtotal = main_val
        elif kind == 'seiji_subtotal' and seiji_subtotal is None:
            seiji_subtotal = main_val
        elif kind == 'grand_total' and grand_total is None:
            grand_total = main_val

    if words and img_w and img_h:
        # ヘッダ領域から「金額」「備考／本部又は支部」の X 境界を動的キャリブレーション
        amt_hdr_x: Optional[float] = None
        rem_hdr_x: Optional[float] = None
        for w in words:
            yr = w['y'] / float(img_h)
            if not (0.16 <= yr <= 0.30):
                continue
            xr = w['x'] / float(img_w)
            t_c = _norm_compact(w.get('t') or '')
            if t_c in ('金', '金額') and 0.25 <= xr <= 0.65:
                amt_hdr_x = xr if amt_hdr_x is None else min(amt_hdr_x, xr)
            elif (t_c in ('備', '備考', '本') or '本部' in t_c or (t_c == '考' and xr >= 0.70)) and xr >= 0.48:
                rem_hdr_x = 0.54 if t_c == '考' else (xr if rem_hdr_x is None else min(rem_hdr_x, xr))

        amount_x_min = max(0.28, amt_hdr_x - 0.03) if amt_hdr_x is not None else 0.33
        remarks_x_min = (
            max(amount_x_min + 0.15, rem_hdr_x - 0.025) if rem_hdr_x is not None else 1.01
        )

        lines = _group_words_into_lines(words, float(img_h), y_tol=0.015)
        for line_wds in lines:
            label_wds = [w for w in line_wds if (w['x'] / float(img_w)) < amount_x_min]
            label_comp = _norm_compact(''.join(w.get('t', '') for w in label_wds))
            if '政治活動費' in label_comp or '政台活動費' in label_comp:
                current_group = '政治活動費'
            elif '経常経費' in label_comp or '経経費' in label_comp:
                current_group = '経常経費'
            row_info = _match_son13_row_kind(label_comp, current_group)
            if not row_info:
                continue
            kind, key = row_info
            if kind == 'cat':
                current_group = categories[key]['expense_group']

            amt_wds = sorted(
                [w for w in line_wds if amount_x_min <= (w['x'] / float(img_w)) < remarks_x_min],
                key=lambda w: w['x'],
            )
            rem_wds = sorted(
                [w for w in line_wds if (w['x'] / float(img_w)) >= remarks_x_min],
                key=lambda w: w['x'],
            )
            sublines = _group_words_into_lines(amt_wds, float(img_h), y_tol=0.008)
            main_val: Optional[int] = None
            item_val: Optional[int] = None
            for sub_wds in sublines:
                amt_text = ''.join(w.get('t', '') for w in sub_wds)
                mv, iv = _extract_amount_and_paren(amt_text)
                if mv is not None:
                    main_val = mv
                    item_val = iv
                    break
            if item_val is None and rem_wds:
                rem_text = ''.join(w.get('t', '') for w in rem_wds)
                paren_m = re.search(r'[（(]\s*([\d,，]+)\s*[）)]', rem_text)
                if paren_m:
                    item_val = _parse_summary_amount(paren_m.group(1))
            if main_val is not None:
                _apply_row(kind, key, main_val, item_val)
    else:
        for raw_line in (text or '').splitlines():
            line_nfkc = unicodedata.normalize('NFKC', raw_line)
            line_comp = re.sub(r'\s+', '', line_nfkc)
            if '政治活動費' in line_comp:
                current_group = '政治活動費'
            elif '経常経費' in line_comp:
                current_group = '経常経費'
            row_info = _match_son13_row_kind(line_comp, current_group)
            if not row_info:
                continue
            kind, key = row_info
            if kind == 'cat':
                current_group = categories[key]['expense_group']
            tail = re.sub(
                r'^.*?(?:人件費|光熱水費|備品・消耗品費|消耗品費|事務所費|組織活動費|選挙関係費|'
                r'機関紙誌の発行その他の事業費|機関紙誌の発行事業費|宣伝事業費|開催事業費|その他の事業費|'
                r'調査研究費|交付金|寄附・交付金|寄附金|その他の経費|小計|合計|メロ計|計)',
                '',
                line_comp,
            )
            main_val, item_val = _extract_amount_and_paren(tail)
            _apply_row(kind, key, main_val, item_val)

    if matched_rows == 0:
        return None

    # 機関紙誌の発行その他の事業費の親行が未取得かつア〜エ小項目が読めた場合は合算補完
    if (categories['機関紙誌の発行その他の事業費']['total'] in (None, 0)) and sub_jigyo_seen and sub_jigyo_sum > 0:
        categories['機関紙誌の発行その他の事業費']['total'] = sub_jigyo_sum

    # 合計が未取得だが小計双方が揃っている場合は合算補完
    if grand_total is None and keijo_subtotal is not None and seiji_subtotal is not None:
        grand_total = keijo_subtotal + seiji_subtotal

    return {
        'categories': categories,
        'keijo_subtotal': keijo_subtotal,
        'seiji_subtotal': seiji_subtotal,
        'grand_total': grand_total,
    }


def _extract_parenthesized_subcat(text: str, default_val: str) -> str:
    m = re.search(r'[（(]([^）)]{1,24})[）)]', text)
    if m:
        val = m.group(1).strip()
        if (
            val
            and not re.fullmatch(r'[\d\s]+', val)
            and not any(kw in val for kw in ('団体', '事務所', '所在地', '人件費', '名称'))
        ):
            return val
    return default_val


def _extract_header_lines_text(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> Tuple[str, str]:
    """
    (その14)/(その15) のヘッダ領域を物理行単位で連結した文字列と、
    右側の項目別区分欄 (`x >= 0.58`) の文字列を返す。
    """
    if words and img_w and img_h:
        top_wds = [w for w in words if (w['y'] / float(img_h)) <= 0.24]
        lines = _group_words_into_lines(top_wds, float(img_h), y_tol=0.018)
        hdr_lines = [''.join(w.get('t', '') for w in ln) for ln in lines]
        right_wds = [
            w for w in words
            if (w['y'] / float(img_h)) <= 0.22 and (w['x'] / float(img_w)) >= 0.58
        ]
        right_lines = _group_words_into_lines(right_wds, float(img_h), y_tol=0.018)
        cat_box = ''.join(''.join(w.get('t', '') for w in ln) for ln in right_lines)
        return '\n'.join(hdr_lines), cat_box
    lines = (text or '').splitlines()[:12]
    return '\n'.join(lines), ''


def detect_expense_detail_page(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> Optional[Tuple[str, str, str]]:
    """
    ページが「(その14) 経常経費の内訳」または「(その15) 政治活動費の内訳」か判定し、
    `(expense_group, category, sub_category)` を返す。対象外ページは None。
    """
    comp_full = _norm_compact(text)
    if is_post_son15_section(text):
        return None

    is_son14 = (
        'その14' in comp_full
        or '経常経費(人件費を除く' in comp_full
        or '経常経費（人件費を除く' in comp_full
        or ('経常経費' in comp_full and '内訳' in comp_full and '支出の目的' in comp_full)
    )
    is_son15 = (
        'その15' in comp_full
        or '政治活動費の内訳' in comp_full
        or ('項目別区分' in comp_full and '支出の目的' in comp_full and not is_son14)
    )

    if not is_son14 and not is_son15:
        return None

    hdr, cat_box = _extract_header_lines_text(text, words=words, img_w=img_w, img_h=img_h)
    hdr_comp = _norm_compact(hdr)
    cat_box_comp = _norm_compact(cat_box)

    cat_part = hdr_comp
    if '項目別区分' in hdr_comp:
        cat_part = hdr_comp.split('項目別区分', 1)[1][:50]
    elif '項目別' in hdr_comp:
        cat_part = hdr_comp.split('項目別', 1)[1][:50]

    def _classify_cat_text(s: str, son14_hint: bool) -> Optional[Tuple[str, str, str]]:
        if '事務所費' in s:
            return ('経常経費', '事務所費', '事務所費')
        if '備品' in s or '消耗品' in s:
            return ('経常経費', '備品・消耗品費', '備品・消耗品費')
        if '光熱水費' in s or ('光熱' in s and '水費' in s):
            return ('経常経費', '光熱水費', '光熱水費')
        if '人件費' in s and '人件費を除く' not in s:
            return ('経常経費', '人件費', '人件費')
        if son14_hint:
            return None

        if '組織活動費' in s:
            return ('政治活動費', '組織活動費', _extract_parenthesized_subcat(s, '組織活動費'))
        if '選挙関係費' in s:
            return ('政治活動費', '選挙関係費', _extract_parenthesized_subcat(s, '選挙関係費'))
        if '機関紙誌' in s:
            return ('政治活動費', '機関紙誌の発行その他の事業費', '機関紙誌の発行事業費')
        if '宣伝事業費' in s:
            return ('政治活動費', '機関紙誌の発行その他の事業費', '宣伝事業費')
        if 'パーティー' in s or '開催事業費' in s:
            return ('政治活動費', '機関紙誌の発行その他の事業費', '政治資金パーティー開催事業費')
        if 'その他の事業費' in s:
            return ('政治活動費', '機関紙誌の発行その他の事業費', 'その他の事業費')
        if '調査研究費' in s:
            return ('政治活動費', '調査研究費', _extract_parenthesized_subcat(s, '調査研究費'))
        if '寄附' in s or '寄付' in s or '交付金' in s:
            return ('政治活動費', '寄附・交付金', extract_son15_sub_category(s))
        if 'その他の経費' in s:
            return ('政治活動費', 'その他の経費', _extract_parenthesized_subcat(s, 'その他の経費'))
        return None

    if cat_box_comp:
        res_box = _classify_cat_text(cat_box_comp, is_son14)
        if res_box:
            return res_box
    res = _classify_cat_text(cat_part, is_son14)
    if res:
        return res
    return _classify_cat_text(hdr_comp, is_son14)


def _strip_leading_row_number(purpose: str, has_row_number_col: bool) -> str:
    s = unicodedata.normalize('NFKC', purpose or '').strip()
    if not s:
        return ''
    if has_row_number_col:
        s = re.sub(r'^\d{1,2}\s+', '', s).strip()
    return _clean_field(s)


def parse_expense_detail_text_page(
    text: str,
    expense_group: str,
    category: str,
    sub_category: str,
    prev_purpose: str = '',
    max_amount: int = 50_000_000_000,
) -> Tuple[List[Dict[str, Any]], Optional[int], Optional[int], str]:
    """テキスト層のある (その14)/(その15) 支出明細ページをパースする。"""
    last_purpose = prev_purpose or sub_category
    has_row_num = '行番号' in _norm_compact(text[:400])

    items: List[Dict[str, Any]] = []
    explicit_other: Optional[int] = None
    explicit_total: Optional[int] = None

    for raw_line in (text or '').splitlines():
        line = unicodedata.normalize('NFKC', raw_line).strip()
        if not line:
            continue
        comp = _norm_compact(line)
        if 'その他' in comp and ('寄附' in comp or '交付' in comp or '支出' in comp):
            m_amt = re.search(r'(\d[\d,，]*)', comp.split('支出')[-1].split('寄附')[-1].split('交付')[-1])
            if not m_amt:
                m_amt = re.search(r'(\d[\d,，]+)', line)
            if m_amt:
                v = _parse_summary_amount(m_amt.group(1))
                if v is not None:
                    explicit_other = v
            continue
        if '小計' in comp:
            continue
        if '合計' in comp:
            m_amt = re.search(r'(\d[\d,，]+)', line)
            if m_amt:
                v = _parse_summary_amount(m_amt.group(1))
                if v is not None:
                    explicit_total = v
            continue

        m = re.search(
            r'^(?:(?:\d{1,2})\s+)?'
            r'(?:(?P<purpose>[^\d]+?)\s+)?'
            r'(?P<amount>\d[\d,，]{2,})\s+'
            r'(?P<date>(?:令和|R)?\s*\d{1,2}\s*[./\s年]\s*\d{1,2}\s*[./\s月]\s*\d{1,2}日?)\s+'
            r'(?P<rest>.+)$',
            line,
        )
        if not m:
            continue
        amt = _parse_amount(m.group('amount'), donor_type='法人その他の団体')
        if amt is None or amt <= 0 or amt > max_amount:
            continue
        raw_purpose = _strip_leading_row_number(m.group('purpose') or '', has_row_num)
        if not raw_purpose or _is_ditto(raw_purpose):
            purpose = last_purpose
        else:
            purpose = raw_purpose
            last_purpose = purpose

        rest_tokens = m.group('rest').strip().split()
        payee_name = _clean_field(rest_tokens[0]) if rest_tokens else ''
        payee_addr = _clean_field(' '.join(rest_tokens[1:])) if len(rest_tokens) > 1 else ''
        if _is_noise_payee(payee_name):
            continue
        items.append({
            'expense_group': expense_group,
            'category': category,
            'sub_category': sub_category,
            'amount': amt,
            'is_other_aggregate': False,
            'payee_name': payee_name,
            'payee_address': payee_addr,
            'payee_prefecture': pfdb.normalize_prefecture_from_address(payee_addr),
            'purpose': purpose,
            'transaction_date': _normalize_date_text(m.group('date')),
            'recipient_type': None,
        })

    return items, explicit_other, explicit_total, last_purpose


def parse_expense_detail_ocr_page(
    ocr_entry: Dict[str, Any],
    expense_group: str,
    category: str,
    sub_category: str,
    prev_purpose: str = '',
    max_amount: int = 50_000_000_000,
) -> Tuple[List[Dict[str, Any]], Optional[int], Optional[int], str]:
    """WinRT OCR ワード座標付き結果から「(その14)/(その15)」の支出明細行を抽出する。"""
    text = ocr_entry.get('text') or ''
    words = ocr_entry.get('words') or []
    img_w = float(ocr_entry.get('img_w') or 3510)
    img_h = float(ocr_entry.get('img_h') or 2482)

    if not words:
        return parse_expense_detail_text_page(
            text, expense_group, category, sub_category, prev_purpose=prev_purpose, max_amount=max_amount
        )

    last_purpose = prev_purpose or sub_category
    bounds, body_top = _calibrate_son15_columns(words, img_w, img_h)

    # 左端に「行番号」列がある様式の場合、行番号の X 領域を purpose から除外する
    row_num_end_x = 0.0
    for w in words:
        if 0.10 <= (w['y'] / img_h) <= 0.25 and (w['x'] / img_w) < 0.10:
            t_c = _norm_compact(w.get('t') or '')
            if '行番号' in t_c or t_c in ('行', '番号'):
                row_num_end_x = max(row_num_end_x, (w['x'] + w['w']) / img_w + 0.004)

    body_bottom = 0.85
    for line_wds in _group_words_into_lines([w for w in words if (w['y'] / img_h) >= body_top], img_h, y_tol=0.012):
        left_wds = [w for w in line_wds if (w['x'] / img_w) < bounds['amount_end']]
        line_comp = _norm_compact(''.join(w.get('t', '') for w in left_wds))
        if any(
            kw in line_comp
            for kw in ('この頁の小計', '頁の小計', 'その他の寄附', 'その他の交付', 'その他の支出', '合計', 'ロ計', '注1', '5万円以上', '支出はすべて個別')
        ):
            min_yr = min(w['y'] / img_h for w in line_wds)
            body_bottom = min(body_bottom, min_yr - 0.006)
            break

    explicit_other, explicit_total = _extract_footer_totals_from_words(words, img_w, img_h, body_bottom)
    # _extract_footer_totals_from_words は y>=0.70 固定の場合があるため、y>=body_bottom 全域からも補完する
    if explicit_other is None or explicit_total is None:
        for line_wds in _group_words_into_lines([w for w in words if (w['y'] / img_h) >= body_bottom], img_h, y_tol=0.014):
            left_comp = _norm_compact(''.join(w.get('t', '') for w in line_wds if (w['x'] / img_w) < 0.35))
            amt_str = ''.join(w.get('t', '') for w in line_wds if 0.22 <= (w['x'] / img_w) <= 0.52)
            if not amt_str:
                amt_str = ''.join(w.get('t', '') for w in line_wds if (w['x'] / img_w) >= 0.22)
            val = _parse_summary_amount(amt_str)
            if val is None:
                continue
            if explicit_other is None and 'その他' in left_comp and ('寄附' in left_comp or '交付' in left_comp or '支出' in left_comp):
                explicit_other = val
            elif explicit_total is None and '小計' not in left_comp and ('合計' in left_comp or left_comp in ('計', 'ロ計')):
                explicit_total = val

    body_words = [
        w for w in words
        if body_top <= ((w['y'] + w['h'] * 0.5) / img_h) <= body_bottom
    ]
    if not body_words:
        return [], explicit_other, explicit_total, last_purpose

    # ヘッダの「年月日」が OCR 落ちした場合でも、本文の日付トークン位置から amount_end を安全にクランプする
    date_xs = sorted(
        w['x'] / img_w for w in body_words
        if 0.35 <= (w['x'] / img_w) <= 0.55
        and re.match(r'^(?:R\d|令和|20\d{2}[/.年-])', _norm_compact(w.get('t') or ''))
    )
    if date_xs:
        min_date_x = date_xs[max(0, len(date_xs) // 10)]
        bounds['amount_end'] = min(
            bounds['amount_end'],
            max(bounds['purpose_end'] + 0.08, min_date_x - 0.008),
        )

    anchor_words = [
        w for w in body_words
        if _assign_son15_col(w['x'] / img_w, bounds) in ('amount', 'date')
        and re.search(r'\d', w.get('t') or '')
    ]
    anchor_words.sort(key=lambda w: w['y'])
    row_anchors: List[float] = []
    for wd in anchor_words:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        if not row_anchors or (cy - row_anchors[-1]) > 0.021:
            row_anchors.append(cy)

    if not row_anchors:
        return [], explicit_other, explicit_total, last_purpose

    bucket_words: Dict[int, List[Dict[str, Any]]] = {idx: [] for idx in range(len(row_anchors))}
    for wd in body_words:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        best_idx = min(range(len(row_anchors)), key=lambda i: abs(cy - row_anchors[i]))
        if abs(cy - row_anchors[best_idx]) <= 0.017:
            bucket_words[best_idx].append(wd)

    def _join_cell(cell_words: List[Dict[str, Any]]) -> str:
        if not cell_words:
            return ''
        cw = sorted(cell_words, key=lambda x: (x['y'], x['x']))
        sub_lines: List[Tuple[float, List[Dict[str, Any]]]] = []
        for w in cw:
            cy = (w['y'] + w['h'] * 0.5) / img_h
            if not sub_lines or abs(cy - sub_lines[-1][0]) > 0.009:
                sub_lines.append((cy, [w]))
            else:
                sub_lines[-1][1].append(w)
        parts = []
        for _, line_wds in sub_lines:
            line_wds.sort(key=lambda x: x['x'])
            parts.append(' '.join((x.get('t') or '').strip() for x in line_wds))
        return ' '.join(parts)

    items: List[Dict[str, Any]] = []
    for idx in range(len(row_anchors)):
        wds = bucket_words[idx]
        if not wds:
            continue
        cols: Dict[str, List[Dict[str, Any]]] = {
            'purpose': [], 'amount': [], 'date': [], 'name': [], 'address': [], 'note': []
        }
        for wd in wds:
            xr = wd['x'] / img_w
            col = _assign_son15_col(xr, bounds)
            if col == 'purpose' and row_num_end_x > 0 and xr < row_num_end_x:
                continue
            cols[col].append(wd)

        amt_raw = _join_cell(cols['amount'])
        date_raw = _join_cell(cols['date'])
        date_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', date_raw))
        amt_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', amt_raw))
        m_rdate = re.match(r'^([\d,，]+?)(R\d[\d/.-]*|令和\d.*)$', amt_comp)
        if m_rdate:
            amt_raw = m_rdate.group(1)
            date_raw = m_rdate.group(2) + ('' if date_comp.startswith('/') else '/') + date_comp
            date_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', date_raw))
            amt_comp = m_rdate.group(1)
        if date_comp.startswith('/') or re.match(r'^\d{1,2}/\d{1,2}$', date_comp):
            m_yr = re.match(r'^(.*?)(20\d{2})$', amt_comp)
            if m_yr and m_yr.group(1):
                amt_raw = m_yr.group(1)
                date_raw = m_yr.group(2) + ('/' if not date_comp.startswith('/') else '') + date_comp

        amt = _parse_amount(amt_raw, donor_type='法人その他の団体')
        if amt is None or amt <= 0 or amt > max_amount:
            continue

        payee_name = _clean_field(_join_cell(cols['name']))
        m_date_tail = re.match(
            r'^([令和R\d\s./-]+?\d)\s+([^\d\s./-]+)$',
            unicodedata.normalize('NFKC', date_raw).strip(),
        )
        if m_date_tail:
            date_raw = m_date_tail.group(1)
            payee_name = m_date_tail.group(2) + payee_name
        if _is_noise_payee(payee_name):
            continue

        payee_addr = _clean_field(_join_cell(cols['address']))
        raw_purpose = _strip_leading_row_number(_join_cell(cols['purpose']), row_num_end_x > 0)
        if not raw_purpose or _is_ditto(raw_purpose):
            purpose = last_purpose
        else:
            purpose = raw_purpose
            last_purpose = purpose

        tx_date = _normalize_date_text(date_raw)
        items.append({
            'expense_group': expense_group,
            'category': category,
            'sub_category': sub_category,
            'amount': amt,
            'is_other_aggregate': False,
            'payee_name': payee_name,
            'payee_address': payee_addr,
            'payee_prefecture': pfdb.normalize_prefecture_from_address(payee_addr),
            'purpose': purpose,
            'transaction_date': tx_date,
            'recipient_type': None,
        })

    return items, explicit_other, explicit_total, last_purpose


def reconcile_all_expenses(
    son13_summary: Optional[Dict[str, Any]],
    items_by_category: Dict[str, List[Dict[str, Any]]],
    explicit_others_by_cat: Dict[str, Optional[int]],
    explicit_totals_by_cat: Dict[str, Optional[int]],
    report_total_expense: Optional[int] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    (その13) 支出項目別サマリーと (その14)/(その15) 費目別明細を突合し、
    明細対象外（人件費・光熱水費等）および記載基準未満の「その他の支出」集約行を補完する。
    """
    sum_cats = (son13_summary or {}).get('categories') or {}
    grand_total = (son13_summary or {}).get('grand_total')
    if (grand_total is None or (grand_total == 0 and report_total_expense and report_total_expense > 0)) and report_total_expense is not None and report_total_expense > 0:
        grand_total = int(report_total_expense)

    all_categories = list(ALL_EXPENSE_CATEGORIES)
    for extra_cat in items_by_category.keys():
        if extra_cat not in all_categories:
            all_categories.append(extra_cat)

    final_items: List[Dict[str, Any]] = []
    exact_cats = 0
    nonzero_cats = 0

    for cat in all_categories:
        meta = sum_cats.get(cat) or {}
        exp_group = meta.get('expense_group') or (
            '経常経費' if cat in KEIJO_CATEGORIES else '政治活動費'
        )
        cat_total = meta.get('total')
        cat_itemized = meta.get('itemized')
        cat_items = list(items_by_category.get(cat, []))
        itemized_sum = sum(int(r.get('amount') or 0) for r in cat_items)
        exp_other = explicit_others_by_cat.get(cat)
        exp_total = explicit_totals_by_cat.get(cat)

        if cat_total is None and exp_total is not None:
            cat_total = exp_total
        elif (
            exp_total is not None
            and exp_other is not None
            and itemized_sum + exp_other == exp_total
            and cat_total != exp_total
        ):
            cat_total = exp_total

        if cat == '寄附・交付金':
            # 既存の寄附・交付金突合ロジックへ委譲して一貫性を保つ
            grant_sum_in = (
                {'grant_expense_total': cat_total, 'grant_expense_itemized_total': cat_itemized}
                if cat_total is not None
                else None
            )
            grant_summary, grant_final = reconcile_grant_expenses(
                grant_sum_in, cat_items, exp_other, exp_total
            )
            for gr in grant_final:
                gr['expense_group'] = '政治活動費'
                gr['category'] = '寄附・交付金'
            final_items.extend(grant_final)
            if (cat_total or 0) > 0 or grant_final:
                nonzero_cats += 1
                if grant_summary.get('grant_reconcile_status') in ('exact', 'zero'):
                    exact_cats += 1
            continue

        if cat in NO_ITEMIZATION_CATEGORIES:
            if cat_total is not None and cat_total > 0 and not cat_items:
                final_items.append({
                    'expense_group': exp_group,
                    'category': cat,
                    'sub_category': cat,
                    'purpose': f'{cat}（明細記載対象外）',
                    'payee_name': f'{cat}（明細記載対象外）',
                    'payee_address': '',
                    'payee_prefecture': '',
                    'recipient_type': 'その他集約',
                    'is_other_aggregate': True,
                    'amount': int(cat_total),
                    'transaction_date': '',
                })
                nonzero_cats += 1
                exact_cats += 1
            elif cat_items:
                final_items.extend(cat_items)
                nonzero_cats += 1
                if cat_total is None or itemized_sum == cat_total:
                    exact_cats += 1
            continue

        other_amt: Optional[int] = exp_other
        if other_amt is None and cat_total is not None and cat_total > itemized_sum:
            if cat_itemized is not None and itemized_sum == cat_itemized:
                other_amt = cat_total - cat_itemized
            elif exp_total is not None and exp_total == cat_total:
                other_amt = cat_total - itemized_sum
            elif not cat_items:
                other_amt = cat_total
            elif itemized_sum > 0:
                other_amt = cat_total - itemized_sum

        final_items.extend(cat_items)
        if other_amt is not None and other_amt > 0:
            final_items.append({
                'expense_group': exp_group,
                'category': cat,
                'sub_category': cat,
                'purpose': f'その他の{cat}',
                'payee_name': f'その他の{cat}（明細記載基準未満）',
                'payee_address': '',
                'payee_prefecture': '',
                'recipient_type': 'その他集約',
                'is_other_aggregate': True,
                'amount': int(other_amt),
                'transaction_date': '',
            })

        cat_final_sum = itemized_sum + (int(other_amt) if (other_amt and other_amt > 0) else 0)
        if (cat_total or 0) > 0 or cat_final_sum > 0:
            nonzero_cats += 1
            if cat_total is not None and cat_final_sum == cat_total:
                exact_cats += 1

    all_sum = sum(int(r.get('amount') or 0) for r in final_items)
    if (grand_total == 0) and not final_items:
        exp_status = 'zero'
    elif grand_total is not None:
        if all_sum == grand_total:
            exp_status = 'exact'
        elif exact_cats > 0 and all_sum > 0:
            exp_status = 'partial'
        else:
            exp_status = 'mismatch'
    else:
        exp_status = 'partial' if final_items else 'pending'

    grant_meta = sum_cats.get('寄附・交付金') or {}
    grant_sum_in = (
        {'grant_expense_total': grant_meta.get('total'), 'grant_expense_itemized_total': grant_meta.get('itemized')}
        if grant_meta.get('total') is not None
        else None
    )
    grant_summary, _ = reconcile_grant_expenses(
        grant_sum_in,
        items_by_category.get('寄附・交付金', []),
        explicit_others_by_cat.get('寄附・交付金'),
        explicit_totals_by_cat.get('寄附・交付金'),
    )

    expense_summary = {
        'expense_reconcile_status': exp_status,
        'grand_total': grand_total,
        'extracted_total': all_sum,
        'nonzero_categories': nonzero_cats,
        'exact_categories': exact_cats,
        **grant_summary,
    }
    return expense_summary, final_items


def _load_report_ocr_cache(cache_dir: str, rid: int) -> Dict[str, Any]:
    path = os.path.join(cache_dir, f'{rid}.json')
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_report_ocr_cache(cache_dir: str, rid: int, data: Dict[str, Any]) -> None:
    os.makedirs(cache_dir, exist_ok=True)
    atomic_write_json(os.path.join(cache_dir, f'{rid}.json'), data)


def _is_post_detail_section(text: str) -> bool:
    comp = _norm_compact(text)
    if 'その14' in comp or 'その15' in comp or '経常経費' in comp or '政治活動費の内訳' in comp:
        return False
    return is_post_son15_section(text)


def _run_parallel_render_and_ocr(
    manifest: List[Dict[str, Any]],
    work_dir: str,
    tag: str,
    highres: bool = False,
    workers: int = 1,
) -> List[Tuple[int, int, Dict[str, Any]]]:
    """
    PDF ページ画像レンダリングと WinRT OCR をワーカー別の一時ディレクトリで最大 `workers` 並列実行する。
    """
    if not manifest:
        return []
    n_workers = min(max(1, int(workers)), len(manifest))
    if len(manifest) <= 2:
        n_workers = 1

    def _run_slice(w_idx: int, items: List[Dict[str, Any]]) -> List[Tuple[int, int, Dict[str, Any]]]:
        sub_work = os.path.join(work_dir, f'{tag}_w{w_idx}')
        sub_imgs = os.path.join(sub_work, 'imgs')
        os.makedirs(sub_imgs, exist_ok=True)
        local_manifest = []
        for m in items:
            item = dict(m)
            item['png'] = os.path.join(sub_imgs, os.path.basename(m['png']))
            local_manifest.append(item)
        try:
            if highres:
                _render_pages_winrt_highres(local_manifest, sub_work)
            else:
                _render_pages_winrt(local_manifest, sub_work)
            ocr_out = os.path.join(sub_work, 'ocr.json')
            ocr_res = run_winrt_ocr_batch(sub_imgs, ocr_out, sub_work)
            out: List[Tuple[int, int, Dict[str, Any]]] = []
            for m in local_manifest:
                entry = ocr_res.get(os.path.basename(m['png']))
                if entry:
                    out.append((int(m['rid']), int(m['p_idx']), entry))
            return out
        finally:
            shutil.rmtree(sub_work, ignore_errors=True)

    if n_workers == 1:
        return _run_slice(0, manifest)

    slices = [manifest[i::n_workers] for i in range(n_workers)]
    results: List[Tuple[int, int, Dict[str, Any]]] = []
    with ThreadPoolExecutor(max_workers=n_workers) as executor:
        futures = [executor.submit(_run_slice, idx, sl) for idx, sl in enumerate(slices) if sl]
        for fut in futures:
            results.extend(fut.result())
    return results


def extract_all_expenses_from_reports(
    conn,
    fiscal_year: str = 'R7',
    scope: str = 'soumu',
    org_filter: Optional[str] = None,
    limit: Optional[int] = None,
    cache_path: str = DEFAULT_ALL_EXPENSES_OCR_CACHE_DIR,
    force_reparse: bool = False,
    batch_size: int = 30,
    workers: int = 1,
) -> Dict[str, Any]:
    """
    SQLite DB 内の指定年度レポート PDF から (その13) と (その14)/(その15) 全支出明細を抽出し、
    レポート単位キャッシュ＆バッチ逐次コミットで DB (`reports` / `expense_details`) へ反映する。
    """
    where_clauses = ['r.fiscal_year = ?']
    params: List[Any] = [fiscal_year]

    if scope == 'soumu':
        where_clauses.append("o.pref_code = '00'")
    elif scope == 'soumu_priority':
        where_clauses.append("o.pref_code = '00'")
        where_clauses.append("(r.parse_status = 'parsed' OR r.grant_reconcile_status IS NOT NULL)")
    elif scope == 'pref_politician':
        where_clauses.append("o.pref_code != '00'")
        where_clauses.append(
            "(r.parse_status = 'parsed' "
            "OR EXISTS (SELECT 1 FROM organization_politician_links l WHERE l.org_id = o.org_id))"
        )
    elif scope == 'pref_priority':
        where_clauses.append("o.pref_code != '00'")
        where_clauses.append(
            "(r.parse_status = 'parsed' "
            "OR EXISTS (SELECT 1 FROM organization_politician_links l WHERE l.org_id = o.org_id) "
            "OR EXISTS (SELECT 1 FROM organization_party_links pl WHERE pl.org_id = o.org_id))"
        )
    elif scope == 'pref':
        where_clauses.append("o.pref_code != '00'")

    if org_filter:
        where_clauses.append('o.org_name LIKE ?')
        params.append(f'%{org_filter}%')
    if not force_reparse and not org_filter:
        where_clauses.append("(r.expense_reconcile_status IS NULL OR r.expense_reconcile_status = 'pending')")

    sql = f"""
        SELECT r.report_id, r.org_id, o.org_name, o.pref_code, o.org_category, r.local_pdf_path, r.total_expense
        FROM reports r
        JOIN organizations o ON r.org_id = o.org_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY
            CASE
                WHEN r.parse_status = 'parsed' THEN 0
                WHEN EXISTS (SELECT 1 FROM organization_politician_links l WHERE l.org_id = o.org_id) THEN 1
                WHEN r.grant_reconcile_status IS NOT NULL THEN 2
                ELSE 3
            END,
            r.report_id
    """
    if limit is not None and limit > 0:
        sql += f' LIMIT {int(limit)}'

    targets = [dict(row) for row in conn.execute(sql, params).fetchall()]
    total_targets = len(targets)
    cache_dir = cache_path[:-5] if cache_path.endswith('.json') else cache_path
    org_lookup = pfdb.build_org_name_lookup(conn)

    stats: Dict[str, Any] = {
        'processed': 0,
        'zero': 0,
        'exact': 0,
        'partial': 0,
        'mismatch': 0,
        'pending': 0,
        'total_rows_inserted': 0,
    }
    if not targets:
        return stats

    work_dir = tempfile.mkdtemp(prefix='giin_all_exp_')
    son13_img_dir = os.path.join(work_dir, 'son13_imgs')
    detail_img_dir = os.path.join(work_dir, 'detail_imgs')
    os.makedirs(son13_img_dir, exist_ok=True)
    os.makedirs(detail_img_dir, exist_ok=True)

    b_size = max(1, int(batch_size))
    num_batches = (total_targets + b_size - 1) // b_size
    t_start = time.time()

    try:
        for b_idx in range(num_batches):
            batch_targets = targets[b_idx * b_size:(b_idx + 1) * b_size]
            pdf_meta: Dict[int, Dict[str, Any]] = {}
            rep_caches: Dict[int, Dict[str, Any]] = {}
            dirty_rids = set()
            son13_ocr_manifest: List[Dict[str, Any]] = []

            for old_f in os.listdir(son13_img_dir):
                try:
                    os.remove(os.path.join(son13_img_dir, old_f))
                except OSError:
                    pass

            # Stage A: テキスト判定 & (その13) 高解像度 (3510px) OCR
            for t in batch_targets:
                rid = int(t['report_id'])
                pdf_path = _resolve_report_pdf(t['local_pdf_path'])
                if not pdf_path:
                    continue
                try:
                    reader = PdfReader(pdf_path)
                    num_pages = len(reader.pages)
                except Exception:
                    continue

                page_texts: Dict[int, str] = {}
                good_text_pages = 0
                for p_idx in range(min(num_pages, 10)):
                    try:
                        txt = reader.pages[p_idx].extract_text() or ''
                    except Exception:
                        txt = ''
                    page_texts[p_idx] = txt
                    if not is_low_quality_embedded_text(txt):
                        good_text_pages += 1
                is_text_pdf = good_text_pages >= 2

                pdf_meta[rid] = {
                    'report': t,
                    'pdf_path': pdf_path,
                    'num_pages': num_pages,
                    'is_text_pdf': is_text_pdf,
                    'page_texts': page_texts,
                    'summary': None,
                }

                if is_text_pdf:
                    for p_idx in range(num_pages):
                        if p_idx not in page_texts:
                            try:
                                page_texts[p_idx] = reader.pages[p_idx].extract_text() or ''
                            except Exception:
                                page_texts[p_idx] = ''
                        s = parse_son13_all_summary(page_texts[p_idx])
                        if s is not None:
                            pdf_meta[rid]['summary'] = s
                            break
                else:
                    rid_cache = _load_report_ocr_cache(cache_dir, rid)
                    rep_caches[rid] = rid_cache
                    for p_idx in range(2, min(num_pages, 8)):
                        entry = rid_cache.get(str(p_idx))
                        if entry and int(entry.get('img_w') or 0) >= 3000:
                            s = parse_son13_all_summary(
                                entry.get('text', ''),
                                words=entry.get('words'),
                                img_w=entry.get('img_w'),
                                img_h=entry.get('img_h'),
                            )
                            if s is not None:
                                pdf_meta[rid]['summary'] = s
                                break
                        else:
                            png_path = os.path.join(son13_img_dir, f'r{rid}_p{p_idx:03d}.png')
                            son13_ocr_manifest.append({'rid': rid, 'p_idx': p_idx, 'pdf': pdf_path, 'page_index': p_idx, 'png': png_path})

            if son13_ocr_manifest:
                for rid, p_idx, entry in _run_parallel_render_and_ocr(
                    son13_ocr_manifest, work_dir, f'son13_b{b_idx}', highres=True, workers=workers
                ):
                    rep_caches.setdefault(rid, {})[str(p_idx)] = entry
                    dirty_rids.add(rid)
                    if pdf_meta[rid]['summary'] is None:
                        s = parse_son13_all_summary(
                            entry.get('text', ''),
                            words=entry.get('words'),
                            img_w=entry.get('img_w'),
                            img_h=entry.get('img_h'),
                        )
                        if s is not None:
                            pdf_meta[rid]['summary'] = s

            # Stage B: プログレッシブウィンドウ OCR（(その16) 以降到達で以後のページを打ち切る）
            def _effective_grand_total(s_obj: Optional[Dict[str, Any]], rep_exp: Any) -> Optional[int]:
                g = s_obj.get('grand_total') if s_obj else None
                if (g is None or g == 0) and rep_exp is not None and int(rep_exp or 0) > 0:
                    return int(rep_exp)
                return g

            active_rids = []
            max_pages_in_batch = 0
            for rid, meta in pdf_meta.items():
                eff_grand = _effective_grand_total(meta['summary'], meta['report'].get('total_expense'))
                if eff_grand == 0:
                    continue
                if meta['is_text_pdf']:
                    continue
                active_rids.append(rid)
                max_pages_in_batch = max(max_pages_in_batch, meta['num_pages'])

            stopped_rids = set()
            window_size = 10
            for w_start in range(4, max_pages_in_batch, window_size):
                wave_manifest: List[Dict[str, Any]] = []
                for rid in active_rids:
                    if rid in stopped_rids:
                        continue
                    rid_cache = rep_caches.setdefault(rid, {})
                    num_pages = pdf_meta[rid]['num_pages']
                    for p_idx in range(w_start, min(num_pages, w_start + window_size)):
                        p_key = str(p_idx)
                        if p_key in rid_cache:
                            if _is_post_detail_section(rid_cache[p_key].get('text', '')):
                                stopped_rids.add(rid)
                                break
                            continue
                        png_path = os.path.join(detail_img_dir, f'r{rid}_p{p_idx:03d}.png')
                        wave_manifest.append({'rid': rid, 'p_idx': p_idx, 'pdf': pdf_meta[rid]['pdf_path'], 'page_index': p_idx, 'png': png_path})

                if wave_manifest:
                    for rid, p_idx, entry in _run_parallel_render_and_ocr(
                        wave_manifest, work_dir, f'det_b{b_idx}_w{w_start}', highres=False, workers=workers
                    ):
                        rep_caches.setdefault(rid, {})[str(p_idx)] = entry
                        dirty_rids.add(rid)
                        if _is_post_detail_section(entry.get('text', '')):
                            stopped_rids.add(rid)

            for rid in dirty_rids:
                _save_report_ocr_cache(cache_dir, rid, rep_caches[rid])

            # Stage C: パース・突合・DB逐次登録
            for rid, meta in pdf_meta.items():
                summary = meta['summary']
                rep_total_exp = int(meta['report'].get('total_expense') or 0)
                max_row_amt = max(100_000, rep_total_exp * 2) if rep_total_exp > 0 else 50_000_000_000

                items_by_cat: Dict[str, List[Dict[str, Any]]] = {}
                explicit_others: Dict[str, Optional[int]] = {}
                explicit_totals: Dict[str, Optional[int]] = {}
                prev_purpose_by_cat: Dict[Tuple[str, str, str], str] = {}

                eff_grand = _effective_grand_total(summary, meta['report'].get('total_expense'))
                if eff_grand is None or eff_grand > 0:
                    num_pages = meta['num_pages']
                    if meta['is_text_pdf']:
                        for p_idx in range(num_pages):
                            txt = meta['page_texts'].get(p_idx, '')
                            if p_idx >= 4 and _is_post_detail_section(txt):
                                break
                            det = detect_expense_detail_page(txt)
                            if det:
                                eg, cat, sub_cat = det
                                prev_p = prev_purpose_by_cat.get(det, '')
                                rows, oth, tot, last_p = parse_expense_detail_text_page(
                                    txt, eg, cat, sub_cat, prev_purpose=prev_p, max_amount=max_row_amt
                                )
                                prev_purpose_by_cat[det] = last_p
                                items_by_cat.setdefault(cat, []).extend(rows)
                                if oth is not None:
                                    explicit_others[cat] = (explicit_others.get(cat) or 0) + oth
                                if tot is not None:
                                    explicit_totals[cat] = tot
                    else:
                        rid_cache = rep_caches.get(rid, {})
                        for p_idx in range(0, num_pages):
                            entry = rid_cache.get(str(p_idx))
                            if not entry:
                                continue
                            if summary is None:
                                s = parse_son13_all_summary(
                                    entry.get('text', ''),
                                    words=entry.get('words'),
                                    img_w=entry.get('img_w'),
                                    img_h=entry.get('img_h'),
                                )
                                if s is not None:
                                    summary = s
                                    meta['summary'] = s
                            if p_idx >= 4:
                                if _is_post_detail_section(entry.get('text', '')):
                                    break
                                det = detect_expense_detail_page(
                                    entry.get('text', ''),
                                    words=entry.get('words'),
                                    img_w=entry.get('img_w'),
                                    img_h=entry.get('img_h'),
                                )
                                if det:
                                    eg, cat, sub_cat = det
                                    prev_p = prev_purpose_by_cat.get(det, '')
                                    rows, oth, tot, last_p = parse_expense_detail_ocr_page(
                                        entry, eg, cat, sub_cat, prev_purpose=prev_p, max_amount=max_row_amt
                                    )
                                    prev_purpose_by_cat[det] = last_p
                                    items_by_cat.setdefault(cat, []).extend(rows)
                                    if oth is not None:
                                        explicit_others[cat] = (explicit_others.get(cat) or 0) + oth
                                    if tot is not None:
                                        explicit_totals[cat] = tot

                expense_summary, final_items = reconcile_all_expenses(
                    summary,
                    items_by_cat,
                    explicit_others,
                    explicit_totals,
                    report_total_expense=rep_total_exp if rep_total_exp > 0 else None,
                )
                inserted = pfdb.upsert_all_expenses(
                    conn, rid, expense_summary, final_items, org_name_lookup=org_lookup
                )
                st = expense_summary['expense_reconcile_status']
                stats['processed'] += 1
                stats[st] = stats.get(st, 0) + 1
                stats['total_rows_inserted'] += inserted

            print(
                f'[バッチ {b_idx + 1}/{num_batches}] processed={stats["processed"]}/{total_targets} '
                f'exact={stats["exact"]} partial={stats["partial"]} zero={stats["zero"]} '
                f'pending={stats["pending"]} rows={stats["total_rows_inserted"]} ({time.time() - t_start:.1f}s)',
                flush=True,
            )

        return stats
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='(その13)/(その14)/(その15) 全支出明細 抽出・突合パイプライン')
    parser.add_argument('--fiscal-year', default='R7', help='対象年度 (例: R7)')
    parser.add_argument(
        '--scope',
        choices=['soumu', 'soumu_priority', 'pref_politician', 'pref_priority', 'pref', 'all'],
        default='soumu',
        help='対象範囲 (soumu=総務省全件, soumu_priority=総務省主要団体, pref_politician=都道府県議員紐づけ団体, pref_priority=都道府県主要団体, pref=都道府県全件, all=全国)',
    )
    parser.add_argument('--org', default=None, help='団体名部分一致フィルタ')
    parser.add_argument('--limit', type=int, default=None, help='最大処理件数')
    parser.add_argument('--batch-size', type=int, default=30, help='バッチあたりの件数（逐次DBコミット単位）')
    parser.add_argument('--workers', type=int, default=1, help='並列 OCR ワーカー数 (例: 4)')
    parser.add_argument('--cache', default=DEFAULT_ALL_EXPENSES_OCR_CACHE_DIR, help='OCR キャッシュディレクトリ')
    parser.add_argument('--force', action='store_true', help='既解析レコードも再解析する')
    parser.add_argument('--skip-db-export', action='store_true', help='公開用 DB へのエクスポートをスキップ')
    args = parser.parse_args()

    t0 = time.time()
    conn = pfdb.init_db(pfdb.DEFAULT_PRIVATE_DB_PATH, is_private=True)
    try:
        stats = extract_all_expenses_from_reports(
            conn,
            fiscal_year=args.fiscal_year,
            scope=args.scope,
            org_filter=args.org,
            limit=args.limit,
            cache_path=args.cache,
            force_reparse=args.force,
            batch_size=args.batch_size,
            workers=args.workers,
        )
    finally:
        conn.close()

    print(f'[完了] {json.dumps(stats, ensure_ascii=False)} ({time.time() - t0:.1f}s)')
    if not args.skip_db_export:
        exp = pfdb.export_public_db(pfdb.DEFAULT_PRIVATE_DB_PATH, pfdb.DEFAULT_PUBLIC_DB_PATH)
        print(f'[公開DBエクスポート] {json.dumps(exp, ensure_ascii=False)}')


if __name__ == '__main__':
    main()
