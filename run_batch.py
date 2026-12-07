# -*- coding: utf-8 -*-
"""Resumable SQLite-managed batch extractor CLI for political funds PDFs."""

import argparse
import ctypes
import signal
import sys
import threading
import traceback
from typing import Any, Dict, Optional

from pipeline.base_db import export_base_db_to_csv, sync_batch_db_to_base_db
from pipeline.cleansing import (
    AbrGeocoderResolver,
    AddressResolverProtocol,
    RequiredResourceUnavailableError,
)
from pipeline.db import (
    claim_next_pending_job,
    commit_page_result,
    consolidate_cross_page_groups,
    connect_db,
    get_progress_summary,
    init_schema,
    mark_job_error,
    recover_zombie_jobs,
    register_pdf_files,
    requeue_error_jobs,
    requeue_review_jobs,
)
from pipeline.entity_id import (
    DEFAULT_NTA_INDEX_DB_PATH,
    CorporateNumberResolverProtocol,
    LocalNtaCorporateResolver,
)
from pipeline.extractor import (
    NdlOcrEngine,
    OcrEngineProtocol,
    PdfDocumentCache,
    RapidOcrEngine,
    extract_page_raw,
)
from pipeline.postprocess import enrich_file_rows
from pipeline.validator import validate_page_rows


ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_KEEP_AWAKE = ES_CONTINUOUS | ES_DISPLAY_REQUIRED  # 0x80000002 per spec


class WindowsSleepPreventer:
    """Prevent Windows automatic sleep during batch execution and restore in finally."""

    def __init__(self) -> None:
        self._active = False

    def __enter__(self) -> "WindowsSleepPreventer":
        if sys.platform == "win32":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(ES_KEEP_AWAKE)
                self._active = True
            except Exception:
                self._active = False
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._active and sys.platform == "win32":
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            except Exception:
                pass
            self._active = False


