#!/usr/bin/env bash
# Gemma tunnel dev eval (LOCAL ONLY -- never submittable artifacts).
# Usage:
#   export GEMMA_BASE_URL=https://<tunnel>.trycloudflare.com/v1
#   bash scripts/dev_gemma_eval.sh --tasks <id> [--trials 1]
# GEMMA_BASE_URL is read from env only; never committed or printed.
set -eu
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEV="${LM_DEV_ENTRY:-$HOME/lm-dev-gemma-entry}"
ENV_FILE="${LM_DEV_ENV:-$HOME/lm-dev-gemma.env}"
[ -n "${GEMMA_BASE_URL:-}" ] || { echo "error: GEMMA_BASE_URL not set" >&2; exit 2; }
PLE_DIR="${PLE_DIR:-}"
if [ -z "$PLE_DIR" ]; then
  for d in "$HOME/ple" /mnt/d/ple; do
    if [ -d "$d/kit" ]; then PLE_DIR="$d"; break; fi
  done
fi
[ -n "$PLE_DIR" ] && [ -d "$PLE_DIR/kit" ] || {
  echo "error: ple starter clone not found; set PLE_DIR=/path/to/ple" >&2; exit 2; }
export PATH="$HOME/.local/bin:$PATH"
rm -rf "$DEV"
mkdir -p "$DEV"
(cd "$SRC" && tar --exclude=.git --exclude='*/__pycache__' --exclude='*.pyc' -cf - .) \
  | (cd "$DEV" && tar -xf -)
python3 - "$DEV/submission.yaml" "$GEMMA_BASE_URL" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
base = sys.argv[2]
t = p.read_text(encoding="utf-8")
t = t.replace("name: ledgermesh", "name: ledgermesh-gemma", 1)
t = t.replace("model_api: google-cloud/claude-opus-5-5",
              "model_api: openai-compatible/gemma-4-26b-a4b-q4\n"
              f"model_base_url: {base}", 1)
# tight governor for dev volume
caps = {"LM_MAX_INPUT_TOKENS": "500000", "LM_EARLY_WRITE_TURNS": "6",
        "LM_STOP_NO_WRITE_TURNS": "30", "LM_VERIFY_BY_TURNS": "4",
        "LM_APPEND_ONLY_PREFIX": "1", "LM_MAX_OUTPUT_TOKENS": "1024",
        "LM_REQUIRE_READ": "1", "LM_CONTEXT_WINDOW": "32768",
        "LM_GATE_REFUSALS": "3", "LM_WRITE_BUDGET_FRAC": "0.60",
        "LM_VERIFY_BUDGET_FRAC": "0.80", "LM_CAP_GRACE_FRAC": "0.20",
        "LM_READ_DEDUP": "1", "LM_BASH_DEDUP": "1",
        "LM_HTTP_TIMEOUT_SEC": "240"}
for k, v in caps.items():
    t, n = re.subn(rf'(?m)^(\s*{k}:\s*)"[^"]*"', rf'\g<1>"{v}"', t)
    if not n:
        t = t.replace('  LEDGERMESH_DONE_GATE: "hard"',
                      f'  LEDGERMESH_DONE_GATE: "hard"\n  {k}: "{v}"', 1)
p.write_text(t, encoding="utf-8")
PY
python3 - "$ENV_FILE" <<'PY'
import os, pathlib, sys
lines = ["MODEL_API_KEY=local-dev"]
# Preserve HF_TOKEN for gated dev-task downloads when the caller exported
# it (never printed, never committed; env file is local-only, mode 600).
tok = os.environ.get("HF_TOKEN", "")
if tok:
    lines.append(f"HF_TOKEN={tok}")
pathlib.Path(sys.argv[1]).write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
chmod 600 "$ENV_FILE"
cd "$PLE_DIR"
echo "== eval/run.py (Gemma tunnel dev entry, local only) =="
uv run python eval/run.py "$DEV" --env-file "$ENV_FILE" "$@"