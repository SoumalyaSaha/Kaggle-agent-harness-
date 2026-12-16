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
        # A clean verification clears the blockers.
        a.verify_ledger({"ledger": {"mentions": [], "constraints": []}})
        self.assertTrue(a._ledger_called)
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


if __name__ == "__main__":
    unittest.main()
