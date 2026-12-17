"""Persistent lessons: what failed, and what fixed it, kept across nights.

One JSON object per line. A lesson is keyed by (task, status, test), so a repeat
updates the row (``seen`` goes up) instead of adding a duplicate. A ``fixed``
lesson wins over the ``failed`` one for the same test when prompts are built.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LESSONS_PATH: Path = Path.home() / ".roop" / "lessons.jsonl"
MAX_PROMPT_LESSONS: int = 5
MAX_PROMPT_CHARS: int = 1200
MAX_STORED: int = 500


def default_lessons_path() -> Path:
    env: str = os.environ.get("ROOP_LESSONS_PATH", "").strip()
    return Path(env) if env else DEFAULT_LESSONS_PATH


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class LessonStore:
    def __init__(self, path: Path) -> None:
        self.path: Path = Path(path)

    def load(self) -> list[dict[str, object]]:
        if not self.path.is_file():
            return []
        rows: list[dict[str, object]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row: object = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("key"):
                rows.append(row)
        return rows

    def record_failure(
        self, *, task_id: str, test: str, kind: str, files: tuple[str, ...], cause: str, line: str = ""
    ) -> None:
        detail: str = f"{test} failed ({kind}): {cause}"
        if line:
            detail += f" at `{line}`"
        self._upsert(task_id, "failed", test, kind, files, detail)

    def record_fix(
        self, *, task_id: str, test: str, kind: str, files: tuple[str, ...], diff: str, attempt: int
    ) -> None:
        detail: str = f"{test} was fixed on attempt {attempt} by this change:\n{diff}".strip()
        self._upsert(task_id, "fixed", test, kind, files, detail)

    def relevant(
        self,
        task_id: str,
        files: tuple[str, ...] = (),
        *,
        limit: int = MAX_PROMPT_LESSONS,
        max_chars: int = MAX_PROMPT_CHARS,
    ) -> str:
        """Newest lessons for this task or its files, fixes before failures, size-capped."""
        wanted: set[str] = set(files)
        picked: dict[tuple[str, str], dict[str, object]] = {}
        for row in self.load():
            same_task: bool = row.get("task_id") == task_id
            shares_file: bool = bool(wanted & set(row.get("files") or []))  # type: ignore[arg-type]
            if not (same_task or shares_file):
                continue
            slot: tuple[str, str] = (str(row.get("task_id")), str(row.get("test")))
            current: dict[str, object] | None = picked.get(slot)
            if current is None or (row["status"] == "fixed" and current["status"] != "fixed"):
                picked[slot] = row
        ordered: list[dict[str, object]] = sorted(
            picked.values(),
            key=lambda row: (row.get("task_id") == task_id, str(row.get("last_ts"))),
            reverse=True,
        )
        out: list[str] = []
        used: int = 0
        for row in ordered[:limit]:
            text: str = "- " + str(row.get("lesson") or "").replace("\n", "\n  ")
            if used + len(text) > max_chars:
                break
            out.append(text)
            used += len(text) + 1
        return "\n".join(out)

    def added_since(self, started_at: str) -> list[dict[str, object]]:
        """Rows first written at or after ``started_at`` (ISO timestamps compare as text)."""
        return [row for row in self.load() if str(row.get("first_ts") or "") >= started_at]

    def _upsert(self, task_id: str, status: str, test: str, kind: str, files: tuple[str, ...], lesson: str) -> None:
        key: str = f"{task_id}|{status}|{test}"
        stamp: str = _now()
        rows: list[dict[str, object]] = self.load()
        for row in rows:
            if row["key"] == key:
                row.update(lesson=lesson, kind=kind, last_ts=stamp, seen=int(row.get("seen") or 1) + 1)
                break
        else:
            rows.append(
                {
                    "key": key,
                    "task_id": task_id,
                    "status": status,
                    "test": test,
                    "kind": kind,
                    "files": list(files),
                    "lesson": lesson,
                    "seen": 1,
                    "first_ts": stamp,
                    "last_ts": stamp,
                }
            )
        rows = rows[-MAX_STORED:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp: Path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        tmp.replace(self.path)
