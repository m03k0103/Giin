# -*- coding: utf-8 -*-
"""Post-extraction orchestration: FundMesh cleansing, ABR normalization, and 13-digit unified Entity IDs."""

import json
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

from .db import COUNTERPARTY_FORM_NOS
from .cleansing import AddressResolverProtocol, validate_records
from .entity_id import (
    CorporateNumberResolverProtocol,
    classify_entity_id,
    register_or_get_entity,
)
from .entity_id.nta_web_api import PREF_TO_JIS_CODE

_SUMMARY_SECTIONS = {"その1(表紙)", "その2(収支の総括表)", "その13(支出の総括表)"}
_NON_ENTITY_NAMES = (
    "その他の寄附",
    "の他の寄附",
    "その他の支出",
    "小計",
    "合計",
    "この頁の小計",
    "政治団体の区分",
    "適用期間",
    "第18条の2",
    "第19条の7",
)
_POLITICAL_ORG_KEYWORDS = (
    "政治団体",
    "後援会",
    "支部",
    "連盟",
    "政党",
    "研究会",
    "研究所",
    "懇話会",
    "懇和会",
    "同友会",
    "部会",
    "みんなの会",
    "育てる会",
    "つくる会",
    "創る会",
    "守る会",
    "励ます会",
    "支える会",
    "フォーラム",
    "囲む会",
    "政治資金団体",
    "選挙事務所",
)
_HIGH_SEVERITY_FLAGS = {"CROSS_SAME_ADDR_NEAR_NAME", "OCC_REPEAT_AT_BOUNDARY"}


