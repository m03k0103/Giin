# -*- coding: utf-8 -*-
"""
download_seijishikin.py - 総務省 国会議員関係政治団体 収支報告書 PDF クローラー

GLOBAL_RULES.md 第4章（利用規約・robots.txt遵守、同一ドメイン直列 0.35秒以上スロットリング、
最新標準ブラウザヘッダー、403/429即時中断、アトミック保存）に準拠し、
SS20251128（令和7年11月28日公表・令和6年分 定期公表）の国会議員関係政治団体 PDF を取得する。
"""

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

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

SG_INDEX_URL = 'https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20251128/SG/index.html'
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT_DIR = os.path.join(BASE_DIR, 'seijishikin_reports', 'SS20251128')

MIN_DELAY = 0.35
DEFAULT_DELAY = 0.7

# ファイル名・団体名末尾の PDF 容量表記・形式注記・別窓表記を除去する正規表現（半角・全角両対応）
_PDF_SIZE_SUFFIX_RE = re.compile(
    r'(?:'
    r'[\s　]*[\(（\[［]\s*(?:PDF|ＰＤＦ)(?:ファイル|形式)?(?:[\s　:：／/,\-－ー]*[\d０-９,，]+(?:[\.．][\d０-９]+)?\s*(?:[KMGkmgＫＭＧｋｍｇ]?[BｂＢ]|キロバイト|メガバイト|ギガバイト|バイト))?\s*[\)）\]］]'
    r'|[\s　]*[\(（\[［]\s*[\d０-９,，]+(?:[\.．][\d０-９]+)?\s*(?:[KMGkmgＫＭＧｋｍｇ][BｂＢ]|キロバイト|メガバイト|ギガバイト|バイト)\s*[\)）\]］]'
    r'|[\s　]*[\(（\[［]\s*(?:別ウィンドウ|新しいウィンドウ|別窓|外部リンク)[^\)）\]］]*[\)）\]］]'
    r')+\s*$',
    re.IGNORECASE,
)


def strip_pdf_noise(title: str) -> str:
    """リンク名・団体名末尾の PDF 形式/容量表記・別窓表記・重複 .pdf を繰り返し除去する。"""
    s = ' '.join((title or '').split())
    while True:
        cleaned = _PDF_SIZE_SUFFIX_RE.sub('', s).strip()
        cleaned = re.sub(
            r'[\s　]*[\(（\[［]\s*(?:PDF|ＰＤＦ)[^\)）\]］]*[\)）\]］]\s*$',
            '',
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        cleaned = re.sub(r'(?:\.pdf|\.ＰＤＦ)\s*$', '', cleaned, flags=re.IGNORECASE).strip()
        if cleaned == s:
            break
        s = cleaned
    return s


def normalize_pdf_filename(filename: str) -> str:
    """保存用 PDF ファイル名から末尾の (PDF 83.6KB)/(PDF形式) 等を除去して正規化する。"""
    raw = (filename or '').strip()
    if raw.lower().endswith('.pdf'):
        raw = raw[:-4]
    cleaned = strip_pdf_noise(raw)
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', cleaned).strip(' ._')
    if not cleaned:
        cleaned = 'unnamed'
    return f"{cleaned}.pdf"

# GLOBAL_RULES.md §4-3 に準拠した標準ブラウザヘッダー（User-Agent と Sec-Ch-Ua のバージョン一致）
DEFAULT_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'ja,en-US;q=0.9,en;q=0.8',
    'Sec-Ch-Ua': '"Chromium";v="156", "Not;A=Brand";v="24", "Google Chrome";v="156"',
    'Sec-Ch-Ua-Mobile': '?0',
    'Sec-Ch-Ua-Platform': '"Windows"',
    'Upgrade-Insecure-Requests': '1',
}


class RateLimitOrBlockedError(RuntimeError):
    """403 / 429 等でサーバーから拒否・制限された際に即時中断するための例外。"""


def validate_delay(delay):
    """GLOBAL_RULES.md §4-2: 最小リクエスト間隔 0.35 秒を強制する。"""
    if delay is None or delay < MIN_DELAY:
        raise ValueError(
            f"リクエスト間隔 (--delay={delay}) は GLOBAL_RULES.md §4-2 に基づき {MIN_DELAY} 秒以上である必要があります。"
        )
    return float(delay)


def atomic_write_bytes(filepath, data_bytes):
    """バイトデータを一時ファイル経由でアトミックに保存する（Windows リトライ付）。"""
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    tmp_path = filepath + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(data_bytes)

    last_err = None
    for attempt in range(5):
        try:
            os.replace(tmp_path, filepath)
            return
        except (PermissionError, OSError) as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))

    if os.path.exists(tmp_path):
        try:
            os.remove(tmp_path)
        except Exception:
            pass
    if last_err:
        raise last_err


