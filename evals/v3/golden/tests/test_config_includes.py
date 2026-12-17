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

import json
from pathlib import Path
from src.settings import load_settings

class TestConfigIncludes(unittest.TestCase):
    def test_includes_override_env_and_cycles(self) -> None:
        root = Path(self.id().replace(".", "_") + "_cfg")
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        root.mkdir()
        (root / "base.json").write_text(json.dumps({"timezone": "UTC", "tax_bps": 0, "name": "base"}), encoding="utf-8")
        (root / "local.json").write_text(
            json.dumps({"include": "base.json", "tax_bps": 100, "venue": "hall"}),
            encoding="utf-8",
        )
        data = load_settings(root / "local.json")
        self.assertEqual(data["timezone"], "UTC")
        self.assertEqual(data["tax_bps"], 100)
        self.assertEqual(data["name"], "base")
        self.assertEqual(data["venue"], "hall")
        self.assertNotIn("include", data)
        env = load_settings(root / "local.json", environ={"SETTINGS_TAX_BPS": "250", "SETTINGS_LIVE": "true", "IGNORE": "1"})
        self.assertEqual(env["tax_bps"], 250)
        self.assertIs(env["live"], True)
        self.assertNotIn("IGNORE", env)
        (root / "a.json").write_text(json.dumps({"include": "b.json"}), encoding="utf-8")
        (root / "b.json").write_text(json.dumps({"include": "a.json"}), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            load_settings(root / "a.json")
        self.assertEqual(str(caught.exception), "include cycle")
        with self.assertRaises(ValueError):
            load_settings(root / "missing.json")


if __name__ == "__main__":
    unittest.main()
