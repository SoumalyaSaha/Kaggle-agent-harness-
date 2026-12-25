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

"""Margin-aware cheapest repair ranking (pure, deterministic, read-only).

Given a ledger payload and the report from :func:`verify_ledger`, rank
small targeted repairs by compliance gain per estimated token cost. A
candidate always names one mention or one register row to fix; the module
never edits files and never proposes rewriting a verified deliverable
wholesale. It is advisory only: the done-gate still decides completion.
"""

from __future__ import annotations

import statistics
from typing import Any

from . import units

DEFAULT_REL_TOL = 1e-3


def _mentions_by_id(payload: dict) -> dict[str, dict]:
    out = {}
    for m in payload.get("mentions", []) or []:
        if isinstance(m, dict) and "id" in m:
            out[str(m["id"])] = m
    return out


def _si(value: Any, unit: str) -> float | None:
    try:
        return units.canonical(float(value), str(unit or "1"))
    except (TypeError, ValueError, units.UnitError):
        return None


def _constraint_entity(payload: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in payload.get("constraints", []) or []:
        if isinstance(c, dict):
            out[str(c.get("id", ""))] = str(
                c.get("entity") or c.get("quantity_key") or "")
    return out


def _failed_constraints(report: dict) -> list[dict]:
    return [
        r for r in report.get("results", [])
        if r.get("status") in ("FAIL", "UNVERIFIED")
    ]


def rank_repairs(payload: dict, report: dict,
                 rel_tol: float = DEFAULT_REL_TOL) -> list[dict]:
    """Returns repair candidates sorted by gain/token_cost (best first).

    Each candidate is a dict: rank, kind, target, entity, action,
    compliance_gain, token_cost, gain_per_100_tokens. Ties break on gain
    desc, cost asc, target asc, so the order is deterministic.
    """
    if isinstance(payload.get("rel_tol"), (int, float)):
        rel_tol = float(payload["rel_tol"])
    mentions = _mentions_by_id(payload)
    entity_rows = _constraint_entity(payload)
    failed = _failed_constraints(report)
    failed_by_entity: dict[str, list[str]] = {}
    for r in failed:
        ent = entity_rows.get(str(r.get("id", "")), "")
        if ent:
            failed_by_entity.setdefault(ent, []).append(str(r.get("id")))

    candidates: list[dict] = []
    seen_targets: set[tuple[str, str]] = set()

    def add(kind: str, target: str, entity: str, action: str,
            gain: int, cost: int) -> None:
        key = (kind, target)
        if key in seen_targets:
            return
        seen_targets.add(key)
        cost = max(1, int(cost))
        gain = max(1, int(gain))
        candidates.append({
            "kind": kind,
            "target": target,
            "entity": entity,
            "action": action,
            "compliance_gain": gain,
            "token_cost": cost,
            "gain_per_100_tokens": round(100.0 * gain / cost, 3),
        })

    def gain_for(ent: str) -> int:
        return 1 + len(failed_by_entity.get(ent, []))

    # 1. Identity findings: one targeted edit per outlier mention.
    for f in report.get("findings", []) or []:
        code = str(f.get("code", ""))
        ids = [str(i) for i in (f.get("mentions") or [])]
        if not ids:
            continue
        m0 = mentions.get(ids[0], {})
        ent = str(m0.get("entity", ""))
        cost = max(24, len(str(f.get("message", ""))) // 4)
        if code in ("VALUE_MISMATCH", "DIMENSION_MISMATCH"):
            si_vals = []
            for mid in ids:
                m = mentions.get(mid, {})
                if code == "VALUE_MISMATCH":
                    v = _si(m.get("value"), m.get("unit", "1"))
                else:
                    v = None
                si_vals.append(v)
            if code == "VALUE_MISMATCH" and all(
                    v is not None for v in si_vals):
                med = statistics.median(si_vals)
                outliers = [
                    mid for mid, v in zip(ids, si_vals)
                    if med and abs(v - med) > abs(med) * rel_tol
                ]
                if not outliers:
                    # disagreement between two non-median values; flag all
                    outliers = ids
                target_mentions = outliers
            else:
                # Dimension mismatch: the minority dimension is the outlier.
                dims = []
                for mid in ids:
                    m = mentions.get(mid, {})
                    try:
                        dims.append(tuple(sorted(
                            units.parse_unit(str(m.get("unit", "1"))).dims.items()
                        )))
                    except units.UnitError:
                        dims.append(None)
                counts: dict[Any, int] = {}
                for d in dims:
                    counts[d] = counts.get(d, 0) + 1
                if counts:
                    majority = max(
                        counts, key=lambda k: (counts[k], k is not None)
                    )
                    target_mentions = [
                        mid for mid, d in zip(ids, dims) if d != majority
                    ] or ids
                else:
                    target_mentions = ids
            for mid in target_mentions:
                m = mentions.get(mid, {})
                loc = f"{m.get('file', '?')}:{m.get('locator', '?')}"
                if code == "VALUE_MISMATCH":
                    action = (
                        f"edit mention {mid} at {loc}: bring its value/unit"
                        " to the group consensus (one mention, not the"
                        " whole deliverable)"
                    )
                else:
                    action = (
                        f"edit mention {mid} at {loc}: fix its unit so its"
                        " dimension matches the linked mentions"
                    )
                add(code, mid, ent, action, gain_for(ent), cost)
        elif code == "UNKNOWN_UNIT":
            mid = ids[0]
            m = mentions.get(mid, {})
            loc = f"{m.get('file', '?')}:{m.get('locator', '?')}"
            add(code, mid, ent,
                f"edit mention {mid} at {loc}: replace unit"
                f" {m.get('unit', '?')!r} with a known SI-compatible unit",
                gain_for(ent), cost)
        elif code == "DUPLICATE":
            dup = ids[-1]
            m = mentions.get(dup, {})
            loc = f"{m.get('file', '?')}:{m.get('locator', '?')}"
            add(code, dup, ent,
                f"remove or relabel duplicate mention {dup} at {loc}"
                " (same file+locator as another mention)",
                gain_for(ent), cost)

    # 2. Failing/unverified register rows not already covered by a finding
    #    candidate for the same entity.
    for r in failed:
        cid = str(r.get("id", ""))
        ent = entity_rows.get(cid, "")
        evidence = str(r.get("evidence", ""))
        cost = max(24, len(evidence) // 4)
        action = (
            f"fix register row {cid}: revise {ent or 'the entity'} so the"
            f" constraint holds with evidence ({evidence or 'no evidence'})"
        )
        if "not found in ledger" in evidence:
            action = (
                f"fix register row {cid}: add a mention carrying entity"
                f" {ent!r} so the constraint can be evaluated"
            )
        elif "bad threshold unit" in evidence:
            action = (
                f"fix register row {cid}: change threshold_unit to a"
                " valid unit matching the entity"
            )
        covered = any(
            c["entity"] == ent for c in candidates
        ) if ent else False
        gain = max(1, len(failed_by_entity.get(ent, []))) if ent else 1
        if covered:
            continue
        add("constraint", cid, ent, action, gain, cost)

    candidates.sort(
        key=lambda c: (
            -c["gain_per_100_tokens"], -c["compliance_gain"],
            c["token_cost"], c["target"],
        )
    )
    for i, c in enumerate(candidates, 1):
        c["rank"] = i
    return candidates


def repair_plan_text(plan: list[dict], limit: int = 8) -> str:
    """Formats the top repairs as a compact deterministic text block."""
    if not plan:
        return "repair plan: nothing to repair"
    lines = ["repair plan (cheapest compliance gain first):"]
    for c in plan[:limit]:
        lines.append(
            f"{c['rank']}. [{c['kind']}] {c['action']} "
            f"(gain={c['compliance_gain']}, est_tokens={c['token_cost']},"
            f" gain/100tok={c['gain_per_100_tokens']})"
        )
    return "\n".join(lines)
