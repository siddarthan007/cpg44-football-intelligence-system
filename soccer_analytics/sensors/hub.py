#!/usr/bin/env python3
"""
ESP32-S3 wearable sensor processor.

- Subscribes to the authenticated VPS relay. It never opens a LAN connection
  to an ESP32.
- Maps the firmware's SNTP-anchored sample time into the host monotonic clock
  for later CV fusion.
- Preserves raw packets with acquisition timestamps.
- Heart rate and heart-rate variability from the AD8232 chest ECG (beat
  detection in ``ecg.py``), with electrode-contact and signal-quality gates.
- Processes MPU6050 acceleration/gyro, auto-calibrates gyro bias while still,
  estimates 6-DoF orientation, removes gravity, computes jerk and short-term
  delta-v. Absolute speed comes from GPS, not long-term IMU integration.
- Exposes latest JSON plus processed and raw streaming HTTP endpoints.
- Optionally records synchronized NDJSON for later CV/sensor fusion.
"""

import argparse
import asyncio
import json
import ipaddress
import math
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse, urlunparse

import numpy as np
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
import uvicorn
from websockets.asyncio.client import connect

from soccer_analytics.sensors.ecg import ECGProcessor
from soccer_analytics.sensors.wearer import WearerFile, hr_max as wearer_hr_max
from soccer_analytics.sensors.vest_session import VestSession
from soccer_analytics.sensors.calibration import AccelAutoCal, BatteryGauge, BodyLoad, GpsKalman, GpsTrust, GyroBias, ImuFault

G = 9.80665
HR_STABLE_SECONDS = 12.0       # the steadier heart-rate figure: median of valid ECG estimates


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _cardinal(deg):
    if deg is None or not math.isfinite(float(deg)):
        return None
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return names[int((float(deg) % 360) / 45 + 0.5) % 8]


def mono_to_unix_ns(mono_ns: int) -> int:
    # Approximate wall-clock mapping at the moment of conversion.
    return int(mono_ns + (time.time_ns() - time.perf_counter_ns()))


# ============================================================================
# Clock synchronization
# ============================================================================

HR_LOW, HR_BINS = 30, 201         # one bin per beat a minute, 30 to 230


def heart_zones(seconds: np.ndarray, profile: dict) -> dict:
    """Time in the five Edwards zones and the training load (TRIMP) from the
    seconds spent at each heart rate, using the wearer's own maximum."""
    hr_max, source = wearer_hr_max(profile)
    out = {"hr_max": hr_max, "hr_max_from": source, "recorded_s": round(float(seconds.sum()), 1),
           "seconds": None, "trimp": None}
    if hr_max is None:
        return out
    pct = (np.arange(HR_BINS) + HR_LOW) / hr_max
    zone = np.clip(np.floor((pct - 0.5) * 10), -1, 4).astype(int)   # below half of max is no zone
    zs = [float(seconds[zone == k].sum()) for k in range(5)]
    out["seconds"] = [round(x, 1) for x in zs]
    out["trimp"] = round(sum(z / 60.0 * (k + 1) for k, z in enumerate(zs)), 1)
    return out


@dataclass
class SyncPoint:
    device_us: float
    host_ns: float
    rtt_ns: float


