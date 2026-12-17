from __future__ import annotations

from datetime import timedelta


def parse_duration(text: str) -> timedelta:
    text = text.strip().lower()
    if text.endswith("m"):
        return timedelta(minutes=int(text[:-1]))
    if text.endswith("h"):
        return timedelta(hours=int(text[:-1]))
    raise ValueError("invalid duration")
