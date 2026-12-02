# -*- coding: utf-8 -*-
"""
test_classify_org_categories.py - 政治資金収支報告書 表紙「(その1)」区分判定 & マスタ更新単体テスト
"""

import os
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import classify_org_categories as coc
import political_funds_db as pfdb


class TestClassifyOrgCategories(unittest.TestCase):
    def test_classify_party_branch_with_missing_unchecked_symbol(self):
        # 神奈川県 公明党神奈川県本部パターン: 政党の支部だけ 'ロ' が欠落（他は 'ロ'）
        text = "(その1)\n政治団体の区分\n政党の支部\nロ 政治資金団体\nロ 政治資金規正法第18条の2第1項の規定による政治団体\nロ その他の政治団体"
        words = [
            {'t': '政党の支部', 'x': 300, 'y': 300, 'w': 200, 'h': 30},
            {'t': 'ロ', 'x': 250, 'y': 350, 'w': 25, 'h': 25},
            {'t': '政治資金団体', 'x': 300, 'y': 350, 'w': 200, 'h': 30},
            {'t': 'ロ', 'x': 250, 'y': 400, 'w': 25, 'h': 25},
            {'t': '政治資金規正法第18条の2第1項の規定による政治団体', 'x': 300, 'y': 400, 'w': 400, 'h': 30},
            {'t': 'ロ', 'x': 250, 'y': 450, 'w': 25, 'h': 25},
            {'t': 'その他の政治団体', 'x': 300, 'y': 450, 'w': 240, 'h': 30},
        ]
        self.assertEqual(coc.classify_cover_page(text, words=words, img_w=1800, img_h=2400), '政党の支部')

    def test_classify_art18_2_and_funding_org(self):
        t_art18 = "政治団体の区分\n□ 政党\n□ 政党の支部\n□ 政治資金団体\n☑ 政治資金規正法第18条の2第1項の規定による政治団体\n□ その他の政治団体"
        self.assertEqual(
            coc.classify_cover_page(t_art18),
            '政治資金規正法第18条の2第1項の規定による政治団体',
        )
        t_fund = "政治団体の区分\n□ 政党\n■ 政治資金団体\n□ その他の政治団体"
        self.assertEqual(coc.classify_cover_page(t_fund), '政治資金団体')

    def test_classify_fund_management_and_diet_related(self):
        t_mgr = "政治団体の区分\n■ その他の政治団体\n資金管理団体の指定の有無\n☑ 有 □ 無"
        self.assertEqual(coc.classify_cover_page(t_mgr), '資金管理団体')

        t_diet = "政治団体の区分\n回 その他の政治団体\n資金管理団体の指定の有無\n□ 有 ■ 無\n国会議員関係政治団体の区分\n■ 第1号に係る国会議員関係政治団体"
        self.assertEqual(coc.classify_cover_page(t_diet), '国会議員関係政治団体')

    def test_classify_other_political_org(self):
        t_other = "政治団体の区分\nロ 政党の支部\n回 その他の政治団体\n資金管理団体の指定の有無\nロ 有 ■ 無"
        self.assertEqual(coc.classify_cover_page(t_other), 'その他の政治団体')

    def test_update_organization_categories_db(self):
        with tempfile.TemporaryDirectory() as tmpd:
            db_path = os.path.join(tmpd, 'cat.db')
            conn = pfdb.init_db(db_path, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                with conn:
                    conn.execute("INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('団体A', '00', '旧区分')")
                    conn.execute("INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('団体B', '14', '旧区分')")
                rows = conn.execute('SELECT org_id FROM organizations ORDER BY org_id').fetchall()
                cnt = pfdb.update_organization_categories(conn, [
                    (rows[0][0], '国会議員関係政治団体'),
                    (rows[1][0], '政党の支部'),
                ])
                self.assertEqual(cnt, 2)
                cats = [r[0] for r in conn.execute('SELECT org_category FROM organizations ORDER BY org_id')]
                self.assertEqual(cats, ['国会議員関係政治団体', '政党の支部'])
            finally:
                conn.close()


if __name__ == '__main__':
    unittest.main()
