from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def expand(start: datetime, end: datetime, rule: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    span = end - start
    count = int(rule.get("count") or 1)
    return [(start + timedelta(days=i), start + timedelta(days=i) + span) for i in range(count)]
