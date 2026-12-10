"""Token and dollar usage for one model attempt.

OpenRouter's reported cost wins when the response includes it. Otherwise a
small price table fills in from token counts. Provider price and cache cost
stay separate; ``cost_usd`` is their sum.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

# USD per token from the public OpenRouter models list:
# prompt, completion, input_cache_read.
# qwen3-coder-30b has no published cache price; cached tokens use the prompt
# price so a missing cache rate cannot hide spend from the run cap.
PRICE_PER_TOKEN: dict[str, tuple[float, float, float]] = {
    "qwen/qwen4-35b-a3b": (0.000000024, 0.000000144, 0.0000000012),
    "qwen/qwen3-coder": (0.0000003, 0.000001, 0.0000001),
    "qwen/qwen3-coder-next": (0.00000012, 0.0000008, 0.00000007),
    "qwen/qwen3-coder-flash": (0.000000195, 0.000000975, 0.000000039),
    "qwen/qwen3-coder-30b-a3b-instruct": (0.00000007, 0.00000028, 0.00000007),
    # No published cache price; cached tokens use the prompt price.
    "moonshotai/kimi-k2.7-code": (0.0000006, 0.000003, 0.0000006),
}
_GEN_ID_RE: re.Pattern[str] = re.compile(r"\b(gen-[A-Za-z0-9_-]+)\b")
_TOKEN_LINE_RE: re.Pattern[str] = re.compile(
    r"Tokens:\s*(?P<sent>[0-9.]+k?)\s*sent"
    r"(?:,\s*(?P<cache_write>[0-9.]+k?)\s*cache write)?"
    r"(?:,\s*(?P<cache_hit>[0-9.]+k?)\s*cache hit)?"
    r",\s*(?P<received>[0-9.]+k?)\s*received",
    re.IGNORECASE,
)
_COST_LINE_RE: re.Pattern[str] = re.compile(
    r"Cost:\s*\$(?P<message>[0-9]*\.?[0-9]+)\s*message,"
    r"\s*\$(?P<session>[0-9]*\.?[0-9]+)\s*session",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class AttemptUsage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    provider_cost_usd: float = 0.0
    cache_cost_usd: float = 0.0
    cost_usd: float = 0.0
    generation_id: str = ""


def canonical_model(model: str) -> str:
    """Strip the Aider provider prefix so the price table can match."""
    name: str = (model or "").strip()
    if name.startswith("openai/"):
        return name[len("openai/") :]
    return name


def price_per_token(model: str) -> tuple[float, float, float] | None:
    """Return (input, output, cached input) USD per token, or None when free."""
    name: str = canonical_model(model)
    if name.startswith("ollama_chat/") or name.startswith("ollama/"):
        return None
    return PRICE_PER_TOKEN.get(name)


def usage_from_openrouter(model: str, payload: dict[str, object]) -> AttemptUsage:
    """Read a chat-completion body or a ``/generation`` object."""
    data: dict[str, object] = payload
    nested: object = payload.get("data")
    if isinstance(nested, dict) and "usage" in nested:
        data = nested
    reported: str = str(data.get("model") or model)
    generation_id: str = str(data.get("id") or "")
    usage: object = data.get("usage")
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    total: float | None = None
    if isinstance(usage, dict):
        input_tokens = _as_int(usage.get("prompt_tokens"))
        output_tokens = _as_int(usage.get("completion_tokens"))
        details: object = usage.get("prompt_tokens_details")
        if isinstance(details, dict):
            cached_tokens = _as_int(details.get("cached_tokens"))
        if isinstance(usage.get("cost"), (int, float)):
            total = float(usage["cost"])
    elif isinstance(usage, (int, float)):
        input_tokens = _as_int(data.get("native_tokens_prompt") or data.get("tokens_prompt"))
        output_tokens = _as_int(data.get("native_tokens_completion") or data.get("tokens_completion"))
        cached_tokens = _as_int(data.get("native_tokens_cached"))
        total = float(usage)
    if input_tokens and cached_tokens > input_tokens:
        cached_tokens = input_tokens
    provider, cache = _split_cost(reported, input_tokens, output_tokens, cached_tokens, total)
    return AttemptUsage(
        model=reported,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        provider_cost_usd=provider,
        cache_cost_usd=cache,
        cost_usd=provider + cache,
        generation_id=generation_id,
    )


def usage_from_text(text: str, *, model: str) -> AttemptUsage:
    """Read usage from a JSON payload or Aider's Tokens/Cost lines."""
    log: str = text or ""
    payload: dict[str, object] | None = _extract_usage_payload(log)
    reported: AttemptUsage | None = _usage_from_aider_report(log, model=model)
    if payload is not None:
        usage: AttemptUsage = usage_from_openrouter(model, payload)
        generation_id: str = usage.generation_id or _generation_id(log)
        if not usage.cost_usd and reported is not None and reported.cost_usd:
            usage = AttemptUsage(
                model=usage.model,
                input_tokens=usage.input_tokens or reported.input_tokens,
                output_tokens=usage.output_tokens or reported.output_tokens,
                cached_tokens=usage.cached_tokens or reported.cached_tokens,
                provider_cost_usd=reported.provider_cost_usd,
                cache_cost_usd=reported.cache_cost_usd,
                cost_usd=reported.cost_usd,
                generation_id=generation_id,
            )
        elif generation_id and generation_id != usage.generation_id:
            usage = AttemptUsage(
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cached_tokens=usage.cached_tokens,
                provider_cost_usd=usage.provider_cost_usd,
                cache_cost_usd=usage.cache_cost_usd,
                cost_usd=usage.cost_usd,
                generation_id=generation_id,
            )
        return usage
    if reported is not None:
        return reported
    return AttemptUsage(model=model, generation_id=_generation_id(log))


