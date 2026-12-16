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

"""Tests for ledgermesh.formulas (spreadsheet formula audit)."""

import unittest

from ledgermesh.formulas import CellEntry, audit_formulas, parse_refs
from ledgermesh.verifiers import verify_ledger


def cell(ref, kind, text, sheet="Calc", file="wb.xlsx", expect=False):
    return CellEntry(file=file, sheet=sheet, cell=ref, kind=kind,
                     text=text, expect_formula=expect)


class TestParseRefs(unittest.TestCase):
    def test_simple_and_absolute(self):
        self.assertEqual(parse_refs("=A1+$B$2"), [(None, "A1"), (None, "B2")])

    def test_range_expands(self):
        refs = parse_refs("=SUM(A1:B2)")
        self.assertEqual(
            sorted(r for _, r in refs), ["A1", "A2", "B1", "B2"]
        )

    def test_sheet_qualified_and_quoted(self):
        refs = parse_refs("=Sheet2!A1+'My Sheet'!B3")
        self.assertEqual(refs, [("Sheet2", "A1"), ("My Sheet", "B3")])

    def test_function_names_not_refs(self):
        self.assertEqual(parse_refs("=LOG10(A1)"), [(None, "A1")])
        self.assertEqual(parse_refs("=SUM(A1:A3)"),
                         [(None, "A1"), (None, "A2"), (None, "A3")])

    def test_big_range_endpoints_only(self):
        refs = parse_refs("=SUM(A1:Z1000)")
        self.assertLessEqual(len(refs), 2)


class TestAudit(unittest.TestCase):
    def test_hardcoded_value_flagged(self):
        cells = [cell("D5", "value", "12345", expect=True)]
        findings = audit_formulas(cells)
        self.assertEqual([f.code for f in findings], ["HARDCODED_VALUE"])
        self.assertIn("wb.xlsx:Calc!D5", findings[0].coord)

    def test_formula_cell_clean(self):
        cells = [
            cell("A1", "input", "10"),
            cell("A2", "input", "20"),
            cell("A3", "formula", "=SUM(A1:A2)", expect=True),
        ]
        self.assertEqual(audit_formulas(cells), [])

    def test_bad_formula_variants(self):
        for text in ["SUM(A1:A2)", "=SUM(A1:A2", "=SUM(A1))", "=", "=A1+"]:
            findings = audit_formulas([cell("B1", "formula", text)])
            self.assertEqual([f.code for f in findings], ["BAD_FORMULA"],
                             text)

    def test_unresolved_only_on_complete_sheets(self):
        cells = [cell("C1", "formula", "=A9*2")]
        self.assertEqual(audit_formulas(cells), [])  # incomplete: silent
        findings = audit_formulas(cells, {"wb.xlsx:Calc"})
        self.assertEqual([f.code for f in findings], ["UNRESOLVED_REF"])
        self.assertIn("A9", findings[0].message)

    def test_resolved_on_complete_sheet(self):
        cells = [
            cell("A9", "input", "3"),
            cell("C1", "formula", "=A9*2"),
        ]
        self.assertEqual(audit_formulas(cells, {"wb.xlsx:Calc"}), [])


class TestVerifyLedgerIntegration(unittest.TestCase):
    def test_hardcoded_blocks_ok(self):
        payload = {
            "mentions": [],
            "constraints": [],
            "cells": [
                {"file": "wb.xlsx", "sheet": "Calc", "cell": "D5",
                 "kind": "value", "text": "999", "expect_formula": True},
            ],
        }
        report = verify_ledger(payload)
        self.assertFalse(report["ok"])
        codes = [f["code"] for f in report["formula_findings"]]
        self.assertEqual(codes, ["HARDCODED_VALUE"])
        self.assertTrue(any("D5" in b for b in report["blockers"]))

    def test_clean_formulas_keep_ok(self):
        payload = {
            "mentions": [],
            "constraints": [],
            "cells": [
                {"file": "wb.xlsx", "sheet": "Calc", "cell": "A1",
                 "kind": "input", "text": "5"},
                {"file": "wb.xlsx", "sheet": "Calc", "cell": "A2",
                 "kind": "formula", "text": "=A1*2", "expect_formula": True},
            ],
            "complete_sheets": ["wb.xlsx:Calc"],
        }
        report = verify_ledger(payload)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["formula_findings"], [])


if __name__ == "__main__":
    unittest.main()
