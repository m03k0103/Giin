# -*- coding: utf-8 -*-
"""Unit tests for scripts/eval_base_db_benchmark.py (sampling, scoring, Pareto, regression gate)."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from scripts.eval_base_db_benchmark import (  # noqa: E402
    apply_gt_overrides,
    compare_benchmark_results,
    evaluate_base_db,
    load_ground_truth_pool,
    main,
    normalize_org_name,
    select_benchmark_subset,
)

try:
    from pipeline.base_db import connect_base_db, init_base_db_schema  # noqa: E402
except ImportError:
    connect_base_db = None
    init_base_db_schema = None


def _create_mock_base_db(db_path: str) -> sqlite3.Connection:
    if connect_base_db and init_base_db_schema:
        conn = connect_base_db(db_path)
        init_base_db_schema(conn)
        return conn
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE base_reports (report_uid INTEGER PRIMARY KEY, org_name_listed TEXT);
        CREATE TABLE pdf_files (file_id INTEGER PRIMARY KEY, report_uid INTEGER, file_path TEXT);
        CREATE TABLE page_jobs (job_id INTEGER PRIMARY KEY, file_id INTEGER, page_no INTEGER, form_no INTEGER);
        CREATE TABLE form_01_cover (
            report_uid INTEGER PRIMARY KEY, org_name_raw TEXT, office_address_raw TEXT,
            representative_name_raw TEXT, treasurer_name_raw TEXT, is_diet_clause_1 INTEGER,
            is_diet_clause_2 INTEGER, is_diet_clause_3 INTEGER, diet_candidate_name TEXT, raw_text TEXT
        );
        CREATE TABLE form_02_summary (
            report_uid INTEGER PRIMARY KEY, carry_over_prev INTEGER, income_current_year INTEGER,
            total_income INTEGER, total_expense INTEGER, carry_over_next INTEGER,
            confidence_flags TEXT, raw_text TEXT
        );
        CREATE TABLE form_13_expense_summary (
            report_uid INTEGER PRIMARY KEY, ordinary_expense_total INTEGER, political_expense_total INTEGER,
            expense_grand_total INTEGER, confidence_flags TEXT, raw_text TEXT
        );
        CREATE TABLE form_17_asset_summary (
            id INTEGER PRIMARY KEY, report_uid INTEGER, has_asset INTEGER
        );
        CREATE TABLE form_20_oath (
            report_uid INTEGER PRIMARY KEY
        );
        """
    )
    return conn


