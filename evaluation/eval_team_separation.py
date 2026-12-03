"""Team separation accuracy against SoccerNet ground-truth sides.

For each validation clip: tracks come from the cached detections (frozen
tracker + linker settings), kit colours are read from the frames, and two
methods assign sides:

* ``frame_vote`` - previous behaviour: fit 2-means on warm-up colours, then a
  rolling per-track vote (team_assign.TeamAssigner.assign_from_color);
* ``identity_cluster`` - cluster *identities* by median kit colour with outlier
  abstention (team_assign.split_sides), used for recordings;
* ``live`` - the same split repeated every second on the live tracker's own
  numbers (team_assign.LiveSides), scored on every player in every frame from
  the third second.

Predicted identities are matched to ground-truth tracklets by majority IoU;
accuracy is computed up to the left/right label swap over players and
goalkeepers. Coverage = share of matched identities that received a side.

    PYTHONPATH=. python evaluation/eval_team_separation.py
"""

import json
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_tracking as bt  # noqa: E402
from soccer_analytics.core import PLAYER  # noqa: E402
from soccer_analytics.mot_eval import box_iou_xywh  # noqa: E402
from soccer_analytics.team_assign import LiveSides, TeamAssigner, split_sides  # noqa: E402
from soccer_analytics.tracklet_link import TrackletLinker, tracklets_from_frames  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def gt_sides(seq):
    import configparser
    info = configparser.ConfigParser()
    info.read(seq / "gameinfo.ini")
    side = {}
    for k, v in info["Sequence"].items():
        if k.startswith("trackletid_"):
            v = v.strip()
            if "team left" in v:
                side[int(k.split("_")[1])] = "L"
            elif "team right" in v:
                side[int(k.split("_")[1])] = "R"
    return side


def run(seq):
    dets, emb, warps, n = bt.load_cache(seq, "soccernet_1280")
    reid = bt.load_cache(seq, "soccernet_1280", "reid")[1]
    pf, _ = bt.run_imm(dets, n, reid, warps, use_imm=False, app_veto=0.65, app_weight=0.5)
    linked, res = bt.link(pf, dets, reid, max_gap=750, motion_gate=1.2, app_gate=0.5, interpolate_gap=20)
    ident = res.identity_of
    images = sorted((seq / "img1").glob("*.jpg"))
    ta = TeamAssigner()
    colours, warm = {}, []
    for f in range(0, n, 3):
        frame = cv2.imread(str(images[f]))
        for tid, box in pf.get(f, []):
            c = ta.shirt_color(frame, box)
            if c is not None:
                colours.setdefault(ident[tid], []).append((f, tid, c))
                if f < 120:
                    warm.append(c)
    # new: identity-level clustering
    id_cols = {i: [c for _, _, c in rows] for i, rows in colours.items()}
    new_team, _ = split_sides(id_cols, {i: PLAYER for i in id_cols})
    # old: frame-level vote keyed by raw track id, then majority per identity
    old = TeamAssigner()
    old.fit(warm)
    votes = {}
    for i, rows in colours.items():
        for f, tid, c in sorted(rows, key=lambda r: r[0]):
            t = old.assign_from_color(tid, c)
            if t:
                votes.setdefault(i, []).append(t)
    old_team = {i: Counter(v).most_common(1)[0][0] for i, v in votes.items()}
    # live: players as the live tracker numbers them, split again every second
    live, live_rows = LiveSides(), []
    per_frame = {}
    for i, rows in colours.items():
        for f, tid, c in rows:
            per_frame.setdefault(f, []).append((tid, i, c))
    for f in sorted(per_frame):
        for tid, _, c in per_frame[f]:
            live.add(tid, c, f)
        if f % 24 == 0:
            live.refit(f)
        if f >= 50:
            live_rows += [(i, live.of(tid)) for tid, i, _ in per_frame[f]]

    gt = bt.gt_for(seq)[0]
    sides = gt_sides(seq)
    overlap = {}
    for f, items in linked.items():
        if f + 1 not in gt:
            continue
        gids, gb = gt[f + 1]
        pb = bt.to_xywh([b for _, b in items])
        iou = box_iou_xywh(gb, pb)
        for j, (pid, _) in enumerate(items):
            k = int(np.argmax(iou[:, j])) if len(gids) else -1
            if k >= 0 and iou[k, j] >= 0.5:
                overlap.setdefault(int(pid), Counter())[int(gids[k])] += 1
    # linked ids are already final identities
    matched = {i: c.most_common(1)[0][0] for i, c in overlap.items()}
    out = {}
    for name, team in (("frame_vote", old_team), ("identity_cluster", new_team)):
        pairs = [(team.get(i, 0), sides.get(g)) for i, g in matched.items() if sides.get(g)]
        assigned = [(t, s) for t, s in pairs if t in (1, 2)]
        a = sum(1 for t, s in assigned if (t == 1) == (s == "L"))
        acc = max(a, len(assigned) - a) / max(1, len(assigned))
        out[name] = {"accuracy": acc, "coverage": len(assigned) / max(1, len(pairs)), "identities": len(pairs)}
    pairs = [(t, sides.get(matched.get(i))) for i, t in live_rows if sides.get(matched.get(i))]
    assigned = [(t, sd) for t, sd in pairs if t]
    a = sum(1 for t, sd in assigned if (t == 1) == (sd == "L"))
    out["live"] = {"accuracy": max(a, len(assigned) - a) / max(1, len(assigned)),
                   "coverage": len(assigned) / max(1, len(pairs)), "identities": len(pairs)}
    return out


def main():
    rows = {}
    for seq in bt.sequences("val", 0):
        rows[seq.name] = run(seq)
        print(seq.name, rows[seq.name], flush=True)
    summary = {m: {k: float(np.mean([r[m][k] for r in rows.values()])) for k in ("accuracy", "coverage")}
               for m in ("frame_vote", "identity_cluster", "live")}
    summary["per_clip"] = rows
    out = ROOT / "data" / "benchmarks" / "team_separation_val.json"
    out.write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "per_clip"}, indent=2))


if __name__ == "__main__":
    main()
