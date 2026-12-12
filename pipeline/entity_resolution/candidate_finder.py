# -*- coding: utf-8 -*-
"""Embedding-based Top-K candidate finder over SSoT entities & entity_clusters (CR-ER-02)."""

from __future__ import annotations

from collections import defaultdict
import difflib
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from .embedder import EmbedderProtocol
from .guards import check_structural_conflict, compute_attribute_evidence

DEFAULT_TARGET_ENTITY_TYPES: Tuple[str, ...] = (
    "political_org",
    "corporation",
    "unidentified_corp",
)

_TYPE_KEEP_PRIORITY: Dict[str, int] = {
    "corporation": 3,
    "political_org": 2,
    "unidentified_corp": 1,
}


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _has_column(conn: sqlite3.Connection, table_name: str, col_name: str) -> bool:
    if not _table_exists(conn, table_name):
        return False
    return any(r[1] == col_name for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall())


def load_active_entities(
    conn: sqlite3.Connection,
    entity_types: Sequence[str] = DEFAULT_TARGET_ENTITY_TYPES,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Load non-individual active entities grouped by 1-hop unique_entity_id with available attributes."""
    if not entity_types:
        return []

    has_clusters = _table_exists(conn, "entity_clusters")
    uid_expr = "COALESCE(ec.unique_entity_id, e.entity_id)" if has_clusters else "e.entity_id"
    join_cluster = "LEFT JOIN entity_clusters ec ON ec.entity_id = e.entity_id" if has_clusters else ""

    placeholders = ",".join("?" for _ in entity_types)
    has_corp_num = _has_column(conn, "entities", "corporate_number")
    corp_sel = "COALESCE(e.corporate_number, '')" if has_corp_num else "''"

    sql = f"""
        SELECT
            {uid_expr} AS unique_entity_id,
            e.entity_id,
            e.entity_type,
            e.canonical_name,
            COALESCE(e.entity_key, '') AS entity_key,
            COALESCE(e.prefecture, '') AS prefecture,
            COALESCE(e.pref_code, '00') AS pref_code,
            {corp_sel} AS corporate_number
        FROM entities e
        {join_cluster}
        WHERE e.status = 'active'
          AND e.entity_type IN ({placeholders})
          AND e.canonical_name IS NOT NULL
          AND TRIM(e.canonical_name) != ''
        ORDER BY
            CASE WHEN {uid_expr} = e.entity_id THEN 0 ELSE 1 END,
            CASE e.entity_type WHEN 'corporation' THEN 0 WHEN 'political_org' THEN 1 ELSE 2 END,
            e.entity_id
    """
    rows = conn.execute(sql, tuple(entity_types)).fetchall()

    # Representative selection per unique_entity_id
    by_uid: Dict[str, Dict[str, Any]] = {}
    eid_to_uid: Dict[str, str] = {}
    for r in rows:
        uid = str(r[0])
        eid = str(r[1])
        eid_to_uid[eid] = uid
        if uid not in by_uid:
            by_uid[uid] = {
                "unique_entity_id": uid,
                "entity_type": str(r[2] or ""),
                "canonical_name": str(r[3] or "").strip(),
                "entity_key": str(r[4] or "").strip(),
                "prefecture": str(r[5] or "不明").strip() or "不明",
                "pref_code": str(r[6] or "00").strip() or "00",
                "corporate_number": str(r[7] or "").strip(),
                "representative_name": "",
                "address": "",
                "tx_count": 0,
            }

    if not by_uid:
        return []

    # Optional enrichment from core_organizations (representative_name)
    if _table_exists(conn, "core_organizations"):
        for r in conn.execute(
            "SELECT entity_id, COALESCE(representative_name, '') FROM core_organizations WHERE representative_name != ''"
        ).fetchall():
            uid = eid_to_uid.get(str(r[0]), str(r[0]))
            rec = by_uid.get(uid)
            if rec and not rec["representative_name"]:
                rec["representative_name"] = str(r[1]).strip()

    # Optional enrichment from core_income_lines & core_expense_lines (office_address / address & usage count)
    if _table_exists(conn, "core_income_lines"):
        for r in conn.execute(
            """
            SELECT donor_entity_id,
                   MAX(COALESCE(NULLIF(office_address, ''), NULLIF(payer_address, ''), '')) AS addr,
                   COUNT(*) AS cnt
            FROM core_income_lines
            WHERE donor_entity_id != ''
            GROUP BY donor_entity_id
            """
        ).fetchall():
            uid = eid_to_uid.get(str(r[0]), str(r[0]))
            rec = by_uid.get(uid)
            if rec:
                rec["tx_count"] += int(r[2] or 0)
                if not rec["address"] and r[1]:
                    rec["address"] = str(r[1]).strip()

    if _table_exists(conn, "core_expense_lines"):
        for r in conn.execute(
            """
            SELECT CASE WHEN recipient_org_entity_id != '' THEN recipient_org_entity_id ELSE payee_entity_id END AS eid,
                   MAX(COALESCE(NULLIF(office_address, ''), NULLIF(payee_address, ''), '')) AS addr,
                   COUNT(*) AS cnt
            FROM core_expense_lines
            WHERE (recipient_org_entity_id != '' OR payee_entity_id != '')
            GROUP BY eid
            """
        ).fetchall():
            uid = eid_to_uid.get(str(r[0]), str(r[0]))
            rec = by_uid.get(uid)
            if rec:
                rec["tx_count"] += int(r[2] or 0)
                if not rec["address"] and r[1]:
                    rec["address"] = str(r[1]).strip()

    result = list(by_uid.values())
    if limit is not None and limit > 0:
        result = result[: int(limit)]
    return result


def _choose_keep_absorb(rec_a: Dict[str, Any], rec_b: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    score_a = (
        1 if rec_a.get("corporate_number") else 0,
        _TYPE_KEEP_PRIORITY.get(str(rec_a.get("entity_type") or ""), 0),
        int(rec_a.get("tx_count") or 0),
        -len(str(rec_a.get("canonical_name") or "")),
    )
    score_b = (
        1 if rec_b.get("corporate_number") else 0,
        _TYPE_KEEP_PRIORITY.get(str(rec_b.get("entity_type") or ""), 0),
        int(rec_b.get("tx_count") or 0),
        -len(str(rec_b.get("canonical_name") or "")),
    )
    if score_a >= score_b:
        return rec_a, rec_b
    return rec_b, rec_a


def find_embedding_candidates(
    records: Sequence[Dict[str, Any]],
    embedder: EmbedderProtocol,
    *,
    top_k: int = 5,
    min_cos: float = 0.90,
    max_difflib: float = 0.90,
    nta_index: Any = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Compute embeddings and extract guarded Top-K candidate pairs (read-only; never merges)."""
    if len(records) < 2:
        return [], {
            "total_entities": len(records),
            "blocks_processed": 0,
            "raw_pairs_above_threshold": 0,
            "skipped_same_key": 0,
            "skipped_high_difflib": 0,
            "rejected_by_guard": {},
            "candidates_emitted": 0,
            "rank_counts": {"A": 0, "B": 0, "C": 0},
        }

    names = [str(r.get("canonical_name") or "") for r in records]
    embs = embedder.encode(names)
    if embs.shape[0] != len(records):
        raise RuntimeError(f"Embedder returned {embs.shape[0]} vectors for {len(records)} records")

    # Group indices into prefecture blocks; '不明'/'総務省'/'' are grouped into '全国/不明'
    blocks: Dict[str, List[int]] = defaultdict(list)
    for idx, rec in enumerate(records):
        pref = str(rec.get("prefecture") or "").strip()
        block_key = "全国/不明" if pref in ("", "不明", "総務省") else pref
        blocks[block_key].append(idx)

    seen_pairs: Set[Tuple[str, str]] = set()
    candidates: List[Dict[str, Any]] = []
    rejected_by_guard: Dict[str, int] = defaultdict(int)
    raw_above = 0
    skipped_same_key = 0
    skipped_high_diff = 0

    for block_key, idxs in blocks.items():
        m = len(idxs)
        if m < 2:
            continue

        block_embs = embs[idxs]
        sim_mat = block_embs @ block_embs.T
        np.fill_diagonal(sim_mat, -1.0)
        k_eff = min(int(top_k), m - 1)

        for local_i in range(m):
            row_sims = sim_mat[local_i]
            if k_eff < m - 1:
                top_cols = np.argpartition(row_sims, -k_eff)[-k_eff:]
            else:
                top_cols = np.arange(m)

            gi = idxs[local_i]
            ra = records[gi]
            uid_a = str(ra["unique_entity_id"])

            for local_j in top_cols:
                cos_val = float(row_sims[local_j])
                if cos_val < min_cos:
                    continue
                gj = idxs[int(local_j)]
                rb = records[gj]
                uid_b = str(rb["unique_entity_id"])
                if uid_a == uid_b:
                    continue

                pair_key = (uid_a, uid_b) if uid_a < uid_b else (uid_b, uid_a)
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                raw_above += 1

                ek_a = str(ra.get("entity_key") or "").strip()
                ek_b = str(rb.get("entity_key") or "").strip()
                if ek_a and ek_b and ek_a == ek_b:
                    skipped_same_key += 1
                    continue

                name_a = str(ra.get("canonical_name") or "")
                name_b = str(rb.get("canonical_name") or "")
                diff_ratio = difflib.SequenceMatcher(None, ek_a or name_a, ek_b or name_b).ratio()

                # Allow high-difflib pairs only when promoting unidentified_corp <-> corporation
                types_set = {str(ra.get("entity_type") or ""), str(rb.get("entity_type") or "")}
                is_promo_pair = types_set == {"unidentified_corp", "corporation"}
                if diff_ratio >= max_difflib and not is_promo_pair:
                    skipped_high_diff += 1
                    continue

                guard_reason = check_structural_conflict(name_a, name_b)
                if guard_reason is not None:
                    rejected_by_guard[guard_reason] += 1
                    continue

                keep_rec, absorb_rec = _choose_keep_absorb(ra, rb)
                keep_ev = dict(keep_rec)
                absorb_ev = dict(absorb_rec)
                keep_ev["_pair_cos_sim"] = cos_val
                keep_ev["_pair_difflib"] = diff_ratio
                ev = compute_attribute_evidence(keep_ev, absorb_ev, nta_index=nta_index)
                if ev.get("corp_no_conflict") and not ev.get("address_exact_match") and not ev.get("rep_name_match"):
                    rejected_by_guard["corp_no_conflict"] += 1
                    continue

                candidates.append(
                    {
                        "decision": None,
                        "priority_rank": ev["priority_rank"],
                        "keep_unique_id": str(keep_rec["unique_entity_id"]),
                        "absorb_unique_id": str(absorb_rec["unique_entity_id"]),
                        "entity_type_keep": str(keep_rec.get("entity_type") or ""),
                        "entity_type_absorb": str(absorb_rec.get("entity_type") or ""),
                        "name_keep": str(keep_rec.get("canonical_name") or ""),
                        "name_absorb": str(absorb_rec.get("canonical_name") or ""),
                        "prefecture": str(keep_rec.get("prefecture") or block_key),
                        "cos_sim": round(cos_val, 4),
                        "difflib_ratio": round(diff_ratio, 4),
                        "evidence_tags": ev["evidence_tags"],
                        "corp_no_keep": ev["corp_no_a"] or None,
                        "corp_no_absorb": ev["corp_no_b"] or None,
                        "address_keep": keep_rec.get("address") or None,
                        "address_absorb": absorb_rec.get("address") or None,
                        "rep_keep": keep_rec.get("representative_name") or None,
                        "rep_absorb": absorb_rec.get("representative_name") or None,
                        "review_note": None,
                    }
                )

    rank_order = {"A": 0, "B": 1, "C": 2}
    candidates.sort(
        key=lambda c: (rank_order.get(c["priority_rank"], 9), -float(c["cos_sim"]), -float(c["difflib_ratio"]))
    )

    rank_counts = {"A": 0, "B": 0, "C": 0}
    for c in candidates:
        r = c["priority_rank"]
        if r in rank_counts:
            rank_counts[r] += 1

    stats = {
        "total_entities": len(records),
        "blocks_processed": len(blocks),
        "raw_pairs_above_threshold": raw_above,
        "skipped_same_key": skipped_same_key,
        "skipped_high_difflib": skipped_high_diff,
        "rejected_by_guard": dict(sorted(rejected_by_guard.items())),
        "candidates_emitted": len(candidates),
        "rank_counts": rank_counts,
    }
    return candidates, stats
