"""Sensor calibration and filtering for the vest, all running on the host.

Each piece fixes a measured or well-documented error source:

* ``GyroBias``: MEMS gyro offset (MPU6050: up to +-20 deg/s at power-up,
  drifting about 0.02 deg/s per degC). Estimated only in windows that are
  genuinely still (low gyro variance and gravity-only acceleration), then
  tracked slowly so warm-up drift is followed without absorbing motion.
* ``AccelAutoCal``: per-axis offset and scale of the accelerometer without a
  calibration rig (Frosio, Pedersini & Borghese 2009, "Autocalibration of
  MEMS accelerometers", IEEE TIM). At rest the true reading has magnitude g in
  any orientation, so still poses in several orientations constrain the six
  unknowns; a least-squares fit runs once the poses span enough directions.
* ``BodyLoad``: accumulated change of acceleration in g, scaled by 1/100
  (Boyd et al. 2011; Barrett, Midgley & Lovell 2014), as a 100 Hz equivalent.
* ``ImuFault``: refuses readings from a sensor that has lost contact.
* ``BatteryGauge``: charge that reads the same on and off the charger.
* ``GpsKalman``: constant-velocity Kalman filter in local metres. Speed comes
  from the receiver's Doppler measurement (RMC), which is several times more
  accurate than differencing noisy positions (Townshend et al. 2008), and
  distance is integrated from the filtered velocity so standing still does
  not accumulate position jitter as distance.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Dict, List, Optional, Tuple

import numpy as np

G = 9.80665


# --------------------------------------------------------------------- gyro --
class GyroBias:
    def __init__(self, fs: float = 50.0, still_s: float = 1.0, track_alpha: float = 0.05):
        self.n = max(10, int(fs * still_s))
        self.win: deque = deque(maxlen=self.n)
        self.amag: deque = deque(maxlen=self.n)
        self.bias = np.zeros(3)
        self.calibrated = False
        self.alpha = track_alpha
        self.windows = 0

    def update(self, gyro_raw: np.ndarray, accel: np.ndarray, accel_tolerance: float = 0.35) -> bool:
        """Feed one raw sample; returns True while the device is still.

        Still means a steady gravity-only reading (within ``accel_tolerance`` of
        g, which the caller widens before the accelerometer is calibrated) and
        a gyro that barely moves over the whole window."""
        mag = float(np.linalg.norm(accel))
        still_now = abs(mag - G) < accel_tolerance and \
            float(np.linalg.norm(gyro_raw - self.bias)) < (0.6 if not self.calibrated else 0.08)
        if not still_now:
            self.win.clear()
            self.amag.clear()
            return False
        self.win.append(np.asarray(gyro_raw, float))
        self.amag.append(mag)
        if len(self.win) < self.n:
            return False
        w = np.asarray(self.win)
        if float(np.max(np.std(w, axis=0))) > 0.01 or float(np.std(self.amag)) > 0.08:   # someone is touching it
            self.win.popleft()
            self.amag.popleft()
            return False
        m = w.mean(axis=0)
        self.bias = m if not self.calibrated else (1 - self.alpha) * self.bias + self.alpha * m
        self.calibrated = True
        self.windows += 1
        self.win.clear()
        self.amag.clear()
        return True


# -------------------------------------------------------------------- accel --
class AccelAutoCal:
    def __init__(self, min_poses: int = 6, min_sep_deg: float = 30.0):
        self.poses: List[np.ndarray] = []
        self.min_poses = min_poses
        self.min_cos = math.cos(math.radians(min_sep_deg))
        self.bias = np.zeros(3)
        self.scale = np.ones(3)
        self.calibrated = False
        self.residual_g: Optional[float] = None

    def add_still_mean(self, accel_mean: np.ndarray) -> bool:
        """Add the mean raw acceleration of a still window; refit if it is a new pose."""
        a = np.asarray(accel_mean, float)
        u = a / max(np.linalg.norm(a), 1e-9)
        if any(float(u @ (p / np.linalg.norm(p))) > self.min_cos for p in self.poses):
            return False
        # a chip that answers with something far from one g is faulty, not tilted
        if abs(np.linalg.norm(a) - G) > 0.15 * G:
            return False
        self.poses.append(a)
        if len(self.poses) > 24:
            self.poses.pop(0)
        return self.fit()

    def _spans(self) -> bool:
        U = np.asarray([p / np.linalg.norm(p) for p in self.poses])
        # every axis must have been seen pointing both up and down at least partly
        return bool(np.all(U.max(axis=0) > 0.5) and np.all(U.min(axis=0) < -0.5))

    # MPU-6050 data sheet (PS-MPU-6000A, section 6.2): zero-g output +-50 mg on
    # X and Y and +-80 mg on Z, scale +-3 %. They are one-sigma priors here, so a
    # few poses already take out what they can see and nothing more.
    PRIOR_BIAS = np.array([0.050, 0.050, 0.080]) * G
    PRIOR_SCALE = 0.03
    POSE_SIGMA = 0.01                        # m/s2, the mean of a one-second still window

    def fit(self) -> bool:
        if not self.poses:
            return False
        from scipy.optimize import least_squares
        A = np.asarray(self.poses)

        def res(p):
            return np.r_[(np.linalg.norm((A - p[:3]) * p[3:], axis=1) - G) / self.POSE_SIGMA,
                         p[:3] / self.PRIOR_BIAS, (p[3:] - 1.0) / self.PRIOR_SCALE]
        sol = least_squares(res, np.r_[np.zeros(3), np.ones(3)])
        b, s = sol.x[:3], sol.x[3:]
        rms = float(np.sqrt(np.mean((np.linalg.norm((A - b) * s, axis=1) - G) ** 2))) / G
        if rms >= 0.02 or np.any(np.abs(s - 1) > 0.12) or np.any(np.abs(b) > 2.0):
            return False
        self.bias, self.scale, self.residual_g = b, s, rms
        full = len(self.poses) >= self.min_poses and self._spans()
        newly = full and not self.calibrated
        self.calibrated = full
        return newly or full

    def apply(self, a_raw: np.ndarray) -> np.ndarray:
        return (np.asarray(a_raw, float) - self.bias) * self.scale


# ----------------------------------------------------------------- body load --
class BodyLoad:
    """Accumulated change of acceleration, in g, divided by 100.

    The published measure (Boyd, Ball & Aughey 2011; Barrett, Midgley & Lovell
    2014) is defined on 100 samples a second. The vest sends 50, low-pass
    filtered at 21 Hz, so the reading half-way between two samples is fixed by
    its neighbours: a four-point interpolation restores it and the sum is taken
    over 100 steps a second. On simulated runs the plain 50 Hz sum is 1.9 to 2.6 %
    under the 100 Hz value and this one 0.7 to 1.2 % (tests). While the vest is still the
    sum stops, because sensor noise alone (data sheet 400 ug per root hertz)
    would add about 5 units an hour."""

    def __init__(self):
        self.total = 0.0
        self._w: deque = deque(maxlen=4)

    def add(self, a_g, still: bool = False) -> float:
        """Add one sample; returns the load of the step two samples back."""
        self._w.append((float(a_g[0]), float(a_g[1]), float(a_g[2])))
        if len(self._w) < 4 or still:
            return 0.0
        a0, a1, a2, a3 = self._w
        m = tuple((9.0 * (p + q) - (o + r)) / 16.0 for o, p, q, r in zip(a0, a1, a2, a3))
        step = (math.dist(a1, m) + math.dist(m, a2)) / 100.0
        self.total += step
        return step

    def gap(self) -> None:
        self._w.clear()


def player_load(accel_g: np.ndarray) -> float:
    """Body load of an (n,3) series in g, as a 100 Hz equivalent."""
    b = BodyLoad()
    for a in np.asarray(accel_g, float):
        b.add(a)
    return b.total


# ------------------------------------------------------------------ IMU fault --
class ImuFault:
    """Tells a broken motion sensor from a moving player.

    A loose wire or a supply dip makes the chip repeat the same three numbers,
    or zeros, at values no body holds. A real sensor never repeats a reading
    exactly while it is far from one g: its own noise (2.3 mg rms behind the
    21 Hz filter, five counts) moves the last digits. So the same triple twice
    within half a second, away from one g, is a fault. Samples wait 0.16 s before
    they are used, which lets the first bad ones be thrown away as well.
    """

    WINDOW, CLEAR, WAIT = 25, 100, 8            # samples; 50 a second
    RAIL = 156.5                                # m/s2, the +-16 g end of the scale

    def __init__(self):
        self.recent: deque = deque(maxlen=self.WINDOW)
        self.fault = False
        self._good = 0

    def update(self, a_mps2, gyro_rads) -> bool:
        a = tuple(round(float(x), 3) for x in a_mps2)
        g = math.sqrt(sum(x * x for x in a)) / 9.80665
        spin = math.sqrt(sum(float(x) ** 2 for x in gyro_rads))
        dead = not any(a)                        # exact zeros on all three axes: even free fall shows noise
        far = abs(g - 1.0) > 0.4 or spin > 8.0
        self.recent.append(a if far else None)
        odd = [x for x in self.recent if x is not None]
        railed = sum(1 for x in odd if max(abs(v) for v in x) >= self.RAIL) >= 2
        bad = dead or railed or len(odd) != len(set(odd))
        if bad:
            self.fault, self._good = True, 0
        elif self.fault:
            self._good += 1
            if self._good >= self.CLEAR:         # two clean seconds before it is trusted again
                self.fault = False
                self.recent.clear()
        return bad or self.fault


# --------------------------------------------------------------------- GNSS --
class GpsTrust:
    """Is the movement seen by GPS real?

    Beside a wall or under a roof the positions wander by tens of metres while the
    player stands still. Two signs give it away: the positions move and the Doppler
    speed does not, and with too few satellites the receiver freezes the height.
    """

    SPAN_S, FLAT_S = 3.0, 6.0       # s of fixes compared
    UP_S, DOWN_S = 1.5, 0.8         # s of agreement to start, of disagreement to stop
    PLACE_S = 20.0                  # s of fixes the resting place is taken from

    def __init__(self):
        self.ok = False
        self._origin: Optional[Tuple[float, float]] = None
        self._q: deque = deque(maxlen=200)        # t, east, north, ve, vn, usable, height
        self._flip: Optional[float] = None

    def add(self, t: float, lat: float, lon: float, speed: Optional[float], course: Optional[float],
            hdop: Optional[float], sats: Optional[int], alt: Optional[float] = None) -> bool:
        if self._q and t - self._q[-1][0] > 5.0 or self._q and t <= self._q[-1][0]:
            self._q.clear()
            self.ok, self._flip = False, None
        if self._origin is None:
            self._origin = (lat, lon)
        k = 111_320.0
        e, n = (lon - self._origin[1]) * k * math.cos(math.radians(self._origin[0])), (lat - self._origin[0]) * k
        v, c = float(speed or 0.0), math.radians(float(course or 0.0))
        usable = (sats is None or sats >= 5) and (hdop is None or hdop <= 4.0) and (speed is None or v < 1.0 or course is not None)
        self._q.append((t, e, n, v * math.sin(c), v * math.cos(c), usable, alt, sats, speed is not None))
        good = self._good(t)
        if good == self.ok:
            self._flip = None
        else:
            self._flip = t if self._flip is None else self._flip
            if t - self._flip >= (self.UP_S if good else self.DOWN_S):
                self.ok, self._flip = good, None
        return self.ok

    def _good(self, t: float) -> bool:
        w = [r for r in self._q if t - r[0] <= self.SPAN_S]
        if len(w) < 3 or w[-1][0] - w[0][0] < 2.0 or not all(r[5] for r in w):
            return False
        if w[-1][7] is not None and w[-1][7] <= 5:
            alt = [r[6] for r in self._q if t - r[0] <= self.FLAT_S and r[6] is not None]
            if len(alt) >= 8 and max(alt) - min(alt) < 0.15:
                return False                                   # height held: two-dimensional fix
        if not all(r[8] for r in w):
            return True                                        # no speed to compare with
        a = np.array([r[:5] for r in w], float)
        dt = np.diff(a[:, 0])
        moved = a[-1, 1:3] - a[0, 1:3]
        flown = (0.5 * (a[1:, 3:5] + a[:-1, 3:5]) * dt[:, None]).sum(axis=0)
        return float(np.linalg.norm(moved - flown)) <= max(1.5, 0.3 * max(float(np.linalg.norm(moved)), float(np.linalg.norm(flown))))

    def place(self, t: float) -> Optional[Tuple[float, float, float]]:
        """Latitude, longitude and spread (m) of the latest fixes."""
        w = [r for r in self._q if t - r[0] <= self.PLACE_S]
        if not w:
            return None
        a = np.array([r[1:3] for r in w], float)
        e, n = np.median(a, axis=0)
        k = 111_320.0
        lat0, lon0 = self._origin
        return (float(lat0 + n / k), float(lon0 + e / (k * math.cos(math.radians(lat0)))),
                float(np.percentile(np.hypot(a[:, 0] - e, a[:, 1] - n), 68)))


class GpsKalman:
    """Position + velocity in local east/north metres, 1 kHz-free and stateless
    about wall time: call ``update`` with each fix's own timestamp."""

    UERE_M = 2.5            # user equivalent range error for a patch-antenna receiver
    DOPPLER_SIGMA = 0.25    # m/s, single-frequency Doppler speed under motion
    ACCEL_SIGMA = 3.0       # m/s^2 process noise: football accelerations
    MAX_SPEED = 11.5        # m/s, above any player's top speed

    def __init__(self):
        self.origin: Optional[Tuple[float, float]] = None
        self.x: Optional[np.ndarray] = None            # [e, n, ve, vn]
        self.P = np.eye(4) * 100.0
        self.t: Optional[float] = None
        self.distance_m = 0.0
        self.rejected = 0

    def _enu(self, lat: float, lon: float) -> np.ndarray:
        lat0, lon0 = self.origin
        k = 111_320.0
        return np.array([(lon - lon0) * k * math.cos(math.radians(lat0)), (lat - lat0) * k])

    def update(self, t: float, lat: float, lon: float, speed_mps: Optional[float] = None,
               course_deg: Optional[float] = None, hdop: Optional[float] = None,
               sats: Optional[int] = None, count: bool = True) -> Optional[dict]:
        if sats is not None and sats < 5 or hdop is not None and hdop > 4.0:
            self.rejected += 1
            return None
        if self.origin is None:
            self.origin = (lat, lon)
        z = self._enu(lat, lon)
        if self.x is None:
            self.x, self.t = np.r_[z, 0.0, 0.0], t
            return self.state()
        dt = t - self.t
        if dt <= 0.0:
            return self.state()
        if dt > 5.0:
            # out of sight for a while (tunnel, indoors): start again from this fix.
            # Keeping the old time would reject every later fix as well.
            self.x, self.P, self.t = np.r_[z, 0.0, 0.0], np.eye(4) * 100.0, t
            return self.state()
        F = np.eye(4); F[0, 2] = F[1, 3] = dt
        q = self.ACCEL_SIGMA ** 2
        Q = q * np.array([[dt**4 / 4, 0, dt**3 / 2, 0], [0, dt**4 / 4, 0, dt**3 / 2],
                          [dt**3 / 2, 0, dt**2, 0], [0, dt**3 / 2, 0, dt**2]])
        x = F @ self.x
        P = F @ self.P @ F.T + Q
        H, Rm, zz = [np.eye(2, 4)], [np.eye(2) * (self.UERE_M * (hdop or 1.5)) ** 2], [z]
        if speed_mps is not None and course_deg is not None and np.isfinite(speed_mps) and np.isfinite(course_deg):
            c = math.radians(course_deg)
            v = np.array([speed_mps * math.sin(c), speed_mps * math.cos(c)])
            H.append(np.hstack([np.zeros((2, 2)), np.eye(2)]))
            Rm.append(np.eye(2) * self.DOPPLER_SIGMA ** 2 + (np.eye(2) * 0.5 ** 2 if speed_mps < 1.0 else 0))
            zz.append(v)
        Hm = np.vstack(H)
        Rb = np.zeros((2 * len(Rm), 2 * len(Rm)))
        for k, r in enumerate(Rm):
            Rb[2 * k:2 * k + 2, 2 * k:2 * k + 2] = r
        innov = np.concatenate(zz) - Hm @ x
        S = Hm @ P @ Hm.T + Rb
        if float(innov @ np.linalg.solve(S, innov)) > 30.0:      # chi-square gate: a multipath jump
            self.rejected += 1
            self.x, self.P, self.t = x, P, t
            return self.state()
        K = P @ Hm.T @ np.linalg.inv(S)
        x = x + K @ innov
        P = (np.eye(4) - K @ Hm) @ P
        sp = float(np.hypot(x[2], x[3]))
        if sp > self.MAX_SPEED:
            x[2:] *= self.MAX_SPEED / sp
        mean_speed = 0.5 * (float(np.hypot(self.x[2], self.x[3])) + float(np.hypot(x[2], x[3])))
        if count and mean_speed > 0.3:                             # below walking pace: no distance
            self.distance_m += mean_speed * dt
        self.x, self.P, self.t = x, P, t
        return self.state()

    def hold(self) -> dict:
        """Zero velocity, known from the motion sensor."""
        self.x[2:] = 0.0
        self.P[2:, :] = self.P[:, 2:] = 0.0
        self.P[2, 2] = self.P[3, 3] = 0.01
        return self.state()

    def latlon(self) -> Tuple[float, float]:
        lat0, lon0 = self.origin
        k = 111_320.0
        return float(lat0 + self.x[1] / k), float(lon0 + self.x[0] / (k * math.cos(math.radians(lat0))))

    def state(self) -> dict:
        e, n, ve, vn = self.x
        return {"east_m": float(e), "north_m": float(n), "speed_mps": float(np.hypot(ve, vn)),
                "course_deg": float(math.degrees(math.atan2(ve, vn)) % 360), "distance_m": round(self.distance_m, 1),
                "pos_sigma_m": float(math.sqrt(max(self.P[0, 0], self.P[1, 1]))), "rejected": self.rejected}


