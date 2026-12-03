"""Camera recording and the pictures drawn from a day of tests."""

import json
import math
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from soccer_analytics.live_record import LiveRecorder, to_mp4
from soccer_analytics.sensors import field_pictures

DAY = "2026-11-20"
T0 = datetime.fromisoformat(DAY).timestamp() + 36000
M = 111_320.0


def row(at, **kw):
    ns = int(at * 1e9)
    return {"boot_id": "b", "host_unix_ns": ns, "source_unix_ns": ns, "transport_delay_ms": 250.0, **kw}


def ecg(t, seq, bpm=120):
    v = []
    for k in range(50):
        ph = ((t + k / 250 - T0) * bpm / 60) % 1
        v.append(round(2048 + 700 * math.exp(-((ph - 0.3) / 0.012) ** 2) + 90 * math.exp(-((ph - 0.55) / 0.05) ** 2) + 6 * math.sin(k * 1.7)))
    return row(t, t="ecg", seq=seq, fs=250, v=v, lead_off=False)


def test_recording_keeps_the_clock(tmp_path):
    rec = LiveRecorder(tmp_path / "camera_1")
    for k in range(60):
        if 20 <= k < 35:                # frames lost on the way
            continue
        rec.add(np.full((180, 320, 3), k * 4, np.uint8), T0 + k / 25)
    rec.still(np.zeros((180, 320, 3), np.uint8))
    rec.rows(T0, [{"track_id": 4, "player_id": 1, "team": 1, "x": 10.0, "y": 5.0, "speed_mps": 3.0, "speed_error_mps": 0.4}])
    rec.close()
    mp4 = to_mp4(tmp_path / "camera_1.mkv")
    cap = cv2.VideoCapture(str(mp4))
    n = 0
    while cap.read()[0]:
        n += 1
    assert abs(n - 60) <= 1                                     # the gap was held, so seconds in the file are seconds on the clock
    assert abs(json.loads((tmp_path / "camera_1.json").read_text())["start_unix"] - T0) < 0.01
    assert len(list((tmp_path / "camera_1_pictures").glob("*.jpg"))) == 1
    assert (tmp_path / "camera_1_speeds.csv").read_text().splitlines()[1].endswith("4,1,1,10.000,5.000,3.000,0.400")


def test_pictures_are_drawn_only_for_what_was_recorded(tmp_path):
    logs = tmp_path / "data" / "live_sessions" / "s"
    logs.mkdir(parents=True)
    rows, north = [], 0.0
    for k in range(5 * 160):
        t, v = T0 - 30 + k / 5, 3.0 + 1.5 * math.sin(k / 30)
        north += v / 5
        rows.append(row(t, t="gps", seq=k, fix=True, rx=True, lat=30.0 + north / M, lon=76.0, speed_mps=round(v, 2), course_deg=0.0, sat=9, hdop=1.0, alt_m=250 + 0.1 * math.sin(k)))
    rows += [ecg(T0 - 30 + k / 5, k) for k in range(5 * 160)]
    (logs / "wearable_raw.ndjson").write_text("".join(json.dumps(r) + "\n" for r in sorted(rows, key=lambda r: r["host_unix_ns"])))
    with (logs / "camera_100000_speeds.csv").open("w") as f:
        f.write("unix,track,vest,team,x_m,y_m,speed_mps,speed_error_mps\n")
        for k in range(12 * 100):
            t = T0 + k / 12
            f.write(f"{t:.3f},4,1,1,1,1,{3.0 + 1.5 * math.sin((t - T0 + 30) * 5 / 30):.3f},0.4\n")
    entry = lambda test, a, b, **kw: {"id": test + str(a), "test": test, "label": kw.pop("label", ""), "t0": T0 + a, "t1": T0 + b, "ref": kw.pop("ref", {}), "note": "", "result": kw}
    day = {"day": DAY, "info": {}, "entries": [
        entry("RUN", 0, 10, label="Run", ref={"seconds": 10}, ok=True, reference_kmh=10.8, vest_kmh=11.0, error_kmh=0.2),
        entry("RUN", 12, 20, label="Sprint", ref={"seconds": 8}, ok=True, reference_kmh=13.5, vest_kmh=13.1, error_kmh=-0.4),
        entry("HEART", 0, 100, label="Running", ref={"strap": [{"t": T0 + 60, "bpm": 121}]}, ok=True, coverage=0.95, pairs=[[121, 120.0]])]}
    (tmp_path / "data" / "field_tests").mkdir(parents=True)
    (tmp_path / "data" / "field_tests" / f"{DAY}.json").write_text(json.dumps(day))
    r = field_pictures.make(tmp_path, DAY)
    made = {p["file"] for p in r["pictures"]}
    assert made == {"runs.png", "heart.png", "joined_speed.png"}, r["missing"]
    assert r["trials"]["FT-3"]["mae_kmh"] == 0.3 and r["trials"]["FT-4"]["mae_bpm"] == 1.0
    assert "FT-7" not in r["trials"] and r["trials"]["joined"]["rmse_kmh"] < 1.5
    assert all(Path(r["folder"], f).stat().st_size > 10_000 for f in made)
