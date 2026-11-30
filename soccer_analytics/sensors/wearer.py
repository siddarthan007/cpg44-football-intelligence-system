"""The person wearing a vest, from the squad list: body mass and age.

Two things depend on the wearer and nothing else can supply them:
  energy in kcal = metabolic energy per kg (from speed) x body mass
  heart-rate zones = share of maximum heart rate, where the maximum is the
  one measured in a test, or from age with Tanaka, Monahan & Seals (2001):
  HRmax = 208 - 0.7 x age, which holds better than 220 - age for adults.
Without either, heart zones are not shown rather than guessed.

The squad list (data/squad.json, edited on the Squad page) gives each player
an optional vest number, weight, age and tested maximum; the wearer of vest n
is the player holding vest n.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
BODY = {"mass_kg": (30.0, 150.0), "age": (10, 80), "hr_max": (120, 230)}
LABEL = {"mass_kg": "weight (kg)", "age": "age", "hr_max": "maximum heart rate"}


def squad_path() -> Path:
    return Path(os.environ.get("CPG44_SQUAD_FILE") or ROOT / "data" / "squad.json")


def clean_body(row: dict) -> dict:
    """Weight, age and tested maximum inside human limits; empty means not known."""
    out: dict = {}
    for key, (lo, hi) in BODY.items():
        v = row.get(key)
        if v in (None, ""):
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{LABEL[key]} must be a number")
        if not lo <= v <= hi:
            raise ValueError(f"{LABEL[key]} should be between {lo:g} and {hi:g}")
        out[key] = round(v, 1) if key == "mass_kg" else int(round(v))
    return out


def load(vest: int, path: Optional[Path] = None) -> dict:
    """The squad player wearing this vest: name, number and what is known of their body."""
    try:
        players = json.loads((path or squad_path()).read_text()).get("players") or []
    except (OSError, ValueError, AttributeError):
        return {}
    for p in players:
        if p.get("vest") is not None and int(p["vest"]) == int(vest):
            try:
                body = clean_body(p)
            except ValueError:
                body = {}
            return {"name": p.get("name"), "number": p.get("number"), **body}
    return {}


def hr_max(profile: dict) -> Tuple[Optional[int], str]:
    """Maximum heart rate and where it came from: 'tested', 'age' or 'unknown'."""
    if profile.get("hr_max"):
        return int(profile["hr_max"]), "tested"
    if profile.get("age"):
        return int(round(208 - 0.7 * float(profile["age"]))), "age"
    return None, "unknown"


class WearerFile:
    """The wearer of one vest, picking up squad edits made from the dashboard."""

    def __init__(self, vest: int, path: Optional[Path] = None):
        self.vest, self.path = int(vest), path
        self._mtime: Optional[float] = None
        self.profile: dict = {}

    def get(self, vest: Optional[int] = None) -> dict:
        if vest is not None and int(vest) != self.vest:
            self.vest, self._mtime = int(vest), None
        try:
            m = (self.path or squad_path()).stat().st_mtime
        except OSError:
            self._mtime, self.profile = None, {}
            return self.profile
        if m != self._mtime:
            self._mtime, self.profile = m, load(self.vest, self.path)
        return self.profile
