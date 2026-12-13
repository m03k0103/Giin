# -*- coding: utf-8 -*-
"""SQLite WAL-mode job & extraction persistence layer for resumable PDF batch processing."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pypdfium2 as pdfium

from .io_utils import utc_now_iso as _utc_now

COUNTERPARTY_FORM_NOS = frozenset({4, 5, 7, 8, 11, 12, 14, 15, 16})


def _fmt_duration(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _compute_sha256(file_path: str) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect_db(db_path: str, timeout: float = 30.0) -> sqlite3.Connection:
    """Open SQLite connection configured with WAL mode, NORMAL sync, and busy timeout."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=timeout)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)};")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Initialize pdf_files, page_jobs, extracted_rows (with cleansing/ID cols), and entity registry tables."""
    from .entity_id.registry import init_entity_schema

    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pdf_files (
                file_id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT NOT NULL UNIQUE,
                file_hash TEXT NOT NULL,
                total_pages INTEGER NOT NULL,
                registered_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS page_jobs (
                job_id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
                page_no INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'processing', 'done', 'error')),
                retry_count INTEGER NOT NULL DEFAULT 0,
                needs_review INTEGER NOT NULL DEFAULT 0,
                error_message TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE (file_id, page_no)
            );

            CREATE INDEX IF NOT EXISTS idx_page_jobs_status
                ON page_jobs (status, file_id, page_no);

            CREATE INDEX IF NOT EXISTS idx_page_jobs_review
                ON page_jobs (needs_review, status);

            CREATE TABLE IF NOT EXISTS extracted_rows (
                row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL REFERENCES page_jobs(job_id) ON DELETE CASCADE,
                file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
                page_no INTEGER NOT NULL,
                section_type TEXT,
                item_name TEXT,
                amount INTEGER,
                date_str TEXT,
                payer_or_payee TEXT,
                address TEXT,
                occupation TEXT,
                remarks TEXT,
                raw_text TEXT,
                confidence REAL,
                page_category TEXT DEFAULT NULL,
                cleaned_payer_or_payee TEXT DEFAULT '',
                payer_entity_key TEXT DEFAULT '',
                cleaned_address TEXT DEFAULT '',
                address_entity_key TEXT DEFAULT '',
                postal_code TEXT DEFAULT '',
                cleaned_occupation TEXT DEFAULT '',
                entity_id TEXT DEFAULT '',
                confidence_flags TEXT DEFAULT '[]'
            );

            CREATE INDEX IF NOT EXISTS idx_extracted_rows_job
                ON extracted_rows (job_id);

            CREATE INDEX IF NOT EXISTS idx_extracted_rows_file_page
                ON extracted_rows (file_id, page_no);
            """
        )

        # Non-destructive ALTER TABLE migrations for pre-existing DBs created before extension cols
        pf_cols = {r[1] for r in conn.execute("PRAGMA table_info(pdf_files)").fetchall()}
        if "is_zero_activity" not in pf_cols:
            conn.execute("ALTER TABLE pdf_files ADD COLUMN is_zero_activity INTEGER NOT NULL DEFAULT 0")
        if "is_enriched" not in pf_cols:
            conn.execute("ALTER TABLE pdf_files ADD COLUMN is_enriched INTEGER NOT NULL DEFAULT 0")

        job_cols = {r[1] for r in conn.execute("PRAGMA table_info(page_jobs)").fetchall()}
        for col_name, col_def in (
            ("detected_form_no", "INTEGER DEFAULT NULL"),
            ("is_attachment", "INTEGER NOT NULL DEFAULT 0"),
            ("structured_json", "TEXT DEFAULT NULL"),
            ("is_skipped", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if col_name not in job_cols:
                conn.execute(f"ALTER TABLE page_jobs ADD COLUMN {col_name} {col_def}")

        existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(extracted_rows)").fetchall()}
        for col_name, col_def in (
            ("page_category", "TEXT DEFAULT NULL"),
            ("cleaned_payer_or_payee", "TEXT DEFAULT ''"),
            ("payer_entity_key", "TEXT DEFAULT ''"),
            ("cleaned_address", "TEXT DEFAULT ''"),
            ("address_entity_key", "TEXT DEFAULT ''"),
            ("postal_code", "TEXT DEFAULT ''"),
            ("cleaned_occupation", "TEXT DEFAULT ''"),
            ("entity_id", "TEXT DEFAULT ''"),
            ("confidence_flags", "TEXT DEFAULT '[]'"),
        ):
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE extracted_rows ADD COLUMN {col_name} {col_def}")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_extracted_rows_entity_id ON extracted_rows (entity_id)")
    init_entity_schema(conn, is_private=True)


def recover_zombie_jobs(conn: sqlite3.Connection) -> int:
    """Reset any interrupted 'processing' jobs back to 'pending' on startup."""
    now = _utc_now()
    with conn:
        cur = conn.execute(
            """
            UPDATE page_jobs
               SET status = 'pending',
                   retry_count = retry_count + 1,
                   updated_at = ?
             WHERE status = 'processing'
            """,
            (now,),
        )
        return cur.rowcount


def requeue_error_jobs(conn: sqlite3.Connection) -> int:
    """Re-queue jobs in 'error' status back to 'pending'."""
    now = _utc_now()
    with conn:
        cur = conn.execute(
            """
            UPDATE page_jobs
               SET status = 'pending',
                   error_message = NULL,
                   updated_at = ?
             WHERE status = 'error'
            """,
            (now,),
        )
        return cur.rowcount


def requeue_review_jobs(conn: sqlite3.Connection) -> int:
    """Re-queue jobs marked with needs_review = 1 back to 'pending'."""
    now = _utc_now()
    with conn:
        cur = conn.execute(
            """
            UPDATE page_jobs
               SET status = 'pending',
                   error_message = NULL,
                   updated_at = ?
             WHERE needs_review = 1
               AND status IN ('done', 'error')
            """,
            (now,),
        )
        return cur.rowcount


def register_pdf_files(
    conn: sqlite3.Connection,
    pdf_dir: Optional[str] = None,
    pdf_paths: Optional[Iterable[str]] = None,
    chunk_size: int = 50,
) -> Tuple[int, int]:
    """Scan pdf_dir or explicit pdf_paths and register per-page jobs idempotently.

    Returns (new_or_updated_files, new_page_jobs_created).
    """
    chunk_size = int(chunk_size)
    if chunk_size < 1:
        raise ValueError(f"chunk_size must be >= 1, got {chunk_size}")
    resolved_paths: List[Path] = []
    if pdf_paths is not None:
        seen_abs = set()
        for raw_p in pdf_paths:
            if not str(raw_p or "").strip():
                continue
            p = Path(str(raw_p)).resolve()
            if not p.is_file():
                raise FileNotFoundError(f"PDF file not found: {raw_p}")
            key = str(p)
            if key not in seen_abs:
                seen_abs.add(key)
                resolved_paths.append(p)
        resolved_paths.sort()
    elif pdf_dir is not None:
        root = Path(pdf_dir)
        if not root.exists():
            raise FileNotFoundError(f"PDF directory not found: {pdf_dir}")
        resolved_paths = sorted(p for p in root.rglob("*.pdf") if p.is_file())
    else:
        raise ValueError("Either pdf_dir or pdf_paths must be provided.")

    registered_files = 0
    created_jobs = 0
    now = _utc_now()
    total_files = len(resolved_paths)
    t_scan = time.perf_counter()

    existing_map: Dict[str, Tuple[int, str, int]] = {
        str(r["file_path"]): (int(r["file_id"]), str(r["file_hash"]), int(r["total_pages"]))
        for r in conn.execute("SELECT file_id, file_path, file_hash, total_pages FROM pdf_files").fetchall()
    }

    for start in range(0, total_files, chunk_size):
        chunk_paths = resolved_paths[start : start + chunk_size]
        prepared: List[Tuple[str, str, int, Optional[Tuple[int, str, int]]]] = []
        for pdf_path in chunk_paths:
            abs_path = str(pdf_path.resolve())
            file_hash = _compute_sha256(abs_path)
            ex = existing_map.get(abs_path)
            if ex is not None and ex[1] == file_hash and ex[2] > 0:
                total_pages = ex[2]
            else:
                doc = pdfium.PdfDocument(abs_path)
                try:
                    total_pages = len(doc)
                finally:
                    doc.close()
            prepared.append((abs_path, file_hash, total_pages, ex))

        with conn:
            for abs_path, file_hash, total_pages, ex in prepared:
                if ex is None:
                    cur = conn.execute(
                        """
                        INSERT INTO pdf_files (file_path, file_hash, total_pages, registered_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (abs_path, file_hash, total_pages, now),
                    )
                    file_id = int(cur.lastrowid)
                    registered_files += 1
                    existing_map[abs_path] = (file_id, file_hash, total_pages)
                else:
                    file_id = ex[0]
                    if ex[1] != file_hash or ex[2] != total_pages:
                        conn.execute(
                            """
                            UPDATE pdf_files
                               SET file_hash = ?, total_pages = ?, is_zero_activity = 0, is_enriched = 0, registered_at = ?
                             WHERE file_id = ?
                            """,
                            (file_hash, total_pages, now, file_id),
                        )
                        conn.execute(
                            """
                            UPDATE page_jobs
                               SET status = 'pending', is_skipped = 0, structured_json = NULL, error_message = NULL, updated_at = ?
                             WHERE file_id = ?
                            """,
                            (now, file_id),
                        )
                        registered_files += 1
                        existing_map[abs_path] = (file_id, file_hash, total_pages)

                for page_no in range(1, total_pages + 1):
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO page_jobs (file_id, page_no, status, updated_at)
                        VALUES (?, ?, 'pending', ?)
                        """,
                        (file_id, page_no, now),
                    )
                    created_jobs += cur.rowcount

        scanned = min(start + len(chunk_paths), total_files)
        if total_files >= chunk_size:
            elapsed = max(0.01, time.perf_counter() - t_scan)
            rate = scanned / elapsed
            eta_s = ((total_files - scanned) / rate) if rate > 0 else 0.0
            print(
                f"[SCAN] {scanned:,}/{total_files:,} ({scanned * 100.0 / total_files:.1f}%) "
                f"new_files={registered_files:,} new_jobs={created_jobs:,} "
                f"elapsed={_fmt_duration(elapsed)} eta={_fmt_duration(eta_s)}",
                flush=True,
            )

    return registered_files, created_jobs


_CLAIM_STANDARD_SQL = """
    SELECT j.job_id, j.file_id, j.page_no, j.retry_count,
           f.file_path, f.total_pages
      FROM page_jobs j
      JOIN pdf_files f ON f.file_id = j.file_id
     WHERE j.status = 'pending'
     ORDER BY j.file_id ASC, j.page_no ASC
     LIMIT 1
"""

_CLAIM_SON2_FIRST_SQL = """
    SELECT j.job_id, j.file_id, j.page_no, j.retry_count,
           f.file_path, f.total_pages
      FROM page_jobs j
      JOIN pdf_files f ON f.file_id = j.file_id
     WHERE j.status = 'pending'
       AND NOT EXISTS (
           SELECT 1 FROM page_jobs j2
            WHERE j2.file_id = j.file_id
              AND j2.page_no = 2
              AND j.page_no != 2
              AND j2.status IN ('pending', 'processing')
              AND f.file_path NOT GLOB '*（[2-9]／*'
              AND f.file_path NOT GLOB '*([2-9]/*'
              AND f.file_path NOT GLOB '*（[２-９]／*'
              AND f.file_path NOT GLOB '*(1[0-9]/*'
              AND f.file_path NOT GLOB '*（1[0-9]／*'
              AND f.file_path NOT GLOB '*その[2-9]*'
       )
     ORDER BY
       CASE WHEN EXISTS (
           SELECT 1 FROM page_jobs j3
            WHERE j3.file_id = j.file_id AND j3.page_no = 2 AND j3.status = 'done'
       ) THEN 0 ELSE 1 END ASC,
       j.file_id ASC,
       j.page_no ASC
     LIMIT 1
"""


def claim_next_pending_job(
    conn: sqlite3.Connection,
    prefer_son2_first: bool = False,
) -> Optional[sqlite3.Row]:
    """Atomically claim the next pending page job via BEGIN IMMEDIATE and mark it 'processing'."""
    now = _utc_now()
    query_sql = _CLAIM_SON2_FIRST_SQL if prefer_son2_first else _CLAIM_STANDARD_SQL
    for attempt in range(10):
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(query_sql).fetchone()
                if row is None:
                    conn.rollback()
                    return None
                cur = conn.execute(
                    """
                    UPDATE page_jobs
                       SET status = 'processing',
                           updated_at = ?
                     WHERE job_id = ? AND status = 'pending'
                    """,
                    (now, row["job_id"]),
                )
                if cur.rowcount != 1:
                    conn.rollback()
                    return None
                conn.commit()
                return row
            except Exception:
                conn.rollback()
                raise
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() and attempt < 9:
                time.sleep(0.02 * (attempt + 1))
                continue
            raise
    return None


def mark_file_zero_activity_and_skip_pages(conn: sqlite3.Connection, file_id: int) -> int:
    """Mark pdf_files.is_zero_activity=1 and skip all remaining pending pages (p1, p3+) of file_id."""
    now = _utc_now()
    with conn:
        conn.execute(
            "UPDATE pdf_files SET is_zero_activity = 1 WHERE file_id = ?",
            (file_id,),
        )
        cur = conn.execute(
            """
            UPDATE page_jobs
               SET status = 'done',
                   is_skipped = 1,
                   needs_review = 0,
                   error_message = NULL,
                   updated_at = ?
             WHERE file_id = ?
               AND status = 'pending'
            """,
            (now, file_id),
        )
        return int(cur.rowcount or 0)


def has_active_jobs(conn: sqlite3.Connection) -> bool:
    """Return True if any page_jobs are still pending or currently processing."""
    row = conn.execute(
        "SELECT 1 FROM page_jobs WHERE status IN ('pending', 'processing') LIMIT 1"
    ).fetchone()
    return row is not None


def _coerce_int_or_none(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    return None


def commit_page_result(
    conn: sqlite3.Connection,
    job_id: int,
    file_id: int,
    page_no: int,
    rows: Iterable[Dict[str, Any]],
    needs_review: int,
    detected_form_no: Optional[int] = None,
    is_attachment: int = 0,
    structured_json: Optional[str] = None,
    is_skipped: int = 0,
) -> int:
    """Atomically replace extracted_rows for job_id and mark page_job as done."""
    now = _utc_now()
    er_cols = {r[1] for r in conn.execute("PRAGMA table_info(extracted_rows)").fetchall()}
    has_page_cat = "page_category" in er_cols
    pj_cols = {r[1] for r in conn.execute("PRAGMA table_info(page_jobs)").fetchall()}
    has_struct = "structured_json" in pj_cols
    has_skipped = "is_skipped" in pj_cols
    pf_cols = {r[1] for r in conn.execute("PRAGMA table_info(pdf_files)").fetchall()}
    has_enriched = "is_enriched" in pf_cols
    row_tuples: List[Tuple[Any, ...]] = []
    for r in rows:
        amt = _coerce_int_or_none(r.get("amount"))
        conf_raw = r.get("confidence")
        conf = float(conf_raw) if conf_raw is not None else None
        base_vals = (
            job_id,
            file_id,
            page_no,
            r.get("section_type"),
            r.get("item_name"),
            amt,
            r.get("date_str"),
            r.get("payer_or_payee"),
            r.get("address"),
            r.get("occupation"),
            r.get("remarks"),
            r.get("raw_text"),
            conf,
        )
        row_tuples.append(base_vals + (r.get("page_category"),) if has_page_cat else base_vals)

    with conn:
        conn.execute("DELETE FROM extracted_rows WHERE job_id = ?", (job_id,))
        if row_tuples:
            if has_page_cat:
                conn.executemany(
                    """
                    INSERT INTO extracted_rows (
                        job_id, file_id, page_no,
                        section_type, item_name, amount, date_str,
                        payer_or_payee, address, occupation, remarks,
                        raw_text, confidence, page_category
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row_tuples,
                )
            else:
                conn.executemany(
                    """
                    INSERT INTO extracted_rows (
                        job_id, file_id, page_no,
                        section_type, item_name, amount, date_str,
                        payer_or_payee, address, occupation, remarks,
                        raw_text, confidence
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row_tuples,
                )
        set_clauses = [
            "status = 'done'",
            "needs_review = ?",
            "detected_form_no = COALESCE(?, detected_form_no)",
            "is_attachment = ?",
            "error_message = NULL",
            "updated_at = ?",
        ]
        params: List[Any] = [1 if needs_review else 0, detected_form_no, 1 if is_attachment else 0, now]
        if has_struct:
            set_clauses.append("structured_json = COALESCE(?, structured_json)")
            params.append(structured_json)
        if has_skipped:
            set_clauses.append("is_skipped = ?")
            params.append(1 if is_skipped else 0)
        params.append(job_id)
        conn.execute(f"UPDATE page_jobs SET {', '.join(set_clauses)} WHERE job_id = ?", params)
        if has_enriched and not is_skipped and (
            detected_form_no is None or int(detected_form_no) in COUNTERPARTY_FORM_NOS
        ):
            conn.execute("UPDATE pdf_files SET is_enriched = 0 WHERE file_id = ?", (file_id,))
    return len(row_tuples)


def mark_job_error(conn: sqlite3.Connection, job_id: int, error_message: str) -> None:
    """Atomically mark a page job as failed with error_message and needs_review = 1."""
    now = _utc_now()
    msg = (error_message or "Unknown error")[:1000]
    with conn:
        conn.execute(
            """
            UPDATE page_jobs
               SET status = 'error',
                   retry_count = retry_count + 1,
                   needs_review = 1,
                   error_message = ?,
                   updated_at = ?
             WHERE job_id = ?
            """,
            (msg, now, job_id),
        )


def get_progress_summary(conn: sqlite3.Connection) -> Dict[str, int]:
    """Return aggregate job status and extracted row counts."""
    pj_cols = {r[1] for r in conn.execute("PRAGMA table_info(page_jobs)").fetchall()}
    pf_cols = {r[1] for r in conn.execute("PRAGMA table_info(pdf_files)").fetchall()}
    skip_expr = "COALESCE(SUM(CASE WHEN is_skipped = 1 THEN 1 ELSE 0 END), 0)" if "is_skipped" in pj_cols else "0"
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'processing' THEN 1 ELSE 0 END), 0) AS processing,
            COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
            COALESCE(SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END), 0) AS error,
            COALESCE(SUM(CASE WHEN needs_review = 1 THEN 1 ELSE 0 END), 0) AS needs_review,
            {skip_expr} AS skipped
          FROM page_jobs
        """
    ).fetchone()
    rows_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM extracted_rows").fetchone()["cnt"]
    files_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM pdf_files").fetchone()["cnt"]
    zero_files_cnt = (
        conn.execute("SELECT COUNT(*) AS cnt FROM pdf_files WHERE is_zero_activity = 1").fetchone()["cnt"]
        if "is_zero_activity" in pf_cols
        else 0
    )
    return {
        "files": int(files_cnt),
        "zero_activity_files": int(zero_files_cnt),
        "total": int(row["total"]),
        "pending": int(row["pending"]),
        "processing": int(row["processing"]),
        "done": int(row["done"]),
        "error": int(row["error"]),
        "needs_review": int(row["needs_review"]),
        "skipped": int(row["skipped"]),
        "extracted_rows": int(rows_cnt),
    }


def consolidate_cross_page_groups(conn: sqlite3.Connection, file_id: int) -> int:
    """Merge and unify consecutive same-entity subtotal blocks split across adjacent PDF pages."""
    from .forms import _same_entity_hint, consolidate_subtotal_group

    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT row_id, page_no, section_type, date_str,
                   payer_or_payee, address, occupation, confidence
              FROM extracted_rows
             WHERE file_id = ?
             ORDER BY page_no ASC, row_id ASC
            """,
            (file_id,),
        ).fetchall()
    ]
    if len(rows) < 2:
        return 0

    def _is_detail_row(r: Dict[str, Any]) -> bool:
        sec = str(r.get("section_type") or "")
        if sec in ("その1(表紙)", "その2(収支の総括表)", "その13(支出の総括表)"):
            return False
        if not r.get("date_str"):
            return False
        payer = str(r.get("payer_or_payee") or "")
        if any(kw in payer for kw in ("その他の寄附", "の他の寄附")):
            return False
        if payer and re.fullmatch(r"[\d\.\*\-,、・\s]+", payer) and not r.get("address"):
            return False
        return bool(payer or r.get("address"))

    pages: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        pages.setdefault(int(r["page_no"]), []).append(r)

    def _tail_block(detail_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not detail_list:
            return []
        idx = len(detail_list) - 1
        anchor = detail_list[idx]
        while idx - 1 >= 0 and _same_entity_hint(anchor, detail_list[idx - 1]):
            idx -= 1
        return detail_list[idx:]

    def _head_block(detail_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not detail_list:
            return []
        anchor = detail_list[0]
        idx = 0
        while idx + 1 < len(detail_list) and _same_entity_hint(anchor, detail_list[idx + 1]):
            idx += 1
        return detail_list[: idx + 1]

    sorted_pages = sorted(pages.keys())
    pending_updates: Dict[int, Tuple[Optional[str], Optional[str], Optional[str]]] = {}

    # Build chains of cross-page matching blocks (supports 2+ consecutive pages)
    i = 0
    while i < len(sorted_pages):
        pno = sorted_pages[i]
        cur_details = [r for r in pages[pno] if _is_detail_row(r)]
        tail = _tail_block(cur_details)
        if not tail:
            i += 1
            continue

        combined = list(tail)
        j = i + 1
        while j < len(sorted_pages):
            next_pno = sorted_pages[j]
            if next_pno != sorted_pages[j - 1] + 1:
                break
            next_details = [r for r in pages[next_pno] if _is_detail_row(r)]
            if not next_details:
                break
            if combined[-1].get("section_type") != next_details[0].get("section_type"):
                break
            head = _head_block(next_details)
            if not head:
                break
            if any(_same_entity_hint(a, b) for a in combined[-min(3, len(combined)):] for b in head[:min(3, len(head))]):
                combined.extend(head)
                # Continue chaining only if the entire page belongs to this same entity block
                if len(head) == len(next_details):
                    j += 1
                    continue
            break

        if len(combined) > len(tail):
            before = {
                int(r["row_id"]): (r.get("payer_or_payee"), r.get("address"), r.get("occupation"))
                for r in combined
            }
            consolidate_subtotal_group(combined)
            for r in combined:
                rid = int(r["row_id"])
                after = (r.get("payer_or_payee"), r.get("address"), r.get("occupation"))
                if after != before[rid]:
                    pending_updates[rid] = after
        i = j if j > i + 1 else i + 1

    if not pending_updates:
        return 0

    with conn:
        conn.executemany(
            """
            UPDATE extracted_rows
               SET payer_or_payee = ?,
                   address = ?,
                   occupation = ?
             WHERE row_id = ?
            """,
            [(vals[0], vals[1], vals[2], rid) for rid, vals in pending_updates.items()],
        )
    return len(pending_updates)


def mark_file_enriched(conn: sqlite3.Connection, file_id: int) -> None:
    """Mark a completed PDF file as enriched (postprocessed with ABR/NTA) so resumes skip it."""
    with conn:
        conn.execute("UPDATE pdf_files SET is_enriched = 1 WHERE file_id = ?", (file_id,))


def get_unenriched_completed_file_ids(conn: sqlite3.Connection) -> List[int]:
    """Return file_ids where all page_jobs are 'done', not zero-activity, and is_enriched = 0."""
    pf_cols = {r[1] for r in conn.execute("PRAGMA table_info(pdf_files)").fetchall()}
    if "is_enriched" not in pf_cols:
        return []
    zero_cond = "COALESCE(pf.is_zero_activity, 0) = 0 AND " if "is_zero_activity" in pf_cols else ""
    rows = conn.execute(
        f"""
        SELECT pf.file_id
          FROM pdf_files pf
         WHERE {zero_cond} COALESCE(pf.is_enriched, 0) = 0
           AND EXISTS (SELECT 1 FROM page_jobs j2 WHERE j2.file_id = pf.file_id)
           AND NOT EXISTS (
               SELECT 1 FROM page_jobs j WHERE j.file_id = pf.file_id AND j.status != 'done'
           )
         ORDER BY pf.file_id ASC
        """
    ).fetchall()
    return [int(r[0]) for r in rows]
