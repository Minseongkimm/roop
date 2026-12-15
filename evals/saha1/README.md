# Roop eval saha1 (real repo)

First real-repo trial: the worker gets a full copy of saha_new (React Native + TypeScript, ~31k lines,
312 files, commit 60b4c45) and works on offline-testable utils. Hidden tests in `golden/` use node:test;
TypeScript is loaded with the tsx loader. References are for oracle checks only and are never given to the worker.

| id | category | what |
|---|---|---|
| refactor-list-cache | refactor (4 files) | one generic `createListCache` for the expert/partner/chat list caches, API and behavior unchanged |
| bug-payment-date | bug | `formatPaymentDate` labels by elapsed 24h instead of calendar day ("오늘" for last night) |
| feature-retry-options | feature | `withRetry`/`withSupabaseRetry` options object with `shouldRetry`/`onRetry`, positional calls kept |

Box setup (outside the repo):
- `npm i -g tsx` (prefix ~/.local), and in the `roop-blind-strict` profile of ~/.grok/sandbox.toml and
  ~/.grok-blind/sandbox.toml: `read_only = ["/home/box/.local/lib/node_modules", "/home/box/.local/bin"]`.
- saha_new cloned at /workspace/saha_new (the manifest fixture is that absolute path; .git and node_modules are skipped).
- `tsx --test` does not work in the sandbox (its IPC socket is blocked), so the verify command is
  `node --import <tsx loader> --test`.

Golden asserts carry the assertion source line as their message, the same signal a Python traceback gives.
Each hidden test fails on the untouched repo (refactor: only the structure check fails) and passes with `reference/`.

Run (cheap, base model only):

```
.venv/bin/python -m roop.cli eval overnight --project <dir> --suite evals/saha1/manifest.json \
  --base-model qwen/qwen4-35b-a3b --no-fallback --max-cost-usd 0.25 \
  --lessons-path <dir>-lessons.jsonl --rules-path <dir>-rules.jsonl
```
