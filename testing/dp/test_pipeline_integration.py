# -*- coding: utf-8 -*-
"""Integration tests for column constraints, non-destructive DB migration, postprocess enrichment, and run_batch."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.cleansing import AbrGeocoderResolver, AbrGeocoderUnavailableError
from pipeline.db import connect_db, init_schema, register_pdf_files
from pipeline.entity_id import classify_entity_id, register_or_get_entity
from pipeline.postprocess import enrich_file_rows


class PipelineIntegrationTest(unittest.TestCase):
    """Covers full integration from OCR column constraints through cleansing, ABR, and 13-digit entity IDs."""

    def test_infer_column_profiles_and_safety_fallback(self):
        try:
            import cv2  # noqa: F401
            import numpy as np
            from pipeline.extractor import _infer_column_profiles, _softmax_prob_and_text
        except ImportError:
            self.skipTest("cv2/numpy not installed in this Python runtime")

        header_rows = [
            [("番号", 1.0), ("寄附者の氏名", 1.0), ("金額", 1.0), ("百万円", 1.0), ("千円", 1.0), ("円", 1.0), ("年月日", 1.0), ("住所", 1.0), ("職業", 1.0), ("備考", 1.0)],
        ]
        profiles = _infer_column_profiles(header_rows)
        self.assertNotIn(0, profiles)
        self.assertNotIn(1, profiles)
        self.assertEqual(profiles[2], "amount")
        self.assertEqual(profiles[5], "amount")
        self.assertEqual(profiles[6], "date")
        self.assertNotIn(7, profiles)  # address stays 'free'
        self.assertEqual(profiles[8], "occupation")
        self.assertNotIn(9, profiles)  # remarks stays 'free'

        # Verify safety fallback protects rare occupation '鍼灸師' not in occupations.json
        # while suppressing ASCII hallucination 'State'
        class DummyRec:
            def __init__(self, charlist, logits):
                self.charlist = charlist
                self.input_names = ["inp"]
                self.output_names = ["out"]
                self._logits = logits
                self.session = self

            def preprocess(self, img_bgr):
                return img_bgr

            def run(self, out_names, feed):
                return [self._logits[None, :, :]]

        charlist = list("会社役員鍼灸師ABCDE")
        vocab = len(charlist) + 1

        # Case A: Rare Japanese occupation with high unconstrained prob & low constrained prob -> preserved via safety fallback
        logits_rare = np.full((5, vocab), -10.0, dtype=np.float32)
        logits_rare[0, charlist.index("鍼") + 1] = 10.0
        logits_rare[1, charlist.index("灸") + 1] = 10.0
        logits_rare[2, charlist.index("師") + 1] = 10.0
        # Two competing allowed occupation chars at ~0.2 vs 0.1 give masked prob ~0.52 (< 0.70)
        logits_rare[0, charlist.index("会") + 1] = 0.2
        logits_rare[0, charlist.index("社") + 1] = 0.1
        logits_rare[1, charlist.index("社") + 1] = 0.2
        logits_rare[1, charlist.index("会") + 1] = 0.1
        logits_rare[2, charlist.index("員") + 1] = 0.2
        logits_rare[2, charlist.index("役") + 1] = 0.1
        logits_rare[3, 0] = 9.0
        logits_rare[4, 0] = 9.0
        rec_rare = DummyRec(charlist, logits_rare)
        img = np.zeros((20, 60, 3), dtype=np.uint8)
        txt_rare, conf_rare = _softmax_prob_and_text(rec_rare, img, column_profile="occupation")
        self.assertEqual(txt_rare, "鍼灸師")
        self.assertGreaterEqual(conf_rare, 0.80)

        # Case B: Pure ASCII hallucination -> suppressed by occupation vocabulary constraint
        logits_ascii = np.full((5, vocab), -10.0, dtype=np.float32)
        logits_ascii[0, charlist.index("A") + 1] = 9.0
        logits_ascii[1, charlist.index("B") + 1] = 9.0
        logits_ascii[2, charlist.index("C") + 1] = 9.0
        logits_ascii[3, 0] = 9.0
        logits_ascii[4, 0] = 9.0
        rec_ascii = DummyRec(charlist, logits_ascii)
        txt_ascii, _ = _softmax_prob_and_text(rec_ascii, img, column_profile="occupation")
        self.assertEqual(txt_ascii, "")

    def test_alter_table_migration_and_enrich_file_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "legacy.db")
            # Simulate a legacy pre-Drop-49 SQLite DB
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            conn.executescript(
                """
                CREATE TABLE pdf_files (
                    file_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL UNIQUE,
                    file_hash TEXT NOT NULL,
                    total_pages INTEGER NOT NULL,
                    registered_at TEXT NOT NULL
                );
                CREATE TABLE page_jobs (
                    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id INTEGER NOT NULL,
                    page_no INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'done',
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    needs_review INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE extracted_rows (
                    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    file_id INTEGER NOT NULL,
                    page_no INTEGER NOT NULL,
                    section_type TEXT,
                    item_name TEXT,
                    amount INTEGER,
                    date_str TEXT,
                    payer_or_payee TEXT,
                    address TEXT,
                    occupation TEXT,
                    remarks TEXT,
                    raw_text TEXT,
                    confidence REAL
                );
                """
            )
            conn.commit()
            init_schema(conn)

            # Insert 1 file + 2 page_jobs + sample rows covering individual P, corp resolved, unresolved U, political org D, and boundary repeat
            conn.execute("INSERT INTO pdf_files (file_path, file_hash, total_pages, registered_at) VALUES ('a.pdf', 'h1', 2, 'now')")
            fid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.execute("INSERT INTO page_jobs (file_id, page_no, status, needs_review, updated_at) VALUES (?, 1, 'done', 0, 'now')", (fid,))
            j1 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.execute("INSERT INTO page_jobs (file_id, page_no, status, needs_review, updated_at) VALUES (?, 2, 'done', 0, 'now')", (fid,))
            j2 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            sample_rows = [
                (j1, fid, 1, "その7(寄附の内訳)", None, 10000, "R7/1/10", "髙橋 山ロ 様", "〒150-0043 渋谷区道玄坂二丁目八―一", "会社役貝", None, "RAW_1", 0.95),
                (j1, fid, 1, "その7(寄附の内訳)", None, 20000, "R7/2/10", "高橋 山口", "東京都渋谷区道玄坂2-8-1", "〃", None, "RAW_2", 0.96),
                (j1, fid, 1, "その7(寄附の内訳)", None, 500000, "R7/3/1", "(株)未特定テスト商事", "愛知県豊田市1-1", None, None, "RAW_3", 0.92),
                (j1, fid, 1, "その7(寄附の内訳)", None, 100000, "R7/4/1", "高市早苗後援会", "奈良県奈良市1-1", None, None, "RAW_4", 0.94),
                (j1, fid, 1, "その7(寄附の内訳)", None, 100000, "R7/5/1", "自由民主党", "東京都千代田区永田町1-11-23", None, None, "RAW_5", 0.99),
                (j2, fid, 2, "その7(寄附の内訳)", None, 3000, "R7/6/1", "熊木 誠", "兵庫県加古川市山手3-9-6", "〃", None, "RAW_6", 0.91),
            ]
            conn.executemany(
                """
                INSERT INTO extracted_rows (
                    job_id, file_id, page_no, section_type, item_name, amount,
                    date_str, payer_or_payee, address, occupation, remarks, raw_text, confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample_rows,
            )
            conn.commit()

            class StubCorpResolver:
                def resolve_corporate_number(self, name: str, prefecture: str = "", address: str = ""):
                    if "自由民主党" in name:
                        return "4010005002276"
                    return None

            abr = AbrGeocoderResolver(cache_db_path=None)
            try:
                stats = enrich_file_rows(conn, fid, address_resolver=abr, corp_resolver=StubCorpResolver(), is_private=True)
                self.assertEqual(stats["enriched_rows"], 6)
                self.assertEqual(stats["assigned_entity_ids"], 6)
                self.assertEqual(stats["corporation"], 1)  # 自由民主党 -> 4010005002276
                self.assertEqual(stats["unidentified_corp"], 1)  # (株)未特定テスト商事 -> U...
                self.assertEqual(stats["political_org"], 1)  # 高市早苗後援会 -> D...
                self.assertEqual(stats["individual"], 3)  # 髙橋山口 x2 (same P ID) + 熊木誠 x1
                self.assertGreaterEqual(stats["review_flagged_pages"], 1)

                db_rows = conn.execute("SELECT * FROM extracted_rows WHERE file_id = ? ORDER BY row_id", (fid,)).fetchall()
                # raw_text preserved
                self.assertEqual([r["raw_text"] for r in db_rows], [f"RAW_{i}" for i in range(1, 7)])
                # First two rows (same normalized name & address) share exact P-ID and inherited/corrected occupation
                self.assertEqual(db_rows[0]["entity_id"], db_rows[1]["entity_id"])
                self.assertTrue(db_rows[0]["entity_id"].startswith("P"))
                self.assertEqual(len(db_rows[0]["entity_id"]), 13)
                self.assertEqual(db_rows[0]["postal_code"], "150-0043")
                self.assertEqual(db_rows[0]["cleaned_occupation"], "会社役員")
                self.assertEqual(db_rows[1]["cleaned_occupation"], "会社役員")
                self.assertEqual(db_rows[2]["cleaned_payer_or_payee"], "株式会社未特定テスト商事")
                self.assertTrue(db_rows[2]["entity_id"].startswith("U"))
                self.assertTrue(db_rows[3]["entity_id"].startswith("D"))
                self.assertEqual(db_rows[4]["entity_id"], "4010005002276")
                # Page 2 boundary repeat blocked & flagged for review
                self.assertEqual(db_rows[5]["cleaned_occupation"], "")
                self.assertIn("OCC_REPEAT_AT_BOUNDARY", json.loads(db_rows[5]["confidence_flags"]))
                p2_rev = conn.execute("SELECT needs_review FROM page_jobs WHERE job_id = ?", (j2,)).fetchone()[0]
                self.assertEqual(p2_rev, 1)
            finally:
                abr.close()
                conn.close()

    def test_run_batch_integrated_with_mock_ocr(self):
        try:
            from reportlab.pdfgen import canvas  # noqa: F401
            from run_batch import run_batch
        except ImportError:
            self.skipTest("reportlab or batch dependencies not installed in this Python runtime")

        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "sample.pdf")
            db_path = os.path.join(tmp, "out.db")

            from PIL import Image, ImageDraw
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.utils import ImageReader
            from reportlab.pdfgen import canvas as rl_canvas

            # Render 4-row x 6-col full-page ruled table matching OpenCV grid detector geometry
            table_img = Image.new("RGB", (1600, 900), (255, 255, 255))
            d = ImageDraw.Draw(table_img)
            col_xs = [60, 180, 440, 680, 880, 1260, 1540]
            row_ys = [100, 260, 420, 580, 740]
            for y in row_ys:
                d.line([(col_xs[0], y), (col_xs[-1], y)], fill=(0, 0, 0), width=4)
            for x in col_xs:
                d.line([(x, row_ys[0]), (x, row_ys[-1])], fill=(0, 0, 0), width=4)

            c = rl_canvas.Canvas(pdf_path, pagesize=A4)
            c.drawImage(ImageReader(table_img), 0, 150, width=A4[0], height=A4[0] * 900 / 1600)
            c.showPage()
            c.save()

            class StubGridOcr:
                def __init__(self):
                    self.calls = 0
                    self.profiles_seen = []
                    self.cells = [
                        # Call 0: top-left ROI check inside detect_form_number()
                        "(その7) 寄附の内訳",
                        # Rows 0..2: headers scanned with 'free' -> infer col_profiles
                        "(その7)", "寄附の内訳", "", "", "", "",
                        "番号", "寄附者の氏名", "金額", "年月日", "住所", "職業",
                        "", "", "円", "", "", "",
                        # Row 3: data row receives constrained column profiles
                        "1", "山田 太郎", "10,000円", "R7/1/8", "東京都千代田区永田町1-1-1", "会社員",
                    ]

                def recognize_cell(self, img_bgr, column_profile="free"):
                    idx = self.calls
                    self.calls += 1
                    if idx > 0:
                        self.profiles_seen.append(column_profile)
                    if idx < len(self.cells):
                        return self.cells[idx], 0.96
                    return "", 1.0

                def recognize_region(self, img_bgr):
                    return "(その7) 寄附の内訳", 0.98

            ocr_stub = StubGridOcr()
            summary = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_path,
                ocr_engine=ocr_stub,
                abr_mode="rest",
                install_signal_handlers=False,
            )
            self.assertEqual(summary["done"], 1)
            # Row 3 (last 6 calls) must receive inferred column profiles!
            self.assertEqual(ocr_stub.profiles_seen[-6:], ["free", "free", "amount", "date", "free", "occupation"])
            conn = connect_db(db_path)
            try:
                rows = conn.execute("SELECT cleaned_payer_or_payee, cleaned_address, cleaned_occupation, entity_id FROM extracted_rows").fetchall()
                assigned = [r for r in rows if r["entity_id"]]
                self.assertEqual(len(assigned), 1)
                self.assertEqual(assigned[0]["cleaned_payer_or_payee"], "山田 太郎")
                self.assertEqual(assigned[0]["cleaned_occupation"], "会社員")
                self.assertEqual(classify_entity_id(assigned[0]["entity_id"]), "individual")
            finally:
                conn.close()

            # Fail-Fast check: closed ABR endpoint stops run_batch immediately before any page OCR
            bad_abr = AbrGeocoderResolver(
                endpoint_url="http://127.0.0.1:59998/geocode",
                cache_db_path=None,
                timeout_sec=0.1,
            )
            with self.assertRaises(AbrGeocoderUnavailableError):
                run_batch(
                    pdf_dir=pdf_dir,
                    db_path=os.path.join(tmp, "failfast.db"),
                    ocr_engine=StubGridOcr(),
                    address_resolver=bad_abr,
                    install_signal_handlers=False,
                )
