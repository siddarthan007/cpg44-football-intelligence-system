"""Open any recording a phone or a website may produce.

The video library here reads H.264 and VP9 but not every newer format (AV1 and
some HEVC files fail with empty frames). Such a file is converted once to H.264
with ffmpeg, kept in ``data/cache/video`` and used in its place.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import cv2

CACHE = Path(__file__).resolve().parents[1] / "data" / "cache" / "video"


def readable(path: str) -> bool:
    cap = cv2.VideoCapture(str(path))
    ok, frame = cap.read() if cap.isOpened() else (False, None)
    cap.release()
    return bool(ok and frame is not None)


def usable(path: str) -> str:
    """The same file, or a converted copy when it cannot be read as it is."""
    p = Path(path)
    if not p.is_file() or readable(str(p)):
        return str(path)
    if shutil.which("ffmpeg") is None:
        raise ValueError("this video format cannot be read here; save it as H.264 mp4")
    st = p.stat()
    tag = hashlib.sha1(f"{p.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:12]
    out = CACHE / f"{p.stem[:40]}-{tag}.mp4"
    if not out.is_file():
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part.mp4")
        run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-an", "-c:v", "libx264", "-preset", "veryfast",
                              "-crf", "17", "-pix_fmt", "yuv420p", str(tmp)], capture_output=True, text=True)
        if run.returncode or not readable(str(tmp)):
            tmp.unlink(missing_ok=True)
            raise ValueError("this file could not be read as a video")
        tmp.replace(out)
    return str(out)
