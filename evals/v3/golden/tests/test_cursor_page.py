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

class TestCursorPage(unittest.TestCase):
    def test_order_published_and_cursor(self) -> None:
        service = _service()
        now = service.clock.now()
        late = _event(service, title="Late", slug="late", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=1))
        early = _event(service, title="Early", slug="early", starts=now + timedelta(days=1), ends=now + timedelta(days=1, hours=1))
        hidden = _event(service, title="Hidden", slug="hidden", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=1), published=False)
        mid = _event(service, title="Mid", slug="mid", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=1))
        first = service.list_events_page(2)
        self.assertEqual([item.slug for item in first["items"]], ["early", "mid"])
        self.assertEqual(first["next_cursor"], str(mid.id))
        second = service.list_events_page(2, cursor=first["next_cursor"])
        self.assertEqual([item.slug for item in second["items"]], ["late"])
        self.assertIsNone(second["next_cursor"])
        all_items = service.list_events_page(10, published_only=False)
        self.assertEqual([item.slug for item in all_items["items"]], ["early", "hidden", "mid", "late"])
        with self.assertRaises(ValueError):
            service.list_events_page(0)
        with self.assertRaises(ValueError):
            service.list_events_page(51)
        with self.assertRaises(ValueError):
            service.list_events_page(True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            service.list_events_page(2, cursor="nope")


if __name__ == "__main__":
    unittest.main()
