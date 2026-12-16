#!/usr/bin/env bash
# GLM dev-set eval (LOCAL ONLY -- never submittable artifacts).
#
# Runs eval/run.py from the ple starter clone against the temporary GLM
# entry built by scripts/dev_check.sh. Writes artifacts into that temp
# entry only; never into this repo. Keys are read from the environment
# (or export lines in ~/.bashrc) into an out-of-entry env file and are
# never printed. Dataset contents stay in the kit task cache.
#
# Usage:
#   bash scripts/dev_check.sh                 # once, builds ~/lm-dev-entry
#   bash scripts/dev_eval.sh --tasks <id,id> [--trials 1]
set -eu
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEV="${LM_DEV_ENTRY:-$HOME/lm-dev-entry}"
ENV_FILE="${LM_DEV_ENV:-$HOME/lm-eval.env}"
for v in OPENROUTER_API_KEY HF_TOKEN; do
  if [ -z "${!v:-}" ] && [ -f "$HOME/.bashrc" ]; then
    _line="$(grep -m1 -E "^[[:space:]]*(export[[:space:]]+)?${v}=" "$HOME/.bashrc" || true)"
    [ -n "$_line" ] && eval "$_line"; unset _line
  fi
done
[ -n "${OPENROUTER_API_KEY:-}" ] || { echo "error: OPENROUTER_API_KEY not set" >&2; exit 2; }
[ -n "${HF_TOKEN:-}" ] || { echo "error: HF_TOKEN not set" >&2; exit 2; }
[ -f "$DEV/submission.yaml" ] || {
  echo "error: $DEV not found; run scripts/dev_check.sh first" >&2; exit 2; }
PLE_DIR="${PLE_DIR:-}"
if [ -z "$PLE_DIR" ]; then
  for d in "$HOME/ple" /mnt/d/ple; do
    if [ -d "$d/kit" ]; then PLE_DIR="$d"; break; fi
  done
fi
[ -n "$PLE_DIR" ] && [ -d "$PLE_DIR/kit" ] || {
  echo "error: ple starter clone not found; set PLE_DIR=/path/to/ple" >&2; exit 2; }
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || { echo "error: uv not on PATH" >&2; exit 2; }
command -v harbor >/dev/null || uv tool install harbor==0.20.0 --with websockets >/dev/null 2>&1 || true
python3 - "$ENV_FILE" <<'PY'
import os, pathlib, sys
pathlib.Path(sys.argv[1]).write_text(
    f"MODEL_API_KEY={os.environ['OPENROUTER_API_KEY']}\n"
    f"HF_TOKEN={os.environ['HF_TOKEN']}\n", encoding="utf-8")
PY
chmod 600 "$ENV_FILE"
# Cost discipline for dev runs: tighten the governor in the TEMP entry
# only (committed submission.yaml keeps production caps). Caps cumulative
# input tokens and stops the run if no deliverable is written early.
python3 - "$DEV/submission.yaml" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
t = p.read_text(encoding="utf-8")
caps = {"LM_MAX_INPUT_TOKENS": "250000", "LM_EARLY_WRITE_TURNS": "6",
        "LM_STOP_NO_WRITE_TURNS": "12", "LM_VERIFY_BY_TURNS": "8",
        "LM_APPEND_ONLY_PREFIX": "1"}
for k, v in caps.items():
    t, n = re.subn(rf'(?m)^(\s*{k}:\s*)"[^"]*"', rf'\g<1>"{v}"', t)
    if not n:
        t = t.replace('  LEDGERMESH_DONE_GATE: "hard"',
                      f'  LEDGERMESH_DONE_GATE: "hard"\n  {k}: "{v}"', 1)
p.write_text(t, encoding="utf-8")
PY
cd "$PLE_DIR"
echo "== eval/run.py (GLM dev entry, local only) =="
uv run python eval/run.py "$DEV" --env-file "$ENV_FILE" "$@"
