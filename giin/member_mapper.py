# -*- coding: utf-8 -*-
"""
map_seijishikin_members.py - 政治資金収支報告書 PDF 1枚目 OCR 解析 & 国会議員 ID 紐づけモジュール

ダウンロード済みの総務省 SS20251128 国会議員関係政治団体 収支報告書 PDF の 1 ページ目
（「収支報告書（その1）」右下「国会議員関係政治団体の区分」欄）を画像抽出＋WinRT OCR により読み取り、
公式一覧（index_meta.json）とのクロスチェックおよび member_name_db.json による国会議員 ID 紐づけを実施して、
管理ファイル（seijishikin_member_map.json / seijishikin_member_map.csv）を生成する。
"""

import argparse
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta

import numpy as np
from PIL import Image
from pypdf import PdfReader

from giin.soumu_crawler import is_valid_existing_pdf
from giin.member_name_db import (
    DEFAULT_DB_PATH,
    atomic_write_json,
    generate_variant_names,
    load_diet_members,
    load_member_name_db,
    lookup_member,
    normalize_name,
)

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
DEFAULT_REPORTS_DIR = os.path.join(BASE_DIR, 'seijishikin_reports', 'SS20251128')
DEFAULT_OUT_JSON = os.path.join(BASE_DIR, 'data', 'giin', 'seijishikin_member_map.json')
DEFAULT_OUT_CSV = os.path.join(BASE_DIR, 'data', 'giin', 'seijishikin_member_map.csv')

