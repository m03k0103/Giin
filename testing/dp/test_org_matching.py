# -*- coding: utf-8 -*-
"""Unit tests for pipeline/org_matching.py (category inference, cover fuzzy matching, and org-name hints)."""

from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.org_matching import (  # noqa: E402
    build_unambiguous_member_tokens,
    infer_org_category_and_clause,
    match_member_candidates_from_cover,
    match_org_name_member_hint,
)


class TestOrgMatching(unittest.TestCase):
    def test_category_precedence_and_branch_fallback(self) -> None:
        from pipeline.org_matching import infer_org_classification

        # MECE 4-category + orthogonal attributes (資金管理団体 / 国会議員関係政治団体)
        self.assertEqual(
            infer_org_category_and_clause({"is_cat_party_branch": 1, "is_diet_clause_1": 1}, "自由民主党岡山県支部", True),
            ("政党の支部", "1号"),
        )
        self.assertEqual(
            infer_org_classification({"is_fund_mgmt_org": 1, "is_diet_clause_1": 1}, "駒込会", True),
            ("その他の政治団体", 1, 1, "1号"),
        )
        self.assertEqual(
            infer_org_category_and_clause({"is_diet_clause_1": 1}, "自由民主党岡山県衆議院比例区第一支部", True),
            ("政党の支部", "1号"),
        )
        # Other flags map to MECE 4-way その他の政治団体 with orthogonal diet flag & clause
        self.assertEqual(
            infer_org_classification({"is_diet_clause_2": 1}, "テスト後援会", True),
            ("その他の政治団体", 0, 1, "2号"),
        )
        self.assertEqual(
            infer_org_category_and_clause({"is_cat_party": 1}, "自由民主党", False, is_party_hq=True),
            ("政党", None),
        )
        self.assertEqual(
            infer_org_category_and_clause({}, "その他団体", False),
            ("その他の政治団体", None),
        )

    def test_fuzzy_politician_cover_matching_and_ambiguity_safety(self) -> None:
        member_db = {
            "lookup_index": {
                "阿部俊子": {"id": "018", "house": "衆議院", "match_type": "alias"},
                "釜萢敏": {"id": "537", "house": "参議院", "match_type": "alias"},
                "河西宏一": {"id": "123", "house": "衆議院", "match_type": "official_name"},
                "山田太郎": {"id": "901", "house": "衆議院", "match_type": "official_name"},
                "山田次郎": {"id": "902", "house": "参議院", "match_type": "official_name"},
            }
        }
        by_dmid = {"018": 18, "537": 537, "123": 123, "901": 901, "902": 902}
        by_compact = {
            "あべ俊子": (18, "あべ 俊子"),
            "かまやち敏": (537, "かまやち 敏"),
            "河西宏一": (123, "河西 宏一"),
            "山田太郎": (901, "山田 太郎"),
            "山田次郎": (902, "山田 次郎"),
        }
        kanji_keys = [
            ("阿部俊子", 18, "衆議院"),
            ("釜萢敏", 537, "参議院"),
            ("河西宏一", 123, "衆議院"),
            ("山田太郎", 901, "衆議院"),
            ("山田次郎", 902, "参議院"),
        ]

        m_kama = match_member_candidates_from_cover(
            {"diet_candidate_name": "釜蒲敏", "diet_public_office": "参議院議員"},
            "駒込会",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_kama], [537])

        m_abe = match_member_candidates_from_cover(
            {"representative_name_raw": "阿部 子俊子", "is_diet_clause_1": 1},
            "支部",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_abe], [18])

        m_kawa = match_member_candidates_from_cover(
            {"representative_name_raw": "西河 一宏", "is_fund_mgmt_org": 1},
            "河西宏一事務所",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual([m[0] for m in m_kawa], [123])

        # Ambiguous 1-edit-distance candidate ('山田三郎' hits both 太郎 and 次郎) must NOT match
        m_ambig = match_member_candidates_from_cover(
            {"diet_candidate_name": "山田三郎"},
            "テスト会",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
        )
        self.assertEqual(m_ambig, [])

    def test_corroborated_fuzzy_politician_guards_reject_former_and_local_false_positives(self) -> None:
        """1-char fuzzy & anagram guards reject former/local politicians while keeping corroborated OCR fixes."""
        member_db = {
            "lookup_index": {
                "逢沢一郎": {"id": "001", "house": "衆議院", "match_type": "official_name"},
                "遠藤寛明": {"id": "082", "house": "衆議院", "match_type": "official_name"},
                "三原朝利": {"id": "402", "house": "衆議院", "match_type": "official_name"},
                "山田太郎": {"id": "695", "house": "参議院", "match_type": "official_name"},
                "岩渕友": {"id": "501", "house": "参議院", "match_type": "official_name"},
                "山田賢司": {"id": "435", "house": "衆議院", "match_type": "official_name"},
                "森英介": {"id": "418", "house": "衆議院", "match_type": "official_name"},
                "吉田真次": {"id": "446", "house": "衆議院", "match_type": "official_name"},
                "三反園訓": {"id": "396", "house": "衆議院", "match_type": "official_name"},
                "木村義雄": {"id": "547", "house": "参議院", "match_type": "official_name"},
            }
        }
        by_dmid = {"001": 1, "082": 82, "402": 402, "695": 695, "501": 501, "435": 435, "418": 418, "446": 446, "396": 396, "547": 547}
        by_compact = {
            "逢沢一郎": (1, "逢沢 一郎"),
            "遠藤寛明": (82, "遠藤 寛明"),
            "三原朝利": (402, "三原 朝利"),
            "山田太郎": (695, "山田 太郎"),
            "岩渕友": (501, "岩渕 友"),
            "山田賢司": (435, "山田 賢司"),
            "森英介": (418, "森 英介"),
            "吉田真次": (446, "吉田 真次"),
            "三反園訓": (396, "三反園 訓"),
            "木村義雄": (547, "木村 義雄"),
        }
        kanji_keys = [(k, pid, member_db["lookup_index"][k]["house"]) for k, (pid, _) in by_compact.items()]
        pmeta = {
            1: {"pid": 1, "dmid": "001", "name": "逢沢 一郎", "furigana": "あいさわ いちろう", "house": "衆議院", "party": "自民", "pref_code": "33", "surname": "逢沢", "given": "一郎", "furi_full": "あいさわいちろう", "furi_surname": "あいさわ", "furi_given": "いちろう", "aliases": {"逢沢一郎"}},
            82: {"pid": 82, "dmid": "082", "name": "遠藤 寛明", "furigana": "えんどう ひろあき", "house": "衆議院", "party": "自民", "pref_code": "06", "surname": "遠藤", "given": "寛明", "furi_full": "えんどうひろあき", "furi_surname": "えんどう", "furi_given": "ひろあき", "aliases": {"遠藤寛明"}},
            402: {"pid": 402, "dmid": "402", "name": "三原 朝利", "furigana": "みはら あさと", "house": "衆議院", "party": "自民", "pref_code": "40", "surname": "三原", "given": "朝利", "furi_full": "みはらあさと", "furi_surname": "みはら", "furi_given": "あさと", "aliases": {"三原朝利"}},
            695: {"pid": 695, "dmid": "695", "name": "山田 太郎", "furigana": "やまだ たろう", "house": "参議院", "party": "自民", "pref_code": "13", "surname": "山田", "given": "太郎", "furi_full": "やまだたろう", "furi_surname": "やまだ", "furi_given": "たろう", "aliases": {"山田太郎"}},
            501: {"pid": 501, "dmid": "501", "name": "岩渕 友", "furigana": "いわぶち とも", "house": "参議院", "party": "共産", "pref_code": "07", "surname": "岩渕", "given": "友", "furi_full": "いわぶちとも", "furi_surname": "いわぶち", "furi_given": "とも", "aliases": {"岩渕友"}},
            435: {"pid": 435, "dmid": "435", "name": "山田 賢司", "furigana": "やまだ けんじ", "house": "衆議院", "party": "自民", "pref_code": "28", "surname": "山田", "given": "賢司", "furi_full": "やまだけんじ", "furi_surname": "やまだ", "furi_given": "けんじ", "aliases": {"山田賢司"}},
            418: {"pid": 418, "dmid": "418", "name": "森 英介", "furigana": "もり えいすけ", "house": "衆議院", "party": "無所属", "pref_code": "12", "surname": "森", "given": "英介", "furi_full": "もりえいすけ", "furi_surname": "もり", "furi_given": "えいすけ", "aliases": {"森英介"}},
            446: {"pid": 446, "dmid": "446", "name": "吉田 真次", "furigana": "よしだ しんじ", "house": "衆議院", "party": "自民", "pref_code": "27", "surname": "吉田", "given": "真次", "furi_full": "よしだしんじ", "furi_surname": "よしだ", "furi_given": "しんじ", "aliases": {"吉田真次"}},
            396: {"pid": 396, "dmid": "396", "name": "三反園 訓", "furigana": "みたぞの さとし", "house": "衆議院", "party": "自民", "pref_code": "46", "surname": "三反園", "given": "訓", "furi_full": "みたぞのさとし", "furi_surname": "みたぞの", "furi_given": "さとし", "aliases": {"三反園訓"}},
            547: {"pid": 547, "dmid": "547", "name": "木村 義雄", "furigana": "きむら よしお", "house": "参議院", "party": "自民", "pref_code": "37", "surname": "木村", "given": "義雄", "furi_full": "きむらよしお", "furi_surname": "きむら", "furi_given": "よしお", "aliases": {"木村義雄"}},
        }
        non_inc = {"小沢一郎", "遠藤利明", "三原朝彦", "山本太郎"}

        # Former / local / party-conflict / hiragana mismatch must NOT link
        for cov, org_nm in (
            ({"diet_candidate_name": "小沢 一郎", "diet_public_office": "衆議院議員"}, "小沢一郎政経研究会"),
            ({"representative_name_raw": "小沢", "fund_mgmt_notifier_name": "小沢一郎", "diet_candidate_name": "小沢一郎"}, "陸山会"),
            ({"diet_candidate_name": "遠藤利明", "fund_mgmt_notifier_name": "遠藤利明"}, "新風会(遠藤 利明)"),
            ({"diet_candidate_name": "三原 朝彦", "representative_name_raw": "三原 朝彦"}, "国際政経研究会(三原 朝彦)"),
            ({"diet_candidate_name": "山本太郎", "representative_name_raw": "山本太郎"}, "新党ひとりひとり"),
            ({"fund_mgmt_notifier_name": "岩渕誠", "fund_mgmt_public_office": "県議会議員", "representative_name_raw": "岩渕誠"}, "東北未来の声21"),
            ({"representative_name_raw": "山田 耕司"}, "大分県LPガス政治連盟"),
            ({"diet_candidate_name": "森洋介", "diet_public_office": "衆議院議員", "representative_name_raw": "森 洋"}, "国民民主党東京都第13区総支部"),
            ({"representative_name_raw": "木村眞雄", "fund_mgmt_notifier_name": "木村實雄"}, "木村まさお後援会"),
        ):
            res = match_member_candidates_from_cover(
                cov,
                org_nm,
                member_db,
                by_dmid,
                by_compact,
                kanji_keys=kanji_keys,
                politician_meta=pmeta,
                non_incumbent_names=non_inc,
            )
            self.assertEqual(res, [], f"Expected no false-positive link for {org_nm}, got {res}")

        # Corroborated real OCR errors MUST still resolve accurately
        res_yoshida = match_member_candidates_from_cover(
            {"representative_name_raw": "吉田 次真", "diet_candidate_name": "吉王 真次", "diet_public_office": "衆議院議員"},
            "真政会(吉田 真次)",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
            politician_meta=pmeta,
            non_incumbent_names=non_inc,
        )
        self.assertEqual([m[0] for m in res_yoshida], [446])

        res_mitazono = match_member_candidates_from_cover(
            {"representative_name_raw": "反園 訓", "diet_candidate_name": "反園 訓", "diet_public_office": "衆議院議員"},
            "自由民主党鹿児島県第二選挙区支部",
            member_db,
            by_dmid,
            by_compact,
            kanji_keys=kanji_keys,
            politician_meta=pmeta,
            non_incumbent_names=non_inc,
            report_pref_code="46",
        )
        self.assertEqual([m[0] for m in res_mitazono], [396])

    def test_unambiguous_member_tokens_and_org_name_hint_guards(self) -> None:
        sample_db = {
            "members": [
                {"id": "076", "normalized_name": "遠藤 敬", "normalized_furigana": "えんどう たかし", "aliases": [], "variant_names": []},
                {"id": "077", "normalized_name": "林 芳正", "normalized_furigana": "はやし よしまさ", "aliases": [], "variant_names": []},
                {"id": "103", "normalized_name": "鬼木 誠", "normalized_furigana": "おにき まこと", "aliases": [], "variant_names": []},
                {"id": "526", "normalized_name": "鬼木 誠", "normalized_furigana": "おにき まこと", "aliases": [], "variant_names": []},
            ]
        }
        tokens = build_unambiguous_member_tokens(sample_db)
        self.assertIn("遠藤敬", tokens)
        self.assertIn("林芳正", tokens)
        # Same-name members across houses must be excluded from unambiguous tokens
        self.assertNotIn("鬼木誠", tokens)

        # 1-kanji given-name boundary guard: 遠藤敬 must NOT match 遠藤敬知後援会
        self.assertIsNone(match_org_name_member_hint("遠藤敬知後援会", tokens))
        self.assertEqual(match_org_name_member_hint("遠藤敬後援会", tokens), ("遠藤敬", "076"))
        self.assertEqual(match_org_name_member_hint("林芳正を支える会", tokens), ("林芳正", "077"))

    def test_load_soumu_index_meta_lookup_reports_dir_and_renamed_filenames(self) -> None:
        import json
        import tempfile
        from pipeline.org_matching import load_soumu_index_meta_lookup

        member_db = {
            "lookup_index": {
                "逢沢一郎": {"id": "001", "house": "衆議院", "match_type": "official_name"},
                "辻元清美": {"id": "611", "house": "参議院", "match_type": "official_name"},
            }
        }
        by_dmid = {"001": 1, "611": 611}
        exact_norm = {"逢沢一郎", "辻元清美"}

        with tempfile.TemporaryDirectory() as tmp:
            rep25 = Path(tmp) / "Reports" / "2025"
            rep24 = Path(tmp) / "Reports" / "2024"
            rep25.mkdir(parents=True)
            rep24.mkdir(parents=True)
            (rep25 / "index_meta.json").write_text(
                json.dumps(
                    {
                        "release_id": "SS20261127",
                        "entries": [
                            {
                                "index_candidate_name": "逢沢 一郎",
                                "office_type": "衆議院議員",
                                "org_name": "自由主義研究会",
                                "pdf_filename": "102430_0022.pdf",
                                "source_url": "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/contents/SS20261127/102430_0022.pdf",
                            },
                            {
                                "index_candidate_name": "辻元 清美",
                                "office_type": "参議院議員",
                                "org_name": "辻元清美ネット （略字にて表記しています）",
                                "pdf_filename": "103700_0060.pdf",
                                "source_url": "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/contents/SS20261127/103700_0060.pdf",
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (rep24 / "index_meta.json").write_text(
                json.dumps(
                    {
                        "release_id": "SS20251128",
                        "entries": [
                            {
                                "index_candidate_name": "引退 太郎",
                                "office_type": "衆議院議員",
                                "org_name": "引退太郎後援会",
                                "pdf_filename": "001010_0099.pdf",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            by_pdf, non_inc = load_soumu_index_meta_lookup(member_db, by_dmid, exact_norm, giin_root=tmp)
            self.assertEqual(by_pdf["102430_0022.pdf"], (1, "逢沢 一郎"))
            self.assertEqual(by_pdf["2025_総務省_自由主義研究会.pdf"], (1, "逢沢 一郎"))
            self.assertEqual(by_pdf["2025_総務省_辻元清美ネット.pdf"], (611, "辻元 清美"))
            self.assertIn("引退太郎", non_inc)


if __name__ == "__main__":
    unittest.main()
