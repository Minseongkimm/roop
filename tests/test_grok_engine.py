import json
import subprocess
from pathlib import Path

from roop.engines.base import EngineRequest
from roop.engines.grok_engine import GrokBuildEngine, build_grok_command, parse_grok_result


def _request(tmp_path: Path) -> EngineRequest:
    return EngineRequest(
        prompt="make f return 2",
        editable_files=("a.py",),
        test_command="true",
        workdir=tmp_path,
    )


def test_command_is_headless_with_turn_limit(tmp_path: Path) -> None:
    cmd = build_grok_command(_request(tmp_path), binary="grok", model="qwen4-or", max_turns=7)
    assert cmd[:2] == ["grok", "-p"]
    assert cmd[cmd.index("--max-turns") + 1] == "7"
    assert cmd[cmd.index("-m") + 1] == "qwen4-or"
    assert "web_search" in cmd[cmd.index("--disallowed-tools") + 1]


def test_parse_result_prices_tokens() -> None:
    body = json.dumps(
        {"subtype": "success", "usage": {"input_tokens": 1000, "cache_read_input_tokens": 2000, "output_tokens": 100}}
    )
    usage, error = parse_grok_result(body, "qwen/qwen4-35b-a3b")
    assert error == ""
    assert usage.input_tokens == 3000 and usage.output_tokens == 100
    assert 0 < usage.cost_usd < 0.001


def test_generate_reports_edit(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")

    def runner(cmd, **kwargs):  # type: ignore[no-untyped-def]
        (tmp_path / "a.py").write_text("x = 2\n")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"subtype": "success", "usage": {}}), "")

    gen = GrokBuildEngine(binary="grok", runner=runner).generate(_request(tmp_path))
    assert gen.format_ok


def test_generate_unchanged_is_format_failure(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")

    def runner(cmd, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"subtype": "error_max_turns", "usage": {}}), "")

    gen = GrokBuildEngine(binary="grok", runner=runner).generate(_request(tmp_path))
    assert not gen.format_ok and gen.format_error == "error_max_turns"


def test_resolve_worker_default_and_override(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import pytest

    from roop.engines.grok_engine import resolve_worker

    monkeypatch.delenv("ROOP_WORKER", raising=False)
    assert resolve_worker("") == "grok"
    assert resolve_worker("aider") == "aider"
    monkeypatch.setenv("ROOP_WORKER", "aider")
    assert resolve_worker("") == "aider"
    assert resolve_worker("grok") == "grok"
    with pytest.raises(ValueError):
        resolve_worker("other")