PS_RENDER_PDF_SCRIPT = r"""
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
        $page = $pdf.GetPage(0)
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

PS_OCR_BATCH_SCRIPT = r"""
param(
    [Parameter(Mandatory=$true)][string]$InputDir,
    [Parameter(Mandatory=$true)][string]$OutputJson
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null

$lang = [Windows.Globalization.Language]::new("ja")
$ocrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if (-not $ocrEngine) {
    throw "Japanese OcrEngine (ja) could not be initialized."
}

$results = @{}
$files = Get-ChildItem -Path $InputDir -Filter *.png | Sort-Object Name

foreach ($file in $files) {
    $stream = $null
    $bitmap = $null
    try {
        $sf = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($file.FullName)) ([Windows.Storage.StorageFile])
        $stream = Await ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $ocrResult = Await ($ocrEngine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

        $words = New-Object System.Collections.ArrayList
        $lines = New-Object System.Collections.ArrayList
        foreach ($line in $ocrResult.Lines) {
            [void]$lines.Add($line.Text)
            foreach ($w in $line.Words) {
                $r = $w.BoundingRect
                [void]$words.Add(@{
                    t = $w.Text
                    x = [math]::Round($r.X, 1)
                    y = [math]::Round($r.Y, 1)
                    w = [math]::Round($r.Width, 1)
                    h = [math]::Round($r.Height, 1)
                })
            }
        }
        $results[$file.Name] = @{
            text = ($lines -join "`n")
            words = $words
            img_w = $bitmap.PixelWidth
            img_h = $bitmap.PixelHeight
        }
    }
    catch {
        $results[$file.Name] = @{
            text = ""
            words = @()
            error = $_.Exception.Message
        }
    }
    finally {
        if ($bitmap) { $bitmap.Dispose() }
        if ($stream) { $stream.Dispose() }
    }
}

$jsonText = $results | ConvertTo-Json -Depth 5 -Compress
[System.IO.File]::WriteAllText($OutputJson, $jsonText, [System.Text.UTF8Encoding]::new($false))
"""


def remove_horizontal_lines_np(gray_img, dark_thresh=160, min_run_ratio=0.18):
    """NumPy を用いて長い水平黒罫線を高速に白(255)へ除去する。"""
    arr = np.array(gray_img, dtype=np.uint8, copy=True)
    h, w = arr.shape
    min_run = max(20, int(w * min_run_ratio))
    dark = arr < dark_thresh

    # 行ごとの暗い画素数が min_run 未満の行は即スキップ
    row_counts = dark.sum(axis=1)
    cand_rows = np.where(row_counts >= min_run)[0]
    for y in cand_rows:
        row = dark[y]
        # 連続ラン長を高速検出
        padded = np.empty(w + 2, dtype=np.uint8)
        padded[0] = 0
        padded[1:-1] = row
        padded[-1] = 0
        diffs = np.diff(padded.astype(np.int8))
        starts = np.where(diffs == 1)[0]
        ends = np.where(diffs == -1)[0]
        for s, e in zip(starts, ends):
            if (e - s) >= min_run:
                arr[y, s:e] = 255
    return Image.fromarray(arr, mode='L')


def save_dual_crops_from_image(im, filename_stem, crop_dir, include_d=False):
    """
    正規化済み（A4横長）の1ページ目画像からクロップ A / C（必要時は D）を保存し、
    座標逆変換メタデータを返す。
    """
    w, h = im.size
    if im.mode != 'L':
        im = im.convert('L')

    meta = {'w': w, 'h': h}

    if not include_d:
        # Crop A: 右下ボックス全体（0.675..0.99, 0.45..0.88）、水平線除去＋0.65x
        ax0, ay0, ax1, ay1 = int(w * 0.675), int(h * 0.45), int(w * 0.99), int(h * 0.88)
        crop_a = remove_horizontal_lines_np(im.crop((ax0, ay0, ax1, ay1)))
        scale_a = 0.65
        crop_a_s = crop_a.resize((int(crop_a.width * scale_a), int(crop_a.height * scale_a)), Image.Resampling.LANCZOS)
        crop_a_s.save(os.path.join(crop_dir, f'{filename_stem}_A.png'))
        meta['A'] = (ax0, ay0, scale_a)

        # Crop C: 値欄クローズアップ（0.78..0.985, 0.49..0.85）、水平線削除なし＋0.65x
        cx0, cy0, cx1, cy1 = int(w * 0.78), int(h * 0.49), int(w * 0.985), int(h * 0.85)
        crop_c = im.crop((cx0, cy0, cx1, cy1))
        scale_c = 0.65
        crop_c_s = crop_c.resize((int(crop_c.width * scale_c), int(crop_c.height * scale_c)), Image.Resampling.LANCZOS)
        crop_c_s.save(os.path.join(crop_dir, f'{filename_stem}_C.png'))
        meta['C'] = (cx0, cy0, scale_c)
    else:
        # Crop D: 2段階補完用 (名)列クローズアップ（0.84..0.975, 0.48..0.74）+ 白パディング
        dx0, dy0, dx1, dy1 = int(w * 0.84), int(h * 0.48), int(w * 0.975), int(h * 0.74)
        crop_d = im.crop((dx0, dy0, dx1, dy1))
        scale_d = 0.85
        crop_d_s = crop_d.resize((int(crop_d.width * scale_d), int(crop_d.height * scale_d)), Image.Resampling.LANCZOS)
        pad = 60
        padded = Image.new('L', (crop_d_s.width + pad * 2, crop_d_s.height + pad * 2), 255)
        padded.paste(crop_d_s, (pad, pad))
        padded.save(os.path.join(crop_dir, f'{filename_stem}_D.png'))
        meta['D'] = (dx0, dy0, scale_d, pad)

    return meta


def normalize_page0_image_pypdf(pdf_path):
    """
    pypdf を用いて 1 ページ目の画像を抽出し、PDF の rotation 属性を適用して横向き画像にする。
    JBIG2 等で pypdf がデコードできない場合は None を返す。
    """
    reader = PdfReader(pdf_path)
    p0 = reader.pages[0]
    rot = p0.rotation or 0
    try:
        imgs = list(p0.images)
    except Exception:
        return None
    if not imgs:
        return None
    best = max(imgs, key=lambda item: len(item.data))
    im = Image.open(io.BytesIO(best.data))
    if rot:
        im = im.rotate(-rot, expand=True)
    return im


def run_winrt_render_batch(pdf_png_pairs, tmp_dir):
    """JBIG2 等で pypdf 抽出できなかった PDF 群を Windows.Data.Pdf で一括 PNG 化する。"""
    if not pdf_png_pairs:
        return
    manifest_path = os.path.join(tmp_dir, '_render_manifest.json')
    ps_path = os.path.join(tmp_dir, '_render_pdf.ps1')
    payload = [{'pdf': os.path.abspath(pdf), 'png': os.path.abspath(png)} for pdf, png in pdf_png_pairs]
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)
    with open(ps_path, 'w', encoding='utf-8') as f:
        f.write(PS_RENDER_PDF_SCRIPT)

    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps_path, '-ManifestJson', manifest_path],
        check=True
    )


def run_winrt_ocr_batch(input_dir, output_json, tmp_dir):
    """指定ディレクトリ内の *.png を WinRT OCR (ja) で一括認識し、JSON を読み込む。"""
    pngs = [fn for fn in os.listdir(input_dir) if fn.lower().endswith('.png')]
    if not pngs:
        return {}
    ps_path = os.path.join(tmp_dir, '_ocr_batch.ps1')
    with open(ps_path, 'w', encoding='utf-8') as f:
        f.write(PS_OCR_BATCH_SCRIPT)

    subprocess.run(
        ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps_path, '-InputDir', input_dir, '-OutputJson', output_json],
        check=True
    )
    with open(output_json, 'r', encoding='utf-8') as f:
        return json.load(f)


def words_to_page_norm(ocr_item, x0, y0, scale, page_w, page_h, pad=0):
    """OCR 単語座標を元ページ全体に対する正規化座標 (0.0〜1.0) に変換する。"""
    out = []
    for wd in (ocr_item or {}).get('words', []):
        x_in_crop = (wd['x'] - pad) / scale
        y_in_crop = (wd['y'] - pad) / scale
        w_in_crop = wd['w'] / scale
        h_in_crop = wd['h'] / scale
        xc = (x0 + x_in_crop + w_in_crop / 2.0) / page_w
        yc = (y0 + y_in_crop + h_in_crop / 2.0) / page_h
        out.append({
            't': wd['t'],
            'xc': xc,
            'yc': yc,
            'x0': (x0 + x_in_crop) / page_w,
            'x1': (x0 + x_in_crop + w_in_crop) / page_w,
        })
    return out


_LABEL_NOISE_CHARS = set('()（）・.,。、|「」『』[]【】')
_SINGLE_LABEL_WORDS = {'の', '氏', '名', '類', '別', '職', '者', '目', '姓', '(', ')', '（', '）'}
_FOOTER_STOP_KEYWORDS = ('特例の適用期間', '適用期間', '国会議員関係政治団体に関する')


def _clean_extracted_name(raw_text):
    """抽出した氏名文字列の前後ノイズ・記号・句読点を除去する。"""
    if not raw_text:
        return ''
    txt = normalize_name(raw_text)
    # 末尾の点・記号除去
    txt = re.sub(r'^[\s\u3000()（）・.,。、|「」『』:：;；\-_=+※]+', '', txt)
    txt = re.sub(r'[\s\u3000()（）・.,。、|「」『』:：;；\-_=+※]+$', '', txt)
    # 「(現職)」「(候補者等)」等が混入した場合は除去
    txt = re.sub(r'\(?現職\)?|\(?候補者等\)?', '', txt)
    # 前方の「氏名」「の氏名」「候補者の氏名」「(2人目)」「(3人目)」残骸を除去
    txt = re.sub(r'^(?:公職の候補者|公職の|候補者の氏名|候補者の|の?氏名|(?:2|3)人目)+', '', txt)
    if txt in ('補者', '候補者', '候補', '候補者の氏名', '公職の種類'):
        return ''
    # 氏名と無関係な数字のみや記号のみは除外
    if not txt or re.fullmatch(r'[0-9A-Za-z\-]+', txt):
        return ''
    if len(txt) == 1 and txt in _LABEL_NOISE_CHARS:
        return ''
    return txt


def _clean_extracted_office(raw_text):
    """抽出した公職の種類を正規化する。"""
    txt = normalize_name(raw_text)
    if '衆議院' in txt:
        return '衆議院議員'
    if '参議院' in txt:
        return '参議院議員'
    return ''


def _group_rows_by_y(words, y_tol=0.009):
    """正規化ワードリストを Y 中心座標の近さで視覚行にグループ化する。"""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda w: (w['yc'], w['xc']))
    rows = []
    for w in sorted_words:
        if not rows:
            rows.append([w])
        else:
            avg_y = sum(item['yc'] for item in rows[-1]) / len(rows[-1])
            if abs(w['yc'] - avg_y) <= y_tol:
                rows[-1].append(w)
            else:
                rows.append([w])
    for r in rows:
        r.sort(key=lambda w: w['xc'])
    return rows


def _extract_row_value_words(row_words):
    """
    1行のワード列から左側のフォームラベル（の/氏/名/種類/(2人目)/(3人目)/公職の候補(者) 等）を
    位置ベースで切り離し、値部分のワード列とラベルテキスト、およびラベル終端Xを返す。
    """
    row_text_all = ''.join(w['t'] for w in row_words)
    left_scan = [w for w in row_words if w['xc'] < 0.86]
    left_str = ''.join(w['t'] for w in left_scan)

    is_2nd_or_3rd = any(k in left_str for k in ('2人目', '3人目', '２人目', '３人目'))
    is_name_label = (
        ('氏名' in left_str)
        or ('氏' in left_str and '名' in left_str)
        or ('の' in left_str and '名' in left_str and row_words and row_words[0]['xc'] < 0.78)
        or is_2nd_or_3rd
    )
    is_office_label = ('公職' in left_str and '種' in left_str) or '種類' in left_str
    is_cand_header = (
        not is_name_label
        and not is_office_label
        and ('(姓)' not in row_text_all and '（姓）' not in row_text_all)
        and ('公職の候補' in left_str or ('候補' in left_str and '別' not in left_str and row_words and row_words[0]['xc'] < 0.76))
    )

    if not is_name_label and not is_office_label and not is_cand_header:
        return row_text_all, [w for w in row_words if w['xc'] >= 0.765], 0.765

    # ラベルキーワードの右端位置（label_end_xc）を検出
    label_end_xc = 0.0
    if is_name_label:
        # まず '氏名' または '名' または '2人目)' が終わる最後のトークンを探す（xc < 0.86 内）
        for w in row_words:
            if w['xc'] >= 0.86:
                break
            t = w['t']
            if t in ('の', '氏', '名', 'つ', '(', ')', '（', '）', '2', '3', '人', '目', '２', '３', '者') or '氏名' in t or '人目' in t:
                label_end_xc = max(label_end_xc, w['xc'])
            elif '公職' in t or '候補' in t or '届出' in t or '別' in t:
                label_end_xc = max(label_end_xc, w['xc'])
        # もし '公職の候補者の氏名' (田村憲久パターンなど、氏名ラベル自体が 0.85 まで及ぶ場合)
        if '公職の候補者の氏名' in left_str:
            for w in row_words:
                if w['t'] == '名' or '氏名' in w['t']:
                    label_end_xc = max(label_end_xc, w['xc'])
        if label_end_xc == 0.0:
            label_end_xc = 0.79
    elif is_office_label:
        for w in row_words:
            if w['xc'] >= 0.90:
                break
            t = w['t']
            if t in ('公', '職', 'の', '種', '類') or '種類' in t or '公職' in t:
                label_end_xc = max(label_end_xc, w['xc'])
            elif '公職の種類' in left_str and ('現職' in left_str or '候補者の別' in left_str) and t in ('(', ')', '現', '職', '・', '候', '補', '者', '別'):
                label_end_xc = max(label_end_xc, w['xc'])
        if label_end_xc == 0.0:
            label_end_xc = 0.79
    elif is_cand_header:
        for w in row_words:
            if w['xc'] >= 0.815:
                break
            t = w['t']
            if t in ('公', '職', 'の', '候', '補', '者', ':', '翁', '補', '喜') or '候補' in t or '公職' in t or t == '補者':
                label_end_xc = max(label_end_xc, w['xc'])
        if label_end_xc == 0.0:
            label_end_xc = 0.78

    label_words = [w for w in row_words if w['xc'] <= label_end_xc + 0.002]
    val_words = [w for w in row_words if w['xc'] > label_end_xc + 0.006]
    while val_words and val_words[0]['xc'] < 0.835 and (
        val_words[0]['t'] in _SINGLE_LABEL_WORDS or val_words[0]['t'] in ('補者', '候補者', '候補')
    ):
        val_words.pop(0)
    return ''.join(w['t'] for w in label_words), val_words, label_end_xc


def _merge_a_and_c_value_words(val_words_a, wc, y_center, label_end_x=0.795):
    """
    A（全体枠）の値ワードと、C（値欄クローズアップ）の同 Y 帯ワードを比較し、
    欠落のないほう（または統合結果）を採用する。
    """
    txt_a = _clean_extracted_name(''.join(w['t'] for w in val_words_a))
    if not wc:
        return txt_a

    # C はラベル「名」を含む場合があるため、A 側と同じ label_end_x より右のみ抽出
    min_x = label_end_x + 0.006
    c_words = [
        w for w in wc
        if abs(w['yc'] - y_center) <= 0.011 and w['xc'] >= min_x
    ]
    c_words.sort(key=lambda w: w['xc'])
    while c_words and c_words[0]['xc'] < 0.835 and c_words[0]['t'] in _SINGLE_LABEL_WORDS:
        c_words.pop(0)
    txt_c = _clean_extracted_name(''.join(w['t'] for w in c_words))

    if not txt_c:
        return txt_a
    if not txt_a:
        return txt_c
    # 「安住」vs「安住淳」のように一方が接頭・部分一致して他方が長い場合は長い方を採用
    if txt_c.startswith(txt_a) and len(txt_c) > len(txt_a):
        return txt_c
    if txt_a.startswith(txt_c) and len(txt_a) > len(txt_c):
        return txt_a
    if len(txt_c) > len(txt_a) + 1:
        return txt_c
    return txt_a


def parse_ocr_candidate_box(words_a, words_c=None, words_d=None):
    """
    ページ全体に対する正規化済み座標を持つ OCR 単語リスト (A, C, 任意で D) から、
    「公職の候補者の氏名」（1人目・2人目・3人目）および「公職の種類」を抽出する。

    Returns:
        dict: {
            'candidate_names': ['逢沢一郎', ...],
            'slots': [{'slot': 1, 'name': ..., 'office_type': ...}, ...],
            'office_types': ['衆議院議員', ...],
            'raw_lines': [...],
        }
    """
    rows_a = _group_rows_by_y(words_a, y_tol=0.009)
    raw_lines = [''.join(w['t'] for w in r) for r in rows_a]

    # 適用期間欄より上のみを解析対象とする
    filtered_rows = []
    for r in rows_a:
        line_str = ''.join(w['t'] for w in r)
        if any(k in line_str for k in _FOOTER_STOP_KEYWORDS):
            break
        filtered_rows.append(r)

    slots = []
    current_slot = None
    seen_slots = set()
    pre_candidate = None  # 「公職の候補(者)」1行目に書かれた氏名の一時バッファ
    pending_office_label = False  # 「公職の種類」ラベル行の次行値（田村憲久パターン）待機フラグ

    for r in filtered_rows:
        y_center = sum(w['yc'] for w in r) / len(r)
        line_str = ''.join(w['t'] for w in r)
        left_part = ''.join(w['t'] for w in r if w['xc'] < 0.84)

        is_2nd = ('2人目' in left_part or '2人' in left_part or '２人目' in left_part)
        is_3rd = ('3人目' in left_part or '3人' in left_part or '３人目' in left_part)
        has_shimei = (
            ('氏名' in left_part)
            or ('氏' in left_part and '名' in left_part)
            or ('の' in left_part and '名' in left_part and r and r[0]['xc'] < 0.78)
            or is_2nd
            or is_3rd
        )
        # 田村憲久パターンのように '公職の候補者の氏名' が 0.85 まであるケース
        if not has_shimei and '公職の候補者の氏名' in line_str:
            has_shimei = True

        has_shurui = ('種類' in left_part) or ('公職' in left_part and '種' in left_part)
        if not has_shurui and '公職の種類' in line_str:
            has_shurui = True

        # 「公職の候補(者)」ヘッダー行（(姓)(名) 無し）に氏名が同席するパターン（今井絵理子/遠藤敬/犬童周作等）
        is_cand_header = (
            not has_shimei
            and not has_shurui
            and ('(姓)' not in line_str and '（姓）' not in line_str)
            and ('公職の候補' in left_part or ('候補' in left_part and '別' not in left_part and r and r[0]['xc'] < 0.76))
        )

        if is_cand_header:
            _, val_words_a, lbl_end_x = _extract_row_value_words(r)
            cand_val = _merge_a_and_c_value_words(val_words_a, words_c, y_center, label_end_x=lbl_end_x)
            # 先頭が「補者」「候補者」等のラベル断片のまま残ったものは無効化（次行の独立氏名を採用させる）
            if (
                cand_val
                and not cand_val.startswith(('補者', '候補者', '者'))
                and not any(k in cand_val for k in ('区分', '政治団体', '規定', '議員', '現職', '候補者', '姓', '名', '種類'))
            ):
                pre_candidate = {'y': y_center, 'name': cand_val}
            else:
                pre_candidate = {'y': y_center, 'name': ''}
            continue

        if has_shimei and not ('候補者' in left_part and '(姓)' in line_str and not left_part.startswith('の')):
            pending_office_label = False
            slot_num = 3 if is_3rd else (2 if is_2nd else 1)
            if slot_num in seen_slots and slot_num == 1:
                slot_num = len(slots) + 1
            seen_slots.add(slot_num)

            _, val_words_a, lbl_end_x = _extract_row_value_words(r)
            name_val = _merge_a_and_c_value_words(val_words_a, words_c, y_center, label_end_x=lbl_end_x)

            # ラベル2行分割パターン（「公職の候補 <氏名>」の直後に「者の氏名」が来る場合）の救済
            if not name_val and slot_num == 1 and pre_candidate and pre_candidate.get('name'):
                if abs(y_center - pre_candidate['y']) <= 0.04:
                    name_val = pre_candidate['name']
            pre_candidate = None

            # D（(名)列補完）がある場合、同じ Y 帯のワードをマージ補完
            if words_d and name_val:
                d_words = sorted([w for w in words_d if abs(w['yc'] - y_center) <= 0.014 and w['xc'] >= 0.84], key=lambda w: w['xc'])
                d_words = [w for w in d_words if w['t'] not in ('(', ')', '名', '姓', '（', '）')]
                d_txt = _clean_extracted_name(''.join(w['t'] for w in d_words))
                if d_txt and d_txt not in name_val:
                    name_val = normalize_name(name_val + d_txt)

            # 値欄が '公職の候補者の氏名' のような上段ヘッダーだった場合に備えて開始Xを控えおく
            below_min_x = 0.77 if '公職の候補者の氏名' in line_str else 0.775
            current_slot = {
                'slot': slot_num,
                'y': y_center,
                'name': name_val,
                'office_type': '',
                '_below_min_x': below_min_x,
            }
            slots.append(current_slot)
            continue

        if has_shurui:
            _, val_words_a, lbl_end_x = _extract_row_value_words(r)
            office_a = _clean_extracted_office(''.join(w['t'] for w in val_words_a))
            if not office_a and words_c:
                c_words = sorted([w for w in words_c if abs(w['yc'] - y_center) <= 0.011 and w['xc'] >= lbl_end_x + 0.006], key=lambda w: w['xc'])
                office_a = _clean_extracted_office(''.join(w['t'] for w in c_words))
            if current_slot is not None and not current_slot['office_type'] and office_a:
                current_slot['office_type'] = office_a
                pending_office_label = False
            elif current_slot is not None and not current_slot['office_type']:
                pending_office_label = True
            continue

        # 「公職の候補(者)」ヘッダー行と「の氏名」行の間に名前行が挟まるパターン（上野蛍等）
        if pre_candidate is not None and not pre_candidate.get('name'):
            if abs(y_center - pre_candidate['y']) <= 0.03 and not any(k in left_part for k in ('区分', '規定', '種類', '現職', '特例')):
                val_only = [w for w in r if w['xc'] >= 0.765]
                cand = _merge_a_and_c_value_words(val_only, words_c, y_center, label_end_x=0.76)
                if cand and not any(k in cand for k in ('議員', '現職', '候補者', '姓', '名')):
                    pre_candidate['name'] = cand
                    continue

        # 「公職の種類」ラベル直下の独立行に「衆議院議員」等が書かれるパターン（田村憲久等）
        if pending_office_label and current_slot is not None and not current_slot['office_type']:
            office_below = _clean_extracted_office(''.join(w['t'] for w in r if w['xc'] >= 0.765))
            if office_below:
                current_slot['office_type'] = office_below
                pending_office_label = False
                continue

        # 氏名ラベル行の直下に独立行で書かれているケース（赤松健、田村憲久等）
        if current_slot is not None and not current_slot['name'] and not current_slot['office_type']:
            if abs(y_center - current_slot['y']) <= 0.055 and not any(k in left_part for k in ('候補者', '現職', '特例', '適用', '届出')):
                min_x = current_slot.get('_below_min_x', 0.77)
                val_only = [w for w in r if w['xc'] >= min_x]
                cand = _merge_a_and_c_value_words(val_only, words_c, y_center, label_end_x=min_x - 0.01)
                if cand and not any(k in cand for k in ('議員', '現職', '候補者', '姓', '名')):
                    current_slot['name'] = cand

    # 一時内部キーを削除し、名前が入っているスロットのみをリスト化
    valid_names = []
    office_types = []
    for s in slots:
        s.pop('_below_min_x', None)
        if s['name']:
            valid_names.append(s['name'])
            if s['office_type']:
                office_types.append(s['office_type'])

    return {
        'candidate_names': valid_names,
        'slots': slots,
        'office_types': office_types,
        'raw_lines': raw_lines,
    }


def _name_variants_set(name):
    n = normalize_name(name)
    if not n:
        return set()
    return {n} | set(generate_variant_names(n))


def verify_ocr_against_index(ocr_names, index_name):
    """
    PDF 1枚目 OCR 抽出氏名リストと公式一覧（index_candidate_name）を照合する。
    """
    idx_norm = normalize_name(index_name)
    if not ocr_names:
        return 'index_fallback', idx_norm

    idx_variants = _name_variants_set(idx_norm)

    # 1. 完全一致または異体字一致
    for nm in ocr_names:
        nm_variants = _name_variants_set(nm)
        if idx_variants & nm_variants:
            return 'exact', nm

    # 2. 部分一致（例: OCR='逢沢' vs index='逢沢一郎', または 2文字以上の共通部分/姓一致）
    for nm in ocr_names:
        nm_norm = normalize_name(nm)
        if len(nm_norm) >= 2 and (nm_norm in idx_norm or idx_norm.startswith(nm_norm)):
            return 'partial', nm
        # 2文字以上先頭または末尾が重なる場合（1文字誤認など）
        common_chars = sum(1 for ch in nm_norm if ch in idx_norm)
        if len(nm_norm) >= 2 and common_chars >= max(2, len(idx_norm) - 1):
            return 'partial', nm

    return 'mismatch_or_fallback', ocr_names[0]


def office_type_to_house(office_type):
    if '衆議院' in (office_type or ''):
        return '衆議院'
    if '参議院' in (office_type or ''):
        return '参議院'
    return None


def resolve_member_match(ocr_names, ocr_office_types, index_name, house, db):
    """
    PDF 1枚目 OCR 抽出結果と公式一覧氏名を突合し、member_name_db.json を用いて国会議員 ID を決定する。
    OCR 氏名が一覧氏名と相違して別の現職議員（例: 103520_0055.pdf の 611 辻元清美）に一致する場合は、
    PDF 1枚目記載実体を優先し matched_pdf_ocr_override として紐づける。
    """
    ocr_status, matched_ocr_name = verify_ocr_against_index(ocr_names, index_name)
    db_hit = None
    match_override_pdf_ocr = False

    if ocr_status == 'exact' and matched_ocr_name:
        db_hit = lookup_member(matched_ocr_name, house=house, db=db)
    elif ocr_status == 'mismatch_or_fallback' and ocr_names:
        ocr_house = office_type_to_house(ocr_office_types[0] if ocr_office_types else '') or house
        ocr_hit = lookup_member(ocr_names[0], house=ocr_house, db=db)
        if ocr_hit is not None:
            idx_hit = lookup_member(index_name, house=house, db=db)
            if idx_hit and idx_hit['id'] == ocr_hit['id']:
                ocr_status = 'exact'
                matched_ocr_name = ocr_names[0]
                db_hit = ocr_hit
            else:
                db_hit = ocr_hit
                match_override_pdf_ocr = True

    if db_hit is None and not match_override_pdf_ocr:
        db_hit = lookup_member(index_name, house=house, db=db)

    if db_hit is None:
        return ocr_status, matched_ocr_name, None, 'unmatched_not_current_member'

    match_status = 'matched_pdf_ocr_override' if match_override_pdf_ocr else f"matched_{db_hit['match_type']}"
    return ocr_status, matched_ocr_name, db_hit, match_status


def map_all_reports(
    reports_dir=DEFAULT_REPORTS_DIR,
    db_path=DEFAULT_DB_PATH,
    out_json=DEFAULT_OUT_JSON,
    out_csv=DEFAULT_OUT_CSV,
    limit=None,
    use_cache=True,
    fiscal_year=None,
):
    """
    ダウンロード済みの正常 PDF を検証し、OCR キャッシュ (ocr_cache.json) を活用した差分 OCR・
    公式一覧クロスチェック・member_name_db 照合を行い seijishikin_member_map.json / .csv を生成する。
    """
    meta_path = os.path.join(reports_dir, 'index_meta.json')
    pdfs_dir = os.path.join(reports_dir, 'pdfs')
    cache_path = os.path.join(reports_dir, 'ocr_cache.json')
    tmp_dir = os.path.join(reports_dir, '_tmp_ocr')

    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"一覧メタデータが見つかりません: {meta_path}")

    with open(meta_path, 'r', encoding='utf-8') as f:
        index_meta = json.load(f)

    release_id = index_meta.get('release_id') or os.path.basename(os.path.normpath(reports_dir)) or 'SS20251128'
    entries = index_meta.get('entries', [])
    if limit is not None:
        entries = entries[:limit]

    db = load_member_name_db(db_path)
    data_js_path = os.path.join(BASE_DIR, db.get('source', 'data.js'))
    party_by_id = {}
    if os.path.exists(data_js_path):
        for m in load_diet_members(data_js_path):
            party_by_id[str(m.get('id', ''))] = m.get('party', '')

    ocr_cache = {}
    if use_cache and os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                ocr_cache = json.load(f)
        except Exception as exc:
            print(f"[警告] OCR キャッシュの読み込みをスキップしました: {exc}", file=sys.stderr)
            ocr_cache = {}

    if os.path.exists(tmp_dir):
        shutil.rmtree(tmp_dir, ignore_errors=True)
    os.makedirs(tmp_dir, exist_ok=True)
    crop_dir_s1 = os.path.join(tmp_dir, 'stage1')
    crop_dir_s2 = os.path.join(tmp_dir, 'stage2')
    jbig_dir = os.path.join(tmp_dir, 'jbig')
    os.makedirs(crop_dir_s1, exist_ok=True)
    os.makedirs(crop_dir_s2, exist_ok=True)
    os.makedirs(jbig_dir, exist_ok=True)

    try:
        # ユニーク PDF ファイル一覧収集 & ダウンロード完了・正常性検証
        unique_pdfs = []
        seen_fn = set()
        for e in entries:
            fn = e['pdf_filename']
            if fn not in seen_fn:
                seen_fn.add(fn)
                unique_pdfs.append(fn)

        valid_pdfs = []
        pending_pdfs = set()
        file_sizes = {}
        parsed_by_pdf = {}
        to_ocr_pdfs = []
        ocr_cache_hits = 0

        for fn in unique_pdfs:
            pdf_path = os.path.join(pdfs_dir, fn)
            if not is_valid_existing_pdf(pdf_path):
                pending_pdfs.add(fn)
                continue
            valid_pdfs.append(fn)
            fsize = os.path.getsize(pdf_path)
            file_sizes[fn] = fsize

            cached = ocr_cache.get(fn) if use_cache else None
            if cached and cached.get('file_size') == fsize and isinstance(cached.get('parsed'), dict):
                parsed_by_pdf[fn] = cached['parsed']
                ocr_cache_hits += 1
            else:
                to_ocr_pdfs.append(fn)

        print(
            f"[PDF 検証] 全 {len(unique_pdfs)} 件 -> 完了済正常PDF: {len(valid_pdfs)} 件 / "
            f"未取得: {len(pending_pdfs)} 件 (OCR キャッシュヒット: {ocr_cache_hits} 件 / 新規OCR対象: {len(to_ocr_pdfs)} 件)"
        )

        jbig_pairs = []
        crop_meta_map = {}
        extract_errors = {}

        if to_ocr_pdfs:
            for idx, fn in enumerate(to_ocr_pdfs, start=1):
                pdf_path = os.path.join(pdfs_dir, fn)
                stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                try:
                    im = normalize_page0_image_pypdf(pdf_path)
                except Exception as exc:
                    im = None
                    extract_errors[fn] = str(exc)

                if im is not None:
                    crop_meta_map[fn] = save_dual_crops_from_image(im, stem, crop_dir_s1, include_d=False)
                else:
                    out_png = os.path.join(jbig_dir, f'{stem}.png')
                    jbig_pairs.append((pdf_path, out_png))

                if idx % 150 == 0 or idx == len(to_ocr_pdfs):
                    print(f"  pypdf 抽出進捗: {idx}/{len(to_ocr_pdfs)} (WinRT レンダリング待機: {len(jbig_pairs)} 件)")

            if jbig_pairs:
                print(f"[JBIG2/描画フォールバック] Windows.Data.Pdf で {len(jbig_pairs)} 件を一括レンダリング中...")
                run_winrt_render_batch(jbig_pairs, tmp_dir)
                for pdf_path, png_path in jbig_pairs:
                    fn = os.path.basename(pdf_path)
                    stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                    if os.path.exists(png_path):
                        im = Image.open(png_path)
                        crop_meta_map[fn] = save_dual_crops_from_image(im, stem, crop_dir_s1, include_d=False)
                        extract_errors.pop(fn, None)
                    else:
                        extract_errors[fn] = 'winrt_render_failed'

            print("[Stage 1 WinRT OCR] 差分クロップを一括 OCR 実行中...")
            ocr_s1_json = os.path.join(tmp_dir, 'ocr_stage1.json')
            ocr_s1 = run_winrt_ocr_batch(crop_dir_s1, ocr_s1_json, tmp_dir)

            stage2_candidates = []
            entries_by_fn = {}
            for e in entries:
                entries_by_fn.setdefault(e['pdf_filename'], []).append(e)

            for fn in to_ocr_pdfs:
                cm = crop_meta_map.get(fn)
                if not cm:
                    parsed_by_pdf[fn] = {'candidate_names': [], 'slots': [], 'office_types': [], 'raw_lines': []}
                    continue
                stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                wa = words_to_page_norm(ocr_s1.get(f'{stem}_A.png'), *cm['A'], cm['w'], cm['h'])
                wc = words_to_page_norm(ocr_s1.get(f'{stem}_C.png'), *cm['C'], cm['w'], cm['h'])
                parsed = parse_ocr_candidate_box(wa, wc)
                parsed_by_pdf[fn] = parsed

                expected_names = [e['index_candidate_name'] for e in entries_by_fn.get(fn, [])]
                has_exact = any(verify_ocr_against_index(parsed['candidate_names'], ex)[0] == 'exact' for ex in expected_names)
                if not has_exact:
                    stage2_candidates.append(fn)

            if stage2_candidates:
                print(f"[Stage 2 補完 OCR] 完全一致未達 {len(stage2_candidates)} 件に対し (名)列クローズアップ OCR を実行中...")
                for fn in stage2_candidates:
                    stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                    jbig_png = os.path.join(jbig_dir, f'{stem}.png')
                    if os.path.exists(jbig_png):
                        im = Image.open(jbig_png)
                    else:
                        im = normalize_page0_image_pypdf(os.path.join(pdfs_dir, fn))
                    if im is not None:
                        d_meta = save_dual_crops_from_image(im, stem, crop_dir_s2, include_d=True)
                        crop_meta_map[fn]['D'] = d_meta['D']

                ocr_s2_json = os.path.join(tmp_dir, 'ocr_stage2.json')
                ocr_s2 = run_winrt_ocr_batch(crop_dir_s2, ocr_s2_json, tmp_dir)

                for fn in stage2_candidates:
                    cm = crop_meta_map.get(fn, {})
                    if 'D' not in cm:
                        continue
                    stem = fn[:-4] if fn.lower().endswith('.pdf') else fn
                    wa = words_to_page_norm(ocr_s1.get(f'{stem}_A.png'), *cm['A'], cm['w'], cm['h'])
                    wc = words_to_page_norm(ocr_s1.get(f'{stem}_C.png'), *cm['C'], cm['w'], cm['h'])
                    dx0, dy0, d_sc, d_pad = cm['D']
                    wd = words_to_page_norm(ocr_s2.get(f'{stem}_D.png'), dx0, dy0, d_sc, cm['w'], cm['h'], pad=d_pad)
                    parsed_by_pdf[fn] = parse_ocr_candidate_box(wa, wc, wd)

            # 新規 OCR 結果をキャッシュへ反映してアトミック保存
            for fn in to_ocr_pdfs:
                if fn not in extract_errors and fn in parsed_by_pdf:
                    ocr_cache[fn] = {
                        'file_size': file_sizes[fn],
                        'parsed': parsed_by_pdf[fn],
                    }
            atomic_write_json(cache_path, ocr_cache)
            print(f"[キャッシュ更新] {cache_path} (登録計: {len(ocr_cache)} 件)")

        # 全レコードの突合 & member_name_db.json による ID 紐づけ
        mapped_records = []
        ocr_stats = {'exact': 0, 'partial': 0, 'index_fallback': 0, 'mismatch_or_fallback': 0, 'pending_download': 0}
        match_stats = {}
        matched_member_ids = set()

        for e in entries:
            fn = e['pdf_filename']
            index_name = e.get('index_candidate_name', '')
            office_type = e.get('office_type', '')

            if fn in pending_pdfs:
                ocr_stats['pending_download'] += 1
                match_status = 'pending_download'
                match_stats[match_status] = match_stats.get(match_status, 0) + 1
                mapped_records.append({
                    'row_index': e.get('row_index'),
                    'pdf_filename': fn,
                    'pdf_status': 'pending_download',
                    'local_path': e.get('local_rel_path', f'seijishikin_reports/{release_id}/pdfs/{fn}'),
                    'source_url': e.get('source_url', ''),
                    'org_name': e.get('org_name', ''),
                    'org_category': e.get('org_category', ''),
                    'office_type': office_type,
                    'index_candidate_name': index_name,
                    'pdf_ocr_candidate_names': [],
                    'pdf_ocr_slots': [],
                    'ocr_verified': 'pending_download',
                    'diet_member_id': None,
                    'diet_member_name': '',
                    'diet_member_house': '',
                    'diet_member_party': '',
                    'match_status': match_status,
                    'additional_matched_members': [],
                })
                continue

            parsed = parsed_by_pdf.get(fn, {})
            ocr_names = parsed.get('candidate_names', [])
            ocr_office_types = parsed.get('office_types', [])
            house = office_type_to_house(office_type)

            ocr_status, matched_ocr_name, db_hit, match_status = resolve_member_match(
                ocr_names, ocr_office_types, index_name, house, db
            )
            ocr_stats[ocr_status] = ocr_stats.get(ocr_status, 0) + 1

            additional_members = []
            for slot in parsed.get('slots', []):
                sname = slot.get('name', '')
                if not sname or normalize_name(sname) == normalize_name(matched_ocr_name):
                    continue
                if match_status == 'matched_pdf_ocr_override' and normalize_name(sname) == normalize_name(ocr_names[0] if ocr_names else ''):
                    continue
                shouse = office_type_to_house(slot.get('office_type', '')) or house
                shit = lookup_member(sname, house=shouse, db=db)
                additional_members.append({
                    'slot': slot.get('slot'),
                    'ocr_name': sname,
                    'office_type': slot.get('office_type', ''),
                    'diet_member_id': shit['id'] if shit else None,
                    'diet_member_name': shit['official_name'] if shit else None,
                })

            if db_hit:
                mid = db_hit['id']
                matched_member_ids.add(mid)
                diet_name = db_hit['official_name']
                diet_house = db_hit['house']
                diet_party = party_by_id.get(mid, '')
            else:
                mid = None
                diet_name = ''
                diet_house = ''
                diet_party = ''

            match_stats[match_status] = match_stats.get(match_status, 0) + 1

            rec = {
                'row_index': e.get('row_index'),
                'pdf_filename': fn,
                'pdf_status': 'downloaded_valid',
                'local_path': e.get('local_rel_path', f'seijishikin_reports/{release_id}/pdfs/{fn}'),
                'source_url': e.get('source_url', ''),
                'org_name': e.get('org_name', ''),
                'org_category': e.get('org_category', ''),
                'office_type': office_type,
                'index_candidate_name': index_name,
                'pdf_ocr_candidate_names': ocr_names,
                'pdf_ocr_slots': parsed.get('slots', []),
                'ocr_verified': ocr_status,
                'diet_member_id': mid,
                'diet_member_name': diet_name,
                'diet_member_house': diet_house,
                'diet_member_party': diet_party,
                'match_status': match_status,
                'additional_matched_members': additional_members,
            }
            if fn in extract_errors:
                rec['extract_error'] = extract_errors[fn]
            mapped_records.append(rec)

        jst = timezone(timedelta(hours=9))
        matched_records_count = sum(1 for r in mapped_records if r['diet_member_id'] is not None)
        unmatched_records_count = sum(1 for r in mapped_records if r['match_status'] == 'unmatched_not_current_member')
        source_fy = fiscal_year or '令和6年'
        source_name = (
            f'総務省ホームページ（公開ID: {release_id}・{source_fy}分 定期公表 国会議員関係政治団体の収支報告書）'
            if (fiscal_year or release_id != 'SS20251128')
            else '総務省ホームページ（令和7年11月28日公表・令和6年分 定期公表 国会議員関係政治団体の収支報告書）'
        )

        output_obj = {
            'source': {
                'name': source_name,
                'release_id': release_id,
                'fiscal_year': source_fy,
                'url': index_meta.get('source_index_url', ''),
                'license': '公共データ利用規約（第1.0版）準拠（出典記載・編集加工済）',
                'note': '総務省公表PDFの1ページ目画像をローカルWinRT OCRで読み取り、名寄せDB (member_name_db.json) と照合・加工した管理ファイルです。',
            },
            'last_updated': datetime.now(jst).isoformat(timespec='seconds'),
            'summary': {
                'total_records': len(mapped_records),
                'unique_pdfs': len(unique_pdfs),
                'downloaded_valid_pdfs': len(valid_pdfs),
                'pending_download_pdfs': len(pending_pdfs),
                'ocr_cache_hits': ocr_cache_hits,
                'ocr_newly_processed': len(to_ocr_pdfs),
                'ocr_verification_counts': ocr_stats,
                'matched_records': matched_records_count,
                'unmatched_records': unmatched_records_count,
                'unique_matched_diet_members': len(matched_member_ids),
                'match_status_breakdown': match_stats,
            },
            'records': mapped_records,
        }

        atomic_write_json(out_json, output_obj)
        _atomic_write_csv(out_csv, mapped_records)
        print(f"[出力完了] JSON: {out_json}")
        print(f"[出力完了] CSV : {out_csv}")
        print(f"[サマリー] {json.dumps(output_obj['summary'], ensure_ascii=False)}")
        return output_obj
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _atomic_write_csv(filepath, records):
    """UTF-8 (BOM付) で CSV をアトミックに保存する。"""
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
    ]
    with open(tmp_path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            row = {k: r.get(k, '') for k in fieldnames}
            row['pdf_ocr_candidate_names'] = ' / '.join(r.get('pdf_ocr_candidate_names') or [])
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


def main():
    parser = argparse.ArgumentParser(description='収支報告書 PDF 1枚目 OCR 解析 & 国会議員 ID 紐づけ')
    parser.add_argument('--reports-dir', default=DEFAULT_REPORTS_DIR, help='収支報告書ディレクトリ')
    parser.add_argument('--db', default=DEFAULT_DB_PATH, help='名寄せマスター DB パス')
    parser.add_argument('--out-json', default=DEFAULT_OUT_JSON, help='出力 JSON パス')
    parser.add_argument('--out-csv', default=DEFAULT_OUT_CSV, help='出力 CSV パス')
    parser.add_argument('--fiscal-year', default=None, help='対象収支年度表記（例: 令和7年）')
    parser.add_argument('--limit', type=int, default=None, help='処理件数上限（テスト用）')
    parser.add_argument('--no-cache', action='store_true', help='OCR キャッシュを使わず全件再 OCR する')
    args = parser.parse_args()

    map_all_reports(
        reports_dir=args.reports_dir,
        db_path=args.db,
        out_json=args.out_json,
        out_csv=args.out_csv,
        limit=args.limit,
        use_cache=not args.no_cache,
        fiscal_year=args.fiscal_year,
    )


if __name__ == '__main__':
    main()
