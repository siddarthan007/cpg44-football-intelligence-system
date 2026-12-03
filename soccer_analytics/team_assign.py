"""Jersey-colour team assignment (calibrated, self-correcting).

Pipeline:
  1. **Jersey colour per player**, a TIGHT central-torso patch is KMeans(2)-split
     into two colours; the JERSEY is the *larger* cluster (it fills a tight torso
     crop), so stray grass/skin at the edges is rejected. This beats both the
     top-half + corner-vote KMeans (mislabels green-shirt-on-grass) and a plain
     median (grass contamination flips white players green).
  2. **Two team centroids** fit over a BATCH of colours (warm-up + refit as more
     samples arrive), clustered on **a,b chroma** (shadow-invariant; L added back
     only for same-chroma kits like white-vs-black). When the operator has
     calibrated kit colours on the review page, the clusters are labelled so
     team 1 is always the calibrated team 1 kit.
  3. **Direct calibrated matching** when seeds exist: each torso colour is
     compared against BOTH calibrated references with a CIELAB distance and a
     margin test, plus an absolute rejection radius for referees, goalkeepers in
     a third kit, and occlusion blends. This is more accurate than clustering
     alone because it uses operator knowledge instead of hoping the two kits
     separate cleanly in an unsupervised pass.
  4. **Continuous, confidence-gated temporal voting**, every frame each track
     casts a vote ONLY if its colour is unambiguously nearer one reference; the
     team is the rolling-window majority. No freeze, so an early wrong guess
     self-corrects; ambiguous frames are ignored.
"""

from __future__ import annotations

from collections import defaultdict, deque
import math
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
from sklearn.cluster import KMeans

from .core import PLAYER, Detections


