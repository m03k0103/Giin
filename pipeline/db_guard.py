# -*- coding: utf-8 -*-
"""
pipeline/db_guard.py - Fail-Fast startup integrity and sanity guards for SQLite DBs.

Detects:
- Missing or unexpectedly tiny SQLite DB files (accidental empty overwrite)
- Stale `-wal` files significantly older than the main `.db` file (cloud-sync mismatch)
- Corrupted SQLite pages (`PRAGMA quick_check`)
- Unexpectedly low row counts in critical tables (`base_reports`, `base_diet_members`, etc.)
- Active DB paths located inside `<REPO_ROOT>/data/private` (cloud-sync hazard warning)
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any, Dict, Optional

from .paths import REPO_ROOT


class DbHealthError(RuntimeError):
    """Raised when a SQLite database fails integrity, WAL freshness, or sanity checks."""


def warn_if_inside_cloud_sync_dir(
    path: str | Path,
    *,
    repo_root: Optional[Path] = None,
) -> Optional[str]:
    """Return a warning message if `path` resides under `<repo_root>/data/private`."""
    resolved = Path(path).resolve()
    cloud_private = ((repo_root or REPO_ROOT).resolve() / "data" / "private").resolve()
    try:
        resolved.relative_to(cloud_private)
    except ValueError:
        return None
    return (
        f"[WARN] Active DB path is inside cloud-synced directory ({cloud_private}): {resolved}. "
        "Set GIIN_PRIVATE_DATA_DIR or .local_paths.json to an external path (e.g. D:\\local_data\\Giin\\private) "
        "to avoid SQLite WAL corruption."
    )


def check_stale_wal(db_path: Path, *, max_wal_lag_sec: float = 3600.0) -> None:
    """Fail-Fast if a non-empty `-wal` file is significantly older than the main `.db` file."""
    wal_path = Path(f"{db_path}-wal")
    if not wal_path.is_file():
        return
    try:
        wal_stat = wal_path.stat()
        db_stat = db_path.stat()
    except OSError as exc:
        raise DbHealthError(f"[FAIL-FAST] Failed to stat DB/WAL for {db_path}: {exc}") from exc

    if wal_stat.st_size <= 0:
        return

    lag_sec = db_stat.st_mtime - wal_stat.st_mtime
    if lag_sec > max_wal_lag_sec:
        raise DbHealthError(
            f"[FAIL-FAST] Stale non-empty WAL detected for {db_path}: "
            f"wal_size={wal_stat.st_size:,} bytes is {lag_sec:.0f}s older than {db_path.name} "
            f"(possible cloud-sync mismatch). Quarantine or remove stale -wal/-shm before opening."
        )


def verify_sqlite_db_health(
    db_path: str | Path,
    *,
    min_bytes: int = 0,
    min_rows_by_table: Optional[Dict[str, int]] = None,
    run_quick_check: bool = True,
    check_wal_staleness: bool = True,
    max_wal_lag_sec: float = 3600.0,
) -> Dict[str, Any]:
    """Verify SQLite file existence, size, WAL freshness, quick_check, and row-count minimums."""
    p = Path(db_path)
    if not p.is_file():
        raise FileNotFoundError(f"[FAIL-FAST] Required SQLite DB not found: {p}")

    size_bytes = p.stat().st_size
    if size_bytes < int(min_bytes):
        raise DbHealthError(
            f"[FAIL-FAST] SQLite DB {p} is unexpectedly small: {size_bytes:,} bytes "
            f"(expected >= {int(min_bytes):,} bytes)"
        )

    if check_wal_staleness:
        check_stale_wal(p, max_wal_lag_sec=max_wal_lag_sec)

    quick_check_status = "skipped"
    table_counts: Dict[str, int] = {}

    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(str(p), timeout=30.0)
        if run_quick_check:
            try:
                qc_rows = conn.execute("PRAGMA quick_check").fetchall()
            except sqlite3.DatabaseError as exc:
                raise DbHealthError(f"[FAIL-FAST] PRAGMA quick_check failed on {p}: {exc}") from exc
            if qc_rows != [("ok",)]:
                raise DbHealthError(
                    f"[FAIL-FAST] PRAGMA quick_check reported anomalies on {p}: {qc_rows[:5]}"
                )
            quick_check_status = "ok"

        for table, min_rows in (min_rows_by_table or {}).items():
            safe_table = str(table).replace('"', '""')
            try:
                row = conn.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()
            except sqlite3.Error as exc:
                raise DbHealthError(
                    f"[FAIL-FAST] Required table '{table}' missing or unreadable in {p}: {exc}"
                ) from exc
            cnt = int(row[0]) if row else 0
            table_counts[str(table)] = cnt
            if cnt < int(min_rows):
                raise DbHealthError(
                    f"[FAIL-FAST] Table '{table}' in {p} has too few rows: {cnt:,} "
                    f"(expected >= {int(min_rows):,})"
                )
    finally:
        if conn is not None:
            conn.close()

    return {
        "path": str(p),
        "size_bytes": size_bytes,
        "quick_check": quick_check_status,
        "table_counts": table_counts,
    }
