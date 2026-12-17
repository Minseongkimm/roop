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

from src import api

class TestApiErrors(unittest.TestCase):
    def test_status_codes(self) -> None:
        service = _service()
        now = service.clock.now()
        created = api.create_event(
            service,
            {
                "title": "Gala",
                "starts_at": now + timedelta(days=2),
                "ends_at": now + timedelta(days=2, hours=2),
                "capacity": 1,
                "price_cents": 1000,
            },
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["status"], 200)
        event_id = created["event"].id
        booked = api.book(service, {"event_id": event_id, "email": "ada@example.com", "quantity": 1})
        self.assertEqual(booked["status"], 200)
        sold = api.book(service, {"event_id": event_id, "email": "bob@example.com", "quantity": 1})
        self.assertEqual(sold, {"ok": False, "error": "sold out", "status": 409})
        missing = api.get_event(service, 999)
        self.assertEqual(missing, {"ok": False, "error": "not found", "status": 404})
        missing_book = api.book(service, {"event_id": 999, "email": "ada@example.com", "quantity": 1})
        self.assertEqual(missing_book["status"], 404)
        self.assertEqual(missing_book["error"], "not found")
        bad = api.book(service, {"event_id": event_id, "email": "cia@example.com", "quantity": 0})
        self.assertEqual(bad["status"], 400)
        cancelled = api.cancel(service, booked["booking"].id)
        self.assertEqual(cancelled["status"], 200)
        again = api.cancel(service, booked["booking"].id)
        self.assertEqual(again["status"], 409)
        self.assertEqual(again["error"], "already cancelled")


if __name__ == "__main__":
    unittest.main()
