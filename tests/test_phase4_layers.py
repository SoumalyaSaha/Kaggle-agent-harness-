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

"""Tests for the Phase 4 layers: dirty-bit verification cache, margin
repair ranking, read-only peer rating, and the minimal Work IR."""

import copy
import json
import unittest

import harness
from ledgermesh.rating import rate_deliverable
from ledgermesh.repair import rank_repairs, repair_plan_text
from ledgermesh.verifiers import VerificationCache, verify_ledger
from ledgermesh.workir import WorkIR


def _m(mid, file, locator, label, value, unit, entity):
    return {"id": mid, "file": file, "locator": locator,
            "label": label, "value": value, "unit": unit, "entity": entity}


def clean_ledger():
    return {
        "mentions": [
            _m("w1", "plan.pdf", "p1", "tray width", 600, "mm", "tray_width"),
            _m("w2", "tray.xlsx", "B4", "tray width", 0.6, "m", "tray_width"),
            _m("w3", "spec.docx", "3.2", "tray width", 60, "cm", "tray_width"),
            _m("l1", "str.md", "s1", "anchor load", 12, "kN", "anchor_load"),
            _m("l2", "vendor.csv", "r7", "anchor load", 2697.7, "lbf",
               "anchor_load"),
            _m("f1", "flow.csv", "r2", "chw flow", 90, "m3/h", "chw_flow"),
        ],
        "constraints": [
            {"id": "c1", "kind": "hard", "description": "tray width >= 500 mm",
             "entity": "tray_width", "op": ">=", "threshold": 500,
             "threshold_unit": "mm"},
            {"id": "c2", "kind": "hard", "description": "anchor load <= 20 kN",
             "entity": "anchor_load", "op": "<=", "threshold": 20,
             "threshold_unit": "kN"},
        ],
        "waivers": [],
    }


def _strip_stats(report):
    r = copy.deepcopy(report)
    r.pop("cache_stats", None)
    return r


class FakeSession:
    workdir = "/tmp"
    mcp_servers = []
    limits = {}
    instruction = ""

    def time_left(self):
        return None

    async def log(self, text):
        pass

    async def usage(self, *args):
        pass


class TestDirtyBitCache(unittest.TestCase):
    def test_cached_report_matches_full_report(self):
        base = clean_ledger()
        cache = VerificationCache()
        variants = [base]
        d = copy.deepcopy(base)
        d["mentions"][1]["value"] = 0.75
        variants.append(d)
        d = copy.deepcopy(base)
        d["mentions"][4]["value"] = 30
        variants.append(d)
        d = copy.deepcopy(base)
        d["waivers"] = [{"id": "c1", "reason": "approved"}]
        d["mentions"][0]["value"] = 300
        d["mentions"][1]["value"] = 0.3
        d["mentions"][2]["value"] = 30
        variants.append(d)
        for payload in variants:
            full = verify_ledger(payload)
            cached = verify_ledger(payload, cache=cache)
            self.assertEqual(_strip_stats(cached), full)
            self.assertIn("cache_stats", cached)

    def test_unchanged_recomputes_nothing_and_change_is_local(self):
        payload = clean_ledger()
        cache = VerificationCache()
        first = verify_ledger(payload, cache=cache)
        self.assertEqual(first["cache_stats"]["groups_recomputed"], 3)
        self.assertEqual(first["cache_stats"]["constraints_recomputed"], 2)
        again = verify_ledger(payload, cache=cache)
        self.assertEqual(again["cache_stats"]["groups_recomputed"], 0)
        self.assertEqual(again["cache_stats"]["constraints_recomputed"], 0)
        # Change only anchor_load: its group and constraint c2 recompute.
        changed = copy.deepcopy(payload)
        changed["mentions"][4]["value"] = 30
        third = verify_ledger(changed, cache=cache)
        self.assertEqual(third["cache_stats"]["groups_recomputed"], 1)
        self.assertEqual(third["cache_stats"]["constraints_recomputed"], 1)
        self.assertEqual(_strip_stats(third), verify_ledger(changed))
        # Explicit dirty forces recomputation even with identical payload.
        dirty = verify_ledger(changed, cache=cache, dirty={"w1"})
        self.assertEqual(dirty["cache_stats"]["groups_recomputed"], 1)
        self.assertEqual(dirty["cache_stats"]["constraints_recomputed"], 1)
        self.assertEqual(_strip_stats(dirty), verify_ledger(changed))

    def test_locator_change_invalidates_cached_group(self):
        payload = clean_ledger()
        cache = VerificationCache()
        self.assertEqual(verify_ledger(payload, cache=cache)["findings"], [])
        # Move w2 onto another mention's file+locator in the same group:
        # this creates a DUPLICATE finding and must not be served stale.
        changed = copy.deepcopy(payload)
        changed["mentions"][1]["file"] = "spec.docx"
        changed["mentions"][1]["locator"] = "3.2"
        out = verify_ledger(changed, cache=cache)
        self.assertEqual(_strip_stats(out), verify_ledger(changed))
        self.assertEqual(
            [f["code"] for f in out["findings"]], ["DUPLICATE"]
        )

    def test_register_row_reflects_waiver_transitions(self):
        base = clean_ledger()
        d = copy.deepcopy(base)
        d["mentions"][0]["value"] = 300
        d["mentions"][1]["value"] = 0.3
        d["mentions"][2]["value"] = 30
        cache = VerificationCache()
        r1 = verify_ledger(d, cache=cache)
        self.assertFalse(r1["gate_allows_finish"])
        waived = copy.deepcopy(d)
        waived["waivers"] = [{"id": "c1", "reason": "approved"}]
        r2 = verify_ledger(waived, cache=cache)
        self.assertEqual(_strip_stats(r2), verify_ledger(waived))
        self.assertTrue(r2["gate_allows_finish"])


