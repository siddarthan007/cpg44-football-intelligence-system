"""Vest calibration and filtering against synthetic ground truth."""

import math
from collections import deque

import numpy as np

from soccer_analytics.sensors.calibration import (G, AccelAutoCal, GpsKalman, GyroBias, player_load)


def test_gyro_bias_learnt_only_when_still():
    rng = np.random.default_rng(0)
    true = np.array([0.03, -0.05, 0.02])
    gb = GyroBias(fs=50)
    for _ in range(200):                                       # moving: rotation + accelerations
        gb.update(true + rng.normal(0, 1.5, 3), np.array([3.0, 1.0, G + 4]))
    assert not gb.calibrated
    for _ in range(60):                                        # 1.2 s on the bench
        gb.update(true + rng.normal(0, 0.003, 3), np.array([0, 0, G]) + rng.normal(0, 0.02, 3))
    assert gb.calibrated and np.allclose(gb.bias, true, atol=0.002)


def test_accel_autocal_recovers_bias_and_scale_from_still_poses():
    rng = np.random.default_rng(1)
    b, s = np.array([0.25, -0.18, 0.4]), np.array([1.03, 0.97, 1.015])
    cal = AccelAutoCal()
    dirs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1), (1, 1, 1), (-1, 1, -1), (1, -1, 1)]
    for d in dirs:
        u = np.asarray(d, float) / np.linalg.norm(d)
        cal.add_still_mean(G * u / s + b + rng.normal(0, 0.005, 3))
    assert cal.calibrated
    assert np.allclose(cal.bias, b, atol=0.02) and np.allclose(cal.scale, s, atol=0.004)
    assert abs(np.linalg.norm(cal.apply(G * np.array([0, 0, 1]) / s + b)) - G) < 0.02


def test_player_load_is_zero_at_rest_and_grows_with_impacts():
    rest = np.tile([0, 0, 1.0], (100, 1))
    assert player_load(rest) == 0.0
    steps = rest.copy(); steps[::10, 2] += 1.5
    assert player_load(steps) > 0.25


def test_gps_kalman_speed_and_distance_with_doppler():
    rng = np.random.default_rng(2)
    k = GpsKalman()
    lat0, lon0 = 30.35, 76.37
    m_per_deg_lat, m_per_deg_lon = 111_320.0, 111_320.0 * math.cos(math.radians(lat0))
    # 10 s standing, then 20 s running north-east at 6 m/s, at 5 Hz
    for i in range(150):
        t = i * 0.2
        v = 0.0 if t < 10 else 6.0
        d = 0.0 if t < 10 else 6.0 * (t - 10)
        e, n = d * math.sin(math.radians(45)), d * math.cos(math.radians(45))
        lat = lat0 + (n + rng.normal(0, 2.0)) / m_per_deg_lat
        lon = lon0 + (e + rng.normal(0, 2.0)) / m_per_deg_lon
        st = k.update(t, lat, lon, v + rng.normal(0, 0.2), 45 + rng.normal(0, 3) if v else 0.0, hdop=1.0, sats=8)
    assert abs(st["speed_mps"] - 6.0) < 0.4
    assert abs(st["distance_m"] - 6.0 * 19.8) < 8.0               # no jitter distance while standing


def _gauge_run(gauge, seconds, volts, t0):
    out = None
    for k in range(int(seconds / 2)):
        out = gauge.update(t0 + 2 * k, volts(2 * k) if callable(volts) else volts)
    return out, t0 + seconds


def test_battery_reads_the_same_on_and_off_the_charger():
    """Voltages from the vest's log of 26 November 2026: 3.77 V, plugged in 4.09 V, out again 3.785 V."""
    from soccer_analytics.sensors.calibration import BatteryGauge
    g = BatteryGauge()
    before, t = _gauge_run(g, 120, 3.772, 0)
    on, t = _gauge_run(g, 420, lambda k: 4.083 + 0.00003 * k, t)
    assert on["charging"] and on["minutes_to_full"] > 60 and abs(on["pct"] - before["pct"]) < 8
    off, t = _gauge_run(g, 120, 3.785, t)
    assert not off["charging"] and abs(off["pct"] - on["pct"]) < 4
    assert 0.2 < off["ohm"] < 0.4
    assert 8 < off["minutes_left"] / 60 < 9.5                     # about half of 3 Ah at 0.19 A


def test_battery_notices_the_charger_was_removed_during_a_gap():
    from soccer_analytics.sensors.calibration import BatteryGauge
    g = BatteryGauge()
    _, t = _gauge_run(g, 60, 3.772, 0)
    on, t = _gauge_run(g, 300, 4.085, t)
    off, t = _gauge_run(g, 60, 3.785, t + 480)                    # eight minutes without readings
    assert on["charging"] and not off["charging"] and abs(off["pct"] - on["pct"]) < 8


