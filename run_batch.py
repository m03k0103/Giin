# -*- coding: utf-8 -*-
"""Resumable SQLite-managed batch extractor CLI for political funds PDFs."""

import argparse
import ctypes
import json
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import threading
import time
import traceback
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from pipeline.base_db import export_base_db_to_csv, sync_batch_db_to_base_db
from pipeline.cleansing import (
    AbrGeocoderResolver,
    AddressResolverProtocol,
    RequiredResourceUnavailableError,
)
from pipeline.cleansing.abr_geocoder import append_irregular_record
from pipeline.db import (
    claim_next_pending_job,
    commit_page_result,
    consolidate_cross_page_groups,
    connect_db,
    get_progress_summary,
    get_unenriched_completed_file_ids,
    has_active_jobs,
    init_schema,
    mark_file_enriched,
    mark_file_zero_activity_and_skip_pages,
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
    is_son2_zero_activity,
)
from pipeline.ov_backend import is_openvino_gpu_available, is_openvino_npu_available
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


def _load_pdf_list_file(list_path: str) -> List[str]:
    """Load target PDF file paths from a JSON list/manifest or line-delimited text file."""
    p = Path(list_path)
    if not p.exists():
        raise FileNotFoundError(f"[FAIL-FAST] --pdf-list file not found: {list_path}")
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".json":
        obj = json.loads(text)
        if isinstance(obj, dict) and isinstance(obj.get("pdfs"), list):
            items = obj["pdfs"]
        elif isinstance(obj, list):
            items = obj
        else:
            raise ValueError(f"Unsupported JSON structure in --pdf-list: {list_path}")
        paths: List[str] = []
        for it in items:
            if isinstance(it, str) and it.strip():
                paths.append(it.strip())
            elif isinstance(it, dict):
                cand = it.get("pdf_path") or it.get("local_path") or it.get("file_path")
                if cand and str(cand).strip():
                    paths.append(str(cand).strip())
        return paths
    out: List[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def _assign_worker_devices(workers: int, requested_device: str) -> List[Tuple[str, Optional[int]]]:
    """Return [(device_str, intra_threads), ...] for each parallel worker."""
    req = (requested_device or "auto").strip().lower()
    cpu_cnt = os.cpu_count() or 8
    cpu_workers = max(1, workers - (1 if req in ("auto", "npu") else 0))
    cpu_threads = max(1, min(4, cpu_cnt // max(1, workers)))
    configs: List[Tuple[str, Optional[int]]] = []
    has_npu = is_openvino_npu_available() if req == "auto" else (req == "npu")
    has_gpu = is_openvino_gpu_available() if req == "auto" else (req == "gpu")

    for idx in range(workers):
        if req == "cpu":
            configs.append(("cpu", cpu_threads))
        elif idx == 0 and has_npu:
            configs.append(("npu", max(2, cpu_threads)))
        elif idx == (1 if has_npu else 0) and has_gpu and req in ("auto", "gpu"):
            configs.append(("gpu", max(2, cpu_threads)))
        else:
            configs.append(("cpu", cpu_threads))
    return configs


def _process_single_job_record(
    conn: Any,
    doc_cache: PdfDocumentCache,
    engine: OcrEngineProtocol,
    job: Any,
    *,
    dpi: int,
    enable_column_constraints: bool,
    forms_mode: str,
    min_confidence: float,
    son2_zero_skip: bool,
    worker_tag: str = "",
) -> Tuple[int, bool, bool]:
    """Process one claimed page job. Returns (file_id, ok, became_zero_activity)."""
    job_id = int(job["job_id"])
    file_id = int(job["file_id"])
    page_no = int(job["page_no"])
    total_pages = int(job["total_pages"])
    file_path = str(job["file_path"])
    prefix = f"[W{worker_tag}] " if worker_tag != "" else ""

    try:
        ext_res = extract_page_raw(
            doc_cache=doc_cache,
            ocr_engine=engine,
            file_id=file_id,
            file_path=file_path,
            page_no=page_no,
            dpi=dpi,
            enable_column_constraints=enable_column_constraints,
            forms_mode=forms_mode,
        )
        final_rows, needs_review = validate_page_rows(
            raw_rows=ext_res.raw_rows,
            page_total=ext_res.page_total,
            has_red_stamp=ext_res.has_red_stamp,
            min_confidence=min_confidence,
        )
        struct_json = (
            json.dumps(ext_res.structured_data, ensure_ascii=False)
            if ext_res.structured_data is not None
            else None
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
            structured_json=struct_json,
            is_skipped=1 if ext_res.is_skipped else 0,
        )
        became_zero = False
        skipped_cnt = 0
        if son2_zero_skip and ext_res.detected_form_no == 2 and is_son2_zero_activity(ext_res.structured_data):
            skipped_cnt = mark_file_zero_activity_and_skip_pages(conn, file_id)
            became_zero = True
        print(
            f"{prefix}[OK] job={job_id} file_id={file_id} page={page_no}/{total_pages} "
            f"src={ext_res.source_type} form={ext_res.detected_form_no} "
            f"rows={saved_cnt} review={needs_review}"
            + (f" skipped_zero={skipped_cnt}" if became_zero else (" [SKIP-FORM]" if ext_res.is_skipped else "")),
            flush=True,
        )
        return file_id, True, became_zero
    except (RequiredResourceUnavailableError, FileNotFoundError):
        raise
    except Exception as exc:
        err_msg = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        mark_job_error(conn, job_id, err_msg)
        append_irregular_record(
            {
                "stage": "ocr_page_error",
                "job_id": job_id,
                "file_id": file_id,
                "file_path": file_path,
                "page_no": page_no,
                "reason": type(exc).__name__,
                "detail": str(exc),
            }
        )
        print(
            f"{prefix}[ERR] job={job_id} file_id={file_id} page={page_no}/{total_pages}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        return file_id, False, False


def _format_eta(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _print_ocr_progress(
    conn: Any,
    initial_done: int,
    run_start_ts: float,
) -> None:
    prog = get_progress_summary(conn)
    elapsed = max(0.01, time.perf_counter() - run_start_ts)
    cur_done = int(prog["done"])
    cur_tot = max(1, int(prog["total"]))
    eff_done_session = max(0, cur_done - initial_done)
    eff_rate = eff_done_session / elapsed
    eta_s = (int(prog["pending"]) / eff_rate) if eff_rate > 0 else 0.0
    print(
        f"[PROGRESS] done={cur_done:,}/{cur_tot:,} ({cur_done * 100.0 / cur_tot:.1f}%) "
        f"pending={int(prog['pending']):,} skipped={int(prog['skipped']):,} "
        f"zero_files={int(prog['zero_activity_files']):,} rate={eff_rate:.2f} p/s "
        f"elapsed={_format_eta(elapsed)} eta={_format_eta(eta_s)}",
        flush=True,
    )


def _worker_process_main(
    worker_idx: int,
    cfg: Dict[str, Any],
    shared_counter: Any,
    shared_lock: Any,
    mp_stop_event: Any,
    result_queue: Any,
    progress_counter: Any = None,
) -> None:
    """Spawned worker loop for parallel page extraction against SQLite WAL queue."""
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    w_dev = cfg["worker_device"]
    w_threads = cfg["intra_threads"]
    if w_dev == "cpu":
        os.environ["OMP_NUM_THREADS"] = str(w_threads or 1)
        os.environ["OPENBLAS_NUM_THREADS"] = "1"

    conn = connect_db(cfg["db_path"], timeout=30.0)
    doc_cache = PdfDocumentCache()
    processed = 0
    touched: Set[int] = set()
    zero_fids: Set[int] = set()
    fatal_err: Optional[str] = None
    try:
        if cfg["ocr_engine_name"] == "rapidocr":
            engine: OcrEngineProtocol = RapidOcrEngine()
        else:
            engine = NdlOcrEngine(
                device=w_dev,
                ov_cache_dir=cfg.get("ov_cache_dir"),
                intra_threads=w_threads,
            )
            print(f"[W{worker_idx}] engine=ndlocr device={w_dev} threads={w_threads}", flush=True)

        limit = cfg.get("limit")
        son2_zero_skip = bool(cfg.get("son2_zero_skip"))
        while not mp_stop_event.is_set():
            reserved_slot = False
            if limit is not None:
                with shared_lock:
                    if shared_counter.value >= int(limit):
                        break
                    shared_counter.value += 1
                    reserved_slot = True

            job = claim_next_pending_job(conn, prefer_son2_first=son2_zero_skip)
            if job is None:
                if reserved_slot:
                    with shared_lock:
                        shared_counter.value = max(0, shared_counter.value - 1)
                if son2_zero_skip and has_active_jobs(conn):
                    time.sleep(0.25)
                    continue
                break

            fid, ok, became_zero = _process_single_job_record(
                conn,
                doc_cache,
                engine,
                job,
                dpi=int(cfg["dpi"]),
                enable_column_constraints=bool(cfg["enable_column_constraints"]),
                forms_mode=str(cfg["forms_mode"]),
                min_confidence=float(cfg["min_confidence"]),
                son2_zero_skip=son2_zero_skip,
                worker_tag=str(worker_idx),
            )
            if ok:
                touched.add(fid)
            if became_zero:
                zero_fids.add(fid)
            processed += 1
            if progress_counter is not None:
                should_log = False
                with shared_lock:
                    progress_counter.value += 1
                    if progress_counter.value % 50 == 0:
                        should_log = True
                if should_log:
                    _print_ocr_progress(
                        conn,
                        initial_done=int(cfg.get("initial_done", 0)),
                        run_start_ts=float(cfg.get("run_start_ts", time.perf_counter())),
                    )
    except Exception as exc:
        fatal_err = f"[W{worker_idx}] {type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        mp_stop_event.set()
    finally:
        doc_cache.close()
        conn.close()
        result_queue.put((worker_idx, processed, sorted(touched), sorted(zero_fids), fatal_err))


def run_batch(
    pdf_dir: Optional[str] = None,
    db_path: str = "data/pdf_batch_jobs.db",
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
    pdf_list: Optional[Sequence[str]] = None,
    workers: int = 1,
    forms_mode: str = "all",
    son2_zero_skip: bool = False,
    replace_fiscal_years: Optional[Sequence[str]] = None,
) -> Dict[str, int]:
    """Execute resumable per-page PDF extraction batch with graceful shutdown and optional multi-worker parallel OCR."""
    local_stop = stop_event or threading.Event()
    mp_ctx = multiprocessing.get_context("spawn")
    mp_stop = mp_ctx.Event() if (workers > 1 and ocr_engine is None) else None
    prev_sigint = None
    prev_sigterm = None

    def _handle_signal(signum, _frame):
        if not local_stop.is_set():
            print(f"\n[SIGNAL {signum}] Graceful shutdown requested. Finishing current page...", file=sys.stderr, flush=True)
            local_stop.set()
            if mp_stop is not None:
                mp_stop.set()

    if install_signal_handlers:
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_signal)

    conn: Optional[Any] = None
    doc_cache: Optional[PdfDocumentCache] = None
    processed_in_run = 0
    touched_file_ids: Set[int] = set()
    owned_abr_resolver: Optional[AbrGeocoderResolver] = None
    owned_corp_resolver: Optional[LocalNtaCorporateResolver] = None
    active_addr_resolver: Optional[AddressResolverProtocol] = address_resolver
    active_corp_resolver: Optional[CorporateNumberResolverProtocol] = corp_resolver
    engine_for_base_db: Optional[OcrEngineProtocol] = ocr_engine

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

        conn = connect_db(db_path, timeout=30.0)

        with WindowsSleepPreventer():
            init_schema(conn)
            zombies = recover_zombie_jobs(conn)
            if zombies:
                print(f"[RESUME] Recovered {zombies} zombie job(s) ('processing' -> 'pending').", flush=True)

            reg_files, new_jobs = register_pdf_files(
                conn,
                pdf_dir=pdf_dir if pdf_list is None else None,
                pdf_paths=pdf_list,
            )
            print(f"[SCAN] Registered/updated files={reg_files}, new page jobs={new_jobs}.", flush=True)

            if retry_errors:
                re_err = requeue_error_jobs(conn)
                print(f"[REQUEUE] Re-queued {re_err} error job(s).", flush=True)
            if retry_review:
                re_rev = requeue_review_jobs(conn)
                print(f"[REQUEUE] Re-queued {re_rev} needs_review job(s).", flush=True)

            pre_prog = get_progress_summary(conn)
            initial_done = int(pre_prog.get("done", 0))
            total_jobs = int(pre_prog.get("total", 0))
            run_start_ts = time.perf_counter()
            if int(pre_prog.get("pending", 0)) == 0:
                print("[OCR] No pending page jobs; skipping worker startup.", flush=True)
            elif workers > 1 and ocr_engine is None:
                # Release parent DB write lock & run preflight model build cleanly across spawned workers
                conn.close()
                conn = None
                worker_cfgs = _assign_worker_devices(workers, device)
                shared_counter = mp_ctx.Value("i", 0)
                progress_counter = mp_ctx.Value("i", 0)
                shared_lock = mp_ctx.Lock()
                result_queue = mp_ctx.Queue()
                procs = []
                for w_idx, (w_dev, w_thr) in enumerate(worker_cfgs):
                    cfg_dict = {
                        "db_path": db_path,
                        "worker_device": w_dev,
                        "intra_threads": w_thr,
                        "ov_cache_dir": ov_cache_dir,
                        "ocr_engine_name": ocr_engine_name,
                        "dpi": dpi,
                        "enable_column_constraints": enable_column_constraints,
                        "forms_mode": forms_mode,
                        "min_confidence": min_confidence,
                        "son2_zero_skip": son2_zero_skip,
                        "limit": limit,
                        "initial_done": initial_done,
                        "total_jobs": total_jobs,
                        "run_start_ts": run_start_ts,
                    }
                    p = mp_ctx.Process(
                        target=_worker_process_main,
                        args=(w_idx, cfg_dict, shared_counter, shared_lock, mp_stop, result_queue, progress_counter),
                    )
                    p.start()
                    procs.append(p)

                fatal_errors: List[str] = []
                for _ in range(len(procs)):
                    _widx, w_proc_cnt, w_touched, _w_zero, w_err = result_queue.get()
                    processed_in_run += int(w_proc_cnt)
                    touched_file_ids.update(w_touched)
                    if w_err:
                        fatal_errors.append(w_err)
                for p in procs:
                    p.join()
                if fatal_errors:
                    raise RuntimeError("Worker failed:\n" + "\n".join(fatal_errors))
                conn = connect_db(db_path, timeout=30.0)
            else:
                doc_cache = PdfDocumentCache()
                if ocr_engine is not None:
                    engine: OcrEngineProtocol = ocr_engine
                elif ocr_engine_name == "rapidocr":
                    engine = RapidOcrEngine()
                else:
                    engine = NdlOcrEngine(device=device, ov_cache_dir=ov_cache_dir)
                    print(f"[OCR] engine={ocr_engine_name} device={device}", flush=True)
                engine_for_base_db = engine

                while not local_stop.is_set():
                    if limit is not None and processed_in_run >= limit:
                        print(f"[LIMIT] Reached page limit ({limit}). Stopping cleanly.", flush=True)
                        break

                    job = claim_next_pending_job(conn, prefer_son2_first=son2_zero_skip)
                    if job is None:
                        break

                    fid, ok, _became_zero = _process_single_job_record(
                        conn,
                        doc_cache,
                        engine,
                        job,
                        dpi=dpi,
                        enable_column_constraints=enable_column_constraints,
                        forms_mode=forms_mode,
                        min_confidence=min_confidence,
                        son2_zero_skip=son2_zero_skip,
                    )
                    if ok:
                        touched_file_ids.add(fid)
                    processed_in_run += 1
                    if total_jobs >= 50 and processed_in_run % 50 == 0:
                        _print_ocr_progress(conn, initial_done=initial_done, run_start_ts=run_start_ts)

            # Skip postprocess/enrich on zero-activity files when son2_zero_skip=True
            zero_file_ids: Set[int] = set()
            if son2_zero_skip:
                zero_file_ids = {
                    int(r[0]) for r in conn.execute("SELECT file_id FROM pdf_files WHERE is_zero_activity = 1").fetchall()
                }

            if not skip_postprocess:
                unenriched_fids = set(get_unenriched_completed_file_ids(conn))
                enrich_targets = sorted((touched_file_ids | unenriched_fids) - zero_file_ids)
            else:
                enrich_targets = sorted(touched_file_ids - zero_file_ids)
            total_enrich = len(enrich_targets)
            enrich_start = time.perf_counter()
            for idx_e, fid in enumerate(enrich_targets, start=1):
                merged_cnt = consolidate_cross_page_groups(conn, fid)
                if merged_cnt:
                    print(f"[CONSOLIDATE] file_id={fid} unified {merged_cnt} cross-page row(s).", flush=True)
                if not skip_postprocess:
                    try:
                        estats = enrich_file_rows(
                            conn,
                            fid,
                            address_resolver=active_addr_resolver,
                            corp_resolver=active_corp_resolver,
                            is_private=True,
                        )
                    except (RequiredResourceUnavailableError, KeyboardInterrupt):
                        raise
                    except Exception as exc:
                        pf_r = conn.execute("SELECT file_path FROM pdf_files WHERE file_id = ?", (fid,)).fetchone()
                        append_irregular_record(
                            {
                                "stage": "enrich_file_error",
                                "file_id": fid,
                                "file_path": str(pf_r[0]) if pf_r and pf_r[0] else None,
                                "reason": type(exc).__name__,
                                "detail": str(exc),
                            }
                        )
                        mark_file_enriched(conn, fid)
                        print(
                            f"[WARN] Irregular data in file_id={fid} skipped & logged: {type(exc).__name__}: {exc}",
                            file=sys.stderr,
                            flush=True,
                        )
                        continue
                    mark_file_enriched(conn, fid)
                    el_e = max(0.01, time.perf_counter() - enrich_start)
                    eta_e = ((total_enrich - idx_e) / (idx_e / el_e)) if idx_e > 0 else 0.0
                    print(
                        f"[ENRICH] file_id={fid} ({idx_e:,}/{total_enrich:,} {idx_e * 100.0 / total_enrich:.1f}% eta={_format_eta(eta_e)}) "
                        f"rows={estats['enriched_rows']} "
                        f"ids={estats['assigned_entity_ids']} corp={estats['corporation']} "
                        f"U={estats['unidentified_corp']} D={estats['political_org']} "
                        f"P={estats['individual']} flagged={estats['flagged_rows']}",
                        flush=True,
                    )

            summary = get_progress_summary(conn)
            summary["processed_in_run"] = processed_in_run
            summary["interrupted"] = 1 if local_stop.is_set() else 0

            if base_db_path:
                if engine_for_base_db is None:
                    engine_for_base_db = NdlOcrEngine(device=device, ov_cache_dir=ov_cache_dir)
                bstats = sync_batch_db_to_base_db(
                    batch_db_path=db_path,
                    base_db_path=base_db_path,
                    ocr_engine=engine_for_base_db,
                    dpi=dpi,
                    address_resolver=active_addr_resolver,
                    forms_mode=forms_mode,
                    skip_zero_activity=son2_zero_skip,
                )
                summary["base_db_reports"] = bstats.get("reports", 0)
                summary["base_db_fixed_forms"] = bstats.get("fixed_forms", 0)
                summary["base_db_detail_rows"] = bstats.get("detail_rows", 0)
                print(
                    f"[BASE_DB] path={base_db_path} reports={bstats['reports']} "
                    f"fixed_forms={bstats['fixed_forms']} detail_rows={bstats['detail_rows']} "
                    f"skipped_zero={bstats.get('skipped_zero_files', 0)}",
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
                        replace_fiscal_years=replace_fiscal_years,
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
                f"skipped={summary.get('skipped', 0)} error={summary['error']} "
                f"needs_review={summary['needs_review']} extracted_rows={summary['extracted_rows']} "
                f"processed_now={processed_in_run}",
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
    parser.add_argument("--pdf-dir", default=None, help="Directory containing PDF files")
    parser.add_argument("--pdf-list", default=None, help="JSON or text file listing target PDF paths")
    parser.add_argument("--db-path", default="data/pdf_batch_jobs.db", help="SQLite job/output DB path")
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel worker processes (default: 1)")
    parser.add_argument("--retry-errors", action="store_true", help="Re-queue jobs with status='error'")
    parser.add_argument("--retry-review", action="store_true", help="Re-queue jobs with needs_review=1")
    parser.add_argument("--limit", type=int, default=None, help="Maximum pages to process in this run")
    parser.add_argument("--min-confidence", type=float, default=0.65, help="Minimum OCR confidence threshold")
    parser.add_argument("--dpi", type=int, default=300, help="Render DPI for scanned PDF pages")
    parser.add_argument("--ocr-engine", choices=["ndlocr", "rapidocr"], default="ndlocr", help="OCR engine backend")
    parser.add_argument(
        "--device",
        choices=["auto", "npu", "gpu", "cpu"],
        default="auto",
        help="Inference device for ndlocr (auto uses Intel NPU/iGPU hybrid when available)",
    )
    parser.add_argument(
        "--forms-mode",
        choices=["all", "fundmesh"],
        default="all",
        help="Extract all 22 forms ('all') or FundMesh 9 forms only ('fundmesh')",
    )
    parser.add_argument(
        "--son2-zero-skip",
        action="store_true",
        help="Inspect Page 2 (Son-2) first and skip Page 1 and Pages 3+ when current income == 0 and total expense == 0",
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
    parser.add_argument(
        "--replace-fy",
        default=None,
        help="Comma-separated fiscal years (e.g. R7) to replace cleanly in Master DB while preserving other years (e.g. R6)",
    )
    args = parser.parse_args()
    if not args.pdf_dir and not args.pdf_list:
        parser.error("Either --pdf-dir or --pdf-list must be specified.")
    loaded_pdf_list = _load_pdf_list_file(args.pdf_list) if args.pdf_list else None
    rep_fys = [x.strip() for x in args.replace_fy.split(",") if x.strip()] if args.replace_fy else None

    summary = run_batch(
        pdf_dir=args.pdf_dir,
        pdf_list=loaded_pdf_list,
        db_path=args.db_path,
        workers=max(1, int(args.workers or 1)),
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
        forms_mode=args.forms_mode,
        son2_zero_skip=args.son2_zero_skip,
        replace_fiscal_years=rep_fys,
    )
    if summary.get("interrupted"):
        sys.exit(130)


if __name__ == "__main__":
    main()
