# -*- coding: utf-8 -*-
"""Unit tests for scripts/consolidate_pdf_storage.py and unified Reports inventory loading."""

import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.consolidate_pdf_storage import consolidate_pdf_storage  # noqa: E402
from scripts.run_phase1_refresh import load_full_inventory  # noqa: E402


def _write_pdf(path: Path, payload: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


class TestConsolidatePdfStorage(unittest.TestCase):
    def _setup_fixture(self, tmp_path: Path):
        rep25 = tmp_path / "Reports" / "2025"
        rep24 = tmp_path / "Reports" / "2024"
        ss26_dir = tmp_path / "seijishikin_reports" / "SS20261127" / "pdfs"
        ss25_dir = tmp_path / "seijishikin_reports" / "SS20251128" / "pdfs"
        rep25.mkdir(parents=True)
        rep24.mkdir(parents=True)
        ss26_dir.mkdir(parents=True)
        ss25_dir.mkdir(parents=True)

        # Duplicate pair 1: SS20261127 vs Reports/2025 canonical
        p_a_rep = rep25 / "2025_総務省_自由主義研究会.pdf"
        p_a_ss = ss26_dir / "102430_0022.pdf"
        h_a = _write_pdf(p_a_rep, b"%PDF-1.4\nORG-A-DATA\n")
        _write_pdf(p_a_ss, b"%PDF-1.4\nORG-A-DATA\n")

        # Duplicate pair 2: BOTH SS20261127 and Reports/2025 exist in base.db & batch.db (collision)
        p_b_rep = rep25 / "2025_総務省_祐志会.pdf"
        p_b_ss = ss26_dir / "105640_0012.pdf"
        h_b = _write_pdf(p_b_rep, b"%PDF-1.4\nORG-B-DATA\n")
        _write_pdf(p_b_ss, b"%PDF-1.4\nORG-B-DATA\n")

        # Internal Reports/2025 duplicate pair: clean name vs _unnamed suffix
        p_c_clean = rep25 / "2025_長崎県_梅原和喜政治経済研究会.pdf"
        p_c_unnamed = rep25 / "2025_長崎県_梅原和喜政治経済研究会_unnamed.pdf"
        h_c = _write_pdf(p_c_clean, b"%PDF-1.4\nORG-C-DATA\n")
        _write_pdf(p_c_unnamed, b"%PDF-1.4\nORG-C-DATA\n")

        # index_meta.json files
        (tmp_path / "seijishikin_reports" / "SS20261127" / "index_meta.json").write_text(
            json.dumps(
                {
                    "release_id": "SS20261127",
                    "entries": [
                        {
                            "index_candidate_name": "逢沢 一郎",
                            "office_type": "衆議院議員",
                            "org_name": "自由主義研究会",
                            "pdf_filename": "102430_0022.pdf",
                            "local_rel_path": "seijishikin_reports/SS20261127/pdfs/102430_0022.pdf",
                            "source_url": "https://example.go.jp/102430_0022.pdf",
                        },
                        {
                            "index_candidate_name": "鈴木 俊一",
                            "office_type": "衆議院議員",
                            "org_name": "祐志会 （略字にて表記しています）",
                            "pdf_filename": "105640_0012.pdf",
                            "local_rel_path": "seijishikin_reports/SS20261127/pdfs/105640_0012.pdf",
                            "source_url": "https://example.go.jp/105640_0012.pdf",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (tmp_path / "seijishikin_reports" / "SS20251128" / "index_meta.json").write_text(
            json.dumps({"release_id": "SS20251128", "entries": []}, ensure_ascii=False),
            encoding="utf-8",
        )

        # Download CSV
        csv_path = tmp_path / "Reports" / "2025_download_list.csv"
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(
                f,
                fieldnames=["データソース", "区分", "政治団体名/リンク名", "ダウンロードURL", "保存ファイル名", "保存先パス", "ダウンロード済みフラグ"],
            )
            w.writeheader()
            w.writerow(
                {
                    "データソース": "総務省",
                    "区分": "国会議員関係政治団体",
                    "政治団体名/リンク名": "自由主義研究会",
                    "ダウンロードURL": "https://example.go.jp/102430_0022.pdf",
                    "保存ファイル名": p_a_rep.name,
                    "保存先パス": str(p_a_rep),
                    "ダウンロード済みフラグ": "既ダウンロード",
                }
            )
            w.writerow(
                {
                    "データソース": "総務省",
                    "区分": "国会議員関係政治団体",
                    "政治団体名/リンク名": "祐志会",
                    "ダウンロードURL": "https://example.go.jp/105640_0012.pdf",
                    "保存ファイル名": p_b_rep.name,
                    "保存先パス": str(p_b_rep),
                    "ダウンロード済みフラグ": "既ダウンロード",
                }
            )
            w.writerow(
                {
                    "データソース": "長崎県",
                    "区分": "資金管理団体",
                    "政治団体名/リンク名": "梅原和喜政治経済研究会",
                    "ダウンロードURL": "https://pref.nagasaki.jp/c_unnamed.pdf",
                    "保存ファイル名": p_c_unnamed.name,
                    "保存先パス": str(p_c_unnamed),
                    "ダウンロード済みフラグ": "既ダウンロード",
                }
            )
            w.writerow(
                {
                    "データソース": "長崎県",
                    "区分": "資金管理団体",
                    "政治団体名/リンク名": "梅原和喜政治経済研究会",
                    "ダウンロードURL": "https://pref.nagasaki.jp/c_clean.pdf",
                    "保存ファイル名": p_c_clean.name,
                    "保存先パス": str(p_c_clean),
                    "ダウンロード済みフラグ": "既ダウンロード",
                }
            )

        # Build minimal base.db & batch.db
        db_dir = tmp_path / "data" / "private" / "phase1_r7_refresh"
        db_dir.mkdir(parents=True)
        base_db = db_dir / "base.db"
        batch_db = db_dir / "batch.db"

        bconn = sqlite3.connect(str(base_db))
        bconn.executescript(
            """
            CREATE TABLE base_reports (report_uid INTEGER PRIMARY KEY);
            CREATE TABLE pdf_files (
                file_id INTEGER PRIMARY KEY,
                report_uid INTEGER NOT NULL REFERENCES base_reports(report_uid) ON DELETE CASCADE,
                file_path TEXT NOT NULL UNIQUE,
                file_hash TEXT NOT NULL
            );
            CREATE TABLE page_jobs (
                job_id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
                status TEXT NOT NULL
            );
            CREATE TABLE core_reports (
                report_uid INTEGER PRIMARY KEY,
                local_pdf_path TEXT NOT NULL DEFAULT '',
                parse_status TEXT NOT NULL DEFAULT 'parsed',
                verified_status TEXT NOT NULL DEFAULT ''
            );
            """
        )
        for ruid in (1, 2, 3, 4, 5):
            bconn.execute("INSERT INTO base_reports VALUES (?)", (ruid,))
        bconn.execute("INSERT INTO pdf_files VALUES (10, 1, ?, ?)", (str(p_a_ss), h_a))
        bconn.execute("INSERT INTO page_jobs VALUES (100, 10, 'done')")
        bconn.execute("INSERT INTO core_reports VALUES (1, ?, 'parsed', 'exact')", (str(p_a_ss),))

        bconn.execute("INSERT INTO pdf_files VALUES (20, 2, ?, ?)", (str(p_b_ss), h_b))
        bconn.execute("INSERT INTO pdf_files VALUES (21, 3, ?, ?)", (str(p_b_rep), h_b))
        bconn.execute("INSERT INTO page_jobs VALUES (200, 20, 'done')")
        bconn.execute("INSERT INTO page_jobs VALUES (201, 21, 'done')")
        bconn.execute("INSERT INTO core_reports VALUES (2, ?, 'parsed', 'exact')", (str(p_b_ss),))
        bconn.execute("INSERT INTO core_reports VALUES (3, ?, 'parsed', 'exact')", (str(p_b_rep),))

        bconn.execute("INSERT INTO pdf_files VALUES (30, 4, ?, ?)", (str(p_c_unnamed), h_c))
        bconn.execute("INSERT INTO pdf_files VALUES (31, 5, ?, ?)", (str(p_c_clean), h_c))
        bconn.execute("INSERT INTO page_jobs VALUES (300, 30, 'done')")
        bconn.execute("INSERT INTO page_jobs VALUES (301, 31, 'done')")
        bconn.execute("INSERT INTO core_reports VALUES (4, ?, 'parsed', 'exact')", (str(p_c_unnamed),))
        bconn.execute("INSERT INTO core_reports VALUES (5, ?, 'parsed', 'exact')", (str(p_c_clean),))
        bconn.commit()
        bconn.close()

        bat = sqlite3.connect(str(batch_db))
        bat.executescript(
            """
            CREATE TABLE pdf_files (
                file_id INTEGER PRIMARY KEY,
                file_path TEXT NOT NULL UNIQUE,
                file_hash TEXT NOT NULL,
                is_zero_activity INTEGER NOT NULL DEFAULT 0,
                is_enriched INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE page_jobs (
                job_id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
                status TEXT NOT NULL
            );
            CREATE TABLE extracted_rows (
                row_id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE
            );
            """
        )
        bat.execute("INSERT INTO pdf_files VALUES (10, ?, ?, 0, 1)", (str(p_a_ss), h_a))
        bat.execute("INSERT INTO page_jobs VALUES (100, 10, 'done')")
        bat.execute("INSERT INTO pdf_files VALUES (20, ?, ?, 0, 1)", (str(p_b_ss), h_b))
        bat.execute("INSERT INTO pdf_files VALUES (21, ?, ?, 0, 1)", (str(p_b_rep), h_b))
        bat.execute("INSERT INTO pdf_files VALUES (30, ?, ?, 0, 0)", (str(p_c_unnamed), h_c))
        bat.execute("INSERT INTO pdf_files VALUES (31, ?, ?, 0, 0)", (str(p_c_clean), h_c))
        bat.commit()
        bat.close()

        return {
            "p_a_rep": p_a_rep,
            "p_a_ss": p_a_ss,
            "p_b_rep": p_b_rep,
            "p_b_ss": p_b_ss,
            "p_c_clean": p_c_clean,
            "p_c_unnamed": p_c_unnamed,
            "base_db": base_db,
            "batch_db": batch_db,
            "csv_path": csv_path,
        }

    def test_dry_run_is_non_destructive_and_apply_consolidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fx = self._setup_fixture(root)

            dry = consolidate_pdf_storage(root, apply=False)
            self.assertFalse(dry["apply"])
            self.assertEqual(dry["ss26_matched_count"], 2)
            self.assertEqual(dry["rep25_internal_dup_groups"], 1)
            self.assertTrue(fx["p_a_ss"].exists())
            self.assertTrue(fx["p_c_unnamed"].exists())
            self.assertFalse((root / "Reports" / "2025" / "index_meta.json").exists())

            applied = consolidate_pdf_storage(root, apply=True)
            self.assertTrue(applied["apply"])
            self.assertEqual(applied["deleted_ss26_pdfs"], 2)
            self.assertEqual(applied["deleted_rep25_dups"], 1)
            self.assertEqual(applied["base_db"]["ss2026_remaining"], 0)
            self.assertEqual(applied["base_db"]["core_ss2026_remaining"], 0)
            self.assertEqual(applied["base_db"]["missing_paths"], 0)
            self.assertEqual(applied["batch_db"]["ss2026_remaining"], 0)
            self.assertEqual(applied["batch_db"]["missing_paths"], 0)
            self.assertTrue((root / "Reports" / "2025" / "index_meta.json").is_file())
            self.assertTrue((root / "Reports" / "2024" / "index_meta.json").is_file())
            # Empty pdfs dirs removed
            self.assertFalse((root / "seijishikin_reports" / "SS20261127" / "pdfs").exists())
            self.assertFalse((root / "seijishikin_reports" / "SS20251128" / "pdfs").exists())
            # Canonical Reports/2025 PDFs survived
            self.assertTrue(fx["p_a_rep"].is_file())
            self.assertTrue(fx["p_b_rep"].is_file())
            self.assertTrue(fx["p_c_clean"].is_file())
            self.assertFalse(fx["p_c_unnamed"].exists())

            # Unified load_full_inventory sees 3 unique records and tags the 2 SS20261127 items
            recs, _, _ = load_full_inventory(root)
            self.assertEqual(len(recs), 3)
            ss26_recs = [r for r in recs if r["is_ss2026"]]
            self.assertEqual(len(ss26_recs), 2)
            self.assertEqual({r["index_candidate_name"] for r in ss26_recs}, {"逢沢 一郎", "鈴木 俊一"})

    def test_fail_fast_on_unmatched_ss2026_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fx = self._setup_fixture(root)
            stray = root / "seijishikin_reports" / "SS20261127" / "pdfs" / "999999_0001.pdf"
            _write_pdf(stray, b"%PDF-1.4\nUNMATCHED-STRAY\n")
            with self.assertRaises(RuntimeError):
                consolidate_pdf_storage(root, apply=True)
            # Fail-Fast stops before any deletion or DB change
            self.assertTrue(fx["p_a_ss"].exists())
            self.assertTrue(stray.exists())


if __name__ == "__main__":
    unittest.main()
