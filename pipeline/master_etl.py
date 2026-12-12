# -*- coding: utf-8 -*-
"""
pipeline/master_etl.py - 基本DB (22様式 + v_base_report_summary) → 統合マスターDB (非公開/公開二層) ETL

docs/base_db_table_definitions.md 第5章・第6章に準拠し、
基本DB (`base_reports WHERE is_active = 1`) から下流の統合マスターDB
(`political_funds_private.db` / `political_funds_public.db`)、
配信用 JS (`seijishikin_donors.js`)、および 2 行ヘッダ CSV を一気通貫で生成する。
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple
import unicodedata

from build_r7_download_list import strip_pdf_noise
import donor_name_normalizer as dnn
from extract_expenses import KEIJO_CATEGORIES, SEIJI_CATEGORIES
import member_name_db as mndb
import political_funds_db as pfdb
from .cleansing.name import clean_name
from .entity_id.registry import register_or_get_entity, resolve_entity_id


_PART_SUFFIX_RE = re.compile(
    r"(?:[（(]\s*[０-９\d]+\s*[／/]\s*[０-９\d]+\s*[）)]"
    r"|[（(]その\s*[０-９\d]+[）)]"
    r"|〔[^〕]*(?:収入|支出|表紙|総括)[^〕]*〕)\s*$"
)
_STAGING_ID_SUFFIX_RE = re.compile(r"__\d+$")
_PREF_PREFIX_SPLIT_RE = re.compile(r"^\d{4}_(?:北海道|青森県|岩手県|宮城県|秋田県|山形県|福島県|茨城県|栃木県|群馬県|埼玉県|千葉県|東京都|神奈川県|新潟県|富山県|石川県|福井県|山梨県|長野県|岐阜県|静岡県|愛知県|三重県|滋賀県|京都府|大阪府|兵庫県|奈良県|和歌山県|鳥取県|島根県|岡山県|広島県|山口県|徳島県|香川県|愛媛県|高知県|福岡県|佐賀県|長崎県|熊本県|大分県|宮崎県|鹿児島県|沖縄県|総務省)_")


def _load_seijishikin_overrides_map(overrides_dir: Optional[str] = None) -> Dict[Tuple[str, str], Dict[str, int]]:
    """Load manually verified 5-item summary overrides keyed by (fiscal_year_tag, pdf_filename)."""
    target_dir = (
        Path(overrides_dir)
        if overrides_dir
        else Path(__file__).resolve().parent.parent / "seijishikin_overrides"
    )
    out: Dict[Tuple[str, str], Dict[str, int]] = {}
    if not target_dir.exists():
        return out
    for jpath in sorted(target_dir.glob("*.json")):
        try:
            stem_u = jpath.stem.upper()
            fy_tag = "R6" if "SS2025" in stem_u else ("R7" if "SS2026" in stem_u else "")
            obj = json.loads(jpath.read_text(encoding="utf-8"))
            if not isinstance(obj, dict):
                continue
            for pdf_key, entry in obj.items():
                if not isinstance(entry, dict):
                    continue
                if any(
                    entry.get(k) is None
                    for k in ("carried_over_prev", "income_current_year", "income_total", "expenditure_total", "carried_over_next")
                ):
                    continue
                norm_key = Path(str(pdf_key)).name
                out[(fy_tag, norm_key)] = {
                    "carry_over_prev": int(entry["carried_over_prev"]),
                    "income_current_year": int(entry["income_current_year"]),
                    "total_income": int(entry["income_total"]),
                    "total_expense": int(entry["expenditure_total"]),
                    "carry_over_next": int(entry["carried_over_next"]),
                }
        except Exception:
            continue
    return out


def _strip_benchmark_suffix_filename(pdf_name: Optional[str]) -> str:
    s = Path(str(pdf_name or "")).name
    if not s:
        return ""
    stem = re.sub(r"__\d+$", "", Path(s).stem)
    return f"{stem}{Path(s).suffix}"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_listed_org_name(raw_name: Optional[str]) -> str:
    """ファイル名接頭辞・ベンチマーク __ID 接尾辞・分冊/PDF容量表記を除いた正規団体名を返す。"""
    s = unicodedata.normalize("NFKC", str(raw_name or "")).strip()
    if not s:
        return ""
    s = _STAGING_ID_SUFFIX_RE.sub("", s).strip()
    s = _PREF_PREFIX_SPLIT_RE.sub("", s).strip()
    s = strip_pdf_noise(s)
    s = _PART_SUFFIX_RE.sub("", s).strip()
    return re.sub(r"\s+", " ", s).strip()


def infer_org_category_and_clause(
    cover_row: Optional[Dict[str, Any]],
    org_name: str = "",
    has_politician_link: bool = False,
) -> Tuple[str, Optional[str]]:
    """
    form_01_cover の 0/1 フラグ群から正規 7 区分 (VALID_ORG_CATEGORIES) と適用号数 (law_clause) を判定する。
    ポータル入口ラベル等の非正規値は一切返さない。
    """
    clauses: List[str] = []
    if cover_row:
        if cover_row.get("is_diet_clause_1") == 1:
            clauses.append("1号")
        if cover_row.get("is_diet_clause_2") == 1:
            clauses.append("2号")
        if cover_row.get("is_diet_clause_3") == 1:
            clauses.append("3号")
        if cover_row.get("is_diet_deemed") == 1:
            clauses.append("みなし1号")
    law_clause = "・".join(clauses) if clauses else None

    if cover_row:
        if cover_row.get("is_cat_party") == 1:
            return "政党", law_clause
        if cover_row.get("is_cat_party_branch") == 1:
            return "政党の支部", law_clause
        if cover_row.get("is_cat_fund_org") == 1:
            return "政治資金団体", law_clause
        if cover_row.get("is_cat_law18_2") == 1:
            return "政治資金規正法第18条の2第1項の規定による政治団体", law_clause
        if cover_row.get("is_cat_other_branch") != 1 and cover_row.get("is_cat_other") != 1:
            comp_cov = re.sub(r"\s+", "", unicodedata.normalize("NFKC", org_name or ""))
            if comp_cov.endswith(("支部", "総支部")) and any(kw in comp_cov for _, kws in pfdb.PARTY_MATCH_RULES for kw in kws):
                return "政党の支部", law_clause
        if cover_row.get("is_fund_mgmt_org") == 1:
            return "資金管理団体", law_clause
        if (
            clauses
            or (cover_row.get("diet_candidate_name") or "").strip()
            or (cover_row.get("diet_candidates_json") or "").strip()
        ):
            return "国会議員関係政治団体", law_clause
        if cover_row.get("is_cat_other") == 1 or cover_row.get("is_cat_other_branch") == 1:
            return "その他の政治団体", law_clause

    # カバー欄未判定時の構造的フォールバック（必ず正規 7 区分のみ返す）
    comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", org_name or ""))
    if comp == "国民政治協会":
        return "政治資金団体", law_clause
    if "支部" in comp and any(kw in comp for _, kws in pfdb.PARTY_MATCH_RULES for kw in kws):
        return "政党の支部", law_clause
    if has_politician_link:
        return "国会議員関係政治団体", law_clause
    return "その他の政治団体", law_clause


def _compute_report_verified_status(summary_row: Dict[str, Any]) -> str:
    prev_co = summary_row.get("carry_over_prev")
    cur_inc = summary_row.get("income_current_year")
    tot_inc = summary_row.get("total_income")
    tot_exp = summary_row.get("total_expense")
    next_co = summary_row.get("carry_over_next")

    f2_flags = str(summary_row.get("form02_consistency_flags") or "")
    has_bad_flag = any(
        tag in f2_flags
        for tag in ("SUMMARY_INCOME_MISMATCH", "SUMMARY_CARRYOVER_MISMATCH", "SUSPICIOUS_MULTI_ZERO")
    )
    all5_present = all(v is not None for v in (prev_co, cur_inc, tot_inc, tot_exp, next_co))
    if all5_present and not has_bad_flag:
        if int(prev_co) + int(cur_inc) == int(tot_inc) and int(tot_inc) - int(tot_exp) == int(next_co):
            return "exact"
    if any(v is not None for v in (cur_inc, tot_inc, tot_exp)):
        return "partial"
    return "unverified"


def _copy_entities_to_master(base_conn: sqlite3.Connection, master_conn: sqlite3.Connection) -> Dict[str, int]:
    """基本DB の entities / entity_id_aliases / entity_sequences を統合マスターDBへ同期する。"""
    base_tables = {
        r[0] for r in base_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    copied = {"entities": 0, "aliases": 0}
    if "entity_id_aliases" in base_tables:
        aliases = base_conn.execute(
            "SELECT old_entity_id, new_entity_id, reason, merged_at FROM entity_id_aliases"
        ).fetchall()
        if aliases:
            master_conn.executemany(
                "INSERT OR REPLACE INTO entity_id_aliases(old_entity_id, new_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
                [(r[0], r[1], r[2] or "", r[3]) for r in aliases],
            )
            copied["aliases"] = len(aliases)

    if "entities" in base_tables:
        ents = base_conn.execute("SELECT * FROM entities").fetchall()
        if ents:
            has_priv_col = pfdb._has_column(master_conn, "entities", "private_address_key")
            for er in ents:
                d = dict(er)
                if has_priv_col:
                    master_conn.execute(
                        """
                        INSERT OR REPLACE INTO entities(
                            entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                            occupation, diet_member_id, corporate_number, private_address_key,
                            status, merged_into_id, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            d.get("entity_id"), d.get("entity_type"), d.get("canonical_name"), d.get("entity_key") or "",
                            d.get("prefecture") or "", d.get("pref_code") or "00", d.get("occupation") or "",
                            d.get("diet_member_id") or "", d.get("corporate_number") or "",
                            d.get("private_address_key") or "", d.get("status") or "active",
                            d.get("merged_into_id") or "", d.get("created_at") or _utc_now(), d.get("updated_at") or _utc_now(),
                        ),
                    )
                else:
                    master_conn.execute(
                        """
                        INSERT OR REPLACE INTO entities(
                            entity_id, entity_type, canonical_name, entity_key, prefecture, pref_code,
                            occupation, diet_member_id, corporate_number,
                            status, merged_into_id, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            d.get("entity_id"), d.get("entity_type"), d.get("canonical_name"), d.get("entity_key") or "",
                            d.get("prefecture") or "", d.get("pref_code") or "00", d.get("occupation") or "",
                            d.get("diet_member_id") or "", d.get("corporate_number") or "",
                            d.get("status") or "active", d.get("merged_into_id") or "",
                            d.get("created_at") or _utc_now(), d.get("updated_at") or _utc_now(),
                        ),
                    )
                copied["entities"] += 1

    if "entity_sequences" in base_tables:
        for r in base_conn.execute("SELECT prefix, next_seq FROM entity_sequences").fetchall():
            master_conn.execute(
                "UPDATE entity_sequences SET next_seq = MAX(next_seq, ?) WHERE prefix = ?",
                (int(r[1]), r[0]),
            )
    return copied


def _assign_politician_entity_ids(conn: sqlite3.Connection) -> int:
    """politicians テーブルの全議員へ M... 13桁統合 ID を付与する。"""
    rows = conn.execute(
        "SELECT politician_id, diet_member_id, name, pref_code, COALESCE(entity_id, '') AS entity_id FROM politicians ORDER BY politician_id"
    ).fetchall()
    assigned = 0
    for r in rows:
        if r["entity_id"]:
            continue
        pname = str(r["name"] or "").strip()
        if not pname:
            continue
        dmid = str(r["diet_member_id"] or "").strip()
        cl = clean_name(pname)
        eid = register_or_get_entity(
            conn,
            entity_type="politician",
            canonical_name=cl.cleaned_text or pname,
            entity_key=cl.entity_key or pname.replace(" ", ""),
            diet_member_id=dmid,
            pref_code=str(r["pref_code"] or "00"),
            is_private=True,
        )
        conn.execute("UPDATE politicians SET entity_id = ? WHERE politician_id = ?", (eid, int(r["politician_id"])))
        assigned += 1
    return assigned


def _levenshtein_dist(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]


def _is_edit_dist_one(a: str, b: str) -> bool:
    """編集距離が厳密に 1 かどうかを配列確保なしで高速判定する。"""
    la, lb = len(a), len(b)
    if la == lb:
        for i in range(la):
            if a[i] != b[i]:
                return a[i + 1 :] == b[i + 1 :]
        return False
    if la == lb + 1:
        for i in range(lb):
            if a[i] != b[i]:
                return a[i + 1 :] == b[i:]
        return True
    if lb == la + 1:
        for i in range(la):
            if b[i] != a[i]:
                return b[i + 1 :] == a[i:]
        return True
    return False


_VARIANT_CHAR_TABLE = str.maketrans({
    "髙": "高",
    "﨑": "崎",
    "濱": "浜",
    "濵": "浜",
    "澤": "沢",
    "邊": "辺",
    "邉": "辺",
    "齋": "斉",
    "齊": "斉",
    "斎": "斉",
    "國": "国",
    "廣": "広",
    "惠": "恵",
    "德": "徳",
    "實": "実",
    "眞": "真",
    "榮": "栄",
    "櫻": "桜",
    "龍": "竜",
    "郞": "郎",
    "條": "条",
    "奧": "奥",
    "萬": "万",
    "學": "学",
    "彌": "弥",
    "澁": "渋",
    "邊": "辺",
})

_LOCAL_OFFICE_RE = re.compile(
    r"(?:都道府県|県議|府議|都議|道議|市議|区議|町議|村議|市会|県会|府会|知事|市長|区長|町長|村長)"
)
_DIET_OFFICE_RE = re.compile(
    r"(?:衆議|参議|參議|衆院|参院|衆議完|参議完|衆議員|参議員)"
)


def _norm_person_key(s: Optional[str]) -> str:
    t = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", str(s or "")))
    return t.translate(_VARIANT_CHAR_TABLE)


def _clean_candidate_ocr_noise(cand: Optional[str]) -> List[str]:
    """表紙 OCR の候補氏名末尾の枠線・記号誤読を除いたクリーン候補リストを返す。"""
    raw = unicodedata.normalize("NFKC", str(cand or "")).strip()
    comp = re.sub(r"[\s\u3000]+", "", raw)
    if not comp:
        return []
    out: List[str] = []

    def _add(v: str) -> None:
        v2 = v.strip("_")
        if v2 and len(v2) >= 2 and v2 not in out:
            out.append(v2)

    trimmed = re.sub(r"^[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", comp)
    trimmed = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+$", "", trimmed)
    _add(trimmed)

    # 漢字直後の末尾 '-'/'ー' は縦棒誤読の '一'（例: 山口俊- -> 山口俊一）または記号除去候補
    if re.search(r"[\u4e00-\u9fff][-ー]+$", comp):
        c_ichi = re.sub(r"[-ー]+$", "一", comp)
        c_ichi = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", c_ichi)
        _add(c_ichi)

    # 漢字末尾に枠線由来の 1 文字誤読（ノ/曰/ニ/一/・）が付着したケース
    if len(trimmed) >= 4 and re.search(r"[\u4e00-\u9fff][ノ曰ニ一・]$", trimmed):
        _add(trimmed[:-1])

    # 末尾に全角・半角記号が付着した未処理文字列から記号全除去
    stripped = re.sub(r"[^\w\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]+", "", comp)
    _add(stripped)
    return out


def _is_local_public_office(office_str: Optional[str]) -> bool:
    s = unicodedata.normalize("NFKC", str(office_str or "")).strip()
    if not s:
        return False
    return bool(_LOCAL_OFFICE_RE.search(s)) and not bool(_DIET_OFFICE_RE.search(s))


def _has_party_conflict(org_name: str, pol_party: str) -> bool:
    """団体名に明示政党が含まれる場合、議員所属政党と矛盾するか判定（立憲/公明->中道のみ互換）。"""
    org_party, _ = pfdb._infer_party_from_text(org_name or "")
    p_party = str(pol_party or "").strip()
    if not org_party or not p_party:
        return False
    if org_party == p_party:
        return False
    if org_party in ("立憲", "公明") and p_party == "中道":
        return False
    return True


def _load_soumu_index_meta_lookup(
    member_db: Optional[Dict[str, Any]],
    by_dmid: Dict[str, int],
    exact_norm_names: set,
    giin_root: Optional[str] = None,
) -> Tuple[Dict[str, Tuple[Optional[int], str]], set]:
    """
    総務省公式 index_meta.json（SS20261127 / SS20251128）から
    (1) R7 PDF ファイル名 -> (現職 politician_id or None, 公表候補者名),
    (2) 非現職確定氏名セット（現職に厳密一致しない公表候補者）を構築する。
    """
    root = giin_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r7_meta_path = os.path.join(root, "seijishikin_reports", "SS20261127", "index_meta.json")
    r6_meta_path = os.path.join(root, "seijishikin_reports", "SS20251128", "index_meta.json")

    by_pdf: Dict[str, Tuple[Optional[int], str]] = {}
    non_incumbent: set = set()

    for idx_path, is_r7 in ((r7_meta_path, True), (r6_meta_path, False)):
        if not os.path.exists(idx_path):
            continue
        try:
            with open(idx_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception:
            continue
        for e in payload.get("entries") or []:
            if not isinstance(e, dict):
                continue
            fn = str(e.get("pdf_filename") or "").strip()
            ic = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(e.get("index_candidate_name") or ""))).strip()
            off = str(e.get("office_type") or "")
            h = "衆議院" if "衆議院" in off else ("参議院" if "参議院" in off else None)
            pid_resolved: Optional[int] = None
            if ic and member_db is not None:
                hit = mndb.lookup_member(ic, house=h, db=member_db, allow_furigana=False)
                if hit and str(hit.get("id") or "") in by_dmid:
                    pid_resolved = by_dmid[str(hit["id"])]
            if pid_resolved is None and ic:
                nk = _norm_person_key(ic)
                if nk and nk not in exact_norm_names:
                    non_incumbent.add(re.sub(r"[\s\u3000]+", "", ic))
                    non_incumbent.add(nk)
            if is_r7 and fn:
                by_pdf[fn] = (pid_resolved, ic)

    return by_pdf, non_incumbent


def _build_politician_lookup(
    conn: sqlite3.Connection,
    member_db_path: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, int], Dict[str, Tuple[int, str]], List[Tuple[str, int, str]]]:
    mpath = mndb.DEFAULT_DB_PATH if member_db_path is None else member_db_path
    if not mpath or not os.path.exists(mpath):
        raise FileNotFoundError(
            f"[FAIL-FAST] Required member_name_db.json not found: {mpath}"
        )
    db_obj: Optional[Dict[str, Any]] = mndb.load_member_name_db(mpath)
    if not isinstance(db_obj, dict):
        raise RuntimeError(
            f"[FAIL-FAST] Failed to load valid member_name_db.json object: {mpath}"
        )

    by_dmid: Dict[str, int] = {}
    by_compact_name: Dict[str, Tuple[int, str]] = {}
    kanji_keys: List[Tuple[str, int, str]] = []
    seen_key_pid = set()

    for r in conn.execute("SELECT politician_id, diet_member_id, name, COALESCE(house, '') AS house FROM politicians").fetchall():
        pid = int(r["politician_id"])
        house = str(r["house"] or "")
        if r["diet_member_id"]:
            by_dmid[str(r["diet_member_id"]).strip()] = pid
        cname = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", str(r["name"] or "")))
        if cname:
            by_compact_name[cname] = (pid, str(r["name"] or ""))
            if re.search(r"[\u4e00-\u9fff]", cname) and (cname, pid) not in seen_key_pid:
                kanji_keys.append((cname, pid, house))
                seen_key_pid.add((cname, pid))

    if db_obj:
        for key, entry in (db_obj.get("lookup_index") or {}).items():
            if "|" in key or entry.get("ambiguous"):
                continue
            mtype = str(entry.get("match_type") or "")
            if mtype == "furigana":
                continue
            dmid = str(entry.get("id") or "")
            pid = by_dmid.get(dmid)
            if pid is None:
                continue
            comp_k = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", key))
            if comp_k and re.search(r"[\u4e00-\u9fff]", comp_k) and (comp_k, pid) not in seen_key_pid:
                kanji_keys.append((comp_k, pid, str(entry.get("house") or "")))
                seen_key_pid.add((comp_k, pid))

    return db_obj, by_dmid, by_compact_name, kanji_keys


def _build_politician_meta(
    conn: sqlite3.Connection,
    member_db: Optional[Dict[str, Any]],
    by_dmid: Dict[str, int],
) -> Dict[int, Dict[str, Any]]:
    """politician_id ごとの異体字エイリアス・ふりがな・政党・選挙区都道府県メタ情報を構築する。"""
    meta: Dict[int, Dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT politician_id, diet_member_id, name, COALESCE(furigana, '') AS furigana, "
        "COALESCE(house, '') AS house, COALESCE(party, '') AS party, COALESCE(pref_code, '') AS pref_code "
        "FROM politicians"
    ).fetchall():
        pid = int(r["politician_id"])
        nm = unicodedata.normalize("NFKC", str(r["name"] or "")).strip()
        furi = unicodedata.normalize("NFKC", str(r["furigana"] or "")).strip()
        nm_parts = nm.split()
        furi_parts = furi.split()
        comp_nm = re.sub(r"[\s\u3000]+", "", nm)
        norm_nm = _norm_person_key(nm)
        aliases = {a for a in (comp_nm, norm_nm) if a}
        aliases_norm = {_norm_person_key(a) for a in aliases if a}
        meta[pid] = {
            "pid": pid,
            "dmid": str(r["diet_member_id"] or "").strip(),
            "name": nm,
            "furigana": furi,
            "house": str(r["house"] or ""),
            "party": str(r["party"] or ""),
            "pref_code": str(r["pref_code"] or ""),
            "surname": nm_parts[0] if nm_parts else "",
            "given": nm_parts[1] if len(nm_parts) >= 2 else "",
            "furi_full": "".join(furi_parts),
            "furi_surname": furi_parts[0] if furi_parts else "",
            "furi_given": furi_parts[1] if len(furi_parts) >= 2 else "",
            "aliases": aliases,
            "aliases_norm": {an for an in aliases_norm if an},
        }

    if member_db:
        for key, entry in (member_db.get("lookup_index") or {}).items():
            if "|" in key or entry.get("ambiguous"):
                continue
            if str(entry.get("match_type") or "") == "furigana":
                continue
            pid = by_dmid.get(str(entry.get("id") or ""))
            if pid is None or pid not in meta:
                continue
            ck = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", key))
            nk = _norm_person_key(key)
            if ck:
                meta[pid]["aliases"].add(ck)
            if nk:
                meta[pid]["aliases"].add(nk)
                meta[pid]["aliases_norm"].add(nk)
    return meta


def _synthesize_politician_meta_fallback(
    by_compact_name: Dict[str, Tuple[int, str]],
    kanji_keys: Optional[List[Tuple[str, int, str]]],
) -> Dict[int, Dict[str, Any]]:
    """単体テスト等の軽量呼出し向けに by_compact_name / kanji_keys からメタ辞書を合成する。"""
    meta: Dict[int, Dict[str, Any]] = {}
    for comp, (pid, orig) in by_compact_name.items():
        nm = unicodedata.normalize("NFKC", orig or comp).strip()
        parts = nm.split()
        ent = meta.setdefault(
            pid,
            {
                "pid": pid,
                "dmid": "",
                "name": nm,
                "furigana": "",
                "house": "",
                "party": "",
                "pref_code": "",
                "surname": parts[0] if parts else "",
                "given": parts[1] if len(parts) >= 2 else "",
                "furi_full": "",
                "furi_surname": "",
                "furi_given": "",
                "aliases": set(),
                "aliases_norm": set(),
            },
        )
        if comp:
            nk_c = _norm_person_key(comp)
            ent["aliases"].add(comp)
            ent["aliases"].add(nk_c)
            if nk_c:
                ent["aliases_norm"].add(nk_c)
    for kname, kpid, khouse in kanji_keys or ():
        ent = meta.setdefault(
            kpid,
            {
                "pid": kpid,
                "dmid": "",
                "name": kname,
                "furigana": "",
                "house": khouse or "",
                "party": "",
                "pref_code": "",
                "surname": "",
                "given": "",
                "furi_full": "",
                "furi_surname": "",
                "furi_given": "",
                "aliases": set(),
                "aliases_norm": set(),
            },
        )
        if khouse and not ent["house"]:
            ent["house"] = khouse
        if kname:
            nk_k = _norm_person_key(kname)
            ent["aliases"].add(kname)
            ent["aliases"].add(nk_k)
            if nk_k:
                ent["aliases_norm"].add(nk_k)
    return meta


def _match_member_candidates_from_cover(
    cover_row: Optional[Dict[str, Any]],
    org_name: str,
    member_db: Optional[Dict[str, Any]],
    by_dmid: Dict[str, int],
    by_compact_name: Dict[str, Tuple[int, str]],
    kanji_keys: Optional[List[Tuple[str, int, str]]] = None,
    *,
    politician_meta: Optional[Dict[int, Dict[str, Any]]] = None,
    non_incumbent_names: Optional[set] = None,
    index_meta_by_pdf: Optional[Dict[str, Tuple[Optional[int], str]]] = None,
    source_pdf_names: Sequence[str] = (),
    report_pref_code: str = "",
    norm_to_pid: Optional[Dict[str, int]] = None,
    kanji_keys_norm: Optional[List[Tuple[str, int, str]]] = None,
) -> List[Tuple[int, str, str]]:
    """
    form_01_cover・公式総務省 index_meta・団体名から関連国会議員候補
    [(politician_id, match_status, candidate_name), ...] を抽出する。

    1文字編集距離ファジー照合 (`dist == 1`) については、非現職国会議員・地方議員の誤紐づけを防ぐため、
    公式 index_meta の非現職判定 / ブラックリスト / 政党矛盾 / 団体名矛盾 / 表紙内重複別人 を除外し、
    他フィールドまたは団体名・選挙区による独立裏付けがある場合のみ採用する。
    """
    matches: List[Tuple[int, str, str]] = []
    seen_pids = set()
    pmeta = politician_meta if politician_meta is not None else _synthesize_politician_meta_fallback(by_compact_name, kanji_keys)
    non_inc = non_incumbent_names or set()
    org_comp = re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", org_name or ""))
    org_norm = _norm_person_key(org_name or "")

    if norm_to_pid is None:
        norm_to_pid = {}
        for pid_k, info_k in pmeta.items():
            for nk in info_k.get("aliases_norm") or ():
                if nk and nk not in norm_to_pid:
                    norm_to_pid[nk] = pid_k
            if not info_k.get("aliases_norm"):
                for a in info_k["aliases"]:
                    nk = _norm_person_key(a)
                    if nk and nk not in norm_to_pid:
                        norm_to_pid[nk] = pid_k

    if kanji_keys_norm is None and kanji_keys:
        kanji_keys_norm = [(_norm_person_key(kn), kpid, khouse) for kn, kpid, khouse in kanji_keys]

    # 1. 公式 総務省 SS20261127 index_meta.json が存在する場合は公式公表候補者名を最優先する
    soumu_official_non_incumbent = False
    if index_meta_by_pdf and source_pdf_names:
        for fn in source_pdf_names:
            bn = os.path.basename(str(fn or "").replace("\\", "/")).strip()
            if not bn or bn not in index_meta_by_pdf:
                continue
            off_pid, ic_name = index_meta_by_pdf[bn]
            if off_pid is not None:
                if off_pid not in seen_pids:
                    seen_pids.add(off_pid)
                    matches.append((off_pid, "index_meta_exact", ic_name))
                return matches
            if ic_name:
                soumu_official_non_incumbent = True

    def _house_from_office(off: Optional[str]) -> Optional[str]:
        s = str(off or "")
        if "衆議院" in s:
            return "衆議院"
        if "参議院" in s:
            return "参議院"
        return None

    # 他フィールド裏付け・重複別人チェック用リストを事前に抽出
    cover_field_entries: List[Tuple[str, str, Optional[str], Optional[str]]] = []
    if cover_row:
        dc_json = cover_row.get("diet_candidates_json")
        if dc_json:
            try:
                parsed = json.loads(dc_json)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and item.get("name"):
                            cover_field_entries.append(("dc", str(item["name"]), item.get("office"), "cover_diet_candidates_json"))
            except Exception:
                pass
        if cover_row.get("diet_candidate_name"):
            cover_field_entries.append(("dc", str(cover_row["diet_candidate_name"]), cover_row.get("diet_public_office"), "cover_diet_candidate"))
        if cover_row.get("fund_mgmt_notifier_name"):
            cover_field_entries.append(("fm", str(cover_row["fund_mgmt_notifier_name"]), cover_row.get("fund_mgmt_public_office"), "cover_fund_mgmt_notifier"))
        if cover_row.get("representative_name_raw"):
            cover_field_entries.append(("rep", str(cover_row["representative_name_raw"]), None, "cover_representative"))

    def _resolve_exact_only(cand: str, house_hint: Optional[str] = None) -> Optional[int]:
        nm = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", cand or "")).strip()
        if not nm or len(re.sub(r"\s+", "", nm)) < 2:
            return None
        if member_db is not None:
            hit = mndb.lookup_member(nm, house=house_hint, db=member_db, allow_furigana=False)
            if hit and str(hit.get("id") or "") in by_dmid:
                return by_dmid[str(hit["id"])]
        for cc in _clean_candidate_ocr_noise(cand):
            if member_db is not None:
                hit2 = mndb.lookup_member(cc, house=house_hint, db=member_db, allow_furigana=False)
                if hit2 and str(hit2.get("id") or "") in by_dmid:
                    return by_dmid[str(hit2["id"])]
            if cc in by_compact_name:
                return by_compact_name[cc][0]
            nk = _norm_person_key(cc)
            if nk in norm_to_pid:
                return norm_to_pid[nk]
        return None

    def _org_contains_member_strong(pid_cand: int) -> bool:
        info = pmeta.get(pid_cand)
        if not info:
            return False
        aliases_norm_set = info.get("aliases_norm") or {_norm_person_key(a) for a in info["aliases"]}
        for an in aliases_norm_set:
            if len(an) >= 3 and an in org_norm:
                return True
        ff = info.get("furi_full") or ""
        if len(ff) >= 4 and ff in org_comp:
            return True
        sur = _norm_person_key(info.get("surname") or "")
        fg = info.get("furi_given") or ""
        fs = info.get("furi_surname") or ""
        if fg and len(fg) >= 2 and ((sur and sur in org_norm) or (len(fs) >= 2 and fs in org_comp)) and fg in org_comp:
            return True
        return False

    def _is_corroborated_fuzzy_match(
        pid_cand: int,
        field_tag: str,
        field_idx: int,
        cand_clean: str,
        *,
        is_anagram: bool,
    ) -> bool:
        info = pmeta.get(pid_cand)
        if not info:
            return False
        aliases_norm = info.get("aliases_norm") or {_norm_person_key(a) for a in info["aliases"] if a}
        cand_norm = _norm_person_key(cand_clean)
        org_confirms_strong = _org_contains_member_strong(pid_cand)

        # (A) 政党矛盾ガード
        if _has_party_conflict(org_name, info.get("party") or ""):
            return False

        # (A2) 団体名が「姓＋ひらがな名＋後援会等」を含み、議員のふりがな名と不一致なら同姓別人の団体として拒否（例: 木村まさお後援会 ≠ 木村義雄[よしお]）
        sur_norm_chk = _norm_person_key(info.get("surname") or "")
        furi_given_chk = str(info.get("furi_given") or "").strip()
        if sur_norm_chk and len(furi_given_chk) >= 2 and sur_norm_chk in org_norm:
            m_kana_given = re.search(
                re.escape(sur_norm_chk)
                + r"([ぁ-ん]{2,8})(?:後援会|政経|政治|を育てる|と未来|連合会|支部|の会|事務所|フォーラム)",
                org_norm,
            )
            if m_kana_given and m_kana_given.group(1) != furi_given_chk:
                return False

        # (B) 総務省公式SS20261127で非現職と確定しているPDFではファジー転用を遮断
        if soumu_official_non_incumbent:
            return False

        # (C) 表紙の representative 単独では無裏付け dist=1 を行わない（4文字以上アナグラム・団体名強一致・1文字重複OCR挿入を除く）
        is_dup_char_ocr = (
            len(cand_norm) >= 4
            and any(
                len(cand_norm) == len(a) + 1
                and any(
                    (cand_norm[:i] + cand_norm[i + 1:]) == a and cand_norm[i] in a
                    for i in range(len(cand_norm))
                )
                for a in aliases_norm
            )
        )
        if field_tag == "rep" and not is_anagram and not org_confirms_strong and not is_dup_char_ocr:
            return False

        # (D) 汎用敬称・短小ノイズ ('〇〇氏' 等) を dist=1 から除外
        if cand_norm.endswith("氏") and len(cand_norm) <= 3:
            return False

        # (E) 1文字欠落（連続部分文字列）は本人氏名欠落の可能性が高い
        is_missing_char_substring = (
            len(cand_norm) >= 2
            and any(len(a) == len(cand_norm) + 1 and cand_norm in a for a in aliases_norm)
        )

        # (F) 既知の非現職ブラックリスト一致時は、団体名強一致かつ欠落部分文字列でない限り拒否
        if (cand_clean in non_inc or cand_norm in non_inc) and cand_norm not in aliases_norm:
            if not (org_confirms_strong and is_missing_char_substring):
                return False

        # (G) 団体名が非エイリアスの cand_clean をそのまま含むなら別人団体として拒否（単なる1文字欠落＋団体名強一致は許容）
        if len(cand_norm) >= 3 and cand_norm in org_norm and cand_norm not in aliases_norm:
            if not org_confirms_strong:
                return False

        if is_anagram:
            # 4文字以上アナグラムは情報量が高いため矛盾チェック通過＋非別人重複で採用
            return True

        # (H) 別フィールドとの照合・重複別人チェック
        other_exact_or_ana = False
        other_diff_ocr = False
        other_supplies_missing = False
        same_non_incumbent_count = 0

        for idx_o, (_otag, oval, _ooff, _ostatus) in enumerate(cover_field_entries):
            if idx_o == field_idx:
                continue
            ep = _resolve_exact_only(oval, _house_from_office(_ooff))
            if ep == pid_cand:
                other_exact_or_ana = True
                break
            for oc_raw in _clean_candidate_ocr_noise(oval):
                oc_norm = _norm_person_key(oc_raw)
                if not oc_norm:
                    continue
                if any(len(a) >= 4 and len(oc_norm) == len(a) and sorted(oc_norm) == sorted(a) for a in aliases_norm):
                    other_exact_or_ana = True
                    break
                if oc_norm == cand_norm or (len(oc_norm) == len(cand_norm) and sorted(oc_norm) == sorted(cand_norm)):
                    same_non_incumbent_count += 1
                elif len(oc_norm) >= 2 and any(oc_norm in a and oc_norm not in cand_norm for a in aliases_norm):
                    other_supplies_missing = True
                elif 3 <= len(oc_norm) <= 6 and any(abs(len(oc_norm) - len(a)) <= 1 and _is_edit_dist_one(oc_norm, a) for a in aliases_norm):
                    other_diff_ocr = True
            if other_exact_or_ana:
                break

        # 2フィールド以上が完全に同じ別人名（非欠落）を示している場合は実在の別人として拒否
        if same_non_incumbent_count > 0 and not org_confirms_strong and not is_missing_char_substring:
            return False

        if other_exact_or_ana or other_diff_ocr or other_supplies_missing or org_confirms_strong or is_dup_char_ocr:
            return True

        # (I) 団体名に下の名前 (len>=2) が含まれる場合の裏付け（英俊会・鷹之政経フォーラム等）
        given_norm = _norm_person_key(info.get("given") or "")
        if given_norm and len(given_norm) >= 2 and given_norm in org_norm:
            return True

        # (J) 明示的な国会議員候補者欄 (`dc`) で届出県・議員拠点県が一致し、姓または3文字以上連続部が一致
        pol_pref = str(info.get("pref_code") or "").zfill(2) if info.get("pref_code") else ""
        rep_pref = str(report_pref_code or "").zfill(2) if report_pref_code else ""
        if field_tag == "dc" and pol_pref and rep_pref and pol_pref != "00" and rep_pref != "00" and pol_pref == rep_pref:
            sur_norm = _norm_person_key(info.get("surname") or "")
            if is_missing_char_substring or (sur_norm and len(sur_norm) >= 2 and (sur_norm in cand_norm or cand_norm in sur_norm)):
                return True
            if given_norm and len(given_norm) >= 2 and given_norm in cand_norm:
                return True

        # (K) 公式名にかな表記を含む難読氏名議員（例: かまやち 敏 / 釜萢敏 -> 釜蒲敏）で、国会議員公職欄明示・重複矛盾ゼロ時
        if field_tag == "dc" and 0 <= field_idx < len(cover_field_entries) and same_non_incumbent_count == 0:
            foff_str = unicodedata.normalize("NFKC", str(cover_field_entries[field_idx][2] or ""))
            if _DIET_OFFICE_RE.search(foff_str) and any(
                re.search(r"[\u3040-\u309f\u30a0-\u30ff]", a) for a in aliases_norm
            ):
                return True

        return False

    def _resolve_name(
        cand: str,
        house_hint: Optional[str] = None,
        *,
        field_tag: str = "dc",
        field_idx: int = -1,
        allow_fuzzy: bool = True,
        allow_anagram: bool = False,
    ) -> Optional[int]:
        exact_pid = _resolve_exact_only(cand, house_hint=house_hint)
        if exact_pid is not None:
            return exact_pid
        if not allow_fuzzy:
            return None

        cleaned_list = _clean_candidate_ocr_noise(cand)
        if not cleaned_list:
            return None
        comp = cleaned_list[0]
        comp_norm = _norm_person_key(comp)
        if not (3 <= len(comp_norm) <= 6 and re.search(r"[\u4e00-\u9fff]", comp_norm)):
            return None

        # 4文字以上の唯一アナグラム
        if allow_anagram and len(comp_norm) >= 4 and kanji_keys_norm:
            sorted_c = sorted(comp_norm)
            len_c = len(comp_norm)
            ana_pids = set()
            for kn, kpid, khouse in kanji_keys_norm:
                if len(kn) == len_c and sorted(kn) == sorted_c:
                    if house_hint and khouse and house_hint != khouse:
                        continue
                    ana_pids.add(kpid)
            if len(ana_pids) == 1:
                cand_pid = next(iter(ana_pids))
                if _is_corroborated_fuzzy_match(cand_pid, field_tag, field_idx, comp, is_anagram=True):
                    return cand_pid

        # 1文字編集距離（厳格裏付けありの場合のみ）
        if kanji_keys_norm:
            dist1_pids = set()
            len_c = len(comp_norm)
            for kn, kpid, khouse in kanji_keys_norm:
                if abs(len_c - len(kn)) > 1:
                    continue
                if _is_edit_dist_one(comp_norm, kn):
                    if house_hint and khouse and house_hint != khouse:
                        continue
                    dist1_pids.add(kpid)
            if len(dist1_pids) == 1:
                cand_pid = next(iter(dist1_pids))
                if _is_corroborated_fuzzy_match(cand_pid, field_tag, field_idx, comp, is_anagram=False):
                    return cand_pid

        return None

    for idx_f, (ftag, cname, foff, mstatus) in enumerate(cover_field_entries):
        if ftag in ("dc", "fm") and _is_local_public_office(foff):
            continue
        pid = _resolve_name(
            cname,
            _house_from_office(foff),
            field_tag=ftag,
            field_idx=idx_f,
            allow_fuzzy=True,
            allow_anagram=True,
        )
        if pid is not None and pid not in seen_pids:
            seen_pids.add(pid)
            matches.append((pid, mstatus, cname))

    if not matches and org_name:
        name_hits: List[Tuple[int, int, str]] = []
        seen_hit_pids = set()
        for nk, pid_n in norm_to_pid.items():
            if len(nk) >= 3 and nk in org_norm and pid_n not in seen_hit_pids:
                orig_nm = pmeta[pid_n]["name"] if pid_n in pmeta else nk
                name_hits.append((len(nk), pid_n, orig_nm))
                seen_hit_pids.add(pid_n)
        if not name_hits and kanji_keys_norm:
            for kn_norm, kpid, _khouse in kanji_keys_norm:
                if len(kn_norm) >= 3 and kn_norm in org_norm and kpid not in seen_hit_pids:
                    orig_nm = pmeta[kpid]["name"] if kpid in pmeta else kn_norm
                    name_hits.append((len(kn_norm), kpid, orig_nm))
                    seen_hit_pids.add(kpid)
        if len(name_hits) == 1:
            _, pid, orig_name = name_hits[0]
            if pid not in seen_pids:
                seen_pids.add(pid)
                matches.append((pid, "org_name_member_match", orig_name))

    return matches


def _infer_donor_type(raw_cat: Optional[str], entity_id: str, name: str) -> str:
    s = unicodedata.normalize("NFKC", str(raw_cat or "")).strip()
    if "政治団体" in s or "政党" in s:
        return "政治団体"
    if "法人" in s or "その他の団体" in s:
        return "法人その他の団体"
    if "個人" in s:
        base_t = "個人"
    elif entity_id.startswith("D"):
        base_t = "政治団体"
    elif entity_id.startswith("U") or (len(entity_id) == 13 and entity_id.isdigit()):
        base_t = "法人その他の団体"
    elif entity_id.startswith(("P", "M")):
        base_t = "個人"
    else:
        nm_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))
        if any(k in nm_comp for k in ("株式会社", "有限会社", "合同会社", "一般社団法人", "一般財団法人", "労働組合", "組合", "協議会", "協会", "(株)", "㈱")):
            base_t = "法人その他の団体"
        elif any(k in nm_comp for k in ("後援会", "支部", "政党", "政治連盟", "連盟", "政治団体")):
            base_t = "政治団体"
        else:
            base_t = "個人"

    # Guard against corporate/org suffix leaking into 個人 (matches test_public_db_numeric_and_date_integrity #4)
    nm_comp = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))
    if base_t == "個人":
        if pfdb._CORP_RECIPIENT_RE.search(nm_comp) or clean_name(nm_comp).extra.get("is_organization"):
            if pfdb._POLITICAL_RECIPIENT_RE.search(nm_comp) or any(
                k in nm_comp for k in ("後援会", "支部", "政党", "政治団体", "連盟", "研究会", "研究所", "懇話会", "懇和会", "同友会", "部会", "みんなの会")
            ):
                return "政治団体"
            return "法人その他の団体"
        if pfdb._POLITICAL_RECIPIENT_RE.search(nm_comp):
            return "政治団体"
    return base_t


def _normalize_expense_category(exp_group: str, raw_cat: Optional[str]) -> str:
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(raw_cat or "")))
    if exp_group == "経常経費":
        if "人件" in s:
            return "人件費"
        if "光熱" in s or "水費" in s:
            return "光熱水費"
        if "備品" in s or "消耗品" in s:
            return "備品・消耗品費"
        return "事務所費"
    if "選挙" in s:
        return "選挙関係費"
    if "機関紙" in s or "宣伝" in s or "パーティ" in s or "事業費" in s:
        return "機関紙誌の発行その他の事業費"
    if "調査" in s or "研究" in s:
        return "調査研究費"
    if "寄附" in s or "交付金" in s:
        return "寄附・交付金"
    if "その他の経費" in s or "その他経費" in s or "の他の経費" in s:
        return "その他の経費"
    if "組織" in s:
        return "組織活動費"
    return "その他の経費" if not s else "組織活動費"


def _load_entity_alias_cache(conn: sqlite3.Connection) -> Dict[str, str]:
    alias_map: Dict[str, str] = {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "entity_id_aliases" in tables:
        for r in conn.execute("SELECT old_entity_id, new_entity_id FROM entity_id_aliases").fetchall():
            old_id = str(r[0] or "").strip()
            new_id = str(r[1] or "").strip()
            if old_id and new_id:
                alias_map[old_id] = new_id
    if "entities" in tables:
        for r in conn.execute("SELECT entity_id, merged_into_id FROM entities WHERE COALESCE(merged_into_id, '') != ''").fetchall():
            eid = str(r[0] or "").strip()
            merged = str(r[1] or "").strip()
            if eid and merged and eid not in alias_map:
                alias_map[eid] = merged
    return alias_map


def _resolve_entity_id_cached(raw_eid: str, alias_map: Dict[str, str]) -> str:
    cur = str(raw_eid or "").strip()
    if not cur:
        return ""
    seen = {cur}
    for _ in range(16):
        nxt = alias_map.get(cur)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        cur = nxt
    return cur


def _load_donor_cache(conn: sqlite3.Connection, has_full_addr: bool) -> Dict[str, Any]:
    by_eid: Dict[str, int] = {}
    by_key: Dict[str, int] = {}
    rows: Dict[int, Dict[str, str]] = {}
    full_col = "COALESCE(full_address, '') AS full_address" if has_full_addr else "'' AS full_address"
    for r in conn.execute(
        f"""SELECT donor_id, COALESCE(donor_key, '') AS donor_key, {full_col},
                   COALESCE(office_address, '') AS office_address,
                   COALESCE(prefecture, '不明') AS prefecture,
                   COALESCE(occupation_raw, '') AS occupation_raw,
                   COALESCE(occupation_category, 'その他・不明') AS occupation_category,
                   COALESCE(entity_id, '') AS entity_id,
                   COALESCE(source_pdf_name, '') AS source_pdf_name,
                   COALESCE(org_source_pdf_name, '') AS org_source_pdf_name
              FROM donors ORDER BY donor_id"""
    ).fetchall():
        did = int(r[0])
        dkey = str(r[1] or "")
        eid = str(r[7] or "")
        rows[did] = {
            "full_address": str(r[2] or ""),
            "office_address": str(r[3] or ""),
            "prefecture": str(r[4] or "不明"),
            "occupation_raw": str(r[5] or ""),
            "occupation_category": str(r[6] or "その他・不明"),
            "entity_id": eid,
            "source_pdf_name": str(r[8] or ""),
            "org_source_pdf_name": str(r[9] or ""),
        }
        if eid and eid not in by_eid:
            by_eid[eid] = did
        if dkey and dkey not in by_key:
            by_key[dkey] = did
    return {"by_eid": by_eid, "by_key": by_key, "rows": rows}


def _resolve_donor_id(
    conn: sqlite3.Connection,
    *,
    donor_type: str,
    donor_name: str,
    raw_addr: str,
    pref: str,
    occ_raw: str,
    occ_cat: str,
    raw_donor_type: str,
    raw_donor_name: str,
    org_occ_raw: str,
    src_pdf: str,
    org_src_pdf: str,
    entity_id: str,
    has_full_addr: Optional[bool] = None,
    donor_cache: Optional[Dict[str, Any]] = None,
) -> int:
    if has_full_addr is None:
        has_full_addr = pfdb._has_column(conn, "donors", "full_address")
    off_addr = raw_addr if donor_type != "個人" else ""

    existing_id: Optional[int] = None
    dkey = pfdb.make_donor_key(donor_type, donor_name, full_address=raw_addr, prefecture=pref)

    if donor_cache is not None:
        if entity_id:
            existing_id = donor_cache["by_eid"].get(entity_id)
        if existing_id is None:
            existing_id = donor_cache["by_key"].get(dkey)
    else:
        if entity_id:
            row_e = conn.execute(
                "SELECT donor_id FROM donors WHERE entity_id = ? LIMIT 1",
                (entity_id,),
            ).fetchone()
            if row_e:
                existing_id = int(row_e[0])
        if existing_id is None:
            row_k = conn.execute("SELECT donor_id FROM donors WHERE donor_key = ? LIMIT 1", (dkey,)).fetchone()
            if row_k:
                existing_id = int(row_k[0])

    if existing_id is not None:
        if donor_cache is not None:
            cur_row = donor_cache["rows"].get(existing_id)
            if cur_row is not None:
                needs_update = (
                    (has_full_addr and cur_row["full_address"] == "" and raw_addr != "")
                    or (donor_type != "個人" and cur_row["office_address"] == "" and off_addr != "")
                    or (cur_row["prefecture"] == "不明" and pref != "不明")
                    or (cur_row["occupation_raw"] == "" and occ_raw != "")
                    or (cur_row["occupation_category"] == "その他・不明" and occ_cat != "その他・不明")
                    or (cur_row["entity_id"] == "" and entity_id != "")
                    or (cur_row["source_pdf_name"] == "" and src_pdf != "")
                    or (cur_row["org_source_pdf_name"] == "" and org_src_pdf != "")
                )
                if not needs_update:
                    return existing_id
        if has_full_addr:
            conn.execute(
                """UPDATE donors
                      SET full_address = CASE WHEN COALESCE(full_address, '') = '' THEN ? ELSE full_address END,
                          office_address = CASE WHEN ? != '個人' AND COALESCE(office_address, '') = '' THEN ? ELSE office_address END,
                          prefecture = CASE WHEN prefecture = '不明' THEN ? ELSE prefecture END,
                          occupation_raw = CASE WHEN occupation_raw = '' THEN ? ELSE occupation_raw END,
                          occupation_category = CASE WHEN occupation_category = 'その他・不明' THEN ? ELSE occupation_category END,
                          entity_id = CASE WHEN COALESCE(entity_id, '') = '' THEN ? ELSE entity_id END,
                          source_pdf_name = CASE WHEN COALESCE(source_pdf_name, '') = '' THEN ? ELSE source_pdf_name END,
                          org_source_pdf_name = CASE WHEN COALESCE(org_source_pdf_name, '') = '' THEN ? ELSE org_source_pdf_name END
                    WHERE donor_id = ?""",
                (raw_addr, donor_type, off_addr, pref, occ_raw, occ_cat, entity_id, src_pdf, org_src_pdf, existing_id),
            )
        else:
            conn.execute(
                """UPDATE donors
                      SET office_address = CASE WHEN ? != '個人' AND COALESCE(office_address, '') = '' THEN ? ELSE office_address END,
                          prefecture = CASE WHEN prefecture = '不明' THEN ? ELSE prefecture END,
                          occupation_raw = CASE WHEN occupation_raw = '' THEN ? ELSE occupation_raw END,
                          occupation_category = CASE WHEN occupation_category = 'その他・不明' THEN ? ELSE occupation_category END,
                          entity_id = CASE WHEN COALESCE(entity_id, '') = '' THEN ? ELSE entity_id END,
                          source_pdf_name = CASE WHEN COALESCE(source_pdf_name, '') = '' THEN ? ELSE source_pdf_name END,
                          org_source_pdf_name = CASE WHEN COALESCE(org_source_pdf_name, '') = '' THEN ? ELSE org_source_pdf_name END
                    WHERE donor_id = ?""",
                (donor_type, off_addr, pref, occ_raw, occ_cat, entity_id, src_pdf, org_src_pdf, existing_id),
            )
        if donor_cache is not None and existing_id in donor_cache["rows"]:
            cr = donor_cache["rows"][existing_id]
            if has_full_addr and cr["full_address"] == "" and raw_addr:
                cr["full_address"] = raw_addr
            if donor_type != "個人" and cr["office_address"] == "" and off_addr:
                cr["office_address"] = off_addr
            if cr["prefecture"] == "不明" and pref:
                cr["prefecture"] = pref
            if cr["occupation_raw"] == "" and occ_raw:
                cr["occupation_raw"] = occ_raw
            if cr["occupation_category"] == "その他・不明" and occ_cat:
                cr["occupation_category"] = occ_cat
            if cr["entity_id"] == "" and entity_id:
                cr["entity_id"] = entity_id
                donor_cache["by_eid"].setdefault(entity_id, existing_id)
            if cr["source_pdf_name"] == "" and src_pdf:
                cr["source_pdf_name"] = src_pdf
            if cr["org_source_pdf_name"] == "" and org_src_pdf:
                cr["org_source_pdf_name"] = org_src_pdf
        return existing_id

    if has_full_addr:
        cur = conn.execute(
            """INSERT INTO donors
                   (donor_key, donor_type, donor_name, full_address, office_address, prefecture,
                    occupation_raw, occupation_category, org_donor_type, org_donor_name, org_occupation_raw,
                    source_pdf_name, org_source_pdf_name, entity_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dkey, donor_type, donor_name, raw_addr, off_addr, pref,
                occ_raw, occ_cat, raw_donor_type, raw_donor_name, org_occ_raw,
                src_pdf, org_src_pdf, entity_id,
            ),
        )
    else:
        cur = conn.execute(
            """INSERT INTO donors
                   (donor_key, donor_type, donor_name, office_address, prefecture,
                    occupation_raw, occupation_category, org_donor_type, org_donor_name, org_occupation_raw,
                    source_pdf_name, org_source_pdf_name, entity_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                dkey, donor_type, donor_name, off_addr, pref,
                occ_raw, occ_cat, raw_donor_type, raw_donor_name, org_occ_raw,
                src_pdf, org_src_pdf, entity_id,
            ),
        )
    new_id = int(cur.lastrowid)
    if donor_cache is not None:
        donor_cache["rows"][new_id] = {
            "full_address": raw_addr if has_full_addr else "",
            "office_address": off_addr,
            "prefecture": pref,
            "occupation_raw": occ_raw,
            "occupation_category": occ_cat,
            "entity_id": entity_id,
            "source_pdf_name": src_pdf,
            "org_source_pdf_name": org_src_pdf,
        }
        donor_cache["by_key"].setdefault(dkey, new_id)
        if entity_id:
            donor_cache["by_eid"].setdefault(entity_id, new_id)
    return new_id


def sync_base_db_to_master_db(
    base_db_path: str,
    private_db_path: str,
    public_db_path: Optional[str] = None,
    *,
    data_js_path: Optional[str] = pfdb.DEFAULT_DATA_JS,
    pages_csv_path: Optional[str] = pfdb.DEFAULT_PAGES_CSV,
    member_db_path: Optional[str] = None,
    donors_js_path: Optional[str] = None,
    export_csv_dir: Optional[str] = None,
    export_private_csv_dir: Optional[str] = None,
    require_complete_parts: bool = True,
    linked_or_parsed_only: bool = True,
    address_resolver: Optional[Any] = None,
    replace_fiscal_years: Optional[Sequence[str]] = None,
    overrides_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """
    基本DB (`base.db`) から統合マスターDB（非公開 `private.db` / 公開 `public.db`）を生成・同期する。

    - `base_reports WHERE is_active = 1` のみを採用し、`is_active = 0` の訂正前旧版を除外する。
    - `require_complete_parts=True` 時は分冊揃い＋未完了ページ0件の報告書のみ昇格する。
    - 同一団体・他年度（例：既存の R6 データ）は非破壊で保持し、当該年度分のみ冪等置換する。
    - `entities`・`entity_id_aliases` を同期し、`resolve_entity_id()` による推移解決を適用する。
    """
    if not os.path.exists(base_db_path):
        raise FileNotFoundError(f"基本DBが見つかりません: {base_db_path}")
    if data_js_path is not None:
        if not str(data_js_path).strip() or not os.path.exists(data_js_path):
            raise FileNotFoundError(
                f"[FAIL-FAST] Required data.js not found: {data_js_path}"
            )
    if pages_csv_path is not None:
        if not str(pages_csv_path).strip() or not os.path.exists(pages_csv_path):
            raise FileNotFoundError(
                f"[FAIL-FAST] Required pages CSV not found: {pages_csv_path}"
            )
    mpath_check = mndb.DEFAULT_DB_PATH if member_db_path is None else member_db_path
    if not mpath_check or not os.path.exists(mpath_check):
        raise FileNotFoundError(
            f"[FAIL-FAST] Required member_name_db.json not found: {mpath_check}"
        )

    b_conn = sqlite3.connect(base_db_path, timeout=30.0)
    b_conn.row_factory = sqlite3.Row
    p_conn = pfdb.init_db(private_db_path, is_private=True)

    stats: Dict[str, Any] = {
        "reports_synced": 0,
        "reports_deleted_inactive": 0,
        "reports_purged_replaced_fy": 0,
        "overrides_applied": 0,
        "donor_overrides_applied": 0,
        "skipped_inactive": 0,
        "skipped_incomplete": 0,
        "organizations_upserted": 0,
        "politician_links": 0,
        "party_links": 0,
        "income_details": 0,
        "expense_details": 0,
        "expense_other_aggregates": 0,
        "entities_copied": 0,
        "politicians_with_entity_id": 0,
        "missing_source_url": 0,
    }

    seijishikin_overrides_map = _load_seijishikin_overrides_map(overrides_dir)
    donor_override_resolver = dnn.DonorDictionaryResolver(
        org_dict={},
        alias_dict=dnn.load_donor_aliases(),
        overrides=dnn.load_donor_overrides(),
    )
    norm_replace_fys = [
        pfdb._normalize_fiscal_year(y, default="R7")
        for y in (replace_fiscal_years or ())
        if str(y or "").strip()
    ]

    try:
        with p_conn:
            pfdb.seed_prefectures(p_conn)
            if data_js_path is not None:
                pfdb.sync_politicians_from_data_js(p_conn, data_js_path)
            pfdb.seed_parties(p_conn)
            if pages_csv_path is not None:
                pfdb.sync_source_urls_from_csv(p_conn, pages_csv_path)

            if norm_replace_fys:
                ph = ",".join("?" for _ in norm_replace_fys)
                rep_sub = f"SELECT report_id FROM reports WHERE fiscal_year IN ({ph})"
                p_conn.execute(f"DELETE FROM income_details WHERE report_id IN ({rep_sub})", norm_replace_fys)
                p_conn.execute(f"DELETE FROM expense_details WHERE report_id IN ({rep_sub})", norm_replace_fys)
                del_rep = p_conn.execute(f"DELETE FROM reports WHERE fiscal_year IN ({ph})", norm_replace_fys)
                stats["reports_purged_replaced_fy"] += int(del_rep.rowcount or 0)
                p_conn.execute(
                    f"DELETE FROM organization_politician_links WHERE fiscal_year IN ({ph})",
                    norm_replace_fys,
                )

            ent_res = _copy_entities_to_master(b_conn, p_conn)
            stats["entities_copied"] = ent_res["entities"]
            stats["politicians_with_entity_id"] = _assign_politician_entity_ids(p_conn)

        member_db, by_dmid, by_compact_name, kanji_keys = _build_politician_lookup(p_conn, member_db_path=member_db_path)
        politician_meta = _build_politician_meta(p_conn, member_db, by_dmid)
        norm_to_pid_cache: Dict[str, int] = {}
        for pid_k, pinfo in politician_meta.items():
            for nk in pinfo.get("aliases_norm") or ():
                if nk and nk not in norm_to_pid_cache:
                    norm_to_pid_cache[nk] = pid_k
        kanji_keys_norm_cache: List[Tuple[str, int, str]] = [
            (_norm_person_key(kname), kpid, khouse) for kname, kpid, khouse in kanji_keys
        ]
        exact_norm_names = set(norm_to_pid_cache.keys())
        if len(politician_meta) >= 50:
            index_meta_by_pdf, non_incumbent_names = _load_soumu_index_meta_lookup(
                member_db, by_dmid, exact_norm_names
            )
        else:
            index_meta_by_pdf, non_incumbent_names = {}, set()

        alias_cache = _load_entity_alias_cache(p_conn)
        has_full_addr = pfdb._has_column(p_conn, "donors", "full_address")
        has_inc_addr = pfdb._has_column(p_conn, "income_details", "payer_address")
        has_exp_addr = pfdb._has_column(p_conn, "expense_details", "payee_address")
        donor_cache = _load_donor_cache(p_conn, has_full_addr)

        base_summaries = [
            dict(r)
            for r in b_conn.execute(
                """SELECT v.*
                     FROM v_base_report_summary v
                     JOIN base_reports br ON br.report_uid = v.report_uid
                    ORDER BY v.fiscal_year ASC, v.pref_code ASC, v.report_uid ASC"""
            ).fetchall()
        ]
        cover_by_uid = {
            int(r["report_uid"]): dict(r)
            for r in b_conn.execute("SELECT * FROM form_01_cover").fetchall()
        }
        pf_by_uid: Dict[int, List[Dict[str, str]]] = {}
        for r_pf in b_conn.execute(
            "SELECT report_uid, file_path, source_pdf_url FROM pdf_files ORDER BY report_uid ASC, part_no ASC, file_id ASC"
        ).fetchall():
            pf_by_uid.setdefault(int(r_pf["report_uid"]), []).append(
                {
                    "file_path": str(r_pf["file_path"] or ""),
                    "source_pdf_url": str(r_pf["source_pdf_url"] or ""),
                }
            )

        active_keys = set()
        for sr in base_summaries:
            uid = int(sr["report_uid"])
            pref_code = str(sr.get("pref_code") or "00").zfill(2)
            norm_fy = pfdb._normalize_fiscal_year(sr.get("fiscal_year"), default="R7")
            cov = cover_by_uid.get(uid)
            part_cnt = int(sr.get("part_count") or 0)
            exp_parts = int(sr.get("expected_parts") or 1)
            raw_org_cand = (
                (cov.get("org_name_raw") if (cov and part_cnt <= 1 and exp_parts <= 1) else None)
                or sr.get("org_name_listed")
                or (cov.get("org_name_raw") if cov else None)
                or ""
            )
            org_name = _clean_listed_org_name(raw_org_cand)
            if sr.get("is_active") == 1 and org_name:
                active_keys.add((org_name, pref_code, norm_fy))

        eligible_reports: List[Tuple[Dict[str, Any], Optional[Dict[str, Any]], str, str, str, int, List[Tuple[int, str, str]], str]] = []
        with p_conn:
            for sr in base_summaries:
                uid = int(sr["report_uid"])
                pref_code = str(sr.get("pref_code") or "00").zfill(2)
                norm_fy = pfdb._normalize_fiscal_year(sr.get("fiscal_year"), default="R7")
                cov = cover_by_uid.get(uid)
                part_cnt = int(sr.get("part_count") or 0)
                exp_parts = int(sr.get("expected_parts") or 1)
                pending_cnt = int(sr.get("pending_page_count") or 0)
                raw_org_cand = (
                    (cov.get("org_name_raw") if (cov and part_cnt <= 1 and exp_parts <= 1) else None)
                    or sr.get("org_name_listed")
                    or (cov.get("org_name_raw") if cov else None)
                    or ""
                )
                org_name = _clean_listed_org_name(raw_org_cand)
                if not org_name:
                    continue

                if int(sr.get("is_active") or 0) != 1:
                    stats["skipped_inactive"] += 1
                    if (org_name, pref_code, norm_fy) not in active_keys:
                        row_old_org = p_conn.execute(
                            "SELECT org_id FROM organizations WHERE org_name = ? AND pref_code = ?",
                            (org_name, pref_code),
                        ).fetchone()
                        if row_old_org:
                            del_cur = p_conn.execute(
                                "DELETE FROM reports WHERE org_id = ? AND fiscal_year = ?",
                                (int(row_old_org[0]), norm_fy),
                            )
                            stats["reports_deleted_inactive"] += int(del_cur.rowcount or 0)
                    continue

                if require_complete_parts and (part_cnt < exp_parts or pending_cnt > 0):
                    stats["skipped_incomplete"] += 1
                    continue

                pf_list = pf_by_uid.get(uid) or []
                rep_pf = pf_list[0] if pf_list else None
                local_pdf = str(rep_pf["file_path"] or "") if rep_pf else ""
                pdf_url = ""
                for pfi in pf_list:
                    cand_url = str(pfi.get("source_pdf_url") or "").strip()
                    if cand_url.startswith(("http://", "https://")):
                        pdf_url = cand_url
                        break
                if not pdf_url:
                    from .base_db import lookup_download_list_url
                    for pfi in pf_list:
                        cand_path = str(pfi.get("file_path") or "").strip()
                        if cand_path:
                            pdf_url = lookup_download_list_url(cand_path)
                            if pdf_url:
                                break
                if not pdf_url:
                    stats["missing_source_url"] += 1
                    if stats["missing_source_url"] <= 20:
                        print(f"[WARN] missing source_pdf_url: {org_name} {local_pdf}", flush=True)
                src_pdf = pfdb.extract_pdf_filename(local_pdf, pdf_url) or f"{org_name}.pdf"
                org_src_pdf = pfdb.extract_org_pdf_filename(pdf_url, local_pdf) or src_pdf
                cand_pdf_names = [src_pdf, org_src_pdf]
                for pfi in pf_list:
                    sp = pfdb.extract_pdf_filename(pfi["file_path"], pfi["source_pdf_url"])
                    op = pfdb.extract_org_pdf_filename(pfi["source_pdf_url"], pfi["file_path"])
                    if sp:
                        cand_pdf_names.append(sp)
                    if op:
                        cand_pdf_names.append(op)

                pol_matches = _match_member_candidates_from_cover(
                    cov,
                    org_name,
                    member_db,
                    by_dmid,
                    by_compact_name,
                    kanji_keys=kanji_keys,
                    politician_meta=politician_meta,
                    non_incumbent_names=non_incumbent_names,
                    index_meta_by_pdf=index_meta_by_pdf,
                    source_pdf_names=cand_pdf_names,
                    report_pref_code=pref_code,
                    norm_to_pid=norm_to_pid_cache,
                    kanji_keys_norm=kanji_keys_norm_cache,
                )
                org_cat, law_clause = infer_org_category_and_clause(cov, org_name=org_name, has_politician_link=bool(pol_matches))
                rep_name = str(sr.get("representative_name_raw") or (cov.get("representative_name_raw") if cov else "") or "").strip() or None
                trs_name = str(sr.get("treasurer_name_raw") or (cov.get("treasurer_name_raw") if cov else "") or "").strip() or None
                primary_pol_id = pol_matches[0][0] if pol_matches else None

                raw_org_eid = str(sr.get("org_entity_id") or "").strip()
                org_eid = _resolve_entity_id_cached(raw_org_eid, alias_cache) if raw_org_eid else ""
                if not org_eid:
                    cl_o = clean_name(org_name)
                    org_eid = register_or_get_entity(
                        p_conn,
                        entity_type="political_org",
                        canonical_name=cl_o.cleaned_text or org_name,
                        entity_key=cl_o.entity_key or org_name,
                        pref_code=pref_code,
                        is_private=True,
                    )

                # Overwrite non-canonical category (e.g. portal entry label) unconditionally with canonical 7-cat
                p_conn.execute(
                    """INSERT INTO organizations
                           (org_name, org_category, law_clause, representative_name, treasurer_name,
                            pref_code, politician_id, source_pdf_name, org_source_pdf_name, entity_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(org_name, pref_code) DO UPDATE SET
                           org_category = excluded.org_category,
                           law_clause = COALESCE(NULLIF(excluded.law_clause, ''), organizations.law_clause),
                           representative_name = COALESCE(NULLIF(excluded.representative_name, ''), organizations.representative_name),
                           treasurer_name = COALESCE(NULLIF(excluded.treasurer_name, ''), organizations.treasurer_name),
                           politician_id = COALESCE(excluded.politician_id, organizations.politician_id),
                           source_pdf_name = COALESCE(NULLIF(excluded.source_pdf_name, ''), organizations.source_pdf_name),
                           org_source_pdf_name = COALESCE(NULLIF(excluded.org_source_pdf_name, ''), organizations.org_source_pdf_name),
                           entity_id = COALESCE(NULLIF(excluded.entity_id, ''), organizations.entity_id)""",
                    (org_name, org_cat, law_clause, rep_name, trs_name, pref_code, primary_pol_id, src_pdf, org_src_pdf, org_eid),
                )
                org_id = int(
                    p_conn.execute(
                        "SELECT org_id FROM organizations WHERE org_name = ? AND pref_code = ?",
                        (org_name, pref_code),
                    ).fetchone()[0]
                )
                stats["organizations_upserted"] += 1

                for idx_m, (pid_m, mstatus, cand_nm) in enumerate(pol_matches):
                    p_conn.execute(
                        """INSERT INTO organization_politician_links
                               (org_id, politician_id, fiscal_year, is_primary, match_status, ocr_verified,
                                source_candidate_name, source_pdf_name, org_source_pdf_name)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(org_id, politician_id, fiscal_year) DO UPDATE SET
                               is_primary = MAX(organization_politician_links.is_primary, excluded.is_primary),
                               match_status = COALESCE(NULLIF(excluded.match_status, ''), organization_politician_links.match_status),
                               source_candidate_name = COALESCE(NULLIF(excluded.source_candidate_name, ''), organization_politician_links.source_candidate_name),
                               source_pdf_name = COALESCE(NULLIF(excluded.source_pdf_name, ''), organization_politician_links.source_pdf_name),
                               org_source_pdf_name = COALESCE(NULLIF(excluded.org_source_pdf_name, ''), organization_politician_links.org_source_pdf_name)""",
                        (org_id, pid_m, norm_fy, 1 if idx_m == 0 else 0, mstatus, _compute_report_verified_status(sr), cand_nm, src_pdf, org_src_pdf),
                    )
                    stats["politician_links"] += 1

                verified_status = _compute_report_verified_status(sr)
                fn_a = _strip_benchmark_suffix_filename(src_pdf)
                fn_b = _strip_benchmark_suffix_filename(org_src_pdf)
                ov_match = (
                    seijishikin_overrides_map.get((norm_fy, fn_a))
                    or seijishikin_overrides_map.get((norm_fy, fn_b))
                    or seijishikin_overrides_map.get(("", fn_a))
                    or seijishikin_overrides_map.get(("", fn_b))
                )
                if ov_match is not None:
                    sr = dict(sr)
                    sr.update(ov_match)
                    verified_status = "manual_verified"
                    stats["overrides_applied"] += 1

                p_conn.execute(
                    """INSERT INTO reports
                           (org_id, fiscal_year, carry_over_prev, income_current_year, total_income,
                            total_expense, carry_over_next, pdf_url, local_pdf_path,
                            source_pdf_name, org_source_pdf_name, parse_status, verified_status, page_used, parsed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'parsed', ?, NULL, CURRENT_TIMESTAMP)
                       ON CONFLICT(org_id, fiscal_year) DO UPDATE SET
                           carry_over_prev = excluded.carry_over_prev,
                           income_current_year = excluded.income_current_year,
                           total_income = excluded.total_income,
                           total_expense = excluded.total_expense,
                           carry_over_next = excluded.carry_over_next,
                           pdf_url = COALESCE(NULLIF(excluded.pdf_url, ''), reports.pdf_url),
                           local_pdf_path = COALESCE(NULLIF(excluded.local_pdf_path, ''), reports.local_pdf_path),
                           source_pdf_name = COALESCE(NULLIF(excluded.source_pdf_name, ''), reports.source_pdf_name),
                           org_source_pdf_name = COALESCE(NULLIF(excluded.org_source_pdf_name, ''), reports.org_source_pdf_name),
                           parse_status = 'parsed',
                           verified_status = excluded.verified_status,
                           parsed_at = CURRENT_TIMESTAMP""",
                    (
                        org_id, norm_fy,
                        int(sr["carry_over_prev"] or 0),
                        int(sr["income_current_year"] or 0),
                        int(sr["total_income"] or 0),
                        int(sr["total_expense"] or 0),
                        int(sr["carry_over_next"] or 0),
                        pdf_url, local_pdf, src_pdf, org_src_pdf, verified_status,
                    ),
                )
                master_report_id = int(
                    p_conn.execute(
                        "SELECT report_id FROM reports WHERE org_id = ? AND fiscal_year = ?",
                        (org_id, norm_fy),
                    ).fetchone()[0]
                )
                eligible_reports.append((sr, cov, org_name, pref_code, norm_fy, master_report_id, pol_matches, src_pdf))

        party_res = pfdb.sync_organization_party_links(p_conn)
        stats["party_links"] = int(party_res.get("total_links") or 0)

        # Build lookups after all organizations are upserted so inter-org grants link cleanly
        org_by_eid: Dict[str, int] = {}
        for r_org in p_conn.execute("SELECT org_id, COALESCE(entity_id, '') AS eid FROM organizations WHERE COALESCE(entity_id, '') != ''").fetchall():
            org_by_eid[str(r_org["eid"])] = int(r_org["org_id"])
        org_by_name = pfdb.build_org_name_lookup(p_conn)

        import time as _time_mod

        total_elig = len(eligible_reports)
        t_master_sync = _time_mod.perf_counter()
        with p_conn:
            for m_idx, (sr, _cov, _org_name, _pref_code, _norm_fy, master_report_id, _pol_m, rep_src_pdf) in enumerate(eligible_reports, start=1):
                if total_elig >= 200 and (m_idx % 200 == 0 or m_idx == total_elig):
                    el_m = max(0.01, _time_mod.perf_counter() - t_master_sync)
                    eta_m = ((total_elig - m_idx) / (m_idx / el_m)) if m_idx > 0 else 0.0
                    print(
                        f"[MASTER_DB] {m_idx:,}/{total_elig:,} ({m_idx * 100.0 / total_elig:.1f}%) "
                        f"synced={stats['reports_synced']:,} income={stats['income_details']:,} "
                        f"expense={stats['expense_details']:,} elapsed={el_m:.1f}s eta={eta_m:.1f}s",
                        flush=True,
                    )
                uid = int(sr["report_uid"])
                src_pdf, org_src_pdf = pfdb._get_report_source_pdf_names(p_conn, master_report_id)
                src_pdf = src_pdf or rep_src_pdf
                org_src_pdf = org_src_pdf or src_pdf

                # --- Income Details (form_07_donations + form_05_grant_income + form_11_party_payments) ---
                p_conn.execute("DELETE FROM income_details WHERE report_id = ?", (master_report_id,))
                income_sources: List[Dict[str, Any]] = []
                for r7 in b_conn.execute(
                    "SELECT * FROM form_07_donations WHERE report_uid = ? AND row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r7)
                    raw_nm = str(d.get("donor_name_raw") or "").strip()
                    cl_nm = str(d.get("cleaned_name") or raw_nm).strip()
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    dtype = _infer_donor_type(d.get("donor_category"), res_eid, cl_nm or raw_nm)
                    income_sources.append({
                        "donor_type": dtype,
                        "category": dtype,
                        "raw_name": raw_nm,
                        "base_name": cl_nm,
                        "raw_addr": str(d.get("cleaned_address") or d.get("address_raw") or "").strip(),
                        "pref": str(d.get("prefecture") or "").strip(),
                        "occ_raw": str(d.get("cleaned_occupation") or d.get("occupation_raw") or "").strip(),
                        "org_occ_raw": str(d.get("occupation_raw") or "").strip(),
                        "date_str": str(d.get("date_str") or d.get("date_iso") or "").strip(),
                        "amount": int(d["amount"]),
                        "entity_id": res_eid,
                    })
                for r5 in b_conn.execute(
                    "SELECT * FROM form_05_grant_income WHERE report_uid = ? AND row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r5)
                    raw_nm = str(d.get("grantor_name_raw") or "").strip()
                    cl_nm = str(d.get("cleaned_name") or raw_nm).strip()
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    income_sources.append({
                        "donor_type": "政治団体",
                        "category": "交付金",
                        "raw_name": raw_nm,
                        "base_name": cl_nm,
                        "raw_addr": str(d.get("cleaned_address") or d.get("office_address_raw") or "").strip(),
                        "pref": str(d.get("prefecture") or "").strip(),
                        "occ_raw": "",
                        "org_occ_raw": "",
                        "date_str": str(d.get("date_str") or d.get("date_iso") or "").strip(),
                        "amount": int(d["amount"]),
                        "entity_id": res_eid,
                    })
                for r11 in b_conn.execute(
                    "SELECT * FROM form_11_party_payments WHERE report_uid = ? AND row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r11)
                    raw_nm = str(d.get("payer_name_raw") or "").strip()
                    cl_nm = str(d.get("cleaned_name") or raw_nm).strip()
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    dtype = _infer_donor_type(d.get("payer_category"), res_eid, cl_nm or raw_nm)
                    income_sources.append({
                        "donor_type": dtype,
                        "category": "政治資金パーティー対価",
                        "raw_name": raw_nm,
                        "base_name": cl_nm,
                        "raw_addr": str(d.get("cleaned_address") or d.get("address_raw") or "").strip(),
                        "pref": str(d.get("prefecture") or "").strip(),
                        "occ_raw": str(d.get("cleaned_occupation") or d.get("occupation_raw") or "").strip(),
                        "org_occ_raw": str(d.get("occupation_raw") or "").strip(),
                        "date_str": str(d.get("date_str") or d.get("date_iso") or "").strip(),
                        "amount": int(d["amount"]),
                        "entity_id": res_eid,
                    })

                report_pref_name = next(
                    (pname for code, pname, _ in pfdb.PREFECTURES if code == pref_code and code != "00"),
                    "",
                )
                for inc in income_sources:
                    donor_name = dnn.normalize_org_or_corp_name(inc["base_name"], donor_type=inc["donor_type"]) or inc["base_name"]
                    dtype_eff = inc["donor_type"]
                    ov_donor = donor_override_resolver.resolve_with_meta(
                        inc["raw_name"] or inc["base_name"],
                        donor_type=dtype_eff,
                        recipient_org_name=_org_name,
                        recipient_pref_code=_pref_code,
                        source_pdf_name=_strip_benchmark_suffix_filename(src_pdf) or src_pdf,
                    )
                    if ov_donor.get("resolution_method") == "override" and ov_donor.get("donor_name"):
                        donor_name = str(ov_donor["donor_name"]).strip()
                        if ov_donor.get("donor_type"):
                            dtype_eff = str(ov_donor["donor_type"]).strip()
                        stats["donor_overrides_applied"] += 1
                    if not donor_name:
                        continue
                    dtype = _infer_donor_type(dtype_eff, inc["entity_id"], donor_name)
                    pref = inc["pref"] or pfdb.normalize_prefecture_from_address(
                        inc["raw_addr"],
                        hint_prefecture=report_pref_name,
                        address_resolver=address_resolver,
                    )
                    occ_raw_clean = inc["occ_raw"] if dtype == "個人" else ""
                    occ_cat = pfdb.normalize_occupation(occ_raw_clean, dtype)
                    donor_id = _resolve_donor_id(
                        p_conn,
                        donor_type=dtype,
                        donor_name=donor_name,
                        raw_addr=inc["raw_addr"],
                        pref=pref,
                        occ_raw=occ_raw_clean,
                        occ_cat=occ_cat,
                        raw_donor_type=inc["donor_type"],
                        raw_donor_name=inc["raw_name"] or donor_name,
                        org_occ_raw=inc["org_occ_raw"] if dtype == "個人" else "",
                        src_pdf=src_pdf,
                        org_src_pdf=org_src_pdf,
                        entity_id=inc["entity_id"],
                        has_full_addr=has_full_addr,
                        donor_cache=donor_cache,
                    )
                    tx_date = pfdb.normalize_and_validate_date(inc["date_str"])
                    off_addr = inc["raw_addr"] if dtype != "個人" else ""
                    if has_inc_addr:
                        p_conn.execute(
                            """INSERT INTO income_details
                                   (report_id, donor_id, donor_type, category, payer_name, payer_address, office_address,
                                    payer_prefecture, payer_occupation, occupation_category, amount, transaction_date,
                                    org_donor_type, org_payer_name, org_payer_occupation, org_transaction_date,
                                    source_pdf_name, org_source_pdf_name, donor_entity_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                master_report_id, donor_id, dtype, inc["category"], donor_name, inc["raw_addr"], off_addr,
                                pref, occ_raw_clean, occ_cat, inc["amount"], tx_date,
                                inc["donor_type"], inc["raw_name"] or donor_name, inc["org_occ_raw"], inc["date_str"],
                                src_pdf, org_src_pdf, inc["entity_id"],
                            ),
                        )
                    else:
                        p_conn.execute(
                            """INSERT INTO income_details
                                   (report_id, donor_id, donor_type, category, payer_name, office_address,
                                    payer_prefecture, payer_occupation, occupation_category, amount, transaction_date,
                                    org_donor_type, org_payer_name, org_payer_occupation, org_transaction_date,
                                    source_pdf_name, org_source_pdf_name, donor_entity_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                master_report_id, donor_id, dtype, inc["category"], donor_name, off_addr,
                                pref, occ_raw_clean, occ_cat, inc["amount"], tx_date,
                                inc["donor_type"], inc["raw_name"] or donor_name, inc["org_occ_raw"], inc["date_str"],
                                src_pdf, org_src_pdf, inc["entity_id"],
                            ),
                        )
                    stats["income_details"] += 1

                # --- Expense Details (form_14 + form_15 + form_16 + is_other_aggregate complement) ---
                p_conn.execute("DELETE FROM expense_details WHERE report_id = ?", (master_report_id,))
                cat_emitted: Dict[str, int] = {}
                grant_itemized_sum = 0
                grant_other_sum = 0

                def _emit_expense(
                    *,
                    exp_group: str,
                    cat: str,
                    sub_cat: str,
                    purpose: str,
                    raw_payee: str,
                    base_payee: str,
                    raw_addr: str,
                    pref_in: str,
                    date_in: str,
                    amount: int,
                    is_other: bool,
                    entity_id: str,
                ) -> None:
                    nonlocal grant_itemized_sum, grant_other_sum
                    if amount <= 0:
                        return
                    fallback_nm = f"その他の{cat}" if is_other else "不明"
                    b_payee = base_payee or fallback_nm
                    r_payee = raw_payee or b_payee
                    rec_org_id: Optional[int] = None
                    if not is_other:
                        if entity_id and entity_id in org_by_eid:
                            rec_org_id = org_by_eid[entity_id]
                        else:
                            rec_org_id = org_by_name.get(pfdb._norm_org_lookup_key(b_payee))
                            if rec_org_id is None:
                                rec_org_id = org_by_name.get(
                                    pfdb._norm_org_lookup_key(dnn.normalize_org_or_corp_name(b_payee, "政治団体"))
                                )
                    rec_type = "その他集約" if is_other else pfdb.infer_recipient_type(
                        b_payee, is_other_aggregate=False, matched_org_id=rec_org_id
                    )
                    if not is_other and entity_id and rec_type in ("不明", "個人"):
                        if entity_id.startswith("D"):
                            rec_type = "政治団体"
                        elif entity_id.startswith("U") or (len(entity_id) == 13 and entity_id.isdigit()):
                            rec_type = "法人その他の団体"

                    if not is_other and rec_type in ("法人その他の団体", "政治団体"):
                        payee_name = dnn.normalize_org_or_corp_name(b_payee, rec_type) or b_payee
                    else:
                        payee_name = b_payee

                    pref_val = "" if is_other else (
                        pref_in
                        or pfdb.normalize_prefecture_from_address(
                            raw_addr,
                            hint_prefecture=report_pref_name,
                            address_resolver=address_resolver,
                        )
                        or "不明"
                    )
                    off_addr = raw_addr if (not is_other and rec_type in ("法人その他の団体", "政治団体")) else ""
                    tx_date = "" if is_other else pfdb.normalize_and_validate_date(date_in)

                    if has_exp_addr:
                        p_conn.execute(
                            """INSERT INTO expense_details
                                   (report_id, expense_group, category, sub_category, purpose, payee_name, payee_address,
                                    office_address, payee_prefecture, recipient_type, recipient_org_id, is_other_aggregate,
                                    amount, transaction_date, org_payee_name, org_transaction_date,
                                    source_pdf_name, org_source_pdf_name, payee_entity_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                master_report_id, exp_group, cat, sub_cat or cat, purpose, payee_name, raw_addr,
                                off_addr, pref_val or "不明", rec_type, rec_org_id, 1 if is_other else 0,
                                amount, tx_date, r_payee, date_in, src_pdf, org_src_pdf, entity_id,
                            ),
                        )
                    else:
                        p_conn.execute(
                            """INSERT INTO expense_details
                                   (report_id, expense_group, category, sub_category, purpose, payee_name,
                                    office_address, payee_prefecture, recipient_type, recipient_org_id, is_other_aggregate,
                                    amount, transaction_date, org_payee_name, org_transaction_date,
                                    source_pdf_name, org_source_pdf_name, payee_entity_id)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                master_report_id, exp_group, cat, sub_cat or cat, purpose, payee_name,
                                off_addr, pref_val or "不明", rec_type, rec_org_id, 1 if is_other else 0,
                                amount, tx_date, r_payee, date_in, src_pdf, org_src_pdf, entity_id,
                            ),
                        )
                    cat_emitted[cat] = cat_emitted.get(cat, 0) + amount
                    if cat == "寄附・交付金":
                        if is_other:
                            grant_other_sum += amount
                        else:
                            grant_itemized_sum += amount
                    stats["expense_details"] += 1
                    if is_other:
                        stats["expense_other_aggregates"] += 1

                for r14 in b_conn.execute(
                    "SELECT * FROM form_14_ordinary_expenses WHERE report_uid = ? AND row_kind IN ('detail', 'other_aggregate') AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r14)
                    cat14 = _normalize_expense_category("経常経費", d.get("item_category"))
                    is_oth = d.get("row_kind") == "other_aggregate"
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if (raw_eid and not is_oth) else ""
                    _emit_expense(
                        exp_group="経常経費",
                        cat=cat14,
                        sub_cat=cat14,
                        purpose=str(d.get("purpose_raw") or f"その他の{cat14}"),
                        raw_payee=str(d.get("payee_name_raw") or ""),
                        base_payee=f"その他の{cat14}（明細記載基準未満）" if is_oth else str(d.get("cleaned_name") or d.get("payee_name_raw") or ""),
                        raw_addr="" if is_oth else str(d.get("cleaned_address") or d.get("address_raw") or ""),
                        pref_in="" if is_oth else str(d.get("prefecture") or ""),
                        date_in="" if is_oth else str(d.get("date_str") or d.get("date_iso") or ""),
                        amount=int(d["amount"]),
                        is_other=is_oth,
                        entity_id=res_eid,
                    )

                for r15 in b_conn.execute(
                    "SELECT * FROM form_15_political_expenses WHERE report_uid = ? AND row_kind IN ('detail', 'other_aggregate') AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r15)
                    cat15 = _normalize_expense_category("政治活動費", d.get("item_category"))
                    sub15 = str(d.get("sub_category") or cat15)
                    is_oth = d.get("row_kind") == "other_aggregate"
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if (raw_eid and not is_oth) else ""
                    _emit_expense(
                        exp_group="政治活動費",
                        cat=cat15,
                        sub_cat=sub15,
                        purpose=str(d.get("purpose_raw") or f"その他の{cat15}"),
                        raw_payee=str(d.get("payee_name_raw") or ""),
                        base_payee=f"その他の{cat15}（明細記載基準未満）" if is_oth else str(d.get("cleaned_name") or d.get("payee_name_raw") or ""),
                        raw_addr="" if is_oth else str(d.get("cleaned_address") or d.get("address_raw") or ""),
                        pref_in="" if is_oth else str(d.get("prefecture") or ""),
                        date_in="" if is_oth else str(d.get("date_str") or d.get("date_iso") or ""),
                        amount=int(d["amount"]),
                        is_other=is_oth,
                        entity_id=res_eid,
                    )

                for r16 in b_conn.execute(
                    "SELECT * FROM form_16_grants_detail WHERE report_uid = ? AND row_kind = 'detail' AND COALESCE(amount, 0) > 0 ORDER BY page_no, row_index, id",
                    (uid,),
                ).fetchall():
                    d = dict(r16)
                    raw_eid = str(d.get("entity_id") or "").strip()
                    res_eid = _resolve_entity_id_cached(raw_eid, alias_cache) if raw_eid else ""
                    _emit_expense(
                        exp_group="政治活動費",
                        cat="寄附・交付金",
                        sub_cat=str(d.get("expense_item_raw") or "交付金"),
                        purpose=str(d.get("expense_item_raw") or "本部・支部交付金"),
                        raw_payee=str(d.get("recipient_name_raw") or ""),
                        base_payee=str(d.get("cleaned_name") or d.get("recipient_name_raw") or ""),
                        raw_addr=str(d.get("cleaned_address") or d.get("office_address_raw") or ""),
                        pref_in=str(d.get("prefecture") or ""),
                        date_in=str(d.get("date_str") or d.get("date_iso") or ""),
                        amount=int(d["amount"]),
                        is_other=False,
                        entity_id=res_eid,
                    )

                # Category-level & group-level other_aggregate complement against v_base_report_summary
                summary_cat_targets: List[Tuple[str, str, Optional[int], bool]] = [
                    ("経常経費", "人件費", sr.get("exp_personnel"), True),
                    ("経常経費", "光熱水費", sr.get("exp_utility"), True),
                    ("経常経費", "備品・消耗品費", sr.get("exp_supplies"), False),
                    ("経常経費", "事務所費", sr.get("exp_office"), False),
                    ("政治活動費", "組織活動費", sr.get("exp_org_activity"), False),
                    ("政治活動費", "選挙関係費", sr.get("exp_election"), False),
                    ("政治活動費", "機関紙誌の発行その他の事業費", sr.get("exp_business_total"), False),
                    ("政治活動費", "調査研究費", sr.get("exp_research"), False),
                    ("政治活動費", "寄附・交付金", sr.get("exp_grants"), False),
                    ("政治活動費", "その他の経費", sr.get("exp_other"), False),
                ]
                ord_rem: Optional[int] = (
                    max(0, int(sr["ordinary_expense_total"]) - sum(cat_emitted.get(c, 0) for c in KEIJO_CATEGORIES))
                    if sr.get("ordinary_expense_total") is not None
                    else None
                )
                pol_rem: Optional[int] = (
                    max(0, int(sr["political_expense_total"]) - sum(cat_emitted.get(c, 0) for c in SEIJI_CATEGORIES))
                    if sr.get("political_expense_total") is not None
                    else None
                )
                grand_rem: Optional[int] = (
                    max(0, int(sr["total_expense"]) - sum(cat_emitted.values()))
                    if sr.get("total_expense") is not None
                    else None
                )
                for grp, cat, tgt_raw, no_itemization in summary_cat_targets:
                    if tgt_raw is None:
                        continue
                    tgt_amt = int(tgt_raw)
                    cur_amt = cat_emitted.get(cat, 0)
                    diff = tgt_amt - cur_amt
                    if grp == "経常経費" and ord_rem is not None:
                        diff = min(diff, ord_rem)
                    elif grp == "政治活動費" and pol_rem is not None:
                        diff = min(diff, pol_rem)
                    if grand_rem is not None:
                        diff = min(diff, grand_rem)
                    if diff > 0:
                        lbl = f"{cat}（明細記載対象外）" if no_itemization and cur_amt == 0 else f"その他の{cat}（明細記載基準未満）"
                        _emit_expense(
                            exp_group=grp,
                            cat=cat,
                            sub_cat=cat,
                            purpose=lbl,
                            raw_payee=lbl,
                            base_payee=lbl,
                            raw_addr="",
                            pref_in="",
                            date_in="",
                            amount=diff,
                            is_other=True,
                            entity_id="",
                        )
                        if grp == "経常経費" and ord_rem is not None:
                            ord_rem = max(0, ord_rem - diff)
                        elif grp == "政治活動費" and pol_rem is not None:
                            pol_rem = max(0, pol_rem - diff)
                        if grand_rem is not None:
                            grand_rem = max(0, grand_rem - diff)

                ord_sum_now = sum(cat_emitted.get(c, 0) for c in KEIJO_CATEGORIES)
                if sr.get("ordinary_expense_total") is not None and int(sr["ordinary_expense_total"]) > ord_sum_now:
                    _emit_expense(
                        exp_group="経常経費",
                        cat="人件費" if ord_sum_now == 0 else "事務所費",
                        sub_cat="人件費" if ord_sum_now == 0 else "事務所費",
                        purpose="その他の経常経費（総括表差額集約）",
                        raw_payee="その他の経常経費（総括表差額集約）",
                        base_payee="その他の経常経費（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=int(sr["ordinary_expense_total"]) - ord_sum_now,
                        is_other=True,
                        entity_id="",
                    )

                pol_sum_now = sum(cat_emitted.get(c, 0) for c in SEIJI_CATEGORIES)
                if sr.get("political_expense_total") is not None and int(sr["political_expense_total"]) > pol_sum_now:
                    _emit_expense(
                        exp_group="政治活動費",
                        cat="その他の経費",
                        sub_cat="その他の経費",
                        purpose="その他の政治活動費（総括表差額集約）",
                        raw_payee="その他の政治活動費（総括表差額集約）",
                        base_payee="その他の政治活動費（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=int(sr["political_expense_total"]) - pol_sum_now,
                        is_other=True,
                        entity_id="",
                    )

                all_exp_sum = sum(cat_emitted.values())
                grand_tgt = sr.get("total_expense")
                if grand_tgt is not None and int(grand_tgt) > all_exp_sum:
                    sum_rem = int(grand_tgt) - all_exp_sum
                    _emit_expense(
                        exp_group="政治活動費",
                        cat="その他の経費",
                        sub_cat="その他の経費",
                        purpose="その他の支出（総括表差額集約）",
                        raw_payee="その他の支出（総括表差額集約）",
                        base_payee="その他の支出（総括表差額集約）",
                        raw_addr="",
                        pref_in="",
                        date_in="",
                        amount=sum_rem,
                        is_other=True,
                        entity_id="",
                    )
                    all_exp_sum += sum_rem

                g_tgt = int(sr["exp_grants"]) if sr.get("exp_grants") is not None else None
                g_tot_now = grant_itemized_sum + grant_other_sum
                if g_tgt == 0 and g_tot_now == 0:
                    g_status = "zero"
                elif g_tgt is not None and g_tot_now == g_tgt:
                    g_status = "exact"
                elif g_tgt is not None and g_tot_now > 0:
                    g_status = "partial"
                elif g_tgt is None and g_tot_now == 0:
                    g_status = None
                else:
                    g_status = "mismatch"

                if grand_tgt == 0 and all_exp_sum == 0:
                    e_status = "zero"
                elif grand_tgt is not None and all_exp_sum == int(grand_tgt):
                    e_status = "exact"
                elif grand_tgt is not None and all_exp_sum > 0:
                    e_status = "partial"
                else:
                    e_status = "pending" if all_exp_sum == 0 else "partial"

                p_conn.execute(
                    """UPDATE reports
                          SET grant_expense_total = ?,
                              grant_expense_itemized_total = ?,
                              grant_expense_other_total = ?,
                              grant_reconcile_status = ?,
                              expense_reconcile_status = ?
                        WHERE report_id = ?""",
                    (g_tgt, grant_itemized_sum, grant_other_sum, g_status, e_status, master_report_id),
                )
                stats["reports_synced"] += 1
        if norm_replace_fys:
            with p_conn:
                p_conn.execute(
                    "DELETE FROM organization_party_links WHERE org_id NOT IN (SELECT DISTINCT org_id FROM reports)"
                )
                p_conn.execute(
                    "DELETE FROM organization_politician_links WHERE org_id NOT IN (SELECT DISTINCT org_id FROM reports)"
                )
                p_conn.execute(
                    "DELETE FROM organizations WHERE org_id NOT IN (SELECT DISTINCT org_id FROM reports)"
                )
                p_conn.execute(
                    "DELETE FROM donors WHERE donor_id NOT IN (SELECT DISTINCT donor_id FROM income_details WHERE donor_id IS NOT NULL)"
                )
    finally:
        b_conn.close()
        p_conn.close()

    if public_db_path:
        pub_counts = pfdb.export_public_db(
            private_db_path,
            public_db_path,
            linked_or_parsed_only=linked_or_parsed_only,
        )
        stats["public_db_counts"] = pub_counts
        if donors_js_path:
            stats["donors_js"] = pfdb.export_donors_js(public_db_path, donors_js_path)
        if export_csv_dir:
            stats["public_csv"] = pfdb.export_db_to_csv(public_db_path, export_csv_dir, include_views=True)

    if export_private_csv_dir:
        stats["private_csv"] = pfdb.export_db_to_csv(private_db_path, export_private_csv_dir, include_views=True)

    return stats
