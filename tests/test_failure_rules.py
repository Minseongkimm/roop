"""Global failure rules: classifier, promotion, checklist, stall watchdog, seeding, morning report."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from roop.engines.aider_engine import AiderEngine, StalledProcess, run_process_group
from roop.engines.base import EngineGeneration, EngineRequest
from roop.engines.checklist import checklist_block, extract_checklist
from roop.engines.patterns import (
    BOUNDARY,
    CONVENTION,
    CRASH,
    EXCEPTION,
    EXPORT,
    HANG,
    OTHER,
    OVERSIZE,
    STALL,
    STATE,
    FailureEvidence,
    PatternHit,
    classify_attempt,
    classify_failure,
)
from roop.engines.retry_loop import run_retry_loop
from roop.engines.rules import RuleStore, seed_from_lessons
from roop.eval.night_summary import render_night_summary

TEST_CMD = "python3 -m unittest discover -s tests -p test_add.py -v"
GOOD = "def add(a, b):\n    return a + b\n"
WRONG = "def add(a, b):\n    return a - b\n"


# --------------------------------------------------------------------------- classifier


@pytest.mark.parametrize(
    ("evidence", "pattern"),
    [
        (FailureEvidence(kind="assertion", test="test_limit_then_deny_exactly_at_the_boundary", detail="AssertionError: True is not false"), BOUNDARY),
        (FailureEvidence(kind="assertion", test="test_x", detail="AssertionError: True is not false"), BOUNDARY),
        (FailureEvidence(kind="assertion", test="test_total_rounding", detail="AssertionError: 1000 != 999"), CONVENTION),
        (FailureEvidence(kind="assertion", test="test_lines", detail="AssertionError: 5 != 4"), CONVENTION),
        (FailureEvidence(kind="assertion", test="test_x", detail="AssertionError: 0.3 != 0.30000000000000004 within 7 places"), CONVENTION),
        (FailureEvidence(kind="assertion", test="test_threads_never_exceed_the_limit", detail="AssertionError: 800 != 50"), STATE),
        (FailureEvidence(kind="import", detail="ImportError: cannot import name 'f' from 'src.m'"), EXPORT),
        (FailureEvidence(kind="build", detail="ModuleNotFoundError: No module named 'src.tax'"), EXPORT),
        (FailureEvidence(kind="exception", detail="AssertionError: ValueError not raised"), EXCEPTION),
        (FailureEvidence(kind="exception", detail="TypeError: not a str"), EXCEPTION),
        (FailureEvidence(kind="exception", detail="AttributeError: 'NoneType' object has no attribute 'status'"), CRASH),
        (FailureEvidence(kind="timeout", input_tokens=0, output_tokens=0, files_changed=False), STALL),
        (FailureEvidence(kind="timeout", input_tokens=900, output_tokens=300), HANG),
        (FailureEvidence(kind="assertion", test="test_retry_after", detail="AssertionError: 0.0 != 6.0"), OTHER),
        (FailureEvidence(kind="format", detail="no editable file changed"), OTHER),
    ],
)
def test_classifier_maps_evidence_to_a_general_pattern(evidence: FailureEvidence, pattern: str) -> None:
    assert classify_failure(evidence).pattern == pattern


def test_unknown_failures_keep_the_raw_cause() -> None:
    hit = classify_failure(FailureEvidence(kind="assertion", test="test_retry_after", detail="AssertionError: 0.0 != 6.0"))
    assert hit.pattern == OTHER
    assert "0.0 != 6.0" in hit.evidence


def test_attempt_level_classification_adds_oversize_and_dedupes() -> None:
    hits = classify_attempt(
        kind="assertion",
        blocks={
            "test_a_boundary": ("AssertionError: 1 != 2", "", ""),
            "test_b_edge": ("AssertionError: 1 != 3", "", ""),
        },
        oversize_rejected=300,
    )
    assert [hit.pattern for hit in hits] == [BOUNDARY, OVERSIZE]


def test_watchdog_stall_is_classified_as_infra() -> None:
    hits = classify_attempt(kind="timeout", stalled=True, files_changed=False)
    assert [hit.pattern for hit in hits] == [STALL]


# --------------------------------------------------------------------------- store: promotion


def _hit(pattern: str = BOUNDARY) -> PatternHit:
    return PatternHit(pattern, "evidence", "test_x")


def test_pattern_is_promoted_after_two_distinct_task_runs(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=2)
    first = store.record(_hit(), task_id="a", run_id="r1")
    assert first.is_new and not first.promoted_now
    assert store.active() == []
    again = store.record(_hit(), task_id="a", run_id="r1")  # same task and run: not a new signal
    assert not again.promoted_now and store.load()[0]["count"] == 1
    second = store.record(_hit(), task_id="b", run_id="r1")
    assert second.promoted_now
    active = store.active()
    assert [row["pattern"] for row in active] == [BOUNDARY]
    assert "equality boundaries" in str(active[0]["instruction"])
    assert store.load()[0]["tasks"] == ["a", "b"]


def test_threshold_is_configurable_and_reconcile_applies_it(tmp_path: Path) -> None:
    path = tmp_path / "rules.jsonl"
    RuleStore(path, min_occurrences=5).record(_hit(), task_id="a", run_id="1")
    RuleStore(path, min_occurrences=5).record(_hit(), task_id="b", run_id="1")
    assert RuleStore(path, min_occurrences=5).active() == []
    assert RuleStore(path, min_occurrences=1).reconcile() == [BOUNDARY]
    assert len(RuleStore(path).active()) == 1


def test_infra_and_unknown_patterns_never_become_rules(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=1)
    store.record(PatternHit(STALL, "silent"), task_id="a", run_id="1")
    store.record(PatternHit(OTHER, "raw cause"), task_id="a", run_id="1")
    assert store.active() == []
    rows = {row["pattern"]: row for row in store.load()}
    assert rows[STALL]["infra"] is True
    assert rows[OTHER]["examples"][0]["evidence"] == "raw cause"


def test_prompt_block_is_capped_and_lists_its_patterns(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=1)
    for pattern in (BOUNDARY, CONVENTION, EXPORT, EXCEPTION, CRASH, STATE):
        store.record(_hit(pattern), task_id="a", run_id="1")
    text, used = store.prompt_block(limit=3)
    assert len(used) == 3 and text.count("\n- ") == 3
    small, small_used = store.prompt_block(max_chars=300)
    assert len(small) < 700 and len(small_used) < 6
    assert RuleStore(tmp_path / "none.jsonl").prompt_block() == ("", ())


def test_outcome_records_when_a_rule_helped(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=1)
    store.record(_hit(), task_id="a", run_id="1")
    store.record_outcome((BOUNDARY,), passed=True, first_try=True)
    store.record_outcome((BOUNDARY,), passed=False, first_try=False)
    row = store.load()[0]
    assert (row["applied"], row["helped"], row["first_try_helped"]) == (2, 1, 1)


# --------------------------------------------------------------------------- checklist


SPEC = (
    "The project is a tiny Python package under src/. Implement only the source files listed below.\n"
    "Implement class Limiter(limit, window) in src/limiter.py. A call at time t counts until now >= t + window "
    "(so exactly at t + window it no longer counts). Index lines 1-based. Round half up to whole cents. "
    "Skip entries that are unchanged. window must be an int >= 1, otherwise raise ValueError. "
    "Returns the greeting.\n\nEditable files, create or edit every one of these and no others:\n- src/limiter.py\n"
    "Test command, read-only: x\nDo not create or modify tests. Only touch these."
)


def test_checklist_extracts_boundary_phrases_and_skips_boilerplate() -> None:
    items = extract_checklist(SPEC)
    joined = "\n".join(items)
    assert any(item.startswith("[exactly]") and "exactly at t + window" in item for item in items)
    assert "[indexing]" in joined and "[rounding]" in joined and "[skip]" in joined and "[limit]" in joined
    assert "source files listed" not in joined  # boilerplate sentence
    assert "Do not create" not in joined and "Only touch these" not in joined  # editable-files footer is cut
    assert "Returns the greeting" not in joined
    assert len(items) <= 8 and all(len(item) <= 160 for item in items)


def test_checklist_is_deterministic_and_empty_without_cues() -> None:
    assert checklist_block(SPEC) == checklist_block(SPEC)
    assert checklist_block("Return the greeting.") == ""
    assert checklist_block(SPEC).startswith("Edge-case checklist")


# --------------------------------------------------------------------------- watchdog


def test_watchdog_kills_a_silent_process_and_keeps_its_output() -> None:
    code = "import time; print('banner', flush=True); time.sleep(30)"
    started = time.monotonic()
    with pytest.raises(StalledProcess) as caught:
        run_process_group([sys.executable, "-c", code], timeout=60, stall_timeout=1.0)
    assert time.monotonic() - started < 10
    assert "banner" in caught.value.stdout


def test_watchdog_leaves_a_chatty_process_alone() -> None:
    code = "import time\nfor i in range(8):\n    print('tok', end='', flush=True)\n    time.sleep(0.3)\n"
    done = run_process_group([sys.executable, "-c", code], timeout=60, stall_timeout=1.0)
    assert done.returncode == 0 and done.stdout == "tok" * 8


def test_overall_timeout_still_raises_plain_timeout() -> None:
    code = "import time\nwhile True:\n    print('x', flush=True)\n    time.sleep(0.1)\n"
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        run_process_group([sys.executable, "-c", code], timeout=1.0, stall_timeout=30.0)
    assert not isinstance(caught.value, StalledProcess)


def test_engine_reports_a_stall_as_infra_and_restores_files(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    target = tmp_path / "src" / "a.py"
    target.write_text("original\n")

    def runner(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["stall_timeout"] == 7.0
        target.write_text("half written\n")
        raise StalledProcess(command, 7.0, output="banner", stderr="")

    engine = AiderEngine(binary="aider", model="openai/m", num_ctx=None, runner=runner, stall_seconds=7.0)
    made = engine.generate(EngineRequest(prompt="p", editable_files=("src/a.py",), test_command="true", workdir=tmp_path))
    assert made.infra_event == STALL and not made.format_ok and made.format_error == "timeout"
    assert target.read_text() == "original\n"


def test_stall_watchdog_defaults_on_for_api_engines_only() -> None:
    api = AiderEngine(binary="aider", model="openai/m", num_ctx=None, extra_env={"OPENAI_API_BASE": "http://x"})
    local = AiderEngine(binary="aider")
    assert api._stall_seconds == 120.0 and local._stall_seconds == 0.0


# --------------------------------------------------------------------------- retry loop (mock engine)


class StallingEngine:
    """Stalls ``stalls`` times, then writes the scripted bodies."""

    name = "fake"

    def __init__(self, stalls: int, bodies: list[str]) -> None:
        self.stalls = stalls
        self.bodies = list(bodies)
        self.prompts: list[str] = []
        self.calls = 0

    def generate(self, request: EngineRequest) -> EngineGeneration:
        self.calls += 1
        self.prompts.append(request.prompt)
        if self.stalls > 0:
            self.stalls -= 1
            return EngineGeneration(format_ok=False, format_error="timeout", infra_event=STALL)
        target = request.workdir / "src" / "adder.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.bodies.pop(0) if self.bodies else WRONG)
        return EngineGeneration(format_ok=True, input_tokens=10, output_tokens=5)


def _project(tmp_path: Path, test_name: str = "test_add") -> Path:
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_add.py").write_text(
        "import sys, unittest\nsys.path.insert(0, 'src')\nfrom adder import add\n"
        f"class T(unittest.TestCase):\n    def {test_name}(self):\n        self.assertEqual(add(2, 3), 5)\n"
    )
    return tmp_path


def _loop(tmp_path: Path, engine, **kwargs):  # type: ignore[no-untyped-def]
    return run_retry_loop(
        engine,
        prompt="SPEC: add(a, b). It must return exactly the sum; window must be at least 1.",
        editable_files=("src/adder.py",),
        test_command=TEST_CMD,
        workdir=_project(tmp_path, kwargs.pop("test_name", "test_add")),
        task_id=kwargs.pop("task_id", "t1"),
        **kwargs,
    )


def test_one_stall_is_retried_without_counting_as_an_attempt(tmp_path: Path) -> None:
    rules = RuleStore(tmp_path / "rules.jsonl")
    lessons_path = tmp_path / "lessons.jsonl"
    from roop.engines.lessons import LessonStore

    engine = StallingEngine(stalls=1, bodies=[GOOD])
    result = _loop(tmp_path / "w", engine, rules=rules, lessons=LessonStore(lessons_path))
    assert result.first_pass and result.attempts_used == 1 and result.local_attempts == 1
    assert engine.calls == 2
    assert result.attempts[0].stall_retries == 1 and result.attempts[0].patterns == ()
    rows = {row["pattern"]: row for row in rules.load()}
    assert rows[STALL]["infra"] is True and rows[STALL]["count"] == 1
    assert not lessons_path.exists()  # an infra event is never a code lesson


def test_a_second_stall_is_a_timeout_attempt_but_still_not_a_lesson(tmp_path: Path) -> None:
    from roop.engines.lessons import LessonStore

    rules = RuleStore(tmp_path / "rules.jsonl")
    lessons = LessonStore(tmp_path / "lessons.jsonl")
    engine = StallingEngine(stalls=2, bodies=[GOOD])
    result = _loop(tmp_path / "w", engine, rules=rules, lessons=lessons, max_local_attempts=2)
    assert engine.calls == 3  # stall, stalled retry, then the next attempt
    assert result.attempts[0].kind == "timeout" and result.attempts[0].patterns == (STALL,)
    assert result.eventual and result.attempts_used == 2
    assert lessons.load() == []
    assert [row["pattern"] for row in rules.load() if row["pattern"] != STALL] == []


def test_no_stall_retry_when_disabled(tmp_path: Path) -> None:
    engine = StallingEngine(stalls=1, bodies=[GOOD])
    result = _loop(tmp_path / "w", engine, stall_retries=0, max_local_attempts=2)
    assert engine.calls == 2 and result.attempts[0].kind == "timeout" and result.attempts_used == 2


def test_failures_are_counted_and_promoted_rules_reach_the_next_first_prompt(tmp_path: Path) -> None:
    rules = RuleStore(tmp_path / "rules.jsonl", min_occurrences=2)
    # Two different tasks fail on a boundary-named test: the second one promotes the rule.
    for index, task in enumerate(("task-a", "task-b")):
        engine = StallingEngine(stalls=0, bodies=[WRONG, GOOD])
        result = _loop(
            tmp_path / task,
            engine,
            rules=rules,
            task_id=task,
            test_name="test_exactly_at_the_limit",
            run_id="night-1",
            max_local_attempts=2,
        )
        assert result.attempts[0].patterns == (BOUNDARY,)
        assert "Rules learned" not in engine.prompts[0] or index == 1
    assert [row["pattern"] for row in rules.active()] == [BOUNDARY]

    third = StallingEngine(stalls=0, bodies=[GOOD])
    result = _loop(tmp_path / "task-c", third, rules=rules, task_id="task-c", edge_checklist=True)
    first_prompt = third.prompts[0]
    assert "Rules learned from earlier failures on other tasks" in first_prompt
    assert "equality boundaries" in first_prompt
    assert "Edge-case checklist" in first_prompt and "[exactly]" in first_prompt
    assert first_prompt.index("Edge-case checklist") < first_prompt.index("Rules learned")
    assert result.first_pass
    row = rules.load()[0]
    assert row["applied"] == 1 and row["helped"] == 1 and row["first_try_helped"] == 1


def test_loop_without_rules_or_checklist_leaves_the_prompt_alone(tmp_path: Path) -> None:
    engine = StallingEngine(stalls=0, bodies=[GOOD])
    _loop(tmp_path / "w", engine)
    assert engine.prompts[0].startswith("SPEC: add(a, b).")
    assert "Rules learned" not in engine.prompts[0] and "Edge-case" not in engine.prompts[0]


# --------------------------------------------------------------------------- seed + report


def _lesson(task: str, test: str, kind: str, cause: str, line: str = "") -> str:
    text = f"{test} failed ({kind}): {cause}" + (f" at `{line}`" if line else "")
    return json.dumps(
        {"key": f"{task}|failed|{test}", "task_id": task, "status": "failed", "test": test, "kind": kind, "lesson": text}
    )


def test_seed_counts_one_signal_per_task_and_is_idempotent(tmp_path: Path) -> None:
    lessons = tmp_path / "lessons.jsonl"
    lessons.write_text(
        "\n".join(
            [
                _lesson("a", "test_tax_matches", "assertion", "AssertionError: 1000 != 900"),
                _lesson("b", "test_skips_unchanged", "assertion", "AssertionError: 2 != 1"),
                _lesson("b", "test_other_skips", "assertion", "AssertionError: 3 != 1"),
                _lesson("c", "test_import_c", "build", "ImportError: cannot import name 'c' from 'src.m'"),
                json.dumps({"key": "x|fixed|t", "task_id": "x", "status": "fixed", "test": "t", "kind": "assertion", "lesson": "fixed"}),
            ]
        )
        + "\n"
    )
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=2)
    assert len(seed_from_lessons(store, lessons)) == 4  # the "fixed" row is skipped
    seed_from_lessons(store, lessons)
    rows = {row["pattern"]: row for row in store.load()}
    assert rows[CONVENTION]["count"] == 2 and rows[CONVENTION]["promoted"] is True
    assert rows[EXPORT]["count"] == 1 and rows[EXPORT]["promoted"] is False
    assert seed_from_lessons(store, tmp_path / "missing.jsonl") == []


def test_morning_report_lists_new_patterns_promotions_and_infra(tmp_path: Path) -> None:
    store = RuleStore(tmp_path / "rules.jsonl", min_occurrences=2)
    store.record(_hit(BOUNDARY), task_id="a", run_id="r")
    store.record(_hit(BOUNDARY), task_id="b", run_id="r")
    store.record(_hit(EXPORT), task_id="b", run_id="r")
    store.record(PatternHit(STALL, "silent"), task_id="b", run_id="r:1")
    changes = store.since("2000-01-01T00:00:00+09:00")
    text = render_night_summary([], rule_changes=changes)
    assert "Failure patterns seen tonight:" in text
    assert "NEW boundary_edge: 2x total, tasks a, b" in text
    assert "Rules promoted tonight (1):" in text and "boundary_edge (seen 2x)" in text
    assert "Infra events (not counted as failures or lessons):" in text and "api_stall: 1x" in text
    future = store.since("2999-01-01T00:00:00+09:00")
    assert "Rules promoted" not in render_night_summary([], rule_changes=future)


def test_retry_eval_wires_rules_into_run_state_and_the_morning_report(tmp_path: Path) -> None:
    from roop.eval.night_summary import write_night_summary
    from roop.eval.retry_eval import run_retry_eval
    from roop.eval.suite import load_suite

    class AlwaysStalls:
        name = "stalls"

        def __init__(self) -> None:
            self.prompts: list[str] = []

        def generate(self, request: EngineRequest) -> EngineGeneration:
            self.prompts.append(request.prompt)
            return EngineGeneration(format_ok=False, format_error="timeout", infra_event=STALL)

    suite = load_suite(Path(__file__).resolve().parents[1] / "evals" / "probe" / "manifest.json")
    engine = AlwaysStalls()
    rules_path = tmp_path / "rules.jsonl"
    rows = run_retry_eval(
        engine=engine,
        suite=suite,
        workspace=tmp_path / "run",
        task_ids=["bug-window-avg"],
        max_local_attempts=1,
        rules_path=rules_path,
        edge_checklist=True,
    )
    assert list(rows[0]["attempts"][0]["patterns"]) == ["api_stall"]  # type: ignore[index]
    assert "Edge-case checklist" in engine.prompts[0] and "window must be an int >= 1" in engine.prompts[0]
    state = json.loads((tmp_path / "run" / "run_state.json").read_text())
    assert state["rules_path"] == str(rules_path)
    text = write_night_summary(tmp_path / "run" / "results.jsonl", tmp_path / "out.txt").read_text()
    assert "Infra events (not counted as failures or lessons):" in text
    assert "Rules promoted" not in text
