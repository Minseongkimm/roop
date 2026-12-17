"""Targeted retry feedback: the failing test's source, its traceback tail, and the
functions on the failing path. Pure text work, no model calls."""

from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

_BLOCK_RE: re.Pattern[str] = re.compile(r"^(?:FAIL|ERROR): (\S+) \(([^)]+)\)\s*$", re.MULTILINE)
_FRAME_RE: re.Pattern[str] = re.compile(r'^\s*File "([^"]+)", line (\d+), in (\S+)\s*$', re.MULTILINE)
_RAN_RE: re.Pattern[str] = re.compile(r"^Ran (\d+) tests?\b", re.MULTILINE)
_PYTEST_PASSED_RE: re.Pattern[str] = re.compile(r"\b(\d+) passed\b")
_NODE_PASS_RE: re.Pattern[str] = re.compile(r"^\u2139 pass (\d+)$", re.MULTILINE)  # node --test summary
_MAX_SOURCE_LINES: int = 30


def failure_blocks(output: str) -> dict[str, str]:
    """Test name -> its unittest failure block (header excluded)."""
    text: str = output or ""
    starts: list[re.Match[str]] = list(_BLOCK_RE.finditer(text))
    blocks: dict[str, str] = {}
    for index, match in enumerate(starts):
        end: int = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        block: str = text[match.end() : end]
        ran: re.Match[str] | None = re.search(r"^Ran \d+ test", block, re.MULTILINE)
        if ran:
            block = block[: ran.start()]
        block = block.strip().strip("-=").strip()
        blocks.setdefault(match.group(1), block)
    return blocks


def failure_cause(block: str, limit: int = 200) -> str:
    """The last line of the block: the assertion or exception message."""
    for raw in reversed((block or "").splitlines()):
        line: str = " ".join(raw.split())
        if line and not set(line) <= set("-="):
            return line if len(line) <= limit else line[: limit - 3] + "..."
    return ""


def failing_line(block: str, workdir: Path, editable: tuple[str, ...]) -> str:
    """Source line of the test that raised, e.g. ``self.assertNotIn("x", changes)``."""
    frames: list[re.Match[str]] = [
        frame for frame in _FRAME_RE.finditer(block or "") if _relative(frame.group(1), workdir) not in editable
    ]
    if not frames:
        return ""
    after: str = block[frames[-1].end() :].lstrip("\n")
    first: str = after.splitlines()[0].strip() if after else ""
    return first if first and not first.startswith(("File ", "Traceback")) else ""


def count_passed(output: str, *, passed: bool = False) -> int:
    """How many tests ran green. 0 when the output has no count we understand."""
    text: str = output or ""
    ran: re.Match[str] | None = _RAN_RE.search(text)
    if ran:
        total: int = int(ran.group(1))
        return total if passed else max(0, total - len(failure_blocks(text)))
    pytest_ok: re.Match[str] | None = _PYTEST_PASSED_RE.search(text) or _NODE_PASS_RE.search(text)
    return int(pytest_ok.group(1)) if pytest_ok else 0


def diff_line_count(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...]) -> int:
    """Added plus removed lines across ``files``."""
    total: int = 0
    for relative in files:
        old: list[str] = before.get(relative, b"").decode("utf-8", "replace").splitlines()
        new: list[str] = after.get(relative, b"").decode("utf-8", "replace").splitlines()
        if old == new:
            continue
        for line in difflib.unified_diff(old, new, lineterm="", n=0):
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
                total += 1
    return total


def short_diff(before: dict[str, bytes], after: dict[str, bytes], files: tuple[str, ...], limit: int = 500) -> str:
    """Compact unified diff (no context) for a lesson about what fixed a test."""
    lines: list[str] = []
    for relative in files:
        old: list[str] = before.get(relative, b"").decode("utf-8", "replace").splitlines()
        new: list[str] = after.get(relative, b"").decode("utf-8", "replace").splitlines()
        for line in difflib.unified_diff(old, new, lineterm="", n=0):
            if line.startswith(("---", "+++")):
                continue
            lines.append(line.rstrip())
    text: str = "\n".join(lines)
    return text if len(text) <= limit else text[:limit] + "\n...[truncated]"


def involved_functions(output: str, workdir: Path, editable: tuple[str, ...], limit: int = 8) -> list[str]:
    """Functions/classes in editable files on the failing path.

    First the ones in the traceback (innermost first). A failed assertion usually
    has no source frame, so also the ones the failing test calls, directly or
    through one helper in the test module."""
    found: list[str] = []
    for name, block in failure_blocks(output).items():
        for frame in reversed(list(_FRAME_RE.finditer(block))):
            path: str = _relative(frame.group(1), workdir)
            label: str = f"{frame.group(3)} ({path})"
            if path in editable and frame.group(3) != "<module>" and label not in found:
                found.append(label)
        defined: dict[str, str] = _definitions(workdir, editable)
        for called in _called_names(name, block, workdir, editable):
            label = defined.get(called, "")
            if label and label not in found:
                found.append(label)
    return found[:limit]


