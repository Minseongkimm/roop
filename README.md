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

## Blind evaluation and worker limits

Since 2026-12-14 the eval runs **blind** by default: the golden tests sit in the worker's workdir only while grading. The Grok Build worker runs in the `roop-blind-strict` sandbox, which lets it read only its task workdir and hides the golden tests, reference solutions, old runs and `/tmp`. The worker is told that the hidden tests are unavailable.

- **Fewer tools** — tools the worker never used are denied, leaving 9 per turn. The first-call prompt dropped from about 10.7k to about 5.0k tokens.
- **Lint** — changed Python files go through `ruff`; a lint failure counts as a failed attempt and is fed back.
- **Worker rules** — a short fixed rules file (`config/grok-rules/roop-worker.md`).
- **No git** — git is denied to the worker; the harness owns the tree.
- **Retry context** — a retry gets the failure output, the diff already on disk and the file paths.
- **Sanitized feedback** — hidden-test paths, `file:line` locations and test source are removed from the retry feedback and the shown test command. Test names, assertion messages and expected/actual values stay.
- **Loop guard** — a retry session stops after 5 turns without an edit, or when the same tool call repeats 3 times. It is restarted fresh at most once, with a summary.

## Results

Worker: `qwen/qwen4-35b-a3b` via OpenRouter, `--no-fallback`, 3 attempts / 600s. Costs are OpenRouter usage deltas.

| Run | Score | First pass | Time | Cost |
| --- | --- | --- | --- | --- |
| v3 suite (30 tasks), Grok Build worker | **30/30** | 28/30 | ~110s/task | $0.42 |
| v3 suite with trimmed rules + ruff lint | **30/30** | 30/30 | 13s/task | $0.14 |
| v4 suite (15 harder tasks), blind | **15/15** | 13/15 | 15m 15s, ~61s/task | $0.1304 |
| saha1, real repo saha_new (refactor, bug, feature) | **5/6** | 5/6 | 34s/task | $0.141 billed, all runs |
| saha1 after loop guard | **5/6** | 5/6 | 37s/task | $0.072 billed; retry tokens 347k → 100k |
| saha1 after sanitized feedback (2 runs) | 5/6 | 5/6 | retries ~3 min | $0.088 billed; retry tokens → 31k |
| saha2, real repo (bug, feature) | **2/2** | 2/2 | — | — |

On the real repo, bug fixes and feature additions passed on the first try. The refactor (`refactor-list-cache`) passed on the first try in about half of the runs. **No retry ever fixed a failed refactor**: the worker made no useful edit, and after sanitizing, retry responses were cut off at the output limit. The loop guard and sanitizing removed the test hunting and cut retry tokens, but did not raise the pass rate.

Earlier results (v3 with the past Aider worker, the probe suite) are in `docs/HISTORY.md`. The in-repo test suite is **233** tests.

**Caveat:** I authored these eval tasks, including the hidden tests for saha_new. The real-repo sample is small (5 tasks), and Roop has not yet been run overnight on an independent real repository.

## Quickstart

Python 3.11+. The default worker is Grok Build (`grok` on `PATH`, custom model in `~/.grok/config.toml`, see `evals/compare/grok-config.toml`: 32k output cap). Set `OPENROUTER_API_KEY` in the environment; never commit it or print it.

The measured loop lives on the `roop-measure` branch ([draft PR #9](https://github.com/Minseongkimm/roop/pull/9)). `main` is behind.

```bash
git clone https://github.com/Minseongkimm/roop.git
cd roop
git checkout roop-measure
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
make check                  # 233 tests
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
  engines/          # retry loop, Grok Build worker, feedback, lessons, rules
  eval/             # suites, overnight runner, morning report
  orchestrator/     # task queue + tick loop
  verifier/         # deterministic checks
  analyze/ context/ executor/ memory/ scheduler/ harness/ adapters/
evals/v3/           # 30-task suite
evals/v4/           # 15 harder tasks
evals/saha1/        # real-repo suite on saha_new (refactor, bug, feature)
evals/saha2/        # 2 small real-repo tasks
evals/probe/        # 8-task probe
config/grok-rules/  # fixed worker rules
scripts/run-overnight.sh
```

MIT license.
