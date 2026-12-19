# -*- coding: utf-8 -*-
"""Single-SSoT Core ETL: populate core_* tables and entity_clusters inside base.db."""

from collections import defaultdict
import csv
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
import unicodedata

from giin import member_name_db as mndb

from . import domain as pfdb
from .domain import KEIJO_CATEGORIES, PREF_NAME_TO_CODE as _DOMAIN_PREF_NAME_TO_CODE, SEIJI_CATEGORIES
from . import donor_normalizer as dnn
from . import keys
from .cleansing.abr_geocoder import (
    DEFAULT_ABR_CACHE_DB,
    ParsedAddressParts,
    _has_admin_anchor_in_input,
    parse_abr_json_payload,
)
from .cleansing.address import clean_address
from .cleansing.name import clean_name
from .core_schema import CORE_INDEX_NAMES, CORE_INDEX_STATEMENTS, init_core_schema
from .diet_members_db import (
    build_member_name_db_dict_from_db,
    count_diet_members,
    load_diet_members_from_db,
)
from .entity_id.registry import (
    init_cluster_schema,
    register_or_get_entity,
    register_party_entity,
    sync_clusters_from_entities,
)
from .entity_id.validator import is_valid_entity_id
from .io_utils import utc_now_iso as _utc_now
from .org_matching import (
    _clean_listed_org_name,
    _compute_report_verified_status,
    _infer_donor_type,
    _load_entity_alias_cache,
    _load_seijishikin_overrides_map,
    _load_soumu_index_meta_lookup,
    _match_member_candidates_from_cover,
    _norm_person_key,
    _normalize_expense_category,
    _resolve_entity_id_cached,
    _strip_benchmark_suffix_filename,
    build_political_org_reconcile_key,
    infer_org_category_and_clause,
    infer_org_classification,
    normalize_compact_text,
    strip_japanese_ocr_spaces,
)

# Official national headquarters org names (pref_code='00') per party short name
_PARTY_RECONCILE_PREFIXES: Tuple[str, ...] = (
    "自由民主党",
    "立憲民主党",
    "公明党",
    "日本維新の会",
    "国民民主党",
    "日本共産党",
    "れいわ新選組",
    "社会民主党",
    "参政党",
    "日本保守党",
    "チームみらい",
)
_ORG_RECONCILE_SUFFIXES: Tuple[str, ...] = (
    "支部連合会",
    "総支部連合会",
    "総支部",
    "支部",
    "委員会",
    "協議会",
)
_PREF_NAME_TO_CODE: Dict[str, str] = {name: code for name, code in _DOMAIN_PREF_NAME_TO_CODE.items() if code != "00"}
_DEFAULT_ABR_COMMON_SQLITE = str(Path(DEFAULT_ABR_CACHE_DB).parent / "abr_geocoder" / "database" / "common.sqlite")
_KANJI_NUM_DIGITS: Dict[str, int] = {"〇": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


@lru_cache(maxsize=65536)
def _clean_name_cached(raw: str):
    return clean_name(raw)


@lru_cache(maxsize=65536)
def _reconcile_key_cached(raw: str) -> str:
    return build_political_org_reconcile_key(raw)


def _load_abr_municipality_sets(common_db_path: Optional[str] = None) -> Tuple[Set[str], Set[str]]:
    """Load real municipality full names and short stems from ABR common.sqlite if present."""
    path = Path(common_db_path or _DEFAULT_ABR_COMMON_SQLITE)
    muni_full: Set[str] = set()
    muni_stems: Set[str] = {"丹波", "丹後", "那珂湊", "県央", "県南", "県北", "県西", "県東"}
    if not path.exists():
        return muni_full, muni_stems
    conn_m = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30.0)
    try:
        for county, city, ward in conn_m.execute("SELECT county, city, ward FROM city").fetchall():
            for raw in (city, ward):
                if raw:
                    norm_r = str(raw).strip()
                    muni_full.add(norm_r)
                    st = re.sub(r"[市区町村]$", "", norm_r)
                    if len(st) >= 2:
                        muni_stems.add(st)
            if county:
                muni_full.add(str(county).strip())
    finally:
        conn_m.close()
    return muni_full, muni_stems


def _bounded_edit_distance(a: str, b: str, max_dist: int = 2) -> int:
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return abs(la - lb)
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _parse_jp_ordinal(raw: str) -> int:
    if raw.isdigit():
        return int(raw)
    total = 0
    cur = 0
    for ch in raw:
        if ch in _KANJI_NUM_DIGITS:
            cur = _KANJI_NUM_DIGITS[ch]
        elif ch == "十":
            total += (cur if cur else 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur if cur else 1) * 100
            cur = 0
    return total + cur


def _extract_ordinal_numbers(text: str) -> List[int]:
    return [_parse_jp_ordinal(m.group(1)) for m in re.finditer(r"第([0-9一二三四五六七八九十百]+)", text)]


def _extract_pref47_name(text: str) -> str:
    for pname in _PREF_NAME_TO_CODE:
        if pname in text:
            return pname
    return ""


def _strip_party_and_suffix(nk: str, pp: str) -> str:
    body = nk[len(pp):]
    for sfx in _ORG_RECONCILE_SUFFIXES:
        if body.endswith(sfx):
            return body[:-len(sfx)]
    return body


def _extract_sub_places(stem: str, pref_nm: str) -> Set[str]:
    s = stem
    if pref_nm and pref_nm in s:
        s = s.replace(pref_nm, "", 1)
    s = re.sub(r"第[0-9一二三四五六七八九十百]+(?:選挙区)?$", "", s)
    places: Set[str] = set()
    for m in re.finditer(r"([\u4e00-\u9fffァ-ヶー]{1,5}?)(市|区|町|村|郡)", s):
        places.add(m.group(1) + m.group(2))
    if s and len(s) >= 2:
        places.add(s)
    return places


def reconcile_political_org_clusters(
    conn: sqlite3.Connection,
    org_map: Optional[Dict[str, Tuple[Any, ...]]] = None,
    pending_org_merges: Optional[Dict[str, Tuple[str, str]]] = None,
    muni_full: Optional[Set[str]] = None,
    muni_stems: Optional[Set[str]] = None,
    abr_common_db_path: Optional[str] = None,
) -> Dict[str, int]:
    """
    提出政治団体 (`core_organizations`) を基準として、重複登録・未提出相手先 `political_org` の
    OCR 誤読・空白・`pref_code='00'` 差異・高信頼1〜2文字編集距離を安全ガード付きで `entity_clusters` 統合する。
    """
    init_cluster_schema(conn)
    now = _utc_now()
    if org_map is None:
        org_map = {}
        for r in conn.execute("SELECT entity_id, org_name, pref_code FROM core_organizations").fetchall():
            org_map[str(r[0])] = (str(r[0]), str(r[1] or ""), str(r[2] or "00"))

    if muni_full is None or muni_stems is None:
        loaded_full, loaded_stems = _load_abr_municipality_sets(abr_common_db_path)
        if muni_full is None:
            muni_full = loaded_full
        if muni_stems is None:
            muni_stems = loaded_stems

    # Normalize existing submitted org map tuples: eid -> (org_name, pref_code)
    canonical_orgs: Dict[str, Tuple[str, str]] = {
        str(eid): (str(tup[1]), str(tup[8] if len(tup) > 8 else (tup[6] if len(tup) > 6 else tup[2]) or "00").zfill(2))
        for eid, tup in org_map.items()
    }
    absorbed_eids: Set[str] = set((pending_org_merges or {}).keys())

    # Build normalized indexes from canonical submitted orgs
    by_norm: Dict[str, List[Tuple[str, str, str, str]]] = defaultdict(list)
    by_party_prefix: Dict[str, List[Tuple[str, str, str, str, str, List[int], str, Set[str]]]] = defaultdict(list)
    hq_alias_candidates: Dict[str, Tuple[str, str, str, str]] = {}
    for ceid, (cname, cpcode) in canonical_orgs.items():
        cnk = _reconcile_key_cached(cname)
        if not cnk:
            continue
        c_pref_nm = _extract_pref47_name(cnk)
        eff_cpcode = _PREF_NAME_TO_CODE.get(c_pref_nm, cpcode) if (cpcode in ("00", "") and c_pref_nm) else cpcode
        by_norm[cnk].append((ceid, cname, eff_cpcode, c_pref_nm))
        if eff_cpcode == "00" and cname in _HQ_ORG_TO_PARTY:
            if cnk.endswith("本部"):
                alt_nk = cnk[:-2]
            elif cnk != "日本共産党中央委員会":
                alt_nk = f"{cnk}本部"
            else:
                alt_nk = ""
            if alt_nk and alt_nk not in hq_alias_candidates:
                hq_alias_candidates[alt_nk] = (ceid, cname, eff_cpcode, c_pref_nm)
        for pp in _PARTY_RECONCILE_PREFIXES:
            if cnk.startswith(pp):
                c_stem = _strip_party_and_suffix(cnk, pp)
                by_party_prefix[pp].append((ceid, cname, eff_cpcode, cnk, c_pref_nm, _extract_ordinal_numbers(cnk), c_stem, _extract_sub_places(c_stem, c_pref_nm)))
                break
    for alt_nk, tup in hq_alias_candidates.items():
        if alt_nk not in by_norm:
            by_norm[alt_nk].append(tup)

    # Transaction provenance pref_codes for counterparty D-prefix entities
    tx_prefs: Dict[str, Set[str]] = defaultdict(set)
    for sql in (
        """
        SELECT i.donor_entity_id AS eid, o.pref_code AS pc
          FROM core_income_lines i
          JOIN core_reports r ON r.report_uid = i.report_uid
          JOIN core_organizations o ON o.entity_id = r.org_entity_id
         WHERE i.donor_entity_id LIKE 'D%'
        """,
        """
        SELECT COALESCE(NULLIF(e.recipient_org_entity_id, ''), e.payee_entity_id) AS eid, o.pref_code AS pc
          FROM core_expense_lines e
          JOIN core_reports r ON r.report_uid = e.report_uid
          JOIN core_organizations o ON o.entity_id = r.org_entity_id
         WHERE COALESCE(NULLIF(e.recipient_org_entity_id, ''), e.payee_entity_id) LIKE 'D%'
        """,
    ):
        for eid_r, pc_r in conn.execute(sql).fetchall():
            if eid_r and pc_r:
                tx_prefs[str(eid_r)].add(str(pc_r).zfill(2))

    # Candidate merge decisions: absorb_eid -> (keep_eid, reason)
    merges: Dict[str, Tuple[str, str]] = {}
    dedup_count = 0
    exact_count = 0
    fuzzy_count = 0

    for src_eid, (dst_eid, rsn) in (pending_org_merges or {}).items():
        if src_eid != dst_eid:
            merges[src_eid] = (dst_eid, rsn)
            dedup_count += 1

    space_clean_updates: List[Tuple[str, str, str, str]] = []
    pol_rows = conn.execute(
        "SELECT entity_id, canonical_name, pref_code FROM entities WHERE entity_type = 'political_org' AND status = 'active'"
    ).fetchall()

    for eid_r, raw_nm_r, ep_r in pol_rows:
        eid = str(eid_r)
        if eid in canonical_orgs or eid in absorbed_eids:
            continue
        raw_name = str(raw_nm_r or "")
        epcode = str(ep_r or "00").zfill(2)
        nk = _reconcile_key_cached(raw_name)
        if not nk:
            continue

        # (b) Exact / OCR-normalized match
        cands = by_norm.get(nk)
        if cands:
            e_pref_nm = _extract_pref47_name(nk)
            if len(cands) == 1:
                ceid, _cname, eff_cpcode, c_pref_nm = cands[0]
                same_pref_nm = bool(e_pref_nm and e_pref_nm == c_pref_nm)
                is_national_hq = bool(eff_cpcode == "00" and _cname in _HQ_ORG_TO_PARTY and not e_pref_nm)
                if same_pref_nm or is_national_hq or epcode in ("00", "") or eff_cpcode in ("00", "") or epcode == eff_cpcode:
                    merges[eid] = (ceid, "pol_org_exact_reconcile")
                    exact_count += 1
                    continue
            else:
                matched = [c for c in cands if epcode not in ("00", "") and c[2] == epcode]
                if len(matched) == 1:
                    merges[eid] = (matched[0][0], "pol_org_exact_pref_reconcile")
                    exact_count += 1
                    continue
            # Do not fall through to fuzzy if exact candidates existed but were genuinely multi-pref ambiguous
            continue

        # (c) Guarded high-confidence fuzzy matching
        if len(nk) >= 8 and nk.endswith(_ORG_RECONCILE_SUFFIXES):
            pp_hit = next((pp for pp in _PARTY_RECONCILE_PREFIXES if nk.startswith(pp)), None)
            if pp_hit:
                e_pref_nm = _extract_pref47_name(nk)
                e_nums = _extract_ordinal_numbers(nk)
                e_hs = ("衆" in nk, "参" in nk)
                e_stem = _strip_party_and_suffix(nk, pp_hit)
                e_places = _extract_sub_places(e_stem, e_pref_nm)
                has_garbled_pref = (not e_pref_nm) and bool(
                    re.search(r"[\u4e00-\u9fff]{2,3}[県府]", nk[len(pp_hit) : len(pp_hit) + 6])
                )
                max_d = 2 if (has_garbled_pref and len(nk) >= 12) else 1

                f_cands: List[Tuple[int, str]] = []
                for ceid, _cname, eff_cpcode, cnk, c_pref_nm, c_nums, c_stem, c_places in by_party_prefix.get(pp_hit, ()):
                    if e_nums != c_nums or e_hs != ("衆" in cnk, "参" in cnk):
                        continue
                    d = _bounded_edit_distance(nk, cnk, max_dist=max_d)
                    if d == 0 or d > max_d:
                        continue
                    if e_pref_nm and c_pref_nm and e_pref_nm != c_pref_nm:
                        continue
                    if e_pref_nm and not c_pref_nm:
                        continue
                    if not e_pref_nm:
                        if epcode not in ("00", "") and eff_cpcode not in ("00", "") and epcode != eff_cpcode:
                            continue
                        if epcode in ("00", "") and eff_cpcode not in ("00", "") and eff_cpcode not in tx_prefs.get(eid, set()):
                            continue
                    if any((ch in e_stem) != (ch in c_stem) for ch in ("東", "西", "南", "北")):
                        continue
                    if not e_pref_nm and not c_pref_nm and len(e_stem) <= 1:
                        continue
                    diff_places = e_places - c_places
                    real_conflict = False
                    for p in diff_places:
                        if p in c_stem:
                            continue
                        p_base = re.sub(r"[市区町村]$", "", p)
                        if p_base and p_base in c_stem:
                            continue
                        if p in muni_full or (not p.endswith("郡") and p in muni_stems):
                            real_conflict = True
                            break
                    if real_conflict:
                        continue
                    f_cands.append((d, ceid))

                winner: Optional[str] = None
                if len(f_cands) == 1:
                    winner = f_cands[0][1]
                elif len(f_cands) > 1:
                    f_cands.sort(key=lambda x: x[0])
                    if f_cands[0][0] < f_cands[1][0]:
                        winner = f_cands[0][1]
                if winner:
                    merges[eid] = (winner, "pol_org_fuzzy_ocr_reconcile")
                    fuzzy_count += 1
                    continue

        # (d) Clean Japanese OCR whitespace on remaining unmerged counterparty names
        cleaned_disp = strip_japanese_ocr_spaces(raw_name)
        if cleaned_disp and cleaned_disp != raw_name:
            space_clean_updates.append((cleaned_disp, normalize_compact_text(cleaned_disp), now, eid))

    if space_clean_updates:
        conn.executemany(
            "UPDATE entities SET canonical_name = ?, entity_key = ?, updated_at = ? WHERE entity_id = ?",
            space_clean_updates,
        )

    # Load existing redirects so _resolve_root always follows chains to the terminal 1-hop root
    existing_redirs: Dict[str, str] = {
        str(r[0]): str(r[1])
        for r in conn.execute(
            "SELECT old_unique_entity_id, new_unique_entity_id FROM unique_entity_redirects"
        ).fetchall()
        if r[0] and r[1] and str(r[0]) != str(r[1])
    }

    # Resolve transitive merge chains so all clusters remain 1-hop
    def _resolve_root(eid: str) -> str:
        cur = eid
        seen: Set[str] = set()
        while cur not in seen:
            seen.add(cur)
            if cur in merges:
                nxt = merges[cur][0]
            elif cur in existing_redirs:
                nxt = existing_redirs[cur]
            else:
                break
            if nxt == cur or nxt in seen:
                break
            cur = nxt
        return cur

    # (e) Merge corporation-typed party HQ duplicates (e.g. 国民民主党 corp <-> 国民民主党本部 HQ)
    hq_exact_norm: Dict[str, str] = {}
    for ceid, (cname, cpcode) in canonical_orgs.items():
        if cpcode == "00" and cname in _HQ_ORG_TO_PARTY:
            cnk = build_political_org_reconcile_key(cname)
            if cnk:
                hq_exact_norm[cnk] = ceid
                if cnk.endswith("本部"):
                    hq_exact_norm.setdefault(cnk[:-2], ceid)
                elif cnk != "日本共産党中央委員会":
                    hq_exact_norm.setdefault(f"{cnk}本部", ceid)
    if hq_exact_norm:
        corp_hq_rows = conn.execute(
            "SELECT entity_id, canonical_name FROM entities WHERE entity_type = 'corporation' AND status = 'active'"
        ).fetchall()
        for c_eid_r, c_nm_r in corp_hq_rows:
            c_eid = str(c_eid_r)
            if c_eid in merges or c_eid in absorbed_eids or c_eid in canonical_orgs:
                continue
            cnk = build_political_org_reconcile_key(str(c_nm_r or ""))
            target_hq = hq_exact_norm.get(cnk)
            if target_hq and target_hq != c_eid:
                merges[c_eid] = (target_hq, "party_hq_corp_dedup")
                exact_count += 1

    if merges:
        resolved_merges = {src: (_resolve_root(dst), rsn) for src, (dst, rsn) in merges.items() if src != _resolve_root(dst)}
        # Ensure all root entity_ids have an initial cluster row
        root_rows = [(dst, dst, now) for dst, _ in resolved_merges.values()]
        conn.executemany(
            "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, 'initial', ?)",
            root_rows,
        )
        cluster_updates = [(dst, rsn, now, src) for src, (dst, rsn) in resolved_merges.items()]
        conn.executemany(
            "UPDATE entity_clusters SET unique_entity_id = ?, reason = ?, updated_at = ? WHERE entity_id = ?",
            cluster_updates,
        )
        # Also collapse any existing transitive pointers whose unique_entity_id was absorbed
        conn.executemany(
            "UPDATE entity_clusters SET unique_entity_id = ?, reason = ?, updated_at = ? WHERE unique_entity_id = ? AND entity_id != ?",
            [(dst, rsn, now, src, dst) for src, (dst, rsn) in resolved_merges.items()],
        )
        redir_rows = [(src, dst, rsn, now) for src, (dst, rsn) in resolved_merges.items()]
        conn.executemany(
            "INSERT OR REPLACE INTO unique_entity_redirects(old_unique_entity_id, new_unique_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
            redir_rows,
        )

    # Enforce strict 1-hop invariants across both tables (remove self-loops and flatten residual chains)
    for _ in range(4):
        c_del = conn.execute(
            "DELETE FROM unique_entity_redirects WHERE old_unique_entity_id = new_unique_entity_id"
        ).rowcount
        c_r = conn.execute(
            """
            UPDATE unique_entity_redirects
               SET new_unique_entity_id = (
                   SELECT r2.new_unique_entity_id
                     FROM unique_entity_redirects r2
                    WHERE r2.old_unique_entity_id = unique_entity_redirects.new_unique_entity_id
               ),
                   merged_at = ?
             WHERE EXISTS (
                   SELECT 1
                     FROM unique_entity_redirects r2
                    WHERE r2.old_unique_entity_id = unique_entity_redirects.new_unique_entity_id
                      AND r2.new_unique_entity_id != unique_entity_redirects.old_unique_entity_id
             )
            """,
            (now,),
        ).rowcount
        c_ec = conn.execute(
            """
            UPDATE entity_clusters
               SET unique_entity_id = (
                   SELECT r.new_unique_entity_id
                     FROM unique_entity_redirects r
                    WHERE r.old_unique_entity_id = entity_clusters.unique_entity_id
               ),
                   updated_at = ?
             WHERE EXISTS (
                   SELECT 1
                     FROM unique_entity_redirects r
                    WHERE r.old_unique_entity_id = entity_clusters.unique_entity_id
             )
            """,
            (now,),
        ).rowcount
        if (c_del or 0) == 0 and (c_r or 0) == 0 and (c_ec or 0) == 0:
            break

    return {
        "org_dedup_merged": dedup_count,
        "exact_merged": exact_count,
        "fuzzy_merged": fuzzy_count,
        "total_merged": dedup_count + exact_count + fuzzy_count,
        "spaces_cleaned": len(space_clean_updates),
    }