class TestMarginRepair(unittest.TestCase):
    def test_ranks_gain_per_cost_and_targets_single_items(self):
        payload = clean_ledger()
        payload["mentions"][1]["value"] = 0.75  # value mismatch on tray_width
        payload["constraints"].append({
            "id": "c3", "kind": "hard", "description": "flow >= 100 m3/h",
            "entity": "chw_flow", "op": ">=", "threshold": 100,
            "threshold_unit": "m3/h",
        })
        report = verify_ledger(payload)
        plan = rank_repairs(payload, report)
        self.assertTrue(plan)
        # Mostly-directory candidate c3 has 1 constraint but same entity;
        # tray_width candidate clears finding + failed constraint c1, so it
        # should rank first.
        self.assertEqual(plan[0]["kind"], "VALUE_MISMATCH")
        self.assertGreaterEqual(plan[0]["compliance_gain"], 2)
        ratios = [c["gain_per_100_tokens"] for c in plan]
        self.assertEqual(ratios, sorted(ratios, reverse=True))
        self.assertEqual([c["rank"] for c in plan],
                         list(range(1, len(plan) + 1)))
        for c in plan:
            self.assertNotIn("rewrite", c["action"].lower())
            self.assertIn("token_cost", c)
            self.assertGreater(c["token_cost"], 0)
        # Deterministic.
        self.assertEqual(plan, rank_repairs(payload, report))
        text = repair_plan_text(plan)
        self.assertIn("repair plan", text)
        self.assertIn("1.", text)

    def test_clean_ledger_has_no_repairs(self):
        payload = clean_ledger()
        report = verify_ledger(payload)
        self.assertEqual(rank_repairs(payload, report), [])
        self.assertIn("nothing to repair", repair_plan_text([]))

    def test_missing_entity_and_bad_unit_suggested(self):
        payload = clean_ledger()
        payload["constraints"][0]["entity"] = "no_such_entity"
        payload["constraints"][1]["threshold_unit"] = "furlong"
        report = verify_ledger(payload)
        plan = rank_repairs(payload, report)
        actions = " ".join(c["action"] for c in plan)
        self.assertIn("add a mention carrying entity", actions)
        self.assertIn("threshold_unit", actions)


