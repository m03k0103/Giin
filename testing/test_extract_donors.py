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

    def test_is_garbled_scanner_text_and_dotted_amount_and_dedup(self):
        garbled = (
            "（その7)\n日本看護連盟 I I l I 21510 01010 R7/2/28 東京都渋谷区神宮前 5-8-2\n"
            "3 I I I I ' ' '\n4 （小計） I I I 7 I 5 I 0 01010"
        )
        self.assertTrue(exd.is_garbled_scanner_text(garbled))
        self.assertFalse(exd.is_garbled_scanner_text('（その7）\n1 陸山会 1,000,000 R7/6/20 東京都港区赤坂1-1-1'))

        # ドット枠 'ー' 連結金額の抽出と (小計) 行スキップ検証
        w, h = 2400, 1700
        words = [
            {'t': '(その7)', 'x': 0.08 * w, 'y': 0.06 * h, 'w': 80, 'h': 24},
            {'t': '寄附の内訳', 'x': 0.11 * w, 'y': 0.09 * h, 'w': 120, 'h': 24},
            {'t': '3.政治団体', 'x': 0.73 * w, 'y': 0.09 * h, 'w': 120, 'h': 24},
            {'t': '番号', 'x': 0.04 * w, 'y': 0.13 * h, 'w': 30, 'h': 20},
            {'t': '氏名', 'x': 0.13 * w, 'y': 0.13 * h, 'w': 60, 'h': 20},
            {'t': '金額', 'x': 0.43 * w, 'y': 0.13 * h, 'w': 60, 'h': 20},
            {'t': '年', 'x': 0.543 * w, 'y': 0.13 * h, 'w': 24, 'h': 20},
            {'t': '住所', 'x': 0.60 * w, 'y': 0.13 * h, 'w': 60, 'h': 20},
            # 行1: 1ー0ー00ー00 (= 100,000)
            {'t': '16', 'x': 0.04 * w, 'y': 0.23 * h, 'w': 20, 'h': 20},
            {'t': '静岡県看護連盟', 'x': 0.08 * w, 'y': 0.23 * h, 'w': 180, 'h': 20},
            {'t': '1ー0ー00ー00', 'x': 0.43 * w, 'y': 0.23 * h, 'w': 140, 'h': 20},
            {'t': 'R7/1/20', 'x': 0.545 * w, 'y': 0.23 * h, 'w': 80, 'h': 20},
            {'t': '静岡県静岡市1-1', 'x': 0.59 * w, 'y': 0.23 * h, 'w': 180, 'h': 20},
            # 行2: (小計) 行は金額があってもスキップ
            {'t': '18', 'x': 0.04 * w, 'y': 0.28 * h, 'w': 20, 'h': 20},
            {'t': '(小計)', 'x': 0.08 * w, 'y': 0.28 * h, 'w': 90, 'h': 20},
            {'t': '1ー5ー00ー00', 'x': 0.43 * w, 'y': 0.28 * h, 'w': 140, 'h': 20},
        ]
        items, dtype = exd.parse_son7_ocr_page({'text': '(その7) 寄附の内訳 3.政治団体', 'words': words, 'img_w': w, 'img_h': h})
        self.assertEqual(dtype, '政治団体')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['payer_name'], '静岡県看護連盟')
        self.assertEqual(items[0]['amount'], 100000)

        # 訂正差替ページの重複除去検証
        p_slashed = [
            {'payer_name': '自主党', 'amount': 5000000, 'transaction_date': 'R7/3/25'},
            {'payer_name': '自由党', 'amount': 10000000, 'transaction_date': 'R7/6/27'},
        ]
        p_clean = [
            {'payer_name': '自由民主党島根県支部連合会', 'amount': 5000000, 'transaction_date': 'R7/3/25'},
            {'payer_name': '自由民主党島根県支部連合会', 'amount': 10000000, 'transaction_date': 'R7/6/27'},
        ]
        deduped = exd.deduplicate_amended_son7_pages([p_slashed, p_clean])
        self.assertEqual(len(deduped), 2)
        self.assertEqual(deduped[0]['payer_name'], '自由民主党島根県支部連合会')

        # 同一金額・同日付の毎月引落でも寄附者名称が異なれば別ページとして両方保持する
        p_monthly_a = [
            {'payer_name': '横田盛廣', 'amount': 5000, 'transaction_date': 'R7.1.6'},
            {'payer_name': '横田盛廣', 'amount': 5000, 'transaction_date': 'R7.2.3'},
        ]
        p_monthly_b = [
            {'payer_name': '佐々木康', 'amount': 5000, 'transaction_date': 'R7.1.6'},
            {'payer_name': '佐々木康', 'amount': 5000, 'transaction_date': 'R7.2.3'},
        ]
        self.assertEqual(len(exd.deduplicate_amended_son7_pages([p_monthly_a, p_monthly_b])), 4)

    def test_calibrate_son7_todofuken_subheader_narrow_date(self):
        # 100100_0041.pdf (あきの公造後援会) パターン: 「都道府県、郡及び市区町村」サブヘッダありで date が左寄り
        w, h = 2400.0, 1700.0
        words = [
            {'t': '寄附者の氏名', 'x': 0.12 * w, 'y': 0.17 * h, 'w': 120, 'h': 20},
            {'t': '金額', 'x': 0.35 * w, 'y': 0.17 * h, 'w': 60, 'h': 20},
            {'t': '都', 'x': 0.485 * w, 'y': 0.201 * h, 'w': 18, 'h': 18},
            {'t': '道', 'x': 0.494 * w, 'y': 0.201 * h, 'w': 18, 'h': 18},
            {'t': '府', 'x': 0.502 * w, 'y': 0.201 * h, 'w': 18, 'h': 18},
            {'t': '県', 'x': 0.511 * w, 'y': 0.201 * h, 'w': 18, 'h': 18},
            {'t': '1', 'x': 0.10 * w, 'y': 0.23 * h, 'w': 15, 'h': 20},
            {'t': '秋山直樹', 'x': 0.125 * w, 'y': 0.23 * h, 'w': 90, 'h': 20},
            {'t': '100,000', 'x': 0.346 * w, 'y': 0.23 * h, 'w': 80, 'h': 20},
            {'t': 'R7/5/2', 'x': 0.409 * w, 'y': 0.23 * h, 'w': 60, 'h': 20},
            {'t': '福岡県北九州市戸畑区', 'x': 0.454 * w, 'y': 0.23 * h, 'w': 160, 'h': 20},
            {'t': '東大谷1-8-5', 'x': 0.620 * w, 'y': 0.23 * h, 'w': 100, 'h': 20},
            {'t': '会社社長', 'x': 0.786 * w, 'y': 0.23 * h, 'w': 80, 'h': 20},
        ]
        items, dtype = exd.parse_son7_ocr_page({'text': '(その7) 寄附の内訳 1.個人', 'words': words, 'img_w': w, 'img_h': h})
        self.assertEqual(dtype, '個人')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['payer_name'], '秋山直樹')
        self.assertEqual(items[0]['amount'], 100000)
        self.assertEqual(items[0]['transaction_date'], 'R7.5.2')
        self.assertEqual(items[0]['payer_address'], '福岡県北九州市戸畑区東大谷1-8-5')
        self.assertEqual(items[0]['payer_occupation'], '会社社長')

    def test_normalize_ocr_kaku_truncated_occ_and_org_type_inference(self):
        self.assertEqual(exd.normalize_donor_name_ocr('膕トーワエンジニアリング'), '(株)トーワエンジニアリング')
        self.assertEqual(exd.normalize_donor_name_ocr('飯古建設囿'), '飯古建設(有)')
        self.assertEqual(exd.normalize_donor_name_ocr('協和地建コンサルタント靨'), '協和地建コンサルタント(株)')
        self.assertEqual(exd.normalize_truncated_occupation('ート・アルバイト'), 'パート・アルバイト')
        self.assertEqual(exd.normalize_truncated_occupation('体職員'), '団体職員')
        self.assertEqual(exd.normalize_truncated_occupation('の他'), 'その他')
        self.assertEqual(exd.normalize_truncated_occupation('職'), '無職')
        self.assertEqual(exd.normalize_truncated_occupation('社役員'), '会社役員')
        self.assertEqual(exd.infer_donor_type_from_name('自由民主党熊本県第四選挙区支部', '個人'), '政治団体')
        self.assertEqual(exd.infer_donor_type_from_name('政治連盟', '個人'), '政治団体')
        self.assertEqual(exd.infer_donor_type_from_name('(株)トーワエンジニアリング', '個人'), '法人その他の団体')
        self.assertTrue(exd._is_noise_donor_name('3:00'))
        self.assertEqual(exd.normalize_son7_date('5/30福14岡'), '5.30')
        self.assertEqual(exd.normalize_son7_date('000R7/12'), 'R7.12')
        self.assertEqual(exd.normalize_son7_date('只6/11/29'), 'R6.11.29')
        self.assertEqual(exd.normalize_son7_date('0ー0ー0'), '')

        # 金額末尾 '000' の日付列はみ出し復元 ('600' + '000R7/12' -> 600000, 'R7.12')
        w, h = 2400.0, 1700.0
        words = [
            {'t': '1', 'x': 0.05 * w, 'y': 0.25 * h, 'w': 15, 'h': 20},
            {'t': 'テスト工業(株)', 'x': 0.13 * w, 'y': 0.25 * h, 'w': 120, 'h': 20},
            {'t': '600', 'x': 0.36 * w, 'y': 0.25 * h, 'w': 40, 'h': 20},
            {'t': '000R7/12', 'x': 0.48 * w, 'y': 0.25 * h, 'w': 90, 'h': 20},
            {'t': '東京都千代田区1-1', 'x': 0.58 * w, 'y': 0.25 * h, 'w': 150, 'h': 20},
        ]
        items, _ = exd.parse_son7_ocr_page({'text': '(その7) 2.法人その他の団体', 'words': words, 'img_w': w, 'img_h': h})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['amount'], 600000)
        self.assertEqual(items[0]['transaction_date'], 'R7.12')

    def test_calibrate_single_char_winrt_headers_and_todofuken_subheader_2045(self):
        """WinRT OCR 1文字トークン ('住','所','職','業') および y=0.2045 の '都','道','府','県' サブヘッダ校正"""
        # Case A: 101870_0010.pdf パターン ('都','道','府','県' が y=0.2045 にあり、住所に東京都港区と赤坂が分離)
        w, h = 2400.0, 1697.0
        words_a = [
            {'t': '寄', 'x': 0.16 * w, 'y': 0.148 * h, 'w': 15, 'h': 20},
            {'t': '金', 'x': 0.30 * w, 'y': 0.170 * h, 'w': 15, 'h': 20},
            {'t': '額', 'x': 0.37 * w, 'y': 0.170 * h, 'w': 15, 'h': 20},
            {'t': '年', 'x': 0.4125 * w, 'y': 0.170 * h, 'w': 15, 'h': 20},
            {'t': '住', 'x': 0.5358 * w, 'y': 0.175 * h, 'w': 15, 'h': 20},
            {'t': '所', 'x': 0.5437 * w, 'y': 0.175 * h, 'w': 15, 'h': 20},
            {'t': '都', 'x': 0.4904 * w, 'y': 0.2045 * h, 'w': 16, 'h': 18},
            {'t': '道', 'x': 0.4992 * w, 'y': 0.2039 * h, 'w': 16, 'h': 18},
            {'t': '府', 'x': 0.5075 * w, 'y': 0.2045 * h, 'w': 16, 'h': 18},
            {'t': '県', 'x': 0.5162 * w, 'y': 0.2045 * h, 'w': 16, 'h': 18},
            {'t': '1', 'x': 0.1104 * w, 'y': 0.235 * h, 'w': 12, 'h': 20},
            {'t': '田中渓', 'x': 0.135 * w, 'y': 0.234 * h, 'w': 60, 'h': 20},
            {'t': '1,500,000', 'x': 0.3375 * w, 'y': 0.232 * h, 'w': 140, 'h': 20},
            {'t': 'R7/6/6', 'x': 0.4175 * w, 'y': 0.234 * h, 'w': 70, 'h': 20},
            {'t': '東京都港区', 'x': 0.4604 * w, 'y': 0.232 * h, 'w': 95, 'h': 20},
            {'t': '赤坂7-6-45', 'x': 0.625 * w, 'y': 0.231 * h, 'w': 105, 'h': 20},
            {'t': '会社役員', 'x': 0.790 * w, 'y': 0.230 * h, 'w': 90, 'h': 20},
        ]
        items_a, _ = exd.parse_son7_ocr_page({'text': '(その7) 1.個人', 'words': words_a, 'img_w': w, 'img_h': h})
        self.assertEqual(len(items_a), 1)
        self.assertEqual(items_a[0]['payer_address'], '東京都港区赤坂7-6-45')
        self.assertEqual(items_a[0]['payer_occupation'], '会社役員')

        # Case B: 104580_0068.pdf パターン ('住'+'所' が 0.533, '職'+'業' が 0.745 にあり先頭文字が切れないこと)
        words_b = [
            {'t': '年', 'x': 0.471 * w, 'y': 0.172 * h, 'w': 15, 'h': 20},
            {'t': '住', 'x': 0.5329 * w, 'y': 0.165 * h, 'w': 15, 'h': 20},
            {'t': '所', 'x': 0.5433 * w, 'y': 0.165 * h, 'w': 15, 'h': 20},
            {'t': '職', 'x': 0.7454 * w, 'y': 0.169 * h, 'w': 15, 'h': 20},
            {'t': '業', 'x': 0.7554 * w, 'y': 0.169 * h, 'w': 15, 'h': 20},
            {'t': '1', 'x': 0.095 * w, 'y': 0.289 * h, 'w': 12, 'h': 20},
            {'t': '鹿沼昭彦', 'x': 0.125 * w, 'y': 0.289 * h, 'w': 80, 'h': 20},
            {'t': '10,000', 'x': 0.40 * w, 'y': 0.289 * h, 'w': 60, 'h': 20},
            {'t': 'R6/12/6', 'x': 0.475 * w, 'y': 0.289 * h, 'w': 70, 'h': 20},
            {'t': '神', 'x': 0.533 * w, 'y': 0.289 * h, 'w': 20, 'h': 20},
            {'t': '奈川県藤沢市片瀬山3-12-13', 'x': 0.545 * w, 'y': 0.289 * h, 'w': 360, 'h': 20},
            {'t': '会', 'x': 0.7438 * w, 'y': 0.290 * h, 'w': 20, 'h': 20},
            {'t': '社顧問', 'x': 0.7562 * w, 'y': 0.291 * h, 'w': 60, 'h': 20},
        ]
        items_b, _ = exd.parse_son7_ocr_page({'text': '(その7) 1.個人', 'words': words_b, 'img_w': w, 'img_h': h})
        self.assertEqual(len(items_b), 1)
        self.assertEqual(items_b[0]['payer_address'], '神奈川県藤沢市片瀬山3-12-13')
        self.assertEqual(items_b[0]['payer_occupation'], '会社顧問')


if __name__ == '__main__':
    unittest.main()
