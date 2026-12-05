# -*- coding: utf-8 -*-
"""Non-destructive SQLite dry-run CLI for FundMesh OCR cleansing & anomaly detection."""

import argparse
from collections import Counter
import os
import sqlite3
from typing import Dict, List

from .validator import validate_records


def run_dry_run(db_path: str) -> Dict[str, int]:
    """Read extracted_rows non-destructively, apply FundMesh cleansing, and count anomaly flags."""
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"SQLite DB not found: {db_path}")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT er.row_id, er.file_id, pf.file_path, er.page_no, er.section_type,
                       er.payer_or_payee, er.address, er.occupation
                  FROM extracted_rows er
                  JOIN pdf_files pf ON er.file_id = pf.file_id
                 ORDER BY er.file_id ASC, er.page_no ASC, er.row_id ASC
                """
            ).fetchall()
        ]
    finally:
        conn.close()

    cleansed = validate_records(rows)
    flag_counts: Counter = Counter()
    flagged_rows = 0
    for item in cleansed:
        if item.confidence_flags:
            flagged_rows += 1
        for flag in item.confidence_flags:
            flag_counts[flag] += 1

    print(f"DB: {db_path}")
    print(f"Total records scanned: {len(cleansed)} | Flagged records: {flagged_rows}")
    print("Flag summary:")
    for flag, cnt in sorted(flag_counts.items()):
        print(f"  {flag}: {cnt}")
    return {"total_records": len(cleansed), "flagged_records": flagged_rows, **dict(flag_counts)}


def main() -> None:
    parser = argparse.ArgumentParser(description="FundMesh OCR cleansing non-destructive dry-run")
    parser.add_argument(
        "--db-path",
        default=r"D:\dev\Giin\data\private\bench_ndlocr_v2.db",
        help="Path to SQLite DB containing extracted_rows",
    )
    args = parser.parse_args()
    run_dry_run(args.db_path)


if __name__ == "__main__":
    main()
