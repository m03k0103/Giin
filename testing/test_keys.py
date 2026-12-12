# -*- coding: utf-8 -*-
"""Unit tests for pipeline/keys.py (canonical key specification)."""

from pathlib import Path
import sys
import unittest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.keys import (
    EDGE_TYPES,
    FISCAL_YEAR_RE,
    NODE_ID_RE,
    SYNTHETIC_SUFFIXES,
    fiscal_year_code,
    fiscal_year_label,
    is_valid_node_id,
    make_edge_id,
    make_line_uid,
    make_node_id,
)


class TestKeys(unittest.TestCase):
    def test_fiscal_year_conversions(self) -> None:
        self.assertEqual(fiscal_year_code("令和7年"), "R7")
        self.assertEqual(fiscal_year_code("令和7年分"), "R7")
        self.assertEqual(fiscal_year_code("令和元年"), "R1")
        self.assertEqual(fiscal_year_code("2025"), "R7")
        self.assertEqual(fiscal_year_code("2025年"), "R7")
        self.assertEqual(fiscal_year_code("2019"), "R1")
        self.assertEqual(fiscal_year_code("r7"), "R7")
        self.assertEqual(fiscal_year_code("R7"), "R7")

        self.assertEqual(fiscal_year_label("R7"), "令和7年")
        self.assertEqual(fiscal_year_label("R1"), "令和元年")

        for bad in ("", "   ", "R0", "平成30年", "2018", "abc"):
            with self.assertRaises(ValueError):
                fiscal_year_code(bad)
        for bad_code in ("", "令和7年", "R0", "R-1", "2025"):
            with self.assertRaises(ValueError):
                fiscal_year_label(bad_code)

        self.assertRegex("R7", FISCAL_YEAR_RE)

    def test_make_line_uid(self) -> None:
        self.assertEqual(make_line_uid(9568, 7, 123), "9568-07-123")
        self.assertEqual(make_line_uid(1, 1, 1), "1-01-1")
        self.assertEqual(make_line_uid(10, 20, 5), "10-20-5")
        self.assertEqual(make_line_uid(10, 1015, 9), "10-1015-9")
        self.assertEqual(make_line_uid(10, 1016, 9), "10-1016-9")

        for bad_args in (
            (0, 7, 1),
            (1, 0, 1),
            (1, 21, 1),
            (1, 1014, 1),
            (1, 7, 0),
            (True, 7, 1),
        ):
            with self.assertRaises(ValueError):
                make_line_uid(*bad_args)

    def test_make_node_id(self) -> None:
        eid = "D000000005862"
        self.assertEqual(make_node_id(eid), eid)
        self.assertEqual(make_node_id(eid, "other_in"), f"{eid}#other_in")
        self.assertEqual(make_node_id(eid, "other_out"), f"{eid}#other_out")
        self.assertTrue(is_valid_node_id(f"{eid}#other_in"))
        self.assertRegex(f"{eid}#other_out", NODE_ID_RE)
        self.assertEqual(SYNTHETIC_SUFFIXES, ("other_in", "other_out"))

        with self.assertRaises(ValueError):
            make_node_id("org:485")
        with self.assertRaises(ValueError):
            make_node_id(eid, "other_mid")

    def test_make_edge_id_determinism(self) -> None:
        src = "P000000000001"
        tgt = "D000000005862"
        e1 = make_edge_id("R7", src, tgt, "income", "個人からの寄附")
        e2 = make_edge_id("R7", src, tgt, "income", "個人からの寄附")
        self.assertEqual(e1, e2)
        self.assertTrue(e1.startswith(f"R7:{src}>{tgt}:income:"))

        e_empty = make_edge_id("R7", src, tgt, "affiliation", "")
        e_none = make_edge_id("R7", src, tgt, "affiliation", None)
        self.assertEqual(e_empty, e_none)
        self.assertNotEqual(e1, e_empty)
        self.assertEqual(EDGE_TYPES, ("income", "expense", "affiliation"))

        with self.assertRaises(ValueError):
            make_edge_id("令和7年", src, tgt, "income", "x")
        with self.assertRaises(ValueError):
            make_edge_id("R7", "bad", tgt, "income", "x")
        with self.assertRaises(ValueError):
            make_edge_id("R7", src, tgt, "grant", "x")


if __name__ == "__main__":
    unittest.main()
