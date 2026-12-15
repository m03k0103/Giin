# -*- coding: utf-8 -*-
"""
deduplicate_base_pdf_files.py - base.db 内の同一 (report_uid, file_hash) 重複 PDF を整理する CLI
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.base_db import deduplicate_pdf_files  # noqa: E402

if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

from pipeline.paths import get_default_base_db  # noqa: E402

DEFAULT_BASE_DB = str(get_default_base_db())


def main() -> int:
    parser = argparse.ArgumentParser(
        description="base.db 内の同一 (report_uid, file_hash) 重複 pdf_files を整理しユニーク索引を付与する"
    )
    parser.add_argument("--base-db", default=DEFAULT_BASE_DB, help="対象 base.db パス")
    parser.add_argument("--apply", action="store_true", help="実際に削除とユニーク索引作成を実行する（未指定時は dry-run）")
    args = parser.parse_args()

    conn = sqlite3.connect(args.base_db, timeout=60.0)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        stats = deduplicate_pdf_files(conn, dry_run=not args.apply)
    finally:
        conn.close()

    print(
        f"[deduplicate_base_pdf_files] apply={args.apply} "
        f"dup_groups={stats['dup_groups']} candidate_delete={stats['candidate_delete_files']} "
        f"deleted_files={stats['deleted_files']} urls_preserved={stats['urls_preserved']} "
        f"index_created={stats['index_created']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
