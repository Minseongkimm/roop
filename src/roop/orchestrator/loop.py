"""Sequential orchestrator tick (Phase 4–6: execute + verify + retry)."""

from __future__ import annotations

import fcntl
import time
from dataclasses import dataclass
from pathlib import Path

from roop.adapters.api import api_client_from_env, should_hand_off_to_api
from roop.adapters.model import ModelAdapter
from roop.adapters.ollama import TransientOllamaError
from roop.context.roles import AgentRole
from roop.orchestrator.tasks import Task, TaskStatus, TaskStore, task_difficulty

TRANSIENT_REQUEUE_LIMIT: int = 3


@dataclass(frozen=True, slots=True)
class TickResult:
    """Outcome of a single orchestrator tick."""

    did_work: bool
    task_id: int | None
    message: str
    packet_path: str | None = None
    green: bool | None = None
    round_log_path: str | None = None


class OrchestratorLoop:
    """Claim runnable task, optionally execute role, verify, retry or done."""

    def __init__(
        self,
        store: TaskStore,
        *,
        project_root: Path | None = None,
        role: AgentRole = AgentRole.CODER,
        build_context: bool = True,
        execute: bool = False,
        dry_run: bool = False,
        model: ModelAdapter | None = None,
        api_model: ModelAdapter | None = None,
        use_lessons: bool = True,
        lessons_path: Path | None = None,
    ) -> None:
        self._store: TaskStore = store
        self._project_root: Path | None = (
            project_root.resolve() if project_root is not None else None
        )
        self._role: AgentRole = role
        self._build_context: bool = build_context
        self._execute: bool = execute
        self._dry_run: bool = dry_run
        self._model: ModelAdapter | None = model
        self._api_model: ModelAdapter | None = api_model
        self._lessons = _lesson_store(project_root, use_lessons=use_lessons, lessons_path=lessons_path)

    @classmethod
    def from_database(
        cls,
        database_path: Path,
        *,
        project_root: Path | None = None,
        role: AgentRole = AgentRole.CODER,
        build_context: bool = True,
        execute: bool = False,
        dry_run: bool = False,
        model: ModelAdapter | None = None,
        api_model: ModelAdapter | None = None,
        use_lessons: bool = True,
        lessons_path: Path | None = None,
    ) -> OrchestratorLoop:
        return cls(
            TaskStore(database_path),
            project_root=project_root,
            role=role,
            build_context=build_context,
            execute=execute,
            dry_run=dry_run,
            model=model,
            api_model=api_model,
            use_lessons=use_lessons,
            lessons_path=lessons_path,
        )

    def tick(self) -> TickResult:
        """Recover tasks a crashed run left ``running``, then run one tick.

        The queue lock is held for the whole tick, so a ``running`` task found
        while no other process holds it belongs to a dead run.
        """
        lock_path: Path = self._store.database_path.with_name(
            self._store.database_path.name + ".lock"
        )
        with open(lock_path, "a") as lock_file:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return self._tick()
            try:
                self._store.requeue_running()
                return self._tick()
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _tick(self) -> TickResult:
        task: Task | None = self._store.next_runnable()
        if task is None:
            if self._store.has_pending_waiting_on_deps():
                return TickResult(
                    did_work=False,
                    task_id=None,
                    message="queue idle: pending tasks waiting on dependencies",
                )
            return TickResult(did_work=False, task_id=None, message="queue empty")
        self._store.transition(task.id, TaskStatus.RUNNING)
        if self._execute and self._project_root is not None:
            return self._tick_execute(task)
        packet_path: str | None = None
        if self._build_context and self._project_root is not None:
            from roop.context.builder import BuildResult, ContextBuilder

            builder: ContextBuilder = ContextBuilder(self._project_root)
            result: BuildResult = builder.build_and_write(task, self._role)
            packet_path = str(result.markdown_path) if result.markdown_path else None
        self._store.transition(task.id, TaskStatus.DONE)
        message: str = f"tick completed placeholder for task {task.id}: {task.title}"
        if packet_path:
            message = f"{message} (packet: {packet_path})"
        return TickResult(
            did_work=True,
            task_id=task.id,
            message=message,
            packet_path=packet_path,
            green=True,
        )

    def _tick_execute(self, task: Task) -> TickResult:
        from roop.executor.agent import AgentExecutor, ExecutionResult
        from roop.memory.lessons import Lesson, LessonStore
        from roop.telemetry.rounds import (
            estimate_tokens,
            extract_error_signature,
            extract_test_counts,
            patch_diff_stat,
            utc_now_iso,
        )
        from roop.verifier.engine import Verifier, VerifyResult
        from roop.verifier.report import snapshot_sources

        assert self._project_root is not None
        started: float = time.monotonic()
        backend, api_adapter = self._resolve_backend(task)
        if backend == "api_skipped":
            self._store.set_outcome(task.id, "api_skipped")
            self._store.transition(
                task.id,
                TaskStatus.BLOCKED,
                reason="api_skipped",
            )
            message = f"tick API_SKIPPED task {task.id}: no API key"
            log_path = self._log_round(
                task=task,
                backend=backend,
                outcome="api_skipped",
                green=False,
                exit_code=None,
                error_signature="api_skipped",
                tests_ran=None,
                tests_passed=None,
                tokens_est=None,
                model="",
                diff_stat={},
                message=message,
                status="api_skipped",
                api_calls=0,
                estimated_cost_usd=0.0,
                started=started,
                timestamp=utc_now_iso(),
            )
            return TickResult(
                did_work=True,
                task_id=task.id,
                message=message,
                green=False,
                round_log_path=str(log_path) if log_path else None,
            )
        previous_saw: str = task.last_failure_feedback
        feedback: str = _with_lessons(self._lessons, task, previous_saw, self._project_root)
        executor: AgentExecutor = AgentExecutor(
            self._project_root,
            self._store,
            model=api_adapter if backend == "api" else self._model,
            dry_run=self._dry_run,
        )
        before_calls, before_cost = _adapter_usage(api_adapter)
        try:
            execution: ExecutionResult = executor.execute(
                task,
                self._role,
                verifier_feedback=feedback,
            )
        except TransientOllamaError as exc:
            return self._tick_transient(task, exc, backend=backend, started=started)
        except Exception as exc:
            calls, cost = _usage_delta(api_adapter, before_calls, before_cost)
            self._store.add_usage(
                task.id,
                api_calls=calls,
                estimated_cost_usd=cost,
            )
            failure = f"EXECUTION ERROR: {type(exc).__name__}: {exc}"
            self._store.set_failure_feedback(task.id, failure)
            _record_failure(self._lessons, task, self._project_root, failure)
            retried: Task = self._store.transition(
                task.id,
                TaskStatus.PENDING,
                reason=failure[:200],
            )
            if retried.status == TaskStatus.BLOCKED:
                self._mark_terminal_failure(task.id)
            log_path = self._log_round(
                task=task,
                backend=backend,
                outcome="fail",
                green=False,
                exit_code=None,
                error_signature=extract_error_signature(failure),
                tests_ran=None,
                tests_passed=None,
                tokens_est=None,
                model="",
                diff_stat={},
                message=failure,
                status="blocked" if retried.status == TaskStatus.BLOCKED else "error",
                api_calls=calls,
                estimated_cost_usd=cost,
                started=started,
                timestamp=utc_now_iso(),
            )
            return TickResult(
                did_work=True,
                task_id=task.id,
                message=f"tick ERROR task {task.id} → {retried.status.value}: {type(exc).__name__}",
                round_log_path=str(log_path) if log_path else None,
            )
        calls, cost = _usage_delta(api_adapter, before_calls, before_cost)
        self._store.add_usage(task.id, api_calls=calls, estimated_cost_usd=cost)
        verifier: Verifier = Verifier(self._project_root)
        try:
            verify: VerifyResult = verifier.verify(task, execution)
        except Exception:
            if execution.transaction is not None:
                execution.transaction.rollback()
            raise

        packet_path: str | None = execution.packet_path
        command_out: str = ""
        if execution.command is not None:
            command_out = (
                f"{execution.command.stdout}\n{execution.command.stderr}"
            )
        if verify.saw:
            command_out = f"{command_out}\n{verify.saw}"
        for detail in verify.details:
            command_out = f"{command_out}\n{detail}"
        tests_ran, tests_passed = extract_test_counts(command_out)
        diff_stat = patch_diff_stat(execution.patches)
        tokens_est = estimate_tokens(execution.model_raw)

        if verify.green:
            if execution.transaction is not None:
                execution.transaction.commit()
            outcome = "api_pass" if backend == "api" else "local_pass"
            self._store.set_failure_feedback(task.id, "")
            self._store.set_outcome(task.id, outcome)
            self._store.transition(task.id, TaskStatus.DONE)
            LessonStore(self._project_root).append(
                Lesson(
                    task_id=task.id,
                    summary=f"{self._role.value} GREEN — {task.title}",
                    evidence=verify.saw[:200],
                )
            )
            if previous_saw:
                _record_fix(self._lessons, task, self._project_root, previous_saw, task.retry_count + 1)
            message = (
                f"tick GREEN task {task.id}: {task.title} "
                f"({execution.message})"
            )
            log_path = self._log_round(
                task=task,
                backend=backend,
                outcome=outcome,
                green=True,
                exit_code=verify.exit_code,
                error_signature="",
                tests_ran=tests_ran,
                tests_passed=tests_passed,
                tokens_est=tokens_est,
                model=execution.model,
                diff_stat=diff_stat,
                message=message,
                status="done",
                api_calls=calls,
                estimated_cost_usd=cost,
                started=started,
                timestamp=utc_now_iso(),
            )
            return TickResult(
                did_work=True,
                task_id=task.id,
                message=message,
                packet_path=packet_path,
                green=True,
                round_log_path=str(log_path) if log_path else None,
            )
        source_text: str = snapshot_sources(self._project_root)
        if execution.transaction is not None:
            execution.transaction.rollback()
        if backend == "local":
            self._store.add_local_verify_failure(task.id)

        saw: str = verify.feedback()
        if source_text:
            saw = f"{saw}\n\n{source_text}"
        self._store.set_failure_feedback(task.id, saw)
        _record_failure(self._lessons, task, self._project_root, saw)
        output: str = execution.model_raw.strip()
        repeated_output: bool = task.retry_count >= 1 and task.last_model_output == output
        self._store.set_last_model_output(task.id, output)
        if repeated_output:
            self._store.transition(
                task.id,
                TaskStatus.BLOCKED,
                reason="identical output repeated",
            )
            self._mark_terminal_failure(task.id)
            message = f"tick BLOCKED task {task.id}: identical output repeated"
            log_path = self._log_round(
                task=task,
                backend=backend,
                outcome="fail",
                green=False,
                exit_code=verify.exit_code,
                error_signature=extract_error_signature(saw),
                tests_ran=tests_ran,
                tests_passed=tests_passed,
                tokens_est=tokens_est,
                model=execution.model,
                diff_stat=diff_stat,
                message=message,
                status="blocked",
                api_calls=calls,
                estimated_cost_usd=cost,
                started=started,
                timestamp=utc_now_iso(),
            )
            return TickResult(
                did_work=True,
                task_id=task.id,
                message=message,
                packet_path=packet_path,
                green=False,
                round_log_path=str(log_path) if log_path else None,
            )

        retried = self._store.transition(
            task.id,
            TaskStatus.PENDING,
            reason=saw[:200],
        )
        if retried.status == TaskStatus.BLOCKED:
            self._mark_terminal_failure(task.id)
            message = (
                f"tick BLOCKED task {task.id}: max retries — "
                f"{retried.block_reason}"
            )
            status = "blocked"
        else:
            message = (
                f"tick RED task {task.id} → pending "
                f"(retry {retried.retry_count}/{retried.max_retries})"
            )
            status = "pending"
        log_path = self._log_round(
            task=task,
            backend=backend,
            outcome="fail",
            green=False,
            exit_code=verify.exit_code,
            error_signature=extract_error_signature(saw),
            tests_ran=tests_ran,
            tests_passed=tests_passed,
            tokens_est=tokens_est,
            model=execution.model,
            diff_stat=diff_stat,
            message=message,
            status=status,
            api_calls=calls,
            estimated_cost_usd=cost,
            started=started,
            timestamp=utc_now_iso(),
        )
        return TickResult(
            did_work=True,
            task_id=task.id,
            message=message,
            packet_path=packet_path,
            green=False,
            round_log_path=str(log_path) if log_path else None,
        )

    def _resolve_backend(self, task: Task) -> tuple[str, ModelAdapter | None]:
        if not should_hand_off_to_api(
            local_verify_failures=task.local_verify_failures,
            dry_run=self._dry_run,
            difficulty=task_difficulty(task.feature_ids),
        ):
            return "local", None
        if self._api_model is not None:
            return "api", self._api_model
        client = api_client_from_env()
        if client is None:
            return "api_skipped", None
        return "api", client

    def _tick_transient(
        self,
        task: Task,
        exc: TransientOllamaError,
        *,
        backend: str,
        started: float,
    ) -> TickResult:
        """Requeue a transport failure without spending a local attempt."""
        from roop.telemetry.rounds import extract_error_signature, utc_now_iso

        attempts: int = task.transient_attempts + 1
        self._store.set_transient_attempts(task.id, attempts)
        reason: str = f"transient ollama error: {exc}"
        exhausted: bool = attempts >= TRANSIENT_REQUEUE_LIMIT
        if exhausted:
            self._store.transition(task.id, TaskStatus.BLOCKED, reason=reason[:200])
            self._mark_terminal_failure(task.id)
            message = f"tick BLOCKED task {task.id}: ollama unavailable"
            status = "blocked"
        else:
            self._store.transition(
                task.id,
                TaskStatus.PENDING,
                reason=reason[:200],
                count_retry=False,
            )
            message = (
                f"tick TRANSIENT task {task.id}: backoff retry {attempts} "
                "does not count"
            )
            status = "pending"
        log_path = self._log_round(
            task=task,
            backend=backend,
            outcome="transient",
            green=False,
            exit_code=None,
            error_signature=extract_error_signature(reason),
            tests_ran=None,
            tests_passed=None,
            tokens_est=None,
            model="",
            diff_stat={},
            message=message,
            status=status,
            api_calls=0,
            estimated_cost_usd=0.0,
            started=started,
            timestamp=utc_now_iso(),
        )
        return TickResult(
            did_work=True,
            task_id=task.id,
            message=message,
            green=False,
            round_log_path=str(log_path) if log_path else None,
        )

    def _mark_terminal_failure(self, task_id: int) -> None:
        current: Task = self._store.get_task(task_id)
        if current.outcome == "api_skipped":
            return
        if current.status == TaskStatus.BLOCKED:
            self._store.set_outcome(task_id, "fail")

    def _log_round(
        self,
        *,
        task: Task,
        backend: str,
        outcome: str,
        green: bool | None,
        exit_code: int | None,
        error_signature: str,
        tests_ran: int | None,
        tests_passed: int | None,
        tokens_est: int | None,
        model: str,
        diff_stat: dict[str, int],
        message: str,
        status: str,
        api_calls: int,
        estimated_cost_usd: float,
        started: float,
        timestamp: str,
    ) -> Path | None:
        from roop.telemetry.rounds import RoundRecord

        provider = "api" if backend == "api" else "local"
        if backend == "api_skipped":
            provider = "none"
        return self._append_round(
            RoundRecord(
                ts=timestamp,
                task_id=task.id,
                role=self._role.value,
                green=green,
                exit_code=exit_code,
                error_signature=error_signature,
                tests_ran=tests_ran,
                tests_passed=tests_passed,
                tokens_est=tokens_est,
                model=model,
                diff_stat=diff_stat,
                patches_applied=diff_stat.get("applied", 0),
                patches_total=diff_stat.get("files", 0),
                message=message,
                status=status,
                provider=provider,
                outcome=outcome,
                api_calls=api_calls,
                estimated_cost_usd=estimated_cost_usd,
                elapsed_seconds=round(time.monotonic() - started, 3),
            )
        )

    def _append_round(self, record: object) -> Path | None:
        if self._project_root is None:
            return None
        from roop.telemetry.rounds import RoundLog, RoundRecord

        if not isinstance(record, RoundRecord):
            return None
        return RoundLog(self._project_root).append(record)

    def run_until_idle(self, *, max_ticks: int = 100) -> list[TickResult]:
        results: list[TickResult] = []
        for _ in range(max_ticks):
            result: TickResult = self.tick()
            results.append(result)
            if not result.did_work:
                break
        return results