class EvalBenchmarkTest(unittest.TestCase):
    def test_load_ground_truth_pool_and_stratified_sampling(self):
        with tempfile.TemporaryDirectory() as tmp:
            pub_db = os.path.join(tmp, "public.db")
            meta_json = os.path.join(tmp, "index_meta.json")
            conn = sqlite3.connect(pub_db)
            conn.executescript(
                """
                CREATE TABLE organizations (
                    org_id INTEGER PRIMARY KEY, org_name TEXT, org_category TEXT,
                    law_clause TEXT, pref_code TEXT
                );
                CREATE TABLE reports (
                    report_id INTEGER PRIMARY KEY, org_id INTEGER, fiscal_year TEXT,
                    carry_over_prev INTEGER, income_current_year INTEGER, total_income INTEGER,
                    total_expense INTEGER, carry_over_next INTEGER, verified_status TEXT,
                    local_pdf_path TEXT, source_pdf_name TEXT
                );
                """
            )
            pdf_paths = {}
            rid = 1
            for i in range(8):
                p = os.path.join(tmp, f"nat_exact_{i}.pdf")
                Path(p).write_bytes(b"%PDF")
                conn.execute("INSERT INTO organizations VALUES (?, ?, '政党の支部', NULL, '00')", (rid, f"全国Exact{i}"))
                conn.execute(
                    "INSERT INTO reports VALUES (?, ?, 'R7', 100, 200, 300, 50, 250, 'exact', ?, ?)",
                    (rid, rid, p, os.path.basename(p)),
                )
                pdf_paths[p] = 10 if i != 0 else 55  # i=0 exceeds max_pages=20
                rid += 1
            for i in range(7):
                p = os.path.join(tmp, f"nat_man_{i}.pdf")
                Path(p).write_bytes(b"%PDF")
                conn.execute("INSERT INTO organizations VALUES (?, ?, '資金管理団体', NULL, '00')", (rid, f"全国Manual{i}"))
                conn.execute(
                    "INSERT INTO reports VALUES (?, ?, 'R7', 0, 500, 500, 100, 400, 'manual_verified', ?, ?)",
                    (rid, rid, p, os.path.basename(p)),
                )
                pdf_paths[p] = 12
                rid += 1
            for pc in range(1, 15):
                p = os.path.join(tmp, f"pref_{pc:02d}.pdf")
                Path(p).write_bytes(b"%PDF")
                conn.execute("INSERT INTO organizations VALUES (?, ?, 'その他', NULL, ?)", (rid, f"県団体{pc}", f"{pc:02d}"))
                conn.execute(
                    "INSERT INTO reports VALUES (?, ?, 'R7', 10, 20, 30, 5, 25, 'exact', ?, ?)",
                    (rid, rid, p, os.path.basename(p)),
                )
                pdf_paths[p] = 8
                rid += 1
            conn.commit()
            conn.close()

            with open(meta_json, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "entries": [
                            {
                                "pdf_filename": "nat_exact_1.pdf",
                                "org_name": "「全国Exact1」",
                                "org_category": "２",
                                "index_candidate_name": "山田 太郎",
                                "office_type": "衆議院議員",
                            }
                        ]
                    },
                    fh,
                    ensure_ascii=False,
                )

            pool = load_ground_truth_pool(pub_db, meta_json, repo_root=tmp, require_pdf_exists=True)
            self.assertEqual(len(pool), 29)
            enriched = [x for x in pool if x["pdf_basename"] == "nat_exact_1.pdf"][0]
            self.assertEqual(enriched["gt_diet_clause"], "2")
            self.assertEqual(enriched["gt_candidate_name"], "山田 太郎")

            sub1 = select_benchmark_subset(pool, preset="quick20", seed=42, page_counter_fn=lambda p: pdf_paths[p])
            sub2 = select_benchmark_subset(pool, preset="quick20", seed=42, page_counter_fn=lambda p: pdf_paths[p])
            self.assertEqual([x["report_id"] for x in sub1], [x["report_id"] for x in sub2])
            self.assertEqual(len(sub1), 20)
            self.assertEqual(sum(1 for x in sub1 if x["stratum"] == "national_exact"), 5)
            self.assertEqual(sum(1 for x in sub1 if x["stratum"] == "national_manual"), 5)
            self.assertEqual(sum(1 for x in sub1 if x["stratum"] == "prefecture"), 10)
            self.assertNotIn(1, [x["report_id"] for x in sub1])  # 55 pages excluded
            pref_codes = {x["pref_code"] for x in sub1 if x["stratum"] == "prefecture"}
            self.assertEqual(len(pref_codes), 10)
            self.assertEqual(normalize_org_name("「全国 Exact1」"), "全国Exact1")

    def test_evaluate_base_db_and_pareto_and_regression_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_db = os.path.join(tmp, "base.db")
            conn = _create_mock_base_db(base_db)
            items = [
                {
                    "report_id": 101,
                    "org_name": "甲後援会",
                    "pref_code": "00",
                    "authority_name": "総務省",
                    "stratum": "national_exact",
                    "verified_status": "exact",
                    "staged_filename": "2025_総務省_甲後援会__101.pdf",
                    "carry_over_prev": 0,
                    "income_current_year": 1000,
                    "total_income": 1000,
                    "total_expense": 400,
                    "carry_over_next": 600,
                    "gt_diet_clause": "1",
                    "gt_candidate_name": "甲 太郎",
                },
                {
                    "report_id": 102,
                    "org_name": "乙研究会",
                    "pref_code": "13",
                    "authority_name": "東京都",
                    "stratum": "prefecture",
                    "verified_status": "exact",
                    "staged_filename": "2025_東京都_乙研究会__102.pdf",
                    "carry_over_prev": 100,
                    "income_current_year": 2000,
                    "total_income": 2100,
                    "total_expense": 500,
                    "carry_over_next": 1600,
                    "gt_diet_clause": None,
                    "gt_candidate_name": None,
                },
            ]

            with conn:
                for idx, it in enumerate(items, 1):
                    conn.execute(
                        "INSERT INTO base_reports(report_uid, org_name_listed) VALUES (?, ?) "
                        if init_base_db_schema is None
                        else "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, created_at, updated_at) VALUES (?, '令和7年', ?, ?, ?, ?, 'now', 'now')",
                        (idx, it["org_name"])
                        if init_base_db_schema is None
                        else (idx, it["pref_code"], "national" if it["pref_code"] == "00" else "prefecture", f"k{idx}", it["org_name"]),
                    )
                    conn.execute(
                        "INSERT INTO pdf_files(file_id, report_uid, file_path) VALUES (?, ?, ?)"
                        if init_base_db_schema is None
                        else "INSERT INTO pdf_files(file_id, report_uid, file_path, file_hash, total_pages, registered_at) VALUES (?, ?, ?, ?, 3, 'now')",
                        (idx, idx, it["staged_filename"])
                        if init_base_db_schema is None
                        else (idx, idx, it["staged_filename"], f"h{idx}"),
                    )
                    conn.execute(
                        "INSERT INTO page_jobs(job_id, file_id, page_no, form_no) VALUES (?, ?, 1, 1)"
                        if init_base_db_schema is None
                        else "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (?, ?, 1, 1, 'done', 'now')",
                        (idx * 10 + 1, idx),
                    )
                    conn.execute(
                        "INSERT INTO page_jobs(job_id, file_id, page_no, form_no) VALUES (?, ?, 2, NULL)"
                        if init_base_db_schema is None
                        else "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (?, ?, 2, NULL, 'done', 'now')",
                        (idx * 10 + 2, idx),
                    )

                # uid=1: exact on all 5 fields (strictly 0 == 0), cover matched, form13 matched, form20 present
                if init_base_db_schema is None:
                    conn.execute(
                        "INSERT INTO form_01_cover(report_uid, org_name_raw, office_address_raw, representative_name_raw, treasurer_name_raw, is_diet_clause_1, diet_candidate_name) VALUES (1, '「甲後援会」', '東京都', '代表A', '会計B', 1, '甲 太郎')"
                    )
                    conn.execute(
                        "INSERT INTO form_02_summary(report_uid, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next) VALUES (1, 0, 1000, 1000, 400, 600)"
                    )
                    conn.execute(
                        "INSERT INTO form_13_expense_summary(report_uid, ordinary_expense_total, political_expense_total, expense_grand_total) VALUES (1, 100, 300, 400)"
                    )
                    conn.execute("INSERT INTO form_20_oath(report_uid) VALUES (1)")
                    conn.execute("INSERT INTO form_17_asset_summary(id, report_uid, has_asset) VALUES (1, 1, 0)")
                else:
                    conn.execute(
                        "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, extracted_at, org_name_raw, office_address_raw, representative_name_raw, treasurer_name_raw, is_diet_clause_1, diet_candidate_name) VALUES (1, 1, 11, 1, 'now', '「甲後援会」', '東京都', '代表A', '会計B', 1, '甲 太郎')"
                    )
                    conn.execute(
                        "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, extracted_at, layout_variant, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next) VALUES (1, 1, 11, 2, 'now', 'national', 0, 1000, 1000, 400, 600)"
                    )
                    conn.execute(
                        "INSERT INTO form_13_expense_summary(report_uid, file_id, job_id, page_no, extracted_at, ordinary_expense_total, political_expense_total, expense_grand_total) VALUES (1, 1, 11, 2, 'now', 100, 300, 400)"
                    )
                    conn.execute(
                        "INSERT INTO form_20_oath(report_uid, file_id, job_id, page_no, extracted_at) VALUES (1, 1, 11, 2, 'now')"
                    )
                    conn.execute(
                        "INSERT INTO form_17_asset_summary(report_uid, file_id, job_id, page_no, extracted_at, asset_code, has_asset) VALUES (1, 1, 11, 2, 'now', 'ア', 0)"
                    )
                    conn.execute(
                        "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_name_raw, amount) VALUES (1, 1, 11, 3, 0, 'now', 'detail', '甲氏', 200)"
                    )
                    conn.execute(
                        "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_name_raw, amount) VALUES (1, 1, 11, 3, 1, 'now', 'total', '合計', 200)"
                    )
                    conn.execute("UPDATE form_02_summary SET donation_subtotal=200, donation_total=200 WHERE report_uid=1")
                    conn.execute(
                        "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, purpose_raw, amount) VALUES (1, 1, 11, 4, 0, 'now', 'detail', '会合費', 300)"
                    )
                    conn.execute(
                        "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, purpose_raw, amount) VALUES (1, 1, 11, 4, 1, 'now', 'total', '合計', 300)"
                    )

                # uid=2: org_name NULL, carry_over_prev NULL, total_income shifted (2000 == income_current_year), total_expense scaled (5000 vs 500)
                if init_base_db_schema is None:
                    conn.execute("INSERT INTO form_01_cover(report_uid, org_name_raw) VALUES (2, NULL)")
                    conn.execute(
                        "INSERT INTO form_02_summary(report_uid, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, raw_text) VALUES (2, NULL, 2000, 2000, 5000, 1600, 'line1\nline2')"
                    )
                    conn.execute(
                        "INSERT INTO form_13_expense_summary(report_uid, ordinary_expense_total, political_expense_total, expense_grand_total) VALUES (2, 100, 400, 50)"
                    )
                    conn.execute("INSERT INTO form_17_asset_summary(id, report_uid, has_asset) VALUES (2, 2, NULL)")
                else:
                    conn.execute(
                        "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, extracted_at, org_name_raw) VALUES (2, 2, 21, 1, 'now', NULL)"
                    )
                    conn.execute(
                        "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, extracted_at, layout_variant, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, raw_text) VALUES (2, 2, 21, 2, 'now', 'prefecture', NULL, 2000, 2000, 5000, 1600, 'line1\nline2')"
                    )
                    conn.execute(
                        "INSERT INTO form_13_expense_summary(report_uid, file_id, job_id, page_no, extracted_at, ordinary_expense_total, political_expense_total, expense_grand_total) VALUES (2, 2, 21, 2, 'now', 100, 400, 50)"
                    )
                    conn.execute(
                        "INSERT INTO form_17_asset_summary(report_uid, file_id, job_id, page_no, extracted_at, asset_code, has_asset) VALUES (2, 2, 21, 2, 'now', 'ア', NULL)"
                    )
            conn.close()

            res = evaluate_base_db(base_db, items, elapsed_sec=4.0, run_meta={"preset": "custom", "seed": 42, "pages_mode": "all"})
            ov = res["segments"]["overall"]
            self.assertEqual(ov["count"], 2)
            self.assertEqual(ov["form02_all5_exact_rate"], 50.0)
            self.assertEqual(ov["form01_org_name_exact_rate"], 50.0)
            self.assertEqual(ov["form01_org_name_null_rate"], 50.0)
            self.assertEqual(ov["form01_diet_clause_exact_rate"], 100.0)
            self.assertEqual(ov["form13_grand_total_rate"], 50.0)
            self.assertEqual(ov["form13_subtotals_sum_rate"], 100.0)
            self.assertEqual(ov["form17_decided_rate"], 50.0)
            self.assertEqual(ov["form20_detected_rate"], 50.0)
            self.assertEqual(ov["unclassified_page_rate"], 50.0)
            if init_base_db_schema is not None:
                self.assertEqual(ov["son2_vs_son7_donation_match_rate"], 50.0)
                self.assertEqual(ov["son2_13_vs_son15_political_match_rate"], 50.0)
                self.assertEqual(ov["both_son7_son15_match_rate"], 50.0)

            rec2 = [r for r in res["records"] if r["report_id"] == 102][0]
            self.assertEqual(rec2["mismatch_details"]["carry_over_prev"], "FORM02_NULL_MISS:carry_over_prev")
            self.assertEqual(rec2["mismatch_details"]["total_income"], "FORM02_ROW_SHIFT_SWAP")
            self.assertEqual(rec2["mismatch_details"]["total_expense"], "FORM02_DIGIT_SCALE_OR_BORDER")

            causes = {c["cause"]: c["affected_reports"] for c in res["pareto_causes"]}
            self.assertEqual(causes["UNCLASSIFIED_PAGES_PRESENT"], 2)
            self.assertEqual(causes["FORM01_ORG_NAME_NULL"], 1)
            if init_base_db_schema is not None:
                self.assertEqual(causes["SON2_SON7_DONATION_MISMATCH"], 1)
                self.assertEqual(causes["SON2_13_SON15_POLITICAL_MISMATCH"], 1)

            # Regression detection CLI check via --reuse-base-db + --compare + --fail-on-regression
            baseline = json.loads(json.dumps(res))
            baseline["records"][1]["checks"]["form01_org_name"] = True  # simulate past pass -> now regressed
            baseline["segments"]["overall"]["form01_org_name_exact_rate"] = 100.0
            cmp_res = compare_benchmark_results(baseline, res)
            self.assertEqual(cmp_res["regressed_count"], 1)
            self.assertEqual(cmp_res["regressed"][0]["check"], "form01_org_name")

            out_dir = os.path.join(tmp, "out")
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
                json.dump({"items": items}, fh, ensure_ascii=False)
            baseline_path = os.path.join(tmp, "baseline.json")
            with open(baseline_path, "w", encoding="utf-8") as fh:
                json.dump(baseline, fh, ensure_ascii=False)

            rc = main(["--reuse-base-db", base_db, "--out-dir", out_dir, "--compare", baseline_path, "--fail-on-regression"])
            self.assertEqual(rc, 1)

            # GT overrides helper check
            ov_path = os.path.join(tmp, "overrides.json")
            with open(ov_path, "w", encoding="utf-8") as fh:
                json.dump({"102": {"total_income": 999, "carry_over_next": 888}}, fh)
            updated_items = apply_gt_overrides(items, ov_path)
            self.assertEqual(updated_items[1]["total_income"], 999)
            self.assertEqual(updated_items[1]["carry_over_next"], 888)
            self.assertTrue(updated_items[1].get("gt_override_applied"))


if __name__ == "__main__":
    unittest.main()
