#!/bin/bash
# Usage: compare_workers.sh aider|grok [extra eval args]. Same 5 tasks, same retry rules, no lessons/rules.
set -euo pipefail
cd "$(dirname "$0")/.."
W="$1"; shift
OUT="${CMP_DIR:-$HOME/roop-runs/cmp}/$W"
rm -rf "$OUT"
args=()
for t in email-normalize audit-fields waitlist-promote refactor-pricing import-legacy; do args+=(--task "$t"); done
.venv/bin/python -m roop.cli eval overnight \
  --project "$OUT" --suite evals/v3/manifest.json --split heldout \
  --base-model qwen/qwen4-35b-a3b --base-url https://openrouter.ai/api/v1 --base-key-env OPENROUTER_API_KEY \
  --no-fallback --max-attempts 3 --attempt-timeout 600 --max-cost-usd 0.30 \
  --no-lessons --no-rules --worker "$W" "${args[@]}" "$@"
