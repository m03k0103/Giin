# -*- coding: utf-8 -*-
"""Base DB (all 22 political-funds form tables + v_base_report_summary) & 2-row CSV exporter."""

import csv
import json
import ntpath
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import unicodedata

from . import keys
from .cleansing.address import clean_address
from .cleansing.name import clean_name
from .cleansing.occupation import clean_occupation, is_address_like_occupation
from .diet_members_db import init_diet_members_schema
from .domain import PREF_NAME_TO_CODE, strip_pdf_noise
from .entity_id.registry import init_entity_schema, register_or_get_entity
from .extractor import OcrEngineProtocol, _is_non_form_attachment, _looks_like_usable_text, extract_structured_form_page
from .forms import (
    _DATE_CELL_RE,
    _match_form_by_title,
    classify_detail_page_category,
    detect_form_number,
    extract_row_amount_candidates,
)
from .io_utils import safe_replace, utc_now_iso as _utc_now
from .validator import resolve_amounts_subset_sum


PREF_CODE_TO_NAME: Dict[str, str] = {code: name for name, code in PREF_NAME_TO_CODE.items() if code != "00"}


BASE_FORM_TABLES: Tuple[str, ...] = (
    "form_01_cover",
    "form_02_summary",
    "form_03_business_income",
    "form_04_loans",
    "form_05_grant_income",
    "form_06_other_income",
    "form_07_donations",
    "form_08_donation_mediation",
    "form_09_anonymous_donations",
    "form_10_specified_parties",
    "form_11_party_payments",
    "form_12_party_mediation",
    "form_13_expense_summary",
    "form_14_ordinary_expenses",
    "form_15_political_expenses",
    "form_16_grants_detail",
    "form_17_asset_summary",
    "form_18_asset_details",
    "form_19_asset_usage",
    "form_20_oath",
    "form_1015_no_receipt",
    "form_1016_transfer_purpose",
)

FORM_NO_TO_TABLE: Dict[int, str] = {
    1: "form_01_cover",
    2: "form_02_summary",
    3: "form_03_business_income",
    4: "form_04_loans",
    5: "form_05_grant_income",
    6: "form_06_other_income",
    7: "form_07_donations",
    8: "form_08_donation_mediation",
    9: "form_09_anonymous_donations",
    10: "form_10_specified_parties",
    11: "form_11_party_payments",
    12: "form_12_party_mediation",
    13: "form_13_expense_summary",
    14: "form_14_ordinary_expenses",
    15: "form_15_political_expenses",
    16: "form_16_grants_detail",
    17: "form_17_asset_summary",
    18: "form_18_asset_details",
    19: "form_19_asset_usage",
    20: "form_20_oath",
    1015: "form_1015_no_receipt",
    1016: "form_1016_transfer_purpose",
}

ALL_BASE_EXPORT_OBJECTS: Tuple[str, ...] = (
    "base_reports",
    "pdf_files",
    "page_jobs",
    "base_diet_members",
    "base_diet_member_aliases",
    "base_diet_meta",
    "entities",
    "entity_id_aliases",
    "entity_sequences",
) + BASE_FORM_TABLES + ("v_base_report_summary",)


COLUMN_LOGICAL_NAMES: Dict[str, str] = {
    "id": "固有ID",
    "report_uid": "論理報告書ID",
    "file_id": "物理PDFファイルID",
    "job_id": "ページジョブID",
    "page_no": "ページ番号",
    "row_index": "ページ内行連番",
    "confidence": "OCR信頼度",
    "confidence_flags": "異常値警告フラグJSON",
    "raw_text": "原本認識テキスト",
    "extracted_at": "抽出日時",
    "fiscal_year": "対象会計年度",
    "fiscal_year_era": "対象年表記",
    "pref_code": "JIS都道府県コード",
    "jurisdiction_type": "届出先区分",
    "report_group_key": "分冊グルーピングキー",
    "org_name_listed": "公表一覧団体名",
    "org_entity_id": "政治団体13桁統合ID",
    "filing_type": "届出種別",
    "revision_no": "版番号",
    "is_active": "有効版フラグ",
    "published_batch_id": "公表バッチ識別子",
    "created_at": "登録日時",
    "updated_at": "最終更新日時",
    "part_no": "分冊番号",
    "total_parts": "分冊総数",
    "part_label": "分冊内訳ラベル",
    "file_path": "PDFファイルパス",
    "file_hash": "SHA-256ハッシュ",
    "total_pages": "総ページ数",
    "source_pdf_url": "公表PDF_URL",
    "registered_at": "登録日時",
    "form_no": "判定様式番号",
    "layout_variant": "レイアウト種別",
    "status": "処理状態",
    "retry_count": "再実行回数",
    "needs_review": "要目視確認フラグ",
    "error_message": "エラー詳細",
    "entity_id": "13桁統合エンティティID",
    "entity_type": "エンティティ種別",
    "canonical_name": "正規化代表名称",
    "entity_key": "名寄せ照合キー",
    "prefecture": "都道府県",
    "occupation": "職業",
    "diet_member_id": "国会議員ID",
    "corporate_number": "13桁法人番号",
    "private_address_key": "個人住所照合キー",
    "merged_into_id": "統合先ID",
    "old_entity_id": "旧エンティティID",
    "new_entity_id": "新エンティティID",
    "prefix": "IDプレフィックス",
    "next_seq": "次期採番値",
    "row_kind": "行種別",
    "org_name_raw": "政治団体の名称",
    "org_name_furigana": "ふりがな",
    "postal_code": "郵便番号",
    "office_address_raw": "主たる事務所の所在地",
    "cleaned_office_address": "正規化事務所所在地",
    "office_prefecture": "所在地都道府県",
    "representative_name_raw": "代表者の氏名",
    "treasurer_name_raw": "会計責任者の氏名",
    "org_code": "団体コード",
    "carry_over_prev_cover": "前年繰越額_表紙",
    "clerk_name_raw": "事務担当者の氏名",
    "phone_number_raw": "電話番号",
    "is_cat_party": "区分_政党",
    "is_cat_party_branch": "区分_政党の支部",
    "is_cat_fund_org": "区分_政治資金団体",
    "is_cat_law18_2": "区分_法第18条の2第1項団体",
    "is_cat_other": "区分_その他の政治団体",
    "is_cat_other_branch": "区分_その他の政治団体の支部",
    "is_area_multi_pref": "活動区域_2以上の都道府県の区域等",
    "is_area_single_pref": "活動区域_同一の都道府県の区域内",
    "is_fund_mgmt_org": "資金管理団体の指定の有無",
    "fund_mgmt_public_office": "資金管理団体_公職の種類",
    "fund_mgmt_office_status": "資金管理団体_現職候補者別",
    "fund_mgmt_notifier_name": "資金管理団体_届出者氏名",
    "fund_mgmt_period_start": "資金管理団体_指定開始年月日",
    "fund_mgmt_period_end": "資金管理団体_指定終了年月日",
    "is_diet_clause_1": "国会議員関係_1項1号",
    "is_diet_clause_2": "国会議員関係_1項2号",
    "is_diet_clause_3": "国会議員関係_1項3号",
    "is_diet_deemed": "国会議員関係_みなし団体",
    "diet_candidate_name": "公職の候補者の氏名",
    "diet_public_office": "公職の候補者_公職の種類",
    "diet_office_status": "公職の候補者_現職候補者別",
    "diet_candidates_json": "公職の候補者一覧JSON",
    "diet_special_period_start": "特例適用期間_開始",
    "diet_special_period_end": "特例適用期間_終了",
    "admin_stamps_json": "選管受付印情報JSON",
    "total_income": "収入総額",
    "carry_over_prev": "前年からの繰越額",
    "income_current_year": "本年の収入額",
    "total_expense": "支出総額",
    "carry_over_next": "翌年への繰越額",
    "dues_amount": "党費・会費金額",
    "dues_member_count": "党費・会費納入員数",
    "donation_individual": "個人からの寄附",
    "donation_specified": "うち特定寄附",
    "donation_corp": "法人その他の団体からの寄附",
    "donation_political_org": "政治団体からの寄附",
    "donation_subtotal": "寄附小計",
    "donation_mediated": "うちあっせんに係るもの",
    "donation_anonymous": "政党匿名寄附",
    "donation_total": "寄附合計",
    "donation_remarks": "収入・寄附備考",
    "business_income_total": "機関紙誌等事業収入合計",
    "specified_party_income": "特定パーティー対価収入",
    "party_over200k_income": "政治資金パーティー対価収入",
    "party_mediated_income": "パーティー対価あっせん収入",
    "loan_income_total": "借入金合計",
    "grant_income_total": "本部支部交付金収入合計",
    "other_income_total": "その他の収入合計",
    "other_income_under100k": "その他の収入_10万円未満計",
    "other_income_over100k": "その他の収入_10万円以上計",
    "ordinary_expense_total": "経常経費合計",
    "exp_personnel": "人件費",
    "exp_utility": "光熱水費",
    "exp_supplies": "備品・消耗品費",
    "exp_office": "事務所費",
    "political_expense_total": "政治活動費合計",
    "exp_org_activity": "組織活動費",
    "exp_election": "選挙関係費",
    "exp_business_total": "機関紙誌の発行その他の事業費合計",
    "exp_business_media": "機関紙誌の発行事業費",
    "exp_business_pr": "宣伝事業費",
    "exp_business_party": "政治資金パーティー開催事業費",
    "exp_business_other": "その他の事業費",
    "exp_research": "調査研究費",
    "exp_grants": "寄附・交付金",
    "exp_other": "その他の経費",
    "expense_remarks": "支出総括備考",
    "expense_grand_total": "支出合計",
    "remarks_json": "備考JSON",
    "business_type": "事業の種類",
    "amount": "金額",
    "remarks": "備考",
    "lender_name_raw": "借入先",
    "cleaned_name": "正規化氏名・名称",
    "name_entity_key": "氏名照合キー",
    "grantor_name_raw": "交付金供与本部支部名",
    "date_str": "年月日",
    "date_iso": "西暦正規化日",
    "cleaned_address": "正規化住所",
    "address_entity_key": "住所照合キー",
    "cleaned_occupation": "正規化職業",
    "summary_text": "摘要",
    "donor_category": "寄附者区分",
    "donor_name_raw": "寄附者の氏名又は名称",
    "address_raw": "住所又は所在地",
    "occupation_raw": "職業又は代表者氏名",
    "mediator_category": "あっせん者区分",
    "mediator_name_raw": "あっせん者の氏名又は名称",
    "provided_date_str": "提供年月日",
    "provided_date_iso": "提供西暦日",
    "collection_period": "集めた期間",
    "location_raw": "寄附を受けた場所",
    "party_name": "特定パーティーの名称",
    "payer_count": "対価支払者数",
    "event_date_str": "開催年月日",
    "event_date_iso": "開催西暦日",
    "venue_raw": "開催場所",
    "payer_category": "対価支払者区分",
    "payer_name_raw": "対価支払者氏名又は名称",
    "item_category": "費目区分",
    "sub_category": "補助細目区分",
    "purpose_raw": "支出の目的",
    "payee_name_raw": "支出を受けた者の氏名又は名称",
    "expense_item_raw": "支出項目",
    "recipient_name_raw": "交付金供与先本部支部名",
    "asset_code": "資産記号区分",
    "asset_category_name": "資産項目別区分",
    "has_asset": "資産有無_0無_1有",
    "asset_category": "資産区分",
    "usage_purpose": "利用の現況用途",
    "user_relationship": "使用者との関係",
    "user_purpose": "使用者ごとの用途",
    "user_area_text": "使用者ごとの使用面積",
    "user_consideration_text": "使用者ごとの対価価格",
    "attach_receipts": "添付_領収書等の写し",
    "attach_audit_opinion": "添付_監査意見書",
    "attach_political_audit_report": "添付_政治資金監査報告書",
    "attach_confirmation_doc": "添付_確認書",
    "oath_date_str": "宣誓年月日",
    "oath_date_iso": "宣誓西暦日",
    "has_treasurer_seal": "会計責任者押印有無",
    "has_representative_seal": "代表者押印有無",
    "reason_no_receipt": "領収書を徴し難かった事情",
    "expense_group": "支出大区分",
    "part_count": "登録分冊数",
    "expected_parts": "想定分冊数",
    "pending_page_count": "未完了ページ数",
    "form02_consistency_flags": "その2検算不整合フラグ",
    "form13_consistency_flags": "その13検算不整合フラグ",
    "diet_member_id": "国会議員ID",
    "furigana": "ふりがな",
    "house": "議院",
    "party": "会派",
    "gender": "性別",
    "elections": "当選回数",
    "birthdate": "生年月日",
    "birthplace": "出身地",
    "school": "出身校",
    "faculty": "学部",
    "profile_url": "公式プロフィールURL",
    "secondary_source": "二次情報源",
    "secondary_fields_json": "二次補完項目一覧JSON",
    "alias_name": "通称・別表記名",
    "meta_key": "メタキー",
    "meta_value": "メタ値",
}


_COMMON_META_COLS_DDL = """
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_uid INTEGER NOT NULL REFERENCES base_reports(report_uid) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
    job_id INTEGER NOT NULL REFERENCES page_jobs(job_id) ON DELETE CASCADE,
    page_no INTEGER NOT NULL,
    row_index INTEGER NOT NULL DEFAULT 0,
    confidence REAL DEFAULT NULL,
    confidence_flags TEXT DEFAULT NULL,
    raw_text TEXT DEFAULT NULL,
    extracted_at TEXT NOT NULL"""

_ENTITY_LINK_8_COLS_DDL = """
    cleaned_name TEXT DEFAULT NULL,
    name_entity_key TEXT DEFAULT NULL,
    cleaned_address TEXT DEFAULT NULL,
    address_entity_key TEXT DEFAULT NULL,
    postal_code TEXT DEFAULT NULL,
    prefecture TEXT DEFAULT NULL,
    cleaned_occupation TEXT DEFAULT NULL,
    entity_id TEXT DEFAULT NULL"""


