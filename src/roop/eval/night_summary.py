"""Turn a night run's results.jsonl into a short fixed-path summary."""

from __future__ import annotations

import json
from pathlib import Path

SUMMARY_PATH: Path = Path.home() / "roop-runs" / "overnight-summary.txt"


def render_night_summary(rows: list[dict[str, object]]) -> str:
    count: int = len(rows)
    first: int = sum(1 for row in rows if row.get("first_pass"))
    eventual: int = sum(1 for row in rows if row.get("eventual"))
    interventions: int = sum(1 for row in rows if row.get("human_intervention"))
    regression: float = (
        sum(float(row.get("regression_rate") or 0) for row in rows) / count if count else 0.0
    )
    cost: float = sum(float(row.get("cost_usd") or 0) for row in rows)
    successes: int = eventual
    per_success: str = f"{cost / successes:.4f}" if successes else "-"
    seconds: float = sum(float(row.get("elapsed_seconds") or 0) for row in rows)
    return (
        f"tasks={count}\n"
        f"first-pass={first}/{count}\n"
        f"eventual={eventual}/{count}\n"
        f"regression_rate={regression:.2f}\n"
        f"human_interventions={interventions}\n"
        f"cost_usd={cost:.4f}\n"
        f"cost_per_success={per_success}\n"
        f"seconds={seconds:.0f}\n"
    )


def write_night_summary(results_path: Path, output_path: Path = SUMMARY_PATH) -> Path:
    rows: list[dict[str, object]] = []
    if results_path.is_file():
        for line in results_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row: object = json.loads(line)
                if isinstance(row, dict):
                    rows.append(row)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_night_summary(rows), encoding="utf-8")
    return output_path
