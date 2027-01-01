# Copyright 2026 Google LLC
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
# Modified by the LedgerMesh contributors (2026): added the verify_ledger
# tool, the constraint done-gate, and the ledger instructions in SYSTEM.
# Everything else is the upstream sample harness, unchanged.

"""LedgerMesh harness: custom-openai loop plus deterministic verification.

Base loop (upstream Google `custom-openai` sample, Apache-2.0): connects to
`MODEL_BASE_URL` using `MODEL_API_KEY` and `MODEL_NAME`; the model works in
the task container through four built-in tools (`bash`, `read_file`,
`write_file`, `edit_file`) plus the task's own MCP tools, and finishes when
it provides a complete answer without calling a tool. Calls go to the Chat
Completions API, or to the Responses API for OpenAI's GPT-6 models.

LedgerMesh additions: a fifth tool, `verify_ledger`, runs the identity
graph / constraint register / unit verifier (`ledgermesh` package,
standard library only) over a JSON ledger the model maintains, and a
done-gate that refuses a finish while hard constraints fail or are
unverified (disable with `LEDGERMESH_DONE_GATE=off`).

Optional environment variables: `MAX_OUTPUT_TOKENS` (default `32000`),
`COMPACT_AT_TOKENS` (default `150000`), `REASONING_EFFORT` (default `max`
for Claude, GLM, GPT-6 and DeepSeek-V4, `high` for other models), and
`LEDGERMESH_DONE_GATE` (default `hard`).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
import os
import posixpath
import re
import shlex
import sys
import types
from typing import Any

import openai
import taskbridge
from ledgermesh import verifiers as lm_verifiers

MODEL = os.environ.get("MODEL_NAME", "")
# The model's highest reasoning level: max for Claude, GLM, GPT-6 and
# DeepSeek-V4, high for the others (Gemini refuses max). REASONING_EFFORT
# overrides it.
MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
EFFORT = os.environ.get("REASONING_EFFORT") or (
    "max" if any(m in MODEL.lower() for m in MAX_EFFORT_MODELS) else "high"
)
# OpenAI's GPT-6 models only support function tools combined with
# reasoning_effort on the Responses API. Other models also switch to
# /v1/responses if /v1/chat/completions returns a 400 directing them there.
RESPONSES_MODELS = ("gpt-6",)
RESPONSES_ONLY = re.compile(
    r"/v1/responses|not supported.{0,80} in /v1/chat/completions"
)
# Claude reuses a cached prompt prefix only where a request marks one
# (marked()); other models cache on their own.
CACHE_MARK = "claude" in MODEL.lower()
COMPACT_AT_TOKENS = int(os.environ.get("COMPACT_AT_TOKENS", "150000"))
TOOL_RESULT_CHARS = 30_000
# MCP tools are offered as functions up to this many characters of JSON in all
DIRECT_MCP_CHARS = 40_000
# functions one request may offer (OpenAI's limit), the built-in four included
MAX_TOOLS = 128
# Office/archive deliverables with ZIP container bytes. write_file is text-only;
# allowing it on these names produced literal "PK..." or truncated files that
# no reader can open (measured on the Gemma dev runs).
ZIP_CONTAINER_EXTS = (
    ".zip", ".xlsx", ".docx", ".pptx", ".odt", ".ods", ".odp",
)
KEEP_RECENT_RESULTS = 12
FINISH_MARGIN_SEC = 180
RETRY_WAITS = (5, 15, 30, 60, 120)
# LedgerMesh cost governor (env-tunable; dev runs set tighter values).
# Measured motivation: an uncapped GLM run burned 721k input tokens
# without ever writing the deliverable. Caps bound that failure mode:
# a first deliverable must exist within a few turns, verify_ledger must
# run early, and cumulative input tokens stop the run outright.
LM_MAX_INPUT_TOKENS = int(os.environ.get("LM_MAX_INPUT_TOKENS", "3000000"))
LM_EARLY_WRITE_TURNS = int(os.environ.get("LM_EARLY_WRITE_TURNS", "8"))
LM_STOP_NO_WRITE_TURNS = int(os.environ.get("LM_STOP_NO_WRITE_TURNS", "16"))
LM_VERIFY_BY_TURNS = int(os.environ.get("LM_VERIFY_BY_TURNS", "12"))
LM_APPEND_ONLY_PREFIX = os.environ.get(
    "LM_APPEND_ONLY_PREFIX", "1") not in ("0", "off", "false", "")
# Per-task token budget governor: by this fraction of LM_MAX_INPUT_TOKENS a
# deliverable must exist (force write), and by the verify fraction
# verify_ledger must have run (force verify).
LM_WRITE_BUDGET_FRAC = float(os.environ.get("LM_WRITE_BUDGET_FRAC", "0.60"))
LM_VERIFY_BUDGET_FRAC = float(os.environ.get("LM_VERIFY_BUDGET_FRAC", "0.80"))
# Hard cap grace: if the cap is reached while the forced deliverable or
# verify_ledger is still missing, allow forced turns up to this extra share
# so a run does not die at the cap without a deliverable and a ledger call.
LM_CAP_GRACE_FRAC = float(os.environ.get("LM_CAP_GRACE_FRAC", "0.20"))
# Read-set hash dedup: a read_file whose bytes are unchanged since the last
# read returns a short note instead of resending content already in context.
LM_READ_DEDUP = os.environ.get("LM_READ_DEDUP", "1") not in (
    "0", "off", "false", "")
# Identical read-only bash command dedup: a repeated read-only command (ls,
# cat, head, grep, pdftotext ... - ...) with no intervening write returns a
# short note instead of re-running, because the output is unchanged and
# already in the conversation (measured failure: repeated identical
# pdftotext/ls loops burn the input budget).
LM_BASH_DEDUP = os.environ.get("LM_BASH_DEDUP", "1") not in (
    "0", "off", "false", "")


def _http_timeout() -> float:
  """HTTP timeout in seconds for model calls (env LM_HTTP_TIMEOUT_SEC)."""
  try:
    return float(os.environ.get("LM_HTTP_TIMEOUT_SEC", "900"))
  except ValueError:
    return 900.0
# Phase 4 architecture-layer flags: all default OFF, each A/B measured.
# LM_DIRTY_VERIFY: reuse cached identity-group/register-row results when
#   their inputs did not change (dirty-bit incremental verification).
# LM_MARGIN_REPAIR: append a cheapest-first defect repair plan to the
#   verify_ledger report (advisory only; the done-gate is unchanged).
# LM_PEER_RATING: append a read-only peer rating score + defects to the
#   verify_ledger report (advisory only; never edits files or decides done).
# LM_WORK_IR: pass the payload through the minimal typed WorkIR view
#   before verification (semantics-preserving roundtrip).
LM_DIRTY_VERIFY = os.environ.get("LM_DIRTY_VERIFY", "0") not in (
    "0", "off", "false", "")
LM_MARGIN_REPAIR = os.environ.get("LM_MARGIN_REPAIR", "0") not in (
    "0", "off", "false", "")
LM_PEER_RATING = os.environ.get("LM_PEER_RATING", "0") not in (
    "0", "off", "false", "")
LM_WORK_IR = os.environ.get("LM_WORK_IR", "0") not in (
    "0", "off", "false", "")
# How endpoints word an error saying the conversation no longer fits (xAI's:
# "maximum prompt length is N but the request contains M tokens"). OpenAI's
# error for too many tools ("'tools': array too long") does not match.
CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many"
    r" tokens|prompt is too long|maximum prompt length"
    r"|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
# The context window and the prompt's share of it, as vLLM, OpenAI, Anthropic,
# Gemini and xAI word them in such an error.
WINDOW_RE = re.compile(
    r"maximum context length (?:is |of )?(\d+)"
    r"|context (?:window|length|size)(?: limit)?(?: is| of)? (\d+)"
    r"|tokens? > (\d+) maximum|maximum number of tokens allowed \((\d+)\)"
    r"|maximum prompt length is (\d+)",
    re.I,
)
PROMPT_RE = re.compile(
    r"(\d+) input tokens|(\d+) in the messages|prompt is too long: (\d+)"
    r"|input token count \((\d+)\)|request contains (\d+) tokens",
    re.I,
)
MIN_OUTPUT = 1024  # the fewest output tokens to ask for
# characters an unread tool result keeps, however full the context
UNREAD_KEEP = 600
# tokens left free in the window, since tokenizers count a little differently
CONTEXT_MARGIN = 1024
# How endpoints word an error refusing a parameter or value outright, unlike one
# that names a smaller maximum.
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not"
    r" (allowed|permitted)"
    r"|extra (inputs|fields)|unexpected",
    re.I,
)
# The standard fields of a streamed tool call, of its function, and of a reply's
# delta. Any other field an endpoint sends goes back with the message: Gemini
# refuses a tool call without its thought signature, which comes in the call's
# extra_content.
CALL_FIELDS = {"index", "id", "type", "function"}
FUNCTION_FIELDS = {"name", "arguments"}
DELTA_FIELDS = {
    "role",
    "content",
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "annotations",
    "reasoning_content",
    "reasoning",
}

client = openai.AsyncOpenAI(
    base_url=os.environ.get("MODEL_BASE_URL"),
    api_key=os.environ.get("MODEL_API_KEY") or "none",
    max_retries=0,
    timeout=_http_timeout(),
)

SYSTEM = """You are an expert engineer working on a task in a Linux container. Your tools act inside it: bash (it \
starts in {workdir}), read_file, write_file and edit_file. The container has no internet access.{mcp}

How to work:
- Read the whole task, then look at the files you were given before choosing an approach.
- Work in small, verified steps. Compute numbers with code rather than by hand, and check units.
- When the task says how the result is checked (a time limit, a format, a test), check it that way yourself.
- Write each deliverable exactly where, under the name and in the format the task asks for. Write it early, then \
improve it.
- Produce office and binary formats (docx, xlsx, pdf, ...) with code, such as python3 and the libraries in the \
container, so they are real files of that format.
- Before you finish, open every deliverable again and check that it is complete and readable.
- You have about {minutes} minutes in total; the time left is shown after the results of your tools.

LedgerMesh verification (important): the same quantity must agree everywhere \
it appears -- memo, workbook, drawing, schedule, bill of materials -- after \
unit conversion, and every binding requirement must actually hold. Keep a \
ledger, in prose in your notes and as JSON when you call verify_ledger: one \
mention per occurrence (id, file, locator such as cell/section/line, label, \
value, unit, and a shared entity key for the same quantity), plus one \
constraint per binding requirement (id, kind hard/soft, description, and \
where checkable: entity, op < <= > >= == !=, threshold, threshold_unit).
Call verify_ledger with that JSON before you finish; fix every reported \
identity conflict, dimension/unit error and failing or unverified hard \
constraint, then call it again. Waive a hard constraint only with a reason \
when the task truly supersedes it. Prefer units the task uses; the verifier \
converts (for example kip/ft, kPa, Btu/h, degF) and flags disagreements. \
For workbooks, report computed cells as cells entries (file, sheet, cell, \
kind formula/value/input, text, expect_formula) so hardcoded values in \
formula cells and broken references are flagged; mark sheets complete \
only when you reported every cell on them. Write each deliverable \
early: a first COMPLETE version (skeleton with your best current numbers) \
to its final path within the first few turns, call verify_ledger as soon \
as it exists, then improve in place. Exploration without a written \
deliverable wastes the run and may be stopped at a checkpoint.

When the work is done, answer without calling a tool: a short summary of what you delivered (the path of each file) \
and the key results. That answer is graded together with your files."""

MCP_DIRECT = """

The task also offers its own tools (the functions named <server>__<tool>)."""

MCP_CATALOG = """

