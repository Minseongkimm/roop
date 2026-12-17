"""Speed/quality summary lines: time taken and hidden-test failures side by side."""

from __future__ import annotations

import json
from pathlib import Path

from roop.engines.base import EngineGeneration, EngineRequest
from roop.eval.retry_eval import hidden_failures, run_retry_eval, speed_quality_lines
from roop.eval.suite import load_suite


class NoEdit:
    name = "local"

    def generate(self, request: EngineRequest) -> EngineGeneration:
        return EngineGeneration(format_ok=False, format_error="no edit")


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
        engine=NoEdit(),
        suite=load_suite(manifest),
        workspace=workspace,
        split="heldout",
    )
    summary = (workspace / "summary.txt").read_text(encoding="utf-8")
    row = json.loads((workspace / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["stop_reason"] == "attempt_cap" and row["attempts_used"] == 3
    tail = summary.rstrip().splitlines()[-4:]
    assert tail[0] == "speed/quality\ttime_s\thidden_fail"
    assert tail[1].startswith("one\t") and tail[1].endswith("\t1")
    assert tail[2] == "total" + tail[1][len("one") :]
    assert tail[3].startswith("avg/task\t") and tail[3].endswith("\t1.00")
