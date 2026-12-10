#!/bin/zsh
# Paid overnight eval. Reads OPENROUTER_API_KEY from the environment and never prints it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${OPENROUTER_API_KEY:-}" ]; then
  echo "OPENROUTER_API_KEY is unset" >&2
  exit 1
fi
echo "OPENROUTER_API_KEY is set"

# Default worker is Grok Build; Aider only when --worker aider / ROOP_WORKER=aider is requested.
if [ "${ROOP_WORKER:-grok}" = "aider" ] || [[ " $* " == *" --worker aider "* ]]; then
  if [ -x .venv-aider/bin/aider ] || command -v aider >/dev/null 2>&1; then
    echo "worker: aider (available)"
  else
    echo "aider is missing" >&2
    exit 1
  fi
elif command -v grok >/dev/null 2>&1 || [ -x "$HOME/.local/bin/grok" ]; then
  echo "worker: grok (available)"
else
  echo "grok is missing (install: curl -fsSL https://x.ai/cli/install.sh | bash)" >&2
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
