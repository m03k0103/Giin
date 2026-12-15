# -*- coding: utf-8 -*-
"""
scripts/repair_inter_org_and_roundtrip_l2.py - Drop 88 L2 決定的データ修復 & CR-IR-04 監査スクリプト

保存済み raw_text を用いて再 OCR ゼロで以下を修復・監査する（50 件分割コミット）:
  A) CR-IR-04 単一 PDF 内様式誤判定・合冊重複パート・注記頁・誤分類その13/その7 の是正
  B) _same_entity_hint 過結合による相手先名・住所上書き行の raw_text 復元・エンティティ再解決
  C) 西暦 202X/MM/DD 先頭 '20' の amount=20 誤抽出行の実金額・日付復元
  D) ,00000 5桁ゼロ膨張・分割日付連結外れ値・小計ノイズ行 (小言十/この頁*/合合計) の修正
  E) 同上記号行 (〃/"/!!/同上/上同) の同一様式内前行継承
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from pipeline.base_db import (  # noqa: E402
    _insert_expense_summary13_row,
    _parse_era_to_iso,
    repair_and_sanitize_detail_outliers,
)
from pipeline.cleansing.abr_geocoder import DEFAULT_ABR_CACHE_DB  # noqa: E402
from pipeline.cleansing.address import clean_address  # noqa: E402
from pipeline.cleansing.name import clean_name  # noqa: E402
from pipeline.core_etl import (  # noqa: E402
    _AbrCacheOnlyResolver,
    _is_ditto_token,
    _is_subtotal_leak_name,
)
from pipeline.domain import PREF_NAME_TO_CODE  # noqa: E402
PREF_CODE_TO_NAME = {v: k for k, v in PREF_NAME_TO_CODE.items()}
from pipeline.entity_id.registry import register_or_get_entity  # noqa: E402
from pipeline.entity_resolution.guards import (  # noqa: E402
    _extract_prefectures,
    check_structural_conflict,
)
from pipeline.forms import parse_form_detail_grid, parse_son13_expense_summary_structured  # noqa: E402
from pipeline.io_utils import utc_now_iso, write_two_row_csv  # noqa: E402
from pipeline.org_matching import build_political_org_reconcile_key  # noqa: E402
from pipeline.paths import get_default_base_db, get_phase1_refresh_dir  # noqa: E402

DEFAULT_BASE_DB = str(get_default_base_db())
DEFAULT_ROUNDTRIP_CSV = str(get_phase1_refresh_dir() / "roundtrip_audit_R7.csv")

DETAIL_TABLE_SPECS: Tuple[Tuple[int, str, str, str, str], ...] = (
    # (form_no, table_name, name_col, addr_col, date_col)
    (5, "form_05_grant_income", "grantor_name_raw", "office_address_raw", "date_str"),
    (7, "form_07_donations", "donor_name_raw", "address_raw", "date_str"),
    (11, "form_11_party_payments", "payer_name_raw", "address_raw", "date_str"),
    (14, "form_14_ordinary_expenses", "payee_name_raw", "address_raw", "date_str"),
    (15, "form_15_political_expenses", "payee_name_raw", "address_raw", "date_str"),
    (16, "form_16_grants_detail", "recipient_name_raw", "office_address_raw", "date_str"),
)

ROUNDTRIP_CSV_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("fiscal_year", "対象会計年度"),
    ("report_uid", "論理報告書UID"),
    ("org_name", "提出政治団体名"),
    ("counterparty_unique_entity_id", "相手先統一エンティティID"),
    ("counterparty_name", "相手先名称"),
    ("inc_forms", "収入様式番号"),
    ("inc_tx_count", "収入明細件数"),
    ("inc_amount", "収入金額"),
    ("exp_forms", "支出様式番号"),
    ("exp_categories", "支出費目"),
    ("exp_purposes", "支出目的"),
    ("exp_tx_count", "支出明細件数"),
    ("exp_amount", "支出金額"),
    ("inc_dates", "収入年月日一覧"),
    ("exp_dates", "支出年月日一覧"),
    ("audit_classification", "往復監査区分"),
)


def _compact(val: Optional[str]) -> str:
    return re.sub(r"[\s\u3000・･\"”“,、'`]+", "", unicodedata.normalize("NFKC", str(val or ""))).strip()


def _reparse_raw_line(form_no: int, raw_text: str) -> Optional[Dict[str, Any]]:
    cells = [(part.strip(), 1.0) for part in str(raw_text or "").split(" | ") if part.strip()]
    if not cells:
        return None
    rows, _ = parse_form_detail_grid(form_no, [cells])
    if not rows:
        return None
    return rows[0]


def _infer_detail_entity_type(form_no: int, parsed_name: str, extra_cat: str = "") -> str:
    if form_no in (5, 16):
        return "political_org"
    if extra_cat == "政治団体":
        return "political_org"
    if extra_cat == "法人その他の団体":
        return "corporation"
    if extra_cat == "個人":
        return "individual"
    cl = clean_name(parsed_name)
    if any(k in (cl.entity_key or "") for k in ("後援会", "支部", "政党", "政治団体", "連盟", "委員会", "連合会", "協議会", "を励ます会", "を支える会")):
        return "political_org"
    if cl.extra.get("is_organization"):
        return "corporation"
    return "individual"


def _resolve_entity_fields(
    conn: sqlite3.Connection,
    *,
    form_no: int,
    raw_name: str,
    raw_addr: str,
    hint_prefecture: str,
    extra_cat: str,
    address_resolver: Any,
) -> Tuple[str, str, str, str, str, str, str]:
    nm_field = clean_name(raw_name)
    cname = nm_field.cleaned_text or raw_name
    nkey = nm_field.entity_key or _compact(raw_name)
    addr_field = clean_address(raw_addr, resolver=address_resolver, hint_prefecture=hint_prefecture) if raw_addr else clean_address("")
    caddr = addr_field.cleaned_text or ""
    akey = addr_field.entity_key or ""
    pcode = str(addr_field.extra.get("postal_code") or "")
    pref = str(addr_field.extra.get("prefecture") or "").strip()
    if not pref and hint_prefecture:
        pref = ""
    pref_code = next((k for k, v in PREF_CODE_TO_NAME.items() if v == pref), "00")
    etype = _infer_detail_entity_type(form_no, cname, extra_cat=extra_cat)
    eid = ""
    if nkey and not _is_ditto_token(cname) and not _is_subtotal_leak_name(cname):
        eid = register_or_get_entity(
            conn,
            entity_type=etype,
            canonical_name=cname,
            entity_key=nkey,
            prefecture=pref,
            address=caddr,
            address_key=akey,
            occupation="",
            pref_code=pref_code,
            resolver=None,
            is_private=True,
        )
    return cname, nkey, caddr, akey, pcode, pref, eid


def _hint_pref_for_report(conn: sqlite3.Connection, report_uid: int) -> str:
    row = conn.execute("SELECT report_group_key FROM base_reports WHERE report_uid = ?", (report_uid,)).fetchone()
    if row and row[0] and "|" in str(row[0]):
        code = str(row[0]).split("|")[1].zfill(2)
        return PREF_CODE_TO_NAME.get(code, "")
    return ""


def _fix_phase_a_cr_ir_04(conn: sqlite3.Connection, dry_run: bool) -> Dict[str, int]:
    """Fix single-PDF misclassified forms, attached duplicate parts, and guide-example sheets."""
    stats = {
        "redacted_f07_supplements_removed": 0,
        "dup_f07_pages_removed": 0,
        "dup_report_part_pages_removed": 0,
        "guide_noise_pages_removed": 0,
        "misplaced_f13_pages_recovered": 0,
        "misplaced_f07_pages_migrated": 0,
        "misplaced_f07_rows_migrated": 0,
    }
    now = utc_now_iso()

    # A1: Address-redacted supplement sheets mistakenly ingested into form_15 (e.g. UID 9404 pages 126..138)
    red_pages = conn.execute(
        """
        SELECT DISTINCT report_uid, file_id, page_no
        FROM form_15_political_expenses
        WHERE (payee_name_raw LIKE 'その7%' AND raw_text LIKE '%---%')
           OR (raw_text LIKE 'その7%' AND raw_text LIKE '%-----%')
           OR (report_uid = 9404 AND raw_text LIKE 'その7%')
        """
    ).fetchall()
    stats["redacted_f07_supplements_removed"] = len(red_pages)
    if not dry_run:
        for ruid, fid, pno in red_pages:
            conn.execute("DELETE FROM form_15_political_expenses WHERE report_uid = ? AND file_id = ? AND page_no = ?", (ruid, fid, pno))
            conn.execute("UPDATE page_jobs SET form_no = 0 WHERE file_id = ? AND page_no = ?", (fid, pno))

    # A2: Duplicate その7 pages misclassified into form_14 when report_uid already has valid form_07_donations (e.g. UID 9223 p18..22)
    dup_f07 = conn.execute(
        """
        SELECT DISTINCT f14.report_uid, f14.file_id, f14.page_no
        FROM form_14_ordinary_expenses f14
        WHERE (f14.item_category IN ('個人', '法人その他の団体', '政治団体')
               OR f14.payee_name_raw IN ('その他の寄附', 'の他の寄附'))
          AND EXISTS (SELECT 1 FROM form_07_donations f7 WHERE f7.report_uid = f14.report_uid)
        """
    ).fetchall()
    stats["dup_f07_pages_removed"] = len(dup_f07)
    if not dry_run:
        for ruid, fid, pno in dup_f07:
            conn.execute("DELETE FROM form_14_ordinary_expenses WHERE report_uid = ? AND file_id = ? AND page_no = ?", (ruid, fid, pno))
            conn.execute("UPDATE page_jobs SET form_no = 0 WHERE file_id = ? AND page_no = ?", (fid, pno))

    # A3: Duplicate second report attached in single PDF (UID 2569 pages>=26, plus page 23 which is form_16 duplicated in form_15)
    uid2569_has_p26 = conn.execute(
        """
        SELECT COUNT(*) FROM form_15_political_expenses
        WHERE report_uid = 2569 AND page_no = 26 AND raw_text LIKE '%資金管理団体の指定の有無%'
        """
    ).fetchone()[0]
    if uid2569_has_p26:
        dup_pages_2569 = conn.execute(
            "SELECT DISTINCT file_id, page_no FROM form_15_political_expenses WHERE report_uid = 2569 AND (page_no >= 26 OR page_no = 23)"
        ).fetchall()
        stats["dup_report_part_pages_removed"] += len(dup_pages_2569)
        if not dry_run:
            conn.execute("DELETE FROM form_15_political_expenses WHERE report_uid = 2569 AND (page_no >= 26 OR page_no = 23)")
            conn.execute("DELETE FROM form_16_grants_detail WHERE report_uid = 2569 AND page_no >= 26")
            for fid, pno in dup_pages_2569:
                if int(pno) >= 26:
                    conn.execute("UPDATE page_jobs SET form_no = 0 WHERE file_id = ? AND page_no = ?", (fid, pno))

    # A4: Instructional/example pages mistakenly ingested as detail rows (e.g. 注意(1)参照 / (例)東京都港区)
    guide_pages = conn.execute(
        """
        SELECT DISTINCT report_uid, file_id, page_no
        FROM form_15_political_expenses
        WHERE raw_text LIKE '%注意(1)参照%'
           OR raw_text LIKE '%(例) 東京都港区%'
           OR raw_text LIKE '%(例)東京都港区%'
           OR raw_text LIKE '%からの寄附の合計が年間5万円を超える%'
        """
    ).fetchall()
    stats["guide_noise_pages_removed"] = len(guide_pages)
    if not dry_run:
        for ruid, fid, pno in guide_pages:
            conn.execute("DELETE FROM form_15_political_expenses WHERE report_uid = ? AND file_id = ? AND page_no = ?", (ruid, fid, pno))
            conn.execute("UPDATE page_jobs SET form_no = 0 WHERE file_id = ? AND page_no = ?", (fid, pno))

    # A5: form_13 summary pages misclassified into form_15 (contain '(1)人件費', '(2)光熱水費', '経常経費' structure)
    f13_in_15 = conn.execute(
        """
        SELECT report_uid, file_id, page_no
        FROM form_15_political_expenses
        WHERE item_category IN ('個人', '法人その他の団体', '政治団体')
        GROUP BY report_uid, file_id, page_no
        HAVING SUM(CASE WHEN purpose_raw LIKE '%人件費%' OR purpose_raw LIKE '%光熱水費%'
                             OR raw_text LIKE '%(1)人件費%' OR raw_text LIKE '%光熱水費%'
                             OR raw_text LIKE '%(2) 選 費%' OR raw_text LIKE '%(3) 品 費%' THEN 1 ELSE 0 END) >= 1
        """
    ).fetchall()
    stats["misplaced_f13_pages_recovered"] = len(f13_in_15)
    if not dry_run:
        for ruid, fid, pno in f13_in_15:
            existing_f13 = conn.execute("SELECT 1 FROM form_13_expense_summary WHERE report_uid = ?", (ruid,)).fetchone()
            if not existing_f13:
                raw_lines = [
                    r[0]
                    for r in conn.execute(
                        "SELECT raw_text FROM form_15_political_expenses WHERE report_uid = ? AND file_id = ? AND page_no = ? ORDER BY row_index, id",
                        (ruid, fid, pno),
                    ).fetchall()
                    if r[0]
                ]
                synth_grid = [[(p.strip(), 1.0) for p in ln.split(" | ") if p.strip()] for ln in raw_lines]
                s13 = parse_son13_expense_summary_structured(synth_grid, fallback_text="\n".join(raw_lines))
                if any(s13.get(k) is not None for k in ("ordinary_expense_total", "political_expense_total", "expense_grand_total")):
                    pj = conn.execute("SELECT job_id FROM page_jobs WHERE file_id = ? AND page_no = ?", (fid, pno)).fetchone()
                    jid = int(pj[0]) if pj else 0
                    _insert_expense_summary13_row(conn, int(ruid), int(fid), jid, int(pno), s13, now)
            conn.execute("DELETE FROM form_15_political_expenses WHERE report_uid = ? AND file_id = ? AND page_no = ?", (ruid, fid, pno))
            conn.execute("UPDATE page_jobs SET form_no = 13 WHERE file_id = ? AND page_no = ?", (fid, pno))

    # A6: Genuine non-duplicate form_07 pages misclassified into form_14 or form_15 (when existing form_07 == 0)
    for src_tbl in ("form_14_ordinary_expenses", "form_15_political_expenses"):
        cand_pages = conn.execute(
            f"""
            SELECT report_uid, file_id, page_no
            FROM {src_tbl}
            WHERE (item_category IN ('個人', '法人その他の団体', '政治団体')
                   OR payee_name_raw IN ('その他の寄附', 'の他の寄附'))
              AND report_uid NOT IN (SELECT DISTINCT report_uid FROM form_07_donations)
            GROUP BY report_uid, file_id, page_no
            HAVING SUM(CASE WHEN purpose_raw IS NULL AND (date_str IS NOT NULL OR payee_name_raw IN ('その他の寄附', 'の他の寄附')) THEN 1 ELSE 0 END) > 0
               AND SUM(CASE WHEN purpose_raw LIKE '%人件費%' OR purpose_raw LIKE '%光熱水費%' OR raw_text LIKE '%光熱水費%' THEN 1 ELSE 0 END) = 0
            ORDER BY report_uid, page_no
            """
        ).fetchall()
        stats["misplaced_f07_pages_migrated"] += len(cand_pages)
        for ruid, fid, pno in cand_pages:
            src_rows = conn.execute(
                f"SELECT * FROM {src_tbl} WHERE report_uid = ? AND file_id = ? AND page_no = ? ORDER BY row_index, id",
                (ruid, fid, pno),
            ).fetchall()
            stats["misplaced_f07_rows_migrated"] += len(src_rows)
            if not dry_run:
                for sr in src_rows:
                    d = dict(sr)
                    amt = d.get("amount")
                    raw_t = str(d.get("raw_text") or "")
                    if amt is not None and int(amt) >= 10_000_000 and raw_t:
                        reparsed = _reparse_raw_line(7, raw_t)
                        if reparsed and reparsed.get("amount_candidates"):
                            amt = int(reparsed["amount_candidates"][0])
                    dcat = d.get("item_category")
                    if dcat not in ("個人", "法人その他の団体", "政治団体"):
                        dcat = None
                    conn.execute(
                        """
                        INSERT INTO form_07_donations(
                            report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags,
                            raw_text, extracted_at, row_kind, donor_category, donor_name_raw, amount,
                            date_str, date_iso, address_raw, occupation_raw, remarks,
                            cleaned_name, name_entity_key, cleaned_address, address_entity_key,
                            postal_code, prefecture, cleaned_occupation, entity_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            d["report_uid"], d["file_id"], d["job_id"], d["page_no"], d["row_index"],
                            d["confidence"], d["confidence_flags"], d["raw_text"], d["extracted_at"],
                            d["row_kind"], dcat, d.get("payee_name_raw"), amt,
                            d.get("date_str"), d.get("date_iso"), d.get("address_raw"),
                            None, d.get("remarks"), d.get("cleaned_name"), d.get("name_entity_key"),
                            d.get("cleaned_address"), d.get("address_entity_key"),
                            d.get("postal_code"), d.get("prefecture"), d.get("cleaned_occupation"),
                            d.get("entity_id"),
                        ),
                    )
                conn.execute(f"DELETE FROM {src_tbl} WHERE report_uid = ? AND file_id = ? AND page_no = ?", (ruid, fid, pno))
                conn.execute("UPDATE page_jobs SET form_no = 7 WHERE file_id = ? AND page_no = ?", (fid, pno))

    return stats


