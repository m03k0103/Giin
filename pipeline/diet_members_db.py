# -*- coding: utf-8 -*-
"""SSoT storage and builder helpers for Diet members inside base.db (base_diet_members / base_diet_member_aliases / base_diet_meta)."""

import json
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from giin import member_name_db as mndb
from .io_utils import utc_now_iso as _utc_now


DEFAULT_DIET_SOURCES: Tuple[str, ...] = (
    "衆議院公式ウェブサイト (https://www.shugiin.go.jp/)",
    "参議院公式ウェブサイト (https://www.sangiin.go.jp/)",
    "Wikipedia / Wikidata (https://ja.wikipedia.org/, https://www.wikidata.org/)",
)

DIET_MEMBERS_DDL = """
CREATE TABLE IF NOT EXISTS base_diet_members (
    diet_member_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    furigana TEXT NOT NULL DEFAULT '',
    house TEXT NOT NULL DEFAULT '',
    party TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    elections INTEGER,
    birthdate TEXT NOT NULL DEFAULT '',
    birthplace TEXT NOT NULL DEFAULT '',
    school TEXT NOT NULL DEFAULT '',
    faculty TEXT NOT NULL DEFAULT '',
    profile_url TEXT NOT NULL DEFAULT '',
    secondary_source TEXT NOT NULL DEFAULT '',
    secondary_fields_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS base_diet_member_aliases (
    diet_member_id TEXT NOT NULL,
    alias_name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'curated',
    PRIMARY KEY (diet_member_id, alias_name)
);

CREATE INDEX IF NOT EXISTS idx_diet_aliases_id ON base_diet_member_aliases(diet_member_id);

CREATE TABLE IF NOT EXISTS base_diet_meta (
    meta_key TEXT PRIMARY KEY,
    meta_value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def init_diet_members_schema(conn: sqlite3.Connection) -> None:
    """Ensure base_diet_members, base_diet_member_aliases, and base_diet_meta tables exist."""
    conn.executescript(DIET_MEMBERS_DDL)


def _has_diet_members_table(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_diet_members'"
    ).fetchone()
    return row is not None


def count_diet_members(conn: sqlite3.Connection) -> int:
    """Return row count of base_diet_members (0 if table does not exist)."""
    if not _has_diet_members_table(conn):
        return 0
    row = conn.execute("SELECT COUNT(*) FROM base_diet_members").fetchone()
    return int(row[0]) if row else 0


def _parse_data_js_payload(data_js_path: str) -> Dict[str, Any]:
    if not data_js_path or not os.path.exists(data_js_path):
        raise FileNotFoundError(f"[FAIL-FAST] Required data.js not found: {data_js_path}")
    with open(data_js_path, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    m = re.search(r"window\.DIET_DATA\s*=\s*(\{.*\})\s*;?\s*$", raw, re.DOTALL)
    if not m:
        raise ValueError(f"[FAIL-FAST] window.DIET_DATA not found in: {data_js_path}")
    payload = json.loads(m.group(1))
    if not isinstance(payload, dict) or not isinstance(payload.get("members"), list):
        raise RuntimeError(f"[FAIL-FAST] Invalid DIET_DATA structure in: {data_js_path}")
    return payload


def _parse_secondary_fields(raw_json: Optional[str]) -> List[str]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        return [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else []
    except Exception:
        return []


def load_diet_members_from_db(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Load window.DIET_DATA compatible payload from base.db (base_diet_members + base_diet_meta)."""
    if not _has_diet_members_table(conn):
        return {"last_updated": "", "sources": list(DEFAULT_DIET_SOURCES), "members": []}

    meta_map: Dict[str, str] = {}
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_diet_meta'"
    ).fetchone()
    if has_meta:
        for r in conn.execute("SELECT meta_key, meta_value FROM base_diet_meta").fetchall():
            meta_map[str(r[0])] = str(r[1])

    sources: List[str] = list(DEFAULT_DIET_SOURCES)
    if meta_map.get("sources_json"):
        try:
            parsed_sources = json.loads(meta_map["sources_json"])
            if isinstance(parsed_sources, list) and parsed_sources:
                sources = [str(x) for x in parsed_sources]
        except Exception:
            pass

    rows = conn.execute(
        """
        SELECT
            diet_member_id, name, furigana, house, party, gender, elections,
            birthdate, birthplace, school, faculty, profile_url,
            secondary_source, secondary_fields_json
        FROM base_diet_members
        ORDER BY
            CASE WHEN diet_member_id GLOB '[0-9]*' THEN CAST(diet_member_id AS INTEGER) ELSE 999999 END,
            diet_member_id ASC
        """
    ).fetchall()

    members: List[Dict[str, Any]] = []
    for r in rows:
        sec_src = str(r[12] or "").strip()
        sec_fields = _parse_secondary_fields(r[13])
        rec: Dict[str, Any] = {
            "id": str(r[0]),
            "name": str(r[1] or ""),
            "furigana": str(r[2] or ""),
            "house": str(r[3] or ""),
            "party": str(r[4] or ""),
            "elections": int(r[6]) if r[6] is not None else None,
            "birthdate": str(r[7] or ""),
            "birthplace": str(r[8] or ""),
            "school": str(r[9] or ""),
            "faculty": str(r[10] or ""),
            "profile_url": str(r[11] or ""),
        }
        if sec_src:
            rec["secondary_source"] = sec_src
        if sec_fields:
            rec["secondary_fields"] = sec_fields
        rec["gender"] = str(r[5] or "")
        members.append(rec)

    return {
        "last_updated": meta_map.get("last_updated") or _utc_now(),
        "sources": sources,
        "members": members,
    }


