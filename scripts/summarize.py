#!/usr/bin/env python3
"""Write the fixed overnight summary from a results.jsonl file."""

from __future__ import annotations

import sys
from pathlib import Path

from roop.eval.night_summary import SUMMARY_PATH, write_night_summary


def main() -> None:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "roop-runs" / "overnight" / "results.jsonl"
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else SUMMARY_PATH
    written = write_night_summary(source, output)
    print(written)


if __name__ == "__main__":
    main()
