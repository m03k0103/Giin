# -*- coding: utf-8 -*-
"""Unit tests for Wave 1 (CR-VR-01) name normalization, noise blocking, and L2 cleanup."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.cleansing.name import (
    clean_name,
    collapse_japanese_internal_spaces,
    collapse_stuttered_name,
    normalize_wave1_display_name,
    strip_wave1_name_noise,
)
from pipeline.core_etl import (
    _is_ditto_token,
    _is_non_entity_reference_name,
    _is_subtotal_leak_name,
)
from pipeline.entity_id.registry import init_cluster_schema, init_entity_schema
from scripts.clean_entities_wave1_l2 import run_wave1_cleanup


class TestWave1NameRules(unittest.TestCase):
    def test_japanese_internal_space_removal_incl_individuals(self) -> None:
        self.assertEqual(collapse_japanese_internal_spaces("赤 松 健"), "赤松健")
        self.assertEqual(collapse_japanese_internal_spaces("夕張 太郎"), "夕張太郎")
        self.assertEqual(
            collapse_japanese_internal_spaces("株式会社ニトリホールディング ス"),
            "株式会社ニトリホールディングス",
        )
        self.assertEqual(
            collapse_japanese_internal_spaces("セブンイレブン衆議院第二議員 会館店"),
            "セブンイレブン衆議院第二議員会館店",
        )
        # Preserve ASCII word spaces
        self.assertEqual(collapse_japanese_internal_spaces("NTT DATA"), "NTT DATA")
        self.assertEqual(clean_name("赤 松 健").cleaned_text, "赤松健")
        self.assertEqual(clean_name("NTT DATA").cleaned_text, "NTT DATA")

    def test_stuttered_and_doubled_names(self) -> None:
        self.assertEqual(collapse_stuttered_name("小西さくら小西さくら"), "小西さくら")
        self.assertEqual(
            collapse_stuttered_name("株式会社ジートラスト 株式会社ジートラスト"),
            "株式会社ジートラスト",
        )
        self.assertEqual(
            normalize_wave1_display_name(
                "国民民主党本部国民民主党本部 198国民民主党本部 198国民民主党本部 199国民民主党本部 198国民民主党本部国民民主党本部 198 198 198 198 198 198"
            ),
            "国民民主党本部",
        )
        self.assertEqual(
            normalize_wave1_display_name("〃 日本共産党南部地区委員会"),
            "日本共産党南部地区委員会",
        )

    def test_prefix_suffix_noise_stripping(self) -> None:
        self.assertEqual(strip_wave1_name_noise("滝本美保子 一"), "滝本美保子")
        self.assertEqual(
            strip_wave1_name_noise("55自由民主党沖縄県南城市区第一支部"),
            "自由民主党沖縄県南城市区第一支部",
        )
        self.assertEqual(strip_wave1_name_noise("参政党本部交付金"), "参政党本部")
        self.assertEqual(
            strip_wave1_name_noise("自由民主党岐阜県参議院選挙区第一支部支部長若井敦子"),
            "自由民主党岐阜県参議院選挙区第一支部",
        )
        self.assertEqual(
            strip_wave1_name_noise("自由民主党山梨県支部連合会_11teiki07_1"),
            "自由民主党山梨県支部連合会",
        )
        self.assertEqual(
            strip_wave1_name_noise("自由民主党兵庫県第三選挙区支部(000138)"),
            "自由民主党兵庫県第三選挙区支部",
        )

    def test_extended_ditto_and_garbage_detectors(self) -> None:
        for tok in ("上同", "同上上同一", "一一", "〃 11", '〃 〃 " 〃', "(1911) 〃 it t 〃 〃 bt t 〃 〃 〃 19.00"):
            self.assertTrue(_is_ditto_token(tok), tok)
        self.assertFalse(_is_ditto_token("〃 日本共産党南部地区委員会"))

        for sub in ("(計)", "(内訳)", "この項の小言", "政党交付金", "政党支部交付金 (国民部支部交付交", "そ 他 害 附", "こ の (a)", "1丁番方 3 4 5", "(19) (19)"):
            self.assertTrue(_is_subtotal_leak_name(sub), sub)

        for gar in ("7.8.15", "2,000ー 1,000", "50,0000 円", "3", "H", "五", "a at", "31 32 33 34 35 36 37 38 39 [ 40] }41{ 44二", "CONTLCONTENGMRTRTNNTRTNTTRTNNT", "11.000.000100SSoaei ee e otirn"):
            self.assertTrue(_is_non_entity_reference_name(gar), gar)

        # Real names must not be flagged
        for ok in ("赤松健", "株式会社ニトリホールディングス", "NTT DATA", "自由民主党本部"):
            self.assertFalse(_is_subtotal_leak_name(ok), ok)
            self.assertFalse(_is_non_entity_reference_name(ok), ok)

    def test_l2_wave1_cleanup_script(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "base.db"
            conn = sqlite3.connect(str(db))
            init_entity_schema(conn, is_private=True)
            init_cluster_schema(conn)
            now = "2026-12-19T00:00:00Z"
            conn.executemany(
                "INSERT INTO entities (entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, corporate_number, private_address_key, status, merged_into_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("P000000000001", "individual", "赤 松 健", "赤松健", "東京都", "13", "", "", "", "", "active", "", now, now),
                    ("P000000000002", "individual", "赤松健", "赤松健", "東京都", "13", "", "", "", "", "active", "", now, now),
                    ("P000000000003", "individual", "赤松健", "赤松健", "大阪府", "27", "", "", "", "", "active", "", now, now),
                    ("U000000000001", "unidentified_corp", "小西さくら小西さくら", "小西さくら小西さくら", "兵庫県", "28", "", "", "", "", "active", "", now, now),
                    ("D000000000099", "political_org", "この項の小言", "この項の小言", "", "00", "", "", "", "", "active", "", now, now),
                ],
            )
            conn.execute(
                "CREATE TABLE form_07_donations (id INTEGER PRIMARY KEY, report_uid INTEGER, page_no INTEGER, row_index INTEGER, cleaned_name TEXT, name_entity_key TEXT, entity_id TEXT)"
            )
            conn.executemany(
                "INSERT INTO form_07_donations VALUES (?,?,?,?,?,?,?)",
                [
                    (1, 10, 1, 1, "赤 松 健", "赤松健", "P000000000001"),
                    (2, 10, 1, 2, "同上上同一", "同上上同一", None),
                    (3, 10, 1, 3, "この項の小言", "この項の小言", "D000000000099"),
                ],
            )
            conn.commit()
            conn.close()

            stats = run_wave1_cleanup(str(db), execute=True)
            self.assertEqual(stats["ditto_inherited"]["form_07_donations"], 1)
            self.assertEqual(stats["garbage_detail_nulled"]["form_07_donations"], 1)
            # Only P000000000001 and P000000000002 (same pref 13) should merge; Osaka (27) stays separate
            self.assertEqual(stats["entities_merged"], 1)
            self.assertEqual(stats["garbage_entities_deactivated"], 1)

            chk = sqlite3.connect(str(db))
            self.assertEqual(chk.execute("SELECT canonical_name FROM entities WHERE entity_id='P000000000001'").fetchone()[0], "赤松健")
            self.assertEqual(chk.execute("SELECT canonical_name FROM entities WHERE entity_id='U000000000001'").fetchone()[0], "小西さくら")
            self.assertEqual(chk.execute("SELECT status FROM entities WHERE entity_id='D000000000099'").fetchone()[0], "merged")
            self.assertEqual(chk.execute("SELECT cleaned_name, entity_id FROM form_07_donations WHERE id=2").fetchone(), ("赤松健", "P000000000001"))
            self.assertIsNone(chk.execute("SELECT entity_id FROM form_07_donations WHERE id=3").fetchone()[0])
            chk.close()


if __name__ == "__main__":
    unittest.main()
