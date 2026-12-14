"""Blind mode: the worker never sees golden tests; they exist only while grading."""

from __future__ import annotations

from pathlib import Path

import pytest

from roop.engines.base import EngineGeneration, EngineRequest
from roop.eval.retry_eval import run_retry_eval
from roop.eval.suite import load_suite

EVALS: Path = Path(__file__).resolve().parents[1] / "evals"


class SpyEngine:
    """Records what the worker could see, and writes a fixed edit each attempt."""

    name: str = "spy"

    def __init__(self, golden_name: str, reference_dir: Path | None) -> None:
        self.golden_name = golden_name
        self.reference_dir = reference_dir
        self.seen_tests: list[bool] = []
        self.seen_listing: list[list[str]] = []
        self.prompts: list[str] = []

    def generate(self, request: EngineRequest) -> EngineGeneration:
        tests_dir = request.workdir / "tests"
        present = tests_dir.is_dir() and any(tests_dir.rglob(self.golden_name))
        self.seen_tests.append(present)
        self.seen_listing.append(sorted(p.name for p in tests_dir.iterdir()) if tests_dir.is_dir() else [])
        self.prompts.append(request.prompt)
        if self.reference_dir is not None and len(self.seen_tests) >= 2:
            for path in sorted((self.reference_dir / "src").rglob("*.py")):
                target = request.workdir / "src" / path.relative_to(self.reference_dir / "src")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        else:
            target = request.workdir / request.editable_files[0]
            target.write_text("# broken\n", encoding="utf-8")
        return EngineGeneration(format_ok=True)


@pytest.mark.parametrize("suite_name", ["v3", "v4"])
def test_worker_never_sees_golden_tests_but_grading_does(tmp_path: Path, suite_name: str) -> None:
    suite = load_suite(EVALS / suite_name / "manifest.json")
    task = next(t for t in suite.tasks if t.id == "email-normalize") if suite_name == "v3" else suite.tasks[0]
    golden_name = Path(task.golden_test).name
    spy = SpyEngine(golden_name, EVALS / suite_name / "reference" / task.id)
    rows = run_retry_eval(
        engine=spy,
        suite=suite,
        workspace=tmp_path,
        split="heldout",
        task_ids=[task.id],
        max_local_attempts=2,
        verify=True,
    )
    # two attempts: the first fails, the retry passes -> grading did see the golden test
    assert len(spy.seen_tests) >= 2
    assert not any(spy.seen_tests)
    assert all(golden_name not in listing for listing in spy.seen_listing)
    assert rows[0]["eventual"] is True
    assert rows[0]["attempts_used"] == 2
    # nothing left behind afterwards
    assert not (tmp_path / task.id / "tests" / golden_name).exists()


@pytest.mark.parametrize("suite_name", ["v3", "v4"])
def test_retry_feedback_has_failure_output_but_not_test_source(tmp_path: Path, suite_name: str) -> None:
    suite = load_suite(EVALS / suite_name / "manifest.json")
    task = next(t for t in suite.tasks if t.id == "email-normalize") if suite_name == "v3" else suite.tasks[0]
    golden = (EVALS / suite_name / task.golden_test).read_text(encoding="utf-8")
    spy = SpyEngine(Path(task.golden_test).name, None)
    run_retry_eval(
        engine=spy,
        suite=suite,
        workspace=tmp_path,
        split="heldout",
        task_ids=[task.id],
        max_local_attempts=2,
        verify=True,
    )
    assert len(spy.prompts) == 2
    source_lines = [line.strip() for line in golden.splitlines() if line.strip().startswith("def test_")]
    assert source_lines
    for prompt in spy.prompts:
        for line in source_lines:
            assert line not in prompt


def test_blind_mode_can_be_turned_off(tmp_path: Path) -> None:
    suite = load_suite(EVALS / "v4" / "manifest.json")
    task = suite.tasks[0]
    spy = SpyEngine(Path(task.golden_test).name, None)
    run_retry_eval(
        engine=spy,
        suite=suite,
        workspace=tmp_path,
        split="heldout",
        task_ids=[task.id],
        max_local_attempts=1,
        verify=True,
        blind_tests=False,
    )
    assert spy.seen_tests == [True]
