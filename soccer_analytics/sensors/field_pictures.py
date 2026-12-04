"""Pictures of the tests with a player, drawn from what was recorded.

    PYTHONPATH=.:backend/src python -m soccer_analytics.sensors.field_pictures 2026-12-04

Each picture is drawn only when its test was done; nothing is filled in. They are
written to data/field_tests/<day>/pictures together with results.json. Positions
are metres from a point on the ground, so no picture gives away where it was taken.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from . import field_test as ft
from .ecg import clean_intervals, detect_r_peaks, display_filter, remove_glitches, rhythm

GREEN, RED, GOLD, BLUE, GREY = "#0f6b4c", "#c8452b", "#d9a520", "#1f56a8", "#8a958f"
STYLE = {"font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"], "font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
         "axes.grid": True, "grid.color": "#e6eae8", "axes.axisbelow": True, "axes.edgecolor": "#55635c", "legend.frameon": False}
PACE = {"Walk": GREEN, "Jog": BLUE, "Run": GOLD, "Sprint": RED}
GPS_ERROR = 0.1                      # m/s, data sheet of the receiver; the same weighting as on the Live page


def _time(p) -> float:
    return (p.get("host_unix_ns") or p["source_unix_ns"]) / 1e9


def _save(fig, out: Path, name: str) -> Path:
    fig.tight_layout()
    f = out / name
    fig.savefig(f, dpi=220, facecolor="white")
    plt.close(fig)
    return f


# one function for each picture; None when there is nothing to draw
def gps_scatter(entries, logs, out) -> Optional[Path]:
    e = next((e for e in reversed(entries) if e["test"] == "GPS" and (e.get("result") or {}).get("ok")), None)
    if not e:
        return None
    fix, last = [], None
    for p in ft.packets(logs, e["t0"], e["t1"]):
        here = (p.get("lat"), p.get("lon"), p.get("speed_mps"))
        if p.get("t") == "gps" and p.get("fix") and p.get("lat") is not None and here != last:
            fix.append(p)
            last = here
    if len(fix) < 10:
        return None
    xy = ft._metres(fix)
    xy = xy - np.median(xy, axis=0)
    r50, r95 = e["result"]["scatter_50_m"], e["result"]["scatter_95_m"]
    fig, ax = plt.subplots(figsize=(5.2, 5.0))
    ax.plot(*xy.T, ".", ms=4, color=GREEN, alpha=0.35)
    for r, c, l in ((r50, BLUE, f"half of the fixes, {r50:.1f} m"), (r95, RED, f"95 in 100, {r95:.1f} m")):
        ax.add_patch(plt.Circle((0, 0), r, fill=False, color=c, lw=1.8, label=l))
    lim = max(r95 * 1.4, 2.0)
    ax.set(xlim=(-lim, lim), ylim=(-lim, lim), xlabel="East (m)", ylabel="North (m)", aspect="equal", title=f"{e.get('label') or 'Vest lying still'}, {len(fix)} fixes")
    ax.legend(loc="upper right", fontsize=9)
    return _save(fig, out, "gps_still.png")


def runs(entries, logs, out) -> Optional[Path]:
    rows = [e for e in entries if e["test"] == "RUN" and (e.get("result") or {}).get("ok") and (e.get("ref") or {}).get("seconds")]
    if len(rows) < 2:
        return None
    ref, got = (np.array([e["result"][k] for e in rows]) for k in ("reference_kmh", "vest_kmh"))
    fig, ax = plt.subplots(figsize=(5.4, 4.6))
    hi = float(max(ref.max(), got.max())) * 1.12
    ax.plot([0, hi], [0, hi], color=GREY, lw=1.2, label="equal")
    for lab in dict.fromkeys(e.get("label") or "Run" for e in rows):
        m = np.array([(e.get("label") or "Run") == lab for e in rows])
        ax.plot(ref[m], got[m], "o", ms=8, color=PACE.get(lab, GREEN), mec="white", label=lab)
    ax.set(xlim=(0, hi), ylim=(0, hi), xlabel="Stopwatch over 30 m (km/h)", ylabel="Vest (km/h)", aspect="equal",
           title=f"{len(rows)} runs, mean error {np.abs(got - ref).mean():.1f} km/h")
    ax.legend(loc="upper left")
    return _save(fig, out, "runs.png")


def _best_ecg(blocks, seconds=12.0):
    """The clearest stretch of the recording: no electrode off, no gap, the steadiest rhythm."""
    best = None
    t = np.array([b[0] for b in blocks])
    for s in np.arange(t[0], max(t[0] + 1e-6, t[-1] - seconds), 3.0):
        part = [b for b in blocks if s <= b[0] < s + seconds]
        n, fs = sum(len(b[2]) for b in part), part[0][1] if part else 250.0
        if not part or any(b[3] for b in part) or n < 0.97 * fs * seconds:
            continue
        v, bad = remove_glitches(np.concatenate([b[2] for b in part]))
        pk = detect_r_peaks(v, fs)
        if len(pk) < 6:
            continue
        score = rhythm(v, fs) * clean_intervals(np.diff(pk) / fs).mean() * (1 - bad)
        if best is None or score > best[0]:
            best = (score, v, pk, fs)
    return best


def heart(entries, logs, out, calibration=None) -> Optional[Path]:
    rows = [e for e in entries if e["test"] == "HEART" and e.get("t1")]
    if not rows:
        return None
    blocks: List[tuple] = []
    trace: List[tuple] = []
    strap: List[tuple] = []
    for e in rows:
        got = ft.packets(logs, e["t0"] - ft.LEAD_S, e["t1"])
        blocks += [(_time(p), float(p.get("fs") or 250), np.asarray(p["v"], float), bool(p.get("lead_off"))) for p in got if p.get("t") == "ecg" and p.get("v") and _time(p) >= e["t0"]]
        if got:
            trace += [(t, b) for t, b, _ in ft.replay(got, e["t0"], e["t1"], calibration)["hr"]]
            trace.append((e["t1"], None))
        strap += [(float(m["t"]), float(m["bpm"])) for m in (e.get("ref") or {}).get("strap") or []]
    best = _best_ecg(sorted(blocks, key=lambda b: b[0])) if blocks else None
    if best is None and not any(b for _, b in trace):
        return None
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.2, 5.6), gridspec_kw={"height_ratios": [1, 1.25]})
    if best:
        _, v, pk, fs = best
        x = np.arange(len(v)) / fs
        y = display_filter(v, fs)
        a.plot(x, y, color=GREEN, lw=0.9)
        a.plot(x[pk], y[pk], "v", color=RED, ms=6, label=f"{len(pk)} beats found")
        a.legend(loc="lower right", bbox_to_anchor=(1, 1), fontsize=9)
        a.set_xlim(0, x[-1])
        a.margins(y=0.12)
    else:
        a.text(0.5, 0.5, "no clear stretch of ECG", transform=a.transAxes, ha="center", color=GREY)
    a.set(ylabel="ECG (ADC units)", xlabel="Time (s)")
    t0 = min([t for t, _ in trace] + [t for t, _ in strap])
    tt = np.array([(t - t0) / 60 for t, _ in trace])
    yy = np.array([np.nan if h is None else h for _, h in trace], float)
    b.plot(tt, yy, color=GREEN, lw=1.6, label="Vest")
    for e in rows:
        if e.get("label"):
            b.axvspan((e["t0"] - t0) / 60, (e["t1"] - t0) / 60, color="#eef3f0", zorder=0)
            b.text((e["t0"] + e["t1"] - 2 * t0) / 120, 1.02, e["label"], transform=b.get_xaxis_transform(), ha="center", fontsize=9, color="#55635c")
    title = None
    if strap:
        b.plot([(t - t0) / 60 for t, _ in strap], [h for _, h in strap], "o", color=RED, ms=5, label="Chest strap")
        d = [np.nanmedian(near) - h for t, h in strap if len(near := yy[np.abs(tt * 60 + t0 - t) <= 3.0]) and np.isfinite(near).any()]
        if d:
            title = f"Mean difference {np.mean(np.abs(d)):.1f} bpm over {len(d)} readings"
    b.set(xlabel="Time (min)", ylabel="Heart rate (bpm)")
    seen = np.r_[yy[np.isfinite(yy)], [h for _, h in strap]]
    lo, hi = (float(seen.min()), float(seen.max())) if len(seen) else (60.0, 120.0)
    b.set_ylim(min(lo, (lo + hi) / 2 - 20) - 12, max(hi, (lo + hi) / 2 + 20) + 4)
    if title:
        b.text(0.01, 0.04, title, transform=b.transAxes, fontsize=10, fontweight="bold")
    b.legend(loc="lower right", fontsize=9, ncols=2)
    return _save(fig, out, "heart.png")


def taps(entries, logs, out, calibration=None) -> Optional[Path]:
    e = next((e for e in reversed(entries) if e["test"] == "TAPS" and (e.get("result") or {}).get("ok")), None)
    if not e:
        return None
    imu = np.array(ft.replay(ft.packets(logs, e["t0"] - ft.LEAD_S, e["t1"]), e["t0"], e["t1"], calibration)["imu"], float).reshape(-1, 4)
    if not len(imu):
        return None
    r, t = e["result"], imu[:, 0] - e["t0"]
    fig, ax = plt.subplots(figsize=(7.2, 2.9))
    ax.plot(t, np.linalg.norm(imu[:, 1:], axis=1), color=GREEN, lw=0.9, label="Vest acceleration")
    for k, x in enumerate(r["times_s"]):
        ax.axvline(x, color=RED, lw=0.8, alpha=0.6, label="Tap found" if k == 0 else None)
    ttl = f"{r['found']} taps found"
    if r.get("offset_95_ms") is not None:
        ttl += f", clock difference to the video {r['offset_median_ms']} ms (95 in 100: {r['offset_95_ms']} ms)"
    ax.set(xlabel="Time (s)", ylabel="g", title=ttl)
    ax.legend(loc="upper right", fontsize=9)
    return _save(fig, out, "taps.png")


def jumps(entries, logs, out) -> Optional[Path]:
    e = next((e for e in reversed(entries) if e["test"] == "JUMP" and (e.get("result") or {}).get("ok")), None)
    if not e:
        return None
    got, tape = e["result"]["vest_cm"], [float(x) for x in (e.get("ref") or {}).get("tape_cm") or []]
    x = np.arange(len(got))
    fig, ax = plt.subplots(figsize=(6.4, 3.4))
    two = len(tape) == len(got)
    ax.bar(x - (0.2 if two else 0), got, 0.38 if two else 0.6, color=GREEN, label="Vest")
    if two:
        ax.bar(x + 0.2, tape, 0.38, color=GOLD, label="Wall tape")
    ax.set(xlabel="Jump", ylabel="Height (cm)", xticks=x, xticklabels=x + 1, title=f"Mean difference {e['result']['mae_cm']} cm" if two else "Jump height from flight time")
    ax.legend(loc="upper right", ncols=2)
    return _save(fig, out, "jumps.png")


def _sessions(root: Path, t0: float, t1: float) -> List[dict]:
    out = []
    for f in sorted((root / "data" / "sessions").glob("*.json")):
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if t0 <= float(r.get("started_unix") or 0) <= t1:
            out.append(r)
    return out


def session(root: Path, t0, t1, ground, out) -> Optional[Path]:
    """Path, heart rate and speed of the longest session of the day."""
    rows = [r for r in _sessions(root, t0, t1) if r.get("timeline")]
    if not rows:
        return None
    r = max(rows, key=lambda r: (r.get("totals") or {}).get("duration_s") or 0)
    tr, tl, tot = r.get("trail") or [], r["timeline"], r["totals"]
    fig = plt.figure(figsize=(7.6, 5.6))
    g = fig.add_gridspec(2, 2, width_ratios=[1.15, 1])
    ax = fig.add_subplot(g[:, 0])
    if tr:
        if ground and ground.get("corners"):
            from .ground import to_pitch
            xy = np.array([to_pitch(ground, p[1], p[2]) for p in tr])
            L, W = ground["length"], ground["width"]
            ax.add_patch(plt.Rectangle((0, 0), L, W, fill=False, color="#55635c", lw=1.4))
            ax.plot([L / 2, L / 2], [0, W], color="#55635c", lw=1)
            ax.set(xlim=(-5, L + 5), ylim=(W + 5, -5), xlabel="Pitch length (m)", ylabel="Pitch width (m)")
        else:
            xy = ft._metres([{"lat": p[1], "lon": p[2]} for p in tr])
            xy -= np.median(xy, axis=0)
            ax.set(xlabel="East (m)", ylabel="North (m)")
        sp = 3.6 * np.array([p[3] for p in tr], float)
        s = ax.scatter(*xy.T, c=sp, s=7, cmap="viridis")
        fig.colorbar(s, ax=ax, orientation="horizontal", pad=0.13, label="Speed (km/h)")
        ax.set_aspect("equal")
    ax.set_title("Path")
    m = np.arange(len(tl)) * 0.5 + 0.25                # half-minute steps
    h = fig.add_subplot(g[0, 1])
    h.plot(m, [np.nan if b.get("hr") is None else b["hr"] for b in tl], color=RED, lw=1.8)
    h.set(ylabel="Heart rate (bpm)", title=f"{(tot.get('duration_s') or 0) / 60:.0f} min, {(tot.get('distance_m') or 0) / 1000:.2f} km")
    v = fig.add_subplot(g[1, 1], sharex=h)
    v.bar(m, [b.get("top") or 0 for b in tl], width=0.42, color=GREEN)
    v.set(xlabel="Time (min)", ylabel="Top speed (km/h)")
    return _save(fig, out, "session.png")


def joined(root: Path, t0, t1, out, seconds=90.0) -> Optional[dict]:
    """Camera, GPS and joined speed over the liveliest stretch in which the vest was linked."""
    cam = []
    for f in sorted((root / "data" / "live_sessions").glob("*/camera_*_speeds.csv")):
        with f.open() as fh:
            cam += [(float(r["unix"]), float(r["speed_mps"]), float(r["speed_error_mps"] or 0.6)) for r in csv.DictReader(fh)
                    if r["vest"] and r["speed_mps"] and t0 <= float(r["unix"]) <= t1]
    if len(cam) < 60:
        return None
    cam.sort()
    c = np.array(cam)
    # the liveliest unbroken stretch
    best, gaps = None, np.flatnonzero(np.diff(c[:, 0]) > 4.0)
    for a, b in zip(np.r_[0, gaps + 1], np.r_[gaps + 1, len(c)]):
        for s in np.arange(c[a, 0], max(c[a, 0] + 1e-6, c[b - 1, 0] - 30), 10.0):
            m = slice(*np.searchsorted(c[:, 0], [s, min(s + seconds, c[b - 1, 0])]))
            if c[m].shape[0] > 30 and (best is None or c[m, 1].std() > best[0]):
                best = (c[m, 1].std(), m)
    if best is None:
        return None
    c = c[best[1]]
    logs = sorted((root / "data" / "live_sessions").glob("*/wearable_raw.ndjson"))
    s0, s1 = c[0, 0], c[-1, 0]
    rows = ft.packets(logs, s0 - ft.LEAD_S, s1 + 3)
    g = np.array([(t, v) for t, v, *_ in ft.replay(rows, s0 - 5, s1 + 3)["speed"]], float).reshape(-1, 2) if rows else np.zeros((0, 2))
    if len(g) < 20:
        return None
    hdop = [p["hdop"] for p in rows if p.get("t") == "gps" and p.get("fix") and p.get("hdop")]
    grid = np.arange(s0, s1, 0.2)
    cs, ce, gs = np.interp(grid, c[:, 0], c[:, 1]), np.maximum(0.3 / 3.6, np.interp(grid, c[:, 0], c[:, 2])), np.interp(grid, g[:, 0], g[:, 1])
    # what is left of the delay between the two, at most 1.5 s
    lags = np.arange(-7, 8)
    score = [np.corrcoef(cs[8:-8], np.roll(gs, k)[8:-8])[0, 1] for k in lags]
    lag = int(lags[int(np.nanargmax(score))])
    gs = np.roll(gs, lag)
    wc, wg = 1 / ce ** 2, 1 / (GPS_ERROR * max(1.0, float(np.median(hdop)) if hdop else 1.0)) ** 2
    both = (cs * wc + gs * wg) / (wc + wg)
    ok = slice(abs(lag), len(grid) - abs(lag) or None)
    rmse = 3.6 * float(np.sqrt(np.mean((cs[ok] - gs[ok]) ** 2)))
    x = grid[ok] - grid[ok][0]
    fig, ax = plt.subplots(figsize=(7.4, 3.4))
    ax.plot(x, 3.6 * cs[ok], color=BLUE, lw=1.2, label="Camera")
    ax.plot(x, 3.6 * gs[ok], color=GOLD, lw=1.2, label="Vest GPS")
    ax.plot(x, 3.6 * both[ok], color=GREEN, lw=2.2, label="Joined")
    ax.set(xlabel="Time (s)", ylabel="Speed (km/h)", title=f"Camera against GPS: RMSE {rmse:.1f} km/h", ylim=(0, 1.28 * 3.6 * float(max(cs[ok].max(), gs[ok].max()))))
    ax.legend(loc="upper right", ncols=3)
    return {"file": _save(fig, out, "joined_speed.png"), "rmse_kmh": round(rmse, 2), "lag_s": round(0.2 * lag, 1), "seconds": round(float(x[-1]), 0)}


def summary(day: dict) -> Dict[str, dict]:
    """The numbers the report asks for, one entry for each trial that was done."""
    by = lambda t: [e for e in day.get("entries", []) if e["test"] == t and e.get("t1")]
    good = lambda t: [e["result"] for e in by(t) if (e.get("result") or {}).get("ok")]
    out: Dict[str, dict] = {}
    if r := good("GPS"):
        out["FT-1"] = {k: r[-1].get(k) for k in ("first_fix_s", "scatter_50_m", "scatter_95_m", "false_speed_kmh") if r[-1].get(k) is not None}
    if r := good("PITCH"):
        out["FT-2"] = {k: r[-1].get(k) for k in ("corner_error_m", "worst_corner_m", "length_error_m", "width_error_m") if r[-1].get(k) is not None}
    if r := [e["result"] for e in by("RUN") if (e.get("result") or {}).get("ok") and (e.get("ref") or {}).get("seconds")]:
        d = np.array([x["error_kmh"] for x in r])
        out["FT-3"] = {"runs": len(d), "mean_error_kmh": round(float(d.mean()), 2), "mae_kmh": round(float(np.abs(d).mean()), 2)}
        for lab in dict.fromkeys(e.get("label") for e in by("RUN")):
            k = [e["result"]["error_kmh"] for e in by("RUN") if e.get("label") == lab and (e.get("result") or {}).get("ok") and (e.get("ref") or {}).get("seconds")]
            if k:
                out["FT-3"][f"mae_{str(lab).lower()}_kmh"] = round(float(np.abs(k).mean()), 2)
    if r := good("HEART"):
        pairs = [p for x in r for p in x.get("pairs", [])]
        secs = [(e["t1"] - e["t0"], e["result"].get("coverage") or 0) for e in by("HEART") if (e.get("result") or {}).get("ok")]
        out["FT-4"] = {"valid_share": round(sum(a * b for a, b in secs) / max(1e-6, sum(a for a, _ in secs)), 3)}
        rest = [e["result"]["median_bpm"] for e in by("HEART") if str(e.get("label")).lower() == "rest" and (e.get("result") or {}).get("median_bpm")]
        if rest:
            out["FT-4"]["rest_bpm"] = rest[-1]
        if top := [x["highest_bpm"] for x in r if x.get("highest_bpm")]:
            out["FT-4"]["highest_bpm"] = max(top)
        if pairs:
            d = np.array([v - s for s, v in pairs])
            out["FT-4"].update({"readings": len(d), "mae_bpm": round(float(np.abs(d).mean()), 1), "bias_bpm": round(float(d.mean()), 1)})
    if r := good("TAPS"):
        out["FT-5"] = {k: r[-1].get(k) for k in ("found", "offset_median_ms", "offset_95_ms") if r[-1].get(k) is not None}
    if w := by("WEARER"):
        done = [e for e in w if (e.get("ref") or {}).get("done") is not None]
        if done:
            right = [e for e in done if e["ref"]["done"]]
            out["FT-6"] = {"tries": len(done), "right": len(right)}
            if right:
                out["FT-6"]["median_s"] = round(float(np.median([e["ref"].get("seconds") or e["t1"] - e["t0"] for e in right])), 0)
    if r := good("JUMP"):
        out["FT-7"] = {k: r[-1].get(k) for k in ("found", "mae_cm", "bias_cm") if r[-1].get(k) is not None}
        if r[-1].get("vest_cm"):
            out["FT-7"].update({"low_cm": min(r[-1]["vest_cm"]), "high_cm": max(r[-1]["vest_cm"])})
    if c := [e for e in by("COACH") if (e.get("ref") or {}).get("done") is not None]:
        out["FT-8"] = {"tasks": len(c), "done": sum(bool(e["ref"]["done"]) for e in c), "median_s": round(float(np.median([e["ref"].get("seconds") or e["t1"] - e["t0"] for e in c])), 0)}
    if r := good("BATTERY"):
        out["battery"] = {k: r[-1].get(k) for k in ("hours", "volts_from", "volts_to") if r[-1].get(k) is not None}
    return out


def make(root: Path, day: str) -> dict:
    """Draw everything that can be drawn for one day."""
    rec = json.loads((root / "data" / "field_tests" / f"{day}.json").read_text())
    out = root / "data" / "field_tests" / day / "pictures"
    out.mkdir(parents=True, exist_ok=True)
    logs = sorted((root / "data" / "live_sessions").glob("*/wearable_raw.ndjson"))
    cal = root / "data" / "live" / "imu_calibration_vest1.json"
    try:
        ground = json.loads((root / "data" / "live" / "ground.json").read_text())
    except (OSError, ValueError):
        ground = {}
    from datetime import datetime
    t0 = datetime.fromisoformat(day).timestamp()
    t1 = t0 + 86400
    ents = rec.get("entries", [])
    done, skipped = [], []
    res = summary(rec)
    jobs = {"gps_still.png": ("GPS while standing still", lambda: gps_scatter(ents, logs, out)), "runs.png": ("Speed against the stopwatch", lambda: runs(ents, logs, out)),
            "heart.png": ("ECG and heart rate", lambda: heart(ents, logs, out, cal)), "taps.png": ("Clock of vest and video", lambda: taps(ents, logs, out, cal)),
            "jumps.png": ("Jump height", lambda: jumps(ents, logs, out)), "session.png": ("Training session", lambda: session(root, t0, t1, ground, out)),
            "joined_speed.png": ("Camera, GPS and joined speed", lambda: joined(root, t0, t1, out))}
    with plt.rc_context(STYLE):
        for name, (title, fn) in jobs.items():
            try:
                got = fn()
            except Exception as exc:        # one unreadable recording must not stop the rest
                skipped.append({"file": name, "title": title, "why": str(exc)[:160]})
                continue
            if isinstance(got, dict):
                res["joined"] = {k: v for k, v in got.items() if k != "file"}
            (done if got else skipped).append({"file": name, "title": title} if got else {"file": name, "title": title, "why": "not recorded yet"})
    for mkv in sorted((root / "data" / "live_sessions").glob("*/camera_*.mkv")):
        if t0 <= mkv.stat().st_mtime <= t1 + 86400:
            try:
                from ..live_record import to_mp4
                to_mp4(mkv)
            except Exception as exc:
                skipped.append({"file": mkv.name, "title": "Camera video", "why": str(exc)[:160]})
    (out / "results.json").write_text(json.dumps({"day": day, "info": rec.get("info"), "trials": res}, indent=1))
    return {"folder": str(out), "pictures": done, "missing": skipped, "trials": res}


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    root = Path(__file__).resolve().parents[2]
    r = make(root, argv[0])
    for p in r["pictures"]:
        print("made   ", p["file"], " ", p["title"])
    for p in r["missing"]:
        print("missing", p["file"], " ", p["why"])
    print(r["folder"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
