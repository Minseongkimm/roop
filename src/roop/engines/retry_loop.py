"""Failure-aware retry loop. The harness, not the engine, decides pass or fail.

One task = up to ``max_local_attempts`` local generations, each graded by the
golden test. A failure is classified cheaply from the unittest output, and the
next prompt changes with the failure kind. When the same failure repeats, the
next attempt starts from a clean tree and is told to try a different approach.
After the local budget is spent, an optional escalation engine (API model) gets
the same history once.

Paths outside ``editable_files`` are reverted after every generation, so tests
stay read-only and a test edit can never count as a pass.
"""

from __future__ import annotations

import ast
import difflib
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from roop.engines.base import CodingEngine, EngineGeneration, EngineRequest
from roop.engines.feedback import (
    count_passed,
    diff_line_count,
    failing_line,
    failure_blocks,
    failure_cause,
    sanitize_feedback,
    short_diff,
    targeted_feedback,
)
from roop.engines.checklist import checklist_block
from roop.engines.harness import changed_locked_paths, restore_tree, snapshot_tree
from roop.engines.lessons import LessonStore
from roop.engines.patterns import STALL, PatternHit, classify_attempt
from roop.engines.rules import RuleStore

MAX_LOCAL_ATTEMPTS: int = 3
RETRY_TEMPERATURES: tuple[float, ...] = (0.0, 0.2, 0.4)
MAX_SECONDS_PER_RETRY_TASK: float = 900.0
TEST_TIMEOUT_SECONDS: float = 60.0
# A retry that starts from a nearly-working tree should be a small fix. More changed
# lines than this (added + removed) is a rewrite: discard it and ask once for less.
MAX_RETRY_DIFF_LINES: int = 80
# A newly created editable file over this many lines is treated like a rewrite.
MAX_NEW_FILE_LINES: int = 200
# Failure kinds where the code ran and a test disagreed: safe to continue from that tree.
_RAN_KINDS: frozenset[str] = frozenset({"assertion", "exception"})
_EXCERPT_CHARS: int = 1800

# kind -> (guessed cause, what the next prompt asks for)
FAILURE_GUIDE: dict[str, tuple[str, str]] = {
    "import": (
        "a module, file, or name the test imports does not exist",
        "Create every editable file and export exactly the names the test imports "
        "(check the import lines at the top of the test).",
    ),
    "syntax": (
        "the file does not parse",
        "Rewrite the whole file as valid Python. Check indentation, quotes and brackets.",
    ),
    "assertion": (
        "the code runs but returns a wrong value for some input",
        "Compare expected vs actual in the failing assertions below and fix the logic "
        "for those inputs, including edge cases (empty input, boundaries, ordering).",
    ),
    "exception": (
        "the wrong exception is raised, or an expected exception is not raised",
        "Re-read the spec for which inputs must raise which exception type, and "
        "validate inputs before doing the work.",
    ),
    "timeout": (
        "the generation timed out, or the code hangs",
        "Finish a compact, complete solution quickly. If a previous attempt hung "
        "with no tokens, do not wait on a long rewrite; write the full files directly. "
        "Remove any loop that may not terminate.",
    ),
    "format": (
        "the engine did not produce a usable edit",
        "Return the complete content of every editable file. Do not leave the files unchanged.",
    ),
    "build": (
        "the project does not build, typecheck, or import",
        "Fix the syntax and imports so the build and typecheck pass before changing behavior.",
    ),
    "scope": (
        "the edit broke an existing test or left the allowed paths",
        "Only change allowed source files, stay under the file-count limit, and do not "
        "break tests that already passed. Do not edit tests.",
    ),
    "other": (
        "the tests failed for an unclassified reason",
        "Read the failing test output below carefully and fix the cause.",
    ),
}

TARGETED_RULE: str = (
    "Change only the function(s) involved in the failing test (named above) and the smallest "
    "helper they need. Do not rewrite the file or touch other functions; leave all other code unchanged."
)

