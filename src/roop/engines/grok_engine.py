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

from roop.engines.proc import (
    _editable_files_changed,
    _ensure_editable_files,
    _output_text,
    _restore_files,
    _trim_output,
    run_process_group,
)
from roop.engines.base import EngineGeneration, EngineRequest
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
        f"Done = this test command passes: {request.test_command}"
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
        "json",
        "--max-turns",
        str(max_turns),
        "--disallowed-tools",
        DENIED_TOOLS,
        "--no-subagents",
        *effort_args,
        "--no-auto-update",
        *(["--sandbox", BLIND_SANDBOX] if BLIND_SANDBOX else []),
    ]


def parse_grok_result(stdout: str, model: str) -> tuple[AttemptUsage, str]:
    """Return (usage, error). The last JSON object on stdout is the result."""
    data: dict[str, object] = {}
    for line in reversed(stdout.strip().splitlines() or [""]):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
                break
            except ValueError:
                continue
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
    if data.get("is_error") or str(data.get("subtype", "success")) != "success":
        error = str(data.get("subtype") or "error")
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
        command: list[str] = build_grok_command(
            request, binary=self._binary, model=self._model, max_turns=self._max_turns, effort=self._effort
        )
        empty: AttemptUsage = AttemptUsage(model=self._price_model)
        try:
            completed = self._runner(
                command,
                cwd=request.workdir,
                env=worker_env(),
                check=False,
                capture_output=True,
                text=True,
                timeout=self._timeout,
            )
        except subprocess.TimeoutExpired as exc:
            _restore_files(request, before)
            raw: str = _output_text(exc.stdout, exc.stderr)
            return _generation(False, "timeout", _trim_output(raw), empty)
        except OSError as exc:
            return _generation(False, str(exc), "", empty)
        stdout: str = completed.stdout or ""
        raw = _output_text(stdout, completed.stderr or "")
        usage, error = parse_grok_result(stdout, self._price_model)
        if not _editable_files_changed(request, before):
            detail: str = error or "no editable file changed"
            return _generation(False, detail[:300], _trim_output(raw), usage)
        return _generation(True, "", _trim_output(raw), usage)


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
