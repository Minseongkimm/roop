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

class TestAuditFields(unittest.TestCase):
    def test_records_only_changed_fields(self) -> None:
        service = _service()
        event = _event(service, title="Gala", capacity=10, price=1000)
        service.update_event(event.id, title="Gala Night", capacity=12)
        rows = service.store.list_audit(event.id)
        self.assertEqual(len(rows), 1)
        changes = dict((name, (old, new)) for name, old, new in rows[0].changes)
        self.assertEqual(changes["title"], ("Gala", "Gala Night"))
        self.assertEqual(changes["capacity"], (10, 12))
        self.assertNotIn("price_cents", changes)
        self.assertNotIn("slug", changes)
        # no-op update writes nothing
        service.update_event(event.id, title="Gala Night")
        self.assertEqual(len(service.store.list_audit(event.id)), 1)


if __name__ == "__main__":
    unittest.main()
