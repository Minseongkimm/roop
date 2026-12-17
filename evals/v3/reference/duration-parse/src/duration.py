"""Parse compact and ISO-8601 durations into timedeltas."""

from __future__ import annotations

import re
from datetime import timedelta

_COMPACT: re.Pattern[str] = re.compile(
    r"^(?:(?P<d>\d+)d)?(?:(?P<h>\d+)h)?(?:(?P<m>\d+)m)?(?:(?P<s>\d+)s)?$"
)


def parse_duration(text: str) -> timedelta:
    raw: str = (text or "").strip()
    if not raw:
        raise ValueError("invalid duration")
    if raw.startswith("P") or raw.startswith("p"):
        return _parse_iso(raw.upper())
    match = _COMPACT.fullmatch(raw.lower())
    if match is None or not any(match.groups()):
        raise ValueError("invalid duration")
    days = int(match.group("d") or 0)
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m") or 0)
    seconds = int(match.group("s") or 0)
    return timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)


def _parse_iso(raw: str) -> timedelta:
    if raw in {"P", "PT"} or "W" in raw or "Y" in raw or "M" in raw and "T" not in raw:
        raise ValueError("invalid duration")
    # Reject years/months/weeks explicitly; months after T are minutes.
    if re.search(r"P[^T]*[YM]", raw) or "W" in raw:
        raise ValueError("invalid duration")
    match = re.fullmatch(
        r"P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?",
        raw,
    )
    if match is None or not any(match.group(name) for name in ("d", "h", "m", "s")):
        raise ValueError("invalid duration")
    return timedelta(
        days=int(match.group("d") or 0),
        hours=int(match.group("h") or 0),
        minutes=int(match.group("m") or 0),
        seconds=int(match.group("s") or 0),
    )
