"""Stop a worker session that spins: no file edit for a while, or the same tool call again and again.

Grok Build has no hook to inject a message mid-session, so the harness reads the worker's
streaming-json stdout (or a finished chat_history.jsonl offline) and kills the worker when a rule
fires; grok_engine then restarts it once in a fresh session with a short summary.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

NO_EDIT_TURNS: int = 5  # consecutive model turns without a write/search_replace
REPEAT_CALLS: int = 3  # the same tool call (name + identical args) this many times
EDIT_TOOLS: frozenset[str] = frozenset({"write", "search_replace"})
_IGNORED_ARGS: frozenset[str] = frozenset({"description"})  # free text, not part of what the call does


@dataclass(frozen=True, slots=True)
class LoopStop:
    turn: int  # 1-based model turn at which the rule fired
    reason: str


def call_key(name: str, arguments: object) -> str:
    args: object = arguments
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass
    if isinstance(args, dict):
        args = {key: value for key, value in args.items() if key not in _IGNORED_ARGS}
    blob: str = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


@dataclass
class LoopGuard:
    no_edit_turns: int = NO_EDIT_TURNS
    repeat_calls: int = REPEAT_CALLS
    turns: int = 0
    idle: int = 0
    seen: Counter[str] = field(default_factory=Counter)
    looked_at: list[str] = field(default_factory=list)  # files read and search commands, for the restart summary

    def feed(self, tool_calls: list[dict[str, object]]) -> LoopStop | None:
        """One assistant message (one model turn). Returns a stop when a rule fires.

        A turn with no tool call is the final answer, not idling, so it is not counted.
        """
        if not tool_calls:
            return None
        self.turns += 1
        edited: bool = False
        stop: LoopStop | None = None
        for call in tool_calls:
            name: str = str(call.get("name") or "")
            if name in EDIT_TOOLS:
                edited = True
            self._remember(name, call.get("arguments"))
            key: str = call_key(name, call.get("arguments"))
            self.seen[key] += 1
            if stop is None and self.repeat_calls > 0 and self.seen[key] >= self.repeat_calls:
                stop = LoopStop(self.turns, f"same {name} call {self.seen[key]} times")
        self.idle = 0 if edited else self.idle + 1
        if stop is None and self.no_edit_turns > 0 and self.idle >= self.no_edit_turns:
            stop = LoopStop(self.turns, f"{self.idle} turns without a file edit")
        return stop

    def _remember(self, name: str, arguments: object) -> None:
        try:
            args: object = json.loads(arguments) if isinstance(arguments, str) else arguments
        except ValueError:
            return
        if not isinstance(args, dict):
            return
        item: str = ""
        if name == "read_file":
            item = str(args.get("target_file") or "")
        elif name in {"grep", "list_dir"}:
            item = f"{name} {args.get('pattern') or args.get('target_directory') or ''}".strip()
        elif name == "run_terminal_command":
            item = str(args.get("command") or "")[:120]
        if item and item not in self.looked_at:
            self.looked_at.append(item)


def assistant_tool_calls(lines: list[str]) -> list[list[dict[str, object]]]:
    """Tool calls of every assistant message in a chat_history.jsonl (partial last line skipped)."""
    turns: list[list[dict[str, object]]] = []
    for line in lines:
        try:
            item: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("type") == "assistant":
            calls: object = item.get("tool_calls") or []
            turns.append([call for call in calls if isinstance(call, dict)] if isinstance(calls, list) else [])
    return turns


def scan(path: Path, guard: LoopGuard | None = None) -> tuple[LoopStop | None, LoopGuard]:
    """Replay a finished session log through a guard (offline check, and the live watcher's core)."""
    guard = guard or LoopGuard()
    text: str = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    for calls in assistant_tool_calls(text.splitlines()):
        stop: LoopStop | None = guard.feed(calls)
        if stop is not None:
            return stop, guard
    return None, guard


class StreamWatcher:
    """``watch`` callback for proc.run_process_group over `grok --output-format streaming-json`.

    Each model call emits a `usage` event followed by its `tool_call` events, so a turn is
    complete when the next `usage` event arrives (the tools of that next turn have not run yet).
    """

    def __init__(self, guard: LoopGuard | None = None) -> None:
        self.guard: LoopGuard = guard or LoopGuard()
        self.stop: LoopStop | None = None
        self._offset: int = 0
        self._pending: list[dict[str, object]] | None = None

    def __call__(self, out: bytes) -> bool:
        end: int = out.rfind(b"\n")
        if self.stop is None and end >= self._offset:
            chunk: bytes = out[self._offset : end]
            self._offset = end + 1
            for raw in chunk.splitlines():
                self._event(raw)
                if self.stop is not None:
                    break
        return self.stop is not None

    def _event(self, raw: bytes) -> None:
        try:
            event: object = json.loads(raw)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind: object = event.get("type")
        if kind == "usage":
            if self._pending is not None:
                self.stop = self.guard.feed(self._pending)
            self._pending = []
        elif kind == "tool_call" and self._pending is not None:
            self._pending.append(
                {"name": event.get("toolName") or event.get("title") or "", "arguments": event.get("rawInput")}
            )