def _fix_phase_b_overconsolidated(
    conn: sqlite3.Connection,
    address_resolver: Any,
    dry_run: bool,
    commit_batch_size: int = 50,
) -> Dict[str, int]:
    """Restore rows whose counterparty name was overwritten by buggy _same_entity_hint consolidation."""
    stats = {"scanned": 0, "restored": 0, "skipped_no_parse": 0}
    hint_cache: Dict[int, str] = {}
    updates: List[Tuple[str, Tuple[Any, ...]]] = []
    canon_keys = {
        build_political_org_reconcile_key(r[0])
        for r in conn.execute("SELECT org_name FROM core_organizations").fetchall()
        if r[0]
    }

    for fno, tbl, ncol, acol, _dcol in DETAIL_TABLE_SPECS:
        cat_sel = "donor_category" if fno == 7 else ("payer_category" if fno == 11 else "item_category" if fno in (14, 15) else "''")
        sql = f"""
            SELECT id, report_uid, {ncol} AS nm, {acol} AS addr, {cat_sel} AS cat, raw_text
            FROM {tbl}
            WHERE row_kind = 'detail'
              AND {ncol} IS NOT NULL
              AND raw_text IS NOT NULL
              AND raw_text LIKE '%|%'
              AND instr(replace(replace(raw_text, ' ', ''), '　', ''), replace(replace({ncol}, ' ', ''), '　', '')) = 0
        """
        for r in conn.execute(sql).fetchall():
            stats["scanned"] += 1
            old_nm = str(r["nm"] or "").strip()
            raw_t = str(r["raw_text"] or "").strip()
            parsed = _reparse_raw_line(fno, raw_t)
            if not parsed:
                stats["skipped_no_parse"] += 1
                continue
            new_nm = str(parsed.get("payer_or_payee") or "").strip()
            if not new_nm or _is_ditto_token(new_nm) or _is_subtotal_leak_name(new_nm):
                stats["skipped_no_parse"] += 1
                continue
            if new_nm.startswith(("その他", "の他")) or old_nm.startswith(("その他", "の他")):
                continue
            if _compact(new_nm) == _compact(old_nm):
                continue
            new_k = build_political_org_reconcile_key(new_nm)
            old_k = build_political_org_reconcile_key(old_nm)
            old_p = _extract_prefectures(old_nm)
            raw_p = _extract_prefectures(new_nm)
            has_struct_conflict = (
                check_structural_conflict(old_nm, new_nm) is not None
                and len(_compact(new_nm)) >= 3
                and not re.match(r"^[-\d\W]+", _compact(new_nm))
            )
            has_canon_or_pref_conflict = (
                (bool(new_k) and new_k in canon_keys and old_k != new_k and len(new_k) >= 4)
                or (bool(old_p) and bool(raw_p) and old_p != raw_p)
            )
            if not (has_struct_conflict or has_canon_or_pref_conflict):
                continue

            new_addr = str(parsed.get("address") or r["addr"] or "").strip()
            ruid = int(r["report_uid"])
            if ruid not in hint_cache:
                hint_cache[ruid] = _hint_pref_for_report(conn, ruid)
            stats["restored"] += 1
            if not dry_run:
                cname, nkey, caddr, akey, pcode, pref, eid = _resolve_entity_fields(
                    conn,
                    form_no=fno,
                    raw_name=new_nm,
                    raw_addr=new_addr,
                    hint_prefecture=hint_cache[ruid],
                    extra_cat=str(r["cat"] or ""),
                    address_resolver=address_resolver,
                )
                updates.append((
                    f"""
                    UPDATE {tbl}
                       SET {ncol} = ?, {acol} = ?, cleaned_name = ?, name_entity_key = ?,
                           cleaned_address = ?, address_entity_key = ?, postal_code = ?,
                           prefecture = ?, entity_id = ?
                     WHERE id = ?
                    """,
                    (new_nm, new_addr or None, cname, nkey, caddr or None, akey or None, pcode or None, pref or None, eid, int(r["id"])),
                ))
                if len(updates) >= commit_batch_size * 4:
                    for q, params in updates:
                        conn.execute(q, params)
                    conn.commit()
                    updates.clear()

    if not dry_run and updates:
        for q, params in updates:
            conn.execute(q, params)
        conn.commit()
    return stats


