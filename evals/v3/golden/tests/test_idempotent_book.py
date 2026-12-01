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

class TestIdempotentBook(unittest.TestCase):
    def test_replay_same_payload(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        first = service.book(event.id, "ada@example.com", 2, idempotency_key=" k1 ")
        again = service.book(event.id, "Ada@example.com", 2, idempotency_key="k1")
        self.assertEqual(first.id, again.id)
        self.assertEqual(service.taken(event.id), 2)

    def test_conflict_and_blank_key(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        service.book(event.id, "ada@example.com", 1, idempotency_key="k1")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 2, idempotency_key="k1")
        self.assertEqual(str(caught.exception), "idempotency conflict")
        with self.assertRaises(ValueError):
            service.book(event.id, "bob@example.com", 1, idempotency_key="k1")
        a = service.book(event.id, "c@example.com", 1, idempotency_key="   ")
        b = service.book(event.id, "d@example.com", 1, idempotency_key=None)
        self.assertNotEqual(a.id, b.id)


if __name__ == "__main__":
    unittest.main()