def _flatten_clusters_and_redirects(conn: sqlite3.Connection, now: str) -> None:
    """Enforce strict 1-hop invariants across unique_entity_redirects and entity_clusters."""
    for _ in range(4):
        c_del = conn.execute(
            "DELETE FROM unique_entity_redirects WHERE old_unique_entity_id = new_unique_entity_id"
        ).rowcount
        c_r = conn.execute(
            """
            UPDATE unique_entity_redirects
               SET new_unique_entity_id = (
                   SELECT r2.new_unique_entity_id
                     FROM unique_entity_redirects r2
                    WHERE r2.old_unique_entity_id = unique_entity_redirects.new_unique_entity_id
               ),
                   merged_at = ?
             WHERE EXISTS (
                   SELECT 1
                     FROM unique_entity_redirects r2
                    WHERE r2.old_unique_entity_id = unique_entity_redirects.new_unique_entity_id
                      AND r2.new_unique_entity_id != unique_entity_redirects.old_unique_entity_id
             )
            """,
            (now,),
        ).rowcount
        c_ec = conn.execute(
            """
            UPDATE entity_clusters
               SET unique_entity_id = (
                   SELECT r.new_unique_entity_id
                     FROM unique_entity_redirects r
                    WHERE r.old_unique_entity_id = entity_clusters.unique_entity_id
               ),
                   updated_at = ?
             WHERE EXISTS (
                   SELECT 1
                     FROM unique_entity_redirects r
                    WHERE r.old_unique_entity_id = entity_clusters.unique_entity_id
             )
            """,
            (now,),
        ).rowcount
        if (c_del or 0) == 0 and (c_r or 0) == 0 and (c_ec or 0) == 0:
            break


_DIET_OCCUPATION_KEYWORDS: Tuple[str, ...] = (
    "国会議員", "衆議院議員", "参議院議員", "衆議院", "参議院", "議員", "政治家", "大臣",
)