def _fix_phase_c_western_202x_amt20(conn: sqlite3.Connection, dry_run: bool, commit_batch_size: int = 50) -> Dict[str, int]:
    """Recover true amount and full YYYY/MM/DD date on rows misread as amount=20 from '202X/MM/DD'."""
    stats = {"scanned": 0, "restored": 0}
    batch_ops: List[Tuple[str, Tuple[Any, ...]]] = []

    for fno, tbl, _ncol, _acol, dcol in DETAIL_TABLE_SPECS:
        rows = conn.execute(
            f"""
            SELECT id, amount, {dcol} AS dstr, raw_text
            FROM {tbl}
            WHERE amount = 20
              AND raw_text IS NOT NULL
              AND (raw_text LIKE '%202%' OR raw_text LIKE '%201%' OR {dcol} LIKE '24/%' OR {dcol} LIKE '25/%' OR {dcol} LIKE '26/%')
            """
        ).fetchall()
        for r in rows:
            stats["scanned"] += 1
            parsed = _reparse_raw_line(fno, str(r["raw_text"] or ""))
            if not parsed:
                continue
            cands = parsed.get("amount_candidates") or []
            new_amt = int(cands[0]) if cands else None
            if new_amt is None or new_amt <= 20 or new_amt >= 10_000_000_000:
                continue
            new_dstr = parsed.get("date_str") or r["dstr"]
            new_diso = _parse_era_to_iso(new_dstr)
            stats["restored"] += 1
            if not dry_run:
                batch_ops.append((
                    f"UPDATE {tbl} SET amount = ?, {dcol} = ?, date_iso = ? WHERE id = ?",
                    (new_amt, new_dstr, new_diso, int(r["id"])),
                ))
                if len(batch_ops) >= commit_batch_size * 10:
                    for q, params in batch_ops:
                        conn.execute(q, params)
                    conn.commit()
                    batch_ops.clear()

    if not dry_run and batch_ops:
        for q, params in batch_ops:
            conn.execute(q, params)
        conn.commit()
    return stats


