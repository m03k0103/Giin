# -*- coding: utf-8 -*-
"""
scripts/run_phase1_refresh.py - Drop 65 Phase 1 コア先行2パス更新オーケストレータ（案③）

総務省 + 47都道府県に関し:
  Stage 0: ABR / NTA / ONNX / data.js Fail-Fast 事前検査 ＆ DB バックアップ
  Stage 1: Pass 1 コア集合 C（国政政党・政治資金団体・政党支部・国会議員関係団体）リスト構築
           （オプションで都道府県未分離枠の軽量表紙 ROI 判定を実施）
  Stage 2: Pass 1 並列抽出（FundMesh 使用9様式限定 + その2 0円即スキップ + Base DB 同期）
  Stage 3: Pass 1 Base DB の寄附・交付金明細から相手先政治団体 N1(C) を全54,885 PDF から特定し Pass 2 追加抽出
  Stage 4: 統合マスターDB（非公開/公開二層・R6 非破壊保持＋R7置換＋手動オーバーライド優先）同期 ＆ 品質監査
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import datetime, timezone
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
import unicodedata

if sys.platform == "win32":
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if sys.stderr and hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_GIIN_ROOT = Path(__file__).resolve().parent.parent
if str(_GIIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_GIIN_ROOT))

from build_r7_download_list import strip_pdf_noise
import donor_name_normalizer as dnn
import extract_prefecture_r7 as epr
import member_name_db as mndb
import political_funds_db as pfdb
from pipeline.base_db import PREF_NAME_TO_CODE, _parse_pdf_metadata
from pipeline.cleansing import AbrGeocoderResolver
from pipeline.cleansing.loader import load_dictionary
from pipeline.cleansing.name import clean_name
from pipeline.entity_id import LocalNtaCorporateResolver
from pipeline.extractor import NdlOcrEngine, _looks_like_usable_text
from pipeline.forms import parse_son1_cover_structured
from pipeline.master_etl import sync_base_db_to_master_db
from run_batch import run_batch


STD_7_ORG_CATEGORIES = frozenset(
    {
        "政党",
        "政党の支部",
        "政治資金団体",
        "政治資金規正法第18条の2第1項の規定による政治団体",
        "資金管理団体",
        "国会議員関係政治団体",
        "その他の政治団体",
    }
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(4):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt < 3:
                time.sleep(0.15 * (attempt + 1))
            else:
                raise


def _norm_org_key(name: Optional[str]) -> str:
    s = unicodedata.normalize("NFKC", str(name or "")).strip()
    s = strip_pdf_noise(s)
    s = re.sub(r"[（(]\s*[０-９\d]+\s*[／/]\s*[０-９\d]+\s*[）)]", "", s)
    s = re.sub(r"[（(]\s*(?:その|分冊|分割|第)\s*[０-９\d]+\s*(?:分冊)?\s*[）)]", "", s)
    s = re.sub(r"〔[^〕]*〕", "", s)
    s = re.sub(r"【[^】]*訂正[^】]*】", "", s)
    s = re.sub(r"[\s\u3000]+", "", s)
    return s


def check_mixed_cover_is_diet_related(
    pdf_path: str,
    ocr_engine: Optional[NdlOcrEngine] = None,
    dpi: int = 160,
) -> Dict[str, Any]:
    """Lightweight Page-1 lower-right cover triage for mixed-category prefecture PDFs."""
    import numpy as np
    import pdfplumber
    import pypdfium2 as pdfium

    result = {"is_diet_related": False, "reason": "none", "snippet": ""}
    try:
        with pdfplumber.open(pdf_path) as pdoc:
            if pdoc.pages:
                txt = pdoc.pages[0].extract_text() or ""
                if len(txt.strip()) >= 30:
                    norm_t = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", txt))
                    if any(k in norm_t for k in ("衆議院", "参議院")) and not any(
                        lk in norm_t for lk in ("知事", "県議", "府議", "都議", "道議", "市議", "市長")
                    ):
                        return {"is_diet_related": True, "reason": "text_layer_house", "snippet": norm_t[:120]}
                    if any(m in norm_t for m in ("☑1号", "■1号", "●1号", "回1号", "☑2号", "■2号", "●2号", "☑3号")):
                        return {"is_diet_related": True, "reason": "text_layer_clause", "snippet": norm_t[:120]}
                    if len(txt.strip()) >= 40 and _looks_like_usable_text(txt):
                        return {"is_diet_related": False, "reason": "text_layer_non_diet", "snippet": norm_t[:120]}
    except Exception:
        pass

    if ocr_engine is None:
        return result

    pdoc_img = None
    try:
        pdoc_img = pdfium.PdfDocument(pdf_path)
        if len(pdoc_img) == 0:
            return result
        bmp = pdoc_img[0].render(scale=dpi / 72.0)
        img_bgr = np.ascontiguousarray(np.array(bmp.to_pil().convert("RGB"))[:, :, ::-1])
        h, w = img_bgr.shape[:2]
        roi = img_bgr[int(h * 0.35) : int(h * 0.96), int(w * 0.42) : w]
        roi_txt, _ = ocr_engine.recognize_region(roi)
        norm_r = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", roi_txt or ""))
        result["snippet"] = norm_r[:160]
        has_local = any(lk in norm_r for lk in epr.LOCAL_GOV_KEYWORDS)
        has_house = ("衆議院" in norm_r) or ("参議院" in norm_r)
        if has_house and not has_local:
            result["is_diet_related"] = True
            result["reason"] = "roi_house"
            return result
        # Fallback structured check only if keywords near 国会議員 appear with checked mark
        if "公職の候補者" in norm_r and any(m in norm_r for m in ("1号", "2号", "3号", "みなし")) and not has_local:
            grid = [[(ln.strip(), 0.8)] for ln in (roi_txt or "").splitlines() if ln.strip()]
            st = parse_son1_cover_structured(grid, fallback_text=roi_txt or "")
            if (st.get("is_diet_clause_1") == 1 or st.get("is_diet_clause_2") == 1 or st.get("diet_candidate_name")):
                if not any(lk in str(st.get("diet_public_office") or "") for lk in epr.LOCAL_GOV_KEYWORDS):
                    result["is_diet_related"] = True
                    result["reason"] = "roi_structured"
        return result
    except Exception as exc:
        result["reason"] = f"error:{type(exc).__name__}"
        return result
    finally:
        if pdoc_img is not None:
            try:
                pdoc_img.close()
            except Exception:
                pass


_TRIAGE_WORKER_ENGINE: Optional[NdlOcrEngine] = None


def _triage_pool_init() -> None:
    global _TRIAGE_WORKER_ENGINE
    if sys.platform == "win32":
        for s in (sys.stdout, sys.stderr):
            if s and hasattr(s, "reconfigure"):
                try:
                    s.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass
    _TRIAGE_WORKER_ENGINE = NdlOcrEngine(device="cpu", intra_threads=2)


def _triage_pool_task(pdf_path: str) -> Tuple[str, Dict[str, Any]]:
    return pdf_path, check_mixed_cover_is_diet_related(pdf_path, ocr_engine=_TRIAGE_WORKER_ENGINE)


def load_full_inventory(
    giin_root: Path = _GIIN_ROOT,
) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]], Dict[str, List[str]]]:
    """Load SS20261127 (665) + Reports/2025_download_list.csv (54k) existing PDFs & lookup maps."""
    records: List[Dict[str, Any]] = []
    seen_paths: Set[str] = set()
    by_org_group: Dict[str, List[str]] = {}
    by_norm_name: Dict[str, List[str]] = {}

    variants_trans = str.maketrans(load_dictionary("variant_kanji.json").get("variants", {}))

    def _index_name_keys(raw_nm: str, abs_path: str) -> None:
        if not raw_nm:
            return
        candidates = {
            _norm_org_key(raw_nm),
            _norm_org_key(dnn.normalize_org_or_corp_name(raw_nm, "政治団体")),
            clean_name(raw_nm).entity_key,
        }
        for c in candidates:
            if not c:
                continue
            by_norm_name.setdefault(c, []).append(abs_path)
            cv = c.translate(variants_trans)
            if cv and cv != c:
                by_norm_name.setdefault(cv, []).append(abs_path)

    # 1. SS20261127 Soumu 国会議員関係政治団体
    ss26_meta_path = giin_root / "seijishikin_reports" / "SS20261127" / "index_meta.json"
    if ss26_meta_path.exists():
        meta_obj = json.loads(ss26_meta_path.read_text(encoding="utf-8"))
        for entry in meta_obj.get("entries") or []:
            rel = str(entry.get("local_rel_path") or "").strip()
            if not rel:
                continue
            p = (giin_root / rel).resolve()
            if not p.is_file():
                continue
            ap = str(p)
            if ap in seen_paths:
                continue
            seen_paths.add(ap)
            org_nm = strip_pdf_noise(str(entry.get("org_name") or ""))
            grp_key = f"SS20261127|{_norm_org_key(org_nm)}"
            rec = {
                "path": ap,
                "source": "総務省_SS20261127",
                "category": "国会議員関係政治団体",
                "raw_name": org_nm,
                "norm_name": _norm_org_key(org_nm),
                "org_group_key": grp_key,
                "is_ss2026": True,
                "index_candidate_name": str(entry.get("index_candidate_name") or ""),
            }
            records.append(rec)
            by_org_group.setdefault(grp_key, []).append(ap)
            _index_name_keys(org_nm, ap)

    # 2. Reports/2025_download_list.csv (総務省一般 + 47都道府県)
    dl_csv = giin_root / "Reports" / "2025_download_list.csv"
    if not dl_csv.exists():
        raise FileNotFoundError(f"[FAIL-FAST] Required download list CSV not found: {dl_csv}")
    with open(dl_csv, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            raw_p = str(row.get("保存先パス") or "").strip()
            if not raw_p:
                continue
            p = Path(raw_p).resolve()
            if not p.is_file():
                continue
            ap = str(p)
            if ap in seen_paths:
                continue
            seen_paths.add(ap)
            pmeta = _parse_pdf_metadata(p.name)
            src = str(row.get("データソース") or "").strip()
            cat = str(row.get("区分") or "").strip()
            raw_nm = str(row.get("政治団体名/リンク名") or pmeta.get("org_name_listed") or "").strip()
            org_clean = strip_pdf_noise(str(pmeta.get("org_name_listed") or raw_nm))
            grp_key = str(pmeta["report_group_key"])
            rec = {
                "path": ap,
                "source": src,
                "category": cat,
                "raw_name": org_clean,
                "norm_name": _norm_org_key(org_clean),
                "org_group_key": grp_key,
                "is_ss2026": False,
                "part_no": int(pmeta.get("part_no") or 1),
            }
            records.append(rec)
            by_org_group.setdefault(grp_key, []).append(ap)
            _index_name_keys(org_clean, ap)

    return records, by_org_group, by_norm_name


def select_pass1_core_pdfs(
    records: List[Dict[str, Any]],
    by_org_group: Dict[str, List[str]],
    *,
    giin_root: Path = _GIIN_ROOT,
    mixed_cover_triage: str = "skip",
    triage_cache_path: Optional[Path] = None,
    triage_limit: Optional[int] = None,
    ocr_engine: Optional[NdlOcrEngine] = None,
    workers: int = 1,
) -> Dict[str, Any]:
    """Identify Stage-1 Core political org PDFs (parties, branches, Diet-member related) + all sibling parts."""
    mdb = mndb.load_member_name_db(str(giin_root / "member_name_db.json"))
    unambig_tokens = epr.build_unambiguous_member_tokens(mdb)
    party_kws = [re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", kw)) for _, kws in pfdb.PARTY_MATCH_RULES for kw in kws]

    pref_map_paths: Set[str] = set()
    pref_map_file = giin_root / "Reports" / "r7_pref_member_map.json"
    if pref_map_file.exists():
        pm = json.loads(pref_map_file.read_text(encoding="utf-8"))
        for rec in pm.get("records") or []:
            lp = str(rec.get("local_path") or "").strip()
            if lp and rec.get("diet_member_id"):
                cand = (giin_root / lp).resolve()
                if cand.is_file():
                    pref_map_paths.add(str(cand))

    selected_groups: Set[str] = set()
    mixed_candidates: List[Dict[str, Any]] = []
    reason_counts: Dict[str, int] = {}

    def _add_group(grp: str, reason: str) -> None:
        if grp not in selected_groups:
            selected_groups.add(grp)
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    for r in records:
        cat = r["category"]
        nm = r["norm_name"]
        grp = r["org_group_key"]
        if r["is_ss2026"]:
            _add_group(grp, "soumu_ss20261127")
            continue

        is_party_cat = ("政党" in cat and "その他" not in cat and "全" not in cat) or ("政治資金団体" in cat)
        is_party_name = any(kw in nm for kw in party_kws)
        is_diet_cat = ("国会議員" in cat and "全" not in cat and "その他" not in cat)
        is_diet_name = epr.match_org_name_member_hint(nm, unambig_tokens) is not None
        is_pref_mapped = r["path"] in pref_map_paths

        if is_party_cat or is_party_name:
            _add_group(grp, "party_or_branch")
        elif is_diet_cat:
            _add_group(grp, "diet_category_explicit")
        elif is_diet_name or is_pref_mapped:
            _add_group(grp, "diet_member_name_or_map")
        elif any(k in cat for k in ("全4区分", "全区分", "入口", "支所")):
            mixed_candidates.append(r)

    # Optional lightweight cover triage on uncategorized mixed prefecture volume-1 PDFs
    triage_cache: Dict[str, Dict[str, Any]] = {}
    if triage_cache_path and triage_cache_path.exists():
        try:
            triage_cache = json.loads(triage_cache_path.read_text(encoding="utf-8"))
        except Exception:
            triage_cache = {}

    triage_checked = 0
    triage_positive = 0
    if mixed_cover_triage in ("run", "cached_only"):
        checked_groups: Set[str] = set()
        pending_triage: List[Tuple[str, str]] = []
        for r in mixed_candidates:
            grp = r["org_group_key"]
            if grp in selected_groups or grp in checked_groups or int(r.get("part_no") or 1) != 1:
                continue
            checked_groups.add(grp)
            p_str = r["path"]
            cached = triage_cache.get(p_str)
            if cached is not None:
                if cached.get("is_diet_related"):
                    _add_group(grp, "mixed_cover_triage")
                    triage_positive += 1
            elif mixed_cover_triage == "run":
                pending_triage.append((grp, p_str))

        if pending_triage:
            if triage_limit is not None:
                pending_triage = pending_triage[: max(0, triage_limit)]
            path_to_grp = {p_str: grp for grp, p_str in pending_triage}
            total_triage = len(pending_triage)
            t_triage = time.perf_counter()
            triage_workers = min(max(1, int(workers)), 4)
            if triage_workers > 1 and total_triage > 8 and ocr_engine is None:
                mp_ctx = multiprocessing.get_context("spawn")
                with ProcessPoolExecutor(
                    max_workers=triage_workers,
                    mp_context=mp_ctx,
                    initializer=_triage_pool_init,
                ) as pool:
                    for p_str, res in pool.map(_triage_pool_task, [p for _g, p in pending_triage], chunksize=8):
                        triage_cache[p_str] = res
                        triage_checked += 1
                        if res.get("is_diet_related"):
                            _add_group(path_to_grp[p_str], "mixed_cover_triage")
                            triage_positive += 1
                        if triage_checked % 200 == 0 or triage_checked == total_triage:
                            el_t = max(0.01, time.perf_counter() - t_triage)
                            eta_t = ((total_triage - triage_checked) / (triage_checked / el_t)) if triage_checked > 0 else 0.0
                            print(
                                f"[TRIAGE] {triage_checked:,}/{total_triage:,} ({triage_checked * 100.0 / total_triage:.1f}%) "
                                f"positive={triage_positive:,} elapsed={el_t:.1f}s eta={eta_t:.1f}s",
                                flush=True,
                            )
                        if triage_cache_path and triage_checked % 200 == 0:
                            _atomic_write_json(triage_cache_path, triage_cache)
            else:
                local_eng = ocr_engine or NdlOcrEngine(device="auto")
                for grp, p_str in pending_triage:
                    res = check_mixed_cover_is_diet_related(p_str, ocr_engine=local_eng)
                    triage_cache[p_str] = res
                    triage_checked += 1
                    if res.get("is_diet_related"):
                        _add_group(grp, "mixed_cover_triage")
                        triage_positive += 1
                    if triage_checked % 200 == 0 or triage_checked == total_triage:
                        el_t = max(0.01, time.perf_counter() - t_triage)
                        eta_t = ((total_triage - triage_checked) / (triage_checked / el_t)) if triage_checked > 0 else 0.0
                        print(
                            f"[TRIAGE] {triage_checked:,}/{total_triage:,} ({triage_checked * 100.0 / total_triage:.1f}%) "
                            f"positive={triage_positive:,} elapsed={el_t:.1f}s eta={eta_t:.1f}s",
                            flush=True,
                        )
                    if triage_cache_path and triage_checked % 200 == 0:
                        _atomic_write_json(triage_cache_path, triage_cache)
        if triage_cache_path and triage_checked > 0:
            _atomic_write_json(triage_cache_path, triage_cache)

    pass1_paths_set: Set[str] = set()
    for grp in selected_groups:
        for p in by_org_group.get(grp, []):
            pass1_paths_set.add(p)

    return {
        "pass1_pdfs": sorted(pass1_paths_set),
        "selected_groups": len(selected_groups),
        "reason_counts": reason_counts,
        "mixed_candidates": len(mixed_candidates),
        "triage_checked": triage_checked,
        "triage_positive": triage_positive,
    }


def discover_pass2_hop1_pdfs(
    base_db_path: str,
    pass1_pdfs: Sequence[str],
    by_norm_name: Dict[str, List[str]],
    by_org_group: Dict[str, List[str]],
    *,
    path_to_group: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Query Pass 1 base.db donation/grant edges and find all N1(C) counterparty political org PDFs."""
    pass1_set = {str(Path(p).resolve()) for p in pass1_pdfs}
    variants_trans = str.maketrans(load_dictionary("variant_kanji.json").get("variants", {}))
    aliases = dnn.load_donor_aliases()

    b_conn = sqlite3.connect(base_db_path, timeout=30.0)
    raw_names: Set[str] = set()
    try:
        for (nm,) in b_conn.execute("SELECT DISTINCT COALESCE(cleaned_name, grantor_name_raw) FROM form_05_grant_income WHERE row_kind='detail'"):
            if nm:
                raw_names.add(str(nm))
        for (nm, nm_raw) in b_conn.execute(
            """
            SELECT cleaned_name, donor_name_raw FROM form_07_donations
             WHERE row_kind='detail'
               AND (donor_category='政治団体' OR COALESCE(entity_id,'') LIKE 'D%')
            """
        ):
            if nm or nm_raw:
                raw_names.add(str(nm or nm_raw))
        for (nm, nm_raw) in b_conn.execute(
            """
            SELECT cleaned_name, payee_name_raw FROM form_15_political_expenses
             WHERE row_kind='detail'
               AND (item_category LIKE '%寄附%' OR item_category LIKE '%交付金%' OR COALESCE(entity_id,'') LIKE 'D%')
            """
        ):
            if nm or nm_raw:
                raw_names.add(str(nm or nm_raw))
        for (nm, nm_raw) in b_conn.execute("SELECT cleaned_name, recipient_name_raw FROM form_16_grants_detail WHERE row_kind='detail'"):
            if nm or nm_raw:
                raw_names.add(str(nm or nm_raw))
    finally:
        b_conn.close()

    matched_groups: Set[str] = set()
    matched_paths: Set[str] = set()
    matched_counterparty_names = 0
    for rnm in sorted(raw_names):
        cand_keys = {
            _norm_org_key(rnm),
            _norm_org_key(dnn.normalize_org_or_corp_name(rnm, "政治団体")),
            clean_name(rnm).entity_key,
        }
        for k in list(cand_keys):
            if not k:
                continue
            cand_keys.add(k.translate(variants_trans))
            alias_target = aliases.get(k)
            if isinstance(alias_target, str) and alias_target:
                cand_keys.add(_norm_org_key(alias_target))

        hit_paths: List[str] = []
        for k in cand_keys:
            if k in by_norm_name:
                hit_paths.extend(by_norm_name[k])
        if not hit_paths:
            continue
        matched_counterparty_names += 1
        for hp in hit_paths:
            if path_to_group and hp in path_to_group:
                grp = path_to_group[hp]
                matched_groups.add(grp)
                for sib in by_org_group.get(grp, []):
                    if sib not in pass1_set:
                        matched_paths.add(sib)
            elif hp not in pass1_set:
                matched_paths.add(hp)

    return {
        "counterparty_names_queried": len(raw_names),
        "counterparty_names_matched": matched_counterparty_names,
        "matched_groups": len(matched_groups),
        "pass2_pdfs": sorted(matched_paths),
    }


