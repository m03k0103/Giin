# -*- coding: utf-8 -*-
"""Corporate number resolver interface and local seed + NTA SQLite index implementation."""

import json
import os
from pathlib import Path
import sqlite3
from typing import Dict, List, Optional, Protocol

from ..cleansing.abr_geocoder import RequiredResourceUnavailableError
from ..cleansing.name import clean_name
from .nta_index import DEFAULT_NTA_INDEX_DB_PATH, normalize_corp_key
from .validator import is_valid_corporate_number

_DEFAULT_SEED_PATH = Path(__file__).resolve().parent / "dictionaries" / "party_corporate_numbers.json"


class CorporateNumberResolverProtocol(Protocol):
    """Swappable resolver interface (local NTA index / future NTA Web-API)."""

    def resolve_corporate_number(
        self,
        name: str,
        prefecture: str = "",
        address: str = "",
    ) -> Optional[str]:
        ...


class LocalNtaCorporateResolver:
    """Resolve 13-digit corporate numbers offline via curated seed dict + NTA local SQLite index (Fail-Fast)."""

    def __init__(
        self,
        seed_path: Optional[str] = None,
        index_db_path: Optional[str] = DEFAULT_NTA_INDEX_DB_PATH,
    ) -> None:
        self._seed_path = Path(seed_path) if seed_path else _DEFAULT_SEED_PATH
        self._index_db_path = index_db_path
        self._seed_map: Dict[str, str] = self._load_seed_map()
        self._conn: Optional[sqlite3.Connection] = None

    def _load_seed_map(self) -> Dict[str, str]:
        if not self._seed_path.exists():
            raise FileNotFoundError(
                f"[FAIL-FAST] Required party corporate numbers seed dictionary not found: {self._seed_path}"
            )
        with open(self._seed_path, "r", encoding="utf-8") as f:
            raw = json.load(f).get("parties", {})
        out: Dict[str, str] = {}
        for k, v in raw.items():
            corp_num = str(v or "").strip()
            if corp_num and is_valid_corporate_number(corp_num):
                out[normalize_corp_key(k)] = corp_num
        if not out:
            raise RequiredResourceUnavailableError(
                f"[FAIL-FAST] Party corporate numbers seed dictionary is empty: {self._seed_path}"
            )
        return out

    def preflight_check(self) -> None:
        """Verify NTA SQLite index DB exists and contains nta_corporations records (Fail-Fast)."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='nta_corporations'"
        ).fetchone()
        if row is None:
            raise RequiredResourceUnavailableError(
                f"[FAIL-FAST] Table 'nta_corporations' missing in NTA index DB: {self._index_db_path}"
            )
        cnt_row = conn.execute("SELECT 1 FROM nta_corporations LIMIT 1").fetchone()
        if cnt_row is None:
            raise RequiredResourceUnavailableError(
                f"[FAIL-FAST] NTA index DB contains 0 rows: {self._index_db_path}"
            )

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        if not self._index_db_path or not os.path.exists(self._index_db_path):
            raise FileNotFoundError(
                f"[FAIL-FAST] Required NTA corporate number index DB not found: {self._index_db_path}"
            )
        conn = sqlite3.connect(f"file:{self._index_db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        self._conn = conn
        return conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _to_entity_key(self, name: str) -> str:
        cleansed = clean_name(name)
        key = cleansed.entity_key or normalize_corp_key(name)
        return normalize_corp_key(key)

    @staticmethod
    def _candidate_entity_keys(key: str) -> List[str]:
        candidates = [key]
        for corp in ("株式会社", "有限会社", "合同会社", "一般社団法人", "公益社団法人", "一般財団法人", "公益財団法人"):
            if key.startswith(corp) and len(key) > len(corp):
                candidates.append(key[len(corp) :] + corp)
            elif key.endswith(corp) and len(key) > len(corp):
                candidates.append(corp + key[: -len(corp)])
        return candidates

    def resolve_corporate_number(
        self,
        name: str,
        prefecture: str = "",
        address: str = "",
    ) -> Optional[str]:
        """Resolve an unambiguous 13-digit corporate number or return None if missing/ambiguous."""
        key = self._to_entity_key(name)
        if not key:
            return None

        cand_keys = self._candidate_entity_keys(key)
        for ck in cand_keys:
            seed_hit = self._seed_map.get(ck)
            if seed_hit:
                return seed_hit

        conn = self._get_conn()
        if conn is None:
            return None

        rows = []
        for ck in cand_keys:
            rows = conn.execute(
                """
                SELECT corporate_number, prefecture, city, street, close_date
                  FROM nta_corporations
                 WHERE entity_key = ?
                """,
                (ck,),
            ).fetchall()
            if rows:
                break
        if not rows:
            return None

        active = [r for r in rows if not str(r["close_date"] or "").strip()]
        pool = active if active else list(rows)

        if len(pool) == 1:
            num = str(pool[0]["corporate_number"])
            return num if is_valid_corporate_number(num) else None

        pref_clean = (prefecture or "").strip()
        if pref_clean:
            pref_matches = [r for r in pool if str(r["prefecture"] or "").strip() == pref_clean]
            if len(pref_matches) == 1:
                num = str(pref_matches[0]["corporate_number"])
                return num if is_valid_corporate_number(num) else None
            if pref_matches:
                pool = pref_matches

        addr_compact = normalize_corp_key(address)
        if addr_compact:
            city_matches = [
                r for r in pool
                if str(r["city"] or "").strip() and normalize_corp_key(str(r["city"])) in addr_compact
            ]
            if len(city_matches) == 1:
                num = str(city_matches[0]["corporate_number"])
                return num if is_valid_corporate_number(num) else None

        # Ambiguous matches remain unidentified (U prefix) rather than risking false entity merges
        return None