def _fix_phase_d_outliers_and_subtotals(conn: sqlite3.Connection, dry_run: bool, commit_batch_size: int = 50) -> Dict[str, int]:
    """Reclassify leaked subtotal rows and run repair_and_sanitize_detail_outliers on candidate UIDs."""
    stats = {"subtotal_reclassified": 0, "outlier_uids_processed": 0, "outlier_actions": 0}

    # D1: Reclassify subtotal noise leaked as row_kind='detail'
    for _fno, tbl, ncol, _acol, _dcol in DETAIL_TABLE_SPECS:
        rows = conn.execute(
            f"SELECT id, {ncol} AS nm, raw_text FROM {tbl} WHERE row_kind = 'detail'"
        ).fetchall()
        reclass_ids: List[int] = []
        for r in rows:
            nm_s = str(r["nm"] or "")
            if _is_subtotal_leak_name(nm_s):
                reclass_ids.append(int(r["id"]))
        stats["subtotal_reclassified"] += len(reclass_ids)
        if not dry_run and reclass_ids:
            for idx, rid in enumerate(reclass_ids, 1):
                conn.execute(f"UPDATE {tbl} SET row_kind = 'page_subtotal', entity_id = '' WHERE id = ?", (rid,))
                if idx % (commit_batch_size * 4) == 0:
                    conn.commit()
            conn.commit()

    # D2: Detail outliers (>=40M with ,00000 or split-date or >=100M)
    cand_uids: Set[int] = set()
    for _fno, tbl, _ncol, _acol, _dcol in DETAIL_TABLE_SPECS:
        for r in conn.execute(
            f"""
            SELECT DISTINCT report_uid
            FROM {tbl}
            WHERE row_kind IN ('detail', 'other_aggregate')
              AND amount IS NOT NULL
              AND (
                  amount >= 100000000
                  OR (amount >= 40000000 AND (raw_text LIKE '%00000%' OR (raw_text LIKE '%|%' AND (raw_text LIKE '%.%.%' OR raw_text LIKE '%| 7.%' OR raw_text LIKE '%| 6.%'))))
              )
            """
        ).fetchall():
            cand_uids.add(int(r[0]))
    sorted_uids = sorted(cand_uids)
    stats["outlier_uids_processed"] = len(sorted_uids)
    if not dry_run:
        for idx, ruid in enumerate(sorted_uids, 1):
            acts = repair_and_sanitize_detail_outliers(conn, ruid)
            stats["outlier_actions"] += len(acts)
            if idx % commit_batch_size == 0:
                conn.commit()
        if len(sorted_uids) % commit_batch_size != 0:
            conn.commit()
    return stats


