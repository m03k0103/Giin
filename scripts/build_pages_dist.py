#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_pages_dist.py - Cloudflare Pages 公開用 dist/ ディレクトリ生成スクリプト

Web 公開に必要なフロントエンド資産（9ファイル）のみを dist/ へコピーし、
Cloudflare Pages の 1 ファイル上限（25 MiB）を超過するファイル（SQLite DB 等）が
混入していないことを検証する。
"""

import os
import shutil
import stat
import sys
import time
from typing import List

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
DIST_DIR = os.path.join(ROOT_DIR, 'dist')
MAX_FILE_BYTES = 25 * 1024 * 1024  # 25 MiB

PUBLIC_ASSETS: List[str] = [
    'index.html',
    'style.css',
    'app.js',
    'data.js',
    'party_colors.js',
    'seijishikin_summary.js',
    'seijishikin_donors.js',
    'ogp.png',
    '_headers',
]


def _handle_remove_readonly(func, path, _exc_info) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def clean_dist_dir(dist_dir: str = DIST_DIR) -> None:
    if not os.path.exists(dist_dir):
        os.makedirs(dist_dir, exist_ok=True)
        return
    for attempt in range(3):
        try:
            shutil.rmtree(dist_dir, onerror=_handle_remove_readonly)
            break
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.2)
    os.makedirs(dist_dir, exist_ok=True)


def build_dist(root_dir: str = ROOT_DIR, dist_dir: str = DIST_DIR) -> None:
    clean_dist_dir(dist_dir)

    total_bytes = 0
    max_file_bytes = 0
    max_file_name = ''

    for rel_path in PUBLIC_ASSETS:
        src = os.path.join(root_dir, rel_path)
        if not os.path.isfile(src):
            raise FileNotFoundError(f'必須公開ファイルが見つかりません: {src}')

        size_bytes = os.path.getsize(src)
        if size_bytes >= MAX_FILE_BYTES:
            raise ValueError(
                f'ファイルサイズが Cloudflare Pages 上限 (25 MiB) 以上です: '
                f'{rel_path} ({size_bytes / (1024 * 1024):.2f} MiB)'
            )

        dst = os.path.join(dist_dir, rel_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

        total_bytes += size_bytes
        if size_bytes > max_file_bytes:
            max_file_bytes = size_bytes
            max_file_name = rel_path

    # 最終ガード: dist/ 配下に想定外の 25 MiB 超ファイルが存在しないことを全走査
    for dirpath, _dirnames, filenames in os.walk(dist_dir):
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            sz = os.path.getsize(fp)
            if sz >= MAX_FILE_BYTES:
                raise ValueError(f'dist/ 内に 25 MiB 以上のファイルが検出されました: {fp}')

    print(
        f'[OK] Cloudflare Pages dist/ build completed: '
        f'{len(PUBLIC_ASSETS)} files, total={total_bytes / (1024 * 1024):.2f} MiB, '
        f'max={max_file_name} ({max_file_bytes / (1024 * 1024):.2f} MiB < 25.00 MiB)'
    )


if __name__ == '__main__':
    build_dist()
