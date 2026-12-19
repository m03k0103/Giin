# -*- coding: utf-8 -*-
"""Unit & integration tests for Base DB (CR-BD-02), cover/summary/asset parsers, and 2-row CSV export."""

import csv
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.base_db import (
    ALL_BASE_EXPORT_OBJECTS,
    _parse_pdf_metadata,
    connect_base_db,
    export_base_db_to_csv,
    init_base_db_schema,
    repair_split_address_occupation,
    resolve_report_page_forms,
    sync_batch_db_to_base_db,
    validate_form02_consistency,
    validate_form13_consistency,
)
from pipeline.db import commit_page_result, connect_db, init_schema, register_pdf_files
from pipeline.extractor import _inspect_son17_asset_hints, _is_non_form_attachment, _preprocess_horizontal_ltr
from pipeline.forms import (
    _match_form_by_title,
    extract_row_amount_candidates,
    is_suspicious_multi_zero_cells,
    join_split_amount_cells,
    parse_form_detail_grid,
    parse_son13_expense_summary_structured,
    parse_son17_asset_summary,
    parse_son1_cover_structured,
    parse_son2_summary_structured,
    reconcile_son13_with_summary2,
    reconcile_son2_with_identities,
)


class BaseDbTest(unittest.TestCase):
    def test_schema_creates_28_tables_and_summary_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "base.db")
            conn = connect_base_db(db_path)
            try:
                init_base_db_schema(conn)
                objs = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                }
                for expected in ALL_BASE_EXPORT_OBJECTS:
                    self.assertIn(expected, objs)
            finally:
                conn.close()

    def test_son1_cover_structured_flags_and_nulls(self):
        left_lines = [
            "たかいちさなえれんごうこうえんかい",
            "政治団体の名称 高市早苗連合後援会",
            "主たる事務所の所在地 奈良県大和郡山市筒井町940-1",
            "代表者の氏名 (姓) 菊池 (名) 攻",
            "会計責任者の氏名 (姓) 木下 (名) 剛志",
            "事務担当者の氏名 木下 剛志 電話 0743-57-5050",
        ]
        right_grid = [
            [("■ その他の政治団体", 0.99), ("□ その他の政治団体の支部", 0.99)],
            [("□ 2以上の都道府県の区域等", 0.98), ("■ 一の都道府県の区域内", 0.98)],
            [("資金管理団体の指定の有無", 0.99), ("□有", 0.98), ("■無", 0.98)],
            [("■ 第1号に係る国会議員関係政治団体", 0.97), ("■ 第2号に係る国会議員関係政治団体", 0.97)],
        ]
        res = parse_son1_cover_structured(right_grid, left_lines=left_lines)
        self.assertEqual(res["org_name_raw"], "高市早苗連合後援会")
        self.assertEqual(res["org_name_furigana"], "たかいちさなえれんごうこうえんかい")
        self.assertEqual(res["office_address_raw"], "奈良県大和郡山市筒井町940-1")
        self.assertEqual(res["representative_name_raw"], "菊池 攻")
        self.assertEqual(res["treasurer_name_raw"], "木下 剛志")
        self.assertEqual(res["clerk_name_raw"], "木下 剛志")
        self.assertEqual(res["phone_number_raw"], "0743-57-5050")
        self.assertEqual(res["is_cat_other"], 1)
        self.assertEqual(res["is_cat_other_branch"], 0)
        self.assertEqual(res["is_area_multi_pref"], 0)
        self.assertEqual(res["is_area_single_pref"], 1)
        self.assertEqual(res["is_fund_mgmt_org"], 0)
        self.assertEqual(res["is_diet_clause_1"], 1)
        self.assertEqual(res["is_diet_clause_2"], 1)
        self.assertIsNone(res["is_diet_clause_3"])
        self.assertIsNone(res["org_code"])

    def test_son2_summary_structured_preserves_zero_vs_null(self):
        grid = [
            [("Ⅰ", 0.99), ("収入総額", 0.99), ("2 5", 0.99), ("0 0 0", 0.99)],
            [("1", 0.99), ("個人の負担する党費又は会費", 0.99), ("0", 0.99), ("(0人)", 0.99)],
            [("1", 0.99), ("人件費", 0.99), ("0", 0.99)],
            [("3", 0.99), ("備品・消耗品費", 0.99), ("", 1.0)],
        ]
        res = parse_son2_summary_structured(grid)
        self.assertEqual(res["total_income"], 25000)
        self.assertEqual(res["dues_amount"], 0)
        self.assertEqual(res["dues_member_count"], 0)
        self.assertEqual(res["exp_personnel"], 0)
        self.assertIsNone(res["exp_supplies"])
        self.assertIsNone(res["carry_over_prev"])

    def test_son13_summary_structured_preserves_zero_vs_null(self):
        grid = [
            [("1", 0.99), ("経常経費", 0.99), ("1 2 0", 0.99), ("0 0 0", 0.99)],
            [("1", 0.99), ("人件費", 0.99), ("0", 0.99)],
        ]
        res = parse_son13_expense_summary_structured(grid)
        self.assertEqual(res["ordinary_expense_total"], 120000)
        self.assertEqual(res["exp_personnel"], 0)
        self.assertIsNone(res["exp_utility"])

    def test_son17_asset_summary_avoids_box_number_false_amounts(self):
        grid = [
            [("ア", 0.99), ("土地", 0.99), ("■ 無", 0.95), ("51", 0.50)],
            [("イ", 0.99), ("建物", 0.99), ("■ 有", 0.95), ("15", 0.50)],
            [("ウ", 0.99), ("建物の所有を目的とする地上権又は土地の賃借権", 0.99), ("□ 有 □ 無", 0.95)],
        ]
        rows, tot = parse_son17_asset_summary(grid)
        self.assertIsNone(tot)
        self.assertEqual(len(rows), 3)
        by_code = {r["item_key"]: r for r in rows}
        self.assertEqual(by_code["ア"]["has_asset"], 0)
        self.assertEqual(by_code["イ"]["has_asset"], 1)
        self.assertIsNone(by_code["ウ"]["has_asset"])
        self.assertEqual(by_code["ア"]["amount_candidates"], [])

    def test_detail_row1_unit_label_and_digit_name_guards_and_attachments(self):
        # Row 1 with unit labels inside cells must NOT be dropped
        son7_grid = [
            [("46", 0.95), ("寺田 悌三", 0.97), ("千億", 0.9), ("1 0", 0.95), ("円\n0 0 0", 0.95), ("R7/1/16", 0.97), ("京都府向日市...", 0.95), ("無職", 0.95)],
            [("2016", 0.95), ("229.", 0.90), ("1 0", 0.95), ("0 0 0", 0.95), ("R7/2/10", 0.97), ("奈良県...", 0.95), ("会社員", 0.95)],
        ]
        rows, _tot = parse_form_detail_grid(7, son7_grid)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["payer_or_payee"], "寺田 悌三")
        self.assertEqual(rows[0]["amount_candidates"], [10000])
        # Numeric token "229." must NOT be accepted as payer_or_payee
        self.assertIsNone(rows[1]["payer_or_payee"])

        # Amount noise filters preserve ["1. 0 0", "0 0 0"] while dropping box-border float artifacts & post-円 tokens
        self.assertEqual(join_split_amount_cells(["1. 0 0", "0 0 0"]), 100000)
        self.assertIsNone(join_split_amount_cells(["1.00", "10.00"]))
        self.assertEqual(join_split_amount_cells(["1 1 1", "1 0", "0 0 0"]), 10000)
        self.assertEqual(join_split_amount_cells(["1 1 1", "1 0 0", "0 0 0"]), 100000)
        self.assertEqual(join_split_amount_cells(["千 3 0 0", "円 0 0 0", "197"]), 300000)

        # Non-form attachments excluded
        self.assertIsNone(_match_form_by_title("登録番号第760号 政治資金監査報告書"))
        self.assertTrue(_is_non_form_attachment("確認書 国会議員関係政治団体"))
        self.assertTrue(_is_non_form_attachment("支出項目一覧 (別紙)"))

    def test_sync_batch_to_base_and_2row_csv_export_null_vs_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch_db = os.path.join(tmp, "batch.db")
            base_db = os.path.join(tmp, "base.db")
            csv_dir = os.path.join(tmp, "csv")
            fake_pdf = os.path.join(tmp, "2025_奈良県_テスト後援会.pdf")
            with open(fake_pdf, "wb") as f:
                f.write(b"%PDF-1.4\n%mock\n")

            bconn = connect_db(batch_db)
            try:
                init_schema(bconn)
                bconn.execute(
                    "INSERT INTO pdf_files(file_path, file_hash, total_pages, registered_at) VALUES (?, ?, ?, ?)",
                    (fake_pdf, "deadbeef", 3, "2026-01-01T00:00:00Z"),
                )
                fid = int(bconn.execute("SELECT last_insert_rowid()").fetchone()[0])
                for pno in (1, 2, 3):
                    bconn.execute(
                        "INSERT INTO page_jobs(file_id, page_no, status, retry_count, needs_review, updated_at) VALUES (?, ?, 'pending', 0, 0, '2026-01-01T00:00:00Z')",
                        (fid, pno),
                    )
                jobs = {
                    int(r["page_no"]): int(r["job_id"])
                    for r in bconn.execute("SELECT job_id, page_no FROM page_jobs WHERE file_id=?", (fid,)).fetchall()
                }
                commit_page_result(
                    bconn, jobs[1], fid, 1,
                    [{"section_type": "その1(表紙)", "item_name": "政治団体の名称", "payer_or_payee": "テスト後援会", "address": "奈良県奈良市1-1", "remarks": "0742-00-0000", "confidence": 0.99}],
                    0,
                )
                commit_page_result(
                    bconn, jobs[2], fid, 2,
                    [{"section_type": "その2(収支の総括表)", "item_name": "個人の負担する党費又は会費", "amount": 0, "raw_text": "個人の負担する党費又は会費 0 (0人)", "confidence": 0.99}],
                    0,
                )
                commit_page_result(
                    bconn, jobs[3], fid, 3,
                    [{"section_type": "その7(寄附の内訳)", "item_name": "個人からの寄附", "amount": 50000, "date_str": "R7/3/1", "payer_or_payee": "山田 太郎", "address": "東京都新宿区1-1", "occupation": "", "confidence": 0.99}],
                    0,
                )
                bconn.commit()
            finally:
                bconn.close()

            # Remove fake_pdf so sync tests pure fallback path cleanly
            os.remove(fake_pdf)
            stats = sync_batch_db_to_base_db(batch_db, base_db)
            self.assertEqual(stats["reports"], 1)
            self.assertEqual(stats["detail_rows"], 1)

            exported = export_base_db_to_csv(base_db, csv_dir)
            self.assertIn("form_01_cover", exported)
            self.assertIn("form_02_summary", exported)
            self.assertIn("form_07_donations", exported)
            self.assertIn("form_03_business_income", exported)
            self.assertIn("v_base_report_summary", exported)

            # Verify 2-row header + literal "NULL" vs "0" in form_02_summary.csv
            with open(exported["form_02_summary"], "r", encoding="utf-8-sig", newline="") as f:
                rows2 = list(csv.reader(f))
            self.assertGreaterEqual(len(rows2), 3)
            phys2 = rows2[0]
            log2 = rows2[1]
            dat2 = rows2[2]
            self.assertEqual(log2[phys2.index("dues_amount")], "党費・会費金額")
            self.assertEqual(dat2[phys2.index("dues_amount")], "0")
            self.assertEqual(dat2[phys2.index("dues_member_count")], "0")
            self.assertEqual(dat2[phys2.index("carry_over_prev")], "NULL")

            # Verify empty table still exports 2-row header cleanly
            with open(exported["form_03_business_income"], "r", encoding="utf-8-sig", newline="") as f:
                rows3 = list(csv.reader(f))
            self.assertEqual(len(rows3), 2)

    def test_fiscal_year_inference_and_summary_consistency_validators(self):
        # 2025 PDFs map to R7
        meta25 = _parse_pdf_metadata("2025_総務省_新時代政策研究会(髙市 早苗).pdf")
        self.assertEqual(meta25["fiscal_year"], "R7")
        meta25_pref = _parse_pdf_metadata("2025_奈良県_高市早苗連合後援会.pdf")
        self.assertEqual(meta25_pref["fiscal_year"], "R7")

        # Valid Form 2 & Form 13 produce no mismatch flags
        self.assertEqual(
            validate_form02_consistency({
                "carry_over_prev": 87269536,
                "income_current_year": 121811390,
                "total_income": 209080926,
                "total_expense": 54443215,
                "carry_over_next": 154637711,
                "donation_individual": 121800248,
                "donation_corp": 0,
                "donation_political_org": 8000,
                "donation_subtotal": 121808248,
                "donation_anonymous": 0,
                "donation_total": 121808248,
            }),
            [],
        )
        # Missing 8,000 political-org donation triggers DONATION_SUBTOTAL_MISMATCH
        flags2 = validate_form02_consistency({
            "donation_individual": 121800248,
            "donation_corp": 0,
            "donation_political_org": 0,
            "donation_subtotal": 121808248,
            "donation_total": 121808248,
        })
        self.assertTrue(any("DONATION_SUBTOTAL_MISMATCH:calc=121800248,sub=121808248,diff=-8000" in f for f in flags2))

        flags2_tot = validate_form02_consistency({
            "donation_individual": 0,
            "donation_corp": 0,
            "donation_political_org": 2100000,
            "donation_subtotal": 2100000,
            "donation_total": 210000,
        })
        self.assertTrue(any("DONATION_TOTAL_MISMATCH" in f for f in flags2_tot))

        self.assertEqual(
            validate_form13_consistency({
                "ordinary_expense_total": 161429,
                "exp_personnel": 0,
                "exp_utility": 0,
                "exp_supplies": 6018,
                "exp_office": 155411,
                "political_expense_total": 2024665,
                "exp_org_activity": 1974665,
                "exp_grants": 50000,
                "expense_grand_total": 2186094,
            }),
            [],
        )
        flags13 = validate_form13_consistency({
            "ordinary_expense_total": 161429,
            "political_expense_total": 2024665,
            "expense_grand_total": 218609,
        })
        self.assertTrue(any("EXPENSE_GRAND_TOTAL_MISMATCH" in f for f in flags13))

    def test_horizontal_ltr_preprocess_and_multi_zero_rejection(self):
        import numpy as np

        class _MockRec:
            input_width = 160
            input_height = 32

            def preprocess(self, _img):
                raise AssertionError("Must not call 90-degree rotating preprocess when input_width/input_height set")

        # Portrait/square crop (h=56, w=40 -> h > w * 0.8) must remain unrotated LTR
        crop = np.zeros((56, 40, 3), dtype=np.uint8)
        crop[0:8, 0:8, :] = 255  # top-left bright marker (BGR -> RGB same)
        tensor = _preprocess_horizontal_ltr(_MockRec(), crop)
        self.assertEqual(tensor.shape, (1, 3, 32, 160))
        self.assertGreater(float(tensor[0, 0, 1, 2]), 0.5)
        self.assertLess(float(tensor[0, 0, 30, 2]), -0.5)

        # Single '0' is allowed; '00', '000', and split multi-zeros are rejected and flagged
        self.assertEqual(join_split_amount_cells(["0"], allow_zero=True), 0)
        self.assertIsNone(join_split_amount_cells(["00"], allow_zero=True))
        self.assertIsNone(join_split_amount_cells(["000"], allow_zero=True))
        self.assertIsNone(join_split_amount_cells(["00", "0 0", "0"], allow_zero=True))

        self.assertFalse(is_suspicious_multi_zero_cells(["0"]))
        self.assertTrue(is_suspicious_multi_zero_cells(["00"]))
        self.assertTrue(is_suspicious_multi_zero_cells(["000"]))
        self.assertTrue(is_suspicious_multi_zero_cells(["00", "0 0", "0"]))

        s2_multi_zero = parse_son2_summary_structured([
            [("", 1.0), ("(ウ)政治団体からの寄附", 0.99), ("00", 0.99), ("0 0", 0.99), ("0", 0.99)],
        ])
        self.assertIsNone(s2_multi_zero["donation_political_org"])
        self.assertIn("SUSPICIOUS_MULTI_ZERO_AMOUNT:donation_political_org", s2_multi_zero.get("_multi_zero_flags", []))
        self.assertIn("SUSPICIOUS_MULTI_ZERO_AMOUNT:donation_political_org", validate_form02_consistency(s2_multi_zero))

        cov = parse_son1_cover_structured([], fallback_text="3 代 表 者目 の 氏 名 (姓) 菊池 (名) 攻\n4会計責任者の氏名 (姓) 木下 (名) 剛志")
        self.assertEqual(cov["representative_name_raw"], "菊池 攻")
        self.assertEqual(cov["treasurer_name_raw"], "木下 剛志")

        s13 = parse_son13_expense_summary_structured([
            [("(3) 備品・消耗品費", 0.99), ("6,018", 0.99), ("0", 0.99)],
            [("(4) 事務所費", 0.99), ("155,411", 0.99), ("0", 0.99)],
            [("小 計", 0.99), ("161,429", 0.99), ("0", 0.99)],
            [("政 活 動 費 (1)組織活動費", 0.99), ("1,974,665", 0.99), ("0", 0.99)],
            [("小 計", 0.99), ("2,024,665", 0.99), ("○", 0.99)],
            [("合 計", 0.99), ("2,186,094", 0.99), ("", 0.99)],
        ])
        self.assertEqual(s13["ordinary_expense_total"], 161429)
        self.assertEqual(s13["political_expense_total"], 2024665)
        self.assertEqual(s13["expense_grand_total"], 2186094)

    def test_multipart_grouping_and_monotonic_form_sequence(self):
        m1 = _parse_pdf_metadata("2025_総務省_れいわ新選組（１／４）〔表紙、収支の総括表、収入(1)〕.pdf")
        m2 = _parse_pdf_metadata("2025_総務省_れいわ新選組（２／４）〔収入(2)〕.pdf")
        self.assertEqual(m1["report_group_key"], m2["report_group_key"])
        self.assertEqual((m1["part_no"], m1["total_parts"]), (1, 4))
        self.assertEqual((m2["part_no"], m2["total_parts"]), (2, 4))

        h1 = _parse_pdf_metadata("2025_北海道_1012_日本共産党石狩地区委員会(その1) (PDF 2.31MB).pdf")
        h2 = _parse_pdf_metadata("2025_北海道_1012_日本共産党石狩地区委員会(その2) (PDF 2.2MB).pdf")
        self.assertEqual(h1["report_group_key"], h2["report_group_key"])
        self.assertEqual((h1["part_no"], h2["part_no"]), (1, 2))

        hyogo = _parse_pdf_metadata("2025_兵庫県_21世紀研究所(011025).pdf")
        self.assertEqual((hyogo["part_no"], hyogo["total_parts"]), (1, 1))
        self.assertIn("011025", hyogo["org_name_listed"])

        pages_info = [
            {"part_no": 1, "page_no": 1, "detected_form_no": None, "row_form_no": None, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 1, "page_no": 2, "detected_form_no": 2, "row_form_no": 2, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 1, "page_no": 3, "detected_form_no": 7, "row_form_no": 7, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 2, "page_no": 1, "detected_form_no": None, "row_form_no": None, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 2, "page_no": 2, "detected_form_no": 7, "row_form_no": 7, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 2, "page_no": 3, "detected_form_no": 15, "row_form_no": 15, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 2, "page_no": 4, "detected_form_no": 1, "row_form_no": 1, "is_attachment": 0, "has_rows": True, "raw_text_hint": "資産等の有無"},
            {"part_no": 2, "page_no": 5, "detected_form_no": 7, "row_form_no": None, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 2, "page_no": 6, "detected_form_no": 20, "row_form_no": None, "is_attachment": 0, "has_rows": False, "raw_text_hint": "宣誓書"},
            {"part_no": 2, "page_no": 7, "detected_form_no": None, "row_form_no": None, "is_attachment": 1, "has_rows": False, "raw_text_hint": "政治資金監査報告書"},
        ]
        resolved = resolve_report_page_forms(pages_info)
        # p1=1, continuation across part 2 page 1 -> 7, (その17) misread as 1 -> 17, 7 after 15 -> 17, oath -> 20, audit -> 0
        self.assertEqual(resolved, [1, 2, 7, 7, 7, 15, 17, 17, 20, 0])

    def test_son20_not_discarded_as_attachment_and_son17_title(self):
        oath_txt = "宣誓書 添付書類（領収書等の写し・政治資金監査報告書・確認書）"
        self.assertFalse(_is_non_form_attachment(oath_txt))
        self.assertEqual(_match_form_by_title(oath_txt), 20)
        self.assertEqual(_match_form_by_title("資産等の有無 資産等の項目別区分"), 17)
        self.assertTrue(_is_non_form_attachment("政治資金監査報告書 1 監査の概要"))

    def test_son2_candidate_and_equation_solver(self):
        self.assertEqual(join_split_amount_cells(["2,938,2098"]), 2938209)
        self.assertEqual(join_split_amount_cells(["1 0 0", "○ ○ ○"]), 100000)
        self.assertIn(761056, extract_row_amount_candidates(["761.056 -57 204"]))
        self.assertIn(4348354, extract_row_amount_candidates(["4.348,354 4,538206"]))

        # Double-strikethrough + trailing border digit reconciled by both equations
        grid = [
            [("収入総額", 0.99), ("5,109,410", 0.99)],
            [("(前年からの繰越額)", 0.99), ("5,109,410", 0.99)],
            [("(本年の収入額)", 0.99), ("0", 0.99)],
            [("支出総額", 0.99), ("761.056 -57 204", 0.99)],
            [("翌年への繰越額", 0.99), ("4.348,354 4,538206", 0.99)],
        ]
        s2 = parse_son2_summary_structured(grid)
        self.assertEqual(s2["total_income"], 5109410)
        self.assertEqual(s2["total_expense"], 761056)
        self.assertEqual(s2["carry_over_next"], 4348354)

        # Split-box leading '111' border vs real leading '11'
        grid_split = [
            [("収入総額", 0.99), ("4 5", 0.99), ("3 5 7", 0.99), ("2 1 0", 0.99)],
            [("(前年からの繰越額)", 0.99), ("2 9", 0.99), ("7 9 5", 0.99), ("0 0 0", 0.99)],
            [("(本年の収入額)", 0.99), ("1 5", 0.99), ("5 6 2", 0.99), ("2 1 0", 0.99)],
            [("支出総額", 0.99), ("1", 0.99), ("1 1", 0.99), ("0 3 1", 0.99), ("3 6 1", 0.99)],
            [("翌年への繰越額", 0.99), ("3 4", 0.99), ("3 2 5", 0.99), ("8 4 9", 0.99)],
        ]
        s2_split = parse_son2_summary_structured(grid_split)
        self.assertEqual(s2_split["total_expense"], 11031361)

    def test_son17_pixel_yes_no_hints(self):
        import numpy as np

        img = np.full((120, 320, 3), 255, dtype=np.uint8)
        # Header row + 2 item rows: ア marked in 無 (col 2), イ marked in 有 (col 1)
        boxes = [
            [(10, 10, 200, 38), (205, 10, 250, 38), (255, 10, 300, 38)],
            [(10, 42, 200, 74), (205, 42, 250, 74), (255, 42, 300, 74)],
            [(10, 78, 200, 110), (205, 78, 250, 110), (255, 78, 300, 110)],
        ]
        rec_grid = [
            [("資産等の項目別区分", 0.99), ("有", 0.99), ("無", 0.99)],
            [("ア 土地", 0.99), ("□", 0.60), ("Z", 0.40)],
            [("イ 建物", 0.99), ("V", 0.40), ("□", 0.60)],
        ]
        # Draw solid mark in ア-無 (220..235 in row 1 col 2 -> x=265..290, y=48..68)
        img[48:68, 265:290, :] = 0
        # Draw solid mark in イ-有 (row 2 col 1 -> x=215..240, y=84..104)
        img[84:104, 215:240, :] = 0
        hints = _inspect_son17_asset_hints(img, boxes, rec_grid)
        self.assertEqual(hints.get("ア"), 0)
        self.assertEqual(hints.get("イ"), 1)
        rows17, _ = parse_son17_asset_summary(rec_grid, asset_hints=hints)
        by_key = {r["item_key"]: r["has_asset"] for r in rows17}
        self.assertEqual(by_key["ア"], 0)
        self.assertEqual(by_key["イ"], 1)

    def test_solver_never_overwrites_zero_or_anchored_son13(self):
        # Pattern 1 (ID=3087): explicit carry_over_prev=0 must never be overwritten while
        # income_current_year corrupted as '-2,100,0000' -> 2,100,000 is repaired to 12,100,000.
        grid_3087 = [
            [("収", 0.99), ("入 総 額", 0.99), ("12, 100,0000", 0.99)],
            [("(前年からの繰越額)", 0.99), ("0", 0.99)],
            [("(本年の収入額)", 0.99), ("-2,100,0000", 0.99)],
            [("支", 0.99), ("出 総 額", 0.99), ("1, 158, 560", 0.99)],
            [("翌", 0.99), ("年への繰越額", 0.99), ("10,941,440", 0.99)],
            [("金額", 0.99), ("0", 0.99)],
            [("(ウ)政治団体からの寄附", 0.99), ("12,000,0000", 0.99)],
            [("小 計", 0.99), ("12,100,0000", 0.99)],
            [("合計", 0.99), ("12,100,0000", 0.99)],
        ]
        s2_3087 = parse_son2_summary_structured(grid_3087)
        self.assertEqual(s2_3087["carry_over_prev"], 0)
        self.assertEqual(s2_3087["income_current_year"], 12100000)
        self.assertEqual(s2_3087["total_income"], 12100000)
        self.assertEqual(s2_3087["total_expense"], 1158560)
        self.assertEqual(s2_3087["carry_over_next"], 10941440)

        # Pattern 2 (ID=41639): primary (12691, 50000, 152691) must not collapse to secondary (2691, 50000, 52691)
        # before or after anchoring against Form 2 total_expense=152691.
        grid_41639 = [
            [("小 計", 0.99), ("1", 0.99), ("2", 0.99), ("6 9 1", 0.99)],
            [("2政治活動費 (1)組費", 0.99), ("5 0", 0.99), ("0 0 0", 0.99)],
            [("小 計", 0.99), ("5 0", 0.99), ("0 0 0", 0.99)],
            [("合 計", 0.99), ("1 5 2", 0.99), ("6 9 1", 0.99)],
        ]
        s13_41639 = parse_son13_expense_summary_structured(grid_41639)
        self.assertEqual(s13_41639["ordinary_expense_total"], 12691)
        self.assertEqual(s13_41639["expense_grand_total"], 152691)
        reconcile_son13_with_summary2(s13_41639, 152691)
        self.assertEqual(s13_41639["expense_grand_total"], 152691)
        self.assertEqual(s13_41639["ordinary_expense_total"], 12691)

    def test_step_c_residual_fixes_and_filename_org_name(self):
        # 1. Filename metadata strips (PDF 83.6KB)/(PDF形式) & marks has_org_in_filename=True
        meta_chiba = _parse_pdf_metadata("2025_千葉県_〇〇後援会 (PDF 83.6KB)__1234.pdf")
        self.assertTrue(meta_chiba["has_org_in_filename"])
        self.assertEqual(meta_chiba["org_name_listed"], "〇〇後援会")

        # 2. Cover parser strips right-column checkbox bleed and restores 税理士 prefix via kana
        cov = parse_son1_cover_structured([
            [("1 政治団体の名称", 0.99), ("理士による玉木雄一郎後援会 X □ □ 政 政", 0.99)],
            [("(ふりがな)", 0.99), ("ぜいりしによるたまきゆういちろうこうえんかい", 0.99)],
        ])
        self.assertEqual(cov["org_name_raw"], "税理士による玉木雄一郎後援会")

        # 3. その17 recognizes 囚/図/IZ vs empty/"" + inner hole fill comparison
        import numpy as np
        rows17, _ = parse_son17_asset_summary([
            [("ア 土地", 0.99), ("□", 0.99), ("囚", 0.99)],
            [("イ 建物", 0.99), ("", 0.99), ("図", 0.99)],
            [("ウ 地上権", 0.99), ("IZ", 0.99), ("□", 0.99)],
        ])
        by_k = {r["item_key"]: r["has_asset"] for r in rows17}
        self.assertEqual(by_k["ア"], 0)
        self.assertEqual(by_k["イ"], 0)
        self.assertEqual(by_k["ウ"], 1)

        img17 = np.full((80, 400, 3), 255, dtype=np.uint8)
        boxes17 = [[(10, 10, 180, 70), (190, 10, 290, 70), (295, 10, 395, 70)]]
        # Draw hollow 32x32 square in both centered boxes, plus inner check stroke in 無 (col 2)
        import cv2
        cv2.rectangle(img17, (224, 24), (256, 56), (0, 0, 0), 2)
        cv2.rectangle(img17, (329, 24), (361, 56), (0, 0, 0), 2)
        cv2.line(img17, (333, 40), (344, 52), (0, 0, 0), 3)
        cv2.line(img17, (344, 52), (357, 28), (0, 0, 0), 3)
        hints17 = _inspect_son17_asset_hints(img17, boxes17, [[("ア 土地", 0.99), ("□", 0.5), ("□", 0.5)]])
        self.assertEqual(hints17.get("ア"), 0)

        # 4. その13 title typo + preceding standalone amount line + その2 startswith repair (3095)
        self.assertEqual(_match_form_by_title("(:) 支上の総括表"), 13)
        self.assertEqual(_match_form_by_title("(4) 潮収書等を致し新かった"), 1015)
        s13_prev = parse_son13_expense_summary_structured([
            [("1 経常経費", 0.99), ("330", 0.99)],
            [("小 計", 0.99), ("", 0.99)],
            [("合 計", 0.99), ("330", 0.99)],
        ])
        self.assertEqual(s13_prev["ordinary_expense_total"], 330)
        self.assertEqual(s13_prev["expense_grand_total"], 330)

        s2_3095 = parse_son2_summary_structured([
            [("収入総額", 0.99), ("74,344,277", 0.99)],
            [("(前年からの繰越額)", 0.99), ("52,254.06", 0.99)],
            [("(本年の収入額)", 0.99), ("22,090,213", 0.99)],
            [("支出総額", 0.99), ("18,195,223", 0.99)],
            [("翌年への繰越額", 0.99), ("56,149,054", 0.99)],
        ])
        self.assertEqual(s2_3095["carry_over_prev"], 52254064)

        # 5. その20 protection against is_attachment & trailing blank/note after その20 becomes 0
        self.assertFalse(_is_non_form_attachment("真実に相違ありません 添付書類（政治資金監査報告書）"))
        res_seq = resolve_report_page_forms([
            {"part_no": 1, "page_no": 1, "detected_form_no": 1, "row_form_no": 1, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 1, "page_no": 2, "detected_form_no": 20, "row_form_no": None, "is_attachment": 1, "has_rows": False, "raw_text_hint": "宣誓書"},
            {"part_no": 1, "page_no": 3, "detected_form_no": 5, "row_form_no": None, "is_attachment": 0, "has_rows": True, "raw_text_hint": "切れ文字"},
        ])
        self.assertEqual(res_seq, [1, 20, 0])

    def test_drop57_son7_son15_detail_classification_and_cross_form_reconciliation(self):
        """Drop 57: こ の 計 / 合計 separation, 3-digit stop rule, その2都小計, and cross-form reconciliation."""
        from pipeline.extractor import is_garbled_scanner_text
        from pipeline.forms import (
            extract_row_amount_candidates,
            parse_son2_summary_structured,
        )
        from pipeline.validator import validate_page_rows

        # 1. 3-digit subcolumn stop rule, standalone 0, clipped comma, 4-zero comma typos, and unit prefix
        self.assertEqual(join_split_amount_cells(["30", "0 0 0", "2"]), 30000)
        self.assertEqual(join_split_amount_cells(["18", "880", "1 2"]), 18880)
        self.assertEqual(join_split_amount_cells(["0", "1 2"], allow_zero=True), 0)
        self.assertEqual(join_split_amount_cells(["61,60"]), 61600)
        self.assertEqual(join_split_amount_cells(["H 5", "干 0 0 0", "円 0 0 0"]), 5000000)
        self.assertEqual(join_split_amount_cells(["日) 2", "T 0 0 0", "円 0 0 0"]), 2000000)
        c_10m = extract_row_amount_candidates(["10,0000, 000"], allow_zero=False, include_summary_trims=False)
        self.assertIn(10000000, c_10m)
        c_50k = extract_row_amount_candidates(["百万 1", "千 5 0", "円 0 0 0"], allow_zero=False, include_summary_trims=False)
        self.assertEqual(c_50k[:2], [150000, 50000])

        # 2. その7 & その15: こ の 計 / 合計 / △計 must never double-count; noisy border rows dropped; split merged dates
        son7_page = [
            [("1", 0.99), ("南大阪政任懇和会", 0.98), ("500,000", 0.99), ("R7/6/30", 0.99), ("東京都...", 0.99), ("浦野靖人", 0.99)],
            [("2", 0.99), ("東大阪改善部会", 0.98), ("500,000", 0.99), ("R7/12/11", 0.99), ("東京都...", 0.99), ("浦野靖人", 0.99)],
            [("3", 0.99)],
            [("その他の寄附", 0.99), ("4 4 4", 0.99)],
            [("1,000,000", 0.99)],
        ]
        rows7, p_tot7 = parse_form_detail_grid(7, son7_page)
        self.assertEqual(len(rows7), 3)
        self.assertEqual(rows7[2]["row_kind"], "other_aggregate")
        self.assertEqual(rows7[2]["amount_candidates"], [0])

        son15_page = [
            [("1", 0.99), ("景品代", 0.99), ("61,60", 0.99), ("R7/11/10", 0.99), ("店A", 0.99), ("堺市", 0.99)],
            [("2", 0.99), ("景品代", 0.99), ("221,969", 0.99), ("R7/11/10", 0.99), ("店B", 0.99), ("羽曳野市", 0.99)],
            [("5", 0.99), ("1", 0.99), ("1", 0.99)],
            [("こ の 計", 0.99), ("283,569", 0.99), ("R", 0.90)],
            [("その他の支出", 0.99), ("49,020", 0.99)],
            [("合 計", 0.99), ("332,589", 0.99)],
        ]
        rows15, p_tot15 = parse_form_detail_grid(15, son15_page)
        self.assertEqual(p_tot15, 283569)
        validated15, rev15 = validate_page_rows(rows15, page_total=p_tot15)
        self.assertEqual(rev15, 0)
        self.assertEqual(sum(r["amount"] or 0 for r in validated15), 332589)

        # Merged multi-date row expansion + mixed cell split
        merged_15 = [
            [
                ("1 2", 0.99),
                ("会費", 0.99),
                ("20,000 11,000", 0.99),
                ("R7/6/16 R7/8/20", 0.99),
                ("団体X\n団体Y", 0.99),
                ("住所X\n住所Y", 0.99),
            ]
        ]
        exp_rows, _ = parse_form_detail_grid(15, merged_15)
        self.assertEqual(len(exp_rows), 2)
        self.assertEqual([r["amount_candidates"][0] for r in exp_rows], [20000, 11000])
        self.assertEqual([r["date_str"] for r in exp_rows], ["R7/6/16", "R7/8/20"])

        mixed_15 = [
            [("1 昼食弁当代", 0.99), ("10, 584 R7/1/27 (株)あさ乃", 0.99), ("東京都千代田区", 0.99)],
        ]
        mix_rows, _ = parse_form_detail_grid(15, mixed_15)
        self.assertEqual(len(mix_rows), 1)
        self.assertEqual(mix_rows[0]["amount_candidates"], [10584])
        self.assertEqual(mix_rows[0]["date_str"], "R7/1/27")

        # 3. Scanner garble detection catches replacement-square/cid layers
        self.assertTrue(is_garbled_scanner_text("■ ね ■\n′lヽ ヨ■\n(cid:8270) △"))

        # 4. その2 ゜-zero, 合計(ア+イ), and その2都 right-column 政治活動費小計
        s2_pref = parse_son2_summary_structured([
            [("収入総額", 0.99), ("250,000", 0.99), ("1 経常経費", 0.99), ("", 0.99)],
            [("前年からの繰越額", 0.99), ("゜", 0.99), ("小計", 0.99), ("30,000", 0.99)],
            [("本年の収入額", 0.99), ("250,000", 0.99), ("2 政治活動費", 0.99), ("", 0.99)],
            [("個人からの寄附", 0.99), ("250,000", 0.99), ("小計", 0.99), ("゜", 0.99)],
            [("合計(ア+イ)", 0.99), ("250,000", 0.99), ("支出総額", 0.99), ("30,000", 0.99)],
            [("翌年への繰越額", 0.99), ("220,000", 0.99)],
        ])
        self.assertEqual(s2_pref["carry_over_prev"], 0)
        self.assertEqual(s2_pref["donation_subtotal"], 250000)
        self.assertEqual(s2_pref["donation_total"], 250000)
        self.assertEqual(s2_pref["ordinary_expense_total"], 30000)
        self.assertEqual(s2_pref["political_expense_total"], 0)

        # 5. End-to-end DB cross-form reconciliation resolves [150000, 50000] -> 50000 & missing political_expense_total
        with tempfile.TemporaryDirectory() as tmp:
            b_db = os.path.join(tmp, "batch.db")
            base_db = os.path.join(tmp, "base.db")
            conn = connect_db(b_db)
            init_schema(conn)
            with conn:
                conn.execute("INSERT INTO pdf_files(file_id, file_path, file_hash, total_pages, registered_at) VALUES (1, '2025_総務省_テスト会__999.pdf', 'h1', 4, 'now')")
                for p, fn in ((1, 1), (2, 2), (3, 7), (4, 15)):
                    conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, status, detected_form_no, updated_at) VALUES (?, 1, ?, 'done', ?, 'now')", (p, p, fn))
                conn.execute(
                    "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, payer_or_payee, raw_text) VALUES (1, 1, 1, 'その1(表紙)', '政治団体の名称', NULL, 'テスト会', 'テスト会')"
                )
                for lbl, amt in (("収入総額", 50000), ("本年の収入額", 50000), ("支出総額", 20000), ("翌年への繰越額", 30000), ("合計(ア+イ)", 50000)):
                    conn.execute(
                        "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, raw_text) VALUES (2, 1, 2, 'その2(収支の総括表)', ?, ?, ?)",
                        (lbl, amt, f"{lbl} | {amt}"),
                    )
                conn.execute(
                    "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, amount, date_str, payer_or_payee, raw_text) VALUES (3, 1, 3, 'その7(寄附の内訳)', 150000, 'R7/5/28', '労組A', '1 | 労組A | 十億 | 百万 1 | 千 5 0 | 円 0 0 0 | R7/5/28')"
                )
                conn.execute(
                    "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, raw_text) VALUES (4, 1, 4, 'その15(政治活動費の内訳)', '印刷費', 20000, 'R7/6/1', '印刷社', '1 | 印刷費 | 20,000 | R7/6/1 | 印刷社')"
                )
            conn.close()
            sync_batch_db_to_base_db(b_db, base_db)
            bc = connect_base_db(base_db)
            f7_amt = bc.execute("SELECT amount FROM form_07_donations WHERE row_kind='detail'").fetchone()[0]
            f2_pol = bc.execute("SELECT political_expense_total FROM form_02_summary").fetchone()[0]
            bc.close()
            self.assertEqual(f7_amt, 50000)
            self.assertEqual(f2_pol, 20000)

    def test_drop58_cr_bd_07_grid_amounts_solvers_and_dedup(self):
        """Drop 58 (CR-BD-07): split-box amount guards, その2/その13 solvers, その15 page parsing, and cross-form repair."""
        # 1. Split-box amount edge cases & no IndexError on trailing '1 1'
        self.assertEqual(join_split_amount_cells(["1 1"]), 11)
        self.assertEqual(join_split_amount_cells(["1円", "610", "010"]), 610010)
        self.assertEqual(join_split_amount_cells(["1", "12 0 0"]), 1200)
        self.assertEqual(join_split_amount_cells(["19,4 1 2", "円 3 7 0"]), 12370)
        self.assertEqual(join_split_amount_cells(["2. 5 7", "5 4 0"], allow_zero=True), 257540)

        # Detail mode must not emit spurious 2nd candidate for normal 10k/40k boxes or normalized '3,0000, 000'
        self.assertEqual(extract_row_amount_candidates(["1 0", "9 0 0"], include_summary_trims=False), [10900])
        self.assertEqual(extract_row_amount_candidates(["3,0000, 000"], include_summary_trims=False), [3000000])
        # 3-box million-column border noise allows alternate candidate
        self.assertEqual(extract_row_amount_candidates(["15", "2 7 5", "0 8 0"], include_summary_trims=False), [15275080, 275080])
        self.assertEqual(extract_row_amount_candidates(["百7", "5 0 0", "0 0 0"], include_summary_trims=False), [7500000, 500000])

        # 2. Detail grid parsing: '2. 5 7' other_aggregate, merged 'そ今ロの他支計出' on 0-detail page, slash date, and 'の頁の小叶'
        rows_2766, _ = parse_form_detail_grid(15, [[("その他の支出", 1.0), ("", 1.0), ("2. 5 7", 1.0), ("5 4 0", 1.0)]])
        self.assertEqual(rows_2766[0]["row_kind"], "other_aggregate")
        self.assertEqual(rows_2766[0]["amount_candidates"], [257540])

        rows_3065_p10, _ = parse_form_detail_grid(15, [[("そ 今ロ の 他 の 支 計 出", 1.0), ("480,850 480,850 ゜", 1.0)]])
        self.assertEqual(len(rows_3065_p10), 1)
        self.assertEqual(rows_3065_p10[0]["row_kind"], "other_aggregate")
        self.assertEqual(rows_3065_p10[0]["amount_candidates"], [480850])

        rows_3065_p17, pt_3065_p17 = parse_form_detail_grid(
            15,
            [
                [("20,000", 1.0), ("/11/26", 1.0), ("さいとう健", 1.0)],
                [("‘ ヽ", 1.0), ("の 頁 の 小 叶", 1.0), ("44,840", 1.0)],
            ],
        )
        self.assertEqual(len(rows_3065_p17), 1)
        self.assertEqual(rows_3065_p17[0]["amount_candidates"], [20000])
        self.assertEqual(rows_3065_p17[0]["date_str"], "/11/26")
        self.assertEqual(pt_3065_p17, 44840)

        # 3. その2 identity solver + tail-clipped donation_total repair (16,965,020 vs 16,965,026)
        s2_out = {
            "carry_over_prev": 1000000,
            "income_current_year": 500000,
            "total_income": 1500000,
            "total_expense": 300000,
            "carry_over_next": 120000,
        }
        reconcile_son2_with_identities(s2_out, {})
        self.assertEqual(s2_out["carry_over_next"], 1200000)

        s2_clip = parse_son2_summary_structured([
            [("個人からの寄附", 0.99), ("16,965,026", 0.99)],
            [("小計(ア)+(イ)+(ウ)", 0.99), ("16,965,026", 0.99)],
            [("合計(ア+イ)", 0.99), ("16,965,020", 0.99)],
        ])
        self.assertEqual(s2_clip["donation_subtotal"], 16965026)
        self.assertEqual(s2_clip["donation_total"], 16965026)

        # 4. その13 split-cell 小計 + anchored recovery inside reconcile_son13_with_summary2
        f13_split = parse_son13_expense_summary_structured([
            [("(1)人", 1.0), ("件", 1.0), ("費", 1.0), ("1,786,852", 1.0)],
            [("(4)事 小", 1.0), ("ぁマタ勺", 1.0), ("所", 1.0), ("計", 1.0), ("費", 1.0), ("2,938,572 270,989", 1.0), ("゜", 1.0)],
            [("(6)そ 小", 1.0), ("0)", 1.0), ("他", 1.0), ("0)", 1.0), ("経 計", 1.0), ("費", 1.0), ("4,097,073 215,280", 1.0)],
            [("合", 1.0), ("計", 1.0), ("7,035,645", 1.0)],
        ])
        self.assertEqual(f13_split["ordinary_expense_total"], 2938572)
        self.assertEqual(f13_split["political_expense_total"], 4097073)
        self.assertEqual(f13_split["expense_grand_total"], 7035645)

        f13_anch = {"ordinary_expense_total": 3475044, "political_expense_total": 10825, "expense_grand_total": 14309869}
        reconcile_son13_with_summary2(f13_anch, 14309869)
        self.assertEqual(f13_anch["political_expense_total"], 10834825)

        # 5. End-to-end DB cross-form repair: subsequence drop on その13 + zero-donation completion without その7 pages
        with tempfile.TemporaryDirectory() as tmp:
            b_db = os.path.join(tmp, "batch.db")
            base_db = os.path.join(tmp, "base.db")
            conn = connect_db(b_db)
            init_schema(conn)
            with conn:
                conn.execute("INSERT INTO pdf_files(file_id, file_path, file_hash, total_pages, registered_at) VALUES (1, '2025_総務省_検査会__888.pdf', 'h2', 4, 'now')")
                for p, fn in ((1, 1), (2, 2), (3, 13), (4, 15)):
                    conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, status, detected_form_no, updated_at) VALUES (?, 1, ?, 'done', ?, 'now')", (p, p, fn))
                conn.execute("INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, payer_or_payee, raw_text) VALUES (1, 1, 1, 'その1(表紙)', '政治団体の名称', '検査会', '検査会')")
                for lbl, amt in (("収入総額", 200000), ("本年の収入額", 200000), ("支出総額", 6851598), ("翌年への繰越額", 0)):
                    conn.execute(
                        "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, raw_text) VALUES (2, 1, 2, 'その2(収支の総括表)', ?, ?, ?)",
                        (lbl, amt, f"{lbl} | {amt}"),
                    )
                for lbl, amt in (("小計", 311402), ("組織活動費", 374096), ("政治活動費小計", 374096), ("合計", 6851598)):
                    conn.execute(
                        "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, raw_text) VALUES (3, 1, 3, 'その13(支出の総括表)', ?, ?, ?)",
                        (lbl, amt, f"{lbl} | {amt}"),
                    )
                conn.execute(
                    "INSERT INTO extracted_rows(job_id, file_id, page_no, section_type, item_name, amount, date_str, payer_or_payee, raw_text) VALUES (4, 1, 4, 'その15(政治活動費の内訳)', '印刷費', 3740196, 'R7/7/1', '印刷社', '1 | 印刷費 | 3,740,196 | R7/7/1 | 印刷社')"
                )
            conn.close()
            sync_batch_db_to_base_db(b_db, base_db)
            bc = connect_base_db(base_db)
            f2_don = bc.execute("SELECT donation_subtotal, donation_total FROM form_02_summary").fetchone()
            f13_r = bc.execute("SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary").fetchone()
            bc.close()
            self.assertEqual((f2_don[0], f2_don[1]), (0, 0))
            self.assertEqual((f13_r[0], f13_r[1], f13_r[2]), (3111402, 3740196, 6851598))

    def test_drop59_cr_oq_11_strikethrough_forms_and_detail_rows(self):
        """Drop 59 (CR-OQ-11): その2/その13 2-band strikethrough cells, split yen box, and その15 non-expansion."""
        # 1. Split 3-digit box strikethrough on その2 (primary=unstruck 5,828,689, fallback=5,868,891)
        grid_s2 = [
            [("収入総額", 0.99), ("5\n⟦STRIKE:十⟧", 0.99), ("8 2 8\n⟦STRIKE:8 6 8⟧", 0.99), ("6 8 9\n⟦STRIKE:8 9 1⟧", 0.99)],
            [("前年からの繰越額", 0.99), ("1", 0.99), ("2 1 8", 0.99), ("6 8 5", 0.99)],
            [("本年の収入額", 0.99), ("4", 0.99), ("6 1 0", 0.99), ("0 0 4\n⟦STRIKE:2 0 6⟧", 0.99)],
            [("支出総額", 0.99), ("5", 0.99), ("1 1 6", 0.99), ("5 0 0", 0.99)],
            [("翌年への繰越額", 0.99), ("7 1 2\n⟦STRIKE:7 5 2⟧", 0.99), ("1 8 9\n⟦STRIKE:3 9 1⟧", 0.99)],
            [("個人からの寄附", 0.99), ("4\n⟦STRIKE:+⟧", 0.99), ("1 0 1\n⟦STRIKE:1 4 2⟧", 0.99), ("9 5\n⟦STRIKE:1 - 6⟧", 0.99), ("8\n⟦STRIKE:-9⟧", 0.99)],
            [("政治団体からの寄附", 0.99), ("5 0 0", 0.99), ("0 0 0", 0.99)],
            [("小計(ア)+(イ)+(ウ)", 0.99), ("4\n全", 0.99), ("6 0 1\n⟦STRIKE:6 4 2⟧", 0.99), ("9 5\n⟦STRIKE:1 6-6-⟧", 0.99), ("8", 0.99)],
            [("合計(ア+イ)", 0.99), ("4\n十", 0.99), ("6 0 1\n⟦STRIKE:6 4 2⟧", 0.99), ("9 5\n⟦STRIKE:-1-6⟧", 0.99), ("8\n⟦STRIKE:-8⟧", 0.99)],
        ]
        s2_res = parse_son2_summary_structured(grid_s2)
        self.assertEqual(s2_res["total_income"], 5828689)
        self.assertEqual(s2_res["income_current_year"], 4610004)
        self.assertEqual(s2_res["carry_over_next"], 712189)
        self.assertEqual(s2_res["donation_individual"], 4101958)
        self.assertEqual(s2_res["donation_subtotal"], 4601958)
        self.assertEqual(s2_res["donation_total"], 4601958)

        # 2. Full-row その15 strikethrough correction must produce 1 clean unstruck row (not 2 expanded rows)
        grid_s15 = [
            [
                ("2", 0.99),
                ("会費\n⟦STRIKE:初穂料⟧", 0.99),
                ("2 0\n⟦STRIKE:44⟧", 0.99),
                ("0 0 0\n⟦STRIKE:444⟧", 0.99),
                ("R7/3/17\n⟦STRIKE:R7/1/20⟧", 0.99),
                ("後援会A\n⟦STRIKE:神社B⟧", 0.99),
                ("埼玉県川口市\n⟦STRIKE:東京都千代田区⟧", 0.99),
            ]
        ]
        rows15, _ = parse_form_detail_grid(15, grid_s15)
        self.assertEqual(len(rows15), 1)
        self.assertEqual(rows15[0]["item_name"], "会費")
        self.assertEqual(rows15[0]["amount_candidates"], [20000])
        self.assertEqual(rows15[0]["date_str"], "R7/3/17")
        self.assertEqual(rows15[0]["payer_or_payee"], "後援会A")

        # 3. Date-only strikethrough keeps adjacent 1-band unstruck unit+amount cell ('日\n2 | 0 0 0 | 0 0 0' -> 2,000,000)
        grid_s7 = [
            [
                ("1", 0.99),
                ("政党X", 0.99),
                ("日\n2", 0.99),
                ("0 0 0", 0.99),
                ("0 0 0", 0.99),
                ("R7/6/23\n⟦STRIKE:R7/6/30⟧", 0.99),
                ("東京都千代田区", 0.99),
            ]
        ]
        rows7, _ = parse_form_detail_grid(7, grid_s7)
        self.assertEqual(len(rows7), 1)
        self.assertEqual(rows7[0]["amount_candidates"], [2000000])
        self.assertEqual(rows7[0]["date_str"], "R7/6/23")

        # 4. Non-regression guards on clean multi-box amounts & noisy carry_over_next (RID=43810, RID=52347, RID=30121)
        from pipeline.forms import join_split_amount_cells

        self.assertEqual(join_split_amount_cells(["6", "7 2", "8", "0", "0"], allow_zero=True), 672800)
        self.assertEqual(join_split_amount_cells(["1 1", "一 一", "1 1", "1 1", "0"], allow_zero=True), 0)
        self.assertEqual(join_split_amount_cells(["5", "1 1 6", "5 0 0\n1"], allow_zero=True), 5116500)

        grid_30121 = [
            [("収入総額", 0.99), ("4 7 3", 0.99), ("2 3 8", 0.99)],
            [("前年からの繰越額", 0.99), ("2 3 4", 0.99), ("9 8 7", 0.99)],
            [("本年の収入額", 0.99), ("2 3 8", 0.99), ("2 5 1", 0.99)],
            [("支出総額", 0.99), ("2 1 0", 0.99), ("0 0 0", 0.99)],
            [("翌年への繰越額", 0.99), ("1\n2 6 1 3", 0.99), ("1\n2 3 18", 0.99)],
        ]
        s2_30121 = parse_son2_summary_structured(grid_30121)
        self.assertEqual(s2_30121["carry_over_next"], 263238)

    def test_drop62_fundmesh_lineage_improvements(self):
        """Drop 62 (CR-OQ-12): 表紙2行分割・明細カテゴリ3択ガード・日付ノイズ非ズレ・2766総括表。"""
        from pipeline.forms import (
            classify_detail_page_category,
            extract_detail_header_text,
            parse_son1_cover_structured,
        )

        # 1. Cover 2-line split diet candidate, fund_mgmt_notifier_name, '■ 支 部', '回'/'図', label guard
        cover_grid = [
            [("□ 政 党\n■ 支 部", 0.99), ("□ 政治資金規正法第18条の2第1項", 0.99)],
            [("回 有\n□ 無\n公 職 類 衆議院議員", 0.99), ("図 政治資金規正法第19条の7第1項\n第2号に係る国会議員関係政治団体", 0.99)],
            [("資金管理団体の届", 0.99), ("公職の候補者", 0.99)],
            [("出をした者の氏名 寺田 稔", 0.99), ("の氏名等(1人目) 阿部俊子\n公職の種類等 参議院議員(現職)", 0.99)],
        ]
        cov1 = parse_son1_cover_structured(cover_grid)
        self.assertEqual(cov1["is_cat_party_branch"], 1)
        self.assertEqual(cov1["is_fund_mgmt_org"], 1)
        self.assertEqual(cov1["is_diet_clause_2"], 1)
        self.assertEqual(cov1["fund_mgmt_notifier_name"], "寺田 稔")
        self.assertEqual(cov1["diet_candidate_name"], "阿部俊子")

        cover_guard_grid = [
            [("3 代表者の氏名 松村 祥史 回", 0.99), ("□ 政 党", 0.99)],
            [("□ 有", 0.99), ("公職の種類 資金管理団体", 0.99)],
            [("資金管理団体の届出をした者の氏名", 0.99), ("公職の候補者(2人目)", 0.99)],
        ]
        cov2 = parse_son1_cover_structured(cover_guard_grid)
        self.assertEqual(cov2["representative_name_raw"], "松村 祥史")
        self.assertIsNone(cov2["fund_mgmt_public_office"])
        self.assertIsNone(cov2["fund_mgmt_notifier_name"])
        self.assertIsNone(cov2["diet_candidate_name"])

        # 2. Detail category multi-choice template guard vs single-choice OCR variant
        self.assertIsNone(classify_detail_page_category(7, "1.個人 2.法人・その他の団体 3.政治団体"))
        self.assertIsNone(classify_detail_page_category(14, "1.光熱水費 2.備品・消耗品費 3.事務所費"))
        self.assertEqual(classify_detail_page_category(7, "1. 個 ノ"), "個人")
        self.assertEqual(classify_detail_page_category(7, "3. 政治巳体"), "政治団体")
        self.assertEqual(classify_detail_page_category(14, "3. 備品消耗品費"), "備品・消耗品費")
        self.assertEqual(classify_detail_page_category(15, "4. 宣伝事業費"), "機関紙誌の発行その他の事業費|宣伝事業費")

        hdr_grid = [
            [("3. 備品消耗品費", 0.99), ("", 1.0)],
            [("支出の目的", 0.99), ("金額", 0.99), ("年月日", 0.99), ("支出を受けた者の氏名", 0.99), ("住所", 0.99)],
            [("事務所家賃", 0.99), ("50,000", 0.99), ("R7/5/1", 0.99), ("株式会社不動産", 0.99), ("東京都", 0.99)],
        ]
        self.assertEqual(classify_detail_page_category(14, extract_detail_header_text(hdr_grid)), "備品・消耗品費")

        # 3. Date-suffix '1' border noise must NOT shift payee_name & address
        detail_rows, _ = parse_form_detail_grid(
            15,
            [
                [("4", 0.99), ("レタックス代", 0.99), ("66,440", 0.99), ("R6/2/15 1", 0.99), ("日本郵便株式会社/", 0.99), ("東京都千代田区大手町2-3-1", 0.99)],
                [("3", 0.99), ("会場使用料", 0.99), ("329,000", 0.99), ("R7/3/5", 0.99), ("1", 0.99), ("熊本市中央区桜町3-40", 0.99)],
            ],
        )
        self.assertEqual(len(detail_rows), 2)
        self.assertEqual(detail_rows[0]["payer_or_payee"], "日本郵便株式会社")
        self.assertEqual(detail_rows[0]["address"], "東京都千代田区大手町2-3-1")
        self.assertIsNone(detail_rows[1]["payer_or_payee"])
        self.assertEqual(detail_rows[1]["address"], "熊本市中央区桜町3-40")

        # Additional guard: fragment 'を し 名' must not populate fund_mgmt_notifier_name
        cov_frag = parse_son1_cover_structured([
            [("資金管理団体の届出", 0.99), ("", 1.0)],
            [("を し 名", 0.99), ("", 1.0)],
        ])
        self.assertIsNone(cov_frag["fund_mgmt_notifier_name"])
        self.assertIsNone(cov_frag["is_fund_mgmt_org"])

        # 4. その2 '1 1' (11M) + '317 3 1' (373) identity solver
        grid_2766 = [
            [("収入総額", 0.99), ("1 1", 0.99), ("4 7 6", 0.99), ("3 6 8", 0.99)],
            [("前年からの繰越額", 0.99), ("5", 0.99), ("1 3 1", 0.99), ("9 9 5", 0.99)],
            [("本年の収入額", 0.99), ("6", 0.99), ("3 4 4", 0.99), ("317 3 1", 0.99)],
            [("支出総額", 0.99), ("8", 0.99), ("3 7 2", 0.99), ("2 4 7", 0.99)],
            [("翌年への繰越額", 0.99), ("3", 0.99), ("1 0 4", 0.99), ("1 2 1", 0.99)],
        ]
        s2_2766 = parse_son2_summary_structured(grid_2766)
        self.assertEqual(s2_2766["total_income"], 11476368)
        self.assertEqual(s2_2766["income_current_year"], 6344373)


