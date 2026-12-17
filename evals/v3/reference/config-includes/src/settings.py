"""Load nested JSON settings with includes and env overrides."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def load_settings(path: str | Path, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    resolved = Path(path).resolve()
    data: dict[str, Any] = _load(resolved, set())
    if environ:
        for raw_key, raw_value in environ.items():
            if not raw_key.startswith("SETTINGS_"):
                continue
            key: str = raw_key[len("SETTINGS_"):].lower()
            data[key] = _coerce(raw_value)
    return data


def _load(path: Path, seen: set[Path]) -> dict[str, Any]:
    if path in seen:
        raise ValueError("include cycle")
    if not path.is_file():
        raise ValueError("missing include")
    seen = set(seen)
    seen.add(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("invalid settings")
    includes = payload.get("include") or []
    if isinstance(includes, str):
        includes = [includes]
    merged: dict[str, Any] = {}
    for rel in includes:
        child = (path.parent / rel).resolve()
        merged.update(_load(child, seen))
    for key, value in payload.items():
        if key == "include":
            continue
        merged[key] = value
    return merged


def _coerce(raw: str) -> object:
    lowered: str = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        if raw.isdigit() or (raw.startswith("-") and raw[1:].isdigit()):
            return int(raw)
    except Exception:
        pass
    return raw
