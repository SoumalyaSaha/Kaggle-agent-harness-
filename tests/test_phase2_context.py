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

"""Tests for Phase 2 context/cost fixes: cache accounting, deterministic
compaction stubs, and hash-based read dedup."""

import asyncio
import types
import unittest

import harness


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


class TestCompletionUsage(unittest.TestCase):
    def test_dict_with_cached_tokens(self):
        u = harness.completion_usage({
            "prompt_tokens": 1642,
            "completion_tokens": 16,
            "prompt_tokens_details": {"cached_tokens": 1641},
        })
        self.assertEqual(u.prompt_tokens, 1642)
        self.assertEqual(u.completion_tokens, 16)
        self.assertEqual(u.prompt_tokens_details.cached_tokens, 1641)

    def test_object_usage(self):
        raw = types.SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=5,
            prompt_tokens_details=types.SimpleNamespace(cached_tokens=80),
        )
        u = harness.completion_usage(raw)
        self.assertEqual(u.prompt_tokens, 100)
        self.assertEqual(u.prompt_tokens_details.cached_tokens, 80)

    def test_missing_details_is_zero(self):
        u = harness.completion_usage({
            "prompt_tokens": 10, "completion_tokens": 1,
        })
        self.assertEqual(u.prompt_tokens_details.cached_tokens, 0)


class TestDeterministicStub(unittest.TestCase):
    def test_keeps_paths_numbers_decisions(self):
        msgs = [
            {"role": "assistant", "content": "",
             "tool_calls": [{
                 "id": "c1", "type": "function",
                 "function": {
                     "name": "write_file",
                     "arguments": '{"path": "/output/memo.md", '
                                  '"content": "abc"}',
                 },
             }]},
            {"role": "tool", "tool_call_id": "c1",
             "content": "wrote /output/memo.md: 42 MPa, decision: use "
                        "the 2026 revision"},
            {"role": "user", "content": "keep the margin at 1.5"},
        ]
        stub = harness.deterministic_stub(msgs, limit=4000)
        self.assertIn("deterministic compaction stub", stub)
        self.assertIn("/output/memo.md", stub)
        self.assertIn("42 MPa", stub)
        self.assertIn("decision", stub)
        self.assertIn("1.5", stub)
        self.assertLessEqual(len(stub), 4000)


class TestDeterministicCompaction(unittest.TestCase):
    def test_replaces_old_turns_and_keeps_recent(self):
        a = harness.Agent(FakeSession())
        a.messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "working on 12.5 kN"},
            {"role": "tool", "tool_call_id": "c1",
             "content": "read /app/data.csv rows=200"},
        ]
        for i in range(8):
            a.messages.append({"role": "assistant", "content": f"step {i}"})
            a.messages.append({"role": "tool", "tool_call_id": f"c{i}",
                               "content": f"result {i} at /app/f{i}.txt"})
        a.context_window = 32768
        a.output_ceiling = 512
        orig_len = len(a.messages)
        changed = asyncio.run(
            a._compact_deterministic(force=True)
        )
        self.assertTrue(changed)
        self.assertLess(len(a.messages), orig_len)
        # system + task preserved verbatim
        self.assertEqual(a.messages[0], {"role": "system", "content": "sys"})
        self.assertEqual(a.messages[1], {"role": "user", "content": "task"})
        # stub is present as a user message after the task
        self.assertEqual(a.messages[2]["role"], "user")
        joined = "\n".join(
            str(m.get("content") or "") for m in a.messages
        )
        self.assertIn("deterministic compaction stub", joined)
        self.assertIn("read /app/data.csv rows=200", joined)
        # Some recent turn survived.
        self.assertIn("step 7", joined)

    def test_too_short_is_noop(self):
        a = harness.Agent(FakeSession())
        a.messages = [{"role": "system", "content": "s"},
                      {"role": "user", "content": "u"}]
        self.assertFalse(asyncio.run(a._compact_deterministic(False)))


class TestReadDedup(unittest.TestCase):
    def test_unchanged_reread_returns_note(self):
        a = harness.Agent(FakeSession())
        a.session.workdir = "/tmp"
        calls = {"n": 0}

        async def fake_read(path):
            calls["n"] += 1
            return "same content 123"

        a.read_file = fake_read
        import os
        saved = os.environ.get("MODEL_BASE_URL")
        os.environ["MODEL_BASE_URL"] = "http://example.invalid/v1"
        try:
            first = asyncio.run(a._run_tool("read_file", {"path": "/tmp/a.txt"}))
            second = asyncio.run(a._run_tool("read_file", {"path": "/tmp/a.txt"}))
        finally:
            if saved is None:
                os.environ.pop("MODEL_BASE_URL", None)
            else:
                os.environ["MODEL_BASE_URL"] = saved
        self.assertEqual(calls["n"], 2)
        self.assertEqual(first, "same content 123")
        self.assertIn("unchanged since it was last read", second)
        self.assertNotIn("same content 123", second)

    def test_changed_file_is_returned(self):
        a = harness.Agent(FakeSession())
        a.session.workdir = "/tmp"
        contents = ["old", "new"]

        async def fake_read(path):
            return contents.pop(0)

        a.read_file = fake_read
        first = asyncio.run(a._run_tool("read_file", {"path": "/tmp/b.txt"}))
        second = asyncio.run(a._run_tool("read_file", {"path": "/tmp/b.txt"}))
        self.assertEqual(first, "old")
        self.assertEqual(second, "new")


if __name__ == "__main__":
    unittest.main()
