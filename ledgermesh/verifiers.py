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

"""Deterministic verifiers over the identity graph and register.

Three checks run here, all pure and offline: (1) identity consistency --
linked mentions must agree after unit conversion (in identity.py);
(2) constraint evaluation -- each machine-checkable register row is
compared against its entity's consensus SI value; (3) the done-gate.
:func:`verify_ledger` runs all three over one JSON ledger payload and
returns a report dict. :class:`VerificationCache` adds dirty-bit
incremental re-verification: unchanged groups keep their cached finding.
"""

from __future__ import annotations

import operator

from . import units
from .formulas import CellEntry, audit_formulas
from .identity import Finding, IdentityGraph, Mention
from .register import HARD, Register

_OPS = {
    "<=": operator.le, "<": operator.lt, ">=": operator.ge,
    ">": operator.gt, "==": operator.eq, "!=": operator.ne,
}

DEFAULT_REL_TOL = 1e-3


def evaluate_register(register: Register, graph: IdentityGraph,
                      rel_tol: float = DEFAULT_REL_TOL) -> list[dict]:
    """Evaluates every machine-checkable constraint against the graph.

    Rows with an entity, operator and threshold are recorded PASS/FAIL
    with evidence. Rows whose entity is missing stay UNVERIFIED; rows
    whose entity conflicts or has a bad unit FAIL with the reason.
    Returns the per-constraint results that were evaluated.
    """
    results: list[dict] = []
    for row in register.constraints():
        if not (row.entity and row.op and row.threshold is not None):
            continue
        if not graph.entity_group(row.entity):
            row.evidence = f"entity {row.entity!r} not found in ledger"
            results.append({"id": row.id, "status": row.status,
                            "evidence": row.evidence})
            continue
        value = graph.consensus(row.entity)
        if value is None:
            register.record(row.id, False,
                            f"entity {row.entity!r} has conflicting or"
                            " invalid mentions (see identity findings)")
            results.append({"id": row.id, "status": row.status,
                            "evidence": row.evidence})
            continue
        try:
            limit = units.canonical(row.threshold, row.threshold_unit)
        except units.UnitError as exc:
            register.record(row.id, False, f"bad threshold unit: {exc}")
            results.append({"id": row.id, "status": row.status,
                            "evidence": row.evidence})
            continue
        if row.op in ("==", "!="):
            passed = units.close(value, limit, rel_tol)
            if row.op == "!=":
                passed = not passed
        else:
            passed = _OPS[row.op](value, limit)
        evidence = (
            f"{row.entity} = {value:.6g} SI {row.op}"
            f" {limit:.6g} SI (threshold {row.threshold}"
            f" {row.threshold_unit})"
        )
        register.record(row.id, bool(passed), evidence)
        results.append({"id": row.id, "status": row.status,
                        "evidence": row.evidence})
    return results


def _mention_from(payload: dict) -> Mention:
    entity = (
        payload.get("entity") or payload.get("quantity_key")
        or payload.get("key") or ""
    )
    return Mention(
        id=str(payload["id"]),
        file=str(payload.get("file", "")),
        locator=str(payload.get("locator", "")),
        label=str(payload.get("label", "")),
        value=float(payload["value"]),
        unit=str(payload.get("unit", "1")),
        entity=str(entity),
    )


def _constraint_from(payload: dict):
    from .register import Constraint

    return Constraint(
        id=str(payload["id"]),
        kind=str(payload.get("kind", HARD)),
        description=str(payload.get("description", "")),
        entity=str(payload.get("entity") or payload.get("quantity_key")
                   or ""),
        op=str(payload.get("op", "")),
        threshold=(
            None if payload.get("threshold") is None
            else float(payload["threshold"])
        ),
        threshold_unit=str(
            payload.get("threshold_unit") or payload.get("unit", "1")
        ),
    )


def build_from_payload(payload: dict) -> tuple[IdentityGraph, Register]:
    """Builds graph + register from a ledger JSON payload dict."""
    graph = IdentityGraph()
    for item in payload.get("mentions", []):
        graph.add(_mention_from(item))
    for link in payload.get("links", []):
        if isinstance(link, dict):
            graph.link(str(link["a"]), str(link["b"]),
                       str(link.get("reason", "")))
        else:
            graph.link(str(link[0]), str(link[1]))
    register = Register()
    for item in payload.get("constraints", []):
        register.add(_constraint_from(item))
    for waiver in payload.get("waivers", []):
        register.waive(str(waiver["id"]), str(waiver.get("reason", "")))
    return graph, register


