"""Builds ledgermesh-gemma-2xt4.ipynb (Kaggle 2xT4 Gemma server).

Run: python3 build_notebook.py
Writes ledgermesh-gemma-2xt4.ipynb next to this file. Code cells are plain
triple-quoted strings; no secrets, only the private dataset mount.

Design (v6): use a NATIVE llama.cpp server built with GGML_CUDA=ON, not
the llama-cpp-python wheel. Measured history: the wheel from the cu124
index is a generic py3-none wheel that loaded the model on CPU (GPU mem
3 MiB, one backend). The notebook now gates READY on:
  1) two T4s visible, 2) CUDA build succeeds, 3) GPU mem >> 3 MiB,
  4) a real localhost /v1/chat/completions (or /completion) call with
     measured tokens/sec, 5) cloudflared tunnel URL printed.
"""

import json
import pathlib

HERE = pathlib.Path(__file__).parent
OUT = HERE / "ledgermesh-gemma-2xt4.ipynb"

MD_TITLE = """# LedgerMesh Gemma 4 26B A4B Q4_K_M on Kaggle 2xT4 — CUDA-verified tunnel server

Supersedes single-GPU and wheel-based attempts. The 16.8 GB Q4_K_M GGUF
cannot fit one 16 GB T4 together with KV cache. This notebook requires
`NvidiaTeslaT4` (T4 x2), builds llama.cpp with `GGML_CUDA=ON`, offloads
all 81 layers across both GPUs, **proves GPU residency and a real local
inference before printing READY**, then exposes an OpenAI-compatible API
through a Cloudflare quick tunnel.

READY means: 2xT4 visible + CUDA backend + >8 GiB GPU memory used +
localhost generation measured in tok/s + tunnel URL obtained.
"""

CELL_ENV = r'''
import glob, os, subprocess, sys

# Set before torch/llama initialise CUDA.
os.environ["CUDA_VISIBLE_DEVICES"] = "0,1"
os.environ["PATH"] = "/usr/local/cuda/bin:/opt/bin:" + os.environ["PATH"]
os.environ["CUDAToolkit_ROOT"] = "/usr/local/cuda"

print("python:", sys.version.replace("\n", " "), flush=True)

def _smi(args, timeout=30):
    r = subprocess.run(["nvidia-smi"] + args, capture_output=True,
                       text=True, timeout=timeout)
    out = r.stdout or r.stderr or "(no nvidia-smi output)"
    print("nvidia-smi", " ".join(args), ":", out.strip()[:300], flush=True)
    return out

_smi(["-L"])

import torch
assert torch.cuda.is_available(), "no CUDA device visible"
assert torch.cuda.device_count() == 2, (
    f"expected 2 GPUs (T4 x2), got {torch.cuda.device_count()}. "
    "Check kernel metadata machine_shape=NvidiaTeslaT4 / enable_gpu=true.")
for i in range(2):
    name = torch.cuda.get_device_name(i)
    mem = torch.cuda.get_device_properties(i).total_memory / 1e9
    print(f"GPU {i}: {name} {mem:.1f} GB", flush=True)
    assert "T4" in name, f"GPU {i} is {name}, not Tesla T4"

candidates = sorted(glob.glob("/kaggle/input/**/*.gguf", recursive=True))
assert candidates, "No .gguf under /kaggle/input (private dataset not attached)"
MODEL_PATH = max(candidates, key=os.path.getsize)
MODEL_BYTES = os.path.getsize(MODEL_PATH)
print("model file:", MODEL_PATH, "bytes:", MODEL_BYTES, flush=True)
assert MODEL_BYTES > 10_000_000_000, "GGUF too small; wrong file?"
'''