def connect_base_db(db_path: str) -> sqlite3.Connection:
    """Open SQLite connection with WAL mode and foreign keys enabled."""
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_base_db_schema(conn: sqlite3.Connection) -> None:
    """Initialize all Base DB tables (including Diet member SSoT) and v_base_report_summary view."""
    init_entity_schema(conn, is_private=True)
    init_diet_members_schema(conn)

    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS base_reports (
            report_uid INTEGER PRIMARY KEY AUTOINCREMENT,
            fiscal_year TEXT NOT NULL,
            pref_code TEXT NOT NULL DEFAULT '00',
            jurisdiction_type TEXT NOT NULL DEFAULT 'national'
                CHECK (jurisdiction_type IN ('national', 'prefecture')),
            report_group_key TEXT NOT NULL UNIQUE,
            org_name_listed TEXT DEFAULT NULL,
            org_entity_id TEXT DEFAULT NULL,
            filing_type TEXT NOT NULL DEFAULT 'regular'
                CHECK (filing_type IN ('regular', 'dissolution', 'amendment')),
            revision_no INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            published_batch_id TEXT DEFAULT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_base_reports_year_pref ON base_reports(fiscal_year, pref_code);

        CREATE TABLE IF NOT EXISTS pdf_files (
            file_id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_uid INTEGER NOT NULL REFERENCES base_reports(report_uid) ON DELETE CASCADE,
            part_no INTEGER NOT NULL DEFAULT 1,
            total_parts INTEGER NOT NULL DEFAULT 1,
            part_label TEXT DEFAULT NULL,
            file_path TEXT NOT NULL UNIQUE,
            file_hash TEXT NOT NULL,
            total_pages INTEGER NOT NULL,
            source_pdf_url TEXT DEFAULT NULL,
            registered_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS page_jobs (
            job_id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL REFERENCES pdf_files(file_id) ON DELETE CASCADE,
            page_no INTEGER NOT NULL,
            form_no INTEGER DEFAULT NULL,
            layout_variant TEXT DEFAULT 'standard'
                CHECK (layout_variant IN ('standard', 'single_column', 'dual_column')),
            status TEXT NOT NULL DEFAULT 'done'
                CHECK (status IN ('pending', 'processing', 'done', 'error')),
            retry_count INTEGER NOT NULL DEFAULT 0,
            needs_review INTEGER NOT NULL DEFAULT 0,
            error_message TEXT DEFAULT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (file_id, page_no)
        );

        CREATE TABLE IF NOT EXISTS form_01_cover ({_COMMON_META_COLS_DDL},
            org_name_raw TEXT DEFAULT NULL,
            org_name_furigana TEXT DEFAULT NULL,
            postal_code TEXT DEFAULT NULL,
            office_address_raw TEXT DEFAULT NULL,
            cleaned_office_address TEXT DEFAULT NULL,
            office_prefecture TEXT DEFAULT NULL,
            representative_name_raw TEXT DEFAULT NULL,
            treasurer_name_raw TEXT DEFAULT NULL,
            fiscal_year_era TEXT DEFAULT NULL,
            fiscal_year TEXT DEFAULT NULL,
            org_code TEXT DEFAULT NULL,
            carry_over_prev_cover INTEGER DEFAULT NULL,
            clerk_name_raw TEXT DEFAULT NULL,
            phone_number_raw TEXT DEFAULT NULL,
            is_cat_party INTEGER DEFAULT NULL CHECK (is_cat_party IN (0, 1)),
            is_cat_party_branch INTEGER DEFAULT NULL CHECK (is_cat_party_branch IN (0, 1)),
            is_cat_fund_org INTEGER DEFAULT NULL CHECK (is_cat_fund_org IN (0, 1)),
            is_cat_law18_2 INTEGER DEFAULT NULL CHECK (is_cat_law18_2 IN (0, 1)),
            is_cat_other INTEGER DEFAULT NULL CHECK (is_cat_other IN (0, 1)),
            is_cat_other_branch INTEGER DEFAULT NULL CHECK (is_cat_other_branch IN (0, 1)),
            is_area_multi_pref INTEGER DEFAULT NULL CHECK (is_area_multi_pref IN (0, 1)),
            is_area_single_pref INTEGER DEFAULT NULL CHECK (is_area_single_pref IN (0, 1)),
            is_fund_mgmt_org INTEGER DEFAULT NULL CHECK (is_fund_mgmt_org IN (0, 1)),
            fund_mgmt_public_office TEXT DEFAULT NULL,
            fund_mgmt_office_status TEXT DEFAULT NULL,
            fund_mgmt_notifier_name TEXT DEFAULT NULL,
            fund_mgmt_period_start TEXT DEFAULT NULL,
            fund_mgmt_period_end TEXT DEFAULT NULL,
            is_diet_clause_1 INTEGER DEFAULT NULL CHECK (is_diet_clause_1 IN (0, 1)),
            is_diet_clause_2 INTEGER DEFAULT NULL CHECK (is_diet_clause_2 IN (0, 1)),
            is_diet_clause_3 INTEGER DEFAULT NULL CHECK (is_diet_clause_3 IN (0, 1)),
            is_diet_deemed INTEGER DEFAULT NULL CHECK (is_diet_deemed IN (0, 1)),
            diet_candidate_name TEXT DEFAULT NULL,
            diet_public_office TEXT DEFAULT NULL,
            diet_office_status TEXT DEFAULT NULL,
            diet_candidates_json TEXT DEFAULT NULL,
            diet_special_period_start TEXT DEFAULT NULL,
            diet_special_period_end TEXT DEFAULT NULL,
            admin_stamps_json TEXT DEFAULT NULL,
            org_entity_id TEXT DEFAULT NULL,
            UNIQUE (report_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_f01_job ON form_01_cover(job_id);

        CREATE TABLE IF NOT EXISTS form_02_summary ({_COMMON_META_COLS_DDL},
            layout_variant TEXT NOT NULL DEFAULT 'national'
                CHECK (layout_variant IN ('national', 'prefecture')),
            total_income INTEGER DEFAULT NULL,
            carry_over_prev INTEGER DEFAULT NULL,
            income_current_year INTEGER DEFAULT NULL,
            total_expense INTEGER DEFAULT NULL,
            carry_over_next INTEGER DEFAULT NULL,
            dues_amount INTEGER DEFAULT NULL,
            dues_member_count INTEGER DEFAULT NULL,
            donation_individual INTEGER DEFAULT NULL,
            donation_specified INTEGER DEFAULT NULL,
            donation_corp INTEGER DEFAULT NULL,
            donation_political_org INTEGER DEFAULT NULL,
            donation_subtotal INTEGER DEFAULT NULL,
            donation_mediated INTEGER DEFAULT NULL,
            donation_anonymous INTEGER DEFAULT NULL,
            donation_total INTEGER DEFAULT NULL,
            donation_remarks TEXT DEFAULT NULL,
            business_income_total INTEGER DEFAULT NULL,
            specified_party_income INTEGER DEFAULT NULL,
            party_over200k_income INTEGER DEFAULT NULL,
            party_mediated_income INTEGER DEFAULT NULL,
            loan_income_total INTEGER DEFAULT NULL,
            grant_income_total INTEGER DEFAULT NULL,
            other_income_total INTEGER DEFAULT NULL,
            other_income_under100k INTEGER DEFAULT NULL,
            other_income_over100k INTEGER DEFAULT NULL,
            ordinary_expense_total INTEGER DEFAULT NULL,
            exp_personnel INTEGER DEFAULT NULL,
            exp_utility INTEGER DEFAULT NULL,
            exp_supplies INTEGER DEFAULT NULL,
            exp_office INTEGER DEFAULT NULL,
            political_expense_total INTEGER DEFAULT NULL,
            exp_org_activity INTEGER DEFAULT NULL,
            exp_election INTEGER DEFAULT NULL,
            exp_business_total INTEGER DEFAULT NULL,
            exp_business_media INTEGER DEFAULT NULL,
            exp_business_pr INTEGER DEFAULT NULL,
            exp_business_party INTEGER DEFAULT NULL,
            exp_business_other INTEGER DEFAULT NULL,
            exp_research INTEGER DEFAULT NULL,
            exp_grants INTEGER DEFAULT NULL,
            exp_other INTEGER DEFAULT NULL,
            expense_remarks TEXT DEFAULT NULL,
            UNIQUE (report_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_f02_job ON form_02_summary(job_id);

        CREATE TABLE IF NOT EXISTS form_03_business_income ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            business_type TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f03_job ON form_03_business_income(job_id);

        CREATE TABLE IF NOT EXISTS form_04_loans ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            lender_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            cleaned_name TEXT DEFAULT NULL,
            name_entity_key TEXT DEFAULT NULL,
            entity_id TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f04_job ON form_04_loans(job_id);

        CREATE TABLE IF NOT EXISTS form_05_grant_income ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            grantor_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            office_address_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f05_job ON form_05_grant_income(job_id);

        CREATE TABLE IF NOT EXISTS form_06_other_income ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total')),
            summary_text TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f06_job ON form_06_other_income(job_id);

        CREATE TABLE IF NOT EXISTS form_07_donations ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total')),
            donor_category TEXT DEFAULT NULL,
            donor_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            occupation_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f07_job ON form_07_donations(job_id);
        CREATE INDEX IF NOT EXISTS idx_f07_report_uid ON form_07_donations(report_uid);

        CREATE TABLE IF NOT EXISTS form_08_donation_mediation ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total')),
            mediator_category TEXT DEFAULT NULL,
            mediator_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            provided_date_str TEXT DEFAULT NULL,
            provided_date_iso TEXT DEFAULT NULL,
            collection_period TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            occupation_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f08_job ON form_08_donation_mediation(job_id);

        CREATE TABLE IF NOT EXISTS form_09_anonymous_donations ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            location_raw TEXT DEFAULT NULL,
            cleaned_address TEXT DEFAULT NULL,
            prefecture TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f09_job ON form_09_anonymous_donations(job_id);
        CREATE INDEX IF NOT EXISTS idx_f09_report_uid ON form_09_anonymous_donations(report_uid);

        CREATE TABLE IF NOT EXISTS form_10_specified_parties ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            party_name TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            payer_count INTEGER DEFAULT NULL,
            event_date_str TEXT DEFAULT NULL,
            event_date_iso TEXT DEFAULT NULL,
            venue_raw TEXT DEFAULT NULL,
            cleaned_address TEXT DEFAULT NULL,
            prefecture TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f10_job ON form_10_specified_parties(job_id);

        CREATE TABLE IF NOT EXISTS form_11_party_payments ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            party_name TEXT DEFAULT NULL,
            payer_category TEXT DEFAULT NULL,
            payer_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            occupation_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f11_job ON form_11_party_payments(job_id);

        CREATE TABLE IF NOT EXISTS form_12_party_mediation ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            party_name TEXT DEFAULT NULL,
            mediator_category TEXT DEFAULT NULL,
            mediator_name_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            provided_date_str TEXT DEFAULT NULL,
            provided_date_iso TEXT DEFAULT NULL,
            collection_period TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            occupation_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f12_job ON form_12_party_mediation(job_id);

        CREATE TABLE IF NOT EXISTS form_13_expense_summary ({_COMMON_META_COLS_DDL},
            ordinary_expense_total INTEGER DEFAULT NULL,
            exp_personnel INTEGER DEFAULT NULL,
            exp_utility INTEGER DEFAULT NULL,
            exp_supplies INTEGER DEFAULT NULL,
            exp_office INTEGER DEFAULT NULL,
            political_expense_total INTEGER DEFAULT NULL,
            exp_org_activity INTEGER DEFAULT NULL,
            exp_election INTEGER DEFAULT NULL,
            exp_business_total INTEGER DEFAULT NULL,
            exp_business_media INTEGER DEFAULT NULL,
            exp_business_pr INTEGER DEFAULT NULL,
            exp_business_party INTEGER DEFAULT NULL,
            exp_business_other INTEGER DEFAULT NULL,
            exp_research INTEGER DEFAULT NULL,
            exp_grants INTEGER DEFAULT NULL,
            exp_other INTEGER DEFAULT NULL,
            expense_grand_total INTEGER DEFAULT NULL,
            remarks_json TEXT DEFAULT NULL,
            UNIQUE (report_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_f13_job ON form_13_expense_summary(job_id);

        CREATE TABLE IF NOT EXISTS form_14_ordinary_expenses ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total')),
            item_category TEXT DEFAULT NULL,
            purpose_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            payee_name_raw TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f14_job ON form_14_ordinary_expenses(job_id);

        CREATE TABLE IF NOT EXISTS form_15_political_expenses ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'other_aggregate', 'total')),
            item_category TEXT DEFAULT NULL,
            sub_category TEXT DEFAULT NULL,
            purpose_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            payee_name_raw TEXT DEFAULT NULL,
            address_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f15_job ON form_15_political_expenses(job_id);

        CREATE TABLE IF NOT EXISTS form_16_grants_detail ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            expense_item_raw TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            recipient_name_raw TEXT DEFAULT NULL,
            office_address_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL,
            {_ENTITY_LINK_8_COLS_DDL}
        );
        CREATE INDEX IF NOT EXISTS idx_f16_job ON form_16_grants_detail(job_id);

        CREATE TABLE IF NOT EXISTS form_17_asset_summary ({_COMMON_META_COLS_DDL},
            asset_code TEXT NOT NULL CHECK (asset_code IN ('ア','イ','ウ','エ','オ','カ','キ','ク','ケ','コ','サ','シ')),
            asset_category_name TEXT DEFAULT NULL,
            has_asset INTEGER DEFAULT NULL CHECK (has_asset IN (0, 1)),
            remarks TEXT DEFAULT NULL,
            UNIQUE (report_uid, asset_code)
        );
        CREATE INDEX IF NOT EXISTS idx_f17_job ON form_17_asset_summary(job_id);

        CREATE TABLE IF NOT EXISTS form_18_asset_details ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            asset_category TEXT DEFAULT NULL,
            summary_text TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f18_job ON form_18_asset_details(job_id);

        CREATE TABLE IF NOT EXISTS form_19_asset_usage ({_COMMON_META_COLS_DDL},
            asset_category TEXT DEFAULT NULL,
            summary_text TEXT DEFAULT NULL,
            usage_purpose TEXT DEFAULT NULL,
            user_relationship TEXT DEFAULT NULL,
            user_purpose TEXT DEFAULT NULL,
            user_area_text TEXT DEFAULT NULL,
            user_consideration_text TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f19_job ON form_19_asset_usage(job_id);

        CREATE TABLE IF NOT EXISTS form_20_oath ({_COMMON_META_COLS_DDL},
            attach_receipts INTEGER DEFAULT NULL CHECK (attach_receipts IN (0, 1)),
            attach_audit_opinion INTEGER DEFAULT NULL CHECK (attach_audit_opinion IN (0, 1)),
            attach_political_audit_report INTEGER DEFAULT NULL CHECK (attach_political_audit_report IN (0, 1)),
            attach_confirmation_doc INTEGER DEFAULT NULL CHECK (attach_confirmation_doc IN (0, 1)),
            oath_date_str TEXT DEFAULT NULL,
            oath_date_iso TEXT DEFAULT NULL,
            org_name_raw TEXT DEFAULT NULL,
            treasurer_name_raw TEXT DEFAULT NULL,
            has_treasurer_seal INTEGER DEFAULT NULL CHECK (has_treasurer_seal IN (0, 1)),
            representative_name_raw TEXT DEFAULT NULL,
            has_representative_seal INTEGER DEFAULT NULL CHECK (has_representative_seal IN (0, 1)),
            UNIQUE (report_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_f20_job ON form_20_oath(job_id);

        CREATE TABLE IF NOT EXISTS form_1015_no_receipt ({_COMMON_META_COLS_DDL},
            row_kind TEXT NOT NULL DEFAULT 'detail' CHECK (row_kind IN ('detail', 'page_subtotal', 'total')),
            item_category TEXT DEFAULT NULL,
            summary_text TEXT DEFAULT NULL,
            amount INTEGER DEFAULT NULL,
            date_str TEXT DEFAULT NULL,
            date_iso TEXT DEFAULT NULL,
            reason_no_receipt TEXT DEFAULT NULL,
            org_name_raw TEXT DEFAULT NULL,
            treasurer_name_raw TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f1015_job ON form_1015_no_receipt(job_id);

        CREATE TABLE IF NOT EXISTS form_1016_transfer_purpose ({_COMMON_META_COLS_DDL},
            expense_group TEXT DEFAULT NULL,
            item_category TEXT DEFAULT NULL,
            summary_text TEXT DEFAULT NULL,
            org_name_raw TEXT DEFAULT NULL,
            remarks TEXT DEFAULT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_f1016_job ON form_1016_transfer_purpose(job_id);

        DROP VIEW IF EXISTS v_base_report_summary;
        CREATE VIEW IF NOT EXISTS v_base_report_summary AS
        SELECT
            r.report_uid,
            r.jurisdiction_type,
            r.pref_code,
            r.fiscal_year,
            r.filing_type,
            r.revision_no,
            r.is_active,
            r.org_name_listed,
            COALESCE(NULLIF(f1.org_entity_id, ''), r.org_entity_id) AS org_entity_id,
            f1.org_name_raw,
            f1.is_cat_party,
            f1.is_cat_party_branch,
            f1.is_cat_fund_org,
            f1.is_cat_law18_2,
            f1.is_cat_other,
            f1.is_cat_other_branch,
            f1.is_area_multi_pref,
            f1.is_area_single_pref,
            f1.is_fund_mgmt_org,
            f1.is_diet_clause_1,
            f1.is_diet_clause_2,
            f1.is_diet_clause_3,
            f1.is_diet_deemed,
            f1.representative_name_raw,
            f1.treasurer_name_raw,
            (SELECT COUNT(*) FROM pdf_files pf WHERE pf.report_uid = r.report_uid) AS part_count,
            (SELECT COALESCE(MAX(pf.total_parts), 1) FROM pdf_files pf WHERE pf.report_uid = r.report_uid) AS expected_parts,
            (
                SELECT COUNT(*)
                FROM page_jobs pj
                JOIN pdf_files pf ON pf.file_id = pj.file_id
                WHERE pf.report_uid = r.report_uid AND pj.status != 'done'
            ) AS pending_page_count,
            COALESCE(f2.carry_over_prev, f1.carry_over_prev_cover) AS carry_over_prev,
            f2.income_current_year,
            f2.total_income,
            COALESCE(f13.expense_grand_total, f2.total_expense) AS total_expense,
            f2.carry_over_next,
            COALESCE(f13.ordinary_expense_total, f2.ordinary_expense_total) AS ordinary_expense_total,
            COALESCE(f13.exp_personnel, f2.exp_personnel) AS exp_personnel,
            COALESCE(f13.exp_utility, f2.exp_utility) AS exp_utility,
            COALESCE(f13.exp_supplies, f2.exp_supplies) AS exp_supplies,
            COALESCE(f13.exp_office, f2.exp_office) AS exp_office,
            COALESCE(f13.political_expense_total, f2.political_expense_total) AS political_expense_total,
            COALESCE(f13.exp_org_activity, f2.exp_org_activity) AS exp_org_activity,
            COALESCE(f13.exp_election, f2.exp_election) AS exp_election,
            COALESCE(f13.exp_business_total, f2.exp_business_total) AS exp_business_total,
            COALESCE(f13.exp_business_media, f2.exp_business_media) AS exp_business_media,
            COALESCE(f13.exp_business_pr, f2.exp_business_pr) AS exp_business_pr,
            COALESCE(f13.exp_business_party, f2.exp_business_party) AS exp_business_party,
            COALESCE(f13.exp_business_other, f2.exp_business_other) AS exp_business_other,
            COALESCE(f13.exp_research, f2.exp_research) AS exp_research,
            COALESCE(f13.exp_grants, f2.exp_grants) AS exp_grants,
            COALESCE(f13.exp_other, f2.exp_other) AS exp_other,
            f2.confidence_flags AS form02_consistency_flags,
            f13.confidence_flags AS form13_consistency_flags
        FROM base_reports r
        LEFT JOIN form_01_cover f1 ON f1.report_uid = r.report_uid
        LEFT JOIN form_02_summary f2 ON f2.report_uid = r.report_uid
        LEFT JOIN form_13_expense_summary f13 ON f13.report_uid = r.report_uid;
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pdf_files_report_uid ON pdf_files(report_uid)")
    dup_pdf_row = conn.execute(
        """
        SELECT 1 FROM pdf_files
        WHERE COALESCE(file_hash, '') <> ''
        GROUP BY report_uid, file_hash
        HAVING COUNT(*) > 1
        LIMIT 1
        """
    ).fetchone()
    if not dup_pdf_row:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_pdf_files_report_hash_unique
            ON pdf_files(report_uid, file_hash)
            WHERE COALESCE(file_hash, '') <> ''
            """
        )
    for tbl in BASE_FORM_TABLES:
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{tbl}_report_uid ON {tbl}(report_uid)")

    conn.commit()


def _clean_val(val: Any) -> Any:
    """Return None when empty/undetected, while preserving numeric 0 cleanly."""
    if val is None:
        return None
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return val
    s = str(val).strip()
    return s if s else None


def _parse_era_to_iso(date_str: Optional[str]) -> Optional[str]:
    if not date_str:
        return None
    s = unicodedata.normalize("NFKC", str(date_str)).strip()
    m = re.match(r"R\s*(\d{1,2})/(\d{1,2})/(\d{1,2})", s)
    if m:
        yr = 2018 + int(m.group(1))
        return f"{yr:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"S\s*(\d{1,2})/(\d{1,2})/(\d{1,2})", s)
    if m:
        yr = 1925 + int(m.group(1))
        return f"{yr:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"H\s*(\d{1,2})/(\d{1,2})/(\d{1,2})", s)
    if m:
        yr = 1988 + int(m.group(1))
        return f"{yr:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"令和\s*(\d{1,2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
    if m:
        yr = 2018 + int(m.group(1))
        return f"{yr:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def _strip_pdf_part_annotations(org_part: str) -> str:
    s = unicodedata.normalize("NFKC", org_part or "").strip()
    s = re.sub(r"__\d+$", "", s).strip()
    s = re.sub(r"〔.*?〕", "", s).strip()
    s = re.sub(r"【[^】]*訂正[^】]*】", "", s).strip()
    s = strip_pdf_noise(s)
    return s


_SOUMU_INDEX_META_CACHE: Optional[Dict[str, Dict[str, Any]]] = None


def _get_soumu_index_meta_by_filename() -> Dict[str, Dict[str, Any]]:
    """Lazily load Reports/{2025,2024}/index_meta.json (fallback seijishikin_reports/*/index_meta.json)."""
    global _SOUMU_INDEX_META_CACHE
    if _SOUMU_INDEX_META_CACHE is not None:
        return _SOUMU_INDEX_META_CACHE
    mapping: Dict[str, Dict[str, Any]] = {}
    repo_root = Path(__file__).resolve().parent.parent
    candidate_paths: List[Path] = []
    for sub in ("Reports", "seijishikin_reports"):
        base = repo_root / sub
        if base.exists():
            candidate_paths.extend(sorted(base.glob("*/index_meta.json")))
    for meta_path in candidate_paths:
        try:
            obj = json.loads(meta_path.read_text(encoding="utf-8"))
            release_id = str(obj.get("release_id") or meta_path.parent.name)
            year_prefix = "2024" if "SS2025" in release_id or meta_path.parent.name == "2024" else "2025"
            for entry in obj.get("entries") or []:
                fname = str(entry.get("pdf_filename") or "").strip()
                if not fname:
                    continue
                item = dict(entry)
                item.setdefault("release_id", release_id)
                mapping.setdefault(fname, item)
                org_raw = str(entry.get("org_name") or "").strip()
                if org_raw:
                    mapping.setdefault(f"{year_prefix}_総務省_{org_raw}.pdf", item)
                    org_clean = re.sub(
                        r"[\s\u3000]*[\(（]\s*略字にて表記しています\s*[\)）]\s*$",
                        "",
                        strip_pdf_noise(org_raw),
                    ).strip()
                    if org_clean and org_clean != org_raw:
                        mapping.setdefault(f"{year_prefix}_総務省_{org_clean}.pdf", item)
        except Exception:
            continue
    _SOUMU_INDEX_META_CACHE = mapping
    return mapping


_DOWNLOAD_LIST_URL_CACHE: Optional[Dict[str, str]] = None


def _get_download_list_url_by_filename(reports_dir: Optional[Path] = None) -> Dict[str, str]:
    """Lazily load Reports/*_download_list.csv keyed by filename / basename(save_path) -> download URL."""
    global _DOWNLOAD_LIST_URL_CACHE
    use_cache = reports_dir is None
    if use_cache and _DOWNLOAD_LIST_URL_CACHE is not None:
        return _DOWNLOAD_LIST_URL_CACHE

    target_dir = reports_dir if reports_dir is not None else (Path(__file__).resolve().parent.parent / "Reports")
    mapping: Dict[str, str] = {}
    if target_dir.exists():
        for csv_path in sorted(target_dir.glob("*_download_list.csv")):
            try:
                with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        url = str(row.get("ダウンロードURL") or "").strip()
                        if not url.startswith(("http://", "https://")):
                            continue
                        saved_name = str(row.get("保存ファイル名") or "").strip()
                        if saved_name:
                            mapping.setdefault(saved_name, url)
                        saved_path = str(row.get("保存先パス") or "").strip()
                        if saved_path:
                            base_name = ntpath.basename(saved_path)
                            if base_name:
                                mapping.setdefault(base_name, url)
            except Exception:
                continue

    if use_cache:
        _DOWNLOAD_LIST_URL_CACHE = mapping
    return mapping


def lookup_download_list_url(file_name: str, reports_dir: Optional[Path] = None) -> str:
    """Resolve an official HTTP(S) PDF URL from Reports/*_download_list.csv by filename."""
    raw = str(file_name or "").strip()
    if not raw:
        return ""
    mapping = _get_download_list_url_by_filename(reports_dir=reports_dir)
    base = ntpath.basename(raw)
    if base in mapping:
        return mapping[base]
    p = Path(base)
    clean_stem = re.sub(r"__\d+$", "", p.stem)
    stripped = f"{clean_stem}{p.suffix}"
    if stripped in mapping:
        return mapping[stripped]
    return ""


def _parse_pdf_metadata(
    file_name: str,
    sibling_stems: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Infer fiscal_year, jurisdiction_type, pref_code, org_name_listed, part_no/total_parts."""
    raw_name = Path(file_name).name
    raw_stem = re.sub(r"__\d+$", "", Path(file_name).stem)
    norm = unicodedata.normalize("NFKC", raw_stem)
    fiscal_year = "R7"
    jurisdiction_type = "national"
    pref_code = "00"
    org_part = raw_stem
    has_org_in_filename = False
    extra_meta: Dict[str, Any] = {}

    soumu_entry = _get_soumu_index_meta_by_filename().get(f"{raw_stem}{Path(raw_name).suffix}")
    is_soumu_numeric = bool(re.match(r"^\d{6}_\d{4}$", raw_stem))
    if soumu_entry is not None:
        has_org_in_filename = True
        rel_id = str(soumu_entry.get("release_id") or "")
        fiscal_year = "R6" if "SS2025" in rel_id else "R7"
        org_part = strip_pdf_noise(str(soumu_entry.get("org_name") or raw_stem))
        extra_meta = {
            "source_url": soumu_entry.get("source_url"),
            "index_candidate_name": soumu_entry.get("index_candidate_name"),
            "index_office_type": soumu_entry.get("office_type"),
            "index_org_category": soumu_entry.get("org_category"),
        }
    else:
        dl_url = lookup_download_list_url(raw_name)
        if dl_url:
            extra_meta["source_url"] = dl_url

    m_name = None if soumu_entry is not None else re.match(r"^(\d{4}|令和\d+年)_([^_]+)_(.+)$", raw_stem)
    if m_name:
        has_org_in_filename = True
        yr_tok, authority_tok, org_part = m_name.group(1), m_name.group(2), m_name.group(3)
        yr_norm = unicodedata.normalize("NFKC", yr_tok)
        auth_norm = unicodedata.normalize("NFKC", authority_tok)
        try:
            fiscal_year = keys.fiscal_year_code(yr_norm)
        except ValueError:
            fiscal_year = yr_norm
        if auth_norm in PREF_NAME_TO_CODE:
            pref_code = PREF_NAME_TO_CODE[auth_norm]
            jurisdiction_type = "national" if pref_code == "00" else "prefecture"
        else:
            for pname, pcode in PREF_NAME_TO_CODE.items():
                if pname in auth_norm:
                    pref_code = pcode
                    jurisdiction_type = "national" if pcode == "00" else "prefecture"
                    break

    # Clean part annotations & PDF size suffixes while preserving original non-ASCII variants where present
    org_part_clean = strip_pdf_noise(re.sub(r"【[^】]*訂正[^】]*】", "", re.sub(r"〔.*?〕", "", org_part)).strip())
    part_no = 1
    total_parts = 1
    part_label: Optional[str] = None

    m_slash = None if is_soumu_numeric else re.search(r"[（(]\s*([0-9０-９]{1,2})\s*[/／]\s*([0-9０-９]{1,2})\s*[）)]", org_part_clean)
    m_sono_part = None if is_soumu_numeric else re.search(r"[（(]\s*(?:その|分冊|分割|第)\s*([0-9０-９]{1,2})\s*(?:分冊)?\s*[）)]", org_part_clean)
    if m_slash:
        part_no = int(unicodedata.normalize("NFKC", m_slash.group(1)))
        total_parts = int(unicodedata.normalize("NFKC", m_slash.group(2)))
        part_label = f"{part_no}/{total_parts}"
        org_part_clean = (org_part_clean[: m_slash.start()] + org_part_clean[m_slash.end() :]).strip()
    elif m_sono_part:
        part_no = int(unicodedata.normalize("NFKC", m_sono_part.group(1)))
        part_label = f"part{part_no}"
        org_part_clean = (org_part_clean[: m_sono_part.start()] + org_part_clean[m_sono_part.end() :]).strip()
    elif sibling_stems and not is_soumu_numeric:
        m_tail = re.match(r"^(.+?)[_\-]([0-9０-９]{1,2})$", org_part_clean)
        if m_tail:
            cand_prefix = m_tail.group(1)
            cand_num = int(unicodedata.normalize("NFKC", m_tail.group(2)))
            if 1 <= cand_num <= 20:
                norm_siblings = set()
                for sib in sibling_stems:
                    s_clean = _strip_pdf_part_annotations(re.sub(r"^(?:\d{4}|令和\d+年)_[^_]+_", "", unicodedata.normalize("NFKC", sib)))
                    m_sib = re.match(r"^(.+?)[_\-](\d{1,2})$", s_clean)
                    if m_sib and unicodedata.normalize("NFKC", m_sib.group(1)) == unicodedata.normalize("NFKC", cand_prefix) and int(m_sib.group(2)) != cand_num:
                        norm_siblings.add(int(m_sib.group(2)))
                if norm_siblings:
                    part_no = cand_num
                    total_parts = max(norm_siblings | {cand_num})
                    part_label = f"{part_no}/{total_parts}"
                    org_part_clean = cand_prefix.strip()

    org_clean = strip_pdf_noise(org_part_clean)
    org_clean = re.sub(r"[（(]\s*(?:その[0-9０-９]+|PDF[:：].*?)\s*[）)]", "", org_clean).strip()
    org_clean = re.sub(r"[\s　]+", " ", org_clean).strip()
    org_key = re.sub(r"[\s　]+", "", unicodedata.normalize("NFKC", org_clean))
    group_key = f"{fiscal_year}|{pref_code}|{org_key}|regular|0"
    res = {
        "fiscal_year": fiscal_year,
        "pref_code": pref_code,
        "jurisdiction_type": jurisdiction_type,
        "org_name_listed": org_clean or raw_stem,
        "has_org_in_filename": has_org_in_filename,
        "report_group_key": group_key,
        "part_no": part_no,
        "total_parts": total_parts,
        "part_label": part_label,
    }
    res.update(extra_meta)
    return res


def _form_to_ordinal(form_no: Optional[int]) -> Optional[int]:
    if form_no is None:
        return None
    if 1 <= form_no <= 20:
        return form_no
    if form_no == 1015:
        return 21
    if form_no == 1016:
        return 22
    return None


def _ordinal_to_form(ordinal: Optional[int]) -> Optional[int]:
    if ordinal is None:
        return None
    if ordinal == 0:
        return 0
    if 1 <= ordinal <= 20:
        return ordinal
    if ordinal == 21:
        return 1015
    if ordinal == 22:
        return 1016
    return None


def resolve_report_page_forms(pages_info: Sequence[Dict[str, Any]]) -> List[Optional[int]]:
    """Resolve form numbers across all pages (and multi-part files) of one logical report.

    Enforces:
      - First page of part 1 is always form 1 (その1).
      - No page after (part 1, page 1) can overwrite form_01_cover (その1).
      - Confirmed forms follow monotonic non-decreasing order その1..その20 (-> 15/16号様式),
        with OCR digit recovery (e.g. 7 -> 17 after 15) and forward propagation for continuation pages.
      - Verified non-form attachments receive 0 (excluded from unclassified NULL counts).
    """
    n = len(pages_info)
    if n == 0:
        return []

    resolved: List[Optional[int]] = [None] * n
    candidates: List[Optional[Tuple[int, int]]] = [None] * n  # (ordinal, weight)
    has_rows_list: List[bool] = [bool(p.get("has_rows")) for p in pages_info]
    is_attach_list: List[bool] = [bool(p.get("is_attachment")) for p in pages_info]
    raw_hints: List[str] = [
        re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(p.get("raw_text_hint") or "")))
        for p in pages_info
    ]

    for i, p in enumerate(pages_info):
        part_no = int(p.get("part_no") or 1)
        page_no = int(p.get("page_no") or 1)
        is_first_cover = (i == 0 and part_no == 1 and page_no == 1)
        if is_first_cover:
            resolved[i] = 1
            continue

        det_fn = p.get("detected_form_no")
        row_fn = p.get("row_form_no")
        hint = raw_hints[i]
        if is_attach_list[i]:
            if (
                det_fn in (20, 1015, 1016)
                or row_fn in (20, 1015, 1016)
                or any(k in hint for k in ("宣誓書", "真実に相違ありません", "政治資金規正法に従", "領収書等を徴し", "潮収書等を", "支出の目的書"))
            ):
                is_attach_list[i] = False
            else:
                resolved[i] = 0
                continue

        # Reject erroneous その1 detections on subsequent pages / subsequent parts, and detect duplicate attached report parts
        if part_no >= 2 and page_no == 1 and "収支報告書" in hint and "政治団体の区分" in hint:
            resolved[i] = 0
            is_attach_list[i] = True
            continue
        has_second_cover = (
            page_no >= 5
            and "収支報告書" in hint
            and "政治団体の区分" in hint
            and ("政治団体の名称" in hint or "資金管理団体の指定" in hint)
            and any((candidates[k] is not None and candidates[k][0] >= 13) for k in range(i))
        )
        if has_second_cover:
            # Entire trailing duplicate/amended sub-report attached in one PDF -> mark remaining pages non-form attachment
            for k in range(i, n):
                resolved[k] = 0
                is_attach_list[k] = True
                candidates[k] = None
            break
        # Address-redacted supplement sheets (e.g. 'その7 1.個人 | 1 | 東京都...----') must not become form_15 rows
        if ("その7" in hint or "寄附の内訳" in hint) and "---" in hint and hint.count("-") >= 15:
            resolved[i] = 0
            is_attach_list[i] = True
            continue
        if det_fn == 1:
            det_fn = 17 if ("資産等の有無" in hint or "資産等の総括" in hint) else None
        if row_fn == 1:
            row_fn = 17 if ("資産等の有無" in hint or "資産等の総括" in hint) else None

        chosen_fn = det_fn if det_fn is not None else row_fn
        weight = 2 if det_fn is not None else 1
        # Prevent genuine その7 pages from being swallowed as その14/その15 continuation pages
        if chosen_fn in (14, 15, None) and (
            ("寄附者の区分" in hint and "寄附の内訳" in hint)
            or ("その他の寄附" in hint and ("1.個人" in hint or "2.法人" in hint or "3.政治団体" in hint))
        ):
            chosen_fn = 7
            weight = 2
        # Guard against その16 false promotion on その15 continuation pages lacking grant/branch wording
        if chosen_fn == 16:
            if "政治活動費の内訳" in hint:
                chosen_fn = 15
            elif hint and not any(k in hint for k in ("交付金", "本部", "供与", "16号")):
                has_later_15_or_16 = any(
                    pages_info[k].get("detected_form_no") in (15, 16)
                    for k in range(i + 1, n)
                )
                if has_later_15_or_16 or (i > 0 and any(k in raw_hints[i - 1] for k in ("政治活動費", "その他の支出"))):
                    chosen_fn = None
        ord_val = _form_to_ordinal(chosen_fn)
        if ord_val == 1:
            ord_val = None
        if ord_val is not None:
            if ord_val == 20 and ("宣誓書" in hint or det_fn == 20):
                weight += 1
            candidates[i] = (ord_val, weight)

    # Digit recovery: after >=10, single-digit misread d (e.g. 7 for 17) is promoted to 10+d ONLY if monotonic (>= last_ord)
    last_ord = 1
    for i in range(n):
        if resolved[i] is not None:
            if resolved[i] >= 1:
                last_ord = resolved[i]
            continue
        cand = candidates[i]
        if cand is None:
            continue
        ord_val, wt = cand
        if last_ord >= 10 and 2 <= ord_val <= 9 and ord_val < last_ord and last_ord <= (10 + ord_val) <= 20:
            promoted = 10 + ord_val
            candidates[i] = (promoted, wt)
            ord_val = promoted
        if ord_val >= last_ord:
            last_ord = ord_val

    # Longest Non-Decreasing Subsequence (DP) over i > 0 valid candidates (2..22)
    valid_indices = [i for i in range(1, n) if resolved[i] is None and candidates[i] is not None]
    if valid_indices:
        m = len(valid_indices)
        dp = [candidates[idx][1] for idx in valid_indices]
        prev_idx = [-1] * m
        for a in range(m):
            ia = valid_indices[a]
            oa, wa = candidates[ia]  # type: ignore[misc]
            for b in range(a):
                ib = valid_indices[b]
                ob, _wb = candidates[ib]  # type: ignore[misc]
                if ob <= oa and dp[b] + wa >= dp[a]:
                    # Keep only the first occurrence of singleton summary/oath forms unless contiguous
                    if oa in (2, 13, 20) and ob == oa and ia != ib + 1:
                        continue
                    dp[a] = dp[b] + wa
                    prev_idx[a] = b
        best_pos = max(range(m), key=lambda k: (dp[k], k))
        kept_indices = set()
        cur = best_pos
        while cur != -1:
            kept_indices.add(valid_indices[cur])
            cur = prev_idx[cur]
        for idx in kept_indices:
            resolved[idx] = candidates[idx][0]  # type: ignore[index]

    # Precompute next confirmed ordinal (>=1) for gap-filling & continuation propagation
    next_ord_arr: List[int] = [22] * n
    cur_next = 22
    for i in range(n - 1, -1, -1):
        next_ord_arr[i] = cur_next
        if resolved[i] is not None and resolved[i] >= 1:
            cur_next = resolved[i]

    prev_ord = 1
    repeatable_detail = set(range(3, 13)) | {14, 15, 16, 18, 19, 21, 22}
    for i in range(1, n):
        rv = resolved[i]
        if rv is not None:
            if rv >= 1:
                prev_ord = rv
            continue
        if is_attach_list[i]:
            resolved[i] = 0
            continue
        p = pages_info[i]
        part_no = int(p.get("part_no") or 1)
        page_no = int(p.get("page_no") or 1)
        nxt = next_ord_arr[i]

        if part_no == 1 and page_no == 2 and (has_rows_list[i] or "収支" in raw_hints[i] or "繰越" in raw_hints[i]) and nxt >= 2:
            resolved[i] = 2
            prev_ord = 2
        elif prev_ord == nxt and 2 <= prev_ord <= 22:
            resolved[i] = prev_ord
        elif has_rows_list[i] and prev_ord in repeatable_detail and prev_ord <= nxt:
            resolved[i] = prev_ord

    # Classify trailing blank/note/attachment sheets after その17 / その20 as 0 (non-form) rather than NULL
    cur_ord_tail = 1
    for i in range(1, n):
        rv = resolved[i]
        if rv is not None:
            if rv >= 1:
                cur_ord_tail = rv
            continue
        if (not has_rows_list[i]) or cur_ord_tail >= 17:
            resolved[i] = 0

    return [_ordinal_to_form(v) for v in resolved]


def _infer_form_no_from_section(section_type: Optional[str]) -> Optional[int]:
    if not section_type:
        return None
    s = unicodedata.normalize("NFKC", str(section_type))
    if "15号様式" in s:
        return 1015
    if "16号様式" in s:
        return 1016
    m = re.search(r"その(\d+)", s)
    if m:
        return int(m.group(1))
    return None


def _classify_row_kind(row: Dict[str, Any], allowed: Sequence[str] = ("detail", "page_subtotal", "other_aggregate", "total")) -> str:
    explicit = row.get("row_kind")
    if explicit in allowed:
        return str(explicit)
    txt = unicodedata.normalize("NFKC", " ".join(
        str(row.get(k) or "") for k in ("item_name", "payer_or_payee", "remarks", "raw_text")
    ))
    comp = re.sub(r"[\s\|｜]+", "", txt)
    if (
        any(k in comp for k in ("この頁の小計", "この頁計", "この小計", "この計", "頁の小計", "(小計)", "小言十"))
        or comp in ("小計", "このいな")
        or (comp.startswith(("この頁", "の頁")) and any(k in comp for k in ("ハ計", "ハ詳", "小筆", "小量", "い計", "頁の一", "小言", "この")))
    ):
        return "page_subtotal" if "page_subtotal" in allowed else "detail"
    if any(k in comp for k in ("その他の寄附", "の他の寄附", "そ他寄附", "その他寄附", "その他の支出", "の他の支出", "そ他支出", "その他支出", "1件10万円未満", "1件5万円未満")) and not row.get("date_str"):
        return "other_aggregate" if "other_aggregate" in allowed else "detail"
    if ("合計" in comp or "総計" in comp or "△計" in comp or "合合計" in comp or "計合計" in comp) and not row.get("date_str") and any(
        k in str(row.get("item_name") or row.get("payer_or_payee") or "") for k in ("合計", "総計", "計", "合")
    ):
        return "total" if "total" in allowed else "detail"
    return "detail"


def _copy_entities_to_base(batch_conn: sqlite3.Connection, base_conn: sqlite3.Connection) -> None:
    existing_tables = {
        r[0] for r in batch_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "entities" in existing_tables:
        for r in batch_conn.execute("SELECT * FROM entities").fetchall():
            d = dict(r)
            base_conn.execute(
                """
                INSERT OR REPLACE INTO entities(
                    entity_id, entity_type, canonical_name, entity_key,
                    prefecture, pref_code, occupation, diet_member_id,
                    corporate_number, private_address_key, status, merged_into_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    d.get("entity_id"), d.get("entity_type"), d.get("canonical_name"), d.get("entity_key") or "",
                    d.get("prefecture") or "", d.get("pref_code") or "00", d.get("occupation") or "",
                    d.get("diet_member_id") or "", d.get("corporate_number") or "",
                    d.get("private_address_key") or "", d.get("status", "active"),
                    d.get("merged_into_id") or "", d.get("created_at", _utc_now()), d.get("updated_at", _utc_now()),
                ),
            )
    if "entity_id_aliases" in existing_tables:
        for r in batch_conn.execute("SELECT old_entity_id, new_entity_id, reason, merged_at FROM entity_id_aliases").fetchall():
            base_conn.execute(
                "INSERT OR REPLACE INTO entity_id_aliases(old_entity_id, new_entity_id, reason, merged_at) VALUES (?, ?, ?, ?)",
                (r[0], r[1], r[2] or "", r[3]),
            )
    if "entity_sequences" in existing_tables:
        for r in batch_conn.execute("SELECT prefix, next_seq FROM entity_sequences").fetchall():
            base_conn.execute(
                "UPDATE entity_sequences SET next_seq = MAX(next_seq, ?) WHERE prefix = ?",
                (int(r[1]), r[0]),
            )


def _insert_cover_row(
    base_conn: sqlite3.Connection,
    report_uid: int,
    file_id: int,
    job_id: int,
    page_no: int,
    data: Dict[str, Any],
    now: str,
) -> None:
    raw_addr = _clean_val(data.get("office_address_raw"))
    clean_addr = _clean_val(data.get("cleaned_office_address"))
    pref = _clean_val(data.get("office_prefecture"))
    if raw_addr and not pref:
        for pname in PREF_NAME_TO_CODE:
            if pname != "総務省" and str(raw_addr).startswith(pname):
                pref = pname
                break
    if raw_addr and not clean_addr:
        clean_addr = raw_addr

    base_conn.execute(
        """
        INSERT OR REPLACE INTO form_01_cover(
            report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags, raw_text, extracted_at,
            org_name_raw, org_name_furigana, postal_code, office_address_raw,
            cleaned_office_address, office_prefecture,
            representative_name_raw, treasurer_name_raw, fiscal_year_era, fiscal_year, org_code,
            carry_over_prev_cover, clerk_name_raw, phone_number_raw,
            is_cat_party, is_cat_party_branch, is_cat_fund_org, is_cat_law18_2, is_cat_other, is_cat_other_branch,
            is_area_multi_pref, is_area_single_pref, is_fund_mgmt_org,
            fund_mgmt_public_office, fund_mgmt_office_status, fund_mgmt_notifier_name,
            fund_mgmt_period_start, fund_mgmt_period_end,
            is_diet_clause_1, is_diet_clause_2, is_diet_clause_3, is_diet_deemed,
            diet_candidate_name, diet_public_office, diet_office_status, diet_candidates_json,
            diet_special_period_start, diet_special_period_end, admin_stamps_json, org_entity_id
        ) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report_uid, file_id, job_id, page_no,
            _clean_val(data.get("confidence")), None, _clean_val(data.get("raw_text")), now,
            _clean_val(data.get("org_name_raw")),
            _clean_val(data.get("org_name_furigana")),
            _clean_val(data.get("postal_code")),
            raw_addr,
            clean_addr,
            pref,
            _clean_val(data.get("representative_name_raw")),
            _clean_val(data.get("treasurer_name_raw")),
            _clean_val(data.get("fiscal_year_era")),
            _clean_val(data.get("fiscal_year")),
            _clean_val(data.get("org_code")),
            _clean_val(data.get("carry_over_prev_cover")),
            _clean_val(data.get("clerk_name_raw")),
            _clean_val(data.get("phone_number_raw")),
            _clean_val(data.get("is_cat_party")),
            _clean_val(data.get("is_cat_party_branch")),
            _clean_val(data.get("is_cat_fund_org")),
            _clean_val(data.get("is_cat_law18_2")),
            _clean_val(data.get("is_cat_other")),
            _clean_val(data.get("is_cat_other_branch")),
            _clean_val(data.get("is_area_multi_pref")),
            _clean_val(data.get("is_area_single_pref")),
            _clean_val(data.get("is_fund_mgmt_org")),
            _clean_val(data.get("fund_mgmt_public_office")),
            _clean_val(data.get("fund_mgmt_office_status")),
            _clean_val(data.get("fund_mgmt_notifier_name")),
            _clean_val(data.get("fund_mgmt_period_start")),
            _clean_val(data.get("fund_mgmt_period_end")),
            _clean_val(data.get("is_diet_clause_1")),
            _clean_val(data.get("is_diet_clause_2")),
            _clean_val(data.get("is_diet_clause_3")),
            _clean_val(data.get("is_diet_deemed")),
            _clean_val(data.get("diet_candidate_name")),
            _clean_val(data.get("diet_public_office")),
            _clean_val(data.get("diet_office_status")),
            _clean_val(data.get("diet_candidates_json")),
            _clean_val(data.get("diet_special_period_start")),
            _clean_val(data.get("diet_special_period_end")),
            _clean_val(data.get("admin_stamps_json")),
            _clean_val(data.get("org_entity_id")),
        ),
    )


def validate_form02_consistency(data: Dict[str, Any]) -> List[str]:
    """Verify cross-field accounting identities in form_02_summary and return mismatch flags."""
    flags: List[str] = []
    prev_co = _clean_val(data.get("carry_over_prev"))
    cur_inc = _clean_val(data.get("income_current_year"))
    tot_inc = _clean_val(data.get("total_income"))
    tot_exp = _clean_val(data.get("total_expense"))
    next_co = _clean_val(data.get("carry_over_next"))

    if prev_co is not None and cur_inc is not None and tot_inc is not None:
        if prev_co + cur_inc != tot_inc:
            flags.append(f"SUMMARY_INCOME_MISMATCH:calc={prev_co + cur_inc},total={tot_inc},diff={prev_co + cur_inc - tot_inc}")

    if tot_inc is not None and tot_exp is not None and next_co is not None:
        if tot_inc - tot_exp != next_co:
            flags.append(f"SUMMARY_CARRYOVER_MISMATCH:calc={tot_inc - tot_exp},next={next_co},diff={tot_inc - tot_exp - next_co}")

    d_ind = _clean_val(data.get("donation_individual"))
    d_spec = _clean_val(data.get("donation_specified"))
    d_corp = _clean_val(data.get("donation_corp"))
    d_pol = _clean_val(data.get("donation_political_org"))
    d_sub = _clean_val(data.get("donation_subtotal"))
    d_anon = _clean_val(data.get("donation_anonymous"))
    d_tot = _clean_val(data.get("donation_total"))

    if d_sub is not None and any(v is not None for v in (d_ind, d_corp, d_pol)):
        calc_sub = (d_ind or 0) + (d_corp or 0) + (d_pol or 0)
        if calc_sub != d_sub:
            flags.append(f"DONATION_SUBTOTAL_MISMATCH:calc={calc_sub},sub={d_sub},diff={calc_sub - d_sub}")

    if d_sub is not None and d_tot is not None:
        calc_tot = d_sub + (d_anon or 0)
        if calc_tot != d_tot:
            flags.append(f"DONATION_TOTAL_MISMATCH:calc={calc_tot},total={d_tot},diff={calc_tot - d_tot}")

    if d_spec is not None and d_ind is not None and d_spec > d_ind:
        flags.append(f"DONATION_SPECIFIED_EXCEEDS_IND:spec={d_spec},ind={d_ind}")

    for mz in data.get("_multi_zero_flags") or []:
        if mz not in flags:
            flags.append(mz)

    return flags


def validate_form13_consistency(data: Dict[str, Any]) -> List[str]:
    """Verify cross-field accounting identities in form_13_expense_summary and return mismatch flags."""
    flags: List[str] = []
    ord_tot = _clean_val(data.get("ordinary_expense_total"))
    ord_parts = [_clean_val(data.get(c)) for c in ("exp_personnel", "exp_utility", "exp_supplies", "exp_office")]
    if ord_tot is not None and any(v is not None for v in ord_parts):
        calc_ord = sum(v or 0 for v in ord_parts)
        if calc_ord != ord_tot:
            flags.append(f"ORDINARY_EXPENSE_SUM_MISMATCH:calc={calc_ord},total={ord_tot},diff={calc_ord - ord_tot}")

    pol_tot = _clean_val(data.get("political_expense_total"))
    pol_parts = [
        _clean_val(data.get(c))
        for c in ("exp_org_activity", "exp_election", "exp_business_total", "exp_research", "exp_grants", "exp_other")
    ]
    if pol_tot is not None and any(v is not None for v in pol_parts):
        calc_pol = sum(v or 0 for v in pol_parts)
        if calc_pol != pol_tot:
            flags.append(f"POLITICAL_EXPENSE_SUM_MISMATCH:calc={calc_pol},total={pol_tot},diff={calc_pol - pol_tot}")

    grand_tot = _clean_val(data.get("expense_grand_total"))
    if ord_tot is not None and pol_tot is not None and grand_tot is not None:
        calc_grand = ord_tot + pol_tot
        if calc_grand != grand_tot:
            flags.append(f"EXPENSE_GRAND_TOTAL_MISMATCH:calc={calc_grand},total={grand_tot},diff={calc_grand - grand_tot}")

    for mz in data.get("_multi_zero_flags") or []:
        if mz not in flags:
            flags.append(mz)

    return flags


def _insert_summary2_row(
    base_conn: sqlite3.Connection,
    report_uid: int,
    file_id: int,
    job_id: int,
    page_no: int,
    layout_variant: str,
    data: Dict[str, Any],
    now: str,
) -> List[str]:
    cols = (
        "total_income", "carry_over_prev", "income_current_year", "total_expense", "carry_over_next",
        "dues_amount", "dues_member_count",
        "donation_individual", "donation_specified", "donation_corp", "donation_political_org",
        "donation_subtotal", "donation_mediated", "donation_anonymous", "donation_total", "donation_remarks",
        "business_income_total", "specified_party_income", "party_over200k_income", "party_mediated_income",
        "loan_income_total", "grant_income_total",
        "other_income_total", "other_income_under100k", "other_income_over100k",
        "ordinary_expense_total", "exp_personnel", "exp_utility", "exp_supplies", "exp_office",
        "political_expense_total", "exp_org_activity", "exp_election",
        "exp_business_total", "exp_business_media", "exp_business_pr", "exp_business_party", "exp_business_other",
        "exp_research", "exp_grants", "exp_other", "expense_remarks",
    )
    flags = validate_form02_consistency(data)
    cflags = json.dumps(flags, ensure_ascii=False) if flags else None
    vals = [_clean_val(data.get(c)) for c in cols]
    placeholders = ", ".join(["?"] * (9 + len(cols)))
    col_sql = ", ".join(cols)
    base_conn.execute(
        f"""
        INSERT OR REPLACE INTO form_02_summary(
            report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags, raw_text, extracted_at,
            layout_variant, {col_sql}
        ) VALUES ({placeholders}, ?)
        """,
        [report_uid, file_id, job_id, page_no, 0, _clean_val(data.get("confidence")), cflags, _clean_val(data.get("raw_text")), now, layout_variant] + vals,
    )
    return flags


def _insert_expense_summary13_row(
    base_conn: sqlite3.Connection,
    report_uid: int,
    file_id: int,
    job_id: int,
    page_no: int,
    data: Dict[str, Any],
    now: str,
) -> List[str]:
    cols = (
        "ordinary_expense_total", "exp_personnel", "exp_utility", "exp_supplies", "exp_office",
        "political_expense_total", "exp_org_activity", "exp_election",
        "exp_business_total", "exp_business_media", "exp_business_pr", "exp_business_party", "exp_business_other",
        "exp_research", "exp_grants", "exp_other", "expense_grand_total", "remarks_json",
    )
    flags = validate_form13_consistency(data)
    cflags = json.dumps(flags, ensure_ascii=False) if flags else None
    vals = [_clean_val(data.get(c)) for c in cols]
    placeholders = ", ".join(["?"] * (9 + len(cols)))
    col_sql = ", ".join(cols)
    base_conn.execute(
        f"""
        INSERT OR REPLACE INTO form_13_expense_summary(
            report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags, raw_text, extracted_at,
            {col_sql}
        ) VALUES ({placeholders})
        """,
        [report_uid, file_id, job_id, page_no, 0, _clean_val(data.get("confidence")), cflags, _clean_val(data.get("raw_text")), now] + vals,
    )
    return flags


_FORM07_VALID_CATS = ("個人", "法人その他の団体", "政治団体")


def _normalize_form07_donor_category(raw: Optional[str]) -> Optional[str]:
    """Normalize form_07/11/12 donor or payer category strictly to one of the 3 statutory categories or None."""
    if raw is None:
        return None
    s = unicodedata.normalize("NFKC", str(raw)).strip()
    if not s or "|" in s or len(s) > 25:
        return None
    sc = re.sub(r"\s+", "", s)
    sc = re.sub(r"^(?:\d+[.．、\)]?|\([ア-ウa-cA-C1-3]\))", "", sc)
    if sc.endswith("からの寄附"):
        sc = sc[: -len("からの寄附")]
    if sc == "個人":
        return "個人"
    if sc in ("法人その他の団体", "法人・その他の団体", "法人", "法人等"):
        return "法人その他の団体"
    if sc == "政治団体":
        return "政治団体"
    return None


def _is_party_header_leaked_name(raw_name: Optional[str]) -> bool:
    """Return True if a form_11/form_12 payer/mediator name is a leaked section header."""
    if not raw_name:
        return False
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(raw_name)))
    return any(k in s for k in ("パーティーの対", "政治資金パーティーの", "対価に係る収入", "行番号", "支払者の氏名"))


def _resolve_statutory_category_from_row(
    raw_candidates: Sequence[Optional[str]],
    row_kind: Optional[str],
    eid: Optional[str],
) -> Tuple[Optional[str], bool]:
    """Return (normalized_category, is_nonstatutory_garbage).

    If any raw candidate is non-empty and none normalize to the 3 statutory categories,
    marks is_nonstatutory_garbage=True so leaked expenditure rows are neutralized.
    """
    has_nonempty_raw = False
    for raw_c in raw_candidates:
        if raw_c is None:
            continue
        s = str(raw_c).strip()
        if not s:
            continue
        has_nonempty_raw = True
        norm = _normalize_form07_donor_category(s)
        if norm is not None:
            return norm, False
    if has_nonempty_raw:
        return None, True
    if row_kind == "detail" and eid:
        eid_s = str(eid).strip()
        if eid_s.startswith("D"):
            return "政治団体", False
        if eid_s.startswith(("P", "M")):
            return "個人", False
        if eid_s.startswith("U") or eid_s.isdigit():
            return "法人その他の団体", False
    return None, False


def _is_form07_impossible_amount(
    donor_category: Optional[str],
    row_kind: Optional[str],
    amount: Optional[int],
) -> Optional[str]:
    """Return a reason code when a form_07 row amount is physically/legally impossible (OCR date/box concat)."""
    if amount is None or row_kind not in ("detail", "other_aggregate"):
        return None
    v = int(amount)
    if v >= 1_000_000_000:
        return "single_row_ge_1B_yen"
    if donor_category == "個人" and row_kind == "detail" and v > 20_000_000:
        return "individual_detail_gt_20M_limit"
    return None


def _insert_detail_row(
    base_conn: sqlite3.Connection,
    form_no: int,
    report_uid: int,
    file_id: int,
    job_id: int,
    page_no: int,
    row_index: int,
    r: Dict[str, Any],
    now: str,
    page_category: Optional[str] = None,
    hint_prefecture: str = "",
    address_resolver: Optional[Any] = None,
) -> None:
    conf = _clean_val(r.get("confidence"))
    cflags = _clean_val(r.get("confidence_flags"))
    raw_t = _clean_val(r.get("raw_text"))
    amt = _clean_val(r.get("amount"))
    if amt is None and raw_t:
        from .forms import is_suspicious_multi_zero_cells
        raw_parts = [p.strip() for p in str(raw_t).split("|")]
        if is_suspicious_multi_zero_cells(raw_parts):
            try:
                cur_flags = json.loads(cflags) if cflags else []
                if not isinstance(cur_flags, list):
                    cur_flags = [str(cur_flags)]
            except Exception:
                cur_flags = []
            if "SUSPICIOUS_MULTI_ZERO_AMOUNT" not in cur_flags:
                cur_flags.append("SUSPICIOUS_MULTI_ZERO_AMOUNT")
            cflags = json.dumps(cur_flags, ensure_ascii=False)
    item = _clean_val(r.get("item_name"))
    dstr = _clean_val(r.get("date_str"))
    diso = _parse_era_to_iso(dstr)
    payer = _clean_val(r.get("payer_or_payee"))
    addr = _clean_val(r.get("address"))
    occ = _clean_val(r.get("occupation"))
    rem = _clean_val(r.get("remarks"))
    cname = _clean_val(r.get("cleaned_payer_or_payee") or r.get("cleaned_name"))
    nkey = _clean_val(r.get("payer_entity_key") or r.get("name_entity_key"))
    caddr = _clean_val(r.get("cleaned_address"))
    akey = _clean_val(r.get("address_entity_key"))
    pcode = _clean_val(r.get("postal_code"))
    pref = _clean_val(r.get("prefecture"))
    if form_no not in (3, 6) and not pref and (caddr or addr):
        raw_addr_src = str(caddr or addr).strip()
        for pname in PREF_CODE_TO_NAME.values():
            if raw_addr_src.startswith(pname):
                pref = pname
                break
        if not pref:
            resolved_pref = str(
                clean_address(raw_addr_src, resolver=address_resolver, hint_prefecture=hint_prefecture).extra.get("prefecture") or ""
            ).strip()
            if resolved_pref:
                pref = resolved_pref
    cocc = _clean_val(r.get("cleaned_occupation"))
    eid = _clean_val(r.get("entity_id"))
    meta = [report_uid, file_id, job_id, page_no, row_index, conf, cflags, raw_t, now]
    el8 = [cname, nkey, caddr, akey, pcode, pref, cocc, eid]

    if form_no in (3, 4, 6) and amt is None:
        lbl_check = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(item or payer or "")))
        if (
            not lbl_check
            or lbl_check in ("行番号", "種類", "摘要", "金額", "借入先", "事業の種類", "(3)", "(4)", "(6)", "(6)その他の収入")
            or bool(re.fullmatch(r"\(\d+\)[^0-9]*", lbl_check) and len(lbl_check) <= 20)
        ):
            return

    if form_no == 3:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_03_business_income(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,business_type,amount,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item, amt, rem],
        )
    elif form_no == 4:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_04_loans(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,lender_name_raw,amount,remarks,cleaned_name,name_entity_key,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, payer, amt, rem, cname, nkey, eid],
        )
    elif form_no == 5:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_05_grant_income(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,grantor_name_raw,amount,date_str,date_iso,office_address_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, payer, amt, dstr, diso, addr, rem] + el8,
        )
    elif form_no == 6:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "other_aggregate", "total"))
        base_conn.execute(
            "INSERT INTO form_06_other_income(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,summary_text,amount,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item or payer, amt, rem],
        )
    elif form_no == 7:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "other_aggregate", "total"))
        cat7 = (
            _normalize_form07_donor_category(_clean_val(r.get("donor_category")))
            or _normalize_form07_donor_category(item)
            or _normalize_form07_donor_category(_clean_val(page_category))
        )
        if not cat7 and rk == "detail" and eid:
            eid_s = str(eid)
            if eid_s.startswith("D"):
                cat7 = "政治団体"
            elif eid_s.startswith(("P", "M")):
                cat7 = "個人"
            elif eid_s.startswith("U") or eid_s.isdigit():
                cat7 = "法人その他の団体"
        cflags7 = cflags
        if rk == "detail" and raw_t:
            rec_split = _extract_split_amount_date_from_raw(raw_t, amt, cat7, cflags7, existing_date_str=dstr)
            if rec_split is not None:
                true_amt, rec_dstr, rec_diso, old_lbl = rec_split
                amt = true_amt
                if not dstr:
                    dstr = rec_dstr
                if not diso:
                    diso = rec_diso
                cflags7 = _append_flag(cflags7, f"RECOVERED_SPLIT_AMOUNT_DATE:{old_lbl}->{true_amt}")
        outlier_reason = _is_form07_impossible_amount(cat7, rk, amt)
        if outlier_reason is not None:
            cflags7 = _append_flag(cflags7, f"OUTLIER_IMPOSSIBLE_AMOUNT_REJECTED:{int(amt)}")
            amt = None
        meta7 = [report_uid, file_id, job_id, page_no, row_index, conf, cflags7, raw_t, now]
        base_conn.execute(
            "INSERT INTO form_07_donations(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,donor_category,donor_name_raw,amount,date_str,date_iso,address_raw,occupation_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta7 + [rk, cat7, payer, amt, dstr, diso, addr, occ, rem] + el8,
        )
    elif form_no == 8:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "other_aggregate", "total"))
        cat8 = item or _clean_val(page_category)
        base_conn.execute(
            "INSERT INTO form_08_donation_mediation(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,mediator_category,mediator_name_raw,amount,provided_date_str,provided_date_iso,collection_period,address_raw,occupation_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, cat8, payer, amt, dstr, diso, None, addr, occ, rem] + el8,
        )
    elif form_no == 9:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_09_anonymous_donations(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,location_raw,cleaned_address,prefecture,amount,date_str,date_iso,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, addr or payer, caddr, pref, amt, dstr, diso, rem],
        )
    elif form_no == 10:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_10_specified_parties(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,party_name,amount,payer_count,event_date_str,event_date_iso,venue_raw,cleaned_address,prefecture,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item or payer, amt, None, dstr, diso, addr, caddr, pref, rem],
        )
    elif form_no == 11:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        cat11, bad_cat11 = _resolve_statutory_category_from_row(
            (_clean_val(r.get("donor_category")), item, _clean_val(page_category)), rk, eid
        )
        amt11, cflags11, _ = _apply_party_row_guards(cat11, bad_cat11, payer, rk, amt, cflags)
        meta11 = [report_uid, file_id, job_id, page_no, row_index, conf, cflags11, raw_t, now]
        base_conn.execute(
            "INSERT INTO form_11_party_payments(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,party_name,payer_category,payer_name_raw,amount,date_str,date_iso,address_raw,occupation_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta11 + [rk, None, cat11, payer, amt11, dstr, diso, addr, occ, rem] + el8,
        )
    elif form_no == 12:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        cat12, bad_cat12 = _resolve_statutory_category_from_row(
            (_clean_val(r.get("donor_category")), item, _clean_val(page_category)), rk, eid
        )
        amt12, cflags12, _ = _apply_party_row_guards(cat12, bad_cat12, payer, rk, amt, cflags)
        meta12 = [report_uid, file_id, job_id, page_no, row_index, conf, cflags12, raw_t, now]
        base_conn.execute(
            "INSERT INTO form_12_party_mediation(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,party_name,mediator_category,mediator_name_raw,amount,provided_date_str,provided_date_iso,collection_period,address_raw,occupation_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta12 + [rk, None, cat12, payer, amt12, dstr, diso, None, addr, occ, rem] + el8,
        )
    elif form_no == 14:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "other_aggregate", "total"))
        cat14 = _clean_val(r.get("item_category")) or _clean_val(page_category)
        base_conn.execute(
            "INSERT INTO form_14_ordinary_expenses(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,item_category,purpose_raw,amount,date_str,date_iso,payee_name_raw,address_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, cat14, item, amt, dstr, diso, payer, addr, rem] + el8,
        )
    elif form_no == 15:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "other_aggregate", "total"))
        pcat15 = str(_clean_val(page_category) or "")
        if "|" in pcat15:
            cat15, sub15 = pcat15.split("|", 1)
        else:
            cat15 = _clean_val(r.get("item_category")) or (pcat15 or None)
            sub15 = _clean_val(r.get("sub_category")) or (pcat15 or None)
        base_conn.execute(
            "INSERT INTO form_15_political_expenses(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,item_category,sub_category,purpose_raw,amount,date_str,date_iso,payee_name_raw,address_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, cat15, sub15, item, amt, dstr, diso, payer, addr, rem] + el8,
        )
    elif form_no == 16:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_16_grants_detail(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,expense_item_raw,amount,date_str,date_iso,recipient_name_raw,office_address_raw,remarks,cleaned_name,name_entity_key,cleaned_address,address_entity_key,postal_code,prefecture,cleaned_occupation,entity_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item, amt, dstr, diso, payer, addr, rem] + el8,
        )
    elif form_no == 18:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_18_asset_details(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,asset_category,summary_text,amount,date_str,date_iso,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item, payer, amt, dstr, diso, rem],
        )
    elif form_no == 19:
        base_conn.execute(
            "INSERT INTO form_19_asset_usage(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,asset_category,summary_text,usage_purpose,user_relationship,user_purpose,user_area_text,user_consideration_text) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [item, payer, rem, None, None, None, None],
        )
    elif form_no == 1015:
        rk = _classify_row_kind(r, ("detail", "page_subtotal", "total"))
        base_conn.execute(
            "INSERT INTO form_1015_no_receipt(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,row_kind,item_category,summary_text,amount,date_str,date_iso,reason_no_receipt,org_name_raw,treasurer_name_raw) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [rk, item, payer, amt, dstr, diso, rem, None, None],
        )
    elif form_no == 1016:
        base_conn.execute(
            "INSERT INTO form_1016_transfer_purpose(report_uid,file_id,job_id,page_no,row_index,confidence,confidence_flags,raw_text,extracted_at,expense_group,item_category,summary_text,org_name_raw,remarks) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            meta + [None, item, payer or raw_t, None, rem],
        )


def _append_flag(flags_json: Optional[str], flag_name: str) -> str:
    try:
        arr = json.loads(flags_json) if flags_json else []
        if not isinstance(arr, list):
            arr = [str(arr)]
    except Exception:
        arr = []
    if flag_name not in arr:
        arr.append(flag_name)
    return json.dumps(arr, ensure_ascii=False)


def _strip_flags_by_prefix(flags_json: Optional[str], prefixes: Sequence[str]) -> Optional[str]:
    try:
        arr = json.loads(flags_json) if flags_json else []
        if not isinstance(arr, list):
            arr = [str(arr)]
    except Exception:
        arr = []
    kept = [str(x) for x in arr if not any(str(x).startswith(p) for p in prefixes)]
    return json.dumps(kept, ensure_ascii=False) if kept else None


def _detail_row_candidates_from_raw(row: sqlite3.Row, max_val: Optional[int] = None) -> List[int]:
    """Re-derive ordered unique candidate amounts for cross-form subset-sum reconciliation."""
    cands: List[int] = []
    cur_amt = row["amount"]
    if cur_amt is not None and (max_val is None or int(cur_amt) <= max_val):
        cands.append(int(cur_amt))
    raw_t = row["raw_text"] or ""
    rk = row["row_kind"] or "detail"
    parts = [p.strip() for p in str(raw_t).split(" | ") if p.strip()]

    amt_slice: List[str] = []
    if rk == "other_aggregate":
        seen_kw = False
        for p in parts:
            pc = re.sub(r"\s+", "", unicodedata.normalize("NFKC", p))
            if not seen_kw:
                if any(k in pc for k in ("寄附", "支出", "その他", "の他", "未満")):
                    seen_kw = True
                continue
            if any(nf in pc for nf in ("(注", "（注", "1万円", "5万円", "10万円", "記載", "最後の頁")):
                break
            amt_slice.append(p)
    else:
        for p in parts:
            md = _DATE_CELL_RE.search(p)
            if md:
                prefix = p[: md.start()].strip()
                rem_len = len(re.sub(r"\s+", "", prefix + p[md.end() :]))
                if rem_len <= 12 or not any(_DATE_CELL_RE.search(q) and q != p for q in parts):
                    if prefix and re.search(r"\d", prefix):
                        amt_slice.append(prefix)
                    break
            amt_slice.append(p)
        if len(amt_slice) >= 2:
            # Skip leading index/label tokens when no date split trimmed the head
            while len(amt_slice) >= 2 and (re.fullmatch(r"\d{1,3}\.?", amt_slice[0]) or not re.search(r"[\d]", amt_slice[0])):
                amt_slice = amt_slice[1:]

    if amt_slice:
        for trim_mode in (False, True):
            for cv in extract_row_amount_candidates(amt_slice, allow_zero=(rk == "other_aggregate"), include_summary_trims=trim_mode):
                if (max_val is None or cv <= max_val) and cv not in cands:
                    cands.append(cv)
        if rk == "other_aggregate":
            amt_raw = " ".join(amt_slice).strip()
            if not re.search(r"[,，円千百万]", amt_raw):
                if 0 not in cands:
                    cands.append(0)
    if not cands and cur_amt is not None:
        cands.append(int(cur_amt))
    return cands


def _dedup_superseded_duplicate_pages(
    t_conn: sqlite3.Connection,
    table_name: str,
    report_uid: int,
    target_total: Optional[int],
) -> bool:
    """Suppress an earlier duplicate page (re-submitted corrected sheet) when removing it matches target_total."""
    if target_total is None or target_total <= 0:
        return False
    rows = t_conn.execute(
        f"SELECT id, page_no, row_kind, date_str, amount, confidence_flags FROM {table_name} "
        "WHERE report_uid = ? AND row_kind IN ('detail', 'other_aggregate') ORDER BY page_no, row_index, id",
        (report_uid,),
    ).fetchall()
    if not rows:
        return False
    total_cur = sum(int(r["amount"] or 0) for r in rows)
    if total_cur <= target_total:
        return False

    by_page: Dict[int, List[sqlite3.Row]] = {}
    for r in rows:
        by_page.setdefault(int(r["page_no"]), []).append(r)
    pages = sorted(by_page.keys())
    if len(pages) < 2:
        return False

    def _sig(rlist: List[sqlite3.Row]) -> Tuple[Tuple[str, str, int], ...]:
        return tuple((str(x["row_kind"]), str(x["date_str"] or ""), int(x["amount"] or 0)) for x in rlist)

    superseded_pages: List[int] = []
    removed_sum = 0
    for idx_e, p_early in enumerate(pages):
        r_early = by_page[p_early]
        if len(r_early) < 2:
            continue
        p_sum = sum(int(x["amount"] or 0) for x in r_early)
        if p_sum <= 0:
            continue
        sig_e = _sig(r_early)
        if any(_sig(by_page[p_late]) == sig_e for p_late in pages[idx_e + 1 :]):
            superseded_pages.append(p_early)
            removed_sum += p_sum
            if total_cur - removed_sum == target_total:
                break

    if not superseded_pages or total_cur - removed_sum != target_total:
        return False

    for p_dup in superseded_pages:
        for r in by_page[p_dup]:
            new_flags = _append_flag(r["confidence_flags"], "SUPERSEDED_DUPLICATE_PAGE")
            t_conn.execute(
                f"UPDATE {table_name} SET row_kind = 'total', confidence_flags = ? WHERE id = ?",
                (new_flags, int(r["id"])),
            )
    return True


_DONATION_FLAG_PREFIXES = (
    "DONATION_SUBTOTAL_MISMATCH",
    "DONATION_TOTAL_MISMATCH",
    "DONATION_SPECIFIED_EXCEEDS_IND",
    "CROSS_FORM_DONATION_MISMATCH",
    "CROSS_FORM_DONATION_IND_MISMATCH",
    "CROSS_FORM_DONATION_CORP_MISMATCH",
    "CROSS_FORM_DONATION_POL_MISMATCH",
    "SUMMARY_INCOME_MISMATCH",
    "SUMMARY_CARRYOVER_MISMATCH",
)


def _replace_prefixed_flags(
    flags_json: Optional[str],
    replace_prefixes: Tuple[str, ...],
    new_flags: Sequence[str],
) -> Optional[str]:
    """Replace flags matching replace_prefixes with new_flags while preserving unrelated audit flags."""
    try:
        arr = json.loads(flags_json) if flags_json else []
        if not isinstance(arr, list):
            arr = [str(arr)]
    except Exception:
        arr = []
    kept = [
        f for f in arr
        if not any(str(f).startswith(p) for p in replace_prefixes)
    ]
    for nf in new_flags:
        if nf not in kept:
            kept.append(nf)
    return json.dumps(kept, ensure_ascii=False) if kept else None


def _load_s7_totals_by_category(t_conn: sqlite3.Connection, report_uid: int) -> Dict[str, Dict[str, int]]:
    """Aggregate active form_07_donations amounts (detail / other_aggregate / total) by donor_category."""
    res: Dict[str, Dict[str, int]] = {
        cat: {"detail": 0, "other": 0, "total": 0}
        for cat in _FORM07_VALID_CATS
    }
    rows = t_conn.execute(
        """
        SELECT donor_category, row_kind, COALESCE(SUM(COALESCE(amount, 0)), 0) AS s
        FROM form_07_donations
        WHERE report_uid = ?
          AND row_kind IN ('detail', 'other_aggregate')
          AND donor_category IN ('個人', '法人その他の団体', '政治団体')
        GROUP BY donor_category, row_kind
        """,
        (report_uid,),
    ).fetchall()
    for r in rows:
        cat = r["donor_category"]
        amt = int(r["s"] or 0)
        if r["row_kind"] == "detail":
            res[cat]["detail"] += amt
        else:
            res[cat]["other"] += amt
        res[cat]["total"] = res[cat]["detail"] + res[cat]["other"]
    return res


def evaluate_donation_5checks(f2: Dict[str, Any], s7_by_cat: Dict[str, Dict[str, int]]) -> Dict[str, Any]:
    """Evaluate the 5 donation consistency checks across その2 (form_02_summary) and その7 (form_07_donations)."""
    di = _clean_val(f2.get("donation_individual"))
    dc = _clean_val(f2.get("donation_corp"))
    dp = _clean_val(f2.get("donation_political_org"))
    ds = _clean_val(f2.get("donation_subtotal"))
    da = _clean_val(f2.get("donation_anonymous"))
    dt = _clean_val(f2.get("donation_total"))

    di0 = int(di) if di is not None else 0
    dc0 = int(dc) if dc is not None else 0
    dp0 = int(dp) if dp is not None else 0
    ds0 = int(ds) if ds is not None else 0
    da0 = int(da) if da is not None else 0
    dt0 = int(dt) if dt is not None else 0

    s7_ind = int(s7_by_cat.get("個人", {}).get("total", 0))
    s7_corp = int(s7_by_cat.get("法人その他の団体", {}).get("total", 0))
    s7_pol = int(s7_by_cat.get("政治団体", {}).get("total", 0))
    s7_all = s7_ind + s7_corp + s7_pol

    all_c1_none = all(v is None for v in (di, dc, dp, ds))
    all_c2_none = all(v is None for v in (ds, da, dt))

    diff1 = 0 if all_c1_none else (di0 + dc0 + dp0) - ds0
    diff2 = 0 if all_c2_none else (ds0 + da0) - dt0
    diff3 = di0 - s7_ind
    diff4 = dc0 - s7_corp
    diff5 = dp0 - s7_pol

    ok1 = diff1 == 0
    ok2 = diff2 == 0
    ok3 = diff3 == 0
    ok4 = diff4 == 0
    ok5 = diff5 == 0
    all_ok = ok1 and ok2 and ok3 and ok4 and ok5
    max_abs_diff = max(abs(diff1), abs(diff2), abs(diff3), abs(diff4), abs(diff5))

    if all_ok:
        triage_class = "OK"
    elif (s7_all > 0 and (s7_all == ds0 or s7_all == dt0)) or (s7_all == 0 and ds0 == 0 and dt0 == 0):
        triage_class = "T1_s2_only_noise_fixable"
    elif (ds is None or dt is None) and (di0 + dc0 + dp0 == s7_all):
        triage_class = "T2_s2_null_subtotal_or_total"
    elif ok1 and ok2:
        triage_class = "T3_s2_internal_ok_s7_diff"
    else:
        triage_class = "T4_both_s2_and_s7_ng"

    return {
        "ok1": ok1,
        "ok2": ok2,
        "ok3": ok3,
        "ok4": ok4,
        "ok5": ok5,
        "all_ok": all_ok,
        "diff1": diff1,
        "diff2": diff2,
        "diff3": diff3,
        "diff4": diff4,
        "diff5": diff5,
        "max_abs_diff": max_abs_diff,
        "triage_class": triage_class,
        "di0": di0,
        "dc0": dc0,
        "dp0": dp0,
        "ds0": ds0,
        "da0": da0,
        "dt0": dt0,
        "s7_ind": s7_ind,
        "s7_corp": s7_corp,
        "s7_pol": s7_pol,
        "s7_all": s7_all,
    }


def sanitize_form07_impossible_amounts(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Null out physically/legally impossible OCR amounts in form_07_donations and flag for review."""
    rows = t_conn.execute(
        """
        SELECT id, job_id, donor_category, row_kind, amount, confidence_flags
        FROM form_07_donations
        WHERE report_uid = ?
          AND row_kind IN ('detail', 'other_aggregate')
          AND amount IS NOT NULL
          AND (amount >= 1000000000 OR (donor_category = '個人' AND row_kind = 'detail' AND amount > 20000000))
        """,
        (report_uid,),
    ).fetchall()
    actions: List[Dict[str, Any]] = []
    for r in rows:
        old_amt = int(r["amount"])
        reason = _is_form07_impossible_amount(r["donor_category"], r["row_kind"], old_amt) or "impossible_amount"
        new_flags = _append_flag(r["confidence_flags"], f"OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:{old_amt}")
        t_conn.execute(
            "UPDATE form_07_donations SET amount = NULL, confidence_flags = ? WHERE id = ?",
            (new_flags, int(r["id"])),
        )
        if r["job_id"] is not None:
            t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(r["job_id"]),))
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_07_donations",
            "column_name": "amount(outlier_cleared)",
            "old_value": old_amt,
            "new_value": None,
            "reason": reason,
        })
    return actions


def cleanup_form07_nonstandard_categories(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Normalize or clear non-statutory donor_category values in form_07_donations."""
    rows = t_conn.execute(
        """
        SELECT id, donor_category, confidence_flags
        FROM form_07_donations
        WHERE report_uid = ?
          AND donor_category IS NOT NULL
          AND donor_category NOT IN ('個人', '法人その他の団体', '政治団体')
        """,
        (report_uid,),
    ).fetchall()
    actions: List[Dict[str, Any]] = []
    for r in rows:
        old_cat = str(r["donor_category"])
        norm_cat = _normalize_form07_donor_category(old_cat)
        if norm_cat is not None:
            t_conn.execute(
                "UPDATE form_07_donations SET donor_category = ? WHERE id = ?",
                (norm_cat, int(r["id"])),
            )
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_07_donations",
                "column_name": "donor_category(normalized)",
                "old_value": old_cat,
                "new_value": norm_cat,
                "reason": "nonstandard_category_normalized",
            })
        else:
            new_flags = _append_flag(r["confidence_flags"], f"NONSTANDARD_CATEGORY_CLEARED:{old_cat}")
            t_conn.execute(
                "UPDATE form_07_donations SET donor_category = NULL, confidence_flags = ? WHERE id = ?",
                (new_flags, int(r["id"])),
            )
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_07_donations",
                "column_name": "donor_category(garbage_cleared)",
                "old_value": old_cat,
                "new_value": None,
                "reason": "nonstandard_category_cleared",
            })
    return actions


_SPLIT_AMT_DATE_YMD_RE = re.compile(
    r"((?:\|\s*[\d,\s]{1,12}\s*){1,10})\|\s*(?:R\s*)?([67])\s*\|\s*(1\s*[0-2]|0?\s*[1-9])\s*\|\s*(3\s*[01]|[12]\s*\d|0?\s*[1-9])\s*\|"
)
_SPLIT_AMT_DATE_YM_JOINED_RE = re.compile(
    r"((?:\|\s*[\d,\s]{1,12}\s*){1,10})\|\s*(?:R\s*)?([67])\s*\|\s*(1[0-2]|0?[1-9])\s+(3[01]|[12]\d|0?[1-9])\s*\|"
)
_SPLIT_AMT_DATE_YM_SPACE_RE = re.compile(
    r"((?:\|\s*[\d,\s]{1,12}\s*){1,10})\|\s*(?:R\s*)?([67])\s+(1\s*[0-2]|0?\s*[1-9])\s*\|\s*(3\s*[01]|[12]\s*\d|0?\s*[1-9])\s*\|"
)
_SPLIT_AMT_DATE_DOTTED_RE = re.compile(
    r"((?:\|\s*[\d,\s]{1,12}\s*){1,10})\|\s*(?:R\s*)?([67])\s*\.\s*(1[0-2]|0?[1-9])\s*\.\s*(3[01]|[12]\d|0?[1-9])\s*\|"
)
_SPLIT_NEXT_CELL_DATE_RE = re.compile(
    r"^(?:令和|R\s*[67]|[67]\s*[\./]|202[45]\s*[\./])",
    re.IGNORECASE,
)
_PRE_DATE_TOKEN_RE = re.compile(r"^(?:R\.?|令和|[67]\.|202[45]\.)", re.IGNORECASE)
_LEAKED_ORG_SKIP_KW = ("株式会社", "有限会社", "合同会社", "支部", "後援会", "連盟", "協会", "組合", "法人")


def _extract_western_date_split_from_raw(
    raw_text: Optional[str],
    cur_amt: Optional[int],
    existing_date_str: Optional[str] = None,
) -> Optional[Tuple[int, str, str]]:
    """Separate YYYY/MM/DD dates whose leading '20' concatenated onto the amount column."""
    if not raw_text or cur_amt is None:
        return None
    iv = int(cur_amt)
    if iv < 1_000_000 or not str(iv).endswith("20"):
        return None
    if existing_date_str:
        ds = str(existing_date_str).strip()
        if not re.match(r"^2[3-6][/\.\-]", ds):
            return None
    norm_rt = unicodedata.normalize("NFKC", str(raw_text))
    m_dt = re.search(
        r"(?<!\d)(202[3-6])\s*[/\.\-]\s*(0?[1-9]|1[0-2])\s*[/\.\-]\s*(0?[1-9]|[12]\d|3[01])(?!\d)",
        norm_rt,
    )
    if not m_dt:
        return None
    yr, mo, dy = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
    stripped_rt = norm_rt[: m_dt.start()] + " | " + norm_rt[m_dt.end() :]
    cells = [c.strip() for c in stripped_rt.split("|") if c.strip()]
    if len(cells) < 2:
        return None
    from .forms import extract_row_amount_candidates, join_split_amount_cells

    cands: List[int] = []
    j_val = join_split_amount_cells(cells[1:], allow_zero=False)
    if j_val is not None and 1000 <= int(j_val) < iv:
        cands.append(int(j_val))
    for cv in extract_row_amount_candidates(cells[1:], allow_zero=False, include_summary_trims=False):
        if 1000 <= int(cv) < iv and int(cv) not in cands:
            cands.append(int(cv))
    if not cands:
        return None
    expected_tail_drop = iv // 100
    best_amt = expected_tail_drop if expected_tail_drop in cands else cands[0]
    rec_dstr = f"R{yr - 2018}/{mo:02d}/{dy:02d}"
    rec_diso = f"{yr:04d}-{mo:02d}-{dy:02d}"
    return int(best_amt), rec_dstr, rec_diso


def _extract_split_amount_date_from_raw(
    raw_text: Optional[str],
    cur_amt: Optional[int],
    donor_category: Optional[str],
    confidence_flags: Optional[str] = None,
    existing_date_str: Optional[str] = None,
) -> Optional[Tuple[int, str, Optional[str], str]]:
    """Recover true amount and Japanese-era date when split-box OCR concatenated amount digits with era Y/M/D."""
    if not raw_text or _clean_val(existing_date_str):
        return None
    norm_rt = unicodedata.normalize("NFKC", str(raw_text))
    norm_cells = [c.strip() for c in norm_rt.split("|") if c.strip()]

    def _clean_amt_cell(c_str: str) -> Optional[str]:
        s = re.sub(r"^[T四干Fチ\+・\.\s]+", "", c_str)
        if not s or not re.fullmatch(r"[\d,\s\.]+", s):
            return None
        dg = re.sub(r"[^\d]", "", s)
        if dg == "0000":
            dg = "000"
        return dg if dg else None

    def _parse_date_tail(start_idx: int) -> Optional[Tuple[str, str, str, int]]:
        if start_idx >= len(norm_cells):
            return None
        c0 = norm_cells[start_idx]
        c1 = norm_cells[start_idx + 1] if start_idx + 1 < len(norm_cells) else ""
        c2 = norm_cells[start_idx + 2] if start_idx + 2 < len(norm_cells) else ""

        def _not_date_next(nxt_idx: int) -> bool:
            if nxt_idx >= len(norm_cells):
                return True
            nc = norm_cells[nxt_idx]
            return not bool(_SPLIT_NEXT_CELL_DATE_RE.match(nc))

        # Case A: 3 cells [Y, M, D] (including 令和/OCR '令相 7 | 3 | 19', '會社 ク | 3 | 19', '7 | 1 2 | 1 7')
        m_y = re.fullmatch(r"(?:R\.?|令[和相祖]?|會社\s*ク)?\s*([67])?", c0, re.IGNORECASE)
        m_m = re.fullmatch(r"(1\s*[0-2]|0?\s*[1-9])", c1)
        m_d = re.fullmatch(r"(3\s*[01]|[12]\s*\d|0?\s*[1-9])", c2)
        has_y_tok = bool(re.search(r"[67]", c0)) or bool(re.match(r"^(?:令|會社)", c0))
        if has_y_tok and m_y and m_m and m_d and _not_date_next(start_idx + 3):
            return (m_y.group(1) or "7"), re.sub(r"\s+", "", m_m.group(1)), re.sub(r"\s+", "", m_d.group(1)), start_idx + 3

        # Case B: 2 cells [Y, M D] or [Y M, D]
        m_y2 = re.fullmatch(r"(?:R\s*)?([67])", c0, re.IGNORECASE)
        m_md = re.fullmatch(r"(1[0-2]|0?[1-9])\s+(3[01]|[12]\d|0?[1-9])", c1)
        if m_y2 and m_md and _not_date_next(start_idx + 2):
            return m_y2.group(1), m_md.group(1), m_md.group(2), start_idx + 2
        m_ym = re.fullmatch(r"(?:R\s*)?([67])\s+(1\s*[0-2]|0?\s*[1-9])", c0, re.IGNORECASE)
        m_d2 = re.fullmatch(r"(3\s*[01]|[12]\s*\d|0?\s*[1-9])", c1)
        if m_ym and m_d2 and _not_date_next(start_idx + 2):
            return m_ym.group(1), re.sub(r"\s+", "", m_ym.group(2)), re.sub(r"\s+", "", m_d2.group(1)), start_idx + 2

        # Case C: 1 cell before Japanese address cell (e.g. '7.5.9', 'R.7.5.2', '76.2', '74.1A', '7 2 6', '7 11', '779', 'R716')
        has_jp_next = start_idx + 1 < len(norm_cells) and bool(re.search(r"[\u4e00-\u9fff]{2,}", norm_cells[start_idx + 1])) and _not_date_next(start_idx + 1)
        if has_jp_next:
            m_dot = re.fullmatch(r"(?:R\.?)?([67])\.(1[0-2]|0?[1-9])\.(3[01]|[12]\d|0?[1-9])[A-Za-z]?", c0, re.IGNORECASE)
            if m_dot:
                return m_dot.group(1), m_dot.group(2), m_dot.group(3), start_idx + 1
            m_hyb = re.fullmatch(r"(?:R\.?)?([67])([1-9])\.([1-9])[A-Za-z]?", c0, re.IGNORECASE)
            if m_hyb:
                return m_hyb.group(1), m_hyb.group(2), m_hyb.group(3), start_idx + 1
            m_sp3 = re.fullmatch(r"(?:R\.?)?([67])\s+(1[0-2]|0?[1-9])\s+(3[01]|[12]\d|0?[1-9])", c0, re.IGNORECASE)
            if m_sp3:
                return m_sp3.group(1), m_sp3.group(2), m_sp3.group(3), start_idx + 1
            m_sp2 = re.fullmatch(r"(?:R\.?)?([67])\s+(1[0-2]|0?[1-9])", c0, re.IGNORECASE)
            if m_sp2:
                return m_sp2.group(1), m_sp2.group(2), "", start_idx + 1
            m_cmp = re.fullmatch(r"(?:R\.?)?([67])([1-9])([1-9])", c0, re.IGNORECASE)
            if m_cmp:
                return m_cmp.group(1), m_cmp.group(2), m_cmp.group(3), start_idx + 1
        return None

    for end_i in range(2, len(norm_cells) + 1):
        parsed_dt = _parse_date_tail(end_i)
        if parsed_dt is None:
            continue
        yr, mo, dy, _after_idx = parsed_dt
        for start_i in range(max(0, end_i - 10), end_i):
            slice_cells = norm_cells[start_i:end_i]
            cleaned = [_clean_amt_cell(c) for c in slice_cells]
            if not all(cleaned):
                continue
            amt_digits = "".join(cleaned)  # type: ignore[arg-type]
            if not amt_digits or len(amt_digits) > 9:
                continue
            true_amt = int(amt_digits)
            if true_amt < 1000 or true_amt >= 1_000_000_000:
                continue
            if donor_category == "個人" and true_amt > 20_000_000:
                continue

            valid_suffixes = {
                s for s in (
                    yr + mo + dy,
                    mo + dy,
                    yr + mo,
                    yr + mo[-1:] + dy,
                    mo[-1:] + dy,
                ) if len(s) >= 2
            }

            def _matches_concat(cand_str: str) -> bool:
                if not cand_str.startswith(amt_digits):
                    return False
                rem = cand_str[len(amt_digits) :]
                return len(rem) >= 2 and rem in valid_suffixes

            old_lbl: Optional[str] = None
            if cur_amt is not None:
                iv = int(cur_amt)
                if iv > true_amt and _matches_concat(str(iv)):
                    old_lbl = str(iv)
            elif confidence_flags and "OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:" in str(confidence_flags):
                m_old = re.search(r"OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED:(\d+)", str(confidence_flags))
                if m_old and _matches_concat(m_old.group(1)):
                    old_lbl = m_old.group(1)
            elif cur_amt is None and dy:
                concat_digits = amt_digits + yr + mo + dy
                if len(concat_digits) >= 10 and int(concat_digits) >= 1_000_000_000:
                    old_lbl = concat_digits

            if old_lbl is not None:
                rec_dstr = f"R{yr}/{mo}/{dy}" if dy else f"R{yr}/{mo}"
                rec_diso = _parse_era_to_iso(rec_dstr) if dy else None
                return true_amt, rec_dstr, rec_diso, old_lbl
    return None


def recover_form07_split_amount_date(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Separate split-box OCR amount+date concatenation bugs in form_07_donations."""
    rows = t_conn.execute(
        """
        SELECT id, donor_category, amount, date_str, date_iso, raw_text, confidence_flags
        FROM form_07_donations
        WHERE report_uid = ?
          AND row_kind = 'detail'
          AND raw_text LIKE '%|%'
        """,
        (report_uid,),
    ).fetchall()
    actions: List[Dict[str, Any]] = []
    for r in rows:
        rec = _extract_split_amount_date_from_raw(
            r["raw_text"],
            _clean_val(r["amount"]),
            r["donor_category"],
            r["confidence_flags"],
            existing_date_str=r["date_str"],
        )
        if rec is None:
            rec_w = _extract_western_date_split_from_raw(
                r["raw_text"],
                _clean_val(r["amount"]),
                existing_date_str=r["date_str"],
            )
            if rec_w is not None:
                true_amt, rec_dstr, rec_diso = rec_w
                old_amt_w = int(r["amount"])
                upd_flags = _replace_prefixed_flags(
                    r["confidence_flags"],
                    ("OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED",),
                    [f"RECOVERED_WESTERN_DATE_SPLIT:{old_amt_w}->{true_amt}"],
                )
                t_conn.execute(
                    """
                    UPDATE form_07_donations
                    SET amount = ?,
                        date_str = ?,
                        date_iso = COALESCE(?, date_iso),
                        confidence_flags = ?
                    WHERE id = ?
                    """,
                    (true_amt, rec_dstr, rec_diso, upd_flags, int(r["id"])),
                )
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_07_donations",
                    "column_name": "amount(western_date_split)",
                    "old_value": old_amt_w,
                    "new_value": true_amt,
                    "reason": "western_date_leading_20_separated",
                })
            continue
        true_amt, rec_dstr, rec_diso, old_lbl = rec
        upd_flags = _replace_prefixed_flags(
            r["confidence_flags"],
            ("OUTLIER_IMPOSSIBLE_AMOUNT_CLEARED",),
            [f"RECOVERED_SPLIT_AMOUNT_DATE:{old_lbl}->{true_amt}"],
        )
        t_conn.execute(
            """
            UPDATE form_07_donations
            SET amount = ?,
                date_str = COALESCE(date_str, ?),
                date_iso = COALESCE(date_iso, ?),
                confidence_flags = ?
            WHERE id = ?
            """,
            (true_amt, rec_dstr, rec_diso, upd_flags, int(r["id"])),
        )
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_07_donations",
            "column_name": "amount(split_amt_date_recovered)",
            "old_value": int(old_lbl),
            "new_value": true_amt,
            "reason": "W4A_split_box_amount_date_separated",
        })
    return actions


def reclassify_form07_leaked_subtotals(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Reclassify page_subtotal/total footer lines that leaked into form_07_donations as detail."""
    rows = t_conn.execute(
        """
        SELECT id, donor_name_raw, confidence_flags
        FROM form_07_donations
        WHERE report_uid = ?
          AND row_kind = 'detail'
          AND date_str IS NULL
          AND donor_name_raw IS NOT NULL
        """,
        (report_uid,),
    ).fetchall()
    actions: List[Dict[str, Any]] = []
    for r in rows:
        nm = re.sub(r"[\s\|｜\[\]〔〕【】]+", "", unicodedata.normalize("NFKC", str(r["donor_name_raw"])))
        if not nm or any(kw in nm for kw in _LEAKED_ORG_SKIP_KW):
            continue
        if any(k in nm for k in ("この頁", "この貝", "小計", "合計", "ハ計", "ハ詳", "小筆", "小量")):
            new_rk = "total" if "合計" in nm else "page_subtotal"
            new_flags = _append_flag(r["confidence_flags"], "RECLASSIFIED_LEAKED_SUBTOTAL")
            t_conn.execute(
                "UPDATE form_07_donations SET row_kind = ?, confidence_flags = ? WHERE id = ?",
                (new_rk, new_flags, int(r["id"])),
            )
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_07_donations",
                "column_name": "row_kind(leaked_subtotal)",
                "old_value": "detail",
                "new_value": new_rk,
                "reason": "W4B_leaked_subtotal_reclassified",
            })
    return actions


def _dedup_form07_duplicate_pages_by_category(
    t_conn: sqlite3.Connection,
    report_uid: int,
    f2: Dict[str, Any],
    s7_by_cat: Dict[str, Dict[str, int]],
) -> List[Dict[str, Any]]:
    """Suppress superseded duplicate pages per donor_category when C1 & C2 pass and exact target matches."""
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if not (
        d_sub is not None
        and int(d_sub) > 0
        and (di0 + dc0 + dp0) == int(d_sub)
        and d_tot is not None
        and (int(d_sub) + int(d_anon or 0)) == int(d_tot)
    ):
        return []

    actions: List[Dict[str, Any]] = []
    for cat, col in (("個人", "donation_individual"), ("法人その他の団体", "donation_corp"), ("政治団体", "donation_political_org")):
        tgt = _clean_val(f2.get(col))
        if tgt is None or int(tgt) <= 0 or s7_by_cat[cat]["total"] <= int(tgt):
            continue
        target_val = int(tgt)
        rows = t_conn.execute(
            """
            SELECT id, page_no, row_kind, date_str, amount, confidence_flags
            FROM form_07_donations
            WHERE report_uid = ? AND donor_category = ? AND row_kind IN ('detail', 'other_aggregate')
            ORDER BY page_no, row_index, id
            """,
            (report_uid, cat),
        ).fetchall()
        if not rows:
            continue
        by_page: Dict[int, List[sqlite3.Row]] = {}
        for r in rows:
            by_page.setdefault(int(r["page_no"]), []).append(r)
        pages = sorted(by_page.keys())
        if len(pages) < 2:
            continue

        def _sig(rlist: List[sqlite3.Row]) -> Tuple[Tuple[str, str, int], ...]:
            return tuple((str(x["row_kind"]), str(x["date_str"] or ""), int(x["amount"] or 0)) for x in rlist)

        cur_total = sum(int(r["amount"] or 0) for r in rows)
        superseded: List[int] = []
        removed_sum = 0
        for idx_e, p_early in enumerate(pages):
            r_early = by_page[p_early]
            p_sum = sum(int(x["amount"] or 0) for x in r_early)
            if p_sum <= 0:
                continue
            sig_e = _sig(r_early)
            if any(_sig(by_page[p_late]) == sig_e for p_late in pages[idx_e + 1 :]):
                superseded.append(p_early)
                removed_sum += p_sum
                if cur_total - removed_sum == target_val:
                    break
        if superseded and cur_total - removed_sum == target_val:
            for p_dup in superseded:
                for x in by_page[p_dup]:
                    new_f = _append_flag(x["confidence_flags"], "SUPERSEDED_DUPLICATE_PAGE_BY_CAT")
                    t_conn.execute(
                        "UPDATE form_07_donations SET row_kind = 'total', confidence_flags = ? WHERE id = ?",
                        (new_f, int(x["id"])),
                    )
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_07_donations",
                    "column_name": f"page_no({cat},dup_page={p_dup})",
                    "old_value": sum(int(x["amount"] or 0) for x in by_page[p_dup]),
                    "new_value": 0,
                    "reason": "W4C_duplicate_page_by_category_superseded",
                })
            # Recompute category totals from remaining active rows
            rem_rows = [r for r in rows if int(r["page_no"]) not in superseded]
            s7_by_cat[cat]["detail"] = sum(int(r["amount"] or 0) for r in rem_rows if r["row_kind"] == "detail")
            s7_by_cat[cat]["other"] = sum(int(r["amount"] or 0) for r in rem_rows if r["row_kind"] == "other_aggregate")
            s7_by_cat[cat]["total"] = s7_by_cat[cat]["detail"] + s7_by_cat[cat]["other"]
    return actions


def _reconcile_form07_category_subset_sum(
    t_conn: sqlite3.Connection,
    report_uid: int,
    f2: Dict[str, Any],
    s7_by_cat: Dict[str, Dict[str, int]],
) -> List[Dict[str, Any]]:
    """Run per-category subset-sum amount reconciliation against その2 when C1 & C2 pass."""
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if not (
        d_sub is not None
        and int(d_sub) > 0
        and (di0 + dc0 + dp0) == int(d_sub)
        and d_tot is not None
        and (int(d_sub) + int(d_anon or 0)) == int(d_tot)
    ):
        return []

    actions: List[Dict[str, Any]] = []
    for cat, col in (("個人", "donation_individual"), ("法人その他の団体", "donation_corp"), ("政治団体", "donation_political_org")):
        tgt = _clean_val(f2.get(col))
        if tgt is None or int(tgt) <= 0 or s7_by_cat[cat]["total"] == int(tgt):
            continue
        target_val = int(tgt)
        rows = t_conn.execute(
            """
            SELECT id, row_kind, date_str, amount, raw_text, confidence_flags
            FROM form_07_donations
            WHERE report_uid = ? AND donor_category = ? AND row_kind IN ('detail', 'other_aggregate')
            ORDER BY page_no, row_index, id
            """,
            (report_uid, cat),
        ).fetchall()
        if not rows:
            continue

        cands_list: List[List[int]] = []
        for r in rows:
            cands = _detail_row_candidates_from_raw(r, max_val=target_val)
            raw_t = r["raw_text"] or ""
            if raw_t and r["row_kind"] == "detail":
                parts = [p.strip() for p in unicodedata.normalize("NFKC", str(raw_t)).split("|") if p.strip()]
                date_idx = None
                for idx_p in range(1, len(parts)):
                    if _DATE_CELL_RE.search(parts[idx_p]) or _PRE_DATE_TOKEN_RE.match(parts[idx_p]):
                        date_idx = idx_p
                        break
                if date_idx is not None and date_idx >= 2:
                    num_cells = parts[1:date_idx]
                    if all(re.fullmatch(r"[\d,\.]+", c) for c in num_cells):
                        joined = re.sub(r"[^\d]", "", "".join(num_cells))
                        if joined and len(joined) <= 10:
                            jv = int(joined)
                            if 0 < jv <= target_val and jv not in cands:
                                cands.append(jv)
            if r["row_kind"] == "other_aggregate" and 0 not in cands:
                cands.append(0)
            cands_list.append(cands)

        chosen, matched = resolve_amounts_subset_sum(cands_list, target_val, max_branch_rows=14, max_states=8192)
        if not matched or len(chosen) != len(rows):
            continue
        if sum(int(x or 0) for x in chosen) != target_val:
            continue

        any_upd = False
        for r, new_amt in zip(rows, chosen):
            if new_amt is not None and new_amt != r["amount"]:
                old_lbl = "NULL" if r["amount"] is None else str(int(r["amount"]))
                new_f = _append_flag(r["confidence_flags"], f"AUTO_REPAIRED_S7_SUBSET_SUM:{old_lbl}->{int(new_amt)}")
                t_conn.execute(
                    "UPDATE form_07_donations SET amount = ?, confidence_flags = ? WHERE id = ?",
                    (int(new_amt), new_f, int(r["id"])),
                )
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_07_donations",
                    "column_name": f"amount({cat},subset_sum)",
                    "old_value": r["amount"],
                    "new_value": int(new_amt),
                    "reason": "W4D_category_subset_sum_exact",
                })
                any_upd = True
        if any_upd:
            new_det = sum(int(na or 0) for r, na in zip(rows, chosen) if r["row_kind"] == "detail")
            new_oth = sum(int(na or 0) for r, na in zip(rows, chosen) if r["row_kind"] == "other_aggregate")
            s7_by_cat[cat]["detail"] = new_det
            s7_by_cat[cat]["other"] = new_oth
            s7_by_cat[cat]["total"] = new_det + new_oth
    return actions


def _apply_party_row_guards(
    cat: Optional[str],
    bad_cat: bool,
    payer: Optional[str],
    rk: str,
    amt: Optional[int],
    cflags: Optional[str],
) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    """Apply statutory category, header-leak, and impossible-amount guards to form 11/12."""
    new_amt = amt
    new_flags = cflags
    reason: Optional[str] = None
    if bad_cat and new_amt is not None:
        new_flags = _append_flag(new_flags, f"OUTLIER_NON_STATUTORY_CATEGORY_REJECTED:{int(new_amt)}")
        new_amt = None
        reason = "non_statutory_category"
    if _is_party_header_leaked_name(payer) and new_amt is not None:
        new_flags = _append_flag(new_flags, f"OUTLIER_HEADER_ROW_REJECTED:{int(new_amt)}")
        new_amt = None
        reason = reason or "header_row_leaked"
    outlier_reason = _is_form07_impossible_amount(cat, rk, new_amt)
    if outlier_reason is not None and new_amt is not None:
        new_flags = _append_flag(new_flags, f"OUTLIER_IMPOSSIBLE_AMOUNT_REJECTED:{int(new_amt)}")
        new_amt = None
        reason = reason or outlier_reason
    return new_amt, new_flags, reason


def sanitize_form11_12_rows(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Normalize form_11/12 statutory categories and clear leaked headers / impossible amounts."""
    actions: List[Dict[str, Any]] = []
    for tbl, cat_col, name_col in (
        ("form_11_party_payments", "payer_category", "payer_name_raw"),
        ("form_12_party_mediation", "mediator_category", "mediator_name_raw"),
    ):
        rows = t_conn.execute(
            f"SELECT id, job_id, row_kind, {cat_col} AS cat_val, {name_col} AS name_val, amount, entity_id, confidence_flags "
            f"FROM {tbl} WHERE report_uid = ?",
            (report_uid,),
        ).fetchall()
        for r in rows:
            raw_cat = _clean_val(r["cat_val"])
            rk = str(r["row_kind"] or "detail")
            amt = _clean_val(r["amount"])
            norm_cat, bad_cat = _resolve_statutory_category_from_row((raw_cat,), rk, _clean_val(r["entity_id"]))
            new_amt, new_flags, reason = _apply_party_row_guards(
                norm_cat, bad_cat, _clean_val(r["name_val"]), rk, amt, r["confidence_flags"]
            )
            cat_changed = norm_cat != raw_cat
            amt_changed = new_amt != amt
            if not cat_changed and not amt_changed:
                continue
            t_conn.execute(
                f"UPDATE {tbl} SET {cat_col} = ?, amount = ?, confidence_flags = ? WHERE id = ?",
                (norm_cat, new_amt, new_flags, int(r["id"])),
            )
            if amt_changed and r["job_id"] is not None:
                t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(r["job_id"]),))
            actions.append({
                "report_uid": report_uid,
                "table_name": tbl,
                "column_name": f"{cat_col},amount" if amt_changed else cat_col,
                "old_value": {"cat": raw_cat, "amount": amt},
                "new_value": {"cat": norm_cat, "amount": new_amt},
                "reason": reason or "statutory_category_normalized",
            })
    return actions


def repair_form02_summary_identities(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Repair deterministic OCR errors on form_02_summary core 5 fields.

    - Pattern A: spurious leading border digit '1' on income_current_year
      (e.g. 12822 -> 2822 when carry_over_prev + 2822 == total_income).
    - Pattern B: total_expense mistakenly copied from carry_over_next/total_income
      when total_expense == total_income == carry_over_next > 0 and zero expenses
      exist in form_13/14/15/16.
    """
    f2_row = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f2_row is None:
        return []
    f2 = dict(f2_row)
    actions: List[Dict[str, Any]] = []
    added_flags: List[str] = []
    tot_inc = _clean_val(f2.get("total_income"))
    prev_co = _clean_val(f2.get("carry_over_prev"))
    cur_inc = _clean_val(f2.get("income_current_year"))
    tot_exp = _clean_val(f2.get("total_expense"))
    next_co = _clean_val(f2.get("carry_over_next"))

    # Pattern A: spurious leading '1' from vertical border line on income_current_year
    if (
        tot_inc is not None
        and prev_co is not None
        and cur_inc is not None
        and int(prev_co) + int(cur_inc) != int(tot_inc)
    ):
        expected = int(tot_inc) - int(prev_co)
        cs = str(int(cur_inc))
        es = str(expected)
        if expected > 0 and len(es) >= 2 and len(cs) == len(es) + 1 and cs.startswith("1") and cs[1:] == es:
            f2["income_current_year"] = expected
            added_flags.append(f"AUTO_REPAIRED_LEADING_DIGIT_INCOME:{int(cur_inc)}->{expected}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "income_current_year",
                "old_value": int(cur_inc),
                "new_value": expected,
                "reason": "leading_border_digit_1_with_exact_total_income_identity",
            })

    # Pattern B: zero-expense report where carry_over_next leaked into total_expense
    if (
        tot_inc is not None
        and int(tot_inc) > 0
        and tot_exp is not None
        and next_co is not None
        and int(tot_exp) == int(tot_inc)
        and int(next_co) == int(tot_inc)
        and int(_clean_val(f2.get("ordinary_expense_total")) or 0) == 0
        and int(_clean_val(f2.get("political_expense_total")) or 0) == 0
    ):
        f13_row = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        has_f13_exp = bool(
            f13_row is not None
            and any(
                int(_clean_val(f13_row[c]) or 0) > 0
                for c in ("ordinary_expense_total", "political_expense_total", "expense_grand_total")
            )
        )
        has_detail_exp = False
        for tbl_exp in ("form_14_ordinary_expenses", "form_15_political_expenses", "form_16_grants_detail"):
            s_row = t_conn.execute(
                f"SELECT COALESCE(SUM(COALESCE(amount, 0)), 0) AS s FROM {tbl_exp} WHERE report_uid = ?",
                (report_uid,),
            ).fetchone()
            if s_row and int(s_row["s"] or 0) > 0:
                has_detail_exp = True
                break
        if not has_f13_exp and not has_detail_exp:
            f2["total_expense"] = 0
            added_flags.append(f"AUTO_REPAIRED_ZERO_EXPENSE_CARRYOVER:{int(tot_exp)}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "total_expense",
                "old_value": int(tot_exp),
                "new_value": 0,
                "reason": "zero_expense_carryover_equals_total_income_no_expense_rows",
            })

    # Pattern C: spurious prefix on F2 total_expense (e.g. '13' + '174486025') when form_13 ord + pol is consistent
    if tot_exp is not None and int(tot_exp) >= 1_000_000_000:
        f13_chk = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        if f13_chk is not None:
            o13 = _clean_val(f13_chk["ordinary_expense_total"])
            p13 = _clean_val(f13_chk["political_expense_total"])
            g13 = _clean_val(f13_chk["expense_grand_total"])
            if o13 is not None and p13 is not None:
                s13 = int(o13) + int(p13)
                if (
                    0 < s13 < 1_000_000_000
                    and str(int(tot_exp)).endswith(str(s13))
                    and (g13 is None or int(g13) == s13 or str(int(g13)).endswith(str(s13)))
                ):
                    f2["total_expense"] = s13
                    if (
                        (tot_inc is None or int(tot_inc) == 0)
                        and prev_co is not None
                        and cur_inc is not None
                        and next_co is not None
                        and int(prev_co) + int(cur_inc) - s13 == int(next_co)
                    ):
                        f2["total_income"] = int(prev_co) + int(cur_inc)
                    added_flags.append(f"AUTO_REPAIRED_PREFIX_TOTAL_EXPENSE:{int(tot_exp)}->{s13}")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_02_summary",
                        "column_name": "total_expense",
                        "old_value": int(tot_exp),
                        "new_value": s13,
                        "reason": "spurious_prefix_on_total_expense_with_consistent_form13",
                    })

    # Pattern D: total_expense corrupted (>= 500M or >= 100M exceeding sub-500M total_income) while form_13 / carry-over satisfies prev + cur - exp == next
    cur_tot_exp = _clean_val(f2.get("total_expense"))
    tot_inc_cur_d = _clean_val(f2.get("total_income"))
    is_exp_outlier_d = cur_tot_exp is not None and (
        int(cur_tot_exp) >= 500_000_000
        or (tot_inc_cur_d is not None and 0 < int(tot_inc_cur_d) < 500_000_000 and int(cur_tot_exp) >= 100_000_000 and int(cur_tot_exp) > int(tot_inc_cur_d))
    )
    if is_exp_outlier_d and prev_co is not None and cur_inc is not None and next_co is not None:
        f13_chk_d = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        f13_cands_d: List[int] = []
        if f13_chk_d is not None:
            if f13_chk_d["ordinary_expense_total"] is not None and f13_chk_d["political_expense_total"] is not None:
                cand_s13 = int(f13_chk_d["ordinary_expense_total"]) + int(f13_chk_d["political_expense_total"])
                if 0 <= cand_s13 < 500_000_000:
                    f13_cands_d.append(cand_s13)
            if f13_chk_d["expense_grand_total"] is not None:
                cand_g13 = int(f13_chk_d["expense_grand_total"])
                if 0 <= cand_g13 < 500_000_000 and cand_g13 not in f13_cands_d:
                    f13_cands_d.append(cand_g13)
        f13_match_d = next((cv for cv in f13_cands_d if int(prev_co) + int(cur_inc) - cv == int(next_co)), None)
        if f13_match_d is not None:
            old_e_d = int(cur_tot_exp)
            f2["total_expense"] = f13_match_d
            if tot_inc_cur_d is None or int(tot_inc_cur_d) != int(prev_co) + int(cur_inc):
                f2["total_income"] = int(prev_co) + int(cur_inc)
            added_flags.append(f"AUTO_REPAIRED_TOTAL_EXPENSE_FROM_CARRYOVER_F13:{old_e_d}->{f13_match_d}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "total_expense",
                "old_value": old_e_d,
                "new_value": f13_match_d,
                "reason": "carryover_equation_and_form13_sum_exact",
            })
        elif (
            tot_inc_cur_d is not None
            and 0 < int(tot_inc_cur_d) < 500_000_000
            and int(prev_co) + int(cur_inc) == int(tot_inc_cur_d)
            and 0 <= int(next_co) <= int(tot_inc_cur_d)
        ):
            solved_exp_d = int(tot_inc_cur_d) - int(next_co)
            old_e_d = int(cur_tot_exp)
            f2["total_expense"] = solved_exp_d
            added_flags.append(f"AUTO_REPAIRED_TOTAL_EXPENSE_FROM_TI_MINUS_CN:{old_e_d}->{solved_exp_d}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "total_expense",
                "old_value": old_e_d,
                "new_value": solved_exp_d,
                "reason": "total_income_verified_solve_expense",
            })

    # Pattern E: missing/stale total_expense + noisy income_current_year resolved jointly via f13 + breakdown sum
    tot_inc_e = _clean_val(f2.get("total_income"))
    cur_inc_e = _clean_val(f2.get("income_current_year"))
    tot_exp_e = _clean_val(f2.get("total_expense"))
    if tot_inc_e is not None and prev_co is not None and next_co is not None:
        don_e = _clean_val(f2.get("donation_total"))
        if don_e is None:
            don_e = _clean_val(f2.get("donation_subtotal"))
        inc_bd_e = int(don_e or 0) + sum(
            int(_clean_val(f2.get(c)) or 0)
            for c in ("dues_amount", "business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
        )
        expected_inc_e = int(tot_inc_e) - int(prev_co)
        f13_e = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        f13_exp_ok = False
        f13_val_e: Optional[int] = None
        if f13_e is not None:
            o13_e = _clean_val(f13_e["ordinary_expense_total"])
            p13_e = _clean_val(f13_e["political_expense_total"])
            g13_e = _clean_val(f13_e["expense_grand_total"])
            if o13_e is not None and p13_e is not None and g13_e is not None and int(o13_e) + int(p13_e) == int(g13_e):
                if int(tot_inc_e) - int(g13_e) == int(next_co):
                    f13_exp_ok = True
                    f13_val_e = int(g13_e)
        if (
            f13_exp_ok
            and f13_val_e is not None
            and expected_inc_e > 0
            and expected_inc_e == inc_bd_e
            and (
                cur_inc_e is None
                or (
                    int(cur_inc_e) > expected_inc_e
                    and len(str(expected_inc_e)) >= 3
                    and str(int(cur_inc_e)).startswith(str(expected_inc_e)[:3])
                )
            )
        ):
            old_ic_e = cur_inc_e
            old_te_e = tot_exp_e
            f2["income_current_year"] = expected_inc_e
            if old_ic_e != expected_inc_e:
                added_flags.append(f"AUTO_REPAIRED_INCOME_WITH_F13_AND_BREAKDOWN:{old_ic_e}->{expected_inc_e}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "income_current_year",
                    "old_value": old_ic_e,
                    "new_value": expected_inc_e,
                    "reason": "carryover_eq_and_breakdown_and_form13_exact",
                })
            if old_te_e is None or int(old_te_e) != f13_val_e:
                f2["total_expense"] = f13_val_e
                added_flags.append(f"AUTO_REPAIRED_EXPENSE_FROM_F13_CARRYOVER:{old_te_e}->{f13_val_e}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "total_expense",
                    "old_value": old_te_e,
                    "new_value": f13_val_e,
                    "reason": "carryover_eq_and_form13_exact",
                })

    # Pattern F (Drop 90): total_expense >= 100M inflated by leading empty-box prefix while form_13 ord+pol is < 10M
    cur_te_f = _clean_val(f2.get("total_expense"))
    if cur_te_f is not None and int(cur_te_f) >= 100_000_000:
        f13_f = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        if f13_f is not None:
            o13_f = _clean_val(f13_f["ordinary_expense_total"])
            p13_f = _clean_val(f13_f["political_expense_total"])
            g13_f = _clean_val(f13_f["expense_grand_total"])
            if o13_f is not None and p13_f is not None:
                s13_f = int(o13_f) + int(p13_f)
                if 0 < s13_f < 10_000_000:
                    tot_inc_f = _clean_val(f2.get("total_income"))
                    cur_inc_f = _clean_val(f2.get("income_current_year"))
                    matches_suffix_or_eq = (
                        str(int(cur_te_f)).endswith(str(s13_f))
                        or abs(int(cur_te_f) - s13_f) == 100_000_000
                        or (int(p13_f) >= 1000 and str(int(cur_te_f)).endswith(str(int(p13_f))))
                        or (
                            prev_co is not None
                            and cur_inc_f is not None
                            and tot_inc_f is not None
                            and next_co is not None
                            and int(prev_co) + int(cur_inc_f) == int(tot_inc_f)
                            and int(tot_inc_f) - s13_f == int(next_co)
                        )
                    )
                    grand_ok = (
                        g13_f is None
                        or int(g13_f) == s13_f
                        or str(int(g13_f)).endswith(str(s13_f))
                        or (int(p13_f) >= 1000 and str(int(g13_f)).endswith(str(int(p13_f))))
                    )
                    if matches_suffix_or_eq and grand_ok:
                        old_te_f = int(cur_te_f)
                        f2["total_expense"] = s13_f
                        added_flags.append(f"AUTO_REPAIRED_TOTAL_EXPENSE_PREFIX_SUB10M_F13:{old_te_f}->{s13_f}")
                        actions.append({
                            "report_uid": report_uid,
                            "table_name": "form_02_summary",
                            "column_name": "total_expense",
                            "old_value": old_te_f,
                            "new_value": s13_f,
                            "reason": "drop90_sub10m_f13_suffix_or_carryover_repair",
                        })

    # Pattern G (Drop 91): zero-denominator income_current_year (NULL/0) recovered from exact identity + inc_bd
    tot_inc_g = _clean_val(f2.get("total_income"))
    cur_inc_g = _clean_val(f2.get("income_current_year"))
    tot_exp_g = _clean_val(f2.get("total_expense"))
    if cur_inc_g is None or int(cur_inc_g) == 0:
        don_g = _clean_val(f2.get("donation_total"))
        if don_g is None:
            don_g = _clean_val(f2.get("donation_subtotal"))
        if don_g is None:
            di_g = _clean_val(f2.get("donation_individual")) or 0
            dc_g = _clean_val(f2.get("donation_corp")) or 0
            dp_g = _clean_val(f2.get("donation_political_org")) or 0
            da_g = _clean_val(f2.get("donation_anonymous")) or 0
            don_g = int(di_g) + int(dc_g) + int(dp_g) + int(da_g)
        inc_bd_g = int(don_g or 0) + sum(
            int(_clean_val(f2.get(c)) or 0)
            for c in ("dues_amount", "business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
        )
        if 0 < inc_bd_g < 100_000_000:
            if (
                tot_inc_g is not None
                and int(tot_inc_g) > 0
                and prev_co is not None
                and int(prev_co) >= 0
                and int(tot_inc_g) - int(prev_co) == inc_bd_g
            ):
                f2["income_current_year"] = inc_bd_g
                added_flags.append(f"AUTO_REPAIRED_ZERO_DENOM_INCOME_FROM_TOTAL:{cur_inc_g}->{inc_bd_g}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "income_current_year",
                    "old_value": cur_inc_g,
                    "new_value": inc_bd_g,
                    "reason": "drop91_zero_denom_income_from_total_minus_prev",
                })
            elif (
                (prev_co is None or int(prev_co) == 0)
                and (tot_inc_g is None or int(tot_inc_g) == 0)
                and tot_exp_g is not None
                and int(tot_exp_g) > 0
                and next_co is not None
                and int(next_co) >= 0
                and int(tot_exp_g) + int(next_co) == inc_bd_g
            ):
                f2["income_current_year"] = inc_bd_g
                f2["total_income"] = inc_bd_g
                added_flags.append(f"AUTO_REPAIRED_ZERO_DENOM_INCOME_FROM_EXP_NEXT:{cur_inc_g}->{inc_bd_g}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "income_current_year",
                    "old_value": cur_inc_g,
                    "new_value": inc_bd_g,
                    "reason": "drop91_zero_denom_income_from_expense_plus_next",
                })

    # Pattern H (Drop 91): zero-denominator total_expense (NULL/0) recovered from carryover identity or exact f13
    tot_inc_h = _clean_val(f2.get("total_income"))
    cur_te_h = _clean_val(f2.get("total_expense"))
    next_co_h = _clean_val(f2.get("carry_over_next"))
    if cur_te_h is None or int(cur_te_h) == 0:
        f13_h = t_conn.execute(
            "SELECT ordinary_expense_total, political_expense_total, expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()
        if f13_h is not None:
            o13_h = _clean_val(f13_h["ordinary_expense_total"])
            p13_h = _clean_val(f13_h["political_expense_total"])
            g13_h = _clean_val(f13_h["expense_grand_total"])
            if o13_h is not None and p13_h is not None:
                exp_bd_h = int(o13_h) + int(p13_h)
                if 0 < exp_bd_h < 100_000_000:
                    if (
                        tot_inc_h is not None
                        and int(tot_inc_h) > 0
                        and next_co_h is not None
                        and int(next_co_h) >= 0
                        and int(tot_inc_h) - int(next_co_h) == exp_bd_h
                    ):
                        f2["total_expense"] = exp_bd_h
                        added_flags.append(f"AUTO_REPAIRED_ZERO_DENOM_EXPENSE_FROM_TOTAL:{cur_te_h}->{exp_bd_h}")
                        actions.append({
                            "report_uid": report_uid,
                            "table_name": "form_02_summary",
                            "column_name": "total_expense",
                            "old_value": cur_te_h,
                            "new_value": exp_bd_h,
                            "reason": "drop91_zero_denom_expense_from_total_minus_next",
                        })
                    elif (
                        cur_te_h is None
                        and g13_h is not None
                        and int(g13_h) == exp_bd_h
                        and (tot_inc_h is None or int(tot_inc_h) == 0 or next_co_h is None or int(tot_inc_h) != int(next_co_h))
                    ):
                        f2["total_expense"] = exp_bd_h
                        added_flags.append(f"AUTO_REPAIRED_ZERO_DENOM_EXPENSE_FROM_F13_GRAND:{cur_te_h}->{exp_bd_h}")
                        actions.append({
                            "report_uid": report_uid,
                            "table_name": "form_02_summary",
                            "column_name": "total_expense",
                            "old_value": cur_te_h,
                            "new_value": exp_bd_h,
                            "reason": "drop91_zero_denom_expense_from_f13_grand",
                        })
                        if tot_inc_h is not None and int(tot_inc_h) >= exp_bd_h and next_co_h is None:
                            f2["carry_over_next"] = int(tot_inc_h) - exp_bd_h

    # Pattern I (Drop 92): 5-column carryover identity holds while a single income column exceeds income_current_year
    tot_inc_i = _clean_val(f2.get("total_income"))
    cur_inc_i = _clean_val(f2.get("income_current_year"))
    tot_exp_i = _clean_val(f2.get("total_expense"))
    next_co_i = _clean_val(f2.get("carry_over_next"))
    if (
        tot_inc_i is not None
        and int(tot_inc_i) > 0
        and prev_co is not None
        and int(prev_co) >= 0
        and cur_inc_i is not None
        and int(cur_inc_i) > 0
        and tot_exp_i is not None
        and int(tot_exp_i) >= 0
        and next_co_i is not None
        and int(next_co_i) >= 0
        and int(prev_co) + int(cur_inc_i) == int(tot_inc_i)
        and int(tot_inc_i) - int(tot_exp_i) == int(next_co_i)
    ):
        inc_cols_i = (
            "dues_amount",
            "donation_individual",
            "donation_corp",
            "donation_political_org",
            "donation_anonymous",
            "business_income_total",
            "loan_income_total",
            "grant_income_total",
            "other_income_total",
        )
        vals_i = {c: int(_clean_val(f2.get(c)) or 0) for c in inc_cols_i}
        inc_bd_i = sum(vals_i.values())
        cur_ic_val = int(cur_inc_i)
        if inc_bd_i > cur_ic_val:
            big_cols = [(c, v) for c, v in vals_i.items() if v > cur_ic_val]
            if len(big_cols) == 1:
                col_i, val_i = big_cols[0]
                rem_i = cur_ic_val - (inc_bd_i - val_i)
                if rem_i > 0:
                    repaired_reason_i: Optional[str] = None
                    # I1: double-count (val == 2 * rem) on sub-income columns
                    if (
                        col_i in ("business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
                        and val_i == 2 * rem_i
                    ):
                        repaired_reason_i = "drop92_inflated_inc_col_double_count"

                    # I2: detail-table exact match
                    if repaired_reason_i is None:
                        tbl_map_i = {
                            "business_income_total": "form_03_business_income",
                            "loan_income_total": "form_04_loans",
                            "grant_income_total": "form_05_grant_income",
                            "other_income_total": "form_06_other_income",
                        }
                        if col_i in tbl_map_i:
                            drows_i = t_conn.execute(
                                f"SELECT row_kind, amount FROM {tbl_map_i[col_i]} WHERE report_uid = ?",
                                (report_uid,),
                            ).fetchall()
                            det_sum_i = sum(
                                int(dr["amount"])
                                for dr in drows_i
                                if (dr["row_kind"] or "detail") in ("detail", "other_aggregate") and dr["amount"] is not None
                            )
                            has_tot_match_i = any(
                                dr["row_kind"] in ("total", "page_subtotal", "subtotal")
                                and dr["amount"] is not None
                                and int(dr["amount"]) == rem_i
                                for dr in drows_i
                            )
                            if (drows_i and det_sum_i == rem_i) or has_tot_match_i:
                                repaired_reason_i = "drop92_inflated_inc_col_detail_match"
                        elif col_i in ("donation_individual", "donation_corp", "donation_political_org"):
                            cat_map_i = {
                                "donation_individual": ("個人", "1", "1.個人"),
                                "donation_corp": ("法人その他の団体", "2", "2.法人・その他の団体", "法人"),
                                "donation_political_org": ("政治団体", "3", "3.政治団体"),
                            }
                            drows_7 = t_conn.execute(
                                "SELECT row_kind, donor_category, amount FROM form_07_donations WHERE report_uid = ?",
                                (report_uid,),
                            ).fetchall()
                            matched_7 = [
                                dr for dr in drows_7
                                if (dr["donor_category"] or "").strip() in cat_map_i[col_i]
                            ]
                            det_sum_7 = sum(
                                int(dr["amount"])
                                for dr in matched_7
                                if (dr["row_kind"] or "detail") in ("detail", "other_aggregate") and dr["amount"] is not None
                            )
                            has_tot_7 = any(
                                dr["row_kind"] in ("total", "page_subtotal", "subtotal")
                                and dr["amount"] is not None
                                and int(dr["amount"]) == rem_i
                                for dr in matched_7
                            )
                            if (matched_7 and det_sum_7 == rem_i) or has_tot_7:
                                repaired_reason_i = "drop92_inflated_inc_col_form07_match"

                    # I3: empty-box prefix (<=3 digits) or trailing noise (<=2 digits) containment
                    if repaired_reason_i is None and rem_i >= 10:
                        s_val_i = str(val_i)
                        s_rem_i = str(rem_i)
                        if len(s_val_i) > len(s_rem_i) and (
                            (s_val_i.endswith(s_rem_i) and (len(s_val_i) - len(s_rem_i)) <= 3)
                            or (s_val_i.startswith(s_rem_i) and (len(s_val_i) - len(s_rem_i)) <= 2)
                        ):
                            repaired_reason_i = "drop92_inflated_inc_col_prefix_suffix_trim"

                    if repaired_reason_i is not None:
                        f2[col_i] = rem_i
                        if col_i in ("donation_individual", "donation_corp", "donation_political_org", "donation_anonymous"):
                            di_n = int(_clean_val(f2.get("donation_individual")) or 0)
                            dc_n = int(_clean_val(f2.get("donation_corp")) or 0)
                            dp_n = int(_clean_val(f2.get("donation_political_org")) or 0)
                            da_n = int(_clean_val(f2.get("donation_anonymous")) or 0)
                            f2["donation_subtotal"] = di_n + dc_n + dp_n
                            f2["donation_total"] = di_n + dc_n + dp_n + da_n
                        added_flags.append(f"AUTO_REPAIRED_INFLATED_INC_COL_CORE5:{col_i}:{val_i}->{rem_i}")
                        actions.append({
                            "report_uid": report_uid,
                            "table_name": "form_02_summary",
                            "column_name": col_i,
                            "old_value": val_i,
                            "new_value": rem_i,
                            "reason": repaired_reason_i,
                        })

    # Pattern J (Drop 95): Empty-box noise in form_13 ordinary_expense_total when political_expense_total == total_expense
    # and form_14 has zero positive detail rows.
    te_j = _clean_val(f2.get("total_expense"))
    if te_j is not None and int(te_j) > 0:
        f13_j = t_conn.execute(
            """
            SELECT ordinary_expense_total, political_expense_total, expense_grand_total
              FROM form_13_expense_summary
             WHERE report_uid = ?
            """,
            (report_uid,),
        ).fetchone()
        if f13_j is not None:
            ord_j = _clean_val(f13_j["ordinary_expense_total"])
            pol_j = _clean_val(f13_j["political_expense_total"])
            if (
                pol_j is not None
                and int(pol_j) == int(te_j)
                and ord_j is not None
                and int(ord_j) in (1, 10, 11, 100, 111, 196, 197, 198, 199, 200, 201, 202)
            ):
                cnt14_j = t_conn.execute(
                    "SELECT COUNT(*) FROM form_14_ordinary_expenses WHERE report_uid = ? AND amount > 0",
                    (report_uid,),
                ).fetchone()[0]
                if int(cnt14_j or 0) == 0:
                    old_ord_j = int(ord_j)
                    t_conn.execute(
                        "UPDATE form_13_expense_summary SET ordinary_expense_total = 0 WHERE report_uid = ?",
                        (report_uid,),
                    )
                    if _clean_val(f2.get("ordinary_expense_total")) == old_ord_j:
                        f2["ordinary_expense_total"] = 0
                    added_flags.append(f"AUTO_REPAIRED_F13_EMPTY_BOX_NOISE:ordinary:{old_ord_j}->0")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_13_expense_summary",
                        "column_name": "ordinary_expense_total",
                        "old_value": old_ord_j,
                        "new_value": 0,
                        "reason": "f13_empty_box_noise_zeroed_matching_total_expense",
                    })

    # Pattern K (Drop 95): Trailing-000 truncation on donation_individual when donation_total restores 1-yen exact identity.
    inc_k = _clean_val(f2.get("income_current_year"))
    di_k = _clean_val(f2.get("donation_individual"))
    dt_k = _clean_val(f2.get("donation_total"))
    dc_k = int(_clean_val(f2.get("donation_corp")) or 0)
    dp_k = int(_clean_val(f2.get("donation_political_org")) or 0)
    da_k = int(_clean_val(f2.get("donation_anonymous")) or 0)
    if (
        inc_k is not None
        and dt_k is not None
        and di_k is not None
        and int(dt_k) > 0
        and int(di_k) > 0
        and dc_k == 0
        and dp_k == 0
        and da_k == 0
        and int(di_k) * 1000 == int(dt_k)
    ):
        dues_k = int(_clean_val(f2.get("dues_amount")) or 0)
        biz_k = int(_clean_val(f2.get("business_income_total")) or 0)
        loan_k = int(_clean_val(f2.get("loan_income_total")) or 0)
        grant_k = int(_clean_val(f2.get("grant_income_total")) or 0)
        oth_k = int(_clean_val(f2.get("other_income_total")) or 0)
        if dues_k + int(dt_k) + biz_k + loan_k + grant_k + oth_k == int(inc_k):
            old_di_k = int(di_k)
            new_di_k = int(dt_k)
            f2["donation_individual"] = new_di_k
            f2["donation_subtotal"] = new_di_k
            added_flags.append(f"AUTO_REPAIRED_DONATION_IND_X1000_FROM_TOTAL:{old_di_k}->{new_di_k}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_individual",
                "old_value": old_di_k,
                "new_value": new_di_k,
                "reason": "donation_individual_x1000_matches_total_and_income",
            })

    if actions:
        identity_prefixes = (
            "SUMMARY_INCOME_MISMATCH",
            "SUMMARY_EXPENSE_MISMATCH",
            "CARRY_OVER_MISMATCH",
            "TOTAL_EXPENSE_OVER_INCOME",
            "DONATION_SUBTOTAL_MISMATCH",
            "DONATION_TOTAL_MISMATCH",
            "EXPENSE_SUMMARY_MISMATCH",
            "DONATION_SPECIFIED_EXCEEDS_IND",
        )
        cur_flags_json = _strip_flags_by_prefix(f2.get("confidence_flags"), identity_prefixes)
        for nf in validate_form02_consistency(f2):
            cur_flags_json = _append_flag(cur_flags_json, nf)
        for af in added_flags:
            cur_flags_json = _append_flag(cur_flags_json, af)
        t_conn.execute(
            """
            UPDATE form_02_summary
               SET income_current_year = ?,
                   total_income = ?,
                   total_expense = ?,
                   carry_over_next = ?,
                   dues_amount = ?,
                   donation_individual = ?,
                   donation_corp = ?,
                   donation_political_org = ?,
                   donation_anonymous = ?,
                   donation_subtotal = ?,
                   donation_total = ?,
                   business_income_total = ?,
                   loan_income_total = ?,
                   grant_income_total = ?,
                   other_income_total = ?,
                   confidence_flags = ?
             WHERE report_uid = ?
            """,
            (
                f2.get("income_current_year"),
                f2.get("total_income"),
                f2.get("total_expense"),
                f2.get("carry_over_next"),
                f2.get("dues_amount"),
                f2.get("donation_individual"),
                f2.get("donation_corp"),
                f2.get("donation_political_org"),
                f2.get("donation_anonymous"),
                f2.get("donation_subtotal"),
                f2.get("donation_total"),
                f2.get("business_income_total"),
                f2.get("loan_income_total"),
                f2.get("grant_income_total"),
                f2.get("other_income_total"),
                cur_flags_json,
                report_uid,
            ),
        )
    return actions


def _compute_income_form_total(t_conn: sqlite3.Connection, table_name: str, report_uid: int) -> Tuple[int, bool]:
    """Compute income form total (use detail+other_aggregate sum unless an authoritative valid total > detail sum)."""
    rows = t_conn.execute(
        f"SELECT row_kind, amount FROM {table_name} WHERE report_uid = ?",
        (report_uid,),
    ).fetchall()
    if not rows:
        return 0, False
    det_sum = sum(
        int(r["amount"])
        for r in rows
        if r["row_kind"] in ("detail", "other_aggregate") and r["amount"] is not None
    )
    tot_vals = [
        int(r["amount"])
        for r in rows
        if r["row_kind"] == "total" and r["amount"] is not None and 0 <= int(r["amount"]) < 100_000_000_000
    ]
    if tot_vals:
        tot_max = max(tot_vals)
        if det_sum == 0 or tot_max > det_sum:
            return tot_max, True
    if det_sum > 0:
        return det_sum, True
    sub_vals = [int(r["amount"]) for r in rows if r["row_kind"] == "page_subtotal" and r["amount"] is not None]
    if sub_vals:
        return sum(sub_vals), True
    return 0, True


def repair_income_detail_forms_from_raw(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> int:
    """Recover misclassified total rows and NULL-amount detail rows in form_03..06 from stored raw_text."""
    from .forms import (
        extract_row_amount_candidates,
        join_split_amount_cells,
        parse_form_detail_grid,
    )

    repaired = 0
    f2_inc_row = t_conn.execute(
        "SELECT income_current_year FROM form_02_summary WHERE report_uid = ?",
        (report_uid,),
    ).fetchone()
    cur_inc_val = _clean_val(f2_inc_row["income_current_year"]) if f2_inc_row is not None else None
    specs = (
        (3, "form_03_business_income", "business_type"),
        (4, "form_04_loans", "lender_name_raw"),
        (5, "form_05_grant_income", "grantor_name_raw"),
        (6, "form_06_other_income", "summary_text"),
    )
    for form_no, tbl_name, name_col in specs:
        date_sel = "date_str" if form_no == 5 else "NULL AS date_str"
        rows = t_conn.execute(
            f"SELECT id, row_kind, {name_col} AS nm, amount, {date_sel}, raw_text FROM {tbl_name} WHERE report_uid = ? ORDER BY page_no, row_index, id",
            (report_uid,),
        ).fetchall()
        for r in rows:
            rid = int(r["id"])
            rk = str(r["row_kind"] or "detail")
            nm_comp = re.sub(r"[\s\|｜\(\)（）\[\]]+", "", unicodedata.normalize("NFKC", str(r["nm"] or "")))
            raw_t = str(r["raw_text"] or "").strip()

            # 1) Remove leaked column/section header rows (e.g. '号番行 | 借 入 先 | ...', '(5)本部又は支部から供与された交付')
            if nm_comp in ("号番行", "行番号", "項目", "事業の種類", "借入先", "摘要") or (
                re.match(r"^(?:[3-6]|\([3-6]\))", unicodedata.normalize("NFKC", str(r["nm"] or "")).strip())
                and any(kw in nm_comp for kw in ("機関紙誌", "借入金", "本部又は支部", "その他の収入"))
            ):
                t_conn.execute(f"DELETE FROM {tbl_name} WHERE id = ?", (rid,))
                repaired += 1
                continue

            if not raw_t:
                continue

            # 2) Reclassify leaked 合計/小計 rows stored as detail, and re-parse truncated total amount
            first_tok = re.sub(r"[\s\|｜\(\)（）\[\]]+", "", unicodedata.normalize("NFKC", raw_t.split(" | ")[0]))
            if rk == "detail" and (
                nm_comp in ("合計", "総計", "計", "合")
                or first_tok in ("合計", "総計", "合")
            ):
                cells = [p.strip() for p in raw_t.split(" | ") if p.strip()]
                new_tot = join_split_amount_cells(cells[1:], allow_zero=True) if len(cells) > 1 else r["amount"]
                if new_tot is None and len(cells) > 1:
                    c_tot = extract_row_amount_candidates(cells[1:], allow_zero=True, include_summary_trims=False)
                    new_tot = c_tot[0] if c_tot else r["amount"]
                t_conn.execute(
                    f"UPDATE {tbl_name} SET row_kind = 'total', amount = ? WHERE id = ?",
                    (new_tot if new_tot is not None else r["amount"], rid),
                )
                repaired += 1
                continue

            if rk == "detail" and (
                nm_comp in ("この頁の小計", "この頁計", "この計", "小計")
                or first_tok in ("この頁の小計", "この頁計", "この計", "小計")
            ):
                t_conn.execute(f"UPDATE {tbl_name} SET row_kind = 'page_subtotal' WHERE id = ?", (rid,))
                repaired += 1
                continue

            # 2b) Separate split-box amount+date concatenation on form_05_grant_income & western YYYY/MM/DD leading '20'
            if form_no == 5 and rk == "detail" and "|" in raw_t:
                rec_s = _extract_split_amount_date_from_raw(
                    raw_t,
                    _clean_val(r["amount"]),
                    None,
                    None,
                    existing_date_str=r["date_str"],
                )
                if rec_s is not None:
                    true_amt_s, rec_dstr_s, rec_diso_s, _old_lbl_s = rec_s
                    t_conn.execute(
                        f"UPDATE {tbl_name} SET amount = ?, date_str = COALESCE(date_str, ?), date_iso = COALESCE(date_iso, ?) WHERE id = ?",
                        (true_amt_s, rec_dstr_s, rec_diso_s, rid),
                    )
                    repaired += 1
                    continue
            if rk == "detail" and "|" in raw_t:
                rec_w = _extract_western_date_split_from_raw(
                    raw_t,
                    _clean_val(r["amount"]),
                    existing_date_str=r["date_str"],
                )
                if rec_w is not None:
                    true_amt_w, rec_dstr_w, rec_diso_w = rec_w
                    if form_no == 5:
                        t_conn.execute(
                            f"UPDATE {tbl_name} SET amount = ?, date_str = ?, date_iso = COALESCE(?, date_iso) WHERE id = ?",
                            (true_amt_w, rec_dstr_w, rec_diso_w, rid),
                        )
                    else:
                        t_conn.execute(
                            f"UPDATE {tbl_name} SET amount = ? WHERE id = ?",
                            (true_amt_w, rid),
                        )
                    repaired += 1
                    continue

            # 2c) Clear blank/strikethrough box noise rows inflating detail totals (>= 100M with zero meaningful name)
            cur_r_amt_chk = _clean_val(r["amount"])
            norm_rt_chk = unicodedata.normalize("NFKC", raw_t)
            if (
                rk in ("detail", "other_aggregate")
                and cur_r_amt_chk is not None
                and cur_r_amt_chk >= 100_000_000
                and re.search(r"\b(?:19[89]|10\.00|20\.00)\b|\$1|一一", norm_rt_chk)
            ):
                nm_meaningful = re.sub(
                    r"(?:\([3-6]\)|[0-9一二三四五六七八九十―\-ー\s\|｜\.・,、。]|その他の収入|事業の種類|借入先|交付者|摘要|備考|小計|合計)+",
                    "",
                    unicodedata.normalize("NFKC", str(r["nm"] or "")),
                )
                if not nm_meaningful:
                    t_conn.execute(
                        f"UPDATE {tbl_name} SET amount = NULL WHERE id = ?",
                        (rid,),
                    )
                    repaired += 1
                    continue

            # 3) Recover NULL-amount or ratio-inflated/noisy detail rows via deterministic parser
            norm_rt_row = unicodedata.normalize("NFKC", raw_t)
            cur_r_amt = _clean_val(r["amount"])
            is_corrupted_nonnull = (
                rk in ("detail", "other_aggregate", "total")
                and cur_r_amt is not None
                and (
                    cur_r_amt == 100_100_100
                    or (cur_inc_val is not None and cur_inc_val > 0 and cur_r_amt > cur_inc_val and cur_r_amt >= 1_000_000)
                    or bool(re.search(r"(\d{3}),\s*\1,\s*\d{2,3}|\b(?:0|1|10),\s*00\b|\b10\.00\b", norm_rt_row))
                )
            )
            if rk in ("detail", "other_aggregate") and cur_r_amt is None:
                if (
                    not nm_comp
                    or re.fullmatch(r"\(\d+\)[^0-9]*", nm_comp)
                    or nm_comp in ("該当なし", "該当無し")
                ):
                    continue
                grid = [[(p.strip(), 0.9) for p in raw_t.split(" | ") if p.strip()]]
                parsed, _ = parse_form_detail_grid(form_no, grid)
                cand_val: Optional[int] = None
                if parsed and parsed[0].get("amount_candidates"):
                    cand_val = int(parsed[0]["amount_candidates"][0])
                elif len(grid[0]) >= 2:
                    c_row = extract_row_amount_candidates([c[0] for c in grid[0][1:]], allow_zero=(rk == "other_aggregate"), include_summary_trims=False)
                    if c_row:
                        cand_val = int(c_row[0])
                if cand_val is not None and 0 < cand_val < 10_000_000_000:
                    t_conn.execute(f"UPDATE {tbl_name} SET amount = ? WHERE id = ?", (cand_val, rid))
                    repaired += 1
            elif is_corrupted_nonnull and cur_r_amt is not None:
                cells_raw = [p.strip() for p in norm_rt_row.split(" | ") if p.strip()]
                if cur_r_amt == 100_100_100 and re.search(r"100\s*\|\s*100\s*\|\s*100", norm_rt_row):
                    t_conn.execute(f"UPDATE {tbl_name} SET amount = NULL WHERE id = ?", (rid,))
                    repaired += 1
                    continue
                if form_no == 6 and len(cells_raw) >= 2 and re.fullmatch(r"(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])", cells_raw[-1]):
                    cells_raw = cells_raw[:-1]
                tail_cells = cells_raw[1:] if len(cells_raw) >= 2 else cells_raw
                j_clean = join_split_amount_cells(tail_cells, allow_zero=(rk == "other_aggregate"))
                c_all = extract_row_amount_candidates(tail_cells, allow_zero=(rk == "other_aggregate"), include_summary_trims=False)
                # Prefer candidates strictly smaller than cur_r_amt (and <= cur_inc_val when positive)
                if j_clean is not None and j_clean < cur_r_amt and (cur_inc_val is None or cur_inc_val <= 0 or j_clean <= cur_inc_val):
                    best_v: Optional[int] = int(j_clean)
                else:
                    smaller = [
                        int(v) for v in c_all
                        if 0 <= int(v) < cur_r_amt and (cur_inc_val is None or cur_inc_val <= 0 or int(v) <= cur_inc_val)
                    ]
                    best_v = smaller[0] if smaller else None
                if best_v is not None and best_v != cur_r_amt:
                    t_conn.execute(f"UPDATE {tbl_name} SET amount = ? WHERE id = ?", (best_v, rid))
                    repaired += 1
    return repaired


def validate_income_breakdown_consistency(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Backfill form_02 income category totals from forms 03/04/05/06 and verify sum == income_current_year."""
    f2_row = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f2_row is None:
        return []
    f2 = dict(f2_row)
    actions: List[Dict[str, Any]] = []
    cur_inc = _clean_val(f2.get("income_current_year"))
    has_any_income_detail_form = False
    updated_cols: Dict[str, int] = {}

    for col_name, tbl_name in (
        ("business_income_total", "form_03_business_income"),
        ("loan_income_total", "form_04_loans"),
        ("grant_income_total", "form_05_grant_income"),
        ("other_income_total", "form_06_other_income"),
    ):
        tbl_sum, has_rows = _compute_income_form_total(t_conn, tbl_name, report_uid)
        if has_rows:
            has_any_income_detail_form = True
        cur_val = _clean_val(f2.get(col_name))
        if cur_val is None and has_rows:
            # Never backfill corrupted OCR detail sums (e.g. 163B/400B concatenations) that exceed impossible bounds
            if tbl_sum >= 100_000_000_000:
                continue
            if cur_inc is not None and (
                (int(cur_inc) < 1_000_000_000 and tbl_sum >= 1_000_000_000)
                or (int(cur_inc) < 100_000_000 and tbl_sum >= 100_000_000)
                or (tbl_sum >= 10_000_000_000 and tbl_sum > max(int(cur_inc), 0))
            ):
                continue
            f2[col_name] = tbl_sum
            updated_cols[col_name] = tbl_sum
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": col_name,
                "old_value": None,
                "new_value": tbl_sum,
                "reason": f"synced_from_{tbl_name}",
            })
        elif cur_val is not None and cur_val != tbl_sum and has_rows and int(cur_val) >= 1_000_000_000 and 0 <= tbl_sum < 1_000_000_000:
            f2[col_name] = tbl_sum
            updated_cols[col_name] = tbl_sum
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": col_name,
                "old_value": cur_val,
                "new_value": tbl_sum,
                "reason": f"repaired_outlier_from_{tbl_name}",
            })
        elif (
            cur_val is not None
            and cur_val != tbl_sum
            and has_rows
            and cur_inc is not None
            and int(cur_inc) > 0
            and int(cur_val) > int(cur_inc)
            and 0 <= tbl_sum <= int(cur_inc)
        ):
            f2[col_name] = tbl_sum
            updated_cols[col_name] = tbl_sum
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": col_name,
                "old_value": cur_val,
                "new_value": tbl_sum,
                "reason": f"repaired_ratio_outlier_from_{tbl_name}",
            })
        elif cur_val is not None and cur_val != tbl_sum and tbl_sum > 0 and cur_inc is not None:
            other_known = (
                int(_clean_val(f2.get("dues_amount")) or 0)
                + int(_clean_val(f2.get("donation_total")) or _clean_val(f2.get("donation_subtotal")) or 0)
                + sum(
                    int(_clean_val(f2.get(c)) or 0)
                    for c in ("business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
                    if c != col_name
                )
            )
            if (other_known + tbl_sum) == int(cur_inc) or (
                cur_val == 0 and abs((other_known + tbl_sum) - int(cur_inc)) < abs(other_known - int(cur_inc))
            ):
                f2[col_name] = tbl_sum
                updated_cols[col_name] = tbl_sum
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col_name,
                    "old_value": cur_val,
                    "new_value": tbl_sum,
                    "reason": f"repaired_from_{tbl_name}",
                })

    if not has_any_income_detail_form:
        f7_has = t_conn.execute("SELECT 1 FROM form_07_donations WHERE report_uid = ? LIMIT 1", (report_uid,)).fetchone()
        if f7_has is not None:
            has_any_income_detail_form = True

    don_tot = _clean_val(f2.get("donation_total"))
    if don_tot is None:
        don_sub = _clean_val(f2.get("donation_subtotal"))
        don_anon = _clean_val(f2.get("donation_anonymous"))
        if don_sub is not None:
            don_tot = int(don_sub) + int(don_anon or 0)
        elif any(_clean_val(f2.get(k)) is not None for k in ("donation_individual", "donation_corp", "donation_political_org")):
            don_tot = (
                sum(int(_clean_val(f2.get(k)) or 0) for k in ("donation_individual", "donation_corp", "donation_political_org"))
                + int(don_anon or 0)
            )

    breakdown_vals = [
        _clean_val(f2.get("dues_amount")),
        _clean_val(f2.get("business_income_total")),
        _clean_val(f2.get("loan_income_total")),
        _clean_val(f2.get("grant_income_total")),
        _clean_val(f2.get("other_income_total")),
        don_tot,
    ]
    any_comp_known = any(v is not None for v in breakdown_vals)
    calc_income = sum(int(v or 0) for v in breakdown_vals)

    flags_json = _strip_flags_by_prefix(f2.get("confidence_flags"), ("INCOME_BREAKDOWN_MISMATCH",))
    if cur_inc is not None and calc_income != int(cur_inc):
        dues_v = _clean_val(f2.get("dues_amount"))
        prev_co = _clean_val(f2.get("carry_over_prev"))
        tot_inc_v = _clean_val(f2.get("total_income"))
        carryover_verified = (
            prev_co is None
            or tot_inc_v is None
            or (int(prev_co) + int(cur_inc) == int(tot_inc_v))
        )
        if (
            dues_v is not None
            and 0 < int(dues_v) < 1000
            and int(_clean_val(f2.get("dues_member_count")) or 0) == 0
            and carryover_verified
            and (calc_income - int(dues_v)) == int(cur_inc)
        ):
            f2["dues_amount"] = 0
            updated_cols["dues_amount"] = 0
            calc_income = int(cur_inc)
            flags_json = _append_flag(flags_json, f"AUTO_REPAIRED_NOISE_DUES_ZEROED:{int(dues_v)}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "dues_amount",
                "old_value": int(dues_v),
                "new_value": 0,
                "reason": "spurious_lt1000_dues_cleared_by_exact_income_breakdown",
            })

    if cur_inc is not None and (any_comp_known or (int(cur_inc) > 0 and has_any_income_detail_form)):
        if calc_income != int(cur_inc):
            mismatch_flag = f"INCOME_BREAKDOWN_MISMATCH:calc={calc_income},income={int(cur_inc)},diff={calc_income - int(cur_inc)}"
            flags_json = _append_flag(flags_json, mismatch_flag)
            if f2.get("job_id") is not None:
                t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(f2["job_id"]),))

    if updated_cols or flags_json != f2_row["confidence_flags"]:
        set_parts = [f"{col} = ?" for col in updated_cols] + ["confidence_flags = ?"]
        params: List[Any] = list(updated_cols.values()) + [flags_json, report_uid]
        t_conn.execute(f"UPDATE form_02_summary SET {', '.join(set_parts)} WHERE report_uid = ?", params)
    return actions


