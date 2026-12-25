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

"""Smoke tests for the salted metamorphic verifier fuzz and dirty-bit
measurement scripts."""

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestPhase4Scripts(unittest.TestCase):
    def test_fuzz_script_reports_recall_and_precision(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "fuzz_verifier.py"),
             "--salt", "7", "--faults", "15", "--clean", "8"],
            capture_output=True, text=True, timeout=60, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertTrue(out["base_ok"])
        self.assertEqual(out["faults"], 15)
        self.assertEqual(out["clean_cases"], 8)
        self.assertEqual(out["clean_flagged"], 0)
        self.assertEqual(out["precision"], 1.0)
        self.assertGreaterEqual(out["recall"], 12 / 15)

    def test_dirty_bit_script_matches_reports(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "measure_dirty_bit.py"),
             "--entities", "20", "--constraints", "10", "--steps", "6",
             "--repeats", "2"],
            capture_output=True, text=True, timeout=60, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["report_mismatches"], 0)
        self.assertGreater(out["groups_recomputed"], 0)
        self.assertLess(out["groups_recomputed"], out["groups_total"])
        self.assertGreater(out["wall_time_cut_pct"], 0)


if __name__ == "__main__":
    unittest.main()
