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

from download_seijishikin import is_valid_existing_pdf
from map_seijishikin_members import (
    DEFAULT_OUT_CSV,
    DEFAULT_OUT_JSON,
    DEFAULT_REPORTS_DIR,
    remove_horizontal_lines_np,
    run_winrt_ocr_batch,
)
from member_name_db import atomic_write_json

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
DEFAULT_FINANCE_CACHE = os.path.join(DEFAULT_REPORTS_DIR, 'finance_ocr_cache.json')
DEFAULT_SUMMARY_JS = os.path.join(BASE_DIR, 'seijishikin_summary.js')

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


def build_seijishikin_summary_payload(records, source_meta=None):
    """
    seijishikin_member_map.json のレコード群から、フロントエンド参照用の
    window.SEIJISHIKIN_DATA ペイロード（議員ID単位・複数団体合算対応）を構築する。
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

    return {
        'fiscal_year': '令和6年',
        'source': (source_meta or {}).get(
            'name',
            '総務省ホームページ（令和7年11月28日公表・令和6年分 定期公表 国会議員関係政治団体の収支報告書）',
        ),
        'source_url': (source_meta or {}).get(
            'url',
            'https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20251128/SG/index.html',
        ),
        'note': '総務大臣届出の国会議員関係政治団体のみ対象（都道府県選挙管理委員会届出分は対象外）。',
        'last_updated': datetime.now(jst).isoformat(timespec='seconds'),
        'matched_member_count': len(by_member),
        'matched_org_count': sum(b['org_count'] for b in by_member.values()),
        'by_member_id': by_member,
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


VERIFIED_FINANCE_OVERRIDES = {
    '100740_0007.pdf': _ov(5000000, 3000000, 2000000, 0, 5000000, 2, '手書き二重線訂正確認'),
    '100240_0016.pdf': _ov(4468000, 0, 4468000, 3049263, 1418737, 2, '願により訂正(R8.7.17)手書き値確認'),
    '003540_0047.pdf': _ov(47685043, 14360624, 33324419, 30129578, 17555465, 3, 'P2削除印→P3本頁追加訂正版確認'),
    '102480_0018.pdf': _ov(7926258, 1698258, 6228000, 7885321, 40937, 2, 'P2明朝OCR欠落目視補完'),
    '003830_0018.pdf': _ov(19818685, 3818677, 16000008, 16277378, 3541307, 2, 'P2明朝OCR欠落目視補完'),
    '100580_0010.pdf': _ov(3941588, 3941588, 0, 2473152, 1468436, 2, '願により訂正(R8.11.6)手書き値確認'),
    '001085_0012.pdf': _ov(1380000, 0, 1380000, 195100, 1184900, 2, 'P2先頭1・末尾00目視補完'),
    '105610_0013.pdf': _ov(3332763, 3310297, 22466, 1182132, 2150631, 2, '二重線訂正上段確定値・支出内訳突合確認'),
    '005100_0023.pdf': _ov(27209214, 17208448, 10000766, 18080082, 9129132, 2, 'P2目視確認'),
    '003325_0039.pdf': _ov(25409651, 1233833, 24175818, 25004159, 405492, 2, 'P2明朝OCR欠落目視補完'),
    '003610_0028.pdf': _ov(29906931, 969981, 28936950, 28551342, 1355589, 5, 'P2-4削除後P5確定版確認'),
    '004510_0024.pdf': _ov(14771769, 4271578, 10500191, 9488859, 5282910, 2, 'P2明朝OCR欠落目視補完'),
    '101070_0006.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0確認'),
    '101680_0023.pdf': _ov(51100117, 11410117, 39690000, 42400525, 8699592, 2, 'P2目視確認'),
    '102990_0057.pdf': _ov(266941856, 172090894, 94850962, 136058560, 130883296, 2, 'P2マス目様式9桁目視確認'),
    '005170_0009.pdf': _ov(30000000, 0, 30000000, 205000, 29795000, 2, 'P2目視確認'),
    '100935_0014.pdf': _ov(33241487, 18740342, 14501145, 14121317, 19120170, 2, 'P2目視確認'),
    '101820_0017.pdf': _ov(20465891, 6415311, 14050580, 9010120, 11455771, 2, '願いにより訂正(R8.7.2)手書き値確認'),
    '001020_0027.pdf': _ov(10981187, 53105, 10928082, 10946058, 35129, 2, 'P2先頭1欠落目視補完'),
    '104910_0015.pdf': _ov(4192616, 3792616, 400000, 4023174, 169442, 2, 'P2目視確認'),
    '003770_0007.pdf': _ov(5334230, 0, 5334230, 0, 5334230, 2, 'P2手書きマス目値確認'),
    '102040_0035.pdf': _ov(78579254, 77156552, 1422702, 24943843, 53635411, 2, 'P2手書き二重線訂正後確認'),
    '004470_0046.pdf': _ov(11774261, 514184, 11260077, 11626261, 148000, 2, 'P2目視確認'),
    '003440_0056.pdf': _ov(70672371, 24796676, 45875695, 32819593, 37852778, 3, 'P2斜線削除→P3確定版確認'),
    '104080_0042.pdf': _ov(53560292, 16482928, 37077364, 44879263, 8681029, 2, 'P2二重線訂正上段確定値確認'),
    '103140_0013.pdf': _ov(17808570, 8588570, 9220000, 3438772, 14369798, 2, 'P2目視確認'),
    '104950_0018.pdf': _ov(18102022, 4962022, 13140000, 12586399, 5515623, 2, 'P2目視確認'),
    '104450_0061.pdf': _ov(106767128, 0, 106767128, 73931909, 32835219, 2, 'P2目視確認'),
    '104660_0069.pdf': _ov(229081103, 156055880, 73025223, 70069591, 159011512, 2, 'P2二重線訂正上段確定値確認'),
    '102810_0028.pdf': _ov(40847214, 357214, 40490000, 40559489, 287725, 2, 'P2手書き風フォント値確認'),
    '104930_0032.pdf': _ov(24630972, 820972, 23810000, 19645294, 4985678, 2, 'P2目視確認'),
    '100150_0013.pdf': _ov(13421001, 13421001, 0, 2716663, 10704338, 2, 'P2目視確認'),
    '102670_0015.pdf': _ov(94293655, 79523655, 14770000, 20969966, 73323689, 2, 'P2複数回手書き訂正確定値確認'),
    '102270_0008.pdf': _ov(3914, 714, 3200, 2200, 1714, 2, 'P2目視確認'),
    '003310_0027.pdf': _ov(26362008, 7702008, 18660000, 16256201, 10105807, 2, 'P2手書き二重線訂正・押印確認'),
    '005070_0017.pdf': _ov(51098667, 40503888, 10594779, 6170979, 44927688, 2, 'P2目視確認'),
    '105440_0010.pdf': _ov(46527915, 46525155, 2760, 1070965, 45456950, 2, 'P2目視確認'),
    '001200_0024.pdf': _ov(8460589, 414826, 8045763, 8376894, 83695, 2, 'P2目視確認'),
    '105490_0014.pdf': _ov(750761, 100090, 650671, 661480, 89281, 2, 'P2目視確認'),
    '005060_0032.pdf': _ov(18798411, 0, 18798411, 18798411, 0, 2, 'P2明瞭・P3空白表除外'),
    '100160_0027.pdf': _ov(71208080, 45815467, 25392613, 12371404, 58836676, 2, 'P2目視補完'),
    '003760_0033.pdf': _ov(43936915, 9802591, 34134324, 27663773, 16273142, 2, 'P2目視確認'),
    '102470_0008.pdf': _ov(106002, 105998, 4, 67400, 38602, 2, 'P2先頭1欠落目視補完'),
    '100330_0020.pdf': _ov(12252306, 129800, 12122506, 11555481, 696825, 2, 'P2目視補完'),
    '100340_0016.pdf': _ov(11866162, 3794162, 8072000, 4840415, 7025747, 2, 'P2目視補完'),
    '104330_0014.pdf': _ov(10620878, 10603709, 17169, 3244955, 7375923, 2, 'P2先頭1欠落目視補完'),
    '104740_0009.pdf': _ov(159686, 159677, 9, 1133, 158553, 2, 'P2先頭1欠落目視補完'),
    '102210_0026.pdf': _ov(24294692, 8744139, 15550553, 4274684, 20020008, 2, 'P2目視補完'),
    '102500_0029.pdf': _ov(116841737, 92007342, 24834395, 34939294, 81902443, 2, 'P2マス目9桁先頭1目視補完'),
    '003430_0049.pdf': _ov(46929181, 21500437, 25428744, 21647928, 25281253, 2, 'P2目視補完'),
    '100470_0011.pdf': _ov(53947101, 17894221, 36052880, 27456555, 26490546, 2, 'P2目視確認'),
    '103490_0018.pdf': _ov(16012373, 9312373, 6700000, 5322027, 10690346, 2, 'P2先頭1欠落目視補完'),
    '104580_0068.pdf': _ov(81079997, 43800879, 37279118, 29525430, 51554567, 2, 'P2目視確認'),
    '001260_0028.pdf': _ov(36806258, 29306258, 7500000, 10014750, 26791508, 2, 'P2先頭1等欠落目視補完'),
    '100570_0011.pdf': _ov(8902250, 5862250, 3040000, 1047447, 7854803, 2, 'P2先頭1欠落目視補完'),
    '004550_0006.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0円印刷確認'),
    '101670_0039.pdf': _ov(43555082, 30863059, 12692023, 15200757, 28354325, 2, 'P2目視確認'),
    '003800_0025.pdf': _ov(80039230, 63225791, 16813439, 5369786, 74669444, 2, 'P2桁欠落目視補完'),
    '104020_0012.pdf': _ov(53764547, 53764356, 191, 26278720, 27485827, 2, 'P2目視補完'),
    '100880_0029.pdf': _ov(22636495, 1734838, 20901657, 18203308, 4433187, 2, 'P2二重線訂正上段確定値確認'),
    '100140_0024.pdf': _ov(20196506, 1561426, 18635080, 19814073, 382433, 2, 'P2目視補完'),
    '101360_0009.pdf': _ov(255760, 55760, 200000, 153550, 102210, 2, 'P2先頭1欠落目視補完'),
    '100980_0044.pdf': _ov(144862216, 78610216, 66252000, 44899907, 99962309, 3, 'P2斜線削除→P3確定版確認'),
    '100990_0022.pdf': _ov(17688252, 14013252, 3675000, 5351099, 12337153, 2, 'P2目視確認'),
    '103790_0005.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0円印刷確認'),
    '100230_0012.pdf': _ov(10006932, 7306486, 2700446, 4377949, 5628983, 2, 'P2目視確認'),
    '003490_0012.pdf': _ov(10000000, 0, 10000000, 105581, 9894419, 3, 'P2注意事項→P3確定版確認'),
    '104180_0027.pdf': _ov(35018531, 26748416, 8270115, 14062939, 20955592, 2, 'P2目視確認'),
    '003850_0026.pdf': _ov(32673613, 14639145, 18034468, 12071955, 20601658, 2, 'P2目視確認'),
    '001820_0020.pdf': _ov(24234380, 2935085, 21299295, 13458032, 10776348, 2, 'P2目視確認'),
    '105630_0025.pdf': _ov(38368817, 31966008, 6402809, 7378588, 30990229, 2, 'P2目視確認'),
    '001340_0025.pdf': _ov(13289258, 6158394, 7130864, 7312186, 5977072, 2, 'P2目視確認'),
    '102880_0031.pdf': _ov(87060855, 32040425, 55020430, 50791511, 36269344, 2, 'P2目視確認'),
    '102580_0041.pdf': _ov(265368863, 255184448, 10184415, 98279802, 167089061, 2, 'P2マス目9桁目視確認'),
    '101650_0013.pdf': _ov(5000307, 0, 5000307, 624980, 4375327, 2, 'P2目視確認'),
    '005120_0023.pdf': _ov(21601716, 11600380, 10001336, 6064400, 15537316, 2, 'P2目視確認'),
    '101660_0011.pdf': _ov(1105101, 1105053, 48, 602305, 502796, 2, 'P2目視確認'),
    '003360_0034.pdf': _ov(40629796, 21475504, 19154292, 21559351, 19070445, 2, 'P2手書き二重線訂正確認'),
    '101830_0040.pdf': _ov(218087123, 170583620, 47503503, 32953182, 185133941, 2, 'P2¥記号付き金額目視確認'),
    '102450_0047.pdf': _ov(119114433, 53284281, 65830152, 60364646, 58749787, 2, 'P2マス目9桁目視確認'),
    '104860_0028.pdf': _ov(24487053, 19892218, 4594835, 4837691, 19649362, 2, 'P2目視確認'),
    '101630_0029.pdf': _ov(18517000, 189210, 18327790, 10151730, 8365270, 2, 'P2目視確認'),
    '001030_0027.pdf': _ov(9071296, 1091218, 7980078, 8017628, 1053668, 2, 'P2目視確認'),
    '103700_0019.pdf': _ov(3143056, 390646, 2752410, 3059824, 83232, 2, 'P2目視確認'),
    '003670_0024.pdf': _ov(37330076, 10198175, 27131901, 18007389, 19322687, 2, 'P2目視確認'),
    '102620_0012.pdf': _ov(16096669, 15795638, 301031, 1065012, 15031657, 2, 'P2目視確認'),
    '102940_0063.pdf': _ov(79550142, 39398045, 40152097, 41064362, 38485780, 2, 'P2目視確認'),
    '102460_0120.pdf': _ov(209541015, 134656065, 74884950, 122271479, 87269536, 2, 'P2マス目9桁先頭桁目視確認'),
    '103310_0069.pdf': _ov(475613740, 329921740, 145692000, 148577334, 327036406, 2, 'P2二重線訂正上段確定値9桁目視確認'),
    '103650_0018.pdf': _ov(37153481, 26121849, 11031632, 11657649, 25495832, 2, 'P2目視確認'),
    '104060_0032.pdf': _ov(14645992, 6645713, 8000279, 11054378, 3591614, 2, 'P2目視確認'),
    '103340_0014.pdf': _ov(4772073, 318966, 4453107, 2790872, 1981201, 3, 'P2削除→P3本ページ追加訂正版確認'),
    '102860_0027.pdf': _ov(8578241, 5508081, 3070160, 2816570, 5761671, 2, 'P2目視確認'),
    '103350_0015.pdf': _ov(2130889, 630849, 1500040, 1446542, 684347, 2, 'P2目視確認'),
    '104440_0016.pdf': _ov(8172259, 3971678, 4200581, 5566974, 2605285, 2, 'P2目視確認'),
    '103360_0015.pdf': _ov(3257430, 3014151, 243279, 991427, 2266003, 2, 'P2マス目目視確認'),
    '105350_0049.pdf': _ov(44601850, 13411137, 31190713, 27172300, 17429550, 2, 'P2手書き二重線訂正確認'),
    '101450_0021.pdf': _ov(106106285, 50635616, 55470669, 13750504, 92355781, 2, 'P2目視確認'),
    '102820_0018.pdf': _ov(48124453, 48123998, 455, 3036920, 45087533, 2, 'P2目視確認'),
    '103860_0040.pdf': _ov(64918260, 60158116, 4760144, 36184560, 28733700, 2, 'P2目視確認'),
    '105540_0005.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0円手書き確認'),
    '003530_0023.pdf': _ov(45883374, 27953251, 17930123, 18188007, 27695367, 2, 'P2目視確認'),
    '103890_0032.pdf': _ov(95037206, 73147099, 21890107, 15483316, 79553890, 2, 'P2目視確認'),
    '105370_0006.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0円印刷確認'),
    '101090_0007.pdf': _ov(0, 0, 0, 0, 0, 2, 'P2全項目0円印刷確認'),
    '103020_0079.pdf': _ov(250215836, 160127398, 90088438, 122173524, 128042312, 2, 'P2目視確認'),
    '104590_0032.pdf': _ov(127067496, 124189967, 2877529, 40140646, 86926850, 2, 'P2目視確認'),
    '101480_0029.pdf': _ov(21948746, 2405598, 19543148, 20251834, 1696912, 2, 'P2目視確認'),
    '104340_0017.pdf': _ov(23564941, 12963360, 10601581, 4115328, 19449613, 2, 'P2目視確認'),
    '102760_0030.pdf': _ov(71110993, 33475219, 37635774, 27192439, 43918554, 2, 'P2目視確認'),
    '001860_0032.pdf': _ov(149611000, 90319221, 59291779, 19978489, 129632511, 2, 'P2マス目9桁目視確認'),
    '104370_0008.pdf': _ov(2120154, 2120018, 136, 117750, 2002404, 2, 'P2マス目目視確認'),
    '102910_0006.pdf': _ov(1791953, 1791953, 0, 0, 1791953, 2, 'P2手書きマス目値確認'),
    '104400_0056.pdf': _ov(136666959, 96117375, 40549584, 85320390, 51346569, 2, 'P2二重線訂正上段確定値9桁目視確認'),
    '003410_0027.pdf': _ov(38431497, 16033024, 22398473, 18116384, 20315113, 2, 'P2目視確認'),
    '001040_0028.pdf': _ov(7891538, 834692, 7056846, 6837416, 1054122, 2, 'P2目視確認'),
    '104880_0038.pdf': _ov(19726504, 5261997, 14464507, 13756874, 5969630, 2, 'P2手書き二重線訂正確認'),
    '104560_0031.pdf': _ov(4508111, 1867737, 2640374, 2722236, 1785875, 2, 'P2目視確認'),
    '003880_0029.pdf': _ov(31096230, 15093856, 16002374, 19959946, 11136284, 2, 'P2手書き二重線訂正確認'),
    '103620_0018.pdf': _ov(5726829, 1436779, 4290050, 2776732, 2950097, 2, 'P2目視確認'),
    '104650_0019.pdf': _ov(8611000, 0, 8611000, 6324798, 2286202, 2, 'P2手書き二重線訂正確認'),
    '101860_0028.pdf': _ov(277320103, 253334071, 23986032, 24934102, 252386001, 2, 'P2目視確認'),
    '101210_0009.pdf': _ov(818634, 818582, 52, 140660, 677974, 2, 'P2目視確認'),
    '104810_0030.pdf': _ov(38964640, 11036758, 27927882, 37823723, 1140917, 2, 'P2手書き二重線訂正確認'),
    '104960_0019.pdf': _ov(17396119, 9455767, 7940352, 11184439, 6211680, 2, 'P2目視確認'),
    '105000_0058.pdf': _ov(201548849, 145058716, 56490133, 63143204, 138405645, 2, 'P2マス目9桁目視確認'),
    '103250_0027.pdf': _ov(118846507, 113737393, 5109114, 18454905, 100391602, 2, 'P2目視確認'),
    '102490_0040.pdf': _ov(150672866, 130694727, 19978139, 26688558, 123984308, 2, 'P2目視確認'),
    '005160_0022.pdf': _ov(14067971, 3402376, 10665595, 8696706, 5371265, 2, 'P2目視確認'),
    '105130_0013.pdf': _ov(65298091, 43515517, 21782574, 10770664, 54527427, 2, 'P2網掛けセル目視確認'),
    '105070_0006.pdf': _ov(11, 11, 0, 0, 11, 2, 'P2少額目視確認'),
    '105200_0041.pdf': _ov(23187611, 2497503, 20690108, 22777802, 409809, 2, 'P2目視確認'),
    '102010_0019.pdf': _ov(14067712, 2987561, 11080151, 12095300, 1972412, 2, 'P2目視確認'),
    '104920_0055.pdf': _ov(9598107, 2828043, 6770064, 8724128, 873979, 2, 'P2目視確認'),
    '101120_0016.pdf': _ov(1939850, 939774, 1000076, 1090612, 849238, 2, 'P2目視確認'),
    '105270_0015.pdf': _ov(2171291, 1236485, 934806, 604125, 1567166, 2, 'P2手書きマス目値確認'),
    '102530_0019.pdf': _ov(38787127, 37694739, 1092388, 8198300, 30588827, 2, 'P2目視確認'),
    '105570_0022.pdf': _ov(42658757, 29578747, 13080010, 32821037, 9837720, 2, 'P2マス目目視確認'),
}


def extract_all_finance(
    map_json_path=DEFAULT_OUT_JSON,
    map_csv_path=DEFAULT_OUT_CSV,
    cache_path=DEFAULT_FINANCE_CACHE,
    summary_js_path=DEFAULT_SUMMARY_JS,
    reports_dir=DEFAULT_REPORTS_DIR,
    limit=None,
    use_cache=True,
):
    """
    seijishikin_member_map.json 内の国会議員 ID 紐づけ済み PDF の 2 ページ目収支総括表を
    OCR 解析・恒等式検算し、JSON / CSV / seijishikin_summary.js を一括更新する。
    """
    with open(map_json_path, 'r', encoding='utf-8') as f:
        map_obj = json.load(f)
    records = map_obj.get('records', [])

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
        pdf_path = os.path.join(BASE_DIR, r.get('local_path', f'seijishikin_reports/SS20251128/pdfs/{fn}'))
        if is_valid_existing_pdf(pdf_path):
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

    for fn, pdf_path in matched_targets:
        fsize = os.path.getsize(pdf_path)
        file_sizes[fn] = fsize
        cached = cache.get(fn) if use_cache else None
        if cached and cached.get('file_size') == fsize and isinstance(cached.get('finance'), dict):
            finance_by_pdf[fn] = cached['finance']
            cache_hits += 1
        else:
            to_process.append((fn, pdf_path))

    print(
        f"[収支抽出準備] 紐づけ済PDF: {len(matched_targets)} 件 "
        f"(キャッシュヒット: {cache_hits} 件 / 新規解析対象: {len(to_process)} 件)"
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

        # map_obj に統合（検証済みオーバーライドがあれば優先適用）
        ver_counts = {}
        unverified_list = []
        for r in records:
            if not r.get('diet_member_id'):
                continue
            fn = r['pdf_filename']
            fin = VERIFIED_FINANCE_OVERRIDES.get(fn) or finance_by_pdf.get(fn)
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

        map_obj.setdefault('summary', {})['finance_extraction'] = {
            'processed_matched_orgs': len(matched_targets),
            'verification_counts': ver_counts,
        }

        summary_payload = build_seijishikin_summary_payload(records, source_meta=map_obj.get('source'))

        if limit is None:
            atomic_write_json(map_json_path, map_obj)
            _atomic_write_map_csv(map_csv_path, records)
            write_seijishikin_summary_js(summary_payload, summary_js_path)
            print(f"[更新完了] JSON: {map_json_path}")
            print(f"[更新完了] CSV : {map_csv_path}")
            print(f"[生成完了] JS  : {summary_js_path}")

        print(f"[検算結果サマリー] {json.dumps(ver_counts, ensure_ascii=False)}")
        if unverified_list:
            print(f"[要確認 (partial/unverified)] {len(unverified_list)} 件:")
            for item in unverified_list[:25]:
                print(" ", item)
        return {'verification_counts': ver_counts, 'unverified': unverified_list, 'summary_payload': summary_payload}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description='収支報告書 PDF 2ページ目「収支の総括表」OCR抽出・検算')
    parser.add_argument('--map-json', default=DEFAULT_OUT_JSON, help='入力/更新用マッピング JSON パス')
    parser.add_argument('--map-csv', default=DEFAULT_OUT_CSV, help='更新用マッピング CSV パス')
    parser.add_argument('--summary-js', default=DEFAULT_SUMMARY_JS, help='フロントエンド用 JS 出力パス')
    parser.add_argument('--cache', default=DEFAULT_FINANCE_CACHE, help='収支 OCR キャッシュ JSON パス')
    parser.add_argument('--reports-dir', default=DEFAULT_REPORTS_DIR, help='収支報告書ディレクトリ')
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
    )


if __name__ == '__main__':
    main()
