# -*- coding: utf-8 -*-
"""Dictionary loader for FundMesh OCR cleansing modules."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Any, Dict

_DICT_DIR = Path(__file__).resolve().parent / "dictionaries"


@lru_cache(maxsize=16)
def load_dictionary(filename: str) -> Dict[str, Any]:
    """Load and cache a JSON dictionary file from pipeline/cleansing/dictionaries."""
    path = _DICT_DIR / filename
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
