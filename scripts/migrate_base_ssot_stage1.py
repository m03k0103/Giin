# -*- coding: utf-8 -*-
"""Stage 1 migration: normalize base_reports.fiscal_year/report_group_key to R-code and allow 'party' in entities."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline import keys
from pipeline.base_db import _parse_pdf_metadata
from pipeline.entity_id.registry import ensure_entities_allow_party

DEFAULT_BASE_DB = _REPO_ROOT / "data" / "private" / "phase1_r7_refresh" / "base.db"
BACKUP_DIR = _REPO_ROOT / "data" / "private" / "backup_pre_ssot"


def _create_backup(src_db: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    dst_path = backup_dir / f"base_stage1_{ts}.db"
    src_conn = sqlite3.connect(str(src_db), timeout=60.0)
    dst_conn = sqlite3.connect(str(dst_path), timeout=60.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dst_path


def migrate_base_stage1(db_path: Path, dry_run: bool = False) -> dict:
    """Execute Stage 1 migration in a single transaction after backing up db_path."""
    if not db_path.exists():
        raise FileNotFoundError(f"base.db not found: {db_path}")

    conn_chk = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
    try:
        pre_reports = int(conn_chk.execute("SELECT COUNT(*) FROM base_reports").fetchone()[0])
        reiwa_rows = conn_chk.execute(
            "SELECT report_uid, fiscal_year, report_group_key FROM base_reports WHERE fiscal_year LIKE '令和%'"
        ).fetchall()
        pre_entities_total = int(conn_chk.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
        pre_entities_by_type = dict(
            conn_chk.execute("SELECT entity_type, COUNT(*) FROM entities GROUP BY entity_type ORDER BY entity_type").fetchall()
        )
        ddl_row = conn_chk.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='entities'").fetchone()
        needs_recreate = "'party'" not in str((ddl_row[0] if ddl_row else "") or "")
    finally:
        conn_chk.close()

    if dry_run:
        return {
            "dry_run": True,
            "total_reports": pre_reports,
            "reports_to_update": len(reiwa_rows),
            "entities_total": pre_entities_total,
            "entities_needs_recreate": needs_recreate,
            "backup_path": None,
        }

    backup_path = _create_backup(db_path, BACKUP_DIR)

    updates = []
    for ruid, fy, gk in reiwa_rows:
        fy_str = str(fy)
        gk_str = str(gk)
        code = keys.fiscal_year_code(fy_str)
        if gk_str.startswith(fy_str):
            new_gk = f"{code}{gk_str[len(fy_str):]}"
        else:
            parts = gk_str.split("|", 1)
            new_gk = f"{code}|{parts[1]}" if len(parts) == 2 else gk_str
        updates.append((code, new_gk, int(ruid)))

    conn = sqlite3.connect(str(db_path), timeout=60.0)
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            if updates:
                conn.executemany(
                    "UPDATE base_reports SET fiscal_year = ?, report_group_key = ? WHERE report_uid = ?",
                    updates,
                )
            recreated = ensure_entities_allow_party(conn)

            # Post-verification before COMMIT
            post_reports = int(conn.execute("SELECT COUNT(*) FROM base_reports").fetchone()[0])
            if post_reports != pre_reports:
                raise AssertionError(f"base_reports count changed: {pre_reports} -> {post_reports}")

            distinct_gk = int(conn.execute("SELECT COUNT(DISTINCT report_group_key) FROM base_reports").fetchone()[0])
            if distinct_gk != post_reports:
                raise AssertionError(f"report_group_key uniqueness violated: {distinct_gk} != {post_reports}")

            leftover_reiwa = int(
                conn.execute("SELECT COUNT(*) FROM base_reports WHERE fiscal_year LIKE '令和%'").fetchone()[0]
            )
            if leftover_reiwa != 0:
                raise AssertionError(f"Remaining 令和% fiscal_year rows: {leftover_reiwa}")

            post_entities_total = int(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
            if post_entities_total != pre_entities_total:
                raise AssertionError(f"entities count changed: {pre_entities_total} -> {post_entities_total}")

            post_entities_by_type = dict(
                conn.execute("SELECT entity_type, COUNT(*) FROM entities GROUP BY entity_type ORDER BY entity_type").fetchall()
            )
            if post_entities_by_type != pre_entities_by_type:
                raise AssertionError(f"entities by type changed: {pre_entities_by_type} -> {post_entities_by_type}")

            for sample_pdf in ("2025_東京都_恵政会.pdf", "2025_総務省_林芳正を支える会.pdf"):
                expected_gk = _parse_pdf_metadata(sample_pdf)["report_group_key"]
                hit = conn.execute(
                    "SELECT report_uid FROM base_reports WHERE report_group_key = ?",
                    (expected_gk,),
                ).fetchone()
                if hit is None:
                    raise AssertionError(f"Missing expected report_group_key for {sample_pdf}: {expected_gk}")

            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    return {
        "dry_run": False,
        "total_reports": pre_reports,
        "reports_updated": len(updates),
        "entities_total": pre_entities_total,
        "entities_recreated": recreated,
        "backup_path": str(backup_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 1 SSoT migration on base.db")
    parser.add_argument("--db", default=str(DEFAULT_BASE_DB), help="Path to base.db")
    parser.add_argument("--dry-run", action="store_true", help="Inspect without modifying DB or creating backup")
    args = parser.parse_args()
    res = migrate_base_stage1(Path(args.db), dry_run=args.dry_run)
    print(f"[STAGE1_MIGRATE] {res}", flush=True)


if __name__ == "__main__":
    main()
