# -*- coding: utf-8 -*-
"""Human-in-the-loop review CSV export & safe merge promotion workflow (CR-ER-03)."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import os
import sqlite3
import stat
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..entity_id.registry import merge_entities_cluster
from ..entity_id.validator import is_valid_entity_id
from .guards import check_structural_conflict

# AGENTS.md §6 compliant 2-row header schema (row 1: physical names, row 2: Japanese logical names)
REVIEW_CSV_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("decision", "承認判定(approve/reject)"),
    ("priority_rank", "優先度ランク"),
    ("keep_unique_id", "統合先統合ID(残存)"),
    ("absorb_unique_id", "吸収元統合ID(統合対象)"),
    ("entity_type_keep", "統合先エンティティ種別"),
    ("entity_type_absorb", "吸収元エンティティ種別"),
    ("name_keep", "統合先名称"),
    ("name_absorb", "吸収元名称"),
    ("prefecture", "都道府県"),
    ("cos_sim", "Embeddingコサイン類似度"),
    ("difflib_ratio", "文字列類似度(difflib)"),
    ("evidence_tags", "根拠タグ"),
    ("corp_no_keep", "統合先法人番号"),
    ("corp_no_absorb", "吸収元法人番号"),
    ("address_keep", "統合先住所"),
    ("address_absorb", "吸収元住所"),
    ("rep_keep", "統合先代表者名"),
    ("rep_absorb", "吸収元代表者名"),
    ("review_note", "レビュー備考"),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_replace(tmp_path: str, dst_path: str) -> None:
    if os.path.exists(dst_path):
        try:
            os.chmod(dst_path, stat.S_IWRITE)
        except Exception:
            pass
    for attempt in range(5):
        try:
            os.replace(tmp_path, dst_path)
            return
        except (PermissionError, OSError):
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def _atomic_write_json(path: str, data: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    _atomic_replace(tmp_path, path)


def _format_csv_cell(val: Any) -> str:
    # AGENTS.md §6: DB/Python None -> literal "NULL", numeric 0 -> "0"
    if val is None:
        return "NULL"
    return str(val)


def export_review_csv(candidates: Sequence[Dict[str, Any]], out_csv_path: str) -> int:
    """Export candidate pairs to an AGENTS.md §6 compliant 2-row-header UTF-8 BOM CSV atomically."""
    parent = os.path.dirname(os.path.abspath(out_csv_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = out_csv_path + ".tmp"

    phys_header = [c[0] for c in REVIEW_CSV_COLUMNS]
    logic_header = [c[1] for c in REVIEW_CSV_COLUMNS]

    with open(tmp_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(phys_header)
        writer.writerow(logic_header)
        for cand in candidates:
            writer.writerow([_format_csv_cell(cand.get(col)) for col in phys_header])

    _atomic_replace(tmp_path, out_csv_path)
    return len(candidates)


def read_review_csv(csv_path: str) -> List[Dict[str, str]]:
    """Read a 2-row-header (or 1-row-header) review CSV into normalized row dicts."""
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Review CSV not found: {csv_path}")

    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = list(csv.reader(f))

    if not reader:
        return []

    headers = [h.strip() for h in reader[0]]
    data_start = 1
    if len(reader) >= 2:
        row2 = [c.strip() for c in reader[1]]
        # Skip row 2 if it is the Japanese logical header row
        if row2 and (row2[0] == REVIEW_CSV_COLUMNS[0][1] or "統合" in "".join(row2)):
            data_start = 2

    rows: List[Dict[str, str]] = []
    for raw_row in reader[data_start:]:
        if not raw_row or not any(c.strip() for c in raw_row):
            continue
        item: Dict[str, str] = {}
        for idx, col in enumerate(headers):
            val = raw_row[idx].strip() if idx < len(raw_row) else ""
            item[col] = "" if val == "NULL" else val
        rows.append(item)
    return rows


def apply_approved_merges(
    csv_path: str,
    *,
    base_db_path: Optional[str] = None,
    approval_log_path: Optional[str] = None,
    aliases_json_path: Optional[str] = None,
    update_aliases: bool = False,
    execute: bool = False,
    force_skip_guard: bool = False,
) -> Dict[str, Any]:
    """Promote ONLY human-approved rows (decision == 'approve') into cluster/approval/alias stores."""
    rows = read_review_csv(csv_path)
    approved: List[Dict[str, str]] = []
    skipped_non_approved = 0
    rejected_by_guard: List[Dict[str, str]] = []

    for r in rows:
        dec = (r.get("decision") or "").strip().lower()
        if dec != "approve":
            skipped_non_approved += 1
            continue

        keep_id = (r.get("keep_unique_id") or "").strip()
        absorb_id = (r.get("absorb_unique_id") or "").strip()
        name_keep = (r.get("name_keep") or "").strip()
        name_absorb = (r.get("name_absorb") or "").strip()
        if not keep_id or not absorb_id or keep_id == absorb_id:
            skipped_non_approved += 1
            continue
        if not is_valid_entity_id(keep_id) or not is_valid_entity_id(absorb_id):
            skipped_non_approved += 1
            continue

        if not force_skip_guard and name_keep and name_absorb:
            conflict = check_structural_conflict(name_keep, name_absorb)
            if conflict is not None:
                rejected_by_guard.append(
                    {
                        "keep_unique_id": keep_id,
                        "absorb_unique_id": absorb_id,
                        "name_keep": name_keep,
                        "name_absorb": name_absorb,
                        "reason": conflict,
                    }
                )
                continue

        approved.append(r)

    summary: Dict[str, Any] = {
        "total_rows": len(rows),
        "approved_candidates": len(approved),
        "skipped_non_approved": skipped_non_approved,
        "rejected_by_guard": rejected_by_guard,
        "executed": bool(execute),
        "clusters_merged": 0,
        "reassigned_entities": 0,
        "approval_log_added": 0,
        "aliases_added": 0,
    }

    if not execute or not approved:
        return summary

    # 1) Persist approval ledger JSON (if configured)
    if approval_log_path:
        existing: Dict[str, Any] = {"approved_merges": []}
        if os.path.exists(approval_log_path):
            with open(approval_log_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        entries = list(existing.get("approved_merges") or [])
        seen_pairs = {(e.get("keep_unique_id"), e.get("absorb_unique_id")) for e in entries}
        added_log = 0
        now = _utc_now()
        for r in approved:
            pair = (r["keep_unique_id"], r["absorb_unique_id"])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            entries.append(
                {
                    "keep_unique_id": r["keep_unique_id"],
                    "absorb_unique_id": r["absorb_unique_id"],
                    "name_keep": r.get("name_keep", ""),
                    "name_absorb": r.get("name_absorb", ""),
                    "prefecture": r.get("prefecture", ""),
                    "evidence_tags": r.get("evidence_tags", ""),
                    "review_note": r.get("review_note", ""),
                    "approved_at": now,
                }
            )
            added_log += 1
        existing["approved_merges"] = entries
        _atomic_write_json(approval_log_path, existing)
        summary["approval_log_added"] = added_log

    # 2) Apply 1-hop cluster merge in base.db (if configured)
    if base_db_path:
        if not os.path.exists(base_db_path):
            raise FileNotFoundError(f"base.db not found: {base_db_path}")
        conn = sqlite3.connect(base_db_path, timeout=30.0)
        try:
            with conn:
                for r in approved:
                    res = merge_entities_cluster(
                        conn,
                        keep_unique_id=r["keep_unique_id"],
                        absorb_unique_id=r["absorb_unique_id"],
                        reason="embedding_er_approved",
                    )
                    summary["clusters_merged"] += 1
                    summary["reassigned_entities"] += int(res.get("reassigned_entities", 0))
        finally:
            conn.close()

    # 3) Optional donor_name_aliases.json promotion
    if update_aliases and aliases_json_path:
        alias_payload: Dict[str, Any] = {"aliases": {}}
        if os.path.exists(aliases_json_path):
            with open(aliases_json_path, "r", encoding="utf-8") as f:
                alias_payload = json.load(f)
        aliases = dict(alias_payload.get("aliases") or {})
        added_aliases = 0
        for r in approved:
            na = (r.get("name_absorb") or "").strip()
            nk = (r.get("name_keep") or "").strip()
            if na and nk and na != nk and na not in aliases:
                aliases[na] = nk
                added_aliases += 1
        alias_payload["aliases"] = aliases
        _atomic_write_json(aliases_json_path, alias_payload)
        summary["aliases_added"] = added_aliases

    return summary
