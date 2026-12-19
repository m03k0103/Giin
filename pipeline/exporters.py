# -*- coding: utf-8 -*-
"""Exporters and security/integrity auditors from SSoT base.db -> political_funds_public.db & seijishikin_donors.js."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from . import keys
from .core_schema import PUBLIC_DB_INDEXES_DDL, PUBLIC_DB_TABLES_DDL, STD_7_ORG_CATEGORIES
from .diet_members_db import build_member_name_db_dict_from_db, load_diet_members_from_db
from .domain import (
    DEFAULT_BASE_DB_PATH,
    DEFAULT_DATA_JS,
    DEFAULT_MEMBER_NAME_DB_JSON,
    DEFAULT_PARTY_COLORS_JSON,
    MECE_4_ORG_CATEGORIES,
    load_party_colors,
)
from .entity_id.validator import is_valid_entity_id
from .io_utils import atomic_write_text as _atomic_write_text
from .io_utils import safe_replace as _safe_replace

_SENSITIVE_COLUMNS = frozenset({"full_address", "payer_address", "payee_address", "private_address_key", "entity_id"})

_EXPORT_TABLE_MAP: Tuple[Tuple[str, str], ...] = (
    ("v_public_prefectures", "prefectures"),
    ("v_public_source_urls", "source_urls"),
    ("v_public_unique_entity_redirects", "unique_entity_redirects"),
    ("v_public_entities", "entities"),
    ("v_public_parties", "parties"),
    ("v_public_politicians", "politicians"),
    ("v_public_organizations", "organizations"),
    ("v_public_org_politician_links", "org_politician_links"),
    ("v_public_org_party_links", "org_party_links"),
    ("v_public_reports", "reports"),
    ("v_public_income_lines", "income_lines"),
    ("v_public_expense_lines", "expense_lines"),
)


# _safe_replace imported from .io_utils


def export_public_db(core_db_path: str, out_db_path: str) -> Dict[str, Any]:
    """Export anonymized v_public_* views from SSoT base.db into a standalone public SQLite DB atomically."""
    if not os.path.exists(core_db_path):
        raise FileNotFoundError(f"SSoT core DB not found: {core_db_path}")

    tmp_path = f"{out_db_path}.tmp"
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    src = sqlite3.connect(f"file:{os.path.abspath(core_db_path)}?mode=ro", uri=True, timeout=60.0)
    dst = sqlite3.connect(tmp_path, timeout=60.0)
    counts: Dict[str, int] = {}
    try:
        dst.execute("PRAGMA journal_mode = OFF;")
        dst.execute("PRAGMA synchronous = OFF;")
        dst.execute("PRAGMA cache_size = -131072;")
        dst.execute("PRAGMA temp_store = MEMORY;")
        dst.executescript(PUBLIC_DB_TABLES_DDL)

        with dst:
            for view_name, table_name in _EXPORT_TABLE_MAP:
                cols = [str(r[1]) for r in dst.execute(f"PRAGMA table_info({table_name})").fetchall()]
                col_list = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                insert_sql = f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders})"

                cur = src.execute(f"SELECT {col_list} FROM {view_name}")
                total = 0
                while True:
                    batch = cur.fetchmany(10000)
                    if not batch:
                        break
                    dst.executemany(insert_sql, batch)
                    total += len(batch)
                counts[table_name] = total

        dst.executescript(PUBLIC_DB_INDEXES_DDL)
    finally:
        dst.close()
        src.close()

    _safe_replace(tmp_path, out_db_path)
    return {
        "out_db_path": out_db_path,
        "bytes": os.path.getsize(out_db_path),
        "counts": counts,
    }


def export_donors_js(
    core_db_path: str,
    out_js_path: str,
    fiscal_year: str = "R7",
) -> Dict[str, Any]:
    """Export R7-only window.SEIJISHIKIN_DONORS JS from SSoT v_public_* views atomically."""
    if not os.path.exists(core_db_path):
        raise FileNotFoundError(f"SSoT core DB not found: {core_db_path}")

    fy = keys.fiscal_year_code(fiscal_year)
    fy_label = keys.fiscal_year_label(fy)
    conn = sqlite3.connect(f"file:{os.path.abspath(core_db_path)}?mode=ro", uri=True, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT
                l.donor_unique_entity_id AS donor_uid,
                l.donor_type,
                MAX(l.payer_name) AS donor_name,
                MAX(l.payer_prefecture) AS prefecture,
                MAX(l.occupation_category) AS occupation_category,
                p.diet_member_id,
                p.party,
                o.org_name,
                SUM(l.amount) AS total_amount,
                COUNT(*) AS gift_count
            FROM v_public_income_lines l
            JOIN v_public_reports r ON r.report_uid = l.report_uid
            JOIN v_public_organizations o ON o.unique_entity_id = r.org_unique_entity_id
            JOIN v_public_org_politician_links opl
              ON opl.org_unique_entity_id = o.unique_entity_id
             AND (opl.fiscal_year = r.fiscal_year OR opl.fiscal_year = '')
            JOIN v_public_politicians p ON p.unique_entity_id = opl.politician_unique_entity_id
            WHERE r.fiscal_year = ?
              AND l.is_other_aggregate = 0
              AND l.donor_unique_entity_id != ''
              AND COALESCE(p.diet_member_id, '') != ''
            GROUP BY l.donor_unique_entity_id, l.donor_type, p.diet_member_id, p.party, o.unique_entity_id, o.org_name
            ORDER BY total_amount DESC, donor_name ASC
            """,
            (fy,),
        ).fetchall()
    finally:
        conn.close()

    by_donor: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        duid = str(r["donor_uid"])
        entry = by_donor.get(duid)
        if entry is None:
            entry = {
                "k": duid,
                "t": str(r["donor_type"]),
                "n": str(r["donor_name"] or ""),
                "p": str(r["prefecture"] or ""),
                "o": str(r["occupation_category"] or ""),
                "total": 0,
                "gifts": [],
            }
            by_donor[duid] = entry
        amt = int(r["total_amount"] or 0)
        entry["total"] += amt
        entry["gifts"].append(
            {
                "mid": str(r["diet_member_id"]),
                "party": str(r["party"] or ""),
                "org": str(r["org_name"] or ""),
                "amt": amt,
                "cnt": int(r["gift_count"] or 1),
            }
        )

    donors_list = sorted(by_donor.values(), key=lambda x: (-x["total"], x["n"]))
    payload = {
        "fiscal_year": fy,
        "default_year": fy_label,
        "available_years": [fy_label],
        "donor_count": len(donors_list),
        "gift_row_count": len(rows),
        "privacy_note": "詳細住所は非公開用正本DBのみに保持し、公開データでは都道府県のみ掲載しています。",
        "donors": donors_list,
        "years": {
            fy_label: {
                "fiscal_year": fy,
                "fiscal_year_label": fy_label,
                "donor_count": len(donors_list),
                "gift_row_count": len(rows),
            }
        },
    }

    js_body = "window.SEIJISHIKIN_DONORS = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    tmp_path = f"{out_js_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(js_body)
    _safe_replace(tmp_path, out_js_path)

    return {
        "fiscal_year": fy,
        "available_years": [fy_label],
        "donor_count": len(donors_list),
        "gift_row_count": len(rows),
        "out_js_path": out_js_path,
        "bytes": os.path.getsize(out_js_path),
    }


def _fiscal_year_sort_key(fy_code: str) -> Tuple[int, str]:
    m = re.search(r"(\d+)", str(fy_code or ""))
    return (int(m.group(1)) if m else 0, str(fy_code or ""))


def export_summary_js(
    core_db_path: str,
    out_js_path: str,
    fiscal_years: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Export window.SEIJISHIKIN_DATA JS directly from SSoT base.db v_public_* views (national + 47 prefectures, excluding party HQ)."""
    if not os.path.exists(core_db_path):
        raise FileNotFoundError(f"SSoT core DB not found: {core_db_path}")

    target_fys: Optional[Set[str]] = None
    if fiscal_years is not None:
        target_fys = {keys.fiscal_year_code(fy) for fy in fiscal_years if str(fy or "").strip()}

    conn = sqlite3.connect(f"file:{os.path.abspath(core_db_path)}?mode=ro", uri=True, timeout=60.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT
                r.report_uid,
                r.fiscal_year,
                r.fiscal_year_label,
                r.income_current_year,
                r.total_expense,
                r.verified_status,
                r.source_pdf_name,
                r.pdf_url,
                o.unique_entity_id AS org_uid,
                o.org_name,
                o.org_category,
                o.pref_code,
                p.diet_member_id
            FROM v_public_reports r
            JOIN v_public_organizations o ON o.unique_entity_id = r.org_unique_entity_id
            JOIN v_public_org_politician_links opl
              ON opl.org_unique_entity_id = o.unique_entity_id
             AND (opl.fiscal_year = r.fiscal_year OR opl.fiscal_year = '')
            JOIN v_public_politicians p ON p.unique_entity_id = opl.politician_unique_entity_id
            WHERE COALESCE(p.diet_member_id, '') != ''
              AND o.org_category != '政党'
              AND NOT EXISTS (
                  SELECT 1
                  FROM v_public_org_party_links pl
                  WHERE pl.org_unique_entity_id = o.unique_entity_id
                    AND pl.is_headquarters = 1
              )
            ORDER BY r.fiscal_year DESC, p.diet_member_id ASC, o.pref_code ASC, o.org_name ASC, r.report_uid ASC
            """
        ).fetchall()
    finally:
        conn.close()

    by_fy_member_rows: Dict[str, Dict[str, List[Tuple[str, Dict[str, Any]]]]] = {}
    seen_keys: Set[Tuple[str, str, str, int]] = set()
    fy_labels: Dict[str, str] = {}

    for r in rows:
        fy_code = keys.fiscal_year_code(str(r["fiscal_year"] or ""))
        if target_fys is not None and fy_code not in target_fys:
            continue
        mid = str(r["diet_member_id"] or "").strip()
        org_uid = str(r["org_uid"] or "").strip()
        rep_uid = int(r["report_uid"])
        dedup_key = (fy_code, mid, org_uid, rep_uid)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        fy_labels[fy_code] = str(r["fiscal_year_label"] or "").strip() or keys.fiscal_year_label(fy_code)
        raw_url = str(r["pdf_url"] or "").strip()
        safe_url = raw_url if raw_url.startswith(("http://", "https://")) else ""
        org_entry = {
            "org_name": str(r["org_name"] or ""),
            "pref_code": str(r["pref_code"] or "00"),
            "org_category": str(r["org_category"] or ""),
            "income": int(r["income_current_year"] or 0),
            "expenditure": int(r["total_expense"] or 0),
            "verified": str(r["verified_status"] or ""),
            "pdf_filename": str(r["source_pdf_name"] or ""),
            "source_url": safe_url,
        }
        by_fy_member_rows.setdefault(fy_code, {}).setdefault(mid, []).append((org_uid, org_entry))

    if not by_fy_member_rows:
        fallback_fy = sorted(target_fys, key=_fiscal_year_sort_key, reverse=True)[0] if target_fys else "R7"
        by_fy_member_rows[fallback_fy] = {}
        fy_labels[fallback_fy] = keys.fiscal_year_label(fallback_fy)

    jst = timezone(timedelta(hours=9))
    now_iso = datetime.now(jst).isoformat(timespec="seconds")
    ordered_fys = sorted(by_fy_member_rows.keys(), key=_fiscal_year_sort_key, reverse=True)

    years_map: Dict[str, Dict[str, Any]] = {}
    available_years: List[str] = []
    for fy_code in ordered_fys:
        fy_label = fy_labels[fy_code]
        available_years.append(fy_label)
        member_rows = by_fy_member_rows[fy_code]
        by_member_id: Dict[str, Dict[str, Any]] = {}
        distinct_orgs: Set[str] = set()
        for mid in sorted(member_rows.keys()):
            items = member_rows[mid]
            orgs_out: List[Dict[str, Any]] = []
            tot_inc = 0
            tot_exp = 0
            for org_uid, org_entry in items:
                distinct_orgs.add(org_uid)
                orgs_out.append(org_entry)
                tot_inc += int(org_entry["income"])
                tot_exp += int(org_entry["expenditure"])
            by_member_id[mid] = {
                "total_income": tot_inc,
                "total_expenditure": tot_exp,
                "org_count": len(orgs_out),
                "orgs": orgs_out,
            }

        years_map[fy_label] = {
            "fiscal_year": fy_label,
            "short_label": fy_code,
            "release_id": "",
            "source": f"総務省および都道府県選挙管理委員会公表 政治資金収支報告書（{fy_label}分・基本DB正本出力）",
            "source_url": "",
            "note": "総務省および都道府県選挙管理委員会公表の政治資金収支報告書（政党本部を除く関係政治団体）に基づく集計です。",
            "last_updated": now_iso,
            "matched_member_count": len(by_member_id),
            "matched_org_count": len(distinct_orgs),
            "by_member_id": by_member_id,
        }

    default_label = available_years[0]
    default_block = years_map[default_label]
    payload: Dict[str, Any] = {
        "default_year": default_label,
        "available_years": available_years,
        "fiscal_year": default_block["fiscal_year"],
        "short_label": default_block["short_label"],
        "release_id": default_block["release_id"],
        "source": default_block["source"],
        "source_url": default_block["source_url"],
        "note": default_block["note"],
        "last_updated": now_iso,
        "matched_member_count": default_block["matched_member_count"],
        "matched_org_count": default_block["matched_org_count"],
        "by_member_id": default_block["by_member_id"],
        "years": years_map,
    }

    js_body = "window.SEIJISHIKIN_DATA = " + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n"
    _atomic_write_text(out_js_path, js_body, encoding="utf-8", newline="\n")

    return {
        "available_years": available_years,
        "default_year": default_label,
        "matched_member_count": default_block["matched_member_count"],
        "matched_org_count": default_block["matched_org_count"],
        "out_js_path": out_js_path,
        "bytes": os.path.getsize(out_js_path),
    }


def audit_ssot_and_public_db(
    core_db_path: str,
    public_db_path: str,
    pre_entity_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Run all Stage 2 privacy, key-integrity, R7-only, non-reallocation, and HQ audits."""
    core = sqlite3.connect(f"file:{os.path.abspath(core_db_path)}?mode=ro", uri=True, timeout=60.0)
    pub = sqlite3.connect(f"file:{os.path.abspath(public_db_path)}?mode=ro", uri=True, timeout=60.0)
    try:
        # 1. Public DB must omit sensitive columns and raw internal entity_id columns
        pub_tables = [r[0] for r in pub.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        for tbl in pub_tables:
            cols = {c[1] for c in pub.execute(f"PRAGMA table_info({tbl})").fetchall()}
            leaked = cols & _SENSITIVE_COLUMNS
            if leaked:
                raise AssertionError(f"[AUDIT-FAIL] Forbidden sensitive/raw column(s) in public.db {tbl}: {sorted(leaked)}")

        # 2. Individual rows must not leak office_address
        indiv_inc_addr = int(
            pub.execute(
                "SELECT COUNT(*) FROM income_lines WHERE donor_type='個人' AND TRIM(COALESCE(office_address,''))!=''"
            ).fetchone()[0]
        )
        indiv_exp_addr = int(
            pub.execute(
                "SELECT COUNT(*) FROM expense_lines WHERE recipient_type='個人' AND TRIM(COALESCE(office_address,''))!=''"
            ).fetchone()[0]
        )
        if indiv_inc_addr > 0 or indiv_exp_addr > 0:
            raise AssertionError(
                f"[AUDIT-FAIL] Non-empty office_address on individuals in public.db: inc={indiv_inc_addr}, exp={indiv_exp_addr}"
            )

        # 3. MECE 4 org_category check in core & public (Track [DP-FM-MECE-Org-Category])
        ph_cat = ",".join("?" for _ in MECE_4_ORG_CATEGORIES)
        non_std_core = int(
            core.execute(
                f"SELECT COUNT(*) FROM core_organizations WHERE org_category NOT IN ({ph_cat})",
                tuple(MECE_4_ORG_CATEGORIES),
            ).fetchone()[0]
        )
        non_std_pub = int(
            pub.execute(
                f"SELECT COUNT(*) FROM organizations WHERE org_category NOT IN ({ph_cat})",
                tuple(MECE_4_ORG_CATEGORIES),
            ).fetchone()[0]
        )
        if non_std_core > 0 or non_std_pub > 0:
            raise AssertionError(f"[AUDIT-FAIL] Non-MECE org_category: core={non_std_core}, pub={non_std_pub}")

        # 4. pdf_url integrity (never leak local paths)
        for label, c_chk, tbl in (("core", core, "core_reports"), ("public", pub, "reports")):
            leaked_url = int(
                c_chk.execute(
                    f"SELECT COUNT(*) FROM {tbl} WHERE COALESCE(pdf_url,'') <> '' AND pdf_url NOT LIKE 'http%'"
                ).fetchone()[0]
            )
            if leaked_url > 0:
                raise AssertionError(f"[AUDIT-FAIL] Local path leaked into {label}.{tbl}.pdf_url: {leaked_url}")

        # 5. R6 discarded: public.db reports must contain only R7
        non_r7_rep = int(pub.execute("SELECT COUNT(*) FROM reports WHERE fiscal_year != 'R7'").fetchone()[0])
        if non_r7_rep > 0:
            raise AssertionError(f"[AUDIT-FAIL] Unexpected non-R7 rows in public.db reports: {non_r7_rep}")

        # 6. Zero empty/invalid counterparty entity_id on non-aggregate lines in core & public
        for tbl, col in (("core_income_lines", "donor_entity_id"), ("core_expense_lines", "payee_entity_id")):
            bad = 0
            for (eid,) in core.execute(f"SELECT DISTINCT {col} FROM {tbl} WHERE is_other_aggregate = 0").fetchall():
                if not eid or not is_valid_entity_id(str(eid)):
                    bad += 1
            if bad > 0:
                raise AssertionError(f"[AUDIT-FAIL] {tbl}.{col} has {bad} empty/invalid entity_id value(s) (non-aggregate)")

        for tbl, col in (("income_lines", "donor_unique_entity_id"), ("expense_lines", "payee_unique_entity_id")):
            bad_pub = int(
                pub.execute(
                    f"SELECT COUNT(*) FROM {tbl} WHERE is_other_aggregate = 0 AND TRIM(COALESCE({col},'')) = ''"
                ).fetchone()[0]
            )
            if bad_pub > 0:
                raise AssertionError(f"[AUDIT-FAIL] public.{tbl}.{col} has {bad_pub} empty unique_entity_id rows")

        # 7. All entities clustered 1-hop & no existing entity_id lost/reallocated
        unclustered = int(
            core.execute(
                "SELECT COUNT(*) FROM entities e LEFT JOIN entity_clusters c ON c.entity_id = e.entity_id WHERE c.entity_id IS NULL"
            ).fetchone()[0]
        )
        if unclustered > 0:
            raise AssertionError(f"[AUDIT-FAIL] {unclustered} entities missing from entity_clusters")

        chained_clusters = int(
            core.execute(
                """
                SELECT COUNT(*) FROM entity_clusters c
                WHERE c.unique_entity_id IN (SELECT old_unique_entity_id FROM unique_entity_redirects)
                """
            ).fetchone()[0]
        )
        if chained_clusters > 0:
            raise AssertionError(f"[AUDIT-FAIL] {chained_clusters} entity_clusters rows still point to redirected IDs")

        if pre_entity_ids:
            post_ids = {r[0] for r in core.execute("SELECT entity_id FROM entities").fetchall()}
            lost = pre_entity_ids - post_ids
            if lost:
                raise AssertionError(f"[AUDIT-FAIL] {len(lost)} pre-existing entity_ids were lost/reallocated!")

        # 8. Party HQ diagnostics
        hq_rows = core.execute(
            """
            SELECT p.party_name, o.org_name, o.org_category, r.report_uid,
                   r.total_income, r.total_expense, l.is_headquarters
              FROM core_org_party_links l
              JOIN core_parties p ON p.entity_id = l.party_entity_id
              JOIN core_organizations o ON o.entity_id = l.org_entity_id
              LEFT JOIN core_reports r ON r.org_entity_id = o.entity_id
             WHERE l.is_headquarters = 1
             ORDER BY p.party_name
            """
        ).fetchall()

        inc_tot = core.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM core_income_lines").fetchone()
        exp_tot = core.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM core_expense_lines").fetchone()
        rep_cnt = int(core.execute("SELECT COUNT(*) FROM core_reports").fetchone()[0])
        summary_discrepancy = compute_summary_discrepancy_metrics(pub)

        return {
            "core_db_size_mb": round(os.path.getsize(core_db_path) / (1024 * 1024), 2),
            "public_db_size_mb": round(os.path.getsize(public_db_path) / (1024 * 1024), 2),
            "core_reports": rep_cnt,
            "core_income_lines": int(inc_tot[0]),
            "core_income_sum": int(inc_tot[1]),
            "core_expense_lines": int(exp_tot[0]),
            "core_expense_sum": int(exp_tot[1]),
            "public_reports": int(pub.execute("SELECT COUNT(*) FROM reports").fetchone()[0]),
            "public_entities": int(pub.execute("SELECT COUNT(*) FROM entities").fetchone()[0]),
            "public_income_lines": int(pub.execute("SELECT COUNT(*) FROM income_lines").fetchone()[0]),
            "public_expense_lines": int(pub.execute("SELECT COUNT(*) FROM expense_lines").fetchone()[0]),
            "summary_discrepancy": summary_discrepancy,
            "hq_links_count": len(hq_rows),
            "hq_summary": [
                {
                    "party": r[0],
                    "org_name": r[1],
                    "org_category": r[2],
                    "report_uid": r[3],
                    "total_income": r[4],
                    "total_expense": r[5],
                }
                for r in hq_rows
            ],
        }
    finally:
        pub.close()
        core.close()


AMOUNT_DISCREPANCY_BUCKETS: Tuple[str, ...] = (
    "100億円以上",
    "10億～100億円未満",
    "1億～10億円未満",
    "1,000万～1億円未満",
    "100万～1,000万円未満",
    "10万～100万円未満",
    "10万円未満",
    "0円完全一致",
)

RATIO_DISCREPANCY_BUCKETS: Tuple[str, ...] = (
    "1000倍～以上",
    "100倍～1000倍未満",
    "10倍～100倍未満",
    "100%～10倍未満",
    "10%～100%未満",
    "1%～10%未満",
    "1%未満",
    "0%完全一致",
)

_INCOME_BREAKDOWN_COLS: Tuple[str, ...] = (
    "dues_amount",
    "donation_individual",
    "donation_corp",
    "donation_political_org",
    "donation_anonymous",
    "business_income_total",
    "loan_income_total",
    "grant_income_total",
    "other_income_total",
)


def _classify_amount_bucket(diff: int) -> str:
    if diff == 0:
        return "0円完全一致"
    if diff >= 10_000_000_000:
        return "100億円以上"
    if diff >= 1_000_000_000:
        return "10億～100億円未満"
    if diff >= 100_000_000:
        return "1億～10億円未満"
    if diff >= 10_000_000:
        return "1,000万～1億円未満"
    if diff >= 1_000_000:
        return "100万～1,000万円未満"
    if diff >= 100_000:
        return "10万～100万円未満"
    return "10万円未満"


def _classify_ratio_bucket(rate: float) -> str:
    if rate == 0.0:
        return "0%完全一致"
    if rate >= 1000.0:
        return "1000倍～以上"
    if rate >= 100.0:
        return "100倍～1000倍未満"
    if rate >= 10.0:
        return "10倍～100倍未満"
    if rate >= 1.0:
        return "100%～10倍未満"
    if rate >= 0.10:
        return "10%～100%未満"
    if rate >= 0.01:
        return "1%～10%未満"
    return "1%未満"


def _calc_discrepancy_ratio(total_val: int, breakdown_sum: int) -> float:
    diff = abs(total_val - breakdown_sum)
    if diff == 0:
        return 0.0
    if total_val <= 0:
        return math.inf
    return diff / float(total_val)


def compute_summary_discrepancy_metrics(pub_conn: sqlite3.Connection) -> Dict[str, Any]:
    """Compute summary vs breakdown discrepancy amount & ratio range distributions from reports table."""
    cols = {str(r[1]) for r in pub_conn.execute("PRAGMA table_info(reports)").fetchall()}
    avail_inc = [c for c in _INCOME_BREAKDOWN_COLS if c in cols]
    has_ord = "ordinary_expense_total" in cols
    has_pol = "political_expense_total" in cols

    sel_cols = ["income_current_year", "total_expense"] + avail_inc
    if has_ord:
        sel_cols.append("ordinary_expense_total")
    if has_pol:
        sel_cols.append("political_expense_total")

    rows = pub_conn.execute(f"SELECT {', '.join(sel_cols)} FROM reports").fetchall()

    amt_counts = {axis: {k: 0 for k in AMOUNT_DISCREPANCY_BUCKETS} for axis in ("max", "inc", "exp")}
    ratio_counts = {axis: {k: 0 for k in RATIO_DISCREPANCY_BUCKETS} for axis in ("max", "inc", "exp")}
    inf_counts = {"max": 0, "inc": 0, "exp": 0}
    eq_100pct_counts = {"max": 0, "inc": 0, "exp": 0}
    exact_zero = 0
    inc_mismatch = 0
    exp_mismatch = 0
    max_diff_yen = 0

    for row in rows:
        ic = int(row[0] or 0)
        et = int(row[1] or 0)
        offset = 2
        ib = sum(int(row[offset + i] or 0) for i in range(len(avail_inc)))
        offset += len(avail_inc)
        eb_ord = int(row[offset] or 0) if has_ord else 0
        if has_ord:
            offset += 1
        eb_pol = int(row[offset] or 0) if has_pol else 0
        eb = eb_ord + eb_pol

        inc_diff = abs(ic - ib)
        exp_diff = abs(et - eb)
        max_diff = max(inc_diff, exp_diff)
        if max_diff > max_diff_yen:
            max_diff_yen = max_diff
        if inc_diff > 0:
            inc_mismatch += 1
        if exp_diff > 0:
            exp_mismatch += 1
        if max_diff == 0:
            exact_zero += 1

        ir = _calc_discrepancy_ratio(ic, ib)
        er = _calc_discrepancy_ratio(et, eb)
        mr = max(ir, er)

        for axis, d_val, r_val in (("max", max_diff, mr), ("inc", inc_diff, ir), ("exp", exp_diff, er)):
            amt_counts[axis][_classify_amount_bucket(d_val)] += 1
            ratio_counts[axis][_classify_ratio_bucket(r_val)] += 1
            if math.isinf(r_val):
                inf_counts[axis] += 1
            elif r_val == 1.0:
                eq_100pct_counts[axis] += 1

    total_reports = len(rows)
    return {
        "total_reports": total_reports,
        "exact_zero": exact_zero,
        "either_mismatch": total_reports - exact_zero,
        "inc_mismatch": inc_mismatch,
        "exp_mismatch": exp_mismatch,
        "max_diff_yen": max_diff_yen,
        "amount_ranges": amt_counts,
        "ratio_ranges": {
            **ratio_counts,
            "inf_count": inf_counts,
            "eq_100pct_count": eq_100pct_counts,
        },
    }


def export_party_colors_js(
    out_js_path: str,
    palette_path: Optional[str] = None,
) -> Dict[str, Any]:
    """[DP] 政党別カラー定義 JSON SSoT から [GI] 向け party_colors.js をアトミック生成する。"""
    source_path = palette_path or DEFAULT_PARTY_COLORS_JSON
    color_map = load_party_colors(source_path)
    header = (
        "// 政党別カラーパレット（Data Platform 管理 SSoT から自動生成 / Giin 向け出力）\n"
        "// Python (json.loads) および ブラウザ (<script> / file://) の双方から参照するため、\n"
        "// 右辺は厳密な JSON オブジェクト形式を維持すること。\n"
    )
    js_body = f"{header}window.PARTY_COLOR_MAP = {json.dumps(color_map, ensure_ascii=False, indent=4)};\n"
    _atomic_write_text(out_js_path, js_body)
    return {
        "source_json": str(source_path),
        "out_js_path": str(out_js_path),
        "party_key_count": len(color_map),
        "bytes": os.path.getsize(out_js_path),
    }


def export_data_js(
    base_db_path: str,
    out_js_path: str,
) -> Dict[str, Any]:
    """[DP] Export window.DIET_DATA (data.js) atomically from base.db (base_diet_members + base_diet_meta)."""
    if not base_db_path or not os.path.exists(base_db_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required base.db not found: {base_db_path}")
    conn = sqlite3.connect(base_db_path, timeout=60.0)
    try:
        payload = load_diet_members_from_db(conn)
    finally:
        conn.close()
    members = payload.get("members") or []
    if not members:
        raise RuntimeError(f"[FAIL-FAST] base_diet_members is empty in base.db: {base_db_path}")
    js_body = f"window.DIET_DATA = {json.dumps(payload, ensure_ascii=False, indent=2)};\n"
    _atomic_write_text(out_js_path, js_body)
    return {
        "out_js_path": str(out_js_path),
        "member_count": len(members),
        "bytes": os.path.getsize(out_js_path),
    }


def export_member_name_db_json(
    base_db_path: str,
    out_json_path: str,
) -> Dict[str, Any]:
    """[DP] Export member_name_db.json atomically from base.db (base_diet_members + base_diet_member_aliases)."""
    if not base_db_path or not os.path.exists(base_db_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required base.db not found: {base_db_path}")
    conn = sqlite3.connect(base_db_path, timeout=60.0)
    try:
        db_obj = build_member_name_db_dict_from_db(conn)
    finally:
        conn.close()
    _atomic_write_text(out_json_path, json.dumps(db_obj, ensure_ascii=False, indent=2) + "\n")
    return {
        "out_json_path": str(out_json_path),
        "total_members": int(db_obj.get("total_members", 0)),
        "lookup_key_count": len(db_obj.get("lookup_index") or {}),
        "bytes": os.path.getsize(out_json_path),
    }


def _main(argv: Optional[Sequence[str]] = None) -> int:
    if sys.platform == "win32":
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Export SSoT outputs from base.db v_public_* views")
    parser.add_argument(
        "--base-db",
        default=DEFAULT_BASE_DB_PATH,
        help="Path to SSoT base.db",
    )
    parser.add_argument("--summary-js", default="", help="Output path for seijishikin_summary.js")
    parser.add_argument("--donors-js", default="", help="Output path for seijishikin_donors.js")
    parser.add_argument("--party-colors-js", default="", help="Output path for party_colors.js")
    parser.add_argument("--data-js", default="", help="Output path for data.js (window.DIET_DATA)")
    parser.add_argument("--member-name-db", default="", help="Output path for data/giin/member_name_db.json")
    parser.add_argument("--public-db", default="", help="Output path for political_funds_public.db")
    parser.add_argument(
        "--audit-discrepancy",
        action="store_true",
        help="Compute summary discrepancy amount and ratio range metrics from --public-db (or exported DB)",
    )
    parser.add_argument(
        "--fiscal-year",
        action="append",
        dest="fiscal_years",
        default=None,
        help="Optional fiscal year filter (e.g. R7). Omit for summary_js to export all years in base.db.",
    )
    args = parser.parse_args(argv)

    if not any((args.summary_js, args.donors_js, args.party_colors_js, args.data_js, args.member_name_db, args.public_db, args.audit_discrepancy)):
        parser.error(
            "Specify at least one output or action: --summary-js, --donors-js, --party-colors-js, --data-js, --member-name-db, --public-db, or --audit-discrepancy"
        )

    results: Dict[str, Any] = {}
    export_only_public = args.public_db and (
        not args.audit_discrepancy
        or not os.path.exists(args.public_db)
        or any((args.summary_js, args.donors_js, args.party_colors_js, args.data_js, args.member_name_db))
    )
    if export_only_public:
        results["public_db"] = export_public_db(args.base_db, args.public_db)
    if args.donors_js:
        fy_donors = args.fiscal_years[0] if args.fiscal_years else "R7"
        results["donors_js"] = export_donors_js(args.base_db, args.donors_js, fiscal_year=fy_donors)
    if args.summary_js:
        results["summary_js"] = export_summary_js(args.base_db, args.summary_js, fiscal_years=args.fiscal_years)
    if args.party_colors_js:
        results["party_colors_js"] = export_party_colors_js(args.party_colors_js)
    if args.data_js:
        results["data_js"] = export_data_js(args.base_db, args.data_js)
    if args.member_name_db:
        results["member_name_db"] = export_member_name_db_json(args.base_db, args.member_name_db)
    if args.audit_discrepancy:
        target_pub = args.public_db or str(Path(__file__).resolve().parents[1] / "data" / "political_funds_public.db")
        if not os.path.exists(target_pub):
            raise FileNotFoundError(f"[FAIL-FAST] Required public DB not found for --audit-discrepancy: {target_pub}")
        pub_conn = sqlite3.connect(target_pub, timeout=30.0)
        try:
            results["summary_discrepancy"] = compute_summary_discrepancy_metrics(pub_conn)
        finally:
            pub_conn.close()

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
