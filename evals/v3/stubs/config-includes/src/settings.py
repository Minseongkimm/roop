from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def load_settings(path: str | Path, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.pop("include", None)
    if environ:
        data.update({k: v for k, v in environ.items()})
    return data
