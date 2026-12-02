"""Injury and soreness indicators from a player's recent load.

Both models are trained by training/train_load_models.py on published data:

* Injury: 74 distance runners followed for seven years with 583 injuries
  (Lövdal, den Hartigh & Azzopardi 2021, CC0). The inputs are what the vest
  measures over seven days: sessions, distance, distance at speed, sprint
  distance, and the effort the player reports after each session.
* Soreness tomorrow: two elite football teams over two seasons (SoccerMon,
  Midoglu et al. 2024, CC BY 4.0). The inputs compare a player's recent load
  with that player's own last four weeks, so the unit of load cancels out.

The injury data come from runners, so the result is a coaching cue and not a
diagnosis. It is given as "how many times the usual risk", because the chance
on any one day is small (about 1.4 %) and a percentage would mislead.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "models"
WEEK = ["km7", "km1", "km3", "fast7", "fast3", "fast1", "sprint7", "sprint3", "rest7", "longest",
        "monotony", "last3_share", "sessions7", "sessions1", "effort7", "effort1"]
RELATIVE = ["acute_chronic", "monotony", "today", "last3", "rest7"]
PLAIN = {
    "km7": "distance this week", "km1": "distance in the last day", "km3": "distance in the last three days",
    "fast7": "fast running this week", "fast3": "fast running in the last three days", "fast1": "fast running in the last day",
    "sprint7": "sprinting this week", "sprint3": "sprinting in the last three days", "rest7": "few rest days",
    "longest": "one very long day", "monotony": "every day much the same", "last3_share": "load packed into three days",
    "sessions7": "number of sessions this week", "sessions1": "sessions in the last day",
    "effort7": "effort reported this week", "effort1": "effort reported in the last day",
}


def week_features(days: Sequence[dict]) -> np.ndarray:
    """Seven days, oldest first: sessions, km, fast_km, sprint_km, effort (0 to 1)."""
    if len(days) != 7:
        raise ValueError("exactly seven days are needed")
    col = lambda k: np.array([float(d.get(k) or 0.0) for d in days])
    ns, km, fast, sp, ef = col("sessions"), col("km"), col("fast_km"), col("sprint_km"), np.clip(col("effort"), 0, 1)
    return week_matrix(ns[None], km[None], fast[None], sp[None], ef[None])[0]


def week_matrix(ns, km, fast, sp, ef) -> np.ndarray:
    """Rows of seven days (oldest first) to model features, in WEEK order."""
    return np.column_stack((
        km.sum(1), km[:, -1], km[:, -3:].sum(1), fast.sum(1), fast[:, -3:].sum(1), fast[:, -1],
        sp.sum(1), sp[:, -3:].sum(1), (km == 0).sum(1), km.max(1), km.mean(1) / (km.std(1) + 0.5),
        km[:, -3:].sum(1) / (km.sum(1) + 2), ns.sum(1), ns[:, -1], ef.sum(1), ef[:, -1]))


def relative_features(load: Sequence[float]) -> Optional[np.ndarray]:
    """28 daily loads, oldest first, against the player's own normal session."""
    x = np.asarray(load, float)
    if len(x) != 28 or (x > 0).sum() < 8:
        return None
    x = x / x[x > 0].mean()                              # one ordinary session = 1
    a, c = x[-7:].mean(), x[:21].mean()
    month = x.mean()
    return np.array([a / (c + 0.1), a / (x[-7:].std(ddof=1) + 0.1), x[-1] / (month + 0.1),
                     x[-3:].mean() / (month + 0.1), float((x[-7:] == 0).sum())])


class LoadModels:
    def __init__(self, model_dir: Path = MODEL_DIR):
        self.dir = model_dir
        self._meta: Optional[dict] = None
        self._booster = None

    @property
    def meta(self) -> Optional[dict]:
        if self._meta is None:
            try:
                self._meta = json.loads((self.dir / "load_models.json").read_text())
            except (OSError, ValueError):
                return None
        return self._meta

    def _injury(self):
        if self._booster is None:
            import xgboost as xgb
            b = xgb.Booster()
            b.load_model(str(self.dir / "injury_week.json"))
            self._booster = b
        return self._booster

    def injury(self, days: Sequence[dict]) -> dict:
        """Risk for the coming day as a multiple of the usual risk, with what drives it."""
        m = self.meta
        if m is None:
            return {"available": False, "reason": "the model file is missing"}
        import xgboost as xgb
        x = week_features(days)
        if not any((d.get("km") or 0) > 0 for d in days):
            return {"available": False, "reason": "no running in the last seven days"}
        d = xgb.DMatrix(x[None], feature_names=WEEK)
        b = self._injury()
        p = float(b.predict(d)[0])
        parts = b.predict(d, pred_contribs=True)[0][:-1]
        rank = sorted(zip(WEEK, parts), key=lambda kv: -kv[1])
        q = m["injury"]["quantiles"]
        return {"available": True, "times_usual": round(p / m["injury"]["base_rate"], 2),
                "band": "high" if p >= q["p80"] else "raised" if p >= q["p50"] else "usual",
                "drivers": [PLAIN[k] for k, v in rank[:3] if v > 0.05],
                "scale": {"low": round(q["p05"] / m["injury"]["base_rate"], 2), "raised": round(q["p50"] / m["injury"]["base_rate"], 2),
                          "high": round(q["p80"] / m["injury"]["base_rate"], 2), "top": round(q["p99"] / m["injury"]["base_rate"], 2)}}

    def soreness(self, load28: Sequence[float]) -> dict:
        m = self.meta
        x = relative_features(load28)
        if m is None:
            return {"available": False, "reason": "the model file is missing"}
        if x is None:
            have = int((np.asarray(load28, float) > 0).sum())
            return {"available": False, "reason": f"needs 8 sessions in four weeks, has {have}", "have": have, "need": 8}
        s = m["soreness"]
        z = (x - np.array(s["mean"])) / np.array(s["scale"])
        p = float(1 / (1 + np.exp(-(s["intercept"] + float(z @ np.array(s["coef"]))))))
        return {"available": True, "chance": round(p, 3), "usual": s["base_rate"]}


def days_from_sessions(sessions: List[dict], today: date, n: int = 7) -> List[dict]:
    """Daily totals for the last n days (oldest first, today last) from saved vest sessions."""
    out: Dict[date, dict] = {today - timedelta(days=k): {"sessions": 0, "km": 0.0, "fast_km": 0.0, "sprint_km": 0.0,
                                                         "effort": 0.0, "load": 0.0} for k in range(n)}
    for s in sessions:
        try:
            d = date.fromisoformat(str(s.get("date")))
        except ValueError:
            continue
        if d not in out:
            continue
        r = out[d]
        r["sessions"] += 1
        r["km"] += float(s.get("distance_m") or 0) / 1000
        r["fast_km"] += float(s.get("fast_m") or 0) / 1000
        r["sprint_km"] += float(s.get("sprint_m") or 0) / 1000
        r["effort"] = max(r["effort"], float(s.get("rpe") or 0) / 10)
        minutes = float(s.get("duration_s") or 0) / 60
        r["load"] += float(s["rpe"]) * minutes if s.get("rpe") else float(s.get("body_load") or 0)
    return [out[d] for d in sorted(out)]
