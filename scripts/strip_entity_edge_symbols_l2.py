# -*- coding: utf-8 -*-
"""
scripts/strip_entity_edge_symbols_l2.py - L2 entity/detail edge-symbol cleanup & exact cluster merge.

Removes stray OCR leading/trailing symbols (preserving balanced brackets & English abbreviations) from:
  1. entities (canonical_name, entity_key)
  2. detail tables (cleaned_name, name_entity_key; keeps *_name_raw untouched as original OCR log)
  3. entity_clusters exact-key unification for entities whose edge symbols were stripped
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.cleansing.name import clean_name, strip_ocr_edge_symbols  # noqa: E402
from pipeline.entity_id.registry import merge_entities_cluster, sync_clusters_from_entities  # noqa: E402
from pipeline.io_utils import utc_now_iso  # noqa: E402
from pipeline.paths import get_default_base_db  # noqa: E402

DEFAULT_BASE_DB = str(get_default_base_db())
DETAIL_TABLES: Tuple[str, ...] = (
    "form_05_grant_income",
    "form_07_donations",
    "form_11_party_income_detail",
    "form_14_ordinary_expenses",
    "form_15_political_expenses",
    "form_16_grants_detail",
)


def run_strip_l2(
    db_path: str = DEFAULT_BASE_DB,
    *,
    execute: bool = False,
    commit_batch_size: int = 50,
    merge_exact_dups: bool = False,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"base.db not found: {db_path}")

    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")

    dry_run = not execute
    now = utc_now_iso()
    batch_sz = max(1, int(commit_batch_size))

    try:
        # Step 1: Clean entities.canonical_name & entities.entity_key
        rows = conn.execute(
            "SELECT entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, corporate_number FROM entities WHERE status = 'active'"
        ).fetchall()
        stripped_eids: Set[str] = set()
        sim_entities: List[Tuple[str, str, str, str, str, str, str]] = []
        ent_updates: List[Tuple[str, str, str, str]] = []
        sample_entities: List[Tuple[str, str, str]] = []

        for r in rows:
            eid = str(r["entity_id"])
            etype = str(r["entity_type"])
            old_nm = str(r["canonical_name"] or "")
            old_ek = str(r["entity_key"] or "")
            pref = str(r["prefecture"] or "")
            pref_code = str(r["pref_code"] or "00")
            corp = str(r["corporate_number"] or "")

            new_nm = strip_ocr_edge_symbols(old_nm)
            if new_nm and new_nm != old_nm:
                new_ek = clean_name(new_nm).entity_key or new_nm
                stripped_eids.add(eid)
                if len(sample_entities) < 15:
                    sample_entities.append((eid, old_nm, new_nm))
                ent_updates.append((new_nm, new_ek, now, eid))
                sim_entities.append((eid, etype, new_nm, new_ek, pref, pref_code, corp))
            else:
                sim_entities.append((eid, etype, old_nm, old_ek, pref, pref_code, corp))

        if not dry_run and ent_updates:
            for idx, params in enumerate(ent_updates, 1):
                conn.execute(
                    "UPDATE entities SET canonical_name = ?, entity_key = ?, updated_at = ? WHERE entity_id = ?",
                    params,
                )
                if idx % batch_sz == 0:
                    conn.commit()
            conn.commit()

        # Step 2: Clean detail tables (cleaned_name, name_entity_key; preserve *_name_raw)
        detail_counts: Dict[str, int] = {}
        for tbl in DETAIL_TABLES:
            exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
            if not exists:
                detail_counts[tbl] = 0
                continue
            drows = conn.execute(
                f"SELECT id, cleaned_name FROM {tbl} WHERE cleaned_name IS NOT NULL AND cleaned_name != ''"
            ).fetchall()
            d_updates: List[Tuple[str, str, int]] = []
            for dr in drows:
                old_cn = str(dr["cleaned_name"] or "")
                new_cn = strip_ocr_edge_symbols(old_cn)
                if new_cn and new_cn != old_cn:
                    new_nk = clean_name(new_cn).entity_key or new_cn
                    d_updates.append((new_cn, new_nk, int(dr["id"])))
            detail_counts[tbl] = len(d_updates)
            if not dry_run and d_updates:
                for idx, params in enumerate(d_updates, 1):
                    conn.execute(f"UPDATE {tbl} SET cleaned_name = ?, name_entity_key = ? WHERE id = ?", params)
                    if idx % (batch_sz * 4) == 0:
                        conn.commit()
                conn.commit()

        # Step 3: Exact-key cluster unification (for groups containing stripped entities)
        if not dry_run:
            sync_clusters_from_entities(conn)
            conn.commit()

        ec_map = {
            str(r[0]): str(r[1])
            for r in conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall()
        }
        redirect_map = {
            str(r[0]): str(r[1])
            for r in conn.execute("SELECT old_unique_entity_id, new_unique_entity_id FROM unique_entity_redirects").fetchall()
        }
        core_org_eids = {
            str(r[0]) for r in conn.execute("SELECT entity_id FROM core_organizations").fetchall()
        }

        def _follow_root(uid_val: str) -> str:
            cur = uid_val
            seen: Set[str] = set()
            while cur in redirect_map and cur not in seen:
                seen.add(cur)
                cur = redirect_map[cur]
            return cur

        all_core_uids = {_follow_root(ec_map.get(eid, eid)) for eid in core_org_eids}
        all_corp_uids = {
            _follow_root(ec_map.get(eid, eid))
            for eid, _et, _nm, _ek, _pr, _pc, corp in sim_entities
            if len(corp) == 13
        }

        groups: Dict[Tuple[bool, str, str], List[Tuple[str, str, str, str, str]]] = {}
        unique_core_by_key: Dict[str, Set[str]] = {}
        for eid, etype, _nm, ek, pref, pref_code, corp in sim_entities:
            if etype in ("individual", "politician", "party") or not ek:
                continue
            uid = _follow_root(ec_map.get(eid, eid))
            is_pol = etype == "political_org"
            g_pref = pref_code if is_pol else pref
            groups.setdefault((is_pol, ek, g_pref), []).append((eid, uid, etype, pref, corp))
            if is_pol and eid in core_org_eids:
                unique_core_by_key.setdefault(ek, set()).add(uid)

        merge_ops: List[Tuple[str, str]] = []
        live_redirect: Dict[str, str] = {}
        sample_merges: List[Tuple[str, str, str]] = []

        def _live_root(u: str) -> str:
            cur = _follow_root(u)
            seen: Set[str] = set()
            while cur in live_redirect and cur not in seen:
                seen.add(cur)
                cur = live_redirect[cur]
            return cur

        def _rank_uid(target_uid: str) -> Tuple[int, int, str]:
            return (0 if target_uid in all_core_uids else 1, 0 if target_uid in all_corp_uids else 1, target_uid)

        for (is_pol, ek, g_pref), items in groups.items():
            if not merge_exact_dups and not any(it[0] in stripped_eids for it in items):
                continue
            # Also allow bridging empty-pref_code/empty-pref political_org to a unique core_organization target of same key
            if is_pol and g_pref in ("", "00") and len(unique_core_by_key.get(ek, set())) == 1:
                canon_uid = _live_root(next(iter(unique_core_by_key[ek])))
                for _eid, uid, etype, _pref, _corp in items:
                    cur_uid = _live_root(uid)
                    if etype == "political_org" and cur_uid != canon_uid and cur_uid not in all_core_uids:
                        live_redirect[cur_uid] = canon_uid
                        merge_ops.append((canon_uid, cur_uid))
                        if len(sample_merges) < 15:
                            sample_merges.append((canon_uid, cur_uid, ek))
                continue
            uids = {_live_root(it[1]) for it in items}
            if len(uids) < 2:
                continue
            keep_uid = sorted(uids, key=_rank_uid)[0]
            for absorb_uid in sorted(uids):
                if absorb_uid == keep_uid or absorb_uid in all_core_uids:
                    continue
                live_redirect[absorb_uid] = keep_uid
                merge_ops.append((keep_uid, absorb_uid))
                if len(sample_merges) < 15:
                    sample_merges.append((keep_uid, absorb_uid, f"{ek}|{g_pref}"))

        clusters_merged = 0
        reassigned_entities = 0
        if not dry_run and merge_ops:
            for idx, (keep_uid, absorb_uid) in enumerate(merge_ops, 1):
                res = merge_entities_cluster(
                    conn,
                    keep_unique_id=keep_uid,
                    absorb_unique_id=absorb_uid,
                    reason="edge_symbol_strip_exact_merge",
                )
                clusters_merged += 1
                reassigned_entities += int(res.get("reassigned_entities", 0))
                if idx % batch_sz == 0:
                    conn.commit()
            conn.commit()

        return {
            "execute": execute,
            "entities_stripped": len(ent_updates),
            "sample_entities": sample_entities,
            "detail_tables_stripped": detail_counts,
            "merge_candidates": len(merge_ops),
            "clusters_merged": clusters_merged,
            "reassigned_entities": reassigned_entities,
            "sample_merges": sample_merges,
            "elapsed_sec": round(time.perf_counter() - t0, 2),
        }
    finally:
        conn.close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Strip stray OCR edge symbols from entities & detail cleaned_name.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--execute", action="store_true", help="Persist changes to base.db (default: dry-run)")
    parser.add_argument("--commit-batch-size", type=int, default=50, help="Commit batch size")
    parser.add_argument("--merge-exact-dups", action="store_true", help="Also merge pre-existing exact (key, pref) duplicates")
    args = parser.parse_args(argv)
    summary = run_strip_l2(
        db_path=args.db,
        execute=bool(args.execute),
        commit_batch_size=max(1, int(args.commit_batch_size)),
        merge_exact_dups=bool(args.merge_exact_dups),
    )
    print(summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
