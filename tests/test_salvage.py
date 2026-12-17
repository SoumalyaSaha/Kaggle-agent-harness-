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

    def test_no_tool_call(self):
        self.assertIsNone(harness.salvage_tool_call("just prose"))
        self.assertIsNone(harness.salvage_tool_call('{"foo":'))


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
