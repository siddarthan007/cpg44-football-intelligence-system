"""Keeps a live match: video, its start time, still pictures and the speeds shown.

The video runs on the clock: a frame that came late is shown longer, so second 12
of the file is 12 s after ``start_unix`` in the side file. It is written as .mkv,
which can still be opened if the laptop stops in the middle; ``to_mp4`` copies it
to .mp4 afterwards. The same file can be added later under Matches.
"""

from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path

import cv2

FPS = 25.0
WIDTH = 1280
STILL_EVERY_S = 15.0
MAX_STILLS = 240
MAX_FILL_S = 5.0          # a longer gap in the stream is not filled with a frozen picture


class LiveRecorder:
    def __init__(self, stem: Path):
        self.video = Path(f"{stem}.mkv")
        self.speeds = Path(f"{stem}_speeds.csv")
        self._csv = None
        self.side = Path(f"{stem}.json")
        self.stills = Path(f"{stem}_pictures")
        self._q: queue.Queue = queue.Queue(maxsize=50)
        self._t0 = None
        self._frames = 0
        self._writer = None
        self._still_at = 0.0
        self._still_n = 0
        self.lost = 0
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def add(self, frame, epoch: float) -> None:
        """One clean camera frame. Never waits: a frame is left out if the disk is behind."""
        try:
            self._q.put_nowait(("video", self._small(frame), float(epoch)))
        except queue.Full:
            self.lost += 1

    def still(self, frame) -> None:
        """The picture with boxes and names, every few seconds."""
        now = time.monotonic()
        if now - self._still_at < STILL_EVERY_S or self._still_n >= MAX_STILLS:
            return
        self._still_at = now
        try:
            self._q.put_nowait(("still", frame.copy(), time.time()))
        except queue.Full:
            pass

    def rows(self, epoch: float, players: list) -> None:
        """Position and speed of everyone, as the Live page shows them."""
        try:
            self._q.put_nowait(("rows", [(p["track_id"], p.get("player_id"), p.get("team"), p.get("x"), p.get("y"), p.get("speed_mps"), p.get("speed_error_mps")) for p in players], float(epoch)))
        except queue.Full:
            pass

    @staticmethod
    def _small(frame):
        h, w = frame.shape[:2]
        if w <= WIDTH:
            return frame.copy()
        return cv2.resize(frame, (WIDTH, round(h * WIDTH / w / 2) * 2), interpolation=cv2.INTER_AREA)

    def _work(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            kind, img, t = item
            try:
                {"video": self._video, "still": self._picture, "rows": self._rows}[kind](img, t)
            except (OSError, cv2.error) as exc:
                print(f"[record] {exc}", flush=True)

    def _video(self, img, t) -> None:
        if self._writer is None:
            h, w = img.shape[:2]
            self.video.parent.mkdir(parents=True, exist_ok=True)
            self._size = (w, h)
            self._writer = cv2.VideoWriter(str(self.video), cv2.VideoWriter_fourcc(*"mp4v"), FPS, self._size)
            self._t0 = t
            self._note()
        if (img.shape[1], img.shape[0]) != self._size:          # the phone was turned
            img = cv2.resize(img, self._size)
        want = int(round((t - self._t0) * FPS)) + 1
        if want - self._frames > MAX_FILL_S * FPS:
            want = self._frames + 1
            self._t0 = t - self._frames / FPS
            self._note(gap=True)
        for _ in range(max(0, want - self._frames)):
            self._writer.write(img)
            self._frames += 1

    def _note(self, gap: bool = False) -> None:
        rec = {"start_unix": self._t0, "fps": FPS, "size": list(self._size), "video": self.video.name}
        if gap:
            rec["after_gap"] = True
        self.side.write_text(json.dumps(rec, indent=1))

    def _rows(self, players, t) -> None:
        if self._csv is None:
            self.speeds.parent.mkdir(parents=True, exist_ok=True)
            self._csv = self.speeds.open("w", encoding="utf-8", buffering=1 << 14)
            self._csv.write("unix,track,vest,team,x_m,y_m,speed_mps,speed_error_mps\n")
        num = lambda v: "" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)
        self._csv.writelines(f"{t:.3f}," + ",".join(num(v) for v in p) + "\n" for p in players)

    def _picture(self, img, t) -> None:
        self.stills.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(self.stills / f"{time.strftime('%H%M%S', time.localtime(t))}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        self._still_n += 1

    def close(self) -> None:
        if self._thread.is_alive():
            self._q.put(None)
            self._thread.join(timeout=10)
        if self._writer is not None:
            self._writer.release()
            self._writer = None
        if self._csv is not None:
            self._csv.close()
            self._csv = None


def to_mp4(mkv: Path) -> Path:
    """The same video as .mp4, copied without encoding it again."""
    import av
    out = mkv.with_suffix(".mp4")
    if out.exists() and out.stat().st_mtime >= mkv.stat().st_mtime:
        return out
    tmp = mkv.with_suffix(".part.mp4")
    with av.open(str(mkv)) as src, av.open(str(tmp), "w") as dst:
        vs = src.streams.video[0]
        os_ = dst.add_stream_from_template(vs) if hasattr(dst, "add_stream_from_template") else dst.add_stream(template=vs)
        for pkt in src.demux(vs):
            if pkt.dts is not None:
                pkt.stream = os_
                dst.mux(pkt)
    tmp.replace(out)
    return out
