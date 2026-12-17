from __future__ import annotations

import re

_WEEKS = re.compile(r"P(\d+)W")
_FULL = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?")


def parse_iso_duration(text):
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    weeks = _WEEKS.fullmatch(text)
    if weeks:
        return int(weeks.group(1)) * 604800
    match = _FULL.fullmatch(text)
    if not match or text == "P" or text.endswith("T"):
        raise ValueError(f"invalid duration: {text!r}")
    days, hours, minutes, seconds = match.groups()
    total = int(days or 0) * 86400 + int(hours or 0) * 3600 + int(minutes or 0) * 60
    if seconds is not None:
        value = float(seconds) if "." in seconds else int(seconds)
        total += value
    return total