def test_battery_falls_at_the_vests_own_draw_and_warns():
    from soccer_analytics.sensors.calibration import BatteryGauge
    g = BatteryGauge()
    first, t = _gauge_run(g, 60, 3.80, 0)
    last, _ = _gauge_run(g, 3600, lambda k: 3.80 - 0.018 * k / 3600, t)   # an hour on the flat of the curve
    assert 3 < first["pct"] - last["pct"] < 8                     # 0.19 A of 3 Ah is 6.3 % an hour
    low = BatteryGauge()
    assert _gauge_run(low, 20, 3.50, 0)[0]["level"] == "low"
    assert BatteryGauge().update(0.0, None) is None               # on USB there is no cell reading


def test_battery_survives_a_restart_on_the_charger_and_takes_a_meter_reading(tmp_path):
    from soccer_analytics.sensors.calibration import BatteryGauge
    f = str(tmp_path / "battery_vest1.json")
    g = BatteryGauge(f)
    for k in range(100):
        g.update(2.0 * k, 3.78, 1000.0 + 2 * k)
    again = BatteryGauge(f)
    out = again.update(0.0, 4.09, 1000.0 + 1500)                  # started again 25 min later, plugged in meanwhile
    assert out["charging"] and abs(out["pct"] - g.soc) < 12
    meter = BatteryGauge()
    for k in range(10):
        meter.update(2.0 * k, 3.70)
    assert abs(meter.set_meter(3.774) - 1.02) < 1e-6
    assert abs(meter.update(30.0, 3.70)["volts"] - 3.774) < 1e-3


def test_body_load_matches_the_hundred_hertz_definition():
    from soccer_analytics.sensors.calibration import player_load
    rng = np.random.default_rng(2)
    t = np.arange(0, 60, 0.01)
    a = np.zeros((len(t), 3))
    for f in (1.4, 2.8, 5.6, 8.4, 11.2):                          # strides and their harmonics, under the 21 Hz filter
        for ax in range(3):
            a[:, ax] += rng.uniform(0.1, 0.8) / f * 2.8 * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28))
    a[:, 2] += 1.0
    true = np.sum(np.linalg.norm(np.diff(a, axis=0), axis=1)) / 100
    plain = np.sum(np.linalg.norm(np.diff(a[::2], axis=0), axis=1)) / 100
    ours = player_load(a[::2])
    assert abs(ours / true - 1) < 0.02 and abs(ours / true - 1) < abs(plain / true - 1)


def test_two_still_poses_already_remove_what_they_can_see():
    """The vest rested at 0.96 g: inside the data sheet's error, so correctable at once."""
    cal = AccelAutoCal()
    bias, scale = np.array([0.2, -0.3, 0.45]), np.array([1.01, 0.985, 1.02])
    true = [np.array([0, 0, G]), np.array([G, 0, 0]), np.array([0, -G, 0])]
    raw = [v / scale + bias for v in true]
    assert abs(np.linalg.norm(raw[0]) - G) > 0.2
    for r in raw[:2]:
        cal.add_still_mean(r)
    assert not cal.calibrated                                     # six sides are still needed for the full fit
    for r in raw[:2]:
        assert abs(np.linalg.norm(cal.apply(r)) - G) < 0.03
    assert not cal.add_still_mean(np.array([0, 0, 2 * G]))        # a faulty reading is not a pose


def test_orientation_starts_upright_and_is_not_thrown_by_impacts():
    from soccer_analytics.sensors.hub import Mahony6D, q_rotation_matrix
    f = Mahony6D()
    tilt = np.radians(30)
    g_body = np.array([0.0, np.sin(tilt) * G, np.cos(tilt) * G])
    q = f.update(np.zeros(3), g_body, 0.02)
    up = q_rotation_matrix(q) @ g_body
    assert np.allclose(up, [0, 0, G], atol=0.05)                  # right from the first sample
    for k in range(100):                                          # two seconds of 5 g knocks from the side
        q = f.update(np.zeros(3), np.array([5 * G * np.sin(k), 0.0, G]), 0.02)
    up = q_rotation_matrix(q) @ g_body
    assert np.degrees(np.arccos(up[2] / G)) < 6


