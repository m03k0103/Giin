# -*- coding: utf-8 -*-
"""
pipeline/domain.py - `[DP]` 共通ドメイン定数・パレット読込・PDF/日付/職業/政党正規化純粋関数
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import unicodedata
from urllib.parse import unquote, urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]

from pipeline.paths import get_default_base_db

DEFAULT_BASE_DB_PATH = str(get_default_base_db())
DEFAULT_DATA_JS = str(REPO_ROOT / "data.js")
DEFAULT_MEMBER_NAME_DB_JSON = str(REPO_ROOT / "data" / "giin" / "member_name_db.json")
DEFAULT_DONORS_JS_PATH = str(REPO_ROOT / "seijishikin_donors.js")
DEFAULT_SUMMARY_JS_PATH = str(REPO_ROOT / "seijishikin_summary.js")
DEFAULT_PAGES_CSV = str(REPO_ROOT / "data" / "r7_pages.csv")
DEFAULT_PARTY_COLORS_JSON = str(REPO_ROOT / "pipeline" / "cleansing" / "dictionaries" / "party_colors.json")
DEFAULT_PARTY_COLORS_JS = str(REPO_ROOT / "party_colors.js")
DEFAULT_PUBLIC_DB_PATH = str(REPO_ROOT / "data" / "political_funds_public.db")

MIN_DELAY = 0.35

# GLOBAL_RULES.md §4-3 に準拠した標準ブラウザヘッダー（User-Agent と Sec-Ch-Ua のメジャーバージョン一致）
DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
    "Sec-Ch-Ua": '"Chromium";v="156", "Not;A=Brand";v="24", "Google Chrome";v="156"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Upgrade-Insecure-Requests": "1",
}


class RateLimitOrBlockedError(RuntimeError):
    """403 / 429 等でサーバーから拒否・制限された際に即時中断するための例外。"""


def validate_delay(delay: Optional[float]) -> float:
    """GLOBAL_RULES.md §4-2: 最小リクエスト間隔 0.35 秒を強制する。"""
    if delay is None or delay < MIN_DELAY:
        raise ValueError(
            f"リクエスト間隔 (--delay={delay}) は GLOBAL_RULES.md §4-2 に基づき {MIN_DELAY} 秒以上である必要があります。"
        )
    return float(delay)


def is_valid_existing_pdf(filepath: str | os.PathLike[str]) -> bool:
    """既存の PDF ファイルが正常（サイズ > 100 バイトかつ %PDF- ヘッダ）か判定する。"""
    p = str(filepath)
    if not os.path.exists(p):
        return False
    try:
        if os.path.getsize(p) <= 100:
            return False
        with open(p, "rb") as f:
            return f.read(5) == b"%PDF-"
    except Exception:
        return False


_PDF_SIZE_SUFFIX_RE = re.compile(
    r"(?:"
    r"[\s\u3000]*[\(（\[［]\s*(?:PDF|ＰＤＦ)(?:ファイル|形式)?"
    r"(?:[\s\u3000:：／/,\-－ー]*[\d０-９,，]+(?:[\.．][\d０-９]+)?\s*(?:[KMGkmgＫＭＧｋｍｇ]?[BｂＢ]|キロバイト|メガバイト|ギガバイト|バイト))?\s*[\)）\]］]"
    r"|[\s\u3000]*[\(（\[［]\s*[\d０-９,，]+(?:[\.．][\d０-９]+)?\s*(?:[KMGkmgＫＭＧｋｍｇ][BｂＢ]|キロバイト|メガバイト|ギガバイト|バイト)\s*[\)）\]］]"
    r"|[\s\u3000]*[\(（\[［]\s*(?:別ウィンドウ|新しいウィンドウ|別窓|外部リンク)[^\)）\]］]*[\)）\]］]"
    r")+\s*$",
    re.IGNORECASE,
)


def strip_pdf_noise(title: Optional[str]) -> str:
    """リンク名・団体名末尾の PDF 形式/容量表記・別窓表記・重複 .pdf を繰り返し除去する。"""
    s = " ".join(str(title or "").split())
    while True:
        cleaned = _PDF_SIZE_SUFFIX_RE.sub("", s).strip()
        cleaned = re.sub(
            r"[\s\u3000]*[\(（\[［]\s*(?:PDF|ＰＤＦ)[^\)）\]］]*[\)）\]］]\s*$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        cleaned = re.sub(r"(?:\.pdf|\.ＰＤＦ)\s*$", "", cleaned, flags=re.IGNORECASE).strip()
        if cleaned == s:
            break
        s = cleaned
    return s


def normalize_pdf_filename(filename: Optional[str]) -> str:
    """保存用 PDF ファイル名から末尾の (PDF 83.6KB)/(PDF形式) 等を除去して正規化する。"""
    raw = str(filename or "").strip()
    if raw.lower().endswith(".pdf"):
        raw = raw[:-4]
    cleaned = strip_pdf_noise(raw)
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", cleaned).strip(" ._")
    if not cleaned:
        cleaned = "unnamed"
    return f"{cleaned}.pdf"


PREFECTURES: List[Tuple[str, str, str]] = [
    ("00", "総務省", "全国"),
    ("01", "北海道", "北海道"),
    ("02", "青森県", "東北"),
    ("03", "岩手県", "東北"),
    ("04", "宮城県", "東北"),
    ("05", "秋田県", "東北"),
    ("06", "山形県", "東北"),
    ("07", "福島県", "東北"),
    ("08", "茨城県", "関東"),
    ("09", "栃木県", "関東"),
    ("10", "群馬県", "関東"),
    ("11", "埼玉県", "関東"),
    ("12", "千葉県", "関東"),
    ("13", "東京都", "関東"),
    ("14", "神奈川県", "関東"),
    ("15", "新潟県", "中部"),
    ("16", "富山県", "中部"),
    ("17", "石川県", "中部"),
    ("18", "福井県", "中部"),
    ("19", "山梨県", "中部"),
    ("20", "長野県", "中部"),
    ("21", "岐阜県", "中部"),
    ("22", "静岡県", "中部"),
    ("23", "愛知県", "中部"),
    ("24", "三重県", "近畿"),
    ("25", "滋賀県", "近畿"),
    ("26", "京都府", "近畿"),
    ("27", "大阪府", "近畿"),
    ("28", "兵庫県", "近畿"),
    ("29", "奈良県", "近畿"),
    ("30", "和歌山県", "近畿"),
    ("31", "鳥取県", "中国"),
    ("32", "島根県", "中国"),
    ("33", "岡山県", "中国"),
    ("34", "広島県", "中国"),
    ("35", "山口県", "中国"),
    ("36", "徳島県", "四国"),
    ("37", "香川県", "四国"),
    ("38", "愛媛県", "四国"),
    ("39", "高知県", "四国"),
    ("40", "福岡県", "九州・沖縄"),
    ("41", "佐賀県", "九州・沖縄"),
    ("42", "長崎県", "九州・沖縄"),
    ("43", "熊本県", "九州・沖縄"),
    ("44", "大分県", "九州・沖縄"),
    ("45", "宮崎県", "九州・沖縄"),
    ("46", "鹿児島県", "九州・沖縄"),
    ("47", "沖縄県", "九州・沖縄"),
]

PREF_NAME_TO_CODE: Dict[str, str] = {name: code for code, name, _ in PREFECTURES}

MECE_4_ORG_CATEGORIES = frozenset(
    {
        "政党",
        "政党の支部",
        "政治資金団体",
        "その他の政治団体",
    }
)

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

KEIJO_CATEGORIES: Tuple[str, ...] = (
    "人件費",
    "光熱水費",
    "備品・消耗品費",
    "事務所費",
)

SEIJI_CATEGORIES: Tuple[str, ...] = (
    "組織活動費",
    "選挙関係費",
    "機関紙誌の発行その他の事業費",
    "調査研究費",
    "寄附・交付金",
    "その他の経費",
)

ALL_EXPENSE_CATEGORIES: Tuple[str, ...] = KEIJO_CATEGORIES + SEIJI_CATEGORIES

FOREIGN_COUNTRIES: Tuple[str, ...] = (
    "アメリカ", "米国", "台湾", "中国", "韓国", "朝鮮", "ブラジル", "カナダ",
    "英国", "イギリス", "フランス", "ドイツ", "ロシア", "ハワイ", "ニューヨーク",
    "ロサンゼルス", "海外", "外国", "ペルー", "オーストラリア", "満州", "樺太",
    "アルゼンチン", "フィリピン", "シンガポール", "タイ", "ベトナム", "メキシコ",
)

OCCUPATION_CATEGORIES: Tuple[str, ...] = (
    "会社役員",
    "会社員",
    "医師・医療",
    "弁護士・士業",
    "自営業・個人事業",
    "団体役員・職員",
    "農林水産業",
    "公務員・議員",
    "無職",
    "その他・不明",
    "法人・団体",
    "政治団体",
)


def load_party_colors(palette_path: Optional[str] = None) -> Dict[str, str]:
    """政党別 HEX カラー定義（デフォルト: pipeline/cleansing/dictionaries/party_colors.json SSoT）を読み込む（不在・異常時は即停止）。"""
    target = palette_path or DEFAULT_PARTY_COLORS_JSON
    if not os.path.exists(target):
        raise FileNotFoundError(f"[FAIL-FAST] Required party_colors file not found: {target}")
    with open(target, "r", encoding="utf-8") as f:
        raw = f.read()
    if str(target).lower().endswith(".js"):
        m = re.search(r"window\.PARTY_COLOR_MAP\s*=\s*(\{.*?\})\s*;", raw, re.DOTALL)
        if not m:
            raise RuntimeError(f"[FAIL-FAST] window.PARTY_COLOR_MAP not found in: {target}")
        data = json.loads(m.group(1))
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"[FAIL-FAST] Invalid JSON in party_colors file: {target}") from exc
    if not isinstance(data, dict) or not data:
        raise RuntimeError(f"[FAIL-FAST] party_colors mapping is empty or invalid in: {target}")
    return {str(k): str(v) for k, v in data.items()}


_PARTY_COLOR_MAP: Dict[str, str] = load_party_colors()

PARTIES: List[Tuple[str, str, str]] = [
    ("自民", "自由民主党", _PARTY_COLOR_MAP.get("自民", "#64748B")),
    ("立憲", "立憲民主党", _PARTY_COLOR_MAP.get("立憲", "#64748B")),
    ("維新", "日本維新の会", _PARTY_COLOR_MAP.get("維新", "#64748B")),
    ("国民", "国民民主党", _PARTY_COLOR_MAP.get("国民", "#64748B")),
    ("公明", "公明党", _PARTY_COLOR_MAP.get("公明", "#64748B")),
    ("参政", "参政党", _PARTY_COLOR_MAP.get("参政", "#64748B")),
    ("みらい", "チームみらい", _PARTY_COLOR_MAP.get("みらい", "#64748B")),
    ("共産", "日本共産党", _PARTY_COLOR_MAP.get("共産", "#64748B")),
    ("いのち", "いのちの党（旧・れいわ新選組）", _PARTY_COLOR_MAP.get("いのち", "#64748B")),
    ("社民", "社会民主党", _PARTY_COLOR_MAP.get("社民", "#64748B")),
    ("保守", "日本保守党", _PARTY_COLOR_MAP.get("保守", "#64748B")),
    ("中道", "中道改革連合", _PARTY_COLOR_MAP.get("中道", "#64748B")),
    ("民主改革の会", "民主改革の会", _PARTY_COLOR_MAP.get("民主改革の会", "#64748B")),
    ("沖縄", "沖縄の風", _PARTY_COLOR_MAP.get("沖縄", "#0284C7")),
    ("無所属", "無所属", _PARTY_COLOR_MAP.get("無所属", "#64748B")),
]

PARTY_MATCH_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("自民", ("自由民主党", "自民党", "国民政治協会")),
    ("立憲", ("立憲民主党",)),
    ("維新", ("日本維新の会", "維新の会")),
    ("国民", ("国民民主党",)),
    ("公明", ("公明党",)),
    ("共産", ("日本共産党",)),
    ("参政", ("参政党",)),
    ("社民", ("社会民主党", "社民党")),
    ("いのち", ("いのちの党", "れいわ新選組")),
    ("みらい", ("チームみらい",)),
    ("保守", ("日本保守党",)),
    ("中道", ("中道改革連合",)),
    ("民主改革の会", ("民主改革の会",)),
]


def has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


_has_column = has_column


def norm_org_lookup_key(name: str) -> str:
    return re.sub(r"[\s\u3000]+", "", unicodedata.normalize("NFKC", name or "")).strip()


_norm_org_lookup_key = norm_org_lookup_key


def infer_party_from_text(text: str) -> Tuple[Optional[str], str]:
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    if not s:
        return None, ""
    for party_name, keywords in PARTY_MATCH_RULES:
        for kw in keywords:
            if kw in s:
                return party_name, kw
    return None, ""


_infer_party_from_text = infer_party_from_text


def normalize_fiscal_year(label: Optional[str], default: str = "R7") -> str:
    """年度表記（令和7年分 / R7 / 2025 等）を 'R6', 'R7' 形式へ正規化する。"""
    text = (label or "").strip()
    if not text:
        return default
    if re.fullmatch(r"R\d+", text, re.IGNORECASE):
        return text.upper()
    m_reiwa = re.search(r"令和\s*(\d+|元)\s*年", text)
    if m_reiwa:
        num = 1 if m_reiwa.group(1) == "元" else int(m_reiwa.group(1))
        return f"R{num}"
    m_west = re.search(r"(20[12]\d)", text)
    if m_west:
        yr = int(m_west.group(1))
        if yr >= 2019:
            return f"R{yr - 2018}"
    return text


_normalize_fiscal_year = normalize_fiscal_year


def resolve_pref_code(name: Optional[str], default: Optional[str] = None) -> Optional[str]:
    """都道府県名または '総務省'/'全国' を pref_code ('00'..'47') へ変換する。"""
    s = (name or "").strip()
    if not s:
        return default
    if s in ("全国", "総務省", "総務大臣"):
        return "00"
    if s in PREF_NAME_TO_CODE:
        return PREF_NAME_TO_CODE[s]
    return default


_resolve_pref_code = resolve_pref_code


def extract_pdf_filename(local_pdf_path: Optional[str], pdf_url: Optional[str] = None) -> str:
    """ローカル PDF パスまたは URL からデータソースとなる PDF ファイル名（basename）を抽出する。"""
    p = (local_pdf_path or "").strip()
    if p:
        return os.path.basename(p.replace("\\", "/"))
    u = (pdf_url or "").strip()
    if u:
        path = urlparse(u).path or ""
        if path:
            return unquote(os.path.basename(path))
    return ""


def extract_org_pdf_filename(pdf_url: Optional[str], fallback_local_path: Optional[str] = None) -> str:
    """公式公表 URL（または元パス）から元の PDF ファイル名（org_source_pdf_name）を抽出する。"""
    u = (pdf_url or "").strip()
    if u:
        path = urlparse(u).path or ""
        if path:
            fn = unquote(os.path.basename(path))
            if fn:
                return fn
    return extract_pdf_filename(fallback_local_path, None)


def normalize_prefecture_from_address(
    address: str,
    hint_prefecture: str = "",
    address_resolver: Optional[Any] = None,
) -> str:
    """住所文字列から ABR ジオコーダー経由で都道府県名（47都道府県・日本国外・不明）を解決する（Fail-Fast）。"""
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", address or ""))
    if not s or s in ("-", "―", "不明", "なし"):
        return "不明"
    from .cleansing.address import clean_address as _clean_addr_pref

    res_pref = str(
        _clean_addr_pref(address, resolver=address_resolver, hint_prefecture=hint_prefecture).extra.get("prefecture")
        or ""
    ).strip()
    if res_pref:
        return res_pref
    for fc in FOREIGN_COUNTRIES:
        if fc in s:
            return "日本国外"
    if re.search(r"[A-Za-z]{4,}", s):
        return "日本国外"
    return "不明"


def normalize_occupation(occ_raw: str, donor_type: str = "個人") -> str:
    """職業文字列を代表カテゴリへ正規化する。法人・政治団体は団体種別を返す。"""
    dt = (donor_type or "").strip()
    if dt == "政治団体":
        return "政治団体"
    if "法人" in dt:
        return "法人・団体"

    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", occ_raw or ""))
    if not s or s in ("-", "―", "不明", "なし", "未記載"):
        return "その他・不明"
    if re.search(r"無職|主婦|主夫|年金|退職|無$", s):
        return "無職"
    if re.search(r"(?:医師|歯科医|医|看護|薬剤|獣医|病院|クリニック|医療法人)", s):
        return "医師・医療"
    if re.search(r"(?:弁護士|税理士|公認会計士|司法書士|行政書士|社会保険労務士|弁理士|不動産鑑定士|士業)", s):
        return "弁護士・士業"
    if re.search(r"(?:団体役員|団体職員|組合|労組|協会|NPO|法人役員|学校|宗教|福祉|商工会|医師会|漁協|農協|JA|生協)", s):
        return "団体役員・職員"
    if re.search(r"(?:会社役員|役員|代表取締役|取締役|監査役|執行役|社長|会長|専務|常務|企業経営|経営者|実業家|代表者)", s):
        return "会社役員"
    if re.search(r"(?:会社員|社員|従業員|サラリーマン|勤務|銀行員|事務員|エンジニア|研究員|記者|パート|アルバイト)", s):
        return "会社員"
    if re.search(r"(?:公務員|議員|大臣|知事|市長|区長|町長|村長|教諭|教員|教授|講師|教職|自衛官|警察官)", s):
        return "公務員・議員"
    if re.search(r"(?:農業|林業|漁業|水産業|酪農|畜産|農家|漁師|農林)", s):
        return "農林水産業"
    if re.search(r"(?:自営業|自営|個人事業|商店|飲食|小売|建設|不動産業|商業|工業|作家|デザイナー|芸術|住職|僧侶|牧師|神職|投資)", s):
        return "自営業・個人事業"
    return "その他・不明"


CORP_RECIPIENT_RE = re.compile(
    r"(?:株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|公益社団法人|"
    r"一般財団法人|公益財団法人|医療法人|学校法人|社会福祉法人|宗教法人|"
    r"特定非営利活動法人|NPO法人|協同組合|農協|農業協同組合|漁協|労組|労働組合|地方本部|中央本部|監査法人|税理士法人|弁護士法人|"
    r"司法書士法人|行政書士法人|社会保険労務士法人|㈱|㈲|\(株\)|\(有\)|"
    r"ホテル|会館|ファイナンス|航空|エアライン|旅客鉄道|鉄道|JR|郵便局|郵便|日本郵便|NTT|KDDI|ANA|JAL|NHK|JTB|TKC|ENEOS|"
    r"電力|ガス|水道|印刷|新聞|通信社|通信|放送|テレビ|銀行|信用金庫|信用組合|商工会議所|商工会|青年会議所|"
    r"証券|保険|リース|レンタリース|レンタカー|運輸|運送|急便|宅配|交通|タクシー|観光|トラベル|リゾート|"
    r"会館|ホール|ビル(?:ディング)?|不動産|商事|物産|企画|制作|コンサル|メディア|エージェンシー|"
    r"システム|ソフトウェア|ステーション|センター|サービス|事務所|商店|食堂|割烹|別邸|茶屋|フローリスト|"
    r"神社|寺院|学園|大学|病院|クリニック|薬局|デンキ|電機|電器|自動車|石油|百貨店|"
    r"ストア|ショップ|マート|Amazon|アマゾン|Google|Microsoft|Apple|Meta|Yahoo|LINE|the\s+b|TAXI|Bellecote)"
)

POLITICAL_RECIPIENT_RE = re.compile(
    r"(?:支部|総支部|後援会|政治連盟|連盟|政経|研究会|研究所|懇話会|懇和会|同友会|部会|協議会|委員会|政策会|"
    r"フォーラム|ネットワーク|の会|みんなの会|を育てる会|育てる会|つくる会|創る会|を支援する会|を守る会|守る会|励ます会|支える会|党)$"
)


def infer_recipient_type(
    payee_name: str,
    is_other_aggregate: bool = False,
    matched_org_id: Optional[int] = None,
) -> str:
    """支出先名称と団体突合結果から受領者区分を推定する。"""
    if is_other_aggregate:
        return "その他集約"
    if matched_org_id is not None:
        return "政治団体"
    name = unicodedata.normalize("NFKC", payee_name or "").strip()
    if CORP_RECIPIENT_RE.search(name):
        return "法人その他の団体"
    if POLITICAL_RECIPIENT_RE.search(name):
        return "政治団体"
    return "個人" if name else "不明"


STRICT_DATE_RE = re.compile(r"^(?:R\d{1,2}\.\d{1,2}(?:\.\d{1,2})?|\d{4}\.\d{1,2}\.\d{1,2}|\d{1,2}\.\d{1,2})$")


def normalize_and_validate_date(date_str: Optional[str]) -> str:
    """取引日付を R7.5.2 / 5.30 形式へ正規化し、不正文字列（0-0-0 や住所断片等）は空文字へ正規化する。"""
    s = unicodedata.normalize("NFKC", str(date_str or "")).strip()
    s = re.sub(r"\s+", "", s)
    if not s:
        return ""
    s = re.sub(r"^[只HＨ]", "R", s)
    s = re.sub(r"^0{2,}(?=R?\d{1,2}[./])", "", s)
    m = re.search(r"(R\d{1,2}|20\d{2})[./年-](\d{1,2})(?:[./月-](\d{1,2}))?", s)
    if m:
        yr, mo, dy = m.group(1), int(m.group(2)), m.group(3)
        if yr.startswith("20"):
            ry = int(yr) - 2018
            yr = f"R{ry}" if ry >= 1 else yr
        cand = f"{yr}.{mo}.{int(dy)}" if dy is not None else f"{yr}.{mo}"
        return cand if STRICT_DATE_RE.fullmatch(cand) else ""
    m2 = re.search(r"(\d{1,2})[./月-](\d{1,2})", s)
    if m2:
        cand = f"{int(m2.group(1))}.{int(m2.group(2))}"
        return cand if STRICT_DATE_RE.fullmatch(cand) else ""
    return ""
