# -*- coding: utf-8 -*-
"""Unit & integration tests for Drop 60 (CR-BD-03): Base DB -> Master DB (2-tier) ETL."""

import csv
import json
import os
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.base_db import connect_base_db, init_base_db_schema
from pipeline.master_etl import sync_base_db_to_master_db
import political_funds_db as pfdb


def _write_test_data_js(path: str) -> None:
    payload = {
        "members": [
            {
                "id": "001",
                "name": "逢沢 一郎",
                "furigana": "あいさわ いちろう",
                "house": "衆議院",
                "party": "自民",
                "birthplace": "岡山県",
                "elections": 12,
                "gender": "男性",
                "profile_url": "https://example.com/001",
            }
        ]
    }
    with open(path, "w", encoding="utf-8") as f:
        f.write("window.DIET_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n")


class MasterEtlTest(unittest.TestCase):
    def test_base_to_master_etl_end_to_end_gates_entities_privacy_and_views(self):
        with tempfile.TemporaryDirectory() as tmpd:
            base_db = os.path.join(tmpd, "base.db")
            priv_db = os.path.join(tmpd, "private.db")
            pub_db = os.path.join(tmpd, "public.db")
            donors_js = os.path.join(tmpd, "donors.js")
            csv_dir = os.path.join(tmpd, "csv")
            data_js = os.path.join(tmpd, "data.js")
            pages_csv = os.path.join(tmpd, "pages.csv")
            _write_test_data_js(data_js)
            with open(pages_csv, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["都道府県", "年度", "区分", "遷移ルール", "URL", "備考"])

            # 1. Pre-seed private.db with existing R6 report and stale portal org_category
            p0 = pfdb.init_db(priv_db, is_private=True)
            with p0:
                pfdb.seed_prefectures(p0)
                pfdb.sync_politicians_from_data_js(p0, data_js)
                p0.execute(
                    "INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('テスト後援会', '全4区分入口（サブページへ分岐）', '13')"
                )
                oid0 = p0.execute("SELECT org_id FROM organizations WHERE org_name='テスト後援会'").fetchone()[0]
                p0.execute(
                    "INSERT INTO reports (org_id, fiscal_year, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, pdf_url, parse_status) VALUES (?, 'R6', 0, 100000, 100000, 0, 100000, 'https://example.com/r6.pdf', 'parsed')",
                    (oid0,),
                )
            p0.close()

            # 2. Populate Base DB with active/inactive revisions, multi-part, incomplete part, and entity alias promotion
            b = connect_base_db(base_db)
            init_base_db_schema(b)
            now = "2026-12-07T00:00:00Z"
            with b:
                b.executemany(
                    "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, corporate_number, private_address_key, status, merged_into_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [
                        ("U000000000001", "unidentified_corp", "テスト商事(株)", "テスト商事株式会社", "東京都", "13", "", "", "", "merged", "1234567890123", now, now),
                        ("1234567890123", "corporation", "テスト商事株式会社", "テスト商事株式会社", "東京都", "13", "", "1234567890123", "", "active", "", now, now),
                        ("P000000000001", "individual", "佐藤 花子", "佐藤花子", "東京都", "13", "会社役員", "", "東京都渋谷区桜丘1-2-3", "active", "", now, now),
                        ("D000000000001", "political_org", "自由民主党テスト支部", "自由民主党テスト支部", "東京都", "13", "", "", "", "active", "", now, now),
                        ("D000000000002", "political_org", "サンプル政策研究会", "サンプル政策研究会", "東京都", "00", "", "", "", "active", "", now, now),
                    ],
                )
                b.execute(
                    "INSERT INTO entity_id_aliases(old_entity_id, new_entity_id, reason, merged_at) VALUES ('U000000000001', '1234567890123', 'corporate_number_resolved', ?)",
                    (now,),
                )

                # uid=1: inactive superseded R7 revision
                b.execute("INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, filing_type, revision_no, is_active, created_at, updated_at) VALUES (1, '令和7年', '13', 'prefecture', 'R7|13|テスト後援会|regular|0', 'テスト後援会', 'regular', 0, 0, ?, ?)", (now, now))
                b.execute("INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (1, 1, 1, 1, '/tmp/old.pdf', 'h1', 1, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (1, 1, 1, 2, 'done', 0, ?)", (now,))
                b.execute("INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next) VALUES (1, 1, 1, 1, 0, ?, 0, 100, 100, 0, 100)", (now,))

                # uid=2: active 2-part R7 amendment report for テスト後援会
                b.execute("INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, org_entity_id, filing_type, revision_no, is_active, created_at, updated_at) VALUES (2, '令和7年', '13', 'prefecture', 'R7|13|テスト後援会|amendment|1', 'テスト後援会', 'D000000000009', 'amendment', 1, 1, ?, ?)", (now, now))
                b.execute("INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (2, 2, 1, 2, '/tmp/2025_東京都_テスト後援会（1／2）.pdf', 'h2', 2, ?)", (now,))
                b.execute("INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (3, 2, 2, 2, '/tmp/2025_東京都_テスト後援会（2／2）.pdf', 'h3', 2, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (2, 2, 1, 1, 'done', 0, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (3, 2, 2, 2, 'done', 0, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (4, 3, 1, 7, 'done', 0, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (5, 3, 2, 15, 'done', 0, ?)", (now,))

                b.execute(
                    "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, row_index, extracted_at, org_name_raw, representative_name_raw, treasurer_name_raw, is_diet_clause_1, diet_candidate_name, diet_public_office, org_entity_id) VALUES (2, 2, 2, 1, 0, ?, 'テスト後援会', '逢沢 一郎', '会計 次郎', 1, '逢沢 一郎', '衆議院議員', 'D000000000009')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, layout_variant, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, ordinary_expense_total, exp_personnel, exp_office, political_expense_total, exp_org_activity, exp_grants) VALUES (2, 2, 3, 2, 0, ?, 'prefecture', 100000, 1500000, 1600000, 800000, 800000, 300000, 200000, 100000, 500000, 200000, 300000)",
                    (now,),
                )
                # Donations + page_subtotal (page_subtotal MUST be excluded) + form_05 + form_11
                b.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount, date_str, address_raw, occupation_raw, cleaned_name, cleaned_address, prefecture, cleaned_occupation, entity_id) VALUES (2, 3, 4, 1, 0, ?, 'detail', '法人その他の団体', '株式会社テスト商事', 1000000, 'R7/2/10', '東京都千代田区大手町1-1-1', '', '株式会社テスト商事', '東京都千代田区大手町1-1-1', '東京都', '', 'U000000000001')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount, date_str, address_raw, occupation_raw, cleaned_name, cleaned_address, prefecture, cleaned_occupation, entity_id) VALUES (2, 3, 4, 1, 1, ?, 'detail', '個人', '佐藤 花子', 300000, 'R7/3/15', '東京都渋谷区桜丘1-2-3マンション101', '会社役員', '佐藤 花子', '東京都渋谷区桜丘1-2-3マンション101', '東京都', '会社役員', 'P000000000001')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount) VALUES (2, 3, 4, 1, 2, ?, 'page_subtotal', NULL, 'この頁の小計', 1300000)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_05_grant_income(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, grantor_name_raw, amount, date_str, office_address_raw, cleaned_name, cleaned_address, prefecture, entity_id) VALUES (2, 3, 4, 1, 3, ?, 'detail', '自由民主党テスト支部', 100000, 'R7/4/1', '東京都千代田区永田町1-1-1', '自由民主党テスト支部', '東京都千代田区永田町1-1-1', '東京都', 'D000000000001')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_11_party_payments(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, payer_category, payer_name_raw, amount, date_str, address_raw, cleaned_name, cleaned_address, prefecture, entity_id) VALUES (2, 3, 4, 1, 4, ?, 'detail', '法人その他の団体', '株式会社テスト商事', 100000, 'R7/5/1', '東京都千代田区大手町1-1-1', '株式会社テスト商事', '東京都千代田区大手町1-1-1', '東京都', 'U000000000001')",
                    (now,),
                )
                # Expenses in part 2 (form_14 + form_15) leaving residual amounts to be complemented by ETL
                b.execute(
                    "INSERT INTO form_14_ordinary_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, purpose_raw, amount, date_str, payee_name_raw, address_raw, cleaned_name, cleaned_address, prefecture, entity_id) VALUES (2, 3, 5, 2, 0, ?, 'detail', '事務所費', '家賃', 60000, 'R7/4/20', '田中 次郎', '東京都新宿区9-9-9', '田中 次郎', '東京都新宿区9-9-9', '東京都', '')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_14_ordinary_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, purpose_raw, amount) VALUES (2, 3, 5, 2, 1, ?, 'total', '事務所費', '合計', 100000)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, sub_category, purpose_raw, amount, date_str, payee_name_raw, address_raw, cleaned_name, cleaned_address, prefecture, entity_id) VALUES (2, 3, 5, 2, 2, ?, 'detail', '組織活動費', '組織活動費', '会場借上料', 120000, 'R7/6/1', '株式会社テスト商事', '東京都千代田区大手町1-1-1', '株式会社テスト商事', '東京都千代田区大手町1-1-1', '東京都', 'U000000000001')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, sub_category, purpose_raw, amount) VALUES (2, 3, 5, 2, 3, ?, 'other_aggregate', '組織活動費', '組織活動費', 'その他の支出', 80000)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, sub_category, purpose_raw, amount, date_str, payee_name_raw, address_raw, cleaned_name, cleaned_address, prefecture, entity_id) VALUES (2, 3, 5, 2, 4, ?, 'detail', '寄附・交付金', '寄附・交付金', '寄附金', 250000, 'R7/7/1', 'サンプル政策研究会', '東京都港区1-1-1', 'サンプル政策研究会', '東京都港区1-1-1', '東京都', 'D000000000002')",
                    (now,),
                )

                # uid=3: active complete report for サンプル政策研究会 (target org for recipient_org_id)
                b.execute("INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, org_entity_id, filing_type, revision_no, is_active, created_at, updated_at) VALUES (3, '令和7年', '00', 'national', 'R7|00|サンプル政策研究会|regular|0', 'サンプル政策研究会', 'D000000000002', 'regular', 0, 1, ?, ?)", (now, now))
                b.execute("INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (4, 3, 1, 1, '/tmp/2025_総務省_サンプル政策研究会.pdf', 'h4', 1, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (6, 4, 1, 1, 'done', 0, ?)", (now,))
                b.execute(
                    "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, row_index, extracted_at, org_name_raw, is_fund_mgmt_org, org_entity_id) VALUES (3, 4, 6, 1, 0, ?, 'サンプル政策研究会', 1, 'D000000000002')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next) VALUES (3, 4, 6, 1, 0, ?, 0, 250000, 250000, 0, 250000)",
                    (now,),
                )

                # uid=4: active BUT incomplete multi-part report (1/3 parts -> MUST be skipped when require_complete_parts=True)
                b.execute("INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, filing_type, revision_no, is_active, created_at, updated_at) VALUES (4, '令和7年', '00', 'national', 'R7|00|未完遂団体|regular|0', '未完遂団体', 'regular', 0, 1, ?, ?)", (now, now))
                b.execute("INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (5, 4, 1, 3, '/tmp/incomplete.pdf', 'h5', 1, ?)", (now,))
                b.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (7, 5, 1, 1, 'done', 0, ?)", (now,))
            b.close()

            stats = sync_base_db_to_master_db(
                base_db_path=base_db,
                private_db_path=priv_db,
                public_db_path=pub_db,
                data_js_path=data_js,
                pages_csv_path=pages_csv,
                donors_js_path=donors_js,
                export_csv_dir=csv_dir,
                require_complete_parts=True,
            )
            self.assertEqual(stats["reports_synced"], 2)
            self.assertEqual(stats["skipped_inactive"], 1)
            self.assertEqual(stats["skipped_incomplete"], 1)

            c_priv = sqlite3.connect(priv_db)
            c_priv.row_factory = sqlite3.Row
            try:
                # Both R6 and R7 coexist for テスト後援会, and stale portal label is replaced by canonical 7-cat
                org_row = c_priv.execute("SELECT org_id, org_category, law_clause FROM organizations WHERE org_name='テスト後援会'").fetchone()
                self.assertEqual(org_row["org_category"], "国会議員関係政治団体")
                self.assertEqual(org_row["law_clause"], "1号")
                fys = [r[0] for r in c_priv.execute("SELECT fiscal_year FROM reports WHERE org_id=? ORDER BY fiscal_year", (org_row["org_id"],)).fetchall()]
                self.assertEqual(fys, ["R6", "R7"])

                # Politician M... 13-digit ID assigned
                pol_eid = c_priv.execute("SELECT entity_id FROM politicians WHERE diet_member_id='001'").fetchone()[0]
                self.assertRegex(pol_eid, r"^M\d{12}$")

                # Income details exclude page_subtotal, total 1,500,000, and U... resolved transitively to 1234567890123
                r7_id = c_priv.execute("SELECT report_id FROM reports WHERE org_id=? AND fiscal_year='R7'", (org_row["org_id"],)).fetchone()[0]
                inc_sum = c_priv.execute("SELECT SUM(amount) FROM income_details WHERE report_id=?", (r7_id,)).fetchone()[0]
                self.assertEqual(inc_sum, 1500000)
                corp_eids = [r[0] for r in c_priv.execute("SELECT DISTINCT donor_entity_id FROM income_details WHERE payer_name LIKE '%テスト商事%'").fetchall()]
                self.assertEqual(corp_eids, ["1234567890123"])

                # Private DB preserves individual full_address
                sato_priv = c_priv.execute("SELECT full_address, office_address FROM donors WHERE donor_name='佐藤 花子'").fetchone()
                self.assertEqual(sato_priv["full_address"], "東京都渋谷区桜丘1-2-3マンション101")
                self.assertEqual(sato_priv["office_address"], "")

                # Expense details complement missing 人件費(200,000) + 事務所費(40,000) + 寄附交付金(50,000) to match 800,000
                exp_sum = c_priv.execute("SELECT SUM(amount) FROM expense_details WHERE report_id=?", (r7_id,)).fetchone()[0]
                self.assertEqual(exp_sum, 800000)
                v_grant = c_priv.execute("SELECT grant_diff, grant_reconcile_status FROM v_grant_reconciliation WHERE report_id=?", (r7_id,)).fetchone()
                self.assertEqual(tuple(v_grant), (0, "exact"))
                sample_oid = c_priv.execute("SELECT org_id FROM organizations WHERE org_name='サンプル政策研究会'").fetchone()[0]
                rec_oid = c_priv.execute("SELECT recipient_org_id, payee_entity_id FROM expense_details WHERE report_id=? AND payee_name='サンプル政策研究会'", (r7_id,)).fetchone()
                self.assertEqual((rec_oid["recipient_org_id"], rec_oid["payee_entity_id"]), (sample_oid, "D000000000002"))
            finally:
                c_priv.close()

            # Public DB checks: 4 private columns physically absent, 0 individual office_address, all 7 views queryable
            c_pub = sqlite3.connect(pub_db)
            try:
                for tbl, col in (
                    ("donors", "full_address"),
                    ("income_details", "payer_address"),
                    ("expense_details", "payee_address"),
                    ("entities", "private_address_key"),
                ):
                    cols = [r[1] for r in c_pub.execute(f"PRAGMA table_info({tbl})").fetchall()]
                    self.assertNotIn(col, cols)
                self.assertEqual(c_pub.execute("SELECT COUNT(*) FROM donors WHERE donor_type='個人' AND COALESCE(office_address, '') != ''").fetchone()[0], 0)
                self.assertEqual(c_pub.execute("SELECT COUNT(*) FROM expense_details WHERE recipient_type IN ('個人', 'その他集約', '不明') AND COALESCE(office_address, '') != ''").fetchone()[0], 0)
                self.assertEqual(c_pub.execute("SELECT COUNT(*) FROM organizations WHERE org_name='未完遂団体'").fetchone()[0], 0)
                for vw in (
                    "v_politician_yearly_summary",
                    "v_organization_report_overview",
                    "v_donor_politician_totals",
                    "v_politician_donor_stats",
                    "v_grant_reconciliation",
                    "v_org_fund_flows",
                    "v_organization_party_politician_links",
                ):
                    c_pub.execute(f"SELECT COUNT(*) FROM {vw}").fetchone()
            finally:
                c_pub.close()

            # 2-row CSV check (Row 1 physical, Row 2 Japanese logical, Row 3+ explicit NULL vs 0)
            with open(os.path.join(csv_dir, "reports.csv"), "r", encoding="utf-8-sig") as f:
                rows_csv = list(csv.reader(f))
            self.assertGreaterEqual(len(rows_csv), 4)
            self.assertIn("report_id", rows_csv[0])
            self.assertIn("収支報告書ID", rows_csv[1])
            page_used_idx = rows_csv[0].index("page_used")
            self.assertEqual(rows_csv[2][page_used_idx], "NULL")
            self.assertTrue(os.path.exists(donors_js))

    def test_uncategorized_detail_rows_do_not_double_count_category_complement(self):
        with tempfile.TemporaryDirectory() as tmpd:
            base_db = os.path.join(tmpd, "base.db")
            priv_db = os.path.join(tmpd, "private.db")
            pub_db = os.path.join(tmpd, "public.db")
            data_js = os.path.join(tmpd, "data.js")
            pages_csv = os.path.join(tmpd, "pages.csv")
            _write_test_data_js(data_js)
            with open(pages_csv, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerow(["都道府県", "年度", "区分", "遷移ルール", "URL", "備考"])

            b = connect_base_db(base_db)
            init_base_db_schema(b)
            now = "2026-12-07T00:00:00Z"
            with b:
                b.execute(
                    "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, filing_type, revision_no, is_active, created_at, updated_at) VALUES (1, '令和7年', '13', 'prefecture', 'R7|13|未分類テスト会|regular|0', '未分類テスト会', 'regular', 0, 1, ?, ?)",
                    (now, now),
                )
                b.execute(
                    "INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (1, 1, 1, 1, '/tmp/uncat.pdf', 'hu1', 2, ?)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (1, 1, 1, 1, 'done', 0, ?)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (2, 1, 2, 15, 'done', 0, ?)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, row_index, extracted_at, org_name_raw, is_cat_other) VALUES (1, 1, 1, 1, 0, ?, '未分類テスト会', 1)",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, ordinary_expense_total, political_expense_total, exp_org_activity, exp_other) VALUES (1, 1, 1, 1, 0, ?, 0, 600000, 600000, 500000, 100000, 0, 500000, 200000, 300000)",
                    (now,),
                )
                # Both detail rows already equal political_expense_total=500000, but item_category is NULL
                b.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, purpose_raw, amount, date_str, payee_name_raw, cleaned_name) VALUES (1, 1, 2, 2, 0, ?, 'detail', NULL, '会場費', 200000, 'R7/5/1', '東京ホール', '東京ホール')",
                    (now,),
                )
                b.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, purpose_raw, amount, date_str, payee_name_raw, cleaned_name) VALUES (1, 1, 2, 2, 1, ?, 'detail', NULL, '雑費', 300000, 'R7/6/1', '株式会社サンプル', '株式会社サンプル')",
                    (now,),
                )
            b.close()

            sync_base_db_to_master_db(
                base_db_path=base_db,
                private_db_path=priv_db,
                public_db_path=pub_db,
                data_js_path=data_js,
                pages_csv_path=pages_csv,
            )

            c_pub = sqlite3.connect(pub_db)
            try:
                exp_sum = c_pub.execute("SELECT SUM(amount) FROM expense_details").fetchone()[0]
                self.assertEqual(exp_sum, 500000)
                rec_status = c_pub.execute("SELECT expense_reconcile_status FROM reports").fetchone()[0]
                self.assertEqual(rec_status, "exact")
            finally:
                c_pub.close()

    def test_run_batch_master_db_integration(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas
        from run_batch import run_batch

        pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
        with tempfile.TemporaryDirectory() as tmpd:
            pdf_dir = os.path.join(tmpd, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "2025_総務省_バッチ連携テスト会.pdf")

            c = canvas.Canvas(pdf_path, pagesize=A4)
            pw, ph = A4
            c.setFont("HeiseiKakuGo-W5", 11)
            c.drawString(60, ph - 60, "収支報告書 (その1)")
            c.drawString(60, ph - 90, "政治団体の名称 バッチ連携テスト会")
            c.drawString(60, ph - 120, "代表者の氏名 テスト 太郎")
            c.showPage()

            c.setFont("HeiseiKakuGo-W5", 11)
            c.drawString(60, ph - 50, "その7 寄附の内訳 (個人からの寄附)")
            col_xs = [50, 200, 310, 440, 550]
            row_ys = [ph - 90, ph - 135, ph - 180, ph - 225]
            for y in row_ys:
                c.line(col_xs[0], y, col_xs[-1], y)
            for x in col_xs:
                c.line(x, row_ys[0], x, row_ys[-1])
            for r_idx, row in enumerate([
                ["寄附者の氏名", "金額", "年月日", "職業"],
                ["佐藤 花子", "100,000円", "令和7年5月1日", "会社員"],
                ["合計", "100,000円", "", ""],
            ]):
                for c_idx, txt in enumerate(row):
                    c.drawString(col_xs[c_idx] + 8, row_ys[r_idx] - 28, txt)
            c.showPage()
            c.save()

            batch_db = os.path.join(tmpd, "batch.db")
            base_db = os.path.join(tmpd, "base.db")
            priv_db = os.path.join(tmpd, "master_priv.db")
            pub_db = os.path.join(tmpd, "master_pub.db")

            res = run_batch(
                pdf_dir=pdf_dir,
                db_path=batch_db,
                abr_mode="rest",
                install_signal_handlers=False,
                base_db_path=base_db,
                master_private_db_path=priv_db,
                master_public_db_path=pub_db,
            )
            self.assertEqual(res.get("done"), 2)
            self.assertEqual(res.get("master_reports_synced"), 1)
            self.assertTrue(os.path.exists(base_db))
            self.assertTrue(os.path.exists(priv_db))
            self.assertTrue(os.path.exists(pub_db))

            c_pub = sqlite3.connect(pub_db)
            try:
                self.assertEqual(c_pub.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 1)
                self.assertGreaterEqual(c_pub.execute("SELECT COUNT(*) FROM income_details").fetchone()[0], 1)
            finally:
                c_pub.close()

    def test_drop62_category_precedence_fuzzy_politician_and_corp_occ_guard(self):
        from pipeline.master_etl import (
            _match_member_candidates_from_cover,
            infer_org_category_and_clause,
        )

        # 1. Category precedence: 政党の支部 & 資金管理団体 take precedence over 国会議員関係政治団体
        self.assertEqual(
            infer_org_category_and_clause({"is_cat_party_branch": 1, "is_diet_clause_1": 1}, "自由民主党岡山県支部", True),
            ("政党の支部", "1号"),
        )
        self.assertEqual(
            infer_org_category_and_clause({"is_fund_mgmt_org": 1, "is_diet_clause_1": 1}, "駒込会", True),
            ("資金管理団体", "1号"),
        )
        self.assertEqual(
            infer_org_category_and_clause({"is_diet_clause_1": 1}, "自由民主党岡山県衆議院比例区第一支部", True),
            ("政党の支部", "1号"),
        )

        # 2. Unique 1-edit-distance & alias resolution for cover OCR variants + ambiguity safety
        member_db = {
            "lookup_index": {
                "阿部俊子": {"id": "018", "house": "衆議院", "match_type": "alias"},
                "釜萢敏": {"id": "537", "house": "参議院", "match_type": "alias"},
                "河西宏一": {"id": "123", "house": "衆議院", "match_type": "official_name"},
                "山田太郎": {"id": "901", "house": "衆議院", "match_type": "official_name"},
                "山田次郎": {"id": "902", "house": "参議院", "match_type": "official_name"},
            }
        }
        by_dmid = {"018": 18, "537": 537, "123": 123, "901": 901, "902": 902}
        by_compact = {
            "あべ俊子": (18, "あべ 俊子"),
            "かまやち敏": (537, "かまやち 敏"),
            "河西宏一": (123, "河西 宏一"),
            "山田太郎": (901, "山田 太郎"),
            "山田次郎": (902, "山田 次郎"),
        }
        kanji_keys = [
            ("阿部俊子", 18, "衆議院"),
            ("釜萢敏", 537, "参議院"),
            ("河西宏一", 123, "衆議院"),
            ("山田太郎", 901, "衆議院"),
            ("山田次郎", 902, "参議院"),
        ]

        m_kama = _match_member_candidates_from_cover(
            {"diet_candidate_name": "釜蒲敏", "diet_public_office": "参議院議員"},
            "駒込会",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_kama], [537])

        m_abe = _match_member_candidates_from_cover(
            {"representative_name_raw": "阿部 子俊子", "is_diet_clause_1": 1},
            "支部",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_abe], [18])

        m_kawa = _match_member_candidates_from_cover(
            {"representative_name_raw": "西河 一宏", "is_fund_mgmt_org": 1},
            "河西宏一事務所",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_kawa], [123])

        # Ambiguous 1-edit-distance candidate ('山田三郎' hits both 太郎 and 次郎) must NOT match
        m_ambig = _match_member_candidates_from_cover(
            {"diet_candidate_name": "山田三郎"},
            "テスト会",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual(m_ambig, [])

    def test_corroborated_fuzzy_politician_guards_reject_former_and_local_false_positives(self):
        """1-char fuzzy & anagram guards reject former/local politicians (小沢一郎≠逢沢一郎, 山本太郎≠山田太郎, etc.) while keeping corroborated OCR fixes."""
        from pipeline.master_etl import _match_member_candidates_from_cover

        member_db = {
            "lookup_index": {
                "逢沢一郎": {"id": "001", "house": "衆議院", "match_type": "official_name"},
                "遠藤寛明": {"id": "082", "house": "衆議院", "match_type": "official_name"},
                "三原朝利": {"id": "402", "house": "衆議院", "match_type": "official_name"},
                "山田太郎": {"id": "695", "house": "参議院", "match_type": "official_name"},
                "岩渕友": {"id": "501", "house": "参議院", "match_type": "official_name"},
                "山田賢司": {"id": "435", "house": "衆議院", "match_type": "official_name"},
                "森英介": {"id": "418", "house": "衆議院", "match_type": "official_name"},
                "吉田真次": {"id": "446", "house": "衆議院", "match_type": "official_name"},
                "三反園訓": {"id": "396", "house": "衆議院", "match_type": "official_name"},
                "木村義雄": {"id": "547", "house": "参議院", "match_type": "official_name"},
            }
        }
        by_dmid = {"001": 1, "082": 82, "402": 402, "695": 695, "501": 501, "435": 435, "418": 418, "446": 446, "396": 396, "547": 547}
        by_compact = {
            "逢沢一郎": (1, "逢沢 一郎"),
            "遠藤寛明": (82, "遠藤 寛明"),
            "三原朝利": (402, "三原 朝利"),
            "山田太郎": (695, "山田 太郎"),
            "岩渕友": (501, "岩渕 友"),
            "山田賢司": (435, "山田 賢司"),
            "森英介": (418, "森 英介"),
            "吉田真次": (446, "吉田 真次"),
            "三反園訓": (396, "三反園 訓"),
            "木村義雄": (547, "木村 義雄"),
        }
        kanji_keys = [(k, pid, member_db["lookup_index"][k]["house"]) for k, (pid, _) in by_compact.items()]
        pmeta = {
            1: {"pid": 1, "dmid": "001", "name": "逢沢 一郎", "furigana": "あいさわ いちろう", "house": "衆議院", "party": "自民", "pref_code": "33", "surname": "逢沢", "given": "一郎", "furi_full": "あいさわいちろう", "furi_surname": "あいさわ", "furi_given": "いちろう", "aliases": {"逢沢一郎"}},
            82: {"pid": 82, "dmid": "082", "name": "遠藤 寛明", "furigana": "えんどう ひろあき", "house": "衆議院", "party": "自民", "pref_code": "06", "surname": "遠藤", "given": "寛明", "furi_full": "えんどうひろあき", "furi_surname": "えんどう", "furi_given": "ひろあき", "aliases": {"遠藤寛明"}},
            402: {"pid": 402, "dmid": "402", "name": "三原 朝利", "furigana": "みはら あさと", "house": "衆議院", "party": "自民", "pref_code": "40", "surname": "三原", "given": "朝利", "furi_full": "みはらあさと", "furi_surname": "みはら", "furi_given": "あさと", "aliases": {"三原朝利"}},
            695: {"pid": 695, "dmid": "695", "name": "山田 太郎", "furigana": "やまだ たろう", "house": "参議院", "party": "自民", "pref_code": "13", "surname": "山田", "given": "太郎", "furi_full": "やまだたろう", "furi_surname": "やまだ", "furi_given": "たろう", "aliases": {"山田太郎"}},
            501: {"pid": 501, "dmid": "501", "name": "岩渕 友", "furigana": "いわぶち とも", "house": "参議院", "party": "共産", "pref_code": "07", "surname": "岩渕", "given": "友", "furi_full": "いわぶちとも", "furi_surname": "いわぶち", "furi_given": "とも", "aliases": {"岩渕友"}},
            435: {"pid": 435, "dmid": "435", "name": "山田 賢司", "furigana": "やまだ けんじ", "house": "衆議院", "party": "自民", "pref_code": "28", "surname": "山田", "given": "賢司", "furi_full": "やまだけんじ", "furi_surname": "やまだ", "furi_given": "けんじ", "aliases": {"山田賢司"}},
            418: {"pid": 418, "dmid": "418", "name": "森 英介", "furigana": "もり えいすけ", "house": "衆議院", "party": "無所属", "pref_code": "12", "surname": "森", "given": "英介", "furi_full": "もりえいすけ", "furi_surname": "もり", "furi_given": "えいすけ", "aliases": {"森英介"}},
            446: {"pid": 446, "dmid": "446", "name": "吉田 真次", "furigana": "よしだ しんじ", "house": "衆議院", "party": "自民", "pref_code": "27", "surname": "吉田", "given": "真次", "furi_full": "よしだしんじ", "furi_surname": "よしだ", "furi_given": "しんじ", "aliases": {"吉田真次"}},
            396: {"pid": 396, "dmid": "396", "name": "三反園 訓", "furigana": "みたぞの さとし", "house": "衆議院", "party": "自民", "pref_code": "46", "surname": "三反園", "given": "訓", "furi_full": "みたぞのさとし", "furi_surname": "みたぞの", "furi_given": "さとし", "aliases": {"三反園訓"}},
            547: {"pid": 547, "dmid": "547", "name": "木村 義雄", "furigana": "きむら よしお", "house": "参議院", "party": "自民", "pref_code": "37", "surname": "木村", "given": "義雄", "furi_full": "きむらよしお", "furi_surname": "きむら", "furi_given": "よしお", "aliases": {"木村義雄"}},
        }
        non_inc = {"小沢一郎", "遠藤利明", "三原朝彦", "山本太郎"}

        # 1. Former Diet members MUST NOT link to 1-char-different incumbents
        for cov, org_nm in (
            ({"diet_candidate_name": "小沢 一郎", "diet_public_office": "衆議院議員"}, "小沢一郎政経研究会"),
            ({"representative_name_raw": "小沢", "fund_mgmt_notifier_name": "小沢一郎", "diet_candidate_name": "小沢一郎"}, "陸山会"),
            ({"diet_candidate_name": "遠藤利明", "fund_mgmt_notifier_name": "遠藤利明"}, "新風会(遠藤 利明)"),
            ({"diet_candidate_name": "三原 朝彦", "representative_name_raw": "三原 朝彦"}, "国際政経研究会(三原 朝彦)"),
            ({"diet_candidate_name": "山本太郎", "representative_name_raw": "山本太郎"}, "新党ひとりひとり"),
            # Local office excluded
            ({"fund_mgmt_notifier_name": "岩渕誠", "fund_mgmt_public_office": "県議会議員", "representative_name_raw": "岩渕誠"}, "東北未来の声21"),
            # Uncorroborated representative dist=1 rejected
            ({"representative_name_raw": "山田 耕司"}, "大分県LPガス政治連盟"),
            # Party conflict rejected (森英介=無所属 vs 国民民主党)
            ({"diet_candidate_name": "森洋介", "diet_public_office": "衆議院議員", "representative_name_raw": "森 洋"}, "国民民主党東京都第13区総支部"),
            # Same-surname different hiragana given name in org_name rejected (まさお != よしお)
            ({"representative_name_raw": "木村眞雄", "fund_mgmt_notifier_name": "木村實雄"}, "木村まさお後援会"),
        ):
            res = _match_member_candidates_from_cover(
                cov, org_nm, member_db, by_dmid, by_compact, kanji_keys=kanji_keys,
                politician_meta=pmeta, non_incumbent_names=non_inc,
            )
            self.assertEqual(res, [], f"Expected no false-positive link for {org_nm}, got {res}")

        # 2. Corroborated real OCR errors MUST still resolve accurately
        res_yoshida = _match_member_candidates_from_cover(
            {"representative_name_raw": "吉田 次真", "diet_candidate_name": "吉王 真次", "diet_public_office": "衆議院議員"},
            "真政会(吉田 真次)",
            member_db, by_dmid, by_compact, kanji_keys=kanji_keys,
            politician_meta=pmeta, non_incumbent_names=non_inc,
        )
        self.assertEqual([m[0] for m in res_yoshida], [446])

        res_mitazono = _match_member_candidates_from_cover(
            {"representative_name_raw": "反園 訓", "diet_candidate_name": "反園 訓", "diet_public_office": "衆議院議員"},
            "自由民主党鹿児島県第二選挙区支部",
            member_db, by_dmid, by_compact, kanji_keys=kanji_keys,
            politician_meta=pmeta, non_incumbent_names=non_inc,
            report_pref_code="46",
        )
        self.assertEqual([m[0] for m in res_mitazono], [396])

    def test_drop65_soumu_index_meta_overrides_and_replace_fiscal_years(self):
        """Drop 65: SS20261127 filename metadata, seijishikin_overrides priority, and replace_fiscal_years=['R7'] keeping R6."""
        from pipeline.base_db import _parse_pdf_metadata

        # SS20261127 hashed filenames must resolve org_name & part_no=1 cleanly
        m_zero = _parse_pdf_metadata("100030_0007.pdf")
        self.assertEqual(m_zero["pref_code"], "00")
        self.assertEqual(m_zero["part_no"], 1)
        self.assertEqual(m_zero["total_parts"], 1)

        with tempfile.TemporaryDirectory() as tmpd:
            base_db = os.path.join(tmpd, "base.db")
            priv_db = os.path.join(tmpd, "private.db")
            pub_db = os.path.join(tmpd, "public.db")
            data_js = os.path.join(tmpd, "data.js")
            pages_csv = os.path.join(tmpd, "pages.csv")
            ov_dir = os.path.join(tmpd, "ov")
            os.makedirs(ov_dir, exist_ok=True)
            _write_test_data_js(data_js)
            with open(pages_csv, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerow(["都道府県", "年度", "区分", "遷移ルール", "URL", "備考"])

            # Manual override file overriding Son-2 numbers on report
            with open(os.path.join(ov_dir, "SS20261127_test.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "005560_0034.pdf": {
                            "carried_over_prev": 1000,
                            "income_current_year": 2000,
                            "income_total": 3000,
                            "expenditure_total": 500,
                            "carried_over_next": 2500,
                        }
                    },
                    f,
                    ensure_ascii=False,
                )

            # Seed private.db with preserved R6 report AND stale R7 portal-label org/report
            p0 = pfdb.init_db(priv_db, is_private=True)
            try:
                with p0:
                    pfdb.seed_prefectures(p0)
                    p0.execute(
                        "INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('R6維持団体', '国会議員関係政治団体', '00')"
                    )
                    oid_r6 = p0.execute("SELECT org_id FROM organizations WHERE org_name='R6維持団体'").fetchone()[0]
                    p0.execute(
                        "INSERT INTO reports (org_id, fiscal_year, total_income, total_expense, pdf_url, parse_status) VALUES (?, 'R6', 777000, 100000, 'https://example.com/r6.pdf', 'parsed')",
                        (oid_r6,),
                    )
                    p0.execute(
                        "INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('旧ゴミ入口団体', '全4区分入口（サブページへ分岐）', '13')"
                    )
                    oid_stale = p0.execute("SELECT org_id FROM organizations WHERE org_name='旧ゴミ入口団体'").fetchone()[0]
                    p0.execute(
                        "INSERT INTO reports (org_id, fiscal_year, total_income, total_expense, pdf_url, parse_status) VALUES (?, 'R7', 999, 0, 'https://example.com/stale_r7.pdf', 'pending')",
                        (oid_stale,),
                    )
            finally:
                p0.close()

            b = connect_base_db(base_db)
            try:
                init_base_db_schema(b)
                now = "2026-12-07T00:00:00Z"
                with b:
                    b.execute(
                        "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, pref_code, status, created_at, updated_at) VALUES ('D000000000001', 'political_org', '上書きテスト団体', '上書きテスト団体', '00', 'active', ?, ?)",
                        (now, now),
                    )
                    b.execute(
                        "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, org_entity_id, filing_type, revision_no, is_active, created_at, updated_at) VALUES (1, '令和7年', '00', 'national', 'R7|00|上書きテスト団体|regular|0', '上書きテスト団体', 'D000000000001', 'regular', 0, 1, ?, ?)",
                        (now, now),
                    )
                    b.execute(
                        "INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (1, 1, 1, 1, '/tmp/005560_0034.pdf', 'hx', 2, ?)",
                        (now,),
                    )
                    b.execute(
                        "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (1, 1, 1, 1, 'done', 0, ?)",
                        (now,),
                    )
                    b.execute(
                        "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, needs_review, updated_at) VALUES (2, 1, 2, 2, 'done', 0, ?)",
                        (now,),
                    )
                    b.execute(
                        "INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, row_index, extracted_at, org_name_raw, is_cat_party_branch, org_entity_id) VALUES (1, 1, 1, 1, 0, ?, '上書きテスト団体', 1, 'D000000000001')",
                        (now,),
                    )
                    # Deliberately wrong OCR summary values that MUST be overridden
                    b.execute(
                        "INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, carry_over_prev, income_current_year, total_income, total_expense, carry_over_next) VALUES (1, 1, 2, 2, 0, ?, 99, 99, 99, 99, 99)",
                        (now,),
                    )
            finally:
                b.close()

            stats = sync_base_db_to_master_db(
                base_db_path=base_db,
                private_db_path=priv_db,
                public_db_path=pub_db,
                data_js_path=data_js,
                pages_csv_path=pages_csv,
                replace_fiscal_years=["R7"],
                overrides_dir=ov_dir,
            )
            self.assertEqual(stats["overrides_applied"], 1)
            self.assertEqual(stats["reports_purged_replaced_fy"], 1)

            pub = sqlite3.connect(pub_db)
            try:
                fys = dict(pub.execute("SELECT fiscal_year, COUNT(*) FROM reports GROUP BY fiscal_year").fetchall())
                self.assertEqual(fys, {"R6": 1, "R7": 1})
                # Stale R7 portal-label org must have been purged cleanly
                stale_cnt = pub.execute("SELECT COUNT(*) FROM organizations WHERE org_name='旧ゴミ入口団体'").fetchone()[0]
                self.assertEqual(stale_cnt, 0)
                r6_cnt = pub.execute("SELECT COUNT(*) FROM organizations WHERE org_name='R6維持団体'").fetchone()[0]
                self.assertEqual(r6_cnt, 1)
                # Manual override values applied + verified_status='manual_verified'
                rep_r7 = pub.execute(
                    "SELECT carry_over_prev, income_current_year, total_income, total_expense, carry_over_next, verified_status FROM reports WHERE fiscal_year='R7'"
                ).fetchone()
                self.assertEqual(rep_r7, (1000, 2000, 3000, 500, 2500, "manual_verified"))
            finally:
                pub.close()


if __name__ == "__main__":
    unittest.main()
