# -*- coding: utf-8 -*-
"""Official MIC (総務省) political organization registry parser & cached lookup (Track [DP-FM-MECE-Org-Category])."""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import unicodedata

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LIST_DIR = REPO_ROOT / "Reports" / "List" / "20251231"
DEFAULT_CACHE_PATH = REPO_ROOT / "pipeline" / "cleansing" / "dictionaries" / "mic_org_registry_20251231.json"

# Canonical clause ordering for 国会議員関係政治団体区分
CLAUSE_ORDER: Tuple[str, ...] = ("1号", "2号", "3号", "みなし1号")

# Known R7 party HQ aliases linking report names / entity names to official MIC 政党 entries
KNOWN_PARTY_ALIASES: Tuple[str, ...] = (
    "れいわ新選組",
    "日本共産党",
    "日本共産党中央委員会",
    "自由民主党",
    "自由民主党本部",
    "立憲民主党",
    "公明党",
    "日本維新の会",
    "国民民主党",
    "参政党",
    "社会民主党",
    "日本保守党",
    "チームみらい",
    "中道改革連合",
    "いのちの党",
    "みんなでつくる党",
    "ＮＨＫから国民を守る党",
    "NHKから国民を守る党",
)

# Known short/alias forms for official MIC 政治資金団体 entries
KNOWN_FUND_ORG_ALIASES: Tuple[str, ...] = (
    "国民政治協会",
    "一般財団法人国民政治協会",
    "国民改革懇話会",
    "未来創造党",
)

_PARENS_RE = re.compile(r"[（(][^）)]*[）)]")
_SECTION_HDR_RE = re.compile(r"^【.*】$")


def normalize_registry_name(name: str) -> str:
    """Normalize political org name for exact dictionary lookup against the MIC registry."""
    s = unicodedata.normalize("NFKC", name or "")
    s = s.replace("\r", " ").replace("\n", " ")
    s = _PARENS_RE.sub("", s)
    s = re.sub(r"[\s\u3000]+", "", s)
    return s.strip()


def normalize_clause_token(raw_clause: str) -> str:
    """Normalize MIC clause label (e.g. '１・３（主）', '３（構）') to canonical '・'-joined string."""
    s = unicodedata.normalize("NFKC", raw_clause or "")
    found: Set[str] = set()
    if "みなし" in s:
        found.add("みなし1号")
    # Remove parenthetical annotations like (主) / (構)
    s_clean = _PARENS_RE.sub("", s)
    if re.search(r"(?<!\d)1(?!\d)", s_clean) and "みなし1号" not in s_clean:
        found.add("1号")
    if re.search(r"(?<!\d)2(?!\d)", s_clean):
        found.add("2号")
    if re.search(r"(?<!\d)3(?!\d)", s_clean):
        found.add("3号")
    return "・".join(c for c in CLAUSE_ORDER if c in found)


def merge_clause_strings(*items: str) -> str:
    """Merge multiple clause strings into a single canonically ordered '・'-joined string."""
    found: Set[str] = set()
    for it in items:
        if not it:
            continue
        s = unicodedata.normalize("NFKC", str(it))
        if "みなし1号" in s or "みなし" in s:
            found.add("みなし1号")
            s = s.replace("みなし1号", "").replace("みなし", "")
        if "1号" in s or re.search(r"(?<!\d)1(?!\d)", s):
            found.add("1号")
        if "2号" in s or re.search(r"(?<!\d)2(?!\d)", s):
            found.add("2号")
        if "3号" in s or re.search(r"(?<!\d)3(?!\d)", s):
            found.add("3号")
    return "・".join(c for c in CLAUSE_ORDER if c in found)


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return str(val).replace("\r", "").replace("\n", " ").strip()


def _is_header_or_section_row(first_cell: str) -> bool:
    c = normalize_registry_name(first_cell)
    if not c:
        return True
    if _SECTION_HDR_RE.match(c):
        return True
    if c in ("名称", "氏名", "団体名", "合計"):
        return True
    return False


