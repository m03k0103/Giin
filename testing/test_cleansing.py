# -*- coding: utf-8 -*-
"""Comprehensive pytest/unittest suite for FundMesh OCR cleansing, entity keys, anomaly detection, and cross-checks."""

import unittest

from pipeline.cleansing import (
    AbrGeocoderUnavailableError,
    ParsedAddressParts,
    clean_address,
    clean_name,
    clean_occupation,
    correct_address_ocr_errors,
    levenshtein_distance,
    preprocess_common,
    validate_records,
)


class CleansingModuleTest(unittest.TestCase):
    """Covers preprocessing, address/name/occupation cleansing, boundary guards, and cross-checks."""

    def test_preprocess_common_joins_lines_trims_edges_and_preserves_katakana_dash(self):
        raw = "| 「\n東京都　新宿区\r\nニュータウン１−２−３」 _"
        self.assertEqual(preprocess_common(raw), "東京都 新宿区ニュータウン1-2-3")
        self.assertEqual(preprocess_common("I 東京都中央区 l"), "東京都中央区")
        self.assertEqual(preprocess_common("E403"), "E403")
        self.assertEqual(preprocess_common("コンサルタント株式会社"), "コンサルタント株式会社")

    def test_clean_address_postal_pref_completion_and_banchi_only_normalization(self):
        # Tested against live Digital Agency ABR server (mt_town_all.csv.zip)
        res = clean_address("〒150-0043 渋谷区道玄坂二丁目八―一")
        self.assertEqual(res.raw_text, "〒150-0043 渋谷区道玄坂二丁目八―一")
        self.assertEqual(res.extra["postal_code"], "150-0043")
        self.assertEqual(res.cleaned_text, "東京都渋谷区道玄坂2丁目8-1")
        self.assertEqual(res.entity_key, "東京都渋谷区道玄坂2-8-1")
        self.assertEqual(res.confidence_flags, [])

        res_yokohama = clean_address("横浜市青葉区美しが丘1-2-3")
        self.assertEqual(res_yokohama.cleaned_text, "神奈川県横浜市青葉区美しが丘1丁目2-3")
        self.assertEqual(res_yokohama.entity_key, "神奈川県横浜市青葉区美しが丘1-2-3")
        self.assertEqual(res_yokohama.confidence_flags, [])

        res_niigata = clean_address("新潟県新潟市西区五十嵐一の町7788-11")
        self.assertEqual(res_niigata.cleaned_text, "新潟県新潟市西区五十嵐一の町7788-11")
        self.assertEqual(res_niigata.extra["town"], "五十嵐一の町")
        self.assertEqual(res_niigata.confidence_flags, [])

        res_sapporo = clean_address("北海道札幌市中央区南十六条西5-3-1")
        self.assertEqual(res_sapporo.cleaned_text, "北海道札幌市中央区南16条西5丁目3-1")
        self.assertEqual(res_sapporo.extra["town"], "南16条西")

        res_newtown = clean_address("千葉県印西市千葉ニュータウン三丁目四―五")
        self.assertEqual(res_newtown.cleaned_text, "千葉県印西市千葉ニュータウン3丁目4-5")
        self.assertEqual(res_newtown.entity_key, "千葉県印西市千葉ニュータウン3-4-5")

    def test_clean_address_swappable_resolver_ocr_hook_and_anomaly_flags(self):
        self.assertEqual(correct_address_ocr_errors("東京部千代田区永田町1-1"), "東京都千代田区永田町1-1")
        self.assertEqual(correct_address_ocr_errors("大阪行大阪市中央区大手前2-1"), "大阪府大阪市中央区大手前2-1")
        self.assertEqual(correct_address_ocr_errors("京都行京都市上京区"), "京都府京都市上京区")

        seen_inputs = []

        class CustomStubResolver:
            def resolve(self, compact_addr: str) -> ParsedAddressParts:
                seen_inputs.append(compact_addr)
                if "永田町" in compact_addr and "東京都" in compact_addr:
                    return ParsedAddressParts("東京都", "千代田区", "永田町", "")
                if "ビル" in compact_addr:
                    return ParsedAddressParts("", "", "", compact_addr)
                return ParsedAddressParts("東京都", "千代田区", "霞が関", "1-1-1")

        stub_res = clean_address("ダミー文字列", resolver=CustomStubResolver())
        self.assertEqual(stub_res.cleaned_text, "東京都千代田区霞が関1-1-1")
        self.assertFalse(stub_res.extra["ocr_corrected"])

        ocr_res = clean_address("東京部千代田区永田町", resolver=CustomStubResolver())
        self.assertEqual(seen_inputs[-1], "東京都千代田区永田町")
        self.assertTrue(ocr_res.extra["ocr_corrected"])
        self.assertEqual(ocr_res.confidence_flags, ["ADDR_NO_NUMBER"])

        no_muni = clean_address("ビル3F")
        self.assertIn("ADDR_NO_MUNICIPALITY", no_muni.confidence_flags)

        bare_town = clean_address("中央通り")
        self.assertEqual(bare_town.extra["prefecture"], "")
        self.assertIn("ADDR_NO_MUNICIPALITY", bare_town.confidence_flags)

        bare_hanazono = clean_address("花園町1-1")
        self.assertEqual(bare_hanazono.extra["prefecture"], "")
        self.assertIn("ADDR_NO_MUNICIPALITY", bare_hanazono.confidence_flags)

        no_num = clean_address("東京都千代田区永田町")
        self.assertEqual(no_num.confidence_flags, ["ADDR_NO_NUMBER"])

    def test_clean_name_corp_misreads_honorifics_and_entity_keys(self):
        for raw in ("(株)山田建設", "㈱山田建設", "株） 山田建設", "（株山田建設"):
            res = clean_name(raw)
            self.assertEqual(res.cleaned_text.replace(" ", ""), "株式会社山田建設")
            self.assertEqual(res.entity_key, "株式会社山田建設")
            self.assertTrue(res.extra["is_organization"])
            self.assertEqual(res.confidence_flags, [])

        r1 = clean_name("髙橋 山ロ 様")
        r2 = clean_name("高橋 山口 殿")
        self.assertEqual(r1.cleaned_text, "髙橋 山口")
        self.assertEqual(r2.cleaned_text, "高橋 山口")
        self.assertEqual(r1.entity_key, "高橋山口")
        self.assertEqual(r2.entity_key, "高橋山口")

        self.assertEqual(clean_name("セン夕ー株式会社").cleaned_text, "センター株式会社")
        self.assertEqual(clean_name("夕張 太郎").cleaned_text, "夕張 太郎")

        org = clean_name("自由民主党新時代政策研究会(1)")
        self.assertTrue(org.extra["is_organization"])
        self.assertNotIn("NAME_CONTAINS_DIGIT", org.confidence_flags)

        self.assertIn("NAME_CONTAINS_DIGIT", clean_name("山田1太郎").confidence_flags)
        self.assertIn("NAME_INVALID_SYMBOL", clean_name("山田$太郎").confidence_flags)
        self.assertIn("NAME_TOO_SHORT", clean_name("林").confidence_flags)
        self.assertIn("NAME_TOO_LONG", clean_name("あ" * 22).confidence_flags)

    def test_clean_occupation_dictionary_fuzzy_noise_and_boundary_guards(self):
        res = clean_occupation("会社役貝")
        self.assertEqual(res.cleaned_text, "会社役員")
        self.assertEqual(res.extra["match_type"], "fuzzy_dist1")
        self.assertEqual(res.confidence_flags, [])

        for noisy in ("0", "0,", "(2)", "$1,,,", "State Pred Cond of Conter"):
            nres = clean_occupation(noisy)
            self.assertEqual(nres.cleaned_text, "")
            self.assertIn("OCC_NUMERIC_OR_NOISE", nres.confidence_flags)

        long_occ = clean_occupation("東京都千代田区永田町一丁目七番一号備考欄の誤混入")
        self.assertIn("OCC_UNMATCHED_TOO_LONG", long_occ.confidence_flags)

        ok_rep = clean_occupation("〃", prev_occupation="会社役員", is_page_head=False, is_table_start=False)
        self.assertEqual(ok_rep.cleaned_text, "会社役員")
        self.assertEqual(ok_rep.confidence_flags, [])

        blocked_page = clean_occupation("〃", prev_occupation="会社役員", is_page_head=True, is_table_start=False)
        self.assertEqual(blocked_page.cleaned_text, "")
        self.assertIn("OCC_REPEAT_AT_BOUNDARY", blocked_page.confidence_flags)

        blocked_table = clean_occupation("同上", prev_occupation="会社役員", is_page_head=False, is_table_start=True)
        self.assertEqual(blocked_table.cleaned_text, "")
        self.assertIn("OCC_REPEAT_AT_BOUNDARY", blocked_table.confidence_flags)

    def test_validate_records_boundary_guard_and_cross_report_collision(self):
        records = [
            {
                "file_id": 1,
                "page_no": 1,
                "row_id": 1,
                "section_type": "その7(寄附の内訳)",
                "address": "京都府京都市西京区松室追上ゲ町9-13",
                "payer_or_payee": "近藤 將",
                "occupation": "会社役員",
            },
            {
                "file_id": 1,
                "page_no": 1,
                "row_id": 2,
                "section_type": "その7(寄附の内訳)",
                "address": "京都府京都市西京区松室追上ゲ町9-13",
                "payer_or_payee": "近藤 勇",
                "occupation": "〃",
            },
            {
                "file_id": 1,
                "page_no": 2,
                "row_id": 3,
                "section_type": "その7(寄附の内訳)",
                "address": "千葉県八街市根古谷36",
                "payer_or_payee": "矢作 彰",
                "occupation": "〃",
            },
            {
                "file_id": 1,
                "page_no": 2,
                "row_id": 4,
                "section_type": "その15(政治活動費の内訳)",
                "address": "東京都千代田区永田町1-1-1",
                "payer_or_payee": "山田 太郎",
                "occupation": "会社員",
            },
            {
                "file_id": 1,
                "page_no": 2,
                "row_id": 5,
                "section_type": "その14(経常経費の内訳)",
                "address": "東京都千代田区永田町1-1-1",
                "payer_or_payee": "鈴木 次郎",
                "occupation": "同上",
            },
        ]

        results = validate_records(records)
        self.assertEqual(len(results), 5)
        self.assertEqual(levenshtein_distance(results[0].name.entity_key, results[1].name.entity_key), 1)
        self.assertIn("CROSS_SAME_ADDR_NEAR_NAME", results[0].confidence_flags)
        self.assertIn("CROSS_SAME_ADDR_NEAR_NAME", results[1].confidence_flags)
        self.assertEqual(results[1].occupation.cleaned_text, "会社役員")
        self.assertEqual(results[2].occupation.cleaned_text, "")
        self.assertIn("OCC_REPEAT_AT_BOUNDARY", results[2].confidence_flags)
        self.assertEqual(results[4].occupation.cleaned_text, "")
        self.assertIn("OCC_REPEAT_AT_BOUNDARY", results[4].confidence_flags)

    def test_drop62_nationwide_municipality_prefecture_and_corp_detection(self):
        # Nationwide municipalities & county+towns resolved via live Digital Agency ABR
        for raw_addr, expected_pref in (
            ("山口市中央二丁目6-15", "山口県"),
            ("甲府市中央2丁目11-23", "山梨県"),
            ("徳島市北田宮1丁目8-65", "徳島県"),
            ("球磨郡あさぎり町上北427-1", "熊本県"),
            ("南九州市川辺町清水5045", "鹿児島県"),
            ("名取市手倉田字諏訪609-1", "宮城県"),
            ("府中市宮町1-1", "東京都"),
            ("伊達市保原町1-1", "福島県"),
        ):
            r = clean_address(raw_addr)
            self.assertEqual(r.extra["prefecture"], expected_pref, raw_addr)

        # Corporate/political org OCR repair & detection vs personal names
        for org_raw in (
            "NTTファイナンス",
            "ホテル日航金沢",
            "日本航空(樹",
            "日本航空(梱",
            "昧JR東日本りDスステーション",
            "the b水道橋",
            "Bellecote",
            "本田太郎政策研究所",
            "南大阪政任懇和会",
            "JP労組東北地方本部",
        ):
            c = clean_name(org_raw)
            self.assertTrue(c.extra["is_organization"], org_raw)
        self.assertEqual(clean_name("日本航空(樹").cleaned_text, "日本航空株式会社")

        for person_raw in ("小野寺 健", "寺田 稔", "佐藤 花子"):
            c = clean_name(person_raw)
            self.assertFalse(c.extra["is_organization"], person_raw)
