"""Export event attendees as CSV."""

from __future__ import annotations

import csv
import io

from src.service import EventService

_ACTIVE: frozenset[str] = frozenset({"held", "confirmed"})


def export_attendees(service: EventService, event_id: int) -> str:
    service.get_event(event_id)
    rows: list[tuple[str, int, str, int, int]] = []
    for booking in service.store.list_bookings(event_id):
        if booking.status not in _ACTIVE:
            continue
        rows.append((booking.email, booking.quantity, booking.status, booking.total_cents, booking.id))
    rows.sort(key=lambda item: (item[0], item[4]))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["email", "quantity", "status", "total_cents"])
    for email, quantity, status, total, _booking_id in rows:
        writer.writerow([email, quantity, status, total])
    return buffer.getvalue()
