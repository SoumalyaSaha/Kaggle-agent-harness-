#!/usr/bin/env python3
# Copyright 2026 LedgerMesh contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Salted metamorphic fuzzing of the deterministic verifier.

Builds one clean synthetic multi-file ledger (constructed data only, no
benchmark dataset files), injects a salted set of known faults into deep
copies (unit swaps, stale revision values, cross-file mismatches, sign
flips, duplicate locators, constraint/threshold/entity faults, formula
faults), and measures recall. Clean salted variants measure precision
(false positives). Every fault family and detection outcome is reported.

Detection = the verifier report's ``ok`` is False (identity finding,
formula finding, or gate blocker). Faults outside the verifier's stated
invariants (e.g. a duplicate file+locator shared across two different
identity groups) are reported honestly as misses.

Usage:
  python3 scripts/fuzz_verifier.py --salt 20261225 --faults 60 --clean 40 \
      --json measurements/fuzz_verifier.json
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ledgermesh import units  # noqa: E402
from ledgermesh.verifiers import verify_ledger  # noqa: E402

# dimension -> units (all linear, offset 0)
DIM_UNITS = {
    "length": ["mm", "cm", "m", "km", "in", "ft"],
    "force": ["N", "kN", "MN", "lbf"],
    "pressure": ["Pa", "kPa", "MPa", "bar", "psi"],
    "flow": ["m3/h", "L/s", "m3/s"],
    "time": ["s", "min", "h"],
    "mass": ["kg", "g", "t", "lb"],
    "power": ["W", "kW", "MW"],
    "area": ["m2"],
}

# (entity, dimension, consensus SI value, unit for constraint, op, threshold)
ENTITIES = [
    ("tray_width", "length", 0.6, "mm", ">=", 500.0),
    ("span", "length", 2.4, "m", None, None),
    ("anchor_load", "force", 12000.0, "kN", "<=", 20.0),
    ("brace_force", "force", 4500.0, "kN", "<=", 10.0),
    ("design_pressure", "pressure", 350000.0, "kPa", "<=", 500.0),
    ("chw_flow", "flow", 0.025, "m3/h", ">=", 40.0),
    ("cycle_time", "time", 7200.0, "h", "<=", 3.0),
    ("equipment_mass", "mass", 2500.0, "t", "<=", 5.0),
    ("shaft_power", "power", 75000.0, "W", ">=", 50.0),
    ("floor_area", "area", 1.8, "m2", ">=", 1.5),
]
SINGLE_ENTITY = ("min_tension", "force", 5000.0, "N", ">=", 1000.0)

FILES = ["drawings/plan.pdf", "calcs/calc.md", "vendor/data.csv"]


def _raw_from_si(si: float, unit: str) -> float:
    spec = units.parse_unit(unit)
    return (si - spec.offset) / spec.factor


def clean_base() -> dict:
    """A consistent synthetic multi-file ledger with constraints + cells."""
    mentions: list[dict] = []
    constraints: list[dict] = []
    for i, (ent, dim, si, cunit, op, thr) in enumerate(ENTITIES):
        us = DIM_UNITS[dim]
        # first mention in mm/s-calibrated unit, others converted
        for j in range(min(3, max(2, len(us)))):
            if j >= len(us):
                break
            unit = us[j % len(us)]
            if j == 1 and unit == us[0]:
                unit = us[-1]
            if j == 2 and unit in (us[0], us[1]):
                unit = us[-1]
            mentions.append({
                "id": f"m{i}_{j}",
                "file": FILES[j % len(FILES)],
                "locator": f"P{i}{j}",
                "label": ent,
                "value": round(_raw_from_si(si, unit), 9),
                "unit": unit,
                "entity": ent,
            })
        if op:
            constraints.append({
                "id": f"c{i}", "kind": "hard",
                "description": f"{ent} {op} {thr} {cunit}",
                "entity": ent, "op": op, "threshold": thr,
                "threshold_unit": cunit,
            })
    ent, dim, si, cunit, op, thr = SINGLE_ENTITY
    mentions.append({
        "id": "ms_0", "file": "specs/report.md", "locator": "N1",
        "label": ent, "value": si, "unit": cunit, "entity": ent,
    })
    constraints.append({
        "id": "cs0", "kind": "hard",
        "description": f"{ent} {op} {thr} {cunit}",
        "entity": ent, "op": op, "threshold": thr,
        "threshold_unit": cunit,
    })
    cells = [
        {"file": "workbook/model.xlsx", "sheet": "Sizing", "cell": "A1",
         "kind": "value", "text": "120", "expect_formula": False},
        {"file": "workbook/model.xlsx", "sheet": "Sizing", "cell": "A2",
         "kind": "value", "text": "80", "expect_formula": False},
        {"file": "workbook/model.xlsx", "sheet": "Sizing", "cell": "B1",
         "kind": "formula", "text": "=A1/1000", "expect_formula": True},
        {"file": "workbook/model.xlsx", "sheet": "Sizing", "cell": "B2",
         "kind": "formula", "text": "=SUM(A1:A2)", "expect_formula": True},
    ]
    return {
        "mentions": mentions,
        "constraints": constraints,
        "waivers": [],
        "cells": cells,
        "complete_sheets": [],
    }


