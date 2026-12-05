# -*- coding: utf-8 -*-
"""
audit_existing_reports.py - Reports/2025 内既存ファイルの年度精査・仕分け・クリーンアップ

2025_download_list.csv に一致しない Reports/2025 内の既存ファイルについて:
1. 破損・無効 PDF 判定（%PDF- 非開始 / サイズ不足） -> 削除
2. pypdf テキスト抽出（非テキスト時は 1ページ目画像抽出 + WinRT OCR バッチ）で表紙年度と資料種別を判定
3. 過去年度（令和6年分以前など）の政治資金収支報告書 -> Reports/<YYYY>/<YYYY>_<ソース>_<団体名>.pdf へ移動（ディレクトリ自動作成）
4. 収支報告書以外（概要・要旨・手引・名簿・一覧・令和8年分等）-> 削除
5. 令和7年分収支報告書と判定されたもの -> 保持（重複/要確認ログ記録）
"""

import argparse
import csv
import json
import os
import re
import shutil
import sys
import unicodedata
from typing import Dict, List, Optional, Tuple

from PIL import Image
from pypdf import PdfReader

from download_seijishikin import is_valid_existing_pdf
from map_seijishikin_members import normalize_page0_image_pypdf, run_winrt_ocr_batch, run_winrt_render_batch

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
DEFAULT_REPORTS_ROOT = os.path.join(BASE_DIR, 'Reports')
DEFAULT_DIR_2025 = os.path.join(DEFAULT_REPORTS_ROOT, '2025')
DEFAULT_LIST_CSV = os.path.join(DEFAULT_REPORTS_ROOT, '2025_download_list.csv')
DEFAULT_AUDIT_CSV = os.path.join(DEFAULT_REPORTS_ROOT, 'audit_2025_log.csv')

NON_REPORT_FILENAME_KEYWORDS = [
    '概要', '要旨', '一覧', '名簿', '手引', '手引き', '記載例', '様式',
    'チェックリスト', 'お知らせ', '報道資料', '記者発表', '正誤表', '訂正一覧',
    '閲覧等請求書', '留意事項',
    'gaiyou', 'youshi', 'ichiran', 'meibo', 'tebiki', 'youshiki', 'kouhyou', 'kikinkoujo',
]

NON_REPORT_TEXT_KEYWORDS = [
    '収支報告書の概要', '収支報告書の要旨', '公表の要旨', '記載の手引', '作成の手引',
    '提出の手引', '政治団体の手引', '記載例', 'チェックリスト', '報道発表資料',
    '作成上の留意事項', '閲覧等請求書',
]


def _parse_era_num(tok: str) -> Optional[int]:
    if tok == '元':
        return 1
    if tok.isdigit():
        return int(tok)
    kmap = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
    if tok in kmap:
        return kmap[tok]
    return None


def detect_fiscal_year_from_text(text: str) -> Optional[int]:
    """
    テキスト（ファイル名または PDF 1ページ目本文）から「○年分」の対象西暦年を判定する。
    例: '令和7年分' / '令和七年分' -> 2025, '令和6年分' -> 2024, '令和元年分' -> 2019, '平成30年分' -> 2018
    提出日・公表日（例: 令和8年11月27日公表）との誤認を防ぐため「○年分」を最優先する。
    """
    norm = unicodedata.normalize('NFKC', text or '')
    compact = re.sub(r'\s+', '', norm)

    # 1. 「令和X年分」「平成X年分」「20XX年分」 (2026年=令和8年現在、令和9年以降はOCR誤読とみなす)
    m_r_bun = re.search(r'令和(\d+|元|[一二三四五六七八九十])年分', compact)
    if m_r_bun:
        n = _parse_era_num(m_r_bun.group(1))
        if n is not None and 1 <= n <= 8:
            return 2018 + n

    m_h_bun = re.search(r'平成(\d+|元)年分', compact)
    if m_h_bun:
        n = _parse_era_num(m_h_bun.group(1))
        if n is not None and 1 <= n <= 31:
            return 1988 + n

    m_w_bun = re.search(r'(20[12]\d)年分', compact)
    if m_w_bun:
        yr_w = int(m_w_bun.group(1))
        if 2012 <= yr_w <= 2026:
            return yr_w

    # 2. OCR で「分」が欠けた場合の補助パターン（「(令和X年定期公表)」など）
    m_r_teiki = re.search(r'令和(\d+|元|[一二三四五六七八九十])年(?:定期|解散|分)', compact)
    if m_r_teiki:
        n = _parse_era_num(m_r_teiki.group(1))
        if n is not None and 1 <= n <= 8:
            return 2018 + n

    # 3. 省略形 R6 / R7（ファイル名等で独立して出現する場合、R1..R8のみ）
    m_r_short = re.search(r'(?:^|[^a-zA-Z0-9])R0?([1-8])(?:$|[^0-9])', norm, re.IGNORECASE)
    if m_r_short:
        return 2018 + int(m_r_short.group(1))

    return None