EXCEPTION_CONTRACT: str = (
    "bool is not an int: bool is a subclass of int, so reject bool when the spec "
    "requires an int. Raise only the exception types named in the spec."
)
_FAILED_TEST_RE: re.Pattern[str] = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]+)\)", re.MULTILINE)
_NODE_FAILED_RE: re.Pattern[str] = re.compile(r"^\u2716 (.+) \([\d.]+ms\)$", re.MULTILINE)  # node --test
_BANNER_RE: re.Pattern[str] = re.compile(
    r"^(?:>\s*)?(Detected dumb terminal\b|Model:|Git repo:|Repo-map:|Added .+ to the chat\.)"
)
_UNEXPECTED_EXC_RE: re.Pattern[str] = re.compile(
    r"^\s*(?!AssertionError)([A-Za-z_][\w.]*(?:Error|Exception)):", re.MULTILINE
)
_ASSERTION_RE: re.Pattern[str] = re.compile(r"^\s*AssertionError: (.+)$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class TestRun:
    passed: bool
    output: str
    timed_out: bool = False
    kind: str = ""
    regression: bool = False


@dataclass(frozen=True, slots=True)
class AttemptRecord:
    index: int
    engine: str
    temperature: float
    passed: bool
    kind: str
    failing_tests: tuple[str, ...]
    changes: str
    cause: str
    excerpt: str
    locked_reverted: tuple[str, ...]
    fresh_start: bool
    elapsed_seconds: float
    unchanged_edit: bool = False
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    provider_cost_usd: float = 0.0
    cache_cost_usd: float = 0.0
    cost_usd: float = 0.0
    regression: bool = False
    tests_passed: int = -1  # -1 = tests did not run (format, timeout, scope)
    diff_lines: int = 0  # added + removed lines vs the tree this attempt started from
    oversize_rejected: int = 0  # size of a discarded oversize first try, 0 if none
    from_best: bool = False  # started from the best earlier attempt, not the last one
    detail: str = ""  # the assertion/exception message of the first failing test
    targeted: str = ""  # failing test source + traceback tail + functions involved
    patterns: tuple[str, ...] = ()  # general failure patterns (patterns.py) this attempt showed
    stall_retries: int = 0  # silent-worker kills that were retried without counting as an attempt

    def signature(self) -> tuple[str, tuple[str, ...]]:
        return (self.kind, self.failing_tests)


@dataclass(frozen=True, slots=True)
class RetryResult:
    first_pass: bool
    local_eventual: bool
    eventual: bool
    attempts_used: int
    local_attempts: int
    escalated: bool
    escalation_solved: bool
    attempts: tuple[AttemptRecord, ...]
    elapsed_seconds: float
    stop_reason: str
    cost_usd: float = 0.0
    regression_rate: float = 0.0
    human_intervention: bool = False
    kinds: tuple[str, ...] = field(default_factory=tuple)


def classify_test_failure(output: str, *, timed_out: bool = False) -> str:
    """Cheap failure kind from unittest/pytest output."""
    if timed_out:
        return "timeout"
    text: str = output or ""
    if "SyntaxError" in text or "IndentationError" in text:
        return "syntax"
    if (
        "ModuleNotFoundError" in text
        or "ImportError" in text
        or "cannot import name" in text
        or re.search(r"AttributeError: module '[^']+' has no attribute", text)
    ):
        return "import"
    if re.search(r"\bnot raised\b", text):
        return "exception"
    if _UNEXPECTED_EXC_RE.search(text) and "ERROR:" in text:
        return "exception"
    if "AssertionError" in text or "FAIL:" in text:
        return "assertion"
    if "timeout" in text.lower() or "TimeoutExpired" in text:
        return "timeout"
    return "other"


def failing_tests(output: str) -> tuple[str, ...]:
    names: set[str] = {match.group(2) for match in _FAILED_TEST_RE.finditer(output or "")}
    names |= {match.group(1) for match in _NODE_FAILED_RE.finditer(output or "")}
    return tuple(sorted(names))


def strip_worker_banner(text: str) -> str:
    """Drop a worker startup banner so feedback is the test failure, not the CLI log."""
    kept: list[str] = []
    for line in (text or "").splitlines():
        if _BANNER_RE.match(line.strip()):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def failure_excerpt(output: str, limit: int = _EXCERPT_CHARS) -> str:
    """Keep the unittest failure blocks; drop the passing ``... ok`` lines."""
    text: str = strip_worker_banner(output or "")
    start: int = text.find("=" * 20)
    if start >= 0:
        text = text[start:]
    else:
        text = "\n".join(line for line in text.splitlines() if not line.rstrip().endswith("... ok"))
    text = text.strip()
    if len(text) > limit:
        text = text[:limit] + "\n...[truncated]"
    return text


def expected_vs_actual(output: str, limit: int = 8) -> str:
    """Pull AssertionError messages so the next prompt shows expected vs actual first."""
    seen: list[str] = []
    for match in _ASSERTION_RE.finditer(output or ""):
        line: str = " ".join(match.group(1).split())
        if line and line not in seen:
            seen.append(line)
        if len(seen) >= limit:
            break
    return "\n".join(f"- {item}" for item in seen)


def summarize_changes(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...]) -> str:
    parts: list[str] = []
    for relative in files:
        old: list[str] = before.get(relative, b"").decode("utf-8", "replace").splitlines()
        new: list[str] = after.get(relative, b"").decode("utf-8", "replace").splitlines()
        if old == new:
            parts.append(f"{relative}: unchanged")
            continue
        added: int = 0
        removed: int = 0
        for line in difflib.ndiff(old, new):
            if line.startswith("+ "):
                added += 1
            elif line.startswith("- "):
                removed += 1
        parts.append(f"{relative}: +{added} -{removed}")
    return ", ".join(parts)


