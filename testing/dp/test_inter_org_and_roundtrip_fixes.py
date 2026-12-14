# -*- coding: utf-8 -*-
"""Regression tests for Drop 88 inter-org discrepancy fixes & CR-IR-04 roundtrip cleanup."""

import csv
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.base_db import init_base_db_schema, resolve_report_page_forms
from pipeline.cleansing.abr_geocoder import ParsedAddressParts
from pipeline.core_etl import (
    _is_ditto_token,
    _is_non_entity_reference_name,
    _is_subtotal_leak_name,
    build_core,
    reconcile_political_org_clusters,
)
from pipeline.core_schema import init_core_schema
from pipeline.entity_id.registry import register_or_get_entity, sync_clusters_from_entities
from pipeline.forms import _same_entity_hint, parse_form_detail_grid
from pipeline.org_matching import build_political_org_reconcile_key, normalize_political_org_ocr_name
from scripts.repair_inter_org_and_roundtrip_l2 import export_roundtrip_audit_csv


class _StubAddrResolver:
    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        s = compact_addr or ""
        if "東京都" in s:
            return ParsedAddressParts("東京都", "千代田区", "", s)
        if "愛知県" in s:
            return ParsedAddressParts("愛知県", "名古屋市", "", s)
        return ParsedAddressParts("", "", "", s)


