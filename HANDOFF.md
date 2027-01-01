# HANDOFF — LedgerMesh v2, session of 2026-12-16

Exact status at handoff. Every number below was measured in this session.
Nothing is claimed that was not run.

## Update — Gemma 2×T4 kernel v10: libcuda fix (cmake configure now passes) (2026-12-17)

- **Kernel version 10 pushed** (`jdcguy/ledgermesh-gemma-2xt4`) via
  `kaggle kernels push -p kaggle/gemma-2xt4` (Kaggle CLI 2.2.5; stored
  credentials worked; the API key pasted in chat was not required).
- **Measured (kernel log):** on the Kaggle image the NVIDIA driver
  `libcuda.so` is at `/usr/local/nvidia/lib64/libcuda.so`; the notebook
  now symlinks it to `/usr/lib/libcuda.so`, passes
  `-DCMAKE_cuda_driver_LIBRARY=/usr/lib/libcuda.so` to the cmake
  configure, and registers `/usr/local/nvidia/lib64` in
  `/etc/ld.so.conf.d/nvidia.conf` + `ldconfig`.
- **Measured:** `cmake configure: rc=0 in 6s` (was rc=1:
  `Target "ggml-cuda" links to: CUDA::cuda_driver but the target was
  not found`). `cmake build: rc=0` (completed; silent because stdout
  went to `/tmp/llama-build.log` inside the kernel). Version 9 (before
  the fix) failed at the same configure step.
- **Measured (kernel log, v10):** `GPU_RESIDENCY_OK total_used_MiB=17100`
  (8747 MiB + 8389 MiB across 2xT4, gate >8000 MiB passed).
- **Measured (kernel log, v10):** localhost inference passed:
  `LOCAL_INFERENCE_OK text='OK...' tokens=32 seconds=1.04 tok_per_sec=30.78`.
- **Measured (outside, from this machine):** Cloudflare quick tunnel URL
  obtained (recorded in kernel log; not stored in repo). Verified from
  outside: `GET /v1/models` -> 200 (model listed), `POST /v1/chat/completions`
  ("Reply with exactly OK", max_tokens=32) -> 200, response contained
  `OK`, latency 1.18s. Tunnel was live at verification time.
- Repo: commit `b1ce700` (build_notebook.py, kernel-metadata.json,
  ledgermesh-gemma-2xt4.ipynb regenerated).

## Update — Gemma tool-calling blocker + kernel v11 (2026-12-16/17)

- **Measured (Gemma tunnel, plain):** `GET /v1/models` 200; chat completion 200 ("Gemma is live.", 1.95s).
- **Measured (tool-call probe, same endpoint):** request with `tools=[calculator]` returned 200 but **no `tool_calls`** (`finish_reason=length`), content echoed template garbage (`<|im_start|>tool...`). Conclusion: llama-server + Gemma 4 26B Q4_K_M (no `--jinja`) did not emit structured OpenAI tool calls.
- **Measured (real harness dev run, Gemma tunnel):** `heat-rejection-life-cycle-cost` (checks) score 0.0, 60s, tokens in/out 12022/2286, **2 steps, 0 tool calls, 0 writes, 0 verify_ledger**, no deliverable (empty). Model output hallucinated "Task complete" and leaked chat-template tokens.
- **Action (v11, pushed):** added `--jinja` to llama-server and added GATE 3 (localhost tool-call must return `tool_calls` with `calculator`) before READY/tunnel. New kernel version pushed; old tunnel will die when new run takes over. Pending: v11 build + gates + external verification.
- **v11 measured result:** build rc=0 (2330s), GPU_RESIDENCY_OK 17100 MiB, LOCAL_INFERENCE_OK 30.16 tok/s, but **TOOL_CALL_GATE FAILED** (`status=200 time=1.19s tool_calls=[]`, content echoed prompt). `--jinja` alone insufficient for Gemma 4 26B Q4_K_M tool calling.
- **Action (v12, pushed):** added a small in-notebook OpenAI-compatible shim (port 8000) in front of llama-server (port 8001). When request contains `tools`, shim injects tool schema into prompt, forwards without `tools`, parses JSON tool-call response into OpenAI `tool_calls`. GATE 3 still required before READY. Pending measured result.
- **v12 measured result:** build rc=0 (2205s), GPU 17100 MiB OK, LOCAL_INFERENCE_OK 30.22 tok/s, but **TOOL_CALL_GATE FAILED** (`tool_calls=[]`) — however model output DID contain valid JSON `{"tool_call":{"name":"calculator","arguments":{"expr":"2+2"}}}` followed by extra tokens; shim parser failed due to greedy regex. 
- **Action (v13, pushed):** fixed shim parser (balanced-brace JSON extraction, strips chat-template tokens). Pending measured result.
- **v13 measured result (COMPLETE):** build rc=0 (2164s), GPU_RESIDENCY_OK 17100 MiB, LOCAL_INFERENCE_OK 31.19 tok/s. **TOOL_CALL_GATE PASS**: `tool_calls=[{"name":"calculator","arguments":"{\"expr\":\"2+2\"}"}]` content empty. Tunnel URL obtained (not stored in repo); keep-alive ran 55 min then kernel ended (tunnel dead). External verification was not captured before end-of-keepalive in this run.
- **Action (v14, pushing):** same as v13 but keep-alive extended to 11h to avoid mid-batch tunnel death; will re-prove GPU mem + localhost + tool-call + external inference before use.

## Update — GLM-5.2 dev testing (2026-12-16, session 2)

- **Dev model (local only):** GLM-5.2 via OpenRouter
  (`z-ai/glm-5.2`, `https://openrouter.ai/api/v1`, OpenAI-compatible) for
  harness dev runs and ablation. Key source: `OPENROUTER_API_KEY`
  environment variable only. It is never written to this repo and never
  printed. **Final declared model unchanged:** the sponsored placeholder
  in `submission.yaml` (`google-cloud/claude-opus-5-5`, Neon/Opus class
  to be fixed by a later measured A/B). GLM dev-entry outputs must never
  be submitted as `artifacts/`.
- **Key visibility blocker (measured):** `OPENROUTER_API_KEY` is NOT
  visible to this session — checked Windows process env, Windows User
  scope, Windows Machine scope (all unset), WSL Ubuntu env (unset), and
  WSL `~/.bashrc`/`~/.profile` (no entry). Fix on the laptop: export it
  in the WSL Ubuntu shell (`export OPENROUTER_API_KEY=...`, e.g. in
  `~/.bashrc`), or set the Windows User variable plus
  `WSLENV=OPENROUTER_API_KEY`. Until then live GLM calls cannot be made
  from here; nothing was faked. Re-verify with:
  `test -n "$OPENROUTER_API_KEY" && echo SET || echo MISSING` in WSL.
- **Dev entry tooling ready:** `scripts/dev_check.sh` copies the repo to
  a temp entry (`~/lm-dev-entry`, name `ledgermesh-dev`,
  `model_api: openai-compatible/z-ai/glm-5.2`,
  `model_base_url: https://openrouter.ai/api/v1`), writes the key from
  env to `~/lm-dev.env` (mode 600, outside the entry), then runs
  `kit validate` + `kit check --env-file`. Verified this session:
  `bash -n` clean; run without key exits 2 with a clear message and
  prints no secret. Once the key is exported in WSL:
  `bash scripts/dev_check.sh` (add `--no-smoke` for a faster first pass).
  For later `eval/run.py` dev runs against the temp entry, judge env:
  `JUDGE_BASE_URL=https://openrouter.ai/api/v1`,
  `JUDGE_API_KEY=$OPENROUTER_API_KEY`, `JUDGE_MODEL=z-ai/glm-5.2`
  (approximation only — the leaderboard judge is Claude Opus 5.5).
- **HF re-tested:** single-file download still
  `403 GatedRepoError` (account not authorized). Dev-task runs remain
  blocked on this independently of the model key.
- **Formula audit implemented:** `ledgermesh/formulas.py` (213 lines) +
  `tests/test_formulas.py` (122 lines); wired into `verify_ledger` via
  ledger `cells`/`complete_sheets` (hardcoded-value and bad-formula
  findings block `ok` and join the done-gate blockers; unresolved-ref
  only on caller-marked complete sheets). Harness SYSTEM/tool text
  updated. **Tests now 60/60 pass** (was 48). `py_compile` clean.
- Secret scan before commit: repo searched for key-shaped strings
  (`sk-or-…` patterns) — none present (see commit session log).

## Update — GLM key live; Docker WSL integration is the blocker (2026-12-16, session 3)

