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

class TestWindowOverlap(unittest.TestCase):
    def test_overlap_and_back_to_back(self) -> None:
        service = _service()
        now = service.clock.now()
        a_start, a_end = now + timedelta(days=1), now + timedelta(days=1, hours=2)
        _event(service, title="A", starts=a_start, ends=a_end, venue="hall")
        with self.assertRaises(ValueError) as caught:
            _event(service, title="B", starts=a_start + timedelta(hours=1), ends=a_end + timedelta(hours=1), venue="hall")
        self.assertEqual(str(caught.exception), "schedule conflict")
        # back-to-back is allowed
        later = _event(service, title="C", starts=a_end, ends=a_end + timedelta(hours=1), venue="hall")
        self.assertEqual(later.title, "C")
        # a different venue may overlap
        _event(service, title="D", starts=a_start, ends=a_end, venue="other")
        # touching from the left
        _event(service, title="E", starts=a_start - timedelta(hours=1), ends=a_start, venue="hall")


if __name__ == "__main__":
    unittest.main()
