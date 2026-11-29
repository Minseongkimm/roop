#!/bin/zsh
# Paid overnight eval. Reads OPENROUTER_API_KEY from the environment and never prints it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${OPENROUTER_API_KEY:-}" ]; then
  echo "OPENROUTER_API_KEY is unset" >&2
  exit 1
fi
echo "OPENROUTER_API_KEY is set"

if [ -x .venv-aider/bin/aider ]; then
  echo "aider is available"
elif command -v aider >/dev/null 2>&1; then
  echo "aider is available"
else
  echo "aider is missing" >&2
  exit 1
fi

if curl -sf http://127.0.0.1:11434/api/tags >/dev/null; then
  echo "ollama is up"
else
  echo "ollama is down" >&2
  if [ "${1:-}" = "--ollama-first" ]; then
    exit 1
  fi
fi

mkdir -p "$HOME/roop-runs/overnight"
.venv/bin/python -m roop.cli eval overnight \
  --project "$HOME/roop-runs/overnight" \
  --split heldout \
  --base-model qwen/qwen3-coder \
  --base-url https://openrouter.ai/api/v1 \
  --base-key-env OPENROUTER_API_KEY \
  --fallback-model moonshotai/kimi-k2.7-code \
  --fallback-base-url https://openrouter.ai/api/v1 \
  --fallback-key-env OPENROUTER_API_KEY \
  --max-attempts 3 \
  --attempt-timeout 600 \
  --max-cost-usd 5 \
  "$@"
.venv/bin/python scripts/summarize.py "$HOME/roop-runs/overnight/results.jsonl"
