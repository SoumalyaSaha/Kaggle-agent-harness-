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

## Status (measured, 2026-12-16)

| Piece | State |
|---|---|
| Repo skeleton (`submission.yaml`, `serve.py`, `harness.py`, `LICENSE`) | Done; `kit validate` passes |
| Base agent loop (adapted from Google's `custom-openai` sample) | Done (see Attribution) |
| Unit registry + conversion (`ledgermesh/units.py`) | Done, tested |
| Cross-file identity graph (`ledgermesh/identity.py`) | Done, tested |
| Hard-constraint register + done-gate (`ledgermesh/register.py`) | Done, tested |
| Verifiers + dirty-bit cache (`ledgermesh/verifiers.py`), `verify_ledger` tool | Done, tested |
| Spreadsheet formula audit (`ledgermesh/formulas.py`, via ledger `cells`) | Done, tested |
| Proof-carrying assurance card (`ledgermesh/assurance.py`) | Done, tested |
| Dev-set run producing `artifacts/` | **Not done — blocked** (no sponsored-model access; see HANDOFF.md) |
| Model A/B on dev tasks | Blocked on credits (governor-capped rerun: 0.000 in 737 s / 282k input vs uncapped 2198 s / 741k — deliverable now written early, still incomplete; afford 3355 after rotation — see HANDOFF.md session 6) |
| Gemma 2×T4 Kaggle tunnel | GGUF verified (16,795,999,232 B) and private-dataset upload in progress; notebook ready (`kaggle/gemma-2xt4/`) — push/tunnel pending upload (HANDOFF session 7) |
| Geometry verifier, Work IR, CEGIS repair, metamorphic fuzz, governor, scheduler, bandit | Planned (see HANDOFF.md roadmap) |

## Dev model (local only — GLM-5.2 via OpenRouter)

Day-to-day dev/ablation runs use `z-ai/glm-5.2` on OpenRouter
(OpenAI-compatible, `https://openrouter.ai/api/v1`). The key is read from
the `OPENROUTER_API_KEY` environment variable only — never committed,
never printed. `scripts/dev_check.sh` (WSL/Linux) builds a temporary
dev entry declared on that model and runs `kit validate` + `kit check`
against it; the committed `submission.yaml` keeps the sponsored model.
Dev-entry outputs (including any `artifacts/`) are for iteration only
and must never be submitted. See HANDOFF.md for the key-visibility
blocker measured in this session's environment.

`artifacts/` is intentionally absent: per the competition rules it must be
exported by `eval/run.py` from this harness on the declared model, never
hand-made. Until that run happens the entry scores 0 on the dev set and
`kit check` cannot report `ready to submit`.

## Model

`submission.yaml` declares `google-cloud/claude-opus-5-5` as a **placeholder**
(the strongest sponsored model for this OpenAI-compatible harness; same
choice as the `plan-verify` sample). It has not been A/B-measured on the dev
set. The harness reads `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME`
from the environment (set by the evaluator), so switching models needs no
code change — but `artifacts/` must be regenerated with eval/run.py after
any switch, and `model_api` must match the model that produced them.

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
submission.yaml     model declaration (placeholder), install + serve commands
serve.py            entry point: taskbridge.run(harness.solve)
harness.py          agent loop (custom-openai base) + verify_ledger + done-gate
taskbridge.py       serve protocol (upstream sample, unchanged)
ledgermesh/         units.py, identity.py, register.py, verifiers.py (stdlib only)
tests/              unittest suites for the four modules (48 tests)
requirements.txt    openai + websockets (upstream pins)
LICENSE             Apache-2.0
HANDOFF.md          exact status, measured numbers, blockers, next steps
```

## Run the tests (no model, no Docker needed)

```bash
python -m unittest discover -s tests -v
```

## Run the kit (needs Docker + a model proxy; see HANDOFF.md blockers)

On Linux/WSL2 (the kit uses POSIX `fcntl`; it does not run on native
Windows):

```bash
uv run python -m kit validate <entry>          # submission.yaml only
uv run python -m kit check <entry>             # full local checks
uv run python eval/run.py <entry>              # dev set -> artifacts/
```

## Fair play

No task answers are hard-coded and no task detection/branching exists:
the ledger schema and verifiers are generic engineering machinery.
The harness never reads `artifacts/`, dev-set graders, or reference
files at build or run time. `artifacts/` will be produced only by
`eval/run.py` (see HANDOFF.md).

## Attribution

`harness.py` and `taskbridge.py` are adapted from Google's
`sample_submissions/custom-openai` in
[google-research/ple](https://github.com/google-research/ple)
(Apache-2.0; starter commit `5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2`).
LedgerMesh modifications to `harness.py` are marked in its header;
the `ledgermesh/` package and tests are original work under
`LICENSE` (Apache-2.0).
