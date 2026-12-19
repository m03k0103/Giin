# -*- coding: utf-8 -*-
"""Unit tests for Wave 2 (CR-VR-02): active-only public entities, counterparty party links, safe individual->politician merge."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.core_etl import add_counterparty_party_links, reconcile_individual_politician_clusters
from pipeline.core_schema import init_core_schema
from pipeline.entity_id.registry import init_cluster_schema, init_entity_schema, sync_clusters_from_entities


class TestWave2PartyAndPoliticianLinks(unittest.TestCase):
    def _setup_db(self, conn: sqlite3.Connection) -> None:
        init_entity_schema(conn, is_private=True)
        init_cluster_schema(conn)
        init_core_schema(conn)

    def test_v_public_entities_excludes_deactivated_rows(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            self._setup_db(conn)
            now = "2026-12-19T00:00:00Z"
            conn.executemany(
                "INSERT INTO entities (entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, corporate_number, private_address_key, status, merged_into_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("D000000000001", "political_org", "自由民主党本部", "自由民主党本部", "", "00", "", "", "", "", "active", "", now, now),
                    ("D000000000002", "political_org", "この項の小言", "この項の小言", "", "00", "", "", "", "", "merged", "", now, now),
                ],
            )
            sync_clusters_from_entities(conn)
            conn.execute(
                "INSERT OR IGNORE INTO entity_clusters(entity_id, unique_entity_id, reason, updated_at) VALUES ('D000000000002','D000000000002','initial',?)",
                (now,),
            )
            rows = conn.execute("SELECT unique_entity_id, canonical_name FROM v_public_entities").fetchall()
            self.assertEqual(rows, [("D000000000001", "自由民主党本部")])
        finally:
            conn.close()

    def test_counterparty_party_links_added(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            self._setup_db(conn)
            now = "2026-12-19T00:00:00Z"
            conn.executemany(
                "INSERT INTO entities (entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, corporate_number, private_address_key, status, merged_into_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("D000000001001", "political_org", "自由民主党北海道第四選挙区支部", "自由民主党北海道第四選挙区支部", "北海道", "01", "", "", "", "", "active", "", now, now),
                    ("D000000001002", "unidentified_corp", "日本共産党中央委員会", "日本共産党中央委員会", "東京都", "13", "", "", "", "", "active", "", now, now),
                    ("1010001000001", "corporation", "株式会社テスト商事", "株式会社テスト商事", "東京都", "13", "", "", "1010001000001", "", "active", "", now, now),
                    ("D000000001003", "political_org", "自由民主党旧ゴミ", "自由民主党旧ゴミ", "", "00", "", "", "", "", "merged", "", now, now),
                ],
            )
            sync_clusters_from_entities(conn)
            added = add_counterparty_party_links(conn, {"自民": "D990000000001", "共産": "D990000000002"})
            self.assertEqual(added, 2)
            links = dict(conn.execute("SELECT org_entity_id, party_entity_id FROM core_org_party_links").fetchall())
            self.assertEqual(links["D000000001001"], "D990000000001")
            self.assertEqual(links["D000000001002"], "D990000000002")
            self.assertNotIn("1010001000001", links)
            self.assertNotIn("D000000001003", links)
        finally:
            conn.close()

    def test_reconcile_individual_politician_clusters_guards(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            self._setup_db(conn)
            now = "2026-12-19T00:00:00Z"
            conn.execute(
                "INSERT INTO core_politicians (entity_id, diet_member_id, name, pref_code) VALUES (?,?,?,?)",
                ("M000000000100", "100", "赤松 健", "13"),
            )
            conn.executemany(
                "INSERT INTO entities (entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code, occupation, diet_member_id, corporate_number, private_address_key, status, merged_into_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    ("M000000000100", "politician", "赤松 健", "赤松健", "東京都", "13", "", "100", "", "", "active", "", now, now),
                    # Match by occupation (even if pref is '00')
                    ("P000000000001", "individual", "赤松健", "赤松健", "", "00", "参議院議員", "", "", "", "active", "", now, now),
                    # Match by prefecture (13 == 13)
                    ("P000000000002", "individual", "赤松健", "赤松健", "東京都", "13", "団体役員", "", "", "", "active", "", now, now),
                    # Must NOT merge: different pref (27 != 13) and non-Diet occupation
                    ("P000000000003", "individual", "赤松健", "赤松健", "大阪府", "27", "会社員", "", "", "", "active", "", now, now),
                ],
            )
            sync_clusters_from_entities(conn)
            res = reconcile_individual_politician_clusters(conn)
            self.assertEqual(res["matched_by_occupation"], 1)
            self.assertEqual(res["matched_by_prefecture"], 1)
            self.assertEqual(res["total_merged"], 2)

            clusters = dict(conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall())
            self.assertEqual(clusters["P000000000001"], "M000000000100")
            self.assertEqual(clusters["P000000000002"], "M000000000100")
            self.assertEqual(clusters["P000000000003"], "P000000000003")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
