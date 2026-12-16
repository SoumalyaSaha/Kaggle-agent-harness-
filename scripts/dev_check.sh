#!/usr/bin/env bash
# LedgerMesh GLM dev check (LOCAL ONLY -- never submittable).
#
# Builds a temporary copy of this repo declared on the dev model
# openai-compatible/z-ai/glm-5.2 @ https://openrouter.ai/api/v1 and runs
# the kit validate + check stages against it. The committed
# submission.yaml (sponsored model) is NOT touched.
#
# Key handling: reads OPENROUTER_API_KEY from the environment, writes it
# to an env file OUTSIDE the entry ($HOME/lm-dev.env, mode 600), and
# never prints it. Fails immediately if the variable is unset.
#
# Usage (WSL2/Linux, from anywhere):
#   export OPENROUTER_API_KEY=...        # or: WSLENV=OPENROUTER_API_KEY
#   bash scripts/dev_check.sh [--no-smoke]
# PLE_DIR=/path/to/ple-clone bash scripts/dev_check.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEV="${LM_DEV_ENTRY:-$HOME/lm-dev-entry}"
ENV_FILE="${LM_DEV_ENV:-$HOME/lm-dev.env}"
PLE_DIR="${PLE_DIR:-}"
if [ -z "$PLE_DIR" ]; then
  for d in "$HOME/ple" /mnt/d/ple; do
    if [ -d "$d/kit" ]; then PLE_DIR="$d"; break; fi
  done
fi
[ -n "$PLE_DIR" ] && [ -d "$PLE_DIR/kit" ] || {
  echo "error: ple starter clone not found; set PLE_DIR=/path/to/ple" >&2; exit 2; }
# Fallback: load the export line from ~/.bashrc if the variable is unset
# (non-interactive shells do not source .bashrc, and its interactive guard
# would skip exports anyway). Only the OPENROUTER_API_KEY line is evaluated;
# its value is never printed.
if [ -z "${OPENROUTER_API_KEY:-}" ] && [ -f "$HOME/.bashrc" ]; then
  _lm_line="$(grep -m1 -E '^[[:space:]]*(export[[:space:]]+)?OPENROUTER_API_KEY=' "$HOME/.bashrc" || true)"
  if [ -n "$_lm_line" ]; then eval "$_lm_line"; fi
  unset _lm_line
fi
[ -n "${OPENROUTER_API_KEY:-}" ] || {
  echo "error: OPENROUTER_API_KEY is not set in this environment." >&2
  echo "  WSL: export OPENROUTER_API_KEY=... (or pass via WSLENV)." >&2
  echo "  The key is read from env only; it is never committed or printed." >&2
  exit 2; }

export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || { echo "error: uv not on PATH (see HANDOFF.md)" >&2; exit 2; }

rm -rf "$DEV"
mkdir -p "$DEV"
(cd "$SRC" && tar --exclude=.git --exclude='*/__pycache__' --exclude='*.pyc' -cf - .) \
  | (cd "$DEV" && tar -xf -)

# Rewrite ONLY the temporary copy's model declaration for local dev runs.
python3 - "$DEV/submission.yaml" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
t = p.read_text(encoding="utf-8")
t = t.replace("name: ledgermesh", "name: ledgermesh-dev", 1)
t = t.replace("model_api: google-cloud/claude-opus-5-5",
              "model_api: openai-compatible/z-ai/glm-5.2\n"
              "model_base_url: https://openrouter.ai/api/v1", 1)
p.write_text(t, encoding="utf-8")
PY

printf 'MODEL_API_KEY=%s\n' "$OPENROUTER_API_KEY" > "$ENV_FILE"
chmod 600 "$ENV_FILE"

cd "$PLE_DIR"
echo "== kit validate (dev entry: GLM-5.2 via OpenRouter, local only) =="
uv run python -m kit validate "$DEV"
echo "== kit check $* (dev entry) =="
uv run python -m kit check "$DEV" --env-file "$ENV_FILE" "$@"