CELL_BUILD = r'''
import os, pathlib, subprocess, time

SRC = "/tmp/llama.cpp"
BUILD = "/tmp/llama-build"
LOG = "/tmp/llama-build.log"

def run(cmd, tag):
    print("+", " ".join(str(x) for x in cmd), flush=True)
    t0 = time.time()
    with open(LOG, "a") as fh:
        fh.write(f"\n=== {tag} {time.strftime('%H:%M:%S')} ===\n")
        rc = subprocess.run([str(x) for x in cmd], stdout=fh,
                            stderr=subprocess.STDOUT).returncode
    print(f"{tag}: rc={rc} in {time.time() - t0:.0f}s", flush=True)
    if rc != 0:
        print("--- build log tail ---", flush=True)
        print("\n".join(pathlib.Path(LOG).read_text(errors="replace")
                        .splitlines()[-60:]), flush=True)
        raise RuntimeError(f"{tag} failed with rc={rc}")
    return rc

if not pathlib.Path(SRC, "CMakeLists.txt").exists():
    run(["git", "clone", "--depth", "1",
         "https://github.com/ggml-org/llama.cpp", SRC], "git clone")

# FindCUDAToolkit needs a libcuda.so to create the CUDA::cuda_driver
# imported target; without it ggml-cuda configure fails (observed v6).
# On the Kaggle image the NVIDIA driver libcuda lives in /usr/local/nvidia/lib64.
candidates = [
    "/usr/local/nvidia/lib64/libcuda.so",
    "/usr/local/cuda-13.0/compat/libcuda.so",
    "/usr/local/cuda/lib64/libcuda.so",
    "/usr/lib/x86_64-linux-gnu/libcuda.so",
]
stub = next((p for p in candidates if pathlib.Path(p).exists()), None)
print("libcuda driver:", stub, flush=True)
assert stub, "libcuda.so (NVIDIA driver) not found on image"
dest = "/usr/lib/libcuda.so"
if not pathlib.Path(dest).exists():
    pathlib.Path(dest).symlink_to(stub)
    print("linked", dest, "->", stub, flush=True)
conf = pathlib.Path("/etc/ld.so.conf.d/nvidia.conf")
conf.parent.mkdir(parents=True, exist_ok=True)
conf.write_text("/usr/local/nvidia/lib64\n")
subprocess.run(["ldconfig"], capture_output=True, timeout=30)

# CUDA 13 toolchain on Kaggle still targets Turing sm_75 (T4).
run(["cmake", "-S", SRC, "-B", BUILD,
     "-DGGML_CUDA=ON", "-DCMAKE_BUILD_TYPE=Release",
     "-DCUDAToolkit_ROOT=/usr/local/cuda",
     "-DLLAMA_CURL=OFF", "-DCMAKE_CUDA_ARCHITECTURES=75",
     "-DCMAKE_cuda_driver_LIBRARY=/usr/lib/libcuda.so"], "cmake configure")
run(["cmake", "--build", BUILD, "--config", "Release",
     "-j", "8", "--target", "llama-server"], "cmake build")

LLAMA_SERVER = str(pathlib.Path(BUILD, "bin", "llama-server"))
assert pathlib.Path(LLAMA_SERVER).exists(), "llama-server binary missing"
print(pathlib.Path(LLAMA_SERVER).stat().st_size, "byte binary", flush=True)
print(subprocess.run([LLAMA_SERVER, "--version"], capture_output=True,
                     text=True, timeout=30).stdout[:400], flush=True)
'''

