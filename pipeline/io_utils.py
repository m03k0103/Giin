# -*- coding: utf-8 -*-
"""
pipeline/io_utils.py - 共通タイムスタンプ・Windowsリトライ付アトミック書込・2行ヘッダCSVユーティリティ
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import time
from typing import Any, Iterable, Mapping, Sequence, Tuple, Union

PathLike = Union[str, os.PathLike]


def utc_now_iso() -> str:
    """UTC 現在時刻を ISO-8601 ('YYYY-MM-DDTHH:MM:SSZ') で返す。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def safe_replace(tmp_path: PathLike, dst_path: PathLike, retries: int = 5) -> None:
    """Windows の ReadOnly 属性・一時ファイルロックを回避しつつ os.replace() で置換する。"""
    tmp_p = Path(tmp_path)
    dst_p = Path(dst_path)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    last_err: BaseException | None = None
    for attempt in range(max(1, int(retries))):
        try:
            if dst_p.exists():
                try:
                    os.chmod(dst_p, stat.S_IWRITE)
                except OSError:
                    pass
            os.replace(tmp_p, dst_p)
            return
        except (PermissionError, OSError) as exc:
            last_err = exc
            time.sleep(0.1 * (attempt + 1))
    if last_err is not None:
        raise last_err


def atomic_write_bytes(path: PathLike, data: bytes, retries: int = 5) -> None:
    """バイト列を .tmp 一時ファイル経由でアトミックに書き出す。"""
    dst_p = Path(path)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = Path(f"{dst_p}.tmp")
    try:
        with open(tmp_p, "wb") as f:
            f.write(data)
        safe_replace(tmp_p, dst_p, retries=retries)
    except Exception:
        if tmp_p.exists():
            try:
                os.chmod(tmp_p, stat.S_IWRITE)
                tmp_p.unlink()
            except OSError:
                pass
        raise


def atomic_write_text(
    path: PathLike,
    text: str,
    encoding: str = "utf-8",
    newline: str = "\n",
    retries: int = 5,
) -> None:
    """テキストを .tmp 一時ファイル経由でアトミックに書き出す。"""
    dst_p = Path(path)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = Path(f"{dst_p}.tmp")
    try:
        with open(tmp_p, "w", encoding=encoding, newline=newline) as f:
            f.write(text)
        safe_replace(tmp_p, dst_p, retries=retries)
    except Exception:
        if tmp_p.exists():
            try:
                os.chmod(tmp_p, stat.S_IWRITE)
                tmp_p.unlink()
            except OSError:
                pass
        raise


def atomic_write_json(
    path: PathLike,
    data: Any,
    indent: int = 2,
    trailing_newline: bool = True,
    retries: int = 5,
) -> None:
    """JSON を UTF-8 でアトミックに書き出す。"""
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    if trailing_newline:
        payload += "\n"
    atomic_write_text(path, payload, encoding="utf-8", newline="\n", retries=retries)


def atomic_write_csv(
    path: PathLike,
    fieldnames: Sequence[str],
    rows: Iterable[Mapping[str, Any]],
    encoding: str = "utf-8-sig",
    retries: int = 5,
) -> None:
    """標準 1 行ヘッダ CSV（補助インベントリ等）を UTF-8 BOM でアトミックに書き出す。"""
    dst_p = Path(path)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = Path(f"{dst_p}.tmp")
    try:
        with open(tmp_p, "w", encoding=encoding, newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(fieldnames))
            writer.writeheader()
            for r in rows:
                writer.writerow(dict(r))
        safe_replace(tmp_p, dst_p, retries=retries)
    except Exception:
        if tmp_p.exists():
            try:
                os.chmod(tmp_p, stat.S_IWRITE)
                tmp_p.unlink()
            except OSError:
                pass
        raise


def write_two_row_csv(
    path: PathLike,
    columns: Sequence[Tuple[str, str]],
    rows: Iterable[Union[Mapping[str, Any], Sequence[Any]]],
    encoding: str = "utf-8-sig",
    retries: int = 5,
) -> int:
    """
    AGENTS.md 第6章準拠の 2 行ヘッダ CSV（1行目物理名・2行目論理名・UTF-8 BOM・NULL明示）を
    .tmp 経由でアトミックに出力し、データ行数を返す（0件時もヘッダ2行を出力）。
    """
    dst_p = Path(path)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = Path(f"{dst_p}.tmp")
    phys_headers = [c[0] for c in columns]
    logical_headers = [c[1] for c in columns]
    count = 0
    try:
        with open(tmp_p, "w", encoding=encoding, newline="") as f:
            writer = csv.writer(f)
            writer.writerow(phys_headers)
            writer.writerow(logical_headers)
            for row in rows:
                if isinstance(row, Mapping):
                    out_row = [
                        "NULL" if row.get(col) is None else str(row.get(col))
                        for col in phys_headers
                    ]
                else:
                    vals = list(row)
                    out_row = [
                        "NULL" if (idx >= len(vals) or vals[idx] is None) else str(vals[idx])
                        for idx in range(len(phys_headers))
                    ]
                writer.writerow(out_row)
                count += 1
        safe_replace(tmp_p, dst_p, retries=retries)
        return count
    except Exception:
        if tmp_p.exists():
            try:
                os.chmod(tmp_p, stat.S_IWRITE)
                tmp_p.unlink()
            except OSError:
                pass
        raise
