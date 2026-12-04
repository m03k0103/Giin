# -*- coding: utf-8 -*-
"""
political_funds_db.py - 二層（非公開・公開）政治資金収支報告書 SQLite DB 構築・同期モジュール

個人情報保護のため、詳細住所を保持する「非公開用 DB」と、詳細住所カラムを物理除外して
都道府県・職業のみを保持する「公開用 DB」および Web 配信用 JS (`seijishikin_donors.js`) を分離管理する。
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from build_r7_download_list import strip_pdf_noise
import donor_name_normalizer as dnn
from parsers import CITY_TO_PREF, FOREIGN_COUNTRIES, PREFECTURES as PARSER_PREFECTURES

# Windows環境におけるコンソール文字化け（CP932 / UTF-8）対策
if sys.platform == 'win32':
    if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
        try:
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PRIVATE_DB_PATH = os.path.join(BASE_DIR, 'data', 'private', 'political_funds_private.db')
DEFAULT_PUBLIC_DB_PATH = os.path.join(BASE_DIR, 'data', 'political_funds_public.db')
DEFAULT_DB_PATH = DEFAULT_PRIVATE_DB_PATH
DEFAULT_DONORS_JS_PATH = os.path.join(BASE_DIR, 'seijishikin_donors.js')

DEFAULT_DATA_JS = os.path.join(BASE_DIR, 'data.js')
DEFAULT_MAP_JSON = os.path.join(BASE_DIR, 'seijishikin_member_map.json')
DEFAULT_PAGES_CSV = os.path.join(BASE_DIR, 'R7_Pages.csv')
DEFAULT_R7_LIST_CSV = os.path.join(BASE_DIR, 'Reports', '2025_download_list.csv')

PREFECTURES: List[Tuple[str, str, str]] = [
    ('00', '総務省', '全国'),
    ('01', '北海道', '北海道'),
    ('02', '青森県', '東北'),
    ('03', '岩手県', '東北'),
    ('04', '宮城県', '東北'),
    ('05', '秋田県', '東北'),
    ('06', '山形県', '東北'),
    ('07', '福島県', '東北'),
    ('08', '茨城県', '関東'),
    ('09', '栃木県', '関東'),
    ('10', '群馬県', '関東'),
    ('11', '埼玉県', '関東'),
    ('12', '千葉県', '関東'),
    ('13', '東京都', '関東'),
    ('14', '神奈川県', '関東'),
    ('15', '新潟県', '中部'),
    ('16', '富山県', '中部'),
    ('17', '石川県', '中部'),
    ('18', '福井県', '中部'),
    ('19', '山梨県', '中部'),
    ('20', '長野県', '中部'),
    ('21', '岐阜県', '中部'),
    ('22', '静岡県', '中部'),
    ('23', '愛知県', '中部'),
    ('24', '三重県', '近畿'),
    ('25', '滋賀県', '近畿'),
    ('26', '京都府', '近畿'),
    ('27', '大阪府', '近畿'),
    ('28', '兵庫県', '近畿'),
    ('29', '奈良県', '近畿'),
    ('30', '和歌山県', '近畿'),
    ('31', '鳥取県', '中国'),
    ('32', '島根県', '中国'),
    ('33', '岡山県', '中国'),
    ('34', '広島県', '中国'),
    ('35', '山口県', '中国'),
    ('36', '徳島県', '四国'),
    ('37', '香川県', '四国'),
    ('38', '愛媛県', '四国'),
    ('39', '高知県', '四国'),
    ('40', '福岡県', '九州・沖縄'),
    ('41', '佐賀県', '九州・沖縄'),
    ('42', '長崎県', '九州・沖縄'),
    ('43', '熊本県', '九州・沖縄'),
    ('44', '大分県', '九州・沖縄'),
    ('45', '宮崎県', '九州・沖縄'),
    ('46', '鹿児島県', '九州・沖縄'),
    ('47', '沖縄県', '九州・沖縄'),
]

PREF_NAME_TO_CODE: Dict[str, str] = {name: code for code, name, _ in PREFECTURES}

def load_party_colors(palette_path: Optional[str] = None) -> Dict[str, str]:
    """party_colors.js（唯一のカラーパレット定義）から政党別 HEX カラーを読み込む。"""
    target = palette_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'party_colors.js')
    if not os.path.exists(target):
        return {}
    try:
        with open(target, 'r', encoding='utf-8') as f:
            raw = f.read()
        m = re.search(r'window\.PARTY_COLOR_MAP\s*=\s*(\{.*?\})\s*;', raw, re.DOTALL)
        if m:
            data = json.loads(m.group(1))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
    except Exception:
        pass
    return {}


_PARTY_COLOR_MAP: Dict[str, str] = load_party_colors()

PARTIES: List[Tuple[str, str, str]] = [
    ('自民', '自由民主党', _PARTY_COLOR_MAP.get('自民', '#64748B')),
    ('立憲', '立憲民主党', _PARTY_COLOR_MAP.get('立憲', '#64748B')),
    ('維新', '日本維新の会', _PARTY_COLOR_MAP.get('維新', '#64748B')),
    ('国民', '国民民主党', _PARTY_COLOR_MAP.get('国民', '#64748B')),
    ('公明', '公明党', _PARTY_COLOR_MAP.get('公明', '#64748B')),
    ('参政', '参政党', _PARTY_COLOR_MAP.get('参政', '#64748B')),
    ('みらい', 'チームみらい', _PARTY_COLOR_MAP.get('みらい', '#64748B')),
    ('共産', '日本共産党', _PARTY_COLOR_MAP.get('共産', '#64748B')),
    ('いのち', 'いのちの党（旧・れいわ新選組）', _PARTY_COLOR_MAP.get('いのち', '#64748B')),
    ('社民', '社会民主党', _PARTY_COLOR_MAP.get('社民', '#64748B')),
    ('保守', '日本保守党', _PARTY_COLOR_MAP.get('保守', '#64748B')),
    ('中道', '中道改革連合', _PARTY_COLOR_MAP.get('中道', '#64748B')),
    ('民主改革の会', '民主改革の会', _PARTY_COLOR_MAP.get('民主改革の会', '#64748B')),
    ('沖縄', '沖縄の風', _PARTY_COLOR_MAP.get('沖縄', '#0284C7')),
    ('無所属', '無所属', _PARTY_COLOR_MAP.get('無所属', '#64748B')),
]

PARTY_MATCH_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ('自民', ('自由民主党', '自民党', '国民政治協会')),
    ('立憲', ('立憲民主党',)),
    ('維新', ('日本維新の会', '維新の会')),
    ('国民', ('国民民主党',)),
    ('公明', ('公明党',)),
    ('共産', ('日本共産党',)),
    ('参政', ('参政党',)),
    ('社民', ('社会民主党', '社民党')),
    ('いのち', ('いのちの党', 'れいわ新選組')),
    ('みらい', ('チームみらい',)),
    ('保守', ('日本保守党',)),
    ('中道', ('中道改革連合',)),
    ('民主改革の会', ('民主改革の会',)),
]

_TOKYO_WARDS = (
    '千代田区', '中央区', '港区', '新宿区', '文京区', '台東区', '墨田区', '江東区',
    '品川区', '目黒区', '大田区', '世田谷区', '渋谷区', '中野区', '杉並区', '豊島区',
    '北区', '荒川区', '板橋区', '練馬区', '足立区', '葛飾区', '江戸川区',
)

_SHORT_PREF_PREFIX = [
    ('北海道', '北海道'), ('東京都', '東京都'), ('大阪府', '大阪府'), ('京都府', '京都府'),
    ('東京', '東京都'), ('大阪', '大阪府'), ('京都', '京都府'),
] + [(p[:-1], p) for p in PARSER_PREFECTURES if p.endswith('県')]

OCCUPATION_CATEGORIES = (
    '会社役員',
    '会社員',
    '医師・医療',
    '弁護士・士業',
    '自営業・個人事業',
    '団体役員・職員',
    '農林水産業',
    '公務員・議員',
    '無職',
    'その他・不明',
    '法人・団体',
    '政治団体',
)


def normalize_prefecture_from_address(address: str) -> str:
    """住所文字列から都道府県名（47都道府県・日本国外・不明）を抽出・正規化する。"""
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', address or ''))
    if not s or s in ('-', '―', '不明', 'なし'):
        return '不明'
    for pref in PARSER_PREFECTURES:
        if pref in s:
            return pref
    for ward in _TOKYO_WARDS:
        if s.startswith(ward):
            return '東京都'
    for city, pref in CITY_TO_PREF.items():
        if city in s:
            return pref
    for short, full in _SHORT_PREF_PREFIX:
        if s.startswith(short):
            return full
    for fc in FOREIGN_COUNTRIES:
        if fc in s:
            return '日本国外'
    if re.search(r'[A-Za-z]{4,}', s):
        return '日本国外'
    return '不明'


def normalize_occupation(occ_raw: str, donor_type: str = '個人') -> str:
    """職業文字列を代表カテゴリへ正規化する。法人・政治団体は団体種別を返す。"""
    dt = (donor_type or '').strip()
    if dt == '政治団体':
        return '政治団体'
    if '法人' in dt:
        return '法人・団体'

    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', occ_raw or ''))
    if not s or s in ('-', '―', '不明', 'なし', '未記載'):
        return 'その他・不明'
    if re.search(r'無職|主婦|主夫|年金|退職|無$', s):
        return '無職'
    if re.search(r'(?:医師|歯科医|医|看護|薬剤|獣医|病院|クリニック|医療法人)', s):
        return '医師・医療'
    if re.search(r'(?:弁護士|税理士|公認会計士|司法書士|行政書士|社会保険労務士|弁理士|不動産鑑定士|士業)', s):
        return '弁護士・士業'
    if re.search(r'(?:団体役員|団体職員|組合|労組|協会|NPO|法人役員|学校|宗教|福祉|商工会|医師会|漁協|農協|JA|生協)', s):
        return '団体役員・職員'
    if re.search(r'(?:会社役員|役員|代表取締役|取締役|監査役|執行役|社長|会長|専務|常務|企業経営|経営者|実業家|代表者)', s):
        return '会社役員'
    if re.search(r'(?:会社員|社員|従業員|サラリーマン|勤務|銀行員|事務員|エンジニア|研究員|記者|パート|アルバイト)', s):
        return '会社員'
    if re.search(r'(?:公務員|議員|大臣|知事|市長|区長|町長|村長|教諭|教員|教授|講師|教職|自衛官|警察官)', s):
        return '公務員・議員'
    if re.search(r'(?:農業|林業|漁業|水産業|酪農|畜産|農家|漁師|農林)', s):
        return '農林水産業'
    if re.search(r'(?:自営業|自営|個人事業|商店|飲食|小売|建設|不動産業|商業|工業|作家|デザイナー|芸術|住職|僧侶|牧師|神職|投資)', s):
        return '自営業・個人事業'
    return 'その他・不明'


def _clean_key_token(text: str) -> str:
    s = unicodedata.normalize('NFKC', text or '')
    s = re.sub(r'[\s　・･,，.。\-ー―‐()（）\[\]]+', '', s)
    return s.lower()


def make_donor_key(
    donor_type: str,
    donor_name: str,
    full_address: str = '',
    prefecture: str = '',
) -> str:
    """名寄せ用の一意匿名キー (`d_<sha256[:16]>`) を生成する。詳細住所がある場合は同姓同名×別住所を厳密分離する。"""
    t_norm = _clean_key_token(donor_type or '個人')
    n_norm = _clean_key_token(donor_name)
    a_norm = _clean_key_token(full_address)
    if not a_norm:
        a_norm = _clean_key_token(prefecture or '不明')
    basis = f'{t_norm}|{n_norm}|{a_norm}'
    digest = hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]
    return f'd_{digest}'


def build_ddl_script(include_private_columns: bool = True) -> str:
    """非公開用（詳細住所あり）または公開用（詳細住所カラム物理除外）の SQLite DDL を生成する。"""
    donor_addr_col = "    full_address TEXT DEFAULT '',\n" if include_private_columns else ''
    income_addr_col = "    payer_address TEXT DEFAULT '',\n" if include_private_columns else ''
    expense_addr_col = "    payee_address TEXT DEFAULT '',\n" if include_private_columns else ''

    return f'''
PRAGMA foreign_keys = ON;

-- 1. 都道府県・届出先マスタ（00=総務省, 01..47=都道府県）
CREATE TABLE IF NOT EXISTS prefectures (
    pref_code TEXT PRIMARY KEY,
    pref_name TEXT NOT NULL,
    region TEXT NOT NULL
);

-- 2. 公開URLマスタ
CREATE TABLE IF NOT EXISTS source_urls (
    source_url_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pref_code TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    category TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'published',
    published_date TEXT,
    page_type TEXT,
    target_url TEXT NOT NULL,
    sub_url TEXT,
    notes TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (pref_code, fiscal_year, target_url),
    FOREIGN KEY (pref_code) REFERENCES prefectures(pref_code)
);

-- 3. 国会議員（政治家）マスタ（data.js と diet_member_id で直結）
CREATE TABLE IF NOT EXISTS politicians (
    politician_id INTEGER PRIMARY KEY AUTOINCREMENT,
    diet_member_id TEXT UNIQUE,
    name TEXT NOT NULL,
    furigana TEXT,
    office_type TEXT,
    house TEXT,
    constituency TEXT,
    party TEXT,
    pref_code TEXT,
    elections INTEGER,
    gender TEXT,
    profile_url TEXT,
    UNIQUE (name, office_type),
    FOREIGN KEY (pref_code) REFERENCES prefectures(pref_code)
);

-- 4. 政治団体マスタ
CREATE TABLE IF NOT EXISTS organizations (
    org_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_name TEXT NOT NULL,
    org_category TEXT,
    law_clause TEXT,
    representative_name TEXT,
    treasurer_name TEXT,
    pref_code TEXT NOT NULL DEFAULT '00',
    politician_id INTEGER,
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    UNIQUE (org_name, pref_code),
    FOREIGN KEY (pref_code) REFERENCES prefectures(pref_code),
    FOREIGN KEY (politician_id) REFERENCES politicians(politician_id) ON DELETE SET NULL
);

-- 5. 政治団体 × 国会議員 多対多紐づけテーブル
CREATE TABLE IF NOT EXISTS organization_politician_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL,
    politician_id INTEGER NOT NULL,
    fiscal_year TEXT NOT NULL DEFAULT '',
    is_primary INTEGER NOT NULL DEFAULT 1,
    match_status TEXT,
    ocr_verified TEXT,
    source_candidate_name TEXT,
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (org_id, politician_id, fiscal_year),
    FOREIGN KEY (org_id) REFERENCES organizations(org_id) ON DELETE CASCADE,
    FOREIGN KEY (politician_id) REFERENCES politicians(politician_id) ON DELETE CASCADE
);

-- 5b. 政党マスタ
CREATE TABLE IF NOT EXISTS parties (
    party_id INTEGER PRIMARY KEY AUTOINCREMENT,
    party_name TEXT NOT NULL UNIQUE,
    official_name TEXT DEFAULT '',
    color_hex TEXT DEFAULT ''
);

-- 5c. 政治団体 × 政党 紐づけ管理テーブル（政治団体:政党 = 1:N、重複なし）
CREATE TABLE IF NOT EXISTS organization_party_links (
    party_link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL,
    party_id INTEGER NOT NULL,
    link_source TEXT NOT NULL DEFAULT 'auto',
    confidence REAL NOT NULL DEFAULT 1.0,
    matched_rule TEXT DEFAULT '',
    is_verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (org_id, party_id),
    FOREIGN KEY (org_id) REFERENCES organizations(org_id) ON DELETE CASCADE,
    FOREIGN KEY (party_id) REFERENCES parties(party_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_org_party_links_org ON organization_party_links(org_id);
CREATE INDEX IF NOT EXISTS idx_org_party_links_party ON organization_party_links(party_id);

-- 6. 収支報告書サマリー（団体 × 年度別）
CREATE TABLE IF NOT EXISTS reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL,
    fiscal_year TEXT NOT NULL,
    carry_over_prev INTEGER DEFAULT 0,
    income_current_year INTEGER DEFAULT 0,
    total_income INTEGER DEFAULT 0,
    total_expense INTEGER DEFAULT 0,
    carry_over_next INTEGER DEFAULT 0,
    pdf_url TEXT NOT NULL,
    local_pdf_path TEXT,
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    parse_status TEXT NOT NULL DEFAULT 'pending',
    verified_status TEXT,
    page_used INTEGER,
    parsed_at TEXT,
    grant_expense_total INTEGER DEFAULT NULL,
    grant_expense_itemized_total INTEGER DEFAULT NULL,
    grant_expense_other_total INTEGER DEFAULT NULL,
    grant_reconcile_status TEXT DEFAULT NULL,
    expense_reconcile_status TEXT DEFAULT NULL,
    UNIQUE (org_id, fiscal_year),
    FOREIGN KEY (org_id) REFERENCES organizations(org_id) ON DELETE CASCADE
);

-- 7. 名寄せ済み寄附者マスタ（公開用DBでは詳細住所カラムを物理除外）
CREATE TABLE IF NOT EXISTS donors (
    donor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    donor_key TEXT NOT NULL UNIQUE,
    donor_type TEXT NOT NULL,
    donor_name TEXT NOT NULL,
{donor_addr_col}    office_address TEXT DEFAULT '',
    prefecture TEXT NOT NULL DEFAULT '不明',
    occupation_raw TEXT DEFAULT '',
    occupation_category TEXT NOT NULL DEFAULT 'その他・不明',
    org_donor_type TEXT DEFAULT '',
    org_donor_name TEXT DEFAULT '',
    org_occupation_raw TEXT DEFAULT '',
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- 8. 収入・寄附明細（公開用DBでは詳細住所カラムを物理除外）
CREATE TABLE IF NOT EXISTS income_details (
    income_id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL,
    donor_id INTEGER,
    donor_type TEXT NOT NULL DEFAULT '個人',
    category TEXT NOT NULL,
    payer_name TEXT NOT NULL,
{income_addr_col}    office_address TEXT DEFAULT '',
    payer_prefecture TEXT NOT NULL DEFAULT '不明',
    payer_occupation TEXT DEFAULT '',
    occupation_category TEXT NOT NULL DEFAULT 'その他・不明',
    amount INTEGER NOT NULL,
    transaction_date TEXT DEFAULT '',
    org_donor_type TEXT DEFAULT '',
    org_payer_name TEXT DEFAULT '',
    org_payer_occupation TEXT DEFAULT '',
    org_transaction_date TEXT DEFAULT '',
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    FOREIGN KEY (report_id) REFERENCES reports(report_id) ON DELETE CASCADE,
    FOREIGN KEY (donor_id) REFERENCES donors(donor_id) ON DELETE SET NULL
);

-- 9. 支出明細（公開用DBでは詳細住所カラムを物理除外）
CREATE TABLE IF NOT EXISTS expense_details (
    expense_id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL,
    expense_group TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL,
    sub_category TEXT DEFAULT '',
    purpose TEXT DEFAULT '',
    payee_name TEXT NOT NULL,
{expense_addr_col}    office_address TEXT DEFAULT '',
    payee_prefecture TEXT NOT NULL DEFAULT '不明',
    recipient_type TEXT NOT NULL DEFAULT '不明',
    recipient_org_id INTEGER DEFAULT NULL,
    is_other_aggregate INTEGER NOT NULL DEFAULT 0,
    amount INTEGER NOT NULL,
    transaction_date TEXT DEFAULT '',
    org_payee_name TEXT DEFAULT '',
    org_transaction_date TEXT DEFAULT '',
    source_pdf_name TEXT DEFAULT '',
    org_source_pdf_name TEXT DEFAULT '',
    FOREIGN KEY (report_id) REFERENCES reports(report_id) ON DELETE CASCADE
);

-- インデックス
CREATE INDEX IF NOT EXISTS idx_politicians_diet_member_id ON politicians(diet_member_id);
CREATE INDEX IF NOT EXISTS idx_organizations_politician_id ON organizations(politician_id);
CREATE INDEX IF NOT EXISTS idx_org_pol_links_pol_year ON organization_politician_links(politician_id, fiscal_year);
CREATE INDEX IF NOT EXISTS idx_reports_year ON reports(fiscal_year);
CREATE INDEX IF NOT EXISTS idx_reports_parse_status ON reports(parse_status);
CREATE INDEX IF NOT EXISTS idx_donors_type ON donors(donor_type);
CREATE INDEX IF NOT EXISTS idx_donors_name ON donors(donor_name);
CREATE INDEX IF NOT EXISTS idx_donors_pref ON donors(prefecture);
CREATE INDEX IF NOT EXISTS idx_donors_occ ON donors(occupation_category);
CREATE INDEX IF NOT EXISTS idx_income_report_id ON income_details(report_id);
CREATE INDEX IF NOT EXISTS idx_income_donor_id ON income_details(donor_id);
CREATE INDEX IF NOT EXISTS idx_income_payer ON income_details(payer_name);
CREATE INDEX IF NOT EXISTS idx_expense_report_id ON expense_details(report_id);
CREATE INDEX IF NOT EXISTS idx_expense_payee ON expense_details(payee_name);
CREATE INDEX IF NOT EXISTS idx_expense_recipient_org ON expense_details(recipient_org_id);

-- 国会議員 × 年度別 収支集計ビュー
CREATE VIEW IF NOT EXISTS v_politician_yearly_summary AS
SELECT
    p.politician_id,
    p.diet_member_id,
    p.name AS politician_name,
    p.house,
    p.party,
    pr.pref_name,
    r.fiscal_year,
    COUNT(DISTINCT o.org_id) AS org_count,
    SUM(COALESCE(r.income_current_year, 0)) AS sum_income_current_year,
    SUM(COALESCE(r.total_income, 0)) AS sum_total_income,
    SUM(COALESCE(r.total_expense, 0)) AS sum_total_expense,
    SUM(COALESCE(r.carry_over_next, 0)) AS sum_carry_over_next
FROM politicians p
JOIN organization_politician_links l ON p.politician_id = l.politician_id
JOIN organizations o ON l.org_id = o.org_id
JOIN reports r ON o.org_id = r.org_id AND (l.fiscal_year = r.fiscal_year OR l.fiscal_year = '')
LEFT JOIN prefectures pr ON p.pref_code = pr.pref_code
GROUP BY p.politician_id, p.diet_member_id, p.name, p.house, p.party, pr.pref_name, r.fiscal_year;

-- 政治団体・紐づけ議員・収支報告書結合ビュー
CREATE VIEW IF NOT EXISTS v_organization_report_overview AS
SELECT
    o.org_id,
    o.org_name,
    o.org_category,
    o.law_clause,
    pr.pref_code,
    pr.pref_name AS filing_authority,
    p.politician_id,
    p.diet_member_id,
    p.name AS politician_name,
    l.match_status,
    r.report_id,
    r.fiscal_year,
    r.carry_over_prev,
    r.income_current_year,
    r.total_income,
    r.total_expense,
    r.carry_over_next,
    r.parse_status,
    r.verified_status,
    r.pdf_url,
    r.local_pdf_path
FROM organizations o
LEFT JOIN prefectures pr ON o.pref_code = pr.pref_code
LEFT JOIN reports r ON o.org_id = r.org_id
LEFT JOIN organization_politician_links l
    ON o.org_id = l.org_id AND (r.report_id IS NULL OR l.fiscal_year = r.fiscal_year OR l.fiscal_year = '')
LEFT JOIN politicians p ON COALESCE(l.politician_id, o.politician_id) = p.politician_id;

-- 寄附者 × 政治家 × 政党 × 年度 集計ビュー（公開可能項目のみ）
CREATE VIEW IF NOT EXISTS v_donor_politician_totals AS
SELECT
    d.donor_id,
    d.donor_key,
    d.donor_type,
    d.donor_name,
    d.prefecture,
    d.occupation_category,
    r.fiscal_year,
    p.politician_id,
    p.diet_member_id,
    p.name AS politician_name,
    p.party,
    o.org_id,
    o.org_name,
    SUM(i.amount) AS total_amount,
    COUNT(*) AS gift_count
FROM income_details i
JOIN donors d ON i.donor_id = d.donor_id
JOIN reports r ON i.report_id = r.report_id
JOIN organizations o ON r.org_id = o.org_id
LEFT JOIN politicians p ON p.politician_id = COALESCE(
    (SELECT l2.politician_id
     FROM organization_politician_links l2
     WHERE l2.org_id = o.org_id AND (l2.fiscal_year = r.fiscal_year OR l2.fiscal_year = '')
     ORDER BY l2.is_primary DESC, l2.link_id ASC
     LIMIT 1),
    o.politician_id
)
GROUP BY
    d.donor_id, d.donor_key, d.donor_type, d.donor_name, d.prefecture, d.occupation_category,
    r.fiscal_year, p.politician_id, p.diet_member_id, p.name, p.party, o.org_id, o.org_name;

-- 政治家 × 年度 × 寄附者区分別 統計ビュー
CREATE VIEW IF NOT EXISTS v_politician_donor_stats AS
SELECT
    politician_id,
    diet_member_id,
    politician_name,
    party,
    fiscal_year,
    donor_type,
    COUNT(DISTINCT donor_id) AS unique_donors,
    SUM(total_amount) AS total_amount,
    ROUND(CAST(SUM(total_amount) AS REAL) / NULLIF(COUNT(DISTINCT donor_id), 0), 1) AS avg_amount_per_donor
FROM v_donor_politician_totals
WHERE politician_id IS NOT NULL
GROUP BY politician_id, diet_member_id, politician_name, party, fiscal_year, donor_type;

-- (その13) 寄附・交付金 合計額 vs (その15) 明細合計額 突合ビュー
CREATE VIEW IF NOT EXISTS v_grant_reconciliation AS
SELECT
    r.report_id,
    o.org_id,
    o.pref_code,
    o.org_name,
    o.org_category,
    r.fiscal_year,
    r.grant_expense_total,
    r.grant_expense_itemized_total,
    r.grant_expense_other_total,
    r.grant_reconcile_status,
    COALESCE(SUM(CASE WHEN e.category = '寄附・交付金' THEN e.amount ELSE 0 END), 0) AS detail_total_sum,
    COALESCE(SUM(CASE WHEN e.category = '寄附・交付金' AND e.is_other_aggregate = 0 THEN e.amount ELSE 0 END), 0) AS detail_itemized_sum,
    COALESCE(SUM(CASE WHEN e.category = '寄附・交付金' AND e.is_other_aggregate = 1 THEN e.amount ELSE 0 END), 0) AS detail_other_sum,
    COUNT(CASE WHEN e.category = '寄附・交付金' AND e.is_other_aggregate = 0 THEN 1 END) AS detail_itemized_count,
    CASE
        WHEN r.grant_expense_total IS NULL THEN NULL
        ELSE r.grant_expense_total - COALESCE(SUM(CASE WHEN e.category = '寄附・交付金' THEN e.amount ELSE 0 END), 0)
    END AS grant_diff
FROM reports r
JOIN organizations o ON o.org_id = r.org_id
LEFT JOIN expense_details e ON e.report_id = r.report_id
GROUP BY r.report_id;

-- 政治資金 収入・支出 ネットワーク統合ビュー（可視化基盤用）
CREATE VIEW IF NOT EXISTS v_org_fund_flows AS
SELECT
    'income' AS flow_direction,
    r.fiscal_year,
    o.org_id,
    o.pref_code,
    o.org_name,
    i.donor_type AS counterparty_type,
    i.payer_name AS counterparty_name,
    NULL AS counterparty_org_id,
    i.payer_prefecture AS counterparty_prefecture,
    i.amount,
    i.transaction_date,
    i.category,
    '' AS expense_group,
    0 AS is_other_aggregate
FROM income_details i
JOIN reports r ON r.report_id = i.report_id
JOIN organizations o ON o.org_id = r.org_id
UNION ALL
SELECT
    'expense' AS flow_direction,
    r.fiscal_year,
    o.org_id,
    o.pref_code,
    o.org_name,
    e.recipient_type AS counterparty_type,
    e.payee_name AS counterparty_name,
    e.recipient_org_id AS counterparty_org_id,
    e.payee_prefecture AS counterparty_prefecture,
    e.amount,
    e.transaction_date,
    e.category,
    e.expense_group,
    e.is_other_aggregate
FROM expense_details e
JOIN reports r ON r.report_id = e.report_id
JOIN organizations o ON o.org_id = r.org_id;

-- 政治団体 × 政党 × 国会議員 紐づけ統合ビュー（重複排除・未紐づけ団体も含む）
-- 1) 政治団体:政党 (1:N, politician_id=NULL)
-- 2) 政治団体:国会議員:政党 (1:N:N, 国会議員と政党は1:1)
-- 3) 政党・国会議員ともに未紐づけの政治団体
CREATE VIEW IF NOT EXISTS v_organization_party_politician_links AS
SELECT
    'org_party' AS link_type,
    o.org_id,
    o.org_name,
    o.org_category,
    o.pref_code,
    COALESCE(pf.pref_name, '') AS pref_name,
    opl.party_id,
    COALESCE(pt.party_name, '') AS party_name,
    COALESCE(pt.official_name, '') AS party_official_name,
    COALESCE(opl.link_source, '') AS party_link_source,
    opl.confidence AS party_link_confidence,
    COALESCE(opl.matched_rule, '') AS party_matched_rule,
    COALESCE(opl.is_verified, 0) AS party_is_verified,
    NULL AS politician_id,
    '' AS diet_member_id,
    '' AS politician_name,
    '' AS politician_house,
    '' AS politician_party,
    '' AS politician_match_status,
    NULL AS is_primary,
    o.source_pdf_name,
    o.org_source_pdf_name
FROM organizations o
JOIN organization_party_links opl ON opl.org_id = o.org_id
JOIN parties pt ON pt.party_id = opl.party_id
LEFT JOIN prefectures pf ON pf.pref_code = o.pref_code
UNION ALL
SELECT
    'org_politician' AS link_type,
    o.org_id,
    o.org_name,
    o.org_category,
    o.pref_code,
    COALESCE(pf.pref_name, '') AS pref_name,
    pt.party_id,
    COALESCE(pt.party_name, pol.party, '') AS party_name,
    COALESCE(pt.official_name, '') AS party_official_name,
    'politician_link' AS party_link_source,
    0.95 AS party_link_confidence,
    'politician.party' AS party_matched_rule,
    0 AS party_is_verified,
    pol.politician_id,
    COALESCE(pol.diet_member_id, '') AS diet_member_id,
    COALESCE(pol.name, '') AS politician_name,
    COALESCE(pol.house, '') AS politician_house,
    COALESCE(pol.party, '') AS politician_party,
    COALESCE(MAX(opol.match_status), '') AS politician_match_status,
    MAX(COALESCE(opol.is_primary, 1)) AS is_primary,
    o.source_pdf_name,
    o.org_source_pdf_name
FROM organizations o
JOIN organization_politician_links opol ON opol.org_id = o.org_id
JOIN politicians pol ON pol.politician_id = opol.politician_id
LEFT JOIN parties pt ON pt.party_name = pol.party
LEFT JOIN prefectures pf ON pf.pref_code = o.pref_code
GROUP BY o.org_id, pol.politician_id
UNION ALL
SELECT
    'unlinked' AS link_type,
    o.org_id,
    o.org_name,
    o.org_category,
    o.pref_code,
    COALESCE(pf.pref_name, '') AS pref_name,
    NULL AS party_id,
    '' AS party_name,
    '' AS party_official_name,
    '' AS party_link_source,
    NULL AS party_link_confidence,
    '' AS party_matched_rule,
    0 AS party_is_verified,
    NULL AS politician_id,
    '' AS diet_member_id,
    '' AS politician_name,
    '' AS politician_house,
    '' AS politician_party,
    '' AS politician_match_status,
    NULL AS is_primary,
    o.source_pdf_name,
    o.org_source_pdf_name
FROM organizations o
LEFT JOIN prefectures pf ON pf.pref_code = o.pref_code
WHERE o.org_id NOT IN (SELECT org_id FROM organization_party_links)
  AND o.org_id NOT IN (SELECT org_id FROM organization_politician_links);
'''


DDL_SCRIPT = build_ddl_script(include_private_columns=True)


def _normalize_fiscal_year(label: Optional[str], default: str = 'R7') -> str:
    """年度表記（令和7年分 / R7 / 2025 等）を 'R6', 'R7' 形式へ正規化する。"""
    text = (label or '').strip()
    if not text:
        return default
    if re.fullmatch(r'R\d+', text, re.IGNORECASE):
        return text.upper()
    m_reiwa = re.search(r'令和\s*(\d+|元)\s*年', text)
    if m_reiwa:
        num = 1 if m_reiwa.group(1) == '元' else int(m_reiwa.group(1))
        return f'R{num}'
    m_west = re.search(r'(20[12]\d)', text)
    if m_west:
        yr = int(m_west.group(1))
        if yr >= 2019:
            return f'R{yr - 2018}'
    return text


def _resolve_pref_code(name: Optional[str], default: Optional[str] = None) -> Optional[str]:
    """都道府県名または '総務省'/'全国' を pref_code ('00'..'47') へ変換する。"""
    s = (name or '').strip()
    if not s:
        return default
    if s in ('全国', '総務省', '総務大臣'):
        return '00'
    if s in PREF_NAME_TO_CODE:
        return PREF_NAME_TO_CODE[s]
    return default


def _safe_replace(tmp_path: str, dst_path: str):
    for attempt in range(5):
        try:
            os.replace(tmp_path, dst_path)
            return
        except (PermissionError, OSError):
            time.sleep(0.1 * (attempt + 1))
    os.replace(tmp_path, dst_path)


def _ensure_schema_migrations(conn: sqlite3.Connection) -> None:
    """既存 SQLite DB に対し、新規追加カラムを非破壊でマイグレーションする。"""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if 'reports' in tables:
        rep_cols = {r[1] for r in conn.execute('PRAGMA table_info(reports)').fetchall()}
        for col_name, col_def in (
            ('grant_expense_total', 'INTEGER DEFAULT NULL'),
            ('grant_expense_itemized_total', 'INTEGER DEFAULT NULL'),
            ('grant_expense_other_total', 'INTEGER DEFAULT NULL'),
            ('grant_reconcile_status', 'TEXT DEFAULT NULL'),
            ('expense_reconcile_status', 'TEXT DEFAULT NULL'),
        ):
            if col_name not in rep_cols:
                conn.execute(f'ALTER TABLE reports ADD COLUMN {col_name} {col_def}')
    if 'expense_details' in tables:
        exp_cols = {r[1] for r in conn.execute('PRAGMA table_info(expense_details)').fetchall()}
        for col_name, col_def in (
            ('expense_group', "TEXT NOT NULL DEFAULT ''"),
            ('recipient_type', "TEXT NOT NULL DEFAULT '不明'"),
            ('recipient_org_id', 'INTEGER DEFAULT NULL'),
            ('is_other_aggregate', 'INTEGER NOT NULL DEFAULT 0'),
        ):
            if col_name not in exp_cols:
                conn.execute(f'ALTER TABLE expense_details ADD COLUMN {col_name} {col_def}')
        conn.execute(
            "UPDATE expense_details SET expense_group = '政治活動費' WHERE category = '寄附・交付金' AND expense_group = ''"
        )
    views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'").fetchall()}
    if 'v_org_fund_flows' in views:
        v_cols = {r[1] for r in conn.execute('PRAGMA table_info(v_org_fund_flows)').fetchall()}
        if 'expense_group' not in v_cols or 'is_other_aggregate' not in v_cols:
            conn.execute('DROP VIEW IF EXISTS v_org_fund_flows')
    for tbl in (
        'organizations', 'organization_politician_links', 'reports',
        'donors', 'income_details', 'expense_details',
    ):
        if tbl in tables:
            t_cols = {r[1] for r in conn.execute(f'PRAGMA table_info({tbl})').fetchall()}
            for col_name in ('source_pdf_name', 'org_source_pdf_name'):
                if col_name not in t_cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_name} TEXT DEFAULT ''")
    for tbl, extra_cols in (
        ('donors', ('office_address', 'org_donor_type', 'org_donor_name', 'org_occupation_raw')),
        ('income_details', ('office_address', 'org_donor_type', 'org_payer_name', 'org_payer_occupation', 'org_transaction_date')),
        ('expense_details', ('office_address', 'org_payee_name', 'org_transaction_date')),
    ):
        if tbl in tables:
            t_cols = {r[1] for r in conn.execute(f'PRAGMA table_info({tbl})').fetchall()}
            for col_name in extra_cols:
                if col_name not in t_cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col_name} TEXT DEFAULT ''")


def extract_pdf_filename(local_pdf_path: Optional[str], pdf_url: Optional[str] = None) -> str:
    """ローカル PDF パスまたは URL からデータソースとなる PDF ファイル名（basename）を抽出する。"""
    p = (local_pdf_path or '').strip()
    if p:
        return os.path.basename(p.replace('\\', '/'))
    u = (pdf_url or '').strip()
    if u:
        from urllib.parse import unquote, urlparse
        path = urlparse(u).path or ''
        if path:
            return unquote(os.path.basename(path))
    return ''


def extract_org_pdf_filename(pdf_url: Optional[str], fallback_local_path: Optional[str] = None) -> str:
    """公式公表 URL（または元パス）から元の PDF ファイル名（org_source_pdf_name）を抽出する。"""
    u = (pdf_url or '').strip()
    if u:
        from urllib.parse import unquote, urlparse
        path = urlparse(u).path or ''
        if path:
            fn = unquote(os.path.basename(path))
            if fn:
                return fn
    return extract_pdf_filename(fallback_local_path, None)


def _build_reports_local_filename_index() -> Dict[Tuple[str, str, str], str]:
    """D:/dev/Giin/Reports/<YYYY>/ 配下のファイル名を (year, pref_name, norm_org_name) で索引化する。"""
    idx: Dict[Tuple[str, str, str], str] = {}
    reports_root = os.path.join(BASE_DIR, 'Reports')
    if not os.path.isdir(reports_root):
        return idx
    for yr_dir in os.listdir(reports_root):
        if not re.fullmatch(r'20\d{2}', yr_dir):
            continue
        full_dir = os.path.join(reports_root, yr_dir)
        if not os.path.isdir(full_dir):
            continue
        for fname in os.listdir(full_dir):
            if not fname.lower().endswith('.pdf'):
                continue
            parts = fname[:-4].split('_', 2)
            if len(parts) == 3:
                yr, pref_label, org_label = parts
                norm_org = re.sub(r'\s+', '', unicodedata.normalize('NFKC', org_label))
                idx[(yr, pref_label, norm_org)] = fname
    return idx


def _get_report_source_pdf_names(conn: sqlite3.Connection, report_id: int) -> Tuple[str, str]:
    row = conn.execute(
        'SELECT source_pdf_name, org_source_pdf_name, local_pdf_path, pdf_url FROM reports WHERE report_id = ?',
        (report_id,),
    ).fetchone()
    if not row:
        return '', ''
    src = str(row['source_pdf_name'] or '') or extract_pdf_filename(row['local_pdf_path'], row['pdf_url'])
    org_src = str(row['org_source_pdf_name'] or '') or extract_org_pdf_filename(row['pdf_url'], row['local_pdf_path'])
    return src, org_src


def backfill_source_pdf_names(conn: sqlite3.Connection) -> Dict[str, int]:
    """
    既存 DB レコードへ、ローカル保存 PDF ファイル名 (`source_pdf_name`: Reports/2025 等) と
    元ファイル名 (`org_source_pdf_name`: 公表URL等の元ファイル名) を一括補完する。
    """
    counts: Dict[str, int] = {}
    reports_idx = _build_reports_local_filename_index()
    pref_map = {code: name for code, name, _ in PREFECTURES}

    with conn:
        rep_updates = []
        rows = conn.execute(
            """SELECT r.report_id, r.fiscal_year, r.local_pdf_path, r.pdf_url,
                      r.source_pdf_name, r.org_source_pdf_name, o.org_name, o.pref_code
               FROM reports r
               JOIN organizations o ON o.org_id = r.org_id"""
        ).fetchall()
        for r in rows:
            org_fn = extract_org_pdf_filename(r['pdf_url'], r['local_pdf_path'])
            local_p = str(r['local_pdf_path'] or '').strip()
            local_fn = extract_pdf_filename(local_p, r['pdf_url'])

            # Reports/2025 等に保存されているローカルファイル名を優先解決
            if 'Reports' not in local_p:
                yr_str = '2025' if r['fiscal_year'] == 'R7' else ('2024' if r['fiscal_year'] == 'R6' else '')
                pref_label = pref_map.get(r['pref_code'], '')
                norm_org = re.sub(r'\s+', '', unicodedata.normalize('NFKC', r['org_name'] or ''))
                matched_local = reports_idx.get((yr_str, pref_label, norm_org))
                if not matched_local:
                    # 分冊サフィックスを除いた名前でも照合
                    short_org = re.sub(r'（[０-９0-9]+／[０-９0-9]+）.*$', '', norm_org)
                    matched_local = reports_idx.get((yr_str, pref_label, short_org))
                if matched_local:
                    local_fn = matched_local

            if local_fn != (r['source_pdf_name'] or '') or org_fn != (r['org_source_pdf_name'] or ''):
                rep_updates.append((local_fn, org_fn, r['report_id']))

        if rep_updates:
            conn.executemany(
                'UPDATE reports SET source_pdf_name = ?, org_source_pdf_name = ? WHERE report_id = ?',
                rep_updates,
            )
        counts['reports'] = len(rep_updates)

        conn.execute(
            """UPDATE organizations
               SET source_pdf_name = COALESCE(
                       (SELECT r.source_pdf_name FROM reports r
                        WHERE r.org_id = organizations.org_id AND r.source_pdf_name != ''
                        ORDER BY CASE r.fiscal_year WHEN 'R7' THEN 0 ELSE 1 END, r.report_id DESC LIMIT 1),
                       ''
                   ),
                   org_source_pdf_name = COALESCE(
                       (SELECT r.org_source_pdf_name FROM reports r
                        WHERE r.org_id = organizations.org_id AND r.org_source_pdf_name != ''
                        ORDER BY CASE r.fiscal_year WHEN 'R7' THEN 0 ELSE 1 END, r.report_id DESC LIMIT 1),
                       ''
                   )"""
        )
        counts['organizations'] = conn.execute("SELECT COUNT(*) FROM organizations WHERE source_pdf_name != ''").fetchone()[0]

        conn.execute(
            """UPDATE organization_politician_links
               SET source_pdf_name = COALESCE(
                       (SELECT r.source_pdf_name FROM reports r
                        WHERE r.org_id = organization_politician_links.org_id
                          AND (r.fiscal_year = organization_politician_links.fiscal_year OR organization_politician_links.fiscal_year = '')
                          AND r.source_pdf_name != ''
                        ORDER BY r.report_id DESC LIMIT 1),
                       (SELECT o.source_pdf_name FROM organizations o WHERE o.org_id = organization_politician_links.org_id),
                       ''
                   ),
                   org_source_pdf_name = COALESCE(
                       (SELECT r.org_source_pdf_name FROM reports r
                        WHERE r.org_id = organization_politician_links.org_id
                          AND (r.fiscal_year = organization_politician_links.fiscal_year OR organization_politician_links.fiscal_year = '')
                          AND r.org_source_pdf_name != ''
                        ORDER BY r.report_id DESC LIMIT 1),
                       (SELECT o.org_source_pdf_name FROM organizations o WHERE o.org_id = organization_politician_links.org_id),
                       ''
                   )"""
        )
        counts['organization_politician_links'] = conn.execute(
            "SELECT COUNT(*) FROM organization_politician_links WHERE source_pdf_name != ''"
        ).fetchone()[0]

        conn.execute(
            """UPDATE income_details
               SET source_pdf_name = COALESCE(
                       (SELECT r.source_pdf_name FROM reports r WHERE r.report_id = income_details.report_id), ''
                   ),
                   org_source_pdf_name = COALESCE(
                       (SELECT r.org_source_pdf_name FROM reports r WHERE r.report_id = income_details.report_id), ''
                   )"""
        )
        counts['income_details'] = conn.execute("SELECT COUNT(*) FROM income_details WHERE source_pdf_name != ''").fetchone()[0]

        conn.execute(
            """UPDATE expense_details
               SET source_pdf_name = COALESCE(
                       (SELECT r.source_pdf_name FROM reports r WHERE r.report_id = expense_details.report_id), ''
                   ),
                   org_source_pdf_name = COALESCE(
                       (SELECT r.org_source_pdf_name FROM reports r WHERE r.report_id = expense_details.report_id), ''
                   )"""
        )
        counts['expense_details'] = conn.execute("SELECT COUNT(*) FROM expense_details WHERE source_pdf_name != ''").fetchone()[0]

        conn.execute(
            """UPDATE donors
               SET source_pdf_name = COALESCE(
                       (SELECT i.source_pdf_name FROM income_details i
                        WHERE i.donor_id = donors.donor_id AND i.source_pdf_name != ''
                        ORDER BY i.income_id DESC LIMIT 1),
                       ''
                   ),
                   org_source_pdf_name = COALESCE(
                       (SELECT i.org_source_pdf_name FROM income_details i
                        WHERE i.donor_id = donors.donor_id AND i.org_source_pdf_name != ''
                        ORDER BY i.income_id DESC LIMIT 1),
                       ''
                   )"""
        )
        counts['donors'] = conn.execute("SELECT COUNT(*) FROM donors WHERE source_pdf_name != ''").fetchone()[0]
    return counts


def backfill_org_raw_columns(conn: sqlite3.Connection) -> Dict[str, int]:
    """既存の donors / income_details / expense_details に対し、元読み取り値 (org_*) カラムの空欄を補完する。"""
    with conn:
        conn.execute(
            """UPDATE donors
               SET org_donor_type = CASE WHEN COALESCE(org_donor_type, '') = '' THEN donor_type ELSE org_donor_type END,
                   org_donor_name = CASE WHEN COALESCE(org_donor_name, '') = '' THEN donor_name ELSE org_donor_name END,
                   org_occupation_raw = CASE WHEN COALESCE(org_occupation_raw, '') = '' THEN occupation_raw ELSE org_occupation_raw END"""
        )
        conn.execute(
            """UPDATE income_details
               SET org_donor_type = CASE WHEN COALESCE(org_donor_type, '') = '' THEN donor_type ELSE org_donor_type END,
                   org_payer_name = CASE WHEN COALESCE(org_payer_name, '') = '' THEN payer_name ELSE org_payer_name END,
                   org_payer_occupation = CASE WHEN COALESCE(org_payer_occupation, '') = '' THEN payer_occupation ELSE org_payer_occupation END,
                   org_transaction_date = CASE WHEN COALESCE(org_transaction_date, '') = '' THEN transaction_date ELSE org_transaction_date END"""
        )
        conn.execute(
            """UPDATE expense_details
               SET org_payee_name = CASE WHEN COALESCE(org_payee_name, '') = '' THEN payee_name ELSE org_payee_name END,
                   org_transaction_date = CASE WHEN COALESCE(org_transaction_date, '') = '' THEN transaction_date ELSE org_transaction_date END"""
        )
    return {
        'donors': conn.execute("SELECT COUNT(*) FROM donors WHERE org_donor_name != ''").fetchone()[0],
        'income_details': conn.execute("SELECT COUNT(*) FROM income_details WHERE org_payer_name != ''").fetchone()[0],
        'expense_details': conn.execute("SELECT COUNT(*) FROM expense_details WHERE org_payee_name != ''").fetchone()[0],
    }


def init_db(db_path: str = DEFAULT_PRIVATE_DB_PATH, is_private: bool = True) -> sqlite3.Connection:
    """SQLite DB ファイルを初期化（DDL 適用・マイグレーション・外部キー有効化）して接続を返す。"""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON;')
    _ensure_schema_migrations(conn)
    conn.executescript(build_ddl_script(include_private_columns=is_private))
    return conn


def seed_prefectures(conn: sqlite3.Connection) -> int:
    """prefectures テーブルへ総務省（00）および47都道府県（01..47）を冪等登録する。"""
    with conn:
        conn.executemany(
            '''INSERT INTO prefectures (pref_code, pref_name, region)
               VALUES (?, ?, ?)
               ON CONFLICT(pref_code) DO UPDATE SET
                   pref_name = excluded.pref_name,
                   region = excluded.region''',
            PREFECTURES,
        )
    return len(PREFECTURES)


def seed_parties(conn: sqlite3.Connection) -> int:
    """parties テーブルへ主要政党マスタ（および politicians.party）を冪等登録する。"""
    with conn:
        conn.executemany(
            '''INSERT INTO parties (party_name, official_name, color_hex)
               VALUES (?, ?, ?)
               ON CONFLICT(party_name) DO UPDATE SET
                   official_name = CASE WHEN excluded.official_name != '' THEN excluded.official_name ELSE parties.official_name END,
                   color_hex = CASE WHEN excluded.color_hex != '' THEN excluded.color_hex ELSE parties.color_hex END''',
            PARTIES,
        )
        extra_parties = [
            (r[0], r[0], '')
            for r in conn.execute("SELECT DISTINCT party FROM politicians WHERE COALESCE(party, '') != ''").fetchall()
        ]
        if extra_parties:
            conn.executemany(
                '''INSERT INTO parties (party_name, official_name, color_hex)
                   VALUES (?, ?, ?)
                   ON CONFLICT(party_name) DO NOTHING''',
                extra_parties,
            )
    return int(conn.execute('SELECT COUNT(*) FROM parties').fetchone()[0])


def _infer_party_from_text(text: str) -> Tuple[Optional[str], str]:
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))
    if not s:
        return None, ''
    for party_name, keywords in PARTY_MATCH_RULES:
        for kw in keywords:
            if kw in s:
                return party_name, kw
    return None, ''


def sync_organization_party_links(conn: sqlite3.Connection) -> Dict[str, int]:
    """
    政治団体（organizations）と政党（parties）の直接紐づけ（1:N・国会議員NULL側）を生成・同期する（manual/verified 保護）：
      1) org_category: 表紙・一覧カテゴリ表記（例: 政党の支部（自由民主党））
      2) org_name_match: 団体名内の政党名キーワード一致（例: 自由民主党○○支部、国民政治協会）
      ※ 国会議員経由の政党紐づけは organization_politician_links + politicians.party（1:N:N）側で管理する。
    """
    seed_parties(conn)
    party_id_map = {
        r[0]: int(r[1])
        for r in conn.execute('SELECT party_name, party_id FROM parties').fetchall()
    }

    rows_to_upsert: List[Tuple[int, int, str, float, str]] = []
    seen_keys = set()
    counts = {'org_category': 0, 'org_name_match': 0}

    org_rows = conn.execute(
        "SELECT org_id, org_name, COALESCE(org_category, '') FROM organizations"
    ).fetchall()
    for oid_raw, org_name, org_cat in org_rows:
        oid = int(oid_raw)
        p_cat, kw_cat = _infer_party_from_text(org_cat)
        if p_cat and p_cat in party_id_map:
            pid = party_id_map[p_cat]
            k = (oid, pid)
            if k not in seen_keys:
                seen_keys.add(k)
                rows_to_upsert.append((oid, pid, 'org_category', 0.90, f'org_category:{kw_cat}'))
                counts['org_category'] += 1
            continue

        p_nm, kw_nm = _infer_party_from_text(org_name)
        if p_nm and p_nm in party_id_map:
            pid = party_id_map[p_nm]
            k = (oid, pid)
            if k not in seen_keys:
                seen_keys.add(k)
                rows_to_upsert.append((oid, pid, 'org_name_match', 0.85, f'org_name:{kw_nm}'))
                counts['org_name_match'] += 1

    with conn:
        conn.execute("DELETE FROM organization_party_links WHERE link_source = 'politician_link' AND is_verified = 0")
        if rows_to_upsert:
            conn.executemany(
                '''INSERT INTO organization_party_links
                       (org_id, party_id, link_source, confidence, matched_rule)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(org_id, party_id) DO UPDATE SET
                       link_source = excluded.link_source,
                       confidence = excluded.confidence,
                       matched_rule = excluded.matched_rule
                   WHERE organization_party_links.link_source != 'manual'
                     AND organization_party_links.is_verified = 0''',
                rows_to_upsert,
            )

    counts['total_links'] = int(conn.execute('SELECT COUNT(*) FROM organization_party_links').fetchone()[0])
    return counts


def sync_politicians_from_data_js(conn: sqlite3.Connection, data_js_path: str = DEFAULT_DATA_JS) -> int:
    """data.js (window.DIET_DATA) から全議員を読み込み politicians テーブルへ UPSERT する。"""
    with open(data_js_path, 'r', encoding='utf-8') as f:
        raw = f.read()
    m = re.search(r'window\.DIET_DATA\s*=\s*(\{.*\})\s*;?\s*$', raw, re.DOTALL)
    if not m:
        raise ValueError(f"data.js から window.DIET_DATA を抽出できません: {data_js_path}")
    payload = json.loads(m.group(1))
    members = payload.get('members') or []

    rows_to_upsert = []
    for mem in members:
        member_id = str(mem.get('id') or '').strip()
        name = re.sub(r'\s+', ' ', (mem.get('name') or '').strip())
        if not member_id or not name:
            continue
        house = (mem.get('house') or '').strip()
        office_type = f'{house}議員' if house in ('衆議院', '参議院') else house
        pref_code = _resolve_pref_code(mem.get('birthplace'), default=None)
        rows_to_upsert.append((
            member_id,
            name,
            (mem.get('furigana') or '').strip(),
            office_type,
            house,
            (mem.get('party') or '').strip(),
            pref_code,
            mem.get('elections'),
            (mem.get('gender') or '').strip(),
            (mem.get('profile_url') or '').strip(),
        ))

    with conn:
        conn.executemany(
            '''INSERT INTO politicians
                   (diet_member_id, name, furigana, office_type, house, party, pref_code, elections, gender, profile_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(diet_member_id) DO UPDATE SET
                   name = excluded.name,
                   furigana = excluded.furigana,
                   office_type = excluded.office_type,
                   house = excluded.house,
                   party = excluded.party,
                   pref_code = excluded.pref_code,
                   elections = excluded.elections,
                   gender = excluded.gender,
                   profile_url = excluded.profile_url''',
            rows_to_upsert,
        )
    return len(rows_to_upsert)


def sync_source_urls_from_csv(
    conn: sqlite3.Connection,
    pages_csv: str = DEFAULT_PAGES_CSV,
    fiscal_year: str = 'R7',
) -> int:
    """R7_Pages.csv を読み込み source_urls テーブルへ UPSERT する。"""
    if not os.path.exists(pages_csv):
        return 0

    rows_to_upsert = []
    with open(pages_csv, 'r', encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            pref_code = _resolve_pref_code(r.get('都道府県'))
            url = (r.get('URL') or '').strip()
            if not pref_code or not url:
                continue
            fy = _normalize_fiscal_year(r.get('年度'), default=fiscal_year)
            category = (r.get('区分') or '').strip()
            page_type = (r.get('遷移ルール') or '').strip()
            notes = (r.get('備考') or '').strip()
            rows_to_upsert.append((pref_code, fy, category, 'published', page_type, url, notes))

    with conn:
        conn.executemany(
            '''INSERT INTO source_urls
                   (pref_code, fiscal_year, category, status, page_type, target_url, notes, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(pref_code, fiscal_year, target_url) DO UPDATE SET
                   category = excluded.category,
                   status = excluded.status,
                   page_type = excluded.page_type,
                   notes = excluded.notes,
                   updated_at = CURRENT_TIMESTAMP''',
            rows_to_upsert,
        )
    return len(rows_to_upsert)


def _upsert_organization(
    conn: sqlite3.Connection,
    org_name: str,
    pref_code: str = '00',
    org_category: Optional[str] = None,
    law_clause: Optional[str] = None,
    representative_name: Optional[str] = None,
    treasurer_name: Optional[str] = None,
    politician_id: Optional[int] = None,
) -> int:
    """organizations テーブルへ冪等 UPSERT し org_id を返す。"""
    conn.execute(
        '''INSERT INTO organizations
               (org_name, org_category, law_clause, representative_name, treasurer_name, pref_code, politician_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(org_name, pref_code) DO UPDATE SET
               org_category = COALESCE(NULLIF(excluded.org_category, ''), organizations.org_category),
               law_clause = COALESCE(NULLIF(excluded.law_clause, ''), organizations.law_clause),
               representative_name = COALESCE(NULLIF(excluded.representative_name, ''), organizations.representative_name),
               treasurer_name = COALESCE(NULLIF(excluded.treasurer_name, ''), organizations.treasurer_name),
               politician_id = COALESCE(excluded.politician_id, organizations.politician_id)''',
        (org_name, org_category, law_clause, representative_name, treasurer_name, pref_code, politician_id),
    )
    row = conn.execute(
        'SELECT org_id FROM organizations WHERE org_name = ? AND pref_code = ?',
        (org_name, pref_code),
    ).fetchone()
    return int(row[0])


def _upsert_org_pol_link(
    conn: sqlite3.Connection,
    org_id: int,
    politician_id: int,
    fiscal_year: str,
    is_primary: int = 1,
    match_status: Optional[str] = None,
    ocr_verified: Optional[str] = None,
    source_candidate_name: Optional[str] = None,
):
    """organization_politician_links テーブルへ紐づけレコードを冪等登録する。"""
    conn.execute(
        '''INSERT INTO organization_politician_links
               (org_id, politician_id, fiscal_year, is_primary, match_status, ocr_verified, source_candidate_name)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(org_id, politician_id, fiscal_year) DO UPDATE SET
               is_primary = MAX(organization_politician_links.is_primary, excluded.is_primary),
               match_status = COALESCE(NULLIF(excluded.match_status, ''), organization_politician_links.match_status),
               ocr_verified = COALESCE(NULLIF(excluded.ocr_verified, ''), organization_politician_links.ocr_verified),
               source_candidate_name = COALESCE(NULLIF(excluded.source_candidate_name, ''), organization_politician_links.source_candidate_name)''',
        (org_id, politician_id, fiscal_year, is_primary, match_status, ocr_verified, source_candidate_name),
    )


def import_seijishikin_member_map(
    conn: sqlite3.Connection,
    map_json_path: str = DEFAULT_MAP_JSON,
    fiscal_year: str = 'R6',
) -> Dict[str, int]:
    """seijishikin_member_map.json から政治団体・議員紐づけ・令和6年収支サマリーをインポートする。"""
    with open(map_json_path, 'r', encoding='utf-8') as f:
        payload = json.load(f)
    records = payload.get('records') or []

    pol_map = {
        row[0]: int(row[1])
        for row in conn.execute('SELECT diet_member_id, politician_id FROM politicians WHERE diet_member_id IS NOT NULL')
    }

    orgs_count = 0
    links_count = 0
    reports_count = 0

    with conn:
        for rec in records:
            org_name = (rec.get('org_name') or '').strip()
            if not org_name:
                continue

            raw_clause = str(rec.get('org_category') or '').strip()
            law_clause = {'1': '1号', '2': '2号'}.get(raw_clause, raw_clause or None)

            primary_dmid = str(rec.get('diet_member_id') or '').strip()
            primary_pol_id = pol_map.get(primary_dmid)

            org_id = _upsert_organization(
                conn,
                org_name=org_name,
                pref_code='00',
                org_category='国会議員関係政治団体',
                law_clause=law_clause,
                politician_id=primary_pol_id,
            )
            orgs_count += 1

            if primary_pol_id is not None:
                _upsert_org_pol_link(
                    conn,
                    org_id=org_id,
                    politician_id=primary_pol_id,
                    fiscal_year=fiscal_year,
                    is_primary=1,
                    match_status=rec.get('match_status'),
                    ocr_verified=rec.get('ocr_verified'),
                    source_candidate_name=rec.get('index_candidate_name'),
                )
                links_count += 1

            for extra in (rec.get('additional_matched_members') or []):
                ex_dmid = str(extra.get('diet_member_id') or '').strip()
                ex_pol_id = pol_map.get(ex_dmid)
                if ex_pol_id is not None and ex_pol_id != primary_pol_id:
                    _upsert_org_pol_link(
                        conn,
                        org_id=org_id,
                        politician_id=ex_pol_id,
                        fiscal_year=fiscal_year,
                        is_primary=0,
                        match_status=extra.get('match_status') or 'additional_slot',
                        ocr_verified=rec.get('ocr_verified'),
                        source_candidate_name=extra.get('ocr_name'),
                    )
                    links_count += 1

            fin = rec.get('finance') or {}
            has_fin = bool(fin) and fin.get('income_current_year') is not None
            parse_status = 'parsed' if has_fin else 'pending'
            conn.execute(
                '''INSERT INTO reports
                       (org_id, fiscal_year, carry_over_prev, income_current_year, total_income,
                        total_expense, carry_over_next, pdf_url, local_pdf_path,
                        parse_status, verified_status, page_used, parsed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? = 'parsed' THEN CURRENT_TIMESTAMP ELSE NULL END)
                   ON CONFLICT(org_id, fiscal_year) DO UPDATE SET
                       carry_over_prev = excluded.carry_over_prev,
                       income_current_year = excluded.income_current_year,
                       total_income = excluded.total_income,
                       total_expense = excluded.total_expense,
                       carry_over_next = excluded.carry_over_next,
                       pdf_url = excluded.pdf_url,
                       local_pdf_path = excluded.local_pdf_path,
                       parse_status = excluded.parse_status,
                       verified_status = excluded.verified_status,
                       page_used = excluded.page_used,
                       parsed_at = COALESCE(excluded.parsed_at, reports.parsed_at)''',
                (
                    org_id,
                    fiscal_year,
                    int(fin.get('carried_over_prev') or 0),
                    int(fin.get('income_current_year') or 0),
                    int(fin.get('income_total') or 0),
                    int(fin.get('expenditure_total') or 0),
                    int(fin.get('carried_over_next') or 0),
                    (rec.get('source_url') or '').strip(),
                    (rec.get('local_path') or '').strip(),
                    parse_status,
                    fin.get('verified'),
                    fin.get('page_used'),
                    parse_status,
                ),
            )
            reports_count += 1

    return {
        'organizations': orgs_count,
        'links': links_count,
        'reports': reports_count,
    }


def _clean_org_name_from_list_row(row: Dict[str, str]) -> str:
    raw = strip_pdf_noise((row.get('政治団体名/リンク名') or '').strip())
    if raw:
        return raw
    fn = (row.get('保存ファイル名') or '').strip()
    stem = os.path.splitext(fn)[0]
    parts = stem.split('_', 2)
    return parts[2] if len(parts) == 3 else stem


def import_r7_download_list(
    conn: sqlite3.Connection,
    list_csv_path: str = DEFAULT_R7_LIST_CSV,
    fiscal_year: str = 'R7',
) -> Dict[str, int]:
    """2025_download_list.csv から全国令和7年分の政治団体および収支報告書レコード（pending）を一括登録する。"""
    if not os.path.exists(list_csv_path):
        raise FileNotFoundError(f"一覧 CSV が見つかりません: {list_csv_path}")

    orgs_processed = 0
    reports_processed = 0

    with open(list_csv_path, 'r', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))

    with conn:
        for r in rows:
            pref_code = _resolve_pref_code(r.get('データソース'), default='00') or '00'
            org_name = _clean_org_name_from_list_row(r)
            pdf_url = (r.get('ダウンロードURL') or '').strip()
            if not org_name or not pdf_url:
                continue

            org_category = (r.get('区分') or '').strip() or None
            org_id = _upsert_organization(
                conn,
                org_name=org_name,
                pref_code=pref_code,
                org_category=org_category,
            )
            orgs_processed += 1

            local_path = (r.get('保存先パス') or '').strip()
            conn.execute(
                '''INSERT INTO reports
                       (org_id, fiscal_year, pdf_url, local_pdf_path, parse_status)
                   VALUES (?, ?, ?, ?, 'pending')
                   ON CONFLICT(org_id, fiscal_year) DO UPDATE SET
                       pdf_url = COALESCE(NULLIF(excluded.pdf_url, ''), reports.pdf_url),
                       local_pdf_path = COALESCE(NULLIF(excluded.local_pdf_path, ''), reports.local_pdf_path)''',
                (org_id, fiscal_year, pdf_url, local_path),
            )
            reports_processed += 1

    return {'organizations_processed': orgs_processed, 'reports_processed': reports_processed}


def _has_column(conn: sqlite3.Connection, table_name: str, col_name: str) -> bool:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table_name})")]
    return col_name in cols


def upsert_donor_and_income_details(
    conn: sqlite3.Connection,
    report_id: int,
    items: List[Dict[str, Any]],
) -> int:
    """
    非公開 DB（または公開 DB）に対し、寄附者マスタの名寄せ登録と income_details の置換登録を行う。
    詳細住所がある場合は non-public テーブルの full_address / payer_address へ格納し、
    都道府県・職業カテゴリを正規化して保存する。
    """
    has_donor_full_addr = _has_column(conn, 'donors', 'full_address')
    has_inc_payer_addr = _has_column(conn, 'income_details', 'payer_address')
    src_pdf, org_src_pdf = _get_report_source_pdf_names(conn, report_id)

    conn.execute('DELETE FROM income_details WHERE report_id = ?', (report_id,))

    inserted = 0
    for d in items:
        donor_type = str(d.get('donor_type') or d.get('category') or '個人').strip()
        if donor_type not in ('個人', '法人その他の団体', '政治団体'):
            if '政治団体' in donor_type:
                donor_type = '政治団体'
            elif '法人' in donor_type or '団体' in donor_type:
                donor_type = '法人その他の団体'
            else:
                donor_type = '個人'

        raw_donor_name = re.sub(r'\s+', ' ', str(d.get('org_payer_name') or d.get('payer_name') or d.get('donor_name') or '不明').strip())
        raw_donor_type = str(d.get('org_donor_type') or d.get('donor_type') or donor_type).strip()
        donor_name = re.sub(r'\s+', ' ', str(d.get('payer_name') or d.get('donor_name') or '不明').strip())
        if not donor_name:
            continue
        donor_name = dnn.normalize_org_or_corp_name(donor_name, donor_type=donor_type)
        if not donor_name:
            continue
        amount = int(d.get('amount') or 0)
        if amount <= 0:
            continue

        raw_addr = str(d.get('payer_address') or d.get('full_address') or '').strip()
        pref = str(d.get('prefecture') or '').strip() or normalize_prefecture_from_address(raw_addr)
        occ_raw = str(d.get('payer_occupation') or d.get('occupation_raw') or '').strip()
        org_occ_raw = str(d.get('org_payer_occupation') or occ_raw).strip()
        occ_cat = str(d.get('occupation_category') or '').strip() or normalize_occupation(occ_raw, donor_type)
        dkey = make_donor_key(donor_type, donor_name, full_address=raw_addr, prefecture=pref)

        if has_donor_full_addr:
            conn.execute(
                '''INSERT INTO donors
                       (donor_key, donor_type, donor_name, full_address, prefecture, occupation_raw, occupation_category,
                        org_donor_type, org_donor_name, org_occupation_raw, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(donor_key) DO UPDATE SET
                       prefecture = CASE WHEN donors.prefecture = '不明' THEN excluded.prefecture ELSE donors.prefecture END,
                       occupation_raw = CASE WHEN donors.occupation_raw = '' THEN excluded.occupation_raw ELSE donors.occupation_raw END,
                       occupation_category = CASE WHEN donors.occupation_category = 'その他・不明' THEN excluded.occupation_category ELSE donors.occupation_category END,
                       org_donor_type = CASE WHEN COALESCE(donors.org_donor_type, '') = '' THEN excluded.org_donor_type ELSE donors.org_donor_type END,
                       org_donor_name = CASE WHEN COALESCE(donors.org_donor_name, '') = '' THEN excluded.org_donor_name ELSE donors.org_donor_name END,
                       org_occupation_raw = CASE WHEN COALESCE(donors.org_occupation_raw, '') = '' THEN excluded.org_occupation_raw ELSE donors.org_occupation_raw END,
                       source_pdf_name = CASE WHEN COALESCE(donors.source_pdf_name, '') = '' THEN excluded.source_pdf_name ELSE donors.source_pdf_name END,
                       org_source_pdf_name = CASE WHEN COALESCE(donors.org_source_pdf_name, '') = '' THEN excluded.org_source_pdf_name ELSE donors.org_source_pdf_name END''',
                (dkey, donor_type, donor_name, raw_addr, pref, occ_raw, occ_cat, raw_donor_type, raw_donor_name, org_occ_raw, src_pdf, org_src_pdf),
            )
        else:
            conn.execute(
                '''INSERT INTO donors
                       (donor_key, donor_type, donor_name, prefecture, occupation_raw, occupation_category,
                        org_donor_type, org_donor_name, org_occupation_raw, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(donor_key) DO UPDATE SET
                       prefecture = CASE WHEN donors.prefecture = '不明' THEN excluded.prefecture ELSE donors.prefecture END,
                       occupation_raw = CASE WHEN donors.occupation_raw = '' THEN excluded.occupation_raw ELSE donors.occupation_raw END,
                       occupation_category = CASE WHEN donors.occupation_category = 'その他・不明' THEN excluded.occupation_category ELSE donors.occupation_category END,
                       org_donor_type = CASE WHEN COALESCE(donors.org_donor_type, '') = '' THEN excluded.org_donor_type ELSE donors.org_donor_type END,
                       org_donor_name = CASE WHEN COALESCE(donors.org_donor_name, '') = '' THEN excluded.org_donor_name ELSE donors.org_donor_name END,
                       org_occupation_raw = CASE WHEN COALESCE(donors.org_occupation_raw, '') = '' THEN excluded.org_occupation_raw ELSE donors.org_occupation_raw END,
                       source_pdf_name = CASE WHEN COALESCE(donors.source_pdf_name, '') = '' THEN excluded.source_pdf_name ELSE donors.source_pdf_name END,
                       org_source_pdf_name = CASE WHEN COALESCE(donors.org_source_pdf_name, '') = '' THEN excluded.org_source_pdf_name ELSE donors.org_source_pdf_name END''',
                (dkey, donor_type, donor_name, pref, occ_raw, occ_cat, raw_donor_type, raw_donor_name, org_occ_raw, src_pdf, org_src_pdf),
            )

        donor_id = int(conn.execute('SELECT donor_id FROM donors WHERE donor_key = ?', (dkey,)).fetchone()[0])

        category = str(d.get('category') or donor_type)
        raw_tx_date = str(d.get('org_transaction_date') or d.get('transaction_date') or '').strip()
        tx_date = normalize_and_validate_date(d.get('transaction_date') or '')

        if has_inc_payer_addr:
            conn.execute(
                '''INSERT INTO income_details
                       (report_id, donor_id, donor_type, category, payer_name, payer_address,
                        payer_prefecture, payer_occupation, occupation_category, amount, transaction_date,
                        org_donor_type, org_payer_name, org_payer_occupation, org_transaction_date, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (report_id, donor_id, donor_type, category, donor_name, raw_addr, pref, occ_raw, occ_cat, amount, tx_date, raw_donor_type, raw_donor_name, org_occ_raw, raw_tx_date, src_pdf, org_src_pdf),
            )
        else:
            conn.execute(
                '''INSERT INTO income_details
                       (report_id, donor_id, donor_type, category, payer_name,
                        payer_prefecture, payer_occupation, occupation_category, amount, transaction_date,
                        org_donor_type, org_payer_name, org_payer_occupation, org_transaction_date, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (report_id, donor_id, donor_type, category, donor_name, pref, occ_raw, occ_cat, amount, tx_date, raw_donor_type, raw_donor_name, org_occ_raw, raw_tx_date, src_pdf, org_src_pdf),
            )
        inserted += 1

    return inserted


def _norm_org_lookup_key(name: str) -> str:
    return re.sub(r'[\s\u3000]+', '', unicodedata.normalize('NFKC', name or '')).strip()


def build_org_name_lookup(conn: sqlite3.Connection) -> Dict[str, int]:
    """organizations テーブルから正規化団体名 -> org_id の一意/総務省優先辞書を構築する。"""
    rows = conn.execute('SELECT org_id, org_name, pref_code FROM organizations ORDER BY pref_code, org_id').fetchall()
    by_key: Dict[str, int] = {}
    for r in rows:
        k = _norm_org_lookup_key(r[1])
        if not k:
            continue
        # 総務省('00') を優先して先勝ち登録
        if k not in by_key:
            by_key[k] = int(r[0])
    return by_key


_CORP_RECIPIENT_RE = re.compile(
    r'(?:株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|公益社団法人|'
    r'一般財団法人|公益財団法人|医療法人|学校法人|社会福祉法人|宗教法人|'
    r'特定非営利活動法人|NPO法人|協同組合|監査法人|税理士法人|弁護士法人|'
    r'司法書士法人|行政書士法人|㈱|㈲|\(株\)|\(有\)|'
    r'ホテル|航空|エアライン|旅客鉄道|鉄道|JR|郵便局|日本郵便|NTT|'
    r'電力|ガス|水道|印刷|新聞|通信社|放送|テレビ|銀行|信用金庫|信用組合|'
    r'証券|保険|リース|運輸|運送|急便|宅配|交通|タクシー|観光|トラベル|'
    r'会館|ホール|ビルディング|不動産|商事|物産|企画|制作|コンサル|'
    r'システム|ソフトウェア|法律事務所|会計事務所|税理士事務所|司法書士事務所|行政書士事務所|'
    r'ストア|ショップ|マート|Amazon|アマゾン|Google|Microsoft|Apple|Meta|Yahoo|LINE)'
)

_POLITICAL_RECIPIENT_RE = re.compile(
    r'(?:支部|総支部|後援会|政治連盟|連盟|政経|研究会|協議会|委員会|政策会|の会|を育てる会|を支援する会|を守る会|党)$'
)


def infer_recipient_type(payee_name: str, is_other_aggregate: bool = False, matched_org_id: Optional[int] = None) -> str:
    """支出先名称と団体突合結果から受領者区分を推定する。"""
    if is_other_aggregate:
        return 'その他集約'
    if matched_org_id is not None:
        return '政治団体'
    name = unicodedata.normalize('NFKC', payee_name or '').strip()
    if _CORP_RECIPIENT_RE.search(name):
        return '法人その他の団体'
    if _POLITICAL_RECIPIENT_RE.search(name):
        return '政治団体'
    return '個人' if name else '不明'


def _insert_expense_rows(
    conn: sqlite3.Connection,
    report_id: int,
    items: List[Dict[str, Any]],
    has_exp_addr: bool,
    src_pdf: str,
    org_src_pdf: str,
    org_name_lookup: Optional[Dict[str, int]] = None,
    default_category: str = '寄附・交付金',
    default_expense_group: str = '',
) -> int:
    """expense_details への共通行登録ヘルパー（正規化・名寄せ・公開/非公開列両対応）。"""
    inserted = 0
    for e in items:
        amt = int(e.get('amount') or 0)
        if amt <= 0:
            continue
        is_other = 1 if e.get('is_other_aggregate') else 0
        cat = str(e.get('category') or default_category).strip() or default_category
        exp_group = str(e.get('expense_group') or default_expense_group).strip()
        if not exp_group and cat == '寄附・交付金':
            exp_group = '政治活動費'

        fallback_name = f'その他の{cat}' if is_other else '不明'
        raw_payee_name = re.sub(r'\s+', ' ', str(e.get('org_payee_name') or e.get('payee_name') or fallback_name).strip())
        base_payee = re.sub(r'\s+', ' ', str(e.get('payee_name') or fallback_name).strip())
        raw_addr = str(e.get('payee_address') or '').strip()
        pref = str(e.get('payee_prefecture') or '').strip() or ('' if is_other else normalize_prefecture_from_address(raw_addr)) or '不明'
        sub_cat = str(e.get('sub_category') or cat).strip()
        purpose = str(e.get('purpose') or '').strip()
        raw_tx_date = str(e.get('org_transaction_date') or e.get('transaction_date') or '').strip()
        tx_date = normalize_and_validate_date(e.get('transaction_date') or '')

        rec_org_id: Optional[int] = None
        if not is_other and org_name_lookup:
            rec_org_id = org_name_lookup.get(_norm_org_lookup_key(base_payee))
            if rec_org_id is None:
                norm_candidate = dnn.normalize_org_or_corp_name(base_payee, '政治団体')
                rec_org_id = org_name_lookup.get(_norm_org_lookup_key(norm_candidate))

        rec_type = str(e.get('recipient_type') or '').strip() or infer_recipient_type(
            base_payee, is_other_aggregate=bool(is_other), matched_org_id=rec_org_id
        )
        if not is_other and rec_type in ('法人その他の団体', '政治団体'):
            payee_name = dnn.normalize_org_or_corp_name(base_payee, rec_type) or base_payee
        else:
            payee_name = base_payee

        if has_exp_addr:
            conn.execute(
                '''INSERT INTO expense_details
                       (report_id, expense_group, category, sub_category, purpose, payee_name, payee_address,
                        payee_prefecture, recipient_type, recipient_org_id, is_other_aggregate, amount, transaction_date,
                        org_payee_name, org_transaction_date, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (report_id, exp_group, cat, sub_cat, purpose, payee_name, raw_addr, pref, rec_type, rec_org_id, is_other, amt, tx_date, raw_payee_name, raw_tx_date, src_pdf, org_src_pdf),
            )
        else:
            conn.execute(
                '''INSERT INTO expense_details
                       (report_id, expense_group, category, sub_category, purpose, payee_name,
                        payee_prefecture, recipient_type, recipient_org_id, is_other_aggregate, amount, transaction_date,
                        org_payee_name, org_transaction_date, source_pdf_name, org_source_pdf_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (report_id, exp_group, cat, sub_cat, purpose, payee_name, pref, rec_type, rec_org_id, is_other, amt, tx_date, raw_payee_name, raw_tx_date, src_pdf, org_src_pdf),
            )
        inserted += 1
    return inserted


def upsert_grant_expenses(
    conn: sqlite3.Connection,
    report_id: int,
    grant_summary: Dict[str, Any],
    grant_items: List[Dict[str, Any]],
    org_name_lookup: Optional[Dict[str, int]] = None,
) -> int:
    """
    (その13)「寄附・交付金」合計額と (その15) 個別寄附・交付金明細を冪等登録し、
    reports の突合ステータスを更新する。
    """
    has_exp_addr = _has_column(conn, 'expense_details', 'payee_address')
    src_pdf, org_src_pdf = _get_report_source_pdf_names(conn, report_id)
    with conn:
        conn.execute("DELETE FROM expense_details WHERE report_id = ? AND category = '寄附・交付金'", (report_id,))
        inserted = _insert_expense_rows(
            conn, report_id, grant_items, has_exp_addr, src_pdf, org_src_pdf,
            org_name_lookup=org_name_lookup,
            default_category='寄附・交付金',
            default_expense_group='政治活動費',
        )
        conn.execute(
            '''UPDATE reports
               SET grant_expense_total = ?,
                   grant_expense_itemized_total = ?,
                   grant_expense_other_total = ?,
                   grant_reconcile_status = ?
               WHERE report_id = ?''',
            (
                grant_summary.get('grant_expense_total'),
                grant_summary.get('grant_expense_itemized_total'),
                grant_summary.get('grant_expense_other_total'),
                grant_summary.get('grant_reconcile_status'),
                report_id,
            ),
        )
    return inserted


def upsert_all_expenses(
    conn: sqlite3.Connection,
    report_id: int,
    expense_summary: Dict[str, Any],
    expense_items: List[Dict[str, Any]],
    org_name_lookup: Optional[Dict[str, int]] = None,
) -> int:
    """
    (その13) 全支出項目サマリーと (その14)/(その15) 全費目支出明細・集約行を冪等登録し、
    reports.expense_reconcile_status（および寄附・交付金突合欄）を更新する。
    """
    has_exp_addr = _has_column(conn, 'expense_details', 'payee_address')
    src_pdf, org_src_pdf = _get_report_source_pdf_names(conn, report_id)
    with conn:
        conn.execute('DELETE FROM expense_details WHERE report_id = ?', (report_id,))
        inserted = _insert_expense_rows(
            conn, report_id, expense_items, has_exp_addr, src_pdf, org_src_pdf,
            org_name_lookup=org_name_lookup,
            default_category='その他の経費',
            default_expense_group='',
        )
        if 'grant_reconcile_status' in expense_summary:
            conn.execute(
                '''UPDATE reports
                   SET expense_reconcile_status = ?,
                       grant_expense_total = ?,
                       grant_expense_itemized_total = ?,
                       grant_expense_other_total = ?,
                       grant_reconcile_status = ?
                   WHERE report_id = ?''',
                (
                    expense_summary.get('expense_reconcile_status'),
                    expense_summary.get('grant_expense_total'),
                    expense_summary.get('grant_expense_itemized_total'),
                    expense_summary.get('grant_expense_other_total'),
                    expense_summary.get('grant_reconcile_status'),
                    report_id,
                ),
            )
        else:
            conn.execute(
                'UPDATE reports SET expense_reconcile_status = ? WHERE report_id = ?',
                (expense_summary.get('expense_reconcile_status'), report_id),
            )
    return inserted


def save_parsed_report(
    conn: sqlite3.Connection,
    pref_code: str,
    fiscal_year: str,
    pdf_url: str,
    data: Dict[str, Any],
    diet_member_id: Optional[str] = None,
    local_pdf_path: Optional[str] = None,
) -> int:
    """
    構造化された収支報告書データ（サマリー + 収入/支出明細）を SQLite へ冪等登録し、report_id を返す。
    """
    org_name = (data.get('org_name') or '').strip()
    if not org_name:
        raise ValueError("data['org_name'] は必須です")

    norm_fy = _normalize_fiscal_year(fiscal_year, default=fiscal_year)
    norm_pref = _resolve_pref_code(pref_code, default=pref_code) or '00'
    has_exp_addr = _has_column(conn, 'expense_details', 'payee_address')

    with conn:
        pol_id: Optional[int] = None
        if diet_member_id:
            row = conn.execute(
                'SELECT politician_id FROM politicians WHERE diet_member_id = ?',
                (str(diet_member_id).strip(),),
            ).fetchone()
            if row:
                pol_id = int(row[0])

        if pol_id is None:
            pol_name = re.sub(r'\s+', ' ', (data.get('politician_name') or '').strip())
            if pol_name:
                compact_target = pol_name.replace(' ', '')
                row = conn.execute(
                    "SELECT politician_id FROM politicians WHERE REPLACE(name, ' ', '') = ? LIMIT 1",
                    (compact_target,),
                ).fetchone()
                if row:
                    pol_id = int(row[0])
                else:
                    conn.execute(
                        'INSERT OR IGNORE INTO politicians (name, office_type, pref_code) VALUES (?, ?, ?)',
                        (pol_name, data.get('office_type') or '', norm_pref),
                    )
                    row2 = conn.execute(
                        "SELECT politician_id FROM politicians WHERE name = ? AND COALESCE(office_type, '') = ?",
                        (pol_name, data.get('office_type') or ''),
                    ).fetchone()
                    if row2:
                        pol_id = int(row2[0])

        org_id = _upsert_organization(
            conn,
            org_name=org_name,
            pref_code=norm_pref,
            org_category=data.get('org_category'),
            law_clause=data.get('law_clause'),
            representative_name=data.get('representative_name'),
            treasurer_name=data.get('treasurer_name'),
            politician_id=pol_id,
        )

        if pol_id is not None:
            _upsert_org_pol_link(
                conn,
                org_id=org_id,
                politician_id=pol_id,
                fiscal_year=norm_fy,
                is_primary=1,
                match_status=data.get('match_status') or 'parsed_link',
                ocr_verified=data.get('verified_status'),
                source_candidate_name=data.get('politician_name'),
            )

        carry_prev = int(data.get('carry_over_prev') or 0)
        total_income = int(data.get('total_income') or 0)
        income_curr = data.get('income_current_year')
        if income_curr is None:
            income_curr = max(0, total_income - carry_prev) if total_income >= carry_prev else total_income
        income_curr_int = int(income_curr)

        conn.execute(
            '''INSERT INTO reports
                   (org_id, fiscal_year, carry_over_prev, income_current_year, total_income,
                    total_expense, carry_over_next, pdf_url, local_pdf_path,
                    parse_status, verified_status, page_used, parsed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'parsed', ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(org_id, fiscal_year) DO UPDATE SET
                   carry_over_prev = excluded.carry_over_prev,
                   income_current_year = excluded.income_current_year,
                   total_income = excluded.total_income,
                   total_expense = excluded.total_expense,
                   carry_over_next = excluded.carry_over_next,
                   pdf_url = COALESCE(NULLIF(excluded.pdf_url, ''), reports.pdf_url),
                   local_pdf_path = COALESCE(NULLIF(excluded.local_pdf_path, ''), reports.local_pdf_path),
                   parse_status = 'parsed',
                   verified_status = COALESCE(excluded.verified_status, reports.verified_status),
                   page_used = COALESCE(excluded.page_used, reports.page_used),
                   parsed_at = CURRENT_TIMESTAMP''',
            (
                org_id,
                norm_fy,
                carry_prev,
                income_curr_int,
                total_income,
                int(data.get('total_expense') or 0),
                int(data.get('carry_over_next') or 0),
                pdf_url,
                local_pdf_path or '',
                data.get('verified_status'),
                data.get('page_used'),
            ),
        )
        report_id = int(
            conn.execute(
                'SELECT report_id FROM reports WHERE org_id = ? AND fiscal_year = ?',
                (org_id, norm_fy),
            ).fetchone()[0]
        )

        upsert_donor_and_income_details(conn, report_id, data.get('income_details') or [])

        conn.execute('DELETE FROM expense_details WHERE report_id = ?', (report_id,))
        exp_items = data.get('expense_details') or []
        if has_exp_addr:
            expense_rows = [
                (
                    report_id,
                    str(d.get('category') or 'その他支出'),
                    d.get('sub_category') or '',
                    d.get('purpose') or '',
                    str(d.get('payee_name') or '不明'),
                    d.get('payee_address') or '',
                    d.get('payee_prefecture') or normalize_prefecture_from_address(d.get('payee_address') or ''),
                    int(d.get('amount') or 0),
                    d.get('transaction_date') or '',
                )
                for d in exp_items
            ]
            if expense_rows:
                conn.executemany(
                    '''INSERT INTO expense_details
                           (report_id, category, sub_category, purpose, payee_name, payee_address, payee_prefecture, amount, transaction_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                    expense_rows,
                )
        else:
            expense_rows = [
                (
                    report_id,
                    str(d.get('category') or 'その他支出'),
                    d.get('sub_category') or '',
                    d.get('purpose') or '',
                    str(d.get('payee_name') or '不明'),
                    d.get('payee_prefecture') or normalize_prefecture_from_address(d.get('payee_address') or ''),
                    int(d.get('amount') or 0),
                    d.get('transaction_date') or '',
                )
                for d in exp_items
            ]
            if expense_rows:
                conn.executemany(
                    '''INSERT INTO expense_details
                           (report_id, category, sub_category, purpose, payee_name, payee_prefecture, amount, transaction_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                    expense_rows,
                )

    return report_id


def export_public_db(
    private_db_path: str = DEFAULT_PRIVATE_DB_PATH,
    public_db_path: str = DEFAULT_PUBLIC_DB_PATH,
    linked_or_parsed_only: bool = True,
) -> Dict[str, int]:
    """
    非公開用 DB から詳細住所カラム (`full_address`, `payer_address`, `payee_address`) を
    物理的に除外した公開用 DB (`political_funds_public.db`) を一時ファイル経由でアトミック生成する。
    linked_or_parsed_only=True の場合、未解析かつ国会議員未紐づけの約5万件は非公開 DB 側のみに保持して軽量化する。
    """
    parent = os.path.dirname(os.path.abspath(public_db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = public_db_path + '.tmp'
    if os.path.exists(tmp_path):
        os.remove(tmp_path)

    src = sqlite3.connect(private_db_path)
    src.row_factory = sqlite3.Row
    dst = init_db(tmp_path, is_private=False)

    table_cols = {
        'prefectures': ['pref_code', 'pref_name', 'region'],
        'source_urls': ['source_url_id', 'pref_code', 'fiscal_year', 'category', 'status', 'published_date', 'page_type', 'target_url', 'sub_url', 'notes', 'updated_at'],
        'politicians': ['politician_id', 'diet_member_id', 'name', 'furigana', 'office_type', 'house', 'constituency', 'party', 'pref_code', 'elections', 'gender', 'profile_url'],
        'organizations': ['org_id', 'org_name', 'org_category', 'law_clause', 'representative_name', 'treasurer_name', 'pref_code', 'politician_id', 'source_pdf_name', 'org_source_pdf_name'],
        'organization_politician_links': ['link_id', 'org_id', 'politician_id', 'fiscal_year', 'is_primary', 'match_status', 'ocr_verified', 'source_candidate_name', 'source_pdf_name', 'org_source_pdf_name', 'created_at'],
        'parties': ['party_id', 'party_name', 'official_name', 'color_hex'],
        'organization_party_links': ['party_link_id', 'org_id', 'party_id', 'link_source', 'confidence', 'matched_rule', 'is_verified', 'created_at'],
        'reports': [
            'report_id', 'org_id', 'fiscal_year', 'carry_over_prev', 'income_current_year',
            'total_income', 'total_expense', 'carry_over_next', 'pdf_url', 'local_pdf_path', 'source_pdf_name', 'org_source_pdf_name',
            'parse_status', 'verified_status', 'page_used', 'parsed_at',
            'grant_expense_total', 'grant_expense_itemized_total', 'grant_expense_other_total', 'grant_reconcile_status',
            'expense_reconcile_status',
        ],
        'donors': [
            'donor_id', 'donor_key', 'donor_type', 'donor_name', 'office_address', 'prefecture',
            'occupation_raw', 'occupation_category',
            'org_donor_type', 'org_donor_name', 'org_occupation_raw', 'source_pdf_name', 'org_source_pdf_name', 'created_at',
        ],
        'income_details': [
            'income_id', 'report_id', 'donor_id', 'donor_type', 'category', 'payer_name', 'office_address', 'payer_prefecture',
            'payer_occupation', 'occupation_category', 'amount', 'transaction_date',
            'org_donor_type', 'org_payer_name', 'org_payer_occupation', 'org_transaction_date',
            'source_pdf_name', 'org_source_pdf_name',
        ],
        'expense_details': [
            'expense_id', 'report_id', 'expense_group', 'category', 'sub_category', 'purpose', 'payee_name',
            'office_address', 'payee_prefecture', 'recipient_type', 'recipient_org_id', 'is_other_aggregate',
            'amount', 'transaction_date', 'org_payee_name', 'org_transaction_date', 'source_pdf_name', 'org_source_pdf_name',
        ],
    }

    select_exprs = {
        'donors': {
            'office_address': "CASE WHEN donor_type != '個人' THEN COALESCE(NULLIF(office_address, ''), full_address, '') ELSE '' END AS office_address"
            if _has_column(src, 'donors', 'full_address') else "CASE WHEN donor_type != '個人' THEN COALESCE(office_address, '') ELSE '' END AS office_address"
        },
        'income_details': {
            'office_address': "CASE WHEN donor_type != '個人' THEN COALESCE(NULLIF(office_address, ''), payer_address, '') ELSE '' END AS office_address"
            if _has_column(src, 'income_details', 'payer_address') else "CASE WHEN donor_type != '個人' THEN COALESCE(office_address, '') ELSE '' END AS office_address"
        },
        'expense_details': {
            'office_address': "CASE WHEN recipient_type != '個人' THEN COALESCE(NULLIF(office_address, ''), payee_address, '') ELSE '' END AS office_address"
            if _has_column(src, 'expense_details', 'payee_address') else "CASE WHEN recipient_type != '個人' THEN COALESCE(office_address, '') ELSE '' END AS office_address"
        },
    }

    where_clauses: Dict[str, str] = {}
    if linked_or_parsed_only:
        linked_org_subq = (
            "org_id IN (SELECT org_id FROM organization_politician_links) "
            "OR politician_id IS NOT NULL "
            "OR org_id IN (SELECT org_id FROM reports WHERE parse_status = 'parsed' OR grant_reconcile_status IS NOT NULL OR expense_reconcile_status IS NOT NULL)"
        )
        where_clauses['organizations'] = f"WHERE {linked_org_subq}"
        where_clauses['organization_party_links'] = f"WHERE org_id IN (SELECT org_id FROM organizations WHERE {linked_org_subq})"
        where_clauses['reports'] = (
            "WHERE parse_status = 'parsed' "
            "OR grant_reconcile_status IS NOT NULL "
            "OR expense_reconcile_status IS NOT NULL "
            "OR org_id IN (SELECT org_id FROM organization_politician_links) "
            "OR org_id IN (SELECT org_id FROM organizations WHERE politician_id IS NOT NULL)"
        )

    counts = {}
    try:
        with dst:
            for tbl, cols in table_cols.items():
                col_list = ', '.join(cols)
                expr_map = select_exprs.get(tbl, {})
                sel_list = ', '.join(expr_map.get(c, c) for c in cols)
                placeholders = ', '.join('?' for _ in cols)
                clause = where_clauses.get(tbl, '')
                rows = [tuple(r) for r in src.execute(f'SELECT {sel_list} FROM {tbl} {clause}')]
                if rows:
                    dst.executemany(f'INSERT INTO {tbl} ({col_list}) VALUES ({placeholders})', rows)
                counts[tbl] = len(rows)
    finally:
        src.close()
        dst.close()

    _safe_replace(tmp_path, public_db_path)
    return counts


def _short_fy_to_label(fy: str) -> str:
    m = re.fullmatch(r'R(\d+)', (fy or '').strip(), re.IGNORECASE)
    if m:
        n = int(m.group(1))
        return '令和元年' if n == 1 else f'令和{n}年'
    return fy


def _build_donors_year_slice(conn: sqlite3.Connection, fy: str) -> Dict[str, Any]:
    rows = conn.execute(
        '''SELECT
               donor_key,
               donor_type,
               donor_name,
               prefecture,
               occupation_category,
               diet_member_id,
               party,
               org_name,
               total_amount,
               gift_count
           FROM v_donor_politician_totals
           WHERE fiscal_year = ? AND politician_id IS NOT NULL
           ORDER BY total_amount DESC, donor_name ASC''',
        (fy,),
    ).fetchall()

    by_donor: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        dkey = r['donor_key']
        entry = by_donor.get(dkey)
        if entry is None:
            entry = {
                'k': dkey,
                't': r['donor_type'],
                'n': r['donor_name'],
                'p': r['prefecture'],
                'o': r['occupation_category'],
                'total': 0,
                'gifts': [],
            }
            by_donor[dkey] = entry
        amt = int(r['total_amount'] or 0)
        entry['total'] += amt
        entry['gifts'].append({
            'mid': str(r['diet_member_id']),
            'party': r['party'] or '',
            'org': r['org_name'] or '',
            'amt': amt,
            'cnt': int(r['gift_count'] or 1),
        })

    donors_list = sorted(by_donor.values(), key=lambda x: (-x['total'], x['n']))
    return {
        'fiscal_year': fy,
        'fiscal_year_label': _short_fy_to_label(fy),
        'donor_count': len(donors_list),
        'gift_row_count': len(rows),
        'donors': donors_list,
    }


def export_donors_js(
    public_db_path: str = DEFAULT_PUBLIC_DB_PATH,
    out_js_path: str = DEFAULT_DONORS_JS_PATH,
    fiscal_year: Optional[str] = None,
) -> Dict[str, Any]:
    """
    公開用 DB からフロントエンド配信用の `seijishikin_donors.js` (`window.SEIJISHIKIN_DONORS`) を
    詳細住所を一切含めない形でアトミック生成する。複数年度が存在する場合は years マップへ格納し、
    最新年度（または指定年度）をトップレベル互換フィールドへ展開する。
    """
    conn = sqlite3.connect(public_db_path)
    conn.row_factory = sqlite3.Row
    try:
        if fiscal_year:
            fys = [fiscal_year]
        else:
            raw_fys = [
                r[0] for r in conn.execute(
                    'SELECT DISTINCT fiscal_year FROM v_donor_politician_totals WHERE politician_id IS NOT NULL'
                )
            ]
            fys = sorted(
                raw_fys,
                key=lambda y: int(re.sub(r'\D', '', y) or '0'),
                reverse=True,
            ) or ['R6']
        slices = {fy: _build_donors_year_slice(conn, fy) for fy in fys}
    finally:
        conn.close()

    default_fy = fys[0]
    default_slice = slices[default_fy]
    years_map = {}
    available_labels = []
    for fy in fys:
        sl = slices[fy]
        lbl = sl['fiscal_year_label']
        available_labels.append(lbl)
        years_map[lbl] = {
            'fiscal_year': fy,
            'fiscal_year_label': lbl,
            'donor_count': sl['donor_count'],
            'gift_row_count': sl['gift_row_count'],
            'donors': sl['donors'],
        }

    payload = {
        'fiscal_year': default_fy,
        'default_year': _short_fy_to_label(default_fy),
        'available_years': available_labels,
        'donor_count': default_slice['donor_count'],
        'gift_row_count': default_slice['gift_row_count'],
        'privacy_note': '詳細住所は非公開用DBのみに保持し、公開データでは都道府県のみ掲載しています。',
        'donors': default_slice['donors'],
        'years': years_map,
    }

    js_body = 'window.SEIJISHIKIN_DONORS = ' + json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + ';\n'
    tmp_path = out_js_path + '.tmp'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        f.write(js_body)
    _safe_replace(tmp_path, out_js_path)

    return {
        'fiscal_year': default_fy,
        'available_years': available_labels,
        'donor_count': default_slice['donor_count'],
        'gift_row_count': default_slice['gift_row_count'],
        'out_js_path': out_js_path,
        'bytes': os.path.getsize(out_js_path),
    }


def get_db_stats(conn: sqlite3.Connection) -> Dict[str, Any]:
    """DB 内各テーブル・サマリービューの件数を集計して返す。"""
    tables = [
        'prefectures',
        'source_urls',
        'politicians',
        'organizations',
        'organization_politician_links',
        'reports',
        'donors',
        'income_details',
        'expense_details',
    ]
    counts: Dict[str, Any] = {
        t: int(conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]) for t in tables
    }
    counts['v_politician_yearly_summary'] = int(
        conn.execute('SELECT COUNT(*) FROM v_politician_yearly_summary').fetchone()[0]
    )
    counts['reports_by_year_status'] = [
        dict(row)
        for row in conn.execute(
            'SELECT fiscal_year, parse_status, COUNT(*) AS cnt FROM reports GROUP BY fiscal_year, parse_status ORDER BY fiscal_year, parse_status'
        )
    ]
    return counts


VALID_ORG_CATEGORIES = (
    '政党',
    '政党の支部',
    '政治資金団体',
    '政治資金規正法第18条の2第1項の規定による政治団体',
    '資金管理団体',
    '国会議員関係政治団体',
    'その他の政治団体',
)


def update_organization_categories(conn: sqlite3.Connection, updates: List[Tuple[int, str]]) -> int:
    """
    政治団体マスタ (`organizations.org_category`) を表紙 OCR 判定済みの正規区分へ一括更新する。
    """
    if not updates:
        return 0
    valid_set = set(VALID_ORG_CATEGORIES)
    cleaned = [(cat, int(org_id)) for org_id, cat in updates if cat in valid_set]
    if not cleaned:
        return 0
    with conn:
        conn.executemany(
            'UPDATE organizations SET org_category = ? WHERE org_id = ?',
            cleaned,
        )
    return len(cleaned)


DEFAULT_CSV_DIR = os.path.join(BASE_DIR, 'data', 'csv')


STRICT_DATE_RE = re.compile(r'^(?:R\d{1,2}\.\d{1,2}(?:\.\d{1,2})?|\d{4}\.\d{1,2}\.\d{1,2}|\d{1,2}\.\d{1,2})$')


def normalize_and_validate_date(date_str: Optional[str]) -> str:
    """取引日付を R7.5.2 / 5.30 形式へ正規化し、不正文字列（0-0-0 や住所断片等）は空文字へ正規化する。"""
    s = unicodedata.normalize('NFKC', str(date_str or '')).strip()
    s = re.sub(r'\s+', '', s)
    if not s:
        return ''
    s = re.sub(r'^[只HＨ]', 'R', s)
    s = re.sub(r'^0{2,}(?=R?\d{1,2}[./])', '', s)
    m = re.search(r'(R\d{1,2}|20\d{2})[./年-](\d{1,2})(?:[./月-](\d{1,2}))?', s)
    if m:
        yr, mo, dy = m.group(1), int(m.group(2)), m.group(3)
        if yr.startswith('20'):
            ry = int(yr) - 2018
            yr = f'R{ry}' if ry >= 1 else yr
        cand = f'{yr}.{mo}.{int(dy)}' if dy is not None else f'{yr}.{mo}'
        return cand if STRICT_DATE_RE.fullmatch(cand) else ''
    m2 = re.search(r'(\d{1,2})[./月-](\d{1,2})', s)
    if m2:
        cand = f'{int(m2.group(1))}.{int(m2.group(2))}'
        return cand if STRICT_DATE_RE.fullmatch(cand) else ''
    return ''


def export_db_to_csv(
    db_path: str = DEFAULT_PUBLIC_DB_PATH,
    out_dir: str = DEFAULT_CSV_DIR,
    include_views: bool = True,
) -> Dict[str, int]:
    """
    SQLite DB 内の全テーブル（および任意でビュー）を UTF-8 (BOM付) CSV ファイルへアトミックに出力する。
    """
    os.makedirs(out_dir, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    counts: Dict[str, int] = {}
    try:
        types = "('table', 'view')" if include_views else "('table')"
        objs = [
            row['name']
            for row in conn.execute(
                f"SELECT name FROM sqlite_master WHERE type IN {types} AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()
        ]
        for name in objs:
            cur = conn.execute(f'SELECT * FROM "{name}"')
            headers = [desc[0] for desc in (cur.description or [])]
            csv_path = os.path.join(out_dir, f'{name}.csv')
            tmp_path = csv_path + '.tmp'
            row_cnt = 0
            with open(tmp_path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                if headers:
                    writer.writerow(headers)
                for row in cur:
                    writer.writerow([row[h] if row[h] is not None else '' for h in headers])
                    row_cnt += 1
            try:
                os.replace(tmp_path, csv_path)
                counts[name] = row_cnt
            except PermissionError:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                print(f"[警告] CSV ロック中のためスキップしました: {csv_path}", file=sys.stderr)
    finally:
        conn.close()
    return counts


def audit_donor_anomalies(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    寄附者・収入明細テーブルの潜在的 OCR 異常（欠損疑いの短い団体名・都道府県不明集中報告書・
    異常小額・カタカナ内記号残存）を `source_pdf_name` 付きで監査レポートとして返す。
    """
    truncated_orgs = []
    for r in conn.execute(
        """SELECT i.income_id, i.report_id, r.fiscal_year, o.org_name, i.donor_type, i.payer_name,
                  i.payer_prefecture, i.amount, i.source_pdf_name, i.org_source_pdf_name
           FROM income_details i
           JOIN reports r ON r.report_id = i.report_id
           JOIN organizations o ON o.org_id = r.org_id
           WHERE i.donor_type IN ('政治団体', '法人その他の団体')"""
    ).fetchall():
        if dnn.is_truncated_org_name(r['payer_name']):
            truncated_orgs.append(dict(r))

    unknown_pref_reports = []
    for r in conn.execute(
        """SELECT r.report_id, r.fiscal_year, o.org_name, r.source_pdf_name, r.org_source_pdf_name,
                  COUNT(*) AS total_rows,
                  SUM(CASE WHEN i.payer_prefecture = '不明' THEN 1 ELSE 0 END) AS unknown_rows
           FROM income_details i
           JOIN reports r ON r.report_id = i.report_id
           JOIN organizations o ON o.org_id = r.org_id
           GROUP BY r.report_id
           HAVING COUNT(*) >= 4 AND CAST(SUM(CASE WHEN i.payer_prefecture = '不明' THEN 1 ELSE 0 END) AS REAL) / COUNT(*) > 0.5
           ORDER BY unknown_rows DESC"""
    ).fetchall():
        unknown_pref_reports.append(dict(r))

    small_amounts = [
        dict(r)
        for r in conn.execute(
            """SELECT i.income_id, i.report_id, r.fiscal_year, o.org_name, i.payer_name, i.amount, i.source_pdf_name
               FROM income_details i
               JOIN reports r ON r.report_id = i.report_id
               JOIN organizations o ON o.org_id = r.org_id
               WHERE i.amount < 1000
               ORDER BY i.amount ASC LIMIT 50"""
        ).fetchall()
    ]

    katakana_noise = []
    for r in conn.execute(
        """SELECT i.income_id, i.report_id, o.org_name, i.payer_name, i.source_pdf_name
           FROM income_details i
           JOIN reports r ON r.report_id = i.report_id
           JOIN organizations o ON o.org_id = r.org_id
           WHERE i.donor_type IN ('政治団体', '法人その他の団体')"""
    ).fetchall():
        if re.search(r'[ァ-ヶー][/~ヾゞ][ァ-ヶー]', r['payer_name'] or ''):
            katakana_noise.append(dict(r))

    return {
        'truncated_org_count': len(truncated_orgs),
        'truncated_org_samples': truncated_orgs[:30],
        'unknown_pref_heavy_report_count': len(unknown_pref_reports),
        'unknown_pref_heavy_reports': unknown_pref_reports[:30],
        'small_amount_count': len(small_amounts),
        'small_amount_samples': small_amounts[:20],
        'katakana_noise_count': len(katakana_noise),
        'katakana_noise_samples': katakana_noise[:20],
    }


