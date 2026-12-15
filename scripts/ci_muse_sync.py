# -*- coding: utf-8 -*-
"""
scripts/ci_muse_sync.py - Automated Scope-1 Muse Sync & Stage 4 CI Orchestrator.

Intended for unattended execution on a Windows Self-hosted GitHub Actions Runner:
1. Verify Google Service Account credentials (Fail-Fast).
2. Create a WAL-free verified snapshot backup of `base.db`.
3. Sync completed Muse rows into `seijishikin_overrides/R7_verified.json`.
4. If new rows were applied, rebuild Stage 4 SSoT (`base.db` -> `political_funds_public.db` + JS exports)
   and sync `political_funds_public.db` to `GIIN_LOCAL_PUBLIC_DB_SYNC` if configured outside the checkout.
5. Optionally append TOP N remaining discrepancies back onto Muse (`--append-top`).
6. Write a Japanese Markdown report + JSON summary for GitHub Issue commenting.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.io_utils import atomic_write_json, atomic_write_text
from pipeline.paths import get_default_base_db
from scripts.sync_muse_sheet_overrides import _load_service_account_info


def compute_public_db_metrics(public_db_path: Path) -> Dict[str, Any]:
    """Compute discrepancy overview metrics directly from `political_funds_public.db`."""
    if not public_db_path.is_file():
        return {}
    conn = sqlite3.connect(f"file:{public_db_path}?mode=ro", uri=True, timeout=30.0)
    try:
        rows = conn.execute(
            """
            SELECT COALESCE(income_current_year, 0),
                   COALESCE(dues_amount,0)+COALESCE(donation_individual,0)+COALESCE(donation_corp,0)
                   +COALESCE(donation_political_org,0)+COALESCE(donation_anonymous,0)
                   +COALESCE(business_income_total,0)+COALESCE(loan_income_total,0)
                   +COALESCE(grant_income_total,0)+COALESCE(other_income_total,0),
                   COALESCE(total_expense, 0),
                   COALESCE(ordinary_expense_total,0)+COALESCE(political_expense_total,0)
            FROM reports
            """
        ).fetchall()
    finally:
        conn.close()

    total = len(rows)
    if total == 0:
        return {"total": 0, "exact_zero": 0, "exact_zero_pct": 0.0, "zero_denom": 0, "max_diff": 0}
    exact = sum(1 for ic, ib, te, eb in rows if int(ic) == int(ib) and int(te) == int(eb))
    zd = sum(1 for ic, ib, te, eb in rows if (int(ic) == 0 and int(ib) > 0) or (int(te) == 0 and int(eb) > 0))
    mx = max(abs(int(ic) - int(ib)) + abs(int(te) - int(eb)) for ic, ib, te, eb in rows)
    return {
        "total": total,
        "exact_zero": exact,
        "exact_zero_pct": round(exact * 100.0 / total, 1),
        "zero_denom": zd,
        "max_diff": mx,
    }


def _atomic_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.tmp")
    if tmp.exists():
        tmp.unlink()
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()


def build_markdown_report(summary: Dict[str, Any]) -> str:
    """Format a concise Japanese Markdown summary for GitHub Actions / Issue comments."""
    sync = summary.get("sync_overrides") or {}
    applied = int(sync.get("applied_count") or 0)
    already = int(sync.get("already_synced") or 0)
    incomplete = int(sync.get("incomplete_skipped") or 0)
    failed = int(sync.get("identity_failed") or 0)
    unresolved = int(sync.get("unresolved_rows") or 0)
    metrics = summary.get("public_db_metrics") or {}
    append_info = summary.get("append_top")

    lines: List[str] = ["### Muse スプレッドシート同期 実行結果"]
    if failed > 0:
        lines.append("")
        lines.append(f"> [!CAUTION]\n> 恒等式チェック NG が **{failed} 件** 検出されたため、該当行を修復後に再実行してください（Issue は自動クローズしません）。")
    lines.extend(
        [
            "",
            "| 項目 | 件数・値 |",
            "|:---|---:|",
            f"| 新規反映 (`applied_count`) | **{applied}** 件 |",
            f"| 既反映スキップ (`already_synced`) | {already} 件 |",
            f"| 未入力スキップ (`incomplete_skipped`) | {incomplete} 件 |",
            f"| 恒等式 NG (`identity_failed`) | {failed} 件 |",
            f"| 未紐付 (`unresolved_rows`) | {unresolved} 件 |",
            f"| Stage 4 再構築 | {'実行済' if summary.get('stage4_ran') else 'スキップ（新規反映 0 件）'} |",
        ]
    )

    if metrics:
        lines.extend(
            [
                "",
                "#### 全体指標 (`political_funds_public.db`)",
                f"- **0 円完全一致**: {metrics.get('exact_zero', 0):,} / {metrics.get('total', 0):,} 件 ({metrics.get('exact_zero_pct', 0.0):.1f}%)",
                f"- **分母 0 残件**: {metrics.get('zero_denom', 0):,} 件",
                f"- **最大乖離額**: {metrics.get('max_diff', 0):,} 円",
            ]
        )

    if append_info:
        lines.extend(
            [
                "",
                "#### 追加追記 (`--append-top`)",
                f"- 追記件数: **{append_info.get('appended_count', 0)}** 件（行 `{append_info.get('start_row')}`〜`{append_info.get('end_row')}`, sort=`{append_info.get('sort_by')}`）",
            ]
        )

    failed_rows = sync.get("failed_rows") or []
    if failed_rows:
        lines.extend(["", "#### 恒等式 NG 詳細"])
        for item in failed_rows[:20]:
            lines.append(f"- Row `{item.get('row')}` (UID `{item.get('report_uid')}`): {item.get('errors')}")

    return "\n".join(lines) + "\n"


def _run_py(script_rel: str, args: Sequence[str], *, capture_stdout: bool = False) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(_REPO_ROOT / script_rel), *args]
    proc = subprocess.run(
        cmd,
        cwd=str(_REPO_ROOT),
        capture_output=capture_stdout,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"{script_rel} failed (exit={proc.returncode}): {detail[-1000:]}")
    return proc


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CI Muse Sync + Stage 4 Orchestrator")
    parser.add_argument("--append-top", type=int, default=0, help="Optional: append N discrepancies after sync")
    parser.add_argument("--sort-by", choices=["diff", "rate"], default="diff")
    parser.add_argument("--skip-backup", action="store_true", help="Skip pre-sync DB snapshot backup")
    parser.add_argument("--allow-gsheets-cli", action="store_true", help="Allow gsheets CLI fallback if SA JSON unset")
    parser.add_argument("--report-md", default=str(_REPO_ROOT / "muse_sync_report.md"))
    parser.add_argument("--summary-json", default=str(_REPO_ROOT / "muse_sync_summary.json"))
    args = parser.parse_args(argv)

    sa_info = _load_service_account_info()
    if sa_info is None and not args.allow_gsheets_cli:
        raise RuntimeError(
            "[FAIL-FAST] Google Service Account credentials not configured. "
            "Set GOOGLE_SERVICE_ACCOUNT_JSON or GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT."
        )

    checkout_public_db = (_REPO_ROOT / "data" / "political_funds_public.db").resolve()
    local_sync_env = os.environ.get("GIIN_LOCAL_PUBLIC_DB_SYNC", "").strip()
    local_sync_db = Path(local_sync_env).resolve() if local_sync_env else None
    lookup_public_db = (
        checkout_public_db
        if checkout_public_db.is_file()
        else (local_sync_db if local_sync_db and local_sync_db.is_file() else checkout_public_db)
    )
    if not lookup_public_db.is_file():
        raise FileNotFoundError(f"[FAIL-FAST] Lookup public DB not found: {lookup_public_db}")

    base_db_path = get_default_base_db()
    if not base_db_path.is_file():
        raise FileNotFoundError(f"[FAIL-FAST] Master base.db not found: {base_db_path}")

    if not args.skip_backup:
        print("[CI_MUSE] Step 1: Creating verified base.db snapshot backup...", flush=True)
        _run_py("scripts/backup_private_dbs.py", ["--base-db", str(base_db_path)])

    print("[CI_MUSE] Step 2: Syncing Muse spreadsheet -> R7_verified.json...", flush=True)
    sync_proc = _run_py(
        "scripts/sync_muse_sheet_overrides.py",
        [
            "--public-db",
            str(lookup_public_db),
            "--base-db",
            str(base_db_path),
            "--sync-overrides",
            "--execute",
        ],
        capture_stdout=True,
    )
    sync_payload = json.loads(sync_proc.stdout.strip().splitlines()[-1])
    sync_stats = sync_payload.get("sync_overrides") or {}
    applied_count = int(sync_stats.get("applied_count") or 0)
    identity_failed = int(sync_stats.get("identity_failed") or 0)

    stage4_ran = False
    if applied_count > 0:
        print(f"[CI_MUSE] Step 3: applied_count={applied_count} -> Running Stage 4 rebuild...", flush=True)
        _run_py("scripts/run_phase1_refresh.py", ["--production", "--stage4-only"])
        stage4_ran = True
        lookup_public_db = checkout_public_db
        if local_sync_db and local_sync_db != checkout_public_db and checkout_public_db.is_file():
            print(f"[CI_MUSE] Syncing public.db -> {local_sync_db} ...", flush=True)
            _atomic_copy_file(checkout_public_db, local_sync_db)
    else:
        print("[CI_MUSE] Step 3: applied_count=0 -> Skipping Stage 4 rebuild.", flush=True)

    append_stats: Optional[Dict[str, Any]] = None
    if int(args.append_top) > 0:
        print(f"[CI_MUSE] Step 4: Appending TOP {args.append_top} (sort_by={args.sort_by})...", flush=True)
        app_proc = _run_py(
            "scripts/sync_muse_sheet_overrides.py",
            [
                "--public-db",
                str(lookup_public_db),
                "--base-db",
                str(base_db_path),
                "--append-top",
                str(args.append_top),
                "--sort-by",
                args.sort_by,
                "--execute",
            ],
            capture_stdout=True,
        )
        app_payload = json.loads(app_proc.stdout.strip().splitlines()[-1])
        append_stats = app_payload.get("append_top")

    metrics = compute_public_db_metrics(lookup_public_db)
    summary: Dict[str, Any] = {
        "sync_overrides": sync_stats,
        "stage4_ran": stage4_ran,
        "append_top": append_stats,
        "public_db_metrics": metrics,
        "has_changes_to_commit": applied_count > 0,
    }
    report_md = build_markdown_report(summary)
    atomic_write_text(Path(args.report_md), report_md)
    atomic_write_json(Path(args.summary_json), summary)
    print(report_md, flush=True)
    return 2 if identity_failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
