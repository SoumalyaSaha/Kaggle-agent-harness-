# HANDOFF — LedgerMesh v2, session of 2026-12-16

Exact status at handoff. Every number below was measured in this session.
Nothing is claimed that was not run.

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