def reconcile_individual_politician_clusters(conn: sqlite3.Connection) -> Dict[str, int]:
    """Safely merge individual entities into unique Diet-member M-entities when occupation or prefecture matches."""
    init_cluster_schema(conn)
    now = _utc_now()
    pol_rows = conn.execute(
        "SELECT entity_id, name, pref_code FROM core_politicians WHERE entity_id IS NOT NULL AND entity_id != ''"
    ).fetchall()
    name_counts: Dict[str, int] = defaultdict(int)
    for _eid, pname, _pcode in pol_rows:
        nk = re.sub(r"[\s\u3000]+", "", str(pname or ""))
        if nk:
            name_counts[nk] += 1

    unique_pols: Dict[str, Tuple[str, str]] = {}
    for eid, pname, pcode in pol_rows:
        nk = re.sub(r"[\s\u3000]+", "", str(pname or ""))
        if nk and name_counts[nk] == 1:
            unique_pols[nk] = (str(eid), str(pcode or "00").zfill(2))

    if not unique_pols:
        return {"matched_by_occupation": 0, "matched_by_prefecture": 0, "total_merged": 0}

    cluster_map = {
        str(r[0]): str(r[1])
        for r in conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall()
    }
    indiv_rows = conn.execute(
        "SELECT entity_id, canonical_name, pref_code, occupation FROM entities WHERE entity_type = 'individual' AND status = 'active'"
    ).fetchall()

    matched_occ = 0
    matched_pref = 0
    merge_rows: List[Tuple[str, str, str]] = []
    for eid_r, cname_r, pc_r, occ_r in indiv_rows:
        eid = str(eid_r)
        if cluster_map.get(eid, eid) != eid:
            continue
        nk = re.sub(r"[\s\u3000]+", "", str(cname_r or ""))
        pol_hit = unique_pols.get(nk)
        if not pol_hit:
            continue
        pol_eid, pol_pc = pol_hit
        pol_root = cluster_map.get(pol_eid, pol_eid)
        if eid == pol_root:
            continue
        occ_s = str(occ_r or "")
        ipc = str(pc_r or "00").zfill(2)
        is_occ = any(kw in occ_s for kw in _DIET_OCCUPATION_KEYWORDS)
        is_pref = (len(nk) >= 3 and ipc != "00" and pol_pc != "00" and ipc == pol_pc)
        if is_occ:
            merge_rows.append((pol_root, eid, "individual_politician_occ_reconcile"))
            matched_occ += 1
        elif is_pref:
            merge_rows.append((pol_root, eid, "individual_politician_pref_reconcile"))
            matched_pref += 1

    if merge_rows:
        conn.executemany(
            "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, 'initial', ?)",
            [(dst, dst, now) for dst, _, _ in merge_rows],
        )
        conn.executemany(
            "UPDATE entity_clusters SET unique_entity_id = ?, reason = ?, updated_at = ? WHERE entity_id = ?",
            [(dst, rsn, now, src) for dst, src, rsn in merge_rows],
        )
        conn.executemany(
            "UPDATE entity_clusters SET unique_entity_id = ?, reason = ?, updated_at = ? WHERE unique_entity_id = ? AND entity_id != ?",
            [(dst, rsn, now, src, dst) for dst, src, rsn in merge_rows],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO unique_entity_redirects(old_unique_entity_id, new_unique_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
            [(src, dst, rsn, now) for dst, src, rsn in merge_rows],
        )
        _flatten_clusters_and_redirects(conn, now)

    return {
        "matched_by_occupation": matched_occ,
        "matched_by_prefecture": matched_pref,
        "total_merged": len(merge_rows),
    }


def add_counterparty_party_links(
    conn: sqlite3.Connection,
    party_eid_by_name: Dict[str, str],
) -> int:
    """Populate core_org_party_links for active counterparty orgs matching PARTY_MATCH_RULES."""
    existing_orgs = {
        str(r[0]) for r in conn.execute("SELECT org_entity_id FROM core_org_party_links").fetchall()
    }
    rows = conn.execute(
        """
        SELECT e.entity_id, e.canonical_name
          FROM entities e
          JOIN entity_clusters ec ON ec.entity_id = e.entity_id
         WHERE e.status = 'active'
           AND ec.unique_entity_id = e.entity_id
           AND e.entity_type IN ('political_org', 'unidentified_corp', 'corporation')
        """
    ).fetchall()
    inserts: List[Tuple[str, str, int, str, float, str, int]] = []
    for eid_r, cname_r in rows:
        eid = str(eid_r)
        if eid in existing_orgs:
            continue
        pname, kw = pfdb.infer_party_from_text(str(cname_r or ""))
        if not pname or pname not in party_eid_by_name:
            continue
        inserts.append((eid, party_eid_by_name[pname], 0, "counterparty_name_rule", 0.90, kw, 0))
    if inserts:
        conn.executemany(
            """
            INSERT OR IGNORE INTO core_org_party_links(
                org_entity_id, party_entity_id, is_headquarters, link_source, confidence, matched_rule, is_verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            inserts,
        )
    return len(inserts)


# Official national headquarters org names (pref_code='00') per party short name
_HQ_ORG_TO_PARTY: Dict[str, str] = {
    "自由民主党本部": "自民",
    "立憲民主党": "立憲",
    "公明党": "公明",
    "日本共産党中央委員会": "共産",
    "日本共産党": "共産",
    "日本維新の会": "維新",
    "国民民主党": "国民",
    "参政党": "参政",
    "れいわ新選組": "いのち",
    "いのちの党": "いのち",
    "社会民主党": "社民",
    "社会民主党全国連合": "社民",
    "日本保守党": "保守",
    "チームみらい": "みらい",
    "中道改革連合": "中道",
    "民主改革の会": "民主改革の会",
}

_CORP_NAME_HINT_RE = re.compile(
    r"(?:株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|公益社団法人|一般財団法人|公益財団法人|"
    r"医療法人|社会福祉法人|学校法人|宗教法人|NPO法人|特定非営利活動法人|協同組合|農業協同組合|労働組合|"
    r"監査法人|税理士法人|弁護士法人|法律事務所|会計事務所|司法書士事務所|行政書士事務所|"
    r"選挙事務所|後援会|支部|委員会|協議会|連合会|協会|連盟|財団|社団|学会|銀行|信用金庫|"
    r"新聞社|出版社|放送局|テレビ|ホテル|百貨店|商店|商会|堂|社|組|会)$"
    r"|(?:（株）|\(株\)|（有）|\(有\)|（同）|\(同\)|（一社）|（公社）|（一財）|（公財）)"
)
_GENERIC_UNKNOWN_NAMES = frozenset({"", "-", "―", "ー", "不明", "なし", "無し", "未記載", "計", "計 の 計", "合計", "小計"})
_DITTO_ONLY_TOKENS = frozenset({
    "〃", '"', "”", "“", "″", "′", "'", "''", "’", "‘", "〝", "〞",
    "!!", "!", "同上", "上同", "同上通り", "同上上同一", "同左", "一一", "〃11",
})
_SUBTOTAL_OR_SHEET_NOISE_RE = re.compile(
    r"^(?:小言十|合合計|計合計|このいな|この[頁項]の.*|の頁の小.*|別紙明細書?|別紙.*|明細別紙|"
    r"\(?計\)?|\(?内訳\)?|政党交付金|政党支部交付金.*|"
    r"そ(?:の)?他.*(?:寄|害)附.*|この\([A-Za-z0-9]+\)|"
    r"1?[丁行]番[号方].*|\(\d+\)\(\d+\)|"
    r"[\d,\.\-ー―\s/]+(?:円)?|"
    r"(?:\d{1,2}\s+){3,}\d{1,2}.*|"
    r"[\d\$\s\.,\-+*/=・]+|[A-Za-z0-9]{1,2}|[一二三四五六七八九十]{1}|一一+)$"
)
_PURE_NUM_DATE_YEN_RE = re.compile(r"^[\d,\.\-ー―\s/]+(?:円)?$")
_SEQUENTIAL_ROW_NUMS_RE = re.compile(r"^(?:\d{1,2}\s+){3,}\d{1,2}")
_ASCII_STUTTER_GIBBERISH_RE = re.compile(r"^[A-Z]{15,}$")
_DIGIT_ASCII_GIBBERISH_RE = re.compile(r"^\d+\.\d+.*[A-Za-z]{4,}")
_SHORT_LOWER_GIBBERISH_RE = re.compile(r"^(?:[a-z]{1,2}\s+){1,2}[a-z]{1,2}$")


def _strip_attached_ditto_noise(name: str) -> str:
    """Strip attached leading/trailing ditto artifacts while preserving short real names."""
    s = unicodedata.normalize("NFKC", name or "").strip()
    if not s:
        return ""
    # Strip leading ditto with closing delimiter before a real name (e.g. '上同 }小野' -> '小野')
    s = re.sub(r"^(?:上同|同上)\s*[}\]」)）]\s*(?=\S)", "", s).strip()
    # Strip repeated trailing ditto suffixes only when a real prefix (>= 2 chars) exists
    m_rep = re.match(r"^(.{2,}?)(?:上同|同上){2,}.*$", s)
    if m_rep:
        cand = m_rep.group(1).strip()
        if len(re.sub(r"[\s\u3000]+", "", cand)) >= 2:
            s = cand
    # Strip single trailing ditto suffix only when preceded by >= 3 chars (keeps '野上同')
    m_one = re.match(r"^(.{3,}?)(?:上同|同上)$", s)
    if m_one:
        cand = m_one.group(1).strip()
        if len(re.sub(r"[\s\u3000]+", "", cand)) >= 3 and not _is_ditto_token(cand):
            s = cand
    return s


def _norm_ditto_addr_key(addr: str) -> str:
    return re.sub(r"[\s\u3000\-－ー]+", "", unicodedata.normalize("NFKC", addr or ""))


def _is_ditto_token(name: str) -> bool:
    comp = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", name or ""))
    if not comp:
        return False
    if comp in _DITTO_ONLY_TOKENS:
        return True
    if comp in ("(同上)", "(上同)", "(同左)"):
        return True
    if re.fullmatch(r"[〃\"””“″′'’‘〝〞,、・!\?\.]+", comp):
        return True
    # OCR-garbled ditto-only strings containing 同上/上同/同左 (e.g. '同上上', '同上1', '同上 口', '同上 198 上同 10 同')
    if "同上" in comp or "上同" in comp or "同左" in comp:
        rem = re.sub(r"[同上左向通り同一口江〃\"””“″′'’‘〝〞()（）\[\]\d,、・!\?\.]+", "", comp)
        if not rem:
            return True
    # Mixed ditto + digits + short OCR latin junk (e.g. "(1911) 〃 it t 〃 〃 bt t 〃 〃 〃 19.00", "〃 11")
    if ("〃" in comp or '"' in comp or "”" in comp or "“" in comp) and not re.search(r"[\u4e00-\u9fff\u3040-\u30ff]{2}", comp):
        rem = re.sub(r"[〃\"””“″′'’‘〝〞,、・!\?\.\(\)\dA-Za-z]", "", comp)
        if not rem:
            return True
    return False


def _is_subtotal_leak_name(name: str) -> bool:
    comp = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", name or ""))
    if not comp:
        return False
    return bool(
        comp in (
            "小言十", "合合計", "計合計", "このいな", "小計", "合計", "総計", "計",
            "(計)", "この小計", "この頁の小計", "内訳", "(内訳)", "政党交付金",
        )
        or comp.startswith(("この頁の", "この頁小", "の頁の小", "この項の小", "政党支部交付金"))
        or re.fullmatch(r"そ(?:の)?他.*(?:寄|害)附.*", comp)
        or re.fullmatch(r"この\([A-Za-z0-9]+\)", comp)
        or re.fullmatch(r"1?[丁行]番[号方].*", comp)
        or re.fullmatch(r"\(\d+\)\(\d+\)", comp)
    )


def _is_non_entity_reference_name(name: str) -> bool:
    raw_norm = unicodedata.normalize("NFKC", name or "").strip()
    comp = re.sub(r"[\s\u3000]+", "", raw_norm)
    if not comp:
        return True
    if comp in ("別紙明細書", "別紙明細", "別紙", "明細別紙") or comp.startswith("別紙"):
        return True
    if len(comp) <= 2 and not re.search(r"[\u4e00-\u9fff]{2}", comp):
        return True
    if _PURE_NUM_DATE_YEN_RE.match(raw_norm) or _SEQUENTIAL_ROW_NUMS_RE.match(raw_norm):
        return True
    if _SHORT_LOWER_GIBBERISH_RE.match(raw_norm) or _DIGIT_ASCII_GIBBERISH_RE.match(comp):
        return True
    if _ASCII_STUTTER_GIBBERISH_RE.match(comp):
        vowels = sum(1 for ch in comp if ch in "AEIOU")
        if vowels / len(comp) < 0.25:
            return True
    return bool(_SUBTOTAL_OR_SHEET_NOISE_RE.match(comp))


class _AbrCacheOnlyResolver:
    """Offline AddressResolverProtocol backed strictly by abr_geocode_cache.db (no rule-based guessing)."""

    def __init__(self, cache_db_path: Optional[str] = DEFAULT_ABR_CACHE_DB) -> None:
        self._conn: Optional[sqlite3.Connection] = None
        self._mem: Dict[str, ParsedAddressParts] = {}
        if cache_db_path and os.path.exists(cache_db_path):
            self._conn = sqlite3.connect(f"file:{cache_db_path}?mode=ro", uri=True, timeout=30.0)
            self._conn.execute("PRAGMA cache_size = -65536")

    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        s = (compact_addr or "").strip()
        if not s:
            return ParsedAddressParts("", "", "", "")
        if s in self._mem:
            return self._mem[s]
        parts = ParsedAddressParts("", "", "", s)
        if self._conn is not None:
            row = self._conn.execute("SELECT result_json FROM abr_cache_v2 WHERE input_key = ?", (s,)).fetchone()
            if row and row[0]:
                abr_res = parse_abr_json_payload(row[0])
                if abr_res is not None and _has_admin_anchor_in_input(s, abr_res):
                    parts = abr_res.to_parsed_parts()
        self._mem[s] = parts
        return parts

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class _EntityIndex:
    """In-memory lookup cache over active `entities` to avoid N+1 SQLite queries during Core ETL."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.pol_orgs: Dict[Tuple[str, str], str] = {}
        self.corps: Dict[Tuple[str, str], str] = {}
        self.indiv_priv: Dict[Tuple[str, str], str] = {}
        self.indiv_pub: Dict[Tuple[str, str, str], str] = {}
        self.known_eids: Set[str] = set()

        has_priv = pfdb._has_column(conn, "entities", "private_address_key")
        priv_sel = "COALESCE(private_address_key, '')" if has_priv else "''"
        rows = conn.execute(
            f"""
            SELECT entity_id, entity_type, entity_key, prefecture, pref_code, occupation, {priv_sel} AS pkey
              FROM entities
             WHERE status = 'active'
            """
        ).fetchall()
        for eid, etype, ekey, pref, pcode, occ, pkey in rows:
            s_eid = str(eid)
            self.known_eids.add(s_eid)
            if etype == "political_org":
                self.pol_orgs.setdefault((str(ekey or ""), str(pcode or "00")), s_eid)
            elif etype in ("corporation", "unidentified_corp"):
                self.corps.setdefault((str(ekey or ""), str(pref or "")), s_eid)
            elif etype == "individual":
                if pkey:
                    self.indiv_priv.setdefault((str(ekey or ""), str(pkey)), s_eid)
                self.indiv_pub.setdefault((str(ekey or ""), str(pref or ""), str(occ or "")), s_eid)

    def ensure_counterparty(
        self,
        *,
        raw_eid: str,
        alias_map: Dict[str, str],
        entity_type_hint: str,
        name: str,
        prefecture: str,
        address: str,
        occupation: str,
        pref_code: str = "00",
    ) -> str:
        """Return a valid 13-char entity_id, allocating one into entities/entity_clusters if absent."""
        cand = _resolve_entity_id_cached(raw_eid, alias_map) if raw_eid else ""
        if cand and is_valid_entity_id(cand) and cand in self.known_eids:
            return cand

        cl = _clean_name_cached(name)
        canon = (cl.cleaned_text or name or "").strip()
        ekey = (cl.entity_key or re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", canon))).strip()
        if not ekey:
            ekey = canon

        addr_key = ""
        if address and entity_type_hint == "individual":
            cl_a = _clean_name_cached(address)
            addr_key = cl_a.entity_key or re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", address))

        if entity_type_hint == "political_org":
            hit = self.pol_orgs.get((ekey, pref_code or "00")) or self.pol_orgs.get((ekey, "00"))
            if hit:
                return hit
            eid = register_or_get_entity(
                self.conn,
                entity_type="political_org",
                canonical_name=canon,
                entity_key=ekey,
                prefecture=prefecture,
                pref_code=pref_code or "00",
                resolver=None,
                is_private=True,
            )
            self.known_eids.add(eid)
            self.pol_orgs.setdefault((ekey, pref_code or "00"), eid)
            return eid

        if entity_type_hint in ("corporation", "unidentified_corp"):
            hit = self.corps.get((ekey, prefecture or ""))
            if hit:
                return hit
            eid = register_or_get_entity(
                self.conn,
                entity_type="corporation",
                canonical_name=canon,
                entity_key=ekey,
                prefecture=prefecture or "",
                pref_code=pref_code or "00",
                resolver=None,
                is_private=True,
            )
            self.known_eids.add(eid)
            self.corps.setdefault((ekey, prefecture or ""), eid)
            return eid

        # individual
        if addr_key and (ekey, addr_key) in self.indiv_priv:
            return self.indiv_priv[(ekey, addr_key)]
        if not addr_key and (ekey, prefecture or "", occupation or "") in self.indiv_pub:
            return self.indiv_pub[(ekey, prefecture or "", occupation or "")]

        eid = register_or_get_entity(
            self.conn,
            entity_type="individual",
            canonical_name=canon,
            entity_key=ekey,
            prefecture=prefecture or "",
            address=address or "",
            address_key=addr_key,
            occupation=occupation or "",
            pref_code=pref_code or "00",
            resolver=None,
            is_private=True,
        )
        self.known_eids.add(eid)
        if addr_key:
            self.indiv_priv.setdefault((ekey, addr_key), eid)
        self.indiv_pub.setdefault((ekey, prefecture or "", occupation or ""), eid)
        return eid


def _is_generic_unknown_name(name: str) -> bool:
    s = re.sub(r"[\s　]+", " ", unicodedata.normalize("NFKC", str(name or "")).strip())
    if not s or s in _GENERIC_UNKNOWN_NAMES:
        return True
    comp = s.replace(" ", "")
    if comp in ("計の計", "この頁の小計", "小計", "合計", "総計", "その他の経費", "その他の支出"):
        return True
    return False


def _infer_counterparty_entity_class(category_label: str, name: str) -> str:
    if category_label == "政治団体":
        return "political_org"
    if "法人" in category_label:
        return "unidentified_corp"
    if category_label == "個人":
        # Guard against obvious orgs mislabeled as 個人
        if _CORP_NAME_HINT_RE.search(name):
            return "unidentified_corp"
        return "individual"
    if _CORP_NAME_HINT_RE.search(name):
        return "unidentified_corp"
    cl = _clean_name_cached(name)
    if cl.extra.get("entity_kind") in ("corporation", "political_org"):
        return "political_org" if cl.extra.get("entity_kind") == "political_org" else "unidentified_corp"
    return "individual"


def _sync_core_prefectures(conn: sqlite3.Connection) -> int:
    conn.executemany(
        "INSERT OR REPLACE INTO core_prefectures(pref_code, pref_name, region) VALUES (?, ?, ?)",
        pfdb.PREFECTURES,
    )
    return len(pfdb.PREFECTURES)


def _sync_core_source_urls(conn: sqlite3.Connection, pages_csv_path: Optional[str]) -> int:
    if pages_csv_path is None:
        return 0
    if not os.path.exists(pages_csv_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required pages CSV not found: {pages_csv_path}")
    rows_to_upsert: List[Tuple[str, str, str, str, str, str, str]] = []
    with open(pages_csv_path, "r", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            pref_code = pfdb._resolve_pref_code(r.get("都道府県"))
            url = (r.get("URL") or "").strip()
            if not pref_code or not url:
                continue
            raw_fy = (r.get("年度") or "").strip()
            try:
                fy = keys.fiscal_year_code(raw_fy) if raw_fy else "R7"
            except ValueError:
                fy = pfdb._normalize_fiscal_year(raw_fy, default="R7")
            rows_to_upsert.append(
                (
                    pref_code,
                    fy,
                    (r.get("区分") or "").strip(),
                    "published",
                    (r.get("遷移ルール") or "").strip(),
                    url,
                    (r.get("備考") or "").strip(),
                )
            )
    if rows_to_upsert:
        conn.executemany(
            """
            INSERT INTO core_source_urls(pref_code, fiscal_year, category, status, page_type, target_url, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(pref_code, fiscal_year, target_url) DO UPDATE SET
                category = excluded.category,
                status = excluded.status,
                page_type = excluded.page_type,
                notes = excluded.notes,
                updated_at = CURRENT_TIMESTAMP
            """,
            rows_to_upsert,
        )
    return len(rows_to_upsert)


def _sync_core_politicians(conn: sqlite3.Connection, data_js_path: Optional[str] = None) -> int:
    if data_js_path is not None:
        if not data_js_path or not os.path.exists(data_js_path):
            raise FileNotFoundError(f"[FAIL-FAST] Required data.js not found: {data_js_path}")
        with open(data_js_path, "r", encoding="utf-8") as f:
            raw = f.read()
        m = re.search(r"window\.DIET_DATA\s*=\s*(\{.*\})\s*;?\s*$", raw, re.DOTALL)
        if not m:
            raise ValueError(f"data.js から window.DIET_DATA を抽出できません: {data_js_path}")
        payload = json.loads(m.group(1))
    else:
        payload = load_diet_members_from_db(conn)
    members = payload.get("members") or []
    if data_js_path is None and not members:
        raise RuntimeError("[FAIL-FAST] base_diet_members is empty in base.db; run scraper.py or import first.")

    existing_by_dmid = {
        str(r[0]): str(r[1])
        for r in conn.execute("SELECT diet_member_id, entity_id FROM core_politicians").fetchall()
    }
    rows_to_upsert = []
    for mem in members:
        member_id = str(mem.get("id") or "").strip()
        name = re.sub(r"\s+", " ", (mem.get("name") or "").strip())
        if not member_id or not name:
            continue
        house = (mem.get("house") or "").strip()
        office_type = f"{house}議員" if house in ("衆議院", "参議院") else house
        pref_code = pfdb._resolve_pref_code(mem.get("birthplace"), default="00") or "00"
        eid = existing_by_dmid.get(member_id)
        if not eid:
            cl = _clean_name_cached(name)
            eid = register_or_get_entity(
                conn,
                entity_type="politician",
                canonical_name=cl.cleaned_text or name,
                entity_key=cl.entity_key or name.replace(" ", ""),
                diet_member_id=member_id,
                pref_code=pref_code,
                is_private=True,
            )
        rows_to_upsert.append(
            (
                eid,
                member_id,
                name,
                (mem.get("furigana") or "").strip(),
                office_type,
                house,
                "",
                (mem.get("party") or "").strip(),
                pref_code,
                mem.get("elections"),
                (mem.get("gender") or "").strip(),
                (mem.get("profile_url") or "").strip(),
            )
        )
    if rows_to_upsert:
        conn.executemany(
            """
            INSERT INTO core_politicians(
                entity_id, diet_member_id, name, furigana, office_type, house,
                constituency, party, pref_code, elections, gender, profile_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(diet_member_id) DO UPDATE SET
                name = excluded.name,
                furigana = excluded.furigana,
                office_type = excluded.office_type,
                house = excluded.house,
                party = excluded.party,
                pref_code = excluded.pref_code,
                elections = excluded.elections,
                gender = excluded.gender,
                profile_url = excluded.profile_url
            """,
            rows_to_upsert,
        )
    return len(rows_to_upsert)


def _sync_core_parties(conn: sqlite3.Connection) -> Dict[str, str]:
    party_defs: Dict[str, Tuple[str, str]] = {}
    for pname, off_name, color_hex in pfdb.PARTIES:
        party_defs[pname] = (off_name, color_hex)
    for (p_pol,) in conn.execute("SELECT DISTINCT party FROM core_politicians WHERE COALESCE(party, '') != ''").fetchall():
        p_str = str(p_pol).strip()
        if p_str and p_str not in party_defs:
            party_defs[p_str] = (p_str, "")

    party_eid_by_name: Dict[str, str] = {}
    rows_to_upsert = []
    for pname, (off_name, color_hex) in party_defs.items():
        eid = register_party_entity(conn, pname, off_name, is_private=True)
        party_eid_by_name[pname] = eid
        rows_to_upsert.append((eid, pname, off_name, color_hex))

    if rows_to_upsert:
        conn.executemany(
            """
            INSERT INTO core_parties(entity_id, party_name, official_name, color_hex)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(party_name) DO UPDATE SET
                official_name = CASE WHEN excluded.official_name != '' THEN excluded.official_name ELSE core_parties.official_name END,
                color_hex = CASE WHEN excluded.color_hex != '' THEN excluded.color_hex ELSE core_parties.color_hex END
            """,
            rows_to_upsert,
        )
    return party_eid_by_name


def _build_core_politician_lookup(
    conn: sqlite3.Connection,
    member_db_path: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, int], Dict[str, Tuple[int, str]], List[Tuple[str, int, str]], Dict[int, Dict[str, Any]], Dict[int, str]]:
    """Build compatible politician lookup structures keyed by synthetic integer pid mapped to politician entity_id."""
    if member_db_path is not None:
        if not member_db_path or not os.path.exists(member_db_path):
            raise FileNotFoundError(f"[FAIL-FAST] Required member_name_db.json not found: {member_db_path}")
        db_obj = mndb.load_member_name_db(member_db_path)
        if not isinstance(db_obj, dict):
            raise RuntimeError(f"[FAIL-FAST] Failed to load valid member_name_db.json object: {member_db_path}")
    else:
        db_obj = build_member_name_db_dict_from_db(conn)

    by_dmid: Dict[str, int] = {}
    by_compact_name: Dict[str, Tuple[int, str]] = {}
    kanji_keys: List[Tuple[str, int, str]] = []
    seen_key_pid: Set[Tuple[str, int]] = set()
    politician_meta: Dict[int, Dict[str, Any]] = {}
    pid_to_entity_id: Dict[int, str] = {}

    for idx, r in enumerate(
        conn.execute(
            "SELECT entity_id, diet_member_id, name, furigana, house, party, pref_code FROM core_politicians ORDER BY diet_member_id"
        ).fetchall(),
        start=1,
    ):
        eid, dmid, raw_name, raw_furi, house, party, pcode = [str(x or "") for x in r]
        pid_to_entity_id[idx] = eid
        if dmid:
            by_dmid[dmid] = idx
        cname = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", raw_name))
        if cname:
            by_compact_name[cname] = (idx, raw_name)
            if re.search(r"[\u4e00-\u9fff]", cname) and (cname, idx) not in seen_key_pid:
                kanji_keys.append((cname, idx, house))
                seen_key_pid.add((cname, idx))

        nm = unicodedata.normalize("NFKC", raw_name).strip()
        furi = unicodedata.normalize("NFKC", raw_furi).strip()
        nm_parts = nm.split()
        furi_parts = furi.split()
        norm_nm = _norm_person_key(nm)
        aliases = {a for a in (cname, norm_nm) if a}
        aliases_norm = {_norm_person_key(a) for a in aliases if a}
        politician_meta[idx] = {
            "pid": idx,
            "dmid": dmid,
            "name": nm,
            "furigana": furi,
            "house": house,
            "party": party,
            "pref_code": pcode,
            "surname": nm_parts[0] if nm_parts else "",
            "given": nm_parts[1] if len(nm_parts) >= 2 else "",
            "furi_full": "".join(furi_parts),
            "furi_surname": furi_parts[0] if furi_parts else "",
            "furi_given": furi_parts[1] if len(furi_parts) >= 2 else "",
            "aliases": aliases,
            "aliases_norm": {an for an in aliases_norm if an},
        }

    for key, entry in (db_obj.get("lookup_index") or {}).items():
        if "|" in key or entry.get("ambiguous"):
            continue
        if str(entry.get("match_type") or "") == "furigana":
            continue
        pid = by_dmid.get(str(entry.get("id") or ""))
        if pid is None:
            continue
        comp_k = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", key))
        if comp_k and re.search(r"[\u4e00-\u9fff]", comp_k) and (comp_k, pid) not in seen_key_pid:
            kanji_keys.append((comp_k, pid, str(entry.get("house") or "")))
            seen_key_pid.add((comp_k, pid))
        if pid in politician_meta:
            nk = _norm_person_key(key)
            if comp_k:
                politician_meta[pid]["aliases"].add(comp_k)
            if nk:
                politician_meta[pid]["aliases"].add(nk)
                politician_meta[pid]["aliases_norm"].add(nk)

    return db_obj, by_dmid, by_compact_name, kanji_keys, politician_meta, pid_to_entity_id


def _load_pref_hint_lookup() -> Dict[str, str]:
    return {code: name for code, name, _ in pfdb.PREFECTURES if code != "00"}


def build_core(
    conn: sqlite3.Connection,
    *,
    fiscal_years: Sequence[str] = ("R7",),
    data_js_path: Optional[str] = None,
    pages_csv_path: Optional[str] = pfdb.DEFAULT_PAGES_CSV,
    member_db_path: Optional[str] = None,
    overrides_dir: Optional[str] = None,
    address_resolver: Optional[Any] = None,
    abr_cache_db_path: Optional[str] = DEFAULT_ABR_CACHE_DB,
    require_complete_parts: bool = True,
    progress_every: int = 1000,
) -> Dict[str, Any]:
    """Build or refresh SSoT core_* tables directly inside base.db (R7-only, single transaction)."""
    t0 = time.perf_counter()
    norm_fys = tuple(keys.fiscal_year_code(y) for y in fiscal_years)
    if not norm_fys:
        raise ValueError("fiscal_years must not be empty")

    if data_js_path is not None and not os.path.exists(data_js_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required data.js not found: {data_js_path}")
    if pages_csv_path is not None and not os.path.exists(pages_csv_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required pages CSV not found: {pages_csv_path}")
    if member_db_path is not None and not os.path.exists(member_db_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required member_name_db.json not found: {member_db_path}")
    if data_js_path is None and count_diet_members(conn) == 0:
        raise RuntimeError("[FAIL-FAST] base_diet_members is empty in base.db; run scraper.py or import first.")

    cache_resolver = _AbrCacheOnlyResolver(abr_cache_db_path) if address_resolver is None else None
    active_addr_resolver = address_resolver if address_resolver is not None else cache_resolver
    old_row_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA cache_size = -131072")
    conn.execute("PRAGMA temp_store = MEMORY")

    stats: Dict[str, Any] = {
        "fiscal_years": list(norm_fys),
        "reports_synced": 0,
        "skipped_inactive": 0,
        "skipped_incomplete": 0,
        "missing_source_url": 0,
        "overrides_applied": 0,
        "donor_overrides_applied": 0,
        "organizations": 0,
        "politicians": 0,
        "parties": 0,
        "politician_links": 0,
        "party_links": 0,
        "hq_links": 0,
        "income_lines": 0,
        "expense_lines": 0,
        "expense_other_aggregates": 0,
        "counterparty_entities_allocated": 0,
        "synthetic_unknown_aggregates": 0,
        "impossible_detail_lines_skipped": 0,
    }

    try:
        from .base_db import lookup_download_list_url
        from .mic_registry import load_mic_registry

        mic_registry = load_mic_registry()
        seijishikin_overrides_map = _load_seijishikin_overrides_map(overrides_dir)
        donor_override_resolver = dnn.DonorDictionaryResolver(
            org_dict={},
            alias_dict=dnn.load_donor_aliases(),
            overrides=dnn.load_donor_overrides(),
        )
        pref_name_by_code = _load_pref_hint_lookup()

        def _run_in_tx() -> None:
            init_core_schema(conn)
            sync_clusters_from_entities(conn)
            pre_entity_count = int(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0])

            _sync_core_prefectures(conn)
            _sync_core_source_urls(conn, pages_csv_path)
            stats["politicians"] = _sync_core_politicians(conn, data_js_path)
            party_eid_by_name = _sync_core_parties(conn)
            stats["parties"] = len(party_eid_by_name)

            # Ensure clusters exist for newly added politicians / parties
            sync_clusters_from_entities(conn)

            # Purge core_* rows for non-target fiscal years (drops R6 cleanly) & target years before rebuild
            # Drop secondary indexes inside the transaction (using execute, never executescript) for bulk rebuild speed
            for idx_name in CORE_INDEX_NAMES:
                conn.execute(f"DROP INDEX IF EXISTS {idx_name}")
            ph_fy = ",".join("?" for _ in norm_fys)
            conn.execute("DELETE FROM core_inter_org_reconciliation")
            conn.execute("DELETE FROM core_income_lines")
            conn.execute("DELETE FROM core_expense_lines")
            conn.execute("DELETE FROM core_org_politician_links")
            conn.execute("DELETE FROM core_org_party_links")
            conn.execute("DELETE FROM core_reports")
            conn.execute("DELETE FROM core_organizations")

            member_db, by_dmid, by_compact_name, kanji_keys, pol_meta, pid_to_eid = _build_core_politician_lookup(
                conn, member_db_path=member_db_path
            )
            norm_to_pid: Dict[str, int] = {}
            for pid_k, pinfo in pol_meta.items():
                for nk in pinfo.get("aliases_norm") or ():
                    if nk and nk not in norm_to_pid:
                        norm_to_pid[nk] = pid_k
            kanji_keys_norm = [(_norm_person_key(kn), kp, kh) for kn, kp, kh in kanji_keys]
            exact_norm_names = set(norm_to_pid.keys())
            if len(pol_meta) >= 50:
                index_meta_by_pdf, non_incumbent_names = _load_soumu_index_meta_lookup(
                    member_db, by_dmid, exact_norm_names
                )
            else:
                index_meta_by_pdf, non_incumbent_names = {}, set()

            alias_cache = _load_entity_alias_cache(conn)
            entity_idx = _EntityIndex(conn)

            # Bulk-load L0/L1 tables into memory dicts keyed by report_uid
            base_summaries = [dict(r) for r in conn.execute("SELECT * FROM v_base_report_summary ORDER BY report_uid").fetchall()]
            cover_by_uid = {int(r["report_uid"]): dict(r) for r in conn.execute("SELECT * FROM form_01_cover").fetchall()}
            f02_breakdown_by_uid = {
                int(r["report_uid"]): dict(r)
                for r in conn.execute(
                    """
                    SELECT report_uid, dues_amount, donation_individual, donation_corp,
                           donation_political_org, donation_anonymous, business_income_total,
                           loan_income_total, grant_income_total, other_income_total
                    FROM form_02_summary
                    """
                ).fetchall()
            }
            pf_by_uid: Dict[int, List[Dict[str, str]]] = defaultdict(list)
            for r_pf in conn.execute(
                "SELECT report_uid, file_id, file_path, source_pdf_url FROM pdf_files ORDER BY report_uid ASC, part_no ASC, file_id ASC"
            ).fetchall():
                pf_by_uid[int(r_pf["report_uid"])].append(
                    {
                        "file_id": int(r_pf["file_id"]),
                        "file_path": str(r_pf["file_path"] or ""),
                        "source_pdf_url": str(r_pf["source_pdf_url"] or ""),
                    }
                )

            def _group_by_uid(sql: str) -> Dict[int, List[Dict[str, Any]]]:
                grp: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
                for row in conn.execute(sql).fetchall():
                    d = dict(row)
                    grp[int(d["report_uid"])].append(d)
                return grp

            f07_by_uid = _group_by_uid(
                "SELECT * FROM form_07_donations WHERE row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f05_by_uid = _group_by_uid(
                "SELECT * FROM form_05_grant_income WHERE row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f11_by_uid = _group_by_uid(
                "SELECT * FROM form_11_party_payments WHERE row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f12_by_uid = _group_by_uid(
                "SELECT * FROM form_12_party_mediation WHERE row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f14_by_uid = _group_by_uid(
                "SELECT * FROM form_14_ordinary_expenses WHERE row_kind IN ('detail', 'other_aggregate') AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f15_by_uid = _group_by_uid(
                "SELECT * FROM form_15_political_expenses WHERE row_kind IN ('detail', 'other_aggregate') AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )
            f16_by_uid = _group_by_uid(
                "SELECT * FROM form_16_grants_detail WHERE row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY report_uid, page_no, row_index, id"
            )

            org_map: Dict[str, Tuple[str, str, str, str, str, str, str, str, str]] = {}
            org_eid_by_name_pref: Dict[Tuple[str, str], str] = {}
            org_eid_by_name_key: Dict[str, str] = {}
            org_eids_active: Set[str] = set()
            pending_org_merges: Dict[str, Tuple[str, str]] = {}
            pol_link_rows: Dict[Tuple[str, str, str], Tuple[Any, ...]] = {}
            party_link_rows: Dict[Tuple[str, str], Tuple[Any, ...]] = {}
            eligible_items: List[Tuple[int, Dict[str, Any], str, str, str, str, str, str, str]] = []

            for sr in base_summaries:
                uid = int(sr["report_uid"])
                raw_fy = str(sr.get("fiscal_year") or "R7")
                try:
                    norm_fy = keys.fiscal_year_code(raw_fy)
                except ValueError:
                    norm_fy = pfdb._normalize_fiscal_year(raw_fy, default="R7")
                if norm_fy not in norm_fys:
                    continue
                if int(sr.get("is_active") or 0) != 1:
                    stats["skipped_inactive"] += 1
                    continue

                part_cnt = int(sr.get("part_count") or 0)
                exp_parts = int(sr.get("expected_parts") or 1)
                pending_cnt = int(sr.get("pending_page_count") or 0)
                if require_complete_parts and (part_cnt < exp_parts or pending_cnt > 0):
                    stats["skipped_incomplete"] += 1
                    continue

                cov = cover_by_uid.get(uid)
                raw_org_cand = (
                    (cov.get("org_name_raw") if (cov and part_cnt <= 1 and exp_parts <= 1) else None)
                    or sr.get("org_name_listed")
                    or (cov.get("org_name_raw") if cov else None)
                    or ""
                )
                org_name = _clean_listed_org_name(raw_org_cand)
                if not org_name:
                    continue
                pref_code = str(sr.get("pref_code") or "00").zfill(2)

                pf_list = pf_by_uid.get(uid) or []
                rep_pf = pf_list[0] if pf_list else None
                local_pdf = str(rep_pf["file_path"] or "") if rep_pf else ""
                pdf_url = ""
                for pfi in pf_list:
                    cu = str(pfi.get("source_pdf_url") or "").strip()
                    if cu.startswith(("http://", "https://")):
                        pdf_url = cu
                        break
                if not pdf_url:
                    for pfi in pf_list:
                        cp = str(pfi.get("file_path") or "").strip()
                        if cp:
                            pdf_url = lookup_download_list_url(cp)
                            if pdf_url:
                                break
                if not pdf_url:
                    stats["missing_source_url"] += 1

                src_pdf = pfdb.extract_pdf_filename(local_pdf, pdf_url) or f"{org_name}.pdf"
                org_src_pdf = pfdb.extract_org_pdf_filename(pdf_url, local_pdf) or src_pdf
                cand_pdf_names = [src_pdf, org_src_pdf]
                for pfi in pf_list:
                    sp = pfdb.extract_pdf_filename(pfi["file_path"], pfi["source_pdf_url"])
                    op = pfdb.extract_org_pdf_filename(pfi["source_pdf_url"], pfi["file_path"])
                    if sp:
                        cand_pdf_names.append(sp)
                    if op:
                        cand_pdf_names.append(op)

                pol_matches = _match_member_candidates_from_cover(
                    cov,
                    org_name,
                    member_db,
                    by_dmid,
                    by_compact_name,
                    kanji_keys=kanji_keys,
                    politician_meta=pol_meta,
                    non_incumbent_names=non_incumbent_names,
                    index_meta_by_pdf=index_meta_by_pdf,
                    source_pdf_names=cand_pdf_names,
                    report_pref_code=pref_code,
                    norm_to_pid=norm_to_pid,
                    kanji_keys_norm=kanji_keys_norm,
                )
                hq_party = _HQ_ORG_TO_PARTY.get(org_name) if pref_code == "00" else None
                org_cat, is_fm_org, is_diet_org, law_clause = infer_org_classification(
                    cov,
                    org_name=org_name,
                    has_politician_link=bool(pol_matches),
                    is_party_hq=bool(hq_party),
                    mic_registry=mic_registry,
                )
                org_cat = str(org_cat or "その他の政治団体")
                law_clause = str(law_clause or "")
                rep_name = str(sr.get("representative_name_raw") or (cov.get("representative_name_raw") if cov else "") or "").strip()
                trs_name = str(sr.get("treasurer_name_raw") or (cov.get("treasurer_name_raw") if cov else "") or "").strip()

                raw_org_eid = str(sr.get("org_entity_id") or "").strip()
                org_eid = _resolve_entity_id_cached(raw_org_eid, alias_cache) if raw_org_eid else ""
                if not org_eid or not is_valid_entity_id(org_eid):
                    org_eid = entity_idx.ensure_counterparty(
                        raw_eid="",
                        alias_map=alias_cache,
                        entity_type_hint="political_org",
                        name=org_name,
                        prefecture=pref_name_by_code.get(pref_code, ""),
                        address="",
                        occupation="",
                        pref_code=pref_code,
                    )

                # Unify national party headquarters directly into core_parties.entity_id
                if hq_party and hq_party in party_eid_by_name:
                    party_eid = party_eid_by_name[hq_party]
                    if org_eid and org_eid != party_eid:
                        pending_org_merges[org_eid] = (party_eid, "party_headquarters_merge")
                        alias_cache[org_eid] = party_eid
                    org_eid = party_eid

                org_key_pair = (org_name, pref_code)
                if org_key_pair in org_eid_by_name_pref:
                    orig_eid = org_eid
                    org_eid = org_eid_by_name_pref[org_key_pair]
                    if orig_eid and orig_eid != org_eid:
                        pending_org_merges[orig_eid] = (org_eid, "clean_org_name_dedup")
                        alias_cache[orig_eid] = org_eid
                elif org_eid in org_map:
                    # Same entity_id already registered under another surface spelling; reuse canonical org row
                    # If multiple HQ orgs share a party_eid (e.g. れいわ新選組 + いのちの党), prefer the '政党' row
                    if hq_party and org_cat == "政党" and org_map[org_eid][2] != "政党":
                        org_map[org_eid] = (
                            org_eid,
                            org_name,
                            org_cat,
                            law_clause,
                            is_fm_org,
                            is_diet_org,
                            rep_name,
                            trs_name,
                            pref_code,
                            src_pdf,
                            org_src_pdf,
                        )
                    org_eid_by_name_pref[org_key_pair] = org_eid
                else:
                    org_eid_by_name_pref[org_key_pair] = org_eid
                    org_map[org_eid] = (
                        org_eid,
                        org_name,
                        org_cat,
                        law_clause,
                        is_fm_org,
                        is_diet_org,
                        rep_name,
                        trs_name,
                        pref_code,
                        src_pdf,
                        org_src_pdf,
                    )
                    org_eids_active.add(org_eid)
                org_eid_by_name_key.setdefault(pfdb._norm_org_lookup_key(org_name), org_eid)
                norm_onm = pfdb._norm_org_lookup_key(dnn.normalize_org_or_corp_name(org_name, "政治団体"))
                if norm_onm:
                    org_eid_by_name_key.setdefault(norm_onm, org_eid)

                verified_status = _compute_report_verified_status(sr)
                for idx_m, (pid_m, mstatus, cand_nm) in enumerate(pol_matches):
                    pol_eid = pid_to_eid[pid_m]
                    lk = (org_eid, pol_eid, norm_fy)
                    prev = pol_link_rows.get(lk)
                    is_prim = 1 if idx_m == 0 else 0
                    if prev is None:
                        pol_link_rows[lk] = (org_eid, pol_eid, norm_fy, is_prim, mstatus, verified_status, cand_nm, src_pdf, org_src_pdf)
                    else:
                        pol_link_rows[lk] = (
                            org_eid,
                            pol_eid,
                            norm_fy,
                            max(prev[3], is_prim),
                            prev[4] or mstatus,
                            verified_status,
                            prev[6] or cand_nm,
                            prev[7] or src_pdf,
                            prev[8] or org_src_pdf,
                        )

                # Party link + HQ flag
                if hq_party and hq_party in party_eid_by_name:
                    party_eid = party_eid_by_name[hq_party]
                    if (org_eid, party_eid) not in party_link_rows or org_cat == "政党":
                        party_link_rows[(org_eid, party_eid)] = (org_eid, party_eid, 1, "headquarters_exact", 1.0, f"hq:{org_name}", 1)
                    stats["hq_links"] += 1
                else:
                    p_cat, kw_cat = pfdb._infer_party_from_text(org_cat)
                    if p_cat and p_cat in party_eid_by_name:
                        party_eid = party_eid_by_name[p_cat]
                        party_link_rows.setdefault((org_eid, party_eid), (org_eid, party_eid, 0, "org_category", 0.90, f"org_category:{kw_cat}", 0))
                    else:
                        p_nm, kw_nm = pfdb._infer_party_from_text(org_name)
                        if p_nm and p_nm in party_eid_by_name:
                            party_eid = party_eid_by_name[p_nm]
                            party_link_rows.setdefault((org_eid, party_eid), (org_eid, party_eid, 0, "org_name_match", 0.85, f"org_name:{kw_nm}", 0))

                fn_a = _strip_benchmark_suffix_filename(src_pdf)
                fn_b = _strip_benchmark_suffix_filename(org_src_pdf)
                ov_match = (
                    seijishikin_overrides_map.get((norm_fy, f"uid:{uid}"))
                    or seijishikin_overrides_map.get((norm_fy, fn_a))
                    or seijishikin_overrides_map.get((norm_fy, fn_b))
                    or seijishikin_overrides_map.get(("", f"uid:{uid}"))
                    or seijishikin_overrides_map.get(("", fn_a))
                    or seijishikin_overrides_map.get(("", fn_b))
                )
                f02_bd = f02_breakdown_by_uid.get(uid)
                if f02_bd or ov_match is not None:
                    sr = dict(sr)
                    if f02_bd:
                        for k_bd, v_bd in f02_bd.items():
                            if k_bd != "report_uid" and k_bd not in sr:
                                sr[k_bd] = v_bd
                if ov_match is not None:
                    sr.update(ov_match)
                    sr["verified_status"] = "manual_verified"
                    verified_status = "manual_verified"
                    stats["overrides_applied"] += 1

                eligible_items.append((uid, sr, org_eid, org_name, pref_code, norm_fy, pdf_url, local_pdf, src_pdf))

            # Insert organizations & links
            org_rows_list = list(org_map.values())
            conn.executemany(
                """
                INSERT INTO core_organizations(
                    entity_id, org_name, org_category, law_clause,
                    is_fund_management_org, is_diet_member_related_org,
                    representative_name, treasurer_name, pref_code, source_pdf_name, org_source_pdf_name
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                org_rows_list,
            )
            stats["organizations"] = len(org_rows_list)

            if pol_link_rows:
                conn.executemany(
                    """
                    INSERT INTO core_org_politician_links(
                        org_entity_id, politician_entity_id, fiscal_year, is_primary,
                        match_status, ocr_verified, source_candidate_name, source_pdf_name, org_source_pdf_name
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    list(pol_link_rows.values()),
                )
                stats["politician_links"] = len(pol_link_rows)

            if party_link_rows:
                conn.executemany(
                    """
                    INSERT INTO core_org_party_links(
                        org_entity_id, party_entity_id, is_headquarters, link_source, confidence, matched_rule, is_verified
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    list(party_link_rows.values()),
                )
                stats["party_links"] = len(party_link_rows)

            # Build reports & income/expense detail rows in batched chunks
            report_rows_batch: List[Tuple[Any, ...]] = []
            income_rows_batch: List[Tuple[Any, ...]] = []
            expense_rows_batch: List[Tuple[Any, ...]] = []
            total_elig = len(eligible_items)

            def _resolve_pref_fast(raw_pref: str, raw_addr: str, hint_pref: str) -> str:
                if raw_pref:
                    return raw_pref
                if not raw_addr:
                    return "不明"
                return (
                    pfdb.normalize_prefecture_from_address(
                        raw_addr,
                        hint_prefecture=hint_pref,
                        address_resolver=active_addr_resolver,
                    )
                    or "不明"
                )

            for m_idx, (uid, sr, org_eid, org_name, pref_code, norm_fy, pdf_url, local_pdf, rep_src_pdf) in enumerate(eligible_items, start=1):
                if progress_every > 0 and total_elig >= 200 and (m_idx % progress_every == 0 or m_idx == total_elig):
                    el = max(0.01, time.perf_counter() - t0)
                    eta = ((total_elig - m_idx) / (m_idx / el)) if m_idx > 0 else 0.0
                    print(
                        f"[CORE_ETL] {m_idx:,}/{total_elig:,} ({m_idx * 100.0 / total_elig:.1f}%) "
                        f"inc={stats['income_lines']:,} exp={stats['expense_lines']:,} "
                        f"alloc={stats['counterparty_entities_allocated']:,} elapsed={el:.1f}s eta={eta:.1f}s",
                        flush=True,
                    )

                src_pdf = rep_src_pdf or f"{org_name}.pdf"
                org_src_pdf = pfdb.extract_org_pdf_filename(pdf_url, local_pdf) or src_pdf
                fy_label = keys.fiscal_year_label(norm_fy)
                report_pref_name = pref_name_by_code.get(pref_code, "")
                verified_status = _compute_report_verified_status(sr)
                if str(sr.get("verified_status") or "") == "manual_verified":
                    verified_status = "manual_verified"

                # --- Income lines ---
                income_candidates: List[Tuple[int, Dict[str, Any], str, str, str, str, str, str, str, str, int, str]] = []
                for r7 in f07_by_uid.get(uid, ()):
                    raw_nm = str(r7.get("donor_name_raw") or "").strip()
                    cl_nm = str(r7.get("cleaned_name") or raw_nm).strip()
                    raw_eid = str(r7.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    dtype = _infer_donor_type(r7.get("donor_category"), res_eid, cl_nm or raw_nm)
                    income_candidates.append(
                        (
                            7, r7, dtype, dtype, raw_nm, cl_nm,
                            str(r7.get("cleaned_address") or r7.get("address_raw") or "").strip(),
                            str(r7.get("prefecture") or "").strip(),
                            str(r7.get("cleaned_occupation") or r7.get("occupation_raw") or "").strip(),
                            str(r7.get("date_str") or r7.get("date_iso") or "").strip(),
                            int(r7["amount"]), res_eid,
                        )
                    )
                for r5 in f05_by_uid.get(uid, ()):
                    raw_nm = str(r5.get("grantor_name_raw") or "").strip()
                    cl_nm = str(r5.get("cleaned_name") or raw_nm).strip()
                    raw_eid = str(r5.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    income_candidates.append(
                        (
                            5, r5, "政治団体", "交付金", raw_nm, cl_nm,
                            str(r5.get("cleaned_address") or r5.get("office_address_raw") or "").strip(),
                            str(r5.get("prefecture") or "").strip(),
                            "",
                            str(r5.get("date_str") or r5.get("date_iso") or "").strip(),
                            int(r5["amount"]), res_eid,
                        )
                    )
                for p_form_no, p_map, cat_col, name_col, dstr_col, diso_col, p_cat_label in (
                    (11, f11_by_uid, "payer_category", "payer_name_raw", "date_str", "date_iso", "政治資金パーティー対価"),
                    (12, f12_by_uid, "mediator_category", "mediator_name_raw", "provided_date_str", "provided_date_iso", "政治資金パーティー対価（あっせん）"),
                ):
                    for pr in p_map.get(uid, ()):
                        stat_cat = str(pr.get(cat_col) or "").strip()
                        if stat_cat not in ("個人", "法人その他の団体", "政治団体"):
                            continue
                        raw_nm = str(pr.get(name_col) or "").strip()
                        cl_nm = str(pr.get("cleaned_name") or raw_nm).strip()
                        raw_eid = str(pr.get("entity_id") or "").strip()
                        res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                        dtype = _infer_donor_type(stat_cat, res_eid, cl_nm or raw_nm)
                        income_candidates.append(
                            (
                                p_form_no, pr, dtype, p_cat_label, raw_nm, cl_nm,
                                str(pr.get("cleaned_address") or pr.get("address_raw") or "").strip(),
                                str(pr.get("prefecture") or "").strip(),
                                str(pr.get("cleaned_occupation") or pr.get("occupation_raw") or "").strip(),
                                str(pr.get(dstr_col) or pr.get(diso_col) or "").strip(),
                                int(pr["amount"]), res_eid,
                            )
                        )

                def _is_impossible_detail_amt(amt_v: int, rep_cap_v: int) -> bool:
                    if amt_v >= 10_000_000_000 and (rep_cap_v <= 0 or amt_v > rep_cap_v):
                        return True
                    if rep_cap_v > 0 and amt_v > rep_cap_v and amt_v >= 100_000_000:
                        return True
                    if pref_code != "00" and rep_cap_v <= 0 and amt_v >= 300_000_000:
                        return True
                    return False

                rep_inc_cap = int(sr.get("income_current_year") or 0)
                rep_exp_cap = int(sr.get("total_expense") or 0)
                prev_inc_by_form: Dict[Tuple[int, str], Tuple[str, str, str, str, str, str]] = {}

                # Pre-index unique non-ditto (form_no, page_no, norm_addr) -> candidate info for row_index=0 ditto fallback
                _inc_addr_buckets: Dict[Tuple[int, int, str], Dict[str, Tuple[str, str, str, str, str, str]]] = {}
                for f_no_c, rr_c, dt_c, _, _, bn_c, ra_c, pf_c, oc_c, _, _, re_c in income_candidates:
                    p_no_c = int(rr_c["page_no"]) if rr_c.get("page_no") is not None else -1
                    ak_c = _norm_ditto_addr_key(ra_c)
                    bn_clean = _strip_attached_ditto_noise(bn_c)
                    if p_no_c >= 0 and len(ak_c) >= 5 and bn_clean and not _is_ditto_token(bn_clean) and not _is_subtotal_leak_name(bn_clean) and not _is_generic_unknown_name(bn_clean):
                        b_map = _inc_addr_buckets.setdefault((f_no_c, p_no_c, ak_c), {})
                        b_map.setdefault(bn_clean, (bn_clean, ra_c, pf_c, re_c, dt_c, oc_c))
                inc_same_page_unique_addr: Dict[Tuple[int, int, str], Tuple[str, str, str, str, str, str]] = {
                    k: next(iter(v.values())) for k, v in _inc_addr_buckets.items() if len(v) == 1
                }

                for form_no, raw_row, dtype_in, cat_in, raw_nm, base_nm, raw_addr, pref_in, occ_in, date_in, amt, raw_eid in income_candidates:
                    if _is_impossible_detail_amt(int(amt), rep_inc_cap):
                        stats["impossible_detail_lines_skipped"] += 1
                        continue
                    eff_base_nm = _strip_attached_ditto_noise(base_nm)
                    eff_raw_addr = raw_addr
                    eff_pref_in = pref_in
                    eff_raw_eid = raw_eid
                    eff_dtype_in = dtype_in
                    inc_prev_key = (form_no, dtype_in if form_no == 7 else "")
                    if _is_subtotal_leak_name(eff_base_nm):
                        stats["impossible_detail_lines_skipped"] += 1
                        continue
                    if _is_ditto_token(eff_base_nm):
                        prev_i = prev_inc_by_form.get(inc_prev_key)
                        if prev_i is None and form_no == 7 and (not dtype_in or dtype_in == "不明"):
                            prev_i = prev_inc_by_form.get((form_no, ""))
                        if prev_i is None:
                            p_no_cur = int(raw_row["page_no"]) if raw_row.get("page_no") is not None else -1
                            ak_cur = _norm_ditto_addr_key(raw_addr)
                            if p_no_cur >= 0 and len(ak_cur) >= 5:
                                prev_i = inc_same_page_unique_addr.get((form_no, p_no_cur, ak_cur))
                        if prev_i is not None:
                            eff_base_nm, eff_raw_addr, eff_pref_in, eff_raw_eid, eff_dtype_in, _ = prev_i
                        else:
                            eff_base_nm = ""
                            eff_raw_eid = ""
                    line_uid = keys.make_line_uid(uid, form_no, int(raw_row["id"]))
                    file_id = int(raw_row["file_id"]) if raw_row.get("file_id") is not None else None
                    donor_name = dnn.normalize_org_or_corp_name(eff_base_nm, donor_type=eff_dtype_in) or eff_base_nm
                    dtype_eff = eff_dtype_in
                    ov_donor = donor_override_resolver.resolve_with_meta(
                        raw_nm or eff_base_nm,
                        donor_type=dtype_eff,
                        recipient_org_name=org_name,
                        recipient_pref_code=pref_code,
                        source_pdf_name=_strip_benchmark_suffix_filename(src_pdf) or src_pdf,
                    )
                    if ov_donor.get("resolution_method") == "override" and ov_donor.get("donor_name"):
                        donor_name = str(ov_donor["donor_name"]).strip()
                        if ov_donor.get("donor_type"):
                            dtype_eff = str(ov_donor["donor_type"]).strip()
                        stats["donor_overrides_applied"] += 1

                    pref = _resolve_pref_fast(eff_pref_in, eff_raw_addr, report_pref_name)
                    if _is_generic_unknown_name(donor_name) or _is_non_entity_reference_name(donor_name):
                        is_other = 1
                        donor_name = f"その他の{cat_in}（相手先不明）"
                        dtype = "その他集約"
                        occ_raw_clean = ""
                        occ_cat = "その他・不明"
                        donor_eid = ""
                        stats["synthetic_unknown_aggregates"] += 1
                    else:
                        is_other = 0
                        dtype = _infer_donor_type(dtype_eff, eff_raw_eid, donor_name)
                        occ_raw_clean = occ_in if dtype == "個人" else ""
                        occ_cat = pfdb.normalize_occupation(occ_raw_clean, dtype)
                        had_valid = bool(eff_raw_eid and is_valid_entity_id(eff_raw_eid) and eff_raw_eid in entity_idx.known_eids)
                        eclass = _infer_counterparty_entity_class(dtype, donor_name)
                        donor_eid = entity_idx.ensure_counterparty(
                            raw_eid=eff_raw_eid,
                            alias_map=alias_cache,
                            entity_type_hint=eclass,
                            name=donor_name,
                            prefecture=pref,
                            address=eff_raw_addr,
                            occupation=occ_raw_clean,
                            pref_code="00",
                        )
                        if not had_valid:
                            stats["counterparty_entities_allocated"] += 1
                        prev_inc_by_form[inc_prev_key] = (donor_name, eff_raw_addr, pref, donor_eid, dtype, occ_raw_clean)

                    tx_date = pfdb.normalize_and_validate_date(date_in)
                    off_addr = eff_raw_addr if (not is_other and dtype != "個人") else ""
                    income_rows_batch.append(
                        (
                            line_uid,
                            uid,
                            file_id,
                            form_no,
                            donor_eid,
                            dtype,
                            cat_in,
                            donor_name,
                            eff_raw_addr,
                            off_addr,
                            pref,
                            occ_raw_clean,
                            occ_cat,
                            amt,
                            tx_date,
                            is_other,
                            src_pdf,
                            org_src_pdf,
                        )
                    )
                    stats["income_lines"] += 1

                # --- Expense lines + other_aggregate complement ---
                cat_emitted: Dict[str, int] = {}
                grant_itemized_sum = 0
                grant_other_sum = 0
                agg_seq = 0
                prev_exp_by_form: Dict[int, Tuple[str, str, str, str]] = {}

                # Pre-index unique non-ditto (form_no, page_no, norm_addr) -> candidate info for expense row_index=0 ditto fallback
                _exp_addr_buckets: Dict[Tuple[int, int, str], Dict[str, Tuple[str, str, str, str]]] = {}
                for e_fno, e_rows, e_ncol, e_acol in (
                    (14, f14_by_uid.get(uid, ()), "payee_name_raw", "address_raw"),
                    (15, f15_by_uid.get(uid, ()), "payee_name_raw", "address_raw"),
                    (16, f16_by_uid.get(uid, ()), "recipient_name_raw", "office_address_raw"),
                ):
                    for er in e_rows:
                        if e_fno in (14, 15) and er.get("row_kind") == "other_aggregate":
                            continue
                        p_no_e = int(er["page_no"]) if er.get("page_no") is not None else -1
                        ra_e = str(er.get("cleaned_address") or er.get(e_acol) or "").strip()
                        ak_e = _norm_ditto_addr_key(ra_e)
                        bn_e = _strip_attached_ditto_noise(str(er.get("cleaned_name") or er.get(e_ncol) or ""))
                        if p_no_e >= 0 and len(ak_e) >= 5 and bn_e and not _is_ditto_token(bn_e) and not _is_subtotal_leak_name(bn_e) and not _is_generic_unknown_name(bn_e):
                            re_e = _resolve_entity_id_cached(str(er.get("entity_id") or "").strip(), alias_cache) if er.get("entity_id") else ""
                            b_map = _exp_addr_buckets.setdefault((e_fno, p_no_e, ak_e), {})
                            b_map.setdefault(bn_e, (bn_e, ra_e, str(er.get("prefecture") or "").strip(), re_e))
                exp_same_page_unique_addr: Dict[Tuple[int, int, str], Tuple[str, str, str, str]] = {
                    k: next(iter(v.values())) for k, v in _exp_addr_buckets.items() if len(v) == 1
                }

                def _append_expense(
                    *,
                    line_uid: str,
                    file_id: Optional[int],
                    form_no: int,
                    exp_group: str,
                    cat: str,
                    sub_cat: str,
                    purpose: str,
                    base_payee: str,
                    raw_addr: str,
                    pref_in: str,
                    date_in: str,
                    amount: int,
                    is_other: bool,
                    raw_eid: str,
                    page_no: int = -1,
                ) -> None:
                    nonlocal grant_itemized_sum, grant_other_sum
                    if amount <= 0:
                        return
                    if form_no in (13, 14, 15, 16) and _is_impossible_detail_amt(int(amount), rep_exp_cap):
                        stats["impossible_detail_lines_skipped"] += 1
                        return

                    eff_other = is_other
                    b_payee = _strip_attached_ditto_noise(base_payee) if not eff_other else base_payee
                    eff_addr = raw_addr
                    eff_pref_in = pref_in
                    eff_raw_eid = raw_eid
                    if not eff_other:
                        if _is_subtotal_leak_name(b_payee):
                            stats["impossible_detail_lines_skipped"] += 1
                            return
                        if _is_ditto_token(b_payee):
                            prev_e = prev_exp_by_form.get(form_no)
                            if prev_e is None and page_no >= 0:
                                ak_cur = _norm_ditto_addr_key(raw_addr)
                                if len(ak_cur) >= 5:
                                    prev_e = exp_same_page_unique_addr.get((form_no, page_no, ak_cur))
                            if prev_e is not None:
                                b_payee, eff_addr, eff_pref_in, eff_raw_eid = prev_e
                            else:
                                eff_other = True
                                b_payee = f"その他の{cat}（相手先不明）"
                                stats["synthetic_unknown_aggregates"] += 1
                        elif _is_generic_unknown_name(b_payee) or _is_non_entity_reference_name(b_payee):
                            eff_other = True
                            b_payee = f"その他の{cat}（相手先不明）"
                            stats["synthetic_unknown_aggregates"] += 1

                    rec_org_eid = ""
                    if not eff_other:
                        if eff_raw_eid and eff_raw_eid in org_eids_active:
                            rec_org_eid = eff_raw_eid
                        else:
                            rec_org_eid = (
                                org_eid_by_name_key.get(pfdb._norm_org_lookup_key(b_payee))
                                or org_eid_by_name_key.get(
                                    pfdb._norm_org_lookup_key(dnn.normalize_org_or_corp_name(b_payee, "政治団体"))
                                )
                                or ""
                            )

                    if eff_other:
                        rec_type = "その他集約"
                        payee_name = b_payee
                        pref_val = ""
                        off_addr = ""
                        tx_date = ""
                        payee_eid = ""
                    else:
                        rec_type = "政治団体" if rec_org_eid else pfdb.infer_recipient_type(
                            b_payee, is_other_aggregate=False, matched_org_id=None
                        )
                        if eff_raw_eid and rec_type in ("不明", "個人"):
                            if eff_raw_eid.startswith("D"):
                                rec_type = "政治団体"
                            elif eff_raw_eid.startswith("U") or (len(eff_raw_eid) == 13 and eff_raw_eid.isdigit()):
                                rec_type = "法人その他の団体"

                        payee_name = (
                            dnn.normalize_org_or_corp_name(b_payee, rec_type) or b_payee
                            if rec_type in ("法人その他の団体", "政治団体")
                            else b_payee
                        )
                        pref_val = _resolve_pref_fast(eff_pref_in, eff_addr, report_pref_name)
                        off_addr = eff_addr if rec_type in ("法人その他の団体", "政治団体") else ""
                        tx_date = pfdb.normalize_and_validate_date(date_in)

                        if rec_org_eid:
                            payee_eid = rec_org_eid
                        else:
                            had_valid = bool(eff_raw_eid and is_valid_entity_id(eff_raw_eid) and eff_raw_eid in entity_idx.known_eids)
                            eclass = _infer_counterparty_entity_class(rec_type, payee_name)
                            payee_eid = entity_idx.ensure_counterparty(
                                raw_eid=eff_raw_eid,
                                alias_map=alias_cache,
                                entity_type_hint=eclass,
                                name=payee_name,
                                prefecture=pref_val,
                                address=eff_addr,
                                occupation="",
                                pref_code="00",
                            )
                            if not had_valid:
                                stats["counterparty_entities_allocated"] += 1
                        prev_exp_by_form[form_no] = (payee_name, eff_addr, pref_val, payee_eid)

                    expense_rows_batch.append(
                        (
                            line_uid,
                            uid,
                            file_id,
                            form_no,
                            exp_group,
                            cat,
                            sub_cat or cat,
                            purpose,
                            payee_name,
                            "" if eff_other else eff_addr,
                            off_addr,
                            pref_val,
                            rec_type,
                            rec_org_eid,
                            payee_eid,
                            1 if eff_other else 0,
                            amount,
                            tx_date,
                            src_pdf,
                            org_src_pdf,
                        )
                    )
                    cat_emitted[cat] = cat_emitted.get(cat, 0) + amount
                    if cat == "寄附・交付金":
                        if eff_other:
                            grant_other_sum += amount
                        else:
                            grant_itemized_sum += amount
                    stats["expense_lines"] += 1
                    if eff_other:
                        stats["expense_other_aggregates"] += 1

                for r14 in f14_by_uid.get(uid, ()):
                    cat14 = _normalize_expense_category("経常経費", r14.get("item_category"))
                    is_oth = r14.get("row_kind") == "other_aggregate"
                    raw_eid = str(r14.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if (raw_eid and not is_oth) else ""
                    _append_expense(
                        line_uid=keys.make_line_uid(uid, 14, int(r14["id"])),
                        file_id=int(r14["file_id"]) if r14.get("file_id") is not None else None,
                        form_no=14,
                        exp_group="経常経費",
                        cat=cat14,
                        sub_cat=cat14,
                        purpose=str(r14.get("purpose_raw") or f"その他の{cat14}"),
                        base_payee=f"その他の{cat14}（明細記載基準未満）" if is_oth else str(r14.get("cleaned_name") or r14.get("payee_name_raw") or ""),
                        raw_addr="" if is_oth else str(r14.get("cleaned_address") or r14.get("address_raw") or "").strip(),
                        pref_in="" if is_oth else str(r14.get("prefecture") or "").strip(),
                        date_in="" if is_oth else str(r14.get("date_str") or r14.get("date_iso") or "").strip(),
                        amount=int(r14["amount"]),
                        is_other=is_oth,
                        raw_eid=res_eid,
                        page_no=int(r14["page_no"]) if r14.get("page_no") is not None else -1,
                    )

                for r15 in f15_by_uid.get(uid, ()):
                    cat15 = _normalize_expense_category("政治活動費", r15.get("item_category"))
                    sub15 = str(r15.get("sub_category") or cat15)
                    is_oth = r15.get("row_kind") == "other_aggregate"
                    raw_eid = str(r15.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if (raw_eid and not is_oth) else ""
                    _append_expense(
                        line_uid=keys.make_line_uid(uid, 15, int(r15["id"])),
                        file_id=int(r15["file_id"]) if r15.get("file_id") is not None else None,
                        form_no=15,
                        exp_group="政治活動費",
                        cat=cat15,
                        sub_cat=sub15,
                        purpose=str(r15.get("purpose_raw") or f"その他の{cat15}"),
                        base_payee=f"その他の{cat15}（明細記載基準未満）" if is_oth else str(r15.get("cleaned_name") or r15.get("payee_name_raw") or ""),
                        raw_addr="" if is_oth else str(r15.get("cleaned_address") or r15.get("address_raw") or "").strip(),
                        pref_in="" if is_oth else str(r15.get("prefecture") or "").strip(),
                        date_in="" if is_oth else str(r15.get("date_str") or r15.get("date_iso") or "").strip(),
                        amount=int(r15["amount"]),
                        is_other=is_oth,
                        raw_eid=res_eid,
                        page_no=int(r15["page_no"]) if r15.get("page_no") is not None else -1,
                    )

                for r16 in f16_by_uid.get(uid, ()):
                    raw_eid = str(r16.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    _append_expense(
                        line_uid=keys.make_line_uid(uid, 16, int(r16["id"])),
                        file_id=int(r16["file_id"]) if r16.get("file_id") is not None else None,
                        form_no=16,
                        exp_group="政治活動費",
                        cat="寄附・交付金",
                        sub_cat=str(r16.get("expense_item_raw") or "交付金"),
                        purpose=str(r16.get("expense_item_raw") or "本部・支部交付金"),
                        base_payee=str(r16.get("cleaned_name") or r16.get("recipient_name_raw") or ""),
                        raw_addr=str(r16.get("cleaned_address") or r16.get("office_address_raw") or "").strip(),
                        pref_in=str(r16.get("prefecture") or "").strip(),
                        date_in=str(r16.get("date_str") or r16.get("date_iso") or "").strip(),
                        amount=int(r16["amount"]),
                        is_other=False,
                        raw_eid=res_eid,
                        page_no=int(r16["page_no"]) if r16.get("page_no") is not None else -1,
                    )

                summary_cat_targets: List[Tuple[str, str, Optional[int], bool]] = [
                    ("経常経費", "人件費", sr.get("exp_personnel"), True),
                    ("経常経費", "光熱水費", sr.get("exp_utility"), True),
                    ("経常経費", "備品・消耗品費", sr.get("exp_supplies"), False),
                    ("経常経費", "事務所費", sr.get("exp_office"), False),
                    ("政治活動費", "組織活動費", sr.get("exp_org_activity"), False),
                    ("政治活動費", "選挙関係費", sr.get("exp_election"), False),
                    ("政治活動費", "機関紙誌の発行その他の事業費", sr.get("exp_business_total"), False),
                    ("政治活動費", "調査研究費", sr.get("exp_research"), False),
                    ("政治活動費", "寄附・交付金", sr.get("exp_grants"), False),
                    ("政治活動費", "その他の経費", sr.get("exp_other"), False),
                ]
                ord_rem: Optional[int] = (
                    max(0, int(sr["ordinary_expense_total"]) - sum(cat_emitted.get(c, 0) for c in KEIJO_CATEGORIES))
                    if sr.get("ordinary_expense_total") is not None
                    else None
                )
                pol_rem: Optional[int] = (
                    max(0, int(sr["political_expense_total"]) - sum(cat_emitted.get(c, 0) for c in SEIJI_CATEGORIES))
                    if sr.get("political_expense_total") is not None
                    else None
                )
                grand_rem: Optional[int] = (
                    max(0, int(sr["total_expense"]) - sum(cat_emitted.values()))
                    if sr.get("total_expense") is not None
                    else None
                )
                for grp, cat, tgt_raw, no_itemization in summary_cat_targets:
                    if tgt_raw is None:
                        continue
                    diff = int(tgt_raw) - cat_emitted.get(cat, 0)
                    if grp == "経常経費" and ord_rem is not None:
                        diff = min(diff, ord_rem)
                    elif grp == "政治活動費" and pol_rem is not None:
                        diff = min(diff, pol_rem)
                    if grand_rem is not None:
                        diff = min(diff, grand_rem)
                    if diff > 0:
                        agg_seq += 1
                        lbl = f"{cat}（明細記載対象外）" if no_itemization and cat_emitted.get(cat, 0) == 0 else f"その他の{cat}（明細記載基準未満）"
                        _append_expense(
                            line_uid=f"{uid}-13-agg-{agg_seq}",
                            file_id=None,
                            form_no=13,
                            exp_group=grp,
                            cat=cat,
                            sub_cat=cat,
                            purpose=lbl,
                            base_payee=lbl,
                            raw_addr="",
                            pref_in="",
                            date_in="",
                            amount=diff,
                            is_other=True,
                            raw_eid="",
                        )
                        if grp == "経常経費" and ord_rem is not None:
                            ord_rem = max(0, ord_rem - diff)
                        elif grp == "政治活動費" and pol_rem is not None:
                            pol_rem = max(0, pol_rem - diff)
                        if grand_rem is not None:
                            grand_rem = max(0, grand_rem - diff)

                ord_sum_now = sum(cat_emitted.get(c, 0) for c in KEIJO_CATEGORIES)
                if sr.get("ordinary_expense_total") is not None and int(sr["ordinary_expense_total"]) > ord_sum_now:
                    agg_seq += 1
                    cat_ord = "人件費" if ord_sum_now == 0 else "事務所費"
                    _append_expense(
                        line_uid=f"{uid}-13-agg-{agg_seq}",
                        file_id=None,
                        form_no=13,
                        exp_group="経常経費",
                        cat=cat_ord,
                        sub_cat=cat_ord,
                        purpose="その他の経常経費（総括表差額集約）",
                        base_payee="その他の経常経費（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=int(sr["ordinary_expense_total"]) - ord_sum_now,
                        is_other=True,
                        raw_eid="",
                    )

                pol_sum_now = sum(cat_emitted.get(c, 0) for c in SEIJI_CATEGORIES)
                if sr.get("political_expense_total") is not None and int(sr["political_expense_total"]) > pol_sum_now:
                    agg_seq += 1
                    _append_expense(
                        line_uid=f"{uid}-13-agg-{agg_seq}",
                        file_id=None,
                        form_no=13,
                        exp_group="政治活動費",
                        cat="その他の経費",
                        sub_cat="その他の経費",
                        purpose="その他の政治活動費（総括表差額集約）",
                        base_payee="その他の政治活動費（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=int(sr["political_expense_total"]) - pol_sum_now,
                        is_other=True,
                        raw_eid="",
                    )

                all_exp_sum = sum(cat_emitted.values())
                grand_tgt = sr.get("total_expense")
                if grand_tgt is not None and int(grand_tgt) > all_exp_sum:
                    agg_seq += 1
                    sum_rem = int(grand_tgt) - all_exp_sum
                    _append_expense(
                        line_uid=f"{uid}-13-agg-{agg_seq}",
                        file_id=None,
                        form_no=13,
                        exp_group="政治活動費",
                        cat="その他の経費",
                        sub_cat="その他の経費",
                        purpose="その他の支出（総括表差額集約）",
                        base_payee="その他の支出（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=sum_rem,
                        is_other=True,
                        raw_eid="",
                    )
                    all_exp_sum += sum_rem

                g_tgt = int(sr["exp_grants"]) if sr.get("exp_grants") is not None else None
                g_tot_now = grant_itemized_sum + grant_other_sum
                if g_tgt == 0 and g_tot_now == 0:
                    g_status = "zero"
                elif g_tgt is not None and g_tot_now == g_tgt:
                    g_status = "exact"
                elif g_tgt is not None and g_tot_now > 0:
                    g_status = "partial"
                elif g_tgt is None and g_tot_now == 0:
                    g_status = None
                else:
                    g_status = "mismatch"

                if grand_tgt == 0 and all_exp_sum == 0:
                    e_status = "zero"
                elif grand_tgt is not None and all_exp_sum == int(grand_tgt):
                    e_status = "exact"
                elif grand_tgt is not None and all_exp_sum > 0:
                    e_status = "partial"
                else:
                    e_status = "pending" if all_exp_sum == 0 else "partial"

                report_rows_batch.append(
                    (
                        uid,
                        org_eid,
                        norm_fy,
                        fy_label,
                        int(sr["carry_over_prev"] or 0),
                        int(sr["income_current_year"] or 0),
                        int(sr["total_income"] or 0),
                        int(sr["total_expense"] or 0),
                        int(sr["carry_over_next"] or 0),
                        pdf_url,
                        local_pdf,
                        src_pdf,
                        org_src_pdf,
                        "parsed",
                        verified_status,
                        None,
                        g_tgt,
                        grant_itemized_sum,
                        grant_other_sum,
                        g_status,
                        e_status,
                        int(sr["dues_amount"]) if sr.get("dues_amount") is not None else None,
                        int(sr["donation_individual"]) if sr.get("donation_individual") is not None else None,
                        int(sr["donation_corp"]) if sr.get("donation_corp") is not None else None,
                        int(sr["donation_political_org"]) if sr.get("donation_political_org") is not None else None,
                        int(sr["donation_anonymous"]) if sr.get("donation_anonymous") is not None else None,
                        int(sr["business_income_total"]) if sr.get("business_income_total") is not None else None,
                        int(sr["loan_income_total"]) if sr.get("loan_income_total") is not None else None,
                        int(sr["grant_income_total"]) if sr.get("grant_income_total") is not None else None,
                        int(sr["other_income_total"]) if sr.get("other_income_total") is not None else None,
                        int(sr["ordinary_expense_total"]) if sr.get("ordinary_expense_total") is not None else None,
                        int(sr["political_expense_total"]) if sr.get("political_expense_total") is not None else None,
                    )
                )
                stats["reports_synced"] += 1

                if len(income_rows_batch) >= 20000:
                    conn.executemany(
                        """
                        INSERT INTO core_income_lines(
                            line_uid, report_uid, file_id, form_no, donor_entity_id, donor_type, category,
                            payer_name, payer_address, office_address, payer_prefecture, payer_occupation,
                            occupation_category, amount, transaction_date, is_other_aggregate, source_pdf_name, org_source_pdf_name
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        income_rows_batch,
                    )
                    income_rows_batch.clear()
                if len(expense_rows_batch) >= 20000:
                    conn.executemany(
                        """
                        INSERT INTO core_expense_lines(
                            line_uid, report_uid, file_id, form_no, expense_group, category, sub_category,
                            purpose, payee_name, payee_address, office_address, payee_prefecture, recipient_type,
                            recipient_org_entity_id, payee_entity_id, is_other_aggregate, amount, transaction_date,
                            source_pdf_name, org_source_pdf_name
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        expense_rows_batch,
                    )
                    expense_rows_batch.clear()

            if report_rows_batch:
                conn.executemany(
                    """
                    INSERT INTO core_reports(
                        report_uid, org_entity_id, fiscal_year, fiscal_year_label, carry_over_prev,
                        income_current_year, total_income, total_expense, carry_over_next,
                        pdf_url, local_pdf_path, source_pdf_name, org_source_pdf_name, parse_status,
                        verified_status, page_used, grant_expense_total, grant_expense_itemized_total,
                        grant_expense_other_total, grant_reconcile_status, expense_reconcile_status,
                        dues_amount, donation_individual, donation_corp, donation_political_org,
                        donation_anonymous, business_income_total, loan_income_total,
                        grant_income_total, other_income_total, ordinary_expense_total,
                        political_expense_total
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    report_rows_batch,
                )
            if income_rows_batch:
                conn.executemany(
                    """
                    INSERT INTO core_income_lines(
                        line_uid, report_uid, file_id, form_no, donor_entity_id, donor_type, category,
                        payer_name, payer_address, office_address, payer_prefecture, payer_occupation,
                        occupation_category, amount, transaction_date, is_other_aggregate, source_pdf_name, org_source_pdf_name
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    income_rows_batch,
                )
            if expense_rows_batch:
                conn.executemany(
                    """
                    INSERT INTO core_expense_lines(
                        line_uid, report_uid, file_id, form_no, expense_group, category, sub_category,
                        purpose, payee_name, payee_address, office_address, payee_prefecture, recipient_type,
                        recipient_org_entity_id, payee_entity_id, is_other_aggregate, amount, transaction_date,
                        source_pdf_name, org_source_pdf_name
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    expense_rows_batch,
                )

            # Update dirty canonical_name / entity_key on filing org entities (e.g. '1014_...', '_11teiki07_1')
            now_ent_ts = _utc_now()
            ent_canon_now = {
                str(r[0]): str(r[1] or "")
                for r in conn.execute("SELECT entity_id, canonical_name FROM entities WHERE entity_type = 'political_org'").fetchall()
            }
            org_name_updates = [
                (tup[1], normalize_compact_text(tup[1]), now_ent_ts, eid)
                for eid, tup in org_map.items()
                if eid in ent_canon_now and ent_canon_now.get(eid) != tup[1]
            ]
            if org_name_updates:
                conn.executemany(
                    "UPDATE entities SET canonical_name = ?, entity_key = ?, updated_at = ? WHERE entity_id = ?",
                    org_name_updates,
                )

            sync_clusters_from_entities(conn)
            stats["political_org_reconcile"] = reconcile_political_org_clusters(
                conn,
                org_map=org_map,
                pending_org_merges=pending_org_merges,
            )
            stats["individual_politician_reconcile"] = reconcile_individual_politician_clusters(conn)
            stats["counterparty_party_links_added"] = add_counterparty_party_links(conn, party_eid_by_name)
            stats["inter_org_reconciliation"] = build_inter_org_reconciliation(
                conn,
                fiscal_year=norm_fys[0] if len(norm_fys) == 1 else "R7",
            )
            for idx_sql in CORE_INDEX_STATEMENTS:
                conn.execute(idx_sql)
            post_entity_count = int(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
            stats["pre_entity_count"] = pre_entity_count
            stats["post_entity_count"] = post_entity_count

        if conn.in_transaction:
            _run_in_tx()
        else:
            with conn:
                _run_in_tx()

        stats["elapsed_sec"] = round(time.perf_counter() - t0, 2)
        return stats
    finally:
        conn.row_factory = old_row_factory
        if cache_resolver is not None:
            cache_resolver.close()


def build_inter_org_reconciliation(
    conn: sqlite3.Connection,
    fiscal_year: str = "R7",
) -> Dict[str, int]:
    """Build political-org-to-political-org reconciliation summary in core_inter_org_reconciliation."""
    fy = str(fiscal_year or "R7").strip() or "R7"
    old_row_factory = conn.row_factory
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA cache_size = -131072")
    conn.execute("PRAGMA temp_store = MEMORY")
    try:
        conn.execute("DELETE FROM core_inter_org_reconciliation WHERE fiscal_year = ?", (fy,))

        etype_by_uid: Dict[str, str] = {}
        name_by_uid: Dict[str, str] = {}
        for r in conn.execute(
            """
            SELECT ec.unique_entity_id, e.entity_id, e.entity_type, e.canonical_name
              FROM entity_clusters ec
              JOIN entities e ON e.entity_id = ec.entity_id
             ORDER BY CASE WHEN e.entity_id = ec.unique_entity_id THEN 0 ELSE 1 END,
                      e.created_at ASC, e.entity_id ASC
            """
        ).fetchall():
            uid_s = str(r["unique_entity_id"] or "").strip()
            if not uid_s or uid_s in etype_by_uid:
                continue
            etype_by_uid[uid_s] = str(r["entity_type"] or "")
            name_by_uid[uid_s] = str(r["canonical_name"] or "")

        for r in conn.execute(
            """
            SELECT ec.unique_entity_id, o.org_name
              FROM core_organizations o
              JOIN entity_clusters ec ON ec.entity_id = o.entity_id
            """
        ).fetchall():
            uid_s = str(r["unique_entity_id"] or "").strip()
            nm = str(r["org_name"] or "").strip()
            if uid_s and nm and not name_by_uid.get(uid_s):
                name_by_uid[uid_s] = nm

        report_by_uid: Dict[str, Tuple[int, Optional[str], Optional[str]]] = {}
        for r in conn.execute(
            """
            SELECT ec.unique_entity_id, r.report_uid, r.pdf_url, r.parse_status
              FROM core_reports r
              JOIN entity_clusters ec ON ec.entity_id = r.org_entity_id
             WHERE r.fiscal_year = ?
             ORDER BY CASE WHEN COALESCE(r.pdf_url, '') != '' THEN 0 ELSE 1 END, r.report_uid DESC
            """,
            (fy,),
        ).fetchall():
            uid_s = str(r["unique_entity_id"] or "").strip()
            if uid_s and uid_s not in report_by_uid:
                url = str(r["pdf_url"] or "").strip() or None
                pst = str(r["parse_status"] or "").strip() or None
                report_by_uid[uid_s] = (int(r["report_uid"]), url, pst)

        pol_org_uids: Set[str] = {
            u for u, et in etype_by_uid.items() if et == "political_org"
        } | set(report_by_uid.keys())

        sender_agg: Dict[Tuple[str, str], List[int]] = {}
        for r in conn.execute(
            """
            SELECT ec_s.unique_entity_id AS sender_uid,
                   COALESCE(ec_rec.unique_entity_id, ec_pay.unique_entity_id, '') AS recv_uid,
                   e.amount
              FROM core_expense_lines e
              JOIN core_reports r ON r.report_uid = e.report_uid
              JOIN entity_clusters ec_s ON ec_s.entity_id = r.org_entity_id
              LEFT JOIN entity_clusters ec_rec ON ec_rec.entity_id = NULLIF(e.recipient_org_entity_id, '')
              LEFT JOIN entity_clusters ec_pay ON ec_pay.entity_id = NULLIF(e.payee_entity_id, '')
             WHERE r.fiscal_year = ?
               AND e.is_other_aggregate = 0
               AND (e.form_no IN (15, 16) OR e.recipient_type = 'political_org')
               AND COALESCE(ec_rec.unique_entity_id, ec_pay.unique_entity_id, '') != ''
            """,
            (fy,),
        ).fetchall():
            s_uid = str(r["sender_uid"] or "").strip()
            r_uid = str(r["recv_uid"] or "").strip()
            amt = int(r["amount"] or 0)
            if not s_uid or not r_uid or s_uid == r_uid or amt <= 0 or r_uid not in pol_org_uids:
                continue
            bucket = sender_agg.setdefault((s_uid, r_uid), [0, 0])
            bucket[0] += 1
            bucket[1] += amt

        receiver_agg: Dict[Tuple[str, str], List[int]] = {}
        for r in conn.execute(
            """
            SELECT ec_s.unique_entity_id AS sender_uid,
                   ec_r.unique_entity_id AS recv_uid,
                   i.amount
              FROM core_income_lines i
              JOIN core_reports r ON r.report_uid = i.report_uid
              JOIN entity_clusters ec_r ON ec_r.entity_id = r.org_entity_id
              JOIN entity_clusters ec_s ON ec_s.entity_id = NULLIF(i.donor_entity_id, '')
             WHERE r.fiscal_year = ?
               AND i.is_other_aggregate = 0
               AND i.form_no IN (5, 7, 11)
            """,
            (fy,),
        ).fetchall():
            s_uid = str(r["sender_uid"] or "").strip()
            r_uid = str(r["recv_uid"] or "").strip()
            amt = int(r["amount"] or 0)
            if not s_uid or not r_uid or s_uid == r_uid or amt <= 0 or s_uid not in pol_org_uids:
                continue
            bucket = receiver_agg.setdefault((s_uid, r_uid), [0, 0])
            bucket[0] += 1
            bucket[1] += amt

        now_ts = _utc_now()
        counts: Dict[str, int] = {
            "total_pairs": 0,
            "matched": 0,
            "amount_mismatch": 0,
            "sender_only": 0,
            "receiver_only": 0,
            "below_50k_threshold": 0,
            "counterparty_report_missing": 0,
            "both_parsed_omission_or_ocr_suspect": 0,
            "both_parsed_amount_mismatch": 0,
        }
        all_pairs = sorted(set(sender_agg.keys()) | set(receiver_agg.keys()))
        batch: List[Tuple[Any, ...]] = []
        for s_uid, r_uid in all_pairs:
            s_cnt, s_amt = sender_agg.get((s_uid, r_uid), [0, 0])
            r_cnt, r_amt = receiver_agg.get((s_uid, r_uid), [0, 0])
            diff = s_amt - r_amt
            s_rep = report_by_uid.get(s_uid, (None, None, None))
            r_rep = report_by_uid.get(r_uid, (None, None, None))

            if s_amt > 0 and r_amt > 0 and s_amt == r_amt:
                m_status = "matched"
                triage = "matched"
            elif s_amt > 0 and r_amt > 0:
                m_status = "amount_mismatch"
                triage = "both_parsed_amount_mismatch"
            elif s_amt > 0:
                m_status = "sender_only"
                if s_amt <= 50_000:
                    triage = "below_50k_threshold"
                elif r_rep[0] is None:
                    triage = "counterparty_report_missing"
                else:
                    triage = "both_parsed_omission_or_ocr_suspect"
            else:
                m_status = "receiver_only"
                if r_amt <= 50_000:
                    triage = "below_50k_threshold"
                elif s_rep[0] is None:
                    triage = "counterparty_report_missing"
                else:
                    triage = "both_parsed_omission_or_ocr_suspect"

            counts["total_pairs"] += 1
            counts[m_status] += 1
            if triage != "matched":
                counts[triage] += 1

            batch.append((
                fy,
                s_uid,
                r_uid,
                name_by_uid.get(s_uid, ""),
                name_by_uid.get(r_uid, ""),
                s_rep[0],
                r_rep[0],
                s_rep[1],
                r_rep[1],
                s_rep[2],
                r_rep[2],
                s_cnt,
                s_amt,
                r_cnt,
                r_amt,
                diff,
                m_status,
                triage,
                now_ts,
            ))

        if batch:
            conn.executemany(
                """
                INSERT INTO core_inter_org_reconciliation(
                    fiscal_year, sender_unique_entity_id, receiver_unique_entity_id,
                    sender_name, receiver_name,
                    sender_report_uid, receiver_report_uid,
                    sender_pdf_url, receiver_pdf_url,
                    sender_parse_status, receiver_parse_status,
                    sender_tx_count, sender_amount,
                    receiver_tx_count, receiver_amount,
                    diff_amount, match_status, triage_category, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
        return counts
    finally:
        conn.row_factory = old_row_factory
