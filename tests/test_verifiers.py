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

"""Tests for ledgermesh.verifiers (evaluate, verify_ledger, cache)."""

import unittest

from ledgermesh.identity import IdentityGraph, Mention
from ledgermesh.register import Constraint, Register
from ledgermesh.verifiers import (
    VerificationCache, build_from_payload, evaluate_register, verify_ledger,
)


def graph_with(entity, value, unit, mid="m1"):
    g = IdentityGraph()
    g.add(Mention(id=mid, file="memo.docx", locator="§1", label=entity,
                  value=value, unit=unit, entity=entity))
    return g


class TestEvaluateRegister(unittest.TestCase):
    def test_pass_and_fail_with_unit_conversion(self):
        g = graph_with("bearing", 180, "kPa")
        r = Register()
        r.add(Constraint(id="c1", kind="hard", entity="bearing", op="<=",
                         threshold=200, threshold_unit="kPa"))
        r.add(Constraint(id="c2", kind="hard", entity="bearing", op="<=",
                         threshold=26, threshold_unit="psi"))
        results = evaluate_register(r, g)
        by_id = {x["id"]: x["status"] for x in results}
        self.assertEqual(by_id["c1"], "PASS")
        self.assertEqual(by_id["c2"], "FAIL")  # 26 psi ~= 179.3 kPa < 180
        self.assertFalse(r.done_gate().allowed)

    def test_missing_entity_stays_unverified(self):
        g = graph_with("other", 1, "m")
        r = Register()
        r.add(Constraint(id="c1", kind="hard", entity="nope", op="<=",
                         threshold=5, threshold_unit="m"))
        evaluate_register(r, g)
        self.assertEqual(r.get("c1").status, "UNVERIFIED")
        self.assertIn("not found", r.get("c1").evidence)

    def test_conflicting_entity_fails(self):
        g = IdentityGraph()
        g.add(Mention(id="a", file="memo.docx", value=10, unit="kPa",
                      entity="dl"))
        g.add(Mention(id="b", file="wb.xlsx", value=20, unit="kPa",
                      entity="dl"))
        r = Register()
        r.add(Constraint(id="c1", kind="hard", entity="dl", op="<=",
                         threshold=15, threshold_unit="kPa"))
        evaluate_register(r, g)
        self.assertEqual(r.get("c1").status, "FAIL")
        self.assertIn("conflicting", r.get("c1").evidence)

    def test_manual_rows_untouched(self):
        g = graph_with("dl", 10, "kPa")
        r = Register()
        r.add(Constraint(id="m1", kind="hard", description="visual check"))
        self.assertEqual(evaluate_register(r, g), [])
        self.assertEqual(r.get("m1").status, "UNVERIFIED")


class TestVerifyLedger(unittest.TestCase):
    PAYLOAD_OK = {
        "mentions": [
            {"id": "wb1", "file": "calc.xlsx", "locator": "B4",
             "label": "Roof dead load", "value": 12.5, "unit": "kPa",
             "entity": "roof_dl"},
            {"id": "md1", "file": "memo.docx", "locator": "§3.2",
             "label": "Roof dead load", "value": 12.5, "unit": "kPa",
             "entity": "roof_dl"},
        ],
        "constraints": [
            {"id": "DL-MAX", "kind": "hard", "entity": "roof_dl",
             "op": "<=", "threshold": 15, "threshold_unit": "kPa"},
        ],
    }

    def test_clean_ledger_ok(self):
        report = verify_ledger(self.PAYLOAD_OK)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["gate_allows_finish"])
        self.assertEqual(report["findings"], [])

    def test_conflict_blocks_and_reports(self):
        payload = {
            "mentions": [
                {"id": "a", "file": "memo.docx", "value": 10,
                 "unit": "kPa", "entity": "dl"},
                {"id": "b", "file": "wb.xlsx", "locator": "C2",
                 "value": 99, "unit": "kPa", "entity": "dl"},
            ],
            "constraints": [
                {"id": "c1", "kind": "hard", "entity": "dl", "op": "<=",
                 "threshold": 15, "threshold_unit": "kPa"},
            ],
        }
        report = verify_ledger(payload)
        self.assertFalse(report["ok"])
        self.assertFalse(report["gate_allows_finish"])
        self.assertEqual(report["findings"][0]["code"], "VALUE_MISMATCH")

    def test_waiver_in_payload(self):
        payload = {
            "mentions": [],
            "constraints": [
                {"id": "c1", "kind": "hard", "description": "legacy check"},
            ],
            "waivers": [{"id": "c1", "reason": "replaced by calc rev 2"}],
        }
        report = verify_ledger(payload)
        self.assertTrue(report["gate_allows_finish"], report)

    def test_links_and_quantity_key_alias(self):
        payload = {
            "mentions": [
                {"id": "a", "file": "a.md", "value": 1, "unit": "m"},
                {"id": "b", "file": "b.md", "value": 100, "unit": "cm"},
            ],
            "links": [["a", "b"]],
            "constraints": [],
        }
        graph, _ = build_from_payload(payload)
        self.assertEqual(len(graph.groups()), 1)
        self.assertEqual(graph.findings(), [])


class TestVerificationCache(unittest.TestCase):
    def test_incremental_recomputation(self):
        g = IdentityGraph()
        g.add(Mention(id="a", file="f1", value=1, unit="m", entity="span"))
        g.add(Mention(id="b", file="f2", value=100, unit="cm", entity="span"))
        g.add(Mention(id="c", file="f3", value=2, unit="m", entity="height"))
        cache = VerificationCache()
        findings, stats = cache.verify(g)
        self.assertEqual(findings, [])
        self.assertEqual(stats, {"groups": 2, "recomputed": 2})
        # Nothing changed: zero recomputation, same findings.
        findings2, stats2 = cache.verify(g)
        self.assertEqual(findings2, [])
        self.assertEqual(stats2["recomputed"], 0)
        # Change one mention in a fresh graph copy: only its group recomputes.
        g2 = IdentityGraph()
        g2.add(Mention(id="a", file="f1", value=1, unit="m", entity="span"))
        g2.add(Mention(id="b", file="f2", value=100, unit="cm", entity="span"))
        g2.add(Mention(id="c", file="f3", value=3, unit="m", entity="height"))
        findings3, stats3 = cache.verify(g2)
        self.assertEqual(stats3["recomputed"], 1)
        self.assertEqual(findings3, [])


if __name__ == "__main__":
    unittest.main()
