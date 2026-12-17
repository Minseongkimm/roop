"""Turn a night run's results.jsonl into a short readable morning report."""

from __future__ import annotations

import json
from pathlib import Path

SUMMARY_PATH: Path = Path.home() / "roop-runs" / "overnight-summary.txt"


def render_night_summary(
    rows: list[dict[str, object]],
    *,
    cost_usd: float | None = None,
    lessons: list[dict[str, object]] | None = None,
    rule_changes: dict[str, list[dict[str, object]]] | None = None,
) -> str:
    count: int = len(rows)
    first: int = sum(1 for row in rows if row.get("first_pass"))
    eventual: int = sum(1 for row in rows if row.get("eventual"))
    interventions: int = sum(1 for row in rows if row.get("human_intervention"))
    regression: float = (
        sum(float(row.get("regression_rate") or 0) for row in rows) / count if count else 0.0
    )
    task_sum: float = sum(float(row.get("cost_usd") or 0) for row in rows)
    cost: float = task_sum if cost_usd is None else float(cost_usd)
    per_success: str = f"${cost / eventual:.4f}/success" if eventual else "-"
    seconds: float = sum(float(row.get("elapsed_seconds") or 0) for row in rows)
    lines: list[str] = [
        "Roop overnight",
        f"first-pass {first}/{count} ({_pct(first, count)})",
        f"eventual {eventual}/{count} ({_pct(eventual, count)})",
        f"regressions {regression:.2f} | interventions {interventions}",
        f"cost ${cost:.4f} ({per_success})",
        f"time {_format_duration(seconds)}",
    ]
    breakdown: list[str] = _difficulty_breakdown(rows)
    if breakdown:
        lines.append("")
        lines.append("By difficulty:")
        lines.extend(breakdown)
    failed: list[str] = [_format_failure(row) for row in rows if not row.get("eventual")]
    if failed:
        lines.append("")
        lines.append("Failed:")
        lines.extend(f"- {item}" for item in failed)
    if lessons:
        lines.append("")
        lines.append(f"Lessons added tonight ({len(lessons)}):")
        for row in lessons[:10]:
            first: str = str(row.get("lesson") or "").splitlines()[0] if row.get("lesson") else ""
            lines.append(f"- [{row.get('status')}] {row.get('task_id')}: {_clip(first)}")
        if len(lessons) > 10:
            lines.append(f"- ... and {len(lessons) - 10} more")
    lines.extend(_rule_lines(rule_changes))
    return "\n".join(lines) + "\n"


def _rule_lines(changes: dict[str, list[dict[str, object]]] | None) -> list[str]:
    """New failure patterns, rules promoted, and infra events from tonight (empty if none)."""
    if not changes:
        return []
    infra: list[dict[str, object]] = [row for row in changes.get("seen", []) if row.get("infra")]
    new: list[dict[str, object]] = [row for row in changes.get("new", []) if not row.get("infra")]
    seen: list[dict[str, object]] = [row for row in changes.get("seen", []) if not row.get("infra")]
    promoted: list[dict[str, object]] = changes.get("promoted", [])
    lines: list[str] = []
    if seen:
        lines.append("")
        lines.append("Failure patterns seen tonight:")
        for row in seen:
            tag: str = "NEW " if row in new else ""
            lines.append(
                f"- {tag}{row.get('pattern')}: {row.get('count')}x total, tasks {', '.join(row.get('tasks') or [])}"  # type: ignore[arg-type]
            )
    if promoted:
        lines.append("")
        lines.append(f"Rules promoted tonight ({len(promoted)}):")
        for row in promoted:
            lines.append(f"- {row.get('pattern')} (seen {row.get('count')}x): {_clip(str(row.get('instruction') or ''))}")
    if infra:
        lines.append("")
        lines.append("Infra events (not counted as failures or lessons):")
        for row in infra:
            lines.append(f"- {row.get('pattern')}: {row.get('count')}x total")
    return lines


