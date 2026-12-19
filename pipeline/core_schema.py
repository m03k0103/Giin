# -*- coding: utf-8 -*-
"""SSoT core_* tables and anonymizing v_public_* views inside base.db."""

import sqlite3
from typing import Dict, Tuple

from pipeline.diet_members_db import init_diet_members_schema
from pipeline.domain import STD_7_ORG_CATEGORIES
from pipeline.entity_id.registry import (
    ensure_entities_allow_party,
    init_cluster_schema,
    init_entity_schema,
)

CORE_REPORTS_BREAKDOWN_COLS: Tuple[str, ...] = (
    "dues_amount",
    "donation_individual",
    "donation_corp",
    "donation_political_org",
    "donation_anonymous",
    "business_income_total",
    "loan_income_total",
    "grant_income_total",
    "other_income_total",
    "ordinary_expense_total",
    "political_expense_total",
)

CORE_DDL = """
CREATE TABLE IF NOT EXISTS core_prefectures (
    pref_code TEXT PRIMARY KEY,
    pref_name TEXT NOT NULL,
    region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS core_source_urls (
    source_url_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pref_code TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'published',
    published_date TEXT,
    page_type TEXT,
    target_url TEXT NOT NULL,
    sub_url TEXT,
    notes TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(pref_code, fiscal_year, target_url)
);

CREATE TABLE IF NOT EXISTS core_parties (
    entity_id TEXT PRIMARY KEY,
    party_name TEXT UNIQUE NOT NULL,
    official_name TEXT NOT NULL DEFAULT '',
    color_hex TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS core_politicians (
    entity_id TEXT PRIMARY KEY,
    diet_member_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    furigana TEXT NOT NULL DEFAULT '',
    office_type TEXT NOT NULL DEFAULT '',
    house TEXT NOT NULL DEFAULT '',
    constituency TEXT NOT NULL DEFAULT '',
    party TEXT NOT NULL DEFAULT '',
    pref_code TEXT NOT NULL DEFAULT '00',
    elections INTEGER,
    gender TEXT NOT NULL DEFAULT '',
    profile_url TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS core_organizations (
    entity_id TEXT PRIMARY KEY,
    org_name TEXT NOT NULL,
    org_category TEXT NOT NULL DEFAULT '',
    law_clause TEXT NOT NULL DEFAULT '',
    is_fund_management_org INTEGER NOT NULL DEFAULT 0,
    is_diet_member_related_org INTEGER NOT NULL DEFAULT 0,
    representative_name TEXT DEFAULT '',
    treasurer_name TEXT DEFAULT '',
    pref_code TEXT NOT NULL DEFAULT '00',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT '',
    UNIQUE(org_name, pref_code)
);

CREATE TABLE IF NOT EXISTS core_org_politician_links (
    org_entity_id TEXT NOT NULL,
    politician_entity_id TEXT NOT NULL,
    fiscal_year TEXT NOT NULL DEFAULT 'R7',
    is_primary INTEGER NOT NULL DEFAULT 0,
    match_status TEXT NOT NULL DEFAULT '',
    ocr_verified TEXT NOT NULL DEFAULT '',
    source_candidate_name TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_entity_id, politician_entity_id, fiscal_year)
);

CREATE TABLE IF NOT EXISTS core_org_party_links (
    org_entity_id TEXT NOT NULL,
    party_entity_id TEXT NOT NULL,
    is_headquarters INTEGER NOT NULL DEFAULT 0,
    link_source TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    matched_rule TEXT NOT NULL DEFAULT '',
    is_verified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_entity_id, party_entity_id)
);

CREATE TABLE IF NOT EXISTS core_reports (
    report_uid INTEGER PRIMARY KEY,
    org_entity_id TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    fiscal_year_label TEXT NOT NULL,
    carry_over_prev INTEGER NOT NULL DEFAULT 0,
    income_current_year INTEGER NOT NULL DEFAULT 0,
    total_income INTEGER NOT NULL DEFAULT 0,
    total_expense INTEGER NOT NULL DEFAULT 0,
    carry_over_next INTEGER NOT NULL DEFAULT 0,
    pdf_url TEXT NOT NULL DEFAULT '',
    local_pdf_path TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT '',
    parse_status TEXT NOT NULL DEFAULT 'parsed',
    verified_status TEXT NOT NULL DEFAULT '',
    page_used INTEGER,
    parsed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    grant_expense_total INTEGER,
    grant_expense_itemized_total INTEGER NOT NULL DEFAULT 0,
    grant_expense_other_total INTEGER NOT NULL DEFAULT 0,
    grant_reconcile_status TEXT,
    expense_reconcile_status TEXT,
    dues_amount INTEGER,
    donation_individual INTEGER,
    donation_corp INTEGER,
    donation_political_org INTEGER,
    donation_anonymous INTEGER,
    business_income_total INTEGER,
    loan_income_total INTEGER,
    grant_income_total INTEGER,
    other_income_total INTEGER,
    ordinary_expense_total INTEGER,
    political_expense_total INTEGER
);

CREATE TABLE IF NOT EXISTS core_income_lines (
    line_uid TEXT PRIMARY KEY,
    report_uid INTEGER NOT NULL,
    file_id INTEGER,
    form_no INTEGER NOT NULL,
    donor_entity_id TEXT NOT NULL DEFAULT '',
    donor_type TEXT NOT NULL,
    category TEXT NOT NULL,
    payer_name TEXT NOT NULL,
    payer_address TEXT NOT NULL DEFAULT '',
    office_address TEXT NOT NULL DEFAULT '',
    payer_prefecture TEXT NOT NULL DEFAULT '',
    payer_occupation TEXT NOT NULL DEFAULT '',
    occupation_category TEXT NOT NULL DEFAULT '',
    amount INTEGER NOT NULL,
    transaction_date TEXT NOT NULL DEFAULT '',
    is_other_aggregate INTEGER NOT NULL DEFAULT 0,
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS core_expense_lines (
    line_uid TEXT PRIMARY KEY,
    report_uid INTEGER NOT NULL,
    file_id INTEGER,
    form_no INTEGER NOT NULL,
    expense_group TEXT NOT NULL,
    category TEXT NOT NULL,
    sub_category TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    payee_name TEXT NOT NULL,
    payee_address TEXT NOT NULL DEFAULT '',
    office_address TEXT NOT NULL DEFAULT '',
    payee_prefecture TEXT NOT NULL DEFAULT '',
    recipient_type TEXT NOT NULL,
    recipient_org_entity_id TEXT NOT NULL DEFAULT '',
    payee_entity_id TEXT NOT NULL DEFAULT '',
    is_other_aggregate INTEGER NOT NULL DEFAULT 0,
    amount INTEGER NOT NULL,
    transaction_date TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS core_inter_org_reconciliation (
    fiscal_year TEXT NOT NULL,
    sender_unique_entity_id TEXT NOT NULL,
    receiver_unique_entity_id TEXT NOT NULL,
    sender_name TEXT NOT NULL DEFAULT '',
    receiver_name TEXT NOT NULL DEFAULT '',
    sender_report_uid INTEGER DEFAULT NULL,
    receiver_report_uid INTEGER DEFAULT NULL,
    sender_pdf_url TEXT DEFAULT NULL,
    receiver_pdf_url TEXT DEFAULT NULL,
    sender_parse_status TEXT DEFAULT NULL,
    receiver_parse_status TEXT DEFAULT NULL,
    sender_tx_count INTEGER NOT NULL DEFAULT 0,
    sender_amount INTEGER NOT NULL DEFAULT 0,
    receiver_tx_count INTEGER NOT NULL DEFAULT 0,
    receiver_amount INTEGER NOT NULL DEFAULT 0,
    diff_amount INTEGER NOT NULL DEFAULT 0,
    match_status TEXT NOT NULL CHECK (match_status IN ('matched', 'amount_mismatch', 'sender_only', 'receiver_only')),
    triage_category TEXT NOT NULL CHECK (triage_category IN (
        'matched',
        'below_50k_threshold',
        'counterparty_report_missing',
        'both_parsed_omission_or_ocr_suspect',
        'both_parsed_amount_mismatch'
    )),
    created_at TEXT NOT NULL,
    PRIMARY KEY (fiscal_year, sender_unique_entity_id, receiver_unique_entity_id)
);

CREATE INDEX IF NOT EXISTS idx_core_reports_fy ON core_reports(fiscal_year, org_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_income_report ON core_income_lines(report_uid);
CREATE INDEX IF NOT EXISTS idx_core_income_donor ON core_income_lines(donor_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_expense_report ON core_expense_lines(report_uid);
CREATE INDEX IF NOT EXISTS idx_core_expense_payee ON core_expense_lines(payee_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_expense_recorg ON core_expense_lines(recipient_org_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_pol_links_pol ON core_org_politician_links(politician_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_party_links_party ON core_org_party_links(party_entity_id);
CREATE INDEX IF NOT EXISTS idx_core_ior_match ON core_inter_org_reconciliation(fiscal_year, match_status);
CREATE INDEX IF NOT EXISTS idx_core_ior_triage ON core_inter_org_reconciliation(fiscal_year, triage_category);
"""

