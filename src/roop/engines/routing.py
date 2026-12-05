"""Base model plus one stronger OpenRouter fallback.

The base may be a local Ollama model (no base URL) or any OpenAI-compatible
endpoint. The key is read from the named environment variable at call time
and is never written into the command line or model settings.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from roop.engines.aider_engine import AiderEngine
from roop.engines.budget import (
    MAX_ATTEMPTS_PER_TASK,
    MAX_SECONDS_PER_ATTEMPT,
    MAX_USD_PER_RUN,
)

OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
DEFAULT_BASE_MODEL: str = "qwen/qwen3-coder"
DEFAULT_FALLBACK_MODEL: str = "moonshotai/kimi-k2.7-code"
DEFAULT_FALLBACK_KEY_ENV: str = "OPENROUTER_API_KEY"
OLLAMA_FIRST_MODEL: str = "ollama_chat/qwen2.5-coder:7b"


@dataclass(frozen=True, slots=True)
class ModelSpec:
    name: str
    base_url: str = ""
    key_env: str = ""

    @property
    def is_local(self) -> bool:
        return not self.base_url


@dataclass(frozen=True, slots=True)
class RouteConfig:
    base: ModelSpec
    fallback: ModelSpec | None = None
    max_attempts: int = MAX_ATTEMPTS_PER_TASK
    attempt_timeout_seconds: float = MAX_SECONDS_PER_ATTEMPT
    max_cost_usd: float = MAX_USD_PER_RUN

    def problem(self) -> str:
        if self.max_attempts < 1:
            return "max_attempts must be >= 1"
        base_problem: str = _remote_problem(self.base, "base")
        if base_problem:
            return base_problem
        if self.fallback is None:
            return ""
        return _remote_problem(self.fallback, "fallback")


def split_attempts(max_attempts: int, *, fallback: bool, ollama_first: bool) -> tuple[int, int, int]:
    """Return (ollama, base, fallback) counts. They sum to ``max_attempts``."""
    if max_attempts < 1:
        return (0, 0, 0)
    remaining: int = max_attempts
    ollama: int = 1 if ollama_first and remaining else 0
    remaining -= ollama
    fall: int = 1 if fallback and remaining else 0
    remaining -= fall
    return (ollama, remaining, fall)


def local_attempts(config: RouteConfig) -> tuple[int, int]:
    """Return (base attempts, fallback attempts) with no free first try."""
    _ollama, base, fall = split_attempts(
        config.max_attempts,
        fallback=config.fallback is not None,
        ollama_first=False,
    )
    return (base, fall)


def _remote_problem(spec: ModelSpec, label: str) -> str:
    if spec.is_local:
        return ""
    if not spec.base_url or not spec.name:
        return f"{label} base_url and model are required"
    if not os.environ.get(spec.key_env, "").strip():
        return f"env {spec.key_env} is empty"
    return ""


def build_routed_engine(
    spec: ModelSpec,
    *,
    timeout_seconds: float,
    binary: str | None = None,
    runner: object | None = None,
    stall_seconds: float | None = None,
) -> AiderEngine:
    if spec.is_local:
        model: str = spec.name
        if not model.startswith("ollama_chat/") and not model.startswith("ollama/"):
            model = f"ollama_chat/{model}"
        return AiderEngine(
            binary=binary,
            model=model,
            timeout_seconds=timeout_seconds,
            runner=runner,
            name=model,
        )
    aider_model: str = spec.name if spec.name.startswith("openai/") else f"openai/{spec.name}"
    lookup = None
    if "openrouter.ai" in spec.base_url:
        lookup = openrouter_lookup(spec.base_url, spec.key_env)
    return AiderEngine(
        binary=binary,
        model=aider_model,
        num_ctx=None,
        timeout_seconds=timeout_seconds,
        runner=runner,
        name=f"api:{spec.name}",
        extra_env={
            "OPENAI_API_BASE": spec.base_url.rstrip("/"),
            "OPENAI_API_KEY": os.environ.get(spec.key_env, ""),
            "NUM_RETRIES": "0",
            "LITELLM_NUM_RETRIES": "0",
        },
        usage_lookup=lookup,
        stall_seconds=stall_seconds,
    )


def fetch_openrouter_generation(
    generation_id: str,
    *,
    api_key: str,
    base_url: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, object]:
    """GET OpenRouter's generation record. The key stays in the header."""
    with httpx.Client(timeout=30.0, transport=transport) as client:
        response: httpx.Response = client.get(
            f"{base_url.rstrip('/')}/generation",
            params={"id": generation_id},
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        payload: object = response.json()
    if not isinstance(payload, dict):
        return {}
    return payload


def openrouter_lookup(base_url: str, key_env: str) -> Callable[[str], dict[str, object]]:
    def lookup(generation_id: str) -> dict[str, object]:
        api_key: str = os.environ.get(key_env, "").strip()
        if not api_key or not generation_id:
            return {}
        return fetch_openrouter_generation(generation_id, api_key=api_key, base_url=base_url)

    return lookup


def fetch_openrouter_key(
    *,
    api_key: str,
    base_url: str = OPENROUTER_BASE_URL,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, object]:
    """GET OpenRouter key usage. The endpoint is free; the key stays in the header."""
    with httpx.Client(timeout=30.0, transport=transport) as client:
        response: httpx.Response = client.get(
            f"{base_url.rstrip('/')}/key",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        response.raise_for_status()
        payload: object = response.json()
    if not isinstance(payload, dict):
        return {}
    return payload


def usage_usd_from_key(payload: dict[str, object]) -> float:
    """Read cumulative spend from a /api/v1/key body."""
    data: object = payload.get("data")
    source: dict[str, object] = data if isinstance(data, dict) else payload
    value: object = source.get("usage")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def openrouter_spend_snapshot(
    base_url: str,
    key_env: str,
    transport: httpx.BaseTransport | None = None,
) -> Callable[[], float | None]:
    def snapshot() -> float | None:
        api_key: str = os.environ.get(key_env, "").strip()
        if not api_key:
            return None
        payload: dict[str, object] = fetch_openrouter_key(
            api_key=api_key,
            base_url=base_url,
            transport=transport,
        )
        return usage_usd_from_key(payload)

    return snapshot


def read_spend(snapshot: Callable[[], float | None]) -> float | None:
    try:
        value: float | None = snapshot()
    except Exception:
        return None
    if value is None:
        return None
    return float(value)


def settle_spend(
    snapshot: Callable[[], float | None],
    *,
    previous: float | None = None,
    attempts: int = 5,
    delay_seconds: float = 1.0,
    sleeper: Callable[[float], None] | None = None,
) -> float | None:
    """Re-read usage until two consecutive values agree, so a lagging /key total can settle."""
    pause: Callable[[float], None] = sleeper or time.sleep
    last: float | None = read_spend(snapshot)
    if last is None:
        return None
    for _ in range(max(0, attempts - 1)):
        pause(delay_seconds)
        current: float | None = read_spend(snapshot)
        if current is None:
            return last
        if current == last and (previous is None or current >= previous):
            return current
        last = current
    return last


def billed_usd(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    return max(0.0, after - before)

