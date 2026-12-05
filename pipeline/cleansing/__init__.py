# -*- coding: utf-8 -*-
"""FundMesh OCR data cleansing, entity normalization, and anomaly validation package."""

from .abr_geocoder import (
    AbrGeocoderResolver,
    AbrGeocodeResult,
    parse_abr_json_list,
    parse_abr_json_payload,
)
from .address import (
    AddressResolverProtocol,
    DefaultAdminAddressResolver,
    ParsedAddressParts,
    clean_address,
)
from .models import CleansedField, CleansedRecord
from .name import clean_name
from .occupation import clean_occupation, levenshtein_distance
from .preprocess import preprocess_common
from .validator import validate_records

__all__ = [
    "AbrGeocodeResult",
    "AbrGeocoderResolver",
    "AddressResolverProtocol",
    "CleansedField",
    "CleansedRecord",
    "DefaultAdminAddressResolver",
    "ParsedAddressParts",
    "clean_address",
    "clean_name",
    "clean_occupation",
    "levenshtein_distance",
    "parse_abr_json_list",
    "parse_abr_json_payload",
    "preprocess_common",
    "validate_records",
]
