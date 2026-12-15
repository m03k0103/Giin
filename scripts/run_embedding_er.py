# -*- coding: utf-8 -*-
"""
scripts/run_embedding_er.py - NPU/iGPU Embedding 名寄せ補助候補抽出 & 人手承認昇格 CLI (CR-ER-01..03)

使い方:
  1. 候補抽出（自動マージ一切なし・2行ヘッダレビューCSV出力）:
     .venv_npu\\Scripts\\python.exe scripts/run_embedding_er.py extract --out data/private/er_review_candidates.csv

  2. 人手承認済CSVの適用（デフォルト dry-run、--execute で base.db クラスタ統合＆台帳反映）:
     python scripts/run_embedding_er.py apply --csv data/private/er_review_candidates.csv --execute
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Optional

# Windows環境におけるコンソール文字化け（CP932 / UTF-8）対策
if sys.platform == "win32":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.entity_id.nta_index import DEFAULT_NTA_INDEX_DB_PATH
from pipeline.entity_id.resolver import LocalNtaCorporateResolver
from pipeline.entity_resolution import (
    DEFAULT_EMBEDDING_CACHE_DIR,
    DEFAULT_EMBEDDING_MODEL_DIR,
    DEFAULT_TARGET_ENTITY_TYPES,
    OnnxEmbeddingModel,
    apply_approved_merges,
    export_review_csv,
    find_embedding_candidates,
    load_active_entities,
)

from pipeline.paths import get_default_base_db, get_private_data_dir

DEFAULT_BASE_DB = get_default_base_db()
DEFAULT_REVIEW_CSV = get_private_data_dir() / "er_review_candidates.csv"
DEFAULT_APPROVAL_LOG = get_private_data_dir() / "er_approved_merges.json"
DEFAULT_ALIASES_JSON = _REPO_ROOT / "pipeline" / "cleansing" / "dictionaries" / "donor_name_aliases.json"


def _cmd_extract(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    db_path = Path(args.db_path)
    if not db_path.is_file():
        print(f"[ERROR] base.db が見つかりません: {db_path}", file=sys.stderr)
        return 1

    types = tuple(t.strip() for t in str(args.entity_types).split(",") if t.strip())
    if not types:
        types = DEFAULT_TARGET_ENTITY_TYPES

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30.0)
    try:
        records = load_active_entities(conn, entity_types=types, limit=args.limit)
    finally:
        conn.close()

    print(f"[LOAD] base.db={db_path} | target_entities={len(records):,} | types={list(types)}", flush=True)
    if len(records) < 2:
        count = export_review_csv([], args.out)
        print(f"[DONE] 候補対象が 2 件未満のため空シートを出力: {args.out} ({count} 行)")
        return 0

    embedder = OnnxEmbeddingModel(
        model_dir=args.model_dir,
        device=args.device,
        seq_len=args.seq_len,
        batch_size=args.batch_size,
        cache_dir=args.cache_dir,
    )
    print(f"[EMBEDDER] active_backend={embedder.active_backend} | model_dir={args.model_dir}", flush=True)

    nta_resolver: Optional[Any] = None
    nta_db = Path(args.nta_db) if args.nta_db else None
    if nta_db and nta_db.is_file():
        try:
            nta_resolver = LocalNtaCorporateResolver(index_db_path=str(nta_db))
            nta_resolver.preflight_check()
            print(f"[NTA] ローカル索引接続完了: {nta_db}", flush=True)
        except Exception as exc:
            print(f"[WARN] NTA 索引利用スキップ ({exc})", file=sys.stderr)
            nta_resolver = None

    try:
        candidates, stats = find_embedding_candidates(
            records,
            embedder,
            top_k=args.top_k,
            min_cos=args.min_cos,
            max_difflib=args.max_difflib,
            nta_index=nta_resolver,
        )
    finally:
        if nta_resolver is not None:
            nta_resolver.close()

    exported = export_review_csv(candidates, args.out)
    elapsed = round(time.perf_counter() - t0, 2)
    stats["active_backend"] = embedder.active_backend
    stats["elapsed_sec"] = elapsed
    stats["out_csv"] = str(args.out)

    print(f"[DONE] 候補レビューCSV出力: {args.out} ({exported:,} 件, {elapsed:.2f}s)", flush=True)
    print(json.dumps(stats, ensure_ascii=False, indent=2), flush=True)
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    summary = apply_approved_merges(
        args.csv,
        base_db_path=str(args.db_path) if args.db_path else None,
        approval_log_path=str(args.approval_log) if args.approval_log else None,
        aliases_json_path=str(args.aliases_json) if args.aliases_json else None,
        update_aliases=bool(args.update_aliases),
        execute=bool(args.execute),
        force_skip_guard=bool(args.force_skip_guard),
    )
    mode_label = "EXECUTE" if args.execute else "DRY-RUN"
    print(f"[{mode_label}] 承認昇格サマリー:", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="NPU/iGPU Embedding 活用 名寄せ補助候補抽出・人手承認昇格ワークフロー (CR-ER-01..03)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract", help="候補ペアを抽出し 2行ヘッダレビューCSVを出力（自動統合なし）")
    p_ext.add_argument("--db-path", default=str(DEFAULT_BASE_DB))
    p_ext.add_argument("--nta-db", default=str(DEFAULT_NTA_INDEX_DB_PATH))
    p_ext.add_argument("--model-dir", default=str(DEFAULT_EMBEDDING_MODEL_DIR))
    p_ext.add_argument("--cache-dir", default=str(DEFAULT_EMBEDDING_CACHE_DIR))
    p_ext.add_argument("--device", default="auto", choices=["auto", "gpu", "npu", "cpu", "ort_cpu"])
    p_ext.add_argument("--seq-len", type=int, default=64)
    p_ext.add_argument("--batch-size", type=int, default=16)
    p_ext.add_argument("--entity-types", default=",".join(DEFAULT_TARGET_ENTITY_TYPES))
    p_ext.add_argument("--limit", type=int, default=None)
    p_ext.add_argument("--top-k", type=int, default=5)
    p_ext.add_argument("--min-cos", type=float, default=0.90)
    p_ext.add_argument("--max-difflib", type=float, default=0.90)
    p_ext.add_argument("--out", default=str(DEFAULT_REVIEW_CSV))

    p_app = sub.add_parser("apply", help="人手レビュー済CSVの approve 行のみを base.db / 台帳 / 辞書へ昇格")
    p_app.add_argument("--csv", required=True, help="レビュー記入済 CSV パス")
    p_app.add_argument("--db-path", default=str(DEFAULT_BASE_DB))
    p_app.add_argument("--approval-log", default=str(DEFAULT_APPROVAL_LOG))
    p_app.add_argument("--aliases-json", default=str(DEFAULT_ALIASES_JSON))
    p_app.add_argument("--update-aliases", action="store_true", help="donor_name_aliases.json へも追記")
    p_app.add_argument("--execute", action="store_true", help="実際にDB・台帳へ書き込む（未指定時は dry-run）")
    p_app.add_argument("--force-skip-guard", action="store_true", help="構造トークンガード再チェックをスキップ")

    args = parser.parse_args(argv)
    if args.command == "extract":
        return _cmd_extract(args)
    if args.command == "apply":
        return _cmd_apply(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
