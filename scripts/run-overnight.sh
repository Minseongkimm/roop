#!/bin/zsh
# Paid overnight eval. Reads OPENROUTER_API_KEY from the environment and never prints it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${OPENROUTER_API_KEY:-}" ]; then
  echo "OPENROUTER_API_KEY is unset" >&2
  exit 1
fi
echo "OPENROUTER_API_KEY is set"

if command -v grok >/dev/null 2>&1 || [ -x "$HOME/.local/bin/grok" ]; then
  echo "worker: grok (available)"
else
  echo "grok is missing (install: curl -fsSL https://x.ai/cli/install.sh | bash)" >&2
  exit 1
fi

mkdir -p "$HOME/roop-runs/overnight"
# Lessons stay on unless the caller passes --no-lessons.
.venv/bin/python -m roop.cli eval overnight \
  --project "$HOME/roop-runs/overnight" \
  --suite evals/v3/manifest.json \
  --split heldout \
  --base-model qwen/qwen4-35b-a3b \
  --base-url https://openrouter.ai/api/v1 \
  --base-key-env OPENROUTER_API_KEY \
  --no-fallback \
  --max-attempts 3 \
  --attempt-timeout 600 \
  --max-cost-usd 5 \
  "$@"
.venv/bin/python scripts/summarize.py "$HOME/roop-runs/overnight/results.jsonl"
