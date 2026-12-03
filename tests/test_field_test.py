"""Field test results from recorded readings, and the vest faults seen outdoors."""

import asyncio
import json
import math
import time

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from cpg44_api.field import make_router
from soccer_analytics.sensors import field_test
from soccer_analytics.sensors.association import LiveAssociator
from soccer_analytics.sensors.hub import TelemetryEngine

T0 = 1_796_300_000.0
M = 111_320.0


def gps(t, north_m, speed, sat=9, hdop=1.1, seq=0):
    return {"t": "gps", "boot_id": "b", "seq": seq, "fix": True, "rx": True, "lat": 30.35 + north_m / M, "lon": 76.36, "speed_mps": speed,
            "course_deg": 0.0, "sat": sat, "hdop": hdop, "host_unix_ns": int(t * 1e9), "source_unix_ns": int(t * 1e9), "transport_delay_ms": 250.0}


def imu(t, g, seq):
    return {"t": "imu", "boot_id": "b", "seq": seq, "device_us": int((t - T0 + 100) * 1e6), "a": [0.02 * math.sin(seq), 0.0, 9.80665 * g + 0.02 * math.cos(3 * seq)],
            "g": [0.001, 0.0, 0.0], "host_unix_ns": int(t * 1e9), "source_unix_ns": int(t * 1e9), "transport_delay_ms": 250.0}


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_run_against_the_stopwatch(tmp_path):
    rows = [gps(T0 - 12 + k / 5, 5.0 * k / 5, 5.0, seq=k) for k in range(100)]           # 5 m/s throughout
    log = write(tmp_path / "s" / "wearable_raw.ndjson", rows)
    r = field_test.evaluate("RUN", T0, T0 + 6.0, {"seconds": 6.0}, [log])
    assert r["ok"] and abs(r["reference_kmh"] - 18.0) < 1e-6
    assert abs(r["error_kmh"]) < 0.3
    assert r["health"]["satellites"] == 9


def test_still_gps_reports_scatter(tmp_path):
    rng = np.random.default_rng(1)
    rows = [gps(T0 + k / 5, float(rng.normal(0, 1.0)), 0.1, seq=k) for k in range(300)]
    log = write(tmp_path / "s" / "wearable_raw.ndjson", rows)
    r = field_test.evaluate("GPS", T0, T0 + 60, {}, [log])
    assert r["ok"] and 0.3 < r["scatter_50_m"] < 1.2 and r["scatter_95_m"] > r["scatter_50_m"]


def test_taps_and_jumps(tmp_path):
    rows, seq = [], 0
    air = [(T0 + 8, T0 + 8.45)]                                    # one jump, 0.45 s in the air
    tap = [T0 + 2, T0 + 3, T0 + 4.2]
    for k in range(int(50 * 34)):
        t = T0 - 20 + k / 50
        g = 1.0
        if any(a <= t < b for a, b in air):
            g = 0.05
        elif any(b <= t < b + 0.1 for a, b in air):
            g = 3.0
        elif any(abs(t - x) < 0.011 for x in tap):
            g = 2.6
        rows.append(imu(t, g, seq)); seq += 1
    log = write(tmp_path / "s" / "wearable_raw.ndjson", rows)
    r = field_test.evaluate("TAPS", T0, T0 + 6, {"video_s": [12.0, 13.0, 14.2]}, [log])
    assert r["found"] == 3 and r["compared"] == 3 and r["offset_95_ms"] <= 25
    j = field_test.evaluate("JUMP", T0 + 6, T0 + 13, {"tape_cm": [25]}, [log])
    assert j["found"] == 1 and abs(j["vest_cm"][0] - 25) <= 4


def test_nothing_is_made_up_without_readings(tmp_path):
    for test in ("GPS", "RUN", "HEART", "TAPS", "JUMP", "BATTERY"):
        r = field_test.evaluate(test, T0, T0 + 5, {"seconds": 5}, [tmp_path / "none.ndjson"])
        assert r["ok"] is False and r["why"]


