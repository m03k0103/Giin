# -*- coding: utf-8 -*-
"""Audit & deterministic repair CLI for donation 5-checks (その2 vs その7) and diet_candidate_name."""

from __future__ import annotations

import argparse
from collections import Counter
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

# Windows console UTF-8 safety
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.base_db import (
    _FORM07_VALID_CATS,
    _atomic_write_csv,
    _clean_val,
    cleanup_form07_nonstandard_categories,
    evaluate_donation_5checks,
    load_politician_name_map,
    reconcile_form02_and_form07_by_category,
    verify_and_repair_diet_candidate_name,
)

from pipeline.paths import get_default_base_db, get_phase1_refresh_dir

DEFAULT_DB = get_default_base_db()
DEFAULT_OUT_DIR = get_phase1_refresh_dir() / "audit"


def _norm_nfkc_nospace(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(val)))


def _load_bulk_s7(conn: sqlite3.Connection) -> Tuple[Dict[int, Dict[str, Dict[str, int]]], set]:
    """Load aggregated form_07 amounts by report_uid -> category and detect non-standard categories."""
    s7_map: Dict[int, Dict[str, Dict[str, int]]] = {}
    rows = conn.execute(
        """
        SELECT report_uid, donor_category, row_kind, COALESCE(SUM(COALESCE(amount, 0)), 0) AS s
        FROM form_07_donations
        WHERE row_kind IN ('detail', 'other_aggregate')
          AND donor_category IN ('個人', '法人その他の団体', '政治団体')
        GROUP BY report_uid, donor_category, row_kind
        """
    ).fetchall()
    for r in rows:
        ruid = int(r["report_uid"])
        cat_dict = s7_map.setdefault(
            ruid,
            {c: {"detail": 0, "other": 0, "total": 0} for c in _FORM07_VALID_CATS},
        )
        cat = r["donor_category"]
        amt = int(r["s"] or 0)
        if r["row_kind"] == "detail":
            cat_dict[cat]["detail"] += amt
        else:
            cat_dict[cat]["other"] += amt
        cat_dict[cat]["total"] = cat_dict[cat]["detail"] + cat_dict[cat]["other"]

    bad_cat_ruids = {
        int(r[0])
        for r in conn.execute(
            """
            SELECT DISTINCT report_uid
            FROM form_07_donations
            WHERE row_kind IN ('detail', 'other_aggregate')
              AND (donor_category IS NULL OR donor_category NOT IN ('個人', '法人その他の団体', '政治団体'))
            """
        ).fetchall()
    }
    return s7_map, bad_cat_ruids


