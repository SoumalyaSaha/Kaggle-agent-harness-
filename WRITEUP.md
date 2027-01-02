# LedgerMesh: an engineering-answer harness with a ledger done-gate

## Cover

- **Submission:** LedgerMesh (`ledgermesh`)
- **Declared model:** `google-cloud/claude-opus-5-5` (Google-sponsored; supplied by hidden evaluation)
- **Local development model:** Gemma 4 26B A4B Q4 GGUF on Kaggle 2xT4 via a local tunnel (evidence only; never submitted as declared-model artifacts)
- **Domain:** multi-document engineering tasks (structural, mechanical, electrical, civil)
- **Measured status (2027-01-02):** submission code complete and CPU-tested (127 tests pass); `artifacts/` not exported and submission is **not ready** (see Section 2)

## 1. What LedgerMesh does

LedgerMesh runs an agent loop over a task container and keeps a *ledger*
beside the deliverables: every quantity that appears in more than one file
is a mention with file, locator, value and unit; every binding constraint
is a register row. Deterministic verifiers run on every ledger:

1. **Identity consistency** -- mentions of the same quantity from different
   files are converted to SI and must agree within a relative tolerance.
2. **Constraint evaluation** -- each machine-checkable register row is
   compared with its entity's consensus value.
3. **Done-gate** -- completion is refused while a hard constraint fails or
   is unverified, or while the named deliverable has not been written.

The model can finish only after it has called `verify_ledger` and fixed
what the report names (or waived a constraint with a recorded reason).
The harness also rejects text `write_file` calls to ZIP-container
deliverables (`.zip`, `.xlsx`, `.docx`, `.pptx`), validates archives at
finish time, and auto-packs loose sibling files into a valid ZIP when
needed.

## 2. Submission status and declared model

Measured on the current repository using the official kit in WSL:

| Command | Measured result |
|---|---|
| `kit validate` | **PASS** -- `ok: ledgermesh, google-cloud/claude-opus-5-5 (Claude Opus 5.5); egress none` |
| `kit artifacts` | **REFUSED** -- `no artifacts/ folder: 0 of 29 dev tasks usable, 29 missing`; instructs running `uv run python eval/run.py <your entry>` and committing its output |
| `kit check` | `[PASS] submission.yaml`; `[FAIL] model: not set: MODEL_PROXY_URL, MODEL_PROXY_KEY`; `not ready` |
| Unit suite | `127 passed` (`python -m pytest -q`) |
| Syntax | `python -m py_compile harness.py serve.py taskbridge.py` OK |

`artifacts/` is absent and is intentionally never hand-created or edited.
It must be exported by the official `eval/run.py` from this submitted
harness on the declared `google-cloud` model. No sponsored-model
credentials or model proxy are configured in this environment, so that
run has not happened and `kit check` cannot report `ready to submit`.
`google-cloud/claude-opus-5-5` is a declared choice, not an A/B-measured
winner locally; the harness reads the evaluator-provided `MODEL_*`
environment variables so the hidden evaluation can serve it.

## 3. Measured offline verification results

### 3.1 Salted metamorphic verifier fuzz (`scripts/fuzz_verifier.py`)

Recorded in `measurements/fuzz_verifier.json` (salt `20261225`):

- **Fault detection:** 55/60 injected faults detected, recall **0.9167**
  (previous scripted suite: 6/7 = 0.8571).
- **False positives:** 0/40 clean variants flagged, false-positive rate
  **0.000**, precision **1.0**.
- **Only miss family:** `duplicate_cross_group` 0/5 (a duplicate
  file+locator copied across different identity groups). Every other
  family was fully detected: `cross_file_mismatch` 6/6,
  `formula_hardcoded` 5/5, `sign_flip` 6/6, `unit_swap_dimension` 3/3,
  `duplicate_locator` 3/3, `missing_entity` 6/6, `formula_bad` 7/7,
  `unit_swap_scale` 4/4, `stale_revision` 4/4, `formula_unresolved_ref`
  2/2, `unknown_mention_unit` 3/3, `bad_threshold_unit` 1/1,
  `constraint_violation` 5/5.
- **Clean families (all 0 flagged):** base 6, rounding within tolerance 3,
  extra agreeing mention 6, waived violation 8, reordered 9, soft
  violation 8.

![Verifier fuzz results](figures/fig2_verifier.png)

### 3.2 Dirty-bit cache (`scripts/measure_dirty_bit.py`)

Recorded in `measurements/dirty_bit.json`:

| Metric | Measured |
|---|---|
| Workload | 120 entities, 60 constraints, 40 steps, 5 repeats |
| Report mismatches (full vs cached) | **0** |
| Full wall time | 10.5113 s |
| Cached wall time | 4.9732 s |
| Wall-time reduction | **52.69%** |
| Group recomputation | 800 / 24,000 groups (**96.67%** cut) |
| Constraint-row recomputation | 430 / 12,000 rows (**96.42%** cut) |

![Dirty-bit cache results](figures/fig3_dirty_bit.png)

### 3.3 Done-gate and tool-call salvage ablation (`scripts/measure_gate_ablation.py`)

Re-run offline on the current harness:

- **Done-gate on:** blocks 3/4 states (no write/no ledger, deliverable
  written/no ledger, ledger verified/no write); **gate off:** blocks 0/4.
  The only unblocked state under the gate is deliverable-written *and*
  ledger-verified.