def verify_ledger(payload: dict,
                  rel_tol: float | None = None,
                  cache: "VerificationCache | None" = None,
                  dirty: set[str] | None = None) -> dict:
    """Runs identity checks, constraint evaluation and the done-gate.

    Optionally audits spreadsheet cells (`cells` + `complete_sheets` in
    the payload; see ledgermesh.formulas). When `cache` is given (dirty-bit
    incremental re-verification, default OFF in the harness), identity
    groups and register rows whose inputs did not change are reused from
    the cache instead of recomputed; `dirty` names mention ids whose
    groups must be recomputed regardless.

    Returns a JSON-serializable report: ``ok`` (gate allows finishing and
    no identity or formula findings), ``findings``,
    ``formula_findings``, per-constraint ``results``, register
    ``summary`` and ``blockers`` (gate blockers plus formula findings).
    With `cache`, also ``cache_stats`` (groups/constraints recomputed).
    """
    if rel_tol is not None:
        tol = float(rel_tol)
    elif isinstance(payload, dict) and payload.get("rel_tol") is not None:
        tol = float(payload["rel_tol"])
    else:
        tol = DEFAULT_REL_TOL
    graph, register = build_from_payload(payload)
    cache_stats = None
    if cache is None:
        findings = graph.findings(tol)  # identity + unit checks
        results = evaluate_register(register, graph, tol)
    else:
        findings, gstats = cache.verify(graph, tol, dirty)
        results, cstats = cache.evaluate_rows(
            register, graph, tol, dirty)
        cache_stats = {
            "groups": gstats["groups"],
            "groups_recomputed": gstats["recomputed"],
            "constraints": cstats["constraints"],
            "constraints_recomputed": cstats["recomputed"],
        }
    gate = register.done_gate()
    cells = [
        CellEntry(
            file=str(c.get("file", "")),
            sheet=str(c.get("sheet", "")),
            cell=str(c.get("cell", "")),
            kind=str(c.get("kind", "value")),
            text=str(c.get("text", "")),
            expect_formula=bool(c.get("expect_formula", False)),
        )
        for c in payload.get("cells", []) or []
    ]
    formula_findings = audit_formulas(
        cells, set(payload.get("complete_sheets", []) or [])
    )
    blockers = list(gate.blockers) + [
        f"[{f.code}] {f.message}" for f in formula_findings
    ]
    report = {
        "ok": gate.allowed and not findings and not formula_findings,
        "gate_allows_finish": gate.allowed,
        "blockers": blockers,
        "findings": [
            {"code": f.code, "mentions": list(f.mention_ids),
             "message": f.message, "canonical": list(f.canonical)}
            for f in findings
        ],
        "formula_findings": [
            {"code": f.code, "coord": f.coord, "message": f.message}
            for f in formula_findings
        ],
        "results": results,
        "summary": gate.summary,
        "register": register.to_dict(),
    }
    if isinstance(payload, dict) and payload.get("emit_assurance_card"):
        from .assurance import build_assurance_card

        report["assurance_card"] = build_assurance_card(payload, report)
    if cache_stats is not None:
        report["cache_stats"] = cache_stats
    return report


class VerificationCache:
    """Dirty-bit incremental verification over identity groups and rows.

    Each identity group's finding is cached under a signature of its
    mentions' (id, value, unit, file, locator) plus the tolerance; each
    machine-checkable register row is cached under its own fields, its
    entity group's signature, and its waiver state. Re-verifying reuses
    cached results for unchanged inputs; only groups/rows whose inputs
    changed (or that intersect the caller's dirty mention ids) are
    recomputed. Files and locators are part of the group signature because
    duplicate-locator findings depend on them.
    """

    def __init__(self) -> None:
        self._cache: dict[tuple, list[Finding]] = {}
        self._row_cache: dict[tuple, tuple[dict, dict]] = {}

    @staticmethod
    def _signature(group: list[Mention]) -> tuple:
        return tuple(sorted(
            (m.id, m.value, m.unit, m.file, m.locator) for m in group
        ))

    def verify(self, graph: IdentityGraph, rel_tol: float = DEFAULT_REL_TOL,
               dirty: set[str] | None = None) -> tuple[list[Finding], dict]:
        """Returns (findings, stats) with stats {groups, recomputed}."""
        dirty = dirty or set()
        findings: list[Finding] = []
        recomputed = 0
        groups = list(graph.groups().values())
        for group in groups:
            sig = self._signature(group)
            key = (rel_tol, sig)
            hit = self._cache.get(key)
            touched = any(m.id in dirty for m in group)
            if hit is None or touched:
                hit = graph.group_findings(group, rel_tol)
                self._cache[key] = hit
                recomputed += 1
            findings.extend(hit)
        return findings, {"groups": len(groups), "recomputed": recomputed}

    def evaluate_rows(self, register: Register, graph: IdentityGraph,
                      rel_tol: float = DEFAULT_REL_TOL,
                      dirty: set[str] | None = None
                      ) -> tuple[list[dict], dict]:
        """Incrementally evaluates machine-checkable register rows.

        Returns (results, stats) with stats {constraints, recomputed}.
        Results and post-evaluation row states are reused from the cache
        when the row fields, waiver state and its entity group signature
        are unchanged and no mention in the group is dirty.
        """
        dirty = dirty or set()
        results: list[dict] = []
        recomputed = 0
        total = 0
        for row in register.constraints():
            if not (row.entity and row.op and row.threshold is not None):
                continue
            total += 1
            group = graph.entity_group(row.entity)
            gsig = self._signature(group)
            key = (
                rel_tol, row.id, row.kind, row.description, row.entity,
                row.op, row.threshold, row.threshold_unit,
                row.status == "WAIVED", gsig,
            )
            touched = any(m.id in dirty for m in group)
            hit = None if touched else self._row_cache.get(key)
            if hit is None:
                # Evaluate this single row with the exact legacy semantics
                # (waiver handling included) on a one-row temporary register.
                tmp = Register()
                tmp.add(type(row)(
                    id=row.id, kind=row.kind, description=row.description,
                    entity=row.entity, op=row.op, threshold=row.threshold,
                    threshold_unit=row.threshold_unit,
                    status=row.status,
                    waiver_reason=row.waiver_reason,
                ))
                res = evaluate_register(tmp, graph, rel_tol)
                state_row = tmp.get(row.id)
                result = dict(res[0])
                state = {
                    "status": state_row.status,
                    "evidence": state_row.evidence,
                    "waiver_reason": state_row.waiver_reason,
                }
                self._row_cache[key] = (result, state)
                recomputed += 1
            else:
                result, state = hit
            # Apply the (cached or fresh) post-evaluation state to the row
            # the caller's register holds.
            row.status = state["status"]
            row.evidence = state["evidence"]
            row.waiver_reason = state["waiver_reason"]
            results.append(dict(result))
        return results, {"constraints": total, "recomputed": recomputed}
