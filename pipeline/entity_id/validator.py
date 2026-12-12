# -*- coding: utf-8 -*-
"""13-digit unified entity ID format validation and National Tax Agency check-digit calculation."""

import re

# Note: 'D' prefix is shared with political parties (entity_type='party');
# semantic distinction between political_org and party is stored in entities.entity_type.
_ENTITY_TYPE_BY_PREFIX = {
    "D": "political_org",
    "U": "unidentified_corp",
    "M": "politician",
    "P": "individual",
}

_PREFIXED_ID_RE = re.compile(r"^[DUMP]\d{12}$")
_CORP_NUM_RE = re.compile(r"^[1-9]\d{12}$")


def compute_corporate_check_digit(base12: str) -> str:
    """Compute the NTA check digit for the 12-digit base of a Japanese corporate number.

    Formula: let positions n = 1..12 from rightmost digit of base12.
      check = 9 - (sum(d_n * (1 if n is odd else 2)) % 9)
    """
    if not re.fullmatch(r"\d{12}", base12 or ""):
        raise ValueError(f"base12 must be exactly 12 digits, got: {base12!r}")
    total = 0
    for n, ch in enumerate(reversed(base12), start=1):
        weight = 1 if (n % 2 == 1) else 2
        total += int(ch) * weight
    return str(9 - (total % 9))


def is_valid_corporate_number(value: str) -> bool:
    """Return True if value is a structurally valid 13-digit NTA corporate number with matching check digit."""
    s = (value or "").strip()
    if not _CORP_NUM_RE.match(s):
        return False
    expected_cd = compute_corporate_check_digit(s[1:])
    return s[0] == expected_cd


def is_valid_entity_id(value: str) -> bool:
    """Return True if value matches either a valid 13-digit corporate number or [DUMP]+12 digits."""
    s = (value or "").strip()
    if len(s) != 13:
        return False
    if _PREFIXED_ID_RE.match(s):
        return True
    return is_valid_corporate_number(s)


def classify_entity_id(entity_id: str) -> str:
    """Classify a valid 13-digit unified entity ID into its semantic entity_type."""
    s = (entity_id or "").strip()
    if not is_valid_entity_id(s):
        raise ValueError(f"Invalid 13-char unified entity_id: {entity_id!r}")
    prefix = s[0]
    if prefix in _ENTITY_TYPE_BY_PREFIX:
        return _ENTITY_TYPE_BY_PREFIX[prefix]
    return "corporation"
