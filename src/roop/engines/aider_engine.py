"""Aider adapter. The harness still decides whether the edit passed."""

from __future__ import annotations

import os
import signal
import subprocess
from collections.abc import Callable
from pathlib import Path

from roop.adapters.ollama import DEFAULT_MODEL, DEFAULT_NUM_CTX
from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.budget import (
    MAX_SECONDS_PER_GENERATION,
    MAX_SECONDS_PER_MULTIFILE_GENERATION,
)
from roop.engines.usage import AttemptUsage, has_reported_cost, usage_from_openrouter, usage_from_text

AIDER_MODEL: str = f"ollama_chat/{DEFAULT_MODEL}"
_STUB: str = '"""Empty implementation."""\n'
_OLLAMA_BASE: str = "http://127.0.0.1:11434"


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
        "--no-stream",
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
        spend_snapshot: Callable[[], float | None] | None = None,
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
        self._spend_snapshot: Callable[[], float | None] | None = spend_snapshot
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
        )
        if self._extra_args:
            insert_at: int = command.index("--message")
            command[insert_at:insert_at] = list(self._extra_args)
        env: dict[str, str] = os.environ.copy()
        env["OLLAMA_API_BASE"] = _OLLAMA_BASE
        env.update(self._extra_env)
        spend_before: float | None = self._snapshot_spend()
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
            )
        except subprocess.TimeoutExpired as exc:
            raw_timeout: str = _output_text(exc.stdout, exc.stderr)
            return _generation(False, "timeout", _trim_output(raw_timeout), self._usage(raw_timeout, spend_before))
        except OSError as exc:
            return _generation(False, str(exc), "", AttemptUsage(model=self._model))
        raw: str = _output_text(completed.stdout or "", completed.stderr or "")
        usage: AttemptUsage = self._usage(raw, spend_before)
        if not _editable_files_changed(request, before):
            stdout: str = completed.stdout or ""
            stderr: str = completed.stderr or ""
            applied: bool = "Applied edit to " in stdout or "Applied edit to " in stderr
            detail: str = "unchanged" if applied else (stderr or stdout or "no editable file changed").strip()
            return _generation(False, detail[:300] or "no editable file changed", _trim_output(raw), usage)
        return _generation(True, "", _trim_output(raw), usage)

    def _usage(self, raw: str, spend_before: float | None = None) -> AttemptUsage:
        usage: AttemptUsage = usage_from_text(raw, model=self._model)
        if self._usage_lookup is not None and usage.generation_id and not usage.cost_usd:
            try:
                payload: dict[str, object] = self._usage_lookup(usage.generation_id)
            except Exception:
                payload = {}
            if payload:
                usage = usage_from_openrouter(self._model, payload)
        if spend_before is not None and not has_reported_cost(raw):
            spend_after: float | None = self._snapshot_spend()
            if spend_after is not None:
                delta: float = max(0.0, spend_after - spend_before)
                if delta:
                    usage = AttemptUsage(
                        model=usage.model,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        cached_tokens=usage.cached_tokens,
                        provider_cost_usd=delta,
                        cache_cost_usd=0.0,
                        cost_usd=delta,
                        generation_id=usage.generation_id,
                    )
        return usage

    def _snapshot_spend(self) -> float | None:
        if self._spend_snapshot is None:
            return None
        try:
            return self._spend_snapshot()
        except Exception:
            return None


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
    **_ignored: object,
) -> subprocess.CompletedProcess[str]:
    """Run a command with stdin closed. On timeout, kill its process group."""
    del stdin  # always closed; a caller cannot leave Aider waiting on a tty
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
    """Several whole files need longer than one small file. The cap is not a delay."""
    if len(request.editable_files) > 1:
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
