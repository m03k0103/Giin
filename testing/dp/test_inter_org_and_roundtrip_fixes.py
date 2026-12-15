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
from pipeline.entity_id.registry import init_entity_schema, register_or_get_entity, resolve_unique_entity_id, sync_clusters_from_entities
from pipeline.entity_resolution.review_workflow import REVIEW_CSV_COLUMNS, apply_approved_merges
from pipeline.forms import _is_standalone_ditto, _same_entity_hint, parse_form_detail_grid
from pipeline.org_matching import build_political_org_reconcile_key, normalize_political_org_ocr_name
from scripts.repair_inter_org_and_roundtrip_l2 import _fix_phase_e_ditto_inherit, export_roundtrip_audit_csv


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

    def test_kyosanto_old_kanji_norm_and_explicit_target_apply_workflow(self) -> None:
        self.assertEqual(normalize_political_org_ocr_name("日本共產党中央委員会"), "日本共産党中央委員会")
        self.assertEqual(
            build_political_org_reconcile_key("日本共產党北海道委員会"),
            build_political_org_reconcile_key("日本共産党北海道委員会"),
        )

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_path = str(tdir / "base.db")
            csv_path = str(tdir / "review.csv")
            conn = sqlite3.connect(db_path)
            try:
                init_entity_schema(conn, is_private=True)
                init_core_schema(conn)
                for eid, etype, nm, cn in (
                    ("1010001112577", "corporation", "日本郵便株式会社", "1010001112577"),
                    ("9011101031552", "corporation", "KDDI株式会社", "9011101031552"),
                    ("U000000009340", "unidentified_corp", "日本郵便株式会社]", ""),
                    ("U000000006070", "unidentified_corp", "NTTファイナンス株式会社 北野耕平 日本郵便株式会社 響不動産リサーチ株式会社", ""),
                    ("U000000006066", "unidentified_corp", "北野耕平 NTTファイナンス株式会社 1 194", ""),
                    ("U000000010185", "unidentified_corp", "KDDIN", ""),
                    ("U000000006565", "unidentified_corp", "KDDI株式会社 <", ""),
                ):
                    conn.execute(
                        "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, prefecture, corporate_number, status, created_at, updated_at) VALUES (?, ?, ?, ?, '東京都', ?, 'active', 'now', 'now')",
                        (eid, etype, nm, nm, cn),
                    )
                sync_clusters_from_entities(conn)
                conn.commit()
            finally:
                conn.close()

            phys = [c[0] for c in REVIEW_CSV_COLUMNS]
            logic = [c[1] for c in REVIEW_CSV_COLUMNS]
            def _make_row(dec: str, kid: str, aid: str, nk: str, na: str) -> list:
                row = ["NULL"] * len(phys)
                row[phys.index("decision")] = dec
                row[phys.index("priority_rank")] = "A"
                row[phys.index("keep_unique_id")] = kid
                row[phys.index("absorb_unique_id")] = aid
                row[phys.index("name_keep")] = nk
                row[phys.index("name_absorb")] = na
                return row

            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(phys)
                w.writerow(logic)
                w.writerow(_make_row("Approve", "1010001112577 ", "U000000009340", "日本郵便株式会社", "日本郵便株式会社]"))
                w.writerow(_make_row("1010001112577", "U000000006070", "U000000006066", "NTTファイナンス株式会社 北野耕平 日本郵便株式会社 響不動産リサーチ株式会社", "北野耕平 NTTファイナンス株式会社 1 194"))
                w.writerow(_make_row("KDDI株式会社", "U000000010185", "U000000006565", "KDDIN", "KDDI株式会社 <"))

            res = apply_approved_merges(csv_path, base_db_path=db_path, execute=True)
            self.assertEqual(res["unresolved_targets"], [])
            self.assertEqual(res["approved_candidates"], 3)
            self.assertEqual(len(res["rejected_by_guard"]), 2)
            conn2 = sqlite3.connect(db_path)
            try:
                self.assertEqual(resolve_unique_entity_id(conn2, "U000000009340"), "1010001112577")
                self.assertEqual(resolve_unique_entity_id(conn2, "U000000010185"), "9011101031552")
                self.assertEqual(resolve_unique_entity_id(conn2, "U000000006565"), "9011101031552")
                # Multi-company concat rows must remain unmerged
                self.assertEqual(resolve_unique_entity_id(conn2, "U000000006070"), "U000000006070")
                self.assertEqual(resolve_unique_entity_id(conn2, "U000000006066"), "U000000006066")
            finally:
                conn2.close()

    def test_ditto_token_and_standalone_quote_inheritance_all_entity_types(self) -> None:
        # Tokens matching standalone ditto across quotes/punctuation/kanji
        for tok in ('"', "”", "“", "″", "'", "''", "’", "‘", "〝", "〞", "〃", "!!", "!", "同上", "上同", ' " '):
            self.assertTrue(_is_ditto_token(tok), f"Expected _is_ditto_token({tok!r}) True")
            self.assertTrue(_is_standalone_ditto(tok), f"Expected _is_standalone_ditto({tok!r}) True")
        # Real names containing quotes or short names must NOT match
        for real_nm in ("株式会社アスカ", '有限会社"栄"', "A株式会社", "林", "123"):
            self.assertFalse(_is_ditto_token(real_nm), f"False positive _is_ditto_token({real_nm!r})")
            self.assertFalse(_is_standalone_ditto(real_nm), f"False positive _is_standalone_ditto({real_nm!r})")

        # Parser: form_07 (individual/corp) and form_04 (no-date)
        def _grid(rows):
            return [[(c, 0.99) for c in r] for r in rows]

        parsed_f07, _ = parse_form_detail_grid(
            7,
            _grid([
                ["山田 太郎", "100,000", "R7/1/10", "東京都千代田区1-1", "会社員"],
                ['"', "100,000", "R7/2/10", '"', "〃"],
                ["株式会社テスト商事", "500,000", "R7/3/1", "大阪府大阪市1-2", ""],
                ["", "50,000", "R7/3/2", "", ""],
                ["”", "200,000", "R7/3/3", "’", ""],
            ]),
        )
        names_07 = [r.get("payer_or_payee") for r in parsed_f07 if r.get("row_kind", "detail") == "detail"]
        self.assertEqual(names_07, ["山田 太郎", "山田 太郎", "株式会社テスト商事", None, "株式会社テスト商事"])

        parsed_f04, _ = parse_form_detail_grid(
            4,
            _grid([
                ["自由民主党本部", "1,000,000", "銀行振込"],
                ['"', "500,000", "銀行振込"],
            ]),
        )
        names_04 = [r.get("payer_or_payee") for r in parsed_f04 if r.get("row_kind", "detail") == "detail"]
        self.assertEqual(names_04, ["自由民主党本部", "自由民主党本部"])

        # L2 Phase E repair: intervening blank row, form_04_loans, category boundary, orphan cleanup
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            init_base_db_schema(conn)
            init_core_schema(conn)
            conn.executemany(
                "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, prefecture, corporate_number, status, created_at, updated_at) VALUES (?, ?, ?, ?, '', '', 'active', 'now', 'now')",
                [
                    ("P_KIUCHI", "individual", "木内 一雅", "木内一雅"),
                    ("D_CHIBA", "political_org", "自由民主党衆議院千葉県第三選挙区支部", "自由民主党衆議院千葉県第三選挙区支部"),
                    ("C_CORP", "unidentified_corp", "テスト商事株式会社", "テスト商事株式会社"),
                    ("D_QUOTE", "political_org", '"', '"'),
                    ("P_QUOTE", "individual", '"', '"'),
                ],
            )
            sync_clusters_from_entities(conn)
            conn.execute(
                "INSERT INTO base_reports(report_uid, fiscal_year, pref_code, jurisdiction_type, report_group_key, org_name_listed, filing_type, revision_no, is_active, created_at, updated_at) VALUES (1317, 'R7', '13', 'prefecture', 'g1', 'テスト会', 'regular', 0, 1, 'now', 'now')"
            )
            conn.execute(
                "INSERT INTO pdf_files(file_id, report_uid, part_no, total_parts, file_path, file_hash, total_pages, registered_at) VALUES (1, 1317, 1, 1, 'a.pdf', 'h1', 1, 'now')"
            )
            conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (1, 1, 1, 7, 'done', 'now')")
            # form_07: individual row, intervening blank-name row, standalone " row, then corp row (must not inherit individual into corp)
            conn.executemany(
                "INSERT INTO form_07_donations(id, report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_category, donor_name_raw, cleaned_name, name_entity_key, address_raw, cleaned_address, prefecture, entity_id, amount) VALUES (?, 1317, 1, 1, 5, ?, 'now', 'detail', ?, ?, ?, ?, ?, ?, ?, ?, 100000)",
                [
                    (1, 0, "1.個人", "木内 一雅", "木内 一雅", "木内一雅", "東京都", "東京都", "東京都", "P_KIUCHI"),
                    (2, 1, "1.個人", None, None, None, None, None, None, None),
                    (3, 2, "1.個人", '"', '"', '"', None, None, None, "P_QUOTE"),
                    (4, 3, "2.法人その他の団体", '"', '"', '"', None, None, None, "D_QUOTE"),
                ],
            )
            # form_15: org row, intervening None row, standalone " row
            conn.executemany(
                "INSERT INTO form_15_political_expenses(id, report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, payee_name_raw, cleaned_name, name_entity_key, address_raw, cleaned_address, prefecture, entity_id, amount) VALUES (?, 1317, 1, 1, 3, ?, 'now', 'detail', ?, ?, ?, ?, ?, ?, ?, 30000)",
                [
                    (10, 0, "自由民主党衆議院千葉県第三選挙区支部", "自由民主党衆議院千葉県第三選挙区支部", "自由民主党衆議院千葉県第三選挙区支部", "千葉県", "千葉県", "千葉県", "D_CHIBA"),
                    (11, 1, None, None, None, None, None, None, None),
                    (12, 2, '"', '"', '"', None, None, None, "D_QUOTE"),
                ],
            )
            # form_04_loans: corp lender + standalone "
            conn.executemany(
                "INSERT INTO form_04_loans(id, report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, lender_name_raw, cleaned_name, name_entity_key, entity_id, amount) VALUES (?, 1317, 1, 1, 4, ?, 'now', 'detail', ?, ?, ?, ?, 500000)",
                [
                    (20, 0, "テスト商事株式会社", "テスト商事株式会社", "テスト商事株式会社", "C_CORP"),
                    (21, 1, '"', '"', '"', None),
                ],
            )
            conn.commit()

            res = _fix_phase_e_ditto_inherit(conn, dry_run=False, commit_batch_size=50)
            self.assertEqual(res["ditto_inherited"], 3)
            self.assertEqual(res["ditto_remaining_no_prev"], 1)  # row 4 cross-category " stayed uninherited
            # Both P_QUOTE and D_QUOTE (fake ditto-only entities) were unlinked/unreferenced -> pruned
            self.assertEqual(res["orphan_ditto_entities_pruned"], 2)

            r3 = conn.execute("SELECT donor_name_raw, cleaned_name, entity_id FROM form_07_donations WHERE id=3").fetchone()
            self.assertEqual((r3["donor_name_raw"], r3["cleaned_name"], r3["entity_id"]), ("木内 一雅", "木内 一雅", "P_KIUCHI"))
            r4 = conn.execute("SELECT donor_name_raw, entity_id FROM form_07_donations WHERE id=4").fetchone()
            self.assertEqual((r4["donor_name_raw"], r4["entity_id"]), ('"', None))
            r12 = conn.execute("SELECT payee_name_raw, entity_id FROM form_15_political_expenses WHERE id=12").fetchone()
            self.assertEqual((r12["payee_name_raw"], r12["entity_id"]), ("自由民主党衆議院千葉県第三選挙区支部", "D_CHIBA"))
            r21 = conn.execute("SELECT lender_name_raw, entity_id FROM form_04_loans WHERE id=21").fetchone()
            self.assertEqual((r21["lender_name_raw"], r21["entity_id"]), ("テスト商事株式会社", "C_CORP"))
            self.assertIsNone(conn.execute("SELECT 1 FROM entities WHERE entity_id='P_QUOTE'").fetchone())
            self.assertIsNone(conn.execute("SELECT 1 FROM entities WHERE entity_id='D_QUOTE'").fetchone())
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
