# -*- coding: utf-8 -*-
"""
donor_name_normalizer.py - 寄附者（法人・政治団体）名称の単一正規化パイプライン & 辞書名寄せ

固定実行順序 (`canonicalize_donor`):
  1. `normalize_org_or_corp_name()`: OCR 囲み法人格・カタカナ崩れ・`、車盟`→`連盟` 等の正規化
  2. `infer_donor_type_from_name()`: 正規化後名称からの `個人` → `政治団体` / `法人その他の団体` 補正
  3. `donor_overrides.json`: 目視確定済みオーバーライドの適用（再抽出耐性）
  4. `DonorDictionaryResolver`:
     - 法人エイリアス辞書 (`donor_name_aliases.json`)
     - 政治団体マスタ辞書 (`organizations` テーブル完全正規化一致 / 類似一致 >= 0.90)
     - 受領団体コンテキスト（都道府県＋業種キーワード）による一意一致限定（`len == 1` のみ）補完
"""

import difflib
import json
import os
import re
import sqlite3
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DONOR_ALIASES_JSON = os.path.join(BASE_DIR, 'donor_name_aliases.json')
DEFAULT_DONOR_OVERRIDES_JSON = os.path.join(BASE_DIR, 'donor_overrides.json')

_SMALL_TO_LARGE_KANA = str.maketrans('ァィゥェォャュョッ', 'アイウエオヤユヨツ')

INDUSTRY_KEYWORDS = (
    '税理士',
    '歯科医師',
    '医師',
    '薬剤師',
    '看護',
    '柔道整復',
    '整復師',
    '行政書士',
    '司法書士',
    '土地家屋調査士',
    '社会保険労務士',
    '公認会計士',
    '建築士',
    '建設',
    'トラック',
    '宅建',
    '商工',
    '農政',
    '漁政',
    '林政',
)


def normalize_org_or_corp_name(name: str, donor_type: str = '法人その他の団体') -> str:
    """法人・政治団体名称の OCR 誤認識（囲み文字・カタカナ崩れ・不要記号）を正規化する。"""
    s = unicodedata.normalize('NFKC', name or '').strip()
    if not s:
        return ''

    # 1) 囲み法人格・政党名誤字・ノイズ記号（区分判定前にも安全に適用できるルール）
    s = s.replace('靨', '(株)').replace('膕', '(株)').replace('囿', '(有)')
    s = s.replace('自山民主党', '自由民主党')
    s = re.sub(r'[、,]?車盟$', '連盟', s)
    s = re.sub(r"^[\s'′`^―\-]+|[\s'′`^―\-]+$", '', s).strip()

    # EC()SS -> ECOSS
    s = re.sub(r'([A-Z]{2})\(\)([A-Z]{2})', r'\1O\2', s)

    if donor_type not in ('法人その他の団体', '政治団体'):
        return s

    # 先頭の閉じていない '(' がカタカナ・漢字・英字の前にある場合は '(株)' の欠落とみなす
    if s.startswith('(') and ')' not in s and re.match(r'^\([ァ-ヶ一-龠A-Za-z]', s):
        s = '(株)' + s[1:]

    # 2) カタカナ列内の OCR 誤読補正
    s = re.sub(r'(?<=[ァ-ヶー・/、,\s])一(?=[ァ-ヶー・/、,\sこ冫じ]|$)', 'ー', s)
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\s]+(?=[ァ-ヶーこ冫じヾゞノハ])', '', s)
    s = re.sub(r'工(?=[ンーア])', 'エ', s)
    s = re.sub(r'(?<=[ァ-ヶー])ノレ|ノレ(?=[ァ-ヶー])', 'ル', s)
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\sノハ]*ヾ', 'パ', s)
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\sノハ]*ゞ', 'バ', s)
    s = re.sub(r'(?:こ?冫|じ)[・/\s]*ヤ', 'ジャ', s)
    s = re.sub(r'[シしじ][・/、,\'\s]+ン', 'シン', s)
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\s]+(?=[ァ-ヶー])', '', s)
    s = re.sub(r'(\([株有]\))ェ', r'\1エ', s)
    s = re.sub(r"^[\s'′`^―\-・/,、]+|[\s'′`^―\-・/,、]+$", '', s).strip()
    return s


