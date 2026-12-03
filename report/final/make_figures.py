"""Draws every result graph in the report from the saved measurements.

    python report/final/make_figures.py
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
B, OUT = ROOT / "data" / "benchmarks", Path(__file__).parent / "figures"
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral"], "font.size": 11, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.grid": True, "grid.color": "#e3e7e5", "axes.axisbelow": True, "figure.dpi": 300})
G, GREY, RED, GOLD, BLUE = "#0f5c46", "#b5bfba", "#d8522b", "#d9a520", "#1f55b5"
load = lambda n: json.loads((B / n).read_text())


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / f"{name}.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


def label(ax, bars, fmt="{:.1f}"):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(b.get_height()), ha="center", va="bottom", fontsize=9)


t = load("tracking_test_soccernet_1280.json")["tracking"]
fig, ax = plt.subplots(figsize=(6.4, 3.1)); rows = [("DeepSORT", 36.7), ("FairMOT", 43.9), ("ByteTrack", 47.2), ("ByteTrack on our detections", t["bytetrack (production)"]["HOTA"] * 100), ("FairMOT fine-tuned", 57.9), ("This work, online", t["imm-eiou+cmc+reid"]["HOTA"] * 100), ("This work, with linking", t["imm-eiou+cmc+reid +link"]["HOTA"] * 100)]
b = ax.barh([r[0] for r in rows], [r[1] for r in rows], color=[GREY, GREY, GREY, "#7fb59f", GREY, "#3d8a70", G])
for r, q in zip(rows, b): ax.text(r[1] + 0.8, q.get_y() + q.get_height() / 2, f"{r[1]:.1f}", va="center", fontsize=9)
ax.set_xlabel("HOTA (%)"); ax.set_xlim(0, 82); ax.grid(axis="y", visible=False); save(fig, "tracking_comparison")

m = load("load_models.json"); cols = [G, RED, GREY, GOLD]
fig, axs = plt.subplots(1, 2, figsize=(6.6, 3.1))
for ax, part, title in zip(axs, ("injury", "soreness"), ("Injury (unseen athletes)", "Soreness (next season)")):
    for (n, v), c in zip(sorted(m[part]["models"].items(), key=lambda kv: -kv[1]["auc"]), cols):
        q = np.array(v["roc"]); ax.plot(q[:, 0], q[:, 1], color=c, lw=1.6, label=f"{n[0].upper() + n[1:]} ({v['auc']:.3f})")
    ax.plot([0, 1], [0, 1], ls="--", color="#888", lw=0.8); ax.set_title(title, fontsize=11); ax.set_xlabel("False positive rate"); ax.legend(frameon=False, fontsize=7.6, loc="lower right")
axs[0].set_ylabel("True positive rate"); save(fig, "load_roc")

fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.8))
for ax, part, title in zip(axs, ("injury", "soreness"), ("Injury", "Soreness")):
    q = m[part]["reliability"]; a = [k["predicted"] * 100 for k in q]; o = [k["observed"] * 100 for k in q]; top = max(a + o) * 1.1
    ax.plot([0, top], [0, top], ls="--", color="#888", lw=0.8); ax.plot(a, o, "o-", color=G); ax.set_title(title, fontsize=11); ax.set_xlabel("Predicted probability (%)")
axs[0].set_ylabel("Observed frequency (%)"); save(fig, "load_reliability")

from_names = {"effort7": "Effort, 7 days", "rest7": "Rest days", "sprint7": "Sprinting, 7 days", "fast3": "Fast running, 3 days", "sprint3": "Sprinting, 3 days", "fast7": "Fast running, 7 days", "km7": "Distance, 7 days", "monotony": "Monotony", "km1": "Distance, 1 day", "effort1": "Effort, 1 day", "fast1": "Fast running, 1 day", "longest": "Longest day", "sessions7": "Sessions, 7 days", "last3_share": "Share in last 3 days", "km3": "Distance, 3 days", "sessions1": "Sessions, 1 day"}
imp = list(m["injury"]["importance"].items())[:10][::-1]
fig, ax = plt.subplots(figsize=(6.0, 3.1)); ax.barh([from_names[k] for k, _ in imp], [v * 100 for _, v in imp], color=G); ax.set_xlabel("Share of split gain (%)"); ax.grid(axis="y", visible=False); save(fig, "injury_importance")

w = json.loads((ROOT / "models" / "pass_length.json").read_text()); x = np.linspace(3, 50, 200); z = w["intercept"] + w["length"] * x + w["length2_per_100"] * x * x / 100
fig, ax = plt.subplots(figsize=(5.4, 2.8)); ax.plot(x, 100 / (1 + np.exp(-z)), color=G, label="Fitted model"); ax.scatter([(k["from"] + k["to"]) / 2 for k in w["bins"]], [k["observed"] * 100 for k in w["bins"]], s=[20 + k["n"] / 12 for k in w["bins"]], color=GOLD, zorder=3, label="Held-out matches")
ax.set_xlabel("Pass length (m)"); ax.set_ylabel("Completion (%)"); ax.set_ylim(40, 100); ax.legend(frameon=False); save(fig, "pass_curve")
print(sorted(f.name for f in OUT.glob("*.png")))
