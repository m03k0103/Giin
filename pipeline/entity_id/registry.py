# -*- coding: utf-8 -*-
"""Unified 13-digit entity registry, deduplication keys, alias tracking, and promotion/merge logic."""

from datetime import datetime, timezone
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import unicodedata

from .resolver import CorporateNumberResolverProtocol
from .validator import classify_entity_id, is_valid_corporate_number, is_valid_entity_id

ENTITY_PREFIXES = ("D", "U", "M", "P")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_entity_schema(conn: sqlite3.Connection, is_private: bool = True) -> None:
    """Create entities, entity_id_aliases, and entity_sequences tables cleanly (public DB omits private_address_key)."""
    priv_col = "    private_address_key TEXT DEFAULT '',\n" if is_private else ""
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS entity_sequences (
            prefix TEXT PRIMARY KEY CHECK (prefix IN ('D', 'U', 'M', 'P')),
            next_seq INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS entities (
            entity_id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL CHECK (
                entity_type IN ('corporation', 'political_org', 'unidentified_corp', 'politician', 'individual', 'party')
            ),
            canonical_name TEXT NOT NULL,
            entity_key TEXT NOT NULL DEFAULT '',
            prefecture TEXT NOT NULL DEFAULT '',
            pref_code TEXT NOT NULL DEFAULT '00',
            occupation TEXT NOT NULL DEFAULT '',
            diet_member_id TEXT DEFAULT '',
            corporate_number TEXT DEFAULT '',
{priv_col}            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged')),
            merged_into_id TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_entities_type_key ON entities(entity_type, entity_key);
        CREATE INDEX IF NOT EXISTS idx_entities_status ON entities(status);

        CREATE TABLE IF NOT EXISTS entity_id_aliases (
            old_entity_id TEXT PRIMARY KEY,
            new_entity_id TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            merged_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_entity_aliases_new ON entity_id_aliases(new_entity_id);
        """
    )
    if is_private:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(entities)").fetchall()}
        if "private_address_key" not in cols:
            conn.execute("ALTER TABLE entities ADD COLUMN private_address_key TEXT DEFAULT ''")
    conn.executemany(
        "INSERT OR IGNORE INTO entity_sequences (prefix, next_seq) VALUES (?, 1)",
        [(p,) for p in ENTITY_PREFIXES],
    )


def init_cluster_schema(conn: sqlite3.Connection) -> None:
    """Create entity_clusters (1-hop mapping entity_id -> unique_entity_id) and unique_entity_redirects."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS entity_clusters (
            entity_id TEXT PRIMARY KEY,
            unique_entity_id TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_entity_clusters_uid ON entity_clusters(unique_entity_id);

        CREATE TABLE IF NOT EXISTS unique_entity_redirects (
            old_unique_entity_id TEXT PRIMARY KEY,
            new_unique_entity_id TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            merged_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_unique_redirects_new ON unique_entity_redirects(new_unique_entity_id);
        """
    )


def _has_cluster_table(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entity_clusters'"
        ).fetchone()
        is not None
    )


def resolve_unique_entity_id(conn: sqlite3.Connection, entity_id: str) -> str:
    """Resolve entity_id -> 1-hop unique_entity_id via entity_clusters (falls back to resolve_entity_id)."""
    cur = (entity_id or "").strip()
    if not cur:
        return ""
    if _has_cluster_table(conn):
        row = conn.execute(
            "SELECT unique_entity_id FROM entity_clusters WHERE entity_id = ?",
            (cur,),
        ).fetchone()
        if row and row[0]:
            return str(row[0]).strip()
    return resolve_entity_id(conn, cur)


def sync_clusters_from_entities(conn: sqlite3.Connection) -> Dict[str, int]:
    """Initialize entity_clusters and unique_entity_redirects for all entities not yet clustered."""
    init_cluster_schema(conn)
    now = _utc_now()
    existing_tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    alias_map: Dict[str, str] = {}
    alias_meta: Dict[str, Tuple[str, str]] = {}
    if "entity_id_aliases" in existing_tables:
        for old_id, new_id, reason, merged_at in conn.execute(
            "SELECT old_entity_id, new_entity_id, reason, merged_at FROM entity_id_aliases"
        ).fetchall():
            if old_id and new_id:
                o = str(old_id).strip()
                n = str(new_id).strip()
                alias_map[o] = n
                alias_meta[o] = (str(reason or ""), str(merged_at or now))

    def _follow_alias(eid: str) -> str:
        cur = eid
        seen = set()
        while cur in alias_map and cur not in seen:
            seen.add(cur)
            cur = alias_map[cur]
        return cur

    redirects_added = 0
    if alias_map:
        redir_rows = [
            (o, _follow_alias(n), alias_meta[o][0], alias_meta[o][1])
            for o, n in alias_map.items()
            if o != _follow_alias(n)
        ]
        if redir_rows:
            conn.executemany(
                "INSERT OR IGNORE INTO unique_entity_redirects(old_unique_entity_id, new_unique_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
                redir_rows,
            )
            redirects_added = len(redir_rows)

    missing = conn.execute(
        """
        SELECT e.entity_id, COALESCE(e.status, 'active'), COALESCE(e.merged_into_id, '')
          FROM entities e
          LEFT JOIN entity_clusters c ON c.entity_id = e.entity_id
         WHERE c.entity_id IS NULL
        """
    ).fetchall()

    to_insert: List[Tuple[str, str, str, str]] = []
    for eid_raw, status_raw, merged_raw in missing:
        eid = str(eid_raw).strip()
        if not eid:
            continue
        if status_raw == "merged" and merged_raw:
            uid = _follow_alias(str(merged_raw).strip())
            reason = "sync_merged"
        else:
            uid = _follow_alias(eid)
            reason = "sync_initial" if uid == eid else "sync_alias"
        to_insert.append((eid, uid, reason, now))

    if to_insert:
        conn.executemany(
            "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, ?, ?)",
            to_insert,
        )

    return {"clusters_added": len(to_insert), "redirects_checked": redirects_added}


def merge_entities_cluster(
    conn: sqlite3.Connection,
    keep_unique_id: str,
    absorb_unique_id: str,
    reason: str = "manual_merge",
) -> Dict[str, int]:
    """Merge absorb_unique_id into keep_unique_id (1-hop cluster update only; leaves detail entity_id immutable)."""
    keep = (keep_unique_id or "").strip()
    absorb = (absorb_unique_id or "").strip()
    if not is_valid_entity_id(keep):
        raise ValueError(f"Invalid keep_unique_id: {keep_unique_id!r}")
    if not is_valid_entity_id(absorb):
        raise ValueError(f"Invalid absorb_unique_id: {absorb_unique_id!r}")
    if keep == absorb:
        return {"reassigned_entities": 0}

    init_cluster_schema(conn)
    now = _utc_now()
    conn.execute(
        "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, 'initial', ?)",
        (keep, keep, now),
    )
    cur = conn.execute(
        "UPDATE entity_clusters SET unique_entity_id = ?, reason = ?, updated_at = ? WHERE unique_entity_id = ?",
        (keep, reason, now, absorb),
    )
    reassigned = int(cur.rowcount or 0)
    conn.execute(
        "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, ?, ?)",
        (absorb, keep, reason, now),
    )
    conn.execute(
        "UPDATE unique_entity_redirects SET new_unique_entity_id = ?, merged_at = ? WHERE new_unique_entity_id = ?",
        (keep, now, absorb),
    )
    conn.execute(
        "INSERT OR REPLACE INTO unique_entity_redirects(old_unique_entity_id, new_unique_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
        (absorb, keep, reason, now),
    )
    return {"reassigned_entities": reassigned}


def allocate_prefixed_id(conn: sqlite3.Connection, prefix: str) -> str:
    """Atomically allocate the next 13-character prefixed sequence ID ([DUMP] + 12 zero-padded digits)."""
    if prefix not in ENTITY_PREFIXES:
        raise ValueError(f"Unsupported entity ID prefix: {prefix!r}")
    row = conn.execute("SELECT next_seq FROM entity_sequences WHERE prefix = ?", (prefix,)).fetchone()
    if row is None:
        conn.execute("INSERT INTO entity_sequences (prefix, next_seq) VALUES (?, 2)", (prefix,))
        seq = 1
    else:
        seq = int(row[0])
        conn.execute("UPDATE entity_sequences SET next_seq = ? WHERE prefix = ?", (seq + 1, prefix))
    return f"{prefix}{seq:012d}"


def resolve_entity_id(conn: sqlite3.Connection, entity_id: str) -> str:
    """Follow entity_id_aliases (with cycle protection) to obtain the latest canonical 13-digit ID."""
    cur = (entity_id or "").strip()
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        row = conn.execute(
            "SELECT new_entity_id FROM entity_id_aliases WHERE old_entity_id = ?",
            (cur,),
        ).fetchone()
        if row is None or not row[0]:
            break
        cur = str(row[0]).strip()
    return cur


def _find_existing_entity(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_key: str,
    prefecture: str,
    pref_code: str,
    address_key: str,
    occupation: str,
    diet_member_id: str,
    is_private: bool,
) -> Optional[str]:
    if entity_type == "politician":
        if diet_member_id:
            r = conn.execute(
                "SELECT entity_id FROM entities WHERE status='active' AND entity_type='politician' AND diet_member_id = ?",
                (diet_member_id,),
            ).fetchone()
            return str(r[0]) if r else None
        r = conn.execute(
            "SELECT entity_id FROM entities WHERE status='active' AND entity_type='politician' AND COALESCE(diet_member_id, '') = '' AND entity_key = ? AND (? = '' OR prefecture = ?)",
            (entity_key, prefecture, prefecture),
        ).fetchone()
        return str(r[0]) if r else None

    if entity_type == "political_org":
        r = conn.execute(
            "SELECT entity_id FROM entities WHERE status='active' AND entity_type='political_org' AND entity_key = ? AND pref_code = ?",
            (entity_key, pref_code or "00"),
        ).fetchone()
        return str(r[0]) if r else None

    if entity_type in ("corporation", "unidentified_corp"):
        r = conn.execute(
            "SELECT entity_id FROM entities WHERE status='active' AND entity_type IN ('corporation', 'unidentified_corp') AND entity_key = ? AND prefecture = ?",
            (entity_key, prefecture or ""),
        ).fetchone()
        return str(r[0]) if r else None

    if entity_type == "individual":
        if is_private and address_key:
            r = conn.execute(
                "SELECT entity_id FROM entities WHERE status='active' AND entity_type='individual' AND entity_key = ? AND private_address_key = ?",
                (entity_key, address_key),
            ).fetchone()
            if r:
                return str(r[0])
        else:
            r = conn.execute(
                "SELECT entity_id FROM entities WHERE status='active' AND entity_type='individual' AND entity_key = ? AND prefecture = ? AND occupation = ?",
                (entity_key, prefecture or "", occupation or ""),
            ).fetchone()
            if r:
                return str(r[0])

    if entity_type == "party":
        r = conn.execute(
            "SELECT entity_id FROM entities WHERE status='active' AND entity_type='party' AND entity_key = ?",
            (entity_key,),
        ).fetchone()
        return str(r[0]) if r else None
    return None


def ensure_entities_allow_party(conn: sqlite3.Connection) -> bool:
    """Recreate entities table with 'party' in CHECK constraint if missing. Returns True if recreated."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='entities'"
    ).fetchone()
    if row is None:
        return False
    ddl = str(row[0] or "")
    if "'party'" in ddl:
        return False

    cols_info = conn.execute("PRAGMA table_info(entities)").fetchall()
    col_names = [str(c[1]) for c in cols_info]
    has_priv = "private_address_key" in col_names
    priv_col = "    private_address_key TEXT DEFAULT '',\n" if has_priv else ""
    col_list = ", ".join(col_names)

    def _run_recreate() -> None:
        conn.execute(
            f"""
            CREATE TABLE entities__new (
                entity_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL CHECK (
                    entity_type IN ('corporation', 'political_org', 'unidentified_corp', 'politician', 'individual', 'party')
                ),
                canonical_name TEXT NOT NULL,
                entity_key TEXT NOT NULL DEFAULT '',
                prefecture TEXT NOT NULL DEFAULT '',
                pref_code TEXT NOT NULL DEFAULT '00',
                occupation TEXT NOT NULL DEFAULT '',
                diet_member_id TEXT DEFAULT '',
                corporate_number TEXT DEFAULT '',
{priv_col}                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged')),
                merged_into_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(f"INSERT INTO entities__new ({col_list}) SELECT {col_list} FROM entities")
        conn.execute("DROP TABLE entities")
        conn.execute("ALTER TABLE entities__new RENAME TO entities")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_entities_type_key ON entities(entity_type, entity_key)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_entities_status ON entities(status)")

    if conn.in_transaction:
        _run_recreate()
    else:
        with conn:
            _run_recreate()
    return True


def register_or_get_entity(
    conn: sqlite3.Connection,
    *,
    entity_type: str,
    canonical_name: str,
    entity_key: str,
    prefecture: str = "",
    address: str = "",
    address_key: str = "",
    occupation: str = "",
    diet_member_id: str = "",
    pref_code: str = "00",
    corporate_number: Optional[str] = None,
    resolver: Optional[CorporateNumberResolverProtocol] = None,
    is_private: bool = True,
) -> str:
    """Register or resolve a canonical 13-digit unified entity ID across all 5 entity classes."""
    now = _utc_now()
    resolved_corp: Optional[str] = None
    if corporate_number and is_valid_corporate_number(corporate_number):
        resolved_corp = corporate_number.strip()
    elif entity_type in ("corporation", "political_org") and resolver is not None:
        cand = resolver.resolve_corporate_number(canonical_name, prefecture=prefecture, address=address or address_key)
        if cand and is_valid_corporate_number(cand):
            resolved_corp = cand

    target_type = entity_type
    if resolved_corp:
        target_type = "corporation"
    elif target_type == "corporation":
        target_type = "unidentified_corp"

    # If a valid corporate number is known, return existing active row (or create it) immediately
    if resolved_corp:
        existing = conn.execute(
            "SELECT entity_id FROM entities WHERE entity_id = ?",
            (resolved_corp,),
        ).fetchone()
        if existing:
            return resolve_entity_id(conn, resolved_corp)
        # Also promote matching unidentified_corp / political_org if already registered under a provisional ID
        prev_id = _find_existing_entity(
            conn,
            "corporation" if entity_type != "political_org" else "political_org",
            entity_key,
            prefecture,
            pref_code,
            address_key,
            occupation,
            diet_member_id,
            is_private,
        )
        has_clusters = _has_cluster_table(conn)
        if prev_id and not prev_id.isdigit() and not has_clusters:
            promote_or_merge_entity(conn, prev_id, resolved_corp, reason="corporate_number_resolved")
            return resolved_corp

        if is_private:
            conn.execute(
                """
                INSERT INTO entities (
                    entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                    occupation, diet_member_id, corporate_number, private_address_key,
                    status, merged_into_id, created_at, updated_at
                ) VALUES (?, 'corporation', ?, ?, ?, ?, ?, '', ?, ?, 'active', '', ?, ?)
                """,
                (resolved_corp, canonical_name, entity_key, prefecture, pref_code, occupation, resolved_corp, address_key, now, now),
            )
        else:
            conn.execute(
                """
                INSERT INTO entities (
                    entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                    occupation, diet_member_id, corporate_number,
                    status, merged_into_id, created_at, updated_at
                ) VALUES (?, 'corporation', ?, ?, ?, ?, ?, '', ?, 'active', '', ?, ?)
                """,
                (resolved_corp, canonical_name, entity_key, prefecture, pref_code, occupation, resolved_corp, now, now),
            )
        if has_clusters:
            target_uid = resolve_unique_entity_id(conn, prev_id) if (prev_id and not prev_id.isdigit()) else resolved_corp
            conn.execute(
                "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, ?, ?)",
                (resolved_corp, target_uid, "corporate_number_cluster" if prev_id else "initial", now),
            )
        return resolved_corp

    existing_id = _find_existing_entity(
        conn,
        target_type,
        entity_key,
        prefecture,
        pref_code,
        address_key,
        occupation,
        diet_member_id,
        is_private,
    )
    if existing_id:
        return resolve_entity_id(conn, existing_id)

    prefix_by_type = {
        "political_org": "D",
        "party": "D",
        "unidentified_corp": "U",
        "politician": "M",
        "individual": "P",
    }
    if target_type not in prefix_by_type:
        raise ValueError(f"Unsupported entity_type without corporate_number: {target_type!r}")
    new_id = allocate_prefixed_id(conn, prefix_by_type[target_type])

    if is_private:
        conn.execute(
            """
            INSERT INTO entities (
                entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                occupation, diet_member_id, corporate_number, private_address_key,
                status, merged_into_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, 'active', '', ?, ?)
            """,
            (new_id, target_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, address_key, now, now),
        )
    else:
        conn.execute(
            """
            INSERT INTO entities (
                entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                occupation, diet_member_id, corporate_number,
                status, merged_into_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 'active', '', ?, ?)
            """,
            (new_id, target_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, now, now),
        )
    if _has_cluster_table(conn):
        conn.execute(
            "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES (?, ?, 'initial', ?)",
            (new_id, new_id, now),
        )
    return new_id


_TARGET_TABLE_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("politicians", "entity_id"),
    ("organizations", "entity_id"),
    ("donors", "entity_id"),
    ("income_details", "donor_entity_id"),
    ("expense_details", "payee_entity_id"),
)


def promote_or_merge_entity(
    conn: sqlite3.Connection,
    old_entity_id: str,
    new_entity_id: str,
    reason: str = "",
) -> Dict[str, int]:
    """Promote or merge old_entity_id into new_entity_id atomically and cascade across all entity_id columns."""
    if not is_valid_entity_id(old_entity_id):
        raise ValueError(f"Invalid old_entity_id: {old_entity_id!r}")
    if not is_valid_entity_id(new_entity_id):
        raise ValueError(f"Invalid new_entity_id: {new_entity_id!r}")
    if old_entity_id == new_entity_id:
        return {"updated_rows": 0}

    now = _utc_now()
    new_type = classify_entity_id(new_entity_id)
    new_corp = new_entity_id if new_type == "corporation" else ""

    old_row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (old_entity_id,)).fetchone()
    new_row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (new_entity_id,)).fetchone()
    entities_cols = {r[1] for r in conn.execute("PRAGMA table_info(entities)").fetchall()}
    has_priv_addr = "private_address_key" in entities_cols

    if new_row is None:
        if old_row is None:
            raise ValueError(f"Cannot promote missing old_entity_id when new_entity_id does not exist: {old_entity_id!r}")
        if has_priv_addr:
            conn.execute(
                """
                INSERT INTO entities (
                    entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                    occupation, diet_member_id, corporate_number, private_address_key,
                    status, merged_into_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '', ?, ?)
                """,
                (
                    new_entity_id,
                    new_type,
                    old_row["canonical_name"],
                    old_row["entity_key"],
                    old_row["prefecture"],
                    old_row["pref_code"],
                    old_row["occupation"],
                    old_row["diet_member_id"],
                    new_corp or old_row["corporate_number"],
                    old_row["private_address_key"],
                    old_row["created_at"],
                    now,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO entities (
                    entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                    occupation, diet_member_id, corporate_number,
                    status, merged_into_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', '', ?, ?)
                """,
                (
                    new_entity_id,
                    new_type,
                    old_row["canonical_name"],
                    old_row["entity_key"],
                    old_row["prefecture"],
                    old_row["pref_code"],
                    old_row["occupation"],
                    old_row["diet_member_id"],
                    new_corp or old_row["corporate_number"],
                    old_row["created_at"],
                    now,
                ),
            )
    elif old_row is not None and has_priv_addr:
        # Preserve non-empty private_address_key / corporate_number on existing target if missing
        conn.execute(
            """
            UPDATE entities
               SET private_address_key = COALESCE(NULLIF(private_address_key, ''), ?),
                   corporate_number = COALESCE(NULLIF(corporate_number, ''), ?),
                   updated_at = ?
             WHERE entity_id = ?
            """,
            (old_row["private_address_key"], new_corp, now, new_entity_id),
        )

    if old_row is not None:
        conn.execute(
            """
            UPDATE entities
               SET status = 'merged',
                   merged_into_id = ?,
                   updated_at = ?
             WHERE entity_id = ?
            """,
            (new_entity_id, now, old_entity_id),
        )

    # Record alias & flatten existing alias chains pointing to old_entity_id
    conn.execute(
        "UPDATE entity_id_aliases SET new_entity_id = ?, merged_at = ? WHERE new_entity_id = ?",
        (new_entity_id, now, old_entity_id),
    )
    conn.execute(
        "INSERT OR REPLACE INTO entity_id_aliases (old_entity_id, new_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
        (old_entity_id, new_entity_id, reason, now),
    )

    existing_tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    updated_rows = 0
    for tbl, col in _TARGET_TABLE_COLUMNS:
        if tbl in existing_tables:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
            if col in cols:
                cur = conn.execute(f"UPDATE {tbl} SET {col} = ? WHERE {col} = ?", (new_entity_id, old_entity_id))
                updated_rows += cur.rowcount

    return {"updated_rows": updated_rows}


def batch_promote_unidentified_corps(
    conn: sqlite3.Connection,
    resolver: CorporateNumberResolverProtocol,
) -> Dict[str, int]:
    """Re-match active U-prefixed unidentified corporations against resolver and promote resolved ones."""
    candidates = conn.execute(
        """
        SELECT entity_id, canonical_name, prefecture
          FROM entities
         WHERE status = 'active' AND entity_type = 'unidentified_corp'
        """
    ).fetchall()

    promoted = 0
    cascaded_rows = 0
    for row in candidates:
        corp_num = resolver.resolve_corporate_number(row["canonical_name"], prefecture=row["prefecture"] or "")
        if corp_num and is_valid_corporate_number(corp_num):
            res = promote_or_merge_entity(conn, row["entity_id"], corp_num, reason="batch_nta_resolution")
            promoted += 1
            cascaded_rows += res["updated_rows"]

    return {
        "scanned": len(candidates),
        "promoted": promoted,
        "cascaded_rows": cascaded_rows,
    }


def register_party_entity(
    conn: sqlite3.Connection,
    party_name: str,
    official_name: str = "",
    is_private: bool = True,
) -> str:
    """Register or retrieve a party-dedicated 'D' entity_id (never reusing HQ political_org IDs)."""
    canonical = (official_name or "").strip() or (party_name or "").strip()
    if not canonical:
        raise ValueError("party_name or official_name must not be empty")
    from ..cleansing.name import clean_name

    ekey = clean_name(canonical).entity_key
    if not ekey:
        ekey = re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", canonical))
    return register_or_get_entity(
        conn,
        entity_type="party",
        canonical_name=canonical,
        entity_key=ekey,
        pref_code="00",
        resolver=None,
        corporate_number=None,
        is_private=is_private,
    )
