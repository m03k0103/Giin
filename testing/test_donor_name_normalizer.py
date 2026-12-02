# -*- coding: utf-8 -*-
"""
test_donor_name_normalizer.py - 寄附者（法人・政治団体）OCR 正規化 & 辞書名寄せ単体テスト
"""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import donor_name_normalizer as dnn
import political_funds_db as pfdb


class TestDonorNameNormalizer(unittest.TestCase):
    def test_katakana_and_corp_ocr_normalization_and_aliases(self):
        resolver = dnn.DonorDictionaryResolver(org_dict={}, alias_dict=dnn.load_donor_aliases())

        # ミレマックス表記揺れの統合
        for v in ('(ミー / レマックス', '(ミーーノレマックス', '(ミノレ , マックス'):
            self.assertEqual(resolver.resolve(v, '法人その他の団体'), '(株)ミレマックス')

        # エトーシン表記揺れの統合
        for v in (
            '(株)ェトーシ・ン ′',
            '(株)ェトーシ / ン・',
            "(株)ェトーシ ' ン -",
            '(株)ェト一シ / ン・',
        ):
            self.assertEqual(resolver.resolve(v, '法人その他の団体'), '(株)エトーシン')

        # ティーシージャパン表記揺れの統合
        for v in (
            '(株)ティーシ ~ ー冫ヤノ ヾ ン -',
            '(株)ティー・シ / 、一こ冫ヤ / ヾ ン',
            '(株)ティーシージャノ ヾ ン',
            '(株)ティーシーシ・ヤ / ヾ ン・',
        ):
            self.assertEqual(resolver.resolve(v, '法人その他の団体'), '(株)ティーシージャパン')

        # ECOSS / 士政治、車盟 / 囲み文字
        self.assertEqual(resolver.resolve('(株) EC()SS', '法人その他の団体'), '(株)ECOSS')
        self.assertEqual(resolver.resolve('膕トーワ工ンジニアリング', '法人その他の団体'), '(株)トーワエンジニアリング')
        self.assertEqual(resolver.resolve('士政治、車盟', '政治団体'), '士政治連盟')

    def test_political_org_dictionary_resolution_from_db(self):
        with tempfile.TemporaryDirectory() as tmpd:
            db_path = os.path.join(tmpd, 'org_dict.db')
            conn = pfdb.init_db(db_path, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                with conn:
                    conn.execute(
                        "INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('自由民主党熊本県第四選挙区支部', '00', '政党の支部')"
                    )
                    conn.execute(
                        "INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('自由民主党（１／１１）〔表紙等〕', '00', '政党')"
                    )
                org_dict = dnn.build_org_dictionary(conn)
                resolver = dnn.DonorDictionaryResolver(org_dict=org_dict, alias_dict={})
                self.assertEqual(
                    resolver.resolve('自山民主党熊本県第四選挙区支部', '政治団体'),
                    '自由民主党熊本県第四選挙区支部',
                )
                self.assertEqual(resolver.resolve('自由民主党', '政治団体'), '自由民主党')
            finally:
                conn.close()


if __name__ == '__main__':
    unittest.main()
