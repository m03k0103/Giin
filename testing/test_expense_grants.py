# -*- coding: utf-8 -*-
"""
test_expense_grants.py - (その13) 支出項目別金額の内訳・(その15) 寄附・交付金明細 抽出 & 突合単体テスト
"""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import extract_expense_grants as eeg


class TestExpenseGrants(unittest.TestCase):
    def test_parse_son13_grant_summary_text(self):
        sample_text = """
        (その13)
        3 支出項目別金額の内訳
        (1) 支出の総括表
        1 経常経費 小計 115,860,463
        2 政治活動費
        (1) 組織活動費 99,523,692
        (5) 寄附・交付金 556,769,720 (540,369,720)
        (6) その他の経費 0
        合計 799,964,582
        """
        res = eeg.parse_son13_grant_summary(sample_text)
        self.assertIsNotNone(res)
        self.assertEqual(res['grant_expense_total'], 556769720)
        self.assertEqual(res['grant_expense_itemized_total'], 540369720)

    def test_parse_son13_grant_summary_zero_and_ocr_words(self):
        ocr_text = "(その13)\n3 支出項目別金額の内訳\n(5) 寄 附 ・ 交 付 金 0"
        words = [
            {'t': '(5)', 'x': 300, 'y': 1800, 'w': 60, 'h': 40},
            {'t': '寄附・交付金', 'x': 400, 'y': 1800, 'w': 400, 'h': 40},
            {'t': '0', 'x': 2200, 'y': 1800, 'w': 30, 'h': 40},
        ]
        res = eeg.parse_son13_grant_summary(ocr_text, words=words, img_w=3510, img_h=2482)
        self.assertIsNotNone(res)
        self.assertEqual(res['grant_expense_total'], 0)
        self.assertIsNone(res['grant_expense_itemized_total'])

    def test_is_son15_grant_page_excludes_non_grant_categories(self):
        grant_page = """
        (その15)
        (2) 政治活動費の内訳 | 項目別区分 | 寄附・交付金（寄附金）
        支出の目的 | 金額 | 年月日 | 支出を受けた者の氏名 | 支出を受けた者の住所 | 備考
        寄附金 250,000 令和7 1 31 あべ俊子政策研究会 東京都千代田区永田町2-2-1-514
        """
        org_activity_page = """
        (その15)
        (2) 政治活動費の内訳 | 項目別区分 | 組織活動費（大会費）
        支出の目的 | 金額 | 年月日 | 支出を受けた者の氏名 | 支出を受けた者の住所 | 備考
        大会会場費（寄附関連） 120,000 令和7 2 10 株式会社ホール 東京都港区1-1-1
        """
        research_page = """
        (その15)
        (2) 政治活動費の内訳 | 項目別区分 | 調査研究費
        支出の目的 | 金額 | 年月日 | 支出を受けた者の氏名 | 支出を受けた者の住所 | 備考
        資料購入費 60,000 令和7 3 5 書店A 東京都千代田区1-1
        """
        self.assertTrue(eeg.is_son15_grant_page(grant_page))
        self.assertFalse(eeg.is_son15_grant_page(org_activity_page))
        self.assertFalse(eeg.is_son15_grant_page(research_page))

    def test_parse_son15_grant_text_page_and_reconcile(self):
        page_text = """
        (その15)
        (2) 政治活動費の内訳 | 項目別区分 | 寄附・交付金（寄附金）
        寄附金 250,000 令和7 1 31 あべ俊子政策研究会 東京都千代田区永田町2-2-1-514
        〃 250,000 7 1 31 たかがい恵美子と未来を創る会 島根県松江市内中原町140-2
        この頁の小計 500,000
        その他の寄附・交付金 100,000
        合計 600,000
        """
        items, oth, tot, last_p, sub_cat = eeg.parse_son15_grant_text_page(page_text)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['purpose'], '寄附金')
        self.assertEqual(items[1]['purpose'], '寄附金')  # 〃 継承
        self.assertEqual(items[1]['payee_prefecture'], '島根県')
        self.assertEqual(oth, 100000)
        self.assertEqual(tot, 600000)

        summary = {'grant_expense_total': 600000, 'grant_expense_itemized_total': 500000}
        grant_summary, final_items = eeg.reconcile_grant_expenses(summary, items, oth, tot)
        self.assertEqual(grant_summary['grant_reconcile_status'], 'exact')
        self.assertEqual(sum(r['amount'] for r in final_items), 600000)
        self.assertEqual(len(final_items), 3)
        self.assertTrue(final_items[-1]['is_other_aggregate'])
        self.assertEqual(final_items[-1]['amount'], 100000)

    def test_reconcile_infers_other_when_itemized_exact(self):
        summary = {'grant_expense_total': 556769720, 'grant_expense_itemized_total': 540369720}
        items = [{'amount': 540369720, 'payee_name': 'テスト団体', 'is_other_aggregate': False}]
        grant_summary, final_items = eeg.reconcile_grant_expenses(summary, items, None, None)
        self.assertEqual(grant_summary['grant_reconcile_status'], 'exact')
        self.assertEqual(grant_summary['grant_expense_other_total'], 16400000)
        self.assertEqual(sum(r['amount'] for r in final_items), 556769720)


if __name__ == '__main__':
    unittest.main()