def run_test_command(workdir: Path, test_command: str, timeout: float = TEST_TIMEOUT_SECONDS) -> TestRun:
    """Run the golden test. Stale bytecode must never grade an older attempt:
    two same-size rewrites in the same second keep a valid-looking .pyc."""
    for cache in list(workdir.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)
    env: dict[str, str] = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        completed: subprocess.CompletedProcess[str] = subprocess.run(
            test_command,
            cwd=workdir,
            shell=True,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return TestRun(passed=False, output="timeout", timed_out=True)
    return TestRun(
        passed=completed.returncode == 0,
        output=f"{completed.stderr}\n{completed.stdout}".strip(),
    )


def attempt_diff(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...], limit: int = 3000) -> str:
    """Unified diff (1 line of context) of the editable files, with file headers, capped."""
    lines: list[str] = []
    for relative in files:
        old: list[str] = before.get(relative, b"").decode("utf-8", "replace").splitlines()
        new: list[str] = after.get(relative, b"").decode("utf-8", "replace").splitlines()
        body: list[str] = [line.rstrip() for line in difflib.unified_diff(old, new, lineterm="", n=1)][2:]
        if body:
            lines += [f"--- {relative}", *body]
    text: str = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n...[truncated]"


def build_retry_prompt(
    base_prompt: str,
    history: list[AttemptRecord],
    *,
    fresh_start: bool,
    escalation: bool = False,
    focus: AttemptRecord | None = None,
    smaller_note: str = "",
    previous_diff: str = "",
) -> str:
    """First attempt: the spec. Later attempts: spec + failure + attempt log + strategy.

    ``focus`` is the attempt whose files are on disk now (the best one so far);
    it defaults to the last attempt.
    """
    if not history:
        if smaller_note:
            return base_prompt.rstrip() + "\n\n" + smaller_note
        return base_prompt
    last: AttemptRecord = focus or history[-1]
    on_disk_is_last: bool = last is history[-1]
    _, instruction = FAILURE_GUIDE.get(last.kind, FAILURE_GUIDE["other"])
    log_lines: list[str] = []
    for item in history:
        tests: str = ", ".join(item.failing_tests) or "-"
        start: str = " (fresh start)" if item.fresh_start else ""
        log_lines.append(
            f"- attempt {item.index + 1}{start}: changed {item.changes or '-'}; "
            f"failure={item.kind}; failing tests={tests}; likely cause: {item.cause}"
        )
    repeated: bool = len(history) >= 2 and history[-1].signature() == history[-2].signature()
    sections: list[str] = [
        "Original task (unchanged spec):",
        base_prompt.strip(),
        "",
        "Previous attempts did not pass the read-only tests. Attempt log:",
        *log_lines,
        "",
        f"Latest failure kind: {last.kind}. What to do: {instruction}",
        "",
        EXCEPTION_CONTRACT,
    ]
    deltas: str = expected_vs_actual(last.excerpt or "")
    if last.kind == "assertion" and deltas:
        sections += ["", "Expected vs actual:", deltas]
    if last.targeted:
        sections += ["", "Targeted feedback:", last.targeted, "", TARGETED_RULE]
    if smaller_note:
        sections += ["", smaller_note]
    if last.unchanged_edit:
        sections += [
            "",
            "The last edit left every editable file byte-for-byte unchanged. "
            "Do not repeat that code. Use a different approach.",
            "The failure below is the previous real test failure, not an edit-format error.",
        ]
    if fresh_start:
        sections += [
            "",
            "The previous code was discarded and the files were reset. "
            "Do NOT reproduce the approach from the log above; it failed the same way more than once. "
            "Re-read the spec and use a different implementation strategy.",
        ]
    elif repeated and last.targeted:
        sections += [
            "",
            "The same test failed again. The earlier fix did not address it: re-read the failing "
            "test source above and the spec rule behind that exact assertion, then fix only that.",
        ]
    elif repeated:
        sections += [
            "",
            "The same failure happened twice. Try a different approach instead of a small tweak.",
        ]
    elif on_disk_is_last:
        sections += ["", "The current file content is your previous attempt. Fix it."]
    if not on_disk_is_last and not fresh_start:
        sections += [
            "",
            f"The current file content is attempt {last.index + 1}, the best so far "
            f"({last.tests_passed} tests passing). Later attempts were discarded. Fix that code.",
        ]
    if escalation:
        sections += [
            "",
            "A smaller model could not solve this. Solve it fully and carefully.",
        ]
    if previous_diff and not fresh_start:
        sections += ["", "Diff of the files on disk now versus the original files:", previous_diff]
    sections += ["", "Failing test output:", last.excerpt or "(no output)"]
    # No hidden-test paths, locations or source lines reach the worker.
    return sanitize_feedback("\n".join(sections))