_DETAIL_DATE_STOP_RE = re.compile(
    r"^(?:R\.?\s*[5-8](?:[/\.\-\s]+\d{1,2}(?:[/\.\-\s]+\d{1,2})?)?|令和|H\.?\d{1,2}[/\.\-]|[5-8]\.\s*\d{1,2}\.\s*\d{1,2}|202\d[/\.\-]\d{1,2}[/\.\-]\d{1,2}|\d{1,2}\s*/\s*\d{1,2}|〃+)$",
    re.IGNORECASE,
)


def _recover_corrupted_detail_amount_from_raw(
    raw_text: Optional[str],
    cur_amt: int,
    eff_max: int,
) -> Optional[int]:
    """Deterministically recover true detail amount from raw_text for split-date, PARSEQ-stutter, or doubled-token outliers."""
    amt_str = str(int(cur_amt))
    if not raw_text:
        return None
    norm_rt = unicodedata.normalize("NFKC", str(raw_text))

    # 0) Comma-grouped trailing 4..5-zero inflation typo (e.g. '8,000,00000' -> 8,000,000; '4,400,00000' -> 4,400,000)
    for m_z5 in re.finditer(r"(\d{1,3}(?:\s*,\s*\d{3})*)\s*,\s*0{4,5}(?!\d)", norm_rt):
        cand_z5 = re.sub(r"[,\s]", "", m_z5.group(1)) + "000"
        if cand_z5.isdigit():
            zv = int(cand_z5)
            if 0 < zv < cur_amt and zv <= eff_max:
                return zv

    # 1) PARSEQ 3-digit comma group stutter (e.g. '953,839,839' -> 953839, '1,288,413,413' -> 1288413, '11,536,536,883' -> 11536883)
    for m_c in re.finditer(r"(\d{1,3}(?:,\s*\d{3}){2,4})", norm_rt):
        grps = [re.sub(r"\s+", "", g) for g in m_c.group(1).split(",")]
        for i in range(len(grps) - 1):
            if grps[i] == grps[i + 1] and len(grps[i]) == 3 and grps[i] != "000":
                collapsed = "".join(grps[:i] + grps[i + 1 :]).lstrip("0")
                if collapsed.isdigit():
                    cv = int(collapsed)
                    if 0 < cv < cur_amt and cv <= eff_max:
                        return cv

    # 2) Exact doubled token in cell or digits (e.g. '260745 260745' -> 260745, '260745260745' -> 260745)
    if len(amt_str) >= 8 and len(amt_str) % 2 == 0:
        half_k = len(amt_str) // 2
        if amt_str[:half_k] == amt_str[half_k:]:
            hv = int(amt_str[:half_k])
            if 0 < hv < cur_amt and hv <= eff_max:
                return hv

    # 3) Cell-split pre-date digit-box extraction (stop before explicit date / '〃', or strip trailing (era, mo, dy) / (era, mmdd) / (mo, dy) boxes)
    cells = [c.strip() for c in norm_rt.split("|") if c.strip()]
    if len(cells) >= 2:
        box_runs: List[List[str]] = []
        cur_run: List[str] = []
        for idx_c, cell in enumerate(cells):
            if idx_c == 0 and len(cells) >= 2 and re.search(r"[\u3040-\u9fffA-Za-z]", cells[1]) and re.fullmatch(r"\d{1,3}", cell):
                continue
            if cell in ("十億", "百万", "千円", "千", "万", "円"):
                continue
            if _DETAIL_DATE_STOP_RE.match(cell):
                if cur_run:
                    box_runs.append(cur_run)
                break
            if (
                len(cur_run) >= 2
                and re.fullmatch(r"[5678]\s+(1[0-2]|0?[1-9])\s+(3[01]|[12]\d|0?[1-9])", cell)
                and idx_c + 1 < len(cells)
                and re.search(r"[\u4e00-\u9fff]", cells[idx_c + 1])
            ):
                box_runs.append(cur_run)
                break
            c_clean = re.sub(r"[\s+$¥￥]+", "", cell)
            c_clean = re.sub(r"[\.,]+$", "", c_clean)
            if re.fullmatch(r"\d{1,3}", c_clean):
                cur_run.append(c_clean)
            else:
                if cur_run:
                    box_runs.append(cur_run)
                    cur_run = []
        if cur_run:
            box_runs.append(cur_run)

        for run in box_runs:
            if not run:
                continue
            joined_all = "".join(run).lstrip("0")
            # Case 3a: explicit stop at date / ditto cell already isolated pure amount boxes (e.g. '8 1 6 | 4 4 0. | 7. 7. 3' -> ['816', '440'])
            if len(run) >= 2 and joined_all and amt_str.startswith(joined_all):
                jv = int(joined_all)
                if 100 <= jv < cur_amt and jv <= eff_max and len(amt_str) - len(joined_all) >= 2:
                    return jv
            # Case 3b: trailing 3-cell date (era 5..8, mo 1..12, dy 1..31) or 2-cell (era 5..8, mo|mmdd) or 2-cell (mo, dy)
            for trim_k in (3, 2):
                if len(run) <= trim_k + 1:
                    continue
                tail = run[-trim_k:]
                is_dt_tail = False
                if trim_k == 3 and tail[0] in ("5", "6", "7", "8") and 1 <= int(tail[1]) <= 12 and 1 <= int(tail[2]) <= 31:
                    is_dt_tail = True
                elif trim_k == 2 and tail[0] in ("5", "6", "7", "8") and 1 <= int(tail[1]) <= 1231:
                    is_dt_tail = True
                elif trim_k == 2 and 1 <= int(tail[0]) <= 12 and 1 <= int(tail[1]) <= 31:
                    is_dt_tail = True
                if is_dt_tail:
                    pref_digits = "".join(run[:-trim_k]).lstrip("0")
                    if pref_digits and amt_str.startswith(pref_digits):
                        pv = int(pref_digits)
                        if 100 <= pv < cur_amt and pv <= eff_max:
                            return pv
    return None