def enrich_file_rows(
    conn: sqlite3.Connection,
    file_id: int,
    *,
    address_resolver: Optional[AddressResolverProtocol] = None,
    corp_resolver: Optional[CorporateNumberResolverProtocol] = None,
    is_private: bool = True,
    flag_review_on_high_severity: bool = True,
    only_unenriched: bool = False,
) -> Dict[str, int]:
    """Run FundMesh cleansing + 13-digit unified Entity ID assignment on all rows of file_id non-destructively.

    When ``only_unenriched=True``, restricts processing to rows belonging to counterparty
    forms (4, 5, 7, 8, 11, 12, 14, 15, 16, or unknown form) whose cleaned/entity fields
    are still empty, avoiding redundant re-enrichment of previously processed forms.
    """
    er_cols = {r[1] for r in conn.execute("PRAGMA table_info(extracted_rows)").fetchall()}
    sel_page_cat = ", COALESCE(er.page_category, '') AS page_category" if "page_category" in er_cols else ", '' AS page_category"
    pf_row = conn.execute("SELECT file_path FROM pdf_files WHERE file_id = ?", (file_id,)).fetchone()
    fpath = str(pf_row[0]) if pf_row and pf_row[0] else None
    extra_where = ""
    if only_unenriched:
        cp_list = ",".join(str(x) for x in sorted(COUNTERPARTY_FORM_NOS))
        extra_where = (
            f" AND (pj.detected_form_no IS NULL OR pj.detected_form_no IN ({cp_list}))"
            " AND COALESCE(er.entity_id, '') = ''"
            " AND COALESCE(er.cleaned_payer_or_payee, '') = ''"
            " AND COALESCE(er.cleaned_address, '') = ''"
        )
    raw_rows = [
        {**dict(r), "file_path": fpath}
        for r in conn.execute(
            f"""
            SELECT er.row_id, er.file_id, er.page_no, er.section_type, er.item_name, er.amount,
                   er.date_str, er.payer_or_payee, er.address, er.occupation{sel_page_cat}
              FROM extracted_rows er
              LEFT JOIN page_jobs pj ON pj.job_id = er.job_id
             WHERE er.file_id = ?{extra_where}
             ORDER BY er.page_no ASC, er.row_id ASC
            """,
            (file_id,),
        ).fetchall()
    ]
    if not raw_rows:
        return {
            "enriched_rows": 0,
            "assigned_entity_ids": 0,
            "corporation": 0,
            "unidentified_corp": 0,
            "political_org": 0,
            "politician": 0,
            "individual": 0,
            "flagged_rows": 0,
            "review_flagged_pages": 0,
        }

    cleansed_list = validate_records(raw_rows, address_resolver=address_resolver)

    stats: Dict[str, int] = {
        "enriched_rows": len(cleansed_list),
        "assigned_entity_ids": 0,
        "corporation": 0,
        "unidentified_corp": 0,
        "political_org": 0,
        "politician": 0,
        "individual": 0,
        "flagged_rows": 0,
        "review_flagged_pages": 0,
    }
    updates: List[Tuple[str, str, str, str, str, str, str, str, int]] = []
    high_sev_pages: Set[int] = set()

    with conn:
        for orig, cleansed in zip(raw_rows, cleansed_list):
            section_type = cleansed.section_type
            name_field = cleansed.name
            addr_field = cleansed.address
            occ_field = cleansed.occupation

            if cleansed.confidence_flags:
                stats["flagged_rows"] += 1
                if any(f in _HIGH_SEVERITY_FLAGS for f in cleansed.confidence_flags):
                    high_sev_pages.add(cleansed.page_no)

            entity_id = ""
            skip_entity = (
                section_type in _SUMMARY_SECTIONS
                or not name_field.entity_key
                or any(tok in name_field.cleaned_text for tok in _NON_ENTITY_NAMES)
                or "□" in str(orig.get("payer_or_payee") or "")
                or "■" in str(orig.get("payer_or_payee") or "")
                or (orig.get("date_str") is None and not addr_field.entity_key and not name_field.extra.get("is_organization"))
            )
            if not skip_entity:
                page_cat = str(orig.get("page_category") or "").strip()
                item_cat = str(orig.get("item_name") or "").strip()
                is_income_org_section = (
                    ("その5" in section_type)
                    or ("その16" in section_type)
                    or ("法人" in page_cat)
                    or ("政治団体" in page_cat)
                    or ("法人" in item_cat)
                    or ("政治団体" in item_cat)
                )
                is_org = bool(name_field.extra.get("is_organization")) or is_income_org_section
                if is_org and (
                    "政治団体" in page_cat
                    or "その5" in section_type
                    or any(kw in name_field.entity_key for kw in _POLITICAL_ORG_KEYWORDS)
                ):
                    ent_type = "political_org"
                elif is_org:
                    ent_type = "corporation"
                else:
                    ent_type = "individual"

                # Do NOT treat representative names (column H5 on corp/org donation pages) as personal occupation
                occ_key_for_entity = "" if is_org else occ_field.entity_key
                occ_clean_out = "" if is_org else occ_field.cleaned_text

                prefecture = str(addr_field.extra.get("prefecture") or "")
                pref_code = PREF_TO_JIS_CODE.get(prefecture, "00")
                entity_id = register_or_get_entity(
                    conn,
                    entity_type=ent_type,
                    canonical_name=name_field.cleaned_text,
                    entity_key=name_field.entity_key,
                    prefecture=prefecture,
                    address=addr_field.cleaned_text,
                    address_key=addr_field.entity_key,
                    occupation=occ_key_for_entity,
                    pref_code=pref_code,
                    resolver=corp_resolver,
                    is_private=is_private,
                )
                stats["assigned_entity_ids"] += 1
                resolved_cls = classify_entity_id(entity_id)
                stats[resolved_cls] = stats.get(resolved_cls, 0) + 1
            else:
                occ_clean_out = occ_field.cleaned_text

            flags_json = json.dumps(cleansed.confidence_flags, ensure_ascii=False)
            postal = str(addr_field.extra.get("postal_code") or "")
            updates.append(
                (
                    name_field.cleaned_text,
                    name_field.entity_key,
                    addr_field.cleaned_text,
                    addr_field.entity_key,
                    postal,
                    occ_clean_out,
                    entity_id,
                    flags_json,
                    int(orig["row_id"]),
                )
            )

        conn.executemany(
            """
            UPDATE extracted_rows
               SET cleaned_payer_or_payee = ?,
                   payer_entity_key = ?,
                   cleaned_address = ?,
                   address_entity_key = ?,
                   postal_code = ?,
                   cleaned_occupation = ?,
                   entity_id = ?,
                   confidence_flags = ?
             WHERE row_id = ?
            """,
            updates,
        )

        if flag_review_on_high_severity and high_sev_pages:
            placeholders = ",".join("?" for _ in high_sev_pages)
            conn.execute(
                f"UPDATE page_jobs SET needs_review = 1 WHERE file_id = ? AND page_no IN ({placeholders})",
                (file_id, *sorted(high_sev_pages)),
            )
            stats["review_flagged_pages"] = len(high_sev_pages)

    return stats
