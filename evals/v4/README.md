# Roop eval v4

Harder than v3 (which is saturated at 30/30): a messier shop service in `fixture/src` with
duplicated helpers, a god function and a few planted bugs. 15 tasks, hidden tests in `golden/`
(copied into the worker worktree only at verify time). References are for oracle checks only and
are never given to the worker.

| category | tasks |
|---|---|
| refactor (6) | extract-money-module, shared-quantity-check, dedupe-report-totals, rename-customer-id, split-place-order, extract-receipt-module |
| bug hunt (3) | bug-stock-leak, bug-refund-rounding, bug-loyalty-points |
| performance (1) | perf-top-customers (timing test) |
| feature, 3+ files (2) | feature-backorders, feature-bundles |
| very hard (3) | tax-allocation, multi-currency, order-amend |

Refactor tasks keep a characterization test of today's exact behavior plus structural checks
(AST/source), so "green but not refactored" fails. `difficulty` is `medium` or `hard` only because the
night summary breaks down just easy/medium/hard; `category` in the manifest is extra metadata.

Regenerate goldens, references and `manifest.json`:

```
python3 evals/v4/build_suite.py
```

Run once (cheap, base model only):

```
.venv/bin/python -m roop.cli eval overnight --project <dir> --suite evals/v4/manifest.json \
  --base-model qwen/qwen4-35b-a3b --no-fallback --max-cost-usd 0.50
```
