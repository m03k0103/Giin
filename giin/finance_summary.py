# -*- coding: utf-8 -*-
"""
extract_seijishikin_finance.py - 政治資金収支報告書 PDF 2ページ目（「収支の総括表」）OCR 抽出・検算モジュール

seijishikin_member_map.json 内で国会議員 ID と紐づけられた PDF（計 441 件）について、
原則 2 ページ目（見つからない場合は 3 ページ目へ自動フォールバック）の「1 収支の総括表」を
画像抽出＋WinRT OCR で読み取り、以下 5 項目を抽出・会計恒等式で検算する。
  - income_total        : 収入総額
  - carried_over_prev   : 前年からの繰越額
  - income_current_year : 本年の収入額（令和6年収入額）
  - expenditure_total   : 支出総額（令和6年支出額）
  - carried_over_next   : 翌年への繰越額

検算後、seijishikin_member_map.json / seijishikin_member_map.csv を更新し、
フロントエンド参照用の seijishikin_summary.js をアトミックに生成する。
"""

import argparse
import csv
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypdf import PdfReader

from giin.soumu_crawler import is_valid_existing_pdf
from giin.member_mapper import (
    DEFAULT_OUT_CSV,
    DEFAULT_OUT_JSON,
    DEFAULT_REPORTS_DIR,
    remove_horizontal_lines_np,
    run_winrt_ocr_batch,
)
from giin.member_name_db import atomic_write_json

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

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FINANCE_CACHE = os.path.join(DEFAULT_REPORTS_DIR, 'finance_ocr_cache.json')
DEFAULT_SUMMARY_JS = os.path.join(BASE_DIR, 'seijishikin_summary.js')
DEFAULT_OVERRIDES_DIR = os.path.join(BASE_DIR, 'seijishikin_overrides')

PS_RENDER_PAGE_SCRIPT = r"""
param(
    [Parameter(Mandatory=$true)][string]$ManifestJson
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
$asAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Pdf.PdfPageRenderOptions, Windows.Data.Pdf, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null

$items = Get-Content -Path $ManifestJson -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($item in $items) {
    $stream = $null
    try {
        $sf = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($item.pdf)) ([Windows.Storage.StorageFile])
        $pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($sf)) ([Windows.Data.Pdf.PdfDocument])
        $pageIdx = [uint32]$item.page_index
        if ($pageIdx -ge $pdf.PageCount) {
            Write-Warning ("Page index out of range: " + $item.pdf + " idx=" + $pageIdx)
            continue
        }
        $page = $pdf.GetPage($pageIdx)
        $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
        $opts = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
        if ($page.Size.Height -gt $page.Size.Width) {
            $opts.DestinationHeight = 3510
        } else {
            $opts.DestinationWidth = 3510
        }
        $act = $asAction.Invoke($null, @($page.RenderToStreamAsync($stream, $opts)))
        $act.Wait(-1) | Out-Null
        $stream.Seek(0)
        $reader = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
        $fs = [System.IO.File]::Create($item.png)
        try {
            $reader.CopyTo($fs)
        } finally {
            $fs.Close()
        }
    }
    catch {
        Write-Warning ("Render failed for " + $item.pdf + ": " + $_.Exception.Message)
    }
    finally {
        if ($stream) { $stream.Dispose() }
    }
}
"""


def _load_anchor_font(size=28):
    """帯画像のラベル用フォントを読み込む。"""
    for fp in (r'C:\Windows\Fonts\msgothic.ttc', r'C:\Windows\Fonts\meiryo.ttc'):
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def remove_vertical_lines_np(gray_img, dark_thresh=165, min_run_ratio=0.30):
    """NumPy を用いて長い垂直黒罫線を白(255)へ除去する。"""
    arr = np.array(gray_img, dtype=np.uint8, copy=True)
    h, w = arr.shape
    min_run = max(15, int(h * min_run_ratio))
    dark = arr < dark_thresh
    col_counts = dark.sum(axis=0)
    cand_cols = np.where(col_counts >= min_run)[0]
    for x in cand_cols:
        col = dark[:, x]
        padded = np.empty(h + 2, dtype=np.uint8)
        padded[0] = 0
        padded[1:-1] = col
        padded[-1] = 0
        diffs = np.diff(padded.astype(np.int8))
        starts = np.where(diffs == 1)[0]
        ends = np.where(diffs == -1)[0]
        for s, e in zip(starts, ends):
            if (e - s) >= min_run:
                arr[s:e, x] = 255
    return Image.fromarray(arr, mode='L')


def load_pdf_page_image_pypdf(pdf_path, page_index=1):
    """
    pypdf で単一画像ページの画像を取り出し、rotation を適用して返す。
    複数画像ページ・JBIG2等で失敗する場合は None を返す。
    """
    reader = PdfReader(pdf_path)
    if page_index >= len(reader.pages):
        return None
    page = reader.pages[page_index]
    rot = page.rotation or 0
    try:
        imgs = list(page.images)
    except Exception:
        return None
    if len(imgs) != 1:
        return None
    im = Image.open(io.BytesIO(imgs[0].data))
    if rot:
        im = im.rotate(-rot, expand=True)
    return im


def run_winrt_render_pages_batch(items, tmp_dir):
    """
    items: list of {'pdf': abs_pdf_path, 'page_index': int, 'png': abs_png_path}
    Windows.Data.Pdf を用いて指定ページを一括 PNG 化する。
    """
    if not items:
        return
    manifest_path = os.path.join(tmp_dir, '_render_page_manifest.json')
    ps_path = os.path.join(tmp_dir, '_render_page.ps1')
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False)
    with open(ps_path, 'w', encoding='utf-8') as f:
        f.write(PS_RENDER_PAGE_SCRIPT)
    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps_path, '-ManifestJson', manifest_path],
        check=True,
    )


