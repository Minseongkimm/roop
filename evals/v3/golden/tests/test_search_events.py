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

class TestSearchEvents(unittest.TestCase):
    def test_query_filters_and_order(self) -> None:
        service = _service()
        now = service.clock.now()
        late = _event(service, title="Jazz Night", slug="jazz-night", starts=now + timedelta(days=5), ends=now + timedelta(days=5, hours=2), venue="hall")
        early = _event(service, title="Jazz Brunch", slug="jazz-brunch", starts=now + timedelta(days=1), ends=now + timedelta(days=1, hours=2), venue="hall")
        hidden = _event(service, title="Jazz Secret", slug="jazz-secret", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=2), venue="hall", published=False)
        other = _event(service, title="Rock Show", slug="rock", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=2), venue="yard")
        rows = service.search_events("JAZZ")
        self.assertEqual([row.slug for row in rows], ["jazz-brunch", "jazz-night"])
        window = service.search_events("jazz", starts_from=now + timedelta(days=2), starts_to=now + timedelta(days=6))
        self.assertEqual([row.slug for row in window], ["jazz-night"])
        self.assertEqual([row.slug for row in service.search_events("jazz", published_only=False)], ["jazz-brunch", "jazz-secret", "jazz-night"])
        self.assertEqual([row.slug for row in service.search_events(venue_id="yard")], ["rock"])
        self.assertEqual(service.search_events("nope"), [])


if __name__ == "__main__":
    unittest.main()
