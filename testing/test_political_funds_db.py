# -*- coding: utf-8 -*-
"""
test_political_funds_db.py - 政治資金収支報告書 SQLite DB スキーマ・インポート・明細管理単体テスト
"""

import csv
import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import political_funds_db as pfdb


class TestPoliticalFundsDb(unittest.TestCase):
    def test_schema_tables_views_and_foreign_key_cascade(self):
        with tempfile.TemporaryDirectory() as tmpd:
            db_path = os.path.join(tmpd, 'test.db')
            conn = pfdb.init_db(db_path)
            try:
                objs = {
                    (row['type'], row['name'])
                    for row in conn.execute("SELECT type, name FROM sqlite_master WHERE type IN ('table', 'view')")
                }
                expected_tables = [
                    'prefectures',
                    'source_urls',
                    'politicians',
                    'organizations',
                    'organization_politician_links',
                    'reports',
                    'income_details',
                    'expense_details',
                ]
                for t in expected_tables:
                    self.assertIn(('table', t), objs)
                self.assertIn(('view', 'v_politician_yearly_summary'), objs)
                self.assertIn(('view', 'v_organization_report_overview'), objs)

                self.assertEqual(pfdb.seed_prefectures(conn), 48)
                conn.execute(
                    "INSERT INTO politicians (diet_member_id, name, office_type, house, party, pref_code) VALUES ('999', 'テスト 太郎', '衆議院議員', '衆議院', '無所属', '13')"
                )
                rid = pfdb.save_parsed_report(
                    conn,
                    pref_code='13',
                    fiscal_year='R7',
                    pdf_url='https://example.com/r7.pdf',
                    diet_member_id='999',
                    data={
                        'org_name': 'テスト後援会',
                        'carry_over_prev': 1000,
                        'income_current_year': 5000,
                        'total_income': 6000,
                        'total_expense': 2000,
                        'carry_over_next': 4000,
                        'income_details': [
                            {'category': '個人寄附', 'payer_name': '支援者A', 'amount': 5000},
                        ],
                        'expense_details': [
                            {'category': '政治活動費', 'purpose': '印刷費', 'payee_name': '印刷所B', 'amount': 2000},
                        ],
                    },
                )
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM income_details WHERE report_id = ?', (rid,)).fetchone()[0], 1)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM expense_details WHERE report_id = ?', (rid,)).fetchone()[0], 1)

                # reports 削除時に ON DELETE CASCADE で明細が消えること
                with conn:
                    conn.execute('DELETE FROM reports WHERE report_id = ?', (rid,))
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM income_details').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM expense_details').fetchone()[0], 0)
            finally:
                conn.close()

    def test_sync_data_js_and_import_seijishikin_map_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpd:
            db_path = os.path.join(tmpd, 'giin_real.db')
            conn = pfdb.init_db(db_path)
            try:
                pfdb.seed_prefectures(conn)
                pol_cnt = pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)
                self.assertEqual(pol_cnt, 712)
                # 再実行しても冪等に 712 名維持
                pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM politicians').fetchone()[0], 712)

                res = pfdb.import_seijishikin_member_map(conn, pfdb.DEFAULT_MAP_JSON, fiscal_year='R6')
                self.assertEqual(res['organizations'], 672)
                self.assertEqual(res['links'], 441)
                self.assertEqual(res['reports'], 672)

                # 再実行しても重複しない
                pfdb.import_seijishikin_member_map(conn, pfdb.DEFAULT_MAP_JSON, fiscal_year='R6')
                stats = pfdb.get_db_stats(conn)
                self.assertEqual(stats['organizations'], 672)
                self.assertEqual(stats['organization_politician_links'], 441)
                self.assertEqual(stats['reports'], 672)
                self.assertEqual(stats['v_politician_yearly_summary'], 299)

                # 見坂茂範 (552) の複数団体合算値検証
                row_552 = conn.execute(
                    "SELECT org_count, sum_income_current_year, sum_total_expense FROM v_politician_yearly_summary WHERE diet_member_id = '552' AND fiscal_year = 'R6'"
                ).fetchone()
                self.assertIsNotNone(row_552)
                self.assertEqual(row_552['org_count'], 2)
                self.assertEqual(row_552['sum_income_current_year'], 227596344)
            finally:
                conn.close()

    def test_save_parsed_report_replaces_details_and_updates_summary(self):
        with tempfile.TemporaryDirectory() as tmpd:
            db_path = os.path.join(tmpd, 'details.db')
            conn = pfdb.init_db(db_path)
            try:
                pfdb.seed_prefectures(conn)
                pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)

                payload1 = {
                    'org_name': 'テスト政策研究会',
                    'representative_name': '逢沢 一郎',
                    'carry_over_prev': 100,
                    'income_current_year': 2000,
                    'total_income': 2100,
                    'total_expense': 500,
                    'carry_over_next': 1600,
                    'income_details': [
                        {'category': '個人寄附', 'payer_name': 'A氏', 'amount': 1000},
                        {'category': '個人寄附', 'payer_name': 'B氏', 'amount': 1000},
                    ],
                    'expense_details': [
                        {'category': '経常経費', 'purpose': '家賃', 'payee_name': '不動産C', 'amount': 500},
                    ],
                }
                rid = pfdb.save_parsed_report(conn, '00', 'R7', 'https://example.com/1.pdf', payload1, diet_member_id='001')
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM income_details WHERE report_id = ?', (rid,)).fetchone()[0], 2)

                # 再保存時は明細が増殖せず置換されること
                payload2 = dict(payload1, income_current_year=3000, total_income=3100, income_details=[
                    {'category': 'パーティー収入', 'payer_name': 'D社', 'amount': 3000},
                ])
                rid2 = pfdb.save_parsed_report(conn, '00', 'R7', 'https://example.com/1.pdf', payload2, diet_member_id='001')
                self.assertEqual(rid, rid2)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM income_details WHERE report_id = ?', (rid,)).fetchone()[0], 1)

                summ = conn.execute(
                    "SELECT sum_income_current_year FROM v_politician_yearly_summary WHERE diet_member_id = '001' AND fiscal_year = 'R7'"
                ).fetchone()
                self.assertEqual(summ['sum_income_current_year'], 3000)
            finally:
                conn.close()

    def test_import_r7_download_list_pending_records(self):
        with tempfile.TemporaryDirectory() as tmpd:
            csv_path = os.path.join(tmpd, 'r7.csv')
            with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
                w = csv.DictWriter(
                    f,
                    fieldnames=['データソース', '区分', '政治団体名/リンク名', 'ダウンロードURL', '保存ファイル名', '保存先パス', 'ダウンロード済みフラグ'],
                )
                w.writeheader()
                w.writerow({
                    'データソース': '北海道',
                    '区分': '政党の支部',
                    '政治団体名/リンク名': '〇〇党北海道第一支部 (PDF 200KB)',
                    'ダウンロードURL': 'https://example.com/h1.pdf',
                    '保存ファイル名': '2025_北海道_〇〇党北海道第一支部.pdf',
                    '保存先パス': r'D:\dev\Giin\Reports\2025\2025_北海道_〇〇党北海道第一支部.pdf',
                    'ダウンロード済みフラグ': '既ダウンロード',
                })
                w.writerow({
                    'データソース': '東京都',
                    '区分': '資金管理団体',
                    '政治団体名/リンク名': '東京未来の会（PDF形式：300KB）',
                    'ダウンロードURL': 'https://example.com/t1.pdf',
                    '保存ファイル名': '2025_東京都_東京未来の会.pdf',
                    '保存先パス': r'D:\dev\Giin\Reports\2025\2025_東京都_東京未来の会.pdf',
                    'ダウンロード済みフラグ': '既ダウンロード',
                })

            db_path = os.path.join(tmpd, 'r7_list.db')
            conn = pfdb.init_db(db_path)
            try:
                pfdb.seed_prefectures(conn)
                res = pfdb.import_r7_download_list(conn, csv_path, fiscal_year='R7')
                self.assertEqual(res['organizations_processed'], 2)
                self.assertEqual(res['reports_processed'], 2)
                rows = conn.execute(
                    "SELECT o.org_name, o.pref_code, r.fiscal_year, r.parse_status FROM organizations o JOIN reports r ON o.org_id = r.org_id ORDER BY o.pref_code"
                ).fetchall()
                self.assertEqual([(r['org_name'], r['pref_code'], r['fiscal_year'], r['parse_status']) for r in rows], [
                    ('〇〇党北海道第一支部', '01', 'R7', 'pending'),
                    ('東京未来の会', '13', 'R7', 'pending'),
                ])
            finally:
                conn.close()


if __name__ == '__main__':
    unittest.main()
