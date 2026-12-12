# -*- coding: utf-8 -*-
"""Unit & integration tests for Track [DP-Embedding-Entity-Resolution] (CR-ER-01..03)."""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Sequence

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.entity_id.registry import (
    init_cluster_schema,
    init_entity_schema,
    resolve_unique_entity_id,
    sync_clusters_from_entities,
)
from pipeline.entity_id.validator import compute_corporate_check_digit

VALID_CORP_ID = compute_corporate_check_digit("010401000001") + "010401000001"
from pipeline.entity_resolution import (
    REVIEW_CSV_COLUMNS,
    apply_approved_merges,
    check_structural_conflict,
    compute_attribute_evidence,
    export_review_csv,
    find_embedding_candidates,
    load_active_entities,
    read_review_csv,
)


class _DummyEmbedder:
    """Deterministic unit-test embedder returning controlled cosine similarities without ONNX."""

    def __init__(self, vectors_by_name: Dict[str, np.ndarray]) -> None:
        self._map = vectors_by_name

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        rows = []
        for t in texts:
            v = self._map.get(t)
            if v is None:
                v = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)
            norm = float(np.linalg.norm(v))
            rows.append((v / max(norm, 1e-12)).astype(np.float32))
        return np.vstack(rows)


class _DummyNtaIndex:
    def __init__(self, corp_map: Dict[str, str]) -> None:
        self._corp_map = corp_map

    def resolve_corporate_number(self, name: str, prefecture: str = "", address: str = "") -> str | None:
        return self._corp_map.get(name)


def _v(x: float, y: float, z: float = 0.0, w: float = 0.0) -> np.ndarray:
    return np.array([x, y, z, w], dtype=np.float32)


