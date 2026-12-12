# -*- coding: utf-8 -*-
"""Backfill missing source_pdf_url values in base.db pdf_files from Reports/*_download_list.csv."""

import argparse
from pathlib import Path
import sqlite3
import sys

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.base_db import lookup_download_list_url


DEFAULT_BASE_DB = _REPO_ROOT / "data" / "private" / "phase1_r7_refresh" / "base.db"


def backfill_pdf_source_urls(db_path: Path) -> dict:
    """Resolve and update missing/non-HTTP source_pdf_url entries in base.db pdf_files."""
    if not db_path.exists():
        raise FileNotFoundError(f"base.db not found: {db_path}")

    conn = sqlite3.connect(str(db_path), timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT file_id, file_path, source_pdf_url
            FROM pdf_files
            WHERE source_pdf_url IS NULL
               OR TRIM(source_pdf_url) = ''
               OR source_pdf_url NOT LIKE 'http%'
            ORDER BY file_id ASC
            """
        ).fetchall()

        updates = []
        not_found = []
        for r in rows:
            fpath = str(r["file_path"] or "")
            url = lookup_download_list_url(fpath)
            if url:
                updates.append((url, int(r["file_id"])))
            else:
                not_found.append((int(r["file_id"]), fpath))

        with conn:
            if updates:
                conn.executemany(
                    "UPDATE pdf_files SET source_pdf_url = ? WHERE file_id = ?",
                    updates,
                )

        if not_found:
            for fid, fpath in not_found[:20]:
                print(f"[NOT_FOUND] file_id={fid} file_path={fpath}", flush=True)

        return {
            "checked": len(rows),
            "updated": len(updates),
            "not_found": len(not_found),
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill source_pdf_url in base.db")
    parser.add_argument(
        "--db",
        default=str(DEFAULT_BASE_DB),
        help="Path to base.db (default: data/private/phase1_r7_refresh/base.db)",
    )
    args = parser.parse_args()
    res = backfill_pdf_source_urls(Path(args.db))
    print(
        f"[BACKFILL] checked={res['checked']:,} updated={res['updated']:,} not_found={res['not_found']:,}",
        flush=True,
    )


if __name__ == "__main__":
    main()