def run_batch(
    pdf_dir: str,
    db_path: str,
    retry_errors: bool = False,
    retry_review: bool = False,
    limit: Optional[int] = None,
    min_confidence: float = 0.65,
    dpi: int = 300,
    ocr_engine: Optional[OcrEngineProtocol] = None,
    ocr_engine_name: str = "ndlocr",
    device: str = "auto",
    ov_cache_dir: Optional[str] = None,
    enable_column_constraints: bool = True,
    skip_postprocess: bool = False,
    abr_mode: str = "rest",
    nta_index_db: Optional[str] = DEFAULT_NTA_INDEX_DB_PATH,
    address_resolver: Optional[AddressResolverProtocol] = None,
    corp_resolver: Optional[CorporateNumberResolverProtocol] = None,
    stop_event: Optional[threading.Event] = None,
    install_signal_handlers: bool = True,
    base_db_path: Optional[str] = None,
    export_base_csv_dir: Optional[str] = None,
    master_private_db_path: Optional[str] = None,
    master_public_db_path: Optional[str] = None,
) -> Dict[str, int]:
    """Execute resumable per-page PDF extraction batch with graceful shutdown."""
    local_stop = stop_event or threading.Event()
    prev_sigint = None
    prev_sigterm = None

    def _handle_signal(signum, _frame):
        if not local_stop.is_set():
            print(f"\n[SIGNAL {signum}] Graceful shutdown requested. Finishing current page...", file=sys.stderr, flush=True)
            local_stop.set()

    if install_signal_handlers:
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_signal)

    conn: Optional[Any] = None
    doc_cache: Optional[PdfDocumentCache] = None
    processed_in_run = 0
    touched_file_ids = set()
    owned_abr_resolver: Optional[AbrGeocoderResolver] = None
    owned_corp_resolver: Optional[LocalNtaCorporateResolver] = None
    active_addr_resolver: Optional[AddressResolverProtocol] = address_resolver
    active_corp_resolver: Optional[CorporateNumberResolverProtocol] = corp_resolver

    try:
        if not skip_postprocess:
            if active_addr_resolver is None:
                owned_abr_resolver = AbrGeocoderResolver(mode=abr_mode)
                active_addr_resolver = owned_abr_resolver
            if hasattr(active_addr_resolver, "preflight_check"):
                active_addr_resolver.preflight_check()
            if active_corp_resolver is None:
                owned_corp_resolver = LocalNtaCorporateResolver(index_db_path=nta_index_db)
                active_corp_resolver = owned_corp_resolver
            if hasattr(active_corp_resolver, "preflight_check"):
                active_corp_resolver.preflight_check()

        conn = connect_db(db_path)
        doc_cache = PdfDocumentCache()
        if ocr_engine is not None:
            engine = ocr_engine
        elif ocr_engine_name == "rapidocr":
            engine = RapidOcrEngine()
        else:
            engine = NdlOcrEngine(device=device, ov_cache_dir=ov_cache_dir)
            print(f"[OCR] engine={ocr_engine_name} device={device}", flush=True)

        with WindowsSleepPreventer():
            init_schema(conn)
            zombies = recover_zombie_jobs(conn)
            if zombies:
                print(f"[RESUME] Recovered {zombies} zombie job(s) ('processing' -> 'pending').", flush=True)

            reg_files, new_jobs = register_pdf_files(conn, pdf_dir)
            print(f"[SCAN] Registered/updated files={reg_files}, new page jobs={new_jobs}.", flush=True)

            if retry_errors:
                re_err = requeue_error_jobs(conn)
                print(f"[REQUEUE] Re-queued {re_err} error job(s).", flush=True)
            if retry_review:
                re_rev = requeue_review_jobs(conn)
                print(f"[REQUEUE] Re-queued {re_rev} needs_review job(s).", flush=True)

            while not local_stop.is_set():
                if limit is not None and processed_in_run >= limit:
                    print(f"[LIMIT] Reached page limit ({limit}). Stopping cleanly.", flush=True)
                    break

                job = claim_next_pending_job(conn)
                if job is None:
                    break

                job_id = int(job["job_id"])
                file_id = int(job["file_id"])
                page_no = int(job["page_no"])
                total_pages = int(job["total_pages"])
                file_path = str(job["file_path"])

                try:
                    ext_res = extract_page_raw(
                        doc_cache=doc_cache,
                        ocr_engine=engine,
                        file_id=file_id,
                        file_path=file_path,
                        page_no=page_no,
                        dpi=dpi,
                        enable_column_constraints=enable_column_constraints,
                    )
                    final_rows, needs_review = validate_page_rows(
                        raw_rows=ext_res.raw_rows,
                        page_total=ext_res.page_total,
                        has_red_stamp=ext_res.has_red_stamp,
                        min_confidence=min_confidence,
                    )
                    saved_cnt = commit_page_result(
                        conn=conn,
                        job_id=job_id,
                        file_id=file_id,
                        page_no=page_no,
                        rows=final_rows,
                        needs_review=needs_review,
                        detected_form_no=ext_res.detected_form_no,
                        is_attachment=1 if ext_res.is_attachment else 0,
                    )
                    touched_file_ids.add(file_id)
                    processed_in_run += 1
                    print(
                        f"[OK] job={job_id} file_id={file_id} page={page_no}/{total_pages} "
                        f"src={ext_res.source_type} rows={saved_cnt} review={needs_review}",
                        flush=True,
                    )
                except (RequiredResourceUnavailableError, FileNotFoundError):
                    raise
                except Exception as exc:
                    err_msg = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
                    mark_job_error(conn, job_id, err_msg)
                    processed_in_run += 1
                    print(
                        f"[ERR] job={job_id} file_id={file_id} page={page_no}/{total_pages}: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )

            for fid in sorted(touched_file_ids):
                merged_cnt = consolidate_cross_page_groups(conn, fid)
                if merged_cnt:
                    print(f"[CONSOLIDATE] file_id={fid} unified {merged_cnt} cross-page row(s).", flush=True)
                if not skip_postprocess:
                    estats = enrich_file_rows(
                        conn,
                        fid,
                        address_resolver=active_addr_resolver,
                        corp_resolver=active_corp_resolver,
                        is_private=True,
                    )
                    print(
                        f"[ENRICH] file_id={fid} rows={estats['enriched_rows']} "
                        f"ids={estats['assigned_entity_ids']} corp={estats['corporation']} "
                        f"U={estats['unidentified_corp']} D={estats['political_org']} "
                        f"P={estats['individual']} flagged={estats['flagged_rows']}",
                        flush=True,
                    )

            summary = get_progress_summary(conn)
            summary["processed_in_run"] = processed_in_run
            summary["interrupted"] = 1 if local_stop.is_set() else 0

            if base_db_path:
                bstats = sync_batch_db_to_base_db(
                    batch_db_path=db_path,
                    base_db_path=base_db_path,
                    ocr_engine=engine,
                    dpi=dpi,
                    address_resolver=active_addr_resolver,
                )
                summary["base_db_reports"] = bstats.get("reports", 0)
                summary["base_db_fixed_forms"] = bstats.get("fixed_forms", 0)
                summary["base_db_detail_rows"] = bstats.get("detail_rows", 0)
                print(
                    f"[BASE_DB] path={base_db_path} reports={bstats['reports']} "
                    f"fixed_forms={bstats['fixed_forms']} detail_rows={bstats['detail_rows']}",
                    flush=True,
                )
                if export_base_csv_dir:
                    exported_csvs = export_base_db_to_csv(base_db_path, export_base_csv_dir)
                    summary["base_csv_count"] = len(exported_csvs)
                    print(
                        f"[BASE_CSV] dir={export_base_csv_dir} exported_files={len(exported_csvs)}",
                        flush=True,
                    )
                if master_private_db_path or master_public_db_path:
                    from pipeline.master_etl import sync_base_db_to_master_db
                    priv_out = master_private_db_path or (str(master_public_db_path) + ".private.db")
                    mstats = sync_base_db_to_master_db(
                        base_db_path=base_db_path,
                        private_db_path=priv_out,
                        public_db_path=master_public_db_path,
                        address_resolver=active_addr_resolver,
                    )
                    summary["master_reports_synced"] = mstats.get("reports_synced", 0)
                    print(
                        f"[MASTER_DB] private={priv_out} public={master_public_db_path} "
                        f"reports={mstats.get('reports_synced', 0)} income={mstats.get('income_details', 0)} "
                        f"expense={mstats.get('expense_details', 0)}",
                        flush=True,
                    )

            print(
                f"[SUMMARY] files={summary['files']} total={summary['total']} "
                f"done={summary['done']} pending={summary['pending']} "
                f"error={summary['error']} needs_review={summary['needs_review']} "
                f"extracted_rows={summary['extracted_rows']} processed_now={processed_in_run}",
                flush=True,
            )
            return summary
    finally:
        if owned_abr_resolver is not None:
            owned_abr_resolver.close()
        if owned_corp_resolver is not None:
            owned_corp_resolver.close()
        if doc_cache is not None:
            doc_cache.close()
        if conn is not None:
            conn.close()
        if install_signal_handlers:
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_sigterm)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Resumable SQLite-managed batch extractor for political funds PDFs"
    )
    parser.add_argument("--pdf-dir", required=True, help="Directory containing PDF files")
    parser.add_argument("--db-path", default="data/pdf_batch_jobs.db", help="SQLite job/output DB path")
    parser.add_argument("--retry-errors", action="store_true", help="Re-queue jobs with status='error'")
    parser.add_argument("--retry-review", action="store_true", help="Re-queue jobs with needs_review=1")
    parser.add_argument("--limit", type=int, default=None, help="Maximum pages to process in this run")
    parser.add_argument("--min-confidence", type=float, default=0.65, help="Minimum OCR confidence threshold")
    parser.add_argument("--dpi", type=int, default=300, help="Render DPI for scanned PDF pages")
    parser.add_argument("--ocr-engine", choices=["ndlocr", "rapidocr"], default="ndlocr", help="OCR engine backend")
    parser.add_argument(
        "--device",
        choices=["auto", "npu", "cpu"],
        default="auto",
        help="Inference device for ndlocr (auto uses Intel NPU hybrid when available)",
    )
    parser.add_argument("--ov-cache-dir", default=None, help="OpenVINO compiled model cache directory")
    parser.add_argument(
        "--disable-column-constraints",
        action="store_true",
        help="Disable PARSEQ column-specific vocabulary logit masking",
    )
    parser.add_argument(
        "--skip-postprocess",
        action="store_true",
        help="Skip FundMesh cleansing, ABR geocoding, and 13-digit entity ID assignment",
    )
    parser.add_argument(
        "--abr-mode",
        choices=["rest", "cli"],
        default="rest",
        help="Digital Agency ABR geocoder mode (rule-based fallback is abolished; fails fast if unreachable)",
    )
    parser.add_argument(
        "--nta-index-db",
        default=DEFAULT_NTA_INDEX_DB_PATH,
        help="Path to offline NTA 5.86M corporate number SQLite index DB",
    )
    parser.add_argument(
        "--base-db-path",
        default=None,
        help="Optional output path for the normalized 22-form Base DB SQLite file",
    )
    parser.add_argument(
        "--export-base-csv-dir",
        default=None,
        help="Optional output directory to export all Base DB tables & view as 2-row header CSVs",
    )
    parser.add_argument(
        "--master-private-db",
        default=None,
        help="Optional output path for private unified Master DB synced from Base DB",
    )
    parser.add_argument(
        "--master-public-db",
        default=None,
        help="Optional output path for public unified Master DB synced from private Master DB",
    )
    args = parser.parse_args()

    summary = run_batch(
        pdf_dir=args.pdf_dir,
        db_path=args.db_path,
        retry_errors=args.retry_errors,
        retry_review=args.retry_review,
        limit=args.limit,
        min_confidence=args.min_confidence,
        dpi=args.dpi,
        ocr_engine_name=args.ocr_engine,
        device=args.device,
        ov_cache_dir=args.ov_cache_dir,
        enable_column_constraints=not args.disable_column_constraints,
        skip_postprocess=args.skip_postprocess,
        abr_mode=args.abr_mode,
        nta_index_db=args.nta_index_db,
        base_db_path=args.base_db_path,
        export_base_csv_dir=args.export_base_csv_dir,
        master_private_db_path=args.master_private_db,
        master_public_db_path=args.master_public_db,
    )
    if summary.get("interrupted"):
        sys.exit(130)


if __name__ == "__main__":
    main()
