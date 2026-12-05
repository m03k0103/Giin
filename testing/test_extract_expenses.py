# -*- coding: utf-8 -*-
"""
test_extract_expenses.py - (その13)/(その14)/(その15) 全支出明細抽出・突合・DB登録単体テスト
"""

import os
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import extract_expenses as ee
import political_funds_db as pfdb


class TestExtractAllExpenses(unittest.TestCase):
    def test_parse_son13_all_summary_text(self):
        sample = """
        (その13)
        3 支出項目別金額の内訳
        (1) 支出の総括表
        1 経常経費
        (1) 人件費 1,200,000
        (2) 光熱水費 180,000
        (3) 備品・消耗品費 730,970
        (4) 事務所費 3,868,212
        小計 5,979,182
        2 政治活動費
        (1) 組織活動費 1,918,735
        (2) 選挙関係費 0
        (3) 機関紙誌の発行その他の事業費 500,000
          ア 機関紙誌の発行事業費 300,000
          イ 宣伝事業費 200,000
        (4) 調査研究費 204,560
        (5) 寄附・交付金 608,767 (369,917)
        (6) その他の経費 0
        小計 3,232,062
        合計 9,211,244
        """
        res = ee.parse_son13_all_summary(sample)
        self.assertIsNotNone(res)
        cats = res['categories']
        self.assertEqual(cats['人件費']['total'], 1200000)
        self.assertEqual(cats['光熱水費']['total'], 180000)
        self.assertEqual(cats['備品・消耗品費']['total'], 730970)
        self.assertEqual(cats['事務所費']['total'], 3868212)
        self.assertEqual(cats['組織活動費']['total'], 1918735)
        self.assertEqual(cats['選挙関係費']['total'], 0)
        self.assertEqual(cats['機関紙誌の発行その他の事業費']['total'], 500000)
        self.assertEqual(cats['調査研究費']['total'], 204560)
        self.assertEqual(cats['寄附・交付金']['total'], 608767)
        self.assertEqual(cats['寄附・交付金']['itemized'], 369917)
        self.assertEqual(res['keijo_subtotal'], 5979182)
        self.assertEqual(res['seiji_subtotal'], 3232062)
        self.assertEqual(res['grand_total'], 9211244)

    def test_parse_son13_all_summary_ocr_words_and_strikethrough(self):
        ocr_text = "(その13)\n3 支出項目別金額の内訳\n1 経常経費\n(4) 事務所費\n2 政治活動費\n(1) 組織活動費"
        words = [
            {'t': '1', 'x': 250, 'y': 600, 'w': 30, 'h': 30},
            {'t': '経常経費', 'x': 300, 'y': 600, 'w': 200, 'h': 30},
            {'t': '(4)', 'x': 300, 'y': 800, 'w': 50, 'h': 30},
            {'t': '事務所費', 'x': 380, 'y': 800, 'w': 200, 'h': 30},
            {'t': '500,000', 'x': 2100, 'y': 788, 'w': 200, 'h': 25},
            {'t': '450,000', 'x': 2100, 'y': 814, 'w': 200, 'h': 25},
            {'t': '2', 'x': 250, 'y': 1100, 'w': 30, 'h': 30},
            {'t': '政治活動費', 'x': 300, 'y': 1100, 'w': 240, 'h': 30},
            {'t': '(1)', 'x': 300, 'y': 1200, 'w': 50, 'h': 30},
            {'t': '組織活動費', 'x': 380, 'y': 1200, 'w': 240, 'h': 30},
            {'t': '300,000', 'x': 2100, 'y': 1200, 'w': 200, 'h': 30},
            {'t': '合計', 'x': 300, 'y': 2000, 'w': 120, 'h': 30},
            {'t': '800,000', 'x': 2100, 'y': 2000, 'w': 200, 'h': 30},
        ]
        res = ee.parse_son13_all_summary(ocr_text, words=words, img_w=3510, img_h=2482)
        self.assertIsNotNone(res)
        self.assertEqual(res['categories']['事務所費']['total'], 500000)
        self.assertEqual(res['categories']['組織活動費']['total'], 300000)
        self.assertEqual(res['grand_total'], 800000)

    def test_detect_expense_detail_page_all_categories(self):
        son14_office = "(その14)\n(2) 経常経費（人件費を除く。）の内訳 項目別区分 4. 事務所費\n支出の目的 金額 年月日"
        son14_supply = "(その14)\n(2) 経常経費（人件費を除く。）の内訳 項目別区分 3. 備品・消耗品費\n支出の目的 金額"
        son15_org = "(その15)\n(3) 政治活動費の内訳 項目別区分 組織活動費（大会費）\n支出の目的 金額"
        son15_party = "(その15)\n(3) 政治活動費の内訳 項目別区分 政治資金パーティー開催事業費\n支出の目的 金額"
        son15_research = "(その15)\n(3) 政治活動費の内訳 項目別区分 調査研究費\n支出の目的 金額"
        son15_grant = "(その15)\n(3) 政治活動費の内訳 項目別区分 寄附・交付金（寄附金）\n支出の目的 金額"
        son17_asset = "(その17)\n資産等の総括表"

        self.assertEqual(ee.detect_expense_detail_page(son14_office), ('経常経費', '事務所費', '事務所費'))
        self.assertEqual(ee.detect_expense_detail_page(son14_supply), ('経常経費', '備品・消耗品費', '備品・消耗品費'))
        self.assertEqual(ee.detect_expense_detail_page(son15_org), ('政治活動費', '組織活動費', '大会費'))
        self.assertEqual(
            ee.detect_expense_detail_page(son15_party),
            ('政治活動費', '機関紙誌の発行その他の事業費', '政治資金パーティー開催事業費'),
        )
        self.assertEqual(ee.detect_expense_detail_page(son15_research), ('政治活動費', '調査研究費', '調査研究費'))
        self.assertEqual(ee.detect_expense_detail_page(son15_grant), ('政治活動費', '寄附・交付金', '寄附金'))
        self.assertIsNone(ee.detect_expense_detail_page(son17_asset))

    def test_parse_expense_detail_text_and_reconcile_all(self):
        son14_text = """
        (その14)
        (2) 経常経費（人件費を除く。）の内訳 項目別区分 4. 事務所費
        行番号 支出の目的 金額 年月日 支出を受けた者の氏名 支出を受けた者の住所 備考
        1 事務所賃料 100,000 R7/1/10 株式会社テストビル 東京都千代田区1-1-1
        2 〃 100,000 R7/2/10 株式会社テストビル 東京都千代田区1-1-1
        この頁の小計 200,000
        その他の支出 50,000
        合計 250,000
        """
        rows, oth, tot, last_p = ee.parse_expense_detail_text_page(
            son14_text, '経常経費', '事務所費', '事務所費'
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['purpose'], '事務所賃料')
        self.assertEqual(rows[1]['purpose'], '事務所賃料')
        self.assertEqual(rows[0]['payee_prefecture'], '東京都')
        self.assertEqual(oth, 50000)
        self.assertEqual(tot, 250000)
        self.assertEqual(last_p, '事務所賃料')

        son13_summary = {
            'categories': {
                '人件費': {'total': 300000, 'itemized': None, 'expense_group': '経常経費'},
                '光熱水費': {'total': 40000, 'itemized': None, 'expense_group': '経常経費'},
                '備品・消耗品費': {'total': 20000, 'itemized': None, 'expense_group': '経常経費'},
                '事務所費': {'total': 250000, 'itemized': None, 'expense_group': '経常経費'},
                '組織活動費': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
                '選挙関係費': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
                '機関紙誌の発行その他の事業費': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
                '調査研究費': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
                '寄附・交付金': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
                'その他の経費': {'total': 0, 'itemized': None, 'expense_group': '政治活動費'},
            },
            'keijo_subtotal': 610000,
            'seiji_subtotal': 0,
            'grand_total': 610000,
        }
        exp_sum, final_items = ee.reconcile_all_expenses(
            son13_summary,
            {'事務所費': rows},
            {'事務所費': oth},
            {'事務所費': tot},
        )
        self.assertEqual(exp_sum['expense_reconcile_status'], 'exact')
        self.assertEqual(exp_sum['extracted_total'], 610000)
        # 人件費(1) + 光熱水費(1) + 備品・消耗品費(1) + 事務所費(2明細 + 1その他) = 6件
        self.assertEqual(len(final_items), 6)
        agg_names = {r['payee_name'] for r in final_items if r['is_other_aggregate']}
        self.assertIn('人件費（明細記載対象外）', agg_names)
        self.assertIn('光熱水費（明細記載対象外）', agg_names)
        self.assertIn('その他の備品・消耗品費（明細記載基準未満）', agg_names)
        self.assertIn('その他の事務所費（明細記載基準未満）', agg_names)

    def test_parse_expense_detail_ocr_page_with_row_num_col(self):
        ocr_entry = {
            'img_w': 3510,
            'img_h': 2482,
            'text': '(その15)\n(3) 政治活動費の内訳 項目別区分 組織活動費',
            'words': [
                {'t': '行番号', 'x': 80, 'y': 380, 'w': 90, 'h': 35},
                {'t': '支出の目的', 'x': 220, 'y': 380, 'w': 300, 'h': 35},
                {'t': '金額', 'x': 800, 'y': 380, 'w': 150, 'h': 35},
                {'t': '年月日', 'x': 1250, 'y': 380, 'w': 150, 'h': 35},
                {'t': '支', 'x': 1600, 'y': 380, 'w': 35, 'h': 35},
                {'t': '氏名', 'x': 1800, 'y': 380, 'w': 90, 'h': 35},
                {'t': '支', 'x': 2400, 'y': 380, 'w': 35, 'h': 35},
                {'t': '住所', 'x': 2600, 'y': 380, 'w': 90, 'h': 35},
                {'t': '備考', 'x': 3150, 'y': 380, 'w': 120, 'h': 35},
                # row 1
                {'t': '1', 'x': 100, 'y': 500, 'w': 20, 'h': 35},
                {'t': '航空券代', 'x': 240, 'y': 500, 'w': 200, 'h': 35},
                {'t': '42,020', 'x': 900, 'y': 500, 'w': 150, 'h': 35},
                {'t': 'R7/4/30', 'x': 1260, 'y': 500, 'w': 160, 'h': 35},
                {'t': '全日本空輸株式会社', 'x': 1620, 'y': 500, 'w': 420, 'h': 35},
                {'t': '東京都港区東新橋1-5-2', 'x': 2420, 'y': 500, 'w': 450, 'h': 35},
                # footer
                {'t': 'その他の支出', 'x': 240, 'y': 2100, 'w': 260, 'h': 35},
                {'t': '10,000', 'x': 900, 'y': 2100, 'w': 150, 'h': 35},
            ],
        }
        rows, oth, tot, _ = ee.parse_expense_detail_ocr_page(
            ocr_entry, '政治活動費', '組織活動費', '組織活動費'
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['purpose'], '航空券代')
        self.assertEqual(rows[0]['amount'], 42020)
        self.assertEqual(rows[0]['payee_name'], '全日本空輸株式会社')
        self.assertEqual(rows[0]['transaction_date'], 'R7.4.30')
        self.assertEqual(oth, 10000)

    def test_detect_expense_detail_page_tilted_ocr_header_box(self):
        # 右上の項目別区分欄が y=0.13 と y=0.15 のヘッダ混在でも右欄優先で正しく判定できること
        ocr_entry_words = [
            {'t': '(', 'x': 420, 'y': 220, 'w': 20, 'h': 25},
            {'t': 'その15)', 'x': 440, 'y': 220, 'w': 100, 'h': 25},
            {'t': '1.組織活動費', 'x': 2730, 'y': 320, 'w': 260, 'h': 30},
            {'t': '(3)政治活動費の内訳', 'x': 450, 'y': 370, 'w': 350, 'h': 30},
            {'t': '項目別区分', 'x': 1610, 'y': 370, 'w': 240, 'h': 30},
        ]
        det = ee.detect_expense_detail_page(
            '(その15)\n1.組織活動費\n(3)政治活動費の内訳 項目別区分',
            words=ocr_entry_words,
            img_w=3510,
            img_h=2483,
        )
        self.assertEqual(det, ('政治活動費', '組織活動費', '組織活動費'))

    def test_parse_son13_all_summary_calibrated_left_amount_column(self):
        # 金額列が x=0.354 付近から始まり備考が x=0.539 以降にある様式で桁が分断されないこと
        words = [
            {'t': '項', 'x': 490, 'y': 566, 'w': 40, 'h': 30},
            {'t': '金', 'x': 1242, 'y': 566, 'w': 40, 'h': 30},
            {'t': '備', 'x': 2207, 'y': 514, 'w': 40, 'h': 30},
            {'t': '考', 'x': 2783, 'y': 514, 'w': 40, 'h': 30},
            {'t': '(3)', 'x': 354, 'y': 973, 'w': 40, 'h': 25},
            {'t': '備品消耗品費', 'x': 438, 'y': 973, 'w': 350, 'h': 25},
            {'t': '730', 'x': 1502, 'y': 973, 'w': 100, 'h': 25},
            {'t': '970', 'x': 1663, 'y': 973, 'w': 100, 'h': 25},
            {'t': '④', 'x': 354, 'y': 1060, 'w': 40, 'h': 25},
            {'t': '事所費', 'x': 438, 'y': 1060, 'w': 200, 'h': 25},
            {'t': '3868', 'x': 1425, 'y': 1060, 'w': 140, 'h': 25},
            {'t': '212', 'x': 1663, 'y': 1060, 'w': 100, 'h': 25},
            {'t': '合計', 'x': 420, 'y': 2294, 'w': 150, 'h': 25},
            {'t': '4599', 'x': 1428, 'y': 2294, 'w': 140, 'h': 25},
            {'t': '182', 'x': 1663, 'y': 2294, 'w': 100, 'h': 25},
        ]
        res = ee.parse_son13_all_summary('(その13)\n支出項目別金額の内訳', words=words, img_w=3510, img_h=2483)
        self.assertIsNotNone(res)
        self.assertEqual(res['categories']['備品・消耗品費']['total'], 730970)
        self.assertEqual(res['categories']['事務所費']['total'], 3868212)
        self.assertEqual(res['grand_total'], 4599182)

    def test_parse_expense_detail_ocr_page_missing_date_header_clamps_amount_end(self):
        # ヘッダに「年月日」が欠落しても、本文の R7/1/24 (x=0.44) から amount_end が自動クランプされること
        ocr_entry = {
            'img_w': 3510,
            'img_h': 2483,
            'text': '(その14)\n②経常経費(人件費を除く。)の内訳\n項目別区分 2.光熱水費',
            'words': [
                {'t': '行番号', 'x': 350, 'y': 470, 'w': 90, 'h': 30},
                {'t': '支出の目的', 'x': 590, 'y': 470, 'w': 280, 'h': 30},
                {'t': '金', 'x': 1120, 'y': 470, 'w': 40, 'h': 30},
                {'t': '支', 'x': 1750, 'y': 470, 'w': 35, 'h': 30},
                {'t': '氏名', 'x': 2100, 'y': 470, 'w': 80, 'h': 30},
                {'t': '支', 'x': 2320, 'y': 470, 'w': 35, 'h': 30},
                {'t': '住所', 'x': 2630, 'y': 470, 'w': 80, 'h': 30},
                # row 1: 金額 x=0.37..0.40, 日付 x=0.44..0.47
                {'t': '1', 'x': 386, 'y': 546, 'w': 20, 'h': 30},
                {'t': '電気料金', 'x': 491, 'y': 546, 'w': 180, 'h': 30},
                {'t': '19,321', 'x': 1298, 'y': 546, 'w': 140, 'h': 30},
                {'t': 'R7/1/24', 'x': 1544, 'y': 546, 'w': 120, 'h': 30},
                {'t': '大阪ガス株式会社', 'x': 1755, 'y': 546, 'w': 350, 'h': 30},
                {'t': '大阪府大阪市中央区平野町4-1-2', 'x': 2320, 'y': 546, 'w': 520, 'h': 30},
            ],
        }
        rows, _, _, _ = ee.parse_expense_detail_ocr_page(
            ocr_entry, '経常経費', '光熱水費', '光熱水費'
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['amount'], 19321)
        self.assertEqual(rows[0]['transaction_date'], 'R7.1.24')
        self.assertEqual(rows[0]['payee_name'], '大阪ガス株式会社')

    def test_extract_parenthesized_subcat_ignores_header_and_reconcile_uses_report_total(self):
        hdr_noise = "(その15) 1.組織活動費 支出を受けた者の住所(団体にあっては、主たる事務所の所在地)"
        self.assertEqual(
            ee.detect_expense_detail_page(hdr_noise + "\n項目別区分 組織活動費 支出の目的 金額"),
            ('政治活動費', '組織活動費', '組織活動費'),
        )
        # (その13) で grand_total が None でも report_total_expense と一致すれば exact になること
        exp_sum, items = ee.reconcile_all_expenses(
            None,
            {'事務所費': [{'expense_group': '経常経費', 'category': '事務所費', 'amount': 500000}]},
            {},
            {},
            report_total_expense=500000,
        )
        self.assertEqual(exp_sum['expense_reconcile_status'], 'exact')
        self.assertEqual(len(items), 1)

    def test_upsert_all_expenses_recipient_type_and_public_export(self):
        with tempfile.TemporaryDirectory() as tmpd:
            priv_db = os.path.join(tmpd, 'priv.db')
            pub_db = os.path.join(tmpd, 'pub.db')
            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                rid = pfdb.save_parsed_report(
                    conn,
                    pref_code='00',
                    fiscal_year='R7',
                    pdf_url='https://example.com/r7.pdf',
                    data={
                        'org_name': 'テスト政党支部',
                        'carry_over_prev': 0,
                        'income_current_year': 500000,
                        'total_income': 500000,
                        'total_expense': 500000,
                        'carry_over_next': 0,
                    },
                )
                items = [
                    {
                        'expense_group': '経常経費',
                        'category': '事務所費',
                        'sub_category': '事務所費',
                        'purpose': '宿泊代',
                        'payee_name': '帝国ホテル',
                        'payee_address': '東京都千代田区内幸町1-1-1',
                        'payee_prefecture': '東京都',
                        'is_other_aggregate': False,
                        'amount': 80000,
                        'transaction_date': 'R7.5.1',
                    },
                    {
                        'expense_group': '経常経費',
                        'category': '事務所費',
                        'sub_category': '事務所費',
                        'purpose': '家賃',
                        'payee_name': '山田太郎',
                        'payee_address': '福岡県久留米市1-1',
                        'payee_prefecture': '福岡県',
                        'is_other_aggregate': False,
                        'amount': 50000,
                        'transaction_date': 'R7.5.2',
                    },
                    {
                        'expense_group': '経常経費',
                        'category': '人件費',
                        'sub_category': '人件費',
                        'purpose': '人件費（明細記載対象外）',
                        'payee_name': '人件費（明細記載対象外）',
                        'payee_address': '',
                        'payee_prefecture': '',
                        'recipient_type': 'その他集約',
                        'is_other_aggregate': True,
                        'amount': 370000,
                        'transaction_date': '',
                    },
                ]
                inserted = pfdb.upsert_all_expenses(
                    conn,
                    rid,
                    {'expense_reconcile_status': 'exact'},
                    items,
                )
                self.assertEqual(inserted, 3)

                priv_rows = conn.execute(
                    'SELECT payee_name, recipient_type, expense_group FROM expense_details ORDER BY expense_id'
                ).fetchall()
                self.assertEqual(priv_rows[0]['recipient_type'], '法人その他の団体')
                self.assertEqual(priv_rows[1]['recipient_type'], '個人')
                self.assertEqual(priv_rows[2]['recipient_type'], 'その他集約')
                self.assertEqual(priv_rows[0]['expense_group'], '経常経費')

                flow_rows = conn.execute(
                    "SELECT expense_group, is_other_aggregate, amount FROM v_org_fund_flows WHERE flow_direction='expense'"
                ).fetchall()
                self.assertEqual(len(flow_rows), 3)
            finally:
                conn.close()

            pfdb.export_public_db(priv_db, pub_db)
            pub_conn = sqlite3.connect(pub_db)
            try:
                cols = {r[1] for r in pub_conn.execute('PRAGMA table_info(expense_details)').fetchall()}
                self.assertNotIn('payee_address', cols)
                self.assertIn('expense_group', cols)
                pub_rows = pub_conn.execute(
                    'SELECT payee_name, office_address, recipient_type FROM expense_details ORDER BY expense_id'
                ).fetchall()
                # 法人には office_address を出力、個人は空文字維持
                self.assertEqual(pub_rows[0][1], '東京都千代田区内幸町1-1-1')
                self.assertEqual(pub_rows[1][1], '')
            finally:
                pub_conn.close()


if __name__ == '__main__':
    unittest.main()