def repair_and_sanitize_detail_outliers(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Repair recoverable split-date/stutter detail outliers or NULL out physically impossible amounts (> cap)."""
    f2_row = t_conn.execute("SELECT income_current_year, total_expense FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f13_row = t_conn.execute("SELECT expense_grand_total FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    br_row = t_conn.execute("SELECT report_group_key FROM base_reports WHERE report_uid = ?", (report_uid,)).fetchone()
    pref_code = "00"
    if br_row is not None and br_row["report_group_key"] and "|" in str(br_row["report_group_key"]):
        pref_code = str(br_row["report_group_key"]).split("|")[1]
    is_pref = (pref_code != "00")

    inc_cap = _clean_val(f2_row["income_current_year"]) if f2_row is not None else None
    exp_cap = _clean_val(f2_row["total_expense"]) if f2_row is not None else None
    if exp_cap is None and f13_row is not None:
        exp_cap = _clean_val(f13_row["expense_grand_total"])

    table_specs: Tuple[Tuple[str, bool], ...] = (
        ("form_03_business_income", True),
        ("form_04_loans", True),
        ("form_05_grant_income", True),
        ("form_06_other_income", True),
        ("form_07_donations", True),
        ("form_11_party_payments", True),
        ("form_12_party_mediation", True),
        ("form_14_ordinary_expenses", False),
        ("form_15_political_expenses", False),
        ("form_16_grants_detail", False),
    )

    actions: List[Dict[str, Any]] = []
    for tbl_name, is_inc in table_specs:
        cap = inc_cap if is_inc else exp_cap
        eff_max = int(cap) if (cap is not None and int(cap) > 0) else (100_000_000 if is_pref else 1_000_000_000)
        extra_sel = "donor_category, occupation_raw" if tbl_name == "form_07_donations" else "NULL AS donor_category, NULL AS occupation_raw"
        rows = t_conn.execute(
            f"""
            SELECT id, job_id, row_kind, amount, raw_text, confidence_flags, {extra_sel}
            FROM {tbl_name}
            WHERE report_uid = ?
              AND row_kind IN ('detail', 'other_aggregate')
              AND amount IS NOT NULL
              AND (
                  amount >= 10000000000
                  OR (? IS NOT NULL AND amount > ? AND amount >= 10000000)
                  OR (? = 1 AND (? IS NULL OR ? <= 0) AND amount >= 300000000)
                  OR (? IS NULL AND amount >= 100000000 AND raw_text LIKE '(%)%' AND raw_text NOT LIKE '%R[5-8]%' AND raw_text NOT LIKE '%202%')
                  OR (? = 'form_07_donations' AND amount >= 100000000)
                  OR (amount >= 40000000 AND (raw_text LIKE '%00000%' OR (raw_text LIKE '%|%' AND (raw_text LIKE '%.%.%' OR raw_text LIKE '%| 7.%' OR raw_text LIKE '%| 6.%'))))
              )
            """,
            (report_uid, cap, cap if cap is not None else 0, 1 if is_pref else 0, cap, cap if cap is not None else 0, cap, tbl_name),
        ).fetchall()
        for r in rows:
            cur_amt = int(r["amount"])
            is_ind_gt_limit = bool(
                tbl_name == "form_07_donations"
                and r["row_kind"] == "detail"
                and cur_amt >= 100_000_000
                and (r["donor_category"] == "個人" or bool(str(r["occupation_raw"] or "").strip()))
            )
            is_leaked_f13_hdr = bool(
                cap is None
                and cur_amt >= 100_000_000
                and tbl_name in ("form_14_ordinary_expenses", "form_15_political_expenses")
                and re.match(r"^\(\d+\)\s*(?:人件費|光熱水費|備品|事務所費|組織活動|選挙関係|機関紙誌|調査研究|寄附|その他)", unicodedata.normalize("NFKC", str(r["raw_text"] or "")).strip())
            )
            within_cap = (cur_amt <= eff_max and cur_amt < 10_000_000_000) or (cap is not None and int(cap) > 0 and cur_amt <= int(cap))
            is_recover_only = (not is_leaked_f13_hdr and not is_ind_gt_limit and within_cap)
            row_eff_max = min(eff_max, 20_000_000) if is_ind_gt_limit else eff_max
            rec_val = None if is_leaked_f13_hdr else _recover_corrupted_detail_amount_from_raw(r["raw_text"], cur_amt, row_eff_max)
            if is_ind_gt_limit and rec_val is None:
                continue
            if is_recover_only and (rec_val is None or rec_val == cur_amt):
                continue
            if rec_val is not None and rec_val != cur_amt:
                new_flags = _append_flag(r["confidence_flags"], f"AUTO_REPAIRED_DETAIL_OUTLIER:{cur_amt}->{rec_val}")
                t_conn.execute(
                    f"UPDATE {tbl_name} SET amount = ?, confidence_flags = ? WHERE id = ?",
                    (rec_val, new_flags, int(r["id"])),
                )
                actions.append({
                    "report_uid": report_uid,
                    "table_name": tbl_name,
                    "column_name": "amount(detail_outlier_repaired)",
                    "old_value": cur_amt,
                    "new_value": rec_val,
                    "reason": "detail_outlier_recovered_from_raw",
                })
            else:
                new_flags = _append_flag(r["confidence_flags"], f"OUTLIER_DETAIL_IMPOSSIBLE_CLEARED:{cur_amt}")
                t_conn.execute(
                    f"UPDATE {tbl_name} SET amount = NULL, confidence_flags = ? WHERE id = ?",
                    (new_flags, int(r["id"])),
                )
                if r["job_id"] is not None:
                    t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(r["job_id"]),))
                actions.append({
                    "report_uid": report_uid,
                    "table_name": tbl_name,
                    "column_name": "amount(detail_outlier_cleared)",
                    "old_value": cur_amt,
                    "new_value": None,
                    "reason": "detail_outlier_exceeds_cap_unrecoverable",
                })
    return actions


def sanitize_form02_impossible_amounts(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Null out physically/accountingly impossible OCR amounts in form_02_summary and flag for review."""
    f2_row = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f2 = dict(f2_row) if f2_row is not None else {}
    br_row = t_conn.execute("SELECT report_group_key FROM base_reports WHERE report_uid = ?", (report_uid,)).fetchone()
    pref_code: Optional[str] = None
    if br_row is not None and br_row["report_group_key"]:
        parts_gk = str(br_row["report_group_key"]).split("|")
        if len(parts_gk) >= 2:
            pref_code = parts_gk[1]
    is_pref = (pref_code is not None and pref_code != "00")
    actions: List[Dict[str, Any]] = []
    tot_exp = _clean_val(f2.get("total_expense"))
    if f2_row is not None:
        cur_inc = _clean_val(f2.get("income_current_year"))
        tot_inc_v = _clean_val(f2.get("total_income"))
        prev_co_v = _clean_val(f2.get("carry_over_prev"))
        next_co_v = _clean_val(f2.get("carry_over_next"))
        identities_valid = (
            tot_inc_v is not None
            and prev_co_v is not None
            and cur_inc is not None
            and tot_exp is not None
            and next_co_v is not None
            and int(tot_inc_v) >= 0
            and int(prev_co_v) >= 0
            and int(cur_inc) >= 0
            and int(tot_exp) >= 0
            and int(next_co_v) >= 0
            and (int(prev_co_v) + int(cur_inc) == int(tot_inc_v))
            and (int(tot_inc_v) - int(tot_exp) == int(next_co_v))
        )
        cur_inc_lt_1b = (cur_inc is not None and 0 <= int(cur_inc) < 1_000_000_000) or (is_pref and cur_inc is None)
        cur_inc_lt_500m_known = is_pref and (cur_inc is not None and 0 <= int(cur_inc) < 500_000_000)
        tot_exp_lt_1b = (tot_exp is not None and 0 <= int(tot_exp) < 1_000_000_000) or (is_pref and tot_exp is None)
        tot_exp_lt_500m_known = is_pref and (tot_exp is not None and 0 <= int(tot_exp) < 500_000_000)
        donation_cols = (
            "donation_individual",
            "donation_specified",
            "donation_corp",
            "donation_political_org",
            "donation_subtotal",
            "donation_mediated",
            "donation_anonymous",
            "donation_total",
        )
        other_income_cols = (
            "dues_amount",
            "business_income_total",
            "loan_income_total",
            "grant_income_total",
            "other_income_total",
        )
        expense_cols = (
            "ordinary_expense_total",
            "exp_personnel",
            "exp_utility",
            "exp_supplies",
            "exp_office",
            "political_expense_total",
            "exp_org_activity",
            "exp_election",
            "exp_business_total",
            "exp_business_media",
            "exp_business_pr",
            "exp_business_party",
            "exp_business_other",
            "exp_research",
            "exp_grants",
            "exp_other",
        )
        core5_cols = (
            "total_income",
            "carry_over_prev",
            "income_current_year",
            "total_expense",
            "carry_over_next",
        )
        target_cols = donation_cols + other_income_cols + expense_cols + core5_cols
        upd_cols: Dict[str, Any] = {}
        flags = f2.get("confidence_flags")
        for col in target_cols:
            val = _clean_val(f2.get(col))
            if val is None:
                continue
            iv = int(val)
            reason = None
            if col in donation_cols:
                if iv >= 10_000_000_000:
                    reason = "f02_field_ge_10B_yen"
                elif iv >= 1_000_000_000 and cur_inc_lt_1b:
                    reason = "f02_field_ge_1B_exceeds_sub1B_income"
                elif iv >= 500_000_000 and (cur_inc_lt_500m_known or (is_pref and cur_inc is None and not identities_valid)):
                    reason = "f02_pref_field_ge_500M_exceeds_income"
                elif iv >= 100_000_000 and cur_inc is not None and int(cur_inc) == 0 and (
                    (tot_inc_v is not None and int(tot_inc_v) == 0)
                    or (prev_co_v is not None and tot_inc_v is not None and int(prev_co_v) == int(tot_inc_v))
                ):
                    reason = "f02_field_ge_100M_when_verified_zero_income"
            elif col in other_income_cols:
                if iv >= 100_000_000_000:
                    reason = "f02_field_ge_100B_yen"
                elif iv >= 10_000_000_000 and (cur_inc is None or iv > int(cur_inc)):
                    reason = "f02_field_ge_10B_exceeds_income"
                elif iv >= 1_000_000_000 and cur_inc_lt_1b:
                    reason = "f02_field_ge_1B_exceeds_sub1B_income"
                elif iv >= 500_000_000 and (cur_inc_lt_500m_known or (is_pref and cur_inc is None and not identities_valid)):
                    reason = "f02_pref_field_ge_500M_exceeds_income"
                elif iv >= 100_000_000 and cur_inc is not None and int(cur_inc) == 0 and (
                    (tot_inc_v is not None and int(tot_inc_v) == 0)
                    or (prev_co_v is not None and tot_inc_v is not None and int(prev_co_v) == int(tot_inc_v))
                ):
                    reason = "f02_field_ge_100M_when_verified_zero_income"
            elif col in expense_cols:
                if iv >= 100_000_000_000:
                    reason = "f02_expense_ge_100B_yen"
                elif iv >= 10_000_000_000 and (tot_exp is None or iv > int(tot_exp)):
                    reason = "f02_expense_ge_10B_exceeds_expense"
                elif iv >= 1_000_000_000 and tot_exp_lt_1b:
                    reason = "f02_expense_ge_1B_exceeds_sub1B_expense"
                elif iv >= 500_000_000 and (tot_exp_lt_500m_known or (is_pref and tot_exp is None and not identities_valid)):
                    reason = "f02_pref_expense_ge_500M_exceeds_expense"
            elif col in core5_cols:
                if iv >= 100_000_000_000:
                    reason = "f02_core5_ge_100B_yen"
                elif is_pref and iv >= 1_000_000_000 and not identities_valid:
                    reason = "f02_pref_core5_ge_1B_unverified"
            if reason is not None:
                upd_cols[col] = None
                flags = _append_flag(flags, f"OUTLIER_F02_IMPOSSIBLE_AMOUNT_CLEARED:{col}:{iv}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": f"{col}(outlier_cleared)",
                    "old_value": iv,
                    "new_value": None,
                    "reason": reason,
                })

        if upd_cols:
            set_sql = ", ".join(f"{c} = NULL" for c in upd_cols) + ", confidence_flags = ?"
            t_conn.execute(f"UPDATE form_02_summary SET {set_sql} WHERE report_uid = ?", (flags, report_uid))
            if f2.get("job_id") is not None:
                t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(f2["job_id"]),))

    # Sanitize form_13_expense_summary impossible outliers as well (>= 100B yen or >= 1B when f2 total_expense < 1B)
    f13_row = t_conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f13_row is not None:
        f13 = dict(f13_row)
        f13_upd: Dict[str, Any] = {}
        f13_flags = f13.get("confidence_flags")
        f13_tot_raw = _clean_val(f13.get("expense_grand_total"))
        f2_tot_clean = None if (f2_row is not None and "total_expense" in upd_cols) else tot_exp
        eff_tot_exp = f2_tot_clean if (f2_tot_clean is not None and int(f2_tot_clean) < 100_000_000_000) else f13_tot_raw
        eff_tot_exp_lt_1b = (eff_tot_exp is not None and 0 <= int(eff_tot_exp) < 1_000_000_000) or (is_pref and eff_tot_exp is None)
        eff_tot_exp_lt_500m = is_pref and (eff_tot_exp is None or 0 <= int(eff_tot_exp) < 500_000_000)
        f2_identities_ok = bool(f2_row is not None and identities_valid and "total_expense" not in upd_cols)
        f13_sub_cols = (
            "ordinary_expense_total", "exp_personnel", "exp_utility", "exp_supplies", "exp_office",
            "political_expense_total", "exp_org_activity", "exp_election",
            "exp_business_total", "exp_business_media", "exp_business_pr", "exp_business_party", "exp_business_other",
            "exp_research", "exp_grants", "exp_other",
        )
        for col13 in f13_sub_cols + ("expense_grand_total",):
            val13 = _clean_val(f13.get(col13))
            if val13 is None:
                continue
            iv13 = int(val13)
            r13 = None
            if iv13 >= 100_000_000_000:
                r13 = "f13_ge_100B_yen"
            elif col13 in f13_sub_cols and iv13 >= 10_000_000_000 and (eff_tot_exp is None or iv13 > int(eff_tot_exp)):
                r13 = "f13_sub_ge_10B_exceeds_expense"
            elif col13 in f13_sub_cols and eff_tot_exp_lt_1b and iv13 >= 1_000_000_000:
                r13 = "f13_sub_ge_1B_exceeds_sub1B_expense"
            elif col13 in f13_sub_cols and eff_tot_exp_lt_500m and iv13 >= 500_000_000:
                r13 = "f13_pref_sub_ge_500M_exceeds_expense"
            elif col13 == "expense_grand_total" and ((tot_exp is not None and 0 <= int(tot_exp) < 1_000_000_000) or (is_pref and tot_exp is None)) and iv13 >= 1_000_000_000:
                r13 = "f13_grand_ge_1B_exceeds_sub1B_f2_expense"
            elif is_pref and iv13 >= 1_000_000_000 and not f2_identities_ok:
                r13 = "f13_pref_ge_1B_unverified"
            if r13 is not None:
                f13_upd[col13] = None
                f13_flags = _append_flag(f13_flags, f"OUTLIER_F13_IMPOSSIBLE_AMOUNT_CLEARED:{col13}:{iv13}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_13_expense_summary",
                    "column_name": f"{col13}(outlier_cleared)",
                    "old_value": iv13,
                    "new_value": None,
                    "reason": r13,
                })
        # Clear duplicated half-column leak when ordinary_expense_total == political_expense_total >= 10M > total_expense
        o13_dup = _clean_val(f13.get("ordinary_expense_total"))
        p13_dup = _clean_val(f13.get("political_expense_total"))
        if (
            "ordinary_expense_total" not in f13_upd
            and "political_expense_total" not in f13_upd
            and o13_dup is not None
            and p13_dup is not None
            and int(o13_dup) == int(p13_dup) >= 10_000_000
            and eff_tot_exp is not None
            and (int(o13_dup) + int(p13_dup)) > 2 * max(int(eff_tot_exp), 1)
        ):
            for col13_dup in ("ordinary_expense_total", "political_expense_total"):
                iv_dup = int(f13[col13_dup])
                f13_upd[col13_dup] = None
                f13_flags = _append_flag(f13_flags, f"OUTLIER_F13_DUPLICATED_HALF_CLEARED:{col13_dup}:{iv_dup}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_13_expense_summary",
                    "column_name": f"{col13_dup}(outlier_cleared)",
                    "old_value": iv_dup,
                    "new_value": None,
                    "reason": "f13_ord_eq_pol_duplicated_exceeds_expense",
                })
        if f13_upd:
            set_sql13 = ", ".join(f"{c} = NULL" for c in f13_upd) + ", confidence_flags = ?"
            t_conn.execute(f"UPDATE form_13_expense_summary SET {set_sql13} WHERE report_uid = ?", (f13_flags, report_uid))
    return actions


