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

"""Tests for ledgermesh.assurance (proof-carrying assurance card)."""

import copy
import unittest

from ledgermesh.assurance import (
    build_assurance_card, ledger_digest, verify_assurance_card,
)
from ledgermesh.verifiers import verify_ledger

PAYLOAD = {
    "mentions": [
        {"id": "a", "file": "memo.docx", "value": 10, "unit": "kPa",
         "entity": "dl"},
        {"id": "b", "file": "wb.xlsx", "locator": "C2", "value": 10,
         "unit": "kPa", "entity": "dl"},
    ],
    "constraints": [
        {"id": "c1", "kind": "hard", "entity": "dl", "op": "<=",
         "threshold": 15, "threshold_unit": "kPa"},
    ],
}


class TestAssuranceCard(unittest.TestCase):
    def test_card_verifies_and_counts(self):
        report = verify_ledger(PAYLOAD)
        card = build_assurance_card(PAYLOAD, report, model="test-model")
        self.assertTrue(verify_assurance_card(card))
        self.assertTrue(card["ok"])
        self.assertEqual(card["counts"]["mentions"], 2)
        self.assertEqual(card["counts"]["constraints"], 1)
        self.assertEqual(card["constraints"][0]["status"], "PASS")
        self.assertEqual(card["ledger_sha256"], ledger_digest(PAYLOAD))
        self.assertEqual(len(card["card_sha256"]), 64)

    def test_deterministic(self):
        report = verify_ledger(PAYLOAD)
        c1 = build_assurance_card(PAYLOAD, report)
        c2 = build_assurance_card(copy.deepcopy(PAYLOAD),
                                  verify_ledger(PAYLOAD))
        self.assertEqual(c1, c2)

    def test_tamper_detected(self):
        card = build_assurance_card(PAYLOAD, verify_ledger(PAYLOAD))
        card["ok"] = False
        self.assertFalse(verify_assurance_card(card))
        card2 = build_assurance_card(PAYLOAD, verify_ledger(PAYLOAD))
        card2["constraints"][0]["status"] = "FAIL"
        self.assertFalse(verify_assurance_card(card2))
        self.assertFalse(verify_assurance_card({}))

    def test_ledger_change_changes_digest(self):
        other = copy.deepcopy(PAYLOAD)
        other["mentions"][0]["value"] = 11
        self.assertNotEqual(ledger_digest(PAYLOAD), ledger_digest(other))

    def test_emit_flag_excluded_from_digest(self):
        flagged = dict(PAYLOAD, emit_assurance_card=True)
        self.assertEqual(ledger_digest(PAYLOAD), ledger_digest(flagged))

    def test_verify_ledger_emits_card_on_request(self):
        report = verify_ledger(dict(PAYLOAD, emit_assurance_card=True))
        self.assertIn("assurance_card", report)
        self.assertTrue(verify_assurance_card(report["assurance_card"]))
        plain = verify_ledger(PAYLOAD)
        self.assertNotIn("assurance_card", plain)

    def test_failing_ledger_card_shows_blockers(self):
        bad = copy.deepcopy(PAYLOAD)
        bad["mentions"][1]["value"] = 99
        report = verify_ledger(bad)
        card = build_assurance_card(bad, report)
        self.assertFalse(card["ok"])
        self.assertGreaterEqual(card["counts"]["identity_findings"], 1)
        self.assertTrue(verify_assurance_card(card))


if __name__ == "__main__":
    unittest.main()
