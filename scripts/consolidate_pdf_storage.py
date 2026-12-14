# -*- coding: utf-8 -*-
"""
scripts/consolidate_pdf_storage.py - 重複 PDF 整理 & Reports/{2024,2025} パス統合ツール

1. seijishikin_reports/SS20261127/index_meta.json -> Reports/2025/index_meta.json、
   seijishikin_reports/SS20251128/index_meta.json -> Reports/2024/index_meta.json へコピー（原本維持）
2. seijishikin_reports/SS20261127/pdfs/*.pdf を Reports/2025/*.pdf の SHA-256 一致ファイルへ照合（不一致 1 件でも即停止）
3. Reports/2025 内の SHA-256 完全重複 PDF の代表ファイル（survivor）を選定
4. base.db / batch.db の pdf_files.file_path（および core_reports.local_pdf_path）を survivor パスへ付替（競合統合含む）
5. Reports/2025_download_list.csv を survivor パスへアトミック更新
6. 両 DB で SS20261127 参照ゼロ・付替先実在を確認したうえで、重複 PDF・空フォルダを安全削除
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_SURPLUS_SUFFIX_RE = re.compile(r"(?:_unnamed|_\d+|_r\d+-\d+|_\d+_\d+)$")


def _norm_key(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _load_db_file_paths(db_path: Path) -> Set[str]:
    if not db_path.exists():
        return set()
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pdf_files'"
        ).fetchone()
        if not tbl:
            return set()
        return {_norm_key(r[0]) for r in conn.execute("SELECT file_path FROM pdf_files").fetchall() if r[0]}
    finally:
        conn.close()


def _load_csv_file_paths(csv_path: Path) -> Set[str]:
    if not csv_path.exists():
        return set()
    paths: Set[str] = set()
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            raw = str(row.get("保存先パス") or "").strip()
            if raw:
                paths.add(_norm_key(raw))
    return paths


def _pick_survivor(
    group: List[Path],
    base_paths: Set[str],
    batch_paths: Set[str],
    csv_paths: Set[str],
) -> Path:
    def _rank(p: Path) -> Tuple[int, int, int, int, int, str]:
        nk = _norm_key(str(p))
        return (
            0 if nk in base_paths else 1,
            0 if nk in batch_paths else 1,
            0 if nk in csv_paths else 1,
            1 if _SURPLUS_SUFFIX_RE.search(p.stem) else 0,
            len(p.name),
            p.name,
        )

    return sorted(group, key=_rank)[0]


def _batch_row_score(conn: sqlite3.Connection, file_id: int, is_enriched: int, is_zero: int) -> Tuple[int, int, int, int]:
    done_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM page_jobs WHERE file_id = ? AND status = 'done'",
            (file_id,),
        ).fetchone()[0]
    )
    ext_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM extracted_rows WHERE file_id = ?",
            (file_id,),
        ).fetchone()[0]
    )
    return (done_cnt, int(is_enriched or 0), ext_cnt + int(is_zero or 0), -file_id)


def _base_row_score(conn: sqlite3.Connection, file_id: int, report_uid: int, has_core: bool) -> Tuple[int, int, int]:
    done_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM page_jobs WHERE file_id = ? AND status = 'done'",
            (file_id,),
        ).fetchone()[0]
    )
    verified = 0
    if has_core:
        row = conn.execute(
            "SELECT parse_status, verified_status FROM core_reports WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        if row:
            verified = 1 if (row[0] == "parsed" or row[1]) else 0
    return (done_cnt, verified, -file_id)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
            (table_name,),
        ).fetchone()
        is not None
    )


def _table_has_column(conn: sqlite3.Connection, table_name: str, col_name: str) -> bool:
    if not _table_exists(conn, table_name):
        return False
    return any(r[1] == col_name for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall())


def _remap_batch_db(
    db_path: Path,
    remap: Dict[str, str],
    *,
    apply: bool,
) -> Dict[str, int]:
    stats = {"updated": 0, "merged_deleted": 0, "ss2026_remaining": 0, "missing_paths": 0}
    if not db_path.exists():
        return stats
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        if apply:
            conn.execute("PRAGMA journal_mode = WAL")
        rows = conn.execute(
            "SELECT file_id, file_path, is_zero_activity, is_enriched FROM pdf_files ORDER BY file_id"
        ).fetchall()
        existing_by_norm: Dict[str, Tuple[int, int, int]] = {
            _norm_key(fp): (int(fid), int(iz or 0), int(ie or 0))
            for fid, fp, iz, ie in rows
            if fp
        }
        to_process = [(int(fid), fp, int(iz or 0), int(ie or 0)) for fid, fp, iz, ie in rows if fp and _norm_key(fp) in remap]
        for old_fid, old_fp, old_iz, old_ie in to_process:
            old_key = _norm_key(old_fp)
            target_fp = remap[old_key]
            target_key = _norm_key(target_fp)
            if old_key == target_key:
                continue
            target_info = existing_by_norm.get(target_key)
            if target_info is None:
                stats["updated"] += 1
                if apply:
                    conn.execute("UPDATE pdf_files SET file_path = ? WHERE file_id = ?", (target_fp, old_fid))
                existing_by_norm.pop(old_key, None)
                existing_by_norm[target_key] = (old_fid, old_iz, old_ie)
            else:
                target_fid, t_iz, t_ie = target_info
                if target_fid == old_fid:
                    continue
                old_score = _batch_row_score(conn, old_fid, old_ie, old_iz)
                target_score = _batch_row_score(conn, target_fid, t_ie, t_iz)
                stats["merged_deleted"] += 1
                if target_score >= old_score:
                    if apply:
                        conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (old_fid,))
                    existing_by_norm.pop(old_key, None)
                else:
                    if apply:
                        conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (target_fid,))
                        conn.execute("UPDATE pdf_files SET file_path = ? WHERE file_id = ?", (target_fp, old_fid))
                    existing_by_norm.pop(old_key, None)
                    existing_by_norm[target_key] = (old_fid, old_iz, old_ie)
        if apply:
            conn.commit()
            stats["ss2026_remaining"] = int(
                conn.execute("SELECT COUNT(*) FROM pdf_files WHERE file_path LIKE '%SS20261127%'").fetchone()[0]
            )
            stats["missing_paths"] = sum(
                1 for (fp,) in conn.execute("SELECT file_path FROM pdf_files").fetchall() if not fp or not Path(fp).is_file()
            )
        return stats
    except Exception:
        if apply:
            conn.rollback()
        raise
    finally:
        conn.close()


def _delete_base_loser_report(conn: sqlite3.Connection, loser_fid: int, loser_ruid: int) -> None:
    part_cnt = int(
        conn.execute("SELECT COUNT(*) FROM pdf_files WHERE report_uid = ?", (loser_ruid,)).fetchone()[0]
    )
    if part_cnt <= 1:
        if _table_exists(conn, "core_income_lines"):
            conn.execute("DELETE FROM core_income_lines WHERE report_uid = ?", (loser_ruid,))
        if _table_exists(conn, "core_expense_lines"):
            conn.execute("DELETE FROM core_expense_lines WHERE report_uid = ?", (loser_ruid,))
        if _table_exists(conn, "core_inter_org_reconciliation"):
            conn.execute(
                "DELETE FROM core_inter_org_reconciliation WHERE sender_report_uid = ? OR receiver_report_uid = ?",
                (loser_ruid, loser_ruid),
            )
        if _table_exists(conn, "core_reports"):
            conn.execute("DELETE FROM core_reports WHERE report_uid = ?", (loser_ruid,))
        conn.execute("DELETE FROM base_reports WHERE report_uid = ?", (loser_ruid,))
    else:
        conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (loser_fid,))


def _remap_base_db(
    db_path: Path,
    remap: Dict[str, str],
    *,
    apply: bool,
) -> Dict[str, int]:
    stats = {
        "updated": 0,
        "merged_deleted": 0,
        "core_reports_updated": 0,
        "ss2026_remaining": 0,
        "core_ss2026_remaining": 0,
        "missing_paths": 0,
    }
    if not db_path.exists():
        return stats
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        if apply:
            conn.execute("PRAGMA journal_mode = WAL")
        has_core = _table_has_column(conn, "core_reports", "local_pdf_path")
        rows = conn.execute(
            "SELECT file_id, report_uid, file_path FROM pdf_files ORDER BY file_id"
        ).fetchall()
        existing_by_norm: Dict[str, Tuple[int, int]] = {
            _norm_key(fp): (int(fid), int(ruid))
            for fid, ruid, fp in rows
            if fp
        }
        to_process = [(int(fid), int(ruid), fp) for fid, ruid, fp in rows if fp and _norm_key(fp) in remap]
        for old_fid, old_ruid, old_fp in to_process:
            old_key = _norm_key(old_fp)
            target_fp = remap[old_key]
            target_key = _norm_key(target_fp)
            if old_key == target_key:
                continue
            target_info = existing_by_norm.get(target_key)
            if target_info is None:
                stats["updated"] += 1
                if apply:
                    conn.execute("UPDATE pdf_files SET file_path = ? WHERE file_id = ?", (target_fp, old_fid))
                existing_by_norm.pop(old_key, None)
                existing_by_norm[target_key] = (old_fid, old_ruid)
            else:
                target_fid, target_ruid = target_info
                if target_fid == old_fid:
                    continue
                old_score = _base_row_score(conn, old_fid, old_ruid, has_core)
                target_score = _base_row_score(conn, target_fid, target_ruid, has_core)
                stats["merged_deleted"] += 1
                if target_score >= old_score:
                    if apply:
                        if old_ruid == target_ruid:
                            conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (old_fid,))
                        else:
                            _delete_base_loser_report(conn, old_fid, old_ruid)
                    existing_by_norm.pop(old_key, None)
                else:
                    if apply:
                        if old_ruid == target_ruid:
                            conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (target_fid,))
                        else:
                            _delete_base_loser_report(conn, target_fid, target_ruid)
                        conn.execute("UPDATE pdf_files SET file_path = ? WHERE file_id = ?", (target_fp, old_fid))
                    existing_by_norm.pop(old_key, None)
                    existing_by_norm[target_key] = (old_fid, old_ruid)

        if has_core:
            core_rows = conn.execute(
                "SELECT report_uid, local_pdf_path FROM core_reports WHERE COALESCE(local_pdf_path, '') != ''"
            ).fetchall()
            for ruid, lpath in core_rows:
                nk = _norm_key(lpath)
                if nk in remap and _norm_key(remap[nk]) != nk:
                    stats["core_reports_updated"] += 1
                    if apply:
                        conn.execute(
                            "UPDATE core_reports SET local_pdf_path = ? WHERE report_uid = ?",
                            (remap[nk], int(ruid)),
                        )

        if apply:
            conn.commit()
            stats["ss2026_remaining"] = int(
                conn.execute("SELECT COUNT(*) FROM pdf_files WHERE file_path LIKE '%SS20261127%'").fetchone()[0]
            )
            if has_core:
                stats["core_ss2026_remaining"] = int(
                    conn.execute("SELECT COUNT(*) FROM core_reports WHERE local_pdf_path LIKE '%SS20261127%'").fetchone()[0]
                )
            stats["missing_paths"] = sum(
                1 for (fp,) in conn.execute("SELECT file_path FROM pdf_files").fetchall() if not fp or not Path(fp).is_file()
            )
        return stats
    except Exception:
        if apply:
            conn.rollback()
        raise
    finally:
        conn.close()


def _update_download_list_csv(
    csv_path: Path,
    remap: Dict[str, str],
    *,
    apply: bool,
) -> Dict[str, int]:
    stats = {"rows_in": 0, "rows_out": 0, "remapped": 0, "dedup_dropped": 0}
    if not csv_path.exists():
        return stats
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    stats["rows_in"] = len(rows)

    updated_rows: List[Dict[str, str]] = []
    seen_target_keys: Set[str] = set()
    # First pass checks which survivor paths already appear unmodified so we preserve canonical metadata
    native_survivor_rows: Dict[str, int] = {}
    for idx, row in enumerate(rows):
        raw_p = str(row.get("保存先パス") or "").strip()
        if raw_p:
            nk = _norm_key(raw_p)
            if nk not in remap:
                native_survivor_rows.setdefault(nk, idx)

    for idx, row in enumerate(rows):
        raw_p = str(row.get("保存先パス") or "").strip()
        if not raw_p:
            updated_rows.append(row)
            continue
        nk = _norm_key(raw_p)
        target_p = remap.get(nk)
        if target_p:
            target_nk = _norm_key(target_p)
            # If an unmodified survivor row exists elsewhere in CSV, drop this duplicate row
            if target_nk in native_survivor_rows or target_nk in seen_target_keys:
                stats["dedup_dropped"] += 1
                continue
            row = dict(row)
            row["保存先パス"] = target_p
            if "保存ファイル名" in row:
                row["保存ファイル名"] = Path(target_p).name
            stats["remapped"] += 1
            seen_target_keys.add(target_nk)
            updated_rows.append(row)
        else:
            if nk in seen_target_keys:
                stats["dedup_dropped"] += 1
                continue
            seen_target_keys.add(nk)
            updated_rows.append(row)

    stats["rows_out"] = len(updated_rows)
    if apply and (stats["remapped"] > 0 or stats["dedup_dropped"] > 0):
        tmp_path = csv_path.with_suffix(".csv.tmp")
        with open(tmp_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(updated_rows)
        os.replace(tmp_path, csv_path)
    return stats


def _check_targets_exist(targets: Iterable[str]) -> List[str]:
    missing: List[str] = []
    for t in sorted(set(targets)):
        if not Path(t).is_file():
            missing.append(t)
    return missing


def consolidate_pdf_storage(
    root: Path,
    *,
    apply: bool = False,
    base_db_path: Optional[Path] = None,
    batch_db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    root = root.resolve()
    rep25_dir = root / "Reports" / "2025"
    rep24_dir = root / "Reports" / "2024"
    ss26_pdfs_dir = root / "seijishikin_reports" / "SS20261127" / "pdfs"
    ss25_pdfs_dir = root / "seijishikin_reports" / "SS20251128" / "pdfs"
    dl_csv = root / "Reports" / "2025_download_list.csv"
    base_db = (base_db_path or (root / "data" / "private" / "phase1_r7_refresh" / "base.db")).resolve()
    batch_db = (batch_db_path or (root / "data" / "private" / "phase1_r7_refresh" / "batch.db")).resolve()

    if not rep25_dir.exists():
        raise FileNotFoundError(f"[FAIL-FAST] Reports/2025 directory not found: {rep25_dir}")

    base_paths = _load_db_file_paths(base_db)
    batch_paths = _load_db_file_paths(batch_db)
    csv_paths = _load_csv_file_paths(dl_csv)

    rep25_by_size: Dict[int, List[Path]] = defaultdict(list)
    for p in rep25_dir.iterdir():
        if p.is_file() and p.suffix.lower() == ".pdf":
            rep25_by_size[p.stat().st_size].append(p)

    ss26_files: List[Path] = []
    ss26_sizes: Set[int] = set()
    if ss26_pdfs_dir.exists():
        for p in sorted(ss26_pdfs_dir.iterdir()):
            if p.is_file() and p.suffix.lower() == ".pdf":
                ss26_files.append(p)
                ss26_sizes.add(p.stat().st_size)

    sizes_to_hash: Set[int] = {
        sz for sz, paths in rep25_by_size.items() if len(paths) >= 2 or sz in ss26_sizes
    }

    rep25_by_hash: Dict[str, List[Path]] = defaultdict(list)
    for sz in sizes_to_hash:
        for p in rep25_by_size.get(sz, ()):
            rep25_by_hash[_sha256_file(p)].append(p)

    # Pick survivor for each internal duplicate group in Reports/2025
    survivor_by_hash: Dict[str, Path] = {}
    internal_dup_remap: Dict[str, str] = {}
    surplus_rep25_files: List[Path] = []
    internal_dup_groups = 0
    for h, group in rep25_by_hash.items():
        if len(group) >= 2:
            internal_dup_groups += 1
            survivor = _pick_survivor(group, base_paths, batch_paths, csv_paths)
            survivor_by_hash[h] = survivor
            for p in group:
                if p != survivor:
                    internal_dup_remap[_norm_key(str(p))] = str(survivor.resolve())
                    surplus_rep25_files.append(p)
        else:
            survivor_by_hash[h] = group[0]

    # Map every SS20261127 PDF to exact SHA-256 survivor in Reports/2025 (Fail-Fast)
    ss26_remap: Dict[str, str] = {}
    for sp in ss26_files:
        h = _sha256_file(sp)
        survivor = survivor_by_hash.get(h)
        if survivor is None:
            raise RuntimeError(
                f"[FAIL-FAST] No SHA-256 match in Reports/2025 for SS20261127 PDF: {sp} (sha256={h})"
            )
        ss26_remap[_norm_key(str(sp))] = str(survivor.resolve())

    all_remap = {**ss26_remap, **internal_dup_remap}

    # Copy index_meta.json files into Reports/2025 and Reports/2024
    index_meta_copies: List[Tuple[Path, Path]] = []
    for src, dst in (
        (root / "seijishikin_reports" / "SS20261127" / "index_meta.json", rep25_dir / "index_meta.json"),
        (root / "seijishikin_reports" / "SS20251128" / "index_meta.json", rep24_dir / "index_meta.json"),
    ):
        if src.is_file():
            needs_copy = not dst.exists() or dst.read_bytes() != src.read_bytes()
            if needs_copy:
                index_meta_copies.append((src, dst))
                if apply:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)

    batch_stats = _remap_batch_db(batch_db, all_remap, apply=apply)
    base_stats = _remap_base_db(base_db, all_remap, apply=apply)
    csv_stats = _update_download_list_csv(dl_csv, all_remap, apply=apply)

    deleted_ss26 = 0
    deleted_rep25_dups = 0
    removed_empty_dirs: List[str] = []
    skipped_locked_dirs: List[str] = []

    if apply:
        # Gate: confirm zero SS20261127 references remain in DBs and all targets exist before deleting any PDF
        if batch_stats["ss2026_remaining"] != 0 or base_stats["ss2026_remaining"] != 0 or base_stats["core_ss2026_remaining"] != 0:
            raise RuntimeError(
                f"[FAIL-FAST] Remaining SS20261127 references in DB after remap: batch={batch_stats}, base={base_stats}"
            )
        missing_targets = _check_targets_exist(all_remap.values())
        if missing_targets:
            raise RuntimeError(f"[FAIL-FAST] Remap target PDFs missing before delete: {missing_targets[:5]}")

        for sp in ss26_files:
            if sp.is_file():
                sp.unlink()
                deleted_ss26 += 1
        for dp in surplus_rep25_files:
            if dp.is_file():
                dp.unlink()
                deleted_rep25_dups += 1
        for d in (ss26_pdfs_dir, ss25_pdfs_dir):
            if d.is_dir() and not any(d.iterdir()):
                try:
                    d.rmdir()
                    removed_empty_dirs.append(str(d))
                except OSError:
                    skipped_locked_dirs.append(str(d))

        # Refresh post-delete missing counts in DBs
        for dbp, st in ((batch_db, batch_stats), (base_db, base_stats)):
            if dbp.exists():
                conn = sqlite3.connect(str(dbp), timeout=30.0)
                try:
                    st["missing_paths"] = sum(
                        1
                        for (fp,) in conn.execute("SELECT file_path FROM pdf_files").fetchall()
                        if not fp or not Path(fp).is_file()
                    )
                finally:
                    conn.close()

    return {
        "apply": apply,
        "root": str(root),
        "ss26_pdf_count": len(ss26_files),
        "ss26_matched_count": len(ss26_remap),
        "rep25_internal_dup_groups": internal_dup_groups,
        "rep25_surplus_count": len(surplus_rep25_files),
        "index_meta_copied": [str(dst) for _, dst in index_meta_copies],
        "batch_db": batch_stats,
        "base_db": base_stats,
        "download_csv": csv_stats,
        "deleted_ss26_pdfs": deleted_ss26,
        "deleted_rep25_dups": deleted_rep25_dups,
        "removed_empty_dirs": removed_empty_dirs,
        "skipped_locked_dirs": skipped_locked_dirs,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Consolidate duplicate PDFs into Reports/{2024,2025}.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="Giin repository root")
    parser.add_argument("--apply", action="store_true", help="Apply DB/CSV updates and delete duplicate PDFs (default: dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="Inspect without modifying DBs or deleting files (default)")
    parser.add_argument("--base-db", default=None, help="Optional override path for base.db")
    parser.add_argument("--batch-db", default=None, help="Optional override path for batch.db")
    args = parser.parse_args(argv)

    do_apply = bool(args.apply and not args.dry_run)
    res = consolidate_pdf_storage(
        Path(args.root),
        apply=do_apply,
        base_db_path=Path(args.base_db) if args.base_db else None,
        batch_db_path=Path(args.batch_db) if args.batch_db else None,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
