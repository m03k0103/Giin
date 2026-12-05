# -*- coding: utf-8 -*-
"""FundMesh OCR data cleansing, entity normalization, and anomaly validation package."""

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
    "AddressResolverProtocol",
    "CleansedField",
    "CleansedRecord",
    "DefaultAdminAddressResolver",
    "ParsedAddressParts",
    "clean_address",
    "clean_name",
    "clean_occupation",
    "levenshtein_distance",
    "preprocess_common",
    "validate_records",
]
