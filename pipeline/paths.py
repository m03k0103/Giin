# -*- coding: utf-8 -*-
"""
pipeline/paths.py - Single SSoT for private / externalized runtime data paths.

Resolution order for ``private_data_dir``:
1. Environment variable ``GIIN_PRIVATE_DATA_DIR`` (if non-empty)
2. Local untracked JSON config ``<REPO_ROOT>/.local_paths.json`` (key ``private_data_dir``)
3. Fallback: ``<REPO_ROOT>/data/private``
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_PATHS_CONFIG = REPO_ROOT / ".local_paths.json"


def _read_local_paths_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    path = config_path or LOCAL_PATHS_CONFIG
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_private_data_dir(
    *,
    repo_root: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Path:
    """Resolve the active private data directory (env var > .local_paths.json > fallback)."""
    env_val = os.environ.get("GIIN_PRIVATE_DATA_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()

    root = (repo_root or REPO_ROOT).resolve()
    cfg = _read_local_paths_config(config_path or (root / ".local_paths.json"))
    cfg_val = str(cfg.get("private_data_dir") or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser().resolve()

    return (root / "data" / "private").resolve()


def get_backup_dir(
    *,
    repo_root: Optional[Path] = None,
    config_path: Optional[Path] = None,
) -> Path:
    """Resolve the snapshot backup root directory (env var > .local_paths.json > fallback)."""
    env_val = os.environ.get("GIIN_BACKUP_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()

    root = (repo_root or REPO_ROOT).resolve()
    cfg = _read_local_paths_config(config_path or (root / ".local_paths.json"))
    cfg_val = str(cfg.get("backup_dir") or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser().resolve()

    return (get_private_data_dir(repo_root=root, config_path=config_path).parent / "backups").resolve()


def get_phase1_refresh_dir() -> Path:
    return get_private_data_dir() / "phase1_r7_refresh"


def get_default_base_db() -> Path:
    return get_phase1_refresh_dir() / "base.db"


def get_default_batch_db() -> Path:
    return get_phase1_refresh_dir() / "batch.db"


def get_default_abr_cache_db() -> Path:
    return get_private_data_dir() / "abr_geocode_cache.db"


def get_default_abr_geocoder_dir() -> Path:
    return get_private_data_dir() / "abr_geocoder"


def get_default_mt_town_zip() -> Path:
    return get_private_data_dir() / "mt_town_all.csv.zip"


def get_default_irregular_log() -> Path:
    return get_private_data_dir() / "irregular_records.jsonl"


def get_default_nta_dir() -> Path:
    return get_private_data_dir() / "nta_corp"


def get_default_nta_zip() -> Path:
    return get_default_nta_dir() / "00_zenkoku_all_20261130.zip"


def get_default_nta_index_db() -> Path:
    return get_default_nta_dir() / "nta_corp_index.db"


def get_default_nta_webapi_cache_db() -> Path:
    return get_default_nta_dir() / "nta_webapi_cache.db"
