# Gemma 4 26B A4B (GGUF Q4) on Kaggle 2×T4 with a public tunnel

Status: notebook + metadata are ready and committed. **Blocker: the
16.8 GB GGUF file is not on this machine yet** (searched `D:\models`,
Downloads, WSL home — only unrelated GGUFs present). No dataset has been
created and no kernel pushed in that state; everything below runs once
the file is provided. The earlier single-GPU notebook
(`jdcguy/ledgermesh-gemma-server`) is superseded — its status is
`CANCEL_ACKNOWLEDGED`, so no GPU quota is held by it.

## Why 2×T4 (do not downgrade)

The Q4 weights file is 16.8 GB. One T4 has 16 GB total — weights alone
overflow it, before KV cache and compute buffers. The notebook therefore
requires `accelerator: GPU_T4_X2`, sets `CUDA_VISIBLE_DEVICES=0,1`, and
loads with `n_gpu_layers=-1` so llama.cpp splits all layers across both
cards (~32 GB combined). Keep `n_ctx=8192` (KV cache fits in the
remaining headroom); do not raise it without checking `nvidia-smi`
output in the run log.

## Resume commands (once the GGUF is on disk)

Prereq: Kaggle CLI 2.2.5 in WSL (`uv tool install kaggle --with six`),
token at `~/.kaggle/access_token` (mode 600; value never printed).

```bash
# 1) Stage the private dataset (file + dataset-metadata.json together).
#    Replace the path with wherever the GGUF actually is; keep the
#    filename as downloaded.
mkdir -p /tmp/gemma-ds
cp /path/to/gemma-4-26b-a4b-q4_k_m.gguf /tmp/gemma-ds/
cp kaggle/gemma-2xt4/dataset-metadata.json /tmp/gemma-ds/
kaggle datasets create -p /tmp/gemma-ds
kaggle datasets status jdcguy/ledgermesh-gemma-4-26b-q4a   # until "ready"

# 2) Push the notebook (2xT4). Rebuild first if cells changed:
python3 kaggle/gemma-2xt4/build_notebook.py
kaggle kernels push -p kaggle/gemma-2xt4

# 3) Monitor + read the tunnel URL from logs (logs work while running):
kaggle kernels status jdcguy/ledgermesh-gemma-2xt4
kaggle kernels logs jdcguy/ledgermesh-gemma-2xt4 | grep -E "TUNNEL_URL|READY|model file|rc =|alive"

# 4) Verify inference through the public tunnel:
curl -s https://<host>/v1/models
curl -s https://<host>/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"gemma-4-26b-a4b-q4","messages":[{"role":"user","content":"Reply with OK"}],"max_tokens":32}'
```

The notebook itself self-tests `GET /v1/models` through the tunnel
before printing `READY`, then holds the session ~55 minutes. Stop the
session from the Kaggle UI to close the tunnel.

## Design notes / risks

- **Server:** hand-rolled OpenAI-compatible HTTP server (stdlib
  `ThreadingHTTPServer` + `llama_cpp.Llama`) instead of
  `llama_cpp.server`, whose settings API varies across versions.
  Supports `/v1/models`, `/v1/chat/completions` (streaming SSE +
  non-streaming), `/v1/completions`, `/health`. One generation at a
  time (lock) — dev tunnel, not production throughput.
- **Install:** pip wheel index for CUDA 12.4 first; falls back to a
  source build with `GGML_CUDA=on`. Both paths print their return code.
- **Tunnel:** Cloudflare quick tunnel (`cloudflared`), no account or
  token needed, random `*.trycloudflare.com` host per run. The URL is
  printed as `TUNNEL_URL=…` in the log. ngrok would work too but needs
  an authtoken; Cloudflare needs none.
- **Security:** the tunnel is **unauthenticated** — anyone with the URL
  can call the dev server while the session lives. Treat the URL as a
  temporary secret, keep sessions short, and never put tunnel URLs or
  API tokens in this repo. The Kaggle/OpenRouter/HF tokens used during
  development arrived via chat plaintext — rotate them after use.
- **Dataset license metadata** currently says `Apache-2.0` because the
  Kaggle CLI requires a license enum value and this dataset is private.
  Correct it to the model's actual Gemma terms before any sharing or
  publishing; private/unpublished use does not change the GGUF license.
- **Mount path robustness:** the notebook globs `/kaggle/input/**/*.gguf`
  and picks the largest file, so both legacy and new Kaggle input mount
  layouts work. It asserts the file exceeds 10 GB to catch wrong inputs.