def test_marks_results_and_text(tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(make_router(tmp_path))
    c = TestClient(app)
    assert c.post("/api/v1/field/start", json={"test": "DANCE"}).status_code == 422
    e = c.post("/api/v1/field/start", json={"test": "WEARER"}).json()["entries"][0]
    assert c.post("/api/v1/field/start", json={"test": "GPS"}).status_code == 409        # one at a time
    day = c.post(f"/api/v1/field/stop/{e['id']}", json={}).json()["day"]
    c.patch(f"/api/v1/field/{day}/{e['id']}", json={"ref": {"done": True, "seconds": 31}})
    c.put("/api/v1/field/info", json={"place": "College ground", "player": "A.B."})
    real = time.time()
    monkeypatch.setattr("cpg44_api.field.time.time", lambda: real + 60)
    r = c.post(f"/api/v1/field/{day}/results").json()["entries"][0]["result"]
    assert r["ok"] and r["seconds"] == 31
    text = c.get(f"/api/v1/field/{day}/report.txt").text
    assert "College ground" in text and "Finding the wearer" in text and "—" not in text
    c.delete(f"/api/v1/field/{day}/{e['id']}")
    assert c.get("/api/v1/field").json()["entries"] == []


def feed(eng, packets):
    async def run():
        for p in packets:
            ns = int(p["source_unix_ns"])
            await eng.ingest({k: v for k, v in p.items() if k not in ("host_unix_ns", "transport_delay_ms")}, ns, ns)
    asyncio.run(run())


def test_a_position_sent_twice_counts_once():
    eng = TelemetryEngine()
    rows = []
    for k in range(60):
        a = gps(T0 + k / 5, 3.0 * k / 5, 3.0, seq=2 * k)
        rows += [a, {**a, "seq": 2 * k + 1, "source_unix_ns": a["source_unix_ns"] + 60_000_000}]
    feed(eng, rows)
    assert len(eng.session._gps) <= 16                                   # positions 0.2 s apart, each once
    assert abs(eng.session.distance - 3.0 * 8.2) < 3.0                   # the first seconds show that GPS is steady


def test_a_vest_without_its_motion_board_says_so():
    eng = TelemetryEngine()
    now = time.perf_counter_ns()
    eng.state["device"].update({"mpu6050": False, "last_packet_mono_ns": now})
    v = asyncio.run(eng.vest_view())
    assert v["now"]["imu_missing"] and v["now"]["accel_g"] is None and v["now"]["still"] is None


def test_few_satellites_do_not_add_distance_to_a_standing_player():
    eng = TelemetryEngine()
    feed(eng, [gps(T0 + k / 5, 0.0002 * k, 0.9, sat=5, hdop=3.0, seq=k) for k in range(150)])
    assert eng.session.distance == 0.0 and not eng.session.trail


def wandering(seconds, seed=4):
    """Beside a wall: the positions drift by metres while the Doppler speed says something else."""
    rng = np.random.default_rng(seed)
    drift = np.cumsum(rng.normal(0, 0.9, 5 * seconds))
    return [gps(T0 + k / 5, float(drift[k]), float(abs(rng.normal(0.6, 0.5))), sat=5, hdop=2.8, seq=k) for k in range(5 * seconds)]


def test_gps_wander_beside_a_wall_draws_no_path():
    eng = TelemetryEngine()
    feed(eng, wandering(120))
    assert eng.session.totals()["distance_m"] in (None, 0.0) and not eng.session.trail
    assert eng.session.lost_s > 60 and not eng.state["gps"]["trusted"]


def test_a_real_run_is_believed_after_the_wander():
    eng = TelemetryEngine()
    rows = wandering(40)
    rows += [gps(T0 + 40 + k / 5, 500 + 4.0 * k / 5, 4.0, seq=500 + k) for k in range(150)]      # out in the open
    feed(eng, rows)
    assert eng.state["gps"]["trusted"] and abs(eng.session.distance - 4.0 * 25.5) < 8.0
    assert all(abs(pt[3] - 4.0) < 0.5 for pt in list(eng.session.trail)[-20:])


def test_height_held_by_the_receiver_is_not_a_position():
    eng = TelemetryEngine()
    feed(eng, [{**gps(T0 + k / 5, 2.0 * k / 5, 2.0, sat=5, hdop=2.8, seq=k), "alt_m": 245.5} for k in range(100)])
    assert not eng.state["gps"]["trusted"] and not eng.session.trail


def test_the_wearer_is_found_from_gps_speed_alone():
    rng = np.random.default_rng(3)
    live = LiveAssociator(window_s=90, every_s=10, confirm=1, min_overlap_s=30)
    t = np.arange(0, 80, 0.2)
    path = {k: 2.5 + 2.0 * np.sin(t / (4 + 2 * k) + k) for k in range(5)}
    found = {}
    for i, ti in enumerate(t):
        live.add_gps_speed(1, 1000 + ti, float(path[3][i] + rng.normal(0, 0.2)))
        for k in path:
            live.add_track(k, 1000 + ti, float(path[k][i] + rng.normal(0, 0.2)))
        found.update(live.step(1000 + ti))
    assert found == {1: 3}


def test_a_recorded_match_links_a_vest_that_only_has_gps(tmp_path):
    from soccer_analytics.match_analysis import _link_vests
    rng = np.random.default_rng(5)
    fps, n = 10.0, 900
    t = np.arange(n) / fps
    speed = {k: 2.5 + 2.0 * np.sin(t / (3 + 1.7 * k) + k) for k in range(4)}
    pos = {f: {k: (0.0, 0.0) for k in speed} for f in range(n)}
    velocity = {f: {k: (float(speed[k][f]), 0.0) for k in speed} for f in range(n)}
    north = np.cumsum(speed[2]) / fps
    rows = [gps(T0 + i / 5, float(north[min(n - 1, 2 * i)]), float(max(0.0, speed[2][min(n - 1, 2 * i)] + rng.normal(0, 0.1))), seq=i) for i in range(450)]
    log = write(tmp_path / "s" / "wearable_raw.ndjson", rows)
    _, links = _link_vests([str(log)], pos, velocity, fps, T0, None)
    assert links[0]["confident"] and links[0]["track"] == 2
