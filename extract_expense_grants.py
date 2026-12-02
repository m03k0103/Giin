# -*- coding: utf-8 -*-
"""
extract_expense_grants.py - 政治資金収支報告書 PDF「(その13) 支出項目別金額の内訳」および
「(その15) 寄附・交付金の内訳」抽出 & 二層 DB 突合・反映パイプライン

- 全政治団体（国会議員関係以外の政治団体を含む）の PDF を対象に、
  1) (その13)「2 政治活動費 -> (5) 寄附・交付金」の合計額・括弧内明細小計を抽出
  2) 寄附・交付金 > 0 の場合のみ (その15)「項目別区分: 寄附・交付金（寄附金/交付金）」ページを走査し、
     個別の寄附・交付金明細および「その他の寄附・交付金」集約額を抽出
  3) (その13) 合計額と (その15) 明細合計（＋その他集約額）を突合（reconcile）し、
     `grant_reconcile_status` ('zero' / 'exact' / 'itemized_exact' / 'mismatch' / 'pending') を付与
  4) 非公開 DB (`data/private/political_funds_private.db`) へ反映後、詳細住所を物理除外して
     公開 DB (`data/political_funds_public.db`) へエクスポートする。
"""

import argparse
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
from extract_seijishikin_donors import (
    _clean_field,
    _compact_jp_spaces,
    _parse_amount,
    _render_pages_winrt,
    is_garbled_scanner_text,
)
from extract_seijishikin_finance import PS_RENDER_PAGE_SCRIPT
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
DEFAULT_GRANTS_OCR_CACHE = os.path.join(DEFAULT_REPORTS_DIR, 'r7_grants_ocr_cache.json')

# (その15) の「寄附・交付金」以外の区分キーワード（誤分類防止用）
NON_GRANT_CATEGORY_KEYWORDS = (
    '組織活動費',
    '選挙関係費',
    '機関紙誌',
    '宣伝事業費',
    '政治資金パーティー',
    'その他の事業費',
    '調査研究費',
    'その他の経費',
)

POST_SON15_SECTION_RE = re.compile(
    r'(?:\(|（|〈|<)?その\s*(?:1[6-9]|20)\s*(?:\)|）|〉|>)?'
    r'|資産等の総括表'
    r'|政治資金監査報告書'
    r'|宣誓書'
    r'|添付書類\s*\(別添'
)

FOOTER_KEYWORD_RE = re.compile(
    r'(?:この頁の小計|その他の寄附|その他の交付金|合計|小計)'
)


def _norm_compact(text: str) -> str:
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def _parse_summary_amount(token: str) -> Optional[int]:
    """(その13) や合計欄の金額（0 を含む）を安全にパースする。"""
    s = unicodedata.normalize('NFKC', token or '')
    if re.search(r'\d', s) and re.fullmatch(r'[¥￥\\＼,，.\sー−‐―\-|｜│┃_lI\d()（）]+', s):
        s = re.sub(r'[¥￥\\＼,，.\sー−‐―\-|｜│┃_()（）]', '', s)
    else:
        s = re.sub(r'[¥￥\\＼,，\s()（）]', '', s)
    if re.fullmatch(r'[lI]\d{3,8}', s):
        s = '1' + s[1:]
    m = re.search(r'(\d{1,11})', s)
    if not m:
        return None
    val = int(m.group(1))
    if val < 0 or val > 50_000_000_000:
        return None
    return val


def _group_words_into_lines(
    words: List[Dict[str, Any]], img_h: float, y_tol: float = 0.014
) -> List[List[Dict[str, Any]]]:
    """WinRT OCR ワードを Y 中心座標で物理行単位にグルーピングする。"""
    if not words:
        return []
    sorted_w = sorted(words, key=lambda w: ((w['y'] + w['h'] * 0.5) / img_h, w['x']))
    lines: List[Tuple[float, List[Dict[str, Any]]]] = []
    for wd in sorted_w:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        if not lines or abs(cy - lines[-1][0]) > y_tol:
            lines.append((cy, [wd]))
        else:
            lines[-1][1].append(wd)
            # running average center Y
            cur_list = lines[-1][1]
            lines[-1] = (sum((x['y'] + x['h'] * 0.5) / img_h for x in cur_list) / len(cur_list), cur_list)
    return [sorted(grp, key=lambda w: w['x']) for _, grp in lines]


