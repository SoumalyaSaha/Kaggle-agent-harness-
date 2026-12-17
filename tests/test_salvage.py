import asyncio
import json
import unittest

import harness


class TestSalvageToolCall(unittest.TestCase):
    def test_complete_json_parses(self):
        r = harness.salvage_tool_call(
            '{"tool_call":{"name":"bash","arguments":{"command":"ls"}}}')
        self.assertEqual(r, ("bash", json.dumps({"command": "ls"})))

    def test_truncated_mid_string(self):
        text = ('{"tool_call":{"name":"verify_ledger","arguments":'
                '{"ledger":{"mentions":[{"id":"1","file":"a')
        r = harness.salvage_tool_call(text)
        self.assertIsNotNone(r)
        self.assertEqual(r[0], "verify_ledger")
        self.assertIn("ledger", json.loads(r[1]))

    def test_truncated_mid_key(self):
        text = ('{"tool_call":{"name":"write_file","arguments":'
                '{"path":"out/x.md","content":"hello')
        r = harness.salvage_tool_call(text)
        self.assertIsNotNone(r)
        self.assertEqual(r[0], "write_file")

    def test_raw_newline_in_string_keeps_content(self):
        # Measured on v18: the model emits raw newlines inside JSON strings;
        # strict parsing rejected the object and the fallback dropped content.
        text = ('{"tool_call":{"name":"write_file","arguments":'
                '{"path":"a.py","content":"line1\nline2')
        r = harness.salvage_tool_call(text)
        self.assertIsNotNone(r)
        self.assertEqual(r[0], "write_file")
        args = json.loads(r[1])
        self.assertEqual(args["path"], "a.py")
        self.assertIn("line1", args["content"])

    def test_no_tool_call(self):
        self.assertIsNone(harness.salvage_tool_call("just prose"))
        self.assertIsNone(harness.salvage_tool_call('{"foo":'))


class _FakeSession:
    workdir = "/tmp"
    mcp_servers = []
    limits = {}
    instruction = "do the task"

    def time_left(self):
        return None

    async def log(self, text):
        pass

    async def write_file(self, path, data, append=False):
        return len(data)


class TestRepeatGuard(unittest.TestCase):
    def test_same_failing_call_is_not_executed_again(self):
        a = harness.Agent(_FakeSession())
        a._read_done = True
        args = {"path": "x.py"}  # no content -> error every time
        r1 = asyncio.run(a.run_tool("write_file", args))
        self.assertTrue(r1.startswith("error:"))
        asyncio.run(a.run_tool("write_file", args))
        r3 = asyncio.run(a.run_tool("write_file", args))
        self.assertIn("already failed", r3)

    def test_different_args_reset_the_guard(self):
        a = harness.Agent(_FakeSession())
        a._read_done = True
        asyncio.run(a.run_tool("write_file", {"path": "x.py"}))
        asyncio.run(a.run_tool("write_file", {"path": "x.py"}))
        r = asyncio.run(a.run_tool("write_file", {"path": "y.py"}))
        self.assertNotIn("already failed", r)

    def test_write_outside_workspace_blocked(self):
        # Measured on v18: the model mutated the path (/app3, /appn) and
        # kept writing outside the workspace.
        a = harness.Agent(_FakeSession())
        a._read_done = True
        r = asyncio.run(a.run_tool(
            "write_file", {"path": "/etc/passwd", "content": "x"}))
        self.assertIn("outside the workspace", r)

    def test_write_inside_workspace_allowed(self):
        a = harness.Agent(_FakeSession())
        a._read_done = True
        r = asyncio.run(a.run_tool(
            "write_file", {"path": "out.txt", "content": "x"}))
        self.assertIn("now holds", r)


class TestShimMessages(unittest.TestCase):
    def test_tool_messages_flattened(self):
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "do it"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "bash",
                             "arguments": '{"command": "ls"}'}}]},
            {"role": "tool", "tool_call_id": "call_1",
             "content": "exit code 0\ninput"},
            {"role": "assistant", "content": "done"},
        ]
        out = harness.shim_messages(msgs)
        self.assertEqual([m["role"] for m in out],
                         ["system", "user", "assistant", "user", "assistant"])
        self.assertIn('"tool_call"', out[2]["content"])
        self.assertIn('"bash"', out[2]["content"])
        self.assertEqual(out[3]["content"], "Tool result (bash):\nexit code 0\ninput")
        self.assertEqual(out[4]["content"], "done")

    def test_plain_messages_unchanged(self):
        msgs = [{"role": "user", "content": "hi"}]
        self.assertEqual(harness.shim_messages(msgs),
                         [{"role": "user", "content": "hi"}])


if __name__ == "__main__":
    unittest.main()