class TestPeerRating(unittest.TestCase):
    def test_clean_score_one_and_read_only(self):
        payload = clean_ledger()
        report = verify_ledger(payload)
        before = (copy.deepcopy(payload), copy.deepcopy(report))
        rating = rate_deliverable(payload, report)
        self.assertEqual(rating["score"], 1.0)
        self.assertEqual(rating["defects"], [])
        self.assertTrue(rating["gate_allows_finish"])
        self.assertTrue(rating["read_only"])
        self.assertFalse(rating["rating_used_for_gate"])
        self.assertEqual((payload, report), before)
        self.assertEqual(rating, rate_deliverable(payload, report))

    def test_defects_lower_score_without_changing_gate(self):
        payload = clean_ledger()
        payload["mentions"][4]["value"] = 30  # violates c2 and mismatches
        report = verify_ledger(payload)
        before = (copy.deepcopy(payload), copy.deepcopy(report))
        rating = rate_deliverable(payload, report)
        self.assertLess(rating["score"], 1.0)
        self.assertTrue(rating["defects"])
        kinds = {d["kind"] for d in rating["defects"]}
        self.assertIn("constraint", kinds)
        self.assertIn("identity", kinds)
        self.assertFalse(rating["gate_allows_finish"])
        self.assertEqual((payload, report), before)


class TestWorkIR(unittest.TestCase):
    def test_roundtrip_and_verify(self):
        payload = clean_ledger()
        ir = WorkIR.from_payload(payload)
        self.assertEqual(len(ir.quantities), 6)
        self.assertEqual(len(ir.checks), 2)
        self.assertEqual(
            {q.id for q in ir.quantities_for("tray_width")},
            {"w1", "w2", "w3"},
        )
        self.assertEqual(
            [q.id for q in ir.quantities_in("tray.xlsx")], ["w2"]
        )
        self.assertEqual([c.id for c in ir.checks_for("anchor_load")], ["c2"])
        re = WorkIR.from_payload(ir.to_payload())
        self.assertEqual(re, ir)
        self.assertEqual(ir.verify(), verify_ledger(payload))

    def test_waiver_roundtrip(self):
        payload = clean_ledger()
        payload["waivers"] = [{"id": "c2", "reason": "owner approved"}]
        ir = WorkIR.from_payload(payload)
        self.assertEqual(ir.checks_for("anchor_load")[0].waiver_reason,
                         "owner approved")
        back = WorkIR.from_payload(ir.to_payload())
        self.assertEqual(back, ir)


class TestHarnessPhase4Flags(unittest.TestCase):
    def _agent(self):
        a = harness.Agent(FakeSession())
        return a

    def test_flags_off_by_default_no_extra_fields(self):
        a = self._agent()
        payload = clean_ledger()
        out = json.loads(a.verify_ledger({"ledger": payload}))
        self.assertNotIn("peer_rating", out)
        self.assertNotIn("repair_plan", out)
        self.assertNotIn("cache_stats", out)

    def test_dirty_verify_flag_and_changed_files(self):
        a = self._agent()
        a._verify_cache = VerificationCache()
        payload = clean_ledger()
        out1 = json.loads(a.verify_ledger({"ledger": payload}))
        self.assertGreater(out1["cache_stats"]["groups_recomputed"], 0)
        out2 = json.loads(a.verify_ledger({"ledger": payload}))
        self.assertEqual(out2["cache_stats"]["groups_recomputed"], 0)
        # A write to plan.pdf makes w1's group dirty on the next verify.
        a._changed_files.add("/tmp/plan.pdf")
        payload2 = copy.deepcopy(payload)
        payload2["mentions"][0]["file"] = "/tmp/plan.pdf"
        out3 = json.loads(a.verify_ledger({"ledger": payload2}))
        self.assertEqual(out3["cache_stats"]["groups_recomputed"], 1)

    def test_rating_and_repair_flags_advisory_only(self):
        a = self._agent()
        saved = (harness.LM_PEER_RATING, harness.LM_MARGIN_REPAIR)
        harness.LM_PEER_RATING = True
        harness.LM_MARGIN_REPAIR = True
        try:
            payload = clean_ledger()
            payload["mentions"][4]["value"] = 30
            out = json.loads(a.verify_ledger({"ledger": payload}))
        finally:
            harness.LM_PEER_RATING, harness.LM_MARGIN_REPAIR = saved
        self.assertIn("peer_rating", out)
        self.assertIn("repair_plan", out)
        self.assertIn("repair_plan_text", out)
        b = self._agent()
        base = json.loads(b.verify_ledger({"ledger": payload}))
        self.assertEqual(
            out["gate_allows_finish"], base["gate_allows_finish"]
        )
        self.assertEqual(out["results"], base["results"])
        self.assertEqual(out["findings"], base["findings"])


if __name__ == "__main__":
    unittest.main()
