# -*- coding: utf-8 -*-
"""
Digital Agency ABR Geocoder (abrg serve start) Local Server Manager.

- Default HTTP Port: 8013 (D:\\dev\\Orchestration\\ports.json 'AbrGeocoder' compliant)
- Fallback Port Range: 8063..8099
- Strict Fail-Fast: Requires D:\\dev\\Giin\\data\\private\\mt_town_all.csv.zip and prebuilt SQLite + Trie caches.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

GIIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MT_TOWN_ZIP = GIIN_ROOT / "data" / "private" / "mt_town_all.csv.zip"
DEFAULT_ABRG_DIR = GIIN_ROOT / "data" / "private" / "abr_geocoder"
DEFAULT_NODE_EXE = DEFAULT_ABRG_DIR / "runtime" / "node-v22.23.5-win-x64" / "node.exe"
DEFAULT_CLI_JS = (
    DEFAULT_ABRG_DIR
    / "runtime"
    / "app"
    / "node_modules"
    / "@digital-go-jp"
    / "abr-geocoder"
    / "build"
    / "interface"
    / "cli"
    / "cli.js"
)
DEFAULT_BUILD_SCRIPT = GIIN_ROOT / "scripts" / "build_abr_db_from_mt_town.mjs"

PRIMARY_PORT = 8013
FALLBACK_PORT = 8063
PRIMARY_CMD_PORT = 8143


def atomic_write_text(target: Path, content: str, retries: int = 6) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.tmp")
    tmp.write_text(content, encoding="utf-8")
    for i in range(retries):
        try:
            os.replace(str(tmp), str(target))
            return
        except PermissionError:
            if i == retries - 1:
                raise
            time.sleep(0.1 * (i + 1))


def read_int_file(file_path: Path) -> Optional[int]:
    if not file_path.exists():
        return None
    try:
        txt = file_path.read_text(encoding="utf-8").strip()
        return int(txt) if txt.isdigit() else None
    except Exception:
        return None


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return True
    for bind_host in ("0.0.0.0", "127.0.0.1"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE") and sys.platform == "win32":
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                except OSError:
                    pass
            try:
                s.bind((bind_host, port))
            except OSError:
                return True
    return False


def find_available_port(primary: int = PRIMARY_PORT, fallback_start: int = FALLBACK_PORT, end: int = 8099) -> int:
    if not is_port_in_use(primary):
        return primary
    for p in range(fallback_start, end + 1):
        if not is_port_in_use(p):
            return p
    raise RuntimeError(f"Port {primary} and fallback range {fallback_start}..{end} are all in use.")


def find_available_cmd_port(start: int = PRIMARY_CMD_PORT, end: int = 8199) -> int:
    for p in range(start, end + 1):
        if not is_port_in_use(p):
            return p
    raise RuntimeError(f"Command port range {start}..{end} is all in use.")


def verify_abr_http_alive(port: int, timeout: float = 1.5) -> bool:
    """Verify the port serves genuine abr-geocoder JSON for 東京都千代田区."""
    qs = urllib.parse.urlencode({"address": "東京都千代田区", "format": "json"})
    url = f"http://127.0.0.1:{port}/geocode?{qs}"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        item = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
        res = item.get("result") if isinstance(item.get("result"), dict) else {}
        return res.get("pref") == "東京都" and "千代田区" in str(res.get("city") or "")
    except Exception:
        return False


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).decode("cp932", errors="ignore")
            return str(pid) in out
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def validate_prerequisites(
    zip_path: Path,
    abrg_dir: Path,
    node_exe: Path,
    cli_js: Path,
    build_if_missing: bool = False,
) -> None:
    if not zip_path.exists():
        raise FileNotFoundError(
            f"[FAIL-FAST] Required ABR master ZIP not found: {zip_path}"
        )
    if not node_exe.exists():
        raise FileNotFoundError(
            f"[FAIL-FAST] ABR closed runtime Node.js executable not found: {node_exe}"
        )
    if not cli_js.exists():
        raise FileNotFoundError(
            f"[FAIL-FAST] @digital-go-jp/abr-geocoder CLI not found: {cli_js}"
        )

    common_sqlite = abrg_dir / "database" / "common.sqlite"
    cache_dir = abrg_dir / "cache"
    cache_files = list(cache_dir.glob("*.abrg2")) if cache_dir.exists() else []

    if not common_sqlite.exists() or len(cache_files) < 54:
        if not build_if_missing:
            raise FileNotFoundError(
                f"[FAIL-FAST] ABR SQLite DB or Trie cache missing/incomplete in {abrg_dir} "
                f"(common.sqlite={common_sqlite.exists()}, caches={len(cache_files)}). "
                f"Run: \"{node_exe}\" \"{DEFAULT_BUILD_SCRIPT}\" --zip \"{zip_path}\" --abrg-dir \"{abrg_dir}\""
            )
        print(f"[ABR] Building offline ABR database from {zip_path}...", flush=True)
        subprocess.run(
            [str(node_exe), str(DEFAULT_BUILD_SCRIPT), "--zip", str(zip_path), "--abrg-dir", str(abrg_dir)],
            cwd=str(GIIN_ROOT),
            check=True,
        )
        cache_files = list(cache_dir.glob("*.abrg2")) if cache_dir.exists() else []
        if not common_sqlite.exists() or len(cache_files) < 54:
            raise RuntimeError(
                f"[FAIL-FAST] ABR build completed but DB/caches still incomplete: caches={len(cache_files)}"
            )


def stop_abr_server(abrg_dir: Path, port: int = PRIMARY_PORT) -> bool:
    port_file = abrg_dir / ".server_port"
    pid_file = abrg_dir / ".server_pid"
    cmd_port_file = abrg_dir / ".server_cmd_port"
    pid = read_int_file(pid_file)
    stopped = False
    pids_to_kill = set()
    if pid and is_pid_running(pid):
        pids_to_kill.add(pid)
    if sys.platform == "win32":
        try:
            ns = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0,
                check=False,
            )
            for ln in (ns.stdout or "").splitlines():
                parts = ln.split()
                if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].endswith(f":{port}"):
                    if parts[4].isdigit() and int(parts[4]) > 0:
                        pids_to_kill.add(int(parts[4]))
        except Exception:
            pass
    for kpid in sorted(pids_to_kill):
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(kpid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            try:
                os.kill(kpid, 15)
            except OSError:
                pass
        stopped = True
    for f in (port_file, pid_file, cmd_port_file):
        if f.exists():
            try:
                f.unlink()
            except OSError:
                pass
    return stopped


def ensure_abr_server(
    zip_path: Path = DEFAULT_MT_TOWN_ZIP,
    abrg_dir: Path = DEFAULT_ABRG_DIR,
    node_exe: Path = DEFAULT_NODE_EXE,
    cli_js: Path = DEFAULT_CLI_JS,
    port: Optional[int] = None,
    build_if_missing: bool = False,
    wait_timeout: float = 25.0,
) -> int:
    validate_prerequisites(zip_path, abrg_dir, node_exe, cli_js, build_if_missing=build_if_missing)

    port_file = abrg_dir / ".server_port"
    pid_file = abrg_dir / ".server_pid"
    cmd_port_file = abrg_dir / ".server_cmd_port"

    # Reuse running verified AbrGeocoder server
    check_ports = []
    if port is not None:
        check_ports.append(port)
    else:
        saved_port = read_int_file(port_file)
        check_ports.append(PRIMARY_PORT)
        if saved_port and saved_port != PRIMARY_PORT:
            check_ports.append(saved_port)

    for cp in check_ports:
        if verify_abr_http_alive(cp):
            atomic_write_text(port_file, str(cp))
            print(f"[AbrGeocoder] Already running and verified on port {cp} (http://127.0.0.1:{cp}/geocode)", flush=True)
            return cp

    target_port = port if port is not None else find_available_port()
    if port is not None and is_port_in_use(target_port):
        raise RuntimeError(f"[FAIL-FAST] Requested port {target_port} is already in use by non-ABR process.")
    cmd_port = find_available_cmd_port()

    log_dir = abrg_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stdout_log = log_dir / "abrg_serve.stdout.log"
    stderr_log = log_dir / "abrg_serve.stderr.log"

    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

    cmd = [
        str(node_exe),
        str(cli_js),
        "serve",
        "start",
        "--abrgDir",
        str(abrg_dir),
        "--port",
        str(target_port),
        "--commandPort",
        str(cmd_port),
    ]
    print(f"[AbrGeocoder] Starting server on port {target_port} (cmd_port={cmd_port})...", flush=True)
    with open(stdout_log, "ab") as out_f, open(stderr_log, "ab") as err_f:
        proc = subprocess.Popen(
            cmd,
            cwd=str(abrg_dir),
            stdin=subprocess.DEVNULL,
            stdout=out_f,
            stderr=err_f,
            creationflags=creation_flags,
            close_fds=True,
        )

    t0 = time.time()
    ready = False
    while time.time() - t0 < wait_timeout:
        if proc.poll() is not None:
            raise RuntimeError(
                f"[FAIL-FAST] abrg serve exited prematurely (code={proc.returncode}). Check {stderr_log}"
            )
        if verify_abr_http_alive(target_port):
            ready = True
            break
        time.sleep(0.25)

    if not ready:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                proc.terminate()
        except Exception:
            pass
        raise RuntimeError(
            f"[FAIL-FAST] Timed out ({wait_timeout}s) waiting for AbrGeocoder HTTP health check on port {target_port}."
        )

    atomic_write_text(port_file, str(target_port))
    atomic_write_text(pid_file, str(proc.pid))
    atomic_write_text(cmd_port_file, str(cmd_port))
    print(f"[AbrGeocoder] Ready (PID={proc.pid}, Port={target_port}, http://127.0.0.1:{target_port}/geocode)", flush=True)
    return target_port


def main() -> None:
    parser = argparse.ArgumentParser(description="Digital Agency ABR Geocoder Local Server Manager")
    parser.add_argument("-p", "--port", type=int, default=None, help="Explicit HTTP port (default: 8013 / fallback 8063+)")
    parser.add_argument("--zip", default=str(DEFAULT_MT_TOWN_ZIP), help="Path to mt_town_all.csv.zip")
    parser.add_argument("--abrg-dir", default=str(DEFAULT_ABRG_DIR), help="Path to abr_geocoder workspace dir")
    parser.add_argument("--build-if-missing", action="store_true", help="Build common.sqlite & Trie caches from zip if missing")
    parser.add_argument("--stop", action="store_true", help="Stop running AbrGeocoder process")
    parser.add_argument("--status", action="store_true", help="Check AbrGeocoder running status")
    args = parser.parse_args()

    abrg_dir = Path(args.abrg_dir).resolve()
    zip_path = Path(args.zip).resolve()

    if args.stop:
        stopped = stop_abr_server(abrg_dir)
        print("[AbrGeocoder] Stopped." if stopped else "[AbrGeocoder] No active process found; state files cleaned.")
        sys.exit(0)

    if args.status:
        saved_port = read_int_file(abrg_dir / ".server_port")
        saved_pid = read_int_file(abrg_dir / ".server_pid")
        for cp in ([PRIMARY_PORT] + ([saved_port] if saved_port and saved_port != PRIMARY_PORT else [])):
            if verify_abr_http_alive(cp):
                print(f"RUNNING port={cp} pid={saved_pid}")
                sys.exit(0)
        print("STOPPED")
        sys.exit(1)

    try:
        ensure_abr_server(
            zip_path=zip_path,
            abrg_dir=abrg_dir,
            node_exe=abrg_dir / "runtime" / "node-v22.23.5-win-x64" / "node.exe",
            cli_js=abrg_dir / "runtime" / "app" / "node_modules" / "@digital-go-jp" / "abr-geocoder" / "build" / "interface" / "cli" / "cli.js",
            port=args.port,
            build_if_missing=args.build_if_missing,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
