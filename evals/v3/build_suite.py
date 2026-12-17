#!/usr/bin/env python3
"""Generate evals/v3 golden tests, stubs, references, and manifest.json."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gen_lib import TASKS, write_manifest  # noqa: E402
import gen_easy  # noqa: E402

try:
    import gen_medium
except ImportError:
    gen_medium = None  # type: ignore[assignment]
try:
    import gen_hard
except ImportError:
    gen_hard = None  # type: ignore[assignment]


def _clean() -> None:
    for name in ("golden", "reference", "stubs"):
        target = ROOT / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)


def main() -> None:
    _clean()
    TASKS.clear()
    gen_easy.build()
    if gen_medium is not None:
        gen_medium.build()
    if gen_hard is not None:
        gen_hard.build()
    write_manifest()
    print(f"wrote {len(TASKS)} tasks")
    for item in TASKS:
        print(f"  {item['difficulty']:6} {item['id']}")


if __name__ == "__main__":
    main()