_SUBTOTAL_BOUNDARY_RE = re.compile(r"^(?:その他の|計|合計|小計)")


def _prune_orphan_ditto_entities(
    conn: sqlite3.Connection,
    dry_run: bool,
    commit_batch_size: int = 50,
) -> int:
    """Delete unreferenced ditto-only entities and their cluster links."""
    cand_rows = conn.execute(
        "SELECT entity_id, canonical_name FROM entities WHERE LENGTH(TRIM(COALESCE(canonical_name, ''))) <= 8"
    ).fetchall()
    ditto_eids = [str(r["entity_id"]) for r in cand_rows if _is_ditto_token(str(r["canonical_name"] or ""))]
    if not ditto_eids:
        return 0

    existing_tbls = {
        str(r[0])
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
    }
    ref_specs = [
        ("form_04_loans", ("entity_id",)),
        ("form_05_grant_income", ("entity_id",)),
        ("form_07_donations", ("entity_id",)),
        ("form_11_party_payments", ("entity_id",)),
        ("form_14_ordinary_expenses", ("entity_id",)),
        ("form_15_political_expenses", ("entity_id",)),
        ("form_16_grants_detail", ("entity_id",)),
        ("core_organizations", ("entity_id",)),
        ("core_politicians", ("entity_id",)),
        ("core_parties", ("entity_id",)),
        ("core_reports", ("org_entity_id",)),
        ("unique_entity_redirects", ("old_unique_entity_id", "new_unique_entity_id")),
    ]
    referenced: set[str] = set()
    ditto_set = set(ditto_eids)
    for tbl, cols in ref_specs:
        if tbl not in existing_tbls:
            continue
        tbl_cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        for col in cols:
            if col not in tbl_cols:
                continue
            for (val,) in conn.execute(f"SELECT DISTINCT {col} FROM {tbl} WHERE COALESCE({col}, '') != ''"):
                sv = str(val)
                if sv in ditto_set:
                    referenced.add(sv)

    orphan_eids = [eid for eid in ditto_eids if eid not in referenced]
    if not orphan_eids or dry_run:
        return len(orphan_eids)

    chunk_sz = max(50, int(commit_batch_size) * 4)
    for idx in range(0, len(orphan_eids), chunk_sz):
        chunk = orphan_eids[idx : idx + chunk_sz]
        placeholders = ",".join("?" * len(chunk))
        conn.execute(f"DELETE FROM entity_clusters WHERE entity_id IN ({placeholders})", chunk)
        conn.execute(f"DELETE FROM entities WHERE entity_id IN ({placeholders})", chunk)
        conn.commit()
    return len(orphan_eids)