def has_reported_cost(text: str) -> bool:
    """True when the log itself states a non-zero cost (JSON usage.cost or Aider Cost line)."""
    payload: dict[str, object] | None = _extract_usage_payload(text or "")
    if payload is not None:
        data: dict[str, object] = payload
        nested: object = payload.get("data")
        if isinstance(nested, dict) and "usage" in nested:
            data = nested
        usage: object = data.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("cost"), (int, float)) and float(usage["cost"]) > 0:
            return True
        if isinstance(usage, (int, float)) and not isinstance(usage, bool) and float(usage) > 0:
            return True
    cost_match: re.Match[str] | None = None
    for match in _COST_LINE_RE.finditer(text or ""):
        cost_match = match
    return cost_match is not None and float(cost_match.group("message")) > 0


def _usage_from_aider_report(text: str, *, model: str) -> AttemptUsage | None:
    """Parse Aider lines like 'Tokens: 1.4k sent, 1.1k received.' and 'Cost: $0.0012 message, $0.0034 session.'"""
    token_match: re.Match[str] | None = None
    for match in _TOKEN_LINE_RE.finditer(text):
        token_match = match
    cost_match: re.Match[str] | None = None
    for match in _COST_LINE_RE.finditer(text):
        cost_match = match
    if token_match is None and cost_match is None:
        return None
    input_tokens: int = _parse_token_count(token_match.group("sent")) if token_match else 0
    output_tokens: int = _parse_token_count(token_match.group("received")) if token_match else 0
    cached_tokens: int = _parse_token_count(token_match.group("cache_hit")) if token_match else 0
    reported_cost: float | None = float(cost_match.group("message")) if cost_match else None
    if reported_cost == 0:
        reported_cost = None
    provider, cache = _split_cost(model, input_tokens, output_tokens, cached_tokens, reported_cost)
    return AttemptUsage(
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        provider_cost_usd=provider,
        cache_cost_usd=cache,
        cost_usd=provider + cache,
        generation_id=_generation_id(text),
    )


def _parse_token_count(value: str | None) -> int:
    raw: str = (value or "").strip().lower()
    if not raw:
        return 0
    if raw.endswith("k"):
        return int(round(float(raw[:-1]) * 1000))
    return int(round(float(raw)))


def _split_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int,
    total: float | None,
) -> tuple[float, float]:
    rates: tuple[float, float, float] | None = price_per_token(model)
    provider: float = 0.0
    cache: float = 0.0
    if rates is not None:
        input_rate, output_rate, cache_rate = rates
        uncached: int = max(0, input_tokens - cached_tokens)
        provider = uncached * input_rate + output_tokens * output_rate
        cache = cached_tokens * cache_rate
    if total is None:
        return (provider, cache)
    weight: float = provider + cache
    if weight > 0:
        return (total * provider / weight, total * cache / weight)
    return (total, 0.0)


def _extract_usage_payload(text: str) -> dict[str, object] | None:
    decoder: json.JSONDecoder = json.JSONDecoder()
    found: dict[str, object] | None = None
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and _has_usage(obj):
            found = obj
    return found


def _has_usage(obj: dict[str, object]) -> bool:
    if "usage" in obj:
        return True
    data: object = obj.get("data")
    return isinstance(data, dict) and "usage" in data


def _generation_id(text: str) -> str:
    match: re.Match[str] | None = _GEN_ID_RE.search(text)
    return match.group(1) if match else ""


def _as_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)
