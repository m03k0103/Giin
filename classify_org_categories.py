# -*- coding: utf-8 -*-
"""
classify_org_categories.py - 政治資金収支報告書 表紙「(その1)」OCR による政治団体区分判定 & マスタ登録

収支報告書の表紙（page_index=0）を WinRT OCR（およびチェックボックス画素密度・テキスト層）で読み取り、
以下の 7 区分に分類して SQLite DB の政治団体マスタ (`organizations.org_category`) へ登録する：
  - 政党
  - 政党の支部
  - 政治資金団体
  - 政治資金規正法第18条の2第1項の規定による政治団体
  - 資金管理団体
  - 国会議員関係政治団体
  - その他の政治団体
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image
from pypdf import PdfReader

from download_seijishikin import is_valid_existing_pdf
from extract_seijishikin_donors import is_garbled_scanner_text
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

ORG_CATEGORY_PARTY = '政党'
ORG_CATEGORY_BRANCH = '政党の支部'
ORG_CATEGORY_FUNDING = '政治資金団体'
ORG_CATEGORY_ART18_2 = '政治資金規正法第18条の2第1項の規定による政治団体'
ORG_CATEGORY_FUND_MGR = '資金管理団体'
ORG_CATEGORY_DIET_REL = '国会議員関係政治団体'
ORG_CATEGORY_OTHER = 'その他の政治団体'

DEFAULT_COVER_OCR_CACHE = os.path.join(DEFAULT_REPORTS_DIR, 'r7_cover_ocr_cache.json')

CHECKED_SYMBOLS = ('■', '☑', '✓', '✔', '●', '◉', '回', 'レ', 'マ', '×', '✕')
UNCHECKED_SYMBOLS = ('□', 'ロ', '口')


def _norm_compact(text: str) -> str:
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def _render_cover_pages_winrt(manifest: List[Dict[str, Any]], work_dir: str, size: int = 1800):
    """表紙判定向けに最適化された解像度 (1800px) で高速 WinRT レンダリングを行う。"""
    if not manifest:
        return
    os.makedirs(work_dir, exist_ok=True)
    mpath = os.path.join(work_dir, '_cover_render_manifest.json')
    pspath = os.path.join(work_dir, '_cover_render.ps1')
    with open(mpath, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False)
    ps_src = PS_RENDER_PAGE_SCRIPT.replace('3510', str(int(size)))
    with open(pspath, 'w', encoding='utf-8') as f:
        f.write(ps_src)
    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', pspath, '-ManifestJson', mpath],
        check=True,
    )


def _group_words_into_lines(
    words: List[Dict[str, Any]], img_h: float, img_w: float = 1800.0, y_tol: float = 0.010, x_gap_tol: float = 0.055
) -> List[List[Dict[str, Any]]]:
    if not words:
        return []
    sorted_w = sorted(words, key=lambda w: ((w['y'] + w['h'] * 0.5) / img_h, w['x']))
    raw_lines: List[Tuple[float, List[Dict[str, Any]]]] = []
    for wd in sorted_w:
        cy = (wd['y'] + wd['h'] * 0.5) / img_h
        if not raw_lines or abs(cy - raw_lines[-1][0]) > y_tol:
            raw_lines.append((cy, [wd]))
        else:
            raw_lines[-1][1].append(wd)
            cur = raw_lines[-1][1]
            raw_lines[-1] = (sum((x['y'] + x['h'] * 0.5) / img_h for x in cur) / len(cur), cur)

    box_syms = set(UNCHECKED_SYMBOLS + CHECKED_SYMBOLS)
    segments: List[List[Dict[str, Any]]] = []
    max_gap = x_gap_tol * float(img_w)
    for _, grp in raw_lines:
        grp.sort(key=lambda w: w['x'])
        cur_seg: List[Dict[str, Any]] = [grp[0]]
        for wd in grp[1:]:
            prev_end = cur_seg[-1]['x'] + cur_seg[-1].get('w', 0)
            wd_t = _norm_compact(wd.get('t', ''))
            # チェックボックス記号の直前、または大きな水平空白でセグメント分割
            if wd_t in box_syms or (wd['x'] - prev_end) > max_gap:
                segments.append(cur_seg)
                cur_seg = [wd]
            else:
                cur_seg.append(wd)
        if cur_seg:
            segments.append(cur_seg)
    return segments


def _checkbox_dark_ratio(
    img: Image.Image, label_x: float, label_cy: float, img_w: float, img_h: float
) -> float:
    """
    ラベル左横のチェックボックス矩形領域内の黒画素率（0.0〜1.0）を算出する。
    塗りつぶし(■)・レ点(☑)・丸囲み(○)のあるボックスは空ボックス(□)より有意に高い値を示す。
    """
    x1 = max(0, int(label_x - 0.030 * img_w))
    x2 = max(x1 + 4, int(label_x - 0.004 * img_w))
    y1 = max(0, int(label_cy - 0.011 * img_h))
    y2 = min(img.height, int(label_cy + 0.011 * img_h))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    crop = img.crop((x1, y1, x2, y2)).convert('L')
    # 上下左右の枠線ノイズを避けるため中央 60% 領域の暗画素を重点計測
    cw, ch = crop.size
    ix1, ix2 = max(0, int(cw * 0.2)), min(cw, int(cw * 0.8))
    iy1, iy2 = max(0, int(ch * 0.2)), min(ch, int(ch * 0.8))
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inner = crop.crop((ix1, iy1, ix2, iy2))
    pixels = list(inner.get_flattened_data() if hasattr(inner, 'get_flattened_data') else inner.getdata())
    if not pixels:
        return 0.0
    dark = sum(1 for p in pixels if p < 165)
    return dark / len(pixels)


def _match_section_a_label(line_comp: str) -> Optional[str]:
    """(その1) 政治団体の区分セクションの 5 択ラベルを識別する。"""
    if '18条' in line_comp or '第18' in line_comp:
        return ORG_CATEGORY_ART18_2
    if '政治資金団体' in line_comp:
        return ORG_CATEGORY_FUNDING
    if '政党の支部' in line_comp:
        return ORG_CATEGORY_BRANCH
    if 'その他の政治団体' in line_comp:
        return ORG_CATEGORY_OTHER
    # 「政党」単独行（政治資金団体・政党の支部・その他の政治団体・区分ヘッダ等を除外）
    if '政党' in line_comp and not any(
        ex in line_comp for ex in ('支部', '政治資金', 'その他', '区分', '規正法', '国会議員', '関係')
    ):
        return ORG_CATEGORY_PARTY
    return None


def classify_cover_page(
    text: str,
    words: Optional[List[Dict[str, Any]]] = None,
    img_w: Optional[float] = None,
    img_h: Optional[float] = None,
    png_path: Optional[str] = None,
) -> str:
    """
    収支報告書 表紙 (その1) の OCR テキスト・ワード座標・画像から 7 区分のいずれかを判定する。
    判定優先順位:
      1. 政党
      2. 政党の支部
      3. 政治資金団体
      4. 政治資金規正法第18条の2第1項の規定による政治団体
      5. 資金管理団体（資金管理団体の指定の有無 = 有）
      6. 国会議員関係政治団体（国会議員関係政治団体の区分 = 1号/2号/3号/みなされる）
      7. その他の政治団体
    """
    sec_a_candidates: Dict[str, Dict[str, Any]] = {}
    has_fund_mgr = False
    has_diet_rel = False

    img_obj: Optional[Image.Image] = None
    if png_path and os.path.exists(png_path):
        try:
            img_obj = Image.open(png_path)
        except Exception:
            img_obj = None

    try:
        if words and img_w and img_h:
            fw, fh = float(img_w), float(img_h)
            lines = _group_words_into_lines(words, fh, img_w=fw, y_tol=0.010, x_gap_tol=0.055)
            for line_wds in lines:
                line_comp = _norm_compact(''.join(w.get('t', '') for w in line_wds))
                if not line_comp:
                    continue

                # 1) Section A: 政治団体の区分
                sec_a_cat = _match_section_a_label(line_comp)
                if sec_a_cat is not None and sec_a_cat not in sec_a_candidates:
                    # ラベル文字の開始位置を特定（先頭のチェック記号を除外）
                    label_wds = [
                        w for w in line_wds
                        if _norm_compact(w.get('t', '')) not in UNCHECKED_SYMBOLS + CHECKED_SYMBOLS
                    ]
                    if label_wds:
                        lx = float(label_wds[0]['x'])
                        lcy = sum(w['y'] + w['h'] * 0.5 for w in label_wds) / len(label_wds)
                        left_tokens = _norm_compact(''.join(
                            w.get('t', '') for w in line_wds
                            if (lx - 0.035 * fw) <= w['x'] < lx
                            and abs((w['y'] + w['h'] * 0.5) - lcy) <= 0.008 * fh
                        ))
                        dark = _checkbox_dark_ratio(img_obj, lx, lcy, fw, fh) if img_obj else 0.0
                        sec_a_candidates[sec_a_cat] = {
                            'left_tokens': left_tokens,
                            'dark': dark,
                            'has_checked_sym': any(sym in left_tokens for sym in CHECKED_SYMBOLS),
                            'has_unchecked_sym': any(sym in left_tokens for sym in UNCHECKED_SYMBOLS),
                        }

                # 2) Section B: 資金管理団体の指定の有無（「有」のチェック判定）
                if ('有' in line_comp and len(line_comp) <= 12) or ('資金管理団体の指定' in line_comp and '有' in line_comp):
                    for w in line_wds:
                        if _norm_compact(w.get('t', '')) == '有':
                            wx = float(w['x'])
                            wcy = float(w['y'] + w['h'] * 0.5)
                            near_tokens = _norm_compact(''.join(
                                nw.get('t', '') for nw in line_wds
                                if abs((nw['x'] + nw['w'] * 0.5) - wx) <= 0.035 * fw
                                and abs((nw['y'] + nw['h'] * 0.5) - wcy) <= 0.008 * fh
                                and nw is not w
                            ))
                            dark_y = _checkbox_dark_ratio(img_obj, wx, wcy, fw, fh) if img_obj else 0.0
                            if any(sym in near_tokens for sym in CHECKED_SYMBOLS) or dark_y >= 0.35:
                                has_fund_mgr = True

                # 3) Section C: 国会議員関係政治団体の区分
                if (
                    '国会議員関係政治団体' in line_comp
                    and any(k in line_comp for k in ('第1号', '第2号', '第3号', 'みなされる'))
                ):
                    label_wds = [
                        w for w in line_wds
                        if _norm_compact(w.get('t', '')) not in UNCHECKED_SYMBOLS + CHECKED_SYMBOLS
                    ]
                    if label_wds:
                        lx = float(label_wds[0]['x'])
                        lcy = sum(w['y'] + w['h'] * 0.5 for w in label_wds) / len(label_wds)
                        left_tokens = _norm_compact(''.join(
                            w.get('t', '') for w in line_wds if w['x'] < lx and w['x'] >= lx - 0.05 * fw
                        ))
                        dark_c = _checkbox_dark_ratio(img_obj, lx, lcy, fw, fh) if img_obj else 0.0
                        # チェック記号がある、または他兄弟がロ付きの中でロが無い場合
                        if any(sym in left_tokens for sym in CHECKED_SYMBOLS) or dark_c >= 0.25:
                            has_diet_rel = True
                        elif not any(sym in left_tokens for sym in UNCHECKED_SYMBOLS) and '第1号' in line_comp:
                            # 表紙に「公職の候補者の氏名」が併記されていれば国会議員関係政治団体とみなす
                            if '公職の候補者' in _norm_compact(text) and (
                                '衆議院議員' in _norm_compact(text) or '参議院議員' in _norm_compact(text)
                            ):
                                has_diet_rel = True

            # Section A のチェック選択結果を統合判定
            if sec_a_candidates:
                # 1) 明示的なチェック記号（■/☑/回/レ/マ等）を最優先
                explicit_checked = [c for c, info in sec_a_candidates.items() if info['has_checked_sym']]
                if len(explicit_checked) == 1:
                    chosen_a = explicit_checked[0]
                else:
                    # 2) 画像画素密度の相対比較（同一ページ内の他チェックボックスより有意に濃いもの）
                    chosen_a = None
                    if img_obj and len(sec_a_candidates) >= 2:
                        sorted_by_dark = sorted(sec_a_candidates.items(), key=lambda kv: kv[1]['dark'], reverse=True)
                        top_cat, top_info = sorted_by_dark[0]
                        second_dark = sorted_by_dark[1][1]['dark']
                        if top_info['dark'] >= 0.22 and (top_info['dark'] - second_dark) >= 0.07:
                            chosen_a = top_cat

                    # 3) 他候補がすべて未チェック記号(ロ/□)で、1つだけ記号が欠落（レ点等で OCR 飛ばし）している場合
                    if chosen_a is None and len(sec_a_candidates) >= 2:
                        no_unchecked = [c for c, info in sec_a_candidates.items() if not info['has_unchecked_sym']]
                        with_unchecked = [c for c, info in sec_a_candidates.items() if info['has_unchecked_sym']]
                        if len(no_unchecked) == 1 and len(with_unchecked) >= 1:
                            chosen_a = no_unchecked[0]

                if chosen_a in (
                    ORG_CATEGORY_PARTY,
                    ORG_CATEGORY_BRANCH,
                    ORG_CATEGORY_FUNDING,
                    ORG_CATEGORY_ART18_2,
                ):
                    return chosen_a

        # テキストフォールバック (pypdf テキスト層 / 簡易 OCR テキスト)
        text_comp = _norm_compact(text)
        for raw_line in (text or '').splitlines():
            lc = _norm_compact(raw_line)
            if not lc:
                continue
            if any(sym in lc for sym in CHECKED_SYMBOLS):
                sec_a_cat = _match_section_a_label(lc)
                if sec_a_cat in (
                    ORG_CATEGORY_PARTY,
                    ORG_CATEGORY_BRANCH,
                    ORG_CATEGORY_FUNDING,
                    ORG_CATEGORY_ART18_2,
                ):
                    return sec_a_cat
                if '有' in lc and '無' in lc and re.search(r'[■☑✓✔●◉回レマ]\s*有', lc):
                    has_fund_mgr = True
                if any(k in lc for k in ('第1号', '第2号', '第3号', 'みなされる')) and '国会議員関係政治団体' in lc:
                    has_diet_rel = True

        # 補完: 資金管理団体の指定の有無欄に「公職の種類」+「届出をした者の氏名」が実質記載されている場合
        if not has_fund_mgr and '資金管理団体の指定の有無' in text_comp:
            if re.search(r'[■☑✓✔●◉回レマ]有', text_comp):
                has_fund_mgr = True

        if has_fund_mgr:
            return ORG_CATEGORY_FUND_MGR
        if has_diet_rel:
            return ORG_CATEGORY_DIET_REL
        return ORG_CATEGORY_OTHER
    finally:
        if img_obj is not None:
            try:
                img_obj.close()
            except Exception:
                pass


def _load_cache(cache_path: str) -> Dict[str, Any]:
    if os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def classify_organizations_from_covers(
    conn,
    fiscal_year: str = 'R7',
    scope: str = 'soumu',
    limit: Optional[int] = None,
    cache_path: str = DEFAULT_COVER_OCR_CACHE,
    chunk_size: int = 400,
) -> Dict[str, Any]:
    """
    対象政治団体の収支報告書表紙（page_index=0）を OCR 判定し、
    `organizations.org_category` を 7 区分で更新する。
    """
    where_clauses = ['r.fiscal_year = ?', 'r.local_pdf_path IS NOT NULL', "r.local_pdf_path != ''"]
    params: List[Any] = [fiscal_year]
    if scope == 'soumu':
        where_clauses.append("o.pref_code = '00'")
    elif scope == 'pref':
        where_clauses.append("o.pref_code != '00'")

    sql = f"""
        SELECT o.org_id, o.org_name, o.pref_code, MIN(r.report_id) AS report_id, r.local_pdf_path
        FROM organizations o
        JOIN reports r ON r.org_id = o.org_id
        WHERE {' AND '.join(where_clauses)}
        GROUP BY o.org_id
        ORDER BY o.org_id
    """
    if limit is not None and limit > 0:
        sql += f' LIMIT {int(limit)}'

    targets = [dict(row) for row in conn.execute(sql, params).fetchall()]
    cache = _load_cache(cache_path)

    work_dir = tempfile.mkdtemp(prefix='giin_cover_')
    img_dir = os.path.join(work_dir, 'imgs')
    os.makedirs(img_dir, exist_ok=True)

    updates: List[Tuple[int, str]] = []
    ocr_queue: List[Dict[str, Any]] = []
    breakdown: Dict[str, int] = {c: 0 for c in pfdb.VALID_ORG_CATEGORIES}

    try:
        for t in targets:
            org_id = int(t['org_id'])
            pdf_path = os.path.abspath(t['local_pdf_path'])
            if not is_valid_existing_pdf(pdf_path):
                continue

            key = str(org_id)
            if key in cache and 'category' in cache[key]:
                cat = cache[key]['category']
                updates.append((org_id, cat))
                breakdown[cat] = breakdown.get(cat, 0) + 1
                continue

            # テキスト層チェック
            txt = ''
            try:
                reader = PdfReader(pdf_path)
                if len(reader.pages) > 0:
                    txt = reader.pages[0].extract_text() or ''
            except Exception:
                txt = ''

            if len(txt.strip()) >= 60 and not is_garbled_scanner_text(txt):
                cat = classify_cover_page(txt)
                cache[key] = {'category': cat, 'method': 'text'}
                updates.append((org_id, cat))
                breakdown[cat] = breakdown.get(cat, 0) + 1
            else:
                png_path = os.path.join(img_dir, f'org_{org_id}.png')
                ocr_queue.append({'org_id': org_id, 'pdf': pdf_path, 'page_index': 0, 'png': png_path})

        if ocr_queue:
            print(f'[表紙OCR] 対象件数: {len(ocr_queue)} 団体 (解像度 1800px)', flush=True)
            for start in range(0, len(ocr_queue), chunk_size):
                chunk = ocr_queue[start:start + chunk_size]
                for old_f in os.listdir(img_dir):
                    try:
                        os.remove(os.path.join(img_dir, old_f))
                    except OSError:
                        pass
                _render_cover_pages_winrt(chunk, work_dir, size=1800)
                ocr_out = os.path.join(work_dir, f'cover_ocr_{start}.json')
                ocr_res = run_winrt_ocr_batch(img_dir, ocr_out, work_dir)
                chunk_updates: List[Tuple[int, str]] = []
                for m in chunk:
                    org_id = int(m['org_id'])
                    bname = os.path.basename(m['png'])
                    entry = ocr_res.get(bname)
                    if not entry:
                        continue
                    cat = classify_cover_page(
                        entry.get('text', ''),
                        words=entry.get('words'),
                        img_w=entry.get('img_w'),
                        img_h=entry.get('img_h'),
                        png_path=m['png'],
                    )
                    cache[str(org_id)] = {'category': cat, 'method': 'ocr'}
                    chunk_updates.append((org_id, cat))
                    updates.append((org_id, cat))
                    breakdown[cat] = breakdown.get(cat, 0) + 1
                pfdb.update_organization_categories(conn, chunk_updates)
                atomic_write_json(cache_path, cache)
                print(f'  進捗: {min(start + chunk_size, len(ocr_queue))}/{len(ocr_queue)}', flush=True)

        # テキスト層・キャッシュ分の DB 反映
        updated_cnt = pfdb.update_organization_categories(conn, updates)
        atomic_write_json(cache_path, cache)
        return {
            'total_targets': len(targets),
            'updated': updated_cnt,
            'ocr_newly_processed': len(ocr_queue),
            'breakdown': breakdown,
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='収支報告書 表紙OCRによる政治団体区分マスタ登録')
    parser.add_argument('--fiscal-year', default='R7', help='対象年度 (例: R7)')
    parser.add_argument('--scope', choices=['soumu', 'pref', 'all'], default='soumu', help='対象範囲')
    parser.add_argument('--limit', type=int, default=None, help='最大処理件数')
    parser.add_argument('--cache', default=DEFAULT_COVER_OCR_CACHE, help='表紙OCRキャッシュ JSON パス')
    parser.add_argument('--skip-db-export', action='store_true', help='公開DBエクスポートをスキップ')
    args = parser.parse_args()

    t0 = time.time()
    conn = pfdb.init_db(pfdb.DEFAULT_PRIVATE_DB_PATH, is_private=True)
    try:
        res = classify_organizations_from_covers(
            conn,
            fiscal_year=args.fiscal_year,
            scope=args.scope,
            limit=args.limit,
            cache_path=args.cache,
        )
    finally:
        conn.close()

    print(f'[完了] {json.dumps(res, ensure_ascii=False)} ({time.time() - t0:.1f}s)')
    if not args.skip_db_export:
        exp = pfdb.export_public_db(pfdb.DEFAULT_PRIVATE_DB_PATH, pfdb.DEFAULT_PUBLIC_DB_PATH)
        print(f'[公開DBエクスポート] {json.dumps(exp, ensure_ascii=False)}')


if __name__ == '__main__':
    main()
