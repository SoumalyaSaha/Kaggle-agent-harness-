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

Inputs:
  measurements/fuzz_verifier.json  (scripts/fuzz_verifier.py)
  measurements/dirty_bit.json      (scripts/measure_dirty_bit.py)
  figures/fig1_runtime.png         (measured kernel v30 gates)

Usage:
  python3 scripts/make_figures.py [--out figures] [--measurements measurements]
"""

from __future__ import annotations

import argparse
import json
import pathlib

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# fig1: runtime gates measured on Kaggle 2xT4 (kernel v30, 32k context).
TOTAL_USED_MIB = 17772
TOK_PER_SEC = 30.08
KERNEL_GATE = "Kernel v30: 2xT4, -c 32768, GGUF 16,795,999,232 B"


def fig_runtime(out: pathlib.Path) -> pathlib.Path:
  fig, ax = plt.subplots(figsize=(6.4, 3.4))
  bars = ax.bar(["2xT4 total"], [TOTAL_USED_MIB], color="#5b8ff9")
  for b, v in zip(bars, [TOTAL_USED_MIB]):
    ax.text(b.get_x() + b.get_width() / 2, v + 250, f"{v} MiB",
            ha="center", fontsize=10)
  ax.set_ylabel("GPU memory used (MiB)")
  ax.set_title(
      f"Gemma 4 26B A4B Q4 on 2xT4: {TOTAL_USED_MIB} MiB, "
      f"{TOK_PER_SEC:.2f} tok/s (32 tokens / 1.06 s)", fontsize=10)
  ax.set_ylim(0, TOTAL_USED_MIB * 1.18)
  ax.text(0.5, -0.18, KERNEL_GATE, ha="center", transform=ax.transAxes,
          fontsize=8, color="#555555")
  p = out / "fig1_runtime.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


def fig_verifier(out: pathlib.Path, meas: pathlib.Path) -> pathlib.Path:
  data = json.loads((meas / "fuzz_verifier.json").read_text(encoding="utf-8"))
  fam = data["recall_by_family"]
  names = list(fam)
  ratios = [fam[n]["detected"] / fam[n]["n"] for n in names]
  labels = [f"{n} ({fam[n]['detected']}/{fam[n]['n']})" for n in names]
  colors = ["#2ca02c" if r == 1.0 else ("#d62728" if r == 0.0 else "#ff7f0e")
            for r in ratios]
  fig, ax = plt.subplots(figsize=(6.6, 4.4))
  ax.barh(labels, ratios, color=colors)
  ax.set_xlim(0, 1.05)
  ax.set_xlabel("detected / injected")
  ax.set_title(
      f"Salted verifier fuzz: {data['faults_detected']}/{data['faults']} faults "
      f"detected (recall {data['recall']:.4f}), "
      f"{data['clean_flagged']}/{data['clean_cases']} clean flagged "
      f"(FP {data['false_positive_rate']:.3f})", fontsize=9)
  for i, r in enumerate(ratios):
    ax.text(min(r + 0.02, 1.0), i, f"{r:.2f}", va="center", fontsize=7)
  p = out / "fig2_verifier.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


def fig_dirty_bit(out: pathlib.Path, meas: pathlib.Path) -> pathlib.Path:
  d = json.loads((meas / "dirty_bit.json").read_text(encoding="utf-8"))
  names = ["wall time", "group recompute", "constraint rows"]
  cuts = [d["wall_time_cut_pct"], d["group_recompute_cut_pct"],
          d["constraint_recompute_cut_pct"]]
  fig, ax = plt.subplots(figsize=(6.4, 3.4))
  bars = ax.bar(names, cuts, color=["#5b8ff9", "#61ddaa", "#ff9c6e"])
  for b, v in zip(bars, cuts):
    ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.2f}%",
            ha="center", fontsize=9)
  ax.set_ylim(0, 112)
  ax.set_ylabel("reduction vs full recompute (%)")
  ax.set_title(
      f"Dirty-bit cache: {d['report_mismatches']} report mismatches over "
      f"{d['steps']} steps x {d['repeats']} repeats "
      f"({d['full_wall_sec']:.2f} s -> {d['cached_wall_sec']:.2f} s)",
      fontsize=9)
  p = out / "fig3_dirty_bit.png"
  fig.tight_layout()
  fig.savefig(p, dpi=160)
  plt.close(fig)
  return p


def main() -> int:
  ap = argparse.ArgumentParser()
  ap.add_argument("--out", default="figures")
  ap.add_argument("--measurements", default="measurements")
  a = ap.parse_args()
  out = pathlib.Path(a.out)
  meas = pathlib.Path(a.measurements)
  out.mkdir(parents=True, exist_ok=True)
  made = [fig_runtime(out), fig_verifier(out, meas), fig_dirty_bit(out, meas)]
  for p in made:
    print(p)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
