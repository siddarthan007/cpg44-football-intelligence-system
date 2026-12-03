"""Results of the tests with a player wearing the vest.

Every test is a stretch of time, marked with a start and a stop on the dashboard.
The stretch is cut out of the recorded readings and played through the same
engine that runs live, so a result here is what the coach would have seen.
References (tape, stopwatch, chest strap) are typed in; nothing is assumed.
"""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np

from .ground import M_PER_DEG

LEAD_S = 20.0            # readings before the start let the filters settle
TAP_G = 1.6              # a tap on the vest, as a jump in acceleration
TAP_GAP_S = 0.5

TESTS: Dict[str, dict] = {
    "GPS": {"title": "GPS standing still", "unit": "m"},
    "PITCH": {"title": "Pitch corners", "unit": "m"},
    "RUN": {"title": "30 m runs", "unit": "km/h"},
    "HEART": {"title": "Heart rate", "unit": "bpm"},
    "TAPS": {"title": "Taps for the clock", "unit": "ms"},
    "WEARER": {"title": "Finding the wearer", "unit": "s"},
    "JUMP": {"title": "Jumps", "unit": "cm"},
    "BATTERY": {"title": "Battery", "unit": "h"},
    "COACH": {"title": "Coach tasks", "unit": ""},
}


# ------------------------------------------------------------------ readings
def packets(logs: Iterable[Path], t0: float, t1: float) -> List[dict]:
    """Readings acquired between two wall-clock times, oldest first."""
    out, lo, hi = [], t0 * 1e9, t1 * 1e9
    for log in logs:
        try:
            if log.stat().st_mtime < t0:
                continue
            fh = log.open(encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    p = json.loads(line)
                except ValueError:
                    continue
                t = p.get("host_unix_ns") or p.get("source_unix_ns")
                if t is not None and lo <= t <= hi:
                    out.append(p)
    seen, unique = set(), []
    for p in sorted(out, key=lambda p: p.get("host_unix_ns") or p["source_unix_ns"]):
        key = (p.get("boot_id"), p.get("t"), p.get("seq"))
        if key in seen and p.get("seq") is not None:
            continue
        seen.add(key)
        unique.append(p)
    return unique


def replay(rows: List[dict], t0: float, t1: float, calibration: Optional[Path] = None) -> dict:
    """The readings through the live engine, with a session that begins at t0."""
    from .hub import TelemetryEngine

    async def run():
        eng = TelemetryEngine(calibration_path=str(calibration) if calibration and calibration.is_file() else None)
        eng._save_calibration = lambda: None                  # a replay never changes the vest's calibration
        started, hr, speed, imu, next_hr = False, [], [], [], t0
        for p in rows:
            ns = int(p.get("host_unix_ns") or p["source_unix_ns"])
            t = ns / 1e9
            if not started and t >= t0:
                eng.session.reset(t0)
                eng.gps_kf.distance_m = 0.0
                started = True
            q = {k: v for k, v in p.items() if k not in ("host_mono_ns", "host_unix_ns", "source_unix_ns", "clock_synced", "transport_delay_ms")}
            q["source_unix_ns"] = ns
            await eng.ingest(q, ns, ns)
            if t < t0:
                continue
            if p.get("t") == "imu" and len(p.get("a") or ()) == 3:
                imu.append((t, *(float(x) / 9.80665 for x in p["a"])))
            if p.get("t") == "gps" and p.get("fix"):
                kf = (eng.state.get("gps") or {}).get("filtered")
                if kf and eng.state["gps"].get("trusted") and eng.state["gps"].get("host_mono_ns") == ns:
                    speed.append((t, float(kf["speed_mps"]), p.get("speed_mps"), float(kf["east_m"]), float(kf["north_m"])))
            if t >= next_hr:
                next_hr = t + 1.0
                e = eng.ecg.estimate(now=t)
                hr.append((t, float(e["bpm"]) if e.get("valid") and e.get("bpm") else None, e.get("reason")))
        return {"totals": eng.session.totals(), "hr": hr, "speed": speed, "imu": imu, "jumps": list(eng.session.jumps)}

    return asyncio.run(run())


def health(rows: List[dict], t0: float, t1: float) -> dict:
    """What arrived, how late, and how strong the signals were."""
    part = [p for p in rows if t0 <= (p.get("host_unix_ns") or p["source_unix_ns"]) / 1e9 <= t1]
    span = max(t1 - t0, 1e-6)
    n = {k: sum(p.get("t") == k for p in part) for k in ("imu", "ecg", "gps", "status")}
    delay = [p["transport_delay_ms"] for p in part if p.get("transport_delay_ms") is not None]
    st = [p for p in part if p.get("t") == "status"]
    fix = [p for p in part if p.get("t") == "gps" and p.get("fix")]
    ecg = [p for p in part if p.get("t") == "ecg"]
    med = lambda xs: round(float(np.median(xs)), 1) if len(xs) else None
    return {
        "seconds": round(span, 1), "imu_hz": round(n["imu"] / span, 1), "ecg_hz": round(50 * n["ecg"] / span, 1),
        "delay_ms_p50": med(delay), "delay_ms_p95": round(float(np.percentile(delay, 95)), 1) if delay else None,
        "satellites": med([p["sat"] for p in fix if p.get("sat") is not None]), "hdop": med([p["hdop"] for p in fix if p.get("hdop") is not None]),
        "fix_share": round(len(fix) / n["gps"], 2) if n["gps"] else None,
        "electrodes_on": round(1 - sum(bool(p.get("lead_off")) for p in ecg) / len(ecg), 2) if ecg else None,
        "rssi_dbm": med([p["rssi_dbm"] for p in st if p.get("rssi_dbm") is not None]),
        "motion_sensor": bool(st and st[-1].get("mpu6050")) if st else None,
        "dropped": (st[-1].get("dropped_samples", 0) - st[0].get("dropped_samples", 0)) if len(st) > 1 else None,
        "battery_v": st[-1].get("battery_v") if st else None,
    }


# ------------------------------------------------------------------ the tests
def _metres(rows):
    ll = np.array([(p["lat"], p["lon"]) for p in rows], float)
    k = math.cos(math.radians(float(ll[0, 0])))
    return np.column_stack([(ll[:, 1] - ll[0, 1]) * M_PER_DEG * k, (ll[:, 0] - ll[0, 0]) * M_PER_DEG])


def gps_still(rows, t0, t1, ref) -> dict:
    g = [p for p in rows if p.get("t") == "gps" and (p.get("host_unix_ns") or p["source_unix_ns"]) / 1e9 >= t0]
    fix, last = [], None
    for p in g:
        here = (p.get("lat"), p.get("lon"), p.get("speed_mps"))
        if p.get("fix") and p.get("lat") is not None and here != last:      # older firmware sends each position twice
            fix.append(p)
            last = here
    if not fix:
        return {"ok": False, "why": "no GPS fix in this time"}
    xy = _metres(fix)
    r = np.linalg.norm(xy - np.median(xy, axis=0), axis=1)
    return {"ok": True, "first_fix_s": round((fix[0].get("host_unix_ns") or fix[0]["source_unix_ns"]) / 1e9 - t0, 1), "fixes": len(fix),
            "scatter_50_m": round(float(np.percentile(r, 50)), 2), "scatter_95_m": round(float(np.percentile(r, 95)), 2)}


def pitch_corners(ground: dict, ref) -> dict:
    if not ground or not ground.get("corners"):
        return {"ok": False, "why": "the pitch has not been marked"}
    p = _metres(ground["corners"])
    side = lambda a, b: float(np.linalg.norm(p[a] - p[b]))
    out = {"ok": True, "length_gps_m": round((side(0, 1) + side(3, 2)) / 2, 1), "width_gps_m": round((side(1, 2) + side(0, 3)) / 2, 1),
           "corner_error_m": ground.get("error_m"), "worst_corner_m": ground.get("worst_m"), "length_set_m": ground.get("length"), "width_set_m": ground.get("width")}
    for k in ("length", "width"):
        if ref.get(f"{k}_m"):
            out[f"{k}_error_m"] = round(out[f"{k}_gps_m"] - float(ref[f"{k}_m"]), 2)
    return out


def run_30m(played, t0, t1, ref) -> dict:
    s = played["speed"]
    if len(s) < 4:
        return {"ok": False, "why": "no GPS speed in this run"}
    a = np.array([(t, v) for t, v, *_ in s])
    if a[-1, 0] - a[0, 0] < 0.6 * (t1 - t0):
        return {"ok": False, "why": "GPS was not steady in this run"}
    secs = float(ref.get("seconds") or (t1 - t0))
    metres = float(ref.get("metres") or 30.0)
    walked = float(np.sum(0.5 * (a[1:, 1] + a[:-1, 1]) * np.diff(a[:, 0])))
    v_ref, v_gps = 3.6 * metres / secs, 3.6 * walked / float(a[-1, 0] - a[0, 0])
    return {"ok": True, "reference_kmh": round(v_ref, 2), "vest_kmh": round(v_gps, 2), "error_kmh": round(v_gps - v_ref, 2),
            "vest_distance_m": round(walked, 1), "peak_kmh": round(3.6 * float(a[:, 1].max()), 1), "seconds": round(secs, 2)}


def heart(played, t0, t1, ref) -> dict:
    hr = played["hr"]
    got = [(t, b) for t, b, _ in hr if b is not None]
    out = {"ok": bool(hr), "coverage": round(len(got) / len(hr), 3) if hr else None}
    if got:
        out.update({"median_bpm": round(float(np.median([b for _, b in got])), 1), "highest_bpm": round(max(b for _, b in got))})
    why: Dict[str, int] = {}
    for _, b, r in hr:
        if b is None and r:
            why[r] = why.get(r, 0) + 1
    if why:
        out["missing_because"] = {k: round(v / len(hr), 2) for k, v in sorted(why.items(), key=lambda kv: -kv[1])[:3]}
    pairs = []
    for m in ref.get("strap") or []:
        near = [b for t, b in got if abs(t - float(m["t"])) <= 3.0]
        if near:
            pairs.append((float(m["bpm"]), float(np.median(near))))
    if pairs:
        d = np.array([v - s for s, v in pairs])
        out.update({"compared": len(pairs), "bias_bpm": round(float(d.mean()), 1), "mae_bpm": round(float(np.abs(d).mean()), 1),
                    "worst_bpm": round(float(np.abs(d).max()), 1), "pairs": [[round(s), round(v, 1)] for s, v in pairs]})
    out["strap_readings"] = len(ref.get("strap") or [])
    return out


def taps(played, t0, t1, ref) -> dict:
    imu = np.array(played["imu"], float).reshape(-1, 4)
    if len(imu) < 50:
        return {"ok": False, "why": "no motion readings"}
    mag = np.linalg.norm(imu[:, 1:], axis=1)
    jump = np.abs(mag - np.convolve(mag, np.ones(25) / 25, mode="same"))
    peaks: List[float] = []
    k = 0
    while k < len(jump):
        if jump[k] >= TAP_G - 1.0:
            end = np.searchsorted(imu[:, 0], imu[k, 0] + TAP_GAP_S)
            best = k + int(np.argmax(jump[k:end]))
            peaks.append(float(imu[best, 0]))
            k = int(end)
        else:
            k += 1
    out = {"ok": bool(peaks), "found": len(peaks), "times_s": [round(p - t0, 2) for p in peaks]}
    video = [float(x) for x in ref.get("video_s") or []]
    if len(video) >= 3 and len(peaks) >= 3:
        # both lists count the same taps: slide one along the other and keep the tightest fit
        best = None
        for shift in range(-3, 4):
            a = peaks[max(0, shift):]
            b = video[max(0, -shift):]
            n = min(len(a), len(b))
            if n >= 3:
                d = np.array(a[:n]) - np.array(b[:n])
                spread = float(np.median(np.abs(d - np.median(d))))
                if best is None or spread < best[0]:
                    best = (spread, d - np.median(d), n)
        if best:
            out.update({"compared": best[2], "offset_median_ms": round(1000 * float(np.median(np.abs(best[1])))),
                        "offset_95_ms": round(1000 * float(np.percentile(np.abs(best[1]), 95)))})
    return out


def jumps(played, t0, t1, ref) -> dict:
    got = [round(100 * h) for h in played["jumps"]]
    out = {"ok": bool(got), "found": len(got), "vest_cm": got}
    tape = [float(x) for x in ref.get("tape_cm") or []]
    if tape and len(tape) == len(got):
        d = np.array(got) - np.array(tape)
        out.update({"bias_cm": round(float(d.mean()), 1), "mae_cm": round(float(np.abs(d).mean()), 1)})
    elif tape:
        out["why"] = f"{len(tape)} heights were written and {len(got)} jumps were found"
    return out


def battery(rows, t0, t1, ref) -> dict:
    st = [p for p in rows if p.get("t") == "status"]
    if not st:
        return {"ok": False, "why": "no status readings"}
    at = lambda p: (p.get("host_unix_ns") or p["source_unix_ns"]) / 1e9
    volts = [(at(p), p["battery_v"]) for p in st if p.get("battery_v")]
    return {"ok": True, "hours": round((at(st[-1]) - at(st[0])) / 3600, 2), "volts_from": volts[0][1] if volts else None, "volts_to": volts[-1][1] if volts else None}


def evaluate(test: str, t0: float, t1: float, ref: dict, logs: List[Path], calibration: Optional[Path] = None, ground: Optional[dict] = None) -> dict:
    rows = packets(logs, t0 - LEAD_S, t1)
    out: dict
    if test == "PITCH":
        out = pitch_corners(ground or {}, ref)
    elif test in ("COACH", "WEARER"):
        out = {"ok": ref.get("done") is not None, **{k: ref[k] for k in ("done", "seconds") if ref.get(k) is not None}}
    elif not rows:
        return {"ok": False, "why": "the vest sent nothing in this time"}
    elif test == "GPS":
        out = gps_still(rows, t0, t1, ref)
        sp = [v for _, v, *_ in replay(rows, t0, t1, calibration)["speed"]]
        if sp and out["ok"]:
            out["false_speed_kmh"] = round(3.6 * float(np.median(sp)), 2)
    elif test == "BATTERY":
        out = battery(rows, t0, t1, ref)
    else:
        out = {"RUN": run_30m, "HEART": heart, "TAPS": taps, "JUMP": jumps}[test](replay(rows, t0, t1, calibration), t0, t1, ref)
    out["health"] = health(rows, t0, t1) if rows else None
    return out


# ------------------------------------------------------------------ the summary
def _line(k, v):
    return f"    {k.replace('_', ' ')}: {v}"


def text_report(day: dict) -> str:
    """Plain text for the report, one block for each test."""
    info = day.get("info") or {}
    out = ["FIELD TEST RESULTS", f"date: {day.get('day')}"]
    out += [f"{k}: {info[k]}" for k in ("place", "player", "camera", "weather", "notes") if info.get(k)]
    for test, meta in TESTS.items():
        rows = [e for e in day.get("entries", []) if e["test"] == test and e.get("t1")]
        if not rows:
            continue
        out += ["", f"{test}  {meta['title']}  ({len(rows)} {'try' if len(rows) == 1 else 'tries'})"]
        for n, e in enumerate(rows, 1):
            r = e.get("result") or {}
            out.append(f"  {n}. {e.get('label') or 'no label'}, {e['t1'] - e['t0']:.0f} s" + ("" if r.get("ok") else f"  [no result: {r.get('why', 'not worked out')}]"))
            out += [_line(k, v) for k, v in r.items() if k not in ("ok", "why", "health")]
            if e.get("note"):
                out.append(_line("note", e["note"]))
            h = r.get("health")
            if h:
                out.append("    signals: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in h.items() if v is not None))
        if test == "RUN":
            for kind in dict.fromkeys(e.get("label") for e in rows):
                d = [e["result"]["error_kmh"] for e in rows if e.get("label") == kind and (e.get("result") or {}).get("ok")]
                if d:
                    out.append(f"  {kind}: mean error {np.mean(d):+.2f} km/h, mean size {np.mean(np.abs(d)):.2f} km/h, {len(d)} runs")
    return "\n".join(out) + "\n"
