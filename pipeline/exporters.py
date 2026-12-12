# -*- coding: utf-8 -*-
"""Exporters and security/integrity auditors from SSoT base.db -> political_funds_public.db & seijishikin_donors.js."""

import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

import political_funds_db as pfdb

from . import keys
from .core_schema import PUBLIC_DB_DDL, STD_7_ORG_CATEGORIES
from .entity_id.validator import is_valid_entity_id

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


def _safe_replace(tmp_path: str, dst_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    os.replace(tmp_path, dst_path)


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
        dst.executescript(PUBLIC_DB_DDL)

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

        # 3. Canonical 7 org_category check in core & public
        ph_cat = ",".join("?" for _ in STD_7_ORG_CATEGORIES)
        non_std_core = int(
            core.execute(
                f"SELECT COUNT(*) FROM core_organizations WHERE org_category NOT IN ({ph_cat})",
                tuple(STD_7_ORG_CATEGORIES),
            ).fetchone()[0]
        )
        non_std_pub = int(
            pub.execute(
                f"SELECT COUNT(*) FROM organizations WHERE org_category NOT IN ({ph_cat})",
                tuple(STD_7_ORG_CATEGORIES),
            ).fetchone()[0]
        )
        if non_std_core > 0 or non_std_pub > 0:
            raise AssertionError(f"[AUDIT-FAIL] Non-standard org_category: core={non_std_core}, pub={non_std_pub}")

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
            for (eid,) in core.execute(f"SELECT {col} FROM {tbl} WHERE is_other_aggregate = 0").fetchall():
                if not eid or not is_valid_entity_id(str(eid)):
                    bad += 1
            if bad > 0:
                raise AssertionError(f"[AUDIT-FAIL] {tbl}.{col} has {bad} empty/invalid entity_id rows (non-aggregate)")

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
