# -*- coding: utf-8 -*-
"""
test_r7_pipeline.py - 令和7年分（2025）全国政治資金収支報告書 収集・監査・ダウンローダー単体テスト
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from bs4 import BeautifulSoup

import audit_existing_reports as aud
import build_r7_download_list as bld
import download_r7_reports as dlr
import download_seijishikin as dls


class TestBuildR7DownloadList(unittest.TestCase):
    def test_parse_rule(self):
        mode, params = bld.parse_rule('HOP1 | prefix:/r7/ | area:main | exclude_url:a.html,b.html')
        self.assertEqual(mode, 'HOP1')
        self.assertEqual(params['prefix'], '/r7/')
        self.assertEqual(params['area'], 'main')
        self.assertEqual(params['exclude_url'], 'a.html,b.html')

        self.assertEqual(bld.parse_rule('DIRECT')[0], 'DIRECT')
        self.assertEqual(bld.parse_rule('KVIEWER')[0], 'KVIEWER')

    def test_is_valid_report_pdf_filters_noise_and_past_years(self):
        self.assertTrue(bld.is_valid_report_pdf('自由民主党宮城県支部', 'https://example.com/123.pdf'))
        self.assertFalse(bld.is_valid_report_pdf('令和7年分政治団体の収支報告書の概要', 'https://example.com/01.pdf'))
        self.assertFalse(bld.is_valid_report_pdf('記載の手引き', 'https://example.com/tebiki.pdf'))
        self.assertFalse(bld.is_valid_report_pdf('政治団体名簿', 'https://example.com/meibo.pdf'))
        self.assertFalse(bld.is_valid_report_pdf('令和6年分定期公表〇〇会', 'https://example.com/r6_123.pdf'))
        self.assertTrue(bld.is_valid_report_pdf('令和7年分（令和6年分修正含む）〇〇会', 'https://example.com/r7_123.pdf'))

    def test_strip_pdf_noise_and_sanitize(self):
        self.assertEqual(bld.strip_pdf_noise('公明党小樽総支部 (PDF 399KB)'), '公明党小樽総支部')
        self.assertEqual(bld.strip_pdf_noise('かじや後援会 (PDF 83.6KB)'), 'かじや後援会')
        self.assertEqual(bld.strip_pdf_noise('ゆりの会（PDF：1,253KB）'), 'ゆりの会')
        self.assertEqual(bld.strip_pdf_noise('かみかべ充後援会 [PDFファイル／253KB]'), 'かみかべ充後援会')
        self.assertEqual(bld.strip_pdf_noise('おがわのりよ後援会 [2385KB]'), 'おがわのりよ後援会')
        self.assertEqual(bld.strip_pdf_noise('自由民主党東京都第五支部（PDF形式：657KB）'), '自由民主党東京都第五支部')
        self.assertEqual(bld.strip_pdf_noise('日本共産党千葉県中部地区委員会(PDF形式)'), '日本共産党千葉県中部地区委員会')
        self.assertEqual(bld.strip_pdf_noise('いずみ清久後援会（ＰＤＦ形式 197キロバイト）'), 'いずみ清久後援会')
        self.assertEqual(bld.strip_pdf_noise('提出文書（ＰＤＦファイル）'), '提出文書')
        self.assertEqual(bld.strip_pdf_noise('公明党（１／４）〔表紙、収支の総括表〕'), '公明党（１／４）〔表紙、収支の総括表〕')
        self.assertEqual(bld.strip_pdf_noise('税理士による末松信介後援会(010735)'), '税理士による末松信介後援会(010735)')
        self.assertEqual(
            dls.normalize_pdf_filename('2025_北海道_1022_自由民主党美唄支部(R080416訂正).pdf (PDF 1.47MB).pdf'),
            '2025_北海道_1022_自由民主党美唄支部(R080416訂正).pdf',
        )

    def test_extract_present_orgs_and_hop1_sections(self):
        html = """
        <main>
          <h2>現存団体</h2>
          <a href="sub1.html">あ行</a>
          <a href="saga_a.html">あ行　令和7年分（政治資金報告書：その他の団体）</a>
          <a href="dissolved.html">令和6年分解散分</a>
          <a href="ok1.pdf">〇〇後援会 (PDF 120KB)</a>
          <a href="/documents/d/senkyo/07teiki-jimin_001">自由民主党東京都支部（PDF形式：793KB）</a>
          <h2>解散団体</h2>
          <a href="ng1.pdf">解散後援会 (PDF 100KB)</a>
        </main>
        """
        soup = BeautifulSoup(html, 'html.parser')
        pdfs = bld.extract_pdfs_from_soup(soup, 'https://www.senkyo.metro.tokyo.lg.jp/r7/index.html', {'area': 'main', 'section': '現存団体'})
        self.assertEqual(len(pdfs), 2)
        self.assertEqual(pdfs[0]['title'], '〇〇後援会 (PDF 120KB)')
        self.assertEqual(pdfs[1]['pdf_url'], 'https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-jimin_001')

        subs = bld.collect_subpages_hop1_from_soup(soup, 'https://www.pref.example.lg.jp/r7/index.html', {'area': 'main', 'title_prefix': '令和7年分（政治資金報告書：'})
        self.assertEqual(subs, ['https://www.pref.example.lg.jp/r7/saga_a.html'])

    def test_assign_filenames_dedup_collision_and_existing_reconcile(self):
        with tempfile.TemporaryDirectory() as tmpd:
            existing_old = os.path.join(tmpd, '2025_北海道_1001_公明党小樽総支部 (PDF 399KB).pdf')
            with open(existing_old, 'wb') as f:
                f.write(b'%PDF-1.4\n' + b'0' * 150)

            entries = [
                {'source': '北海道', 'category': '支部', 'title': '公明党小樽総支部 (PDF 399KB)', 'pdf_url': 'https://example.com/a.pdf'},
                {'source': '北海道', 'category': '支部', 'title': '公明党小樽総支部 (PDF 399KB)', 'pdf_url': 'https://example.com/a.pdf'},  # duplicate URL
                {'source': '北海道', 'category': 'その他', 'title': '公明党小樽総支部', 'pdf_url': 'https://example.com/b.pdf'},  # same name diff URL
                {'source': '総務省', 'category': '資金管理', 'title': '未取得テスト会', 'pdf_url': 'https://example.com/c.pdf'},
            ]
            rows, stats = bld.assign_filenames_and_reconcile(entries, tmpd, rename_matched_existing=True)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]['保存ファイル名'], '2025_北海道_公明党小樽総支部.pdf')
            self.assertEqual(rows[0]['ダウンロード済みフラグ'], '既ダウンロード')
            self.assertTrue(os.path.exists(os.path.join(tmpd, '2025_北海道_公明党小樽総支部.pdf')))
            self.assertEqual(rows[1]['保存ファイル名'], '2025_北海道_公明党小樽総支部_b.pdf')
            self.assertEqual(rows[2]['ダウンロード済みフラグ'], '未ダウンロード')
            self.assertEqual(stats['already_downloaded'], 1)
            self.assertEqual(stats['pending_download'], 2)


class TestAuditExistingReports(unittest.TestCase):
    def test_detect_fiscal_year_distinguishes_pub_date(self):
        txt_r6 = "政治資金収支報告書\n令和7年11月28日公表\n令和6年分 定期公表\n会計責任者"
        self.assertEqual(aud.detect_fiscal_year_from_text(txt_r6), 2024)

        txt_r7_kanji = "収支報告書（その１）\n令和七年分\n政治団体の名称 〇〇会\n会計責任者"
        self.assertEqual(aud.detect_fiscal_year_from_text(txt_r7_kanji), 2025)
        self.assertIsNone(aud.detect_fiscal_year_from_text("OCR誤読 R9 サンプル"))
        self.assertTrue(aud.is_report_cover_text("(その7)(7)寄附の内訳 政党支部"))

    def test_classify_and_build_target_year_path(self):
        act, yr, _ = aud.classify_unlisted_pdf('2025_北海道_〇〇会.pdf', True, '政治資金収支報告書 令和6年分 会計責任者')
        self.assertEqual(act, 'move_past_year')
        self.assertEqual(yr, 2024)

        act_part2, yr2, _ = aud.classify_unlisted_pdf('2025_北海道_〇〇会(その2).pdf', True, '(その7)(7)寄附の内訳 令和5年分')
        self.assertEqual(act_part2, 'move_past_year')
        self.assertEqual(yr2, 2023)

        act2, _, _ = aud.classify_unlisted_pdf('2025_北海道_06_gaiyou.pdf', True, '')
        self.assertEqual(act2, 'delete_non_report')

        act3, _, _ = aud.classify_unlisted_pdf('2025_北海道_壊れた.pdf', False, '')
        self.assertEqual(act3, 'delete_corrupt')

        with tempfile.TemporaryDirectory() as tmpd:
            dst = aud.build_target_year_path(tmpd, 2024, '2025_北海道_〇〇会.pdf')
            self.assertTrue(dst.endswith(os.path.join('2024', '2024_北海道_〇〇会.pdf')))
            self.assertTrue(os.path.isdir(os.path.join(tmpd, '2024')))


class TestRoundRobinDownloader(unittest.TestCase):
    def test_build_round_robin_queue_interleaves_sources(self):
        rows = [
            {'データソース': '総務省', 'ダウンロードURL': 'u1', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
            {'データソース': '総務省', 'ダウンロードURL': 'u2', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
            {'データソース': '総務省', 'ダウンロードURL': 'u3', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
            {'データソース': '北海道', 'ダウンロードURL': 'h1', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
            {'データソース': '北海道', 'ダウンロードURL': 'h2', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
            {'データソース': '沖縄県', 'ダウンロードURL': 'o1', '保存先パス': '', 'ダウンロード済みフラグ': '未ダウンロード'},
        ]
        q = dlr.build_round_robin_queue(rows)
        self.assertEqual([x['ダウンロードURL'] for x in q], ['u1', 'h1', 'o1', 'u2', 'h2', 'u3'])

        q_tok = dlr.build_round_robin_queue(rows, source_filter='北海道')
        self.assertEqual([x['ダウンロードURL'] for x in q_tok], ['h1', 'h2'])

    def test_host_rate_limiter_retry_on_404(self):
        limiter = bld.HostRateLimiter(delay=0.35)
        r404 = MagicMock(status_code=404)
        r200 = MagicMock(status_code=200, content=b'%PDF-1.4\n' + b'0' * 150)
        session = MagicMock()
        session.get.side_effect = [r404, r404, r200]

        with patch('build_r7_download_list.time.sleep'):
            resp_no_retry = limiter.fetch(session, 'https://example.com/a', retries=3, retry_on_404=False)
            self.assertIsNone(resp_no_retry)
            resp_retry = limiter.fetch(session, 'https://example.com/b', retries=3, retry_on_404=True)
            self.assertIs(resp_retry, r200)
            session.cookies.clear.assert_called_once()

    def test_download_normalizes_pdf_suffix_in_dest_and_sync(self):
        with tempfile.TemporaryDirectory() as tmpd:
            raw_dst = os.path.join(tmpd, '2025_北海道_かじや後援会 (PDF 83.6KB).pdf')
            expected_dst = os.path.join(tmpd, '2025_北海道_かじや後援会.pdf')
            limiter = bld.HostRateLimiter(delay=0.35)
            r200 = MagicMock(status_code=200, content=b'%PDF-1.4\n' + b'0' * 150)
            session = MagicMock()
            session.get.return_value = r200

            with patch('download_r7_reports._get_session', return_value=session), patch('build_r7_download_list.time.sleep'):
                res = dlr._download_one(
                    {
                        'データソース': '北海道',
                        'ダウンロードURL': 'https://example.com/kajiya.pdf',
                        '保存先パス': raw_dst,
                    },
                    limiter,
                )
            self.assertEqual(res['status'], 'downloaded')
            self.assertEqual(res['dst'], expected_dst)
            self.assertTrue(os.path.exists(expected_dst))
            self.assertFalse(os.path.exists(raw_dst))

            csv_path = os.path.join(tmpd, 'list.csv')
            with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
                f.write('データソース,区分,政治団体名/リンク名,ダウンロードURL,保存ファイル名,保存先パス,ダウンロード済みフラグ\n')
                f.write(f'北海道,その他,かじや後援会 (PDF 83.6KB),https://example.com/kajiya.pdf,2025_北海道_かじや後援会 (PDF 83.6KB).pdf,{raw_dst},未ダウンロード\n')
            upd, total = dlr.sync_csv_download_flags(csv_path)
            self.assertEqual(total, 1)
            self.assertGreaterEqual(upd, 2)
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                content = f.read()
            self.assertIn('2025_北海道_かじや後援会.pdf', content)
            self.assertIn('既ダウンロード', content)


if __name__ == '__main__':
    unittest.main()
