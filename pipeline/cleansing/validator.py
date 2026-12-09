# -*- coding: utf-8 -*-
"""Record-level & cross-report anomaly validation for cleansed OCR data (FundMesh)."""

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .address import AddressResolverProtocol, clean_address
from .models import CleansedRecord
from .name import clean_name
from .occupation import clean_occupation, levenshtein_distance

_NON_DETAIL_SECTIONS = {"その1(表紙)", "その2(収支の総括表)", "その13(支出の総括表)"}


def _sort_key(rec: Dict[str, Any], idx: int) -> Tuple[Any, int, int]:
    return (
        rec.get("file_id") if rec.get("file_id") is not None else "",
        int(rec.get("page_no") or 0),
        int(rec.get("row_id") if rec.get("row_id") is not None else idx),
    )


def validate_records(
    records: Iterable[Dict[str, Any]],
    address_resolver: Optional[AddressResolverProtocol] = None,
) -> List[CleansedRecord]:
    """Cleanse all records with page/table boundary guards and detect cross-record near-duplicate entities."""
    materialized = list(records)
    if not materialized:
        return []

    indexed = sorted(enumerate(materialized), key=lambda item: _sort_key(item[1], item[0]))

    cleansed_by_orig_idx: Dict[int, CleansedRecord] = {}
    prev_file_id: Any = object()
    prev_page_no: Optional[int] = None
    prev_section: Optional[str] = None
    prev_clean_occ: Optional[str] = None

    for orig_idx, rec in indexed:
        file_id = rec.get("file_id")
        page_no = int(rec.get("page_no") or 0)
        section_type = str(rec.get("section_type") or "")
        record_id = rec.get("row_id") if rec.get("row_id") is not None else rec.get("record_id", orig_idx)

        is_page_head = (file_id != prev_file_id) or (page_no != prev_page_no)
        is_table_start = (file_id != prev_file_id) or (section_type != prev_section)
        if is_table_start:
            prev_clean_occ = None

        raw_addr = rec.get("address")
        raw_name = rec.get("payer_or_payee") if rec.get("payer_or_payee") is not None else rec.get("name")
        raw_occ = rec.get("occupation")

        is_summary_section = section_type in _NON_DETAIL_SECTIONS
        if address_resolver is not None and hasattr(address_resolver, "set_context"):
            address_resolver.set_context(
                file_id=file_id,
                file_path=rec.get("file_path"),
                page_no=page_no,
                row_id=record_id,
                section_type=section_type,
            )
        try:
            # Summary/cover rows intentionally omit street addresses/occupations; still cleanse fields cleanly
            addr_field = clean_address(raw_addr, resolver=address_resolver) if raw_addr else clean_address("")
        finally:
            if address_resolver is not None and hasattr(address_resolver, "clear_context"):
                address_resolver.clear_context()
        name_field = clean_name(raw_name)
        occ_field = clean_occupation(
            raw_occ,
            prev_occupation=prev_clean_occ,
            is_page_head=is_page_head,
            is_table_start=is_table_start,
        )

        # Suppress noisy missing-address/name flags on summary/cover metadata rows where those columns do not exist
        if is_summary_section:
            if not raw_addr:
                addr_field.confidence_flags = []
            if not raw_name:
                name_field.confidence_flags = []

        combined_flags: List[str] = []
        for f in addr_field.confidence_flags + name_field.confidence_flags + occ_field.confidence_flags:
            if f not in combined_flags:
                combined_flags.append(f)

        cleansed = CleansedRecord(
            record_id=record_id,
            file_id=file_id,
            page_no=page_no,
            section_type=section_type,
            address=addr_field,
            name=name_field,
            occupation=occ_field,
            confidence_flags=combined_flags,
        )
        cleansed_by_orig_idx[orig_idx] = cleansed

        prev_file_id = file_id
        prev_page_no = page_no
        prev_section = section_type
        if occ_field.cleaned_text:
            prev_clean_occ = occ_field.cleaned_text

    ordered_results = [cleansed_by_orig_idx[i] for i in range(len(materialized))]

    # Cross-report entity collision check: same normalized address + name edit distance == 1
    buckets: Dict[Tuple[Any, str], Dict[str, List[CleansedRecord]]] = defaultdict(lambda: defaultdict(list))
    for item in ordered_results:
        addr_key = item.address.entity_key
        name_key = item.name.entity_key
        if not addr_key or not name_key:
            continue
        if "ADDR_NO_MUNICIPALITY" in item.address.confidence_flags or "ADDR_NO_NUMBER" in item.address.confidence_flags:
            continue
        buckets[(item.file_id, addr_key)][name_key].append(item)

    for _bucket_key, by_name in buckets.items():
        name_keys = list(by_name.keys())
        if len(name_keys) < 2:
            continue
        flagged_names = set()
        for i in range(len(name_keys)):
            for j in range(i + 1, len(name_keys)):
                if levenshtein_distance(name_keys[i], name_keys[j]) == 1:
                    flagged_names.add(name_keys[i])
                    flagged_names.add(name_keys[j])
        for nkey in flagged_names:
            for item in by_name[nkey]:
                if "CROSS_SAME_ADDR_NEAR_NAME" not in item.name.confidence_flags:
                    item.name.confidence_flags.append("CROSS_SAME_ADDR_NEAR_NAME")
                if "CROSS_SAME_ADDR_NEAR_NAME" not in item.confidence_flags:
                    item.confidence_flags.append("CROSS_SAME_ADDR_NEAR_NAME")

    return ordered_results
