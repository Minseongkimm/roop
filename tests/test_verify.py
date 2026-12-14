"""Worker checks after an edit. The model is mocked; commands are local."""

from __future__ import annotations

import json
import pytest
from pathlib import Path

from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.retry_loop import run_retry_loop
from roop.engines.routing import (
    DEFAULT_BASE_MODEL,
    DEFAULT_FALLBACK_MODEL,
    OPENROUTER_BASE_URL,
    ModelSpec,
    RouteConfig,
    split_attempts,
)
from roop.eval.night_summary import render_night_summary, write_night_summary
from roop.eval.retry_eval import run_retry_eval
from roop.eval.suite import load_suite
from roop.eval.verify import VerifyConfig, verify_edit


def test_defaults_are_openrouter_with_a_stronger_fallback() -> None:
    assert DEFAULT_BASE_MODEL == "qwen/qwen3-coder"
    assert DEFAULT_FALLBACK_MODEL == "moonshotai/kimi-k2.7-code"
    assert DEFAULT_FALLBACK_MODEL != DEFAULT_BASE_MODEL
    assert split_attempts(3, fallback=True, ollama_first=False) == (0, 2, 1)
    assert split_attempts(3, fallback=True, ollama_first=True) == (1, 1, 1)


def test_openrouter_route_requires_the_key_name_only(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config = RouteConfig(
        base=ModelSpec(DEFAULT_BASE_MODEL, base_url=OPENROUTER_BASE_URL, key_env="OPENROUTER_API_KEY"),
        fallback=ModelSpec(DEFAULT_FALLBACK_MODEL, base_url=OPENROUTER_BASE_URL, key_env="OPENROUTER_API_KEY"),
    )
    assert config.problem() == "env OPENROUTER_API_KEY is empty"


def test_build_failure_is_fed_into_the_next_attempt(tmp_path: Path) -> None:
    prompts: list[str] = []

    class Engine:
        name = "fake"

        def generate(self, request: EngineRequest) -> EngineGeneration:
            prompts.append(request.prompt)
            target = request.workdir / "src" / "a.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            if len(prompts) == 1:
                target.write_text("def (\n", encoding="utf-8")
            else:
                target.write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
            return EngineGeneration(format_ok=True, raw_output="edited")

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text(
        "import unittest\nfrom src.a import ok\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(ok(), 1)\n",
        encoding="utf-8",
    )
    result = run_retry_loop(
        Engine(),
        prompt="SPEC",
        editable_files=("src/a.py",),
        test_command="python3 -m unittest tests/test_ok.py",
        workdir=tmp_path,
        max_local_attempts=2,
        checks=VerifyConfig(build_command="python3 -m compileall -q src", typecheck_command=""),
    )
    assert result.attempts[0].kind == "build"
    assert "Fix the syntax and imports" in prompts[1]
    assert "SyntaxError" in prompts[1] or "Sorry" in prompts[1] or "compileall" in prompts[1].lower() or "Error" in prompts[1]
    assert result.attempts[1].passed


def test_scope_and_regression_are_separate_from_assertions(tmp_path: Path) -> None:
    outside = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={"src/a.py": b"a"},
        touched={"src/a.py": b"b", "notes.md": b"x"},
        config=VerifyConfig(allow_paths="src/**", max_changed_files=8, build_command=""),
        runner=_ok,
    )
    assert outside.kind == "scope"
    assert outside.regression is False
    too_many = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={},
        touched={f"src/{index}.py": b"x" for index in range(9)},
        config=VerifyConfig(allow_paths="src/**", max_changed_files=8, build_command=""),
        runner=_ok,
    )
    assert too_many.kind == "scope"
    assert "limit is 8" in too_many.output
    calls: list[str] = []

    def runner(command: str, workdir: Path) -> tuple[int, str]:
        calls.append(command)
        if command.startswith("python3 -m unittest tests/test_old"):
            return 1, "FAIL: test_old"
        if "hidden" in command:
            return 0, ""
        return 0, ""

    regressed = verify_edit(
        workdir=tmp_path,
        test_command="python3 -m unittest discover -s tests -p test_hidden.py -v",
        before={"tests/test_old.py": b"ok", "tests/test_hidden.py": b"h", "src/a.py": b"a"},
        touched={"tests/test_old.py": b"ok", "tests/test_hidden.py": b"h", "src/a.py": b"b"},
        config=VerifyConfig(allow_paths="src/**", build_command="", typecheck_command="python3 -m mypy src"),
        runner=runner,
    )
    assert calls[0].startswith("python3 -m mypy")
    assert regressed.kind == "scope"
    assert regressed.regression is True
    assert "test_old" in regressed.output