class TestEmbeddingEntityResolution(unittest.TestCase):
    def test_cr_er_01_structural_guards_reject_false_positives(self):
        # 1. Prefecture mismatch
        self.assertEqual(
            check_structural_conflict("青森県医師連盟", "秋田県医師連盟"),
            "prefecture_mismatch",
        )
        # 2. Admin level mismatch (県 vs 市, 市 vs 市)
        self.assertEqual(
            check_structural_conflict("熊本県歯科医師連盟", "熊本市歯科医師連盟"),
            "admin_level_mismatch",
        )
        self.assertEqual(
            check_structural_conflict("札幌市建設業協会", "旭川市建設業協会"),
            "admin_level_mismatch",
        )
        # 3. Profession mismatch (医師 vs 歯科医師)
        self.assertEqual(
            check_structural_conflict("福岡県医師連盟", "福岡県歯科医師連盟"),
            "profession_mismatch",
        )
        # 4. Chamber mismatch (参議院あり vs なし / 衆議院)
        self.assertEqual(
            check_structural_conflict("自由民主党参議院比例区支部", "自由民主党比例区支部"),
            "chamber_mismatch",
        )
        self.assertEqual(
            check_structural_conflict("参議院政策研究会", "衆議院政策研究会"),
            "chamber_mismatch",
        )
        # 5. Electoral district / branch number mismatch
        self.assertEqual(
            check_structural_conflict("自由民主党東京都第1区支部", "自由民主党東京都第2区支部"),
            "district_number_mismatch",
        )
        self.assertEqual(
            check_structural_conflict("自由民主党大阪府第一支部", "自由民主党大阪府第二支部"),
            "district_number_mismatch",
        )
        # 6. Corporate form mismatch
        self.assertEqual(
            check_structural_conflict("株式会社山田商事", "有限会社山田商事"),
            "corp_type_mismatch",
        )
        # 7. Distinct koenkai person core mismatch
        self.assertEqual(
            check_structural_conflict("田中太郎後援会", "佐藤花子後援会"),
            "koenkai_person_mismatch",
        )

    def test_cr_er_01_structural_guards_allow_valid_ocr_variants(self):
        # Valid variants should pass (return None)
        self.assertIsNone(check_structural_conflict("株式会社ミレマックス", "(株)ミノレマックス"))
        self.assertIsNone(check_structural_conflict("ミレマックス", "(株)ミレマックス"))
        self.assertIsNone(check_structural_conflict("自由民主党熊本県第4選挙区支部", "自由民主党熊本県第四区支部"))
        self.assertIsNone(check_structural_conflict("熊本県税理士政治連盟", "税理士政治連盟"))
        self.assertIsNone(check_structural_conflict("鈴木一朗後援会", "鈴木一郎後援会"))

    def test_cr_er_01_attribute_evidence_and_priority_ranking(self):
        nta = _DummyNtaIndex({"株式会社ミレマックス": VALID_CORP_ID, "(株)ミノレマックス": VALID_CORP_ID})
        ev_a = compute_attribute_evidence(
            {
                "canonical_name": "株式会社ミレマックス",
                "prefecture": "東京都",
                "address": "東京都港区虎ノ門1丁目2-3",
                "representative_name": "山田太郎",
                "_pair_cos_sim": 0.96,
                "_pair_difflib": 0.72,
            },
            {
                "canonical_name": "(株)ミノレマックス",
                "prefecture": "東京都",
                "address": "東京都港区虎ノ門一丁目2番3号",
                "representative_name": "山田 太郎",
            },
            nta_index=nta,
        )
        self.assertEqual(ev_a["priority_rank"], "A")
        self.assertTrue(ev_a["corp_no_match"])
        self.assertTrue(ev_a["address_exact_match"])
        self.assertTrue(ev_a["rep_name_match"])
        self.assertIn("corp_no_match", ev_a["evidence_tags"])

        ev_b = compute_attribute_evidence(
            {
                "canonical_name": "青空政治研究会",
                "prefecture": "大阪府",
                "address": "",
                "representative_name": "佐藤 次郎",
                "_pair_cos_sim": 0.94,
                "_pair_difflib": 0.65,
            },
            {
                "canonical_name": "青空政策研究会",
                "prefecture": "大阪府",
                "address": "",
                "representative_name": "佐藤次郎",
            },
        )
        self.assertEqual(ev_b["priority_rank"], "B")
        self.assertTrue(ev_b["rep_name_match"])

    def _build_mock_base_db(self, db_path: str) -> None:
        conn = sqlite3.connect(db_path)
        init_entity_schema(conn, is_private=True)
        init_cluster_schema(conn)
        conn.executescript(
            """
            CREATE TABLE core_organizations (
                entity_id TEXT PRIMARY KEY,
                org_name TEXT NOT NULL,
                representative_name TEXT DEFAULT ''
            );
            CREATE TABLE core_income_lines (
                line_uid TEXT PRIMARY KEY,
                donor_entity_id TEXT NOT NULL,
                office_address TEXT NOT NULL DEFAULT '',
                payer_address TEXT NOT NULL DEFAULT ''
            );
            """
        )
        entities = [
            # Valid OCR variant pair (should be emitted as Rank A)
            (VALID_CORP_ID, "corporation", "株式会社ミレマックス", "株式会社ミレマックス", "東京都", "13", "", None, VALID_CORP_ID, "active"),
            ("U000000000001", "unidentified_corp", "ミノレマックス", "ミノレマックス", "東京都", "13", "", None, "", "active"),
            # False positive pair (医師 vs 歯科医師 -> must be filtered by CR-ER-01 guard)
            ("D000000000001", "political_org", "東京都医師連盟", "東京都医師連盟", "東京都", "13", "", None, "", "active"),
            ("D000000000002", "political_org", "東京都歯科医師連盟", "東京都歯科医師連盟", "東京都", "13", "", None, "", "active"),
            # Individual record (must be excluded from non-individual candidate search)
            ("P000000000001", "individual", "田中 太郎", "田中太郎", "東京都", "13", "会社員", None, "", "active"),
        ]
        now = "2026-12-13T00:00:00Z"
        conn.executemany(
            """
            INSERT INTO entities(
                entity_id, entity_type, canonical_name, entity_key,
                prefecture, pref_code, occupation, diet_member_id, corporate_number, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*row, now, now) for row in entities],
        )
        conn.execute(
            "INSERT INTO core_organizations(entity_id, org_name, representative_name) VALUES (?, ?, ?)",
            ("D000000000001", "東京都医師連盟", "鈴木花子"),
        )
        conn.execute(
            "INSERT INTO core_income_lines(line_uid, donor_entity_id, office_address) VALUES (?, ?, ?)",
            ("L1", VALID_CORP_ID, "東京都港区虎ノ門1-2-3"),
        )
        conn.execute(
            "INSERT INTO core_income_lines(line_uid, donor_entity_id, office_address) VALUES (?, ?, ?)",
            ("L2", "U000000000001", "東京都港区虎ノ門1-2-3"),
        )
        sync_clusters_from_entities(conn)
        conn.commit()
        conn.close()

    def test_cr_er_02_candidate_extraction_and_no_auto_merge(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, "base.db")
            self._build_mock_base_db(db_path)

            conn = sqlite3.connect(db_path)
            records = load_active_entities(conn)
            # 4 non-individual records (individual P000000000001 must not be loaded)
            self.assertEqual(len(records), 4)
            self.assertNotIn("P000000000001", {r["unique_entity_id"] for r in records})

            embedder = _DummyEmbedder(
                {
                    "株式会社ミレマックス": _v(1.0, 0.0),
                    "ミノレマックス": _v(0.99, 0.14),
                    "東京都医師連盟": _v(0.0, 1.0),
                    "東京都歯科医師連盟": _v(0.05, 0.998),
                }
            )
            nta = _DummyNtaIndex({"ミノレマックス": VALID_CORP_ID})
            candidates, stats = find_embedding_candidates(records, embedder, nta_index=nta)

            # Only the valid OCR variant pair survives; 医師 vs 歯科医師 is blocked by profession_mismatch
            self.assertEqual(len(candidates), 1)
            self.assertEqual(stats["rejected_by_guard"].get("profession_mismatch"), 1)
            cand = candidates[0]
            self.assertEqual(cand["priority_rank"], "A")
            self.assertEqual(cand["keep_unique_id"], VALID_CORP_ID)
            self.assertEqual(cand["absorb_unique_id"], "U000000000001")

            # Verify zero auto-merge happened in base.db
            self.assertEqual(resolve_unique_entity_id(conn, "U000000000001"), "U000000000001")
            conn.close()

    def test_cr_er_02_distinct_corp_numbers_rejected_unless_address_matches(self):
        corp_b_id = compute_corporate_check_digit("010401000002") + "010401000002"
        records = [
            {
                "unique_entity_id": VALID_CORP_ID,
                "entity_type": "corporation",
                "canonical_name": "ダイコー株式会社",
                "entity_key": "ダイコー",
                "prefecture": "東京都",
                "corporate_number": VALID_CORP_ID,
                "representative_name": "",
                "address": "東京都港区芝大門1-1-1",
                "tx_count": 3,
            },
            {
                "unique_entity_id": corp_b_id,
                "entity_type": "corporation",
                "canonical_name": "株式会社ダイコー",
                "entity_key": "ダイコー2",
                "prefecture": "東京都",
                "corporate_number": corp_b_id,
                "representative_name": "",
                "address": "東京都八王子市大和田町4-30-17",
                "tx_count": 1,
            },
        ]
        embedder = _DummyEmbedder(
            {
                "ダイコー株式会社": _v(1.0, 0.0),
                "株式会社ダイコー": _v(0.99, 0.05),
            }
        )
        cands, stats = find_embedding_candidates(records, embedder)
        self.assertEqual(len(cands), 0)
        self.assertEqual(stats["rejected_by_guard"].get("corp_no_conflict"), 1)

        # If address matches exactly despite differing corp numbers (OCR error matching wrong NTA entry), keep as Rank A
        records[1]["address"] = "東京都港区芝大門一丁目1番1号"
        cands2, _ = find_embedding_candidates(records, embedder)
        self.assertEqual(len(cands2), 1)
        self.assertEqual(cands2[0]["priority_rank"], "A")
        self.assertIn("corp_no_conflict", cands2[0]["evidence_tags"])
        self.assertIn("address_exact_match", cands2[0]["evidence_tags"])

    def test_cr_er_03_two_row_csv_and_human_approved_promotion(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            db_path = os.path.join(tmpdir, "base.db")
            csv_path = os.path.join(tmpdir, "review.csv")
            approval_log = os.path.join(tmpdir, "approved.json")
            aliases_json = os.path.join(tmpdir, "aliases.json")
            self._build_mock_base_db(db_path)

            with open(aliases_json, "w", encoding="utf-8") as f:
                json.dump({"aliases": {"既存": "(株)既存"}}, f, ensure_ascii=False)

            candidates = [
                {
                    "decision": None,
                    "priority_rank": "A",
                    "keep_unique_id": VALID_CORP_ID,
                    "absorb_unique_id": "U000000000001",
                    "entity_type_keep": "corporation",
                    "entity_type_absorb": "unidentified_corp",
                    "name_keep": "株式会社ミレマックス",
                    "name_absorb": "ミノレマックス",
                    "prefecture": "東京都",
                    "cos_sim": 0.9901,
                    "difflib_ratio": 0.6667,
                    "evidence_tags": "corp_no_match|address_exact_match",
                    "corp_no_keep": VALID_CORP_ID,
                    "corp_no_absorb": VALID_CORP_ID,
                    "address_keep": "東京都港区虎ノ門1-2-3",
                    "address_absorb": "東京都港区虎ノ門1-2-3",
                    "rep_keep": None,
                    "rep_absorb": None,
                    "review_note": None,
                },
                {
                    "decision": None,
                    "priority_rank": "C",
                    "keep_unique_id": "D000000000001",
                    "absorb_unique_id": "D000000000002",
                    "entity_type_keep": "political_org",
                    "entity_type_absorb": "political_org",
                    "name_keep": "東京都医師連盟",
                    "name_absorb": "東京都歯科医師連盟",
                    "prefecture": "東京都",
                    "cos_sim": 0.9850,
                    "difflib_ratio": 0.82,
                    "evidence_tags": "embedding_only",
                    "corp_no_keep": None,
                    "corp_no_absorb": None,
                    "address_keep": None,
                    "address_absorb": None,
                    "rep_keep": "鈴木花子",
                    "rep_absorb": None,
                    "review_note": None,
                },
            ]
            exported = export_review_csv(candidates, csv_path)
            self.assertEqual(exported, 2)

            # Verify AGENTS.md §6: UTF-8 BOM, row 1 physical names, row 2 Japanese logical names, literal NULL
            with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
                raw_rows = list(csv.reader(f))
            self.assertEqual(raw_rows[0], [c[0] for c in REVIEW_CSV_COLUMNS])
            self.assertEqual(raw_rows[1], [c[1] for c in REVIEW_CSV_COLUMNS])
            self.assertEqual(raw_rows[2][0], "NULL")
            self.assertEqual(raw_rows[2][-1], "NULL")

            # Simulate human review: row 1 approved, row 2 marked approve mistakenly (must be blocked by guard!), plus a reject row
            raw_rows[2][0] = "approve"
            raw_rows[3][0] = "approve"  # 東京都医師連盟 vs 東京都歯科医師連盟 -> re-guard must block!
            rejected_row = list(raw_rows[2])
            rejected_row[0] = "reject"
            rejected_row[2] = "D000000000001"
            rejected_row[3] = "D000000000002"
            raw_rows.append(rejected_row)
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(raw_rows)

            parsed = read_review_csv(csv_path)
            self.assertEqual(len(parsed), 3)

            # Dry-run must NOT mutate DB
            dry = apply_approved_merges(
                csv_path,
                base_db_path=db_path,
                approval_log_path=approval_log,
                aliases_json_path=aliases_json,
                update_aliases=True,
                execute=False,
            )
            self.assertEqual(dry["approved_candidates"], 1)
            self.assertEqual(len(dry["rejected_by_guard"]), 1)
            self.assertEqual(dry["rejected_by_guard"][0]["reason"], "profession_mismatch")
            self.assertEqual(dry["clusters_merged"], 0)
            self.assertFalse(os.path.exists(approval_log))

            # Execute promotion
            res = apply_approved_merges(
                csv_path,
                base_db_path=db_path,
                approval_log_path=approval_log,
                aliases_json_path=aliases_json,
                update_aliases=True,
                execute=True,
            )
            self.assertEqual(res["clusters_merged"], 1)
            self.assertEqual(res["approval_log_added"], 1)
            self.assertEqual(res["aliases_added"], 1)

            conn = sqlite3.connect(db_path)
            self.assertEqual(resolve_unique_entity_id(conn, "U000000000001"), VALID_CORP_ID)
            # Blocked/rejected pairs must stay unmerged
            self.assertEqual(resolve_unique_entity_id(conn, "D000000000002"), "D000000000002")
            conn.close()

            with open(aliases_json, "r", encoding="utf-8") as f:
                aliases_data = json.load(f)
            self.assertEqual(aliases_data["aliases"].get("ミノレマックス"), "株式会社ミレマックス")
            self.assertEqual(aliases_data["aliases"].get("既存"), "(株)既存")


if __name__ == "__main__":
    unittest.main()
