# -*- coding: utf-8 -*-
"""Sync OCR-verified overrides from the Muse Google Sheet into R7_verified.json and append pending targets.

Designed to minimize Google Sheets API quota usage:
- Each subcommand performs at most 1 read call (`gsheets readonly read`) and 1 batch write (`gsheets mutate batch`).
- Uses `report_uid` (`AC` column) and `org_unique_entity_id` (`AD` column) plus `db_sync_status` (`AE` column)
  so subsequent syncs skip already-applied rows and avoid re-scanning Drive/DB.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

import requests

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pipeline.paths import get_default_base_db, get_private_data_dir

DEFAULT_SPREADSHEET_ID = "1R9zWtXzp66wwDCYxXR7-n921fQLiX7VE1tCqASqMe-I"
DEFAULT_SHEET_NAME = "Muse"
DEFAULT_PUBLIC_DB = str(_REPO_ROOT / "data" / "political_funds_public.db")
DEFAULT_BASE_DB = str(get_default_base_db())
DEFAULT_VERIFIED_JSON = str(_REPO_ROOT / "seijishikin_overrides" / "R7_verified.json")

# Sheet columns A..AF (32 columns total):
# A: 出典PDF URL (pdf_url)
# B: Google Driveにおける位置 (gdrive_path)
# C: チェック (Check)
# D: 政治団体名 (org_name)
# E..V: 18 accounting columns
# W..AB: 6 spreadsheet formula check columns
# AC: 論理報告書UID (report_uid)
# AD: 政治団体Entity ID (org_unique_entity_id)
# AE: DB反映ステータス (db_sync_status)
# AF: 検算・反映メモ (sync_note)

NUMERIC_COL_KEYS: Tuple[Tuple[int, str], ...] = (
    (4, "carried_over_prev"),          # E
    (5, "income_current_year"),        # F
    (6, "income_total"),               # G
    (7, "expenditure_total"),          # H
    (8, "carried_over_next"),          # I
    (9, "dues_amount"),                # J
    (10, "donation_individual"),       # K
    (11, "donation_corp"),             # L
    (12, "donation_political_org"),    # M
    (13, "donation_subtotal"),         # N
    (14, "donation_anonymous"),        # O
    (15, "donation_total"),            # P
    (16, "business_income_total"),     # Q
    (17, "loan_income_total"),         # R
    (18, "grant_income_total"),        # S
    (19, "other_income_total"),        # T
    (20, "ordinary_expense_total"),    # U
    (21, "political_expense_total"),   # V
)

REQUIRED_MUSE_HEADERS_AC_AF: Tuple[List[str], List[str]] = (
    ["論理報告書UID", "政治団体Entity ID", "DB反映ステータス", "検算・反映メモ"],
    ["report_uid", "org_unique_entity_id", "db_sync_status", "sync_note"],
)

IDX_PDF_URL = 0
IDX_GDRIVE_PATH = 1
IDX_CHECK = 2
IDX_ORG_NAME = 3
IDX_REPORT_UID = 28     # AC
IDX_ENTITY_ID = 29      # AD
IDX_SYNC_STATUS = 30    # AE
IDX_SYNC_NOTE = 31      # AF

JST = timezone(timedelta(hours=9))


def parse_yen_int(val: Any) -> Optional[int]:
    """Parse spreadsheet currency/integer strings (e.g. '¥7,098,599') into int, or None if blank."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(val)
    s = str(val).strip()
    if not s or s in ("-", "―", "ー"):
        return None
    s_clean = re.sub(r"[¥￥,\s\u3000円]", "", s)
    if re.fullmatch(r"-?\d+", s_clean):
        return int(s_clean)
    return None


