# -*- coding: utf-8 -*-
"""
build_r7_download_list.py - 令和7年分（2025）全国政治資金収支報告書 ダウンロード一覧生成ツール

D:\\dev\\Giin\\R7_Pages.csv（47都道府県）および総務省 SS20261127 一覧から
遷移ルール（DIRECT / HOP1 / KVIEWER / SKIP）に従って対象 PDF リンクを網羅収集し、
重複排除・不要資料除外・既存ファイル突合のうえ `Reports/2025_download_list.csv` を生成する。

GLOBAL_RULES.md 第4章準拠:
- 同一ドメインに対するアクセスはホスト単位ロックで完全直列化し、最低 0.35 秒（デフォルト 0.45 秒）以上間隔を空ける
- 標準ブラウザヘッダー（DEFAULT_HEADERS）を使用し、HTTP 403 / 429 検知時は該当ホストを中断する
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import requests
from bs4 import BeautifulSoup

from download_seijishikin import DEFAULT_HEADERS, MIN_DELAY, RateLimitOrBlockedError, is_valid_existing_pdf, validate_delay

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
DEFAULT_PAGES_CSV = os.path.join(BASE_DIR, 'R7_Pages.csv')
DEFAULT_REPORTS_ROOT = os.path.join(BASE_DIR, 'Reports')
DEFAULT_OUT_DIR = os.path.join(DEFAULT_REPORTS_ROOT, '2025')
DEFAULT_OUT_CSV = os.path.join(DEFAULT_REPORTS_ROOT, '2025_download_list.csv')
DEFAULT_SUMMARY_JSON = os.path.join(DEFAULT_REPORTS_ROOT, '2025_list_build_summary.json')

SOUMU_SS20261127_INDEX = 'https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/index.html'
TARGET_YEAR_PREFIX = '2025'
REQUEST_TIMEOUT = 30
DEFAULT_CRAWL_DELAY = 0.45

# 政治資金収支報告書本体以外の PDF（概要・一覧・手引等）を除外するためのキーワード
EXCLUDE_PDF_KEYWORDS = [
    '概要', '要旨', '一覧', '名簿', '手引', '手引き', '記載例', '様式', 'チェックリスト',
    '説明', 'お知らせ', '報道資料', '記者発表', '正誤表', '訂正一覧', '閲覧', '請求書',
    '申出書', '委任状', 'ポスター', 'チラシ', '条例', '規正法', '交付金使途',
    'gaiyou', 'youshi', 'ichiran', 'meibo', 'tebiki', 'youshiki', 'press', 'kouhyou',
]

# 他年度・解散分などのサブページリンクを除外するキーワード（NFKC正規化後）
EXCLUDE_LINK_TEXT_KEYWORDS = [
    '令和6年', '令和5年', '令和4年', '令和3年', '令和2年', '令和元年',
    '令和7年分以外', '令和7年以外',
    'R6', 'R5', 'R4', 'R3', '2024', '2023', '2022', '過年', '解散',
]

# ファイル名・アンカー末尾の PDF 容量表記・別窓注記を除去するパターン
_PDF_SIZE_SUFFIX_RE = re.compile(
    r'(?:[\s　]*[\(（\[]\s*(?:PDF(?:ファイル|形式)?[\s:：／/]*)?[\d,]+(?:\.\d+)?\s*(?:KB|MB|GB|B|キロバイト|メガバイト)\s*[\)）\]])+'
    r'|[\s　]*[\(（\[]\s*(?:PDF|別ウィンドウ[^)）\]]*|新しいウィンドウ[^)）\]]*|外部リンク)\s*[\)）\]]$',
    re.IGNORECASE,
)


class HostRateLimiter:
    """ホスト単位でシリアルロック＋最小アクセス間隔を保証するスレッドセーフなレート制御器。"""

    def __init__(self, delay: float = DEFAULT_CRAWL_DELAY):
        self.delay = validate_delay(delay)
        self._global_lock = threading.Lock()
        self._host_locks: Dict[str, threading.Lock] = {}
        self._last_ts: Dict[str, float] = {}
        self._blocked_hosts: Set[str] = set()

    def _get_host_lock(self, host: str) -> threading.Lock:
        with self._global_lock:
            if host not in self._host_locks:
                self._host_locks[host] = threading.Lock()
            return self._host_locks[host]

    def is_blocked(self, host: str) -> bool:
        with self._global_lock:
            return host in self._blocked_hosts

    def mark_blocked(self, host: str):
        with self._global_lock:
            self._blocked_hosts.add(host)

    def fetch(
        self,
        session: requests.Session,
        url: str,
        timeout: int = REQUEST_TIMEOUT,
        retries: int = 3,
        referer: Optional[str] = None,
        retry_on_404: bool = False,
    ) -> Optional[requests.Response]:
        host = urllib.parse.urlparse(url).netloc.lower()
        if self.is_blocked(host):
            raise RateLimitOrBlockedError(f"ホスト {host} は 403/429 のためアクセス停止中")

        lock = self._get_host_lock(host)
        with lock:
            last_err = None
            for attempt in range(1, retries + 1):
                elapsed = time.monotonic() - self._last_ts.get(host, 0.0)
                if elapsed < self.delay:
                    time.sleep(self.delay - elapsed)
                self._last_ts[host] = time.monotonic()
                try:
                    req_headers = {'Referer': referer} if referer else None
                    resp = session.get(url, headers=req_headers, timeout=timeout)
                    if resp.status_code in (403, 429):
                        self.mark_blocked(host)
                        raise RateLimitOrBlockedError(
                            f"HTTP {resp.status_code} を検知したためホスト {host} を即時中断: {url}"
                        )
                    if resp.status_code == 404:
                        if retry_on_404 and attempt < retries:
                            session.cookies.clear()
                            time.sleep(1.0 * attempt)
                            continue
                        return None
                    resp.raise_for_status()
                    return resp
                except RateLimitOrBlockedError:
                    raise
                except Exception as exc:
                    last_err = exc
                    if attempt < retries:
                        time.sleep(0.8 * attempt)
            print(f"[WARN] 取得失敗 ({retries}回リトライ後): {url} ({last_err})", file=sys.stderr)
            return None


def decode_html_response(resp: requests.Response) -> str:
    """総務省 (cp932) や自治体サイトの文字コードを自動判別して安全にデコードする。"""
    raw = resp.content
    ct = (resp.headers.get('content-type') or '').lower()
    if 'shift_jis' in ct or 'shift-jis' in ct or 'cp932' in ct:
        return raw.decode('cp932', errors='replace')
    if 'utf-8' in ct or 'utf8' in ct:
        return raw.decode('utf-8', errors='replace')
    apparent = resp.apparent_encoding
    candidates = []
    if apparent:
        candidates.append(apparent)
    candidates.extend(['utf-8', 'cp932', 'euc_jp'])
    for enc in candidates:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode('utf-8', errors='replace')


def fetch_soup(
    session: requests.Session,
    limiter: HostRateLimiter,
    url: str,
    referer: Optional[str] = None,
) -> Optional[BeautifulSoup]:
    resp = limiter.fetch(session, url, referer=referer)
    if resp is None:
        return None
    html = decode_html_response(resp)
    return BeautifulSoup(html, 'html.parser')


def parse_rule(rule_str: str) -> Tuple[str, Dict[str, str]]:
    """
    例: 'HOP1 | prefix:/shushi/r7/ | area:main' -> ('HOP1', {'prefix': '/shushi/r7/', 'area': 'main'})
    """
    if not isinstance(rule_str, str) or not rule_str.strip():
        return 'DIRECT', {}
    parts = [p.strip() for p in rule_str.split('|') if p.strip()]
    mode = parts[0].upper()
    params: Dict[str, str] = {}
    for p in parts[1:]:
        if ':' in p:
            k, v = p.split(':', 1)
            params[k.strip()] = v.strip()
    return mode, params


def get_search_root(soup: BeautifulSoup, area: Optional[str]) -> BeautifulSoup:
    """パンくずやサイドバー除外のため、area='main' 指定時は本文領域を優先選択する。"""
    if area == 'main':
        for selector in ['main', '#main', '#content', '#contents', '.main', '.contents', 'article', '#honbun']:
            node = soup.select_one(selector)
            if node:
                return node
    return soup


def is_valid_report_pdf(anchor_text: str, pdf_url: str) -> bool:
    """収支報告書 PDF 本体かどうかを判定し、概要・手引・他年度を除外する。"""
    decoded_url = urllib.parse.unquote(pdf_url or '')
    url_file = Path(urllib.parse.urlparse(decoded_url).path).name
    combined = f"{anchor_text} {url_file}".lower()
    for kw in EXCLUDE_PDF_KEYWORDS:
        if kw.lower() in combined:
            return False

    # 明らかに過年度（R6以前）のみの PDF を除外（令和7年 / R7 / 2025 明記を除く）
    text_for_year = f"{anchor_text} {url_file}"
    if re.search(r'(r[1-6](?:[^0-9]|$)|2019|202[0-4]|令和[1-6元]年)', text_for_year, re.IGNORECASE):
        if not re.search(r'(r0?7|2025|令和7年|令和０?７年)', text_for_year, re.IGNORECASE):
            return False
    return True


def strip_pdf_noise(title: str) -> str:
    """リンク名末尾の PDF 容量表記・別窓表記を繰り返し除去する。"""
    s = ' '.join((title or '').split())
    while True:
        cleaned = _PDF_SIZE_SUFFIX_RE.sub('', s).strip()
        # 末尾に全角/半角スペースのみ残るケースにも対応
        cleaned = re.sub(r'[\s　]+[\(（\[]\s*PDF[^)）\]]*[\)）\]]\s*$', '', cleaned, flags=re.IGNORECASE).strip()
        if cleaned == s:
            break
        s = cleaned
    return s


def sanitize_filename_part(name: str, max_len: int = 110) -> str:
    """Windows ファイル名禁止文字を置換し、安全な長さに整える。"""
    s = strip_pdf_noise(name)
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', s).strip(' ._')
    if not s:
        s = 'unnamed'
    if len(s) > max_len:
        s = s[:max_len].rstrip(' ._')
    return s


def normalize_match_key(org_name: str, strip_leading_code: bool = False) -> str:
    """既存ファイルと新リストを団体名ベースで突合するための正規化キー。"""
    s = unicodedata.normalize('NFKC', org_name or '')
    s = strip_pdf_noise(s)
    if strip_leading_code:
        s = re.sub(r'^\d{3,5}_', '', s)
    s = re.sub(r'[\s　_・,，.．]+', '', s).lower()
    return s


def _is_pdf_anchor(href: str, anchor_text: str) -> bool:
    """リンク先が PDF かどうかを判定する（拡張子 .pdf および東京都 Liferay /documents/d/ 形式両対応）。"""
    hl = (href or '').lower()
    if '.pdf' in hl:
        return True
    if '/documents/d/' in hl and 'pdf' in (anchor_text or '').lower():
        return True
    return False


def extract_pdfs_from_soup(
    soup: BeautifulSoup,
    page_url: str,
    params: Dict[str, str],
) -> List[Dict[str, str]]:
    """HTML Soup から遷移ルールの area/section に従って PDF リンクを抽出する。"""
    root = get_search_root(soup, params.get('area'))
    section_filter = params.get('section')
    results: List[Dict[str, str]] = []

    if section_filter == '現存団体':
        stop_collecting = False
        for elem in root.find_all(['h2', 'h3', 'h4', 'a']):
            if elem.name in ('h2', 'h3', 'h4'):
                htext = elem.get_text()
                if '解散' in htext:
                    stop_collecting = True
                elif '現存' in htext:
                    stop_collecting = False
            elif elem.name == 'a' and not stop_collecting and elem.has_attr('href'):
                href = elem['href']
                title = ' '.join(elem.get_text(' ', strip=True).split())
                if _is_pdf_anchor(href, title):
                    abs_url = urllib.parse.urljoin(page_url, href).split('#')[0]
                    title = title or Path(urllib.parse.urlparse(abs_url).path).stem
                    if is_valid_report_pdf(title, abs_url):
                        results.append({'title': title, 'pdf_url': abs_url})
        return results

    if section_filter and '..' in section_filter:
        start_kw, end_kw = section_filter.split('..', 1)
        in_section = False
        for elem in root.find_all(['h2', 'h3', 'h4', 'a']):
            if elem.name in ('h2', 'h3', 'h4'):
                htext = elem.get_text(strip=True)
                if start_kw in htext:
                    in_section = True
                elif end_kw in htext and in_section:
                    break
            elif elem.name == 'a' and in_section and elem.has_attr('href'):
                href = elem['href']
                title = ' '.join(elem.get_text(' ', strip=True).split())
                if _is_pdf_anchor(href, title):
                    abs_url = urllib.parse.urljoin(page_url, href).split('#')[0]
                    title = title or Path(urllib.parse.urlparse(abs_url).path).stem
                    if is_valid_report_pdf(title, abs_url):
                        results.append({'title': title, 'pdf_url': abs_url})
        return results

    for a in root.find_all('a', href=True):
        href = a['href']
        title = ' '.join(a.get_text(' ', strip=True).split())
        if not _is_pdf_anchor(href, title):
            continue
        abs_url = urllib.parse.urljoin(page_url, href).split('#')[0]
        if not title or title.lower() in ('pdf', 'ダウンロード', 'download'):
            title = Path(urllib.parse.urlparse(abs_url).path).stem
        if is_valid_report_pdf(title, abs_url):
            results.append({'title': title, 'pdf_url': abs_url})
    return results


def collect_subpages_hop1_from_soup(
    soup: BeautifulSoup,
    entry_url: str,
    params: Dict[str, str],
) -> List[str]:
    """HOP1 ルールに従い、1ホップ先のサブページ URL リストを抽出する。"""
    # 北海道14支所入口はメインコンテンツ内の支所リンクのみを対象とする
    effective_area = params.get('area')
    if 'pref.hokkaido.lg.jp' in entry_url and not effective_area:
        effective_area = 'main'
    root = get_search_root(soup, effective_area)
    prefix = params.get('prefix')
    title_prefix = params.get('title_prefix')
    exclude_urls = [u.strip() for u in params.get('exclude_url', '').split(',') if u.strip()]
    exclude_texts = [t.strip() for t in params.get('exclude_text', '').split(',') if t.strip()]
    section_range = params.get('section')

    subpages: List[str] = []
    seen: Set[str] = set()
    in_target_section = section_range is None
    start_kw, end_kw = (section_range.split('..', 1) if section_range and '..' in section_range else (None, None))

    elements = root.find_all(['h2', 'h3', 'h4', 'a']) if section_range else root.find_all('a', href=True)
    entry_host = urllib.parse.urlparse(entry_url).netloc.lower()

    for elem in elements:
        if section_range and elem.name in ('h2', 'h3', 'h4'):
            txt = elem.get_text(strip=True)
            if start_kw and start_kw in txt:
                in_target_section = True
            elif end_kw and end_kw in txt and in_target_section:
                break
            continue

        if elem.name != 'a' or not elem.has_attr('href') or not in_target_section:
            continue

        href = elem['href'].strip()
        if not href or href.startswith(('#', 'mailto:', 'javascript:', 'tel:')) or '/cdn-cgi/' in href:
            continue
        link_text = ' '.join(elem.get_text(' ', strip=True).split())
        if _is_pdf_anchor(href, link_text):
            continue

        abs_url = urllib.parse.urljoin(entry_url, href).split('#')[0]
        norm_text = unicodedata.normalize('NFKC', link_text)
        sub_host = urllib.parse.urlparse(abs_url).netloc.lower()

        # 同一ドメインチェック（北海道14支所は *.pref.hokkaido.lg.jp を許可）
        is_hokkaido = entry_host.endswith('pref.hokkaido.lg.jp') and sub_host.endswith('pref.hokkaido.lg.jp')
        if entry_host != sub_host and not is_hokkaido:
            continue
        if '273336.html' in entry_url and not norm_text.endswith('支所'):
            continue
        if is_hokkaido and '/hs/seijishikinkouhyou/' in abs_url and abs_url != entry_url and '273336.html' not in entry_url:
            continue
        if is_hokkaido and any(x in abs_url for x in ('/site-info/', '/foreign/', '/category/', '/gyosei/', '/link/', '/sm/', '273336.html')):
            continue
        if any(x in abs_url for x in ('/koubai/',)):
            continue
        if prefix and prefix not in abs_url:
            continue
        if title_prefix and unicodedata.normalize('NFKC', title_prefix) not in norm_text:
            continue
        if any(ex in abs_url for ex in exclude_urls):
            continue
        if any(unicodedata.normalize('NFKC', ex) in norm_text for ex in exclude_texts):
            continue
        if any(kw in norm_text for kw in EXCLUDE_LINK_TEXT_KEYWORDS):
            continue

        if abs_url not in seen and abs_url != entry_url.split('#')[0]:
            seen.add(abs_url)
            subpages.append(abs_url)

    return subpages


def fetch_kviewer_pdfs(
    session: requests.Session,
    limiter: HostRateLimiter,
    kviewer_url: str,
) -> Tuple[List[Dict[str, str]], List[str]]:
    """
    岩手県 kViewer 公開ページの JSON API をページネーション取得し、
    添付 PDF ダウンロード URL (/public/file/download/{view_code}/{fileKey}) を構築する。
    """
    parsed = urllib.parse.urlparse(kviewer_url)
    base_origin = f"{parsed.scheme}://{parsed.netloc}"
    m = re.search(r'/public/([0-9a-fA-F]{32,})', parsed.path)
    if not m:
        return [], [f"KVIEWER view_code 抽出失敗: {kviewer_url}"]
    view_code = m.group(1)

    pdfs: List[Dict[str, str]] = []
    errors: List[str] = []
    page = 1
    total_count: Optional[int] = None
    seen_records = 0

    while True:
        api_url = f"{base_origin}/public/api/records/{view_code}/{page}"
        resp = limiter.fetch(session, api_url, referer=kviewer_url)
        if resp is None:
            errors.append(f"KVIEWER API 取得失敗: {api_url}")
            break
        payload = resp.json()
        recs = payload.get('records') or []
        if total_count is None and payload.get('totalCount') is not None:
            total_count = int(payload['totalCount'])
        if not recs:
            break

        for rec in recs:
            seen_records += 1
            # 団体名フィールドの探索（文字列__1行_ を優先、なければ最初の非IDテキスト項目）
            org_name = ''
            if isinstance(rec.get('文字列__1行_'), dict):
                org_name = str(rec['文字列__1行_'].get('value') or '').strip()
            if not org_name:
                for fk, fv in rec.items():
                    if isinstance(fv, dict) and fv.get('type') == 'SINGLE_LINE_TEXT' and fv.get('value'):
                        org_name = str(fv['value']).strip()
                        break

            # FILE フィールドから添付 PDF を抽出
            for fk, fv in rec.items():
                if not (isinstance(fv, dict) and fv.get('type') == 'FILE'):
                    continue
                files = fv.get('value') or []
                for fobj in files:
                    file_key = fobj.get('fileKey')
                    orig_name = fobj.get('name') or ''
                    ctype = (fobj.get('contentType') or '').lower()
                    if not file_key:
                        continue
                    if orig_name and not orig_name.lower().endswith('.pdf') and 'pdf' not in ctype:
                        continue
                    dl_url = f"{base_origin}/public/file/download/{view_code}/{file_key}"
                    title = org_name or Path(orig_name).stem or file_key
                    if len(files) > 1 and orig_name:
                        title = f"{title}_{Path(orig_name).stem}"
                    if is_valid_report_pdf(title, orig_name or dl_url):
                        pdfs.append({'title': title, 'pdf_url': dl_url})

        if total_count is not None and seen_records >= total_count:
            break
        page += 1
        if page > 500:
            break

    return pdfs, errors


def collect_soumu_entries(
    session: requests.Session,
    limiter: HostRateLimiter,
    index_url: str = SOUMU_SS20261127_INDEX,
) -> Tuple[List[Dict[str, str]], List[str]]:
    """総務省 SS20261127 一覧から全区分サブページを巡回し PDF リンクを抽出する。"""
    errors: List[str] = []
    soup = fetch_soup(session, limiter, index_url)
    if soup is None:
        return [], [f"総務省一覧取得失敗: {index_url}"]

    m = re.search(r'/(SS\d{8})/', index_url)
    release_marker = f"/{m.group(1)}/" if m else '/SS20261127/'

    subpages: List[str] = []
    seen_pages: Set[str] = set()
    for a in soup.find_all('a', href=True):
        abs_url = urllib.parse.urljoin(index_url, a['href']).split('#')[0]
        if release_marker in abs_url and abs_url.lower().endswith(('.html', '.htm')) and abs_url != index_url:
            if abs_url not in seen_pages:
                seen_pages.add(abs_url)
                subpages.append(abs_url)

    print(f"[総務省] 検出サブページ数: {len(subpages)} 件")
    entries: List[Dict[str, str]] = []
    for sp_url in subpages:
        sp_soup = fetch_soup(session, limiter, sp_url, referer=index_url)
        if sp_soup is None:
            errors.append(f"総務省サブページ取得失敗: {sp_url}")
            continue
        # パスから区分を推定
        seg = sp_url.split(release_marker, 1)[1].split('/')[0]
        cat_map = {
            'SF': '政党本部',
            'SL': '支部（総務大臣届出）',
            'SC': '資金管理団体',
            'SS': '政党・政治資金団体',
            'SO': 'その他の政治団体',
            'SG': '国会議員関係政治団体（再掲）',
        }
        category = cat_map.get(seg, seg)
        for item in extract_pdfs_from_soup(sp_soup, sp_url, {}):
            if release_marker in item['pdf_url']:
                entries.append({
                    'source': '総務省',
                    'category': category,
                    'title': item['title'],
                    'pdf_url': item['pdf_url'],
                })
    return entries, errors


def _crawl_single_source_group(
    source_name: str,
    rows: List[Dict[str, str]],
    limiter: HostRateLimiter,
) -> Tuple[str, List[Dict[str, str]], List[str]]:
    """単一データソース（総務省または1都道府県）分の全行を安全にクロールする。"""
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    collected: List[Dict[str, str]] = []
    errors: List[str] = []

    if source_name == '総務省':
        return source_name, *collect_soumu_entries(session, limiter)

    for r in rows:
        category = (r.get('区分') or '').strip()
        url = (r.get('URL') or '').strip()
        rule_str = (r.get('遷移ルール') or 'DIRECT').strip()
        mode, params = parse_rule(rule_str)

        if mode == 'SKIP' or not url.startswith('http'):
            continue

        try:
            if mode == 'KVIEWER':
                pdfs, errs = fetch_kviewer_pdfs(session, limiter, url)
                errors.extend(errs)
                for p in pdfs:
                    collected.append({
                        'source': source_name,
                        'category': category,
                        'title': p['title'],
                        'pdf_url': p['pdf_url'],
                    })
                continue

            entry_soup = fetch_soup(session, limiter, url)
            if entry_soup is None:
                errors.append(f"{source_name} ({category}) ページ取得失敗: {url}")
                continue

            if mode == 'HOP1':
                subpages = collect_subpages_hop1_from_soup(entry_soup, url, params)
                print(f"[HOP1] {source_name} ({category}): {len(subpages)} サブページ")
                # 親ページ自身の該当セクションに直接 PDF がある場合も取りこぼさない
                for p in extract_pdfs_from_soup(entry_soup, url, params):
                    collected.append({
                        'source': source_name,
                        'category': category,
                        'title': p['title'],
                        'pdf_url': p['pdf_url'],
                    })
                for sub_url in subpages:
                    sub_soup = fetch_soup(session, limiter, sub_url, referer=url)
                    if sub_soup is None:
                        errors.append(f"{source_name} ({category}) サブページ取得失敗: {sub_url}")
                        continue
                    sub_pdfs = extract_pdfs_from_soup(
                        sub_soup,
                        sub_url,
                        {'area': params.get('area'), 'section': params.get('section') if params.get('section') == '現存団体' else None},
                    )
                    if sub_pdfs:
                        for p in sub_pdfs:
                            collected.append({
                                'source': source_name,
                                'category': category,
                                'title': p['title'],
                                'pdf_url': p['pdf_url'],
                            })
                    elif 'pref.hokkaido.lg.jp' in sub_url:
                        # 北海道14支所は 支所ページ -> 各区分ページ -> PDF の2ホップ構成
                        leaf_pages = collect_subpages_hop1_from_soup(sub_soup, sub_url, {'area': 'main'})
                        for leaf_url in leaf_pages:
                            leaf_soup = fetch_soup(session, limiter, leaf_url, referer=sub_url)
                            if leaf_soup is None:
                                errors.append(f"{source_name} ({category}) 支所ページ取得失敗: {leaf_url}")
                                continue
                            for p in extract_pdfs_from_soup(leaf_soup, leaf_url, {'area': 'main'}):
                                collected.append({
                                    'source': source_name,
                                    'category': category,
                                    'title': p['title'],
                                    'pdf_url': p['pdf_url'],
                                })
            else:
                # DIRECT
                for p in extract_pdfs_from_soup(entry_soup, url, params):
                    collected.append({
                        'source': source_name,
                        'category': category,
                        'title': p['title'],
                        'pdf_url': p['pdf_url'],
                    })
        except RateLimitOrBlockedError as exc:
            errors.append(str(exc))
            print(f"[BLOCKED] {exc}", file=sys.stderr)
            break

    return source_name, collected, errors


def index_existing_reports_dir(reports_dir: str) -> Tuple[Dict[str, str], Dict[Tuple[str, str], List[str]], Dict[Tuple[str, str], List[str]]]:
    """
    Reports/2025 内の既存有効 PDF を走査し、以下3つの索引を構築する:
    - exact_names: {filename: full_path}
    - norm_index: {(source, norm_key): [filename, ...]}
    - norm_no_code_index: {(source, norm_key_without_leading_digits): [filename, ...]}
    """
    exact_names: Dict[str, str] = {}
    norm_index: Dict[Tuple[str, str], List[str]] = {}
    norm_no_code_index: Dict[Tuple[str, str], List[str]] = {}

    if not os.path.exists(reports_dir):
        return exact_names, norm_index, norm_no_code_index

    for fn in sorted(os.listdir(reports_dir)):
        full = os.path.join(reports_dir, fn)
        if os.path.isdir(full) or not fn.lower().endswith('.pdf'):
            continue
        if not is_valid_existing_pdf(full):
            continue
        exact_names[fn] = full
        parts = fn.split('_', 2)
        if len(parts) == 3 and parts[0] == TARGET_YEAR_PREFIX:
            src = parts[1]
            stem = parts[2][:-4]
            k1 = normalize_match_key(stem, strip_leading_code=False)
            k2 = normalize_match_key(stem, strip_leading_code=True)
            if k1:
                norm_index.setdefault((src, k1), []).append(fn)
            if k2:
                norm_no_code_index.setdefault((src, k2), []).append(fn)

    return exact_names, norm_index, norm_no_code_index


def assign_filenames_and_reconcile(
    raw_entries: List[Dict[str, str]],
    out_dir: str,
    rename_matched_existing: bool = True,
) -> Tuple[List[Dict[str, str]], Dict[str, int]]:
    """
    重複 URL 排除・一意な保存ファイル名（2025_<ソース>_<団体名>.pdf）割り当て・
    既存ファイルとの突合・正規リネームを行う。
    """
    seen_urls: Set[str] = set()
    deduped: List[Dict[str, str]] = []
    for e in raw_entries:
        u = e['pdf_url']
        if u in seen_urls:
            continue
        seen_urls.add(u)
        deduped.append(e)

    # 既存ファイル索引を構築
    exact_names, norm_index, norm_no_code_index = index_existing_reports_dir(out_dir)
    claimed_existing: Set[str] = set()
    used_target_filenames: Set[str] = set()

    # 第1パス: 完全一致または一意URLから正規ファイル名を決定
    rows_out: List[Dict[str, str]] = []
    matched_exact = 0
    matched_renamed = 0

    for e in deduped:
        src = e['source']
        cat = e['category']
        org_clean = sanitize_filename_part(e['title'])
        base_fn = f"{TARGET_YEAR_PREFIX}_{src}_{org_clean}.pdf"
        target_fn = base_fn
        if target_fn in used_target_filenames:
            url_stem = sanitize_filename_part(Path(urllib.parse.urlparse(e['pdf_url']).path).stem, max_len=30)
            target_fn = f"{TARGET_YEAR_PREFIX}_{src}_{org_clean}_{url_stem}.pdf"
            if target_fn in used_target_filenames:
                h6 = hashlib.sha1(e['pdf_url'].encode('utf-8')).hexdigest()[:6]
                target_fn = f"{TARGET_YEAR_PREFIX}_{src}_{org_clean}_{h6}.pdf"
        used_target_filenames.add(target_fn)

        # 既存ファイル突合（1: 完全一致 -> 2: 正規化名一致 -> 3: 先頭番号除去一致）
        status = '未ダウンロード'
        if target_fn in exact_names and target_fn not in claimed_existing:
            claimed_existing.add(target_fn)
            status = '既ダウンロード'
            matched_exact += 1
        else:
            k1 = normalize_match_key(e['title'], strip_leading_code=False)
            k2 = normalize_match_key(e['title'], strip_leading_code=True)
            cand_list = [fn for fn in norm_index.get((src, k1), []) if fn not in claimed_existing]
            if not cand_list:
                cand_list = [fn for fn in norm_no_code_index.get((src, k2), []) if fn not in claimed_existing]
            if cand_list:
                old_fn = cand_list[0]
                claimed_existing.add(old_fn)
                old_path = os.path.join(out_dir, old_fn)
                new_path = os.path.join(out_dir, target_fn)
                if rename_matched_existing and old_fn != target_fn:
                    if not os.path.exists(new_path):
                        os.rename(old_path, new_path)
                        exact_names.pop(old_fn, None)
                        exact_names[target_fn] = new_path
                        matched_renamed += 1
                        status = '既ダウンロード'
                    elif is_valid_existing_pdf(new_path):
                        status = '既ダウンロード'
                else:
                    status = '既ダウンロード'
                    matched_exact += 1

        rows_out.append({
            'データソース': src,
            '区分': cat,
            '政治団体名/リンク名': e['title'],
            'ダウンロードURL': e['pdf_url'],
            '保存ファイル名': target_fn,
            '保存先パス': os.path.join(out_dir, target_fn),
            'ダウンロード済みフラグ': status,
        })

    stats = {
        'raw_links': len(raw_entries),
        'unique_urls': len(deduped),
        'already_downloaded': sum(1 for r in rows_out if r['ダウンロード済みフラグ'] == '既ダウンロード'),
        'pending_download': sum(1 for r in rows_out if r['ダウンロード済みフラグ'] == '未ダウンロード'),
        'matched_exact': matched_exact,
        'matched_renamed': matched_renamed,
    }
    return rows_out, stats


def _atomic_write_csv(filepath: str, fieldnames: List[str], rows: List[Dict[str, str]]):
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = filepath + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    for attempt in range(5):
        try:
            os.replace(tmp_path, filepath)
            return
        except (PermissionError, OSError):
            time.sleep(0.1 * (attempt + 1))
    os.replace(tmp_path, filepath)


def build_download_list(
    pages_csv: str = DEFAULT_PAGES_CSV,
    out_dir: str = DEFAULT_OUT_DIR,
    out_csv: str = DEFAULT_OUT_CSV,
    summary_json: str = DEFAULT_SUMMARY_JSON,
    delay: float = DEFAULT_CRAWL_DELAY,
    workers: int = 8,
    include_soumu: bool = True,
    rename_matched_existing: bool = True,
) -> Dict:
    """R7_Pages.csv＋総務省一覧から最新の 2025_download_list.csv を構築する。"""
    os.makedirs(out_dir, exist_ok=True)
    limiter = HostRateLimiter(delay=delay)

    with open(pages_csv, 'r', encoding='utf-8-sig') as f:
        page_rows = list(csv.DictReader(f))

    by_source: Dict[str, List[Dict[str, str]]] = {}
    if include_soumu:
        by_source['総務省'] = []
    for r in page_rows:
        src = (r.get('都道府県') or '').strip()
        if src:
            by_source.setdefault(src, []).append(r)

    print(f"[Step 1開始] 対象ソース数: {len(by_source)} (R7_Pages行数: {len(page_rows)}, delay={limiter.delay}s/host)")

    all_entries: List[Dict[str, str]] = []
    all_errors: List[str] = []
    per_source_raw: Dict[str, int] = {}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {
            executor.submit(_crawl_single_source_group, src, rows, limiter): src
            for src, rows in by_source.items()
        }
        for fut in as_completed(futures):
            src, items, errs = fut.result()
            per_source_raw[src] = len(items)
            all_entries.extend(items)
            all_errors.extend(errs)
            print(f"  [収集完了] {src}: {len(items)} 件 (警告/エラー: {len(errs)} 件)")

    # ソース順（総務省 → R7_Pages 都道府県順）に整列
    source_order = list(by_source.keys())
    rank_map = {s: idx for idx, s in enumerate(source_order)}
    all_entries.sort(key=lambda item: (rank_map.get(item['source'], 999), item['pdf_url']))

    rows_out, stats = assign_filenames_and_reconcile(
        all_entries,
        out_dir=out_dir,
        rename_matched_existing=rename_matched_existing,
    )

    fieldnames = [
        'データソース',
        '区分',
        '政治団体名/リンク名',
        'ダウンロードURL',
        '保存ファイル名',
        '保存先パス',
        'ダウンロード済みフラグ',
    ]
    _atomic_write_csv(out_csv, fieldnames, rows_out)

    per_source_final: Dict[str, Dict[str, int]] = {}
    for r in rows_out:
        s = r['データソース']
        st = per_source_final.setdefault(s, {'total': 0, 'downloaded': 0, 'pending': 0})
        st['total'] += 1
        if r['ダウンロード済みフラグ'] == '既ダウンロード':
            st['downloaded'] += 1
        else:
            st['pending'] += 1

    jst = timezone(timedelta(hours=9))
    summary = {
        'generated_at': datetime.now(jst).isoformat(timespec='seconds'),
        'stats': stats,
        'source_count': len(per_source_final),
        'zero_count_sources': [s for s in source_order if per_source_final.get(s, {}).get('total', 0) == 0],
        'error_count': len(all_errors),
        'errors': all_errors[:100],
        'per_source': per_source_final,
    }
    tmp_js = summary_json + '.tmp'
    with open(tmp_js, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    os.replace(tmp_js, summary_json)

    print(f"\n[Step 1完了] CSV: {out_csv}")
    print(f"  サマリー: {json.dumps(stats, ensure_ascii=False)}")
    print(f"  エラー件数: {len(all_errors)} / 0件ソース: {summary['zero_count_sources']}")
    return summary


def main():
    parser = argparse.ArgumentParser(description='令和7年分（2025）全国政治資金収支報告書 ダウンロード一覧生成ツール')
    parser.add_argument('--pages-csv', default=DEFAULT_PAGES_CSV, help='R7_Pages.csv パス')
    parser.add_argument('--out-dir', default=DEFAULT_OUT_DIR, help='2025年分 PDF 保存先ディレクトリ')
    parser.add_argument('--out-csv', default=DEFAULT_OUT_CSV, help='出力 CSV パス')
    parser.add_argument('--summary-json', default=DEFAULT_SUMMARY_JSON, help='サマリー JSON 出力パス')
    parser.add_argument('--delay', type=float, default=DEFAULT_CRAWL_DELAY, help=f'同一ホスト最小アクセス間隔（秒、最小 {MIN_DELAY}）')
    parser.add_argument('--workers', type=int, default=8, help='異なるホスト間の並列数')
    parser.add_argument('--no-soumu', action='store_true', help='総務省分をスキップする')
    args = parser.parse_args()

    validate_delay(args.delay)
    build_download_list(
        pages_csv=args.pages_csv,
        out_dir=args.out_dir,
        out_csv=args.out_csv,
        summary_json=args.summary_json,
        delay=args.delay,
        workers=args.workers,
        include_soumu=not args.no_soumu,
    )


if __name__ == '__main__':
    main()