def infer_donor_type_from_name(name: str, current_type: str) -> str:
    """正規化済み名称から、ヘッダ読み落としで '個人' とされた法人・政治団体を補正する。"""
    if current_type != '個人':
        return current_type
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', name or ''))
    if re.search(
        r'(?:株式会社|有限会社|合同会社|合資会社|\(株\)|\(有\)|㈱|㈲|一般社団法人|公益財団法人|医療法人|協同組合|商工会|医師会|歯科医師会|薬剤師会|看護協会)',
        comp,
    ):
        return '法人その他の団体'
    if re.search(
        r'(?:総?支部|後援会|政治連盟|連盟|政経|研究会|協議会|委員会|政策会|の会|を育てる会|を支援する会|を守る会)$|^政治連盟$|(?:自由民主党|立憲民主党|公明党|日本維新の会|国民民主党|日本共産党|れいわ新選組|社会民主党|参政党)',
        comp,
    ):
        return '政治団体'
    return current_type


def is_truncated_org_name(name: str) -> bool:
    """末尾が連盟・支部・後援会・(株) 等だが文字数が極端に短く左端欠損が疑われるか判定する。"""
    comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', name or ''))
    if not comp:
        return False
    if re.search(r'(?:政治連盟|連盟|総?支部|後援会)$', comp) and len(comp) <= 6:
        # 「日本医師連盟」(6文字) など完全な全国団体名は除外
        if not comp.startswith(('日本', '全国', '東京', '大阪', '京都', '北海')):
            return True
    if re.fullmatch(r'\([株有]\).{0,2}', comp):
        return True
    return False


def norm_donor_match_key(name: str) -> str:
    """辞書照合用の正規化キーを生成する（法人格・空白・記号・小書き仮名差を吸収）。"""
    s = unicodedata.normalize('NFKC', name or '').upper()
    s = re.sub(r'(?:株式会社|有限会社|合同会社|合資会社|\(株\)|\(有\)|㈱|㈲)', '', s)
    s = re.sub(r'[\s・/、,~′\'`^―\-()（）]', '', s)
    s = s.translate(_SMALL_TO_LARGE_KANA)
    s = s.replace('ー', '')
    return s


def load_donor_aliases(path: str = DEFAULT_DONOR_ALIASES_JSON) -> Dict[str, str]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        raw = payload.get('aliases', {}) if isinstance(payload, dict) else {}
        out: Dict[str, str] = {}
        for k, v in raw.items():
            out[norm_donor_match_key(k)] = str(v).strip()
        return out
    except Exception:
        return {}


