"""Grok Build worker (headless `grok -p`). It only edits files; the harness still decides pass or fail.

The model is a custom entry in ``~/.grok/config.toml`` (OpenAI-compatible endpoint, key from an
env var), so no xAI login or Grok model is involved. The harness still decides pass or fail.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import replace

from roop.engines.loop_guard import LoopGuard, LoopStop, StreamWatcher
from roop.engines.proc import (
    WatchStopped,
    _editable_files_changed,
    _ensure_editable_files,
    _output_text,
    _restore_files,
    _trim_output,
    run_process_group,
)
from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.feedback import sanitize_feedback
from roop.engines.usage import AttemptUsage, price_per_token

DEFAULT_MAX_TURNS: int = 25
# Tools never called by the worker in the two v4 runs (initial + blind) are denied so their
# definitions are not resent every turn. Kept: every tool used at least once, plus
# get_command_or_subagent_output (Grok drops kill_command_or_subagent when it is denied).
DENIED_TOOLS: str = (
    "web_search,web_fetch,Agent,monitor,search_tool,use_tool,workflow,"
    "enter_plan_mode,exit_plan_mode,ask_user_question,send_feedback,"
    "image_gen,image_edit,image_to_video,reference_to_video"
)
# Blind eval: kernel-enforced sandbox profile (deny list in $GROK_HOME/sandbox.toml) that hides the
# golden tests, reference solutions and old run folders from the worker. Empty disables it.
BLIND_SANDBOX: str = os.environ.get("ROOP_GROK_SANDBOX", "roop-blind-strict")
# Private temp dir for the sandboxed worker (/tmp is denied: it holds golden-test copies).
WORKER_TMPDIR: str = "/home/box/roop-worker-tmp"
DEFAULT_EFFORT: str = "low"
# The worker never needs git (the harness owns the tree); git calls only hunted for old
# history and once hung for 127s. Permission deny rules also hold under --yolo.
GIT_DENY: str = "Bash(git*) Bash(*&& git*) Bash(*; git*) Bash(*|| git*) Bash(*| git*)"
# A retry session that the loop guard stops is restarted this many times, fresh, with a summary.
LOOP_RESTARTS: int = 1


def default_grok_binary() -> str:
    override: str = os.environ.get("ROOP_GROK", "").strip()
    if override:
        return override
    return shutil.which("grok") or os.path.expanduser("~/.local/bin/grok")


def build_grok_command(
    request: EngineRequest, *, binary: str, model: str, max_turns: int, effort: str = DEFAULT_EFFORT
) -> list[str]:
    # Fixed rules live in ~/.grok/rules (loaded in headless runs); the prompt keeps only the
    # task-specific parts: what to change (+ feedback), which files, out of scope, done.
    prompt: str = (
        f"{request.prompt}\n\n"
        "The hidden tests are not available; do not search for them. Implement from the spec.\n"
        "Out of scope: tests and every file not listed above. Do not leave scratch files "
        "(for example CSV files made while testing) in the project; delete them before you finish.\n"
        f"Done = this test command passes: {sanitize_feedback(request.test_command)}"
    )
    effort_args: list[str] = ["--effort", effort] if effort else []
    return [
        binary,
        "-p",
        prompt,
        "-m",
        model,
        "--cwd",
        str(request.workdir),
        "--yolo",
        "--output-format",
        "streaming-json",
        "--max-turns",
        str(max_turns),
        "--disallowed-tools",
        DENIED_TOOLS,
        "--deny",
        GIT_DENY,
        "--no-subagents",
        *effort_args,
        "--no-auto-update",
        *(["--sandbox", BLIND_SANDBOX] if BLIND_SANDBOX else []),
    ]


def parse_grok_result(stdout: str, model: str) -> tuple[AttemptUsage, str]:
    """Return (usage, error). The last JSON object on stdout is the result.

    With streaming-json the last object is the end event; a killed run has none, so its
    per-call usage events are summed instead.
    """
    data: dict[str, object] = {}
    calls: dict[str, int] = {"input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    lines: list[str] = stdout.strip().splitlines() or [""]
    for line in lines:
        if '"type":"usage"' not in line.replace(" ", ""):
            continue
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("usage"), dict):
            for key in calls:
                calls[key] += int(event["usage"].get(key) or 0)
    for line in reversed(lines):
        line = line.strip()
        if line.startswith("{"):
            try:
                candidate: object = json.loads(line)
            except ValueError:
                continue
            if isinstance(candidate, dict) and candidate.get("type") in ("end", "result", None):
                data = candidate
            break
    if not data and any(calls.values()):
        data = {"usage": calls, "subtype": "killed"}
    if not data:
        try:
            data = json.loads(stdout)
        except ValueError:
            return AttemptUsage(model=model), "no json result"
    usage: dict[str, object] = data.get("usage") if isinstance(data.get("usage"), dict) else {}  # type: ignore[assignment]
    inp: int = int(usage.get("input_tokens") or 0)
    cached: int = int(usage.get("cache_read_input_tokens") or 0)
    out: int = int(usage.get("output_tokens") or 0)
    cost: float = 0.0
    prices = price_per_token(model)
    if prices:
        cost = inp * prices[0] + out * prices[1] + cached * prices[2]
    error: str = ""
    stop_reason: str = str(data.get("stopReason") or "end_turn")
    if data.get("is_error") or str(data.get("subtype", "success")) != "success":
        error = str(data.get("subtype") or "error")
    elif stop_reason != "end_turn":
        error = stop_reason
    return (
        AttemptUsage(
            model=model,
            input_tokens=inp + cached,
            output_tokens=out,
            cached_tokens=cached,
            provider_cost_usd=cost,
            cost_usd=cost,
        ),
        error,
    )


def worker_env() -> dict[str, str]:
    env: dict[str, str] = os.environ.copy()
    if BLIND_SANDBOX and os.path.isdir(WORKER_TMPDIR):
        env["TMPDIR"] = WORKER_TMPDIR
    return env


class GrokBuildEngine:
    """Run ``grok -p`` once per sample, inside the task's workdir."""

    name: str = "grok"

    def __init__(
        self,
        *,
        model: str = "qwen4-or",
        price_model: str = "qwen/qwen4-35b-a3b",
        binary: str | None = None,
        timeout_seconds: float = 600.0,
        max_turns: int = DEFAULT_MAX_TURNS,
        effort: str = DEFAULT_EFFORT,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self._model: str = model
        self._price_model: str = price_model
        self._binary: str = binary or default_grok_binary()
        self._timeout: float = timeout_seconds
        self._max_turns: int = max_turns
        self._effort: str = effort
        self._runner = runner or run_process_group
        self.name = f"grok:{price_model}"

    def generate(self, request: EngineRequest) -> EngineGeneration:
        before: dict[str, bytes] = _ensure_editable_files(request)
        empty: AttemptUsage = AttemptUsage(model=self._price_model)
        total: AttemptUsage = empty
        current: EngineRequest = request
        restarts: int = 0
        stopped: str = ""
        while True:
            # Only retries are watched: a first attempt legitimately explores the repo for a while.
            watcher: StreamWatcher | None = StreamWatcher(LoopGuard()) if request.is_retry else None
            command: list[str] = build_grok_command(
                current, binary=self._binary, model=self._model, max_turns=self._max_turns, effort=self._effort
            )
            try:
                completed = self._runner(
                    command,
                    cwd=request.workdir,
                    env=worker_env(),
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=self._timeout,
                    **({"watch": watcher} if watcher is not None else {}),
                )
            except WatchStopped as exc:
                usage, _ = parse_grok_result(exc.stdout, self._price_model)
                total = _add_usage(total, usage)
                stop: LoopStop | None = watcher.stop if watcher is not None else None
                stopped = f"loop_stop: {stop.reason} at turn {stop.turn}" if stop else "loop_stop"
                if restarts >= LOOP_RESTARTS or watcher is None:
                    raw = _output_text(exc.stdout, exc.stderr)
                    ok: bool = _editable_files_changed(request, before)
                    return _generation(ok, "" if ok else stopped, _trim_output(raw), total)
                restarts += 1
                current = replace(request, prompt=restart_prompt(request, before, stop, watcher.guard))
                continue
            except subprocess.TimeoutExpired as exc:
                _restore_files(request, before)
                raw: str = _output_text(exc.stdout, exc.stderr)
                return _generation(False, "timeout", _trim_output(raw), total)
            except OSError as exc:
                return _generation(False, str(exc), "", total)
            break
        stdout: str = completed.stdout or ""
        raw = _output_text(stdout, completed.stderr or "")
        usage, error = parse_grok_result(stdout, self._price_model)
        total = _add_usage(total, usage)
        if stopped:
            raw = f"[{stopped}; restarted fresh]\n{raw}"
        if not _editable_files_changed(request, before):
            detail: str = error or "no editable file changed"
            return _generation(False, detail[:300], _trim_output(raw), total)
        return _generation(True, "", _trim_output(raw), total)


def restart_prompt(
    request: EngineRequest, before: dict[str, bytes], stop: LoopStop | None, guard: LoopGuard
) -> str:
    """Same task + what the stopped session did, so the fresh session does not redo it."""
    from roop.engines.feedback import short_diff

    now: dict[str, bytes] = {}
    for relative in request.editable_files:
        path = request.workdir / relative
        now[relative] = path.read_bytes() if path.is_file() else b""
    diff: str = short_diff(before, now, request.editable_files, limit=1500) or "(no file changed)"
    looked: str = "\n".join(f"- {item}" for item in guard.looked_at[-15:]) or "-"
    reason: str = stop.reason if stop else "looping"
    return (
        f"{request.prompt.rstrip()}\n\n"
        f"A previous session on this attempt was stopped by the harness ({reason}). "
        "The files on disk keep what it changed.\n"
        f"Changed so far in that session:\n{diff}\n"
        f"Already looked at (do not repeat these searches):\n{looked}\n"
        "Edit the editable files now to fix the failure above, then run the test command once."
    )


def _add_usage(a: AttemptUsage, b: AttemptUsage) -> AttemptUsage:
    return replace(
        a,
        input_tokens=a.input_tokens + b.input_tokens,
        output_tokens=a.output_tokens + b.output_tokens,
        cached_tokens=a.cached_tokens + b.cached_tokens,
        provider_cost_usd=a.provider_cost_usd + b.provider_cost_usd,
        cost_usd=a.cost_usd + b.cost_usd,
    )


def _generation(ok: bool, error: str, raw: str, usage: AttemptUsage) -> EngineGeneration:
    return replace(
        EngineGeneration(format_ok=ok, format_error=error, raw_output=raw),
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cached_tokens=usage.cached_tokens,
        provider_cost_usd=usage.provider_cost_usd,
        cache_cost_usd=usage.cache_cost_usd,
        cost_usd=usage.cost_usd,
    )
