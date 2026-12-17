from __future__ import annotations

from datetime import datetime, timedelta, timezone
import unittest

from src.clock import Clock
from src.service import EventService


def _clock(stamp: str = "2026-06-01T12:00:00+00:00") -> Clock:
    return Clock(datetime.fromisoformat(stamp))


def _service(stamp: str = "2026-06-01T12:00:00+00:00") -> EventService:
    return EventService(clock=_clock(stamp))


def _event(service: EventService, **fields: object):
    now = service.clock.now()
    return service.create_event(
        str(fields.get("title") or "Gala"),
        fields["starts"] if "starts" in fields else now + timedelta(days=10),  # type: ignore[arg-type]
        fields["ends"] if "ends" in fields else now + timedelta(days=10, hours=2),  # type: ignore[arg-type]
        int(fields.get("capacity") or 10),
        int(fields.get("price") or 1000),
        slug=fields.get("slug"),  # type: ignore[arg-type]
        timezone_name=str(fields.get("tz") or "UTC"),
        venue_id=str(fields.get("venue") or "main"),
        published=bool(fields.get("published", True)),
        member_reserve=int(fields.get("member_reserve") or 0),
        resource_ids=tuple(fields.get("resources") or ()),  # type: ignore[arg-type]
    )

from src.bookings_repo import BookingRepository
from src.events_repo import EventRepository
from src.store import Store

class TestSplitStore(unittest.TestCase):
    def test_repos_and_service_stay_in_sync(self) -> None:
        events = EventRepository()
        bookings = BookingRepository()
        service = EventService(store=Store(events=events, bookings=bookings), clock=_clock())
        event = _event(service, capacity=5, price=250)
        self.assertEqual(events.get(event.id).title, event.title)
        booking = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(bookings.get(booking.id).email, "ada@example.com")
        self.assertEqual(service.taken(event.id), 2)
        service.cancel(booking.id)
        self.assertEqual(bookings.get(booking.id).status, "cancelled")
        self.assertEqual(service.taken(event.id), 0)
        # default store still works
        plain = _service()
        ev = _event(plain)
        booked = plain.book(ev.id, "bob@example.com", 1)
        self.assertEqual(plain.get_booking(booked.id).quantity, 1)
        self.assertTrue(hasattr(EventRepository(), "next_id"))
        self.assertTrue(hasattr(BookingRepository(), "next_id"))
        self.assertTrue(callable(EventRepository().list))
        self.assertTrue(callable(BookingRepository().list))
        self.assertTrue(callable(EventRepository().save))
        self.assertTrue(callable(BookingRepository().save))


if __name__ == "__main__":
    unittest.main()
