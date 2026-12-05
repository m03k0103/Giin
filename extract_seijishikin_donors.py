# -*- coding: utf-8 -*-
"""
extract_seijishikin_donors.py - 政治資金収支報告書 PDF「(その7) 寄附の内訳」抽出 & 二層DB反映

seijishikin_member_map.json で国会議員 ID と紐づけられた総務省 R6 PDF（441 団体）を対象に、
テキスト層 (pypdf) または WinRT OCR ワード座標解析を用いて「(その7) 寄附の内訳」ページから
寄附者区分・氏名・金額・年月日・住所・職業を抽出する。

詳細住所を含む生データは非公開用 DB (`data/private/political_funds_private.db`) に保存し、
公開用 DB (`data/political_funds_public.db`) および Web 配信用 JS (`seijishikin_donors.js`) へは
詳細住所を物理除外して都道府県・職業カテゴリのみを出力する。
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader

from download_seijishikin import is_valid_existing_pdf
from donor_name_normalizer import (
    canonicalize_donor,
    infer_donor_type_from_name,
    is_truncated_org_name,
    normalize_org_or_corp_name,
)
from extract_seijishikin_finance import PS_RENDER_PAGE_SCRIPT
from map_seijishikin_members import DEFAULT_OUT_JSON, DEFAULT_REPORTS_DIR, run_winrt_ocr_batch
from member_name_db import atomic_write_json
import political_funds_db as pfdb

# Windows環境におけるコンソール文字化け（CP932 / UTF-8）対策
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
DEFAULT_DONORS_OCR_CACHE = os.path.join(DEFAULT_REPORTS_DIR, 'donors_ocr_cache.json')

# 「(その7) 寄附の内訳」以降のセクション開始を検知して不要ページ OCR をスキップするためのパターン
POST_SON7_SECTION_RE = re.compile(
    r'(?:\(|（|〈|<)?その\s*(?:[89]|1[0-9]|20)\s*(?:\)|）|〉|>)?'
    r'|支出項目別金額の内訳'
    r'|経常経費.{0,12}内訳'
    r'|政治活動費の内訳'
    r'|資産等の総括表'
    r'|政治資金監査報告書'
    r'|添付書類\s*\(別添'
)

SON7_HEADER_RE = re.compile(
    r'(?:(?:\(|（|〈)?その\s*7(?:\)|）|〉)?|7\s*寄附の内訳|寄附の内訳)'
)

SUMMARY_STOP_RE = re.compile(r'(?:この頁の小計|その他の寄附|合計|小計)')


def detect_donor_type(text: str, fallback: str = '個人') -> str:
    """ページ上部テキストから寄附者の区分（個人 / 法人その他の団体 / 政治団体）を判定する。"""
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))
    if re.search(r'(?:3|③)[.．、]?\s*政治団体', comp) or ('政治団体' in comp and '寄附者の区分' in comp and '1.個人' not in comp):
        return '政治団体'
    if re.search(r'(?:2|②)[.．、]?\s*法人その他の団体', comp) or ('法人その他の団体' in comp and '1.個人' not in comp):
        return '法人その他の団体'
    if re.search(r'(?:1|l|I|①)[.．、]?\s*個人', comp):
        return '個人'
    return fallback


def is_garbled_scanner_text(text: str) -> bool:
    """
    スキャナ埋め込み OCR テキスト層が表罫線を 'I'/'l'/'＇' 等のノイズとして誤認識し、
    金額・氏名の桁区切りが破壊されているかを判定する。
    """
    if not text:
        return False
    norm = unicodedata.normalize('NFKC', text)
    grid_hits = len(re.findall(r'(?:^|\s)[Iil｜|](?:\s+[Iil｜|]){2,}', norm))
    quote_hits = len(re.findall(r"['＇’`]{2,}|(?:^|\s)['＇’](?:\s+['＇’]){2,}", text))
    digit_grid_hits = len(re.findall(r'\d\s*[Iil]\s*\d', norm))
    return grid_hits >= 2 or quote_hits >= 2 or digit_grid_hits >= 3


def is_son7_page_text(text: str) -> bool:
    """ページテキストが「(その7) 寄附の内訳」かどうかを判定する。"""
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))
    if '寄附の内訳' in comp:
        return True
    if re.search(r'\(その7\)', comp) and ('寄附者' in comp or '年月日' in comp or 'この頁の小計' in comp):
        return True
    return False


def is_post_son7_page_text(text: str) -> bool:
    """(その8) 以降のページに到達したかを判定する（これ以降の探索スキップ用）。"""
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))
    if is_son7_page_text(comp):
        return False
    return bool(POST_SON7_SECTION_RE.search(comp))


def _parse_amount(token: str, donor_type: str = '個人') -> Optional[int]:
    s = unicodedata.normalize('NFKC', token or '')
    # 金額桁マス目の破線・縦線誤認識（'ー', '-', '|', '｜' 等）を数字混在セルに限り除去する
    if re.search(r'\d', s) and re.fullmatch(r'[¥￥\\＼,，.\sー−‐―\-|｜│┃_lI\d]+', s):
        s = re.sub(r'[¥￥\\＼,，.\sー−‐―\-|｜│┃_]', '', s)
    else:
        s = re.sub(r'[¥￥\\＼,，\s]', '', s)
    # 先頭の 'l' / 'I' が '1' と誤認識された場合の補正（例: l00000 -> 100000）
    if re.fullmatch(r'[lI]\d{3,8}', s):
        s = '1' + s[1:]
    m = re.search(r'(\d{3,10})', s)
    if not m:
        return None
    val = int(m.group(1))
    # 個人寄附の法定年間上限を大幅に超える値（罫線 '1' 連結等の OCR 異常値）を除外
    max_cap = 10_000_000 if donor_type == '個人' else 5_000_000_000
    if val <= 0 or val > max_cap:
        return None
    return val


def _compact_jp_spaces(text: str) -> str:
    """和文文字間の不要な OCR 分かち空白を除去しつつ、英数字単語間の空白は保持する。"""
    s = unicodedata.normalize('NFKC', text or '').strip()
    s = re.sub(
        r'(?<=[ぁ-んァ-ヶ一-龠々ー（）()「」『』・、。])\s+(?=[ぁ-んァ-ヶ一-龠々ー（）()「」『』・、。])',
        '',
        s,
    )
    # 英数字と和文の間の不要スペースも詰める（例: '株 )' や '東京 1-2-3' の住所）
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def _clean_field(text: str) -> str:
    s = _compact_jp_spaces(text)
    s = re.sub(r'^[\\＼/／・|│┃]+|[\\＼/／|│┃]+$', '', s).strip()
    # 表枠の縦罫線が 'I' / 'l' として末尾・先頭に連結したノイズを除去
    s = re.sub(r'(?:\s+[Il|])+$', '', s).strip()
    return s


TRUNCATED_OCC_MAP = {
    '社役員': '会社役員',
    '社顧問': '会社顧問',
    '体役員': '団体役員',
    '体職員': '団体職員',
    '営業': '自営業',
    'ート・アルバイト': 'パート・アルバイト',
    'ト・アルバイト': 'パート・アルバイト',
    'の他': 'その他',
    '職': '無職',
    '務員': '公務員',
    '社員': '会社員',
}


def normalize_donor_name_ocr(name: str, donor_type: str = '法人その他の団体') -> str:
    """囲み文字 (株)/(有) の OCR 誤認識（膕/靨/囿）やカタカナ崩れ・政党名誤字・末尾ノイズ記号を正規化する。"""
    return normalize_org_or_corp_name(name, donor_type=donor_type)


def normalize_son7_date(date_str: str) -> str:
    """(その7) 日付セルの OCR ノイズ（末尾都道府県文字・先頭000・只誤認識）を除去し R7.5.2 形式へ正規化する。"""
    s = unicodedata.normalize('NFKC', date_str or '').strip()
    s = re.sub(r'\s+', '', s)
    if not s:
        return ''
    s = re.sub(r'^[只HＨ]', 'R', s)
    # 先頭の金額ゼロはみ出し（例: 000R7/12 -> R7/12）を除去
    s = re.sub(r'^0{2,}(?=R?\d{1,2}[./])', '', s)
    # 年月日パターンを抽出（末尾の都道府県名1文字や '福14岡' 等の混入を除去）
    m = re.search(r'(R\d{1,2}|20\d{2})[./年-](\d{1,2})(?:[./月-](\d{1,2}))?', s)
    if m:
        yr, mo, dy = m.group(1), int(m.group(2)), m.group(3)
        if yr.startswith('20'):
            ry = int(yr) - 2018
            yr = f'R{ry}' if ry >= 1 else yr
        if dy is not None:
            return f'{yr}.{mo}.{int(dy)}'
        return f'{yr}.{mo}'
    m2 = re.search(r'(\d{1,2})[./月-](\d{1,2})', s)
    if m2:
        return f'{int(m2.group(1))}.{int(m2.group(2))}'
    return ''


def normalize_truncated_occupation(occ: str) -> str:
    """職業列境界で先頭1文字が切れた OCR 結果を正規職業名へ復元する。"""
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', occ or ''))
    return TRUNCATED_OCC_MAP.get(s, (occ or '').strip())


def needs_highres_rescan(items: List[Dict[str, Any]]) -> bool:
    """
    2400px OCR 抽出結果に「左端欠損疑いの短い団体名」または「都道府県不明の過半数集中」が
    ある場合に True を返し、3510px 高解像度再 OCR 対象としてマークする。
    """
    if not items:
        return False
    for it in items:
        if is_truncated_org_name(it.get('payer_name') or ''):
            return True
    if len(items) >= 4:
        unk = sum(
            1 for it in items
            if pfdb.normalize_prefecture_from_address(it.get('payer_address') or '') == '不明'
        )
        if unk / len(items) > 0.5:
            return True
    return False


def _render_pages_winrt_highres(manifest: List[Dict[str, Any]], work_dir: str):
    """欠損疑いページ向けの 3510px 高解像度 WinRT レンダリング。"""
    if not manifest:
        return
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


def _is_noise_donor_name(name: str, has_date: bool = True) -> bool:
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', name or ''))
    if not comp or len(comp) <= 1:
        return True
    if re.fullmatch(r'[\d:\-ー―./\\,，¥￥()（）]+', comp):
        return True
    if not has_date and re.fullmatch(r'.{0,3}計', comp):
        return True
    for kw in ('この頁の小計', 'その他の寄附', '合計', '小計', '寄附者の氏名', '団体にあっては', '行番号', '主たる事務所'):
        if kw in comp:
            return True
    return False


def parse_son7_text_page(text: str, current_donor_type: str = '個人') -> Tuple[List[Dict[str, Any]], str]:
    """テキスト層のある「(その7) 寄附の内訳」ページから寄附明細行を抽出する。"""
    norm = unicodedata.normalize('NFKC', text or '')
    donor_type = detect_donor_type(norm, fallback=current_donor_type)
    lines = [ln.strip() for ln in norm.splitlines() if ln.strip()]

    items: List[Dict[str, Any]] = []
    # 行パターン: <行番号 1..30> <氏名/名称> [¥\] <金額> <日付 R6/MM/DD or YYYY/MM/DD or 6.MM.DD> <住所> <職業/代表者>
    row_re = re.compile(
        r'^(\d{1,2})\s+(.+?)\s+[¥￥\\＼]?\s*([\d,，\s]{3,15})\s+([RHrｈ]?\d{1,4}[./\-]\s*\d{1,2}[./\-]\s*\d{1,2})\s+(.+)$'
    )

    for ln in lines:
        if SUMMARY_STOP_RE.search(re.sub(r'\s+', '', ln)):
            break
        m = row_re.match(ln)
        if not m:
            continue
        raw_name, raw_amt, raw_date, rest = m.group(2), m.group(3), m.group(4), m.group(5)
        name = _clean_field(raw_name)
        amt = _parse_amount(raw_amt, donor_type=donor_type)
        if _is_noise_donor_name(name) or amt is None:
            continue

        tx_date = re.sub(r'\s+', '', raw_date)
        parts = rest.rsplit(None, 1)
        if len(parts) == 2 and len(parts[1]) <= 20 and not re.search(r'\d{2,}', parts[1]):
            addr, occ = _clean_field(parts[0]), _clean_field(parts[1])
        else:
            addr, occ = _clean_field(rest), ''

        items.append({
            'donor_type': donor_type,
            'category': donor_type,
            'payer_name': name,
            'amount': amt,
            'transaction_date': tx_date,
            'payer_address': addr,
            'payer_occupation': occ,
        })

    return items, donor_type


def _calibrate_son7_columns(words: List[Dict[str, Any]], img_w: float, img_h: float) -> Tuple[Dict[str, float], float]:
    """
    ページ上部ヘッダーのワード座標から各列の X 境界およびデータ開始 Y を推定する。
    WinRT OCR の1文字分割（「住」「所」「職」「業」「都」「道」「府」「県」等）にも対応する。
    見つからない列は法定様式の標準比率をフォールバック使用する。
    """
    bounds = {
        'name': 0.112,
        'amount': 0.335,
        'date': 0.475,
        'address': 0.542,
        'occupation': 0.755,
        'note': 0.892,
    }
    header_bottom = 0.196
    # テーブル見出し行は y <= 0.203 に収まるため、1行目(y~0.210)の折り返し住所を切らないよう上限を抑える
    header_words = [w for w in words if (w['y'] / img_h) <= 0.203]
    # 2段サブヘッダ（「都道府県、郡及び市区町村」等）は y <= 0.218 まで許容する
    sub_header_words = [w for w in words if (w['y'] / img_h) <= 0.218]

    # 行番号列が左寄り (x <= 0.065) に配置された標準・ドット枠様式に対応
    row_hdr_xs = [
        (w['x'] + w['w']) / img_w
        for w in header_words
        if any(k in unicodedata.normalize('NFKC', w.get('t') or '') for k in ('行番', '番号', '号'))
        and (w['x'] / img_w) <= 0.085
    ]
    if row_hdr_xs:
        bounds['name'] = min(bounds['name'], max(0.062, max(row_hdr_xs) + 0.005))

    # 「氏名」見出しが x < 0.145 にある場合は氏名開始境界を左へ調整
    name_hdr_xs = [
        w['x'] / img_w
        for w in header_words
        if '寄附者の氏名' in unicodedata.normalize('NFKC', w.get('t') or '') or '氏名' in unicodedata.normalize('NFKC', w.get('t') or '')
    ]
    if name_hdr_xs and min(name_hdr_xs) <= 0.145 and any((w['x'] / img_w) <= 0.065 for w in words if (w['y'] / img_h) > 0.20):
        bounds['name'] = min(bounds['name'], 0.065)

    # WinRT OCR の1文字単位トークン（「住」+「所」、「職」+「業」、「備」+「考」）をペア検出
    addr_pairs: List[Tuple[float, float]] = []
    occ_pairs: List[Tuple[float, float]] = []
    note_pairs: List[Tuple[float, float]] = []
    hdr_sorted = sorted(header_words, key=lambda z: (z['y'], z['x']))
    for i, w1 in enumerate(hdr_sorted):
        t1 = unicodedata.normalize('NFKC', w1.get('t') or '').strip()
        if t1 not in ('住', '職', '備'):
            continue
        x1, y1 = w1['x'] / img_w, w1['y'] / img_h
        for j in range(max(0, i - 4), min(len(hdr_sorted), i + 8)):
            if i == j:
                continue
            w2 = hdr_sorted[j]
            t2 = unicodedata.normalize('NFKC', w2.get('t') or '').strip()
            x2, y2 = w2['x'] / img_w, w2['y'] / img_h
            dx, dy = x2 - x1, abs(y2 - y1)
            if dy > 0.008 or dx <= 0 or dx > 0.035:
                continue
            yb_pair = max((w1['y'] + w1['h']) / img_h, (w2['y'] + w2['h']) / img_h)
            if t1 == '住' and t2 == '所' and 0.48 <= x1 <= 0.68:
                addr_pairs.append((x1, yb_pair))
            elif t1 == '職' and t2 == '業' and 0.70 <= x1 <= 0.86:
                occ_pairs.append((x1, yb_pair))
            elif t1 == '備' and t2 == '考' and x1 >= 0.85:
                note_pairs.append((x1, yb_pair))

    if addr_pairs:
        min_ax, yb_a = min(addr_pairs, key=lambda p: p[0])
        bounds['address'] = min(bounds['address'], max(0.445, min_ax - 0.009))
        header_bottom = max(header_bottom, yb_a + 0.002)
    if occ_pairs:
        min_ox, yb_o = min(occ_pairs, key=lambda p: p[0])
        bounds['occupation'] = min(bounds['occupation'], max(0.71, min_ox - 0.012))
        header_bottom = max(header_bottom, yb_o + 0.002)
    if note_pairs:
        min_nx, yb_n = min(note_pairs, key=lambda p: p[0])
        bounds['note'] = min(bounds['note'], max(0.86, min_nx - 0.015))

    found_todofuken_subheader = False
    for w in header_words:
        txt = unicodedata.normalize('NFKC', w.get('t') or '')
        xr = w['x'] / img_w
        yb = (w['y'] + w['h']) / img_h
        if '氏名' in txt and 0.08 <= xr <= 0.28:
            header_bottom = max(header_bottom, yb + 0.002)
        elif ('金額' in txt or txt == '額') and 0.34 <= xr <= 0.46:
            bounds['amount'] = min(bounds['amount'], max(0.30, xr - 0.055))
            header_bottom = max(header_bottom, yb + 0.002)
        elif (txt == '年' or '年月日' in txt) and 0.37 <= xr <= 0.57:
            bounds['date'] = max(0.385, xr - 0.015)
            header_bottom = max(header_bottom, yb + 0.002)
        elif ('住所' in txt or '所在地' in txt) and 0.50 <= xr <= 0.68:
            bounds['address'] = min(bounds['address'], min(max(0.445, xr - 0.085), 0.60))
            header_bottom = max(header_bottom, yb + 0.002)
        elif ('職業' in txt or '代表者' in txt) and 0.72 <= xr <= 0.86:
            bounds['occupation'] = min(bounds['occupation'], min(max(0.71, xr - 0.045), 0.78))
            header_bottom = max(header_bottom, yb + 0.002)
        elif '備考' in txt and xr >= 0.87:
            bounds['note'] = min(bounds['note'], max(0.87, xr - 0.02))

    # 「都道府県、郡及び市区町村」サブヘッダ（1文字分割の「都」+「道」/「府」/「県」が同一行にある場合のみ）
    for w in sub_header_words:
        txt = unicodedata.normalize('NFKC', w.get('t') or '').strip()
        xr = w['x'] / img_w
        yr = w['y'] / img_h
        yb = (w['y'] + w['h']) / img_h
        if txt == '都' and 0.44 <= xr <= 0.54:
            has_adj_pref = any(
                unicodedata.normalize('NFKC', w2.get('t') or '').strip() in ('道', '府', '県')
                and abs((w2['y'] / img_h) - yr) <= 0.008
                and 0 < ((w2['x'] / img_w) - xr) <= 0.045
                for w2 in sub_header_words
            )
            if has_adj_pref:
                bounds['address'] = min(bounds['address'], max(0.440, xr - 0.038))
                found_todofuken_subheader = True
                header_bottom = max(header_bottom, yb + 0.002)

    if found_todofuken_subheader and bounds['date'] > bounds['address'] - 0.045:
        bounds['date'] = max(0.385, bounds['address'] - 0.048)

    # date 列が右寄り（例: 0.528）になった場合、住所列開始境界が date 列より左に来ないよう整合を取る
    if bounds['address'] < bounds['date'] + 0.04:
        bounds['address'] = min(0.60, bounds['date'] + 0.045)

    max_hdr_bottom = 0.220 if found_todofuken_subheader else 0.204
    return bounds, min(header_bottom, max_hdr_bottom)


def _assign_word_to_col(xr: float, bounds: Dict[str, float]) -> str:
    if xr < bounds['name']:
        return 'rownum'
    if xr < bounds['amount']:
        return 'name'
    if xr < bounds['date']:
        return 'amount'
    if xr < bounds['address']:
        return 'date'
    if xr < bounds['occupation']:
        return 'address'
    if xr < bounds['note']:
        return 'occupation'
    return 'note'


def parse_son7_ocr_page(ocr_entry: Dict[str, Any], current_donor_type: str = '個人') -> Tuple[List[Dict[str, Any]], str]:
    """WinRT OCR ワード座標付き結果から「(その7) 寄附の内訳」行データを抽出する。"""
    text = ocr_entry.get('text') or ''
    words = ocr_entry.get('words') or []
    img_w = float(ocr_entry.get('img_w') or 3510)
    img_h = float(ocr_entry.get('img_h') or 2482)

    donor_type = detect_donor_type(text, fallback=current_donor_type)
    if not words:
        return parse_son7_text_page(text, donor_type)

    bounds, body_top = _calibrate_son7_columns(words, img_w, img_h)

    # 下端「この頁の小計」「その他の寄附」「合計」の開始位置検出（'合' が誤認識されても小計行で止める）
    body_bottom = 0.818
    for w in words:
        yr = w['y'] / img_h
        xr = w['x'] / img_w
        t = re.sub(r'\s+', '', unicodedata.normalize('NFKC', w.get('t') or ''))
        if yr >= 0.72 and xr <= 0.40 and ('小計' in t or 'この頁' in t or 'その他の寄附' in t or '合計' in t or t == '計'):
            body_bottom = min(body_bottom, yr - 0.008)

    body_words = [
        w for w in words
        if body_top <= ((w['y'] + w['h'] * 0.5) / img_h) <= body_bottom
    ]
    if not body_words:
        return [], donor_type

    # 金額列・日付列・行番号列から「行中心 Y アンカー」を特定し、上下2行折り返しを含む全セル文字を最も近い行へ割り当てる
    anchor_words = [
        w for w in body_words
        if _assign_word_to_col(w['x'] / img_w, bounds) in ('rownum', 'amount', 'date')
        and re.search(r'\d', w.get('t') or '')
    ]
    anchor_words.sort(key=lambda w: w['y'])
    row_anchors: List[float] = []
    for wd in anchor_words:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        if not row_anchors or (cy - row_anchors[-1]) > 0.024:
            row_anchors.append(cy)

    if not row_anchors:
        return [], donor_type

    bucket_words: Dict[int, List[Dict[str, Any]]] = {idx: [] for idx in range(len(row_anchors))}
    for wd in body_words:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        best_idx = min(range(len(row_anchors)), key=lambda i: abs(cy - row_anchors[i]))
        if abs(cy - row_anchors[best_idx]) <= 0.0195:
            bucket_words[best_idx].append(wd)

    items: List[Dict[str, Any]] = []
    for idx in range(len(row_anchors)):
        wds = bucket_words[idx]
        if not wds:
            continue
        cols: Dict[str, List[Dict[str, Any]]] = {
            'rownum': [], 'name': [], 'amount': [], 'date': [], 'address': [], 'occupation': [], 'note': []
        }
        for wd in wds:
            c = _assign_word_to_col(wd['x'] / img_w, bounds)
            cols[c].append(wd)

        # 各セル内で上段→下段、同一段内は左→右の順で文字を連結
        def _join_cell(cell_words: List[Dict[str, Any]]) -> str:
            if not cell_words:
                return ''
            cw = sorted(cell_words, key=lambda x: (x['y'], x['x']))
            sub_lines: List[Tuple[float, List[Dict[str, Any]]]] = []
            for item in cw:
                cy_i = (item['y'] + item['h'] * 0.5) / img_h
                if not sub_lines or abs(cy_i - sub_lines[-1][0]) > 0.011:
                    sub_lines.append((cy_i, [item]))
                else:
                    sub_lines[-1][1].append(item)
            joined_lines = []
            for _, line_items in sub_lines:
                line_items.sort(key=lambda x: x['x'])
                joined_lines.append(' '.join(it.get('t') or '' for it in line_items))
            return ' '.join(joined_lines)

        raw_name_joined = _clean_field(_join_cell(cols['name']))
        canon = canonicalize_donor(raw_name_joined, donor_type=donor_type)
        name_joined = canon['donor_name']
        row_donor_type = canon['donor_type']
        amt_raw = ''.join(it.get('t') or '' for it in sorted(cols['amount'], key=lambda x: x['x']))
        date_raw = _clean_field(''.join(it.get('t') or '' for it in sorted(cols['date'], key=lambda x: x['x']))).replace(' ', '')
        # 金額末尾の '000' が日付列先頭にはみ出した場合（例: '600' + '000R7/12'）を復元
        m_zero_leak = re.match(r'^(0{2,3})(R?\d{1,2}[./].*)$', unicodedata.normalize('NFKC', date_raw))
        if m_zero_leak and re.search(r'\d$', amt_raw):
            amt_raw = amt_raw + m_zero_leak.group(1)
            date_raw = m_zero_leak.group(2)

        amt_val = _parse_amount(amt_raw, donor_type=donor_type)
        date_joined = normalize_son7_date(date_raw)
        addr_joined = _clean_field(_join_cell(cols['address'])).replace(' ', '')
        raw_occ_joined = _clean_field(_join_cell(cols['occupation']))
        occ_joined = normalize_truncated_occupation(raw_occ_joined)
        has_date = bool(date_joined)
        has_rownum = bool(re.search(r'\d', ''.join(it.get('t') or '' for it in cols['rownum'])))

        if amt_val is None:
            continue
        if _is_noise_donor_name(name_joined, has_date=has_date):
            continue
        if not has_date and not addr_joined and not has_rownum:
            continue

        items.append({
            'donor_type': row_donor_type,
            'org_donor_type': donor_type,
            'category': row_donor_type,
            'payer_name': name_joined,
            'org_payer_name': raw_name_joined,
            'amount': amt_val,
            'transaction_date': date_joined,
            'org_transaction_date': date_raw,
            'payer_address': addr_joined,
            'payer_occupation': occ_joined,
            'org_payer_occupation': raw_occ_joined,
        })

    return items, donor_type


def deduplicate_amended_son7_pages(pages_items: List[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """
    訂正差替（斜線抹消済みの旧ページ＋差替後の新ページが連続掲載されたケース等）を検出し、
    (amount, transaction_date) の重複率が 60% 以上かつ寄附者名称の文字集合一致（>= 40%）を伴う
    重複が過半数ある場合にのみ直前ページを差替除外する。
    同一金額・同日付で毎月納付する別寄附者ページの誤削除を防ぐ。
    """
    from collections import Counter

    def _name_chars(name: str) -> set:
        return set(re.sub(r'\s+', '', unicodedata.normalize('NFKC', name or '')))

    if not pages_items:
        return []
    kept_pages: List[List[Dict[str, Any]]] = []
    for curr in pages_items:
        if kept_pages and len(kept_pages[-1]) >= 2 and len(curr) >= 2:
            prev = kept_pages[-1]
            c_prev = Counter((it.get('amount'), it.get('transaction_date')) for it in prev)
            c_curr = Counter((it.get('amount'), it.get('transaction_date')) for it in curr)
            common = c_prev & c_curr
            overlap = sum(common.values())
            if overlap >= 2 and (overlap / min(len(prev), len(curr))) >= 0.60:
                prev_by_key: Dict[Tuple[Any, Any], List[set]] = {}
                curr_by_key: Dict[Tuple[Any, Any], List[set]] = {}
                for it in prev:
                    prev_by_key.setdefault((it.get('amount'), it.get('transaction_date')), []).append(
                        _name_chars(it.get('payer_name') or '')
                    )
                for it in curr:
                    curr_by_key.setdefault((it.get('amount'), it.get('transaction_date')), []).append(
                        _name_chars(it.get('payer_name') or '')
                    )
                name_matched_overlap = 0
                for key, cnt in common.items():
                    p_sets = prev_by_key.get(key, [])
                    c_sets = curr_by_key.get(key, [])
                    matched_for_key = 0
                    for s1 in p_sets:
                        if not s1:
                            continue
                        if any(s2 and (len(s1 & s2) / min(len(s1), len(s2))) >= 0.40 for s2 in c_sets):
                            matched_for_key += 1
                    name_matched_overlap += min(cnt, matched_for_key)
                if name_matched_overlap >= 2 and (name_matched_overlap / overlap) >= 0.50:
                    kept_pages[-1] = curr
                    continue
        kept_pages.append(curr)

    merged: List[Dict[str, Any]] = []
    for pg_items in kept_pages:
        merged.extend(pg_items)
    return merged


def _render_pages_winrt(manifest: List[Dict[str, Any]], work_dir: str):
    if not manifest:
        return
    os.makedirs(work_dir, exist_ok=True)
    mpath = os.path.join(work_dir, '_render_manifest.json')
    pspath = os.path.join(work_dir, '_render_pages.ps1')
    with open(mpath, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False)
    # 3510px の PS_RENDER_PAGE_SCRIPT を 2400px 相当へ軽量化して高速・高精度描画
    ps_src = PS_RENDER_PAGE_SCRIPT.replace('DestinationHeight = 3510', 'DestinationHeight = 2400').replace('DestinationWidth = 3510', 'DestinationWidth = 2400')
    with open(pspath, 'w', encoding='utf-8') as f:
        f.write(ps_src)
    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', pspath, '-ManifestJson', mpath],
        check=True,
    )


def extract_donors_from_linked_pdfs(
    map_json_path: str = DEFAULT_OUT_JSON,
    cache_path: str = DEFAULT_DONORS_OCR_CACHE,
    limit: Optional[int] = None,
    reset_cache: bool = False,
) -> Dict[str, Any]:
    """
    seijishikin_member_map.json の紐づけ済み 441 団体 PDF から (その7) 寄附明細を抽出する。
    (その8) 以降到達時に後続ページを打ち切るプログレッシブウィンドウ＋増分キャッシュを使用する。
    """
    with open(map_json_path, 'r', encoding='utf-8') as f:
        map_data = json.load(f)

    targets = [
        r for r in (map_data.get('records') or [])
        if r.get('diet_member_id') and r.get('local_path')
    ]
    if limit is not None:
        targets = targets[:limit]

    cache: Dict[str, Any] = {}
    if not reset_cache and os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    tmp_work = os.path.join(DEFAULT_REPORTS_DIR, '_tmp_donors_ocr')

    # 1. PDF ごとのページ数確認 & テキスト層抽出 / キャッシュヒット判定
    pdf_states: Dict[str, Dict[str, Any]] = {}
    for rec in targets:
        pdf_fn = rec['pdf_filename']
        abs_pdf = os.path.abspath(os.path.join(BASE_DIR, rec['local_path']))
        if not is_valid_existing_pdf(abs_pdf):
            continue
        try:
            rd = PdfReader(abs_pdf)
            num_pages = len(rd.pages)
        except Exception:
            continue

        cached = cache.get(pdf_fn)
        has_garbled_cached_text = bool(
            cached and any(
                (pg or {}).get('mode') == 'text' and is_garbled_scanner_text((pg or {}).get('text') or '')
                for pg in ((cached.get('son7_pages') or {}).values())
            )
        )
        if cached and cached.get('page_count') == num_pages and cached.get('complete') and not has_garbled_cached_text:
            pdf_states[pdf_fn] = {'rec': rec, 'abs_pdf': abs_pdf, 'num_pages': num_pages, 'complete': True}
            continue

        # テキスト層のあるページは即検査（スキャナ罫線ノイズ埋め込みテキストは画像 OCR へ回す）
        son7_pages: Dict[str, Any] = {}
        scan_pages: List[int] = []
        stopped_at: Optional[int] = None

        for pi in range(2, num_pages):
            txt = ''
            try:
                txt = (rd.pages[pi].extract_text() or '').strip()
            except Exception:
                txt = ''
            cleaned = re.sub(r'\s+', '', txt)
            if len(cleaned) >= 35 and re.search(r'[ぁ-んァ-ヶ一-龠]', cleaned) and not is_garbled_scanner_text(txt):
                if is_son7_page_text(txt):
                    son7_pages[str(pi)] = {'mode': 'text', 'text': txt}
                elif is_post_son7_page_text(txt):
                    stopped_at = pi
                    break
            else:
                scan_pages.append(pi)

        if not scan_pages:
            cache[pdf_fn] = {'page_count': num_pages, 'complete': True, 'son7_pages': son7_pages}
            pdf_states[pdf_fn] = {'rec': rec, 'abs_pdf': abs_pdf, 'num_pages': num_pages, 'complete': True}
        else:
            pdf_states[pdf_fn] = {
                'rec': rec,
                'abs_pdf': abs_pdf,
                'num_pages': num_pages,
                'complete': False,
                'scan_pages': scan_pages,
                'son7_pages': son7_pages,
                'next_pos': 0,
            }

    # 2. 未完了のスキャン PDF をプログレッシブウィンドウ単位でレンダリング＆OCR（(その8)到達で即打ち切り）
    window_sizes = [6, 10, 16, 24, 40, 200]
    w_idx = 0
    while True:
        pending = [fn for fn, st in pdf_states.items() if not st.get('complete')]
        if not pending:
            break

        win_sz = window_sizes[min(w_idx, len(window_sizes) - 1)]
        w_idx += 1

        if os.path.exists(tmp_work):
            shutil.rmtree(tmp_work, ignore_errors=True)
        img_dir = os.path.join(tmp_work, 'imgs')
        os.makedirs(img_dir, exist_ok=True)

        manifest = []
        key_map: Dict[str, Tuple[str, int]] = {}
        for fn in pending:
            st = pdf_states[fn]
            pos = st['next_pos']
            batch_pages = st['scan_pages'][pos:pos + win_sz]
            st['next_pos'] = pos + len(batch_pages)
            for pi in batch_pages:
                png_name = f"{os.path.splitext(fn)[0]}_p{pi:04d}.png"
                png_path = os.path.join(img_dir, png_name)
                manifest.append({'pdf': st['abs_pdf'], 'page_index': pi, 'png': png_path})
                key_map[png_name] = (fn, pi)

        if not manifest:
            for fn in pending:
                st = pdf_states[fn]
                cache[fn] = {'page_count': st['num_pages'], 'complete': True, 'son7_pages': st['son7_pages']}
                st['complete'] = True
            break

        print(f"[OCRウィンドウ #{w_idx}] 対象PDF={len(pending)}件 / 描画・OCRページ={len(manifest)}枚...")
        _render_pages_winrt(manifest, tmp_work)
        ocr_res = run_winrt_ocr_batch(img_dir, os.path.join(tmp_work, 'ocr.json'), tmp_work)

        # 結果をページ番号昇順に評価し、POST_SON7 到達で以後打ち切り
        per_pdf_pages: Dict[str, List[Tuple[int, Dict[str, Any]]]] = {}
        for png_name, (fn, pi) in key_map.items():
            per_pdf_pages.setdefault(fn, []).append((pi, ocr_res.get(png_name) or {}))

        for fn, p_list in per_pdf_pages.items():
            st = pdf_states[fn]
            hit_post = False
            for pi, entry in sorted(p_list, key=lambda x: x[0]):
                txt = entry.get('text') or ''
                if is_son7_page_text(txt):
                    st['son7_pages'][str(pi)] = {
                        'mode': 'ocr',
                        'text': txt,
                        'words': entry.get('words') or [],
                        'img_w': entry.get('img_w'),
                        'img_h': entry.get('img_h'),
                    }
                elif is_post_son7_page_text(txt):
                    hit_post = True
                    break

            if hit_post or st['next_pos'] >= len(st['scan_pages']):
                st['complete'] = True
                cache[fn] = {'page_count': st['num_pages'], 'complete': True, 'son7_pages': st['son7_pages']}

        # ウィンドウ毎にキャッシュを保存して中断耐性を確保
        atomic_write_json(cache_path, cache)
        shutil.rmtree(tmp_work, ignore_errors=True)

    # 3. キャッシュ済み (その7) ページ群をパースして団体別明細リストへ集計
    parsed_by_org: Dict[str, List[Dict[str, Any]]] = {}
    son7_page_total = 0
    total_rows = 0

    for rec in targets:
        pdf_fn = rec['pdf_filename']
        c_entry = cache.get(pdf_fn) or {}
        pages_dict = c_entry.get('son7_pages') or {}
        cur_type = '個人'
        page_item_lists: List[List[Dict[str, Any]]] = []
        for pi_str in sorted(pages_dict.keys(), key=lambda x: int(x)):
            son7_page_total += 1
            pg = pages_dict[pi_str]
            if pg.get('mode') == 'text':
                pg_items, cur_type = parse_son7_text_page(pg.get('text') or '', cur_type)
            else:
                pg_items, cur_type = parse_son7_ocr_page(pg, cur_type)
            page_item_lists.append(pg_items)

        org_items = deduplicate_amended_son7_pages(page_item_lists)

        # 検算確定済みの本年収入額がある場合のみ、単一明細で本年収入総額を超える OCR 誤読異常値を除外
        fin = rec.get('finance') or {}
        inc_curr = fin.get('income_current_year')
        fin_verified = fin.get('verified') in (
            'exact', 'exact_zero_inferred', 'exact_cross_variant', 'manual_verified', 'computed_from_verified_4'
        )
        if fin_verified and inc_curr is not None and isinstance(inc_curr, (int, float)) and inc_curr > 0:
            filtered_items = []
            for it in org_items:
                if int(it.get('amount') or 0) > int(inc_curr):
                    print(
                        f"[WARN 異常金額除外] org={rec.get('org_name')} pdf={pdf_fn} "
                        f"donor={it.get('payer_name')} amt={it.get('amount')} > income_current_year={inc_curr}"
                    )
                    continue
                filtered_items.append(it)
            org_items = filtered_items

        parsed_by_org[rec['org_name']] = org_items
        total_rows += len(org_items)

    return {
        'target_orgs': len(targets),
        'son7_pages': son7_page_total,
        'total_donation_rows': total_rows,
        'parsed_by_org': parsed_by_org,
        'targets': targets,
    }


def apply_extracted_donors_to_dbs(
    extract_result: Dict[str, Any],
    private_db_path: str = pfdb.DEFAULT_PRIVATE_DB_PATH,
    public_db_path: str = pfdb.DEFAULT_PUBLIC_DB_PATH,
    donors_js_path: str = pfdb.DEFAULT_DONORS_JS_PATH,
    fiscal_year: str = 'R6',
    map_json_path: str = DEFAULT_OUT_JSON,
) -> Dict[str, Any]:
    """抽出した寄附明細を非公開DBへ登録し、公開DBと Web配信用 seijishikin_donors.js を生成する。"""
    conn = pfdb.init_db(private_db_path, is_private=True)
    inserted_total = 0
    orgs_with_donations = 0
    try:
        pfdb.seed_prefectures(conn)
        pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)
        pfdb.import_seijishikin_member_map(conn, map_json_path, fiscal_year=fiscal_year)

        parsed_by_org = extract_result['parsed_by_org']
        with conn:
            for rec in extract_result['targets']:
                org_name = rec['org_name']
                items = parsed_by_org.get(org_name) or []
                row = conn.execute(
                    '''SELECT r.report_id
                       FROM reports r
                       JOIN organizations o ON r.org_id = o.org_id
                       WHERE o.org_name = ? AND o.pref_code = '00' AND r.fiscal_year = ?''',
                    (org_name, fiscal_year),
                ).fetchone()
                if not row:
                    continue
                cnt = pfdb.upsert_donor_and_income_details(conn, int(row['report_id']), items)
                if cnt > 0:
                    orgs_with_donations += 1
                    inserted_total += cnt
        priv_stats = pfdb.get_db_stats(conn)
    finally:
        conn.close()

    pub_counts = pfdb.export_public_db(private_db_path, public_db_path)
    js_res = pfdb.export_donors_js(public_db_path, donors_js_path)
    return {
        'orgs_with_donations': orgs_with_donations,
        'inserted_income_details': inserted_total,
        'private_stats': priv_stats,
        'public_counts': pub_counts,
        'donors_js': js_res,
    }


def main():
    parser = argparse.ArgumentParser(description='総務省 紐づけ済み PDF から「(その7) 寄附の内訳」を抽出して二層DBへ反映')
    parser.add_argument('--map-json', default=DEFAULT_OUT_JSON, help='member_map.json パス')
    parser.add_argument('--cache', default=DEFAULT_DONORS_OCR_CACHE, help='寄附ページOCRキャッシュパス')
    parser.add_argument('--fiscal-year', default='R6', help='対象年度 (例: R6, R7)')
    parser.add_argument('--private-db', default=pfdb.DEFAULT_PRIVATE_DB_PATH, help='非公開用 DB パス')
    parser.add_argument('--public-db', default=pfdb.DEFAULT_PUBLIC_DB_PATH, help='公開用 DB パス')
    parser.add_argument('--donors-js', default=pfdb.DEFAULT_DONORS_JS_PATH, help='配信用 JS パス')
    parser.add_argument('--limit', type=int, default=None, help='テスト抽出団体数上限')
    parser.add_argument('--reset-cache', action='store_true', help='キャッシュを破棄して再OCRする')
    parser.add_argument('--dry-run', action='store_true', help='DB書込を行わず抽出結果のみ表示する')
    args = parser.parse_args()

    t0 = time.monotonic()
    res = extract_donors_from_linked_pdfs(
        map_json_path=args.map_json,
        cache_path=args.cache,
        limit=args.limit,
        reset_cache=args.reset_cache,
    )
    elapsed = time.monotonic() - t0
    print(
        f"[抽出完了] 対象={res['target_orgs']}団体 / (その7)ページ={res['son7_pages']}枚 / "
        f"寄附明細={res['total_donation_rows']}件 / 所要={elapsed:.1f}s"
    )
    if args.dry_run:
        shown = 0
        for org, lst in res['parsed_by_org'].items():
            if lst:
                print(f"  [{org}] {len(lst)}件 -> 例: {lst[:2]}")
                shown += 1
                if shown >= 5:
                    break
        return

    norm_fy = pfdb._normalize_fiscal_year(args.fiscal_year, default=args.fiscal_year)
    db_res = apply_extracted_donors_to_dbs(
        res,
        private_db_path=args.private_db,
        public_db_path=args.public_db,
        donors_js_path=args.donors_js,
        fiscal_year=norm_fy,
        map_json_path=args.map_json,
    )
    print(f"[DB・JS反映完了] {json.dumps(db_res, ensure_ascii=False)}")


if __name__ == '__main__':
    main()