class InterOrgAndRoundtripFixesTests(unittest.TestCase):
    def test_same_entity_hint_rejects_structural_and_pref_conflicts(self) -> None:
        # Must reject cross-branch / cross-prefecture consolidation
        self.assertFalse(
            _same_entity_hint(
                {"payer_or_payee": "自由民主党秋田県委員会", "address": "秋田市山王1-1"},
                {"payer_or_payee": "日本共産党中央委員会", "address": "東京都渋谷区千駄ヶ谷4-26-7"},
            )
        )
        self.assertFalse(
            _same_entity_hint(
                {"payer_or_payee": "自由民主党千葉県第1区支部", "address": "千葉市中央区1-1"},
                {"payer_or_payee": "自由民主党千葉県第2区支部", "address": "千葉市中央区1-1"},
            )
        )
        # Same address + minor single-person OCR jitter should still unify
        self.assertTrue(
            _same_entity_hint(
                {"payer_or_payee": "近藤 將", "address": "東京都千代田区永田町1-1"},
                {"payer_or_payee": "將藤近", "address": "東京都千代田区永田町1-1"},
            )
        )

    def test_western_date_not_parsed_as_amount_20_and_five_zero_inflation(self) -> None:
        grid = [
            [("自由民主党東京都連", 0.99), ("500,000", 0.99), ("2024/05/12", 0.99), ("東京都千代田区", 0.99)],
            [("国民民主党", 0.99), ("8,000,00000", 0.99), ("2025/11/03", 0.99), ("東京都港区", 0.99)],
        ]
        rows, _ = parse_form_detail_grid(5, grid)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["amount_candidates"], [500000])
        self.assertEqual(rows[0]["date_str"], "2024/05/12")
        self.assertEqual(rows[1]["amount_candidates"], [8000000])
        self.assertEqual(rows[1]["date_str"], "2025/11/03")

    def test_ocr_variant_norm_and_party_hq_cluster_merge(self) -> None:
        self.assertEqual(normalize_political_org_ocr_name("立憲民主党埼玉県連合金"), "立憲民主党埼玉県連合会")
        self.assertEqual(normalize_political_org_ocr_name("自由民主党新潟縣總支部"), "自由民主党新潟縣総支部")
        self.assertEqual(
            build_political_org_reconcile_key("日本共産党新潟県委員会總連合"),
            build_political_org_reconcile_key("日本共産党新潟県委員会総連合"),
        )

        conn = sqlite3.connect(":memory:")
        try:
            init_base_db_schema(conn)
            init_core_schema(conn)
            eid_hq = "D000000000101"
            eid_party_alias = "D000000000102"
            conn.execute(
                "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, pref_code, status, created_at, updated_at) VALUES (?, 'political_org', '日本維新の会', '日本維新の会', '00', 'active', 'now', 'now')",
                (eid_hq,),
            )
            conn.execute(
                "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, pref_code, status, created_at, updated_at) VALUES (?, 'political_org', '日本維新の会本部', '日本維新の会本部', '27', 'active', 'now', 'now')",
                (eid_party_alias,),
            )
            conn.execute(
                "INSERT INTO core_organizations(entity_id, org_name, org_category, pref_code) VALUES (?, '日本維新の会', '政党', '00')",
                (eid_hq,),
            )
            conn.execute(
                "INSERT INTO core_parties(entity_id, party_name, official_name, color_hex) VALUES ('D000000090001', '維新', '日本維新の会', '#00aa00')"
            )
            sync_clusters_from_entities(conn)
            stats = reconcile_political_org_clusters(conn, muni_full=set(), muni_stems=set())
            self.assertGreaterEqual(stats["total_merged"], 1)
            clusters = dict(conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall())
            self.assertEqual(clusters[eid_party_alias], clusters[eid_hq])
        finally:
            conn.close()

    def test_ditto_inherit_subtotal_leak_skip_and_non_entity_reference(self) -> None:
        self.assertTrue(_is_ditto_token("〃"))
        self.assertTrue(_is_ditto_token("同上"))
        self.assertTrue(_is_subtotal_leak_name("小言十"))
        self.assertTrue(_is_subtotal_leak_name("この頁の計"))
        self.assertTrue(_is_subtotal_leak_name("合合計"))
        self.assertTrue(_is_non_entity_reference_name("別紙明細書"))

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            base_db = str(tdir / "base.db")
            data_js = str(tdir / "data.js")
            member_db_js = str(tdir / "member_name_db.json")
            pages_csv = str(tdir / "pages.csv")
            Path(data_js).write_text("window.DIET_DATA = " + json.dumps({"members": []}, ensure_ascii=False) + ";\n", encoding="utf-8")
            Path(member_db_js).write_text(json.dumps({"lookup_index": {}, "meta": {}}, ensure_ascii=False), encoding="utf-8")
            Path(pages_csv).write_text("都道府県,年度,区分,URL,遷移ルール,備考\n東京都,令和7年,直リンク,https://example.com,DIRECT,\n", encoding="utf-8-sig")

            conn = sqlite3.connect(base_db)
            try:
                init_base_db_schema(conn)
                org_eid = register_or_get_entity(
                    conn, entity_type="political_org", canonical_name="テスト政党支部", entity_key="テスト政党支部", pref_code="13"
                )
                donor_eid = register_or_get_entity(
                    conn, entity_type="corporation", canonical_name="株式会社テスト", entity_key="株式会社テスト", prefecture="東京都", address_key="東京都千代田区1-1"
                )
                conn.execute(
                    "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, org_entity_id, filing_type, revision_no, is_active, created_at, updated_at) VALUES (1, 'R7', '13', 'prefecture', 'R7|13|テスト政党支部|regular|0', 'テスト政党支部', ?, 'regular', 0, 1, 'now', 'now')",
                    (org_eid,),
                )
                conn.execute(
                    "INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, source_pdf_url, registered_at) VALUES (1, 1, 1, 1, 'r7.pdf', 'h', 3, 'https://example.com/r7.pdf', 'now')"
                )
                conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (1, 1, 1, 1, 'done', 'now')")
                conn.execute("INSERT INTO form_01_cover(report_uid, file_id, job_id, page_no, row_index, extracted_at, org_name_raw) VALUES (1, 1, 1, 1, 0, 'now', 'テスト政党支部')")
                conn.execute("INSERT INTO form_02_summary(report_uid, file_id, job_id, page_no, row_index, extracted_at, total_income, income_current_year, total_expense, carry_over_prev, carry_over_next) VALUES (1, 1, 1, 1, 0, 'now', 300000, 300000, 150000, 0, 150000)")
                # Row 0 valid donor, Row 1 ditto, Row 2 leaked subtotal name
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount, address_raw, prefecture, entity_id) VALUES (1, 1, 1, 2, 0, 'now', 'detail', '法人その他の団体', '株式会社テスト', 100000, '東京都千代田区1-1', '東京都', ?)",
                    (donor_eid,),
                )
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount, entity_id) VALUES (1, 1, 1, 2, 1, 'now', 'detail', '法人その他の団体', '〃', 200000, NULL)"
                )
                conn.execute(
                    "INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, amount, entity_id) VALUES (1, 1, 1, 2, 2, 'now', 'detail', '法人その他の団体', '小言十', 300000, NULL)"
                )
                # Expense row with 別紙明細書 -> other_aggregate (is_other_aggregate=1), no entity allocated
                conn.execute(
                    "INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, purpose_raw, amount, payee_name_raw, entity_id) VALUES (1, 1, 1, 3, 0, 'now', 'detail', '組織活動費', '資料費', 150000, '別紙明細書', NULL)"
                )
                conn.commit()

                pre_entities = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
                stats = build_core(
                    conn,
                    fiscal_years=("R7",),
                    data_js_path=data_js,
                    pages_csv_path=pages_csv,
                    member_db_path=member_db_js,
                    overrides_dir=str(tdir / "empty_overrides"),
                    address_resolver=_StubAddrResolver(),
                    progress_every=0,
                )
                post_entities = conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
                self.assertEqual(stats["counterparty_entities_allocated"], 0)
                self.assertEqual(post_entities, pre_entities + stats["parties"])

                inc_rows = conn.execute(
                    "SELECT line_uid, payer_name, donor_entity_id, amount FROM core_income_lines WHERE report_uid = 1 ORDER BY line_uid"
                ).fetchall()
                # Subtotal leak '小言十' must be skipped; ditto row must inherit '株式会社テスト' & donor_eid
                self.assertEqual(len(inc_rows), 2)
                self.assertEqual(inc_rows[1][1], "株式会社テスト")
                self.assertEqual(inc_rows[1][2], donor_eid)
                self.assertEqual(inc_rows[1][3], 200000)

                exp_rows = conn.execute(
                    "SELECT payee_name, recipient_org_entity_id, payee_entity_id, is_other_aggregate FROM core_expense_lines WHERE report_uid = 1"
                ).fetchall()
                self.assertEqual(len(exp_rows), 1)
                self.assertEqual(exp_rows[0][1], "")
                self.assertEqual(exp_rows[0][2], "")
                self.assertEqual(exp_rows[0][3], 1)
            finally:
                conn.close()

    def test_resolve_report_page_forms_drops_attached_second_cover_and_redacted_son7(self) -> None:
        pages_info = [
            {"part_no": 1, "page_no": 1, "detected_form_no": 1, "row_form_no": 1, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            {"part_no": 1, "page_no": 2, "detected_form_no": 2, "row_form_no": 2, "is_attachment": 0, "has_rows": True, "raw_text_hint": ""},
            # Genuine non-duplicate その7 mis-tagged as 15
            {"part_no": 1, "page_no": 3, "detected_form_no": 15, "row_form_no": 15, "is_attachment": 0, "has_rows": True, "raw_text_hint": "寄附の内訳 寄附者の区分 1.個人"},
            {"part_no": 1, "page_no": 4, "detected_form_no": 13, "row_form_no": 13, "is_attachment": 0, "has_rows": True, "raw_text_hint": "支出の総括表"},
            # Redacted address-masked supplement (--- >= 15 hyphens)
            {"part_no": 1, "page_no": 5, "detected_form_no": 15, "row_form_no": 15, "is_attachment": 0, "has_rows": True, "raw_text_hint": "その7 1.個人 -----------------"},
            # Attached second cover after form_01 (must drop trailing attached duplicate pages to 0)
            {"part_no": 1, "page_no": 6, "detected_form_no": 1, "row_form_no": 1, "is_attachment": 0, "has_rows": True, "raw_text_hint": "収支報告書 政治団体の区分 資金管理団体の指定の有無"},
            {"part_no": 1, "page_no": 7, "detected_form_no": 15, "row_form_no": 15, "is_attachment": 0, "has_rows": True, "raw_text_hint": "別紙"},
        ]
        resolved = resolve_report_page_forms(pages_info)
        self.assertEqual(resolved, [1, 2, 7, 13, 0, 0, 0])

    def test_export_roundtrip_audit_csv_two_row_bom_and_classifications(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            init_base_db_schema(conn)
            init_core_schema(conn)
            conn.executemany(
                "INSERT INTO entity_clusters(entity_id, unique_entity_id, updated_at) VALUES (?, ?, ?)",
                [("D001", "D001", "now"), ("D002", "D002", "now"), ("P001", "P001", "now"), ("C001", "C001", "now"), ("D003", "D003", "now")],
            )
            conn.execute("INSERT INTO core_organizations(entity_id, org_name, org_category, pref_code) VALUES ('D001', 'テスト会', '資金管理団体', '13')")
            conn.execute("INSERT INTO core_reports(report_uid, org_entity_id, fiscal_year, fiscal_year_label) VALUES (1, 'D001', 'R7', '令和7年')")
            # 1) statutory_in_kind_donation
            conn.execute(
                "INSERT INTO core_income_lines(line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, amount, transaction_date, is_other_aggregate) VALUES ('1-1', 1, 7, 'P001', '個人', '個人からの寄附', '山田太郎', 100000, '2025-01-10', 0)"
            )
            conn.execute(
                "INSERT INTO core_expense_lines(line_uid, report_uid, form_no, expense_group, category, purpose, payee_name, recipient_type, payee_entity_id, recipient_org_entity_id, amount, transaction_date, is_other_aggregate) VALUES ('1-e1', 1, 15, '政治活動費', '組織活動費', '金銭以外の寄附相当額', '山田太郎', '個人', 'P001', '', 100000, '2025-01-10', 0)"
            )
            # 2) loan_repayment_or_refund
            conn.execute(
                "INSERT INTO core_income_lines(line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, amount, transaction_date, is_other_aggregate) VALUES ('1-2', 1, 7, 'C001', '法人その他の団体', '法人その他の団体からの寄附', '株式会社A', 500000, '2025-02-01', 0)"
            )
            conn.execute(
                "INSERT INTO core_expense_lines(line_uid, report_uid, form_no, expense_group, category, purpose, payee_name, recipient_type, payee_entity_id, recipient_org_entity_id, amount, transaction_date, is_other_aggregate) VALUES ('1-e2', 1, 15, '政治活動費', '政治活動費', '借入金返済', '株式会社A', '法人その他の団体', 'C001', '', 500000, '2025-03-01', 0)"
            )
            # 3) distinct_date_reciprocal_tx
            conn.execute(
                "INSERT INTO core_income_lines(line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, amount, transaction_date, is_other_aggregate) VALUES ('1-3', 1, 7, 'D003', '政治団体', '政治団体からの寄附', '関連支部', 300000, '2025-04-01', 0)"
            )
            conn.execute(
                "INSERT INTO core_expense_lines(line_uid, report_uid, form_no, expense_group, category, purpose, payee_name, recipient_type, payee_entity_id, recipient_org_entity_id, amount, transaction_date, is_other_aggregate) VALUES ('1-e3', 1, 16, '交付金', '交付金', '支部交付金', '関連支部', '政治団体', '', 'D003', 300000, '2025-05-01', 0)"
            )

            with tempfile.TemporaryDirectory() as tmp:
                out_csv = str(Path(tmp) / "roundtrip_audit_R7.csv")
                res = export_roundtrip_audit_csv(conn, out_csv, fiscal_year="R7")
                self.assertEqual(res["total_roundtrips"], 3)
                self.assertEqual(res["by_classification"].get("statutory_in_kind_donation"), 1)
                self.assertEqual(res["by_classification"].get("loan_repayment_or_refund"), 1)
                self.assertEqual(res["by_classification"].get("distinct_date_reciprocal_tx"), 1)
                raw_bytes = Path(out_csv).read_bytes()
                self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
                with open(out_csv, "r", encoding="utf-8-sig", newline="") as f:
                    csv_rows = list(csv.reader(f))
                self.assertEqual(csv_rows[0][0], "fiscal_year")
                self.assertEqual(csv_rows[1][0], "対象会計年度")
                self.assertEqual(len(csv_rows), 5)  # 2 header rows + 3 data rows
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
