# -*- coding: utf-8 -*-
"""
test_extract_donors.py - 「(その7) 寄附の内訳」抽出パーサー単体テスト
"""

import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import extract_seijishikin_donors as exd


class TestExtractDonors(unittest.TestCase):
    def test_detect_donor_type_and_page_classifiers(self):
        self.assertEqual(exd.detect_donor_type('寄附者の区分 1.個人 住所 職業'), '個人')
        self.assertEqual(exd.detect_donor_type('寄附者の区分 2.法人その他の団体 代表者'), '法人その他の団体')
        self.assertEqual(exd.detect_donor_type('寄附者の区分 3.政治団体'), '政治団体')
        self.assertTrue(exd.is_son7_page_text('(その7)\n7 寄附の内訳\n寄附者の区分 1.個人'))
        self.assertTrue(exd.is_post_son7_page_text('(その13)\n3 支出項目別金額の内訳'))

    def test_parse_son7_text_page_and_stops_at_subtotal(self):
        txt = """
        （その7）
        (7) 寄附の内訳 寄附者の区分 1.個人
        1 阿部 信之 120,000 R6/11/13 北海道釧路市鳥取南6-1-8 会社役員
        2 山田 純一 100,000 R6/9/27 北海道札幌市厚別区1-2-3 医師
        3 異常 太郎 1510100101 R6/7/31 東京都渋谷区富ヶ谷1-14-9 会社役員
        この頁の小計 220,000
        合計 220,000
        """
        items, dtype = exd.parse_son7_text_page(txt)
        self.assertEqual(dtype, '個人')
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['payer_name'], '阿部信之')
        self.assertEqual(items[0]['amount'], 120000)
        self.assertEqual(items[0]['payer_address'], '北海道釧路市鳥取南6-1-8')
        self.assertEqual(items[0]['payer_occupation'], '会社役員')

    def test_parse_son7_ocr_page_merges_wrapped_address_and_excludes_garbled_total(self):
        w, h = 2400, 1700
        words = [
            # ヘッダー (y <= 0.19)
            {'t': '(その7)', 'x': 0.13 * w, 'y': 0.09 * h, 'w': 80, 'h': 24},
            {'t': '寄附の内訳', 'x': 0.15 * w, 'y': 0.14 * h, 'w': 120, 'h': 24},
            {'t': '3.政治団体', 'x': 0.83 * w, 'y': 0.14 * h, 'w': 120, 'h': 24},
            {'t': '氏名', 'x': 0.19 * w, 'y': 0.17 * h, 'w': 60, 'h': 20},
            {'t': '金額', 'x': 0.40 * w, 'y': 0.17 * h, 'w': 60, 'h': 20},
            {'t': '住所', 'x': 0.55 * w, 'y': 0.17 * h, 'w': 60, 'h': 20},
            {'t': '職業', 'x': 0.77 * w, 'y': 0.17 * h, 'w': 60, 'h': 20},
            # 行1 (2行折り返し住所 + 和文スペース分割氏名)
            {'t': '1', 'x': 0.095 * w, 'y': 0.218 * h, 'w': 15, 'h': 20},
            {'t': '陸', 'x': 0.130 * w, 'y': 0.218 * h, 'w': 20, 'h': 20},
            {'t': '山', 'x': 0.143 * w, 'y': 0.218 * h, 'w': 20, 'h': 20},
            {'t': '会', 'x': 0.156 * w, 'y': 0.218 * h, 'w': 20, 'h': 20},
            {'t': '1,000,000', 'x': 0.39 * w, 'y': 0.218 * h, 'w': 120, 'h': 20},
            {'t': 'R6/6/20', 'x': 0.49 * w, 'y': 0.218 * h, 'w': 90, 'h': 20},
            {'t': '東京都港区赤坂2-14-9', 'x': 0.55 * w, 'y': 0.208 * h, 'w': 220, 'h': 18},
            {'t': 'ライオンズ305', 'x': 0.55 * w, 'y': 0.228 * h, 'w': 160, 'h': 18},
            # 下端「合 計」の誤認識「ロ 計」
            {'t': 'この頁の小計', 'x': 0.16 * w, 'y': 0.82 * h, 'w': 120, 'h': 20},
            {'t': 'ロ', 'x': 0.16 * w, 'y': 0.88 * h, 'w': 20, 'h': 20},
            {'t': '計', 'x': 0.20 * w, 'y': 0.88 * h, 'w': 20, 'h': 20},
            {'t': '1,000,000', 'x': 0.39 * w, 'y': 0.88 * h, 'w': 120, 'h': 20},
        ]
        ocr_entry = {
            'text': '(その7) 寄附の内訳 寄附者の区分 3.政治団体',
            'words': words,
            'img_w': w,
            'img_h': h,
        }
        items, dtype = exd.parse_son7_ocr_page(ocr_entry)
        self.assertEqual(dtype, '政治団体')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['payer_name'], '陸山会')
        self.assertEqual(items[0]['amount'], 1000000)
        self.assertEqual(items[0]['payer_address'], '東京都港区赤坂2-14-9ライオンズ305')


if __name__ == '__main__':
    unittest.main()
