"""Heart rate and heart-rate variability from the AD8232 chest ECG.

A chest ECG measures the heart's electrical activity directly, so its beat
times stay usable while running, unlike an optical pulse, whose signal is
swamped by step impacts. Chest-strap ECG is the usual reference that optical
sensors are validated against.

Detection follows Pan & Tompkins (1985), "A real-time QRS detection
algorithm", IEEE TBME 32(3): band-pass 5 to 15 Hz to keep the QRS energy,
derivative, squaring, a 150 ms moving-window integral, then peak picking with
a 250 ms refractory period and an adaptive threshold. Each detection is moved
to the largest deflection of the 0.5 to 40 Hz signal nearby, so beat times are
not delayed by the integrator.

Intervals are cleaned the way HRV software does it: an interval outside 0.27
to 2.0 s (220 to 30 bpm) or more than 30 % away from the median of its
neighbours is an artefact (a missed or extra beat) and is dropped, not
interpolated. RMSSD, the short-term vagal HRV index, is reported only for
still windows of at least 30 s with few artefacts (Task Force of the ESC and
NASPE 1996; Shaffer & Ginsberg 2017).
"""

from __future__ import annotations

from collections import deque
from typing import Optional

import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt


def detect_r_peaks(x: np.ndarray, fs: float) -> np.ndarray:
    """Sample indices of R peaks in a raw ECG segment."""
    x = np.asarray(x, float)
    if len(x) < fs * 2:
        return np.zeros(0, int)
    qrs = sosfiltfilt(butter(2, [5, 15], "bandpass", fs=fs, output="sos"), x)
    wide = sosfiltfilt(butter(2, [0.5, 40], "bandpass", fs=fs, output="sos"), x)
    d = np.gradient(qrs)
    w = max(1, int(0.15 * fs))
    mwi = np.convolve(d * d, np.ones(w) / w, mode="same")
    # adaptive threshold: a fraction of the robust peak level in 2 s blocks
    level = np.zeros_like(mwi)
    blk = int(2 * fs)
    for k in range(0, len(mwi), blk):
        seg = mwi[max(0, k - blk):k + 2 * blk]
        level[k:k + blk] = np.percentile(seg, 98)
    cand, _ = find_peaks(mwi, height=0.3 * level, distance=int(0.25 * fs))
    # the integrator lags the R wave by about half its window: search back
    out = []
    half = int(0.12 * fs)
    sign = 1.0 if np.percentile(wide, 99.5) >= -np.percentile(wide, 0.5) else -1.0
    for c in cand:
        lo, hi = max(0, c - 2 * half), min(len(wide), c + half // 2)
        if hi > lo:
            out.append(lo + int(np.argmax(sign * wide[lo:hi])))
    out = np.unique(np.asarray(out, int))
    keep = [out[0]] if len(out) else []
    for p in out[1:]:
        if p - keep[-1] >= int(0.25 * fs):
            keep.append(p)
    return np.asarray(keep, int)


def clean_intervals(rr: np.ndarray, window: int = 5) -> np.ndarray:
    """Boolean mask of plausible beat-to-beat intervals (seconds)."""
    rr = np.asarray(rr, float)
    ok = (rr >= 0.27) & (rr <= 2.0)
    for i in range(len(rr)):
        lo, hi = max(0, i - window), min(len(rr), i + window + 1)
        ref = np.median(rr[lo:hi][ok[lo:hi]]) if ok[lo:hi].any() else np.nan
        if np.isfinite(ref) and abs(rr[i] - ref) > 0.3 * ref:
            ok[i] = False
    return ok


GLITCH_COUNTS = 120          # below the 44 ms closing by at least this much...
FLOOR_MARGIN = 400           # ...and this far below the signal's own floor (deep S waves at a gain of 1100 stay above it)
GLITCH_WIDTH = 11            # samples (44 ms at 250 Hz): narrower than a QRS complex
ADC_FULL_SCALE_V = 3.1      # ESP32-S3 12-bit ADC at 11 dB attenuation, approximately
MIN_REST_V = 1.2            # the AD8232 output rests at half its supply: about 1.65 V when healthy
MIN_RHYTHM = 0.25            # beat-to-beat regularity below this with leads on: no heartbeat on the line


def remove_glitches(v: np.ndarray) -> tuple:
    """Drop-outs on the ECG line, filled in by interpolation.

    A morphological closing (a running maximum then a running minimum over
    44 ms) traces the signal with every downward dip narrower than that filled
    in. Samples more than 120 counts below it fell too far, too fast, to be
    cardiac: the vest's ADC saw its input pulled towards 0 V for a few
    milliseconds (radio bursts sagging a weak ECG supply). A sample must also
    sit 400 counts under the lowest level of the filled-in signal: Q and S
    waves, however sharp at the board's gain of about 1100, stay above that. Returns the
    cleaned signal and the share of samples replaced."""
    from scipy.ndimage import grey_closing
    v = np.asarray(v, dtype=np.float64)
    if len(v) < GLITCH_WIDTH * 2:
        return v, 0.0
    out, replaced = v.copy(), np.zeros(len(v), bool)
    for _ in range(2):                    # dense drop-outs hide each other from a single pass
        closed = grey_closing(out, size=GLITCH_WIDTH)
        floor = np.percentile(closed, 1) - FLOOR_MARGIN       # the lowest the heart itself takes the line
        bad = (out < closed - GLITCH_COUNTS) & (out < floor)
        if not bad.any() or bad.all():
            break
        out[bad] = np.interp(np.flatnonzero(bad), np.flatnonzero(~bad), out[~bad])
        replaced |= bad
    return out, float(replaced.mean())


def rhythm(v: np.ndarray, fs: float) -> float:
    """How strongly the QRS-band energy repeats at a heart-rate lag (40 to 180
    bpm): the peak normalised autocorrelation, near 0 for noise or a dead line
    and typically 0.4 to 0.9 for a chest ECG, whatever its amplitude."""
    from scipy.signal import butter, sosfiltfilt
    if len(v) < fs * 4:
        return 0.0
    sos = butter(2, [5.0, 25.0], btype="band", fs=fs, output="sos")
    e = sosfiltfilt(sos, v - np.median(v)) ** 2
    e = np.convolve(e, np.ones(int(0.08 * fs)) / (0.08 * fs), "same")      # 80 ms energy envelope
    e = e - e.mean()
    if not np.any(e):
        return 0.0
    ac = np.correlate(e, e, "full")[len(e) - 1:]
    ac = ac / ac[0]
    lo, hi = int(fs * 60 / 180), min(int(fs * 60 / 40), len(ac) - 1)
    return float(ac[lo:hi].max()) if hi > lo else 0.0


MAINS_HZ = float(__import__("os").environ.get("CPG44_MAINS_HZ", "50"))   # 50 Hz in India and Europe


def display_filter(v: np.ndarray, fs: float) -> np.ndarray:
    """What a bedside monitor shows. Baseline wander is removed with the usual
    two-stage median (200 ms, then 600 ms), which has no start-up transient at
    the newest samples the way a 0.5 Hz high-pass has; then a 40 Hz low-pass
    and a notch at the mains frequency, run forwards and backwards so waves
    keep their shape and timing. Beat detection uses its own band."""
    from scipy.ndimage import median_filter
    from scipy.signal import butter, iirnotch, sosfiltfilt, filtfilt
    if len(v) < fs * 2:
        return v
    v = np.asarray(v, dtype=np.float64)
    base = median_filter(median_filter(v, size=int(0.2 * fs) | 1, mode="nearest"), size=int(0.6 * fs) | 1, mode="nearest")
    out = v - base
    pad = min(len(out) - 1, int(fs))
    out = sosfiltfilt(butter(2, 40.0, btype="low", fs=fs, output="sos"), out, padtype="odd", padlen=pad)
    if MAINS_HZ < fs / 2:
        b, a = iirnotch(MAINS_HZ, 30.0, fs)
        out = filtfilt(b, a, out, padtype="odd", padlen=pad)
    return out + float(np.median(v))


def rest_volts(v: np.ndarray) -> float:
    """Resting level of the ECG output in volts. The AD8232 holds it at half
    its own supply, so twice this is roughly the voltage the board receives."""
    return float(np.median(v)) / 4095.0 * ADC_FULL_SCALE_V


class ECGProcessor:
    """Rolling ECG buffer on the host clock with heart rate and RMSSD."""

    def __init__(self, seconds: float = 75.0):
        self.t: deque = deque(maxlen=int(seconds * 500))
        self.v: deque = deque(maxlen=int(seconds * 500))
        self.fs = 250.0
        self.lead_off_until = 0.0
        self.last_t = 0.0
        self.glitch_share = 0.0          # share of recent samples that were line drop-outs

    def add_block(self, t0: float, fs: float, values, lead_off: bool) -> None:
        self.fs = float(fs)
        n = len(values)
        ts = t0 + np.arange(n) / self.fs
        if ts[0] < self.last_t:                      # replayed or out-of-order block
            return
        self.t.extend(ts.tolist())
        self.v.extend(float(x) for x in values)
        self.last_t = float(ts[-1])
        if lead_off:
            self.lead_off_until = self.last_t + 2.0   # electrodes off: distrust the next 2 s too

    def estimate(self, now: Optional[float] = None, window_s: float = 10.0, still: bool = False) -> dict:
        if not self.t:
            return {"valid": False, "reason": "no_ecg"}
        now = self.last_t if now is None else now
        if now - self.last_t > 3.0:
            return {"valid": False, "reason": "ecg_stale"}
        if self.lead_off_until > now - window_s:
            return {"valid": False, "reason": "electrode_off"}
        t = np.asarray(self.t)
        v = np.asarray(self.v)
        m = t >= self.last_t - max(window_s, 60.0)
        t, v = t[m], v[m]
        v, glitches = remove_glitches(v)
        self.glitch_share = round(glitches, 3)
        if len(v) < self.fs * 4 or np.std(v) < 2.0:  # flat line: board unpowered or cable out
            return {"valid": False, "reason": "flat_signal", "glitches": self.glitch_share}
        recent_v = v[-int(self.fs * window_s):]
        if rhythm(recent_v, self.fs) < MIN_RHYTHM:
            rest = rest_volts(recent_v)
            if rest < MIN_REST_V:
                # No heartbeat and a resting level under ~1.2 V: the board gets
                # well under 3 V (seen: 1.72 V from a wrong supply resistor).
                return {"valid": False, "reason": "ecg_supply_low", "supply_v_est": round(2 * rest, 2),
                        "glitches": self.glitch_share}
            # Electrodes read "on" but nothing heart-shaped reaches the ADC: the
            # OUTPUT wire to GPIO 2 is loose, or the ECG board has lost power
            # (its lead-off pins then read "on" too).
            return {"valid": False, "reason": "no_heartbeat_signal", "glitches": self.glitch_share}
        peaks = detect_r_peaks(v, self.fs)
        beat_t = t[peaks]
        rr = np.diff(beat_t)
        if len(rr) < 4:
            return {"valid": False, "reason": "too_few_beats"}
        ok = clean_intervals(rr)
        recent = (beat_t[1:] >= self.last_t - window_s)
        good = rr[ok & recent]
        quality = float(ok[recent].mean()) if recent.any() else 0.0
        if len(good) < 3 or quality < 0.6:
            return {"valid": False, "reason": "noisy_ecg", "quality": round(quality, 2), "glitches": self.glitch_share}
        bpm = 60.0 / float(np.median(good))
        out = {"valid": True, "bpm": round(bpm, 1), "quality": round(quality, 2), "beats": int(len(good)),
               "source": "ecg", "glitches": self.glitch_share}
        # RMSSD on successive clean pairs over the last 30 s, still periods only
        span = beat_t[-1] - beat_t[0]
        if still and span >= 30 and ok.mean() >= 0.9:
            pair = ok[1:] & ok[:-1]
            d = np.diff(rr)[pair]
            if len(d) >= 20:
                out["rmssd_ms"] = round(float(np.sqrt(np.mean(d * d)) * 1000), 1)
        return out

    def trace(self, seconds: float = 4.0) -> dict:
        """The last ``seconds`` of signal for display, thinned to about 125 Hz,
        with the beats found in it (seconds from the start of the trace)."""
        if not self.t:
            return {"ok": False, "reason": "no_ecg"}
        t = np.asarray(self.t)
        v = np.asarray(self.v)
        ctx = t >= self.last_t - max(seconds, 10.0)          # beat detection needs a little context
        t, v = t[ctx], v[ctx]
        v, glitches = remove_glitches(v)                     # the strip shows the cleaned signal
        peaks = detect_r_peaks(v, self.fs) if len(v) >= self.fs * 2 else np.zeros(0, int)
        raw_rest = rest_volts(v[-int(self.fs * 8):]) if len(v) else None
        no_heartbeat = bool(len(v) >= self.fs * 4 and rhythm(v[-int(self.fs * 8):], self.fs) < MIN_RHYTHM)
        v = display_filter(v, self.fs)
        show = t >= self.last_t - seconds
        step = max(1, int(round(self.fs / 125)))
        t0 = float(t[show][0]) if show.any() else float(t[0])
        vs = v[show][::step]
        lo, hi = (float(np.percentile(vs, 1)), float(np.percentile(vs, 99))) if len(vs) else (0.0, 1.0)
        return {"ok": True, "fs": self.fs / step, "t0": t0, "values": [round(float(x), 1) for x in vs],
                "range": [lo, hi], "beats": [round(float(t[p] - t0), 3) for p in peaks if t[p] >= t0],
                "lead_off": self.lead_off_until > self.last_t - 0.5, "glitches": round(glitches, 3),
                "rest_v": round(raw_rest, 2) if raw_rest is not None else None,
                "no_heartbeat": no_heartbeat}
