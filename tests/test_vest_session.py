"""The vest-only session: figures checked against motion whose answer is known."""

import asyncio
import json
import math
from datetime import date, timedelta

import httpx
import pytest

from soccer_analytics.sensors.calibration import GpsKalman
from soccer_analytics.sensors.load_model import LoadModels, days_from_sessions, relative_features, week_features
from soccer_analytics.sensors.vest_session import VestSession


def _run(session, profile, t0=100.0, hz=5):
    """Feed a list of (seconds, speed at the end of them) as 5 Hz GPS speeds."""
    t, v = t0, profile[0][1]
    for seconds, target in profile:
        n, v0 = int(seconds * hz), v
        for k in range(1, n + 1):
            t += 1 / hz
            v = v0 + (target - v0) * k / n
            session.add_gps(t, v, 30.35, 76.36 + t * 1e-6)
    return t


def test_distance_zones_and_held_sprint():
    s = VestSession()
    _run(s, [(1, 3.0), (30, 3.0), (3, 8.0), (5, 8.0), (2, 2.5), (20, 2.5)])
    t = s.totals(70)
    # 30 s at 3, ramp 3 to 8 over 3 s, 5 s at 8, ramp to 2.5 over 2 s, 20 s at 2.5
    expect = 30 * 3 + 3 * 5.5 + 5 * 8 + 2 * 5.25 + 20 * 2.5 + 3 * 0.8
    assert t["distance_m"] == pytest.approx(expect, abs=3)
    assert sum(t["zone_m"]) == pytest.approx(t["distance_m"], abs=0.5)
    assert t["sprints"] == 1 and t["top_kmh"] == pytest.approx(28.8, abs=0.1)
    assert 40 < t["sprint_m"] < 55
    # about 207 m on grass costs 4.6 J/kg/m plus the two speed changes: 15 to 25 kcal at 70 kg
    assert 14 < t["energy_kcal"] < 28


def test_efforts_are_banded_by_strength():
    s = VestSession()
    _run(s, [(1, 1.0), (4, 1.0), (2, 6.0), (4, 6.0), (1.2, 1.0), (6, 1.0), (4, 4.0), (3, 4.0)])
    t = s.totals()
    assert sum(t["acc_bands"]) == 1 and t["acc_bands"][0] == 1      # 2.5 m/s²; the last rise (0.75) is no effort
    assert sum(t["dec_bands"]) == 1 and t["dec_bands"][2] == 1      # 4.2 m/s²
    assert 3.5 < t["max_dec"] < 4.6


def test_standing_still_adds_no_distance_and_gaps_are_not_bridged():
    s = VestSession()
    for k in range(300):
        s.add_gps(k * 0.2, 0.15 + 0.1 * math.sin(k))
    assert s.totals()["distance_m"] == 0
    s.add_gps(100.0, 5.0)                                            # 40 s later: no straight line in between
    assert s.totals()["distance_m"] == 0


def test_jump_height_follows_from_time_in_the_air():
    s = VestSession()
    air = 0.5                                                        # h = g t² / 8 = 0.31 m
    for k in range(400):
        t = k * 0.02
        mag = 1.0 if t < 2 or t > 2 + air + 0.2 else 0.05 if t < 2 + air else 3.2
        s.add_imu(t, (0.0, 0.0, mag))
    t = s.totals()
    assert t["jumps"] == 1 and t["best_jump_m"] == pytest.approx(0.31, abs=0.04)


def test_steps_are_regular_and_shaking_is_not_walking():
    walk, hold = VestSession(), VestSession()
    for k in range(1500):                                            # 30 s at 2 steps a second
        t = k * 0.02
        walk.add_imu(t, (0.0, 0.0, 1.0 + 0.25 * math.sin(2 * math.pi * 2.0 * t)))
        hold.add_imu(t, (0.0, 0.0, 1.0 + 0.01 * math.sin(2 * math.pi * 2.0 * t)))
    assert walk.steps == pytest.approx(60, abs=6) and walk.cadence == pytest.approx(120, abs=6)
    assert hold.steps == 0 and hold.cadence is None


def test_one_knock_is_one_impact_in_its_strongest_band():
    s = VestSession()
    for k, mag in enumerate([1, 1, 5.5, 7.4, 9.6, 6, 1, 1]):
        s.add_imu(k * 0.02, (0.0, 0.0, float(mag)))
    assert s.totals()["impacts"] == [0, 0, 1] and s.totals()["peak_g"] == 9.6


def test_a_still_vest_gathers_no_load():
    s = VestSession()
    for k in range(500):
        s.add_imu(k * 0.02, (0.0, 0.0, 1.0 + 0.004 * (-1) ** k), still=True)
    assert s.totals()["body_load"] == 0


def test_without_gps_there_is_no_distance_rather_than_zero():
    s = VestSession()
    s.add_imu(1.0, (0, 0, 1.0))
    assert s.totals()["distance_m"] is None and "top_kmh" not in s.totals()


def test_gps_filter_recovers_after_a_long_gap():
    kf = GpsKalman()
    for k in range(20):
        kf.update(k * 0.2, 30.35, 76.36 + k * 1e-6, 0.5, 90.0, 1.0, 8)
    after = kf.update(60.0, 30.3510, 76.3610, 0.5, 90.0, 1.0, 8)     # 56 s indoors, then elsewhere
    assert kf.latlon() == pytest.approx((30.3510, 76.3610), abs=1e-6)
    moved = kf.update(60.2, 30.35101, 76.3610, 3.0, 0.0, 1.0, 8)
    assert after is not None and moved["speed_mps"] > 1.0            # it keeps following


