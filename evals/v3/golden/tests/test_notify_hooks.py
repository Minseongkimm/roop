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

class TestNotifyHooks(unittest.TestCase):
    def test_book_hold_and_cancel_emit_once(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        booked = service.book(event.id, "ada@example.com", 1)
        held = service.book(event.id, "bob@example.com", 1, hold=True)
        service.cancel(booked.id)
        notes = service.store.list_notifications()
        kinds = [(note.kind, note.email, note.event_id) for note in notes]
        self.assertEqual(
            kinds,
            [
                ("booked", "ada@example.com", event.id),
                ("held", "bob@example.com", event.id),
                ("cancelled", "ada@example.com", event.id),
            ],
        )
        # a failed book emits nothing new
        before = len(notes)
        with self.assertRaises(ValueError):
            service.book(event.id, "cia@example.com", 10)
        self.assertEqual(len(service.store.list_notifications()), before)


if __name__ == "__main__":
    unittest.main()
