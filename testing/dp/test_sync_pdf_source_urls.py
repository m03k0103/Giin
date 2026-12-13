# -*- coding: utf-8 -*-
"""sync_pdf_source_urls.py の単体テスト（モック通信・DB反映・ガード検証）"""

import csv
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.sync_pdf_source_urls import UrlProbeResult, sync_source_urls


def _create_mock_base_db(path: Path) -> None:
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE core_prefectures (pref_code TEXT PRIMARY KEY, pref_name TEXT NOT NULL);
        INSERT INTO core_prefectures (pref_code, pref_name) VALUES ('11', '埼玉県');

        CREATE TABLE base_reports (
            report_uid INTEGER PRIMARY KEY,
            fiscal_year TEXT,
            pref_code TEXT,
            org_name_listed TEXT
        );
        INSERT INTO base_reports VALUES (1735, 'R7', '11', '自由民主党埼玉県第七選挙区支部');
        INSERT INTO base_reports VALUES (1736, 'R7', '11', '無効新URLテスト支部');
        INSERT INTO base_reports VALUES (1737, 'R7', '11', '重複曖昧テスト支部');

        CREATE TABLE pdf_files (
            file_id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_uid INTEGER NOT NULL,
            file_path TEXT NOT NULL,
            source_pdf_url TEXT
        );
        INSERT INTO pdf_files (report_uid, file_path, source_pdf_url)
        VALUES (1735, 'D:\\Reports\\2025_埼玉県_自由民主党埼玉県第七選挙区支部.pdf', 'https://www.pref.saitama.lg.jp/documents/289483/07_003820.pdf');
        INSERT INTO pdf_files (report_uid, file_path, source_pdf_url)
        VALUES (1736, 'D:\\Reports\\2025_埼玉県_無効新URLテスト支部.pdf', 'https://www.pref.saitama.lg.jp/documents/289483/07_999001.pdf');
        INSERT INTO pdf_files (report_uid, file_path, source_pdf_url)
        VALUES (1737, 'D:\\Reports\\2025_埼玉県_重複曖昧テスト支部.pdf', 'https://www.pref.saitama.lg.jp/documents/289483/07_999002.pdf');

        CREATE TABLE core_organizations (
            entity_id TEXT PRIMARY KEY,
            org_name TEXT,
            org_source_pdf_name TEXT
        );
        INSERT INTO core_organizations VALUES ('D000000002923', '自由民主党埼玉県第七選挙区支部', '07_003820.pdf');
        INSERT INTO core_organizations VALUES ('D000000009901', '無効新URLテスト支部', '07_999001.pdf');
        INSERT INTO core_organizations VALUES ('D000000009902', '重複曖昧テスト支部', '07_999002.pdf');

        CREATE TABLE core_org_politician_links (
            org_entity_id TEXT,
            politician_entity_id TEXT,
            fiscal_year TEXT,
            org_source_pdf_name TEXT
        );
        INSERT INTO core_org_politician_links VALUES ('D000000002923', 'M000000000100', 'R7', '07_003820.pdf');

        CREATE TABLE core_reports (
            report_uid INTEGER PRIMARY KEY,
            org_entity_id TEXT,
            fiscal_year TEXT,
            pdf_url TEXT,
            local_pdf_path TEXT,
            source_pdf_name TEXT,
            org_source_pdf_name TEXT
        );
        INSERT INTO core_reports VALUES (1735, 'D000000002923', 'R7', 'https://www.pref.saitama.lg.jp/documents/289483/07_003820.pdf', 'D:\\Reports\\2025_埼玉県_自由民主党埼玉県第七選挙区支部.pdf', '2025_埼玉県_自由民主党埼玉県第七選挙区支部.pdf', '07_003820.pdf');
        INSERT INTO core_reports VALUES (1736, 'D000000009901', 'R7', 'https://www.pref.saitama.lg.jp/documents/289483/07_999001.pdf', 'D:\\Reports\\2025_埼玉県_無効新URLテスト支部.pdf', '2025_埼玉県_無効新URLテスト支部.pdf', '07_999001.pdf');
        INSERT INTO core_reports VALUES (1737, 'D000000009902', 'R7', 'https://www.pref.saitama.lg.jp/documents/289483/07_999002.pdf', 'D:\\Reports\\2025_埼玉県_重複曖昧テスト支部.pdf', '2025_埼玉県_重複曖昧テスト支部.pdf', '07_999002.pdf');

        CREATE TABLE core_income_lines (
            line_uid TEXT PRIMARY KEY,
            report_uid INTEGER,
            org_source_pdf_name TEXT
        );
        INSERT INTO core_income_lines VALUES ('inc_1', 1735, '07_003820.pdf');

        CREATE TABLE core_expense_lines (
            line_uid TEXT PRIMARY KEY,
            report_uid INTEGER,
            org_source_pdf_name TEXT
        );
        INSERT INTO core_expense_lines VALUES ('exp_1', 1735, '07_003820.pdf');
        """
    )
    con.commit()
    con.close()


def _create_mock_public_db(path: Path) -> None:
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE reports (
            report_uid INTEGER PRIMARY KEY,
            org_unique_entity_id TEXT,
            pdf_url TEXT,
            org_source_pdf_name TEXT
        );
        INSERT INTO reports VALUES (1735, 'D000000002923', 'https://www.pref.saitama.lg.jp/documents/289483/07_003820.pdf', '07_003820.pdf');
        INSERT INTO reports VALUES (1736, 'D000000009901', 'https://www.pref.saitama.lg.jp/documents/289483/07_999001.pdf', '07_999001.pdf');

        CREATE TABLE organizations (
            unique_entity_id TEXT PRIMARY KEY,
            org_name TEXT,
            org_source_pdf_name TEXT
        );
        INSERT INTO organizations VALUES ('D000000002923', '自由民主党埼玉県第七選挙区支部', '07_003820.pdf');

        CREATE TABLE income_lines (
            line_uid TEXT PRIMARY KEY,
            report_uid INTEGER,
            org_source_pdf_name TEXT
        );
        INSERT INTO income_lines VALUES ('inc_1', 1735, '07_003820.pdf');

        CREATE TABLE expense_lines (
            line_uid TEXT PRIMARY KEY,
            report_uid INTEGER,
            org_source_pdf_name TEXT
        );
        INSERT INTO expense_lines VALUES ('exp_1', 1735, '07_003820.pdf');
        """
    )
    con.commit()
    con.close()