CORE_INDEX_NAMES: Tuple[str, ...] = (
    "idx_core_reports_fy",
    "idx_core_income_report",
    "idx_core_income_donor",
    "idx_core_expense_report",
    "idx_core_expense_payee",
    "idx_core_expense_recorg",
    "idx_core_pol_links_pol",
    "idx_core_party_links_party",
    "idx_core_ior_match",
    "idx_core_ior_triage",
)

CORE_INDEX_STATEMENTS: Tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_core_reports_fy ON core_reports(fiscal_year, org_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_income_report ON core_income_lines(report_uid)",
    "CREATE INDEX IF NOT EXISTS idx_core_income_donor ON core_income_lines(donor_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_expense_report ON core_expense_lines(report_uid)",
    "CREATE INDEX IF NOT EXISTS idx_core_expense_payee ON core_expense_lines(payee_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_expense_recorg ON core_expense_lines(recipient_org_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_pol_links_pol ON core_org_politician_links(politician_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_party_links_party ON core_org_party_links(party_entity_id)",
    "CREATE INDEX IF NOT EXISTS idx_core_ior_match ON core_inter_org_reconciliation(fiscal_year, match_status)",
    "CREATE INDEX IF NOT EXISTS idx_core_ior_triage ON core_inter_org_reconciliation(fiscal_year, triage_category)",
)

