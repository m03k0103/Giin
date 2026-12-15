# -*- coding: utf-8 -*-
"""Streaming builder for local SQLite NTA Corporate Number index directly from 00_zenkoku_all_*.zip."""

import argparse
import csv
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Dict, List, Optional, Tuple
import zipfile

from ..paths import get_default_nta_index_db, get_default_nta_zip

DEFAULT_NTA_ZIP_PATH = str(get_default_nta_zip())
DEFAULT_NTA_INDEX_DB_PATH = str(get_default_nta_index_db())

_VARIANT_PATH = (
    Path(__file__).resolve().parent.parent / "cleansing" / "dictionaries" / "variant_kanji.json"
)
_FW_ALNUM_TRANS = str.maketrans(
    {
        **{chr(0xFF10 + i): chr(0x30 + i) for i in range(10)},
        **{chr(0xFF21 + i): chr(0x41 + i) for i in range(26)},
        **{chr(0xFF41 + i): chr(0x61 + i) for i in range(26)},
    }
)


def _load_variant_trans() -> Dict[int, str]:
    if not _VARIANT_PATH.exists():
        return {}
    with open(_VARIANT_PATH, "r", encoding="utf-8") as f:
        variants = json.load(f).get("variants", {})
    return str.maketrans(variants)


_VARIANT_TRANS = _load_variant_trans()


def normalize_corp_key(name: Optional[str]) -> str:
    """Normalize corporate/organization name to canonical matching key (space-free + variants + ASCII alnum)."""
    if not name:
        return ""
    s = str(name).translate(_FW_ALNUM_TRANS)
    s = re.sub(r"[\s\u3000]+", "", s)
    if _VARIANT_TRANS:
        s = s.translate(_VARIANT_TRANS)
    return s


def build_nta_index_from_zip(
    zip_path: str = DEFAULT_NTA_ZIP_PATH,
    index_db_path: str = DEFAULT_NTA_INDEX_DB_PATH,
    limit: Optional[int] = None,
    batch_size: int = 50000,
) -> Dict[str, int]:
    """Stream NTA CSV inside zip_path without unpacking and populate fast SQLite lookup index."""
    t0 = time.perf_counter()
    if not os.path.exists(zip_path):
        raise FileNotFoundError(f"NTA corporate number zip not found: {zip_path}")

    parent = os.path.dirname(os.path.abspath(index_db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_db = index_db_path + ".tmp"
    for p in (tmp_db, tmp_db + "-wal", tmp_db + "-shm"):
        if os.path.exists(p):
            os.remove(p)

    conn = sqlite3.connect(tmp_db)
    conn.execute("PRAGMA journal_mode = MEMORY;")
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -200000;")

    conn.executescript(
        """
        CREATE TABLE nta_corporations (
            corporate_number TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            entity_key TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT '',
            prefecture TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '',
            street TEXT NOT NULL DEFAULT '',
            post_code TEXT NOT NULL DEFAULT '',
            close_date TEXT NOT NULL DEFAULT ''
        );
        """
    )

    total_read = 0
    total_indexed = 0
    batch: List[Tuple[str, str, str, str, str, str, str, str, str]] = []

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                raise RuntimeError(f"No .csv entry found inside {zip_path}")
            target_entry = csv_names[0]
            with zf.open(target_entry, "r") as raw_stream:
                text_stream = io.TextIOWrapper(raw_stream, encoding="cp932", errors="replace", newline="")
                reader = csv.reader(text_stream)
                for row in reader:
                    if len(row) < 24:
                        continue
                    total_read += 1
                    latest_flag = row[23].strip()
                    if latest_flag != "1":
                        continue
                    corp_num = row[1].strip()
                    corp_name = row[6].strip()
                    if not corp_num or not corp_name:
                        continue
                    entity_key = normalize_corp_key(corp_name)
                    batch.append(
                        (
                            corp_num,
                            corp_name,
                            entity_key,
                            row[8].strip(),
                            row[9].strip(),
                            row[10].strip(),
                            row[11].strip(),
                            row[15].strip(),
                            row[18].strip(),
                        )
                    )
                    total_indexed += 1
                    if len(batch) >= batch_size:
                        conn.executemany(
                            "INSERT OR REPLACE INTO nta_corporations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            batch,
                        )
                        batch.clear()
                        if total_indexed % 500000 == 0:
                            print(f"[NTA INDEX] Indexed {total_indexed:,} latest rows ({time.perf_counter() - t0:.1f}s)...", flush=True)
                    if limit is not None and total_indexed >= limit:
                        break

        if batch:
            conn.executemany(
                "INSERT OR REPLACE INTO nta_corporations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                batch,
            )
            batch.clear()

        conn.commit()
        print(f"[NTA INDEX] Creating lookup indexes on {total_indexed:,} rows...", flush=True)
        conn.execute("CREATE INDEX idx_nta_entity_key ON nta_corporations(entity_key);")
        conn.execute("CREATE INDEX idx_nta_key_pref ON nta_corporations(entity_key, prefecture);")
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_db, index_db_path)
    elapsed = round(time.perf_counter() - t0, 2)
    print(f"[NTA INDEX] Done: indexed={total_indexed:,} / read={total_read:,} in {elapsed}s -> {index_db_path}", flush=True)
    return {
        "total_read": total_read,
        "total_indexed": total_indexed,
        "elapsed_sec": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build local SQLite index from NTA corporate number ZIP.")
    parser.add_argument("--zip", default=DEFAULT_NTA_ZIP_PATH, help="Path to 00_zenkoku_all_*.zip")
    parser.add_argument("--db", default=DEFAULT_NTA_INDEX_DB_PATH, help="Output SQLite index DB path")
    parser.add_argument("--limit", type=int, default=None, help="Optional max latest rows to index")
    args = parser.parse_args()
    build_nta_index_from_zip(zip_path=args.zip, index_db_path=args.db, limit=args.limit)


if __name__ == "__main__":
    main()