def run_retry_loop(
    engine: CodingEngine,
    *,
    prompt: str,
    editable_files: tuple[str, ...],
    test_command: str,
    workdir: Path,
    max_local_attempts: int = MAX_LOCAL_ATTEMPTS,
    temperatures: tuple[float, ...] = RETRY_TEMPERATURES,
    escalation_engine: CodingEngine | None = None,
    escalation_attempts: int = 1,
    prelude_engine: CodingEngine | None = None,
    prelude_attempts: int = 0,
    max_seconds: float = MAX_SECONDS_PER_RETRY_TASK,
    clock: Callable[[], float] | None = None,
    grader: Callable[[Path, str], TestRun] | None = None,
    checks: object | None = None,
    on_attempt: Callable[[AttemptRecord], None] | None = None,
    max_diff_lines: int = MAX_RETRY_DIFF_LINES,
    max_new_file_lines: int = MAX_NEW_FILE_LINES,
    lessons: LessonStore | None = None,
    task_id: str = "",
    rules: RuleStore | None = None,
    edge_checklist: bool = False,
    stall_retries: int = 1,
    run_id: str = "",
    before_generate: Callable[[], None] | None = None,
) -> RetryResult:
    """Run local attempts with failure-aware prompts, then optional escalation.

    Each retry starts from the best attempt so far (most tests passing, code ran).
    A retry that changes more than ``max_diff_lines`` lines versus the tree it
    started from is redone once, smaller (0 disables the guard). A newly created
    editable file over ``max_new_file_lines`` is treated the same (0 disables).
    If the redo is still over the limit, the shorter of the two edits is kept and
    the tests still run; the tree is never reverted to empty. With ``lessons``
    and ``task_id``, earlier lessons go into the
    prompt and new failures and fixes are written back.

    ``edge_checklist`` adds boundary-ish phrases pulled from the spec to the first prompt.
    ``rules`` is the global failure-rule store: its promoted rules go into the first prompt
    of every task, each failed attempt is classified into general patterns and counted
    there, and the outcome is recorded for the rules that were shown. ``stall_retries`` is
    how often an attempt whose worker went silent (``infra_event == "api_stall"``) is run
    again without counting as an attempt; stalls are infra events, never lessons.
    """
    now: Callable[[], float] = clock or time.monotonic
    grade: Callable[[Path, str], TestRun] = grader or run_test_command
    started: float = now()
    baseline: dict[str, bytes] = snapshot_tree(workdir)
    allowed: frozenset[str] = frozenset(path.replace("\\", "/").lstrip("./") for path in editable_files)
    required: dict[str, set[str]] = _required_exports(workdir, editable_files)
    history: list[AttemptRecord] = []
    snapshots: list[dict[str, bytes]] = []  # full tree after each attempt, same index as history
    loop_run_id: str = run_id or f"{time.time():.3f}"
    injected: tuple[str, ...] = ()
    if edge_checklist:
        extra: str = checklist_block(prompt)
        if extra:
            prompt = f"{prompt.rstrip()}\n\n{extra}"
    if rules is not None:
        rules_text, injected = rules.prompt_block()
        if rules_text:
            prompt = f"{prompt.rstrip()}\n\n{rules_text}"
    if lessons is not None and task_id:
        known: str = lessons.relevant(task_id, editable_files)
        if known:
            prompt = f"{prompt.rstrip()}\n\nLessons from earlier runs on this code (do not repeat these):\n{known}"
    stop_reason: str = "exhausted"
    local_attempts: int = 0
    escalated: bool = False
    escalation_solved: bool = False

    plan: list[tuple[CodingEngine, bool]] = []
    if prelude_engine is not None and prelude_attempts > 0:
        plan += [(prelude_engine, False)] * prelude_attempts
    plan += [(engine, False)] * max(0, max_local_attempts)
    if escalation_engine is not None:
        plan += [(escalation_engine, True)] * max(0, escalation_attempts)

    for step, (current, is_escalation) in enumerate(plan):
        if history and history[-1].passed:
            break
        if is_escalation and not escalated:
            escalated = True
        elif now() - started >= max_seconds:
            stop_reason = "time_cap"
            break
        best: int | None = _best_index(history, snapshots, baseline, editable_files, required)
        repeated: bool = len(history) >= 2 and history[-1].signature() == history[-2].signature()
        # A repeat only forces a clean start when no attempt got far enough to build on.
        fresh: bool = is_escalation or (repeated and best is None)
        if fresh or not history:
            restore_tree(workdir, baseline)
        elif best is not None:
            restore_tree(workdir, snapshots[best])
        focus: AttemptRecord | None = history[best] if best is not None and not fresh else None
        on_disk_diff: str = (
            attempt_diff(baseline, snapshots[best], editable_files) if best is not None and not fresh else ""
        )
        temperature: float = 0.0 if is_escalation else temperatures[min(step, len(temperatures) - 1)]
        before: dict[str, bytes] = snapshot_tree(workdir)
        attempt_started: float = now()
        stalls: list[int] = []

        def edit(note: str = "") -> tuple[EngineGeneration, dict[str, bytes], tuple[str, ...], dict[str, bytes]]:
            request: EngineRequest = EngineRequest(
                prompt=build_retry_prompt(
                    prompt,
                    history,
                    fresh_start=fresh and bool(history),
                    escalation=is_escalation,
                    focus=focus,
                    smaller_note=note,
                    previous_diff=on_disk_diff,
                ),
                editable_files=editable_files,
                test_command=test_command,
                workdir=workdir,
                temperature=temperature,
                is_retry=bool(history),
            )
            if before_generate is not None:
                before_generate()  # blind mode: hidden tests must be out of the workdir while the worker runs
            made: EngineGeneration = _generate(current, request)
            retried: int = 0
            while made.infra_event == STALL and retried < max(0, stall_retries):
                # A silent worker is an infra event, not a failed attempt: run the same attempt again.
                retried += 1
                stalls.append(retried)
                _record_infra(rules, hit_for_stall(), task_id, f"{loop_run_id}:stall{len(history)}-{len(stalls)}")
                restore_tree(workdir, before)
                made = _merge_generations(made, _generate(current, request))
            seen: dict[str, bytes] = snapshot_tree(workdir)
            gone: tuple[str, ...] = changed_locked_paths(workdir, baseline, allowed)
            if gone:
                _revert_paths(workdir, baseline, gone)
            return made, seen, gone, snapshot_tree(workdir)

        generation, touched, locked, after = edit()
        size: int = diff_line_count(before, after, editable_files)
        rejected: int = 0
        too_big: str = _size_problem(
            before,
            after,
            editable_files,
            size,
            max_diff_lines=max_diff_lines,
            max_new_file_lines=max_new_file_lines,
            is_retry=bool(history),
        )
        if too_big:
            rejected = size
            first_after, first_touched, first_locked, first_size = after, touched, locked, size
            restore_tree(workdir, before)
            if now() - started < max_seconds:
                second, touched, locked, after = edit(too_big)
                generation = _merge_generations(generation, second)
                size = diff_line_count(before, after, editable_files)
                if _size_problem(
                    before,
                    after,
                    editable_files,
                    size,
                    max_diff_lines=max_diff_lines,
                    max_new_file_lines=max_new_file_lines,
                    is_retry=bool(history),
                ):
                    # Keep the shorter edit and still run the tests. Never revert to empty.
                    if _edit_weight(before, first_after, editable_files) <= _edit_weight(before, after, editable_files):
                        restore_tree(workdir, first_after)
                        after, touched, locked, size = first_after, first_touched, first_locked, first_size
            else:
                restore_tree(workdir, first_after)
                after, touched, locked, size = first_after, first_touched, first_locked, first_size
        files_changed: bool = _changed(before, after, editable_files)
        unchanged_edit: bool = _is_unchanged_edit(generation, files_changed=files_changed)
        if not generation.format_ok and generation.format_error == "timeout" and not files_changed:
            test: TestRun = TestRun(
                passed=False,
                output=_format_feedback("timeout"),
                timed_out=True,
                kind="timeout",
            )
            kind: str = "timeout"
        elif not generation.format_ok and not files_changed and not unchanged_edit:
            test: TestRun = TestRun(passed=False, output=_format_feedback(generation.format_error), kind="format")
            kind: str = "format"
        elif checks is not None:
            from roop.eval.verify import VerifyConfig, verify_edit

            if not isinstance(checks, VerifyConfig):
                raise TypeError("checks must be a VerifyConfig")
            test = verify_edit(
                workdir=workdir,
                test_command=test_command,
                before=baseline,
                touched=touched,
                config=checks,
            )
            kind = "" if test.passed else (test.kind or classify_test_failure(test.output, timed_out=test.timed_out))
            if unchanged_edit and not test.passed and test.kind != "scope":
                previous: str = _previous_real_failure(history)
                if previous:
                    test = TestRun(passed=False, output=previous, timed_out=test.timed_out, kind=kind)
        else:
            test = grade(workdir, test_command)
            kind = "" if test.passed else (test.kind or classify_test_failure(test.output, timed_out=test.timed_out))
            if unchanged_edit and not test.passed:
                previous = _previous_real_failure(history)
                if previous:
                    test = TestRun(passed=False, output=previous, timed_out=test.timed_out, kind=kind)
        graded: bool = kind in _RAN_KINDS or kind in {"other", ""}
        blocks: dict[str, str] = {} if test.passed else failure_blocks(test.output)
        first_block: str = next(iter(blocks.values()), "")
        hits: list[PatternHit] = (
            []
            if test.passed
            else classify_attempt(
                kind=kind,
                blocks={
                    name: (failure_cause(block), failing_line(block, workdir, editable_files), block[-600:])
                    for name, block in blocks.items()
                },
                diff_lines=size,
                oversize_rejected=rejected,
                input_tokens=generation.input_tokens,
                output_tokens=generation.output_tokens,
                files_changed=files_changed,
                stalled=generation.infra_event == STALL,
                detail=failure_cause(test.output),
            )
        )
        stalled_out: bool = any(hit.pattern == STALL for hit in hits)
        record: AttemptRecord = AttemptRecord(
            index=len(history),
            engine=getattr(current, "name", "engine"),
            temperature=temperature,
            passed=test.passed,
            kind=kind,
            failing_tests=() if test.passed else failing_tests(test.output),
            changes=summarize_changes(before, after, editable_files),
            cause="" if test.passed else FAILURE_GUIDE.get(kind, FAILURE_GUIDE["other"])[0],
            excerpt="" if test.passed else failure_excerpt(test.output),
            locked_reverted=locked,
            fresh_start=fresh and bool(history),
            elapsed_seconds=round(now() - attempt_started, 3),
            unchanged_edit=unchanged_edit and not test.passed,
            model=generation.model,
            input_tokens=generation.input_tokens,
            output_tokens=generation.output_tokens,
            cached_tokens=generation.cached_tokens,
            provider_cost_usd=generation.provider_cost_usd,
            cache_cost_usd=generation.cache_cost_usd,
            cost_usd=generation.cost_usd,
            regression=test.regression,
            tests_passed=count_passed(test.output, passed=test.passed) if graded else -1,
            diff_lines=size,
            oversize_rejected=rejected,
            from_best=focus is not None and focus is not history[-1],
            detail="" if test.passed else failure_cause(first_block),
            targeted=(
                targeted_feedback(test.output, workdir, editable_files)
                if kind in _RAN_KINDS or kind == "other"
                else ""
            ),
            patterns=tuple(hit.pattern for hit in hits),
            stall_retries=len(stalls),
        )
        history.append(record)
        snapshots.append(after)
        if rules is not None:
            for hit in hits:
                if hit.pattern == STALL:
                    _record_infra(rules, hit, task_id, f"{loop_run_id}:{len(history)}")
                else:
                    rules.record(hit, task_id=task_id, run_id=loop_run_id, raw_cause=hit.evidence)
        if lessons is not None and task_id and not stalled_out:
            _write_lessons(
                lessons, task_id, editable_files, record, blocks, workdir, history[:-1], before, after
            )
        if on_attempt is not None:
            on_attempt(record)
        if is_escalation:
            if test.passed:
                escalation_solved = True
        else:
            local_attempts += 1
        if test.passed:
            stop_reason = "pass"
        elif (
            not is_escalation
            and len(history) >= 2
            and history[-1].signature() == history[-2].signature()
        ):
            # Same failure as the previous attempt: more local retries are not paying off.
            stop_reason = "stalled"
            break
    if stop_reason == "exhausted":
        stop_reason = "attempt_cap"
    if rules is not None and injected and history:
        rules.record_outcome(injected, passed=any(item.passed for item in history), first_try=history[0].passed)

    first_pass: bool = bool(local_attempts >= 1 and history[0].passed)
    local_eventual: bool = any(item.passed for item in history[:local_attempts])
    eventual: bool = local_eventual or escalation_solved
    return RetryResult(
        first_pass=first_pass,
        local_eventual=local_eventual,
        eventual=eventual,
        attempts_used=len(history),
        local_attempts=local_attempts,
        escalated=escalated,
        escalation_solved=escalation_solved,
        attempts=tuple(history),
        elapsed_seconds=round(now() - started, 3),
        stop_reason=stop_reason,
        cost_usd=round(sum(item.cost_usd for item in history), 10),
        regression_rate=(
            round(sum(1 for item in history if item.regression) / len(history), 4) if history else 0.0
        ),
        human_intervention=any(item.kind == "scope" or item.regression for item in history),
        kinds=tuple(item.kind for item in history if item.kind),
    )


