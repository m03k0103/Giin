# -*- coding: utf-8 -*-
"""
download_r7_reports.py - ラウンドロビン方式 令和7年分（2025）収支報告書 PDF ダウンローダー

Reports/2025_download_list.csv の未ダウンロード行を対象に、
データソース（総務省＋47都道府県）をラウンドロビン順で巡回しながら PDF をダウンロードする。

特徴:
- 単一ドメインへの集中アクセスを避けるため、異なるソースを交互に巡回
- 同一ホストに対しては HostRateLimiter で直列・最低 delay 秒（最小 0.35秒ガード）を厳格遵守
- 既に有効な PDF (%PDF- 開始 & > 100 bytes) が存在する場合は即スキップ（中断・再実行に完全対応）
- 一時ファイル (.tmp) 経由のアトミック書き込み (os.replace)
- HTTP 403 / 429 検知時は該当ホストのみ安全停止し、他ホストを継続して失敗ログを保存
"""

import argparse
import csv
import json
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from typing import Dict, List, Optional

import requests

from pipeline.domain import (
    DEFAULT_HEADERS,
    MIN_DELAY,
    RateLimitOrBlockedError,
    is_valid_existing_pdf,
    normalize_pdf_filename,
    validate_delay,
)
from pipeline.ingest.build_r7_download_list import (
    DEFAULT_OUT_CSV,
    DEFAULT_REPORTS_ROOT,
    HostRateLimiter,
    _atomic_write_csv,
)
from pipeline.io_utils import atomic_write_bytes, atomic_write_json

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

DEFAULT_DOWNLOAD_DELAY = 0.6
DEFAULT_FAILED_CSV = os.path.join(DEFAULT_REPORTS_ROOT, 'download_failed.csv')
DEFAULT_PROGRESS_JSON = os.path.join(DEFAULT_REPORTS_ROOT, 'download_progress.json')

_thread_local = threading.local()


def _get_session() -> requests.Session:
    if not hasattr(_thread_local, 'session'):
        s = requests.Session()
        s.headers.update(DEFAULT_HEADERS)
        _thread_local.session = s
    return _thread_local.session


def normalize_download_dest_path(dst: str) -> str:
    """保存先パスのファイル名末尾の (PDF 83.6KB)/(PDF形式) 等を除去して正規化パスを返す。"""
    if not dst:
        return ''
    parent, base = os.path.split(dst)
    if not base:
        return dst
    return os.path.join(parent, normalize_pdf_filename(base))


def _reconcile_normalized_dest(raw_dst: str) -> str:
    """保存先パスを正規化し、旧名称の有効 PDF が存在する場合は正規化パスへ移行する。"""
    dst = normalize_download_dest_path(raw_dst)
    if raw_dst and dst and raw_dst != dst and is_valid_existing_pdf(raw_dst) and not os.path.exists(dst):
        try:
            os.replace(raw_dst, dst)
        except OSError:
            pass
    return dst