def _entity_mentions(p: dict, ent: str) -> list[dict]:
    return [m for m in p["mentions"] if m.get("entity") == ent]


def _multi_entities(p: dict) -> list[str]:
    counts: dict[str, int] = {}
    for m in p["mentions"]:
        counts[m["entity"]] = counts.get(m["entity"], 0) + 1
    return [e for e, n in counts.items() if n >= 2]


def _dim_of_unit(unit: str) -> str:
    dims = units.parse_unit(unit).dims
    for name, us in DIM_UNITS.items():
        if units.parse_unit(us[0]).dims == dims:
            return name
    raise KeyError(unit)


def _constraint_dict(p: dict, cid: str) -> dict:
    return next(c for c in p["constraints"] if c["id"] == cid)


def _violate_constraint(p: dict, c: dict) -> None:
    """Moves every mention of c.entity to a consensus that violates c."""
    lim = units.canonical(float(c["threshold"]), c["threshold_unit"])
    op = c["op"]
    delta = max(abs(lim) * 0.25, 1.0)
    if op in (">=", ">"):
        target = lim - delta
    elif op in ("<=", "<"):
        target = lim + delta
    elif op == "==":
        target = lim + delta
    else:  # "!="
        target = lim
    for m in _entity_mentions(p, c["entity"]):
        m["value"] = _raw_from_si(target, m["unit"])


# --- fault injectors (mutate a copy, return (payload, description)) -----

