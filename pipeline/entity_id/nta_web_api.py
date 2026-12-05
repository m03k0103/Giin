# -*- coding: utf-8 -*-
"""National Tax Agency (NTA) Corporate Number Web-API v4 client and hybrid local+API resolver."""

from dataclasses import dataclass
from datetime import datetime, timezone
import os
import sqlite3
import time
from typing import Callable, Dict, List, Optional
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from ..cleansing.name import clean_name
from .nta_index import DEFAULT_NTA_INDEX_DB_PATH, normalize_corp_key
from .resolver import CorporateNumberResolverProtocol, LocalNtaCorporateResolver
from .validator import is_valid_corporate_number

DEFAULT_NTA_WEBAPI_CACHE_DB = r"D:\dev\Giin\data\private\nta_corp\nta_webapi_cache.db"
NTA_API_NAME_URL = "https://api.houjin-bangou.nta.go.jp/4/name"
NTA_API_NUM_URL = "https://api.houjin-bangou.nta.go.jp/4/num"

PREF_TO_JIS_CODE: Dict[str, str] = {
    "北海道": "01", "青森県": "02", "岩手県": "03", "宮城県": "04", "秋田県": "05",
    "山形県": "06", "福島県": "07", "茨城県": "08", "栃木県": "09", "群馬県": "10",
    "埼玉県": "11", "千葉県": "12", "東京都": "13", "神奈川県": "14", "新潟県": "15",
    "富山県": "16", "石川県": "17", "福井県": "18", "山梨県": "19", "長野県": "20",
    "岐阜県": "21", "静岡県": "22", "愛知県": "23", "三重県": "24", "滋賀県": "25",
    "京都府": "26", "大阪府": "27", "兵庫県": "28", "奈良県": "29", "和歌山県": "30",
    "鳥取県": "31", "島根県": "32", "岡山県": "33", "広島県": "34", "山口県": "35",
    "徳島県": "36", "香川県": "37", "愛媛県": "38", "高知県": "39", "福岡県": "40",
    "佐賀県": "41", "長崎県": "42", "熊本県": "43", "大分県": "44", "宮崎県": "45",
    "鹿児島県": "46", "沖縄県": "47",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class NtaCorporationRecord:
    """Single <corporation> item returned by NTA Web-API v4 (type=12 UTF-8 XML)."""

    corporate_number: str
    name: str
    prefecture: str
    city: str
    street: str
    post_code: str
    kind: str
    close_date: str


def parse_nta_xml_response(xml_text: str) -> List[NtaCorporationRecord]:
    """Parse UTF-8 XML returned by NTA Web-API v4 into NtaCorporationRecord entries."""
    text = (xml_text or "").strip()
    if not text:
        return []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []

    def _txt(elem: ET.Element, tag: str) -> str:
        child = elem.find(tag)
        return (child.text or "").strip() if child is not None and child.text else ""

    records: List[NtaCorporationRecord] = []
    for corp in root.findall(".//corporation"):
        cnum = _txt(corp, "corporateNumber")
        cname = _txt(corp, "name")
        if not cnum or not cname:
            continue
        records.append(
            NtaCorporationRecord(
                corporate_number=cnum,
                name=cname,
                prefecture=_txt(corp, "prefectureName"),
                city=_txt(corp, "cityName"),
                street=_txt(corp, "streetNumber"),
                post_code=_txt(corp, "postCode"),
                kind=_txt(corp, "kind"),
                close_date=_txt(corp, "closeDate"),
            )
        )
    return records


class NtaWebApiCorporateResolver:
    """Official NTA Web-API v4 resolver (uses NTA_APP_ID env var, SQLite cache, and rate limiting)."""

    def __init__(
        self,
        app_id: Optional[str] = None,
        cache_db_path: Optional[str] = DEFAULT_NTA_WEBAPI_CACHE_DB,
        timeout_sec: float = 5.0,
        min_interval_sec: float = 0.3,
        http_getter: Optional[Callable[[str, float], str]] = None,
    ) -> None:
        self.app_id = (app_id if app_id is not None else os.environ.get("NTA_APP_ID", "")).strip()
        self.cache_db_path = cache_db_path
        self.timeout_sec = timeout_sec
        self.min_interval_sec = min_interval_sec
        self._http_getter = http_getter or self._default_http_get
        self._last_call_ts: float = 0.0
        self._cache_conn: Optional[sqlite3.Connection] = None

    def is_configured(self) -> bool:
        """Return True only when an NTA application ID is available."""
        return bool(self.app_id)

    @staticmethod
    def _default_http_get(url: str, timeout: float) -> str:
        req = urllib.request.Request(url, headers={"Accept": "application/xml"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def _get_cache_conn(self) -> Optional[sqlite3.Connection]:
        if not self.cache_db_path:
            return None
        if self._cache_conn is not None:
            return self._cache_conn
        if self.cache_db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.cache_db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.cache_db_path)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS nta_api_cache (
                cache_key TEXT PRIMARY KEY,
                response_xml TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        self._cache_conn = conn
        return conn

    def close(self) -> None:
        if self._cache_conn is not None:
            self._cache_conn.close()
            self._cache_conn = None

    def _fetch_xml(self, base_url: str, params: Dict[str, str]) -> str:
        cache_key = f"{base_url}?{urllib.parse.urlencode(sorted(params.items()))}"
        conn = self._get_cache_conn()
        if conn is not None:
            row = conn.execute("SELECT response_xml FROM nta_api_cache WHERE cache_key = ?", (cache_key,)).fetchone()
            if row:
                return str(row[0])

        if self.min_interval_sec > 0 and self._last_call_ts > 0:
            gap = time.monotonic() - self._last_call_ts
            if gap < self.min_interval_sec:
                time.sleep(self.min_interval_sec - gap)

        query_params = {"id": self.app_id, **params}
        url = f"{base_url}?{urllib.parse.urlencode(query_params)}"
        xml_text = self._http_getter(url, self.timeout_sec)
        self._last_call_ts = time.monotonic()

        if conn is not None and xml_text:
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO nta_api_cache (cache_key, response_xml, fetched_at) VALUES (?, ?, ?)",
                    (cache_key, xml_text, _utc_now()),
                )
        return xml_text

    def fetch_by_name(self, name: str, prefecture: str = "", mode: str = "2") -> List[NtaCorporationRecord]:
        """Query NTA Web-API /4/name endpoint using UTF-8 XML (type=12)."""
        if not self.is_configured() or not (name or "").strip():
            return []
        params: Dict[str, str] = {
            "name": name.strip(),
            "type": "12",
            "mode": mode,
            "close": "0",
            "history": "0",
        }
        jis_code = PREF_TO_JIS_CODE.get((prefecture or "").strip())
        if jis_code:
            params["address"] = jis_code
        xml_text = self._fetch_xml(NTA_API_NAME_URL, params)
        return parse_nta_xml_response(xml_text)

    def fetch_by_number(self, corporate_number: str) -> Optional[NtaCorporationRecord]:
        """Query NTA Web-API /4/num endpoint for a 13-digit corporate number."""
        num = (corporate_number or "").strip()
        if not self.is_configured() or not is_valid_corporate_number(num):
            return None
        xml_text = self._fetch_xml(NTA_API_NUM_URL, {"number": num, "type": "12", "history": "0"})
        recs = parse_nta_xml_response(xml_text)
        return recs[0] if recs else None

    def resolve_corporate_number(
        self,
        name: str,
        prefecture: str = "",
        address: str = "",
    ) -> Optional[str]:
        """Resolve an unambiguous corporate number via Web-API v4, returning None if unconfigured or ambiguous."""
        if not self.is_configured():
            return None

        cleansed = clean_name(name)
        key = normalize_corp_key(cleansed.entity_key or name)
        if not key:
            return None
        cand_keys = LocalNtaCorporateResolver._candidate_entity_keys(key)

        records: List[NtaCorporationRecord] = []
        for ck in cand_keys:
            try:
                hits = self.fetch_by_name(ck, prefecture=prefecture, mode="2")
            except Exception:
                return None
            exact_hits = [r for r in hits if normalize_corp_key(r.name) in cand_keys]
            if exact_hits:
                records = exact_hits
                break

        if not records:
            # Partial match (mode=1) then filter strictly by canonical key
            try:
                hits = self.fetch_by_name(cand_keys[0], prefecture=prefecture, mode="1")
            except Exception:
                return None
            records = [r for r in hits if normalize_corp_key(r.name) in cand_keys]

        if not records:
            return None

        active = [r for r in records if not r.close_date]
        pool = active if active else records

        if len(pool) == 1:
            return pool[0].corporate_number if is_valid_corporate_number(pool[0].corporate_number) else None

        pref_clean = (prefecture or "").strip()
        if pref_clean:
            pref_matches = [r for r in pool if r.prefecture == pref_clean]
            if len(pref_matches) == 1:
                num = pref_matches[0].corporate_number
                return num if is_valid_corporate_number(num) else None
            if pref_matches:
                pool = pref_matches

        addr_compact = normalize_corp_key(address)
        if addr_compact:
            city_matches = [r for r in pool if r.city and normalize_corp_key(r.city) in addr_compact]
            if len(city_matches) == 1:
                num = city_matches[0].corporate_number
                return num if is_valid_corporate_number(num) else None

        return None


class HybridCorporateResolver:
    """Two-stage corporate number resolver: local 5.86M NTA index first, then Web-API v4 fallback."""

    def __init__(
        self,
        local_resolver: Optional[LocalNtaCorporateResolver] = None,
        web_resolver: Optional[NtaWebApiCorporateResolver] = None,
        index_db_path: Optional[str] = DEFAULT_NTA_INDEX_DB_PATH,
    ) -> None:
        self.local_resolver = local_resolver or LocalNtaCorporateResolver(index_db_path=index_db_path)
        self.web_resolver = web_resolver or NtaWebApiCorporateResolver()

    def close(self) -> None:
        self.local_resolver.close()
        self.web_resolver.close()

    def resolve_corporate_number(
        self,
        name: str,
        prefecture: str = "",
        address: str = "",
    ) -> Optional[str]:
        hit = self.local_resolver.resolve_corporate_number(name, prefecture=prefecture, address=address)
        if hit:
            return hit
        if self.web_resolver.is_configured():
            return self.web_resolver.resolve_corporate_number(name, prefecture=prefecture, address=address)
        return None
