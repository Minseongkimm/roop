# Worker comparison: Aider vs Grok Build (same model)

Same model (`qwen/qwen4-35b-a3b`, OpenRouter), same 5 v3 tasks, same retry rules (3 attempts, 600s, no
lessons, no rules, no fallback). Only the worker differs. Run with `scripts/compare_workers.sh aider|grok`.
Tasks: email-normalize (easy), audit-fields, waitlist-promote (medium), refactor-pricing, import-legacy (hard).
Grok Build setup: `grok-config.toml` here, `grok` on PATH (or `ROOP_GROK`), `--worker grok` on `roop eval overnight`.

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