The task also offers its own tools, listed below by server. Call mcp_find to see a tool's parameters, then mcp_call \
to run it.
{catalog}"""

SUMMARY_PROMPT = """The conversation is getting long, so the earlier turns will be removed. Write notes that let you \
continue without them: what the task requires, what you found in the files, every file you created or changed (with \
its path and state), the numbers and decisions so far, and what remains to do. Be specific."""


def tool(
    name: str, description: str, required: list[str], **properties: Any
) -> dict[str, Any]:
  """Builds an OpenAI function-tool definition dictionary.

  Args:
    name: Tool function name.
    description: Human-readable tool description.
    required: List of required parameter names.
    **properties: Parameter JSON Schema definitions keyed by parameter name.

  Returns:
    An OpenAI function-tool specification dictionary.
  """
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": properties,
              "required": required,
          },
      },
  }


TOOLS = [
    tool(
        "bash",
        "Run a bash command in the task container and return its exit code and"
        " output. Each call starts a new shell in the working directory: only"
        " files persist between calls.",
        ["command"],
        command={"type": "string"},
        timeout_sec={
            "type": "integer",
            "description": (
                "Stop the command after this many seconds (default 120)."
            ),
        },
    ),
    tool(
        "read_file",
        "Read a text file from the task container.",
        ["path"],
        path={"type": "string"},
    ),
    tool(
        "write_file",
        "Create or overwrite a file in the task container; parent directories"
        " are created.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={
            "type": "boolean",
            "description": (
                "Add to the end of the file instead (write a large file in"
                " parts)."
            ),
        },
    ),
    tool(
        "edit_file",
        "Replace exact text in a file. old_text must occur exactly once unless"
        " replace_all is true.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
    tool(
        "verify_ledger",
        "LedgerMesh check (runs in the harness, not the task container):"
        " verify a JSON ledger {mentions, links, constraints, waivers}."
        " Mentions that share an entity key (or are linked) must agree"
        " after unit conversion; constraints with entity/op/threshold"
        " are evaluated; the done-gate blocks finishing while any hard"
        " constraint fails or is unverified. Optionally include workbook"
        " cells (file/sheet/cell/kind/text/expect_formula) for formula"
        " audit. Call this before finishing and fix what it reports.",
        ["ledger"],
        ledger={"type": "object"},
    ),
]
MCP_TOOLS = [
    tool(
        "mcp_find",
        "Show the description and parameters of the task's own tools that match"
        " a query.",
        ["query"],
        query={
            "type": "string",
            "description": "A tool name, or words describing what you need.",
        },
    ),
    tool(
        "mcp_call",
        "Run one of the task's own tools.",
        ["tool", "arguments"],
        tool={"type": "string", "description": "The tool's name as listed."},
        arguments={"type": "object"},
    ),
]


def shim_messages(
    messages: list[dict[str, Any]]
) -> list[dict[str, Any]]:
  """Flattens a Chat Completions conversation for the tool shim.

  The shim endpoint is a plain text model behind a chat template: OpenAI
  `tool` messages and assistant `tool_calls` are not part of that template
  (measured on v17: empty or prose turns after tool results). Tool results
  become user text and assistant tool calls become the same JSON text the
  shim's parser expects back, so the conversation is system/user/assistant
  text only.

  Args:
    messages: Conversation messages in Chat Completions format.

  Returns:
    A new list with `tool` and `tool_calls` messages flattened.
  """
  out: list[dict[str, Any]] = []
  names: dict[str, str] = {}
  for m in messages:
    role = m.get("role")
    if role == "assistant" and m.get("tool_calls"):
      parts = [str(m.get("content") or "")]
      for c in m["tool_calls"]:
        fn = c.get("function") or {}
        names[c.get("id") or ""] = fn.get("name") or ""
        args = fn.get("arguments")
        try:
          args = json.loads(args) if isinstance(args, str) else args
        except (ValueError, TypeError):
          pass
        parts.append(json.dumps(
            {"tool_call": {"name": fn.get("name"),
                           "arguments": args or {}}},
            ensure_ascii=False))
      out.append({"role": "assistant",
                  "content": "\n".join(p for p in parts if p)})
    elif role == "tool":
      who = names.get(m.get("tool_call_id") or "") or m.get("name") or "tool"
      out.append({"role": "user",
                  "content": f"Tool result ({who}):\n{m.get('content') or ''}"})
    else:
      out.append({"role": role, "content": m.get("content") or ""})
  return out


def clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
  """Truncates `text` in the middle if it exceeds `limit` characters.

  Args:
    text: String to clip.
    limit: Maximum character length before truncation.

  Returns:
    The original string if within `limit`, or a middle-truncated string.
  """
  if len(text) <= limit:
    return text
  head = limit * 2 // 3
  return (
      f"{text[:head]}\n[... {len(text) - limit} characters cut"
      f" ...]\n{text[-(limit - head):]}"
  )


# Command names whose output is safe to reuse when the exact command is
# repeated and nothing was written in between. Deliberately conservative:
# anything that can write/execute/delete (python, xargs, mv, cp, rm, tee,
# redirection) is excluded, and per-command side-effect flags are rejected.
_BASH_READ_ONLY_COMMANDS = frozenset({
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg",
    "find", "sed", "sort", "uniq", "cut", "tr", "stat", "file", "du", "df",
    "pdfinfo", "pdftotext", "tree", "md5sum", "sha256sum", "strings", "diff",
    "comm", "column", "jq", "echo", "pwd", "which", "printf", "basename",
    "dirname", "realpath", "readlink", "test", "expr", "od", "xxd", "hexdump",
    "nl", "rev", "fold", "paste", "join", "expand", "unexpand", "tac",
})
_BASH_SIDE_EFFECT_RE = re.compile(
    r"(>>?|<\(|`|\$\(|\n|;?\s*(?:rm|mv|cp|mkdir|rmdir|touch|chmod|chown|ln|"
    r"tee|truncate|dd|pip|pip3|apt|apt-get|npm|git|python|python3|node|perl|"
    r"ruby|make|gcc|bash|sh)\b|(?:^|\s)-{1,2}(?:in-place|delete|exec|execdir|"
    r"ok)\b)"
)


def _bash_is_read_only(command: str) -> bool:
  """Returns True if `command` looks side-effect free for dedup purposes."""
  if not isinstance(command, str) or not command.strip():
    return False
  if _BASH_SIDE_EFFECT_RE.search(command):
    return False
  try:
    segments = re.split(r"&&|\|\||[;|]", command)
  except re.error:  # pragma: no cover
    return False
  segments = [s.strip() for s in segments]
  if not segments or any(not s for s in segments):
    return False
  for i, seg in enumerate(segments):
    try:
      tokens = shlex.split(seg)
    except ValueError:
      return False
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
      tokens = tokens[1:]
    if not tokens:
      return False
    if i == 0 and tokens[0] == "cd" and len(tokens) == 2:
      if len(segments) == 1:
        return False  # a bare cd changes later relative paths
      continue
    cmd = tokens[0]
    if cmd not in _BASH_READ_ONLY_COMMANDS:
      return False
    if cmd == "sed" and any(
        t == "-i" or t.startswith("-i") or t.startswith("--in-place")
        for t in tokens[1:]
    ):
      return False
    if cmd == "find" and any(
        t in ("-fprint", "-fprint0", "-fprintf", "-fls")
        for t in tokens[1:]
    ):
      return False
    if cmd == "pdftotext":
      # Writes <input>.txt unless the output argument is '-' (stdout).
      if len(tokens) < 2 or tokens[-1] != "-":
        return False
  return True


def salvage_tool_call(text: str) -> tuple[str, str] | None:
  """Salvages a truncated `{"tool_call": {...}}` JSON object.

  Measured on v17: long tool-call JSON (e.g. a verify_ledger ledger) is cut
  at the output-token cap, the shim cannot parse it, and it comes back as
  plain content. Closing the open string/brackets recovers the call.

  Args:
    text: Model content, possibly starting with `{"tool_call"`.

  Returns:
    `(name, arguments_json)` when a tool name can be recovered, else None.
  """
  s = (text or "").lstrip()
  if not s.startswith("{"):
    return None
  candidates = []
  for cut in (len(s),):
    part = s[:cut]
    # progressive fallback: drop a trailing incomplete token after a comma
    for _ in range(6):
      stack: list[str] = []
      in_str = esc = False
      for ch in part:
        if in_str:
          if esc:
            esc = False
          elif ch == "\\":
            esc = True
          elif ch == '"':
            in_str = False
        elif ch == '"':
          in_str = True
        elif ch in "{[":
          stack.append(ch)
        elif ch in "}]":
          if stack:
            stack.pop()
      fixed = part
      if esc:
        fixed = fixed[:-1]
      if in_str:
        fixed += '"'
      fixed += "".join("}" if c == "{" else "]" for c in reversed(stack))
      candidates.append(fixed)
      i = part.rfind(",")
      if i < 0:
        break
      part = part[:i]
  for blob in candidates:
    try:
      # strict=False: the model emits raw control characters (newlines)
      # inside JSON strings, which strict JSON rejects.
      obj = json.loads(blob, strict=False)
    except Exception:
      continue
    tc = obj.get("tool_call") or obj
    if isinstance(tc, dict) and tc.get("name"):
      args = tc.get("arguments")
      if not isinstance(args, str):
        args = json.dumps(args or {}, ensure_ascii=False)
      return str(tc["name"]), args
  return None


def parse_arguments(call: dict[str, Any]) -> dict[str, Any] | str:
  """Parses a tool call's arguments into a dict or returns an error string.

  Rewrites `call["arguments"]` as canonical JSON (`"{}"` when invalid) because
  endpoints reject conversations containing malformed tool-call arguments.

  Args:
    call: Tool-call dictionary with an `arguments` JSON string field.

  Returns:
    The parsed arguments dictionary, or an error string for the model.
  """

  def reject(constant):
    raise ValueError(f"{constant} is not valid JSON")

  try:
    args = json.loads(call["arguments"] or "{}", parse_constant=reject)
    if not isinstance(args, dict):
      raise ValueError("the arguments must be a JSON object")
    call["arguments"] = (
        json.dumps(args, ensure_ascii=False)
        .encode("utf-8", "replace")
        .decode("utf-8")
    )
    return args
  except ValueError as exc:
    call["arguments"] = "{}"
    return (
        f"error: the arguments are not a valid JSON object ({exc}); send the"
        " call again"
    )


def unique_name(name: str, taken: Any) -> str:
  """Truncates `name` to 64 chars and appends `_2`, `_3`, ... if in `taken`.

  Args:
    name: Desired function name.
    taken: Collection or mapping of already-used function names.

  Returns:
    A unique function name of at most 64 characters.
  """
  candidate, n = name[:64], 1
  while candidate in taken:
    n += 1
    candidate = f"{name[:63 - len(str(n))]}_{n}"
  return candidate


def visible(text: str) -> str:
  """Strips `<think>...</think>` reasoning blocks from `text`.

  Args:
    text: Assistant response content string.

  Returns:
    The trimmed response text with inline `<think>` blocks removed.
  """
  return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def extra_fields(part: Any, known: set[str]) -> dict[str, Any]:
  """Extracts non-null extra fields from a streamed SDK object `part`.

  The OpenAI SDK stores undeclared provider fields in `part.model_extra`.

  Args:
    part: Streamed Pydantic model object (delta, tool call, or function).
    known: Set of standard field names to exclude.

  Returns:
    Dictionary of extra fields not in `known` whose values are not `None`.
  """
  fields = getattr(part, "model_extra", None) or {}
  return {k: v for k, v in fields.items() if k not in known and v is not None}


def merged(old: Any, new: Any, key: str = "") -> Any:
  """Merges a single delta's extra field value `new` into `old`.

  Merges dictionaries key-by-key, concatenates lists, and replaces scalars.
  Delegates `thinking_blocks` lists to `thinking_blocks()`.

  Args:
    old: Accumulated field value so far.
    new: Incoming delta field value.
    key: Field name being merged.

  Returns:
    The merged field value.
  """
  if key == "thinking_blocks" and isinstance(new, list):
    return thinking_blocks(old if isinstance(old, list) else [], new)
  if isinstance(old, dict) and isinstance(new, dict):
    return {**old, **{k: merged(old.get(k), v, k) for k, v in new.items()}}
  if isinstance(old, list) and isinstance(new, list):
    return old + new
  return new


def thinking_blocks(
    blocks: list[dict[str, Any]], new: list[Any]
) -> list[dict[str, Any]]:
  """Accumulates streamed Claude `thinking_blocks` deltas.

  Joins consecutive deltas into the current block until a `signature` closes it;
  redacted blocks (containing `data`) arrive whole and are kept separate.

  Args:
    blocks: Existing list of accumulated thinking blocks.
    new: New list of thinking block deltas from the stream chunk.

  Returns:
    Updated list of thinking block dictionaries.
  """
  out = [dict(b) for b in blocks]
  for b in new:
    if not isinstance(b, dict):
      continue
    last = out[-1] if out else None
    if (
        last is None
        or last.get("signature")
        or last.get("data")
        or b.get("data")
        or last.get("type") != b.get("type")
    ):
      out.append(dict(b))
      continue
    last["thinking"] = (last.get("thinking") or "") + (b.get("thinking") or "")
    if b.get("signature"):
      last["signature"] = b["signature"]
  return out


def signed(block: Any) -> bool:
  """Returns whether `block` has a `signature` or redacted `data` field.

  Args:
    block: Candidate thinking block dictionary.

  Returns:
    `True` if Claude will accept `block` in a subsequent turn, else `False`.
  """
  return isinstance(block, dict) and bool(
      block.get("signature") or block.get("data")
  )


def drop_thinking(
    message: dict[str, Any], unless: Any = lambda block: False
) -> dict[str, Any]:
  """Filters `thinking_blocks` in `message`, keeping blocks matching `unless`.

  Args:
    message: Assistant message dictionary to modify in place.
    unless: Predicate `unless(block)` returning `True` for blocks to keep.

  Returns:
    The modified `message` dictionary.
  """
  if isinstance(message.get("thinking_blocks"), list):
    message["thinking_blocks"] = [
        b for b in message["thinking_blocks"] if unless(b)
    ]
  fields = message.get("provider_specific_fields")
  if isinstance(fields, dict) and isinstance(
      fields.get("thinking_blocks"), list
  ):
    message["provider_specific_fields"] = {
        **fields,
        "thinking_blocks": [b for b in fields["thinking_blocks"] if unless(b)],
    }
  return message


def marked(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Returns the messages a Chat Completions call sends.

  For Claude, this is a copy whose system prompt and newest message carry
  `cache_control` (2 of Claude's 4 cache breakpoints), so every turn reads the
  conversation so far from the cache instead of paying for all of it again.
  The stored conversation stays as it is.

  Args:
    messages: The conversation so far.

  Returns:
    `messages` itself for other models, or the marked copy for Claude.
  """
  if not CACHE_MARK:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m, content = out[i], out[i].get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