def reconcile_form02_and_form07_by_category(
    t_conn: sqlite3.Connection,
    report_uid: int,
) -> List[Dict[str, Any]]:
    """Run deterministic 5-check repairs and cross-form category reconciliation for a report."""
    actions: List[Dict[str, Any]] = []
    actions.extend(recover_form07_split_amount_date(t_conn, report_uid))
    actions.extend(reclassify_form07_leaked_subtotals(t_conn, report_uid))
    actions.extend(sanitize_form07_impossible_amounts(t_conn, report_uid))
    actions.extend(sanitize_form02_impossible_amounts(t_conn, report_uid))

    f2_row = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    if f2_row is None:
        return actions

    f2 = dict(f2_row)
    orig_vals = {
        k: _clean_val(f2.get(k))
        for k in (
            "donation_individual", "donation_corp", "donation_political_org",
            "donation_subtotal", "donation_anonymous", "donation_total",
        )
    }
    orig_flags = f2.get("confidence_flags")

    s7_by_cat = _load_s7_totals_by_category(t_conn, report_uid)
    repair_flags: List[str] = []

    cat_col_pairs = (
        ("個人", "donation_individual"),
        ("法人その他の団体", "donation_corp"),
        ("政治団体", "donation_political_org"),
    )

    # (a) Suppress form_07 other_aggregate blank-box OCR noise when detail already matches その2 category
    for cat, col in cat_col_pairs:
        s2_cat = _clean_val(f2.get(col))
        s7_det = s7_by_cat[cat]["detail"]
        s7_oth = s7_by_cat[cat]["other"]
        if s2_cat is not None and int(s2_cat) > 0 and s7_det == int(s2_cat) and 0 < s7_oth < 1000:
            oth_rows = t_conn.execute(
                """
                SELECT id, amount, confidence_flags
                FROM form_07_donations
                WHERE report_uid = ? AND donor_category = ? AND row_kind = 'other_aggregate' AND COALESCE(amount, 0) > 0
                """,
                (report_uid, cat),
            ).fetchall()
            for o_r in oth_rows:
                old_amt = int(o_r["amount"])
                new_f7_flags = _append_flag(o_r["confidence_flags"], f"NOISE_OTHER_AGGREGATE_ZEROED:{old_amt}")
                t_conn.execute(
                    "UPDATE form_07_donations SET amount = 0, confidence_flags = ? WHERE id = ?",
                    (new_f7_flags, int(o_r["id"])),
                )
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_07_donations",
                    "column_name": f"amount({cat},other_aggregate)",
                    "old_value": old_amt,
                    "new_value": 0,
                    "reason": "s7_detail == s2_category and 0 < s7_other < 1000",
                })
            if oth_rows:
                s7_by_cat[cat]["other"] = 0
                s7_by_cat[cat]["total"] = s7_det

    # (a-ext / W3_5) When form_02 passes C1 & C2 cleanly and その7 detail matches その2 category exactly, clear spurious other_aggregate
    _di0_a = int(_clean_val(f2.get("donation_individual")) or 0)
    _dc0_a = int(_clean_val(f2.get("donation_corp")) or 0)
    _dp0_a = int(_clean_val(f2.get("donation_political_org")) or 0)
    _ds_a = _clean_val(f2.get("donation_subtotal"))
    _da_a = _clean_val(f2.get("donation_anonymous"))
    _dt_a = _clean_val(f2.get("donation_total"))
    if (
        _ds_a is not None
        and int(_ds_a) > 0
        and (_di0_a + _dc0_a + _dp0_a) == int(_ds_a)
        and _dt_a is not None
        and (int(_ds_a) + int(_da_a or 0)) == int(_dt_a)
    ):
        for cat, col in cat_col_pairs:
            s2_cat = _clean_val(f2.get(col))
            s7_det = s7_by_cat[cat]["detail"]
            s7_oth = s7_by_cat[cat]["other"]
            if s2_cat is not None and int(s2_cat) > 0 and s7_det == int(s2_cat) and s7_oth > 0:
                oth_rows = t_conn.execute(
                    """
                    SELECT id, amount, confidence_flags
                    FROM form_07_donations
                    WHERE report_uid = ? AND donor_category = ? AND row_kind = 'other_aggregate' AND COALESCE(amount, 0) > 0
                    """,
                    (report_uid, cat),
                ).fetchall()
                for o_r in oth_rows:
                    old_amt = int(o_r["amount"])
                    new_f7_flags = _append_flag(o_r["confidence_flags"], f"NOISE_OTHER_AGGREGATE_ZEROED_DETAIL_EXACT:{old_amt}")
                    t_conn.execute(
                        "UPDATE form_07_donations SET amount = 0, confidence_flags = ? WHERE id = ?",
                        (new_f7_flags, int(o_r["id"])),
                    )
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_07_donations",
                        "column_name": f"amount({cat},other_aggregate)",
                        "old_value": old_amt,
                        "new_value": 0,
                        "reason": "W3_5_s2_c1c2_ok_and_s7_detail_eq_s2",
                    })
                if oth_rows:
                    s7_by_cat[cat]["other"] = 0
                    s7_by_cat[cat]["total"] = s7_det

    actions.extend(_dedup_form07_duplicate_pages_by_category(t_conn, report_uid, f2, s7_by_cat))
    actions.extend(_reconcile_form07_category_subset_sum(t_conn, report_uid, f2, s7_by_cat))

    s7_all = sum(s7_by_cat[c]["total"] for c in _FORM07_VALID_CATS)

    # Query form_09 once for anonymous-donation checks
    try:
        f9_cnt = t_conn.execute(
            "SELECT COUNT(*) FROM form_09_anonymous_donations WHERE report_uid = ?",
            (report_uid,),
        ).fetchone()[0]
    except sqlite3.OperationalError:
        f9_cnt = 0

    # (a1 / W3_6) Income == 0 verified by positive carry_over_prev == total_income and s7_all == 0 -> zero spurious donation noise
    cur_inc = _clean_val(f2.get("income_current_year"))
    prev_co = _clean_val(f2.get("carry_over_prev"))
    tot_inc = _clean_val(f2.get("total_income"))
    if (
        cur_inc is not None
        and int(cur_inc) == 0
        and prev_co is not None
        and tot_inc is not None
        and int(prev_co) > 0
        and int(prev_co) == int(tot_inc)
        and s7_all == 0
        and f9_cnt == 0
    ):
        for col in (
            "donation_individual", "donation_corp", "donation_political_org",
            "donation_subtotal", "donation_anonymous", "donation_total",
        ):
            v = _clean_val(f2.get(col))
            if v is not None and int(v) > 0:
                old_v = int(v)
                f2[col] = 0
                repair_flags.append(f"AUTO_REPAIRED_ZERO_INC_{col.upper()}:{old_v}->0")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col,
                    "old_value": old_v,
                    "new_value": 0,
                    "reason": "W3_6_zero_income_verified_by_carryover",
                })

    # (a1b / W3_2) Current-year income identity: other_inc + s7_all == income_current_year
    other_inc = sum(
        int(_clean_val(f2.get(k)) or 0)
        for k in ("dues_amount", "business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
    )
    if (
        cur_inc is not None
        and int(cur_inc) > 0
        and s7_all > 0
        and (other_inc + s7_all == int(cur_inc))
        and f9_cnt == 0
        and (prev_co is None or tot_inc is None or int(prev_co) + int(cur_inc) == int(tot_inc))
    ):
        desired_w32 = (
            ("donation_individual", s7_by_cat["個人"]["total"]),
            ("donation_corp", s7_by_cat["法人その他の団体"]["total"]),
            ("donation_political_org", s7_by_cat["政治団体"]["total"]),
            ("donation_subtotal", s7_all),
            ("donation_total", s7_all),
        )
        for col, target_v in desired_w32:
            cur_v = _clean_val(f2.get(col))
            if (int(cur_v) if cur_v is not None else 0) != target_v:
                f2[col] = target_v
                old_lbl = "NULL" if cur_v is None else str(int(cur_v))
                repair_flags.append(f"AUTO_REPAIRED_W3_2_{col.upper()}:{old_lbl}->{target_v}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col,
                    "old_value": cur_v,
                    "new_value": target_v,
                    "reason": "W3_2_other_inc_plus_s7_eq_cur_inc",
                })
        cur_anon = _clean_val(f2.get("donation_anonymous"))
        if cur_anon is not None and int(cur_anon) != 0:
            old_a = int(cur_anon)
            f2["donation_anonymous"] = 0
            repair_flags.append(f"AUTO_REPAIRED_W3_2_DONATION_ANONYMOUS:{old_a}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_anonymous",
                "old_value": old_a,
                "new_value": 0,
                "reason": "W3_2_other_inc_plus_s7_eq_cur_inc",
            })

    # (a2) T1d: s7_all == donation_total (>0) with missing/corrupted donation_subtotal (incl. >=2/3 category match)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        d_tot is not None
        and int(d_tot) > 0
        and s7_all == int(d_tot)
        and f9_cnt == 0
        and (d_anon is None or int(d_anon) == 0 or (0 < int(d_anon) < 1000))
    ):
        if d_sub is None or int(d_sub) != int(d_tot):
            sub_i = int(d_sub) if d_sub is not None else None
            tot_s = str(int(d_tot))
            matched_cat_cnt = sum(
                1
                for c, col in cat_col_pairs
                if (int(_clean_val(f2.get(col))) if _clean_val(f2.get(col)) is not None else 0) == s7_by_cat[c]["total"]
            )
            sub_is_drop_or_null = (
                sub_i is None
                or sub_i == 0
                or (0 < sub_i < 1000)
                or (str(sub_i) in tot_s)
                or (tot_s in str(sub_i))
            )
            if sub_is_drop_or_null or matched_cat_cnt >= 2:
                reason_t1d = "T1d_s7_all == d_tot_and_d_sub_drop_or_null" if sub_is_drop_or_null else "W3_4d_s7_eq_tot_and_2of3_cats_match"
                old_lbl = "NULL" if d_sub is None else str(int(d_sub))
                f2["donation_subtotal"] = int(d_tot)
                repair_flags.append(f"AUTO_REPAIRED_DONATION_SUBTOTAL_FROM_TOTAL:{old_lbl}->{int(d_tot)}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "donation_subtotal",
                    "old_value": d_sub,
                    "new_value": int(d_tot),
                    "reason": reason_t1d,
                })
                if d_anon is not None and 0 < int(d_anon) < 1000:
                    old_a = int(d_anon)
                    f2["donation_anonymous"] = 0
                    repair_flags.append(f"AUTO_REPAIRED_ANON_NOISE:{old_a}->0")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_02_summary",
                        "column_name": "donation_anonymous",
                        "old_value": old_a,
                        "new_value": 0,
                        "reason": "T1d_anon_blank_noise_lt1000",
                    })

    # (b) Suppress donation_anonymous blank-box noise or duplicate-subtotal copy when form_09 == 0
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        d_sub is not None
        and d_tot is not None
        and int(d_sub) == int(d_tot)
        and d_anon is not None
        and f9_cnt == 0
    ):
        if 0 < int(d_anon) < 1000:
            old_anon = int(d_anon)
            f2["donation_anonymous"] = 0
            repair_flags.append(f"AUTO_REPAIRED_ANON_NOISE:{old_anon}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_anonymous",
                "old_value": old_anon,
                "new_value": 0,
                "reason": "d_sub == d_tot and 0 < d_anon < 1000 and form_09 == 0",
            })
        elif int(d_sub) > 0 and int(d_anon) == int(d_sub):
            old_anon = int(d_anon)
            f2["donation_anonymous"] = 0
            repair_flags.append(f"AUTO_REPAIRED_ANON_DUP_SUBTOTAL:{old_anon}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_anonymous",
                "old_value": old_anon,
                "new_value": 0,
                "reason": "T1f_d_anon_dup_of_subtotal_and_form_09 == 0",
            })

    # (c) Single/certain category repair on form_02_summary when その7 total matches donation_subtotal
    d_sub = _clean_val(f2.get("donation_subtotal"))
    if d_sub is not None and s7_all == int(d_sub):
        mismatches = [
            (c, col, _clean_val(f2.get(col)), s7_by_cat[c]["total"])
            for c, col in cat_col_pairs
            if (int(_clean_val(f2.get(col))) if _clean_val(f2.get(col)) is not None else 0) != s7_by_cat[c]["total"]
        ]
        if mismatches:
            eligible_repairs: List[Tuple[str, Optional[int], int, str]] = []
            for _c, col, s2_val, s7_val in mismatches:
                reason = None
                if s2_val is None and s7_val > 0:
                    reason = "s2_null_and_s7_all == d_sub"
                elif s2_val is not None and int(s2_val) > 0 and s7_val > 0 and (
                    str(int(s2_val)) in str(int(s7_val)) or str(int(s7_val)) in str(int(s2_val))
                ):
                    reason = "s2_substring_relation_with_s7_and_s7_all == d_sub"
                elif s7_val == 0 and s2_val is not None and 0 < int(s2_val) < 1000:
                    reason = "s2_blank_noise_lt1000_and_s7_val == 0"
                elif len(mismatches) == 1:
                    reason = "single_variable_algebraic_identity"
                if reason is not None:
                    eligible_repairs.append((col, s2_val, int(s7_val), reason))

            # Commit Step (c) only when all mismatched categories are deterministically resolved together
            if len(eligible_repairs) == len(mismatches):
                for col, old_v, new_v, reason in eligible_repairs:
                    f2[col] = new_v
                    old_lbl = "NULL" if old_v is None else str(int(old_v))
                    repair_flags.append(f"AUTO_REPAIRED_{col.upper()}:{old_lbl}->{new_v}")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_02_summary",
                        "column_name": col,
                        "old_value": old_v,
                        "new_value": new_v,
                        "reason": reason,
                    })

    # (c2 / W5B & W5C) Slot permutation, blank breakdown, or subtotal spillover when s7_all == d_sub == d_tot > 0
    _di_c2 = int(_clean_val(f2.get("donation_individual")) or 0)
    _dc_c2 = int(_clean_val(f2.get("donation_corp")) or 0)
    _dp_c2 = int(_clean_val(f2.get("donation_political_org")) or 0)
    _ds_c2 = _clean_val(f2.get("donation_subtotal"))
    _dt_c2 = _clean_val(f2.get("donation_total"))
    _da_c2 = _clean_val(f2.get("donation_anonymous"))
    _s7_ind = s7_by_cat["個人"]["total"]
    _s7_corp = s7_by_cat["法人その他の団体"]["total"]
    _s7_pol = s7_by_cat["政治団体"]["total"]
    if (
        _ds_c2 is not None
        and _dt_c2 is not None
        and int(_ds_c2) == int(_dt_c2) > 0
        and s7_all == int(_ds_c2)
        and (_da_c2 is None or int(_da_c2) == 0)
        and f9_cnt == 0
        and (_di_c2, _dc_c2, _dp_c2) != (_s7_ind, _s7_corp, _s7_pol)
    ):
        _s2_nz = sorted(v for v in (_di_c2, _dc_c2, _dp_c2) if v > 0)
        _s7_nz = sorted(v for v in (_s7_ind, _s7_corp, _s7_pol) if v > 0)
        _c2_reason: Optional[str] = None
        if _s2_nz == _s7_nz:
            _c2_reason = "W5_T1_slot_permutation"
        elif all(_clean_val(f2.get(col)) in (None, 0) for _c, col in cat_col_pairs):
            _c2_reason = "W5_T1_all_cats_blank_s7_eq_sub_tot"
        else:
            _sub_i = int(_ds_c2)
            _mism = [
                (col, _clean_val(f2.get(col)), s7_by_cat[c]["total"])
                for c, col in cat_col_pairs
                if (int(_clean_val(f2.get(col))) if _clean_val(f2.get(col)) is not None else 0) != s7_by_cat[c]["total"]
            ]
            _matched_cnt = 3 - len(_mism)
            if _matched_cnt >= 1 and all(
                (v in (None, 0))
                or (0 < int(v) < 1000)
                or (int(v) == _sub_i)
                or (int(v) > 0 and s7_v > 0 and (str(int(v)) in str(s7_v) or str(s7_v) in str(int(v))))
                for _col, v, s7_v in _mism
            ):
                _c2_reason = "W5_T1_subtotal_spill_or_blank"
        if _c2_reason is not None:
            for c, col in cat_col_pairs:
                cur_v = _clean_val(f2.get(col))
                s7_v = s7_by_cat[c]["total"]
                if (int(cur_v) if cur_v is not None else 0) != s7_v:
                    f2[col] = s7_v
                    old_lbl = "NULL" if cur_v is None else str(int(cur_v))
                    repair_flags.append(f"AUTO_REPAIRED_{_c2_reason.upper()}_{col.upper()}:{old_lbl}->{s7_v}")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_02_summary",
                        "column_name": col,
                        "old_value": cur_v,
                        "new_value": s7_v,
                        "reason": _c2_reason,
                    })

    # (d) T2 NULL subtotal / total completion when components strictly agree with その7 total
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if d_sub is None and s7_all > 0 and (di0 + dc0 + dp0) == s7_all:
        f2["donation_subtotal"] = s7_all
        repair_flags.append(f"AUTO_REPAIRED_DONATION_SUBTOTAL:NULL->{s7_all}")
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_02_summary",
            "column_name": "donation_subtotal",
            "old_value": None,
            "new_value": s7_all,
            "reason": "T2_null_subtotal_matches_parts_and_s7",
        })
        d_sub = s7_all
    if (
        d_tot is None
        and d_sub is not None
        and (d_anon is None or int(d_anon) == 0)
        and (di0 + dc0 + dp0) == int(d_sub) == s7_all
    ):
        f2["donation_total"] = int(d_sub)
        repair_flags.append(f"AUTO_REPAIRED_DONATION_TOTAL:NULL->{int(d_sub)}")
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_02_summary",
            "column_name": "donation_total",
            "old_value": None,
            "new_value": int(d_sub),
            "reason": "T2_null_total_matches_subtotal_and_s7",
        })

    # (e) T1e: parts == d_sub == s7_all (>0) and no anonymous donations -> align corrupted/missing d_tot
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        d_sub is not None
        and int(d_sub) > 0
        and (di0 + dc0 + dp0) == int(d_sub) == s7_all
        and (d_anon is None or int(d_anon) == 0)
        and f9_cnt == 0
        and (d_tot is None or int(d_tot) != int(d_sub))
    ):
        old_tot = d_tot
        f2["donation_total"] = int(d_sub)
        old_lbl = "NULL" if old_tot is None else str(int(old_tot))
        repair_flags.append(f"AUTO_REPAIRED_DONATION_TOTAL_FROM_SUBTOTAL:{old_lbl}->{int(d_sub)}")
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_02_summary",
            "column_name": "donation_total",
            "old_value": old_tot,
            "new_value": int(d_sub),
            "reason": "T1e_parts_eq_sub_eq_s7_and_no_anon",
        })

    # (f) T1a / T1b: zero-donation reports with <1000 blank-box OCR noise
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        s7_all == 0
        and (d_sub is None or int(d_sub) == 0)
        and (d_tot is None or int(d_tot) == 0)
        and f9_cnt == 0
    ):
        if d_anon is not None and 0 < int(d_anon) < 1000:
            old_a = int(d_anon)
            f2["donation_anonymous"] = 0
            repair_flags.append(f"AUTO_REPAIRED_ANON_ZERO_REPORT_NOISE:{old_a}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_anonymous",
                "old_value": old_a,
                "new_value": 0,
                "reason": "T1a_zero_report_blank_noise_lt1000",
            })
        for _c, col in cat_col_pairs:
            v = _clean_val(f2.get(col))
            if v is not None and 0 < int(v) < 1000:
                old_v = int(v)
                f2[col] = 0
                repair_flags.append(f"AUTO_REPAIRED_{col.upper()}_ZERO_REPORT_NOISE:{old_v}->0")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col,
                    "old_value": old_v,
                    "new_value": 0,
                    "reason": "T1b_zero_report_blank_noise_lt1000",
                })

    # (f2 / W4E) Zero-donation report (d_tot == 0 and s7_all == 0) with tiny <100 OCR noise across fields
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        s7_all == 0
        and d_tot is not None
        and int(d_tot) == 0
        and f9_cnt == 0
        and d_sub is not None
        and 0 < int(d_sub) < 100
    ):
        tiny_cols = ("donation_individual", "donation_corp", "donation_political_org", "donation_anonymous")
        if all(_clean_val(f2.get(c)) is None or 0 <= int(_clean_val(f2.get(c))) < 100 for c in tiny_cols):
            for col in ("donation_individual", "donation_corp", "donation_political_org", "donation_subtotal", "donation_anonymous"):
                v = _clean_val(f2.get(col))
                if v is not None and int(v) > 0:
                    old_v = int(v)
                    f2[col] = 0
                    repair_flags.append(f"AUTO_REPAIRED_W4_TINY_NOISE_{col.upper()}:{old_v}->0")
                    actions.append({
                        "report_uid": report_uid,
                        "table_name": "form_02_summary",
                        "column_name": col,
                        "old_value": old_v,
                        "new_value": 0,
                        "reason": "W4_zero_tot_tiny_lt100_noise",
                    })

    # (f3 / W5D) Non-donation income accounts for 100% of cur_inc (>0) verified by carryover -> donations must be 0
    if (
        cur_inc is not None
        and int(cur_inc) > 0
        and prev_co is not None
        and tot_inc is not None
        and (int(prev_co) + int(cur_inc) == int(tot_inc))
        and other_inc == int(cur_inc)
        and s7_all == 0
        and f9_cnt == 0
    ):
        for col in (
            "donation_individual", "donation_corp", "donation_political_org",
            "donation_subtotal", "donation_anonymous", "donation_total",
        ):
            v = _clean_val(f2.get(col))
            if v is not None and int(v) > 0:
                old_v = int(v)
                f2[col] = 0
                repair_flags.append(f"AUTO_REPAIRED_W5_ZERO_DON_{col.upper()}:{old_v}->0")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col,
                    "old_value": old_v,
                    "new_value": 0,
                    "reason": "W5_other_inc_eq_cur_inc_implies_zero_donations",
                })

    # (f4 / Drop 90) Single corrupted donation component when d_sub == d_tot > 0 and other two are consistent
    d_sub_f4 = _clean_val(f2.get("donation_subtotal"))
    d_tot_f4 = _clean_val(f2.get("donation_total"))
    d_anon_f4 = _clean_val(f2.get("donation_anonymous"))
    if (
        d_sub_f4 is not None
        and d_tot_f4 is not None
        and int(d_sub_f4) == int(d_tot_f4) > 0
        and (d_anon_f4 is None or int(d_anon_f4) == 0)
    ):
        sub_f4 = int(d_sub_f4)
        don_cat_cols = ("donation_individual", "donation_corp", "donation_political_org")
        cur_sum_f4 = sum(int(_clean_val(f2.get(k)) or 0) for k in don_cat_cols)
        if cur_sum_f4 != sub_f4:
            rep_f4: List[Tuple[str, int, int]] = []
            for k in don_cat_cols:
                others = [_clean_val(f2.get(o)) for o in don_cat_cols if o != k]
                if any(o is None for o in others):
                    continue
                rem = sub_f4 - sum(int(o) for o in others if o is not None)
                if rem < 0:
                    continue
                kv = _clean_val(f2.get(k))
                if kv is not None and int(kv) > rem:
                    kvs, rs = str(int(kv)), str(rem)
                    if (
                        (rem == 0 and int(kv) < 1000)
                        or (rem > 0 and len(rs) >= 4 and (kvs.endswith(rs[-4:]) or kvs.startswith(rs[:4]) or rs in kvs))
                    ):
                        rep_f4.append((k, int(kv), rem))
            if len(rep_f4) == 1:
                col_f4, old_f4, new_f4 = rep_f4[0]
                f2[col_f4] = new_f4
                repair_flags.append(f"AUTO_REPAIRED_DON_COMPONENT_{col_f4.upper()}:{old_f4}->{new_f4}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": col_f4,
                    "old_value": old_f4,
                    "new_value": new_f4,
                    "reason": "drop90_single_corrupted_don_component_with_d_sub_eq_d_tot",
                })

    # (g) T4d2: all 3 categories match s7 individually, no anon, d_sub has digit-drop/extra-digit OCR error
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        s7_all > 0
        and di0 == s7_by_cat["個人"]["total"]
        and dc0 == s7_by_cat["法人その他の団体"]["total"]
        and dp0 == s7_by_cat["政治団体"]["total"]
        and (d_anon is None or int(d_anon) == 0)
        and f9_cnt == 0
        and (d_sub is None or int(d_sub) != s7_all)
    ):
        s7_s = str(s7_all)
        sub_eligible = (
            d_sub is None
            or int(d_sub) == 0
            or (int(d_sub) > 0 and (s7_s in str(int(d_sub)) or str(int(d_sub)) in s7_s))
        )
        if sub_eligible:
            old_sub = d_sub
            f2["donation_subtotal"] = s7_all
            old_lbl = "NULL" if old_sub is None else str(int(old_sub))
            repair_flags.append(f"AUTO_REPAIRED_DONATION_SUBTOTAL_T4D2:{old_lbl}->{s7_all}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_subtotal",
                "old_value": old_sub,
                "new_value": s7_all,
                "reason": "T4d2_all_3_cats_match_s7_and_sub_drop_or_extra",
            })
            tot_eligible = (
                d_tot is None
                or int(d_tot) == 0
                or (old_sub is not None and int(d_tot) == int(old_sub))
                or (int(d_tot) > 0 and (s7_s in str(int(d_tot)) or str(int(d_tot)) in s7_s))
            )
            if tot_eligible and (d_tot is None or int(d_tot) != s7_all):
                old_tot = d_tot
                f2["donation_total"] = s7_all
                tot_lbl = "NULL" if old_tot is None else str(int(old_tot))
                repair_flags.append(f"AUTO_REPAIRED_DONATION_TOTAL_T4D2:{tot_lbl}->{s7_all}")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": "donation_total",
                    "old_value": old_tot,
                    "new_value": s7_all,
                    "reason": "T4d2_tot_follows_repaired_subtotal",
                })

    # (h) T4d internal 1-item <1000 blank noise when remaining 2 categories sum strictly to d_sub
    d_sub = _clean_val(f2.get("donation_subtotal"))
    if d_sub is not None and int(d_sub) > 0:
        cur_cat_vals = [(col, _clean_val(f2.get(col))) for _c, col in cat_col_pairs]
        small_cols = [(col, v) for col, v in cur_cat_vals if v is not None and 0 < int(v) < 1000]
        if len(small_cols) == 1:
            noise_col, noise_val = small_cols[0]
            other_sum = sum(int(v or 0) for col, v in cur_cat_vals if col != noise_col)
            if other_sum == int(d_sub):
                f2[noise_col] = 0
                repair_flags.append(f"AUTO_REPAIRED_S2_INTERNAL_BLANK_NOISE:{noise_col}:{int(noise_val)}->0")
                actions.append({
                    "report_uid": report_uid,
                    "table_name": "form_02_summary",
                    "column_name": noise_col,
                    "old_value": int(noise_val),
                    "new_value": 0,
                    "reason": "T4d_internal_other_two_sum_eq_subtotal",
                })

    # (i / W3_3) C1 OK and other_inc + d_sub == cur_inc -> clear spurious anon or repair d_tot
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        d_sub is not None
        and int(d_sub) > 0
        and (di0 + dc0 + dp0) == int(d_sub)
        and cur_inc is not None
        and (other_inc + int(d_sub) == int(cur_inc))
        and f9_cnt == 0
    ):
        if d_tot is not None and int(d_tot) == int(d_sub) and d_anon is not None and int(d_anon) > 0:
            old_a = int(d_anon)
            f2["donation_anonymous"] = 0
            repair_flags.append(f"AUTO_REPAIRED_W3_3_ANON:{old_a}->0")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_anonymous",
                "old_value": old_a,
                "new_value": 0,
                "reason": "W3_3_anon_cleared_by_income_identity",
            })
        elif (d_anon is None or int(d_anon) == 0) and (d_tot is None or int(d_tot) != int(d_sub)):
            old_tot = d_tot
            f2["donation_total"] = int(d_sub)
            tot_lbl = "NULL" if old_tot is None else str(int(old_tot))
            repair_flags.append(f"AUTO_REPAIRED_W3_3_TOTAL:{tot_lbl}->{int(d_sub)}")
            actions.append({
                "report_uid": report_uid,
                "table_name": "form_02_summary",
                "column_name": "donation_total",
                "old_value": old_tot,
                "new_value": int(d_sub),
                "reason": "W3_3_total_repaired_by_income_identity",
            })

    # (j / W5E) Income identity confirms parts sum (calc) over digit-corrupted d_sub == d_tot
    di0 = int(_clean_val(f2.get("donation_individual")) or 0)
    dc0 = int(_clean_val(f2.get("donation_corp")) or 0)
    dp0 = int(_clean_val(f2.get("donation_political_org")) or 0)
    calc_parts_j = di0 + dc0 + dp0
    d_sub = _clean_val(f2.get("donation_subtotal"))
    d_tot = _clean_val(f2.get("donation_total"))
    d_anon = _clean_val(f2.get("donation_anonymous"))
    if (
        d_sub is not None
        and d_tot is not None
        and int(d_sub) == int(d_tot) > 0
        and (d_anon is None or int(d_anon) == 0)
        and f9_cnt == 0
        and calc_parts_j > 0
        and calc_parts_j != int(d_sub)
        and cur_inc is not None
        and prev_co is not None
        and tot_inc is not None
        and (int(prev_co) + int(cur_inc) == int(tot_inc))
        and (other_inc + calc_parts_j == int(cur_inc))
        and (str(calc_parts_j) in str(int(d_sub)) or str(int(d_sub)) in str(calc_parts_j))
    ):
        old_s = int(d_sub)
        old_t = int(d_tot)
        f2["donation_subtotal"] = calc_parts_j
        f2["donation_total"] = calc_parts_j
        repair_flags.append(f"AUTO_REPAIRED_W5E_SUB_TOT:{old_s}->{calc_parts_j}")
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_02_summary",
            "column_name": "donation_subtotal",
            "old_value": old_s,
            "new_value": calc_parts_j,
            "reason": "W5_income_identity_confirms_calc_over_sub",
        })
        actions.append({
            "report_uid": report_uid,
            "table_name": "form_02_summary",
            "column_name": "donation_total",
            "old_value": old_t,
            "new_value": calc_parts_j,
            "reason": "W5_income_identity_confirms_calc_over_sub",
        })

    # Re-evaluate all 5 checks and update flags/needs_review
    consistency_flags = validate_form02_consistency(f2)
    eval_res = evaluate_donation_5checks(f2, s7_by_cat)
    new_eval_flags = list(consistency_flags)

    s2_don_ref: Optional[int] = None
    if f2.get("donation_anonymous") is not None and int(f2["donation_anonymous"]) > 0 and f2.get("donation_subtotal") is not None:
        s2_don_ref = int(f2["donation_subtotal"])
    elif f2.get("donation_total") is not None:
        s2_don_ref = int(f2["donation_total"])
    elif f2.get("donation_subtotal") is not None:
        s2_don_ref = int(f2["donation_subtotal"])
    if s2_don_ref is not None and s2_don_ref != eval_res["s7_all"]:
        new_eval_flags.append(f"CROSS_FORM_DONATION_MISMATCH:s2={s2_don_ref},s7={eval_res['s7_all']}")

    if not eval_res["ok3"]:
        new_eval_flags.append(f"CROSS_FORM_DONATION_IND_MISMATCH:s2={eval_res['di0']},s7={eval_res['s7_ind']}")
    if not eval_res["ok4"]:
        new_eval_flags.append(f"CROSS_FORM_DONATION_CORP_MISMATCH:s2={eval_res['dc0']},s7={eval_res['s7_corp']}")
    if not eval_res["ok5"]:
        new_eval_flags.append(f"CROSS_FORM_DONATION_POL_MISMATCH:s2={eval_res['dp0']},s7={eval_res['s7_pol']}")
    new_eval_flags.extend(repair_flags)

    upd_flags = _replace_prefixed_flags(orig_flags, _DONATION_FLAG_PREFIXES, new_eval_flags)
    vals_changed = any(
        _clean_val(f2.get(k)) != orig_vals[k]
        for k in orig_vals
    )
    if vals_changed or upd_flags != orig_flags:
        t_conn.execute(
            """
            UPDATE form_02_summary
            SET donation_individual = ?, donation_corp = ?, donation_political_org = ?,
                donation_subtotal = ?, donation_anonymous = ?, donation_total = ?,
                confidence_flags = ?
            WHERE report_uid = ?
            """,
            (
                _clean_val(f2.get("donation_individual")),
                _clean_val(f2.get("donation_corp")),
                _clean_val(f2.get("donation_political_org")),
                _clean_val(f2.get("donation_subtotal")),
                _clean_val(f2.get("donation_anonymous")),
                _clean_val(f2.get("donation_total")),
                upd_flags,
                report_uid,
            ),
        )

    if (not eval_res["all_ok"] or (s2_don_ref is not None and s2_don_ref != eval_res["s7_all"])) and f2.get("job_id") is not None:
        t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(f2["job_id"]),))

    return actions


