#!/usr/bin/env bash
# Synthetic GLM dev run without Docker/HF: starts serve.py on the host
# (WSL) against OpenRouter GLM-5.2 and drives it with scripts/fake_eval.py.
# DEV ONLY -- synthetic instruction, no score, never submittable output.
# Requires OPENROUTER_API_KEY in env or as an export line in ~/.bashrc
# (value never printed). Optional: MAX_OUTPUT_TOKENS=... bash scripts/fake_run.sh
set -u
SRC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$SRC" || exit 9
if [ -z "${OPENROUTER_API_KEY:-}" ] && [ -f "$HOME/.bashrc" ]; then
  _line="$(grep -m1 -E '^[[:space:]]*(export[[:space:]]+)?OPENROUTER_API_KEY=' "$HOME/.bashrc" || true)"
  [ -n "$_line" ] && eval "$_line"; unset _line
fi
[ -n "${OPENROUTER_API_KEY:-}" ] || { echo "error: OPENROUTER_API_KEY not set" >&2; exit 2; }
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || { echo "error: uv not on PATH" >&2; exit 2; }
mkdir -p /tmp/lm-fake
if [ ! -x /tmp/lm-venv/bin/python ]; then
  uv venv --python 3.12 /tmp/lm-venv >/dev/null 2>&1
  uv pip install --python /tmp/lm-venv/bin/python -r requirements.txt >/dev/null 2>&1
fi
rm -rf /tmp/lm-fake/app
mkdir -p /tmp/lm-fake/app
cat > /tmp/lm-fake/app/inputs.md <<'EOF'
# Given data
- Service load on footing: P = 720 kN
- Footing plan area: A = 4.0 m^2
- Allowable bearing pressure: qa = 200 kPa
Bearing demand q = P / A.
EOF
export MODEL_BASE_URL="https://openrouter.ai/api/v1"
export MODEL_API_KEY="$OPENROUTER_API_KEY"
export MODEL_NAME="z-ai/glm-5.2"
export PORT=18765
export LEDGERMESH_DONE_GATE=hard
export LM_MAX_INPUT_TOKENS="${LM_MAX_INPUT_TOKENS:-150000}"
export LM_EARLY_WRITE_TURNS="${LM_EARLY_WRITE_TURNS:-6}"
export LM_STOP_NO_WRITE_TURNS="${LM_STOP_NO_WRITE_TURNS:-12}"
export LM_VERIFY_BY_TURNS="${LM_VERIFY_BY_TURNS:-8}"
export LM_APPEND_ONLY_PREFIX="${LM_APPEND_ONLY_PREFIX:-1}"
/tmp/lm-venv/bin/python serve.py > /tmp/lm-fake/serve.log 2>&1 &
SRV=$!
sleep 4
if ! kill -0 "$SRV" 2>/dev/null; then echo "SERVER_DIED"; tail -20 /tmp/lm-fake/serve.log; exit 4; fi
echo "server up pid=$SRV; running fake evaluator (GLM loop, synthetic task)..."
timeout 1000 /tmp/lm-venv/bin/python scripts/fake_eval.py 2>&1 | tail -5
kill "$SRV" 2>/dev/null || true
echo "===== app files ====="
find /tmp/lm-fake/app -type f | sort
echo "===== serve.log (verify/gate lines) ====="
grep -E "verify_ledger|done-gate|ledgermesh|task:" /tmp/lm-fake/serve.log | head -20
echo "===== report.md head ====="
head -30 /tmp/lm-fake/app/report.md 2>&1
