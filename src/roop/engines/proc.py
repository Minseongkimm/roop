"""Process helpers for running a coding-worker CLI, plus editable-file snapshots."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from roop.engines.base import EngineRequest

_STUB: str = '''"""Empty implementation."""\n'''


# An API worker that prints nothing (no banner line, no streamed token) this long is stalled.
DEFAULT_STALL_SECONDS: float = 120.0


class StalledProcess(subprocess.TimeoutExpired):
    """The process was killed because it stopped producing output (not the overall timeout)."""


class WatchStopped(Exception):
    """The ``watch`` callback asked to stop the process (for example the worker was looping)."""

    def __init__(self, stdout: str, stderr: str) -> None:
        super().__init__("stopped by watch")
        self.stdout: str = stdout
        self.stderr: str = stderr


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
    watch: Callable[[bytes], bool] | None = None,
    **_ignored: object,
) -> subprocess.CompletedProcess[str]:
    """Run a command with stdin closed. On timeout, kill its process group.

    With ``stall_timeout`` the process is also killed (``StalledProcess``) when it prints
    nothing to stdout or stderr for that many seconds. ``watch`` is polled with the stdout
    bytes so far; when it returns True the process group is killed (``WatchStopped``).
    """
    del stdin  # always closed; a caller cannot leave the worker waiting on a tty
    if ((stall_timeout and stall_timeout > 0) or watch is not None) and capture_output:
        return _run_watched(
            command, cwd=cwd, env=env, timeout=timeout, stall_timeout=stall_timeout or 0.0, check=check, watch=watch
        )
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
    watch: Callable[[bytes], bool] | None = None,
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
        if watch is not None and watch(bytes(buffers["out"])):
            _kill_process_group(proc.pid)
            proc.wait()
            out, err = collected()
            raise WatchStopped(out, err)
        if stall_timeout > 0 and now - last[0] >= stall_timeout:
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
    """Keep the head and the tail so the trailing output survives."""
    if len(text) <= limit:
        return text
    keep: int = max(1, limit // 2)
    return text[:keep] + "\n...\n" + text[-keep:]