def _generate(engine: CodingEngine, request: EngineRequest) -> EngineGeneration:
    try:
        return engine.generate(request)
    except Exception as exc:  # engine crash = format failure, keep going
        return EngineGeneration(format_ok=False, format_error=f"{type(exc).__name__}: {exc}")


def hit_for_stall() -> PatternHit:
    return PatternHit(STALL, "the worker produced no output for the stall limit and was killed")


def _record_infra(rules: RuleStore | None, hit: PatternHit, task_id: str, run_key: str) -> None:
    """An infra event (API stall) is counted in the rules file but is never a rule or a code lesson."""
    if rules is not None:
        rules.record(hit, task_id=task_id, run_id=run_key)


def _changed(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...]) -> bool:
    return any(before.get(path) != after.get(path) for path in files)


def _is_unchanged_edit(generation: EngineGeneration, *, files_changed: bool) -> bool:
    """An applied edit that left the editable bytes untouched is not a format miss."""
    if files_changed or generation.format_ok:
        return False
    if generation.format_error == "unchanged":
        return True
    return "Applied edit to " in (generation.raw_output or "")


def _format_feedback(format_error: str) -> str:
    cleaned: str = strip_worker_banner(format_error)
    if not cleaned or cleaned == "unchanged":
        cleaned = "no editable file changed"
    return f"format: {cleaned}"[:600]