def atomic_write_json(filepath, data):
    """JSON を UTF-8 でアトミック保存する。"""
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    atomic_write_bytes(filepath, raw)


def is_valid_existing_pdf(filepath):
    """既存の PDF ファイルが正常（サイズ > 100 バイトかつ %PDF- ヘッダ）か判定する。"""
    if not os.path.exists(filepath):
        return False
    try:
        if os.path.getsize(filepath) <= 100:
            return False
        with open(filepath, 'rb') as f:
            head = f.read(5)
        return head == b'%PDF-'
    except Exception:
        return False


def parse_sg_index_html(html_text, base_url=SG_INDEX_URL):
    """
    総務省 SG/index.html から国会議員関係政治団体の一覧と PDF リンクを抽出する。
    """
    soup = BeautifulSoup(html_text, 'html.parser')
    leaf_tables = [t for t in soup.find_all('table') if not t.find('table')]
    if not leaf_tables:
        leaf_tables = soup.find_all('table')
    if not leaf_tables:
        return []

    data_table = max(leaf_tables, key=lambda t: len(t.find_all('tr')))

    entries = []
    cur_name = ''
    cur_office = ''
    for tr in data_table.find_all('tr'):
        tds = tr.find_all('td')
        if not tds:
            continue
        link = tr.find('a', href=True)
        if not link:
            continue
        href = link.get('href', '').strip()
        if not href.lower().endswith('.pdf'):
            continue

        texts = [re.sub(r'[\s\u3000\xa0]+', ' ', td.get_text(' ', strip=True)).strip() for td in tds]
        if len(tds) >= 4:
            cur_name = texts[0]
            cur_office = texts[1]
            org_name = texts[2]
            org_category = texts[3]
        elif len(tds) == 3:
            cur_office = texts[0]
            org_name = texts[1]
            org_category = texts[2]
        elif len(tds) == 2:
            org_name = texts[0]
            org_category = texts[1]
        else:
            continue

        org_name = strip_pdf_noise(org_name) or org_name
        pdf_url = urljoin(base_url, href)
        raw_pdf_fn = os.path.basename(urlparse(pdf_url).path)
        pdf_filename = normalize_pdf_filename(raw_pdf_fn) if raw_pdf_fn else raw_pdf_fn
        entries.append({
            'row_index': len(entries) + 1,
            'index_candidate_name': cur_name,
            'office_type': cur_office,
            'org_name': org_name,
            'org_category': org_category,
            'source_url': pdf_url,
            'pdf_filename': pdf_filename,
        })
    return entries


def _fetch_with_guard(session, url, stream=False, timeout=30):
    """403 / 429 検知時に即時中断する HTTP GET ラッパー。"""
    resp = session.get(url, timeout=timeout, stream=stream)
    if resp.status_code in (403, 429):
        raise RateLimitOrBlockedError(
            f"HTTP {resp.status_code} を検知したため即時中断しました: {url}"
        )
    resp.raise_for_status()
    return resp


def extract_release_id_from_url(url):
    """総務省収支報告書一覧 URL から公開ID (例: SS20251128) を抽出する。"""
    m = re.search(r'/(SS\d{8})(?:/|$)', (url or '').strip())
    if not m:
        raise ValueError(
            f"URL から総務省の公開ID (SSYYYYMMDD) を抽出できませんでした: {url}"
        )
    return m.group(1)


