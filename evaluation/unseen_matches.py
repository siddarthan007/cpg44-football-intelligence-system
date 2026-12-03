"""Pitch mapping on matches that were never used for training.

Each shot has a first frame marked by hand (a .yaml beside the .mp4, the same file
the Pitch page writes). Both mappings start from it: the earlier one, which chains
free homographies, and the camera model in soccer_analytics/ptz_camera.py. The
score is the share of visible pitch-line samples that lie on line pixels of that
frame, players removed. Nothing in the score knows which mapping made it.

    PYTHONPATH=. python evaluation/unseen_matches.py data/external/india_match s1_build s3_counter ...
"""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from soccer_analytics import ptz_camera as Z
from soccer_analytics.config import PitchConfig
from soccer_analytics.core import BALL
from soccer_analytics.device import resolve_device
from soccer_analytics.line_refine import refine
from soccer_analytics.pitch import calibration_meta, load_calibration
from soccer_analytics.tracker import Detector
from soccer_analytics.view import PitchHomographyTracker

ROOT = Path(__file__).resolve().parents[1]


def frames_of(path):
    cap = cv2.VideoCapture(str(path))
    while True:
        ok, f = cap.read()
        if not ok:
            return
        yield f


def share(H, X, seg_tracker, dt, blocked, size):
    if H is None:
        return np.nan
    Hi = np.linalg.inv(H)
    h = np.column_stack([X, np.ones(len(X))]) @ Hi.T
    g = H @ np.array([size[0] / 2, size[1] * 0.9, 1.0])
    side = np.sign((Hi @ (g / g[2]))[2])
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = h[:, :2] / h[:, 2:] * Z.SCALE
    uv[h[:, 2] * side <= 0] = np.nan
    v, inside = Z._sample(dt, uv)
    k = np.nonzero(inside)[0]
    inside[k] &= ~blocked[uv[k, 1].astype(int), uv[k, 0].astype(int)]
    if inside.sum() < 15:
        return np.nan
    w = seg_tracker._weights(uv)[inside]
    return float((w * (v[inside] <= Z.ON_LINE)).sum() / max(w.sum(), 1e-9))


def run(video: Path, det) -> dict:
    meta = calibration_meta(str(video.with_suffix(".yaml")))
    pc = PitchConfig.for_kind(meta["pitch_kind"], meta["pitch_length"], meta["pitch_width"])
    H0 = load_calibration(str(video.with_suffix(".yaml")), pc).H
    boxes = []
    old_H, last = [], None
    for i, f in enumerate(frames_of(video)):
        if i == 0:
            size = (f.shape[1], f.shape[0])
            old = PitchHomographyTracker(H0, f.shape[:2], pitch_length=pc.length, pitch_width=pc.width)
        d = det.detect(f)
        p = d.xyxy[d.class_id != BALL]
        boxes.append(p)
        old.update(f, p)
        if old.valid and i % 5 == 0:
            H, info = refine(f, old.H, pc)
            if info.get("accepted"):
                old.H = H
        old_H.append(old.H.copy() if old.valid else None)
    fps = cv2.VideoCapture(str(video)).get(cv2.CAP_PROP_FPS) or 25.0
    cal = Z.calibrate_clip(lambda: frames_of(video), boxes, H0, size, pc, fps)
    X, _ = Z.line_template(pc)
    ref = Z.PTZTracker(H0, (size[1], size[0]), pc)
    a, b = [], []
    for i, f in enumerate(frames_of(video)):
        dt = cv2.distanceTransform((1 - Z.line_pixels(f, boxes[i])).astype(np.uint8), cv2.DIST_L2, 3).astype(np.float32)
        bl = np.zeros(dt.shape, bool)
        for x1, y1, x2, y2 in (boxes[i] * Z.SCALE).astype(int):
            bl[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2] = True
        a.append(share(old_H[i], X, ref, dt, bl, size))
        b.append(share(cal.H[i], X, ref, dt, bl, size))
    return {"frames": len(boxes), "old": round(float(np.nanmedian(a)), 3), "new": round(float(np.nanmedian(b)), 3),
            "old_claimed_valid": round(float(np.mean([h is not None for h in old_H])), 3),
            "on_lines": cal.report["on_lines"], "withheld": cal.report["withheld"],
            "camera_position_m": cal.report["camera_position_m"]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("shots", nargs="+")
    p.add_argument("--names", default="")
    p.add_argument("--match", default="")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    dev = resolve_device("")
    det = Detector(str(ROOT / "runs/detect/soccernet/weights/best.pt"), device=dev.device, half=dev.half_ok, person_conf=0.3, fast=True)
    names = a.names.split(",") if a.names else a.shots
    rows = []
    for s, n in zip(a.shots, names):
        r = run(a.folder / f"{s}.mp4", det)
        rows.append({"name": n, **r})
        print(n, r, flush=True)
    out = {"match": a.match, "shots": rows, "frames": sum(r["frames"] for r in rows),
           "frames_on_lines": sum(r["on_lines"] for r in rows), "withheld": sum(r["withheld"] for r in rows)}
    if a.out:
        a.out.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    sys.exit(main())
