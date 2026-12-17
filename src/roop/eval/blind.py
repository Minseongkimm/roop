"""Blind eval mode: golden tests are in the workdir only while the verifier grades.

The worker must not be able to read the hidden tests (or reference solutions). Between
grading runs the golden test files are deleted from the workdir (they are copied back from the suite only to grade).
"""

from __future__ import annotations

import functools
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from roop.eval.runner import install_golden_tests
from roop.eval.suite import EvalSuite


def golden_names(suite: EvalSuite, task_ids: list[str] | None = None) -> list[str]:
    names: list[str] = []
    for item in suite.tasks:
        if task_ids and item.id not in task_ids:
            continue
        if item.golden_test:
            names.append(Path(item.golden_test).name)
    return names


class BlindTests:
    """Move a task's golden tests out of ``workdir`` and put them back only to grade."""

    def __init__(self, *, workdir: Path, suite: EvalSuite, task_ids: list[str]) -> None:
        self.workdir: Path = workdir
        self.suite: EvalSuite = suite
        self.task_ids: list[str] = task_ids

    def _targets(self) -> list[Path]:
        return [self.workdir / "tests" / name for name in golden_names(self.suite, self.task_ids)]

    def hide(self) -> None:
        """Take the golden tests (and their bytecode) out of the workdir."""
        for target in self._targets():
            if target.is_file():
                target.unlink()
            cache: Path = target.parent / "__pycache__"
            if cache.is_dir():
                shutil.rmtree(cache, ignore_errors=True)

    def reveal(self) -> None:
        install_golden_tests(project_root=self.workdir, suite=self.suite, task_ids=self.task_ids)

    @contextmanager
    def revealed(self) -> Iterator[None]:
        self.reveal()
        try:
            yield
        finally:
            self.hide()

    def close(self) -> None:
        self.hide()


def guarded_grader(
    blind: BlindTests, grader: Callable[[Path, str], object] | None
) -> Callable[[Path, str], object]:
    from roop.engines.retry_loop import run_test_command

    inner = grader or run_test_command

    @functools.wraps(inner)
    def grade(workdir: Path, test_command: str) -> object:
        with blind.revealed():
            return inner(workdir, test_command)

    return grade
