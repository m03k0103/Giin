#!/usr/bin/env python3
"""
Stage 3: 47都道府県選管 提出分 令和7年(R7) 政治資金収支報告書 抽出・DB統合パイプライン

- 非公開DB (`data/private/political_funds_private.db`) の都道府県R7未解析PDF (`pref_code != '00'`) から、
  国会議員関係対象（区分に「国会議員」を含む専用区分、または団体名に現職国会議員氏名を含む団体）を優先抽出する。
- 1ページ目（その1）: pypdf テキスト層抽出 → 欠如時は A4横長正規化 + WinRT OCR により「公職の候補者の氏名」を取得し、
  `member_name_db.json` で国会議員 ID (`diet_member_id`) と照合する。
- 2ページ目（その2）: 紐づけられた国会議員関係団体に対し、pypdf テキストまたは `extract_seijishikin_finance` 互換の
  表罫線+WinRT OCR により収支5項目を抽出し、会計恒等式で検算する。
- (その7) 寄附明細: `extract_seijishikin_donors.extract_donors_from_linked_pdfs` を再利用して明細抽出し、
  非公開DBの `organization_politician_links` / `reports` / `donors` / `income_details` を更新した上で、
  公開DB (`data/political_funds_public.db`) と `seijishikin_donors.js` を再生成する。
"""

import argparse
from datetime import datetime, timezone, timedelta
import json
import os
import re
import sqlite3
import tempfile
import time
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple

from pypdf import PdfReader

import extract_seijishikin_donors as esd
import extract_seijishikin_finance as esf
import map_seijishikin_members as msm
import political_funds_db as pfdb


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PREF_CACHE = os.path.join(BASE_DIR, 'Reports', 'r7_pref_ocr_cache.json')
DEFAULT_PREF_MAP_JSON = os.path.join(BASE_DIR, 'Reports', 'r7_pref_member_map.json')
DEFAULT_PREF_DONOR_CACHE = os.path.join(BASE_DIR, 'Reports', 'r7_pref_donors_ocr_cache.json')

LOCAL_GOV_KEYWORDS = (
    '都道府県知事', '知事', '都道府県議会', '県議会', '府議会', '都議会', '道議会',
    '県議', '府議', '都議', '道議', '市議会', '区議会', '町議会', '村議会',
    '市議', '区議', '町議', '村議', '市長', '区長', '町長', '村長',
)


def atomic_write_json(path: str, data: Any) -> None:
    """一時ファイル経由で JSON をアトミック保存する。"""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f'{path}.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def normalize_compact_text(text: str) -> str:
    """NFKC 正規化の上、空白文字を除去した文字列を返す。"""
    return re.sub(r'[\s\u3000]+', '', unicodedata.normalize('NFKC', text or ''))


def build_unambiguous_member_tokens(member_db: Dict[str, Any], min_len: int = 3) -> Dict[str, str]:
    """
    `member_name_db.json` から曖昧性のない国会議員トークン（氏名・ふりがな・異体字・通称）を構築する。
    """
    token_hits: Dict[str, Set[str]] = {}
    for mem in member_db.get('members') or []:
        mid = str(mem.get('id') or '').strip()
        if not mid:
            continue
        candidates = (
            [mem.get('normalized_name', ''), mem.get('official_name', ''), mem.get('normalized_furigana', '')]
            + list(mem.get('aliases') or [])
            + list(mem.get('variant_names') or [])
        )
        for cand in candidates:
            compact = normalize_compact_text(cand)
            if len(compact) >= min_len:
                token_hits.setdefault(compact, set()).add(mid)
    return {tok: next(iter(mids)) for tok, mids in token_hits.items() if len(mids) == 1}


