# -*- coding: utf-8 -*-
"""
sync_pdf_source_urls.py - 自治体・総務省公開 PDF のリンク切れ検知 & 差し替え URL 再同期ツール

data/r7_pages.csv（47都道府県）および総務省一覧を再クロールして最新 PDF URL 一覧を収集し、
base.db（および公開 DB・2025_download_list.csv）の既登録 URL と突合する。
差し替え等で旧 URL がリンク切れ（404 等）になり、新 URL が HTTP 200 (PDF) で確認された場合、
--apply 指定時のみ安全ガード付きで一括更新し、AGENTS.md 第6章準拠の 2 行ヘッダ CSV 監査レポートを出力する。
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import urllib.parse

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.domain import (  # noqa: E402
    DEFAULT_HEADERS,
    DEFAULT_PAGES_CSV,
    DEFAULT_PUBLIC_DB_PATH,
    REPO_ROOT as DOMAIN_REPO_ROOT,
    RateLimitOrBlockedError,
    extract_org_pdf_filename,
    resolve_pref_code,
)
from pipeline.ingest.build_r7_download_list import (  # noqa: E402
    DEFAULT_CRAWL_DELAY,
    HostRateLimiter,
    _crawl_single_source_group,
    normalize_match_key,
)
from pipeline.io_utils import (  # noqa: E402
    atomic_write_csv,
    atomic_write_json,
    utc_now_iso,
    write_two_row_csv,
)

# Windows コンソール文字化け対策
if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

from pipeline.paths import get_default_base_db, get_private_data_dir  # noqa: E402

DEFAULT_BASE_DB_PATH = str(get_default_base_db())
DEFAULT_DOWNLOAD_LIST_PATH = str(DOMAIN_REPO_ROOT / "Reports" / "2025_download_list.csv")
DEFAULT_REPORT_DIR = str(get_private_data_dir() / "url_sync_reports")

AUDIT_CSV_COLUMNS: List[Tuple[str, str]] = [
    ("report_uid", "論理報告書ID"),
    ("pref_name", "所管都道府県_区分"),
    ("org_name", "政治団体名"),
    ("match_status", "突合判定ステータス"),
    ("old_url", "変更前PDF_URL"),
    ("old_http_status", "変更前URL_HTTPステータス"),
    ("new_url", "変更後PDF_URL"),
    ("new_http_status", "変更後URL_HTTPステータス"),
    ("new_last_modified", "変更後URL_更新日時"),
    ("needs_re_ocr", "差し替え再OCR要否"),
    ("applied", "DB更新適用フラグ"),
]


@dataclass
class UrlProbeResult:
    url: str
    status_code: Optional[int]
    content_type: str
    content_length: Optional[int]
    last_modified: str
    error: str = ""

    @property
    def is_valid_pdf_ok(self) -> bool:
        if self.status_code not in (200, 206):
            return False
        ct = (self.content_type or "").lower()
        return ("pdf" in ct) or ("octet-stream" in ct) or (not ct and self.url.lower().endswith(".pdf"))

    @property
    def is_broken(self) -> bool:
        if self.status_code is None:
            return True
        return self.status_code in (404, 410) or self.status_code >= 500


def probe_url_status(
    session: requests.Session,
    limiter: HostRateLimiter,
    url: str,
    timeout: int = 20,
) -> UrlProbeResult:
    """HostRateLimiter 準拠で HEAD（405時は Range GET）を実行し URL の生存と種別を検証する。"""
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return UrlProbeResult(url=u, status_code=None, content_type="", content_length=None, last_modified="", error="non-http url")

    host = urllib.parse.urlparse(u).netloc.lower()
    if limiter.is_blocked(host):
        raise RateLimitOrBlockedError(f"ホスト {host} は 403/429 のためアクセス停止中")

    lock = limiter._get_host_lock(host)
    with lock:
        last_err = ""
        for attempt in range(1, 3):
            elapsed = time.monotonic() - limiter._last_ts.get(host, 0.0)
            if elapsed < limiter.delay:
                time.sleep(limiter.delay - elapsed)
            limiter._last_ts[host] = time.monotonic()
            try:
                resp = session.head(u, allow_redirects=True, timeout=timeout)
                if resp.status_code in (403, 429):
                    limiter.mark_blocked(host)
                    raise RateLimitOrBlockedError(
                        f"HTTP {resp.status_code} を検知したためホスト {host} を即時中断: {u}"
                    )
                if resp.status_code in (405, 501):
                    elapsed2 = time.monotonic() - limiter._last_ts.get(host, 0.0)
                    if elapsed2 < limiter.delay:
                        time.sleep(limiter.delay - elapsed2)
                    limiter._last_ts[host] = time.monotonic()
                    resp = session.get(
                        u,
                        headers={"Range": "bytes=0-0"},
                        allow_redirects=True,
                        stream=True,
                        timeout=timeout,
                    )
                    if resp.status_code in (403, 429):
                        limiter.mark_blocked(host)
                        raise RateLimitOrBlockedError(
                            f"HTTP {resp.status_code} を検知したためホスト {host} を即時中断: {u}"
                        )
                cl_raw = resp.headers.get("Content-Length")
                try:
                    cl_val = int(cl_raw) if cl_raw is not None else None
                except ValueError:
                    cl_val = None
                ct = str(resp.headers.get("Content-Type") or "")
                lm = str(resp.headers.get("Last-Modified") or "")
                status = int(resp.status_code)
                if hasattr(resp, "close"):
                    resp.close()
                return UrlProbeResult(
                    url=u,
                    status_code=status,
                    content_type=ct,
                    content_length=cl_val,
                    last_modified=lm,
                )
            except RateLimitOrBlockedError:
                raise
            except Exception as exc:
                last_err = str(exc)
                if attempt < 2:
                    time.sleep(0.8)
        return UrlProbeResult(
            url=u,
            status_code=None,
            content_type="",
            content_length=None,
            last_modified="",
            error=last_err,
        )


def load_pages_by_source(pages_csv: str) -> Dict[str, List[Dict[str, str]]]:
    """data/r7_pages.csv を 都道府県/データソース単位の辞書に読み込む。"""
    grouped: Dict[str, List[Dict[str, str]]] = {}
    with open(pages_csv, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            src = (row.get("都道府県") or "").strip()
            if not src:
                continue
            grouped.setdefault(src, []).append(dict(row))
    return grouped


def index_crawled_entries(entries: Sequence[Dict[str, str]]) -> Dict[str, List[Dict[str, str]]]:
    """クロール結果から正規化団体名キー -> 重複排除済み PDF 候補リストを構築する。"""
    by_key: Dict[str, List[Dict[str, str]]] = {}
    seen_url_per_key: Dict[str, set] = {}
    for item in entries:
        pdf_url = str(item.get("pdf_url") or "").strip()
        title = str(item.get("title") or "").strip()
        if not pdf_url.startswith(("http://", "https://")) or not title:
            continue
        key = normalize_match_key(title)
        if not key:
            continue
        seen = seen_url_per_key.setdefault(key, set())
        if pdf_url in seen:
            continue
        seen.add(pdf_url)
        by_key.setdefault(key, []).append(
            {
                "title": title,
                "pdf_url": pdf_url,
                "category": str(item.get("category") or "").strip(),
            }
        )
    return by_key


def _fetch_target_reports(
    conn: sqlite3.Connection,
    pref_code: str,
    fiscal_year: str,
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT cr.report_uid,
               cr.org_entity_id,
               cr.fiscal_year,
               cr.pdf_url,
               cr.local_pdf_path,
               cr.source_pdf_name,
               cr.org_source_pdf_name,
               co.org_name,
               br.org_name_listed,
               br.pref_code,
               COALESCE(cp.pref_name, '') AS pref_name
        FROM core_reports cr
        JOIN base_reports br ON br.report_uid = cr.report_uid
        LEFT JOIN core_organizations co ON co.entity_id = cr.org_entity_id
        LEFT JOIN core_prefectures cp ON cp.pref_code = br.pref_code
        WHERE br.pref_code = ? AND cr.fiscal_year = ?
        ORDER BY cr.report_uid ASC
        """,
        (pref_code, fiscal_year),
    ).fetchall()
    result: List[Dict[str, Any]] = []
    for r in rows:
        result.append(dict(r))
    return result


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    if not exists:
        return set()
    return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()}


