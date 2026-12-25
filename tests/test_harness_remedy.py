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

"""Tests for the harness 402-credit remedy (Agent.shrink_for_credits)."""

import unittest

import harness


class FakeSession:
    workdir = "/tmp"
    mcp_servers = []
    limits = {}

    def time_left(self):
        return None

    async def log(self, text):
        pass

    async def usage(self, *args):
        pass


class TestShrinkForCredits(unittest.TestCase):
    def agent(self):
        return harness.Agent(FakeSession())

    def test_afford_count_halved_with_headroom(self):
        a = self.agent()
        a.output_ceiling = 32000
        self.assertTrue(a.shrink_for_credits(
            "This request requires more credits, or fewer max_tokens."
            " You requested up to 32000 tokens, but can only afford 714."))
        self.assertEqual(a.output_ceiling, 357)

    def test_no_afford_count_halves(self):
        a = self.agent()
        a.output_ceiling = 32000
        self.assertTrue(a.shrink_for_credits("402 insufficient credits"))
        self.assertEqual(a.output_ceiling, 16000)

    def test_floor_and_noop(self):
        a = self.agent()
        a.output_ceiling = 200
        self.assertFalse(a.shrink_for_credits("can only afford 714"))
        a.output_ceiling = 128
        self.assertFalse(a.shrink_for_credits("402"))

    def test_gate_blocks_until_first_verify_call(self):
        a = self.agent()
        # Never called: gate reports the missing verification.
        self.assertIn("has not been called", a._gate_blockers())
        # A clean verification clears the ledger blocker, but the
        # deliverable gate still refuses while nothing was written.
        a.verify_ledger({"ledger": {"mentions": [], "constraints": []}})
        self.assertTrue(a._ledger_called)
        self.assertNotIn("has not been called", a._gate_blockers())
        self.assertIn("nothing has been written", a._gate_blockers())
        # After a successful write the gate is clean.
        a._writes = 1
        self.assertEqual(a._gate_blockers(), "")

    def test_retry_after_from_message(self):
        err = ("402 in_flight_budget_exhausted ... "
               "'Retry-After': '120'}")
        self.assertEqual(harness.Agent._retry_after(err), 120)

    def test_retry_after_from_headers(self):
        class Resp:
            headers = {"Retry-After": "45"}

        class Exc(Exception):
            response = Resp()

        self.assertEqual(harness.Agent._retry_after("402", Exc()), 45)

    def test_retry_after_absent_and_capped(self):
        self.assertEqual(harness.Agent._retry_after("402 afford 714"), 0)
        self.assertEqual(
            harness.Agent._retry_after("Retry-After: 9999"), 300)


class TestCostGovernor(unittest.TestCase):
    def setUp(self):
        self._saved = {
            k: getattr(harness, k)
            for k in (
                "LM_MAX_INPUT_TOKENS", "LM_EARLY_WRITE_TURNS",
                "LM_STOP_NO_WRITE_TURNS", "LM_VERIFY_BY_TURNS",
            )
        }
        harness.LM_MAX_INPUT_TOKENS = 1000
        harness.LM_EARLY_WRITE_TURNS = 6
        harness.LM_STOP_NO_WRITE_TURNS = 12
        harness.LM_VERIFY_BY_TURNS = 8

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(harness, k, v)

    def agent(self):
        return harness.Agent(FakeSession())

    def test_input_budget_cap(self):
        a = self.agent()
        a._add_usage(600, 10, 100)
        self.assertFalse(a._over_budget())
        # No deliverable written and no ledger call yet: the cap carries a
        # bounded grace window (LM_CAP_GRACE_FRAC) so the governor can force
        # them; t.cap = 1000 * (1 + 0.20) = 1200.
        a._add_usage(500, 10, 0)
        self.assertFalse(a._over_budget())
        a._add_usage(200, 10, 0)
        self.assertTrue(a._over_budget())
        self.assertEqual(a._tok_in, 1300)
        self.assertEqual(a._tok_cache, 100)
        # Once the forced work exists, the cap applies strictly.
        b = self.agent()
        b._writes = 1
        b._ledger_called = True
        b._add_usage(1100, 10, 0)
        self.assertTrue(b._over_budget())

    def test_write_budget_checkpoint(self):
        harness.LM_WRITE_BUDGET_FRAC = 0.6
        a = self.agent()
        # 60% of 1000 tokens spent, no write yet: force a deliverable.
        a._add_usage(600, 10, 0)
        a._checkpoint()
        a._refresh_force_flags()
        self.assertTrue(a._force_write)
        # A write clears the forced-write state and forces verify at 80%.
        a._writes = 1
        a._add_usage(200, 10, 0)
        a._checkpoint()
        a._refresh_force_flags()
        self.assertFalse(a._force_write)
        self.assertTrue(a._force_verify)
        a._ledger_called = True
        a._refresh_force_flags()
        self.assertFalse(a._force_verify)

    def test_early_write_then_stop_checkpoints(self):
        a = self.agent()
        a._turns = 5
        self.assertEqual(a._checkpoint(), "")
        a._turns = 6
        self.assertEqual(a._checkpoint(), "nudge_write")
        self.assertEqual(a._checkpoint(), "")  # fired once only
        a._turns = 12
        self.assertEqual(a._checkpoint(), "stop")

    def test_verify_checkpoint_after_first_write(self):
        a = self.agent()
        a._turns = 8
        a._writes = 1
        self.assertEqual(a._checkpoint(), "nudge_verify")
        self.assertEqual(a._checkpoint(), "")  # fired once only
        a._ledger_called = True
        self.assertEqual(a._checkpoint(), "")


if __name__ == "__main__":
    unittest.main()
