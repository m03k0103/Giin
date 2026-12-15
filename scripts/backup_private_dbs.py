# -*- coding: utf-8 -*-
"""
scripts/backup_private_dbs.py - Safe WAL-free SQLite snapshot backup tool.

Uses sqlite3.Connection.backup() to create consistent single-file snapshots of
active SQLite databases (base.db, abr_geocode_cache.db, batch.db) outside
cloud-synced directories, verifies PRAGMA quick_check / integrity_check on the
snapshot before atomic promotion, prunes old snapshots, and optionally uploads
the verified snapshot to a dedicated Google Drive backup folder.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.db_guard import DbHealthError, verify_sqlite_db_health
from pipeline.io_utils import atomic_write_json, utc_now_iso
from pipeline.paths import (
    get_backup_dir,
    get_default_abr_cache_db,
    get_default_base_db,
    get_default_batch_db,
)

DEFAULT_GDRIVE_FUNDMESH_FOLDER_ID = "1Hq6GxHLk5BN_XMzf_Vov47XYK3S8FiNf"
_TIMESTAMP_DIR_RE = re.compile(r"^\d{8}_\d{6}$")


def backup_sqlite_file(
    src_path: str | Path,
    dst_path: str | Path,
    *,
    full_integrity_check: bool = False,
) -> Dict[str, Any]:
    """Create a WAL-free, verified single-file snapshot of `src_path` at `dst_path`."""
    src = Path(src_path).resolve()
    dst = Path(dst_path).resolve()
    verify_sqlite_db_health(src, run_quick_check=True)

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.tmp")
    for sidecar in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
        if sidecar.exists():
            sidecar.unlink()

    src_conn: Optional[sqlite3.Connection] = None
    dst_conn: Optional[sqlite3.Connection] = None
    try:
        src_conn = sqlite3.connect(str(src), timeout=60.0)
        dst_conn = sqlite3.connect(str(tmp), timeout=60.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    # Remove any accidental sidecars on tmp before verification
    for sidecar in (Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
        if sidecar.exists() and sidecar.stat().st_size == 0:
            sidecar.unlink()

    check_pragma = "PRAGMA integrity_check" if full_integrity_check else "PRAGMA quick_check"
    chk_conn: Optional[sqlite3.Connection] = None
    try:
        chk_conn = sqlite3.connect(str(tmp), timeout=30.0)
        rows = chk_conn.execute(check_pragma).fetchall()
        if rows != [("ok",)]:
            raise DbHealthError(
                f"[FAIL-FAST] Backup {check_pragma} failed on {tmp}: {rows[:5]}"
            )
    except Exception:
        if chk_conn is not None:
            chk_conn.close()
            chk_conn = None
        if tmp.exists():
            tmp.unlink()
        raise
    finally:
        if chk_conn is not None:
            chk_conn.close()

    for sidecar in (Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
        if sidecar.exists():
            if sidecar.stat().st_size == 0:
                sidecar.unlink()
            else:
                if tmp.exists():
                    tmp.unlink()
                raise DbHealthError(f"[FAIL-FAST] Non-empty WAL/SHM left on snapshot {sidecar}")

    os.replace(tmp, dst)
    for sidecar in (Path(f"{dst}-wal"), Path(f"{dst}-shm")):
        if sidecar.exists() and sidecar.stat().st_size == 0:
            sidecar.unlink()

    return {
        "source": str(src),
        "destination": str(dst),
        "size_bytes": dst.stat().st_size,
        "check": "integrity_check" if full_integrity_check else "quick_check",
        "status": "ok",
    }


def prune_old_backups(backup_root: str | Path, keep: int) -> List[str]:
    """Delete timestamped snapshot directories beyond `keep` newest entries."""
    root = Path(backup_root)
    if keep <= 0 or not root.is_dir():
        return []
    dirs = sorted(
        (d for d in root.iterdir() if d.is_dir() and _TIMESTAMP_DIR_RE.match(d.name)),
        key=lambda p: p.name,
        reverse=True,
    )
    removed: List[str] = []
    for old_dir in dirs[keep:]:
        shutil.rmtree(old_dir)
        removed.append(str(old_dir))
    return removed


def _run_gdrive(args: Sequence[str]) -> str:
    cmd = subprocess.list2cmdline(["gdrive", *args])
    proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"gdrive {' '.join(args)} failed ({proc.returncode}): {proc.stderr or proc.stdout}")
    return proc.stdout


def _ensure_gdrive_backups_folder(parent_folder_id: str) -> str:
    out = _run_gdrive(["readonly", "ls", parent_folder_id, "--json"])
    items = json.loads(out or "[]")
    for item in items if isinstance(items, list) else []:
        if (
            str(item.get("name") or "") == "backups"
            and str(item.get("mimeType") or "") == "application/vnd.google-apps.folder"
        ):
            return str(item["id"])
    created = _run_gdrive(["mutate", "mkdir", "backups", "--parent", parent_folder_id, "--json"])
    obj = json.loads(created or "{}")
    if isinstance(obj, dict) and obj.get("id"):
        return str(obj["id"])
    raise RuntimeError(f"Failed to create/locate Google Drive backups folder under {parent_folder_id}: {created}")


def _upload_snapshot_to_gdrive(snapshot_file: Path, snapshot_tag: str, parent_folder_id: str) -> Dict[str, Any]:
    backups_folder_id = _ensure_gdrive_backups_folder(parent_folder_id)
    stamped_copy = snapshot_file.with_name(f"base_{snapshot_tag}.db")
    shutil.copy2(snapshot_file, stamped_copy)
    try:
        out = _run_gdrive(["mutate", "upload", str(stamped_copy), "--parent", backups_folder_id, "--json"])
        return {"folder_id": backups_folder_id, "uploaded_name": stamped_copy.name, "response": json.loads(out or "{}")}
    finally:
        if stamped_copy.exists():
            stamped_copy.unlink()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe WAL-free SQLite snapshot backup tool.")
    parser.add_argument("--backup-dir", default=str(get_backup_dir()), help="Root directory for timestamped snapshots")
    parser.add_argument("--base-db", default=str(get_default_base_db()), help="Path to base.db")
    parser.add_argument("--abr-db", default=str(get_default_abr_cache_db()), help="Path to abr_geocode_cache.db")
    parser.add_argument("--batch-db", default=str(get_default_batch_db()), help="Path to batch.db")
    parser.add_argument("--include-abr", action="store_true", help="Also snapshot abr_geocode_cache.db")
    parser.add_argument("--include-batch", action="store_true", help="Also snapshot batch.db")
    parser.add_argument("--include-all", action="store_true", help="Snapshot base.db, abr_geocode_cache.db, and batch.db")
    parser.add_argument("--keep", type=int, default=5, help="Number of newest timestamped snapshots to keep (0=unlimited)")
    parser.add_argument("--full-integrity-check", action="store_true", help="Run PRAGMA integrity_check instead of quick_check")
    parser.add_argument("--upload-gdrive", action="store_true", help="Upload verified base.db snapshot to Google Drive backups/")
    parser.add_argument("--gdrive-parent-id", default=DEFAULT_GDRIVE_FUNDMESH_FOLDER_ID, help="Parent Drive folder ID")
    parser.add_argument("--dry-run", action="store_true", help="Verify source DB health and print backup plan without writing files")
    args = parser.parse_args(argv)

    targets: List[Path] = [Path(args.base_db)]
    if args.include_all or args.include_abr:
        p_abr = Path(args.abr_db)
        if p_abr.is_file():
            targets.append(p_abr)
    if args.include_all or args.include_batch:
        p_batch = Path(args.batch_db)
        if p_batch.is_file():
            targets.append(p_batch)

    backup_root = Path(args.backup_dir).resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_dir = backup_root / stamp

    if args.dry_run:
        health_results = [verify_sqlite_db_health(t, run_quick_check=True) for t in targets]
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "snapshot_dir": str(snap_dir),
                    "targets": health_results,
                    "keep": args.keep,
                    "upload_gdrive": args.upload_gdrive,
                },
                ensure_ascii=False,
                indent=2,
            ),
            flush=True,
        )
        return 0

    results: List[Dict[str, Any]] = []
    for t in targets:
        dst = snap_dir / t.name
        print(f"[BACKUP] Snapshotting {t} -> {dst} ...", flush=True)
        res = backup_sqlite_file(t, dst, full_integrity_check=args.full_integrity_check)
        results.append(res)
        print(f"[BACKUP] Verified OK: {dst.name} ({res['size_bytes']:,} bytes)", flush=True)

    gdrive_info: Optional[Dict[str, Any]] = None
    if args.upload_gdrive:
        base_snap = snap_dir / Path(args.base_db).name
        print(f"[BACKUP] Uploading {base_snap.name} to Google Drive backups/ ...", flush=True)
        gdrive_info = _upload_snapshot_to_gdrive(base_snap, stamp, args.gdrive_parent_id)

    pruned = prune_old_backups(backup_root, args.keep)
    manifest = {
        "created_at": utc_now_iso(),
        "snapshot_tag": stamp,
        "snapshot_dir": str(snap_dir),
        "files": results,
        "pruned_dirs": pruned,
        "gdrive_upload": gdrive_info,
    }
    atomic_write_json(snap_dir / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
