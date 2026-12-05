"""Re-run a failing assertion to capture actual values and the test's input files.

No model calls. Failures in the observer itself are ignored; the harness
already has the traceback.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import traceback
import unittest
from pathlib import Path
from types import FunctionType, ModuleType
from typing import Any

from roop.engines.feedback import _BLOCK_RE, _FRAME_RE, _relative, failure_blocks

_MAX_VALUE_CHARS: int = 800
_MAX_FILE_CHARS: int = 800
_MAX_BLOCK_CHARS: int = 2000
_TIMEOUT_SECONDS: float = 20.0
_SKIP_LOCALS: frozenset[str] = frozenset({"self", "cls", "args", "kwargs"})


def observe_failures(
    output: str,
    workdir: Path,
    editable: tuple[str, ...],
    *,
    timeout: float = _TIMEOUT_SECONDS,
) -> str:
    """Text for the next prompt: actual values + files the failing test wrote."""
    specs: list[dict[str, str]] = _failure_specs(output, workdir, editable)
    if not specs:
        return ""
    try:
        completed: subprocess.CompletedProcess[str] = subprocess.run(
            [
                sys.executable,
                "-m",
                "roop.engines.observe",
                str(Path(workdir).resolve()),
                json.dumps(specs, ensure_ascii=False),
                json.dumps(list(editable)),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_child_env(),
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if completed.returncode != 0 or not (completed.stdout or "").strip():
        return ""
    try:
        payload: object = json.loads(completed.stdout.splitlines()[-1])
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    return _render(payload, limit=_MAX_BLOCK_CHARS)


def main(argv: list[str] | None = None) -> int:
    args: list[str] = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 3:
        return 2
    workdir: Path = Path(args[0])
    specs: object = json.loads(args[1])
    editable: tuple[str, ...] = tuple(json.loads(args[2]))
    if not isinstance(specs, list):
        return 2
    os.chdir(workdir)
    sys.path.insert(0, str(workdir))
    tests_dir: Path = workdir / "tests"
    if tests_dir.is_dir():
        sys.path.insert(0, str(tests_dir))
    observed: list[dict[str, Any]] = []
    for spec in specs:
        if isinstance(spec, dict):
            item: dict[str, Any] | None = _run_one(workdir, spec, editable)
            if item:
                observed.append(item)
    json.dump({"tests": observed}, sys.stdout, ensure_ascii=False, default=str)
    sys.stdout.write("\n")
    return 0


def _child_env() -> dict[str, str]:
    env: dict[str, str] = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _failure_specs(output: str, workdir: Path, editable: tuple[str, ...]) -> list[dict[str, str]]:
    specs: list[dict[str, str]] = []
    text: str = output or ""
    blocks: dict[str, str] = failure_blocks(text)
    for match in _BLOCK_RE.finditer(text):
        if not match.group(0).startswith("FAIL"):
            continue
        method: str = match.group(1)
        block: str = blocks.get(method, "")
        file: str = ""
        qualified: str = match.group(2)
        parts: list[str] = qualified.split(".")
        # Py 3.13 prints (module.Class.method); older prints (module.Class)
        class_name: str = parts[-2] if len(parts) >= 2 and parts[-1] == method else parts[-1]
        for frame in _FRAME_RE.finditer(block):
            relative: str = _relative(frame.group(1), workdir)
            if relative in editable:
                continue
            if relative.endswith(".py"):
                file = relative
                break
        if file and method not in {item["method"] for item in specs}:
            specs.append({"file": file, "class": class_name, "method": method})
    return specs


def _run_one(workdir: Path, spec: dict[str, str], editable: tuple[str, ...]) -> dict[str, Any] | None:
    path: Path = workdir / spec["file"]
    if not path.is_file():
        return None
    try:
        module = _load_module(path)
        cls = getattr(module, spec["class"])
    except Exception:
        return None
    if not isinstance(cls, type) or not issubclass(cls, unittest.TestCase):
        return None
    written: dict[str, str] = {}
    restores: list[Any] = _patch_writers(workdir, written)
    sink = open(os.devnull, "w")
    try:
        runner = unittest.TextTestRunner(stream=sink, resultclass=_ObservingResult, verbosity=0)
        outcome = runner.run(cls(spec["method"]))
    except Exception:
        return None
    finally:
        sink.close()
        for restore in restores:
            restore()
    if not isinstance(outcome, _ObservingResult) or not outcome.seen:
        return None
    item = outcome.seen[0]
    item["files"] = {
        relative: text
        for relative, text in written.items()
        if relative not in editable and not _skip_written(relative)
    }
    item["method"] = spec["method"]
    return item


def _load_module(path: Path) -> ModuleType:
    name = f"_roop_observe_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _skip_written(relative: str) -> bool:
    parts = Path(relative).parts
    if "__pycache__" in parts or relative.endswith((".pyc", ".pyo")):
        return True
    if relative.startswith("tests/") and relative.endswith(".py"):
        return True
    return False


def _patch_writers(workdir: Path, written: dict[str, str]) -> list[Any]:
    work = workdir.resolve()
    builtin_open = __import__("builtins").open
    orig_text = Path.write_text
    orig_bytes = Path.write_bytes

    def record(path: Path, data: object) -> None:
        try:
            relative = path.resolve().relative_to(work).as_posix()
        except ValueError:
            return
        if isinstance(data, bytes):
            text = data.decode("utf-8", "replace")
        else:
            text = str(data)
        written[relative] = text

    def write_text(self: Path, data: Any, *args: Any, **kwargs: Any) -> Any:
        record(self, data)
        return orig_text(self, data, *args, **kwargs)

    def write_bytes(self: Path, data: Any, *args: Any, **kwargs: Any) -> Any:
        record(self, data)
        return orig_bytes(self, data, *args, **kwargs)

    def hooked_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        handle = builtin_open(file, mode, *args, **kwargs)
        if any(flag in str(mode) for flag in ("w", "a", "x", "+")):
            orig_close = handle.close

            def hook_close() -> Any:
                try:
                    handle.flush()
                except Exception:
                    pass
                result = orig_close()
                try:
                    record(Path(file), Path(file).read_bytes())
                except Exception:
                    pass
                return result

            handle.close = hook_close  # type: ignore[method-assign]
        return handle

    Path.write_text = write_text  # type: ignore[method-assign]
    Path.write_bytes = write_bytes  # type: ignore[method-assign]
    __import__("builtins").open = hooked_open

    def restore() -> None:
        Path.write_text = orig_text  # type: ignore[method-assign]
        Path.write_bytes = orig_bytes  # type: ignore[method-assign]
        __import__("builtins").open = builtin_open

    return [restore]


class _ObservingResult(unittest.TextTestResult):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.seen: list[dict[str, Any]] = []

    def addFailure(self, test: unittest.TestCase, err: tuple[type[BaseException], BaseException, Any]) -> None:
        _typ, _exc, tb = err
        assertion = ""
        locals_map: dict[str, str] = {}
        for record in reversed(traceback.extract_tb(tb) or []):
            line = (record.line or "").strip()
            if not line or "failureException" in line or record.filename.endswith("case.py"):
                continue
            assertion = line
            break
        frame = _test_frame(tb)
        if frame is not None:
            for name, value in frame.f_locals.items():
                if name in _SKIP_LOCALS or name.startswith("_"):
                    continue
                if _boring(value):
                    continue
                locals_map[name] = _brief(value)
        self.seen.append({"assertion": assertion, "locals": locals_map})
        super().addFailure(test, err)


def _test_frame(tb: Any) -> Any:
    found = None
    current = tb
    while current is not None:
        name = current.tb_frame.f_code.co_name
        if name.startswith("test") or name.startswith("_"):
            # prefer the test method, not unittest internals
            if name.startswith("test"):
                found = current.tb_frame
        current = current.tb_next
    return found


def _boring(value: Any) -> bool:
    if isinstance(value, (ModuleType, FunctionType, type, unittest.TestCase)):
        return True
    return False


def _brief(value: Any, limit: int = _MAX_VALUE_CHARS) -> str:
    if isinstance(value, Path):
        text = str(value)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            try:
                text = repr(value)
            except Exception:
                text = f"<{type(value).__name__}>"
    text = " ".join(text.split()) if "\n" not in text[:200] else text
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _render(payload: dict[str, Any], *, limit: int) -> str:
    parts: list[str] = []
    for item in payload.get("tests") or []:
        if not isinstance(item, dict):
            continue
        method = str(item.get("method") or "test")
        locals_map = item.get("locals") or {}
        files = item.get("files") or {}
        assertion = str(item.get("assertion") or "").strip()
        if not locals_map and not files:
            continue
        parts.append(f"What {method} actually saw:")
        if assertion:
            parts.append(f"assertion: {assertion}")
        if isinstance(locals_map, dict):
            for name, value in locals_map.items():
                parts.append(f"- {name} = {value}")
        if isinstance(files, dict) and files:
            parts.append("Test input files written:")
            for relative, text in files.items():
                body = str(text)
                if len(body) > _MAX_FILE_CHARS:
                    body = body[:_MAX_FILE_CHARS] + "\n...[truncated]"
                parts.append(f"--- {relative} ---")
                parts.append(body.rstrip())
        parts.append("")
    text = "\n".join(parts).strip()
    if not text:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 15] + "\n...[truncated]"


if __name__ == "__main__":
    raise SystemExit(main())
