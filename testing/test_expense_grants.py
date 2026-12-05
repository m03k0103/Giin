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

    def test_parse_son13_stacked_strikethrough_takes_top_corrected_line(self):
        ocr_text = "(その13)\n3 支出項目別金額の内訳\n(5) 寄附・交付金"
        words = [
            {'t': '(5)', 'x': 300, 'y': 1800, 'w': 60, 'h': 35},
            {'t': '寄附・交付金', 'x': 400, 'y': 1800, 'w': 400, 'h': 35},
            # 上段: 訂正後 (438,410)
            {'t': '438,410', 'x': 2100, 'y': 1785, 'w': 200, 'h': 25},
            # 下段: 取り消し線 (189,910)
            {'t': '189,910', 'x': 2100, 'y': 1815, 'w': 200, 'h': 25},
        ]
        res = eeg.parse_son13_grant_summary(ocr_text, words=words, img_w=3510, img_h=2482)
        self.assertIsNotNone(res)
        self.assertEqual(res['grant_expense_total'], 438410)

    def test_prefecture_son15_column_calibration_and_western_date(self):
        self.assertEqual(eeg._normalize_date_text('2025/02/25'), 'R7.2.25')
        ocr_entry = {
            'img_w': 2400,
            'img_h': 1700,
            'text': '(その15)\n(3)政治活動費の内訳\n項目別区分 寄附・交付金',
            'words': [
                {'t': '(その15)', 'x': 300, 'y': 110, 'w': 120, 'h': 25},
                {'t': '寄附・交付金', 'x': 1100, 'y': 195, 'w': 200, 'h': 25},
                # 神奈川県様式ヘッダ (yr ~ 0.15)
                {'t': '目的', 'x': 300, 'y': 260, 'w': 80, 'h': 22},
                {'t': '金額', 'x': 600, 'y': 260, 'w': 80, 'h': 22},
                {'t': '年', 'x': 800, 'y': 260, 'w': 20, 'h': 22},
                {'t': '日', 'x': 900, 'y': 260, 'w': 20, 'h': 22},
                {'t': '支', 'x': 995, 'y': 258, 'w': 20, 'h': 22},
                {'t': '支', 'x': 1500, 'y': 255, 'w': 20, 'h': 22},
                {'t': '備考', 'x': 2020, 'y': 250, 'w': 50, 'h': 22},
                # データ行
                {'t': '寄附金', 'x': 280, 'y': 340, 'w': 90, 'h': 24},
                {'t': '198,000', 'x': 620, 'y': 340, 'w': 110, 'h': 24},
                {'t': '2025/02/25', 'x': 775, 'y': 340, 'w': 150, 'h': 24},
                {'t': '佐々木さやかを励ます会', 'x': 970, 'y': 340, 'w': 260, 'h': 24},
                {'t': '関内カサハラビル3階', 'x': 1485, 'y': 340, 'w': 220, 'h': 24},
            ],
        }
        items, _, _, _, _ = eeg.parse_son15_grant_ocr_page(ocr_entry)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['amount'], 198000)
        self.assertEqual(items[0]['transaction_date'], 'R7.2.25')
        self.assertEqual(items[0]['payee_name'], '佐々木さやかを励ます会')
        self.assertEqual(items[0]['payee_address'], '関内カサハラビル3階')


if __name__ == '__main__':
    unittest.main()