def is_report_cover_text(text: str) -> bool:
    """1ページ目テキストが政治資金収支報告書（その1）表紙かどうかを判定する。"""
    compact = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))
    for bad in NON_REPORT_TEXT_KEYWORDS:
        if bad in compact:
            return False
    if '収支報告' in compact:
        return True
    if ('政治団体の名称' in compact or '主たる事務所の所在地' in compact) and (
        '会計責任者' in compact or '代表者の氏名' in compact or '政治団体の区分' in compact
    ):
        return True
    if '(その1)' in compact and ('政治団体の区分' in compact or '政治資金規正法' in compact or '政党の支部' in compact):
        return True
    if re.search(r'\(その\d+\)', compact) and any(
        k in compact for k in ('寄附の内訳', '収支の状況', '収入の状況', '支出の状況', '政党', '支部', '政治団体', '総括表', '資金管理')
    ):
        return True
    return False


def classify_unlisted_pdf(
    filename: str,
    is_valid_pdf: bool,
    page1_text: str,
) -> Tuple[str, Optional[int], str]:
    """
    未収録 PDF の処置を決定する:
      戻り値: (action, detected_year, reason)
      action: 'delete_corrupt' | 'delete_non_report' | 'keep_r7_unlisted' | 'move_past_year' | 'delete_non_r7'
    """
    if not is_valid_pdf:
        return 'delete_corrupt', None, '破損または無効なPDFファイル'

    fn_norm = unicodedata.normalize('NFKC', filename).lower()
    for kw in NON_REPORT_FILENAME_KEYWORDS:
        if kw.lower() in fn_norm:
            return 'delete_non_report', None, f'ファイル名が収支報告書以外({kw})'

    text_compact = re.sub(r'\s+', '', unicodedata.normalize('NFKC', page1_text or ''))
    for bad in NON_REPORT_TEXT_KEYWORDS:
        if bad in text_compact:
            return 'delete_non_report', None, f'1ページ目が収支報告書以外({bad})'

    # 1ページ目本文から対象年度判定 -> なければファイル名本体（先頭2025_除く）から判定
    year = detect_fiscal_year_from_text(page1_text)
    if year is None:
        fn_body = re.sub(r'^\d{4}_', '', filename)
        year = detect_fiscal_year_from_text(fn_body)

    is_cover = is_report_cover_text(page1_text)

    if year is not None and year < 2025:
        if is_cover or '収支報告' in fn_norm or text_compact == '':
            return 'move_past_year', year, f'過去年度({year}年相当)の収支報告書を年別フォルダへ退避'
        return 'delete_non_r7', year, f'令和7年分以外({year}年)のため削除'

    if year == 2025:
        if is_cover:
            return 'keep_r7_unlisted', 2025, '令和7年分の収支報告書表紙を確認（リスト外保持）'
        if not text_compact:
            return 'delete_non_r7', 2025, '1ページ目内容が判読不能のため除外'
        return 'delete_non_report', 2025, '1ページ目が収支報告書（その1）ではない'

    if year is not None and year > 2025:
        return 'delete_non_r7', year, f'対象年度外({year}年)の資料'

    # 年次が特定できない場合: 表紙でもなければ削除対象
    if not is_cover:
        return 'delete_non_r7', None, '令和7年分または過去年度の収支報告書と判定できない資料'
    return 'keep_r7_unlisted', None, '表紙判定あり（年度表記不明のため手動確認用に保持）'


