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

class TestSlidingLimit(unittest.TestCase):
    def test_three_then_block_and_expire(self) -> None:
        service = _service()
        event = _event(service, capacity=20)
        other = _event(service, title="Other", slug="other", capacity=20)
        service.book(event.id, "ada@example.com", 1)
        service.clock.advance(10)
        service.book(other.id, "Ada@example.com", 1)
        service.clock.advance(10)
        service.book(event.id, "ada@example.com", 1)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1)
        self.assertEqual(str(caught.exception), "rate limited")
        # a different email is fine
        service.book(event.id, "bob@example.com", 1)
        # after the first booking leaves the 3600s window
        service.clock.advance(3600 - 20 + 1)
        again = service.book(event.id, "ada@example.com", 1)
        self.assertEqual(again.email, "ada@example.com")

    def test_cancelled_and_custom_limit(self) -> None:
        service = EventService(clock=_clock(), max_bookings_per_window=1, window_seconds=60)
        event = _event(service)
        first = service.book(event.id, "ada@example.com", 1)
        service.cancel(first.id)
        # cancelled does not count
        service.book(event.id, "ada@example.com", 1)


if __name__ == "__main__":
    unittest.main()
