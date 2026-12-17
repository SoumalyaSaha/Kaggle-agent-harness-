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

"""Tests for ledgermesh.register (constraints + done-gate)."""

import unittest

from ledgermesh.register import HARD, SOFT, Constraint, Register


def reg_with(*rows):
    r = Register()
    for row in rows:
        r.add(row)
    return r


class TestRegister(unittest.TestCase):
    def test_validation(self):
        with self.assertRaises(ValueError):
            Constraint(id="")
        with self.assertRaises(ValueError):
            Constraint(id="c1", kind="medium")
        with self.assertRaises(ValueError):
            Constraint(id="c1", op="<=", entity="e")  # threshold missing
        with self.assertRaises(ValueError):
            Constraint(id="c1", op="=<", threshold=1)
        r = reg_with(Constraint(id="c1"))
        with self.assertRaises(ValueError):
            r.add(Constraint(id="c1"))  # duplicate id

    def test_empty_register_gate_allows(self):
        gate = Register().done_gate()
        self.assertTrue(gate.allowed)
        self.assertEqual(gate.blockers, ())

    def test_unverified_hard_blocks(self):
        r = reg_with(Constraint(id="c1", kind=HARD,
                                description="bearing <= allowable"))
        gate = r.done_gate()
        self.assertFalse(gate.allowed)
        self.assertEqual(len(gate.blockers), 1)
        self.assertIn("UNVERIFIED", gate.blockers[0])

    def test_pass_unblocks_and_fail_blocks(self):
        r = reg_with(Constraint(id="c1", kind=HARD),
                     Constraint(id="c2", kind=HARD))
        r.record("c1", True, "calc §4")
        self.assertFalse(r.done_gate().allowed)  # c2 still unverified
        r.record("c2", False, "exceeds by 12%")
        gate = r.done_gate()
        self.assertFalse(gate.allowed)
        self.assertIn("FAILS", gate.blockers[0])
        self.assertIn("exceeds by 12%", gate.blockers[0])
        r.record("c2", True, "revised footing passes")
        self.assertTrue(r.done_gate().allowed)

    def test_soft_never_blocks(self):
        r = reg_with(Constraint(id="s1", kind=SOFT, description="nice-to-have"))
        self.assertTrue(r.done_gate().allowed)
        r.record("s1", False, "not met")
        self.assertTrue(r.done_gate().allowed)

    def test_waiver_requires_reason_and_unblocks(self):
        r = reg_with(Constraint(id="c1", kind=HARD))
        with self.assertRaises(ValueError):
            r.waive("c1", "")
        r.waive("c1", "  superseded by addendum 3  ")
        self.assertTrue(r.done_gate().allowed)
        self.assertEqual(r.get("c1").status, "WAIVED")
        self.assertEqual(r.get("c1").waiver_reason,
                         "superseded by addendum 3")

    def test_waiver_survives_failing_reevaluation(self):
        r = reg_with(Constraint(id="c1", kind=HARD))
        r.waive("c1", "owner accepted the deviation")
        # A later failing evaluation must not overwrite the waiver
        # (measured defect: WAIVED became FAIL and the gate blocked).
        r.record("c1", False, "still exceeds the limit")
        self.assertEqual(r.get("c1").status, "WAIVED")
        self.assertEqual(r.get("c1").waiver_reason,
                         "owner accepted the deviation")
        self.assertTrue(r.done_gate().allowed)
        # A passing re-check clears the waiver.
        r.record("c1", True, "revised design passes")
        self.assertEqual(r.get("c1").status, "PASS")
        self.assertEqual(r.get("c1").waiver_reason, "")

    def test_summary_counts(self):
        r = reg_with(Constraint(id="a", kind=HARD),
                     Constraint(id="b", kind=HARD),
                     Constraint(id="c", kind=SOFT))
        r.record("a", True)
        r.waive("b", "reason")
        s = r.summary()
        self.assertEqual(s[HARD], {"UNVERIFIED": 0, "PASS": 1,
                                   "FAIL": 0, "WAIVED": 1})
        self.assertEqual(s[SOFT]["UNVERIFIED"], 1)

    def test_to_dict(self):
        r = reg_with(Constraint(id="a", kind=HARD, description="d",
                                entity="e", op="<=", threshold=10,
                                threshold_unit="kPa"))
        d = r.to_dict()
        self.assertEqual(d["constraints"][0]["id"], "a")
        self.assertEqual(d["constraints"][0]["threshold"], 10)
        self.assertIn("hard", d["summary"])


if __name__ == "__main__":
    unittest.main()
