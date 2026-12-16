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

"""Tests for ledgermesh.identity (cross-file quantity graph)."""

import unittest

from ledgermesh.identity import IdentityGraph, Mention


def m(mid, value, unit, file="memo.docx", locator="§3", entity="", label=""):
    return Mention(id=mid, file=file, locator=locator, label=label,
                   value=value, unit=unit, entity=entity)


class TestLinking(unittest.TestCase):
    def test_entity_key_auto_links(self):
        g = IdentityGraph()
        g.add(m("a", 12.5, "kPa", entity="roof_dl"))
        g.add(m("b", 12.5, "kPa", file="wb.xlsx", locator="B4",
                entity="roof_dl"))
        self.assertEqual(len(g.groups()), 1)
        self.assertEqual(g.findings(), [])

    def test_explicit_link(self):
        g = IdentityGraph()
        g.add(m("a", 100, "mm"))
        g.add(m("b", 4, "in", file="cad.ifc", locator="wall-7"))
        self.assertEqual(len(g.groups()), 2)
        g.link("a", "b", "same wall length")
        self.assertEqual(len(g.groups()), 1)

    def test_link_unknown_id_raises(self):
        g = IdentityGraph()
        g.add(m("a", 1, "m"))
        with self.assertRaises(KeyError):
            g.link("a", "missing")
        with self.assertRaises(ValueError):
            g.add(m("a", 2, "m"))  # duplicate id

    def test_no_label_guessing(self):
        # Same label, no entity/link: must stay separate groups.
        g = IdentityGraph()
        g.add(m("a", 5, "kPa", label="dead load"))
        g.add(m("b", 50, "kPa", file="wb.xlsx", label="dead load"))
        self.assertEqual(len(g.groups()), 2)
        self.assertEqual(g.findings(), [])  # unlinked => nothing to compare


class TestVerification(unittest.TestCase):
    def test_consistent_across_units(self):
        g = IdentityGraph()
        g.add(m("a", 1, "kip/ft", entity="line_load"))
        g.add(m("b", 4448.2216152605 / 0.3048, "N/m", file="wb.xlsx",
                locator="D9", entity="line_load"))
        self.assertEqual(g.findings(), [])
        self.assertAlmostEqual(g.consensus("line_load"),
                               4448.2216152605 / 0.3048)

    def test_value_mismatch_detected(self):
        g = IdentityGraph()
        g.add(m("a", 10, "kPa", entity="dl"))
        g.add(m("b", 12, "kPa", file="calc.py", locator="L12", entity="dl"))
        findings = g.findings()
        self.assertEqual([f.code for f in findings], ["VALUE_MISMATCH"])
        self.assertEqual(set(findings[0].mention_ids), {"a", "b"})
        self.assertIsNone(g.consensus("dl"))

    def test_within_rounding_tolerance(self):
        g = IdentityGraph()
        g.add(m("a", 10.0, "kPa", entity="dl"))
        g.add(m("b", 10.004, "kPa", file="wb.xlsx", entity="dl"))
        self.assertEqual(g.findings(rel_tol=1e-3), [])
        self.assertIsNotNone(g.consensus("dl"))

    def test_dimension_mismatch_detected(self):
        g = IdentityGraph()
        g.add(m("a", 12.5, "kPa", entity="dl"))
        g.add(m("b", 12.5, "kg", file="bom.csv", locator="row-3",
                entity="dl"))
        codes = [f.code for f in g.findings()]
        self.assertIn("DIMENSION_MISMATCH", codes)
        self.assertIsNone(g.consensus("dl"))

    def test_unknown_unit_finding(self):
        g = IdentityGraph()
        g.add(m("a", 3, "furlongs", entity="span"))
        codes = [f.code for f in g.findings()]
        self.assertEqual(codes, ["UNKNOWN_UNIT"])
        self.assertIsNone(g.consensus("span"))

    def test_duplicate_locator_finding(self):
        g = IdentityGraph()
        g.add(m("a", 5, "m", file="spec.md", locator="Table 2", entity="x"))
        g.add(m("b", 5, "m", file="spec.md", locator="Table 2", entity="x"))
        codes = [f.code for f in g.findings()]
        self.assertIn("DUPLICATE", codes)

    def test_transitive_group(self):
        g = IdentityGraph()
        g.add(m("a", 1, "m", entity="L"))
        g.add(m("b", 100, "cm", file="wb.xlsx"))
        g.add(m("c", 39.3701, "in", file="cad.ifc", locator="e-1"))
        g.link("a", "b")
        g.link("b", "c")
        self.assertEqual(len(g.groups()), 1)
        self.assertEqual(g.findings(), [])

    def test_temperature_consensus_in_kelvin(self):
        g = IdentityGraph()
        g.add(m("a", 20, "degC", entity="ambient"))
        g.add(m("b", 68, "degF", file="wb.xlsx", locator="K2",
                entity="ambient"))
        self.assertEqual(g.findings(), [])
        self.assertAlmostEqual(g.consensus("ambient"), 293.15)

    def test_to_dict_roundtrip_shape(self):
        g = IdentityGraph()
        g.add(m("a", 1, "m", entity="span"))
        d = g.to_dict()
        self.assertEqual(d["mentions"][0]["id"], "a")
        self.assertEqual(list(d["groups"].values()), [["a"]])


if __name__ == "__main__":
    unittest.main()