def test_load_features_match_their_definition():
    days = [{"sessions": 1, "km": 5, "fast_km": 1, "sprint_km": 0.1, "effort": 0.5}] * 6 + [{"sessions": 0}]
    x = week_features(days)
    assert x[0] == 30 and x[1] == 0 and x[8] == 1                    # weekly km, yesterday, rest days
    assert relative_features([1.0] * 27) is None                     # needs four full weeks
    assert relative_features([0.0] * 24 + [100.0] * 4) is None       # and at least eight sessions
    even = relative_features([50.0] * 28)
    assert even[0] == pytest.approx(1.0, abs=0.2)                    # this week like the three before it


def test_injury_model_abstains_and_ranks_load():
    m = LoadModels()
    if m.meta is None:
        pytest.skip("model files not trained on this machine")
    assert m.injury([{}] * 7)["available"] is False
    easy = [{"sessions": 1, "km": 4, "fast_km": 0.2, "sprint_km": 0, "effort": 0.2}, {}] * 3 + [{}]
    hard = [{"sessions": 2, "km": 16, "fast_km": 5, "sprint_km": 0.6, "effort": 0.8}] * 7
    a, b = m.injury(easy), m.injury(hard)
    assert a["available"] and b["available"] and b["times_usual"] > a["times_usual"]
    assert m.soreness([0.0] * 28)["available"] is False


def test_sessions_become_days():
    today = date(2026, 12, 2)
    rows = [{"date": "2026-12-02", "distance_m": 4000, "fast_m": 600, "sprint_m": 50, "rpe": 6, "duration_s": 3600},
            {"date": "2026-12-02", "distance_m": 1000, "rpe": 3, "duration_s": 600},
            {"date": "2026-10-01", "distance_m": 9000}]
    d = days_from_sessions(rows, today, 7)
    assert len(d) == 7 and d[-1]["km"] == 5.0 and d[-1]["sessions"] == 2 and d[-1]["effort"] == 0.6
    assert d[-1]["load"] == pytest.approx(6 * 60 + 3 * 10) and d[0]["km"] == 0


def test_session_files_and_risk_over_the_api(tmp_path):
    from fastapi import FastAPI

    from cpg44_api.vest import make_router
    app = FastAPI()
    app.include_router(make_router(lambda: "http://127.0.0.1:9", tmp_path))
    root = tmp_path / "data" / "sessions"
    root.mkdir(parents=True)
    now = date.today() - timedelta(days=1)
    from datetime import datetime
    started = datetime(now.year, now.month, now.day, 12).timestamp()
    rec = {"id": "20261201T120000", "name": "Tuesday", "player_id": 1, "started_unix": started, "trail": [],
           "totals": {"duration_s": 1800, "distance_m": 3500, "fast_m": 500, "sprint_m": 40, "body_load": 210}, "heart_zones": {"trimp": 60}}
    (root / "20261201T120000.json").write_text(json.dumps(rec))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/api/v1/vest/sessions")).json()[0]["trimp"] == 60
            assert (await c.get("/api/v1/vest/sessions", params={"vest": 2})).json() == []
            assert (await c.get("/api/v1/vest/sessions/..%2Fx")).status_code == 404
            assert (await c.patch("/api/v1/vest/sessions/20261201T120000", json={"rpe": 14})).status_code == 422
            assert (await c.patch("/api/v1/vest/sessions/20261201T120000", json={"rpe": 7})).json()["rpe"] == 7
            r = (await c.get("/api/v1/vest/risk")).json()
            assert r["days"][-2]["km"] == 3.5 and r["days"][-2]["effort"] == 0.7
            assert r["soreness"]["available"] is False
            assert (await c.post("/api/v1/vest/plan", json={"days": [1]})).status_code == 422
            assert (await c.get("/api/v1/vest/live")).status_code == 503        # reader not running: said plainly
            assert (await c.delete("/api/v1/vest/sessions/20261201T120000")).json()["ok"]
            assert (root / "removed" / "20261201T120000.json").exists()
    asyncio.run(check())


def test_pitch_is_found_from_corners_walked_with_gps_error():
    import numpy as np
    from soccer_analytics.sensors import ground
    rng = np.random.default_rng(5)
    lat0, lon0, turn = 30.3536, 76.3617, math.radians(37)
    k = math.cos(math.radians(lat0))

    def place(x, y):                                                 # a known pitch, turned 37 degrees
        e, n = math.cos(turn) * x - math.sin(turn) * y, math.sin(turn) * x + math.cos(turn) * y
        return {"lat": lat0 + n / 111320, "lon": lon0 + e / (111320 * k)}
    L, W = 105, 68
    exact = ground.fit([place(0, 0), place(L, 0), place(L, W), place(0, W)], L, W)
    assert exact["error_m"] < 0.01
    x, y = ground.to_pitch(exact, **place(52.5, 34))
    assert abs(x - 52.5) < 0.01 and abs(y - 34) < 0.01               # the centre spot
    assert ground.to_pitch(exact, **place(10, 5))[1] == pytest.approx(63, abs=0.01)     # near side is the bottom of the board
    errs = []
    for _ in range(40):                                              # corners each 2.5 m out, as a patch antenna gives
        c = [place(a + rng.normal(0, 1.8), b + rng.normal(0, 1.8)) for a, b in ((0, 0), (L, 0), (L, W), (0, W))]
        x, y = ground.to_pitch(ground.fit(c, L, W), **place(80, 20))
        errs.append(math.hypot(x - 80, y - (W - 20)))
    assert np.median(errs) < 2.0
    with pytest.raises(ValueError):
        ground.fit([place(0, 0), place(L, W), place(L, 0), place(0, W)], L, W)          # wrong order
    with pytest.raises(ValueError):
        ground.fit([place(0, 0), place(60, 0), place(60, 40), place(0, 40)], L, W)      # wrong size
