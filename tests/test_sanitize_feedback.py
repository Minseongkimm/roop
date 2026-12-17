from pathlib import Path

from roop.engines.base import EngineRequest
from roop.engines.feedback import sanitize_feedback
from roop.engines.grok_engine import build_grok_command
from roop.engines.retry_loop import AttemptRecord, build_retry_prompt
from roop.engines.roop_engine import task_prompt

NODE_OUTPUT = """✖ partner cache: add/update/remove (2.6ms)
\u2716 failing tests:

test at tests/test_refactor_list_cache.test.ts:2:5156
\u2716 partner cache: add/update/remove (2.6ms)
  AssertionError [ERR_ASSERTION]: failed: assert.equal(partner.isPartnerListFresh(), false);

  true !== false

      at TestContext.<anonymous> (/workspace/run/refactor-list-cache/tests/test_refactor_list_cache.test.ts:86:10)
      at Test.run (node:internal/test_runner/test:1402:25) {
    actual: true,
    expected: false,
  }"""

PY_OUTPUT = """ERROR: test_fmt_money (test_extract_money_module.MoneyModule.test_fmt_money)
Traceback (most recent call last):
  File "/usr/lib/python3.13/unittest/loader.py", line 339, in _get_module_from_name
    __import__(name)
  File "/w/tests/test_extract_money_module.py", line 120, in test_fmt_money
    from src.money import fmt_money
ModuleNotFoundError: No module named 'src.money'
  File "/w/src/money.py", line 3, in fmt_money
    return x"""

TARGETED = """Failing test test_fmt_money:
    def test_fmt_money(self) -> None:
        self.assertEqual(fmt_money(5), "$0.05")
Traceback tail:
ModuleNotFoundError: No module named 'src.money'
What test_fmt_money actually saw:
assertion: self.assertEqual(fmt_money(5), "$0.05")"""


def test_node_output_loses_paths_and_frames_keeps_message_and_values() -> None:
    clean = sanitize_feedback(NODE_OUTPUT)
    assert "test_refactor" not in clean and ".test.ts" not in clean and "test at" not in clean
    assert "at TestContext" not in clean and ":86:10" not in clean
    assert "partner cache: add/update/remove" in clean
    assert "failed: assert.equal(partner.isPartnerListFresh(), false);" in clean
    assert "actual: true" in clean and "expected: false" in clean


def test_python_traceback_drops_test_frame_and_source_keeps_src_frame() -> None:
    clean = sanitize_feedback(PY_OUTPUT)
    assert "test_extract_money_module.py" not in clean
    assert "from src.money import fmt_money" not in clean
    assert "unittest/loader.py" in clean and "__import__(name)" in clean
    assert 'File "/w/src/money.py", line 3' in clean
    assert "ModuleNotFoundError: No module named 'src.money'" in clean


def test_targeted_feedback_drops_test_source() -> None:
    clean = sanitize_feedback(TARGETED)
    assert "def test_fmt_money" not in clean
    assert "Failing test test_fmt_money:" in clean
    assert "ModuleNotFoundError" in clean


def test_retry_prompt_is_sanitized() -> None:
    record = AttemptRecord(
        index=0, engine="e", temperature=0.0, passed=False, kind="assertion", failing_tests=("t",),
        changes="a.ts", cause="c", excerpt=NODE_OUTPUT, locked_reverted=(), fresh_start=False, elapsed_seconds=1.0,
    )
    prompt = build_retry_prompt("spec", [record], fresh_start=False)
    assert "test_refactor_list_cache" not in prompt
    assert "partner cache: add/update/remove" in prompt


def test_shown_test_commands_hide_test_file(tmp_path: Path) -> None:
    command = "TZ=Asia/Seoul node --import /x/loader.mjs --test tests/test_refactor_list_cache.test.ts"
    prompt = task_prompt("desc", ("a.ts",), command)
    assert "test_refactor_list_cache" not in prompt and "node --import /x/loader.mjs --test [hidden test]" in prompt
    request = EngineRequest(prompt=prompt, editable_files=("a.ts",), test_command=command, workdir=tmp_path)
    grok = build_grok_command(request, binary="grok", model="m", max_turns=25)
    assert "test_refactor_list_cache" not in grok[grok.index("-p") + 1]
    py = task_prompt("d", ("a.py",), "python3 -m unittest discover -s tests -p test_money.py -v")
    assert "test_money.py" not in py
