# LedgerMesh v2 — PLE competition harness

LedgerMesh is an entry for Google's Agent Harness competition on
[Physical-Engineering's Last Exam](https://ple-bench.com) (85 tasks: 29 dev,
56 hidden; isolated 2 CPU / 4 GB containers; no internet; MCP tools).

The core idea: engineering deliverables fail when the same quantity is
stated differently in the memo, the workbook, the drawing, the schedule and
the bill of materials, or when a binding requirement is quietly broken.
LedgerMesh keeps a **ledger** of quantities and constraints, verifies it
deterministically (no model in the loop), and refuses to finish while hard
problems remain.

## Status (measured, 2027-01-02)

| Piece | State |
|---|---|
| Submission entry (`submission.yaml`, `serve.py`, `harness.py`, `taskbridge.py`) | `kit validate` **PASS** on current HEAD (`ok: ledgermesh, google-cloud/claude-opus-5-5 (Claude Opus 5.5); egress none`) |
| Unit/integration suite | **127 passed** (`python -m pytest -q`); `py_compile` OK for entry modules |
| Verifier package (`ledgermesh/`: units, identity, register, verifiers, formulas, assurance, workir, repair, rating) | Complete, tested |
| Archive deliverable guard + auto-pack | Complete (rejects text writes to `.zip/.xlsx/.docx/.pptx`, validates at finish, packs loose siblings); tested |
| Verifier fuzz (`measurements/fuzz_verifier.json`) | 55/60 faults detected, recall **0.9167**; 0/40 clean flagged, FP **0.000**, precision **1.0**; only miss family `duplicate_cross_group` 0/5 |
| Dirty-bit cache (`measurements/dirty_bit.json`) | 0 mismatches; wall cut **52.69%**; recompute cuts **96.67%** groups / **96.42%** constraint rows |
| Gate/salvage ablation | Done-gate on blocks **3/4** states vs off **0/4**; salvage recovers **4/5** samples (all 3 truncated JSON cases) |
| Local Gemma Phase 3 dev run (`dev29_state/p3_v1/state.json`) | **15/29 DONE, all rewards 0.000**; 13 `infra_failed`; 1 pending; no 29-task mean |
| `artifacts/` | **Not exported — blocked.** `kit artifacts` refuses: `no artifacts/ folder: 0 of 29 dev tasks usable, 29 missing` |
| `kit check` | `[PASS] submission.yaml`; `[FAIL] model: not set: MODEL_PROXY_URL, MODEL_PROXY_KEY`; **not ready** |

`artifacts/` is intentionally absent: per the competition rules it must be
exported by official `eval/run.py` on the declared Google-sponsored model,
never hand-created or edited. No sponsored-model credentials/proxy are
configured in this environment, so the entry is **not ready to submit**
and scores 0 on the dev set until that official run is completed. Local
Gemma outputs (including any local artifacts) are development evidence
only and must never be submitted. See `HANDOFF.md` for the full measured
history and exact blocker state.

## Model

`submission.yaml` declares `google-cloud/claude-opus-5-5` — a
Google-sponsored model chosen as the strongest option for this
OpenAI-compatible harness. It is a declared choice, **not** an
A/B-measured local winner: no sponsored-model access was available in the
build environment. The harness reads `MODEL_BASE_URL` / `MODEL_API_KEY` /
`MODEL_NAME` from the evaluator-set environment, so switching models
needs no code change; `artifacts/` must be regenerated with official
`eval/run.py` if `model_api` changes.

Local-only development used Gemma 4 26B A4B Q4 GGUF on Kaggle 2xT4 via a
local tunnel. Measured kernel v30 gates: 2x T4, GGUF 16,795,999,232 B,
`GPU_RESIDENCY_OK total_used_MiB=17772`, `LOCAL_INFERENCE_OK` 32 tokens in
1.06 s (30.08 tok/s), calculator tool-call gate status 200. Accelerator
work is frozen and not submission-critical; kernel v32 (early-header shim)
remains queued behind v30.

## How the verification layer works