def _previous_real_failure(history: list[AttemptRecord]) -> str:
    """Last test excerpt that is not an edit-format or banner report."""
    for item in reversed(history):
        text: str = strip_worker_banner(item.excerpt)
        if not text or item.kind == "format" or text.startswith("format:"):
            continue
        return text
    return ""


def _revert_paths(workdir: Path, baseline: dict[str, bytes], paths: tuple[str, ...]) -> None:
    for relative in paths:
        target: Path = workdir / relative
        if relative in baseline:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(baseline[relative])
        elif target.is_file():
            target.unlink()




def _edit_weight(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...]) -> tuple[int, int]:
    """Smaller is better: diff lines, then the largest new-file line count."""
    new_lines: list[int] = [lines for _, lines in _new_file_line_counts(before, after, files)]
    return (diff_line_count(before, after, files), max(new_lines) if new_lines else 0)


def _required_exports(workdir: Path, editable: tuple[str, ...]) -> dict[str, set[str]]:
    """Names the tests import from editable modules, e.g. ``import_legacy`` from ``src/legacy.py``."""
    wanted: dict[str, set[str]] = {}
    tests: Path = workdir / "tests"
    if not tests.is_dir():
        return wanted
    allowed: set[str] = set(editable)
    for path in tests.rglob("test_*.py"):
        try:
            tree: ast.AST = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            relative: str | None = _module_file(node.module, allowed)
            if relative is None:
                continue
            names: set[str] = {alias.name for alias in node.names if alias.name != "*"}
            if names:
                wanted.setdefault(relative, set()).update(names)
    return wanted


