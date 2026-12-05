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

class TestMembershipReserve(unittest.TestCase):
    def test_reserved_seats_are_members_only(self) -> None:
        service = _service()
        event = _event(service, capacity=5, member_reserve=2)
        service.store.add_member("vip@example.com")
        service.book(event.id, "ada@example.com", 3)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "members only")
        vip = service.book(event.id, "vip@example.com", 2)
        self.assertTrue(vip.member)
        self.assertEqual(service.taken(event.id), 5)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "other-vip@example.com", 1, member=True)
        self.assertEqual(str(caught.exception), "sold out")

    def test_flag_and_zero_reserve(self) -> None:
        service = _service()
        event = _event(service, capacity=3, member_reserve=0)
        flagged = service.book(event.id, "ada@example.com", 1, member=True)
        self.assertTrue(flagged.member)
        service.book(event.id, "bob@example.com", 2)
        self.assertEqual(service.taken(event.id), 3)


if __name__ == "__main__":
    unittest.main()
