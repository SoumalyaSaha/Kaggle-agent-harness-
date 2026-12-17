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

"""Measures LedgerMesh verifier quality on constructed ledgers.

Runs the deterministic verifiers over clean ledgers and single-defect
mutations of them, and reports detection (recall) per mutation kind plus
false positives on the clean ledgers (precision). Also measures cross-file
identity: how many entities span several files with mixed units and how
many agree after unit conversion.

Usage:
  python3 scripts/measure_verifier.py [--json out.json]
"""

from __future__ import annotations

import argparse
import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from ledgermesh.verifiers import verify_ledger  # noqa: E402


def _m(mid: str, file: str, locator: str, label: str, value: float,
       unit: str, entity: str) -> dict:
    return {"id": mid, "file": file, "locator": locator, "label": label,
            "value": value, "unit": unit, "entity": entity}


def clean_ledger() -> dict:
    """A consistent multi-file ledger with one satisfied hard constraint."""
    return {
        "mentions": [
            # same physical width reported in three files, three units
            _m("w1", "drawings/plan.pdf", "p1", "tray width", 600, "mm",
               "tray_width"),
            _m("w2", "schedules/tray.xlsx", "B4", "tray width", 0.6, "m",
               "tray_width"),
            _m("w3", "specs/26-05.docx", "3.2", "tray width", 60, "cm",
               "tray_width"),
            # a load reported twice, kN and lbf
            _m("l1", "calcs/str.md", "s1", "anchor load", 12, "kN",
               "anchor_load"),
            _m("l2", "vendor/data.csv", "r7", "anchor load", 2697.7, "lbf",
               "anchor_load"),
            # a flow reported once only (single-file entity)
            _m("f1", "materials/flow.csv", "r2", "chw flow", 90, "m3/h",
               "chw_flow"),
        ],
        "constraints": [
            {"id": "c1", "kind": "hard", "description": "tray width >= 500 mm",
             "entity": "tray_width", "op": ">=", "threshold": 500,
             "threshold_unit": "mm"},
            {"id": "c2", "kind": "hard", "description": "anchor load <= 20 kN",
             "entity": "anchor_load", "op": "<=", "threshold": 20,
             "threshold_unit": "kN"},
        ],
        "waivers": [],
    }


def mutations(base: dict) -> dict[str, dict]:
    """Single-defect variants of `base`, keyed by mutation kind."""
    out: dict[str, dict] = {}

    d = copy.deepcopy(base)
    d["mentions"][1]["value"] = 0.75  # 750 mm vs 600 mm: a real disagreement
    out["value_disagreement"] = d

    d = copy.deepcopy(base)
    d["mentions"][2]["unit"] = "kg"  # mass instead of length
    out["unit_dimension_mismatch"] = d

    d = copy.deepcopy(base)
    d["mentions"][0]["value"] = 300  # violates tray width >= 500 mm
    d["mentions"][1]["value"] = 0.3
    d["mentions"][2]["value"] = 30
    out["constraint_violation"] = d

    d = copy.deepcopy(base)
    d["mentions"].append(
        _m("dup", "drawings/plan.pdf", "p1", "chw flow", 90, "m3/h",
           "chw_flow"))  # same file + locator as w1
    out["duplicate_locator"] = d

    d = copy.deepcopy(base)
    d["mentions"][4]["value"] = 30  # 30 kN > 20 kN limit
    out["load_over_limit"] = d

    d = copy.deepcopy(base)
    d["constraints"][0]["threshold_unit"] = "furlong"
    out["bad_threshold_unit"] = d

    d = copy.deepcopy(base)
    d["constraints"][0]["entity"] = "no_such_entity"
    out["missing_entity"] = d

    return out


def clean_variants(base: dict) -> dict[str, dict]:
    """Benign variants that must NOT be flagged (precision)."""
    out: dict[str, dict] = {}

    d = copy.deepcopy(base)
    d["mentions"][0]["value"] = 600.4  # within 0.1 % tolerance
    d["mentions"][1]["value"] = 0.6003
    d["mentions"][2]["value"] = 60.02
    out["rounding_within_tol"] = d

    d = copy.deepcopy(base)
    d["mentions"].append(
        _m("w4", "vendor/tray.csv", "r1", "tray width", 23.62, "in",
           "tray_width"))
    out["extra_agreeing_file"] = d

    d = copy.deepcopy(base)
    d["waivers"] = [{"id": "c1", "reason": "owner approved narrower tray"}]
    d["mentions"][0]["value"] = 300
    d["mentions"][1]["value"] = 0.3
    d["mentions"][2]["value"] = 30
    out["waived_violation"] = d

    return out


def detected(report: dict) -> bool:
    failed = [r for r in report["results"]
              if r["status"] in ("FAIL", "UNVERIFIED")]
    return bool(report["findings"] or report["formula_findings"]
                or report["blockers"] or failed)


def main() -> int:
  ap = argparse.ArgumentParser()
  ap.add_argument("--json", default="")
  args = ap.parse_args()

  base = clean_ledger()
  base_report = verify_ledger(base)

  # Cross-file identity over the clean ledger.
  groups: dict[str, set[str]] = {}
  for m in base["mentions"]:
    groups.setdefault(m["entity"], set()).add(m["file"])
  cross = {e: f for e, f in groups.items() if len(f) > 1}

  rows = []
  clean_ok = 0
  clean_cases = {"clean": base, **clean_variants(base)}
  for name, payload in clean_cases.items():
    rep = verify_ledger(payload)
    flagged = detected(rep)
    clean_ok += 0 if flagged else 1
    rows.append({"case": name, "class": "clean", "flagged": flagged,
                 "findings": [f["code"] for f in rep["findings"]],
                 "blockers": len(rep["blockers"])})

  mut_ok = 0
  mut_cases = mutations(base)
  for name, payload in mut_cases.items():
    rep = verify_ledger(payload)
    hit = detected(rep)
    mut_ok += 1 if hit else 0
    rows.append({"case": name, "class": "mutation", "flagged": hit,
                 "findings": [f["code"] for f in rep["findings"]],
                 "blockers": len(rep["blockers"]),
                 "failed_constraints": [
                     r["id"] for r in rep["results"]
                     if r["status"] in ("FAIL", "UNVERIFIED")
                 ]})

  out = {
      "clean_cases": len(clean_cases),
      "clean_not_flagged": clean_ok,
      "false_positive_rate": round(1 - clean_ok / len(clean_cases), 4),
      "mutation_cases": len(mut_cases),
      "mutations_detected": mut_ok,
      "recall": round(mut_ok / len(mut_cases), 4),
      "cross_file_entities": {e: sorted(f) for e, f in cross.items()},
      "cross_file_groups": len(cross),
      "base_ok": base_report["ok"],
      "base_gate_allows_finish": base_report["gate_allows_finish"],
      "rows": rows,
  }
  print(json.dumps(out, indent=1))
  if args.json:
    pathlib.Path(args.json).write_text(json.dumps(out, indent=1),
                                       encoding="utf-8")
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
