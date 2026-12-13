# -*- coding: utf-8 -*-
"""
testing/test_seijishikin.py - 政治資金収支報告書クローラー・名寄せDB・OCRマッパー単体・統合テスト
"""

import csv
import json
import os
import re
import subprocess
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

from giin import soumu_crawler as download_seijishikin
from giin import member_mapper as map_seijishikin_members
from giin import member_name_db


class TestDownloadSeijishikin(unittest.TestCase):
    def test_validate_delay_guard(self):
        with self.assertRaises(ValueError):
            download_seijishikin.validate_delay(0.34)
        with self.assertRaises(ValueError):
            download_seijishikin.validate_delay(0.0)
        with self.assertRaises(ValueError):
            download_seijishikin.validate_delay(None)
        self.assertAlmostEqual(download_seijishikin.validate_delay(0.35), 0.35)
        self.assertAlmostEqual(download_seijishikin.validate_delay(0.7), 0.7)

    def test_browser_headers_version_consistency(self):
        ua = download_seijishikin.DEFAULT_HEADERS['User-Agent']
        sec = download_seijishikin.DEFAULT_HEADERS['Sec-Ch-Ua']
        m_ua = re.search(r'Chrome/(\d+)\.', ua)
        self.assertIsNotNone(m_ua)
        major = m_ua.group(1)
        self.assertIn(f'"Chromium";v="{major}"', sec)
        self.assertIn(f'"Google Chrome";v="{major}"', sec)

    def test_parse_sg_index_html_with_rowspan(self):
        sample_html = """
        <html><body>
        <table><tr><td>外枠テーブル</td></tr></table>
        <table>
          <tr><td colspan="4">【あ】</td></tr>
          <tr>
            <td rowspan="2">逢沢　一郎</td>
            <td rowspan="2">衆議院議員</td>
            <td>自由主義研究会</td>
            <td><a href="../../contents/SS20251128/102260_0026.pdf">２</a></td>
          </tr>
          <tr>
            <td>東京逢友会</td>
            <td><a href="../../contents/SS20251128/103660_0013.pdf">２</a></td>
          </tr>
          <tr>
            <td>青木　愛</td>
            <td>参議院議員</td>
            <td>青木愛と羽ばたく会</td>
            <td><a href="../../contents/SS20251128/100030_0006.pdf">２</a></td>
          </tr>
        </table>
        </body></html>
        """
        # 実ページは団体名列に a リンクがある構造にも対応（tr 内で .pdf を探す）
        entries = download_seijishikin.parse_sg_index_html(sample_html)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]['index_candidate_name'], '逢沢 一郎')
        self.assertEqual(entries[0]['org_name'], '自由主義研究会')
        self.assertEqual(entries[0]['pdf_filename'], '102260_0026.pdf')
        self.assertEqual(entries[1]['index_candidate_name'], '逢沢 一郎')
        self.assertEqual(entries[1]['office_type'], '衆議院議員')
        self.assertEqual(entries[1]['org_name'], '東京逢友会')
        self.assertEqual(entries[2]['index_candidate_name'], '青木 愛')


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