PUBLIC_INDEX_NAMES: Tuple[str, ...] = (
    "idx_pub_reports_fy",
    "idx_pub_income_report",
    "idx_pub_income_donor",
    "idx_pub_expense_report",
    "idx_pub_expense_payee",
    "idx_pub_expense_recorg",
)

PUBLIC_VIEW_NAMES = (
    "v_public_entities",
    "v_public_parties",
    "v_public_politicians",
    "v_public_organizations",
    "v_public_org_politician_links",
    "v_public_org_party_links",
    "v_public_reports",
    "v_public_income_lines",
    "v_public_expense_lines",
    "v_public_prefectures",
    "v_public_source_urls",
    "v_public_unique_entity_redirects",
)

PUBLIC_VIEWS_DDL = """
CREATE VIEW v_public_prefectures AS
SELECT pref_code, pref_name, region FROM core_prefectures;

CREATE VIEW v_public_source_urls AS
SELECT source_url_id, pref_code, fiscal_year, category, status, published_date, page_type, target_url, sub_url, notes, updated_at
FROM core_source_urls;

CREATE VIEW v_public_unique_entity_redirects AS
SELECT old_unique_entity_id, new_unique_entity_id, reason, merged_at
FROM unique_entity_redirects;

CREATE VIEW v_public_entities AS
WITH clustered AS (
    SELECT
        ec.unique_entity_id,
        e.entity_type,
        e.canonical_name,
        e.entity_key,
        e.prefecture,
        e.pref_code,
        e.occupation,
        e.diet_member_id,
        e.corporate_number,
        e.status,
        e.created_at,
        e.updated_at,
        ROW_NUMBER() OVER (
            PARTITION BY ec.unique_entity_id
            ORDER BY
                CASE WHEN e.entity_id = ec.unique_entity_id THEN 0 ELSE 1 END,
                CASE WHEN COALESCE(e.corporate_number, '') != '' THEN 0 ELSE 1 END,
                e.created_at ASC,
                e.entity_id ASC
        ) AS rn,
        MAX(CASE WHEN COALESCE(e.corporate_number, '') != '' THEN e.corporate_number ELSE '' END)
            OVER (PARTITION BY ec.unique_entity_id) AS cluster_corp_num
    FROM entity_clusters ec
    JOIN entities e ON e.entity_id = ec.entity_id
    WHERE e.status = 'active'
)
SELECT
    unique_entity_id,
    entity_type,
    canonical_name,
    entity_key,
    prefecture,
    pref_code,
    CASE WHEN entity_type = 'individual' THEN occupation ELSE '' END AS occupation,
    diet_member_id,
    cluster_corp_num AS corporate_number,
    status,
    created_at,
    updated_at
FROM clustered
WHERE rn = 1;

CREATE VIEW v_public_parties AS
SELECT
    ec.unique_entity_id,
    p.party_name,
    p.official_name,
    p.color_hex
FROM core_parties p
JOIN entity_clusters ec ON ec.entity_id = p.entity_id;

CREATE VIEW v_public_politicians AS
SELECT
    ec.unique_entity_id,
    p.diet_member_id,
    p.name,
    p.furigana,
    p.office_type,
    p.house,
    p.constituency,
    p.party,
    p.pref_code,
    p.elections,
    p.gender,
    p.profile_url
FROM core_politicians p
JOIN entity_clusters ec ON ec.entity_id = p.entity_id;

CREATE VIEW v_public_organizations AS
WITH ranked AS (
    SELECT
        ec.unique_entity_id,
        o.org_name,
        o.org_category,
        o.law_clause,
        o.is_fund_management_org,
        o.is_diet_member_related_org,
        o.representative_name,
        o.treasurer_name,
        o.pref_code,
        o.source_pdf_name,
        o.org_source_pdf_name,
        ROW_NUMBER() OVER (
            PARTITION BY ec.unique_entity_id
            ORDER BY CASE WHEN o.entity_id = ec.unique_entity_id THEN 0 ELSE 1 END, o.org_name ASC
        ) AS rn
    FROM core_organizations o
    JOIN entity_clusters ec ON ec.entity_id = o.entity_id
)
SELECT
    unique_entity_id,
    org_name,
    org_category,
    law_clause,
    is_fund_management_org,
    is_diet_member_related_org,
    representative_name,
    treasurer_name,
    pref_code,
    source_pdf_name,
    org_source_pdf_name
FROM ranked
WHERE rn = 1;

CREATE VIEW v_public_org_politician_links AS
SELECT
    ec_o.unique_entity_id AS org_unique_entity_id,
    ec_p.unique_entity_id AS politician_unique_entity_id,
    l.fiscal_year,
    MAX(l.is_primary) AS is_primary,
    MAX(l.match_status) AS match_status,
    MAX(l.ocr_verified) AS ocr_verified,
    MAX(l.source_candidate_name) AS source_candidate_name,
    MAX(l.source_pdf_name) AS source_pdf_name,
    MAX(l.org_source_pdf_name) AS org_source_pdf_name
FROM core_org_politician_links l
JOIN entity_clusters ec_o ON ec_o.entity_id = l.org_entity_id
JOIN entity_clusters ec_p ON ec_p.entity_id = l.politician_entity_id
GROUP BY ec_o.unique_entity_id, ec_p.unique_entity_id, l.fiscal_year;

CREATE VIEW v_public_org_party_links AS
SELECT
    ec_o.unique_entity_id AS org_unique_entity_id,
    ec_pa.unique_entity_id AS party_unique_entity_id,
    MAX(l.is_headquarters) AS is_headquarters,
    MAX(l.link_source) AS link_source,
    MAX(l.confidence) AS confidence,
    MAX(l.matched_rule) AS matched_rule,
    MAX(l.is_verified) AS is_verified
FROM core_org_party_links l
JOIN entity_clusters ec_o ON ec_o.entity_id = l.org_entity_id
JOIN entity_clusters ec_pa ON ec_pa.entity_id = l.party_entity_id
GROUP BY ec_o.unique_entity_id, ec_pa.unique_entity_id;

CREATE VIEW v_public_reports AS
SELECT
    r.report_uid,
    ec_o.unique_entity_id AS org_unique_entity_id,
    r.fiscal_year,
    r.fiscal_year_label,
    r.carry_over_prev,
    r.income_current_year,
    r.total_income,
    r.total_expense,
    r.carry_over_next,
    r.pdf_url,
    r.source_pdf_name,
    r.org_source_pdf_name,
    r.parse_status,
    r.verified_status,
    r.page_used,
    r.parsed_at,
    r.grant_expense_total,
    r.grant_expense_itemized_total,
    r.grant_expense_other_total,
    r.grant_reconcile_status,
    r.expense_reconcile_status,
    r.dues_amount,
    r.donation_individual,
    r.donation_corp,
    r.donation_political_org,
    r.donation_anonymous,
    r.business_income_total,
    r.loan_income_total,
    r.grant_income_total,
    r.other_income_total,
    r.ordinary_expense_total,
    r.political_expense_total
FROM core_reports r
JOIN entity_clusters ec_o ON ec_o.entity_id = r.org_entity_id;

CREATE VIEW v_public_income_lines AS
SELECT
    l.line_uid,
    l.report_uid,
    l.file_id,
    l.form_no,
    COALESCE(ec_d.unique_entity_id, '') AS donor_unique_entity_id,
    l.donor_type,
    l.category,
    l.payer_name,
    CASE WHEN l.donor_type = '個人' THEN '' ELSE COALESCE(l.office_address, '') END AS office_address,
    l.payer_prefecture,
    l.payer_occupation,
    l.occupation_category,
    l.amount,
    l.transaction_date,
    l.is_other_aggregate,
    l.source_pdf_name,
    l.org_source_pdf_name
FROM core_income_lines l
LEFT JOIN entity_clusters ec_d ON ec_d.entity_id = l.donor_entity_id;

CREATE VIEW v_public_expense_lines AS
SELECT
    l.line_uid,
    l.report_uid,
    l.file_id,
    l.form_no,
    l.expense_group,
    l.category,
    l.sub_category,
    l.purpose,
    l.payee_name,
    CASE WHEN l.recipient_type = '個人' THEN '' ELSE COALESCE(l.office_address, '') END AS office_address,
    l.payee_prefecture,
    l.recipient_type,
    COALESCE(ec_rec.unique_entity_id, '') AS recipient_org_unique_entity_id,
    COALESCE(ec_pay.unique_entity_id, '') AS payee_unique_entity_id,
    l.is_other_aggregate,
    l.amount,
    l.transaction_date,
    l.source_pdf_name,
    l.org_source_pdf_name
FROM core_expense_lines l
LEFT JOIN entity_clusters ec_rec ON ec_rec.entity_id = l.recipient_org_entity_id
LEFT JOIN entity_clusters ec_pay ON ec_pay.entity_id = l.payee_entity_id;
"""

