# -*- coding: utf-8 -*-
"""Export political-org-to-political-org flow reconciliation (CR-IR-01..03).

Reads `core_inter_org_reconciliation` (or rebuilds it when requested) from `base.db`,
prints summary counts + TOP 15 discrepancies, and writes an AGENTS.md §5 compliant
2-row header UTF-8 BOM CSV with literal 'NULL' for SQL NULL values.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.core_etl import build_inter_org_reconciliation  # noqa: E402
from pipeline.core_schema import init_core_schema  # noqa: E402
from pipeline.io_utils import write_two_row_csv  # noqa: E402
from pipeline.paths import get_default_base_db, get_phase1_refresh_dir  # noqa: E402

DEFAULT_BASE_DB = str(get_default_base_db())
DEFAULT_OUT_CSV = str(get_phase1_refresh_dir() / "inter_org_reconciliation_R7.csv")

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

CSV_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("fiscal_year", "対象会計年度"),
    ("sender_unique_entity_id", "送金側統一エンティティID"),
    ("receiver_unique_entity_id", "受取側統一エンティティID"),
    ("sender_name", "送金側団体名"),
    ("receiver_name", "受取側団体名"),
    ("sender_report_uid", "送金側報告書UID"),
    ("receiver_report_uid", "受取側報告書UID"),
    ("sender_pdf_url", "送金側原本PDF_URL"),
    ("receiver_pdf_url", "受取側原本PDF_URL"),
    ("sender_parse_status", "送金側解析状態"),
    ("receiver_parse_status", "受取側解析状態"),
    ("sender_tx_count", "送金側支出件数"),
    ("sender_amount", "送金側支出合計"),
    ("receiver_tx_count", "受取側収入件数"),
    ("receiver_amount", "受取側収入合計"),
    ("diff_amount", "差額_送金マイナス受取"),
    ("match_status", "突合ステータス"),
    ("triage_category", "不整合トリアージ区分"),
    ("created_at", "作成日時"),
)


def summarize_and_export_inter_org_reconciliation(
    conn: sqlite3.Connection,
    out_csv_path: str,
    fiscal_year: str = "R7",
    rebuild: bool = False,
) -> Dict[str, Any]:
    """Summarize `core_inter_org_reconciliation` and export 2-row BOM CSV."""
    conn.row_factory = sqlite3.Row
    if rebuild:
        init_core_schema(conn)
        with conn:
            build_inter_org_reconciliation(conn, fiscal_year=fiscal_year)

    cols_sql = ", ".join(phys for phys, _log in CSV_COLUMNS)
    rows = conn.execute(
        f"""
        SELECT {cols_sql}
          FROM core_inter_org_reconciliation
         WHERE fiscal_year = ?
         ORDER BY ABS(diff_amount) DESC,
                  MAX(sender_amount, receiver_amount) DESC,
                  sender_unique_entity_id ASC,
                  receiver_unique_entity_id ASC
        """,
        (fiscal_year,),
    ).fetchall()

    by_match: Dict[str, int] = {}
    by_triage: Dict[str, int] = {}
    top15: List[Dict[str, Any]] = []
    for idx, r in enumerate(rows):
        ms = str(r["match_status"])
        tc = str(r["triage_category"])
        by_match[ms] = by_match.get(ms, 0) + 1
        by_triage[tc] = by_triage.get(tc, 0) + 1
        if idx < 15 and int(r["diff_amount"]) != 0:
            top15.append(dict(r))

    written = write_two_row_csv(out_csv_path, CSV_COLUMNS, rows)
    return {
        "fiscal_year": fiscal_year,
        "total_pairs": len(rows),
        "by_match_status": by_match,
        "by_triage_category": by_triage,
        "top15_discrepancies": top15,
        "csv_path": out_csv_path,
        "csv_rows": written,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize & export political-org inter-flow reconciliation CSV.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--out", default=DEFAULT_OUT_CSV, help="Output 2-row header CSV path")
    parser.add_argument("--fiscal-year", default="R7", help="Fiscal year code (default R7)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild core_inter_org_reconciliation before export")
    args = parser.parse_args(argv)

    if args.rebuild:
        conn = sqlite3.connect(args.db, timeout=60.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=60000")
    else:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True, timeout=30.0)

    try:
        res = summarize_and_export_inter_org_reconciliation(
            conn,
            out_csv_path=args.out,
            fiscal_year=args.fiscal_year,
            rebuild=args.rebuild,
        )
    finally:
        conn.close()

    print(
        f"[INTER_ORG] fy={res['fiscal_year']} total_pairs={res['total_pairs']:,} "
        f"match={res['by_match_status']} triage={res['by_triage_category']}"
    )
    print(f"[INTER_ORG] CSV written: {res['csv_path']} ({res['csv_rows']:,} rows)")
    for i, r in enumerate(res["top15_discrepancies"], 1):
        print(
            f"  TOP{i:02d} [{r['triage_category']}] diff={int(r['diff_amount']):,} "
            f"({int(r['sender_amount']):,} -> {int(r['receiver_amount']):,}) "
            f"{r['sender_name']} -> {r['receiver_name']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