class TeamAssigner:
    def __init__(self, vote_window: int = 25, min_crop: int = 8,
                 conf_ratio: float = 0.82, seed_max_dist: float = 42.0,
                 seed_min_margin: float = 6.0):
        self.team_colors: Optional[np.ndarray] = None
        self._kmeans_team = None
        self._votes: Dict[int, deque] = defaultdict(lambda: deque(maxlen=vote_window))
        self._final: Dict[int, int] = {}
        self.min_crop = min_crop
        self.conf_ratio = conf_ratio          # vote only if nearer/farther dist ratio < this
        self._use_L = False
        self._colorbuf: deque = deque(maxlen=4000)   # accumulated jersey colours for refit
        # Calibrated kit references {1: Lab, 2: Lab} from the review desk.
        # When present they anchor the two centroids AND drive direct matching,
        # so cluster order can never swap the live Team 1 / Team 2 tags.
        self._seeds: Optional[Dict[int, np.ndarray]] = None
        # Direct-match gates: reject colours that are far from both kits or sit
        # almost midway between them (referee, third-kit keeper, blend).
        self.seed_max_dist = float(seed_max_dist)
        self.seed_min_margin = float(seed_min_margin)

    def seed_with_lab(self, seeds: Dict[int, Sequence[float]]) -> None:
        """Anchor the team model to calibrated kit colours (CIELAB, OpenCV scale).

        Call before ``fit``. Cluster labels are then aligned so team 1 is the
        cluster nearest ``seeds[1]``, which keeps live team tags stable and
        correct even when the two kits are similar."""
        cleaned = {}
        for team, value in seeds.items():
            if team in (1, 2) and value is not None and len(value) == 3 and np.isfinite(value).all():
                cleaned[int(team)] = np.asarray(value, float)
        if len(cleaned) == 2:
            self._seeds = cleaned

    def needs_color(self, track_id: int) -> bool:
        return True                            # always re-read to continuous rechecking

    # ---- jersey colour of a single player ------------------------------- #
    def shirt_color(self, frame, bbox) -> Optional[np.ndarray]:
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
        w, h = x2 - x1, y2 - y1
        if w < self.min_crop or h < self.min_crop:
            return None
        # central upper-torso patch (avoids head, shorts, arms, grass at edges)
        px1, px2 = x1 + int(0.28 * w), x1 + int(0.72 * w)
        py1, py2 = y1 + int(0.12 * h), y1 + int(0.50 * h)
        patch = frame[py1:py2, px1:px2]
        if patch.shape[0] < 3 or patch.shape[1] < 3:
            return None
        small = cv2.resize(patch, (min(patch.shape[1], 24), min(patch.shape[0], 24)),
                           interpolation=cv2.INTER_AREA)
        lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(float)
        ground = self._ground_colour(frame, x1, y1, x2, y2)
        if ground is not None:
            # this player's own background: a green shirt of another shade stays
            away = (np.hypot(lab[:, :, 1] - ground[1], lab[:, :, 2] - ground[2]) > 13) \
                | (np.abs(lab[:, :, 0] - ground[0]) > 42)
        else:
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            away = ~((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 35) & (hsv[:, :, 2] >= 30))
        pts = lab[away]
        if len(pts) < max(6, int(0.12 * away.size)):
            pts = lab.reshape(-1, 3)               # shirt of the same green as the pitch
        if len(pts) < 4:
            return None
        # This patch contains at most 576 pixels. A small deterministic Lloyd
        # loop avoids launching sklearn/OpenMP for every shirt on every update.
        chroma = pts[:, 1:3]
        centre = chroma.mean(axis=0)
        a = chroma[np.argmax(np.sum((chroma - centre) ** 2, axis=1))]
        b = chroma[np.argmax(np.sum((chroma - a) ** 2, axis=1))]
        centres = np.stack([a, b])
        labels = np.zeros(len(chroma), dtype=int)
        for _ in range(8):
            labels = np.argmin(np.sum((chroma[:, None] - centres) ** 2, axis=2), axis=1)
            updated = np.stack([chroma[labels == k].mean(axis=0)
                                if np.any(labels == k) else centres[k] for k in range(2)])
            if np.allclose(updated, centres, atol=0.1):
                break
            centres = updated
        n0 = int((labels == 0).sum())
        jersey = 0 if n0 >= len(labels) - n0 else 1     # dominant cluster = jersey
        return pts[labels == jersey].mean(axis=0)       # mean full-Lab of the jersey cluster

    @staticmethod
    def _ground_colour(frame, x1: int, y1: int, x2: int, y2: int) -> Optional[np.ndarray]:
        """Median colour of the grass on both sides of a player, or None when the
        player stands in front of something else (boards, stands)."""
        w, h = x2 - x1, y2 - y1
        m = max(4, int(0.45 * w))
        top, bot = y1 + int(0.35 * h), y1 + int(0.95 * h)
        left, right = frame[top:bot, max(0, x1 - m):x1], frame[top:bot, x2:x2 + m]
        side = [p.reshape(-1, 3) for p in (left, right) if p.size]
        if not side:
            return None
        px = np.concatenate(side)[None]
        if px.shape[1] > 400:
            px = px[:, ::px.shape[1] // 400]
        hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)[0]
        green = (hsv[:, 0] >= 28) & (hsv[:, 0] <= 92) & (hsv[:, 1] >= 30) & (hsv[:, 2] >= 25)
        lab = cv2.cvtColor(px, cv2.COLOR_BGR2LAB)[0].astype(float)
        if green.sum() >= 12 and green.mean() >= 0.4:
            return np.median(lab[green], axis=0)
        # a court of another colour: one even colour on both sides
        mid = np.median(lab, axis=0)
        if len(lab) >= 30 and np.median(np.hypot(lab[:, 1] - mid[1], lab[:, 2] - mid[2])) < 6 \
                and np.hypot(mid[1] - 128, mid[2] - 128) > 10:
            return mid
        return None

    # ---- team model ----------------------------------------------------- #
    def _team_feat(self, colors) -> np.ndarray:
        arr = np.asarray(colors, float).reshape(-1, 3)
        if self._use_L:
            feat = np.column_stack([arr[:, 0] * 0.5, arr[:, 1], arr[:, 2]])
        else:
            feat = arr[:, 1:3]                 # a,b chroma (shadow-invariant)
        # sklearn's predict() requires a C-contiguous array; a column slice is not
        return np.ascontiguousarray(feat, dtype=np.float64)

    def fit(self, colors: List[np.ndarray]):
        colors = [c for c in colors if c is not None]
        if len(colors) < 2:
            raise ValueError("need ≥2 shirt-colour samples to fit teams")
        A = np.asarray(colors, float)
        self._use_L = False
        km = KMeans(n_clusters=2, n_init=10, random_state=0).fit(self._team_feat(A))
        if np.linalg.norm(km.cluster_centers_[0] - km.cluster_centers_[1]) < 16:
            self._use_L = True                 # near-identical chroma to add lightness
            km = KMeans(n_clusters=2, n_init=10, random_state=0).fit(self._team_feat(A))
        km = self._align_to_seeds(km)
        self._kmeans_team = km
        self.team_colors = km.cluster_centers_
        self._colorbuf.extend(colors)

    def _align_to_seeds(self, km: KMeans) -> KMeans:
        """Relabel clusters so cluster 0 sits nearest the calibrated team 1 kit."""
        if self._seeds is None:
            return km
        c = km.cluster_centers_
        s1 = self._team_feat(self._seeds[1])[0]
        s2 = self._team_feat(self._seeds[2])[0]
        straight = float(np.linalg.norm(c[0] - s1) + np.linalg.norm(c[1] - s2))
        swapped = float(np.linalg.norm(c[0] - s2) + np.linalg.norm(c[1] - s1))
        if swapped < straight:
            km.cluster_centers_ = np.ascontiguousarray(c[::-1])
            km.labels_ = 1 - km.labels_
        return km

    def refit(self, min_samples: int = 150):
        """Re-fit the two team centroids on ALL accumulated colours (call
        periodically). Preserves centroid to team order so cached teams stay valid."""
        if self._kmeans_team is None or len(self._colorbuf) < min_samples:
            return
        prev = self._kmeans_team.cluster_centers_.copy()
        A = np.asarray(list(self._colorbuf), float)
        km = KMeans(n_clusters=2, n_init=6, random_state=0).fit(self._team_feat(A))
        # keep label order aligned to the previous model (KMeans labels are arbitrary)
        c = km.cluster_centers_
        if np.linalg.norm(c[0] - prev[0]) + np.linalg.norm(c[1] - prev[1]) > \
           np.linalg.norm(c[0] - prev[1]) + np.linalg.norm(c[1] - prev[0]):
            # c[::-1] has a negative stride to NOT C-contiguous, which breaks the
            # next KMeans.predict(); copy to a contiguous array.
            km.cluster_centers_ = np.ascontiguousarray(c[::-1])
            km.labels_ = 1 - km.labels_
        km = self._align_to_seeds(km)
        self._kmeans_team = km
        self.team_colors = km.cluster_centers_

    def collect(self, frame, players: Detections) -> List[np.ndarray]:
        out = []
        for bbox in players.of_class(PLAYER).xyxy:
            c = self.shirt_color(frame, bbox)
            if c is not None:
                out.append(c)
        return out

    # ---- prediction + continuous voting --------------------------------- #
    def predict_team(self, color: np.ndarray) -> int:
        """Best-guess team for one colour sample (no gating). With calibrated
        seeds this is the nearest calibrated kit; otherwise the cluster model."""
        if self._seeds is not None:
            d1 = float(np.linalg.norm(np.asarray(color, float) - self._seeds[1]))
            d2 = float(np.linalg.norm(np.asarray(color, float) - self._seeds[2]))
            return 1 if d1 <= d2 else 2
        if self._kmeans_team is None:
            raise RuntimeError("TeamAssigner.fit() must be called first")
        return int(self._kmeans_team.predict(self._team_feat(color))[0]) + 1

    def _predict_conf(self, color) -> Tuple[int, bool]:
        """(team, confident) for one colour sample.

        With calibrated seeds: match against the two reference kits directly.
        A vote counts only when the colour is inside the acceptance radius of
        one kit AND clearly closer to it than to the other. Everything else
        (referee black, goalkeeper third kit, occlusion blends, shadow shifts)
        abstains instead of guessing.

        Without seeds: fall back to the confidence-ratio test against the two
        fitted centroids."""
        color = np.asarray(color, float)
        if self._seeds is not None:
            d1 = float(np.linalg.norm(color - self._seeds[1]))
            d2 = float(np.linalg.norm(color - self._seeds[2]))
            near, nd, fd = (1, d1, d2) if d1 <= d2 else (2, d2, d1)
            confident = (
                nd <= self.seed_max_dist              # close enough to a real kit
                and (fd - nd) >= self.seed_min_margin  # clearly nearer than the other
            )
            return near, confident
        feat = self._team_feat(color)[0]
        c = self._kmeans_team.cluster_centers_
        d0 = float(np.linalg.norm(feat - c[0]))
        d1 = float(np.linalg.norm(feat - c[1]))
        near, nd, fd = (0, d0, d1) if d0 <= d1 else (1, d1, d0)
        confident = fd > 1e-6 and (nd / fd) < self.conf_ratio
        return near + 1, confident

    def assign_from_color(self, track_id: int, color: Optional[np.ndarray]) -> int:
        """Continuous, confidence-gated vote to rolling-window majority team."""
        if color is not None and np.isfinite(color).all() and (self._kmeans_team is not None or self._seeds is not None):
            self._colorbuf.append(color)
            team, conf = self._predict_conf(color)
            if conf:
                self._votes[track_id].append(team)
        votes = self._votes[track_id]
        if votes:
            counts = np.bincount(list(votes), minlength=3)
            top = int(counts.argmax())
            # Require a clear majority inside the window before committing;
            # a 50/50 split stays unassigned rather than flickering.
            if counts[top] >= max(2, math.ceil(0.6 * counts.sum())):
                self._final[track_id] = top
            elif track_id in self._final and counts.sum() > 0:
                prev = self._final[track_id]
                if counts[prev] / counts.sum() < 0.4:
                    del self._final[track_id]   # evidence moved away from old tag
        return self._final.get(track_id, 0)

    def reset_votes(self) -> None:
        """Drop per-track votes after a seed alignment so stale team tags clear."""
        self._votes.clear()
        self._final.clear()

    def assign(self, track_id: int, frame, bbox) -> int:
        return self.assign_from_color(track_id, self.shirt_color(frame, bbox))


