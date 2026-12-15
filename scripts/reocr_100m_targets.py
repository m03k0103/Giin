# -*- coding: utf-8 -*-
"""Targeted summary-page Dual-Pass Re-OCR (OpenVINO NPU) for 100M-1B discrepancy reports.

Processes ONLY the narrow summary pages (form_02, form_13, and outlier form_06) of
reports whose |income_current_year - inc_bd| + |total_expense - exp_bd| falls in
[100M, 1B). Applies:
  - Pass A: OpenCV table cell OCR with 4px interior-ink blank-cell filtering (`trim_cell_border=True`).
  - Pass B: Full-page DEIM text-line detection clustered into horizontal rows by Y-coordinate.
Each candidate is gated by a non-regressive SAVEPOINT and committed in 50-report batches.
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
    _insert_summary2_row,
    _reconcile_report_cross_forms,
    sanitize_form02_impossible_amounts,
)
from pipeline.extractor import (  # noqa: E402
    NdlOcrEngine,
    _looks_like_usable_text,
    detect_table_cells,
    extract_structured_form_page,
)
from pipeline.forms import (  # noqa: E402
    detect_form_number,
    extract_row_amount_candidates,
    join_split_amount_cells,
    parse_son13_expense_summary_structured,
    parse_son2_summary_structured,
    reconcile_son13_with_summary2,
)
from pipeline.io_utils import utc_now_iso  # noqa: E402
from pipeline.paths import get_default_base_db, get_private_data_dir  # noqa: E402
from scripts.recover_missing_form13 import recover_report_form13  # noqa: E402

DEFAULT_BASE_DB = str(get_default_base_db())
DEFAULT_PUBLIC_DB = os.path.join(BASE_DIR, "data", "political_funds_public.db")

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_deim_row_grid(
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


def render_page_bgr(file_path: str, page_no: int, dpi: int = 300) -> Optional[np.ndarray]:
    """Render a 1-indexed PDF page to BGR ndarray at the requested DPI."""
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


def compute_effective_summary_diff(conn: sqlite3.Connection, report_uid: int) -> Dict[str, Any]:
    """Compute effective discrepancy |ic - inc_bd| + |te - exp_bd| respecting manual_verified core5."""
    f2 = conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f13 = conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    cr = None
    try:
        cr = conn.execute(
            "SELECT verified_status, income_current_year, total_expense FROM core_reports WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
    except sqlite3.OperationalError:
        cr = None

    is_manual = bool(cr is not None and cr["verified_status"] == "manual_verified")
    f2_d = dict(f2) if f2 is not None else {}
    f13_d = dict(f13) if f13 is not None else {}

    if is_manual and cr is not None:
        ic = int(cr["income_current_year"] or 0)
        te = int(cr["total_expense"] or 0)
    else:
        ic = int(f2_d.get("income_current_year") or 0)
        te = (
            int(f2_d["total_expense"])
            if f2_d.get("total_expense") is not None
            else int(f13_d.get("expense_grand_total") or 0)
        )

    inc_bd = sum(
        int(f2_d.get(k) or 0)
        for k in (
            "dues_amount",
            "donation_individual",
            "donation_corp",
            "donation_political_org",
            "donation_anonymous",
            "business_income_total",
            "loan_income_total",
            "grant_income_total",
            "other_income_total",
        )
    )
    ord_exp = f13_d.get("ordinary_expense_total")
    if ord_exp is None:
        ord_exp = f2_d.get("ordinary_expense_total")
    pol_exp = f13_d.get("political_expense_total")
    if pol_exp is None:
        pol_exp = f2_d.get("political_expense_total")
    exp_bd = int(ord_exp or 0) + int(pol_exp or 0)

    idiff = abs(ic - inc_bd)
    ediff = abs(te - exp_bd)
    return {
        "total_diff": idiff + ediff,
        "inc_diff": idiff,
        "exp_diff": ediff,
        "ic": ic,
        "inc_bd": inc_bd,
        "te": te,
        "exp_bd": exp_bd,
        "is_manual": is_manual,
        "f2": f2_d if f2 is not None else None,
        "f13": f13_d if f13 is not None else None,
    }


def load_target_uids(
    base_conn: sqlite3.Connection,
    public_db_path: str,
    explicit_uids: Optional[Sequence[int]] = None,
    min_diff: int = 100_000_000,
    max_diff: int = 1_000_000_000,
    zero_denom_only: bool = False,
) -> List[int]:
    """Select target report_uids currently falling in [min_diff, max_diff) or zero-denominator state."""
    if explicit_uids:
        return sorted({int(u) for u in explicit_uids})

    candidates: List[int] = []
    if os.path.exists(public_db_path):
        pconn = sqlite3.connect(public_db_path, timeout=30.0)
        pconn.row_factory = sqlite3.Row
        try:
            rows = pconn.execute(
                """
                SELECT r.report_uid,
                       COALESCE(r.income_current_year, 0) AS ic,
                       (COALESCE(r.dues_amount,0)+COALESCE(r.donation_individual,0)+COALESCE(r.donation_corp,0)
                        +COALESCE(r.donation_political_org,0)+COALESCE(r.donation_anonymous,0)
                        +COALESCE(r.business_income_total,0)+COALESCE(r.loan_income_total,0)
                        +COALESCE(r.grant_income_total,0)+COALESCE(r.other_income_total,0)) AS inc_bd,
                       COALESCE(r.total_expense, 0) AS te,
                       (COALESCE(r.ordinary_expense_total,0)+COALESCE(r.political_expense_total,0)) AS exp_bd
                  FROM reports r
                """
            ).fetchall()
            for r in rows:
                ic = int(r["ic"])
                ib = int(r["inc_bd"])
                te = int(r["te"])
                eb = int(r["exp_bd"])
                if zero_denom_only:
                    if (ic == 0 and ib > 0) or (te == 0 and eb > 0):
                        candidates.append(int(r["report_uid"]))
                else:
                    td = abs(ic - ib) + abs(te - eb)
                    if min_diff <= td < max_diff:
                        candidates.append(int(r["report_uid"]))
        finally:
            pconn.close()

    # Keep only reports still needing repair in base.db effective metrics
    still_needed: List[int] = []
    for uid in candidates:
        st = compute_effective_summary_diff(base_conn, uid)
        if zero_denom_only:
            eff_te = st["te"]
            if eff_te == 0 and st["f13"] and st["f13"].get("expense_grand_total"):
                eff_te = int(st["f13"]["expense_grand_total"] or 0)
            if (st["ic"] == 0 and st["inc_bd"] > 0) or (eff_te == 0 and st["exp_bd"] > 0):
                still_needed.append(uid)
        elif st["total_diff"] >= min_diff:
            still_needed.append(uid)
    return sorted(still_needed, key=lambda u: compute_effective_summary_diff(base_conn, u)["total_diff"], reverse=True)


def _merge_preserve_existing_f2(data: Dict[str, Any], old_f2: Optional[Dict[str, Any]], is_manual: bool) -> Dict[str, Any]:
    """Fill NULL fields in candidate f2 from old_f2 when safe, and keep manual_verified core5 intact."""
    merged = dict(data)
    if old_f2:
        if is_manual:
            for k in ("total_income", "carry_over_prev", "income_current_year", "total_expense", "carry_over_next"):
                if old_f2.get(k) is not None:
                    merged[k] = old_f2[k]
        # Preserve already-known sub-income items missing from a single-page pass if they appear plausible
        ic_ref = merged.get("income_current_year")
        for k in ("business_income_total", "loan_income_total", "grant_income_total", "other_income_total"):
            if merged.get(k) is None and old_f2.get(k) is not None:
                ov = int(old_f2[k])
                if ic_ref is None or 0 <= ov <= max(int(ic_ref), 0):
                    merged[k] = ov
    return merged


def _ensure_page_job(conn: sqlite3.Connection, file_id: int, page_no: int, form_no: int, now: str) -> int:
    pj = conn.execute("SELECT job_id, form_no FROM page_jobs WHERE file_id = ? AND page_no = ?", (file_id, page_no)).fetchone()
    if pj is not None:
        if pj["form_no"] in (None, 0):
            conn.execute("UPDATE page_jobs SET form_no = ?, updated_at = ? WHERE job_id = ?", (form_no, now, int(pj["job_id"])))
        return int(pj["job_id"])
    conn.execute(
        """
        INSERT INTO page_jobs(file_id, page_no, form_no, layout_variant, status, retry_count, needs_review, updated_at)
        VALUES (?, ?, ?, 'standard', 'done', 0, 0, ?)
        """,
        (file_id, page_no, form_no, now),
    )
    return int(
        conn.execute("SELECT job_id FROM page_jobs WHERE file_id = ? AND page_no = ?", (file_id, page_no)).fetchone()["job_id"]
    )


def _is_son2_header_text(page_no: int, txt: str) -> bool:
    fno, _ = detect_form_number(page_no, None, txt or "", ocr_engine=None)
    if fno == 2:
        return True
    comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", txt or ""))
    return "収支の総括表" in comp or ("収入総額" in comp and "支出総額" in comp)


def _extract_son6_total_from_img(img_bgr: np.ndarray, ocr_engine: Any) -> Optional[int]:
    """Detect and sum total amount on a (その6) その他の収入 summary page."""
    cells_grid = detect_table_cells(img_bgr)
    rows_text: List[List[str]] = []
    if cells_grid:
        cell_fn = getattr(ocr_engine, "recognize_cell", ocr_engine.recognize_region)
        for rboxes in cells_grid:
            r_vals: List[str] = []
            for (x1, y1, x2, y2) in rboxes:
                crop = img_bgr[y1:y2, x1:x2]
                txt, _ = cell_fn(crop)
                r_vals.append(txt.strip())
            if any(r_vals):
                rows_text.append(r_vals)
    grid_b, _ = build_deim_row_grid(img_bgr, ocr_engine)
    rows_text_b = [[c[0] for c in r] for r in grid_b]

    for rt_rows in (rows_text, rows_text_b):
        joined = re.sub(r"\s+", "", unicodedata.normalize("NFKC", " ".join(c for r in rt_rows for c in r)))
        if "その他の収入" not in joined and "その6" not in joined and "1件10万円未満" not in joined:
            continue
        for r in reversed(rt_rows):
            comp0 = re.sub(r"\s+", "", unicodedata.normalize("NFKC", r[0] if r else ""))
            if "合計" in comp0 or comp0 == "計":
                amt = join_split_amount_cells(r[1:], allow_zero=True)
                if amt is not None and amt < 100_000_000:
                    return int(amt)
                cands = extract_row_amount_candidates(r[1:], allow_zero=True)
                for c in cands:
                    if 0 <= c < 100_000_000:
                        return int(c)
    return None


def _f2_identities_hold(f2_dict: Optional[Dict[str, Any]]) -> bool:
    """Return True if all 5 core summary fields exist and satisfy exact accounting identities."""
    if not f2_dict:
        return False
    keys = ("carry_over_prev", "income_current_year", "total_income", "total_expense", "carry_over_next")
    if any(f2_dict.get(k) is None for k in keys):
        return False
    prev = int(f2_dict["carry_over_prev"])
    ic = int(f2_dict["income_current_year"])
    ti = int(f2_dict["total_income"])
    te = int(f2_dict["total_expense"])
    nxt = int(f2_dict["carry_over_next"])
    return (
        0 < ti < 50_000_000_000
        and prev >= 0
        and ic >= 0
        and te >= 0
        and nxt >= 0
        and (prev + ic == ti)
        and (ti - te == nxt)
    )


def _try_apply_form02_candidate(
    conn: sqlite3.Connection,
    uid: int,
    file_id: int,
    page_no: int,
    data: Dict[str, Any],
    base_state: Dict[str, Any],
    allow_zero_denom_identity: bool = False,
) -> bool:
    """Test a candidate form_02 dict inside a SAVEPOINT; commit only if discrepancy drops or zero-denom resolves safely."""
    if not isinstance(data, dict):
        return False
    old_f2 = base_state["f2"]
    old_ic = base_state["ic"]
    old_te = base_state["te"]
    merged = _merge_preserve_existing_f2(data, old_f2, base_state["is_manual"])

    # Protect non-zero core5 from being replaced by all-zero unless old_diff was an obvious >100M empty-box artifact
    new_ic_raw = merged.get("income_current_year")
    if old_ic > 0 and (new_ic_raw is None or new_ic_raw == 0) and old_f2 is not None and not base_state["is_manual"]:
        if old_ic < 100_000_000 and old_te < 100_000_000:
            return False

    now = utc_now_iso()
    conn.execute("SAVEPOINT sp_f02_reocr")
    try:
        job_id = int(old_f2["job_id"]) if (old_f2 and old_f2.get("job_id")) else _ensure_page_job(conn, file_id, page_no, 2, now)
        layout = str((old_f2 or {}).get("layout_variant") or "standard")
        use_f2_page = int(old_f2["page_no"]) if (old_f2 and old_f2.get("page_no")) else page_no
        _insert_summary2_row(conn, uid, file_id, job_id, use_f2_page, layout, merged, now)
        sanitize_form02_impossible_amounts(conn, uid)
        _reconcile_report_cross_forms(conn, uid)
        sanitize_form02_impossible_amounts(conn, uid)
        new_state = compute_effective_summary_diff(conn, uid)
        old_zi = base_state["ic"] == 0 and base_state["inc_bd"] > 0
        old_ze = base_state["te"] == 0 and base_state["exp_bd"] > 0
        new_zi = new_state["ic"] == 0 and new_state["inc_bd"] > 0
        new_ze = new_state["te"] == 0 and new_state["exp_bd"] > 0
        no_new_zero = (not new_zi or old_zi) and (not new_ze or old_ze)
        accepted = (new_state["total_diff"] < base_state["total_diff"]) and no_new_zero
        if not accepted and allow_zero_denom_identity:
            resolved = (old_zi and not new_zi) or (old_ze and not new_ze)
            no_corrupt_ic = base_state["ic"] == 0 or new_state["ic"] == base_state["ic"]
            no_corrupt_te = base_state["te"] == 0 or new_state["te"] == base_state["te"]
            if (
                resolved
                and no_new_zero
                and no_corrupt_ic
                and no_corrupt_te
                and new_state["total_diff"] < 100_000_000
                and _f2_identities_hold(new_state["f2"])
            ):
                accepted = True
        if accepted:
            conn.execute("RELEASE SAVEPOINT sp_f02_reocr")
            return True
        conn.execute("ROLLBACK TO SAVEPOINT sp_f02_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f02_reocr")
        return False
    except sqlite3.OperationalError:
        conn.execute("ROLLBACK TO SAVEPOINT sp_f02_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f02_reocr")
        raise
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_f02_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f02_reocr")
        return False


def _try_apply_form13_candidate(
    conn: sqlite3.Connection,
    uid: int,
    file_id: int,
    page_no: int,
    data: Dict[str, Any],
    base_state: Dict[str, Any],
) -> bool:
    """Test a candidate form_13 dict inside a SAVEPOINT; commit only if discrepancy strictly drops."""
    if not isinstance(data, dict):
        return False
    if data.get("ordinary_expense_total") is None and data.get("political_expense_total") is None and data.get("expense_grand_total") is None:
        return False
    f2_cur = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid = ?", (uid,)).fetchone()
    f2_te = int(f2_cur["total_expense"]) if (f2_cur is not None and f2_cur["total_expense"] is not None) else base_state["te"]
    cand = dict(data)
    reconcile_son13_with_summary2(cand, f2_te if f2_te > 0 else None, cand.get("_cands"))

    now = utc_now_iso()
    old_f13 = base_state["f13"]
    conn.execute("SAVEPOINT sp_f13_reocr")
    try:
        job_id = int(old_f13["job_id"]) if (old_f13 and old_f13.get("job_id")) else _ensure_page_job(conn, file_id, page_no, 13, now)
        use_page = int(old_f13["page_no"]) if (old_f13 and old_f13.get("page_no")) else page_no
        _insert_expense_summary13_row(conn, uid, file_id, job_id, use_page, cand, now)
        sanitize_form02_impossible_amounts(conn, uid)
        _reconcile_report_cross_forms(conn, uid)
        sanitize_form02_impossible_amounts(conn, uid)
        new_state = compute_effective_summary_diff(conn, uid)
        if new_state["total_diff"] < base_state["total_diff"]:
            conn.execute("RELEASE SAVEPOINT sp_f13_reocr")
            return True
        conn.execute("ROLLBACK TO SAVEPOINT sp_f13_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f13_reocr")
        return False
    except sqlite3.OperationalError:
        conn.execute("ROLLBACK TO SAVEPOINT sp_f13_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f13_reocr")
        raise
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_f13_reocr")
        conn.execute("RELEASE SAVEPOINT sp_f13_reocr")
        return False


def reocr_single_report(
    conn: sqlite3.Connection,
    uid: int,
    ocr_engine: Any,
    form02_only: bool = False,
    allow_zero_denom_identity: bool = False,
) -> Dict[str, Any]:
    """Run targeted Dual-Pass summary re-OCR for a single report_uid."""
    start_state = compute_effective_summary_diff(conn, uid)
    old_diff = start_state["total_diff"]
    if old_diff == 0 or (form02_only and start_state["is_manual"]):
        return {"uid": uid, "improved": False, "old_diff": old_diff, "new_diff": old_diff, "methods": []}

    pfs = conn.execute("SELECT file_id, file_path, total_pages FROM pdf_files WHERE report_uid = ? ORDER BY file_id", (uid,)).fetchall()
    if not pfs:
        return {"uid": uid, "improved": False, "old_diff": old_diff, "new_diff": old_diff, "methods": []}

    methods: List[str] = []
    cur_state = start_state

    # 1) Missing/incomplete form_13 recovery via narrow candidate pages first
    if not form02_only and (
        cur_state["f13"] is None
        or (cur_state["f13"].get("ordinary_expense_total") is None and cur_state["f13"].get("political_expense_total") is None)
    ):
        rec13 = recover_report_form13(conn, uid, ocr_engine, max_candidates_per_pdf=15)
        if rec13.get("recovered"):
            methods.append(f"f13_recover_p{rec13.get('page_no')}")
            cur_state = compute_effective_summary_diff(conn, uid)

    # Pick primary summary PDF (first PDF containing form_02, else first PDF)
    primary_pf = pfs[0]
    if cur_state["f2"] and cur_state["f2"].get("file_id"):
        for pf in pfs:
            if int(pf["file_id"]) == int(cur_state["f2"]["file_id"]):
                primary_pf = pf
                break
    f2_fid = int(primary_pf["file_id"])
    f2_path = str(primary_pf["file_path"] or "")

    # 2) Re-OCR missing or mismatching form_02
    need_f2 = (
        cur_state["f2"] is None
        or cur_state["inc_diff"] > 0
        or (cur_state["exp_diff"] > 0 and (cur_state["f13"] is None or (form02_only and cur_state["te"] == 0)))
    )
    if f2_path and os.path.exists(f2_path) and need_f2:
        doc = pdfium.PdfDocument(f2_path)
        n_pages = len(doc)
        doc.close()

        f2_cand_pages: List[int] = []
        if cur_state["f2"] is not None and cur_state["f2"].get("page_no"):
            p0 = int(cur_state["f2"]["page_no"])
            probe_seq = (p0,) if form02_only else (p0, p0 + 1, p0 - 1)
            for p in probe_seq:
                if 1 <= p <= n_pages and p not in f2_cand_pages:
                    f2_cand_pages.append(p)
        else:
            max_probe = 5 if form02_only else 8
            for p in range(2, min(n_pages + 1, max_probe)):
                f2_cand_pages.append(p)

        # If f2 is missing, filter candidate pages by header first (strictly 1 page in form02_only mode)
        if cur_state["f2"] is None:
            confirmed_f2: List[int] = []
            for p in f2_cand_pages:
                ptxt = ""
                try:
                    with pdfplumber.open(f2_path) as pdoc:
                        ptxt = pdoc.pages[p - 1].extract_text() or ""
                except Exception:
                    ptxt = ""
                if _looks_like_usable_text(ptxt):
                    if _is_son2_header_text(p, ptxt):
                        confirmed_f2.append(p)
                        if form02_only:
                            break
                else:
                    img_b = render_page_bgr(f2_path, p, dpi=180)
                    if img_b is not None:
                        ih, iw = img_b.shape[:2]
                        btxt, _ = ocr_engine.recognize_region(img_b[0 : max(48, int(ih * 0.25)), 0:iw])
                        if _is_son2_header_text(p, btxt):
                            confirmed_f2.append(p)
                            if form02_only:
                                break
            f2_cand_pages = confirmed_f2 or ([2] if n_pages >= 2 else [])
            if form02_only and len(f2_cand_pages) > 1:
                f2_cand_pages = f2_cand_pages[:1]

        # Evaluate Pass A (trim_cell_border=True) & Pass B (DEIM row grid) on candidate pages
        for pno in f2_cand_pages:
            # Skip p0+1 if p0 already resolved diff to 0, or verify header if cur_state['f2'] existed and pno != p0
            if cur_state["f2"] is not None and pno != int(cur_state["f2"].get("page_no") or pno):
                # Only probe adjacent page if it still looks like その2
                img_hdr = render_page_bgr(f2_path, pno, dpi=180)
                if img_hdr is None:
                    continue
                ih, iw = img_hdr.shape[:2]
                btxt, _ = ocr_engine.recognize_region(img_hdr[0 : max(48, int(ih * 0.28)), 0:iw])
                if not _is_son2_header_text(pno, btxt) and "収入項目別金額の内訳" not in re.sub(r"\s+", "", btxt):
                    continue

            # Pass A
            res_a = extract_structured_form_page(f2_path, pno, form_no=2, ocr_engine=ocr_engine, dpi=300, trim_cell_border=True)
            data_a = res_a.get("data")
            pass_a_ok = False
            if isinstance(data_a, dict) and _try_apply_form02_candidate(
                conn, uid, f2_fid, pno, data_a, cur_state, allow_zero_denom_identity=allow_zero_denom_identity
            ):
                methods.append(f"f02_passA_p{pno}")
                cur_state = compute_effective_summary_diff(conn, uid)
                pass_a_ok = True

            # Skip Pass B in form02_only fast mode if Pass A already cleared zero-denom cleanly with exact identity
            skip_pass_b = False
            if form02_only and pass_a_ok:
                still_zi = cur_state["ic"] == 0 and cur_state["inc_bd"] > 0
                still_ze = cur_state["te"] == 0 and cur_state["exp_bd"] > 0
                if (not still_zi and not still_ze) and (cur_state["total_diff"] == 0 or _f2_identities_hold(cur_state["f2"])):
                    skip_pass_b = True

            # Pass B
            if not skip_pass_b:
                img_full = render_page_bgr(f2_path, pno, dpi=300)
                if img_full is not None:
                    grid_b, txt_b = build_deim_row_grid(img_full, ocr_engine)
                    if grid_b:
                        data_b = parse_son2_summary_structured(grid_b, fallback_text=txt_b)
                        if _try_apply_form02_candidate(
                            conn, uid, f2_fid, pno, data_b, cur_state, allow_zero_denom_identity=allow_zero_denom_identity
                        ):
                            methods.append(f"f02_passB_p{pno}")
                            cur_state = compute_effective_summary_diff(conn, uid)
            if cur_state["inc_diff"] == 0 and (not form02_only or cur_state["exp_diff"] == 0):
                break

        # 2b) If other_income_total >= 100M while eff_ic < 100M (like UID=9521), scan その6 pages
        f2_now = cur_state["f2"]
        if (
            not form02_only
            and f2_now is not None
            and f2_now.get("other_income_total") is not None
            and int(f2_now["other_income_total"]) >= 100_000_000
            and cur_state["ic"] < 100_000_000
        ):
            p_start = int(f2_now.get("page_no") or 2) + 1
            for pno in range(p_start, min(n_pages + 1, p_start + 6)):
                img_s6 = render_page_bgr(f2_path, pno, dpi=300)
                if img_s6 is None:
                    continue
                s6_tot = _extract_son6_total_from_img(img_s6, ocr_engine)
                if s6_tot is not None:
                    conn.execute("SAVEPOINT sp_s6")
                    try:
                        conn.execute("UPDATE form_02_summary SET other_income_total = ? WHERE report_uid = ?", (int(s6_tot), uid))
                        _reconcile_report_cross_forms(conn, uid)
                        sanitize_form02_impossible_amounts(conn, uid)
                        new_st = compute_effective_summary_diff(conn, uid)
                        if new_st["total_diff"] < cur_state["total_diff"]:
                            conn.execute("RELEASE SAVEPOINT sp_s6")
                            methods.append(f"f06_p{pno}={s6_tot}")
                            cur_state = new_st
                            break
                        conn.execute("ROLLBACK TO SAVEPOINT sp_s6")
                        conn.execute("RELEASE SAVEPOINT sp_s6")
                    except Exception:
                        conn.execute("ROLLBACK TO SAVEPOINT sp_s6")
                        conn.execute("RELEASE SAVEPOINT sp_s6")

    # 3) Re-OCR existing broken form_13 page(s) when exp_diff > 0
    if not form02_only and cur_state["f13"] is not None and cur_state["exp_diff"] > 0:
        f13_fid = int(cur_state["f13"].get("file_id") or f2_fid)
        f13_path = f2_path
        for pf in pfs:
            if int(pf["file_id"]) == f13_fid:
                f13_path = str(pf["file_path"] or "")
                break
        if f13_path and os.path.exists(f13_path) and cur_state["f13"].get("page_no"):
            p13 = int(cur_state["f13"]["page_no"])
            # Pass A (trim_cell_border=True)
            res_13a = extract_structured_form_page(f13_path, p13, form_no=13, ocr_engine=ocr_engine, dpi=300, trim_cell_border=True)
            data_13a = res_13a.get("data")
            if isinstance(data_13a, dict) and _try_apply_form13_candidate(conn, uid, f13_fid, p13, data_13a, cur_state):
                methods.append(f"f13_passA_p{p13}")
                cur_state = compute_effective_summary_diff(conn, uid)

            # Pass B (DEIM row grid)
            if cur_state["exp_diff"] > 0:
                img_13 = render_page_bgr(f13_path, p13, dpi=300)
                if img_13 is not None:
                    grid_13b, txt_13b = build_deim_row_grid(img_13, ocr_engine)
                    if grid_13b:
                        data_13b = parse_son13_expense_summary_structured(grid_13b, fallback_text=txt_13b)
                        if _try_apply_form13_candidate(conn, uid, f13_fid, p13, data_13b, cur_state):
                            methods.append(f"f13_passB_p{p13}")
                            cur_state = compute_effective_summary_diff(conn, uid)

    new_diff = cur_state["total_diff"]
    return {
        "uid": uid,
        "improved": bool(methods) or (new_diff < old_diff),
        "old_diff": old_diff,
        "new_diff": new_diff,
        "methods": methods,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Targeted summary-page Dual-Pass Re-OCR for 100M-1B discrepancy reports.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--public-db", default=DEFAULT_PUBLIC_DB, help="Path to public.db for initial target discovery")
    parser.add_argument("--uids", default="", help="Optional comma-separated explicit report_uids")
    parser.add_argument("--min-diff", type=int, default=100_000_000, help="Minimum discrepancy (default 100,000,000)")
    parser.add_argument("--max-diff", type=int, default=1_000_000_000, help="Maximum exclusive discrepancy (default 1,000,000,000)")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on target count")
    parser.add_argument("--device", default="auto", choices=["auto", "npu", "gpu", "cpu"], help="OCR device")
    parser.add_argument("--ov-cache-dir", default=str(get_private_data_dir() / "ov_cache"), help="OpenVINO cache dir")
    parser.add_argument("--commit-batch-size", type=int, default=50, help="Commit every N reports (default 50)")
    parser.add_argument("--zero-denom-only", action="store_true", help="Select reports where ic=0 & inc_bd>0 or te=0 & exp_bd>0")
    parser.add_argument("--form02-only", action="store_true", help="Strictly re-OCR only 1 form_02 page per report")
    parser.add_argument("--dry-run", action="store_true", help="Roll back DB changes without committing")
    args = parser.parse_args()

    explicit = [int(x.strip()) for x in args.uids.split(",") if x.strip()] if args.uids else None
    conn = sqlite3.connect(args.db, timeout=60.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=60000;")

    targets = load_target_uids(
        conn,
        args.public_db,
        explicit_uids=explicit,
        min_diff=args.min_diff,
        max_diff=args.max_diff,
        zero_denom_only=args.zero_denom_only,
    )
    if args.limit > 0:
        targets = targets[: args.limit]
    print(
        f"[INIT] targets={len(targets)} device={args.device} zero_denom={args.zero_denom_only} "
        f"form02_only={args.form02_only} dry_run={args.dry_run}",
        flush=True,
    )
    if not targets:
        conn.close()
        return 0

    ocr_engine = NdlOcrEngine(device=args.device, ov_cache_dir=args.ov_cache_dir)
    t0 = time.monotonic()
    improved_cnt = 0
    total_reduced = 0

    conn.execute("BEGIN")
    try:
        for idx, uid in enumerate(targets, 1):
            res = reocr_single_report(
                conn,
                uid,
                ocr_engine,
                form02_only=args.form02_only,
                allow_zero_denom_identity=args.zero_denom_only,
            )
            if res["improved"]:
                improved_cnt += 1
                total_reduced += res["old_diff"] - res["new_diff"]
                print(
                    f"[IMPROVED] {idx}/{len(targets)} UID={uid} diff: {res['old_diff']:,} -> {res['new_diff']:,} "
                    f"methods={','.join(res['methods'])}",
                    flush=True,
                )
            elif idx % 20 == 0 or idx == len(targets):
                elapsed = time.monotonic() - t0
                print(
                    f"[PROGRESS] {idx}/{len(targets)} improved={improved_cnt} elapsed={elapsed:.1f}s",
                    flush=True,
                )
            if not args.dry_run and idx % max(1, int(args.commit_batch_size)) == 0:
                conn.commit()
                conn.execute("BEGIN")

        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise

    elapsed = time.monotonic() - t0
    print(
        f"[DONE] targets={len(targets)} improved={improved_cnt} total_diff_reduced={total_reduced:,} elapsed={elapsed:.1f}s",
        flush=True,
    )
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
