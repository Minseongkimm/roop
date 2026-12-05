"""Failure-pattern classifier: map one failure to a general, task-independent pattern.

Deterministic on purpose (regex and keyword tables, no model). Evidence comes from the
failing test name, the assertion text, the traceback, the diff size and the token counts.
Anything it cannot place is ``other`` and keeps the raw cause for a human to read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BOUNDARY: str = "boundary_edge"
CONVENTION: str = "hidden_convention"
EXPORT: str = "missing_export"
OVERSIZE: str = "oversized_rewrite"
STALL: str = "api_stall"
EXCEPTION: str = "wrong_exception"
CRASH: str = "unhandled_error"
STATE: str = "state_concurrency"
HANG: str = "timeout_hang"
SYNTAX: str = "syntax_error"
OTHER: str = "other"

# pattern -> short generic instruction. Empty = infrastructure or unknown: never a rule.
DEFAULT_INSTRUCTIONS: dict[str, str] = {
    BOUNDARY: (
        "List the edge cases at limits and equality boundaries (exactly at the limit, one over, one under, "
        "empty, zero) before coding, then make each one match the spec (< versus <=)."
    ),
    CONVENTION: (
        "Follow the spec's conventions literally: rounding mode, 1-based or 0-based numbering, ordering, "
        "default values, and skipping no-ops or unchanged values. Reproduce every example in the spec exactly."
    ),
    EXPORT: (
        "Create every editable file and define exactly the names the tests import. Keep the public names "
        "and signatures of existing modules; do not rename or remove them."
    ),
    OVERSIZE: (
        "Keep the edit small: change only what the spec names, add no extra helpers or features, and do "
        "not rewrite whole files. A short correct solution beats a long one."
    ),
    EXCEPTION: (
        "Raise exactly the exception type the spec names for each invalid input, and no other. Validate "
        "inputs first. bool is an int, so reject it when an int is required."
    ),
    CRASH: (
        "Handle None, missing keys, empty inputs and absent attributes defensively; do not let an "
        "unexpected exception escape where the spec defines a result."
    ),
    STATE: (
        "For stateful logic keep every state update under one lock, take time from the injected clock "
        "(never time.time directly), and do not record denied or rejected actions as state."
    ),
    HANG: "Write a compact solution with no loop that may fail to end, and avoid work that grows quadratically.",
    SYNTAX: "Return complete, valid Python files. Check indentation, quotes and brackets before finishing.",
    STALL: "",
    OTHER: "",
}
INFRA_PATTERNS: frozenset[str] = frozenset({STALL})

_STATE_TOKENS: frozenset[str] = frozenset(
    "thread threads concurrent concurrency race lock locks parallel atomic independent isolated reset".split()
)
_BOUNDARY_TOKENS: frozenset[str] = frozenset(
    "boundary boundaries edge edges limit limits exactly inclusive exclusive empty zero max min maximum "
    "minimum expire expires expired overflow equal equals single corner".split()
)
_CONVENTION_TOKENS: frozenset[str] = frozenset(
    "round rounds rounding index indexing skip skips skipped unchanged noop default defaults ordering fifo "
    "sorted whitespace strip normalize normalized tax convention cents currency".split()
)
_BOOL_FLIP: re.Pattern[str] = re.compile(r"\b(True is not false|False is not true|True != False|False != True)\b")
_NUMBER_NE: re.Pattern[str] = re.compile(r"(-?\d+(?:\.\d+)?)\s*!=\s*(-?\d+(?:\.\d+)?)")
_FLOAT_PLACES: re.Pattern[str] = re.compile(r"within \d+ places")
_NOT_RAISED: re.Pattern[str] = re.compile(r"not raised|DID NOT RAISE|does not raise", re.IGNORECASE)
_CRASH_EXC: re.Pattern[str] = re.compile(
    r"\b(AttributeError|KeyError|IndexError|NameError|ZeroDivisionError|UnboundLocalError|RecursionError)\b"
)
_ANY_EXC: re.Pattern[str] = re.compile(r"^\s*(?!AssertionError)([A-Za-z_][\w.]*(?:Error|Exception))\b", re.MULTILINE)
_IMPORT: re.Pattern[str] = re.compile(
    r"ModuleNotFoundError|ImportError|cannot import name|AttributeError: module '[^']+' has no attribute"
)


@dataclass(frozen=True, slots=True)
class FailureEvidence:
    """What is known about one failure. Every field is optional."""

    kind: str = ""  # roop failure kind: assertion, exception, import, build, timeout, ...
    test: str = ""
    detail: str = ""  # last line of the failure block, e.g. "AssertionError: 2 != 1"
    line: str = ""  # failing test source line
    traceback: str = ""
    diff_lines: int = 0
    oversize_rejected: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    files_changed: bool = True
    stalled: bool = False  # the engine's watchdog killed a silent worker


@dataclass(frozen=True, slots=True)
class PatternHit:
    pattern: str
    evidence: str  # one short reason, or the raw cause when pattern is ``other``
    test: str = ""


def classify_failure(item: FailureEvidence) -> PatternHit:
    """One failure -> one general pattern, from the strongest evidence first."""
    name: str = item.test
    text: str = " ".join(part for part in (item.detail, item.line, item.traceback) if part)
    kind: str = item.kind
    if item.stalled or (
        kind == "timeout" and item.input_tokens == 0 and item.output_tokens == 0 and not item.files_changed
    ):
        return PatternHit(STALL, "no tokens and no edit before the timeout", name)
    if kind == "timeout":
        return PatternHit(HANG, "the code or generation ran past the time limit", name)
    if kind == "syntax" or "SyntaxError" in text or "IndentationError" in text:
        return PatternHit(SYNTAX, "the file does not parse", name)
    if kind == "import" or _IMPORT.search(item.detail or "") or (kind == "build" and _IMPORT.search(text)):
        return PatternHit(EXPORT, _clip(item.detail) or "a name the tests import is missing", name)
    if _NOT_RAISED.search(text):
        return PatternHit(EXCEPTION, "an expected exception was not raised", name)
    if kind == "exception" or _ANY_EXC.search(item.detail or ""):
        if _CRASH_EXC.search(item.detail or ""):
            return PatternHit(CRASH, _clip(item.detail), name)
        return PatternHit(EXCEPTION, _clip(item.detail) or "the wrong exception type was raised", name)
    if kind in {"assertion", "other", ""}:
        return _classify_assertion(item, name, text)
    return PatternHit(OTHER, _clip(item.detail) or kind, name)


def _classify_assertion(item: FailureEvidence, name: str, text: str) -> PatternHit:
    words: set[str] = _name_tokens(name)
    if words & _STATE_TOKENS or "not_recorded" in name.lower():
        return PatternHit(STATE, f"test name suggests shared state or concurrency: {name}", name)
    if words & _BOUNDARY_TOKENS:
        return PatternHit(BOUNDARY, f"test name suggests a limit or edge: {name}", name)
    if words & _CONVENTION_TOKENS:
        return PatternHit(CONVENTION, f"test name suggests a spec convention: {name}", name)
    numbers: re.Match[str] | None = _NUMBER_NE.search(item.detail or "")
    if numbers:
        gap: float = abs(float(numbers.group(1)) - float(numbers.group(2)))
        if gap == 1:
            return PatternHit(CONVENTION, f"off by one: {numbers.group(0)}", name)
        if _FLOAT_PLACES.search(item.detail or "") and gap < 1:
            return PatternHit(CONVENTION, f"a rounding-sized difference: {numbers.group(0)}", name)
    if _BOOL_FLIP.search(item.detail or ""):
        return PatternHit(BOUNDARY, "a yes/no decision came out backwards", name)
    return PatternHit(OTHER, _clip(item.detail) or _clip(item.line) or "unclassified failure", name)


def classify_attempt(
    *,
    kind: str,
    blocks: dict[str, tuple[str, str, str]] | None = None,
    diff_lines: int = 0,
    oversize_rejected: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    files_changed: bool = True,
    stalled: bool = False,
    detail: str = "",
) -> list[PatternHit]:
    """All patterns of one failed attempt, one hit per pattern.

    ``blocks`` maps a failing test name to (detail, line, traceback). A discarded
    oversize first try adds ``oversized_rewrite`` next to whatever the tests said.
    """
    shared: dict[str, object] = {
        "kind": kind,
        "diff_lines": diff_lines,
        "oversize_rejected": oversize_rejected,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "files_changed": files_changed,
        "stalled": stalled,
    }
    hits: list[PatternHit] = []
    if blocks:
        for test, (cause, line, trace) in blocks.items():
            hits.append(classify_failure(FailureEvidence(test=test, detail=cause, line=line, traceback=trace, **shared)))  # type: ignore[arg-type]
    else:
        hits.append(classify_failure(FailureEvidence(detail=detail, **shared)))  # type: ignore[arg-type]
    if oversize_rejected > 0 and kind not in {"timeout"}:
        hits.append(PatternHit(OVERSIZE, f"a first try of {oversize_rejected} lines was discarded as a rewrite"))
    seen: set[str] = set()
    unique: list[PatternHit] = []
    for hit in hits:
        if hit.pattern in seen and hit.pattern != OTHER:
            continue
        if hit.pattern == OTHER and sum(1 for item in unique if item.pattern == OTHER) >= 3:
            continue
        seen.add(hit.pattern)
        unique.append(hit)
    return unique


def _name_tokens(name: str) -> set[str]:
    spaced: str = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name or "")
    return set(re.findall(r"[a-z0-9]+", spaced.lower()))


def _clip(text: str, limit: int = 160) -> str:
    cleaned: str = " ".join((text or "").split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 3] + "..."
