"""Builds ledgermesh-gemma-2xt4.ipynb (Kaggle 2xT4 Gemma server).

Run: python3 build_notebook.py
Writes ledgermesh-gemma-2xt4.ipynb next to this file. The notebook code
cells are plain triple-quoted strings below; keep them free of triple
double-quotes so this builder stays simple. No secrets in the notebook:
it reads only the private dataset mounted at /kaggle/input.
"""

import json
import pathlib

HERE = pathlib.Path(__file__).parent
OUT = HERE / "ledgermesh-gemma-2xt4.ipynb"

MD_TITLE = """# LedgerMesh Gemma 4 26B A4B (Q4 GGUF) on 2xT4 — OpenAI-compatible tunnel server

Supersedes the earlier single-GPU attempt: the 16.8 GB Q4 model does not fit
one 16 GB T4 together with KV cache, so this notebook requires the **GPU_T4_X2**
accelerator and offloads all layers across both GPUs.

Flow: find the GGUF in the attached private dataset -> install llama-cpp-python
(CUDA) -> load with all layers on GPU -> serve an OpenAI-compatible API on
port 8000 -> expose it through a Cloudflare quick tunnel -> print the URL and
keep the session alive. Stop the session from the Kaggle UI to close the tunnel.
"""

CELL_FIND = r'''
import glob, os, subprocess

# Both T4s must be visible BEFORE llama_cpp initializes CUDA.
os.environ["CUDA_VISIBLE_DEVICES"] = "0,1"

print(subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout)

candidates = sorted(glob.glob("/kaggle/input/**/*.gguf", recursive=True))
assert candidates, (
    "No .gguf found under /kaggle/input. Attach the private Gemma dataset "
    "as a notebook input (see README.md in the repo copy of this notebook)."
)
MODEL_PATH = max(candidates, key=os.path.getsize)
print("model file:", MODEL_PATH, "size GB:", round(os.path.getsize(MODEL_PATH) / 1e9, 2))
assert os.path.getsize(MODEL_PATH) > 10_000_000_000, "GGUF unexpectedly small; wrong file?"
'''

CELL_INSTALL = r'''
import subprocess, sys

def _run(cmd):
    print("+", " ".join(cmd), flush=True)
    rc = subprocess.run(cmd).returncode
    print("rc =", rc, flush=True)
    return rc

# Fast path: prebuilt CUDA wheel. Fallback: source build with GGML_CUDA=on.
rc = _run([sys.executable, "-m", "pip", "install", "-q", "llama-cpp-python",
           "--extra-index-url", "https://abetlen.github.io/llama-cpp-python/whl/cu124"])
if rc != 0:
    import os as _os
    _os.environ["CMAKE_ARGS"] = "-DGGML_CUDA=on"
    _run([sys.executable, "-m", "pip", "install", "-q", "llama-cpp-python",
          "--force-reinstall", "--no-cache-dir"])

import llama_cpp
print("llama_cpp import OK")
print(subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total",
                      "--format=csv"], capture_output=True, text=True).stdout)
'''

CELL_LOAD = r'''
from llama_cpp import Llama

# n_gpu_layers=-1 offloads every layer; with CUDA_VISIBLE_DEVICES=0,1
# llama.cpp splits layers across both T4s (16.8 GB weights + KV cache
# exceed one 16 GB card). verbose=True logs the split for the run log.
llm = Llama(
    model_path=MODEL_PATH,
    n_gpu_layers=-1,
    n_ctx=8192,
    n_batch=512,
    verbose=True,
)
print("model loaded OK")
'''

