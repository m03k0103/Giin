# -*- coding: utf-8 -*-
"""Unit tests for Track [DP-InterOrg-Reconciliation] (CR-IR-01..03)."""

import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pipeline.core_etl import build_inter_org_reconciliation
from pipeline.core_schema import init_core_schema
from scripts.reconcile_inter_org_flows import summarize_and_export_inter_org_reconciliation


class InterOrgReconciliationTest(unittest.TestCase):
    def _build_fixture_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_core_schema(conn)

        now = "2026-12-13T00:00:00Z"
        # 5 political_org entities + 1 unparsed/external political_org + 1 corporation (should be ignored)
        entities = [
            ("D000000000001", "political_org", "団体A", "団体a", now, now),
            ("D000000000002", "political_org", "団体B", "団体b", now, now),
            ("D000000000003", "political_org", "団体C", "団体c", now, now),
            ("D000000000004", "political_org", "未報告団体X", "未報告団体x", now, now),
            ("D000000000005", "corporation", "株式会社テスト", "テスト", now, now),
        ]
        conn.executemany(
            "INSERT INTO entities(entity_id, entity_type, canonical_name, entity_key, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            entities,
        )
        for eid, *_ in entities:
            conn.execute("INSERT INTO entity_clusters(entity_id, unique_entity_id, updated_at) VALUES (?, ?, ?)", (eid, eid, now))

        for uid, eid, url in [
            (1, "D000000000001", "https://example.org/a.pdf"),
            (2, "D000000000002", "https://example.org/b.pdf"),
            (3, "D000000000003", "https://example.org/c.pdf"),
        ]:
            conn.execute(
                "INSERT INTO core_organizations(entity_id, org_name, org_category) VALUES (?, ?, 'その他の政治団体')",
                (eid, f"団体{uid}"),
            )
            conn.execute(
                "INSERT INTO core_reports(report_uid, org_entity_id, fiscal_year, fiscal_year_label, pdf_url, parse_status) "
                "VALUES (?, ?, 'R7', '令和7年', ?, 'parsed')",
                (uid, eid, url),
            )

        # Expenses from A (report_uid=1):
        # 1) A -> B: 1,000,000 (will match B income 1,000,000)
        # 2) A -> C: 500,000 (amount_mismatch vs C income 300,000)
        # 3) A -> X: 200,000 (counterparty_report_missing)
        # 4) A -> B (self/small? no let's do B -> C 40,000 = below_50k_threshold)
        # 5) A -> A: 999,999 (self-loop must be excluded)
        # 6) A -> Corp5: 800,000 (corporation must be excluded)
        conn.executemany(
            """
            INSERT INTO core_expense_lines(
                line_uid, report_uid, form_no, expense_group, category, purpose, payee_name,
                recipient_type, recipient_org_entity_id, payee_entity_id, is_other_aggregate, amount
            ) VALUES (?, ?, ?, '政治活動費', '寄附・交付金', '寄附', ?, ?, ?, ?, ?, ?)
            """,
            [
                ("e1", 1, 15, "団体B", "political_org", "D000000000002", "D000000000002", 0, 1000000),
                ("e2", 1, 16, "団体C", "political_org", "D000000000003", "D000000000003", 0, 500000),
                ("e3", 1, 15, "未報告団体X", "political_org", "D000000000004", "D000000000004", 0, 200000),
                ("e4", 2, 15, "団体C", "political_org", "D000000000003", "D000000000003", 0, 40000),
                ("e5", 1, 15, "団体A", "political_org", "D000000000001", "D000000000001", 0, 999999),
                ("e6", 1, 15, "株式会社テスト", "corporation", "", "D000000000005", 0, 800000),
            ],
        )

        # Incomes:
        # 1) B <- A: 1,000,000 (matched)
        # 2) C <- A: 300,000 (both_parsed_amount_mismatch)
        # 3) A <- C: 150,000 (receiver_only AND both parsed > 50k -> both_parsed_omission_or_ocr_suspect)
        conn.executemany(
            """
            INSERT INTO core_income_lines(
                line_uid, report_uid, form_no, donor_entity_id, donor_type, category, payer_name, amount, is_other_aggregate
            ) VALUES (?, ?, ?, ?, '政治団体', '寄附', ?, ?, 0)
            """,
            [
                ("i1", 2, 7, "D000000000001", "団体A", 1000000),
                ("i2", 3, 5, "D000000000001", "団体A", 300000),
                ("i3", 1, 7, "D000000000003", "団体C", 150000),
            ],
        )
        return conn

    def test_reconciliation_triage_and_two_row_csv_export(self) -> None:
        conn = self._build_fixture_db()
        counts = build_inter_org_reconciliation(conn, fiscal_year="R7")
        self.assertEqual(counts["total_pairs"], 5)
        self.assertEqual(counts["matched"], 1)
        self.assertEqual(counts["amount_mismatch"], 1)
        self.assertEqual(counts["sender_only"], 2)
        self.assertEqual(counts["receiver_only"], 1)
        self.assertEqual(counts["below_50k_threshold"], 1)
        self.assertEqual(counts["counterparty_report_missing"], 1)
        self.assertEqual(counts["both_parsed_omission_or_ocr_suspect"], 1)
        self.assertEqual(counts["both_parsed_amount_mismatch"], 1)

        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "inter_org_test.csv"
            res = summarize_and_export_inter_org_reconciliation(conn, str(csv_path), fiscal_year="R7", rebuild=False)
            self.assertEqual(res["total_pairs"], 5)
            raw_bytes = csv_path.read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"), "Must use UTF-8 with BOM")
            with open(csv_path, encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0][0], "fiscal_year")
            self.assertEqual(rows[1][0], "対象会計年度")
            self.assertEqual(len(rows), 7)  # 2 header rows + 5 data rows
            # Find missing-report X row: receiver_report_uid & receiver_pdf_url must be literal 'NULL', amounts '0'
            x_rows = [r for r in rows[2:] if r[2] == "D000000000004"]
            self.assertEqual(len(x_rows), 1)
            self.assertEqual(x_rows[0][6], "NULL")   # receiver_report_uid
            self.assertEqual(x_rows[0][8], "NULL")   # receiver_pdf_url
            self.assertEqual(x_rows[0][14], "0")     # receiver_amount explicit 0
            self.assertEqual(x_rows[0][17], "counterparty_report_missing")


if __name__ == "__main__":
    unittest.main()