class TestOcrParsingAndGitignore(unittest.TestCase):
    def test_parse_ocr_candidate_box_standard_and_multi_slot(self):
        words_a = [
            {'t': 'の', 'xc': 0.71, 'yc': 0.52},
            {'t': '氏', 'xc': 0.75, 'yc': 0.52},
            {'t': '名', 'xc': 0.79, 'yc': 0.52},
            {'t': '逢', 'xc': 0.81, 'yc': 0.521},
            {'t': '沢', 'xc': 0.83, 'yc': 0.521},
            {'t': '公', 'xc': 0.71, 'yc': 0.545},
            {'t': '職', 'xc': 0.73, 'yc': 0.545},
            {'t': 'の', 'xc': 0.75, 'yc': 0.545},
            {'t': '種', 'xc': 0.77, 'yc': 0.545},
            {'t': '類', 'xc': 0.79, 'yc': 0.545},
            {'t': '衆議院議員', 'xc': 0.84, 'yc': 0.545},
            # 2人目
            {'t': 'の', 'xc': 0.71, 'yc': 0.61},
            {'t': '氏名', 'xc': 0.74, 'yc': 0.61},
            {'t': '(2人目)', 'xc': 0.77, 'yc': 0.61},
            {'t': '山', 'xc': 0.81, 'yc': 0.61},
            {'t': '田', 'xc': 0.83, 'yc': 0.61},
            {'t': '太郎', 'xc': 0.90, 'yc': 0.61},
            {'t': '公職の種類', 'xc': 0.75, 'yc': 0.635},
            {'t': '参議院議員', 'xc': 0.84, 'yc': 0.635},
        ]
        words_c = [
            {'t': '逢', 'xc': 0.81, 'yc': 0.521},
            {'t': '沢', 'xc': 0.83, 'yc': 0.521},
            {'t': '一', 'xc': 0.90, 'yc': 0.521},
            {'t': '郎', 'xc': 0.92, 'yc': 0.521},
        ]
        res = map_seijishikin_members.parse_ocr_candidate_box(words_a, words_c)
        self.assertEqual(res['candidate_names'], ['逢沢一郎', '山田太郎'])
        self.assertEqual(res['office_types'], ['衆議院議員', '参議院議員'])

    def test_parse_ocr_candidate_box_below_label(self):
        words_a = [
            {'t': 'の', 'xc': 0.71, 'yc': 0.616},
            {'t': '氏名', 'xc': 0.75, 'yc': 0.616},
            {'t': '赤松', 'xc': 0.81, 'yc': 0.631},
            {'t': '健', 'xc': 0.84, 'yc': 0.631},
            {'t': '公職の種類', 'xc': 0.75, 'yc': 0.735},
            {'t': '参議院議員', 'xc': 0.84, 'yc': 0.735},
        ]
        res = map_seijishikin_members.parse_ocr_candidate_box(words_a)
        self.assertEqual(res['candidate_names'], ['赤松健'])
        self.assertEqual(res['office_types'], ['参議院議員'])

    def test_parse_ocr_candidate_box_right_shifted_and_split_labels(self):
        # 1. 右寄りラベル (名=0.818, 氏名=0.834〜, 2人目)=0.820) の分離検証
        words_right = [
            {'t': 'の', 'xc': 0.736, 'yc': 0.498},
            {'t': '氏', 'xc': 0.777, 'yc': 0.498},
            {'t': '名', 'xc': 0.818, 'yc': 0.498},
            {'t': '片', 'xc': 0.834, 'yc': 0.498},
            {'t': '山', 'xc': 0.845, 'yc': 0.498},
            {'t': '大', 'xc': 0.894, 'yc': 0.498},
            {'t': '介', 'xc': 0.905, 'yc': 0.498},
            {'t': '公職の種類', 'xc': 0.777, 'yc': 0.523},
            {'t': '参議院議員', 'xc': 0.850, 'yc': 0.523},
            {'t': 'の氏名(2人目', 'xc': 0.760, 'yc': 0.586},
            {'t': ')', 'xc': 0.820, 'yc': 0.586},
        ]
        res_r = map_seijishikin_members.parse_ocr_candidate_box(words_right)
        self.assertEqual(res_r['candidate_names'], ['片山大介'])
        self.assertEqual(res_r['office_types'], ['参議院議員'])

        # 2. 縦2行分割ラベル（「公職の候補」行に氏名、次行に「者の氏名」）
        words_split = [
            {'t': '公', 'xc': 0.683, 'yc': 0.659},
            {'t': '職の候補', 'xc': 0.720, 'yc': 0.659},
            {'t': '今井絵理子', 'xc': 0.810, 'yc': 0.659},
            {'t': '者の氏名', 'xc': 0.700, 'yc': 0.679},
            {'t': '公職の種類', 'xc': 0.710, 'yc': 0.718},
            {'t': '参議院議員', 'xc': 0.790, 'yc': 0.718},
        ]
        res_s = map_seijishikin_members.parse_ocr_candidate_box(words_split)
        self.assertEqual(res_s['candidate_names'], ['今井絵理子'])
        self.assertEqual(res_s['office_types'], ['参議院議員'])

        # 3. 上段ラベル（「公職の候補者の氏名」次行に値、「公職の種類」次行に種別）
        words_stacked = [
            {'t': '公職の候補者の氏名', 'xc': 0.810, 'yc': 0.580},
            {'t': '田', 'xc': 0.776, 'yc': 0.624},
            {'t': '村憲久', 'xc': 0.795, 'yc': 0.624},
            {'t': '公職の種類(現職・候補者の別)', 'xc': 0.820, 'yc': 0.672},
            {'t': '衆議院議員', 'xc': 0.790, 'yc': 0.722},
        ]
        res_st = map_seijishikin_members.parse_ocr_candidate_box(words_stacked)
        self.assertEqual(res_st['candidate_names'], ['田村憲久'])
        self.assertEqual(res_st['office_types'], ['衆議院議員'])

    def test_parse_ocr_candidate_box_hosha_label_ignored(self):
        words_hosha = [
            {'t': '公', 'xc': 0.732, 'yc': 0.589},
            {'t': '職', 'xc': 0.745, 'yc': 0.589},
            {'t': 'の', 'xc': 0.758, 'yc': 0.589},
            {'t': '候', 'xc': 0.770, 'yc': 0.589},
            {'t': '補', 'xc': 0.783, 'yc': 0.589},
            {'t': '者', 'xc': 0.795, 'yc': 0.589},
            {'t': 'の', 'xc': 0.735, 'yc': 0.613},
            {'t': '氏', 'xc': 0.765, 'yc': 0.613},
            {'t': '名', 'xc': 0.796, 'yc': 0.613},
            {'t': '山', 'xc': 0.821, 'yc': 0.627},
            {'t': '田', 'xc': 0.829, 'yc': 0.627},
            {'t': '太', 'xc': 0.845, 'yc': 0.627},
            {'t': '郎', 'xc': 0.853, 'yc': 0.627},
            {'t': '公職の種類', 'xc': 0.760, 'yc': 0.732},
            {'t': '参議院議員', 'xc': 0.840, 'yc': 0.732},
        ]
        res = map_seijishikin_members.parse_ocr_candidate_box(words_hosha)
        self.assertEqual(res['candidate_names'], ['山田太郎'])
        self.assertEqual(res['office_types'], ['参議院議員'])

    def test_resolve_member_match_override_and_alias(self):
        db = member_name_db.load_member_name_db(os.path.join(ROOT_DIR, 'data', 'giin', 'member_name_db.json'))
        # 1. PDF実体が一覧と異なる実在議員（103520_0055.pdf ケース: 津島淳 vs 辻元清美）
        ocr_st, _, hit, m_st = map_seijishikin_members.resolve_member_match(
            ['辻元清美'], ['参議院議員'], '津島 淳', '衆議院', db
        )
        self.assertEqual(m_st, 'matched_pdf_ocr_override')
        self.assertIsNotNone(hit)
        self.assertEqual(hit['id'], '611')

        # 2. PDFが通称名・一覧が戸籍名で同一議員に解決されるケース（川崎ひでと vs 川崎秀人）
        ocr_st2, _, hit2, m_st2 = map_seijishikin_members.resolve_member_match(
            ['川崎ひでと'], ['衆議院議員'], '川崎 秀人', '衆議院', db
        )
        self.assertEqual(ocr_st2, 'exact')
        self.assertIsNotNone(hit2)
        self.assertEqual(hit2['id'], '131')
        self.assertEqual(m_st2, 'matched_official_name')

    def test_verify_ocr_against_index(self):
        self.assertEqual(
            map_seijishikin_members.verify_ocr_against_index(['石﨑聖子'], '石崎　聖子')[0],
            'exact',
        )
        self.assertEqual(
            map_seijishikin_members.verify_ocr_against_index(['青木'], '青木　一彦')[0],
            'partial',
        )
        self.assertEqual(
            map_seijishikin_members.verify_ocr_against_index([], '逢沢　一郎')[0],
            'index_fallback',
        )

    def test_gitignore_excludes_downloaded_reports(self):
        proc = subprocess.run(
            ['git', '-C', ROOT_DIR, 'check-ignore', 'seijishikin_reports/SS20251128/pdfs/sample.pdf'],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, 'seijishikin_reports/ が .gitignore 対象になっていません')

        tracked = subprocess.run(
            ['git', '-C', ROOT_DIR, 'ls-files', 'seijishikin_reports'],
            capture_output=True,
            text=True,
        )
        self.assertEqual(tracked.stdout.strip(), '', 'seijishikin_reports 配下に Git 追跡中ファイルがあります')

    def test_incremental_cache_reuse_and_pending_skip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pdfs_dir = os.path.join(tmpdir, 'pdfs')
            os.makedirs(pdfs_dir, exist_ok=True)

            valid_pdf_path = os.path.join(pdfs_dir, '000001_0001.pdf')
            pdf_bytes = b'%PDF-1.4\n' + (b'0' * 150)
            with open(valid_pdf_path, 'wb') as f:
                f.write(pdf_bytes)

            index_meta = {
                'source_index_url': 'https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20251128/SG/index.html',
                'entries': [
                    {
                        'row_index': 1,
                        'index_candidate_name': '逢沢 一郎',
                        'office_type': '衆議院議員',
                        'org_name': '自由主義研究会',
                        'org_category': '２',
                        'source_url': 'https://example.com/1.pdf',
                        'pdf_filename': '000001_0001.pdf',
                    },
                    {
                        'row_index': 2,
                        'index_candidate_name': '青木 愛',
                        'office_type': '参議院議員',
                        'org_name': 'テスト会',
                        'org_category': '２',
                        'source_url': 'https://example.com/2.pdf',
                        'pdf_filename': '999999_9999.pdf',
                    },
                ],
            }
            with open(os.path.join(tmpdir, 'index_meta.json'), 'w', encoding='utf-8') as f:
                json.dump(index_meta, f, ensure_ascii=False)

            ocr_cache = {
                '000001_0001.pdf': {
                    'file_size': len(pdf_bytes),
                    'parsed': {
                        'candidate_names': ['逢沢一郎'],
                        'slots': [{'slot': 1, 'name': '逢沢一郎', 'office_type': '衆議院議員'}],
                        'office_types': ['衆議院議員'],
                        'raw_lines': [],
                    },
                }
            }
            with open(os.path.join(tmpdir, 'ocr_cache.json'), 'w', encoding='utf-8') as f:
                json.dump(ocr_cache, f, ensure_ascii=False)

            out_json = os.path.join(tmpdir, 'out.json')
            out_csv = os.path.join(tmpdir, 'out.csv')
            res = map_seijishikin_members.map_all_reports(
                reports_dir=tmpdir,
                db_path=os.path.join(ROOT_DIR, 'data', 'giin', 'member_name_db.json'),
                out_json=out_json,
                out_csv=out_csv,
                use_cache=True,
            )
            self.assertEqual(res['summary']['downloaded_valid_pdfs'], 1)
            self.assertEqual(res['summary']['pending_download_pdfs'], 1)
            self.assertEqual(res['summary']['ocr_cache_hits'], 1)
            self.assertEqual(res['summary']['ocr_newly_processed'], 0)
            self.assertEqual(res['records'][0]['diet_member_id'], '001')
            self.assertEqual(res['records'][0]['ocr_verified'], 'exact')
            self.assertEqual(res['records'][1]['pdf_status'], 'pending_download')
            self.assertIsNone(res['records'][1]['diet_member_id'])

    def test_generated_mapping_integrity_if_present(self):
        map_json = os.path.join(ROOT_DIR, 'data', 'giin', 'seijishikin_member_map.json')
        map_csv = os.path.join(ROOT_DIR, 'data', 'giin', 'seijishikin_member_map.csv')
        if not os.path.exists(map_json):
            self.skipTest('seijishikin_member_map.json 未生成のためスキップ')

        with open(map_json, 'r', encoding='utf-8') as f:
            obj = json.load(f)
        self.assertIn('source', obj)
        self.assertIn('公共データ利用規約', obj['source'].get('license', ''))
        self.assertIn('summary', obj)
        self.assertIn('downloaded_valid_pdfs', obj['summary'])
        self.assertIn('pending_download_pdfs', obj['summary'])
        self.assertEqual(obj['summary']['pending_download_pdfs'], 0, '未ダウンロードPDFが残っています')
        records = obj.get('records', [])
        self.assertGreater(len(records), 0)

        members = member_name_db.load_diet_members(os.path.join(ROOT_DIR, 'data.js'))
        valid_ids = {str(m['id']) for m in members}

        for r in records:
            self.assertIn('pdf_filename', r)
            self.assertIn('pdf_status', r)
            self.assertIn('index_candidate_name', r)
            self.assertIn('ocr_verified', r)
            mid = r.get('diet_member_id')
            if mid is not None:
                self.assertIn(mid, valid_ids, f'存在しない diet_member_id={mid}')

        self.assertTrue(os.path.exists(map_csv), 'seijishikin_member_map.csv が存在しません')
        with open(map_csv, 'r', encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), len(records))


