# -*- coding: utf-8 -*-
"""Unit & regression tests for TOP 10 summary income/expense breakdown mismatch fixes (Drop 82)."""

import os
import sqlite3
import sys
import unittest
from typing import List, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.base_db import (
    init_base_db_schema,
    reconcile_form02_and_form07_by_category,
    repair_form02_summary_identities,
    sanitize_form02_impossible_amounts,
    validate_income_breakdown_consistency,
)
from pipeline.forms import (
    _split_multi_number_cell_candidates,
    extract_row_amount_candidates,
    join_split_amount_cells,
    parse_son13_expense_summary_structured,
    parse_son2_summary_structured,
    reconcile_son13_with_summary2,
)


def _grid(lines: List[str]) -> List[List[Tuple[str, float]]]:
    return [[(cell.strip(), 0.9) for cell in ln.split(" | ")] for ln in lines if ln.strip()]


class TestSummaryTop10Fixes(unittest.TestCase):
    """Regression coverage for TOP 10 mismatch patterns & non-regression checks."""

    def test_uid11049_kochi_dues_and_member_count_and_damaged_individual(self) -> None:
        lines = [
            "収入総額 | 111725802",
            "(前年からの繰越額) | 0",
            "(本年の収入額) | 111725802",
            "支出総額 | 112581954",
            "(1)個人の負担する党費または会費",
            "金 額 19 員数 | 9683056 28454",
            "(ア) 個 人 か ら の 害の(( ) | 2 2 5 | 2 2 6 | 7 7 6",
            "小 ((ア)+(イ)+(ウ)) | 2 5 | 2 2 6 | 7 7 6",
            "合 (ア イ) | 2 5 | 2 2 6 | 7 7 6",
        ]
        res = parse_son2_summary_structured(_grid(lines), fallback_text="\n".join(lines))
        self.assertEqual(res["dues_amount"], 9683056)
        self.assertEqual(res["dues_member_count"], 28454)
        self.assertEqual(res["donation_subtotal"], 25226776)
        self.assertEqual(res["donation_total"], 25226776)

    def test_uid6526_and_13597_multi_number_cell_no_concat(self) -> None:
        self.assertEqual(_split_multi_number_cell_candidates("936.004 606004"), [936004, 606004])
        self.assertEqual(_split_multi_number_cell_candidates("905.875 - 105-875"), [905875, 105875])
        self.assertEqual(_split_multi_number_cell_candidates("541.540 14-540"), [541540, 14540])
        self.assertEqual(_split_multi_number_cell_candidates("606372 630,872"), [606372, 630872])
        self.assertEqual(_split_multi_number_cell_candidates("5 1 2 8 11210055"), [5128, 11210055])

        lines = [
            "収 | 入 総 額 | 936.004 696 NO4",
            "(前年からの繰越額) | 0",
            "(本年の収入額) | 936.004 606004",
            "支 | 出 総 額 | 867.378 627,3000",
            "翌年への繰越額 | 68,626",
        ]
        res = parse_son2_summary_structured(_grid(lines), fallback_text="\n".join(lines))
        self.assertIsNotNone(res["income_current_year"])
        self.assertLess(res["income_current_year"], 10_000_000)

    def test_uid7427_and_7431_tokyo_dual_column_split(self) -> None:
        lines = [
            "収 (1)~(2)の計 | 1,893,291 | 支 出 額 1~2の計 | 1,447,179",
            "(1) 前年からの繰越額 | 6 2 5 | 291",
            "1 | 経常経費の合計 (1)~(4)の計 | 1 | 447 | 179",
            "(2) 本年の収入額 1~6の計 | / | 268 | 000 | (1) 費 | 360 | 000",
            "1 | 個人の負担する党費又は会費 | 198 | 18 | 000 | (2) 水 費 | 158 | 207",
            "(3) 備品・消耗品費 | 280 | 972",
            "2 | 寄附 (1)~(2)の計 | 1 | 050 | 000",
            "(4) 事務所費 | 648 | 000",
        ]
        res = parse_son2_summary_structured(_grid(lines))
        self.assertEqual(res["income_current_year"], 268000)
        self.assertEqual(res["total_expense"], 1447179)

    def test_uid8559_and_8636_kanagawa_code_columns_and_f13_recovery(self) -> None:
        f2_lines = [
            "ア | 収 (ア)+(イ) | 01 | 1 | 4 4 5 | 7 9 0",
            "(ア) 前年からの繰越額 | T | 02 | 2 3 5 | 9 6 9",
            "(イ) 収 入 額 | 「 | 03 | 1 | 2 0 9 | 8 0 0",
            "イ | 支 出 総 額 | 04 | 1 | 3 8 3 | 2 3 0",
            "ウ | 翌年への繰越額 (アーイ) | 05 | 6 2 | 5 6 0",
            "(1 | 個人の負担する党費又は会費",
            "金額 | 06 | 0",
            "員 数 (党費又は会費を納入した人の数) | 07 | 0",
            "(ア)個人からの寄附 | 「 | 08 | 1 | 1 0 0 | 0 0 0",
            "(うち特定寄附) | 09 | 0",
            "(イ) 法人その他の団体からの寄附 | 100 | 10 | 0",
            "(ウ)政治団体からの寄附 | L | 11 | 0",
            "小 (ア)+(イ)+(ウ) | 「 | 12 | 1 | 1 0 0 | 0 0 0",
            "(寄附のうち寄附のあっせんによるもの) | 13 | 0",
            "イ | 政党匿名寄附 | L | 14 | 0",
            "合 | 計 (ア + イ) | 15 | 1 | 1 0 0 | ○ ○ ○",
        ]
        s2 = parse_son2_summary_structured(_grid(f2_lines))
        self.assertEqual(s2["total_income"], 1445790)
        self.assertEqual(s2["carry_over_prev"], 235969)
        self.assertEqual(s2["income_current_year"], 1209800)
        self.assertEqual(s2["total_expense"], 1383230)
        self.assertEqual(s2["donation_individual"], 1100000)

        f13_lines = [
            "ア | 1 | 人件費 | 01 | 3 9 2 | 8 0 4",
            "経 | 2 | 光 熱 費 | 02 | 9 | 5 3 3",
            "常 | 3 | 備 品 費 | 03 | 2 5 0 | 5 8 0",
            "経 | 4 | 事務所費 | 04 | 3 0 3 | 0 3 0",
            "費 | 小 計 (1+2+3+4) | 05 | 9 5 5 | 9 4 7 | 0",
            "5 | 組 動 費 | 06 | 0",
            "イ | 6 | 選 栄 營 | 07 | 0",
            "7 | 機関紙誌の事業費の計 | 08 | 2 7 | 2 8 3",
            "小 計 (5+6+7+8+9+10) | 16 | 4 2 7 | 2 8 3 | ( 0 0 | 0 0 0",
            "合 | 計 ( ア + イ) | 17 | 1 | 3 8 3 | 2 3 0 | 本部又は支部に対して供与した交付金に係る支出",
        ]
        s13 = parse_son13_expense_summary_structured(_grid(f13_lines))
        reconcile_son13_with_summary2(s13, s2["total_expense"], s13.get("_cands"))
        self.assertEqual(s13["ordinary_expense_total"], 955947)
        self.assertEqual(s13["political_expense_total"], 427283)
        self.assertEqual(s13["expense_grand_total"], 1383230)

        # Impossible concatenated political_expense_total recovery (UID 8559 pattern)
        out8559 = {
            "ordinary_expense_total": 96324,
            "political_expense_total": 818760225300,
            "expense_grand_total": 915084,
            "exp_personnel": 0,
            "exp_utility": 0,
            "exp_supplies": 22244,
            "exp_office": 74080,
        }
        reconcile_son13_with_summary2(out8559, 915084, {})
        self.assertEqual(out8559["ordinary_expense_total"], 96324)
        self.assertEqual(out8559["political_expense_total"], 818760)
        self.assertEqual(out8559["expense_grand_total"], 915084)

    def test_uid1290_chiba_code_columns_and_split_border(self) -> None:
        self.assertEqual(join_split_amount_cells(["1", "2050 166"]), 2050166)
        lines = [
            "(1)収 | 入 総 額 (1+2) ・ | \" | 0 | 1 | 0 | 十億百万千円 2417 045",
            "1(前年からの繰越額)・・ | \" | \" | 0 | 2 | 0",
            "2(本年の収入額=A+B+C+D+E+ | E+ | \" | 0 | 3 | 0 | 1 601 200",
            "(2)支 | 出 総 額 | 合計客 | 0 | 4 | 0 | 2 211 6666",
            "(3)翌 | 年への繰越額 | \" | \" | 0 | 5 | 0 | 205 379",
            "金額A・・・ | \" | 0 | 6 | 0 | 0",
            "員 数......... | \" | \" | 0 | 7 | 0 | 0",
            "(ア)個人からの寄附 | 0 | 8 | 0 | 200 | 0 0 0",
            "(イ)法人その他の団体からの寄附 | 1 | 0 | 0 | 0",
            "(ウ)政治団体からの寄附 | 1 | 1 | 0 | 0",
        ]
        s2 = parse_son2_summary_structured(_grid(lines))
        self.assertEqual(s2["total_income"], 2417045)
        self.assertEqual(s2["total_expense"], 2211666)
        self.assertEqual(s2["carry_over_next"], 205379)
        self.assertEqual(s2["income_current_year"], 1601200)

    def test_uid10892_member_count_not_dues_and_combined_subtotal_f13(self) -> None:
        f2_lines = [
            "収 | 総額 | 34,931,861",
            "(前年からの繰越額) | 16,549,804",
            "(本年の収入額) | 18,382,057",
            "支 | 出 総 額 | 14,910,348",
            "翌年への繰越額 | 20,021,513",
            "金額 | 3,235,015",
            "員数(党費又は会費を納入した人の | 数) | 3,945",
        ]
        s2 = parse_son2_summary_structured(_grid(f2_lines), fallback_text="\n".join(f2_lines))
        self.assertEqual(s2["dues_amount"], 3235015)
        self.assertEqual(s2["dues_member_count"], 3945)

        f13_lines = [
            "1 経 費 (1) 人件費 | 2 8 3 4 3",
            "(2) 水 費 | 2 1 4 6",
            "(3) 備品消耗品費 | 0",
            "(4) 事務所費 小 計 | 5 8 0 4 3 7 0 0 3",
            "2 政治活動費 (1) 組織活動費 | 3 3 6 4 7 4 6",
            "(2)選挙関係費 | 1 9 0 0",
            "(4)調査研究費 | 9 2 2 5 7",
            "(5)寄附交付金 | 4 9 2 6 3 7 3",
            "(6)その他の経費 小 計 | 5 1 2 8 11210055",
            "合 計 | 1 4 9 1 0 3 4 8",
        ]
        s13 = parse_son13_expense_summary_structured(_grid(f13_lines))
        # Even if ordinary_expense_total had 580437003 (> grand total), reconciliation recovers exact subtotal!
        reconcile_son13_with_summary2(s13, 14910348, s13.get("_cands"))
        self.assertEqual(s13["political_expense_total"], 11210055)
        self.assertEqual(s13["ordinary_expense_total"], 3700293)
        self.assertEqual(s13["expense_grand_total"], 14910348)

    def test_normal_3digit_box_16_427_283_not_stripped(self) -> None:
        # Normal page without 4+ Kanagawa 01..09 codes must keep '16 | 4 2 7 | 2 8 3' as 16,427,283
        lines = [
            "1 経常経費 小計 | 1 | 200 | 000",
            "2 政治活動費 小計 | 16 | 4 2 7 | 2 8 3",
            "合計 | 17 | 6 2 7 | 2 8 3",
        ]
        s13 = parse_son13_expense_summary_structured(_grid(lines))
        self.assertEqual(s13["political_expense_total"], 16427283)
        self.assertEqual(s13["expense_grand_total"], 17627283)

    def test_base_db_outlier_backfill_and_sanitizer_guards(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, total_expense, dues_amount
            ) VALUES (1, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 1000000, 500000, 998000000000)
            """
        )
        # Insert corrupted 163B row into form_05_grant_income
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, amount
            ) VALUES (1, 1, 1, 5, 0, '2026-01-01T00:00:00Z', 'detail', 163100000198)
            """
        )
        validate_income_breakdown_consistency(conn, 1)
        sanitize_form02_impossible_amounts(conn, 1)
        row = conn.execute("SELECT grant_income_total, dues_amount FROM form_02_summary WHERE report_uid = 1").fetchone()
        self.assertIsNone(row["grant_income_total"])
        self.assertIsNone(row["dues_amount"])

    def test_pass2_dot_trailing_100b_hallucinations_and_form13_sanitizer(self) -> None:
        # Pattern G (UID 9771): dot-grouped trailing digits never concatenate
        self.assertEqual(join_split_amount_cells(["5.130.456 15 156"]), 5130456)
        # Pattern H (UID 8704): trailing '1,00'/'0,00'/'10,00' breaks and leading/trailing '100' trims pair cleanly with 285,908
        self.assertEqual(join_split_amount_cells(["120", "428", "1,00"]), 120428)
        self.assertIn(165480, extract_row_amount_candidates(["100", "165", "480", "100"]))
        # Pattern I (UID 9659 & 2170 & 2299): 5-box border '1' & leading '100'/'197' empty-box hallucinations
        self.assertEqual(join_split_amount_cells(["1", "1 0", "4 0 2", "9 8 7", "543"]), 10402987543)
        self.assertEqual(join_split_amount_cells(["100", "100", "4 2 4", "7 9 2"]), 424792)
        self.assertEqual(join_split_amount_cells(["197", "100", "1/2/8", "665"]), 128665)

        # Pattern J: core5 >= 100B and form_13 >= 100B / >= 1B (when tot_exp < 1B) cleared safely
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, total_expense
            ) VALUES (2, 2, 2, 2, 0, '2026-01-01T00:00:00Z', 120019621000, 285908)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (2, 2, 2, 13, 0, '2026-01-01T00:00:00Z', 100165480100, 1120428100, 197100128665)
            """
        )
        sanitize_form02_impossible_amounts(conn, 2)
        r2 = conn.execute("SELECT income_current_year, total_expense FROM form_02_summary WHERE report_uid = 2").fetchone()
        r13 = conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = 2"
        ).fetchone()
        self.assertIsNone(r2["income_current_year"])
        self.assertEqual(r2["total_expense"], 285908)
        self.assertIsNone(r13["ordinary_expense_total"])
        self.assertIsNone(r13["political_expense_total"])
        self.assertIsNone(r13["expense_grand_total"])

    def test_cycle2_osaka4_jammed_parseq_formulas_and_noise_fixes(self) -> None:
        from pipeline.forms import parse_form_detail_grid
        # 1. Osaka 4-cell item codes (UID 2277)
        f13_2277 = [
            "1 経 費 (1)人件費 | 0 | 1 | 0 | 8 | 十億 | 防 | 千 200 | 円 0 0 0",
            "#(2)光熱水費 | 0 | 2 | 0 | 3 | 0",
            "(3) 備 品 費 | 0 | 3 | 0 | 0 | 0",
            "(4) 所 費 | 0 | 4 | 0 | 0 | 5 7 6 | 1 1 0",
            "小 計 | 8 | 0 | 0 | 0 | 7 7 6 | 1 1 0",
            "2 政 治 費 (1) 動 費 | 0 | 5 | 0 | 0 | 4 9 4 | 6 7 9",
            "(4) 究 費 | 0 | 8 | 0 | 0 | 8 0 | 0 0 0",
            "小 計 | 8 | 0 | 1 | 0 | 5 7 4 | 6 7 9",
            "合 計 | 9 | 0 | 0 | 0 | 1 | 3 5 0 | 7 8 9",
        ]
        s13 = parse_son13_expense_summary_structured(_grid(f13_2277))
        self.assertEqual(s13["ordinary_expense_total"], 776110)
        self.assertEqual(s13["political_expense_total"], 574679)
        self.assertEqual(s13["expense_grand_total"], 1350789)

        # 2. Double-strikethrough, jammed numbers, decimal .00 / ,00, slash & hyphen (UID 6706, 7536, 145, 7181)
        self.assertEqual(join_split_amount_cells(["713000- 718,00"]), 713000)
        self.assertEqual(join_split_amount_cells(["887938/88"]), 887938)
        self.assertEqual(_split_multi_number_cell_candidates("497.20406,700"), [497200, 406700])
        self.assertEqual(_split_multi_number_cell_candidates("471,655448,855"), [471655, 448855])
        self.assertEqual(_split_multi_number_cell_candidates("564855542,055"), [564855, 542055])
        self.assertEqual(join_split_amount_cells(["86982 64 188"]), 86982)
        self.assertEqual(join_split_amount_cells(["93,200.00"]), 93200)
        self.assertEqual(join_split_amount_cells(["11, 478,326,00"]), 11478326)
        self.assertEqual(join_split_amount_cells(["11,840, 0801"]), 11840080)

        # 3. PARSEQ repeated 3-digit comma group deduplication (UID 1647, 7616)
        self.assertIn(12688709, extract_row_amount_candidates(["12,688,688,709"]))
        self.assertIn(9325925, extract_row_amount_candidates(["9,325,925,925"]))

        # 4. Trailing/leading empty-box hallucinations, Fukuoka formulas, Yamanashi '$1.44', Tottori right-margin
        self.assertEqual(join_split_amount_cells(["3 6", "1 5 5", "4 5 3", "198"]), 36155453)
        self.assertIsNone(join_split_amount_cells(["10", "100", "100", "100"], allow_zero=True))
        self.assertEqual(join_split_amount_cells(["10", "100", "166", "642"]), 166642)
        self.assertEqual(join_split_amount_cells(["14", "659", "806", "1+2-3"]), 14659806)
        self.assertEqual(join_split_amount_cells(["1,000", "5", "407", "476"]), 5407476)
        self.assertEqual(join_split_amount_cells(["$1,44", "2 7", "3 5 0", "3 4 8"]), 27350348)
        self.assertEqual(join_split_amount_cells(["1,00 17808807"]), 17808807)
        self.assertEqual(join_split_amount_cells(["12665315", "4.261,000円"]), 12665315)
        self.assertEqual(join_split_amount_cells(["161,00 419,046"]), 419046)

        # 5. form_03 '合 計 | 1 4 | 5 5 9 | 3/6/9 | 619 1' does not misparse 3/6/9 as date
        r3, _tot3 = parse_form_detail_grid(3, _grid(["合 計 | 1 4 | 5 5 9 | 3/6/9 | 619 1"]))
        # Should not treat 3/6/9 as date_str; and 14,559,369,619 is extracted cleanly
        self.assertEqual(join_split_amount_cells(["1 4", "5 5 9", "3/6/9", "619 1"]), 14559369619)
        if r3:
            self.assertIsNone(r3[0].get("date_str"))

    def test_cycle2_base_db_form03_05_repair_and_f2_prefix(self) -> None:
        from pipeline.base_db import (
            _compute_income_form_total,
            repair_form02_summary_identities,
            repair_income_detail_forms_from_raw,
        )
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        # UID 9532 pattern: form_03 '合計' leaked as detail + form_05 NULL detail amount
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, total_expense, dues_amount, donation_individual, donation_total
            ) VALUES (9532, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 18234092125, 18473276903, 468519919, 1565852374, 1565852374)
            """
        )
        conn.execute(
            """
            INSERT INTO form_03_business_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, business_type, amount
            ) VALUES
                (9532, 1, 1, 3, 2, '2 | 籍書籍 | 9 | 4 4 1 | 6 4 9', '2026-01-01T00:00:00Z', 'detail', '籍書籍', 9441649),
                (9532, 1, 1, 3, 4, '合 計 | 1 4 | 5 5 9 | 3/6/9 | 619 1', '2026-01-01T00:00:00Z', 'detail', '合 計', 14559)
            """
        )
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, grantor_name_raw, amount
            ) VALUES (9532, 1, 1, 10, 0, '38 | 日本共産党岩手県委員会 | 1 | 8 7 1 | 5 7 2 | R7/2/28 | 盛岡市', '2026-01-01T00:00:00Z', 'detail', '岩手県委', NULL)
            """
        )
        repair_income_detail_forms_from_raw(conn, 9532)
        biz_tot, _ = _compute_income_form_total(conn, "form_03_business_income", 9532)
        grant_tot, _ = _compute_income_form_total(conn, "form_05_grant_income", 9532)
        self.assertEqual(biz_tot, 14559369619)
        self.assertEqual(grant_tot, 1871572)

        # UID 11528 pattern: F2 total_expense has '13' prefix while F13 ord+pol=174486025 is consistent
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at, total_expense
            ) VALUES (11528, 2, 2, 2, 0, '2026-01-01T00:00:00Z', 13174486025)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (11528, 2, 2, 13, 0, '2026-01-01T00:00:00Z', 96125764, 78360261, 174486025)
            """
        )
        repair_form02_summary_identities(conn, 11528)
        row_11528 = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid = 11528").fetchone()
        self.assertEqual(row_11528["total_expense"], 174486025)

    def test_cycle2_pass2_parseq_4group_trailing_0000_kumamoto_and_f13_sanitization(self) -> None:
        from pipeline.base_db import (
            _compute_income_form_total,
            repair_income_detail_forms_from_raw,
            sanitize_form02_impossible_amounts,
            validate_income_breakdown_consistency,
        )
        # 1. PARSEQ 4-group triplet-stutter & trailing 0000 / 4-digit box + 合言 alias
        self.assertEqual(join_split_amount_cells(["11.11", "12,688,688,709"]), 12688709)
        self.assertEqual(join_split_amount_cells(["6,272,272,221)"]), 6272221)
        self.assertEqual(join_split_amount_cells(["9,325,925, 925"]), 9325925)
        self.assertEqual(join_split_amount_cells(["3", "122", "435", "0000"]), 3122435)
        cands_1590 = extract_row_amount_candidates(["4", "6 2 6", "269", "1 191"], allow_zero=True)
        self.assertIn(4626269, cands_1590)

        def _grid(lines: list[str]) -> list[list[tuple[str, float]]]:
            return [[(cell.strip(), 0.9) for cell in ln.split("|")] for ln in lines if ln.strip()]

        s13 = parse_son13_expense_summary_structured(_grid([
            "1 経 常 経 費 (1) 費 | 120 | 000",
            "小計 | 4 | 296 | 016",
            "2政治活動費 | 330 | 253",
            "合言 | 4 | 626 | 269",
        ]))
        self.assertEqual(s13["expense_grand_total"], 4626269)

        # 2. breakdown -> income_current_year snap when core5 does not hold
        s2_1647 = parse_son2_summary_structured(_grid([
            "収入総額 | 18,930",
            "(前年からの繰越額) | 6,272,272,221)",
            "(本年の収入額) | 11.11 | 12,688,688,709",
            "支出総額 | 11,9643",
            "翌年への繰越額 | 6,996387",
            "(1)個人の負担する党費又は会費 | 金額 | 704,0000",
            "(ウ)政治団体からの寄附 | 1,256,000",
            "小計 | 1,256,0000",
            "合計 | 1,256,0000",
        ]))
        self.assertEqual(s2_1647["income_current_year"], 12688709)

        # 3. Kumamoto form_05 split-date recovery + stale f2.grant_income_total replacement + f13 grand total sanitization
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, total_expense, grant_income_total
            ) VALUES (8184, 1, 1, 2, 0, '2026-01-01T00:00:00Z', NULL, NULL, 4000014742)
            """
        )
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, grantor_name_raw, amount
            ) VALUES
                (8184, 1, 1, 5, 0, '(5)本部又は支部から供与された交付 | 金1 | 係 | 収 | 入', '2026-01-01T00:00:00Z', 'detail', '(5)本部又は支部から供与された交付', 1),
                (8184, 1, 1, 5, 1, '自由民主党熊本県第一選挙区支部 | 3 | 0 | 0 | 0 | 0 | 0 | 7 | 1 | 24 | 熊本市中央区九品寺2-8-17-1F', '2026-01-01T00:00:00Z', 'detail', '自由民主党熊本県第一選挙区支部', 3000007124),
                (8184, 1, 1, 5, 2, '自由民主党熊本県支部連合会 | 1 | 0 | 0 | 0 | 0 | 0 | 7 | 6 | 17 | 熊本市中央区水前寺6-41-24', '2026-01-01T00:00:00Z', 'detail', '自由民主党熊本県支部連合会', 1000007617),
                (8184, 1, 1, 5, 3, '自由民主党熊本県支部連合会 | 1 | 0 | 0 | 0 | 0 | 0 | 7 | 12 | 11 | 熊本市中央区水前寺6-41-24', '2026-01-01T00:00:00Z', 'detail', '自由民主党熊本県支部連合会', NULL)
            """
        )
        repair_income_detail_forms_from_raw(conn, 8184)
        grant_tot, _ = _compute_income_form_total(conn, "form_05_grant_income", 8184)
        self.assertEqual(grant_tot, 500000)
        validate_income_breakdown_consistency(conn, 8184)
        f2_8184 = conn.execute("SELECT grant_income_total FROM form_02_summary WHERE report_uid = 8184").fetchone()
        self.assertEqual(f2_8184["grant_income_total"], 500000)

        # f13.expense_grand_total >= 1B cleared when f2.total_expense < 1B (UID 7616 pattern)
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at, total_expense
            ) VALUES (7616, 2, 2, 2, 0, '2026-01-01T00:00:00Z', 19325925)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (7616, 2, 2, 13, 0, '2026-01-01T00:00:00Z', 197, 662933, 9325925925)
            """
        )
        sanitize_form02_impossible_amounts(conn, 7616)
        f13_7616 = conn.execute("SELECT expense_grand_total FROM form_13_expense_summary WHERE report_uid = 7616").fetchone()
        self.assertIsNone(f13_7616["expense_grand_total"])

    def test_cycle3_step_ab_hq_split_dues_stutter_and_form05_dates(self) -> None:
        from pipeline.base_db import (
            _compute_income_form_total,
            _extract_split_amount_date_from_raw,
            repair_income_detail_forms_from_raw,
            validate_income_breakdown_consistency,
        )

        # 1. Step A: Party HQ 10-11 digit split boxes & OCR label aliases (UID 9691)
        self.assertEqual(join_split_amount_cells(["4", "2", "3 8", "百万 0", "千 円 4 5 0 6 8 5"]), 42380450685)
        self.assertEqual(join_split_amount_cells(["2", "8 5 6", "3", "5 5", "0", "2 5"]), 2856355025)
        self.assertEqual(join_split_amount_cells(["十億", "百万 1 9 5", "5", "千 2 5", "0", "円 0 0"]), 195525000)

        # 2. Step B: Member count truncation, 3-group PARSEQ stutter, empty-box noise, garbled line rejection
        self.assertEqual(join_split_amount_cells(["388,000 円 127 人"]), 388000)
        self.assertEqual(join_split_amount_cells(["196,0000 円 270 人"]), 196000)
        self.assertEqual(join_split_amount_cells(["10.00 1/", "94, 5000 226"]), 94500)
        self.assertEqual(join_split_amount_cells(["376, 376, 00"]), 376000)
        self.assertEqual(join_split_amount_cells(["1,00", "1,00", "753"]), 753)
        self.assertEqual(join_split_amount_cells(["1,00", "7,11", "91", "9"]), 711919)
        self.assertIsNone(join_split_amount_cells(["100", "100", "100", "10.00"]))
        self.assertEqual(join_split_amount_cells(["111", "170", "0", "00"]), 170000)
        self.assertEqual(join_split_amount_cells(["11.5", "1 0 2", "0 0 0"]), 102000)
        self.assertEqual(join_split_amount_cells(["10", "10", "9 2 6", "6 5 4"]), 926654)
        self.assertIsNone(join_split_amount_cells(["11.02--- ---1 6119)))..10)"]))

        # 3. Step B: Extended form_05 split amount+date extraction
        for raw_t, cur_a, exp_amt, exp_d in [
            ("支部 | 2 0 0 | 0 0 0 | 7 | 12 | 17 | 東京都葛飾区", 200000712, 200000, "R7/12/17"),
            ("支部 | 1.6 | 百万 | T 3 0 0 | 四 0 0 0 | 7 2 6 | 金沢市 鞍月", 300000726, 300000, "R7/2/6"),
            ("支部 | 500 | 0000 | 會社 ク | 3 | 19 | 岡山市北区", 500000319, 500000, "R7/3/19"),
            ("支部 | 400 | 0 0 0 | R716 | 横浜市泉区", 400000716, 400000, "R7/1/6"),
            ("支部 | 500 | F 000 | 76.2 | 金沢市戦月", 500000762, 500000, "R7/6/2"),
        ]:
            rec = _extract_split_amount_date_from_raw(raw_t, cur_a, None)
            self.assertIsNotNone(rec, msg=raw_t)
            self.assertEqual(rec[0], exp_amt)
            self.assertEqual(rec[1], exp_d)

        # 4. Step B: Non-NULL ratio-inflated form_06 / form_05 detail re-parse + breakdown replacement
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, other_income_total
            ) VALUES (10788, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 1850470, 769537172)
            """
        )
        conn.execute(
            """
            INSERT INTO form_06_other_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, summary_text, amount
            ) VALUES
                (10788, 1, 1, 6, 0, '1件10万円未満 | 100 | 100 | 100', '2026-01-01T00:00:00Z', 'other_aggregate', '1件10万円未満', 100100100),
                (10788, 1, 1, 6, 1, '合 計 | 768, 768, 586', '2026-01-01T00:00:00Z', 'total', '合計', 768768586)
            """
        )
        repair_income_detail_forms_from_raw(conn, 10788)
        other_tot, _ = _compute_income_form_total(conn, "form_06_other_income", 10788)
        self.assertEqual(other_tot, 768586)
        validate_income_breakdown_consistency(conn, 10788)
        f2_10788 = conn.execute("SELECT other_income_total FROM form_02_summary WHERE report_uid = 10788").fetchone()
        self.assertEqual(f2_10788["other_income_total"], 768586)

    def test_drop87_dues_lookback_ind_fu_dual_eq_and_guards(self) -> None:
        from pipeline.base_db import (
            _compute_income_form_total,
            recover_form07_split_amount_date,
            repair_form02_summary_identities,
            repair_income_detail_forms_from_raw,
            sanitize_form02_impossible_amounts,
        )
        from pipeline.org_matching import load_seijishikin_overrides_map

        # 1. dues_amount lookback without '(1)個人の負担する党費' header & individual donation '附' before '特定寄附'
        lines_9459 = [
            "収入総額 | 14869733262",
            "(前年からの繰越額) | 2280387637",
            "(本年の収入額) | 12580345625",
            "支 出 総 額 | 11105321485",
            "翌年への繰越額 | 3764411777",
            "金 額 | 2488180000",
            "員数(党費又は会費を納入した人の数) | 461861 人",
            "ア寄附(イを除く。)の区分 | 金額 | 備考",
            "附 | 22582000",
            "(うち特定寄附) | 0",
            "合計(ア+イ) | 22582000",
        ]
        s2_9459 = parse_son2_summary_structured(_grid(lines_9459), fallback_text="\n".join(lines_9459))
        self.assertEqual(s2_9459["dues_amount"], 2488180000)
        self.assertEqual(s2_9459["dues_member_count"], 461861)
        self.assertEqual(s2_9459["donation_individual"], 22582000)

        # 2. Dual-equation recovery of income_current_year when ti - te == cn exactly
        lines_9404 = [
            "収入総額 | 1816332388",
            "(前年からの繰越額) | 400649015",
            "(本年の収入額) | 31713",
            "支出総額 | 1306784828",
            "翌年への繰越額 | 509547560",
        ]
        s2_9404 = parse_son2_summary_structured(_grid(lines_9404), fallback_text="\n".join(lines_9404))
        self.assertEqual(s2_9404["income_current_year"], 1415683373)

        # 3. reconcile_son13_with_summary2 must NOT synthesize >=500M expense from corrupted s2 total_expense
        out_7965 = {
            "ordinary_expense_total": 18386,
            "political_expense_total": None,
            "expense_grand_total": None,
            "exp_office": 18386,
        }
        reconcile_son13_with_summary2(out_7965, 81110000001, {})
        self.assertIsNone(out_7965["political_expense_total"])
        self.assertIsNone(out_7965["expense_grand_total"])

        # 4. Western YYYY/MM/DD leading '20' split, blank-box >=100M noise removal, Pattern D, and pref sanitizer
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO base_reports(report_uid, fiscal_year, report_group_key, created_at, updated_at) "
            "VALUES (6593, 'R7', 'R7|23|支部6593|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                carry_over_prev, income_current_year, total_income, total_expense, carry_over_next,
                donation_anonymous
            ) VALUES (6593, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 61767174, 21014912, 0, 11915660371, 67121715, 921192191)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (6593, 1, 2, 8, 0, '2026-01-01T00:00:00Z', 11202543, 4457828, 11915660371)
            """
        )
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, grantor_name_raw, amount
            ) VALUES
                (6593, 1, 3, 3, 0, '本部 | 7,600,000 2024/01/05 | 東京都', '2026-01-01T00:00:00Z', 'detail', '本部', 7600020),
                (6593, 1, 3, 3, 1, '198 198 | 一一 一 11 一 | 10.00 | 198 199 1984', '2026-01-01T00:00:00Z', 'detail', '一一 一 11 一', 1981991984)
            """
        )
        conn.execute(
            """
            INSERT INTO form_07_donations(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, donor_category, donor_name_raw, amount, date_str
            ) VALUES (6593, 1, 4, 4, 0, '向山 宗子 | 181700 2024/03/15 フォーレ若葉', '2026-01-01T00:00:00Z', 'detail', '個人', '向山', 18170020, '24/03/15')
            """
        )
        repair_income_detail_forms_from_raw(conn, 6593)
        f5_tot, _ = _compute_income_form_total(conn, "form_05_grant_income", 6593)
        self.assertEqual(f5_tot, 7600000)
        recover_form07_split_amount_date(conn, 6593)
        f7_6593 = conn.execute("SELECT amount, date_str FROM form_07_donations WHERE report_uid = 6593").fetchone()
        self.assertEqual(f7_6593["amount"], 181700)
        self.assertEqual(f7_6593["date_str"], "R6/03/15")
        repair_form02_summary_identities(conn, 6593)
        sanitize_form02_impossible_amounts(conn, 6593)
        f2_6593 = conn.execute("SELECT total_income, total_expense, donation_anonymous FROM form_02_summary WHERE report_uid = 6593").fetchone()
        self.assertEqual(f2_6593["total_income"], 82782086)
        self.assertEqual(f2_6593["total_expense"], 15660371)
        self.assertIsNone(f2_6593["donation_anonymous"])

        # 5. Extended override map loading with report_uid & breakdown columns
        import tempfile, json as _json
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "R7_verified.json")
            with open(p, "w", encoding="utf-8") as fh:
                _json.dump({
                    "test.pdf": {
                        "report_uid": 9999,
                        "carried_over_prev": 100,
                        "income_current_year": 200,
                        "income_total": 300,
                        "expenditure_total": 150,
                        "carried_over_next": 150,
                        "dues_amount": 50,
                        "ordinary_expense_total": 100,
                        "political_expense_total": 50,
                    }
                }, fh)
            ovm = load_seijishikin_overrides_map(td)
            self.assertIn(("R7", "uid:9999"), ovm)
            self.assertEqual(ovm[("R7", "uid:9999")]["dues_amount"], 50)
            self.assertEqual(ovm[("R7", "test.pdf")]["political_expense_total"], 50)

    def test_drop87_step1b_uid10511_and_detail_outliers(self) -> None:
        from pipeline.base_db import repair_and_sanitize_detail_outliers, repair_form02_summary_identities

        # 1. Ungrouped 4..5-digit comma prefixes ('42599,136', '4954,379') + Pattern D for >=100M total_expense > tot_inc
        lines_10511 = [
            "収入総額 | 42599,136 42, 196",
            "(前年からの繰越額) | 5,686,975",
            "(本年の収入額) | 36912161 36,81480:61",
            "支出総額 | 37,6444,757",
            "翌年への繰越額 | 4954,379 4,85470",
        ]
        s2_10511 = parse_son2_summary_structured(_grid(lines_10511), fallback_text="\n".join(lines_10511))
        self.assertEqual(s2_10511["total_income"], 42599136)
        self.assertEqual(s2_10511["carry_over_next"], 4954379)

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO base_reports(report_uid, fiscal_year, report_group_key, created_at, updated_at) "
            "VALUES (10511, 'R7', 'R7|20|支部10511|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
            "       (9691, 'R7', 'R7|00|党本部9691|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                carry_over_prev, income_current_year, total_income, total_expense, carry_over_next
            ) VALUES
                (10511, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 5686975, 36912161, 42599136, 376444757, 4954379),
                (9691, 2, 2, 2, 0, '2026-01-01T00:00:00Z', 1000000000, 22800000000, 23800000000, 20000000000, 3800000000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (10511, 1, 1, 10, 0, '2026-01-01T00:00:00Z', 24823051, 1282706, 37644757)
            """
        )
        repair_form02_summary_identities(conn, 10511)
        f2_10511 = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid = 10511").fetchone()
        self.assertEqual(f2_10511["total_expense"], 37644757)

        # 2. Detail outliers: cell-split date, PARSEQ 3-digit stutter, doubled token, unrecoverable box-noise, and HQ preserve
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, grantor_name_raw, amount
            ) VALUES
                (10511, 1, 3, 3, 0, '本部 | +$ 1,288,413,413 | 2025.1.31 | 東京都', '2026-01-01T00:00:00Z', 'detail', '本部', 1288413413),
                (10511, 1, 3, 3, 1, '本部 | 100 | 10 | 200,000,000,000', '2026-01-01T00:00:00Z', 'detail', 'CON CON', 200000000000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_15_political_expenses(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, payee_name_raw, amount
            ) VALUES
                (10511, 1, 4, 4, 0, '組織対策費 | 8 1 6 | 4 4 0. | 7. 7. 3 | (株)プリントパック', '2026-01-01T00:00:00Z', 'detail', 'プリントパック', 816440773),
                (10511, 1, 4, 4, 1, 'その他の支出 合 計 | 260745 260745', '2026-01-01T00:00:00Z', 'other_aggregate', 'その他の支出', 260745260745),
                (9691, 2, 5, 5, 0, '組織活動費 | 10,000,000,000 | 自民党連', '2026-01-01T00:00:00Z', 'detail', '自民党連', 10000000000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_16_grants_detail(
                report_uid, file_id, job_id, page_no, row_index, raw_text, extracted_at, row_kind, recipient_name_raw, amount
            ) VALUES
                (10511, 1, 6, 6, 0, '寄附交付金 | 8 3 5 | 7 1 2 | 7 | 10 | 31 | 地区委員会', '2026-01-01T00:00:00Z', 'detail', '地区委員会', 835712710)
            """
        )
        repair_and_sanitize_detail_outliers(conn, 10511)
        repair_and_sanitize_detail_outliers(conn, 9691)
        f5_rows = conn.execute("SELECT row_index, amount FROM form_05_grant_income WHERE report_uid = 10511 ORDER BY row_index").fetchall()
        self.assertEqual(f5_rows[0]["amount"], 1288413)
        self.assertIsNone(f5_rows[1]["amount"])
        f15_rows = conn.execute("SELECT row_index, amount FROM form_15_political_expenses WHERE report_uid = 10511 ORDER BY row_index").fetchall()
        self.assertEqual(f15_rows[0]["amount"], 816440)
        self.assertEqual(f15_rows[1]["amount"], 260745)
        f16_row = conn.execute("SELECT amount FROM form_16_grants_detail WHERE report_uid = 10511").fetchone()
        self.assertEqual(f16_row["amount"], 835712)
        hq_row = conn.execute("SELECT amount FROM form_15_political_expenses WHERE report_uid = 9691").fetchone()
        self.assertEqual(hq_row["amount"], 10000000000)

    def test_drop89_osaka_empty_box_son13_subtotals_and_dues_recovery(self) -> None:
        # 1. Osaka empty-box noise ('196', '100', '111') while preserving '100 | 0 0 0' / '100 | 000'
        self.assertEqual(join_split_amount_cells(["196", "1 4 2", "2 1 1"]), 142211)
        self.assertIn(406605, extract_row_amount_candidates(["100", "4 0 6", "6 0 5"]))
        self.assertEqual(join_split_amount_cells(["100", "100", "16", "5 5 8", "20"]), 16558)
        self.assertEqual(join_split_amount_cells(["100", "0 0 0"]), 100000)
        self.assertEqual(join_split_amount_cells(["100", "000"]), 100000)
        self.assertEqual(join_split_amount_cells(["2 8 8", "5 0 0", "111"]), 288500)

        # 2. form_13 subtotal OCR variants ('ノ | 計', 'ノ 言', '小 1', '小 (1)~(4)', standalone '小', '小小計')
        s13_10309 = parse_son13_expense_summary_structured(
            _grid([
                "1 | 経常経費",
                "(1) | 人件費 | 24,855,235",
                "(2) | 光熱水費 | 785,019",
                "(3) | 備品・消耗品費 | 949,419",
                "(4) | 事務所費 | 5,364,911",
                "ノ | 計 | 31,954,584",
                "2 | 政治活動費",
                "(1) 組織活動費 | 69,241,705",
                "小 (1)~(4) | 69,241,705",
                "合計 | 101,196,289",
            ])
        )
        self.assertEqual(s13_10309["ordinary_expense_total"], 31954584)
        self.assertEqual(s13_10309["political_expense_total"], 69241705)

        s13_3923 = parse_son13_expense_summary_structured(
            _grid([
                "1 経常経費 (4)事務所費 | 8 0 | 0 0 0",
                "小 1 | 8 0 | 0 0 0",
                "2 政治活動費 (1)組織活動費 | 1 6 5 | 7 0 0",
                "(6)その他の経費 | 1 2 2 | 8 0 0 | 111",
                "合計 | 3 6 8 | 5 0 0",
            ])
        )
        reconcile_son13_with_summary2(s13_3923, 368500)
        self.assertEqual(s13_3923["ordinary_expense_total"], 80000)
        self.assertEqual(s13_3923["political_expense_total"], 288500)

        # 3. reconcile_son13_with_summary2: UID 8859 (calc_ord==o_cur & p_cur<calc_pol) & UID 3279 (grand 1-digit drop)
        out_8859 = {
            "ordinary_expense_total": 19331346,
            "exp_personnel": 0,
            "exp_utility": 2159912,
            "exp_supplies": 4227901,
            "exp_office": 12943533,
            "political_expense_total": 51648998,
            "exp_org_activity": 25263999,
            "exp_election": 67763828,
            "exp_business_total": 90611241,
            "exp_research": 0,
            "exp_grants": 0,
            "exp_other": 58442933,
            "expense_grand_total": 261413347,
        }
        reconcile_son13_with_summary2(out_8859, 261413347)
        self.assertEqual(out_8859["ordinary_expense_total"], 19331346)
        self.assertEqual(out_8859["political_expense_total"], 242082001)

        out_3279 = {
            "ordinary_expense_total": 15810163,
            "political_expense_total": 128910860,
            "expense_grand_total": 14472023,
        }
        reconcile_son13_with_summary2(out_3279, None)
        self.assertEqual(out_3279["expense_grand_total"], 144721023)

        # 4. dues_amount > income_current_year suffix recovery (UID 7808)
        s2_7808 = parse_son2_summary_structured(
            _grid([
                "収入総額 | 2 1 | 5 6 3 | 0 8 4",
                "(前年からの繰越額) | 1 3 | 0 7 5 | 6 8 4",
                "(本年の収入額) | 8 | 4 8 7 | 4 0 0",
                "支出総額 | 7 | 5 6 5 | 2 4 5",
                "翌年への繰越額 | 1 3 | 9 9 7 | 8 3 9",
                "(1) 個人の負担する党費又は会費",
                "金額 | 18 | 2 | 1 0 8 | 4 0 0",
                "(イ)法人その他の団体からの寄附 | 1 | 8 2 4 | 0 0 0",
                "(6)その他の収入 | 1 | 0 6 0 | 0 0 0",
            ])
        )
        self.assertEqual(s2_7808["income_current_year"], 8487400)
        self.assertEqual(s2_7808["dues_amount"], 2108400)

    def test_drop90_tier1_l2_guards_and_donation_recovery(self) -> None:
        # 1. Slash strikethrough empty-box guard (UID 5635) & dotted empty-box noise (UID 2192)
        self.assertIsNone(join_split_amount_cells(["1/////11/11//1/111"]))
        self.assertIsNone(join_split_amount_cells(["1 001 0 00.00"]))
        # 2. PARSEQ English gibberish blank-cell rejection & double empty-box '100|100|000' guard (UID 3000)
        self.assertIsNone(join_split_amount_cells(["100", "100", "MOTER CORES", "000"], allow_zero=True))
        self.assertIsNone(join_split_amount_cells(["CON CON CON CONTENTENTERES"]))
        # 3. Generalized 特定寄附 lookahead (UID 9583) & single-corrupted donation component repair (UID 9465 / 11621)
        s2_9583 = parse_son2_summary_structured(
            _grid([
                "収入総額 | 5 0 4 | 5 0 4 | 9 1 1",
                "(前年からの繰越額) | 3 2 7 | 0 3 6 | 4 0 6",
                "(本年の収入額) | 1 7 7 | 4 6 8 | 5 0 5",
                "支出総額 | 1 5 3 | 9 3 4 | 2 5 7",
                "翌年への繰越額 | 3 5 0 | 5 7 0 | 6 5 4",
                "2)寄附",
                "ア 寄附(イを除く。)の区分 | 金額 | 備考",
                "(7) (7) 附 | 1 2 | 1 7 8 | 5 0 | 5",
                "(うち特定寄附) | 0",
                "(イ)法人その他の団体からの寄附 | 0",
                "(ウ)政治団体からの寄附 | 0",
                "合計(ア+イ) | 1 2 | 1 7 8 | 5 0 | 5",
            ])
        )
        self.assertEqual(s2_9583["donation_individual"], 12178505)

        s2_9465 = parse_son2_summary_structured(
            _grid([
                "収入総額 | 6 | 2 7 0 | 3 1 4",
                "(前年からの繰越額) | 0",
                "(本年の収入額) | 6 | 2 7 0 | 3 1 4",
                "支出総額 | 6 | 2 1 8 | 7 6 4",
                "翌年への繰越額 | 5 1 | 5 5 0",
                "2)寄附",
                "(ア)個人からの寄附 | 3 | 2 2 0 | 0 0 | 0",
                "(イ)法人その他の団体からの寄附 | 0",
                "(ウ)政治団体からの寄附 | 1 3 1 | 0 5 0 | 2 6 | 4",
                "小計(ア)+(イ)+(ウ) | 6 | 2 7 0 | 2 6 | 4",
                "合計(ア+イ) | 6 | 2 7 0 | 2 6 | 4",
            ])
        )
        self.assertEqual(s2_9465["donation_political_org"], 3050264)

        # 4. Pattern E (UID 13331): missing total_expense + noisy income_current_year resolved via f13 + breakdown
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO base_reports(report_uid, fiscal_year, report_group_key, created_at, updated_at) "
            "VALUES (13331, 'R7', 'R7|40|後援会13331|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
            "       (11621, 'R7', 'R7|00|政経11621|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount, donation_individual,
                donation_corp, donation_political_org, donation_subtotal, donation_anonymous,
                donation_total, other_income_total
            ) VALUES (
                13331, 1, 1, 2, 0, '2026-01-01T00:00:00Z',
                1255370, 1000055, 255351975, NULL, 646030, 0, 200000, 0, 0, 200000, 0, 200000, 55315
            ), (
                11621, 2, 2, 2, 0, '2026-01-01T00:00:00Z',
                333831318, 167089061, 166742257, 116131196, 217700122,
                0, 4564836, 0, 56000010, 10164836, 0, 10164836, 208466
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (13331, 1, 1, 6, 0, '2026-01-01T00:00:00Z', 660, 608680, 609340)
            """
        )
        repair_form02_summary_identities(conn, 13331)
        repaired = conn.execute(
            "SELECT income_current_year, total_expense FROM form_02_summary WHERE report_uid = 13331"
        ).fetchone()
        self.assertEqual(repaired["income_current_year"], 255315)
        self.assertEqual(repaired["total_expense"], 609340)
        reconcile_form02_and_form07_by_category(conn, 11621)
        rep_11621 = conn.execute(
            "SELECT donation_political_org FROM form_02_summary WHERE report_uid = 11621"
        ).fetchone()
        self.assertEqual(rep_11621["donation_political_org"], 5600000)
        conn.close()

    def test_drop90_extractor_interior_dark_ink_and_reocr_helpers(self):
        import numpy as np
        from pipeline.extractor import _has_interior_dark_ink
        from scripts.reocr_100m_targets import build_deim_row_grid, _merge_preserve_existing_f2

        # 1. Border-only dark frame inside 4px margin -> False
        blank_bordered = np.full((32, 48, 3), 255, dtype=np.uint8)
        blank_bordered[:2, :, :] = 0
        blank_bordered[-2:, :, :] = 0
        blank_bordered[:, :2, :] = 0
        blank_bordered[:, -2:, :] = 0
        self.assertFalse(_has_interior_dark_ink(blank_bordered))

        # 2. Dark ink stroke inside interior -> True
        inked = blank_bordered.copy()
        inked[10:22, 16:22, :] = 0
        self.assertTrue(_has_interior_dark_ink(inked))

        # 3. Tiny crop <= 2*margin passes safe pass-through -> True
        tiny = np.zeros((6, 6, 3), dtype=np.uint8)
        self.assertTrue(_has_interior_dark_ink(tiny))

        # 4. build_deim_row_grid clusters detections by Y-tolerance and sorts by X
        class _MockOcr:
            def detect_page_lines(self, _img):
                return [
                    {"box": [120, 12, 190, 32], "pred_char_count": 5, "confidence": 0.9},
                    {"box": [10, 10, 80, 30], "pred_char_count": 4, "confidence": 0.95},
                    {"box": [15, 60, 95, 80], "pred_char_count": 4, "confidence": 0.88},
                ]

            def recognize_crop(self, crop, pred_char_cnt=30.0, det_conf=0.9):
                h, w = crop.shape[:2]
                return f"w{w}h{h}", float(det_conf)

        dummy_img = np.full((100, 220, 3), 255, dtype=np.uint8)
        grid, joined = build_deim_row_grid(dummy_img, _MockOcr(), y_tol=18)
        self.assertEqual(len(grid), 2)
        self.assertEqual([c[0] for c in grid[0]], ["w70h20", "w70h20"])
        self.assertEqual(joined, "w70h20 | w70h20\nw80h20")

        # 5. _merge_preserve_existing_f2 keeps manual core5 & plausible sub-income
        merged = _merge_preserve_existing_f2(
            {"income_current_year": 500000, "grant_income_total": None, "other_income_total": None},
            {
                "total_income": 1500000,
                "carry_over_prev": 500000,
                "income_current_year": 1000000,
                "total_expense": 200000,
                "carry_over_next": 1300000,
                "grant_income_total": 300000,
                "other_income_total": 999999999,
            },
            is_manual=True,
        )
        self.assertEqual(merged["income_current_year"], 1000000)
        self.assertEqual(merged["grant_income_total"], 300000)
        self.assertIsNone(merged.get("other_income_total"))

    def test_drop90_phase2a_l2_guards(self):
        from pipeline.base_db import (
            sanitize_form02_impossible_amounts,
            validate_income_breakdown_consistency,
        )

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO base_reports(report_uid, fiscal_year, report_group_key, created_at, updated_at) "
            "VALUES (9001, 'R7', 'R7|00|t9001|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
            "       (9002, 'R7', 'R7|00|t9002|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
            "       (9003, 'R7', 'R7|00|t9003|regular|0', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        # 1. Pattern F: inflated >=100M total_expense vs small f13 matching suffix & carryover
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount
            ) VALUES (
                9001, 1, 1, 2, 0, '2026-01-01T00:00:00Z',
                2500000, 1000000, 1500000, 100123456, 2376544, 1500000
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9001, 1, 1, 5, 0, '2026-01-01T00:00:00Z', 100000, 23456, 123456)
            """
        )
        repair_form02_summary_identities(conn, 9001)
        f2_9001 = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid = 9001").fetchone()
        self.assertEqual(f2_9001["total_expense"], 123456)

        # 2. validate_income_breakdown_consistency <100M guard: refuse >=100M detail backfill onto <100M report
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, grant_income_total
            ) VALUES (
                9002, 2, 2, 2, 0, '2026-01-01T00:00:00Z',
                500000, 0, 500000, 100000, 400000, NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                row_kind, grantor_name_raw, amount
            ) VALUES (9002, 2, 2, 3, 0, '2026-01-01T00:00:00Z', 'detail', '本部', 150000000)
            """
        )
        validate_income_breakdown_consistency(conn, 9002)
        f2_9002 = conn.execute("SELECT grant_income_total FROM form_02_summary WHERE report_uid = 9002").fetchone()
        self.assertIsNone(f2_9002["grant_income_total"])

        # 3. Duplicated form_13 half-column sanitizer: ord == pol >= 10M > 2 * tot_exp -> cleared
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next
            ) VALUES (
                9003, 3, 3, 2, 0, '2026-01-01T00:00:00Z',
                1000000, 0, 1000000, 500000, 500000
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9003, 3, 3, 5, 0, '2026-01-01T00:00:00Z', 15000000, 15000000, 30000000)
            """
        )
        sanitize_form02_impossible_amounts(conn, 9003)
        f13_9003 = conn.execute(
            "SELECT ordinary_expense_total, political_expense_total FROM form_13_expense_summary WHERE report_uid = 9003"
        ).fetchone()
        self.assertIsNone(f13_9003["ordinary_expense_total"])
        self.assertIsNone(f13_9003["political_expense_total"])
        conn.close()

    def test_drop91_pattern_g_h_and_zero_denom_reocr_helpers(self) -> None:
        """Drop 91: Pattern G/H zero-denom L2 repair, load_target_uids(zero_denom_only), and allow_zero_denom_identity."""
        import os
        import tempfile
        from pipeline.base_db import repair_form02_summary_identities
        from scripts.reocr_100m_targets import _try_apply_form02_candidate, load_target_uids, compute_effective_summary_diff

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")

        # Pattern G1: income_current_year=0 recovered from total_income - carry_over_prev == inc_bd
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount, donation_individual, grant_income_total
            ) VALUES (
                9101, 1, 1, 2, 0, '2026-01-01T00:00:00Z',
                3500000, 1000000, 0, 2000000, 1500000, 500000, 1000000, 1000000
            )
            """
        )
        repair_form02_summary_identities(conn, 9101)
        r9101 = conn.execute("SELECT income_current_year FROM form_02_summary WHERE report_uid = 9101").fetchone()
        self.assertEqual(r9101["income_current_year"], 2500000)

        # Pattern G2: income_current_year=NULL recovered from total_expense + carry_over_next == inc_bd when prev=0, tot=0
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, grant_income_total
            ) VALUES (
                9102, 2, 2, 2, 0, '2026-01-01T00:00:00Z',
                0, 0, NULL, 800000, 400000, 1200000
            )
            """
        )
        repair_form02_summary_identities(conn, 9102)
        r9102 = conn.execute("SELECT income_current_year, total_income FROM form_02_summary WHERE report_uid = 9102").fetchone()
        self.assertEqual(r9102["income_current_year"], 1200000)
        self.assertEqual(r9102["total_income"], 1200000)

        # Pattern H1: total_expense=0 recovered from total_income - carry_over_next == exp_bd
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next
            ) VALUES (
                9103, 3, 3, 2, 0, '2026-01-01T00:00:00Z',
                2500000, 500000, 2000000, 0, 1100000
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9103, 3, 3, 5, 0, '2026-01-01T00:00:00Z', 600000, 800000, 1400000)
            """
        )
        repair_form02_summary_identities(conn, 9103)
        r9103 = conn.execute("SELECT total_expense FROM form_02_summary WHERE report_uid = 9103").fetchone()
        self.assertEqual(r9103["total_expense"], 1400000)

        # Pattern H2: total_expense=NULL recovered from exact form_13 expense_grand_total == exp_bd
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next
            ) VALUES (
                9104, 4, 4, 2, 0, '2026-01-01T00:00:00Z',
                3000000, 500000, 2500000, NULL, NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9104, 4, 4, 5, 0, '2026-01-01T00:00:00Z', 700000, 300000, 1000000)
            """
        )
        repair_form02_summary_identities(conn, 9104)
        r9104 = conn.execute("SELECT total_expense, carry_over_next FROM form_02_summary WHERE report_uid = 9104").fetchone()
        self.assertEqual(r9104["total_expense"], 1000000)
        self.assertEqual(r9104["carry_over_next"], 2000000)

        # load_target_uids(zero_denom_only=True) selects zero-denom reports and excludes repaired ones
        with tempfile.TemporaryDirectory() as td:
            pub_path = os.path.join(td, "pub.db")
            pconn = sqlite3.connect(pub_path)
            pconn.execute(
                """
                CREATE TABLE reports (
                    report_uid INTEGER PRIMARY KEY,
                    income_current_year INTEGER,
                    dues_amount INTEGER, donation_individual INTEGER, donation_corp INTEGER,
                    donation_political_org INTEGER, donation_anonymous INTEGER,
                    business_income_total INTEGER, loan_income_total INTEGER,
                    grant_income_total INTEGER, other_income_total INTEGER,
                    total_expense INTEGER, ordinary_expense_total INTEGER, political_expense_total INTEGER
                )
                """
            )
            # 9101 is already repaired in conn -> excluded; 9105 has zero-denom in both pub & base -> included
            pconn.execute("INSERT INTO reports(report_uid, income_current_year, dues_amount) VALUES (9101, 0, 500000)")
            pconn.execute("INSERT INTO reports(report_uid, income_current_year, dues_amount) VALUES (9105, 0, 1000000)")
            pconn.commit()
            pconn.close()

            conn.execute(
                """
                INSERT INTO form_02_summary(
                    report_uid, file_id, job_id, page_no, row_index, extracted_at,
                    total_income, carry_over_prev, income_current_year,
                    total_expense, carry_over_next, dues_amount
                ) VALUES (
                    9105, 5, 5, 2, 0, '2026-01-01T00:00:00Z',
                    500000, 500000, 0, 100000, 400000, 1000000
                )
                """
            )
            targets = load_target_uids(conn, pub_path, zero_denom_only=True)
            self.assertEqual(targets, [9105])

            # _try_apply_form02_candidate with allow_zero_denom_identity=True accepts clean identity even when total_diff doesn't drop
            st_before = compute_effective_summary_diff(conn, 9105)
            cand = {
                "carry_over_prev": 500000,
                "income_current_year": 3000000,
                "total_income": 3500000,
                "total_expense": 100000,
                "carry_over_next": 3400000,
                "dues_amount": 1000000,
            }
            applied_without_flag = _try_apply_form02_candidate(conn, 9105, 5, 2, cand, st_before, allow_zero_denom_identity=False)
            self.assertFalse(applied_without_flag)
            applied_with_flag = _try_apply_form02_candidate(conn, 9105, 5, 2, cand, st_before, allow_zero_denom_identity=True)
            self.assertTrue(applied_with_flag)
            r9105 = conn.execute("SELECT income_current_year FROM form_02_summary WHERE report_uid = 9105").fetchone()
            self.assertEqual(r9105["income_current_year"], 3000000)

        conn.close()

    def test_drop92_pattern_i_inflated_single_inc_col(self) -> None:
        """Drop 92: Pattern I (I1 double-count, I2 detail match, I3 prefix/suffix, and core5 guard)."""
        from pipeline.base_db import repair_form02_summary_identities

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")

        # I1: double-count on other_income_total (23230 == 2 * 11615)
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, other_income_total
            ) VALUES (
                9201, 1, 1, 2, 0, '2026-01-01T00:00:00Z',
                21615, 10000, 11615, 5000, 16615, 23230
            )
            """
        )
        repair_form02_summary_identities(conn, 9201)
        r9201 = conn.execute("SELECT other_income_total FROM form_02_summary WHERE report_uid = 9201").fetchone()
        self.assertEqual(r9201["other_income_total"], 11615)

        # I2: detail-table exact match (grant_income_total inflated vs form_05 detail sum + form_07 match)
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount, grant_income_total
            ) VALUES (
                9202, 2, 2, 2, 0, '2026-01-01T00:00:00Z',
                2500000, 500000, 2000000, 1000000, 1500000, 500000, 15000000
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_05_grant_income(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                row_kind, grantor_name_raw, amount
            ) VALUES (9202, 2, 2, 4, 0, '2026-01-01T00:00:00Z', 'detail', '本部', 1500000)
            """
        )
        repair_form02_summary_identities(conn, 9202)
        r9202 = conn.execute("SELECT grant_income_total FROM form_02_summary WHERE report_uid = 9202").fetchone()
        self.assertEqual(r9202["grant_income_total"], 1500000)

        # I2b: form_07 donor_category match recalculates donation_subtotal and donation_total
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount,
                donation_individual, donation_subtotal, donation_total
            ) VALUES (
                9203, 3, 3, 2, 0, '2026-01-01T00:00:00Z',
                3000000, 0, 3000000, 1000000, 2000000, 1000000,
                19920000, 19920000, 19920000
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_07_donations(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                row_kind, donor_category, donor_name_raw, amount
            ) VALUES (9203, 3, 3, 5, 0, '2026-01-01T00:00:00Z', 'detail', '個人', '寄附者A', 2000000)
            """
        )
        repair_form02_summary_identities(conn, 9203)
        r9203 = conn.execute(
            "SELECT donation_individual, donation_subtotal, donation_total FROM form_02_summary WHERE report_uid = 9203"
        ).fetchone()
        self.assertEqual(r9203["donation_individual"], 2000000)
        self.assertEqual(r9203["donation_subtotal"], 2000000)
        self.assertEqual(r9203["donation_total"], 2000000)

        # I3: empty-box leading prefix / trailing noise trim (1016 -> 16, 9314 -> 93)
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, other_income_total
            ) VALUES (
                9204, 4, 4, 2, 0, '2026-01-01T00:00:00Z',
                10016, 10000, 16, 0, 10016, 1016
            )
            """
        )
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, dues_amount
            ) VALUES (
                9205, 5, 5, 2, 0, '2026-01-01T00:00:00Z',
                93, 0, 93, 0, 93, 9314
            )
            """
        )
        repair_form02_summary_identities(conn, 9204)
        repair_form02_summary_identities(conn, 9205)
        self.assertEqual(conn.execute("SELECT other_income_total FROM form_02_summary WHERE report_uid = 9204").fetchone()[0], 16)
        self.assertEqual(conn.execute("SELECT dues_amount FROM form_02_summary WHERE report_uid = 9205").fetchone()[0], 93)

        # Negative test: core5 carryover identity broken -> Pattern I must NOT trigger
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, other_income_total
            ) VALUES (
                9206, 6, 6, 2, 0, '2026-01-01T00:00:00Z',
                99999, 10000, 11615, 5000, 16615, 23230
            )
            """
        )
        repair_form02_summary_identities(conn, 9206)
        self.assertEqual(conn.execute("SELECT other_income_total FROM form_02_summary WHERE report_uid = 9206").fetchone()[0], 23230)

        # Reject candidate that sets income_current_year=0 when old_ic=180M & inc_bd=80M even though total_diff drops (100M -> 80M)
        from scripts.reocr_100m_targets import _try_apply_form02_candidate, compute_effective_summary_diff

        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year,
                total_expense, carry_over_next, grant_income_total
            ) VALUES (
                9207, 7, 7, 2, 0, '2026-01-01T00:00:00Z',
                200000000, 20000000, 180000000, 100000000, 100000000, 80000000
            )
            """
        )
        st_9207 = compute_effective_summary_diff(conn, 9207)
        bad_zero_cand = {
            "carry_over_prev": 20000000,
            "income_current_year": 0,
            "total_income": 20000000,
            "total_expense": 100000000,
            "carry_over_next": 0,
            "grant_income_total": 80000000,
        }
        self.assertFalse(_try_apply_form02_candidate(conn, 9207, 7, 2, bad_zero_cand, st_9207))
        self.assertEqual(conn.execute("SELECT income_current_year FROM form_02_summary WHERE report_uid = 9207").fetchone()[0], 180000000)

        conn.close()

    def test_drop95_pattern_j_k_empty_box_and_donation_x1000(self) -> None:
        """Drop 95: Pattern J (form_13 empty-box noise) and Pattern K (donation_individual x1000 truncation)."""
        from pipeline.base_db import repair_form02_summary_identities

        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")

        # Pattern J: ordinary_expense_total=111 empty-box noise with political==total_expense and 0 form_14 rows
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year, total_expense, carry_over_next
            ) VALUES (9501, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 1500000, 500000, 1000000, 40000, 1460000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9501, 1, 1, 5, 0, '2026-01-01T00:00:00Z', 111, 40000, 40000)
            """
        )
        acts_j = repair_form02_summary_identities(conn, 9501)
        self.assertTrue(any(a["table_name"] == "form_13_expense_summary" and a["new_value"] == 0 for a in acts_j))
        ord_9501 = conn.execute("SELECT ordinary_expense_total FROM form_13_expense_summary WHERE report_uid = 9501").fetchone()[0]
        self.assertEqual(ord_9501, 0)

        # Pattern J guard: keep ordinary_expense_total when form_14 has positive detail row
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year, total_expense, carry_over_next
            ) VALUES (9502, 2, 2, 2, 0, '2026-01-01T00:00:00Z', 1000000, 0, 1000000, 40000, 960000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_13_expense_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                ordinary_expense_total, political_expense_total, expense_grand_total
            ) VALUES (9502, 2, 2, 5, 0, '2026-01-01T00:00:00Z', 111, 40000, 40000)
            """
        )
        conn.execute(
            """
            INSERT INTO form_14_ordinary_expenses(
                report_uid, file_id, job_id, page_no, row_index, extracted_at, amount
            ) VALUES (9502, 2, 2, 6, 0, '2026-01-01T00:00:00Z', 111)
            """
        )
        repair_form02_summary_identities(conn, 9502)
        ord_9502 = conn.execute("SELECT ordinary_expense_total FROM form_13_expense_summary WHERE report_uid = 9502").fetchone()[0]
        self.assertEqual(ord_9502, 111)

        # Pattern K: donation_individual=1033 with donation_total=1033000 matching income_current_year
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                total_income, carry_over_prev, income_current_year, total_expense, carry_over_next,
                dues_amount, donation_individual, donation_corp, donation_political_org,
                donation_anonymous, donation_subtotal, donation_total, other_income_total
            ) VALUES (
                9503, 3, 3, 2, 0, '2026-01-01T00:00:00Z',
                8312617, 7271862, 1040755, 1572493, 6740124,
                0, 1033, 0, 0, 0, 1033, 1033000, 7755
            )
            """
        )
        acts_k = repair_form02_summary_identities(conn, 9503)
        self.assertTrue(any(a["column_name"] == "donation_individual" and a["new_value"] == 1033000 for a in acts_k))
        r9503 = conn.execute(
            "SELECT donation_individual, donation_subtotal, donation_total FROM form_02_summary WHERE report_uid = 9503"
        ).fetchone()
        self.assertEqual((r9503["donation_individual"], r9503["donation_subtotal"], r9503["donation_total"]), (1033000, 1033000, 1033000))

        conn.close()


if __name__ == "__main__":
    unittest.main()
