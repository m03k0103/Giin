# -*- coding: utf-8 -*-
"""Unit & integration tests for 13-digit unified entity IDs, NTA local index, promotion/merge, and two-tier DB sync."""

import csv
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.base_db import init_base_db_schema
from pipeline.core_schema import init_core_schema
from pipeline.entity_id import (
    LocalNtaCorporateResolver,
    batch_promote_unidentified_corps,
    build_nta_index_from_zip,
    classify_entity_id,
    compute_corporate_check_digit,
    init_entity_schema,
    is_valid_corporate_number,
    is_valid_entity_id,
    promote_or_merge_entity,
    register_or_get_entity,
    resolve_entity_id,
)
from pipeline.entity_id.nta_index import DEFAULT_NTA_INDEX_DB_PATH
from pipeline.entity_id.registry import (
    ensure_entities_allow_party,
    register_party_entity,
    resolve_unique_entity_id,
    sync_clusters_from_entities,
)
from pipeline.exporters import export_public_db


class EntityIdArchitectureTest(unittest.TestCase):
    """Covers NTA check digit, 5-prefix sequence IDs, ZIP resolver, promotions, and private/public sync."""

    def test_check_digit_and_entity_id_classification(self):
        # Official active corporate numbers verified from NTA data
        self.assertTrue(is_valid_corporate_number("4010005002276"))  # 自由民主党
        self.assertTrue(is_valid_corporate_number("1180301018771"))  # トヨタ自動車株式会社
        self.assertEqual(compute_corporate_check_digit("180301018771"), "1")
        # Tampered check digit or body digit must fail
        self.assertFalse(is_valid_corporate_number("5010005002276"))
        self.assertFalse(is_valid_corporate_number("4010005002277"))
        self.assertFalse(is_valid_corporate_number("0010005002276"))

        for eid, expected in (
            ("4010005002276", "corporation"),
            ("D000000000001", "political_org"),
            ("U000000000042", "unidentified_corp"),
            ("M000000000712", "politician"),
            ("P000000009999", "individual"),
        ):
            self.assertEqual(len(eid), 13)
            self.assertTrue(is_valid_entity_id(eid))
            self.assertEqual(classify_entity_id(eid), expected)

        for bad in ("X000000000001", "P000001", "P00000000000A", "1234567890123"):
            self.assertFalse(is_valid_entity_id(bad))

    def test_synthetic_zip_index_builder_and_unambiguous_resolver(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = os.path.join(tmp, "nta_sample.zip")
            idx_path = os.path.join(tmp, "nta_idx.db")
            # Build valid NTA CSV rows (col 1=corpNo, 6=name, 8=kind, 9=pref, 10=city, 11=street, 15=post, 18=close, 23=latest)
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            base_row = [""] * 24
            # Active corp unique
            r1 = list(base_row)
            r1[1], r1[6], r1[8], r1[9], r1[10], r1[23] = "1180301018771", "トヨタ自動車株式会社", "301", "愛知県", "豊田市", "1"
            w.writerow(r1)
            # Duplicate corp name across two prefectures
            r2 = list(base_row)
            r2[1], r2[6], r2[8], r2[9], r2[10], r2[23] = "4010005002276", "テスト商事株式会社", "301", "東京都", "千代田区", "1"
            w.writerow(r2)
            r3 = list(base_row)
            r3[1], r3[6], r3[8], r3[9], r3[10], r3[23] = "8011105001478", "テスト商事株式会社", "301", "大阪府", "大阪市", "1"
            w.writerow(r3)
            # Stale history row (latest='0') must be ignored
            r4 = list(base_row)
            r4[1], r4[6], r4[8], r4[9], r4[10], r4[23] = "7011005000655", "古い履歴株式会社", "301", "東京都", "渋谷区", "0"
            w.writerow(r4)

            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("sample.csv", buf.getvalue().encode("cp932"))

            stats = build_nta_index_from_zip(zip_path=zip_path, index_db_path=idx_path)
            self.assertEqual(stats["total_indexed"], 3)

            resolver = LocalNtaCorporateResolver(index_db_path=idx_path)
            try:
                self.assertEqual(resolver.resolve_corporate_number("(株)トヨタ自動車"), "1180301018771")
                # Without prefecture, ambiguous name returns None (forces safe U-ID allocation)
                self.assertIsNone(resolver.resolve_corporate_number("テスト商事株式会社"))
                # With prefecture, unambiguously resolves
                self.assertEqual(resolver.resolve_corporate_number("テスト商事株式会社", prefecture="大阪府"), "8011105001478")
                # latest=0 ignored
                self.assertIsNone(resolver.resolve_corporate_number("古い履歴株式会社"))
            finally:
                resolver.close()

    def test_real_nta_index_party_and_corporate_resolution(self):
        if not os.path.exists(DEFAULT_NTA_INDEX_DB_PATH):
            self.skipTest("Full local NTA index DB not built on this machine")
        resolver = LocalNtaCorporateResolver(index_db_path=DEFAULT_NTA_INDEX_DB_PATH)
        try:
            self.assertEqual(resolver.resolve_corporate_number("自由民主党"), "4010005002276")
            self.assertEqual(resolver.resolve_corporate_number("日本維新の会"), "9120005018298")  # active over closed 2016-10-12
            self.assertEqual(resolver.resolve_corporate_number("国民民主党"), "1010005032359")
            self.assertEqual(resolver.resolve_corporate_number("(株)トヨタ自動車"), "1180301018771")
        finally:
            resolver.close()

    def test_five_prefixes_dedup_promotion_alias_chain_and_public_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            base_db = os.path.join(tmp, "base.db")
            pub_db = os.path.join(tmp, "public.db")

            conn = sqlite3.connect(base_db)
            conn.row_factory = sqlite3.Row
            try:
                init_base_db_schema(conn)
                # 1. Allocate all 5 entity classes
                corp_id = register_or_get_entity(
                    conn,
                    entity_type="corporation",
                    canonical_name="自由民主党",
                    entity_key="自由民主党",
                    corporate_number="4010005002276",
                )
                d_id = register_or_get_entity(
                    conn,
                    entity_type="political_org",
                    canonical_name="新時代政策研究会",
                    entity_key="新時代政策研究会",
                    pref_code="00",
                )
                u_id = register_or_get_entity(
                    conn,
                    entity_type="corporation",
                    canonical_name="未特定商事株式会社",
                    entity_key="未特定商事株式会社",
                    prefecture="愛知県",
                )
                m_id = register_or_get_entity(
                    conn,
                    entity_type="politician",
                    canonical_name="高市 早苗",
                    entity_key="高市早苗",
                    diet_member_id="001",
                    prefecture="奈良県",
                )
                p_id = register_or_get_entity(
                    conn,
                    entity_type="individual",
                    canonical_name="山田 太郎",
                    entity_key="山田太郎",
                    prefecture="東京都",
                    address_key="東京都千代田区永田町1-1-1",
                    occupation="会社員",
                )
                # Same individual (same name + address_key) reuses exact P ID; different address splits cleanly
                p_same = register_or_get_entity(
                    conn,
                    entity_type="individual",
                    canonical_name="山田 太郎",
                    entity_key="山田太郎",
                    prefecture="東京都",
                    address_key="東京都千代田区永田町1-1-1",
                    occupation="会社員",
                )
                p_other = register_or_get_entity(
                    conn,
                    entity_type="individual",
                    canonical_name="山田 太郎",
                    entity_key="山田太郎",
                    prefecture="大阪府",
                    address_key="大阪府大阪市北区1-2-3",
                    occupation="会社員",
                )

                self.assertEqual(corp_id, "4010005002276")
                self.assertEqual(d_id, "D000000000001")
                self.assertEqual(u_id, "U000000000001")
                self.assertEqual(m_id, "M000000000001")
                self.assertEqual(p_id, "P000000000001")
                self.assertEqual(p_same, p_id)
                self.assertEqual(p_other, "P000000000002")

                # Promote U000000000001 -> corporate number 1180301018771 via batch_promote_unidentified_corps
                class StubResolver:
                    def resolve_corporate_number(self, name: str, prefecture: str = "", address: str = ""):
                        return "1180301018771" if "未特定商事" in name else None

                batch_res = batch_promote_unidentified_corps(conn, StubResolver())
                self.assertEqual(batch_res["promoted"], 1)
                self.assertEqual(resolve_entity_id(conn, u_id), "1180301018771")

                # Promote P000000000002 -> M000000000001
                promote_or_merge_entity(conn, p_other, m_id, reason="individual_identified_as_politician")
                self.assertEqual(resolve_entity_id(conn, p_other), m_id)

                # Stage 4: initialize core_* & 1-hop entity_clusters after entity promotions
                init_core_schema(conn)
                sync_clusters_from_entities(conn)
                self.assertEqual(resolve_unique_entity_id(conn, u_id), "1180301018771")
                self.assertEqual(resolve_unique_entity_id(conn, p_other), m_id)

                # Populate SSoT core_* rows referencing u_id and p_other (kept immutable; v_public_* resolves via entity_clusters)
                conn.execute(
                    "INSERT INTO core_prefectures (pref_code, pref_name, region) VALUES ('00', '総務省（全国）', '全国')"
                )
                conn.execute(
                    "INSERT INTO core_organizations (entity_id, org_name, org_category, pref_code) VALUES (?, '新時代政策研究会', '資金管理団体', '00')",
                    (d_id,),
                )
                conn.execute(
                    "INSERT INTO core_reports (report_uid, org_entity_id, fiscal_year, fiscal_year_label) VALUES (1, ?, 'R7', '令和7年')",
                    (d_id,),
                )
                conn.execute(
                    "INSERT INTO core_income_lines (line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, payer_address, amount) VALUES ('inc_1', 1, 7, ?, '個人', '寄附', '高市 候補', '奈良県1-1', 50000)",
                    (p_other,),
                )
                conn.execute(
                    "INSERT INTO core_expense_lines (line_uid, report_uid, form_no, expense_group, category, payee_name, payee_address, recipient_type, payee_entity_id, amount) VALUES ('exp_1', 1, 14, '経常経費', '備品・消耗品費', '未特定商事株式会社', '愛知県豊田市1-1', '法人その他の団体', ?, 10000)",
                    (u_id,),
                )
                conn.commit()
            finally:
                conn.close()

            # Export to public DB and verify private_address_key / payer_address / payee_address are physically removed while unique_entity_id/redirects remain
            export_res = export_public_db(base_db, pub_db)
            self.assertGreaterEqual(export_res["counts"]["entities"], 4)
            pub_conn = sqlite3.connect(pub_db)
            try:
                ent_cols = {r[1] for r in pub_conn.execute("PRAGMA table_info(entities)").fetchall()}
                self.assertNotIn("private_address_key", ent_cols)
                self.assertNotIn("entity_id", ent_cols)
                self.assertIn("unique_entity_id", ent_cols)
                inc_cols = {r[1] for r in pub_conn.execute("PRAGMA table_info(income_lines)").fetchall()}
                self.assertNotIn("payer_address", inc_cols)
                redir_u = pub_conn.execute(
                    "SELECT new_unique_entity_id FROM unique_entity_redirects WHERE old_unique_entity_id=?",
                    (u_id,),
                ).fetchone()
                self.assertEqual(redir_u[0], "1180301018771")
                redir_p = pub_conn.execute(
                    "SELECT new_unique_entity_id FROM unique_entity_redirects WHERE old_unique_entity_id=?",
                    (p_other,),
                ).fetchone()
                self.assertEqual(redir_p[0], m_id)
                pub_inc = pub_conn.execute("SELECT donor_unique_entity_id FROM income_lines WHERE line_uid='inc_1'").fetchone()
                self.assertEqual(pub_inc[0], m_id)
                pub_exp = pub_conn.execute("SELECT payee_unique_entity_id FROM expense_lines WHERE line_uid='exp_1'").fetchone()
                self.assertEqual(pub_exp[0], "1180301018771")
                pub_p = pub_conn.execute("SELECT unique_entity_id FROM entities WHERE unique_entity_id=?", (p_id,)).fetchone()
                self.assertIsNotNone(pub_p)
            finally:
                pub_conn.close()


class TestEntityRegistryParty(unittest.TestCase):
    def test_register_party_entity_distinct_from_political_org(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            init_entity_schema(conn, is_private=True)
            pid1 = register_party_entity(conn, "自民", "自由民主党")
            pid2 = register_party_entity(conn, "自民", "自由民主党")
            self.assertEqual(pid1, pid2)
            self.assertTrue(pid1.startswith("D"))
            self.assertEqual(len(pid1), 13)

            row = conn.execute(
                "SELECT entity_type, canonical_name FROM entities WHERE entity_id = ?",
                (pid1,),
            ).fetchone()
            self.assertEqual(row, ("party", "自由民主党"))

            hq_id = register_or_get_entity(
                conn,
                entity_type="political_org",
                canonical_name="自由民主党",
                entity_key="自由民主党",
                pref_code="00",
            )
            self.assertNotEqual(pid1, hq_id)
            self.assertTrue(hq_id.startswith("D"))
        finally:
            conn.close()

    def test_ensure_entities_allow_party_migrates_legacy_check(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(
                """
                CREATE TABLE entity_sequences (
                    prefix TEXT PRIMARY KEY CHECK (prefix IN ('D', 'U', 'M', 'P')),
                    next_seq INTEGER NOT NULL DEFAULT 1
                );
                INSERT INTO entity_sequences VALUES ('D', 2), ('U', 1), ('M', 1), ('P', 1);
                CREATE TABLE entities (
                    entity_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL CHECK (
                        entity_type IN ('corporation', 'political_org', 'unidentified_corp', 'politician', 'individual')
                    ),
                    canonical_name TEXT NOT NULL,
                    entity_key TEXT NOT NULL DEFAULT '',
                    prefecture TEXT NOT NULL DEFAULT '',
                    pref_code TEXT NOT NULL DEFAULT '00',
                    occupation TEXT NOT NULL DEFAULT '',
                    diet_member_id TEXT DEFAULT '',
                    corporate_number TEXT DEFAULT '',
                    private_address_key TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged')),
                    merged_into_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE entity_id_aliases (
                    old_entity_id TEXT PRIMARY KEY,
                    new_entity_id TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    merged_at TEXT NOT NULL
                );
                INSERT INTO entities VALUES (
                    'D000000000001', 'political_org', '既存政治団体', '既存政治団体',
                    '東京都', '13', '', '', '', 'addrkey', 'active', '',
                    '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                );
                """
            )

            self.assertTrue(ensure_entities_allow_party(conn))
            self.assertFalse(ensure_entities_allow_party(conn))

            cnt = conn.execute("SELECT COUNT(*), MAX(private_address_key) FROM entities").fetchone()
            self.assertEqual(cnt, (1, "addrkey"))

            pid = register_party_entity(conn, "公明", "公明党")
            self.assertTrue(pid.startswith("D"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0], 2)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
