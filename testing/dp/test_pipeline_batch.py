# -*- coding: utf-8 -*-
"""Unit & E2E verification tests for the resumable SQLite PDF extraction pipeline."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.db import (
    claim_next_pending_job,
    commit_page_result,
    connect_db,
    get_progress_summary,
    init_schema,
    mark_job_error,
    recover_zombie_jobs,
    register_pdf_files,
)
from pipeline.extractor import (
    NdlOcrEngine,
    _clean_parseq_tail_loops,
    _looks_like_usable_text,
    _parse_grid_rows,
    _split_horizontal_text_bands,
    compute_band_strikethrough_score,
    detect_red_stamp,
    detect_table_cells,
    is_garbled_scanner_text,
    remove_dashed_vertical_lines,
)
from pipeline.validator import (
    extract_amount_candidates,
    normalize_text,
    split_unstruck_and_struck,
    validate_page_rows,
)
from run_batch import run_batch


def _create_table_image(rows_text, font_path=r"C:\Windows\Fonts\msgothic.ttc") -> Image.Image:
    """Render a crisp 1600x900 synthetic ruled table image for scanned-PDF OCR tests."""
    w, h = 1600, 900
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, 34)

    col_xs = [60, 340, 860, 1220, 1540]
    row_ys = [80 + i * 110 for i in range(len(rows_text) + 1)]

    # Draw outer & inner grid lines
    for y in row_ys:
        draw.line([(col_xs[0], y), (col_xs[-1], y)], fill="black", width=3)
    for x in col_xs:
        draw.line([(x, row_ys[0]), (x, row_ys[-1])], fill="black", width=3)

    for r_idx, row in enumerate(rows_text):
        y_top = row_ys[r_idx]
        for c_idx, cell_txt in enumerate(row):
            draw.text((col_xs[c_idx] + 18, y_top + 32), cell_txt, fill="black", font=font)
    return img


def _make_scanned_pdf(pdf_path: str) -> None:
    """Create a 2-page scanned-image PDF using Pillow images embedded in ReportLab."""
    p1_img = _create_table_image(
        [
            ["年月日", "支出の目的", "氏名", "金額"],
            ["令和7年5月1日", "会議費", "山田商事", "100,000円"],
            ["令和7年5月2日", "印刷費", "鈴木印刷", "50,000円"],
            ["合計", "", "", "150,000円"],
        ]
    )
    p2_img = _create_table_image(
        [
            ["年月日", "支出の目的", "氏名", "金額"],
            ["令和7年6月10日", "事務用品費", "東京文具", "30,000円"],
            ["合計", "", "", "30,000円"],
        ]
    )
    c = canvas.Canvas(pdf_path, pagesize=(A4[1], A4[0]))  # Landscape A4
    pw, ph = A4[1], A4[0]
    for pil_img in (p1_img, p2_img):
        c.drawImage(ImageReader(pil_img), 20, 20, width=pw - 40, height=ph - 40, preserveAspectRatio=True)
        c.showPage()
    c.save()


def _make_text_layer_pdf(pdf_path: str) -> None:
    """Create a 1-page PDF with real Japanese text layer & bordered table."""
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
    c = canvas.Canvas(pdf_path, pagesize=A4)
    pw, ph = A4
    c.setFont("HeiseiKakuGo-W5", 11)
    c.drawString(50, ph - 50, "政治活動費 支出明細 (テスト)")

    col_xs = [50, 150, 310, 440, 550]
    row_ys = [ph - 90, ph - 135, ph - 180, ph - 225, ph - 270]
    for y in row_ys:
        c.line(col_xs[0], y, col_xs[-1], y)
    for x in col_xs:
        c.line(x, row_ys[0], x, row_ys[-1])

    table_data = [
        ["年月日", "項目", "支出を受けた者", "金額"],
        ["令和7年4月1日", "組織活動費", "東京ホール", "150,000 100,000"],
        ["令和7年4月2日", "事務所費", "中央不動産", "50,000"],
        ["合計", "", "", "150,000"],
    ]
    for r_idx, row in enumerate(table_data):
        y_text = row_ys[r_idx] - 28
        for c_idx, txt in enumerate(row):
            c.drawString(col_xs[c_idx] + 8, y_text, txt)
    c.showPage()
    c.save()


class PipelineBatchTest(unittest.TestCase):
    def test_no_gpl_pymupdf_installed(self):
        self.assertIsNone(importlib.util.find_spec("fitz"))

    def test_wal_pragmas_zombie_recovery_and_idempotency(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "jobs.db")
            conn = connect_db(db_path)
            try:
                init_schema(conn)
                self.assertEqual(conn.execute("PRAGMA journal_mode;").fetchone()[0].lower(), "wal")
                self.assertEqual(conn.execute("PRAGMA synchronous;").fetchone()[0], 1)  # NORMAL
                self.assertEqual(conn.execute("PRAGMA busy_timeout;").fetchone()[0], 30000)

                # Seed dummy file & job left in 'processing' (zombie)
                with conn:
                    conn.execute(
                        "INSERT INTO pdf_files (file_path, file_hash, total_pages, registered_at) VALUES (?, ?, ?, ?)",
                        ("dummy.pdf", "abc123", 1, "2026-01-01T00:00:00Z"),
                    )
                    conn.execute(
                        "INSERT INTO page_jobs (file_id, page_no, status, retry_count, updated_at) VALUES (1, 1, 'processing', 0, '2026-01-01T00:00:00Z')"
                    )
                    conn.execute(
                        "INSERT INTO extracted_rows (job_id, file_id, page_no, item_name, amount) VALUES (1, 1, 1, 'stale', 999)"
                    )

                recovered = recover_zombie_jobs(conn)
                self.assertEqual(recovered, 1)
                job = conn.execute("SELECT status, retry_count FROM page_jobs WHERE job_id = 1").fetchone()
                self.assertEqual(job["status"], "pending")
                self.assertEqual(job["retry_count"], 1)

                # Atomic idempotent commit replaces stale rows cleanly
                claimed = claim_next_pending_job(conn)
                self.assertIsNotNone(claimed)
                rows_v1 = [{"item_name": "会議費", "amount": 10000, "confidence": 0.95}]
                commit_page_result(conn, 1, 1, 1, rows_v1, needs_review=0)
                rows_v2 = [{"item_name": "印刷費", "amount": 25000, "confidence": 0.99}]
                commit_page_result(conn, 1, 1, 1, rows_v2, needs_review=0)

                stored = conn.execute("SELECT item_name, amount FROM extracted_rows WHERE job_id = 1").fetchall()
                self.assertEqual(len(stored), 1)
                self.assertEqual(stored[0]["item_name"], "印刷費")
                self.assertEqual(stored[0]["amount"], 25000)
                self.assertIsInstance(stored[0]["amount"], int)
            finally:
                conn.close()

    def test_validator_normalization_subset_sum_and_review_flags(self):
        self.assertEqual(normalize_text("　１２３，４５０円 "), "123,450円")
        self.assertIsNone(normalize_text("???"))
        self.assertEqual(extract_amount_candidates("１５０，０００\n100,000円"), [150000, 100000])
        self.assertEqual(extract_amount_candidates("150,000 100,000"), [150000, 100000])
        self.assertEqual(extract_amount_candidates("123 , 450円"), [123450])

        # Subset-sum chooses 100,000 + 50,000 = 150,000 (resolving strikethrough dual read)
        raw_rows = [
            {"item_name": "会議費", "amount_candidates": [150000, 100000], "confidence": 0.92},
            {"item_name": "印刷費", "amount_candidates": [50000], "confidence": 0.95},
        ]
        rows, needs_review = validate_page_rows(raw_rows, page_total=150000, has_red_stamp=False)
        self.assertEqual([r["amount"] for r in rows], [100000, 50000])
        self.assertEqual(needs_review, 0)

        # Total mismatch -> needs_review = 1
        _, review_mismatch = validate_page_rows(raw_rows, page_total=999999, has_red_stamp=False)
        self.assertEqual(review_mismatch, 1)

        # Red stamp -> needs_review = 1 even when total matches
        _, review_stamp = validate_page_rows(raw_rows, page_total=150000, has_red_stamp=True)
        self.assertEqual(review_stamp, 1)

        # Low confidence -> needs_review = 1
        low_conf_rows = [{"item_name": "交通費", "amount_candidates": [20000], "confidence": 0.40}]
        _, review_conf = validate_page_rows(low_conf_rows, page_total=20000, min_confidence=0.65)
        self.assertEqual(review_conf, 1)

        # Unreadable amount -> NULL (None) + needs_review = 1
        unreadable_rows = [{"item_name": "雑費", "amount_candidates": [], "confidence": 0.90}]
        out_u, review_u = validate_page_rows(unreadable_rows, page_total=None)
        self.assertIsNone(out_u[0]["amount"])
        self.assertEqual(review_u, 1)

    def test_opencv_table_cells_and_red_stamp_detection(self):
        pil_img = _create_table_image(
            [
                ["項目", "摘要", "相手先", "金額"],
                ["組織活動費", "会議", "〇〇会館", "80,000円"],
            ]
        )
        img_bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        grid = detect_table_cells(img_bgr)
        self.assertEqual(len(grid), 2)
        self.assertEqual(len(grid[0]), 4)

        # Draw red correction stamp inside cell (row=1, col=3)
        x1, y1, x2, y2 = grid[1][3]
        cv2.circle(img_bgr, ((x1 + x2) // 2, (y1 + y2) // 2), 24, (0, 0, 220), 4)
        stamped_cell = img_bgr[y1:y2, x1:x2]
        clean_cell = img_bgr[grid[1][0][1]:grid[1][0][3], grid[1][0][0]:grid[1][0][2]]

        self.assertTrue(detect_red_stamp(stamped_cell)[0])
        self.assertFalse(detect_red_stamp(clean_cell)[0])

    def test_interrupt_and_resume_scanned_pdf_with_ndlocr_lite(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "sample_scan.pdf")
            db_path = os.path.join(tmp, "batch.db")
            _make_scanned_pdf(pdf_path)

            engine = NdlOcrEngine(device="cpu")

            # Run 1: process only 1 page (--limit 1) to simulate interruption after page 1
            s1 = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_path,
                limit=1,
                ocr_engine=engine,
                install_signal_handlers=False,
            )
            self.assertEqual(s1["total"], 2)
            self.assertEqual(s1["done"], 1)
            self.assertEqual(s1["pending"], 1)
            self.assertEqual(s1["processed_in_run"], 1)

            # Simulate crash during page 2 ('processing' zombie) before resume
            conn = connect_db(db_path)
            with conn:
                conn.execute("UPDATE page_jobs SET status = 'processing' WHERE page_no = 2")
            conn.close()

            # Run 2: resume cleanly -> recovers zombie page 2, skips done page 1
            s2 = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_path,
                ocr_engine=engine,
                install_signal_handlers=False,
            )
            self.assertEqual(s2["total"], 2)
            self.assertEqual(s2["done"], 2)
            self.assertEqual(s2["pending"], 0)
            self.assertEqual(s2["error"], 0)
            self.assertEqual(s2["processed_in_run"], 1)

            conn = connect_db(db_path)
            try:
                p2_job = conn.execute("SELECT retry_count FROM page_jobs WHERE page_no = 2").fetchone()
                self.assertEqual(p2_job["retry_count"], 1)
                rows = conn.execute("SELECT page_no, amount, raw_text FROM extracted_rows ORDER BY page_no, row_id").fetchall()
                self.assertGreaterEqual(len(rows), 2)
                amounts = [r["amount"] for r in rows if r["amount"] is not None]
                # Page 1 has 100000 & 50000, Page 2 has 30000
                self.assertIn(100000, amounts)
                self.assertIn(50000, amounts)
                self.assertIn(30000, amounts)
            finally:
                conn.close()

    def test_cli_text_pdf_subset_sum_and_retry_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "sample_text.pdf")
            db_path = os.path.join(tmp, "cli_batch.db")
            _make_text_layer_pdf(pdf_path)

            res = subprocess.run(
                [sys.executable, os.path.join(BASE_DIR, "run_batch.py"), "--pdf-dir", pdf_dir, "--db-path", db_path],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)

            conn = connect_db(db_path)
            try:
                summary = get_progress_summary(conn)
                self.assertEqual(summary["done"], 1)
                self.assertEqual(summary["needs_review"], 0)
                amounts = [r["amount"] for r in conn.execute("SELECT amount FROM extracted_rows ORDER BY row_id").fetchall()]
                # Strikethrough cell "150,000 100,000" resolved via subset sum against 150,000 total!
                self.assertEqual(amounts, [100000, 50000])

                # Mark error and test --retry-errors CLI option
                mark_job_error(conn, 1, "simulated failure")
            finally:
                conn.close()

            res_retry = subprocess.run(
                [
                    sys.executable,
                    os.path.join(BASE_DIR, "run_batch.py"),
                    "--pdf-dir",
                    pdf_dir,
                    "--db-path",
                    db_path,
                    "--retry-errors",
                ],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(res_retry.returncode, 0, msg=res_retry.stdout + "\n" + res_retry.stderr)
            conn = connect_db(db_path)
            try:
                summary2 = get_progress_summary(conn)
                self.assertEqual(summary2["done"], 1)
                self.assertEqual(summary2["error"], 0)

                # Mark needs_review=1 and test --retry-review CLI option
                with conn:
                    conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = 1")
            finally:
                conn.close()

            res_rev = subprocess.run(
                [
                    sys.executable,
                    os.path.join(BASE_DIR, "run_batch.py"),
                    "--pdf-dir",
                    pdf_dir,
                    "--db-path",
                    db_path,
                    "--retry-review",
                ],
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(res_rev.returncode, 0, msg=res_rev.stdout + "\n" + res_rev.stderr)
            conn = connect_db(db_path)
            try:
                summary3 = get_progress_summary(conn)
                self.assertEqual(summary3["done"], 1)
                self.assertEqual(summary3["needs_review"], 0)
            finally:
                conn.close()

    def test_garbled_text_fallback_and_digit_box_merging(self):
        garbled = "' 1十億 ' I百万 ' ’千 ' ’円\n38 久保田吉彦 I 1 I 0 I 0 I 0"
        self.assertTrue(is_garbled_scanner_text(garbled))
        self.assertFalse(_looks_like_usable_text(garbled))

        clean = "政治活動費 支出明細 令和7年5月1日 会議費 100,000円"
        self.assertFalse(is_garbled_scanner_text(clean))
        self.assertTrue(_looks_like_usable_text(clean))

        grid = [
            [("(その7)", 1.0), ("", 1.0), ("", 1.0), ("", 1.0), ("", 1.0), ("", 1.0), ("", 1.0)],
            [("寄附者氏名", 1.0), ("十億", 1.0), ("百万", 1.0), ("千", 1.0), ("", 1.0), ("", 1.0), ("円", 1.0)],
            [("山田 太郎", 1.0), ("", 1.0), ("1", 1.0), ("0", 1.0), ("0", 1.0), ("0", 1.0), ("0", 1.0)],
            [("合計", 1.0), ("", 1.0), ("1", 1.0), ("0", 1.0), ("0", 1.0), ("0", 1.0), ("0", 1.0)],
        ]
        raw_rows, page_total = _parse_grid_rows(grid, section_type="寄附")
        self.assertEqual(len(raw_rows), 1)
        self.assertEqual(raw_rows[0]["amount_candidates"], [10000])
        self.assertEqual(page_total, 10000)

    def test_dashed_vertical_line_removal_and_tail_loop_cleanup(self):
        # Synthetic cell with '100' plus two full-height dashed vertical dividers
        pil_img = Image.new("RGB", (260, 90), "white")
        draw = ImageDraw.Draw(pil_img)
        font = ImageFont.truetype(r"C:\Windows\Fonts\msgothic.ttc", 36)
        draw.text((22, 26), "1", fill="black", font=font)
        draw.text((108, 26), "0", fill="black", font=font)
        draw.text((196, 26), "0", fill="black", font=font)
        # Draw dashed vertical dividers at x=80 and x=170 spanning full cell height
        for x in (80, 170):
            for y in range(2, 88, 12):
                draw.line([(x, y), (x, min(88, y + 6))], fill="black", width=2)

        img_bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        cleaned = remove_dashed_vertical_lines(img_bgr)
        cleaned_gray = cv2.cvtColor(cleaned, cv2.COLOR_BGR2GRAY)

        # Dashed divider columns should be erased to white while digit pixels remain dark
        self.assertEqual(int(np.sum(cleaned_gray[:, 78:83] < 200)), 0)
        self.assertEqual(int(np.sum(cleaned_gray[:, 168:173] < 200)), 0)
        self.assertGreater(int(np.sum(cleaned_gray[:, 18:55] < 200)), 40)

        self.assertEqual(
            _clean_parseq_tail_loops("群馬県邑楽郡大泉町西小泉2-17-17-17-17-17"),
            "群馬県邑楽郡大泉町西小泉2-17",
        )
        self.assertEqual(
            _clean_parseq_tail_loops("Comple the the the and the and 小林啓二三"),
            "小林啓二三",
        )
        self.assertEqual(_clean_parseq_tail_loops("1,00000000000000000000"), "1,")

    def test_form_detection_and_template_parsers(self):
        from pipeline.forms import (
            detect_form_number,
            join_split_amount_cells,
            parse_form_detail_grid,
            parse_son1_cover,
            parse_son2_summary,
        )

        # Top-left ROI / text-based form number detection
        self.assertEqual(detect_form_number(1, None, "(その１) 収支報告書 政治団体の名称")[0], 1)
        self.assertEqual(detect_form_number(2, None, "(その２) １ 収支の総括表 収入総額")[0], 2)
        self.assertEqual(detect_form_number(6, None, "(その７) 寄附の内訳")[0], 7)
        self.assertEqual(detect_form_number(12, None, "(その15) 政治活動費の内訳")[0], 15)
        self.assertEqual(detect_form_number(20, None, "(その20) 宣誓書 添付書類")[0], 20)

        # Split digit-box amount merging
        self.assertEqual(join_split_amount_cells(["- 1 0", "0 0 0"]), 10000)
        self.assertEqual(join_split_amount_cells(["1", "0 0 0", "0 0 0"]), 1000000)
        self.assertEqual(join_split_amount_cells(["1. 0 0", "0 0 0"]), 100000)

        # その1 cover parser
        cover_grid = [
            [("政治団体の名称", 0.99), ("テスト後援会", 0.98)],
            [("■ 国会議員関係政治団体", 0.95), ("□ 資金管理団体", 0.95)],
        ]
        cover_rows = parse_son1_cover(cover_grid)
        self.assertEqual(cover_rows[0]["payer_or_payee"], "テスト後援会")
        self.assertEqual(cover_rows[1]["remarks"], "国会議員関係政治団体")

        # その2 summary parser
        sum_grid = [
            [("収入総額", 0.98), ("1 2", "0 0 0", "0 0 0")],
            [("支出総額", 0.97), ("", "5 0 0", "0 0 0")],
        ]
        sum_rows, inc_tot = parse_son2_summary(
            [[("収入総額", 0.98), ("1 2", 0.98), ("0 0 0", 0.98), ("0 0 0", 0.98)],
             [("支出総額", 0.97), ("5 0 0", 0.97), ("0 0 0", 0.97)]]
        )
        self.assertEqual(inc_tot, 12000000)
        self.assertEqual([r["amount_candidates"][0] for r in sum_rows], [12000000, 500000])

        # その7 detail parser with leading index column & split digit columns
        son7_grid = [
            [("34", 0.9), ("小林啓二三", 0.9), (". 1 0", 0.8), ("0 0 0", 0.85), ("R7/1/8", 0.92), ("東京都大田区西蒲田1-12-13", 0.9), ("会社員", 0.95)],
            [("38", 0.9), ("久保田吉彦", 0.9), ("1", 0.9), ("0 0 0", 0.9), ("0 0 0", 0.9), ("R7/1/15", 0.95), ("群馬県邑楽郡大泉町西小泉2-17", 0.9), ("社会保険労務士", 0.95)],
            [("小計", 0.9), ("", 1.0), ("1", 0.9), ("0 1 0", 0.9), ("0 0 0", 0.9)],
        ]
        detail_rows, page_tot = parse_form_detail_grid(7, son7_grid)
        self.assertEqual(len(detail_rows), 2)
        self.assertEqual(detail_rows[0]["payer_or_payee"], "小林啓二三")
        self.assertEqual(detail_rows[0]["amount_candidates"], [10000])
        self.assertEqual(detail_rows[0]["date_str"], "R7/1/8")
        self.assertEqual(detail_rows[0]["occupation"], "会社員")
        self.assertEqual(detail_rows[1]["amount_candidates"], [1000000])
        self.assertEqual(page_tot, 1010000)

    def test_dust_speck_tight_crop_prevents_repetition(self):
        """1-2px scanner specks near right border must be dropped so crop stays tight around actual text."""
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from pipeline.extractor import _split_horizontal_text_bands

        img = np.full((97, 838, 3), 255, dtype=np.uint8)
        pil_img = Image.fromarray(img)
        draw = ImageDraw.Draw(pil_img)
        font_path = r"C:\Windows\Fonts\msgothic.ttc"
        font = ImageFont.truetype(font_path, 36) if os.path.exists(font_path) else ImageFont.load_default()
        draw.text((10, 25), "山谷 宣章", fill=(0, 0, 0), font=font)
        img = np.array(pil_img)
        # Inject isolated 2x2 scanner dust speck far to the right
        img[42:44, 830:832] = 0
        img[45:47, 240:242] = 0

        bands = _split_horizontal_text_bands(img)
        self.assertEqual(len(bands), 1)
        self.assertLess(bands[0].shape[1], 350)

    def test_rapidocr_engine_cell_and_batch(self):
        """RapidOcrEngine handles tight cell images and split multi-line amount cells."""
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from pipeline.extractor import RapidOcrEngine
        from pipeline.forms import join_split_amount_cells

        self.assertEqual(join_split_amount_cells(["}十億", "万百", "千\n1 0", "円\n0 0 0"]), 10000)

        engine = RapidOcrEngine()
        img = np.full((70, 260, 3), 255, dtype=np.uint8)
        pil_img = Image.fromarray(img)
        draw = ImageDraw.Draw(pil_img)
        font_path = r"C:\Windows\Fonts\msgothic.ttc"
        font = ImageFont.truetype(font_path, 34) if os.path.exists(font_path) else ImageFont.load_default()
        draw.text((12, 16), "100,000円", fill=(0, 0, 0), font=font)
        text, conf = engine.recognize_cell(np.array(pil_img))
        self.assertIn("100", text)
        self.assertGreater(conf, 0.5)

    def test_hallucination_cleanup_and_noisy_values(self):
        """PARSEQ tail-loop and ASCII/symbol hallucinations must be cleaned or flagged."""
        from pipeline.extractor import _clean_parseq_tail_loops, _is_ocr_hallucination

        self.assertEqual(_clean_parseq_tail_loops("將藤近藤近藤近"), "將藤近")
        self.assertEqual(_clean_parseq_tail_loops("支 出 総 額 額 總 額 總 額 額 總 總 總 額 額"), "支 出 総 額 總 額")
        self.assertEqual(_clean_parseq_tail_loops("State Pred Cond of Conter"), "")
        self.assertTrue(_is_ocr_hallucination("$1,,,", 0.59))
        self.assertTrue(_is_ocr_hallucination("0.0 一一 一一 一一 $1,00,,,, 一 一一", 0.45))
        self.assertTrue(_is_ocr_hallucination("State Pred Cond of Conter", 0.59))
        self.assertFalse(_is_ocr_hallucination("会社役員", 0.95))

    def test_subtotal_group_consolidation_in_detail_grid(self):
        """Subtotal groups unify OCR jitter (names, addresses, occupations) via weighted voting."""
        from pipeline.forms import parse_form_detail_grid

        son7_grid = [
            [("1", 0.99), ("遠藤潤一", 0.97), ("1 0", 0.97), ("0 0 0", 0.97), ("R7/1/24", 0.97), ("北海道天塩郡天塩町更岸2012-4", 0.96), ("酪農業", 0.96)],
            [("2", 0.99), ("將藤近", 0.70), ("1 0", 0.95), ("0 0 0", 0.95), ("R7/1/24", 0.95), ("京都府京都市西京区松室追上ゲ町9-13", 0.95), ("会社役員", 0.95)],
            [("3", 0.99), ("近藤 將", 0.98), ("1 0", 0.98), ("0 0 0", 0.98), ("R7/2/25", 0.98), ("京都府京都市西京区松室追上ゲ町9-13", 0.98), ("会社役員", 0.98)],
            [("4", 0.99), ("近藤 將", 0.97), ("1 0", 0.97), ("0 0 0", 0.97), ("R7/3/26", 0.97), ("(1) (1) (1) 9-13", 0.45), ("(2)", 0.42)],
            [("", 0.99), ("(小計)", 0.99), ("3 0", 0.99), ("0 0 0", 0.99)],
            [("", 0.99), ("この頁の小計", 0.99), ("4 0", 0.99), ("0 0 0", 0.99)],
        ]
        rows, page_tot = parse_form_detail_grid(7, son7_grid)
        self.assertEqual(len(rows), 4)
        self.assertEqual(page_tot, 40000)
        self.assertEqual(rows[0]["payer_or_payee"], "遠藤潤一")
        for r in rows[1:]:
            self.assertEqual(r["payer_or_payee"], "近藤 將")
            self.assertEqual(r["address"], "京都府京都市西京区松室追上ゲ町9-13")
            self.assertEqual(r["occupation"], "会社役員")

    def test_cross_page_subtotal_group_consolidation(self):
        """Same-entity rows split across adjacent pages unify across pages in SQLite."""
        from pipeline.db import commit_page_result, connect_db, consolidate_cross_page_groups, init_schema

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "cross_page.pdf")
            _make_scanned_pdf(pdf_path)
            db_path = os.path.join(tmp, "cross.db")
            conn = connect_db(db_path)
            try:
                init_schema(conn)
                from pipeline.db import register_pdf_files
                register_pdf_files(conn, tmp)
                jobs = conn.execute("SELECT job_id, file_id, page_no FROM page_jobs ORDER BY page_no").fetchall()
                commit_page_result(
                    conn,
                    jobs[0]["job_id"],
                    jobs[0]["file_id"],
                    1,
                    [
                        {
                            "section_type": "その7(寄附の内訳)",
                            "item_name": None,
                            "amount": 10000,
                            "date_str": "R7/1/16",
                            "payer_or_payee": "寺田 悌三",
                            "address": "京都府向日市上植野町北淀井13-17",
                            "occupation": "無職",
                            "confidence": 0.98,
                        },
                        {
                            "section_type": "その7(寄附の内訳)",
                            "item_name": None,
                            "amount": 10000,
                            "date_str": "R7/4/18",
                            "payer_or_payee": "寺田 悌三",
                            "address": "(1) (1) (1) (15-17 (1)",
                            "occupation": None,
                            "confidence": 0.45,
                        },
                        {
                            "section_type": "その7(寄附の内訳)",
                            "item_name": None,
                            "amount": None,
                            "date_str": None,
                            "payer_or_payee": "その他の寄附",
                            "address": None,
                            "occupation": None,
                            "confidence": 0.99,
                        },
                    ],
                    0,
                )
                commit_page_result(
                    conn,
                    jobs[1]["job_id"],
                    jobs[1]["file_id"],
                    2,
                    [
                        {
                            "section_type": "その7(寄附の内訳)",
                            "item_name": None,
                            "amount": 10000,
                            "date_str": "R7/6/17",
                            "payer_or_payee": "寺田 悌三",
                            "address": "京都府向日市上植野町北淀井13-17",
                            "occupation": "無職",
                            "confidence": 0.98,
                        },
                        {
                            "section_type": "その7(寄附の内訳)",
                            "item_name": None,
                            "amount": 100000,
                            "date_str": "R7/1/17",
                            "payer_or_payee": "高木 一德",
                            "address": "大阪府枚方市香里ケ丘10-3735-1",
                            "occupation": "歯科医師",
                            "confidence": 0.90,
                        },
                    ],
                    0,
                )
                updated = consolidate_cross_page_groups(conn, jobs[0]["file_id"])
                self.assertEqual(updated, 1)
                fixed = conn.execute(
                    "SELECT address, occupation FROM extracted_rows WHERE date_str = 'R7/4/18'"
                ).fetchone()
                self.assertEqual(fixed["address"], "京都府向日市上植野町北淀井13-17")
                self.assertEqual(fixed["occupation"], "無職")
            finally:
                conn.close()

    def test_graceful_stop_event_and_sleep_preventer(self):
        from run_batch import WindowsSleepPreventer

        with WindowsSleepPreventer() as sp:
            if sys.platform == "win32":
                self.assertTrue(sp._active)
        self.assertFalse(sp._active)

        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "two_pages.pdf")
            db_path = os.path.join(tmp, "stop_test.db")
            _make_scanned_pdf(pdf_path)

            stop_evt = threading.Event()
            call_count = 0

            class StopAfterFirstOcr:
                def recognize_region(self, img_bgr):
                    nonlocal call_count
                    call_count += 1
                    stop_evt.set()
                    return "100,000円", 0.95

            s = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_path,
                ocr_engine=StopAfterFirstOcr(),
                stop_event=stop_evt,
                install_signal_handlers=False,
            )
            # Current page finishes & commits atomically; second page stays pending
            self.assertEqual(s["interrupted"], 1)
            self.assertEqual(s["done"], 1)
            self.assertEqual(s["pending"], 1)
            self.assertGreaterEqual(call_count, 1)

    def test_ndlocr_device_selection_and_auto_fallback(self):
        with patch("pipeline.ov_backend.is_openvino_npu_available", return_value=False):
            eng_npu = NdlOcrEngine(device="npu")
            with self.assertRaises(RuntimeError):
                eng_npu._ensure_loaded()

            eng_auto = NdlOcrEngine(device="auto")
            eng_auto._ensure_loaded()
            self.assertEqual(eng_auto.active_device, "cpu")
            self.assertIsNotNone(eng_auto._detector)
            self.assertIsNotNone(eng_auto._rec30)

    def test_ndlocr_hybrid_npu_matches_cpu_on_scanned_pdf(self):
        from pipeline.ov_backend import is_openvino_npu_available

        if not is_openvino_npu_available():
            self.skipTest("OpenVINO NPU device is not available on this host.")

        with tempfile.TemporaryDirectory() as tmp:
            pdf_dir = os.path.join(tmp, "pdfs")
            os.makedirs(pdf_dir, exist_ok=True)
            pdf_path = os.path.join(pdf_dir, "scanned_two_pages.pdf")
            _make_scanned_pdf(pdf_path)

            db_cpu = os.path.join(tmp, "cpu.db")
            db_npu = os.path.join(tmp, "npu.db")

            eng_cpu = NdlOcrEngine(device="cpu")
            eng_npu = NdlOcrEngine(device="npu")

            sum_cpu = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_cpu,
                ocr_engine=eng_cpu,
                install_signal_handlers=False,
            )
            sum_npu = run_batch(
                pdf_dir=pdf_dir,
                db_path=db_npu,
                ocr_engine=eng_npu,
                install_signal_handlers=False,
            )

            self.assertEqual(eng_cpu.active_device, "cpu")
            self.assertEqual(eng_npu.active_device, "npu_hybrid")
            self.assertEqual(sum_cpu["done"], 2)
            self.assertEqual(sum_npu["done"], 2)
            self.assertEqual(sum_cpu["extracted_rows"], sum_npu["extracted_rows"])

            def _fetch_rows(db_p):
                c = connect_db(db_p)
                try:
                    return [
                        tuple(r)
                        for r in c.execute(
                            "SELECT page_no, section_type, item_name, amount, date_str, payer_or_payee, address, occupation "
                            "FROM extracted_rows ORDER BY page_no, row_id"
                        ).fetchall()
                    ]
                finally:
                    c.close()

            self.assertEqual(_fetch_rows(db_cpu), _fetch_rows(db_npu))

    def test_strikethrough_band_detection_and_single_band_non_interference(self):
        """Drop 59 (CR-OQ-11): 2-band strikethrough tagging without altering clean 1-band cells."""
        font = ImageFont.truetype(r"C:\Windows\Fonts\msgothic.ttc", 22)

        # 1. Clean 1-band cell must have low middle density and zero ⟦STRIKE:...⟧ tags
        clean_pil = Image.new("RGB", (260, 44), "white")
        ImageDraw.Draw(clean_pil).text((18, 10), "8 2 8", fill="black", font=font)
        clean_bgr = cv2.cvtColor(np.array(clean_pil), cv2.COLOR_RGB2BGR)
        self.assertLess(compute_band_strikethrough_score(clean_bgr), 0.60)
        bands_clean = _split_horizontal_text_bands(clean_bgr)
        self.assertEqual(len(bands_clean), 1)

        # 2. Stacked 2-band cell: upper unstruck "8 2 8", lower "8 6 8" crossed by horizontal line
        st_pil = Image.new("RGB", (260, 82), "white")
        st_draw = ImageDraw.Draw(st_pil)
        st_draw.text((20, 6), "8 2 8", fill="black", font=font)
        st_draw.text((20, 46), "8 6 8", fill="black", font=font)
        st_draw.line([(8, 57), (252, 57)], fill="black", width=3)
        st_bgr = cv2.cvtColor(np.array(st_pil), cv2.COLOR_RGB2BGR)

        eng = NdlOcrEngine(device="cpu")
        txt, _ = eng.recognize_cell(st_bgr)
        self.assertIn("⟦STRIKE:", txt)
        unstruck, struck = split_unstruck_and_struck(txt)
        self.assertTrue(unstruck.strip())
        self.assertTrue(struck.strip())
        self.assertEqual(normalize_text("R7/6/23\n⟦STRIKE:R7/6/30⟧"), "R7/6/23")

        # 3. Fused 2-line image where bottom stroke connects vertically to lower line's strikethrough
        fused_pil = Image.new("RGB", (260, 76), "white")
        fd = ImageDraw.Draw(fused_pil)
        fd.text((20, 8), "8 2 8", fill="black", font=font)
        fd.text((20, 40), "8 6 8", fill="black", font=font)
        fd.line([(8, 51), (252, 51)], fill="black", width=3)
        # Single thin accidental bridge pixel column connecting top & bottom band
        fd.line([(120, 26), (120, 42)], fill="black", width=1)
        fused_bgr = cv2.cvtColor(np.array(fused_pil), cv2.COLOR_RGB2BGR)
        fused_bands = _split_horizontal_text_bands(fused_bgr)
        self.assertEqual(len(fused_bands), 2)

    def test_drop65_pdf_list_son2_zero_skip_fundmesh_mode_and_structured_json(self):
        """Drop 65: pdf_paths registration, Son-2 zero-activity skip, fundmesh 9-form filter, structured_json zero-reOCR."""
        from pipeline.base_db import sync_batch_db_to_base_db
        from pipeline.db import init_schema, register_pdf_files
        from pipeline.extractor import PageExtractionResult, is_son2_zero_activity

        self.assertTrue(
            is_son2_zero_activity(
                {
                    "carry_over_prev": 50000,
                    "income_current_year": 0,
                    "total_income": 50000,
                    "total_expense": 0,
                    "carry_over_next": 50000,
                }
            )
        )
        self.assertFalse(is_son2_zero_activity({"income_current_year": None, "total_expense": 0}))
        self.assertFalse(is_son2_zero_activity({"income_current_year": 0, "total_expense": 0, "donation_total": 10000}))

        with tempfile.TemporaryDirectory() as tmp:
            zero_pdf = os.path.join(tmp, "2025_東京都_テスト0円団体.pdf")
            active_pdf = os.path.join(tmp, "2025_東京都_テスト有収支団体.pdf")
            for p in (zero_pdf, active_pdf):
                c = canvas.Canvas(p, pagesize=A4)
                for _i in range(4):
                    c.drawString(50, 750, "dummy")
                    c.showPage()
                c.save()

            db_path = os.path.join(tmp, "batch.db")
            base_db = os.path.join(tmp, "base.db")
            conn = connect_db(db_path)
            init_schema(conn)
            with self.assertRaises(FileNotFoundError):
                register_pdf_files(conn, pdf_paths=[os.path.join(tmp, "missing.pdf")])
            reg_cnt, job_cnt = register_pdf_files(conn, pdf_paths=[zero_pdf, active_pdf])
            self.assertEqual((reg_cnt, job_cnt), (2, 8))
            conn.close()

            calls = []

            def fake_extract(doc_cache, ocr_engine, file_id, file_path, page_no, dpi=300, enable_column_constraints=True, forms_mode="all"):
                calls.append((os.path.basename(file_path), page_no, forms_mode))
                is_zero_file = "0円" in file_path
                if page_no == 2:
                    if is_zero_file:
                        return PageExtractionResult(
                            source_type="ocr",
                            raw_rows=[],
                            detected_form_no=2,
                            structured_data={
                                "carry_over_prev": 0,
                                "income_current_year": 0,
                                "total_income": 0,
                                "total_expense": 0,
                                "carry_over_next": 0,
                            },
                        )
                    return PageExtractionResult(
                        source_type="ocr",
                        raw_rows=[],
                        detected_form_no=2,
                        structured_data={
                            "carry_over_prev": 100000,
                            "income_current_year": 500000,
                            "total_income": 600000,
                            "total_expense": 200000,
                            "carry_over_next": 400000,
                        },
                    )
                if page_no == 1:
                    return PageExtractionResult(
                        source_type="ocr",
                        raw_rows=[],
                        detected_form_no=1,
                        structured_data={"org_name_raw": "テスト有収支団体", "is_fund_mgmt_org": 1},
                    )
                if page_no == 3:
                    return PageExtractionResult(
                        source_type="ocr",
                        raw_rows=[
                            {
                                "section_type": "その7(寄附の内訳)",
                                "item_name": None,
                                "amount_raw": "100,000",
                                "date_str": "R7/5/1",
                                "payer_or_payee": "山田 太郎",
                                "address": "東京都千代田区1-1",
                                "occupation": "会社役員",
                                "confidence": 0.95,
                            }
                        ],
                        detected_form_no=7,
                    )
                # Page 4: Form 17 skipped under forms_mode='fundmesh'
                return PageExtractionResult(
                    source_type="ocr",
                    raw_rows=[],
                    detected_form_no=17,
                    is_skipped=(forms_mode == "fundmesh"),
                )

            class _DummyEngine:
                def recognize_region(self, img):
                    return "", 1.0

            with patch("run_batch.extract_page_raw", side_effect=fake_extract):
                summary = run_batch(
                    pdf_list=[zero_pdf, active_pdf],
                    db_path=db_path,
                    ocr_engine=_DummyEngine(),
                    skip_postprocess=True,
                    forms_mode="fundmesh",
                    son2_zero_skip=True,
                )

            # Zero-activity file MUST have run page 2 ONLY (pages 1, 3, 4 skipped without calling extract_page_raw!)
            zero_calls = [c for c in calls if "0円" in c[0]]
            self.assertEqual(zero_calls, [("2025_東京都_テスト0円団体.pdf", 2, "fundmesh")])
            # Active file MUST have evaluated page 2 FIRST before pages 1, 3, 4!
            active_calls = [c[1] for c in calls if "有収支" in c[0]]
            self.assertEqual(active_calls[0], 2)
            self.assertEqual(sorted(active_calls), [1, 2, 3, 4])
            self.assertEqual(summary["zero_activity_files"], 1)
            self.assertEqual(summary["skipped"], 4)  # 3 skipped pages in zero_pdf + form 17 page in active_pdf

            # Verify Base DB sync skips zero_pdf AND reuses structured_json without calling extract_structured_form_page
            with patch(
                "pipeline.base_db.extract_structured_form_page",
                side_effect=AssertionError("Base DB sync should not re-OCR when structured_json is populated!"),
            ):
                bstats = sync_batch_db_to_base_db(
                    batch_db_path=db_path,
                    base_db_path=base_db,
                    forms_mode="fundmesh",
                    skip_zero_activity=True,
                )
            self.assertEqual(bstats["skipped_zero_files"], 1)
            self.assertEqual(bstats["reports"], 1)
            self.assertEqual(bstats["detail_rows"], 1)

    def test_resumable_enrich_marks_and_resumes_unenriched_completed_files(self):
        from pipeline.db import commit_page_result, get_unenriched_completed_file_ids, init_schema, mark_file_enriched, register_pdf_files

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "2025_東京都_既エンリッチ.pdf")
            p2 = os.path.join(tmp, "2025_大阪府_未エンリッチ.pdf")
            for p in (p1, p2):
                c = canvas.Canvas(p, pagesize=A4)
                c.drawString(50, 750, "dummy")
                c.showPage()
                c.save()

            db_path = os.path.join(tmp, "batch.db")
            conn = connect_db(db_path)
            init_schema(conn)
            register_pdf_files(conn, pdf_paths=[p1, p2])
            jobs = conn.execute("SELECT job_id, file_id, page_no FROM page_jobs ORDER BY file_id").fetchall()
            for jb in jobs:
                commit_page_result(
                    conn,
                    job_id=int(jb["job_id"]),
                    file_id=int(jb["file_id"]),
                    page_no=int(jb["page_no"]),
                    rows=[{"section_type": "その7", "payer_or_payee": "山田 太郎", "amount": 10000, "address": "東京都港区芝公園4-2-8"}],
                    needs_review=0,
                    detected_form_no=7,
                )
            fids = [int(r[0]) for r in conn.execute("SELECT file_id FROM pdf_files ORDER BY file_id").fetchall()]
            mark_file_enriched(conn, fids[0])
            self.assertEqual(get_unenriched_completed_file_ids(conn), [fids[1]])
            conn.close()

            enriched_calls = []

            def _fake_enrich(c_conn, fid, **kwargs):
                enriched_calls.append(fid)
                return {
                    "enriched_rows": 1,
                    "assigned_entity_ids": 0,
                    "corporation": 0,
                    "unidentified_corp": 0,
                    "political_org": 0,
                    "individual": 0,
                    "flagged_rows": 0,
                }

            class _DummyAddr:
                def preflight_check(self):
                    return None

            class _DummyCorp:
                def preflight_check(self):
                    return None

            with patch("run_batch.enrich_file_rows", side_effect=_fake_enrich):
                run_batch(
                    pdf_list=[p1, p2],
                    db_path=db_path,
                    skip_postprocess=False,
                    address_resolver=_DummyAddr(),
                    corp_resolver=_DummyCorp(),
                )
            self.assertEqual(enriched_calls, [fids[1]])

            conn = connect_db(db_path)
            self.assertEqual(get_unenriched_completed_file_ids(conn), [])
            conn.close()

            # Second resume must not re-run enrich_file_rows
            with patch("run_batch.enrich_file_rows", side_effect=AssertionError("already enriched")):
                run_batch(
                    pdf_list=[p1, p2],
                    db_path=db_path,
                    skip_postprocess=False,
                    address_resolver=_DummyAddr(),
                    corp_resolver=_DummyCorp(),
                )

    def test_register_pdf_files_chunked_commit_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "batch.db")
            conn = connect_db(db_path)
            init_schema(conn)
            try:
                with self.assertRaises(ValueError):
                    register_pdf_files(conn, pdf_paths=[], chunk_size=0)

                pdf_paths = []
                for idx in range(1, 6):
                    p = os.path.join(tmp, f"2025_東京都_分割登録{idx}.pdf")
                    c = canvas.Canvas(p, pagesize=A4)
                    c.drawString(50, 750, f"page {idx}")
                    c.showPage()
                    c.save()
                    pdf_paths.append(p)

                reg_cnt, job_cnt = register_pdf_files(conn, pdf_paths=pdf_paths, chunk_size=2)
                self.assertEqual(reg_cnt, 5)
                self.assertEqual(job_cnt, 5)
                self.assertEqual(int(conn.execute("SELECT COUNT(*) FROM pdf_files").fetchone()[0]), 5)
                self.assertEqual(int(conn.execute("SELECT COUNT(*) FROM page_jobs").fetchone()[0]), 5)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
