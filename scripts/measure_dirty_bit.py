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

"""Measures the dirty-bit incremental re-verification cost cut.

Builds a synthetic multi-file ledger (constructed data only, no benchmark
dataset files), runs a sequence of single-mention edits, and compares the
full stateless verifier against the dirty-bit cached verifier on the same
states: every report must match exactly (except the cache_stats field),
timing is compared over the same number of repeats, and group/constraint
recomputation counts are reported.

Usage:
  python3 scripts/measure_dirty_bit.py --json measurements/dirty_bit.json
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ledgermesh import units  # noqa: E402
from ledgermesh.verifiers import VerificationCache, verify_ledger  # noqa: E402

DIMS = {
    "length": (["mm", "cm", "m", "in", "ft"], ">= 500 mm", ">=", 500.0, "mm"),
    "force": (["N", "kN", "lbf"], "<= 20 kN", "<=", 20.0, "kN"),
    "pressure": (["Pa", "kPa", "bar", "psi"], "<= 500 kPa", "<=", 500.0, "kPa"),
    "flow": (["m3/h", "L/s"], ">= 40 m3/h", ">=", 40.0, "m3/h"),
    "power": (["W", "kW", "MW"], ">= 50 kW", ">=", 50.0, "kW"),
}


def build_ledger(n_entities: int = 120, n_constraints: int = 60) -> dict:
    mentions = []
    constraints = []
    base_si = {
        "length": 0.6, "force": 12000.0, "pressure": 350000.0,
        "flow": 0.025, "power": 75000.0,
    }
    dims = list(DIMS)
    for i in range(n_entities):
        dim = dims[i % len(dims)]
        us, desc, op, thr, cunit = DIMS[dim]
        si = base_si[dim]
        for j in range(3):
            unit = us[j % len(us)]
            spec = units.parse_unit(unit)
            mentions.append({
                "id": f"m{i}_{j}",
                "file": f"docs/f{j}.md",
                "locator": f"P{i}.{j}",
                "label": f"q{i}",
                "value": round(si / spec.factor, 9),
                "unit": unit,
                "entity": f"e{i}",
            })
        if i < n_constraints:
            constraints.append({
                "id": f"c{i}", "kind": "hard", "description": desc,
                "entity": f"e{i}", "op": op, "threshold": thr,
                "threshold_unit": cunit,
            })
    return {"mentions": mentions, "constraints": constraints, "waivers": []}


def mutate(payload: dict, step: int) -> tuple[dict, set[str]]:
    """One single-mention edit to a fresh payload copy."""
    p = copy.deepcopy(payload)
    idx = (step * 7) % len(p["mentions"])
    m = p["mentions"][idx]
    # Within-tolerance edit (0.01 %): a legitimate file revision that must
    # re-verify the edited mention's group/row but nothing else.
    m["value"] = m["value"] * (1.0 + 0.0001 if step % 2 == 0 else 0.9999)
    return p, {m["id"]}


def strip(report: dict) -> dict:
    r = copy.deepcopy(report)
    r.pop("cache_stats", None)
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entities", type=int, default=120)
    ap.add_argument("--constraints", type=int, default=60)
    ap.add_argument("--steps", type=int, default=40)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    base = build_ledger(args.entities, args.constraints)
    states = []
    for s in range(args.steps):
        p, dirty = mutate(base, s)
        states.append((strip(verify_ledger(p)), p, dirty))

    # Full (stateless) verifier on the same states.
    t0 = time.perf_counter()
    for _ in range(args.repeats):
        for _, p, _ in states:
            verify_ledger(p)
    full_sec = time.perf_counter() - t0

    # Dirty-bit cached verifier; every report must match the full report.
    t0 = time.perf_counter()
    mismatches = 0
    total_groups = total_groups_re = 0
    total_rows = total_rows_re = 0
    for _ in range(args.repeats):
        cache = VerificationCache()
        for expected, p, dirty in states:
            rep = verify_ledger(p, cache=cache, dirty=dirty)
            if strip(rep) != expected:
                mismatches += 1
            st = rep["cache_stats"]
            total_groups += st["groups"]
            total_groups_re += st["groups_recomputed"]
            total_rows += st["constraints"]
            total_rows_re += st["constraints_recomputed"]
    cached_sec = time.perf_counter() - t0

    out = {
        "entities": args.entities,
        "constraints": args.constraints,
        "steps": args.steps,
        "repeats": args.repeats,
        "report_mismatches": mismatches,
        "full_wall_sec": round(full_sec, 4),
        "cached_wall_sec": round(cached_sec, 4),
        "wall_time_cut_pct": round(100.0 * (1 - cached_sec / full_sec), 2),
        "groups_total": total_groups,
        "groups_recomputed": total_groups_re,
        "group_recompute_cut_pct": round(
            100.0 * (1 - total_groups_re / total_groups), 2)
        if total_groups else 0.0,
        "constraint_rows_total": total_rows,
        "constraint_rows_recomputed": total_rows_re,
        "constraint_recompute_cut_pct": round(
            100.0 * (1 - total_rows_re / total_rows), 2)
        if total_rows else 0.0,
    }
    text = json.dumps(out, indent=1)
    if args.json:
        pathlib.Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.json).write_text(text, encoding="utf-8")
    print(text)
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
