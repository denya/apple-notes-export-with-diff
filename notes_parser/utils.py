"""Shared helpers for the Notes parser."""

from __future__ import annotations

import base64
import re
import zlib
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

APPLE_EPOCH = 978307200


def is_gzip(data: bytes | None) -> bool:
    return bool(data and len(data) > 2 and data[0] == 0x1F and data[1] == 0x8B)


def gunzip_bytes(data: bytes | None) -> bytes | None:
    if not is_gzip(data):
        return None
    try:
        return zlib.decompress(data, zlib.MAX_WBITS | 16)
    except zlib.error:
        return None


def core_time_to_datetime(core_time: int | float | None) -> datetime:
    if not core_time:
        return datetime.fromtimestamp(0).astimezone()
    return datetime.fromtimestamp(core_time + APPLE_EPOCH).astimezone()


def core_time_to_str(core_time: int | float | None) -> str:
    return core_time_to_datetime(core_time).strftime("%Y-%m-%d %H:%M:%S %z")


def sanitize_filename(name: str, max_length: int = 100) -> str:
    cleaned = re.sub(r'[<>:"/\\\\|?*]', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned[:max_length] if len(cleaned) > max_length else cleaned
    return cleaned or "Untitled"


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def b64_decode(value: str | bytes | None) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="ignore")
    try:
        return base64.b64decode(value)
    except Exception:
        return None


def uniq(seq: Iterable) -> list:
    seen = set()
    out = []
    for item in seq:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out