def test_import_failure_is_build_and_assertion_stays_assertion(tmp_path: Path) -> None:
    imported = verify_edit(
        workdir=tmp_path,
        test_command="hidden",
        before={"src/a.py": b"a"},
        touched={"src/a.py": b"b"},
        config=VerifyConfig(build_command="", typecheck_command=""),
        runner=lambda command, workdir: (1, "ModuleNotFoundError: No module named 'src'"),
    )
    assert imported.kind == "build"
    asserted = verify_edit(
        workdir=tmp_path,
        test_command="hidden",
        before={"src/a.py": b"a"},
        touched={"src/a.py": b"b"},
        config=VerifyConfig(build_command="", typecheck_command=""),
        runner=lambda command, workdir: (1, "AssertionError: 1 != 2"),
    )
    assert asserted.kind == "assertion"
    crashed = verify_edit(
        workdir=tmp_path,
        test_command="hidden",
        before={"src/a.py": b"a"},
        touched={"src/a.py": b"b"},
        config=VerifyConfig(build_command="", typecheck_command=""),
        runner=lambda command, workdir: (
            1,
            "ERROR: test_x (t.T)\n    AttributeError: 'Store' object has no attribute 'create_waitlist'\n",
        ),
    )
    assert crashed.kind == "exception"
    hung = verify_edit(
        workdir=tmp_path,
        test_command="hidden",
        before={"src/a.py": b"a"},
        touched={"src/a.py": b"b"},
        config=VerifyConfig(build_command="", typecheck_command=""),
        runner=lambda command, workdir: (1, "timeout"),
    )
    assert hung.kind == "timeout"