class TestSourcePdfUrlLookup(unittest.TestCase):
    def test_lookup_from_temp_csv(self) -> None:
        from pathlib import Path
        from pipeline.base_db import _get_download_list_url_by_filename, lookup_download_list_url

        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            csv_path = tmp_dir / "2025_download_list.csv"
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "データソース",
                    "区分",
                    "政治団体名/リンク名",
                    "ダウンロードURL",
                    "保存ファイル名",
                    "保存先パス",
                    "ダウンロード済みフラグ",
                ])
                writer.writerow([
                    "東京都",
                    "全4区分入口",
                    "恵政会（PDF形式：321KB）",
                    "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
                    "2025_東京都_恵政会.pdf",
                    r"D:\dev\Giin\Reports\2025\2025_東京都_恵政会.pdf",
                    "既ダウンロード",
                ])
                writer.writerow([
                    "大阪府",
                    "政党",
                    "テスト会",
                    "http://example.org/test.pdf",
                    "",
                    r"D:\dev\Giin\Reports\2025\2025_大阪府_テスト会.pdf",
                    "既ダウンロード",
                ])
                writer.writerow([
                    "埼玉県",
                    "その他",
                    "非HTTP団体",
                    r"C:\local\dummy.pdf",
                    "2025_埼玉県_非HTTP団体.pdf",
                    r"D:\dev\Giin\Reports\2025\2025_埼玉県_非HTTP団体.pdf",
                    "既ダウンロード",
                ])

            mapping = _get_download_list_url_by_filename(reports_dir=tmp_dir)
            self.assertEqual(
                mapping.get("2025_東京都_恵政会.pdf"),
                "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
            )
            self.assertEqual(
                mapping.get("2025_大阪府_テスト会.pdf"),
                "http://example.org/test.pdf",
            )
            self.assertNotIn("2025_埼玉県_非HTTP団体.pdf", mapping)

            # __2 suffix fallback lookup
            self.assertEqual(
                lookup_download_list_url(r"D:\dev\Giin\Reports\2025\2025_東京都_恵政会__2.pdf", reports_dir=tmp_dir),
                "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
            )
            self.assertEqual(
                lookup_download_list_url("2025_埼玉県_非HTTP団体.pdf", reports_dir=tmp_dir),
                "",
            )

    def test_sync_batch_to_base_chunked_commits_and_partial_rollback(self) -> None:
        """sync_batch_db_to_base_db commits every commit_batch_size reports and preserves committed batches on crash."""
        with self.assertRaises(ValueError):
            sync_batch_db_to_base_db("unused.db", "unused_base.db", commit_batch_size=0)
        with self.assertRaises(ValueError):
            sync_batch_db_to_base_db("unused.db", "unused_base.db", commit_batch_size=-1)

        with tempfile.TemporaryDirectory() as tmp:
            batch_db = os.path.join(tmp, "batch.db")
            base_db = os.path.join(tmp, "base.db")
            bconn = connect_db(batch_db)
            try:
                init_schema(bconn)
                for i in range(1, 6):
                    fake_pdf = os.path.join(tmp, f"2025_東京都_分割テスト団体{i}.pdf")
                    bconn.execute(
                        "INSERT INTO pdf_files(file_path, file_hash, total_pages, registered_at) VALUES (?, ?, ?, ?)",
                        (fake_pdf, f"hash_{i}", 1, "2026-01-01T00:00:00Z"),
                    )
                    fid = int(bconn.execute("SELECT last_insert_rowid()").fetchone()[0])
                    bconn.execute(
                        "INSERT INTO page_jobs(file_id, page_no, status, retry_count, needs_review, updated_at) VALUES (?, 1, 'pending', 0, 0, '2026-01-01T00:00:00Z')",
                        (fid,),
                    )
                    jid = int(bconn.execute("SELECT last_insert_rowid()").fetchone()[0])
                    commit_page_result(
                        bconn,
                        jid,
                        fid,
                        1,
                        [{"section_type": "その1(表紙)", "item_name": "政治団体の名称", "payer_or_payee": f"分割テスト団体{i}", "confidence": 0.99}],
                        0,
                        detected_form_no=1,
                    )
                bconn.commit()
            finally:
                bconn.close()

            stats = sync_batch_db_to_base_db(batch_db, base_db, commit_batch_size=2)
            self.assertEqual(stats["reports"], 5)
            # entities(1) + pdf_rows(ceil(5/2)=3) + grouped_files(ceil(5/2)=3) = 7 commits
            self.assertEqual(stats["commits"], 7)

            chk = connect_base_db(base_db)
            try:
                self.assertEqual(int(chk.execute("SELECT COUNT(*) FROM base_reports").fetchone()[0]), 5)
                self.assertEqual(int(chk.execute("SELECT COUNT(*) FROM form_01_cover").fetchone()[0]), 5)
            finally:
                chk.close()

            # Simulate crash on the 4th report during grouped_files sync into a fresh base_db
            crash_base_db = os.path.join(tmp, "base_crash.db")
            from pipeline import base_db as base_db_mod
            orig_reconcile = base_db_mod._reconcile_report_cross_forms
            call_counter = {"n": 0}

            def _failing_reconcile(t_conn, report_uid, politician_map=None):
                call_counter["n"] += 1
                if call_counter["n"] == 4:
                    raise RuntimeError("simulated crash")
                return orig_reconcile(t_conn, report_uid, politician_map=politician_map)

            with patch("pipeline.base_db._reconcile_report_cross_forms", side_effect=_failing_reconcile):
                with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                    sync_batch_db_to_base_db(batch_db, crash_base_db, commit_batch_size=2)

            chk2 = connect_base_db(crash_base_db)
            try:
                cover_orgs = [
                    r[0]
                    for r in chk2.execute("SELECT org_name_raw FROM form_01_cover ORDER BY report_uid").fetchall()
                ]
                # Batch 1 (reports 1, 2) was committed; Batch 2 (reports 3, 4) was rolled back
                self.assertEqual(cover_orgs, ["分割テスト団体1", "分割テスト団体2"])
            finally:
                chk2.close()

    def test_real_download_list_keiseikai(self) -> None:
        from pathlib import Path
        dl_csv = Path(BASE_DIR) / "Reports" / "2025_download_list.csv"
        if not dl_csv.exists():
            self.skipTest("Reports/2025_download_list.csv not present")
        meta = _parse_pdf_metadata("2025_東京都_恵政会.pdf")
        self.assertEqual(
            meta.get("source_url"),
            "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
        )

    def test_split_address_occupation_parser_and_base_db_repair(self) -> None:
        # 1. Parser-level prevention on split-address table row (e.g., 林 孝浩)
        grid = [
            [
                ("4", 0.99),
                ("林 孝浩", 0.99),
                ("60,000", 0.99),
                ("R7/11/27", 0.99),
                ("北海道紋別市", 0.99),
                ("緑町4丁目11-4", 0.99),
                ("会社役員", 0.99),
            ]
        ]
        rows, _total = parse_form_detail_grid(7, grid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["address"], "北海道紋別市緑町4丁目11-4")
        self.assertEqual(rows[0]["occupation"], "会社役員")
        self.assertIsNone(rows[0]["remarks"])

        # 2. DB-level horizontal repair (Case 1 remarks, Case 2 raw_text tail, Case 3 privacy clear + entity sync)
        conn = sqlite3.connect(":memory:")
        try:
            init_base_db_schema(conn)
            conn.execute(
                "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, created_at, updated_at) VALUES (929, 'R7', '01', 'prefecture', 'grp-929', 'テスト支部', '2026-12-14T00:00:00Z', '2026-12-14T00:00:00Z')"
            )
            conn.execute(
                "INSERT INTO pdf_files(file_id, report_uid, file_path, file_hash, total_pages, registered_at) VALUES (1, 929, 'test.pdf', 'hash929', 10, '2026-12-14T00:00:00Z')"
            )
            conn.execute(
                "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (1, 1, 6, 7, 'done', '2026-12-14T00:00:00Z')"
            )
            conn.executemany(
                """INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, created_at, updated_at)
                   VALUES (?, 'individual', ?, ?, '北海道', '01', ?, '2026-12-14T00:00:00Z', '2026-12-14T00:00:00Z')""",
                [
                    ("P000000011658", "林 孝浩", "林孝浩", "緑町4丁目11-4"),
                    ("P000000011659", "土谷 孝道", "土谷孝道", "長洲1-25-1-401"),
                    ("P000000011660", "匿名 太郎", "匿名太郎", "秘密1-2-3"),
                ],
            )
            conn.executemany(
                """INSERT INTO form_07_donations(
                       id, report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind,
                       donor_category, donor_name_raw, amount, date_str, address_raw,
                       cleaned_address, occupation_raw, cleaned_occupation, remarks, entity_id
                   ) VALUES (?, 929, 1, 1, 6, ?, ?, '2026-12-14T00:00:00Z', 'detail', '個人', ?, 60000, 'R7/11/27', ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        1, 0,
                        "4 | 林 孝浩 | 60,000 | R7/11/27 | 北海道紋別市 | 緑町4丁目11-4 | 会社役員",
                        "林 孝浩", "北海道紋別市", "北海道紋別市", "緑町4丁目11-4", "緑町4丁目11-4", "会社役員", "P000000011658",
                    ),
                    (
                        2, 1,
                        "84 | 土谷 孝道 | 5,000 | R7/1/20 | 千葉市中央区 | 長洲1-25-1-401 | 税理士",
                        "土谷 孝道", "千葉市中央区", "千葉市中央区", "長洲1-25-1-401", "長洲1-25-1-401", None, "P000000011659",
                    ),
                    (
                        3, 2,
                        "99 | 匿名 太郎 | 10,000 | R7/2/1 | 千葉県野田市 | 秘密1-2-3",
                        "匿名 太郎", "千葉県野田市", "千葉県野田市", "秘密1-2-3", "秘密1-2-3", None, "P000000011660",
                    ),
                ],
            )
            conn.commit()

            stats = repair_split_address_occupation(conn)
            self.assertEqual(stats["repaired_from_remarks"], 1)
            self.assertEqual(stats["repaired_from_raw_text"], 1)
            self.assertEqual(stats["cleared_address_leaks"], 1)
            self.assertEqual(stats["entities_updated"], 2)
            self.assertEqual(stats["entities_cleared"], 1)

            r1 = conn.execute(
                "SELECT address_raw, occupation_raw, cleaned_occupation, remarks FROM form_07_donations WHERE id = 1"
            ).fetchone()
            self.assertEqual(tuple(r1), ("北海道紋別市緑町4丁目11-4", "会社役員", "会社役員", None))

            r2 = conn.execute(
                "SELECT address_raw, occupation_raw, cleaned_occupation FROM form_07_donations WHERE id = 2"
            ).fetchone()
            self.assertEqual(tuple(r2), ("千葉市中央区長洲1-25-1-401", "税理士", "税理士"))

            r3 = conn.execute(
                "SELECT address_raw, occupation_raw, cleaned_occupation FROM form_07_donations WHERE id = 3"
            ).fetchone()
            self.assertEqual(tuple(r3), ("千葉県野田市秘密1-2-3", None, None))

            ents = dict(conn.execute("SELECT entity_id, occupation FROM entities").fetchall())
            self.assertEqual(ents["P000000011658"], "会社役員")
            self.assertEqual(ents["P000000011659"], "税理士")
            self.assertEqual(ents["P000000011660"], "")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