class RelayClockOffset:
    """Offset of this machine's wall clock against the relay (NTP-style).

    Each probe is one request: t0 local send, ts server time, t1 local receive.
    offset = ts - (t0 + t1) / 2, with uncertainty (t1 - t0) / 2. Queueing only
    lengthens the round trip, so the estimate is taken from the shortest
    round trips of the recent window (the NTP clock filter idea). Measured on
    the recorded sessions, this laptop's clock ran 30 to 770 ms behind the
    relay, which made raw vest-to-video alignment wrong by that much.
    """

    def __init__(self, window: int = 24):
        self.samples = deque(maxlen=window)        # (rtt_ns, offset_ns, at_unix_ns)

    def add(self, t0_ns: int, server_ns: int, t1_ns: int) -> None:
        rtt = t1_ns - t0_ns
        if rtt <= 0 or rtt > 3_000_000_000:
            return
        self.samples.append((rtt, server_ns - (t0_ns + t1_ns) // 2, t1_ns))

    @property
    def valid(self) -> bool:
        return bool(self.samples)

    def estimate(self):
        if not self.samples:
            return None
        best = sorted(self.samples)[: max(1, len(self.samples) // 4)]
        offs = sorted(o for _, o, _ in best)
        return {"offset_ns": int(offs[len(offs) // 2]), "uncertainty_ns": int(best[0][0] // 2),
                "samples": len(self.samples)}

    def to_host_unix_ns(self, relay_clock_ns: int) -> int:
        est = self.estimate()
        return int(relay_clock_ns - est["offset_ns"]) if est else int(relay_clock_ns)


async def relay_clock_loop(engine, relay_url, every_s: float = 30.0, probes: int = 6):
    """Keep ``engine.relay_clock`` fresh: a burst of probes every ``every_s``."""
    import urllib.request
    url = relay_url.rstrip("/") + "/api/v1/time"

    # Cloudflare answers Python's default "Python-urllib" agent with 403, which
    # left the offset unmeasured; a named client gets through.
    request = urllib.request.Request(url, headers={"User-Agent": "cpg44-sensor-hub/1.0", "Accept": "application/json"})

    def probe():
        t0 = time.time_ns()
        with urllib.request.urlopen(request, timeout=3) as r:
            body = json.loads(r.read())
        return t0, int(body["t_ns"]), time.time_ns()

    while True:
        for _ in range(probes):
            try:
                t0, ts, t1 = await asyncio.to_thread(probe)
                engine.relay_clock.add(t0, ts, t1)
            except Exception:
                pass
            await asyncio.sleep(0.2)
        est = engine.relay_clock.estimate()
        if est:
            async with engine.lock:
                engine.state["relay_clock_offset"] = {
                    "offset_ms": round(est["offset_ns"] / 1e6, 1),
                    "uncertainty_ms": round(est["uncertainty_ns"] / 1e6, 1), "samples": est["samples"]}
        await asyncio.sleep(every_s)


class ClockMapper:
    def __init__(self):
        self.points = deque(maxlen=80)
        self.slope = 1000.0  # host ns / device us
        self.offset = None
        self.last_rtt_ns = None
        self.best_rtt_ns = None
        self.ppm = None

    def reset(self):
        self.points.clear()
        self.slope = 1000.0
        self.offset = None
        self.last_rtt_ns = None
        self.best_rtt_ns = None
        self.ppm = None

    def add_exchange(self, t1_ns: int, t2_us: int, t3_us: int, t4_ns: int):
        device_processing_ns = max(0, (t3_us - t2_us) * 1000)
        rtt_ns = max(0, (t4_ns - t1_ns) - device_processing_ns)
        device_mid_us = (t2_us + t3_us) / 2.0
        host_mid_ns = (t1_ns + t4_ns) / 2.0

        self.points.append(SyncPoint(device_mid_us, host_mid_ns, float(rtt_ns)))
        self.last_rtt_ns = rtt_ns
        self.best_rtt_ns = rtt_ns if self.best_rtt_ns is None else min(self.best_rtt_ns, rtt_ns)
        self._fit()

    def _fit(self):
        if not self.points:
            return

        pts = list(self.points)
        # Network queueing only makes RTT larger; fit from the lowest-latency half.
        pts.sort(key=lambda p: p.rtt_ns)
        keep = max(1, min(len(pts), max(4, len(pts) // 2)))
        pts = pts[:keep]

        if len(pts) == 1:
            p = pts[0]
            self.slope = 1000.0
            self.offset = p.host_ns - self.slope * p.device_us
            self.ppm = 0.0
            return

        x = np.asarray([p.device_us for p in pts], dtype=np.float64)
        y = np.asarray([p.host_ns for p in pts], dtype=np.float64)
        x0 = float(np.mean(x))
        y0 = float(np.mean(y))
        dx = x - x0
        dy = y - y0
        denom = float(np.dot(dx, dx))
        if denom <= 0:
            return

        slope = float(np.dot(dx, dy) / denom)
        # Device clock drift should be small; reject absurd fits caused by jitter.
        if 995.0 <= slope <= 1005.0:
            self.slope = slope
            self.offset = y0 - slope * x0
            self.ppm = (slope / 1000.0 - 1.0) * 1e6

    @property
    def valid(self):
        return self.offset is not None

    def map_ns(self, device_us: int):
        if self.offset is None:
            return None
        return int(self.offset + self.slope * float(device_us))

    def status(self):
        return {
            "valid": self.valid,
            "samples": len(self.points),
            "slope_ns_per_us": self.slope,
            "drift_ppm": self.ppm,
            "last_rtt_ms": None if self.last_rtt_ns is None else self.last_rtt_ns / 1e6,
            "best_rtt_ms": None if self.best_rtt_ns is None else self.best_rtt_ns / 1e6,
        }


# ============================================================================
# 6-DoF Mahony filter (roll/pitch stabilized by gravity, yaw remains relative)
# ============================================================================

class Mahony6D:
    def __init__(self, kp=1.6):
        self.q = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
        self.kp = float(kp)
        self.started = False

    def reset(self):
        self.q[:] = [1.0, 0.0, 0.0, 0.0]
        self.started = False

    def update(self, gyro_rads, accel_mps2, dt):
        if not (0.001 <= dt <= 0.05):
            return self.q.copy()
        if not self.started:
            # upright from the first reading instead of turning towards it for seconds
            ax, ay, az = np.asarray(accel_mps2, dtype=np.float64)
            roll, pitch = math.atan2(ay, az), math.atan2(-ax, math.hypot(ay, az))
            cr, sr, cp, sp = math.cos(roll / 2), math.sin(roll / 2), math.cos(pitch / 2), math.sin(pitch / 2)
            self.q = np.array([cr * cp, sr * cp, cr * sp, -sr * sp])
            self.started = True

        q0, q1, q2, q3 = self.q
        a = np.asarray(accel_mps2, dtype=np.float64)
        norm = float(np.linalg.norm(a))

        if norm > 1e-9:
            ax, ay, az = a / norm
            vx = 2.0 * (q1 * q3 - q0 * q2)
            vy = 2.0 * (q0 * q1 + q2 * q3)
            vz = q0*q0 - q1*q1 - q2*q2 + q3*q3
            ex = ay * vz - az * vy
            ey = az * vx - ax * vz
            ez = ax * vy - ay * vx
        else:
            ex = ey = ez = 0.0

        # while running or landing the accelerometer is not pointing at gravity:
        # full trust at one g, none from 0.3 g away
        trust = max(0.0, 1.0 - abs(norm / G - 1.0) / 0.3)
        wx, wy, wz = np.asarray(gyro_rads, dtype=np.float64) + self.kp * trust * np.array([ex, ey, ez])
        qdot = 0.5 * np.array([
            -q1*wx - q2*wy - q3*wz,
             q0*wx + q2*wz - q3*wy,
             q0*wy - q1*wz + q3*wx,
             q0*wz + q1*wy - q2*wx,
        ])

        q = self.q + qdot * dt
        q /= max(float(np.linalg.norm(q)), 1e-12)
        self.q = q
        return q.copy()


def q_rotation_matrix(q):
    w, x, y, z = q
    return np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w)],
        [2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y)],
    ], dtype=np.float64)


def q_euler_deg(q):
    w, x, y, z = q
    roll = math.atan2(2*(w*x + y*z), 1 - 2*(x*x + y*y))
    sinp = clamp(2*(w*y - z*x), -1.0, 1.0)
    pitch = math.asin(sinp)
    yaw = math.atan2(2*(w*z + x*y), 1 - 2*(y*y + z*z))
    return {
        "roll": math.degrees(roll),
        "pitch": math.degrees(pitch),
        "yaw_relative": math.degrees(yaw),
    }


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371009.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(min(1.0, math.sqrt(a)))


# ============================================================================
# Broadcast raw synchronized events to downstream subscribers
# ============================================================================

class Broadcast:
    def __init__(self):
        self.subscribers = set()

    def subscribe(self):
        q = asyncio.Queue(maxsize=1000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q):
        self.subscribers.discard(q)

    def publish(self, item):
        for q in tuple(self.subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                pass


# ============================================================================
# Telemetry engine
# ============================================================================

class TelemetryEngine:
    def __init__(self, record_path=None, calibration_path=None):
        self.lock = asyncio.Lock()
        self.clock = ClockMapper()
        self.relay_clock = RelayClockOffset()
        self.raw_broadcast = Broadcast()
        self.imu_history = deque(maxlen=6000)
        self.stable_vitals = deque(maxlen=40)
        self.filter = Mahony6D()
        self.ecg = ECGProcessor()
        self.gyro_cal = GyroBias(fs=50.0)
        self.accel_cal = AccelAutoCal()
        self.imu_fault = ImuFault()
        self._imu_wait = deque()
        self.gps_kf = GpsKalman()
        self.gps_trust = GpsTrust()
        self.session = VestSession()
        self.session_meta = {"id": None, "name": None, "started_unix": None}
        self.battery = BatteryGauge(None if not calibration_path else str(Path(calibration_path).with_name(Path(calibration_path).name.replace("imu_calibration", "battery"))))
        self.player_load_total = 0.0
        self.body_load = BodyLoad()
        # Session measures from the vest itself: impacts (jolts of 5 g or more,
        # one per 0.3 s), the hardest jolt, and seconds at each heart rate. Zones
        # (Edwards: 50-60 ... 90-100 % of maximum, weighted 1 to 5 for TRIMP) are
        # worked out from those seconds with the wearer's own maximum, so setting
        # the wearer's age later still gives the right zones for the whole session.
        self.impacts = 0
        self.peak_g = 0.0
        self._last_impact = -1e9
        self.hr_seconds = np.zeros(HR_BINS)
        self._last_hr_t: Optional[float] = None
        self.wearer = WearerFile(1)
        self.player_load_window = deque(maxlen=3000)          # (host_s, cumulative PL)
        self._still_accel = deque(maxlen=50)
        self.calibration_path = calibration_path
        self._rates = {}

        self.current_boot_id = None
        self.last_imu_device_us = None
        self.gyro_bias = np.zeros(3, dtype=np.float64)
        self.accel_bias = np.zeros(3, dtype=np.float64)
        self.accel_scale = np.ones(3, dtype=np.float64)
        self.accel_scale_calibrated = False
        self.auto_gyro_samples = []
        self.auto_gyro_calibrated = False
        self.linear_lp = np.zeros(3, dtype=np.float64)
        self._amag_window: deque = deque(maxlen=50)      # 1 s of |accel| at 50 Hz
        self.previous_linear = np.zeros(3, dtype=np.float64)
        self.short_delta_v = np.zeros(3, dtype=np.float64)

        self.prev_gps = None
        self._gps_seen = None
        self.distance_total_m = 0.0
        self.gps_speed_accel = None

        cfg = None
        if calibration_path and Path(calibration_path).is_file():
            try:
                cfg = json.loads(Path(calibration_path).read_text())
            except (OSError, ValueError):
                cfg = None                        # unreadable: calibrate again rather than crash
        if cfg is not None:
            # poses gathered before a restart count towards the six-pose fit
            self.accel_cal.poses = [np.asarray(v, dtype=np.float64) for v in cfg.get("accel_poses_mps2", [])][-24:]
            self.gyro_bias = np.asarray(cfg.get("gyro_bias_rads", [0, 0, 0]), dtype=np.float64)
            self.accel_bias = np.asarray(cfg.get("accel_bias_mps2", [0, 0, 0]), dtype=np.float64)
            self.accel_scale = np.asarray(cfg.get("accel_scale", [1, 1, 1]), dtype=np.float64)
            self.auto_gyro_calibrated = "gyro_bias_rads" in cfg
            self.accel_scale_calibrated = "accel_scale" in cfg
            self.gyro_cal.bias, self.gyro_cal.calibrated = self.gyro_bias.copy(), self.auto_gyro_calibrated
            if self.accel_scale_calibrated:
                self.accel_cal.bias, self.accel_cal.scale, self.accel_cal.calibrated = \
                    self.accel_bias.copy(), self.accel_scale.copy(), True

        self.record_fp = open(record_path, "a", buffering=1) if record_path else None

        self.state = {
            "device": {"connected": False, "ip": None, "boot_id": None, "last_packet_mono_ns": None},
            "clock": self.clock.status(),
            "imu": {"valid": False},
            "gps": {"rx": False, "fix": False},
            "navigation": {"speed_mps": None, "speed_source": None, "course_deg": None},
            "vitals": {
                "rolling": {"valid": False, "reason": "collecting"},
                "live": {"valid": False, "bpm": None, "reason": "collecting", "source": "ecg"},
                "stable_15s": {"valid": False, "reason": "collecting"},
                "medical_calibrated": False,
            },
            "ecg": {"lead_off": None, "fs": None},
            "player_id": None,
            "match_id": "live",
        }

    def _record(self, packet):
        if self.record_fp:
            self.record_fp.write(json.dumps(packet, separators=(",", ":")) + "\n")

    def _handle_boot(self, boot_id):
        if boot_id is None:
            return
        if self.current_boot_id is None:
            self.current_boot_id = boot_id
        elif boot_id != self.current_boot_id:
            self.current_boot_id = boot_id
            self.clock.reset()
            self.ecg = ECGProcessor()
            self.imu_history.clear()
            self.stable_vitals.clear()
            self.last_imu_device_us = None
            self.filter.reset()

    def map_packet_timestamp(self, packet, rx_mono_ns, rx_unix_ns):
        source_unix_ns = packet.get("source_unix_ns")
        if source_unix_ns is not None:
            # The vest stamps samples with SNTP time; this machine's clock can
            # be off by hundreds of ms (WSL after sleep), so map the stamp
            # through the measured offset to the relay before comparing it
            # with video frames stamped on this machine.
            source_unix_ns = self.relay_clock.to_host_unix_ns(int(source_unix_ns))
            raw_diff_ns = rx_unix_ns - source_unix_ns
            packet["rx_host_mono_ns"] = int(rx_mono_ns)
            packet["rx_host_unix_ns"] = int(rx_unix_ns)
            packet["host_mono_ns"] = int(rx_mono_ns - raw_diff_ns)
            packet["host_unix_ns"] = source_unix_ns
            clock = packet.get("relay_clock") or {}
            est = self.relay_clock.estimate()
            slack = est["uncertainty_ns"] if est else 0
            packet["clock_synced"] = bool(clock.get("valid") and raw_diff_ns >= -slack)
            packet["clock_offset_ms"] = round(est["offset_ns"] / 1e6, 1) if est else None
            packet["transport_delay_ms"] = round(raw_diff_ns / 1e6, 3)
            return packet

        device_us = packet.get("device_us")
        mapped_ns = self.clock.map_ns(int(device_us)) if device_us is not None else None
        packet["rx_host_mono_ns"] = int(rx_mono_ns)
        packet["rx_host_unix_ns"] = int(rx_unix_ns)
        packet["host_mono_ns"] = int(mapped_ns if mapped_ns is not None else rx_mono_ns)
        packet["host_unix_ns"] = mono_to_unix_ns(packet["host_mono_ns"])
        packet["clock_synced"] = bool(mapped_ns is not None)
        if mapped_ns is not None:
            packet["transport_delay_ms"] = round((rx_mono_ns - mapped_ns) / 1e6, 3)
        else:
            packet["transport_delay_ms"] = None
        return packet

    async def ingest(self, packet, rx_mono_ns, rx_unix_ns):
        self._handle_boot(packet.get("boot_id"))
        packet = self.map_packet_timestamp(packet, rx_mono_ns, rx_unix_ns)

        async with self.lock:
            self.state["device"]["connected"] = True
            self.state["device"]["last_packet_mono_ns"] = rx_mono_ns
            if packet.get("boot_id") is not None:
                self.state["device"]["boot_id"] = packet.get("boot_id")
            if packet.get("relay_seq") is not None:
                self.state["device"]["last_relay_seq"] = packet.get("relay_seq")
            if packet.get("player_id") is not None:
                self.state["player_id"] = int(packet["player_id"])
            if packet.get("match_id"):
                self.state["match_id"] = str(packet["match_id"])

            t = packet.get("t")
            if t in ("imu", "gps", "ecg"):
                self._count_rate(t, int(packet["host_mono_ns"]))
            if t == "hello":
                self.state["device"].update({k: v for k, v in packet.items() if k not in {"t"}})
            elif t == "imu":
                self._process_imu(packet)
            elif t == "ecg":
                self.ecg.add_block(int(packet["host_mono_ns"]) / 1e9, float(packet.get("fs") or 250),
                                   packet.get("v") or [], bool(packet.get("lead_off")))
                self.state["ecg"] = {"lead_off": bool(packet.get("lead_off")), "fs": packet.get("fs")}
            elif t == "gps":
                self._process_gps(packet)
            elif t == "status":
                self.state["device"].update({
                    "rssi_dbm": packet.get("rssi_dbm"),
                    "heap": packet.get("heap"),
                    "mpu6050": packet.get("mpu6050"),
                    "magnetometer": packet.get("magnetometer"),
                    "barometer": packet.get("barometer"),
                    "ecg": packet.get("ecg"),
                    "gps_rx": packet.get("gps_rx"),
                    "dropped_samples": packet.get("dropped_samples"),
                    "queued_samples": packet.get("queued_samples"),
                    "imu_rate_hz": packet.get("imu_rate_hz"),
                    "imu_accel_range_g": packet.get("imu_accel_range_g"),
                    "imu_gyro_range_dps": packet.get("imu_gyro_range_dps"),
                    "ecg_rate_hz": packet.get("ecg_rate_hz"),
                    "clock_anchor_age_ms": packet.get("clock_anchor_age_ms"),
                    "gps_rate_hz": packet.get("gps_rate_hz"),
                    "battery": self.battery.update(rx_mono_ns / 1e9, packet.get("battery_v"), rx_unix_ns / 1e9),
                })

            relay_clock = packet.get("relay_clock")
            self.state["clock"] = dict(relay_clock) if isinstance(relay_clock, dict) else self.clock.status()

        self._record(packet)
        self.raw_broadcast.publish(packet)

    def _count_rate(self, kind, acquired_ns):
        """Delivered samples per second over the last 10 s of acquisition time.

        Measured on acquisition time, not arrival time, because the vest sends
        in batches; the shortfall against the configured rate is the share of
        samples lost before they reached this machine."""
        q = self._rates.setdefault(kind, deque(maxlen=1200))
        q.append(acquired_ns)
        while q and acquired_ns - q[0] > 10_000_000_000:
            q.popleft()
        if len(q) >= 3 and q[-1] > q[0]:
            self.state["device"].setdefault("rates_hz", {})[kind] = round((len(q) - 1) / ((q[-1] - q[0]) / 1e9), 1)

    def _player_load_rate(self):
        w = self.player_load_window
        if len(w) < 2 or w[-1][0] - w[0][0] < 10:
            return None
        t1, p1 = w[-1]
        k = next((i for i, (t, _) in enumerate(w) if t1 - t <= 60), 0)
        t0, p0 = w[k]
        return round((p1 - p0) / max(t1 - t0, 1e-6) * 60, 2)

    def _save_calibration(self):
        if not self.calibration_path:
            return
        try:
            path = Path(self.calibration_path)
            cfg = json.loads(path.read_text()) if path.is_file() else {}
            cfg.update({"gyro_bias_rads": [float(x) for x in self.gyro_cal.bias],
                        "accel_poses_mps2": [[round(float(x), 4) for x in v] for v in self.accel_cal.poses]})
            if self.accel_cal.calibrated:
                cfg.update({"accel_bias_mps2": [float(x) for x in self.accel_cal.bias],
                            "accel_scale": [float(x) for x in self.accel_cal.scale],
                            "accel_fit_residual_g": self.accel_cal.residual_g})
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(cfg, indent=2))
            tmp.replace(path)
        except OSError:
            pass

    def _process_imu(self, p):
        a_raw = np.asarray(p["a"], dtype=np.float64)
        g_raw = np.asarray(p["g"], dtype=np.float64)
        if self.imu_fault.update(a_raw, g_raw):
            # broken readings never reach load, impacts or orientation
            self._imu_wait.clear()
            self.body_load.gap()
            self.session.imu_lost()
            self.state["imu"] = {"valid": False, "fault": True, "player_load": round(self.player_load_total, 2),
                                 "accel_cal_poses": len(self.accel_cal.poses), "accel_calibrated": bool(self.accel_cal.calibrated)}
            return
        self._imu_wait.append(p)
        if len(self._imu_wait) > self.imu_fault.WAIT:
            self._use_imu(self._imu_wait.popleft())

    def _use_imu(self, p):
        a_raw = np.asarray(p["a"], dtype=np.float64)
        g_raw = np.asarray(p["g"], dtype=np.float64)
        device_us = int(p["device_us"])
        if self.last_imu_device_us is None:
            dt = 0.02                                      # 50 Hz IMU
        else:
            dt = (device_us - self.last_imu_device_us) / 1e6
            if not (0.002 <= dt <= 0.1):
                dt = 0.02
        self.last_imu_device_us = device_us

        # Gyro bias comes from still windows only, accelerometer offset and scale
        # from still poses in different orientations.
        self._still_accel.append(a_raw.copy())
        accel = self.accel_cal.apply(a_raw)
        # Until the accelerometer's own scale is fitted, "gravity only" is judged
        # loosely (a 4 % scale error put this vest at 9.4 m/s2 and no window ever
        # counted as still, so neither sensor could calibrate).
        if self.gyro_cal.update(g_raw, accel, accel_tolerance=0.35 if self.accel_cal.calibrated else 1.5):
            poses_before = len(self.accel_cal.poses)
            if self.accel_cal.add_still_mean(np.mean(np.asarray(self._still_accel), axis=0)) \
                    or len(self.accel_cal.poses) != poses_before:
                self._save_calibration()           # a new pose or a new fit survives a restart
        self.gyro_bias = self.gyro_cal.bias
        self.auto_gyro_calibrated = self.gyro_cal.calibrated
        self.accel_bias, self.accel_scale = self.accel_cal.bias, self.accel_cal.scale
        self.accel_scale_calibrated = self.accel_cal.calibrated
        gyro = g_raw - self.gyro_bias
        accel_g = accel / G
        g_now = float(np.linalg.norm(accel_g))
        t_now = device_us / 1e6
        self.peak_g = max(self.peak_g, g_now)
        if g_now >= 5.0 and t_now - self._last_impact >= 0.3:
            self.impacts += 1
            self._last_impact = t_now

        q = self.filter.update(gyro, accel, dt)
        R = q_rotation_matrix(q)
        accel_world = R @ accel
        linear_world = accel_world - np.array([0.0, 0.0, G])

        # Gentle LPF for the public motion estimate; raw values are still preserved.
        alpha = 0.22
        self.linear_lp = (1.0 - alpha) * self.linear_lp + alpha * linear_world
        linear_mag = float(np.linalg.norm(self.linear_lp))
        gyro_mag = float(np.linalg.norm(gyro))
        dyn_mag = abs(float(np.linalg.norm(accel)) - G)
        jerk = (self.linear_lp - self.previous_linear) / max(dt, 1e-3)
        self.previous_linear = self.linear_lp.copy()

        # Still = no rotation and either no linear acceleration or, when the
        # accelerometer is not yet calibrated (an offset of a few tenths of a
        # m/s2 then shows up as constant "motion"), a magnitude that has barely
        # varied for a second.
        self._amag_window.append(float(np.linalg.norm(accel)))
        steady = len(self._amag_window) == self._amag_window.maxlen and float(np.std(self._amag_window)) < 0.06
        stationary = gyro_mag < 0.25 and (linear_mag < 0.60 or steady)

        # a vest lying still does no work: sensor noise alone came to 6 units of load an hour
        self.player_load_total += self.body_load.add(accel_g, bool(stationary))
        self.player_load_window.append((int(p["host_mono_ns"]) / 1e9, self.player_load_total))
        self.session.add_imu(int(p["host_mono_ns"]) / 1e9, tuple(float(x) for x in accel_g), still=bool(stationary))

        row = {
            "host_mono_ns": int(p["host_mono_ns"]),
            "dynamic_accel_mag": dyn_mag,
            "gyro_mag": gyro_mag,
            "linear_world": self.linear_lp.copy(),
            "accel_body": accel.copy(),
        }
        self.imu_history.append(row)

        self.state["imu"] = {
            "valid": True,
            "timestamp": {
                "device_us": device_us,
                "host_mono_ns": int(p["host_mono_ns"]),
                "host_unix_ns": int(p.get("rx_host_unix_ns") or p["host_unix_ns"]),
                "clock_synced": bool(p["clock_synced"]),
                "transport_delay_ms": p.get("transport_delay_ms"),
            },
            "calibrated_gyro_bias": self.auto_gyro_calibrated,
            "accel_body_mps2": [float(x) for x in accel],
            "gyro_body_rads": [float(x) for x in gyro],
            "accel_magnitude_mps2": float(np.linalg.norm(accel)),
            "dynamic_accel_magnitude_mps2": dyn_mag,
            "linear_accel_world_mps2": [float(x) for x in self.linear_lp],
            "linear_accel_magnitude_mps2": linear_mag,
            "player_load": round(self.player_load_total, 2),
            "impacts": self.impacts,
            "peak_g": round(self.peak_g, 1),
            "player_load_per_min": self._player_load_rate(),
            "accel_calibrated": bool(self.accel_cal.calibrated),
            "accel_cal_poses": len(self.accel_cal.poses),
            "acceleration_g": round(float(np.linalg.norm(accel)) / G, 2),
            "jerk_world_mps3": [float(x) for x in jerk],
            "orientation_deg": q_euler_deg(q),
            "stationary": bool(stationary),
            "temperature_c": p.get("temp_c"),
            "gyro_bias_rads": [float(x) for x in self.gyro_bias],
            "yaw_note": "relative only; MPU6050 has no magnetometer",
        }

    def _imu_fresh(self, now_ns: Optional[int] = None, max_age_ns: int = 3_000_000_000) -> bool:
        ts = ((self.state.get("imu") or {}).get("timestamp") or {}).get("host_mono_ns")
        return bool(ts) and (now_ns or time.perf_counter_ns()) - int(ts) < max_age_ns

    def _imu_missing(self) -> bool:
        """The vest is talking but its motion sensor is not."""
        dev = self.state.get("device") or {}
        last = dev.get("last_packet_mono_ns")
        heard = bool(last) and time.perf_counter_ns() - int(last) < 15_000_000_000
        return heard and not self._imu_fresh() and dev.get("mpu6050") is False

    @staticmethod
    def _gps_weak(p) -> bool:
        sat, hdop = p.get("sat"), p.get("hdop")
        return (sat is not None and sat < 6) or (hdop is not None and float(hdop) > 2.5)

    def _process_gps(self, p):
        out = dict(p)
        fix = bool(p.get("fix"))
        speed = p.get("speed_mps")
        course = p.get("course_deg")
        now_ns = int(p["host_mono_ns"])

        # older firmware sends every position twice, once per NMEA sentence
        same = (p.get("lat"), p.get("lon"), speed)
        if fix and self._gps_seen and same == self._gps_seen[1] and 0 <= now_ns - self._gps_seen[0] < 150_000_000:
            if self.state["gps"].get("fix"):
                self.state["gps"].update({k: p[k] for k in ("hdop", "sat", "alt_m") if p.get(k) is not None})
            return
        self._gps_seen = (now_ns, same)

        kf, trusted = None, False
        if fix and p.get("lat") is not None and p.get("lon") is not None:
            num = lambda k: None if p.get(k) is None else float(p[k])
            lat, lon, was = float(p["lat"]), float(p["lon"]), self.gps_trust.ok
            trusted = self.gps_trust.add(now_ns / 1e9, lat, lon, num("speed_mps"), num("course_deg"), num("hdop"), p.get("sat"), num("alt_m"))
            if trusted and not was:
                self.gps_kf.x = None                       # start from here, not from where it wandered to
            kf = self.gps_kf.update(now_ns / 1e9, lat, lon, num("speed_mps"), num("course_deg"), num("hdop"), p.get("sat"), trusted)
        still = self._imu_fresh(now_ns) and bool(self.state["imu"].get("stationary"))
        if kf is not None and still and kf["speed_mps"] < 1.0:
            kf = self.gps_kf.hold()                    # the motion sensor says still: GPS wander is not walking
        weak = kf is not None and self._gps_weak(p)
        out["trusted"] = trusted
        if kf is not None:
            self.distance_total_m = kf["distance_m"]
            out["filtered"], out["weak"] = kf, weak
            lat, lon = self.gps_kf.latlon()
            self.session.add_gps(now_ns / 1e9, float(kf["speed_mps"]), lat, lon, weak, trusted)
        if not trusted and speed is not None:
            speed, course = (0.0 if still else None), None
        if fix and speed is not None:
            speed = float(speed)
            if self.prev_gps is not None:
                dt = (now_ns - self.prev_gps["t_ns"]) / 1e9
                if 0.2 <= dt <= 3.0:
                    raw_accel = (speed - self.prev_gps["speed"]) / dt
                    self.gps_speed_accel = raw_accel if self.gps_speed_accel is None else 0.75*self.gps_speed_accel + 0.25*raw_accel


            self.prev_gps = {
                "t_ns": now_ns,
                "speed": speed,
                "lat": None if p.get("lat") is None else float(p["lat"]),
                "lon": None if p.get("lon") is None else float(p["lon"]),
            }

        out["speed_accel_mps2"] = self.gps_speed_accel
        out["distance_total_m"] = self.distance_total_m
        self.state["gps"] = out
        self.state["navigation"] = {
            "speed_mps": float(speed) if fix and speed is not None else None,
            "speed_kmh": float(speed) * 3.6 if fix and speed is not None else None,
            "speed_source": "gps" if fix and speed is not None else None,
            "course_deg": float(course) if fix and course is not None else None,
            "distance_total_m": self.distance_total_m,
            "gps_speed_accel_mps2": self.gps_speed_accel,
            "note": "absolute speed/course from GPS; IMU delta-v is short-term only",
        }

    def _motion_quality(self, start_ns, end_ns):
        rows = [r for r in self.imu_history if start_ns <= r["host_mono_ns"] <= end_ns]
        if len(rows) < 50:
            return {"valid": False, "samples": len(rows)}
        da = np.asarray([r["dynamic_accel_mag"] for r in rows], dtype=np.float64)
        gg = np.asarray([r["gyro_mag"] for r in rows], dtype=np.float64)
        return {
            "valid": True,
            "samples": len(rows),
            "dynamic_accel_rms_mps2": float(np.sqrt(np.mean(da*da))),
            "dynamic_accel_p90_mps2": float(np.percentile(da, 90)),
            "gyro_rms_rads": float(np.sqrt(np.mean(gg*gg))),
        }

    def calculate_vitals(self, now_ns=None):
        """Heart rate from the chest ECG. ``now_ns`` is on the host monotonic clock."""
        now = (time.perf_counter_ns() if now_ns is None else now_ns) / 1e9
        still = bool((self.state.get("imu") or {}).get("stationary"))
        return self.ecg.estimate(now=now, still=still)

    async def update_vitals(self):
        async with self.lock:
            now_ns = time.perf_counter_ns()
            result = self.calculate_vitals(now_ns)
            if self.ecg.t:
                result["window_end_host_mono_ns"] = int(self.ecg.last_t * 1e9)
            self.state["vitals"]["rolling"] = result
            if result.get("valid"):
                self.stable_vitals.append({"t_ns": now_ns, "bpm": float(result["bpm"]),
                                           "quality": float(result.get("quality") or 0.0)})
            cutoff = now_ns - int(HR_STABLE_SECONDS * 1e9)
            while self.stable_vitals and self.stable_vitals[0]["t_ns"] < cutoff:
                self.stable_vitals.popleft()
            if result.get("valid") and result.get("bpm"):
                t_hr = now_ns / 1e9
                if self._last_hr_t is not None and 0 < t_hr - self._last_hr_t <= 5.0:
                    b = int(round(float(result["bpm"]))) - HR_LOW
                    if 0 <= b < HR_BINS:
                        self.hr_seconds[b] += t_hr - self._last_hr_t
                self._last_hr_t = t_hr
                self.session.add_hr(t_hr, float(result["bpm"]))
            else:
                self.session.clear_hr()
            self.state["heart_zones"] = heart_zones(self.hr_seconds, self.wearer.get(self.state.get("player_id") or 1))
            self.state["vitals"]["live"] = {
                "valid": bool(result.get("valid")),
                "bpm": result.get("bpm") if result.get("valid") else None,
                "rmssd_ms": result.get("rmssd_ms"),
                "quality": result.get("quality"),
                "reason": "ok" if result.get("valid") else result.get("reason"),
                "stale": not bool(result.get("valid")),
                "source": "ecg",
                "glitches": result.get("glitches"),       # share of samples that were line drop-outs
            }
            if len(self.stable_vitals) >= 4:
                bpm = np.asarray([x["bpm"] for x in self.stable_vitals])
                self.state["vitals"]["stable_15s"] = {
                    "valid": True,
                    "bpm": round(float(np.median(bpm)), 1),
                    "quality": round(float(np.median([x["quality"] for x in self.stable_vitals])), 2),
                    "n": len(self.stable_vitals),
                    "window_seconds": HR_STABLE_SECONDS,
                    "computed_host_mono_ns": now_ns,
                    "computed_unix_ns": mono_to_unix_ns(now_ns),
                    "window_end_unix_ns": mono_to_unix_ns(result.get("window_end_host_mono_ns") or now_ns),
                    "medical_calibrated": False,
                }
            else:
                self.state["vitals"]["stable_15s"] = {"valid": False, "reason": "need_more_valid_windows",
                                                     "n": len(self.stable_vitals), "medical_calibrated": False}

    async def start_session(self, name: Optional[str] = None) -> dict:
        async with self.lock:
            started = time.time()
            self.session.reset(time.perf_counter_ns() / 1e9)
            self.hr_seconds[:] = 0
            self._last_hr_t = None
            self.gps_kf.distance_m = 0.0
            self.session_meta = {"id": time.strftime("%Y%m%dT%H%M%S", time.localtime(started)),
                                 "name": (name or "").strip()[:40] or None, "started_unix": started}
        return dict(self.session_meta)

    async def stop_session(self) -> Optional[dict]:
        async with self.lock:
            if self.session_meta["id"] is None:
                return None
            prof = self.wearer.get(self.state.get("player_id") or 1)
            out = {**self.session_meta, "player_id": self.state.get("player_id"), "player": prof.get("name"),
                   "ended_unix": time.time(), "totals": self.session.totals(prof.get("mass_kg")),
                   "heart_zones": heart_zones(self.hr_seconds, prof), "timeline": self.session.timeline(),
                   "trail": [list(x) for x in self.session.trail]}
            self.session_meta = {"id": None, "name": None, "started_unix": None}
        return out

    async def vest_view(self, since: float = -1.0) -> dict:
        """Everything the vest dashboard draws, with only the new part of the path."""
        async with self.lock:
            st, v = self.state, self.session
            prof = self.wearer.get(st.get("player_id") or 1)
            gps, imu, dev = st.get("gps") or {}, st.get("imu") or {}, st.get("device") or {}
            kf = gps.get("filtered") or {}
            # GPS answers about five times a second, so an old fix is not a live speed
            live_fix = bool(gps.get("fix") and kf and time.perf_counter_ns() - int(gps.get("host_mono_ns") or 0) < 4_000_000_000)
            hz = heart_zones(self.hr_seconds, prof)
            live = (st.get("vitals") or {}).get("live") or {}
            lin = imu.get("linear_accel_world_mps2") or [0.0, 0.0, 0.0]
            missing = self._imu_missing()
            trusted = bool(gps.get("trusted"))
            # with few satellites a standing player reads up to walking pace
            drift = bool(gps.get("weak")) and (kf.get("speed_mps") or 0.0) < v.WEAK_FLOOR
            heard = bool(gps.get("fix")) and time.perf_counter_ns() - int(gps.get("host_mono_ns") or 0) < 4_000_000_000
            pos, place = None, self.gps_trust.place(int(gps.get("host_mono_ns") or 0) / 1e9) if heard else None
            if live_fix and trusted and self.gps_kf.x is not None:
                lat, lon = self.gps_kf.latlon()
                # neighbouring fixes share their error, so the filter alone is too sure of itself
                sigma = max(kf.get("pos_sigma_m") or 0.0, self.gps_kf.UERE_M * float(gps.get("hdop") or 1.0))
                pos = {"lat": round(lat, 7), "lon": round(lon, 7), "sigma_m": round(sigma, 1),
                       "course_deg": round(kf.get("course_deg") or 0.0)}
            elif place:
                # wandering: show where the readings gather and how wide they spread, not each step
                sigma = max(place[2], self.gps_kf.UERE_M * min(20.0, float(gps.get("hdop") or 1.0)))
                pos = {"lat": round(place[0], 7), "lon": round(place[1], 7), "sigma_m": round(sigma, 1), "course_deg": 0}
            still = None if missing else imu.get("stationary")
            speed_kmh = None
            if live_fix and trusted:
                speed_kmh = 0.0 if drift else round(kf["speed_mps"] * 3.6, 1)
            elif heard and still:
                speed_kmh = 0.0
            return {
                "player_id": st.get("player_id"), "wearer": prof,
                "session": {**self.session_meta, "running": self.session_meta["id"] is not None},
                "now": {
                    "speed_kmh": speed_kmh,
                    "power_wkg": None if not live_fix or not trusted or v.power is None or drift else round(v.power, 1),
                    "position": pos, "satellites": gps.get("sat"), "hdop": gps.get("hdop"),
                    "bpm": round(live["bpm"]) if live.get("valid") and live.get("bpm") else None,
                    "rmssd_ms": live.get("rmssd_ms") if live.get("valid") else None,
                    "hr_reason": None if live.get("valid") else live.get("reason"),
                    "gps_weak": bool(live_fix and gps.get("weak")), "gps_wander": bool(heard and not trusted),
                    "accel_g": None if imu.get("fault") or missing else [round(float(x) / G, 3) for x in lin],
                    "still": still, "imu_fault": bool(imu.get("fault")) or missing, "imu_missing": missing,
                    "load_rate": v.load_rate(), "cadence": v.cadence,
                },
                "totals": v.totals(prof.get("mass_kg")), "heart_zones": hz, "timeline": v.timeline(),
                "accel_trace": [list(x) for x in v.accel_trace],
                "trail": [list(x) for x in v.trail if x[0] > since],
                "device": {"battery": dev.get("battery"), "rssi_dbm": dev.get("rssi_dbm"),
                           "ecg_lead_off": (st.get("ecg") or {}).get("lead_off"), "gps_rx": dev.get("gps_rx")},
            }

    async def ecg_trace(self, seconds: float = 4.0):
        async with self.lock:
            return self.ecg.trace(seconds)

    async def snapshot(self):
        async with self.lock:
            state = json.loads(json.dumps(self.state))
            now = time.perf_counter_ns()
            # a part that fell silent keeps no rate from when it was alive
            rates = state["device"].get("rates_hz") or {}
            for kind, q in self._rates.items():
                if kind in rates and (not q or now - q[-1] > 5_000_000_000):
                    rates[kind] = 0.0
            state["imu"]["missing"] = self._imu_missing()
        last = state["device"].get("last_packet_mono_ns")
        state["device"]["connected"] = bool(last and (time.perf_counter_ns() - last) < 15_000_000_000)
        state["server"] = {
            "host_mono_ns": time.perf_counter_ns(),
            "host_unix_ns": time.time_ns(),
            "build": BUILD_ID,
        }
        imu = state.get("imu") or {}
        if imu:
            imu["earth_acceleration_mps2"] = imu.get("linear_accel_world_mps2")
            imu["earth_acceleration_magnitude_mps2"] = imu.get("linear_accel_magnitude_mps2")
            imu["gyro_corrected_rads"] = imu.get("gyro_body_rads")
            imu["ahrs"] = {
                "startup": not bool(imu.get("calibrated_gyro_bias")),
                "accelerometer_ignored": False,
            }
            imu["accel_scale_calibrated"] = self.accel_scale_calibrated
            state["imu"] = imu
        vit = state.get("vitals") or {}
        stable = vit.get("stable_15s") or {}
        if stable.get("valid"):
            vit["seconds_to_next_stable"] = 0.0
        else:
            n = int(stable.get("n") or (vit.get("stable_15s") or {}).get("n") or 0)
            vit["seconds_to_next_stable"] = round(max(0.0, HR_STABLE_SECONDS - n), 1)
        state["vitals"] = vit
        nav = state.get("navigation") or {}
        imu = state.get("imu") or {}
        gps = state.get("gps") or {}
        lin = imu.get("linear_accel_world_mps2") or [None, None, None]
        course = nav.get("course_deg")
        gps_speed = nav.get("speed_mps") if bool(gps.get("fix")) else None
        # Speed only from GNSS Doppler (or the camera elsewhere); an accelerometer
        # alone cannot measure speed, so none is shown without a fix.
        active_speed = gps_speed
        speed_src = "wearable GPS" if gps_speed is not None else None
        state["kinematics"] = {
            "speed_mps": active_speed,
            "speed_kmh": round(active_speed * 3.6, 2) if active_speed is not None else None,
            "speed_source": speed_src,
            "course_deg": course,
            "heading_cardinal": _cardinal(course),
            "gps_accel_mps2": nav.get("gps_speed_accel_mps2"),
            "linear_accel_mps2": lin,
            "linear_accel_mag_mps2": imu.get("linear_accel_magnitude_mps2"),
            "body_accel_mps2": imu.get("accel_body_mps2"),
            "jerk_mag_mps3": None if not imu.get("jerk_world_mps3") else float(np.linalg.norm(imu["jerk_world_mps3"])),
            "roll_deg": (imu.get("orientation_deg") or {}).get("roll"),
            "pitch_deg": (imu.get("orientation_deg") or {}).get("pitch"),
            "yaw_relative_deg": (imu.get("orientation_deg") or {}).get("yaw_relative"),
            "stationary": imu.get("stationary"),
            "gps_fix": bool(gps.get("fix")),
        }
        return state


async def vitals_loop(engine):
    while True:
        await asyncio.sleep(1.0)
        try:
            await engine.update_vitals()
        except Exception:
            pass


def relay_envelope_to_packet(envelope):
    """Convert one validated relay envelope back to the raw sensor packet."""
    if not isinstance(envelope, dict):
        return None
    sample_type = envelope.get("sample_type")
    payload = envelope.get("payload")
    if sample_type not in {"imu", "ecg", "gps", "status"} or not isinstance(payload, dict):
        return None
    packet = dict(payload)
    packet.update({
        "t": sample_type,
        "boot_id": envelope.get("device_boot_id"),
        "seq": envelope.get("source_seq"),
        "source_unix_ns": envelope.get("source_timestamp_ns"),
        "relay_received_ns": envelope.get("relay_received_ns"),
        "relay_seq": envelope.get("relay_seq"),
        "relay_clock": envelope.get("clock") or {"valid": False},
        "player_id": envelope.get("player_id"),
        "match_id": envelope.get("match_id"),
    })
    return packet


def _relay_websocket_url(relay_url, after_seq, match_id, player_id):
    parsed = urlparse(relay_url)
    query = urlencode({
        "after_seq": int(after_seq),
        "match_id": match_id,
        "player_id": int(player_id),
    })
    scheme = "ws" if parsed.scheme == "http" else "wss"          # plain only for a loopback test relay
    return urlunparse((scheme, parsed.netloc, "/ws/sensors", "", query, ""))


def _live_start_seq(relay_url, token, keep_s: float) -> int:
    """Where to join the relay's stream when the hub starts: a few seconds
    before its newest sample. The relay keeps minutes of samples; replaying all
    of them made a freshly started hub show the vest as it was up to twenty
    minutes earlier while it worked through the backlog."""
    import json as _json
    import urllib.request
    try:
        req = urllib.request.Request(f"{relay_url.rstrip('/')}/api/v1/sensors/history?after_seq=0&limit=1",
                                     headers={"X-Auth": token, "User-Agent": "cpg44-sensor-hub/1.0"})
        with urllib.request.urlopen(req, timeout=6) as r:      # same TLS as the clock probe
            latest = int(_json.loads(r.read()).get("latest_seq") or 0)
        return max(0, latest - int(keep_s * 65))           # about 65 samples a second from one vest
    except Exception:
        return 0                                           # unreachable now: the stream starts from the cache


async def relay_reader(engine, relay_url, token, player_id, match_id):
    """Consume replay-safe raw telemetry from the public relay."""
    after_seq = await asyncio.to_thread(_live_start_seq, relay_url, token,
                                        float(os.environ.get("CPG44_HUB_REPLAY_S", "5")))
    relay_instance_id = None
    backoff = 0.5
    cache_gaps = 0
    rejected = 0

    async def process(envelope):
        nonlocal after_seq, rejected
        try:
            sequence = int(envelope.get("relay_seq"))
        except (AttributeError, TypeError, ValueError):
            rejected += 1
            return
        if sequence <= after_seq:
            return
        packet = relay_envelope_to_packet(envelope)
        after_seq = sequence
        if packet is None:
            rejected += 1
            return
        rx_mono_ns = time.perf_counter_ns()
        rx_unix_ns = time.time_ns()
        await engine.ingest(packet, rx_mono_ns, rx_unix_ns)

    while True:
        uri = _relay_websocket_url(relay_url, after_seq, match_id, player_id)
        try:
            async with connect(
                uri,
                additional_headers={"X-Auth": token},
                open_timeout=8,
                ping_interval=20,
                ping_timeout=20,
                close_timeout=5,
                # Legacy relays send their entire 4 MiB cache in one frame.
                # One queued frame bounds memory while allowing hub-first rollout.
                max_size=8 * 1024 * 1024,
                max_queue=1,
                compression=None,
            ) as websocket:
                async with engine.lock:
                    engine.state["relay"] = {
                        "configured": True,
                        "connected": True,
                        "endpoint": relay_url,
                        "last_relay_seq": after_seq,
                        "cache_gaps": cache_gaps,
                        "rejected": rejected,
                    }
                backoff = 0.5

                async for raw_message in websocket:
                    message = json.loads(raw_message)
                    message_instance = message.get("relay_instance_id")
                    if message.get("type") == "replay":
                        replay = message.get("data") or {}
                        message_instance = replay.get("relay_instance_id") or message_instance
                        if relay_instance_id is not None and message_instance != relay_instance_id:
                            after_seq = 0
                        relay_instance_id = message_instance
                        cache_gaps += int(bool(replay.get("cache_gap")))
                        items = replay.get("items") or []
                        for index, envelope in enumerate(items):
                            await process(envelope)
                            if index % 64 == 63:
                                await asyncio.sleep(0)
                        if replay.get("has_more") or (len(items) >= 5000 and replay.get("next_seq", after_seq) < replay.get("latest_seq", after_seq)):
                            # Reconnect at the last consumed item, never at an
                            # unseen server watermark. The cache bounds recovery.
                            break
                    elif message.get("type") == "wearable_sample":
                        if relay_instance_id is not None and message_instance != relay_instance_id:
                            after_seq = 0
                        relay_instance_id = message_instance
                        await process(message.get("data") or {})
                    elif message.get("type") == "wearable_batch":
                        if relay_instance_id is not None and message_instance != relay_instance_id:
                            after_seq = 0
                        relay_instance_id = message_instance
                        for envelope in message.get("data") or []:
                            await process(envelope)
                    elif message.get("type") == "stream_gap":
                        # Keep the last consumed cursor and recover from replay.
                        break

                    async with engine.lock:
                        engine.state["relay"] = {
                            "configured": True,
                            "connected": True,
                            "endpoint": relay_url,
                            "relay_instance_id": relay_instance_id,
                            "last_relay_seq": after_seq,
                            "cache_gaps": cache_gaps,
                            "rejected": rejected,
                            "last_received_unix_ns": time.time_ns(),
                        }
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            async with engine.lock:
                engine.state["relay"] = {
                    "configured": True,
                    "connected": False,
                    "endpoint": relay_url,
                    "last_relay_seq": after_seq,
                    "cache_gaps": cache_gaps,
                    "rejected": rejected,
                    "reason": str(exc),
                }
                engine.state["device"]["connected"] = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 15.0)


# ============================================================================
# FastAPI
# ============================================================================

ARGS = None
ENGINE = None


@asynccontextmanager
async def lifespan(app):
    tasks = [
        asyncio.create_task(vitals_loop(ENGINE)),
        asyncio.create_task(relay_reader(
            ENGINE, ARGS.relay_url, ARGS.relay_token,
            ARGS.player_id, ARGS.match_id,
        )),
        asyncio.create_task(relay_clock_loop(ENGINE, ARGS.relay_url)),
    ]
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="Synchronized Wearable Sensor Hub", lifespan=lifespan)

BUILD_ID = "sensor-hub-ecg-2026-11-19"

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get(
            "CPG44_HUB_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)



@app.get("/", include_in_schema=False)
async def index():
    """The sensor processor has no screen of its own; the app's Vest readings page shows it."""
    return {"service": "cpg44 sensor hub", "build": BUILD_ID,
            "endpoints": ["/health", "/api/latest", "/api/vitals", "/api/ecg", "/api/stream", "/api/raw-stream"]}


@app.get("/debug/routes", include_in_schema=False)
async def debug_routes():
    return {
        "build": BUILD_ID,
        "routes": sorted(
            getattr(route, "path", "")
            for route in app.routes
            if getattr(route, "path", None)
        ),
    }



@app.get("/health")
async def health():
    s = await ENGINE.snapshot()
    return {
        "ok": True,
        "device_connected": s["device"]["connected"],
        "clock_synced": s["clock"]["valid"],
        "relay_connected": bool((s.get("relay") or {}).get("connected")),
        "build": BUILD_ID,
    }


@app.get("/api/v1/observations/wearable")
async def wearable_observation():
    """Capstone join contract: match_id + global_player_id + timestamp."""
    from .hub_bridge import sample_to_observation, snapshot_to_sample

    s = await ENGINE.snapshot()
    player_id = int((s.get("player_id") or 7))
    sample = snapshot_to_sample(s, player_id)
    if sample is None:
        return JSONResponse({"ok": False, "reason": "no_sample_yet"}, status_code=404)
    return JSONResponse(sample_to_observation(sample, match_id=s.get("match_id") or "live"))


@app.get("/api/latest")
async def latest():
    return JSONResponse(await ENGINE.snapshot())


@app.get("/api/ecg")
async def ecg_trace(seconds: float = 4.0):
    """The last few seconds of the chest ECG with detected beats, for display."""
    return JSONResponse(await ENGINE.ecg_trace(min(max(seconds, 1.0), 10.0)))


@app.get("/api/vest")
async def vest(since: float = -1.0):
    out = await ENGINE.vest_view(since)
    last = ENGINE.state["device"].get("last_packet_mono_ns")
    out["connected"] = bool(last and time.perf_counter_ns() - last < 15_000_000_000)
    return out


@app.post("/api/battery/meter")
async def battery_meter(body: dict):
    try:
        async with ENGINE.lock:
            scale = ENGINE.battery.set_meter(float(body.get("volts")))
    except (TypeError, ValueError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    return {"ok": True, "scale": round(scale, 4)}


@app.post("/api/session/start")
async def session_start(body: dict):
    return await ENGINE.start_session(body.get("name"))


@app.post("/api/session/stop")
async def session_stop():
    out = await ENGINE.stop_session()
    return JSONResponse(out if out else {"error": "no session is running"}, status_code=200 if out else 409)


@app.get("/api/vitals")
async def vitals():
    s = await ENGINE.snapshot()
    return JSONResponse(s["vitals"])


@app.get("/api/stream")
async def processed_stream():
    """Processed state as NDJSON at 10 Hz."""
    async def generate():
        while True:
            state = await ENGINE.snapshot()
            yield json.dumps(state, separators=(",", ":")) + "\n"
            await asyncio.sleep(0.1)
    return StreamingResponse(generate(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})


@app.get("/api/raw-stream")
async def raw_stream():
    """Every synchronized raw sensor packet as NDJSON."""
    q = ENGINE.raw_broadcast.subscribe()

    async def generate():
        try:
            while True:
                item = await q.get()
                yield json.dumps(item, separators=(",", ":")) + "\n"
        finally:
            ENGINE.raw_broadcast.unsubscribe(q)

    return StreamingResponse(generate(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})


# ============================================================================
# Main
# ============================================================================

def main():
    global ARGS, ENGINE

    parser = argparse.ArgumentParser()
    parser.add_argument("--http-port", type=int, default=8081)
    parser.add_argument("--record", default=None, help="Optional synchronized raw NDJSON output file")
    parser.add_argument("--calibration", default=None, help="Optional IMU calibration JSON")
    parser.add_argument("--player-id", type=int, default=7, help="Roster id fused with vision tracks")
    parser.add_argument("--match-id", default="live")
    parser.add_argument("--relay-url", default=os.environ.get("CPG44_RELAY_URL", ""),
                        help="Required relay origin: https://cpg44.nivaspms.com")
    parser.add_argument("--relay-token", default=os.environ.get("CPG44_RELAY_TOKEN", ""),
                        help="X-Auth token for the VPS relay (prefer environment variable)")
    parser.add_argument("--allow-local-relay", action="store_true",
                        help="testing only: accept a relay on http://127.0.0.1")
    ARGS = parser.parse_args()

    local = ARGS.allow_local_relay and ARGS.relay_url.startswith("http://127.0.0.1:")
    if local and len(ARGS.relay_token) < 32:
        raise SystemExit("CPG44_RELAY_TOKEN must contain at least 32 characters")
    if not ARGS.relay_url:
        raise SystemExit("CPG44_RELAY_URL is required and must be https://cpg44.nivaspms.com")
    if ARGS.relay_url and not local:
        from urllib.parse import urlparse

        parsed = urlparse(ARGS.relay_url)
        host = parsed.hostname or ""
        if parsed.scheme != "https":
            raise SystemExit("The remote relay URL must use HTTPS")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise SystemExit("Use the relay DNS hostname, not a direct IP address")
        if (
            host.lower() != "cpg44.nivaspms.com"
            or parsed.port not in (None, 443)
            or parsed.path not in ("", "/")
            or parsed.params
            or parsed.query
            or parsed.fragment
        ):
            raise SystemExit("The relay origin must be exactly https://cpg44.nivaspms.com")
        if len(ARGS.relay_token) < 32:
            raise SystemExit("CPG44_RELAY_TOKEN must contain at least 32 characters")

    # Each vest keeps its own IMU calibration unless a file is given.
    default_cal = Path(__file__).resolve().parents[2] / "data" / "live" / f"imu_calibration_vest{ARGS.player_id}.json"
    ENGINE = TelemetryEngine(
        record_path=ARGS.record,
        calibration_path=ARGS.calibration or str(default_cal),
    )
    ENGINE.state["player_id"] = ARGS.player_id
    ENGINE.state["match_id"] = ARGS.match_id

    print(f"\n=== {BUILD_ID} ===")
    print(f"Sensor hub API: http://127.0.0.1:{ARGS.http_port}/api/latest (shown in the app under Vest readings)")
    print(f"Debug:     http://127.0.0.1:{ARGS.http_port}/debug/routes")
    print("Registered routes:")
    for route in sorted(
        getattr(r, "path", "")
        for r in app.routes
        if getattr(r, "path", None)
    ):
        print("  ", route)
    print()

    uvicorn.run(app, host=os.environ.get("CPG44_HUB_HOST", "127.0.0.1"), port=ARGS.http_port, log_level="warning")


if __name__ == "__main__":
    main()
