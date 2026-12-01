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

from pathlib import Path
from src.legacy import import_legacy

class TestImportLegacy(unittest.TestCase):
    def test_imports_skips_and_reports(self) -> None:
        service = _service()
        path = Path("legacy.csv")
        path.write_text(
            "\n".join(
                [
                    "kind,title,slug,starts_at,ends_at,capacity,price_cents,email,quantity",
                    "event,Gala,gala,2026-07-01T18:00:00+00:00,2026-07-01T21:00:00+00:00,10,1000,,",
                    "booking,gala,gala,,,,,ada@example.com,2",
                    "booking,gala,gala,,,,,ada@example.com,2",
                    "booking,gala,missing,,,,,bob@example.com,1",
                    "nope,,,,,,,x,1",
                    "event,Gala,gala,2026-07-01T18:00:00+00:00,2026-07-01T21:00:00+00:00,10,1000,,",
                    "booking,gala,gala,,,,,cia@example.com,1",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        result = import_legacy(service, path)
        self.assertEqual(result["events"], 1)
        self.assertEqual(result["bookings"], 2)
        self.assertEqual(service.taken(service.list_events()[0].id), 3)
        lines = {item["line"] for item in result["errors"]}
        self.assertIn(5, lines)
        self.assertIn(6, lines)
        # second import is idempotent
        again = import_legacy(service, path)
        self.assertEqual(again["events"], 0)
        self.assertEqual(again["bookings"], 0)


if __name__ == "__main__":
    unittest.main()
