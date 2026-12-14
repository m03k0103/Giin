# -*- coding: utf-8 -*-
"""Human-in-the-loop review CSV export & safe merge promotion workflow (CR-ER-03)."""

from __future__ import annotations

from difflib import SequenceMatcher
import csv
import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ..entity_id.registry import merge_entities_cluster, resolve_unique_entity_id
from ..entity_id.validator import is_valid_entity_id
from ..io_utils import atomic_write_json as _atomic_write_json
from ..io_utils import safe_replace as _atomic_replace
from ..io_utils import utc_now_iso as _utc_now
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


_CORP_ID_OR_ENTITY_RE = re.compile(r"(?:[DUMP]\d{12}|[1-9]\d{12})")
_CORP_SUFFIX_COUNT_RE = re.compile(r"(?:株式会社|合同会社|有限会社|合資会社|合名会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人)")
_NOISE_STRIP_RE = re.compile(r"[\s\u3000・･\"”“,、'`\[\]{}()<>〈〉《》【】\.・:：;；!?！？]+")
_LEGAL_AFFILIATE_RE = re.compile(r"(?:株式会社|合同会社|有限会社|合資会社|合名会社|本部)$|^(?:株式会社|合同会社|有限会社)")


def _norm_for_target_check(text: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKC", str(text or ""))
    return _NOISE_STRIP_RE.sub("", s)


def _check_explicit_target_safety(target_name: str, side_name: str, *, force_skip_guard: bool = False) -> Optional[str]:
    """Guard against merging unrelated or multi-company concatenated OCR strings into an explicit target."""
    if force_skip_guard or not target_name or not side_name:
        return None
    if len(side_name) >= 30 and (
        len(_CORP_SUFFIX_COUNT_RE.findall(side_name)) >= 2
        or len(side_name) > max(len(target_name) * 2, 35)
    ):
        return "multi_company_concat_ocr_noise"
    norm_t = _norm_for_target_check(target_name)
    norm_s = _norm_for_target_check(side_name)
    stem_t = _LEGAL_AFFILIATE_RE.sub("", norm_t)
    stem_s = _LEGAL_AFFILIATE_RE.sub("", norm_s)
    if len(stem_t) >= 2 and stem_t not in norm_s and stem_s not in norm_t:
        if SequenceMatcher(None, norm_t, norm_s).ratio() < 0.35:
            return "explicit_target_name_mismatch"
    conflict = check_structural_conflict(target_name, side_name)
    if conflict is not None and conflict != "corp_type_mismatch":
        return conflict
    return None


def _resolve_explicit_target(
    conn: Optional[sqlite3.Connection],
    decision_val: str,
) -> Optional[Tuple[str, str]]:
    """Resolve human-entered target ID or canonical name in column A to (unique_entity_id, canonical_name)."""
    dec = (decision_val or "").strip()
    if not dec:
        return None
    m = _CORP_ID_OR_ENTITY_RE.search(dec)
    if m and is_valid_entity_id(m.group(0)):
        cand_id = m.group(0)
        if conn is None:
            return cand_id, dec
        row = conn.execute(
            "SELECT entity_id, canonical_name FROM entities WHERE entity_id = ?",
            (cand_id,),
        ).fetchone()
        if row:
            uid = resolve_unique_entity_id(conn, str(row[0]))
            urow = conn.execute("SELECT canonical_name FROM entities WHERE entity_id = ?", (uid,)).fetchone()
            return uid, str(urow[0] if urow else row[1])
        return None
    if conn is None:
        return None
    has_core_orgs = (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='core_organizations'").fetchone()
        is not None
    )
    order_clause = (
        "ORDER BY (EXISTS (SELECT 1 FROM core_organizations o WHERE o.entity_id = entities.entity_id)) DESC, "
        "(CASE WHEN length(corporate_number) = 13 THEN 1 ELSE 0 END) DESC, entity_id ASC"
        if has_core_orgs
        else "ORDER BY (CASE WHEN length(corporate_number) = 13 THEN 1 ELSE 0 END) DESC, entity_id ASC"
    )
    for cand_name in (dec, f"{dec}株式会社"):
        row = conn.execute(
            f"""
            SELECT entity_id, canonical_name
              FROM entities
             WHERE canonical_name = ? OR entity_key = ?
             {order_clause}
             LIMIT 1
            """,
            (cand_name, cand_name),
        ).fetchone()
        if row:
            uid = resolve_unique_entity_id(conn, str(row[0]))
            urow = conn.execute("SELECT canonical_name FROM entities WHERE entity_id = ?", (uid,)).fetchone()
            return uid, str(urow[0] if urow else row[1])
    return None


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
    """Promote human-approved rows (decision == 'approve' or explicit target ID/name) into cluster/approval/alias stores."""
    rows = read_review_csv(csv_path)
    approved: List[Dict[str, str]] = []
    skipped_non_approved = 0
    rejected_by_guard: List[Dict[str, str]] = []
    unresolved_targets: List[Dict[str, str]] = []
    seen_merge_pairs: Set[Tuple[str, str]] = set()

    lookup_conn: Optional[sqlite3.Connection] = None
    if base_db_path and os.path.exists(base_db_path):
        lookup_conn = sqlite3.connect(f"file:{base_db_path}?mode=ro", uri=True, timeout=30.0)

    try:
        for r in rows:
            dec_raw = (r.get("decision") or "").strip()
            dec = dec_raw.lower()
            keep_id = (r.get("keep_unique_id") or "").strip()
            absorb_id = (r.get("absorb_unique_id") or "").strip()
            name_keep = (r.get("name_keep") or "").strip()
            name_absorb = (r.get("name_absorb") or "").strip()

            if not dec or dec in ("null", "reject", "rejected", "skip", "no", "false", "0"):
                skipped_non_approved += 1
                continue

            if dec == "approve":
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
                pair = (keep_id, absorb_id)
                if pair not in seen_merge_pairs:
                    seen_merge_pairs.add(pair)
                    approved.append(
                        {
                            **r,
                            "keep_unique_id": keep_id,
                            "absorb_unique_id": absorb_id,
                        }
                    )
                continue

            # Explicit canonical target entered in column A (13-digit ID or canonical org/corp name)
            resolved = _resolve_explicit_target(lookup_conn, dec_raw)
            if resolved is None:
                unresolved_targets.append({"decision": dec_raw, "keep_unique_id": keep_id, "absorb_unique_id": absorb_id})
                continue
            target_uid, target_name = resolved
            for side_id, side_name in ((keep_id, name_keep), (absorb_id, name_absorb)):
                if not side_id or not is_valid_entity_id(side_id) or side_id == target_uid:
                    continue
                guard_reason = _check_explicit_target_safety(target_name, side_name, force_skip_guard=force_skip_guard)
                if guard_reason is not None:
                    rejected_by_guard.append(
                        {
                            "keep_unique_id": target_uid,
                            "absorb_unique_id": side_id,
                            "name_keep": target_name,
                            "name_absorb": side_name,
                            "reason": guard_reason,
                        }
                    )
                    continue
                pair = (target_uid, side_id)
                if pair not in seen_merge_pairs:
                    seen_merge_pairs.add(pair)
                    approved.append(
                        {
                            **r,
                            "keep_unique_id": target_uid,
                            "absorb_unique_id": side_id,
                            "name_keep": target_name,
                            "name_absorb": side_name,
                        }
                    )
    finally:
        if lookup_conn is not None:
            lookup_conn.close()

    summary: Dict[str, Any] = {
        "total_rows": len(rows),
        "approved_candidates": len(approved),
        "skipped_non_approved": skipped_non_approved,
        "unresolved_targets": unresolved_targets,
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