def load_politician_name_map(t_conn: sqlite3.Connection) -> Dict[str, str]:
    """Load normalized_no_space -> canonical_name map from core_politicians (or {} if absent)."""
    has_tbl = t_conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='core_politicians'"
    ).fetchone()
    if not has_tbl:
        return {}
    pmap: Dict[str, str] = {}
    for r in t_conn.execute(
        "SELECT name FROM core_politicians WHERE name IS NOT NULL AND TRIM(name) != ''"
    ).fetchall():
        canon = str(r[0]).strip()
        norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", canon))
        if norm and norm not in pmap:
            pmap[norm] = canon
    return pmap


def verify_and_repair_diet_candidate_name(
    t_conn: sqlite3.Connection,
    report_uid: int,
    politician_map: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """Detect and deterministically repair OCR-corrupted diet_candidate_name on form_01_cover."""
    if politician_map is None:
        politician_map = load_politician_name_map(t_conn)
    if not politician_map:
        return None

    row = t_conn.execute(
        """
        SELECT id, job_id, org_name_raw, representative_name_raw, diet_candidate_name, confidence_flags
        FROM form_01_cover
        WHERE report_uid = ?
        """,
        (report_uid,),
    ).fetchone()
    if not row:
        return None

    cand_raw = _clean_val(row["diet_candidate_name"])
    if not cand_raw:
        return None
    cand_s = str(cand_raw).strip()
    cand_norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", cand_s))
    if not cand_norm or cand_norm in politician_map:
        return None

    rep_raw = _clean_val(row["representative_name_raw"])
    rep_norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(rep_raw))) if rep_raw else ""
    org_raw = _clean_val(row["org_name_raw"])
    org_norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(org_raw))) if org_raw else ""

    if rep_norm and rep_norm in politician_map:
        canonical = politician_map[rep_norm]
        cond_org = bool(org_norm and rep_norm in org_norm)
        cand_kanji = {ch for ch in cand_norm if "\u4e00" <= ch <= "\u9fff"}
        rep_kanji = {ch for ch in rep_norm if "\u4e00" <= ch <= "\u9fff"}
        cond_kanji = (abs(len(cand_norm) - len(rep_norm)) <= 1) and bool(cand_kanji & rep_kanji)
        if cond_org or cond_kanji:
            upd_flags = _append_flag(row["confidence_flags"], f"AUTO_REPAIRED_CANDIDATE_NAME:{cand_s}->{canonical}")
            t_conn.execute(
                "UPDATE form_01_cover SET diet_candidate_name = ?, confidence_flags = ? WHERE report_uid = ?",
                (canonical, upd_flags, report_uid),
            )
            return {
                "report_uid": report_uid,
                "table_name": "form_01_cover",
                "column_name": "diet_candidate_name",
                "old_value": cand_s,
                "new_value": canonical,
                "reason": "rep_exact_match_and_org_or_kanji_guard",
            }

    if org_norm:
        cand_chars = set(cand_norm)
        for p_norm, p_canon in politician_map.items():
            if len(p_norm) >= 3 and p_norm in org_norm and bool(cand_chars & set(p_norm)):
                upd_flags = _append_flag(
                    row["confidence_flags"],
                    f"CANDIDATE_NAME_OCR_SUSPECT:raw={cand_s},hint={p_canon}",
                )
                if upd_flags != row["confidence_flags"]:
                    t_conn.execute(
                        "UPDATE form_01_cover SET confidence_flags = ? WHERE report_uid = ?",
                        (upd_flags, report_uid),
                    )
                if row["job_id"] is not None:
                    t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (int(row["job_id"]),))
                return {
                    "report_uid": report_uid,
                    "table_name": "form_01_cover",
                    "column_name": "diet_candidate_name",
                    "old_value": cand_s,
                    "new_value": cand_s,
                    "reason": f"CANDIDATE_NAME_OCR_SUSPECT(hint={p_canon})",
                    "flagged_only": True,
                }

    return None


