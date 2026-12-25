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

"""Read-only non-disturbing peer rating of a deliverable against the register.

Deterministic and pure: takes a ledger payload plus its verify_ledger report
and returns a score in [0, 1] with a defect list. It never edits payload,
report, or any file. The done-gate decides completion; this rating only
prioritises what to repair first (see ledgermesh.repair).
"""

from __future__ import annotations

from typing import Any

from .verifiers import build_from_payload


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def rate_deliverable(payload: dict, report: dict) -> dict:
    """Returns {score, components, defects, gate_allows_finish}.

    Components (each in [0, 1]):
      - constraints: satisfied machine-checkable register rows / total
        (PASS and WAIVED count as satisfied; none checkable -> 1.0)
      - identity: clean identity groups / total groups (none -> 1.0)
      - formulas: 1 - formula_findings / max(1, cells) (no cells -> 1.0)

    score = 0.5 * constraints + 0.3 * identity + 0.2 * formulas, rounded
    to 4 decimals. Defects are listed most severe first:
    blockers/failed constraints, identity findings, formula findings.
    """
    results = list(report.get("results", []) or [])
    satisfied = sum(
        1 for r in results if r.get("status") in ("PASS", "WAIVED")
    )
    if results:
        c_score = satisfied / len(results)
    else:
        c_score = 1.0

    try:
        graph, _ = build_from_payload(payload)
        n_groups = len(graph.groups())
        # Recompute per-group findings count from the report: count distinct
        # groups touched by identity findings so a single broken group does
        # not zero the identity score.
        bad_ids: set[str] = set()
        for f in report.get("findings", []) or []:
            bad_ids.update(str(i) for i in (f.get("mentions") or []))
        bad_groups = 0
        for group in graph.groups().values():
            if any(m.id in bad_ids for m in group):
                bad_groups += 1
        if n_groups:
            i_score = (n_groups - bad_groups) / n_groups
        else:
            i_score = 1.0
    except (KeyError, TypeError, ValueError):
        n_groups = 0
        i_score = 0.0

    cells = payload.get("cells", []) if isinstance(payload, dict) else []
    n_findings = len(report.get("formula_findings", []) or [])
    if cells:
        f_score = 1.0 - n_findings / max(1, len(cells))
    else:
        f_score = 1.0

    score = round(
        0.5 * c_score + 0.3 * _clamp01(i_score) + 0.2 * _clamp01(f_score),
        4,
    )

    defects: list[dict] = []
    for blocker in report.get("blockers", []) or []:
        defects.append({
            "kind": "blocker", "severity": "high",
            "message": str(blocker)[:400],
        })
    for r in results:
        if r.get("status") in ("FAIL", "UNVERIFIED"):
            defects.append({
                "kind": "constraint", "severity": "high",
                "id": str(r.get("id", "")),
                "status": str(r.get("status", "")),
                "message": str(r.get("evidence", ""))[:400],
            })
    for f in report.get("findings", []) or []:
        defects.append({
            "kind": "identity", "severity": "high",
            "code": str(f.get("code", "")),
            "mentions": [str(i) for i in (f.get("mentions") or [])],
            "message": str(f.get("message", ""))[:400],
        })
    for f in report.get("formula_findings", []) or []:
        defects.append({
            "kind": "formula", "severity": "medium",
            "code": str(f.get("code", "")),
            "coord": str(f.get("coord", "")),
            "message": str(f.get("message", ""))[:400],
        })

    return {
        "score": score,
        "components": {
            "constraints": round(c_score, 4),
            "identity": round(_clamp01(i_score), 4),
            "formulas": round(_clamp01(f_score), 4),
            "groups": n_groups,
        },
        "defects": defects,
        "gate_allows_finish": bool(report.get("gate_allows_finish")),
        "read_only": True,
        "rating_used_for_gate": False,
    }
