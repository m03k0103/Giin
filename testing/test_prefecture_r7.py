import json
import os
import sqlite3
import sys
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import extract_prefecture_r7 as ep
import political_funds_db as pfdb


SAMPLE_MEMBER_DB = {
    'members': [
        {
            'id': '001',
            'house': '衆議院',
            'official_name': '逢沢 一郎',
            'normalized_name': '逢沢一郎',
            'normalized_furigana': 'あいさわいちろう',
            'variant_names': [],
            'aliases': [],
        },
        {
            'id': '700',
            'house': '衆議院',
            'official_name': '遠藤 敬',
            'normalized_name': '遠藤敬',
            'normalized_furigana': 'えんどうたかし',
            'variant_names': [],
            'aliases': [],
        },
    ],
    'lookup_index': {
        '逢沢一郎': {'id': '001', 'house': '衆議院', 'official_name': '逢沢 一郎', 'match_type': 'official_name'},
        '逢沢一郎|衆議院': {'id': '001', 'house': '衆議院', 'official_name': '逢沢 一郎', 'match_type': 'official_name'},
        '遠藤敬': {'id': '700', 'house': '衆議院', 'official_name': '遠藤 敬', 'match_type': 'official_name'},
        '遠藤敬|衆議院': {'id': '700', 'house': '衆議院', 'official_name': '遠藤 敬', 'match_type': 'official_name'},
    },
}


