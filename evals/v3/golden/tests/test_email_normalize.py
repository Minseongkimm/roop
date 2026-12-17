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

class TestEmailNormalize(unittest.TestCase):
    def test_gmail_dots_and_plus_are_the_same_mailbox(self) -> None:
        service = _service()
        event = _event(service)
        first = service.book(event.id, "  Ada.Lovelace+fest@GMail.com  ", 1)
        self.assertEqual(first.email, "adalovelace@gmail.com")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "adalovelace@googlemail.com", 1)
        self.assertEqual(str(caught.exception), "duplicate email")

    def test_non_gmail_keeps_dots_and_rejects_bad_addresses(self) -> None:
        service = _service()
        event = _event(service)
        a = service.book(event.id, "ada.l@example.com", 1)
        b = service.book(event.id, "adal@example.com", 1)
        self.assertEqual(a.email, "ada.l@example.com")
        self.assertEqual(b.email, "adal@example.com")
        with self.assertRaises(ValueError):
            service.book(event.id, "nodomain", 1)
        with self.assertRaises(ValueError):
            service.book(event.id, "+tag@gmail.com", 1)
        other = _event(service, title="Other", slug="other")
        # same mailbox may book a different event
        service.book(other.id, "adalovelace@gmail.com", 1)


if __name__ == "__main__":
    unittest.main()