def _reconcile_report_cross_forms(
    t_conn: sqlite3.Connection,
    report_uid: int,
    politician_map: Optional[Dict[str, str]] = None,
) -> None:
    """Reconcile その2/その13 summary totals with その7/その15 details using deterministic identities."""
    repair_form02_summary_identities(t_conn, report_uid)
    sanitize_form02_impossible_amounts(t_conn, report_uid)
    repair_and_sanitize_detail_outliers(t_conn, report_uid)
    sanitize_form11_12_rows(t_conn, report_uid)
    f2_row = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f13_row = t_conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f7_rows = t_conn.execute(
        "SELECT id, job_id, row_kind, amount, date_str, raw_text FROM form_07_donations WHERE report_uid = ? ORDER BY page_no, row_index, id",
        (report_uid,),
    ).fetchall()
    f15_rows = t_conn.execute(
        "SELECT id, job_id, row_kind, amount, date_str, raw_text FROM form_15_political_expenses WHERE report_uid = ? ORDER BY page_no, row_index, id",
        (report_uid,),
    ).fetchall()
    f14_sum_row = t_conn.execute(
        "SELECT SUM(COALESCE(amount, 0)) AS s, COUNT(*) AS cnt FROM form_14_ordinary_expenses WHERE report_uid = ? AND row_kind IN ('detail', 'other_aggregate')",
        (report_uid,),
    ).fetchone()
    f14_sum = int(f14_sum_row["s"] or 0) if f14_sum_row else 0
    f14_cnt = int(f14_sum_row["cnt"] or 0) if f14_sum_row else 0

    f7_active = [r for r in f7_rows if r["row_kind"] in ("detail", "other_aggregate")]
    f15_active = [r for r in f15_rows if r["row_kind"] in ("detail", "other_aggregate")]

    # --- A. その2 <-> その7 Donations Reconciliation ---
    s2_don_ref: Optional[int] = None
    s7_sum = sum(int(r["amount"] or 0) for r in f7_active)
    if f2_row is not None:
        f2 = dict(f2_row)
        d_sub = f2.get("donation_subtotal")
        d_tot = f2.get("donation_total")
        d_anon = f2.get("donation_anonymous")
        if d_anon is not None and int(d_anon) > 0 and d_sub is not None:
            s2_don_ref = int(d_sub)
        elif d_tot is not None:
            s2_don_ref = int(d_tot)
        elif d_sub is not None:
            s2_don_ref = int(d_sub)

        if s2_don_ref is not None and s7_sum != s2_don_ref and f7_active:
            if _dedup_superseded_duplicate_pages(t_conn, "form_07_donations", report_uid, s2_don_ref):
                f7_rows = t_conn.execute(
                    "SELECT id, job_id, row_kind, amount, date_str, raw_text FROM form_07_donations WHERE report_uid = ? ORDER BY page_no, row_index, id",
                    (report_uid,),
                ).fetchall()
                f7_active = [r for r in f7_rows if r["row_kind"] in ("detail", "other_aggregate")]
                s7_sum = sum(int(r["amount"] or 0) for r in f7_active)

        if s2_don_ref is not None and s7_sum != s2_don_ref and f7_active:
            cands_list = [_detail_row_candidates_from_raw(r, max_val=max(s2_don_ref, 0)) for r in f7_active]
            chosen, matched = resolve_amounts_subset_sum(cands_list, s2_don_ref, max_branch_rows=14, max_states=8192)
            if matched and len(chosen) == len(f7_active):
                for r, new_amt in zip(f7_active, chosen):
                    if new_amt is not None and new_amt != r["amount"]:
                        t_conn.execute("UPDATE form_07_donations SET amount = ? WHERE id = ?", (int(new_amt), int(r["id"])))
                s7_sum = s2_don_ref

        cur_inc = f2.get("income_current_year")
        other_inc = sum(
            int(f2.get(k) or 0)
            for k in ("dues_amount", "business_income_total", "loan_income_total", "grant_income_total", "other_income_total")
        )
        calc_parts = sum(int(f2.get(k) or 0) for k in ("donation_individual", "donation_corp", "donation_political_org"))
        all_dated_or_oth = bool(f7_active) and all((r["date_str"] is not None or r["row_kind"] == "other_aggregate") and r["amount"] is not None for r in f7_active)

        # Repair *1000 scaling on その2 when its trailing '○○○' box was missed (e.g. 5,000 vs 5,000,000)
        if (
            s2_don_ref is not None
            and s2_don_ref > 0
            and s2_don_ref * 1000 == s7_sum
            and all_dated_or_oth
            and (cur_inc is None or s7_sum <= int(cur_inc))
        ):
            for dk in ("donation_individual", "donation_corp", "donation_political_org"):
                dv = f2.get(dk)
                if dv is not None and int(dv) > 0:
                    f2[dk] = int(dv) * 1000
            f2["donation_subtotal"] = s7_sum
            f2["donation_total"] = s7_sum + int(d_anon or 0)
            new_flags = validate_form02_consistency(f2)
            t_conn.execute(
                "UPDATE form_02_summary SET donation_individual = ?, donation_corp = ?, donation_political_org = ?, donation_subtotal = ?, donation_total = ?, confidence_flags = ? WHERE report_uid = ?",
                (
                    f2.get("donation_individual"),
                    f2.get("donation_corp"),
                    f2.get("donation_political_org"),
                    f2["donation_subtotal"],
                    f2["donation_total"],
                    json.dumps(new_flags, ensure_ascii=False) if new_flags else None,
                    report_uid,
                ),
            )
            s2_don_ref = int(f2["donation_subtotal"] if (d_anon is not None and int(d_anon) > 0) else f2["donation_total"])

        if s2_don_ref is None and not f7_active:
            has_f7_page = (
                t_conn.execute(
                    "SELECT 1 FROM page_jobs j JOIN pdf_files pf ON pf.file_id = j.file_id WHERE pf.report_uid = ? AND j.form_no = 7 LIMIT 1",
                    (report_uid,),
                ).fetchone()
                is not None
            )
            detail_other_inc = other_inc
            for k_col, tbl_name in (
                ("business_income_total", "form_03_business_income"),
                ("loan_income_total", "form_04_loans"),
                ("grant_income_total", "form_05_grant_income"),
                ("other_income_total", "form_06_other_income"),
            ):
                if f2.get(k_col) is None:
                    tbl_s = t_conn.execute(
                        f"SELECT COALESCE(SUM(amount), 0) AS s FROM {tbl_name} WHERE report_uid = ? AND row_kind IN ('detail', 'other_aggregate')",
                        (report_uid,),
                    ).fetchone()
                    if tbl_s and tbl_s["s"]:
                        detail_other_inc += int(tbl_s["s"])
            if (
                cur_inc == 0
                or (cur_inc is not None and detail_other_inc == int(cur_inc))
                or (
                    not has_f7_page
                    and all(
                        f2.get(k) in (None, 0)
                        for k in ("donation_individual", "donation_corp", "donation_political_org", "donation_anonymous")
                    )
                )
            ):
                f2["donation_subtotal"] = 0 if f2.get("donation_subtotal") is None else f2["donation_subtotal"]
                f2["donation_total"] = 0 if f2.get("donation_total") is None else f2["donation_total"]
                t_conn.execute(
                    "UPDATE form_02_summary SET donation_subtotal = ?, donation_total = ? WHERE report_uid = ?",
                    (f2["donation_subtotal"], f2["donation_total"], report_uid),
                )
                s2_don_ref = 0
        elif all_dated_or_oth and s7_sum > 0 and (cur_inc is None or s7_sum <= int(cur_inc)):
            is_prefix_suffix_drop = (
                s2_don_ref is not None
                and s2_don_ref > 0
                and s2_don_ref != s7_sum
                and (str(s7_sum).startswith(str(s2_don_ref)) or str(s7_sum).endswith(str(s2_don_ref)))
                and (calc_parts == s7_sum or (cur_inc is not None and other_inc + s7_sum == int(cur_inc)) or d_sub == s7_sum)
            )
            is_missing_summary = s2_don_ref is None and (
                calc_parts == s7_sum
                or (cur_inc is not None and other_inc + s7_sum == int(cur_inc))
                or any(f2.get(k) is not None for k in ("donation_individual", "donation_corp", "donation_political_org"))
            )
            if is_prefix_suffix_drop or is_missing_summary:
                new_sub = s7_sum
                new_tot = s7_sum + int(d_anon or 0)
                f2["donation_subtotal"] = new_sub
                f2["donation_total"] = new_tot
                new_flags = validate_form02_consistency(f2)
                t_conn.execute(
                    "UPDATE form_02_summary SET donation_subtotal = ?, donation_total = ?, confidence_flags = ? WHERE report_uid = ?",
                    (new_sub, new_tot, json.dumps(new_flags, ensure_ascii=False) if new_flags else None, report_uid),
                )
                s2_don_ref = new_sub if (d_anon is not None and int(d_anon) > 0) else new_tot

        # Category-level 5-check evaluation & CROSS_FORM_DONATION_*_MISMATCH flagging runs after Section C
        # via reconcile_form02_and_form07_by_category() so inferred donor_category values are reflected.

    # --- B. その2/その13 <-> その15 Political Activity Expense Reconciliation ---
    f2_cur = t_conn.execute("SELECT * FROM form_02_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    f13_cur = t_conn.execute("SELECT * FROM form_13_expense_summary WHERE report_uid = ?", (report_uid,)).fetchone()
    pol_ref = (
        int(f13_cur["political_expense_total"])
        if (f13_cur is not None and f13_cur["political_expense_total"] is not None)
        else (int(f2_cur["political_expense_total"]) if (f2_cur is not None and f2_cur["political_expense_total"] is not None) else None)
    )
    tot_exp = (
        int(f13_cur["expense_grand_total"])
        if (f13_cur is not None and f13_cur["expense_grand_total"] is not None)
        else (int(f2_cur["total_expense"]) if (f2_cur is not None and f2_cur["total_expense"] is not None) else None)
    )
    ord_exp = (
        int(f13_cur["ordinary_expense_total"])
        if (f13_cur is not None and f13_cur["ordinary_expense_total"] is not None)
        else (int(f2_cur["ordinary_expense_total"]) if (f2_cur is not None and f2_cur["ordinary_expense_total"] is not None) else None)
    )
    s15_sum = sum(int(r["amount"] or 0) for r in f15_active)

    if pol_ref is not None and s15_sum != pol_ref and f15_active:
        if _dedup_superseded_duplicate_pages(t_conn, "form_15_political_expenses", report_uid, pol_ref):
            f15_rows = t_conn.execute(
                "SELECT id, job_id, row_kind, amount, date_str, raw_text FROM form_15_political_expenses WHERE report_uid = ? ORDER BY page_no, row_index, id",
                (report_uid,),
            ).fetchall()
            f15_active = [r for r in f15_rows if r["row_kind"] in ("detail", "other_aggregate")]
            s15_sum = sum(int(r["amount"] or 0) for r in f15_active)

    if pol_ref is not None and s15_sum != pol_ref and f15_active:
        cap15 = min(pol_ref, tot_exp) if (tot_exp is not None and tot_exp > 0) else pol_ref
        cands15 = [_detail_row_candidates_from_raw(r, max_val=max(cap15, 0)) for r in f15_active]
        chosen15, matched15 = resolve_amounts_subset_sum(cands15, pol_ref, max_branch_rows=14, max_states=8192)
        if not matched15 and tot_exp is not None and tot_exp > pol_ref:
            cands15_unbounded = [_detail_row_candidates_from_raw(r, max_val=None) for r in f15_active]
            chosen15, matched15 = resolve_amounts_subset_sum(cands15_unbounded, pol_ref, max_branch_rows=14, max_states=8192)
        if matched15 and len(chosen15) == len(f15_active):
            for r, new_amt in zip(f15_active, chosen15):
                if new_amt is not None and new_amt != r["amount"]:
                    t_conn.execute("UPDATE form_15_political_expenses SET amount = ? WHERE id = ?", (int(new_amt), int(r["id"])))
            s15_sum = pol_ref

    if pol_ref is None and (f13_cur is not None or f2_cur is not None):
        inferred_pol: Optional[int] = None
        inferred_ord: Optional[int] = ord_exp
        if tot_exp == 0 and not f15_active:
            inferred_pol = 0
            if inferred_ord is None:
                inferred_ord = 0
        elif tot_exp is not None and ord_exp is not None and 0 <= tot_exp - ord_exp == s15_sum:
            inferred_pol = s15_sum
        elif tot_exp is not None and not f15_active and ((ord_exp is not None and ord_exp == tot_exp) or (f14_cnt > 0 and f14_sum == tot_exp)):
            inferred_pol = 0
            if inferred_ord is None:
                inferred_ord = tot_exp
        elif tot_exp is not None and f13_cur is None and 0 <= tot_exp - f14_sum == s15_sum and (f14_sum > 0 or s15_sum > 0):
            inferred_pol = s15_sum
            if inferred_ord is None:
                inferred_ord = f14_sum

        if inferred_pol is not None:
            pol_ref = inferred_pol
            if f13_cur is not None:
                t_conn.execute(
                    "UPDATE form_13_expense_summary SET political_expense_total = ?, ordinary_expense_total = COALESCE(ordinary_expense_total, ?) WHERE report_uid = ?",
                    (inferred_pol, inferred_ord, report_uid),
                )
            elif f2_cur is not None:
                t_conn.execute(
                    "UPDATE form_02_summary SET political_expense_total = ?, ordinary_expense_total = COALESCE(ordinary_expense_total, ?) WHERE report_uid = ?",
                    (inferred_pol, inferred_ord, report_uid),
                )

    def _is_subseq_drop(corrupt_v: int, target_v: int) -> bool:
        if corrupt_v <= 0 or target_v <= 0:
            return False
        cs = str(int(corrupt_v))
        ts = str(int(target_v))
        if len(cs) < 2 or len(ts) < len(cs):
            return False
        if ts.startswith(cs) or ts.endswith(cs):
            return True
        if len(cs) >= 3 and cs[0] == ts[0] and ts.endswith(cs[-2:]):
            return True
        if len(cs) >= 4 and cs[0] == ts[0] and cs[-1] == ts[-1]:
            it = iter(ts)
            return all(ch in it for ch in cs)
        return False

    if (
        pol_ref is not None
        and pol_ref != s15_sum
        and tot_exp is not None
        and ord_exp is not None
        and s15_sum > 0
        and ord_exp >= 0
        and ord_exp + s15_sum == tot_exp
        and f15_active
        and all(r["amount"] is not None for r in f15_active if r["row_kind"] == "detail" and r["date_str"])
    ):
        f13d = dict(f13_cur) if f13_cur is not None else {}
        calc_pol_parts = sum(
            int(f13d.get(k) or 0)
            for k in ("exp_org_activity", "exp_election", "exp_business_total", "exp_research", "exp_grants", "exp_other")
        )
        if _is_subseq_drop(pol_ref, s15_sum) or (calc_pol_parts == s15_sum):
            pol_ref = s15_sum
            if f13_cur is not None:
                f13d["political_expense_total"] = s15_sum
                f13d["expense_grand_total"] = tot_exp
                new13_flags = validate_form13_consistency(f13d)
                t_conn.execute(
                    "UPDATE form_13_expense_summary SET political_expense_total = ?, expense_grand_total = ?, confidence_flags = ? WHERE report_uid = ?",
                    (s15_sum, tot_exp, json.dumps(new13_flags, ensure_ascii=False) if new13_flags else None, report_uid),
                )
            elif f2_cur is not None:
                t_conn.execute(
                    "UPDATE form_02_summary SET political_expense_total = ? WHERE report_uid = ?",
                    (s15_sum, report_uid),
                )

    if (
        f13_cur is not None
        and pol_ref is not None
        and pol_ref != s15_sum
        and tot_exp is not None
        and s15_sum > 0
        and 0 <= tot_exp - s15_sum
        and f15_active
        and all(r["amount"] is not None for r in f15_active if r["row_kind"] == "detail" and r["date_str"])
    ):
        implied_ord = tot_exp - s15_sum
        raw13 = str(f13_cur["raw_text"] or "")
        if _is_subseq_drop(pol_ref, s15_sum) and (
            ord_exp == implied_ord
            or (ord_exp is not None and _is_subseq_drop(ord_exp, implied_ord))
            or (len(str(implied_ord)) >= 3 and str(implied_ord)[-3:] in raw13)
        ):
            f13d = dict(f13_cur)
            f13d["ordinary_expense_total"] = implied_ord
            f13d["political_expense_total"] = s15_sum
            f13d["expense_grand_total"] = tot_exp
            new13_flags = validate_form13_consistency(f13d)
            t_conn.execute(
                "UPDATE form_13_expense_summary SET ordinary_expense_total = ?, political_expense_total = ?, expense_grand_total = ?, confidence_flags = ? WHERE report_uid = ?",
                (implied_ord, s15_sum, tot_exp, json.dumps(new13_flags, ensure_ascii=False) if new13_flags else None, report_uid),
            )
            pol_ref = s15_sum
            ord_exp = implied_ord

    if pol_ref != s15_sum:
        target_tbl = "form_13_expense_summary" if f13_cur is not None else ("form_02_summary" if f2_cur is not None else None)
        if target_tbl is not None:
            cur_r = t_conn.execute(f"SELECT confidence_flags, job_id FROM {target_tbl} WHERE report_uid = ?", (report_uid,)).fetchone()
            if cur_r:
                upd = _append_flag(cur_r["confidence_flags"], f"CROSS_FORM_POLITICAL_EXPENSE_MISMATCH:pol={pol_ref},s15={s15_sum}")
                t_conn.execute(f"UPDATE {target_tbl} SET confidence_flags = ? WHERE report_uid = ?", (upd, report_uid))
                t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (cur_r["job_id"],))

    # --- C. Infer missing detail categories (donor_category / item_category) from continuation & summary totals ---
    def _reconcile_missing_table_categories(
        table_name: str,
        cat_col: str,
        cat_targets: List[Tuple[str, Optional[int]]],
        also_fill_subcat: bool = False,
    ) -> None:
        all_rows = t_conn.execute(
            f"SELECT id, page_no, job_id, row_kind, {cat_col} AS cat_val, COALESCE(amount, 0) AS amount "
            f"FROM {table_name} WHERE report_uid = ? ORDER BY page_no, row_index, id",
            (report_uid,),
        ).fetchall()
        active_rows = [r for r in all_rows if r["row_kind"] in ("detail", "other_aggregate")]
        if not active_rows:
            return

        # Group rows by page_no in order
        pages_map: Dict[int, List[sqlite3.Row]] = {}
        page_has_end: Dict[int, bool] = {}
        for r in all_rows:
            pno = int(r["page_no"])
            pages_map.setdefault(pno, []).append(r)
            if r["row_kind"] in ("other_aggregate", "total"):
                page_has_end[pno] = True
            else:
                page_has_end.setdefault(pno, False)

        sorted_pages = sorted(pages_map.keys())
        page_cat: Dict[int, Optional[str]] = {}
        for pno in sorted_pages:
            cats_in_p = [str(r["cat_val"]).strip() for r in pages_map[pno] if r["row_kind"] in ("detail", "other_aggregate") and str(r["cat_val"] or "").strip()]
            page_cat[pno] = cats_in_p[0] if cats_in_p else None

        # Pass 1: propagate page_cat forward to continuation pages that lack section terminator on previous page
        for i_p in range(1, len(sorted_pages)):
            prev_p = sorted_pages[i_p - 1]
            cur_p = sorted_pages[i_p]
            if page_cat[cur_p] is None and page_cat[prev_p] is not None and not page_has_end.get(prev_p, False):
                page_cat[cur_p] = page_cat[prev_p]

        def _apply_page_cat(pno_list: Sequence[int], label: str) -> None:
            for pno_t in pno_list:
                page_cat[pno_t] = label
                if also_fill_subcat:
                    t_conn.execute(
                        f"UPDATE {table_name} SET {cat_col} = ?, sub_category = COALESCE(NULLIF(sub_category, ''), ?) "
                        f"WHERE report_uid = ? AND page_no = ? AND COALESCE({cat_col}, '') = ''",
                        (label, label, report_uid, pno_t),
                    )
                else:
                    t_conn.execute(
                        f"UPDATE {table_name} SET {cat_col} = ? "
                        f"WHERE report_uid = ? AND page_no = ? AND COALESCE({cat_col}, '') = ''",
                        (label, report_uid, pno_t),
                    )

        # Fill any missing rows within already-resolved pages
        for pno in sorted_pages:
            if page_cat[pno]:
                _apply_page_cat([pno], page_cat[pno])  # type: ignore[arg-type]

        # Compute remaining category targets after subtracting already-categorized active sums
        known_sum_by_cat: Dict[str, int] = {}
        for pno in sorted_pages:
            c_lbl = page_cat[pno]
            if c_lbl:
                p_amt = sum(int(r["amount"] or 0) for r in pages_map[pno] if r["row_kind"] in ("detail", "other_aggregate"))
                known_sum_by_cat[c_lbl] = known_sum_by_cat.get(c_lbl, 0) + p_amt

        rem_targets: List[Tuple[str, int]] = []
        for lbl, tgt in cat_targets:
            if tgt is not None and int(tgt) > 0:
                rem_v = int(tgt) - known_sum_by_cat.get(lbl, 0)
                if rem_v > 0:
                    rem_targets.append((lbl, rem_v))
        if not rem_targets:
            return

        unknown_pages = [
            pno for pno in sorted_pages
            if page_cat[pno] is None
            and any(r["row_kind"] in ("detail", "other_aggregate") for r in pages_map[pno])
        ]
        if not unknown_pages:
            return

        if len(rem_targets) == 1:
            _apply_page_cat(unknown_pages, rem_targets[0][0])
            return

        # Build contiguous unknown sections (broken when page_has_end is True or page numbers are non-adjacent)
        sections: List[Tuple[List[int], int]] = []
        cur_p_group: List[int] = []
        cur_sum = 0
        for pno in sorted_pages:
            if page_cat[pno] is not None:
                if cur_p_group:
                    sections.append((cur_p_group, cur_sum))
                    cur_p_group = []
                    cur_sum = 0
                continue
            p_act = [r for r in pages_map[pno] if r["row_kind"] in ("detail", "other_aggregate")]
            if not p_act:
                continue
            p_sum = sum(int(r["amount"] or 0) for r in p_act)
            if cur_p_group and (pno != cur_p_group[-1] + 1):
                sections.append((cur_p_group, cur_sum))
                cur_p_group = [pno]
                cur_sum = p_sum
            else:
                cur_p_group.append(pno)
                cur_sum += p_sum
            if page_has_end.get(pno, False):
                sections.append((cur_p_group, cur_sum))
                cur_p_group = []
                cur_sum = 0
        if cur_p_group:
            sections.append((cur_p_group, cur_sum))

        total_unk_sum = sum(sv for _, sv in sections)
        full_match_lbls = [lbl for lbl, rv in rem_targets if rv == total_unk_sum and total_unk_sum > 0]
        if len(full_match_lbls) == 1:
            _apply_page_cat(unknown_pages, full_match_lbls[0])
            return

        # Exact unique amount match between sections and remaining targets
        rem_amt_counts: Dict[int, List[str]] = {}
        for lbl, rem_v in rem_targets:
            rem_amt_counts.setdefault(rem_v, []).append(lbl)
        matched_sections: Set[int] = set()
        used_labels: Set[str] = set()
        for s_idx, (p_list, s_sum) in enumerate(sections):
            lbls = [l for l in rem_amt_counts.get(s_sum, []) if l not in used_labels]
            if len(lbls) == 1 and len(rem_amt_counts.get(s_sum, [])) == 1:
                _apply_page_cat(p_list, lbls[0])
                matched_sections.add(s_idx)
                used_labels.add(lbls[0])

        # Exact sum assignment for remaining sections -> remaining targets when small
        rem_secs = [(s_idx, sections[s_idx]) for s_idx in range(len(sections)) if s_idx not in matched_sections]
        rem_lbl_targets = [(lbl, rv) for lbl, rv in rem_targets if lbl not in used_labels]
        if rem_secs and rem_lbl_targets and len(rem_secs) <= 10 and len(rem_lbl_targets) <= 6:
            total_sec_sum = sum(sv for _, (_, sv) in rem_secs)
            total_tgt_sum = sum(rv for _, rv in rem_lbl_targets)
            if total_sec_sum == total_tgt_sum:
                n_sec = len(rem_secs)
                n_cat = len(rem_lbl_targets)
                tgt_vals = [rv for _, rv in rem_lbl_targets]
                caps = list(tgt_vals)
                assign: List[int] = [-1] * n_sec
                solutions: List[List[int]] = []

                def _bt(idx_s: int) -> None:
                    if len(solutions) >= 2:
                        return
                    if idx_s == n_sec:
                        if all(c == 0 for c in caps):
                            solutions.append(list(assign))
                        return
                    sv = rem_secs[idx_s][1][1]
                    for c_i in range(n_cat):
                        if caps[c_i] >= sv:
                            caps[c_i] -= sv
                            assign[idx_s] = c_i
                            _bt(idx_s + 1)
                            caps[c_i] += sv
                            assign[idx_s] = -1

                _bt(0)
                if len(solutions) == 1:
                    sol = solutions[0]
                    for idx_s, c_i in enumerate(sol):
                        _apply_page_cat(rem_secs[idx_s][1][0], rem_lbl_targets[c_i][0])

    if f2_cur is not None:
        _reconcile_missing_table_categories(
            "form_07_donations",
            "donor_category",
            [
                ("個人", f2_cur["donation_individual"]),
                ("法人その他の団体", f2_cur["donation_corp"]),
                ("政治団体", f2_cur["donation_political_org"]),
            ],
        )

    reconcile_form02_and_form07_by_category(t_conn, report_uid)
    validate_income_breakdown_consistency(t_conn, report_uid)
    verify_and_repair_diet_candidate_name(t_conn, report_uid, politician_map=politician_map)

    exp_src = f13_cur if f13_cur is not None else f2_cur
    if exp_src is not None:
        _reconcile_missing_table_categories(
            "form_14_ordinary_expenses",
            "item_category",
            [
                ("光熱水費", exp_src["exp_utility"]),
                ("備品・消耗品費", exp_src["exp_supplies"]),
                ("事務所費", exp_src["exp_office"]),
            ],
        )
        _reconcile_missing_table_categories(
            "form_15_political_expenses",
            "item_category",
            [
                ("組織活動費", exp_src["exp_org_activity"]),
                ("選挙関係費", exp_src["exp_election"]),
                ("機関紙誌の発行その他の事業費", exp_src["exp_business_total"]),
                ("調査研究費", exp_src["exp_research"]),
                ("寄附・交付金", exp_src["exp_grants"]),
                ("その他の経費", exp_src["exp_other"]),
            ],
            also_fill_subcat=True,
        )


