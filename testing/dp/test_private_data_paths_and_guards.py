# -*- coding: utf-8 -*-
"""Tests for pipeline/paths.py, pipeline/db_guard.py, and scripts/backup_private_dbs.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline.db_guard import DbHealthError, verify_sqlite_db_health, warn_if_inside_cloud_sync_dir
from pipeline.paths import get_backup_dir, get_private_data_dir
from scripts.backup_private_dbs import backup_sqlite_file, prune_old_backups


class TestPrivateDataPaths(unittest.TestCase):
    def test_precedence_env_over_config_over_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg = root / ".local_paths.json"
            ext_cfg = root / "from_cfg" / "private"
            ext_env = root / "from_env" / "private"
            bkp_cfg = root / "from_cfg" / "backups"

            # 1. No env, no config -> <root>/data/private
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GIIN_PRIVATE_DATA_DIR", None)
                os.environ.pop("GIIN_BACKUP_DIR", None)
                self.assertEqual(
                    get_private_data_dir(repo_root=root, config_path=cfg),
                    (root / "data" / "private").resolve(),
                )

                # 2. .local_paths.json present -> config overrides fallback
                cfg.write_text(
                    json.dumps(
                        {
                            "private_data_dir": str(ext_cfg),
                            "backup_dir": str(bkp_cfg),
                        }
                    ),
                    encoding="utf-8",
                )
                self.assertEqual(
                    get_private_data_dir(repo_root=root, config_path=cfg),
                    ext_cfg.resolve(),
                )
                self.assertEqual(
                    get_backup_dir(repo_root=root, config_path=cfg),
                    bkp_cfg.resolve(),
                )

            # 3. GIIN_PRIVATE_DATA_DIR overrides .local_paths.json
            with patch.dict(os.environ, {"GIIN_PRIVATE_DATA_DIR": str(ext_env)}, clear=False):
                self.assertEqual(
                    get_private_data_dir(repo_root=root, config_path=cfg),
                    ext_env.resolve(),
                )


class TestDbGuard(unittest.TestCase):
    def _create_sample_db(self, db_path: Path, row_count: int = 5, wal_mode: bool = False) -> None:
        conn = sqlite3.connect(str(db_path))
        if wal_mode:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE base_reports (report_uid INTEGER PRIMARY KEY, org_name TEXT)")
        for i in range(row_count):
            conn.execute("INSERT INTO base_reports VALUES (?, ?)", (i + 1, f"団体{i}"))
        conn.commit()
        conn.close()

    def test_healthy_db_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "base.db"
            self._create_sample_db(db_path, row_count=10)
            res = verify_sqlite_db_health(
                db_path,
                min_bytes=1024,
                min_rows_by_table={"base_reports": 10},
                run_quick_check=True,
            )
            self.assertEqual(res["quick_check"], "ok")
            self.assertEqual(res["table_counts"]["base_reports"], 10)

    def test_missing_tiny_low_rows_corrupt_and_stale_wal_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # Missing DB
            with self.assertRaises(FileNotFoundError):
                verify_sqlite_db_health(root / "missing.db")

            # Tiny DB
            db_path = root / "tiny.db"
            self._create_sample_db(db_path, row_count=2)
            with self.assertRaises(DbHealthError):
                verify_sqlite_db_health(db_path, min_bytes=10 * 1024 * 1024)

            # Low row count
            with self.assertRaises(DbHealthError):
                verify_sqlite_db_health(db_path, min_rows_by_table={"base_reports": 100})

            # Corrupted DB bytes
            corrupt = root / "corrupt.db"
            corrupt.write_bytes(b"not a valid sqlite database at all" * 200)
            with self.assertRaises(DbHealthError):
                verify_sqlite_db_health(corrupt, run_quick_check=True)

            # Stale -wal older than main DB
            wal_db = root / "stale.db"
            self._create_sample_db(wal_db, row_count=3)
            wal_file = Path(f"{wal_db}-wal")
            wal_file.write_bytes(b"WAL-STALE-BYTES" * 16)
            now = wal_db.stat().st_mtime
            os.utime(wal_file, (now - 7200, now - 7200))
            with self.assertRaises(DbHealthError):
                verify_sqlite_db_health(wal_db, check_wal_staleness=True, max_wal_lag_sec=60.0)

    def test_cloud_sync_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inside = root / "data" / "private" / "phase1_r7_refresh" / "base.db"
            outside = root / "local_data" / "private" / "base.db"
            self.assertIsNotNone(warn_if_inside_cloud_sync_dir(inside, repo_root=root))
            self.assertIsNone(warn_if_inside_cloud_sync_dir(outside, repo_root=root))


class TestSafeSnapshotBackup(unittest.TestCase):
    def test_backup_from_live_wal_db_is_wal_free_and_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src.db"
            conn = sqlite3.connect(str(src))
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, val TEXT)")
            conn.execute("INSERT INTO items VALUES (1, 'hello')")
            conn.commit()  # Data may remain in -wal while open

            try:
                snap = root / "backups" / "20261215_090000" / "src.db"
                info = backup_sqlite_file(src, snap, full_integrity_check=True)
                self.assertEqual(info["status"], "ok")
                self.assertTrue(snap.is_file())
                self.assertFalse(Path(f"{snap}-wal").exists())
                self.assertFalse(Path(f"{snap}-shm").exists())

                chk = sqlite3.connect(str(snap))
                rows = chk.execute("SELECT id, val FROM items").fetchall()
                chk.close()
                self.assertEqual(rows, [(1, "hello")])
            finally:
                conn.close()

            # Create 4 timestamped backup folders and prune keeping 2
            broot = root / "backups"
            for ts in ("20261215_080000", "20261215_083000", "20261215_093000"):
                (broot / ts).mkdir(parents=True, exist_ok=True)
            removed = prune_old_backups(broot, keep=2)
            self.assertEqual(len(removed), 2)
            remaining = sorted(p.name for p in broot.iterdir() if p.is_dir())
            self.assertEqual(remaining, ["20261215_090000", "20261215_093000"])


if __name__ == "__main__":
    unittest.main()
