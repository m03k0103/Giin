# -*- coding: utf-8 -*-
"""Data structures for FundMesh OCR cleansing, entity key generation, and anomaly flags."""

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class CleansedField:
    """Standard 4-part output structure required for every cleansed attribute."""

    raw_text: str
    cleaned_text: str
    entity_key: str
    confidence_flags: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_text": self.raw_text,
            "cleaned_text": self.cleaned_text,
            "entity_key": self.entity_key,
            "confidence_flags": list(self.confidence_flags),
            "extra": dict(self.extra),
        }


@dataclass
class CleansedRecord:
    """Cleansed address, name, and occupation fields with combined validation flags."""

    record_id: Any
    file_id: Any
    page_no: int
    section_type: str
    address: CleansedField
    name: CleansedField
    occupation: CleansedField
    confidence_flags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "record_id": self.record_id,
            "file_id": self.file_id,
            "page_no": self.page_no,
            "section_type": self.section_type,
            "address": self.address.to_dict(),
            "name": self.name.to_dict(),
            "occupation": self.occupation.to_dict(),
            "confidence_flags": list(self.confidence_flags),
        }
