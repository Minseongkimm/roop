"""Helpers for writing v4 task overlays (golden tests, references, manifest.json)."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixture" / "src"
TASKS: list[dict[str, object]] = []


def fix(name: str) -> str:
    return (FIXTURE / name).read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8")


def sub(text: str, old: str, new: str, count: int = 1) -> str:
    if old not in text:
        raise AssertionError(f"pattern not found: {old[:60]!r}")
    return text.replace(old, new, count if count > 0 else -1)


def cut_def(text: str, name: str) -> str:
    """Remove a top-level ``def name`` block (and its trailing blank lines)."""
    pattern = re.compile(rf"^def {re.escape(name)}\(.*?(?=^\S)", re.S | re.M)
    out, n = pattern.subn("", text, count=1)
    if n != 1:
        raise AssertionError(f"def {name} not found")
    return out


PREAMBLE = '''from __future__ import annotations

import unittest
from fractions import Fraction

from src.catalog import Catalog
from src.customers import CustomerRegistry
from src.models import Product
from src.orders import OrderService


def make() -> OrderService:
    catalog = Catalog(
        [
            Product("A", "Anvil", 1999, 500, 10),
            Product("B", "Bolt", 250, 50, 100),
            Product("C", "Crate", 4999, 2000, 5),
            Product("D", "Dye", 333, 20, 50, taxable=False),
        ]
    )
    registry = CustomerRegistry()
    registry.add("c1", "c1@example.com", "basic")
    registry.add("c2", "c2@example.com", "gold")
    registry.add("c3", "c3@example.com", "silver")
    return OrderService(catalog, registry)
'''

SCENARIO = '''

def run_scenario():
    from src import reports

    svc = make()
    out = {}
    o1 = svc.place_order("c1", [("A", 2), ("B", 3)], "SAVE10", "domestic", "2026-01-01")
    o2 = svc.place_order("c2", [("C", 1), ("D", 4)], "FIVE", "intl", "2026-01-02")
    o3 = svc.place_order("c3", [("B", 10)], None, "domestic", "2026-01-02")
    o4 = svc.place_order("c2", [("C", 3)], None, "domestic", "2026-01-03")
    out["orders"] = [
        (o.subtotal, o.discount, o.tax, o.shipping, o.total, o.points_earned, o.status)
        for o in (o1, o2, o3, o4)
    ]
    out["points"] = [svc.customers.points(c) for c in ("c1", "c2", "c3")]
    out["receipt"] = svc.receipt(1) + "\\n" + svc.receipt(2)
    out["refund"] = svc.refund(1, {"A": 1})
    out["stock"] = [svc.catalog.stock(s) for s in "ABCD"]
    svc.cancel_order(3)
    out["stock2"] = [svc.catalog.stock(s) for s in "ABCD"]
    orders = list(svc.orders.values())
    out["daily"] = reports.daily_totals(orders)
    out["products"] = reports.product_totals(orders)
    out["customers"] = reports.customer_totals(orders)
    out["top"] = reports.top_customers(orders, 2)
    out["report"] = reports.render_report(orders)
    errors = []
    attempts = [
        ("c1", [("Z", 1)], None, "domestic"),
        ("c1", [("A", 0)], None, "domestic"),
        ("c1", [("A", True)], None, "domestic"),
        ("c1", [], None, "domestic"),
        ("c1", [("A", 1)], "NOPE", "domestic"),
        ("c1", [("A", 1)], None, "moon"),
        ("c1", [("C", 9)], None, "domestic"),
        ("nobody", [("A", 1)], None, "domestic"),
    ]
    for who, items, coupon, zone in attempts:
        try:
            svc.place_order(who, items, coupon, zone)
        except ValueError as exc:
            errors.append(str(exc))
    out["errors"] = errors
    return out
'''


def baseline_expected() -> str:
    """Run the scenario against the untouched fixture and return repr of its result."""
    code = PREAMBLE + SCENARIO + "\nprint(repr(run_scenario()))\n"
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT / "fixture",
        capture_output=True,
        text=True,
        check=True,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"},
    )
    value = ast.literal_eval(done.stdout.strip())
    return repr(value)


def baseline_block() -> str:
    expected = baseline_expected()
    return (
        SCENARIO
        + f"\n\nEXPECTED_BASELINE = {expected}\n"
        + '''

class BaselineBehavior(unittest.TestCase):
    def test_existing_behavior_is_unchanged(self) -> None:
        self.assertEqual(run_scenario(), EXPECTED_BASELINE)
'''
    )


def add_task(
    *,
    task_id: str,
    difficulty: str,
    category: str,
    title: str,
    description: str,
    acceptance: str,
    src_files: list[str],
    tests: str,
    reference: dict[str, str],
) -> None:
    ident = task_id.replace("-", "_")
    write(ROOT / "golden" / "tests" / f"test_{ident}.py", tests)
    for rel, text in reference.items():
        write(ROOT / "reference" / task_id / rel, text)
    TASKS.append(
        {
            "id": task_id,
            "difficulty": difficulty,
            "category": category,
            "title": title,
            "description": (
                "The project is a small in-memory shop service under src/ (catalog, customers, "
                "orders, pricing, shipping, reports). Implement only the source files under src/. "
                "Do NOT create or modify tests; hidden tests are already in place. "
            )
            + description,
            "allow_paths": "src/**",
            "acceptance_criteria": acceptance,
            "verify_command": f"python3 -m unittest discover -s tests -p test_{ident}.py -v",
            "protected_globs": [f"tests/test_{ident}.py"],
            "golden_test": f"golden/tests/test_{ident}.py",
            "split": "heldout",
            "src_files": src_files,
        }
    )


def write_manifest() -> None:
    payload = {
        "name": "roop-eval-v4",
        "description": (
            "Refactors, vague bug hunts, multi-file features, a performance fix and very hard tasks "
            "on a small shop service. Hidden tests live under golden/. Reference solutions are for "
            "oracle checks only and are never given to the worker."
        ),
        "verify_default": "python3 -m unittest discover -s tests -v",
        "fixture": "fixture",
        "tasks": TASKS,
    }
    write(ROOT / "manifest.json", json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
