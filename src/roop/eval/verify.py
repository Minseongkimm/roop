"""Deterministic checks after an edit. No model calls."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from roop.engines.retry_loop import TestRun, classify_test_failure
from roop.harness.fs_guard import match_allow_path, split_allow_paths
from roop.verifier.report import lint_changed

MAX_CHANGED_FILES: int = 8
DEFAULT_BUILD: str = "python3 -m compileall -q src"
CommandRunner = Callable[[str, Path], tuple[int, str]]


@dataclass(frozen=True, slots=True)
class VerifyConfig:
    allow_paths: str = "src/**"
    max_changed_files: int = MAX_CHANGED_FILES
    build_command: str = DEFAULT_BUILD
    typecheck_command: str = ""
    protected_globs: tuple[str, ...] = ()
    regression_command: str = ""
    # Blind mode: called around grading so hidden tests exist only while they run.
    reveal: Callable[[], None] | None = None
    hide: Callable[[], None] | None = None


def verify_edit(
    *,
    workdir: Path,
    test_command: str,
    before: dict[str, bytes],
    touched: dict[str, bytes],
    config: VerifyConfig,
    runner: CommandRunner | None = None,
) -> TestRun:
    """Build, typecheck, hidden tests, then existing tests. Scope is checked first."""
    if config.reveal is None:
        return _verify_edit(
            workdir=workdir, test_command=test_command, before=before, touched=touched, config=config, runner=runner
        )
    config.reveal()
    try:
        return _verify_edit(
            workdir=workdir, test_command=test_command, before=before, touched=touched, config=config, runner=runner
        )
    finally:
        if config.hide is not None:
            config.hide()


def _verify_edit(
    *,
    workdir: Path,
    test_command: str,
    before: dict[str, bytes],
    touched: dict[str, bytes],
    config: VerifyConfig,
    runner: CommandRunner | None = None,
) -> TestRun:
    run: CommandRunner = runner or _run_command
    changed: list[str] = _changed_paths(before, touched)
    scope: str = _scope_problem(changed, config)
    protected: bool = _protected_changed(changed, config.protected_globs)
    if scope or protected:
        detail: str = scope or "protected file changed"
        if protected and scope:
            detail = f"{scope}; protected file changed"
        return TestRun(passed=False, output=detail, kind="scope", regression=protected)
    build: TestRun | None = _command_failure(config.build_command, workdir, run, "build failed")
    if build is not None:
        return build
    lint: str = lint_changed(workdir, changed)
    if lint:
        return TestRun(passed=False, output=f"lint failed (ruff):\n{lint}", kind="build")
    typed: TestRun | None = _command_failure(config.typecheck_command, workdir, run, "typecheck failed")
    if typed is not None:
        return typed
    hidden_code, hidden_out = run(test_command, workdir)
    regression_command: str = config.regression_command or _existing_tests(before, test_command)
    regression_failed: bool = False
    regression_out: str = ""
    if regression_command:
        regression_code, regression_out = run(regression_command, workdir)
        regression_failed = regression_code != 0
    if hidden_code != 0:
        timed_out = (hidden_out or "").strip().lower() == "timeout"
        kind: str = classify_test_failure(hidden_out, timed_out=timed_out)
        if kind in {"import", "syntax"} or _is_build_failure(hidden_out):
            kind = "build"
        text: str = hidden_out
        if regression_failed:
            text = f"{hidden_out}\n\nRegression:\n{regression_out}".strip()
        return TestRun(passed=False, output=text, kind=kind, timed_out=timed_out, regression=regression_failed)
    if regression_failed:
        return TestRun(passed=False, output=regression_out or "existing tests failed", kind="scope", regression=True)
    return TestRun(passed=True, output="")


def _command_failure(command: str, workdir: Path, run: CommandRunner, label: str) -> TestRun | None:
    if not command.strip():
        return None
    code, output = run(command, workdir)
    if code == 0:
        return None
    return TestRun(passed=False, output=output or label, kind="build")


def _changed_paths(before: dict[str, bytes], after: dict[str, bytes]) -> list[str]:
    changed: list[str] = []
    for relative in sorted(set(before) | set(after)):
        if is_generated_path(relative):
            continue
        if before.get(relative) != after.get(relative):
            changed.append(relative)
    return changed


_GENERATED_PARTS: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
        ".coverage",
    }
)
_GENERATED_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo", ".pyd"})


def is_generated_path(relative: str) -> bool:
    """Bytecode and tool caches are not scope violations."""
    path: Path = Path(relative)
    if path.suffix in _GENERATED_SUFFIXES:
        return True
    return any(part in _GENERATED_PARTS or part.endswith(".egg-info") for part in path.parts)


def _scope_problem(changed: list[str], config: VerifyConfig) -> str:
    if len(changed) > config.max_changed_files:
        return f"changed {len(changed)} files, limit is {config.max_changed_files}"
    patterns: list[str] = split_allow_paths(config.allow_paths) or ["src/**"]
    outside: list[str] = [path for path in changed if not any(match_allow_path(path, pattern) for pattern in patterns)]
    if outside:
        return "path outside allow_paths: " + ", ".join(outside)
    return ""


def _protected_changed(changed: list[str], protected: tuple[str, ...]) -> bool:
    return any(any(match_allow_path(path, pattern) for pattern in protected) for path in changed)


def _existing_tests(before: dict[str, bytes], test_command: str) -> str:
    hidden: str = _hidden_test_name(test_command)
    files: list[str] = [
        path
        for path in sorted(before)
        if path.startswith("tests/test_") and path.endswith(".py") and Path(path).name != hidden
    ]
    if not files:
        return ""
    return "python3 -m unittest " + " ".join(files)


def _hidden_test_name(test_command: str) -> str:
    parts: list[str] = test_command.split()
    if "-p" in parts:
        index: int = parts.index("-p")
        if index + 1 < len(parts):
            return Path(parts[index + 1]).name
    return ""


def _is_build_failure(output: str) -> bool:
    text: str = output or ""
    return any(
        token in text
        for token in ("SyntaxError", "IndentationError", "ModuleNotFoundError", "ImportError", "cannot import name")
    )


def _run_command(command: str, workdir: Path) -> tuple[int, str]:
    try:
        completed: subprocess.CompletedProcess[str] = subprocess.run(
            command,
            cwd=workdir,
            shell=True,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return 1, "timeout"
    return completed.returncode, f"{completed.stderr}\n{completed.stdout}".strip()