def _fix_phase_e_ditto_inherit(conn: sqlite3.Connection, dry_run: bool, commit_batch_size: int = 50) -> Dict[str, Any]:
    """Inherit counterparty name/address/entity_id from previous valid row in same (report_uid, file_id, form)."""
    stats: Dict[str, Any] = {
        "ditto_rows_found": 0,
        "ditto_inherited": 0,
        "ditto_remaining_no_prev": 0,
        "orphan_ditto_entities_pruned": 0,
        "by_table": {},
    }
    ops: List[Tuple[str, Tuple[Any, ...]]] = []

    ditto_entity_ids = {
        str(r["entity_id"])
        for r in conn.execute(
            "SELECT entity_id, canonical_name FROM entities WHERE LENGTH(TRIM(COALESCE(canonical_name, ''))) <= 8"
        ).fetchall()
        if _is_ditto_token(str(r["canonical_name"] or ""))
    }

    phase_e_tables: List[Tuple[str, str, Optional[str], bool]] = [
        ("form_04_loans", "lender_name_raw", None, False),
    ] + [(tbl, ncol, acol, True) for _fno, tbl, ncol, acol, _dcol in DETAIL_TABLE_SPECS]

    for tbl, ncol, acol, has_addr in phase_e_tables:
        tbl_cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        has_dcat = "donor_category" in tbl_cols
        sel_cols = [
            "id", "report_uid", "file_id", "page_no", "row_index",
            f"{ncol} AS nm",
            f"{acol} AS addr" if (has_addr and acol) else "NULL AS addr",
            "donor_category AS dcat" if has_dcat else "'' AS dcat",
            "cleaned_name", "name_entity_key",
            "cleaned_address" if has_addr else "NULL AS cleaned_address",
            "address_entity_key" if has_addr else "NULL AS address_entity_key",
            "postal_code" if has_addr else "NULL AS postal_code",
            "prefecture" if has_addr else "NULL AS prefecture",
            "entity_id",
        ]
        rows = conn.execute(
            f"""
            SELECT {', '.join(sel_cols)}
            FROM {tbl}
            WHERE row_kind = 'detail'
            ORDER BY report_uid ASC, file_id ASC, page_no ASC, row_index ASC, id ASC
            """
        ).fetchall()

        prev_key: Optional[Tuple[int, int]] = None
        prev_dcat: str = ""
        prev_valid: Optional[Tuple[Any, ...]] = None
        t_found = 0
        t_inh = 0

        for r in rows:
            cur_key = (int(r["report_uid"]), int(r["file_id"]))
            cur_dcat = str(r["dcat"] or "").strip() if has_dcat else ""
            if cur_key != prev_key:
                prev_key = cur_key
                prev_dcat = cur_dcat
                prev_valid = None
            elif has_dcat and cur_dcat and prev_dcat and cur_dcat != prev_dcat:
                prev_dcat = cur_dcat
                prev_valid = None
            elif has_dcat and cur_dcat and not prev_dcat:
                prev_dcat = cur_dcat

            nm_s = str(r["nm"] or "").strip()
            cln_s = str(r["cleaned_name"] or "").strip()
            if _is_ditto_token(nm_s) or (not nm_s and _is_ditto_token(cln_s)):
                stats["ditto_rows_found"] += 1
                t_found += 1
                if prev_valid is not None:
                    stats["ditto_inherited"] += 1
                    t_inh += 1
                    if not dry_run:
                        if has_addr and acol:
                            ops.append((
                                f"""
                                UPDATE {tbl}
                                   SET {ncol} = ?, {acol} = COALESCE(NULLIF({acol}, ''), ?),
                                       cleaned_name = ?, name_entity_key = ?,
                                       cleaned_address = COALESCE(NULLIF(cleaned_address, ''), ?),
                                       address_entity_key = COALESCE(NULLIF(address_entity_key, ''), ?),
                                       postal_code = COALESCE(NULLIF(postal_code, ''), ?),
                                       prefecture = COALESCE(NULLIF(prefecture, ''), ?),
                                       entity_id = ?
                                 WHERE id = ?
                                """,
                                prev_valid + (int(r["id"]),),
                            ))
                        else:
                            ops.append((
                                f"""
                                UPDATE {tbl}
                                   SET {ncol} = ?,
                                       cleaned_name = ?, name_entity_key = ?,
                                       entity_id = ?
                                 WHERE id = ?
                                """,
                                (prev_valid[0], prev_valid[2], prev_valid[3], prev_valid[8], int(r["id"])),
                            ))
                        if len(ops) >= commit_batch_size * 5:
                            for q, params in ops:
                                conn.execute(q, params)
                            conn.commit()
                            ops.clear()
                else:
                    stats["ditto_remaining_no_prev"] += 1
                    cur_eid = str(r["entity_id"] or "").strip()
                    if not dry_run and cur_eid and cur_eid in ditto_entity_ids:
                        ops.append((f"UPDATE {tbl} SET entity_id = NULL WHERE id = ?", (int(r["id"]),)))
                        if len(ops) >= commit_batch_size * 5:
                            for q, params in ops:
                                conn.execute(q, params)
                            conn.commit()
                            ops.clear()
            elif not nm_s and not cln_s:
                # Intervening blank-name row must not clear prev_valid
                continue
            elif _is_subtotal_leak_name(nm_s or cln_s) or _SUBTOTAL_BOUNDARY_RE.match(nm_s or cln_s):
                prev_valid = None
            else:
                eff_nm = nm_s or cln_s
                eff_cln = cln_s or nm_s
                prev_valid = (
                    eff_nm,
                    r["addr"],
                    eff_cln,
                    r["name_entity_key"],
                    r["cleaned_address"],
                    r["address_entity_key"],
                    r["postal_code"],
                    r["prefecture"],
                    r["entity_id"],
                )

        if t_found:
            stats["by_table"][tbl] = {"found": t_found, "inherited": t_inh}

    if not dry_run and ops:
        for q, params in ops:
            conn.execute(q, params)
        conn.commit()

    stats["orphan_ditto_entities_pruned"] = _prune_orphan_ditto_entities(
        conn, dry_run=dry_run, commit_batch_size=commit_batch_size
    )
    return stats