- **Tool-call salvage:** 4/5 samples recovered. All three truncated JSON
  samples (`write_file` mid-content, `verify_ledger` mid-array, `bash`
  mid-command) were recovered; a complete call already parsed and was
  preserved; the prose sample was correctly not treated as a tool call.

## 4. Local development runtime (Gemma on Kaggle 2xT4)

Measured kernel v30 gates at READY:

| Gate | Measured |
|---|---|
| Hardware | 2x T4 visible |
| Model file | GGUF 16,795,999,232 bytes |
| GPU residency | `GPU_RESIDENCY_OK total_used_MiB=17772` |
| Local inference | `LOCAL_INFERENCE_OK tokens=32 seconds=1.06 tok_per_sec=30.08` |
| Tool-call gate | `status=200`, calculator (`2+2`) |
| Context | server started with `-c 32768` |

A local mock-upstream test of the early-header streaming shim measured
response headers at 0.21 s and complete JSON at 3.0 s
(`EARLY_HEADER_TEST_OK`). Kernel v32 (containing the shim fix) was
pushed and queued behind the still-running v30; accelerator work is
frozen and is not submission-critical.

![Local runtime gates](figures/fig1_runtime.png)

## 5. Phase 3 dev-set run (local Gemma evidence only)

Measured 29-task state at `dev29_state/p3_v1/state.json`:

- **15 DONE**, every reward **0.000**
- **13 infra_failed** (rubric-judge HTTP 524/unavailable and earlier
  local Docker/disk/build failures)
- **1 pending** (`pre-application-capacity-response`)

The recorded numeric mean over the 15 DONE tasks is **0.000**; there is
no complete 29-task mean. These are local Gemma-harness measurements,
not declared-model scores.

| Task (DONE) | Sec | Writes | verify calls | Reward |
|---|---:|---:|---:|---:|
| cooling-water-flush-plan | 312.0 | 5 | 0 | 0.000 |
| data-center-site-model | 400.5 | 14 | 1 | 0.000 |
| data-hall-device-takeoff | 140.0 | 7 | 1 | 0.000 |
| data-hall-mep-routing | 278.3 | 23 | 1 | 0.000 |
| data-hall-mep-routing-offset | 280.5 | 1 | 3 | 0.000 |
| division-26-specifications | 326.0 | 5 | 0 | 0.000 |
| fire-test-validation-memo | 99.6 | 0 | 0 | 0.000 |
| foundation-strategy | 379.9 | 1 | 6 | 0.000 |
| frame-extension-method | 116.0 | 1 | 1 | 0.000 |
| heat-rejection-life-cycle-cost | 297.0 | 2 | 0 | 0.000 |
| landscape-sheet-revision | 259.8 | 0 | 0 | 0.000 |
| mv-conveyance-study | 143.0 | 1 | 1 | 0.000 |
| roof-deck-design | 155.0 | 16 | 6 | 0.000 |
| seismic-diaphragm-shear | 123.0 | 1 | 1 | 0.000 |
| wind-diaphragm-shear | 129.0 | 1 | 1 | 0.000 |

Total wall time across the 15 DONE tasks was 3439.6 s (mean 229.3 s).
Observed deterministic-failure taxonomy from verifier outputs:
corrupt/fake ZIPs (`BadZipFile`, `ERR_NO_SUBMISSION`), missing takeoff
(`NO_TAKEOFF`), invalid IFC (`EXTRACTION_FAILED` / `no_buildings`),
script errors (`FileNotFoundError input/model.ifc`, `ImportError
get_info`), input-cap loops, and no deliverable collected. Two rubric
tasks ran the agent to completion but got no reward because the local
judge returned HTTP 524/unavailable (`eor-review-corrections`, 205.3 s,
261,493 input / 2,125 output tokens, 1 write, 1 verify;
`engineers-estimate-check`, 372.5 s, 266,427 input / 11,484 output
tokens, 19 writes, 1 verify).

## 6. Cost

No declared-model API cost or GPU cost has been measured. The local
Gemma Phase 3 evidence used 3439.6 s of wall time over 15 DONE tasks
on 2xT4 plus the tunnel; this is not a cost estimate for the hidden
`google-cloud/claude-opus-5-5` evaluation.

## 7. Limitations and blockers

- **No `artifacts/` directory:** generating valid artifacts requires the
  official `eval/run.py` run on the declared `google-cloud` model. No
  sponsored-model access is available locally, so the submission cannot
  pass `kit artifacts` or reach `ready to submit`. Gemma/LOCAL artifacts
  are not substituted.
- **Declared model not locally measured:** `google-cloud/claude-opus-5-5`
  is a placeholder choice, not an A/B winner measured here.
- **Local answer quality:** every measured local Gemma task scored 0.000;
  the harness mechanics (gate, salvage, archive validation, path
  resolution, context handling) are what the local evidence supports.
- **Incomplete dev coverage:** 13 infra failures and 1 pending task mean
  no 29-task mean exists; repeated rubric-judge timeouts (HTTP 524) and
  local Docker/disk/network incidents caused the gaps.
- **Known verifier blind spot:** cross-group duplicate file+locator
  faults are not detected (`duplicate_cross_group` 0/5 in the fuzz run).
