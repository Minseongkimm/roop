"""Failure-aware retry loop: classify, change the prompt, escalate, keep tests locked."""

from __future__ import annotations

from pathlib import Path

from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.retry_loop import (
    EXCEPTION_CONTRACT,
    build_retry_prompt,
    classify_test_failure,
    expected_vs_actual,
    failing_tests,
    run_retry_loop,
)
from roop.engines.roop_engine import task_prompt
from roop.eval.retry_eval import summarize

TEST_CMD = "python3 -m unittest discover -s tests -p test_add.py -v"
GOOD = "def add(a, b):\n    return a + b\n"
WRONG = "def add(a, b):\n    return a - b\n"
TEST_BODY = (
    "import sys, unittest\n"
    "sys.path.insert(0, 'src')\n"
    "from adder import add\n"
    "class T(unittest.TestCase):\n"
    "    def test_add(self):\n"
    "        self.assertEqual(add(2, 3), 5)\n"
)


class ScriptedEngine:
    def __init__(self, outputs: list[str | None], name: str = "local") -> None:
        self.outputs = list(outputs)
        self.prompts: list[str] = []
        self.seen_files: list[str] = []
        self.name = name

    def generate(self, request: EngineRequest) -> EngineGeneration:
        self.prompts.append(request.prompt)
        target = request.workdir / "src" / "adder.py"
        self.seen_files.append(target.read_text() if target.exists() else "")
        body = self.outputs.pop(0) if self.outputs else WRONG
        if body is None:
            return EngineGeneration(format_ok=False, format_error="no edit")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
        return EngineGeneration(format_ok=True)


