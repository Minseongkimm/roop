# Worker comparison: Aider vs Grok Build (same model)

Same model (`qwen/qwen4-35b-a3b`, OpenRouter), same 5 v3 tasks, same retry rules (3 attempts, 600s, no
lessons, no rules, no fallback). Only the worker differs. (History: the Aider worker has since been removed from Roop.)
Tasks: email-normalize (easy), audit-fields, waitlist-promote (medium), refactor-pricing, import-legacy (hard).
Grok Build setup: `grok-config.toml` here, `grok` on PATH (or `ROOP_GROK`).

| Worker | Passed | First try | Wall time (5 tasks) | Cost (OpenRouter key delta) |
| --- | --- | --- | --- | --- |
| Aider | 3/5 | 1/5 | 10m07s (~121s/task) | $0.029 |
| Grok Build, 8k output cap | 3/5 | 3/5 | 7m30s (~90s/task) | $0.101 |
| Grok Build, 32k output cap | 5/5 | 5/5 | 5m18s (~64s/task) | $0.046 |

Notes:
- The 8k run failed refactor-pricing and import-legacy with `max_tokens_truncation`: the model's tool call
  (writing a whole file) was cut off, the turn ended with an error, and no file changed. Raising
  `max_completion_tokens` to 32768 fixed it. The tool-call JSON itself was never malformed.
- Aider failures: format (no usable edit) x2, exceptions x3, assertion x3, build x1. The 32k Grok run is a second
  run on the same 5 tasks after the config fix, so it is not a blind result.
- Costs in the per-attempt logs are token-based estimates and undercount about 6x; the table uses the
  OpenRouter `/key` usage delta. n=5: a signal, not a benchmark.
- Grok Build cannot set OpenRouter provider routing, so "no provider fallback" is not enforced for it.

## Full 30-task run (Grok Build, 32k cap)

30/30 passed, 28/30 first try, avg 110s/task, cost ~$0.42 (OpenRouter /key delta). Aider baseline: 26/30, 18/30 first try. Retries: recurring-expand (build, 2 attempts), import-legacy (scope+format, 3 attempts).

## Grok Build tips re-measure (same 5 tasks, 3 attempts, no lessons/rules)

Tips: fixed rules in `~/.grok/rules/roop-worker.md` (repo copy `config/grok-rules/`, confirmed loaded by `grok inspect`),
4-part prompt (what / files / out of scope / done = test command), `--no-subagents` + Agent tool denied,
`--effort low`.

| Run | Passed | First try | Wall time | Cost (key delta) | Avg input tok/task | Avg output tok/task | Avg model turns/task |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline (32k cap) | 5/5 | 5/5 | 5m18s (64s/task) | $0.046 | 221k | 14.9k | 12.2 |
| Tips run 1 | 4/5 | 4/5 | 14m40s (126s/task) | ~$0.069 | 221k | 23.2k | ~14 |
| Tips run 2 (after fix) | 5/5 | 5/5 | 1m54s (22s/task) | ~$0.030 | 132k | 3.3k | 8.8 |

Run 1 failed import-legacy: the golden test writes `legacy.csv` into the project root, and Roop treats that stray file as a
scope violation. The new rule "Done means the test command passes. Run it before you finish" pushed the worker to run the
tests itself. The same stray file also cost the 30-task run one attempt. Fix: dropped that sentence and added "do not leave
scratch files" to the out-of-scope line. `--effort low` needs the `reasoning_efforts` list in the model config (added to the
box config); without it the flag is ignored. Costs include ~$0.002 of effort probes. Whole experiment ~$0.10 of $0.15.
n=5, one run each: indicative only.

## Full 30-task run with tips (d26be8b)

30/30 passed, 29/30 first try, avg 68s/task, cost ~$0.26 (OpenRouter /key delta). Baseline grok30: 30/30, 28/30, 110s, $0.42. Retry: coupon-stack (format, 2 attempts).

## Trimmed worker rules + ruff lint check (lint30)

Dropped the "edit only editable files" and "keep the change minimal" bullets from `~/.grok/rules/roop-worker.md` (the harness already enforces them). Added a ruff check (`--select E9,F63,F7,F821,F822,F823 --no-cache`) on the .py files each attempt changed, after the build check; failures are fed back as build failures. Same setup as tips30.

30/30 passed, 30/30 first try, avg 13s/task, cost ~$0.144 (OpenRouter /key delta; run_state recorded $0.132 before billing settled). Avg tokens/task: 107k in, 2.0k out (tips30: 154k, 8.2k). Ruff flagged no task. One run, and the speed gap may be provider load, so treat the gain as indicative.
