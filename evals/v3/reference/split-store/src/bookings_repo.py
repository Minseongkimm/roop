"""Booking persistence port."""

from __future__ import annotations

from src.models import Booking


class BookingRepository:
    def __init__(self) -> None:
        self._items: dict[int, Booking] = {}
        self._next: int = 1

    def next_id(self) -> int:
        value = self._next
        self._next += 1
        return value

    def create(self, booking: Booking) -> Booking:
        self._items[booking.id] = booking
        return booking

    def get(self, booking_id: int) -> Booking | None:
        return self._items.get(booking_id)

    def list(self, event_id: int | None = None) -> list[Booking]:
        rows = [self._items[key] for key in sorted(self._items)]
        if event_id is None:
            return rows
        return [row for row in rows if row.event_id == event_id]

    def save(self, booking: Booking) -> Booking:
        if booking.id not in self._items:
            raise KeyError(booking.id)
        self._items[booking.id] = booking
        return booking