def response_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Converts Chat Completions messages into Responses API input items.

  Assistant turns produced by the Responses API are replayed using their saved
  output items (including encrypted reasoning). Each function call takes its id
  and name from the turn's stored tool call, and its arguments as
  `parse_arguments` rewrote them.

  Args:
    messages: Conversation messages in Chat Completions format.

  Returns:
    The `input` list for a Responses API call.
  """
  items = []
  for m in messages:
    if m["role"] == "tool":
      items.append({
          "type": "function_call_output",
          "call_id": m["tool_call_id"],
          "output": m["content"],
      })
    elif m["role"] != "assistant":
      items.append({"role": m["role"], "content": m["content"]})
    elif "output_items" in m:
      calls = iter(m.get("tool_calls") or [])
      for item in m["output_items"]:
        call = None
        if item.get("type") == "function_call":
          call = next(calls, None)
        if call:
          item = {
              **item,
              "call_id": call["id"],
              "name": call["function"]["name"],
              "arguments": call["function"]["arguments"],
          }
        items.append(item)
    else:
      if m.get("content"):
        items.append({"role": "assistant", "content": m["content"]})
      items += [
          {
              "type": "function_call",
              "call_id": c["id"],
              "name": c["function"]["name"],
              "arguments": c["function"]["arguments"],
          }
          for c in m.get("tool_calls") or []
      ]
  return items


def chat_usage(usage: Any) -> Any:
  """Returns Responses API `usage` in the shape `record` and `report` read.

  Args:
    usage: A Responses API usage object, or None.

  Returns:
    An object with `prompt_tokens`, `completion_tokens` and
    `prompt_tokens_details.cached_tokens`, as Chat Completions reports them, or
    None.
  """
  if usage is None:
    return None
  details = getattr(usage, "input_tokens_details", None)
  return types.SimpleNamespace(
      prompt_tokens=usage.input_tokens or 0,
      completion_tokens=usage.output_tokens or 0,
      prompt_tokens_details=types.SimpleNamespace(
          cached_tokens=getattr(details, "cached_tokens", 0) or 0
      ),
  )


def completion_usage(usage: Any) -> Any:
  """Normalizes Chat Completions usage, keeping cached prefix tokens.

  The shim path previously hardcoded cached_tokens=0, hiding llama-server's
  prompt-cache reads (measured cache_n=1641 on a repeated prompt). Accepts
  SDK objects or dicts and returns the same shape as `chat_usage`.

  Args:
    usage: Chat Completions usage object/dict, or None.

  Returns:
    SimpleNamespace(prompt_tokens, completion_tokens,
    prompt_tokens_details.cached_tokens), or None.
  """
  if usage is None:
    return None
  if isinstance(usage, dict):
    details = usage.get("prompt_tokens_details") or {}
    cached = (
        details.get("cached_tokens", 0)
        if isinstance(details, dict)
        else getattr(details, "cached_tokens", 0)
    )
    return types.SimpleNamespace(
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
        prompt_tokens_details=types.SimpleNamespace(
            cached_tokens=int(cached or 0)),
    )
  prompt = getattr(usage, "prompt_tokens", None)
  if prompt is None:
    return chat_usage(usage)
  details = getattr(usage, "prompt_tokens_details", None)
  if details is None:
    # Some SDK builds keep undeclared fields in model_extra.
    extra = getattr(usage, "model_extra", None) or {}
    details = (extra.get("prompt_tokens_details")
               if isinstance(extra, dict) else None)
  if isinstance(details, dict):
    cached = details.get("cached_tokens", 0)
  else:
    cached = getattr(details, "cached_tokens", 0) if details is not None else 0
  return types.SimpleNamespace(
      prompt_tokens=int(prompt or 0),
      completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
      prompt_tokens_details=types.SimpleNamespace(
          cached_tokens=int(cached or 0)),
  )


def deterministic_stub(
    messages: list[dict[str, Any]], limit: int = 3200
) -> str:
  """Builds a deterministic, verbatim summary stub for compacted messages.

  No model call: tool names/paths/commands, file sizes, and result lines with
  paths, numbers, errors or decisions are copied verbatim (clipped) so the
  model keeps the facts without resending the whole old context.

  Args:
    messages: Older conversation messages being compacted.
    limit: Maximum stub characters.

  Returns:
    The stub text.
  """
  out = [
      "[LedgerMesh deterministic compaction stub: earlier messages were "
      "removed; the following facts are verbatim]"
  ]
  seen: set[str] = set()

  def add(line: str) -> None:
    line = line.strip()[:240]
    if line and line not in seen and len(out) < 200:
      seen.add(line)
      out.append(line)

  for m in messages:
    role = m.get("role")
    if role == "assistant":
      text = visible(m.get("content") or "")
      if text:
        add("SAID " + text)
      for c in m.get("tool_calls") or []:
        fn = c.get("function") or {}
        name = str(fn.get("name") or "")
        raw = fn.get("arguments")
        try:
          args = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except (ValueError, TypeError):
          args = {}
        bits = []
        if isinstance(args, dict):
          for key in ("path", "command", "append"):
            if key in args and args[key] is not None:
              bits.append(f"{key}={args[key]}")
          if name == "write_file" and isinstance(args.get("content"), str):
            bits.append("bytes=" + str(len(args["content"].encode("utf-8"))))
          if name == "verify_ledger":
            bits.append("ledger=yes")
        add("CALL " + name + (" " + " ".join(bits) if bits else ""))
    elif role == "tool":
      content = str(m.get("content") or "")
      for line in content.splitlines():
        line = line.strip()
        if not line:
          continue
        if re.search(
            r"(/[A-Za-z0-9_.\-/]+|[0-9]+(?:\.[0-9]+)?|error:|"
            r"decision|decided|chosen|result|score|written|bytes)",
            line, re.I,
        ):
          add("RESULT " + line)
    elif role == "user":
      content = str(m.get("content") or "")
      if "deterministic compaction stub" in content:
        continue
      for line in content.splitlines():
        line = line.strip()
        if line and re.search(
            r"(/[A-Za-z0-9_.\-/]+|[0-9]+(?:\.[0-9]+)?)", line
        ):
          add("USER " + line)
  return clip("\n".join(out), limit)


class MCPServer(taskbridge.MCPClient):
  """Client wrapper for a single task MCP server and its discovered tools."""

  def __init__(self, session: taskbridge.Session, spec: dict[str, Any]):
    super().__init__(session, spec["url"], client="custom-harness")
    self.name = spec["name"]
    self.tools: list[dict[str, Any]] = []

  async def start(self) -> None:
    """Initializes the MCP session and fetches the server's tool list."""
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(self, name: str, arguments: dict[str, Any]) -> str:
    """Calls tool `name` on the MCP server and formats the result as text.

    Args:
      name: Unprefixed MCP tool name on this server.
      arguments: Tool input arguments dictionary.

    Returns:
      Formatted text output (prefixed with `error: ` if `isError` is set).
    """
    result = await self.call_tool(name, arguments)
    parts = []
    content = (
        result.get("content") if isinstance(result.get("content"), list) else []
    )
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind == "resource":
        parts.append(json.dumps(item.get("resource"))[:TOOL_RESULT_CHARS])
      elif kind == "resource_link":  # its uri, name and mimeType
        parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'unknown'} content not shown]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class Reply:
  """Accumulates a streamed chat-completion response and its tool calls."""

  def __init__(self):
    self.text, self.reasoning, self.calls, self.usage, self.finish = (
        "",
        "",
        {},
        None,
        None,
    )
    self.extra = {}  # fields beyond DELTA_FIELDS, sent back with the message
    self._by_index, self._by_id, self._last = {}, {}, None

  def add_call(self, part: Any) -> None:
    """Adds one streamed tool-call delta to the accumulated calls.

    Groups deltas by `index`, or by `id` when an endpoint omits or reuses
    `index`. Deltas with neither continue the most recent call unless
    `_another_call` detects a new call boundary. Preserves provider-specific
    extra fields on both the call and its `function`.

    Args:
      part: Streamed tool-call delta object from a completion chunk.
    """
    index, call_id = (
        getattr(part, "index", None),
        getattr(part, "id", None) or "",
    )
    function = getattr(part, "function", None)
    name = (getattr(function, "name", None) or "") if function else ""
    key = self._by_index.get(index) if index is not None else None
    if (
        key is not None
        and call_id
        and self.calls[key]["id"] not in ("", call_id)
    ):
      key = None
    if (
        key is not None
        and not call_id
        and name
        and self._another_call(self.calls[key], name)
    ):
      key = None
    if key is None and call_id:
      key = self._by_id.get(call_id)
    if (
        key is None
        and index is None
        and not call_id
        and self._last is not None
        and not (name and self._another_call(self.calls[self._last], name))
    ):
      key = self._last
    if key is None:
      key = len(self.calls)
      self.calls[key] = {
          "id": "",
          "name": "",
          "arguments": "",
          "extra": {},
          "function_extra": {},
      }
    if index is not None:
      self._by_index[index] = key
    if call_id:
      self._by_id[call_id] = key
    call = self.calls[key]
    call["id"] = call["id"] or call_id
    call["name"] = call["name"] or name
    call["arguments"] += (
        (getattr(function, "arguments", None) or "") if function else ""
    )
    call["extra"] = merged(call["extra"], extra_fields(part, CALL_FIELDS))
    if function:
      call["function_extra"] = merged(
          call["function_extra"], extra_fields(function, FUNCTION_FIELDS)
      )
    self._last = key

  @staticmethod
  def _another_call(call: dict[str, Any], name: str) -> bool:
    """Checks whether a nameless-ID delta for `name` starts a new tool call.

    Returns `True` when `call` already has a function name and either `name`
    differs or `call["arguments"]` is already a complete JSON object.

    Args:
      call: Currently accumulating tool-call dictionary.
      name: Function name on the incoming delta.

    Returns:
      `True` if the delta begins a separate tool call, else `False`.
    """
    if not call["name"]:
      return False
    if name != call["name"]:
      return True
    try:
      return isinstance(json.loads(call["arguments"]), dict)
    except ValueError:
      return False

  def message(self) -> dict[str, Any]:
    """Builds the assistant message dict for the conversation history.

    Preserves provider-specific fields while stripping unsigned thinking blocks
    that Claude would reject.

    Returns:
      The formatted assistant message dictionary.
    """
    message = {**self.extra, "role": "assistant", "content": self.text or None}
    if self.calls:
      message["tool_calls"] = [
          {
              **c["extra"],
              "id": c["id"],
              "type": "function",
              "function": {
                  **c["function_extra"],
                  "name": c["name"],
                  "arguments": c["arguments"],
              },
          }
          for c in self.calls.values()
      ]
    if self.reasoning:
      message["reasoning_content"] = self.reasoning
    return drop_thinking(message, unless=signed)


class OutOfTime(Exception):  # pylint: disable=g-bad-exception-name
  """Raised when retrying a failed model call would exceed the time budget."""


class CutOff(asyncio.TimeoutError):  # pylint: disable=g-bad-exception-name
  """Raised when a streamed reply is cut off by its per-call deadline."""


class StreamBadRequest(openai.OpenAIError):  # pylint: disable=g-bad-exception-name
  """Raised when an SSE stream reports a non-retryable bad request error.

  OpenAI streams report errors via `type` and `code` strings (such as
  `invalid_request_error` or `context_length_exceeded`) instead of an HTTP 400
  status. Treating them as 400-equivalent allows `remedy()` to adjust the
  request rather than retrying it unchanged.
  """


# `type` or `code` values of an in-stream error that mark a bad request
BAD_REQUEST = frozenset({
    "invalid_request_error",
    "context_length_exceeded",
    "invalid_value",
    "invalid_prompt",
})


def stream_error(error: Any) -> openai.OpenAIError:
  """Classifies an in-stream error object as a bad request or a truncated stream.

  Args:
    error: Error object or dict reported inside an SSE stream.

  Returns:
    `StreamBadRequest` if the error type, code, or message indicates an invalid
    request or context overflow; otherwise `StreamCut` so the call is retried.
  """
  def field(name: str) -> Any:
    if isinstance(error, dict):
      return error.get(name)
    return getattr(error, name, None)

  message = str(field("message") or "")
  named = {field("type"), field("code")} & BAD_REQUEST
  if named or CONTEXT_FULL.search(message):
    return StreamBadRequest(message)
  return StreamCut(f"the stream reported an error: {message}")


class StreamCut(openai.OpenAIError):  # pylint: disable=g-bad-exception-name
  """Raised when an SSE stream ends before reporting a finish reason.

  Indicates a dropped connection, proxy timeout, or transient in-stream error.
  The partial response is discarded and the call is retried.
  """