def match_org_name_member_hint(org_name: str, unambig_tokens: Dict[str, str]) -> Optional[Tuple[str, str]]:
    """
    団体名に含まれる最長の一意議員トークン `(token, diet_member_id)` を返す。
    短い表記（例: 遠藤敬）が別人物フルネーム（遠藤敬知）の部分文字列になるケースを避けるため、
    最長一致を優先し、直後が一般的な団体接尾辞でない1文字漢字名連結を抑制する。
    """
    compact_org = normalize_compact_text(org_name)
    if not compact_org:
        return None
    # 長いトークンから照合する
    sorted_tokens = sorted(unambig_tokens.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    for tok, mid in sorted_tokens:
        idx = compact_org.find(tok)
        if idx < 0:
            continue
        after_idx = idx + len(tok)
        # 団体名が「遠藤敬知後援会」のように直後が1文字漢字+一般団体語の場合は別人物名の可能性が高い
        if len(tok) <= 3 and after_idx < len(compact_org):
            next_ch = compact_org[after_idx]
            if re.match(r'^[\u4e00-\u9fff]$', next_ch):
                tail = compact_org[after_idx + 1:]
                if any(tail.startswith(sfx) for sfx in ('後援会', '事務所', '応援', 'と歩む', 'を支える', '君', '先生')):
                    continue
        return tok, mid
    return None


def select_priority_targets(
    conn: sqlite3.Connection,
    member_db: Dict[str, Any],
    prefecture: Optional[str] = None,
    include_mixed_category: bool = False,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    非公開DB内の都道府県 R7 対象行から、国会議員関係対象を抽出する。
    - `org_category` に「国会議員」を含む区分（「全4区分」等は既定除外、オプションで包含可）
    - または全都道府県団体名から国会議員フルネーム等に一致する団体
    """
    unambig_tokens = build_unambiguous_member_tokens(member_db)

    sql = '''
        SELECT r.report_id, r.org_id, o.pref_code, o.org_name, o.org_category,
               r.pdf_url, r.local_pdf_path, r.parse_status
        FROM reports r
        JOIN organizations o ON o.org_id = r.org_id
        WHERE r.fiscal_year = 'R7' AND o.pref_code != '00'
    '''
    params: List[Any] = []
    if prefecture:
        pref_norm = pfdb._resolve_pref_code(prefecture, default=prefecture) or prefecture
        sql += ' AND o.pref_code = ?'
        params.append(pref_norm)
    sql += ' ORDER BY o.pref_code, r.report_id'

    rows = conn.execute(sql, params).fetchall()
    targets: List[Dict[str, Any]] = []
    for r in rows:
        local_path = r['local_pdf_path'] or ''
        abs_pdf = local_path if os.path.isabs(local_path) else os.path.abspath(os.path.join(pfdb.BASE_DIR, local_path))
        if not local_path or not os.path.exists(abs_pdf) or not msm.is_valid_existing_pdf(abs_pdf):
            continue

        cat = r['org_category'] or ''
        is_cat_hit = ('国会議員' in cat) and (include_mixed_category or ('全' not in cat))
        name_hit = match_org_name_member_hint(r['org_name'] or '', unambig_tokens)
        if not is_cat_hit and not name_hit:
            continue

        reasons: List[str] = []
        if is_cat_hit:
            reasons.append('category')
        if name_hit:
            reasons.append('org_name')

        targets.append({
            'report_id': int(r['report_id']),
            'org_id': int(r['org_id']),
            'pref_code': r['pref_code'],
            'org_name': r['org_name'] or '',
            'org_category': cat,
            'pdf_url': r['pdf_url'] or '',
            'local_pdf_path': local_path,
            'abs_pdf': abs_pdf,
            'parse_status': r['parse_status'] or 'pending',
            'org_name_hint_token': name_hit[0] if name_hit else None,
            'org_name_hint_member_id': name_hit[1] if name_hit else None,
            'priority_reason': '+'.join(reasons),
        })
        if limit is not None and len(targets) >= limit:
            break

    return targets


def parse_page1_embedded_text(text: str) -> Dict[str, Any]:
    """
    1ページ目（その1）の PDF テキスト層から「公職の候補者の氏名」「公職の種類」「代表者の氏名」を抽出する。
    """
    norm_text = unicodedata.normalize('NFKC', text or '')
    lines = [re.sub(r'[ \t]+', ' ', ln).strip() for ln in norm_text.splitlines() if ln.strip()]

    candidate_names: List[str] = []
    office_types: List[str] = []
    rep_name = ''

    # 代表者の氏名
    for idx, ln in enumerate(lines):
        compact = re.sub(r'\s+', '', ln)
        if '代表者の氏名' in compact or re.match(r'^3代表者', compact):
            rest = re.sub(r'^.*?代表者の氏名', '', compact)
            rest = re.sub(r'[(（]姓[)）]|[(（]名[)）]', '', rest).strip()
            if rest and not any(k in rest for k in ('会計責任者', '4会計', '政治団体')):
                rep_name = rest
            elif idx + 1 < len(lines):
                nxt = re.sub(r'\s+', '', lines[idx + 1])
                if nxt and not any(k in nxt for k in ('会計責任者', '4会計', '事務担当者', '主たる事務所')):
                    rep_name = re.sub(r'^[（(]?姓[）)]?[（(]?名[）)]?', '', nxt)
            break

    # 公職の候補者・公職の種類
    for idx, ln in enumerate(lines):
        compact = re.sub(r'\s+', '', ln)
        m_cand = re.search(r'(?:公職の候補者等?|資金管理団体の届出をした者)の?氏名(?:等)?(?:\([23]人目\))?[（(]?姓?[）)]?[（(]?名?[）)]?(.+)$', compact)
        if m_cand:
            val = re.sub(r'^(?:\([23]人目\)|[（(]姓[）)][（(]名[）)]|公職の種類等?)', '', m_cand.group(1)).strip()
            if val and not any(k in val for k in ('公職の種類', '特例', '適用期間', '国会議員関係政治団体', '現職', '候補者')):
                if val not in candidate_names:
                    candidate_names.append(val)
        elif '公職の候補者の氏名' in compact or 'の氏名等' in compact:
            # 次行から氏名を取得する場合
            if idx + 1 < len(lines):
                nxt = re.sub(r'\s+', '', lines[idx + 1])
                if nxt and len(nxt) <= 16 and not any(k in nxt for k in ('公職の種類', '現職', '適用期間', '国会議員', '令和')):
                    nxt_clean = re.sub(r'^[（(]?姓[）)]?[（(]?名[）)]?', '', nxt)
                    if nxt_clean and nxt_clean not in candidate_names:
                        candidate_names.append(nxt_clean)

        for off in ('衆議院議員', '参議院議員', '都道府県知事', '知事', '都道府県議会議員', '市議会議員', '区議会議員', '市長', '区長'):
            if off in compact and off not in office_types:
                office_types.append(off)

    return {
        'candidate_names': candidate_names,
        'office_types': office_types,
        'rep_name': rep_name,
        'raw_lines': lines,
    }


def resolve_prefecture_member(
    page1_info: Dict[str, Any],
    org_name: str,
    org_name_hint_member_id: Optional[str],
    member_db: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    1ページ目抽出結果と団体名ヒントから現職国会議員 (`member_db` レコード) を同定する。
    地方自治体選挙の公職種別・地方政治家名を明示する場合は誤紐づけを防ぐため除外する。
    """
    candidate_names = [c for c in (page1_info.get('candidate_names') or []) if c and len(c) >= 2]
    office_types = page1_info.get('office_types') or []
    rep_name = page1_info.get('rep_name') or ''

    office_text = ''.join(office_types)
    house_hint = msm.office_type_to_house(office_types[0]) if office_types else None
    has_diet_office = ('衆議院' in office_text) or ('参議院' in office_text)
    has_local_office_only = (not has_diet_office) and any(k in office_text for k in LOCAL_GOV_KEYWORDS)

    # 1) 公職の候補者の氏名が取得できた場合は、これを最優先の真実源として照合する
    if candidate_names:
        for cand in candidate_names:
            hit = msm.lookup_member(cand, house=house_hint, db=member_db)
            if hit is None and house_hint is not None:
                hit = msm.lookup_member(cand, house=None, db=member_db)
            if hit is not None:
                return hit, f"matched_p1_candidate_{hit['match_type']}"
        # 候補者名が記載されているのに現職国会議員DBと一致しない場合は地方議員/元職等のため非紐づけ
        return None, 'unmatched_p1_candidate_not_diet_member'

    # 2) 公職種別が明確に地方自治体のみであれば紐づけない
    if has_local_office_only:
        return None, 'unmatched_local_office_only'

    # 3) 代表者が国会議員本人である場合
    if rep_name and len(rep_name) >= 2:
        hit = msm.lookup_member(rep_name, house=house_hint, db=member_db)
        if hit is None and house_hint is not None:
            hit = msm.lookup_member(rep_name, house=None, db=member_db)
        if hit is not None:
            return hit, f"matched_p1_rep_{hit['match_type']}"

    # 4) 1ページ目に候補者名がなく、かつ団体名が安全境界で現職国会議員名を含む場合
    if org_name_hint_member_id:
        for mem in member_db.get('members') or []:
            if str(mem.get('id')) == str(org_name_hint_member_id):
                return mem, 'matched_org_name_fallback'

    return None, 'unmatched_no_member_hit'


def parse_finance_embedded_text(text: str) -> Optional[Dict[str, Any]]:
    """
    2ページ目（その2）の埋め込みテキストから「1 収支の総括表」5項目を抽出し、会計恒等式検算を行う。
    """
    norm_text = unicodedata.normalize('NFKC', text or '')
    if not norm_text or ('収入総額' not in norm_text and '収支の状況' not in norm_text):
        return None

    lines = [re.sub(r'[ \t]+', ' ', ln).strip() for ln in norm_text.splitlines() if ln.strip()]

    def _find_line_amount(patterns: List[str]) -> Optional[int]:
        for ln in lines:
            compact = re.sub(r'\s+', '', ln)
            if any(re.search(pat, compact) for pat in patterns):
                # 末尾またはラベル後の数値トークン（カンマ区切り数字、0含む）
                tail = re.sub(r'^.*?(?:収入総額(?:\([^)]*\))?|前年からの繰越額|本年の収入額|支出総額|翌年への繰越額(?:\([^)]*\))?)', '', compact)
                nums = re.findall(r'\d[\d,]*', tail)
                if nums:
                    try:
                        return int(nums[-1].replace(',', ''))
                    except ValueError:
                        pass
        return None

    vals = [
        _find_line_amount([r'収入総額']),
        _find_line_amount([r'前年からの繰越額']),
        _find_line_amount([r'本年の収入額']),
        _find_line_amount([r'支出総額']),
        _find_line_amount([r'翌年への繰越額']),
    ]
    if sum(1 for v in vals if v is not None) < 4:
        return None

    res = esf.verify_and_finalize_finance(vals)
    res['page_used'] = 2
    res['source'] = 'pypdf_text'
    return res


def extract_prefecture_page1_batch(
    targets: List[Dict[str, Any]],
    cache: Dict[str, Any],
    cache_path: str,
    batch_size: int = 150,
    tmp_root: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    対象 PDF 群の1ページ目からハイブリッド方式（pypdfテキスト優先 + WinRT OCRバッチ）で
    公職の候補者・種別を抽出し、増分キャッシュに保存して返す。
    """
    results: Dict[str, Dict[str, Any]] = {}
    pending_ocr: List[Dict[str, Any]] = []

    for t in targets:
        key = t['local_pdf_path']
        cached = cache.get(key)
        if cached and cached.get('status') == 'ok':
            results[key] = cached
            continue

        abs_pdf = t['abs_pdf']
        try:
            rd = PdfReader(abs_pdf)
            p0_text = (rd.pages[0].extract_text() or '').strip() if len(rd.pages) > 0 else ''
        except Exception as e:
            entry = {
                'status': 'pdf_error',
                'error': str(e),
                'candidate_names': [],
                'office_types': [],
                'rep_name': '',
                'source': 'error',
            }
            cache[key] = entry
            results[key] = entry
            continue

        # 十分な日本語テキスト層がある場合は高速抽出
        if len(re.sub(r'\s+', '', p0_text)) >= 30 and any(k in p0_text for k in ('政治団体', '収支報告', '代表者')):
            parsed = parse_page1_embedded_text(p0_text)
            entry = {
                'status': 'ok',
                'source': 'pypdf_text',
                'candidate_names': parsed['candidate_names'],
                'office_types': parsed['office_types'],
                'rep_name': parsed['rep_name'],
            }
            cache[key] = entry
            results[key] = entry
        else:
            pending_ocr.append(t)

    atomic_write_json(cache_path, cache)
    if not pending_ocr:
        return results

    work_dir = tmp_root or tempfile.mkdtemp(prefix='_pref_p1_ocr_')
    created_tmp = tmp_root is None
    try:
        for start in range(0, len(pending_ocr), batch_size):
            batch = pending_ocr[start:start + batch_size]
            crop_dir = os.path.join(work_dir, f'batch_{start}')
            os.makedirs(crop_dir, exist_ok=True)
            render_dir = os.path.join(crop_dir, '_render')
            os.makedirs(render_dir, exist_ok=True)

            # 1) pypdf画像抽出 → 不可時はWinRTレンダリング
            winrt_needed: List[Tuple[str, str]] = []
            im_map: Dict[str, Any] = {}
            for item in batch:
                stem = f"r_{item['report_id']}"
                im = msm.normalize_page0_image_pypdf(item['abs_pdf'])
                if im is not None:
                    im_map[stem] = im
                else:
                    png_p = os.path.join(render_dir, f'{stem}_p0.png')
                    winrt_needed.append((item['abs_pdf'], png_p))

            if winrt_needed:
                msm.run_winrt_render_batch(winrt_needed, render_dir)
                for item in batch:
                    stem = f"r_{item['report_id']}"
                    png_p = os.path.join(render_dir, f'{stem}_p0.png')
                    if stem not in im_map and os.path.exists(png_p):
                        im_map[stem] = msm.Image.open(png_p)

            # 2) Crop A / C 生成 + OCR 一括実行
            ac_dir = os.path.join(crop_dir, '_ac')
            d_dir = os.path.join(crop_dir, '_d')
            os.makedirs(ac_dir, exist_ok=True)
            os.makedirs(d_dir, exist_ok=True)
            meta_by_stem: Dict[str, Dict[str, Any]] = {}
            for item in batch:
                stem = f"r_{item['report_id']}"
                im = im_map.get(stem)
                if im is None:
                    continue
                meta_by_stem[stem] = msm.save_dual_crops_from_image(im, stem, ac_dir, include_d=False)

            ocr_res = msm.run_winrt_ocr_batch(ac_dir, os.path.join(crop_dir, '_ac_ocr.json'), crop_dir)

            # 3) パース（必要時 Crop D 補完）
            d_stems: List[Dict[str, Any]] = []
            prelim: Dict[str, Dict[str, Any]] = {}
            for item in batch:
                stem = f"r_{item['report_id']}"
                meta = meta_by_stem.get(stem)
                if not meta:
                    entry = {
                        'status': 'render_failed',
                        'source': 'winrt_ocr',
                        'candidate_names': [],
                        'office_types': [],
                        'rep_name': '',
                    }
                    cache[item['local_pdf_path']] = entry
                    results[item['local_pdf_path']] = entry
                    continue

                a_words = msm.words_to_page_norm(
                    ocr_res.get(f'{stem}_A.png', {}),
                    meta['A'][0], meta['A'][1], meta['A'][2], meta['w'], meta['h'],
                )
                c_words = msm.words_to_page_norm(
                    ocr_res.get(f'{stem}_C.png', {}),
                    meta['C'][0], meta['C'][1], meta['C'][2], meta['w'], meta['h'],
                )
                parsed = msm.parse_ocr_candidate_box(a_words, c_words)
                prelim[stem] = {'a_words': a_words, 'c_words': c_words, 'parsed': parsed, 'meta': meta}
                if not parsed.get('candidate_names') and stem in im_map:
                    d_meta = msm.save_dual_crops_from_image(im_map[stem], stem, d_dir, include_d=True)
                    meta['D'] = d_meta['D']
                    d_stems.append(item)

            if d_stems:
                d_res = msm.run_winrt_ocr_batch(d_dir, os.path.join(crop_dir, '_d_ocr.json'), crop_dir)
                for item in d_stems:
                    stem = f"r_{item['report_id']}"
                    st = prelim[stem]
                    dm = st['meta']['D']
                    d_words = msm.words_to_page_norm(
                        d_res.get(f'{stem}_D.png', {}),
                        dm[0], dm[1], dm[2], st['meta']['w'], st['meta']['h'], pad=dm[3],
                    )
                    st['parsed'] = msm.parse_ocr_candidate_box(st['a_words'], st['c_words'], d_words)

            for item in batch:
                key = item['local_pdf_path']
                stem = f"r_{item['report_id']}"
                if stem not in prelim:
                    continue
                parsed = prelim[stem]['parsed']
                entry = {
                    'status': 'ok',
                    'source': 'winrt_ocr',
                    'candidate_names': parsed.get('candidate_names') or [],
                    'office_types': parsed.get('office_types') or [],
                    'rep_name': '',
                }
                cache[key] = entry
                results[key] = entry

            # メモリ解放 + 増分チェックポイント保存
            for im in im_map.values():
                try:
                    im.close()
                except Exception:
                    pass
            msm.shutil.rmtree(crop_dir, ignore_errors=True)
            atomic_write_json(cache_path, cache)
            print(f"[Stage3 P1 OCR] {min(start + batch_size, len(pending_ocr))}/{len(pending_ocr)} 完了", flush=True)
    finally:
        if created_tmp:
            msm.shutil.rmtree(work_dir, ignore_errors=True)

    return results


def _crop_cell_tight_for_pref(cell: Any, is_row0: bool = False) -> Optional[Any]:
    """セル上下の罫線残余・先頭行単位ラベルを除去し、数値インク外接矩形を切り出す。"""
    cw, ch = cell.size
    c_trim = cell.crop((2, max(2, int(ch * 0.08)), max(4, cw - 2), max(6, ch - max(2, int(ch * 0.08)))))
    if is_row0 and c_trim.height > 26:
        arr0 = esf.np.array(c_trim, dtype=esf.np.uint8)
        row_ink = (arr0 < 170).sum(axis=1)
        if row_ink[int(c_trim.height * 0.35):].sum() >= 15:
            for gy in range(int(c_trim.height * 0.14), int(c_trim.height * 0.35)):
                if row_ink[gy] <= 1 and row_ink[:gy].sum() > 0 and row_ink[gy + 1:].sum() >= 12:
                    c_trim = c_trim.crop((0, gy + 1, c_trim.width, c_trim.height))
                    break
    arr = esf.np.array(c_trim, dtype=esf.np.uint8)
    dark = arr < 170
    xs = esf.np.where(dark.sum(axis=0) >= 2)[0]
    ys = esf.np.where(dark.sum(axis=1) >= 2)[0]
    if len(xs) == 0 or len(ys) == 0:
        return None
    return c_trim.crop((
        max(0, int(xs.min()) - 4),
        max(0, int(ys.min()) - 4),
        min(c_trim.width, int(xs.max()) + 5),
        min(c_trim.height, int(ys.max()) + 5),
    ))


def build_tight_anchored_strip(cells: List[Any]) -> Tuple[Any, Dict[str, Any]]:
    """
    都道府県 PDF の1桁ゼロ・高DPI表向けに、各行セルの余白を詰めて「行N:」直横に配置した帯画像を生成する。
    """
    font_path = r'C:\Windows\Fonts\msgothic.ttc'
    font = esf.ImageFont.truetype(font_path, 34) if os.path.exists(font_path) else esf.ImageFont.load_default()
    canvas = esf.Image.new('L', (950, 780), 255)
    draw = esf.ImageDraw.Draw(canvas)
    y_ranges, blank_flags, x_starts, x_ends = [], [], [], []
    for r_i, cell in enumerate(cells):
        y_cur = 35 + r_i * 148
        draw.text((25, y_cur + 6), f"行{r_i + 1}:", fill=0, font=font)
        c_ink = _crop_cell_tight_for_pref(cell, is_row0=(r_i == 0))
        y_ranges.append((y_cur - 18, y_cur + 64))
        if c_ink is None:
            blank_flags.append(True)
            x_starts.append(120)
            x_ends.append(300)
            draw.text((128, y_cur + 6), '空欄 円', fill=0, font=font)
        else:
            blank_flags.append(False)
            scale = 44.0 / max(1, c_ink.height)
            nw = max(10, int(c_ink.width * scale))
            c_rs = c_ink.resize((nw, 44), esf.Image.Resampling.LANCZOS)
            canvas.paste(c_rs, (128, y_cur))
            x_starts.append(118)
            x_ends.append(128 + nw + 8)
            draw.text((128 + nw + 12, y_cur + 6), '円', fill=0, font=font)
    return canvas, {
        'row_y_ranges': y_ranges,
        'blank_flags': blank_flags,
        'cell_x_starts': x_starts,
        'cell_x_ends': x_ends,
        'anchor_x_min': 118,
    }


def extract_prefecture_page2_finance_batch(
    matched_targets: List[Dict[str, Any]],
    cache: Dict[str, Any],
    cache_path: str,
    batch_size: int = 120,
    tmp_root: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """
    国会議員に紐づいた都道府県団体 PDF の 2ページ目（その2）から収支5項目を抽出し検算する。
    """
    results: Dict[str, Dict[str, Any]] = {}
    pending_ocr: List[Dict[str, Any]] = []

    for t in matched_targets:
        key = f"fin::{t['local_pdf_path']}"
        cached = cache.get(key)
        if cached and cached.get('verified'):
            results[t['local_pdf_path']] = cached
            continue

        try:
            rd = PdfReader(t['abs_pdf'])
            p1_text = (rd.pages[1].extract_text() or '').strip() if len(rd.pages) > 1 else ''
        except Exception:
            p1_text = ''

        parsed_txt = parse_finance_embedded_text(p1_text) if len(re.sub(r'\s+', '', p1_text)) >= 20 else None
        if parsed_txt and parsed_txt.get('verified') in ('exact', 'exact_zero_inferred', 'exact_cross_variant', 'computed_from_verified_4'):
            cache[key] = parsed_txt
            results[t['local_pdf_path']] = parsed_txt
        else:
            pending_ocr.append(t)

    atomic_write_json(cache_path, cache)
    if not pending_ocr:
        return results

    work_dir = tmp_root or tempfile.mkdtemp(prefix='_pref_p2_fin_')
    created_tmp = tmp_root is None
    try:
        for start in range(0, len(pending_ocr), batch_size):
            batch = pending_ocr[start:start + batch_size]
            b_dir = os.path.join(work_dir, f'fin_{start}')
            os.makedirs(b_dir, exist_ok=True)
            render_dir = os.path.join(b_dir, '_render')
            os.makedirs(render_dir, exist_ok=True)

            # 1) 2ページ目画像抽出 / WinRT レンダリング
            winrt_items: List[Dict[str, Any]] = []
            im_map: Dict[str, Any] = {}
            for item in batch:
                stem = f"f_{item['report_id']}"
                im = esf.load_pdf_page_image_pypdf(item['abs_pdf'], page_index=1)
                if im is not None:
                    im_map[stem] = im
                else:
                    winrt_items.append({
                        'pdf': item['abs_pdf'],
                        'page_index': 1,
                        'png': os.path.join(render_dir, f'{stem}_p1.png'),
                    })

            if winrt_items:
                esf.run_winrt_render_pages_batch(winrt_items, render_dir)
                for item in batch:
                    stem = f"f_{item['report_id']}"
                    png_p = os.path.join(render_dir, f'{stem}_p1.png')
                    if stem not in im_map and os.path.exists(png_p):
                        im_map[stem] = esf.Image.open(png_p)

            # 2) アンカー付きストリップ画像生成 + OCR
            strip_dir = os.path.join(b_dir, '_strips')
            top_dir = os.path.join(b_dir, '_tops')
            fb_dir = os.path.join(b_dir, '_fb')
            os.makedirs(strip_dir, exist_ok=True)
            os.makedirs(top_dir, exist_ok=True)
            os.makedirs(fb_dir, exist_ok=True)

            strip_meta_map: Dict[str, Any] = {}
            cells_by_stem: Dict[str, List[Any]] = {}
            top_dims: Dict[str, Tuple[int, int]] = {}
            for item in batch:
                stem = f"f_{item['report_id']}"
                im = im_map.get(stem)
                if im is None:
                    continue
                det = esf.extract_summary_table_cells(im)
                if det is not None and det.get('cells'):
                    cells = det['cells']
                    cells_by_stem[stem] = cells
                    strip_im, strip_meta = esf.build_anchored_strip_image(cells)
                    sp = os.path.join(strip_dir, f'{stem}_strip.png')
                    strip_im.save(sp)
                    strip_meta_map[stem] = strip_meta
                else:
                    # 上半分全体をフォールバック OCR
                    w, h = im.size
                    top = im.crop((0, 0, w, int(h * 0.48)))
                    fp = os.path.join(top_dir, f'{stem}_top.png')
                    top.save(fp)
                    top_dims[stem] = top.size

            ocr_strips = esf.run_winrt_ocr_batch(strip_dir, os.path.join(b_dir, '_strips_ocr.json'), b_dir)
            ocr_tops = esf.run_winrt_ocr_batch(top_dir, os.path.join(b_dir, '_tops_ocr.json'), b_dir)

            tight_meta_map: Dict[str, Any] = {}
            prelim: Dict[str, Dict[str, Any]] = {}
            for item in batch:
                stem = f"f_{item['report_id']}"
                if stem in strip_meta_map:
                    words = (ocr_strips.get(f'{stem}_strip.png') or {}).get('words') or []
                    values, _ = esf.parse_strip_ocr_words(words, strip_meta_map[stem])
                    fin = esf.verify_and_finalize_finance(values, strip_meta_map[stem].get('blank_flags'))
                    prelim[stem] = fin
                    if fin['verified'] in ('partial', 'unverified') and stem in cells_by_stem:
                        t_im, t_meta = build_tight_anchored_strip(cells_by_stem[stem])
                        t_im.save(os.path.join(fb_dir, f'{stem}_tight.png'))
                        tight_meta_map[stem] = t_meta
                elif stem in top_dims:
                    words = (ocr_tops.get(f'{stem}_top.png') or {}).get('words') or []
                    values, _ = esf.parse_full_table_fallback_ocr(words, top_dims[stem][0], top_dims[stem][1])
                    prelim[stem] = esf.verify_and_finalize_finance(values)
                else:
                    prelim[stem] = {'verified': 'unverified'}

            if tight_meta_map:
                fb_res = esf.run_winrt_ocr_batch(fb_dir, os.path.join(b_dir, '_fb_ocr.json'), b_dir)
                for item in batch:
                    stem = f"f_{item['report_id']}"
                    fn_fb = f'{stem}_tight.png'
                    if stem in tight_meta_map and fn_fb in fb_res:
                        words = (fb_res.get(fn_fb) or {}).get('words') or []
                        t_meta = tight_meta_map[stem]
                        values, _ = esf.parse_strip_ocr_words(words, t_meta)
                        fin_fb = esf.verify_and_finalize_finance(values, t_meta.get('blank_flags'))
                        if fin_fb['verified'] in ('exact', 'exact_zero_inferred', 'computed_from_verified_4'):
                            prelim[stem] = fin_fb
                        elif prelim[stem].get('verified') == 'unverified' and fin_fb.get('verified') == 'partial':
                            prelim[stem] = fin_fb

            for item in batch:
                stem = f"f_{item['report_id']}"
                fin = prelim.get(stem) or {'verified': 'unverified'}
                fin['page_used'] = 2
                fin['source'] = 'winrt_ocr'
                key = f"fin::{item['local_pdf_path']}"
                cache[key] = fin
                results[item['local_pdf_path']] = fin

            for im in im_map.values():
                try:
                    im.close()
                except Exception:
                    pass
            msm.shutil.rmtree(b_dir, ignore_errors=True)
            atomic_write_json(cache_path, cache)
            print(f"[Stage3 P2 収支] {min(start + batch_size, len(pending_ocr))}/{len(pending_ocr)} 完了", flush=True)
    finally:
        if created_tmp:
            msm.shutil.rmtree(work_dir, ignore_errors=True)

    return results


def sync_prefecture_results_to_dbs(
    matched_items: List[Dict[str, Any]],
    donor_result: Optional[Dict[str, Any]],
    private_db_path: str = pfdb.DEFAULT_PRIVATE_DB_PATH,
    public_db_path: str = pfdb.DEFAULT_PUBLIC_DB_PATH,
    donors_js_path: str = pfdb.DEFAULT_DONORS_JS_PATH,
    export_outputs: bool = True,
) -> Dict[str, Any]:
    """
    都道府県 R7 の議員紐づけ・2ページ目収支サマリー・(その7)寄附明細を
    非公開DBへ冪等登録し、公開DBと `seijishikin_donors.js` を再エクスポートする。
    """
    conn = pfdb.init_db(private_db_path, is_private=True)
    linked_count = 0
    parsed_report_count = 0
    donor_orgs = 0
    inserted_details = 0
    now_iso = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds')

    parsed_by_unique_org = (donor_result or {}).get('parsed_by_org') or {}
    try:
        pfdb.seed_prefectures(conn)
        pfdb.sync_politicians_from_data_js(conn, pfdb.DEFAULT_DATA_JS)

        with conn:
            for item in matched_items:
                report_id = int(item['report_id'])
                org_id = int(item['org_id'])
                mem = item['matched_member']
                diet_member_id = str(mem['id'])

                pol_row = conn.execute(
                    'SELECT politician_id FROM politicians WHERE diet_member_id = ?',
                    (diet_member_id,),
                ).fetchone()
                if not pol_row:
                    continue
                pol_id = int(pol_row[0])

                # organization_politician_links 登録
                source_cand = ', '.join(((item.get('p1') or {}).get('candidate_names') or [])[:3]) or item.get('org_name_hint_token') or ''
                conn.execute(
                    '''INSERT INTO organization_politician_links (
                           org_id, politician_id, fiscal_year, is_primary, match_status, ocr_verified, source_candidate_name
                       )
                       VALUES (?, ?, 'R7', 1, ?, ?, ?)
                       ON CONFLICT(org_id, politician_id, fiscal_year) DO UPDATE SET
                         match_status = COALESCE(excluded.match_status, organization_politician_links.match_status),
                         ocr_verified = COALESCE(excluded.ocr_verified, organization_politician_links.ocr_verified),
                         source_candidate_name = COALESCE(excluded.source_candidate_name, organization_politician_links.source_candidate_name)''',
                    (org_id, pol_id, item.get('match_status'), (item.get('p1') or {}).get('source'), source_cand),
                )
                linked_count += 1

                fin = item.get('finance') or {}
                ver = fin.get('verified') or 'unverified'
                is_verified = ver in ('exact', 'exact_zero_inferred', 'exact_cross_variant', 'computed_from_verified_4', 'manual_verified')
                parse_status = 'parsed' if is_verified else 'pending'

                conn.execute(
                    '''UPDATE reports
                       SET carry_over_prev = ?,
                           income_current_year = ?,
                           total_income = ?,
                           total_expense = ?,
                           carry_over_next = ?,
                           parse_status = ?,
                           verified_status = ?,
                           page_used = ?,
                           parsed_at = ?
                       WHERE report_id = ?''',
                    (
                        fin.get('carried_over_prev') if is_verified else None,
                        fin.get('income_current_year') if is_verified else None,
                        fin.get('income_total') if is_verified else None,
                        fin.get('expenditure_total') if is_verified else None,
                        fin.get('carried_over_next') if is_verified else None,
                        parse_status,
                        ver,
                        fin.get('page_used') or 2,
                        now_iso,
                        report_id,
                    ),
                )
                if is_verified:
                    parsed_report_count += 1

                u_key = item.get('unique_org_key')
                donor_items = parsed_by_unique_org.get(u_key) or []
                cnt = pfdb.upsert_donor_and_income_details(conn, report_id, donor_items)
                if cnt > 0:
                    donor_orgs += 1
                    inserted_details += cnt

        priv_stats = pfdb.get_db_stats(conn)
    finally:
        conn.close()

    pub_counts = None
    donors_js_res = None
    if export_outputs:
        pub_counts = pfdb.export_public_db(private_db_path, public_db_path)
        donors_js_res = pfdb.export_donors_js(public_db_path, donors_js_path)

    return {
        'linked_orgs': linked_count,
        'verified_finance_reports': parsed_report_count,
        'donor_orgs': donor_orgs,
        'inserted_income_details': inserted_details,
        'private_stats': priv_stats,
        'public_counts': pub_counts,
        'donors_js': donors_js_res,
    }


def run_prefecture_r7_pipeline(
    private_db_path: str = pfdb.DEFAULT_PRIVATE_DB_PATH,
    public_db_path: str = pfdb.DEFAULT_PUBLIC_DB_PATH,
    donors_js_path: str = pfdb.DEFAULT_DONORS_JS_PATH,
    cache_path: str = DEFAULT_PREF_CACHE,
    donor_cache_path: str = DEFAULT_PREF_DONOR_CACHE,
    pref_map_json_path: str = DEFAULT_PREF_MAP_JSON,
    prefecture: Optional[str] = None,
    include_mixed_category: bool = False,
    limit: Optional[int] = None,
    batch_size: int = 150,
    skip_donors: bool = False,
) -> Dict[str, Any]:
    """Stage 3 都道府県 R7 抽出パイプラインのメインエントリ。"""
    t0 = time.time()
    member_db = msm.load_member_name_db()

    cache: Dict[str, Any] = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    conn = pfdb.init_db(private_db_path, is_private=True)
    try:
        targets = select_priority_targets(
            conn,
            member_db,
            prefecture=prefecture,
            include_mixed_category=include_mixed_category,
            limit=limit,
        )
    finally:
        conn.close()

    print(f"[Stage3 開始] 優先対象都道府県PDF: {len(targets)} 件 (混在区分含む={include_mixed_category})", flush=True)

    # 1) 1ページ目抽出 + 国会議員マッチング
    p1_results = extract_prefecture_page1_batch(targets, cache, cache_path, batch_size=batch_size)
    matched_items: List[Dict[str, Any]] = []
    match_breakdown: Dict[str, int] = {}

    for t in targets:
        p1 = p1_results.get(t['local_pdf_path']) or {}
        mem, m_status = resolve_prefecture_member(
            p1,
            t['org_name'],
            t['org_name_hint_member_id'],
            member_db,
        )
        match_breakdown[m_status] = match_breakdown.get(m_status, 0) + 1
        if mem is not None:
            matched_items.append({
                **t,
                'p1': p1,
                'matched_member': mem,
                'match_status': m_status,
                'unique_org_key': f"{t['pref_code']}_{t['report_id']}_{t['org_name']}",
            })

    print(
        f"[Stage3 紐づけ結果] 一致: {len(matched_items)} / {len(targets)} 件 "
        f"(ユニーク議員: {len({m['matched_member']['id'] for m in matched_items})} 名) 内訳={match_breakdown}",
        flush=True,
    )

    # 2) 2ページ目 収支5項目抽出・検算
    fin_results = extract_prefecture_page2_finance_batch(matched_items, cache, cache_path, batch_size=min(batch_size, 120))
    fin_verified_counts: Dict[str, int] = {}
    for item in matched_items:
        fin = fin_results.get(item['local_pdf_path']) or {'verified': 'unverified'}
        item['finance'] = fin
        v = fin.get('verified') or 'unverified'
        fin_verified_counts[v] = fin_verified_counts.get(v, 0) + 1
    print(f"[Stage3 収支検算] {fin_verified_counts}", flush=True)

    # 3) (その7) 寄附明細抽出用マップ JSON 生成 & 抽出
    map_records = []
    for item in matched_items:
        mem = item['matched_member']
        rel_pdf = os.path.relpath(item['abs_pdf'], pfdb.BASE_DIR).replace('\\', '/')
        base_pdf = os.path.basename(item['abs_pdf'])
        map_records.append({
            'pdf_filename': f"{item['pref_code']}_{item['report_id']}_{base_pdf}",
            'local_path': rel_pdf,
            'source_url': item['pdf_url'],
            'org_name': item['unique_org_key'],
            'db_org_name': item['org_name'],
            'pref_code': item['pref_code'],
            'report_id': item['report_id'],
            'diet_member_id': mem['id'],
            'diet_member_name': mem.get('normalized_name') or '',
            'match_status': item['match_status'],
            'finance': item['finance'],
        })
    atomic_write_json(pref_map_json_path, {
        'metadata': {
            'fiscal_year': '令和7年',
            'scope': 'prefectures_r7',
            'generated_at': datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'),
        },
        'records': map_records,
    })

    donor_result = None
    if not skip_donors and map_records:
        donor_result = esd.extract_donors_from_linked_pdfs(
            map_json_path=pref_map_json_path,
            cache_path=donor_cache_path,
        )
        print(
            f"[Stage3 寄附明細抽出] 団体={donor_result['target_orgs']} / "
            f"(その7)ページ={donor_result['son7_pages']} / "
            f"明細={donor_result['total_donation_rows']}",
            flush=True,
        )

    # 4) DB・公開DB・JS 反映
    db_res = sync_prefecture_results_to_dbs(
        matched_items,
        donor_result,
        private_db_path=private_db_path,
        public_db_path=public_db_path,
        donors_js_path=donors_js_path,
        export_outputs=True,
    )
    elapsed = round(time.time() - t0, 1)
    summary = {
        'elapsed_sec': elapsed,
        'targets_scanned': len(targets),
        'matched_orgs': len(matched_items),
        'unique_matched_members': len({m['matched_member']['id'] for m in matched_items}),
        'match_breakdown': match_breakdown,
        'finance_verified_counts': fin_verified_counts,
        'db_sync': {
            'linked_orgs': db_res['linked_orgs'],
            'verified_finance_reports': db_res['verified_finance_reports'],
            'donor_orgs': db_res['donor_orgs'],
            'inserted_income_details': db_res['inserted_income_details'],
            'public_counts': db_res['public_counts'],
            'public_db_bytes': os.path.getsize(public_db_path) if os.path.exists(public_db_path) else 0,
            'donors_js_bytes': os.path.getsize(donors_js_path) if os.path.exists(donors_js_path) else 0,
        },
    }
    print(f"[Stage3 完了] {json.dumps(summary, ensure_ascii=False)}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description='Stage 3: 47都道府県 R7 政治資金収支報告書 抽出・DB統合')
    parser.add_argument('--prefecture', help='対象都道府県コードまたは名称（例: 01, 東京都）')
    parser.add_argument('--include-mixed-category', action='store_true', help='全4区分（政党・国会議員・資金管理・その他）も含める')
    parser.add_argument('--limit', type=int, default=None, help='先頭 N 件のみ処理（テスト用）')
    parser.add_argument('--batch-size', type=int, default=150, help='WinRT バッチサイズ')
    parser.add_argument('--cache', default=DEFAULT_PREF_CACHE, help='1P/2P OCRキャッシュJSONパス')
    parser.add_argument('--donor-cache', default=DEFAULT_PREF_DONOR_CACHE, help='寄附明細OCRキャッシュJSONパス')
    parser.add_argument('--skip-donors', action='store_true', help='(その7)寄附明細抽出をスキップ')
    args = parser.parse_args()

    run_prefecture_r7_pipeline(
        cache_path=args.cache,
        donor_cache_path=args.donor_cache,
        prefecture=args.prefecture,
        include_mixed_category=args.include_mixed_category,
        limit=args.limit,
        batch_size=args.batch_size,
        skip_donors=args.skip_donors,
    )


if __name__ == '__main__':
    main()
