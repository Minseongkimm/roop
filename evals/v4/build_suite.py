#!/usr/bin/env python3
"""Generate evals/v4 golden tests, references and manifest.json."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from gen_lib import TASKS, write_manifest  # noqa: E402
import gen_a  # noqa: E402
import gen_b  # noqa: E402
import gen_c  # noqa: E402


def main() -> None:
    for name in ("golden", "reference"):
        target = ROOT / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)
    TASKS.clear()
    gen_a.build()
    gen_b.build()
    gen_c.build()
    write_manifest()
    print(f"wrote {len(TASKS)} tasks")
    for item in TASKS:
        print(f"  {item['difficulty']:6} {item['category']:9} {item['id']}")


if __name__ == "__main__":
    main()