def _audit_master_dbs(
    private_db_path: str,
    public_db_path: str,
    expected_r6_reports: Optional[int] = None,
    expected_pub_r6_reports: Optional[int] = None,
) -> Dict[str, Any]:
    pub = sqlite3.connect(public_db_path, timeout=30.0)
    priv = sqlite3.connect(private_db_path, timeout=30.0)
    try:
        # 1. Privacy gate
        for tbl in ("donors", "income_details", "expense_details"):
            cols = {c[1] for c in pub.execute(f"PRAGMA table_info({tbl})").fetchall()}
            leaked = cols & {"full_address", "payer_address", "payee_address", "private_address_key"}
            if leaked:
                raise AssertionError(f"[AUDIT-FAIL] Sensitive columns present in public.db {tbl}: {leaked}")
        indiv_addr = pub.execute("SELECT COUNT(*) FROM donors WHERE donor_type='個人' AND TRIM(COALESCE(office_address,''))!=''").fetchone()[0]
        if indiv_addr > 0:
            raise AssertionError(f"[AUDIT-FAIL] Non-empty office_address on {indiv_addr} individual donors in public.db")

        # 2. Canonical 7 org_category gate
        ph = ",".join("?" for _ in STD_7_ORG_CATEGORIES)
        non_std = pub.execute(
            f"SELECT COUNT(*) FROM organizations WHERE org_category NOT IN ({ph})",
            tuple(STD_7_ORG_CATEGORIES),
        ).fetchone()[0]

        # 3. R6 preservation & R7 summary
        priv_by_fy = {
            r[0]: int(r[1])
            for r in priv.execute("SELECT fiscal_year, COUNT(*) FROM reports GROUP BY fiscal_year").fetchall()
        }
        if expected_r6_reports is not None and priv_by_fy.get("R6", 0) != expected_r6_reports:
            raise AssertionError(
                f"[AUDIT-FAIL] Private R6 count changed: expected={expected_r6_reports}, actual={priv_by_fy.get('R6', 0)}"
            )
        by_fy = {
            r[0]: int(r[1])
            for r in pub.execute("SELECT fiscal_year, COUNT(*) FROM reports GROUP BY fiscal_year").fetchall()
        }
        if expected_pub_r6_reports is not None and by_fy.get("R6", 0) != expected_pub_r6_reports:
            raise AssertionError(
                f"[AUDIT-FAIL] Public R6 count changed: expected={expected_pub_r6_reports}, actual={by_fy.get('R6', 0)}"
            )

        # 4. pdf_url integrity gate (never leak local paths into reports.pdf_url)
        pdf_url_stats: Dict[str, Dict[str, int]] = {}
        for label, conn_chk in (("private", priv), ("public", pub)):
            leaked_url_cnt = int(
                conn_chk.execute(
                    "SELECT COUNT(*) FROM reports WHERE COALESCE(pdf_url,'') <> '' AND pdf_url NOT LIKE 'http%'"
                ).fetchone()[0]
            )
            if leaked_url_cnt > 0:
                raise AssertionError(
                    f"[AUDIT-FAIL] Local path leaked into {label}.reports.pdf_url: {leaked_url_cnt}"
                )
            empty_url_cnt = int(
                conn_chk.execute(
                    "SELECT COUNT(*) FROM reports WHERE TRIM(COALESCE(pdf_url,'')) = ''"
                ).fetchone()[0]
            )
            if empty_url_cnt > 0:
                print(f"[AUDIT-WARN] {label}.reports has {empty_url_cnt} empty pdf_url row(s)", flush=True)
            http_url_cnt = int(
                conn_chk.execute(
                    "SELECT COUNT(*) FROM reports WHERE pdf_url LIKE 'http%'"
                ).fetchone()[0]
            )
            pdf_url_stats[label] = {
                "http": http_url_cnt,
                "empty": empty_url_cnt,
                "non_http": leaked_url_cnt,
            }

        eid_cov = {
            "organizations": pub.execute("SELECT COUNT(*), SUM(CASE WHEN TRIM(COALESCE(entity_id,''))!='' THEN 1 ELSE 0 END) FROM organizations").fetchone(),
            "donors": pub.execute("SELECT COUNT(*), SUM(CASE WHEN TRIM(COALESCE(entity_id,''))!='' THEN 1 ELSE 0 END) FROM donors").fetchone(),
            "income_details": pub.execute("SELECT COUNT(*), SUM(CASE WHEN TRIM(COALESCE(donor_entity_id,''))!='' THEN 1 ELSE 0 END) FROM income_details").fetchone(),
            "expense_details": pub.execute("SELECT COUNT(*), SUM(CASE WHEN TRIM(COALESCE(payee_entity_id,''))!='' THEN 1 ELSE 0 END) FROM expense_details").fetchone(),
        }
        return {
            "public_db_size_mb": round(os.path.getsize(public_db_path) / (1024 * 1024), 2),
            "private_db_size_mb": round(os.path.getsize(private_db_path) / (1024 * 1024), 2),
            "non_standard_org_category": int(non_std),
            "private_reports_by_fy": priv_by_fy,
            "reports_by_fy": by_fy,
            "reports_pdf_url_stats": pdf_url_stats,
            "income_details_count": int(pub.execute("SELECT COUNT(*) FROM income_details").fetchone()[0]),
            "expense_details_count": int(pub.execute("SELECT COUNT(*) FROM expense_details").fetchone()[0]),
            "entity_id_coverage": {k: {"total": int(v[0]), "populated": int(v[1] or 0)} for k, v in eid_cov.items()},
        }
    finally:
        pub.close()
        priv.close()


