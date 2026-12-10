# Roop

An overnight coding-loop **harness**. Roop orchestrates the work, Grok Build (headless, default worker) writes the patch, and a deterministic test suite decides pass or fail. There is no LLM judge.

Caps: **3 attempts**, **600 seconds** each. The overnight script uses `qwen/qwen4-35b-a3b` on OpenRouter with `--no-fallback`.

## How it works

```mermaid
flowchart TD
  T[Task + golden tests] --> R[Roop orchestrator]
  R -->|prompt, rules, lessons, checklist| W[Grok Build worker]
  W -->|patch in a worktree| V[Verifier: run tests]
  V -->|pass| Done[Accept + record lesson]
  V -->|fail| F[Targeted feedback]
  F -->|classify pattern, update lessons and rules| R
  F -->|retry from the best attempt so far| W
```

The verifier is deterministic: it runs the golden tests and uses exit codes. Edits outside the task's editable files are reverted, so changing a test can never count as a pass.

## Self-improving failure loop

Every failure is meant to make the next attempt — and later tasks — better, not just this one run.

1. **Targeted feedback** — the next prompt includes the failing test, the actual returned value, and the input that broke it.
2. **Retry from the best attempt** — a worse rewrite is discarded; retries start from the strongest tree so far.
3. **Soft guards** — a retry that changes more than `--max-diff-lines` (default 80) or creates a new file over `--max-new-file-lines` (default 200) is asked once to shrink. If it is still oversized, Roop keeps the shorter tree and runs the tests. It never leaves an empty tree.
4. **Lessons** — what failed and what fixed it is stored in `~/.roop/lessons.jsonl` (on by default; `--no-lessons` to disable) and can be injected into later prompts.
5. **Failure-pattern rules** — a deterministic classifier maps failures to task-independent patterns (`boundary_edge`, `hidden_convention`, and others). After `--rule-min-occurrences` distinct tasks (default 2), the pattern is promoted to a global rule in `~/.roop/rules.jsonl` and injected into every later first-attempt prompt (at most 5 rules, 900 characters). Inspect with `roop rules seed` and `roop rules show`.
6. **Edge-case checklist** — boundary-ish phrases are pulled from the task spec, with no model involved. Disable with `--no-checklist`.
7. **API stall watchdog** — a worker that prints nothing for `--stall-seconds` (default 120) is killed and the attempt is retried once. The stall is logged as `api_stall` and is not counted as an attempt. It is never promoted into a code rule.
8. **Morning report** — first-pass vs eventual scores, cost, unsolved tasks, new lessons, patterns, promoted rules, and infra events.

## Results

Worker: `qwen/qwen4-35b-a3b` via OpenRouter, `--no-fallback`, 3 attempts / 600s. Costs are OpenRouter `/key` usage deltas. Aider logs $0 for this model because it has no price table.

| Run | Score | First pass | Time | Cost |
| --- | --- | --- | --- | --- |
| v3 suite (30 tasks, easy / medium / hard) | **26/30** (87%) | 18/30 (60%) | 38m 32s, **~77s/task** | $0.4633 |
| The 4 v3 failures, after harness fixes | **4/4** | 1 first try; the rest on attempt 2 | three short reruns | $0.0424 + $0.0335 + $0.0187 |
| Probe suite (8 varied tasks) | **8/8** | 6/8 | one API stall, then a pass | $0.0145 |
| v3 suite, Grok Build worker (same model) | **30/30** | 28/30 | ~110s/task | $0.42 |

The feedback loop recovered 8 of the 12 first-pass misses on the v3 suite. The four remaining tasks (`audit-fields`, `refactor-pricing`, `waitlist-promote`, `import-legacy`) were rerun after harness changes (richer feedback, soft guards) and all passed. On the probe, `rate-limiter` missed a boundary and was fixed on attempt 2; `feature-top-words` hung once on the API and passed on the retry.

Cumulative OpenRouter usage on this key after these runs is about **$2.45**, including earlier experiments. The in-repo test suite is **216** tests.

**Caveat:** I authored these eval tasks. This is not a public leaderboard, and Roop has not yet been run overnight on an independent real repository.

## Quickstart

Python 3.11+. The default worker is Grok Build (`grok` on `PATH`, custom model in `~/.grok/config.toml`, see `evals/compare/grok-config.toml`: 32k output cap). Choose Aider again with `--worker aider` or `ROOP_WORKER=aider` (`aider` on `PATH`, or `.venv-aider/bin/aider`). Set `OPENROUTER_API_KEY` in the environment; never commit it or print it.

The measured loop lives on the `roop-measure` branch ([draft PR #9](https://github.com/Minseongkimm/roop/pull/9)). `main` is behind.

```bash
git clone https://github.com/Minseongkimm/roop.git
cd roop
git checkout roop-measure
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
make check                  # 216 tests
```

Overnight eval (v3 suite, qwen4, no fallback, $5 cap) is `scripts/run-overnight.sh`. For a smaller smoke run:

```bash
.venv/bin/python -m roop.cli eval overnight \
  --project "$HOME/roop-runs/probe" \
  --suite evals/probe/manifest.json \
  --split heldout \
  --base-model qwen/qwen4-35b-a3b \
  --base-url https://openrouter.ai/api/v1 \
  --base-key-env OPENROUTER_API_KEY \
  --no-fallback \
  --max-attempts 3 \
  --attempt-timeout 600 \
  --max-cost-usd 0.10
```

Inspect accumulated rules with `roop rules show`. A launchd template is written by `roop schedule-plist` (it does not `launchctl load`).

## Built with Grok Build & Grok Bot

Roop is developed with Grok Bot and Grok Build cloud agents. Grok Build opened [PR #3](https://github.com/Minseongkimm/roop/pull/3) and [PR #6](https://github.com/Minseongkimm/roop/pull/6). The current loop lives on `roop-measure`, [draft PR #9](https://github.com/Minseongkimm/roop/pull/9).

## Local agent

The original on-device loop is still here: analyze a repo, enqueue tasks, and run `tick` / `night` against local Ollama. Writes stay under `.agent/**` plus each task's `allow_paths`. Model claims are not treated as truth — the verifier uses exit codes.

```bash
# optional local model
ollama pull qwen2.5-coder:7b
roop doctor --path /path/to/app
roop analyze /path/to/app
roop enqueue "fix free-message gate" \
  --feature chat --allow-paths ".agent/**" --verify "python3 -m pytest -q" \
  --db /path/to/app/.agent/roop-tasks.sqlite3
roop tick --execute --project /path/to/app --db /path/to/app/.agent/roop-tasks.sqlite3
roop night --dry-run --project /path/to/app --db /path/to/app/.agent/roop-tasks.sqlite3
```

## Layout

```text
src/roop/
  engines/          # retry loop, Grok Build / Aider workers, feedback, lessons, rules
  eval/             # suites, overnight runner, morning report
  orchestrator/     # task queue + tick loop
  verifier/         # deterministic checks
  analyze/ context/ executor/ memory/ scheduler/ harness/ adapters/
evals/v3/           # 30-task suite
evals/probe/        # 8-task probe
scripts/run-overnight.sh
```

MIT license.
