"""The vest on its own: live readings, recorded sessions, and load indicators.

The sensor hub measures; this router starts and stops sessions, keeps finished
ones as small JSON files in data/sessions, and turns the last weeks into the
injury and soreness indicators.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional

import httpx
from fastapi import APIRouter, HTTPException

from soccer_analytics.sensors import ground
from soccer_analytics.sensors.load_model import LoadModels, days_from_sessions

SESSION_ID = re.compile(r"^[0-9]{8}T[0-9]{6}$")
MIN_SESSION_S = 60.0


class SessionStore:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, sid: str) -> Path:
        if not SESSION_ID.match(sid):
            raise HTTPException(status_code=404, detail="no such session")
        return self.root / f"{sid}.json"

    def save(self, rec: dict) -> dict:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(rec["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec))
        os.replace(tmp, path)
        return rec

    def get(self, sid: str) -> dict:
        try:
            return json.loads(self._path(sid).read_text())
        except (OSError, ValueError):
            raise HTTPException(status_code=404, detail="no such session")

    def list(self, vest: Optional[int] = None) -> List[dict]:
        out = []
        for f in sorted(self.root.glob("*.json"), reverse=True):
            try:
                r = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if vest is not None and int(r.get("player_id") or 0) != int(vest):
                continue
            out.append({k: r.get(k) for k in ("id", "name", "player", "player_id", "started_unix", "rpe", "totals")}
                       | {"trimp": (r.get("heart_zones") or {}).get("trimp"),
                          "has_path": bool(r.get("trail"))})
        return out


def flat(rec: dict) -> dict:
    """A stored session as one row for the load models."""
    t = rec.get("totals") or {}
    return {"date": datetime.fromtimestamp(rec.get("started_unix") or 0).date().isoformat(), "rpe": rec.get("rpe"),
            "duration_s": t.get("duration_s"), "distance_m": t.get("distance_m"), "fast_m": t.get("fast_m"),
            "sprint_m": t.get("sprint_m"), "body_load": t.get("body_load")}


def risk_view(models: LoadModels, sessions: List[dict], today: date) -> dict:
    rows = [flat(s) for s in sessions]
    week = days_from_sessions(rows, today, 7)
    month = days_from_sessions(rows, today, 28)
    return {"injury": models.injury(week), "soreness": models.soreness([d["load"] for d in month]),
            "days": [{"date": (today - timedelta(days=6 - k)).isoformat(), **d} for k, d in enumerate(week)]}


def make_router(hub_url: Callable[[], str], root: Path) -> APIRouter:
    r = APIRouter(prefix="/api/v1/vest")
    store, models = SessionStore(root / "data" / "sessions"), LoadModels()
    client = httpx.AsyncClient(timeout=2.0, trust_env=False)

    async def hub(method: str, path: str, **kw):
        try:
            res = await client.request(method, hub_url() + path, **kw)
        except httpx.HTTPError:
            raise HTTPException(status_code=503, detail="the vest reader is not running")
        if res.status_code >= 400:
            raise HTTPException(status_code=res.status_code, detail=(res.json() or {}).get("error", "the vest reader refused"))
        return res.json()

    @r.get("/live")
    async def live(since: float = -1.0):
        return await hub("GET", "/api/vest", params={"since": since})

    @r.post("/battery/meter")
    async def battery_meter(body: dict):
        """A multimeter reading at the cell corrects the voltage divider."""
        return await hub("POST", "/api/battery/meter", json={"volts": body.get("volts")})

    @r.post("/session/start")
    async def start(body: dict):
        return await hub("POST", "/api/session/start", json={"name": str(body.get("name") or "")[:40]})

    @r.post("/session/stop")
    async def stop():
        rec = await hub("POST", "/api/session/stop")
        if (rec.get("totals") or {}).get("duration_s", 0) < MIN_SESSION_S:
            return {"saved": False, "reason": "shorter than a minute, so it was not kept", "session": rec}
        store.save(rec)
        return {"saved": True, "session": rec}

    ground_file = root / "data" / "live" / "ground.json"

    @r.get("/ground")
    async def get_ground():
        try:
            return json.loads(ground_file.read_text())
        except (OSError, ValueError):
            return {}

    @r.put("/ground")
    async def put_ground(body: dict):
        try:
            g = ground.fit(body.get("corners") or [], float(body.get("length") or 105), float(body.get("width") or 68))
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        ground_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = ground_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(g, indent=1))
        os.replace(tmp, ground_file)
        return g

    @r.delete("/ground")
    async def delete_ground():
        ground_file.unlink(missing_ok=True)
        return {"ok": True}

    @r.get("/sessions")
    async def sessions(vest: Optional[int] = None):
        return store.list(vest)

    @r.get("/sessions/{sid}")
    async def session(sid: str):
        return store.get(sid)

    @r.patch("/sessions/{sid}")
    async def edit(sid: str, body: dict):
        rec = store.get(sid)
        if "rpe" in body:
            v = body["rpe"]
            if v is not None and not (isinstance(v, (int, float)) and 0 <= v <= 10):
                raise HTTPException(status_code=422, detail="effort is a number from 0 to 10")
            rec["rpe"] = v
        if "name" in body:
            rec["name"] = str(body["name"] or "").strip()[:40] or None
        return store.save(rec)

    @r.delete("/sessions/{sid}")
    async def delete(sid: str):
        path = store._path(sid)
        store.get(sid)
        bin_ = store.root / "removed"
        bin_.mkdir(exist_ok=True)
        os.replace(path, bin_ / path.name)
        return {"ok": True}

    @r.get("/risk")
    async def risk(vest: int = 1):
        full = [store.get(s["id"]) for s in store.list(vest)[:120]]
        return risk_view(models, full, date.today())

    @r.post("/plan")
    async def plan(body: dict):
        """What a planned week would do: seven days, oldest first."""
        days = body.get("days")
        if not isinstance(days, list) or len(days) != 7:
            raise HTTPException(status_code=422, detail="seven days are needed")
        limits = {"sessions": 3, "km": 45, "fast_km": 20, "sprint_km": 5, "effort": 1}
        clean = [{k: min(max(float(d.get(k) or 0), 0.0), hi) for k, hi in limits.items()} for d in days]
        return models.injury(clean)

    return r
