# -*- coding: utf-8 -*-
"""
test_donor_name_normalizer.py - 寄附者（法人・政治団体）OCR 正規化 & 辞書名寄せ単体テスト
"""

import os
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline import donor_normalizer as dnn  # noqa: E402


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

    def test_canonicalize_context_unique_guard_and_overrides(self):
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

    def test_koritsu_garbled_kabu_normalization(self):
        """(株)槲ミーールマックス の誤字除去正規化"""
        self.assertEqual(
            dnn.normalize_org_or_corp_name('(株)槲ミーールマックス', '法人その他の団体'),
            '(株)ミーールマックス',
        )
        self.assertEqual(
            dnn.normalize_org_or_corp_name('(株)槲ミル - マックス', '法人その他の団体'),
            '(株)ミル - マックス',
        )


if __name__ == '__main__':
    unittest.main()