CELL_SERVE = r'''
import json, os, pathlib, subprocess, time, urllib.error, urllib.request

PORT = 8000
UPSTREAM = 8001
BASE = f"http://127.0.0.1:{PORT}"
UPSTREAM_BASE = f"http://127.0.0.1:{UPSTREAM}"
MODEL_ID = "gemma-4-26b-a4b-q4"
SERVER_LOG = "/tmp/llama-server.log"
cmd = [LLAMA_SERVER, "-m", MODEL_PATH, "-ngl", "99", "-c", "32768",
       "-b", "512", "--host", "127.0.0.1", "--port", str(UPSTREAM),
       "--parallel", "1", "--jinja"]
print("starting:", " ".join(cmd), flush=True)
_fh = open(SERVER_LOG, "a")
server_proc = subprocess.Popen(cmd, stdout=_fh, stderr=subprocess.STDOUT)

# Shim: translate tool-calling requests for models/templates that don't emit
# native OpenAI tool_calls. Keeps harness contract stable.
import re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOOL_INSTR = (
    "Tool-calling mode. You may call one tool by responding with ONLY a JSON object: "
    '{"tool_call":{"name":"<tool_name>","arguments":{...}}}. '
    "No markdown, no explanation. If no tool is needed, respond normally.\nTools:\n")

def _inject_tools(payload):
    tools = payload.get("tools") or []
    if not tools:
        return payload, False
    desc = []
    for t in tools:
        fn = (t.get("function") or {})
        desc.append(json.dumps({"name":fn.get("name"),"description":fn.get("description"),"parameters":fn.get("parameters")}, ensure_ascii=False))
    instr = TOOL_INSTR + "\n".join(desc)
    msgs = list(payload.get("messages") or [])
    if msgs and msgs[0].get("role") == "system":
        msgs[0] = dict(msgs[0]); msgs[0]["content"] = (msgs[0].get("content") or "") + "\n\n" + instr
    else:
        msgs = [{"role":"system","content":instr}] + msgs
    p2 = dict(payload)
    p2["messages"] = msgs
    p2.pop("tools", None)
    p2.pop("tool_choice", None)
    return p2, True

def _parse_tool_call(text):
    if not text:
        return None
    # strip common chat-template noise
    cleaned = re.sub(r'<\|[^|>]+\|>', ' ', text)
    candidates = []
    # try fenced json first
    for m in re.finditer(r'```(?:json)?\s*(\{.*?\})\s*```', cleaned, re.S):
        candidates.append(m.group(1))
    # then any JSON object start
    for m in re.finditer(r'\{', cleaned):
        s = cleaned[m.start():]
        # try progressively larger substrings ending at }
        depth = 0
        for i, ch in enumerate(s):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    candidates.append(s[:i+1])
                    break
    for blob in candidates:
        try:
            obj = json.loads(blob)
        except Exception:
            continue
        tc = obj.get("tool_call") or obj
        name = tc.get("name")
        args = tc.get("arguments")
        if not name or not isinstance(tc, dict):
            continue
        if not isinstance(args, str):
            args = json.dumps(args or {}, ensure_ascii=False)
        return {"id":"call_1","type":"function","function":{"name":name,"arguments":args}}
    return None

def _upstream_json(url, payload=None, timeout=180):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type":"application/json"} if data else {}, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8","replace"))

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, fmt, *a): pass
    def _send(self, code, obj):
        b=json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def _send_chunk(self, data):
        self.wfile.write(("%X\r\n" % len(data)).encode() + data + b"\r\n")
        self.wfile.flush()
    def _proxy(self, url, payload, timeout=600, process=None):
        # Wait briefly for a normal response; if the upstream generation is
        # long, send response headers early and keep the chunked body alive.
        # This keeps edge proxies (Cloudflare 100 s origin-header timeout)
        # from returning HTTP 524 while the model is still generating.
        box = {}
        done = threading.Event()
        def work():
            try:
                box["result"] = _upstream_json(url, payload, timeout=timeout)
            except Exception as e:
                box["error"] = e
            finally:
                done.set()
        threading.Thread(target=work, daemon=True).start()
        if not done.wait(45):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.flush()
            while not done.wait(8):
                self._send_chunk(b" ")
            if "error" in box:
                out = {"error": str(box["error"])}
            else:
                try:
                    st, out = box["result"]
                    out = process(out) if process else out
                except Exception as e:
                    out = {"error": str(e)}
            self._send_chunk(json.dumps(out).encode())
            self.wfile.write(b"0\r\n\r\n"); self.wfile.flush()
            self.close_connection = True
            return
        if "error" in box:
            self._send(502, {"error": str(box["error"])}); return
        try:
            st, out = box["result"]
            out = process(out) if process else out
        except Exception as e:
            self._send(502, {"error": str(e)}); return
        self._send(st, out)
    def do_GET(self):
        try:
            st, body = _upstream_json(UPSTREAM_BASE + self.path, None, timeout=30)
            self._send(st, body)
        except Exception as e:
            self._send(502, {"error": str(e)})
    def do_POST(self):
        n=int(self.headers.get('Content-Length','0'))
        raw=self.rfile.read(n) if n else b'{}'
        try:
            payload=json.loads(raw.decode('utf-8','replace'))
        except Exception:
            self._send(400, {"error":"bad json"}); return
        if self.path.rstrip('/').endswith('/chat/completions'):
            print('SHIM_REQ path=%s tools=%d msgs=%d' % (self.path, len(payload.get('tools') or []), len(payload.get('messages') or [])), flush=True)
            p2, had_tools = _inject_tools(payload)
            def _finish(out):
                if had_tools:
                    try:
                        msg=(out.get('choices') or [{}])[0].get('message') or {}
                        tc=_parse_tool_call(msg.get('content') or '')
                        if tc:
                            msg['tool_calls']=[tc]
                            msg['content']=None
                            out['choices'][0]['message']=msg
                            out['choices'][0]['finish_reason']='tool_calls'
                    except Exception:
                        pass
                _ch = (out.get('choices') or [{}])[0]
                _msg = _ch.get('message') or {}
                _names = [(c.get('function') or {}).get('name') for c in (_msg.get('tool_calls') or [])]
                print('SHIM_RES finish=%s tc=%s' % (_ch.get('finish_reason'), _names), flush=True)
                return out
            self._proxy(UPSTREAM_BASE + self.path, p2, 900, _finish)
            return
        self._proxy(UPSTREAM_BASE + self.path, payload, 900)

_srv = ThreadingHTTPServer(('0.0.0.0', PORT), H)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
print('tool shim listening on', PORT, '-> upstream', UPSTREAM, flush=True)

def _http(url, payload=None, timeout=30):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8", "replace"))

ready = False
for i in range(120):
    if server_proc.poll() is not None:
        break
    try:
        st, body = _http(BASE + "/v1/models", timeout=5)
        ready = st == 200 and bool(body.get("data"))
        if ready:
            break
    except Exception:
        pass
    time.sleep(2)
if not ready:
    print("--- server log tail ---", flush=True)
    print("\n".join(pathlib.Path(SERVER_LOG).read_text(errors="replace")
                    .splitlines()[-60:]), flush=True)
    raise RuntimeError("llama-server never answered /v1/models on localhost")

# GATE 1: prove weights are on the GPUs, not in host RAM.
mem = subprocess.run(
    ["nvidia-smi", "--query-gpu=memory.used,memory.total",
     "--format=csv,noheader"], capture_output=True, text=True,
    timeout=30).stdout.strip()
used = [int(x.split(",")[0].strip().replace(" MiB", ""))
        for x in mem.splitlines() if x.strip()]
print("GPU mem used MiB:", used, flush=True)
assert len(used) == 2 and sum(used) > 8000, (
    f"GPU residency FAILED: used={used} MiB total={sum(used)}; "
    "expected >8000 MiB across two T4s")
print("GPU_RESIDENCY_OK total_used_MiB=" + str(sum(used)), flush=True)

# GATE 2: a real localhost generation, measured in tokens/sec.
prompt = "Reply with exactly OK and nothing else."
t0 = time.time()
try:
    st, out = _http(BASE + "/v1/chat/completions", {
        "model": MODEL_ID,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 32, "temperature": 0}, timeout=180)
    text = out["choices"][0]["message"]["content"]
except Exception as e:
    print("chat endpoint failed, trying /completion:", e, flush=True)
    st, out = _http(BASE + "/completion", {
        "model": MODEL_ID, "prompt": prompt,
        "max_tokens": 32, "temperature": 0}, timeout=180)
    text = out["choices"][0]["text"]
dt = time.time() - t0
ntok = int((out.get("usage") or {}).get("completion_tokens") or 0)
if ntok <= 0:
    ntok = max(1, len(text.split()))
tps = ntok / dt
assert text.strip(), "generation returned empty text"
print("LOCAL_INFERENCE_OK", "text=" + repr(text[:120]),
      f"tokens={ntok} seconds={dt:.2f} tok_per_sec={tps:.2f}", flush=True)

# GATE 3: tool-call must work (harness requires OpenAI tool_calls).
tool_payload = {
    "model": MODEL_ID,
    "messages": [{"role": "user", "content": "Call the calculator tool to compute 2+2. Do not answer directly."}],
    "tools": [{"type": "function", "function": {"name": "calculator",
              "description": "Evaluate an arithmetic expression.",
              "parameters": {"type": "object", "properties": {"expr": {"type": "string"}}, "required": ["expr"]}}}],
    "max_tokens": 64, "temperature": 0,
}
t0 = time.time()
st, out = _http(BASE + "/v1/chat/completions", tool_payload, timeout=180)
dt = time.time() - t0
msg = out["choices"][0]["message"]
tool_calls = msg.get("tool_calls") or []
print("TOOL_CALL_GATE", "status=" + str(st), "time=" + f"{dt:.2f}s",
      "tool_calls=" + json.dumps(tool_calls)[:500],
      "content=" + repr((msg.get("content") or "")[:120]), flush=True)
assert tool_calls, f"TOOL_CALL_GATE FAILED: no tool_calls in response: {json.dumps(out)[:800]}"
name = tool_calls[0].get("function", {}).get("name")
assert name == "calculator", f"TOOL_CALL_GATE FAILED: expected calculator, got {name!r}"
print("TOOL_CALL_OK name=" + name, flush=True)
'''