def build_round_robin_queue(
    rows: List[Dict[str, str]],
    skip_existing: bool = True,
    source_filter: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    未ダウンロード行をデータソース別にグループ化し、各ソースから1件ずつ交互に取り出す
    ラウンドロビン順のダウンロードキューを構築する。
    """
    by_source: Dict[str, List[Dict[str, str]]] = {}
    for r in rows:
        src = (r.get('データソース') or '不明').strip()
        if source_filter and src != source_filter:
            continue
        raw_dst = r.get('保存先パス') or ''
        dst = _reconcile_normalized_dest(raw_dst)
        if dst and dst != raw_dst:
            r['保存先パス'] = dst
            if '保存ファイル名' in r:
                r['保存ファイル名'] = os.path.basename(dst)
        if skip_existing:
            if r.get('ダウンロード済みフラグ') == '既ダウンロード' and dst and is_valid_existing_pdf(dst):
                continue
            if dst and is_valid_existing_pdf(dst):
                continue
        by_source.setdefault(src, []).append(r)

    if not by_source:
        return []

    ordered_buckets = list(by_source.values())
    queue: List[Dict[str, str]] = []
    for round_items in zip_longest(*ordered_buckets):
        for item in round_items:
            if item is not None:
                queue.append(item)
    return queue


def _download_one(
    item: Dict[str, str],
    limiter: HostRateLimiter,
    timeout: int = 60,
) -> Dict[str, str]:
    url = item['ダウンロードURL']
    raw_dst = item['保存先パス']
    dst = _reconcile_normalized_dest(raw_dst)
    src = item.get('データソース', '')

    if dst and is_valid_existing_pdf(dst):
        return {'status': 'skipped', 'url': url, 'dst': dst, 'source': src, 'error': ''}

    host = urllib.parse.urlparse(url).netloc.lower()
    if limiter.is_blocked(host):
        return {'status': 'blocked', 'url': url, 'dst': dst, 'source': src, 'error': f'blocked host {host}'}

    session = _get_session()
    try:
        resp = limiter.fetch(session, url, timeout=timeout, retries=4, retry_on_404=True)
        if resp is None:
            return {'status': 'failed', 'url': url, 'dst': dst, 'source': src, 'error': 'HTTP 404 or fetch failed'}
        content = resp.content
        if not content.startswith(b'%PDF-') or len(content) <= 100:
            return {
                'status': 'failed',
                'url': url,
                'dst': dst,
                'source': src,
                'error': f'invalid PDF payload (prefix={content[:16]!r}, size={len(content)})',
            }
        atomic_write_bytes(dst, content)
        return {'status': 'downloaded', 'url': url, 'dst': dst, 'source': src, 'error': ''}
    except RateLimitOrBlockedError as exc:
        return {'status': 'blocked', 'url': url, 'dst': dst, 'source': src, 'error': str(exc)}
    except Exception as exc:
        return {'status': 'failed', 'url': url, 'dst': dst, 'source': src, 'error': str(exc)}


def sync_csv_download_flags(list_csv: str):
    """ディスク上の有効 PDF 有無に基づいて 2025_download_list.csv のフラグを最新化する。"""
    with open(list_csv, 'r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    updated = 0
    for r in rows:
        raw_dst = r.get('保存先パス') or ''
        dst = _reconcile_normalized_dest(raw_dst)
        if dst != raw_dst:
            r['保存先パス'] = dst
            updated += 1
        if '保存ファイル名' in r and dst:
            norm_fn = os.path.basename(dst)
            if r.get('保存ファイル名') != norm_fn:
                r['保存ファイル名'] = norm_fn
                updated += 1
        flag = '既ダウンロード' if (dst and is_valid_existing_pdf(dst)) else '未ダウンロード'
        if r.get('ダウンロード済みフラグ') != flag:
            r['ダウンロード済みフラグ'] = flag
            updated += 1

    if fieldnames:
        try:
            _atomic_write_csv(list_csv, fieldnames, rows)
        except PermissionError as exc:
            print(f"[WARN] {list_csv} がロック中のため更新をスキップしました ({exc})", file=sys.stderr)
    return updated, len(rows)


def run_round_robin_download(
    list_csv: str = DEFAULT_OUT_CSV,
    failed_csv: str = DEFAULT_FAILED_CSV,
    progress_json: str = DEFAULT_PROGRESS_JSON,
    delay: float = DEFAULT_DOWNLOAD_DELAY,
    workers: int = 4,
    limit: Optional[int] = None,
    sync_csv: bool = True,
    source_filter: Optional[str] = None,
) -> Dict:
    """ラウンドロビンキューに従って PDF を順次・分散ダウンロードする。"""
    delay = validate_delay(delay)
    limiter = HostRateLimiter(delay=delay)

    with open(list_csv, 'r', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))

    queue = build_round_robin_queue(rows, skip_existing=True, source_filter=source_filter)
    if limit is not None:
        queue = queue[:limit]

    total = len(queue)
    distinct_sources = len({q.get('データソース') for q in queue})
    print(f"[Step 2開始] ダウンロード対象: {total} 件 ({distinct_sources} ソース・ラウンドロビン順 / delay={delay}s/host, workers={workers})")

    if total == 0:
        if sync_csv:
            sync_csv_download_flags(list_csv)
        return {'total': 0, 'downloaded': 0, 'skipped': 0, 'failed': 0, 'blocked': 0}

    downloaded = 0
    skipped = 0
    blocked = 0
    failed_items: List[Dict[str, str]] = []
    started_at = time.monotonic()

    # 小バッチごとに投入し、各ラウンドロビンの順序性を保ちながら異なるホストを並列処理する
    batch_size = max(16, workers * 8)
    for start_idx in range(0, total, batch_size):
        batch = queue[start_idx:start_idx + batch_size]
        with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
            futures = [executor.submit(_download_one, item, limiter) for item in batch]
            for fut in as_completed(futures):
                res = fut.result()
                st = res['status']
                if st == 'downloaded':
                    downloaded += 1
                elif st == 'skipped':
                    skipped += 1
                elif st == 'blocked':
                    blocked += 1
                    failed_items.append(res)
                else:
                    failed_items.append(res)

        done_count = min(total, start_idx + len(batch))
        elapsed = max(0.1, time.monotonic() - started_at)
        rate = done_count / elapsed
        print(
            f"[進捗 {done_count}/{total}] downloaded={downloaded}, skipped={skipped}, "
            f"failed={len(failed_items)} (blocked={blocked}) | {rate:.2f}件/秒"
        )
        jst = timezone(timedelta(hours=9))
        prog = {
            'updated_at': datetime.now(jst).isoformat(timespec='seconds'),
            'total_queued': total,
            'processed': done_count,
            'downloaded': downloaded,
            'skipped': skipped,
            'failed': len(failed_items),
            'blocked': blocked,
        }
        tmp_p = progress_json + '.tmp'
        with open(tmp_p, 'w', encoding='utf-8') as f:
            json.dump(prog, f, ensure_ascii=False, indent=2)
        os.replace(tmp_p, progress_json)

    actual_failed_csv = failed_csv
    try:
        _atomic_write_csv(
            failed_csv,
            ['status', 'source', 'url', 'dst', 'error'],
            failed_items,
        )
    except PermissionError as exc:
        root_p, ext_p = os.path.splitext(failed_csv)
        actual_failed_csv = f"{root_p}_latest{ext_p}"
        print(f"[WARN] {failed_csv} がロック中のため代替パスへ保存します: {actual_failed_csv} ({exc})", file=sys.stderr)
        _atomic_write_csv(
            actual_failed_csv,
            ['status', 'source', 'url', 'dst', 'error'],
            failed_items,
        )

    if sync_csv:
        sync_csv_download_flags(list_csv)

    return {
        'total': total,
        'downloaded': downloaded,
        'skipped': skipped,
        'failed': len(failed_items),
        'blocked': blocked,
        'failed_csv': actual_failed_csv,
    }


def main():
    parser = argparse.ArgumentParser(description='令和7年分（2025）収支報告書 ラウンドロビンダウンローダー')
    parser.add_argument('--list-csv', default=DEFAULT_OUT_CSV, help='2025_download_list.csv パス')
    parser.add_argument('--failed-csv', default=DEFAULT_FAILED_CSV, help='失敗ログ CSV パス')
    parser.add_argument('--progress-json', default=DEFAULT_PROGRESS_JSON, help='進捗 JSON パス')
    parser.add_argument('--delay', type=float, default=DEFAULT_DOWNLOAD_DELAY, help=f'同一ホスト最小間隔（秒、最小 {MIN_DELAY}）')
    parser.add_argument('--workers', type=int, default=4, help='異なるホスト間の並列数')
    parser.add_argument('--limit', type=int, default=None, help='テスト用ダウンロード件数上限')
    parser.add_argument('--source', default=None, help='特定データソース名（例: 東京都）のみに絞り込んで実行')
    parser.add_argument('--no-sync-csv', action='store_true', help='完了後に CSV のダウンロード済みフラグを更新しない')
    args = parser.parse_args()

    validate_delay(args.delay)
    res = run_round_robin_download(
        list_csv=args.list_csv,
        failed_csv=args.failed_csv,
        progress_json=args.progress_json,
        delay=args.delay,
        workers=args.workers,
        limit=args.limit,
        sync_csv=not args.no_sync_csv,
        source_filter=args.source,
    )
    print(f"[完了] {json.dumps(res, ensure_ascii=False)}")


if __name__ == '__main__':
    main()