class SyncPdfSourceUrlsTest(unittest.TestCase):
    def test_dry_run_then_apply_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_db = root / "base.db"
            public_db = root / "political_funds_public.db"
            pages_csv = root / "r7_pages.csv"
            dl_csv = root / "2025_download_list.csv"
            report_dir = root / "reports"

            _create_mock_base_db(base_db)
            _create_mock_public_db(public_db)

            with open(pages_csv, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["年度", "都道府県", "区分", "備考", "URL", "遷移ルール"])
                w.writerow(["令和7年分", "埼玉県", "政党の支部", "", "https://www.pref.saitama.lg.jp/dummy.html", "DIRECT"])

            with open(dl_csv, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["データソース", "区分", "政治団体名/リンク名", "ダウンロードURL", "保存ファイル名", "保存先パス", "ダウンロード済みフラグ"])
                w.writerow(["埼玉県", "政党の支部", "自由民主党埼玉県第七選挙区支部", "https://www.pref.saitama.lg.jp/documents/289483/07_003820.pdf", "f.pdf", "p.pdf", "既ダウンロード"])

            new_valid_url = "https://www.pref.saitama.lg.jp/documents/289483/jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf"
            new_404_url = "https://www.pref.saitama.lg.jp/documents/289483/missing_new.pdf"

            def fake_crawler(src, rows, limiter):
                return (
                    src,
                    [
                        {
                            "source": src,
                            "category": "政党の支部",
                            "title": "自由民主党埼玉県第七選挙区支部（PDF：5,502KB）",
                            "pdf_url": new_valid_url,
                        },
                        {
                            "source": src,
                            "category": "政党の支部",
                            "title": "無効新URLテスト支部（PDF：100KB）",
                            "pdf_url": new_404_url,
                        },
                        {
                            "source": src,
                            "category": "政党の支部",
                            "title": "重複曖昧テスト支部（PDF：100KB）",
                            "pdf_url": "https://www.pref.saitama.lg.jp/documents/289483/dup_a.pdf",
                        },
                        {
                            "source": src,
                            "category": "政党の支部",
                            "title": "重複曖昧テスト支部（PDF：100KB）",
                            "pdf_url": "https://www.pref.saitama.lg.jp/documents/289483/dup_b.pdf",
                        },
                    ],
                    [],
                )

            def fake_probe(session, limiter, url):
                if url.endswith("07_003820.pdf"):
                    return UrlProbeResult(url, 404, "text/html", None, "")
                if url == new_valid_url:
                    return UrlProbeResult(url, 200, "application/pdf", 5633440, "Mon, 07 Dec 2026 01:00:09 GMT")
                if url.endswith("07_999001.pdf"):
                    return UrlProbeResult(url, 404, "text/html", None, "")
                if url == new_404_url:
                    return UrlProbeResult(url, 404, "text/html", None, "")
                return UrlProbeResult(url, 404, "", None, "")

            # 1) dry-run: 検知されるが DB は非改変
            res_dry = sync_source_urls(
                sources=["埼玉県"],
                base_db_path=str(base_db),
                public_db_path=str(public_db),
                pages_csv=str(pages_csv),
                download_list_path=str(dl_csv),
                report_dir=str(report_dir),
                apply=False,
                crawler_fn=fake_crawler,
                probe_fn=fake_probe,
            )
            self.assertEqual(res_dry["replaced_broken_old"], 1)
            self.assertEqual(res_dry["rejected_new_invalid"], 1)
            self.assertEqual(res_dry["ambiguous"], 1)
            self.assertEqual(res_dry["applied_reports"], 0)

            con = sqlite3.connect(str(base_db))
            self.assertEqual(
                con.execute("SELECT pdf_url FROM core_reports WHERE report_uid=1735").fetchone()[0],
                "https://www.pref.saitama.lg.jp/documents/289483/07_003820.pdf",
            )
            con.close()

            # 2) apply: 1735 のみ更新され、1736/1737 は保護される
            res_apply = sync_source_urls(
                sources=["埼玉県"],
                base_db_path=str(base_db),
                public_db_path=str(public_db),
                pages_csv=str(pages_csv),
                download_list_path=str(dl_csv),
                report_dir=str(report_dir),
                apply=True,
                update_download_list=True,
                crawler_fn=fake_crawler,
                probe_fn=fake_probe,
            )
            self.assertEqual(res_apply["applied_reports"], 1)

            con = sqlite3.connect(str(base_db))
            self.assertEqual(
                con.execute("SELECT pdf_url, org_source_pdf_name FROM core_reports WHERE report_uid=1735").fetchone(),
                (new_valid_url, "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf"),
            )
            self.assertEqual(
                con.execute("SELECT source_pdf_url FROM pdf_files WHERE report_uid=1735").fetchone()[0],
                new_valid_url,
            )
            self.assertEqual(
                con.execute("SELECT org_source_pdf_name FROM core_organizations WHERE entity_id='D000000002923'").fetchone()[0],
                "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf",
            )
            self.assertEqual(
                con.execute("SELECT org_source_pdf_name FROM core_income_lines WHERE report_uid=1735").fetchone()[0],
                "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf",
            )
            self.assertEqual(
                con.execute("SELECT org_source_pdf_name FROM core_expense_lines WHERE report_uid=1735").fetchone()[0],
                "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf",
            )
            self.assertEqual(
                con.execute("SELECT pdf_url FROM core_reports WHERE report_uid=1736").fetchone()[0],
                "https://www.pref.saitama.lg.jp/documents/289483/07_999001.pdf",
            )
            self.assertEqual(
                con.execute("SELECT pdf_url FROM core_reports WHERE report_uid=1737").fetchone()[0],
                "https://www.pref.saitama.lg.jp/documents/289483/07_999002.pdf",
            )
            con.close()

            pub_con = sqlite3.connect(str(public_db))
            self.assertEqual(
                pub_con.execute("SELECT pdf_url, org_source_pdf_name FROM reports WHERE report_uid=1735").fetchone(),
                (new_valid_url, "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf"),
            )
            self.assertEqual(
                pub_con.execute("SELECT org_source_pdf_name FROM organizations WHERE unique_entity_id='D000000002923'").fetchone()[0],
                "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf",
            )
            self.assertEqual(
                pub_con.execute("SELECT org_source_pdf_name FROM income_lines WHERE report_uid=1735").fetchone()[0],
                "jiyuuminsyutousaitamakendainanasenkyokushibu_r7.pdf",
            )
            pub_con.close()

            with open(dl_csv, "r", encoding="utf-8-sig", newline="") as f:
                dl_rows = list(csv.DictReader(f))
            self.assertEqual(dl_rows[0]["ダウンロードURL"], new_valid_url)

            # 2行ヘッダ CSV 形式検証
            with open(res_apply["audit_csv_path"], "r", encoding="utf-8-sig", newline="") as f:
                csv_rows = list(csv.reader(f))
            self.assertGreaterEqual(len(csv_rows), 5)
            self.assertEqual(csv_rows[0][0], "report_uid")
            self.assertEqual(csv_rows[1][0], "論理報告書ID")
            self.assertIn("NULL", csv_rows[4])


if __name__ == "__main__":
    unittest.main()
