# -*- coding: utf-8 -*-
"""Unit tests for Template/*.xlsx auto-spec generation, table definitions, and form parsers."""

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pipeline.build_form_specs import build_specs_from_templates, render_table_definitions_md
from pipeline.extractor import _route_grid_by_form
from pipeline.forms import (
    FORM_SPECS,
    detect_form_number,
    parse_son2_summary,
    parse_son13_expense_summary,
    parse_style15_no_receipt,
    parse_style16_purpose,
)


class TemplateFormSpecsTest(unittest.TestCase):
    def test_build_specs_and_markdown_table_definitions(self):
        bundle = build_specs_from_templates()
        forms = bundle["forms"]
        self.assertEqual(len(forms), 22)
        for k in list(range(1, 21)) + [1015, 1016]:
            self.assertIn(str(k), forms)
            self.assertIn(k, FORM_SPECS)

        # その2: soumu single_column vs pref dual_column
        self.assertEqual(forms["2"]["summary_layout"]["soumu"], "single_column")
        self.assertEqual(forms["2"]["summary_layout"]["pref"], "dual_column")

        # その13: soumu only
        self.assertEqual(forms["13"]["authorities"], ["soumu"])
        self.assertEqual(forms["13"]["summary_layout"]["soumu"], "single_column")

        # Key detail forms keep expected left & after_date column layout
        self.assertEqual(forms["7"]["left"], "payer_or_payee")
        self.assertEqual(forms["7"]["after_date"], ["address", "occupation", "remarks"])
        self.assertEqual(forms["14"]["left"], "item_name")
        self.assertEqual(forms["14"]["after_date"], ["payer_or_payee", "address", "remarks"])
        self.assertEqual(forms["15"]["after_date"], ["payer_or_payee", "address", "remarks"])
        self.assertEqual(forms["16"]["after_date"], ["payer_or_payee", "address", "remarks"])

        md = render_table_definitions_md(bundle)
        self.assertIn("# 政治資金収支報告書 様式・テーブル定義書", md)
        self.assertIn("その２都", md)
        self.assertIn("15号様式", md)
        self.assertIn("16号様式", md)

    def test_detect_style15_and_style16_without_false_positive(self):
        f15, t15 = detect_form_number(15, None, "第15号様式 領収書等を徴し難かった支出の明細書")
        self.assertEqual(f15, 1015)
        self.assertIn("15号様式", t15)

        # 16号様式 lists 経常経費 & 政治活動費 items; must NOT be misclassified as 14 or 15
        f16, t16 = detect_form_number(16, None, "第１６号様式(第9条関係) 振込明細書に係る支出目的書 《経常経費》 1.光熱水費 《政治活動費》")
        self.assertEqual(f16, 1016)
        self.assertIn("16号様式", t16)

    def test_son2_dual_column_prefecture_split(self):
        dual_grid = [
            [
                ("Ⅰ", 0.99),
                ("収入総額", 0.98),
                ("5 0 0", 0.97),
                ("0 0 0", 0.97),
                ("Ⅱ", 0.99),
                ("支出総額", 0.98),
                ("3 0 0", 0.96),
                ("0 0 0", 0.96),
            ],
            [
                ("1", 0.99),
                ("個人の負担する党費又は会費", 0.97),
                ("1 0 0", 0.95),
                ("0 0 0", 0.95),
                ("1", 0.99),
                ("経常経費の合計", 0.96),
                ("1 2 0", 0.95),
                ("0 0 0", 0.95),
            ],
        ]
        rows, inc_tot = parse_son2_summary(dual_grid)
        self.assertEqual(inc_tot, 500000)
        by_name = {r["item_name"]: r["amount_candidates"][0] for r in rows}
        self.assertEqual(by_name["収入総額"], 500000)
        self.assertEqual(by_name["支出総額"], 300000)
        self.assertEqual(by_name["個人の負担する党費又は会費"], 100000)
        self.assertEqual(by_name["経常経費の合計"], 120000)

    def test_son13_expense_summary_and_routing(self):
        son13_grid = [
            [("1", 0.99), ("経常経費", 0.98), ("", 1.0), ("2 5 0", 0.96), ("0 0 0", 0.96)],
            [("2", 0.99), ("政治活動費", 0.97), ("", 1.0), ("4 5 0", 0.95), ("0 0 0", 0.95)],
            [("合計", 0.99), ("", 1.0), ("", 1.0), ("7 0 0", 0.97), ("0 0 0", 0.97)],
        ]
        rows, exp_tot = _route_grid_by_form(13, son13_grid)
        self.assertEqual(exp_tot, 700000)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["section_type"] == "その13（支出の総括表）" for r in rows))
        self.assertEqual(rows[0]["amount_candidates"], [250000])
        self.assertEqual(rows[1]["amount_candidates"], [450000])

    def test_style15_and_style16_routing_and_extraction(self):
        grid15 = [
            [("支出の目的", 0.99), ("金額", 0.99), ("年月日", 0.99), ("領収書等を徴し難かった事情", 0.99)],
            [("組織活動費", 0.95), ("電車代", 0.94), ("1 2", 0.92), ("5 0 0", 0.92), ("R7/4/10", 0.96), ("自動改札利用のため", 0.93)],
        ]
        rows15, tot15 = _route_grid_by_form(1015, grid15)
        self.assertIsNone(tot15)
        self.assertEqual(len(rows15), 1)
        self.assertEqual(rows15[0]["item_name"], "組織活動費 / 電車代")
        self.assertEqual(rows15[0]["amount_candidates"], [12500])
        self.assertEqual(rows15[0]["date_str"], "R7/4/10")
        self.assertEqual(rows15[0]["remarks"], "自動改札利用のため")

        grid16 = [
            [("第16号様式(第9条関係)", 0.99)],
            [("振込明細書に係る支出目的書", 0.99)],
            [("項目", 0.99), ("摘要", 0.99)],
            [("3. 事務所費", 0.96), ("事務所賃借料振込", 0.94)],
        ]
        rows16, tot16 = _route_grid_by_form(1016, grid16)
        self.assertIsNone(tot16)
        self.assertEqual(len(rows16), 1)
        self.assertEqual(rows16[0]["item_name"], "3. 事務所費")
        self.assertEqual(rows16[0]["remarks"], "事務所賃借料振込")
        self.assertEqual(rows16[0]["amount_candidates"], [])


if __name__ == "__main__":
    unittest.main()