def export_roundtrip_audit_csv(
    conn: sqlite3.Connection,
    out_csv_path: str,
    fiscal_year: str = "R7",
) -> Dict[str, Any]:
    """Classify and export all same-report same-counterparty same-amount roundtrip pairs (CR-IR-04)."""
    ec = dict(conn.execute("SELECT entity_id, unique_entity_id FROM entity_clusters").fetchall())
    org_by_rep: Dict[int, str] = {}
    rep_fy: Dict[int, str] = {}
    for ruid, oeid, fy in conn.execute("SELECT report_uid, org_entity_id, fiscal_year FROM core_reports").fetchall():
        org_by_rep[int(ruid)] = ec.get(str(oeid), str(oeid))
        rep_fy[int(ruid)] = str(fy)
    org_names = dict(conn.execute("SELECT entity_id, org_name FROM core_organizations").fetchall())

    inc_map: Dict[Tuple[int, str], List[Any]] = {}
    for ruid, fno, deid, pname, amt, dt in conn.execute(
        "SELECT report_uid, form_no, donor_entity_id, payer_name, amount, transaction_date FROM core_income_lines WHERE is_other_aggregate=0 AND donor_entity_id!='' AND amount>0"
    ).fetchall():
        if rep_fy.get(int(ruid)) != fiscal_year:
            continue
        cp = ec.get(str(deid), str(deid))
        slot = inc_map.setdefault((int(ruid), cp), [0, 0, set(), "", set()])
        slot[0] += int(amt)
        slot[1] += 1
        slot[2].add(int(fno))
        if not slot[3]:
            slot[3] = str(pname or "")
        if dt:
            slot[4].add(str(dt))

    exp_map: Dict[Tuple[int, str], List[Any]] = {}
    for ruid, fno, cat, purp, reid, peid, amt, dt in conn.execute(
        "SELECT report_uid, form_no, category, purpose, recipient_org_entity_id, payee_entity_id, amount, transaction_date FROM core_expense_lines WHERE is_other_aggregate=0 AND (recipient_org_entity_id!='' OR payee_entity_id!='') AND amount>0"
    ).fetchall():
        if rep_fy.get(int(ruid)) != fiscal_year:
            continue
        raw_id = str(reid or peid or "")
        cp = ec.get(raw_id, raw_id)
        slot = exp_map.setdefault((int(ruid), cp), [0, 0, set(), set(), set(), set()])
        slot[0] += int(amt)
        slot[1] += 1
        slot[2].add(int(fno))
        if cat:
            slot[3].add(str(cat))
        if purp:
            slot[4].add(str(purp))
        if dt:
            slot[5].add(str(dt))

    counts: Dict[str, int] = {}
    out_rows: List[Tuple[Any, ...]] = []
    for (ruid, cp), islot in inc_map.items():
        eslot = exp_map.get((ruid, cp))
        if not eslot or islot[0] != eslot[0]:
            continue
        if cp == org_by_rep.get(ruid):
            continue
        purp_joined = "|".join(sorted(eslot[4]))
        cats_joined = "|".join(sorted(eslot[3]))
        idates = "|".join(sorted(islot[4]))
        edates = "|".join(sorted(eslot[5]))
        if any(kw in purp_joined for kw in ("金銭以外", "相当", "無償", "家賃", "レンタル")):
            cls = "statutory_in_kind_donation"
        elif any(kw in purp_joined for kw in ("借入金返済", "返金", "返還")):
            cls = "loan_repayment_or_refund"
        elif sorted(islot[4]) and sorted(eslot[5]) and sorted(islot[4]) == sorted(eslot[5]):
            # Same-date in-kind offset where OCR truncated purpose cell (e.g. '1', '2', '実家')
            cls = "statutory_in_kind_same_date"
        elif 5 in islot[2] or (idates != edates):
            cls = "distinct_date_reciprocal_tx"
        else:
            cls = "needs_manual_check"
        counts[cls] = counts.get(cls, 0) + 1
        out_rows.append((
            fiscal_year,
            ruid,
            org_names.get(org_by_rep.get(ruid, ""), ""),
            cp,
            islot[3],
            ",".join(str(x) for x in sorted(islot[2])),
            islot[1],
            islot[0],
            ",".join(str(x) for x in sorted(eslot[2])),
            cats_joined,
            purp_joined,
            eslot[1],
            eslot[0],
            idates or None,
            edates or None,
            cls,
        ))

    out_rows.sort(key=lambda r: (-int(r[7]), int(r[1]), str(r[3])))
    written = write_two_row_csv(out_csv_path, ROUNDTRIP_CSV_COLUMNS, out_rows)
    return {"total_roundtrips": len(out_rows), "by_classification": counts, "csv_path": out_csv_path, "csv_rows": written}