def local_pdf_to_gdrive_path(file_path: str, repo_root: Path = _REPO_ROOT) -> str:
    """Convert a local Giin PDF path into its Google Drive synced path label."""
    raw = str(file_path or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    try:
        rel = p.resolve(strict=False).relative_to(repo_root.resolve(strict=False))
        parts = rel.parts
    except Exception:
        # Fallback if drive letter casing or separator differs
        norm_raw = raw.replace("/", "\\")
        norm_root = str(repo_root).rstrip("\\/") + "\\"
        if norm_raw.lower().startswith(norm_root.lower()):
            parts = tuple(x for x in norm_raw[len(norm_root) :].split("\\") if x)
        else:
            parts = (p.name,) if p.name else ()
    if not parts:
        return ""
    return " > ".join(("パソコン", "マイ コンピュータ", "dev", "Giin") + parts)


def validate_accounting_identities(rec: Dict[str, int]) -> List[str]:
    """Validate all 6 political-funds summary/breakdown identities on an extracted row."""
    errors: List[str] = []
    if rec["carried_over_prev"] + rec["income_current_year"] != rec["income_total"]:
        errors.append(
            f"収入総額不一致({rec['carried_over_prev']}+{rec['income_current_year']}!={rec['income_total']})"
        )
    if rec["income_total"] - rec["expenditure_total"] != rec["carried_over_next"]:
        errors.append(
            f"翌年繰越不一致({rec['income_total']}-{rec['expenditure_total']}!={rec['carried_over_next']})"
        )
    don_sub = rec["donation_individual"] + rec["donation_corp"] + rec["donation_political_org"]
    if don_sub != rec["donation_subtotal"]:
        errors.append(f"寄附小計不一致({don_sub}!={rec['donation_subtotal']})")
    if rec["donation_subtotal"] + rec["donation_anonymous"] != rec["donation_total"]:
        errors.append(
            f"寄附合計不一致({rec['donation_subtotal']}+{rec['donation_anonymous']}!={rec['donation_total']})"
        )
    inc_sum = (
        rec["dues_amount"]
        + rec["donation_total"]
        + rec["business_income_total"]
        + rec["loan_income_total"]
        + rec["grant_income_total"]
        + rec["other_income_total"]
    )
    if inc_sum != rec["income_current_year"]:
        errors.append(f"本年収入内訳不一致({inc_sum}!={rec['income_current_year']})")
    exp_sum = rec["ordinary_expense_total"] + rec["political_expense_total"]
    if exp_sum != rec["expenditure_total"]:
        errors.append(f"支出内訳不一致({exp_sum}!={rec['expenditure_total']})")
    return errors


def _build_check_formulas_for_row(row_num: int) -> Tuple[str, List[str]]:
    """Return (C_col_formula, W_to_AB_6_formulas) matching the Muse template layout."""
    c_formula = f'=IF(COUNTA(W{row_num}:AB{row_num})=0, "", IF(COUNTIF(W{row_num}:AB{row_num}, "")>0, "", AND(W{row_num}:AB{row_num})))'
    checks = [
        f'=IFERROR(IF(COUNT(E{row_num},F{row_num},G{row_num})=0, "", E{row_num}+F{row_num}=G{row_num}), FALSE)',
        f'=IFERROR(IF(COUNT(F{row_num},J{row_num},P{row_num},Q{row_num},R{row_num},S{row_num},T{row_num})=0, "", F{row_num}=J{row_num}+P{row_num}+Q{row_num}+R{row_num}+S{row_num}+T{row_num}), FALSE)',
        f'=IFERROR(IF(COUNT(H{row_num},U{row_num},V{row_num})=0, "", H{row_num}=U{row_num}+V{row_num}), FALSE)',
        f'=IFERROR(IF(COUNT(I{row_num},G{row_num},H{row_num})=0, "", I{row_num}=G{row_num}-H{row_num}), FALSE)',
        f'=IFERROR(IF(COUNT(N{row_num},K{row_num},L{row_num},M{row_num})=0, "", N{row_num}=K{row_num}+L{row_num}+M{row_num}), FALSE)',
        f'=IFERROR(IF(COUNT(P{row_num},N{row_num},O{row_num})=0, "", P{row_num}=N{row_num}+O{row_num}), FALSE)',
    ]
    return c_formula, checks


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _load_service_account_info(sa_json_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Load Google Service Account JSON from explicit path, content env, or file env."""
    if sa_json_path:
        p = Path(sa_json_path)
        if not p.is_file():
            raise FileNotFoundError(f"[FAIL-FAST] Service account JSON not found: {p}")
        return json.loads(p.read_text(encoding="utf-8"))

    content_env = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON_CONTENT", "").strip()
    if content_env:
        return json.loads(content_env)

    path_env = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if path_env:
        p = Path(path_env)
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def _build_service_account_jwt(sa_info: Dict[str, Any], *, now_ts: Optional[int] = None) -> str:
    """Create a signed RS256 JWT assertion for Google OAuth2 service-account token exchange."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    iat = int(now_ts if now_ts is not None else time.time())
    token_uri = str(sa_info.get("token_uri") or "https://oauth2.googleapis.com/token")
    header = {"alg": "RS256", "typ": "JWT"}
    if sa_info.get("private_key_id"):
        header["kid"] = str(sa_info["private_key_id"])
    claim = {
        "iss": str(sa_info["client_email"]),
        "scope": "https://www.googleapis.com/auth/spreadsheets",
        "aud": token_uri,
        "iat": iat,
        "exp": iat + 3600,
    }
    signing_input = (
        f"{_b64url_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64url_encode(json.dumps(claim, separators=(',', ':')).encode('utf-8'))}"
    ).encode("ascii")
    private_key = serialization.load_pem_private_key(
        str(sa_info["private_key"]).encode("utf-8"),
        password=None,
    )
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input.decode('ascii')}.{_b64url_encode(signature)}"


def _get_service_account_access_token(sa_info: Dict[str, Any]) -> str:
    token_uri = str(sa_info.get("token_uri") or "https://oauth2.googleapis.com/token")
    assertion = _build_service_account_jwt(sa_info)
    resp = requests.post(
        token_uri,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        },
        timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise RuntimeError(f"Service account token exchange returned no access_token: {payload}")
    return token


def _sheets_api_read_rows(
    spreadsheet_id: str,
    sheet_name: str,
    read_range: str,
    access_token: str,
) -> List[List[Any]]:
    a1 = f"{sheet_name}!{read_range}"
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet_id, safe='')}"
        f"/values/{quote(a1, safe='')}?valueRenderOption=FORMATTED_VALUE"
    )
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    vals = data.get("values") if isinstance(data, dict) else []
    return vals if isinstance(vals, list) else []