class Agent:
  """Manages the conversation, tool execution, and context compaction loop."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.tools = list(TOOLS)
    self.mcp: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
    self.messages: list[dict[str, Any]] = []
    self.prompt_tokens = 0
    # Each call asks for output_limit(): output_ceiling (MAX_OUTPUT_TOKENS,
    # lowered by shrink_output when the endpoint refuses that many), or less
    # when the context window has less room beside the prompt.
    self.output_ceiling = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
    self.context_window: int | None = None  # learned from a context-full error
    if os.environ.get("MODEL_BASE_URL") and os.environ.get("LM_CONTEXT_WINDOW"):
      # Shim endpoints reject oversize prompts as opaque 502s (no
      # context-full error to learn from), so preset the known window:
      # output_limit/compaction then respect it. Declared path unaffected.
      try:
        self.context_window = int(os.environ["LM_CONTEXT_WINDOW"]) or None
      except ValueError:
        self.context_window = None
    self.max_output = self.output_ceiling  # the limit the last call asked for
    # max_tokens once an endpoint refuses this one
    self.token_limit = "max_completion_tokens"
    # empty once an endpoint refuses it
    self.effort = {"reasoning_effort": EFFORT}
    # whether calls go to the Responses API rather than Chat Completions
    self.responses = MODEL.lower().startswith(RESPONSES_MODELS)
    self.finish_margin = FINISH_MARGIN_SEC
    # LedgerMesh done-gate state: blocker text from the last verify_ledger
    # call ("" when the last report was clean) and the blocker signatures
    # already shown to the model, so each distinct failure warns once.
    self._ledger_blockers = ""
    self._ledger_called = False
    # Cost-governor counters (see _checkpoint/_over_budget).
    self._turns = 0
    self._writes = 0
    self._tok_in = 0
    self._tok_out = 0
    self._tok_cache = 0
    self._nudge_write_done = False
    self._nudge_verify_done = False
    # Read-before-write governor (measured failure: first action was a
    # 12-byte stub write_file to a wrong path, no task file ever read).
    self._read_done = False
    self._read_attempts = 0
    self._json_repairs = 0  # malformed tool_call JSON retries (shim path)
    self._last_key = ""    # last tool call key, for the repeat guard
    self._last_was_error = False
    self._repeat = 0
    self._explore = 0  # successful read_file + bash calls (loop guard)
    # Read set with content hashes (path -> sha256 of last content sent to the
    # model): an unchanged re-read returns a short note instead of resending.
    self._read_hashes: dict[str, str] = {}
    self._read_paths: dict[str, int] = {}  # kept for compatibility/metrics
    # Read-only bash dedup: exact command -> (write epoch, result); the epoch
    # advances on every successful write/edit or non-read-only bash call so a
    # cached output is only reused while nothing could have changed.
    self._bash_done: dict[str, tuple[int, str]] = {}
    self._bash_hits: dict[str, int] = {}
    self._state_epoch = 0
    # Expected deliverable path parsed generically from the instruction
    # (first absolute /output/ path with a document extension), or None.
    instr = getattr(session, "instruction", "") or ""
    hits = re.findall(
        r"(/[A-Za-z0-9_.\-/]+?\.(?:zip|xlsx|docx|pdf|md|csv|dxf))", instr
    )
    hits = [h for h in hits if "/output/" in h]
    self._deliverable_path = hits[0] if hits else None
    self._deliverable_written = False
    # Directory-style deliverable: instructions that say to save files
    # "under `output/`" (rubric tasks) with no single named file.
    self._deliverable_dir = None
    if not self._deliverable_path and re.search(
        r"(?:under|in|into)\s+`output/?`", instr
    ):
      self._deliverable_dir = "output"
    # Project directory named in the instruction ("You are working in
    # `<dir>`"). Measured on dev tasks: workdir can be a parent
    # (/filesystem or /app/files) while the task files and the output/
    # dir live in the nested project directory; relative paths and bash
    # must resolve there, not in the parent.
    m = re.search(r"working in\s+`(/[^`]+)`", instr)
    pdir = m.group(1).rstrip("/") if m else None
    wd = (self.session.workdir or "/").rstrip("/") or "/"
    if pdir and (pdir == wd or pdir.startswith(wd + "/")):
      self._project_dir = pdir
    else:
      self._project_dir = None
    self._gate_warned: list[str] = []
    self._gate_on = os.environ.get("LEDGERMESH_DONE_GATE", "hard") != "off"
    self._force_verify = False
    self._force_write = False
    # Phase 4 (default OFF): dirty-bit verification cache + the set of
    # files written since the last verify_ledger call (dirty mentions are
    # recomputed even if the ledger payload repeats the same text).
    self._verify_cache = (
        lm_verifiers.VerificationCache() if LM_DIRTY_VERIFY else None
    )
    self._changed_files: set[str] = set()

  async def run(self) -> str:
    """Runs the agent tool-calling loop until the task is complete.

    Returns:
      The final summary message produced by the agent.
    """
    mcp = await self.connect_mcp()
    left = self.session.time_left()
    # time kept for the final summary: FINISH_MARGIN_SEC, or a quarter of a
    # short task's time
    self.finish_margin = (
        FINISH_MARGIN_SEC
        if left is None
        else min(FINISH_MARGIN_SEC, max(left, 0) / 4)
    )
    system_text = SYSTEM.format(
        workdir=self.session.workdir,
        mcp=mcp,
        minutes=int(left / 60) if left else "unlimited",
    )
    if os.environ.get("MODEL_BASE_URL"):
      # Shim endpoints time out on long generations: keep every tool call
      # short and build large deliverables in appended parts.
      system_text += (
          "\nKeep each reply and each tool call SHORT (under ~1000 tokens): "
          "write large files in several write_file calls with append=true, "
          "never one huge call. Read the task files before writing anything."
      )
      system_text += (
          "\nNever write .zip, .xlsx, .docx or .pptx deliverables with "
          "write_file: they are ZIP containers, so plain text or literal "
          "PK bytes saved under those names is invalid. Write the loose "
          "files first, then build the archive with a short Python zipfile "
          "script run through bash."
          "\nIf you write a Python script deliverable, run it once with "
          "bash on the task inputs to confirm it executes before finishing."
      )
    self.messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": self.session.instruction},
    ]
    # head: the text of an answer cut off at the output limit
    nudges, head = 0, ""
    while True:
      left = self.session.time_left()
      if left is not None and left < self.finish_margin:
        return await self.finish("Time is almost up.")
      # LedgerMesh cost governor: hard input-token cap, then early-
      # deliverable / early-verify checkpoints (measured failure mode:
      # long exploration with no deliverable written and no verify run).
      if self._over_budget():
        await self.session.log(
            f"ledgermesh: input-token budget {LM_MAX_INPUT_TOKENS}"
            f" exceeded ({self._tok_in}); stopping"
        )
        return await self.finish(
            "Input-token budget reached; stopping to cap cost."
        )
      action = self._checkpoint()
      # Budget governor, write side: at LM_WRITE_BUDGET_FRAC of the input cap
      # a deliverable must exist; all other tools are rejected until one is
      # written. Verify side: at LM_VERIFY_BUDGET_FRAC, or by the verify turn,
      # verify_ledger is the only executable tool until it is called.
      self._refresh_force_flags()
      if action == "stop":
        await self.session.log(
            f"ledgermesh: no deliverable written by turn {self._turns};"
            " stopping to cap cost"
        )
        return await self.finish(
            "No deliverable was written by the checkpoint; stopping"
            " to cap cost."
        )
      if action == "nudge_write":
        self.messages.append({
            "role": "user",
            "content": (
                "LedgerMesh checkpoint: you have not written any"
                " deliverable file yet. Stop exploring and write a"
                " first COMPLETE version of each deliverable to its"
                " final path NOW (a skeleton with your best current"
                " numbers is fine), then call verify_ledger, then keep"
                " improving it in place."
            ),
        })
      elif action == "nudge_verify":
        self.messages.append({
            "role": "user",
            "content": (
                "LedgerMesh checkpoint: a deliverable exists but"
                " verify_ledger has not been called yet. Call it now"
                " with your ledger (mentions for quantities appearing"
                " in multiple files, plus every hard constraint), fix"
                " what it reports, then continue."
            ),
        })
      try:
        reply = await self.complete(head=head)
      except OutOfTime:
        return await self.finish(
            "Time is almost up, and the model is not answering."
        )
      # what it streamed is the answer if the summary call fails too
      except CutOff:
        return await self.finish("Time is almost up.")
      self._turns += 1
      arguments = [parse_arguments(call) for call in reply.calls.values()]
      if reply.text or reply.calls:
        # A turn with neither (its output went to hidden reasoning, or a content
        # filter stopped it) is not sent back: endpoints refuse an assistant
        # message with null content and no tool calls.
        self.messages.append(reply.message())
      text = visible(head + reply.text)
      if not reply.calls and (reply.text or "").lstrip().startswith(
          '{"tool_call"'
      ) and self._json_repairs < 4:
        # Measured on v17: the model starts a write_file tool_call JSON
        # and stops mid-object (e.g. right after "content":"). The shim
        # cannot parse it, so it comes back as stop text. Do not treat
        # that as a final answer: ask for a valid short call again.
        self._json_repairs += 1
        await self.session.log(
            "ledgermesh: malformed tool_call JSON"
            f" ({len(reply.text or '')} chars); asking for retry"
        )
        self.messages.append({
            "role": "user",
            "content": (
                "Your last reply started a tool_call JSON but was not valid"
                " JSON (it ended early or had unescaped characters). Reply"
                " with ONE complete valid JSON object. Keep arguments SHORT:"
                " for write_file use content under ~600 characters, escape"
                " newlines as \\n, and use append=true for further parts;"
                " or use a short bash command."
            ),
        })
        continue
      if text:
        self.session.final_message = text
      if not reply.calls:
        if visible(reply.text) and reply.finish == "length":
          # cut off at the output limit: ask for the rest, and reset the
          # empty-turn count
          nudges, head = 0, head + reply.text
          self.messages.append({
              "role": "user",
              "content": (
                  f"Your reply was cut off at the {self.max_output}-token"
                  " output limit. Continue where it stopped, and put long"
                  " content in files with write_file rather than in a reply."
              ),
          })
          continue
        if visible(reply.text) or nudges >= 2:
          # LedgerMesh done-gate: a clean-looking finish is refused once
          # per distinct blocker set so the model can fix the ledger and
          # its deliverables; the same blockers again let the finish stand
          # (the finish-margin check at the top still bounds the loop).
          artifact = await self._artifact_blockers()
          blockers = self._gate_blockers()
          if artifact:
            blockers = (blockers + "\n" + artifact).strip()
          # Refusals per distinct blocker set: 1 by default (declared
          # path); LM_GATE_REFUSALS raises it for weaker local models
          # that otherwise finish after a single refused attempt.
          try:
            max_refusals = max(1, int(os.environ.get("LM_GATE_REFUSALS", "1")))
          except ValueError:
            max_refusals = 1
          if blockers and self._gate_warned.count(blockers) < max_refusals:
            self._gate_warned.append(blockers)
            nudges = 0
            self.messages.append({
                "role": "user",
                "content": (
                    "LedgerMesh done-gate: not finished yet. The last"
                    " verify_ledger report has problems:\n" + blockers
                    + "\nFix the deliverables and/or the ledger, call"
                    " verify_ledger again, and only then finish."
                ),
            })
            await self.session.log(
                "ledgermesh: done-gate refused finish:"
                f" {blockers[:300]}"
            )
            continue
          await self._log_tokens()
          return text or self.session.final_message
        nudges += 1  # only consecutive empty turns end the run
        self.messages.append({
            "role": "user",
            "content": (
                "Continue the task; when it is done, answer with "
                "your summary of the deliverables."
            ),
        })
        continue
      nudges, head = 0, ""
      for call, args in zip(reply.calls.values(), arguments):
        result = (
            await self.run_tool(call["name"], args)
            if isinstance(args, dict)
            else args
        )
        if reply.finish == "length" and isinstance(args, str):
          result += (
              f" Your reply hit the {self.max_output}-token output limit; write"
              " large files in parts."
          )
        self.messages.append(
            {"role": "tool", "tool_call_id": call["id"], "content": result}
        )
      left = self.session.time_left()
      if left is not None:
        self.messages[-1]["content"] += f"\n[{int(left // 60)} minutes left]"
      if self.prompt_tokens > self.compact_at():
        await self.compact()

  async def finish(self, why: str) -> str:
    """Prompts the model for a final summary without tools when time is up.

    Args:
      why: Reason string prepended to the wrap-up prompt.

    Returns:
      The final summary text, falling back to `self.session.final_message`.
    """
    await self._log_tokens()
    self.messages.append({
        "role": "user",
        "content": (
            f"{why} Stop working now and answer with your final "
            "summary: what you delivered, where, and the key results."
        ),
    })
    left = self.session.time_left()
    # the summary call gets taskbridge.time_share(left, 30) seconds, and at
    # least 5
    reserve = (
        0 if left is None else left - max(5, taskbridge.time_share(left, 30))
    )
    try:
      text = visible(
          (
              await self.complete(tool_choice="none", reserve=reserve, head="")
          ).text
      )
    except (CutOff, openai.OpenAIError, OutOfTime):
      text = ""
    return text or self.session.final_message

  async def connect_mcp(self) -> str:
    """Connects to the task's MCP servers and registers their tools.

    Exposes a small set of MCP tools directly as OpenAI functions; for larger
    tool sets, lists their names in the system prompt and exposes `mcp_find`
    and `mcp_call`.

    Returns:
      The system-prompt section describing the available MCP tools.
    """
    for spec in self.session.mcp_servers:
      server = MCPServer(self.session, spec)
      try:
        await server.start()
      except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
        await self.session.log(f"MCP server {server.name} unavailable: {exc}")
        continue
      for t in server.tools:
        name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{t['name']}")
        self.mcp[unique_name(name, self.mcp)] = (server, t)
      await self.session.log(
          f"MCP server {server.name}: {len(server.tools)} tools"
      )
    if not self.mcp:
      return ""
    functions = [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": (t.get("description") or t["name"])[:1024],
                "parameters": (
                    {
                        k: v
                        for k, v in (t.get("inputSchema") or {}).items()
                        if k != "$schema"
                    }
                    or {"type": "object", "properties": {}}
                ),
            },
        }
        for name, (_, t) in self.mcp.items()
    ]
    if (
        len(json.dumps(functions)) <= DIRECT_MCP_CHARS
        and len(self.tools) + len(functions) <= MAX_TOOLS
    ):
      self.tools += functions
      return MCP_DIRECT
    self.tools += MCP_TOOLS
    servers: dict[str, list[str]] = {}
    for name, (server, _) in self.mcp.items():
      servers.setdefault(server.name, []).append(name)
    return MCP_CATALOG.format(
        catalog="\n".join(
            f"{s}: {', '.join(names)}" for s, names in servers.items()
        )
    )

  def find_mcp(self, query: str) -> str:
    """Finds MCP tools matching `query` and formats their schemas.

    Returns as many matching tool schemas as fit within `TOOL_RESULT_CHARS`
    (always at least one, without truncating any individual schema).

    Args:
      query: Tool name or search keywords.

    Returns:
      Formatted descriptions and JSON parameter schemas of matching tools.
    """
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item):
      name, (_, t) = item
      text = f"{name} {t.get('description') or ''}".lower()
      return (
          (query == name) * 100
          + sum(w in name.lower() for w in words) * 3
          + sum(w in text for w in words)
      )

    best = [
        item
        for item in sorted(self.mcp.items(), key=score, reverse=True)[:8]
        if score(item) > 0
    ]
    if not best:
      return (
          f"no tool matches {query!r}; the names are listed in the system"
          " prompt"
      )
    found = [
        f"{name}: {(t.get('description') or '')[:400]}\nparameters:"
        f" {json.dumps(t.get('inputSchema') or {})}"
        for name, (_, t) in best
    ]
    while len(found) > 1 and len("\n\n".join(found)) > TOOL_RESULT_CHARS:
      found.pop()
    return "\n\n".join(found)

  async def complete(
      self,
      tool_choice: str = "auto",
      reserve: float | None = None,
      head: str | None = None,
  ) -> Reply:
    """Streams one model completion with retries and context-limit recovery.

    Stops streaming `reserve` seconds before the task deadline. Automatically
    adapts token limit parameters, shrinks output ceilings, or compacts the
    conversation when the endpoint reports a context-length error.

    Args:
      tool_choice: OpenAI `tool_choice` value (`"auto"` or `"none"`).
      reserve: Seconds before the task deadline at which to cut off the call.
      head: Prefix text from a prior length-truncated reply, if continuing.

    Returns:
      The completed `Reply` object.

    Raises:
      OutOfTime: If a transient error occurs and there is not enough time left
        to wait and retry.
      CutOff: If the response is still streaming when `reserve` is reached.
      openai.APIError: If a non-retryable API error occurs or retries are
        exhausted.
      StreamCut: If every stream, retries included, ends without a finish
        reason.
    """
    reserve = self.finish_margin if reserve is None else reserve
    waits = iter(RETRY_WAITS)
    inflight_waits = 0  # consecutive 402 in-flight waits (bounded at 3)
    while True:
      try:
        reply = await self.stream(self.messages, tool_choice, reserve, head)
        if reply.finish is None:
          raise StreamCut("the stream ended without a finish reason")
        await self.record(reply)
        return reply
      except openai.APIStatusError as exc:
        if exc.status_code == 402:
          # Two distinct credit failures: an in-flight budget cap (wait
          # for the Retry-After window; shrinking does not help) or an
          # unaffordable max_tokens reservation (shrink and retry).
          wait = self._retry_after(str(exc), exc)
          if wait and inflight_waits < 3:
            inflight_waits += 1
            left = self.session.time_left()
            if left is not None and left - wait < reserve:
              await self.session.log(
                  f"model call failed ({str(exc)[:200]}); no time left"
                  f" to wait {wait}s"
              )
              raise OutOfTime(str(exc)[:300]) from exc
            await self.session.log(
                f"model call hit in-flight credit cap; waiting {wait}s"
            )
            await asyncio.sleep(wait)
            continue
          if self.shrink_for_credits(str(exc)):
            continue
        if exc.status_code == 400 and await self.remedy(str(exc)):
          continue
        if not (exc.status_code in (408, 409, 429) or exc.status_code >= 500):
          raise
        failure = exc
      except StreamBadRequest as exc:
        if await self.remedy(str(exc)):
          continue
        raise
      # a connection error, a timeout, or a stream that errored or ended early
      except (openai.APIError, StreamCut) as exc:
        failure = exc
      wait = next(waits, None)
      if wait is None:
        raise failure
      left = self.session.time_left()
      if left is not None and left - wait < reserve:
        await self.session.log(
            f"model call failed ({str(failure)[:300]}); no time left to wait"
            f" {wait}s"
        )
        raise OutOfTime(str(failure)[:300]) from failure
      await self.session.log(
          f"model call failed ({str(failure)[:300]}); again in {wait}s"
      )
      await asyncio.sleep(wait)

  async def remedy(self, error: str) -> bool:
    """Adjusts request parameters for the next call after a bad request.

    Args:
      error: The error message returned by a 400 response or stream failure.

    Returns:
      True if the request parameters were adjusted and the call can be retried.
    """
    if CONTEXT_FULL.search(error):
      # The conversation does not fit. Try in this order:
      # 1. fewer output tokens, when the error shows that alone makes room
      #    (restored as the prompt shrinks);
      # 2. compact() what the model has already read;
      # 3. fewer output tokens anyway, when the error did not give the
      #    prompt's size;
      # 4. cut_unread(), the tool results the model has not read yet.
      sent, measured = self.max_output, self.learn_context(error)
      if (
          measured
          and self.room() >= MIN_OUTPUT
          and self.output_limit() < sent
      ):
        return True
      return bool(
          await self.compact(force=True)
          or (not measured and self.output_limit() < sent)
          or self.cut_unread()
      )
    return (
        self.use_responses(error)
        or self.use_max_tokens(error)
        or self.drop_effort(error)
        or self.shrink_output(error)
    )

  @staticmethod
  def _retry_after(error: str, exc: BaseException | None = None) -> int:
    """Extracts a Retry-After wait (seconds) from a 402 error, or 0.

    Checks the HTTP response headers first (OpenAI SDK errors carry the
    httpx response), then the error text (some gateways embed
    `Retry-After: 120` in the error metadata). Capped at 300 seconds.
    """
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers:
      try:
        value = headers.get("retry-after") or headers.get("Retry-After")
      except AttributeError:
        value = None
      if value:
        try:
          return min(300, max(0, int(value)))
        except (TypeError, ValueError):
          pass
    m = re.search(r"Retry-After['\"]?\s*[:=]\s*'?(\d+)", error or "")
    if m:
      return min(300, int(m.group(1)))
    return 0

  def shrink_for_credits(self, error: str) -> bool:
    """Lowers `output_ceiling` after a 402 (insufficient credits).

    Some gateways (e.g. OpenRouter) reject a request whose requested
    max_tokens the remaining balance cannot afford, naming the affordable
    count ("can only afford 714"). Halving (or using half the affordable
    count, leaving headroom for prompt tokens) lets the call retry at a
    size the balance accepts instead of failing the task.

    Args:
      error: The 402 error message string.

    Returns:
      `True` if `output_ceiling` was reduced, else `False`.
    """
    afford = re.search(r"afford (\d+)", error)
    if afford:
      new = max(128, int(afford.group(1)) // 2)
    else:
      new = self.output_ceiling // 2
    if new < 128 or new >= self.output_ceiling:
      return False
    self.output_ceiling = new
    return True

  def use_responses(self, error: str) -> bool:
    """Switches to the Responses API if a Chat Completions 400 points there.

    Args:
      error: Error message string from a 400 `APIStatusError`.

    Returns:
      `True` if calls now go to the Responses API.
    """
    if self.responses or not RESPONSES_ONLY.search(error):
      return False
    self.responses = True
    return True

  def use_max_tokens(self, error: str) -> bool:
    """Switches to `max_tokens` if `error` rejects `max_completion_tokens`.

    Args:
      error: Error message string from a 400 `APIStatusError`.

    Returns:
      `True` if the token limit parameter was switched to `max_tokens`.
    """
    if (
        self.token_limit != "max_completion_tokens"
        or "max_completion_tokens" not in error
        or not UNSUPPORTED.search(error)
    ):
      return False
    self.token_limit = "max_tokens"
    return True

  def drop_effort(self, error: str) -> bool:
    """Stops sending `reasoning_effort` once an endpoint refuses it.

    A model without reasoning, or a server that does not know the parameter,
    answers `400` naming it (`reasoning.effort` on the Responses API).

    Args:
      error: Error message string from a 400 `APIStatusError`.

    Returns:
      `True` if `reasoning_effort` was being sent and is now dropped.
    """
    if not self.effort or not re.search(r"reasoning[._]effort", error):
      return False
    self.effort = {}
    return True

  def shrink_output(self, error: str) -> bool:
    """Lowers `output_ceiling` when `error` indicates a smaller output limit.

    Args:
      error: Error message string from a 400 `APIStatusError`.

    Returns:
      `True` if `output_ceiling` was reduced, else `False`.
    """
    if UNSUPPORTED.search(error):
      return False
    limit = re.search(r"(\d+)\s*\(exclusive\)", error)
    stated = re.search(
        r"at most (\d+)|(\d+), which is the maximum|maximum (?:allowed"
        r" )?(?:number of )?(?:output|"
        r"completion) tokens (?:is |of )?(\d+)",
        error,
        re.I,
    )
    if limit:
      new = int(limit.group(1)) - 1
    elif stated:
      new = int(next(g for g in stated.groups() if g))
    elif re.search(
        r"max_?(completion_)?tokens|maxOutputTokens|output tokens", error, re.I
    ):
      new = self.max_output // 2
    else:
      return False
    if new >= self.max_output or new < MIN_OUTPUT:
      return False
    self.output_ceiling = new
    return True

  def learn_context(self, error: str) -> bool:
    """Extracts context window and prompt token counts from `error`.

    Args:
      error: Error message string from a context-length `APIStatusError`.

    Returns:
      `True` if both `context_window` and `prompt_tokens` are now known.
    """
    window, prompt = WINDOW_RE.search(error), PROMPT_RE.search(error)
    if window:
      self.context_window = int(next(g for g in window.groups() if g))
    if prompt:
      self.prompt_tokens = int(next(g for g in prompt.groups() if g))
    return bool(prompt and self.context_window)

  def room(self) -> int | None:
    """Returns remaining output token capacity in the known context window.

    Returns:
      Available tokens beside the prompt, or `None` if the window size is
      unknown.
    """
    return (
        self.context_window - self.prompt_tokens - CONTEXT_MARGIN
        if self.context_window
        else None
    )

  def output_limit(self) -> int:
    """Computes the max output tokens to request on the next completion call.

    Returns:
      `output_ceiling`, clamped down to `room()` when known (never below
      `MIN_OUTPUT`).
    """
    room = self.room()
    return (
        self.output_ceiling
        if room is None
        else max(MIN_OUTPUT, min(self.output_ceiling, room))
    )

  def compact_at(self) -> int:
    """Returns the prompt token threshold at which to trigger compaction.

    Returns:
      `COMPACT_AT_TOKENS`, or a lower threshold when the known context window
      requires more room for output.
    """
    if not self.context_window:
      return COMPACT_AT_TOKENS
    room = min(self.output_ceiling, self.context_window // 2)
    return max(
        self.context_window // 4,
        min(COMPACT_AT_TOKENS, self.context_window - room - CONTEXT_MARGIN),
    )

  def estimate_prompt_tokens(self) -> int:
    """Estimates prompt token count at four JSON characters per token.

    Skips `output_items`, which repeat a Responses API turn's text and calls
    plus encrypted reasoning whose length does not track its token count.

    Returns:
      Estimated number of tokens in `self.messages`.
    """
    return self._estimate_messages(self.messages)

  @staticmethod
  def _estimate_messages(messages: list[dict[str, Any]]) -> int:
    """Estimates tokens for an arbitrary message list (4 JSON chars/token)."""
    return (
        sum(
            len(json.dumps({k: v for k, v in m.items() if k != "output_items"}))
            for m in messages
        )
        // 4
    )

  async def _read_nonstream(
      self, reply: Reply, messages: list[dict[str, Any]], tool_choice: str
  ) -> None:
    """Reads one non-streaming chat completion into `reply`.

    Used for shim-based openai-compatible endpoints that only implement
    non-streaming chat completions (our tool shim).

    Args:
      reply: The `Reply` to populate.
      messages: Conversation messages in Chat Completions format.
      tool_choice: OpenAI `tool_choice` value.
    """
    # Cap per-call output for shim endpoints: long generations exceed the
    # Cloudflare tunnel origin timeout (502 on turn 2 of the measured
    # smoke). Short tool arguments per turn; append large files in parts.
    cap = int(os.environ.get("LM_MAX_OUTPUT_TOKENS", "512"))
    # Trailing JSON-only reminder (measured on v16: with the full system
    # prompt the model answers in prose and never emits a shim tool call;
    # a final user reminder flips it to a tool_call in ~1.5 s).
    send_messages = shim_messages(list(messages))
    # Keep the tool schema constant every turn: the shim injects it into the
    # system message, so filtering the tool list rewrites the prompt prefix
    # and invalidates llama-server's KV prefix cache. The forced-verify
    # checkpoint is enforced by run_tool() rejection + the reminder below.
    tools_sent = self.tools
    if tool_choice == "auto" and self.tools:
      # State-aware next action (measured on v17: a fixed "read task.md"
      # reminder made the model loop re-reading the same file, writes=0).
      zip_dest = bool(
          self._deliverable_path
          and self._deliverable_path.lower().endswith(ZIP_CONTAINER_EXTS)
      )
      if self._force_write:
        dest = self._deliverable_path or (
            f"{self._deliverable_dir}/<your deliverable file>.md"
            if self._deliverable_dir else "the deliverable path named in the task"
        )
        if zip_dest:
          nxt = (
              "BUDGET CHECKPOINT: 60% of the input budget is spent and no "
              f"deliverable has been written. {dest} is a ZIP container: "
              "do NOT call write_file on it. Next action MUST be bash "
              "running a short python3 script that writes your deliverable "
              f"files under its output folder and zips them into {dest} "
              "with zipfile (check with python3 -m zipfile -l). Do NOT "
              "read, list or verify before creating it."
          )
        else:
          nxt = (
              "BUDGET CHECKPOINT: 60% of the input budget is spent and no "
              "deliverable has been written. Next action MUST be write_file "
              f"creating {dest} with your best current complete content "
              "(skeleton is fine; append=true for later parts). Do NOT read, "
              "list, bash or verify before writing."
          )
      elif self._force_verify:
        nxt = (
            "BUDGET CHECKPOINT: the ledger checkpoint is due (80% budget or "
            "verify turn). Next action MUST be verify_ledger, the only tool "
            "available now. Call it with your ledger: mentions for every "
            "quantity that appears in more than one file (id, file, locator, "
            "label, value, unit, entity) plus every hard constraint. "
            "Keep it short enough to fit in one reply."
        )
      elif not self._read_done and self._read_attempts >= 1:
        nxt = (
            "Previous read_file attempts failed (wrong path). Locate "
            "the files first: bash ls of the workdir and its "
            "subdirectories (or find), then read_file with the exact "
            "absolute path listed. Do not guess relative paths."
        )
      elif not self._read_done:
        # Measured: offering read_file first makes weak models hallucinate
        # filenames (repeated wrong-path errors). Force a listing first;
        # the model then reads paths it has actually seen.
        nxt = (
            "Your first action MUST be a bash tool call: ls "
            f"{self._project_dir or self.session.workdir} (and ls -R if "
            "needed to see subdirectories). Do NOT guess any filename "
            "before listing."
        )
      elif self._writes == 0 and self._explore >= 3:
        dest = self._deliverable_path or "the deliverable path named in the task"
        if zip_dest:
          nxt = (
              "STOP exploring: you have already made several read/bash "
              f"calls and written nothing. {dest} is a ZIP container: "
              "do NOT call write_file on it. Next action MUST be bash "
              "running a short python3 script that writes the deliverable "
              "files into its output folder and zips them into that exact "
              "path with zipfile. Do not read or list anything first."
          )
        else:
          nxt = (
              "STOP exploring: you have already made several read/bash "
              "calls and written nothing. Next action MUST be write_file "
              f"creating a first skeleton deliverable at {dest} (best "
              "current content, even if rough; append=true for later "
              "parts). Do not read or list anything first."
          )
      elif self._writes == 0:
        nxt = (
            "You have read task files. Do NOT read the same file again. "
            "Next action must move forward: bash ls/find the document "
            "tree, read the governing document it names, or write_file "
            "a first skeleton deliverable at its final path."
        )
      elif self._deliverable_path and not self._deliverable_written:
        if zip_dest:
          nxt = (
              f"The required deliverable is {self._deliverable_path}, a "
              "ZIP container. write_file on it is rejected. Next action "
              "MUST be bash running a short python3 zipfile script that "
              "writes the loose deliverable files and builds that exact "
              "archive from them (check it with python3 -m zipfile -l). "
              f"Relative paths resolve in {self._project_dir or self.session.workdir}."
          )
        else:
          nxt = (
              f"The required deliverable is {self._deliverable_path}. "
              "Next action MUST create that exact file: write_file to that "
              "path (append=true for later parts) or bash (e.g. python3 "
              "zipfile) to build it from your files. Relative paths resolve "
              f"in {self._project_dir or self.session.workdir}."
          )
      elif self._deliverable_dir and self._writes == 0:
        nxt = (
            f"Write your answer file(s) under {self._deliverable_dir}/ "
            f"(relative to {self._project_dir or self.session.workdir}) "
            "with write_file, e.g. a complete markdown memo, then call "
            "verify_ledger."
        )
      elif not self._ledger_called:
        nxt = (
            "A deliverable draft exists. Next action: call "
            "verify_ledger with your ledger, or keep improving the "
            "deliverable with bash/write_file tool calls."
        )
      else:
        nxt = (
            "Next action must be a new tool call that makes progress "
            "(bash, read_file on a not-yet-read document, write_file, "
            "edit_file, or verify_ledger). Do not repeat a tool call "
            "with the same arguments you already made."
        )
      zip_rule = (
          " Never call write_file on a .zip/.xlsx/.docx/.pptx path: use "
          "bash with a short python3 zipfile script instead."
          if zip_dest else ""
      )
      reminder = (
          "IMPORTANT: Your reply MUST be exactly one JSON object and "
          "nothing else: "
          '{"tool_call":{"name":"<tool_name>","arguments":{...}}}. '
          "No prose, no markdown, no code fences. Keep arguments SHORT: "
          "for write_file at most ~600 characters of content per call, "
          "append=true for the rest. " + nxt + zip_rule
          + " Do not explain your plan."
      )
      if send_messages and send_messages[-1].get("role") == "user":
        # Never emit two consecutive user turns (measured: after a gate
        # refusal/nudge the model answers an appended second user message
        # with an empty stop turn). Merge into the existing user turn.
        last = dict(send_messages[-1])
        last["content"] = (last.get("content") or "") + "\n\n" + reminder
        send_messages[-1] = last
      else:
        send_messages.append({"role": "user", "content": reminder})
    # Stop at chat-template tokens: measured probes show this model family
    # echoes <|im_end|>/<|im_start|> and keeps generating fake turns instead
    # of emitting EOS, so generation otherwise runs to the cap (~50 s/call,
    # crossing the tunnel origin timeout on longer prompts -> 502).
    temp = float(os.environ.get("LM_TEMPERATURE", "0.2"))
    for attempt in range(2):
      completion = await client.chat.completions.create(
          model=MODEL,
          messages=marked(send_messages),
          tools=tools_sent,
          tool_choice=tool_choice,
          stop=["<|im_end|>", "<|im_start|>", "<|end_of_turn|>", "<end_of_turn>"],
          # Low temperature for strict JSON tool calls on the shim path
          # (llama-server default sampling is much hotter).
          temperature=temp if attempt == 0 else 0.0,
          **self.effort,
          **{self.token_limit: min(self.max_output, cap) if cap > 0 else self.max_output},
      )
      choices = completion.choices or []
      raw_msg = (getattr(choices[0], "message", None) or {}) if choices else {}
      content = raw_msg.get("content") if isinstance(raw_msg, dict) else getattr(raw_msg, "content", None)
      tool_calls = raw_msg.get("tool_calls") if isinstance(raw_msg, dict) else getattr(raw_msg, "tool_calls", None)
      if content or tool_calls:
        break
      # Measured on v17: the model sometimes answers with an empty stop
      # turn. Retry once at temperature 0 before giving the turn up.
      await self.session.log(
          "ledgermesh: empty shim reply; retrying once at temperature 0"
      )
      send_messages = send_messages + [{
          "role": "user",
          "content": "Your last reply was empty. Reply now with exactly one "
                     "JSON tool_call object, nothing else.",
      }]
    usage = completion_usage(completion.usage)
    if usage is not None:
      cached = getattr(
          getattr(usage, "prompt_tokens_details", None),
          "cached_tokens", 0,
      ) or 0
      await self.session.log(
          "ledgermesh: shim usage prompt="
          f"{usage.prompt_tokens} completion="
          f"{usage.completion_tokens} cached={cached}"
          f" msgs={len(send_messages)} finish="
          f"{(getattr(choices[0], 'finish_reason', None) if choices else None)}"
      )
    # SDK returns ChatCompletionMessage objects (attributes, not dicts);
    # Reply.add_call expects attribute-style parts, so keep objects as-is.
    if content:
      reply.text = content
    for c in tool_calls or []:
      if isinstance(c, dict):
        c = types.SimpleNamespace(
            index=None,
            id=c.get("id") or "",
            type=c.get("type"),
            function=types.SimpleNamespace(
                name=(c.get("function") or {}).get("name") or "",
                arguments=(c.get("function") or {}).get("arguments") or "",
            ),
        )
      reply.add_call(c)
    if not reply.calls and (content or "").lstrip().startswith(
        '{"tool_call"'
    ):
      # Measured: tool-call JSON cut at the output cap comes back as text.
      salvaged = salvage_tool_call(content)
      if salvaged:
        name, args = salvaged
        reply.add_call(types.SimpleNamespace(
            index=None,
            id="",
            type="function",
            function=types.SimpleNamespace(name=name, arguments=args),
        ))
        await self.session.log(
            f"ledgermesh: salvaged truncated tool_call {name}"
            f" ({len(content)} chars)"
        )
    finish = (getattr(choices[0], "finish_reason", None) if choices else None)
    reply.finish = (
        "tool_calls" if reply.calls
        else (finish or "stop")
    )
    if usage is not None:
      reply.usage = usage
    else:
      reply.usage = completion_usage(usage)
    for n, call in reply.calls.items():
      call["id"] = call["id"] or f"call_{n}_{len(self.messages)}"
      call["name"] = call["name"].split("<|")[0].strip()
    if not reply.calls:
      # Diagnose weak-model give-up turns: record what came back when the
      # shim returned no tool call (empty vs prose vs truncated JSON).
      await self.session.log(
          f"ledgermesh: shim no-tool-call finish={reply.finish}"
          f" text={ (reply.text or '')[:200]!r}"
      )

  async def stream(
      self,
      messages: list[dict[str, Any]],
      tool_choice: str,
      reserve: float,
      head: str | None = None,
  ) -> Reply:
    """Streams a single chat completion call up to `reserve` seconds before end.

    If `head` is provided and the stream is cut off or cancelled, updates
    `self.session.final_message` with `visible(head + reply.text)`.

    Args:
      messages: Conversation message list to send.
      tool_choice: OpenAI `tool_choice` setting (`"auto"` or `"none"`).
      reserve: Seconds to hold back before the session deadline.
      head: Prefix text from an earlier truncated response, or `None`.

    Returns:
      The accumulated `Reply` instance.

    Raises:
      CutOff: If the stream times out at `left - reserve`.
      asyncio.CancelledError: If the task is cancelled during streaming.
    """
    left = self.session.time_left()
    self.max_output = self.output_limit()
    reply = Reply()

    async def read():
      if self.responses:
        await self.respond(reply, messages, tool_choice)
        return
      if os.environ.get("MODEL_BASE_URL"):
        # Non-streaming path for shim-based openai-compatible endpoints
        # (our tool shim only implements non-streaming chat completions).
        await self._read_nonstream(reply, messages, tool_choice)
        return
      stream = await client.chat.completions.create(
          model=MODEL,
          messages=marked(messages),
          tools=self.tools,
          tool_choice=tool_choice,
          stream=True,
          stream_options={"include_usage": True},
          **self.effort,
          **{self.token_limit: self.max_output},
      )
      async for chunk in stream:
        reply.usage = chunk.usage or reply.usage
        if not chunk.choices:
          continue
        delta = chunk.choices[0].delta
        reply.finish = chunk.choices[0].finish_reason or reply.finish
        reply.text += delta.content or ""
        reply.reasoning += (
            getattr(delta, "reasoning_content", None)
            or getattr(delta, "reasoning", None)
            or ""
        )
        reply.extra = merged(reply.extra, extra_fields(delta, DELTA_FIELDS))
        for part in delta.tool_calls or []:
          reply.add_call(part)

    try:
      await asyncio.wait_for(read(), None if left is None else left - reserve)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
      if head is not None:
        self.session.final_message = (
            visible(head + reply.text) or self.session.final_message
        )
      if isinstance(exc, asyncio.CancelledError):
        raise
      raise CutOff() from None
    except openai.APIError as exc:
      # the SDK raises an error sent inside a chat stream as an APIError
      said = {
          "message": getattr(exc, "message", None) or str(exc),
          "type": getattr(exc, "type", None),
          "code": getattr(exc, "code", None),
      }
      if isinstance(exc, openai.APIStatusError) or isinstance(
          stream_error(said), StreamCut
      ):
        raise
      raise StreamBadRequest(said["message"]) from exc
    for n, call in reply.calls.items():
      call["id"] = call["id"] or f"call_{n}_{len(self.messages)}"
      # some open models leak chat-template tokens into it
      call["name"] = call["name"].split("<|")[0].strip()
    return reply

  async def respond(
      self, reply: Reply, messages: list[dict[str, Any]], tool_choice: str
  ) -> None:
    """Streams a single Responses API call into `reply`.

    Keeps the conversation in Chat Completions format and converts it on each
    call via `response_input`. Because `store=False`, each response's output
    items (including encrypted reasoning) are saved and echoed back on
    subsequent turns. If the stream ends before `response.completed` or
    `response.incomplete`, `reply.finish` remains `None` so the call is retried.

    Args:
      reply: The `Reply` to populate as events arrive.
      messages: Conversation message list to send.
      tool_choice: `"auto"` or `"none"`.

    Raises:
      StreamCut: If the stream reports a transient error.
      StreamBadRequest: If the stream reports a non-retryable bad request.
    """
    effort = self.effort.get("reasoning_effort")
    stream = await client.responses.create(
        model=MODEL,
        input=response_input(messages),
        tools=[
            {"type": "function", **t["function"], "strict": False}
            for t in self.tools
        ],
        tool_choice=tool_choice,
        stream=True,
        store=False,
        include=["reasoning.encrypted_content"],
        max_output_tokens=self.max_output,
        **({"reasoning": {"effort": effort}} if effort else {}),
    )
    async for event in stream:
      kind = getattr(event, "type", "")
      if kind == "response.output_text.delta":
        reply.text += event.delta or ""
      elif kind in ("error", "response.failed"):
        raise stream_error(
            getattr(getattr(event, "response", None), "error", None) or event
        )
      elif kind in ("response.completed", "response.incomplete"):
        done = event.response
        items = [i.model_dump(exclude_none=True) for i in done.output or []]
        reply.extra = {"output_items": items}
        reply.text = "".join(
            part.get("text", "")
            for item in items
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        for item in items:
          if item.get("type") == "function_call":
            reply.calls[len(reply.calls)] = {
                "id": item.get("call_id") or "",
                "name": item.get("name") or "",
                "arguments": item.get("arguments") or "",
                "extra": {},
                "function_extra": {},
            }
        reply.usage = chat_usage(done.usage)
        reason = getattr(done.incomplete_details, "reason", None)
        if kind == "response.completed":
          reply.finish = "tool_calls" if reply.calls else "stop"
        else:
          reply.finish = reason if reason == "content_filter" else "length"

  async def record(self, reply: Reply) -> None:
    """Updates `prompt_tokens` from `reply` and reports token usage.

    Args:
      reply: Completed `Reply` from `stream()`.
    """
    if reply.usage is None:
      self.prompt_tokens = self.estimate_prompt_tokens()
      return
    self.prompt_tokens = reply.usage.prompt_tokens or 0
    cached = (
        getattr(
            getattr(reply.usage, "prompt_tokens_details", None),
            "cached_tokens",
            0,
        )
        or 0
    )
    self._add_usage(
        self.prompt_tokens, reply.usage.completion_tokens or 0, cached
    )
    await self.report(reply)

  async def report(self, reply: Reply) -> None:
    """Reports token usage from `reply` to the evaluator session if present.

    Args:
      reply: Completed `Reply` whose `usage` should be reported.
    """
    usage = reply.usage
    if usage is None:
      return
    cached = (
        getattr(
            getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
        )
        or 0
    )
    await self.session.usage(
        MODEL, usage.prompt_tokens or 0, usage.completion_tokens or 0, cached
    )

  def _add_usage(self, prompt: int, completion: int, cached: int) -> None:
    """Accumulates cumulative token usage for the cost governor.

    Args:
      prompt: Prompt tokens for one call.
      completion: Completion tokens for one call.
      cached: Cache-read prompt tokens within `prompt`.
    """
    self._tok_in += int(prompt or 0)
    self._tok_out += int(completion or 0)
    self._tok_cache += int(cached or 0)

  def _refresh_force_flags(self) -> None:
    """Sets the budget-governor forced-tool flags for the next turn.

    Write side: with no write yet, once LM_WRITE_BUDGET_FRAC of the input
    cap is spent, only write_file/edit_file execute. Verify side: with a
    write done but no verify_ledger call, once LM_VERIFY_BUDGET_FRAC is
    spent or the verify turn arrives, only verify_ledger executes.
    """
    frac = self._budget_frac()
    self._force_write = (
        self._writes == 0 and frac >= LM_WRITE_BUDGET_FRAC
    )
    self._force_verify = (
        self._gate_on
        and self._writes > 0
        and not self._ledger_called
        and (
            self._turns >= LM_VERIFY_BY_TURNS
            or frac >= LM_VERIFY_BUDGET_FRAC
        )
    )

  def _budget_frac(self) -> float:
    """Returns cumulative input tokens as a fraction of the run cap (0..)."""
    if LM_MAX_INPUT_TOKENS <= 0:
      return 0.0
    return self._tok_in / float(LM_MAX_INPUT_TOKENS)

  def _missing_gate_work(self) -> bool:
    """True while the forced deliverable or verify_ledger is still missing."""
    no_write = self._writes == 0
    no_deliverable = bool(
        self._deliverable_path and not self._deliverable_written
    )
    no_ledger = bool(self._gate_on and not self._ledger_called)
    return no_write or no_deliverable or no_ledger

  def _over_budget(self) -> bool:
    """Returns True when cumulative input tokens exceed the run cap.

    If the cap is reached while the forced deliverable or verify_ledger is
    still missing, a bounded grace window keeps the governor running until
    those exist (measured Phase 2 requirement: no cap death without a
    written deliverable and one verify_ledger call).
    """
    if LM_MAX_INPUT_TOKENS <= 0 or self._tok_in <= LM_MAX_INPUT_TOKENS:
      return False
    if self._missing_gate_work():
      grace = LM_MAX_INPUT_TOKENS * (1.0 + LM_CAP_GRACE_FRAC)
      self._force_write = self._writes == 0
      return self._tok_in > grace
    return True

  def _checkpoint(self) -> str:
    """Returns the cost-governor action due at this turn, or "".

    Actions: "stop" (no deliverable written by the hard turn limit),
    "nudge_write" (no write yet past the early-write turn or the write
    budget fraction, once), "nudge_verify" (deliverable exists but
    verify_ledger has not run by the verify turn or verify budget fraction,
    once). Writes count successful write_file / edit_file calls only (bash
    redirections are not detectable here).
    """
    frac = self._budget_frac()
    if self._writes == 0:
      if self._turns >= LM_STOP_NO_WRITE_TURNS:
        return "stop"
      if (
          self._turns >= LM_EARLY_WRITE_TURNS
          or frac >= LM_WRITE_BUDGET_FRAC
      ) and not self._nudge_write_done:
        self._nudge_write_done = True
        return "nudge_write"
      return ""
    if (
        not self._ledger_called
        and (
            self._turns >= LM_VERIFY_BY_TURNS
            or frac >= LM_VERIFY_BUDGET_FRAC
        )
        and not self._nudge_verify_done
    ):
      self._nudge_verify_done = True
      return "nudge_verify"
    return ""

  async def _log_tokens(self) -> None:
    """Logs cumulative per-run token cost counters to the session."""
    await self.session.log(
        "ledgermesh tokens:"
        f" input={self._tok_in} output={self._tok_out}"
        f" cache_read={self._tok_cache}"
        f" fresh={max(0, self._tok_in - self._tok_cache)} turns={self._turns}"
        f" writes={self._writes}"
    )

  async def _artifact_blockers(self) -> str:
    """Checks ZIP-container deliverables and auto-packs loose sibling files.

    A .zip/.xlsx/.docx/.pptx deliverable must be a readable archive with at
    least one member. If it is missing or corrupt but the model wrote loose
    files beside it, pack those loose files into the deliverable path (a
    generic container step, not task-specific). Returns blocker text, or ""
    when the artifact is valid or no ZIP-container deliverable was named.
    """
    p = self._deliverable_path
    if not self._gate_on or not p:
      return ""
    if not p.lower().endswith(ZIP_CONTAINER_EXTS):
      return ""

    def valid(data: bytes) -> bool:
      if not data:
        return False
      try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
          return bool(z.namelist())
      except (zipfile.BadZipFile, OSError, ValueError):
        return False

    data = b""
    if self._deliverable_written:
      try:
        data = await self.session.read_file(p)
      except Exception:
        data = b""
    if valid(data):
      return ""
    parent = posixpath.dirname(p)
    script = (
        "import os, sys, zipfile\n"
        "base, out = sys.argv[1], sys.argv[2]\n"
        "files = []\n"
        "for root, dirs, names in os.walk(base):\n"
        "    for n in names:\n"
        "        fp = os.path.join(root, n)\n"
        "        if os.path.abspath(fp) == os.path.abspath(out):\n"
        "            continue\n"
        "        if n.lower().endswith(('.zip', '.xlsx', '.docx', '.pptx')):\n"
        "            continue\n"
        "        files.append(fp)\n"
        "if not files:\n"
        "    print('no loose files')\n"
        "    sys.exit(3)\n"
        "with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:\n"
        "    for fp in files:\n"
        "        z.write(fp, os.path.relpath(fp, base))\n"
        "print('packed', len(files), 'files', os.path.getsize(out), 'bytes')\n"
    )
    command = (
        "python3 - " + shlex.quote(parent) + " " + shlex.quote(p)
        + " <<'PY'\n" + script + "PY"
    )
    try:
      res = await self.session.exec(command, 60)
      if res.get("exit_code") == 0 and "packed" in (res.get("output") or ""):
        data = await self.session.read_file(p)
        if valid(data):
          self._deliverable_written = True
          self._writes += 1
          self._state_epoch += 1
          await self.session.log(
              "ledgermesh: auto-packed loose files into " + p)
          return ""
    except Exception:
      pass
    return (
        "LedgerMesh: the deliverable " + p + " is not a readable ZIP "
        "archive (" + str(len(data)) + " bytes). Plain text, literal PK "
        "bytes or a truncated file under that name is invalid. Write the "
        "loose files, then build the archive with bash and python3 "
        "zipfile; check it with python3 -m zipfile -l."
    )

  def _gate_blockers(self) -> str:
    """Returns the done-gate blocker text from the last ledger report.

    Returns:
      The combined findings/blockers text, or "" when the gate is off or
      the last report (if any) was clean.
    """
    if not self._gate_on:
      return ""
    parts: list[str] = []
    # Deliverable gate (measured on dev batch: the model finished with no
    # deliverable or with only a 12-byte stub elsewhere; the gate only
    # checked verify_ledger). A named deliverable path must have been
    # written; when the instruction names no path, at least one file
    # must have been written.
    if self._deliverable_path and not self._deliverable_written:
      parts.append(
          "LedgerMesh: the deliverable "
          f"{self._deliverable_path} has not been written yet. Write it "
          "with write_file (or bash) before finishing."
          + (
              " It is a .zip: write the loose files first, then build a "
              "real zip archive with bash (e.g. cd output && zip -r "
              "submission.zip <files>, or python3 -m zipfile -c). Plain "
              "text saved with a .zip name is not a zip."
              if self._deliverable_path.endswith(".zip") else ""
          )
      )
    elif not self._deliverable_path and self._writes == 0:
      parts.append(
          "LedgerMesh: nothing has been written yet. Write the "
          "deliverable file named in the task before finishing."
          + (
              f" Save your answer files under {self._deliverable_dir}/ "
              "in the workspace (e.g. write_file output/<name>.md)."
              if self._deliverable_dir else ""
          )
      )
    if not self._ledger_called:
      # Measured on a real dev task: the model can finish without ever
      # calling verify_ledger, leaving the gate nothing to check. Refuse
      # once (the warned-signature list bounds this to a single nudge)
      # until at least one verification has run.
      parts.append(
          "LedgerMesh: verify_ledger has not been called yet in this"
          " run. Call it with your ledger (mentions for every quantity"
          " that appears in more than one file, plus every hard"
          " constraint) and fix what it reports before finishing."
      )
    if self._ledger_blockers:
      parts.append(self._ledger_blockers)
    return "\n".join(parts)

  def verify_ledger(self, args: dict[str, Any]) -> str:
    """Runs the LedgerMesh verifiers over a ledger payload (tool handler).

    Args:
      args: Tool arguments; `args["ledger"]` must be the ledger object
        with `mentions`, optional `links`, `constraints` and `waivers`.

    Returns:
      The clipped JSON report text for the model, or an error string the
      model can act on. Updates the done-gate state from the report.
    """
    payload = args.get("ledger") if isinstance(args, dict) else None
    if not isinstance(payload, dict):
      return (
          "error: verify_ledger needs a 'ledger' object with mentions"
          " (id, file, locator, label, value, unit, entity) and"
          " constraints (id, kind, description, entity, op, threshold,"
          " threshold_unit)"
      )
    self._ledger_called = True
    try:
      if LM_WORK_IR:
        from ledgermesh.workir import WorkIR
        payload = WorkIR.from_payload(payload).to_payload()
      if self._verify_cache is not None:
        changed = self._changed_files
        dirty = {
            str(m.get("id"))
            for m in (payload.get("mentions") or [])
            if isinstance(m, dict)
            and changed
            and str(m.get("file", "")) in changed
        }
        report = lm_verifiers.verify_ledger(
            payload, cache=self._verify_cache, dirty=dirty or None
        )
        self._changed_files.clear()
        stats = report.get("cache_stats")
      else:
        report = lm_verifiers.verify_ledger(payload)
        stats = None
    except (KeyError, TypeError, ValueError) as exc:
      return (
          f"error: invalid ledger ({type(exc).__name__}: {exc}); fix the"
          " ledger JSON and call verify_ledger again"
      )
    lines = [
        *(f"[{f['code']}] {f['message']}" for f in report["findings"]),
        *report["blockers"],
    ]
    self._ledger_blockers = "\n".join(lines)
    shown = {
        k: report[k]
        for k in (
            "ok", "gate_allows_finish", "blockers", "findings",
            "formula_findings", "results", "summary",
        )
    }
    if stats is not None:
      # Deterministic, advisory: read-only peer rating and cheapest-first
      # repair plan for prioritisation; neither alters gate_allows_finish.
      shown["cache_stats"] = stats
    if LM_PEER_RATING:
      from ledgermesh.rating import rate_deliverable
      shown["peer_rating"] = rate_deliverable(payload, report)
    if LM_MARGIN_REPAIR:
      from ledgermesh.repair import rank_repairs, repair_plan_text
      plan = rank_repairs(payload, report)
      shown["repair_plan"] = plan
      shown["repair_plan_text"] = repair_plan_text(plan)
    return clip(json.dumps(shown, indent=1))

  async def run_tool(self, name: str, args: dict[str, Any]) -> str:
    """Dispatches a tool call, blocking repeats of the same failing call.

    Measured on v18: a salvaged write_file without content failed and the
    model repeated the identical call 25 times (250k input tokens). After
    two identical failures the call is not executed again.

    Args:
      name: Tool function name.
      args: Parsed tool arguments dictionary.

    Returns:
      The tool output or error string.
    """
    key = name + "|" + json.dumps(args, sort_keys=True, default=str)
    if self._force_write and name not in ("write_file", "edit_file"):
      # Budget governor: at 60% of the input cap a deliverable must exist;
      # only write/edit calls execute until one succeeds (enforced here
      # because the model emits any tool name even when the reminder says
      # otherwise).
      return (
          "error: deliverable-first budget checkpoint (60% of the input "
          "budget): write the deliverable now with write_file before using "
          "any other tool."
      )
    if self._force_verify and name != "verify_ledger":
      # Measured on v18: restricting the offered tools is not enough, the
      # model emits write_file anyway and the shim executes it.
      return (
          "error: verify_ledger is the only tool available right now "
          "(budget/done-gate checkpoint). Call verify_ledger with your ledger."
      )
    if key == self._last_key and self._last_was_error:
      self._repeat += 1
    else:
      self._repeat, self._last_key = 0, key
    if self._repeat >= 2:
      # Measured on fire-test: the model repeated the same failing call far
      # past the guard; log blocks so the failure taxonomy can count them.
      await self.session.log(f"context: repeat guard blocked {key[:120]}")
      return (
          "error: this exact tool call already failed "
          f"{self._repeat} times; do not repeat it. Change the arguments "
          "(e.g. include content and keep it short) or use a different "
          "tool."
      )
    result = await self._run_tool(name, args)
    text = str(result)
    failed = text.startswith("error:")
    if not failed and name == "bash":
      # A non-zero bash exit is a failed call for the repeat guard: measured
      # on fire-test, a wrong `ls` path was repeated 25+ times because its
      # "exit code 2" result was not treated as an error.
      m = re.match(r"exit code (-?\d+)", text)
      failed = bool(m and m.group(1) != "0")
    self._last_was_error = failed
    return result

  async def _run_tool(self, name: str, args: dict[str, Any]) -> str:
    """Dispatches a tool call by `name` and returns its clipped text output.

    Args:
      name: Tool function name (`bash`, `read_file`, `write_file`, `edit_file`,
        `mcp_find`, `mcp_call`, or a direct MCP tool name).
      args: Parsed tool arguments dictionary.

    Returns:
      The tool output or error string.
    """
    await self.session.log(f"{name} {json.dumps(args)[:400]}")
    # Read-before-write + correct-deliverable-path enforcement. Both are
    # generic: the read gate only requires that some task file was actually
    # read (read_file, or bash cat/head/ls/find/grep succeeding), and the
    # path gate only applies when the instruction names an /output/ path.
    if name in ("write_file", "edit_file"):
      if os.environ.get("LM_REQUIRE_READ", "0") == "1" and not self._read_done:
        return (
            "error: read the task files first (read_file on the task "
            "brief/documents, or bash ls/cat) before writing any file"
        )
      if name == "write_file" and str(args.get("path", "") or "").lower(
          ).endswith(ZIP_CONTAINER_EXTS):
        # Text write_file cannot produce a valid ZIP container. Refuse it
        # before corrupt bytes reach the deliverable path and give the
        # generic archive-building recipe instead.
        return (
            "error: write_file is text-only and cannot create a valid "
            "ZIP-container deliverable (.zip, .xlsx, .docx, .pptx). Write "
            "the loose content files first, then build the archive with "
            "a short python3 zipfile script run through bash, e.g. "
            "python3 -c \"import zipfile; z=zipfile.ZipFile('output/submission.zip','w'); "
            "z.write('output/answer.md','answer.md'); z.close()\". "
            "Verify with python3 -m zipfile -l."
        )
      if name == "write_file" and not str(args.get("content") or ""):
        # Measured: a truncated tool call salvaged without its content made
        # the model repeat the same failing write forever.
        return (
            "error: write_file needs both path and content. Keep content "
            "short (<= ~600 characters) and use append=true for further "
            "parts, or write the file with bash."
        )
      target = self.path(str(args.get("path", "") or ""))
      roots = [self.session.workdir, self._project_dir, "/tmp"]
      if self._deliverable_path:
        roots.append(self._deliverable_path)
      if not any(
          r and (target == r or target.startswith(r.rstrip("/") + "/"))
          for r in roots
      ):
        # Measured on v18: after valid writes the model mutated the path
        # (/app3, /appn) and kept writing outside the workspace.
        return (
            f"error: refusing to write outside the workspace: {target}; "
            f"write under {self.session.workdir}"
        )
      if name == "write_file" and self._deliverable_path:
        target = self.path(str(args.get("path", "") or ""))
        want_ext = self._deliverable_path.rsplit(".", 1)[-1]
        got_ext = target.rsplit(".", 1)[-1] if "." in target else ""
        if target != self._deliverable_path and got_ext == want_ext:
          return (
              "error: the deliverable must be written to "
              f"{self._deliverable_path} (the path named in the task); "
              "write it there in parts (append=true for later parts)"
          )
    try:
      if name == "verify_ledger":
        return self.verify_ledger(args)
      if name == "mcp_call":
        name, args = str(args.get("tool", "")), args.get("arguments") or {}
        args = json.loads(args) if isinstance(args, str) else args
        if name not in self.mcp:
          return f"error: no tool named {name!r}; use mcp_find"
      if name in self.mcp:
        server, t = self.mcp[name]
        return clip(await server.call(t["name"], args))
      if name == "mcp_find":
        return self.find_mcp(str(args.get("query", "")))
      handler = {
          "bash": self.bash,
          "read_file": self.read_file,
          "write_file": self.write_file,
          "edit_file": self.edit_file,
      }.get(name)
      if not handler:
        return f"error: there is no tool named {name}"
      if name == "bash":
        _cmd = str(args.get("command", "") or "")
        if LM_BASH_DEDUP and _bash_is_read_only(_cmd):
          _hit = self._bash_done.get(_cmd)
          if _hit is not None and _hit[0] == self._state_epoch:
            _hits = self._bash_hits.get(_cmd, 0) + 1
            self._bash_hits[_cmd] = _hits
            await self.session.log(
                f"context: bash dedup {_cmd[:90]} hits={_hits}")
            if _hits >= 2:
              return (
                  "error: this identical read-only bash command already ran"
                  " and nothing has been written since; its output is in the"
                  " conversation above. Do not repeat it; change the command"
                  " or move on."
              )
            return (
                "note: this identical read-only bash command already ran and"
                " nothing was written since; its output is already in the"
                " conversation above. Do not repeat it; use that output and"
                " move on."
            )
      result = await handler(**args)
      if name == "bash":
        _cmd = str(args.get("command", "") or "")
        if not result.startswith("exit code 0") and re.search(
            r"No such file or directory|cannot access|cannot stat", result
        ):
          # Measured on fire-test: an unquoted path containing spaces
          # (`ls /.../Phase 1/E119`) failed with exit code 2 and the
          # local model looped on it instead of quoting the path.
          result += (
              "\nHint: a path containing spaces must be quoted in the"
              " shell (e.g. ls \"dir with space/file\") or read with"
              " read_file; confirm each path component with ls first."
          )
        _ro = LM_BASH_DEDUP and _bash_is_read_only(_cmd)
        if _ro and result.startswith("exit code 0"):
          self._bash_done[_cmd] = (self._state_epoch, result)
          self._bash_hits.pop(_cmd, None)
        elif not _ro:
          # Unknown/side-effecting bash (even one that errored) may have
          # changed files, so invalidate cached read-only outputs.
          self._state_epoch += 1
          self._bash_done.clear()
          self._bash_hits.clear()
      if name == "read_file" and LM_READ_DEDUP and not result.startswith(
          "error:"
      ):
        # Read set with content hashes: if the file bytes are unchanged
        # since the content was last returned, return only a short note
        # (the full content is already in the conversation above). Content
        # is hashed fresh, so edits from any tool (bash included) are seen.
        _p = self.path(str(args.get("path", "") or ""))
        _h = hashlib.sha256(result.encode("utf-8", "replace")).hexdigest()
        if self._read_hashes.get(_p) == _h:
          await self.session.log(
              f"context: read_file dedup {_p} sha256={_h[:12]}"
          )
          result = (
              f"note: {_p} is unchanged since it was last read "
              f"(sha256={_h[:12]}); its full content is already in the "
              "conversation above. Do not re-read it; move on."
          )
        else:
          self._read_hashes[_p] = _h
      result = clip(result)
      if os.environ.get("MODEL_BASE_URL"):
        # Shim prompts share a small context: clip tool results harder
        # than the declared-model default (30k chars) to ~6k. Middle
        # truncation keeps head+tail of long documents.
        result = clip(result, 6000)
      if name in ("write_file", "edit_file") and not result.startswith(
          "error:"
      ):
        self._writes += 1  # cost-governor early-deliverable checkpoint
        self._state_epoch += 1
        self._bash_done.clear()
        self._bash_hits.clear()
        changed_path = self.path(str(args.get("path", "") or ""))
        if self._deliverable_path and changed_path == self._deliverable_path:
          self._deliverable_written = True
        if self._verify_cache is not None:
          self._changed_files.add(changed_path)
      if name == "read_file":
        self._read_attempts += 1
        if result.startswith("error:"):
          result += (
              "\nHint: that path does not exist. Use bash ls or find "
              f"under {self.session.workdir} to locate the file, then "
              "retry read_file with the absolute path shown."
          )
        else:
          self._read_done = True
          self._explore += 1
          self._read_paths[self.path(str(args.get("path", "") or ""))] = self._writes
      if name == "bash" and result.startswith("exit code 0"):
        self._explore += 1
      if (
          name == "bash"
          and result.startswith("exit code 0")
          and re.search(
              r"\b(cat|head|tail|less|more|ls|find|grep|rg)\b",
              str(args.get("command", "")),
          )
      ):
        self._read_done = True
      return result
    except taskbridge.TaskError as exc:
      return f"error: {exc}"
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
    ) as exc:
      return f"error: {type(exc).__name__}: {exc}"

  def path(self, path: str) -> str:
    """Resolves `path` relative to `self.session.workdir` if not absolute.

    Args:
      path: Absolute or workdir-relative file path.

    Returns:
      The resolved container path string.
    """
    base = self._project_dir or self.session.workdir
    return path if path.startswith("/") else posixpath.join(base, path)

  async def bash(self, command: str, timeout_sec: int = 120) -> str:
    """Executes `command` with bash in the task container.

    Args:
      command: Shell command string to run.
      timeout_sec: Timeout in seconds, cut to end before the time kept for the
        final summary.

    Returns:
      Formatted exit code and command output string.
    """
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - self.finish_margin)))
    if (
        self._project_dir
        and self._project_dir != (self.session.workdir or "/").rstrip("/")
        and not command.lstrip().startswith("cd ")
    ):
      command = f"cd {shlex.quote(self._project_dir)} && {command}"
    result = await self.session.exec(
        command, taskbridge.positive_int(timeout_sec, 120, cap)
    )
    note = " (timed out)" if result.get("timed_out") else ""
    return (
        "exit code"
        f" {result['exit_code']}{note}\n{result['output'] or '(no output)'}"
    )

  async def read_file(self, path: str) -> str:
    """Reads a UTF-8 text file from `path` in the task container.

    Args:
      path: File path inside the task container.

    Returns:
      Decoded file contents, or a notice if the file is binary or empty.
    """
    data = await self.session.read_file(self.path(path))
    if data[:4] == b"%PDF" or b"\0" in data[:8192]:
      return (
          f"{path} is a binary file ({len(data)} bytes); inspect it with bash"
          " (python3, pdftotext, unzip -l, ...)"
      )
    try:
      text = data.decode("utf-8")
    except UnicodeDecodeError:
      return (
          f"{path} is a non-UTF-8/binary file ({len(data)} bytes); extract "
          "text from it with bash (python3, pdftotext, unzip, ...)"
      )
    return text or "(empty file)"

  async def write_file(
      self, path: str, content: str, append: bool = False
  ) -> str:
    """Writes or appends `content` to `path` in the task container.

    Args:
      path: Destination file path inside the task container.
      content: Text content to write.
      append: Whether to append to the file instead of overwriting.

    Returns:
      Confirmation string with the resulting file size in bytes.
    """
    size = await self.session.write_file(
        self.path(path), content, append=bool(append)
    )
    return f"{path} now holds {size} bytes"

  async def edit_file(
      self, path: str, old_text: str, new_text: str, replace_all: bool = False
  ) -> str:
    """Replaces `old_text` with `new_text` in `path` inside the task container.

    Args:
      path: Target file path inside the task container.
      old_text: Substring to search for.
      new_text: Replacement string.
      replace_all: Whether to replace all occurrences instead of requiring one.

    Returns:
      Confirmation string or an error message if `old_text` is missing or
      ambiguous.
    """
    text = (await self.session.read_file(self.path(path))).decode("utf-8")
    count = text.count(old_text) if old_text else 0
    if count == 0:
      return f"error: old_text was not found in {path}"
    if count > 1 and not replace_all:
      return (
          f"error: old_text occurs {count} times in {path}; add context to make"
          " it unique, or set replace_all"
      )
    await self.session.write_file(
        self.path(path),
        text.replace(old_text, new_text, -1 if replace_all else 1),
    )
    return f"replaced {count if replace_all else 1} occurrence(s) in {path}"

  def unread(self) -> list[dict[str, Any]]:
    """Returns tool result messages appended after the last assistant turn.

    Returns:
      List of unread `"tool"` role message dictionaries.
    """
    last = max(
        (n for n, m in enumerate(self.messages) if m["role"] == "assistant"),
        default=0,
    )
    return [m for m in self.messages[last:] if m["role"] == "tool"]

  async def compact(self, force: bool = False) -> bool:
    """Compacts conversation history without modifying unread tool results.

    With LM_APPEND_ONLY_PREFIX (default) compaction is a deliberate,
    occasional deterministic rebuild: between compactions the conversation
    is strictly append-only so the server-side KV/prefix cache stays valid
    (measured cache_n=1641 on a repeated prompt). When the prompt passes
    compact_at(), older turns are replaced by a deterministic verbatim
    summary stub (file paths, numbers, decisions copied without a model
    call) plus the recent turns; no in-place per-turn trimming.

    With LM_APPEND_ONLY_PREFIX=0 the legacy path runs: truncate old tool
    outputs in place, then summarize older turns via a model call.

    Args:
      force: Whether compaction was triggered by a context-full error.

    Returns:
      `True` if the history was compacted (or trimmed), else `False`.
    """
    if LM_APPEND_ONLY_PREFIX:
      return await self._compact_deterministic(force)
    unread = {id(m) for m in self.unread()}
    results = [
        (n, m) for n, m in enumerate(self.messages) if m["role"] == "tool"
    ]
    # with `force`, the endpoint's own count of the prompt wins when it is
    # larger: the estimate can run low
    cuts, size = [], max(
        self.estimate_prompt_tokens(), self.prompt_tokens if force else 0
    )
    for n, m in results if force else results[:-KEEP_RECENT_RESULTS]:
      if force and self.context_window and size <= self.compact_at():
        break
      if len(m["content"]) > 600 and id(m) not in unread:
        size -= (len(m["content"]) - 400) // 4
        m["content"] = (
            m["content"][:400]
            + "\n[... removed to save context; run the tool again if needed"
            " ...]"
        )
        cuts.append(n)
    if cuts:
      await self.session.log(f"context: cut {len(cuts)} old tool results")
      self.prompt_tokens = self.estimate_prompt_tokens()
      if (
          not force
          or not self.context_window
          or self.prompt_tokens <= self.compact_at()
      ):
        return True
    cut = len(self.messages) - 6
    # the kept turns must not start with tool results whose call was replaced by
    # the notes
    while cut > 3 and self.messages[cut]["role"] == "tool":
      cut -= 1
    if cut < 10:  # too few turns to be worth a notes call
      return bool(cuts)
    try:
      notes = await self.stream(
          self.messages[:cut] + [{"role": "user", "content": SUMMARY_PROMPT}],
          "none",
          self.finish_margin,
      )
    except (openai.APIError, StreamCut, asyncio.TimeoutError) as exc:
      await self.session.log(
          f"context: notes failed ({str(exc)[:200] or 'out of time'})"
      )
      return bool(cuts)
    await self.report(notes)
    if notes.finish is None:
      await self.session.log(
          "context: the notes were cut short, so the turns are kept"
      )
      return bool(cuts)
    text = visible(notes.text)
    if not text:
      await self.session.log(
          "context: the notes came back empty, so the turns are kept"
      )
      return bool(cuts)
    if notes.finish == "length":
      text += "\n[the notes were cut off at the output limit]"
    self.messages = (
        self.messages[:2]
        + [{
            "role": "user",
            "content": (
                "Your notes on the work so far (earlier "
                "turns were removed to save context):\n"
                + text
            ),
        }]
        + self.messages[cut:]
    )
    await self.session.log(f"context: replaced {cut - 2} messages with notes")
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True

  async def _compact_deterministic(self, force: bool) -> bool:
    """Cache-stable deterministic compaction with a verbatim summary stub."""
    if len(self.messages) <= 4:
      return False
    target = self.compact_at()
    keep_n = 4 if force else 10
    cut = max(2, len(self.messages) - keep_n)
    while cut > 2 and self.messages[cut].get("role") == "tool":
      cut -= 1
    if cut <= 2:
      return False
    dropped = list(self.messages[2:cut])
    tail = list(self.messages[cut:])
    stub = deterministic_stub(dropped)
    # The first kept message must not be a user turn right after the stub
    # user turn (consecutive user turns measured to produce empty replies);
    # merge it into the stub message instead.
    if tail and tail[0].get("role") == "user":
      extra = str(tail.pop(0).get("content") or "")
      stub = clip(stub + "\n\n[kept user note]\n" + extra, 3600)
    while (
        tail
        and len(tail) > 2
        and self._estimate_messages(
            self.messages[:2] + [{"role": "user", "content": stub}] + tail
        ) > target
    ):
      dropped.append(tail.pop(0))
      # never leave an orphan tool result whose assistant call was dropped
      while tail and tail[0].get("role") == "tool":
        dropped.append(tail.pop(0))
      stub = deterministic_stub(dropped)
      if tail and tail[0].get("role") == "user":
        extra = str(tail.pop(0).get("content") or "")
        stub = clip(stub + "\n\n[kept user note]\n" + extra, 3600)
    if force and tail:
      # Last resort within the compaction boundary: clip oversized kept tool
      # results so the rebuilt prompt fits.
      for m in tail:
        if m.get("role") == "tool" and len(m.get("content") or "") > 1200:
          m["content"] = clip(m["content"], 1200)
    new_messages = (
        self.messages[:2]
        + [{"role": "user", "content": stub}]
        + tail
    )
    self.messages = new_messages
    self.prompt_tokens = self.estimate_prompt_tokens()
    await self.session.log(
        "context: deterministic compaction replaced"
        f" {len(dropped)} messages with a {len(stub)}-char verbatim stub;"
        f" kept {len(tail)} messages; est_prompt_tokens={self.prompt_tokens}"
    )
    return True

  def cut_unread(self) -> bool:
    """Truncates unread tool results as a last resort when context is full.

    Clips each unread tool output exceeding `2 * UNREAD_KEEP` to an equal share
    of the remaining context window (or halves it when the window size is
    unknown).

    Returns:
      `True` if at least one unread tool result was shortened, else `False`.
    """
    unread = [m for m in self.unread() if len(m["content"]) > 2 * UNREAD_KEEP]
    if not unread:
      return False
    share = None
    if self.context_window:
      rest = (
          self.estimate_prompt_tokens()
          - sum(len(m["content"]) for m in unread) // 4
      )
      share = (self.compact_at() - rest) * 4 // len(unread)
    for m in unread:
      size = len(m["content"])
      # a share within 100 characters of the size would barely shrink it
      keep = size // 2 if share is None or share >= size - 100 else share
      m["content"] = clip(m["content"], max(UNREAD_KEEP, keep))
    self.prompt_tokens = self.estimate_prompt_tokens()
    return True


async def solve(session: taskbridge.Session) -> str:
  """Runs `Agent` on `session` and returns the final answer.

  Args:
    session: Active task session.

  Returns:
    The final summary string returned by the agent.
  """
  print(
      f"task: workdir {session.workdir}, model {MODEL},"
      f" {len(session.mcp_servers)} MCP server(s),"
      f" ledgermesh done-gate"
      f" {'on' if os.environ.get('LEDGERMESH_DONE_GATE', 'hard') != 'off' else 'off'}",
      file=sys.stderr,
  )
  return await Agent(session).run()


if __name__ == "__main__":
  taskbridge.run(solve)
