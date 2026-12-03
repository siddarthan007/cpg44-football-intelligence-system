"""The pitch found by walking its corners with the vest.

A GPS fix is good to two or three metres, so a free four-point mapping would
bend the pitch to fit that error. The pitch is a rectangle of known size and
GPS is already in metres, so only where it lies and which way it points are
fitted: three numbers from eight readings, by least squares (Kabsch 1976).
What is left over shows how well the corners were marked.
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence

import numpy as np

M_PER_DEG = 111_320.0
ORDER = ["near left", "near right", "far right", "far left"]      # seen from the touchline the coach stands on


def _metres(points: Sequence[Sequence[float]], lat0: float, lon0: float) -> np.ndarray:
    k = math.cos(math.radians(lat0))
    return np.array([[(lon - lon0) * M_PER_DEG * k, (lat - lat0) * M_PER_DEG] for lat, lon in points])


def fit(corners: List[Dict[str, float]], length: float, width: float) -> dict:
    """corners in ORDER, each {lat, lon}. Pitch x runs along the length, y from the far side to the near side."""
    if len(corners) != 4:
        raise ValueError("four corners are needed")
    if not (20 <= length <= 130 and 10 <= width <= 100):
        raise ValueError("the pitch size is out of range")
    pts = [(float(c["lat"]), float(c["lon"])) for c in corners]
    if not all(-90 <= a <= 90 and -180 <= b <= 180 for a, b in pts):
        raise ValueError("a corner is not a place on Earth")
    lat0, lon0 = pts[0]
    P = _metres(pts, lat0, lon0)
    # pitch corners with y pointing up the page (far = +) so that no mirror is needed, then flipped to the board's y
    Q = np.array([[0, 0], [length, 0], [length, width], [0, width]], float)
    pc, qc = P.mean(0), Q.mean(0)
    U, _, Vt = np.linalg.svd((P - pc).T @ (Q - qc))
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1.0, d]) @ U.T                       # metres east/north -> pitch
    t = qc - R @ pc
    err = np.linalg.norm((R @ P.T).T + t - Q, axis=1)
    if float(err.max()) > 15.0:
        raise ValueError(f"the corners do not match a {length:g} by {width:g} m pitch (off by {err.max():.0f} m); check the size and the order")
    return {"corners": [{"lat": a, "lon": b} for a, b in pts], "length": float(length), "width": float(width), "lat0": lat0, "lon0": lon0,
            "r": R.tolist(), "t": t.tolist(), "error_m": round(float(np.sqrt(np.mean(err ** 2))), 2), "worst_m": round(float(err.max()), 2)}


def to_pitch(ground: dict, lat: float, lon: float) -> tuple:
    p = _metres([(lat, lon)], ground["lat0"], ground["lon0"])[0]
    x, y = np.asarray(ground["r"]) @ p + np.asarray(ground["t"])
    return float(x), float(ground["width"] - y)              # the board draws the far side at the top
