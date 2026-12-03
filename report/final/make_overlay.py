"""Draws the fitted pitch on three frames of a SoccerNet clip (calibration figure).

    python report/final/make_overlay.py        (from the repository root)
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from soccer_analytics.config import PitchConfig                        # noqa: E402
from soccer_analytics.pitch import load_calibration                    # noqa: E402
from soccer_analytics.ptz_camera import PTZTracker, line_template, project  # noqa: E402

CLIP, CAL = ROOT / "demo/clips/SNMOT-074_750f.mp4", ROOT / "demo/calib/SNMOT-074.yaml"
PICK = (0, 420, 740)


def main():
    pc = PitchConfig()
    cal = yaml.safe_load(CAL.read_text())
    cap = cv2.VideoCapture(str(CLIP))
    ok, frame = cap.read()
    tr = PTZTracker(load_calibration(str(CAL), pc).H, frame.shape[:2], pc, 25.0, np.asarray(cal["camera_position"], float))
    pts, seg = line_template(pc, 0.25)
    out, i = [], 0
    while ok:
        pose = tr.update(frame, None)
        if i in PICK:
            h, w = frame.shape[:2]
            uv = project(pose, tr.C, (w, h), pts)
            img = frame.copy()
            for s in np.unique(seg):
                q = uv[seg == s]
                for a, b in zip(q[:-1], q[1:]):
                    if np.isfinite(a).all() and np.isfinite(b).all() and -300 < a[0] < w + 300 and -300 < b[0] < w + 300 and -300 < a[1] < h + 300 and -300 < b[1] < h + 300:
                        cv2.line(img, tuple(int(v) for v in a), tuple(int(v) for v in b), (0, 220, 255), 3, cv2.LINE_AA)
            out.append(cv2.resize(img, (900, int(900 * h / w)), interpolation=cv2.INTER_AREA))
            print(i, round(pose.share, 2))
        i += 1
        ok, frame = cap.read()
    gap = np.full((out[0].shape[0], 14, 3), 255, np.uint8)
    cv2.imwrite(str(ROOT / "report/final/figures/pitch_overlay.jpg"), np.hstack([out[0], gap, out[1], gap, out[2]]), [cv2.IMWRITE_JPEG_QUALITY, 92])


if __name__ == "__main__":
    main()