def _iter_pdf_table_rows(pdf_path: Path) -> List[List[str]]:
    import pdfplumber

    rows: List[List[str]] = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            tbl = page.extract_table()
            if not tbl:
                continue
            for r in tbl:
                if not r:
                    continue
                rows.append([_clean_cell(c) for c in r])
    return rows


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_mic_registry_dir(list_dir: Path = DEFAULT_LIST_DIR) -> Dict[str, Any]:
    """Parse all distinct MIC registry PDFs in list_dir into normalized lookup structures."""
    list_dir = Path(list_dir)
    if not list_dir.exists():
        raise FileNotFoundError(f"MIC registry directory not found: {list_dir}")

    parties: Set[str] = set()
    political_fund_orgs: Set[str] = set()
    party_branches: Set[str] = set()
    other_orgs: Dict[str, Dict[str, int]] = {}
    fund_mgmt_orgs: Set[str] = set()
    diet_fund_mgmt_orgs: Set[str] = set()
    diet_related_orgs: Dict[str, str] = {}

    raw_counts: Dict[str, int] = {}

    # 1. 政党.pdf
    p_party = list_dir / "政党.pdf"
    if p_party.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_party):
            if not row or _is_header_or_section_row(row[0]):
                continue
            nm = normalize_registry_name(row[0])
            if nm:
                parties.add(nm)
                cnt += 1
        raw_counts["政党"] = cnt
    for alias in KNOWN_PARTY_ALIASES:
        na = normalize_registry_name(alias)
        if na:
            parties.add(na)

    # 2. 政治資金団体.pdf
    p_fund = list_dir / "政治資金団体.pdf"
    if p_fund.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_fund):
            if not row or _is_header_or_section_row(row[0]):
                continue
            # Cell has e.g. '一般財団法人国民政治協会\n（自由民主党本部）'
            nm = normalize_registry_name(row[0])
            if nm:
                political_fund_orgs.add(nm)
                cnt += 1
        raw_counts["政治資金団体"] = cnt
    for alias in KNOWN_FUND_ORG_ALIASES:
        na = normalize_registry_name(alias)
        if na:
            political_fund_orgs.add(na)

    # 3. 政党の支部.pdf
    p_branch = list_dir / "政党の支部.pdf"
    if p_branch.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_branch):
            if not row or _is_header_or_section_row(row[0]):
                continue
            nm = normalize_registry_name(row[0])
            if nm:
                party_branches.add(nm)
                cnt += 1
        raw_counts["政党の支部"] = cnt

    # 4. その他の政治団体.pdf
    p_other = list_dir / "その他の政治団体.pdf"
    if p_other.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_other):
            if not row or _is_header_or_section_row(row[0]):
                continue
            nm = normalize_registry_name(row[0])
            if not nm:
                continue
            shitei = row[5] if len(row) >= 6 else ""
            is_fm = 1 if ("有" in shitei) else 0
            prev_fm = other_orgs.get(nm, {}).get("is_fund_mgmt", 0)
            other_orgs[nm] = {"is_fund_mgmt": 1 if (prev_fm or is_fm) else 0}
            if is_fm:
                fund_mgmt_orgs.add(nm)
            cnt += 1
        raw_counts["その他の政治団体"] = cnt

    # 5. 資金管理団体.pdf
    p_fm = list_dir / "資金管理団体.pdf"
    if p_fm.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_fm):
            if len(row) < 3 or _is_header_or_section_row(row[0]) or "資金管理団体名" in row[2]:
                continue
            nm = normalize_registry_name(row[2])
            if nm:
                fund_mgmt_orgs.add(nm)
                cnt += 1
        raw_counts["資金管理団体"] = cnt

    # 6. 国会議員関係_資金管理団体.pdf (skip 国会議員関係_政治資金団体.pdf if byte-identical)
    p_diet_fm = list_dir / "国会議員関係_資金管理団体.pdf"
    p_diet_pf_dup = list_dir / "国会議員関係_政治資金団体.pdf"
    skip_dup = p_diet_fm.exists() and p_diet_pf_dup.exists() and _file_sha256(p_diet_fm) == _file_sha256(p_diet_pf_dup)
    raw_counts["dup_skipped_国会議員関係_政治資金団体"] = 1 if skip_dup else 0
    if p_diet_fm.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_diet_fm):
            if len(row) < 6:
                continue
            c0 = normalize_registry_name(row[0])
            if _SECTION_HDR_RE.match(c0) or c0 == "氏名" or (not c0 and normalize_registry_name(row[3]) == "団体名"):
                continue
            # Column 3 = 総務大臣届出 団体名, Column 5 = 都道府県選管届出 団体名
            for org_raw in (row[3], row[5]):
                nm = normalize_registry_name(org_raw)
                if nm and nm not in ("団体名",):
                    fund_mgmt_orgs.add(nm)
                    diet_fund_mgmt_orgs.add(nm)
                    cnt += 1
        raw_counts["国会議員関係_資金管理団体"] = cnt

    # 7. 国会議員関係_政治団体（総務省）.pdf (fallback to legacy name 国会議員関係_政治団体.pdf)
    p_diet_org = list_dir / "国会議員関係_政治団体（総務省）.pdf"
    if not p_diet_org.exists():
        p_diet_org = list_dir / "国会議員関係_政治団体.pdf"
    if p_diet_org.exists():
        cnt = 0
        for row in _iter_pdf_table_rows(p_diet_org):
            if len(row) < 4:
                continue
            c2 = normalize_registry_name(row[2])
            if not c2 or "国会議員関係政治団体名" in c2:
                continue
            cl = normalize_clause_token(row[3])
            existing = diet_related_orgs.get(c2, "")
            diet_related_orgs[c2] = merge_clause_strings(existing, cl)
            cnt += 1
        raw_counts["国会議員関係_政治団体（総務省）"] = cnt

    # 8. 国会議員関係_政治団体（都道府県）.pdf (cols: 氏名, 衆・参, 選挙区, 総務団体名, 総務区分, 届出先選管, 都道府県団体名, 都道府県区分)
    p_diet_pref = list_dir / "国会議員関係_政治団体（都道府県）.pdf"
    if p_diet_pref.exists():
        cnt_mic = 0
        cnt_pref = 0
        for row in _iter_pdf_table_rows(p_diet_pref):
            if len(row) < 8:
                continue
            c0 = normalize_registry_name(row[0])
            c3 = normalize_registry_name(row[3])
            if _SECTION_HDR_RE.match(c0) or c0 == "氏名" or c3 == "団体名":
                continue
            # MIC column pair (row[3], row[4])
            if c3 and c3 != "団体名":
                cl_mic = normalize_clause_token(row[4])
                diet_related_orgs[c3] = merge_clause_strings(diet_related_orgs.get(c3, ""), cl_mic)
                cnt_mic += 1
            # Prefectural column pair (row[6], row[7])
            c6 = normalize_registry_name(row[6])
            if c6 and c6 != "団体名":
                cl_pref = normalize_clause_token(row[7])
                diet_related_orgs[c6] = merge_clause_strings(diet_related_orgs.get(c6, ""), cl_pref)
                cnt_pref += 1
        raw_counts["国会議員関係_政治団体（都道府県）_総務"] = cnt_mic
        raw_counts["国会議員関係_政治団体（都道府県）_都道府県"] = cnt_pref

    # Ensure every diet fund management org is marked as diet-related (clause left empty if not in either diet-org list)
    for nm in diet_fund_mgmt_orgs:
        if nm not in diet_related_orgs:
            diet_related_orgs[nm] = ""

    return {
        "source_dir": str(list_dir),
        "raw_counts": raw_counts,
        "parties": sorted(parties),
        "political_fund_orgs": sorted(political_fund_orgs),
        "party_branches": sorted(party_branches),
        "other_orgs": dict(sorted(other_orgs.items())),
        "fund_mgmt_orgs": sorted(fund_mgmt_orgs),
        "diet_fund_mgmt_orgs": sorted(diet_fund_mgmt_orgs),
        "diet_related_orgs": dict(sorted(diet_related_orgs.items())),
    }


