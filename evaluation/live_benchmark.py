"""How well and how fast does the live tracker follow a match as it happens?

A recording is played as a camera: a frame exists only at its own moment, and a
tracker that is still busy misses the frames that pass meanwhile. Two scores are
given, both against the SoccerNet ground truth.

* ``processed``  frames the tracker did process
* ``streaming``  every frame of the video, each answered with the newest result
                 that was ready at that moment. Old boxes on a moving player lose
                 overlap, so being late costs accuracy, which a coach would see
                 as boxes trailing behind the players (the idea of Li, Wang and
                 Ramanan, "Towards Streaming Perception", ECCV 2020).

    PYTHONPATH=. python evaluation/live_benchmark.py --weights <detector> --clips 9
    PYTHONPATH=. python evaluation/live_benchmark.py --video clip.mp4 --calibration clip.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_tracking as bt  # noqa: E402
from soccer_analytics import realtime  # noqa: E402
from soccer_analytics.config import PipelineConfig  # noqa: E402
from soccer_analytics.mot_eval import combine, evaluate  # noqa: E402
from soccer_analytics.view import ViewTransformer  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class PlayedCamera:
    """Frames of a recording, each available from its own moment until the next."""

    def __init__(self, frames, fps=25.0, loops=1):
        self.frames, self.fps = frames, fps
        self.n = len(frames)
        self.t0 = None
        self.last = -1
        self.missed = self.skipped = 0
        self.delivered = []
        self.last_frame_epoch = self.last_frame_mono = 0.0
        self.warm, self.ended = True, False
        h, w = cv2.imdecode(frames[0], cv2.IMREAD_COLOR).shape[:2]
        self.w, self.h = w, h

    def isOpened(self):
        return not self.ended

    def get(self, prop):
        return {cv2.CAP_PROP_FRAME_WIDTH: self.w, cv2.CAP_PROP_FRAME_HEIGHT: self.h, cv2.CAP_PROP_FPS: self.fps}.get(prop, 0.0)

    def set(self, *_):
        return True

    def start(self):
        """Decode on its own thread, as a camera reader does."""
        self.t0 = time.monotonic() + 0.2
        self.cond = threading.Condition()
        self.slot = None

        def work():
            for k in range(self.n):
                wait = self.t0 + k / self.fps - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                elif wait < -1.0 / self.fps:
                    self.skipped += 1
                    continue                       # the camera itself never waits
                frame = cv2.imdecode(self.frames[k], cv2.IMREAD_COLOR)
                with self.cond:
                    self.slot = (k, frame)
                    self.cond.notify_all()
            with self.cond:
                self.ended = True
                self.cond.notify_all()
        threading.Thread(target=work, daemon=True).start()

    def read(self):
        if self.warm:                       # colour warm-up: the first frames, untimed
            self.last += 1
            if self.last < 40 and self.last < self.n:
                return True, cv2.imdecode(self.frames[self.last], cv2.IMREAD_COLOR)
            return False, None
        if self.t0 is None:
            self.last = -1
            self.start()
        with self.cond:
            self.cond.wait_for(lambda: (self.slot and self.slot[0] > self.last) or self.ended, timeout=2.0)
            if not self.slot or self.slot[0] <= self.last:
                return False, None
            k, frame = self.slot
        self.missed += k - self.last - 1
        self.last = k
        self.last_frame_mono = self.t0 + k / self.fps
        self.last_frame_epoch = time.time() - (time.monotonic() - self.last_frame_mono)
        self.delivered.append(k)
        return True, frame

    def release(self):
        pass


_detector = []


def run_clip(frames, args, view, cfg, fps, camera="auto", k1=0.0):
    cam = PlayedCamera(frames, fps)
    rt = realtime.RealtimePipeline(cfg, view, dashboard=False, warmup=40, product_api="")
    _detector[:] = _detector or [rt.detector]
    rt.detector = _detector[0]                 # one detector for all clips
    rt.camera_mode, rt.lens_k1 = camera, k1
    out, done = {}, {}
    warm = rt._warmup

    def warmup(cap, rewind=True):
        warm(cap, rewind=False)
        cam.warm = False
    rt._warmup = warmup

    def on_frame(ids, boxes, teams):
        k = int(round((rt.frame_mono - cam.t0) * fps))
        out[k] = (list(ids), np.asarray(boxes, float).reshape(-1, 4).copy(), dict(teams))
        done[k] = time.monotonic() - cam.t0
    rt.on_frame = on_frame
    realtime.LatestFrameCapture = lambda src: cam
    t = time.time()
    rt.run("played://camera")
    wall = time.time() - t
    late = [done[k] - k / fps for k in done]
    return rt, cam, out, done, {"frames": len(frames), "processed": len(out), "camera_frames": len(cam.delivered), "decoder_skipped": cam.skipped, "fps": round(len(out) / (len(frames) / fps), 2),
                                "wall_s": round(wall, 1),
                                "latency_ms": {"p50": round(1000 * float(np.median(late)), 1), "p95": round(1000 * float(np.percentile(late, 95)), 1)},
                                "stages": rt.profiler.summary()}


def xywh(boxes):
    b = boxes.copy()
    b[:, 2:] -= b[:, :2]
    return b


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--weights", default=str(ROOT / "runs/detect/soccernet/weights/best.pt"))
    p.add_argument("--imgsz", type=int, default=1280)
    p.add_argument("--clips", type=int, default=9)
    p.add_argument("--video")
    p.add_argument("--calibration")
    p.add_argument("--seconds", type=float, default=0)
    p.add_argument("--fps", type=float, default=25.0)
    p.add_argument("--out", default="")
    p.add_argument("--tag", default="live")
    a = p.parse_args()
    cfg = PipelineConfig(weights=a.weights, conf=0.3, imgsz=a.imgsz, device="", tracker="imm")
    rows = {}
    if a.video:
        cap = cv2.VideoCapture(a.video)
        fps = cap.get(cv2.CAP_PROP_FPS) or a.fps
        frames = []
        while True:
            ok, f = cap.read()
            if not ok or (a.seconds and len(frames) >= a.seconds * fps):
                break
            frames.append(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 95])[1])
        view, camera, k1 = ViewTransformer(), "auto", 0.0
        if a.calibration:
            from soccer_analytics.config import PitchConfig
            from soccer_analytics.pitch import calibration_meta, load_calibration
            m = calibration_meta(a.calibration)
            cfg.pitch = PitchConfig.for_kind(m["pitch_kind"], m["pitch_length"], m["pitch_width"])
            view, camera, k1 = load_calibration(a.calibration, cfg.pitch), m["camera"], m["k1"]
        rt, cam, out, done, info = run_clip(frames, a, view, cfg, fps, camera, k1)
        info["calibration"] = rt._calibration_quality
        rows[Path(a.video).stem] = info
        print(json.dumps(info, indent=1))
    else:
        ev_p, ev_s = [], []
        for seq in bt.sequences("val", a.clips):
            files = sorted((seq / "img1").glob("*.jpg"))
            if a.seconds:
                files = files[:int(a.seconds * a.fps)]
            frames = [np.fromfile(str(f), np.uint8) for f in files]
            gt, _, _ = bt.gt_for(seq)
            gt = {f: v for f, v in gt.items() if f <= len(files)}
            rt, cam, out, done, info = run_clip(frames, a, ViewTransformer(), cfg, a.fps)
            proc = {k + 1: (np.asarray(ids, int), xywh(b)) for k, (ids, b, _) in out.items() if len(ids)}
            keys = sorted(out)
            stream, j = {}, -1
            for f in range(len(files)):
                at = f / a.fps + 1e-6
                # newest result that was ready when this frame was on screen (one frame of display time)
                best = None
                for k in keys:
                    if k > f:
                        break
                    if done[k] <= at + 1.0 / a.fps:
                        best = k
                if best is not None and len(out[best][0]):
                    stream[f + 1] = (np.asarray(out[best][0], int), xywh(out[best][1]))
            rp = evaluate({f: v for f, v in gt.items() if f - 1 in out}, proc)
            rs = evaluate(gt, stream)
            ev_p.append(rp)
            ev_s.append(rs)
            info["streaming"] = {k: round(float(rs[k]), 4) for k in ("HOTA", "IDF1", "MOTA")}
            info["processed_score"] = {k: round(float(rp[k]), 4) for k in ("HOTA", "IDF1", "MOTA")}
            rows[seq.name] = info
            print(seq.name, info["fps"], "fps", info["camera_frames"], "read", info["decoder_skipped"], "skipped by decoder; first", sorted(out)[:3], info["latency_ms"], "streaming", info["streaming"], "processed", info["processed_score"], flush=True)
        cp, cs = combine(ev_p), combine(ev_s)
        rows["all"] = {"fps": round(float(np.mean([r["fps"] for k, r in rows.items()])), 2),
                       "latency_p50_ms": round(float(np.median([r["latency_ms"]["p50"] for r in rows.values() if "latency_ms" in r])), 1),
                       "latency_p95_ms": round(float(np.median([r["latency_ms"]["p95"] for r in rows.values() if "latency_ms" in r])), 1),
                       "streaming": {k: round(float(cs[k]), 4) for k in ("HOTA", "AssA", "DetA", "IDF1", "MOTA", "IDSW")},
                       "processed": {k: round(float(cp[k]), 4) for k in ("HOTA", "AssA", "DetA", "IDF1", "MOTA", "IDSW")}}
        stages = {}
        for r in rows.values():
            for s, v in r.get("stages", {}).items():
                stages.setdefault(s, []).append(v["p50_ms"])
        rows["all"]["stages_p50_ms"] = {s: round(float(np.median(v)), 2) for s, v in stages.items()}
        print(json.dumps(rows["all"], indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