def _adapter_usage(model: ModelAdapter | None) -> tuple[int, float]:
    if model is None:
        return 0, 0.0
    calls: int = int(getattr(model, "calls", 0))
    cost: float = float(getattr(model, "estimated_cost_usd", 0.0))
    return calls, cost


def _usage_delta(
    model: ModelAdapter | None,
    before_calls: int,
    before_cost: float,
) -> tuple[int, float]:
    calls, cost = _adapter_usage(model)
    return max(0, calls - before_calls), max(0.0, cost - before_cost)


def _lesson_store(project_root: Path | None, *, use_lessons: bool, lessons_path: Path | None):
    from roop.engines.lessons import LessonStore

    if not use_lessons or project_root is None:
        return None
    path = Path(lessons_path) if lessons_path is not None else project_root / ".roop" / "lessons.jsonl"
    return LessonStore(path)


def _lesson_task_id(task: Task) -> str:
    title: str = " ".join((task.title or "").split())
    return title or str(task.id)


def _task_files(project_root: Path, task: Task) -> tuple[str, ...]:
    from roop.harness.fs_guard import match_allow_path

    found: list[str] = []
    if not project_root.is_dir():
        return ()
    for path in sorted(project_root.rglob("*")):
        if not path.is_file():
            continue
        relative: str = path.relative_to(project_root).as_posix()
        if relative.startswith(".") or "__pycache__" in relative:
            continue
        if match_allow_path(relative, task.allow_paths):
            found.append(relative)
        if len(found) >= 20:
            break
    return tuple(found)


