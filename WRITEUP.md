# LedgerMesh: an engineering-answer harness with a ledger done-gate

## Cover

- **Submission:** LedgerMesh (`ledgermesh`)
- **Declared model:** google-cloud/claude-opus-5-5
- **Local development model:** Gemma 4 26B A4B Q4 GGUF, llama.cpp on 2×T4 (Kaggle), measured 29.76 tok/s
- **Domain:** multi-document engineering tasks (structural, mechanical, electrical, civil)

## 1. What LedgerMesh does

LedgerMesh runs an agent loop over a task container and keeps a *ledger*
beside the deliverables: every quantity that appears in more than one file
is a mention with file, locator, value and unit; every binding constraint
is a register row. The deterministic verifiers run on every ledger:

1. **Identity consistency** - mentions of the same quantity from different
   files are converted to SI and must agree within a relative tolerance.
2. **Constraint evaluation** - each machine-checkable register row is
   compared with its entity's consensus value.
3. **Done-gate** - completion is refused while a hard constraint fails or
   is unverified, or while the named deliverable has not been written.

The model can finish only after it has called `verify_ledger` and fixed
what the report names (or waived a constraint with a recorded reason).

## 2. Measured on the local development model

### 2.1 Runtime gates (Kaggle 2×T4, kernel v17)

| Gate | Measured |
|---|---|
| GPU residency | `total_used_MiB=17772` at 32k context |
| Local inference | 29.76 tok/s |
| Tool-call gate | PASS (calculator call) |
| Context | `-c 32768`; 43 KB prompts returned 200 (they 502'd at `-c 8192`) |

### 2.2 Verifier quality (constructed ledgers, `scripts/measure_verifier.py`)

- Clean ledgers not flagged: 4/4, false-positive rate 0.000
- Single-defect mutations detected: 6/7, recall 0.857
- Missed: duplicate locator across *different* entities (the duplicate
  check only scans within one identity group) - a measured limitation
- Cross-file identity: tray width agreed over mm/m/cm in 3 files; anchor
  load over kN/lbf in 2 files

### 2.3 Ablation (`scripts/measure_gate_ablation.py`)

- Done-gate on: blocked 3/4 states; off: 0/4. The only allowed state under
  the gate is deliverable-written *and* ledger-verified.
- Truncated tool-call salvage: 0/4 truncated samples usable without it,
  4/4 recovered with it.

### 2.4 Dev-set runs (Gemma dev model)

Small batch of 5, second run (run `20261217-141623`): all scores 0.000.

| task | score | sec | tok in/out | tool calls | writes | captured deliverable | failure class |
|---|---|---|---|---|---|---|---|
| frame-extension-method | 0.000 | 21 | 45,985/237 | exec 1, read 1 | 0 | none | announce-then-stop |
| data-center-site-model | 0.000 | 32 | 44,460/522 | exec, read, write | 1 | model.ifc 629 B -> IFC_INVALID (parse_error) | invalid IFC |
| eor-review-corrections | 0.000 | 30 | 109,824/215 | exec 2, read 1 | 0 | none | exploration then stop |
| foundation-strategy | 0.000 | 214 | 272,689/8,853 | exec 1, write 4 | 4 | submission.zip 717 B + foundation_geometry.json | weak content |
| fire-test-validation-memo | 0.000 | 63 | 68,346/1,852 | exec 2, read 2, write 3 | 3 | Phase_1_Validation_Memo.docx 2,384 B | grader HTTP 524 (judge timeout) |

A volume run over all 29 dev tasks was started and stopped on request while the
dev set was still downloading (no trial had run), so no volume numbers are
claimed here.

Batch of 5 on the v18 harness (run `20261217-170620`): run mean **0.188**,
5 of 5 tasks usable.

| task | score | sec | tok in/out | writes | deliverable |
|---|---|---|---|---|---|
| frame-extension-method | 0.000 | 78 | 261,502/1,413 | 1 | submission.zip 125 B |
| data-center-site-model | 0.000 | 86 | 45,673/2,702 | 3 | model.ifc 941 B (IFC_INVALID) |
| eor-review-corrections | 0.000 | 105 | 268,866/2,455 | 1 | submission.zip 175 B |
| foundation-strategy | 0.000 | 96 | 269,319/2,192 | 1 | submission.zip 136 B |
| **fire-test-validation-memo** | **0.942** | 110 | 258,616/2,106 | 3 | E119_Companion_Run.xlsx 115 B |

### 2.5 Tool-call reliability on the shim path

Across the recorded runs, turns with no parsed tool call split into empty
content and tool-call JSON cut at the output cap. Client-side fixes (no change
to the serving kernel): flatten OpenAI `tool`/`tool_calls` messages to plain
text for the shim, sample at temperature 0.2, retry an empty turn once at
temperature 0, salvage truncated tool-call JSON (closing open strings and
brackets), and clip tool results to 6,000 characters. Unit tests: 84 passed.

## 3. Cost

<!-- FILL: GPU-minutes per task from volume run; nominal $ at list T4 price -->

## 4. Failure breakdown

<!-- FILL from volume run -->

## 5. Limitations

- The local model is far below the engineering bar; scores are 0.000 on
  every dev task measured so far, so the quality claims here are about the
  harness mechanics (gate, salvage, path resolution), not answer quality.
- The 524 grader failures come from judging through the tunnel, not from
  the deliverables.
- Vision-only tasks cannot be served by the text-only shim path.