def split_sides(id_cols, role_of, seeds=None, centres_out: Optional[list] = None, start=None):
    """Cluster identities (not frames) by median kit colour; abstain on outliers.

    Features are CIELAB with lightness down-weighted by half: chroma separates
    most kit pairs, but dark-vs-white kits differ mainly in lightness, which a
    chroma-only model misses. A trimmed 2-means drops referees, keepers and
    occlusion blends (far from both centres) before the final fit, so a bright
    third kit cannot capture a cluster. Calibrated kit seeds from the review
    desk, when present, decide which cluster is side 1.
    """
    ids = [i for i, c in id_cols.items() if len(c) >= 3 and role_of.get(i) == PLAYER]
    if len(ids) < 4:
        return {}, {"method": "insufficient", "assigned": 0}
    med = np.asarray([np.median(np.asarray(id_cols[i]), axis=0) for i in ids], float)
    feat = np.column_stack((0.5 * med[:, 0], med[:, 1], med[:, 2]))
    weight = np.asarray([len(id_cols[i]) for i in ids], float)

    # Trimmed 2-means (Cuesta-Albertos, Gordaliza & Matrán 1997): every pair
    # of identities seeds a run, the 20% of identities farthest from their
    # centre are ignored when re-estimating, and the lowest trimmed inertia wins.
    # Referees and keepers therefore cannot capture one of the two clusters.
    n = len(ids)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    rng = np.random.default_rng(0)
    most = 300 if start is None else 8               # known centres: a few other starts are enough
    if len(pairs) > most:
        pairs = [pairs[k] for k in rng.choice(len(pairs), most, replace=False)]
    best = None
    for C in [feat[[i, j]].copy() for i, j in pairs] + ([np.asarray(start, float).copy()] if start is not None else []):
        for _ in range(15):
            dd = np.sqrt(((feat[:, None] - C[None]) ** 2).sum(2))
            near = dd.min(1)
            kept = near <= np.quantile(near, 0.8)
            lab = dd.argmin(1)
            newC = np.stack([np.average(feat[kept & (lab == k)], axis=0, weights=weight[kept & (lab == k)])
                             if (kept & (lab == k)).any() else C[k] for k in range(2)])
            if np.allclose(newC, C):
                break
            C = newC
        dd = np.sqrt(((feat[:, None] - C[None]) ** 2).sum(2))
        near = dd.min(1)
        kept = near <= np.quantile(near, 0.8)
        cost = float((weight[kept] * near[kept] ** 2).sum())
        balanced = min((dd.argmin(1)[kept] == 0).sum(), (dd.argmin(1)[kept] == 1).sum()) >= 2
        if balanced and (best is None or cost < best[0]):
            best = (cost, C)
    if best is None:
        return {}, {"method": "insufficient", "assigned": 0}
    C = best[1]
    d = np.sqrt(((feat[:, None] - C[None]) ** 2).sum(2))
    near = d.min(1)
    core = near <= np.quantile(near, 0.8)
    spread = np.median(near[core]) + 1e-6
    # inside a side's own spread; or an outlier that is still far nearer to one kit than
    # to the other (a shirt with another colour on its back). A referee is far from both.
    sep = float(np.linalg.norm(C[0] - C[1]))
    keep = (near <= 3.0 * spread + 6) | ((near <= 0.42 * d.max(1)) & (near <= 0.48 * sep))
    lab = d.argmin(1)
    if seeds is not None:
        s1 = np.r_[0.5 * seeds[1][0], seeds[1][1:]]
        s2 = np.r_[0.5 * seeds[2][0], seeds[2][1:]]
        if np.linalg.norm(C[0] - s2) + np.linalg.norm(C[1] - s1) < np.linalg.norm(C[0] - s1) + np.linalg.norm(C[1] - s2):
            lab = 1 - lab
            C = C[::-1]
    margin = np.abs(d[:, 0] - d[:, 1])
    if centres_out is not None:
        centres_out[:] = [C, 3.0 * spread + 6]
    out = {}
    for k, i in enumerate(ids):
        out[i] = 0 if (not keep[k] or margin[k] < 3.0) else int(lab[k]) + 1
    return out, {"method": "identity-level trimmed 2-means on CIELAB (L/2, a, b)",
                 "assigned": int(sum(v > 0 for v in out.values())),
                 "abstained": int(sum(v == 0 for v in out.values())), "kit_separation": round(sep, 1)}