def _load_report_meta(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    meta: Dict[int, Dict[str, Any]] = {}
    for r in conn.execute(
        """
        SELECT br.report_uid, br.org_name_listed,
               (SELECT MIN(pf.file_path) FROM pdf_files pf WHERE pf.report_uid = br.report_uid) AS local_pdf_path
        FROM base_reports br
        """
    ).fetchall():
        meta[int(r["report_uid"])] = {
            "org_name_listed": r["org_name_listed"],
            "local_pdf_path": r["local_pdf_path"],
        }
    return meta


def run_audit(
    conn: sqlite3.Connection,
    out_dir: Path,
    stage_label: str,
) -> Dict[str, Any]:
    """Run read-only 5-check & diet_candidate_name audit and write 2-row header CSVs."""
    s7_map, bad_cat_ruids = _load_bulk_s7(conn)
    meta_map = _load_report_meta(conn)
    politician_map = load_politician_name_map(conn)

    f2_rows = conn.execute("SELECT * FROM form_02_summary ORDER BY report_uid").fetchall()
    triage_counts: Counter = Counter()
    check_ng_counts: Counter = Counter()
    ng_csv_rows: List[Tuple[Any, ...]] = []
    target_9568: Optional[Dict[str, Any]] = None

    empty_s7 = {c: {"detail": 0, "other": 0, "total": 0} for c in _FORM07_VALID_CATS}

    for r in f2_rows:
        ruid = int(r["report_uid"])
        f2 = dict(r)
        s7_by_cat = s7_map.get(ruid, empty_s7)
        ev = evaluate_donation_5checks(f2, s7_by_cat)
        triage_counts[ev["triage_class"]] += 1
        for idx, k in enumerate(("ok1", "ok2", "ok3", "ok4", "ok5"), start=1):
            if not ev[k]:
                check_ng_counts[f"c{idx}_ng"] += 1

        if ruid == 9568:
            target_9568 = {
                "f2": {
                    "donation_individual": _clean_val(f2.get("donation_individual")),
                    "donation_corp": _clean_val(f2.get("donation_corp")),
                    "donation_political_org": _clean_val(f2.get("donation_political_org")),
                    "donation_subtotal": _clean_val(f2.get("donation_subtotal")),
                    "donation_anonymous": _clean_val(f2.get("donation_anonymous")),
                    "donation_total": _clean_val(f2.get("donation_total")),
                    "confidence_flags": f2.get("confidence_flags"),
                },
                "s7": s7_by_cat,
                "eval": ev,
            }

        if not ev["all_ok"]:
            m = meta_map.get(ruid, {})
            ng_csv_rows.append((
                ruid,
                m.get("org_name_listed"),
                ev["triage_class"],
                ev["max_abs_diff"],
                1 if ev["ok1"] else 0,
                1 if ev["ok2"] else 0,
                1 if ev["ok3"] else 0,
                1 if ev["ok4"] else 0,
                1 if ev["ok5"] else 0,
                _clean_val(f2.get("donation_individual")),
                _clean_val(f2.get("donation_corp")),
                _clean_val(f2.get("donation_political_org")),
                _clean_val(f2.get("donation_subtotal")),
                _clean_val(f2.get("donation_anonymous")),
                _clean_val(f2.get("donation_total")),
                s7_by_cat["個人"]["detail"],
                s7_by_cat["個人"]["other"],
                s7_by_cat["法人その他の団体"]["detail"],
                s7_by_cat["法人その他の団体"]["other"],
                s7_by_cat["政治団体"]["detail"],
                s7_by_cat["政治団体"]["other"],
                1 if ruid in bad_cat_ruids else 0,
                m.get("local_pdf_path"),
            ))

    ng_csv_rows.sort(key=lambda row: (-int(row[3] or 0), int(row[0])))

    headers_phys = [
        "report_uid", "org_name_listed", "triage_class", "max_abs_diff",
        "c1_ok", "c2_ok", "c3_ok", "c4_ok", "c5_ok",
        "donation_individual", "donation_corp", "donation_political_org",
        "donation_subtotal", "donation_anonymous", "donation_total",
        "s7_ind_detail", "s7_ind_other", "s7_corp_detail", "s7_corp_other",
        "s7_pol_detail", "s7_pol_other", "has_nonstandard_s7_category", "local_pdf_path",
    ]
    headers_log = [
        "論理報告書ID", "一覧記載団体名", "トリアージ区分", "最大差額",
        "C1_内訳小計一致", "C2_小計匿名合計一致", "C3_個人突合", "C4_法人等突合", "C5_政治団体突合",
        "その2_個人からの寄附", "その2_法人その他の団体からの寄附", "その2_政治団体からの寄附",
        "その2_寄附小計", "その2_政党匿名寄附", "その2_寄附合計",
        "その7_個人明細計", "その7_個人その他計", "その7_法人明細計", "その7_法人その他計",
        "その7_政治団体明細計", "その7_政治団体その他計", "その7_非標準区分有無", "ローカルPDFパス",
    ]
    donation_csv = out_dir / f"donation_5check_audit_{stage_label}.csv"
    _atomic_write_csv(str(donation_csv), headers_phys, headers_log, ng_csv_rows)

    # Candidate name audit
    cand_rows = conn.execute(
        """
        SELECT report_uid, org_name_raw, representative_name_raw, diet_candidate_name, confidence_flags
        FROM form_01_cover
        WHERE diet_candidate_name IS NOT NULL AND TRIM(diet_candidate_name) != ''
        ORDER BY report_uid
        """
    ).fetchall()
    cand_stats: Counter = Counter()
    cand_audit_rows: List[Tuple[Any, ...]] = []
    for c in cand_rows:
        ruid = int(c["report_uid"])
        cand_s = str(c["diet_candidate_name"]).strip()
        cand_norm = _norm_nfkc_nospace(cand_s)
        if cand_norm in politician_map:
            cand_stats["exact_match"] += 1
            if ruid == 9568 and target_9568 is not None:
                target_9568["form_01_cover"] = dict(c)
            continue

        cand_stats["unmatched_total"] += 1
        rep_s = _clean_val(c["representative_name_raw"])
        rep_norm = _norm_nfkc_nospace(rep_s)
        org_s = _clean_val(c["org_name_raw"])
        org_norm = _norm_nfkc_nospace(org_s)

        suspect_type = None
        hint_canon = None
        if rep_norm and rep_norm in politician_map:
            hint_canon = politician_map[rep_norm]
            cand_kanji = {ch for ch in cand_norm if "\u4e00" <= ch <= "\u9fff"}
            rep_kanji = {ch for ch in rep_norm if "\u4e00" <= ch <= "\u9fff"}
            if (org_norm and rep_norm in org_norm) or (abs(len(cand_norm) - len(rep_norm)) <= 1 and bool(cand_kanji & rep_kanji)):
                suspect_type = "AUTO_REPAIR_ELIGIBLE"
                cand_stats["auto_repair_eligible"] += 1
            else:
                suspect_type = "REP_IN_POLITICIANS_DIFF"
                cand_stats["rep_in_pol_diff"] += 1
        elif org_norm:
            cand_chars = set(cand_norm)
            for p_norm, p_canon in politician_map.items():
                if len(p_norm) >= 3 and p_norm in org_norm and bool(cand_chars & set(p_norm)):
                    suspect_type = "ORG_NAME_OCR_SUSPECT"
                    hint_canon = p_canon
                    cand_stats["org_name_suspect"] += 1
                    break

        if suspect_type is not None:
            m = meta_map.get(ruid, {})
            cand_audit_rows.append((
                ruid,
                m.get("org_name_listed"),
                org_s,
                rep_s,
                cand_s,
                suspect_type,
                hint_canon,
                c["confidence_flags"],
                m.get("local_pdf_path"),
            ))
        if ruid == 9568 and target_9568 is not None:
            target_9568["form_01_cover"] = dict(c)

    cand_phys = [
        "report_uid", "org_name_listed", "org_name_raw", "representative_name_raw",
        "diet_candidate_name", "suspect_type", "hint_canonical_name", "confidence_flags", "local_pdf_path",
    ]
    cand_log = [
        "論理報告書ID", "一覧記載団体名", "政治団体の名称_原文", "代表者の氏名_原文",
        "公職の候補者の氏名", "疑い種別", "推定候補者名", "信頼度フラグ", "ローカルPDFパス",
    ]
    cand_csv = out_dir / f"diet_candidate_name_audit_{stage_label}.csv"
    _atomic_write_csv(str(cand_csv), cand_phys, cand_log, cand_audit_rows)

    outlier_ge1b = int(
        conn.execute(
            "SELECT COUNT(*) FROM form_07_donations WHERE row_kind IN ('detail', 'other_aggregate') AND amount >= 1000000000"
        ).fetchone()[0]
    )

    return {
        "total_f2": len(f2_rows),
        "triage_counts": dict(triage_counts),
        "check_ng_counts": dict(check_ng_counts),
        "ng_count": len(ng_csv_rows),
        "bad_cat_reports": len(bad_cat_ruids),
        "outlier_ge1b_rows": outlier_ge1b,
        "cand_stats": dict(cand_stats),
        "cand_suspect_count": len(cand_audit_rows),
        "donation_csv": str(donation_csv),
        "cand_csv": str(cand_csv),
        "target_9568": target_9568,
        "top_ng": ng_csv_rows[:10],
    }


def apply_repairs(conn: sqlite3.Connection, out_dir: Path) -> List[Dict[str, Any]]:
    """Apply deterministic 5-check and diet_candidate_name repairs in a single transaction."""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_f07_report_uid ON form_07_donations(report_uid)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_f09_report_uid ON form_09_anonymous_donations(report_uid)")
    conn.commit()
    meta_map = _load_report_meta(conn)
    politician_map = load_politician_name_map(conn)

    target_ruids = [
        int(r[0])
        for r in conn.execute(
            """
            SELECT report_uid FROM form_02_summary
            UNION
            SELECT report_uid FROM form_01_cover
            UNION
            SELECT DISTINCT report_uid FROM form_07_donations
            ORDER BY 1
            """
        ).fetchall()
    ]

    all_actions: List[Dict[str, Any]] = []
    with conn:
        for ruid in target_ruids:
            cat_acts = cleanup_form07_nonstandard_categories(conn, ruid)
            for a in cat_acts:
                a["org_name_listed"] = meta_map.get(ruid, {}).get("org_name_listed")
                all_actions.append(a)
            acts = reconcile_form02_and_form07_by_category(conn, ruid)
            for a in acts:
                a["org_name_listed"] = meta_map.get(ruid, {}).get("org_name_listed")
                all_actions.append(a)
            cand_act = verify_and_repair_diet_candidate_name(conn, ruid, politician_map=politician_map)
            if cand_act is not None:
                cand_act["org_name_listed"] = meta_map.get(ruid, {}).get("org_name_listed")
                all_actions.append(cand_act)

    log_phys = ["report_uid", "org_name_listed", "table_name", "column_name", "old_value", "new_value", "reason"]
    log_log = ["論理報告書ID", "一覧記載団体名", "テーブル名", "カラム名", "修正前値", "修正後値", "修正理由"]
    log_rows = [
        (
            a["report_uid"],
            a.get("org_name_listed"),
            a["table_name"],
            a["column_name"],
            a["old_value"],
            a["new_value"],
            a["reason"],
        )
        for a in all_actions
    ]
    _atomic_write_csv(str(out_dir / "repair_log.csv"), log_phys, log_log, log_rows)
    return all_actions


def _print_summary(label: str, summary: Dict[str, Any]) -> None:
    print(f"\n=== Donation 5-Check Audit ({label}) ===")
    print(f"Total form_02_summary: {summary['total_f2']}")
    tc = summary["triage_counts"]
    print(f"  OK (all 5 checks pass): {tc.get('OK', 0)}")
    print(f"  NG total: {summary['ng_count']}")
    for k in (
        "T1_s2_only_noise_fixable",
        "T2_s2_null_subtotal_or_total",
        "T3_s2_internal_ok_s7_diff",
        "T4_both_s2_and_s7_ng",
    ):
        print(f"    {k}: {tc.get(k, 0)}")
    ngc = summary["check_ng_counts"]
    print(
        "  Per-check NG: "
        f"C1={ngc.get('c1_ng', 0)}, C2={ngc.get('c2_ng', 0)}, "
        f"C3={ngc.get('c3_ng', 0)}, C4={ngc.get('c4_ng', 0)}, C5={ngc.get('c5_ng', 0)}"
    )
    print(f"  Reports with non-standard/NULL donor_category in form_07: {summary['bad_cat_reports']}")
    print(f"  form_07 active rows with amount >= 1B yen: {summary.get('outlier_ge1b_rows', 0)}")
    cs = summary["cand_stats"]
    print(
        f"  diet_candidate_name: exact={cs.get('exact_match', 0)}, "
        f"unmatched={cs.get('unmatched_total', 0)}, "
        f"auto_repair_eligible={cs.get('auto_repair_eligible', 0)}, "
        f"org_suspect={cs.get('org_name_suspect', 0)}, "
        f"rep_in_pol_diff={cs.get('rep_in_pol_diff', 0)}"
    )
    print(f"  CSVs: {summary['donation_csv']}, {summary['cand_csv']}")
    t9 = summary.get("target_9568")
    if t9:
        print("  [Target report_uid=9568 林芳正を支える会]")
        print(f"    form_01_cover: {t9.get('form_01_cover')}")
        print(f"    form_02_summary: {t9.get('f2')}")
        print(f"    form_07_by_cat: {t9.get('s7')}")
        ev = t9.get("eval", {})
        print(
            f"    5-check: all_ok={ev.get('all_ok')} "
            f"(ok1={ev.get('ok1')}, ok2={ev.get('ok2')}, ok3={ev.get('ok3')}, ok4={ev.get('ok4')}, ok5={ev.get('ok5')})"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit and deterministically repair 5 donation checks + diet_candidate_name.")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="Path to base.db")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Directory for audit CSV outputs")
    parser.add_argument("--apply-repair", action="store_true", help="Apply deterministic repairs inside a transaction and output 'after' CSVs")
    args = parser.parse_args()

    db_path = Path(args.db)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.apply_repair:
        conn = sqlite3.connect(str(db_path), timeout=60.0)
        conn.row_factory = sqlite3.Row
        try:
            actions = apply_repairs(conn, out_dir)
            print(f"[REPAIR] Applied {len(actions)} action(s). Log saved to {out_dir / 'repair_log.csv'}")
            act_counts = Counter((a["table_name"], a["column_name"], a["reason"]) for a in actions)
            for (tbl, col, reason), cnt in act_counts.most_common():
                print(f"  {tbl}.{col} [{reason}]: {cnt}")
            after_summary = run_audit(conn, out_dir, "after")
            _print_summary("after", after_summary)
            print("\n=== Top 10 Remaining NG (after) by max_abs_diff ===")
            for row in after_summary["top_ng"]:
                print(
                    f"  uid={row[0]} org={row[1]} class={row[2]} max_diff={row[3]:,} "
                    f"ok=[{row[4]},{row[5]},{row[6]},{row[7]},{row[8]}] "
                    f"s2=[{row[9]},{row[10]},{row[11]},sub={row[12]},anon={row[13]},tot={row[14]}]"
                )
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
        conn.row_factory = sqlite3.Row
        try:
            before_summary = run_audit(conn, out_dir, "before")
            _print_summary("before", before_summary)
        finally:
            conn.close()


if __name__ == "__main__":
    main()
