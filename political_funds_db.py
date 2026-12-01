# -*- coding: utf-8 -*-
"""
political_funds_db.py - 政治資金収支報告書（国会議員紐づけ・収支管理）SQLite DB 構築・同期モジュール

political_funds_colab_pipeline.py の正規化スキーマをベースに、
Giin の国会議員マスター (data.js / 712名) および既存の総務省収支データ (seijishikin_member_map.json)、
全国都道府県ソース一覧 (R7_Pages.csv / 2025_download_list.csv) を統合管理する SQLite データベースを構築・更新する。
"""

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple

from build_r7_download_list import strip_pdf_noise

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
DEFAULT_DB_PATH = os.path.join(BASE_DIR, 'data', 'political_funds.db')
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

DDL_SCRIPT = '''
PRAGMA foreign_keys = ON;

-- 1. 都道府県・届出先マスタ（00=総務省, 01..47=都道府県）
CREATE TABLE IF NOT EXISTS prefectures (
    pref_code TEXT PRIMARY KEY,
    pref_name TEXT NOT NULL,
    region TEXT NOT NULL
);

-- 2. 公開URLマスタ（R7_Pages.csv / colab_master同期用）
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
    office_type TEXT,          -- 衆議院議員 / 参議院議員 等
    house TEXT,                -- 衆議院 / 参議院
    constituency TEXT,         -- 選挙区
    party TEXT,                -- 会派・所属政党
    pref_code TEXT,
    elections INTEGER,
    gender TEXT,
    profile_url TEXT,
    UNIQUE (name, office_type),
    FOREIGN KEY (pref_code) REFERENCES prefectures(pref_code)
);

-- 4. 政治団体マスタ（国会議員関係政治団体・政党支部・資金管理団体・その他）
CREATE TABLE IF NOT EXISTS organizations (
    org_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_name TEXT NOT NULL,
    org_category TEXT,         -- 政党の支部 / 国会議員関係政治団体 / 資金管理団体 / その他
    law_clause TEXT,           -- 1号 / 2号 / 1・2号 等
    representative_name TEXT,
    treasurer_name TEXT,
    pref_code TEXT NOT NULL DEFAULT '00',
    politician_id INTEGER,     -- 主たる関連議員（後方互換・代表紐づけ）
    UNIQUE (org_name, pref_code),
    FOREIGN KEY (pref_code) REFERENCES prefectures(pref_code),
    FOREIGN KEY (politician_id) REFERENCES politicians(politician_id) ON DELETE SET NULL
);

-- 5. 政治団体 × 国会議員 多対多紐づけテーブル（1団体に複数議員・1議員に複数団体対応）
CREATE TABLE IF NOT EXISTS organization_politician_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL,
    politician_id INTEGER NOT NULL,
    fiscal_year TEXT NOT NULL DEFAULT '',
    is_primary INTEGER NOT NULL DEFAULT 1,
    match_status TEXT,
    ocr_verified TEXT,
    source_candidate_name TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (org_id, politician_id, fiscal_year),
    FOREIGN KEY (org_id) REFERENCES organizations(org_id) ON DELETE CASCADE,
    FOREIGN KEY (politician_id) REFERENCES politicians(politician_id) ON DELETE CASCADE
);

-- 6. 収支報告書サマリー（団体 × 年度別）
CREATE TABLE IF NOT EXISTS reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL,
    fiscal_year TEXT NOT NULL, -- 例: R6, R7
    carry_over_prev INTEGER DEFAULT 0,
    income_current_year INTEGER DEFAULT 0, -- 本年の収入額
    total_income INTEGER DEFAULT 0,        -- 収入総額（前年繰越 + 本年の収入額）
    total_expense INTEGER DEFAULT 0,       -- 支出総額
    carry_over_next INTEGER DEFAULT 0,     -- 翌年への繰越額
    pdf_url TEXT NOT NULL,
    local_pdf_path TEXT,
    parse_status TEXT NOT NULL DEFAULT 'pending', -- pending / parsed / error
    verified_status TEXT,
    page_used INTEGER,
    parsed_at TEXT,
    UNIQUE (org_id, fiscal_year),
    FOREIGN KEY (org_id) REFERENCES organizations(org_id) ON DELETE CASCADE
);

-- 7. 収入・寄附明細
CREATE TABLE IF NOT EXISTS income_details (
    income_id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL,
    category TEXT NOT NULL,    -- 個人寄附 / 法人等寄附 / 政治団体寄附 / パーティー収入 / 党費・会費 等
    payer_name TEXT NOT NULL,  -- 寄附者・支払者名
    payer_address TEXT,
    payer_occupation TEXT,
    amount INTEGER NOT NULL,
    transaction_date TEXT,
    FOREIGN KEY (report_id) REFERENCES reports(report_id) ON DELETE CASCADE
);

-- 8. 支出明細
CREATE TABLE IF NOT EXISTS expense_details (
    expense_id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL,
    category TEXT NOT NULL,    -- 経常経費 / 政治活動費 等
    sub_category TEXT,
    purpose TEXT,              -- 支出の目的
    payee_name TEXT NOT NULL,  -- 支出を受けた者（相手方）
    payee_address TEXT,
    amount INTEGER NOT NULL,
    transaction_date TEXT,
    FOREIGN KEY (report_id) REFERENCES reports(report_id) ON DELETE CASCADE
);

-- インデックス
CREATE INDEX IF NOT EXISTS idx_politicians_diet_member_id ON politicians(diet_member_id);
CREATE INDEX IF NOT EXISTS idx_organizations_politician_id ON organizations(politician_id);
CREATE INDEX IF NOT EXISTS idx_org_pol_links_pol_year ON organization_politician_links(politician_id, fiscal_year);
CREATE INDEX IF NOT EXISTS idx_reports_year ON reports(fiscal_year);
CREATE INDEX IF NOT EXISTS idx_reports_parse_status ON reports(parse_status);
CREATE INDEX IF NOT EXISTS idx_income_report_id ON income_details(report_id);
CREATE INDEX IF NOT EXISTS idx_income_payer ON income_details(payer_name);
CREATE INDEX IF NOT EXISTS idx_expense_report_id ON expense_details(report_id);
CREATE INDEX IF NOT EXISTS idx_expense_payee ON expense_details(payee_name);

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
'''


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