def load_donor_overrides(path: str = DEFAULT_DONOR_OVERRIDES_JSON) -> Dict[Tuple[str, str], Dict[str, str]]:
    """目視確定済みの個別補正辞書を `(source_pdf_name, norm_match_key)` で索引化して読み込む。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        entries = payload.get('overrides', []) if isinstance(payload, dict) else []
        out: Dict[Tuple[str, str], Dict[str, str]] = {}
        for item in entries:
            pdf_name = str(item.get('source_pdf_name') or '').strip()
            match_name = str(item.get('match_name') or '').strip()
            if match_name:
                out[(pdf_name, norm_donor_match_key(match_name))] = {
                    'donor_name': str(item.get('donor_name') or '').strip(),
                    'donor_type': str(item.get('donor_type') or '').strip(),
                    'prefecture': str(item.get('prefecture') or '').strip(),
                }
        return out
    except Exception:
        return {}


def build_org_dictionary(conn: sqlite3.Connection) -> Dict[str, str]:
    """DB 内 `organizations` マスタから政治団体辞書 `{正規化キー: 正式団体名}` を構築する。"""
    org_dict: Dict[str, str] = {}
    rows = conn.execute('SELECT org_name FROM organizations ORDER BY org_id').fetchall()
    for row in rows:
        raw_name = str(row[0] or '').strip()
        if not raw_name:
            continue
        clean_name = re.sub(r'（[０-９0-9]+／[０-９0-9]+）.*$', '', raw_name).strip()
        if not clean_name:
            continue
        key = norm_donor_match_key(clean_name)
        if key and key not in org_dict:
            org_dict[key] = clean_name
    return org_dict


def build_org_entries_by_pref(conn: sqlite3.Connection) -> Dict[str, List[str]]:
    """都道府県コード別の政治団体名リストを構築する（コンテキスト一意一致補完用）。"""
    by_pref: Dict[str, List[str]] = {}
    seen: Dict[str, set] = {}
    rows = conn.execute('SELECT pref_code, org_name FROM organizations ORDER BY org_id').fetchall()
    for pref_code, raw_name in rows:
        p = str(pref_code or '00').strip()
        clean_name = re.sub(r'（[０-９0-9]+／[０-９0-9]+）.*$', '', str(raw_name or '')).strip()
        if not clean_name:
            continue
        s = seen.setdefault(p, set())
        if clean_name not in s:
            s.add(clean_name)
            by_pref.setdefault(p, []).append(clean_name)
    return by_pref


class DonorDictionaryResolver:
    """正規化ルール＋政治団体マスタ／法人エイリアス／コンテキスト一意補完リゾルバ。"""

    def __init__(
        self,
        org_dict: Optional[Dict[str, str]] = None,
        alias_dict: Optional[Dict[str, str]] = None,
        org_by_pref: Optional[Dict[str, List[str]]] = None,
        overrides: Optional[Dict[Tuple[str, str], Dict[str, str]]] = None,
    ):
        self.org_dict = org_dict or {}
        self.alias_dict = alias_dict if alias_dict is not None else load_donor_aliases()
        self.org_by_pref = org_by_pref or {}
        self.overrides = overrides if overrides is not None else load_donor_overrides()
        self._org_buckets: Dict[str, List[str]] = {}
        for k in self.org_dict:
            if len(k) >= 5:
                self._org_buckets.setdefault(k[0], []).append(k)

    def _resolve_context_unique(
        self, cleaned: str, recipient_org_name: str, recipient_pref_code: str
    ) -> Optional[str]:
        """
        欠損疑いのある短い政治団体名に対し、受領団体の都道府県＋業種キーワードで
        organizations マスタを絞り込み、候補が厳密に 1 件に一意特定できた場合のみ返す。
        """
        if not recipient_pref_code or not is_truncated_org_name(cleaned):
            return None
        pref_orgs = self.org_by_pref.get(recipient_pref_code, [])
        if not pref_orgs:
            return None
        key_suffix = norm_donor_match_key(cleaned)
        if len(key_suffix) < 3:
            return None

        # 受領団体名から業種キーワードを抽出
        rec_comp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', recipient_org_name or ''))
        matched_kws = [kw for kw in INDUSTRY_KEYWORDS if kw in rec_comp]
        if not matched_kws:
            return None

        candidates = []
        for org_name in pref_orgs:
            ok = norm_donor_match_key(org_name)
            if ok.endswith(key_suffix) and any(kw in org_name for kw in matched_kws):
                candidates.append(org_name)

        if len(candidates) == 1:
            return candidates[0]
        return None

    def resolve_with_meta(
        self,
        name: str,
        donor_type: str = '法人その他の団体',
        recipient_org_name: str = '',
        recipient_pref_code: str = '',
        source_pdf_name: str = '',
    ) -> Dict[str, str]:
        """単一パイプラインで正規化・区分判定・辞書/コンテキスト/オーバーライド解決を行う。"""
        # Step 1: 基本正規化（区分非依存の囲み文字・、車盟→連盟等）
        pre_norm = normalize_org_or_corp_name(name, donor_type='個人')
        # Step 2: 区分判定
        resolved_type = infer_donor_type_from_name(pre_norm, donor_type)
        # Step 3: 法人・政治団体向けカタカナ正規化
        cleaned = normalize_org_or_corp_name(pre_norm, donor_type=resolved_type)
        resolved_type = infer_donor_type_from_name(cleaned, resolved_type)

        if not cleaned:
            return {'donor_name': '', 'donor_type': resolved_type, 'prefecture': '', 'resolution_method': 'raw'}

        key = norm_donor_match_key(cleaned)
        method = 'normalized' if cleaned != (name or '').strip() else 'raw'

        # Step 4: 目視確定オーバーライド
        ov = self.overrides.get((source_pdf_name, key)) or self.overrides.get(('', key))
        if ov and ov.get('donor_name'):
            return {
                'donor_name': ov['donor_name'],
                'donor_type': ov.get('donor_type') or resolved_type,
                'prefecture': ov.get('prefecture') or '',
                'resolution_method': 'override',
            }

        if not key:
            return {'donor_name': cleaned, 'donor_type': resolved_type, 'prefecture': '', 'resolution_method': method}

        # Step 5: 法人・頻出エイリアス辞書
        if key in self.alias_dict:
            return {
                'donor_name': self.alias_dict[key],
                'donor_type': resolved_type,
                'prefecture': '',
                'resolution_method': 'alias',
            }

        # Step 6: 政治団体マスタ辞書（完全正規化一致 → 類似一致 >= 0.90）
        if resolved_type == '政治団体' and self.org_dict:
            if key in self.org_dict:
                return {
                    'donor_name': self.org_dict[key],
                    'donor_type': resolved_type,
                    'prefecture': '',
                    'resolution_method': 'org_dict',
                }
            if len(key) >= 6:
                cands = self._org_buckets.get(key[0], [])
                near = [ck for ck in cands if abs(len(ck) - len(key)) <= 2]
                if near:
                    matches = difflib.get_close_matches(key, near, n=1, cutoff=0.90)
                    if matches:
                        return {
                            'donor_name': self.org_dict[matches[0]],
                            'donor_type': resolved_type,
                            'prefecture': '',
                            'resolution_method': 'org_dict_fuzzy',
                        }

            # Step 7: コンテキスト一意一致補完（len(candidates) == 1 のみ）
            ctx_hit = self._resolve_context_unique(cleaned, recipient_org_name, recipient_pref_code)
            if ctx_hit:
                return {
                    'donor_name': ctx_hit,
                    'donor_type': resolved_type,
                    'prefecture': '',
                    'resolution_method': 'context_unique',
                }

        return {'donor_name': cleaned, 'donor_type': resolved_type, 'prefecture': '', 'resolution_method': method}

    def resolve(
        self,
        name: str,
        donor_type: str = '法人その他の団体',
        recipient_org_name: str = '',
        recipient_pref_code: str = '',
        source_pdf_name: str = '',
    ) -> str:
        return self.resolve_with_meta(
            name,
            donor_type=donor_type,
            recipient_org_name=recipient_org_name,
            recipient_pref_code=recipient_pref_code,
            source_pdf_name=source_pdf_name,
        )['donor_name']


def canonicalize_donor(
    name: str,
    donor_type: str = '個人',
    recipient_org_name: str = '',
    recipient_pref_code: str = '',
    source_pdf_name: str = '',
    resolver: Optional[DonorDictionaryResolver] = None,
) -> Dict[str, str]:
    """寄附者名称・区分を単一パイプラインで正規化・名寄せする共通エントリポイント。"""
    res = resolver if resolver is not None else DonorDictionaryResolver()
    return res.resolve_with_meta(
        name,
        donor_type=donor_type,
        recipient_org_name=recipient_org_name,
        recipient_pref_code=recipient_pref_code,
        source_pdf_name=source_pdf_name,
    )