def _cluster_indices(indices, max_gap=8):
    """隣接するピクセルインデックスをクラスタリングして中央値を返す。"""
    clusters = []
    for idx in indices:
        idx_i = int(idx)
        if not clusters or idx_i - clusters[-1][-1] > max_gap:
            clusters.append([idx_i])
        else:
            clusters[-1].append(idx_i)
    return [sum(c) // len(c) for c in clusters]


def estimate_skew_angle(gray_arr):
    """
    水平長線を含む領域からスキャン傾き角（度, -4.0〜+4.0）を推定する。
    左半分と右半分の行投影最大位置の差ではなく、微小角度スイープで水平線シャープネスを最大化する。
    """
    h, w = gray_arr.shape
    if h < 100 or w < 200:
        return 0.0
    # 高速化のため縮小して水平投影スコア（上位行和）を最大化
    small_w = 800
    sc = small_w / float(w)
    small_h = max(40, int(h * sc))
    im_s = Image.fromarray(gray_arr, mode='L').resize((small_w, small_h), Image.Resampling.BILINEAR)
    base_arr = np.array(im_s, dtype=np.uint8)
    best_ang = 0.0
    best_score = -1.0
    # まず粗探索 (-2.5°..+2.5° step 0.25°)、0.0°を優先
    for ang_100 in range(-250, 251, 25):
        ang = ang_100 / 100.0
        if abs(ang) < 1e-6:
            rot_arr = base_arr
        else:
            rot_im = im_s.rotate(ang, resample=Image.Resampling.BILINEAR, fillcolor=255)
            rot_arr = np.array(rot_im, dtype=np.uint8)
        row_dark = (rot_arr < 170).sum(axis=1)
        # 上位6行の投影密度合計（傾きが0なら長い罫線行が鋭く高い値になる）
        top_k = np.sort(row_dark)[-8:].sum()
        if abs(ang) < 1e-6:
            top_k += 5  # 0度優先の微小バイアス
        if top_k > best_score:
            best_score = float(top_k)
            best_ang = ang
    if abs(best_ang) < 0.20:
        return 0.0
    return best_ang


def _band_line_positions(dark_bool, axis, band_size=9, min_ratio=0.45, max_gap=10):
    """
    微小な残存傾きがあっても水平/垂直線を拾えるよう、band_size ピクセル幅の
    OR スライディングバンドで黒画素割合 > min_ratio の位置を検出する。
    """
    h, w = dark_bool.shape
    if axis == 1:
        # 水平線検出: 高さを band_size ごと (1px ストライド OR は累積ではなくブロック投影+スライディング)
        # 高速化: 行ごとに 2px 刻み等で 9px バンド OR
        band_hits = np.zeros(h, dtype=bool)
        half = band_size // 2
        for y in range(half, h - half):
            band = dark_bool[y - half:y + half + 1, :].any(axis=0)
            if (band.sum() / float(max(1, w))) > min_ratio:
                band_hits[y] = True
        return _cluster_indices(np.where(band_hits)[0], max_gap=max_gap)
    else:
        band_hits = np.zeros(w, dtype=bool)
        half = band_size // 2
        for x in range(half, w - half):
            band = dark_bool[:, x - half:x + half + 1].any(axis=1)
            if (band.sum() / float(max(1, h))) > min_ratio:
                band_hits[x] = True
        return _cluster_indices(np.where(band_hits)[0], max_gap=max_gap)


def _remove_digit_grid_dividers_and_count(top_crop, h_lines, x_left, x_right, dark_thresh=170):
    """
    金額欄内の桁区切り縦破線・縦マス目線を検出し、明確なマス目様式（4本以上検出）の場合のみ
    白消ししてコピーと検出本数を返す。通常の帳票で数字の '1' 等を誤消去しないためのガード付き。
    """
    arr = np.array(top_crop, dtype=np.uint8, copy=True)
    ty0, ty1 = h_lines[0], h_lines[-1]
    th_tbl = max(1, ty1 - ty0)
    dark = arr < dark_thresh
    span_w = max(1, x_right - x_left)

    col_ratio = dark[ty0:ty1, x_left:x_right].sum(axis=0) / float(th_tbl)
    border_rows = []
    for k in range(5):
        r0, r1 = h_lines[k], h_lines[k + 1]
        border_rows.extend(range(min(arr.shape[0] - 1, r0 + 5), min(arr.shape[0], r0 + 13)))
        border_rows.extend(range(max(0, r1 - 12), max(0, r1 - 4)))
    border_dark = dark[border_rows, x_left:x_right].mean(axis=0) if border_rows else np.zeros(span_w)

    # 全高の 28% 以上黒 かつ セル境界余白帯の 30% 以上黒 な列のみマス目区切り線候補とする
    cand_dx = np.where((col_ratio > 0.28) & (border_dark > 0.30))[0]
    clusters = _cluster_indices(cand_dx, max_gap=6)
    if len(clusters) < 4:
        return top_crop, 0

    for dx in clusters:
        x = x_left + int(dx)
        arr[ty0:ty1, max(x_left, x - 3):min(x_right, x + 4)] = 255
    return Image.fromarray(arr, mode='L'), len(clusters)


def _compact_digit_grid_cell(cell_img, dark_thresh=180, max_white_gap=14, keep_gap=6):
    """
    マス目様式で1桁ずつ離れて印字されたセルに対し、連続した白い縦帯(> max_white_gap px)を
    keep_gap px に詰めて、WinRT OCR が連続数値として認識しやすいように整形する。
    """
    arr = np.array(cell_img, dtype=np.uint8)
    ch, cw = arr.shape
    if ch < 8 or cw < 20:
        return cell_img
    has_ink = (arr[2:ch - 2, :] < dark_thresh).sum(axis=0) >= 1
    xs = np.where(has_ink)[0]
    if len(xs) == 0:
        return cell_img

    # 空白区間を検出し、長い空白を keep_gap に圧縮したセグメントリストを構築
    first_x = max(0, int(xs[0]) - 8)
    last_x = min(cw, int(xs[-1]) + 8)
    sub = arr[:, first_x:last_x]
    sub_ink = (sub[2:ch - 2, :] < dark_thresh).sum(axis=0) >= 1

    out_cols = []
    w_run = 0
    for col_idx in range(sub.shape[1]):
        if sub_ink[col_idx]:
            if w_run > max_white_gap:
                # 直前の長い白区間を keep_gap に置き換える
                del out_cols[-(w_run - keep_gap):]
            w_run = 0
        else:
            w_run += 1
        out_cols.append(sub[:, col_idx:col_idx + 1])

    if not out_cols:
        return cell_img
    compacted = np.hstack(out_cols)
    # 左右に最小限余白
    pad = np.full((ch, 16), 255, dtype=np.uint8)
    return Image.fromarray(np.hstack([pad, compacted, pad]), mode='L')


def extract_summary_table_cells(im, y_start_ratio=0.03, y_end_ratio=0.48, dark_thresh=165):
    """
    ページ画像上部から傾き補正を行った上で「1 収支の総括表」の水平罫線6本・金額列縦線を検出し、
    5行分のセル画像リストと検出メタデータを返す。検出できなければ None。
    """
    w, h = im.size
    im_l = im.convert('L')
    y0 = int(h * y_start_ratio)
    y1 = int(h * y_end_ratio)
    top = im_l.crop((0, y0, w, y1))
    arr = np.array(top, dtype=np.uint8)

    # スキャン傾きを自動補正（±2.5度）
    skew_ang = estimate_skew_angle(arr)
    if abs(skew_ang) >= 0.20:
        top = top.rotate(skew_ang, resample=Image.Resampling.BICUBIC, fillcolor=255)
        arr = np.array(top, dtype=np.uint8)

    th, tw = arr.shape
    dark = arr < dark_thresh

    # まず通常行投影を試み、6本揃わなければバンド投影（9px）にフォールバック
    row_ratio = dark.sum(axis=1) / float(max(1, tw))
    line_ys = np.where(row_ratio > 0.45)[0]
    h_lines = _cluster_indices(line_ys, max_gap=max(8, int(th * 0.012)))
    if len(h_lines) < 6:
        h_lines = _band_line_positions(dark, axis=1, band_size=9, min_ratio=0.45, max_gap=max(10, int(th * 0.014)))

    best_6 = None
    best_score = 1e9
    if len(h_lines) >= 6:
        for i in range(len(h_lines) - 5):
            seg = h_lines[i:i + 6]
            if seg[0] > th * 0.65:
                continue
            diffs = [seg[k + 1] - seg[k] for k in range(5)]
            if min(diffs) < th * 0.035 or max(diffs) > th * 0.26:
                continue
            mean_d = sum(diffs) / 5.0
            score = sum((d - mean_d) ** 2 for d in diffs) / (mean_d ** 2 + 1.0)
            if score > 0.35:
                continue
            # 上部に位置する「1 収支の総括表」を下部の別表(寄附内訳等)より優先するペナルティ
            adj_score = score + (seg[0] / float(max(1, th))) * 0.50
            if adj_score < best_score:
                best_score = adj_score
                best_6 = seg

    # 点線内部線フォールバック（上下の外枠実線2本のみ検出できる様式向け）
    if best_6 is None and len(h_lines) >= 2:
        for i in range(len(h_lines) - 1):
            y_top = h_lines[i]
            if y_top > th * 0.55:
                continue
            for j in range(i + 1, len(h_lines)):
                span = h_lines[j] - y_top
                if th * 0.18 <= span <= th * 0.72:
                    # 最初の妥当な外枠ペアを採用し5等分する
                    best_6 = [y_top + int(round(span * k / 5.0)) for k in range(6)]
                    break
            if best_6 is not None:
                break

    if best_6 is None:
        return None

    ty0, ty1 = best_6[0], best_6[-1]
    tbl_dark = dark[ty0:ty1 + 1, :]
    col_ratio = tbl_dark.sum(axis=0) / float(max(1, ty1 - ty0))
    v_xs = np.where(col_ratio > 0.55)[0]
    v_lines = _cluster_indices(v_xs, max_gap=max(6, int(w * 0.004)))
    if len([x for x in v_lines if x > w * 0.45]) < 2:
        v_lines = _band_line_positions(tbl_dark, axis=0, band_size=7, min_ratio=0.55, max_gap=max(8, int(w * 0.005)))

    right_cands = [x for x in v_lines if x > w * 0.80]
    if not right_cands:
        right_cands = [x for x in v_lines if x > w * 0.72]
    x_right = right_cands[-1] - 6 if right_cands else int(w * 0.94)
    # マス目様式内の桁区切り線 (x > 0.72*w) を x_left と誤認しないよう上限を制限
    mid_upper = min(w * 0.72, x_right - w * 0.15)
    mid_cands = [x for x in v_lines if w * 0.42 < x < mid_upper]
    x_left = max(0, mid_cands[-1] - 4) if mid_cands else int(w * 0.65)
    if x_right <= x_left + 20:
        x_left, x_right = int(w * 0.65), int(w * 0.94)

    top_no_grid, divider_count = _remove_digit_grid_dividers_and_count(top, best_6, x_left, x_right)
    is_digit_grid = divider_count >= 3

    cells = []
    for k in range(5):
        ry0 = max(0, best_6[k] + 5)
        ry1 = min(th, best_6[k + 1] - 5)
        if ry1 <= ry0 + 6:
            ry0, ry1 = best_6[k], best_6[k + 1]
        cell = top_no_grid.crop((x_left, ry0, x_right, ry1))
        cell = remove_horizontal_lines_np(cell, dark_thresh=165, min_run_ratio=0.30)
        cell = remove_vertical_lines_np(cell, dark_thresh=165, min_run_ratio=0.72)
        if is_digit_grid:
            cell = _compact_digit_grid_cell(cell)
        cells.append(cell)

    return {
        'cells': cells,
        'top_crop': top,
        'h_lines': best_6,
        'x_range': (x_left, x_right),
        'page_size': (w, h),
        'skew_angle': skew_ang,
        'is_digit_grid': is_digit_grid,
    }


def _find_cell_ink_right_and_count(cell_img, dark_thresh=175):
    """
    セル内（全幅保持のまま）で文字インクが存在するか、および最右端 X 位置を返す。
    先頭桁が切れるのを防ぐため左右トリムには使わず、右アンカー「円」の配置座標決定のみに用いる。
    """
    arr = np.array(cell_img, dtype=np.uint8)
    ch, cw = arr.shape
    if ch < 6 or cw < 6:
        return None
    inner = arr[3:ch - 3, 3:cw - 3] < dark_thresh
    dark_count = int(inner.sum())
    if dark_count < 10:
        return None
    col_sum = inner.sum(axis=0)
    valid_xs = np.where(col_sum >= 1)[0]
    if len(valid_xs) == 0:
        return None
    right_x = min(cw, int(valid_xs[-1]) + 3)
    return right_x, dark_count


def build_anchored_strip_image(cells, target_h=44, font=None, gap_y=110, include_yen_anchor=True, yen_gap=32):
    """
    5行分のセル画像を LANCZOS リサイズ（全幅保持・切り欠きゼロ）し、
    左固定アンカー「第n行:」および任意の右アンカー「円」を添えて十分な行間 gap_y の 1 枚画像へ合成する。
    """
    if font is None:
        font = _load_anchor_font(28)

    resized_cells = []
    ink_rights = []
    blank_flags = []
    for cell in cells:
        info = _find_cell_ink_right_and_count(cell)
        sc = target_h / float(max(1, cell.height))
        new_w = max(10, int(round(cell.width * sc)))
        resized = cell.resize((new_w, target_h), Image.Resampling.LANCZOS)
        resized_cells.append(resized)
        if info is None:
            blank_flags.append(True)
            ink_rights.append(new_w)
        else:
            right_x, _dc = info
            blank_flags.append(False)
            ink_rights.append(min(new_w, max(10, int(round(right_x * sc)))))

    max_cell_w = max((rc.width for rc in resized_cells), default=300)
    left_label_area = 150
    right_anchor_area = 115 if include_yen_anchor else 40
    pad_x = 30
    canvas_w = pad_x * 2 + left_label_area + max_cell_w + right_anchor_area
    canvas_h = 70 + 5 * (target_h + gap_y)

    canvas = Image.new('L', (canvas_w, canvas_h), 255)
    draw = ImageDraw.Draw(canvas)
    row_y_ranges = []

    y_cur = 70
    cell_base_x = pad_x + left_label_area
    cell_x_starts = []
    cell_x_ends = []
    for idx in range(5):
        rc = resized_cells[idx]
        row_y_ranges.append((y_cur - gap_y // 3, y_cur + target_h + gap_y // 3))
        draw.text((pad_x, y_cur + max(0, (target_h - 28) // 2)), f"第{idx + 1}行:", fill=0, font=font)
        x_paste = cell_base_x + (max_cell_w - rc.width)
        canvas.paste(rc, (x_paste, y_cur))
        cell_x_starts.append(x_paste - 6)
        if include_yen_anchor and not blank_flags[idx]:
            # セル内文字の最右端から十分(yen_gap=32px)離して「円」を配置（「00」との癒着を防止）
            yen_x = x_paste + ink_rights[idx] + yen_gap
            draw.text((yen_x, y_cur + max(0, (target_h - 28) // 2)), "円", fill=0, font=font)
            cell_x_ends.append(yen_x - 8)
        else:
            cell_x_ends.append(x_paste + rc.width + 12)
        y_cur += target_h + gap_y

    return canvas, {
        'row_y_ranges': row_y_ranges,
        'blank_flags': blank_flags,
        'cell_x_starts': cell_x_starts,
        'cell_x_ends': cell_x_ends,
        'anchor_x_min': cell_base_x - 10,
    }


def normalize_ocr_number_token(raw_text):
    """
    OCR 抽出文字列（1行分の金額欄テキスト）を整数へ変換する。
    ハイフン・ダッシュ等（0相当記号）の場合は 0、解析不能時は None を返す。
    """
    if raw_text is None:
        return None
    s = str(raw_text).strip()
    if not s:
        return None

    # 全角→半角
    trans = str.maketrans('０１２３４５６７８９，．－―ー−〇', '0123456789,.----0')
    s = s.translate(trans)
    # アンカー文字・通貨記号を除去
    s = re.sub(r'第\s*[1-5]?\s*行\s*[:：]?', '', s)
    s = re.sub(r'項目\s*[1-5]?', '', s)
    s = re.sub(r'[円¥￥\s\u3000]', '', s)
    if not s:
        return None

    # ハイフン・ダッシュのみ（0相当）
    if re.fullmatch(r'[-‐–—―ｰ]+', s):
        return 0

    # カンマ3桁区切り整合チェック（先頭欠落 ',380,000' や桁抜け '26,79,508' を拒否）
    comma_norm = re.sub(r'[\.・\'`]', '', s).replace('、', ',')
    if ',' in comma_norm:
        c_parts = comma_norm.split(',')
        if not c_parts[0] or any((not p or len(p) % 3 != 0) for p in c_parts[1:]):
            return None

    # カンマ・句読点ノイズを除去
    cleaned = re.sub(r'[,、\.・\'`]', '', s)
    if re.fullmatch(r'\d+', cleaned):
        return int(cleaned)

    # 軽微な英字誤読（O/o -> 0, I/l/| -> 1）に限定した安全変換
    safe_char_map = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'l': '1', '|': '1'})
    cleaned2 = cleaned.translate(safe_char_map)
    if re.fullmatch(r'\d+', cleaned2):
        return int(cleaned2)

    return None


def parse_strip_ocr_words(words, strip_meta):
    """
    帯画像の OCR 単語リストを row_y_ranges および座標領域に基づいて5行へ割り振り、
    金額リスト [v0..v4] を抽出する。
    """
    row_ranges = strip_meta['row_y_ranges']
    blank_flags = strip_meta['blank_flags']
    blank_count = sum(1 for b in blank_flags if b)
    row_tokens = [[] for _ in range(5)]

    for wd in (words or []):
        t = (wd.get('t') or '').strip()
        if not t:
            continue
        yc = wd['y'] + wd['h'] / 2.0
        xc = wd['x'] + wd['w'] / 2.0
        matched_row = None
        for idx, (y0, y1) in enumerate(row_ranges):
            if y0 <= yc <= y1:
                matched_row = idx
                break
        if matched_row is None:
            continue

        if strip_meta.get('cell_x_starts') and xc < strip_meta['cell_x_starts'][matched_row]:
            continue
        if strip_meta.get('cell_x_ends') and xc > strip_meta['cell_x_ends'][matched_row]:
            continue
        if re.fullmatch(r'第|行|[:：]|項目|円', t):
            continue
        row_tokens[matched_row].append((wd['x'], t))

    values = []
    raw_texts = []
    for idx in range(5):
        if blank_flags[idx]:
            # 3行以上が空欄の場合は別表（備考欄等）の誤検出を防止するため 0 とみなさない
            values.append(None if blank_count >= 3 else 0)
            raw_texts.append('[blank]')
            continue
        row_tokens[idx].sort(key=lambda item: item[0])
        joined = ''.join(tok for _x, tok in row_tokens[idx])
        joined = re.sub(r'^第[1-5]?行[:：]?', '', joined)
        joined = re.sub(r'円$', '', joined)
        raw_texts.append(joined)
        values.append(normalize_ocr_number_token(joined))

    return values, raw_texts


def parse_full_table_fallback_ocr(words, img_w, img_h):
    """
    罫線検出できなかった場合などのフォールバック：
    表全体画像 OCR 単語から左列ラベル（「収入総額」「前年」「本年」「支出総額」「翌年」）の
    Y 座標を特定し、同一行右側の数値を抽出する。
    """
    if not words:
        return [None] * 5, [''] * 5

    norm_words = [
        {
            't': (w.get('t') or '').strip(),
            'xc': (w['x'] + w['w'] / 2.0) / max(1, img_w),
            'yc': (w['y'] + w['h'] / 2.0) / max(1, img_h),
            'x0': w['x'] / max(1, img_w),
        }
        for w in words
        if (w.get('t') or '').strip()
    ]

    # 視覚行にまとめる
    norm_words.sort(key=lambda w: (w['yc'], w['x0']))
    rows = []
    for w in norm_words:
        if not rows or abs(w['yc'] - rows[-1]['yc']) > 0.025:
            rows.append({'yc': w['yc'], 'words': [w]})
        else:
            rows[-1]['words'].append(w)

    row_patterns = [
        re.compile(r'収\s*入\s*総\s*額'),
        re.compile(r'前\s*年'),
        re.compile(r'本\s*年'),
        re.compile(r'支\s*出\s*総\s*額'),
        re.compile(r'翌\s*年'),
    ]

    values = [None] * 5
    raw_texts = [''] * 5
    for r in rows:
        r['words'].sort(key=lambda w: w['x0'])
        left_text = ''.join(w['t'] for w in r['words'] if w['xc'] < 0.62)
        right_text = ''.join(w['t'] for w in r['words'] if w['xc'] >= 0.58)
        for idx, pat in enumerate(row_patterns):
            if values[idx] is None and pat.search(left_text):
                raw_texts[idx] = right_text
                values[idx] = normalize_ocr_number_token(right_text)
                break

    return values, raw_texts


def verify_and_finalize_finance(values, blank_flags=None):
    """
    5項目の金額 [収入総額, 前年繰越, 本年収入, 支出総額, 翌年繰越] に対し、
    2つの会計恒等式で検算する:
      eq1: income_total == carried_over_prev + income_current_year
      eq2: income_total - expenditure_total == carried_over_next

    戻り値: dict
      - verified: 'exact' | 'exact_zero_inferred' | 'computed_from_verified_4' | 'partial' | 'unverified'
      - values: 確定後5要素リスト
    """
    vals = list(values) if values else [None] * 5
    while len(vals) < 5:
        vals.append(None)

    def _check_all(v):
        if any(x is None for x in v):
            return False
        eq1 = (v[0] == v[1] + v[2])
        eq2 = (v[0] - v[3] == v[4])
        return eq1 and eq2

    if _check_all(vals):
        # すべて 0 円かつ 3行以上が [blank] の場合は別表備考欄等の誤検出を防止するため unverified とする
        if all(x == 0 for x in vals) and blank_flags and sum(1 for b in blank_flags if b) >= 3:
            return {
                'income_total': vals[0],
                'carried_over_prev': vals[1],
                'income_current_year': vals[2],
                'expenditure_total': vals[3],
                'carried_over_next': vals[4],
                'verified': 'unverified',
            }
        return {
            'income_total': vals[0],
            'carried_over_prev': vals[1],
            'income_current_year': vals[2],
            'expenditure_total': vals[3],
            'carried_over_next': vals[4],
            'verified': 'exact',
        }

    # 5項目中4つが判明しており、残り1つが未読取の場合の安全チェック:
    # 欠損項目が 0 かつ他に正の金額(>0)が存在する場合のみ 'exact_zero_inferred' として確定し、
    # 非ゼロ逆算や all-0 推論は偽数値混入を防ぐため 'partial' とする。
    none_indices = [i for i, x in enumerate(vals) if x is None]
    if len(none_indices) == 1:
        miss = none_indices[0]
        candidate = None
        other_ok = False
        if miss == 0:
            c1 = vals[1] + vals[2]
            c2 = vals[3] + vals[4]
            if c1 == c2 and c1 >= 0:
                candidate = c1
                other_ok = True
        elif miss == 1:
            candidate = vals[0] - vals[2]
            other_ok = (vals[0] - vals[3] == vals[4]) and candidate >= 0
        elif miss == 2:
            candidate = vals[0] - vals[1]
            other_ok = (vals[0] - vals[3] == vals[4]) and candidate >= 0
        elif miss == 3:
            candidate = vals[0] - vals[4]
            other_ok = (vals[0] == vals[1] + vals[2]) and candidate >= 0
        elif miss == 4:
            candidate = vals[0] - vals[3]
            other_ok = (vals[0] == vals[1] + vals[2]) and candidate >= 0

        has_positive_other = any(v is not None and v > 0 for idx, v in enumerate(vals) if idx != miss)
        if other_ok and candidate == 0 and has_positive_other:
            vals[miss] = 0
            return {
                'income_total': vals[0],
                'carried_over_prev': vals[1],
                'income_current_year': vals[2],
                'expenditure_total': vals[3],
                'carried_over_next': vals[4],
                'verified': 'exact_zero_inferred',
            }

    # 部分一致チェック（片方の恒等式のみ成立など）
    eq1_ok = (vals[0] is not None and vals[1] is not None and vals[2] is not None and vals[0] == vals[1] + vals[2])
    eq2_ok = (vals[0] is not None and vals[3] is not None and vals[4] is not None and vals[0] - vals[3] == vals[4])
    if eq1_ok or eq2_ok:
        status = 'partial'
    else:
        status = 'unverified'

    return {
        'income_total': vals[0],
        'carried_over_prev': vals[1],
        'income_current_year': vals[2],
        'expenditure_total': vals[3],
        'carried_over_next': vals[4],
        'verified': status,
    }


def combine_variant_candidates(candidate_value_lists):
    """
    同一ページに対する複数 OCR バリアント（通常縮小 / 別スケール / MinFilter / 全表）の結果リストを受け取り、
    行ごとの候補直積（最大 256 通り）を検査して両会計恒等式を満たす組合せがあれば 'exact_cross_variant' として返す。
    """
    if not candidate_value_lists or len(candidate_value_lists) < 2:
        return None

    per_row = []
    for row_idx in range(5):
        uniq = []
        seen = set()
        for vals in candidate_value_lists:
            if row_idx >= len(vals):
                continue
            v = vals[row_idx]
            if v is not None and v not in seen:
                seen.add(v)
                uniq.append(v)
        per_row.append(uniq if uniq else [None])

    # 直積サイズを上限 256 に抑える
    while True:
        prod_sz = 1
        for lst in per_row:
            prod_sz *= len(lst)
        if prod_sz <= 256:
            break
        max_i = max(range(5), key=lambda i: len(per_row[i]))
        per_row[max_i].pop()

    has_positive_evidence = any(any(x is not None and x > 0 for x in row) for row in per_row)

    best_computed = None
    for combo in itertools.product(*per_row):
        if any(x is None for x in combo):
            res = verify_and_finalize_finance(list(combo))
            if res['verified'] in ('exact_zero_inferred', 'computed_from_verified_4'):
                if has_positive_evidence and all(res[k] == 0 for k in ('income_total', 'carried_over_prev', 'income_current_year', 'expenditure_total', 'carried_over_next')):
                    continue
                if best_computed is None:
                    best_computed = res
            continue
        if has_positive_evidence and all(x == 0 for x in combo):
            continue
        if combo[0] == combo[1] + combo[2] and combo[0] - combo[3] == combo[4]:
            return {
                'income_total': combo[0],
                'carried_over_prev': combo[1],
                'income_current_year': combo[2],
                'expenditure_total': combo[3],
                'carried_over_next': combo[4],
                'verified': 'exact_cross_variant',
            }

    return best_computed


def _atomic_write_text(filepath, text):
    """UTF-8 テキストを一時ファイル経由でアトミック保存する。"""
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = filepath + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    last_err = None
    for attempt in range(5):
        try:
            os.replace(tmp_path, filepath)
            return
        except (PermissionError, OSError) as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))
    if last_err:
        raise last_err


def _atomic_write_map_csv(filepath, records):
    """収支データ列を含む UTF-8 (BOM付) CSV をアトミックに保存する。"""
    tmp_path = filepath + '.tmp'
    fieldnames = [
        'row_index',
        'pdf_filename',
        'pdf_status',
        'local_path',
        'source_url',
        'org_name',
        'org_category',
        'office_type',
        'index_candidate_name',
        'pdf_ocr_candidate_names',
        'ocr_verified',
        'diet_member_id',
        'diet_member_name',
        'diet_member_house',
        'diet_member_party',
        'match_status',
        'r6_income_current_year',
        'r6_expenditure_total',
        'r6_finance_verified',
    ]
    with open(tmp_path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            fin = r.get('finance') or {}
            row = {k: r.get(k, '') for k in fieldnames if k not in ('r6_income_current_year', 'r6_expenditure_total', 'r6_finance_verified')}
            row['pdf_ocr_candidate_names'] = ' / '.join(r.get('pdf_ocr_candidate_names') or [])
            row['r6_income_current_year'] = '' if fin.get('income_current_year') is None else fin.get('income_current_year')
            row['r6_expenditure_total'] = '' if fin.get('expenditure_total') is None else fin.get('expenditure_total')
            row['r6_finance_verified'] = fin.get('verified', '')
            writer.writerow(row)

    last_err = None
    for attempt in range(5):
        try:
            os.replace(tmp_path, filepath)
            return
        except (PermissionError, OSError) as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))
    if last_err:
        raise last_err


def fiscal_year_to_short_label(fiscal_year):
    """「令和6年」→「R6」、「令和7年」→「R7」などの短縮ラベルを生成する。"""
    s = (fiscal_year or '').strip()
    if s in ('令和元年', '令和1年'):
        return 'R1'
    m = re.search(r'令和\s*(\d+)\s*年', s)
    if m:
        return f"R{int(m.group(1))}"
    m = re.search(r'平成\s*(\d+)\s*年', s)
    if m:
        return f"H{int(m.group(1))}"
    m = re.search(r'\b(20\d{2})\b', s)
    if m:
        return m.group(1)
    return s or 'R6'


def fiscal_year_sort_key(fiscal_year):
    """年度を新しい順（降順ソート）で並べるための数値キーを返す。"""
    s = (fiscal_year or '').strip()
    if '令和元年' in s:
        return 2019
    m = re.search(r'令和\s*(\d+)\s*年', s)
    if m:
        return 2018 + int(m.group(1))
    m = re.search(r'平成\s*(\d+)\s*年', s)
    if m:
        return 1988 + int(m.group(1))
    m = re.search(r'(20\d{2})', s)
    if m:
        return int(m.group(1))
    return 0


def build_seijishikin_summary_payload(records, source_meta=None, fiscal_year=None, release_id=None, source_url=None):
    """
    seijishikin_member_map.json のレコード群から、フロントエンド参照用の
    window.SEIJISHIKIN_DATA 年度別ペイロード（議員ID単位・複数団体合算対応）を構築する。
    """
    jst = timezone(timedelta(hours=9))
    by_member = {}
    for r in records:
        mid = r.get('diet_member_id')
        if mid is None:
            continue
        mid_str = str(mid)
        fin = r.get('finance') or {}
        inc = fin.get('income_current_year')
        exp = fin.get('expenditure_total')
        bucket = by_member.setdefault(
            mid_str,
            {
                'total_income': None,
                'total_expenditure': None,
                'org_count': 0,
                'orgs': [],
            },
        )
        bucket['orgs'].append(
            {
                'org_name': r.get('org_name', ''),
                'income': inc,
                'expenditure': exp,
                'verified': fin.get('verified', 'unverified'),
                'pdf_filename': r.get('pdf_filename', ''),
                'source_url': r.get('source_url', ''),
            }
        )
        bucket['org_count'] = len(bucket['orgs'])
        if inc is not None:
            bucket['total_income'] = (bucket['total_income'] or 0) + inc
        if exp is not None:
            bucket['total_expenditure'] = (bucket['total_expenditure'] or 0) + exp

    src_meta = source_meta or {}
    fy = (fiscal_year or src_meta.get('fiscal_year') or '令和6年').strip()
    rel_id = (release_id or src_meta.get('release_id') or 'SS20251128').strip()
    url = source_url or src_meta.get('url') or f'https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/{rel_id}/SG/index.html'
    default_src = (
        f'総務省ホームページ（公開ID: {rel_id}・{fy}分 定期公表 国会議員関係政治団体の収支報告書）'
        if (fy != '令和6年' or rel_id != 'SS20251128')
        else '総務省ホームページ（令和7年11月28日公表・令和6年分 定期公表 国会議員関係政治団体の収支報告書）'
    )

    return {
        'fiscal_year': fy,
        'short_label': fiscal_year_to_short_label(fy),
        'release_id': rel_id,
        'source': src_meta.get('name', default_src),
        'source_url': url,
        'note': '総務大臣届出の国会議員関係政治団体のみ対象（都道府県選挙管理委員会届出分は対象外）。',
        'last_updated': datetime.now(jst).isoformat(timespec='seconds'),
        'matched_member_count': len(by_member),
        'matched_org_count': sum(b['org_count'] for b in by_member.values()),
        'by_member_id': by_member,
    }


def load_existing_summary_js(summary_js_path):
    """既存の seijishikin_summary.js から JSON ペイロードを読み込む。存在しない場合は None。"""
    if not summary_js_path or not os.path.exists(summary_js_path):
        return None
    try:
        with open(summary_js_path, 'r', encoding='utf-8') as f:
            raw = f.read().strip()
        if '=' not in raw:
            return None
        json_part = raw.split('=', 1)[1].rstrip(';\r\n ')
        data = json.loads(json_part)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def merge_multi_year_summary_payload(existing_summary, new_year_payload):
    """
    既存の複数年度（または旧単一年度）ペイロードへ新年度の集計データを非破壊マージし、
    最新年度をトップレベルおよび default_year に反映した統合ペイロードを構築する。
    """
    years = {}
    if isinstance(existing_summary, dict):
        if isinstance(existing_summary.get('years'), dict):
            for yk, yv in existing_summary['years'].items():
                if isinstance(yv, dict) and 'by_member_id' in yv:
                    entry = dict(yv)
                    entry.setdefault('fiscal_year', yk)
                    entry.setdefault('short_label', fiscal_year_to_short_label(entry['fiscal_year']))
                    entry.setdefault('release_id', 'SS20251128')
                    years[entry['fiscal_year']] = entry
        elif 'by_member_id' in existing_summary:
            fy_old = existing_summary.get('fiscal_year', '令和6年')
            entry = {
                'fiscal_year': fy_old,
                'short_label': existing_summary.get('short_label') or fiscal_year_to_short_label(fy_old),
                'release_id': existing_summary.get('release_id', 'SS20251128'),
                'source': existing_summary.get('source', ''),
                'source_url': existing_summary.get('source_url', ''),
                'note': existing_summary.get('note', ''),
                'last_updated': existing_summary.get('last_updated', ''),
                'matched_member_count': existing_summary.get('matched_member_count', len(existing_summary['by_member_id'])),
                'matched_org_count': existing_summary.get('matched_org_count', 0),
                'by_member_id': existing_summary['by_member_id'],
            }
            years[fy_old] = entry

    new_fy = new_year_payload['fiscal_year']
    years[new_fy] = new_year_payload

    available_years = sorted(years.keys(), key=fiscal_year_sort_key, reverse=True)
    default_year = available_years[0]
    latest = years[default_year]

    return {
        'default_year': default_year,
        'available_years': available_years,
        'fiscal_year': latest['fiscal_year'],
        'short_label': latest.get('short_label') or fiscal_year_to_short_label(latest['fiscal_year']),
        'release_id': latest.get('release_id', ''),
        'source': latest.get('source', ''),
        'source_url': latest.get('source_url', ''),
        'note': latest.get('note', ''),
        'last_updated': new_year_payload.get('last_updated', latest.get('last_updated', '')),
        'matched_member_count': latest.get('matched_member_count', 0),
        'matched_org_count': latest.get('matched_org_count', 0),
        'by_member_id': latest.get('by_member_id', {}),
        'years': {y: years[y] for y in available_years},
    }


def write_seijishikin_summary_js(summary_payload, out_js_path):
    """seijishikin_summary.js（window.SEIJISHIKIN_DATA = ...;）をアトミック書き出しする。"""
    js_text = 'window.SEIJISHIKIN_DATA = ' + json.dumps(summary_payload, ensure_ascii=False, indent=2) + ';\n'
    _atomic_write_text(out_js_path, js_text)


def _render_and_prepare_page_images(targets, page_index, render_dir):
    """
    targets: list of (pdf_filename, pdf_path)
    pypdf で単一画像取得できるものはそのまま読み込み、失敗/複数画像のものは Windows.Data.Pdf で一括描画する。
    """
    images = {}
    fallback_items = []
    for fn, pdf_path in targets:
        im = None
        try:
            im = load_pdf_page_image_pypdf(pdf_path, page_index=page_index)
        except Exception:
            im = None
        if im is not None:
            images[fn] = im
        else:
            stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
            out_png = os.path.join(render_dir, f'{stem}_p{page_index}.png')
            fallback_items.append({'pdf': os.path.abspath(pdf_path), 'page_index': page_index, 'png': os.path.abspath(out_png)})

    if fallback_items:
        run_winrt_render_pages_batch(fallback_items, render_dir)
        for item in fallback_items:
            fn = os.path.basename(item['pdf'])
            if os.path.exists(item['png']):
                images[fn] = Image.open(item['png'])
    return images


def _needs_retry(fin):
    """完全検証（exact / exact_zero_inferred / exact_cross_variant）でない場合は再試行対象とする。"""
    return fin.get('verified') not in ('exact', 'exact_zero_inferred', 'exact_cross_variant')


def _run_fallback_page_ocr(targets, page_index, tmp_dir, font, rank, finance_by_pdf):
    """
    Page 3 (page_index=2) や Page 4 (page_index=3) などのフォールバックページに対し、
    複数バリアント OCR + クロスバリアント検算を実行して finance_by_pdf を改善更新する。
    """
    if not targets:
        return []
    page_num = page_index + 1
    print(f"[Pass {page_num} ページフォールバック] {len(targets)} 件の {page_num}ページ目を確認中...")
    render_dir = os.path.join(tmp_dir, f'render_p{page_num}')
    ocr_dir = os.path.join(tmp_dir, f'ocr_p{page_num}')
    os.makedirs(render_dir, exist_ok=True)
    os.makedirs(ocr_dir, exist_ok=True)

    page_images = _render_and_prepare_page_images(targets, page_index=page_index, render_dir=render_dir)
    variants = [
        ('S', 54, False, True, 120),
        ('S72', 72, False, False, 130),
        ('SM64', 64, True, False, 130),
    ]
    meta_map = {}  # (fn, tag) -> meta
    for fn, _ in targets:
        im = page_images.get(fn)
        if im is None:
            continue
        if im.height > im.width:
            im = im.rotate(-90, expand=True)
        tbl = extract_summary_table_cells(im, y_start_ratio=0.02, y_end_ratio=0.58, dark_thresh=185)
        if tbl is None:
            continue
        stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
        for tag, th, use_min, use_yen, gap in variants:
            src_cells = [c.filter(ImageFilter.MinFilter(3)) for c in tbl['cells']] if use_min else tbl['cells']
            c_img, s_meta = build_anchored_strip_image(
                src_cells, target_h=th, font=font, gap_y=gap, include_yen_anchor=use_yen, yen_gap=32
            )
            c_img.save(os.path.join(ocr_dir, f'{stem}_{tag}.png'))
            meta_map[(fn, tag)] = s_meta

    still_remaining = []
    if meta_map:
        ocr_res = run_winrt_ocr_batch(ocr_dir, os.path.join(tmp_dir, f'ocr_p{page_num}.json'), tmp_dir)
        for fn, pdf_path in targets:
            stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
            val_lists = []
            cands = []
            first_raw = []
            for tag, _th, _um, _uy, _g in variants:
                sm = meta_map.get((fn, tag))
                if not sm:
                    continue
                oi = ocr_res.get(f'{stem}_{tag}.png', {})
                vals, raw_t = parse_strip_ocr_words(oi.get('words', []), sm)
                if not first_raw:
                    first_raw = raw_t
                val_lists.append(vals)
                f_obj = verify_and_finalize_finance(vals, sm['blank_flags'])
                f_obj['page_used'] = page_num
                f_obj['raw_texts'] = raw_t
                cands.append(f_obj)

            cv = combine_variant_candidates(val_lists)
            if cv is not None:
                cv['page_used'] = page_num
                cv['raw_texts'] = first_raw
                cands.append(cv)

            all_non_numeric_noise = any(
                any(kw in t for kw in ('備考', '令和', 'ホテル', '開催'))
                for c in cands
                for t in (c.get('raw_texts') or [])
            )
            if not all_non_numeric_noise:
                for cand in cands:
                    st = cand.get('verified')
                    if st not in ('exact', 'exact_zero_inferred', 'exact_cross_variant'):
                        continue
                    if st == 'exact_zero_inferred' and not ((cand.get('income_total') or 0) > 0 or (cand.get('expenditure_total') or 0) > 0):
                        continue
                    if rank.get(st, 0) > rank.get(finance_by_pdf.get(fn, {}).get('verified'), 0):
                        finance_by_pdf[fn] = cand
            if _needs_retry(finance_by_pdf.get(fn, {'verified': 'unverified'})):
                still_remaining.append((fn, pdf_path))
    else:
        still_remaining = list(targets)
    return still_remaining


def _ov(inc_tot, prev, curr, exp, nxt, page_used, note):
    """手書き訂正・差し替えページ等の目視確認済み確定値を両会計恒等式アサーション付きで構築する。"""
    assert inc_tot == prev + curr, f"eq1 mismatch for {note}: {inc_tot} != {prev} + {curr}"
    assert inc_tot - exp == nxt, f"eq2 mismatch for {note}: {inc_tot} - {exp} != {nxt}"
    return {
        'income_total': inc_tot,
        'carried_over_prev': prev,
        'income_current_year': curr,
        'expenditure_total': exp,
        'carried_over_next': nxt,
        'verified': 'manual_verified',
        'page_used': page_used,
        'note': note,
    }


def load_verified_overrides(overrides_path):
    """
    年度別オーバーライド JSON ファイル（例: seijishikin_overrides/SS20251128.json）を読み込み、
    全エントリに対して会計恒等式アサーション（_ov）を実行した上で辞書を返す。ファイル未存在時は {}。
    """
    if not overrides_path or not os.path.exists(overrides_path):
        return {}
    with open(overrides_path, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"オーバーライドファイルは JSON オブジェクト形式である必要があります: {overrides_path}")

    verified = {}
    for fn, item in raw.items():
        verified[fn] = _ov(
            int(item['income_total']),
            int(item['carried_over_prev']),
            int(item['income_current_year']),
            int(item['expenditure_total']),
            int(item['carried_over_next']),
            int(item.get('page_used', 2)),
            str(item.get('note', fn)),
        )
    return verified


DEFAULT_SS20251128_OVERRIDES = os.path.join(DEFAULT_OVERRIDES_DIR, 'SS20251128.json')
VERIFIED_FINANCE_OVERRIDES = load_verified_overrides(DEFAULT_SS20251128_OVERRIDES)


def export_unverified_review_bundle(unverified_items, reports_dir):
    """
    自動検算で確定できなかった PDF（partial / unverified）の一覧 JSON (review_pending.json) と
    目視確認用コンタクトシート画像 (review_sheet_*.png) を reports_dir へ出力する。
    """
    if not unverified_items:
        return None

    os.makedirs(reports_dir, exist_ok=True)
    review_json_path = os.path.join(reports_dir, 'review_pending.json')
    review_records = []
    targets = []
    seen_fn = set()
    for item in unverified_items:
        fn = item['pdf_filename']
        review_records.append(dict(item))
        if fn not in seen_fn and item.get('pdf_path') and is_valid_existing_pdf(item['pdf_path']):
            seen_fn.add(fn)
            targets.append((fn, item['pdf_path'], item.get('page_used') or 2))

    atomic_write_json(review_json_path, {
        'count': len(review_records),
        'items': review_records,
    })

    sheet_paths = []
    if targets:
        tmp_render = os.path.join(reports_dir, '_tmp_review_render')
        os.makedirs(tmp_render, exist_ok=True)
        try:
            by_page = {}
            for fn, ppath, pnum in targets:
                by_page.setdefault(int(pnum), []).append((fn, ppath))
            page_images = {}
            for pnum, p_targets in by_page.items():
                page_idx = max(1, pnum - 1)
                imgs = _render_and_prepare_page_images(p_targets, page_index=page_idx, render_dir=tmp_render)
                page_images.update(imgs)

            label_font = _load_anchor_font(20)
            per_sheet = 6
            card_w = 1360
            header_h = 34
            for chunk_idx in range(0, len(review_records), per_sheet):
                chunk = review_records[chunk_idx:chunk_idx + per_sheet]
                cards = []
                for idx_in_chunk, rec in enumerate(chunk, start=chunk_idx + 1):
                    fn = rec['pdf_filename']
                    im = page_images.get(fn)
                    if im is not None:
                        if im.height > im.width:
                            im = im.rotate(-90, expand=True)
                        crop = im.convert('RGB').crop((0, 0, im.width, int(im.height * 0.58)))
                        scale = card_w / float(crop.width)
                        crop_h = max(120, int(crop.height * scale))
                        body_img = crop.resize((card_w, crop_h), Image.Resampling.LANCZOS)
                    else:
                        crop_h = 120
                        body_img = Image.new('RGB', (card_w, crop_h), (245, 245, 245))
                        d_empty = ImageDraw.Draw(body_img)
                        d_empty.text((24, 48), 'PDFページ画像を描画できませんでした（直接PDFを参照してください）', fill=(120, 40, 40), font=label_font)

                    card = Image.new('RGB', (card_w, header_h + crop_h + 8), (255, 255, 255))
                    draw = ImageDraw.Draw(card)
                    draw.rectangle((0, 0, card_w, header_h), fill=(241, 245, 249))
                    raw_preview = ' / '.join(str(x) for x in (rec.get('raw_texts') or [])[:5])
                    title = f"[{idx_in_chunk}] {fn} | {rec.get('org_name', '')} | status={rec.get('status')} | OCR={raw_preview[:80]}"
                    draw.text((12, 6), title, fill=(15, 23, 42), font=label_font)
                    card.paste(body_img, (0, header_h))
                    cards.append(card)

                total_h = sum(c.height for c in cards)
                sheet = Image.new('RGB', (card_w, total_h), (226, 232, 240))
                y_cursor = 0
                for c in cards:
                    sheet.paste(c, (0, y_cursor))
                    y_cursor += c.height
                sheet_num = (chunk_idx // per_sheet) + 1
                sheet_path = os.path.join(reports_dir, f'review_sheet_{sheet_num}.png')
                sheet.save(sheet_path)
                sheet_paths.append(sheet_path)
        finally:
            shutil.rmtree(tmp_render, ignore_errors=True)

    return {
        'json_path': review_json_path,
        'sheet_paths': sheet_paths,
        'count': len(review_records),
    }


def extract_all_finance(
    map_json_path=DEFAULT_OUT_JSON,
    map_csv_path=DEFAULT_OUT_CSV,
    cache_path=DEFAULT_FINANCE_CACHE,
    summary_js_path=DEFAULT_SUMMARY_JS,
    reports_dir=DEFAULT_REPORTS_DIR,
    limit=None,
    use_cache=True,
    fiscal_year=None,
    release_id=None,
    source_url=None,
    overrides_path=None,
    merge_existing_summary=True,
    rebuild_only=False,
):
    """
    seijishikin_member_map.json 内の国会議員 ID 紐づけ済み PDF の 2 ページ目収支総括表を
    OCR 解析・恒等式検算し、JSON / CSV / seijishikin_summary.js を一括更新する。
    """
    with open(map_json_path, 'r', encoding='utf-8') as f:
        map_obj = json.load(f)
    records = map_obj.get('records', [])
    src_meta = map_obj.get('source') or {}

    resolved_release_id = (
        release_id
        or src_meta.get('release_id')
        or os.path.basename(os.path.normpath(reports_dir))
        or 'SS20251128'
    )
    resolved_fiscal_year = fiscal_year or src_meta.get('fiscal_year') or '令和6年'
    resolved_source_url = source_url or src_meta.get('url')
    resolved_overrides_path = overrides_path or os.path.join(DEFAULT_OVERRIDES_DIR, f'{resolved_release_id}.json')
    active_overrides = load_verified_overrides(resolved_overrides_path)

    # 紐づけ済みユニーク PDF を収集
    matched_targets = []
    seen = set()
    for r in records:
        if not r.get('diet_member_id'):
            continue
        fn = r['pdf_filename']
        if fn in seen:
            continue
        seen.add(fn)
        pdf_path = os.path.join(BASE_DIR, r.get('local_path', f'seijishikin_reports/{resolved_release_id}/pdfs/{fn}'))
        if is_valid_existing_pdf(pdf_path) or isinstance(r.get('finance'), dict) or fn in active_overrides:
            matched_targets.append((fn, pdf_path))
        if limit is not None and len(matched_targets) >= limit:
            break

    cache = {}
    if use_cache and os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    finance_by_pdf = {}
    to_process = []
    cache_hits = 0
    file_sizes = {}
    existing_fin_by_pdf = {
        r['pdf_filename']: r['finance']
        for r in records
        if r.get('diet_member_id') and isinstance(r.get('finance'), dict)
    }

    for fn, pdf_path in matched_targets:
        fsize = os.path.getsize(pdf_path) if os.path.exists(pdf_path) else None
        if fsize is not None:
            file_sizes[fn] = fsize
        cached = cache.get(fn) if use_cache else None
        if cached and (fsize is None or cached.get('file_size') == fsize) and isinstance(cached.get('finance'), dict):
            finance_by_pdf[fn] = cached['finance']
            cache_hits += 1
        elif rebuild_only:
            if fn in existing_fin_by_pdf:
                finance_by_pdf[fn] = existing_fin_by_pdf[fn]
        elif fsize is not None:
            to_process.append((fn, pdf_path))

    print(
        f"[収支抽出準備] 年度={resolved_fiscal_year} ({resolved_release_id}) / "
        f"紐づけ済PDF: {len(matched_targets)} 件 (オーバーライド: {len(active_overrides)} 件 / "
        f"キャッシュヒット: {cache_hits} 件 / 新規解析対象: {len(to_process)} 件)"
    )

    tmp_dir = os.path.join(reports_dir, '_tmp_finance_ocr')
    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir, ignore_errors=True)
    os.makedirs(tmp_dir, exist_ok=True)
    font = _load_anchor_font(28)

    try:
        if to_process:
            # --- Pass 1: Page 2 (page_index=1) 罫線セル切出 + アンカー帯 OCR (target_h=54) ---
            p1_render_dir = os.path.join(tmp_dir, 'render_p1')
            p1_ocr_dir = os.path.join(tmp_dir, 'ocr_p1')
            os.makedirs(p1_render_dir, exist_ok=True)
            os.makedirs(p1_ocr_dir, exist_ok=True)

            print(f"[Pass 1] {len(to_process)} 件の 2ページ目画像を抽出中...")
            p1_images = _render_and_prepare_page_images(to_process, page_index=1, render_dir=p1_render_dir)
            strip_meta_p1 = {}
            no_table_p1 = []

            for fn, _pdf_path in to_process:
                im = p1_images.get(fn)
                if im is None:
                    no_table_p1.append(fn)
                    continue
                if im.height > im.width:
                    im = im.rotate(-90, expand=True)
                    p1_images[fn] = im
                tbl = extract_summary_table_cells(im, dark_thresh=165)
                if tbl is None:
                    tbl = extract_summary_table_cells(im, y_start_ratio=0.02, y_end_ratio=0.58, dark_thresh=195)
                if tbl is None:
                    no_table_p1.append(fn)
                    continue
                canvas, s_meta = build_anchored_strip_image(tbl['cells'], target_h=44, font=font, gap_y=110)
                stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                canvas.save(os.path.join(p1_ocr_dir, f'{stem}_S1.png'))
                strip_meta_p1[fn] = s_meta

            print(f"[Pass 1 WinRT OCR] 帯画像 {len(strip_meta_p1)} 件を一括 OCR 中 (罫線未検出: {len(no_table_p1)} 件)...")
            ocr_p1 = run_winrt_ocr_batch(p1_ocr_dir, os.path.join(tmp_dir, 'ocr_p1.json'), tmp_dir)

            retry_targets = []
            p2_variant_vals = {}
            for fn, pdf_path in to_process:
                if fn in no_table_p1:
                    retry_targets.append((fn, pdf_path))
                    continue
                stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                ocr_item = ocr_p1.get(f'{stem}_S1.png', {})
                s_meta = strip_meta_p1[fn]
                vals, raw_t = parse_strip_ocr_words(ocr_item.get('words', []), s_meta)
                p2_variant_vals.setdefault(fn, []).append(vals)
                fin = verify_and_finalize_finance(vals, s_meta['blank_flags'])
                fin['page_used'] = 2
                fin['raw_texts'] = raw_t
                finance_by_pdf[fn] = fin
                if _needs_retry(fin):
                    retry_targets.append((fn, pdf_path))

            # --- Pass 2: 未一致 / 罫線未検出の再試行 (Pass 2A..2E + 全表 + クロスバリアント結合) ---
            if retry_targets:
                print(f"[Pass 2 補完 OCR] 要再検証 {len(retry_targets)} 件に対し大解像度/無アンカー/太字化/全表フォールバックを実行中...")
                p2_ocr_dir = os.path.join(tmp_dir, 'ocr_p2')
                p2_full_dir = os.path.join(tmp_dir, 'ocr_p2_full')
                os.makedirs(p2_ocr_dir, exist_ok=True)
                os.makedirs(p2_full_dir, exist_ok=True)

                p2_variants = [
                    ('S54', 54, False, True, 120),
                    ('SMIN', 48, True, True, 115),
                    ('S72', 72, False, False, 130),
                    ('SM64', 64, True, False, 130),
                ]
                strip_meta_p2 = {}  # (fn, tag) -> meta
                full_meta_p2 = {}

                for fn, pdf_path in retry_targets:
                    stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                    im = p1_images.get(fn)
                    if im is not None:
                        tbl = extract_summary_table_cells(im, y_start_ratio=0.02, y_end_ratio=0.58, dark_thresh=185)
                        if tbl is not None:
                            for tag, th, use_min, use_yen, gap in p2_variants:
                                src_cells = [c.filter(ImageFilter.MinFilter(3)) for c in tbl['cells']] if use_min else tbl['cells']
                                c_img, sm = build_anchored_strip_image(
                                    src_cells, target_h=th, font=font, gap_y=gap, include_yen_anchor=use_yen, yen_gap=32
                                )
                                c_img.save(os.path.join(p2_ocr_dir, f'{stem}_{tag}.png'))
                                strip_meta_p2[(fn, tag)] = sm

                            # Pass 2C: 全表画像（0.5x + 線除去）
                            top_clean = remove_vertical_lines_np(remove_horizontal_lines_np(tbl['top_crop'], min_run_ratio=0.12), min_run_ratio=0.25)
                            tw, th = top_clean.size
                            scaled = top_clean.resize((int(tw * 0.50), int(th * 0.50)), Image.Resampling.LANCZOS)
                            scaled.save(os.path.join(p2_full_dir, f'{stem}_F2.png'))
                            full_meta_p2[fn] = (scaled.width, scaled.height)
                        else:
                            top_raw = im.convert('L').crop((0, 0, im.width, int(im.height * 0.65)))
                            tw, th = top_raw.size
                            scaled = top_raw.resize((int(tw * 0.50), int(th * 0.50)), Image.Resampling.LANCZOS)
                            scaled.save(os.path.join(p2_full_dir, f'{stem}_F2.png'))
                            full_meta_p2[fn] = (scaled.width, scaled.height)

                ocr_p2 = run_winrt_ocr_batch(p2_ocr_dir, os.path.join(tmp_dir, 'ocr_p2.json'), tmp_dir)
                ocr_full = run_winrt_ocr_batch(p2_full_dir, os.path.join(tmp_dir, 'ocr_p2_full.json'), tmp_dir)

                rank = {
                    'exact': 6,
                    'exact_zero_inferred': 5,
                    'exact_cross_variant': 4,
                    'computed_from_verified_4': 3,
                    'partial': 2,
                    'unverified': 1,
                }
                still_need_p3 = []
                for fn, pdf_path in retry_targets:
                    stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                    best_fin = finance_by_pdf.get(fn, {'verified': 'unverified'})
                    candidates = []
                    for tag, _th, _um, _uy, _g in p2_variants:
                        sm = strip_meta_p2.get((fn, tag))
                        if not sm:
                            continue
                        oi = ocr_p2.get(f'{stem}_{tag}.png', {})
                        vals_v, rt_v = parse_strip_ocr_words(oi.get('words', []), sm)
                        p2_variant_vals.setdefault(fn, []).append(vals_v)
                        f_v = verify_and_finalize_finance(vals_v, sm['blank_flags'])
                        f_v['page_used'] = 2
                        f_v['raw_texts'] = rt_v
                        candidates.append(f_v)
                    if fn in full_meta_p2:
                        of = ocr_full.get(f'{stem}_F2.png', {})
                        fw, fh = full_meta_p2[fn]
                        vf, rtf = parse_full_table_fallback_ocr(of.get('words', []), fw, fh)
                        p2_variant_vals.setdefault(fn, []).append(vf)
                        ff = verify_and_finalize_finance(vf)
                        ff['page_used'] = 2
                        ff['raw_texts'] = rtf
                        candidates.append(ff)

                    # 同一ページ内複数バリアントのクロス検算
                    cv = combine_variant_candidates(p2_variant_vals.get(fn, []))
                    if cv is not None:
                        cv['page_used'] = 2
                        cv['raw_texts'] = best_fin.get('raw_texts', [])
                        candidates.append(cv)

                    for cand in candidates:
                        if rank.get(cand['verified'], 0) > rank.get(best_fin.get('verified'), 0):
                            best_fin = cand
                    finance_by_pdf[fn] = best_fin
                    if _needs_retry(best_fin):
                        still_need_p3.append((fn, pdf_path))

                # --- Pass 3 & 4: 3ページ目 / 4ページ目フォールバック ---
                still_need_p4 = _run_fallback_page_ocr(still_need_p3, 2, tmp_dir, font, rank, finance_by_pdf)
                if still_need_p4:
                    _run_fallback_page_ocr(still_need_p4, 3, tmp_dir, font, rank, finance_by_pdf)

            # キャッシュ更新
            for fn, _ in to_process:
                if fn in finance_by_pdf:
                    cache[fn] = {
                        'file_size': file_sizes[fn],
                        'finance': finance_by_pdf[fn],
                    }
            atomic_write_json(cache_path, cache)
            print(f"[収支キャッシュ更新] {cache_path} (登録計: {len(cache)} 件)")

        # map_obj に統合（年度別検証済みオーバーライドがあれば優先適用）
        ver_counts = {}
        unverified_list = []
        unverified_items = []
        for r in records:
            if not r.get('diet_member_id'):
                continue
            fn = r['pdf_filename']
            fin = active_overrides.get(fn) or finance_by_pdf.get(fn)
            if fin:
                clean_fin = {
                    'income_total': fin.get('income_total'),
                    'carried_over_prev': fin.get('carried_over_prev'),
                    'income_current_year': fin.get('income_current_year'),
                    'expenditure_total': fin.get('expenditure_total'),
                    'carried_over_next': fin.get('carried_over_next'),
                    'verified': fin.get('verified', 'unverified'),
                    'page_used': fin.get('page_used', 2),
                }
                r['finance'] = clean_fin
                st = clean_fin['verified']
                ver_counts[st] = ver_counts.get(st, 0) + 1
                if st in ('partial', 'unverified'):
                    unverified_list.append((fn, r.get('org_name', ''), st, fin.get('raw_texts')))
                    unverified_items.append({
                        'pdf_filename': fn,
                        'org_name': r.get('org_name', ''),
                        'diet_member_id': r.get('diet_member_id'),
                        'diet_member_name': r.get('diet_member_name', ''),
                        'status': st,
                        'page_used': clean_fin['page_used'],
                        'raw_texts': fin.get('raw_texts'),
                        'pdf_path': os.path.join(BASE_DIR, r.get('local_path', f'seijishikin_reports/{resolved_release_id}/pdfs/{fn}')),
                    })

        map_obj.setdefault('summary', {})['finance_extraction'] = {
            'fiscal_year': resolved_fiscal_year,
            'release_id': resolved_release_id,
            'processed_matched_orgs': len(matched_targets),
            'verification_counts': ver_counts,
        }

        year_summary_payload = build_seijishikin_summary_payload(
            records,
            source_meta=src_meta,
            fiscal_year=resolved_fiscal_year,
            release_id=resolved_release_id,
            source_url=resolved_source_url,
        )
        if merge_existing_summary:
            existing_summary = load_existing_summary_js(summary_js_path)
            summary_payload = merge_multi_year_summary_payload(existing_summary, year_summary_payload)
        else:
            summary_payload = merge_multi_year_summary_payload(None, year_summary_payload)

        review_bundle = None
        if limit is None:
            atomic_write_json(map_json_path, map_obj)
            _atomic_write_map_csv(map_csv_path, records)
            write_seijishikin_summary_js(summary_payload, summary_js_path)
            print(f"[更新完了] JSON: {map_json_path}")
            print(f"[更新完了] CSV : {map_csv_path}")
            print(f"[生成完了] JS  : {summary_js_path} (収載年度: {', '.join(summary_payload.get('available_years', []))})")
            if unverified_items:
                review_bundle = export_unverified_review_bundle(unverified_items, reports_dir)

        print(f"[検算結果サマリー] {json.dumps(ver_counts, ensure_ascii=False)}")
        if unverified_list:
            print(f"[要確認 (partial/unverified)] {len(unverified_list)} 件:")
            for item in unverified_list[:25]:
                print(" ", item)
            if review_bundle:
                print(f"[確認シート出力] JSON: {review_bundle['json_path']}")
                for sp in review_bundle['sheet_paths']:
                    print(f"[確認シート画像] {sp}")
                print(f"[目視補正手順] {resolved_overrides_path} へ確定値を追記し、`--rebuild-only` で再反映してください。")
        return {
            'verification_counts': ver_counts,
            'unverified': unverified_list,
            'review_bundle': review_bundle,
            'summary_payload': summary_payload,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='収支報告書 PDF 2ページ目「収支の総括表」OCR抽出・検算')
    parser.add_argument('--map-json', default=DEFAULT_OUT_JSON, help='入力/更新用マッピング JSON パス')
    parser.add_argument('--map-csv', default=DEFAULT_OUT_CSV, help='更新用マッピング CSV パス')
    parser.add_argument('--summary-js', default=DEFAULT_SUMMARY_JS, help='フロントエンド用 JS 出力パス')
    parser.add_argument('--cache', default=DEFAULT_FINANCE_CACHE, help='収支 OCR キャッシュ JSON パス')
    parser.add_argument('--reports-dir', default=DEFAULT_REPORTS_DIR, help='収支報告書ディレクトリ')
    parser.add_argument('--fiscal-year', default=None, help='対象収支年度（例: 令和7年）')
    parser.add_argument('--release-id', default=None, help='総務省公開ID（例: SS20251128）')
    parser.add_argument('--source-url', default=None, help='出典一覧ページ URL')
    parser.add_argument('--overrides-json', default=None, help='年度別目視補正 JSON パス')
    parser.add_argument('--no-merge-years', action='store_true', help='既存の過去年度データをマージせず単一年度のみ出力する')
    parser.add_argument('--rebuild-only', action='store_true', help='新規OCRを実行せず既存キャッシュ・オーバーライドのみから再生成する')
    parser.add_argument('--limit', type=int, default=None, help='テスト用処理件数上限（limit指定時はファイル上書きしない）')
    parser.add_argument('--no-cache', action='store_true', help='キャッシュを使用せず再OCRする')
    args = parser.parse_args()

    extract_all_finance(
        map_json_path=args.map_json,
        map_csv_path=args.map_csv,
        cache_path=args.cache,
        summary_js_path=args.summary_js,
        reports_dir=args.reports_dir,
        limit=args.limit,
        use_cache=not args.no_cache,
        fiscal_year=args.fiscal_year,
        release_id=args.release_id,
        source_url=args.source_url,
        overrides_path=args.overrides_json,
        merge_existing_summary=not args.no_merge_years,
        rebuild_only=args.rebuild_only,
    )


if __name__ == '__main__':
    main()