def _select_curated_pilot_pdfs(
    records: List[Dict[str, Any]],
    pass1_all: List[str],
    target_total: int = 30,
) -> Tuple[List[str], Dict[str, Any]]:
    """Build a deterministic ~30-PDF real pilot set covering all Pass 1/Pass 2 paths & 0-yen skip."""
    pass1_set = set(pass1_all)
    by_name = {Path(r["path"]).name: r["path"] for r in records}
    selected: List[str] = []

    def _add(p: Optional[str]) -> None:
        if p and p in pass1_set and p not in selected and len(selected) < target_total:
            selected.append(p)

    # Known SS20261127 archetypes: 0-yen (`100030_0007`), overridden (`005560_0034`, `100770_0010`), active donor/expense reports
    for nm in ("100030_0007.pdf", "005560_0034.pdf", "100770_0010.pdf", "102430_0022.pdf", "001010_0014.pdf"):
        _add(by_name.get(nm))

    # Add up to 10 SS20261127, 8 party branches, 7 diet-name prefecture PDFs
    ss26 = [r["path"] for r in records if r["is_ss2026"]]
    pref_party = [r["path"] for r in records if not r["is_ss2026"] and "政党" in r["category"] and r["path"] in pass1_set]
    pref_diet = [r["path"] for r in records if not r["is_ss2026"] and "政党" not in r["category"] and r["path"] in pass1_set]

    for p in ss26[:12]:
        _add(p)
    for p in pref_party[:10]:
        _add(p)
    for p in pref_diet:
        _add(p)
        if len(selected) >= target_total:
            break
    for p in pass1_all:
        _add(p)
        if len(selected) >= target_total:
            break

    return selected, {"pilot_target": target_total, "pilot_selected": len(selected)}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Drop 65 Phase 1 2-Pass Parallel Pipeline Refresh Orchestrator"
    )
    mode_grp = parser.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--pilot", type=int, metavar="N", help="Run isolated pilot on N real PDFs (e.g. 30)")
    mode_grp.add_argument("--production", action="store_true", help="Run full Phase 1 refresh on production DBs")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker processes for OCR (default: 4)")
    parser.add_argument("--out-dir", default=None, help="Working directory for batch/base/manifests")
    parser.add_argument(
        "--mixed-cover-triage",
        choices=["skip", "cached_only", "run"],
        default="run",
        help="Handle mixed-category prefecture PDFs via lightweight Page-1 ROI check",
    )
    parser.add_argument("--triage-limit", type=int, default=None, help="Optional cap for mixed-cover triage count")
    parser.add_argument("--pilot-pass2-limit", type=int, default=5, help="Max Pass-2 PDFs to run in pilot mode")
    parser.add_argument(
        "--stage4-only",
        action="store_true",
        help="Skip Stage 1-3 and re-run Stage 4 Master DB sync + audit from existing base.db (restoring backup_pre_drop65 private DB in production)",
    )
    args = parser.parse_args()

    t_start = time.perf_counter()
    is_pilot = args.pilot is not None
    work_dir = (
        Path(args.out_dir).resolve()
        if args.out_dir
        else (
            _GIIN_ROOT / "data" / "private" / "eval_benchmark" / f"drop65_pilot{args.pilot}"
            if is_pilot
            else _GIIN_ROOT / "data" / "private" / "phase1_r7_refresh"
        )
    )
    work_dir.mkdir(parents=True, exist_ok=True)

    # Stage 0: Fail-Fast preflight & backup
    print("[STAGE 0] Running Fail-Fast preflight checks (ABR / NTA / data.js / member_name_db)...", flush=True)
    abr_res = AbrGeocoderResolver(mode="rest")
    abr_res.preflight_check()
    abr_res.close()
    nta_res = LocalNtaCorporateResolver()
    nta_res.preflight_check()
    nta_res.close()
    if not Path(pfdb.DEFAULT_DATA_JS).exists():
        raise FileNotFoundError(f"[FAIL-FAST] data.js not found: {pfdb.DEFAULT_DATA_JS}")

    expected_r6: Optional[int] = None
    expected_pub_r6: Optional[int] = None
    prod_pub = _GIIN_ROOT / "data" / "political_funds_public.db"
    prod_priv = _GIIN_ROOT / "data" / "private" / "political_funds_private.db"
    backup_dir = _GIIN_ROOT / "data" / "private" / "backup_pre_drop65"
    backup_priv = backup_dir / prod_priv.name
    backup_pub = backup_dir / prod_pub.name
    pub_ref = backup_pub if backup_pub.exists() else prod_pub
    if pub_ref.exists():
        c_pub_chk = sqlite3.connect(pub_ref)
        expected_pub_r6 = int(c_pub_chk.execute("SELECT COUNT(*) FROM reports WHERE fiscal_year='R6'").fetchone()[0])
        c_pub_chk.close()
    if is_pilot:
        master_priv = str(work_dir / "political_funds_private.db")
        master_pub = str(work_dir / "political_funds_public.db")
        donors_js = str(work_dir / "seijishikin_donors.js")
        if prod_priv.exists() and not Path(master_priv).exists():
            # Seed R6-only subset from existing private.db to test R6 preservation cleanly
            shutil.copy2(prod_priv, master_priv)
        if Path(master_priv).exists():
            c_chk = sqlite3.connect(master_priv)
            expected_r6 = int(c_chk.execute("SELECT COUNT(*) FROM reports WHERE fiscal_year='R6'").fetchone()[0])
            c_chk.close()
    else:
        backup_dir.mkdir(parents=True, exist_ok=True)
        for src in (prod_priv, prod_pub):
            if src.exists():
                dst = backup_dir / src.name
                if not dst.exists():
                    shutil.copy2(src, dst)
        if args.stage4_only:
            if not backup_priv.exists():
                raise FileNotFoundError(f"[FAIL-FAST] Required clean baseline backup not found for --stage4-only: {backup_priv}")
            print(f"[STAGE 4] Restoring clean baseline {backup_priv} -> {prod_priv}...", flush=True)
            shutil.copy2(backup_priv, prod_priv)
        if prod_priv.exists():
            c_chk = sqlite3.connect(prod_priv)
            expected_r6 = int(c_chk.execute("SELECT COUNT(*) FROM reports WHERE fiscal_year='R6'").fetchone()[0])
            c_chk.close()
        master_priv = str(prod_priv)
        master_pub = str(prod_pub)
        donors_js = pfdb.DEFAULT_DONORS_JS_PATH

    batch_db = str(work_dir / "batch.db")
    base_db = str(work_dir / "base.db")
    pass1_manifest = work_dir / "pass1_core_pdfs.json"
    pass2_manifest = work_dir / "pass2_hop1_pdfs.json"

    if args.stage4_only:
        if not Path(base_db).exists():
            raise FileNotFoundError(f"[FAIL-FAST] Required base.db not found for --stage4-only: {base_db}")
        pass1_list = json.loads(pass1_manifest.read_text(encoding="utf-8")) if pass1_manifest.exists() else []
        pass2_run_list = json.loads(pass2_manifest.read_text(encoding="utf-8")) if pass2_manifest.exists() else []
        records_cnt = 54946
        if Path(batch_db).exists():
            c_b = sqlite3.connect(batch_db)
            done_jobs = int(c_b.execute("SELECT COUNT(*) FROM page_jobs WHERE status='done'").fetchone()[0])
            skip_jobs = int(c_b.execute("SELECT COUNT(*) FROM page_jobs WHERE is_skipped=1").fetchone()[0])
            err_jobs = int(c_b.execute("SELECT COUNT(*) FROM page_jobs WHERE status='error'").fetchone()[0])
            c_b.close()
        else:
            done_jobs = skip_jobs = err_jobs = 0
        pass1_info = {"selected_groups": len(pass1_list), "pass1_pdfs": pass1_list, "reason_counts": {}}
        pass2_info = {"pass2_pdfs": pass2_run_list}
        pass2_list = pass2_run_list
        p1_stats = {"done": done_jobs, "skipped": skip_jobs, "errors": err_jobs, "processed_in_run": done_jobs}
        p2_stats = {"processed_in_run": 0}
        p1_elapsed = p2_elapsed = 0.0
    else:
        # Stage 1: Inventory & Pass 1 Core selection
        print("[STAGE 1] Loading full 55k+ PDF inventory & selecting Pass 1 Core...", flush=True)
        records, by_org_group, by_norm_name = load_full_inventory(_GIIN_ROOT)
        records_cnt = len(records)
        path_to_group = {r["path"]: r["org_group_key"] for r in records}
        triage_cache_file = work_dir / "mixed_cover_triage_cache.json"
        triage_cap = args.triage_limit if args.triage_limit is not None else (4 if is_pilot else None)
        pass1_info = select_pass1_core_pdfs(
            records,
            by_org_group,
            giin_root=_GIIN_ROOT,
            mixed_cover_triage=args.mixed_cover_triage,
            triage_cache_path=triage_cache_file,
            triage_limit=triage_cap,
            workers=args.workers,
        )
        if is_pilot:
            pass1_list, pilot_meta = _select_curated_pilot_pdfs(records, pass1_info["pass1_pdfs"], target_total=args.pilot)
            pass1_info["pilot_meta"] = pilot_meta
        else:
            pass1_list = pass1_info["pass1_pdfs"]

        _atomic_write_json(pass1_manifest, pass1_list)
        print(
            f"[STAGE 1] inventory={len(records):,} core_groups={pass1_info['selected_groups']:,} "
            f"pass1_pdfs={len(pass1_list):,} (full_core_pdfs={len(pass1_info['pass1_pdfs']):,}) "
            f"reasons={pass1_info['reason_counts']}",
            flush=True,
        )

        # Stage 2: Pass 1 extraction
        print(f"[STAGE 2] Running Pass 1 extraction (workers={args.workers}, fundmesh 9-form + son2-zero-skip)...", flush=True)
        t_p1 = time.perf_counter()
        p1_stats = run_batch(
            pdf_list=pass1_list,
            db_path=batch_db,
            workers=args.workers,
            forms_mode="fundmesh",
            son2_zero_skip=True,
            base_db_path=base_db,
            install_signal_handlers=True,
        )
        p1_elapsed = time.perf_counter() - t_p1

        # Stage 3: Pass 2 counterparty discovery + extraction
        print("[STAGE 3] Discovering Pass 2 N1(C) donation-connected political org PDFs...", flush=True)
        pass2_info = discover_pass2_hop1_pdfs(
            base_db,
            pass1_list,
            by_norm_name,
            by_org_group,
            path_to_group=path_to_group,
        )
        pass2_list = pass2_info["pass2_pdfs"]
        if is_pilot and pass2_manifest.exists():
            saved_p2 = json.loads(pass2_manifest.read_text(encoding="utf-8"))
            pass2_run_list = [p for p in saved_p2 if Path(p).is_file()]
        elif is_pilot and args.pilot_pass2_limit is not None and len(pass2_list) > args.pilot_pass2_limit:
            pass2_run_list = pass2_list[: args.pilot_pass2_limit]
        else:
            pass2_run_list = pass2_list
        _atomic_write_json(pass2_manifest, pass2_run_list)
        print(
            f"[STAGE 3] queried_names={pass2_info['counterparty_names_queried']} "
            f"matched_names={pass2_info['counterparty_names_matched']} "
            f"discovered_pass2_pdfs={len(pass2_list)} running={len(pass2_run_list)}",
            flush=True,
        )

        p2_stats: Dict[str, Any] = {"processed_in_run": 0}
        t_p2 = time.perf_counter()
        if pass2_run_list:
            p2_stats = run_batch(
                pdf_list=pass2_run_list,
                db_path=batch_db,
                workers=args.workers,
                forms_mode="fundmesh",
                son2_zero_skip=True,
                base_db_path=base_db,
                install_signal_handlers=True,
            )
        p2_elapsed = time.perf_counter() - t_p2

    # Stage 4: Master DB two-layer sync + audit
    print("[STAGE 4] Syncing Base DB -> Private/Public Master DB (replace_fy=['R7']) & auditing...", flush=True)
    etl_stats = sync_base_db_to_master_db(
        base_db_path=base_db,
        private_db_path=master_priv,
        public_db_path=master_pub,
        donors_js_path=donors_js,
        replace_fiscal_years=["R7"],
    )
    audit = _audit_master_dbs(
        master_priv,
        master_pub,
        expected_r6_reports=expected_r6,
        expected_pub_r6_reports=expected_pub_r6,
    )

    total_elapsed = time.perf_counter() - t_start
    total_pages_proc = int(p1_stats.get("processed_in_run", 0)) + int(p2_stats.get("processed_in_run", 0))
    summary = {
        "completed_at": _utc_now(),
        "mode": "pilot" if is_pilot else "production",
        "workers": args.workers,
        "inventory_total_pdfs": records_cnt,
        "pass1": {k: v for k, v in pass1_info.items() if k != "pass1_pdfs"},
        "pass1_count": len(pass1_list),
        "pass1_full_core_count": len(pass1_info["pass1_pdfs"]),
        "pass1_batch_summary": p1_stats,
        "pass1_elapsed_sec": round(p1_elapsed, 2),
        "pass2": {k: v for k, v in pass2_info.items() if k != "pass2_pdfs"},
        "pass2_discovered_count": len(pass2_list),
        "pass2_run_count": len(pass2_run_list),
        "pass2_batch_summary": p2_stats,
        "pass2_elapsed_sec": round(p2_elapsed, 2),
        "master_etl_stats": etl_stats,
        "audit": audit,
        "total_elapsed_sec": round(total_elapsed, 2),
        "total_pages_processed": total_pages_proc,
        "pages_per_sec": round(total_pages_proc / max(0.01, p1_elapsed + p2_elapsed), 3),
    }
    _atomic_write_json(work_dir / "refresh_summary.json", summary)
    print(f"[DONE] summary saved to {work_dir / 'refresh_summary.json'}", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