PUBLIC_DB_TABLES_DDL = """
CREATE TABLE prefectures (
    pref_code TEXT PRIMARY KEY,
    pref_name TEXT NOT NULL,
    region TEXT NOT NULL
);

CREATE TABLE source_urls (
    source_url_id INTEGER PRIMARY KEY,
    pref_code TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'published',
    published_date TEXT,
    page_type TEXT,
    target_url TEXT NOT NULL,
    sub_url TEXT,
    notes TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE unique_entity_redirects (
    old_unique_entity_id TEXT PRIMARY KEY,
    new_unique_entity_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    merged_at TEXT NOT NULL
);

CREATE TABLE entities (
    unique_entity_id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    entity_key TEXT NOT NULL DEFAULT '',
    prefecture TEXT NOT NULL DEFAULT '',
    pref_code TEXT NOT NULL DEFAULT '00',
    occupation TEXT NOT NULL DEFAULT '',
    diet_member_id TEXT NOT NULL DEFAULT '',
    corporate_number TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE parties (
    unique_entity_id TEXT PRIMARY KEY,
    party_name TEXT UNIQUE NOT NULL,
    official_name TEXT NOT NULL DEFAULT '',
    color_hex TEXT NOT NULL DEFAULT ''
);

CREATE TABLE politicians (
    unique_entity_id TEXT PRIMARY KEY,
    diet_member_id TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    furigana TEXT NOT NULL DEFAULT '',
    office_type TEXT NOT NULL DEFAULT '',
    house TEXT NOT NULL DEFAULT '',
    constituency TEXT NOT NULL DEFAULT '',
    party TEXT NOT NULL DEFAULT '',
    pref_code TEXT NOT NULL DEFAULT '00',
    elections INTEGER,
    gender TEXT NOT NULL DEFAULT '',
    profile_url TEXT NOT NULL DEFAULT ''
);

CREATE TABLE organizations (
    unique_entity_id TEXT PRIMARY KEY,
    org_name TEXT NOT NULL,
    org_category TEXT NOT NULL DEFAULT '',
    law_clause TEXT NOT NULL DEFAULT '',
    is_fund_management_org INTEGER NOT NULL DEFAULT 0,
    is_diet_member_related_org INTEGER NOT NULL DEFAULT 0,
    representative_name TEXT DEFAULT '',
    treasurer_name TEXT DEFAULT '',
    pref_code TEXT NOT NULL DEFAULT '00',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE org_politician_links (
    org_unique_entity_id TEXT NOT NULL,
    politician_unique_entity_id TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    match_status TEXT NOT NULL DEFAULT '',
    ocr_verified TEXT NOT NULL DEFAULT '',
    source_candidate_name TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_unique_entity_id, politician_unique_entity_id, fiscal_year)
);

CREATE TABLE org_party_links (
    org_unique_entity_id TEXT NOT NULL,
    party_unique_entity_id TEXT NOT NULL,
    is_headquarters INTEGER NOT NULL DEFAULT 0,
    link_source TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0,
    matched_rule TEXT NOT NULL DEFAULT '',
    is_verified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_unique_entity_id, party_unique_entity_id)
);

CREATE TABLE reports (
    report_uid INTEGER PRIMARY KEY,
    org_unique_entity_id TEXT NOT NULL,
    fiscal_year TEXT NOT NULL,
    fiscal_year_label TEXT NOT NULL,
    carry_over_prev INTEGER NOT NULL DEFAULT 0,
    income_current_year INTEGER NOT NULL DEFAULT 0,
    total_income INTEGER NOT NULL DEFAULT 0,
    total_expense INTEGER NOT NULL DEFAULT 0,
    carry_over_next INTEGER NOT NULL DEFAULT 0,
    pdf_url TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT '',
    parse_status TEXT NOT NULL DEFAULT 'parsed',
    verified_status TEXT NOT NULL DEFAULT '',
    page_used INTEGER,
    parsed_at TEXT NOT NULL DEFAULT '',
    grant_expense_total INTEGER,
    grant_expense_itemized_total INTEGER NOT NULL DEFAULT 0,
    grant_expense_other_total INTEGER NOT NULL DEFAULT 0,
    grant_reconcile_status TEXT,
    expense_reconcile_status TEXT,
    dues_amount INTEGER,
    donation_individual INTEGER,
    donation_corp INTEGER,
    donation_political_org INTEGER,
    donation_anonymous INTEGER,
    business_income_total INTEGER,
    loan_income_total INTEGER,
    grant_income_total INTEGER,
    other_income_total INTEGER,
    ordinary_expense_total INTEGER,
    political_expense_total INTEGER
);

CREATE TABLE income_lines (
    line_uid TEXT PRIMARY KEY,
    report_uid INTEGER NOT NULL,
    file_id INTEGER,
    form_no INTEGER NOT NULL,
    donor_unique_entity_id TEXT NOT NULL DEFAULT '',
    donor_type TEXT NOT NULL,
    category TEXT NOT NULL,
    payer_name TEXT NOT NULL,
    office_address TEXT NOT NULL DEFAULT '',
    payer_prefecture TEXT NOT NULL DEFAULT '',
    payer_occupation TEXT NOT NULL DEFAULT '',
    occupation_category TEXT NOT NULL DEFAULT '',
    amount INTEGER NOT NULL,
    transaction_date TEXT NOT NULL DEFAULT '',
    is_other_aggregate INTEGER NOT NULL DEFAULT 0,
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE expense_lines (
    line_uid TEXT PRIMARY KEY,
    report_uid INTEGER NOT NULL,
    file_id INTEGER,
    form_no INTEGER NOT NULL,
    expense_group TEXT NOT NULL,
    category TEXT NOT NULL,
    sub_category TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    payee_name TEXT NOT NULL,
    office_address TEXT NOT NULL DEFAULT '',
    payee_prefecture TEXT NOT NULL DEFAULT '',
    recipient_type TEXT NOT NULL,
    recipient_org_unique_entity_id TEXT NOT NULL DEFAULT '',
    payee_unique_entity_id TEXT NOT NULL DEFAULT '',
    is_other_aggregate INTEGER NOT NULL DEFAULT 0,
    amount INTEGER NOT NULL,
    transaction_date TEXT NOT NULL DEFAULT '',
    source_pdf_name TEXT NOT NULL DEFAULT '',
    org_source_pdf_name TEXT NOT NULL DEFAULT ''
);
"""

