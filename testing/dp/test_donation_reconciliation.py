# -*- coding: utf-8 -*-
"""Unit tests for 5 donation reconciliation checks, category guards, and diet_candidate_name guards."""

import json
import os
import sqlite3
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.base_db import (
    _insert_detail_row,
    _load_s7_totals_by_category,
    _normalize_form07_donor_category,
    _reconcile_report_cross_forms,
    cleanup_form07_nonstandard_categories,
    evaluate_donation_5checks,
    init_base_db_schema,
    reconcile_form02_and_form07_by_category,
    reclassify_form07_leaked_subtotals,
    recover_form07_split_amount_date,
    repair_form02_summary_identities,
    sanitize_form02_impossible_amounts,
    sanitize_form07_impossible_amounts,
    sanitize_form11_12_rows,
    sync_batch_db_to_base_db,
    validate_income_breakdown_consistency,
    verify_and_repair_diet_candidate_name,
)
from pipeline.extractor import _is_non_form_attachment
from pipeline.db import init_schema as init_batch_schema
from pipeline.forms import parse_form_detail_grid, parse_son2_summary_structured
from pipeline.postprocess import enrich_file_rows
from pipeline.validator import validate_page_rows


def _make_mem_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_base_db_schema(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS core_politicians (
            entity_id TEXT PRIMARY KEY,
            diet_member_id TEXT,
            name TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO core_politicians(entity_id, diet_member_id, name) VALUES ('P00001', '001', '林 芳正')"
    )
    conn.execute(
        "INSERT INTO core_politicians(entity_id, diet_member_id, name) VALUES ('P00002', '002', '田村 憲久')"
    )
    return conn


def _seed_report_shell(conn: sqlite3.Connection, report_uid: int, org_name: str) -> int:
    conn.execute(
        """
        INSERT INTO base_reports(
            report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key,
            org_name_listed, filing_type, revision_no, is_active, created_at, updated_at
        ) VALUES (?, 'R7', '00', 'national', ?, ?, 'regular', 0, 1, '2026-12-13T00:00:00Z', '2026-12-13T00:00:00Z')
        """,
        (report_uid, f"R7:00:{org_name}", org_name),
    )
    conn.execute(
        """
        INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at)
        VALUES (?, ?, 1, 1, ?, ?, 10, '2026-12-13T00:00:00Z')
        """,
        (report_uid, report_uid, f"/tmp/{org_name}.pdf", f"hash_{report_uid}"),
    )
    job_id = report_uid * 10
    conn.execute(
        """
        INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at)
        VALUES (?, ?, 2, 2, 'done', 0, '2026-12-13T00:00:00Z')
        """,
        (job_id, report_uid),
    )
    return job_id


class DonationReconciliationTests(unittest.TestCase):
    def test_hayashi_yoshimasa_full_reproduction_repair(self):
        """Reproduce 2025_総務省_林芳正を支える会.pdf exact errors and verify deterministic repair."""
        conn = _make_mem_db()
        try:
            ruid = 9568
            job_id = _seed_report_shell(conn, ruid, "林芳正を支える会")
            conn.execute(
                """
                INSERT INTO form_01_cover(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    org_name_raw, representative_name_raw, diet_candidate_name
                ) VALUES (?, ?, ?, 1, 0, '2026-12-13T00:00:00Z', '林芳正を支える会', '林 芳正', '井 秀正')
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at, confidence_flags,
                    donation_individual, donation_specified, donation_corp, donation_political_org,
                    donation_subtotal, donation_mediated, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', ?, 711450, 0, 0, 1600000, 13311450, 0, 10, 13311450)
                """,
                (
                    ruid, ruid, job_id,
                    json.dumps(["DONATION_SUBTOTAL_MISMATCH:calc=2311450,sub=13311450,diff=-11000000", "CROSS_FORM_DONATION_MISMATCH:s2=13311450,s7=13311560"]),
                ),
            )
            # form_07: 個人 detail=11405450 + other_aggregate=306000 (=11711450), 政治団体 detail=1600000 + other_aggregate=110 (noise)
            conn.execute(
                """
                INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount)
                VALUES (?, ?, ?, 5, 0, '2026-12-13T00:00:00Z', 'detail', '個人', '支援者A', 11405450)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                """
                INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount)
                VALUES (?, ?, ?, 6, 1, '2026-12-13T00:00:00Z', 'other_aggregate', '個人', 'その他の寄附', 306000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                """
                INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount)
                VALUES (?, ?, ?, 7, 0, '2026-12-13T00:00:00Z', 'detail', '政治団体', '自由民主党支部', 1600000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                """
                INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount)
                VALUES (?, ?, ?, 7, 1, '2026-12-13T00:00:00Z', 'other_aggregate', '政治団体', 'その他の寄附', 110)
                """,
                (ruid, ruid, job_id),
            )

            actions = reconcile_form02_and_form07_by_category(conn, ruid)
            cand_act = verify_and_repair_diet_candidate_name(conn, ruid)

            self.assertGreaterEqual(len(actions), 3)
            self.assertIsNotNone(cand_act)
            self.assertEqual(cand_act["old_value"], "井 秀正")
            self.assertEqual(cand_act["new_value"], "林 芳正")

            f1 = conn.execute("SELECT diet_candidate_name, confidence_flags FROM form_01_cover WHERE report_uid=?", (ruid,)).fetchone()
            self.assertEqual(f1["diet_candidate_name"], "林 芳正")
            self.assertIn("AUTO_REPAIRED_CANDIDATE_NAME", f1["confidence_flags"])

            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_individual"], 11711450)
            self.assertEqual(f2["donation_anonymous"], 0)
            flags = json.loads(f2["confidence_flags"] or "[]")
            self.assertFalse(any("MISMATCH" in fl for fl in flags))
            self.assertTrue(any("AUTO_REPAIRED_DONATION_INDIVIDUAL:711450->11711450" in fl for fl in flags))
            self.assertTrue(any("AUTO_REPAIRED_ANON_NOISE:10->0" in fl for fl in flags))

            s7_by_cat = _load_s7_totals_by_category(conn, ruid)
            ev = evaluate_donation_5checks(f2, s7_by_cat)
            self.assertTrue(ev["all_ok"])
            self.assertEqual(ev["s7_ind"], 11711450)
            self.assertEqual(ev["s7_pol"], 1600000)
        finally:
            conn.close()

    def test_genuine_mismatch_not_guessed_and_flagged_per_category(self):
        """When s7 != subtotal and cannot be uniquely resolved, keep values unchanged and flag per-category."""
        conn = _make_mem_db()
        try:
            ruid = 1001
            job_id = _seed_report_shell(conn, ruid, "不整合テスト会")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 500000, 300000, 200000, 1000000, 0, 1000000)
                """,
                (ruid, ruid, job_id),
            )
            # form_07 missing 100k in corp and 50k in pol -> s7_all = 850000 != 1000000
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','個人A',500000)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','法人その他の団体','法人A',200000)",
                (ruid, ruid, job_id, 6),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','政治団体','団体A',150000)",
                (ruid, ruid, job_id, 7),
            )

            actions = reconcile_form02_and_form07_by_category(conn, ruid)
            self.assertEqual(actions, [])

            f2 = conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone()
            self.assertEqual(f2["donation_corp"], 300000)
            self.assertEqual(f2["donation_political_org"], 200000)
            flags = json.loads(f2["confidence_flags"])
            self.assertFalse(any("CROSS_FORM_DONATION_IND_MISMATCH" in fl for fl in flags))
            self.assertTrue(any("CROSS_FORM_DONATION_CORP_MISMATCH:s2=300000,s7=200000" in fl for fl in flags))
            self.assertTrue(any("CROSS_FORM_DONATION_POL_MISMATCH:s2=200000,s7=150000" in fl for fl in flags))

            pj = conn.execute("SELECT needs_review FROM page_jobs WHERE job_id=?", (job_id,)).fetchone()
            self.assertEqual(pj["needs_review"], 1)
        finally:
            conn.close()

    def test_normalize_form07_donor_category_guard(self):
        """Reject non-donation expense/header labels and accept only statutory 3 categories."""
        self.assertEqual(_normalize_form07_donor_category("1.個人"), "個人")
        self.assertEqual(_normalize_form07_donor_category("(ア) 個人からの寄附"), "個人")
        self.assertEqual(_normalize_form07_donor_category("2.法人その他の団体"), "法人その他の団体")
        self.assertEqual(_normalize_form07_donor_category("3.政治団体"), "政治団体")

        self.assertIsNone(_normalize_form07_donor_category("会合費"))
        self.assertIsNone(_normalize_form07_donor_category("事務所家賃"))
        self.assertIsNone(_normalize_form07_donor_category("(7) 寄附の内訳 | 寄附者の区分 | 個人"))
        self.assertIsNone(_normalize_form07_donor_category("〃"))

        # Verify _insert_detail_row drops garbage donor_category and falls back cleanly
        conn = _make_mem_db()
        try:
            ruid = 2001
            job_id = _seed_report_shell(conn, ruid, "テスト会")
            _insert_detail_row(
                conn, 7, ruid, ruid, job_id, 5, 0,
                {
                    "donor_category": "会合費",
                    "payer_or_payee": "株式会社テスト",
                    "amount": 100000,
                    "row_kind": "detail",
                },
                "2026-12-13T00:00:00Z",
                page_category="2.法人その他の団体",
            )
            row = conn.execute("SELECT donor_category FROM form_07_donations WHERE report_uid=?", (ruid,)).fetchone()
            self.assertEqual(row["donor_category"], "法人その他の団体")
        finally:
            conn.close()

    def test_candidate_name_guard_does_not_overwrite_local_politician(self):
        """Local/unregistered politicians must NOT be overwritten when rep is not in core_politicians."""
        conn = _make_mem_db()
        try:
            ruid = 3001
            job_id = _seed_report_shell(conn, ruid, "下野幸助後援会")
            conn.execute(
                """
                INSERT INTO form_01_cover(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    org_name_raw, representative_name_raw, diet_candidate_name
                ) VALUES (?, ?, ?, 1, 0, '2026-12-13T00:00:00Z', 'しもの幸助後援会', '下野 幸助', '下野 幸助')
                """,
                (ruid, ruid, job_id),
            )
            act = verify_and_repair_diet_candidate_name(conn, ruid)
            self.assertIsNone(act)
            row = conn.execute("SELECT diet_candidate_name FROM form_01_cover WHERE report_uid=?", (ruid,)).fetchone()
            self.assertEqual(row["diet_candidate_name"], "下野 幸助")
        finally:
            conn.close()

    def test_wave2a_t1d_chained_subtotal_and_category_repair(self):
        """T1d: s7_all == d_tot with d_sub=None chains subtotal repair into Step (c)."""
        conn = _make_mem_db()
        try:
            ruid = 4001
            job_id = _seed_report_shell(conn, ruid, "T1dテスト")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', NULL, 49380000, 430000, NULL, NULL, 64451710)
                """,
                (ruid, ruid, job_id),
            )
            for cat, amt in (("個人", 14641710), ("法人その他の団体", 49380000), ("政治団体", 430000)):
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail',?,?,?)",
                    (ruid, ruid, job_id, 5, cat, f"{cat}A", amt),
                )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_subtotal"], 64451710)
            self.assertEqual(f2["donation_individual"], 14641710)
            ev = evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))
            self.assertTrue(ev["all_ok"])
        finally:
            conn.close()

    def test_wave2a_t1e_total_repaired_from_subtotal(self):
        """T1e: parts == d_sub == s7_all (>0) and no anon repairs corrupted d_tot."""
        conn = _make_mem_db()
        try:
            ruid = 4002
            job_id = _seed_report_shell(conn, ruid, "T1eテスト")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 8530000, 0, 0, 8530000, 0, 8000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','個人A',8530000)",
                (ruid, ruid, job_id, 5),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_total"], 8530000)
            ev = evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))
            self.assertTrue(ev["all_ok"])
        finally:
            conn.close()

    def test_wave2a_t1ab_zero_report_lt1000_noise_only(self):
        """T1a/T1b: zero-donation reports clear <1000 OCR noise only and leave >=1000 untouched."""
        conn = _make_mem_db()
        try:
            ruid1 = 4003
            j1 = _seed_report_shell(conn, ruid1, "T1ab_ノイズのみ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 198, NULL, 111, NULL, 13, NULL)
                """,
                (ruid1, ruid1, j1),
            )
            reconcile_form02_and_form07_by_category(conn, ruid1)
            f2_1 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid1,)).fetchone())
            self.assertEqual(f2_1["donation_individual"], 0)
            self.assertEqual(f2_1["donation_political_org"], 0)
            self.assertEqual(f2_1["donation_anonymous"], 0)
            self.assertTrue(evaluate_donation_5checks(f2_1, _load_s7_totals_by_category(conn, ruid1))["all_ok"])

            ruid2 = 4004
            j2 = _seed_report_shell(conn, ruid2, "T1b_1000以上保持")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', NULL, NULL, 100000, NULL, NULL, NULL)
                """,
                (ruid2, ruid2, j2),
            )
            reconcile_form02_and_form07_by_category(conn, ruid2)
            f2_2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid2,)).fetchone())
            self.assertEqual(f2_2["donation_political_org"], 100000)
        finally:
            conn.close()

    def test_wave2a_t1f_extra_digit_and_anon_dup_subtotal(self):
        """T1f: extra leading/trailing OCR digits (1135000 -> 135000) and anon == subtotal == total."""
        conn = _make_mem_db()
        try:
            ruid = 4005
            job_id = _seed_report_shell(conn, ruid, "T1fテスト")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 10, 110, 1135000, 135000, 135000, 135000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','政治団体','団体A',135000)",
                (ruid, ruid, job_id, 5),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_individual"], 0)
            self.assertEqual(f2["donation_corp"], 0)
            self.assertEqual(f2["donation_political_org"], 135000)
            self.assertEqual(f2["donation_anonymous"], 0)
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave2a_t4d_internal_blank_noise(self):
        """T4d: single <1000 internal noise cleared when remaining two sum strictly to d_sub."""
        conn = _make_mem_db()
        try:
            ruid = 4006
            job_id = _seed_report_shell(conn, ruid, "T4d内部ノイズ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 18821956, 215000, 6, 19036956, 0, 19036956)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_political_org"], 0)
            ev = evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))
            self.assertTrue(ev["ok1"])
            self.assertTrue(ev["ok2"])
        finally:
            conn.close()

    def test_wave2b_impossible_amount_sanitizer_and_insert_guard(self):
        """Wave 2B: date-concat >=1B and individual detail >20M are nulled and rejected on insert."""
        conn = _make_mem_db()
        try:
            ruid = 4007
            job_id = _seed_report_shell(conn, ruid, "超高額サニタイズ")
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','A',791079107627)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,1,'2026-12-13T00:00:00Z','detail','個人','B',25000000)",
                (ruid, ruid, job_id, 5),
            )
            acts = sanitize_form07_impossible_amounts(conn, ruid)
            self.assertEqual(len(acts), 2)
            rows = conn.execute("SELECT amount, confidence_flags FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertIsNone(rows[0]["amount"])
            self.assertIn("OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:791079107627", rows[0]["confidence_flags"])
            self.assertIsNone(rows[1]["amount"])
            self.assertIn("OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:25000000", rows[1]["confidence_flags"])
            pj = conn.execute("SELECT needs_review FROM page_jobs WHERE job_id=?", (job_id,)).fetchone()
            self.assertEqual(pj["needs_review"], 1)

            # Also verify _insert_detail_row rejects impossible amount at insert time
            _insert_detail_row(
                conn, 7, ruid, ruid, job_id, 6, 0,
                {"donor_category": "個人", "payer_or_payee": "C", "amount": 784071307226, "row_kind": "detail"},
                "2026-12-13T00:00:00Z",
            )
            ins_row = conn.execute("SELECT amount, confidence_flags FROM form_07_donations WHERE report_uid=? AND page_no=6", (ruid,)).fetchone()
            self.assertIsNone(ins_row["amount"])
            self.assertIn("OUTLIER_IMPOSSIBLE_AMOUNT_REJECTED:784071307226", ins_row["confidence_flags"])
        finally:
            conn.close()

    def test_wave2c_nonstandard_category_cleanup(self):
        """Wave 2C: normalizable labels become statutory categories; garbage strings become NULL."""
        conn = _make_mem_db()
        try:
            ruid = 4008
            job_id = _seed_report_shell(conn, ruid, "非標準区分")
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','1.個人','個人A',100000)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,1,'2026-12-13T00:00:00Z','detail','会合費','店舗A',5000)",
                (ruid, ruid, job_id, 5),
            )
            acts = cleanup_form07_nonstandard_categories(conn, ruid)
            self.assertEqual(len(acts), 2)
            rows = conn.execute("SELECT donor_category, confidence_flags FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertEqual(rows[0]["donor_category"], "個人")
            self.assertIsNone(rows[1]["donor_category"])
            self.assertIn("NONSTANDARD_CATEGORY_CLEARED:会合費", rows[1]["confidence_flags"])
        finally:
            conn.close()

    def test_wave3a_form02_impossible_amount_sanitizer(self):
        """Wave 3A: >=10B and >=1B exceeding sub-1B income are nulled and flagged."""
        conn = _make_mem_db()
        try:
            ruid = 5001
            job_id = _seed_report_shell(conn, ruid, "Wave3A異常値")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    income_current_year, donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 5000000, 400004000000, 0, 1200000000, NULL, 0, 802005157820)
                """,
                (ruid, ruid, job_id),
            )
            acts = sanitize_form02_impossible_amounts(conn, ruid)
            self.assertEqual(len(acts), 3)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertIsNone(f2["donation_individual"])
            self.assertIsNone(f2["donation_political_org"])
            self.assertIsNone(f2["donation_total"])
            self.assertIn("OUTLIER_F02_IMPOSSIBLE_AMOUNT_CLEARED:donation_total:802005157820", f2["confidence_flags"])
            pj = conn.execute("SELECT needs_review FROM page_jobs WHERE job_id=?", (job_id,)).fetchone()
            self.assertEqual(pj["needs_review"], 1)
        finally:
            conn.close()

    def test_wave3b_zero_income_verified_by_carryover(self):
        """Wave 3B: income_current_year==0 verified by carry_over_prev==total_income clears spurious noise."""
        conn = _make_mem_db()
        try:
            ruid = 5002
            job_id = _seed_report_shell(conn, ruid, "Wave3B収入ゼロ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 500000, 0, 500000, 100, 1000, 120000, 121000, 10, 1500)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            for col in ("donation_individual", "donation_corp", "donation_political_org", "donation_subtotal", "donation_anonymous", "donation_total"):
                self.assertEqual(f2[col], 0)
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])

            # Guard: carry_over_prev == 0 == total_income (column-index misparse) must NOT zero real donations
            ruid_guard = 50021
            j_g = _seed_report_shell(conn, ruid_guard, "Wave3B_0誤読ガード")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 0, 0, 0, 656367, 0, 0, 656367, NULL, 656367)
                """,
                (ruid_guard, ruid_guard, j_g),
            )
            reconcile_form02_and_form07_by_category(conn, ruid_guard)
            f2_g = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid_guard,)).fetchone())
            self.assertEqual(f2_g["donation_individual"], 656367)
            self.assertEqual(f2_g["donation_subtotal"], 656367)
        finally:
            conn.close()

    def test_wave3c_income_identity_restores_all_donation_fields(self):
        """Wave 3C: other_inc + s7_all == income_current_year restores missing/wrong form_02 donation fields."""
        conn = _make_mem_db()
        try:
            ruid = 5003
            job_id = _seed_report_shell(conn, ruid, "Wave3C収入恒等式")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income, dues_amount,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 100000, 1703000, 1803000, 1000000, 703000, 10, 0, 703010, NULL, 703000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','個人A',703000)",
                (ruid, ruid, job_id, 5),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_corp"], 0)
            self.assertEqual(f2["donation_subtotal"], 703000)
            self.assertEqual(f2["donation_total"], 703000)
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave3d_c1_ok_income_identity_fixes_c2(self):
        """Wave 3D: C1 OK and other_inc + d_sub == cur_inc repairs corrupted d_tot / spurious d_anon."""
        conn = _make_mem_db()
        try:
            ruid = 5004
            job_id = _seed_report_shell(conn, ruid, "Wave3D_C2修復")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    income_current_year, dues_amount,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 344000, 100000, 40000, 0, 204000, 244000, NULL, 244)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_total"], 244000)
            ev = evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))
            self.assertTrue(ev["ok1"])
            self.assertTrue(ev["ok2"])
        finally:
            conn.close()

    def test_wave3e_t1d_2of3_cats_match_repairs_subtotal_and_3rd_cat(self):
        """Wave 3E: s7_all == d_tot with >=2 categories matching s7 repairs mismatched d_sub and remaining cat."""
        conn = _make_mem_db()
        try:
            ruid = 5005
            job_id = _seed_report_shell(conn, ruid, "Wave3E_T1d拡張")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 4860000, 360000, 110000000, 115220000, 0, 16220000)
                """,
                (ruid, ruid, job_id),
            )
            for cat, amt in (("個人", 4860000), ("法人その他の団体", 360000), ("政治団体", 11000000)):
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail',?,?,?)",
                    (ruid, ruid, job_id, 5, cat, f"{cat}A", amt),
                )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_subtotal"], 16220000)
            self.assertEqual(f2["donation_political_org"], 11000000)
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave3f_s2_c1c2_ok_zeroes_spurious_other_aggregate_ge1000(self):
        """Wave 3F: when form_02 passes C1 & C2 and s7_detail == s2_cat, clear >=1000 other_aggregate noise."""
        conn = _make_mem_db()
        try:
            ruid = 5006
            job_id = _seed_report_shell(conn, ruid, "Wave3F_その他寄附除去")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 1820000, 0, 0, 1820000, 0, 1820000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','個人A',1820000)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,1,'2026-12-13T00:00:00Z','other_aggregate','個人','その他の寄附',820000)",
                (ruid, ruid, job_id, 5),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            oth = conn.execute("SELECT amount, confidence_flags FROM form_07_donations WHERE report_uid=? AND row_kind='other_aggregate'", (ruid,)).fetchone()
            self.assertEqual(oth["amount"], 0)
            self.assertIn("NOISE_OTHER_AGGREGATE_ZEROED_DETAIL_EXACT:820000", oth["confidence_flags"])
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave4a_split_box_amount_date_recovery_and_insert(self):
        """Wave 4A: split-box amount+era-date concat (600007612 / Wave2B-cleared 500007121) is recovered cleanly."""
        conn = _make_mem_db()
        try:
            ruid = 6001
            job_id = _seed_report_shell(conn, ruid, "Wave4A分割枠")
            conn.execute(
                """
                INSERT INTO form_07_donations(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    row_kind, donor_category, donor_name_raw, amount, raw_text
                ) VALUES (?, ?, ?, 5, 0, '2026-12-13T00:00:00Z', 'detail', '法人その他の団体', '株式会社 旭振興', 600007612,
                '株式会社 旭振興 | 6 | 0 | 0 | 0 | 0 | 7 | 6 | 12 | 熊本市東区小山4-6-1 | 坂田 誠治')
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                """
                INSERT INTO form_07_donations(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    row_kind, donor_category, donor_name_raw, amount, raw_text, confidence_flags
                ) VALUES (?, ?, ?, 5, 1, '2026-12-13T00:00:00Z', 'detail', '個人', '支援者B', NULL,
                '支援者B | 5 | 0 | 0 | 0 | 0 | 7 | 1 | 21 | 熊本市', ?)
                """,
                (ruid, ruid, job_id, json.dumps(["OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:500007121"])),
            )
            acts = recover_form07_split_amount_date(conn, ruid)
            self.assertEqual(len(acts), 2)
            rows = conn.execute("SELECT amount, date_str, date_iso, confidence_flags FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertEqual(rows[0]["amount"], 60000)
            self.assertEqual(rows[0]["date_str"], "R7/6/12")
            self.assertEqual(rows[0]["date_iso"], "2025-06-12")
            self.assertIn("RECOVERED_SPLIT_AMOUNT_DATE:600007612->60000", rows[0]["confidence_flags"])

            self.assertEqual(rows[1]["amount"], 50000)
            self.assertEqual(rows[1]["date_str"], "R7/1/21")
            self.assertNotIn("OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED", rows[1]["confidence_flags"])
            self.assertIn("RECOVERED_SPLIT_AMOUNT_DATE:500007121->50000", rows[1]["confidence_flags"])

            # Verify _insert_detail_row also recovers at insert time
            _insert_detail_row(
                conn, 7, ruid, ruid, job_id, 6, 0,
                {
                    "donor_category": "法人その他の団体",
                    "payer_or_payee": "株式会社 テスト",
                    "amount": 600007519,
                    "row_kind": "detail",
                    "raw_text": "株式会社 テスト | 6 | 0 | 0 | 0 | 0 | 7 | 5 | 19 | 熊本市",
                },
                "2026-12-13T00:00:00Z",
            )
            ins = conn.execute("SELECT amount, date_str, confidence_flags FROM form_07_donations WHERE report_uid=? AND page_no=6", (ruid,)).fetchone()
            self.assertEqual(ins["amount"], 60000)
            self.assertEqual(ins["date_str"], "R7/5/19")
            self.assertIn("RECOVERED_SPLIT_AMOUNT_DATE:600007519->60000", ins["confidence_flags"])
        finally:
            conn.close()

    def test_wave4b_leaked_subtotal_reclassification(self):
        """Wave 4B: leaked page_subtotal/total lines are reclassified, real org names containing 小計/計 are skipped."""
        conn = _make_mem_db()
        try:
            ruid = 6002
            job_id = _seed_report_shell(conn, ruid, "Wave4B小計再分類")
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','この頁の小筆',100000)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,1,'2026-12-13T00:00:00Z','detail','個人','合 計',200000)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,2,'2026-12-13T00:00:00Z','detail','法人その他の団体','株式会社小計商事',50000)",
                (ruid, ruid, job_id, 5),
            )
            acts = reclassify_form07_leaked_subtotals(conn, ruid)
            self.assertEqual(len(acts), 2)
            rows = conn.execute("SELECT row_kind FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertEqual(rows[0]["row_kind"], "page_subtotal")
            self.assertEqual(rows[1]["row_kind"], "total")
            self.assertEqual(rows[2]["row_kind"], "detail")
        finally:
            conn.close()

    def test_wave4c_duplicate_page_by_category_superseded(self):
        """Wave 4C: identical earlier duplicate page within one category is suppressed to match その2."""
        conn = _make_mem_db()
        try:
            ruid = 6003
            job_id = _seed_report_shell(conn, ruid, "Wave4C重複頁")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 300000, 0, 0, 300000, 0, 300000)
                """,
                (ruid, ruid, job_id),
            )
            for pno in (5, 6):
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,date_str,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','寄附者A','R7.5.1',300000)",
                    (ruid, ruid, job_id, pno),
                )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
            r5 = conn.execute("SELECT row_kind FROM form_07_donations WHERE report_uid=? AND page_no=5", (ruid,)).fetchone()
            self.assertEqual(r5["row_kind"], "total")
        finally:
            conn.close()

    def test_wave4d_category_subset_sum_uid381_pattern(self):
        """Wave 4D: per-category subset-sum trims R.M.D date-suffix digits (uid=381 pattern) to match その2."""
        conn = _make_mem_db()
        try:
            ruid = 6004
            job_id = _seed_report_shell(conn, ruid, "Wave4D_SubsetSum")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 0, 210000, 0, 210000, 0, 210000)
                """,
                (ruid, ruid, job_id),
            )
            samples = [
                ("中央整備保障株式会社", 30000028, "中央整備保障株式会社 | 30 | 000 | R.10.28 | 住所"),
                ("IC&C 株式会社", 72000163, "IC&C 株式会社 | 72 | 000 | R. 11.63 | 住所"),
                ("日本建設技術株式会社", 72000128, "日本建設技術株式会社 | 72 | 000 | R. 11.28 | 住所"),
                ("松浦通運株式会社", 36000011, "松浦通運株式会社 | 3.6 | 000 | R 0.11 | 住所"),
            ]
            for idx, (nm, amt, rt) in enumerate(samples):
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount,raw_text) VALUES (?,?,?,?,?,'2026-12-13T00:00:00Z','detail','法人その他の団体',?,?,?)",
                    (ruid, ruid, job_id, 3, idx, nm, amt, rt),
                )
            reconcile_form02_and_form07_by_category(conn, ruid)
            amts = [r["amount"] for r in conn.execute("SELECT amount FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()]
            self.assertEqual(amts, [30000, 72000, 72000, 36000])
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave4e_zero_tot_tiny_noise(self):
        """Wave 4E: d_tot==0 and s7_all==0 with <100 OCR noise clears all tiny noise fields."""
        conn = _make_mem_db()
        try:
            ruid = 6005
            job_id = _seed_report_shell(conn, ruid, "Wave4E極小ノイズ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 10, NULL, NULL, 10, 0, 0)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["donation_individual"], 0)
            self.assertEqual(f2["donation_subtotal"], 0)
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave5a_r7_and_spaced_split_box_recovery(self):
        """Wave 5A: split-box recovery handles spaced digit cells ('5 0', '2 2'), '| R7 |', and joined '12 22'."""
        conn = _make_mem_db()
        try:
            ruid = 7001
            job_id = _seed_report_shell(conn, ruid, "Wave5A拡張分割枠")
            cases = [
                ("長井商事 (株)", 500007822, "長井商事 (株) | 5 0 | 0 | 0 | 0 | 7 | 8 | 2 2 | 天草"),
                ("(株) センターリバー", 120000930, "(株) センターリバー | 1 | 2 | 0 | 0 | 0 | 0 | R7 | 9 | 30 | 熊本"),
                ("(株)東亜建設コンサルタント", 240000222, "(株)東亜建設コンサルタント | 2 4 0 | 0 0 0 | R7 | 12 22 | 熊本"),
                ("森本真", 94724, "森本真 | 9 4 | 7 | 2 4 | 令和7.3.31 | 兵庫県神戸市"),
            ]
            for idx, (nm, amt, rt) in enumerate(cases):
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount,raw_text) VALUES (?,?,?,?,?,'2026-12-13T00:00:00Z','detail','法人その他の団体',?,?,?)",
                    (ruid, ruid, job_id, 5, idx, nm, amt, rt),
                )
            acts = recover_form07_split_amount_date(conn, ruid)
            self.assertEqual(len(acts), 3)
            rows = conn.execute("SELECT amount, date_str FROM form_07_donations WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertEqual([(r["amount"], r["date_str"]) for r in rows], [(50000, "R7/8/22"), (120000, "R7/9/30"), (240000, "R7/12/22"), (94724, None)])
        finally:
            conn.close()

    def test_wave5b_t1_slot_permutation(self):
        """Wave 5B: shifted category slots matching exact nonzero multiset align with その7."""
        conn = _make_mem_db()
        try:
            ruid = 7002
            job_id = _seed_report_shell(conn, ruid, "Wave5Bスロットずれ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 0, 190000, 5000000, 5190000, 0, 5190000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute("INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','A',5000000)", (ruid, ruid, job_id, 5))
            conn.execute("INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','法人その他の団体','B',190000)", (ruid, ruid, job_id, 6))
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual((f2["donation_individual"], f2["donation_corp"], f2["donation_political_org"]), (5000000, 190000, 0))
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave5c_t1_blank_and_subtotal_spillover(self):
        """Wave 5C: blank category breakdown or subtotal spillover into adjacent slot resolves cleanly."""
        conn = _make_mem_db()
        try:
            ruid = 7003
            job_id = _seed_report_shell(conn, ruid, "Wave5C小計流入")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', NULL, 540000, 696000, 696000, NULL, 696000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute("INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','個人','A',156000)", (ruid, ruid, job_id, 5))
            conn.execute("INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,donor_category,donor_name_raw,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','法人その他の団体','B',540000)", (ruid, ruid, job_id, 6))
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual((f2["donation_individual"], f2["donation_corp"], f2["donation_political_org"]), (156000, 540000, 0))
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave5d_other_inc_eq_cur_inc_zeroes_donations(self):
        """Wave 5D: when other_inc == income_current_year (>0) verified by carryover, clear donation noise."""
        conn = _make_mem_db()
        try:
            ruid = 7004
            job_id = _seed_report_shell(conn, ruid, "Wave5D他収入100%")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income, dues_amount,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 100000, 500000, 600000, 500000, 1000, NULL, NULL, 1000, NULL, 1000)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual((f2["donation_individual"], f2["donation_subtotal"], f2["donation_total"]), (0, 0, 0))
            self.assertTrue(evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))["all_ok"])
        finally:
            conn.close()

    def test_wave5e_income_identity_confirms_calc_over_sub(self):
        """Wave 5E: income identity confirms calc=(di+dc+dp) over digit-corrupted d_sub == d_tot."""
        conn = _make_mem_db()
        try:
            ruid = 7005
            job_id = _seed_report_shell(conn, ruid, "Wave5E小計桁修正")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income, dues_amount,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 50000, 273066, 323066, 200000, 73066, 0, 0, 7306656, 0, 7306656)
                """,
                (ruid, ruid, job_id),
            )
            reconcile_form02_and_form07_by_category(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual((f2["donation_subtotal"], f2["donation_total"]), (73066, 73066))
            ev = evaluate_donation_5checks(f2, _load_s7_totals_by_category(conn, ruid))
            self.assertTrue(ev["ok1"])
            self.assertTrue(ev["ok2"])
        finally:
            conn.close()


class SummaryIncomeBreakdownAndPartyTests(unittest.TestCase):
    def test_repair_form02_seki_yoshihiro_patterns(self):
        """Leading border digit '1' on income_current_year + zero-expense carryover leak are repaired."""
        conn = _make_mem_db()
        try:
            ruid = 8001
            job_id = _seed_report_shell(conn, ruid, "関よしひろ囲む会")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income,
                    total_expense, carry_over_next, confidence_flags
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z',
                    2347716, 12822, 2350538, 2350538, 2350538,
                    '["SUMMARY_INCOME_MISMATCH:calc=2360538,total=2350538,diff=10000"]')
                """,
                (ruid, ruid, job_id),
            )
            acts = repair_form02_summary_identities(conn, ruid)
            self.assertEqual(len(acts), 2)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["income_current_year"], 2822)
            self.assertEqual(f2["total_expense"], 0)
            self.assertNotIn("SUMMARY_INCOME_MISMATCH", f2["confidence_flags"] or "")
            self.assertIn("AUTO_REPAIRED_LEADING_DIGIT_INCOME:12822->2822", f2["confidence_flags"] or "")
            self.assertIn("AUTO_REPAIRED_ZERO_EXPENSE_CARRYOVER:2350538->0", f2["confidence_flags"] or "")
        finally:
            conn.close()

    def test_repair_form02_does_not_zero_expense_when_details_exist(self):
        """Pattern B must NOT zero total_expense when form_14 has positive expenses."""
        conn = _make_mem_db()
        try:
            ruid = 8002
            job_id = _seed_report_shell(conn, ruid, "有支出団体")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income,
                    total_expense, carry_over_next
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z', 0, 100000, 100000, 100000, 100000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_14_ordinary_expenses(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail',50000)",
                (ruid, ruid, job_id, 10),
            )
            acts = repair_form02_summary_identities(conn, ruid)
            self.assertEqual(acts, [])
            f2 = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone()
            self.assertEqual(f2["total_expense"], 100000)
        finally:
            conn.close()

    def test_son2_dues_ocr_misread_and_form06_under_100k(self):
        """son2 handles 金|類 OCR noise for dues_amount; form_06 handles 1件10万円未満のもの."""
        grid2 = [
            [("1 個人の負担する党費又は会費", 0.99), ("金", 0.99), ("類", 0.99), ("896", 0.99), ("400", 0.99)],
            [("員数", 0.99), ("180", 0.99), ("人", 0.99)],
        ]
        s2 = parse_son2_summary_structured(grid2)
        self.assertEqual(s2.get("dues_amount"), 896400)

        grid6 = [
            [("摘要", 0.99), ("金額", 0.99), ("備考", 0.99)],
            [("利息", 0.99), ("102", 0.99), ("086", 0.99)],
            [("1件10万円未満のもの", 0.99), ("192", 0.99), ("615", 0.99)],
            [("合計", 0.99), ("294", 0.99), ("701", 0.99)],
        ]
        rows6, _tot6 = parse_form_detail_grid(6, grid6)
        oth = [r for r in rows6 if r.get("row_kind") == "other_aggregate"]
        self.assertEqual(len(oth), 1)
        self.assertEqual(oth[0]["item_name"], "その他の収入")
        self.assertEqual(oth[0]["amount_candidates"], [192615])
        det6 = [r for r in rows6 if r.get("amount_candidates") and not r.get("row_kind")]
        self.assertEqual(det6[0]["item_name"], "利息")
        self.assertEqual(det6[0]["amount_candidates"], [102086])

    def test_validate_income_breakdown_sync_and_mismatch(self):
        """Hyogo 3rd branch 84,983,338 breakdown syncs from forms 03/06 cleanly; mismatch flags review."""
        conn = _make_mem_db()
        try:
            ruid = 8003
            job_id = _seed_report_shell(conn, ruid, "自由民主党兵庫県第三選挙区支部")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    income_current_year, dues_amount, grant_income_total,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z',
                    84983338, 896400, 14899007, 0, 10774000, 0, 10774000, 0, 10774000)
                """,
                (ruid, ruid, job_id),
            )
            conn.execute(
                "INSERT INTO form_03_business_income(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,business_type,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','パーティー',58068010)",
                (ruid, ruid, job_id, 3),
            )
            conn.execute(
                "INSERT INTO form_06_other_income(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,summary_text,amount) VALUES (?,?,?,?,0,'2026-12-13T00:00:00Z','detail','利息',153306)",
                (ruid, ruid, job_id, 5),
            )
            conn.execute(
                "INSERT INTO form_06_other_income(report_uid,file_id,job_id,page_no,row_index,extracted_at,row_kind,summary_text,amount) VALUES (?,?,?,?,1,'2026-12-13T00:00:00Z','other_aggregate','その他の収入',192615)",
                (ruid, ruid, job_id, 5),
            )
            validate_income_breakdown_consistency(conn, ruid)
            f2 = dict(conn.execute("SELECT * FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["business_income_total"], 58068010)
            self.assertEqual(f2["other_income_total"], 345921)
            self.assertNotIn("INCOME_BREAKDOWN_MISMATCH", f2["confidence_flags"] or "")

            # Now introduce discrepancy and ensure mismatch flag + needs_review=1
            conn.execute("UPDATE form_02_summary SET dues_amount = 0 WHERE report_uid = ?", (ruid,))
            validate_income_breakdown_consistency(conn, ruid)
            f2b = conn.execute("SELECT confidence_flags FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone()
            self.assertIn("INCOME_BREAKDOWN_MISMATCH", f2b["confidence_flags"] or "")
            pj = conn.execute("SELECT needs_review FROM page_jobs WHERE job_id=?", (job_id,)).fetchone()
            self.assertEqual(pj["needs_review"], 1)
        finally:
            conn.close()

    def test_errata_sheet_skipped_and_form11_12_guards(self):
        """Errata sheet is treated as attachment; form_11/12 enforce statutory categories and outlier limits."""
        self.assertTrue(_is_non_form_attachment("訂正後 その3 事業収入 その7 寄附 その14 経費 その15 政治活動費"))

        conn = _make_mem_db()
        try:
            ruid = 8004
            job_id = _seed_report_shell(conn, ruid, "パーティー検証団体")
            now = "2026-12-13T00:00:00Z"
            # Leaked expenditure row into form_11 -> nulled
            _insert_detail_row(
                conn, 11, ruid, ruid, job_id, 10, 0,
                {"row_kind": "detail", "item_name": "1経常経費 (1)人件費", "payer_or_payee": "会場代", "amount": 101928689},
                now,
            )
            # Leaked header text + concatenated timestamp amount -> nulled
            _insert_detail_row(
                conn, 11, ruid, ruid, job_id, 10, 1,
                {"row_kind": "detail", "payer_or_payee": "(11)政治資金パーティーの対", "amount": 108122724267},
                now, page_category="個人",
            )
            # Valid corporate party payment -> preserved
            _insert_detail_row(
                conn, 11, ruid, ruid, job_id, 13, 2,
                {"row_kind": "detail", "payer_or_payee": "株式会社サンプル", "amount": 300000},
                now, page_category="法人その他の団体",
            )
            # Valid form_12 mediated payment -> preserved
            _insert_detail_row(
                conn, 12, ruid, ruid, job_id, 15, 0,
                {"row_kind": "detail", "payer_or_payee": "日本医師連盟", "amount": 500000},
                now, page_category="政治団体",
            )
            rows11 = conn.execute("SELECT row_index, payer_category, amount FROM form_11_party_payments WHERE report_uid=? ORDER BY row_index", (ruid,)).fetchall()
            self.assertIsNone(rows11[0]["payer_category"])
            self.assertIsNone(rows11[0]["amount"])
            self.assertIsNone(rows11[1]["amount"])
            self.assertEqual((rows11[2]["payer_category"], rows11[2]["amount"]), ("法人その他の団体", 300000))

            rows12 = conn.execute("SELECT mediator_category, amount FROM form_12_party_mediation WHERE report_uid=?", (ruid,)).fetchall()
            self.assertEqual((rows12[0]["mediator_category"], rows12[0]["amount"]), ("政治団体", 500000))
        finally:
            conn.close()

    def test_validate_page_rows_ignores_empty_headers_in_subset_sum(self):
        """Empty table header rows must not abort subset-sum resolution of multi-candidate rows."""
        raw_rows = [
            {"section_type": "その3", "item_name": "(3) 機関紙誌の発行その他の事業による収入", "amount_candidates": [], "confidence": 0.99},
            {"section_type": "その3", "item_name": "行番号", "amount_candidates": [], "confidence": 0.99},
            {"section_type": "その3", "item_name": "パーティーA", "amount_candidates": [8290000, 1118290000], "confidence": 0.99},
            {"section_type": "その3", "item_name": "パーティーB", "amount_candidates": [12626480, 626480], "confidence": 0.99},
            {"section_type": "その3", "item_name": "パーティーC", "amount_candidates": [540000], "confidence": 0.99},
        ]
        out_rows, review = validate_page_rows(raw_rows, page_total=8290000 + 12626480 + 540000)
        self.assertEqual([r["amount"] for r in out_rows], [None, None, 8290000, 12626480, 540000])
        self.assertEqual(review, 0)

    def test_validate_income_breakdown_zeroes_spurious_sub1000_dues(self):
        """When verified income components equal income_current_year, clear <1000 dues noise."""
        conn = _make_mem_db()
        try:
            ruid = 8005
            job_id = _seed_report_shell(conn, ruid, "関よしひろ会費ノイズ")
            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    carry_over_prev, income_current_year, total_income,
                    dues_amount, dues_member_count, other_income_total,
                    donation_individual, donation_corp, donation_political_org,
                    donation_subtotal, donation_anonymous, donation_total,
                    confidence_flags
                ) VALUES (?, ?, ?, 2, 0, '2026-12-13T00:00:00Z',
                    2347716, 2822, 2350538, 100, NULL, 2822, 0, 0, 0, 0, 0, 0,
                    '["INCOME_BREAKDOWN_MISMATCH:calc=2922,income=2822,diff=100"]')
                """,
                (ruid, ruid, job_id),
            )
            validate_income_breakdown_consistency(conn, ruid)
            f2 = dict(conn.execute("SELECT dues_amount, confidence_flags FROM form_02_summary WHERE report_uid=?", (ruid,)).fetchone())
            self.assertEqual(f2["dues_amount"], 0)
            self.assertNotIn("INCOME_BREAKDOWN_MISMATCH", f2["confidence_flags"] or "")
            self.assertIn("AUTO_REPAIRED_NOISE_DUES_ZEROED:100->0", f2["confidence_flags"] or "")
        finally:
            conn.close()

    def test_enrich_file_rows_only_unenriched_skips_non_counterparty_and_existing(self):
        """L1 differential enrich skips forms 3/6 and pre-enriched form 7, processing only unenriched form 4/12."""
        from pipeline.cleansing.abr_geocoder import ParsedAddressParts

        class _StubAddr:
            def resolve(self, compact_addr: str) -> ParsedAddressParts:
                if "東京都" in (compact_addr or ""):
                    return ParsedAddressParts("東京都", "千代田区", "", compact_addr)
                return ParsedAddressParts("", "", "", compact_addr or "")

        class _StubCorp:
            def resolve_corporate_number(self, *args, **kwargs):
                return None

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            init_batch_schema(conn)
            conn.execute(
                "INSERT INTO pdf_files(file_id, file_path, file_hash, total_pages, registered_at) VALUES (1, 'a.pdf', 'h1', 4, '2026-12-13T00:00:00Z')"
            )
            for jid, pno, fno in ((1, 3, 3), (2, 4, 4), (3, 5, 6), (4, 6, 7)):
                conn.execute(
                    "INSERT INTO page_jobs(job_id, file_id, page_no, status, detected_form_no, updated_at) VALUES (?, 1, ?, 'done', ?, '2026-12-13T00:00:00Z')",
                    (jid, pno, fno),
                )
            # Form 3 (no counterparty): unenriched -> must be skipped
            conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, address, occupation) "
                "VALUES (1, 1, 1, 3, 'その3(事業収入)', 'パーティー', 100000, NULL, NULL, NULL, NULL)"
            )
            # Form 4 (loan counterparty): unenriched -> MUST be enriched
            conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, address, occupation) "
                "VALUES (2, 2, 1, 4, 'その4(借入金)', NULL, 500000, 'R7.1.1', 'テスト銀行', '東京都千代田区1-1', '法人')"
            )
            # Form 6 (other income): unenriched -> must be skipped
            conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, address, occupation) "
                "VALUES (3, 3, 1, 5, 'その6(その他の収入)', '利息', 2000, NULL, NULL, NULL, NULL)"
            )
            # Form 7 (already enriched): must NOT be overwritten
            conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, address, occupation, cleaned_payer_or_payee, entity_id, confidence_flags) "
                "VALUES (4, 4, 1, 6, 'その7(寄附の内訳)', NULL, 300000, 'R7.2.1', '既登録太郎', '東京都千代田区2-2', '会社員', 'PRESERVED_NAME', 'P999999999999', '[]')"
            )
            estats = enrich_file_rows(
                conn,
                1,
                address_resolver=_StubAddr(),
                corp_resolver=_StubCorp(),
                is_private=True,
                only_unenriched=True,
            )
            self.assertEqual(estats["enriched_rows"], 1)
            r2 = conn.execute("SELECT entity_id, cleaned_payer_or_payee FROM extracted_rows WHERE row_id=2").fetchone()
            self.assertTrue(r2["entity_id"])
            self.assertEqual(r2["cleaned_payer_or_payee"], "テスト銀行")
            r4 = conn.execute("SELECT entity_id, cleaned_payer_or_payee FROM extracted_rows WHERE row_id=4").fetchone()
            self.assertEqual(r4["cleaned_payer_or_payee"], "PRESERVED_NAME")
            self.assertEqual(r4["entity_id"], "P999999999999")
            r1 = conn.execute("SELECT confidence_flags FROM extracted_rows WHERE row_id=1").fetchone()
            self.assertEqual(r1["confidence_flags"], "[]")
        finally:
            conn.close()

    def test_sync_batch_only_forms_preserves_existing_and_backfills_dues(self):
        """sync_batch_db_to_base_db(only_forms=(3,6)) keeps form_07 untouched, inserts 3/6, and backfills dues."""
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            batch_p = os.path.join(td, "batch.db")
            base_p = os.path.join(td, "base.db")

            b_conn = sqlite3.connect(batch_p)
            b_conn.row_factory = sqlite3.Row
            init_batch_schema(b_conn)
            b_conn.execute(
                "INSERT INTO pdf_files(file_id, file_path, file_hash, total_pages, registered_at) "
                "VALUES (1, '2025_総務省_テスト支部.pdf', 'h1', 4, '2026-12-13T00:00:00Z')"
            )
            for jid, pno, fno, sj in (
                (1, 1, 1, json.dumps({"org_name_raw": "テスト支部", "fiscal_year": "R7"})),
                (2, 2, 2, json.dumps({"income_current_year": 350000, "dues_amount": 50000, "donation_corp": 100000, "donation_subtotal": 100000, "donation_total": 100000})),
                (3, 3, 3, None),
                (4, 4, 7, None),
            ):
                b_conn.execute(
                    "INSERT INTO page_jobs(job_id, file_id, page_no, status, detected_form_no, structured_json, updated_at) "
                    "VALUES (?, 1, ?, 'done', ?, ?, '2026-12-13T00:00:00Z')",
                    (jid, pno, fno, sj),
                )
            b_conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, item_name, amount) "
                "VALUES (1, 3, 1, 3, 'その3(事業収入)', 'パーティー開催', 200000)"
            )
            b_conn.execute(
                "INSERT INTO extracted_rows(row_id, job_id, file_id, page_no, section_type, payer_or_payee, amount, page_category) "
                "VALUES (2, 4, 1, 4, 'その7(寄附の内訳)', '株式会社A', 100000, '法人その他の団体')"
            )
            b_conn.commit()
            b_conn.close()

            # Initial full sync with dues_amount = NULL in batch form 2 -> simulate prior DB state
            sync_batch_db_to_base_db(batch_p, base_p, forms_mode="fundmesh", allow_pdf_fallback=False)
            t_conn = sqlite3.connect(base_p)
            t_conn.execute("UPDATE form_02_summary SET dues_amount = NULL, business_income_total = NULL")
            t_conn.execute("DELETE FROM form_03_business_income")
            t_conn.commit()
            t_conn.close()

            # Incremental sync ONLY for forms=(3, 6): preserves form_07, adds form_03, backfills dues, clears mismatch
            sync_batch_db_to_base_db(
                batch_p,
                base_p,
                forms_mode="fundmesh",
                only_forms=(3, 6),
                allow_pdf_fallback=False,
            )
            v_conn = sqlite3.connect(base_p)
            v_conn.row_factory = sqlite3.Row
            f3 = v_conn.execute("SELECT SUM(amount) FROM form_03_business_income").fetchone()[0]
            f7 = v_conn.execute("SELECT SUM(amount) FROM form_07_donations").fetchone()[0]
            f2 = dict(v_conn.execute("SELECT dues_amount, business_income_total, confidence_flags FROM form_02_summary").fetchone())
            v_conn.close()
            self.assertEqual(f3, 200000)
            self.assertEqual(f7, 100000)
            self.assertEqual(f2["dues_amount"], 50000)
            self.assertEqual(f2["business_income_total"], 200000)
            self.assertNotIn("INCOME_BREAKDOWN_MISMATCH", f2["confidence_flags"] or "")


if __name__ == "__main__":
    unittest.main()
