# -*- coding: utf-8 -*-
"""
test_political_funds_db.py - 政治資金収支報告書 SQLite DB スキーマ・インポート・明細管理単体テスト
"""

import csv
import json
import os
import sqlite3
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
                    'parties',
                    'organization_party_links',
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

                with open(pfdb.DEFAULT_MAP_JSON, 'r', encoding='utf-8') as f:
                    map_payload = json.load(f)
                records = map_payload.get('records', [])
                meta = map_payload.get('metadata', {}) or {}
                fy_code = 'R7' if '7' in str(meta.get('fiscal_year', '')) else 'R6'
                expected_orgs = len(records)
                expected_links = sum(1 for r in records if r.get('diet_member_id'))
                expected_unique = len({r['diet_member_id'] for r in records if r.get('diet_member_id')})
                recs_001 = [r for r in records if r.get('diet_member_id') == '001']
                expected_001_inc = sum(int(((r.get('finance') or {}).get('income_current_year')) or 0) for r in recs_001)

                self.assertGreaterEqual(expected_orgs, 660)
                self.assertGreaterEqual(expected_links, 440)
                self.assertGreaterEqual(expected_unique, 290)

                res = pfdb.import_seijishikin_member_map(conn, pfdb.DEFAULT_MAP_JSON, fiscal_year=fy_code)
                self.assertEqual(res['organizations'], expected_orgs)
                self.assertEqual(res['links'], expected_links)
                self.assertEqual(res['reports'], expected_orgs)

                # 再実行しても重複しない
                pfdb.import_seijishikin_member_map(conn, pfdb.DEFAULT_MAP_JSON, fiscal_year=fy_code)
                stats = pfdb.get_db_stats(conn)
                self.assertEqual(stats['organizations'], expected_orgs)
                self.assertEqual(stats['organization_politician_links'], expected_links)
                self.assertEqual(stats['reports'], expected_orgs)
                self.assertEqual(stats['v_politician_yearly_summary'], expected_unique)

                # 逢沢一郎 (001) の複数団体合算値検証
                row_001 = conn.execute(
                    "SELECT org_count, sum_income_current_year, sum_total_expense FROM v_politician_yearly_summary WHERE diet_member_id = '001' AND fiscal_year = ?",
                    (fy_code,),
                ).fetchone()
                self.assertIsNotNone(row_001)
                self.assertEqual(row_001['org_count'], len(recs_001))
                self.assertEqual(row_001['sum_income_current_year'], expected_001_inc)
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

    def test_private_to_public_db_excludes_detailed_addresses_and_separates_homonyms(self):
        with tempfile.TemporaryDirectory() as tmpd:
            priv_db = os.path.join(tmpd, 'private.db')
            pub_db = os.path.join(tmpd, 'public.db')
            js_path = os.path.join(tmpd, 'donors.js')

            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                conn.execute(
                    "INSERT INTO politicians (diet_member_id, name, office_type, house, party, pref_code) VALUES ('001', '逢沢 一郎', '衆議院議員', '衆議院', '自民', '33')"
                )
                # 同姓同名・異なる詳細住所の2名の「田中 太郎」を登録（1名は2回寄附）
                pfdb.save_parsed_report(
                    conn,
                    pref_code='00',
                    fiscal_year='R6',
                    pdf_url='https://example.com/r6.pdf',
                    diet_member_id='001',
                    data={
                        'org_name': 'テスト政経会',
                        'carry_over_prev': 0,
                        'income_current_year': 400000,
                        'total_income': 400000,
                        'total_expense': 100000,
                        'carry_over_next': 300000,
                        'income_details': [
                            {'donor_type': '個人', 'payer_name': '田中太郎', 'payer_address': '東京都港区赤坂1-2-3マンションA', 'payer_occupation': '代表取締役', 'amount': 100000},
                            {'donor_type': '個人', 'payer_name': '田中太郎', 'payer_address': '東京都港区赤坂1-2-3マンションA', 'payer_occupation': '代表取締役', 'amount': 100000},
                            {'donor_type': '個人', 'payer_name': '田中太郎', 'payer_address': '大阪府大阪市北区梅田4-5-6', 'payer_occupation': '医師', 'amount': 200000},
                        ],
                        'expense_details': [
                            {'category': '政治活動費', 'payee_name': '業者X', 'payee_address': '東京都千代田区永田町9-9-9', 'amount': 100000},
                        ],
                    },
                )
            finally:
                conn.close()

            # 1) 非公開 DB には詳細住所が保持され、同姓同名は別 donor_key に分離されること
            c_priv = sqlite3.connect(priv_db)
            self.assertEqual(c_priv.execute('SELECT COUNT(*) FROM donors').fetchone()[0], 2)
            addrs = [r[0] for r in c_priv.execute('SELECT full_address FROM donors ORDER BY full_address')]
            self.assertEqual(addrs, ['大阪府大阪市北区梅田4-5-6', '東京都港区赤坂1-2-3マンションA'])
            c_priv.close()

            # 2) 公開 DB には詳細住所カラムが物理的に存在しないこと
            pfdb.export_public_db(priv_db, pub_db)
            c_pub = sqlite3.connect(pub_db)
            for tbl, forbidden in [('donors', 'full_address'), ('income_details', 'payer_address'), ('expense_details', 'payee_address')]:
                cols = [r[1] for r in c_pub.execute(f'PRAGMA table_info({tbl})')]
                self.assertNotIn(forbidden, cols)
            stats_row = c_pub.execute("SELECT unique_donors, total_amount, avg_amount_per_donor FROM v_politician_donor_stats WHERE diet_member_id='001'").fetchone()
            self.assertEqual(tuple(stats_row), (2, 400000, 200000.0))
            c_pub.close()

            # 3) seijishikin_donors.js に詳細住所が含まれないこと
            pfdb.export_donors_js(pub_db, js_path, fiscal_year='R6')
            with open(js_path, 'r', encoding='utf-8') as f:
                js_raw = f.read()
            self.assertNotIn('赤坂1-2-3', js_raw)
            self.assertNotIn('梅田4-5-6', js_raw)
            payload = json.loads(js_raw.split('=', 1)[1].rstrip(';\n '))
            self.assertEqual(payload['donor_count'], 2)
            self.assertEqual({d['p'] for d in payload['donors']}, {'東京都', '大阪府'})
            self.assertEqual({d['o'] for d in payload['donors']}, {'会社役員', '医師・医療'})

    def test_grant_reconciliation_and_org_fund_flows_and_public_export(self):
        with tempfile.TemporaryDirectory() as tmpd:
            priv_db = os.path.join(tmpd, 'private.db')
            pub_db = os.path.join(tmpd, 'public.db')
            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                # 寄附元団体と寄附先団体を事前登録
                with conn:
                    conn.execute(
                        "INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('日本看護連盟', '00', 'その他の政治団体')"
                    )
                    conn.execute(
                        "INSERT INTO organizations (org_name, pref_code, org_category) VALUES ('あべ俊子政策研究会', '00', '国会議員関係政治団体')"
                    )
                src_org_id = conn.execute("SELECT org_id FROM organizations WHERE org_name='日本看護連盟'").fetchone()[0]
                dst_org_id = conn.execute("SELECT org_id FROM organizations WHERE org_name='あべ俊子政策研究会'").fetchone()[0]
                with conn:
                    cur = conn.execute(
                        "INSERT INTO reports (org_id, fiscal_year, pdf_url) VALUES (?, 'R7', 'https://example.com/kango.pdf')",
                        (src_org_id,),
                    )
                    rid = cur.lastrowid

                lookup = pfdb.build_org_name_lookup(conn)
                cnt = pfdb.upsert_grant_expenses(
                    conn,
                    rid,
                    {
                        'grant_expense_total': 556769720,
                        'grant_expense_itemized_total': 540369720,
                        'grant_expense_other_total': 16400000,
                        'grant_reconcile_status': 'exact',
                    },
                    [
                        {
                            'amount': 540369720,
                            'is_other_aggregate': False,
                            'payee_name': 'あべ俊子政策研究会',
                            'payee_address': '東京都千代田区永田町2-2-1-514',
                            'payee_prefecture': '東京都',
                            'sub_category': '寄附金',
                            'purpose': '寄附金',
                            'transaction_date': 'R7.1.31',
                        },
                        {
                            'amount': 16400000,
                            'is_other_aggregate': True,
                            'payee_name': 'その他の寄附・交付金（明細記載基準未満）',
                            'payee_address': '',
                            'payee_prefecture': None,
                            'sub_category': '寄附・交付金',
                            'purpose': 'その他の寄附・交付金',
                            'transaction_date': '',
                            'recipient_type': 'その他集約',
                        },
                    ],
                    org_name_lookup=lookup,
                )
                self.assertEqual(cnt, 2)

                rec = conn.execute(
                    'SELECT grant_expense_total, detail_total_sum, grant_diff, grant_reconcile_status FROM v_grant_reconciliation WHERE report_id = ?',
                    (rid,),
                ).fetchone()
                self.assertEqual(tuple(rec), (556769720, 556769720, 0, 'exact'))

                flow = conn.execute(
                    "SELECT flow_direction, counterparty_name, counterparty_org_id, amount FROM v_org_fund_flows WHERE org_id = ? AND counterparty_type != 'その他集約'",
                    (src_org_id,),
                ).fetchone()
                self.assertEqual(tuple(flow), ('expense', 'あべ俊子政策研究会', dst_org_id, 540369720))
            finally:
                conn.close()

            pfdb.export_public_db(priv_db, pub_db)
            c_pub = sqlite3.connect(pub_db)
            try:
                cols = [r[1] for r in c_pub.execute('PRAGMA table_info(expense_details)')]
                self.assertNotIn('payee_address', cols)
                self.assertIn('recipient_org_id', cols)
                rec_pub = c_pub.execute(
                    'SELECT grant_diff, grant_reconcile_status FROM v_grant_reconciliation WHERE org_name = ?',
                    ('日本看護連盟',),
                ).fetchone()
                self.assertEqual(tuple(rec_pub), (0, 'exact'))
            finally:
                c_pub.close()

            csv_dir = os.path.join(tmpd, 'csv')
            csv_counts = pfdb.export_db_to_csv(pub_db, csv_dir, include_views=True)
            self.assertEqual(csv_counts['expense_details'], 2)
            self.assertTrue(os.path.exists(os.path.join(csv_dir, 'v_grant_reconciliation.csv')))
            with open(os.path.join(csv_dir, 'expense_details.csv'), 'r', encoding='utf-8-sig') as f:
                rows_csv = list(csv.reader(f))
                self.assertGreaterEqual(len(rows_csv), 4)
                self.assertNotIn('payee_address', rows_csv[0])
                self.assertIn('支出明細ID', rows_csv[1])
                rec_org_idx = rows_csv[0].index('recipient_org_id')
                other_agg_row = [r for r in rows_csv[2:] if 'その他の寄附' in ','.join(r)][0]
                self.assertEqual(other_agg_row[rec_org_idx], 'NULL')

    def test_public_db_numeric_and_date_integrity(self):
        if not os.path.exists(pfdb.DEFAULT_PUBLIC_DB_PATH):
            self.skipTest('public db not present')
        conn = sqlite3.connect(pfdb.DEFAULT_PUBLIC_DB_PATH)
        try:
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            report_cols = {
                r[1]
                for r in conn.execute("PRAGMA table_info(reports)").fetchall()
            }
            if 'income_lines' in tables and 'report_uid' in report_cols:
                # 新 SSoT 公開 DB スキーマ検証 (R7-only, unique_entity_id, 個人情報保護)
                r6_cnt = conn.execute(
                    "SELECT COUNT(*) FROM reports WHERE fiscal_year = 'R6'"
                ).fetchone()[0]
                self.assertEqual(r6_cnt, 0, f'SSoT public.db に R6 行が残存しています: {r6_cnt}')

                for col in (
                    'carry_over_prev', 'income_current_year', 'total_income',
                    'total_expense', 'carry_over_next', 'grant_expense_total',
                ):
                    bad = conn.execute(
                        f"SELECT report_uid, {col} FROM reports WHERE {col} IS NOT NULL AND typeof({col}) NOT IN ('integer', 'real')"
                    ).fetchall()
                    self.assertEqual(bad, [], f'reports.{col} に非数値が含まれています: {bad[:5]}')

                bad_inc_amt = conn.execute(
                    "SELECT line_uid, amount FROM income_lines WHERE typeof(amount) NOT IN ('integer', 'real') OR amount <= 0"
                ).fetchall()
                self.assertEqual(bad_inc_amt, [], f'income_lines.amount 不正: {bad_inc_amt[:5]}')

                bad_exp_amt = conn.execute(
                    "SELECT line_uid, amount FROM expense_lines WHERE typeof(amount) NOT IN ('integer', 'real') OR amount <= 0"
                ).fetchall()
                self.assertEqual(bad_exp_amt, [], f'expense_lines.amount 不正: {bad_exp_amt[:5]}')

                for tbl in ('income_lines', 'expense_lines'):
                    bad_dates = [
                        (r[0], r[1])
                        for r in conn.execute(
                            f"SELECT line_uid, transaction_date FROM {tbl} WHERE transaction_date IS NOT NULL AND transaction_date != ''"
                        )
                        if not pfdb.STRICT_DATE_RE.fullmatch(r[1])
                    ]
                    self.assertEqual(bad_dates, [], f'{tbl}.transaction_date に不正日付が含まれています: {bad_dates[:10]}')

                for tbl in ('organizations', 'org_politician_links', 'reports', 'income_lines', 'expense_lines'):
                    cols = [r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')]
                    self.assertIn('source_pdf_name', cols)
                    self.assertIn('org_source_pdf_name', cols)
                    filled = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE source_pdf_name IS NOT NULL AND source_pdf_name != ''").fetchone()[0]
                    self.assertGreater(filled, 0, f'{tbl}.source_pdf_name が空です')
                    filled_org = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE org_source_pdf_name IS NOT NULL AND org_source_pdf_name != ''").fetchone()[0]
                    self.assertGreater(filled_org, 0, f'{tbl}.org_source_pdf_name が空です')

                empty_inc = conn.execute(
                    "SELECT COUNT(*) FROM income_lines WHERE is_other_aggregate = 0 AND COALESCE(donor_unique_entity_id, '') = ''"
                ).fetchone()[0]
                self.assertEqual(empty_inc, 0)
                empty_exp = conn.execute(
                    "SELECT COUNT(*) FROM expense_lines WHERE is_other_aggregate = 0 AND COALESCE(payee_unique_entity_id, '') = ''"
                ).fetchone()[0]
                self.assertEqual(empty_exp, 0)

                for tbl in ('income_lines', 'expense_lines'):
                    t_cols = {r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')}
                    self.assertIn('office_address', t_cols)
                    for forbidden in ('full_address', 'payer_address', 'payee_address', 'private_address_key', 'donor_entity_id', 'payee_entity_id'):
                        self.assertNotIn(forbidden, t_cols)
                ent_cols = {r[1] for r in conn.execute('PRAGMA table_info(entities)')}
                for forbidden in ('full_address', 'payer_address', 'payee_address', 'private_address_key', 'entity_id'):
                    self.assertNotIn(forbidden, ent_cols)

                indiv_income_addr = conn.execute(
                    "SELECT COUNT(*) FROM income_lines WHERE donor_type='個人' AND COALESCE(office_address, '') != ''"
                ).fetchone()[0]
                self.assertEqual(indiv_income_addr, 0)
                indiv_expense_addr = conn.execute(
                    "SELECT COUNT(*) FROM expense_lines WHERE recipient_type='個人' AND COALESCE(office_address, '') != ''"
                ).fetchone()[0]
                self.assertEqual(indiv_expense_addr, 0)
                corp_income_addr = conn.execute(
                    "SELECT COUNT(*) FROM income_lines WHERE donor_type!='個人' AND COALESCE(office_address, '') != ''"
                ).fetchone()[0]
                self.assertGreater(corp_income_addr, 0)
                return

            # 1) 数値項目チェック (reports 収支・寄附交付金 & income_details.amount & expense_details.amount)
            for col in (
                'carry_over_prev', 'income_current_year', 'total_income',
                'total_expense', 'carry_over_next', 'grant_expense_total',
            ):
                bad = conn.execute(
                    f"SELECT report_id, {col} FROM reports WHERE {col} IS NOT NULL AND typeof({col}) NOT IN ('integer', 'real')"
                ).fetchall()
                self.assertEqual(bad, [], f'reports.{col} に非数値が含まれています: {bad[:5]}')

            bad_inc_amt = conn.execute(
                "SELECT income_id, amount FROM income_details WHERE typeof(amount) NOT IN ('integer', 'real') OR amount <= 0"
            ).fetchall()
            self.assertEqual(bad_inc_amt, [], f'income_details.amount 不正: {bad_inc_amt[:5]}')

            bad_exp_amt = conn.execute(
                "SELECT expense_id, amount FROM expense_details WHERE typeof(amount) NOT IN ('integer', 'real') OR amount <= 0"
            ).fetchall()
            self.assertEqual(bad_exp_amt, [], f'expense_details.amount 不正: {bad_exp_amt[:5]}')

            # 2) 日付項目チェック (空文字以外の transaction_date は厳格日付形式のみ許可)
            for tbl, id_col in (('income_details', 'income_id'), ('expense_details', 'expense_id')):
                bad_dates = [
                    (r[0], r[1])
                    for r in conn.execute(
                        f"SELECT {id_col}, transaction_date FROM {tbl} WHERE transaction_date IS NOT NULL AND transaction_date != ''"
                    )
                    if not pfdb.STRICT_DATE_RE.fullmatch(r[1])
                ]
                self.assertEqual(bad_dates, [], f'{tbl}.transaction_date に不正日付が含まれています: {bad_dates[:10]}')

            # 3) source_pdf_name / org_source_pdf_name カラム存在 & 充填チェック
            for tbl in ('organizations', 'organization_politician_links', 'reports', 'donors', 'income_details', 'expense_details'):
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')]
                self.assertIn('source_pdf_name', cols)
                self.assertIn('org_source_pdf_name', cols)
                filled = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE source_pdf_name IS NOT NULL AND source_pdf_name != ''").fetchone()[0]
                self.assertGreater(filled, 0, f'{tbl}.source_pdf_name が空です')
                filled_org = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE org_source_pdf_name IS NOT NULL AND org_source_pdf_name != ''").fetchone()[0]
                self.assertGreater(filled_org, 0, f'{tbl}.org_source_pdf_name が空です')

            # 4) 個人区分への団体名混入チェック
            bad_indiv = conn.execute(
                "SELECT donor_id, donor_name FROM donors WHERE donor_type='個人' AND (donor_name LIKE '%連盟' OR donor_name LIKE '%支部' OR donor_name LIKE '%株式会社%' OR donor_name LIKE '%有限会社%')"
            ).fetchall()
            self.assertEqual(bad_indiv, [], f'個人区分に団体名が混入しています: {bad_indiv[:5]}')

            # 5) org_* 元読み取りカラム存在チェック
            for tbl, col in (('donors', 'org_donor_name'), ('income_details', 'org_payer_name'), ('expense_details', 'org_payee_name')):
                t_cols = [r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')]
                self.assertIn(col, t_cols)

            # 6) office_address は法人・政治団体のみ格納され、個人には絶対に格納されないこと
            for tbl in ('donors', 'income_details', 'expense_details'):
                t_cols = [r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')]
                self.assertIn('office_address', t_cols)
            indiv_donor_addr = conn.execute(
                "SELECT COUNT(*) FROM donors WHERE donor_type='個人' AND COALESCE(office_address, '') != ''"
            ).fetchone()[0]
            self.assertEqual(indiv_donor_addr, 0)
            indiv_income_addr = conn.execute(
                "SELECT COUNT(*) FROM income_details WHERE donor_type='個人' AND COALESCE(office_address, '') != ''"
            ).fetchone()[0]
            self.assertEqual(indiv_income_addr, 0)
            indiv_expense_addr = conn.execute(
                "SELECT COUNT(*) FROM expense_details WHERE recipient_type='個人' AND COALESCE(office_address, '') != ''"
            ).fetchone()[0]
            self.assertEqual(indiv_expense_addr, 0)
            corp_income_addr = conn.execute(
                "SELECT COUNT(*) FROM income_details WHERE donor_type!='個人' AND COALESCE(office_address, '') != ''"
            ).fetchone()[0]
            self.assertGreater(corp_income_addr, 0)
        finally:
            conn.close()

    def test_sync_organization_party_links_and_manual_protection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, 'party_links.db')
            conn = pfdb.init_db(db_path, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
                conn.execute(
                    "INSERT INTO politicians (diet_member_id, name, office_type, house, party, pref_code) VALUES ('101', '山田花子', '衆議院議員', '衆議院', '立憲', '13')"
                )
                pid_pol = conn.execute("SELECT politician_id FROM politicians WHERE diet_member_id='101'").fetchone()[0]
                conn.execute("INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('自由民主党東京都第1支部', '政党の支部（自由民主党）', '13')")
                conn.execute("INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('国民政治協会', '政治資金団体', '00')")
                conn.execute("INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('山田花子後援会', '資金管理団体', '13')")
                conn.execute("INSERT INTO organizations (org_name, org_category, pref_code) VALUES ('無所属市民の会', 'その他の政治団体', '13')")
                oid_pol = conn.execute("SELECT org_id FROM organizations WHERE org_name='山田花子後援会'").fetchone()[0]
                conn.execute(
                    "INSERT INTO organization_politician_links (org_id, politician_id, fiscal_year) VALUES (?, ?, 'R7')",
                    (oid_pol, pid_pol),
                )

                res = pfdb.sync_organization_party_links(conn)
                self.assertEqual(res['org_category'], 1)
                self.assertEqual(res['org_name_match'], 1)
                self.assertEqual(res['total_links'], 2)

                links = {
                    r['org_name']: (r['party_name'], r['link_source'])
                    for r in conn.execute(
                        '''SELECT o.org_name, p.party_name, l.link_source
                           FROM organization_party_links l
                           JOIN organizations o ON o.org_id = l.org_id
                           JOIN parties p ON p.party_id = l.party_id'''
                    ).fetchall()
                }
                self.assertEqual(links['自由民主党東京都第1支部'], ('自民', 'org_category'))
                self.assertEqual(links['国民政治協会'], ('自民', 'org_name_match'))

                # v_organization_party_politician_links は重複なし・3種(org_party/org_politician/unlinked)を正しく返すこと
                v_rows = conn.execute('SELECT * FROM v_organization_party_politician_links').fetchall()
                self.assertEqual(len(v_rows), 4)
                by_name = {r['org_name']: r for r in v_rows}
                self.assertEqual(by_name['自由民主党東京都第1支部']['link_type'], 'org_party')
                self.assertIsNone(by_name['自由民主党東京都第1支部']['politician_id'])
                self.assertEqual(by_name['自由民主党東京都第1支部']['party_name'], '自民')
                self.assertEqual(by_name['山田花子後援会']['link_type'], 'org_politician')
                self.assertEqual(by_name['山田花子後援会']['party_name'], '立憲')
                self.assertEqual(by_name['山田花子後援会']['politician_name'], '山田花子')
                self.assertEqual(by_name['無所属市民の会']['link_type'], 'unlinked')
                self.assertEqual(by_name['無所属市民の会']['party_name'], '')
                self.assertEqual(by_name['無所属市民の会']['politician_name'], '')
            finally:
                conn.close()


if __name__ == '__main__':
    unittest.main()
