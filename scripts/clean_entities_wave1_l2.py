# -*- coding: utf-8 -*-
"""
scripts/clean_entities_wave1_l2.py - Wave 1 (CR-VR-01) L2 deterministic entity & detail cleanup.

Operations (OCR-zero, preserves all *_name_raw columns):
1. Extended ditto-mark inheritance on detail tables within the same (report_uid, page_no).
2. Clear `entity_id` on detail rows whose `cleaned_name` matches subtotal/header/non-entity noise.
3. Apply `normalize_wave1_display_name()` (JP internal space removal incl. individuals,
   stuttered/doubled name collapse, prefix/suffix noise stripping) to detail tables & active entities.
4. Merge newly identical active entities into 1-hop `entity_clusters` (with strict guards).
5. Deactivate orphaned garbage entities (never touching party, politician, or core_organizations).
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple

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

from pipeline.cleansing.name import clean_name, normalize_wave1_display_name
from pipeline.core_etl import (
    _is_ditto_token,
    _is_non_entity_reference_name,
    _is_subtotal_leak_name,
)
from pipeline.entity_id.registry import merge_entities_cluster, sync_clusters_from_entities
from pipeline.io_utils import utc_now_iso
from pipeline.paths import get_default_base_db

DETAIL_TABLES: Tuple[str, ...] = (
    "form_05_grant_income",
    "form_07_donations",
    "form_11_party_payments",
    "form_14_ordinary_expenses",
    "form_15_political_expenses",
    "form_16_grants_detail",
)


def _is_garbage_name(name: str) -> bool:
    return (
        _is_ditto_token(name)
        or _is_subtotal_leak_name(name)
        or _is_non_entity_reference_name(name)
        or ("国会議員関係政治団体に関" in name)
        or ("国会議員関係政治団体に關" in name)
        or ("号に係る国会議員関係政治団体" in name)
    )


def run_wave1_cleanup(
    db_path: str,
    *,
    execute: bool = False,
    commit_batch_size: int = 50,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    p = Path(db_path)
    if not p.is_file():
        raise FileNotFoundError(f"base.db not found: {p}")

    conn = sqlite3.connect(str(p), timeout=60.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    now = utc_now_iso()
    batch_sz = max(1, int(commit_batch_size))

    stats: Dict[str, Any] = {
        "db_path": str(p),
        "execute": bool(execute),
        "ditto_inherited": {},
        "garbage_detail_nulled": {},
        "detail_names_normalized": {},
        "entities_normalized": 0,
        "entities_merged": 0,
        "garbage_entities_deactivated": 0,
        "sample_normalized": [],
        "sample_merges": [],
        "sample_deactivated": [],
    }

    try:
        protected_org_eids: Set[str] = set()
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='core_organizations'").fetchone():
            protected_org_eids = {
                str(r[0]) for r in conn.execute("SELECT entity_id FROM core_organizations WHERE entity_id IS NOT NULL").fetchall()
            }
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_reports'").fetchone():
            protected_org_eids.update(
                str(r[0]) for r in conn.execute("SELECT DISTINCT org_entity_id FROM base_reports WHERE org_entity_id IS NOT NULL AND org_entity_id != ''").fetchall()
            )

        # 1. Detail tables: extended ditto inheritance + garbage entity_id nulling + Wave 1 name normalization
        for tbl in DETAIL_TABLES:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                continue
            rows = conn.execute(
                f"SELECT id, report_uid, page_no, row_index, cleaned_name, name_entity_key, entity_id "
                f"FROM {tbl} ORDER BY report_uid ASC, page_no ASC, row_index ASC, id ASC"
            ).fetchall()

            ditto_updates: List[Tuple[str, str, Optional[str], int]] = []
            garbage_updates: List[Tuple[int]] = []
            norm_updates: List[Tuple[str, str, int]] = []
            last_valid_by_page: Dict[Tuple[int, int], Tuple[str, str, Optional[str]]] = {}

            for r in rows:
                rid = int(r["id"])
                pkey = (int(r["report_uid"] or 0), int(r["page_no"] or 0))
                old_cn = str(r["cleaned_name"] or "")
                old_ek = str(r["name_entity_key"] or "")
                old_eid = str(r["entity_id"] or "") or None
                if not old_cn:
                    continue

                if _is_ditto_token(old_cn):
                    prev = last_valid_by_page.get(pkey)
                    if prev is not None:
                        ditto_updates.append((prev[0], prev[1], prev[2], rid))
                    elif old_eid is not None:
                        garbage_updates.append((rid,))
                    continue

                if _is_subtotal_leak_name(old_cn) or _is_non_entity_reference_name(old_cn):
                    if old_eid is not None:
                        garbage_updates.append((rid,))
                    continue

                new_cn = normalize_wave1_display_name(old_cn)
                if not new_cn or _is_garbage_name(new_cn):
                    if old_eid is not None:
                        garbage_updates.append((rid,))
                    continue

                new_ek = clean_name(new_cn).entity_key or new_cn
                last_valid_by_page[pkey] = (new_cn, new_ek, old_eid)
                if new_cn != old_cn or new_ek != old_ek:
                    norm_updates.append((new_cn, new_ek, rid))

            stats["ditto_inherited"][tbl] = len(ditto_updates)
            stats["garbage_detail_nulled"][tbl] = len(garbage_updates)
            stats["detail_names_normalized"][tbl] = len(norm_updates)

            if execute:
                for i in range(0, len(ditto_updates), batch_sz):
                    conn.executemany(
                        f"UPDATE {tbl} SET cleaned_name = ?, name_entity_key = ?, entity_id = ? WHERE id = ?",
                        ditto_updates[i : i + batch_sz],
                    )
                    conn.commit()
                for i in range(0, len(garbage_updates), batch_sz):
                    conn.executemany(
                        f"UPDATE {tbl} SET entity_id = NULL WHERE id = ?",
                        garbage_updates[i : i + batch_sz],
                    )
                    conn.commit()
                for i in range(0, len(norm_updates), batch_sz):
                    conn.executemany(
                        f"UPDATE {tbl} SET cleaned_name = ?, name_entity_key = ? WHERE id = ?",
                        norm_updates[i : i + batch_sz],
                    )
                    conn.commit()

        # 2. Normalize active entities (skip party & politician SSoT names)
        ent_rows = conn.execute(
            "SELECT entity_id, entity_type, canonical_name, entity_key, pref_code, corporate_number "
            "FROM entities WHERE status = 'active' ORDER BY entity_id ASC"
        ).fetchall()

        ent_updates: List[Tuple[str, str, str, str]] = []
        sim_active: List[Dict[str, str]] = []

        for r in ent_rows:
            eid = str(r["entity_id"])
            etype = str(r["entity_type"])
            old_nm = str(r["canonical_name"] or "")
            old_ek = str(r["entity_key"] or "")
            pref_code = str(r["pref_code"] or "00").zfill(2)
            corp_no = str(r["corporate_number"] or "").strip()

            new_nm = old_nm
            new_ek = old_ek
            if etype not in ("party", "politician") and eid not in protected_org_eids:
                cand_nm = normalize_wave1_display_name(old_nm)
                if cand_nm and not _is_garbage_name(cand_nm):
                    cand_ek = clean_name(cand_nm).entity_key or cand_nm
                    if cand_nm != old_nm or cand_ek != old_ek:
                        ent_updates.append((cand_nm, cand_ek, now, eid))
                        if len(stats["sample_normalized"]) < 20:
                            stats["sample_normalized"].append({"eid": eid, "type": etype, "old": old_nm, "new": cand_nm})
                    new_nm = cand_nm
                    new_ek = cand_ek
                elif cand_nm and cand_nm != old_nm:
                    # Keep name updated if still changed but garbage will be deactivated below
                    new_nm = cand_nm

            sim_active.append(
                {
                    "entity_id": eid,
                    "entity_type": etype,
                    "canonical_name": new_nm,
                    "entity_key": new_ek,
                    "pref_code": pref_code,
                    "corporate_number": corp_no,
                }
            )

        stats["entities_normalized"] = len(ent_updates)
        if execute and ent_updates:
            for i in range(0, len(ent_updates), batch_sz):
                conn.executemany(
                    "UPDATE entities SET canonical_name = ?, entity_key = ?, updated_at = ? WHERE entity_id = ?",
                    ent_updates[i : i + batch_sz],
                )
                conn.commit()

        # 3. Group & merge newly identical active entities safely (using 1-hop cluster roots)
        cluster_root_map: Dict[str, str] = {}
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='entity_clusters'").fetchone():
            cluster_root_map = {
                str(r[0]): str(r[1]) for r in conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall()
            }
        # Only consider current cluster representatives so already-merged entities cannot form cycles
        by_type_key: Dict[Tuple[str, str], List[Dict[str, str]]] = defaultdict(list)
        seen_roots_for_key: Set[Tuple[str, str, str]] = set()
        for item in sim_active:
            et = item["entity_type"]
            ek = item["entity_key"]
            if et in ("party", "politician") or not ek:
                continue
            if _is_garbage_name(item["canonical_name"]):
                continue
            root_id = cluster_root_map.get(item["entity_id"], item["entity_id"])
            if root_id != item["entity_id"]:
                continue
            rk = (et, ek, root_id)
            if rk in seen_roots_for_key:
                continue
            seen_roots_for_key.add(rk)
            by_type_key[(et, ek)].append(item)

        merge_pairs: List[Tuple[str, str, str, str]] = []  # (keep_id, merge_id, reason, label)
        absorbed: Set[str] = set()

        def _winner_rank(it: Dict[str, str]) -> Tuple[int, int, str]:
            in_core = 0 if it["entity_id"] in protected_org_eids else 1
            has_corp = 0 if it["corporate_number"] else 1
            return (in_core, has_corp, it["entity_id"])

        for (et, ek), items in by_type_key.items():
            if len(items) < 2:
                continue
            items_sorted = sorted(items, key=_winner_rank)
            if et == "individual":
                # Merge individuals strictly when pref_code matches (or one side is '00')
                kept_reps: List[Dict[str, str]] = []
                for it in items_sorted:
                    matched_rep: Optional[Dict[str, str]] = None
                    for rep in kept_reps:
                        if rep["pref_code"] == it["pref_code"] or "00" in (rep["pref_code"], it["pref_code"]):
                            matched_rep = rep
                            break
                    if matched_rep is None:
                        kept_reps.append(it)
                    else:
                        if it["entity_id"] != matched_rep["entity_id"]:
                            merge_pairs.append((matched_rep["entity_id"], it["entity_id"], "wave1_exact_norm_dedup", it["canonical_name"]))
                            absorbed.add(it["entity_id"])
                            if matched_rep["pref_code"] == "00" and it["pref_code"] != "00":
                                matched_rep["pref_code"] = it["pref_code"]
            else:
                # Corp / political_org / unidentified_corp: do not merge conflicting 13-digit corporate numbers
                kept_reps = []
                for it in items_sorted:
                    matched_rep = None
                    for rep in kept_reps:
                        c1, c2 = rep["corporate_number"], it["corporate_number"]
                        if c1 and c2 and c1 != c2:
                            continue
                        matched_rep = rep
                        break
                    if matched_rep is None:
                        kept_reps.append(it)
                    else:
                        if it["entity_id"] != matched_rep["entity_id"]:
                            merge_pairs.append((matched_rep["entity_id"], it["entity_id"], "wave1_exact_norm_dedup", it["canonical_name"]))
                            absorbed.add(it["entity_id"])

        stats["entities_merged"] = len(merge_pairs)
        stats["sample_merges"] = [
            {"keep": k, "merge": m, "name": lbl} for k, m, _, lbl in merge_pairs[:20]
        ]

        if execute and merge_pairs:
            for idx, (keep_id, merge_id, reason, _lbl) in enumerate(merge_pairs, 1):
                merge_entities_cluster(conn, keep_id, merge_id, reason=reason)
                if idx % batch_sz == 0:
                    conn.commit()
            conn.commit()

        # 4. Deactivate remaining unreferenced garbage entities (never touch party/politician/core_organizations)
        ref_eids: Set[str] = set()
        if execute:
            for tbl in DETAIL_TABLES:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                    ref_eids.update(
                        str(r[0]) for r in conn.execute(f"SELECT DISTINCT entity_id FROM {tbl} WHERE entity_id IS NOT NULL AND entity_id != ''").fetchall()
                    )

        deactivate_ids: List[str] = []
        for item in sim_active:
            eid = item["entity_id"]
            if eid in absorbed or eid in protected_org_eids:
                continue
            if item["entity_type"] in ("party", "politician"):
                continue
            if _is_garbage_name(item["canonical_name"]):
                if not execute or eid not in ref_eids:
                    deactivate_ids.append(eid)
                    if len(stats["sample_deactivated"]) < 20:
                        stats["sample_deactivated"].append({"eid": eid, "type": item["entity_type"], "name": item["canonical_name"]})

        stats["garbage_entities_deactivated"] = len(deactivate_ids)
        if execute and deactivate_ids:
            for i in range(0, len(deactivate_ids), batch_sz):
                chunk = [(now, eid) for eid in deactivate_ids[i : i + batch_sz]]
                conn.executemany(
                    "UPDATE entities SET status = 'merged', merged_into_id = '', updated_at = ? WHERE entity_id = ?",
                    chunk,
                )
                conn.commit()

        if execute:
            sync_clusters_from_entities(conn)
            conn.commit()
    finally:
        conn.close()

    stats["elapsed_sec"] = round(time.perf_counter() - t0, 2)
    return stats


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 1 (CR-VR-01) L2 deterministic entity & detail cleanup.")
    parser.add_argument("--db", default=str(get_default_base_db()), help="Path to base.db")
    parser.add_argument("--execute", action="store_true", help="Commit changes to base.db (default is dry-run)")
    parser.add_argument("--commit-batch-size", type=int, default=50)
    args = parser.parse_args(argv)

    res = run_wave1_cleanup(
        args.db,
        execute=bool(args.execute),
        commit_batch_size=args.commit_batch_size,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
