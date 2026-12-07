# -*- coding: utf-8 -*-
"""Automatic scoring benchmark, Pareto failure analysis, and regression gate for the Base DB pipeline."""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import re
import shutil
import sqlite3
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import unicodedata

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from download_seijishikin import normalize_pdf_filename, strip_pdf_noise

DEFAULT_PUBLIC_DB_PATH = os.path.join(BASE_DIR, "data", "political_funds_public.db")
DEFAULT_INDEX_META_PATH = os.path.join(BASE_DIR, "seijishikin_reports", "SS20261127", "index_meta.json")
DEFAULT_NTA_INDEX_DB_PATH = os.path.join(BASE_DIR, "data", "private", "nta_corp", "nta_corp_index.db")

VERIFIED_STATUSES: Tuple[str, ...] = (
    "exact",
    "manual_verified",
    "exact_zero_inferred",
    "exact_cross_variant",
)

FORM02_CORE_FIELDS: Tuple[str, ...] = (
    "carry_over_prev",
    "income_current_year",
    "total_income",
    "total_expense",
    "carry_over_next",
)

BENCHMARK_CHECK_KEYS: Tuple[str, ...] = (
    "form02_carry_over_prev",
    "form02_income_current_year",
    "form02_total_income",
    "form02_total_expense",
    "form02_carry_over_next",
    "form02_all5",
    "form01_org_name",
    "form13_grand_total",
)

PREF_CODE_TO_NAME: Dict[str, str] = {
    "00": "総務省",
    "01": "北海道", "02": "青森県", "03": "岩手県", "04": "宮城県", "05": "秋田県",
    "06": "山形県", "07": "福島県", "08": "茨城県", "09": "栃木県", "10": "群馬県",
    "11": "埼玉県", "12": "千葉県", "13": "東京都", "14": "神奈川県", "15": "新潟県",
    "16": "富山県", "17": "石川県", "18": "福井県", "19": "山梨県", "20": "長野県",
    "21": "岐阜県", "22": "静岡県", "23": "愛知県", "24": "三重県", "25": "滋賀県",
    "26": "京都府", "27": "大阪府", "28": "兵庫県", "29": "奈良県", "30": "和歌山県",
    "31": "鳥取県", "32": "島根県", "33": "岡山県", "34": "広島県", "35": "山口県",
    "36": "徳島県", "37": "香川県", "38": "愛媛県", "39": "高知県", "40": "福岡県",
    "41": "佐賀県", "42": "長崎県", "43": "熊本県", "44": "大分県", "45": "宮崎県",
    "46": "鹿児島県", "47": "沖縄県",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(path: str, content: str, retries: int = 8) -> str:
    """Write text atomically via temp file + retry os.replace for Windows safety."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    last_err: Optional[Exception] = None
    for i in range(retries):
        try:
            os.replace(str(tmp_path), str(target))
            return str(target)
        except PermissionError as exc:
            last_err = exc
            time.sleep(0.1 * (i + 1))
    if last_err is not None:
        raise last_err
    return str(target)


def normalize_org_name(name: Optional[str]) -> str:
    """Normalize political organization name for comparison across OCR/listed/filename variants."""
    if not name:
        return ""
    s = strip_pdf_noise(str(name))
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[\s　「」『』()（）\[\]【】\"'`]+", "", s)
    return s.strip()


def normalize_person_name(name: Optional[str]) -> str:
    """Normalize candidate name by collapsing whitespace and NFKC width."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKC", str(name))
    return re.sub(r"[\s　]+", "", s).strip()


def _sanitize_staged_token(text: str) -> str:
    cleaned = strip_pdf_noise(unicodedata.normalize("NFKC", text or "").strip())
    cleaned = re.sub(r'[\\/:*?"<>|]+', "-", cleaned)
    cleaned = re.sub(r"[\s　]+", "", cleaned)
    return cleaned[:110] or "org"


def _default_page_counter(pdf_path: str) -> int:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_path)
    try:
        return len(doc)
    finally:
        doc.close()


def _extract_diet_clause(org_cat: Optional[str]) -> Optional[str]:
    if not org_cat:
        return None
    norm = unicodedata.normalize("NFKC", str(org_cat)).strip()
    return norm if norm in ("1", "2", "3") else None


