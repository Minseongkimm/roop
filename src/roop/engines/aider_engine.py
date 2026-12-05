"""Aider adapter. The harness still decides whether the edit passed."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from roop.adapters.ollama import DEFAULT_MODEL, DEFAULT_NUM_CTX
from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.patterns import STALL
from roop.engines.budget import (
    MAX_SECONDS_PER_GENERATION,
    MAX_SECONDS_PER_MULTIFILE_GENERATION,
)
from roop.engines.usage import AttemptUsage, usage_from_openrouter, usage_from_text

AIDER_MODEL: str = f"ollama_chat/{DEFAULT_MODEL}"
_STUB: str = '"""Empty implementation."""\n'
_OLLAMA_BASE: str = "http://127.0.0.1:11434"
# An API worker that prints nothing (no banner line, no streamed token) this long is stalled.
DEFAULT_STALL_SECONDS: float = 120.0


class StalledProcess(subprocess.TimeoutExpired):
    """The process was killed because it stopped producing output (not the overall timeout)."""


def default_aider_binary() -> str:
    override: str = os.environ.get("ROOP_AIDER", "").strip()
    if override:
        return override
    candidate: Path = Path(__file__).resolve().parents[3] / ".venv-aider" / "bin" / "aider"
    if candidate.is_file():
        return str(candidate)
    return "aider"


def model_settings_text(
    *,
    model: str,
    temperature: float,
    num_ctx: int | None,
    max_tokens: int | None = None,
) -> str:
    """Aider model settings. ``num_ctx`` is Ollama-only; API models pass None."""
    lines: list[str] = [
        f"- name: {model}",
        "  edit_format: whole",
        "  use_repo_map: false",
        f"  use_temperature: {temperature}",
    ]
    params: list[str] = []
    if num_ctx is not None:
        params.append(f"    num_ctx: {num_ctx}")
    if max_tokens is not None:
        params.append(f"    max_tokens: {max_tokens}")
    if params:
        lines.append("  extra_params:")
        lines.extend(params)
    return "\n".join(lines) + "\n"


def build_aider_command(
    request: EngineRequest,
    *,
    binary: str,
    model: str,
    settings_path: Path,
    stream: bool = False,
) -> list[str]:
    """Assemble one non-interactive whole-file Aider edit."""
    return [
        binary,
        "--model",
        model,
        "--edit-format",
        "whole",
        "--no-auto-commits",
        "--no-git",
        "--no-auto-test",
        "--yes-always",
        "--no-pretty",
        "--stream" if stream else "--no-stream",
        "--no-analytics",
        "--no-check-update",
        "--no-show-model-warnings",
        "--test-cmd",
        request.test_command,
        "--model-settings-file",
        str(settings_path),
        "--message",
        request.prompt,
        *request.editable_files,
    ]


class AiderEngine:
    """Run Aider once per sample. Default: the local Ollama model.

    ``extra_env`` and ``extra_args`` let the same adapter drive an
    OpenAI-compatible API model (escalation) without changing the defaults.
    """

    name: str = "aider"

    def __init__(
        self,
        *,
        binary: str | None = None,
        model: str = AIDER_MODEL,
        num_ctx: int | None = DEFAULT_NUM_CTX,
        max_tokens: int | None = None,
        timeout_seconds: float = MAX_SECONDS_PER_GENERATION,
        runner: object | None = None,
        extra_env: dict[str, str] | None = None,
        extra_args: tuple[str, ...] = (),
        name: str | None = None,
        usage_lookup: Callable[[str], dict[str, object]] | None = None,
        stall_seconds: float | None = None,
    ) -> None:
        self._binary: str = binary or default_aider_binary()
        self._model: str = model
        self._num_ctx: int | None = num_ctx
        self._max_tokens: int | None = max_tokens
        self._timeout_seconds: float = timeout_seconds
        self._runner = runner or run_process_group
        self._extra_env: dict[str, str] = dict(extra_env or {})
        self._extra_args: tuple[str, ...] = tuple(extra_args)
        self._usage_lookup: Callable[[str], dict[str, object]] | None = usage_lookup
        # API models can hang on a non-streaming completion; stream so a timeout
        # still leaves token logs and so the provider is less likely to stall.
        self._stream: bool = "OPENAI_API_BASE" in self._extra_env
        # Silence watchdog. Only streaming (API) runs print as they go, so only they get it by
        # default; a non-streaming local run is quiet until it ends. 0 turns it off.
        self._stall_seconds: float = (
            (DEFAULT_STALL_SECONDS if self._stream else 0.0) if stall_seconds is None else max(0.0, stall_seconds)
        )
        if name:
            self.name = name

    def generate(self, request: EngineRequest) -> EngineGeneration:
        before: dict[str, bytes] = _ensure_editable_files(request)
        settings: Path = request.workdir / ".agent" / "aider-model.yml"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(
            model_settings_text(
                model=self._model,
                temperature=request.temperature,
                num_ctx=self._num_ctx,
                max_tokens=self._max_tokens,
            ),
            encoding="utf-8",
        )
        command: list[str] = build_aider_command(
            request,
            binary=self._binary,
            model=self._model,
            settings_path=settings,
            stream=self._stream,
        )
        if self._extra_args:
            insert_at: int = command.index("--message")
            command[insert_at:insert_at] = list(self._extra_args)
        env: dict[str, str] = os.environ.copy()
        env["OLLAMA_API_BASE"] = _OLLAMA_BASE
        env.update(self._extra_env)
        watch: dict[str, object] = {}
        if self._stall_seconds > 0:
            watch["stall_timeout"] = self._stall_seconds
            env["PYTHONUNBUFFERED"] = "1"  # a piped Aider would otherwise buffer and look silent
        try:
            completed: subprocess.CompletedProcess[str] = self._runner(  # type: ignore[operator]
                command,
                cwd=request.workdir,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=_generation_timeout(request, self._timeout_seconds),
                **watch,
            )
        except StalledProcess as exc:
            _restore_files(request, before)
            stalled_raw: str = _output_text(exc.stdout, exc.stderr)
            return replace(
                _generation(False, "timeout", _trim_output(stalled_raw), AttemptUsage(model=self._model)),
                infra_event=STALL,
            )
        except subprocess.TimeoutExpired as exc:
            raw_timeout: str = _output_text(exc.stdout, exc.stderr)
            return _generation(False, "timeout", _trim_output(raw_timeout), self._usage(raw_timeout))
        except OSError as exc:
            return _generation(False, str(exc), "", AttemptUsage(model=self._model))
        raw: str = _output_text(completed.stdout or "", completed.stderr or "")
        usage: AttemptUsage = self._usage(raw)
        if not _editable_files_changed(request, before):
            stdout: str = completed.stdout or ""
            stderr: str = completed.stderr or ""
            applied: bool = "Applied edit to " in stdout or "Applied edit to " in stderr
            detail: str = "unchanged" if applied else (stderr or stdout or "no editable file changed").strip()
            return _generation(False, detail[:300] or "no editable file changed", _trim_output(raw), usage)
        return _generation(True, "", _trim_output(raw), usage)

    def _usage(self, raw: str) -> AttemptUsage:
        usage: AttemptUsage = usage_from_text(raw, model=self._model)
        if self._usage_lookup is not None and usage.generation_id and not usage.cost_usd:
            try:
                payload: dict[str, object] = self._usage_lookup(usage.generation_id)
            except Exception:
                payload = {}
            if payload:
                usage = usage_from_openrouter(self._model, payload)
        return usage


def run_process_group(
    command: list[str],
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    stdin: object = subprocess.DEVNULL,
    capture_output: bool = True,
    text: bool = True,
    check: bool = False,
    stall_timeout: float | None = None,
    **_ignored: object,
) -> subprocess.CompletedProcess[str]:
    """Run a command with stdin closed. On timeout, kill its process group.

    With ``stall_timeout`` the process is also killed (``StalledProcess``) when it prints
    nothing to stdout or stderr for that many seconds.
    """
    del stdin  # always closed; a caller cannot leave Aider waiting on a tty
    if stall_timeout and stall_timeout > 0 and capture_output:
        return _run_watched(command, cwd=cwd, env=env, timeout=timeout, stall_timeout=stall_timeout, check=check)
    proc: subprocess.Popen[str] = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture_output else None,
        stderr=subprocess.PIPE if capture_output else None,
        text=text,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc.pid)
        stdout, stderr = proc.communicate()
        raise subprocess.TimeoutExpired(command, timeout or 0, output=stdout, stderr=stderr)
    if check and proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, command, stdout, stderr)
    return subprocess.CompletedProcess(command, proc.returncode or 0, stdout or "", stderr or "")


def _run_watched(
    command: list[str],
    *,
    cwd: Path | str | None,
    env: dict[str, str] | None,
    timeout: float | None,
    stall_timeout: float,
    check: bool,
    clock: Callable[[], float] = time.monotonic,
) -> subprocess.CompletedProcess[str]:
    """Same contract as ``run_process_group`` plus the silence watchdog (bytes are read raw so a
    partial line from a streaming model still counts as activity)."""
    proc: subprocess.Popen[bytes] = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    started: float = clock()
    last: list[float] = [started]
    buffers: dict[str, bytearray] = {"out": bytearray(), "err": bytearray()}

    def pump(stream: object, key: str) -> None:
        read = getattr(stream, "read1", None) or getattr(stream, "read")
        while True:
            chunk: bytes = read(4096)
            if not chunk:
                return
            buffers[key].extend(chunk)
            last[0] = clock()

    threads: list[threading.Thread] = [
        threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True),
        threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True),
    ]
    for thread in threads:
        thread.start()

    def collected() -> tuple[str, str]:
        for thread in threads:
            thread.join(timeout=2)
        return (
            bytes(buffers["out"]).decode("utf-8", "replace"),
            bytes(buffers["err"]).decode("utf-8", "replace"),
        )

    while True:
        try:
            proc.wait(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            pass
        now: float = clock()
        if timeout is not None and now - started >= timeout:
            _kill_process_group(proc.pid)
            proc.wait()
            out, err = collected()
            raise subprocess.TimeoutExpired(command, timeout, output=out, stderr=err)
        if now - last[0] >= stall_timeout:
            _kill_process_group(proc.pid)
            proc.wait()
            out, err = collected()
            raise StalledProcess(command, stall_timeout, output=out, stderr=err)
    out, err = collected()
    if check and proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, command, out, err)
    return subprocess.CompletedProcess(command, proc.returncode or 0, out, err)


def _restore_files(request: EngineRequest, before: dict[str, bytes]) -> None:
    """Put the editable files back as they were before a killed run."""
    for relative, original in before.items():
        path: Path = request.workdir / relative
        if not path.is_file() or path.read_bytes() != original:
            path.write_bytes(original)


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            return


def _generation(format_ok: bool, format_error: str, raw: str, usage: AttemptUsage) -> EngineGeneration:
    return EngineGeneration(
        format_ok=format_ok,
        format_error=format_error,
        raw_output=raw,
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cached_tokens=usage.cached_tokens,
        provider_cost_usd=usage.provider_cost_usd,
        cache_cost_usd=usage.cache_cost_usd,
        cost_usd=usage.cost_usd,
    )


def _generation_timeout(request: EngineRequest, single_file_seconds: float) -> float:
    """Several whole files may need longer than one small file, but never past the caller cap.

    Local 7B defaults to 240s and may extend to 600s for multifile rewrites. A shorter
    explicit timeout (the overnight fallback) is a hard cap so a hung API call dies sooner.
    """
    if len(request.editable_files) > 1 and single_file_seconds >= MAX_SECONDS_PER_GENERATION:
        return max(single_file_seconds, MAX_SECONDS_PER_MULTIFILE_GENERATION)
    return single_file_seconds


def _ensure_editable_files(request: EngineRequest) -> dict[str, bytes]:
    before: dict[str, bytes] = {}
    for relative in request.editable_files:
        path: Path = request.workdir / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_STUB, encoding="utf-8")
        if path.is_file():
            before[relative] = path.read_bytes()
    return before


def _editable_files_changed(request: EngineRequest, before: dict[str, bytes]) -> bool:
    for relative, original in before.items():
        path: Path = request.workdir / relative
        if not path.is_file() or path.read_bytes() != original:
            return True
    return False


def _output_text(stdout: object, stderr: object) -> str:
    out: str = stdout if isinstance(stdout, str) else ""
    err: str = stderr if isinstance(stderr, str) else ""
    return f"{out}\n{err}".strip()


def _trim_output(text: str, limit: int = 4000) -> str:
    """Keep the head and the tail so Aider's trailing Tokens/Cost lines survive."""
    if len(text) <= limit:
        return text
    keep: int = max(1, limit // 2)
    return text[:keep] + "\n...\n" + text[-keep:]