def build_and_save_mic_registry_cache(
    list_dir: Path = DEFAULT_LIST_DIR,
    cache_path: Path = DEFAULT_CACHE_PATH,
) -> Dict[str, Any]:
    """Parse official MIC registry PDFs and atomically save the JSON cache."""
    data = parse_mic_registry_dir(list_dir)
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, cache_path)
    load_mic_registry.cache_clear()
    return data


@lru_cache(maxsize=4)
def load_mic_registry(cache_path: Optional[str] = None) -> Dict[str, Any]:
    """Load the cached MIC registry as fast lookup sets/dicts."""
    path = Path(cache_path) if cache_path else DEFAULT_CACHE_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"MIC registry cache not found: {path}. Run 'python -m pipeline.mic_registry' first."
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "source_dir": raw.get("source_dir", ""),
        "raw_counts": raw.get("raw_counts", {}),
        "parties": frozenset(raw.get("parties", ())),
        "political_fund_orgs": frozenset(raw.get("political_fund_orgs", ())),
        "party_branches": frozenset(raw.get("party_branches", ())),
        "other_orgs": dict(raw.get("other_orgs", {})),
        "fund_mgmt_orgs": frozenset(raw.get("fund_mgmt_orgs", ())),
        "diet_fund_mgmt_orgs": frozenset(raw.get("diet_fund_mgmt_orgs", ())),
        "diet_related_orgs": dict(raw.get("diet_related_orgs", {})),
    }


def main() -> None:
    data = build_and_save_mic_registry_cache()
    print(f"[MIC_REGISTRY] Saved cache to {DEFAULT_CACHE_PATH}")
    print(f"[MIC_REGISTRY] raw_counts={data['raw_counts']}")
    print(
        f"[MIC_REGISTRY] unique keys: parties={len(data['parties'])}, "
        f"political_fund_orgs={len(data['political_fund_orgs'])}, "
        f"party_branches={len(data['party_branches'])}, "
        f"other_orgs={len(data['other_orgs'])}, "
        f"fund_mgmt_orgs={len(data['fund_mgmt_orgs'])}, "
        f"diet_fund_mgmt_orgs={len(data['diet_fund_mgmt_orgs'])}, "
        f"diet_related_orgs={len(data['diet_related_orgs'])}"
    )


if __name__ == "__main__":
    main()
