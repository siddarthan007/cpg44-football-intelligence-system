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
                     "axes.spines.right": False, "axes.grid": True, "grid.color": "#e3e7e5", "axes.axisbelow": True, "figure.dpi": 200})
G, GREY, RED, GOLD, BLUE = "#0f5c46", "#b5bfba", "#d8522b", "#d9a520", "#1f55b5"
load = lambda n: json.loads((B / n).read_text())


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / f"{name}.png", bbox_inches="tight")
    plt.close(fig)


def label(ax, bars, fmt="{:.1f}"):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height(), fmt.format(b.get_height()), ha="center", va="bottom", fontsize=9)


t = load("tracking_test_soccernet_1280.json")["tracking"]
names = [("bytetrack (production)", "ByteTrack"), ("imm-eiou+cmc+hist", "EIoU + CMC\n+ colour"), ("imm-eiou+cmc+reid", "EIoU + CMC\n+ ReID"), ("imm-eiou+cmc+reid +link", "EIoU + CMC +\nReID + linking")]
fig, ax = plt.subplots(figsize=(6.6, 3.3)); x = np.arange(len(names))
for i, (k, c) in enumerate([("HOTA", G), ("AssA", GOLD), ("IDF1", BLUE)]):
    label(ax, ax.bar(x + (i - 1) * 0.27, [t[n][k] * 100 for n, _ in names], 0.25, color=c, label=k))
ax.set_xticks(x, [n for _, n in names]); ax.set_ylabel("score (%)"); ax.set_ylim(0, 100); ax.legend(ncol=3, loc="upper left", frameon=False); save(fig, "tracking_scores")

fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.7))
label(axs[0], axs[0].bar([n.replace("\n", " ") for _, n in names], [t[n]["IDSW"] for n, _ in names], color=[GREY, GREY, GREY, G]), "{:.0f}"); axs[0].set_title("Identity switches", fontsize=11)
label(axs[1], axs[1].bar([n for _, n in names], [t[n]["pred_ids"] for n, _ in names], color=[GREY, GREY, GREY, G]), "{:.0f}"); axs[1].axhline(1146, color=RED, ls="--", lw=1.2); axs[1].text(-0.4, 1200, "true 1,146", color=RED, fontsize=9); axs[1].set_title("Identities created", fontsize=11)
for a in axs: a.set_xticks(range(4), ["ByteTrack", "colour", "ReID", "ReID +\nlinking"], fontsize=9)
save(fig, "tracking_identity")

fig, ax = plt.subplots(figsize=(6.2, 2.9)); rows = [("DeepSORT", 36.7), ("FairMOT", 43.9), ("ByteTrack", 47.2), ("ByteTrack, our detector", t["bytetrack (production)"]["HOTA"] * 100), ("FairMOT fine-tuned", 57.9), ("This work, online", t["imm-eiou+cmc+reid"]["HOTA"] * 100), ("This work, with linking", t["imm-eiou+cmc+reid +link"]["HOTA"] * 100)]
b = ax.barh([r[0] for r in rows], [r[1] for r in rows], color=[GREY, GREY, GREY, "#7fb59f", GREY, "#3d8a70", G])
for r, q in zip(rows, b): ax.text(r[1] + 0.8, q.get_y() + q.get_height() / 2, f"{r[1]:.1f}", va="center", fontsize=9)
ax.set_xlabel("HOTA on the SoccerNet-Tracking test set (%)"); ax.set_xlim(0, 80); ax.grid(axis="y", visible=False); save(fig, "tracking_comparison")

d = load("detector_compare.json"); cls = ["player", "goalkeeper", "referee", "ball"]
fig, ax = plt.subplots(figsize=(6.2, 2.8)); x = np.arange(4)
for i, (k, n, c) in enumerate([("yolov8m soccernet (previous best)", "YOLOv8m, 1280 px", G), ("yolo26s-p2 soccernet", "YOLO26s-P2, 1920 px", GOLD)]):
    label(ax, ax.bar(x + (i - 0.5) * 0.36, [d[k]["per_class"][c2]["ap50"] * 100 for c2 in cls], 0.34, color=c, label=n))
ax.set_xticks(x, [c.capitalize() for c in cls]); ax.set_ylabel("AP$_{50}$ (%)"); ax.set_ylim(0, 112); ax.legend(frameon=False, ncol=2, loc="upper right"); save(fig, "detector_ap")

r, s, bl = load("reid_val.json"), load("team_separation_val.json"), load("tracking_test_soccernet_1280.json")["ball"]
fig, ax = plt.subplots(figsize=(6.2, 2.8)); lab = ["Re-identification\nmAP", "Re-identification\nrank-1", "Side\nassignment", "Ball located\nF1"]
before = [r["colour_histogram"]["mAP"], r["colour_histogram"]["rank1"], s["frame_vote"]["accuracy"], bl["top1>=0.1 (production)"]["f1"]]; after = [r["reid_r18"]["mAP"], r["reid_r18"]["rank1"], s["identity_cluster"]["accuracy"], bl["dp-path"]["f1"]]
x = np.arange(4); label(ax, ax.bar(x - 0.18, np.array(before) * 100, 0.34, color=GREY, label="baseline")); label(ax, ax.bar(x + 0.18, np.array(after) * 100, 0.34, color=G, label="this work"))
ax.set_xticks(x, lab); ax.set_ylim(0, 118); ax.set_ylabel("%"); ax.legend(frameon=False, ncol=2, loc="upper left"); save(fig, "identity_components")