def _module_file(module: str, editable: set[str]) -> str | None:
    dotted: str = module.replace(".", "/") + ".py"
    for candidate in (dotted, "src/" + dotted, dotted.split("/", 1)[-1]):
        if candidate in editable:
            return candidate
    return None


def _tree_has_exports(tree: dict[str, bytes], required: dict[str, set[str]]) -> bool:
    if not required:
        return True
    return all(needed <= _exported_names(tree.get(relative, b"")) for relative, needed in required.items())


def _exported_names(source: bytes) -> set[str]:
    try:
        parsed: ast.AST = ast.parse(source.decode("utf-8", "replace"))
    except SyntaxError:
        return set()
    found: set[str] = set()
    for node in parsed.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            found.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    found.add(alias.asname or alias.name)
    return found


def _new_file_line_counts(
    before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...]
) -> list[tuple[str, int]]:
    """Editable files that did not exist (or were empty) before this edit, with their line counts."""
    found: list[tuple[str, int]] = []
    for relative in files:
        old: bytes = before.get(relative, b"")
        new: bytes = after.get(relative, b"")
        if old or not new or old == new:
            continue
        found.append((relative, len(new.decode("utf-8", "replace").splitlines())))
    return found


def _size_problem(
    before: dict[str, bytes],
    after: dict[str, bytes],
    files: tuple[str, ...],
    size: int,
    *,
    max_diff_lines: int,
    max_new_file_lines: int,
    is_retry: bool,
) -> str:
    """A short 'discarded, try smaller' note, or empty if the edit is within caps."""
    if is_retry and max_diff_lines > 0 and size > max_diff_lines:
        return (
            f"Your last edit changed {size} lines (limit {max_diff_lines}) and was discarded as a "
            "rewrite. Make the smallest edit that fixes the failing assertion."
        )
    if max_new_file_lines > 0:
        huge: list[tuple[str, int]] = [
            (name, lines) for name, lines in _new_file_line_counts(before, after, files) if lines > max_new_file_lines
        ]
        if huge:
            shown: str = ", ".join(f"{name} ({lines} lines)" for name, lines in huge)
            return (
                f"Your last edit created {shown} over the {max_new_file_lines}-line new-file limit "
                "and was discarded. Keep new files small and focused."
            )
    return ""