def players_called_officials(id_cols, role_of, got, referee_role) -> Dict[int, int]:
    """Identities the detector calls officials although they wear a team's kit.

    The detector learned referees in yellow, black and red on grass; on another
    court a whole side in pink was called officials. A kit colour as close to a
    side as its own players are outweighs that label.
    """
    if not got:
        return {}
    C, reach = got
    close = max(9.0, (reach - 6.0) / 3.0 * 2.2)           # reach = 3 x median distance + 6
    out = {}
    for i, c in id_cols.items():
        if role_of.get(i) != referee_role or len(c) < 8:
            continue
        m = np.median(np.asarray(c, float), axis=0)
        d = np.linalg.norm(np.asarray(C) - np.array([0.5 * m[0], m[1], m[2]]), axis=1)
        if d.min() <= close and abs(d[0] - d[1]) >= 1.2 * d.min():
            out[i] = int(d.argmin()) + 1
    return out


class LiveSides:
    """Sides for the live view, decided per player and not per frame.

    Each player keeps the shirt colours of the last seconds. Every second all
    players are split again with :func:`split_sides`, and the two groups keep their
    numbers by staying nearest to the last centres (or to the saved kits). A player
    who has just appeared is placed by distance to the centres.
    """

    def __init__(self, seeds=None, keep: int = 60):
        self.seeds = seeds
        self.cols: Dict[int, deque] = defaultdict(lambda: deque(maxlen=keep))
        self.last_seen: Dict[int, int] = {}
        self.centres: Optional[np.ndarray] = None
        self.reach = 20.0
        self.side: Dict[int, int] = {}

    def add(self, pid: int, colour, frame: int) -> None:
        self.last_seen[pid] = frame
        if colour is not None and np.isfinite(colour).all():
            self.cols[pid].append(np.asarray(colour, float))

    def refit(self, frame: int, window: int = 1500) -> None:
        for pid in [p for p, f in self.last_seen.items() if frame - f > window]:
            self.cols.pop(pid, None); self.last_seen.pop(pid, None); self.side.pop(pid, None)
        rows = {p: list(c) for p, c in self.cols.items() if len(c) >= 3}
        got: list = []
        sides, _ = split_sides(rows, {p: PLAYER for p in rows}, self.seeds, got, self.centres)
        if not got:
            return
        C, reach = got
        if self.centres is not None and self.seeds is None:
            stay = np.linalg.norm(C[0] - self.centres[0]) + np.linalg.norm(C[1] - self.centres[1])
            swap = np.linalg.norm(C[0] - self.centres[1]) + np.linalg.norm(C[1] - self.centres[0])
            if swap < stay:
                C = C[::-1]
                sides = {p: (3 - t if t else 0) for p, t in sides.items()}
        self.centres, self.reach = np.ascontiguousarray(C), float(reach)
        self.side.update(sides)

    def of(self, pid: int) -> int:
        if pid in self.side:
            return self.side[pid]
        c = self.cols.get(pid)
        if self.centres is None or not c:
            return 0
        m = np.median(np.asarray(c), axis=0)
        d = np.linalg.norm(self.centres - np.array([0.5 * m[0], m[1], m[2]]), axis=1)
        sep = float(np.linalg.norm(self.centres[0] - self.centres[1]))
        ok = d.min() <= self.reach or (d.min() <= 0.42 * d.max() and d.min() <= 0.48 * sep)
        return 0 if not ok or abs(d[0] - d[1]) < 3.0 else int(d.argmin()) + 1

    @property
    def ready(self) -> bool:
        return self.centres is not None