The model maintains a JSON ledger and calls the `verify_ledger` tool
(runs in the harness container, standard library only — no model call, no
network):

```json
{
  "mentions": [
    {"id": "wb1", "file": "calc.xlsx", "locator": "B4", "label": "Roof dead load",
     "value": 12.5, "unit": "kPa", "entity": "roof_dl"},
    {"id": "md1", "file": "memo.docx", "locator": "§3.2", "label": "Roof dead load",
     "value": 12.5, "unit": "kPa", "entity": "roof_dl"}
  ],
  "constraints": [
    {"id": "DL-MAX", "kind": "hard", "entity": "roof_dl", "op": "<=",
     "threshold": 15, "threshold_unit": "kPa"}
  ]
}
```

- **Identity graph**: mentions sharing an `entity` key (or explicitly
  linked) are one quantity. They must agree after unit conversion
  (relative tolerance 1e-3 by default), have compatible dimensions, and
  use known units. Identity is always asserted explicitly — the graph
  never guesses links from labels.
- **Units**: ~90 registered units (length, area, volume, mass, force,
  pressure, energy, power, temperature with affine degC/degF handling,
  angle as its own dimension, electric, currency codes that never
  convert into each other) plus compound parsing (`kip/ft`, `Btu/h`,
  `kg/m3`, `m/s^2`, superscripts, aliases).
- **Constraint register**: every binding requirement is a row
  (`hard`/`soft`, description, optional entity/op/threshold). Machine-
  checkable rows are evaluated against the entity's consensus SI value.
- **Done-gate**: finishing is refused (once per distinct blocker set)
  while the last `verify_ledger` report has findings or failing /
  unverified hard constraints. Waivers require a recorded reason.
  Disable with `LEDGERMESH_DONE_GATE=off` (not recommended for scored runs).
- **Dirty-bit cache**: `VerificationCache` re-verifies only groups whose
  mentions changed.

## Layout

```
submission.yaml     model declaration, install + serve commands
serve.py            entry point: taskbridge.run(harness.solve)
harness.py          agent loop (custom-openai base) + verify_ledger + done-gate + archive guard
taskbridge.py       serve protocol (upstream sample, unchanged)
ledgermesh/         units.py, identity.py, register.py, verifiers.py, formulas.py,
                    assurance.py, workir.py, repair.py, rating.py (stdlib only)
tests/              pytest/unittest suites (127 tests)
scripts/            offline measurement and dev scripts
measurements/       recorded fuzz and dirty-bit measurement JSON
figures/            writeup figures generated from measured data
requirements.txt    openai + websockets (upstream pins)
LICENSE             Apache-2.0
WRITEUP.md          measured-only writeup and explicit blockers
HANDOFF.md          exact status, measured numbers, blockers, next steps
```

## Run the tests (no model, no Docker needed)

```bash
python -m pytest -q
```

## Run the kit (Linux/WSL2; needs Docker + model proxy for `check`/`run`)

The kit uses POSIX `fcntl`; it does not run on native Windows.

```bash
uv run python -m kit validate <entry>          # submission.yaml only (PASSes)
uv run python -m kit artifacts <entry>         # REFUSED while artifacts/ is absent
uv run python -m kit check <entry>             # fails at model env without MODEL_PROXY_URL/KEY
uv run python eval/run.py <entry>              # official dev set -> artifacts/ (declared model required)
```

## Fair play

No task answers are hard-coded and no task detection/branching exists:
the ledger schema and verifiers are generic engineering machinery.
The harness never reads `artifacts/`, dev-set graders, or reference
files at build or run time. `artifacts/` will be produced only by the
official `eval/run.py` on the declared model.

## Attribution

`harness.py` and `taskbridge.py` are adapted from Google's
`sample_submissions/custom-openai` in
[google-research/ple](https://github.com/google-research/ple)
(Apache-2.0; starter commit `5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2`).
LedgerMesh modifications to `harness.py` are marked in its header;
the `ledgermesh/` package and tests are original work under
`LICENSE` (Apache-2.0).
