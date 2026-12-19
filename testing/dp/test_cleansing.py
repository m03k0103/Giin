# -*- coding: utf-8 -*-
"""Comprehensive pytest/unittest suite for FundMesh OCR cleansing, entity keys, anomaly detection, and cross-checks."""

import os
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.cleansing import (
    AbrGeocoderUnavailableError,
    ParsedAddressParts,
    clean_address,
    clean_name,
    clean_occupation,
    correct_address_ocr_errors,
    levenshtein_distance,
    preprocess_common,
    strip_ocr_edge_symbols,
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

    def test_drop64_pre_abr_ocr_error_corrections_and_false_positive_guards(self):
        # Category 1: Leading label / adjacent amount+date / punctuation / single stray kanji before valid prefecture
        c1 = clean_address("847,567R7/l1/10球磨郡あさぎり町上北427-1")
        self.assertEqual((c1.extra["prefecture"], c1.extra["municipality"]), ("熊本県", "球磨郡あさぎり町"))
        c1_lbl = clean_address("事務局京都市南区東九条河辺町23-19")
        self.assertEqual((c1_lbl.extra["prefecture"], c1_lbl.extra["municipality"]), ("京都府", "京都市南区"))
        c1_stray = clean_address("日東京都中央区日本橋室町1-2-6")
        self.assertEqual((c1_stray.extra["prefecture"], c1_stray.extra["municipality"]), ("東京都", "中央区"))

        # Category 2: Building OCR corruptions & unbalanced parens/tilde (with intact balanced parens preserved)
        c2_semi = clean_address(";奈川県横浜行戸塚又戸塚町3922")
        self.assertEqual((c2_semi.extra["prefecture"], c2_semi.extra["municipality"]), ("神奈川県", "横浜市戸塚区"))
        c2_tilde = clean_address("台東区東上野2-1-17リーアネックスビ)~502")
        self.assertEqual((c2_tilde.extra["prefecture"], c2_tilde.extra["municipality"]), ("東京都", "台東区"))
        c2_paren = clean_address("名取市手倉田字諏訪609-1)")
        self.assertEqual((c2_paren.extra["prefecture"], c2_paren.extra["municipality"]), ("宮城県", "名取市"))
        c2_v = clean_address("東京都港区台場2-3-3サントリーリー)Vド")
        self.assertEqual((c2_v.extra["prefecture"], c2_v.extra["municipality"]), ("東京都", "港区"))
        self.assertEqual(
            correct_address_ocr_errors("滋賀県草津市青地町299番1号(電気工事組合内)"),
            "滋賀県草津市青地町299番1号(電気工事組合内)",
        )

        # Category 3: Diet Members' Office Buildings shorthand
        for raw_kaikan in ("参議院議員会館1015号室", "衆議院第一議員会館405号室", "衆議院第議員会館703号室"):
            ck = clean_address(raw_kaikan)
            self.assertEqual((ck.extra["prefecture"], ck.extra["municipality"], ck.extra["town"]), ("東京都", "千代田区", "永田町"))

        # Category 4: Prefecture OCR character misreads
        c4_tokyo = clean_address("東凩都千代田区永田町2-2-1")
        self.assertEqual((c4_tokyo.extra["prefecture"], c4_tokyo.extra["municipality"]), ("東京都", "千代田区"))
        c4_hokkaido = clean_address("北海道市中央区北4条西4丁日ニュー幌ビル9F")
        self.assertEqual((c4_hokkaido.extra["prefecture"], c4_hokkaido.extra["municipality"]), ("北海道", "札幌市中央区"))

        # Category 5: Clipped prefecture suffixes (unique restore vs ambiguous prefix strip -> ABR)
        self.assertEqual((clean_address("野県飯田市川路4825").extra["prefecture"],), ("長野県",))
        self.assertEqual((clean_address("児島県薩摩川内市中郷3-65").extra["prefecture"],), ("鹿児島県",))
        self.assertEqual((clean_address("都練馬区中村南2-12-1").extra["prefecture"],), ("東京都",))
        self.assertEqual(correct_address_ocr_errors("川県能美市湯谷町ト185"), "能美市湯谷町ト185")
        self.assertEqual((clean_address("川県能美市湯谷町ト185").extra["prefecture"],), ("石川県",))
        self.assertEqual(correct_address_ocr_errors("府向日市森本町野田3-1"), "向日市森本町野田3-1")
        self.assertEqual((clean_address("府向日市森本町野田3-1").extra["prefecture"],), ("京都府",))

        # Category 6: Municipality / ward OCR misreads & nationwide-unique 1-char clipped municipalities
        cases_cat6 = [
            ("東京都十代出区水田町2-2-1", ("東京都", "千代田区", "永田町")),
            ("東京都文頁区本駒込三丁目40-13", ("東京都", "文京区", "本駒込")),
            ("新宿正市谷台町14-6-2", ("東京都", "新宿区", "市谷台町")),
            ("代田区大手町2-3-1", ("東京都", "千代田区", "大手町")),
            ("古屋市東区東新町1", ("愛知県", "名古屋市東区", "東新町")),
            ("浜市旭区中白根2-3-8", ("神奈川県", "横浜市旭区", "中白根")),
            ("都市中京区新烏丸通夷川下る", ("京都府", "京都市中京区", "新烏丸通夷川下る")),
            ("香川県頁かがわ干湊14", ("香川県", "東かがわ市", "湊")),
            ("富士林市若松町西1-1874-1", ("大阪府", "富田林市", "若松町西")),
            ("徳島円北田宮1丁865", ("徳島県", "徳島市", "北田宮")),
            ("福井テ花堂北2丁目22", ("福井県", "福井市", "花堂北")),
            ("山口戸熊野町4-27", ("山口県", "山口市", "熊野町")),
            ("取行戎町515-3", ("鳥取県", "鳥取市", "戎町")),
        ]
        for raw_addr, expected in cases_cat6:
            res = clean_address(raw_addr)
            self.assertEqual(
                (res.extra["prefecture"], res.extra["municipality"], res.extra["town"]),
                expected,
                msg=f"Failed for {raw_addr!r}",
            )

        # Category 7: Banchi OCR misreads & unresolved string kanji->1000 prevention
        self.assertEqual(correct_address_ocr_errors("東京都千代田区永田町ト11-1"), "東京都千代田区永田町1-11-1")
        self.assertEqual(correct_address_ocr_errors("神奈川県横浜市鶴見区駒岡ト3ト53"), "神奈川県横浜市鶴見区駒岡1-3-1-53")
        self.assertEqual(correct_address_ocr_errors("東京都千代田区永田町2ート2"), "東京都千代田区永田町2-1-2")

        # False-positive / non-destruction guards
        untouched_cases = (
            "福岡県福岡市中央区地行4-3-2",
            "杉並区高円寺北3-1-4",
            "日置市伊集院町妙円寺1-117-6",
            "大阪府大阪市大正区千島1-23",
            "大分県大分市二又町3-3-1",
            "京都市左京区吉田本町",
            "府中市宮町1-1",
            "石川県能美市湯谷町ト185",
            "央区銀座8-13-1",
            "田区両国2-10-14",
        )
        for sample in untouched_cases:
            self.assertEqual(correct_address_ocr_errors(sample), sample)

        unresolved_multi = clean_address("支出を受けた者の住所千葉県千葉市東京都千代田区")
        self.assertNotIn("1000", unresolved_multi.cleaned_text)
        self.assertIn("千葉県千葉市東京都千代田区", unresolved_multi.cleaned_text)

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

    def test_strip_ocr_edge_symbols_and_balanced_preservation(self):
        # User-reported stray OCR edge symbols & trailing line noise
        cases = [
            ("自由民主党本部{", "自由民主党本部"),
            ("東北電力株式会社{", "東北電力株式会社"),
            ("自由民主党本部■", "自由民主党本部"),
            ("東北電力株式会社 <", "東北電力株式会社"),
            ("シャープファイナンス株式会社]", "シャープファイナンス株式会社"),
            ("自由民主党千葉県支部連合会〈", "自由民主党千葉県支部連合会"),
            ('" NTTファイナンス', "NTTファイナンス"),
            ("立憲民主党宮城県第一総支部 □", "立憲民主党宮城県第一総支部"),
            ("株式会社キクタケ '", "株式会社キクタケ"),
            ("アスクル株式会社ノ", "アスクル株式会社"),
            ("丹野壮治税理士事務所-<", "丹野壮治税理士事務所"),
            ("株式会社民栄堂《", "株式会社民栄堂"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(strip_ocr_edge_symbols(raw), expected)
                res = clean_name(raw)
                self.assertEqual(res.cleaned_text, expected)
                self.assertEqual(res.entity_key, expected.replace(" ", ""))

        # Balanced brackets, English abbreviations, '!', and legitimate 'ノ' must be preserved
        preserved = [
            "「遠藤のぶひこ」を育てる会",
            "創和会(宮下一郎後援会)",
            "地域の声を聞く会【紙本宏幸後援会】",
            "いのちの党（旧・れいわ新選組）",
            "Google Japan G.K.",
            "(株)テスト商事",
            "高岡愛!",
            "株式会社タカノ",
            "協同エンジニアリン) (24)",
        ]
        for intact in preserved:
            with self.subTest(preserved=intact):
                self.assertEqual(strip_ocr_edge_symbols(intact), intact)

        #clean_name("(株山田") cases with stray quotes still normalize corp prefix
        self.assertEqual(clean_name('" (株)テスト商事').entity_key, "株式会社テスト商事")
        self.assertEqual(clean_name("（株山田建設{").entity_key, "株式会社山田建設")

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

    def test_abr_resolver_skips_pathological_header_and_long_inputs(self):
        import json
        from unittest.mock import patch
        from pipeline.cleansing.abr_geocoder import AbrGeocoderResolver, _detect_irregular_address_reason

        # Katakana prolonged sound mark 'ー' in building names must NOT count as hyphen segments
        self.assertIsNone(_detect_irregular_address_reason("沖縄県浦添市当山2-2-2バークレーズコートB棟"))

        def _forbid_http(_url, _timeout):
            raise AssertionError("ABR HTTP must not be called on pathological long/boilerplate/hyphen-loop input")

        with tempfile.TemporaryDirectory() as tmp:
            irreg_log = os.path.join(tmp, "irregular.jsonl")
            resolver = AbrGeocoderResolver(
                mode="rest",
                cache_db_path=os.path.join(tmp, "abr_cache.db"),
                http_getter=_forbid_http,
                irregular_log_path=irreg_log,
            )
            try:
                long_hdr = "(交際 - 支出を受けた者の住所 (団) 体にあっては、主たる事務 所の所在地) 大阪市中央区難波5丁目1番5号 大阪市北区梅田1-1-1"
                p1 = resolver.resolve(long_hdr)
                self.assertEqual((p1.prefecture, p1.municipality, p1.town), ("", "", ""))
                self.assertEqual(resolver.last_skip_reason, "form_header_boilerplate")

                short_hdr = "東京都港区(支出を受けた者の住所)"
                p2 = resolver.resolve(short_hdr)
                self.assertEqual((p2.prefecture, p2.municipality, p2.town), ("", "", ""))

                # Hyphen-loop ReDoS cases from file_id=10295 (2025_総務省_日本維新の会.pdf)
                resolver.set_context(file_id=10295, file_path="2025_総務省_日本維新の会.pdf", page_no=167, row_id=1058625)
                cf_seg = clean_address("大阪市大阪市城東区中央1-19-13-218-13-218-19-13-213-19-13-218", resolver=resolver)
                resolver.clear_context()
                self.assertIn("ADDR_IRREGULAR_SKIPPED:excessive_hyphen_segments", cf_seg.confidence_flags)

                cf_consec = clean_address("東京都大田区千鳥3-11-19-2後ビル3F-11-----1--1--1", resolver=resolver)
                self.assertIn("ADDR_IRREGULAR_SKIPPED:consecutive_hyphens", cf_consec.confidence_flags)

                cf_mpref = clean_address("東京都渋谷区神宮前1-1大阪府大阪市北区1-1", resolver=resolver)
                self.assertIn("ADDR_IRREGULAR_SKIPPED:multi_prefecture_concat", cf_mpref.confidence_flags)

                with open(irreg_log, encoding="utf-8") as f:
                    logged = [json.loads(ln) for ln in f if ln.strip()]
                self.assertEqual(len(logged), 5)
                seg_entry = next(e for e in logged if e.get("row_id") == 1058625)
                self.assertEqual(seg_entry["file_id"], 10295)
                self.assertEqual(seg_entry["reason"], "excessive_hyphen_segments")
            finally:
                resolver.close()

            # Dynamic timeout isolation when canary is healthy vs Fail-Fast when canary is down
            canary_json = json.dumps(
                [{"query": {"input": "東京都千代田区永田町1-7-1"}, "result": {"pref": "東京都", "city": "千代田区", "oaza_cho": "永田町", "chome": "一丁目", "blk_num": "7", "rsdt_num": "1", "match_level": "residential_detail", "score": 1.0}}]
            )

            def _timeout_except_canary(url, _timeout):
                if "%E6%B0%B8%E7%94%B0%E7%94%BA" in url:
                    return canary_json
                raise TimeoutError("simulated ReDoS timeout")

            irreg_log2 = os.path.join(tmp, "irregular2.jsonl")
            rec_resolver = AbrGeocoderResolver(
                mode="rest",
                cache_db_path=os.path.join(tmp, "abr_cache2.db"),
                http_getter=_timeout_except_canary,
                irregular_log_path=irreg_log2,
                auto_recover_on_hang=True,
            )
            try:
                isolated = clean_address("東京都新宿区謎文字列1-2", resolver=rec_resolver)
                self.assertIn("ADDR_IRREGULAR_SKIPPED:abr_query_timeout_isolated", isolated.confidence_flags)
            finally:
                rec_resolver.close()

            def _always_down(_url, _timeout):
                raise TimeoutError("server completely down")

            down_resolver = AbrGeocoderResolver(
                mode="rest",
                cache_db_path=os.path.join(tmp, "abr_cache3.db"),
                http_getter=_always_down,
                irregular_log_path=irreg_log2,
                auto_recover_on_hang=True,
            )
            try:
                with patch.object(down_resolver, "_restart_local_abr_server", return_value=False):
                    with self.assertRaises(AbrGeocoderUnavailableError):
                        down_resolver.resolve("東京都新宿区西新宿2-8-1")
            finally:
                down_resolver.close()

    def test_clean_occupation_rejects_street_addresses_and_preserves_valid_titles(self):
        for bad in ("緑町4丁目11-4", "久が原6-14-8", "音標40番地1", "フェリス蘇我604号"):
            cf = clean_occupation(bad)
            self.assertEqual(cf.cleaned_text, "", msg=f"Expected empty cleaned_text for {bad!r}")
            self.assertIn("OCC_ADDRESS_REJECTED", cf.confidence_flags)

        for good in ("会社役員", "千葉県議会議員", "自営業", "大学教授", "1級建築士"):
            cf = clean_occupation(good)
            self.assertEqual(cf.cleaned_text, good)
            self.assertNotIn("OCC_ADDRESS_REJECTED", cf.confidence_flags)