def test_results_record_regression_rate_and_intervention(tmp_path: Path) -> None:
    class Breaker:
        name = "fake"

        def generate(self, request: EngineRequest) -> EngineGeneration:
            target = request.workdir / "src" / "a.py"
            target.write_text("VALUE = 2\n", encoding="utf-8")
            return EngineGeneration(format_ok=True, raw_output="edited")

    manifest = tmp_path / "suite.json"
    manifest.write_text(
        json.dumps(
            {
                "name": "tiny",
                "tasks": [
                    {
                        "id": "one",
                        "title": "One",
                        "difficulty": "easy",
                        "split": "heldout",
                        "description": "edit",
                        "allow_paths": "src/**",
                        "verify_command": "python3 -m unittest discover -s tests -p test_hidden.py -v",
                        "protected_globs": ["tests/test_hidden.py"],
                        "src_files": ["src/a.py"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    workspace = tmp_path / "run"
    task = workspace / "one"
    # The eval creates the worktree, then we cannot pre-seed easily.
    # Drive the loop directly so the baseline contains the old test.
    task.mkdir(parents=True)
    (task / "src").mkdir()
    (task / "src" / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    (task / "tests").mkdir()
    (task / "tests" / "test_old.py").write_text(
        "import unittest\nfrom src.a import VALUE\nclass T(unittest.TestCase):\n    def test_old(self):\n        self.assertEqual(VALUE, 1)\n",
        encoding="utf-8",
    )
    (task / "tests" / "test_hidden.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n    def test_hidden(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    outcome = run_retry_loop(
        Breaker(),
        prompt="SPEC",
        editable_files=("src/a.py",),
        test_command="python3 -m unittest discover -s tests -p test_hidden.py -v",
        workdir=task,
        max_local_attempts=1,
        checks=VerifyConfig(build_command="python3 -m compileall -q src"),
    )
    assert outcome.attempts[0].kind == "scope"
    assert outcome.attempts[0].regression is True
    assert outcome.regression_rate == 1.0
    assert outcome.human_intervention is True
    rows = run_retry_eval(
        engine=Breaker(),
        suite=load_suite(manifest),
        workspace=tmp_path / "eval",
        verify=True,
        max_local_attempts=1,
    )
    # The installed tree has no pre-existing test, so this attempt is an assertion or build, not a crash.
    assert rows[0]["task_id"] == "one"
    assert "regression_rate" in rows[0]
    assert "human_intervention" in rows[0]


def test_generated_files_are_not_scope_violations(tmp_path: Path) -> None:
    ignored = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={"src/a.py": b"a"},
        touched={
            "src/a.py": b"b",
            "tests/__pycache__/test_a.cpython-313.pyc": b"cache",
            "src/__pycache__/a.cpython-313.pyc": b"cache",
            ".pytest_cache/v/cache/nodeids": b"ids",
            "src/mod.pyc": b"old",
        },
        config=VerifyConfig(allow_paths="src/**", max_changed_files=8, build_command=""),
        runner=_ok,
    )
    assert ignored.passed
    assert ignored.kind == ""
    counted = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={"src/a.py": b"a"},
        touched={
            "src/a.py": b"b",
            "notes.md": b"x",
            "tests/__pycache__/test_a.cpython-313.pyc": b"cache",
        },
        config=VerifyConfig(allow_paths="src/**", max_changed_files=8, build_command=""),
        runner=_ok,
    )
    assert counted.kind == "scope"
    assert "notes.md" in counted.output
    assert "__pycache__" not in counted.output


def test_generated_files_do_not_count_toward_the_file_limit(tmp_path: Path) -> None:
    touched = {f"src/{index}.py": b"x" for index in range(8)}
    touched["tests/__pycache__/test_a.cpython-313.pyc"] = b"cache"
    touched[".pytest_cache/v/cache/nodeids"] = b"ids"
    result = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={},
        touched=touched,
        config=VerifyConfig(allow_paths="src/**", max_changed_files=8, build_command=""),
        runner=_ok,
    )
    assert result.passed



def test_night_summary_difficulty_breakdown() -> None:
    text = render_night_summary(
        [
            {"difficulty": "easy", "first_pass": True, "eventual": True, "regression_rate": 0, "human_intervention": False, "cost_usd": 0.01, "elapsed_seconds": 10},
            {"difficulty": "easy", "first_pass": False, "eventual": True, "regression_rate": 0, "human_intervention": False, "cost_usd": 0.02, "elapsed_seconds": 20},
            {"difficulty": "medium", "first_pass": False, "eventual": False, "regression_rate": 0, "human_intervention": False, "cost_usd": 0.03, "elapsed_seconds": 30, "task_id": "mid-fail", "kinds": ["assertion"], "attempts": [{"passed": False, "kind": "assertion", "cause": "wrong", "failing_tests": ["test_mid"]}]},
            {"difficulty": "hard", "first_pass": False, "eventual": True, "regression_rate": 0, "human_intervention": False, "cost_usd": 0.04, "elapsed_seconds": 40},
            {"difficulty": "single", "first_pass": True, "eventual": True, "regression_rate": 0, "human_intervention": False, "cost_usd": 0.0, "elapsed_seconds": 5},
        ]
    )
    assert "By difficulty:" in text
    assert "easy first-pass 1/2 (50%) | eventual 2/2 (100%) | avg 15s | cost $0.0300" in text
    assert "medium first-pass 0/1 (0%) | eventual 0/1 (0%) | avg 30s | cost $0.0300" in text
    assert "hard first-pass 0/1 (0%) | eventual 1/1 (100%) | avg 40s | cost $0.0400" in text
    assert "single" not in text.split("By difficulty:")[1]


def test_night_summary_mentions_cost_per_success() -> None:
    text = render_night_summary(
        [
            {"first_pass": True, "eventual": True, "regression_rate": 0, "human_intervention": False, "cost_usd": 1.5, "elapsed_seconds": 10},
            {"first_pass": False, "eventual": False, "regression_rate": 1, "human_intervention": True, "cost_usd": 0.5, "elapsed_seconds": 30, "task_id": "broken", "kinds": ["assertion"], "attempts": [{"passed": False, "kind": "assertion", "cause": "wrong value", "failing_tests": ["test_add"]}]},
        ]
    )
    assert "first-pass 1/2 (50%)" in text
    assert "eventual 1/2 (50%)" in text
    assert "regressions 0.50 | interventions 1" in text
    assert "cost $2.0000 ($2.0000/success)" in text
    assert "time 40s" in text
    assert "- broken  assertion  wrong value (test_add)" in text


def test_morning_report_from_fixture_results(tmp_path: Path) -> None:
    fixture = Path(__file__).parent / "fixtures" / "night-results.jsonl"
    output = tmp_path / "overnight-summary.txt"
    written = write_night_summary(fixture, output)
    text = written.read_text(encoding="utf-8")
    assert written == output
    assert (tmp_path / "overnight-summary.md").read_text(encoding="utf-8") == text
    assert "first-pass 1/4 (25%)" in text
    assert "eventual 2/4 (50%)" in text
    assert "regressions 0.25 | interventions 1" in text
    assert "cost $0.0300" in text
    assert "time 3m 3s" in text
    assert "- category-crud  assertion  the code runs but returns a wrong value for some input (test_create_category)" in text
    assert "- place-order  scope  an edit went outside the allowed files" in text
    assert "item-validate" not in text.split("Failed:")[1]


def _ok(command: str, workdir: Path) -> tuple[int, str]:
    return 0, ""


def test_ruff_flags_undefined_name_in_changed_file_only(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("def f():\n    return missing_name\n", encoding="utf-8")
    (tmp_path / "src" / "old.py").write_text("x = other_missing\n", encoding="utf-8")
    flagged = verify_edit(
        workdir=tmp_path,
        test_command="true",
        before={"src/a.py": b"def f():\n    return 1\n", "src/old.py": b"x = other_missing\n"},
        touched={"src/a.py": b"def f():\n    return missing_name\n", "src/old.py": b"x = other_missing\n"},
        config=VerifyConfig(build_command="", typecheck_command=""),
        runner=_ok,
    )
    assert flagged.kind == "build"
    assert "F821" in flagged.output and "missing_name" in flagged.output
    assert "other_missing" not in flagged.output


def test_ruff_missing_is_skipped_with_warning(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import roop.verifier.report as report

    monkeypatch.setattr(report.importlib.util, "find_spec", lambda name: None)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("def f():\n    return missing_name\n", encoding="utf-8")
    with pytest.warns(UserWarning, match="ruff"):
        result = verify_edit(
            workdir=tmp_path,
            test_command="true",
            before={"src/a.py": b"a"},
            touched={"src/a.py": b"def f():\n    return missing_name\n"},
            config=VerifyConfig(build_command="", typecheck_command=""),
            runner=_ok,
        )
    assert result.passed
