# -*- coding: utf-8 -*-
"""Unit tests for scripts/sync_muse_sheet_overrides.py."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.ci_muse_sync import build_markdown_report
from scripts.sync_muse_sheet_overrides import (
    _build_service_account_jwt,
    _load_service_account_info,
    apply_overrides_from_rows,
    batch_write_sheet,
    build_append_top_rows,
    local_pdf_to_gdrive_path,
    parse_yen_int,
    read_muse_rows,
    validate_accounting_identities,
)


class SyncMuseSheetOverridesTest(unittest.TestCase):
    def test_parse_yen_and_gdrive_path_and_identities(self) -> None:
        self.assertEqual(parse_yen_int("¥7,098,599"), 7098599)
        self.assertEqual(parse_yen_int("¥0"), 0)
        self.assertIsNone(parse_yen_int(""))
        self.assertIsNone(parse_yen_int("-"))

        self.assertEqual(
            local_pdf_to_gdrive_path(r"D:\dev\Giin\Reports\2025\test.pdf", repo_root=Path(r"D:\dev\Giin")),
            "パソコン > マイ コンピュータ > dev > Giin > Reports > 2025 > test.pdf",
        )

        valid_rec = {
            "carried_over_prev": 59749428,
            "income_current_year": 94649390,
            "income_total": 154398818,
            "expenditure_total": 81520568,
            "carried_over_next": 72878250,
            "dues_amount": 0,
            "donation_individual": 5925720,
            "donation_corp": 0,
            "donation_political_org": 4000,
            "donation_subtotal": 5929720,
            "donation_anonymous": 0,
            "donation_total": 5929720,
            "business_income_total": 88719670,
            "loan_income_total": 0,
            "grant_income_total": 0,
            "other_income_total": 0,
            "ordinary_expense_total": 29748224,
            "political_expense_total": 51772344,
        }
        self.assertEqual(validate_accounting_identities(valid_rec), [])

        bad_rec = dict(valid_rec)
        bad_rec["expenditure_total"] += 1
        errs = validate_accounting_identities(bad_rec)
        self.assertEqual(len(errs), 2)

    def test_apply_overrides_and_append_top(self) -> None:
        pconn = sqlite3.connect(":memory:")
        bconn = sqlite3.connect(":memory:")
        try:
            pconn.execute("CREATE TABLE entities (unique_entity_id TEXT, canonical_name TEXT)")
            pconn.execute(
                """
                CREATE TABLE reports (
                    report_uid INTEGER, org_unique_entity_id TEXT, pdf_url TEXT, source_pdf_name TEXT,
                    income_current_year INTEGER, total_expense INTEGER,
                    dues_amount INTEGER, donation_individual INTEGER, donation_corp INTEGER,
                    donation_political_org INTEGER, donation_anonymous INTEGER,
                    business_income_total INTEGER, loan_income_total INTEGER,
                    grant_income_total INTEGER, other_income_total INTEGER,
                    ordinary_expense_total INTEGER, political_expense_total INTEGER
                )
                """
            )
            pconn.executemany(
                "INSERT INTO entities VALUES (?, ?)",
                [("D01", "テスト団体1"), ("D02", "テスト団体2"), ("D03", "テスト団体3")],
            )
            pconn.executemany(
                "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)",
                [
                    (101, "D01", "https://example.com/1.pdf", "2025_東京都_1.pdf", 1000, 500),
                    (102, "D02", "https://example.com/2.pdf", "2025_東京都_2.pdf", 9000, 0),
                    (103, "D03", "https://example.com/3.pdf", "2025_東京都_3.pdf", 4000, 0),
                ],
            )
            bconn.execute("CREATE TABLE pdf_files (file_id INTEGER, report_uid INTEGER, part_no INTEGER, file_path TEXT)")
            bconn.executemany(
                "INSERT INTO pdf_files VALUES (?, ?, 1, ?)",
                [(1, 102, r"D:\dev\Giin\Reports\2025\2.pdf"), (2, 103, r"D:\dev\Giin\Reports\2025\3.pdf")],
            )

            row3 = [
                "https://example.com/1.pdf", "", "TRUE", "テスト団体1",
                "¥100", "¥1,000", "¥1,100", "¥500", "¥600",
                "¥200", "¥800", "¥0", "¥0", "¥800", "¥0", "¥800",
                "¥0", "¥0", "¥0", "¥0",
                "¥300", "¥200",
                "TRUE", "TRUE", "TRUE", "TRUE", "TRUE", "TRUE",
            ]
            sheet_rows = [["H1"], ["H2"], row3]

            with tempfile.TemporaryDirectory() as tmp:
                vpath = Path(tmp) / "R7_verified.json"
                vpath.write_text("{}", encoding="utf-8")
                stats, ops = apply_overrides_from_rows(
                    sheet_rows, public_conn=pconn, verified_json_path=vpath, execute=True
                )
                self.assertEqual(stats["applied_count"], 1)
                self.assertEqual(stats["applied_uids"], [101])
                self.assertEqual(len(ops), 1)
                self.assertEqual(ops[0]["range"], "Muse!AC3:AF3")
                self.assertTrue(ops[0]["data"][0][2].startswith("反映済"))
                saved = json.loads(vpath.read_text(encoding="utf-8"))
                self.assertIn("2025_東京都_1.pdf", saved)
                self.assertEqual(saved["2025_東京都_1.pdf"]["income_current_year"], 1000)

                # Simulate updated sheet row with AC/AD/AE populated for append_top
                row3_synced = row3 + ["101", "D01", ops[0]["data"][0][2], ops[0]["data"][0][3]]
                a_stats, a_ops = build_append_top_rows(
                    [["H1"], ["H2"], row3_synced],
                    public_conn=pconn,
                    base_conn=bconn,
                    limit_n=2,
                    repo_root=Path(r"D:\dev\Giin"),
                )
                self.assertEqual(a_stats["appended_count"], 2)
                self.assertEqual(a_ops[0]["range"], "Muse!A4:AF5")
                self.assertEqual(a_ops[0]["data"][0][28], 102)
                self.assertEqual(
                    a_ops[0]["data"][0][2],
                    '=IF(COUNTA(W4:AB4)=0, "", IF(COUNTIF(W4:AB4, "")>0, "", AND(W4:AB4)))',
                )
                self.assertEqual(a_ops[0]["data"][0][1], "パソコン > マイ コンピュータ > dev > Giin > Reports > 2025 > 2.pdf")
        finally:
            pconn.close()
            bconn.close()

    def test_append_top_sort_by_rate_zero_denom_tiebreak(self) -> None:
        pconn = sqlite3.connect(":memory:")
        bconn = sqlite3.connect(":memory:")
        try:
            pconn.execute(
                """
                CREATE TABLE reports (
                    report_uid INTEGER, org_unique_entity_id TEXT, pdf_url TEXT, source_pdf_name TEXT,
                    income_current_year INTEGER, total_expense INTEGER,
                    dues_amount INTEGER, donation_individual INTEGER, donation_corp INTEGER,
                    donation_political_org INTEGER, donation_anonymous INTEGER,
                    business_income_total INTEGER, loan_income_total INTEGER,
                    grant_income_total INTEGER, other_income_total INTEGER,
                    ordinary_expense_total INTEGER, political_expense_total INTEGER
                )
                """
            )
            bconn.execute("CREATE TABLE pdf_files (file_id INTEGER, report_uid INTEGER, part_no INTEGER, file_path TEXT)")
            # UID 201: already on sheet (should be skipped)
            # UID 202: zero-denom (ic=0, ib=5000) total_diff=5000
            # UID 203: zero-denom (ic=0, ib=20000) total_diff=20000 -> MUST be #1
            # UID 204: finite rate 500% (ic=100, ib=600, diff=500)
            # UID 205: finite rate 500% (ic=200, ib=1200, diff=1000) -> MUST beat 204 on diff tiebreak
            # UID 206: zero diff -> excluded in rate mode
            pconn.executemany(
                "INSERT INTO reports VALUES (?, ?, ?, ?, ?, 0, ?, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)",
                [
                    (201, "D201", "https://example.com/201.pdf", "2025_201.pdf", 0, 999999),
                    (202, "D202", "https://example.com/202.pdf", "2025_202.pdf", 0, 5000),
                    (203, "D203", "https://example.com/203.pdf", "2025_203.pdf", 0, 20000),
                    (204, "D204", "https://example.com/204.pdf", "2025_204.pdf", 100, 600),
                    (205, "D205", "https://example.com/205.pdf", "2025_205.pdf", 200, 1200),
                    (206, "D206", "https://example.com/206.pdf", "2025_206.pdf", 1000, 1000),
                ],
            )
            existing_row = ["https://example.com/201.pdf"] + [""] * 27 + ["201", "D201", "反映済", ""]
            stats, ops = build_append_top_rows(
                [["H1"], ["H2"], existing_row],
                public_conn=pconn,
                base_conn=bconn,
                limit_n=10,
                sort_by="rate",
                repo_root=Path(r"D:\dev\Giin"),
            )
            self.assertEqual(stats["sort_by"], "rate")
            self.assertEqual(stats["appended_count"], 4)
            ordered_uids = [r[28] for r in ops[0]["data"]]
            self.assertEqual(ordered_uids, [203, 202, 205, 204])
            self.assertIn("∞ (分母0)", ops[0]["data"][0][31])
            self.assertIn("500.0%", ops[0]["data"][2][31])
        finally:
            pconn.close()
            bconn.close()

    def test_service_account_jwt_and_sheets_api_dispatch(self) -> None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")
        sa_info = {
            "type": "service_account",
            "client_email": "muse-bot@example.iam.gserviceaccount.com",
            "private_key_id": "kid-1",
            "private_key": pem,
            "token_uri": "https://oauth2.googleapis.com/token",
        }
        jwt_tok = _build_service_account_jwt(sa_info, now_ts=1700000000)
        self.assertEqual(len(jwt_tok.split(".")), 3)

        with tempfile.TemporaryDirectory() as td:
            sa_path = Path(td) / "sa.json"
            sa_path.write_text(json.dumps(sa_info), encoding="utf-8")
            loaded = _load_service_account_info(str(sa_path))
            self.assertEqual(loaded["client_email"], sa_info["client_email"])

            tok_resp = MagicMock()
            tok_resp.json.return_value = {"access_token": "ya29.test-token"}
            read_resp = MagicMock()
            read_resp.json.return_value = {"values": [["A", "B"], ["x", "y"]]}
            write_resp = MagicMock()
            write_resp.text = '{"totalUpdatedRows": 1}'

            with patch("scripts.sync_muse_sheet_overrides.requests.post", side_effect=[tok_resp, tok_resp, write_resp]) as m_post, \
                 patch("scripts.sync_muse_sheet_overrides.requests.get", return_value=read_resp) as m_get:
                rows = read_muse_rows("sheet-123", "Muse", "A1:AF", service_account_json=str(sa_path))
                self.assertEqual(rows, [["A", "B"], ["x", "y"]])
                self.assertIn("sheet-123", m_get.call_args[0][0])

                res = batch_write_sheet(
                    "sheet-123",
                    [{"op": "write", "range": "Muse!AC3:AF3", "data": [[1, "D1", "反映済", "OK"]]}],
                    service_account_json=str(sa_path),
                )
                self.assertIn("totalUpdatedRows", res)
                batch_call = m_post.call_args_list[-1]
                self.assertEqual(batch_call.kwargs["json"]["valueInputOption"], "USER_ENTERED")
                self.assertEqual(batch_call.kwargs["json"]["data"][0]["range"], "Muse!AC3:AF3")

    def test_ci_markdown_report(self) -> None:
        md = build_markdown_report(
            {
                "sync_overrides": {
                    "applied_count": 5,
                    "already_synced": 100,
                    "incomplete_skipped": 2,
                    "identity_failed": 0,
                    "unresolved_rows": 1,
                },
                "stage4_ran": True,
                "public_db_metrics": {
                    "total": 13849,
                    "exact_zero": 7500,
                    "exact_zero_pct": 54.2,
                    "zero_denom": 400,
                    "max_diff": 50000000,
                },
            }
        )
        self.assertIn("新規反映 (`applied_count`) | **5** 件", md)
        self.assertIn("7,500 / 13,849 件 (54.2%)", md)


if __name__ == "__main__":
    unittest.main()
