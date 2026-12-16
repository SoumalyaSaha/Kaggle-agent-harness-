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
