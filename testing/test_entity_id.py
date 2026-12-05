# -*- coding: utf-8 -*-
"""Unit & integration tests for 13-digit unified entity IDs, NTA local index, promotion/merge, and two-tier DB sync."""

import csv
import io
import os
import sqlite3
import tempfile
import unittest
import zipfile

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
import political_funds_db as pfdb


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
            priv_db = os.path.join(tmp, "private.db")
            pub_db = os.path.join(tmp, "public.db")

            conn = pfdb.init_db(priv_db, is_private=True)
            try:
                pfdb.seed_prefectures(conn)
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

                # Populate referencing rows so cascading promotion updates all foreign references
                conn.execute(
                    "INSERT INTO politicians (diet_member_id, name, office_type, entity_id) VALUES ('001', '高市 早苗', '衆', ?)",
                    (m_id,),
                )
                conn.execute(
                    "INSERT INTO organizations (org_name, pref_code, entity_id) VALUES ('新時代政策研究会', '00', ?)",
                    (d_id,),
                )
                org_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO reports (org_id, fiscal_year, pdf_url) VALUES (?, 'R7', 'https://example.com/r7.pdf')",
                    (org_id,),
                )
                rep_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO donors (donor_key, donor_type, donor_name, full_address, entity_id) VALUES ('corp_unknown', '法人', '未特定商事株式会社', '愛知県豊田市1-1', ?)",
                    (u_id,),
                )
                conn.execute(
                    "INSERT INTO income_details (report_id, donor_type, category, payer_name, payer_address, amount, donor_entity_id) VALUES (?, '個人', '寄附', '高市 候補', '奈良県1-1', 50000, ?)",
                    (rep_id, p_other),
                )
                conn.execute(
                    "INSERT INTO expense_details (report_id, category, payee_name, payee_address, amount, payee_entity_id) VALUES (?, '経常経費', '未特定商事株式会社', '愛知県豊田市1-1', 10000, ?)",
                    (rep_id, u_id),
                )
                conn.commit()

                # Promote U000000000001 -> corporate number 1180301018771 via batch_promote_unidentified_corps
                class StubResolver:
                    def resolve_corporate_number(self, name: str, prefecture: str = "", address: str = ""):
                        return "1180301018771" if "未特定商事" in name else None

                batch_res = batch_promote_unidentified_corps(conn, StubResolver())
                self.assertEqual(batch_res["promoted"], 1)
                self.assertGreaterEqual(batch_res["cascaded_rows"], 2)
                self.assertEqual(resolve_entity_id(conn, u_id), "1180301018771")

                # Verify cascade into donors and expense_details
                donor_eid = conn.execute("SELECT entity_id FROM donors WHERE donor_key='corp_unknown'").fetchone()[0]
                exp_eid = conn.execute("SELECT payee_entity_id FROM expense_details WHERE report_id=?", (rep_id,)).fetchone()[0]
                self.assertEqual(donor_eid, "1180301018771")
                self.assertEqual(exp_eid, "1180301018771")

                # Promote P000000000002 -> M000000000001
                promote_or_merge_entity(conn, p_other, m_id, reason="individual_identified_as_politician")
                self.assertEqual(resolve_entity_id(conn, p_other), m_id)
                inc_eid = conn.execute("SELECT donor_entity_id FROM income_details WHERE report_id=?", (rep_id,)).fetchone()[0]
                self.assertEqual(inc_eid, m_id)
                conn.commit()
            finally:
                conn.close()

            # Export to public DB and verify private_address_key is physically removed while IDs/aliases remain
            export_counts = pfdb.export_public_db(priv_db, pub_db, linked_or_parsed_only=False)
            self.assertGreaterEqual(export_counts["entities"], 4)
            pub_conn = sqlite3.connect(pub_db)
            try:
                ent_cols = {r[1] for r in pub_conn.execute("PRAGMA table_info(entities)").fetchall()}
                self.assertNotIn("private_address_key", ent_cols)
                self.assertEqual(resolve_entity_id(pub_conn, u_id), "1180301018771")
                self.assertEqual(resolve_entity_id(pub_conn, p_other), m_id)
                pub_p = pub_conn.execute("SELECT entity_id FROM entities WHERE entity_id=?", (p_id,)).fetchone()
                self.assertIsNotNone(pub_p)
            finally:
                pub_conn.close()
