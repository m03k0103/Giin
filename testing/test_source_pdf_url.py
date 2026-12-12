# -*- coding: utf-8 -*-
"""Unit tests for download_list PDF source URL resolution and lookup."""

import csv
from pathlib import Path
import sys
import tempfile
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.base_db import (
    _get_download_list_url_by_filename,
    _parse_pdf_metadata,
    lookup_download_list_url,
)


class TestSourcePdfUrlLookup(unittest.TestCase):
    def test_lookup_from_temp_csv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            csv_path = tmp_dir / "2025_download_list.csv"
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "データソース",
                    "区分",
                    "政治団体名/リンク名",
                    "ダウンロードURL",
                    "保存ファイル名",
                    "保存先パス",
                    "ダウンロード済みフラグ",
                ])
                writer.writerow([
                    "東京都",
                    "全4区分入口",
                    "恵政会（PDF形式：321KB）",
                    "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
                    "2025_東京都_恵政会.pdf",
                    r"D:\dev\Giin\Reports\2025\2025_東京都_恵政会.pdf",
                    "既ダウンロード",
                ])
                writer.writerow([
                    "大阪府",
                    "政党",
                    "テスト会",
                    "http://example.org/test.pdf",
                    "",
                    r"D:\dev\Giin\Reports\2025\2025_大阪府_テスト会.pdf",
                    "既ダウンロード",
                ])
                writer.writerow([
                    "埼玉県",
                    "その他",
                    "非HTTP団体",
                    r"C:\local\dummy.pdf",
                    "2025_埼玉県_非HTTP団体.pdf",
                    r"D:\dev\Giin\Reports\2025\2025_埼玉県_非HTTP団体.pdf",
                    "既ダウンロード",
                ])

            mapping = _get_download_list_url_by_filename(reports_dir=tmp_dir)
            self.assertEqual(
                mapping.get("2025_東京都_恵政会.pdf"),
                "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
            )
            self.assertEqual(
                mapping.get("2025_大阪府_テスト会.pdf"),
                "http://example.org/test.pdf",
            )
            self.assertNotIn("2025_埼玉県_非HTTP団体.pdf", mapping)

            # __2 suffix fallback lookup
            self.assertEqual(
                lookup_download_list_url(r"D:\dev\Giin\Reports\2025\2025_東京都_恵政会__2.pdf", reports_dir=tmp_dir),
                "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
            )
            self.assertEqual(
                lookup_download_list_url("2025_埼玉県_非HTTP団体.pdf", reports_dir=tmp_dir),
                "",
            )

    def test_real_download_list_keiseikai(self) -> None:
        dl_csv = _REPO_ROOT / "Reports" / "2025_download_list.csv"
        if not dl_csv.exists():
            self.skipTest("Reports/2025_download_list.csv not present")
        meta = _parse_pdf_metadata("2025_東京都_恵政会.pdf")
        self.assertEqual(
            meta.get("source_url"),
            "https://www.senkyo.metro.tokyo.lg.jp/documents/d/senkyo/07teiki-shikin-ke_01",
        )


if __name__ == "__main__":
    unittest.main()
