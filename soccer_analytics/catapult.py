"""Transparent football physical-load features from calibrated vision and IMU.

The centrepiece is **metabolic power** (di Prampero 2005 / Osgnach 2010): the
energy cost of accelerated running on grass is estimated from instantaneous
speed and acceleration, giving an external-load estimate. It supports
within-system comparisons after camera validation; it is not claimed to
reproduce a commercial device.

Inputs come from the Kalman filter (:mod:`soccer_analytics.filters`), which
supplies smooth velocity and acceleration, essential, because metabolic power is
extremely sensitive to acceleration noise.

Metrics produced per player:
  * total distance + distance in speed zones (walk/jog/run/HSR/sprint)
  * high-speed-running distance, sprint efforts
  * high acceleration / deceleration efforts
  * metabolic power (avg / peak), high-metabolic-power distance, energy (kcal)
  * vision acceleration-load proxy and, if worn, tri-axial IMU PlayerLoad
  * HR average / drift, Edwards TRIMP from the chest ECG, and cross-session ACWR

Pure NumPy, unit-testable.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from typing import Dict, List, Optional, Tuple

import numpy as np

from .loadtypes import WorkloadFeatures

G = 9.81

# speed zones (m/s): lower-inclusive bounds. km/h in comments.
SPEED_ZONES = [
    ("walk", 0.0, 2.0),     # <7.2
    ("jog", 2.0, 4.0),      # 7.2-14.4
    ("run", 4.0, 5.5),      # 14.4-19.8
    ("hsr", 5.5, 7.0),      # 19.8-25.2
    ("sprint", 7.0, 99.0),  # >25.2
]
HSR_SPEED = 5.5
SPRINT_SPEED = 7.0
ACC_THRESH = 2.0            # m/s², high acceleration effort
DEC_THRESH = 2.0           # m/s², high deceleration effort
HIGH_METABOLIC = 20.0      # W/kg, high metabolic power threshold (Osgnach)


# Terrain constant KT (Osgnach et al. 2010): running on natural grass costs about
# 29 % more than on a hard surface; artificial turf is treated like grass; a
# futsal court is a hard floor.
TERRAIN_KT = {"grass": 1.29, "turf": 1.29, "court": 1.0}


def energy_cost(a_forward: float, kt: float = 1.0) -> float:
    """Energy cost of running (J/kg/m) at forward acceleration ``a_forward`` (m/s²),
    di Prampero equivalent-slope model with the Minetti gradient-cost polynomial,
    times the terrain constant ``kt``. On a hard flat surface at constant speed
    this is 3.6 J/kg/m; on grass (kt 1.29) 4.64 J/kg/m."""
    es = a_forward / G                          # equivalent slope
    es = max(-0.45, min(0.45, es))              # Minetti model validity range
    em = math.sqrt(es * es + 1.0)               # equivalent mass ratio
    c = (155.4 * es**5 - 30.4 * es**4 - 43.3 * es**3
         + 46.3 * es**2 + 19.5 * es + 3.6)
    return c * em * kt


def _zone(speed: float) -> str:
    for name, lo, hi in SPEED_ZONES:
        if lo <= speed < hi:
            return name
    return "sprint"


MAX_SPEED = 11.0         # m/s: faster than any footballer, so a tracking jump
MAX_ACCEL = 6.0          # m/s²: about the most a player can speed up or slow down
SPRINT_HOLD_S = 1.0      # a sprint is held at least this long
EFFORT_HOLD_S = 0.4      # an acceleration or deceleration effort likewise


class _Acc:
    def __init__(self):
        self.dist = 0.0
        self.zones = defaultdict(float)
        self.hsr = 0.0
        self.sprints = 0
        self.in_sprint = False
        self.accel_efforts = 0
        self.in_acc = False
        self.decel_efforts = 0
        self.in_dec = False
        self.sprint_t = self.acc_t = self.dec_t = 0.0   # how long each effort has been held
        self.s_ema = None                               # smoothed speed
        self.sp_hist = deque()                          # (time, smoothed speed) over the last second
        self.pl_vision = 0.0
        self.pl_imu = 0.0
        self.top = 0.0
        self.power_sum = 0.0
        self.power_peak = 0.0
        self.power_n = 0
        self.energy_jkg = 0.0
        self.high_met = 0.0
        self.hr = deque(maxlen=120)
        self.hr_early = []
        self.hr_sum = 0.0
        self.hr_count = 0
        self.hr_max = 0.0
        self.trimp = 0.0
        self.hr_time = 0.0
        self.t = 0.0
        self._last_a = None      # last positional accel vector
        self._last_imu = None    # last IMU accel vector


# Edwards (1993) summated heart-rate zones: minutes in 50-60, 60-70, 70-80,
# 80-90 and 90-100 % of maximum heart rate weighted 1 to 5. Without a measured
# maximum, 200 bpm (a typical value for players around 20) is used, raised to
# the highest valid ECG reading seen.


def trimp_weight(hr: float, hr_max: float) -> int:
    pct = hr / hr_max
    return 0 if pct < 0.5 else min(5, int((pct - 0.5) * 10) + 1)


class LoadEngine:
    """Per-player Catapult-style load accumulator."""

    def __init__(self, mass_kg: float = 75.0, terrain: str = "grass"):
        self.mass = mass_kg
        self.kt = TERRAIN_KT.get(terrain, 1.29)
        self._acc: Dict[int, _Acc] = defaultdict(_Acc)
        self._history: Dict[int, List[float]] = {}
        self._mass_of: Dict[int, float] = {}
        self._hr_max_of: Dict[int, float] = {}        # the wearer's tested or age-based maximum

    def reset(self) -> None:
        """Start a new session (a looping clip's next pass): no carried-over load."""
        self._acc.clear()

    def set_mass(self, player_id: int, kg: float):
        self._mass_of[player_id] = kg

    def set_hr_max(self, player_id: int, bpm: float):
        """Training load needs the wearer's own maximum; without it none is counted."""
        self._hr_max_of[player_id] = float(bpm)

    def set_history(self, player_id: int, past_session_loads: List[float]):
        self._history[int(player_id)] = list(past_session_loads)

    def update(self, player_id: int, dt: float,
               vel: Tuple[float, float], acc: Tuple[float, float],
               hr: Optional[float] = None,
               imu_accel: Optional[Tuple[float, float, float]] = None):
        """Fold one frame of smoothed (Kalman) motion + optional wearable data."""
        a = self._acc[player_id]
        if dt <= 0:
            return
        a.t += dt
        vx, vy = vel
        ax, ay = acc
        speed = math.hypot(vx, vy)
        if speed > MAX_SPEED:            # faster than any footballer: a tracking jump
            return
        amag = math.hypot(ax, ay)
        if amag > MAX_ACCEL:             # no body changes speed this fast: noise
            ax, ay = ax * MAX_ACCEL / amag, ay * MAX_ACCEL / amag
        a.top = max(a.top, speed)

        # distance + speed zones
        step = speed * dt
        a.dist += step
        a.zones[_zone(speed)] += step
        if speed >= HSR_SPEED:
            a.hsr += step
        # sprint efforts (rising edge with hysteresis so speed hovering around the
        # 7 m/s threshold doesn't count many spurious sprints)
        # an effort counts once it has been held (a sprint 1 s, a speed change
        # 0.4 s), as sports-science software does; a one-frame spike is not one
        if speed >= SPRINT_SPEED:
            a.sprint_t += dt
            if a.sprint_t >= SPRINT_HOLD_S and not a.in_sprint:
                a.sprints += 1
                a.in_sprint = True
        elif speed < SPRINT_SPEED - 0.5:
            a.in_sprint, a.sprint_t = False, 0.0

        # forward (along-track) acceleration
        # Forward acceleration as the change in smoothed speed over one second.
        # Projecting the tracker's acceleration onto the running direction is
        # biased: position jitter moves velocity and acceleration together, so
        # it reads as speeding up and almost never as braking.
        a.s_ema = speed if a.s_ema is None else a.s_ema + (dt / (0.3 + dt)) * (speed - a.s_ema)
        a.sp_hist.append((a.t, a.s_ema))
        while len(a.sp_hist) > 2 and a.t - a.sp_hist[0][0] > 1.0:
            a.sp_hist.popleft()
        span = a.t - a.sp_hist[0][0]
        a_fwd = (a.s_ema - a.sp_hist[0][1]) / span if span >= 0.5 else 0.0
        a_fwd = max(-MAX_ACCEL, min(MAX_ACCEL, a_fwd))
        # accel / decel efforts (hysteresis)
        if a_fwd >= ACC_THRESH:
            a.acc_t += dt
            if a.acc_t >= EFFORT_HOLD_S and not a.in_acc:
                a.accel_efforts += 1; a.in_acc = True
        elif a_fwd < ACC_THRESH * 0.5:
            a.in_acc, a.acc_t = False, 0.0
        if a_fwd <= -DEC_THRESH:
            a.dec_t += dt
            if a.dec_t >= EFFORT_HOLD_S and not a.in_dec:
                a.decel_efforts += 1; a.in_dec = True
        elif a_fwd > -DEC_THRESH * 0.5:
            a.in_dec, a.dec_t = False, 0.0

        # metabolic power (di Prampero), needs smooth accel from Kalman.
        # Clamp to a physiological ceiling so a bad-calibration / tracking spike
        # cannot blow up energy totals (elite peaks are ~50-100 W/kg).
        p = min(energy_cost(a_fwd, self.kt) * a.s_ema, 120.0)    # W/kg
        a.power_sum += p; a.power_n += 1
        a.power_peak = max(a.power_peak, p)
        a.energy_jkg += p * dt
        if p >= HIGH_METABOLIC:
            a.high_met += step

        # vision PlayerLoad proxy: rate of change of positional acceleration
        if a._last_a is not None:
            a.pl_vision += math.hypot(ax - a._last_a[0], ay - a._last_a[1]) / 100.0
        a._last_a = (ax, ay)

        # Tri-axial IMU PlayerLoad-style accumulation (if worn).
        if imu_accel is not None:
            if a._last_imu is not None:
                a.pl_imu += math.sqrt(sum((imu_accel[i] - a._last_imu[i]) ** 2
                                          for i in range(3))) / 100.0
            a._last_imu = imu_accel

        if hr is not None:
            a.hr.append(hr)
            if len(a.hr_early) < 120:
                a.hr_early.append(hr)
            a.hr_sum += hr
            a.hr_count += 1
            a.hr_max = max(a.hr_max, hr)
            if player_id in self._hr_max_of:
                a.trimp += dt / 60.0 * trimp_weight(hr, self._hr_max_of[player_id])
            a.hr_time += dt

    def features(self, player_id: int) -> WorkloadFeatures:
        a = self._acc[player_id]
        mass = self._mass_of.get(player_id, self.mass)
        f = WorkloadFeatures(player_id=player_id)
        f.total_distance = round(a.dist, 1)
        f.distance_by_zone = {k: round(v, 1) for k, v in a.zones.items()}
        f.hsr_distance = round(a.hsr, 1)
        f.sprint_count = a.sprints
        f.accel_efforts = a.accel_efforts
        f.decel_efforts = a.decel_efforts
        f.player_load = round(a.pl_vision, 2)
        f.player_load_imu = round(a.pl_imu, 2) if a._last_imu is not None else float("nan")
        f.metabolic_power_avg = round(a.power_sum / a.power_n, 2) if a.power_n else 0.0
        f.metabolic_power_peak = round(a.power_peak, 2)
        f.high_metabolic_distance = round(a.high_met, 1)
        f.energy_kcal = round(a.energy_jkg * mass / 4184.0, 1)   # J/kg to kcal
        f.top_speed = round(a.top, 2)
        f.duration_s = round(a.t, 1)
        if a.hr:
            f.avg_hr = round(a.hr_sum / a.hr_count, 1)
            f.max_hr = round(a.hr_max, 1)
            n = len(a.hr)
            if n >= 6:
                # Descriptive trend only. ReadinessEngine controls for speed.
                f.hr_drift = round(float(np.mean(a.hr) - np.mean(a.hr_early)), 1)
        if a.hr_time > 0:
            f.trimp = round(a.trimp, 1)
        f.acwr = self._acwr(player_id, a.dist)
        return f

    def _acwr(self, player_id: int, current_load: float) -> float:
        hist = self._history.get(player_id, [])
        series = hist + [current_load]
        if len(series) < 2:
            return float("nan")
        acute = float(np.mean(series[-7:]))
        chronic = float(np.mean(series[-28:]))
        return round(acute / chronic, 2) if chronic > 1e-6 else float("nan")

    def all_features(self) -> Dict[int, WorkloadFeatures]:
        return {pid: self.features(pid) for pid in self._acc}
