# -*- coding: utf-8 -*-
"""
donor_name_normalizer.py - 寄附者（法人・政治団体）名称の OCR 正規化 & 辞書ベース名寄せ

- カタカナ OCR 誤認識（ノレ→ル、ノヾ→パ、冫ヤ→ジャ、工→エ、中黒・スラッシュ混入等）および
  囲み法人格（膕/靨→(株)、囿→(有)、先頭 '(' 欠落補完）を正規化
- 政治団体マスタ (`organizations`) および法人エイリアス辞書 (`donor_name_aliases.json`) と
  照合し、表記揺れを正式名称へ名寄せする。
"""

import difflib
import json
import os
import re
import sqlite3
import unicodedata
from typing import Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DONOR_ALIASES_JSON = os.path.join(BASE_DIR, 'donor_name_aliases.json')

_SMALL_TO_LARGE_KANA = str.maketrans('ァィゥェォャュョッ', 'アイウエオヤユヨツ')


def normalize_org_or_corp_name(name: str, donor_type: str = '法人その他の団体') -> str:
    """法人・政治団体名称の OCR 誤認識（囲み文字・カタカナ崩れ・不要記号）を正規化する。"""
    s = unicodedata.normalize('NFKC', name or '').strip()
    if not s:
        return ''

    # 1) 囲み法人格・政党名誤字・ノイズ記号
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
    # 漢字「一」がカタカナや記号に挟まれている場合は長音「ー」
    s = re.sub(r'(?<=[ァ-ヶー・/、,\s])一(?=[ァ-ヶー・/、,\sこ冫じ]|$)', 'ー', s)
    # カタカナ間の不要な区切り記号（/ , 、 ~ ' ′ 空白 ・）を先に除去
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\s]+(?=[ァ-ヶーこ冫じヾゞノハ])', '', s)
    # 漢字「工」が「ン」「ー」「ア」の前にある場合は「エ」
    s = re.sub(r'工(?=[ンーア])', 'エ', s)
    # 「ノレ」がカタカナに隣接している場合は「ル」
    s = re.sub(r'(?<=[ァ-ヶー])ノレ|ノレ(?=[ァ-ヶー])', 'ル', s)
    # 「ノヾ」「ハヾ」「ヾ」->「パ」、「ノゞ」->「バ」
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\sノハ]*ヾ', 'パ', s)
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\sノハ]*ゞ', 'バ', s)
    # 「冫ヤ」「じヤ」「こ冫ヤ」->「ジャ」
    s = re.sub(r'(?:こ?冫|じ)[・/\s]*ヤ', 'ジャ', s)
    # 「シ・ン」「シ/ン」「し/ン」「じ/ン」->「シン」
    s = re.sub(r'[シしじ][・/、,\'\s]+ン', 'シン', s)
    # 残ったカタカナ間の区切り記号を除去
    s = re.sub(r'(?<=[ァ-ヶー])[・/、,~′\'\s]+(?=[ァ-ヶー])', '', s)
    # 「(株)ェ」->「(株)エ」
    s = re.sub(r'(\([株有]\))ェ', r'\1エ', s)
    # 先頭/末尾の残り記号を除去
    s = re.sub(r"^[\s'′`^―\-・/,、]+|[\s'′`^―\-・/,、]+$", '', s).strip()
    return s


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


def build_org_dictionary(conn: sqlite3.Connection) -> Dict[str, str]:
    """DB 内 `organizations` マスタから政治団体辞書 `{正規化キー: 正式団体名}` を構築する。"""
    org_dict: Dict[str, str] = {}
    rows = conn.execute('SELECT org_name FROM organizations ORDER BY org_id').fetchall()
    for row in rows:
        raw_name = str(row[0] or '').strip()
        if not raw_name:
            continue
        # 分冊サフィックス（（１／１１）〔...〕）を除去した団体名本体を登録
        clean_name = re.sub(r'（[０-９0-9]+／[０-９0-9]+）.*$', '', raw_name).strip()
        if not clean_name:
            continue
        key = norm_donor_match_key(clean_name)
        if key and key not in org_dict:
            org_dict[key] = clean_name
    return org_dict


class DonorDictionaryResolver:
    """正規化ルール＋政治団体マスタ／法人エイリアス辞書による高速名寄せリゾルバ。"""

    def __init__(
        self,
        org_dict: Optional[Dict[str, str]] = None,
        alias_dict: Optional[Dict[str, str]] = None,
    ):
        self.org_dict = org_dict or {}
        self.alias_dict = alias_dict if alias_dict is not None else load_donor_aliases()
        # あいまい一致高速化のため (先頭1文字, 長さバケット) でインデックス化
        self._org_buckets: Dict[str, List[str]] = {}
        for k in self.org_dict:
            if len(k) >= 5:
                self._org_buckets.setdefault(k[0], []).append(k)

    def resolve(self, name: str, donor_type: str = '法人その他の団体') -> str:
        cleaned = normalize_org_or_corp_name(name, donor_type=donor_type)
        if not cleaned:
            return ''
        key = norm_donor_match_key(cleaned)
        if not key:
            return cleaned

        # 1) 法人・頻出エイリアス辞書
        if key in self.alias_dict:
            return self.alias_dict[key]

        # 2) 政治団体マスタ辞書（完全正規化一致 → 軽微な1文字誤字の類似一致）
        if donor_type == '政治団体' and self.org_dict:
            if key in self.org_dict:
                return self.org_dict[key]
            if len(key) >= 6:
                cands = self._org_buckets.get(key[0], [])
                near = [ck for ck in cands if abs(len(ck) - len(key)) <= 2]
                if near:
                    matches = difflib.get_close_matches(key, near, n=1, cutoff=0.90)
                    if matches:
                        return self.org_dict[matches[0]]

        return cleaned
