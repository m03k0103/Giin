# -*- coding: utf-8 -*-
"""Targeted NPU 1-page re-OCR for form_05_grant_income ditto/dropped-row recovery.

Targets the reports where form_05_grant_income detail rows exist AND
`inc_diff > 0` with `(inc_diff == f5_sum OR inc_diff % f5_sum == 0 OR grant_income_total > f5_sum)`.
Applies strict non-regressive SAVEPOINT gating, preserves existing enrichment columns
when grantor names match, skips `manual_verified` reports, and commits every 50 reports.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.core_etl import _is_ditto_token, _is_subtotal_leak_name, _strip_attached_ditto_noise  # noqa: E402
from pipeline.extractor import NdlOcrEngine, PdfDocumentCache, extract_page_raw  # noqa: E402
from pipeline.io_utils import utc_now_iso  # noqa: E402
from pipeline.paths import get_default_base_db  # noqa: E402

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def find_target_reports(
    conn: sqlite3.Connection,
    uids_filter: Optional[Sequence[int]] = None,
) -> List[Dict[str, Any]]:
    inc_diff_expr = """
    (COALESCE(r.income_current_year, 0) - (
        COALESCE(r.dues_amount, 0) + COALESCE(r.donation_individual, 0) + COALESCE(r.donation_corp, 0) +
        COALESCE(r.donation_political_org, 0) + COALESCE(r.donation_anonymous, 0) +
        COALESCE(r.business_income_total, 0) + COALESCE(r.loan_income_total, 0) +
        COALESCE(r.grant_income_total, 0) + COALESCE(r.other_income_total, 0)
    ))
    """
    uid_sql = ""
    params: List[Any] = []
    if uids_filter:
        ph = ",".join("?" * len(uids_filter))
        uid_sql = f"AND r.report_uid IN ({ph})"
        params.extend(int(u) for u in uids_filter)

    rows = conn.execute(
        f"""
        SELECT r.report_uid,
               br.org_name_listed,
               COALESCE(r.verified_status, '') AS verified_status,
               CAST(COALESCE(r.income_current_year, 0) AS INTEGER) AS income_current_year,
               CAST(COALESCE(r.grant_income_total, 0) AS INTEGER) AS grant_income_total,
               CAST({inc_diff_expr} AS INTEGER) AS inc_diff,
               COUNT(f.id) AS f5_cnt,
               CAST(COALESCE(SUM(f.amount), 0) AS INTEGER) AS f5_sum
          FROM core_reports r
          JOIN form_05_grant_income f ON f.report_uid = r.report_uid AND f.row_kind = 'detail'
          LEFT JOIN base_reports br ON br.report_uid = r.report_uid
         WHERE 1=1 {uid_sql}
         GROUP BY r.report_uid
        HAVING inc_diff > 0
           AND (inc_diff = f5_sum OR inc_diff % COALESCE(NULLIF(f5_sum, 0), 1) = 0 OR grant_income_total > f5_sum)
         ORDER BY inc_diff DESC, r.report_uid ASC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _normalize_extracted_f5_rows(raw_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    prev_name = ""
    prev_addr = ""
    for row in raw_rows:
        cands = row.get("amount_candidates") or []
        amt = int(cands[0]) if cands and isinstance(cands[0], (int, float)) else 0
        if amt <= 0:
            continue
        raw_nm = str(row.get("payer_or_payee") or "").strip()
        raw_addr = str(row.get("address") or "").strip()
        raw_txt = str(row.get("raw_text") or "").strip()
        if _is_subtotal_leak_name(raw_nm):
            continue
        nm = _strip_attached_ditto_noise(raw_nm)
        if not nm or _is_ditto_token(nm):
            if prev_name:
                nm = prev_name
            else:
                continue
        if not raw_addr or _is_ditto_token(raw_addr):
            addr = prev_addr if prev_addr else ""
        else:
            addr = raw_addr
        prev_name = nm
        if addr:
            prev_addr = addr
        cleaned.append(
            {
                "grantor_name_raw": nm,
                "amount": amt,
                "date_str": str(row.get("date_str") or "").strip() or None,
                "office_address_raw": addr or None,
                "remarks": str(row.get("remarks") or "").strip() or None,
                "raw_text": raw_txt,
                "confidence": float(row.get("confidence") or 0.0),
            }
        )
    return cleaned


def _norm_key(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", s or "")


def run(args: argparse.Namespace) -> int:
    t0 = time.time()
    conn = sqlite3.connect(args.base_db, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")

    uids_filter = [int(x.strip()) for x in args.uids.split(",") if x.strip()] if args.uids else None
    targets = find_target_reports(conn, uids_filter=uids_filter)
    print(f"[INIT] Targets found: {len(targets)} (device={args.device}, dry_run={args.dry_run})", flush=True)

    cache = PdfDocumentCache()
    engine = NdlOcrEngine(device=args.device)

    stats: Dict[str, Any] = {
        "targets_total": len(targets),
        "skipped_manual_verified": 0,
        "pages_scanned": 0,
        "pages_accepted": 0,
        "reports_updated": 0,
        "f2_grant_updated": 0,
        "errors": 0,
        "total_rows_added": 0,
        "total_amount_recovered": 0,
        "updated_samples": [],
    }
    pending_commits = 0
    now_iso = utc_now_iso()

    try:
        for idx, tgt in enumerate(targets, 1):
            uid = int(tgt["report_uid"])
            if str(tgt["verified_status"]) == "manual_verified":
                stats["skipped_manual_verified"] += 1
                continue

            pages = conn.execute(
                """
                SELECT DISTINCT f.file_id, pf.file_path, f.page_no
                  FROM form_05_grant_income f
                  JOIN pdf_files pf ON pf.file_id = f.file_id
                 WHERE f.report_uid = ? AND f.file_id IS NOT NULL AND f.page_no IS NOT NULL
                 ORDER BY f.file_id, f.page_no
                """,
                (uid,),
            ).fetchall()
            if not pages:
                continue

            # Current report-level totals
            all_old_f5_rows = conn.execute(
                """
                SELECT file_id, page_no, amount, job_id, grantor_name_raw, cleaned_name, name_entity_key,
                       cleaned_address, address_entity_key, postal_code, prefecture, cleaned_occupation, entity_id
                  FROM form_05_grant_income
                 WHERE report_uid = ? AND row_kind = 'detail'
                """,
                (uid,),
            ).fetchall()
            old_rep_f5_sum = sum(int(r["amount"] or 0) for r in all_old_f5_rows)
            old_grant_tot = int(tgt["grant_income_total"] or 0)
            inc_cy = int(tgt["income_current_year"] or 0)
            cap = int(max(old_grant_tot, inc_cy) * 1.01) if max(old_grant_tot, inc_cy) > 0 else 0

            # Read current form_02 breakdown sum for grant_income_total improvement check
            f2_row = conn.execute(
                """
                SELECT id, income_current_year, dues_amount, donation_individual, donation_corp,
                       donation_political_org, donation_anonymous, donation_total,
                       business_income_total, loan_income_total, grant_income_total, other_income_total
                  FROM form_02_summary
                 WHERE report_uid = ?
                 ORDER BY id ASC LIMIT 1
                """,
                (uid,),
            ).fetchone()

            report_changed = False
            cur_rep_f5_sum = old_rep_f5_sum
            conn.execute("SAVEPOINT sp_f05_rep")
            try:
                for p in pages:
                    fid = int(p["file_id"])
                    fpath = str(p["file_path"] or "")
                    pno = int(p["page_no"])
                    if not fpath or not os.path.exists(fpath):
                        continue
                    stats["pages_scanned"] += 1

                    res = extract_page_raw(cache, engine, fid, fpath, pno)
                    if res.detected_form_no != 5 and not (res.raw_rows and any("その5" in str(r.get("section_type") or "") for r in res.raw_rows)):
                        continue
                    new_rows = _normalize_extracted_f5_rows(res.raw_rows)
                    if not new_rows:
                        continue

                    old_page_rows = [r for r in all_old_f5_rows if int(r["file_id"]) == fid and int(r["page_no"]) == pno]
                    old_cnt = len(old_page_rows)
                    old_sum = sum(int(r["amount"] or 0) for r in old_page_rows)
                    new_cnt = len(new_rows)
                    new_sum = sum(int(r["amount"]) for r in new_rows)

                    projected_rep_sum = cur_rep_f5_sum - old_sum + new_sum
                    strictly_better = (new_cnt > old_cnt) or (new_sum > old_sum)
                    within_cap = (cap == 0) or (projected_rep_sum <= cap)

                    if not (strictly_better and within_cap):
                        continue

                    # Preserve existing enrichment info by grantor name (or unique non-empty grantor on page)
                    enrich_by_name: Dict[str, sqlite3.Row] = {}
                    for r in old_page_rows:
                        gk = _norm_key(str(r["grantor_name_raw"] or ""))
                        if gk and gk not in enrich_by_name and r["entity_id"]:
                            enrich_by_name[gk] = r
                    fallback_enrich = next(iter(enrich_by_name.values())) if len(enrich_by_name) == 1 else None
                    job_id_val = old_page_rows[0]["job_id"] if old_page_rows else None

                    if not args.dry_run:
                        conn.execute(
                            "DELETE FROM form_05_grant_income WHERE report_uid = ? AND file_id = ? AND page_no = ? AND row_kind = 'detail'",
                            (uid, fid, pno),
                        )
                        for r_idx, nr in enumerate(new_rows):
                            gk = _norm_key(nr["grantor_name_raw"])
                            er = enrich_by_name.get(gk) or fallback_enrich
                            conn.execute(
                                """
                                INSERT INTO form_05_grant_income(
                                    report_uid, file_id, job_id, page_no, row_index,
                                    confidence, confidence_flags, raw_text, extracted_at, row_kind,
                                    grantor_name_raw, amount, date_str, office_address_raw, remarks,
                                    cleaned_name, name_entity_key, cleaned_address, address_entity_key,
                                    postal_code, prefecture, cleaned_occupation, entity_id
                                ) VALUES (?, ?, ?, ?, ?, ?, '[]', ?, ?, 'detail', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    uid,
                                    fid,
                                    job_id_val,
                                    pno,
                                    r_idx,
                                    nr["confidence"],
                                    nr["raw_text"],
                                    now_iso,
                                    nr["grantor_name_raw"],
                                    nr["amount"],
                                    nr["date_str"],
                                    nr["office_address_raw"],
                                    nr["remarks"],
                                    er["cleaned_name"] if er else nr["grantor_name_raw"],
                                    er["name_entity_key"] if er else nr["grantor_name_raw"],
                                    er["cleaned_address"] if er else None,
                                    er["address_entity_key"] if er else None,
                                    er["postal_code"] if er else None,
                                    er["prefecture"] if er else None,
                                    er["cleaned_occupation"] if er else None,
                                    er["entity_id"] if er else None,
                                ),
                            )
                    cur_rep_f5_sum = projected_rep_sum
                    stats["pages_accepted"] += 1
                    stats["total_rows_added"] += max(0, new_cnt - old_cnt)
                    stats["total_amount_recovered"] += max(0, new_sum - old_sum)
                    report_changed = True

                if report_changed:
                    stats["reports_updated"] += 1
                    if f2_row is not None and f2_row["income_current_year"] is not None:
                        f2_inc = int(f2_row["income_current_year"] or 0)
                        f2_grant_old = int(f2_row["grant_income_total"] or 0)
                        other_bd = (
                            int(f2_row["dues_amount"] or 0)
                            + int(f2_row["donation_individual"] or 0)
                            + int(f2_row["donation_corp"] or 0)
                            + int(f2_row["donation_political_org"] or 0)
                            + int(f2_row["donation_anonymous"] or 0)
                            + int(f2_row["business_income_total"] or 0)
                            + int(f2_row["loan_income_total"] or 0)
                            + int(f2_row["other_income_total"] or 0)
                        )
                        old_diff = abs(f2_inc - (other_bd + f2_grant_old))
                        new_diff = abs(f2_inc - (other_bd + cur_rep_f5_sum))
                        if new_diff < old_diff:
                            if not args.dry_run:
                                conn.execute(
                                    "UPDATE form_02_summary SET grant_income_total = ? WHERE id = ?",
                                    (cur_rep_f5_sum, int(f2_row["id"])),
                                )
                            stats["f2_grant_updated"] += 1
                    if len(stats["updated_samples"]) < 20 or uid == 8340:
                        stats["updated_samples"].append(
                            {
                                "uid": uid,
                                "name": tgt["org_name_listed"],
                                "old_f5_sum": old_rep_f5_sum,
                                "new_f5_sum": cur_rep_f5_sum,
                                "old_grant_tot": old_grant_tot,
                            }
                        )
                conn.execute("RELEASE SAVEPOINT sp_f05_rep")
                if report_changed and not args.dry_run:
                    pending_commits += 1
                    if pending_commits >= 50:
                        conn.commit()
                        pending_commits = 0
            except Exception as exc:
                conn.execute("ROLLBACK TO SAVEPOINT sp_f05_rep")
                conn.execute("RELEASE SAVEPOINT sp_f05_rep")
                stats["errors"] += 1
                print(f"[ERR] uid={uid}: {exc}", flush=True)

            if idx % 25 == 0 or idx == len(targets):
                print(
                    f"[F05_REOCR] {idx}/{len(targets)} pages={stats['pages_scanned']} "
                    f"accepted={stats['pages_accepted']} reports={stats['reports_updated']} "
                    f"f2_upd={stats['f2_grant_updated']} elapsed={time.time() - t0:.1f}s",
                    flush=True,
                )

        if not args.dry_run and pending_commits > 0:
            conn.commit()
    finally:
        conn.close()

    stats["elapsed_sec"] = round(time.time() - t0, 1)
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Targeted NPU re-OCR for form_05 ditto/dropped-row targets.")
    parser.add_argument("--base-db", default=str(get_default_base_db()))
    parser.add_argument("--device", default="npu")
    parser.add_argument("--uids", default="", help="Optional comma-separated report_uid filter")
    parser.add_argument("--dry-run", action="store_true")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