PUBLIC_DB_INDEXES_DDL = """
CREATE INDEX idx_pub_reports_fy ON reports(fiscal_year, org_unique_entity_id);
CREATE INDEX idx_pub_income_report ON income_lines(report_uid);
CREATE INDEX idx_pub_income_donor ON income_lines(donor_unique_entity_id);
CREATE INDEX idx_pub_expense_report ON expense_lines(report_uid);
CREATE INDEX idx_pub_expense_payee ON expense_lines(payee_unique_entity_id);
CREATE INDEX idx_pub_expense_recorg ON expense_lines(recipient_org_unique_entity_id);
"""

PUBLIC_DB_DDL = PUBLIC_DB_TABLES_DDL + PUBLIC_DB_INDEXES_DDL


def ensure_core_organizations_columns(conn: sqlite3.Connection) -> int:
    """Non-destructively add MECE attribute flag columns to an existing core_organizations table."""
    existing = {str(r[1]) for r in conn.execute("PRAGMA table_info(core_organizations)").fetchall()}
    added = 0
    for col in ("is_fund_management_org", "is_diet_member_related_org"):
        if col not in existing:
            conn.execute(f"ALTER TABLE core_organizations ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            added += 1
    return added


def ensure_core_reports_columns(conn: sqlite3.Connection) -> int:
    """Non-destructively add missing breakdown columns to an existing core_reports table."""
    existing = {str(r[1]) for r in conn.execute("PRAGMA table_info(core_reports)").fetchall()}
    added = 0
    for col in CORE_REPORTS_BREAKDOWN_COLS:
        if col not in existing:
            conn.execute(f"ALTER TABLE core_reports ADD COLUMN {col} INTEGER")
            added += 1
    return added


def init_core_schema(conn: sqlite3.Connection) -> Dict[str, int]:
    """Ensure entities, clusters, Diet member SSoT, core_* tables, and latest v_public_* views exist in base.db."""
    init_entity_schema(conn, is_private=True)
    ensure_entities_allow_party(conn)
    init_cluster_schema(conn)
    init_diet_members_schema(conn)
    conn.executescript(CORE_DDL)
    ensure_core_organizations_columns(conn)
    ensure_core_reports_columns(conn)
    for vname in PUBLIC_VIEW_NAMES:
        conn.execute(f"DROP VIEW IF EXISTS {vname}")
    conn.executescript(PUBLIC_VIEWS_DDL)
    return {"views_created": len(PUBLIC_VIEW_NAMES)}
