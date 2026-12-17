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

class TestSlugUnique(unittest.TestCase):
    def test_unicode_reserved_and_collisions(self) -> None:
        service = _service()
        first = _event(service, title="Café Concert!")
        self.assertEqual(first.slug, "cafe-concert")
        second = _event(service, title="Cafe Concert")
        self.assertEqual(second.slug, "cafe-concert-2")
        reserved = _event(service, title="Admin")
        self.assertEqual(reserved.slug, "admin-2")
        third = _event(service, title="---")
        self.assertEqual(third.slug, "event")
        # explicit slug is kept if unique
        named = _event(service, title="X", slug="custom-slug")
        self.assertEqual(named.slug, "custom-slug")
        with self.assertRaises(ValueError) as caught:
            _event(service, title="Y", slug="custom-slug")
        self.assertEqual(str(caught.exception), "duplicate slug")


if __name__ == "__main__":
    unittest.main()
