"""Run the failure-aware retry loop over a split and write results + one summary line."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from roop.engines.routing import billed_usd, read_spend, settle_spend

from roop.engines.base import CodingEngine
from roop.engines.lessons import LessonStore
from roop.engines.rules import DEFAULT_MIN_OCCURRENCES, RuleStore
from roop.engines.retry_loop import (
    MAX_LOCAL_ATTEMPTS,
    MAX_NEW_FILE_LINES,
    MAX_RETRY_DIFF_LINES,
    MAX_SECONDS_PER_RETRY_TASK,
    AttemptRecord,
    RetryResult,
    run_retry_loop,
)
from roop.engines.roop_engine import task_prompt
from roop.eval.blind import BlindTests, guarded_grader
from roop.eval.runner import install_fixture, install_golden_tests
from roop.eval.suite import EvalSuite, EvalTask
from roop.eval.worktree import ensure_task_worktree


def result_row(engine_name: str, task: EvalTask, outcome: RetryResult) -> dict[str, object]:
    return {
        "engine": engine_name,
        "difficulty": task.difficulty,
        "task_id": task.id,
        "first_pass": outcome.first_pass,
        "local_eventual": outcome.local_eventual,
        "eventual": outcome.eventual,
        "attempts_used": outcome.attempts_used,
        "local_attempts": outcome.local_attempts,
        "escalated": outcome.escalated,
        "escalation_solved": outcome.escalation_solved,
        "kinds": list(outcome.kinds),
        "stop_reason": outcome.stop_reason,
        "elapsed_seconds": outcome.elapsed_seconds,
        "cost_usd": outcome.cost_usd,
        "regression_rate": outcome.regression_rate,
        "human_intervention": outcome.human_intervention,
        "attempts": [
            {key: value for key, value in asdict(item).items() if key not in {"excerpt", "targeted"}}
            for item in outcome.attempts
        ],
    }


def summarize(rows: list[dict[str, object]]) -> str:
    n: int = len(rows)

    def count(key: str) -> int:
        return sum(1 for row in rows if row.get(key))

    def pct(k: int) -> str:
        return f"{(100 * k / n):.0f}%" if n else "-"

    first: int = count("first_pass")
    local: int = count("local_eventual")
    final: int = count("eventual")
    escalated: int = count("escalated")
    solved: int = count("escalation_solved")
    attempts: int = sum(int(row.get("local_attempts") or 0) for row in rows)
    avg: str = f"{attempts / n:.2f}" if n else "-"
    return (
        f"tasks={n} first-pass {first}/{n} ({pct(first)}) | "
        f"local eventual {local}/{n} ({pct(local)}) | "
        f"eventual incl. API {final}/{n} ({pct(final)}) | "
        f"escalated {escalated} solved {solved} | avg local attempts {avg}"
    )


def hidden_failures(row: dict[str, object]) -> int:
    """Hidden tests failing in the task's final graded state: 0 when solved, else the last
    attempt that ran the tests. A task whose tests never ran counts as 1 failure."""
    if row.get("eventual"):
        return 0
    attempts = row.get("attempts")
    for item in reversed(attempts if isinstance(attempts, list) else []):
        if isinstance(item, dict) and int(item.get("tests_passed", -1)) >= 0:
            return len(item.get("failing_tests") or []) or 1
    return 1


def speed_quality_lines(rows: list[dict[str, object]]) -> list[str]:
    """Per task and in total: seconds taken | hidden-test failures, then the per-task averages."""
    lines: list[str] = ["speed/quality	time_s	hidden_fail"]
    seconds: float = 0.0
    failures: int = 0
    for row in rows:
        took: float = float(row.get("elapsed_seconds") or 0)
        failed: int = hidden_failures(row)
        seconds += took
        failures += failed
        lines.append(f"{row.get('task_id')}\t{took:.1f}\t{failed}")
    lines.append(f"total\t{seconds:.1f}\t{failures}")
    n: int = len(rows)
    lines.append(
        f"avg/task\t{seconds / n:.1f}\t{failures / n:.2f}" if n else "avg/task\t-\t-"
    )
    return lines


def failure_kind_counts(rows: list[dict[str, object]]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for row in rows:
        for kind in row.get("kinds") or []:
            counts[str(kind)] = counts.get(str(kind), 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def run_retry_eval(
    *,
    engine: CodingEngine,
    suite: EvalSuite,
    workspace: Path,
    split: str = "heldout",
    difficulty: str | None = None,
    task_ids: list[str] | None = None,
    max_local_attempts: int = MAX_LOCAL_ATTEMPTS,
    escalation_engine: CodingEngine | None = None,
    escalation_attempts: int = 1,
    max_seconds: float = MAX_SECONDS_PER_RETRY_TASK,
    max_cost_usd: float | None = None,
    prelude_engine: CodingEngine | None = None,
    prelude_attempts: int = 0,
    verify: bool = False,
    on_attempt: Callable[[str, AttemptRecord], None] | None = None,
    spend_snapshot: Callable[[], float | None] | None = None,
    sleeper: Callable[[float], None] | None = None,
    lessons_path: Path | None = None,
    max_diff_lines: int = MAX_RETRY_DIFF_LINES,
    max_new_file_lines: int = MAX_NEW_FILE_LINES,
    rules_path: Path | None = None,
    rule_min_occurrences: int = DEFAULT_MIN_OCCURRENCES,
    edge_checklist: bool = False,
    stall_retries: int = 1,
    blind_tests: bool = True,
) -> list[dict[str, object]]:
    """Resumable: tasks already in results.jsonl are skipped.

    ``max_cost_usd`` stops the queue from starting another task. The task that
    crossed the cap still finishes, and its ``stop_reason`` stays its own.
    With ``spend_snapshot``, the cap also checks OpenRouter's billed total before
    each task, so calls that cost money but logged 0 still count.
    ``lessons_path`` turns on the persistent lessons store (read into prompts, written
    after failures and fixes). ``max_diff_lines`` is the retry diff-size guard.
    ``max_new_file_lines`` caps newly created editable files.
    ``rules_path`` turns on the global failure rules (patterns counted across all tasks,
    promoted after ``rule_min_occurrences`` into every first prompt). ``edge_checklist``
    adds a boundary checklist from each spec to the first prompt.
    """
    workspace.mkdir(parents=True, exist_ok=True)
    results_path: Path = workspace / "results.jsonl"
    done: dict[str, dict[str, object]] = _load(results_path)
    selected: list[EvalTask] = suite.by_split(split, difficulty)
    if task_ids:
        wanted: set[str] = set(task_ids)
        selected = [task for task in selected if task.id in wanted]
    spent: float = sum(float(row.get("cost_usd") or 0) for row in done.values())
    skipped: list[str] = []
    run_stop: str = ""
    state_path: Path = workspace / "run_state.json"
    previous_state: dict[str, object] = _load_state(state_path)
    started_at: str = str(previous_state.get("started_at") or _now_iso())
    store: LessonStore | None = LessonStore(lessons_path) if lessons_path else None
    rule_store: RuleStore | None = (
        RuleStore(rules_path, min_occurrences=rule_min_occurrences) if rules_path else None
    )
    usage_before: float | None = _as_float(previous_state.get("usage_before"))
    if usage_before is None and spend_snapshot is not None:
        usage_before = read_spend(spend_snapshot)
    for task in selected:
        if task.id in done:
            continue
        if max_cost_usd is not None and spend_snapshot is not None and usage_before is not None:
            # Timed-out calls are billed but report 0 to Roop, so trust OpenRouter's live total.
            live: float | None = read_spend(spend_snapshot)
            if live is not None:
                spent = max(spent, live - usage_before)
        if max_cost_usd is not None and spent >= max_cost_usd:
            run_stop = "cost_cap"
            skipped.append(task.id)
            continue
        task_dir: Path = ensure_task_worktree(workspace, task.id)
        install_fixture(project_root=task_dir, suite=suite, task=task)
        install_golden_tests(project_root=task_dir, suite=suite, task_ids=[task.id])
        # Blind mode (default): the worker never sees the golden tests; they are put back only to grade.
        blind: BlindTests | None = None
        checks = _checks_for(task) if verify else None
        grader = None
        if blind_tests and task.golden_test:
            blind = BlindTests(workdir=task_dir, suite=suite, task_ids=[task.id])
            blind.hide()
            if checks is not None:
                checks = replace(checks, reveal=blind.reveal, hide=blind.hide)
            else:
                grader = guarded_grader(blind, None)
        try:
            outcome: RetryResult = run_retry_loop(
                engine,
                prompt=task_prompt(task.description, task.src_files, task.verify_command),
                editable_files=task.src_files,
                test_command=task.verify_command,
                workdir=task_dir,
                max_local_attempts=max_local_attempts,
                escalation_engine=escalation_engine,
                escalation_attempts=escalation_attempts,
                prelude_engine=prelude_engine,
                prelude_attempts=prelude_attempts,
                max_seconds=max_seconds,
                checks=checks,
                max_diff_lines=max_diff_lines,
                max_new_file_lines=max_new_file_lines,
                lessons=store,
                task_id=task.id,
                rules=rule_store,
                edge_checklist=edge_checklist,
                stall_retries=stall_retries,
                run_id=started_at,
                on_attempt=(lambda record, tid=task.id: on_attempt(tid, record)) if on_attempt else None,
                grader=grader,
                before_generate=blind.hide if blind is not None else None,
            )
        finally:
            if blind is not None:
                blind.hide()
                blind.close()
        row: dict[str, object] = result_row(engine.name, task, outcome)
        done[task.id] = row
        spent += float(outcome.cost_usd)
        with results_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    ordered: list[dict[str, object]] = [done[task.id] for task in selected if task.id in done]
    lines: list[str] = [summarize(ordered)]
    kinds: list[tuple[str, int]] = failure_kind_counts(ordered)
    if kinds:
        lines.append("failure kinds: " + ", ".join(f"{kind} {count}" for kind, count in kinds))
    if run_stop:
        lines.append(
            f"run_stop: {run_stop} spent_usd={spent:.6f} skipped={','.join(skipped) or '-'}"
        )
    usage_after: float | None = None
    if spend_snapshot is not None:
        usage_after = settle_spend(spend_snapshot, previous=usage_before, sleeper=sleeper)
    billed: float | None = billed_usd(usage_before, usage_after)
    official: float = billed if billed is not None else spent
    state_path.write_text(
        json.dumps(
            {
                "stop_reason": run_stop or "completed",
                "spent_usd": round(official, 10),
                "estimated_usd": round(spent, 10),
                "billed_usd": None if billed is None else round(billed, 10),
                "usage_before": usage_before,
                "usage_after": usage_after,
                "cost_source": "openrouter_key" if billed is not None else "task_sum",
                "skipped": skipped,
                "max_cost_usd": max_cost_usd,
                "started_at": started_at,
                "lessons_path": str(lessons_path) if lessons_path else None,
                "rules_path": str(rules_path) if rules_path else None,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    for row in ordered:
        mark: str = "PASS" if row["eventual"] else "FAIL"
        lines.append(
            f"{mark}\t{row['task_id']}\tfirst={int(bool(row['first_pass']))}\t"
            f"local={int(bool(row['local_eventual']))}\tapi={int(bool(row['escalation_solved']))}\t"
            f"attempts={row['attempts_used']}\tstop={row.get('stop_reason')}\t"
            f"kinds={','.join(row.get('kinds') or []) or '-'}"
        )
    lines += speed_quality_lines(ordered)
    (workspace / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ordered


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _checks_for(task: EvalTask):
    from roop.eval.verify import VerifyConfig

    return VerifyConfig(allow_paths=task.allow_paths or "src/**", protected_globs=task.protected_globs)


def _load(path: Path) -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    if not path.is_file():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row: dict[str, object] = json.loads(line)
            if row.get("task_id"):
                found[str(row["task_id"])] = row
    return found


def _load_state(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {}
    try:
        payload: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)