class TestFinanceExtraction(unittest.TestCase):
    """extract_seijishikin_finance の数値パース・会計検算・統合データ生成テスト"""

    @classmethod
    def setUpClass(cls):
        from giin import finance_summary as finance_mod
        cls.fin = finance_mod

    def test_normalize_ocr_number_token(self):
        self.assertEqual(self.fin.normalize_ocr_number_token('12,345,678円'), 12345678)
        self.assertEqual(self.fin.normalize_ocr_number_token('¥ 7,500,000'), 7500000)
        self.assertEqual(self.fin.normalize_ocr_number_token('0'), 0)
        # 桁区切りカンマ不正や非数値ノイズを拒否すること
        self.assertIsNone(self.fin.normalize_ocr_number_token('12,34'))
        self.assertIsNone(self.fin.normalize_ocr_number_token('第1行'))

    def test_parse_strip_ocr_words_and_blank_guard(self):
        meta = {
            'row_y_ranges': [(0, 45), (50, 95), (100, 145), (150, 195), (200, 245)],
            'blank_flags': [False, False, False, False, False],
        }
        words = [
            {'t': '36,806,258円', 'x': 120, 'y': 15, 'w': 90, 'h': 18},
            {'t': '29,306,258円', 'x': 120, 'y': 65, 'w': 90, 'h': 18},
            {'t': '7,500,000円', 'x': 120, 'y': 115, 'w': 80, 'h': 18},
            {'t': '10,014,750円', 'x': 120, 'y': 165, 'w': 90, 'h': 18},
            {'t': '26,791,508円', 'x': 120, 'y': 215, 'w': 90, 'h': 18},
        ]
        values, _ = self.fin.parse_strip_ocr_words(words, meta)
        self.assertEqual(values, [36806258, 29306258, 7500000, 10014750, 26791508])

        # 全行空白判定時は偽0を作らず None を返すこと
        blank_meta = {
            'row_y_ranges': meta['row_y_ranges'],
            'blank_flags': [True, True, True, True, True],
        }
        blank_vals, _ = self.fin.parse_strip_ocr_words([], blank_meta)
        self.assertEqual(blank_vals, [None, None, None, None, None])

    def test_verify_and_finalize_finance_identities(self):
        exact = self.fin.verify_and_finalize_finance([36806258, 29306258, 7500000, 10014750, 26791508])
        self.assertEqual(exact['verified'], 'exact')
        self.assertEqual(exact['income_current_year'], 7500000)
        self.assertEqual(exact['expenditure_total'], 10014750)

        zero_inf = self.fin.verify_and_finalize_finance([1000, 1000, None, 400, 600])
        self.assertEqual(zero_inf['verified'], 'exact_zero_inferred')
        self.assertEqual(zero_inf['income_current_year'], 0)

        # 非ゼロ逆算や all-0 4/5 推論は偽数値混入防止のため partial となること
        nonzero_partial = self.fin.verify_and_finalize_finance([1000, 400, None, 500, 500])
        self.assertEqual(nonzero_partial['verified'], 'partial')
        all_zero_partial = self.fin.verify_and_finalize_finance([0, 0, None, 0, 0])
        self.assertEqual(all_zero_partial['verified'], 'partial')

        # 空白行が3行以上の場合は all-0 偽確定を禁止すること
        guarded = self.fin.verify_and_finalize_finance([0, 0, 0, 0, 0], [True, True, True, False, False])
        self.assertEqual(guarded['verified'], 'unverified')

    def test_combine_variant_candidates(self):
        combined = self.fin.combine_variant_candidates([
            [1000, None, 600, 500, 500],
            [1000, 400, None, 500, None],
        ])
        self.assertIsNotNone(combined)
        self.assertEqual(combined['verified'], 'exact_cross_variant')
        self.assertEqual(combined['income_current_year'], 600)
        self.assertEqual(combined['expenditure_total'], 500)

    def test_verified_finance_overrides_identities(self):
        for fname, rec in self.fin.VERIFIED_FINANCE_OVERRIDES.items():
            with self.subTest(pdf=fname):
                self.assertEqual(rec['verified'], 'manual_verified')
                self.assertEqual(
                    rec['income_total'],
                    rec['carried_over_prev'] + rec['income_current_year'],
                )
                self.assertEqual(
                    rec['income_total'] - rec['expenditure_total'],
                    rec['carried_over_next'],
                )

    def test_build_seijishikin_summary_payload_aggregates_multi_orgs(self):
        records = [
            {
                'match_status': 'matched',
                'diet_member_id': '999',
                'org_name': 'テスト政経会',
                'pdf_filename': 'a.pdf',
                'source_url': 'https://example.com/a.pdf',
                'finance': {
                    'income_current_year': 7500000,
                    'expenditure_total': 10014750,
                    'verified': 'exact',
                },
            },
            {
                'match_status': 'matched',
                'diet_member_id': '999',
                'org_name': 'テスト後援会',
                'pdf_filename': 'b.pdf',
                'source_url': 'https://example.com/b.pdf',
                'finance': {
                    'income_current_year': 2500000,
                    'expenditure_total': 1000000,
                    'verified': 'exact',
                },
            },
        ]
        payload = self.fin.build_seijishikin_summary_payload(records)
        self.assertEqual(payload['matched_member_count'], 1)
        self.assertEqual(payload['matched_org_count'], 2)
        member_entry = payload['by_member_id']['999']
        self.assertEqual(member_entry['total_income'], 10000000)
        self.assertEqual(member_entry['total_expenditure'], 11014750)
        self.assertEqual(member_entry['org_count'], 2)

    def test_generated_finance_summary_integrity_if_present(self):
        import json
        root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        map_json = os.path.join(root_dir, 'data', 'giin', 'seijishikin_member_map.json')
        summary_js = os.path.join(root_dir, 'seijishikin_summary.js')
        if not (os.path.exists(map_json) and os.path.exists(summary_js)):
            self.skipTest('生成済みの収支データファイルが存在しないためスキップ')

        with open(map_json, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        allowed = {'exact', 'exact_zero_inferred', 'exact_cross_variant', 'manual_verified'}
        matched_recs = [
            r for r in payload.get('records', [])
            if r.get('diet_member_id') or any(
                m.get('diet_member_id') for m in (r.get('additional_matched_members') or [])
            )
        ]
        self.assertGreater(len(matched_recs), 400)
        for rec in matched_recs:
            fin = rec.get('finance') or {}
            self.assertIn(fin.get('verified'), allowed, f"{rec.get('pdf_filename')} の検算ステータスが不正です")
            self.assertIsInstance(fin.get('income_current_year'), int)
            self.assertIsInstance(fin.get('expenditure_total'), int)

        with open(summary_js, 'r', encoding='utf-8') as f:
            js_text = f.read()
        self.assertTrue(js_text.startswith('window.SEIJISHIKIN_DATA ='))
        summary = json.loads(js_text.split('=', 1)[1].rstrip(';\r\n '))
        self.assertEqual(summary['matched_member_count'], len(summary['by_member_id']))
        self.assertIn('001', summary['by_member_id'])
        self.assertGreaterEqual(summary['by_member_id']['001']['org_count'], 2)
        self.assertIn('available_years', summary)
        self.assertIn('years', summary)
        self.assertIn(summary['default_year'], summary['years'])

    def test_extract_release_id_and_fiscal_year_helpers(self):
        from giin.soumu_crawler import extract_release_id_from_url
        self.assertEqual(
            extract_release_id_from_url('https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20251128/SG/index.html'),
            'SS20251128',
        )
        self.assertEqual(
            extract_release_id_from_url('https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html'),
            'SS20261127',
        )
        with self.assertRaises(ValueError):
            extract_release_id_from_url('https://www.soumu.go.jp/senkyo/index.html')

        self.assertEqual(self.fin.fiscal_year_to_short_label('令和6年'), 'R6')
        self.assertEqual(self.fin.fiscal_year_to_short_label('令和7年'), 'R7')
        self.assertEqual(self.fin.fiscal_year_to_short_label('令和元年'), 'R1')
        ordered = sorted(['令和6年', '令和7年', '令和元年'], key=self.fin.fiscal_year_sort_key, reverse=True)
        self.assertEqual(ordered, ['令和7年', '令和6年', '令和元年'])

    def test_load_verified_overrides_and_production_file(self):
        import json
        import tempfile
        root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        prod_ov = os.path.join(root_dir, 'seijishikin_overrides', 'SS20251128.json')
        self.assertTrue(os.path.exists(prod_ov), 'seijishikin_overrides/SS20251128.json が存在しません')
        loaded_prod = self.fin.load_verified_overrides(prod_ov)
        self.assertEqual(len(loaded_prod), 138)

        self.assertEqual(self.fin.load_verified_overrides(os.path.join(root_dir, 'nonexistent_xyz.json')), {})

        with tempfile.TemporaryDirectory() as tmpd:
            bad_path = os.path.join(tmpd, 'bad.json')
            with open(bad_path, 'w', encoding='utf-8') as f:
                json.dump({'bad.pdf': {
                    'income_total': 1000, 'carried_over_prev': 100, 'income_current_year': 200,
                    'expenditure_total': 100, 'carried_over_next': 900, 'page_used': 2, 'note': 'bad',
                }}, f)
            with self.assertRaises(AssertionError):
                self.fin.load_verified_overrides(bad_path)

    def test_merge_multi_year_summary_payload_preserves_past_year(self):
        y6 = self.fin.build_seijishikin_summary_payload(
            [{
                'diet_member_id': '001',
                'org_name': 'テストR6会',
                'pdf_filename': 'r6.pdf',
                'source_url': 'https://example.com/SS20251128/r6.pdf',
                'finance': {'income_current_year': 1000, 'expenditure_total': 500, 'verified': 'exact'},
            }],
            fiscal_year='令和6年',
            release_id='SS20251128',
        )
        y7 = self.fin.build_seijishikin_summary_payload(
            [{
                'diet_member_id': '001',
                'org_name': 'テストR7会',
                'pdf_filename': 'r7.pdf',
                'source_url': 'https://example.com/SS20261127/r7.pdf',
                'finance': {'income_current_year': 2200, 'expenditure_total': 900, 'verified': 'exact'},
            }],
            fiscal_year='令和7年',
            release_id='SS20261127',
        )
        merged_1 = self.fin.merge_multi_year_summary_payload(None, y6)
        merged_2 = self.fin.merge_multi_year_summary_payload(merged_1, y7)

        self.assertEqual(merged_2['default_year'], '令和7年')
        self.assertEqual(merged_2['available_years'], ['令和7年', '令和6年'])
        self.assertEqual(merged_2['short_label'], 'R7')
        self.assertEqual(merged_2['by_member_id']['001']['total_income'], 2200)
        self.assertEqual(merged_2['years']['令和6年']['by_member_id']['001']['total_income'], 1000)

    def test_export_unverified_review_bundle(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmpd:
            bundle = self.fin.export_unverified_review_bundle(
                [{
                    'pdf_filename': 'dummy.pdf',
                    'org_name': '確認テスト団体',
                    'status': 'partial',
                    'page_used': 2,
                    'raw_texts': ['100', '[blank]'],
                }],
                tmpd,
            )
            self.assertIsNotNone(bundle)
            self.assertTrue(os.path.exists(bundle['json_path']))
            with open(bundle['json_path'], 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.assertEqual(data['count'], 1)
            self.assertEqual(data['items'][0]['pdf_filename'], 'dummy.pdf')


if __name__ == '__main__':
    unittest.main()
