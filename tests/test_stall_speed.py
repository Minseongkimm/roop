"""Stall exit (same failure twice stops the task) and the speed/quality summary lines."""

from __future__ import annotations

import json
from pathlib import Path

from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.retry_loop import run_retry_loop
from roop.eval.retry_eval import hidden_failures, run_retry_eval, speed_quality_lines
from roop.eval.suite import load_suite

TEST_CMD = "python3 -m unittest discover -s tests -p test_add.py -v"
GOOD = "def add(a, b):\n    return a + b\n"
WRONG = "def add(a, b):\n    return a - b\n"
OTHER_WRONG = "def add(a, b):\n    return a * b\n"
BROKEN = "def add(a, b)\n    return a + b\n"
TEST_BODY = (
    "import sys, unittest\n"
    "sys.path.insert(0, 'src')\n"
    "from adder import add\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
)


class Scripted:
    def __init__(self, outputs: list[str | None], name: str = "local") -> None:
        self.outputs = list(outputs)
        self.prompts: list[str] = []
        self.name = name

    def generate(self, request: EngineRequest) -> EngineGeneration:
        self.prompts.append(request.prompt)
        body = self.outputs.pop(0) if self.outputs else WRONG
        if body is None:
            return EngineGeneration(format_ok=False, format_error="no edit")
        target = request.workdir / "src" / "adder.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
        return EngineGeneration(format_ok=True)


def _run(tmp_path: Path, engine: Scripted, **kwargs):  # type: ignore[no-untyped-def]
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_add.py").write_text(TEST_BODY)
    return run_retry_loop(
        engine,
        prompt="SPEC: create src/adder.py with add(a, b).",
        editable_files=("src/adder.py",),
        test_command=TEST_CMD,
        workdir=tmp_path,
        **kwargs,
    )


def test_same_failure_on_a_retry_stops_as_stalled(tmp_path: Path) -> None:
    engine = Scripted([WRONG, WRONG, GOOD])
    result = _run(tmp_path, engine, max_local_attempts=5)
    assert result.stop_reason == "stalled"
    assert result.attempts_used == 2 and not result.eventual
    assert len(engine.prompts) == 2  # the remaining attempts were not spent


def test_different_failures_keep_retrying_up_to_the_cap(tmp_path: Path) -> None:
    # OTHER_WRONG fails the same test as WRONG, so the sequence alternates kinds instead
    result = _run(tmp_path, Scripted([WRONG, BROKEN, None, WRONG]), max_local_attempts=4)
    assert result.stop_reason == "attempt_cap" and result.attempts_used == 4


def test_stall_ends_the_task_before_escalation(tmp_path: Path) -> None:
    api = Scripted([GOOD], name="api:test")
    result = _run(tmp_path, Scripted([WRONG, WRONG, WRONG]), escalation_engine=api)
    assert result.local_attempts == 2 and not result.escalated and api.prompts == []
    assert result.stop_reason == "stalled"


def test_escalation_still_runs_when_failures_differ(tmp_path: Path) -> None:
    api = Scripted([GOOD], name="api:test")
    result = _run(tmp_path, Scripted([WRONG, BROKEN, None]), escalation_engine=api)
    assert result.local_attempts == 3 and result.escalated and result.escalation_solved


def test_worker_prompts_are_unchanged_by_the_stall_check(tmp_path: Path) -> None:
    engine = Scripted([WRONG, OTHER_WRONG, GOOD])
    tmp_path = tmp_path / "a"
    tmp_path.mkdir()
    _run(tmp_path, engine)
    for prompt in engine.prompts:
        assert "stall" not in prompt.lower()


def _row(task_id: str, eventual: bool, seconds: float, attempts: list[dict]) -> dict:  # type: ignore[type-arg]
    return {
        "task_id": task_id,
        "eventual": eventual,
        "elapsed_seconds": seconds,
        "attempts": attempts,
    }


def test_hidden_failures_use_the_final_graded_state() -> None:
    assert hidden_failures(_row("ok", True, 1, [{"tests_passed": 3, "failing_tests": []}])) == 0
    failed = [
        {"tests_passed": 7, "failing_tests": ["a", "b"]},
        {"tests_passed": -1, "failing_tests": []},  # format failure: tests did not run
    ]
    assert hidden_failures(_row("bad", False, 1, failed)) == 2
    assert hidden_failures(_row("never", False, 1, [{"tests_passed": -1, "failing_tests": []}])) == 1


def test_speed_quality_lines_show_time_and_failures_side_by_side() -> None:
    rows = [
        _row("one", True, 10.0, []),
        _row("two", False, 30.0, [{"tests_passed": 1, "failing_tests": ["a", "b", "c"]}]),
    ]
    assert speed_quality_lines(rows) == [
        "speed/quality\ttime_s\thidden_fail",
        "one\t10.0\t0",
        "two\t30.0\t3",
        "total\t40.0\t3",
        "avg/task\t20.0\t1.50",
    ]
    assert speed_quality_lines([])[-1] == "avg/task\t-\t-"


def test_run_summary_includes_speed_quality(tmp_path: Path) -> None:
    manifest = tmp_path / "suite.json"
    manifest.write_text(
        json.dumps(
            {
                "name": "tiny",
                "tasks": [
                    {
                        "id": "one",
                        "title": "one",
                        "difficulty": "easy",
                        "split": "heldout",
                        "description": "edit",
                        "verify_command": "python3 -c \"raise SystemExit(1)\"",
                        "src_files": ["src/a.py"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    workspace = tmp_path / "run"
    run_retry_eval(
        engine=Scripted([None, None, None]),
        suite=load_suite(manifest),
        workspace=workspace,
        split="heldout",
    )
    summary = (workspace / "summary.txt").read_text(encoding="utf-8")
    row = json.loads((workspace / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["stop_reason"] == "stalled" and row["attempts_used"] == 2
    tail = summary.rstrip().splitlines()[-4:]
    assert tail[0] == "speed/quality\ttime_s\thidden_fail"
    assert tail[1].startswith("one\t") and tail[1].endswith("\t1")
    assert tail[2] == "total" + tail[1][len("one") :]
    assert tail[3].startswith("avg/task\t") and tail[3].endswith("\t1.00")
