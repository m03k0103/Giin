# -*- coding: utf-8 -*-
"""Targeted recovery CLI for missing/empty form_13_expense_summary reports.

Scans only narrow candidate pages of local PDFs where `total_expense > 0`
and `form_13_expense_summary` (plus form_02 expense subcategories) is missing/empty.
Uses pdfplumber text-layer detection first, and falls back to OpenVINO/OCR header-strip
detection and full extraction strictly on candidate pages, with non-regressive
SAVEPOINT gating and 50-report split commits.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import numpy as np  # noqa: E402
import pdfplumber  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

from pipeline.base_db import (  # noqa: E402
    _insert_expense_summary13_row,
    _reconcile_report_cross_forms,
    sanitize_form02_impossible_amounts,
)
from pipeline.io_utils import utc_now_iso  # noqa: E402
from pipeline.paths import get_default_base_db, get_private_data_dir  # noqa: E402
from pipeline.extractor import NdlOcrEngine, _looks_like_usable_text, extract_structured_form_page  # noqa: E402
from pipeline.forms import (  # noqa: E402
    detect_form_number,
    parse_son13_expense_summary_structured,
    parse_son2_summary_structured,
    reconcile_son13_with_summary2,
)

DEFAULT_BASE_DB = str(get_default_base_db())

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def find_missing_form13_targets(
    conn: sqlite3.Connection,
    min_expense: int = 0,
    limit: int = 0,
) -> List[Dict[str, Any]]:
    """Return missing/empty form_13_expense_summary reports ordered by total_expense DESC."""
    lim_sql = f"LIMIT {int(limit)}" if int(limit) > 0 else ""
    rows = conn.execute(
        f"""
        SELECT r.report_uid,
               CAST(COALESCE(vs.total_expense, 0) AS INTEGER) AS total_expense,
               CAST(COALESCE(vs.ordinary_expense_total, 0) AS INTEGER) AS ord_exp,
               CAST(COALESCE(vs.political_expense_total, 0) AS INTEGER) AS pol_exp,
               f13.report_uid AS existing_f13,
               LENGTH(COALESCE(f13.raw_text, '')) AS f13_raw_len
          FROM base_reports r
          JOIN v_base_report_summary vs ON vs.report_uid = r.report_uid
          LEFT JOIN form_02_summary f2 ON f2.report_uid = r.report_uid
          LEFT JOIN form_13_expense_summary f13 ON f13.report_uid = r.report_uid
         WHERE COALESCE(vs.total_expense, 0) > ?
           AND COALESCE(vs.ordinary_expense_total, 0) = 0
           AND COALESCE(vs.political_expense_total, 0) = 0
           AND (
                f13.report_uid IS NULL
                OR (COALESCE(f13.ordinary_expense_total, 0) = 0 AND COALESCE(f13.political_expense_total, 0) = 0)
           )
         ORDER BY total_expense DESC, r.report_uid ASC
         {lim_sql}
        """,
        (max(0, int(min_expense)),),
    ).fetchall()
    return [dict(r) for r in rows]


def _should_skip_income_part_pdf(total_files: int, file_path: str, page_forms: Sequence[Optional[int]]) -> bool:
    """Skip clear income-only multi-part chunks (e.g. `〔収入(3)〕.pdf`) unless 支出/総括 or form 13."""
    if total_files <= 1:
        return False
    bname = os.path.basename(file_path or "")
    if "支出" in bname or "総括" in bname or 13 in page_forms:
        return False
    return bool(re.search(r"[〔\(]収入\(", bname))


def select_form13_candidate_pages(
    conn: sqlite3.Connection,
    report_uid: int,
    max_candidates_per_pdf: int = 10,
) -> List[Dict[str, Any]]:
    """Build ordered narrow candidate (file_id, file_path, page_no, job_id, pj_form_no) list."""
    pfs = conn.execute(
        "SELECT file_id, file_path FROM pdf_files WHERE report_uid = ? ORDER BY file_id",
        (report_uid,),
    ).fetchall()
    total_files = len(pfs)
    plan: List[Dict[str, Any]] = []

    existing_f13_pages = {
        (int(r["file_id"]), int(r["page_no"]))
        for r in conn.execute(
            "SELECT file_id, page_no FROM form_13_expense_summary WHERE report_uid = ? AND file_id IS NOT NULL AND page_no IS NOT NULL",
            (report_uid,),
        ).fetchall()
    }

    for pf in pfs:
        fid = int(pf["file_id"])
        fpath = str(pf["file_path"] or "")
        if not fpath or not os.path.exists(fpath):
            continue
        pjs = conn.execute(
            "SELECT job_id, page_no, form_no FROM page_jobs WHERE file_id = ? ORDER BY page_no",
            (fid,),
        ).fetchall()
        fmap: Dict[int, Optional[int]] = {int(r["page_no"]): r["form_no"] for r in pjs}
        jmap: Dict[int, int] = {int(r["page_no"]): int(r["job_id"]) for r in pjs}
        if _should_skip_income_part_pdf(total_files, fpath, list(fmap.values())):
            continue

        try:
            doc = pdfium.PdfDocument(fpath)
            n_pages = len(doc)
            doc.close()
        except Exception:
            n_pages = max(fmap.keys(), default=0)
        if n_pages <= 0:
            continue

        ordered_pages: List[int] = []
        seen = set()

        def _add_page(p: int, allow_f12: bool = False) -> None:
            if p < 1 or p > n_pages or p in seen:
                return
            if not allow_f12 and fmap.get(p) in (1, 2):
                return
            seen.add(p)
            ordered_pages.append(p)

        # 0) Existing registered form_13 page(s) first (e.g. empty/damaged form_13 rows)
        for efid, epno in sorted(existing_f13_pages):
            if efid == fid:
                _add_page(epno, allow_f12=True)

        # 1) Already classified as form 13
        for p, fn in sorted(fmap.items()):
            if fn == 13:
                _add_page(p)

        # 2) Expense/income boundary landmarks: immediately before first 14/15 (else 16/17), and right after last 3..12
        first_14plus = min((p for p, fn in fmap.items() if fn in (14, 15) and p > 1), default=None)
        if first_14plus is None:
            first_14plus = min((p for p, fn in fmap.items() if fn in (16, 17) and p > 1), default=None)
        if first_14plus is not None:
            for offset in (1, 2, 3):
                _add_page(first_14plus - offset)
        last_income = max((p for p, fn in fmap.items() if fn in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12) and p > 1), default=None)
        if last_income is not None:
            for offset in (1, 2):
                _add_page(last_income + offset)

        # 3) Unknown / 0 form pages > 1
        for p, fn in sorted(fmap.items()):
            if p > 1 and fn in (None, 0):
                _add_page(p)

        # 4) Fallback: any pages > 1 not present in page_jobs, else pages 2..6
        for p in range(2, n_pages + 1):
            if p not in fmap:
                _add_page(p)
        if not ordered_pages and n_pages >= 2:
            for p in range(2, min(n_pages + 1, 7)):
                _add_page(p)

        for p in ordered_pages[:max_candidates_per_pdf]:
            plan.append({
                "file_id": fid,
                "file_path": fpath,
                "page_no": p,
                "n_pages": n_pages,
                "job_id": jmap.get(p, 0),
                "pj_form_no": fmap.get(p),
            })
        if len(plan) >= max_candidates_per_pdf * 2:
            break
    return plan[: max_candidates_per_pdf * 2]


def is_form13_header_or_text(page_no: int, text: str) -> bool:
    """Return True if page/header text reliably identifies その13 支出の総括表."""
    if not text or not text.strip():
        return False
    fno, _ = detect_form_number(page_no, None, text, ocr_engine=None)
    if fno == 13:
        return True
    norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    if "支出の総括表" in norm or "支出項目別金額の内訳" in norm:
        return True
    if (
        "経常経費" in norm
        and "政治活動費" in norm
        and "収入総額" not in norm
        and "経常経費の内訳" not in norm
        and "政治活動費の内訳" not in norm
    ):
        return True
    return False


def _render_page_bgr(file_path: str, page_no: int, dpi: int = 300) -> Optional[np.ndarray]:
    doc = pdfium.PdfDocument(file_path)
    try:
        if page_no < 1 or page_no > len(doc):
            return None
        bmp = doc[page_no - 1].render(scale=dpi / 72.0)
        pil_img = bmp.to_pil().convert("RGB")
        return np.ascontiguousarray(np.array(pil_img)[:, :, ::-1])
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _build_deim_row_grid(
    img_bgr: np.ndarray,
    ocr_engine: Any,
    y_tol: int = 18,
) -> Tuple[List[List[Tuple[str, float]]], str]:
    """Pass B: Run DEIM page line detection and cluster crops into horizontal row cells."""
    dets = ocr_engine.detect_page_lines(img_bgr)
    if not dets:
        return [], ""
    enriched: List[Tuple[float, int, int, int, int, float, float]] = []
    for d in dets:
        x1, y1, x2, y2 = [int(v) for v in d["box"]]
        cy = (y1 + y2) / 2.0
        enriched.append((cy, x1, y1, x2, y2, float(d.get("pred_char_count", 30.0)), float(d.get("confidence", 0.9))))
    enriched.sort(key=lambda item: (item[0], item[1]))
    rows_clusters: List[List[Tuple[float, int, int, int, int, float, float]]] = []
    row_cys: List[float] = []
    for item in enriched:
        cy = item[0]
        if rows_clusters and abs(cy - row_cys[-1]) <= y_tol:
            cl = rows_clusters[-1]
            cl.append(item)
            row_cys[-1] = sum(x[0] for x in cl) / len(cl)
        else:
            rows_clusters.append([item])
            row_cys.append(cy)
    grid: List[List[Tuple[str, float]]] = []
    lines: List[str] = []
    for cl in rows_clusters:
        cl_sorted = sorted(cl, key=lambda x: x[1])
        row_cells: List[Tuple[str, float]] = []
        row_txts: List[str] = []
        for _cy, x1, y1, x2, y2, pcc, dconf in cl_sorted:
            crop = img_bgr[y1:y2, x1:x2]
            txt, conf = ocr_engine.recognize_crop(crop, pred_char_cnt=pcc, det_conf=dconf)
            if txt and txt.strip():
                row_cells.append((txt.strip(), float(conf)))
                row_txts.append(txt.strip())
        if row_cells:
            grid.append(row_cells)
            lines.append(" | ".join(row_txts))
    return grid, "\n".join(lines)


def _probe_page_as_form13(
    file_path: str,
    page_no: int,
    pj_form_no: Optional[int],
    ocr_engine: Optional[Any],
) -> Optional[Dict[str, Any]]:
    """Probe one candidate page for その13; run Pass A (trim_cell_border) and Pass B (DEIM) when confirmed."""
    page_text = ""
    try:
        with pdfplumber.open(file_path) as pdoc:
            if 1 <= page_no <= len(pdoc.pages):
                page_text = pdoc.pages[page_no - 1].extract_text() or ""
    except Exception:
        page_text = ""

    if _looks_like_usable_text(page_text):
        if not is_form13_header_or_text(page_no, page_text) and pj_form_no != 13:
            return None
        res = extract_structured_form_page(file_path, page_no, form_no=13, ocr_engine=None)
        data = res.get("data")
        return data if isinstance(data, dict) else None

    if ocr_engine is None:
        return None

    confirmed = (pj_form_no == 13)
    if not confirmed:
        try:
            doc = pdfium.PdfDocument(file_path)
            try:
                if 1 <= page_no <= len(doc):
                    bmp = doc[page_no - 1].render(scale=200.0 / 72.0)
                    img_bgr = np.ascontiguousarray(np.array(bmp.to_pil().convert("RGB"))[:, :, ::-1])
                    ih, iw = img_bgr.shape[:2]
                    banner = img_bgr[0 : max(48, int(ih * 0.20)), 0:iw]
                    b_txt, _ = ocr_engine.recognize_region(banner)
                    confirmed = is_form13_header_or_text(page_no, b_txt)
                    if not confirmed:
                        banner_mid = img_bgr[0 : max(64, int(ih * 0.30)), 0:iw]
                        bm_txt, _ = ocr_engine.recognize_region(banner_mid)
                        confirmed = is_form13_header_or_text(page_no, bm_txt)
            finally:
                doc.close()
        except Exception:
            confirmed = False

    if not confirmed:
        return None

    res = extract_structured_form_page(file_path, page_no, form_no=13, ocr_engine=ocr_engine, dpi=300, trim_cell_border=True)
    data = res.get("data")
    if (
        isinstance(data, dict)
        and (data.get("ordinary_expense_total") is not None or data.get("political_expense_total") is not None)
    ):
        return data

    # Pass B (DEIM row grid) when Pass A failed to recover ordinary/political expense totals
    img_full = _render_page_bgr(file_path, page_no, dpi=300)
    if img_full is not None:
        grid_b, txt_b = _build_deim_row_grid(img_full, ocr_engine)
        if grid_b:
            data_b = parse_son13_expense_summary_structured(grid_b, fallback_text=txt_b)
            if isinstance(data_b, dict) and (
                data_b.get("ordinary_expense_total") is not None
                or data_b.get("political_expense_total") is not None
                or data_b.get("expense_grand_total") is not None
            ):
                return data_b

    return data if isinstance(data, dict) else None


def _compute_exp_diff(conn: sqlite3.Connection, report_uid: int) -> Tuple[int, Optional[int], Optional[int]]:
    row = conn.execute(
        """
        SELECT CAST(COALESCE(total_expense, 0) AS INTEGER) AS te,
               ordinary_expense_total AS oe,
               political_expense_total AS pe
          FROM v_base_report_summary
         WHERE report_uid = ?
        """,
        (report_uid,),
    ).fetchone()
    if row is None:
        return (0, None, None)
    oe = row["oe"]
    pe = row["pe"]
    diff = abs(int(row["te"] or 0) - (int(oe or 0) + int(pe or 0)))
    return (diff, oe, pe)


def recover_report_form13(
    conn: sqlite3.Connection,
    report_uid: int,
    ocr_engine: Optional[Any],
    max_candidates_per_pdf: int = 10,
) -> Dict[str, Any]:
    """Attempt non-regressive form_13 recovery on candidate pages of a single report."""
    old_diff, old_oe, old_pe = _compute_exp_diff(conn, report_uid)
    old_empty = (old_oe is None and old_pe is None)
    f2_row = conn.execute(
        "SELECT total_expense FROM form_02_summary WHERE report_uid = ?",
        (report_uid,),
    ).fetchone()
    f2_tot_exp = int(f2_row["total_expense"]) if (f2_row is not None and f2_row["total_expense"] is not None) else None

    candidates = select_form13_candidate_pages(conn, report_uid, max_candidates_per_pdf=max_candidates_per_pdf)
    # Prepend any fast-scanned pdfplumber text-layer その13 hits (handles 100p text PDFs like UID 9410)
    checked_text_files = set()
    text_priority_cands: List[Dict[str, Any]] = []
    for cand in list(candidates):
        fp = cand["file_path"]
        if fp in checked_text_files:
            continue
        checked_text_files.add(fp)
        try:
            with pdfplumber.open(fp) as pdoc:
                sample_txt = "".join((pdoc.pages[i].extract_text() or "") for i in range(min(3, len(pdoc.pages))))
                if len(sample_txt.strip()) >= 20:
                    for pno_t in range(2, len(pdoc.pages) + 1):
                        ptxt = pdoc.pages[pno_t - 1].extract_text() or ""
                        if _looks_like_usable_text(ptxt) and is_form13_header_or_text(pno_t, ptxt):
                            text_priority_cands.append({
                                "file_id": cand["file_id"],
                                "file_path": fp,
                                "page_no": pno_t,
                                "n_pages": len(pdoc.pages),
                                "job_id": 0,
                                "pj_form_no": 13,
                            })
        except Exception:
            pass
    if text_priority_cands:
        seen_tp = {(c["file_id"], c["page_no"]) for c in text_priority_cands}
        candidates = text_priority_cands + [c for c in candidates if (c["file_id"], c["page_no"]) not in seen_tp]

    for cand in candidates:
        data = _probe_page_as_form13(cand["file_path"], cand["page_no"], cand["pj_form_no"], ocr_engine)
        if not isinstance(data, dict):
            continue

        # Multi-page その13: if ordinary recovered without political, inspect immediate next page
        if (
            data.get("ordinary_expense_total") is not None
            and data.get("political_expense_total") is None
            and cand["page_no"] + 1 <= cand["n_pages"]
        ):
            nxt = _probe_page_as_form13(cand["file_path"], cand["page_no"] + 1, None, ocr_engine)
            if isinstance(nxt, dict) and nxt.get("political_expense_total") is not None:
                for k, v in nxt.items():
                    if k not in ("_cands", "raw_text", "confidence") and data.get(k) is None and v is not None:
                        data[k] = v
                if nxt.get("raw_text"):
                    data["raw_text"] = f"{data.get('raw_text') or ''}\n{nxt['raw_text']}".strip()

        reconcile_son13_with_summary2(data, f2_tot_exp, data.get("_cands"))
        if (
            data.get("ordinary_expense_total") is None
            and data.get("political_expense_total") is None
            and data.get("expense_grand_total") is None
        ):
            continue

        job_id = int(cand["job_id"] or 0)
        now = utc_now_iso()
        conn.execute("SAVEPOINT sp_f13")
        try:
            if job_id <= 0:
                pj_row = conn.execute(
                    "SELECT job_id FROM page_jobs WHERE file_id = ? AND page_no = ?",
                    (cand["file_id"], cand["page_no"]),
                ).fetchone()
                if pj_row is not None:
                    job_id = int(pj_row["job_id"])
                else:
                    conn.execute(
                        """
                        INSERT INTO page_jobs(file_id, page_no, form_no, layout_variant, status, retry_count, needs_review, updated_at)
                        VALUES (?, ?, 13, 'standard', 'done', 0, 0, ?)
                        """,
                        (cand["file_id"], cand["page_no"], now),
                    )
                    job_id = int(
                        conn.execute(
                            "SELECT job_id FROM page_jobs WHERE file_id = ? AND page_no = ?",
                            (cand["file_id"], cand["page_no"]),
                        ).fetchone()["job_id"]
                    )
            if cand["pj_form_no"] in (None, 0):
                conn.execute("UPDATE page_jobs SET form_no = 13, updated_at = ? WHERE job_id = ?", (now, job_id))

            _insert_expense_summary13_row(conn, report_uid, cand["file_id"], job_id, cand["page_no"], data, now)
            sanitize_form02_impossible_amounts(conn, report_uid)
            _reconcile_report_cross_forms(conn, report_uid)
            sanitize_form02_impossible_amounts(conn, report_uid)

            new_diff, new_oe, new_pe = _compute_exp_diff(conn, report_uid)
            improved = (new_oe is not None or new_pe is not None) and (
                new_diff < old_diff or (old_empty and new_diff <= old_diff)
            )
            if improved:
                conn.execute("RELEASE SAVEPOINT sp_f13")
                return {
                    "recovered": True,
                    "report_uid": report_uid,
                    "page_no": cand["page_no"],
                    "old_diff": old_diff,
                    "new_diff": new_diff,
                }
            conn.execute("ROLLBACK TO SAVEPOINT sp_f13")
            conn.execute("RELEASE SAVEPOINT sp_f13")
        except sqlite3.OperationalError:
            conn.execute("ROLLBACK TO SAVEPOINT sp_f13")
            conn.execute("RELEASE SAVEPOINT sp_f13")
            raise
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT sp_f13")
            conn.execute("RELEASE SAVEPOINT sp_f13")

    # Tokyo combined その2/13 (layout_variant = 'prefecture') fallback when standard その13 pages fail
    f2_pref = conn.execute(
        """
        SELECT f2.file_id, f2.page_no, f2.layout_variant, pf.file_path
          FROM form_02_summary f2
          JOIN pdf_files pf ON pf.file_id = f2.file_id
         WHERE f2.report_uid = ?
           AND f2.layout_variant = 'prefecture'
        """,
        (report_uid,),
    ).fetchone()
    if f2_pref is not None and f2_pref["page_no"] and f2_pref["file_path"] and os.path.exists(str(f2_pref["file_path"])):
        f2_path = str(f2_pref["file_path"])
        f2_pno = int(f2_pref["page_no"])
        tok_cands: List[Dict[str, Any]] = []
        try:
            with pdfplumber.open(f2_path) as pdoc:
                ptxt = pdoc.pages[f2_pno - 1].extract_text() or "" if 1 <= f2_pno <= len(pdoc.pages) else ""
        except Exception:
            ptxt = ""
        if _looks_like_usable_text(ptxt):
            res_t = extract_structured_form_page(f2_path, f2_pno, form_no=2, ocr_engine=None)
            if isinstance(res_t.get("data"), dict):
                tok_cands.append(res_t["data"])
        elif ocr_engine is not None:
            res_ta = extract_structured_form_page(f2_path, f2_pno, form_no=2, ocr_engine=ocr_engine, dpi=300, trim_cell_border=True)
            data_ta = res_ta.get("data")
            if isinstance(data_ta, dict):
                tok_cands.append(data_ta)
            if not isinstance(data_ta, dict) or (
                data_ta.get("ordinary_expense_total") is None and data_ta.get("political_expense_total") is None
            ):
                img_t = _render_page_bgr(f2_path, f2_pno, dpi=300)
                if img_t is not None:
                    grid_tb, txt_tb = _build_deim_row_grid(img_t, ocr_engine)
                    if grid_tb:
                        data_tb = parse_son2_summary_structured(grid_tb, fallback_text=txt_tb)
                        if isinstance(data_tb, dict):
                            tok_cands.append(data_tb)

        for td in tok_cands:
            ord_t = td.get("ordinary_expense_total")
            pol_t = td.get("political_expense_total")
            if ord_t is None and pol_t is None:
                continue
            conn.execute("SAVEPOINT sp_f2_tok")
            try:
                conn.execute(
                    """
                    UPDATE form_02_summary
                       SET ordinary_expense_total = COALESCE(?, ordinary_expense_total),
                           political_expense_total = COALESCE(?, political_expense_total)
                     WHERE report_uid = ?
                    """,
                    (ord_t, pol_t, report_uid),
                )
                sanitize_form02_impossible_amounts(conn, report_uid)
                _reconcile_report_cross_forms(conn, report_uid)
                sanitize_form02_impossible_amounts(conn, report_uid)
                new_diff, new_oe, new_pe = _compute_exp_diff(conn, report_uid)
                if (new_oe is not None or new_pe is not None) and new_diff < old_diff:
                    conn.execute("RELEASE SAVEPOINT sp_f2_tok")
                    return {
                        "recovered": True,
                        "report_uid": report_uid,
                        "page_no": f2_pno,
                        "old_diff": old_diff,
                        "new_diff": new_diff,
                    }
                conn.execute("ROLLBACK TO SAVEPOINT sp_f2_tok")
                conn.execute("RELEASE SAVEPOINT sp_f2_tok")
            except sqlite3.OperationalError:
                conn.execute("ROLLBACK TO SAVEPOINT sp_f2_tok")
                conn.execute("RELEASE SAVEPOINT sp_f2_tok")
                raise
            except Exception:
                conn.execute("ROLLBACK TO SAVEPOINT sp_f2_tok")
                conn.execute("RELEASE SAVEPOINT sp_f2_tok")

    return {"recovered": False, "report_uid": report_uid, "candidates_checked": len(candidates)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Targeted recovery of missing form_13_expense_summary in base.db.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--uids", default="", help="Optional comma-separated report_uid filter")
    parser.add_argument("--min-expense", type=int, default=0, help="Only target reports with total_expense > N")
    parser.add_argument("--limit", type=int, default=0, help="Limit target count (0 = all)")
    parser.add_argument("--device", default="auto", choices=["auto", "npu", "gpu", "cpu"], help="OCR device")
    parser.add_argument("--commit-batch-size", type=int, default=50, help="Commit every N recovered reports (default 50)")
    parser.add_argument(
        "--max-candidates",
        "--max-candidates-per-pdf",
        dest="max_candidates",
        type=int,
        default=6,
        help="Max candidate pages per PDF (default 6)",
    )
    parser.add_argument("--ov-cache-dir", default=str(get_private_data_dir() / "ov_cache"), help="OpenVINO cache dir")
    parser.add_argument("--text-only", action="store_true", help="Do not initialize image OCR engine (pdfplumber only)")
    parser.add_argument("--dry-run", action="store_true", help="Roll back DB updates after testing")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db, timeout=60.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")

    targets = find_missing_form13_targets(conn, min_expense=args.min_expense, limit=args.limit)
    if args.uids.strip():
        allow_uids = {int(tok.strip()) for tok in args.uids.split(",") if tok.strip()}
        targets = [t for t in targets if int(t["report_uid"]) in allow_uids]
    print(f"[F13_RECOVER] targets={len(targets)} min_expense={args.min_expense} device={args.device} dry_run={args.dry_run}", flush=True)

    ocr_engine: Optional[NdlOcrEngine] = None
    if not args.text_only and targets:
        ocr_engine = NdlOcrEngine(device=args.device, ov_cache_dir=args.ov_cache_dir)

    t0 = time.time()
    recovered = 0
    batch_pending = 0
    in_tx = False
    scanned_in_tx = 0
    try:
        for idx, tgt in enumerate(targets, 1):
            uid = int(tgt["report_uid"])
            if not in_tx:
                conn.execute("BEGIN IMMEDIATE")
                in_tx = True
                scanned_in_tx = 0
            scanned_in_tx += 1
            res = recover_report_form13(
                conn,
                uid,
                ocr_engine=ocr_engine,
                max_candidates_per_pdf=args.max_candidates,
            )
            if res.get("recovered"):
                recovered += 1
                batch_pending += 1
            if not args.dry_run:
                if batch_pending >= max(1, args.commit_batch_size) or scanned_in_tx >= 25:
                    conn.execute("COMMIT")
                    in_tx = False
                    batch_pending = 0
                    scanned_in_tx = 0
            else:
                if scanned_in_tx >= 25:
                    conn.execute("ROLLBACK")
                    in_tx = False
                    batch_pending = 0
                    scanned_in_tx = 0
            if idx % 10 == 0 or idx == len(targets):
                el = time.time() - t0
                rate = idx / max(el, 0.01)
                eta = (len(targets) - idx) / max(rate, 0.001)
                print(
                    f"[F13_RECOVER] {idx}/{len(targets)} ({idx*100.0/max(len(targets),1):.1f}%) "
                    f"recovered={recovered} elapsed={el:.1f}s eta={eta:.1f}s",
                    flush=True,
                )
        if in_tx:
            conn.execute("ROLLBACK" if args.dry_run else "COMMIT")
    finally:
        conn.close()

    print(f"[F13_RECOVER] DONE recovered={recovered}/{len(targets)} elapsed={time.time()-t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
