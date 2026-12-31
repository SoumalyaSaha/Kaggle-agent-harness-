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

"""Phase 6 compatibility proof: the declared model path (no MODEL_BASE_URL,
no shim) consumes native OpenAI `tool_calls` streamed over SSE.

A local stdlib HTTP server stands in for the declared model API; the real
harness streaming path (`Agent.stream`) talks to it through the OpenAI SDK.
Nothing here touches the network.
"""

import asyncio
import http.server
import json
import os
import threading
import unittest

import openai

import harness


class FakeSession:
    workdir = "/tmp"
    mcp_servers = []
    limits = {}
    instruction = ""
    final_message = ""

    def time_left(self):
        return None

    async def log(self, text):
        pass

    async def usage(self, *args):
        pass


class _MockModel(http.server.BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(n) or b"{}")
        type(self).requests.append(body)
        base = {
            "id": "chatcmpl-mock",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "mock-native",
        }
        chunks = [
            {**base, "choices": [{"index": 0, "delta": {
                "role": "assistant", "content": None,
                "tool_calls": [{
                    "index": 0, "id": "call_native_1", "type": "function",
                    "function": {"name": "read_file", "arguments": "{\"path\": "},
                }],
            }, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {
                "tool_calls": [{
                    "index": 0, "function": {"arguments": "\"/tmp/task.md\"}"},
                }],
            }, "finish_reason": None}]},
            {**base, "choices": [{"index": 0, "delta": {},
                                  "finish_reason": "tool_calls"}]},
            {**base, "choices": [], "usage": {
                "prompt_tokens": 12, "completion_tokens": 5,
                "total_tokens": 17,
                "prompt_tokens_details": {"cached_tokens": 0},
            }},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for c in chunks:
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class TestNativeToolCallsNoShim(unittest.TestCase):
    def setUp(self):
        self._saved = {
            "MODEL_BASE_URL": os.environ.pop("MODEL_BASE_URL", None),
            "harness_client": harness.client,
            "harness_model": harness.MODEL,
        }
        _MockModel.requests = []
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _MockModel)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        harness.client = openai.AsyncOpenAI(
            base_url=f"http://127.0.0.1:{self.port}/v1",
            api_key="test-key", max_retries=0)
        harness.MODEL = "mock-native"

    def tearDown(self):
        harness.client = self._saved["harness_client"]
        harness.MODEL = self._saved["harness_model"]
        if self._saved["MODEL_BASE_URL"] is not None:
            os.environ["MODEL_BASE_URL"] = self._saved["MODEL_BASE_URL"]
        self.server.shutdown()
        self.server.server_close()

    def test_streamed_native_tool_calls(self):
        agent = harness.Agent(FakeSession())
        agent.tools = [{"type": "function", "function": {
            "name": "read_file", "description": "read",
            "parameters": {"type": "object", "properties": {}}}}]
        reply = asyncio.run(agent.stream(
            [{"role": "system", "content": "s"},
             {"role": "user", "content": "u"}],
            "auto", reserve=60))
        self.assertEqual(reply.finish, "tool_calls")
        self.assertEqual(len(reply.calls), 1)
        call = next(iter(reply.calls.values()))
        self.assertEqual(call["id"], "call_native_1")
        self.assertEqual(call["name"], "read_file")
        self.assertEqual(json.loads(call["arguments"]),
                         {"path": "/tmp/task.md"})
        self.assertIsNotNone(reply.usage)
        self.assertEqual(reply.usage.prompt_tokens, 12)
        self.assertEqual(reply.usage.completion_tokens, 5)
        # Declared path really used the streaming API with tools, and no
        # shim was installed for the call.
        self.assertTrue(_MockModel.requests)
        sent = _MockModel.requests[0]
        self.assertTrue(sent.get("stream"))
        self.assertTrue(sent.get("tools"))
        self.assertEqual(sent.get("tool_choice"), "auto")


if __name__ == "__main__":
    unittest.main()