def load_ground_truth_pool(
    public_db_path: str = DEFAULT_PUBLIC_DB_PATH,
    index_meta_path: Optional[str] = DEFAULT_INDEX_META_PATH,
    repo_root: str = BASE_DIR,
    require_pdf_exists: bool = True,
) -> List[Dict[str, Any]]:
    """Load verified 令和7年 ground-truth records from political_funds_public.db and index_meta.json."""
    index_by_pdf: Dict[str, Dict[str, Any]] = {}
    if index_meta_path and os.path.exists(index_meta_path):
        with open(index_meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
        for ent in meta.get("entries") or []:
            fn = ent.get("pdf_filename")
            if fn:
                index_by_pdf[str(fn)] = ent

    conn = sqlite3.connect(public_db_path)
    conn.row_factory = sqlite3.Row
    try:
        placeholders = ",".join("?" for _ in VERIFIED_STATUSES)
        rows = conn.execute(
            f"""
            SELECT r.report_id, r.org_id, o.org_name, o.org_category, o.law_clause, o.pref_code,
                   r.fiscal_year, r.carry_over_prev, r.income_current_year, r.total_income,
                   r.total_expense, r.carry_over_next, r.verified_status, r.local_pdf_path,
                   r.source_pdf_name
            FROM reports r
            JOIN organizations o ON r.org_id = o.org_id
            WHERE r.fiscal_year = 'R7'
              AND r.verified_status IN ({placeholders})
            ORDER BY r.report_id
            """,
            VERIFIED_STATUSES,
        ).fetchall()
    finally:
        conn.close()

    pool: List[Dict[str, Any]] = []
    for row in rows:
        raw_path = row["local_pdf_path"] or ""
        abs_pdf = raw_path if os.path.isabs(raw_path) else os.path.join(repo_root, raw_path)
        if require_pdf_exists and raw_path and not os.path.exists(abs_pdf):
            norm_abs = os.path.join(os.path.dirname(abs_pdf), normalize_pdf_filename(os.path.basename(abs_pdf)))
            if os.path.exists(norm_abs):
                abs_pdf = norm_abs
        if require_pdf_exists and (not raw_path or not os.path.exists(abs_pdf)):
            continue

        pref_code = str(row["pref_code"] or "00").zfill(2)
        authority_name = PREF_CODE_TO_NAME.get(pref_code, "総務省" if pref_code == "00" else f"pref{pref_code}")
        pdf_bn = os.path.basename(abs_pdf) if abs_pdf else str(row["source_pdf_name"] or "")
        meta_entry = index_by_pdf.get(pdf_bn, {})

        if pref_code != "00":
            stratum = "prefecture"
        elif row["verified_status"] == "manual_verified":
            stratum = "national_manual"
        else:
            stratum = "national_exact"

        m_fn_org = re.match(r"^(?:\d{4}|令和\d+年)_[^_]+_(.+)\.pdf$", pdf_bn, re.IGNORECASE)
        if m_fn_org:
            org_name = strip_pdf_noise(m_fn_org.group(1)) or str(row["org_name"] or "")
        else:
            org_name = strip_pdf_noise(str(meta_entry.get("org_name") or row["org_name"] or "")) or str(row["org_name"] or "")
        safe_org = _sanitize_staged_token(org_name)
        staged_filename = normalize_pdf_filename(f"2025_{authority_name}_{safe_org}__{int(row['report_id'])}.pdf")

        pool.append(
            {
                "report_id": int(row["report_id"]),
                "org_id": int(row["org_id"]),
                "org_name": org_name,
                "pref_code": pref_code,
                "authority_name": authority_name,
                "stratum": stratum,
                "verified_status": str(row["verified_status"]),
                "pdf_path": abs_pdf,
                "pdf_basename": pdf_bn,
                "staged_filename": staged_filename,
                "carry_over_prev": row["carry_over_prev"],
                "income_current_year": row["income_current_year"],
                "total_income": row["total_income"],
                "total_expense": row["total_expense"],
                "carry_over_next": row["carry_over_next"],
                "gt_diet_clause": _extract_diet_clause(meta_entry.get("org_category")),
                "gt_candidate_name": meta_entry.get("index_candidate_name"),
                "gt_office_type": meta_entry.get("office_type"),
            }
        )
    return pool


def select_benchmark_subset(
    pool: Sequence[Dict[str, Any]],
    preset: str = "quick20",
    seed: int = 42,
    max_pages_per_pdf: Optional[int] = None,
    page_counter_fn: Optional[Callable[[str], int]] = None,
) -> List[Dict[str, Any]]:
    """Deterministically sample a stratified benchmark subset across national exact/manual and prefectures."""
    preset_cfg: Dict[str, Tuple[int, int, int, int]] = {
        "quick20": (5, 5, 10, 20),
        "standard60": (15, 15, 30, 30),
        "all": (10**9, 10**9, 10**9, 0),
    }
    if preset not in preset_cfg:
        raise ValueError(f"Unsupported preset: {preset}")
    q_exact, q_manual, q_pref, default_max_pages = preset_cfg[preset]
    max_pages = default_max_pages if max_pages_per_pdf is None else int(max_pages_per_pdf)
    counter = page_counter_fn or _default_page_counter

    def _within_page_limit(item: Dict[str, Any]) -> Tuple[bool, Optional[int]]:
        if max_pages <= 0:
            return True, item.get("page_count")
        pc = counter(item["pdf_path"])
        return pc <= max_pages, pc

    rng = random.Random(seed)
    nat_exact = sorted([dict(x) for x in pool if x["stratum"] == "national_exact"], key=lambda x: x["report_id"])
    nat_manual = sorted([dict(x) for x in pool if x["stratum"] == "national_manual"], key=lambda x: x["report_id"])
    pref_pool = sorted([dict(x) for x in pool if x["stratum"] == "prefecture"], key=lambda x: x["report_id"])

    rng.shuffle(nat_exact)
    rng.shuffle(nat_manual)
    rng.shuffle(pref_pool)

    selected: List[Dict[str, Any]] = []
    if preset == "all":
        for item in sorted(pool, key=lambda x: x["report_id"]):
            copy_item = dict(item)
            if page_counter_fn is not None:
                copy_item["page_count"] = page_counter_fn(copy_item["pdf_path"])
            selected.append(copy_item)
        return selected

    def _take_quota(cands: List[Dict[str, Any]], quota: int) -> List[Dict[str, Any]]:
        taken: List[Dict[str, Any]] = []
        for item in cands:
            if len(taken) >= quota:
                break
            ok, pc = _within_page_limit(item)
            if not ok:
                continue
            item["page_count"] = pc
            taken.append(item)
        return taken

    selected.extend(_take_quota(nat_exact, q_exact))
    selected.extend(_take_quota(nat_manual, q_manual))

    # Round-robin across distinct pref_codes for prefecture diversity
    by_pref: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in pref_pool:
        by_pref[item["pref_code"]].append(item)
    pref_keys = sorted(by_pref.keys())
    rng.shuffle(pref_keys)

    pref_taken: List[Dict[str, Any]] = []
    offsets: Dict[str, int] = {pk: 0 for pk in pref_keys}
    while len(pref_taken) < q_pref:
        progressed = False
        for pk in pref_keys:
            if len(pref_taken) >= q_pref:
                break
            bucket = by_pref[pk]
            idx = offsets[pk]
            while idx < len(bucket):
                cand = bucket[idx]
                idx += 1
                ok, pc = _within_page_limit(cand)
                if ok:
                    cand["page_count"] = pc
                    pref_taken.append(cand)
                    progressed = True
                    break
            offsets[pk] = idx
        if not progressed:
            break

    selected.extend(pref_taken)
    return selected


def stage_and_run_benchmark(
    selected_items: Sequence[Dict[str, Any]],
    out_dir: str,
    pages_mode: str = "all",
    device: str = "auto",
    nta_index_db: Optional[str] = DEFAULT_NTA_INDEX_DB_PATH,
    reuse_base_db: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage selected PDFs, run the batch + Base DB pipeline (or reuse Base DB), and return paths + timing."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    manifest_path = out_path / "manifest.json"
    batch_db_path = str(out_path / "batch.db")
    base_db_path = reuse_base_db or str(out_path / "base.db")
    csv_dir = str(out_path / "csv")

    if reuse_base_db:
        if not os.path.exists(reuse_base_db):
            raise FileNotFoundError(f"reuse_base_db not found: {reuse_base_db}")
        return {
            "out_dir": str(out_path),
            "base_db_path": reuse_base_db,
            "batch_db_path": batch_db_path if os.path.exists(batch_db_path) else None,
            "csv_dir": csv_dir if os.path.exists(csv_dir) else None,
            "elapsed_sec": None,
            "pages_mode": pages_mode,
            "reused": True,
        }

    from pipeline.db import connect_db, init_schema, register_pdf_files
    from run_batch import run_batch

    pdf_dir = out_path / "pdfs"
    if pdf_dir.exists():
        for existing in pdf_dir.glob("*.pdf"):
            existing.unlink()
    pdf_dir.mkdir(parents=True, exist_ok=True)
    for db_old in (out_path / "batch.db", out_path / "base.db"):
        if db_old.exists():
            db_old.unlink()

    staged_items: List[Dict[str, Any]] = []
    for item in selected_items:
        dst = pdf_dir / item["staged_filename"]
        shutil.copy2(item["pdf_path"], dst)
        rec = dict(item)
        rec["staged_pdf_path"] = str(dst)
        staged_items.append(rec)

    atomic_write_text(
        str(manifest_path),
        json.dumps({"generated_at": _utc_now(), "items": staged_items}, ensure_ascii=False, indent=2),
    )

    if pages_mode == "core":
        b_conn = connect_db(batch_db_path)
        try:
            init_schema(b_conn)
            register_pdf_files(b_conn, str(pdf_dir))
            files = b_conn.execute("SELECT file_id, total_pages FROM pdf_files").fetchall()
            with b_conn:
                for fid, tot in files:
                    b_conn.execute(
                        """
                        UPDATE page_jobs
                        SET status = 'done', updated_at = ?
                        WHERE file_id = ? AND page_no > 4 AND page_no <= ?
                        """,
                        (_utc_now(), fid, max(4, int(tot) - 3)),
                    )
        finally:
            b_conn.close()

    t0 = time.perf_counter()
    summary = run_batch(
        pdf_dir=str(pdf_dir),
        db_path=batch_db_path,
        device=device,
        nta_index_db=nta_index_db if (nta_index_db and os.path.exists(nta_index_db)) else None,
        base_db_path=base_db_path,
        export_base_csv_dir=csv_dir,
        install_signal_handlers=False,
    )
    elapsed_sec = round(time.perf_counter() - t0, 2)
    return {
        "out_dir": str(out_path),
        "manifest_path": str(manifest_path),
        "batch_db_path": batch_db_path,
        "base_db_path": base_db_path,
        "csv_dir": csv_dir,
        "elapsed_sec": elapsed_sec,
        "pages_mode": pages_mode,
        "run_summary": summary,
        "reused": False,
    }


def _classify_amount_mismatch(field: str, got: Optional[int], gt: Optional[int], gt_item: Dict[str, Any]) -> str:
    if got is None:
        return f"FORM02_NULL_MISS:{field}"
    assert gt is not None
    if (gt == 0 and got != 0) or (gt != 0 and got == 0):
        return "FORM02_ZERO_VS_NONZERO"
    other_gt_vals = {
        int(gt_item[f])
        for f in FORM02_CORE_FIELDS
        if f != field and gt_item.get(f) is not None and int(gt_item[f]) != 0
    }
    if int(got) in other_gt_vals:
        return "FORM02_ROW_SHIFT_SWAP"
    s_got = str(abs(int(got)))
    s_gt = str(abs(int(gt)))
    if int(got) * 10 == int(gt) or int(gt) * 10 == int(got) or (len(s_gt) >= 3 and (s_gt in s_got or s_got in s_gt)):
        return "FORM02_DIGIT_SCALE_OR_BORDER"
    return "FORM02_OTHER_MISMATCH"


def _rate(num: int, den: int) -> Optional[float]:
    if den <= 0:
        return None
    return round((num / den) * 100.0, 2)


def _compute_segment_metrics(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(records)
    if n == 0:
        return {"count": 0}

    field_stats: Dict[str, Dict[str, Any]] = {}
    for f in FORM02_CORE_FIELDS:
        chk_key = f"form02_{f}"
        evals = [r for r in records if r["gt"].get(f) is not None]
        den = len(evals)
        exact = sum(1 for r in evals if r["checks"][chk_key])
        nulls = sum(1 for r in evals if r["extracted"]["form02"].get(f) is None)
        field_stats[f] = {
            "exact": exact,
            "total": den,
            "exact_rate": _rate(exact, den),
            "null_count": nulls,
            "null_rate": _rate(nulls, den),
        }

    all5_exact = sum(1 for r in records if r["checks"]["form02_all5"])
    org_exact = sum(1 for r in records if r["checks"]["form01_org_name"])
    org_null = sum(1 for r in records if not r["extracted"]["form01"].get("org_name_raw"))
    addr_nn = sum(1 for r in records if r["extracted"]["form01"].get("office_address_raw"))
    rep_nn = sum(1 for r in records if r["extracted"]["form01"].get("representative_name_raw"))
    treas_nn = sum(1 for r in records if r["extracted"]["form01"].get("treasurer_name_raw"))

    diet_records = [r for r in records if r["gt"].get("gt_diet_clause") in ("1", "2", "3")]
    diet_exact = sum(1 for r in diet_records if r["checks"].get("form01_diet_clause"))
    cand_records = [r for r in records if r["gt"].get("gt_candidate_name")]
    cand_exact = sum(1 for r in cand_records if r["checks"].get("form01_candidate_name"))

    f13_evals = [r for r in records if r["gt"].get("total_expense") is not None]
    f13_grand_exact = sum(1 for r in f13_evals if r["checks"]["form13_grand_total"])
    f13_sub_exact = sum(1 for r in f13_evals if r["checks"]["form13_subtotals_sum"])
    vsum_exp_exact = sum(1 for r in f13_evals if r["checks"].get("v_summary_expense"))

    f17_rows = sum(r["structure"]["form17_total"] for r in records)
    f17_decided = sum(r["structure"]["form17_decided"] for r in records)
    f20_detected = sum(1 for r in records if r["structure"]["form20_count"] > 0)

    son7_match = sum(1 for r in records if r["checks"].get("son2_vs_son7_donation_match"))
    son15_match = sum(1 for r in records if r["checks"].get("son2_13_vs_son15_political_match"))
    both_son7_15_match = sum(1 for r in records if r["checks"].get("both_son7_son15_match"))

    total_pages = sum(r["structure"]["total_pages"] for r in records)
    unclassified_pages = sum(r["structure"]["unclassified_pages"] for r in records)

    return {
        "count": n,
        "form02_all5_exact": all5_exact,
        "form02_all5_exact_rate": _rate(all5_exact, n),
        "form02_fields": field_stats,
        "form01_org_name_exact": org_exact,
        "form01_org_name_exact_rate": _rate(org_exact, n),
        "form01_org_name_null_rate": _rate(org_null, n),
        "form01_address_non_null_rate": _rate(addr_nn, n),
        "form01_representative_non_null_rate": _rate(rep_nn, n),
        "form01_treasurer_non_null_rate": _rate(treas_nn, n),
        "form01_diet_clause_exact": diet_exact,
        "form01_diet_clause_total": len(diet_records),
        "form01_diet_clause_exact_rate": _rate(diet_exact, len(diet_records)),
        "form01_candidate_exact": cand_exact,
        "form01_candidate_total": len(cand_records),
        "form01_candidate_exact_rate": _rate(cand_exact, len(cand_records)),
        "form13_grand_total_exact": f13_grand_exact,
        "form13_grand_total_rate": _rate(f13_grand_exact, len(f13_evals)),
        "form13_subtotals_sum_exact": f13_sub_exact,
        "form13_subtotals_sum_rate": _rate(f13_sub_exact, len(f13_evals)),
        "v_summary_expense_exact": vsum_exp_exact,
        "v_summary_expense_exact_rate": _rate(vsum_exp_exact, len(f13_evals)),
        "son2_vs_son7_donation_match": son7_match,
        "son2_vs_son7_donation_match_rate": _rate(son7_match, n),
        "son2_13_vs_son15_political_match": son15_match,
        "son2_13_vs_son15_political_match_rate": _rate(son15_match, n),
        "both_son7_son15_match": both_son7_15_match,
        "both_son7_son15_match_rate": _rate(both_son7_15_match, n),
        "form17_decided": f17_decided,
        "form17_total": f17_rows,
        "form17_decided_rate": _rate(f17_decided, f17_rows),
        "form20_detected_reports": f20_detected,
        "form20_detected_rate": _rate(f20_detected, n),
        "total_pages": total_pages,
        "unclassified_pages": unclassified_pages,
        "unclassified_page_rate": _rate(unclassified_pages, total_pages),
    }


def evaluate_base_db(
    base_db_path: str,
    selected_items: Sequence[Dict[str, Any]],
    elapsed_sec: Optional[float] = None,
    run_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score extracted Base DB tables against selected ground-truth items and aggregate Pareto causes."""
    conn = sqlite3.connect(base_db_path)
    conn.row_factory = sqlite3.Row
    try:
        reports = conn.execute("SELECT * FROM base_reports ORDER BY report_uid").fetchall()
        files_by_uid: Dict[int, List[sqlite3.Row]] = defaultdict(list)
        for pf in conn.execute("SELECT * FROM pdf_files ORDER BY file_id").fetchall():
            files_by_uid[int(pf["report_uid"])].append(pf)

        uid_by_report_id: Dict[int, int] = {}
        uid_by_norm_org: Dict[str, int] = {}
        for br in reports:
            uid = int(br["report_uid"])
            uid_by_norm_org[normalize_org_name(br["org_name_listed"])] = uid
            for pf in files_by_uid.get(uid, []):
                bn = os.path.basename(str(pf["file_path"] or ""))
                m_rid = re.search(r"__(\d+)\.pdf$", bn)
                if m_rid:
                    uid_by_report_id[int(m_rid.group(1))] = uid

        cover_by_uid = {
            int(r["report_uid"]): dict(r)
            for r in conn.execute("SELECT * FROM form_01_cover").fetchall()
        }
        s2_by_uid = {
            int(r["report_uid"]): dict(r)
            for r in conn.execute("SELECT * FROM form_02_summary").fetchall()
        }
        f13_by_uid = {
            int(r["report_uid"]): dict(r)
            for r in conn.execute("SELECT * FROM form_13_expense_summary").fetchall()
        }
        existing_objs = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
        }
        vsum_exp_by_uid: Dict[int, Optional[int]] = {}
        vsum_pol_by_uid: Dict[int, Optional[int]] = {}
        if "v_base_report_summary" in existing_objs:
            for r in conn.execute("SELECT report_uid, total_expense, political_expense_total FROM v_base_report_summary").fetchall():
                vsum_exp_by_uid[int(r["report_uid"])] = r["total_expense"]
                vsum_pol_by_uid[int(r["report_uid"])] = r["political_expense_total"]

        f07_sum_by_uid: Dict[int, int] = defaultdict(int)
        f07_cnt_by_uid: Dict[int, int] = defaultdict(int)
        if "form_07_donations" in existing_objs:
            for r in conn.execute(
                """
                SELECT report_uid,
                       SUM(CASE WHEN row_kind IN ('detail', 'other_aggregate') THEN COALESCE(amount, 0) ELSE 0 END) AS s_amt,
                       SUM(CASE WHEN row_kind IN ('detail', 'other_aggregate') AND amount IS NOT NULL THEN 1 ELSE 0 END) AS row_cnt
                FROM form_07_donations
                GROUP BY report_uid
                """
            ).fetchall():
                f07_sum_by_uid[int(r["report_uid"])] = int(r["s_amt"] or 0)
                f07_cnt_by_uid[int(r["report_uid"])] = int(r["row_cnt"] or 0)

        f15_sum_by_uid: Dict[int, int] = defaultdict(int)
        f15_cnt_by_uid: Dict[int, int] = defaultdict(int)
        if "form_15_political_expenses" in existing_objs:
            for r in conn.execute(
                """
                SELECT report_uid,
                       SUM(CASE WHEN row_kind IN ('detail', 'other_aggregate') THEN COALESCE(amount, 0) ELSE 0 END) AS s_amt,
                       SUM(CASE WHEN row_kind IN ('detail', 'other_aggregate') AND amount IS NOT NULL THEN 1 ELSE 0 END) AS row_cnt
                FROM form_15_political_expenses
                GROUP BY report_uid
                """
            ).fetchall():
                f15_sum_by_uid[int(r["report_uid"])] = int(r["s_amt"] or 0)
                f15_cnt_by_uid[int(r["report_uid"])] = int(r["row_cnt"] or 0)

        f17_stats_by_uid: Dict[int, Tuple[int, int]] = {}
        for r in conn.execute(
            """
            SELECT report_uid, COUNT(*) as total,
                   SUM(CASE WHEN has_asset IN (0, 1) THEN 1 ELSE 0 END) as decided
            FROM form_17_asset_summary
            GROUP BY report_uid
            """
        ).fetchall():
            f17_stats_by_uid[int(r["report_uid"])] = (int(r["decided"] or 0), int(r["total"] or 0))

        f20_cnt_by_uid = {
            int(r["report_uid"]): int(r["cnt"])
            for r in conn.execute("SELECT report_uid, COUNT(*) as cnt FROM form_20_oath GROUP BY report_uid").fetchall()
        }

        page_stats_by_uid: Dict[int, Tuple[int, int]] = {}
        for r in conn.execute(
            """
            SELECT pf.report_uid, COUNT(*) as total_pages,
                   SUM(CASE WHEN pj.form_no IS NULL THEN 1 ELSE 0 END) as unclassified_pages
            FROM page_jobs pj
            JOIN pdf_files pf ON pj.file_id = pf.file_id
            GROUP BY pf.report_uid
            """
        ).fetchall():
            page_stats_by_uid[int(r["report_uid"])] = (int(r["total_pages"] or 0), int(r["unclassified_pages"] or 0))
    finally:
        conn.close()

    cause_reports: Dict[str, set] = defaultdict(set)
    cause_samples: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    def _add_cause(tag: str, gt_item: Dict[str, Any], detail: str, raw_text: Optional[str] = None) -> None:
        rid = int(gt_item["report_id"])
        cause_reports[tag].add(rid)
        if len(cause_samples[tag]) < 3 and not any(s["report_id"] == rid for s in cause_samples[tag]):
            raw_head = ""
            if raw_text:
                raw_head = " / ".join(ln.strip() for ln in str(raw_text).splitlines()[:4] if ln.strip())[:160]
            cause_samples[tag].append(
                {
                    "report_id": rid,
                    "stratum": gt_item["stratum"],
                    "authority_name": gt_item["authority_name"],
                    "org_name": gt_item["org_name"],
                    "detail": detail,
                    "raw_text_head": raw_head,
                }
            )

    records: List[Dict[str, Any]] = []
    for item in selected_items:
        rid = int(item["report_id"])
        uid = uid_by_report_id.get(rid)
        if uid is None:
            uid = uid_by_norm_org.get(normalize_org_name(item["org_name"]))

        f01 = cover_by_uid.get(uid, {}) if uid is not None else {}
        f02 = s2_by_uid.get(uid, {}) if uid is not None else {}
        f13 = f13_by_uid.get(uid, {}) if uid is not None else {}
        f17_dec, f17_tot = f17_stats_by_uid.get(uid, (0, 0)) if uid is not None else (0, 0)
        f20_cnt = f20_cnt_by_uid.get(uid, 0) if uid is not None else 0
        tot_p, unc_p = page_stats_by_uid.get(uid, (0, 0)) if uid is not None else (0, 0)

        checks: Dict[str, bool] = {}
        mismatch_details: Dict[str, str] = {}

        # form_02_summary 5 core fields
        all5_ok = True
        for f in FORM02_CORE_FIELDS:
            gt_val = item.get(f)
            got_val = f02.get(f)
            if gt_val is None:
                checks[f"form02_{f}"] = True
                continue
            ok = got_val is not None and int(got_val) == int(gt_val)
            checks[f"form02_{f}"] = ok
            if not ok:
                all5_ok = False
                tag = _classify_amount_mismatch(f, got_val, int(gt_val), item)
                detail = f"{f}: gt={gt_val}, got={got_val}"
                mismatch_details[f] = tag
                _add_cause(tag, item, detail, f02.get("raw_text"))
        checks["form02_all5"] = all5_ok

        # form_01_cover checks
        got_org = f01.get("org_name_raw")
        org_ok = bool(got_org) and normalize_org_name(got_org) == normalize_org_name(item["org_name"])
        checks["form01_org_name"] = org_ok
        if not got_org:
            _add_cause("FORM01_ORG_NAME_NULL", item, f"gt={item['org_name']}, got=NULL", f01.get("raw_text"))
        elif not org_ok:
            _add_cause("FORM01_ORG_NAME_MISMATCH", item, f"gt={item['org_name']}, got={got_org}", f01.get("raw_text"))

        gt_clause = item.get("gt_diet_clause")
        if gt_clause in ("1", "2", "3"):
            checks["form01_diet_clause"] = f01.get(f"is_diet_clause_{gt_clause}") == 1
        gt_cand = item.get("gt_candidate_name")
        if gt_cand:
            got_cand = f01.get("diet_candidate_name") or ""
            checks["form01_candidate_name"] = bool(got_cand) and normalize_person_name(gt_cand) in normalize_person_name(got_cand)

        # form_13_expense_summary checks
        gt_exp = item.get("total_expense")
        got_f13_grand = f13.get("expense_grand_total")
        f13_grand_ok = gt_exp is not None and got_f13_grand is not None and int(got_f13_grand) == int(gt_exp)
        checks["form13_grand_total"] = f13_grand_ok
        if gt_exp is not None and not f13_grand_ok:
            _add_cause(
                "FORM13_GRAND_TOTAL_MISMATCH",
                item,
                f"gt_total_expense={gt_exp}, got_f13_grand={got_f13_grand}",
                f13.get("raw_text"),
            )

        ord_tot = f13.get("ordinary_expense_total")
        pol_tot = f13.get("political_expense_total")
        f13_sub_ok = (
            gt_exp is not None
            and (ord_tot is not None or pol_tot is not None)
            and (int(ord_tot or 0) + int(pol_tot or 0) == int(gt_exp))
        )
        checks["form13_subtotals_sum"] = f13_sub_ok
        vsum_exp = vsum_exp_by_uid.get(uid) if uid is not None else None
        checks["v_summary_expense"] = gt_exp is not None and vsum_exp is not None and int(vsum_exp) == int(gt_exp)

        # Cross-form reconciliation checks: その2 <-> その7 and その2/13 <-> その15
        d_sub = f02.get("donation_subtotal")
        d_tot = f02.get("donation_total")
        d_anon = f02.get("donation_anonymous")
        if d_anon is not None and int(d_anon) > 0 and d_sub is not None:
            s2_don_ref = int(d_sub)
        elif d_tot is not None:
            s2_don_ref = int(d_tot)
        elif d_sub is not None:
            s2_don_ref = int(d_sub)
        else:
            s2_don_ref = None
        s7_sum = f07_sum_by_uid.get(uid, 0) if uid is not None else 0
        don_match = uid is not None and s2_don_ref is not None and int(s2_don_ref) == int(s7_sum)
        checks["son2_vs_son7_donation_match"] = don_match
        if not don_match:
            _add_cause("SON2_SON7_DONATION_MISMATCH", item, f"s2_don={s2_don_ref}, s7_sum={s7_sum}")

        pol_exp_ref = vsum_pol_by_uid.get(uid) if uid is not None else None
        if pol_exp_ref is None:
            pol_exp_ref = pol_tot if pol_tot is not None else f02.get("political_expense_total")
        s15_sum = f15_sum_by_uid.get(uid, 0) if uid is not None else 0
        pol_match = uid is not None and pol_exp_ref is not None and int(pol_exp_ref) == int(s15_sum)
        checks["son2_13_vs_son15_political_match"] = pol_match
        if not pol_match:
            _add_cause("SON2_13_SON15_POLITICAL_MISMATCH", item, f"pol_exp={pol_exp_ref}, s15_sum={s15_sum}")
        checks["both_son7_son15_match"] = don_match and pol_match

        # Structural Pareto triggers
        if f17_tot > 0 and f17_dec < f17_tot:
            _add_cause("FORM17_HAS_ASSET_UNDECIDED", item, f"decided={f17_dec}/{f17_tot}")
        if f20_cnt == 0:
            _add_cause("FORM20_NOT_DETECTED", item, f"pages={tot_p}")
        if unc_p > 0:
            _add_cause("UNCLASSIFIED_PAGES_PRESENT", item, f"unclassified={unc_p}/{tot_p}")

        for tbl_tag, flags_json in (("FORM02_FLAG", f02.get("confidence_flags")), ("FORM13_FLAG", f13.get("confidence_flags"))):
            if not flags_json:
                continue
            try:
                fl = json.loads(flags_json)
            except Exception:
                fl = []
            for raw_flag in fl:
                prefix = str(raw_flag).split(":", 1)[0]
                _add_cause(f"{tbl_tag}:{prefix}", item, str(raw_flag))

        records.append(
            {
                "report_id": rid,
                "report_uid": uid,
                "stratum": item["stratum"],
                "authority_name": item["authority_name"],
                "pref_code": item["pref_code"],
                "org_name": item["org_name"],
                "verified_status": item["verified_status"],
                "gt": {
                    **{f: item.get(f) for f in FORM02_CORE_FIELDS},
                    "gt_diet_clause": gt_clause,
                    "gt_candidate_name": gt_cand,
                },
                "extracted": {
                    "form01": {
                        "org_name_raw": got_org,
                        "office_address_raw": f01.get("office_address_raw"),
                        "representative_name_raw": f01.get("representative_name_raw"),
                        "treasurer_name_raw": f01.get("treasurer_name_raw"),
                        "diet_candidate_name": f01.get("diet_candidate_name"),
                    },
                    "form02": {
                        **{f: f02.get(f) for f in FORM02_CORE_FIELDS},
                        "confidence_flags": f02.get("confidence_flags"),
                    },
                    "form13": {
                        "ordinary_expense_total": ord_tot,
                        "political_expense_total": pol_tot,
                        "expense_grand_total": got_f13_grand,
                        "confidence_flags": f13.get("confidence_flags"),
                    },
                    "reconciliation": {
                        "s2_donation_total": s2_don_ref,
                        "s7_detail_sum": s7_sum,
                        "s7_row_count": f07_cnt_by_uid.get(uid, 0) if uid is not None else 0,
                        "political_expense_total": pol_exp_ref,
                        "s15_detail_sum": s15_sum,
                        "s15_row_count": f15_cnt_by_uid.get(uid, 0) if uid is not None else 0,
                    },
                },
                "structure": {
                    "total_pages": tot_p,
                    "unclassified_pages": unc_p,
                    "form17_decided": f17_dec,
                    "form17_total": f17_tot,
                    "form20_count": f20_cnt,
                },
                "checks": checks,
                "mismatch_details": mismatch_details,
            }
        )

    segments: Dict[str, Dict[str, Any]] = {
        "overall": _compute_segment_metrics(records),
    }
    for seg_name in ("national_exact", "national_manual", "prefecture"):
        segments[seg_name] = _compute_segment_metrics([r for r in records if r["stratum"] == seg_name])

    total_reports = len(records)
    pareto_causes = []
    for tag, rids in sorted(cause_reports.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        pareto_causes.append(
            {
                "cause": tag,
                "affected_reports": len(rids),
                "affected_rate": _rate(len(rids), total_reports),
                "samples": cause_samples[tag],
            }
        )

    total_pages = segments["overall"].get("total_pages", 0)
    sec_per_page = round(float(elapsed_sec) / total_pages, 3) if (elapsed_sec is not None and total_pages > 0) else None
    return {
        "evaluated_at": _utc_now(),
        "base_db_path": base_db_path,
        "elapsed_sec": elapsed_sec,
        "sec_per_page": sec_per_page,
        "run_meta": run_meta or {},
        "son7_son15_reconciliation": {
            "total": total_reports,
            "son2_vs_son7_donation_match": segments["overall"].get("son2_vs_son7_donation_match", 0),
            "son2_vs_son7_donation_match_rate": segments["overall"].get("son2_vs_son7_donation_match_rate"),
            "son2_13_vs_son15_political_match": segments["overall"].get("son2_13_vs_son15_political_match", 0),
            "son2_13_vs_son15_political_match_rate": segments["overall"].get("son2_13_vs_son15_political_match_rate"),
            "both_son7_son15_match": segments["overall"].get("both_son7_son15_match", 0),
            "both_son7_son15_match_rate": segments["overall"].get("both_son7_son15_match_rate"),
        },
        "segments": segments,
        "pareto_causes": pareto_causes,
        "records": records,
    }


def compare_benchmark_results(baseline_data: Dict[str, Any], current_data: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two benchmark result JSON objects and compute improved/regressed checks per report."""
    base_by_id = {int(r["report_id"]): r for r in baseline_data.get("records") or []}
    curr_by_id = {int(r["report_id"]): r for r in current_data.get("records") or []}
    common_ids = sorted(set(base_by_id.keys()) & set(curr_by_id.keys()))

    improved: List[Dict[str, Any]] = []
    regressed: List[Dict[str, Any]] = []
    unchanged_pass = 0
    unchanged_fail = 0

    for rid in common_ids:
        br = base_by_id[rid]
        cr = curr_by_id[rid]
        for chk in BENCHMARK_CHECK_KEYS:
            b_val = bool((br.get("checks") or {}).get(chk, False))
            c_val = bool((cr.get("checks") or {}).get(chk, False))
            if not b_val and c_val:
                improved.append({"report_id": rid, "org_name": cr["org_name"], "check": chk})
            elif b_val and not c_val:
                regressed.append({"report_id": rid, "org_name": cr["org_name"], "check": chk})
            elif b_val and c_val:
                unchanged_pass += 1
            else:
                unchanged_fail += 1

    b_ov = (baseline_data.get("segments") or {}).get("overall") or {}
    c_ov = (current_data.get("segments") or {}).get("overall") or {}

    def _delta(key: str) -> Optional[float]:
        bv = b_ov.get(key)
        cv = c_ov.get(key)
        if bv is None or cv is None:
            return None
        return round(float(cv) - float(bv), 2)

    return {
        "common_reports": len(common_ids),
        "improved_count": len(improved),
        "regressed_count": len(regressed),
        "unchanged_pass_count": unchanged_pass,
        "unchanged_fail_count": unchanged_fail,
        "improved": improved,
        "regressed": regressed,
        "metric_deltas": {
            "form02_all5_exact_rate_delta": _delta("form02_all5_exact_rate"),
            "form01_org_name_exact_rate_delta": _delta("form01_org_name_exact_rate"),
            "form13_grand_total_rate_delta": _delta("form13_grand_total_rate"),
            "form17_decided_rate_delta": _delta("form17_decided_rate"),
            "son2_vs_son7_donation_match_rate_delta": _delta("son2_vs_son7_donation_match_rate"),
            "son2_13_vs_son15_political_match_rate_delta": _delta("son2_13_vs_son15_political_match_rate"),
        },
    }


def _fmt_rate(val: Optional[float]) -> str:
    return "-" if val is None else f"{val:.1f}%"


def render_markdown_report(result_data: Dict[str, Any], comparison: Optional[Dict[str, Any]] = None) -> str:
    """Render evaluation metrics, Pareto failure causes, and per-report breakdown into Markdown."""
    ov = result_data["segments"]["overall"]
    meta = result_data.get("run_meta") or {}
    lines: List[str] = [
        "# 基本DBパイプライン 自動採点ベンチマーク結果",
        "",
        f"- **評価日時**: {result_data.get('evaluated_at')}",
        f"- **プリセット / 頁モード**: `{meta.get('preset', '-')}` / `{meta.get('pages_mode', '-')}`（シード `{meta.get('seed', '-')}`）",
        f"- **対象件数 / 総頁数**: **{ov.get('count', 0)} 件** / **{ov.get('total_pages', 0)} 頁**",
        f"- **処理時間**: `{result_data.get('elapsed_sec')} 秒`（平均 `{result_data.get('sec_per_page')} 秒/頁`）",
        "",
        "---",
        "",
        "## 1. セグメント別 総合スコア",
        "",
        "| セグメント | 件数 | `その2` 5項目全一致 | `その1` 団体名一致 | `その1` 団体名NULL率 | `その13` 支出総額一致 | `その17` 有無確定率 | `その20` 検出率 | 未分類頁率 |",
        "|:---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for seg_key, label in (
        ("overall", "**全体 (Overall)**"),
        ("national_exact", "総務省 exact"),
        ("national_manual", "総務省 manual_verified"),
        ("prefecture", "都道府県"),
    ):
        s = result_data["segments"].get(seg_key) or {}
        if s.get("count", 0) == 0:
            continue
        lines.append(
            f"| {label} | {s['count']} | "
            f"**{_fmt_rate(s.get('form02_all5_exact_rate'))}** ({s.get('form02_all5_exact', 0)}/{s['count']}) | "
            f"{_fmt_rate(s.get('form01_org_name_exact_rate'))} ({s.get('form01_org_name_exact', 0)}/{s['count']}) | "
            f"{_fmt_rate(s.get('form01_org_name_null_rate'))} | "
            f"{_fmt_rate(s.get('form13_grand_total_rate'))} | "
            f"{_fmt_rate(s.get('form17_decided_rate'))} | "
            f"{_fmt_rate(s.get('form20_detected_rate'))} | "
            f"{_fmt_rate(s.get('unclassified_page_rate'))} |"
        )

    lines.extend(
        [
            "",
            f"- **参考 (`v_base_report_summary` 統合支出総額一致率・`その2都`含む)**: "
            f"**{_fmt_rate(ov.get('v_summary_expense_exact_rate'))}** ({ov.get('v_summary_expense_exact', 0)}/{ov.get('count', 0)})",
            f"- **`その2 ↔ その7` 寄附一致率**: **{_fmt_rate(ov.get('son2_vs_son7_donation_match_rate'))}** ({ov.get('son2_vs_son7_donation_match', 0)}/{ov.get('count', 0)})",
            f"- **`その2/13 ↔ その15` 政治活動費一致率**: **{_fmt_rate(ov.get('son2_13_vs_son15_political_match_rate'))}** ({ov.get('son2_13_vs_son15_political_match', 0)}/{ov.get('count', 0)})",
            f"- **`その7`・`その15` 両方一致率**: **{_fmt_rate(ov.get('both_son7_son15_match_rate'))}** ({ov.get('both_son7_son15_match', 0)}/{ov.get('count', 0)})",
            "",
            "## 2. `form_02_summary` 主要5項目別 一致率（全体）",
            "",
            "| 項目 | 一致数 / 母数 | 完全一致率 | NULL率 |",
            "|:---|---:|---:|---:|",
        ]
    )
    for f, st in (ov.get("form02_fields") or {}).items():
        lines.append(
            f"| `{f}` | {st['exact']} / {st['total']} | {_fmt_rate(st.get('exact_rate'))} | {_fmt_rate(st.get('null_rate'))} |"
        )

    if comparison is not None:
        d = comparison["metric_deltas"]
        lines.extend(
            [
                "",
                "## 3. ベースライン比較（退行検知）",
                "",
                f"- **比較対象共通件数**: {comparison['common_reports']} 件",
                f"- **改善（False→True）**: {comparison['improved_count']} チェック項目",
                f"- **退行（True→False）**: **{comparison['regressed_count']}** チェック項目",
                f"- **主要レート差分（pt）**: `その2 5項目全一致` `{d['form02_all5_exact_rate_delta']}`, "
                f"`その1 団体名` `{d['form01_org_name_exact_rate_delta']}`, `その13 支出総額` `{d['form13_grand_total_rate_delta']}`",
                "",
            ]
        )

    lines.extend(
        [
            "",
            "## 4. 失敗要因パレート分析（件数降順）",
            "",
            "| 順位 | 失敗/警告タグ | 影響報告書数 | 割合 | 代表サンプル（最大2件） |",
            "|---:|:---|---:|---:|:---|",
        ]
    )
    for idx, p in enumerate(result_data.get("pareto_causes") or [], 1):
        samp_txt = "<br>".join(
            f"[{s['report_id']}] {s['authority_name']}/{s['org_name']}: `{s['detail']}`"
            for s in (p.get("samples") or [])[:2]
        )
        lines.append(f"| {idx} | `{p['cause']}` | {p['affected_reports']} | {_fmt_rate(p.get('affected_rate'))} | {samp_txt} |")

    lines.extend(
        [
            "",
            "## 5. 個別報告書スコア一覧",
            "",
            "| ID | 区分 | 団体名 | 頁 | 5項目 | 収入総額 (正解 / 抽出) | 支出総額 (正解 / 抽出) | 団体名一致 | `その13` | `その2=7` | `政治=15` |",
            "|---:|:---:|:---|---:|:---:|---:|---:|:---:|:---:|:---:|:---:|",
        ]
    )
    for r in result_data.get("records") or []:
        chk = r["checks"]
        lines.append(
            f"| {r['report_id']} | {r['authority_name']} | {r['org_name']} | {r['structure']['total_pages']} | "
            f"{'OK' if chk['form02_all5'] else 'NG'} | "
            f"{r['gt']['total_income']} / {r['extracted']['form02']['total_income']} | "
            f"{r['gt']['total_expense']} / {r['extracted']['form02']['total_expense']} | "
            f"{'OK' if chk['form01_org_name'] else 'NG'} | "
            f"{'OK' if chk['form13_grand_total'] else 'NG'} | "
            f"{'OK' if chk.get('son2_vs_son7_donation_match') else 'NG'} | "
            f"{'OK' if chk.get('son2_13_vs_son15_political_match') else 'NG'} |"
        )
    return "\n".join(lines) + "\n"


def apply_gt_overrides(items: Sequence[Dict[str, Any]], overrides_path: Optional[str]) -> List[Dict[str, Any]]:
    """Apply verified post-correction ground-truth overrides for reports with paper strikethroughs."""
    items_list = [dict(it) for it in items]
    if not overrides_path or not os.path.exists(overrides_path):
        return items_list
    with open(overrides_path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        return items_list
    for it in items_list:
        rid_key = str(it.get("report_id"))
        entry = raw.get(rid_key)
        if not isinstance(entry, dict):
            continue
        for f in FORM02_CORE_FIELDS:
            if f in entry and entry[f] is not None:
                it[f] = int(entry[f])
        it["gt_override_applied"] = True
    return items_list


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run Base DB benchmark against verified R7 ground truth.")
    p.add_argument("--preset", choices=("quick20", "standard60", "all"), default="quick20")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--max-pages-per-pdf", type=int, default=None)
    p.add_argument("--pages-mode", choices=("all", "core"), default="all")
    p.add_argument("--device", choices=("auto", "npu", "cpu"), default="auto")
    p.add_argument("--public-db", default=DEFAULT_PUBLIC_DB_PATH)
    p.add_argument("--index-meta", default=DEFAULT_INDEX_META_PATH)
    p.add_argument("--nta-index-db", default=DEFAULT_NTA_INDEX_DB_PATH)
    p.add_argument("--out-dir", default=None)
    p.add_argument("--reuse-base-db", default=None)
    p.add_argument("--compare", default=None)
    p.add_argument("--fail-on-regression", action="store_true")
    p.add_argument("--gt-overrides", default=None, help="Optional JSON of post-strikethrough ground-truth overrides.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    out_dir = args.out_dir or os.path.join(BASE_DIR, "data", "private", "eval_benchmark", args.preset)

    if args.reuse_base_db and os.path.exists(os.path.join(out_dir, "manifest.json")):
        with open(os.path.join(out_dir, "manifest.json"), encoding="utf-8") as fh:
            selected = json.load(fh).get("items") or []
    else:
        pool = load_ground_truth_pool(args.public_db, args.index_meta, repo_root=BASE_DIR, require_pdf_exists=True)
        selected = select_benchmark_subset(
            pool,
            preset=args.preset,
            seed=args.seed,
            max_pages_per_pdf=args.max_pages_per_pdf,
        )

    if args.gt_overrides:
        selected = apply_gt_overrides(selected, args.gt_overrides)

    run_info = stage_and_run_benchmark(
        selected_items=selected,
        out_dir=out_dir,
        pages_mode=args.pages_mode,
        device=args.device,
        nta_index_db=args.nta_index_db,
        reuse_base_db=args.reuse_base_db,
    )
    result_data = evaluate_base_db(
        base_db_path=run_info["base_db_path"],
        selected_items=selected,
        elapsed_sec=run_info.get("elapsed_sec"),
        run_meta={"preset": args.preset, "seed": args.seed, "pages_mode": args.pages_mode, "device": args.device},
    )

    comparison: Optional[Dict[str, Any]] = None
    if args.compare:
        with open(args.compare, encoding="utf-8") as fh:
            baseline_data = json.load(fh)
        comparison = compare_benchmark_results(baseline_data, result_data)
        result_data["comparison"] = comparison

    json_path = os.path.join(out_dir, "benchmark_result.json")
    md_path = os.path.join(out_dir, "benchmark_report.md")
    atomic_write_text(json_path, json.dumps(result_data, ensure_ascii=False, indent=2))
    atomic_write_text(md_path, render_markdown_report(result_data, comparison))

    ov = result_data["segments"]["overall"]
    print(
        f"[EVAL] preset={args.preset} n={ov.get('count', 0)} pages={ov.get('total_pages', 0)} "
        f"elapsed={result_data.get('elapsed_sec')}s "
        f"all5={ov.get('form02_all5_exact_rate')}% "
        f"org_name={ov.get('form01_org_name_exact_rate')}% "
        f"f13_grand={ov.get('form13_grand_total_rate')}% "
        f"s2_vs_s7={ov.get('son2_vs_son7_donation_match_rate')}% "
        f"pol_vs_s15={ov.get('son2_13_vs_son15_political_match_rate')}%"
    )
    print(f"[EVAL] report={md_path}")
    print(f"[EVAL] json={json_path}")

    if comparison is not None:
        print(
            f"[COMPARE] improved={comparison['improved_count']} regressed={comparison['regressed_count']} "
            f"common={comparison['common_reports']}"
        )
        if args.fail_on_regression and comparison["regressed_count"] > 0:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