def upsert_diet_members(
    conn: sqlite3.Connection,
    members: Sequence[Dict[str, Any]],
    *,
    sources: Optional[Sequence[str]] = None,
    last_updated: Optional[str] = None,
    replace_all: bool = False,
) -> int:
    """Atomically upsert scraped Diet members and metadata into base.db."""
    init_diet_members_schema(conn)
    now_iso = last_updated or _utc_now()
    rows_to_upsert: List[Tuple[Any, ...]] = []
    retained_ids: List[str] = []

    for mem in members:
        member_id = str(mem.get("id") or "").strip()
        name = str(mem.get("name") or "").strip()
        if not member_id or not name:
            continue
        retained_ids.append(member_id)
        sec_fields = [str(x) for x in (mem.get("secondary_fields") or []) if str(x).strip()]
        sec_src = str(mem.get("secondary_source") or "").strip()
        elec_raw = mem.get("elections")
        elections = int(elec_raw) if elec_raw is not None and str(elec_raw).strip() != "" else None
        rows_to_upsert.append(
            (
                member_id,
                name,
                str(mem.get("furigana") or ""),
                str(mem.get("house") or ""),
                str(mem.get("party") or ""),
                str(mem.get("gender") or ""),
                elections,
                str(mem.get("birthdate") or ""),
                str(mem.get("birthplace") or ""),
                str(mem.get("school") or ""),
                str(mem.get("faculty") or ""),
                str(mem.get("profile_url") or mem.get("source_url") or ""),
                sec_src,
                json.dumps(sec_fields, ensure_ascii=False),
                now_iso,
            )
        )

    with conn:
        if replace_all and retained_ids:
            placeholders = ",".join("?" for _ in retained_ids)
            conn.execute(
                f"DELETE FROM base_diet_members WHERE diet_member_id NOT IN ({placeholders})",
                retained_ids,
            )
        conn.executemany(
            """
            INSERT INTO base_diet_members(
                diet_member_id, name, furigana, house, party, gender, elections,
                birthdate, birthplace, school, faculty, profile_url,
                secondary_source, secondary_fields_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(diet_member_id) DO UPDATE SET
                name = excluded.name,
                furigana = excluded.furigana,
                house = excluded.house,
                party = excluded.party,
                gender = excluded.gender,
                elections = excluded.elections,
                birthdate = excluded.birthdate,
                birthplace = excluded.birthplace,
                school = excluded.school,
                faculty = excluded.faculty,
                profile_url = excluded.profile_url,
                secondary_source = excluded.secondary_source,
                secondary_fields_json = excluded.secondary_fields_json,
                updated_at = excluded.updated_at
            """,
            rows_to_upsert,
        )
        conn.execute(
            """
            INSERT INTO base_diet_meta(meta_key, meta_value, updated_at)
            VALUES ('last_updated', ?, ?)
            ON CONFLICT(meta_key) DO UPDATE SET
                meta_value = excluded.meta_value,
                updated_at = excluded.updated_at
            """,
            (now_iso, now_iso),
        )
        if sources is not None:
            conn.execute(
                """
                INSERT INTO base_diet_meta(meta_key, meta_value, updated_at)
                VALUES ('sources_json', ?, ?)
                ON CONFLICT(meta_key) DO UPDATE SET
                    meta_value = excluded.meta_value,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(list(sources), ensure_ascii=False), now_iso),
            )
    return len(rows_to_upsert)


def upsert_diet_member_aliases(
    conn: sqlite3.Connection,
    aliases_by_id: Dict[str, Sequence[str]],
    *,
    source: str = "curated",
) -> int:
    """Non-destructively insert Diet member name aliases into base_diet_member_aliases."""
    init_diet_members_schema(conn)
    rows: List[Tuple[str, str, str]] = []
    for mid_raw, alias_list in aliases_by_id.items():
        mid = str(mid_raw or "").strip()
        if not mid:
            continue
        for alias in alias_list or ():
            clean_alias = mndb.normalize_name(str(alias or ""))
            if clean_alias:
                rows.append((mid, clean_alias, source))
    if not rows:
        return 0
    with conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO base_diet_member_aliases(diet_member_id, alias_name, source)
            VALUES (?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def import_diet_members_from_files(
    conn: sqlite3.Connection,
    data_js_path: str,
    member_name_db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Import Diet members from data.js and curated aliases from member_name_db.json into base.db."""
    init_diet_members_schema(conn)
    payload = _parse_data_js_payload(data_js_path)
    members = payload.get("members") or []
    sources = payload.get("sources") or list(DEFAULT_DIET_SOURCES)
    last_updated = str(payload.get("last_updated") or _utc_now())

    member_count = upsert_diet_members(
        conn,
        members,
        sources=sources,
        last_updated=last_updated,
        replace_all=True,
    )

    aliases_by_id: Dict[str, List[str]] = {}
    mdb_last_updated: Optional[str] = None
    if member_name_db_path and os.path.exists(member_name_db_path):
        mdb_obj = mndb.load_member_name_db(member_name_db_path)
        if isinstance(mdb_obj, dict):
            if mdb_obj.get("last_updated"):
                mdb_last_updated = str(mdb_obj["last_updated"])
            for rec in mdb_obj.get("members") or []:
                mid = str(rec.get("id") or "").strip()
                als = [str(a) for a in (rec.get("aliases") or []) if str(a).strip()]
                if mid and als:
                    aliases_by_id[mid] = als

    alias_rows = upsert_diet_member_aliases(conn, aliases_by_id, source="member_name_db_import")
    if mdb_last_updated:
        with conn:
            conn.execute(
                """
                INSERT INTO base_diet_meta(meta_key, meta_value, updated_at)
                VALUES ('member_name_db_last_updated', ?, ?)
                ON CONFLICT(meta_key) DO UPDATE SET
                    meta_value = excluded.meta_value,
                    updated_at = excluded.updated_at
                """,
                (mdb_last_updated, _utc_now()),
            )

    return {
        "members_imported": member_count,
        "alias_members": len(aliases_by_id),
        "alias_rows": alias_rows,
    }


def build_member_name_db_dict_from_db(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Build member_name_db dictionary directly from base_diet_members + base_diet_member_aliases."""
    diet_payload = load_diet_members_from_db(conn)
    members_raw = diet_payload.get("members") or []
    if not members_raw:
        raise RuntimeError("[FAIL-FAST] base_diet_members is empty in base.db; run scraper.py or import first.")

    aliases_by_id: Dict[str, List[str]] = {}
    has_aliases = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='base_diet_member_aliases'"
    ).fetchone()
    if has_aliases:
        for r in conn.execute(
            "SELECT diet_member_id, alias_name FROM base_diet_member_aliases ORDER BY rowid ASC"
        ).fetchall():
            mid = str(r[0] or "").strip()
            alias = str(r[1] or "").strip()
            if mid and alias:
                aliases_by_id.setdefault(mid, []).append(alias)

    return mndb.build_member_name_db_payload(
        members_raw,
        existing_aliases_by_id=aliases_by_id,
        source_label="base.db:base_diet_members",
    )
