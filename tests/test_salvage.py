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


if __name__ == "__main__":
    unittest.main()
