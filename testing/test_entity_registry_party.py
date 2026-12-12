# -*- coding: utf-8 -*-
"""Unit tests for party entity registration and CHECK constraint migration in registry.py."""

from pathlib import Path
import sqlite3
import sys
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.entity_id.registry import (
    ensure_entities_allow_party,
    init_entity_schema,
    register_or_get_entity,
    register_party_entity,
)


class TestEntityRegistryParty(unittest.TestCase):
    def test_register_party_entity_distinct_from_political_org(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            init_entity_schema(conn, is_private=True)
            pid1 = register_party_entity(conn, "自民", "自由民主党")
            pid2 = register_party_entity(conn, "自民", "自由民主党")
            self.assertEqual(pid1, pid2)
            self.assertTrue(pid1.startswith("D"))
            self.assertEqual(len(pid1), 13)

            row = conn.execute(
                "SELECT entity_type, canonical_name FROM entities WHERE entity_id = ?",
                (pid1,),
            ).fetchone()
            self.assertEqual(row, ("party", "自由民主党"))

            hq_id = register_or_get_entity(
                conn,
                entity_type="political_org",
                canonical_name="自由民主党",
                entity_key="自由民主党",
                pref_code="00",
            )
            self.assertNotEqual(pid1, hq_id)
            self.assertTrue(hq_id.startswith("D"))
        finally:
            conn.close()

    def test_ensure_entities_allow_party_migrates_legacy_check(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(
                """
                CREATE TABLE entity_sequences (
                    prefix TEXT PRIMARY KEY CHECK (prefix IN ('D', 'U', 'M', 'P')),
                    next_seq INTEGER NOT NULL DEFAULT 1
                );
                INSERT INTO entity_sequences VALUES ('D', 2), ('U', 1), ('M', 1), ('P', 1);
                CREATE TABLE entities (
                    entity_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL CHECK (
                        entity_type IN ('corporation', 'political_org', 'unidentified_corp', 'politician', 'individual')
                    ),
                    canonical_name TEXT NOT NULL,
                    entity_key TEXT NOT NULL DEFAULT '',
                    prefecture TEXT NOT NULL DEFAULT '',
                    pref_code TEXT NOT NULL DEFAULT '00',
                    occupation TEXT NOT NULL DEFAULT '',
                    diet_member_id TEXT DEFAULT '',
                    corporate_number TEXT DEFAULT '',
                    private_address_key TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged')),
                    merged_into_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE entity_id_aliases (
                    old_entity_id TEXT PRIMARY KEY,
                    new_entity_id TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    merged_at TEXT NOT NULL
                );
                INSERT INTO entities VALUES (
                    'D000000000001', 'political_org', '既存政治団体', '既存政治団体',
                    '東京都', '13', '', '', '', 'addrkey', 'active', '',
                    '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
                );
                """
            )

            self.assertTrue(ensure_entities_allow_party(conn))
            self.assertFalse(ensure_entities_allow_party(conn))

            cnt = conn.execute("SELECT COUNT(*), MAX(private_address_key) FROM entities").fetchone()
            self.assertEqual(cnt, (1, "addrkey"))

            pid = register_party_entity(conn, "公明", "公明党")
            self.assertTrue(pid.startswith("D"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0], 2)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
