# -*- coding: utf-8 -*-
"""Unit tests for targeted missing form_13_expense_summary recovery (Step C)."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.base_db import init_base_db_schema
from scripts.recover_missing_form13 import (
    _should_skip_income_part_pdf,
    find_missing_form13_targets,
    is_form13_header_or_text,
    recover_report_form13,
    select_form13_candidate_pages,
)


class RecoverMissingForm13Test(unittest.TestCase):
    def _seed_db(self, pdf_path: str) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        init_base_db_schema(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO base_reports(report_uid, fiscal_year, report_group_key, created_at, updated_at) "
            "VALUES (101, 'R7', 'R7_101', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO pdf_files(file_id, report_uid, file_path, file_hash, total_pages, registered_at) "
            "VALUES (1, 101, ?, 'h1', 5, '2026-01-01T00:00:00Z')",
            (pdf_path,),
        )
        conn.execute(
            """
            INSERT INTO form_02_summary(
                report_uid, file_id, job_id, page_no, row_index, extracted_at,
                income_current_year, total_expense
            ) VALUES (101, 1, 1, 2, 0, '2026-01-01T00:00:00Z', 5000000, 3500000)
            """
        )
        conn.executemany(
            "INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (?, 1, ?, ?, 'done', '2026-01-01T00:00:00Z')",
            [
                (10, 1, 1),
                (11, 2, 2),
                (12, 3, 5),
                (13, 4, None),
                (14, 5, 14),
            ],
        )
        return conn

    def test_target_discovery_and_candidate_selection_priority(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "report.pdf"
            p.write_bytes(b"%PDF-1.4 dummy")
            conn = self._seed_db(str(p))

            tgts = find_missing_form13_targets(conn)
            self.assertEqual(len(tgts), 1)
            self.assertEqual(tgts[0]["report_uid"], 101)

            cands = select_form13_candidate_pages(conn, 101)
            self.assertEqual([c["page_no"] for c in cands][:2], [4, 3])
            self.assertNotIn(1, [c["page_no"] for c in cands])
            self.assertNotIn(2, [c["page_no"] for c in cands])

            self.assertTrue(_should_skip_income_part_pdf(5, "2025_総務省_X（3／5）〔収入(3)〕.pdf", [7, 7]))
            self.assertFalse(_should_skip_income_part_pdf(5, "2025_総務省_X（5／5）〔収入(5)、支出〕.pdf", [7, 14]))
            self.assertFalse(_should_skip_income_part_pdf(1, "2025_単一〔収入(1)〕.pdf", [7]))

    def test_is_form13_header_and_non_regressive_upsert(self) -> None:
        self.assertTrue(is_form13_header_or_text(5, "(その13) 支出項目別金額の内訳"))
        self.assertTrue(is_form13_header_or_text(5, "支出の総括表\n1 経常経費\n2 政治活動費"))
        self.assertFalse(is_form13_header_or_text(2, "収支の総括表\n収入総額\n経常経費\n政治活動費"))
        self.assertFalse(is_form13_header_or_text(6, "(その14) 経常経費の内訳\n人件費"))

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "report.pdf"
            p.write_bytes(b"%PDF-1.4 dummy")
            conn = self._seed_db(str(p))

            def _fake_probe(file_path, page_no, pj_form_no, ocr_engine):
                if page_no == 4:
                    return {
                        "ordinary_expense_total": 1500000,
                        "political_expense_total": 2000000,
                        "expense_grand_total": 3500000,
                        "raw_text": "1 経常経費 | 1,500,000\n2 政治活動費 | 2,000,000\n合計 | 3,500,000",
                        "confidence": 0.95,
                    }
                return None

            with patch("scripts.recover_missing_form13._probe_page_as_form13", side_effect=_fake_probe):
                res = recover_report_form13(conn, 101, ocr_engine=None)
            self.assertTrue(res["recovered"])
            self.assertEqual(res["old_diff"], 3500000)
            self.assertEqual(res["new_diff"], 0)
            f13 = conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = 101").fetchone()
            self.assertEqual(f13["ordinary_expense_total"], 1500000)
            self.assertEqual(f13["political_expense_total"], 2000000)
            pj4 = conn.execute("SELECT form_no FROM page_jobs WHERE job_id = 13").fetchone()
            self.assertEqual(pj4["form_no"], 13)


if __name__ == "__main__":
    unittest.main()
