#!/usr/bin/env python3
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

"""Renders the writeup figures from measured data.

Usage:
  python3 scripts/make_figures.py [--out figures]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# fig1: runtime gates measured on Kaggle 2xT4 (kernel v17).
GPU_MIB = {"GPU 0": 8747, "GPU 1": 8389}
TOTAL_USED_MIB = 17772
TOK_PER_SEC = 29.76


def fig_runtime(out: pathlib.Path) -> pathlib.Path:
  fig, ax = plt.subplots(figsize=(6.4, 3.4))
  names = list(GPU_MIB)
  vals = [GPU_MIB[n] for n in names]
  bars = ax.bar(names, vals, color=["#5b8ff9", "#61ddaa"])
  ax.set_ylabel("GPU memory used (MiB)")
  ax.set_title(
      f"Gemma 4 26B A4B Q4 on 2xT4: {TOTAL_USED_MIB} MiB total, "
      f"{TOK_PER_SEC:.2f} tok/s at 32k context")
  for b, v in zip(bars, vals):
    ax.text(b.get_x() + b.get_width() / 2, v + 150, f"{v} MiB",
            ha="center", fontsize=9)
  ax.set_ylim(0, max(vals) * 1.18)
  p = out / "fig1_runtime.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


# fig2: verifier mutation detection from scripts/measure_verifier.py output.
DETECTED = {
    "value disagreement": True,
    "unit dimension mismatch": True,
    "constraint violation": True,
    "load over limit": True,
    "bad threshold unit": True,
    "missing entity": True,
    "duplicate locator (cross-entity)": False,
}


def fig_verifier(out: pathlib.Path) -> pathlib.Path:
  names = list(DETECTED)
  hit = [DETECTED[n] for n in names]
  fig, ax = plt.subplots(figsize=(6.4, 3.6))
  colors = ["#2ca02c" if h else "#d62728" for h in hit]
  ax.barh(names, [1] * len(names), color=colors)
  for i, (n, h) in enumerate(zip(names, hit)):
    ax.text(0.5, i, "detected" if h else "missed", va="center",
            ha="center", color="white", fontweight="bold", fontsize=9)
  ax.set_xlim(0, 1)
  ax.set_xticks([])
  ax.set_title(
      "LedgerMesh verifier on single-defect mutations: 6/7 detected, "
      "0/4 false positives on clean ledgers")
  p = out / "fig2_verifier.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


# fig3: cost vs outcome from the dev-set runs (results.json per run).
def _run_points(runs: list[pathlib.Path]) -> list[dict]:
  pts = []
  for r in runs:
    f = r / "results.json"
    if not f.exists():
      continue
    d = json.loads(f.read_text(encoding="utf-8"))
    for t in d.get("tasks", []):
      pts.append({
          "run": r.name,
          "task": t["id"],
          "score": t.get("score") or 0.0,
          "sec": t.get("seconds") or 0,
          "tin": (t.get("tokens") or {}).get("input", 0),
          "tout": (t.get("tokens") or {}).get("output", 0),
      })
  return pts


def fig_cost(out: pathlib.Path, runs: list[pathlib.Path]) -> pathlib.Path:
  pts = _run_points(runs)
  fig, ax = plt.subplots(figsize=(6.4, 3.6))
  if pts:
    xs = [p["tin"] + p["tout"] for p in pts]
    ys = [p["sec"] for p in pts]
    ax.scatter(xs, ys, s=28, color="#5b8ff9")
    for p in pts:
      ax.annotate(p["task"][:18], (p["tin"] + p["tout"], p["sec"]),
                  fontsize=6, alpha=0.7)
    ax.set_xlabel("tokens (input + output)")
    ax.set_ylabel("wall seconds")
  ax.set_title(
      f"Dev-set cost per task ({len(pts)} runs; every score measured 0.000)")
  p = out / "fig3_cost.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


def main() -> int:
  ap = argparse.ArgumentParser()
  ap.add_argument("--out", default="figures")
  ap.add_argument("--runs", nargs="*", default=[])
  a = ap.parse_args()
  out = pathlib.Path(a.out)
  out.mkdir(parents=True, exist_ok=True)
  made = [fig_runtime(out), fig_verifier(out)]
  if a.runs:
    made.append(fig_cost(out, [pathlib.Path(r) for r in a.runs]))
  for p in made:
    print(p)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
