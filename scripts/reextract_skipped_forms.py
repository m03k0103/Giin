# -*- coding: utf-8 -*-
"""Selective diff re-OCR CLI for previously skipped forms (e.g., forms 3, 4, 6, 12).

Resets `page_jobs` matching `is_skipped = 1 AND detected_form_no IN (...)` back
to `pending` and optionally runs `run_batch` + `base.db` sync in `fundmesh` mode.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from typing import List, Optional, Sequence

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from pipeline.base_db import sync_batch_db_to_base_db
from pipeline.cleansing import AbrGeocoderResolver
from pipeline.db import (
    COUNTERPARTY_FORM_NOS,
    consolidate_cross_page_groups,
    connect_db,
    get_unenriched_completed_file_ids,
    mark_file_enriched,
)
from pipeline.entity_id import DEFAULT_NTA_INDEX_DB_PATH, LocalNtaCorporateResolver
from pipeline.postprocess import enrich_file_rows
from run_batch import run_batch


DEFAULT_TARGET_FORMS = (3, 4, 6, 12)


def _parse_forms(spec: str) -> List[int]:
    out: List[int] = []
    for tok in (spec or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        out.append(int(tok))
    if not out:
        raise ValueError("At least one target form number must be specified.")
    return sorted(set(out))


def reset_skipped_form_jobs(
    batch_db_path: str,
    target_forms: Sequence[int] = DEFAULT_TARGET_FORMS,
    file_pattern: Optional[str] = None,
    dry_run: bool = False,
) -> dict:
    """Count and optionally reset skipped page_jobs for `target_forms` back to pending."""
    forms_list = [int(x) for x in target_forms]
    placeholders = ",".join("?" for _ in forms_list)
    params: List[object] = list(forms_list)
    where_sql = f"pj.is_skipped = 1 AND pj.detected_form_no IN ({placeholders})"
    if file_pattern:
        where_sql += " AND pf.file_path LIKE ?"
        params.append(f"%{file_pattern}%")

    conn = sqlite3.connect(batch_db_path, timeout=30.0)
    try:
        rows = conn.execute(
            f"""
            SELECT pj.detected_form_no, COUNT(*)
            FROM page_jobs pj
            JOIN pdf_files pf ON pf.file_id = pj.file_id
            WHERE {where_sql}
            GROUP BY pj.detected_form_no
            ORDER BY pj.detected_form_no
            """,
            params,
        ).fetchall()
        counts_by_form = {int(r[0]): int(r[1]) for r in rows}
        total = sum(counts_by_form.values())

        file_rows = conn.execute(
            f"""
            SELECT DISTINCT pf.file_path
            FROM page_jobs pj
            JOIN pdf_files pf ON pf.file_id = pj.file_id
            WHERE pj.detected_form_no IN ({placeholders})
              AND (pj.is_skipped = 1 OR pj.status IN ('pending', 'processing'))
            """
            + (" AND pf.file_path LIKE ?" if file_pattern else "")
            + " ORDER BY pf.file_path",
            params,
        ).fetchall()
        affected_pdf_paths = [str(r[0]) for r in file_rows if r[0]]
        pending_count_row = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM page_jobs pj
            JOIN pdf_files pf ON pf.file_id = pj.file_id
            WHERE pj.detected_form_no IN ({placeholders})
              AND pj.status IN ('pending', 'processing')
            """
            + (" AND pf.file_path LIKE ?" if file_pattern else ""),
            params,
        ).fetchone()
        existing_pending = int(pending_count_row[0] or 0) if pending_count_row else 0

        reset_count = 0
        if not dry_run and total > 0:
            cur = conn.execute(
                f"""
                UPDATE page_jobs
                SET status = 'pending',
                    is_skipped = 0,
                    error_message = NULL,
                    needs_review = 0
                WHERE job_id IN (
                    SELECT pj.job_id
                    FROM page_jobs pj
                    JOIN pdf_files pf ON pf.file_id = pj.file_id
                    WHERE {where_sql}
                )
                """,
                params,
            )
            reset_count = int(cur.rowcount or 0)
            conn.commit()
    finally:
        conn.close()

    return {
        "counts_by_form": counts_by_form,
        "total_matching": total,
        "reset_count": reset_count,
        "existing_pending": existing_pending,
        "affected_pdf_paths": affected_pdf_paths,
        "dry_run": dry_run,
    }


