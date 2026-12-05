# -*- coding: utf-8 -*-
"""Common physical noise preprocessing for OCR strings without blind NFKC side effects."""

import re
from typing import Dict, Optional

from .loader import load_dictionary

# Explicit fullwidth ASCII alphanumeric to halfwidth map (avoids NFKC's uncontrolled symbol changes)
_FW_ALNUM_TRANS = str.maketrans(
    {
        **{chr(0xFF10 + i): chr(0x30 + i) for i in range(10)},  # ０-９ -> 0-9
        **{chr(0xFF21 + i): chr(0x41 + i) for i in range(26)},  # Ａ-Ｚ -> A-Z
        **{chr(0xFF41 + i): chr(0x61 + i) for i in range(26)},  # ａ-ｚ -> a-z
    }
)

_LEADING_ISOLATED_IL_RE = re.compile(r"^[Il](?=\s|$|[\u3040-\u30ff\u4e00-\u9fff0-9\-])")
_TRAILING_ISOLATED_IL_RE = re.compile(r"(?:\s|[\u3040-\u30ff\u4e00-\u9fff])[Il]$")


def preprocess_common(text: Optional[str]) -> str:
    """Normalize line breaks, explicit fullwidth alphanumerics/symbols, and stray edge symbols."""
    if text is None:
        return ""
    s = str(text)
    if not s:
        return ""

    # 1. Remove CR/LF to join multi-line cell text into a single line
    s = s.replace("\r\n", "").replace("\r", "").replace("\n", "")

    # 2. Convert fullwidth ASCII letters/digits explicitly (do not apply NFKC globally)
    s = s.translate(_FW_ALNUM_TRANS)

    # 3. Apply explicit symbol replacement table from ocr_misreads.json
    misreads = load_dictionary("ocr_misreads.json")
    symbol_map: Dict[str, str] = misreads.get("symbol_map", {})
    if symbol_map:
        s = s.translate(str.maketrans(symbol_map))

    s = re.sub(r"\s+", " ", s).strip()

    # 4. Iteratively trim stray ruling/bracket/punctuation artifacts and isolated edge I/l/-
    trim_chars = misreads.get("trim_edge_chars", "|_「」・。,、. \t\r\n")
    prev = None
    while prev != s and s:
        prev = s
        s = s.strip(trim_chars)
        # Strip leading/trailing ASCII hyphens when surrounding actual content or standalone '-'
        if s.startswith("-") and not re.match(r"^-\d", s):
            s = s[1:]
        if s.endswith("-"):
            s = s[:-1]
        if _LEADING_ISOLATED_IL_RE.match(s):
            s = s[1:]
        if _TRAILING_ISOLATED_IL_RE.search(s):
            s = s[:-1]
        s = s.strip()

    return s
