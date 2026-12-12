# -*- coding: utf-8 -*-
"""統一キー仕様（implementation_plan.md §1）の唯一の実装。"""

import hashlib
import re
from typing import Optional
import unicodedata

from pipeline.entity_id.validator import is_valid_entity_id

FISCAL_YEAR_RE = re.compile(r"^R\d+$")
SYNTHETIC_SUFFIXES = ("other_in", "other_out")
EDGE_TYPES = ("income", "expense", "affiliation")
NODE_ID_RE = re.compile(r"^(?:[DUMP]\d{12}|[1-9]\d{12})(?:#(?:other_in|other_out))?$")
_VALID_FORM_NOS = frozenset(list(range(1, 21)) + [1015, 1016])


def _validate_pos_int(val: int, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise ValueError(f"{name} must be an integer >= 1, got: {val!r}")
    return val


def fiscal_year_code(label: str) -> str:
    """Convert a fiscal-year representation (e.g. '令和7年', '令和元年', '2025年', 'R7') to 'R{n}'."""
    text = unicodedata.normalize("NFKC", str(label or "")).strip()
    if not text:
        raise ValueError(f"Empty fiscal year label: {label!r}")

    m_r = re.fullmatch(r"r\s*(\d+)", text, re.IGNORECASE)
    if m_r:
        num = int(m_r.group(1))
        if num < 1:
            raise ValueError(f"Fiscal year number must be >= 1: {label!r}")
        return f"R{num}"

    m_reiwa = re.search(r"令和\s*(元|\d+)\s*年", text)
    if m_reiwa:
        tok = m_reiwa.group(1)
        num = 1 if tok == "元" else int(tok)
        if num < 1:
            raise ValueError(f"Reiwa year number must be >= 1: {label!r}")
        return f"R{num}"

    m_west = re.fullmatch(r"(\d{4})\s*年?", text)
    if m_west:
        yr = int(m_west.group(1))
        if yr < 2019:
            raise ValueError(f"Western year must be >= 2019 (Reiwa era): {label!r}")
        return f"R{yr - 2018}"

    raise ValueError(f"Unrecognized fiscal year label: {label!r}")


def fiscal_year_label(code: str) -> str:
    """Convert canonical fiscal_year code ('R7', 'R1') to Japanese era label ('令和7年', '令和元年')."""
    s = unicodedata.normalize("NFKC", str(code or "")).strip().upper()
    if not FISCAL_YEAR_RE.match(s):
        raise ValueError(f"Invalid fiscal_year code (expected R<int>): {code!r}")
    num = int(s[1:])
    if num < 1:
        raise ValueError(f"fiscal_year number must be >= 1: {code!r}")
    if num == 1:
        return "令和元年"
    return f"令和{num}年"


def make_line_uid(report_uid: int, form_no: int, form_row_id: int) -> str:
    """Build deterministic L1->L2 detail line key '{report_uid}-{form_no:02d}-{form_row_id}'."""
    ruid = _validate_pos_int(report_uid, "report_uid")
    fno = _validate_pos_int(form_no, "form_no")
    rid = _validate_pos_int(form_row_id, "form_row_id")
    if fno not in _VALID_FORM_NOS:
        raise ValueError(f"Unsupported form_no (expected 1..20, 1015, or 1016): {form_no!r}")
    return f"{ruid}-{fno:02d}-{rid}"


def is_valid_node_id(node_id: str) -> bool:
    """Return True if node_id is a valid 13-char entity_id with optional '#other_in'|'#other_out'."""
    s = str(node_id or "").strip()
    if not NODE_ID_RE.match(s):
        return False
    base = s.split("#", 1)[0]
    return is_valid_entity_id(base)


def make_node_id(entity_id: str, synthetic: Optional[str] = None) -> str:
    """Build D1 graph node_id from canonical 13-char entity_id and optional synthetic role."""
    eid = str(entity_id or "").strip()
    if not is_valid_entity_id(eid):
        raise ValueError(f"Invalid 13-char entity_id for node_id: {entity_id!r}")
    if synthetic is None:
        return eid
    if synthetic not in SYNTHETIC_SUFFIXES:
        raise ValueError(f"Invalid synthetic node suffix (expected {SYNTHETIC_SUFFIXES}): {synthetic!r}")
    return f"{eid}#{synthetic}"


def make_edge_id(
    fiscal_year: str,
    src_node_id: str,
    tgt_node_id: str,
    edge_type: str,
    category: Optional[str] = "",
) -> str:
    """Build deterministic D1 graph edge_id '{fy}:{src}>{tgt}:{edge_type}:{sha1(category)[:8]}'."""
    fy = str(fiscal_year or "").strip()
    if not FISCAL_YEAR_RE.match(fy) or int(fy[1:]) < 1:
        raise ValueError(f"Invalid fiscal_year code: {fiscal_year!r}")
    src = str(src_node_id or "").strip()
    tgt = str(tgt_node_id or "").strip()
    if not is_valid_node_id(src):
        raise ValueError(f"Invalid src_node_id: {src_node_id!r}")
    if not is_valid_node_id(tgt):
        raise ValueError(f"Invalid tgt_node_id: {tgt_node_id!r}")
    if edge_type not in EDGE_TYPES:
        raise ValueError(f"Invalid edge_type (expected {EDGE_TYPES}): {edge_type!r}")
    cat_hash = hashlib.sha1(str(category or "").encode("utf-8")).hexdigest()[:8]
    return f"{fy}:{src}>{tgt}:{edge_type}:{cat_hash}"