def run_repair(
    db_path: str = DEFAULT_BASE_DB,
    roundtrip_csv_path: str = DEFAULT_ROUNDTRIP_CSV,
    *,
    execute: bool = False,
    audit_only: bool = False,
    phase_e_only: bool = False,
    commit_batch_size: int = 50,
    abr_cache_db: str = DEFAULT_ABR_CACHE_DB,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    if audit_only:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30.0)
        try:
            audit = export_roundtrip_audit_csv(conn, roundtrip_csv_path)
            return {"audit": audit, "elapsed_sec": round(time.perf_counter() - t0, 2)}
        finally:
            conn.close()

    conn = sqlite3.connect(db_path, timeout=60.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=60000")
    resolver = _AbrCacheOnlyResolver(abr_cache_db) if not phase_e_only else None
    dry_run = not execute
    try:
        if phase_e_only:
            res_e = _fix_phase_e_ditto_inherit(conn, dry_run=dry_run, commit_batch_size=commit_batch_size)
            if dry_run and conn.in_transaction:
                conn.rollback()
            return {
                "execute": execute,
                "phase_e_only": True,
                "phase_e_ditto_inherit": res_e,
                "elapsed_sec": round(time.perf_counter() - t0, 2),
            }

        res_a = _fix_phase_a_cr_ir_04(conn, dry_run=dry_run)
        if not dry_run:
            conn.commit()
        res_b = _fix_phase_b_overconsolidated(conn, resolver, dry_run=dry_run, commit_batch_size=commit_batch_size)
        res_c = _fix_phase_c_western_202x_amt20(conn, dry_run=dry_run, commit_batch_size=commit_batch_size)
        res_d = _fix_phase_d_outliers_and_subtotals(conn, dry_run=dry_run, commit_batch_size=commit_batch_size)
        res_e = _fix_phase_e_ditto_inherit(conn, dry_run=dry_run, commit_batch_size=commit_batch_size)
        if dry_run and conn.in_transaction:
            conn.rollback()
        return {
            "execute": execute,
            "phase_a_cr_ir_04": res_a,
            "phase_b_overconsolidated": res_b,
            "phase_c_western_202x": res_c,
            "phase_d_outliers_subtotals": res_d,
            "phase_e_ditto_inherit": res_e,
            "elapsed_sec": round(time.perf_counter() - t0, 2),
        }
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        if resolver is not None:
            resolver.close()
        conn.close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Drop 88 L2 repair for inter-org discrepancies & CR-IR-04.")
    parser.add_argument("--db", default=DEFAULT_BASE_DB, help="Path to base.db")
    parser.add_argument("--roundtrip-csv", default=DEFAULT_ROUNDTRIP_CSV, help="Path to roundtrip audit CSV")
    parser.add_argument("--execute", action="store_true", help="Persist repairs to base.db (default: dry-run)")
    parser.add_argument("--audit-only", action="store_true", help="Only export roundtrip_audit_R7.csv after Stage 4")
    parser.add_argument("--phase-e-only", action="store_true", help="Only execute Phase E ditto-mark inheritance and entity cleanup")
    parser.add_argument("--commit-batch-size", type=int, default=50, help="Commit batch size")
    args = parser.parse_args(argv)

    summary = run_repair(
        db_path=args.db,
        roundtrip_csv_path=args.roundtrip_csv,
        execute=bool(args.execute),
        audit_only=bool(args.audit_only),
        phase_e_only=bool(args.phase_e_only),
        commit_batch_size=max(1, int(args.commit_batch_size)),
    )
    print(summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
