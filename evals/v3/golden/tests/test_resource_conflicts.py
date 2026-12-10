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

class TestResourceConflicts(unittest.TestCase):
    def test_overlap_same_resource_and_back_to_back(self) -> None:
        service = _service()
        now = service.clock.now()
        _event(
            service,
            title="A",
            slug="a",
            starts=now + timedelta(hours=1),
            ends=now + timedelta(hours=3),
            venue="hall",
            resources=("room-a", "projector"),
        )
        with self.assertRaises(ValueError) as caught:
            _event(
                service,
                title="B",
                slug="b",
                starts=now + timedelta(hours=2),
                ends=now + timedelta(hours=4),
                venue="yard",
                resources=("projector",),
            )
        self.assertEqual(str(caught.exception), "resource conflict")
        # back-to-back with same resource is ok
        ok = _event(
            service,
            title="C",
            slug="c",
            starts=now + timedelta(hours=3),
            ends=now + timedelta(hours=4),
            venue="yard",
            resources=("projector",),
        )
        self.assertEqual(ok.slug, "c")
        # a different resource may overlap
        _event(
            service,
            title="D",
            slug="d",
            starts=now + timedelta(hours=1),
            ends=now + timedelta(hours=3),
            venue="other",
            resources=("room-b",),
        )


if __name__ == "__main__":
    unittest.main()
