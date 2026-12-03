"""Marks and results of the tests with a player, one JSON file for each day."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse

from soccer_analytics.sensors import field_test

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SETTLE_S = 4.0           # the last readings need a moment to arrive


def make_router(root: Path) -> APIRouter:
    r = APIRouter(prefix="/api/v1/field")
    folder = root / "data" / "field_tests"

    def path(day: str) -> Path:
        if not DAY.match(day):
            raise HTTPException(status_code=404, detail="no such day")
        return folder / f"{day}.json"

    def load(day: str) -> dict:
        try:
            return json.loads(path(day).read_text())
        except (OSError, ValueError):
            return {"day": day, "info": {}, "entries": []}

    def save(rec: dict) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        f = path(rec["day"])
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, indent=1))
        os.replace(tmp, f)
        return rec

    def find(rec: dict, eid: str) -> dict:
        for e in rec["entries"]:
            if e["id"] == eid:
                return e
        raise HTTPException(status_code=404, detail="no such test")

    def work_out(e: dict) -> None:
        logs = sorted((root / "data" / "live_sessions").glob("*/wearable_raw.ndjson"))
        try:
            ground = json.loads((root / "data" / "live" / "ground.json").read_text())
        except (OSError, ValueError):
            ground = {}
        cal = root / "data" / "live" / "imu_calibration_vest1.json"
        e["result"] = field_test.evaluate(e["test"], e["t0"], e["t1"], e.get("ref") or {}, logs, cal, ground)

    today = lambda: date.today().isoformat()

    @r.get("")
    async def current(day: str = ""):
        days = sorted(f.stem for f in folder.glob("*.json")) if folder.is_dir() else []
        return {**load(day or today()), "days": days, "tests": field_test.TESTS}

    @r.put("/info")
    async def info(body: dict):
        rec = load(today())
        rec["info"] = {k: str(body.get(k) or "").strip()[:300] for k in ("place", "player", "camera", "weather", "notes")}
        return save(rec)

    @r.post("/start")
    async def start(body: dict):
        if body.get("test") not in field_test.TESTS:
            raise HTTPException(status_code=422, detail="unknown test")
        rec = load(today())
        if any(not e.get("t1") for e in rec["entries"]):
            raise HTTPException(status_code=409, detail="another test is still running")
        rec["entries"].append({"id": uuid.uuid4().hex[:8], "test": body["test"], "label": str(body.get("label") or "")[:40], "t0": time.time(), "t1": None, "ref": {}, "note": ""})
        return save(rec)

    @r.post("/stop/{eid}")
    async def stop(eid: str, body: dict):
        rec = load(today())
        e = find(rec, eid)
        if not e.get("t1"):
            e["t1"] = time.time()
        e["ref"] = {**(e.get("ref") or {}), **(body.get("ref") or {})}
        return save(rec)

    @r.post("/strap/{eid}")
    async def strap(eid: str, body: dict):
        """A chest strap reading, at the moment it was read."""
        bpm = body.get("bpm")
        if not isinstance(bpm, (int, float)) or not 30 <= bpm <= 230:
            raise HTTPException(status_code=422, detail="a heart rate is between 30 and 230")
        rec = load(today())
        e = find(rec, eid)
        e.setdefault("ref", {}).setdefault("strap", []).append({"t": time.time(), "bpm": bpm})
        return save(rec)

    @r.patch("/{day}/{eid}")
    async def edit(day: str, eid: str, body: dict):
        rec = load(day)
        e = find(rec, eid)
        if "ref" in body:
            e["ref"] = {**(e.get("ref") or {}), **(body["ref"] or {})}
            e.pop("result", None)
        if "note" in body:
            e["note"] = str(body["note"] or "")[:300]
        if "label" in body:
            e["label"] = str(body["label"] or "")[:40]
        return save(rec)

    @r.delete("/{day}/{eid}")
    async def remove(day: str, eid: str):
        rec = load(day)
        rec.setdefault("removed", []).append(find(rec, eid))
        rec["entries"] = [e for e in rec["entries"] if e["id"] != eid]
        return save(rec)

    @r.post("/{day}/results")
    async def results(day: str, again: bool = False):
        """Work out every finished test that has no result yet."""
        rec = load(day)
        for e in rec["entries"]:
            if e.get("t1") and time.time() - e["t1"] > SETTLE_S and (again or not e.get("result")):
                try:
                    await run_in_threadpool(work_out, e)
                except Exception as exc:          # one bad reading must not hide the other tests
                    e["result"] = {"ok": False, "why": f"could not be worked out ({exc})"}
        # marks made while this was running are kept
        now = load(day)
        done = {e["id"]: e["result"] for e in rec["entries"] if e.get("result")}
        for e in now["entries"]:
            if e["id"] in done and "result" not in e or again and e["id"] in done:
                e["result"] = done[e["id"]]
        return save(now)

    @r.get("/{day}/report.txt")
    async def report(day: str):
        return PlainTextResponse(field_test.text_report(load(day)))

    return r