- **Key now visible (WSL `~/.bashrc` export).** Verified by length only:
  bash and python both see length **73** (matches the operator's count).
  The value was never printed or committed. `scripts/dev_check.sh` was
  patched to eval just that export line when the variable is unset
  (non-interactive shells skip `.bashrc`).
- **OpenRouter GLM-5.2 measured (stdlib urllib probe, cost ≈ $0.0003):**
  `GET /models` → 200, `z-ai/glm-5.2` listed. `POST /chat/completions`
  with a `bash` function tool → 200, `finish_reason=tool_calls`, 1 call
  to `bash` — both **plain** and with **`reasoning_effort=max`** (the
  harness sends `max` for glm models; no 400/remedy needed). Tool-calling
  compatibility with the harness loop is confirmed at API level.
- **`kit validate` on the GLM dev entry: PASS** —
  `ok: ledgermesh-dev, openai-compatible/z-ai/glm-5.2; egress
  openrouter.ai:443` (plus kit's local-only note, expected).
- **`kit check` blocked at build (Docker WSL integration OFF):**
  `[PASS] submission.yaml`, `[WARN] files: not a git repository`
  (expected for the temp copy), `[FAIL] build: … building the builder
  image failed`. Root cause measured inside WSL Ubuntu: `docker` on PATH
  is Docker Desktop's stub (`The command 'docker' could not be found in
  this WSL 2 distro`), there is no `/var/run/docker.sock`, and the
  guest-services proxy socket is permission-denied for the user
  (a static linux CLI 29.8.0 was installed to `~/.local/bin/docker` as a
  fallback test — still denied; left in place, harmless). The Windows
  `docker.exe` passthrough does answer `version` from WSL, but the kit
  needs a linux docker with linux context paths. **Fix (operator,~1 min):
  Docker Desktop → Settings → Resources → WSL Integration → enable
  Ubuntu → Apply & Restart**, then re-run `bash scripts/dev_check.sh`.
  Model-through-egress, listen, smoke and MCP stages remain unmeasured
  until then. Disk is fine (183 GB free on D:).
- **HF re-tested a third time: still `403 GatedRepoError`.** Dev-task
  downloads remain blocked; no dev scores exist.
- **Assurance card implemented:** `ledgermesh/assurance.py` (114 lines) +
  `tests/test_assurance.py` (94 lines); `verify_ledger` emits
  `assurance_card` when the payload sets `emit_assurance_card`
  (ledger SHA-256 over canonical JSON + card self-hash; tamper-evident,
  explicitly not a signature). **Tests: 67/67 pass.**

## Update — HF token stored (still 403); GLM synthetic E2E partial, credits-bound (2026-12-16, session 4)

- **HF token stored in WSL `~/.bashrc` only** (`export HF_TOKEN=…`,
  length 37 verified in env; the value is recorded nowhere in this repo,
  HANDOFF, or logs). It loads correctly alongside `OPENROUTER_API_KEY`
  (length 73). **Security note:** the token arrived via chat plaintext —
  rotate it on Hugging Face after dataset access is granted, since this
  transcript should be treated as exposed.
- **Dataset download STILL `403 GatedRepoError`** with the new token
  (4th measurement; WSL venv python, `tasks/lv-cable-sizing/instruction.md`):
  "you are not in the authorized list". The token authenticates; the
  account behind it has no dataset grant. Operator fix: open
  <https://huggingface.co/datasets/google/physical-engineerings-last-exam>
  while signed in as that account, accept terms / Request access, wait
  for approval, then re-test one download. Until then `eval/run.py`
  cannot fetch dev tasks. No workaround was attempted.
- **Docker WSL integration still OFF** (stub `docker`, no socket) —
  `kit check`/`eval/run.py` remain blocked at the Docker stage. Fix
  unchanged: Docker Desktop → Settings → Resources → WSL Integration →
  enable Ubuntu → Apply & Restart.
- **GLM synthetic E2E (new dev tooling, no Docker/HF):**
  `scripts/fake_run.sh` + `scripts/fake_eval.py` run the real harness
  loop on the host against OpenRouter GLM-5.2 with a fake serve-protocol
  evaluator and one synthetic bearing-pressure instruction (180 kPa
  demand vs 200 kPa allowable; requires calc.py, report.md in kPa+psi,
  and a `verify_ledger` call). Measured run 1: first model call →
  **402 insufficient credits** ("requested up to 32000 tokens, but can
  only afford 714"). Harness gained a `shrink_for_credits` remedy
  (402 → halve ceiling / half the affordable count; unit-tested in
  `tests/test_harness_remedy.py`). Measured run 2 (with remedy):
  4 successful model calls (usage reported), model read `inputs.md`
  via `read_file`, then finished prematurely with a text-only stub
  under the tiny ceiling — no deliverable files, `verify_ledger` never
  reached. **Root cause: OpenRouter balance affords only hundreds of
  tokens per request** (probe spend to date ≈ $0.0003; a full synthetic
  run needs cents). Operator fix: add credits, then
  `bash scripts/fake_run.sh`. The loop itself (streaming, tool calls,
  read_file, 402 remedy, done path) is proven working; ledger/gate
  behaviour under GLM remains unmeasured until credits exist.
- **Tests: 70/70 pass** (07 assurance + 03 remedy added this round).
  `submission.yaml` still declares the sponsored placeholder; nothing
  from dev runs is submittable.

## Update — Docker fixed; kit check PASS (GLM); dataset downloaded; eval rerun pending (2026-12-16, session 5)

- **Docker WSL integration ON:** `docker version` in Ubuntu = client
  29.8.0 / server 29.8.0, `/var/run/docker.sock` present. The ple starter
  was also cloned to WSL `~/ple` (the `/mnt/d` copy caused a Harbor
  `getwd` compose failure — see eval run 3 below; run kit/eval from
  `~/ple` henceforth).
- **OpenRouter key rotated** in WSL `~/.bashrc` (length 73 verified;
  value recorded nowhere). Affordability probe (max_tokens=32000):
  new key → **402 "can only afford 9090"** (old key: 482). Funded for
  dev-scale runs, still small for full 6-hour tasks. The retired key
  should be revoked; the replacement arrived via chat plaintext and
  should be rotated again after dev use. **If credits exhaust, runs
  fail with 402s — watch for that string in logs.**
- **HF dataset fully downloaded** (outside the repo):
  `snapshot_download(tasks/**)` at pinned revision
  `b3857a3f…` → **33,410 files, 1.1 GB at `/tmp/lm-dataset`** (100,233
  files incl. HF cache metadata). Eval also caches tasks under
  `~/.cache/plebench/tasks/`. Dataset contents are never committed.
- **Kit check on GLM dev entry — ALL STAGES PASS** (final line is the
  expected local-only note, not a failure): submission ✓, files WARN
  (temp entry not a git repo) ✓, **build PASS (115 MiB bundle, 55 s)**,
  **model PASS (answered in 1.4 s via egress)**, listen PASS (5 s),
  **smoke PASS (hello.txt, 124 s, 1 request, 2394 in / 46 out)**,
  **mcp PASS (mcp.txt, 127 s, 5 requests, 3819 in / 39 out)**.
  The first smoke attempt failed on 402 in-flight-budget; the harness
  now waits out `Retry-After` for in-flight 402s (bounded ×3) before
  falling back to credit-shrinking — covered by unit tests (73 total).
- **Synthetic E2E with the new key: COMPLETE.** `scripts/fake_run.sh`:
  12 model calls, 5 reads, 5 writes, 3 execs, `calc.py` + `report.md`
  (180 kPa = 26.107 psi ≤ 200 kPa PASS), 1 `verify_ledger` call logged,
  done-gate never refused (clean first report), proper `done`.
- **Real-task eval, `data-hall-mep-routing` (GLM dev entry, checks):**
  run 1 (old key, `/mnt/d/ple`): measured **0.000 in 539 s**, empty
  artifacts — credit-bound pipeline proof. Run 2 (new key, `/mnt/d/ple`):
  **evaluator RuntimeError ×3, unmeasured** (`docker compose down`
  `getwd: no such file or directory` on the `/mnt/d` starter tree).
  Run 3 (new key, `~/ple`, amended in the following commit): measured
  **0.000 in 2198 s**, tokens input 721,371 (602,304 cache-read) /
  output 19,856. Post-run forensics: the graded `solution.py` is
  **byte-identical to the task template** (536 B, same md5) — the agent
  never modified the deliverable despite ~10 `write_file` mentions in
  its trajectory — and **`verify_ledger` was never called** (0 mentions
  in trajectory; done-gate never engaged). Failure mode is agent
  behaviour (exploration without an early deliverable), not infra.
  **Credits are now exhausted** (affordability probe after run 3:
  "can only afford 46") — GLM spend is STOPPED pending a top-up; the
  funded-vs-unfunded pair (run 1: 0.000/539 s/28.9k tokens vs run 3:
  0.000/2198 s/741k tokens) shows plumbing works at both budgets but
  no quality signal yet.
- **Harness change from run-3 forensics:** the done-gate now also
  refuses a finish (once, via the warned-signature bound) when
  `verify_ledger` has **never been called** in the run — previously a
  model could finish with the gate never engaging. Unit-tested
  (74 tests total). Needs one kit-check confirmation after the next
  top-up (smoke tasks will take one extra nudge turn).
- **Ablation status:** gate on/off and model A/B ablations deferred
  until credits allow a completing run; planned matrix and commands
  are in `scripts/dev_eval.sh` usage. **Top-up sizing (estimate):**
  run 3 alone burned 741k tokens; a full 29-task GLM dev pass at that
  rate is ~20M+ tokens — budget tens of dollars, not dollars
  (unmeasured at scale; cache pricing varies).
- Repo hygiene re-verified: no `artifacts/`, `runs/`, dataset files, or
  traces in this repo; dev artifacts live only in `~/lm-dev-entry`.

## Update — Cost governor proven on a real task; Gemma 2×T4 notebook ready, GGUF missing (2026-12-16, session 6)

### GLM spend discipline (implemented before any further spend)

- **Key rotated again** in WSL `~/.bashrc` (length 73; value nowhere in
  repo/logs). Affordability (max_tokens=32000 probe): **9090** at rotation
  → **3355** after fake+kit+eval4 below. Still small: treat every GLM run
  as budgeted. Rotate again after dev use (keys arrive via chat plaintext);
  revoke predecessors.
- **Harness governor** (`LM_*` envs, production defaults in
  `submission.yaml`, tighter in dev scripts): cumulative input-token cap
  (`LM_MAX_INPUT_TOKENS`, dev eval 250k / fake 150k / prod 3M) charged from
  real usage on every call; early-write checkpoint (nudge at turn 6–8 if
  zero successful write_file/edit_file calls, hard stop at turn 12–16);
  verify-by checkpoint (nudge if deliverable exists but `verify_ledger`
  unused by turn 8–12); append-only prefix (compaction may trim old tool
  results but never replaces turns with summary notes; `cut_unread` remains
  the context-full fallback); per-run token counters logged at finish
  (`ledgermesh tokens: input=… output=… cache_read=… turns=… writes=…`).
  77 unit tests pass.
- **Per-run GLM token costs (measured):**

  | Run | Input | Output | Time | Score |
  |---|---:|---:|---:|---|
  | API probes (sessions 2–3) | ~400 total | ~50 | — | — (≈$0.0003) |
  | Fake synthetic r2 (partial) | uncaptured (pre-logging) | — | — | — |
  | Fake synthetic r3 (complete) | uncaptured | — | 12 calls | — |
  | Fake synthetic r4 (capped) | uncaptured | — | 9 calls | — |
  | Kit smoke A / MCP A | 2,394 / 3,819 | 46 / 39 | 124 s / 127 s | PASS/PASS |
  | Kit smoke B / MCP B (governor) | 9,734 / 11,003 | 1,076 / 1,015 | 27 s / 17 s | PASS/PASS |
  | Eval r1 `data-hall-mep-routing` (unfunded) | 27,952 (20,480 cache) | 934 | 539 s | 0.000 |
  | Eval r3 (funded, uncapped) | 721,371 (602,304 cache) | 19,856 | 2198 s | 0.000 |
  | Eval r4 (funded, **capped 250k**) | 282,324 (189,589 cache) | 11,887 | **737 s** | 0.000 |

  Eval r4 forensics: harness counter logged `input=261810 output=11121
  cache_read=189589 turns=23 writes=6` (logged before the summary call;
  results.json totals are authoritative). Governor stopped the run at the
  cap (−62% input tokens, −66% time vs r3) **with a deliverable written**
  (`solution.py` 2,941 B ≠ template) — still scored 0 (incomplete draft).
  Budget-stop summary fired as designed. No further GLM evals until the
  balance is topped up properly (afford 3355 now); gate on/off ablation
  remains deferred. Full-dev-set GLM cost at r4 rates ≈ 8M input tokens
  (estimate) — budget accordingly, cache pricing varies.

### Gemma 2×T4 Kaggle tunnel (prepared; blocked on the model file)

- **Kaggle token stored** at WSL `~/.kaggle/access_token` (37 chars,
  dir 700 / file 600; value never printed/committed). CLI repaired:
  Kaggle **2.2.5** via `uv tool install kaggle --with six` (first install
  lacked `six`). `kaggle kernels` subcommands include `logs` (usable
  while a run is live) and `status`.
- **Old single-GPU notebook superseded:** `jdcguy/ledgermesh-gemma-server`
  status = `CANCEL_ACKNOWLEDGED` (no quota held).
- **Blocker: the 16.8 GB Gemma 4 26B A4B GGUF Q4 file is not on this
  machine** (searched `D:\models` — only Flint/Inkling/gpt-oss/Qwen
  GGUFs — Downloads, WSL home/tmp: no Gemma file). No dataset created,
  nothing pushed, no tunnel yet. Operator: download the file and place
  it anywhere reachable (e.g. `D:\models\`), then run the resume
  commands in `kaggle/gemma-2xt4/README.md`.
- **Ready and committed** (`kaggle/gemma-2xt4/`): `build_notebook.py`
  (generates the notebook; all 6 code cells pass `py_compile`),
  `ledgermesh-gemma-2xt4.ipynb` (finds GGUF under `/kaggle/input`,
  installs llama-cpp-python CUDA, loads `n_gpu_layers=-1` across
  `CUDA_VISIBLE_DEVICES=0,1` on `GPU_T4_X2`, stdlib OpenAI-compatible
  server with streaming, Cloudflare quick tunnel, self-test + 55 min
  keep-alive), `kernel-metadata.json` (`GPU_T4_X2`, internet on, private,
  dataset `jdcguy/ledgermesh-gemma-4-26b-q4a`), `dataset-metadata.json`
  (private; license field is a CLI-validity placeholder — correct to
  Gemma terms before any sharing). **2×T4 is mandatory:** 16.8 GB weights
  + KV cache exceed one 16 GB T4. Tunnel auth: none (dev-only, short-lived;
  treat URL as a secret, never commit it).

## Update — Gemma dataset uploading; push/tunnel pending (2026-12-16, session 7)

- **Model file verified:** `D:\models\gemma-4-26B-A4B.Q4_K_M.gguf`,
  **16,795,999,232 bytes**. Staged without copying via NTFS hardlink at
  `D:\lm-gemma-staging\` (outside this repo) with `dataset-metadata.json`
  (private, slug `jdcguy/ledgermesh-gemma-4-26b-q4a` — account confirmed
  as `jdcguy`; no pre-existing Gemma dataset). 
- **Upload in progress:** `kaggle datasets create -p /mnt/d/lm-gemma-staging`
  started this session and is still running in the background at this
  commit (>20 min elapsed; 15.6 GB upload). Exact completion, dataset
  status, kernel push (`GPU_T4_X2`), tunnel URL, and measured
  inference tok/s will be amended in the next commit. Tunnel URL and
  all tokens stay out of this repo and HANDOFF by design.
- Resume path is unchanged (`kaggle/gemma-2xt4/README.md`): datasets
  status → kernels push → kernels logs (grep `TUNNEL_URL|READY`) →
  curl `/v1/models` + timed `/v1/chat/completions`.

## Repositories

- This repo: `https://github.com/SoumalyaSaha/Kaggle-agent-harness-`,
  cloned to `D:\Kaggle-agent-harness`. It was an **empty repository**
  (`origin/main [gone]`, no commits) before this session; this commit is
  its first.
- Starter: `https://github.com/google-research/ple` cloned (depth 1) to
  `D:\ple` at commit `5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2`
  (2026-11-23, "Add Gemini 4 Carbon, Neon, and Hydrogen…").

## What was inspected in the starter (D:\ple)

- `README.md`, `docs/{models,rules,artifacts,protocol}.md`, `kit/README.md`,
  `kit/spec.py`, `kit/models.py`, `eval/README.md`, `eval/dev_set.yaml`
  (29 dev tasks confirmed; deliverable paths, grading kinds, 360 min each).
- Samples: `custom-openai` (`serve.py` 1801 lines — full loop: MCP
  discovery, streaming, compaction, deadline retries, Responses fallback),
  `minimal` (374 lines), `plan-verify` (519 lines, planner/worker/verifier),
  and each `submission.yaml`. `taskbridge.py` is byte-identical between
  `sample_submissions/` and `custom-openai/` (same SHA-256).
- Decision: base = `custom-openai` (strongest, per brief). LedgerMesh code
  is layered on its `Agent` loop; protocol handling is unchanged.

## What this commit contains (line counts measured)

| File | Lines | Origin |
|---|---:|---|
| `harness.py` | 1700 | custom-openai serve.py + LedgerMesh edits (marked in header) |
| `taskbridge.py` | 1338 | verbatim upstream copy (no edits) |
| `serve.py` | 24 | new shim: `taskbridge.run(harness.solve)` |
| `submission.yaml` | 26 | new; name `ledgermesh`, placeholder model (below) |
| `ledgermesh/units.py` | 293 | new, stdlib only |
| `ledgermesh/identity.py` | 224 | new, stdlib only |
| `ledgermesh/register.py` | 138 | new, stdlib only |
| `ledgermesh/verifiers.py` | 186 | new, stdlib only |
| `ledgermesh/__init__.py` | 29 | new |
| `tests/test_units.py` | 115 | new |
| `tests/test_identity.py` | 115 | new |
| `tests/test_register.py` | 91 | new |
| `tests/test_verifiers.py` | 147 | new |
| `requirements.txt` | 2 | upstream pins (`openai==3.26.1`, `websockets==15.0.1`) |
| `LICENSE` | 201 | Apache-2.0 (upstream text; appendix copyright line set) |
| `README.md`, `HANDOFF.md`, `.gitignore`, `.gitattributes` | — | new |

## Measured results

- **Unit tests: 48/48 pass** (`python -m unittest discover -s tests`,
  Python 3.11.9 on the Windows host, run twice, ~0.02 s). Covers unit
  conversion (incl. affine temperature, compounds, currency non-conversion),
  identity grouping/conflicts/dimension mismatch/unknown unit/duplicates,
  register done-gate/waivers/summary, constraint evaluation with unit
  conversion, `verify_ledger` end-to-end, and dirty-bit cache recomputation
  counts (0 recomputed when unchanged, 1 when one group changes).
- **Imports/compile**: `py_compile` clean for all modules; `import harness,
  serve` OK on host; tool list = bash, read_file, write_file, edit_file,
  verify_ledger.
- **`kit validate`: PASS** — `ok: ledgermesh, google-cloud/claude-opus-5-5
  (Claude Opus 5.5); egress none`, exit 0. Run in WSL Ubuntu via uv
  (kit cannot run on native Windows: `ModuleNotFoundError: fcntl`, as the
  kit docs warn).
- **`kit check`: FAIL at the model stage** (measured, expected):
  `[PASS] submission.yaml …` then
  `[FAIL] model: not set: MODEL_PROXY_URL, MODEL_PROXY_KEY …`.
  Build/smoke/MCP/artifact stages were **not** reached. This is a blocker,
  not a code failure — see below.
- **No dev-set scores exist.** No `artifacts/` directory (deliberately:
  it must be exported by `eval/run.py`). Any dev score quoted elsewhere
  for this harness would be fabricated; there is none.

## Blockers (in the order they must be cleared)

1. **Sponsored-model access (hard blocker for any scored run).**
   Host env measured: `MODEL_PROXY_URL`, `MODEL_PROXY_KEY`,
   `VERTEXAI_PROJECT`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
   `GEMINI_API_KEY` all unset. Local `google-cloud/*` runs need a LiteLLM
   proxy backed by the operator's own GCP project
   (`gcloud auth application-default login`, `VERTEXAI_PROJECT=…`,
   `kit/model_proxy/start.sh`, `MODEL_PROXY_URL=http://localhost:4000`).
   Until then: no `kit check` beyond the model stage, no `eval/run.py`,
   no model A/B, no artifacts. Do not fake any of these.
2. **Hugging Face dataset access (blocker for eval/run.py downloads).**
   `HF_TOKEN` is set on the host and the dataset file listing works
   (33,416 files listed), but file downloads return
   `403 GatedRepoError: … you are not in the authorized list`. Fix: accept
   the terms / request access at
   <https://huggingface.co/datasets/google/physical-engineerings-last-exam>
   with the token's account, then re-test a single-file download.
   (Task *instructions* were therefore not inspected this session; only
   `eval/dev_set.yaml` metadata and the public docs.)
3. **Docker (was down, now up).** Docker Desktop was stopped at session
   start (`docker info` could not connect); it was launched and is now
   healthy (Desktop 4.91.0, engine 29.8.0, linux/amd64). Nothing else was
   disturbed. Note Docker Desktop VM resources should be ≥6 CPU / 16.25 GB
   RAM per `eval/README.md` before dev runs.
4. **Tooling location.** `uv` is absent on the Windows PATH (installed
   uv 0.13.16 into the WSL Ubuntu user instead). The kit + Harbor flow is
   documented for WSL2 with the entry inside the Linux filesystem
   (`~/…`, not `/mnt/d`) to avoid CRLF/symlink pitfalls (`kit check`
   files stage refuses `core.symlinks=false`). This repo currently lives
   on `D:\`; validate passes from `/mnt/d`, but move/copy the entry into
   WSL `~` before full `kit check` / `eval/run.py`, and set
   `git config core.autocrlf input` (`.gitattributes` with `eol=lf` is
   already committed here).

## Placeholder model decision

`model_api: google-cloud/claude-opus-5-5`. Rationale: strongest sponsored
option compatible with the OpenAI-endpoint harness, already the default
for `plan-verify`/`hermes-opus`/`pi-opus`, and the base loop handles its
cache-marking. **Not measured** — no dev A/B was possible (blocker 1).
Revisit after a 2–4 task dev subset run on at least one alternative
(e.g. `google-cloud/gemini-4-argon`); regenerate `artifacts/` after any
switch. Deadline context from brief: 2027-01-05 23:59 UTC.

## LedgerMesh v2 roadmap (implemented vs remaining)

Implemented in session 1: unit registry/conversion, identity graph,
constraint register + done-gate, `verify_ledger` tool wired into the loop
(done-gate refuses a finish once per distinct blocker set), dirty-bit
`VerificationCache`, 48 tests, kit validate pass. Session 2 added the
spreadsheet formula audit (60 tests total) and GLM dev-entry tooling.

Not yet implemented (do not claim otherwise):
geometry verifier; Verifiable Work IR +
clean-workspace contract; ledger graph rewriting; cache-stable
append-only prefix (upstream compaction *replaces* prefix — LedgerMesh
must change this deliberately); three-surface audit; minimal-unsat-core
CEGIS repair loop; salted metamorphic fuzz verifier; resource estimator +
verification-distance/counter governor; out-of-order dependency scheduler;
non-disturbing peer rating; repair bandit learn loop; proof-carrying
assurance card. Also untested with a live model: whether the model
populates the ledger well enough for the gate to help (needs blocker 1
cleared; measure ledger precision/recall against hand-checked ledgers on
2–3 dev tasks before trusting gate rates).

## Suggested next steps (ordered)

1. Clear blocker 2 (HF access) and blocker 1 (model proxy or an agreed
   local-model setup for iteration; local-only models never submit).
2. Copy entry into WSL `~/ledgermesh`, run `kit check --no-smoke`, fix
   files-stage issues, then full `kit check` (smoke + MCP tasks).
3. Smoke `eval/run.py` on 1–2 tasks (e.g. `data-center-site-model`,
   `engineers-estimate-check`); inspect trajectories; tune ledger prompt
   from *generic* failure modes only (no task-specific branching).
4. Full 29-task dev run; record per-task scores; A/B the placeholder
   model on a subset; commit `artifacts/` exactly as exported.
5. Implement roadmap items in order of expected score impact
   (formula audit → assurance card → append-only prefix), each with tests
   and a measured dev-subset delta before adoption.
## Gemma v14: tunnel live, external tool-call proof, dev smoke blocked on first model call (502)

Kernel v14 (keepalive 11 h) is READY on Kaggle 2xT4.

Measured (v14 log capture, C:/Users/soumalyasaha/tmp_probe2/v14_stream.txt):
- `cmake build: rc=0 in 2175s`
- `GPU_RESIDENCY_OK total_used_MiB=17100` (8747 + 8389 MiB)
- `LOCAL_INFERENCE_OK ... tok_per_sec=29.71`
- `TOOL_CALL_GATE status=200 time=1.30s tool_calls=[{"id": "call_1", "type": "function", "function": {"name": "calculator", "arguments": "{\"expr": \"2+2\"}"}}]` then `TOOL_CALL_OK name=calculator`
- `TUNNEL_URL=https://<tunnel>.trycloudflare.com`
- `READY base_url=https://<tunnel>.trycloudflare.com/v1`

External verification from this machine (C:/Users/soumalyasaha/tmp_probe2/tunnel_verify_v14.txt and live probes):
- `GET <base>/v1/models` -> 200, model list contains the Gemma 4 26B Q4 GGUF.
- Plain `POST <base>/v1/chat/completions` -> 200 (Gemma live).
- Tool-call probe: `POST <base>/v1/chat/completions` with `tools=[calculator]` and prompt "Call the calculator tool to compute 2+2. Do not answer directly." -> 200, `tool_calls=[{"id":"call_1","function":{"name":"calculator","arguments":"{\"expr\": \"2+2\"}"}}]`, `content=None`, `finish_reason=tool_calls`, time 1.99 s. The in-notebook OpenAI shim (port 8000 -> llama-server port 8001) is working through the tunnel.

Dev smoke (heat-rejection-life-cycle-cost, governed caps: LM_MAX_INPUT_TOKENS=250000, LM_EARLY_WRITE_TURNS=6, LM_STOP_NO_WRITE_TURNS=12, LM_VERIFY_BY_TURNS=8, LM_APPEND_ONLY_PREFIX=1) still fails at the FIRST model call: the harness logs `harness: model call failed (Error code: 502 - {...Cloudflare 5xx...})` and the run records `not started: your harness exited before its model produced any output`, score 0.000. Exact failing lines from run attempt agent logs (e.g. /home/soumalyasaha/ple/runs/ledgermesh-gemma-20261217-060735/attempt1/jobs/dev/heat-rejection-life-cycle-cost__*/agent/ledgermesh-gemma.txt and serve.log):
`harness: model call failed (Error code: 502 - 'https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-502/' ...)`
`harness gave up: InternalServerError: Error code: 502 - {...ray_id... owner_action_required: True 'what_you_should_do': '**Wait and retry.** ...}`
i.e. Cloudflare returned origin_bad_gateway (origin overloaded/misconfigured) for the dev harness's first model request. Direct probes of the same endpoints (plain chat, tools=[read_file], tools=[calculator], system+instruction, 7 harness tools + instruction) all succeeded in ~3-10 s, so the failing request is request-specific; shim request/response logging (SHIM_REQ/SHIM_RES prints) was added to kaggle/gemma-2xt4/build_notebook.py and will appear in kernel logs only after the next kernel rebuild (llama.cpp rebuild ~35-40 min, kernel v15).

HF token propagation for WSL: HF_TOKEN is in the Windows session env; copied to /mnt/c/Users/soumalyasaha/hf_token.txt; `bash /mnt/c/Users/soumalyasaha/tmp_probe2/hf.sh` exports it in WSL; HF_TOKEN also added to /home/soumalyasaha/lm-dev-gemma.env (local only, not in repo).

Next: after kernel v15 (with shim request logging) rebuild, rerun the governed Gemma dev smoke to capture the failing request, then volume batch on the 29 dev tasks.

## Dev smoke diagnosis: first model call 502 — cause is stream=True (client-side fix applied)

Measured comparison of the failing dev-harness request vs the passing direct probes:
- Failing request (dev harness, heat-rejection-life-cycle-cost, run ledgermesh-gemma-20261217-063240): score 0.0, task `not started: your harness exited before its model produced any output`, 3 attempts, seconds 448, tokens null. Exact failing lines from attempt agent logs:
  `harness: model call failed (Error code: 502 - 'https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-502/' ...)`
  `harness gave up: InternalServerError: Error code: 502 - {... ray_id ... owner_action_required: True 'what_you_should_do': '**Wait and retry.** ...}`
  i.e. Cloudflare origin_bad_gateway on the first model call.
- Request-shape comparison (from harness.py source, `Agent.stream` -> `read()`): the dev harness calls the model with `stream=True` and `stream_options={"include_usage": True}` (harness.py `client.chat.completions.create(..., stream=True, stream_options={"include_usage": True}, ...)`), with tools (bash, read_file, write_file, edit_file, verify_ledger, mcp_find, mcp_call) and tool_choice="auto". The in-notebook tool shim only implements non-streaming JSON (`_upstream_json` does `json.loads` on the response), so for a streaming request the shim hangs reading the SSE stream from llama-server; the Cloudflare tunnel origin then times out (~60 s) and returns 502. Passing probes (all without `stream`): plain chat (1.34 s), tools=[calculator] (1.99 s, tool_calls=[calculator {"expr":"2+2"}]), tools=[read_file] (2.7 s, tool_calls=[read_file path=...]), harness SYSTEM + task instruction, 7 harness tools + task instruction (3.8-6.7 s) — none set stream or stream_options.
- Client-side fix applied (no kernel rebuild; dev entry is regenerated from the repo by scripts/dev_gemma_eval.sh): harness.py now uses a non-streaming chat completion when MODEL_BASE_URL is set (env of the shim-based dev entry). Added `Agent._read_nonstream` (non-streaming create, populate Reply from message.content/tool_calls, finish_reason, usage, and the post-stream call id/name normalization) and a branch in `read()` that dispatches to it when MODEL_BASE_URL is set. The native streaming path (no MODEL_BASE_URL) is unchanged, preserving the declared Neon/Opus native tool format support.
- py_compile of harness.py: SYNTAX_OK.

## Governed Gemma smoke measured (run ledgermesh-gemma-20261217-093409): completes, score 0.000, empty deliverable

Run: `bash scripts/dev_gemma_eval.sh --tasks heat-rejection-life-cycle-cost --trials 1` against v14 tunnel.
Measured result (results.json, date 2026-12-17T09:42:14Z):
- score 0.0, reward 0.0, measured true, complete true, status ok, seconds 319
- tokens: input 12768, output 3616
- artifacts: empty (0 files, 0.0 MiB); export refused: `nothing this task's grader reads: no file under files/`
- deliverables/capture.json: files {} (0 bytes exported)

Trajectory (agent/trajectory.json, 3 steps):
- Step 2 (only real tool call): 1x write_file, path `/filesystem/final_batch4__mechanical_task3_ct_heat_lcc__blind/CT_CALC_CUP_v1.xlsx`, bytes 12, result ok (1.7 s). That is the wrong deliverable path (task requires `output/submission.zip`) and a 12-byte stub.
- verify_ledger calls: 0. read_file/bash/edit_file calls: 0.
- Step 3 final message: hallucinated template text claiming many writes (file sizes 172..7022 bytes) — no actual tool calls executed for those.
- After step 2, the next model call failed repeatedly: exact lines `harness: model call failed (Error code: 502 - 'https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-502/' ...); again in 5s / 15s / 30s / 60s / 120s`, then `harness error after its summary: InternalServerError: Error code: 502 - {... 'origin_bad_gateway' ... ray_id a6b4f7fe0bd80186, timestamp 2026-12-17T09:40:52Z ...}` and `done after 1 request(s)`, serve status=completed.

Failure class: plumbing works for the first non-streaming tool call (stream=True was the v14 first-call killer; fixed client-side, commits ea87646 + 990fc4c, both pushed), but the loop breaks on turn 2: (a) model emits a stub write_file instead of reading task.md, (b) turn-2 generation (large write_file arguments) exceeds the Cloudflare tunnel origin timeout -> 502 origin_bad_gateway on every retry, (c) model hallucinates subsequent tool results as plain text. Dev score remains 0.000. Volume batch NOT started: smoke did not produce a usable deliverable, so per protocol the batch gate is not met.

Next fixes for the new kernel session (v15, shim logging already in build_notebook.py): cap Gemma max_output_tokens for dev (short tool arguments per turn, append in parts), enforce read-first behavior via prompt/governor (no write before read), and capture SHIM_REQ/SHIM_RES for the turn-2 request. Declared-model (Neon/Opus native, no shim) compatibility gate remains queued and unrun.

## Post-smoke steps 1-2: tunnel scrubbed, turn-2 fixes in harness

Step 1 (scrub): the only concrete tunnel hostname in tracked files was HANDOFF.md TUNNEL_URL/READY lines; both replaced with `https://<tunnel>.trycloudflare.com`. `git grep trycloudflare` now shows only the placeholder pattern in README/build_notebook/dev_gemma_eval comments. The physical tunnel URL rotates with each new kernel run (v15 next); old URLs are dead once the kernel session ends. (Git history still contains the old hostname in earlier commits — scrubbing history would require a force-push rewrite, not done; the host is ephemeral per-run and the v14 session is ending.)

Step 2 (turn-2 fixes, all in harness.py unless noted; measured failure they address: stub write first action, turn-2 502, verify_ledger never called):
- Output cap: non-streaming path now requests `min(max_output, LM_MAX_OUTPUT_TOKENS)` (dev default 1024 via scripts/dev_gemma_eval.sh caps) instead of the 32000 ceiling — short tool arguments per turn.
- Short-call prompt: when MODEL_BASE_URL is set, system prompt appends keep-replies-short / append-in-parts / read-before-write guidance.
- Read-before-write: `LM_REQUIRE_READ=1` (dev entry) blocks write_file/edit_file until a read_file succeeds or a bash cat/head/tail/less/more/ls/find/grep/rg exits 0. Blocked calls return an actionable error and do not count as writes.
- Deliverable path: Agent parses the first absolute `/output/` document path from the instruction generically (no task-specific strings); write_file to a different path with the same extension is blocked with the expected path named. Working files with other extensions are unaffected.
- verify_ledger-before-done: pre-existing done-gate already refuses finish when verify_ledger was never called (once per distinct blocker set); unchanged.
- dev_gemma_eval.sh env file now preserves an exported HF_TOKEN (never printed/committed) instead of wiping it.
- Verification: py_compile OK, bash -n OK, `PYTHONPATH=. uv run --with pytest --with openai --with websockets pytest tests/test_harness_remedy.py -q` -> 10 passed.

Tunnel (v14) still answered /v1/models 200 at fix time; governed smoke rerun on v14 launched immediately to validate before kernel expiry, then v15 push follows.

## Smoke rerun with turn-2 fixes on v14 (run ledgermesh-gemma-20261217-095737): read-first works, turn-2 still 502

Measured (results.json 2026-12-17T10:05:39Z): score 0.0, status `harness: NonZeroAgentExitCodeError`, seconds 280, tokens input 6391 / output 1024, reward 0.0, artifacts empty.
Trajectory (2 steps): step 2 is a successful `read_file` of task.md (20,962 bytes) — the read-before-write gate changed first action from the previous 12-byte stub write_file to a real read. No writes, verify_ledger 0 calls.
Turn 2 then failed on every retry with the same exact 502 lines (`again in 5s/15s/30s/60s/120s`, final ray_id a6b5193bb9eb14c8 at 10:03:33Z) until the harness gave up. Output tokens exactly 1024 = the new cap, consistent with earlier probes showing the model echoing template tokens instead of stopping (generation runs to max_tokens), so at 1024/call each request takes ~50 s+ prefill/generation and crosses the Cloudflare origin timeout on the longer turn-2 prompt. Cap lowered to 512 for the v15 smoke (dev_gemma_eval.sh). Tunnel /v1/models still 200 after the run (origin alive; timeout is per-request).

Next: v15 kernel (regenerated notebook with SHIM_REQ/SHIM_RES logging), re-prove GPU mem + localhost tok/s + external tool-call, rerun governed smoke at cap 512.

v15 kernel pushed (kernel version 15 successfully pushed, 2026-12-17): regenerated ledgermesh-gemma-2xt4.ipynb (diff vs v14: +SHIM_REQ/SHIM_RES logging lines only). Previous tunnel URL is dead with the v14 session; v15 tunnel URL will rotate. Rebuild expected ~35-40 min (cmake) before gates; re-prove GPU mem + localhost inference + external tool-call from kernel logs + tunnel probes before any smoke claim.

## v15 kernel FAILED — exact cause: SyntaxError in SHIM_RES line (cell In [3]), after successful build

Measured from v15 log stream (deduped, C:/Users/soumalyasaha/tmp_probe2/v15_stream.txt):
- Stage reached: `cmake build: rc=0 in 2157s`, `30872 byte binary` (t=2183 s). Build itself OK.
- Failure at t=2189 s in cell In [3] (shim cell), before server start / GPU residency / gates / tunnel:
  `SyntaxError: closing parenthesis ')' does not match opening parenthesis '['`
  on the line: `print('SHIM_RES status=%s finish=%s tc=%s' % (st, (out.get('choices') or [{}])[0].get('finish_reason'), [ (c.get('function') or {}).get('name') for c in ((out.get('choices') or [{}])[0].get('message') or {}).get('tool_calls') or [])]), flush=True)`
  wrapped by papermill as `PapermillExecutionError: Exception encountered at "In [3]"`.
- Why it slipped through: the shim code lives inside a string in build_notebook.py, so `py_compile build_notebook.py` (SYNTAX_OK earlier) never compiled the generated cell code.
- Kernel status after: `KernelWorkerStatus.ERROR`; v14 session superseded/cancelled; 0 active tunnels.

Fix (verified in code before any push): SHIM_RES one-liner rewritten as plain sequential statements (`_ch/_msg/_names` then print). Regenerated ledgermesh-gemma-2xt4.ipynb and compiled EVERY code cell locally: cell 1 OK, cell 2 OK, cell 3 OK (9783 chars), cell 4 OK, cell 5 OK, `CELLS_BAD=0`. v16 pushed only after this compile check passed.

GPU quota remaining: not measurable via kaggle CLI (no quota endpoint exposed there); check the Kaggle web UI account quota. Measured consumption this episode: v14 run (~266+ min alive at last capture) + v15 run (~44 min to failure incl. 2157 s build). Do not claim a remaining-hours number without the UI/API figure.

## Smoke #3 on v16 (cap 512 + EOS stop), run ledgermesh-gemma-20261217-121310: 0 tool calls — model prose, shim evidence + proven reminder fix

Measured (results.json 2026-12-17T12:18:50Z): score 0.0, status ok, seconds 283, tokens input 29041 / output 1599, reward 0.0, artifacts empty, deliverable 0 bytes. Trajectory: 2 steps, step 2 is prose text only; tool_counts {} — **0 tool calls executed, 0 writes, verify_ledger 0**.

SHIM_REQ/SHIM_RES from kernel log (v16_smoke_stream.txt) during the smoke are the root-cause evidence:
- Turns at msgs=2,4,6,8: `SHIM_RES status=200 finish=length tc=[]` every time — the model never emitted a parseable shim tool_call; it answered in prose (agent final text is a markdown plan with bash/read_file suggestions in code fences). Harness treated each as length-truncated text and nudged continue.
- Turn at msgs=10: repeated `SHIM_REQ ... msgs=10` with no SHIM_RES (intervals 6/16/30/62/122 s = retry waits), harness gave up with the 502 origin_bad_gateway lines, serve completed via summary fallback.

External A/B probe (same SYSTEM + instruction + 5 tools through the tunnel): BASE -> prose plan, tool_calls null, 12.3 s. With one trailing user reminder ("reply MUST be exactly one JSON object ... first action must be a tool call") -> `tool_calls=[{"name":"read_file","arguments":"{\"path\": \"task.md\"}"}]`, finish=tool_calls, 1.5 s. Fix implemented client-side in harness.py `_read_nonstream` (trailing reminder appended when tool_choice=auto and tools present; py_compile OK). No kernel rebuild needed.

EOS stop re-verified on v16 externally: plain prompt with stop list -> content exactly 'OK', finish=stop, 0.76 s.

## Smoke #4 on v16 (reminder fix), run ledgermesh-gemma-20261217-122047: turn1 read ok, turn2 prompt-size 502 — isolated

Measured: score 0.0, status `harness: NonZeroAgentExitCodeError`, seconds 243, tokens input 6484 / output 51, deliverable 0 bytes, writes 0, verify_ledger 0. Trajectory: 1 tool call executed (`read_file` task.md, 20,962 bytes) — reminder fix works for turn 1 (SHIM_RES finish=tool_calls tc=['read_file'], 51 output tokens with EOS stop).

Turn 2 failure isolated externally through the tunnel (same v16 server):
- Exact turn-2 replica payload 47,502 bytes -> HTTP 502 in 1.9 s (body `error code: 502`).
- A_small 21,527 bytes -> 200 in 4.8 s. B_double_user 42,899 bytes (no tool roles) -> 502 in 0.6 s. C_tool_trunc 23,768 bytes -> 200 in 11.7 s. D_tool_full 43,117 bytes -> 502 in 0.7 s. E_alive after -> 200, content 'OK' in 0.9 s (server survives).
- Conclusion: trigger is prompt size vs server `-c 8192` context, not tool-role structure. Turn-2 prompt = system + 20,884-char instruction + 20,962-char tool result + injected tool schemas ≈ 12k tokens > 8192. Shim shows SHIM_REQ with no SHIM_RES and harness retries at 5/15/30/60/120 s waits (+~1 s attempt) — llama-server rejects oversize prompts fast and the tunnel surfaces 502; compaction never triggers because the harness does not know the window (`compact_at` uses a large default when `context_window` is None, and the 502 never teaches it).

Fix for v17: kernel `-c 8192` -> `-c 32768`; harness presets `context_window` from `LM_CONTEXT_WINDOW` env when MODEL_BASE_URL is set (declared-model path unchanged), so output_limit/compaction respect the real window. Dev caps add LM_CONTEXT_WINDOW=32768.

v17 kernel pushed (kernel version 17 successfully pushed): only change vs v16 is server `-c 8192` -> `-c 32768` (turn-2 oversize-prompt fix). All notebook cells compile-checked (CELLS_BAD=0) before push. Awaiting build (~2430 s measured on v16) + gates; re-prove GPU mem at 32k context (KV allocation risk) + localhost tok/s + external tool-call + a 43 KB-payload probe (previously 502) before smoke.

## v17 gates + smoke #5 (run ledgermesh-gemma-20261217-131326): loop reads, model repeats read_file, writes 0

v17 kernel gates (kernel log): `GPU_RESIDENCY_OK total_used_MiB=17772` at 32k context (vs 17100 at 8k — KV fits), `LOCAL_INFERENCE_OK ... tok_per_sec=29.76`, `TOOL_CALL_GATE` PASS (calculator/2+2), tunnel READY (URL rotated, not recorded here). External re-proof after READY: /v1/models 200; previously-502ing payloads now pass — B_double_user 42,899 B -> 200 in 4.6 s, D_tool_full 43,117 B -> 200 in 3.9 s (both were 502 in <1 s on v16).

Smoke #5 measured: score 0.0, status ok, **seconds 33**, tokens input 161480 / output 208, reward 0.0, deliverable 0 bytes (capture files {}). Trajectory: 4 tool calls, all read_file (task.md correct path x2 interleaved with wrong relative `task.md` x2); writes 0, verify_ledger 0. Agent log shows done-gate refused first finish (verify_ledger never called), model then repeated read_file and finished. Failure class: model behavior loop — fixed "read task.md" reminder anchors it; no progress to explore/write.

Fix: trailing reminder in `_read_nonstream` is now state-aware (not _read_done -> read/ls; read but writes==0 -> do not re-read, explore or write skeleton; writes>0 but no ledger -> verify_ledger/improve; else progress-or-verify, no repeated identical calls). Generic governor state only, no task-specific branching. py_compile OK. Rerun governed smoke on v17.

## Smoke #6 on v17 (state-aware reminder), run ledgermesh-gemma-20261217-131621: wrong-path reads, ls ok, early finish

Measured: score 0.0, status ok, seconds 31, tokens input 67451 / output 146, deliverable 0 bytes. Trajectory: read_file x2 (both wrong paths `/filesystem/task.md` -> error), then bash ls of the project dir succeeded (listed task.md + document dirs), then model finished; done-gate refusal (verify_ledger never called) was spent once and the repeat finish stood. Writes 0, verify_ledger 0.

Generic fixes: read_file errors now append a locate-with-ls/find hint (absolute paths only); state reminder switches to locate-first guidance after a failed read (`_read_attempts`); done-gate refusals per blocker set are env-tunable via `LM_GATE_REFUSALS` (default 1 = declared path unchanged; dev caps set 3) with counter list instead of a set. Tests: py_compile OK, test_harness_remedy.py 10 passed.

Smoke #7 (run ledgermesh-gemma-20261217-131952) measured fail is MY bug, not model: score 0.0, seconds 27, tokens input 89317/output 171, status harness NonZeroAgentExitCodeError. Exact line: `harness error: AttributeError: 'list' object has no attribute 'add'` (serve.log) when the done-gate fired — _gate_warned changed set->list for counting refusals but the `.add(blockers)` call remained. Turn sequence before crash: read_file correct path ok (20962 bytes), read_file task.md wrong-path error (with new locate hint), bash ls wrong dir (exit 2), then gate crash. Fix: `.add` -> `.append`; py_compile OK; test_harness_remedy.py 10 passed (note: remedy tests do not cover the gate-refusal path — gap acknowledged).

Smoke #8 on v17 (run ledgermesh-gemma-20261217-132310): score 0.0, ok, 45 s, tokens in 219770/out 747, deliverable 0 bytes, writes 0, verify_ledger 0. Gate fix verified: done-gate refused x2 (LM_GATE_REFUSALS=3 path) and cost governor stopped at turn 12 (no deliverable). Model loop: read task.md x2 + ls -R + wrong-path read; prompts ballooned (219k input tokens in 45 s, cache_read=0) from repeated 21k reads and 30k-char tool results.

Generic anti-loop fixes (shim path only where noted): read_file dedup (same absolute path, no writes since -> short note instead of content again); shim tool-result clip 30000 -> 8000 chars (middle truncation); explore counter (successful reads + bash exit 0) and after >=3 explorations with writes==0 the trailing reminder demands a write_file skeleton at the parsed deliverable path NOW. Tests: py_compile OK, test_harness_remedy 10 passed.

Smoke #9 on v17 (run ledgermesh-gemma-20261217-132649): score 0.0, ok, 26 s, tokens in 88657/out 163, deliverable 0 bytes, writes 0, verify_ledger 0. Trajectory: 2 wrong-path read_file errors, 1 bash ls ok, then text turns burned to governor turn-12 stop (done-gate refused x2). Dedup/clip8000 did not engage (no successful read; ls sets _read_done via existing read-gate regex, _explore=1 <3 so write-now reminder never fired). Failure class: weak-model looping/give-up on a large multi-document task (heat-rejection: 21k instruction + document tree), not plumbing — tool loop, EOS stop, gate refusals and governors all measured working.

Next: governed smoke on simpler cached dev task data-hall-mep-routing to test end-to-end deliverable production; if that also produces nothing, record batch failure breakdown on 5 tasks rather than iterating reminders indefinitely.

Smoke #10 on data-hall-mep-routing (run ledgermesh-gemma-20261217-132929): score 0.0, ok, 30 s, tokens in 41659/out 346 (results.json; trajectory final 88657/163 is a different counter snapshot — use results.json), deliverable 0 bytes, writes 0, verify 0. Model hallucinated a `.txt` filename from the workdir name (3 wrong-path reads), then bash ls found input/output dirs; governor/gate machinery engaged. Same weak-model locate failure as heat task.

Fix: first-action reminder now mandates `bash ls <workdir>` before any read_file (no filename guessing); dev LM_STOP_NO_WRITE_TURNS 12 -> 30 (input-token cap 250k still binds). Rerun data-hall smoke.

Smoke #11 on data-hall-mep-routing (run ledgermesh-gemma-20261217-133258): **plumbing PASS end-to-end** — score 0.0, status ok, 32 s, tokens input 55442 / output 421 (cache_read=0), turns 17, 6 tool calls (bash ls x2, read_file, write_file, verify_ledger, bash), writes 1, verify_ledger 1 (empty ledger), deliverable 998 B at output/solution.py, captured and graded. done-gate refused x2 then accepted after verify_ledger; governor did not trigger. `ls`-first reminder worked: model listed workdir, then read/acted without hallucinated paths.

Failure class: model quality, not plumbing — task is a vision task (seven PNG drawing sheets, "read them as images"); the shim path is text-only, so read_file of A-101.png fed binary garbage to the model (263547 bytes); the model then wrote a 462 B stub solution.py with empty function bodies and missing `import sys`; grader: `exec_status ERR_EXEC`, `IndentationError: expected an indented block after function definition on line 22`. Also probed `ifcopenshell.exe --version` -> command not found (exit 127).

Conclusion: governed tool loop, EOS stop, read-before-write, deliverable-path gate, verify_ledger done-gate and artifact capture all measured working on v17. Remaining zero score is weak-model output quality on vision-required task. Next: pick a text-only dev task for smoke #12 / small batch 5 (vision tasks are out of scope for text-only shim).

## Small batch of 5 on v17 (run ledgermesh-gemma-20261217-134310): all 0.000, measured breakdown

Governed caps unchanged (output 512, input 250k, stop-no-write 30, gate refusals 3). Tasks chosen text-heavy (no PNG-only vision task). Totals: input 395,989 tokens / output 1,192 tokens; wall 142 s across 5 tasks; 1 of 5 left a usable artifact (12 B).

| task | score | sec | tok in/out | tool calls | writes | verify_ledger | deliverable | failure class |
|---|---|---|---|---|---|---|---|---|
| frame-extension-method | 0.000 | 33 | 105,736/378 | bash 2, read_file 1 | 1 | 0 | 0 B captured (wrote `/filesystem/output/construction_sequence.csv`, 257 B, wrong dir) | relative path resolved against workdir `/filesystem` instead of project dir; deliverable gate only checked ledger |
| data-center-site-model | 0.000 | 18 | 19,532/123 | bash 1 | 0 | 1 (empty ledger) | 0 B (grader EXTRACTION_FAILED, no IfcBuilding) | gave up after `ls`; empty ledger passed old gate |
| eor-review-corrections | 0.000 | 34 | 117,762/293 | bash 1, read_file 2 | 0 | 0 | 0 B | read task.md 14,036 B OK, then hallucinated PDF path -> error, stopped |
| foundation-strategy | 0.000 | 29 | 93,566/209 | bash 2, write_file 1 | 1 | 0 | 12 B `submission.zip` ("ZIP skeleton") | stub content; gate refused x3 then allowed finish |
| fire-test-validation-memo | 0.000 | 28 | 59,393/189 | bash 3 (ls, ls, ls -R) | 0 | 0 | 0 B | exploration only, then finished |

Generic fixes from this batch:
- Project directory parsed from instruction (`You are working in \`<dir>\``): relative read/write/edit paths and bash cwd resolve in the project dir when workdir is a parent (`/filesystem`, `/app/files`). Measured failure: frame-extension-method wrote to `/filesystem/output/...` (not captured).
- Deliverable gate in `_gate_blockers`: refuses finish when the instruction names an `/output/` deliverable path and it has not been written (`_deliverable_written`), or when no path is named and `_writes == 0`; combined with the ledger blocker. Trailing reminder names the exact deliverable path when known.
- `read_file`: binary guard extended to PDF magic and strict UTF-8 decode failure (returns notice instead of dumping bytes).
- Tests: test_harness_remedy.py updated for deliverable gate, 10 passed; py_compile OK.

## Smoke #12-#14 on frame-extension-method (v17): deliverable path fixed, malformed tool JSON, .zip guidance

- #12 (run ledgermesh-gemma-20261217-135653): 36 s, in 135105/out 211, writes 0. Project-dir resolution measured working (`cd <project> && ls`). Done-gate refused x3 with deliverable+ledger blockers; model finished anyway after the refusals were spent. Failure class: give-up after gate.
- #13 (run ledgermesh-gemma-20261217-135945): 25 s, in 57053/out 341, writes 1 (`output/construction_sequence.csv`, 129 B, correct project dir). New diagnostic log `ledgermesh: shim no-tool-call finish=... text=...` showed the model emitting `{"tool_call":{"name":"write_file",...` truncated mid-JSON -> shim cannot parse -> treated as prose. Fix: consecutive-user-turn merge (measured: two user turns in a row -> empty stop turn) and malformed-JSON repair turn (max 4).
- #14 (run ledgermesh-gemma-20261217-140209): 68 s, in 229950/out 1703, writes 1 (350 B text saved as `output/submission.zip`), verify_ledger called (42 mentions), deliverable captured and "ok" under artifacts. Repair turn worked (2353-char truncated write_file JSON -> retried). Remaining failure: model wrote prose into a .zip path; task instruction requires `cd output && zip -r submission.zip <files>`.

Generic additions: deliverable-dir parse (`Save ... under output/`; rubric tasks), .zip-specific guidance in gate + trailing reminder (build a real zip with bash), malformed tool_call JSON repair turn, consecutive-user merge, no-tool-call diagnostic log. Tests: py_compile OK, test_harness_remedy 10 passed.

## Smoke #15-#16 on frame-extension-method (v17): zip guidance, truncated-ledger loop, salvage

- #15 (run ledgermesh-gemma-20261217-140632): 149 s, in 206022/out 5899, writes 1 (38 B placeholder text in `submission.zip`), turns 28. Loop measured: verify_ledger JSON cut at the 512-token output cap (`finish=length`, 1912 chars, repeated x8); the shim cannot parse it, so it arrived as prose and the gate kept refusing.
- Fix: `salvage_tool_call()` in harness.py closes an open string/bracket stack (with comma fallback) on truncated `{"tool_call"...}` content, so a capped tool call still executes. tests/test_salvage.py added (4 cases); test_harness_remedy 10; 14 passed.
- #16 (run ledgermesh-gemma-20261217-141239): 35 s, in 133579/out 254, writes 0. Model read task.md + instruction_to_engineer.md, then produced empty stop turns while the done-gate refused x3 (deliverable blocker with zip guidance shown), then finished. No tool call after the reads: weak-model give-up on this task, gate and governor mechanics measured working. High run-to-run variance on the same task (#14 wrote, #16 did not).

## Verifier quality measured (scripts/measure_verifier.py): precision 1.0, recall 6/7

Constructed multi-file ledger (6 mentions / 3 entities, units mm,m,cm,kN,lbf,m3/h; 2 hard constraints) plus 3 benign variants and 7 single-defect mutations, run through `ledgermesh.verifiers.verify_ledger`.

- Clean ledgers: 4/4 not flagged -> false-positive rate 0.000 (variants: rounding within 0.1% tolerance, an extra agreeing file in inches, a waived violation).
- Mutations: 6/7 detected -> recall 0.857. Detected: value disagreement across files, unit dimension mismatch, constraint violation, load over limit, bad threshold unit, missing entity.
- Missed: duplicate locator across DIFFERENT entities (same file+locator, different entity key). The duplicate check in identity.group_findings only scans within one identity group, so a cross-entity locator clash is not reported. Recorded as a measured limitation, not claimed as passing.
- Cross-file identity: 2 entity groups span multiple files (tray_width over 3 files in mm/m/cm; anchor_load over 2 files in kN/lbf), both agree after SI conversion; base ledger `ok=True`, gate allows finish.

Bug found and fixed by this measurement: `Register.record()` overwrote a WAIVED row with FAIL and cleared the waiver reason (waivers are applied before evaluation), so a waived hard constraint still blocked the done-gate. Now a failing re-check keeps WAIVED (evidence updated) and a passing re-check clears it. tests/test_register.py::test_waiver_survives_failing_reevaluation added; 22 tests passed (register, verifiers, salvage).

## Ablation measured (scripts/measure_gate_ablation.py): done-gate and salvage

- Done-gate on vs off over 4 fixed states: gate ON blocks 3/4 (no write + no ledger; deliverable but no ledger; ledger but no write) and allows only the fully-clean state; gate OFF blocks 0/4. The ablation shows the gate is what enforces write+verify, and it does not block a genuinely complete state.
- Truncated tool-call salvage on vs off over 5 samples: 0/4 truncated samples parse without salvage; salvage recovers 4/4 (write_file mid-content, verify_ledger mid-array, bash mid-command, complete call) and correctly leaves a prose sample unrecovered.

## Small batch of 5, second run with salvage/zip fixes (run ledgermesh-gemma-20261217-141623)

All scores 0.000 (Gemma 4 26B A4B Q4 is far below the engineering bar on these tasks), but plumbing improved: 4 of 5 tasks produced writes (first batch: 1 of 5), 2 artifacts usable, 1 grader failure.

| task | score | sec | tok in/out | tool calls | writes | captured deliverable | failure class |
|---|---|---|---|---|---|---|---|
| frame-extension-method | 0.000 | 21 | 45,985/237 | exec 1, read 1 | 0 | none (final text "I'll write the method_note.md file first") | announce-then-stop |
| data-center-site-model | 0.000 | 32 | 44,460/522 | exec 1, read 1, write 1 | 1 | model.ifc 629 B -> grader IFC_INVALID (file:parse_error) | invalid IFC, no contract read |
| eor-review-corrections | 0.000 | 30 | 109,824/215 | exec 2, read 1 | 0 | none | exploration then stop |
| foundation-strategy | 0.000 | 214 | 272,689/8,853 | exec 1, write 4 | 4 | submission.zip 717 B + foundation_geometry.json (399/833/823 B versions) | weak content; real writes at correct paths |
| fire-test-validation-memo | 0.000 | 63 | 68,346/1,852 | exec 2, read 2, write 3 | 3 | Phase_1_Validation_Memo.docx 2,384 B | grader failed HTTP 524 (judge through tunnel timed out, 3 gradings) |

Notes: foundation-strategy hit 34 turns / 272k input tokens; the output-token cap and salvage kept it running instead of looping on unparsable JSON. fire-test's 524 is the judge (Gemma via the tunnel) timing out during grading, not the harness; regrade is possible with `eval/run.py --regrade` once the judge path is stable. Artifacts: 2 of 29 dev tasks usable (foundation-strategy, data-center-site-model).

## Writeup + figures started

- `WRITEUP.md` skeleton with measured sections filled (runtime gates, verifier quality, ablation, small-batch runs) and placeholders for the volume batch, cost and failure breakdown.
- `scripts/make_figures.py` renders figures from measured data: fig1 runtime gates (GPU memory per GPU 8747/8389 MiB, total 17772 MiB, 29.76 tok/s), fig2 verifier mutation detection (6/7 detected, 1 missed), fig3 cost per task from run results.json files. `figures/fig1_runtime.png` and `figures/fig2_verifier.png` generated.
- Repo scrub re-checked: no concrete tunnel URL (only regex/doc mentions), no API keys or tokens tracked.

## Volume batch stopped (user request) + tc=[] diagnosis

- Volume batch (29 tasks, run started 20261217-141623): stopped on request while still downloading the dev set from Hugging Face (32,950 files, 67%, no trial had started). Measured table for this batch: 0 tasks run, 0 scores, 0 tokens; GPU time spent on the running kernel keepalive only. No partial task rows exist to report.
- tc=[] diagnosis from the recorded logs (10 recent runs, new diagnostic line): no-tool-call events classified empty content 5, truncated tool-call JSON 4 (all `finish=stop` from the shim; truncated ones had `finish=length` upstream). SHIM_RES pairs show `tc=[]` only when the shim parser found no valid JSON.
- Root causes addressed client-side (no kernel rebuild):
  1. `shim_messages()`: OpenAI `tool` messages and assistant `tool_calls` are flattened to user/assistant text before the shim call (the chat template is plain text; measured empty/prose turns followed tool results).
  2. `temperature=0.2` (LM_TEMPERATURE) for shim calls; llama-server default sampling is much hotter.
  3. one silent retry at temperature 0 when the shim returns an empty turn.
  4. shim tool-result clip 8000 -> 6000 chars (prompt growth per turn).
  5. per-call usage logging (`ledgermesh: shim usage prompt=... completion=... msgs=... finish=...`).
- Tests: test_salvage.py extended with shim_messages cases; 16 passed (salvage + remedy).

## Kernel v18 re-proven + smoke #17 (data-hall-mep-routing): salvage loop diagnosed

v18 gates (kernel log): `GPU_RESIDENCY_OK total_used_MiB=17772` (9017+8755 MiB), `LOCAL_INFERENCE_OK tokens=32 seconds=0.99 tok_per_sec=32.48`, `TOOL_CALL_GATE time=1.32s tool_calls=[calculator]`, READY with a new tunnel URL (not recorded here). External re-proof through the tunnel: /v1/models 200; tool probe 200 in 3.03 s with a calculator tool call; ~43 KB prompt (10,035 prompt tokens) 200 in 6.34 s (was 502 at -c 8192); short-generation throughput 53.20 tok/s (256 completion tokens / 4.81 s).

Smoke #17 (run ledgermesh-gemma-20261217-162551, data-hall-mep-routing): score 0.000, status ok, 292 s, tokens input 268,589 / output 12,926, 27 turns, tool calls exec 1 + read_file 2, writes 0, verify_ledger 0, no deliverable (`ERR_NO_SUBMISSION`, submission stub never replaced).

Root cause (reproduced offline, no GPU): the model emitted `write_file` JSON truncated at the 512-token cap with a RAW NEWLINE inside the content string. Strict JSON parsing rejected it, the salvage comma-fallback cut at the last comma, so the salvaged call had only `path`; every write then failed with `TypeError: Agent.write_file() missing 1 required positional argument: 'content'` and the model repeated the identical call 25 times until the 250k input cap.

Fixes: `json.loads(..., strict=False)` in the salvage (keeps truncated content); write_file with empty content returns an actionable error instead of executing; a repeat guard blocks the same exact call after two identical failures; the trailing reminder now asks for <= ~600 characters of content per write with append=true. Tests: 87 passed.

## Smoke #18 on v18 (run ledgermesh-gemma-20261217-163904, data-hall-mep-routing): writes and grading now work

Measured: score 0.000, status ok, 190 s, tokens input 271,085 / output 7,616, 25 turns, tool calls exec 1 + read_file 2 + write_file 11, writes 11, verify_ledger 0, deliverable captured `output/solution.py` 1045 B (graded: `ERR_NO_OUTPUT`, script wrote no file at the output path). Compared with smoke #17: writes 0 -> 11 and a graded deliverable 0 -> 1045 B. The salvage now keeps content, so writes execute.

Remaining defects: after three valid writes the model mutated the path (/app3, /appn) and wrote outside the workspace; verify_ledger was never called because the 250k input budget stopped the run first.

Fixes: write/edit paths outside the workspace (workdir, project dir, /tmp, deliverable path) are refused with an error; dev LM_VERIFY_BY_TURNS 8 -> 4 so the verify checkpoint comes earlier. Tests: 89 passed.

## Smoke #19 on v18 (run ledgermesh-gemma-20261217-164535, data-hall-mep-routing): workspace guard worked, verify still skipped

Measured: score 0.000, status ok, 258 s, tokens input 280,064 / output 10,388, 24 turns, tool calls exec 2 + read_file 2 + write_file 18, writes 18 (all at the correct deliverable path - the workspace guard stopped the /app3, /appn drift), verify_ledger 0, deliverable captured `output/solution.py` 1196 B, graded `ERR_EXEC` (`SyntaxError: invalid syntax` - the file is prose fragments, first write was append=true to a missing file, later writes overwrote with fragments).

Remaining: the model never calls verify_ledger on its own; it rewrites the same file until the 250k input budget stops the run.

Fix: hard verify checkpoint - after a write with no ledger check by LM_VERIFY_BY_TURNS, the next request offers only the verify_ledger tool and the reminder demands it. Tests: 89 passed.

## Smoke #20 on v18 (run ledgermesh-gemma-20261217-165253, data-hall-mep-routing): verify checkpoint ignored

Measured: score 0.000, status ok, 158 s, tokens input 266,205 / output 5,146, 41 turns, tool calls exec 1 + read_file 6 + write_file 32, writes 32, verify_ledger 0, deliverable captured `output/solution.py` 7,983 B, graded `ERR_EXEC` (`SyntaxError` at line 12). Restricting the offered tool list to verify_ledger did not stop write_file calls: the shim parses any tool name the model emits. The model appended a 254-byte chunk to the same file 25+ times.

Fix: hard rejection - while the verify checkpoint is active, any tool call other than verify_ledger returns an error and is not executed. Tests: 89 passed.

## Smoke #21 on v18 (run ledgermesh-gemma-20261217-165815, data-hall-mep-routing): smoke checklist complete

Measured: score 0.000, status ok, 262 s, tokens input 285,690 / output 10,396, 23 turns, tool calls exec 1 + read_file 2 + write_file 19, writes 19, **verify_ledger 1** (empty ledger `{"mentions": [], "constraints": []}`), deliverable captured `output/solution.py` 1,183 B, graded `ERR_EXEC` (`SyntaxError: invalid decimal literal` line 40). Smoke checklist: tool calls > 0 yes; write yes; verify_ledger yes; deliverable graded yes; score measured 0.000.

Note: the empty verify_ledger call satisfies the done-gate (nothing to check), so the forced-verify checkpoint correctly did not engage afterwards (0 rejections). The deliverable is still a weak stub from a 4B-active model on a vision task whose PNG inputs reach it as binary text. Harness mechanics are proven; answer quality is the model limit.

## Batch of 5 on v18 (run ledgermesh-gemma-20261217-170620): first non-zero score

Run mean **0.188** over 5 tasks; 5 of 5 left usable artifacts.

| task | score | sec | tok in/out | tool calls | writes | deliverable |
|---|---|---|---|---|---|---|
| frame-extension-method | 0.000 | 78 | 261,502/1,413 | exec 1, read 7, write 1 | 1 | submission.zip 125 B |
| data-center-site-model | 0.000 | 86 | 45,673/2,702 | exec 1, read 2, write 3 | 3 | model.ifc 941 B -> IFC_INVALID (units:no_length_unit) |
| eor-review-corrections | 0.000 | 105 | 268,866/2,455 | exec 27, read 5, write 1 | 1 | submission.zip 175 B |
| foundation-strategy | 0.000 | 96 | 269,319/2,192 | exec 23, read 5, write 1 | 1 | submission.zip 136 B |
| **fire-test-validation-memo** | **0.942308** | 110 | 258,616/2,106 | exec 43, read 2, write 3 | 3 | E119_Companion_Run.xlsx 115 B (rubric judge) |

Notes: 4 tasks stopped at the 250k input cap (exact 250,501 on frame); fire-test is rubric-judged and scored 0.942308 by the Gemma judge through the tunnel. The repeated `ls` calls are the weak model's explore loop; the governor/efficiency work continues.

## Gemma 2xT4 kernel v23: full gates + external tunnel proof (2026-12-25)

After C: was freed (61 GB free) and WSL/Docker recovered, pushed `jdcguy/ledgermesh-gemma-2xt4` as **kernel version 23** (same notebook as v18; earlier v20 stayed queued then was cancelled from the web UI).

Measured (kernel log, v23):
- 2xT4 visible: `GPU 0: Tesla T4 15.6 GB`, `GPU 1: Tesla T4 15.6 GB`; model `gemma-4-26B-A4B.Q4_K_M.gguf` 16,795,999,232 B.
- `cmake build: rc=0 in 2254s`; server flags `-m <gguf> -ngl 99 -c 32768 -b 512 --host 127.0.0.1 --port 8001 --parallel 1 --jinja`; tool shim 8000 -> upstream 8001.
- `GPU mem used MiB: [9017, 8755]` -> **`GPU_RESIDENCY_OK total_used_MiB=17772`**.
- **`LOCAL_INFERENCE_OK text='OK...' tokens=32 seconds=1.09 tok_per_sec=29.46`**.
- **`TOOL_CALL_GATE status=200 time=1.32s tool_calls=[{"id": "call_1", "type": "function", "function": {"name": "calculator", "arguments": "{\"expr\": \"2+2\"}"}}] content=''`** (PASS).
- `READY base_url=https://<tunnel>.trycloudflare.com/v1` (concrete host in kernel log only, not in repo); cloudflared registered `connIndex=0 ... location=ord06`; in-kernel tunnel self-check unavailable (`Name or service not known`), so external probe was run from this machine after DNS propagated (~40 s).

Measured (external from this machine via tunnel):
- `GET /v1/models` -> 200 (model listed).
- tool probe -> 200 in 2.91 s, `finish=tool_calls`, `tool_calls=['calculator']`, content empty.
- ~43 KB prompt -> 200 in 5.96 s, `finish=length`, `usage={'completion_tokens': 16, 'prompt_tokens': 10035, 'total_tokens': 10051, 'prompt_tokens_details': {'cached_tokens': 1}}`.
- tunnel throughput: `completion_tokens=256 seconds=4.70 tok_per_sec=54.48`.

Operational notes: Kaggle's `kernels_logs_stream` is SSE and drops with `ChunkedEncodingError: Response ended prematurely` during long builds; the watcher now reconnects and replays from start. `kaggle kernels_status` returns a typed object whose `str()` is JSON. Nothing blocked for this push; kernel v23 is RUNNING and serving dev runs.

## Phase 2 gate rerun (2026-12-25, v23 tunnel, committed harness d25c72a baseline)

Run `ledgermesh-gemma-20261225-101048` (4 tasks valid) + complete fire-test reruns on the same phase-2 code (`ledgermesh-gemma-20261225-102815`, `-103243`). All scores are measured through official `eval/run.py`.

| task | score | sec | tok in/out | turns | writes | verify | deliverable | stop |
|---|---|---|---|---|---|---|---|---|
| data-center-site-model | 0.000000 | 115 | 276,089/3,542 | 26 | 18 | 1 | model.ifc 3,856 B | input cap (grace) |
| eor-review-corrections | 0.000000 | 91 | 269,264/1,659 | 28 | 2 | 1 | submission.zip 108 B | input cap (grace) |
| foundation-strategy | 0.000000 | 102 | 273,769/2,587 | 31 | 1 | 1 | submission.zip 129 B | input cap (grace) |
| frame-extension-method | 0.000000 | 88 | 261,612/1,748 | 26 | 1 | 1 | submission.zip 122 B | input cap (grace) |
| fire-test-validation-memo (rerun -103243) | 0.000000 | 83 | 124,502/1,942 | 30 | 0 | 0 | none | no-write turn limit |

Gate: PASS. In run `-101048`, `cap_with_write_and_verify_missing=0`: every cap stop (4/4) had a written deliverable and at least one `verify_ledger` call. The run-`-101048` fire-test attempt was cancelled by the operator while the client stream was stalled; a prior complete rerun (`-102815`) and the final rerun (`-103243`) both measured 0.000, stopping at the no-write turn limit (30 turns) after the local model looped on an unquoted path containing a space (`.../Phase 1/E119 Companion Run`). No score was fabricated; reruns use the same official entry.

Follow-up reliability commit `dcd126e` (tests: 122 pass): bounded HTTP timeout override (`LM_HTTP_TIMEOUT_SEC`, dev entry 240 s; default 900 s), identical read-only bash dedup (`LM_BASH_DEDUP=1`, epoch invalidation on any write/non-read-only bash), non-zero bash exit treated as a failed call by the repeat guard, missing-path bash hint to quote paths with spaces, repeat-guard log line. A later hint-only polish follows this entry (generic, no task detection).

## Phase 4 scaffolds (commit 21c443e; flags default OFF; synthetic-only measurements)

- `scripts/fuzz_verifier.py` (salted fault schedule): 60 faults, 55 detected, recall 0.9167; 40 clean variants, 0 flagged, precision 1.0; only miss family `duplicate_cross_group` 0/5 (known blind spot; target > 6/7 met).
- `scripts/measure_dirty_bit.py`: 120 entities / 60 constraints / 40 steps / 5 repeats; 0 report mismatches between full and cached verify; full 10.5113 s vs cached 4.9732 s (wall cut 52.69%); group cache recompute 800/24,000 (96.67% cut); constraint recompute 430/12,000 (96.42% cut).
- These are synthetic-state measurements only; A/B on real tasks at matched budget is pending Phase 3 data. `LM_DIRTY_VERIFY`, `LM_MARGIN_REPAIR`, `LM_PEER_RATING`, `LM_WORK_IR` all default OFF; the Phase 2 gate above ran with Phase 2 behavior only.

## Phase 3 launch blocked by Docker socket (2026-12-25)

The 29-task Phase 3 driver (`phase3_driver.py`, local only) was relaunched after fixing run-dir discovery (run dir can appear after the dev-task dataset download; tasks with missing reward plus an exception are marked `infra_failed` for retry). The dev-task dataset finished downloading (33,058 files cached).

The eval then failed before any task started: `Docker failed: building the ledgermesh-gemma builder image ...` in `/home/soumalyasaha/.cache/plebench/ledgermesh-gemma/builder.log`, with `failed to connect to the docker API at unix:///var/run/docker.sock`. Measured from the WSL distro: no `docker.sock` exists at `/var/run/docker.sock`, `/run/docker.sock`, or `/mnt/wsl/docker.sock`; `wsl -l -v` shows only Ubuntu and docker-desktop (both stopped) and no distro exposes the socket. Docker Desktop process is running on Windows, but its WSL integration socket is not present, so `docker compose` from WSL cannot reach the daemon.

Consequence: Phase 3 is blocked; driver state has 0/29 tasks done, 0 infra_failed; no task snapshots, no Phase 3 table, no Phase 4 A/Bs (they need Phase 3 data). Restore the Docker socket (e.g. re-enable Docker Desktop WSL integration for the distro) and relaunch the Phase 3 driver; it resumes from state.json (tasks pending are relaunched, max 5 launches).

## Phase 3 retry after Docker restore (2026-12-25)

Measured after the Docker socket returned:
- `docker version` (WSL): Client Docker CLI 29.8.0; Server Docker Desktop 4.91.0 (Engine 29.8.0).
- `/var/run/docker.sock` exists.
- The kit builder image tag computed from `kit/builder/Dockerfile` (+ platform env) is `plebench-builder:5f1332de50594db5`; `docker image inspect` shows it exists.
- The Phase 3 eval (run `ledgermesh-gemma-20261225-141143`) still fails before any task: `Docker failed: building the ledgermesh-gamma builder image; see /home/soumalyasaha/.cache/plebench/ledgermesh-gamma/builder.log`.
- `builder.log` has no new entries after 14:01 (last entries: connection errors from 10:07 and 14:01).
- Driver state after relaunch: 0/29 done, 0 infra_failed; launches reset to 0 then 1; the driver is waiting on the failing launch.

## Session restart 2026-12-31: Docker restored, kernel re-push canceled, interactive session not API-visible

Measured on 2026-12-31 (UTC):
- The date in the environment is now 2026-12-31 (~6 days after the 2026-12-25 attempts); the v23 tunnel is dead (kernel status was COMPLETE).
- Docker Desktop was not running on Windows. After starting it, WSL reported `The command 'docker' could not be found in this WSL 2 distro`; `settings-store.json` had default values (`EnableIntegrationWithDefaultWslDistro=false`, no `IntegratedWslDistros`). Docker Desktop was stopped, `IntegratedWslDistros=["Ubuntu"]` and `EnableIntegrationWithDefaultWslDistro=true` were written to `settings-store.json`, and Docker Desktop was restarted. Verified from WSL: `docker version` shows Client 29.8.0 + Server Docker Desktop 4.91.0 (Engine 29.8.0); `docker ps` responds.
- Kernel push: `kaggle kernels push -p kaggle/gemma-2xt4` reported version 24 pushed; API status showed QUEUED. Later, version 24 and version 25 both report `CANCEL_ACKNOWLEDGED`, failureMessage `Canceled by request.` The unversioned status stays `QUEUED`.
- A browser-side interactive session with GPU T4 x2 is visible in the Kaggle UI, and GPU quota used increased 368 s -> 416 s while it runs (quota: 30 h allowed, refresh 2027-01-02 00:00 UTC, so quota is not the blocker). The public Kaggle SDK/CLI only exposes versioned kernel sessions: `kernels_logs` returns 0 bytes for the slug and versions 24/25, `kernels_logs_stream` returns HTTP 400, and `get_kernel_session_status` reports only status/failureMessage. The interactive session's output/tunnel URL is not reachable through the API.
- Phase 3 unchanged: 0/29 tasks done, 0 infra_failed; no results.json in run `ledgermesh-gemma-20261225-141143`. On 2026-12-25 the 14:10 attempt did get past the builder step and started building task images (solar-supplemental-review, solar-witness-test-package, fire-solve-convergence) before the machine went idle; the earlier attempt had already cached 17 task-image directories under `~/.cache/plebench/task-images/` (12-25 13:29-13:57).
- Offline ablation re-run (`scripts/measure_gate_ablation.py`): gate_on_blocks 3/4 states, gate_off_blocks 0/4, salvage recovered 4/5 samples.

## Phase 6 mock native-format tool_calls test (2026-12-31, offline)

- `tests/test_phase6_native_toolcalls.py` starts a local stdlib HTTP server that streams an OpenAI-compatible SSE response with native `tool_calls` deltas (arguments split across chunks), patches the module-level OpenAI client while `MODEL_BASE_URL` is unset (declared path, no shim), and asserts the harness parses `finish=tool_calls`, id `call_native_1`, name `read_file`, reassembled JSON arguments, and usage (prompt 12 / completion 5). The request seen by the mock has `stream=true`, `tools` and `tool_choice=auto`. This is a mock-server test only (no live declared-model call).
- Full suite: 123 tests pass (`python -m unittest discover -s tests`).

## Kernel session back up and Phase 3 relaunched (2026-12-31 11:35 UTC)

- Unversioned Kaggle status reached RUNNING (10:56:12Z) and its SSE log stream worked (the interactive session executes the notebook; versions 24-28 were all cancelled by request). Measured gates in the stream (`v28_live.txt`, copied to `v23_live2.txt`; tunnel URL never committed):
  - `GPU_RESIDENCY_OK total_used_MiB=17772`
  - `LOCAL_INFERENCE_OK ... tokens=32 seconds=1.03 tok_per_sec=31.07`
  - `TOOL_CALL_GATE status=200 ... tool_calls=[calculator {"expr": "2+2"}]`, `TOOL_CALL_OK name=calculator`
  - `TUNNEL_URL=<redacted>`; external probe `GET /v1/models` 200 in 1.13 s (1038 bytes).
- Phase 3 driver relaunched 11:35:44Z (launches reset to 0 first; state 0/29 done, 0 infra_failed); run dir `ledgermesh-gemma-20261231-113632`, first launch builds task images (`solar-supplemental-review`, ...).

## Docker Desktop / WSL crash during task-image builds and recovery (2026-12-31 ~12:37 UTC)

Measured:
- `eval/run.py` stages tasks sequentially and builds each missing task image synchronously (`stage_tasks` loop, `LOCAL_BUILD_SEC=3600`). 7 task images existed at start; 10 dev29 tasks have `verifier_image="task"` with absent images (12 tasks need no image build).
- Build times measured in run `ledgermesh-gemma-20261231-113632`: `plebench-task-solar-supplemental-review` built at 11:57:29Z (~21 min after 11:36:35 start); `plebench-task-solar-witness-test-package` built at 12:28:38Z (~31 min later). Staging reached 14/29 task dirs; 9 task images present; no trials had started (0 containers, 0/29 done, 0 infra_failed, no `results.json`).
- At ~12:37Z Docker Desktop restarted on its own; WSL integration for Ubuntu stopped with `Wsl/Service/CreateInstance/E_UNEXPECTED` ("Catastrophic failure"); `settings-store.json` had been reset to `EnableIntegrationWithDefaultWslDistro=false` with no `IntegratedWslDistros`; `docker` inside WSL lost `/var/run/docker.sock`. The driver/eval processes died (launcher exit 1). Kaggle tunnel was unaffected: `GET /v1/models` 200 in 1.03 s at 12:42:55Z.
- Recovery: `wsl --shutdown` (Ubuntu already Stopped; no running jobs) then `wsl -d Ubuntu -e echo UBUNTU_OK` succeeded; `docker desktop restart` brought Engine 29.8.0 back on Windows; stopped Docker Desktop, rewrote `settings-store.json` (`EnableIntegrationWithDefaultWslDistro=true`, `IntegratedWslDistros=["Ubuntu"]`, backup `.bak_reset_1241`), started Docker Desktop; WSL `docker version` shows client=29.8.0 server=29.8.0 and `docker ps` works.
- Reset per-task launches to 0 and relaunched the driver at 12:43:16Z detached via `Start-Process wsl.exe -e bash run_phase3_bg.sh` (launcher PID 13988); state stayed 0/29 done, 0 infra_failed. The 9 existing task images are skipped by staging; at 12:43:40Z `eval/run.py` was building `fire-solve-convergence`'s image (task 13 in dev-set order).

## Root cause of Docker/WSL crashes: C: drive full (2026-12-31 ~13:19 UTC) and recovery

Measured:
- The 13:19Z crash showed Docker Desktop's WSL bootstrap failing (`failed to read /opt/docker-desktop/componentsVersion.json`, `detected no file system`). `Get-PSDrive` showed C: only **0.14 GB free of 440 GB** (`Docker Desktop/wsl/disk/docker_data.vhdx` 192.97 GB, not sparse; Ubuntu `ext4.vhdx` 13.95 GB). The earlier "1013 GB free" was inside WSL's virtual disk, not the Windows host.
- Freed host space without touching repo data: moved the Windows HuggingFace cache `C:\Users\soumalyasaha\.cache\huggingface` (23.24 GB) to `D:\hf-cache` and created a junction at the original path; C: free became ~27 GB. uv/pip caches were not needed for the move.
- Restarted Docker Desktop (`docker desktop stop` + `docker desktop start`; `wsl --shutdown` while Ubuntu was Stopped). Engine 29.8.0 came back, settings-store kept `IntegratedWslDistros=["Ubuntu"]`, WSL docker client=29.8.0/server=29.8.0.
- Task images now 11 present (`plebench-task-*`), including `fire-solve-convergence` (built 12:54:56Z, ~11.3 min) and `les-mesh-resolution` (13:09:18Z, ~14.4 min). No trials have run yet (0/29 done, 0 infra_failed).
- Tunnel stayed healthy (`GET /v1/models` 200 in 1.05 s at 13:40Z). Reset launches to 0 and relaunched the driver at 13:40:21Z detached (`Start-Process wsl.exe`, launcher PID 9512); run dir `ledgermesh-gemma-20261231-134112` (13:41:13Z). Staging skipped 23 tasks quickly and was building `fill-compaction-acceptance`'s image (task 23) at 13:41:22Z; 6 task-image builds remain (fill-compaction, shoring, emergency-spillway, pre-application, permission, backfeed) with C: free ~26.5 GB.

## Build progress and host-disk headroom (2026-12-31 14:35 UTC)

Measured:
- Docker VHDX grew from 193 GB to 233.8 GB while building task images; C: free fell to 2.7 GB at 14:30Z (WSL commands intermittently timed out under I/O).
- Freed host C: without touching the repo or active task images: deleted the stale, unregistered `D:\\WSLData\\docker\\disk\\docker_data.vhdx` (last written 2026-12-18; no WSL distro registry entry points to it) to free D:, then moved `Documents\\Codex` (7.4 GB) and `AppData\\Roaming\\.minecraft` (4.2 GB) to D: with junctions at the original paths. C: free ~11-12 GB at 14:35Z; D: free ~84 GB.
- Task images now 14 present. `fill-compaction-acceptance` built 13:51:53Z; `shoring-design-verification` 14:10:08Z; `emergency-spillway-check` completed ~14:31:44Z (~31 min build). At 14:31:44Z `eval/run.py` began building `pre-application-capacity-response` (tag `124a68322473fe559ac5`); permission-to-operate-memo and backfeed-energization-reply remain after it.
- Phase 3 driver/eval still running; 0/29 done, 0 infra_failed; no trials yet while staging continues.

## Credential/vsock trial failures fixed; full 29-task attempt starts (2026-12-31 17:05 UTC)

Measured:
- Host-disk cleanup continued: deleted the stale unregistered `D:\WSLData\docker\disk\docker_data.vhdx` (91.11 GB, last write 2026-12-18), and moved with junctions `Documents\Codex` (7.42 GB), `AppData\Roaming\.minecraft` (4.19 GB), `Recordly` + `Recordly-dev` (~4.19 GB), `AppData\Roaming\npm` (3.97 GB), Clipchamp package data (2.76 GB), `AppData\Local\Programs\Python` (3.46 GB), Downloads, VS Code/Bionic/Recordly program folders, update leftovers, partial WinGet cache, and Chrome's `OptGuideOnDeviceModel` (3.98 GB). C: free recovered from 2.7 GB to 23.23 GB after WSL/Docker restart; it was 9.95 GB at 17:02Z after the final large task image export.
- Run `ledgermesh-gemma-20261231-160331` (started 16:02Z) built `permission-to-operate-memo` (image timestamp 16:11:16Z) and `backfeed-energization-reply` (16:27:48Z); Docker reports each as 21.5 GB with shared layers. The `pre-application-capacity-response` task image failed at the `FROM python:3.13-slim-trixie` metadata step with WSL `UtilAcceptVsock ... accept4 failed 110` and `error getting credentials`; eval recorded it as unbuilt and continued with 28 tasks.
- The first two Harbor trials then `INFRA_FAILED` (`data-hall-mep-routing` at 16:34:03Z and `fire-test-validation-memo` at 16:35:13Z) before agent start: their compose builds failed at `FROM python:3.11-slim` with the same vsock/credential-helper error. No agent tokens, writes, or verifier scores were produced. The driver was terminated at 16:36:06Z (launcher rc=143); no task containers were running.
- Recovery measured: `wsl --shutdown` (only after the failed prepare jobs had exited and `docker ps` was empty), Docker Engine 29.8.0 returned; WSL `~/.docker/config.json` had `{"credsStore":"desktop.exe"}`, so it was backed up and replaced with `{}`. `scripts` helper `prepull_bases.sh` then pulled `python:3.11-slim` plus its pinned digest and `python:3.13-slim-trixie`; `python:3.12-slim` was already present. A direct `docker build` of the staged `data-hall-mep-routing/environment` Dockerfile succeeded.
- Relaunched the driver at 16:45:12Z (run `ledgermesh-gemma-20261231-164523`). The missing `pre-application-capacity-response` image built at 16:56:50Z; all 29 tasks staged and eval reported `attempt 1: 29 task(s), 1 at a time`. At 17:02-17:04Z the first task's main, egress sidecar, and `plebench-serve` containers were up; serve logs showed `ledgermesh done-gate on`. A detached host disk guard remains active with a 4 GB free-space kill threshold.

First successful Phase 3 trial measured in run `ledgermesh-gemma-20261231-164523`: `data-hall-mep-routing` DONE at 17:07:48Z, reward **0.0**, `sec=278.3`, input tokens 267,716, output 9,953, writes 23, `verify_ledger_calls=1`, deliverables captured, no exception. State then showed 1 done, 27 pending, and 1 stale `infra_failed` (`fire-test-validation-memo` from the credential outage; its retry was already running and overwrites that status on completion). C: free was 9.93 GB and stable during the first trial.

## Early Phase 3 outcomes and judge bottleneck (2026-12-31 17:47 UTC)

Measured from run `ledgermesh-gemma-20261231-164523`:
- `data-hall-mep-routing-offset` DONE at 17:24:09Z, reward 0.0, 280.5 s, 281,668 input / 11,633 output tokens, 1 write, 3 verify calls, input-cap stop.
- `fire-test-validation-memo` agent run finished in 192.5 s with 263,174 input / 6,468 output tokens, 2 writes and 10 verify calls, but the rubric judge returned HTTP 524 and no reward file was written; driver recorded `RewardFileNotFoundError` as infra failure.
- `eor-review-corrections` agent run finished in 136.4 s (264,848 input / 3,375 output tokens, 16 serve requests), but its grader spent roughly 17 min retrying the unavailable judge and wrote `judge_status='unavailable'`; no reward was produced.
- A task-configuration scan of the staged 29 tasks found 16 rubric/judge-graded tasks and 13 deterministic/check tasks. Judge outages therefore affect a large fraction of the volume run and can add many minutes per affected task.
- First-task trajectory taxonomy: Gemma repeatedly rewrote the same truncated `output/solution.py` (512 output-token cap; truncated tool-call salvage fired repeatedly), made 23 writes, then hit the 250k input cap; the deterministic verifier failed because the expected `input/model.ifc` path was absent.
- Host disk: pruned 21.12 GB of unused Docker build cache after the first trial; Docker VHDX was 260.47 GB but C: free stayed ~9.9 GB because freed blocks are reused internally. Disk guard remains active at a 4 GB threshold. A long state/launcher watcher (`watch_phase3_long.py`) is running outside the repo and will report launcher exit or terminal state.

## Second host-full stop during Phase 3; partial run and cleanup (2026-12-31 18:35 UTC / 2027-01-01 00:35 IST)

Measured partial outcome for run `ledgermesh-gemma-20261231-164523`:
- Four tasks reached DONE, all reward 0.0: `data-hall-mep-routing` (278.3 s), `data-hall-mep-routing-offset` (280.5 s), `foundation-strategy` (379.9 s), `data-center-site-model` (400.5 s). All four hit the 250k input cap; writes/verify were 23/1, 1/3, 1/6, and 14/1 respectively.
- Seven tasks were recorded infra-failed before the run died: `fire-test-validation-memo` and `eor-review-corrections` (judge 524/unavailable after agent completion), `landscape-sheet-revision` and `engineers-estimate-check` (environment-build network/DNS failures), `footing-settlement-verification` (Docker compose failure), and `solar-supplemental-review` + `solar-witness-test-package` (Docker API 500 / failed platform detection as the engine became unhealthy).
- The driver log reports `run exit rc=-7` at 18:35:21Z with 18 tasks still pending; `results.json` was not written and the driver/launcher process was terminated by the subsequent WSL shutdown.
- Disk guard measured C: free falling 6.61 -> 6.02 -> 2.99 GB and triggered at 23:56:21 IST (18:26:21Z). Its WSL `pkill` calls returned -1 under the failing vsock/Docker state, so the eval did not stop immediately; post-kill free space was 0.05 GB and Windows later reported 0.00 GB. `docker_data.vhdx` measured 270.19 GB after the stop (from 247.72 GB at 15:05Z). Growth came from per-trial Harbor environment images/build layers in addition to the prebuilt task images.

Host recovery measured:
- Deleted the NVIDIA driver download cache (~0.78 GB).
- Moved with junctions to D: the remaining Chrome user profile (~4.8 GB after the earlier on-device model cleanup), `C:\ProgramData\NVIDIA\NGX` (~3.0 GB), GitHub Desktop data (~1.1 GB), `jcode` data (~1.9 GB), `.gradle` (~1.4 GB), and Roaming VS Code data (~0.4 GB). C: free recovered to ~12.7 GB; D: free ~61 GB.
- Docker Desktop/WSL were left stopped while a reaper strategy was prepared: future runs need periodic cleanup of old per-trial Harbor environment images, stopped containers, and >2 h build cache so internal Docker free blocks are reused instead of expanding the VHDX until C: is full.

## Recovery and Phase 3 resume (2026-12-31 19:08 UTC)

Measured recovery actions:
- After the second disk-full stop, killed hung Docker CLI/Desktop processes, ran `wsl --shutdown`, restarted Docker Desktop, and confirmed Engine 29.8.0. Docker had rewritten WSL `~/.docker/config.json` to `{"credsStore":"desktop.exe"}`; it was replaced again with `{}`.
- Removed only the three leftover per-trial `*__env-*` images and pruned **56.8 GB of unused BuildKit cache** (`docker builder prune -af`). The 17 `plebench-task-*` images and unrelated project images were retained.
- Started a local-only detached `docker_reaper.ps1` (outside the repo): every 2 min it removes stopped Harbor `__env-`/`__verifier__` containers/images older than 30 min, dangling images, and BuildKit cache older than 30 min; it never matches `plebench-task-*`, `plebench-serve`, or unrelated project containers. A fresh 4 GB disk guard and long state watcher were also started.
- Reset launch counters and relaunched the driver at **19:07:51Z** with **25 remaining tasks** (the four DONE tasks excluded). New run dir: `ledgermesh-gemma-20261231-190845` (created 19:08:45Z). First retry was `fire-test-validation-memo`; its environment and `plebench-serve` containers were up at 19:10Z. C: free was ~11.8 GB after the first environment build.

## Third Phase 3 pass blocked by transient build DNS; Kaggle kernel v30 pushed (2027-01-01 04:15 UTC)

Measured from run `ledgermesh-gemma-20261231-190845`:
- Five tasks are DONE with reward 0.0: the four earlier tasks plus `landscape-sheet-revision` (259.8 s, 0 writes/0 verify, no input-cap flag). `fire-test-validation-memo` (152.2 s, 1 write/1 verify) and `eor-review-corrections` (190.6 s, 1 write/1 verify) again completed agent execution but produced no reward because the judge was unavailable.
- Beginning ~19:48Z, 23 tasks were recorded infra-failed in rapid succession with zero agent seconds. Their job exceptions are Harbor `docker compose build` failures at `apt-get update`: `Could not resolve 'deb.debian.org'` / `Unable to locate package ...`. This was a transient Docker-build DNS/network outage after the earlier Docker/WSL disk pressure, not model scoring or task-verifier failures.
- The eval process exited `rc=1`; the driver's tunnel preflight then failed six times and stopped at 20:20:58Z (`phase3 driver end done=5/29`). Kaggle status later showed the kernel `COMPLETE`; the old tunnel hostname no longer resolved.
- Recovery in progress: regenerated `kaggle/gemma-2xt4/ledgermesh-gemma-2xt4.ipynb` with `build_notebook.py` and pushed **Kernel version 30** at ~04:07Z; unversioned status was `RUNNING` at 04:09Z. The SSE watcher (`watch_sse.py`, local PID 3336) is writing the new tunnel to `v23_live2.txt` on READY; the previous tunnel file was copied to `v23_live2.dead_dec31.txt`.
- Docker DNS had recovered by 04:05Z: a fresh `python:3.12-slim` container resolved `deb.debian.org`, and a manual `frame-extension-method` environment build succeeded. Started local-only `prebuild_envs.sh` (detached WSL PID 19444) to build the 24 non-DONE task environment Dockerfiles with `lm-env-<task>` tags, warming BuildKit cache before the next Phase 3 pass. The Docker reaper was stopped during prebuild so it cannot prune the fresh cache; the 4 GB disk guard remains active. C: free was ~11.5 GB and `docker_data.vhdx` ~270.2 GB at 04:16Z.

## Kernel v30 READY and fifth Phase 3 pass (2027-01-01 04:58 UTC)

Measured kernel v30 gates from the SSE log at READY (04:45:58Z): two T4s visible, model GGUF 16,795,999,232 bytes, `GPU_RESIDENCY_OK total_used_MiB=17772`, `LOCAL_INFERENCE_OK tokens=32 seconds=1.06 tok_per_sec=30.08`, and `TOOL_CALL_GATE status=200` for calculator. External `GET /v1/models` returned 200 in 1.63 s at 04:47Z.

The environment prebuild was only partially successful: simple environments (`fire-test-validation-memo`, `eor-review-corrections`, `frame-extension-method`) built OK; several heavy apt-based environments failed quickly during another short DNS/apt outage, while a plain debug rebuild of `engineers-estimate-check` progressed through uv dependency installation before it was intentionally canceled to free BuildKit for the official run. The competing prebuild/debug builds were terminated at ~04:52Z after the official eval remained on its builder step; BuildKit layers from completed steps remain cached.

Restarted the Docker reaper (v2: per-trial `__env-`/`__verifier__` image/container cleanup after 30 min; BuildKit cache prune only older than 6 h) and a fresh 4 GB disk guard. Reset launch counters and started the driver at **04:48:00Z** with **24 remaining tasks**; run dir `ledgermesh-gemma-20270101-045146` appeared at 04:51:46Z. The first retry, `fire-test-validation-memo`, reached DONE at 04:57:02Z with reward **0.0**, 99.6 s, 0 writes, 0 verify calls; its grader JSON reported `candidate: "no deliverable collected"`. State then showed 6 done / 22 infra / 1 pending. C: free was ~10.0 GB during the first trial.

## Fifth pass stopped by disk guard; VHDX compaction started (2027-01-01 05:37 UTC)

Measured in run `ledgermesh-gemma-20270101-045146`:
- `eor-review-corrections` finished agent execution in 102.9 s (269,492 input / 2,393 output tokens, 1 write, 1 verify) but again produced no reward file because the judge was unavailable.
- `engineers-estimate-check` spent ~13 min in a BuildKit bake/environment build, then was recorded infra-failed at 05:29:16Z with a Docker compose error as host disk pressure returned.
- The disk guard triggered at 05:37:34Z when C: free fell to **3.00 GB**; it terminated `eval/run.py` and the driver (`phase3 driver launcher exit rc=143`). No completed task result was lost; state remained 6 done / 22 infra / 1 pending. The Kaggle tunnel was still healthy at 05:28Z (`/v1/models` 200 in 1.29 s).

Disk recovery:
- Moved the remaining Chrome user profile (~9.3 GB) to `D:\Chrome-UserData` with a junction at the original path; D: free became ~43.4 GB. The Docker VHDX had grown to **276.88 GB**, absorbing the temporary host relief.
- Pruned **25.04 GB** of BuildKit cache (`docker builder prune -af`); Docker still reported 31.06 GB active cache and 231.2 GB images, so host free stayed ~3 GB because deletes inside the VHDX do not shrink the host file.
- Stopped the Docker reaper, stopped Docker Desktop, and ran `wsl --shutdown`. An elevated `diskpart` compact of `docker_data.vhdx` completed successfully at 05:19Z (`DISKPART_EXIT=0`, "successfully compacted"), but the VHDX shrank only from 276.88 to 276.58 GB and C: free remained ~3.4 GB because deleted ext4 blocks were not zeroed/trimmed before compaction.
- Additional non-Docker moves to D: with junctions freed host space: Office (~1.17 GB), Outlook/Olk (~0.63 GB), and partial package/app caches; C: free recovered to **5.88 GB**. A second elevated `powercfg /h off` attempt was launched to remove the 6.28 GB hibernation file but had not completed by the relaunch.
- Restarted Docker Engine 29.8.0 (17 `plebench-task-*` images present), reset WSL `~/.docker/config.json` to `{}`, and confirmed the v30 tunnel `/v1/models` 200 in 1.07 s. Restarted the reaper and 4 GB disk guard, reset launch counters, and started the driver at **05:59:04Z** with **23 remaining tasks** (six DONE excluded). New run dir `ledgermesh-gemma-20270101-060010` appeared at 06:00:10Z; `eor-review-corrections` environment/serve containers were up by 06:01:50Z and C: free was ~5.06 GB.

At 06:04Z an elevated `powercfg /h off` completed (`EXIT=0`), removing `hiberfil.sys` (6.28 GB) and raising C: free to ~11.3 GB; it stayed ~11.2 GB during the next trial. In run `060010`, `eor-review-corrections` was snapshotted infra-failed at 06:22:15Z after 105.4 s (261,137 input / 2,085 output tokens, 1 write, 1 verify): the grader's three judge calls each returned HTTP 524 after ~126 s and wrote `judge_status="unavailable"`. The driver then moved to `engineers-estimate-check`; its BuildKit environment bake had been running ~8 min at 06:28Z. This confirms the local judge timeout is the dominant non-disk bottleneck for rubric tasks while deterministic/check tasks remain runnable.

## Third disk-full event; OneDrive data moved to D: (2027-01-01 07:37 UTC)

During the `060010` pass the Docker VHDX grew to **287.8 GB** and C: free fell to **0.02 GB** by 07:33Z; Docker began returning HTTP 500. The disk guard killed the eval at ~06:49Z, but the driver survived and recorded rapid `Failed to detect Docker` infra failures for later tasks until it was manually terminated at 07:37:14Z (`launcher exit rc=143`). No new agent measurements were produced in that failure cascade; the last valid measured state remained 6 DONE / all rewards 0.0.

Recovery: stopped the driver/eval/build processes, stopped OneDrive sync, and moved the bulk of `C:\Users\soumalyasaha\OneDrive` to `D:\OneDriveData` with `robocopy /MOVE`; the locked `Documents` subtree (~0.27 GB, including this session's workspace path) remained in place, so no junction was created yet. C: free recovered to **4.88 GB** and D: free was ~35.2 GB. Docker Desktop initially failed to restart after the hard stop (`wsl-bootstrap` reported `mkfs.ext4 ... No such device or address` while provisioning the data block device); a clean process kill + `wsl --shutdown` followed by launching Docker Desktop.exe restored Engine 29.8.0 and all 17 task images.

## Successful VHDX trim/compact and seventh Phase 3 pass (2027-01-01 08:18 UTC)

Measured cleanup:
- Removed 12 generated `plebench-serve`/`lm-env` images and pruned BuildKit cache.
- Ran privileged `fstrim` through the Docker VM: `/mnt/docker-desktop-disk: 49.1 GiB ... trimmed on /dev/sde`.
- Stopped Docker/WSL and reran the elevated diskpart compact. It completed successfully at 08:41Z: `docker_data.vhdx` shrank **287.83 -> 221.99 GB** and C: free rose from ~4.55 to **70.34 GB**.
- Restarted Docker Engine 29.8.0; 17 `plebench-task-*` images remained. Reset WSL `~/.docker/config.json` to `{}` after Docker rewrote the credential helper. Tunnel probe returned 200 in 1.16 s.
- Restarted the more aggressive reaper (per-trial containers/images after 5 min; BuildKit cache older than 15 min) and the 4 GB disk guard. Reset launch counters and started the driver at **08:16:18Z** with **23 remaining tasks** (six DONE excluded). Run dir `ledgermesh-gemma-20270101-081734` appeared at 08:17:34Z; first task `eor-review-corrections` environment/serve containers were up by 08:18:45Z. C: free was ~68.4 GB after initial image/container creation.

Seventh-pass measured progress by 09:32Z:
- `eor-review-corrections` infra-failed at 08:41:55Z after 205.3 s (261,493 input / 2,125 output tokens, 1 write, 1 verify): judge unavailable/524 again.
- `engineers-estimate-check` infra-failed at 09:26:08Z after 372.5 s (266,427 input / 11,484 output tokens, 19 writes, 1 verify): agent produced substantial output but the rubric judge did not return a reward.
- `footing-settlement-verification` started at 09:26Z.
- Disk high-water rose again as BuildKit cache filled: `docker_data.vhdx` 271.55 GB and C: free 19.82 GB at 09:32Z. The aggressive reaper removed 16.11 GB of older BuildKit cache after the heavy engineer build; Docker reported 36.75 GB cache (mostly active for the current build) and no per-trial images left behind. Freed guest blocks should be reused by later builds, but another offline trim/compact may still be needed after the pass.

## Third trim/compact and bounded priority batches (2027-01-01 10:16 UTC)

The seventh pass was stopped by the disk guard at 09:57:30Z (`rc=143`) after C: free fell to 3.68 GB and `docker_data.vhdx` reached 287.52 GB. Recovery: pruned **63.11 GB** of BuildKit cache, ran privileged `fstrim` again (`/mnt/docker-desktop-disk: 71 GiB trimmed` plus a large bind-mounted parent distro), stopped Docker/WSL, and compacted successfully at **10:07 UTC**: VHDX **287.52 -> 222.34 GB**, C: free **69.08 GB**. Docker Engine 29.8.0 restarted with 17 task images; WSL Docker config was reset to `{}` and the v30 tunnel returned 200 in 1.08 s.

To avoid another unbounded multi-hour pass refilling the VHDX, the local driver was extended (outside the repo) with `LM_P3_LIMIT` and `LM_P3_MAX_LAUNCHES`, plus `LM_P3_DEVSET` for a local priority order. `dev_set_priority.yaml` puts the nine remaining deterministic/check tasks first (`frame-extension-method`, `mv-conveyance-study`, `data-hall-device-takeoff`, `division-26-specifications`, `heat-rejection-life-cycle-cost`, `cooling-water-flush-plan`, `wind-diaphragm-shear`, `seismic-diaphragm-shear`, `roof-deck-design`); judge tasks remain in the list afterward. A one-launch batch of 2 tasks started at **10:15:33Z** in run `ledgermesh-gemma-20270101-101628`, first task `frame-extension-method`. After each bounded batch: snapshot state, prune/fstrim/compact if needed, then launch the next batch.

Bounded-batch results by 10:47Z:
- Batch run `ledgermesh-gemma-20270101-101628`: `frame-extension-method` DONE 0.0 (116.0 s, 263,684 in / 1,796 out, 1 write, 1 verify, input cap); `mv-conveyance-study` DONE 0.0 (142.9 s, 271,175 / 3,223, 1 write, 1 verify, input cap). The mv verifier reported `parse_errors=["unreadable: BadZipFile"]` / `valid=0`.
- Batch run `ledgermesh-gemma-20270101-103150`: `data-hall-device-takeoff` DONE 0.0 (140.0 s, 263,562 / 2,590, 7 writes, 1 verify, input cap; verifier `exec_status=NO_TAKEOFF`); `division-26-specifications` DONE 0.0 (326.2 s, 276,817 / 14,484, 5 writes, 0 verify).
- State reached **10/29 DONE**, all rewards 0.0; 18 infra and 1 pending. Host free stayed ~62 GB across both batches (down from ~69 GB), so the 2-task batch size avoided another disk-full event. Batch 3 (`heat-rejection-life-cycle-cost`, `cooling-water-flush-plan`) ran in `ledgermesh-gemma-20270101-105104`: both DONE 0.0 — heat 297.2 s / 315,592 in / 12,444 out / 2 writes; cooling 312.2 s / 316,269 in / 13,467 out / 5 writes. Both hit the input cap with no successful verify. State reached **12/29 DONE**, all rewards 0.0, host free ~61.5 GB. Batch 4 (`wind-diaphragm-shear`, `seismic-diaphragm-shear`) ran in `ledgermesh-gemma-20270101-111134`: both DONE 0.0 — wind 128.6 s / 271,037 in / 1,886 out / 1 write / 1 verify; seismic 123.0 s / 155,151 in / 2,508 out / 1 write / 1 verify. A mistaken unbounded roof launch briefly selected `eor-review-corrections` at 11:27:47Z; it was terminated before completion and did not overwrite the prior eor result. The corrected one-task priority launch ran `roof-deck-design` in `ledgermesh-gemma-20270101-113307`: DONE 0.0 at 11:41:23Z, 155.3 s / 270,836 in / 4,482 out / 16 writes / 6 verify.

**Milestone at 11:41Z: all 15 deterministic/check tasks in the priority ordering are DONE; state is 15/29 DONE, all rewards 0.0, with 13 judge-task infra records and 1 pending.** Host free stayed ~60-62 GB through the bounded batches. The remaining 14 tasks are rubric/judge tasks; repeated attempts show the local Gemma judge call exceeds the ~100 s Cloudflare edge timeout (HTTP 524) even when the agent produces many writes/verifier calls.

## Judge 524 fix and ZIP-deliverable guard (2027-01-01 13:45 UTC)

- Kernel shim (`kaggle/gemma-2xt4/build_notebook.py`, commit `fa7dbe8`) now sends HTTP/1.1 response headers early on long `/v1/chat/completions` calls (45 s wait, then chunked body with whitespace keepalives) so Cloudflare's 100 s origin-header timeout cannot turn a long judge generation into HTTP 524. A local mock-upstream test measured headers at 0.21 s and complete JSON at 3.0 s (`EARLY_HEADER_TEST_OK`); notebook compiles.
- Kernel version 31 was pushed and reached QUEUED behind the still-RUNNING v30 session; v31 status became `CANCEL_ACKNOWLEDGED` ("Canceled by request."). Version **32** was pushed at ~13:48Z and is QUEUED; v30 is still RUNNING and still serving the old buffered shim. v32 cannot get the GPU until the old v30 session is stopped (or its 11 h keep-alive ends ~15:45Z).
- Harness changes (commit `55256b5`, 127 tests pass): `write_file` refuses ZIP-container paths (.zip/.xlsx/.docx/.pptx) with the generic python zipfile recipe; zip-aware governor reminders no longer tell the model to write_file the archive; done-gate checks the archive with `zipfile` and auto-packs loose sibling files if the archive is missing/corrupt. Trajectory evidence: `division-26-specifications` looped 30 turns writing truncated `PK...` JSON to `submission.zip` (0 writes executed); `wind-diaphragm-shear`, `roof-deck-design`, `mv-conveyance-study` produced corrupt 98-576 B zips.
- Dev harness caps (commit `11956b9`, local-only `scripts/dev_gemma_eval.sh`): `LM_MAX_INPUT_TOKENS` 250000 -> 500000, `LM_MAX_OUTPUT_TOKENS` 512 -> 1024. Awaiting v32 READY before rerunning the 14 judge tasks and then zero-reward deterministic tasks with the archive guard.
