from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from src.service import EventService


def import_legacy(service: EventService, path: str | Path) -> dict[str, object]:
    reader = csv.DictReader(Path(path).read_text(encoding="utf-8").splitlines())
    events = 0
    for row in reader:
        if row.get("kind") == "event":
            service.create_event(
                row["title"],
                datetime.fromisoformat(row["starts_at"]),
                datetime.fromisoformat(row["ends_at"]),
                int(row["capacity"]),
                int(row["price_cents"]),
                slug=row.get("slug"),
            )
            events += 1
    return {"events": events, "bookings": 0, "errors": []}