def init_db(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """SQLite DB ファイルを初期化（DDL 適用・外部キー有効化）して接続を返す。"""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON;')
    conn.executescript(DDL_SCRIPT)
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
    """2025_download_list.csv の行から団体名を抽出・正規化する。"""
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
    political_funds_colab_pipeline.py の save_parsed_report_to_sqlite と互換のインターフェースを提供する。
    """
    org_name = (data.get('org_name') or '').strip()
    if not org_name:
        raise ValueError("data['org_name'] は必須です")

    norm_fy = _normalize_fiscal_year(fiscal_year, default=fiscal_year)
    norm_pref = _resolve_pref_code(pref_code, default=pref_code) or '00'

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
                        'SELECT politician_id FROM politicians WHERE name = ? AND COALESCE(office_type, \'\') = ?',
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

        # 収入・支出明細を置換登録
        conn.execute('DELETE FROM income_details WHERE report_id = ?', (report_id,))
        conn.execute('DELETE FROM expense_details WHERE report_id = ?', (report_id,))

        income_rows = [
            (
                report_id,
                str(d.get('category') or 'その他収入'),
                str(d.get('payer_name') or '不明'),
                d.get('payer_address') or '',
                d.get('payer_occupation') or '',
                int(d.get('amount') or 0),
                d.get('transaction_date') or '',
            )
            for d in (data.get('income_details') or [])
        ]
        if income_rows:
            conn.executemany(
                '''INSERT INTO income_details
                       (report_id, category, payer_name, payer_address, payer_occupation, amount, transaction_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?)''',
                income_rows,
            )

        expense_rows = [
            (
                report_id,
                str(d.get('category') or 'その他支出'),
                d.get('sub_category') or '',
                d.get('purpose') or '',
                str(d.get('payee_name') or '不明'),
                d.get('payee_address') or '',
                int(d.get('amount') or 0),
                d.get('transaction_date') or '',
            )
            for d in (data.get('expense_details') or [])
        ]
        if expense_rows:
            conn.executemany(
                '''INSERT INTO expense_details
                       (report_id, category, sub_category, purpose, payee_name, payee_address, amount, transaction_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                expense_rows,
            )

    return report_id


def get_db_stats(conn: sqlite3.Connection) -> Dict[str, Any]:
    """DB 内各テーブル・サマリービューの件数を集計して返す。"""
    tables = [
        'prefectures',
        'source_urls',
        'politicians',
        'organizations',
        'organization_politician_links',
        'reports',
        'income_details',
        'expense_details',
    ]
    counts = {t: int(conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]) for t in tables}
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


def main():
    parser = argparse.ArgumentParser(description='政治資金収支報告書 SQLite DB 構築・同期ツール')
    parser.add_argument('--db', default=DEFAULT_DB_PATH, help='出力先 SQLite DB パス')
    parser.add_argument('--data-js', default=DEFAULT_DATA_JS, help='data.js パス')
    parser.add_argument('--map-json', default=DEFAULT_MAP_JSON, help='seijishikin_member_map.json パス')
    parser.add_argument('--pages-csv', default=DEFAULT_PAGES_CSV, help='R7_Pages.csv パス')
    parser.add_argument('--r7-list', default=DEFAULT_R7_LIST_CSV, help='2025_download_list.csv パス')
    parser.add_argument('--import-r7-list', action='store_true', help='2025_download_list.csv の全国R7対象団体もDBへ取込む')
    args = parser.parse_args()

    conn = init_db(args.db)
    try:
        pref_cnt = seed_prefectures(conn)
        pol_cnt = sync_politicians_from_data_js(conn, args.data_js)
        src_cnt = sync_source_urls_from_csv(conn, args.pages_csv)
        map_res = import_seijishikin_member_map(conn, args.map_json, fiscal_year='R6') if os.path.exists(args.map_json) else {}
        r7_res = import_r7_download_list(conn, args.r7_list, fiscal_year='R7') if args.import_r7_list else None
        stats = get_db_stats(conn)
    finally:
        conn.close()

    size_bytes = os.path.getsize(args.db) if os.path.exists(args.db) else 0
    print(f"[DB初期化完了] {args.db} ({size_bytes:,} bytes)")
    print(f"[同期件数] prefectures={pref_cnt}, politicians={pol_cnt}, source_urls={src_cnt}, r6_map={map_res}")
    if r7_res is not None:
        print(f"[R7一覧取込] {r7_res}")
    print(f"[DB集計] {json.dumps(stats, ensure_ascii=False)}")


if __name__ == '__main__':
    main()
