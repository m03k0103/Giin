# -*- coding: utf-8 -*-
"""13-digit unified entity ID package for corporations, politicians, political groups, and individuals."""

from .nta_index import DEFAULT_NTA_INDEX_DB_PATH, build_nta_index_from_zip, normalize_corp_key
from .nta_web_api import (
    PREF_TO_JIS_CODE,
    HybridCorporateResolver,
    NtaCorporationRecord,
    NtaWebApiCorporateResolver,
    parse_nta_xml_response,
)
from .registry import (
    allocate_prefixed_id,
    batch_promote_unidentified_corps,
    init_entity_schema,
    promote_or_merge_entity,
    register_or_get_entity,
    resolve_entity_id,
)
from .resolver import CorporateNumberResolverProtocol, LocalNtaCorporateResolver
from .validator import (
    classify_entity_id,
    compute_corporate_check_digit,
    is_valid_corporate_number,
    is_valid_entity_id,
)

__all__ = [
    "CorporateNumberResolverProtocol",
    "DEFAULT_NTA_INDEX_DB_PATH",
    "HybridCorporateResolver",
    "LocalNtaCorporateResolver",
    "NtaCorporationRecord",
    "NtaWebApiCorporateResolver",
    "PREF_TO_JIS_CODE",
    "allocate_prefixed_id",
    "batch_promote_unidentified_corps",
    "build_nta_index_from_zip",
    "classify_entity_id",
    "compute_corporate_check_digit",
    "init_entity_schema",
    "is_valid_corporate_number",
    "is_valid_entity_id",
    "normalize_corp_key",
    "parse_nta_xml_response",
    "promote_or_merge_entity",
    "register_or_get_entity",
    "resolve_entity_id",
]