def _apply_updates_to_base_db(
    base_db_path: str,
    updates: Sequence[Dict[str, Any]],
) -> Dict[str, int]:
    """検証済みの URL 更新を単一トランザクションで base.db へ反映する。"""
    counts = {
        "pdf_files": 0,
        "core_reports": 0,
        "core_organizations": 0,
        "core_org_politician_links": 0,
        "core_income_lines": 0,
        "core_expense_lines": 0,
    }
    if not updates:
        return counts

    conn = sqlite3.connect(base_db_path, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        for u in updates:
            uid = int(u["report_uid"])
            org_eid = str(u["org_entity_id"] or "")
            fy = str(u["fiscal_year"])
            old_url = str(u["old_url"] or "")
            new_url = str(u["new_url"])
            old_name = str(u["old_org_source_pdf_name"] or "")
            new_name = str(u["new_org_source_pdf_name"])

            if old_url:
                cur = conn.execute(
                    "UPDATE pdf_files SET source_pdf_url = ? WHERE report_uid = ? AND source_pdf_url = ?",
                    (new_url, uid, old_url),
                )
            else:
                cur = conn.execute(
                    "UPDATE pdf_files SET source_pdf_url = ? WHERE report_uid = ? AND COALESCE(source_pdf_url, '') = ''",
                    (new_url, uid),
                )
            if cur.rowcount == 0:
                pf_cnt = conn.execute(
                    "SELECT COUNT(*) FROM pdf_files WHERE report_uid = ?",
                    (uid,),
                ).fetchone()[0]
                if pf_cnt == 1:
                    cur = conn.execute(
                        "UPDATE pdf_files SET source_pdf_url = ? WHERE report_uid = ?",
                        (new_url, uid),
                    )
            counts["pdf_files"] += max(0, cur.rowcount)

            cur = conn.execute(
                "UPDATE core_reports SET pdf_url = ?, org_source_pdf_name = ? WHERE report_uid = ?",
                (new_url, new_name, uid),
            )
            counts["core_reports"] += max(0, cur.rowcount)

            if org_eid and old_name:
                cur = conn.execute(
                    "UPDATE core_organizations SET org_source_pdf_name = ? WHERE entity_id = ? AND org_source_pdf_name = ?",
                    (new_name, org_eid, old_name),
                )
                counts["core_organizations"] += max(0, cur.rowcount)

                cur = conn.execute(
                    """
                    UPDATE core_org_politician_links
                    SET org_source_pdf_name = ?
                    WHERE org_entity_id = ? AND fiscal_year = ? AND org_source_pdf_name = ?
                    """,
                    (new_name, org_eid, fy, old_name),
                )
                counts["core_org_politician_links"] += max(0, cur.rowcount)

            if old_name:
                cur = conn.execute(
                    "UPDATE core_income_lines SET org_source_pdf_name = ? WHERE report_uid = ? AND org_source_pdf_name = ?",
                    (new_name, uid, old_name),
                )
                counts["core_income_lines"] += max(0, cur.rowcount)

                cur = conn.execute(
                    "UPDATE core_expense_lines SET org_source_pdf_name = ? WHERE report_uid = ? AND org_source_pdf_name = ?",
                    (new_name, uid, old_name),
                )
                counts["core_expense_lines"] += max(0, cur.rowcount)
            else:
                cur = conn.execute(
                    "UPDATE core_income_lines SET org_source_pdf_name = ? WHERE report_uid = ? AND COALESCE(org_source_pdf_name, '') = ''",
                    (new_name, uid),
                )
                counts["core_income_lines"] += max(0, cur.rowcount)

                cur = conn.execute(
                    "UPDATE core_expense_lines SET org_source_pdf_name = ? WHERE report_uid = ? AND COALESCE(org_source_pdf_name, '') = ''",
                    (new_name, uid),
                )
                counts["core_expense_lines"] += max(0, cur.rowcount)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return counts


def _apply_updates_to_public_db(
    public_db_path: str,
    updates: Sequence[Dict[str, Any]],
) -> Dict[str, int]:
    """存在する場合、data/political_funds_public.db も単一トランザクションで同期更新する。"""
    counts = {
        "reports": 0,
        "organizations": 0,
        "income_lines": 0,
        "expense_lines": 0,
    }
    if not updates or not public_db_path or not os.path.exists(public_db_path):
        return counts

    conn = sqlite3.connect(public_db_path, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        rep_cols = _table_columns(conn, "reports")
        org_cols = _table_columns(conn, "organizations")
        inc_cols = _table_columns(conn, "income_lines")
        exp_cols = _table_columns(conn, "expense_lines")

        if "report_uid" not in rep_cols or "pdf_url" not in rep_cols:
            return counts

        conn.execute("BEGIN IMMEDIATE")
        for u in updates:
            uid = int(u["report_uid"])
            new_url = str(u["new_url"])
            old_name = str(u["old_org_source_pdf_name"] or "")
            new_name = str(u["new_org_source_pdf_name"])

            org_uid_row = conn.execute(
                "SELECT org_unique_entity_id FROM reports WHERE report_uid = ?",
                (uid,),
            ).fetchone()
            org_uid = str(org_uid_row[0] or "") if org_uid_row else ""

            if "org_source_pdf_name" in rep_cols:
                cur = conn.execute(
                    "UPDATE reports SET pdf_url = ?, org_source_pdf_name = ? WHERE report_uid = ?",
                    (new_url, new_name, uid),
                )
            else:
                cur = conn.execute(
                    "UPDATE reports SET pdf_url = ? WHERE report_uid = ?",
                    (new_url, uid),
                )
            counts["reports"] += max(0, cur.rowcount)

            if org_uid and "org_source_pdf_name" in org_cols and "unique_entity_id" in org_cols and old_name:
                cur = conn.execute(
                    """
                    UPDATE organizations
                    SET org_source_pdf_name = ?
                    WHERE unique_entity_id = ? AND org_source_pdf_name = ?
                    """,
                    (new_name, org_uid, old_name),
                )
                counts["organizations"] += max(0, cur.rowcount)

            for tbl_name, tbl_cols in (("income_lines", inc_cols), ("expense_lines", exp_cols)):
                if "report_uid" in tbl_cols and "org_source_pdf_name" in tbl_cols:
                    if old_name:
                        cur = conn.execute(
                            f'UPDATE "{tbl_name}" SET org_source_pdf_name = ? WHERE report_uid = ? AND org_source_pdf_name = ?',
                            (new_name, uid, old_name),
                        )
                    else:
                        cur = conn.execute(
                            f'UPDATE "{tbl_name}" SET org_source_pdf_name = ? WHERE report_uid = ? AND COALESCE(org_source_pdf_name, \'\') = \'\'',
                            (new_name, uid),
                        )
                    counts[tbl_name] += max(0, cur.rowcount)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return counts


def _apply_updates_to_download_list(
    download_list_path: str,
    url_map: Dict[str, str],
) -> int:
    """Reports/2025_download_list.csv の旧 URL を新 URL へアトミックに置換する。"""
    if not url_map or not download_list_path or not os.path.exists(download_list_path):
        return 0
    rows: List[Dict[str, str]] = []
    fieldnames: List[str] = []
    changed = 0
    with open(download_list_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        for row in reader:
            old_u = str(row.get("ダウンロードURL") or "").strip()
            if old_u in url_map:
                row["ダウンロードURL"] = url_map[old_u]
                changed += 1
            rows.append(row)
    if changed > 0 and fieldnames:
        atomic_write_csv(download_list_path, fieldnames, rows)
    return changed


def sync_source_urls(
    *,
    sources: Sequence[str],
    base_db_path: str,
    public_db_path: Optional[str],
    pages_csv: str,
    download_list_path: Optional[str],
    report_dir: str,
    fiscal_year: str = "R7",
    delay: float = DEFAULT_CRAWL_DELAY,
    apply: bool = False,
    update_download_list: bool = False,
    include_live_replaced: bool = False,
    crawler_fn=_crawl_single_source_group,
    probe_fn=probe_url_status,
) -> Dict[str, Any]:
    """指定自治体ソースを再クロールし、URL 突合・生存確認・任意適用・監査レポート出力を行う。"""
    pages_by_source = load_pages_by_source(pages_csv)
    target_sources = [s for s in sources if s in pages_by_source]
    missing_sources = [s for s in sources if s not in pages_by_source]
    if missing_sources:
        raise ValueError(f"r7_pages.csv に存在しないソースが指定されました: {missing_sources}")

    limiter = HostRateLimiter(delay=delay)
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)

    audit_rows: List[Dict[str, Any]] = []
    pending_updates: List[Dict[str, Any]] = []
    crawl_errors: List[str] = []

    stats: Dict[str, Any] = {
        "started_at": utc_now_iso(),
        "fiscal_year": fiscal_year,
        "apply": bool(apply),
        "include_live_replaced": bool(include_live_replaced),
        "sources": list(target_sources),
        "total_reports_checked": 0,
        "matched_unchanged": 0,
        "replaced_broken_old": 0,
        "replaced_live_old": 0,
        "rejected_new_invalid": 0,
        "ambiguous": 0,
        "unmatched": 0,
        "applied_reports": 0,
        "base_db_updates": {},
        "public_db_updates": {},
        "download_list_updates": 0,
        "crawl_errors": crawl_errors,
    }

    ro_conn = sqlite3.connect(f"file:{Path(base_db_path).resolve()}?mode=ro", uri=True, timeout=30)
    ro_conn.row_factory = sqlite3.Row
    try:
        reports_by_source: Dict[str, List[Dict[str, Any]]] = {}
        for src in target_sources:
            pcode = resolve_pref_code(src, default="")
            if not pcode:
                raise ValueError(f"都道府県コードを解決できません: {src}")
            reports_by_source[src] = _fetch_target_reports(ro_conn, pcode, fiscal_year)
    finally:
        ro_conn.close()

    for src in target_sources:
        _, crawled_items, errs = crawler_fn(src, pages_by_source[src], limiter)
        crawl_errors.extend(errs)
        crawled_index = index_crawled_entries(crawled_items)
        reports = reports_by_source.get(src, [])

        for rep in reports:
            stats["total_reports_checked"] += 1
            uid = int(rep["report_uid"])
            org_name = str(rep.get("org_name") or rep.get("org_name_listed") or "").strip()
            old_url = str(rep.get("pdf_url") or "").strip()
            pref_label = str(rep.get("pref_name") or src).strip()

            cands: List[Dict[str, str]] = []
            for raw_name in (rep.get("org_name"), rep.get("org_name_listed")):
                mk = normalize_match_key(str(raw_name or ""))
                if mk and mk in crawled_index:
                    cands = crawled_index[mk]
                    break

            if not cands:
                stats["unmatched"] += 1
                continue

            if len(cands) > 1:
                stats["ambiguous"] += 1
                audit_rows.append(
                    {
                        "report_uid": uid,
                        "pref_name": pref_label,
                        "org_name": org_name,
                        "match_status": "ambiguous",
                        "old_url": old_url,
                        "old_http_status": None,
                        "new_url": ";".join(c["pdf_url"] for c in cands),
                        "new_http_status": None,
                        "new_last_modified": None,
                        "needs_re_ocr": 0,
                        "applied": 0,
                    }
                )
                continue

            new_url = str(cands[0]["pdf_url"]).strip()
            if new_url == old_url:
                stats["matched_unchanged"] += 1
                continue

            old_probe = probe_fn(session, limiter, old_url) if old_url else UrlProbeResult("", None, "", None, "", "empty")
            new_probe = probe_fn(session, limiter, new_url)

            if not new_url.startswith(("http://", "https://")) or not new_probe.is_valid_pdf_ok:
                stats["rejected_new_invalid"] += 1
                audit_rows.append(
                    {
                        "report_uid": uid,
                        "pref_name": pref_label,
                        "org_name": org_name,
                        "match_status": "rejected_new_invalid",
                        "old_url": old_url,
                        "old_http_status": old_probe.status_code,
                        "new_url": new_url,
                        "new_http_status": new_probe.status_code,
                        "new_last_modified": new_probe.last_modified or None,
                        "needs_re_ocr": 0,
                        "applied": 0,
                    }
                )
                continue

            old_broken = old_probe.is_broken or not old_url
            if old_broken:
                match_status = "replaced_broken_old"
                stats["replaced_broken_old"] += 1
                can_apply = True
            else:
                match_status = "replaced_live_old"
                stats["replaced_live_old"] += 1
                can_apply = bool(include_live_replaced)

            will_apply = bool(apply and can_apply)
            audit_rows.append(
                {
                    "report_uid": uid,
                    "pref_name": pref_label,
                    "org_name": org_name,
                    "match_status": match_status,
                    "old_url": old_url,
                    "old_http_status": old_probe.status_code,
                    "new_url": new_url,
                    "new_http_status": new_probe.status_code,
                    "new_last_modified": new_probe.last_modified or None,
                    "needs_re_ocr": 1,
                    "applied": 1 if will_apply else 0,
                }
            )

            if will_apply:
                old_org_pdf = str(rep.get("org_source_pdf_name") or "") or extract_org_pdf_filename(old_url, rep.get("local_pdf_path"))
                new_org_pdf = extract_org_pdf_filename(new_url, None)
                pending_updates.append(
                    {
                        "report_uid": uid,
                        "org_entity_id": rep.get("org_entity_id"),
                        "fiscal_year": rep.get("fiscal_year") or fiscal_year,
                        "old_url": old_url,
                        "new_url": new_url,
                        "old_org_source_pdf_name": old_org_pdf,
                        "new_org_source_pdf_name": new_org_pdf,
                    }
                )

    if apply and pending_updates:
        stats["base_db_updates"] = _apply_updates_to_base_db(base_db_path, pending_updates)
        if public_db_path and os.path.exists(public_db_path):
            stats["public_db_updates"] = _apply_updates_to_public_db(public_db_path, pending_updates)
        if update_download_list and download_list_path:
            url_map = {u["old_url"]: u["new_url"] for u in pending_updates if u["old_url"]}
            stats["download_list_updates"] = _apply_updates_to_download_list(download_list_path, url_map)
        stats["applied_reports"] = len(pending_updates)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    out_dir = Path(report_dir)
    csv_path = out_dir / f"url_sync_{ts}.csv"
    json_path = out_dir / f"url_sync_{ts}.json"

    write_two_row_csv(csv_path, AUDIT_CSV_COLUMNS, audit_rows)
    stats["finished_at"] = utc_now_iso()
    stats["audit_csv_path"] = str(csv_path)
    stats["audit_row_count"] = len(audit_rows)
    atomic_write_json(json_path, stats)
    stats["summary_json_path"] = str(json_path)
    return stats


def _parse_sources(pref_args: Optional[Sequence[str]], use_all: bool, pages_csv: str) -> List[str]:
    if use_all:
        return list(load_pages_by_source(pages_csv).keys())
    selected: List[str] = []
    for raw in pref_args or []:
        for part in str(raw).split(","):
            name = part.strip()
            if name and name not in selected:
                selected.append(name)
    if not selected:
        raise ValueError("--pref または --all のいずれかを指定してください。")
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(
        description="自治体公開 PDF のリンク切れ検知 & 差し替え URL 再同期ツール"
    )
    parser.add_argument("--pref", action="append", default=[], help="対象都道府県/ソース名（カンマ区切り・複数指定可、例: 埼玉県）")
    parser.add_argument("--all", action="store_true", help="r7_pages.csv 内の全ソースを対象にする")
    parser.add_argument("--base-db", default=DEFAULT_BASE_DB_PATH, help="正本 base.db パス")
    parser.add_argument("--public-db", default=DEFAULT_PUBLIC_DB_PATH, help="公開用 political_funds_public.db パス")
    parser.add_argument("--pages-csv", default=DEFAULT_PAGES_CSV, help="data/r7_pages.csv パス")
    parser.add_argument("--download-list", default=DEFAULT_DOWNLOAD_LIST_PATH, help="Reports/2025_download_list.csv パス")
    parser.add_argument("--report-dir", default=DEFAULT_REPORT_DIR, help="監査レポート出力先ディレクトリ")
    parser.add_argument("--fiscal-year", default="R7", help="対象会計年度コード（既定: R7）")
    parser.add_argument("--delay", type=float, default=DEFAULT_CRAWL_DELAY, help="同一ホスト最小アクセス間隔（秒）")
    parser.add_argument("--apply", action="store_true", help="検証済み差し替え URL を base.db / public.db に適用する（未指定時は dry-run）")
    parser.add_argument("--update-download-list", action="store_true", help="--apply 時に 2025_download_list.csv の旧 URL も置換する")
    parser.add_argument("--include-live-replaced", action="store_true", help="旧 URL が 200 のまま別 URL に差し替わった場合も適用対象に含める")
    args = parser.parse_args()

    sources = _parse_sources(args.pref, args.all, args.pages_csv)
    summary = sync_source_urls(
        sources=sources,
        base_db_path=args.base_db,
        public_db_path=args.public_db,
        pages_csv=args.pages_csv,
        download_list_path=args.download_list,
        report_dir=args.report_dir,
        fiscal_year=args.fiscal_year,
        delay=args.delay,
        apply=args.apply,
        update_download_list=args.update_download_list,
        include_live_replaced=args.include_live_replaced,
    )
    print(
        f"[sync_pdf_source_urls] apply={summary['apply']} checked={summary['total_reports_checked']} "
        f"unchanged={summary['matched_unchanged']} replaced_broken={summary['replaced_broken_old']} "
        f"replaced_live={summary['replaced_live_old']} rejected={summary['rejected_new_invalid']} "
        f"ambiguous={summary['ambiguous']} unmatched={summary['unmatched']} "
        f"applied={summary['applied_reports']}"
    )
    if summary["base_db_updates"]:
        print(f"[base.db] {summary['base_db_updates']}")
    if summary["public_db_updates"]:
        print(f"[public.db] {summary['public_db_updates']}")
    if summary["download_list_updates"]:
        print(f"[download_list.csv] updated={summary['download_list_updates']}")
    print(f"[audit_csv] {summary['audit_csv_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
