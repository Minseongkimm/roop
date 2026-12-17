"""Helpers for writing v3 task overlays from the fixture."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixture" / "src"
TASKS: list[dict[str, object]] = []


def read_fix(name: str) -> str:
    return (FIXTURE / name).read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")


def add_task(
    *,
    task_id: str,
    difficulty: str,
    title: str,
    description: str,
    acceptance: str,
    src_files: list[str],
    tests: str,
    reference: dict[str, str],
    stub: dict[str, str],
) -> None:
    ident = task_id.replace("-", "_")
    write(ROOT / "golden" / "tests" / f"test_{ident}.py", tests)
    for rel, text in reference.items():
        write(ROOT / "reference" / task_id / rel, text)
    for rel, text in stub.items():
        write(ROOT / "stubs" / task_id / rel, text)
    TASKS.append(
        {
            "id": task_id,
            "difficulty": difficulty,
            "title": title,
            "description": (
                "The project is a small in-memory venue booking service under src/. "
                "Implement only the source files under src/. Do NOT create or modify tests; "
                "golden tests are already provided. "
            )
            + description,
            "allow_paths": "src/**",
            "acceptance_criteria": acceptance,
            "verify_command": f"python3 -m unittest discover -s tests -p test_{ident}.py -v",
            "protected_globs": [f"tests/test_{ident}.py"],
            "golden_test": f"golden/tests/test_{ident}.py",
            "split": "heldout",
            "src_files": src_files,
        }
    )


def write_manifest() -> None:
    payload = {
        "name": "roop-eval-v3",
        "description": (
            "Harder venue-booking tasks than v2. Hidden tests live under golden/. "
            "Reference solutions are for oracle checks only and are never given to the worker."
        ),
        "verify_default": "python3 -m unittest discover -s tests -v",
        "fixture": "fixture",
        "tasks": TASKS,
    }
    write(ROOT / "manifest.json", json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


PREAMBLE = '''from __future__ import annotations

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
'''
