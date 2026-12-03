"""One training session measured by a vest alone: no camera needed.

Fed by the sensor hub with GPS (5 a second), inertial (50 a second) and heart
rate readings, it keeps the figures a coach works with: speed zones, sprints,
accelerations and braking by strength, steps and cadence, jumps, impacts, body
load, heart-rate zones, energy, and the path run. Everything is measured; a
figure whose sensor has not reported stays empty.

Definitions
  Speed zones    0, 7.2, 14.4, 19.8 and 25.2 km/h, the bands common in football.
  Effort         speed changing by 2, 3 or 4 m/s² or more over 0.6 s or longer.
  Body load      accumulated change of acceleration in g, / 100, as a 100 Hz
                 equivalent (Boyd, Ball & Aughey 2011).
  Jump           0.2 to 0.9 s of near weightlessness then a landing; the height
                 follows from the time in the air, h = g t² / 8.
  Step           a regular rise and fall of the trunk between 1.2 and 4 a second.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Deque, List, Optional, Tuple

from soccer_analytics.sensors.calibration import BodyLoad
from soccer_analytics.workload import TERRAIN_KT, energy_cost

ZONE_KMH = (0.0, 7.2, 14.4, 19.8, 25.2)
BIN_S = 30.0
G = 9.80665
M_PER_DEG = 111_320.0


class VestSession:
    MAX_GAP_S, MAX_ACC = 1.5, 9.0
    WEAK_FLOOR = 1.5                # m/s: below this a weak fix cannot tell walking from standing

    def __init__(self):
        self.reset()

    def reset(self, now: Optional[float] = None) -> None:
        self.t0 = now
        self.t_last = now
        # position and speed
        self.trail: Deque[Tuple[float, float, float, float, Optional[float]]] = deque(maxlen=10_800)
        self.zone_m, self.zone_s = [0.0] * 5, [0.0] * 5
        self.distance = self.top = self.energy_jkg = self.moving_s = self.gps_s = self.weak_s = self.lost_s = 0.0
        self._lost_t = float("inf")
        self.max_acc = self.max_dec = 0.0
        self.acc_bands, self.dec_bands = [0, 0, 0], [0, 0, 0]
        self.sprints = 0
        self.power = None
        self._gps: Deque[Tuple[float, float]] = deque(maxlen=16)
        self._effort = None                # (sign, start, strongest)
        self._sprint_from, self._sprint_counted = None, False
        self._trail_t = -1e9
        # movement
        self.load = self.peak_g = 0.0
        self.impacts = [0, 0, 0]           # 5-7, 7-9, 9+ g
        self.jumps: List[float] = []       # heights, m
        self.steps = 0
        self.cadence: Optional[float] = None
        self._body = BodyLoad()
        self._impact_t = self._step_t = -1e9
        self._impact_peak = 0.0
        self._fall_from = None
        self._flight = None                # (start, end) of a possible flight, waiting for the landing
        self._lp = self._bp = 0.0
        self._armed = False
        self._run: Deque[float] = deque(maxlen=8)
        self._load_hist: Deque[Tuple[float, float]] = deque(maxlen=800)
        self.accel_trace: Deque[Tuple[float, float]] = deque(maxlen=120)
        self._trace_t = -1e9
        # heart
        self.hr: Optional[float] = None
        self.hr_max = None
        self._hr_sum = 0.0
        self._hr_n = 0
        # 30-second bins
        self.bins: List[dict] = []

    # ------------------------------------------------------------------ time
    def _tick(self, t: float) -> float:
        if self.t0 is None:
            self.t0 = t
        self.t_last = t if self.t_last is None else max(self.t_last, t)
        return t - self.t0

    def _bin(self, t: float) -> Optional[dict]:
        rel = self._tick(t)
        if rel < 0:
            return None
        k = int(rel // BIN_S)
        if k > 2880:                        # a day: a clock fault, not a session
            return None
        while len(self.bins) <= k:
            self.bins.append({"load": 0.0, "dist": 0.0, "fast": 0.0, "top": 0.0, "hr": 0.0, "hr_n": 0})
        return self.bins[k]

    # ------------------------------------------------------------------- GPS
    def add_gps(self, t: float, speed: float, lat: Optional[float] = None, lon: Optional[float] = None, weak: bool = False, trusted: bool = True) -> None:
        b = self._bin(t)
        if b is None:
            return
        if not trusted:
            # movement that cannot be believed is left out, not counted as standing
            self.lost_s += min(self.MAX_GAP_S, max(0.0, t - self._lost_t))
            self._lost_t = t
            self._close_effort()
            self._gps.clear()
            self._sprint_from, self.power = None, None
            return
        self._lost_t = t
        speed = min(max(speed, 0.0), 11.5)
        prev = self._gps[-1] if self._gps else None
        self._gps.append((t, speed))
        if prev and 0 < t - prev[0] <= self.MAX_GAP_S:
            dt, mid = t - prev[0], 0.5 * (speed + prev[1])
            z = max(i for i, lo in enumerate(ZONE_KMH) if mid * 3.6 >= lo)
            # standing still on GPS reads a few tenths of a m/s, and over 1 m/s with few satellites
            step = mid * dt if mid >= (self.WEAK_FLOOR if weak else 0.3) else 0.0
            self.weak_s += dt if weak else 0.0
            self.distance += step
            self.zone_m[z] += step
            self.zone_s[z] += dt
            self.gps_s += dt
            self.moving_s += dt if mid >= 2.0 else 0.0
            b["dist"] += step
            b["fast"] += step if z >= 3 else 0.0
            b["top"] = max(b["top"], speed * 3.6)
            a = self._accel(t, speed)
            if a is not None:
                self.max_acc, self.max_dec = max(self.max_acc, a), max(self.max_dec, -a)
                self.power = min(120.0, max(0.0, energy_cost(a, TERRAIN_KT["grass"]) * mid))
                self.energy_jkg += max(0.0, self.power) * dt
                self._track_effort(t, a)
        elif prev:
            self._close_effort()
            self._gps.clear()
            self._gps.append((t, speed))
            self._sprint_from = None
        self.top = max(self.top, speed)
        if speed * 3.6 >= ZONE_KMH[4]:
            if self._sprint_from is None:
                self._sprint_from, self._sprint_counted = t, False
            if not self._sprint_counted and t - self._sprint_from >= 1.0:
                self.sprints, self._sprint_counted = self.sprints + 1, True
        else:
            self._sprint_from = None
        if lat is not None and lon is not None and t - self._trail_t >= 1.0 and not (weak and speed < self.WEAK_FLOOR):
            self._trail_t = t
            self.trail.append((round(t - self.t0, 1), round(lat, 7), round(lon, 7), round(speed, 2), self.hr))

    def _accel(self, t: float, v: float) -> Optional[float]:
        """Change of speed over about 0.6 s: long enough to see past GPS noise."""
        old = next(((tt, vv) for tt, vv in reversed(self._gps) if t - tt >= 0.55), None)
        if old is None or t - old[0] > 1.5:
            return None
        a = (v - old[1]) / (t - old[0])
        return a if abs(a) <= self.MAX_ACC else None

    def _track_effort(self, t: float, a: float) -> None:
        sign = 1 if a >= 2.0 else -1 if a <= -2.0 else 0
        if self._effort and self._effort[0] != sign:
            self._close_effort(t)
        if sign:
            if self._effort is None:
                self._effort = [sign, t, abs(a), t]
            else:
                self._effort[2] = max(self._effort[2], abs(a))
                self._effort[3] = t

    def _close_effort(self, t: Optional[float] = None) -> None:
        if self._effort is None:
            return
        sign, start, strongest, last = self._effort
        self._effort = None
        # the 0.6 s difference already spans time, so two samples in a row are an effort
        if last - start >= 0.15:
            bands = self.acc_bands if sign > 0 else self.dec_bands
            bands[2 if strongest >= 4 else 1 if strongest >= 3 else 0] += 1

    # -------------------------------------------------------------- movement
    def add_imu(self, t: float, accel_g: Tuple[float, float, float], still: bool = False) -> None:
        b = self._bin(t)
        if b is None:
            return
        mag = math.sqrt(sum(x * x for x in accel_g))
        d = self._body.add(accel_g, still)
        self.load += d
        b["load"] += d
        self._load_hist.append((t, self.load))
        self.peak_g = max(self.peak_g, mag)
        if mag >= 5.0:
            if t - self._impact_t >= 0.3:
                self.impacts[2 if mag >= 9 else 1 if mag >= 7 else 0] += 1
                self._impact_t, self._impact_peak = t, mag
            elif mag > self._impact_peak:             # the same knock, still rising
                old = 2 if self._impact_peak >= 9 else 1 if self._impact_peak >= 7 else 0
                new = 2 if mag >= 9 else 1 if mag >= 7 else 0
                self.impacts[old] -= 1
                self.impacts[new] += 1
                self._impact_peak = mag
        self._jump(t, mag)
        self._step(t, mag)
        if t - self._trace_t >= 0.1:
            self._trace_t = t
            self.accel_trace.append((round(t - self.t0, 2), round(abs(mag - 1.0), 3)))

    def imu_lost(self) -> None:
        """The motion sensor stopped making sense: do not bridge over the gap."""
        self._body.gap()
        self._fall_from = self._flight = None
        self._load_hist.clear()
        self._run.clear()
        self.cadence = None

    def _jump(self, t: float, mag: float) -> None:
        if mag < 0.4:
            if self._fall_from is None:
                self._fall_from = t
            return
        if self._fall_from is not None:
            air = t - self._fall_from
            self._flight = (self._fall_from, t) if 0.2 <= air <= 0.9 else None
            self._fall_from = None
        if self._flight:
            start, end = self._flight
            if t - end > 0.3:
                self._flight = None
            elif mag >= 2.0:
                air = end - start
                self.jumps.append(round(G * air * air / 8.0, 2))
                self._flight = None

    def _step(self, t: float, mag: float) -> None:
        # band of 1 to 4 a second: a slow average removes gravity, a short one the shake
        self._lp += 0.04 * (mag - self._lp) if self._lp else mag
        self._bp += 0.35 * ((mag - self._lp) - self._bp)
        if self._bp < 0.02:
            self._armed = True
        elif self._armed and self._bp > 0.08:
            self._armed = False
            gap = t - self._step_t
            if gap < 0.25:
                return
            self._step_t = t
            if gap > 0.85:
                self._run.clear()
                return
            self._run.append(gap)
            if len(self._run) >= 4:
                m = sum(self._run) / len(self._run)
                steady = max(abs(g - m) for g in self._run) < 0.35 * m
                if steady:
                    self.steps += 4 if len(self._run) == 4 else 1
                    self.cadence = round(60.0 / m)
        if t - self._step_t > 2.0:
            self.cadence = None

    # ----------------------------------------------------------------- heart
    def add_hr(self, t: float, bpm: float) -> None:
        b = self._bin(t)
        if b is None:
            return
        self.hr = round(float(bpm), 1)
        self.hr_max = max(self.hr_max or 0.0, self.hr)
        self._hr_sum += self.hr
        self._hr_n += 1
        b["hr"] += self.hr
        b["hr_n"] += 1

    def clear_hr(self) -> None:
        self.hr = None

    # --------------------------------------------------------------- results
    def load_rate(self, window_s: float = 20.0) -> Optional[float]:
        """Body load a minute over the last seconds: how hard the player works now."""
        h = self._load_hist
        if len(h) < 2:
            return None
        t1, l1 = h[-1]
        t0, l0 = next(((t, l) for t, l in h if t1 - t <= window_s), h[0])
        rate = (l1 - l0) / (t1 - t0) * 60 if t1 - t0 >= 5 else None
        return round(rate, 2) if rate is not None and rate < 60 else None      # no body works harder than that

    def timeline(self) -> List[dict]:
        return [{"load": round(b["load"], 3), "dist": round(b["dist"], 1), "fast": round(b["fast"], 1), "top": round(b["top"], 1),
                 "hr": round(b["hr"] / b["hr_n"]) if b["hr_n"] else None} for b in self.bins]

    def totals(self, mass_kg: Optional[float] = None) -> dict:
        has_gps = self.gps_s > 0
        minutes = self.gps_s / 60
        out = {
            "duration_s": round((self.t_last - self.t0) if self.t0 is not None else 0.0, 1),
            "body_load": round(self.load, 2), "impacts": list(self.impacts), "peak_g": round(self.peak_g, 1),
            "jumps": len(self.jumps), "best_jump_m": max(self.jumps) if self.jumps else None, "steps": self.steps,
            "gps_lost_s": round(self.lost_s, 1),
            "hr_avg": round(self._hr_sum / self._hr_n) if self._hr_n else None, "hr_max": round(self.hr_max) if self.hr_max else None,
        }
        out.update({
            "distance_m": round(self.distance, 1), "rate_m_min": round(self.distance / minutes, 1) if minutes >= 0.5 else None,
            "top_kmh": round(self.top * 3.6, 1), "zone_m": [round(x, 1) for x in self.zone_m], "zone_s": [round(x, 1) for x in self.zone_s],
            "fast_m": round(sum(self.zone_m[2:4]), 1), "high_speed_m": round(sum(self.zone_m[3:]), 1), "sprint_m": round(self.zone_m[4], 1),
            "sprints": self.sprints, "acc_bands": list(self.acc_bands), "dec_bands": list(self.dec_bands),
            "max_acc": round(self.max_acc, 1), "max_dec": round(self.max_dec, 1),
            "work_ratio": round(self.moving_s / self.gps_s, 3), "gps_weak_share": round(self.weak_s / self.gps_s, 3), "energy_jkg": round(self.energy_jkg, 1),
            "energy_kcal": round(self.energy_jkg * mass_kg / 4184) if mass_kg else None,
        } if has_gps else {"distance_m": None})
        return out