class TestPrefectureR7(unittest.TestCase):
    def _create_dummy_pdf(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # msm.is_valid_existing_pdf 互換の最小ヘッダ + フッタ
        with open(path, 'wb') as f:
            f.write(b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n' + b'0' * 1024)

    def test_select_priority_targets_and_boundary_guard(self):
        with tempfile.TemporaryDirectory() as tmpd:
            priv_db = os.path.join(tmpd, 'priv.db')
            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)

                p_cat = os.path.join(tmpd, 'p_cat.pdf')
                p_org = os.path.join(tmpd, 'p_org.pdf')
                p_mixed = os.path.join(tmpd, 'p_mixed.pdf')
                p_false = os.path.join(tmpd, 'p_false.pdf')
                for p in (p_cat, p_org, p_mixed, p_false):
                    self._create_dummy_pdf(p)

                with conn:
                    rows = [
                        ('01', 'テスト支部', '国会議員関係政治団体', p_cat),
                        ('13', '逢沢一郎後援会', 'その他の政治団体', p_org),
                        ('05', '秋田一般支部', '全4区分（政党・国会議員・資金管理・その他）', p_mixed),
                        ('06', '遠藤敬知後援会', 'その他の政治団体', p_false),
                    ]
                    for idx, (pref, name, cat, lpath) in enumerate(rows, start=1):
                        cur = conn.execute(
                            'INSERT INTO organizations (org_name, org_category, pref_code) VALUES (?, ?, ?)',
                            (name, cat, pref),
                        )
                        oid = cur.lastrowid
                        conn.execute(
                            'INSERT INTO reports (org_id, fiscal_year, pdf_url, local_pdf_path, parse_status) VALUES (?, ?, ?, ?, ?)',
                            (oid, 'R7', f'https://example.com/{idx}.pdf', lpath, 'pending'),
                        )

                targets = ep.select_priority_targets(conn, SAMPLE_MEMBER_DB, include_mixed_category=False)
                names = [t['org_name'] for t in targets]
                self.assertIn('テスト支部', names)
                self.assertIn('逢沢一郎後援会', names)
                self.assertNotIn('秋田一般支部', names)
                self.assertNotIn('遠藤敬知後援会', names)

                targets_with_mixed = ep.select_priority_targets(conn, SAMPLE_MEMBER_DB, include_mixed_category=True)
                self.assertIn('秋田一般支部', [t['org_name'] for t in targets_with_mixed])
            finally:
                conn.close()

    def test_parse_page1_embedded_text_and_resolve_member(self):
        txt_diet = (
            '収支報告書 令和7年分\n'
            '1 政治団体の名称 逢沢一郎後援会\n'
            '3 代表者の氏名 (姓)山田 (名)太郎\n'
            '公職の候補者の氏名等 逢沢 一郎\n'
            '公職の種類 衆議院議員\n'
        )
        p1 = ep.parse_page1_embedded_text(txt_diet)
        mem, status = ep.resolve_prefecture_member(p1, '逢沢一郎後援会', '001', SAMPLE_MEMBER_DB)
        self.assertIsNotNone(mem)
        self.assertEqual(mem['id'], '001')
        self.assertTrue(status.startswith('matched_p1_candidate_'))

        # 公職の候補者が別人物（例: 地方候補）の場合は団体名ヒントにフォールバックしない
        txt_local = (
            '収支報告書\n'
            '1 政治団体の名称 遠藤敬知後援会\n'
            '公職の候補者の氏名等 遠藤 敬知\n'
            '公職の種類 県議会議員\n'
        )
        p1_local = ep.parse_page1_embedded_text(txt_local)
        mem_local, status_local = ep.resolve_prefecture_member(p1_local, '遠藤敬知後援会', None, SAMPLE_MEMBER_DB)
        self.assertIsNone(mem_local)
        self.assertEqual(status_local, 'unmatched_p1_candidate_not_diet_member')

    def test_parse_finance_embedded_text_exact(self):
        txt = (
            '(その2) 収支の状況\n'
            '1 収支の総括表\n'
            '収入総額 10,500,000\n'
            '(前年からの繰越額) 2,500,000\n'
            '(本年の収入額) 8,000,000\n'
            '支出総額 4,000,000\n'
            '翌年への繰越額 6,500,000\n'
        )
        fin = ep.parse_finance_embedded_text(txt)
        self.assertIsNotNone(fin)
        self.assertEqual(fin['verified'], 'exact')
        self.assertEqual(fin['income_total'], 10500000)
        self.assertEqual(fin['carried_over_next'], 6500000)

    def test_sync_prefecture_results_to_dbs_privacy(self):
        with tempfile.TemporaryDirectory() as tmpd:
            priv_db = os.path.join(tmpd, 'priv.db')
            pub_db = os.path.join(tmpd, 'pub.db')
            donors_js = os.path.join(tmpd, 'donors.js')

            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)
                with conn:
                    cur = conn.execute(
                        'INSERT INTO organizations (org_name, org_category, pref_code) VALUES (?, ?, ?)',
                        ('逢沢岡山後援会', '国会議員関係政治団体', '33'),
                    )
                    oid = cur.lastrowid
                    rcur = conn.execute(
                        'INSERT INTO reports (org_id, fiscal_year, pdf_url, local_pdf_path, parse_status) VALUES (?, ?, ?, ?, ?)',
                        (oid, 'R7', 'https://pref.okayama.jp/test.pdf', 'Reports/2025/test.pdf', 'pending'),
                    )
                    rid = rcur.lastrowid
            finally:
                conn.close()

            matched_items = [{
                'report_id': rid,
                'org_id': oid,
                'pref_code': '33',
                'org_name': '逢沢岡山後援会',
                'matched_member': {'id': '001', 'normalized_name': '逢沢一郎'},
                'match_status': 'matched_p1_candidate_official_name',
                'unique_org_key': f'33_{rid}_逢沢岡山後援会',
                'finance': {
                    'income_total': 1000000,
                    'carried_over_prev': 200000,
                    'income_current_year': 800000,
                    'expenditure_total': 300000,
                    'carried_over_next': 700000,
                    'verified': 'exact',
                    'page_used': 2,
                },
            }]
            donor_result = {
                'parsed_by_org': {
                    f'33_{rid}_逢沢岡山後援会': [{
                        'donor_type': '個人',
                        'payer_name': '岡山太郎',
                        'amount': 500000,
                        'transaction_date': 'R7/5/1',
                        'payer_address': '岡山県岡山市北区丸の内1-2-3',
                        'payer_occupation': '医師',
                    }]
                }
            }
            res = ep.sync_prefecture_results_to_dbs(
                matched_items,
                donor_result,
                private_db_path=priv_db,
                public_db_path=pub_db,
                donors_js_path=donors_js,
                export_outputs=True,
            )
            self.assertEqual(res['linked_orgs'], 1)
            self.assertEqual(res['verified_finance_reports'], 1)
            self.assertEqual(res['inserted_income_details'], 1)

            # 公開DBに詳細住所カラムが存在しないこと
            pconn = sqlite3.connect(pub_db)
            try:
                donor_cols = [c[1] for c in pconn.execute('PRAGMA table_info(donors)').fetchall()]
                self.assertNotIn('full_address', donor_cols)
                inc_cols = [c[1] for c in pconn.execute('PRAGMA table_info(income_details)').fetchall()]
                self.assertNotIn('payer_address', inc_cols)
            finally:
                pconn.close()

            with open(donors_js, 'r', encoding='utf-8') as f:
                js_text = f.read()
            payload = json.loads(js_text[js_text.index('{'):js_text.rindex('}') + 1])
            self.assertEqual(payload['available_years'], ['令和7年'])
            self.assertEqual(payload['donors'][0]['n'], '岡山太郎')
            self.assertEqual(payload['donors'][0]['p'], '岡山県')


if __name__ == '__main__':
    unittest.main()