def main():
    parser = argparse.ArgumentParser(description='二層（非公開・公開）政治資金収支報告書 SQLite DB 構築・同期ツール')
    parser.add_argument('--db', '--private-db', dest='private_db', default=DEFAULT_PRIVATE_DB_PATH, help='非公開用 SQLite DB パス')
    parser.add_argument('--public-db', default=DEFAULT_PUBLIC_DB_PATH, help='公開用 SQLite DB パス')
    parser.add_argument('--donors-js', default=DEFAULT_DONORS_JS_PATH, help='Web配信用 seijishikin_donors.js パス')
    parser.add_argument('--data-js', default=DEFAULT_DATA_JS, help='data.js パス')
    parser.add_argument('--map-json', default=DEFAULT_MAP_JSON, help='seijishikin_member_map.json パス')
    parser.add_argument('--pages-csv', default=DEFAULT_PAGES_CSV, help='R7_Pages.csv パス')
    parser.add_argument('--r7-list', default=DEFAULT_R7_LIST_CSV, help='2025_download_list.csv パス')
    parser.add_argument('--import-r7-list', action='store_true', help='2025_download_list.csv の全国R7対象団体も非公開DBへ取込む')
    parser.add_argument('--export-only', action='store_true', help='既存非公開DBから公開DBと seijishikin_donors.js のみ再生成する')
    parser.add_argument('--full-public-db', action='store_true', help='公開DBに未解析レコードも含める')
    parser.add_argument('--export-csv', nargs='?', const=DEFAULT_CSV_DIR, default=None, help='公開DBの全テーブル・ビューをCSVへ出力する')
    parser.add_argument('--export-private-csv', nargs='?', const=os.path.join(BASE_DIR, 'data', 'private', 'csv'), default=None, help='非公開DB(個人詳細住所含む)をdata/private/csvへ出力する')
    parser.add_argument('--audit-donors', nargs='?', const='', default=None, help='公開DBの寄附者OCR異常候補を監査出力する（パス指定でJSON保存）')
    args = parser.parse_args()

    if args.audit_donors is not None:
        c_aud = sqlite3.connect(args.public_db)
        c_aud.row_factory = sqlite3.Row
        try:
            rep = audit_donor_anomalies(c_aud)
        finally:
            c_aud.close()
        if args.audit_donors:
            with open(args.audit_donors, 'w', encoding='utf-8') as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
            print(f"[監査レポート保存] {args.audit_donors}")
        print(json.dumps({
            'truncated_org_count': rep['truncated_org_count'],
            'unknown_pref_heavy_report_count': rep['unknown_pref_heavy_report_count'],
            'small_amount_count': rep['small_amount_count'],
            'katakana_noise_count': rep['katakana_noise_count'],
        }, ensure_ascii=False))
        return

    if args.export_csv is not None:
        csv_counts = export_db_to_csv(args.public_db, args.export_csv, include_views=True)
        print(f"[CSV出力完了] {args.export_csv} / counts={json.dumps(csv_counts, ensure_ascii=False)}")
        return

    if args.export_private_csv is not None:
        pcsv_counts = export_db_to_csv(args.private_db, args.export_private_csv, include_views=True)
        print(f"[非公開CSV出力完了] {args.export_private_csv} / counts={json.dumps(pcsv_counts, ensure_ascii=False)}")
        return

    if not args.export_only:
        conn = init_db(args.private_db, is_private=True)
        try:
            pref_cnt = seed_prefectures(conn)
            pol_cnt = sync_politicians_from_data_js(conn, args.data_js)
            src_cnt = sync_source_urls_from_csv(conn, args.pages_csv)
            map_res = import_seijishikin_member_map(conn, args.map_json, fiscal_year='R6') if os.path.exists(args.map_json) else {}
            r7_res = import_r7_download_list(conn, args.r7_list, fiscal_year='R7') if args.import_r7_list else None
            party_res = sync_organization_party_links(conn)
            stats = get_db_stats(conn)
        finally:
            conn.close()
        priv_bytes = os.path.getsize(args.private_db) if os.path.exists(args.private_db) else 0
        print(f"[非公開DB更新完了] {args.private_db} ({priv_bytes:,} bytes)")
        print(f"[同期件数] prefectures={pref_cnt}, politicians={pol_cnt}, source_urls={src_cnt}, r6_map={map_res}, party_links={party_res}")
        if r7_res is not None:
            print(f"[R7一覧取込] {r7_res}")
        print(f"[非公開DB集計] {json.dumps(stats, ensure_ascii=False)}")

    pub_counts = export_public_db(args.private_db, args.public_db, linked_or_parsed_only=not args.full_public_db)
    pub_bytes = os.path.getsize(args.public_db) if os.path.exists(args.public_db) else 0
    print(f"[公開DB生成完了] {args.public_db} ({pub_bytes:,} bytes) / counts={pub_counts}")

    js_res = export_donors_js(args.public_db, args.donors_js)
    print(f"[配信JS生成完了] {js_res}")


if __name__ == '__main__':
    main()
