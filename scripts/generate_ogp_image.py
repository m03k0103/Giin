#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scripts/generate_ogp_image.py - Giin 静的 OGP 画像 (1200x630px) 生成スクリプト

data.js (window.DIET_DATA) と party_colors.js (window.PARTY_COLOR_MAP) を読み込み、
総議員数・衆参内訳・上位会派のカラーバーを反映した ogp.png をリポジトリルートへ生成する。
"""

import json
import os
import re
import sys
from collections import Counter
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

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

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_JS_PATH = os.path.join(ROOT_DIR, 'data.js')
PALETTE_JS_PATH = os.path.join(ROOT_DIR, 'party_colors.js')
OUTPUT_PATH = os.path.join(ROOT_DIR, 'ogp.png')

WIDTH = 1200
HEIGHT = 630


def load_diet_data(path: str = DATA_JS_PATH) -> Dict:
    """data.js から window.DIET_DATA を読み込む。"""
    if not os.path.exists(path):
        return {'members': []}
    with open(path, 'r', encoding='utf-8') as f:
        raw = f.read().strip()
    m = re.search(r'window\.DIET_DATA\s*=\s*(\{[\s\S]*\});?\s*$', raw)
    if not m:
        return {'members': []}
    return json.loads(m.group(1))


def load_party_colors(path: str = PALETTE_JS_PATH) -> Dict[str, str]:
    """party_colors.js から window.PARTY_COLOR_MAP を読み込む。"""
    if not os.path.exists(path):
        return {}
    with open(path, 'r', encoding='utf-8') as f:
        raw = f.read()
    m = re.search(r'window\.PARTY_COLOR_MAP\s*=\s*(\{[\s\S]*?\})\s*;', raw)
    if not m:
        return {}
    data = json.loads(m.group(1))
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def find_japanese_font(bold: bool = False) -> Optional[str]:
    """Windows / Linux 環境から利用可能な日本語ゴシックフォントパスを返す。"""
    if bold:
        candidates = [
            r'C:\Windows\Fonts\YuGothB.ttc',
            r'C:\Windows\Fonts\BIZ-UDGothicB.ttc',
            r'C:\Windows\Fonts\meiryob.ttc',
            r'C:\Windows\Fonts\msgothic.ttc',
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
            '/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc',
        ]
    else:
        candidates = [
            r'C:\Windows\Fonts\YuGothM.ttc',
            r'C:\Windows\Fonts\BIZ-UDGothicR.ttc',
            r'C:\Windows\Fonts\meiryo.ttc',
            r'C:\Windows\Fonts\YuGothR.ttc',
            r'C:\Windows\Fonts\msgothic.ttc',
            '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
            '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
        ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = find_japanese_font(bold=bold)
    if path:
        return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def hex_to_rgb(hex_str: str, fallback: Tuple[int, int, int] = (100, 116, 139)) -> Tuple[int, int, int]:
    s = (hex_str or '').strip().lstrip('#')
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def lerp_color(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def build_gradient_background(width: int, height: int) -> Image.Image:
    """Slate & Blue グラデーション背景 (#0f172a -> #1e293b) に装飾グローを重ねて生成する。"""
    base = Image.new('RGB', (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(base)
    top_left = (15, 23, 42)      # #0f172a
    bottom_right = (30, 41, 59)  # #1e293b
    for y in range(height):
        t = y / max(1, height - 1)
        col = lerp_color(top_left, bottom_right, t)
        draw.line([(0, y), (width, y)], fill=col)

    overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # 控えめなグリッド線
    for x in range(0, width, 60):
        od.line([(x, 0), (x, height)], fill=(148, 163, 184, 14), width=1)
    for y in range(0, height, 60):
        od.line([(0, y), (width, y)], fill=(148, 163, 184, 14), width=1)
    # 右上のブルー・シアンの柔らかな光彩
    od.ellipse((740, -140, 1280, 400), fill=(37, 99, 235, 36))
    od.ellipse((860, 260, 1320, 720), fill=(6, 182, 212, 28))

    # 上部アクセントライン (#2563eb -> #06b6d4)
    for x in range(width):
        t = x / max(1, width - 1)
        r, g, b = lerp_color((37, 99, 235), (6, 182, 212), t)
        od.line([(x, 0), (x, 5)], fill=(r, g, b, 255))

    return Image.alpha_composite(base.convert('RGBA'), overlay)


def generate_ogp_image(output_path: str = OUTPUT_PATH) -> str:
    diet_data = load_diet_data()
    members = diet_data.get('members', [])
    color_map = load_party_colors()

    total_count = len(members)
    shugiin_count = sum(1 for m in members if m.get('house') == '衆議院')
    sangiin_count = sum(1 for m in members if m.get('house') == '参議院')
    party_counts = Counter(m.get('party', '不明') for m in members if m.get('party'))
    top_parties: List[Tuple[str, int]] = party_counts.most_common(6)

    canvas = build_gradient_background(WIDTH, HEIGHT)
    draw = ImageDraw.Draw(canvas)

    font_badge = load_font(16, bold=True)
    font_title = load_font(44, bold=True)
    font_sub = load_font(22, bold=False)
    font_url = load_font(20, bold=True)
    font_card_head = load_font(18, bold=True)
    font_stat_num = load_font(34, bold=True)
    font_stat_lbl = load_font(15, bold=False)
    font_bar = load_font(16, bold=True)
    font_bar_num = load_font(15, bold=False)

    # 左カラム: バッジ・タイトル・サブコピー・URL
    left_x = 68
    badge_rect = (left_x, 76, left_x + 244, 110)
    draw.rounded_rectangle(
        badge_rect,
        radius=17,
        fill=(37, 99, 235, 48),
        outline=(59, 130, 246, 180),
        width=2,
    )
    draw.text((left_x + 18, 84), 'OPEN DATA DASHBOARD', font=font_badge, fill=(147, 197, 253, 255))

    title_lines = ['国会議員', '属性データ可視化', 'ダッシュボード']
    ty = 138
    for line in title_lines:
        draw.text((left_x, ty), line, font=font_title, fill=(248, 250, 252, 255))
        ty += 62

    sub_lines = [
        '衆参全議員の年齢・会派・性別・出身地・政治資金データを',
        '公的一次情報源とWikipedia/Wikidataから集約・可視化',
    ]
    sy = 352
    for line in sub_lines:
        draw.text((left_x, sy), line, font=font_sub, fill=(203, 213, 225, 255))
        sy += 34

    # ソース表記チップ
    chips = ['衆議院・参議院公式', '総務省 政治資金収支報告書', '日次自動年齢計算']
    cx = left_x
    cy = 442
    for chip in chips:
        bbox = draw.textbbox((0, 0), chip, font=font_stat_lbl)
        cw = (bbox[2] - bbox[0]) + 24
        draw.rounded_rectangle(
            (cx, cy, cx + cw, cy + 32),
            radius=8,
            fill=(30, 41, 59, 220),
            outline=(148, 163, 184, 70),
            width=1,
        )
        draw.text((cx + 12, cy + 7), chip, font=font_stat_lbl, fill=(226, 232, 240, 255))
        cx += cw + 10

    # URL フッター（左下）
    draw.rounded_rectangle((left_x, 518, left_x + 12, 548), radius=4, fill=(6, 182, 212, 255))
    draw.text((left_x + 24, 522), 'm03k0103.github.io/Giin', font=font_url, fill=(125, 211, 252, 255))

    # 右カラム: ガラス風ダッシュボードカード
    card_x1, card_y1, card_x2, card_y2 = 708, 72, 1136, 558
    draw.rounded_rectangle(
        (card_x1, card_y1, card_x2, card_y2),
        radius=18,
        fill=(15, 23, 42, 215),
        outline=(148, 163, 184, 85),
        width=2,
    )

    pad_x = card_x1 + 28
    draw.text((pad_x, card_y1 + 26), '衆参議員データ概要', font=font_card_head, fill=(226, 232, 240, 255))
    draw.line([(pad_x, card_y1 + 56), (card_x2 - 28, card_y1 + 56)], fill=(148, 163, 184, 45), width=1)

    # 3つのKPIボックス（総議員 / 衆議院 / 参議院）
    kpis = [
        ('総議員数', f'{total_count}', (248, 250, 252, 255)),
        ('衆議院', f'{shugiin_count}', (96, 165, 250, 255)),
        ('参議院', f'{sangiin_count}', (34, 211, 238, 255)),
    ]
    box_w = 114
    gap = 15
    ky = card_y1 + 72
    for idx, (lbl, val, val_col) in enumerate(kpis):
        bx1 = pad_x + idx * (box_w + gap)
        bx2 = bx1 + box_w
        draw.rounded_rectangle(
            (bx1, ky, bx2, ky + 84),
            radius=10,
            fill=(30, 41, 59, 220),
            outline=(148, 163, 184, 55),
            width=1,
        )
        draw.text((bx1 + 14, ky + 12), lbl, font=font_stat_lbl, fill=(148, 163, 184, 255))
        draw.text((bx1 + 14, ky + 36), val, font=font_stat_num, fill=val_col)

    # 会派別バーチャート（上位6会派）
    chart_y = ky + 106
    draw.text((pad_x, chart_y), '主要会派別 所属議員数', font=font_stat_lbl, fill=(148, 163, 184, 255))
    bar_start_y = chart_y + 30
    max_party_cnt = top_parties[0][1] if top_parties else 1
    bar_track_x = pad_x + 76
    bar_max_w = 224

    for idx, (party_name, cnt) in enumerate(top_parties):
        ry = bar_start_y + idx * 42
        draw.text((pad_x, ry + 3), party_name[:5], font=font_bar, fill=(241, 245, 249, 255))
        draw.rounded_rectangle(
            (bar_track_x, ry + 4, bar_track_x + bar_max_w, ry + 24),
            radius=6,
            fill=(51, 65, 85, 190),
        )
        fill_w = max(16, int(bar_max_w * (cnt / max(1, max_party_cnt))))
        rgb = hex_to_rgb(color_map.get(party_name, '#3b82f6'), (59, 130, 246))
        draw.rounded_rectangle(
            (bar_track_x, ry + 4, bar_track_x + fill_w, ry + 24),
            radius=6,
            fill=(*rgb, 255),
        )
        draw.text((bar_track_x + bar_max_w + 12, ry + 4), f'{cnt}名', font=font_bar_num, fill=(203, 213, 225, 255))

    tmp_path = output_path + '.tmp'
    canvas.convert('RGB').save(tmp_path, format='PNG', optimize=True)
    os.replace(tmp_path, output_path)
    return output_path


if __name__ == '__main__':
    out = generate_ogp_image()
    print(f'[OK] Generated OGP image: {out} ({WIDTH}x{HEIGHT})')
