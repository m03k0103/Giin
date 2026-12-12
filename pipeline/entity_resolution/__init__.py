# -*- coding: utf-8 -*-
"""Embedding-assisted Entity Resolution with multi-stage false-positive guards (Track DP-Embedding-Entity-Resolution)."""

from .candidate_finder import (
    DEFAULT_TARGET_ENTITY_TYPES,
    find_embedding_candidates,
    load_active_entities,
)
from .embedder import (
    DEFAULT_EMBEDDING_CACHE_DIR,
    DEFAULT_EMBEDDING_MODEL_DIR,
    EmbedderProtocol,
    OnnxEmbeddingModel,
)
from .guards import check_structural_conflict, compute_attribute_evidence
from .review_workflow import (
    REVIEW_CSV_COLUMNS,
    apply_approved_merges,
    export_review_csv,
    read_review_csv,
)

__all__ = [
    "DEFAULT_EMBEDDING_CACHE_DIR",
    "DEFAULT_EMBEDDING_MODEL_DIR",
    "DEFAULT_TARGET_ENTITY_TYPES",
    "EmbedderProtocol",
    "OnnxEmbeddingModel",
    "REVIEW_CSV_COLUMNS",
    "apply_approved_merges",
    "check_structural_conflict",
    "compute_attribute_evidence",
    "export_review_csv",
    "find_embedding_candidates",
    "load_active_entities",
    "read_review_csv",
]
