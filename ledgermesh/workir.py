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

"""Minimal verifiable Work IR: quantities, units, sources and checks.

A thin typed view over the same ledger payload that :func:`verify_ledger`
already consumes. It exists only so the repair/rating layers can query
quantities and checks by entity/file without re-parsing loose dicts; it is
not a general intermediate representation and adds no new semantics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .verifiers import verify_ledger


@dataclass(frozen=True)
class WorkQuantity:
    id: str
    entity: str
    file: str
    locator: str
    label: str
    value: float
    unit: str


@dataclass(frozen=True)
class WorkCheck:
    id: str
    entity: str
    kind: str = "hard"
    description: str = ""
    op: str = ""
    threshold: float | None = None
    threshold_unit: str = "1"
    waiver_reason: str = ""


@dataclass(frozen=True)
class WorkLink:
    a: str
    b: str
    reason: str = ""


@dataclass(frozen=True)
class WorkIR:
    quantities: tuple[WorkQuantity, ...] = ()
    checks: tuple[WorkCheck, ...] = ()
    links: tuple[WorkLink, ...] = ()
    cells: tuple[dict, ...] = ()
    complete_sheets: tuple[str, ...] = ()
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict) -> "WorkIR":
        """Builds the typed view from a ledger payload dict."""
        quantities = []
        for m in payload.get("mentions", []) or []:
            if not isinstance(m, dict):
                continue
            quantities.append(WorkQuantity(
                id=str(m.get("id", "")),
                entity=str(
                    m.get("entity") or m.get("quantity_key")
                    or m.get("key") or ""
                ),
                file=str(m.get("file", "")),
                locator=str(m.get("locator", "")),
                label=str(m.get("label", "")),
                value=float(m.get("value", 0.0)),
                unit=str(m.get("unit", "1")),
            ))
        checks = []
        for c in payload.get("constraints", []) or []:
            if not isinstance(c, dict):
                continue
            threshold = c.get("threshold")
            checks.append(WorkCheck(
                id=str(c.get("id", "")),
                entity=str(
                    c.get("entity") or c.get("quantity_key") or ""
                ),
                kind=str(c.get("kind", "hard")),
                description=str(c.get("description", "")),
                op=str(c.get("op", "")),
                threshold=(
                    None if threshold is None else float(threshold)
                ),
                threshold_unit=str(c.get("threshold_unit", "1")),
            ))
        waivers = {
            str(w.get("id", "")): str(w.get("reason", ""))
            for w in (payload.get("waivers", []) or [])
            if isinstance(w, dict)
        }
        if waivers:
            checks = [
                WorkCheck(
                    id=c.id, entity=c.entity, kind=c.kind,
                    description=c.description, op=c.op,
                    threshold=c.threshold,
                    threshold_unit=c.threshold_unit,
                    waiver_reason=waivers.get(c.id, ""),
                )
                for c in checks
            ]
        links = []
        for link in payload.get("links", []) or []:
            if isinstance(link, dict):
                links.append(WorkLink(
                    a=str(link.get("a", "")), b=str(link.get("b", "")),
                    reason=str(link.get("reason", "")),
                ))
            else:
                links.append(WorkLink(
                    a=str(link[0]), b=str(link[1]),
                ))
        cells = tuple(
            dict(c) for c in (payload.get("cells", []) or [])
            if isinstance(c, dict)
        )
        extra = {
            k: v for k, v in payload.items()
            if k not in (
                "mentions", "constraints", "links", "cells",
                "waivers", "complete_sheets",
            )
        }
        return cls(
            quantities=tuple(quantities),
            checks=tuple(checks),
            links=tuple(links),
            cells=cells,
            complete_sheets=tuple(
                str(s) for s in (payload.get("complete_sheets", []) or [])
            ),
            extra=extra,
        )

    def to_payload(self) -> dict:
        """Serializes back to the ledger payload shape."""
        payload: dict[str, Any] = {
            "mentions": [
                {
                    "id": q.id, "entity": q.entity, "file": q.file,
                    "locator": q.locator, "label": q.label,
                    "value": q.value, "unit": q.unit,
                }
                for q in self.quantities
            ],
            "constraints": [
                {
                    "id": c.id, "entity": c.entity, "kind": c.kind,
                    "description": c.description, "op": c.op,
                    "threshold": c.threshold,
                    "threshold_unit": c.threshold_unit,
                }
                for c in self.checks
            ],
            "links": [
                {"a": l.a, "b": l.b, "reason": l.reason}
                for l in self.links
            ],
            "waivers": [
                {"id": c.id, "reason": c.waiver_reason}
                for c in self.checks if c.waiver_reason
            ],
        }
        if self.cells:
            payload["cells"] = [dict(c) for c in self.cells]
        if self.complete_sheets:
            payload["complete_sheets"] = list(self.complete_sheets)
        payload.update(self.extra)
        return payload

    def quantities_for(self, entity: str) -> list[WorkQuantity]:
        return [q for q in self.quantities if q.entity == entity]

    def quantities_in(self, file: str) -> list[WorkQuantity]:
        return [q for q in self.quantities if q.file == file]

    def checks_for(self, entity: str) -> list[WorkCheck]:
        return [c for c in self.checks if c.entity == entity]

    def verify(self, rel_tol: float | None = None) -> dict:
        """Runs the same deterministic verifier on the IR's payload."""
        return verify_ledger(self.to_payload(), rel_tol=rel_tol)