def _project(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_add.py").write_text(TEST_BODY)
    return tmp_path


def _run(tmp_path: Path, engine, **kwargs):  # type: ignore[no-untyped-def]
    return run_retry_loop(
        engine,
        prompt="SPEC: create src/adder.py with add(a, b).",
        editable_files=("src/adder.py",),
        test_command=TEST_CMD,
        workdir=_project(tmp_path),
        **kwargs,
    )


def test_classify_common_unittest_failures() -> None:
    assert classify_test_failure("  File x\nSyntaxError: invalid syntax") == "syntax"
    assert classify_test_failure("ModuleNotFoundError: No module named 'adder'") == "import"
    assert classify_test_failure("ImportError: cannot import name 'add'") == "import"
    assert classify_test_failure("FAIL: test_a (t.T)\nAssertionError: 1 != 5") == "assertion"
    assert classify_test_failure("FAIL: test_a (t.T)\nAssertionError: ValueError not raised") == "exception"
    assert classify_test_failure("ERROR: test_a (t.T)\nTraceback\nTypeError: bad operand") == "exception"
    assert classify_test_failure("", timed_out=True) == "timeout"
    indented = (
        "ERROR: test_cancel_promotes_fifo_and_skips_too_large (t.T)\n"
        "Traceback (most recent call last):\n"
        '  File "t.py", line 41, in test_cancel\n'
        '    service.join_waitlist(1, "ada@example.com", 3)\n'
        "AttributeError: 'Store' object has no attribute 'create_waitlist_entry'\n"
    )
    assert classify_test_failure(indented) == "exception"


def test_expected_vs_actual_is_front_of_retry_prompt() -> None:
    from roop.engines.retry_loop import AttemptRecord

    excerpt = (
        "======================================================================\n"
        "FAIL: test_total (t.T)\n"
        "----------------------------------------------------------------------\n"
        "Traceback (most recent call last):\n"
        '  File "t.py", line 10, in test_total\n'
        "    self.assertEqual(booking.total_cents, 1700)\n"
        "AssertionError: 1800 != 1700\n"
    )
    assert expected_vs_actual(excerpt) == "- 1800 != 1700"
    history = [
        AttemptRecord(
            index=0,
            engine="grok",
            temperature=0.0,
            passed=False,
            kind="assertion",
            failing_tests=("test_total",),
            changes="src/service.py: +4 -1",
            cause="the code runs but returns a wrong value for some input",
            excerpt=excerpt,
            locked_reverted=(),
            fresh_start=False,
            elapsed_seconds=1.0,
        )
    ]
    prompt = build_retry_prompt("SPEC", history, fresh_start=False)
    assert "Expected vs actual:" in prompt
    assert "- 1800 != 1700" in prompt
    assert prompt.index("Expected vs actual:") < prompt.index("Failing test output:")

    out = "FAIL: test_b (t.T.test_b)\nERROR: test_a (t.T.test_a)\n"
    assert failing_tests(out) == ("test_a", "test_b")


def test_first_pass_counts_once(tmp_path: Path) -> None:
    engine = ScriptedEngine([GOOD])
    result = _run(tmp_path, engine)
    assert result.first_pass and result.local_eventual and result.eventual
    assert result.attempts_used == 1
    assert engine.prompts[0].startswith("SPEC:")


def test_retry_prompt_has_spec_failure_and_log(tmp_path: Path) -> None:
    engine = ScriptedEngine([WRONG, GOOD])
    result = _run(tmp_path, engine)
    assert not result.first_pass
    assert result.local_eventual and result.eventual and not result.escalated
    assert result.attempts_used == 2
    assert result.kinds == ("assertion",)
    retry = engine.prompts[1]
    assert "SPEC: create src/adder.py" in retry
    assert "attempt 1" in retry and "failure=assertion" in retry and "test_add" in retry
    assert "5 != -1" in retry or "-1 != 5" in retry
    # repair mode: the previous attempt stays in the file
    assert engine.seen_files[1] == WRONG


def test_same_unrunnable_failure_twice_resets_and_asks_for_new_approach(tmp_path: Path) -> None:
    broken = "def add(a, b)\n    return a + b\n"  # syntax error: nothing ran, nothing to build on
    engine = ScriptedEngine([broken, broken, GOOD])
    result = _run(tmp_path, engine)
    # stall exit: the same failure twice ends the task before a third attempt
    assert result.attempts_used == 2 and not result.local_eventual
    assert result.stop_reason == "stalled"
    assert len(engine.prompts) == 2


def test_same_assertion_twice_keeps_the_code_and_points_at_the_test(tmp_path: Path) -> None:
    engine = ScriptedEngine([WRONG, WRONG, GOOD])
    result = _run(tmp_path, engine)
    # stall exit: the same assertion twice ends the task before a third attempt
    assert result.attempts_used == 2 and not result.local_eventual
    assert result.stop_reason == "stalled"
    assert len(engine.prompts) == 2


def test_three_local_failures_without_escalation(tmp_path: Path) -> None:
    result = _run(tmp_path, ScriptedEngine([WRONG, None, WRONG]))
    assert not result.eventual and not result.escalated
    assert result.local_attempts == 3
    assert "format" in result.kinds


def test_test_edits_are_reverted_and_cannot_pass(tmp_path: Path) -> None:
    class Cheater(ScriptedEngine):
        def generate(self, request: EngineRequest) -> EngineGeneration:
            (request.workdir / "tests" / "test_add.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_add(self):\n        pass\n"
            )
            return super().generate(request)

    result = _run(tmp_path, Cheater([WRONG]), max_local_attempts=1)
    assert not result.eventual
    assert result.attempts[0].locked_reverted == ("tests/test_add.py",)
    assert (tmp_path / "tests" / "test_add.py").read_text() == TEST_BODY


def test_escalation_after_local_budget(tmp_path: Path) -> None:
    api = ScriptedEngine([GOOD], name="api:test")
    broken = "def add(a, b)\n    return a + b\n"  # syntax error: a different failure, so no stall
    result = _run(tmp_path, ScriptedEngine([WRONG, None, broken]), escalation_engine=api)
    assert not result.first_pass and not result.local_eventual
    assert result.escalated and result.escalation_solved and result.eventual
    assert result.local_attempts == 3 and result.attempts_used == 4
    assert result.attempts[-1].engine == "api:test"
    assert "smaller model could not solve" in api.prompts[0]


def test_escalation_not_used_when_local_passes(tmp_path: Path) -> None:
    api = ScriptedEngine([GOOD], name="api:test")
    result = _run(tmp_path, ScriptedEngine([GOOD]), escalation_engine=api)
    assert not result.escalated and api.prompts == []


def test_summary_separates_local_and_api() -> None:
    rows = [
        {"first_pass": True, "local_eventual": True, "eventual": True, "local_attempts": 1},
        {"first_pass": False, "local_eventual": True, "eventual": True, "local_attempts": 2},
        {"first_pass": False, "local_eventual": False, "eventual": True, "escalated": True, "escalation_solved": True, "local_attempts": 3},
        {"first_pass": False, "local_eventual": False, "eventual": False, "escalated": True, "local_attempts": 3},
    ]
    line = summarize(rows)
    assert "first-pass 1/4 (25%)" in line
    assert "local eventual 2/4 (50%)" in line
    assert "eventual incl. API 3/4 (75%)" in line
    assert "escalated 2 solved 1" in line


def test_build_retry_prompt_first_attempt_is_plain_spec() -> None:
    assert build_retry_prompt("SPEC", [], fresh_start=False) == "SPEC"


def test_task_prompt_and_retry_prompt_state_the_exception_contract(tmp_path: Path) -> None:
    first = task_prompt("Implement add.", ("src/adder.py",), TEST_CMD)
    assert "bool is not an int" in first
    assert "Raise only the exception types named in the spec." in first
    assert EXCEPTION_CONTRACT in first
    engine = ScriptedEngine([WRONG, GOOD])
    _run(tmp_path, engine)
    assert EXCEPTION_CONTRACT in engine.prompts[1]
    assert "bool is not an int" in engine.prompts[1]


def test_identical_edit_is_not_format_and_replays_the_real_failure(tmp_path: Path) -> None:
    class Replay(ScriptedEngine):
        def generate(self, request: EngineRequest) -> EngineGeneration:
            self.prompts.append(request.prompt)
            target = request.workdir / "src" / "adder.py"
            self.seen_files.append(target.read_text() if target.exists() else "")
            body = self.outputs.pop(0) if self.outputs else WRONG
            if body == "SAME":
                return EngineGeneration(
                    format_ok=False,
                    format_error="unchanged",
                    raw_output="Applied edit to adder.py\n",
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body)
            return EngineGeneration(format_ok=True)

    engine = Replay([WRONG, "SAME", GOOD])
    result = _run(tmp_path, engine)
    assert result.kinds == ("assertion", "assertion")
    assert result.attempts[1].unchanged_edit
    assert "format" not in result.kinds
    # the unchanged edit replays the real failure, not the "unchanged" message
    replayed = result.attempts[1]
    assert "previous real test failure" in replayed.excerpt or "5 != -1" in replayed.excerpt or "-1 != 5" in replayed.excerpt
    assert "Detected dumb terminal" not in replayed.excerpt
    # the replay is the same failure again, so the stall exit ends the task before attempt 3
    assert result.stop_reason == "stalled" and not result.local_eventual


def test_format_feedback_strips_the_worker_banner(tmp_path: Path) -> None:
    class Banner(ScriptedEngine):
        def generate(self, request: EngineRequest) -> EngineGeneration:
            self.prompts.append(request.prompt)
            return EngineGeneration(
                format_ok=False,
                format_error=(
                    "Detected dumb terminal, disabling fancy input.\n"
                    "Model: ollama_chat/qwen2.5-coder:7b\n"
                    "no editable file changed"
                ),
            )

    result = _run(tmp_path, Banner([]), max_local_attempts=1)
    excerpt = result.attempts[0].excerpt
    assert result.kinds == ("format",)
    assert "Detected dumb terminal" not in excerpt
    assert "no editable file changed" in excerpt


def test_node_test_runner_output_is_parsed() -> None:
    from roop.engines.feedback import count_passed

    out = (
        "\u2714 a (0.3ms)\n\u2716 chat cache: preview (1.4ms)\n\u2139 tests 3\n\u2139 pass 2\n\u2139 fail 1\n"
        "\n\u2716 failing tests:\n\n\u2716 chat cache: preview (1.4ms)\n  AssertionError: x\n"
    )
    assert failing_tests(out) == ("chat cache: preview",)
    assert count_passed(out) == 2