def _sheets_api_batch_write(
    spreadsheet_id: str,
    ops: List[Dict[str, Any]],
    access_token: str,
) -> str:
    url = (
        f"https://sheets.googleapis.com/v4/spreadsheets/{quote(spreadsheet_id, safe='')}"
        "/values:batchUpdate"
    )
    body = {
        "valueInputOption": "USER_ENTERED",
        "data": [{"range": op["range"], "values": op["data"]} for op in ops],
    }
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json=body,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.text


def _run_gsheets_cmd(args: Sequence[str]) -> str:
    """Invoke gsheets CLI via shell so Windows Antigravity shim + OAuth works."""
    if os.name == "nt":
        quoted = subprocess.list2cmdline(["gsheets", *args])
        proc = subprocess.run(quoted, shell=True, capture_output=True, text=True, encoding="utf-8", check=False)
    else:
        proc = subprocess.run(["gsheets", *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"gsheets {' '.join(args)} failed ({proc.returncode}): {proc.stderr or proc.stdout}")
    return proc.stdout


def read_muse_rows(
    spreadsheet_id: str,
    sheet_name: str,
    read_range: str = "A1:AF",
    *,
    service_account_json: Optional[str] = None,
) -> List[List[Any]]:
    sa_info = _load_service_account_info(service_account_json)
    if sa_info is not None:
        token = _get_service_account_access_token(sa_info)
        return _sheets_api_read_rows(spreadsheet_id, sheet_name, read_range, token)
    out = _run_gsheets_cmd(["readonly", "read", spreadsheet_id, f"{sheet_name}!{read_range}", "--json"])
    data = json.loads(out or "[]")
    return data if isinstance(data, list) else []


def batch_write_sheet(
    spreadsheet_id: str,
    ops: List[Dict[str, Any]],
    *,
    service_account_json: Optional[str] = None,
) -> str:
    if not ops:
        return "0 operations (skipped)"
    sa_info = _load_service_account_info(service_account_json)
    if sa_info is not None:
        token = _get_service_account_access_token(sa_info)
        return _sheets_api_batch_write(spreadsheet_id, ops, token)
    tmp_dir = get_private_data_dir()
    tmp_dir.mkdir(parents=True, exist_ok=True)
    req_path = tmp_dir / "_muse_batch_tmp.json"
    try:
        req_path.write_text(json.dumps(ops, ensure_ascii=False, indent=2), encoding="utf-8")
        return _run_gsheets_cmd(["mutate", "batch", spreadsheet_id, "-f", str(req_path), "--json"])
    finally:
        if req_path.exists():
            req_path.unlink()


def _cell(row: List[Any], idx: int) -> str:
    if idx < 0 or idx >= len(row) or row[idx] is None:
        return ""
    return str(row[idx]).strip()


def _load_report_lookup(
    public_conn: sqlite3.Connection,
) -> Tuple[Dict[int, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    sql = """
        SELECT r.report_uid, r.org_unique_entity_id, r.pdf_url, r.source_pdf_name, e.canonical_name
        FROM reports r
        LEFT JOIN entities e ON e.unique_entity_id = r.org_unique_entity_id
    """
    by_uid: Dict[int, Dict[str, Any]] = {}
    by_url: Dict[str, Dict[str, Any]] = {}
    for uid, eid, url, src_pdf, cname in public_conn.execute(sql).fetchall():
        rec = {
            "report_uid": int(uid),
            "org_unique_entity_id": str(eid or ""),
            "pdf_url": str(url or "").strip(),
            "source_pdf_name": str(src_pdf or "").strip(),
            "canonical_name": str(cname or "").strip(),
        }
        by_uid[int(uid)] = rec
        if rec["pdf_url"]:
            by_url.setdefault(rec["pdf_url"], rec)
    return by_uid, by_url


def apply_overrides_from_rows(
    sheet_rows: List[List[Any]],
    *,
    public_conn: sqlite3.Connection,
    verified_json_path: Path,
    sheet_name: str = DEFAULT_SHEET_NAME,
    execute: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Validate and apply completed Muse rows into R7_verified.json, returning summary + sheet batch ops."""
    by_uid, by_url = _load_report_lookup(public_conn)
    verified_data: Dict[str, Any] = {}
    if verified_json_path.exists():
        verified_data = json.loads(verified_json_path.read_text(encoding="utf-8"))

    today_str = datetime.now(JST).strftime("%Y-%m-%d")
    batch_ops: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {
        "rows_scanned": max(0, len(sheet_rows) - 2),
        "already_synced": 0,
        "incomplete_skipped": 0,
        "applied_count": 0,
        "identity_failed": 0,
        "unresolved_rows": 0,
        "applied_uids": [],
        "failed_rows": [],
    }

    for row_idx in range(2, len(sheet_rows)):
        row = sheet_rows[row_idx]
        sheet_row_num = row_idx + 1
        cur_status = _cell(row, IDX_SYNC_STATUS)
        if cur_status.startswith("反映済"):
            stats["already_synced"] += 1
            continue

        uid_str = _cell(row, IDX_REPORT_UID)
        pdf_url = _cell(row, IDX_PDF_URL)
        meta: Optional[Dict[str, Any]] = None
        if uid_str.isdigit():
            meta = by_uid.get(int(uid_str))
        if meta is None and pdf_url:
            meta = by_url.get(pdf_url)

        parsed_nums: Dict[str, int] = {}
        missing_cols: List[str] = []
        for col_idx, key in NUMERIC_COL_KEYS:
            val = parse_yen_int(_cell(row, col_idx))
            if val is None:
                missing_cols.append(key)
            else:
                parsed_nums[key] = val

        # Backfill UID / Entity ID even on pending rows if missing on sheet
        if missing_cols:
            stats["incomplete_skipped"] += 1
            if meta is not None and not uid_str:
                batch_ops.append({
                    "op": "write",
                    "range": f"{sheet_name}!AC{sheet_row_num}:AD{sheet_row_num}",
                    "data": [[meta["report_uid"], meta["org_unique_entity_id"]]],
                })
            continue

        if meta is None or not meta["source_pdf_name"]:
            stats["unresolved_rows"] += 1
            batch_ops.append({
                "op": "write",
                "range": f"{sheet_name}!AE{sheet_row_num}:AF{sheet_row_num}",
                "data": [["未紐付", "report_uid/URLをpublic.dbで特定できず"]],
            })
            continue

        id_errors = validate_accounting_identities(parsed_nums)
        if id_errors:
            stats["identity_failed"] += 1
            err_msg = "; ".join(id_errors)
            stats["failed_rows"].append({"row": sheet_row_num, "report_uid": meta["report_uid"], "errors": err_msg})
            batch_ops.append({
                "op": "write",
                "range": f"{sheet_name}!AC{sheet_row_num}:AF{sheet_row_num}",
                "data": [[meta["report_uid"], meta["org_unique_entity_id"], "恒等式NG", err_msg]],
            })
            continue

        org_name = _cell(row, IDX_ORG_NAME) or meta["canonical_name"]
        entry = {
            "report_uid": meta["report_uid"],
            "name": org_name,
            "carried_over_prev": parsed_nums["carried_over_prev"],
            "income_current_year": parsed_nums["income_current_year"],
            "income_total": parsed_nums["income_total"],
            "expenditure_total": parsed_nums["expenditure_total"],
            "carried_over_next": parsed_nums["carried_over_next"],
            "dues_amount": parsed_nums["dues_amount"],
            "donation_individual": parsed_nums["donation_individual"],
            "donation_corp": parsed_nums["donation_corp"],
            "donation_political_org": parsed_nums["donation_political_org"],
            "donation_anonymous": parsed_nums["donation_anonymous"],
            "donation_subtotal": parsed_nums["donation_subtotal"],
            "donation_total": parsed_nums["donation_total"],
            "business_income_total": parsed_nums["business_income_total"],
            "loan_income_total": parsed_nums["loan_income_total"],
            "grant_income_total": parsed_nums["grant_income_total"],
            "other_income_total": parsed_nums["other_income_total"],
            "ordinary_expense_total": parsed_nums["ordinary_expense_total"],
            "political_expense_total": parsed_nums["political_expense_total"],
            "note": f"Museスプレッドシート読取確定・1円完全一致 ({today_str})",
        }
        verified_data[meta["source_pdf_name"]] = entry
        stats["applied_count"] += 1
        stats["applied_uids"].append(meta["report_uid"])
        batch_ops.append({
            "op": "write",
            "range": f"{sheet_name}!AC{sheet_row_num}:AF{sheet_row_num}",
            "data": [[meta["report_uid"], meta["org_unique_entity_id"], f"反映済 ({today_str})", "1円完全一致・R7_verified登録済"]],
        })

    if execute and stats["applied_count"] > 0:
        tmp = verified_json_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(verified_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, verified_json_path)

    return stats, batch_ops


def build_append_top_rows(
    sheet_rows: List[List[Any]],
    *,
    public_conn: sqlite3.Connection,
    base_conn: sqlite3.Connection,
    limit_n: int,
    sort_by: str = "diff",
    fund_management_only: bool = False,
    diet_related_only: bool = False,
    min_diff: int = 0,
    max_diff: Optional[int] = None,
    note_prefix: str = "",
    sheet_name: str = DEFAULT_SHEET_NAME,
    repo_root: Path = _REPO_ROOT,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Query top N highest-discrepancy reports absent from Muse and build 1 batch write op."""
    seen_uids: set[int] = set()
    seen_urls: set[str] = set()
    for r in sheet_rows[2:]:
        u_str = _cell(r, IDX_REPORT_UID)
        if u_str.isdigit():
            seen_uids.add(int(u_str))
        u_url = _cell(r, IDX_PDF_URL)
        if u_url:
            seen_urls.add(u_url)

    join_sql = ""
    where_clauses: List[str] = []
    if fund_management_only or diet_related_only:
        join_sql = "JOIN organizations o ON o.unique_entity_id = r.org_unique_entity_id"
        if fund_management_only:
            where_clauses.append("COALESCE(o.is_fund_management_org, 0) = 1")
        if diet_related_only:
            where_clauses.append("COALESCE(o.is_diet_member_related_org, 0) = 1")
    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    sql = f"""
        SELECT r.report_uid, r.org_unique_entity_id, r.pdf_url,
               COALESCE(r.income_current_year, 0) AS inc_cy,
               (
                   COALESCE(r.dues_amount,0)+COALESCE(r.donation_individual,0)+COALESCE(r.donation_corp,0)
                   +COALESCE(r.donation_political_org,0)+COALESCE(r.donation_anonymous,0)
                   +COALESCE(r.business_income_total,0)+COALESCE(r.loan_income_total,0)
                   +COALESCE(r.grant_income_total,0)+COALESCE(r.other_income_total,0)
               ) AS inc_bd,
               COALESCE(r.total_expense, 0) AS exp_tot,
               (
                   COALESCE(r.ordinary_expense_total,0)+COALESCE(r.political_expense_total,0)
               ) AS exp_bd
        FROM reports r
        {join_sql}
        {where_sql}
    """
    note_prefix_clean = str(note_prefix or "").strip()
    candidates: List[Tuple[Tuple[Any, ...], int, str, str, int, str]] = []
    for uid, eid, pdf_url, ic, ib, te, eb in public_conn.execute(sql).fetchall():
        uid_i = int(uid)
        url_s = str(pdf_url or "").strip()
        if uid_i in seen_uids or (url_s and url_s in seen_urls):
            continue
        ic_i, ib_i, te_i, eb_i = int(ic or 0), int(ib or 0), int(te or 0), int(eb or 0)
        inc_diff = abs(ic_i - ib_i)
        exp_diff = abs(te_i - eb_i)
        total_diff = inc_diff + exp_diff
        if total_diff < int(min_diff):
            continue
        if max_diff is not None and total_diff > int(max_diff):
            continue
        if sort_by == "rate":
            if total_diff == 0:
                continue
            inc_zero = ic_i == 0 and ib_i > 0
            exp_zero = te_i == 0 and eb_i > 0
            is_zero_denom = inc_zero or exp_zero
            inc_rate = float("inf") if inc_zero else (inc_diff / abs(ic_i) if ic_i != 0 else 0.0)
            exp_rate = float("inf") if exp_zero else (exp_diff / abs(te_i) if te_i != 0 else 0.0)
            max_rate = max(inc_rate, exp_rate)
            sort_key = (0 if is_zero_denom else 1, 0.0 if is_zero_denom else -max_rate, -total_diff, uid_i)
            note = (
                f"乖離率: ∞ (分母0) / 乖離額: {total_diff:,}円"
                if is_zero_denom
                else f"乖離率: {max_rate * 100:.1f}% / 乖離額: {total_diff:,}円"
            )
        else:
            sort_key = (-total_diff, uid_i)
            note = f"乖離額: {total_diff:,}円"
        if note_prefix_clean:
            note = f"{note_prefix_clean} {note}"
        candidates.append((sort_key, uid_i, str(eid or ""), url_s, total_diff, note))

    candidates.sort(key=lambda item: item[0])

    selected: List[Tuple[int, str, str, str, int, str]] = []
    for _, uid_i, eid, url_s, total_diff, note in candidates[:limit_n]:
        pf = base_conn.execute(
            "SELECT file_path FROM pdf_files WHERE report_uid = ? ORDER BY part_no ASC, file_id ASC LIMIT 1",
            (uid_i,),
        ).fetchone()
        gdrive_path = local_pdf_to_gdrive_path(str(pf[0]), repo_root=repo_root) if pf and pf[0] else ""
        selected.append((uid_i, eid, url_s, gdrive_path, total_diff, note))

    start_row = max(3, len(sheet_rows) + 1)
    out_rows: List[List[Any]] = []
    for idx, (uid_i, eid, url_s, gdrive_path, diff_v, note_s) in enumerate(selected):
        rnum = start_row + idx
        c_formula, w_ab_formulas = _build_check_formulas_for_row(rnum)
        row_data: List[Any] = [url_s, gdrive_path, c_formula] + [""] * 19 + w_ab_formulas + [
            uid_i,
            eid,
            "未反映",
            note_s,
        ]
        out_rows.append(row_data)

    end_row = start_row + len(out_rows) - 1
    batch_ops = (
        [{"op": "write", "range": f"{sheet_name}!A{start_row}:AF{end_row}", "data": out_rows}]
        if out_rows
        else []
    )
    stats = {
        "requested_n": limit_n,
        "sort_by": sort_by,
        "appended_count": len(out_rows),
        "start_row": start_row if out_rows else None,
        "end_row": end_row if out_rows else None,
        "max_diff": max((x[4] for x in selected), default=0),
        "min_diff": min((x[4] for x in selected), default=0),
    }
    return stats, batch_ops


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Low-quota Muse Google Sheet <-> R7_verified.json sync tool.")
    parser.add_argument("--spreadsheet-id", default=DEFAULT_SPREADSHEET_ID)
    parser.add_argument("--sheet", default=DEFAULT_SHEET_NAME)
    parser.add_argument("--public-db", default=DEFAULT_PUBLIC_DB)
    parser.add_argument("--base-db", default=DEFAULT_BASE_DB)
    parser.add_argument("--verified-json", default=DEFAULT_VERIFIED_JSON)
    parser.add_argument("--sync-overrides", action="store_true", help="Reflect completed sheet rows into R7_verified.json")
    parser.add_argument("--append-top", type=int, default=0, help="Append next top N highest-discrepancy reports to sheet")
    parser.add_argument("--sort-by", choices=["diff", "rate"], default="diff", help="Ranking metric for --append-top (default: diff)")
    parser.add_argument("--fund-management-only", action="store_true", help="Filter to is_fund_management_org=1")
    parser.add_argument("--diet-related-only", action="store_true", help="Filter to is_diet_member_related_org=1")
    parser.add_argument("--min-diff", type=int, default=0, help="Minimum total discrepancy amount (yen)")
    parser.add_argument("--max-diff", type=int, default=None, help="Maximum total discrepancy amount (yen)")
    parser.add_argument("--note-prefix", default="", help="Optional prefix prepended to sync_note")
    parser.add_argument("--service-account-json", default=None, help="Path to Google Cloud service account JSON key")
    parser.add_argument("--execute", action="store_true", help="Persist writes to R7_verified.json and Google Sheet")
    args = parser.parse_args(argv)

    if not args.sync_overrides and args.append_top <= 0:
        parser.error("Specify --sync-overrides and/or --append-top N")

    sheet_rows = read_muse_rows(
        args.spreadsheet_id,
        args.sheet,
        "A1:AF",
        service_account_json=args.service_account_json,
    )
    pconn = sqlite3.connect(f"file:{args.public_db}?mode=ro", uri=True, timeout=30.0)
    bconn = sqlite3.connect(f"file:{args.base_db}?mode=ro", uri=True, timeout=30.0)
    result: Dict[str, Any] = {"execute": bool(args.execute)}
    try:
        if args.sync_overrides:
            s_stats, s_ops = apply_overrides_from_rows(
                sheet_rows,
                public_conn=pconn,
                verified_json_path=Path(args.verified_json),
                sheet_name=args.sheet,
                execute=bool(args.execute),
            )
            if args.execute and s_ops:
                batch_write_sheet(
                    args.spreadsheet_id,
                    s_ops,
                    service_account_json=args.service_account_json,
                )
            result["sync_overrides"] = s_stats
            if args.append_top > 0 and s_stats["applied_count"] > 0 and args.execute:
                # Update cached local list in-memory to avoid an extra read API call
                pass

        if args.append_top > 0:
            a_stats, a_ops = build_append_top_rows(
                sheet_rows,
                public_conn=pconn,
                base_conn=bconn,
                limit_n=int(args.append_top),
                sort_by=args.sort_by,
                fund_management_only=bool(args.fund_management_only),
                diet_related_only=bool(args.diet_related_only),
                min_diff=int(args.min_diff),
                max_diff=args.max_diff,
                note_prefix=str(args.note_prefix or ""),
                sheet_name=args.sheet,
            )
            if args.execute and a_ops:
                batch_write_sheet(
                    args.spreadsheet_id,
                    a_ops,
                    service_account_json=args.service_account_json,
                )
            result["append_top"] = a_stats
    finally:
        pconn.close()
        bconn.close()

    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