# ------------------------------------------------------------------- battery --
# Resting voltage of a lithium-polymer cell against charge, for one cell.
OCV_V = [3.27, 3.61, 3.69, 3.71, 3.73, 3.75, 3.77, 3.79, 3.80, 3.82, 3.84, 3.85, 3.87, 3.91, 3.95, 3.98, 4.02, 4.08, 4.11, 4.15, 4.20]
OCV_P = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100]


def charge_from_rest(volts: float) -> float:
    return float(np.interp(volts, OCV_V, OCV_P))


class BatteryGauge:
    """Battery charge that reads the same on and off the charger.

    The voltage at the pin is not the cell's resting voltage. The vest draws
    about 0.19 A, which pulls it down; the TP4056 pushes 1 A in, which lifts it.
    Both act through the same resistance (cell, protection board, wires). On 26
    November 2026 the vest's own log shows 4.09 V on charge and 3.79 V a minute
    later off it: 0.30 V for a change of 1.0 A, so 0.30 ohm. Read directly, that
    was 95 % and then 43 % for a cell that had not changed.

    So the gauge keeps the charge itself: it counts the current in and out, and
    leans slowly on the corrected voltage. A step of 0.12 V or more marks the
    charger being connected or removed, and each step refines the resistance."""

    CAPACITY_AH, LOAD_A, CHARGE_A, CV_V, END_A = 3.0, 0.19, 1.0, 4.20, 0.10
    R0, STEP_V, TAU_S = 0.30, 0.12, 1200.0

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self.soc: Optional[float] = None
        self.charging = False
        self.r, self.scale = self.R0, 1.0
        self._v: deque = deque(maxlen=5)           # a median of 10 s: Wi-Fi bursts pull single readings down
        self._hist: deque = deque(maxlen=360)      # (t, median volts), 12 minutes
        self._t: Optional[float] = None
        self._saved = -1e9
        self._before: Optional[dict] = None
        self._doubt: Optional[float] = None
        if path:
            try:
                import json
                with open(path, encoding="utf-8") as fh:
                    d = json.load(fh)
                self.r = min(0.5, max(0.1, float(d.get("ohm", self.R0))))
                self.scale = min(1.1, max(0.9, float(d.get("scale", 1.0))))
                self._before = d
            except (OSError, ValueError, TypeError):
                pass

    def _current(self) -> float:
        """Amperes into the cell: positive while charging."""
        if not self.charging:
            return -self.LOAD_A
        rest = float(np.interp(self.soc if self.soc is not None else 50.0, OCV_P, OCV_V))
        tapered = (self.CV_V - rest) / self.r       # constant voltage: what the resistance still lets in
        return max(0.0, min(self.CHARGE_A - self.LOAD_A, tapered))

    def _from_voltage(self, v: float, charging: bool) -> float:
        i = (self.CHARGE_A - self.LOAD_A) if charging else -self.LOAD_A
        return charge_from_rest(v - i * self.r)

    def update(self, now_s: float, volts: Optional[float], wall_s: Optional[float] = None) -> Optional[Dict[str, object]]:
        if volts is None or not np.isfinite(volts) or not 2.8 < volts < 4.5:
            return None
        self._v.append(float(volts) * self.scale)
        v = float(np.median(self._v))
        dt = 0.0 if self._t is None else max(0.0, now_s - self._t)
        self._t = now_s
        if dt > 120.0 and self.soc is not None:
            # readings stopped for a while: the charger may have come or gone unseen
            self._v = deque([float(volts) * self.scale], maxlen=5)
            v = self._v[0]
            self._hist.clear()
            self._anchor(v, self.soc, dt / 3600.0)
            dt = 0.0
        self._hist.append((now_s, v))
        if self.soc is None:
            d = self._before or {}
            age = (wall_s - d["at"]) / 3600.0 if wall_s and d.get("at") else None
            if age is not None and 0 <= age < 12 and d.get("soc") is not None:
                self._anchor(v, float(d["soc"]), age)
            else:
                self.soc = self._from_voltage(v, False)
        else:
            self._steps(now_s, v)
            self.soc += 100.0 * self._current() * dt / 3600.0 / self.CAPACITY_AH
            near_top = self.charging and v >= self.CV_V - 0.03      # the voltage says nothing while it is held there
            if not near_top:
                self.soc += (self._from_voltage(v, self.charging) - self.soc) * min(1.0, dt / self.TAU_S)
            self.soc = min(100.0, max(0.0, self.soc))
        if self.path and now_s - self._saved >= 60:
            self._save(now_s, wall_s)
        return self._report(v)

    def _anchor(self, v: float, was: float, hours: float) -> None:
        """Pick the story that fits what was left ``hours`` ago: on battery or on charge."""
        per_h = 100.0 / self.CAPACITY_AH
        off, on = self._from_voltage(v, False), self._from_voltage(v, True)
        low, high = was - hours * per_h * self.LOAD_A * 1.5, was + hours * per_h * (self.CHARGE_A - self.LOAD_A)
        miss = lambda x: max(0.0, low - x, x - high)
        self.charging = miss(on) + 4.0 < miss(off)
        seen = on if self.charging else off
        self.soc = min(100.0, max(0.0, min(max(seen, low), high)))
        self._doubt = None

    def _steps(self, now_s: float, v: float) -> None:
        past = [x for t, x in self._hist if 8.0 <= now_s - t <= 60.0]
        if len(past) < 3 or len(self._v) < 5:
            return
        step = v - float(np.median(past))
        if abs(step) >= self.STEP_V and (step > 0) != self.charging:
            self.charging = step > 0
            # the same cell a minute apart: the change is resistance and nothing else
            self.r = min(0.5, max(0.1, 0.7 * self.r + 0.3 * abs(step) / self.CHARGE_A))
            self._hist.clear()
            self._doubt = None
            return
        # if the other story has fitted clearly better for a minute, it is the true one
        now_fit, other = abs(self._from_voltage(v, self.charging) - self.soc), abs(self._from_voltage(v, not self.charging) - self.soc)
        if other + 12.0 < now_fit:
            self._doubt = self._doubt if self._doubt is not None else now_s
            if now_s - self._doubt >= 60.0:
                self.charging, self._doubt = not self.charging, None
                self._hist.clear()
                return
        else:
            self._doubt = None
        old = [x for t, x in self._hist if now_s - t >= 540.0]
        if len(old) >= 5 and not self.charging and v - float(np.median(old)) > 0.012:
            on = self._from_voltage(v, True)        # climbing for nine minutes: a charger, if the level agrees
            if abs(on - self.soc) < 20.0 or self.soc > 80.0:
                self.charging = True
                self.soc = min(self.soc, max(on, self.soc - 20.0))
            self._hist.clear()

    def set_meter(self, volts: float) -> float:
        """A multimeter reading at the cell corrects the divider's tolerance."""
        if not self._v or not 3.0 < volts < 4.4:
            raise ValueError("no battery reading to compare with")
        self.scale = min(1.1, max(0.9, self.scale * volts / float(np.median(self._v))))
        self._v.clear()
        self._hist.clear()
        self.soc = None
        self._saved = -1e9
        return self.scale

    def _save(self, now_s: float, wall_s: Optional[float]) -> None:
        import json
        import os
        self._saved = now_s
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"soc": round(self.soc, 1), "charging": self.charging, "ohm": round(self.r, 3), "scale": round(self.scale, 4), "at": wall_s}, fh)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _report(self, v: float) -> Dict[str, object]:
        i = self._current()
        if self.charging:
            left, full = None, round((100 - self.soc) * self.CAPACITY_AH / 100 / max(i, 0.25) * 60)
            if i <= self.END_A or self.soc >= 99.5:
                full = 0
        else:
            left, full = round(self.soc / 100 * self.CAPACITY_AH / self.LOAD_A * 60), None
        return {"pct": round(self.soc, 1), "volts": round(v, 3), "charging": self.charging, "minutes_left": left, "minutes_to_full": full,
                "ohm": round(self.r, 2), "level": "low" if not self.charging and self.soc < 15 else "ok"}
