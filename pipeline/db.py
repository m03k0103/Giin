# -*- coding: utf-8 -*-
"""SQLite WAL-mode job & extraction persistence layer for resumable PDF batch processing."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pypdfium2 as pdfium


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _compute_sha256(file_path: str) -> str:
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect_db(db_path: str) -> sqlite3.Connection:
    """Open SQLite connection configured with WAL mode, NORMAL sync, and busy timeout."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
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
        job_cols = {r[1] for r in conn.execute("PRAGMA table_info(page_jobs)").fetchall()}
        for col_name, col_def in (
            ("detected_form_no", "INTEGER DEFAULT NULL"),
            ("is_attachment", "INTEGER NOT NULL DEFAULT 0"),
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


def register_pdf_files(conn: sqlite3.Connection, pdf_dir: str) -> Tuple[int, int]:
    """Scan pdf_dir for PDFs and register per-page jobs idempotently.

    Returns (new_or_updated_files, new_page_jobs_created).
    """
    root = Path(pdf_dir)
    if not root.exists():
        raise FileNotFoundError(f"PDF directory not found: {pdf_dir}")

    pdf_paths = sorted(p for p in root.rglob("*.pdf") if p.is_file())
    registered_files = 0
    created_jobs = 0
    now = _utc_now()

    for pdf_path in pdf_paths:
        abs_path = str(pdf_path.resolve())
        file_hash = _compute_sha256(abs_path)

        doc = pdfium.PdfDocument(abs_path)
        try:
            total_pages = len(doc)
        finally:
            doc.close()

        with conn:
            existing = conn.execute(
                "SELECT file_id, file_hash, total_pages FROM pdf_files WHERE file_path = ?",
                (abs_path,),
            ).fetchone()

            if existing is None:
                cur = conn.execute(
                    """
                    INSERT INTO pdf_files (file_path, file_hash, total_pages, registered_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (abs_path, file_hash, total_pages, now),
                )
                file_id = int(cur.lastrowid)
                registered_files += 1
            else:
                file_id = int(existing["file_id"])
                if existing["file_hash"] != file_hash or int(existing["total_pages"]) != total_pages:
                    conn.execute(
                        """
                        UPDATE pdf_files
                           SET file_hash = ?, total_pages = ?, registered_at = ?
                         WHERE file_id = ?
                        """,
                        (file_hash, total_pages, now, file_id),
                    )
                    conn.execute(
                        """
                        UPDATE page_jobs
                           SET status = 'pending', error_message = NULL, updated_at = ?
                         WHERE file_id = ?
                        """,
                        (now, file_id),
                    )
                    registered_files += 1

            for page_no in range(1, total_pages + 1):
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO page_jobs (file_id, page_no, status, updated_at)
                    VALUES (?, ?, 'pending', ?)
                    """,
                    (file_id, page_no, now),
                )
                created_jobs += cur.rowcount

    return registered_files, created_jobs


def claim_next_pending_job(conn: sqlite3.Connection) -> Optional[sqlite3.Row]:
    """Atomically claim the next pending page job and mark it 'processing'."""
    now = _utc_now()
    with conn:
        row = conn.execute(
            """
            SELECT j.job_id, j.file_id, j.page_no, j.retry_count,
                   f.file_path, f.total_pages
              FROM page_jobs j
              JOIN pdf_files f ON f.file_id = j.file_id
             WHERE j.status = 'pending'
             ORDER BY j.file_id ASC, j.page_no ASC
             LIMIT 1
            """
        ).fetchone()
        if row is None:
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
            return None
        return row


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
) -> int:
    """Atomically replace extracted_rows for job_id and mark page_job as done."""
    now = _utc_now()
    er_cols = {r[1] for r in conn.execute("PRAGMA table_info(extracted_rows)").fetchall()}
    has_page_cat = "page_category" in er_cols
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
        conn.execute(
            """
            UPDATE page_jobs
               SET status = 'done',
                   needs_review = ?,
                   detected_form_no = COALESCE(?, detected_form_no),
                   is_attachment = ?,
                   error_message = NULL,
                   updated_at = ?
             WHERE job_id = ?
            """,
            (1 if needs_review else 0, detected_form_no, 1 if is_attachment else 0, now, job_id),
        )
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
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'processing' THEN 1 ELSE 0 END), 0) AS processing,
            COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
            COALESCE(SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END), 0) AS error,
            COALESCE(SUM(CASE WHEN needs_review = 1 THEN 1 ELSE 0 END), 0) AS needs_review
          FROM page_jobs
        """
    ).fetchone()
    rows_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM extracted_rows").fetchone()["cnt"]
    files_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM pdf_files").fetchone()["cnt"]
    return {
        "files": int(files_cnt),
        "total": int(row["total"]),
        "pending": int(row["pending"]),
        "processing": int(row["processing"]),
        "done": int(row["done"]),
        "error": int(row["error"]),
        "needs_review": int(row["needs_review"]),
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
