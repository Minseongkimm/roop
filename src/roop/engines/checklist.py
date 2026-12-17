"""Edge-case checklist: boundary-ish phrases pulled from a task description, no model involved."""

from __future__ import annotations

import re

MAX_ITEMS: int = 8
MAX_ITEM_CHARS: int = 150
_BOILERPLATE: re.Pattern[str] = re.compile(
    r"source files|editable|golden test|do not create|do not modify|tests are already|test command|"
    r"under src/|tiny python package",
    re.IGNORECASE,
)
# label -> pattern. Earlier labels win when a sentence matches several.
_CUES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("exactly", re.compile(r"\bexactly\b|\bprecisely\b|\bequal(?:s| to)?\b|\bboundary\b|\binclusive\b|\bexclusive\b", re.I)),
    ("limit", re.compile(r"\bat (?:least|most)\b|\bno (?:more|fewer|less) than\b|\b(?:more|fewer|less|greater) than\b|\blimit\b(?![,)(\w])|\bmaximum\b|\bminimum\b|\bmax\b|\bmin\b|<=|>=|\bup to \d|\bcap(?:ped)?\b", re.I)),
    ("indexing", re.compile(r"\b[01]-based\b|\b(?:one|zero)-based\b|\bindex(?:ed|ing)?\b", re.I)),
    ("rounding", re.compile(r"\bround(?:s|ed|ing)?\b|\bfloor\b|\bceil(?:ing)?\b|\btruncat\w*|\bhalf[- ]up\b|\bdecimal\b|\bcents\b", re.I)),
    ("only", re.compile(r"\bonly\b|\bnever\b|\bmust not\b|\bnot (?:be )?(?:recorded|counted|included)\b|\bunless\b|\bwithout\b", re.I)),
    ("skip", re.compile(r"\bskip(?:s|ped)?\b|\bignore[sd]?\b|\bunchanged\b|\bno-?op\b|\bduplicate", re.I)),
    ("empty", re.compile(r"\bempty\b|\bnone\b|\bmissing\b|\bblank\b|\bzero\b|\bnegative\b|\binvalid\b", re.I)),
    ("range", re.compile(r"\b\d+\s*(?:-|–|to|\.\.)\s*\d+\b|\bbetween\b|\bfrom \S+ (?:up )?to \S+", re.I)),
    ("number", re.compile(r"\b\d+(?:\.\d+)?\b")),
)
_SPLIT: re.Pattern[str] = re.compile(r"(?<=[.;!?])\s+|\n+|\s+[-•*]\s+")


def spec_text(prompt: str) -> str:
    """The task description part of a built prompt (drops the editable-files footer)."""
    cut: int = prompt.find("\n\nEditable files")
    return prompt if cut < 0 else prompt[:cut]


def extract_checklist(text: str, *, max_items: int = MAX_ITEMS) -> list[str]:
    """Short ``[label] sentence`` items for every boundary-ish sentence, strongest cue first."""
    found: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for order, raw in enumerate(_SPLIT.split(spec_text(text))):
        sentence: str = " ".join(raw.split()).strip(" -•*")
        if len(sentence) < 8 or _BOILERPLATE.search(sentence):
            continue
        for rank, (label, cue) in enumerate(_CUES):
            if cue.search(sentence):
                clipped: str = sentence if len(sentence) <= MAX_ITEM_CHARS else sentence[: MAX_ITEM_CHARS - 3] + "..."
                if clipped.lower() not in seen:
                    seen.add(clipped.lower())
                    found.append((rank, order, f"[{label}] {clipped}"))
                break
    found.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in found[:max_items]]


def checklist_block(prompt: str, *, max_items: int = MAX_ITEMS) -> str:
    """Prompt addition, or empty when the spec has no boundary-ish phrase."""
    items: list[str] = extract_checklist(prompt, max_items=max_items)
    if not items:
        return ""
    return (
        "Edge-case checklist taken from the spec above (handle every item exactly; check each before you finish):\n"
        + "\n".join(f"- {item}" for item in items)
    )
