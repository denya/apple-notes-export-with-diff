"""Minimal NSKeyedArchive decoding helpers."""

from __future__ import annotations

import plistlib
from typing import Any


def _resolve(obj: Any, objects: list) -> Any:
    if isinstance(obj, plistlib.UID):
        return _resolve(objects[obj.data], objects)
    if isinstance(obj, dict):
        return {k: _resolve(v, objects) for k, v in obj.items() if k != "$class"}
    if isinstance(obj, list):
        return [_resolve(v, objects) for v in obj]
    return obj


def unpack_nskeyed_archive(blob: bytes) -> dict[str, Any]:
    plist = plistlib.loads(blob)
    objects = plist.get("$objects", [])
    top = plist.get("$top", {})
    return _resolve(top, objects)


def extract_record_values(blob: bytes) -> dict[str, Any] | None:
    try:
        unpacked = unpack_nskeyed_archive(blob)
    except Exception:
        return None
    root = unpacked.get("root") if isinstance(unpacked, dict) else None
    if not root:
        return None
    value_store = root.get("ValueStore")
    if not value_store:
        return None
    record_values = value_store.get("RecordValues")
    if not record_values:
        return None
    keys = record_values.get("NS.keys")
    values = record_values.get("NS.objects")
    if not keys or not values:
        return None
    return {key: values[idx] for idx, key in enumerate(keys)}
