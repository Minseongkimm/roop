"""Incomplete attendee export."""

from __future__ import annotations

from src.service import EventService


def export_attendees(service: EventService, event_id: int) -> str:
    lines: list[str] = ["email,quantity,status"]
    for booking in service.store.list_bookings(event_id):
        lines.append(f"{booking.email},{booking.quantity},{booking.status}")
    return "\n".join(lines)