def parse_son13_grant_summary(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> Optional[Dict[str, Optional[int]]]:
    """
    「(その13) 3 支出項目別金額の内訳」から「(5) 寄附・交付金」の金額および
    備考欄の括弧内明細小計 `(xxx)` を抽出する。
    """
    comp = _norm_compact(text)
    if not (
        'その13' in comp
        or '支出項目別金額の内訳' in comp
        or ('支出の総括表' in comp and '資産等の総括表' not in comp)
    ):
        return None

    # 1) WinRT OCR ワード座標がある場合、物理行単位で「(5) 寄附・交付金」行を抽出
    if words and img_w and img_h:
        lines = _group_words_into_lines(words, float(img_h), y_tol=0.015)
        for line_wds in lines:
            label_wds = [w for w in line_wds if (w['x'] / float(img_w)) < 0.48]
            label_comp = _norm_compact(''.join(w.get('t', '') for w in label_wds))
            if ('寄附' in label_comp and '交付' in label_comp) or (
                re.search(r'(?:\(|（)?5(?:\)|）)?', label_comp) and ('寄附' in label_comp or '交付' in label_comp)
            ):
                right_wds = sorted(
                    [w for w in line_wds if (w['x'] / float(img_w)) >= 0.44],
                    key=lambda w: w['x'],
                )
                # 取り消し線訂正等で上下2段の数値が重なる場合、Y サブ行ごとに分離して最上段（訂正後）を優先する
                sublines = _group_words_into_lines(right_wds, float(img_h), y_tol=0.008)
                for sub_wds in sublines:
                    right_text = ''.join(w.get('t', '') for w in sub_wds)
                    paren_m = re.search(r'[（(]\s*([\d,，]+)\s*[）)]', right_text)
                    itemized_val = _parse_summary_amount(paren_m.group(1)) if paren_m else None
                    main_part = right_text[:paren_m.start()] if paren_m else right_text
                    main_val = _parse_summary_amount(main_part)
                    if main_val is not None:
                        return {
                            'grant_expense_total': main_val,
                            'grant_expense_itemized_total': itemized_val,
                        }

    # 2) テキストフォールバック (pypdf テキスト層 / OCR text)
    for raw_line in (text or '').splitlines():
        line_nfkc = unicodedata.normalize('NFKC', raw_line)
        line_comp = re.sub(r'\s+', '', line_nfkc)
        if ('寄附' in line_comp and '交付' in line_comp) or (
            re.search(r'(?:\(|（)?5(?:\)|）)?', line_comp) and ('寄附' in line_comp or '交付' in line_comp)
        ):
            # ラベル部分以降のテキストから金額を抽出
            tail = re.sub(r'^.*?(?:交付金|寄附・交付金|寄附金)', '', line_comp)
            paren_m = re.search(r'[（(]\s*([\d,，]+)\s*[）)]', tail)
            itemized_val = _parse_summary_amount(paren_m.group(1)) if paren_m else None
            main_part = tail[:paren_m.start()] if paren_m else tail
            main_val = _parse_summary_amount(main_part)
            if main_val is not None:
                return {
                    'grant_expense_total': main_val,
                    'grant_expense_itemized_total': itemized_val,
                }
    return None


def _extract_son15_header_text(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> str:
    if words and img_w and img_h:
        top_wds = [w for w in words if (w['y'] / float(img_h)) <= 0.24]
        top_wds.sort(key=lambda w: (w['y'], w['x']))
        return ' '.join(w.get('t', '') for w in top_wds)
    lines = (text or '').splitlines()[:12]
    return '\n'.join(lines)


def extract_son15_sub_category(header_text: str) -> str:
    comp = _norm_compact(header_text)
    if '寄附金' in comp:
        return '寄附金'
    if '交付金' in comp and '寄附・交付金' not in comp:
        return '交付金'
    if '交付金' in comp and '(交付金)' in comp.replace('（', '(').replace('）', ')'):
        return '交付金'
    return '寄附・交付金'


def is_son15_grant_page(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> bool:
    """
    (その15) ページのうち、「項目別区分」が「寄附・交付金」「寄附金」「交付金」であるページのみ True を返す。
    組織活動費・選挙関係費・機関紙誌・調査研究費・その他の経費の (その15) は厳密に除外する。
    """
    comp_full = _norm_compact(text)
    if not (
        'その15' in comp_full
        or '政治活動費の内訳' in comp_full
        or ('項目別区分' in comp_full and '支出の目的' in comp_full)
    ):
        return False

    hdr = _extract_son15_header_text(text, words=words, img_w=img_w, img_h=img_h)
    hdr_comp = _norm_compact(hdr)

    # 「項目別区分」以降の右/下側テキストに絞って判定
    cat_part = hdr_comp
    if '項目別区分' in hdr_comp:
        cat_part = hdr_comp.split('項目別区分', 1)[1][:40]
    elif '項目別' in hdr_comp:
        cat_part = hdr_comp.split('項目別', 1)[1][:40]

    for non_kw in NON_GRANT_CATEGORY_KEYWORDS:
        if non_kw in cat_part:
            return False

    if '寄附' in cat_part or '寄付' in cat_part or '交付金' in cat_part:
        return True

    # ヘッダ全体フォールバック（項目別区分ラベルが欠落した場合）
    for non_kw in NON_GRANT_CATEGORY_KEYWORDS:
        if non_kw in hdr_comp:
            return False
    return ('寄附' in hdr_comp or '寄付' in hdr_comp or '交付金' in hdr_comp)


def is_post_son15_section(text: str) -> bool:
    comp = _norm_compact(text)
    if 'その15' in comp or '政治活動費の内訳' in comp:
        return False
    return bool(POST_SON15_SECTION_RE.search(comp))


def has_son13_with_other_amounts(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
) -> bool:
    """(その13) ページに他項目の金額が記載されており、(5) 寄附・交付金の単独 '0' のみ OCR 落ちした可能性が高いか判定する。"""
    comp = _norm_compact(text)
    if not ('その13' in comp or '支出項目別金額の内訳' in comp or ('支出の総括表' in comp and '資産等の総括表' not in comp)):
        return False
    if not ('寄附' in comp or '交付' in comp):
        return False
    if words and img_w and img_h:
        amt_hits = sum(1 for w in words if (w['x'] / float(img_w)) >= 0.44 and re.search(r'\d', w.get('t', '')))
        return amt_hits >= 5
    return bool(re.search(r'小計\s*\d[\d,，]+', comp) or re.search(r'合計\s*\d[\d,，]+', comp))


def _render_pages_winrt_highres(manifest: List[Dict[str, Any]], work_dir: str):
    """(その13) 桁マス目・取り消し線訂正向けの高解像度 (3510px) WinRT レンダリング。"""
    if not manifest:
        return
    import subprocess
    os.makedirs(work_dir, exist_ok=True)
    mpath = os.path.join(work_dir, '_render_manifest_hr.json')
    pspath = os.path.join(work_dir, '_render_pages_hr.ps1')
    with open(mpath, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False)
    with open(pspath, 'w', encoding='utf-8') as f:
        f.write(PS_RENDER_PAGE_SCRIPT)
    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', pspath, '-ManifestJson', mpath],
        check=True,
    )


def _normalize_date_text(date_str: str) -> str:
    s = unicodedata.normalize('NFKC', date_str or '').strip()
    s = re.sub(r'[令和R]', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    m_west = re.match(r'^(20\d{2})\s*[./\s年-]\s*(\d{1,2})\s*[./\s月-]\s*(\d{1,2})日?$', s)
    if m_west:
        r_yr = int(m_west.group(1)) - 2018
        if r_yr >= 1:
            return f"R{r_yr}.{int(m_west.group(2))}.{int(m_west.group(3))}"
        return f"{int(m_west.group(1))}.{int(m_west.group(2))}.{int(m_west.group(3))}"
    m = re.match(r'^(\d{1,2})\s*[./\s年-]\s*(\d{1,2})\s*[./\s月-]\s*(\d{1,2})日?$', s)
    if m:
        return f"R{int(m.group(1))}.{int(m.group(2))}.{int(m.group(3))}"
    return _clean_field(date_str)


def _is_ditto(text: str) -> bool:
    comp = _norm_compact(text)
    return comp in ('〃', '"', '”', '同上', '同', '々')


def _is_noise_payee(name: str) -> bool:
    comp = _norm_compact(name)
    if not comp or len(comp) <= 1:
        return True
    if re.fullmatch(r'[\d\-ー―./\\,，¥￥]+', comp):
        return True
    for kw in (
        'この頁の小計', 'その他の寄附', 'その他の交付金', 'その他の支出', '合計', '小計',
        '支出を受けた者の氏名', '支出を受けた者の住所', '支出の目的', '項目別区分', '備考',
        '円以上の支出', 'すべて個別', '一括して記載', '注1', '注2',
    ):
        if kw in comp:
            return True
    return False


def _calibrate_son15_columns(
    words: List[Dict[str, Any]], img_w: float, img_h: float
) -> Tuple[Dict[str, float], float]:
    """(その15) の表ヘッダから列境界 (0.0-1.0) とボディ開始 Y を総務省・47都道府県双方に対応して動的キャリブレーションする。"""
    defaults = {
        'purpose_end': 0.21,
        'amount_end': 0.455,
        'date_end': 0.526,
        'name_end': 0.700,
        'addr_end': 0.892,
    }
    body_top = 0.22
    top_words = [w for w in words if 0.10 <= (w['y'] / img_h) <= 0.25]
    if not top_words:
        return defaults, body_top

    # ヘッダ行（「支出の目的」「金額」「年月日」「氏名」「住所」「備考」が集中する Y 行）を特定
    best_line: List[Dict[str, Any]] = []
    best_score = 0
    for line_wds in _group_words_into_lines(top_words, img_h, y_tol=0.015):
        comp = _norm_compact(''.join(w.get('t', '') for w in line_wds))
        score = sum(1 for k in ('目的', '金額', '年', '月', '日', '氏名', '住所', '備考') if k in comp)
        if score > best_score:
            best_score = score
            best_line = line_wds

    if best_score < 2:
        return defaults, body_top

    header_ys = [(w['y'] + w['h']) / img_h for w in best_line]
    body_top = max(0.15, min(0.26, max(header_ys) + 0.008))

    bounds = dict(defaults)
    amt_x = None
    year_x = None
    day_end_x = None
    name_start_x = None
    addr_start_x = None
    note_start_x = None

    for w in best_line:
        t = _norm_compact(w.get('t') or '')
        xr = w['x'] / img_w
        xr_end = (w['x'] + w['w']) / img_w
        if t in ('金', '金額') and 0.18 <= xr <= 0.40 and amt_x is None:
            amt_x = xr
        elif '年' in t and 0.26 <= xr <= 0.52 and year_x is None:
            year_x = xr
        elif '日' in t and 0.32 <= xr <= 0.55:
            day_end_x = xr_end

    # 「支出を受けた者の氏名」開始位置（day_end_x の右にある最初の '支' または '氏'）
    date_anchor = day_end_x or (year_x + 0.04 if year_x else 0.45)
    for w in best_line:
        t = _norm_compact(w.get('t') or '')
        xr = w['x'] / img_w
        if xr >= date_anchor + 0.01 and t in ('支', '氏名', '氏') and name_start_x is None:
            name_start_x = xr
            break

    # 「支出を受けた者の住所」開始位置（name_start_x + 0.12 以降の '支' または '住'）
    name_anchor = name_start_x if name_start_x is not None else 0.45
    for w in best_line:
        t = _norm_compact(w.get('t') or '')
        xr = w['x'] / img_w
        if xr >= name_anchor + 0.12 and t in ('支', '住所', '住') and addr_start_x is None:
            addr_start_x = xr
            break

    # 「備考」開始位置
    addr_anchor = addr_start_x if addr_start_x is not None else 0.70
    for w in best_line:
        t = _norm_compact(w.get('t') or '')
        xr = w['x'] / img_w
        if xr >= addr_anchor + 0.12 and ('備' in t or '考' in t):
            note_start_x = xr
            break

    if amt_x is not None:
        bounds['purpose_end'] = max(0.15, min(0.25, amt_x - 0.015))
    if year_x is not None:
        bounds['amount_end'] = max(bounds['purpose_end'] + 0.08, min(0.49, year_x - 0.014))
    if name_start_x is not None:
        bounds['date_end'] = max(bounds['amount_end'] + 0.05, min(0.56, name_start_x - 0.015))
    elif day_end_x is not None:
        bounds['date_end'] = max(bounds['amount_end'] + 0.05, min(0.56, day_end_x + 0.012))
    if addr_start_x is not None:
        bounds['name_end'] = max(bounds['date_end'] + 0.12, min(0.75, addr_start_x - 0.016))
    if note_start_x is not None:
        bounds['addr_end'] = max(bounds['name_end'] + 0.12, min(0.93, note_start_x - 0.008))

    return bounds, body_top


def _assign_son15_col(xr: float, bounds: Dict[str, float]) -> str:
    if xr < bounds['purpose_end']:
        return 'purpose'
    if xr < bounds['amount_end']:
        return 'amount'
    if xr < bounds['date_end']:
        return 'date'
    if xr < bounds['name_end']:
        return 'name'
    if xr < bounds['addr_end']:
        return 'address'
    return 'note'


def _extract_footer_totals_from_words(
    words: List[Dict[str, Any]], img_w: float, img_h: float, body_bottom: float
) -> Tuple[Optional[int], Optional[int]]:
    """下端領域（小計・その他の寄附/交付金・合計）からその他集約額と合計額を抽出する。"""
    footer_wds = [w for w in words if (w['y'] / img_h) >= max(0.70, body_bottom - 0.02)]
    if not footer_wds:
        return None, None
    explicit_other: Optional[int] = None
    explicit_total: Optional[int] = None
    for line_wds in _group_words_into_lines(footer_wds, img_h, y_tol=0.014):
        left_comp = _norm_compact(''.join(w.get('t', '') for w in line_wds if (w['x'] / img_w) < 0.35))
        amt_str = ''.join(w.get('t', '') for w in line_wds if 0.20 <= (w['x'] / img_w) <= 0.50)
        if not amt_str:
            amt_str = ''.join(w.get('t', '') for w in line_wds if (w['x'] / img_w) >= 0.20)
        val = _parse_summary_amount(amt_str)
        if val is None:
            continue
        if 'その他' in left_comp and ('寄附' in left_comp or '交付' in left_comp or '支出' in left_comp):
            explicit_other = val
        elif '小計' not in left_comp and ('合計' in left_comp or left_comp == '計'):
            explicit_total = val
    return explicit_other, explicit_total


def parse_son15_grant_text_page(
    text: str,
    prev_purpose: str = '',
    default_sub_category: str = '寄附・交付金',
) -> Tuple[List[Dict[str, Any]], Optional[int], Optional[int], str, str]:
    """テキスト層のある (その15) 寄附・交付金ページをパースする。"""
    hdr = _extract_son15_header_text(text)
    sub_cat = extract_son15_sub_category(hdr) if ('寄附' in hdr or '交付' in hdr) else default_sub_category
    last_purpose = prev_purpose or sub_cat

    items: List[Dict[str, Any]] = []
    explicit_other: Optional[int] = None
    explicit_total: Optional[int] = None

    for raw_line in (text or '').splitlines():
        line = unicodedata.normalize('NFKC', raw_line).strip()
        if not line:
            continue
        comp = _norm_compact(line)
        if 'その他' in comp and ('寄附' in comp or '交付' in comp):
            m_amt = re.search(r'(\d[\d,，]*)', comp.split('寄附')[-1].split('交付')[-1])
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

        # 明細行: (目的)? 金額 日付 氏名 住所
        m = re.search(
            r'^(?:(?P<purpose>[^\d]+?)\s+)?'
            r'(?P<amount>\d[\d,，]{2,})\s+'
            r'(?P<date>(?:令和|R)?\s*\d{1,2}\s*[./\s年]\s*\d{1,2}\s*[./\s月]\s*\d{1,2}日?)\s+'
            r'(?P<rest>.+)$',
            line,
        )
        if not m:
            continue
        amt = _parse_amount(m.group('amount'), donor_type='政治団体')
        if amt is None:
            continue
        raw_purpose = _clean_field(m.group('purpose') or '')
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
            'amount': amt,
            'is_other_aggregate': False,
            'payee_name': payee_name,
            'payee_address': payee_addr,
            'payee_prefecture': pfdb.normalize_prefecture_from_address(payee_addr),
            'sub_category': sub_cat,
            'purpose': purpose,
            'transaction_date': _normalize_date_text(m.group('date')),
            'recipient_type': None,
        })

    return items, explicit_other, explicit_total, last_purpose, sub_cat


def parse_son15_grant_ocr_page(
    ocr_entry: Dict[str, Any],
    prev_purpose: str = '',
    default_sub_category: str = '寄附・交付金',
) -> Tuple[List[Dict[str, Any]], Optional[int], Optional[int], str, str]:
    """WinRT OCR ワード座標付き結果から「(その15) 寄附・交付金」行データを抽出する。"""
    text = ocr_entry.get('text') or ''
    words = ocr_entry.get('words') or []
    img_w = float(ocr_entry.get('img_w') or 3510)
    img_h = float(ocr_entry.get('img_h') or 2482)

    if not words:
        return parse_son15_grant_text_page(text, prev_purpose=prev_purpose, default_sub_category=default_sub_category)

    hdr_text = _extract_son15_header_text(text, words=words, img_w=img_w, img_h=img_h)
    sub_cat = extract_son15_sub_category(hdr_text) if ('寄附' in hdr_text or '交付' in hdr_text) else default_sub_category
    last_purpose = prev_purpose or sub_cat

    bounds, body_top = _calibrate_son15_columns(words, img_w, img_h)

    body_bottom = 0.805
    for line_wds in _group_words_into_lines([w for w in words if (w['y'] / img_h) >= 0.68], img_h, y_tol=0.012):
        line_comp = _norm_compact(''.join(w.get('t', '') for w in line_wds))
        if any(
            kw in line_comp
            for kw in ('この頁の小計', '小計', 'その他の寄附', 'その他の交付', 'その他の支出', '合計', '注1', '5万円以上', '支出はすべて個別')
        ):
            min_yr = min(w['y'] / img_h for w in line_wds)
            body_bottom = min(body_bottom, min_yr - 0.006)

    explicit_other, explicit_total = _extract_footer_totals_from_words(words, img_w, img_h, body_bottom)

    body_words = [
        w for w in words
        if body_top <= ((w['y'] + w['h'] * 0.5) / img_h) <= body_bottom
    ]
    if not body_words:
        return [], explicit_other, explicit_total, last_purpose, sub_cat

    # 金額列・日付列の数字から行アンカー Y を特定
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
        return [], explicit_other, explicit_total, last_purpose, sub_cat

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
            cols[_assign_son15_col(wd['x'] / img_w, bounds)].append(wd)

        amt_raw = _join_cell(cols['amount'])
        date_raw = _join_cell(cols['date'])
        # 都道府県様式で西暦「2025/02/25」の年部分が金額列末に隣接混入した場合を分離
        date_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', date_raw))
        amt_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', amt_raw))
        if date_comp.startswith('/') or re.match(r'^\d{1,2}/\d{1,2}$', date_comp):
            m_yr = re.match(r'^(.*?)(20\d{2})$', amt_comp)
            if m_yr and m_yr.group(1):
                amt_raw = m_yr.group(1)
                date_raw = m_yr.group(2) + ('/' if not date_comp.startswith('/') else '') + date_comp

        amt = _parse_amount(amt_raw, donor_type='政治団体')
        if amt is None:
            continue
        payee_name = _clean_field(_join_cell(cols['name']))
        # 日付列末に支払先名の先頭1文字がはみ出した場合を復元
        m_date_tail = re.match(r'^([令和R\d\s./-]+?\d)\s+([^\d\s./-]+)$', unicodedata.normalize('NFKC', date_raw).strip())
        if m_date_tail:
            date_raw = m_date_tail.group(1)
            payee_name = m_date_tail.group(2) + payee_name
        if _is_noise_payee(payee_name):
            continue
        payee_addr = _clean_field(_join_cell(cols['address']))
        raw_purpose = _clean_field(_join_cell(cols['purpose']))
        if not raw_purpose or _is_ditto(raw_purpose):
            purpose = last_purpose
        else:
            purpose = raw_purpose
            last_purpose = purpose

        tx_date = _normalize_date_text(date_raw)
        items.append({
            'amount': amt,
            'is_other_aggregate': False,
            'payee_name': payee_name,
            'payee_address': payee_addr,
            'payee_prefecture': pfdb.normalize_prefecture_from_address(payee_addr),
            'sub_category': sub_cat,
            'purpose': purpose,
            'transaction_date': tx_date,
            'recipient_type': None,
        })

    return items, explicit_other, explicit_total, last_purpose, sub_cat


def reconcile_grant_expenses(
    summary: Optional[Dict[str, Optional[int]]],
    itemized_rows: List[Dict[str, Any]],
    explicit_other_amt: Optional[int],
    explicit_grand_total: Optional[int],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    (その13) の寄附・交付金総額・括弧内明細小計と、(その15) の個別明細＋その他集約額を突合し、
    DB 保存用の `grant_summary` と `final_items`（必要に応じ `is_other_aggregate=True` 行を付与）を返す。
    """
    summary_total = summary.get('grant_expense_total') if summary else None
    summary_itemized = summary.get('grant_expense_itemized_total') if summary else None
    itemized_sum = sum(int(r.get('amount') or 0) for r in itemized_rows)
    final_items = list(itemized_rows)

    if summary_total == 0 and not itemized_rows and not explicit_other_amt:
        return (
            {
                'grant_expense_total': 0,
                'grant_expense_itemized_total': 0,
                'grant_expense_other_total': 0,
                'grant_reconcile_status': 'zero',
            },
            [],
        )

    other_amt: Optional[int] = explicit_other_amt
    if other_amt is None and summary_total is not None:
        if summary_itemized is not None and itemized_sum == summary_itemized and summary_total >= summary_itemized:
            other_amt = summary_total - summary_itemized
        elif explicit_grand_total is not None and explicit_grand_total == summary_total and summary_total >= itemized_sum:
            other_amt = summary_total - itemized_sum
        elif summary_itemized is None and not itemized_rows and summary_total > 0:
            # 明細基準未満のみ（(その15) 省略または全額その他）のケース
            other_amt = None

    if other_amt is not None and other_amt > 0:
        final_items.append({
            'amount': int(other_amt),
            'is_other_aggregate': True,
            'payee_name': 'その他の寄附・交付金（明細記載基準未満）',
            'payee_address': '',
            'payee_prefecture': None,
            'sub_category': '寄附・交付金',
            'purpose': 'その他の寄附・交付金',
            'transaction_date': '',
            'recipient_type': 'その他集約',
        })

    final_sum = sum(int(r.get('amount') or 0) for r in final_items)

    if summary_total is not None:
        if final_sum == summary_total:
            status = 'exact'
        elif summary_itemized is not None and itemized_sum == summary_itemized:
            status = 'itemized_exact'
        else:
            status = 'mismatch'
    else:
        if explicit_grand_total is not None and final_sum == explicit_grand_total:
            status = 'exact'
            summary_total = explicit_grand_total
        else:
            status = 'pending'

    grant_summary = {
        'grant_expense_total': summary_total,
        'grant_expense_itemized_total': summary_itemized if summary_itemized is not None else itemized_sum,
        'grant_expense_other_total': other_amt if other_amt is not None else (
            (summary_total - itemized_sum) if (status == 'exact' and summary_total is not None) else None
        ),
        'grant_reconcile_status': status,
    }
    return grant_summary, final_items


def _load_ocr_cache(cache_path: str) -> Dict[str, Any]:
    if os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _resolve_report_pdf(local_pdf_path: Optional[str]) -> Optional[str]:
    if not local_pdf_path:
        return None
    abs_path = os.path.abspath(local_pdf_path)
    if is_valid_existing_pdf(abs_path):
        return abs_path
    return None


def extract_grants_from_reports(
    conn,
    fiscal_year: str = 'R7',
    scope: str = 'soumu',
    org_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
    limit: Optional[int] = None,
    cache_path: str = DEFAULT_GRANTS_OCR_CACHE,
    force_reparse: bool = False,
) -> Dict[str, Any]:
    """
    SQLite DB 内の指定年度レポート PDF から (その13) と (その15) 寄附・交付金を抽出し、
    突合結果を DB (`reports` / `expense_details`) へ反映する。
    """
    where_clauses = ['r.fiscal_year = ?']
    params: List[Any] = [fiscal_year]

    if scope == 'soumu':
        where_clauses.append("o.pref_code = '00'")
    elif scope == 'pref':
        where_clauses.append("o.pref_code != '00'")

    if org_filter:
        where_clauses.append('o.org_name LIKE ?')
        params.append(f'%{org_filter}%')
    if category_filter:
        where_clauses.append('o.org_category = ?')
        params.append(category_filter)
    if not force_reparse and not org_filter:
        where_clauses.append("(r.grant_reconcile_status IS NULL OR r.grant_reconcile_status = 'pending')")

    sql = f"""
        SELECT r.report_id, r.org_id, o.org_name, o.pref_code, o.org_category, r.local_pdf_path
        FROM reports r
        JOIN organizations o ON r.org_id = o.org_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY r.report_id
    """
    if limit is not None and limit > 0:
        sql += f' LIMIT {int(limit)}'

    targets = [dict(row) for row in conn.execute(sql, params).fetchall()]
    cache = _load_ocr_cache(cache_path)
    org_lookup = pfdb.build_org_name_lookup(conn)

    # 1) Text-layer pass & OCR queue collection (Stage A: (その13) pages 2..7)
    pdf_meta: Dict[int, Dict[str, Any]] = {}
    son13_ocr_manifest: List[Dict[str, Any]] = []

    work_dir = tempfile.mkdtemp(prefix='giin_grants_')
    son13_img_dir = os.path.join(work_dir, 'son13_imgs')
    son15_img_dir = os.path.join(work_dir, 'son15_imgs')
    os.makedirs(son13_img_dir, exist_ok=True)
    os.makedirs(son15_img_dir, exist_ok=True)

    try:
        for t in targets:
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
            is_text_pdf = False
            sample_indices = list(range(min(num_pages, 8)))
            for p_idx in sample_indices:
                try:
                    txt = reader.pages[p_idx].extract_text() or ''
                except Exception:
                    txt = ''
                page_texts[p_idx] = txt
                if len(txt.strip()) >= 40 and not is_garbled_scanner_text(txt):
                    is_text_pdf = True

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
                    s = parse_son13_grant_summary(page_texts[p_idx])
                    if s is not None:
                        pdf_meta[rid]['summary'] = s
                        break
            else:
                # Scan likely (その13) pages (index 2..7) — 桁マス目・取り消し線対策のため 3510px 高解像度
                rid_cache = cache.setdefault(str(rid), {})
                for p_idx in range(2, min(num_pages, 8)):
                    p_key = str(p_idx)
                    entry = rid_cache.get(p_key)
                    if entry and int(entry.get('img_w') or 0) >= 3000:
                        s = parse_son13_grant_summary(
                            entry.get('text', ''),
                            words=entry.get('words'),
                            img_w=entry.get('img_w'),
                            img_h=entry.get('img_h'),
                        )
                        if s is not None:
                            pdf_meta[rid]['summary'] = s
                            break
                    elif entry and not has_son13_with_other_amounts(
                        entry.get('text', ''),
                        words=entry.get('words'),
                        img_w=entry.get('img_w'),
                        img_h=entry.get('img_h'),
                    ):
                        # 2400px で既に (その13) かつ数値が読めている場合はそのまま判定
                        s = parse_son13_grant_summary(
                            entry.get('text', ''),
                            words=entry.get('words'),
                            img_w=entry.get('img_w'),
                            img_h=entry.get('img_h'),
                        )
                        if s is not None:
                            pdf_meta[rid]['summary'] = s
                            break
                        if 'その13' not in _norm_compact(entry.get('text', '')) and '支出項目別' not in _norm_compact(entry.get('text', '')):
                            continue
                        png_path = os.path.join(son13_img_dir, f'r{rid}_p{p_idx:03d}.png')
                        son13_ocr_manifest.append({'rid': rid, 'p_idx': p_idx, 'pdf': pdf_path, 'page_index': p_idx, 'png': png_path})
                    else:
                        png_path = os.path.join(son13_img_dir, f'r{rid}_p{p_idx:03d}.png')
                        son13_ocr_manifest.append({'rid': rid, 'p_idx': p_idx, 'pdf': pdf_path, 'page_index': p_idx, 'png': png_path})

        if son13_ocr_manifest:
            print(f'[Stage A] (その13) スキャンページ高解像度 (3510px) OCR 実行: {len(son13_ocr_manifest)} ページ', flush=True)
            _render_pages_winrt_highres(son13_ocr_manifest, work_dir)
            ocr_out = os.path.join(work_dir, 'son13_ocr.json')
            ocr_res = run_winrt_ocr_batch(son13_img_dir, ocr_out, work_dir)
            for m in son13_ocr_manifest:
                rid = m['rid']
                p_idx = m['p_idx']
                bname = os.path.basename(m['png'])
                entry = ocr_res.get(bname)
                if entry:
                    cache.setdefault(str(rid), {})[str(p_idx)] = entry
                    if pdf_meta[rid]['summary'] is None:
                        s = parse_son13_grant_summary(
                            entry.get('text', ''),
                            words=entry.get('words'),
                            img_w=entry.get('img_w'),
                            img_h=entry.get('img_h'),
                        )
                        if s is not None:
                            pdf_meta[rid]['summary'] = s
            atomic_write_json(cache_path, cache)

        # 2) Stage B: Scan remaining pages for (その15) ONLY when grant_expense_total > 0 or summary unknown
        son15_ocr_manifest: List[Dict[str, Any]] = []
        for rid, meta in pdf_meta.items():
            summary = meta['summary']
            if summary is not None and summary.get('grant_expense_total') == 0:
                continue
            if meta['is_text_pdf']:
                continue
            num_pages = meta['num_pages']
            rid_cache = cache.setdefault(str(rid), {})
            for p_idx in range(4, num_pages):
                p_key = str(p_idx)
                if p_key in rid_cache:
                    if is_post_son15_section(rid_cache[p_key].get('text', '')):
                        break
                    continue
                png_path = os.path.join(son15_img_dir, f'r{rid}_p{p_idx:03d}.png')
                son15_ocr_manifest.append({'rid': rid, 'p_idx': p_idx, 'pdf': meta['pdf_path'], 'page_index': p_idx, 'png': png_path})

        if son15_ocr_manifest:
            print(f'[Stage B] (その15) 寄附・交付金候補ページ OCR 実行: {len(son15_ocr_manifest)} ページ', flush=True)
            chunk_size = 400
            for start in range(0, len(son15_ocr_manifest), chunk_size):
                chunk = son15_ocr_manifest[start:start + chunk_size]
                for old_f in os.listdir(son15_img_dir):
                    try:
                        os.remove(os.path.join(son15_img_dir, old_f))
                    except OSError:
                        pass
                _render_pages_winrt(chunk, work_dir)
                ocr_out = os.path.join(work_dir, f'son15_ocr_{start}.json')
                ocr_res = run_winrt_ocr_batch(son15_img_dir, ocr_out, work_dir)
                for m in chunk:
                    bname = os.path.basename(m['png'])
                    entry = ocr_res.get(bname)
                    if entry:
                        cache.setdefault(str(m['rid']), {})[str(m['p_idx'])] = entry
                atomic_write_json(cache_path, cache)
                print(f'  OCR 進捗: {min(start + chunk_size, len(son15_ocr_manifest))}/{len(son15_ocr_manifest)}', flush=True)

        # 3) Parse & Reconcile & Upsert to DB
        stats: Dict[str, Any] = {
            'processed': 0,
            'zero': 0,
            'exact': 0,
            'itemized_exact': 0,
            'mismatch': 0,
            'pending': 0,
            'total_rows_inserted': 0,
        }

        for rid, meta in pdf_meta.items():
            summary = meta['summary']
            itemized_rows: List[Dict[str, Any]] = []
            explicit_other: Optional[int] = None
            explicit_total: Optional[int] = None
            prev_purpose = ''
            sub_cat = '寄附・交付金'

            if summary is None or (summary.get('grant_expense_total') or 0) > 0:
                num_pages = meta['num_pages']
                if meta['is_text_pdf']:
                    for p_idx in range(num_pages):
                        txt = meta['page_texts'].get(p_idx, '')
                        if is_son15_grant_page(txt):
                            rows, oth, tot, prev_purpose, sub_cat = parse_son15_grant_text_page(
                                txt, prev_purpose=prev_purpose, default_sub_category=sub_cat
                            )
                            itemized_rows.extend(rows)
                            if oth is not None:
                                explicit_other = oth
                            if tot is not None:
                                explicit_total = tot
                else:
                    rid_cache = cache.get(str(rid), {})
                    saw_son13_with_other_amounts = False
                    for p_idx in range(0, num_pages):
                        entry = rid_cache.get(str(p_idx))
                        if not entry:
                            continue
                        if summary is None:
                            s = parse_son13_grant_summary(
                                entry.get('text', ''),
                                words=entry.get('words'),
                                img_w=entry.get('img_w'),
                                img_h=entry.get('img_h'),
                            )
                            if s is not None:
                                summary = s
                                meta['summary'] = s
                            elif has_son13_with_other_amounts(
                                entry.get('text', ''),
                                words=entry.get('words'),
                                img_w=entry.get('img_w'),
                                img_h=entry.get('img_h'),
                            ):
                                saw_son13_with_other_amounts = True
                        if p_idx >= 4 and is_son15_grant_page(
                            entry.get('text', ''),
                            words=entry.get('words'),
                            img_w=entry.get('img_w'),
                            img_h=entry.get('img_h'),
                        ):
                            rows, oth, tot, prev_purpose, sub_cat = parse_son15_grant_ocr_page(
                                entry, prev_purpose=prev_purpose, default_sub_category=sub_cat
                            )
                            itemized_rows.extend(rows)
                            if oth is not None:
                                explicit_other = oth
                            if tot is not None:
                                explicit_total = tot
                    if summary is None and saw_son13_with_other_amounts and not itemized_rows and explicit_other is None:
                        summary = {'grant_expense_total': 0, 'grant_expense_itemized_total': 0}

            grant_summary, final_items = reconcile_grant_expenses(
                summary, itemized_rows, explicit_other, explicit_total
            )
            inserted = pfdb.upsert_grant_expenses(
                conn, rid, grant_summary, final_items, org_name_lookup=org_lookup
            )
            st = grant_summary['grant_reconcile_status']
            stats['processed'] += 1
            stats[st] = stats.get(st, 0) + 1
            stats['total_rows_inserted'] += inserted

        return stats
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='(その13)/(その15) 寄附・交付金 抽出・突合パイプライン')
    parser.add_argument('--fiscal-year', default='R7', help='対象年度 (例: R7)')
    parser.add_argument('--scope', choices=['soumu', 'pref', 'all'], default='soumu', help='対象範囲')
    parser.add_argument('--org', default=None, help='団体名部分一致フィルタ')
    parser.add_argument('--category', default=None, help='団体区分フィルタ')
    parser.add_argument('--limit', type=int, default=None, help='最大処理件数')
    parser.add_argument('--cache', default=DEFAULT_GRANTS_OCR_CACHE, help='OCR キャッシュ JSON パス')
    parser.add_argument('--force', action='store_true', help='既解析レコードも再解析する')
    parser.add_argument('--skip-db-export', action='store_true', help='公開用 DB へのエクスポートをスキップ')
    args = parser.parse_args()

    t0 = time.time()
    conn = pfdb.init_db(pfdb.DEFAULT_PRIVATE_DB_PATH, is_private=True)
    try:
        stats = extract_grants_from_reports(
            conn,
            fiscal_year=args.fiscal_year,
            scope=args.scope,
            org_filter=args.org,
            category_filter=args.category,
            limit=args.limit,
            cache_path=args.cache,
            force_reparse=args.force,
        )
    finally:
        conn.close()

    print(f'[完了] {json.dumps(stats, ensure_ascii=False)} ({time.time() - t0:.1f}s)')
    if not args.skip_db_export:
        exp = pfdb.export_public_db(pfdb.DEFAULT_PRIVATE_DB_PATH, pfdb.DEFAULT_PUBLIC_DB_PATH)
        print(f'[公開DBエクスポート] {json.dumps(exp, ensure_ascii=False)}')


if __name__ == '__main__':
    main()