def test_gps_wander_is_not_walking_while_the_vest_is_still():
    rng = np.random.default_rng(3)
    free, held = GpsKalman(), GpsKalman()
    for k in range(1500):                                         # five minutes on a bench
        lat, lon = 30.35 + rng.normal(0, 2e-5), 76.36 + rng.normal(0, 2e-5)
        v, c = abs(rng.normal(0, 0.35)), rng.uniform(0, 360)
        free.update(k * 0.2, lat, lon, v, c, 1.2, 7)
        held.update(k * 0.2, lat, lon, v, c, 1.2, 7)
        held.hold()
    assert held.distance_m < 12 and held.distance_m < free.distance_m


def _running_profiles(n=20, secs=150, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(0, secs, 0.2)
    out = {}
    for k in range(n):
        v = np.zeros(len(t)); x = 2.0
        for i in range(len(t)):
            x += 0.2 * (2.5 - x) * 0.2 + rng.normal(0, 0.45)
            if rng.random() < 0.004:
                x += rng.uniform(3, 5)                       # a sprint burst
            x = float(np.clip(x, 0, 8.5)); v[i] = x
        out[k] = (t, v)
    return out


def _vest_from_speed(t, v, offset_s, seed=3):
    rng = np.random.default_rng(seed)
    ti = np.arange(t[0], t[-1], 0.02)                         # 50 Hz IMU
    vi = np.interp(ti, t, v)
    cadence = 1.3 + 0.22 * vi                                # Hz
    phase = 2 * np.pi * np.cumsum(cadence) * 0.02
    impact = (1.0 + 1.7 * vi) * np.clip(np.sin(phase), 0, None) ** 3
    a = np.column_stack([rng.normal(0, 0.5, len(ti)) + 0.4 * impact,
                         rng.normal(0, 0.5, len(ti)) + 1.2,
                         G + impact + rng.normal(0, 0.6, len(ti))])
    return ti + offset_s, a                                   # vest clock runs ahead by offset_s


def test_vest_is_matched_to_its_wearer_and_clock_offset_recovered():
    from soccer_analytics.sensors.association import associate, imu_envelope, track_envelope
    prof = _running_profiles()
    tracks = {}
    for k, (t, v) in prof.items():
        v = v.copy()
        if k % 3 == 0:
            v[(t > 40) & (t < 90)] = np.nan                  # out of the camera view for a while
        tracks[k] = track_envelope(t, v)
    tv, a = _vest_from_speed(*prof[7], offset_s=0.8)
    res = associate({1: imu_envelope(tv, a)}, tracks)[1]
    assert res.track == 7 and res.confident
    assert abs(res.lag_s - 0.8) <= 0.4


def test_two_vests_never_claim_the_same_player():
    from soccer_analytics.sensors.association import associate, imu_envelope, track_envelope
    prof = _running_profiles(seed=5)
    tracks = {k: track_envelope(t, v) for k, (t, v) in prof.items()}
    vests = {1: imu_envelope(*_vest_from_speed(*prof[4], 0.0, seed=1)),
             2: imu_envelope(*_vest_from_speed(*prof[11], -0.6, seed=2))}
    res = associate(vests, tracks)
    assert res[1].track == 4 and res[2].track == 11


def test_live_associator_binds_after_two_confident_runs():
    from soccer_analytics.sensors.association import LiveAssociator
    prof = _running_profiles(n=12, secs=150, seed=7)
    tv, a = _vest_from_speed(*prof[5], offset_s=0.3, seed=4)
    la = LiveAssociator()
    t0 = 1.8e9
    for t, ax in zip(tv, a):
        la.add_vest(9, t0 + t, ax / 9.80665)
    binds = {}
    for k, (t, v) in prof.items():
        for ti, vi in zip(t, v):
            la.add_track(k, t0 + ti, vi)
    for now in np.arange(t0 + 60, t0 + 150, 10):
        binds.update(la.step(now))
    assert binds == {9: 5}


def test_gyro_calibrates_even_with_a_4_percent_accelerometer_scale_error():
    """A real MPU6050 read 9.4 m/s2 at rest; the strict gravity test never saw it as still."""
    rng = np.random.default_rng(2)
    bias = np.array([0.03, -0.02, 0.01])
    cal = GyroBias(fs=50.0)
    for _ in range(120):
        accel = np.array([0.0, 0.0, 9.4]) + rng.normal(0, 0.01, 3)
        cal.update(bias + rng.normal(0, 0.002, 3), accel, accel_tolerance=1.5)
    assert cal.calibrated and np.allclose(cal.bias, bias, atol=0.003)
    moving = GyroBias(fs=50.0)
    for k in range(120):                                   # handled pod: gravity reading wobbles
        accel = np.array([0.0, 0.3 * np.sin(k / 3), 9.4 + 0.4 * np.sin(k / 2)])
        moving.update(bias + rng.normal(0, 0.002, 3), accel, accel_tolerance=1.5)
    assert not moving.calibrated


def test_vest_lying_still_counts_as_still_before_accel_calibration():
    """An uncalibrated accelerometer offset (10.5 m/s2 upside down) must not
    read as constant motion: stillness also follows how steady the reading is."""
    import numpy as np
    from soccer_analytics.sensors.hub import TelemetryEngine
    engine = TelemetryEngine()
    rng = np.random.default_rng(3)
    t0 = 10_000_000_000
    for k in range(150):
        a = np.array([0.7, -0.3, -10.45]) + rng.normal(0, 0.01, 3)
        g = np.array([-0.0445, 0.0019, 0.0050]) + rng.normal(0, 0.001, 3)
        engine._process_imu({"a": a.tolist(), "g": g.tolist(), "m": [27.9, 10.1, -20.0], "device_us": 1_000_000 + k * 20_000,
                             "host_mono_ns": t0 + k * 20_000_000, "host_unix_ns": 1_800_000_000_000_000_000 + k * 20_000_000,
                             "clock_synced": True, "transport_delay_ms": 120.0, "temp_c": 31.0})
    assert engine.state["imu"]["stationary"] is True


def test_partial_accelerometer_poses_survive_a_restart(tmp_path):
    import json
    import numpy as np
    from soccer_analytics.sensors.hub import TelemetryEngine
    path = tmp_path / "imu.json"
    first = TelemetryEngine(calibration_path=str(path))
    first.accel_cal.poses = [np.array([0.0, 0.0, 9.6]), np.array([9.7, 0.0, 0.2])]
    first._save_calibration()
    assert len(json.loads(path.read_text())["accel_poses_mps2"]) == 2
    second = TelemetryEngine(calibration_path=str(path))
    assert len(second.accel_cal.poses) == 2 and not second.accel_scale_calibrated
    assert TelemetryEngine(calibration_path=str(tmp_path / "missing.json")).accel_cal.poses == []


def test_vest_counts_impacts_once_per_jolt():
    import numpy as np
    from soccer_analytics.sensors.hub import TelemetryEngine
    engine = TelemetryEngine()
    t0, rng = 10_000_000_000, np.random.default_rng(0)           # a real sensor's noise: exact repeats mean a fault

    def feed(k, g):
        engine._process_imu({"a": [*rng.normal(0, 0.02, 2), 9.81 * g + rng.normal(0, 0.005)], "g": [0.0, 0.0, 0.0], "m": [20.0, 0.0, -30.0],
                             "device_us": 1_000_000 + k * 20_000, "host_mono_ns": t0 + k * 20_000_000,
                             "host_unix_ns": 1_800_000_000_000_000_000 + k * 20_000_000, "clock_synced": True,
                             "transport_delay_ms": 100.0, "temp_c": 30.0})
    for k in range(110):
        g = 2.5 if k % 25 == 0 else 1.0           # running footstrikes: not impacts
        g = 6.0 if k in (50, 52) else g           # one tackle, ringing for two samples
        g = 7.5 if k == 80 else g                 # a second, harder jolt later
        feed(k, g)
    imu = engine.state["imu"]
    assert imu["impacts"] == 2 and imu["peak_g"] == 7.5


def test_a_broken_motion_sensor_is_refused_and_a_hard_effort_is_not():
    """Values taken from the vest on 2 December 2026 when its motion board lost contact."""
    from soccer_analytics.sensors.calibration import ImuFault
    rng = np.random.default_rng(1)
    f = ImuFault()
    stuck = [(0.0, 111.24, -60.99), (7.36, 111.24, -60.99), (7.36, 0.0, 0.0)]
    flags = [f.update(stuck[k % 5 % 3], (0.0, 12.24, 14.92)) for k in range(200)]
    assert all(flags[5:])                                            # within a tenth of a second
    assert f.update((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))                    # a dead chip reads zeros
    clean = [f.update(rng.normal((0, 0, 9.8), 0.03), rng.normal(0, 0.01, 3)) for _ in range(300)]
    assert not any(clean[200:])                                          # trusted again after two clean seconds
    run = ImuFault()
    hard = [run.update(rng.normal((0, 0, 9.8), 0.1) + np.array([0, 0, 25 * np.sin(k * 0.35)]), rng.normal(0, 3, 3)) for k in range(1500)]
    assert not any(hard)                                                 # sprinting is not a fault
    still = ImuFault()
    assert not any(still.update(np.round(rng.normal((0, 0, 9.4), 0.004), 2), (0, 0, 0)) for _ in range(500))