CELL_TUNNEL = r'''
import os, re, stat, subprocess, threading, time, urllib.request

CF_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
CF_BIN = "/tmp/cloudflared"
urllib.request.urlretrieve(CF_URL, CF_BIN)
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

cf = subprocess.Popen(
    [CF_BIN, "tunnel", "--url", "http://127.0.0.1:8000"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    bufsize=1)
threading.Thread(target=_pump, args=(cf,), daemon=True).start()

for _ in range(24):
    if tunnel_url:
        break
    time.sleep(5)
assert tunnel_url, "cloudflared produced no URL in 120s"
TUNNEL_URL = tunnel_url[0]

# In-notebook DNS for trycloudflare can fail; that is a WARNING only.
# External reachability is checked by the operator from outside.
try:
    with urllib.request.urlopen(TUNNEL_URL + "/v1/models", timeout=20) as r:
        print("tunnel self-check:", r.status, flush=True)
except Exception as e:
    print("tunnel self-check unavailable inside kernel (continuing):", e,
          flush=True)

# Only now, after GPU residency + localhost inference + tunnel URL.
print("READY base_url=" + TUNNEL_URL + "/v1", flush=True)
'''

CELL_KEEPALIVE = r'''
import subprocess, time

start = time.time()
n = 0
while time.time() - start < 11 * 60 * 60:
    time.sleep(60)
    n += 1
    try:
        mem = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total",
             "--format=csv,noheader"], capture_output=True, text=True,
            timeout=10).stdout.strip().replace("\n", " | ")
    except Exception as e:
        mem = f"nvidia-smi unavailable: {e}"
    print(f"alive {n} min | GPU mem: {mem}", flush=True)
    if n % 5 == 0:
        print("TUNNEL_URL=" + TUNNEL_URL, flush=True)
print("keep-alive window ended; stop the session to close the tunnel",
      flush=True)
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
        code_cell(CELL_ENV),
        code_cell(CELL_BUILD),
        code_cell(CELL_SERVE),
        code_cell(CELL_TUNNEL),
        code_cell(CELL_KEEPALIVE),
    ],
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python",
                       "name": "python3"},
        "language_info": {"name": "python", "version": "3.11.0"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
OUT.write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("wrote", OUT)