def sync_batch_db_to_base_db(
    batch_db_path: str,
    base_db_path: str,
    ocr_engine: Optional[OcrEngineProtocol] = None,
    dpi: int = 300,
    address_resolver: Optional[Any] = None,
    forms_mode: str = "all",
    skip_zero_activity: bool = False,
    commit_batch_size: int = 50,
    only_forms: Optional[Sequence[int]] = None,
    allow_pdf_fallback: bool = True,
) -> Dict[str, Any]:
    """Populate/update normalized Base DB (all 22 form tables + v_base_report_summary) from batch DB."""
    commit_batch_size = int(commit_batch_size)
    if commit_batch_size < 1:
        raise ValueError(f"commit_batch_size must be >= 1, got {commit_batch_size}")

    is_fundmesh_mode = (forms_mode or "all").strip().lower() == "fundmesh"
    only_forms_set: Optional[Set[int]] = {int(x) for x in only_forms} if only_forms is not None else None
    target_tables: Tuple[str, ...] = (
        tuple(FORM_NO_TO_TABLE[fn] for fn in sorted(only_forms_set) if fn in FORM_NO_TO_TABLE)
        if only_forms_set is not None
        else BASE_FORM_TABLES
    )
    b_conn = sqlite3.connect(batch_db_path, timeout=30.0)
    b_conn.row_factory = sqlite3.Row
    t_conn = connect_base_db(base_db_path)
    init_base_db_schema(t_conn)
    now = _utc_now()

    stats: Dict[str, Any] = {
        "reports": 0,
        "files": 0,
        "pages": 0,
        "fixed_forms": 0,
        "detail_rows": 0,
        "skipped_zero_files": 0,
        "commits": 0,
    }
    try:
        def _commit_batch() -> None:
            t_conn.commit()
            stats["commits"] += 1

        politician_map = load_politician_name_map(t_conn)
        _copy_entities_to_base(b_conn, t_conn)
        _commit_batch()
        pdf_rows_all = [dict(r) for r in b_conn.execute("SELECT * FROM pdf_files ORDER BY file_id").fetchall()]
        pdf_rows = []
        for pf in pdf_rows_all:
            if skip_zero_activity and int(pf.get("is_zero_activity") or 0) == 1:
                stats["skipped_zero_files"] += 1
                continue
            pdf_rows.append(pf)
        sibling_stems = [Path(pf["file_path"]).stem for pf in pdf_rows]

        # Group batch files by logical report_uid (supporting multi-part PDFs ordered by part_no, file_id)
        existing_reports_by_key = {
            str(r[0]): int(r[1])
            for r in t_conn.execute("SELECT report_group_key, report_uid FROM base_reports").fetchall()
        }
        existing_pfs_by_path = {
            str(r[0]): int(r[1])
            for r in t_conn.execute("SELECT file_path, file_id FROM pdf_files").fetchall()
        }
        existing_pfs_by_report_hash: Dict[Tuple[int, str], int] = {}
        for r_uid_val, f_hash_val, f_id_val in t_conn.execute(
            "SELECT report_uid, file_hash, file_id FROM pdf_files WHERE COALESCE(file_hash, '') <> '' ORDER BY file_id ASC"
        ).fetchall():
            existing_pfs_by_report_hash[(int(r_uid_val), str(f_hash_val).strip())] = int(f_id_val)
        grouped_files: Dict[int, Tuple[Dict[str, Any], List[Tuple[Dict[str, Any], Dict[str, Any]]]]] = {}
        for p_idx, pf in enumerate(pdf_rows, start=1):
            fname = pf.get("file_name") or Path(pf["file_path"]).name
            meta = _parse_pdf_metadata(fname, sibling_stems=sibling_stems)
            report_uid = existing_reports_by_key.get(meta["report_group_key"])
            if report_uid is not None:
                if only_forms_set is None:
                    t_conn.execute(
                        "UPDATE base_reports SET updated_at = ? WHERE report_uid = ?",
                        (now, report_uid),
                    )
            else:
                cur = t_conn.execute(
                    """
                    INSERT INTO base_reports(
                        fiscal_year, pref_code, jurisdiction_type, report_group_key,
                        org_name_listed, org_entity_id, filing_type, revision_no, is_active,
                        published_batch_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, NULL, 'regular', 0, 1, NULL, ?, ?)
                    """,
                    (
                        meta["fiscal_year"], meta["pref_code"], meta["jurisdiction_type"],
                        meta["report_group_key"], meta["org_name_listed"], now, now,
                    ),
                )
                report_uid = int(cur.lastrowid)
                existing_reports_by_key[meta["report_group_key"]] = report_uid
                stats["reports"] += 1

            pf_hash = str(pf.get("file_hash") or "").strip()
            base_file_id = existing_pfs_by_path.get(pf["file_path"])
            if base_file_id is None and pf_hash:
                base_file_id = existing_pfs_by_report_hash.get((report_uid, pf_hash))
            src_url = meta.get("source_url")
            if base_file_id is not None:
                if only_forms_set is None:
                    t_conn.execute(
                        "UPDATE pdf_files SET part_no = ?, total_parts = ?, part_label = ?, file_hash = ?, total_pages = ?, source_pdf_url = COALESCE(?, source_pdf_url) WHERE file_id = ?",
                        (meta["part_no"], meta["total_parts"], meta["part_label"], pf["file_hash"], int(pf["total_pages"]), src_url, base_file_id),
                    )
            else:
                cur_pf = t_conn.execute(
                    """
                    INSERT INTO pdf_files(
                        report_uid, part_no, total_parts, part_label, file_path, file_hash, total_pages, source_pdf_url, registered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report_uid, meta["part_no"], meta["total_parts"], meta["part_label"],
                        pf["file_path"], pf["file_hash"], int(pf["total_pages"]), src_url, pf.get("registered_at") or now,
                    ),
                )
                base_file_id = int(cur_pf.lastrowid)
                existing_pfs_by_path[pf["file_path"]] = base_file_id
                if pf_hash:
                    existing_pfs_by_report_hash[(report_uid, pf_hash)] = base_file_id
            stats["files"] += 1
            pf_entry = dict(pf)
            pf_entry["_base_file_id"] = base_file_id
            grouped_files.setdefault(report_uid, (meta, []))[1].append((meta, pf_entry))
            if p_idx % commit_batch_size == 0:
                _commit_batch()
        if len(pdf_rows) % commit_batch_size != 0:
            _commit_batch()

        from . import forms as _forms_mod
        import time as _time_mod

        total_reports_sync = len(grouped_files)
        t_base_sync = _time_mod.perf_counter()
        log_interval = max(commit_batch_size, 50)
        for r_idx, report_uid in enumerate(sorted(grouped_files.keys()), start=1):
            if total_reports_sync >= log_interval and (r_idx % log_interval == 0 or r_idx == total_reports_sync):
                el_b = max(0.01, _time_mod.perf_counter() - t_base_sync)
                eta_b = ((total_reports_sync - r_idx) / (r_idx / el_b)) if r_idx > 0 else 0.0
                print(
                    f"[BASE_DB] {r_idx:,}/{total_reports_sync:,} ({r_idx * 100.0 / total_reports_sync:.1f}%) "
                    f"reports={stats['reports']:,} detail_rows={stats['detail_rows']:,} "
                    f"commits={stats['commits']:,} elapsed={el_b:.1f}s eta={eta_b:.1f}s",
                    flush=True,
                )
            _rep_meta, file_pairs = grouped_files[report_uid]
            file_pairs.sort(key=lambda pair: (int(pair[0]["part_no"]), int(pair[1]["file_id"])))

            flat_pages: List[Dict[str, Any]] = []
            for f_meta, pf in file_pairs:
                batch_file_id = int(pf["file_id"])
                base_file_id = int(pf["_base_file_id"])
                jobs = [
                    dict(j) for j in b_conn.execute(
                        "SELECT * FROM page_jobs WHERE file_id = ? ORDER BY page_no",
                        (batch_file_id,),
                    ).fetchall()
                ]
                if only_forms_set is not None:
                    need_rows_for_file = any(
                        jb.get("detected_form_no") is None or int(jb["detected_form_no"]) in only_forms_set
                        for jb in jobs
                    )
                else:
                    need_rows_for_file = True
                rows_by_page: Dict[int, List[Dict[str, Any]]] = {}
                if need_rows_for_file:
                    for er in b_conn.execute(
                        "SELECT * FROM extracted_rows WHERE file_id = ? ORDER BY page_no, row_id",
                        (batch_file_id,),
                    ).fetchall():
                        d = dict(er)
                        rows_by_page.setdefault(int(d["page_no"]), []).append(d)

                pdf_exists = bool(allow_pdf_fallback) and os.path.exists(pf["file_path"])
                plumber_doc = None
                pdfium_doc = None
                try:
                    for jb in jobs:
                        pno = int(jb["page_no"])
                        p_rows = rows_by_page.get(pno, [])
                        det_fn = jb.get("detected_form_no")
                        is_att = bool(jb.get("is_attachment") or 0)
                        row_fn: Optional[int] = None
                        for pr in p_rows:
                            fn = _infer_form_no_from_section(pr.get("section_type"))
                            if fn is not None:
                                row_fn = fn
                                break
                        hint_parts = [str(pr.get("section_type") or "") + " " + str(pr.get("raw_text") or "") for pr in p_rows[:25]]
                        raw_hint = " ".join(hint_parts)
                        if det_fn is None and row_fn is None and not is_att and raw_hint:
                            det_fn = _match_form_by_title(raw_hint)

                        # Inspect 0-row / unclassified non-cover pages so その17 / その20 / attachments resolve reliably
                        if not is_fundmesh_mode and pdf_exists and not (f_meta["part_no"] == 1 and pno == 1) and det_fn is None and row_fn is None and not is_att:
                            try:
                                import pdfplumber as _pdfplumber
                                import pypdfium2 as _pdfium
                                import numpy as _np

                                if plumber_doc is None:
                                    plumber_doc = _pdfplumber.open(pf["file_path"])
                                p_txt = plumber_doc.pages[pno - 1].extract_text() or "" if 1 <= pno <= len(plumber_doc.pages) else ""
                                if p_txt.strip():
                                    raw_hint = f"{raw_hint} {p_txt[:600]}".strip()
                                    if _is_non_form_attachment(p_txt):
                                        is_att = True
                                    else:
                                        det_fn, _ = detect_form_number(pno, None, p_txt, ocr_engine=None)
                                elif ocr_engine is not None:
                                    if pdfium_doc is None:
                                        pdfium_doc = _pdfium.PdfDocument(pf["file_path"])
                                    if 1 <= pno <= len(pdfium_doc):
                                        bmp = pdfium_doc[pno - 1].render(scale=min(dpi, 200) / 72.0)
                                        img_bgr = _np.ascontiguousarray(_np.array(bmp.to_pil().convert("RGB"))[:, :, ::-1])
                                        det_fn, _ = detect_form_number(pno, img_bgr, page_text="", ocr_engine=ocr_engine)
                                        if det_fn is None and not p_rows:
                                            ih, iw = img_bgr.shape[:2]
                                            mid_txt, _ = ocr_engine.recognize_region(img_bgr[int(ih * 0.12) : int(ih * 0.65), 0 : iw])
                                            if mid_txt:
                                                raw_hint = f"{raw_hint} {mid_txt[:400]}".strip()
                                                if _is_non_form_attachment(mid_txt):
                                                    is_att = True
                                                else:
                                                    det_fn = _match_form_by_title(mid_txt) or detect_form_number(pno, None, mid_txt, ocr_engine=None)[0]
                            except Exception:
                                pass

                        flat_pages.append(
                            {
                                "meta": f_meta,
                                "pf": pf,
                                "base_file_id": base_file_id,
                                "pdf_exists": pdf_exists,
                                "jb": jb,
                                "part_no": f_meta["part_no"],
                                "page_no": pno,
                                "p_rows": p_rows,
                                "detected_form_no": det_fn,
                                "row_form_no": row_fn,
                                "is_attachment": 1 if is_att else 0,
                                "has_rows": bool(p_rows),
                                "raw_text_hint": raw_hint,
                            }
                        )
                finally:
                    if plumber_doc is not None:
                        try:
                            plumber_doc.close()
                        except Exception:
                            pass
                    if pdfium_doc is not None:
                        try:
                            pdfium_doc.close()
                        except Exception:
                            pass

            resolved_forms = resolve_report_page_forms(flat_pages)
            s2_total_expense_for_report: Optional[int] = None

            if only_forms_set is not None:
                if 2 not in only_forms_set:
                    for page_entry, form_no in zip(flat_pages, resolved_forms):
                        if form_no == 2 and page_entry["jb"].get("structured_json"):
                            try:
                                sj2 = json.loads(page_entry["jb"]["structured_json"])
                                if isinstance(sj2, dict) and sj2.get("dues_amount") is not None:
                                    t_conn.execute(
                                        "UPDATE form_02_summary SET dues_amount = COALESCE(dues_amount, ?), dues_member_count = COALESCE(dues_member_count, ?) WHERE report_uid = ?",
                                        (int(sj2["dues_amount"]), _clean_val(sj2.get("dues_member_count")), report_uid),
                                    )
                            except Exception:
                                pass
                pages_to_sync = [
                    (pe, fn) for pe, fn in zip(flat_pages, resolved_forms)
                    if fn is not None and int(fn) in only_forms_set
                ]
                if pages_to_sync:
                    for tbl in target_tables:
                        t_conn.execute(f"DELETE FROM {tbl} WHERE report_uid = ?", (report_uid,))
            else:
                for tbl in BASE_FORM_TABLES:
                    t_conn.execute(f"DELETE FROM {tbl} WHERE report_uid = ?", (report_uid,))
                pages_to_sync = list(zip(flat_pages, resolved_forms))

            for page_entry, form_no in pages_to_sync:
                meta = page_entry["meta"]
                pf = page_entry["pf"]
                base_file_id = page_entry["base_file_id"]
                pdf_exists = page_entry["pdf_exists"]
                jb = page_entry["jb"]
                pno = page_entry["page_no"]
                p_rows = page_entry["p_rows"]

                layout_var = "dual_column" if (form_no == 2 and meta["jurisdiction_type"] == "prefecture") else "standard"
                t_conn.execute(
                    """
                    INSERT INTO page_jobs(file_id, page_no, form_no, layout_variant, status, retry_count, needs_review, error_message, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(file_id, page_no) DO UPDATE SET
                        form_no=excluded.form_no,
                        layout_variant=excluded.layout_variant,
                        status=excluded.status,
                        retry_count=excluded.retry_count,
                        needs_review=excluded.needs_review,
                        error_message=excluded.error_message,
                        updated_at=excluded.updated_at
                    """,
                    (
                        base_file_id, pno, form_no, layout_var, jb.get("status") or "done",
                        int(jb.get("retry_count") or 0), int(jb.get("needs_review") or 0),
                        _clean_val(jb.get("error_message")), jb.get("updated_at") or now,
                    ),
                )
                base_job_id = int(
                    t_conn.execute(
                        "SELECT job_id FROM page_jobs WHERE file_id = ? AND page_no = ?",
                        (base_file_id, pno),
                    ).fetchone()["job_id"]
                )
                stats["pages"] += 1

                jb_struct: Dict[str, Any] = {}
                raw_sj = jb.get("structured_json")
                if isinstance(raw_sj, str) and raw_sj.strip():
                    try:
                        parsed_sj = json.loads(raw_sj)
                        if isinstance(parsed_sj, dict):
                            jb_struct = parsed_sj
                    except Exception:
                        jb_struct = {}

                if form_no == 1 and meta["part_no"] == 1 and pno == 1:
                    cover_data: Dict[str, Any] = dict(jb_struct) if jb_struct else {}
                    if not cover_data and pdf_exists:
                        try:
                            cover_data = extract_structured_form_page(
                                pf["file_path"], pno, 1, ocr_engine=ocr_engine, dpi=dpi
                            ).get("data") or {}
                        except Exception:
                            cover_data = {}
                    if not cover_data:
                        for pr in p_rows:
                            it = str(pr.get("item_name") or "")
                            if it == "政治団体の名称":
                                cover_data["org_name_raw"] = pr.get("payer_or_payee")
                                cover_data["office_address_raw"] = pr.get("address")
                                cover_data["phone_number_raw"] = pr.get("remarks")
                            elif it == "代表者の氏名":
                                cover_data["representative_name_raw"] = pr.get("payer_or_payee")
                            elif it == "会計責任者の氏名":
                                cover_data["treasurer_name_raw"] = pr.get("payer_or_payee")
                            elif it == "事務担当者の氏名":
                                cover_data["clerk_name_raw"] = pr.get("payer_or_payee")
                    if meta.get("has_org_in_filename") and meta.get("org_name_listed"):
                        cover_data["org_name_raw"] = meta["org_name_listed"]
                    if meta.get("index_candidate_name") and not cover_data.get("diet_candidate_name"):
                        cover_data["diet_candidate_name"] = meta["index_candidate_name"]
                    if meta.get("index_office_type") and not cover_data.get("diet_public_office"):
                        cover_data["diet_public_office"] = meta["index_office_type"]
                    idx_cat = unicodedata.normalize("NFKC", str(meta.get("index_org_category") or ""))
                    if idx_cat:
                        if "1" in idx_cat and cover_data.get("is_diet_clause_1") is None:
                            cover_data["is_diet_clause_1"] = 1
                        if "2" in idx_cat and cover_data.get("is_diet_clause_2") is None:
                            cover_data["is_diet_clause_2"] = 1
                        if "3" in idx_cat and cover_data.get("is_diet_clause_3") is None:
                            cover_data["is_diet_clause_3"] = 1
                        if "みなし" in idx_cat and cover_data.get("is_diet_deemed") is None:
                            cover_data["is_diet_deemed"] = 1
                    if not cover_data.get("fiscal_year"):
                        cover_data["fiscal_year"] = meta["fiscal_year"]
                    if not cover_data.get("org_entity_id"):
                        org_nm_clean = re.sub(r"__\d+$", "", str(cover_data.get("org_name_raw") or meta.get("org_name_listed") or "").strip())
                        if org_nm_clean:
                            cl_org = clean_name(org_nm_clean)
                            org_eid = register_or_get_entity(
                                t_conn,
                                entity_type="political_org",
                                canonical_name=cl_org.cleaned_text or org_nm_clean,
                                entity_key=cl_org.entity_key or org_nm_clean,
                                prefecture=str(cover_data.get("office_prefecture") or ""),
                                pref_code=meta["pref_code"],
                                is_private=True,
                            )
                            cover_data["org_entity_id"] = org_eid
                            t_conn.execute(
                                "UPDATE base_reports SET org_entity_id = ? WHERE report_uid = ? AND COALESCE(org_entity_id, '') = ''",
                                (org_eid, report_uid),
                            )
                    _insert_cover_row(t_conn, report_uid, base_file_id, base_job_id, pno, cover_data, now)
                    stats["fixed_forms"] += 1

                elif form_no == 2:
                    s2_data: Dict[str, Any] = dict(jb_struct) if jb_struct else {}
                    if not s2_data and pdf_exists:
                        try:
                            s2_data = extract_structured_form_page(
                                pf["file_path"], pno, 2, ocr_engine=ocr_engine, dpi=dpi
                            ).get("data") or {}
                        except Exception:
                            s2_data = {}
                    if not s2_data:
                        from .forms import parse_son2_summary_structured
                        synth_grid = [
                            [(str(pr.get("item_name") or ""), float(pr.get("confidence") or 1.0)),
                             (str(pr.get("amount")) if pr.get("amount") is not None else "", float(pr.get("confidence") or 1.0))]
                            for pr in p_rows
                        ]
                        fb_txt = "\n".join(str(pr.get("raw_text") or "") for pr in p_rows if pr.get("raw_text"))
                        s2_data = parse_son2_summary_structured(synth_grid, fallback_text=fb_txt)
                    if s2_data.get("total_expense") is not None:
                        s2_total_expense_for_report = int(s2_data["total_expense"])
                    lv = "prefecture" if meta["jurisdiction_type"] == "prefecture" else "national"
                    s2_flags = _insert_summary2_row(t_conn, report_uid, base_file_id, base_job_id, pno, lv, s2_data, now)
                    if s2_flags:
                        t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (base_job_id,))
                    stats["fixed_forms"] += 1

                elif form_no == 13:
                    s13_data: Dict[str, Any] = dict(jb_struct) if jb_struct else {}
                    if not s13_data and pdf_exists:
                        try:
                            s13_data = extract_structured_form_page(
                                pf["file_path"], pno, 13, ocr_engine=ocr_engine, dpi=dpi
                            ).get("data") or {}
                        except Exception:
                            s13_data = {}
                    if not s13_data:
                        from .forms import parse_son13_expense_summary_structured
                        synth_grid = [
                            [(str(pr.get("item_name") or ""), float(pr.get("confidence") or 1.0)),
                             (str(pr.get("amount")) if pr.get("amount") is not None else "", float(pr.get("confidence") or 1.0))]
                            for pr in p_rows
                        ]
                        fb_txt = "\n".join(str(pr.get("raw_text") or "") for pr in p_rows if pr.get("raw_text"))
                        s13_data = parse_son13_expense_summary_structured(synth_grid, fallback_text=fb_txt)
                    if hasattr(_forms_mod, "reconcile_son13_with_summary2"):
                        _forms_mod.reconcile_son13_with_summary2(s13_data, s2_total_expense_for_report)
                    s13_flags = _insert_expense_summary13_row(t_conn, report_uid, base_file_id, base_job_id, pno, s13_data, now)
                    if s13_flags:
                        t_conn.execute("UPDATE page_jobs SET needs_review = 1 WHERE job_id = ?", (base_job_id,))
                    stats["fixed_forms"] += 1

                elif form_no == 17 and not is_fundmesh_mode:
                    rows17: List[Dict[str, Any]] = []
                    if pdf_exists:
                        try:
                            rows17 = extract_structured_form_page(
                                pf["file_path"], pno, 17, ocr_engine=ocr_engine, dpi=dpi
                            ).get("data") or []
                        except Exception:
                            rows17 = []
                    if not rows17:
                        for pr in p_rows:
                            ik = pr.get("item_name")
                            if ik and len(str(ik)) == 1 and str(ik) in "アイウエオカキクケコサシ":
                                rem_s = str(pr.get("remarks") or "")
                                ha = 1 if "有" in rem_s else 0 if "無" in rem_s else None
                                rows17.append({
                                    "item_key": ik,
                                    "item_name": rem_s or ik,
                                    "has_asset": ha,
                                    "remarks": rem_s,
                                    "raw_text": pr.get("raw_text"),
                                    "confidence": pr.get("confidence"),
                                })
                    for r_idx, r17 in enumerate(rows17):
                        t_conn.execute(
                            """
                            INSERT OR REPLACE INTO form_17_asset_summary(
                                report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags, raw_text, extracted_at,
                                asset_code, asset_category_name, has_asset, remarks
                            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                report_uid, base_file_id, base_job_id, pno, r_idx,
                                _clean_val(r17.get("confidence")), _clean_val(r17.get("raw_text")), now,
                                r17["item_key"], _clean_val(r17.get("item_name")),
                                _clean_val(r17.get("has_asset")), _clean_val(r17.get("remarks")),
                            ),
                        )
                    stats["fixed_forms"] += 1

                elif form_no == 20 and not is_fundmesh_mode:
                    s20_data: Dict[str, Any] = {}
                    if pdf_exists:
                        try:
                            s20_data = extract_structured_form_page(
                                pf["file_path"], pno, 20, ocr_engine=ocr_engine, dpi=dpi
                            ).get("data") or {}
                        except Exception:
                            s20_data = {}
                    dstr20 = _clean_val(s20_data.get("oath_date_str")) or (
                        _clean_val(p_rows[0].get("date_str")) if p_rows else None
                    )
                    tname20 = _clean_val(s20_data.get("treasurer_name_raw")) or (
                        _clean_val(p_rows[0].get("payer_or_payee")) if p_rows else None
                    )
                    t_conn.execute(
                        """
                        INSERT OR REPLACE INTO form_20_oath(
                            report_uid, file_id, job_id, page_no, row_index, confidence, confidence_flags, raw_text, extracted_at,
                            attach_receipts, attach_audit_opinion, attach_political_audit_report, attach_confirmation_doc,
                            oath_date_str, oath_date_iso, org_name_raw, treasurer_name_raw, has_treasurer_seal,
                            representative_name_raw, has_representative_seal
                        ) VALUES (?, ?, ?, ?, 0, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            report_uid, base_file_id, base_job_id, pno,
                            _clean_val(s20_data.get("confidence")), _clean_val(s20_data.get("raw_text")), now,
                            _clean_val(s20_data.get("attach_receipts")),
                            _clean_val(s20_data.get("attach_audit_opinion")),
                            _clean_val(s20_data.get("attach_political_audit_report")),
                            _clean_val(s20_data.get("attach_confirmation_doc")),
                            dstr20, _parse_era_to_iso(dstr20),
                            _clean_val(s20_data.get("org_name_raw")),
                            tname20, _clean_val(s20_data.get("has_treasurer_seal")),
                            _clean_val(s20_data.get("representative_name_raw")),
                            _clean_val(s20_data.get("has_representative_seal")),
                        ),
                    )
                    stats["fixed_forms"] += 1

                elif form_no is not None and form_no > 0 and p_rows and (not is_fundmesh_mode or form_no in (3, 4, 5, 6, 7, 11, 12, 14, 15, 16)):
                    page_cat = next((str(pr.get("page_category") or "").strip() for pr in p_rows if pr.get("page_category")), None)
                    if not page_cat and form_no in (7, 8, 11, 12, 14, 15) and pdf_exists:
                        try:
                            import pdfplumber as _pdfplumber_cat
                            import pypdfium2 as _pdfium_cat
                            import numpy as _np_cat

                            with _pdfplumber_cat.open(pf["file_path"]) as _pdoc_c:
                                if 1 <= pno <= len(_pdoc_c.pages):
                                    _pp = _pdoc_c.pages[pno - 1]
                                    _top_txt = _pp.crop((0, 0, _pp.width, _pp.height * 0.28)).extract_text() or ""
                                    if _top_txt.strip() and _looks_like_usable_text(_top_txt):
                                        page_cat = classify_detail_page_category(form_no, _top_txt)
                            if not page_cat and ocr_engine is not None:
                                _pdf_c = _pdfium_cat.PdfDocument(pf["file_path"])
                                try:
                                    if 1 <= pno <= len(_pdf_c):
                                        _bmp = _pdf_c[pno - 1].render(scale=min(dpi, 220) / 72.0)
                                        _img = _np_cat.ascontiguousarray(_np_cat.array(_bmp.to_pil().convert("RGB"))[:, :, ::-1])
                                        _ih, _iw = _img.shape[:2]
                                        _hdr_txt, _ = ocr_engine.recognize_region(_img[int(_ih * 0.04) : int(_ih * 0.25), int(_iw * 0.35) : _iw])
                                        if _hdr_txt:
                                            page_cat = classify_detail_page_category(form_no, _hdr_txt)
                                finally:
                                    _pdf_c.close()
                        except Exception:
                            pass
                    _hint_pref = PREF_CODE_TO_NAME.get(str(meta.get("pref_code") or "").zfill(2), "")
                    for r_idx, pr in enumerate(p_rows):
                        _insert_detail_row(t_conn, form_no, report_uid, base_file_id, base_job_id, pno, r_idx, pr, now, page_category=page_cat, hint_prefecture=_hint_pref, address_resolver=address_resolver)
                        stats["detail_rows"] += 1

            _reconcile_report_cross_forms(t_conn, report_uid, politician_map=politician_map)
            if r_idx % commit_batch_size == 0:
                _commit_batch()

        if total_reports_sync % commit_batch_size != 0:
            _commit_batch()
    except Exception:
        t_conn.rollback()
        raise
    finally:
        b_conn.close()
        t_conn.close()
    return stats


def _atomic_write_csv(target_path: str, headers_phys: List[str], headers_log: List[str], rows: List[Tuple[Any, ...]]) -> str:
    """Write 2-row header CSV with UTF-8 BOM and literal 'NULL' for SQL NULL."""
    tmp_path = f"{target_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers_phys)
        writer.writerow(headers_log)
        for row in rows:
            writer.writerow(["NULL" if v is None else str(v) for v in row])

    try:
        safe_replace(tmp_path, target_path, retries=3)
        return target_path
    except PermissionError:
        stem, ext = os.path.splitext(target_path)
        fallback = f"{stem}_2row{ext}"
        safe_replace(tmp_path, fallback, retries=3)
        return fallback


def export_base_db_to_csv(base_db_path: str, out_dir: str) -> Dict[str, str]:
    """Export all 28 tables + v_base_report_summary to 2-row header CSVs per AGENTS.md §6."""
    os.makedirs(out_dir, exist_ok=True)
    conn = sqlite3.connect(base_db_path, timeout=30.0)
    exported: Dict[str, str] = {}
    try:
        cur = conn.cursor()
        db_objects = {
            r[0]
            for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        ordered_names = [n for n in ALL_BASE_EXPORT_OBJECTS if n in db_objects] + sorted(
            n for n in db_objects if n not in ALL_BASE_EXPORT_OBJECTS
        )
        for name in ordered_names:
            cols_info = cur.execute(f'PRAGMA table_info("{name}")').fetchall()
            headers_phys = [c[1] for c in cols_info]
            headers_log = [COLUMN_LOGICAL_NAMES.get(c, c) for c in headers_phys]
            rows = cur.execute(f'SELECT * FROM "{name}"').fetchall()
            target_path = os.path.join(out_dir, f"{name}.csv")
            final_path = _atomic_write_csv(target_path, headers_phys, headers_log, rows)
            exported[name] = final_path
    finally:
        conn.close()
    return exported


def deduplicate_pdf_files(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    commit_batch_size: int = 50,
) -> Dict[str, int]:
    """
    同一 (report_uid, file_hash) の重複 pdf_files レコードを検出し、
    done 頁数と file_id が最大の行を残して旧行をカスケード削除する。
    """
    conn.execute("PRAGMA foreign_keys = ON")
    rows = conn.execute(
        """
        SELECT pf.report_uid,
               pf.file_hash,
               pf.file_id,
               COALESCE(pf.source_pdf_url, '') AS source_pdf_url,
               (SELECT COUNT(*) FROM page_jobs pj WHERE pj.file_id = pf.file_id AND pj.status = 'done') AS done_pages
        FROM pdf_files pf
        WHERE (pf.report_uid, pf.file_hash) IN (
            SELECT report_uid, file_hash
            FROM pdf_files
            WHERE COALESCE(file_hash, '') <> ''
            GROUP BY report_uid, file_hash
            HAVING COUNT(*) > 1
        )
        ORDER BY pf.report_uid ASC, pf.file_hash ASC, done_pages ASC, pf.file_id ASC
        """
    ).fetchall()

    groups: Dict[Tuple[int, str], List[Tuple[int, str, int]]] = {}
    for r_uid, f_hash, f_id, src_url, done_pages in rows:
        groups.setdefault((int(r_uid), str(f_hash)), []).append(
            (int(f_id), str(src_url or "").strip(), int(done_pages))
        )

    dup_groups = len(groups)
    drop_ids: List[int] = []
    url_updates: List[Tuple[str, int]] = []

    for items in groups.values():
        keep_id, keep_url, _ = items[-1]
        drops = items[:-1]
        if not keep_url.startswith(("http://", "https://")):
            for _d_id, d_url, _ in reversed(drops):
                if d_url.startswith(("http://", "https://")):
                    url_updates.append((d_url, keep_id))
                    break
        for d_id, _d_url, _ in drops:
            drop_ids.append(d_id)

    stats: Dict[str, int] = {
        "dup_groups": dup_groups,
        "deleted_files": len(drop_ids) if not dry_run else 0,
        "candidate_delete_files": len(drop_ids),
        "urls_preserved": len(url_updates),
        "index_created": 0,
    }
    if dry_run:
        return stats

    batch_size = max(1, int(commit_batch_size))
    for d_url, keep_id in url_updates:
        conn.execute(
            "UPDATE pdf_files SET source_pdf_url = ? WHERE file_id = ?",
            (d_url, keep_id),
        )
    if url_updates:
        conn.commit()

    for idx, drop_id in enumerate(drop_ids, start=1):
        conn.execute("DELETE FROM pdf_files WHERE file_id = ?", (drop_id,))
        if idx % batch_size == 0:
            conn.commit()
    if len(drop_ids) % batch_size != 0:
        conn.commit()

    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_pdf_files_report_hash_unique
        ON pdf_files(report_uid, file_hash)
        WHERE COALESCE(file_hash, '') <> ''
        """
    )
    conn.commit()
    stats["index_created"] = 1
    return stats


_REMARKS_NON_OCCUPATION_RE = re.compile(
    r"(?:無償提供|無償貸与|寄附|滞在費|調査研究広報|領収書|按分|振込|現金|小切手|備考|注\d|[※＊])"
)


def _merge_split_address(base_addr: Optional[str], suffix_addr: Optional[str]) -> Optional[str]:
    """Concatenate a municipality prefix and leaked street suffix without duplicating overlapping text."""
    base = str(base_addr or "").strip()
    sfx = str(suffix_addr or "").strip()
    if not sfx:
        return base or None
    if not base:
        return sfx
    base_comp = re.sub(r"[\s　]+", "", base)
    sfx_comp = re.sub(r"[\s　]+", "", sfx)
    if sfx_comp in base_comp:
        return base
    return f"{base}{sfx}"


def _is_valid_recovered_occupation(
    raw_cand: str,
    *,
    is_individual: bool,
) -> Tuple[bool, Optional[str]]:
    """Validate whether a candidate string moved from remarks/raw_text is a genuine occupation."""
    s = unicodedata.normalize("NFKC", str(raw_cand or "")).strip()
    if not s or len(s) > 40:
        return False, None
    if _REMARKS_NON_OCCUPATION_RE.search(s):
        return False, None
    if _DATE_CELL_RE.search(s) or re.fullmatch(r"[\d,.\-/\s¥￥円]+", s):
        return False, None
    if is_address_like_occupation(s):
        return False, None
    if is_individual:
        cf = clean_occupation(s)
        if not cf.cleaned_text:
            return False, None
        return True, cf.cleaned_text
    return True, None


def repair_split_address_occupation(
    conn: sqlite3.Connection,
    *,
    commit_batch_size: int = 500,
) -> Dict[str, int]:
    """Repair split-address column shifts in occupation columns across form_07/08/11/12 and sync entities.occupation."""
    conn.row_factory = sqlite3.Row
    stats: Dict[str, int] = {
        "rows_scanned": 0,
        "repaired_from_remarks": 0,
        "repaired_from_raw_text": 0,
        "cleared_address_leaks": 0,
        "entities_updated": 0,
        "entities_cleared": 0,
    }
    existing_tables = {
        str(r[0])
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    target_tables: Tuple[Tuple[str, str], ...] = (
        ("form_07_donations", "donor_category"),
        ("form_08_donation_mediation", "mediator_category"),
        ("form_11_party_payments", "payer_category"),
        ("form_12_party_mediation", "mediator_category"),
    )
    batch_size = max(1, int(commit_batch_size))
    affected_entity_ids: Set[str] = set()

    for tbl, cat_col in target_tables:
        if tbl not in existing_tables:
            continue
        rows = conn.execute(
            f"""
            SELECT id, {cat_col} AS cat_val, address_raw, cleaned_address,
                   occupation_raw, cleaned_occupation, remarks, raw_text, entity_id
            FROM {tbl}
            WHERE COALESCE(occupation_raw, '') <> ''
               OR COALESCE(cleaned_occupation, '') <> ''
            """
        ).fetchall()

        pending_updates: List[Tuple[Any, ...]] = []
        for r in rows:
            stats["rows_scanned"] += 1
            addr_raw = str(r["address_raw"] or "").strip()
            cleaned_addr = str(r["cleaned_address"] or "").strip()
            occ_raw = str(r["occupation_raw"] or "").strip()
            cleaned_occ = str(r["cleaned_occupation"] or "").strip()
            probe_occ = occ_raw or cleaned_occ
            if not is_address_like_occupation(probe_occ, address_raw=addr_raw):
                continue

            eid = str(r["entity_id"] or "").strip()
            if eid:
                affected_entity_ids.add(eid)

            cat_val = str(r["cat_val"] or "").strip()
            is_indiv = cat_val == "個人"
            rem = str(r["remarks"] or "").strip()
            raw_txt = str(r["raw_text"] or "").strip()

            new_addr_raw: Optional[str] = r["address_raw"]
            new_cleaned_addr: Optional[str] = r["cleaned_address"]
            new_occ_raw: Optional[str] = None
            new_cleaned_occ: Optional[str] = None
            new_remarks: Optional[str] = r["remarks"]

            # Case 1: True occupation shifted into remarks
            ok_rem, norm_rem = _is_valid_recovered_occupation(rem, is_individual=is_indiv)
            if ok_rem:
                new_addr_raw = _merge_split_address(addr_raw, occ_raw or cleaned_occ)
                if cleaned_addr:
                    new_cleaned_addr = _merge_split_address(cleaned_addr, occ_raw or cleaned_occ)
                new_occ_raw = unicodedata.normalize("NFKC", rem).strip()
                new_cleaned_occ = norm_rem if is_indiv else None
                new_remarks = None
                stats["repaired_from_remarks"] += 1
            else:
                # Case 2: True occupation present in trailing pipe cell of raw_text
                recovered_tail = False
                if raw_txt:
                    parts = [p.strip() for p in raw_txt.split("|") if p.strip()]
                    if len(parts) >= 6:
                        tail = parts[-1]
                        if tail != occ_raw and tail != cleaned_occ:
                            ok_tail, norm_tail = _is_valid_recovered_occupation(tail, is_individual=is_indiv)
                            if ok_tail:
                                new_addr_raw = _merge_split_address(addr_raw, occ_raw or cleaned_occ)
                                if cleaned_addr:
                                    new_cleaned_addr = _merge_split_address(cleaned_addr, occ_raw or cleaned_occ)
                                new_occ_raw = unicodedata.normalize("NFKC", tail).strip()
                                new_cleaned_occ = norm_tail if is_indiv else None
                                recovered_tail = True
                                stats["repaired_from_raw_text"] += 1
                # Case 3: Unrecoverable address leak -> merge into address if helpful and clear occupation
                if not recovered_tail:
                    if addr_raw and not re.search(r"[0-9０-９]", addr_raw):
                        new_addr_raw = _merge_split_address(addr_raw, occ_raw or cleaned_occ)
                        if cleaned_addr:
                            new_cleaned_addr = _merge_split_address(cleaned_addr, occ_raw or cleaned_occ)
                    new_occ_raw = None
                    new_cleaned_occ = None
                    stats["cleared_address_leaks"] += 1

            pending_updates.append(
                (new_addr_raw, new_cleaned_addr, new_occ_raw, new_cleaned_occ, new_remarks, int(r["id"]))
            )
            if len(pending_updates) >= batch_size:
                conn.executemany(
                    f"""
                    UPDATE {tbl}
                    SET address_raw = ?,
                        cleaned_address = ?,
                        occupation_raw = ?,
                        cleaned_occupation = ?,
                        remarks = ?
                    WHERE id = ?
                    """,
                    pending_updates,
                )
                conn.commit()
                pending_updates.clear()

        if pending_updates:
            conn.executemany(
                f"""
                UPDATE {tbl}
                SET address_raw = ?,
                    cleaned_address = ?,
                    occupation_raw = ?,
                    cleaned_occupation = ?,
                    remarks = ?
                WHERE id = ?
                """,
                pending_updates,
            )
            conn.commit()

    # Sync entities.occupation for affected entities and any entity still holding an address-like occupation
    if "entities" in existing_tables:
        ent_rows = conn.execute(
            "SELECT entity_id, occupation FROM entities WHERE COALESCE(occupation, '') <> ''"
        ).fetchall()
        cur_ent_occ: Dict[str, str] = {}
        sync_ids: Set[str] = set(affected_entity_ids)
        for er in ent_rows:
            eid = str(er["entity_id"] or "").strip()
            eocc = str(er["occupation"] or "").strip()
            cur_ent_occ[eid] = eocc
            if is_address_like_occupation(eocc):
                sync_ids.add(eid)

        if sync_ids:
            occ_counts: Dict[str, Dict[str, int]] = {}
            for tbl, _cat_col in target_tables:
                if tbl not in existing_tables:
                    continue
                for qr in conn.execute(
                    f"""
                    SELECT entity_id, cleaned_occupation, COUNT(*) AS cnt
                    FROM {tbl}
                    WHERE COALESCE(entity_id, '') <> ''
                      AND COALESCE(cleaned_occupation, '') <> ''
                    GROUP BY entity_id, cleaned_occupation
                    """
                ).fetchall():
                    qeid = str(qr["entity_id"] or "").strip()
                    if qeid not in sync_ids:
                        continue
                    qocc = str(qr["cleaned_occupation"] or "").strip()
                    if not qocc or is_address_like_occupation(qocc):
                        continue
                    bucket = occ_counts.setdefault(qeid, {})
                    bucket[qocc] = bucket.get(qocc, 0) + int(qr["cnt"] or 0)

            ent_updates: List[Tuple[str, str]] = []
            for eid in sorted(sync_ids):
                bucket = occ_counts.get(eid)
                if bucket:
                    best_occ = max(bucket.items(), key=lambda kv: (kv[1], len(kv[0]), kv[0]))[0]
                    if cur_ent_occ.get(eid, "") != best_occ:
                        ent_updates.append((best_occ, eid))
                        stats["entities_updated"] += 1
                elif eid in cur_ent_occ and is_address_like_occupation(cur_ent_occ[eid]):
                    ent_updates.append(("", eid))
                    stats["entities_cleared"] += 1

            for idx in range(0, len(ent_updates), batch_size):
                conn.executemany(
                    "UPDATE entities SET occupation = ? WHERE entity_id = ?",
                    ent_updates[idx : idx + batch_size],
                )
                conn.commit()

    return stats
