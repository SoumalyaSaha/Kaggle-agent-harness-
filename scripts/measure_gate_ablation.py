#!/usr/bin/env python3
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

"""Ablation measurements for the LedgerMesh harness layers.

Measures, on fixed states, whether the done-gate blocks a finish (gate on
vs off) and how many truncated tool-call payloads the salvage step
recovers (salvage on vs off). Pure/offline; no model calls.

Usage:
  python3 scripts/measure_gate_ablation.py
"""

from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import harness  # noqa: E402


class _Session:
    workdir = "/tmp"
    mcp_servers: list = []
    limits: dict = {}
    instruction = "You are working in `/tmp/proj`. Write the final deliverable to `/tmp/proj/output/submission.zip`."

    def time_left(self):
        return None

    async def log(self, text):
        pass

    async def usage(self, *args):
        pass


def _agent(gate: str) -> harness.Agent:
    os.environ["LEDGERMESH_DONE_GATE"] = gate
    try:
        return harness.Agent(_Session())
    finally:
        os.environ.pop("LEDGERMESH_DONE_GATE", None)


def gate_states() -> list[tuple[str, callable, callable]]:
    """Returns (state name, setup, expect_blocked) cases."""
    def nothing(a):
        pass

    def wrote_stub(a):
        a._writes = 1
        a._deliverable_written = True

    def wrote_and_verified(a):
        wrote_stub(a)
        a._ledger_called = True

    def verified_only(a):
        a._ledger_called = True

    return [
        ("no_write_no_ledger", nothing),
        ("deliverable_written_no_ledger", wrote_stub),
        ("ledger_verified_no_write", verified_only),
        ("deliverable_written_and_verified", wrote_and_verified),
    ]


SALVAGE_SAMPLES = [
    # (label, truncated tool-call text)
    ("write_file_mid_content",
     '{"tool_call":{"name":"write_file","arguments":{"path":"output/a.md",'
     '"content":"# Title\\nline one\\nline two'),
    ("verify_ledger_mid_array",
     '{"tool_call":{"name":"verify_ledger","arguments":{"ledger":'
     '{"mentions":[{"id":"m1","file":"a.pdf","value":12'),
    ("bash_mid_command",
     '{"tool_call":{"name":"bash","arguments":{"command":"python3 -m zipfile'),
    ("complete_call",
     '{"tool_call":{"name":"bash","arguments":{"command":"ls"}}}'),
    ("prose_not_json", "I will now write the deliverable."),
]


def main() -> int:
  rows = []
  for state, setup in gate_states():
    on, off = _agent("hard"), _agent("off")
    for a in (on, off):
      setup(a)
    blocked_on = bool(on._gate_blockers())
    blocked_off = bool(off._gate_blockers())
    rows.append({"state": state, "gate_on_blocks": blocked_on,
                 "gate_off_blocks": blocked_off})

  sal = []
  for label, text in SALVAGE_SAMPLES:
    try:
      json.loads(text)
      raw = True
    except Exception:
      raw = False
    recovered = harness.salvage_tool_call(text) is not None
    sal.append({"sample": label, "parsed_without_salvage": raw,
                "recovered_with_salvage": recovered})

  out = {
      "gate_ablation": rows,
      "salvage_ablation": sal,
      "summary": {
          "gate_on_blocks": sum(r["gate_on_blocks"] for r in rows),
          "gate_off_blocks": sum(r["gate_off_blocks"] for r in rows),
          "states": len(rows),
          "salvage_recovered": sum(r["recovered_with_salvage"] for r in sal),
          "salvage_samples": len(sal),
      },
  }
  print(json.dumps(out, indent=1))
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