def write_night_summary(results_path: Path, output_path: Path = SUMMARY_PATH) -> Path:
    rows: list[dict[str, object]] = load_result_rows(results_path)
    state_path: Path = results_path.parent / "run_state.json"
    text: str = render_night_summary(
        rows,
        cost_usd=load_run_cost(state_path),
        lessons=load_new_lessons(state_path),
        rule_changes=load_rule_changes(state_path),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")
    markdown_path: Path = output_path.with_suffix(".md")
    if markdown_path != output_path:
        markdown_path.write_text(text, encoding="utf-8")
    return output_path


def load_run_cost(run_state_path: Path) -> float | None:
    """Prefer the OpenRouter /key run delta stored in run_state.json."""
    if not run_state_path.is_file():
        return None
    try:
        payload: object = json.loads(run_state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    billed: object = payload.get("billed_usd")
    if isinstance(billed, bool) or not isinstance(billed, (int, float)):
        return None
    return float(billed)


def load_new_lessons(run_state_path: Path) -> list[dict[str, object]]:
    """Lessons first written during this run, per run_state.json (empty if none or unknown)."""
    from roop.engines.lessons import LessonStore

    if not run_state_path.is_file():
        return []
    try:
        payload: object = json.loads(run_state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict) or not payload.get("lessons_path") or not payload.get("started_at"):
        return []
    return LessonStore(Path(str(payload["lessons_path"]))).added_since(str(payload["started_at"]))


def load_result_rows(results_path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if results_path.is_file():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row: object = json.loads(line)
                if isinstance(row, dict):
                    rows.append(row)
    return rows



def _difficulty_breakdown(rows: list[dict[str, object]]) -> list[str]:
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        key: str = str(row.get("difficulty") or "").strip().lower()
        if key not in {"easy", "medium", "hard"}:
            continue
        grouped.setdefault(key, []).append(row)
    if not grouped:
        return []
    lines: list[str] = []
    for key in ("easy", "medium", "hard"):
        chunk: list[dict[str, object]] = grouped.get(key) or []
        if not chunk:
            continue
        count: int = len(chunk)
        first: int = sum(1 for row in chunk if row.get("first_pass"))
        eventual: int = sum(1 for row in chunk if row.get("eventual"))
        seconds: float = sum(float(row.get("elapsed_seconds") or 0) for row in chunk)
        avg: float = seconds / count if count else 0.0
        cost: float = sum(float(row.get("cost_usd") or 0) for row in chunk)
        lines.append(
            f"{key} first-pass {first}/{count} ({_pct(first, count)}) | "
            f"eventual {eventual}/{count} ({_pct(eventual, count)}) | "
            f"avg {_format_duration(avg)} | cost ${cost:.4f}"
        )
    return lines


def _pct(value: int, total: int) -> str:
    return f"{(100 * value / total):.0f}%" if total else "-"


def _format_duration(seconds: float) -> str:
    total: int = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _format_failure(row: dict[str, object]) -> str:
    task_id: str = str(row.get("task_id") or "?")
    kind: str = _failure_kind(row)
    reason: str = _short_reason(row)
    if reason:
        return f"{task_id}  {kind}  {reason}"
    return f"{task_id}  {kind}"


def _failure_kind(row: dict[str, object]) -> str:
    kinds: object = row.get("kinds")
    if isinstance(kinds, list) and kinds:
        return str(kinds[-1])
    for key in ("verify_kind", "stop_reason"):
        value: object = row.get(key)
        if value:
            return str(value)
    return "fail"


def _short_reason(row: dict[str, object]) -> str:
    attempts: object = row.get("attempts")
    if isinstance(attempts, list):
        for attempt in reversed(attempts):
            if not isinstance(attempt, dict) or attempt.get("passed"):
                continue
            tests: object = attempt.get("failing_tests")
            cause: str = str(attempt.get("cause") or "").strip()
            detail: str = str(attempt.get("detail") or "").strip()
            if isinstance(tests, list) and tests:
                names: str = ", ".join(str(item) for item in tests)
                if detail:
                    return _clip(f"{names}: {detail}")
                return _clip(f"{cause} ({names})" if cause else names)
            if cause:
                return _clip(cause)
    output: str = str(row.get("verify_output") or "").strip()
    if output:
        picked: str = _first_useful_line(output)
        if picked:
            return _clip(picked)
    stop: object = row.get("stop_reason")
    return _clip(str(stop)) if stop and stop != "pass" else ""


def _first_useful_line(output: str) -> str:
    for raw in output.splitlines():
        line: str = raw.strip()
        if not line or line.startswith("=") or line.startswith("-") or line.endswith("..."):
            continue
        if any(
            token in line
            for token in (
                "Error",
                "path outside",
                "changed ",
                "FAIL",
                "Assertion",
                "limit is",
                "protected",
            )
        ):
            return line
    for raw in output.splitlines():
        line = raw.strip()
        if line:
            return line
    return ""


def _clip(text: str, limit: int = 160) -> str:
    compact: str = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3] + "..."


def load_rule_changes(run_state_path: Path) -> dict[str, list[dict[str, object]]]:
    """Failure patterns new, seen and promoted since this run started, per run_state.json."""
    from roop.engines.rules import RuleStore

    if not run_state_path.is_file():
        return {}
    try:
        payload: object = json.loads(run_state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict) or not payload.get("rules_path") or not payload.get("started_at"):
        return {}
    return RuleStore(Path(str(payload["rules_path"]))).since(str(payload["started_at"]))
