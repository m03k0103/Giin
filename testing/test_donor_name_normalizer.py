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
import extract_seijishikin_donors as esd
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

    def test_canonicalize_context_unique_guard_and_overrides_and_highres(self):
        # 1) コンテキスト一意一致: 熊本県(43) × 税理士 × 士政治、車盟(個人誤分類) -> 熊本県税理士政治連盟(政治団体)
        resolver = dnn.DonorDictionaryResolver(
            org_dict={'熊本県税理士政治連盟': '熊本県税理士政治連盟'},
            alias_dict={},
            org_by_pref={
                '43': ['熊本県税理士政治連盟', '熊本県医師連盟'],
                '13': ['東京都税理士政治連盟', '東京地方税理士政治連盟'],
            },
            overrides={},
        )
        res_ok = dnn.canonicalize_donor(
            '士政治、車盟',
            donor_type='個人',
            recipient_org_name='税理士による木原稔後援会',
            recipient_pref_code='43',
            resolver=resolver,
        )
        self.assertEqual(res_ok['donor_type'], '政治団体')
        self.assertEqual(res_ok['donor_name'], '熊本県税理士政治連盟')
        self.assertEqual(res_ok['resolution_method'], 'context_unique')

        # 2) 候補が 2 件ある場合は推測補完しない（東京都13に2候補あり）
        res_ambig = dnn.canonicalize_donor(
            '士政治、車盟',
            donor_type='個人',
            recipient_org_name='税理士によるテスト後援会',
            recipient_pref_code='13',
            resolver=resolver,
        )
        self.assertEqual(res_ambig['donor_type'], '政治団体')
        self.assertEqual(res_ambig['donor_name'], '士政治連盟')
        self.assertNotEqual(res_ambig['resolution_method'], 'context_unique')

        # 3) donor_overrides.json の読み込みと適用
        ov_resolver = dnn.DonorDictionaryResolver(org_dict={}, alias_dict={}, overrides=dnn.load_donor_overrides())
        res_ov = ov_resolver.resolve_with_meta(
            '士政治、車盟',
            donor_type='個人',
            source_pdf_name='2025_熊本県_税理士による木原稔後援会.pdf',
        )
        self.assertEqual(res_ov['donor_name'], '熊本県税理士政治連盟')
        self.assertEqual(res_ov['resolution_method'], 'override')

        # 4) needs_highres_rescan 判定
        self.assertTrue(esd.needs_highres_rescan([{'payer_name': '士政治連盟', 'payer_address': '熊本県熊本市'}]))
        self.assertTrue(esd.needs_highres_rescan([
            {'payer_name': '田中太郎', 'payer_address': '花園町1-1'},
            {'payer_name': '佐藤花子', 'payer_address': '花園町1-2'},
            {'payer_name': '鈴木一郎', 'payer_address': '花園町1-3'},
            {'payer_name': '高橋次郎', 'payer_address': '東京都港区1-1'},
        ]))
        self.assertFalse(esd.needs_highres_rescan([{'payer_name': '日本医師連盟', 'payer_address': '東京都文京区'}]))

    def test_koritsu_garbled_kabu_and_similarity_clustering(self):
        """(株)槲ミーールマックス の誤字除去と住所類似度クラスタリング、および汎用名の異県マージ抑止"""
        self.assertEqual(
            dnn.normalize_org_or_corp_name('(株)槲ミーールマックス', '法人その他の団体'),
            '(株)ミーールマックス',
        )
        self.assertEqual(
            dnn.normalize_org_or_corp_name('(株)槲ミル - マックス', '法人その他の団体'),
            '(株)ミル - マックス',
        )

        import sqlite3
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        conn.executescript('''
            CREATE TABLE donors (
                donor_id INTEGER PRIMARY KEY,
                donor_key TEXT,
                donor_type TEXT,
                donor_name TEXT,
                full_address TEXT,
                prefecture TEXT,
                occupation_raw TEXT
            );
            CREATE TABLE income_details (
                income_id INTEGER PRIMARY KEY,
                donor_id INTEGER,
                payer_name TEXT,
                payer_prefecture TEXT
            );
            INSERT INTO donors VALUES
                (1, 'k1', '法人その他の団体', '(株)ミレマックス', '福岡県福岡中央区渡辺通2丁目7ー14', '福岡県', ''),
                (2, 'k2', '法人その他の団体', '(株)ミーールマックス', '區岡県岡中区渡辺通2丁目7-', '不明', ''),
                (10, 'p1', '政治団体', '政治連盟', '埼玉県さいたま市大宮区浅間町2丁目7番', '埼玉県', ''),
                (11, 'p2', '政治団体', '政治連盟', '日本税理士会館5階', '不明', ''),
                (12, 'p3', '政治団体', '政治連盟', '大阪府大阪市中央区谷町1-5-4', '大阪府', '');
            INSERT INTO income_details VALUES
                (101, 1, '(株)ミレマックス', '福岡県'),
                (102, 2, '(株)ミーールマックス', '不明'),
                (201, 10, '政治連盟', '埼玉県'),
                (202, 11, '政治連盟', '不明'),
                (203, 12, '政治連盟', '大阪府');
        ''')
        res = dnn.cluster_and_merge_donors_by_similarity(conn)
        self.assertGreaterEqual(res['clusters_merged'], 1)

        row_102 = conn.execute('SELECT donor_id, payer_name, payer_prefecture FROM income_details WHERE income_id=102').fetchone()
        self.assertEqual(row_102['donor_id'], 1)
        self.assertEqual(row_102['payer_name'], '(株)ミレマックス')
        self.assertEqual(row_102['payer_prefecture'], '福岡県')

        # 異なる都道府県の汎用名「政治連盟」は「不明」経由で推移的に統合されないこと
        prefs_seiji = conn.execute(
            'SELECT donor_id, payer_prefecture FROM income_details WHERE income_id IN (201, 203) ORDER BY income_id'
        ).fetchall()
        self.assertNotEqual(prefs_seiji[0]['donor_id'], prefs_seiji[1]['donor_id'])
        conn.close()


if __name__ == '__main__':
    unittest.main()
