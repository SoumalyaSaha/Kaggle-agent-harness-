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

"""Hard-constraint register with a done-gate.

Every binding requirement extracted from the task gets a row: id, kind
(``hard`` for safety/feasibility requirements, ``soft`` otherwise),
description, optional machine-checkable form (entity + operator +
threshold), and a status. The done-gate refuses completion while any
hard constraint is failing or still unverified; a hard constraint may be
waived only with a recorded reason. Soft constraints never block.
"""

from __future__ import annotations

from dataclasses import dataclass, field

UNVERIFIED, PASS, FAIL, WAIVED = "UNVERIFIED", "PASS", "FAIL", "WAIVED"
HARD, SOFT = "hard", "soft"
STATUSES = (UNVERIFIED, PASS, FAIL, WAIVED)
KINDS = (HARD, SOFT)
OPS = ("<=", "<", ">=", ">", "==", "!=")


@dataclass
class Constraint:
    """One register row. `entity`/`op`/`threshold` make it checkable."""

    id: str
    kind: str = HARD
    description: str = ""
    entity: str = ""  # identity-graph entity key, if machine-checkable
    op: str = ""  # one of OPS, if machine-checkable
    threshold: float | None = None
    threshold_unit: str = "1"
    status: str = UNVERIFIED
    evidence: str = ""
    waiver_reason: str = ""

    def __post_init__(self):
        if not self.id:
            raise ValueError("constraint id must be non-empty")
        if self.kind not in KINDS:
            raise ValueError(f"constraint {self.id!r}: kind must be"
                             f" one of {KINDS}, not {self.kind!r}")
        if self.status not in STATUSES:
            raise ValueError(f"constraint {self.id!r}: bad status"
                             f" {self.status!r}")
        if self.op and self.op not in OPS:
            raise ValueError(f"constraint {self.id!r}: op must be one"
                             f" of {OPS}, not {self.op!r}")
        if self.op and self.threshold is None:
            raise ValueError(f"constraint {self.id!r}: op {self.op!r}"
                             " needs a threshold")


@dataclass(frozen=True)
class GateResult:
    """Outcome of the done-gate."""

    allowed: bool
    blockers: tuple[str, ...]  # human-readable reasons, empty when allowed
    summary: dict  # kind -> status -> count


class Register:
    """An ordered collection of constraints with a done-gate."""

    def __init__(self) -> None:
        self._rows: dict[str, Constraint] = {}

    def add(self, constraint: Constraint) -> Constraint:
        """Adds a constraint; duplicate ids are an error."""
        if constraint.id in self._rows:
            raise ValueError(f"duplicate constraint id {constraint.id!r}")
        self._rows[constraint.id] = constraint
        return constraint

    def get(self, cid: str) -> Constraint:
        """Returns the constraint with id `cid` (KeyError if absent)."""
        return self._rows[cid]

    def constraints(self) -> list[Constraint]:
        """Returns all constraints in insertion order."""
        return list(self._rows.values())

    def record(self, cid: str, passed: bool, evidence: str = "") -> None:
        """Records a verification outcome for a constraint.

        A waived row keeps its WAIVED status while it still fails (the
        waiver is the recorded decision); a passing re-check clears it.
        Measured defect: evaluating a waived constraint used to overwrite
        WAIVED with FAIL, so the gate blocked despite the waiver.
        """
        row = self._rows[cid]
        row.evidence = evidence
        if not passed and row.status == WAIVED:
            return
        row.status = PASS if passed else FAIL
        row.waiver_reason = ""

    def waive(self, cid: str, reason: str) -> None:
        """Waives a constraint; a non-empty reason is required."""
        if not reason or not reason.strip():
            raise ValueError(f"waiving {cid!r} requires a reason")
        row = self._rows[cid]
        row.status = WAIVED
        row.waiver_reason = reason.strip()

    def summary(self) -> dict:
        """Returns kind -> status -> count over all constraints."""
        out: dict[str, dict[str, int]] = {
            k: {s: 0 for s in STATUSES} for k in KINDS
        }
        for row in self._rows.values():
            out[row.kind][row.status] += 1
        return out

    def done_gate(self) -> GateResult:
        """Refuses completion while any hard constraint fails/unverified."""
        blockers: list[str] = []
        for row in self._rows.values():
            if row.kind != HARD:
                continue
            if row.status == FAIL:
                blockers.append(
                    f"hard constraint {row.id} FAILS:"
                    f" {row.description or row.id}"
                    + (f" ({row.evidence})" if row.evidence else "")
                )
            elif row.status == UNVERIFIED:
                blockers.append(
                    f"hard constraint {row.id} is UNVERIFIED:"
                    f" {row.description or row.id}"
                    " (verify it or waive it with a reason)"
                )
        return GateResult(
            allowed=not blockers,
            blockers=tuple(blockers),
            summary=self.summary(),
        )

    def to_dict(self) -> dict:
        """Serializes the register for reports/traces."""
        return {
            "constraints": [
                {
                    "id": r.id, "kind": r.kind,
                    "description": r.description, "entity": r.entity,
                    "op": r.op, "threshold": r.threshold,
                    "threshold_unit": r.threshold_unit,
                    "status": r.status, "evidence": r.evidence,
                    "waiver_reason": r.waiver_reason,
                }
                for r in self._rows.values()
            ],
            "summary": self.summary(),
        }