def build_target_year_path(reports_root: str, year: int, filename: str) -> str:
    """2025_<source>_<name>.pdf の先頭年度を <year>_<source>_<name>.pdf へ変換し衝突回避する。"""
    year_dir = os.path.join(reports_root, str(year))
    os.makedirs(year_dir, exist_ok=True)
    if re.match(r'^\d{4}_', filename):
        base_name = f"{year}_{filename[5:]}"
    else:
        base_name = f"{year}_{filename}"

    candidate = os.path.join(year_dir, base_name)
    if not os.path.exists(candidate):
        return candidate
    stem, ext = os.path.splitext(base_name)
    idx = 2
    while True:
        cand2 = os.path.join(year_dir, f"{stem}_{idx}{ext}")
        if not os.path.exists(cand2):
            return cand2
        idx += 1


def _extract_page1_texts_with_ocr_fallback(targets: List[Tuple[str, str]], work_dir: str) -> Dict[str, str]:
    """
    [(filename, full_path), ...] に対し、pypdf で1ページ目テキストを取得。
    テキスト空または極端に短いスキャンPDFについては、単一画像時は pypdf 抽出、
    分割ストリップ画像（images != 1）や複雑PDF時は WinRT ページ全体レンダリング + WinRT OCR を実行する。
    """
    texts: Dict[str, str] = {}
    need_ocr: List[Tuple[str, str, bool]] = []

    for fn, full_path in targets:
        t = ''
        img_count = 0
        try:
            reader = PdfReader(full_path)
            if len(reader.pages) > 0:
                p0 = reader.pages[0]
                t = (p0.extract_text() or '').strip()
                try:
                    img_count = len(p0.images)
                except Exception:
                    img_count = 0
        except Exception:
            t = ''
            img_count = 0
        # 文字化け・空白だけのケースを除外し十分な日本語テキストがある場合のみ pypdf 採用
        cleaned = re.sub(r'\s+', '', t)
        if len(cleaned) >= 25 and re.search(r'[ぁ-んァ-ヶ一-龠]', cleaned):
            texts[fn] = t
        else:
            # 1ページが複数ストリップ分割画像の場合、pypdf 画像単体抽出では一部しか取れないため WinRT 全体描画へ回す
            need_ocr.append((fn, full_path, img_count == 1))

    if not need_ocr:
        return texts

    print(f"[OCR判定] テキスト層不足の {len(need_ocr)} 件に対し 1ページ目 WinRT OCR を実行中...")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    img_dir = os.path.join(work_dir, 'imgs')
    os.makedirs(img_dir, exist_ok=True)

    winrt_fallback = []
    for idx, (fn, full_path, use_single_img) in enumerate(need_ocr):
        out_png = os.path.join(img_dir, f'doc_{idx:05d}.png')
        im = None
        if use_single_img:
            try:
                im = normalize_page0_image_pypdf(full_path)
            except Exception:
                im = None
        if im is not None:
            # 表紙上部（年度・表題・団体名・区分）を中心に高速 OCR
            w, h = im.size
            crop = im.convert('RGB').crop((0, 0, w, min(h, int(h * 0.85))))
            crop.save(out_png)
        else:
            winrt_fallback.append((full_path, out_png))

    if winrt_fallback:
        print(f"[OCR判定] ページ全体レンダリング対象: {len(winrt_fallback)} 件")
        run_winrt_render_batch(winrt_fallback, work_dir)
        for _, out_png in winrt_fallback:
            if os.path.exists(out_png):
                try:
                    with Image.open(out_png) as rim:
                        w, h = rim.size
                        crop = rim.convert('RGB').crop((0, 0, w, min(h, int(h * 0.85))))
                        crop.save(out_png)
                except Exception:
                    pass

    ocr_json = os.path.join(work_dir, 'audit_ocr.json')
    ocr_res = run_winrt_ocr_batch(img_dir, ocr_json, work_dir)
    for idx, (fn, _, _) in enumerate(need_ocr):
        key = f'doc_{idx:05d}.png'
        entry = ocr_res.get(key) or {}
        texts[fn] = entry.get('text') or ''

    shutil.rmtree(work_dir, ignore_errors=True)
    return texts


