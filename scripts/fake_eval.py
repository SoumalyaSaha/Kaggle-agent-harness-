"""Synthetic fake evaluator for local harness dev runs (no Docker/PLE).

Speaks the serve protocol against a locally started serve.py, executes
exec/read_file/write_file in a scratch directory, and feeds one fixed
synthetic instruction (bearing-pressure check that exercises the ledger:
same quantity in kPa and psi, one hard constraint). Prints a SUMMARY
JSON line. Dev tooling only -- this is not a benchmark task and any
numbers from it are not scores.
"""

import asyncio
import base64
import json
import pathlib
import subprocess

WORKDIR = pathlib.Path("/tmp/lm-fake/app")
PORT = 18765
URL = f"ws://127.0.0.1:{PORT}"
INSTRUCTION = (
    "Work in the working directory. First read inputs.md. It gives a load, "
    "a footing area, and an allowable bearing pressure.\n"
    "1) Write calc.py that computes bearing demand = load/area in kPa "
    "(with code, not by hand) and checks it against the allowable.\n"
    "2) Write report.md stating the bearing demand in both kPa and psi "
    "(converted with code), the allowable pressure, and PASS/FAIL.\n"
    "Keep every number consistent across files: the same quantity in "
    "different units must agree after conversion.\n"
    "3) Before finishing, call verify_ledger with a ledger containing "
    "mentions for bearing demand and allowable pressure for each file "
    "they appear in (shared entity keys), plus a hard constraint that "
    "bearing demand <= allowable. Fix anything it reports, call it "
    "again, and only then finish with a short summary."
)

counts: dict[str, int] = {}
logs: list[str] = []


def resolve(path: str) -> pathlib.Path:
    p = pathlib.Path(path)
    return p if p.is_absolute() else WORKDIR / p


async def handle(msg: dict) -> dict | None:
    kind = msg.get("type")
    rid = msg.get("id")
    counts[kind] = counts.get(kind, 0) + 1
    if kind == "log":
        logs.append(str(msg.get("text", ""))[:300])
        return None
    if kind in ("usage", "done", "error"):
        return None
    if kind == "exec":
        cmd = str(msg.get("command", ""))
        timeout = int(msg.get("timeout_sec") or 120)
        try:
            proc = subprocess.run(
                ["bash", "-c", cmd], cwd=str(WORKDIR), timeout=timeout,
                capture_output=True, text=True,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            return {"type": "result", "id": rid, "exit_code": proc.returncode,
                    "output": out[:100000], "truncated": len(out) > 100000,
                    "timed_out": False}
        except subprocess.TimeoutExpired:
            return {"type": "result", "id": rid, "exit_code": 124,
                    "output": "", "truncated": False, "timed_out": True}
    if kind == "read_file":
        p = resolve(str(msg.get("path", "")))
        if not p.is_file():
            return {"type": "result", "id": rid, "ok": False,
                    "error": f"no such file: {msg.get('path')}"}
        data = p.read_bytes()
        return {"type": "result", "id": rid, "ok": True,
                "content_b64": base64.b64encode(data).decode(),
                "size": len(data), "truncated": False}
    if kind == "write_file":
        p = resolve(str(msg.get("path", "")))
        p.parent.mkdir(parents=True, exist_ok=True)
        data = base64.b64decode(msg.get("content_b64") or "")
        mode = "ab" if msg.get("append") else "wb"
        with open(p, mode) as fh:
            fh.write(data)
        return {"type": "result", "id": rid, "ok": True,
                "size": p.stat().st_size}
    return {"type": "result", "id": rid, "ok": False,
            "error": f"fake evaluator: unsupported request {kind!r}"}


async def main():
    import websockets

    task = {
        "type": "task", "protocol": 1, "session": "lm-fake-1",
        "instruction": INSTRUCTION, "workdir": str(WORKDIR),
        "limits": {"agent_timeout_sec": 900, "exec_timeout_sec": 120,
                   "max_output_bytes": 100000, "max_write_bytes": 10000000},
        "mcp_servers": [],
    }
    final = ""
    async with websockets.connect(URL, max_size=16 * 2**20) as ws:
        await ws.send(json.dumps(task))
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=960)
            except asyncio.TimeoutError:
                break
            msg = json.loads(raw)
            if msg.get("type") == "done":
                counts["done"] = counts.get("done", 0) + 1
                final = str(msg.get("final_message", ""))
                break
            if msg.get("type") == "error":
                counts["error"] = counts.get("error", 0) + 1
                final = f"ERROR: {msg.get('message')}"
                break
            reply = await handle(msg)
            if reply is not None:
                await ws.send(json.dumps(reply))
    verify_logs = [ln for ln in logs if "verify_ledger" in ln]
    gate_logs = [ln for ln in logs if "done-gate" in ln]
    files = sorted(
        str(p.relative_to(WORKDIR)) for p in WORKDIR.rglob("*") if p.is_file()
    )
    print("SUMMARY " + json.dumps({
        "counts": counts, "files": files,
        "verify_ledger_log_lines": len(verify_logs),
        "done_gate_log_lines": len(gate_logs),
        "final_message_chars": len(final),
        "final_preview": final[:400],
    }))


if __name__ == "__main__":
    asyncio.run(main())
