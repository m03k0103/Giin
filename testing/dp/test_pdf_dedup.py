# -*- coding: utf-8 -*-
"""base.db pdf_files の重複排除および再発防止ガードの単体テスト"""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.base_db import (
    connect_base_db,
    deduplicate_pdf_files,
    init_base_db_schema,
    sync_batch_db_to_base_db,
)
from pipeline.db import connect_db, init_schema


class PdfDedupTest(unittest.TestCase):
    def test_deduplicate_pdf_files_cascades_old_forms_preserves_url_and_blocks_dups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "base.db"
            conn = connect_base_db(str(db_path))
            try:
                init_base_db_schema(conn)
                # 先に作成されるユニーク索引をテストのため一旦落として旧重複状態を再現
                conn.execute("DROP INDEX IF EXISTS idx_pdf_files_report_hash_unique")
                conn.commit()

                conn.execute(
                    """
                    INSERT INTO base_reports(
                        report_uid, fiscal_year, pref_code, jurisdiction_type,
                        report_group_key, org_name_listed, created_at, updated_at
                    ) VALUES (11741, 'R7', '00', 'national', 'R7_00_日本誠真会', '日本誠真会', '2026-12-07T00:00:00Z', '2026-12-10T00:00:00Z')
                    """
                )
                same_hash = "cb2dcb253566e44eebe931d77b845a665ed5ace8a8292cfa01f4569e851c6635"
                conn.execute(
                    """
                    INSERT INTO pdf_files(file_id, report_uid, file_path, file_hash, total_pages, source_pdf_url, registered_at)
                    VALUES (12041, 11741, 'D:\\old\\104360_0754.pdf', ?, 754, 'https://example.com/104360_0754.pdf', '2026-12-07T00:00:00Z')
                    """,
                    (same_hash,),
                )
                conn.execute(
                    """
                    INSERT INTO pdf_files(file_id, report_uid, file_path, file_hash, total_pages, source_pdf_url, registered_at)
                    VALUES (13947, 11741, 'D:\\new\\2025_総務省_日本誠真会.pdf', ?, 754, '', '2026-12-10T00:00:00Z')
                    """,
                    (same_hash,),
                )
                conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (1, 12041, 710, 7, 'done', '2026-12-10T00:00:00Z')")
                conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (2, 13947, 710, 15, 'done', '2026-12-10T00:00:00Z')")
                conn.execute("INSERT INTO page_jobs(job_id, file_id, page_no, form_no, status, updated_at) VALUES (3, 13947, 711, 15, 'done', '2026-12-10T00:00:00Z')")
                conn.execute(
                    """
                    INSERT INTO form_07_donations(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, donor_name_raw, amount)
                    VALUES (11741, 12041, 1, 710, 0, '2026-12-10T00:00:00Z', 'detail', 'ヴォストーク合同会社', 926864)
                    """
                )
                conn.execute(
                    """
                    INSERT INTO form_15_political_expenses(report_uid, file_id, job_id, page_no, row_index, extracted_at, row_kind, item_category, payee_name_raw, amount)
                    VALUES (11741, 13947, 2, 710, 0, '2026-12-10T00:00:00Z', 'detail', '機関紙誌の発行その他の事業費', 'ヴォストーク合同会社', 926864)
                    """
                )
                conn.commit()

                # 1) dry-run は非改変
                s_dry = deduplicate_pdf_files(conn, dry_run=True)
                self.assertEqual(s_dry["dup_groups"], 1)
                self.assertEqual(s_dry["candidate_delete_files"], 1)
                self.assertEqual(s_dry["deleted_files"], 0)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM pdf_files").fetchone()[0], 2)

                # 2) apply で旧 file_id=12041 と form_07 がカスケード削除、URL は新行へ継承、ユニーク索引も付与
                s_apply = deduplicate_pdf_files(conn, dry_run=False)
                self.assertEqual(s_apply["dup_groups"], 1)
                self.assertEqual(s_apply["deleted_files"], 1)
                self.assertEqual(s_apply["urls_preserved"], 1)
                self.assertEqual(s_apply["index_created"], 1)

                remaining = [tuple(r) for r in conn.execute("SELECT file_id, source_pdf_url FROM pdf_files WHERE report_uid=11741").fetchall()]
                self.assertEqual(remaining, [(13947, "https://example.com/104360_0754.pdf")])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM form_07_donations").fetchone()[0], 0)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM form_15_political_expenses").fetchone()[0], 1)

                # 3) ユニーク部分索引が同一 (report_uid, file_hash) の二重 INSERT をブロックする
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        """
                        INSERT INTO pdf_files(report_uid, file_path, file_hash, total_pages, registered_at)
                        VALUES (11741, 'D:\\third\\dup.pdf', ?, 754, '2026-12-13T00:00:00Z')
                        """,
                        (same_hash,),
                    )
            finally:
                conn.close()

    def test_sync_batch_reuses_existing_file_on_same_report_and_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch_db = root / "batch.db"
            base_db = root / "base.db"

            same_hash = "aaaa1111bbbb2222cccc3333dddd4444eeee5555ffff66667777888899990000"
            bconn = connect_db(str(batch_db))
            try:
                init_schema(bconn)
                bconn.execute(
                    "INSERT INTO pdf_files(file_id, file_path, file_hash, total_pages, registered_at) VALUES (1, ?, ?, 1, '2026-12-13T00:00:00Z')",
                    (r"D:\Reports\2025\2025_東京都_テスト支部.pdf", same_hash),
                )
                bconn.commit()
            finally:
                bconn.close()

            # 1回目同期
            sync_batch_db_to_base_db(str(batch_db), str(base_db))

            # batch.db のパス別名（同じ団体名・同じファイルハッシュ）で2回目同期
            bconn = connect_db(str(batch_db))
            try:
                bconn.execute(
                    "UPDATE pdf_files SET file_path = ? WHERE file_id = 1",
                    (r"D:\OtherDir\2025_東京都_テスト支部.pdf",),
                )
                bconn.commit()
            finally:
                bconn.close()

            sync_batch_db_to_base_db(str(batch_db), str(base_db))

            tconn = connect_base_db(str(base_db))
            try:
                cnt = tconn.execute("SELECT COUNT(*) FROM pdf_files").fetchone()[0]
            finally:
                tconn.close()
            self.assertEqual(cnt, 1)


if __name__ == "__main__":
    unittest.main()
