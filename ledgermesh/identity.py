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

"""Cross-document identity graph for engineering quantities.

A *mention* is one occurrence of a quantity in one deliverable (memo,
workbook cell, CAD note, schedule row, BOM line): file, locator, label,
numeric value and unit. Mentions that assert the same physical quantity
are linked -- explicitly via :meth:`IdentityGraph.link` or implicitly by
sharing a non-empty ``entity`` key. The graph then verifies that linked
mentions agree after unit conversion, and reports dimension mismatches,
unknown units and value conflicts. Identity is always asserted by the
caller (extraction or the model); the graph never guesses links from
labels, so it cannot silently merge different quantities.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from . import units


@dataclass(frozen=True)
class Mention:
    """One occurrence of a quantity in one file."""

    id: str
    file: str
    locator: str = ""  # cell, section, line, sheet+tag, ...
    label: str = ""
    value: float = 0.0
    unit: str = "1"
    entity: str = ""  # shared key auto-links mentions; "" = unlinked

    def __post_init__(self):
        if not self.id:
            raise ValueError("mention id must be non-empty")


@dataclass(frozen=True)
class Finding:
    """One verification problem found in an identity group."""

    code: str  # DIMENSION_MISMATCH | VALUE_MISMATCH | UNKNOWN_UNIT | DUPLICATE
    mention_ids: tuple[str, ...]
    message: str
    canonical: tuple[float, ...] = ()  # SI values, when available


class IdentityGraph:
    """Union-find of mentions linked as the same physical quantity."""

    def __init__(self) -> None:
        self._mentions: dict[str, Mention] = {}
        self._parent: dict[str, str] = {}
        self._by_entity: dict[str, str] = {}  # entity key -> first mention id
        self._links: list[tuple[str, str, str]] = []

    # -- construction -----------------------------------------------------
    def add(self, mention: Mention) -> Mention:
        """Adds a mention; auto-links it to others sharing its entity key."""
        if mention.id in self._mentions:
            raise ValueError(f"duplicate mention id {mention.id!r}")
        self._mentions[mention.id] = mention
        self._parent[mention.id] = mention.id
        if mention.entity:
            first = self._by_entity.get(mention.entity)
            if first is None:
                self._by_entity[mention.entity] = mention.id
            elif first != mention.id:
                self._union(first, mention.id)
        return mention

    def link(self, a: str, b: str, reason: str = "") -> None:
        """Asserts mentions `a` and `b` are the same quantity."""
        for mid in (a, b):
            if mid not in self._mentions:
                raise KeyError(f"unknown mention id {mid!r}")
        self._links.append((a, b, reason))
        self._union(a, b)

    def _find(self, x: str) -> str:
        root = x
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[x] != root:  # path compression
            self._parent[x], x = root, self._parent[x]
        return root

    def _union(self, a: str, b: str) -> None:
        ra, rb = self._find(a), self._find(b)
        if ra != rb:
            self._parent[rb] = ra

    # -- access -----------------------------------------------------------
    def mention(self, mid: str) -> Mention:
        """Returns the mention with id `mid` (KeyError if absent)."""
        return self._mentions[mid]

    def mentions(self) -> list[Mention]:
        """Returns all mentions in insertion order."""
        return list(self._mentions.values())

    def groups(self) -> dict[str, list[Mention]]:
        """Returns root id -> mentions, for every identity group."""
        out: dict[str, list[Mention]] = {}
        for m in self._mentions.values():
            out.setdefault(self._find(m.id), []).append(m)
        return out

    def group_of(self, mid: str) -> list[Mention]:
        """Returns all mentions linked to `mid` (including itself)."""
        if mid not in self._mentions:
            raise KeyError(f"unknown mention id {mid!r}")
        root = self._find(mid)
        return [m for m in self.groups()[root]]

    def entity_group(self, entity: str) -> list[Mention]:
        """Returns mentions carrying entity key `entity` (links included)."""
        if entity not in self._by_entity:
            return []
        return self.group_of(self._by_entity[entity])

    # -- verification -----------------------------------------------------
    def group_findings(self, group: list[Mention],
                       rel_tol: float = 1e-3) -> list[Finding]:
        """Verifies one identity group; returns its findings."""
        findings: list[Finding] = []
        # Duplicate locator: same file+locator claimed twice.
        seen: dict[tuple[str, str], str] = {}
        for m in group:
            if m.locator:
                key = (m.file, m.locator)
                if key in seen and seen[key] != m.id:
                    findings.append(Finding(
                        "DUPLICATE",
                        (seen[key], m.id),
                        f"{m.file}:{m.locator} is mentioned by both"
                        f" {seen[key]!r} and {m.id!r}",
                    ))
                seen[key] = m.id
        canonical: list[tuple[Mention, float, dict[str, int]]] = []
        for m in group:
            try:
                spec = units.parse_unit(m.unit)
            except units.UnitError as exc:
                findings.append(Finding(
                    "UNKNOWN_UNIT", (m.id,),
                    f"{m.id} ({m.file}:{m.locator}): {exc}",
                ))
                continue
            canonical.append(
                (m, m.value * spec.factor + spec.offset, spec.dims)
            )
        if len(canonical) > 1:
            dims = {tuple(sorted(d.items())) for _, _, d in canonical}
            if len(dims) > 1:
                desc = "; ".join(
                    f"{m.id}={m.value} {m.unit!r} dims {d}"
                    for m, _, d in canonical
                )
                findings.append(Finding(
                    "DIMENSION_MISMATCH",
                    tuple(m.id for m, _, _ in canonical),
                    f"linked mentions have different dimensions: {desc}",
                    tuple(v for _, v, _ in canonical),
                ))
            else:
                vals = [v for _, v, _ in canonical]
                if units.relative_spread(vals) > rel_tol and not all(
                    units.close(vals[0], v, rel_tol) for v in vals[1:]
                ):
                    desc = "; ".join(
                        f"{m.id} ({m.file}:{m.locator})"
                        f" = {m.value} {m.unit} = {v:.6g} SI"
                        for m, v, _ in canonical
                    )
                    findings.append(Finding(
                        "VALUE_MISMATCH",
                        tuple(m.id for m, _, _ in canonical),
                        f"same quantity disagrees: {desc}"
                        f" (relative spread"
                        f" {units.relative_spread(vals):.3g}"
                        f" > tolerance {rel_tol:.3g})",
                        tuple(vals),
                    ))
        return findings

    def findings(self, rel_tol: float = 1e-3) -> list[Finding]:
        """Verifies every group; singleton groups only get unit checks."""
        out: list[Finding] = []
        for group in self.groups().values():
            out.extend(self.group_findings(group, rel_tol))
        return out

    def consensus(self, entity: str) -> float | None:
        """Returns the median SI value for an entity, or None.

        None when the entity is unknown, has an unknown unit, or its
        linked mentions disagree in dimension or beyond tolerance.
        """
        group = self.entity_group(entity)
        if not group:
            return None
        values: list[float] = []
        dims_seen: set[tuple[tuple[str, int], ...]] = set()
        for m in group:
            try:
                spec = units.parse_unit(m.unit)
            except units.UnitError:
                return None
            dims_seen.add(tuple(sorted(spec.dims.items())))
            values.append(m.value * spec.factor + spec.offset)
        if len(dims_seen) != 1:
            return None
        if len(values) > 1 and units.relative_spread(values) > 1e-3 and not all(
            units.close(values[0], v, 1e-3) for v in values[1:]
        ):
            return None
        return float(statistics.median(values))

    def to_dict(self) -> dict:
        """Serializes mentions, groups and links for reports/traces."""
        return {
            "mentions": [
                {
                    "id": m.id, "file": m.file, "locator": m.locator,
                    "label": m.label, "value": m.value, "unit": m.unit,
                    "entity": m.entity,
                }
                for m in self._mentions.values()
            ],
            "links": [
                {"a": a, "b": b, "reason": r} for a, b, r in self._links
            ],
            "groups": {
                root: [m.id for m in ms]
                for root, ms in self.groups().items()
            },
        }
