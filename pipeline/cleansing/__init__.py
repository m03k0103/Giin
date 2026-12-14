# -*- coding: utf-8 -*-
"""FundMesh OCR data cleansing, entity normalization, and anomaly validation package."""

from .abr_geocoder import (
    AbrGeocoderResolver,
    AbrGeocoderUnavailableError,
    AbrGeocodeResult,
    RequiredResourceUnavailableError,
    parse_abr_json_list,
    parse_abr_json_payload,
)
from .address import (
    AddressResolverProtocol,
    ParsedAddressParts,
    clean_address,
    correct_address_ocr_errors,
)
from .models import CleansedField, CleansedRecord
from .name import clean_name, strip_ocr_edge_symbols
from .occupation import clean_occupation, levenshtein_distance
from .preprocess import preprocess_common
from .validator import validate_records

__all__ = [
    "AbrGeocodeResult",
    "AbrGeocoderResolver",
    "AbrGeocoderUnavailableError",
    "AddressResolverProtocol",
    "CleansedField",
    "CleansedRecord",
    "ParsedAddressParts",
    "RequiredResourceUnavailableError",
    "clean_address",
    "clean_name",
    "clean_occupation",
    "correct_address_ocr_errors",
    "levenshtein_distance",
    "parse_abr_json_list",
    "parse_abr_json_payload",
    "preprocess_common",
    "strip_ocr_edge_symbols",
    "validate_records",
]