def run_crawler(out_dir=None, index_url=SG_INDEX_URL, delay=DEFAULT_DELAY, limit=None, index_only=False):
    """
    総務省 国会議員関係政治団体一覧ページ (SG/index.html) を取得し、
    全 PDF を同一ドメイン直列かつ指定間隔以上でダウンロードする。
    """
    delay = validate_delay(delay)
    if out_dir is None:
        release_id = extract_release_id_from_url(index_url)
        out_dir = os.path.join(BASE_DIR, 'seijishikin_reports', release_id)
    else:
        try:
            release_id = extract_release_id_from_url(index_url)
        except ValueError:
            release_id = os.path.basename(os.path.normpath(out_dir))

    pdfs_dir = os.path.join(out_dir, 'pdfs')
    os.makedirs(pdfs_dir, exist_ok=True)
    meta_path = os.path.join(out_dir, 'index_meta.json')

    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)

    print(f"[一覧取得] {index_url} (release_id={release_id})")
    resp = _fetch_with_guard(session, index_url, timeout=30)
    # 総務省サイトは Shift_JIS (cp932)
    raw_bytes = resp.content
    html_text = None
    for enc in ('cp932', 'shift_jis', 'utf-8'):
        try:
            html_text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if html_text is None:
        html_text = raw_bytes.decode('cp932', errors='replace')

    entries = parse_sg_index_html(html_text, base_url=index_url)
    print(f"[一覧解析完了] 抽出レコード数: {len(entries)} 件")

    # 保存先相対パス情報を付与
    unique_urls = []
    seen_urls = set()
    for e in entries:
        e['pdf_filename'] = normalize_pdf_filename(e['pdf_filename'])
        e['local_rel_path'] = os.path.join('seijishikin_reports', release_id, 'pdfs', e['pdf_filename']).replace('\\', '/')
        if e['source_url'] not in seen_urls:
            seen_urls.add(e['source_url'])
            unique_urls.append((e['source_url'], e['pdf_filename']))

    print(f"[ユニークPDF数] {len(unique_urls)} 件")

    jst = timezone(timedelta(hours=9))
    meta_obj = {
        'release_id': release_id,
        'source_index_url': index_url,
        'fetched_at': datetime.now(jst).isoformat(timespec='seconds'),
        'total_entries': len(entries),
        'unique_pdf_count': len(unique_urls),
        'entries': entries,
    }
    atomic_write_json(meta_path, meta_obj)
    print(f"[メタデータ保存] {meta_path}")

    if index_only:
        return {'release_id': release_id, 'out_dir': out_dir, 'total_entries': len(entries), 'downloaded': 0, 'skipped': 0, 'failed': 0}

    targets = unique_urls[:limit] if limit is not None else unique_urls
    total_targets = len(targets)
    downloaded = 0
    skipped = 0
    failed = []

    last_request_ts = time.monotonic()  # 一覧ページ取得直後のタイミングを起点とする

    for idx, (pdf_url, filename) in enumerate(targets, start=1):
        filename = normalize_pdf_filename(filename)
        dest_path = os.path.join(pdfs_dir, filename)
        if is_valid_existing_pdf(dest_path):
            skipped += 1
            if idx % 100 == 0 or idx == total_targets:
                print(f"[進捗 {idx}/{total_targets}] downloaded={downloaded}, skipped={skipped}, failed={len(failed)}")
            continue

        # 同一ドメイン直列スロットリング
        elapsed = time.monotonic() - last_request_ts
        if elapsed < delay:
            time.sleep(delay - elapsed)

        try:
            last_request_ts = time.monotonic()
            pdf_resp = _fetch_with_guard(session, pdf_url, timeout=60)
            content = pdf_resp.content
            if not content.startswith(b'%PDF-') or len(content) <= 100:
                raise ValueError(f"不正な PDF 応答 (先頭={content[:16]!r}, size={len(content)})")
            atomic_write_bytes(dest_path, content)
            downloaded += 1
        except RateLimitOrBlockedError as e:
            print(f"[中断エラー] {e}", file=sys.stderr)
            raise
        except Exception as e:
            print(f"[失敗] {idx}/{total_targets} {filename}: {e}", file=sys.stderr)
            failed.append({'url': pdf_url, 'filename': filename, 'error': str(e)})

        if idx % 25 == 0 or idx == total_targets:
            print(f"[進捗 {idx}/{total_targets}] downloaded={downloaded}, skipped={skipped}, failed={len(failed)}")

    return {
        'release_id': release_id,
        'out_dir': out_dir,
        'total_entries': len(entries),
        'unique_pdfs': len(unique_urls),
        'processed': total_targets,
        'downloaded': downloaded,
        'skipped': skipped,
        'failed': len(failed),
        'failed_items': failed,
    }


def main():
    parser = argparse.ArgumentParser(description='総務省 国会議員関係政治団体 収支報告書 PDF クローラー')
    parser.add_argument('--url', default=SG_INDEX_URL, help='総務省 国会議員関係政治団体一覧 URL (.../SSYYYYMMDD/SG/index.html)')
    parser.add_argument('--out-dir', default=None, help='保存先ディレクトリ（省略時は seijishikin_reports/<公開ID>）')
    parser.add_argument('--delay', type=float, default=DEFAULT_DELAY, help=f'リクエスト間隔（秒、最小 {MIN_DELAY}）')
    parser.add_argument('--limit', type=int, default=None, help='ダウンロード上限件数（テスト用）')
    parser.add_argument('--index-only', action='store_true', help='一覧メタデータのみ取得して終了')
    args = parser.parse_args()

    validate_delay(args.delay)
    result = run_crawler(
        out_dir=args.out_dir,
        index_url=args.url,
        delay=args.delay,
        limit=args.limit,
        index_only=args.index_only,
    )
    print(f"[完了] {json.dumps(result, ensure_ascii=False)}")
    if result.get('failed', 0) > 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
