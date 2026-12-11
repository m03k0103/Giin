# -*- coding: utf-8 -*-
"""Digital Agency Japan (ABR) geocoder adapter with v2.3.1 JSON schema, SQLite cache, and Fail-Fast enforcement."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from .address import AddressResolverProtocol, ParsedAddressParts, _VALID_PREFS

_GIIN_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_ABRG_DIR = str(_GIIN_ROOT / "data" / "private" / "abr_geocoder")
DEFAULT_ABR_CACHE_DB = str(_GIIN_ROOT / "data" / "private" / "abr_geocode_cache.db")
DEFAULT_IRREGULAR_LOG_PATH = str(_GIIN_ROOT / "data" / "private" / "irregular_records.jsonl")
DEFAULT_ABR_PORT = 8013
DEFAULT_ABR_ENDPOINT = f"http://127.0.0.1:{DEFAULT_ABR_PORT}/geocode"
_CANARY_PROBE_ADDRESS = "東京都千代田区永田町1-7-1"

_MATCH_LEVEL_MAP: Dict[str, int] = {
    "unknown": 0,
    "prefecture": 1,
    "city": 2,
    "machiaza": 3,
    "machiaza_detail": 4,
    "parcel": 5,
    "residential_block": 6,
    "residential_detail": 7,
}

# Used strictly when ABR returns match_level=="city" (town omitted in ABR result.oaza_cho)
_BANCHI_START_RE = re.compile(
    r"(?="
    r"\d"
    r"|(?:[〇零一二三四五六七八九十百千]+(?:丁目|番地|番(?!町)|号|[ー―−‐\-]|の(?=[〇零一二三四五六七八九十\d])))"
    r")"
)

_MAX_ABR_ADDRESS_LEN = 60
_FORM_HEADER_BOILERPLATE_MARKERS = (
    "支出を受けた者の住所",
    "寄附をした者の住所",
    "主たる事務所の所在地",
    "団体にあっては",
)
_CONSECUTIVE_HYPHENS_RE = re.compile(r"[-―−‐－]{2,}|ー{2,}")
_ASCII_HYPHEN_CHARS = "-―−‐－"


def append_irregular_record(
    record: Dict[str, Any],
    log_path: Optional[str] = DEFAULT_IRREGULAR_LOG_PATH,
) -> None:
    """Append a structured irregular-data record to JSONL ledger for post-run review."""
    if not log_path:
        return
    try:
        p = Path(log_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        entry = {"timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **record}
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _detect_irregular_address_reason(addr: str) -> Optional[str]:
    """Detect OCR hallucinations / multi-row merges that are unparseable or trigger ReDoS in Node.js ABR."""
    if any(marker in addr for marker in _FORM_HEADER_BOILERPLATE_MARKERS):
        return "form_header_boilerplate"
    if len(addr) > _MAX_ABR_ADDRESS_LEN:
        return "exceeds_max_len"
    if _CONSECUTIVE_HYPHENS_RE.search(addr):
        return "consecutive_hyphens"
    if sum(addr.count(ch) for ch in _ASCII_HYPHEN_CHARS) >= 5:
        return "excessive_hyphen_segments"
    if sum(1 for pf in _VALID_PREFS if pf in addr) >= 2:
        return "multi_prefecture_concat"
    return None


class RequiredResourceUnavailableError(RuntimeError):
    """Raised when a required local service or master dataset is unavailable (Fail-Fast)."""


class AbrGeocoderUnavailableError(RequiredResourceUnavailableError):
    """Raised when the Digital Agency ABR geocoder server or CLI fails or is unreachable."""


def resolve_default_abr_endpoint(abrg_dir: str = DEFAULT_ABRG_DIR) -> str:
    """Resolve ABR REST endpoint URL from ABR_GEOCODER_URL -> .server_port -> default port 8013."""
    env_url = os.environ.get("ABR_GEOCODER_URL", "").strip()
    if env_url:
        return env_url
    port_file = Path(abrg_dir) / ".server_port"
    if port_file.exists():
        try:
            txt = port_file.read_text(encoding="utf-8").strip()
            if txt.isdigit():
                return f"http://127.0.0.1:{txt}/geocode"
        except Exception:
            pass
    return DEFAULT_ABR_ENDPOINT


def _resolve_default_cli_paths(abrg_dir: str = DEFAULT_ABRG_DIR) -> Optional[List[str]]:
    base = Path(abrg_dir) / "runtime"
    node_exe = base / "node-v22.23.5-win-x64" / ("node.exe" if os.name == "nt" else "node")
    cli_js = (
        base
        / "app"
        / "node_modules"
        / "@digital-go-jp"
        / "abr-geocoder"
        / "build"
        / "interface"
        / "cli"
        / "cli.js"
    )
    if node_exe.exists() and cli_js.exists():
        return [str(node_exe), str(cli_js), "geocode", "--abrgDir", abrg_dir]
    return None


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
            if joined:
                # e.g. chome ("2丁目") + remainder ("8-1") or ("-1") -> "2丁目8-1"
                if joined.endswith("丁目") or self.other.startswith("-"):
                    return f"{joined}{self.other}"
                return f"{joined} {self.other}".strip()
            return self.other
        return joined

    def to_parsed_parts(self) -> ParsedAddressParts:
        return ParsedAddressParts(
            prefecture=self.pref,
            municipality=self.city,
            town=self.town,
            banchi=self.to_banchi(),
        )


def _as_match_level(val: Any, default: int = 0) -> int:
    if isinstance(val, str):
        key = val.strip().lower()
        if key in _MATCH_LEVEL_MAP:
            return _MATCH_LEVEL_MAP[key]
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _as_float(val: Any) -> Optional[float]:
    try:
        return float(val) if val is not None and val != "" else None
    except (TypeError, ValueError):
        return None


def _split_unmatched_town_and_banchi(text: str) -> tuple[str, str]:
    s = (text or "").strip()
    if not s:
        return "", ""
    m = _BANCHI_START_RE.search(s)
    if m:
        idx = m.start()
        return s[:idx], s[idx:]
    return s, ""


def _parse_single_abr_item(obj: Dict[str, Any]) -> Optional[AbrGeocodeResult]:
    if not isinstance(obj, dict):
        return None
    if obj.get("status") == "error":
        raise AbrGeocoderUnavailableError(
            f"ABR server returned error payload: {obj.get('message') or obj}"
        )

    query = obj.get("query") if isinstance(obj.get("query"), dict) else {}
    res = obj.get("result") if isinstance(obj.get("result"), dict) else obj
    if not isinstance(res, dict):
        return None

    is_v2_schema = any(
        k in res for k in ("county", "ward", "oaza_cho", "chome", "koaza", "machiaza_id", "others")
    )

    pref = str(res.get("pref") or "")
    match_level = _as_match_level(res.get("match_level"), 0)

    if is_v2_schema:
        municipality = f"{res.get('county') or ''}{res.get('city') or ''}{res.get('ward') or ''}"
        oaza_cho = str(res.get("oaza_cho") or "")
        chome = unicodedata.normalize("NFKC", str(res.get("chome") or ""))
        koaza = str(res.get("koaza") or "")
        try:
            koaza_aka = int(res.get("koaza_aka_code") or 0)
        except (TypeError, ValueError):
            koaza_aka = 0

        if koaza_aka == 2:
            town = f"{koaza}{oaza_cho}"
        else:
            town = f"{oaza_cho}{koaza}"

        others_raw = res.get("others")
        if isinstance(others_raw, list):
            other_str = " ".join(str(x).strip() for x in others_raw if str(x or "").strip())
        elif others_raw is not None:
            other_str = str(others_raw).strip()
        else:
            other_str = str(res.get("other") or "").strip()

        if chome and not town and not oaza_cho and not koaza:
            town = ""
        # Check whether blk/rsdt/prc numbers exist
        rsdt_parts = [
            str(res.get("blk_num") or "").strip(),
            str(res.get("rsdt_num") or "").strip(),
            str(res.get("rsdt_num2") or "").strip(),
        ]
        rsdt_parts = [p for p in rsdt_parts if p]
        if not rsdt_parts:
            prc_parts = [
                str(res.get("prc_num1") or "").strip(),
                str(res.get("prc_num2") or "").strip(),
                str(res.get("prc_num3") or "").strip(),
            ]
            rsdt_parts = [p for p in prc_parts if p]
        num_str = "-".join(rsdt_parts)

        if match_level >= 1 and not town and other_str and not chome and not num_str:
            town_split, banchi_split = _split_unmatched_town_and_banchi(other_str)
            town = town_split
            other_str = banchi_split

        if chome and num_str:
            block = f"{chome}{num_str}"
            addr1 = ""
        elif chome:
            block = chome
            addr1 = ""
        elif num_str:
            block = num_str
            addr1 = ""
        else:
            block = ""
            addr1 = ""

        town_id = str(res.get("machiaza_id") or res.get("town_id") or "")
    else:
        municipality = str(res.get("city") or "")
        town = str(res.get("town") or "")
        block = str(res.get("block") or "")
        addr1 = str(res.get("addr1") or "")
        other_str = str(res.get("other") or "")
        town_id = str(res.get("town_id") or "")

    lat = _as_float(res.get("lat"))
    lon = _as_float(res.get("lon"))
    if lat == 0.0 and lon == 0.0:
        lat = None
        lon = None

    return AbrGeocodeResult(
        input_address=str(query.get("input") or obj.get("input") or ""),
        output=str(res.get("output") or ""),
        pref=pref,
        city=municipality,
        town=town,
        block=block,
        addr1=addr1,
        other=other_str,
        lg_code=str(res.get("lg_code") or ""),
        town_id=town_id,
        lat=lat,
        lon=lon,
        match_level=match_level,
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
            out: List[AbrGeocodeResult] = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                item = _parse_single_abr_item(json.loads(line))
                if item is not None:
                    out.append(item)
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


def _has_admin_anchor_in_input(query_text: str, abr_res: AbrGeocodeResult) -> bool:
    """Return True iff query_text contains the matched prefecture (or stem) or municipality/county/ward.

    Prevents nationwide town-only fuzzy matches (e.g. bare '花園町1-1', '中央通り', or stray digits '1')
    from fabricating an arbitrary prefecture/city not present in the input text.
    """
    q = unicodedata.normalize("NFKC", query_text or "")
    if not q:
        return False
    pref = unicodedata.normalize("NFKC", abr_res.pref or "")
    city = unicodedata.normalize("NFKC", abr_res.city or "")
    if not pref and not city:
        return False

    tokens: List[str] = []
    if pref:
        tokens.append(pref)
        if pref.endswith(("都", "府", "県")) and len(pref) >= 3:
            tokens.append(pref[:-1])
    if city:
        tokens.append(city)
        for sep in ("郡", "市"):
            if sep in city:
                idx = city.find(sep) + 1
                left, right = city[:idx], city[idx:]
                if left:
                    tokens.append(left)
                if right:
                    tokens.append(right)

    return any(len(tok) >= 2 and tok in q for tok in tokens)


class AbrGeocoderResolver:
    """Strict Digital Agency ABR geocoder adapter + SQLite cache (no rule-based fallback)."""

    def __init__(
        self,
        endpoint_url: Optional[str] = None,
        cli_command: Optional[str] = None,
        mode: str = "rest",
        cache_db_path: Optional[str] = DEFAULT_ABR_CACHE_DB,
        timeout_sec: float = 5.0,
        abrg_dir: str = DEFAULT_ABRG_DIR,
        http_getter: Optional[Callable[[str, float], str]] = None,
        cli_runner: Optional[Callable[[List[str], str, float], str]] = None,
        irregular_log_path: Optional[str] = DEFAULT_IRREGULAR_LOG_PATH,
        auto_recover_on_hang: Optional[bool] = None,
    ) -> None:
        normalized_mode = (mode or "rest").strip().lower()
        if normalized_mode not in ("rest", "cli"):
            raise ValueError(
                f"Unsupported ABR geocoder mode: {mode!r}. Allowed modes are 'rest' and 'cli' (rule-based fallback is abolished)."
            )
        self.mode = normalized_mode
        self.abrg_dir = abrg_dir
        self.endpoint_url = (
            resolve_default_abr_endpoint(abrg_dir)
            if endpoint_url is None and self.mode == "rest"
            else endpoint_url
        )
        self.cli_command = cli_command
        self.cache_db_path = cache_db_path
        self.timeout_sec = timeout_sec
        self._http_getter = http_getter or self._default_http_get
        self._cli_runner = cli_runner or self._default_cli_run
        self.irregular_log_path = irregular_log_path
        if auto_recover_on_hang is None:
            ep = str(self.endpoint_url or "")
            self._auto_recover_on_hang = (
                http_getter is None
                and self.mode == "rest"
                and ("127.0.0.1" in ep or "localhost" in ep)
            )
        else:
            self._auto_recover_on_hang = bool(auto_recover_on_hang)
        self._cache_conn: Optional[sqlite3.Connection] = None
        self.last_result: Optional[AbrGeocodeResult] = None
        self.last_skip_reason: Optional[str] = None
        self._current_context: Dict[str, Any] = {}

    def set_context(self, **ctx: Any) -> None:
        self._current_context = {k: v for k, v in ctx.items() if v is not None}

    def clear_context(self) -> None:
        self._current_context = {}

    def _log_irregular(self, stage: str, reason: str, raw_value: str, detail: Optional[str] = None) -> None:
        rec: Dict[str, Any] = {
            "stage": stage,
            "reason": reason,
            **self._current_context,
            "raw_value": raw_value,
        }
        if detail:
            rec["detail"] = detail
        append_irregular_record(rec, log_path=self.irregular_log_path)

    def _probe_canary_alive(self, timeout: float = 3.0) -> bool:
        if not self.endpoint_url:
            return False
        qs = urllib.parse.urlencode({"address": _CANARY_PROBE_ADDRESS, "format": "json"})
        sep = "&" if "?" in self.endpoint_url else "?"
        url = f"{self.endpoint_url}{sep}{qs}"
        try:
            raw = self._http_getter(url, timeout)
            res = parse_abr_json_payload(raw)
            return res is not None and res.pref == "東京都"
        except Exception:
            return False

    def _restart_local_abr_server(self) -> bool:
        script = _GIIN_ROOT / "scripts" / "start_abr_server.py"
        if not script.is_file():
            return False
        try:
            subprocess.run(
                [sys.executable, str(script), "--abrg-dir", str(self.abrg_dir), "--stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15.0,
                check=False,
            )
            proc = subprocess.run(
                [sys.executable, str(script), "--abrg-dir", str(self.abrg_dir), "--port", str(DEFAULT_ABR_PORT)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=35.0,
                check=False,
            )
            return proc.returncode == 0 and self._probe_canary_alive(timeout=4.0)
        except Exception:
            return False

    @staticmethod
    def _default_http_get(url: str, timeout: float) -> str:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                raise RuntimeError(f"Unexpected HTTP status {getattr(resp, 'status', '?')} from {url}")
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
            raise RuntimeError(f"abrg CLI exited with {proc.returncode}: {proc.stderr.strip()}")
        return proc.stdout

    def _get_cli_base_cmd(self) -> List[str]:
        if self.cli_command:
            return [self.cli_command, "-"]
        resolved = _resolve_default_cli_paths(self.abrg_dir)
        if resolved:
            return resolved + ["-"]
        raise AbrGeocoderUnavailableError(
            f"[FAIL-FAST] ABR CLI runtime not found in {self.abrg_dir}."
        )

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
            CREATE TABLE IF NOT EXISTS abr_cache_v2 (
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
        row = conn.execute("SELECT result_json FROM abr_cache_v2 WHERE input_key = ?", (address,)).fetchone()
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
                "INSERT OR REPLACE INTO abr_cache_v2 (input_key, result_json, updated_at) VALUES (?, ?, ?)",
                (address, payload, _utc_now()),
            )

    def _query_rest(self, address: str) -> AbrGeocodeResult:
        if not self.endpoint_url:
            raise AbrGeocoderUnavailableError("[FAIL-FAST] ABR REST endpoint_url is not configured.")
        qs = urllib.parse.urlencode({"address": address, "format": "json"})
        sep = "&" if "?" in self.endpoint_url else "?"
        url = f"{self.endpoint_url}{sep}{qs}"
        try:
            raw = self._http_getter(url, self.timeout_sec)
        except AbrGeocoderUnavailableError:
            raise
        except Exception as exc:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] ABR geocoder REST server is unavailable at {self.endpoint_url}: {exc}"
            ) from exc

        try:
            res = parse_abr_json_payload(raw)
        except AbrGeocoderUnavailableError:
            raise
        except Exception as exc:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] Invalid JSON response from ABR geocoder REST server: {exc}"
            ) from exc

        if res is None:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] Empty response from ABR geocoder REST server for address={address!r}"
            )
        return res

    def _query_cli_batch(self, addresses: List[str]) -> List[AbrGeocodeResult]:
        if not addresses:
            return []
        base_cmd = ["mock-abrg", "-"] if (self._cli_runner is not self._default_cli_run and not self.cli_command) else self._get_cli_base_cmd()
        stdin_text = "\n".join(addresses) + "\n"
        try:
            raw = self._cli_runner(base_cmd, stdin_text, max(self.timeout_sec, len(addresses) * 0.5))
            parsed = parse_abr_json_list(raw)
        except AbrGeocoderUnavailableError:
            raise
        except Exception as exc:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] ABR geocoder CLI execution failed: {exc}"
            ) from exc

        if len(parsed) < len(addresses):
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] ABR CLI returned fewer items ({len(parsed)}) than requested ({len(addresses)})."
            )

        by_input = {r.input_address: r for r in parsed if r.input_address}
        results: List[AbrGeocodeResult] = []
        for idx, addr in enumerate(addresses):
            if addr in by_input:
                results.append(by_input[addr])
            else:
                results.append(parsed[idx])
        return results

    def preflight_check(self) -> None:
        """Verify live ABR connectivity & non-cached geocoding works before processing (Fail-Fast)."""
        probe_addr = "東京都千代田区"
        if self.mode == "rest":
            res = self._query_rest(probe_addr)
        else:
            res = self._query_cli_batch([probe_addr])[0]
        if res.pref != "東京都" or "千代田区" not in res.city:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] ABR geocoder preflight sanity check failed for {probe_addr!r}: got pref={res.pref!r}, city={res.city!r}"
            )

    def is_available(self) -> bool:
        """Return True iff live ABR preflight succeeds."""
        try:
            self.preflight_check()
            return True
        except Exception:
            return False

    def geocode(self, address: str) -> Optional[AbrGeocodeResult]:
        """Resolve a single address via cache -> REST/CLI. Raises AbrGeocoderUnavailableError on outage."""
        key = (address or "").strip()
        if not key:
            return None

        cached = self._cache_get(key)
        if cached is not None:
            return cached

        if self.mode == "rest":
            res = self._query_rest(key)
            self._cache_put(key, res)
            return res

        res = self._query_cli_batch([key])[0]
        self._cache_put(key, res)
        return res

    def geocode_batch(self, addresses: List[str]) -> List[Optional[AbrGeocodeResult]]:
        """Geocode multiple addresses efficiently, consulting SQLite cache first."""
        out: List[Optional[AbrGeocodeResult]] = [None] * len(addresses)
        missing_indices: List[int] = []
        for idx, addr in enumerate(addresses):
            key = (addr or "").strip()
            if not key:
                continue
            cached = self._cache_get(key)
            if cached is not None:
                out[idx] = cached
            else:
                missing_indices.append(idx)

        if not missing_indices:
            return out

        if self.mode == "cli":
            batch_inputs = [addresses[i].strip() for i in missing_indices]
            batch_res = self._query_cli_batch(batch_inputs)
            for idx, res in zip(missing_indices, batch_res):
                self._cache_put(addresses[idx].strip(), res)
                out[idx] = res
            return out

        for idx in missing_indices:
            out[idx] = self.geocode(addresses[idx])
        return out

    def resolve(self, compact_addr: str) -> ParsedAddressParts:
        """Implement AddressResolverProtocol strictly via ABR geocoder (no rule-based fallback)."""
        self.last_result = None
        self.last_skip_reason = None
        stripped_addr = (compact_addr or "").strip()
        if not stripped_addr:
            return ParsedAddressParts("", "", "", "")
        irreg_reason = _detect_irregular_address_reason(stripped_addr)
        if irreg_reason is not None:
            self.last_skip_reason = irreg_reason
            self._log_irregular(
                stage="enrich_address_precheck",
                reason=irreg_reason,
                raw_value=stripped_addr,
            )
            return ParsedAddressParts("", "", "", stripped_addr)
        try:
            abr_res = self.geocode(stripped_addr)
        except AbrGeocoderUnavailableError as exc:
            if not self._auto_recover_on_hang:
                raise
            # Verify via known-good canary whether ABR itself is unreachable or only this input hung ABR
            canary_ok = self._probe_canary_alive(timeout=3.0)
            if not canary_ok:
                canary_ok = self._restart_local_abr_server()
            if not canary_ok:
                # Genuine infrastructure failure -> enforce Fail-Fast
                raise
            # Canary answered 200 OK -> stripped_addr triggered a query timeout/hang; log, cache unknown, and skip
            self.last_skip_reason = "abr_query_timeout_isolated"
            self._log_irregular(
                stage="enrich_address_timeout_isolated",
                reason="abr_query_timeout_isolated",
                raw_value=stripped_addr,
                detail=str(exc),
            )
            unknown_res = AbrGeocodeResult(
                input_address=stripped_addr,
                output=stripped_addr,
                pref="",
                city="",
                town="",
                block="",
                addr1="",
                other=stripped_addr,
                lg_code="",
                town_id="",
                lat=None,
                lon=None,
                match_level=0,
            )
            self._cache_put(stripped_addr, unknown_res)
            return ParsedAddressParts("", "", "", stripped_addr)
        if abr_res is None:
            raise AbrGeocoderUnavailableError(
                f"[FAIL-FAST] ABR geocoder returned None for non-empty address: {stripped_addr!r}"
            )
        self.last_result = abr_res
        if not _has_admin_anchor_in_input(stripped_addr, abr_res):
            return ParsedAddressParts("", "", "", stripped_addr)
        return abr_res.to_parsed_parts()
