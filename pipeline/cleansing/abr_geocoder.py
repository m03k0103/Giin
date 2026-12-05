# -*- coding: utf-8 -*-
"""Digital Agency Japan (ABR) geocoder adapter with REST/CLI backends, SQLite cache, and safe fallback."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import shutil
import sqlite3
import subprocess
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from .address import AddressResolverProtocol, DefaultAdminAddressResolver, ParsedAddressParts

DEFAULT_ABR_CACHE_DB = r"D:\dev\Giin\data\private\abr_geocode_cache.db"
DEFAULT_ABR_ENDPOINT = "http://127.0.0.1:3000/geocode"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class AbrGeocodeResult:
    """Structured address decomposition returned by @digital-go-jp/abr-geocoder."""

    input_address: str
    output: str
    pref: str
    city: str
    town: str
    block: str
    addr1: str
    other: str
    lg_code: str
    town_id: str
    lat: Optional[float]
    lon: Optional[float]
    match_level: int

    def to_banchi(self) -> str:
        num_parts = [p for p in (self.block, self.addr1) if p]
        joined = "-".join(num_parts)
        if self.other:
            return f"{joined} {self.other}".strip() if joined else self.other
        return joined

    def to_parsed_parts(self) -> ParsedAddressParts:
        return ParsedAddressParts(
            prefecture=self.pref,
            municipality=self.city,
            town=self.town,
            banchi=self.to_banchi(),
        )


def _as_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _as_float(val: Any) -> Optional[float]:
    try:
        return float(val) if val is not None and val != "" else None
    except (TypeError, ValueError):
        return None


def _parse_single_abr_item(obj: Dict[str, Any]) -> Optional[AbrGeocodeResult]:
    if not isinstance(obj, dict):
        return None
    query = obj.get("query") if isinstance(obj.get("query"), dict) else {}
    res = obj.get("result") if isinstance(obj.get("result"), dict) else obj
    if not isinstance(res, dict):
        return None

    return AbrGeocodeResult(
        input_address=str(query.get("input") or obj.get("input") or ""),
        output=str(res.get("output") or ""),
        pref=str(res.get("pref") or ""),
        city=str(res.get("city") or ""),
        town=str(res.get("town") or ""),
        block=str(res.get("block") or ""),
        addr1=str(res.get("addr1") or ""),
        other=str(res.get("other") or ""),
        lg_code=str(res.get("lg_code") or ""),
        town_id=str(res.get("town_id") or ""),
        lat=_as_float(res.get("lat")),
        lon=_as_float(res.get("lon")),
        match_level=_as_int(res.get("match_level"), 0),
    )


def parse_abr_json_payload(payload: Any) -> Optional[AbrGeocodeResult]:
    """Parse single ABR geocoder JSON output string or object into AbrGeocodeResult."""
    results = parse_abr_json_list(payload)
    return results[0] if results else None


def parse_abr_json_list(payload: Any) -> List[AbrGeocodeResult]:
    """Parse ABR geocoder JSON (list, dict, or NDJSON text) into structured results."""
    data = payload
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return []
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # NDJSON fallback: 1 JSON object per line
            out: List[AbrGeocodeResult] = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = _parse_single_abr_item(json.loads(line))
                    if item is not None:
                        out.append(item)
                except json.JSONDecodeError:
                    continue
            return out

    if isinstance(data, list):
        out = []
        for entry in data:
            item = _parse_single_abr_item(entry)
            if item is not None:
                out.append(item)
        return out
    if isinstance(data, dict):
        item = _parse_single_abr_item(data)
        return [item] if item is not None else []
    return []


class AbrGeocoderResolver:
    """AddressResolverProtocol adapter backed by Digital Agency ABR geocoder + SQLite cache + fallback."""

    def __init__(
        self,
        endpoint_url: Optional[str] = DEFAULT_ABR_ENDPOINT,
        cli_command: str = "abrg",
        mode: str = "auto",
        cache_db_path: Optional[str] = DEFAULT_ABR_CACHE_DB,
        min_match_level: int = 2,
        timeout_sec: float = 3.0,
        fallback: Optional[AddressResolverProtocol] = None,
        http_getter: Optional[Callable[[str, float], str]] = None,
        cli_runner: Optional[Callable[[List[str], str, float], str]] = None,
    ) -> None:
        self.endpoint_url = (endpoint_url or "").strip() or None
        self.cli_command = cli_command
        self.mode = mode
        self.cache_db_path = cache_db_path
        self.min_match_level = min_match_level
        self.timeout_sec = timeout_sec
        self.fallback = fallback or DefaultAdminAddressResolver()
        self._http_getter = http_getter or self._default_http_get
        self._cli_runner = cli_runner or self._default_cli_run
        self._cache_conn: Optional[sqlite3.Connection] = None
        self.last_result: Optional[AbrGeocodeResult] = None
        self._rest_disabled: bool = False
        self._cli_disabled: bool = False

    @staticmethod
    def _default_http_get(url: str, timeout: float) -> str:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")

    @staticmethod
    def _default_cli_run(cmd: List[str], stdin_text: str, timeout: float) -> str:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"abrg exited with {proc.returncode}: {proc.stderr.strip()}")
        return proc.stdout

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
            CREATE TABLE IF NOT EXISTS abr_cache (
                input_key TEXT PRIMARY KEY,
                result_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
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

    def _cache_get(self, address: str) -> Optional[AbrGeocodeResult]:
        conn = self._get_cache_conn()
        if conn is None:
            return None
        row = conn.execute("SELECT result_json FROM abr_cache WHERE input_key = ?", (address,)).fetchone()
        if not row:
            return None
        return parse_abr_json_payload(row[0])

    def _cache_put(self, address: str, res: AbrGeocodeResult) -> None:
        conn = self._get_cache_conn()
        if conn is None:
            return
        payload = json.dumps(
            {
                "query": {"input": res.input_address or address},
                "result": {
                    "output": res.output,
                    "pref": res.pref,
                    "city": res.city,
                    "town": res.town,
                    "block": res.block,
                    "addr1": res.addr1,
                    "other": res.other,
                    "lg_code": res.lg_code,
                    "town_id": res.town_id,
                    "lat": res.lat,
                    "lon": res.lon,
                    "match_level": res.match_level,
                },
            },
            ensure_ascii=False,
        )
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO abr_cache (input_key, result_json, updated_at) VALUES (?, ?, ?)",
                (address, payload, _utc_now()),
            )

    def _query_rest(self, address: str) -> Optional[AbrGeocodeResult]:
        if not self.endpoint_url:
            return None
        qs = urllib.parse.urlencode({"address": address, "format": "json"})
        sep = "&" if "?" in self.endpoint_url else "?"
        url = f"{self.endpoint_url}{sep}{qs}"
        raw = self._http_getter(url, self.timeout_sec)
        return parse_abr_json_payload(raw)

    def _query_cli_batch(self, addresses: List[str]) -> List[Optional[AbrGeocodeResult]]:
        if not addresses:
            return []
        if self._cli_runner is self._default_cli_run and shutil.which(self.cli_command) is None:
            return [None] * len(addresses)
        stdin_text = "\n".join(addresses) + "\n"
        raw = self._cli_runner([self.cli_command, "-"], stdin_text, max(self.timeout_sec, len(addresses) * 0.5))
        parsed = parse_abr_json_list(raw)
        by_input = {r.input_address: r for r in parsed if r.input_address}
        results: List[Optional[AbrGeocodeResult]] = []
        for idx, addr in enumerate(addresses):
            if addr in by_input:
                results.append(by_input[addr])
            elif idx < len(parsed):
                results.append(parsed[idx])
            else:
                results.append(None)
        return results

    def is_available(self) -> bool:
        """Check whether either REST server or abrg CLI binary is reachable."""
        if self.mode == "off":
            return False
        if self.mode in ("auto", "rest") and self.endpoint_url:
            try:
                res = self._query_rest("東京都千代田区")
                if res is not None:
                    return True
            except Exception:
                pass
        if self.mode in ("auto", "cli"):
            if shutil.which(self.cli_command) is not None:
                return True
        return False

    def geocode(self, address: str) -> Optional[AbrGeocodeResult]:
        """Resolve a single address via cache -> REST -> CLI, returning None on unavailable/failure."""
        key = (address or "").strip()
        if not key or self.mode == "off":
            return None

        cached = self._cache_get(key)
        if cached is not None:
            return cached

        if self.mode in ("auto", "rest") and self.endpoint_url and not self._rest_disabled:
            try:
                res = self._query_rest(key)
                if res is not None:
                    self._cache_put(key, res)
                    return res
            except Exception:
                # Circuit-break unreachable local REST endpoint to avoid per-row timeout penalties
                self._rest_disabled = True
                if self.mode == "rest":
                    return None

        if self.mode in ("auto", "cli") and not self._cli_disabled:
            if self._cli_runner is self._default_cli_run and shutil.which(self.cli_command) is None:
                self._cli_disabled = True
                return None
            try:
                batch = self._query_cli_batch([key])
                if batch and batch[0] is not None:
                    self._cache_put(key, batch[0])
                    return batch[0]
            except Exception:
                self._cli_disabled = True
                return None
        return None

    def geocode_batch(self, addresses: List[str]) -> List[Optional[AbrGeocodeResult]]:
        """Geocode multiple addresses efficiently, consulting SQLite cache first."""
        out: List[Optional[AbrGeocodeResult]] = [None] * len(addresses)
        missing_indices: List[int] = []
        for idx, addr in enumerate(addresses):
            key = (addr or "").strip()
            if not key or self.mode == "off":
                continue
            cached = self._cache_get(key)
            if cached is not None:
                out[idx] = cached
            else:
                missing_indices.append(idx)

        if not missing_indices:
            return out

        if self.mode == "cli" or (
            self.mode == "auto" and shutil.which(self.cli_command) is not None and not self.endpoint_url
        ):
            try:
                batch_inputs = [addresses[i].strip() for i in missing_indices]
                batch_res = self._query_cli_batch(batch_inputs)
                for idx, res in zip(missing_indices, batch_res):
                    if res is not None:
                        self._cache_put(addresses[idx].strip(), res)
                        out[idx] = res
                return out
            except Exception:
                pass

        for idx in missing_indices:
            res = self.geocode(addresses[idx])
            out[idx] = res
        return out

    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        """Implement AddressResolverProtocol with automatic fallback to DefaultAdminAddressResolver."""
        self.last_result = None
        abr_res = self.geocode(compact_addr)
        if abr_res is not None and abr_res.match_level >= self.min_match_level and abr_res.city:
            self.last_result = abr_res
            return abr_res.to_parsed_parts()
        return self.fallback.resolve(compact_addr)
