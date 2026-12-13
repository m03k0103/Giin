# -*- coding: utf-8 -*-
"""
testing/giin/test_member_name_db.py - 議員名寄せ辞書 (member_name_db) & SSoT 出力 summary.js 整合テスト
"""

import json
import os
import sys
import tempfile
import unittest

# Windows環境におけるコンソール文字化け対策
if sys.platform == 'win32':
    if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
        try:
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from giin import member_name_db


class TestMemberNameDb(unittest.TestCase):
    def test_variant_generation(self):
        variants = member_name_db.generate_variant_names('石﨑聖子')
        self.assertIn('石崎聖子', variants)
        variants2 = member_name_db.generate_variant_names('髙橋渡邊')
        self.assertIn('高橋渡辺', variants2)

    def test_non_destructive_alias_preserve(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_data_js = os.path.join(tmpdir, 'data.js')
            fake_db_path = os.path.join(tmpdir, 'member_name_db.json')
            payload = {
                'members': [
                    {'id': '999', 'house': '衆議院', 'name': 'テスト 太郎', 'furigana': 'てすと たろう'}
                ]
            }
            with open(fake_data_js, 'w', encoding='utf-8') as f:
                f.write('window.DIET_DATA = ' + json.dumps(payload, ensure_ascii=False) + ';\n')

            member_name_db.build_member_name_db(
                data_js_path=fake_data_js,
                db_path=fake_db_path,
                extra_aliases={'999': ['試験太郎']},
                preserve_existing=False,
            )
            # 再生成時に extra_aliases を渡さなくても既存の '試験太郎' が引き継がれること
            db2 = member_name_db.build_member_name_db(
                data_js_path=fake_data_js,
                db_path=fake_db_path,
                preserve_existing=True,
            )
            self.assertIn('試験太郎', db2['members'][0]['aliases'])
            hit = member_name_db.lookup_member('試験太郎', house='衆議院', db=db2)
            self.assertIsNotNone(hit)
            self.assertEqual(hit['id'], '999')

    def test_production_db_schema_and_lookups(self):
        db_path = os.path.join(ROOT_DIR, 'data', 'giin', 'member_name_db.json')
        self.assertTrue(os.path.exists(db_path), 'data/giin/member_name_db.json が存在しません')
        db = member_name_db.load_member_name_db(db_path)
        self.assertEqual(db['total_members'], 712)
        self.assertEqual(len(db['members']), 712)

        # 同姓同名（鬼木 誠）の議院解決
        hit_sh = member_name_db.lookup_member('鬼木 誠', house='衆議院', db=db)
        hit_sa = member_name_db.lookup_member('鬼木 誠', house='参議院', db=db)
        self.assertIsNotNone(hit_sh)
        self.assertIsNotNone(hit_sa)
        self.assertNotEqual(hit_sh['id'], hit_sa['id'])
        self.assertEqual(hit_sh['id'], '103')
        self.assertEqual(hit_sa['id'], '526')

        # 戸籍名 -> 通称名（石﨑聖子 -> 橋本聖子 635）
        hit_hashimoto = member_name_db.lookup_member('石﨑 聖子', house='参議院', db=db)
        self.assertIsNotNone(hit_hashimoto)
        self.assertEqual(hit_hashimoto['id'], '635')

        # 漢字入力で偶然別人のふりがなと一致する場合の誤マッチ抑制
        hit_ambig_furi = member_name_db.lookup_member('いとうたかえ', house='参議院', db=db)
        self.assertIsNone(hit_ambig_furi)


class TestGeneratedSummaryJsIntegrity(unittest.TestCase):
    """[DP] 基本DBからエクスポートされた seijishikin_summary.js のスキーマ・境界整合テスト"""

    def test_generated_summary_js_schema_and_http_urls(self):
        summary_js = os.path.join(ROOT_DIR, 'seijishikin_summary.js')
        self.assertTrue(os.path.exists(summary_js), 'seijishikin_summary.js が存在しません')

        with open(summary_js, 'r', encoding='utf-8') as f:
            js_text = f.read()
        self.assertTrue(js_text.startswith('window.SEIJISHIKIN_DATA ='))
        summary = json.loads(js_text.split('=', 1)[1].rstrip(';\r\n '))

        self.assertIn('default_year', summary)
        self.assertIn('available_years', summary)
        self.assertIn('years', summary)
        self.assertIn(summary['default_year'], summary['years'])
        self.assertEqual(summary['matched_member_count'], len(summary['by_member_id']))
        self.assertGreaterEqual(summary['matched_member_count'], 500)
        self.assertGreaterEqual(summary['matched_org_count'], 1000)

        members = member_name_db.load_diet_members(os.path.join(ROOT_DIR, 'data.js'))
        valid_ids = {str(m['id']) for m in members}

        # 議員ID 001 は総務省＋岡山県の複数団体を含むこと
        self.assertIn('001', summary['by_member_id'])
        self.assertGreaterEqual(summary['by_member_id']['001']['org_count'], 5)

        for mid, entry in summary['by_member_id'].items():
            self.assertIn(mid, valid_ids, f'存在しない diet_member_id={mid}')
            orgs = entry.get('orgs') or []
            self.assertEqual(entry['org_count'], len(orgs))
            self.assertEqual(entry['total_income'], sum(o['income'] for o in orgs))
            self.assertEqual(entry['total_expenditure'], sum(o['expenditure'] for o in orgs))
            for org in orgs:
                self.assertNotEqual(org.get('org_category'), '政党')
                url = org.get('source_url') or ''
                if url:
                    self.assertTrue(
                        url.startswith(('http://', 'https://')),
                        f'非HTTP URL 混入 ({mid} {org.get("org_name")}): {url}',
                    )


if __name__ == '__main__':
    unittest.main()
