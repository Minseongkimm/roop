"""Import a legacy CSV dump of events and bookings."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from src.service import EventService


def import_legacy(service: EventService, path: str | Path) -> dict[str, object]:
    text = Path(path).read_text(encoding="utf-8")
    reader = csv.DictReader(text.splitlines())
    events = 0
    bookings = 0
    errors: list[dict[str, object]] = []
    slugs: dict[str, int] = {event.slug: event.id for event in service.list_events()}
    for index, row in enumerate(reader, start=2):
        kind = (row.get("kind") or "").strip().lower()
        try:
            if kind == "event":
                slug = (row.get("slug") or "").strip()
                if not slug:
                    raise ValueError("missing slug")
                if slug in slugs:
                    continue
                starts = datetime.fromisoformat(row["starts_at"])
                ends = datetime.fromisoformat(row["ends_at"])
                event = service.create_event(
                    row["title"],
                    starts,
                    ends,
                    int(row["capacity"]),
                    int(row["price_cents"]),
                    slug=slug,
                )
                slugs[slug] = event.id
                events += 1
            elif kind == "booking":
                slug = (row.get("slug") or "").strip()
                if slug not in slugs:
                    raise ValueError("unknown event")
                event_id = slugs[slug]
                email = (row.get("email") or "").strip()
                if not email:
                    raise ValueError("missing email")
                already = any(
                    item.email.lower() == email.lower() and item.status in {"held", "confirmed"}
                    for item in service.list_bookings(event_id)
                )
                if already:
                    continue
                service.book(event_id, email, int(row["quantity"]))
                bookings += 1
            else:
                raise ValueError("invalid kind")
        except Exception as exc:
            errors.append({"line": index, "error": str(exc)})
    return {"events": events, "bookings": bookings, "errors": errors}
