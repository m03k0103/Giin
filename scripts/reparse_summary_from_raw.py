# -*- coding: utf-8 -*-
"""Non-regressive L2 re-parser for form_02_summary & form_13_expense_summary from stored raw_text."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.base_db import (
    _compute_income_form_total,
    _reconcile_report_cross_forms,
    repair_and_sanitize_detail_outliers,
    repair_income_detail_forms_from_raw,
    sanitize_form02_impossible_amounts,
    validate_form02_consistency,
    validate_form13_consistency,
)
from pipeline.org_matching import (
    _load_seijishikin_overrides_map,
    _strip_benchmark_suffix_filename,
)
from pipeline.forms import (
    parse_son13_expense_summary_structured,
    parse_son2_summary_structured,
    reconcile_son13_with_summary2,
)

DEFAULT_BASE_DB = os.path.join(BASE_DIR, "data", "private", "phase1_r7_refresh", "base.db")

INCOME_BD_COLS: Tuple[str, ...] = (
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

F2_PARSE_COLS: Tuple[str, ...] = (
    "total_income",
    "carry_over_prev",
    "income_current_year",
    "total_expense",
    "carry_over_next",
    "dues_amount",
    "dues_member_count",
    "donation_individual",
    "donation_specified",
    "donation_corp",
    "donation_political_org",
    "donation_subtotal",
    "donation_mediated",
    "donation_anonymous",
    "donation_total",
    "business_income_total",
    "specified_party_income",
    "loan_income_total",
    "grant_income_total",
    "other_income_total",
    "ordinary_expense_total",
    "exp_personnel",
    "exp_utility",
    "exp_supplies",
    "exp_office",
    "political_expense_total",
    "exp_org_activity",
    "exp_election",
    "exp_business_total",
    "exp_business_media",
    "exp_business_pr",
    "exp_business_party",
    "exp_business_other",
    "exp_research",
    "exp_grants",
    "exp_other",
)

F13_PARSE_COLS: Tuple[str, ...] = (
    "ordinary_expense_total",
    "exp_personnel",
    "exp_utility",
    "exp_supplies",
    "exp_office",
    "political_expense_total",
    "exp_org_activity",
    "exp_election",
    "exp_business_total",
    "exp_business_media",
    "exp_business_pr",
    "exp_business_party",
    "exp_business_other",
    "exp_research",
    "exp_grants",
    "exp_other",
    "expense_grand_total",
)


def _raw_text_to_grid(raw_text: str) -> List[List[Tuple[str, float]]]:
    grid: List[List[Tuple[str, float]]] = []
    for ln in (raw_text or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        cells = [(part.strip(), 0.9) for part in s.split(" | ") if part.strip()]
        if cells:
            grid.append(cells)
    return grid


def _compute_report_score(conn: sqlite3.Connection, report_uid: int) -> Tuple[int, int, int, int]:
    """Return (total_diff, inc_diff, exp_diff, outlier_cnt) matching core_reports/FundMesh."""
    vs = conn.execute(
        """
        SELECT income_current_year, total_expense, ordinary_expense_total, political_expense_total
          FROM v_base_report_summary
         WHERE report_uid = ?
        """,
        (report_uid,),
    ).fetchone()
    f2 = conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    br = conn.execute("SELECT report_group_key FROM base_reports WHERE report_uid = ?", (report_uid,)).fetchone()
    pref_code = str(br["report_group_key"]).split("|")[1] if (br is not None and br["report_group_key"] and "|" in str(br["report_group_key"])) else "00"
    is_pref = (pref_code != "00")
    if vs is None:
        return (0, 0, 0, 0)
    inc_curr = int(vs["income_current_year"] or 0)
    inc_bd = sum(int(f2[c] or 0) for c in INCOME_BD_COLS) if f2 is not None else 0
    exp_tot = int(vs["total_expense"] or 0)
    exp_bd = int(vs["ordinary_expense_total"] or 0) + int(vs["political_expense_total"] or 0)
    inc_diff = abs(inc_curr - inc_bd)
    exp_diff = abs(exp_tot - exp_bd)

    ti_v = f2["total_income"] if f2 is not None else None
    cp_v = f2["carry_over_prev"] if f2 is not None else None
    ic_v = f2["income_current_year"] if f2 is not None else None
    et_v = f2["total_expense"] if f2 is not None else None
    cn_v = f2["carry_over_next"] if f2 is not None else None
    id_ok = (
        ti_v is not None and cp_v is not None and ic_v is not None and et_v is not None and cn_v is not None
        and int(ti_v) >= 0 and int(cp_v) >= 0 and int(ic_v) >= 0 and int(et_v) >= 0 and int(cn_v) >= 0
        and (int(cp_v) + int(ic_v) == int(ti_v))
        and (int(ti_v) - int(et_v) == int(cn_v))
    )

    outlier_cnt = 0
    threshold = 500_000_000 if (is_pref and not id_ok) else 10_000_000_000
    f2_exp_sub_cols = (
        "exp_personnel", "exp_utility", "exp_supplies", "exp_office",
        "exp_org_activity", "exp_election", "exp_business_total", "exp_business_media",
        "exp_business_pr", "exp_business_party", "exp_business_other", "exp_research",
        "exp_grants", "exp_other",
    )
    if f2 is not None:
        for c in INCOME_BD_COLS + ("income_current_year", "total_expense", "total_income", "carry_over_prev", "carry_over_next", "donation_specified", "donation_mediated"):
            v = f2[c]
            if v is not None and int(v) >= threshold:
                outlier_cnt += 1
        for c in f2_exp_sub_cols:
            v = f2[c]
            if v is not None and ((int(v) >= 10_000_000_000 and (exp_tot <= 0 or int(v) > exp_tot)) or (is_pref and exp_tot < 500_000_000 and int(v) >= 500_000_000)):
                outlier_cnt += 1
    f13_r = conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f13_r is not None:
        for c in ("ordinary_expense_total", "political_expense_total", "expense_grand_total") + f2_exp_sub_cols:
            v = f13_r[c]
            if v is not None and ((int(v) >= 10_000_000_000 and (exp_tot <= 0 or int(v) > exp_tot)) or (is_pref and exp_tot < 500_000_000 and int(v) >= 500_000_000)):
                outlier_cnt += 1
    for c in ("ordinary_expense_total", "political_expense_total", "total_expense"):
        v = vs[c]
        if v is not None and int(v) >= threshold:
            outlier_cnt += 1
    det_inc_cap = f2["income_current_year"] if f2 is not None else None
    det_exp_cap = f2["total_expense"] if f2 is not None else None
    if det_exp_cap is None:
        det_exp_cap = vs["total_expense"]
    for tbl_d, is_inc_d in (
        ("form_03_business_income", True),
        ("form_04_loans", True),
        ("form_05_grant_income", True),
        ("form_06_other_income", True),
        ("form_07_donations", True),
        ("form_11_party_payments", True),
        ("form_12_party_mediation", True),
        ("form_14_ordinary_expenses", False),
        ("form_15_political_expenses", False),
        ("form_16_grants_detail", False),
    ):
        cap_d = det_inc_cap if is_inc_d else det_exp_cap
        cnt_d = conn.execute(
            f"""
            SELECT COUNT(*) FROM {tbl_d}
             WHERE report_uid = ?
               AND row_kind IN ('detail', 'other_aggregate')
               AND amount IS NOT NULL
               AND (
                   (amount >= 10000000000 AND (? IS NULL OR ? <= 0 OR amount > ?))
                   OR (? IS NOT NULL AND ? > 0 AND amount > ? AND amount >= 10000000)
                   OR (? = 1 AND (? IS NULL OR ? <= 0) AND amount >= 300000000)
               )
            """,
            (
                report_uid,
                cap_d, cap_d if cap_d is not None else 0, cap_d if cap_d is not None else 0,
                cap_d, cap_d if cap_d is not None else 0, cap_d if cap_d is not None else 0,
                1 if is_pref else 0, cap_d, cap_d if cap_d is not None else 0,
            ),
        ).fetchone()[0]
        outlier_cnt += int(cnt_d or 0)
    return (inc_diff + exp_diff, inc_diff, exp_diff, outlier_cnt)


def _is_valid_preserved_val(col: str, val: Optional[int], inc_curr: Optional[int]) -> bool:
    if val is None:
        return False
    iv = int(val)
    if iv < 0 or iv >= 100_000_000_000:
        return False
    if iv >= 10_000_000_000 and (inc_curr is None or iv > max(int(inc_curr), 0)):
        return False
    if inc_curr is not None and 0 <= int(inc_curr) < 1_000_000_000 and iv >= 1_000_000_000:
        return False
    return True


def _resolve_override_for_report(
    conn: sqlite3.Connection,
    report_uid: int,
    overrides_map: Optional[Dict[Tuple[str, str], Dict[str, Optional[int]]]],
) -> Optional[Dict[str, Optional[int]]]:
    if not overrides_map:
        return None
    br = conn.execute(
        "SELECT fiscal_year FROM base_reports WHERE report_uid = ?",
        (report_uid,),
    ).fetchone()
    norm_fy = str(br["fiscal_year"] or "R7") if br is not None else "R7"
    cand = overrides_map.get((norm_fy, f"uid:{report_uid}")) or overrides_map.get(("", f"uid:{report_uid}"))
    if cand is not None:
        return cand
    pfs = conn.execute(
        "SELECT file_path, source_pdf_url FROM pdf_files WHERE report_uid = ?",
        (report_uid,),
    ).fetchall()
    for pf in pfs:
        for raw_p in (pf["file_path"], pf["source_pdf_url"]):
            if not raw_p:
                continue
            bn = _strip_benchmark_suffix_filename(os.path.basename(str(raw_p)))
            cand = overrides_map.get((norm_fy, bn)) or overrides_map.get(("", bn))
            if cand is not None:
                return cand
    return None


def _apply_override_to_base_tables(
    conn: sqlite3.Connection,
    report_uid: int,
    ov: Dict[str, Optional[int]],
) -> bool:
    changed = False
    f2_row = conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f2_row is not None:
        upd2: Dict[str, Any] = {}
        for k, v in ov.items():
            if k in F2_PARSE_COLS and f2_row[k] != v:
                upd2[k] = v
        if upd2:
            merged2 = dict(f2_row)
            merged2.update(upd2)
            flags2 = validate_form02_consistency(merged2)
            upd2["confidence_flags"] = json.dumps(flags2, ensure_ascii=False) if flags2 else None
            set_sql = ", ".join(f"{c} = ?" for c in upd2)
            conn.execute(f"UPDATE form_02_summary SET {set_sql} WHERE report_uid = ?", list(upd2.values()) + [report_uid])
            changed = True
    f13_row = conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f13_row is not None:
        upd13: Dict[str, Any] = {}
        for k in ("ordinary_expense_total", "political_expense_total"):
            if k in ov and f13_row[k] != ov[k]:
                upd13[k] = ov[k]
        if "total_expense" in ov and ov["total_expense"] is not None and f13_row["expense_grand_total"] != ov["total_expense"]:
            upd13["expense_grand_total"] = ov["total_expense"]
        if upd13:
            merged13 = dict(f13_row)
            merged13.update(upd13)
            flags13 = validate_form13_consistency(merged13)
            upd13["confidence_flags"] = json.dumps(flags13, ensure_ascii=False) if flags13 else None
            set_sql13 = ", ".join(f"{c} = ?" for c in upd13)
            conn.execute(f"UPDATE form_13_expense_summary SET {set_sql13} WHERE report_uid = ?", list(upd13.values()) + [report_uid])
            changed = True
    return changed


def reparse_report_summary(
    conn: sqlite3.Connection,
    report_uid: int,
    overrides_map: Optional[Dict[Tuple[str, str], Dict[str, Optional[int]]]] = None,
) -> bool:
    """Re-parse form_02_summary and form_13_expense_summary from stored raw_text inside SAVEPOINT."""
    old_score, _old_i, _old_e, old_out = _compute_report_score(conn, report_uid)
    old_f2_row = conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    old_f13_row = conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if old_f2_row is None and old_f13_row is None:
        conn.execute("SAVEPOINT sp_det_only")
        acts_det = repair_and_sanitize_detail_outliers(conn, report_uid)
        if acts_det:
            conn.execute("RELEASE SAVEPOINT sp_det_only")
            return True
        conn.execute("ROLLBACK TO SAVEPOINT sp_det_only")
        conn.execute("RELEASE SAVEPOINT sp_det_only")
        return False
    old_f2 = dict(old_f2_row) if old_f2_row is not None else {}
    old_f13 = dict(old_f13_row) if old_f13_row is not None else None
    ov = _resolve_override_for_report(conn, report_uid, overrides_map)

    conn.execute("SAVEPOINT sp_reparse")
    try:
        repair_income_detail_forms_from_raw(conn, report_uid)
        raw2 = str(old_f2.get("raw_text") or "")
        s2_new: Optional[Dict[str, Any]] = None
        if old_f2_row is not None and raw2.strip():
            grid2 = _raw_text_to_grid(raw2)
            s2_new = parse_son2_summary_structured(grid2, fallback_text=raw2)
            # Only preserve old detail-backed fields if repaired detail table has no positive sum/total
            cur_inc_new = s2_new.get("income_current_year") if s2_new.get("income_current_year") is not None else old_f2.get("income_current_year")
            for k_pres, tbl_pres in (
                ("business_income_total", "form_03_business_income"),
                ("loan_income_total", "form_04_loans"),
                ("grant_income_total", "form_05_grant_income"),
                ("other_income_total", "form_06_other_income"),
            ):
                if s2_new.get(k_pres) is None and _is_valid_preserved_val(k_pres, old_f2.get(k_pres), cur_inc_new):
                    t_sum, t_has = _compute_income_form_total(conn, tbl_pres, report_uid)
                    if not t_has or t_sum == 0:
                        s2_new[k_pres] = old_f2[k_pres]
            flags2 = validate_form02_consistency(s2_new)
            set_sql2 = ", ".join(f"{c} = ?" for c in F2_PARSE_COLS) + ", confidence_flags = ?"
            vals2 = [s2_new.get(c) for c in F2_PARSE_COLS] + [
                json.dumps(flags2, ensure_ascii=False) if flags2 else None,
                report_uid,
            ]
            conn.execute(f"UPDATE form_02_summary SET {set_sql2} WHERE report_uid = ?", vals2)

        if old_f13 is not None and str(old_f13.get("raw_text") or "").strip():
            raw13 = str(old_f13["raw_text"])
            grid13 = _raw_text_to_grid(raw13)
            s13_new = parse_son13_expense_summary_structured(grid13, fallback_text=raw13)
            s2_tot_exp = s2_new.get("total_expense") if s2_new is not None else old_f2.get("total_expense")
            reconcile_son13_with_summary2(s13_new, s2_tot_exp, s13_new.get("_cands"))
            flags13 = validate_form13_consistency(s13_new)
            set_sql13 = ", ".join(f"{c} = ?" for c in F13_PARSE_COLS) + ", confidence_flags = ?"
            vals13 = [s13_new.get(c) for c in F13_PARSE_COLS] + [
                json.dumps(flags13, ensure_ascii=False) if flags13 else None,
                report_uid,
            ]
            conn.execute(f"UPDATE form_13_expense_summary SET {set_sql13} WHERE report_uid = ?", vals13)

        sanitize_form02_impossible_amounts(conn, report_uid)
        _reconcile_report_cross_forms(conn, report_uid)
        sanitize_form02_impossible_amounts(conn, report_uid)

        ov_applied = False
        if ov is not None:
            ov_applied = _apply_override_to_base_tables(conn, report_uid, ov)

        new_score, _new_i, _new_e, new_out = _compute_report_score(conn, report_uid)
        improved = (new_out < old_out) or (new_out == old_out and new_score < old_score) or ov_applied
        if improved:
            conn.execute("RELEASE SAVEPOINT sp_reparse")
            return True
        conn.execute("ROLLBACK TO SAVEPOINT sp_reparse")
        conn.execute("RELEASE SAVEPOINT sp_reparse")
        acts_s = sanitize_form02_impossible_amounts(conn, report_uid)
        acts_d = repair_and_sanitize_detail_outliers(conn, report_uid)
        acts_o = _apply_override_to_base_tables(conn, report_uid, ov) if ov is not None else False
        return bool(acts_s or acts_d or acts_o)
    except sqlite3.OperationalError:
        conn.execute("ROLLBACK TO SAVEPOINT sp_reparse")
        conn.execute("RELEASE SAVEPOINT sp_reparse")
        raise
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_reparse")
        conn.execute("RELEASE SAVEPOINT sp_reparse")
        acts_s = sanitize_form02_impossible_amounts(conn, report_uid)
        acts_d = repair_and_sanitize_detail_outliers(conn, report_uid)
        acts_o = _apply_override_to_base_tables(conn, report_uid, ov) if ov is not None else False
        return bool(acts_s or acts_d or acts_o)


def main() -> None:
    parser = argparse.ArgumentParser(description="L2 non-regressive re-parse of form_02/13 summaries from raw_text.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--all", action="store_true", help="Scan all reports instead of only mismatching/outlier ones")
    parser.add_argument("--dry-run", action="store_true", help="Roll back all changes after counting improvements")
    parser.add_argument("--commit-batch-size", type=int, default=50, help="Commit batch size (default 50)")
    parser.add_argument("--only-f2-missing", action="store_true", help="Only process reports without form_02_summary")
    parser.add_argument("--uids", default="", help="Comma-separated report_uids to target")
    args = parser.parse_args()
    uid_filter = {int(u.strip()) for u in str(args.uids or "").split(",") if u.strip().isdigit()}

    conn = sqlite3.connect(args.db, timeout=60.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")

    where_extra = "WHERE f2.report_uid IS NULL" if args.only_f2_missing else ""
    base_query = f"""
        SELECT r.report_uid,
               r.report_group_key,
               vs.income_current_year,
               vs.total_expense,
               vs.ordinary_expense_total,
               vs.political_expense_total,
               f2.dues_amount,
               f2.donation_individual,
               f2.donation_corp,
               f2.donation_political_org,
               f2.donation_anonymous,
               f2.business_income_total,
               f2.loan_income_total,
               f2.grant_income_total,
               f2.other_income_total
          FROM base_reports r
          JOIN v_base_report_summary vs ON vs.report_uid = r.report_uid
          LEFT JOIN form_02_summary f2 ON f2.report_uid = r.report_uid
         {where_extra}
         ORDER BY r.report_uid
    """
    rows = conn.execute(base_query).fetchall()
    overrides_map = _load_seijishikin_overrides_map()

    detail_outlier_uids: set[int] = set()
    for tbl_d in (
        "form_03_business_income",
        "form_04_loans",
        "form_05_grant_income",
        "form_06_other_income",
        "form_07_donations",
        "form_11_party_payments",
        "form_12_party_mediation",
        "form_14_ordinary_expenses",
        "form_15_political_expenses",
        "form_16_grants_detail",
    ):
        for (duid,) in conn.execute(
            f"SELECT DISTINCT report_uid FROM {tbl_d} WHERE row_kind IN ('detail', 'other_aggregate') AND amount >= 10000000"
        ).fetchall():
            detail_outlier_uids.add(int(duid))

    targets: List[int] = []
    before_inc_m = 0
    before_exp_m = 0
    before_either_m = 0
    for r in rows:
        uid_r = int(r["report_uid"])
        inc_c = int(r["income_current_year"] or 0)
        inc_b = sum(int(r[c] or 0) for c in INCOME_BD_COLS)
        exp_t = int(r["total_expense"] or 0)
        exp_b = int(r["ordinary_expense_total"] or 0) + int(r["political_expense_total"] or 0)
        im = abs(inc_c - inc_b)
        em = abs(exp_t - exp_b)
        if im > 0:
            before_inc_m += 1
        if em > 0:
            before_exp_m += 1
        if im > 0 or em > 0:
            before_either_m += 1
        if uid_filter and uid_r not in uid_filter:
            continue
        gk = str(r["report_group_key"] or "")
        is_pref_r = ("|" in gk and gk.split("|")[1] != "00")
        thresh_r = 500_000_000 if is_pref_r else 10_000_000_000
        has_outlier = any((r[c] is not None and int(r[c]) >= thresh_r) for c in (
            "income_current_year", "total_expense", "ordinary_expense_total", "political_expense_total"
        ) + INCOME_BD_COLS)
        has_ov = _resolve_override_for_report(conn, uid_r, overrides_map) is not None
        if args.all or uid_filter or im > 0 or em > 0 or has_outlier or has_ov or (uid_r in detail_outlier_uids):
            targets.append(uid_r)

    print(
        f"[BEFORE] total={len(rows)} inc_mismatch={before_inc_m} exp_mismatch={before_exp_m} "
        f"either_mismatch={before_either_m} targets={len(targets)}",
        flush=True,
    )

    t0 = time.time()
    updated = 0
    batch_pending = 0
    scanned_in_tx = 0
    in_tx = False
    for idx, uid in enumerate(targets, 1):
        if not in_tx:
            conn.execute("BEGIN IMMEDIATE")
            in_tx = True
            scanned_in_tx = 0
        scanned_in_tx += 1
        if not args.dry_run:
            if reparse_report_summary(conn, uid, overrides_map=overrides_map):
                updated += 1
                batch_pending += 1
            if batch_pending >= args.commit_batch_size or scanned_in_tx >= 200:
                conn.execute("COMMIT")
                in_tx = False
                batch_pending = 0
                scanned_in_tx = 0
        else:
            conn.execute("SAVEPOINT sp_dry")
            if reparse_report_summary(conn, uid, overrides_map=overrides_map):
                updated += 1
            conn.execute("ROLLBACK TO SAVEPOINT sp_dry")
            conn.execute("RELEASE SAVEPOINT sp_dry")
            if scanned_in_tx >= 200:
                conn.execute("ROLLBACK")
                in_tx = False
                scanned_in_tx = 0
        if idx % 1000 == 0 or idx == len(targets):
            el = time.time() - t0
            print(f"[PROGRESS] {idx}/{len(targets)} ({idx*100.0/max(len(targets),1):.1f}%) updated={updated} elapsed={el:.1f}s", flush=True)

    if in_tx:
        conn.execute("ROLLBACK" if args.dry_run else "COMMIT")

    after_rows = conn.execute(base_query).fetchall()

    after_inc_m = 0
    after_exp_m = 0
    after_either_m = 0
    for r in after_rows:
        inc_c = int(r["income_current_year"] or 0)
        inc_b = sum(int(r[c] or 0) for c in INCOME_BD_COLS)
        exp_t = int(r["total_expense"] or 0)
        exp_b = int(r["ordinary_expense_total"] or 0) + int(r["political_expense_total"] or 0)
        im = abs(inc_c - inc_b)
        em = abs(exp_t - exp_b)
        if im > 0:
            after_inc_m += 1
        if em > 0:
            after_exp_m += 1
        if im > 0 or em > 0:
            after_either_m += 1

    print(
        f"[AFTER] total={len(after_rows)} inc_mismatch={after_inc_m} exp_mismatch={after_exp_m} "
        f"either_mismatch={after_either_m} updated={updated} elapsed={time.time()-t0:.1f}s"
    )
    conn.close()


if __name__ == "__main__":
    main()