p = load("physics_synthetic.json")["ball3d_monocular"]; px = [0.5, 1, 2, 3]
fig, ax = plt.subplots(figsize=(5.4, 2.8)); ax.plot(px, [p[f"noise_{q:.1f}px"]["ground_homography_error_m"] for q in px], "o--", color=GREY, label="ground projection"); ax.plot(px, [p[f"noise_{q:.1f}px"]["median_3d_error_m"] for q in px], "o-", color=G, label="flight fit (median)"); ax.plot(px, [p[f"noise_{q:.1f}px"]["mean_3d_error_m"] for q in px], "s-", color=GOLD, label="flight fit (mean)")
ax.set_xlabel("error of the ball in the image (pixels)"); ax.set_ylabel("3D error (m)"); ax.set_ylim(0, 6); ax.legend(frameon=False, fontsize=9); save(fig, "ball3d_error")

m = load("load_models.json"); cols = [G, RED, GREY, GOLD]
fig, axs = plt.subplots(1, 2, figsize=(6.6, 3.1))
for ax, part, title in zip(axs, ("injury", "soreness"), ("Injury (unseen athletes)", "Soreness (next season)")):
    for (n, v), c in zip(sorted(m[part]["models"].items(), key=lambda kv: -kv[1]["auc"]), cols):
        q = np.array(v["roc"]); ax.plot(q[:, 0], q[:, 1], color=c, lw=1.6, label=f"{n} ({v['auc']:.3f})")
    ax.plot([0, 1], [0, 1], ls="--", color="#888", lw=0.8); ax.set_title(title, fontsize=11); ax.set_xlabel("false positive rate"); ax.legend(frameon=False, fontsize=7.6, loc="lower right")
axs[0].set_ylabel("true positive rate"); save(fig, "load_roc")

fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.8))
for ax, part, title in zip(axs, ("injury", "soreness"), ("Injury", "Soreness")):
    q = m[part]["reliability"]; a = [k["predicted"] * 100 for k in q]; o = [k["observed"] * 100 for k in q]; top = max(a + o) * 1.1
    ax.plot([0, top], [0, top], ls="--", color="#888", lw=0.8); ax.plot(a, o, "o-", color=G); ax.set_title(title, fontsize=11); ax.set_xlabel("predicted chance (%)")
axs[0].set_ylabel("observed (%)"); save(fig, "load_reliability")

from_names = {"effort7": "effort, 7 days", "rest7": "rest days", "sprint7": "sprinting, 7 days", "fast3": "fast running, 3 days", "sprint3": "sprinting, 3 days", "fast7": "fast running, 7 days", "km7": "distance, 7 days", "monotony": "sameness of days", "km1": "distance, 1 day", "effort1": "effort, 1 day", "fast1": "fast running, 1 day", "longest": "longest day", "sessions7": "sessions, 7 days", "last3_share": "share in last 3 days", "km3": "distance, 3 days", "sessions1": "sessions, 1 day"}
imp = list(m["injury"]["importance"].items())[:10][::-1]
fig, ax = plt.subplots(figsize=(5.4, 3)); ax.barh([from_names[k] for k, _ in imp], [v * 100 for _, v in imp], color=G); ax.set_xlabel("share of split gain (%)"); ax.grid(axis="y", visible=False); save(fig, "injury_importance")

w = json.loads((ROOT / "models" / "pass_length.json").read_text()); x = np.linspace(3, 50, 200); z = w["intercept"] + w["length"] * x + w["length2_per_100"] * x * x / 100
fig, ax = plt.subplots(figsize=(5.4, 2.8)); ax.plot(x, 100 / (1 + np.exp(-z)), color=G, label="fitted curve"); ax.scatter([(k["from"] + k["to"]) / 2 for k in w["bins"]], [k["observed"] * 100 for k in w["bins"]], s=[20 + k["n"] / 12 for k in w["bins"]], color=GOLD, zorder=3, label="held-out matches")
ax.set_xlabel("pass length (m)"); ax.set_ylabel("completed (%)"); ax.set_ylim(40, 100); ax.legend(frameon=False); save(fig, "pass_curve")

e = load("physics_synthetic.json")["ecg_heart_rate"]; v0, v1 = load("vest_recorded_sessions.json"), load("vest_delivery_now.json")
fig, axs = plt.subplots(1, 3, figsize=(6.8, 2.6))
label(axs[0], axs[0].bar(["peak\ncounting", "this work"], [e["naive_peak_mae_bpm"], e["hr_mae_bpm"]], color=[GREY, G]), "{:.2f}"); axs[0].set_title("Heart-rate error (bpm)", fontsize=10)
label(axs[1], axs[1].bar(["August", "November"], [v0["imu_completeness_median"] * 100, v1["imu_completeness_median"] * 100], color=[GREY, G]), "{:.0f}"); axs[1].set_title("Motion samples arriving (%)", fontsize=10)
label(axs[2], axs[2].bar(["August", "November"], [v0["transport_delay_ms_p50_median"] / 1000, v1["transport_delay_ms_p50"] / 1000], color=[GREY, G]), "{:.2f}"); axs[2].set_yscale("log"); axs[2].set_title("Median delay (s, log)", fontsize=10)
save(fig, "vest_signals")
print(sorted(f.name for f in OUT.glob("*.png")))
