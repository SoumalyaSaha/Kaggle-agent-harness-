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

"""Deterministic spreadsheet formula audit over ledger cell entries.

The harness/model reports workbook cells as ledger entries (file, sheet,
cell, kind, text). This module checks, without opening any workbook:

- HARDCODED_VALUE: a cell expected to be a formula holds a value instead
  (the classic silent-error source in cost/sizing workbooks).
- BAD_FORMULA: a formula cell whose text is not a well-formed formula
  (missing leading ``=``, unbalanced parentheses, empty body).
- UNRESOLVED_REF: a formula references a same-sheet cell that is absent
  from the reported map. Only enforced for sheets the caller marks
  complete, so partial reports never produce false alarms.

Reference parsing handles ``A1``, ``$A$1``, ranges ``A1:B5`` (capped
expansion), sheet-qualified refs ``Sheet2!A1`` and quoted sheet names
``'My Sheet'!A1``. Function names (``SUM(``) are not treated as refs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_RANGE_CELLS = 256

_REF_RE = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-z0-9_]+))!)?"
    r"(\$?[A-Za-z]+)(\$?[0-9]+)"
    r"(?::(\$?[A-Za-z]+)(\$?[0-9]+))?"
)
# A token immediately followed by "(" is a function call, not a ref.
_FUNC_TAIL_RE = re.compile(r"\(")


@dataclass(frozen=True)
class CellEntry:
    """One reported workbook cell."""

    file: str
    sheet: str = ""
    cell: str = ""  # A1 reference or defined name
    kind: str = "value"  # "formula" | "value" | "input"
    text: str = ""  # formula text (with leading "=") or literal value
    expect_formula: bool = False

    @property
    def coord(self) -> str:
        """Canonical `file:sheet!cell` coordinate for messages."""
        where = f"{self.sheet}!" if self.sheet else ""
        return f"{self.file}:{where}{self.cell}"


@dataclass(frozen=True)
class FormulaFinding:
    """One formula-audit problem."""

    code: str  # HARDCODED_VALUE | BAD_FORMULA | UNRESOLVED_REF
    coord: str
    message: str


def _col_to_num(col: str) -> int:
    n = 0
    for ch in col.upper().replace("$", ""):
        n = n * 26 + (ord(ch) - 64)
    return n


def _num_to_col(n: int) -> str:
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def parse_refs(formula: str) -> list[tuple[str | None, str]]:
    """Returns (sheet-or-None, A1-ref) for every reference in a formula.

    Sheet-qualified refs carry their sheet; unqualified refs carry None
    (meaning "same sheet as the formula"). Ranges expand to individual
    cells up to MAX_RANGE_CELLS; function names are excluded.
    """
    out: list[tuple[str | None, str]] = []
    seen: set[tuple[str | None, str]] = set()
    for m in _REF_RE.finditer(formula or ""):
        tail = formula[m.end():m.end() + 1]
        if tail == "(":
            continue  # function call name, e.g. LOG10(
        sheet = m.group(1) or m.group(2)
        c1 = m.group(3).replace("$", "").upper()
        r1 = int(m.group(4).replace("$", ""))
        if m.group(5):
            c2 = m.group(5).replace("$", "").upper()
            r2 = int(m.group(6).replace("$", ""))
            lo_c, hi_c = sorted((_col_to_num(c1), _col_to_num(c2)))
            lo_r, hi_r = sorted((r1, r2))
            if (hi_c - lo_c + 1) * (hi_r - lo_r + 1) > MAX_RANGE_CELLS:
                # Report the range endpoints only; callers needing full
                # coverage should pass explicit cells.
                for ref in (f"{c1}{r1}", f"{c2}{r2}"):
                    key = (sheet, ref)
                    if key not in seen:
                        seen.add(key)
                        out.append(key)
                continue
            for cn in range(lo_c, hi_c + 1):
                for rn in range(lo_r, hi_r + 1):
                    ref = f"{_num_to_col(cn)}{rn}"
                    key = (sheet, ref)
                    if key not in seen:
                        seen.add(key)
                        out.append(key)
        else:
            ref = f"{c1}{r1}"
            key = (sheet, ref)
            if key not in seen:
                seen.add(key)
                out.append(key)
    return out


def _bad_formula_reason(text: str) -> str:
    """Returns why formula text is malformed, or "" if it looks fine."""
    if not text or not text.strip():
        return "empty formula"
    if not text.lstrip().startswith("="):
        return "formula does not start with '='"
    body = text.lstrip()[1:].strip()
    if not body:
        return "empty formula body"
    depth = 0
    in_str = False
    prev = ""
    for ch in body:
        if ch == '"' and prev != "\\":
            in_str = not in_str
        elif not in_str:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    return "unbalanced parentheses"
        prev = ch
    if in_str:
        return "unterminated string literal"
    if depth != 0:
        return "unbalanced parentheses"
    if body.rstrip()[-1] in "+-*/^&,":
        return "formula ends with an operator"
    return ""


def audit_formulas(cells: list[CellEntry],
                   complete_sheets: set[str] | None = None) -> list[FormulaFinding]:
    """Audits reported cells; returns findings in deterministic order.

    Args:
        cells: Reported cell entries.
        complete_sheets: `file:sheet` keys whose cell map is complete;
            UNRESOLVED_REF is only enforced on these sheets.
    """
    complete_sheets = complete_sheets or set()
    by_coord: dict[tuple[str, str, str], CellEntry] = {}
    for c in cells:
        by_coord[(c.file, c.sheet, c.cell.upper().replace("$", ""))] = c
    findings: list[FormulaFinding] = []
    for c in cells:
        if c.expect_formula and c.kind != "formula":
            findings.append(FormulaFinding(
                "HARDCODED_VALUE", c.coord,
                f"{c.coord} must be a formula but holds"
                f" {c.kind} {c.text!r}",
            ))
        if c.kind != "formula":
            continue
        reason = _bad_formula_reason(c.text)
        if reason:
            findings.append(FormulaFinding(
                "BAD_FORMULA", c.coord,
                f"{c.coord}: {reason} ({c.text!r})",
            ))
            continue
        sheet_key = f"{c.file}:{c.sheet}"
        if sheet_key not in complete_sheets:
            continue
        for sheet, ref in parse_refs(c.text):
            target_sheet = sheet if sheet is not None else c.sheet
            key = (c.file, target_sheet, ref.upper())
            if key not in by_coord:
                findings.append(FormulaFinding(
                    "UNRESOLVED_REF", c.coord,
                    f"{c.coord} references {target_sheet}!{ref},"
                    " which is not in the reported cells for"
                    f" {sheet_key} (complete sheet)",
                ))
    findings.sort(key=lambda f: (f.code, f.coord, f.message))
    return findings
