# -*- coding: utf-8 -*-
"""Post-extraction orchestration: FundMesh cleansing, ABR normalization, and 13-digit unified Entity IDs."""

import json
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple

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
) -> Dict[str, int]:
    """Run FundMesh cleansing + 13-digit unified Entity ID assignment on all rows of file_id non-destructively."""
    raw_rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT row_id, file_id, page_no, section_type, item_name, amount,
                   date_str, payer_or_payee, address, occupation
              FROM extracted_rows
             WHERE file_id = ?
             ORDER BY page_no ASC, row_id ASC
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
                is_org = bool(name_field.extra.get("is_organization"))
                if is_org and any(kw in name_field.entity_key for kw in _POLITICAL_ORG_KEYWORDS):
                    ent_type = "political_org"
                elif is_org:
                    ent_type = "corporation"
                else:
                    ent_type = "individual"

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
                    occupation=occ_field.entity_key,
                    pref_code=pref_code,
                    resolver=corp_resolver,
                    is_private=is_private,
                )
                stats["assigned_entity_ids"] += 1
                resolved_cls = classify_entity_id(entity_id)
                stats[resolved_cls] = stats.get(resolved_cls, 0) + 1

            flags_json = json.dumps(cleansed.confidence_flags, ensure_ascii=False)
            postal = str(addr_field.extra.get("postal_code") or "")
            updates.append(
                (
                    name_field.cleaned_text,
                    name_field.entity_key,
                    addr_field.cleaned_text,
                    addr_field.entity_key,
                    postal,
                    occ_field.cleaned_text,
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
