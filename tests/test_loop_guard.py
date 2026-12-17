import json
import subprocess
from pathlib import Path

from roop.engines.base import EngineRequest
from roop.engines.grok_engine import (
    GIT_DENY,
    GrokBuildEngine,
    build_grok_command,
    parse_grok_result,
)
from roop.engines.loop_guard import (
    NO_EDIT_TURNS,
    REPEAT_CALLS,
    LoopGuard,
    StreamWatcher,
    call_key,
    scan,
)
from roop.engines.proc import WatchStopped, run_process_group
from roop.engines.retry_loop import attempt_diff, build_retry_prompt


def _grep(pattern: str) -> dict[str, object]:
    return {"name": "grep", "arguments": json.dumps({"pattern": pattern})}


def _edit() -> dict[str, object]:
    return {"name": "search_replace", "arguments": json.dumps({"file_path": "a.ts"})}


def test_no_edit_turns_stop() -> None:
    guard = LoopGuard()
    stops = [guard.feed([_grep(f"p{i}")]) for i in range(NO_EDIT_TURNS)]
    assert stops[:-1] == [None] * (NO_EDIT_TURNS - 1)
    assert stops[-1] is not None and stops[-1].turn == NO_EDIT_TURNS and "without a file edit" in stops[-1].reason


def test_edit_resets_idle_and_final_answer_not_counted() -> None:
    guard = LoopGuard()
    for i in range(NO_EDIT_TURNS - 1):
        assert guard.feed([_grep(f"p{i}")]) is None
    assert guard.feed([_edit()]) is None
    assert guard.feed([]) is None  # text-only final answer
    for i in range(NO_EDIT_TURNS - 1):
        assert guard.feed([_grep(f"q{i}")]) is None


def test_same_call_three_times_stops_even_with_edits() -> None:
    guard = LoopGuard()
    stop = None
    for _ in range(REPEAT_CALLS):
        stop = guard.feed([_grep("same"), _edit()]) or stop
    assert stop is not None and "same grep call 3 times" in stop.reason


def test_call_key_ignores_description_and_key_order() -> None:
    a = call_key("run_terminal_command", json.dumps({"command": "ls", "description": "x"}))
    b = call_key("run_terminal_command", {"description": "y", "command": "ls"})
    assert a == b != call_key("run_terminal_command", {"command": "ls -la"})


def test_scan_chat_history(tmp_path: Path) -> None:
    log = tmp_path / "chat_history.jsonl"
    rows = [{"type": "system", "content": "s"}] + [
        {"type": "assistant", "content": "", "tool_calls": [_grep(f"p{i}")]} for i in range(8)
    ]
    log.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    stop, guard = scan(log)
    assert stop is not None and stop.turn == NO_EDIT_TURNS
    assert guard.looked_at[0] == "grep p0"


def _stream(turns: list[list[dict[str, object]]]) -> bytes:
    lines: list[str] = []
    for calls in turns:
        lines.append(json.dumps({"type": "usage", "usage": {"input_tokens": 100, "output_tokens": 5}}))
        for call in calls:
            args = json.loads(str(call["arguments"]))
            lines.append(json.dumps({"type": "tool_call", "toolName": call["name"], "rawInput": args}))
    return ("\n".join(lines) + "\n").encode()


def test_stream_watcher_stops_when_next_turn_starts() -> None:
    watcher = StreamWatcher()
    out = _stream([[_grep("same")]] * REPEAT_CALLS)
    assert watcher(out) is False  # the third turn is still open
    out += _stream([[_grep("other")]])
    assert watcher(out) is True and watcher.stop is not None and watcher.stop.turn == REPEAT_CALLS


def test_parse_sums_usage_of_killed_stream() -> None:
    usage, error = parse_grok_result(_stream([[_grep("a")], [_grep("b")]]).decode(), "qwen/qwen4-35b-a3b")
    assert usage.input_tokens == 200 and usage.output_tokens == 10 and error == "killed"


def test_parse_end_event() -> None:
    end = {"type": "end", "stopReason": "end_turn", "usage": {"input_tokens": 7, "output_tokens": 3}}
    usage, error = parse_grok_result(json.dumps(end), "qwen/qwen4-35b-a3b")
    assert (usage.input_tokens, usage.output_tokens, error) == (7, 3, "")
    usage, error = parse_grok_result(json.dumps({**end, "stopReason": "max_turns"}), "qwen/qwen4-35b-a3b")
    assert error == "max_turns"


def test_command_denies_git_and_streams(tmp_path: Path) -> None:
    request = EngineRequest(prompt="p", editable_files=("a.ts",), test_command="t", workdir=tmp_path)
    command = build_grok_command(request, binary="grok", model="m", max_turns=25)
    assert command[command.index("--deny") + 1] == GIT_DENY
    assert command[command.index("--output-format") + 1] == "streaming-json"


def test_watch_kills_process() -> None:
    try:
        run_process_group(["sh", "-c", "echo go; sleep 30"], timeout=20, watch=lambda out: b"go" in out)
    except WatchStopped as exc:
        assert "go" in exc.stdout
    else:
        raise AssertionError("watch did not stop the process")


def test_retry_restarts_once_with_summary_then_records(tmp_path: Path) -> None:
    (tmp_path / "a.ts").write_text("old\n")
    prompts: list[str] = []

    def runner(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        prompts.append(cmd[cmd.index("-p") + 1])
        out = _stream([[_grep("x")]] * REPEAT_CALLS + [[]])
        assert kwargs["watch"](out)
        raise WatchStopped(out.decode(), "")

    engine = GrokBuildEngine(binary="grok", runner=runner)
    request = EngineRequest(prompt="task", editable_files=("a.ts",), test_command="t", workdir=tmp_path, is_retry=True)
    generation = engine.generate(request)
    assert len(prompts) == 2  # first session + one fresh restart, no more
    assert "stopped by the harness" in prompts[1] and "grep x" in prompts[1]
    assert not generation.format_ok and generation.format_error.startswith("loop_stop")
    assert generation.input_tokens == 2 * 100 * (REPEAT_CALLS + 1)


def test_first_attempt_is_not_watched(tmp_path: Path) -> None:
    (tmp_path / "a.ts").write_text("old\n")

    def runner(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert "watch" not in kwargs
        (tmp_path / "a.ts").write_text("new\n")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"type": "end", "usage": {}}), "")

    engine = GrokBuildEngine(binary="grok", runner=runner)
    request = EngineRequest(prompt="task", editable_files=("a.ts",), test_command="t", workdir=tmp_path)
    assert engine.generate(request).format_ok


def test_attempt_diff_and_retry_prompt_carry_previous_diff() -> None:
    diff = attempt_diff({"a.ts": b"x\n"}, {"a.ts": b"y\n"}, ("a.ts",))
    assert diff.startswith("--- a.ts") and "-x" in diff and "+y" in diff
    from roop.engines.retry_loop import AttemptRecord

    record = AttemptRecord(
        index=0, engine="e", temperature=0.0, passed=False, kind="assertion", failing_tests=("t1",),
        changes="a.ts: +1 -1", cause="c", excerpt="boom", locked_reverted=(), fresh_start=False, elapsed_seconds=1.0,
    )
    prompt = build_retry_prompt("spec", [record], fresh_start=False, previous_diff=diff)
    assert "Diff of the files on disk now" in prompt and "+y" in prompt
    assert "Diff of the files" not in build_retry_prompt("spec", [record], fresh_start=True, previous_diff=diff)