def _merge_generations(first: EngineGeneration, second: EngineGeneration) -> EngineGeneration:
    """The redo's result, with both calls' tokens and cost counted."""
    return replace(
        second,
        input_tokens=first.input_tokens + second.input_tokens,
        output_tokens=first.output_tokens + second.output_tokens,
        cached_tokens=first.cached_tokens + second.cached_tokens,
        provider_cost_usd=first.provider_cost_usd + second.provider_cost_usd,
        cache_cost_usd=first.cache_cost_usd + second.cache_cost_usd,
        cost_usd=first.cost_usd + second.cost_usd,
    )


def _best_index(
    history: list[AttemptRecord],
    snapshots: list[dict[str, bytes]],
    baseline: dict[str, bytes],
    files: tuple[str, ...],
    required: dict[str, set[str]] | None = None,
) -> int | None:
    """Attempt to continue from: most tests passing among attempts whose code ran.

    Ties go to the smaller change from the original files, so a rewrite does not win.
    A tree that dropped a required export is never chosen over one that still has it,
    even if nothing has passed a test yet."""
    needed: dict[str, set[str]] = required or {}
    ran: list[tuple[int, int, int]] = []
    exported: list[tuple[int, int, int]] = []
    for item, tree in zip(history, snapshots):
        has_exports: bool = _tree_has_exports(tree, needed)
        if item.kind in _RAN_KINDS and item.tests_passed >= 0 and (has_exports or not needed):
            ran.append((item.tests_passed, -diff_line_count(baseline, tree, files), item.index))
        if has_exports:
            exported.append((item.tests_passed, -diff_line_count(baseline, tree, files), item.index))
    if ran:
        return max(ran)[2]
    if exported:
        return max(exported)[2]
    return None


def _write_lessons(
    store: LessonStore,
    task_id: str,
    files: tuple[str, ...],
    record: AttemptRecord,
    blocks: dict[str, str],
    workdir: Path,
    earlier: list[AttemptRecord],
    before: dict[str, bytes],
    after: dict[str, bytes],
) -> None:
    """Failed attempt: remember each failing test. Passing retry: remember what fixed it."""
    if record.passed:
        failed_before: set[str] = {name for item in earlier for name in item.failing_tests}
        if failed_before:
            diff: str = short_diff(before, after, files)
            kind: str = next((item.kind for item in reversed(earlier) if item.kind), "assertion")
            for name in sorted(failed_before):
                store.record_fix(
                    task_id=task_id, test=name, kind=kind, files=files, diff=diff, attempt=record.index + 1
                )
        return
    for name, block in blocks.items():
        store.record_failure(
            task_id=task_id,
            test=name,
            kind=record.kind,
            files=files,
            cause=failure_cause(block),
            line=failing_line(block, workdir, files),
        )
