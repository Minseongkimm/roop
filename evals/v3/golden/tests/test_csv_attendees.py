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

from src.attendees import export_attendees

class TestCsvAttendees(unittest.TestCase):
    def test_header_sort_quotes_and_skips_cancelled(self) -> None:
        service = _service()
        event = _event(service, capacity=20)
        service.book(event.id, "zoe@example.com", 2)
        service.book(event.id, "ada@example.com", 1)
        gone = service.book(event.id, "mia@example.com", 1)
        service.cancel(gone.id)
        service.book(event.id, "a,weird@example.com", 1)
        other = _event(service, title="Other", slug="other")
        service.book(other.id, "skip@example.com", 1)
        text = export_attendees(service, event.id)
        rows = list(__import__("csv").reader(text.splitlines()))
        self.assertEqual(rows[0], ["email", "quantity", "status", "total_cents"])
        self.assertTrue(text.endswith("\n"))
        emails = [row[0] for row in rows[1:]]
        self.assertEqual(emails, ["a,weird@example.com", "ada@example.com", "zoe@example.com"])
        self.assertIn('"a,weird@example.com"', text)
        self.assertNotIn("mia@example.com", text)
        self.assertNotIn("skip@example.com", text)
        self.assertEqual(rows[2], ["ada@example.com", "1", "confirmed", "1000"])
        self.assertEqual(rows[3], ["zoe@example.com", "2", "confirmed", "2000"])



if __name__ == "__main__":
    unittest.main()
