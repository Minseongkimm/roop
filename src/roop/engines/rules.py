"""Global failure rules: failure patterns counted across ALL tasks, promoted to prompt rules.

One JSON object per line, one row per pattern (see ``patterns.py``). Every failed attempt
adds an occurrence for each pattern it showed. An occurrence is counted once per
(task, pattern, run), so one task failing the same way on three attempts is one signal.
A pattern with ``count >= min_occurrences`` is promoted to an active rule and goes into the
FIRST attempt prompt of every later task (size-capped). Infrastructure events such as an
API stall are kept as separate rows and never become rules or code lessons.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import re

from roop.engines.patterns import (
    DEFAULT_INSTRUCTIONS,
    INFRA_PATTERNS,
    OTHER,
    FailureEvidence,
    PatternHit,
    classify_failure,
)

DEFAULT_RULES_PATH: Path = Path.home() / ".roop" / "rules.jsonl"
DEFAULT_MIN_OCCURRENCES: int = 2
MAX_PROMPT_RULES: int = 5
MAX_PROMPT_CHARS: int = 900
_MAX_EXAMPLES: int = 5
_MAX_KEYS: int = 400


def default_rules_path() -> Path:
    env: str = os.environ.get("ROOP_RULES_PATH", "").strip()
    return Path(env) if env else DEFAULT_RULES_PATH


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class RuleChange:
    """What one ``record`` call changed, for logging and the morning report."""

    pattern: str
    is_new: bool
    promoted_now: bool


class RuleStore:
    def __init__(self, path: Path, *, min_occurrences: int = DEFAULT_MIN_OCCURRENCES) -> None:
        self.path: Path = Path(path)
        self.min_occurrences: int = max(1, int(min_occurrences))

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
            if isinstance(row, dict) and row.get("pattern"):
                rows.append(row)
        return rows

    def record(
        self,
        hit: PatternHit,
        *,
        task_id: str,
        run_id: str,
        raw_cause: str = "",
    ) -> RuleChange:
        """Count one occurrence of ``hit.pattern`` for (task, run). Idempotent per (task, run)."""
        rows: list[dict[str, object]] = self.load()
        row: dict[str, object] | None = next((item for item in rows if item["pattern"] == hit.pattern), None)
        stamp: str = _now()
        is_new: bool = row is None
        if row is None:
            row = _new_row(hit.pattern, stamp)
            rows.append(row)
        key: str = f"{task_id}@{run_id}"
        keys: list[str] = list(row.get("keys") or [])  # type: ignore[call-overload]
        promoted_now: bool = False
        if key not in keys:
            keys.append(key)
            row["keys"] = keys[-_MAX_KEYS:]
            row["count"] = int(row.get("count") or 0) + 1  # type: ignore[call-overload]
            row["last_ts"] = stamp
            tasks: list[str] = list(row.get("tasks") or [])  # type: ignore[call-overload]
            if task_id and task_id not in tasks:
                tasks.append(task_id)
            row["tasks"] = tasks
            examples: list[dict[str, str]] = list(row.get("examples") or [])  # type: ignore[call-overload]
            examples.append({"task": task_id, "test": hit.test, "evidence": raw_cause or hit.evidence})
            row["examples"] = examples[-_MAX_EXAMPLES:]
            promoted_now = self._maybe_promote(row, stamp)
        self._save(rows)
        return RuleChange(pattern=hit.pattern, is_new=is_new, promoted_now=promoted_now)

    def reconcile(self) -> list[str]:
        """Re-apply the threshold to every row (after the threshold changed). Returns newly promoted."""
        rows: list[dict[str, object]] = self.load()
        stamp: str = _now()
        promoted: list[str] = [str(row["pattern"]) for row in rows if self._maybe_promote(row, stamp)]
        if promoted:
            self._save(rows)
        return promoted

    def active(self, *, limit: int = MAX_PROMPT_RULES) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = [
            row for row in self.load() if row.get("promoted") and str(row.get("instruction") or "").strip()
        ]
        rows.sort(key=lambda row: (-int(row.get("helped") or 0), -int(row.get("count") or 0), str(row["pattern"])))  # type: ignore[call-overload]
        return rows[:limit]

    def prompt_block(
        self, *, limit: int = MAX_PROMPT_RULES, max_chars: int = MAX_PROMPT_CHARS
    ) -> tuple[str, tuple[str, ...]]:
        """(text for the first-attempt prompt, patterns it contains). Empty when no rule is active."""
        lines: list[str] = []
        used: list[str] = []
        size: int = 0
        for row in self.active(limit=limit):
            text: str = f"- {str(row['instruction']).strip()}"
            if size + len(text) > max_chars:
                break
            lines.append(text)
            used.append(str(row["pattern"]))
            size += len(text) + 1
        if not lines:
            return "", ()
        return "Rules learned from earlier failures on other tasks (apply them before you answer):\n" + "\n".join(lines), tuple(used)

    def record_outcome(self, patterns: tuple[str, ...], *, passed: bool, first_try: bool) -> None:
        """A task that had these rules in its first prompt ended. ``helped`` = the task passed."""
        if not patterns:
            return
        rows: list[dict[str, object]] = self.load()
        changed: bool = False
        for row in rows:
            if row["pattern"] not in patterns:
                continue
            row["applied"] = int(row.get("applied") or 0) + 1  # type: ignore[call-overload]
            if passed:
                row["helped"] = int(row.get("helped") or 0) + 1  # type: ignore[call-overload]
            if first_try:
                row["first_try_helped"] = int(row.get("first_try_helped") or 0) + 1  # type: ignore[call-overload]
            changed = True
        if changed:
            self._save(rows)

    def since(self, started_at: str) -> dict[str, list[dict[str, object]]]:
        """Rows new, seen, or promoted at or after ``started_at`` (ISO timestamps compare as text)."""
        rows: list[dict[str, object]] = self.load()
        return {
            "new": [row for row in rows if str(row.get("first_ts") or "") >= started_at],
            "seen": [row for row in rows if str(row.get("last_ts") or "") >= started_at],
            "promoted": [row for row in rows if str(row.get("promoted_ts") or "") >= started_at],
        }

    def _maybe_promote(self, row: dict[str, object], stamp: str) -> bool:
        pattern: str = str(row["pattern"])
        if row.get("promoted") or pattern in INFRA_PATTERNS or pattern == OTHER:
            return False
        if not str(row.get("instruction") or "").strip():
            return False
        if int(row.get("count") or 0) < self.min_occurrences:  # type: ignore[call-overload]
            return False
        row["promoted"] = True
        row["promoted_ts"] = stamp
        return True

    def _save(self, rows: list[dict[str, object]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp: Path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        tmp.replace(self.path)


def _new_row(pattern: str, stamp: str) -> dict[str, object]:
    return {
        "pattern": pattern,
        "infra": pattern in INFRA_PATTERNS,
        "instruction": DEFAULT_INSTRUCTIONS.get(pattern, ""),
        "count": 0,
        "tasks": [],
        "keys": [],
        "examples": [],
        "promoted": False,
        "applied": 0,
        "helped": 0,
        "first_try_helped": 0,
        "first_ts": stamp,
        "last_ts": stamp,
    }


_LESSON_RE: re.Pattern[str] = re.compile(r"failed \((?P<kind>[^)]*)\): (?P<cause>.*?)(?: at `(?P<line>.*)`)?$", re.DOTALL)


def seed_from_lessons(store: RuleStore, lessons_path: Path) -> list[RuleChange]:
    """Classify every ``failed`` lesson in a lessons file and count it in the rules store.

    Safe to run again: an occurrence is keyed by (task, pattern, ``seed:<file name>``).
    """
    changes: list[RuleChange] = []
    if not Path(lessons_path).is_file():
        return changes
    for raw in Path(lessons_path).read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            row: object = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or row.get("status") != "failed":
            continue
        lesson: str = str(row.get("lesson") or "")
        parsed: re.Match[str] | None = _LESSON_RE.search(lesson.splitlines()[0] if lesson else "")
        cause: str = parsed.group("cause") if parsed else ""
        line: str = (parsed.group("line") or "") if parsed else ""
        hit: PatternHit = classify_failure(
            FailureEvidence(
                kind=str(row.get("kind") or ""), test=str(row.get("test") or ""), detail=cause, line=line
            )
        )
        changes.append(
            store.record(hit, task_id=str(row.get("task_id") or ""), run_id=f"seed:{Path(lessons_path).name}", raw_cause=hit.evidence)
        )
    return changes
