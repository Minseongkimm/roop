"""Targeted feedback, best-attempt retries, the diff-size guard, lessons, morning report."""

from __future__ import annotations

import json
from pathlib import Path

from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.feedback import count_passed, diff_line_count, targeted_feedback
from roop.engines.lessons import LessonStore
from roop.engines.retry_loop import run_retry_loop
from roop.eval.night_summary import render_night_summary, write_night_summary

CMD = "python3 -m unittest discover -s tests -p test_calc.py -v"
TEST_BODY = (
    "import sys, unittest\n"
    "sys.path.insert(0, 'src')\n"
    "from calc import add, sub\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
    "    def test_sub(self):\n"
    "        # spec: sub is 1-based inclusive\n"
    "        self.assertEqual(sub(5, 3), 3)\n"
)
BOTH_WRONG = "def add(a, b):\n    return a - b\n\ndef sub(a, b):\n    return 0\n"
ADD_OK = "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return 0\n"
GOOD = "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b + 1\n"
BIG_REWRITE = GOOD.replace("return a - b + 1", "x = 0\n" + "    x += 1\n" * 20 + "    return a - b + 1")


class Scripted:
    name = "scripted"

    def __init__(self, outputs: list[str]) -> None:
        self.outputs = list(outputs)
        self.prompts: list[str] = []
        self.seen: list[str] = []

    def generate(self, request: EngineRequest) -> EngineGeneration:
        target = request.workdir / "src" / "calc.py"
        self.prompts.append(request.prompt)
        self.seen.append(target.read_text() if target.exists() else "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.outputs.pop(0))
        return EngineGeneration(format_ok=True, input_tokens=10, cost_usd=0.01)


def _project(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests" / "test_calc.py").write_text(TEST_BODY)
    return tmp_path


def _run(tmp_path: Path, engine: Scripted, **kwargs):  # type: ignore[no-untyped-def]
    return run_retry_loop(
        engine,
        prompt="SPEC: calc.py with add and sub.",
        editable_files=("src/calc.py",),
        test_command=CMD,
        workdir=_project(tmp_path),
        **kwargs,
    )


def test_retry_prompt_has_failing_test_source_expected_values_and_functions(tmp_path: Path) -> None:
    engine = Scripted([ADD_OK, GOOD])
    result = _run(tmp_path, engine)
    assert result.local_eventual
    retry = engine.prompts[1]
    assert "Failing test test_sub" in retry
    # hidden-test source is no longer shown to the worker (retry feedback is sanitized)
    assert "spec: sub is 1-based inclusive" not in retry
    assert "self.assertEqual(sub(5, 3), 3)" not in retry
    assert "0 != 3" in retry  # expected vs actual from the traceback tail
    assert "Functions on the failing path: sub (src/calc.py)" in retry
    assert "Change only the function(s) involved" in retry
    assert result.attempts[0].tests_passed == 1


def test_targeted_feedback_is_empty_when_nothing_parses(tmp_path: Path) -> None:
    assert targeted_feedback("format: no edit", tmp_path, ("src/calc.py",)) == ""
    assert count_passed("Ran 4 tests in 0.1s\n\nOK") == 4


def test_retry_starts_from_the_best_attempt_not_the_last(tmp_path: Path) -> None:
    # attempt 1 passes 1 of 2, attempt 2 is worse (0 of 2), attempt 3 must see attempt 1's code
    engine = Scripted([ADD_OK, BOTH_WRONG, GOOD])
    result = _run(tmp_path, engine)
    assert result.local_eventual
    assert engine.seen[2] == ADD_OK
    assert result.attempts[2].from_best
    assert "attempt 1, the best so far (1 tests passing)" in engine.prompts[2]


def test_oversize_retry_is_discarded_and_redone_with_a_smaller_change(tmp_path: Path) -> None:
    engine = Scripted([ADD_OK, BIG_REWRITE, GOOD])
    result = _run(tmp_path, engine, max_diff_lines=6)
    assert result.local_eventual and result.attempts_used == 2
    assert engine.seen[2] == ADD_OK  # the rewrite was reverted before the redo
    assert "discarded as a rewrite" in engine.prompts[2]
    second = result.attempts[1]
    assert second.oversize_rejected > 6 and second.diff_lines <= 6
    assert round(second.cost_usd, 2) == 0.02  # both generations are billed


def test_still_oversize_after_redo_keeps_the_shorter_edit_and_runs_tests(tmp_path: Path) -> None:
    huge_a = ADD_OK.replace("return 0", "x = 0\n" + "    x += 1\n" * 30 + "    return 0")
    huge_b = ADD_OK.replace("return 0", "x = 0\n" + "    x += 1\n" * 20 + "    return 0")
    engine = Scripted([ADD_OK, huge_a, huge_b, GOOD])
    result = _run(tmp_path, engine, max_diff_lines=6)
    second = result.attempts[1]
    assert not second.passed and second.kind == "assertion"
    assert second.oversize_rejected > 6
    assert "0 != 3" in (second.detail + second.targeted + second.excerpt)
    # The shorter oversize edit was kept and tested; the next try starts from the best running tree.
    assert engine.seen[2] == ADD_OK  # redo starts from the same best tree after the first huge write is reverted
    # the kept oversize edit fails the same assertion as attempt 1, so the stall exit ends the task
    assert result.stop_reason == "stalled" and result.attempts_used == 2
    assert len(engine.seen) == 3


def test_guard_can_be_turned_off(tmp_path: Path) -> None:
    engine = Scripted([ADD_OK, BIG_REWRITE])
    result = _run(tmp_path, engine, max_diff_lines=0)
    assert result.local_eventual and result.attempts[1].oversize_rejected == 0


def test_diff_line_count_counts_added_and_removed() -> None:
    assert diff_line_count({"a.py": b"x\ny\n"}, {"a.py": b"x\nz\nw\n"}, ("a.py",)) == 3


def test_lessons_are_recorded_deduped_and_injected_next_time(tmp_path: Path) -> None:
    path = tmp_path / "lessons" / "lessons.jsonl"
    store = LessonStore(path)
    first = Scripted([ADD_OK, ADD_OK, GOOD])
    run1 = _run(tmp_path / "run1", first, lessons=store, task_id="calc-sub")
    # ADD_OK twice is the same assertion, so the stall exit ends run1 before the fix
    assert not run1.local_eventual and run1.stop_reason == "stalled"
    rows = {row["key"]: row for row in store.load()}
    failed = rows["calc-sub|failed|test_sub"]
    assert failed["seen"] == 2  # two failures of the same test, one row
    assert "0 != 3" in failed["lesson"] and "self.assertEqual(sub(5, 3), 3)" in failed["lesson"]
    assert len(rows) == 1

    fixed_run = Scripted([ADD_OK, GOOD])
    assert _run(tmp_path / "run1b", fixed_run, lessons=store, task_id="calc-sub").local_eventual
    fixed = {row["key"]: row for row in store.load()}["calc-sub|fixed|test_sub"]
    assert "fixed on attempt 2" in fixed["lesson"] and "+    return a - b + 1" in fixed["lesson"]

    second = Scripted([GOOD])
    _run(tmp_path / "run2", second, lessons=store, task_id="calc-sub")
    assert "Lessons from earlier runs" in second.prompts[0]
    assert "fixed on attempt 2" in second.prompts[0]  # the fix wins over the failure
    assert "failed (assertion)" not in second.prompts[0]


def test_lessons_prompt_is_capped_and_scoped_to_task_or_files(tmp_path: Path) -> None:
    store = LessonStore(tmp_path / "l.jsonl")
    for index in range(20):
        store.record_failure(
            task_id="t1", test=f"test_{index}", kind="assertion", files=("src/a.py",), cause="x" * 150
        )
    store.record_failure(task_id="other", test="test_o", kind="assertion", files=("src/b.py",), cause="no")
    text = store.relevant("t1", ("src/a.py",))
    assert text.count("\n- ") <= 4 and len(text) <= 1200
    assert "test_o" not in text
    assert "test_o" in store.relevant("t2", ("src/b.py",))  # shared file counts as relevant
    assert store.relevant("t3", ("src/zzz.py",)) == ""


def test_morning_report_lists_unsolved_with_cause_and_new_lessons(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    store = LessonStore(tmp_path / "lessons.jsonl")
    store.record_failure(task_id="audit-fields", test="test_x", kind="assertion", files=(), cause="1 != 2")
    row = {
        "task_id": "audit-fields",
        "eventual": False,
        "kinds": ["assertion"],
        "attempts": [
            {
                "passed": False,
                "failing_tests": ["test_x"],
                "cause": "wrong value",
                "detail": "AssertionError: 'price' unexpectedly found",
            }
        ],
    }
    (run / "results.jsonl").write_text(json.dumps(row) + "\n")
    (run / "run_state.json").write_text(
        json.dumps({"started_at": "2000-01-01T00:00:00+00:00", "lessons_path": str(store.path)})
    )
    text = write_night_summary(run / "results.jsonl", tmp_path / "out.txt").read_text()
    assert "- audit-fields  assertion  test_x: AssertionError: 'price' unexpectedly found" in text
    assert "Lessons added tonight (1):" in text
    assert "[failed] audit-fields: test_x failed (assertion): 1 != 2" in text
    assert "Lessons added" not in render_night_summary([row])


def test_run_overnight_script_defaults_to_qwen4_no_fallback_v3_and_lessons() -> None:
    text = Path("scripts/run-overnight.sh").read_text(encoding="utf-8")
    assert "--base-model qwen/qwen4-35b-a3b" in text
    assert "--suite evals/v3/manifest.json" in text
    assert "--no-fallback" in text
    assert "qwen/qwen3-coder" not in text
    assert "kimi" not in text
    # The script itself does not pass --no-lessons; only a caller can add it after "$@".
    command = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "--no-lessons" not in command


def test_eval_and_night_cli_keep_lessons_on_unless_disabled() -> None:
    from typer.testing import CliRunner

    from roop.cli import app

    runner = CliRunner()
    for args in (["eval", "retry", "--help"], ["eval", "overnight", "--help"], ["tick", "--help"], ["night", "--help"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
        assert "--no-lessons" in result.output
        assert "--lessons-path" in result.output


IMP_CMD = "python3 -m unittest discover -s tests -p test_imp.py -v"
IMP_TEST = (
    "import unittest\n"
    "from pathlib import Path\n"
    "from src.imp import load\n"
    "class T(unittest.TestCase):\n"
    "    def test_load(self):\n"
    "        path = Path('data.csv')\n"
    "        path.write_text('id,name\\n1,ada\\n2,skip\\n', encoding='utf-8')\n"
    "        result = load(path)\n"
    "        self.assertEqual(result['ok'], 2)\n"
)
IMP_BAD = (
    "def load(path):\n"
    "    return {'ok': 0, 'errors': [{'line': 2, 'reason': 'skip flag'}]}\n"
)
IMP_GOOD = "def load(path):\n    return {'ok': 2, 'errors': []}\n"
IMP_HUGE = "def load(path):\n    x = 0\n" + "    x += 1\n" * 40 + "    return {'ok': 2, 'errors': []}\n"


class FileScripted:
    name = "scripted"

    def __init__(self, relative: str, outputs: list[str]) -> None:
        self.relative = relative
        self.outputs = list(outputs)
        self.prompts: list[str] = []
        self.seen: list[str] = []

    def generate(self, request: EngineRequest) -> EngineGeneration:
        target = request.workdir / self.relative
        self.prompts.append(request.prompt)
        self.seen.append(target.read_text() if target.exists() else "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.outputs.pop(0))
        return EngineGeneration(format_ok=True, input_tokens=10, cost_usd=0.01)


def _imp(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "__init__.py").write_text("")
    (tmp_path / "tests" / "test_imp.py").write_text(IMP_TEST)
    return tmp_path


def test_assertion_feedback_includes_actual_result_and_input_file(tmp_path: Path) -> None:
    engine = FileScripted("src/imp.py", [IMP_BAD, IMP_GOOD])
    result = run_retry_loop(
        engine,
        prompt="SPEC: load a csv and count ok rows.",
        editable_files=("src/imp.py",),
        test_command=IMP_CMD,
        workdir=_imp(tmp_path),
    )
    assert result.local_eventual
    retry = engine.prompts[1]
    assert "skip flag" in retry  # the actual errors list, not just 0 != 2
    assert "'ok': 0" in retry or '"ok": 0' in retry
    assert "data.csv" in retry
    assert "1,ada" in retry and "2,skip" in retry


def test_oversize_retry_is_rejected_even_without_a_running_best(tmp_path: Path) -> None:
    # First attempt does not import, so there is no "best running" tree to protect.
    missing = "def other():\n    return 1\n"
    engine = FileScripted("src/imp.py", [missing, IMP_HUGE, IMP_GOOD])
    result = run_retry_loop(
        engine,
        prompt="SPEC: load a csv.",
        editable_files=("src/imp.py",),
        test_command=IMP_CMD,
        workdir=_imp(tmp_path),
        max_diff_lines=6,
    )
    assert result.local_eventual and result.attempts_used == 2
    assert "discarded as a rewrite" in engine.prompts[2]
    assert result.attempts[1].oversize_rejected > 6
    assert engine.seen[2] == missing  # huge rewrite was reverted before the redo


def test_new_file_over_the_line_cap_is_redone(tmp_path: Path) -> None:
    engine = FileScripted("src/imp.py", [IMP_HUGE, IMP_GOOD])
    result = run_retry_loop(
        engine,
        prompt="SPEC: load a csv.",
        editable_files=("src/imp.py",),
        test_command=IMP_CMD,
        workdir=_imp(tmp_path),
        max_new_file_lines=20,
        max_diff_lines=0,
    )
    assert result.local_eventual and result.attempts_used == 1
    assert "new-file limit" in engine.prompts[1]
    assert result.attempts[0].oversize_rejected > 0
    assert (tmp_path / "src" / "imp.py").read_text() == IMP_GOOD


def test_retry_does_not_prefer_a_tree_that_dropped_the_entrypoint(tmp_path: Path) -> None:
    missing = "def other():\n    return 1\n"
    engine = FileScripted("src/imp.py", [IMP_BAD, missing, IMP_GOOD])
    result = run_retry_loop(
        engine,
        prompt="SPEC: load a csv.",
        editable_files=("src/imp.py",),
        test_command=IMP_CMD,
        workdir=_imp(tmp_path),
        max_diff_lines=0,
        max_new_file_lines=0,
    )
    assert engine.seen[2] == IMP_BAD  # not the file that dropped load()
    assert result.local_eventual and (tmp_path / "src" / "imp.py").read_text() == IMP_GOOD

