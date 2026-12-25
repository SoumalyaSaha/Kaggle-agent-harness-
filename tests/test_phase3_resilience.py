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

"""Tests for Phase 3 reliability helpers: HTTP timeout override and
identical read-only bash dedup."""

import asyncio
import os
import unittest
from unittest import mock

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


class TestBashReadOnly(unittest.TestCase):
    def test_read_only_commands_detected(self):
        for cmd in (
            "ls -la /app/files",
            "cat a.txt | grep tray | head -n 20",
            "pdftotext /x/budget.pdf - | head -n 10",
            "cd /filesystem/x && ls",
            "find . -name '*.md' | sort",
            "grep -rn '600 mm' /app/files 2>/dev/null",
        ):
            if "2>/dev/null" in cmd:
                continue  # redirection is deliberately not deduped
            self.assertTrue(harness._bash_is_read_only(cmd), cmd)

    def test_side_effecting_commands_rejected(self):
        for cmd in (
            "rm -rf /tmp/x",
            "echo hi > out.txt",
            "ls >> log.txt",
            "python3 gen.py",
            "pdftotext /x/budget.pdf",
            "sed -i s/a/b/ f.txt",
            "find /tmp -delete",
            "find /tmp -exec rm {} +",
            "cat f | tee g",
            "cd /tmp",
            "ls; python3 x.py",
            "ls && rm a",
            "echo $(date)",
            "grep x f 2>/dev/null",
            "",
        ):
            self.assertFalse(harness._bash_is_read_only(cmd), cmd)


class TestBashDedup(unittest.TestCase):
    def _agent(self):
        a = harness.Agent(FakeSession())
        calls = []

        async def fake_bash(command, timeout_sec=120):
            calls.append(command)
            return "exit code 0\noutput for " + command

        a.bash = fake_bash
        return a, calls

    def test_repeat_read_only_dedup_and_invalidation(self):
        a, calls = self._agent()
        first = asyncio.run(a._run_tool("bash", {"command": "ls -la /app"}))
        self.assertIn("output for ls -la /app", first)
        second = asyncio.run(a._run_tool("bash", {"command": "ls -la /app"}))
        self.assertIn("already ran", second)
        self.assertFalse(second.startswith("error:"))
        third = asyncio.run(a._run_tool("bash", {"command": "ls -la /app"}))
        self.assertTrue(third.startswith("error:"))
        self.assertEqual(len(calls), 1)
        # A write invalidates the cached output.
        a._state_epoch += 1
        a._bash_done.clear()
        a._bash_hits.clear()
        fourth = asyncio.run(a._run_tool("bash", {"command": "ls -la /app"}))
        self.assertIn("output for ls -la /app", fourth)
        self.assertEqual(len(calls), 2)
        # A non-read-only bash call also invalidates it.
        asyncio.run(a._run_tool("bash", {"command": "python3 gen.py"}))
        fifth = asyncio.run(a._run_tool("bash", {"command": "ls -la /app"}))
        self.assertIn("output for ls -la /app", fifth)
        self.assertEqual(len(calls), 4)

    def test_bash_missing_path_hint(self):
        a = harness.Agent(FakeSession())

        async def fail_bash(command, timeout_sec=120):
            return "exit code 2\nls: cannot access '/x': No such file or directory"

        a.bash = fail_bash
        r = asyncio.run(a._run_tool("bash", {"command": "ls /x"}))
        self.assertIn("must be quoted", r)
        # Success output is untouched.
        async def ok_bash(command, timeout_sec=120):
            return "exit code 0\nfile.txt"

        a.bash = ok_bash
        ok = asyncio.run(a._run_tool("bash", {"command": "ls /x"}))
        self.assertNotIn("Hint:", ok)

    def test_nonzero_bash_exit_repeat_guard(self):
        a = harness.Agent(FakeSession())
        calls = []

        async def fail_bash(command, timeout_sec=120):
            calls.append(command)
            return "exit code 2\nls: cannot access '/nope': No such file"

        a.bash = fail_bash
        r1 = asyncio.run(a.run_tool("bash", {"command": "ls /nope"}))
        r2 = asyncio.run(a.run_tool("bash", {"command": "ls /nope"}))
        r3 = asyncio.run(a.run_tool("bash", {"command": "ls /nope"}))
        self.assertTrue(r1.startswith("exit code 2"))
        self.assertTrue(r2.startswith("exit code 2"))
        self.assertTrue(r3.startswith("error: this exact tool call already failed"))
        self.assertEqual(len(calls), 2)

    def test_non_read_only_never_deduped(self):
        a, calls = self._agent()
        asyncio.run(a._run_tool("bash", {"command": "python3 gen.py"}))
        asyncio.run(a._run_tool("bash", {"command": "python3 gen.py"}))
        self.assertEqual(len(calls), 2)

    def test_dedup_flag_off(self):
        a, calls = self._agent()
        with mock.patch.object(harness, "LM_BASH_DEDUP", False):
            asyncio.run(a._run_tool("bash", {"command": "ls /app"}))
            asyncio.run(a._run_tool("bash", {"command": "ls /app"}))
        self.assertEqual(len(calls), 2)


class TestHttpTimeout(unittest.TestCase):
    def test_default_and_override(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LM_HTTP_TIMEOUT_SEC", None)
            self.assertEqual(harness._http_timeout(), 900.0)
        with mock.patch.dict(os.environ, {"LM_HTTP_TIMEOUT_SEC": "240"}):
            self.assertEqual(harness._http_timeout(), 240.0)
        with mock.patch.dict(os.environ, {"LM_HTTP_TIMEOUT_SEC": "bad"}):
            self.assertEqual(harness._http_timeout(), 900.0)


if __name__ == "__main__":
    unittest.main()