def _with_lessons(store, task: Task, feedback: str, project_root: Path) -> str:
    if store is None:
        return feedback
    known: str = store.relevant(_lesson_task_id(task), _task_files(project_root, task))
    if not known:
        return feedback
    block: str = "Lessons from earlier runs on this code (do not repeat these):\n" + known
    return f"{block}\n\n{feedback}" if feedback.strip() else block


def _record_failure(store, task: Task, project_root: Path, saw: str) -> None:
    if store is None:
        return
    from roop.engines.feedback import failure_blocks, failure_cause, failing_line
    from roop.engines.retry_loop import classify_test_failure

    kind: str = classify_test_failure(saw)
    files: tuple[str, ...] = _task_files(project_root, task)
    blocks: dict[str, str] = failure_blocks(saw)
    if not blocks:
        store.record_failure(
            task_id=_lesson_task_id(task),
            test="verify",
            kind=kind,
            files=files,
            cause=" ".join(saw.split())[:200],
        )
        return
    for name, block in blocks.items():
        store.record_failure(
            task_id=_lesson_task_id(task),
            test=name,
            kind=kind,
            files=files,
            cause=failure_cause(block),
            line=failing_line(block, project_root, files),
        )


def _record_fix(store, task: Task, project_root: Path, previous: str, attempt: int) -> None:
    if store is None:
        return
    from roop.engines.feedback import failure_blocks
    from roop.engines.retry_loop import classify_test_failure

    tests: list[str] = list(failure_blocks(previous)) or ["verify"]
    files: tuple[str, ...] = _task_files(project_root, task)
    kind: str = classify_test_failure(previous)
    for name in tests:
        store.record_fix(
            task_id=_lesson_task_id(task),
            test=name,
            kind=kind,
            files=files,
            diff="passed after retry",
            attempt=attempt,
        )