CELL_SERVER = r'''
import json, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_ID = "gemma-4-26b-a4b-q4"
_gen_lock = threading.Lock()
_started = time.time()

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep notebook log readable
        print("[server]", fmt % args, flush=True)

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode() or "{}") if n else {}

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok", "model_loaded": True,
                             "uptime_sec": int(time.time() - _started)})
        elif self.path in ("/v1/models", "/models"):
            self._json(200, {"object": "list", "data": [{
                "id": MODEL_ID, "object": "model", "created": 0,
                "owned_by": "ledgermesh"}]})
        else:
            self._json(404, {"error": {"message": "not found: " + self.path}})

    def do_POST(self):
        try:
            body = self._read_json()
        except Exception as e:
            return self._json(400, {"error": {"message": f"bad json: {e}"}})
        if self.path not in ("/v1/chat/completions", "/v1/completions"):
            return self._json(404, {"error": {"message": "not found: " + self.path}})
        messages = body.get("messages")
        prompt = body.get("prompt", "")
        max_tokens = int(body.get("max_tokens") or 512)
        temperature = float(body.get("temperature") if body.get("temperature") is not None else 0.7)
        stream = bool(body.get("stream"))
        cid = "chatcmpl-" + uuid.uuid4().hex[:24]
        created = int(time.time())
        try:
            with _gen_lock:
                if messages is not None:
                    if stream:
                        return self._stream_chat(cid, created, messages, max_tokens, temperature)
                    resp = llm.create_chat_completion(
                        messages=messages, max_tokens=max_tokens, temperature=temperature)
                else:
                    if stream:
                        return self._stream_text(cid, created, prompt, max_tokens, temperature)
                    resp = llm.create_completion(
                        prompt=prompt, max_tokens=max_tokens, temperature=temperature)
        except Exception as e:
            return self._json(500, {"error": {"message": f"generation failed: {e}"}})
        choice = resp["choices"][0]
        out = {
            "id": cid, "object": "chat.completion" if messages is not None else "text_completion",
            "created": created, "model": MODEL_ID,
            "choices": [{
                "index": 0,
                "message": choice.get("message") if messages is not None else None,
                "text": choice.get("text") if messages is None else None,
                "finish_reason": choice.get("finish_reason"),
            }],
            "usage": resp.get("usage", {}),
        }
        # Drop the None branch so clients see the shape they asked for.
        ch = out["choices"][0]
        if messages is not None:
            ch.pop("text", None)
        else:
            ch.pop("message", None)
        self._json(200, out)

    def _sse(self, obj):
        self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
        self.wfile.flush()

    def _stream_chat(self, cid, created, messages, max_tokens, temperature):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        finish = None
        for chunk in llm.create_chat_completion(
                messages=messages, max_tokens=max_tokens,
                temperature=temperature, stream=True):
            choice = chunk["choices"][0]
            delta = (choice.get("delta") or {}).get("content") or ""
            finish = choice.get("finish_reason") or finish
            self._sse({"id": cid, "object": "chat.completion.chunk",
                       "created": created, "model": MODEL_ID,
                       "choices": [{"index": 0, "delta": {"content": delta},
                                    "finish_reason": None}]})
        self._sse({"id": cid, "object": "chat.completion.chunk",
                   "created": created, "model": MODEL_ID,
                   "choices": [{"index": 0, "delta": {},
                                "finish_reason": finish or "stop"}]})
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()

    def _stream_text(self, cid, created, prompt, max_tokens, temperature):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        finish = None
        for chunk in llm.create_completion(
                prompt=prompt, max_tokens=max_tokens,
                temperature=temperature, stream=True):
            choice = chunk["choices"][0]
            finish = choice.get("finish_reason") or finish
            self._sse({"id": cid, "object": "text_completion.chunk",
                       "created": created, "model": MODEL_ID,
                       "choices": [{"index": 0, "text": choice.get("text", ""),
                                    "finish_reason": None}]})
        self._sse({"id": cid, "object": "text_completion.chunk",
                   "created": created, "model": MODEL_ID,
                   "choices": [{"index": 0, "text": "",
                                "finish_reason": finish or "stop"}]})
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()

server = ThreadingHTTPServer(("0.0.0.0", 8000), Handler)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
print("HTTP server listening on 0.0.0.0:8000", flush=True)
'''

CELL_TUNNEL = r'''
import re, subprocess, threading, urllib.request

CF_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
CF_BIN = "/tmp/cloudflared"
urllib.request.urlretrieve(CF_URL, CF_BIN)
import os, stat
os.chmod(CF_BIN, os.stat(CF_BIN).st_mode | stat.S_IEXEC)
print("cloudflared downloaded:", CF_BIN, flush=True)

tunnel_url = []

def _pump(proc):
    for line in proc.stdout:
        print("[cloudflared]", line, end="", flush=True)
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if m and not tunnel_url:
            tunnel_url.append(m.group(0))
            print("TUNNEL_URL=" + m.group(0), flush=True)

proc = subprocess.Popen(
    [CF_BIN, "tunnel", "--url", "http://127.0.0.1:8000"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
threading.Thread(target=_pump, args=(proc,), daemon=True).start()
'''

CELL_READY = r'''
import json, subprocess, time, urllib.request

# Wait for the tunnel URL printed by the pump thread.
for _ in range(24):
    if tunnel_url:
        break
    time.sleep(5)
assert tunnel_url, "cloudflared did not produce a URL within 120s; see log above"
TUNNEL_URL = tunnel_url[0]
print("TUNNEL_URL=" + TUNNEL_URL, flush=True)

# Prove the public path end-to-end (through the tunnel, not localhost).
def _get(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")

for attempt in range(10):
    try:
        status, body = _get(TUNNEL_URL + "/v1/models")
        print("GET /v1/models via tunnel:", status, body[:200], flush=True)
        break
    except Exception as e:
        print(f"tunnel warmup {attempt + 1}/10 failed: {e}", flush=True)
        time.sleep(5)
else:
    raise RuntimeError("tunnel URL never answered /v1/models")

print("READY — OpenAI-compatible base URL:", TUNNEL_URL + "/v1", flush=True)
print("Stop this session from the Kaggle UI to close the tunnel.", flush=True)

# Keep-alive: hold the session open (~55 min) so the URL stays usable.
# Kaggle GPU sessions are time-boxed by the platform; end early from the UI.
start = time.time()
while time.time() - start < 55 * 60:
    time.sleep(60)
    try:
        mem = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10).stdout.strip().replace("\n", " | ")
    except Exception:
        mem = "nvidia-smi unavailable"
    print(f"alive {int((time.time() - start) // 60)} min | GPU mem: {mem}", flush=True)
print("keep-alive window ended; tunnel closes with the session", flush=True)
'''


def code_cell(src: str) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": [ln + "\n" for ln in src.strip("\n").splitlines()],
    }


def md_cell(src: str) -> dict:
    return {
        "cell_type": "markdown",
        "metadata": {},
        "source": [ln + "\n" for ln in src.strip("\n").splitlines()],
    }


nb = {
    "cells": [
        md_cell(MD_TITLE),
        code_cell(CELL_FIND),
        code_cell(CELL_INSTALL),
        code_cell(CELL_LOAD),
        code_cell(CELL_SERVER),
        code_cell(CELL_TUNNEL),
        code_cell(CELL_READY),
    ],
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "version": "3.11.0"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
OUT.write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("wrote", OUT)