def f_unit_swap_dimension(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    m = rng.choice(ms)
    dim = _dim_of_unit(m["unit"])
    other = rng.choice([d for d in DIM_UNITS if d != dim])
    unit = rng.choice(DIM_UNITS[other])
    m["unit"] = unit
    return p, f"{ent}/{m['id']}: unit -> {unit} (dimension swap)"


def f_unit_swap_scale(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    m = rng.choice(ms)
    dim = _dim_of_unit(m["unit"])
    alts = [u for u in DIM_UNITS[dim] if u != m["unit"]]
    unit = rng.choice(alts)
    m["unit"] = unit
    return p, f"{ent}/{m['id']}: unit -> {unit} (same dimension, value kept)"


def f_stale_revision(p, rng):
    ent = rng.choice(_multi_entities(p))
    m = rng.choice(_entity_mentions(p, ent))
    factor = rng.choice([0.55, 0.7, 0.8, 0.85, 1.2, 1.35, 1.6])
    m["value"] = m["value"] * factor
    return p, f"{ent}/{m['id']}: value x{factor} (stale revision)"


def f_cross_file_mismatch(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    a = rng.choice(ms)
    rest = [m for m in ms if m["file"] != a["file"]] or [
        m for m in ms if m is not a
    ]
    b = rng.choice(rest)
    sa = units.canonical(a["value"], a["unit"])
    ratio = rng.choice([0.8, 0.9, 1.1, 1.25])
    b["value"] = _raw_from_si(sa * ratio, b["unit"])
    return p, (f"{ent}/{b['id']} ({b['file']}): value set to"
               f" {ratio}x {a['file']} value")


def f_sign_flip(p, rng):
    # Prefer a multi-mention entity, else the single lower-bound entity.
    multi = [e for e in _multi_entities(p)
             if any(m["value"] for m in _entity_mentions(p, e))]
    if multi and rng.random() < 0.6:
        ent = rng.choice(multi)
        m = rng.choice([x for x in _entity_mentions(p, ent) if x["value"]])
        m["value"] = -m["value"]
        return p, f"{ent}/{m['id']}: sign flipped to {m['value']}"
    # Negate the single mention (lower-bound entity).
    m = _entity_mentions(p, SINGLE_ENTITY[0])[0]
    m["value"] = -abs(SINGLE_ENTITY[2])
    return p, f"{SINGLE_ENTITY[0]}/{m['id']}: sign flipped negative"


def f_duplicate_locator(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    a, b = rng.sample(ms, 2)
    b["file"], b["locator"] = a["file"], a["locator"]
    return p, (f"{ent}/{b['id']}: file+locator -> {a['file']}:"
               f"{a['locator']} (duplicate inside group)")


def f_duplicate_cross_group(p, rng):
    ents = sorted({m["entity"] for m in p["mentions"]})
    e1, e2 = rng.sample(ents, 2)
    a = rng.choice(_entity_mentions(p, e1))
    b = rng.choice(_entity_mentions(p, e2))
    b["file"], b["locator"] = a["file"], a["locator"]
    return p, (f"{e2}/{b['id']}: file+locator copied from {e1}/{a['id']}"
               " (duplicate across groups)")


def f_constraint_violation(p, rng):
    cids = [c["id"] for c in p["constraints"] if c.get("op")]
    c = _constraint_dict(p, rng.choice(cids))
    _violate_constraint(p, c)
    return p, (f"constraint {c['id']}: all {c['entity']} mentions moved"
               f" to violate {c['op']} {c['threshold']} {c['threshold_unit']}")


def f_bad_threshold_unit(p, rng):
    c = rng.choice([c for c in p["constraints"] if c.get("op")])
    c["threshold_unit"] = "furlong"
    return p, f"constraint {c['id']}: threshold_unit -> furlong"


def f_missing_entity(p, rng):
    c = rng.choice([c for c in p["constraints"] if c.get("op")])
    c["entity"] = "phantom_entity"
    return p, f"constraint {c['id']}: entity -> phantom_entity"


def f_unknown_unit(p, rng):
    ent = rng.choice(_multi_entities(p))
    m = rng.choice(_entity_mentions(p, ent))
    m["unit"] = "furlong"
    return p, f"{ent}/{m['id']}: unit -> furlong (unknown)"


def f_formula_hardcoded(p, rng):
    cells = [c for c in p["cells"] if c.get("expect_formula")]
    c = rng.choice(cells)
    c["kind"], c["text"] = "value", "42"
    return p, f"cell {c['cell']}: formula replaced by value 42"


def f_formula_bad(p, rng):
    cells = [c for c in p["cells"] if c["kind"] == "formula"]
    c = rng.choice(cells)
    c["text"] = "=SUM(A1:A2"  # unbalanced parenthesis
    return p, f"cell {c['cell']}: malformed formula {c['text']!r}"


def f_formula_unresolved_ref(p, rng):
    cells = [c for c in p["cells"] if c["kind"] == "formula"]
    c = rng.choice(cells)
    c["text"] = "=A1+Z99"
    p["complete_sheets"] = ["workbook/model.xlsx:Sizing"]
    return p, f"cell {c['cell']}: references missing Z99 on complete sheet"


FAULT_FAMILIES = [
    ("unit_swap_dimension", f_unit_swap_dimension),
    ("unit_swap_scale", f_unit_swap_scale),
    ("stale_revision", f_stale_revision),
    ("cross_file_mismatch", f_cross_file_mismatch),
    ("sign_flip", f_sign_flip),
    ("duplicate_locator", f_duplicate_locator),
    ("duplicate_cross_group", f_duplicate_cross_group),
    ("constraint_violation", f_constraint_violation),
    ("bad_threshold_unit", f_bad_threshold_unit),
    ("missing_entity", f_missing_entity),
    ("unknown_mention_unit", f_unknown_unit),
    ("formula_hardcoded", f_formula_hardcoded),
    ("formula_bad", f_formula_bad),
    ("formula_unresolved_ref", f_formula_unresolved_ref),
]


# --- clean (benign) variants; must NOT be flagged -----------------------

def c_base(p, rng):
    return p, "clean base"


def c_rounding(p, rng):
    for m in rng.sample(p["mentions"], 4):
        m["value"] = m["value"] * (1 + rng.uniform(-0.0004, 0.0004))
    return p, "rounding within tolerance"


def c_extra_agreeing(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    dim = _dim_of_unit(ms[0]["unit"])
    unit = rng.choice(DIM_UNITS[dim])
    si = units.canonical(ms[0]["value"], ms[0]["unit"])
    p["mentions"].append({
        "id": f"extra_{rng.randint(1000, 9999)}",
        "file": "vendor/extra.csv",
        "locator": f"E{rng.randint(1, 999)}",
        "label": ent,
        "value": _raw_from_si(si, unit),
        "unit": unit,
        "entity": ent,
    })
    return p, f"extra agreeing mention for {ent} in {unit}"


def c_waived_violation(p, rng):
    c = rng.choice([c for c in p["constraints"]
                    if c.get("op") and c["id"] != "cs0"])
    _violate_constraint(p, c)
    p["waivers"].append({"id": c["id"], "reason": "owner approved deviation"})
    return p, f"violation of {c['id']} covered by a recorded waiver"


def c_reordered(p, rng):
    rng.shuffle(p["mentions"])
    rng.shuffle(p["constraints"])
    return p, "mentions and constraints reordered"


def c_soft_violation(p, rng):
    ent = rng.choice(_multi_entities(p))
    ms = _entity_mentions(p, ent)
    si = units.canonical(ms[0]["value"], ms[0]["unit"])
    # A soft target at twice the consensus (value in the mention's unit);
    # soft rows never block the done-gate.
    p["constraints"].append({
        "id": "soft_target", "kind": "soft",
        "description": "soft improvement target",
        "entity": ent, "op": ">=",
        "threshold": _raw_from_si(si * 2.0, ms[0]["unit"]),
        "threshold_unit": ms[0]["unit"],
    })
    return p, f"soft constraint on {ent} unsatisfied"


CLEAN_FAMILIES = [
    ("base", c_base),
    ("rounding_within_tol", c_rounding),
    ("extra_agreeing_mention", c_extra_agreeing),
    ("waived_violation", c_waived_violation),
    ("reordered", c_reordered),
    ("soft_violation", c_soft_violation),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--salt", type=int, default=20261225)
    ap.add_argument("--faults", type=int, default=60)
    ap.add_argument("--clean", type=int, default=40)
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    rng = random.Random(args.salt)
    base = clean_base()
    base_report = verify_ledger(base)
    if not base_report["ok"]:
        print("ERROR: base ledger is not clean", file=sys.stderr)
        return 2
    if units.canonical(1, "mm") == 0:  # pragma: no cover
        return 2

    fault_rows = []
    # Ensure every family appears once, then fill with salted choices.
    names = [n for n, _ in FAULT_FAMILIES]
    by_name = dict(FAULT_FAMILIES)
    schedule = names[:args.faults]
    while len(schedule) < args.faults:
        schedule.append(rng.choice(names))
    rng.shuffle(schedule)
    for i, fam in enumerate(schedule):
        p = copy.deepcopy(base)
        p, desc = by_name[fam](p, rng)
        rep = verify_ledger(p)
        hit = not rep["ok"]
        codes = sorted({f["code"] for f in rep.get("findings", [])}
                       | {f["code"] for f in rep.get("formula_findings", [])})
        fault_rows.append({
            "n": i + 1, "family": fam, "desc": desc, "detected": hit,
            "codes": codes,
            "failed": sorted(r["id"] for r in rep.get("results", [])
                             if r["status"] in ("FAIL", "UNVERIFIED")),
            "blockers": len(rep.get("blockers", [])),
        })

    clean_rows = []
    cnames = [n for n, _ in CLEAN_FAMILIES]
    cby = dict(CLEAN_FAMILIES)
    csched = cnames[: args.clean]
    while len(csched) < args.clean:
        csched.append(rng.choice(cnames))
    for i, fam in enumerate(csched):
        p = copy.deepcopy(base)
        p, desc = cby[fam](p, rng)
        rep = verify_ledger(p)
        clean_rows.append({
            "n": i + 1, "family": fam, "desc": desc,
            "flagged": not rep["ok"],
            "codes": sorted({f["code"] for f in rep.get("findings", [])}
                            | {f["code"] for f in
                               rep.get("formula_findings", [])}),
            "blockers": len(rep.get("blockers", [])),
        })

    by_fam: dict[str, dict] = {}
    for row in fault_rows:
        d = by_fam.setdefault(row["family"], {"n": 0, "detected": 0})
        d["n"] += 1
        d["detected"] += 1 if row["detected"] else 0
    clean_by_fam: dict[str, dict] = {}
    for row in clean_rows:
        d = clean_by_fam.setdefault(row["family"], {"n": 0, "flagged": 0})
        d["n"] += 1
        d["flagged"] += 1 if row["flagged"] else 0

    tp = sum(1 for r in fault_rows if r["detected"])
    fn = len(fault_rows) - tp
    fp = sum(1 for r in clean_rows if r["flagged"])
    precision = round(tp / (tp + fp), 4) if (tp + fp) else 1.0
    out = {
        "salt": args.salt,
        "base_ok": base_report["ok"],
        "faults": len(fault_rows),
        "faults_detected": tp,
        "recall": round(tp / len(fault_rows), 4) if fault_rows else 0.0,
        "clean_cases": len(clean_rows),
        "clean_flagged": fp,
        "false_positive_rate": round(fp / len(clean_rows), 4)
        if clean_rows else 0.0,
        "precision": precision,
        "previous_recall": "6/7 = 0.8571",
        "recall_by_family": by_fam,
        "clean_by_family": clean_by_fam,
        "missed": [r for r in fault_rows if not r["detected"]],
        "false_positives": [r for r in clean_rows if r["flagged"]],
        "fault_rows": fault_rows,
        "clean_rows": clean_rows,
    }
    text = json.dumps(out, indent=1)
    if args.json:
        pathlib.Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.json).write_text(text, encoding="utf-8")
    summary = {k: out[k] for k in (
        "salt", "base_ok", "faults", "faults_detected", "recall",
        "clean_cases", "clean_flagged", "false_positive_rate", "precision",
        "recall_by_family", "clean_by_family", "missed", "false_positives",
    )}
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
