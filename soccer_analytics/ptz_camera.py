"""Pitch mapping for a camera that stays in one place and turns or zooms.

A tripod, mast or gantry camera has a fixed position C. In every frame only its
direction (three angles) and focal length change, so the mapping from pitch to
image has four unknowns instead of the eight of a free homography:

    x = K(f) R (X - C)

Frames are linked in two ways. Background points followed by optical flow give
the turn and zoom since the last frame (any background point may be used, the
stands included, because a turning camera sees no parallax). The painted lines
then correct the result: template lines are projected and pulled to the nearest
line pixels (distance transform), while the flow keeps the solution from jumping
to a neighbouring line. The camera position itself is refined over several
views, which separates it from the focal length.

Each frame carries ``share``, the part of the visible template lines that lie on
line pixels. A frame whose lines do not agree is not used: positions from a wrong
mapping look as good as positions from a right one.

Related methods: pan-tilt-zoom models and distance-transform alignment as used in
sports-field registration (Chen & Little, CVPRW 2019; Sha et al., CVPR 2020).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .config import PitchConfig

SCALE = 0.5               # working image scale for a recording
CAP = 8.0                 # px at working scale: a sample further than this carries no pull
ON_LINE = 1.5             # px in a picture 640 wide (0.23 % of the width): a sample this close is on a line
SHARE_OK = 0.33           # visible lines on line pixels for a frame to count (a wrong mapping reaches 0.06 to 0.15)
HOLD_S = 0.6              # how long flow alone may carry the mapping


# ------------------------------------------------------------------ template
def line_template(pc: PitchConfig, step: float = 0.5) -> Tuple[np.ndarray, np.ndarray]:
    """Pitch line samples in metres and the index of the line each belongs to."""
    L, W, cy = pc.length, pc.width, pc.width / 2
    segs: List[np.ndarray] = []

    def seg(a, b):
        n = max(2, int(np.hypot(b[0] - a[0], b[1] - a[1]) / step))
        segs.append(np.linspace(a, b, n))

    def arc(c, r, a0, a1):
        n = max(6, int(abs(a1 - a0) * r / step))
        t = np.linspace(a0, a1, n)
        segs.append(np.column_stack((c[0] + r * np.cos(t), c[1] + r * np.sin(t))))

    for a, b in (((0, 0), (L, 0)), ((0, W), (L, W)), ((0, 0), (0, W)), ((L, 0), (L, W)), ((L / 2, 0), (L / 2, W))):
        seg(a, b)
    if pc.kind != "futsal":
        for x0, d in ((0.0, 1.0), (L, -1.0)):
            for depth, half in ((pc.penalty_box_length, pc.penalty_box_width / 2),
                                (pc.goal_box_length, pc.goal_box_width / 2)):
                seg((x0, cy - half), (x0 + d * depth, cy - half))
                seg((x0 + d * depth, cy - half), (x0 + d * depth, cy + half))
                seg((x0, cy + half), (x0 + d * depth, cy + half))
            r = pc.centre_circle_radius
            out = pc.penalty_box_length - pc.penalty_spot_dist
            if out < r:
                half_angle = float(np.arccos(out / r))
                mid = 0.0 if d > 0 else np.pi
                arc((x0 + d * pc.penalty_spot_dist, cy), r, mid - half_angle, mid + half_angle)
    else:
        # futsal: two quarter circles round the posts, joined by a straight line
        r, half = pc.penalty_box_length, pc.penalty_box_width / 2
        for x0, d in ((0.0, 1.0), (L, -1.0)):
            mid = 0.0 if d > 0 else np.pi
            seg((x0 + d * r, cy - half), (x0 + d * r, cy + half))
            for sy in (-1, 1):
                a1 = mid + d * sy * np.pi / 2
                arc((x0, cy + sy * half), r, mid, a1)
    arc((L / 2, cy), pc.centre_circle_radius, 0.0, 2 * np.pi)
    idx = np.concatenate([np.full(len(s), k) for k, s in enumerate(segs)])
    return np.vstack(segs), idx


def _court_mask(small: np.ndarray) -> np.ndarray:
    """Surface of any colour: the commonest colour of the lower two thirds."""
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    low = lab[small.shape[0] // 3:]
    hist = cv2.calcHist([low], [1, 2], None, [32, 32], [0, 256, 0, 256])
    hist = cv2.GaussianBlur(hist, (3, 3), 0)
    a, b = np.unravel_index(int(np.argmax(hist)), hist.shape)
    d = np.hypot(lab[..., 1].astype(float) - (a * 8 + 4), lab[..., 2].astype(float) - (b * 8 + 4))
    glare = (lab[..., 0] > 200) & (d < 45)          # floodlight on a polished floor
    return ((d < 22) | glare).astype(np.uint8)


def field_region(small: np.ndarray) -> np.ndarray:
    """Where the playing surface is. Grass is green and smooth; green seats, flags and
    a crowd in green are not smooth, and are not joined to it."""
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    grass = ((hsv[..., 0] >= 30) & (hsv[..., 0] <= 90) & (hsv[..., 1] >= 40) & (hsv[..., 2] >= 30)).astype(np.uint8)
    if grass[grass.shape[0] // 2:].mean() < 0.35:
        ground = _court_mask(small)                 # indoor court or another surface
    else:
        v = hsv[..., 2].astype(np.float32)
        k = max(7, int(round(small.shape[1] / 64)) | 1)
        m = cv2.blur(v, (k, k))
        rough = np.sqrt(np.maximum(cv2.blur(v * v, (k, k)) - m * m, 0))
        ground = grass & (rough < 16.0).astype(np.uint8)
    e = max(3, int(round(small.shape[1] / 200)))
    ground = cv2.morphologyEx(ground, cv2.MORPH_OPEN, np.ones((e, e), np.uint8))
    c = max(9, int(round(small.shape[1] / 32)))
    closed = cv2.morphologyEx(ground, cv2.MORPH_CLOSE, np.ones((c, c), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(closed)
    out = np.zeros_like(closed)
    if n > 1:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        cnt, _ = cv2.findContours((lab == big).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        # a rectangle seen in perspective is convex: people in front of it do not cut pieces out
        cv2.drawContours(out, [cv2.convexHull(max(cnt, key=cv2.contourArea))], -1, 1, -1)
        g = max(3, int(round(small.shape[1] / 120)))
        out = cv2.dilate(out, np.ones((g, g), np.uint8))          # the touchline is the edge of the grass
    return out


def line_pixels(frame: np.ndarray, boxes: Optional[np.ndarray] = None, scale: float = SCALE,
                field: Optional[list] = None) -> np.ndarray:
    """Thin bright marks on the playing surface, with people removed. Returns a 0/1 mask;
    ``field`` (a list) receives the surface mask."""
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    surface = field_region(small)
    if field is not None:
        field[:] = [surface]
    ridge = cv2.morphologyEx(hsv[..., 2], cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    mask = ((ridge >= 16) & (hsv[..., 1] <= 190)).astype(np.uint8) & surface
    for b in (boxes if boxes is not None else []):
        x1, y1, x2, y2 = np.asarray(b, float) * scale
        m = 0.15 * (x2 - x1) + 2
        cv2.rectangle(mask, (int(x1 - m), int(y1 - m)), (int(x2 + m), int(y2 + m)), 0, -1)
    # specks are grass texture and the ball, lines are long
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    long = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]) >= 14
    long[0] = False
    return long[lab].astype(np.uint8)


def distance_map(lines: np.ndarray, surface: np.ndarray) -> np.ndarray:
    """Distance to the nearest line pixel. Off the surface it is the cap: a painted
    line cannot lie in the stands, so a mapping that puts it there must pay."""
    dt = cv2.distanceTransform((1 - lines).astype(np.uint8), cv2.DIST_L2, 3).astype(np.float32)
    dt[surface == 0] = np.maximum(dt[surface == 0], CAP)
    return dt


# ------------------------------------------------------------------ geometry
def rot(w: np.ndarray) -> np.ndarray:
    return cv2.Rodrigues(np.asarray(w, float).reshape(3, 1))[0]


@dataclass
class Pose:
    R: np.ndarray
    f: float                       # focal length in full-size pixels
    share: float = 0.0             # template lines on line pixels
    visible: int = 0               # samples judged
    source: str = "start"          # lines | flow | none

    def moved(self, d: Sequence[float]) -> "Pose":
        return Pose(rot(d[:3]) @ self.R, self.f * float(np.exp(d[3])))


def decompose(H_img2pitch: np.ndarray, size: Tuple[int, int]) -> Tuple[Pose, np.ndarray]:
    """Direction, focal length and position from a pitch mapping (image -> pitch).

    Square pixels and a centred optical axis are assumed. Uses the two
    orthogonality conditions of the plane's axes for the focal length.
    """
    w, h = size
    P = np.linalg.inv(H_img2pitch)
    T = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1.0]])
    P = T @ P
    P = P / np.linalg.norm(P)
    a, b = P[:, 0], P[:, 1]
    # a' W b = 0 and a' W a = b' W b with W = diag(q, q, 1), q = 1 / f^2
    A = np.array([a[0] * b[0] + a[1] * b[1], a[0] ** 2 + a[1] ** 2 - b[0] ** 2 - b[1] ** 2])
    y = -np.array([a[2] * b[2], a[2] ** 2 - b[2] ** 2])
    q = float(A @ y / max(A @ A, 1e-30))
    f = 1.0 / np.sqrt(q) if q > 0 else 1.5 * w
    f = float(np.clip(f, 0.5 * w, 12 * w))
    B = np.diag([1 / f, 1 / f, 1.0]) @ P
    lam = (np.linalg.norm(B[:, 0]) + np.linalg.norm(B[:, 1])) / 2
    B = B / lam
    g = H_img2pitch @ np.array([w / 2, 0.8 * h, 1.0])        # a pitch point that is in view
    g = g / g[2]
    if (B @ g)[2] < 0:
        B = -B
    M = np.column_stack((B[:, 0], B[:, 1], np.cross(B[:, 0], B[:, 1])))
    U, _, Vt = np.linalg.svd(M)
    R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
    return Pose(R, f), -R.T @ B[:, 2]


def homography(pose: Pose, C: np.ndarray, size: Tuple[int, int]) -> np.ndarray:
    """Image -> pitch."""
    w, h = size
    K = np.array([[pose.f, 0, w / 2], [0, pose.f, h / 2], [0, 0, 1.0]])
    P = K @ np.column_stack((pose.R[:, 0], pose.R[:, 1], -pose.R @ C))
    H = np.linalg.inv(P)
    return H / np.linalg.norm(H)


def project(pose: Pose, C: np.ndarray, size: Tuple[int, int], X: np.ndarray) -> np.ndarray:
    Y = (np.column_stack((X, np.zeros(len(X)))) - C) @ pose.R.T
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = pose.f * Y[:, :2] / Y[:, 2:3] + np.array([size[0] / 2, size[1] / 2])
    uv[Y[:, 2] <= 0.5] = np.nan
    return uv


def _sample(dt: np.ndarray, uv: np.ndarray, cap: float = CAP) -> Tuple[np.ndarray, np.ndarray]:
    """Distance to the nearest line pixel, and which samples are in the image."""
    h, w = dt.shape
    inside = np.isfinite(uv).all(1)
    x, y = np.where(inside, uv[:, 0], -1), np.where(inside, uv[:, 1], -1)
    inside &= (x >= 1) & (x < w - 2) & (y >= 1) & (y < h - 2)
    x, y = np.clip(x, 0, w - 2.001), np.clip(y, 0, h - 2.001)
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = x - x0, y - y0
    d = (dt[y0, x0] * (1 - fx) * (1 - fy) + dt[y0, x0 + 1] * fx * (1 - fy)
         + dt[y0 + 1, x0] * (1 - fx) * fy + dt[y0 + 1, x0 + 1] * fx * fy)
    return np.minimum(d, cap), inside


# ------------------------------------------------------------------ tracker
class PTZTracker:
    """Image -> pitch mapping through a turning and zooming shot."""

    is_metric = True

    def __init__(self, H0: np.ndarray, frame_shape: Tuple[int, int], pc: Optional[PitchConfig] = None,
                 fps: float = 25.0, position: Optional[np.ndarray] = None, live: bool = False):
        self.pc = pc or PitchConfig()
        self.size = (int(frame_shape[1]), int(frame_shape[0]))
        self.fps = fps
        # live: a smaller picture, and lines only every few frames
        self.live = live
        self.k = min(1.0, 640.0 / self.size[0]) if live else SCALE
        self.on = ON_LINE * max(1.0, self.size[0] * self.k / 640.0)
        self.count = 0
        self.H0 = np.asarray(H0, float)
        self.X, self.seg = line_template(self.pc, 1.0 if live else 0.5)
        self.start, C = decompose(self.H0, self.size)
        self.C = C
        self.known = position is not None
        if self.known:                             # the same picture, seen from the position found before
            X = self._in_picture(self.start, C)
            self.start, self.C = self._follow(self.start, C, np.asarray(position, float), X), np.asarray(position, float)
        self.pitch_length, self.pitch_width, self.clip_margin = self.pc.length, self.pc.width, 5.0
        self.reset()

    def reset(self) -> None:
        self.pose = Pose(self.start.R.copy(), self.start.f)
        self.prev_gray = self.prev_mask = None
        self.lost = 0
        self.first = True
        self.valid = True
        self.views: List[Tuple[np.ndarray, np.ndarray, Pose]] = []   # field distance maps for the position fit
        self.relocks = 0

    # .................................................. one frame
    @property
    def H(self) -> np.ndarray:
        return homography(self.pose, self.C, self.size)

    def update(self, frame: np.ndarray, boxes: Optional[np.ndarray] = None, pairs=None) -> Pose:
        """``pairs``: background points (last frame, this frame) in pixels, when some
        other stage has followed them already."""
        boxes = np.zeros((0, 4)) if boxes is None else np.asarray(boxes, float).reshape(-1, 4)
        keep = None
        if pairs is None:
            gray = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), None, fx=self.k, fy=self.k,
                              interpolation=cv2.INTER_AREA)
            keep = np.full(gray.shape, 255, np.uint8)
            for x1, y1, x2, y2 in boxes * self.k:
                m = 0.15 * (x2 - x1) + 2
                cv2.rectangle(keep, (int(x1 - m), int(y1 - m)), (int(x2 + m), int(y2 + m)), 0, -1)
        if self.first:
            pred, moved = self.pose, True
        elif pairs is not None:
            pred, moved = self._turn(*pairs)
        else:
            pred, moved = self._flow(gray)
        self.count += 1
        trusted = self.live and self.lost == 0 and self.pose.share >= 0.6
        if self.live and not self.first and moved and self.count % (4 if trusted else 2):
            pred.share, pred.visible, pred.source = self.pose.share, self.pose.visible, "flow"
            self.pose = pred
            self.lost += int(self.lost > 0)
            self.valid = self.valid and self.lost <= HOLD_S * self.fps
            if pairs is None:
                self.prev_gray, self.prev_mask = gray, keep
            return pred

        got: list = []
        lines = line_pixels(frame, boxes, self.k, got)
        dt = distance_map(lines, got[0])
        blocked = np.zeros(dt.shape, bool)
        for x1, y1, x2, y2 in boxes * self.k:
            m = 0.15 * (x2 - x1) + 2
            blocked[max(0, int(y1 - m)):max(0, int(y2 + m)) + 1, max(0, int(x1 - m)):max(0, int(x2 + m)) + 1] = True
        if self.first:
            self._fit_start(dt, blocked)
            self.first = False
            pred = self.pose
        pose = self._align(pred, dt, blocked, sigma=(0.006, 0.0015, 0.02) if moved else (0.03, 0.004, 0.08),
                           iters=6 if self.live else 12)
        self._score(pose, dt, blocked)
        self._score(pred, dt, blocked)
        if pred.share > pose.share + 0.02:
            pose = pred
        if pose.share < SHARE_OK and self.lost >= (self.fps if self.live else 3) and self.lost % 5 == (1 if self.live else 3):
            again = self._search(pred, dt, blocked, 120 if self.live else 500)
            if again is not None and again.share >= (0.6 if self.live else max(SHARE_OK + 0.1, pose.share + 0.15)):
                pose = again
                self.relocks += 1
        good = pose.share >= SHARE_OK and pose.visible >= (25 if self.live else 40)
        if not good:
            self._remember(dt, blocked, pose)            # a poor view may be a poor position: let the search see it
        self.lost = 0 if good else self.lost + 1
        pose.source = "lines" if good else ("flow" if moved else "none")
        self.valid = good or (moved and self.lost <= HOLD_S * self.fps)
        self.pose = pose
        if good:
            self._remember(dt, blocked, pose)
        if pairs is None:
            self.prev_gray, self.prev_mask = gray, keep
        return pose

    # .................................................. flow
    def _flow(self, gray: np.ndarray) -> Tuple[Pose, bool]:
        p0 = cv2.goodFeaturesToTrack(self.prev_gray, 500, 0.008, 6, mask=self.prev_mask, blockSize=5)
        if p0 is None or len(p0) < 12:
            return self.pose, False
        lk = dict(winSize=(21, 21), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.02))
        p1, st, _ = cv2.calcOpticalFlowPyrLK(self.prev_gray, gray, p0, None, **lk)
        back, st2, _ = cv2.calcOpticalFlowPyrLK(gray, self.prev_gray, p1, None, **lk)
        ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((p0 - back).reshape(-1, 2), axis=1) < 0.8)
        a, b = p0.reshape(-1, 2)[ok], p1.reshape(-1, 2)[ok]
        if len(a) < 12:
            return self.pose, False
        return self._turn(a / self.k, b / self.k)

    def _turn(self, a: np.ndarray, b: np.ndarray) -> Tuple[Pose, bool]:
        """Turn and zoom from background points of the last frame and this one."""
        if len(a) < 12:
            return self.pose, False
        _, inl = cv2.findHomography(a, b, cv2.RANSAC, 3.0)
        if inl is None or inl.sum() < 12 or inl.mean() < 0.3:
            return self.pose, False
        inl = inl.ravel() == 1
        a, b = a[inl], b[inl]
        c = np.array([self.size[0] / 2, self.size[1] / 2])
        rays = np.column_stack(((a - c) / self.pose.f, np.ones(len(a))))     # camera directions, last frame
        d = np.zeros(4)
        for _ in range(8):
            r, J = self._flow_residual(d, rays, b - c)
            w = 1.0 / np.maximum(1.0, np.linalg.norm(r.reshape(-1, 2), axis=1) / 1.5).repeat(2)
            step = np.linalg.lstsq(J * w[:, None], -r * w, rcond=None)[0]
            d += step
            if np.abs(step).max() < 1e-7:
                break
        r, _ = self._flow_residual(d, rays, b - c)
        if np.median(np.abs(r)) > 2.5 or not np.isfinite(d).all() or abs(d[3]) > 0.25 or np.abs(d[:3]).max() > 0.2:
            return self.pose, False
        return self.pose.moved(d), True

    def _flow_residual(self, d, rays, b):
        def f(v):
            y = rays @ rot(v[:3]).T
            return (self.pose.f * np.exp(v[3]) * y[:, :2] / y[:, 2:3] - b).ravel()
        r = f(d)
        J = np.empty((len(r), 4))
        for k, e in enumerate((1e-6, 1e-6, 1e-6, 1e-6)):
            v = d.copy()
            v[k] += e
            J[:, k] = (f(v) - r) / e
        return r, J

    # .................................................. painted lines
    def _weights(self, uv: np.ndarray) -> np.ndarray:
        """Far lines have many samples in few pixels: weigh by pixel spacing."""
        d = np.linalg.norm(np.diff(uv, axis=0, prepend=uv[:1]), axis=1)
        new = np.r_[True, self.seg[1:] != self.seg[:-1]]
        d[new] = np.r_[d[1:], 0][new]
        return np.clip(np.nan_to_num(d) / 4.0, 0.0, 1.0)

    def _visible(self, pose: Pose, blocked: np.ndarray, C=None):
        uv = project(pose, self.C if C is None else C, self.size, self.X) * self.k
        h, w = blocked.shape
        ok = np.isfinite(uv).all(1)
        ok &= (np.nan_to_num(uv[:, 0], nan=-1) >= 2) & (np.nan_to_num(uv[:, 0], nan=-1) < w - 3)
        ok &= (np.nan_to_num(uv[:, 1], nan=-1) >= 2) & (np.nan_to_num(uv[:, 1], nan=-1) < h - 3)
        k = np.nonzero(ok)[0]
        ok[k] &= ~blocked[uv[k, 1].astype(int), uv[k, 0].astype(int)]
        return uv, ok

    def _align(self, pose: Pose, dt: np.ndarray, blocked: np.ndarray, sigma, iters: int = 12, cap: float = CAP) -> Pose:
        """Pull the projected lines onto line pixels; ``sigma`` (pan/tilt rad, roll rad,
        log focal) is how far the prediction may be wrong."""
        uv, ok = self._visible(pose, blocked)
        if ok.sum() < 25:
            return pose
        X, wt = self.X[ok], self._weights(uv)[ok]
        prior = 1.0 / np.array([sigma[0], sigma[0], sigma[1], sigma[2]])
        # axes in the camera frame: 0 tilt, 1 pan, 2 roll

        def res(d):
            p = pose.moved(d)
            q = project(p, self.C, self.size, X) * self.k
            v, inside = _sample(dt, q, cap)
            v[~inside] = cap
            return v

        d = np.zeros(4)
        lam = 1e-3
        n_eff = max(wt.sum(), 1.0)
        scale_w = np.sqrt(min(1.0, 120.0 / n_eff))       # neighbouring samples are not independent

        def cost(v, d):
            rob = np.where(v <= 1.5, 0.5 * v ** 2, 1.5 * v - 1.125)
            return float((wt * rob).sum() * scale_w ** 2 + 0.5 * ((prior * d) ** 2).sum())

        r = res(d)
        c = cost(r, d)
        for _ in range(iters):
            J = np.empty((len(r), 4))
            for k, e in enumerate((2e-5, 2e-5, 2e-5, 2e-5)):
                v = d.copy(); v[k] += e
                m = d.copy(); m[k] -= e
                J[:, k] = (res(v) - res(m)) / (2 * e)
            live = r < cap - 1e-3
            w = wt * np.where(r <= 1.5, 1.0, 1.5 / np.maximum(r, 1e-6)) * live * scale_w ** 2
            A = (J * w[:, None]).T @ J + np.diag(prior ** 2)
            g = (J * w[:, None]).T @ r + prior ** 2 * d
            done = True
            for _ in range(5):
                try:
                    step = -np.linalg.solve(A + lam * np.diag(np.diag(A)), g)
                except np.linalg.LinAlgError:
                    return pose
                dn = d + step
                rn = res(dn)
                cn = cost(rn, dn)
                if cn < c - 1e-9:
                    done = np.abs(step).max() < 1e-6
                    d, r, c = dn, rn, cn
                    lam = max(lam / 4, 1e-6)
                    break
                lam *= 6
            if done:
                break
        return pose.moved(d)

    def _score(self, pose: Pose, dt: np.ndarray, blocked: np.ndarray) -> float:
        uv, ok = self._visible(pose, blocked)
        if ok.sum() < 15:
            pose.share, pose.visible = 0.0, int(ok.sum())
            return 0.0
        w = self._weights(uv)[ok]
        v, _ = _sample(dt, uv[ok])
        pose.share = float((w * (v <= self.on)).sum() / max(w.sum(), 1e-9))
        pose.visible = int(ok.sum())
        return pose.share

    def _search(self, pose: Pose, dt: np.ndarray, blocked: np.ndarray, n: int = 500) -> Optional[Pose]:
        """Look around the last known direction when the lines no longer agree."""
        rng = np.random.default_rng(len(self.views) + self.lost)
        best: List[Tuple[float, Pose]] = []
        for _ in range(n):
            d = rng.normal(0, [0.03, 0.06, 0.004, 0.12])
            p = pose.moved(d)
            uv, ok = self._visible(p, blocked)
            if ok.sum() < 60:
                continue
            w = self._weights(uv)[ok]
            v, _ = _sample(dt, uv[ok])
            best.append((float((w * v).sum() / max(w.sum(), 1e-9)), p))
        best.sort(key=lambda t: t[0])
        out = None
        for _, p in best[:6]:
            q = self._align(p, dt, blocked, sigma=(0.03, 0.004, 0.08), iters=20)
            self._score(q, dt, blocked)
            if out is None or q.share > out.share:
                out = q
        return out

    # .................................................. camera position
    def _fit_start(self, dt: np.ndarray, blocked: np.ndarray) -> None:
        """First frame: hand calibration, then all seven numbers against the lines."""
        from scipy.optimize import least_squares
        uv, ok = self._visible(self.start, blocked)
        if ok.sum() < 40:
            return
        X, wt = self.X[ok], np.sqrt(self._weights(uv)[ok])
        hand = cv2.perspectiveTransform(X[None].astype(float), np.linalg.inv(self.H0 / np.linalg.norm(self.H0)))[0] * self.k
        C0, base = self.C.copy(), self.start

        def res(v):
            p = base.moved(v[:4])
            q = project(p, C0 + (0 if self.known else v[4:]), self.size, X) * self.k
            d, inside = _sample(dt, q)
            d[~inside] = CAP
            pull = np.nan_to_num((q - hand) / 12.0, nan=3.0)          # hand marks: about 12 px (working scale)
            return np.r_[wt * d, 0.25 * (wt[:, None] * np.clip(pull, -3, 3)).ravel(),
                         v[4:] / (np.array([1.0, 1.0, 0.5]) if self.known else np.array([8.0, 8.0, 4.0]))]
        try:
            sol = least_squares(res, np.zeros(7), loss="soft_l1", f_scale=1.5,
                                x_scale=[0.01, 0.01, 0.005, 0.03, 2, 2, 1], diff_step=1e-4, max_nfev=150)
        except ValueError:
            return
        trial, C = base.moved(sol.x[:4]), C0 + (0 if self.known else sol.x[4:])
        self._score(base, dt, blocked)
        old, self.C = self.C, C
        self._score(trial, dt, blocked)
        if trial.share >= base.share:
            self.pose = self.start = Pose(trial.R, trial.f)
        else:
            self.C = old

    def _remember(self, dt, blocked, pose: Pose) -> None:
        """Keep views that differ in direction or zoom, for the position fit."""
        if pose.share < 0.3 or pose.visible < 60:
            return
        for _, _, p in self.views:
            ang = np.arccos(np.clip((np.trace(p.R @ pose.R.T) - 1) / 2, -1, 1))
            if ang < 0.05 and abs(np.log(p.f / pose.f)) < 0.12:
                return
        if len(self.views) < 8:
            self.views.append((dt, blocked, Pose(pose.R.copy(), pose.f, pose.share)))

    def _in_picture(self, pose: Pose, C: np.ndarray) -> np.ndarray:
        uv = project(pose, C, self.size, self.X)
        w, h = self.size
        with np.errstate(invalid="ignore"):
            ok = (uv[:, 0] > 0) & (uv[:, 0] < w) & (uv[:, 1] > 0) & (uv[:, 1] < h)
        return self.X[ok][::3]

    def _follow(self, pose: Pose, C_old: np.ndarray, C_new: np.ndarray, X: np.ndarray) -> Pose:
        """The direction and zoom that show the same picture from another position."""
        want = project(pose, C_old, self.size, X)
        d = np.zeros(4)
        for _ in range(12):
            def f(v):
                return np.nan_to_num(project(pose.moved(v), C_new, self.size, X) - want).ravel()
            r = f(d)
            J = np.empty((len(r), 4))
            for k in range(4):
                v = d.copy(); v[k] += 1e-6
                J[:, k] = (f(v) - r) / 1e-6
            step = np.linalg.lstsq(J, -r, rcond=None)[0]
            d += np.clip(step, -0.2, 0.2)
            if np.abs(step).max() < 1e-6:
                break
        return pose.moved(d)

    def refit_position(self, rounds: int = 8, fine: bool = False) -> Optional[np.ndarray]:
        """One camera position for all remembered views.

        Distance and focal length trade off in any single view, so a local fit
        stops early. Positions nearer, further, higher, lower and to the side are
        tried, every view is aligned again from each, and the best is refined.
        ``fine`` looks at the best views only and counts small errors: for a start that
        is already close.
        """
        if len(self.views) < 2:
            return None
        views = sorted(self.views, key=lambda t: -t[2].share)[:6] if fine else self.views[:8]
        home = self.C.copy()

        def judge(C, poses):
            total, out = 0.0, []
            for (dt, blocked, _), p in zip(views, poses):
                uv, ok = self._visible(p, blocked, self.C)
                if ok.sum() < 25:
                    return np.inf, poses
                q = self._follow(p, self.C, C, self.X[ok][::3])
                keep, self.C = self.C, C
                # far lines first (a wrong position can put a touchline 30 px away), then closely
                if not fine:
                    q = self._align(q, dt, blocked, sigma=(0.02, 0.006, 0.06), iters=8, cap=40.0)
                q = self._align(q, dt, blocked, sigma=(0.02, 0.006, 0.06), iters=10 if fine else 6)
                uv, ok = self._visible(q, blocked)
                w = self._weights(uv)[ok]
                v, _ = _sample(dt, uv[ok], 40.0)
                self.C = keep
                cost = np.minimum(v, 3.0) if fine else np.log1p(v / self.on)
                total += float((w * cost).sum() / max(w.sum(), 1e-9))
                out.append(q)
            return total / len(views), out

        poses = [v[2] for v in views]
        best, poses = judge(self.C, poses)
        look = np.array([self.pc.length / 2, self.pc.width / 2, 0.0])
        size = np.array([0.22, 0.22, 0.15])                     # along the view, height, sideways
        for _ in range(rounds):
            found = None
            for a in (-1, 0, 1):
                for b in (-1, 0, 1):
                    for c in (-1, 0, 1):
                        if a == b == c == 0:
                            continue
                        ray = self.C - look
                        ray[2] = 0
                        side = np.array([-ray[1], ray[0], 0.0])
                        C = self.C + a * size[0] * ray + c * size[2] * side
                        C[2] = self.C[2] * (1 + b * size[1])
                        cost, out = judge(C, poses)
                        if cost < (found[0] if found else best) - 1e-4:
                            found = (cost, C, out)
            if found:
                best, self.C, poses = found
            else:
                size = size * 0.45
                if size[0] < 0.015:
                    break
        C = self._polish(views, poses)
        if C is not None and judge(C, poses)[0] < best:
            self.C = C
        C, self.C = self.C, home
        return C

    def _polish(self, views, poses) -> Optional[np.ndarray]:
        """Position and every view together, from the searched start."""
        from scipy.optimize import least_squares
        parts = []
        for (dt, blocked, _), p in zip(views, poses):
            uv, ok = self._visible(p, blocked)
            parts.append((dt, p, self.X[ok], np.sqrt(self._weights(uv)[ok])))
        C0 = self.C.copy()

        def res(v):
            out = [v[:3] / np.array([6.0, 6.0, 3.0])]
            for k, (dt, p, X, w) in enumerate(parts):
                q = project(p.moved(v[3 + 4 * k:7 + 4 * k]), C0 + v[:3], self.size, X) * self.k
                d, inside = _sample(dt, q)
                d[~inside] = CAP
                out.append(w * d)
            return np.concatenate(out)

        n, m = 3 + 4 * len(parts), 3 + sum(len(x[2]) for x in parts)
        sp = np.zeros((m, n), bool)
        sp[:3, :3] = True
        r = 3
        for k, x in enumerate(parts):
            sp[r:r + len(x[2]), :3] = True
            sp[r:r + len(x[2]), 3 + 4 * k:7 + 4 * k] = True
            r += len(x[2])
        try:
            sol = least_squares(res, np.zeros(n), loss="soft_l1", f_scale=1.0, jac_sparsity=sp, diff_step=1e-4,
                                x_scale=np.r_[[2, 2, 1], np.tile([0.01, 0.01, 0.005, 0.03], len(parts))], max_nfev=60)
        except ValueError:
            return None
        return C0 + sol.x[:3] if np.isfinite(sol.x).all() else None

    # .................................................. same interface as the other mappings
    def transform(self, pts):
        from .view import apply_homography
        pts = np.asarray(pts, float).reshape(-1, 2)
        if not self.valid:
            return np.full_like(pts, np.nan)
        out = apply_homography(self.H, pts)
        m = self.clip_margin
        bad = ((out[:, 0] < -m) | (out[:, 0] > self.pitch_length + m)
               | (out[:, 1] < -m) | (out[:, 1] > self.pitch_width + m))
        out[bad] = np.nan
        return out

    def quality(self) -> dict:
        return {"valid": self.valid, "line_share": round(self.pose.share, 3), "source": self.pose.source,
                "frames_without_lines": self.lost, "relocks": self.relocks}


# ------------------------------------------------------------------ whole recording
@dataclass
class ClipCalibration:
    H: List[Optional[np.ndarray]]
    share: np.ndarray
    source: List[str]
    position: np.ndarray
    report: dict = field(default_factory=dict)


def calibrate_clip(frames, boxes: Sequence[np.ndarray], H0: np.ndarray, size: Tuple[int, int],
                   pc: Optional[PitchConfig] = None, fps: float = 25.0, passes: int = 3,
                   progress=None) -> ClipCalibration:
    """Mapping for every frame of a recording.

    ``frames`` is a function that returns a new iterator over the frames. The first
    pass finds the camera position from several views, the second uses it. Angles
    and focal length are then smoothed over 0.5 s and a frame is dropped when its
    lines disagree for longer than flow can be trusted.
    """
    pc = pc or PitchConfig()
    position, best = None, None
    for k in range(max(1, passes)):
        tr = PTZTracker(H0, (size[1], size[0]), pc, fps, position)
        run: List[Pose] = []
        for i, frame in enumerate(frames()):
            run.append(tr.update(frame, boxes[i] if i < len(boxes) else None))
            if progress:
                progress(k, i)
        score = float(np.mean([p.share for p in run])) if run else 0.0
        if best is None or score > best[0]:
            best = (score, run, tr)
        elif k:
            break                                  # the last position was not better
        fine = k > 0 or score >= 0.6
        C = tr.refit_position(fine=fine) if k + 1 < passes else None
        if C is None or (score >= 0.6 and np.linalg.norm(C - tr.C) < 0.5) or (k and score >= 0.8):
            break
        position = C
    _, poses, tr = best
    n = len(poses)
    share = np.array([p.share for p in poses])
    good = np.array([p.source == "lines" for p in poses])
    # smooth direction and focal length around the mean direction
    ref = poses[n // 2].R
    v = np.array([np.r_[cv2.Rodrigues(p.R @ ref.T)[0].ravel(), np.log(p.f)] for p in poses])
    win = int(0.5 * fps) | 1
    if n >= win:
        from scipy.signal import medfilt, savgol_filter
        s = np.empty_like(v)
        for c in range(4):
            x = medfilt(v[:, c], 5)
            spike = np.abs(v[:, c] - x) > 4 * 1.4826 * np.median(np.abs(v[:, c] - x)) + 1e-4
            y = np.where(spike, x, v[:, c])
            y[:2], y[-2:] = v[:2, c], v[-2:, c]
            s[:, c] = savgol_filter(y, win, 2)
        v = s
    H: List[Optional[np.ndarray]] = []
    hold = int(HOLD_S * fps)
    near = np.full(n, n)
    idx = np.nonzero(good)[0]
    if len(idx):
        near = np.min(np.abs(np.arange(n)[:, None] - idx[None]), axis=1)
    moved = []
    for i, p in enumerate(poses):
        q = Pose(rot(v[i, :3]) @ ref, float(np.exp(v[i, 3])))
        if near[i] <= hold:
            H.append(homography(q, tr.C, size))
            moved.append(float(np.degrees(np.arccos(np.clip((np.trace(q.R @ p.R.T) - 1) / 2, -1, 1)))))
        else:
            H.append(None)
    rep = {"frames": n, "on_lines": int(good.sum()), "carried": int((np.array([h is not None for h in H]) & ~good).sum()),
           "withheld": int(sum(h is None for h in H)), "median_line_share": round(float(np.median(share)), 3),
           "relocks": tr.relocks, "views": len(tr.views),
           "camera_position_m": [round(float(x), 1) for x in tr.C],
           "smoothing_deg": round(float(np.median(moved)), 4) if moved else 0.0}
    return ClipCalibration(H, share, [p.source for p in poses], tr.C, rep)
