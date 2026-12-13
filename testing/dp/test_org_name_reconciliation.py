# -*- coding: utf-8 -*-
"""Regression and guard tests for political org name cleaning and cluster reconciliation."""

import sqlite3
import unittest

from pipeline.core_etl import reconcile_political_org_clusters
from pipeline.core_schema import init_core_schema
from pipeline.entity_id.registry import sync_clusters_from_entities
from pipeline.org_matching import (
    build_political_org_reconcile_key,
    clean_listed_org_name,
    normalize_political_org_ocr_name,
    strip_japanese_ocr_spaces,
)


class CleanListedOrgNameTests(unittest.TestCase):
    def test_strips_prefectural_filename_prefixes_and_suffixes(self) -> None:
        cases = [
            ("1014_自由民主党北海道第四選挙区支部", "自由民主党北海道第四選挙区支部"),
            ("自由民主党山梨県支部連合会_11teiki07_1", "自由民主党山梨県支部連合会"),
            ("自由民主党小菅村支部_027teiki03", "自由民主党小菅村支部"),
            ("自由民主党富山県第一選挙区支部_r7-4770", "自由民主党富山県第一選挙区支部"),
            ("日本共産党山口県委員会(1_2)", "日本共産党山口県委員会"),
            ("日本共産党山口県委員会(2_2)", "日本共産党山口県委員会"),
            ("自由民主党四万十市支部_file_202611242121347_1", "自由民主党四万十市支部"),
            ("国民民主党福岡県第5区総支部_6-r81127-1r8seitou001", "国民民主党福岡県第5区総支部"),
            ("譲友会_07ac0108", "譲友会"),
            ("すえよしあや応援会_2227", "すえよしあや応援会"),
            ("古庄はるとも後援会(資)_2281046", "古庄はるとも後援会"),
            ("21大志会_21", "21大志会"),
            ("yamatoumi_yamatoumi", "yamatoumi"),
            ("あいば敦子後援会_unnamed", "あいば敦子後援会"),
            ("自由民主党兵庫県第三選挙区支部(000138)", "自由民主党兵庫県第三選挙区支部"),
            ("関よしひろ後援会（001234）", "関よしひろ後援会"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(clean_listed_org_name(raw), expected)

    def test_preserves_normal_org_names(self) -> None:
        normals = [
            "林芳正を支える会",
            "21世紀を拓く会",
            "自由民主党愛知県第八選挙区支部",
            "NPO法人 環境政策研究会",
        ]
        for nm in normals:
            with self.subTest(nm=nm):
                self.assertEqual(clean_listed_org_name(nm), nm)


class PoliticalOrgOcrNormTests(unittest.TestCase):
    def test_strip_japanese_ocr_spaces_preserves_latin_spaces(self) -> None:
        self.assertEqual(
            strip_japanese_ocr_spaces("自由民主党静岡県参議院選 挙又第一支部"),
            "自由民主党静岡県参議院選挙又第一支部",
        )
        self.assertEqual(
            strip_japanese_ocr_spaces("自由民主党三重県第四選挙区支 部"),
            "自由民主党三重県第四選挙区支部",
        )
        self.assertEqual(
            strip_japanese_ocr_spaces("NPO法人 ABC Project"),
            "NPO法人 ABC Project",
        )

    def test_normalize_and_reconcile_key(self) -> None:
        self.assertEqual(
            build_political_org_reconcile_key("自臼民主党東京都墨田区第 二一八支部"),
            "自由民主党東京都墨田区第二十八支部",
        )
        self.assertEqual(
            build_political_org_reconcile_key("自由民主党静岡県参議院選 挙又第一支部"),
            "自由民主党静岡県参議院選挙区第一支部",
        )
        self.assertEqual(
            build_political_org_reconcile_key("自由民主覚京都付支部連合会"),
            "自由民主党京都府支部連合会",
        )
        self.assertEqual(
            build_political_org_reconcile_key("自由民主党目黑総支部"),
            "自由民主党目黒総支部",
        )


class ReconcilePoliticalOrgClustersTests(unittest.TestCase):
    def _setup_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        init_core_schema(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS entities (
                entity_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                canonical_name TEXT NOT NULL,
                entity_key TEXT NOT NULL,
                prefecture TEXT DEFAULT '',
                pref_code TEXT DEFAULT '00',
                occupation TEXT DEFAULT '',
                diet_member_id TEXT DEFAULT '',
                corporate_number TEXT DEFAULT '',
                private_address_key TEXT DEFAULT '',
                status TEXT DEFAULT 'active',
                merged_into_id TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        return conn

    def _add_entity(self, conn: sqlite3.Connection, eid: str, name: str, pref_code: str = "00") -> None:
        conn.execute(
            "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, pref_code, status, created_at, updated_at) VALUES (?, 'political_org', ?, ?, ?, 'active', '2026-12-13T00:00:00Z', '2026-12-13T00:00:00Z')",
            (eid, name, name, pref_code),
        )

    def _add_org(self, conn: sqlite3.Connection, eid: str, name: str, pref_code: str) -> None:
        self._add_entity(conn, eid, name, pref_code)
        conn.execute(
            "INSERT INTO core_organizations(entity_id, org_name, org_category, pref_code) VALUES (?, ?, '政党の支部', ?)",
            (eid, name, pref_code),
        )

    def test_exact_fuzzy_and_safety_guards(self) -> None:
        conn = self._setup_db()
        try:
            # Canonical filing organizations
            self._add_org(conn, "D000000008884", "自由民主党新宿総支部", "13")
            self._add_org(conn, "D000000022275", "自由民主党東京都墨田区第二十八支部", "13")
            self._add_org(conn, "D000000007774", "自由民主党愛知県第八選挙区支部", "23")
            self._add_org(conn, "D000000023673", "自由民主党兵庫県第八選挙区支部", "00")
            self._add_org(conn, "D000000025632", "自由民主党北海道第四選挙区支部", "01")
            self._add_org(conn, "D000000006415", "自由民主党静岡県参議院選挙区第一支部", "22")
            self._add_org(conn, "D000000000134", "自由民主党朝日町支部", "24")
            self._add_org(conn, "D000000020843", "自由民主党朝日町支部", "16")
            self._add_org(conn, "D000000002368", "自由民主党千葉県茂原市第三支部", "12")
            self._add_org(conn, "D000000008987", "自由民主党多摩総支部", "13")

            # Counterparty entities (including OCR errors and guard cases)
            self._add_entity(conn, "D000000008889", "自由民主党新福総支部", "13")
            self._add_entity(conn, "D000000008596", "自臼民主党東京都墨田区第 二一八支部", "00")
            self._add_entity(conn, "D000000007937", "自由民主党資和県第八選挙団支部", "00")
            self._add_entity(conn, "D000000001112", "自由民主党北海道第四選挙区支部", "00")
            self._add_entity(conn, "D000000006419", "自由民主党静岡県参議院選 挙又第一支部", "00")
            # Ambiguous multi-prefecture name without pref_code -> MUST NOT MERGE
            self._add_entity(conn, "D000000090001", "自由民主党朝日町支部", "00")
            # Same-party different district number -> MUST NOT MERGE
            self._add_entity(conn, "D000000090002", "自由民主党兵庫県第五選挙区支部", "28")
            # Real municipality conflict -> MUST NOT MERGE
            self._add_entity(conn, "D000000090003", "自由民主党千葉県市原市第三支部", "12")
            self._add_entity(conn, "D000000090004", "自由民主党奧多摩総支部", "13")

            # Report + income line proving Aichi tx_pref for D000000007937
            conn.execute(
                "INSERT INTO core_reports(report_uid, org_entity_id, fiscal_year, fiscal_year_label) VALUES (1, 'D000000007774', 'R7', '令和7年')"
            )
            conn.execute(
                "INSERT INTO core_income_lines(line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, amount) VALUES ('1-7-1', 1, 7, 'D000000007937', '政治団体', '寄附', '自由民主党資和県第八選挙団支部', 100000)"
            )

            sync_clusters_from_entities(conn)
            stats = reconcile_political_org_clusters(
                conn,
                muni_full={"市原市", "茂原市", "奥多摩町", "多摩市"},
                muni_stems={"市原", "茂原", "奥多摩", "多摩", "朝日"},
            )
            self.assertGreaterEqual(stats["total_merged"], 5)

            clusters = {
                r[0]: r[1]
                for r in conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall()
            }
            # Positive merges
            self.assertEqual(clusters["D000000008889"], "D000000008884")
            self.assertEqual(clusters["D000000008596"], "D000000022275")
            self.assertEqual(clusters["D000000007937"], "D000000007774")
            self.assertEqual(clusters["D000000001112"], "D000000025632")
            self._assert_unchanged = clusters
            self.assertEqual(clusters["D000000006419"], "D000000006415")

            # Safety guards: must stay unmerged
            self.assertEqual(clusters["D000000090001"], "D000000090001")
            self.assertEqual(clusters["D000000090002"], "D000000090002")
            self.assertEqual(clusters["D000000090003"], "D000000090003")
            self.assertEqual(clusters["D000000090004"], "D000000090004")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