def targeted_feedback(
    output: str,
    workdir: Path,
    editable: tuple[str, ...],
    *,
    max_tests: int = 3,
    max_chars: int = 4500,
) -> str:
    """Failing test source + traceback tail + actual values + input files + functions to change."""
    blocks: dict[str, str] = failure_blocks(output)
    parts: list[str] = []
    for name, block in list(blocks.items())[:max_tests]:
        source: str = _test_source(name, block, workdir, editable)
        shown: list[str] = [line for line in block.splitlines() if set(line.strip()) - set("~^")]
        tail: str = "\n".join(shown[-8:])
        parts.append(f"Failing test {name}:")
        if source:
            parts.append(source)
        parts.append("Traceback tail:")
        parts.append(tail)
        parts.append("")
    functions: list[str] = involved_functions(output, workdir, editable)
    if functions:
        parts.append("Functions on the failing path: " + ", ".join(functions))
    text: str = "\n".join(parts).strip()
    try:
        from roop.engines.observe import observe_failures

        extra: str = observe_failures(output, workdir, editable)
    except Exception:
        extra = ""
    if extra:
        text = f"{text}\n\n{extra}".strip() if text else extra
    return text if len(text) <= max_chars else text[:max_chars] + "\n...[truncated]"


def _relative(file: str, workdir: Path) -> str:
    path: Path = Path(file)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(workdir.resolve()).as_posix()
        except ValueError:
            return path.as_posix()
    return path.as_posix().lstrip("./")


def _test_source(name: str, block: str, workdir: Path, editable: tuple[str, ...]) -> str:
    found: tuple[str, ast.AST, ast.AST] | None = _find_test(name, block, workdir, editable)
    if found is None:
        return ""
    text, _, node = found
    lines: list[str] = text.splitlines()[node.lineno - 1 : node.end_lineno]  # type: ignore[attr-defined]
    if len(lines) > _MAX_SOURCE_LINES:
        lines = lines[:_MAX_SOURCE_LINES] + ["    ..."]
    return "\n".join(lines)


def _definitions(workdir: Path, editable: tuple[str, ...]) -> dict[str, str]:
    """Function, method and class names defined in the editable files -> display label."""
    defined: dict[str, str] = {}
    for relative in editable:
        try:
            tree: ast.AST = ast.parse((workdir / relative).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.setdefault(node.name, f"{node.name} ({relative})")
    return defined


def _called_names(name: str, block: str, workdir: Path, editable: tuple[str, ...]) -> list[str]:
    found: tuple[str, ast.AST, ast.AST] | None = _find_test(name, block, workdir, editable)
    if found is None:
        return []
    _, module, test = found
    helpers: dict[str, ast.AST] = {
        node.name: node for node in ast.iter_child_nodes(module) if isinstance(node, ast.FunctionDef)
    }
    names: list[str] = []

    def collect(node: ast.AST, depth: int) -> None:
        calls: list[ast.Call] = sorted(
            (n for n in ast.walk(node) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset)
        )
        for call in calls:
            func: ast.expr = call.func
            called: str = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if called and called not in names:
                names.append(called)
            if depth == 0 and called in helpers and helpers[called] is not node:
                collect(helpers[called], 1)

    collect(test, 0)
    return names


def _find_test(
    name: str, block: str, workdir: Path, editable: tuple[str, ...]
) -> tuple[str, ast.AST, ast.AST] | None:
    for frame in _FRAME_RE.finditer(block):
        relative: str = _relative(frame.group(1), workdir)
        if relative in editable:
            continue
        path: Path = workdir / relative
        if not path.is_file():
            continue
        try:
            text: str = path.read_text(encoding="utf-8")
            tree: ast.AST = ast.parse(text)
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return text, tree, node
    return None



# Hidden-test locations: the worker must not be pointed at test files (it hunts for them on retry).
_TEST_FILE: str = r"(?:test_[\w.-]+|[\w.-]+\.test)\.(?:py|tsx?|jsx?|mjs)"
_TEST_PATH_RE: re.Pattern[str] = re.compile(r"(?:[\w./@+-]*/)?\b" + _TEST_FILE + r"(?::\d+(?::\d+)?)?")
_TEST_NAME_RE: re.Pattern[str] = re.compile(_TEST_FILE)
_NODE_TEST_AT_RE: re.Pattern[str] = re.compile(r"^\s*test at \S+\s*$")
_NODE_FRAME_RE: re.Pattern[str] = re.compile(r"^\s*at \S")
_PY_FILE_RE: re.Pattern[str] = re.compile(r'^\s*File "([^"]+)", line \d+')
_HIDDEN: str = "[hidden test]"


def sanitize_feedback(text: str) -> str:
    """Drop test file paths, file:line locations and test source lines from text shown to the worker.

    Kept: test names, assertion messages, expected vs actual values, frames in non-test files.
    """
    out: list[str] = []
    skip_source: bool = False
    in_targeted_source: bool = False
    for line in (text or "").splitlines():
        if line.startswith("Failing test ") and line.rstrip().endswith(":") and line.strip() != "Failing test output:":
            in_targeted_source = True  # targeted feedback: the test's own source follows its header
            out.append(line)
            continue
        if in_targeted_source:
            if line.startswith("Traceback tail:"):
                in_targeted_source = False
                out.append(line)
            continue
        if _NODE_TEST_AT_RE.match(line) or _NODE_FRAME_RE.match(line):
            continue
        frame: re.Match[str] | None = _PY_FILE_RE.match(line)
        if frame:
            skip_source = bool(_TEST_NAME_RE.search(frame.group(1)))
            if skip_source:
                continue
        elif skip_source:
            if not line.strip() or line[:1] in (" ", "\t"):
                continue  # test source line (and its caret line) under the frame
            skip_source = False
        out.append(_TEST_PATH_RE.sub(_HIDDEN, line))
    return "\n".join(out)