def run_audit(
    dir_2025: str = DEFAULT_DIR_2025,
    list_csv: str = DEFAULT_LIST_CSV,
    reports_root: str = DEFAULT_REPORTS_ROOT,
    audit_csv: str = DEFAULT_AUDIT_CSV,
    apply_changes: bool = False,
) -> Dict:
    """2025_download_list.csv に含まれない Reports/2025 ファイルを監査し、移動・削除を行う。"""
    with open(list_csv, 'r', encoding='utf-8-sig') as f:
        listed_names = {r['保存ファイル名'] for r in csv.DictReader(f) if r.get('保存ファイル名')}

    disk_files = sorted(
        fn for fn in os.listdir(dir_2025)
        if not os.path.isdir(os.path.join(dir_2025, fn))
    )
    unlisted = [fn for fn in disk_files if fn not in listed_names]
    print(f"[監査対象] Disk={len(disk_files)} 件 / リスト内={len(listed_names)} 件 / リスト外={len(unlisted)} 件")

    valid_pdfs = []
    invalid_files = []
    for fn in unlisted:
        full_path = os.path.join(dir_2025, fn)
        if fn.lower().endswith('.pdf') and is_valid_existing_pdf(full_path):
            valid_pdfs.append((fn, full_path))
        else:
            invalid_files.append((fn, full_path))

    # 明らかにファイル名で非報告書とわかるもの以外は 1ページ目抽出を実行
    need_inspect = []
    skip_inspect = []
    for fn, full_path in valid_pdfs:
        fn_norm = unicodedata.normalize('NFKC', fn).lower()
        if any(kw.lower() in fn_norm for kw in NON_REPORT_FILENAME_KEYWORDS):
            skip_inspect.append((fn, full_path))
        else:
            need_inspect.append((fn, full_path))

    tmp_ocr_dir = os.path.join(reports_root, '_tmp_audit_ocr')
    texts_by_fn = _extract_page1_texts_with_ocr_fallback(need_inspect, tmp_ocr_dir)

    audit_rows: List[Dict[str, str]] = []
    counts: Dict[str, int] = {}

    for fn, full_path in invalid_files:
        action, yr, reason = classify_unlisted_pdf(fn, False, '')
        counts[action] = counts.get(action, 0) + 1
        dst = ''
        if apply_changes and os.path.exists(full_path):
            os.remove(full_path)
        audit_rows.append({
            'filename': fn,
            'action': action,
            'detected_year': '',
            'dest_path': dst,
            'reason': reason,
            'applied': str(apply_changes),
        })

    for fn, full_path in skip_inspect + need_inspect:
        p1_text = texts_by_fn.get(fn, '')
        action, yr, reason = classify_unlisted_pdf(fn, True, p1_text)
        counts[action] = counts.get(action, 0) + 1
        dst = ''
        if action == 'move_past_year' and yr is not None:
            dst = build_target_year_path(reports_root, yr, fn) if apply_changes else os.path.join(reports_root, str(yr), fn)
            if apply_changes and os.path.exists(full_path):
                shutil.move(full_path, dst)
        elif action in ('delete_non_report', 'delete_non_r7'):
            if apply_changes and os.path.exists(full_path):
                os.remove(full_path)

        audit_rows.append({
            'filename': fn,
            'action': action,
            'detected_year': '' if yr is None else str(yr),
            'dest_path': dst,
            'reason': reason,
            'applied': str(apply_changes),
        })

    tmp_csv = audit_csv + '.tmp'
    with open(tmp_csv, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['filename', 'action', 'detected_year', 'dest_path', 'reason', 'applied'])
        writer.writeheader()
        writer.writerows(audit_rows)
    os.replace(tmp_csv, audit_csv)

    print(f"[監査完了] mode={'APPLY' if apply_changes else 'DRY-RUN'} / 内訳: {json.dumps(counts, ensure_ascii=False)}")
    print(f"[ログ出力] {audit_csv}")
    return {'unlisted_count': len(unlisted), 'counts': counts, 'audit_csv': audit_csv}


def main():
    parser = argparse.ArgumentParser(description='Reports/2025 既存ファイルの年度精査・移動・削除')
    parser.add_argument('--dir-2025', default=DEFAULT_DIR_2025, help='2025 ディレクトリ')
    parser.add_argument('--list-csv', default=DEFAULT_LIST_CSV, help='2025_download_list.csv パス')
    parser.add_argument('--reports-root', default=DEFAULT_REPORTS_ROOT, help='Reports ルートディレクトリ')
    parser.add_argument('--audit-csv', default=DEFAULT_AUDIT_CSV, help='監査ログ CSV パス')
    parser.add_argument('--apply', action='store_true', help='実際に過去年度への移動と不要ファイルの削除を実行する')
    args = parser.parse_args()

    run_audit(
        dir_2025=args.dir_2025,
        list_csv=args.list_csv,
        reports_root=args.reports_root,
        audit_csv=args.audit_csv,
        apply_changes=args.apply,
    )


if __name__ == '__main__':
    main()