def run_differential_enrich_and_sync(
    batch_db_path: str,
    base_db_path: str,
    abr_mode: str = "rest",
    nta_index_db: str = DEFAULT_NTA_INDEX_DB_PATH,
    skip_zero_activity: bool = True,
    target_forms: Sequence[int] = DEFAULT_TARGET_FORMS,
) -> dict:
    """L1/L2 fast-path: mark non-counterparty-only files enriched, enrich unenriched counterparty rows, sync base.db."""
    t0 = time.perf_counter()
    addr_res = AbrGeocoderResolver(mode=abr_mode)
    if hasattr(addr_res, "preflight_check"):
        addr_res.preflight_check()
    corp_res = LocalNtaCorporateResolver(index_db_path=nta_index_db)
    if hasattr(corp_res, "preflight_check"):
        corp_res.preflight_check()

    conn = connect_db(batch_db_path, timeout=30.0)
    try:
        cp_list = ",".join(str(x) for x in sorted(COUNTERPARTY_FORM_NOS))
        with conn:
            bulk_cur = conn.execute(
                f"""
                UPDATE pdf_files
                   SET is_enriched = 1
                 WHERE COALESCE(is_enriched, 0) = 0
                   AND COALESCE(is_zero_activity, 0) = 0
                   AND file_id NOT IN (
                       SELECT DISTINCT er.file_id
                         FROM extracted_rows er
                         LEFT JOIN page_jobs pj ON pj.job_id = er.job_id
                        WHERE (pj.detected_form_no IS NULL OR pj.detected_form_no IN ({cp_list}))
                          AND COALESCE(er.entity_id, '') = ''
                          AND COALESCE(er.cleaned_payer_or_payee, '') = ''
                          AND COALESCE(er.cleaned_address, '') = ''
                   )
                """
            )
            fast_marked = int(bulk_cur.rowcount or 0)

        targets = [int(f) for f in get_unenriched_completed_file_ids(conn)]
        print(
            f"[L1-ENRICH] fast_marked_non_counterparty={fast_marked:,} target_files={len(targets):,}",
            flush=True,
        )
        enriched_rows_total = 0
        assigned_ids_total = 0
        for idx, fid in enumerate(targets, start=1):
            consolidate_cross_page_groups(conn, fid)
            estats = enrich_file_rows(
                conn,
                fid,
                address_resolver=addr_res,
                corp_resolver=corp_res,
                is_private=True,
                only_unenriched=True,
            )
            mark_file_enriched(conn, fid)
            enriched_rows_total += int(estats.get("enriched_rows", 0))
            assigned_ids_total += int(estats.get("assigned_entity_ids", 0))
            if len(targets) >= 50 and (idx % 50 == 0 or idx == len(targets)):
                el = max(0.01, time.perf_counter() - t0)
                print(
                    f"[L1-ENRICH] {idx:,}/{len(targets):,} ({idx * 100.0 / len(targets):.1f}%) "
                    f"rows={enriched_rows_total:,} ids={assigned_ids_total:,} elapsed={el:.1f}s",
                    flush=True,
                )
    finally:
        if hasattr(addr_res, "close"):
            addr_res.close()
        if hasattr(corp_res, "close"):
            corp_res.close()
        conn.close()

    t_sync = time.perf_counter()
    sync_addr = AbrGeocoderResolver(mode=abr_mode)
    if hasattr(sync_addr, "preflight_check"):
        sync_addr.preflight_check()
    try:
        bstats = sync_batch_db_to_base_db(
            batch_db_path=batch_db_path,
            base_db_path=base_db_path,
            ocr_engine=None,
            address_resolver=sync_addr,
            forms_mode="fundmesh",
            skip_zero_activity=skip_zero_activity,
            commit_batch_size=50,
            only_forms=target_forms,
            allow_pdf_fallback=False,
        )
    finally:
        if hasattr(sync_addr, "close"):
            sync_addr.close()

    print(
        f"[L2-SYNC] base_db={base_db_path} elapsed={time.perf_counter() - t_sync:.1f}s stats={bstats}",
        flush=True,
    )
    return {
        "fast_marked": fast_marked,
        "target_files": len(targets),
        "enriched_rows": enriched_rows_total,
        "assigned_ids": assigned_ids_total,
        "base_db_stats": bstats,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Diff re-OCR helper for previously skipped form pages.")
    parser.add_argument(
        "--batch-db",
        default=os.path.join(ROOT_DIR, "data", "private", "phase1_r7_refresh", "batch.db"),
        help="Path to batch.db",
    )
    parser.add_argument(
        "--base-db",
        default=os.path.join(ROOT_DIR, "data", "private", "phase1_r7_refresh", "base.db"),
        help="Path to base.db (used when syncing extracted pages)",
    )
    parser.add_argument("--forms", default="3,4,6,12", help="Comma-separated form numbers to re-extract")
    parser.add_argument("--file-pattern", default=None, help="Optional substring filter on pdf_files.file_path")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker count for run_batch")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "npu", "gpu"], help="OCR device")
    parser.add_argument("--dpi", type=int, default=300, help="Render DPI")
    parser.add_argument("--limit", type=int, default=None, help="Optional page limit for run_batch")
    parser.add_argument("--abr-mode", default="rest", choices=["rest", "sqlite", "off"], help="ABR geocoder mode")
    parser.add_argument("--dry-run", action="store_true", help="Only report matching skipped page counts")
    parser.add_argument("--reset-only", action="store_true", help="Reset matching page_jobs to pending without running OCR")
    parser.add_argument("--skip-postprocess", action="store_true", help="Pass skip_postprocess=True to run_batch")
    parser.add_argument(
        "--enrich-and-sync-only",
        action="store_true",
        help="Run L1 differential enrichment (counterparty unenriched rows only) and L2 base.db sync without OCR",
    )
    args = parser.parse_args(argv)

    if args.enrich_and_sync_only:
        run_differential_enrich_and_sync(
            batch_db_path=args.batch_db,
            base_db_path=args.base_db,
            abr_mode=args.abr_mode,
            target_forms=_parse_forms(args.forms),
        )
        return 0

    target_forms = _parse_forms(args.forms)
    summary = reset_skipped_form_jobs(
        batch_db_path=args.batch_db,
        target_forms=target_forms,
        file_pattern=args.file_pattern,
        dry_run=args.dry_run,
    )
    print(
        f"[DIFF-REOCR] forms={target_forms} matching_skipped={summary['total_matching']} "
        f"by_form={summary['counts_by_form']} reset={summary['reset_count']} "
        f"pending_target={summary['existing_pending']} dry_run={summary['dry_run']}",
        flush=True,
    )
    if args.dry_run or args.reset_only:
        return 0
    if summary["total_matching"] == 0 and summary["existing_pending"] == 0:
        print("[DIFF-REOCR] No skipped or pending pages to re-extract.", flush=True)
        return 0

    run_batch(
        pdf_list=summary["affected_pdf_paths"],
        db_path=args.batch_db,
        base_db_path=args.base_db,
        workers=args.workers,
        device=args.device,
        dpi=args.dpi,
        limit=args.limit,
        abr_mode=args.abr_mode,
        forms_mode="fundmesh",
        son2_zero_skip=False,
        skip_postprocess=args.skip_postprocess,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
