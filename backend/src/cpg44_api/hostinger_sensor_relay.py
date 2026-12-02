#!/usr/bin/env python3
"""Stateless, authenticated CPG44 telemetry relay.

The field PC remains the authority for sensor processing and clock mapping. This
service preserves the source timestamp, adds a relay receive timestamp and a
monotonic relay sequence, and holds only a bounded in-memory replay window. It
has no database, filesystem volume, Redis, MinIO or Postgres dependency.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
import zlib
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn


RELAY_TOKEN = os.environ.get("CPG44_RELAY_TOKEN", "").strip()
MAX_CACHE_BYTES = max(
    1_048_576,
    min(int(os.environ.get("CPG44_RELAY_CACHE_BYTES", 4_194_304)), 16_777_216),
)
MAX_BODY_BYTES = max(
    65_536,
    min(int(os.environ.get("CPG44_RELAY_MAX_BODY_BYTES", 262_144)), 1_048_576),
)
MATCH_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
SOURCE_VALUES = {"synchronized_local_hub", "wearable"}
RAW_SAMPLE_TYPES = {"imu", "ecg", "gps", "status"}
RELAY_INSTANCE_ID = secrets.token_hex(8)


def _float(value: Any, minimum: float, maximum: float) -> Optional[float]:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not minimum <= number <= maximum:
        return None
    return number


def _vector(value: Any, length: int, limit: float) -> Optional[List[float]]:
    if not isinstance(value, list) or len(value) != length:
        return None
    try:
        result = [float(item) for item in value]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(item) and abs(item) <= limit for item in result):
        return None
    return result


def _integer(value: Any, minimum: int, maximum: int) -> Optional[int]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, bool) or not minimum <= number <= maximum:
        return None
    return number


def _raw_payload(sample_type: Optional[str], value: Any) -> Optional[Dict[str, Any]]:
    """Return the small, validated raw sample needed by the field processor."""
    if sample_type is None:
        return None
    if sample_type not in RAW_SAMPLE_TYPES or not isinstance(value, dict):
        return None
    device_us = _integer(value.get("device_us"), 0, 9_000_000_000_000_000)
    if device_us is None:
        return None
    clean: Dict[str, Any] = {"device_us": device_us}

    if sample_type == "imu":
        accel = _vector(value.get("a"), 3, 320.0)
        gyro = _vector(value.get("g"), 3, 80.0)
        if accel is None or gyro is None:
            return None
        clean.update({"a": accel, "g": gyro})
        mag = _vector(value.get("m"), 3, 2000.0)            # magnetometer, microtesla
        if mag is not None:
            clean["m"] = mag
        temperature = _float(value.get("temp_c"), -50.0, 125.0)
        if temperature is not None:
            clean["temp_c"] = temperature
        return clean

    if sample_type == "ecg":
        # one block of single-lead ECG: raw 12-bit ADC counts at a fixed rate
        rate = _integer(value.get("fs"), 50, 1000)
        raw = value.get("v")
        if rate is None or not isinstance(raw, list) or not 1 <= len(raw) <= 200:
            return None
        counts = [_integer(x, 0, 4095) for x in raw]
        if any(c is None for c in counts):
            return None
        clean.update({"fs": rate, "v": counts, "lead_off": bool(value.get("lead_off"))})
        return clean

    if sample_type == "gps":
        clean.update({
            "rx": bool(value.get("rx")),
            "fix": bool(value.get("fix")),
            "sat": _integer(value.get("sat"), 0, 128) or 0,
            "chars": _integer(value.get("chars"), 0, 4_294_967_295) or 0,
        })
        if clean["fix"]:
            latitude = _float(value.get("lat"), -90.0, 90.0)
            longitude = _float(value.get("lon"), -180.0, 180.0)
            if latitude is None or longitude is None:
                return None
            clean.update({"lat": latitude, "lon": longitude})
            for key, low, high in (
                ("speed_mps", 0.0, 150.0),
                ("course_deg", 0.0, 360.0),
                ("alt_m", -500.0, 20_000.0),
                ("hdop", 0.0, 99.99),
            ):
                number = _float(value.get(key), low, high)
                if number is not None:
                    clean[key] = number
        return clean

    rssi = _integer(value.get("rssi_dbm"), -127, 20)
    heap = _integer(value.get("heap"), 0, 64_000_000)
    if rssi is None or heap is None:
        return None
    clean.update({
        "rssi_dbm": rssi,
        "heap": heap,
        "mpu6050": bool(value.get("mpu6050")),
        "barometer": bool(value.get("barometer")),
        "gps_rx": bool(value.get("gps_rx")),
        "dropped_samples": _integer(value.get("dropped_samples"), 0, 4_294_967_295) or 0,
        "queued_samples": _integer(value.get("queued_samples"), 0, 100_000) or 0,
        "imu_rate_hz": _integer(value.get("imu_rate_hz"), 1, 3200),
        "imu_accel_range_g": _integer(value.get("imu_accel_range_g"), 2, 32),
        "imu_gyro_range_dps": _integer(value.get("imu_gyro_range_dps"), 125, 4000),
        "clock_anchor_age_ms": _integer(value.get("clock_anchor_age_ms"), 0, 300_000),
        "ecg": bool(value.get("ecg")),
        "magnetometer": bool(value.get("magnetometer")),
    })
    # battery and GNSS rate were silently dropped here before: keep them
    for key, low, high in (("battery_v", 2.5, 4.5), ("battery_pct", 0.0, 100.0), ("gps_rate_hz", 0.0, 20.0),
                           ("ecg_rate_hz", 0.0, 1000.0)):
        number = _float(value.get(key), low, high)
        if number is not None:
            clean[key] = number
    return clean


def _source_timestamp_ns(raw: dict) -> Optional[int]:
    direct = raw.get("source_timestamp_ns")
    if direct is not None:
        try:
            value = int(direct)
        except (TypeError, ValueError):
            return None
    else:
        seconds = _float(raw.get("timestamp", raw.get("t")), 1_577_836_800.0, 4_102_444_800.0)
        if seconds is None:
            return None
        value = int(seconds * 1_000_000_000)
    # Allow delayed reconnection while rejecting accidental monotonic/device clocks.
    if abs(value - time.time_ns()) > 7 * 24 * 60 * 60 * 1_000_000_000:
        return None
    return value


@dataclass
class RelayEnvelope:
    relay_seq: int
    event_id: str
    match_id: str
    player_id: int
    source: str
    source_seq: Optional[int]
    source_timestamp_ns: int
    relay_received_ns: int
    relay_delay_ms: float
    device_boot_id: Optional[str]
    sample_type: Optional[str]
    payload: Optional[Dict[str, Any]]
    hr: Optional[float]
    accel: Optional[List[float]]
    accel_unit: Optional[str]
    gyro: Optional[List[float]]
    gps: Optional[List[float]]
    player_load: Optional[float]
    signal_quality: float
    clock: Dict[str, Any]
    tags: Dict[str, Any]


class Outbox:
    """What one laptop has still to be sent.

    Readings that arrive while the last message is on its way are sent together
    in the next one, so a busy relay sends fewer, larger messages instead of
    falling behind. It is bounded in readings: past that the laptop is told there
    is a gap and reconnects from the last one it used, because quietly leaving
    out old heart samples would spoil the heart rate."""

    LIMIT, PER_MESSAGE = 6000, 600          # about 8 s of eleven vests

    def __init__(self):
        self._items: Deque[dict] = deque()
        self._wake = asyncio.Event()
        self.gapped = False

    def qsize(self) -> int:
        return 1 if self.gapped else len(self._items)

    def put(self, items: List[dict]) -> None:
        if self.gapped:
            return
        if len(self._items) + len(items) > self.LIMIT:
            self._items.clear()
            self.gapped = True
        else:
            self._items.extend(items)
        self._wake.set()

    async def get(self) -> dict:
        while not self._items and not self.gapped:
            self._wake.clear()
            await self._wake.wait()
        if self.gapped:
            return {"type": "stream_gap", "reason": "slow_consumer"}
        n = min(len(self._items), self.PER_MESSAGE)
        return {"type": "wearable_batch", "relay_instance_id": RELAY_INSTANCE_ID, "data": [self._items.popleft() for _ in range(n)]}


class MemoryRelay:
    """Byte-bounded replay cache with idempotent event IDs."""

    def __init__(self, max_bytes: int = MAX_CACHE_BYTES):
        self.max_bytes = int(max_bytes)
        self.history: Deque[Tuple[RelayEnvelope, int]] = deque()
        self.history_bytes = 0
        self.latest: Dict[Tuple[str, int], RelayEnvelope] = {}
        self.event_sequences: Dict[str, int] = {}
        self.events: Dict[str, RelayEnvelope] = {}
        self.sequence = 0
        self.accepted_count = 0
        self.duplicate_count = 0
        self.rejected_count = 0
        self.started_at = time.time()
        self.ws_clients: Dict[WebSocket, Tuple[asyncio.Queue, Optional[str], Optional[int]]] = {}
        self._lock = threading.RLock()

    def _event_id(self, raw: dict, match_id: str, player_id: int,
                  source_timestamp_ns: int, source_seq: Optional[int]) -> str:
        supplied = str(raw.get("event_id") or "").strip()
        if supplied and len(supplied) <= 160 and all(31 < ord(char) < 127 for char in supplied):
            return supplied
        material = (
            f"{match_id}|{player_id}|{raw.get('device_boot_id')}|{raw.get('sample_type')}|"
            f"{source_timestamp_ns}|{source_seq}"
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _clock(raw: dict) -> Dict[str, Any]:
        value = raw.get("clock")
        if not isinstance(value, dict):
            return {"valid": False}
        return {
            "valid": bool(value.get("valid")),
            "method": str(value.get("method") or "unspecified")[:64],
            "drift_ppm": _float(value.get("drift_ppm"), -5000.0, 5000.0),
            "best_rtt_ms": _float(value.get("best_rtt_ms"), 0.0, 60_000.0),
            "samples": _integer(value.get("samples"), 0, 1_000_000) or 0,
        }

    @staticmethod
    def _tags(raw: dict, match_id: str, player_id: int,
              device_boot_id: Optional[str]) -> Dict[str, Any]:
        supplied = raw.get("tags") if isinstance(raw.get("tags"), dict) else {}
        tags: Dict[str, Any] = {}
        for key in ("session_id", "device_id", "jersey", "squad", "role"):
            value = supplied.get(key)
            if isinstance(value, (str, int, float, bool)) and len(str(value)) <= 64:
                tags[key] = value
        tags.update({"match_id": match_id, "player_id": player_id})
        if device_boot_id is not None:
            tags["device_boot_id"] = device_boot_id
        return tags

    def register(self, raw: Any) -> Tuple[Optional[RelayEnvelope], bool]:
        if not isinstance(raw, dict):
            self.rejected_count += 1
            return None, False
        try:
            player_id = int(raw.get("player_id"))
        except (TypeError, ValueError):
            self.rejected_count += 1
            return None, False
        match_id = str(raw.get("match_id") or "").strip()
        source = str(raw.get("source") or "").strip()
        source_timestamp_ns = _source_timestamp_ns(raw)
        if (
            not 1 <= player_id <= 9999
            or not MATCH_PATTERN.fullmatch(match_id)
            or source not in SOURCE_VALUES
            or source_timestamp_ns is None
        ):
            self.rejected_count += 1
            return None, False

        source_seq = raw.get("source_seq")
        try:
            source_seq = int(source_seq) if source_seq is not None else None
        except (TypeError, ValueError):
            self.rejected_count += 1
            return None, False
        if source_seq is not None and source_seq < 0:
            self.rejected_count += 1
            return None, False

        device_boot_id = raw.get("device_boot_id")
        if device_boot_id is not None:
            device_boot_id = str(device_boot_id)[:64]
        event_id = self._event_id(raw, match_id, player_id, source_timestamp_ns, source_seq)
        sample_type_value = raw.get("sample_type")
        sample_type = str(sample_type_value).strip() if sample_type_value is not None else None
        payload = _raw_payload(sample_type, raw.get("payload"))
        if sample_type is not None and payload is None:
            self.rejected_count += 1
            return None, False

        with self._lock:
            existing_seq = self.event_sequences.get(event_id)
            if existing_seq is not None:
                self.duplicate_count += 1
                return self.events[event_id], True

            accel_unit = raw.get("accel_unit") if raw.get("accel_unit") in {"g", "m/s2"} else None
            accel_limit = 32.0 if accel_unit == "g" else 320.0
            gps = raw.get("gps")
            gps = _vector(gps, len(gps), 100_000.0) if isinstance(gps, list) and len(gps) in (2, 3) else None
            if gps and (not -90 <= gps[0] <= 90 or not -180 <= gps[1] <= 180):
                gps = None

            received_ns = time.time_ns()
            self.sequence += 1
            envelope = RelayEnvelope(
                relay_seq=self.sequence,
                event_id=event_id,
                match_id=match_id,
                player_id=player_id,
                source=source,
                source_seq=source_seq,
                source_timestamp_ns=source_timestamp_ns,
                relay_received_ns=received_ns,
                relay_delay_ms=round((received_ns - source_timestamp_ns) / 1_000_000.0, 3),
                device_boot_id=device_boot_id,
                sample_type=sample_type,
                payload=payload,
                hr=_float(raw.get("hr"), 25.0, 240.0),
                accel=_vector(raw.get("accel"), 3, accel_limit),
                accel_unit=accel_unit,
                gyro=_vector(raw.get("gyro"), 3, 4000.0),
                gps=gps,
                player_load=_float(raw.get("player_load"), 0.0, 1_000_000.0),
                signal_quality=_float(raw.get("signal_quality"), 0.0, 1.0) or 0.0,
                clock=self._clock(raw),
                tags=self._tags(raw, match_id, player_id, device_boot_id),
            )
            encoded_size = len(json.dumps(asdict(envelope), separators=(",", ":")))
            self.history.append((envelope, encoded_size))
            self.history_bytes += encoded_size
            self.latest[(match_id, player_id)] = envelope
            self.event_sequences[event_id] = envelope.relay_seq
            self.events[event_id] = envelope
            self.accepted_count += 1

            while self.history and self.history_bytes > self.max_bytes:
                old, old_size = self.history.popleft()
                self.history_bytes -= old_size
                self.event_sequences.pop(old.event_id, None)
                self.events.pop(old.event_id, None)
                if self.latest.get((old.match_id, old.player_id)) is old:
                    self.latest.pop((old.match_id, old.player_id), None)
            return envelope, False

    def replay(self, after_seq: int = 0, limit: int = 1000,
               match_id: Optional[str] = None, player_id: Optional[int] = None) -> dict:
        with self._lock:
            items = []
            has_more = False
            for envelope, _ in self.history:
                if (envelope.relay_seq <= after_seq
                    or (match_id is not None and envelope.match_id != match_id)
                    or (player_id is not None and envelope.player_id != player_id)):
                    continue
                if len(items) == limit:
                    has_more = True
                    break
                items.append(asdict(envelope))
            oldest = self.history[0][0].relay_seq if self.history else self.sequence + 1
            latest = self.sequence
        return {
            "relay_instance_id": RELAY_INSTANCE_ID,
            "items": items,
            "oldest_seq": oldest,
            "latest_seq": latest,
            "next_seq": items[-1]["relay_seq"] if items else after_seq,
            "cache_gap": bool(after_seq and after_seq < oldest - 1),
            "has_more": has_more,
        }

    def latest_payload(self, match_id: Optional[str] = None) -> dict:
        with self._lock:
            streams = [
                asdict(value) for (match, _), value in self.latest.items()
                if match_id is None or match == match_id
            ]
        streams.sort(key=lambda item: (item["match_id"], item["player_id"]))
        players: Dict[str, dict] = {}
        for item in streams:
            key = str(item["player_id"])
            if key not in players or item["relay_seq"] > players[key]["relay_seq"]:
                players[key] = item
        return {
            "relay_instance_id": RELAY_INSTANCE_ID,
            "relay_timestamp_ns": time.time_ns(),
            "players": players,
            "streams": streams,
            "cache": self.cache_status(),
        }

    def cache_status(self) -> dict:
        with self._lock:
            return {
                "storage": "memory_only",
                "items": len(self.history),
                "bytes": self.history_bytes,
                "max_bytes": self.max_bytes,
                "oldest_seq": self.history[0][0].relay_seq if self.history else None,
                "latest_seq": self.sequence,
            }

    def subscribe(
        self,
        ws: WebSocket,
        after_seq: int,
        match_id: Optional[str],
        player_id: Optional[int],
    ) -> Tuple[Outbox, dict]:
        box = Outbox()
        with self._lock:
            replay = self.replay(after_seq, 256, match_id, player_id)
            self.ws_clients[ws] = (box, match_id, player_id)
        return box, replay

    def unsubscribe(self, ws: WebSocket) -> None:
        with self._lock:
            self.ws_clients.pop(ws, None)

    async def broadcast(self, envelope: RelayEnvelope) -> None:
        await self.broadcast_batch([envelope])

    async def broadcast_batch(self, envelopes: List[RelayEnvelope]) -> None:
        with self._lock:
            subscribers = list(self.ws_clients.values())
        if not subscribers or not envelopes:
            return
        rows = [(e.match_id, e.player_id, asdict(e)) for e in envelopes]         # once, shared by every laptop
        for box, match_id, player_id in subscribers:
            mine = [d for m, p, d in rows if (match_id is None or m == match_id) and (player_id is None or p == player_id)]
            if mine:
                box.put(mine)


RELAY = MemoryRelay()


def _authorized(token: Optional[str]) -> bool:
    return bool(RELAY_TOKEN and token and hmac.compare_digest(token, RELAY_TOKEN))


app = FastAPI(
    title="CPG44 stateless telemetry relay",
    version="3.1.0",
    description="Authenticated in-memory replay relay for raw and processed wearable observations.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("CPG44_CORS_ORIGINS", "").split(",")
        if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Auth"],
)


from cpg44_api.relay_camera import make_router as _camera_router  # noqa: E402

app.include_router(_camera_router(_authorized, lambda: RELAY_TOKEN))


@app.middleware("http")
async def body_limit(request: Request, call_next):
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) > MAX_BODY_BYTES:
                return JSONResponse(
                    {"detail": "request body too large"},
                    status_code=413,
                    headers={"Cache-Control": "no-store"},
                )
        except ValueError:
            return JSONResponse(
                {"detail": "invalid content-length"},
                status_code=400,
                headers={"Cache-Control": "no-store"},
            )
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "cpg44-stateless-relay",
        "stream_protocol": {"version": "3.1", "messages": ["replay", "wearable_batch", "stream_gap", "heartbeat"]},
        "relay_instance_id": RELAY_INSTANCE_ID,
        "uptime_s": round(time.time() - RELAY.started_at, 1),
        "accepted": RELAY.accepted_count,
        "duplicates": RELAY.duplicate_count,
        "rejected": RELAY.rejected_count,
        "websocket_clients": len(RELAY.ws_clients),
        "auth_required": True,
        "cache": RELAY.cache_status(),
    }


@app.get("/api/v1/time")
async def server_time():
    """Wall clock for NTP-style offset estimation by the field laptop.

    The relay host is NTP-disciplined like the vest's SNTP clock, so the
    laptop measures its own offset against it (Cristian 1989) and maps
    vest timestamps onto the clock that stamps video frames.
    """
    return {"t_ns": time.time_ns()}


MAX_DECODED_BYTES = 1_048_576
MAX_BATCH = 500


def _decode_body(raw: bytes, encoding: str) -> Any:
    """JSON body, optionally deflated (zlib) or gzipped by the vest.

    Compressed batches are about a sixth of the size, which keeps a vest on a
    busy campus uplink ahead of its sensors. The decoded size is capped so a
    small compressed body cannot expand into a large one."""
    encoding = (encoding or "").strip().lower()
    if encoding in ("deflate", "gzip"):
        inflater = zlib.decompressobj(wbits=zlib.MAX_WBITS | 32)        # zlib or gzip header
        try:
            raw = inflater.decompress(raw, MAX_DECODED_BYTES)
        except zlib.error as exc:
            raise HTTPException(status_code=400, detail="body is not valid compressed data") from exc
        if inflater.unconsumed_tail:
            raise HTTPException(status_code=413, detail="decoded body too large")
    elif encoding not in ("", "identity"):
        raise HTTPException(status_code=415, detail="unsupported content encoding")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="body is not JSON") from exc


@app.post("/api/v1/sensors/ingest")
async def ingest(
    request: Request,
    x_auth: Optional[str] = Header(None, alias="X-Auth"),
):
    if not _authorized(x_auth):
        raise HTTPException(status_code=401, detail="invalid relay token")
    body = _decode_body(await request.body(), request.headers.get("content-encoding", ""))
    rows = body if isinstance(body, list) else [body]
    # Up to 500 per request: on a slow uplink a vest sends fewer, larger
    # batches (it makes about 56 a second and a round trip can take 2 s).
    if not 1 <= len(rows) <= MAX_BATCH:
        raise HTTPException(status_code=422, detail=f"send 1 to {MAX_BATCH} observations")
    accepted: List[RelayEnvelope] = []
    fresh: List[RelayEnvelope] = []
    duplicates = 0
    for row in rows:
        envelope, duplicate = RELAY.register(row)
        if envelope is None:
            continue
        accepted.append(envelope)
        duplicates += int(duplicate)
        if not duplicate:
            fresh.append(envelope)
    await RELAY.broadcast_batch(fresh)
    if not accepted:
        raise HTTPException(status_code=422, detail="no valid timestamped observations")
    return {
        "status": "ok",
        "accepted": len(accepted),
        "duplicates": duplicates,
        "last_relay_seq": accepted[-1].relay_seq,
        "event_ids": [item.event_id for item in accepted],
    }


@app.get("/api/v1/sensors/latest")
async def latest(
    match_id: Optional[str] = Query(None),
    x_auth: Optional[str] = Header(None, alias="X-Auth"),
):
    if not _authorized(x_auth):
        raise HTTPException(status_code=401, detail="invalid relay token")
    return RELAY.latest_payload(match_id)


@app.get("/api/v1/sensors/history")
async def history(
    after_seq: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    match_id: Optional[str] = Query(None),
    player_id: Optional[int] = Query(None, ge=1, le=9999),
    x_auth: Optional[str] = Header(None, alias="X-Auth"),
):
    if not _authorized(x_auth):
        raise HTTPException(status_code=401, detail="invalid relay token")
    return RELAY.replay(after_seq, limit, match_id, player_id)


@app.websocket("/ws/sensors")
async def websocket_sensors(
    ws: WebSocket,
    after_seq: int = Query(0, ge=0),
    match_id: Optional[str] = Query(None),
    player_id: Optional[int] = Query(None, ge=1, le=9999),
):
    if not _authorized(ws.headers.get("x-auth")):
        await ws.close(code=1008, reason="invalid relay token")
        return
    await ws.accept()
    queue, replay = RELAY.subscribe(ws, after_seq, match_id, player_id)
    try:
        await asyncio.wait_for(ws.send_json({"type": "replay", "data": replay}), timeout=3.0)
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=10.0)
            except asyncio.TimeoutError:
                message = {"type": "heartbeat", "relay_instance_id": RELAY_INSTANCE_ID}
            await asyncio.wait_for(ws.send_json(message), timeout=3.0)
            if message.get("type") == "stream_gap":
                await ws.close(code=1013, reason="recover from last consumed cursor")
                break
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        RELAY.unsubscribe(ws)


def _ago(seconds: Optional[float]) -> str:
    if seconds is None:
        return "not yet"
    if seconds < 5:
        return "just now"
    if seconds < 90:
        return f"{seconds:.0f} s ago"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min ago"
    return f"{seconds / 3600:.0f} h ago"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def status_page():
    with RELAY._lock:
        last = RELAY.history[-1][0] if RELAY.history else None
        vests = len({env.player_id for env, *_ in RELAY.history})
    since = None if last is None else max(0.0, time.time() - last.relay_received_ns / 1e9)
    live = since is not None and since < 10
    from cpg44_api.relay_camera import ROOMS
    cams = sum(1 for r in ROOMS.rooms.values() if "phone" in r.peers)
    up_h = (time.time() - RELAY.started_at) / 3600
    row = lambda label, value, tone="": f'<div class="row"><span>{label}</span><b class="{tone}">{value}</b></div>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#f3efe5">
    <title>Match relay</title><style>
    :root{{--paper:#f3efe5;--sheet:#fbf9f4;--ink:#1b2320;--ink-3:#5f645e;--rule:#ddd5c4;--ok:#2e7048;--quiet:#8f5608}}
    *{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;padding:40px 16px}}
    main{{max-width:520px;margin:auto}}
    h1{{font-size:22px;font-weight:700;margin:0 0 4px;display:flex;align-items:center;gap:10px}}
    h1 i{{width:10px;height:10px;border-radius:50%;background:{'var(--ok)' if live else 'var(--quiet)'}}}
    p{{margin:0 0 20px;color:var(--ink-3)}}
    .card{{background:var(--sheet);border:1px solid var(--rule);border-radius:10px;padding:4px 18px}}
    .row{{display:flex;justify-content:space-between;gap:16px;padding:12px 0;border-bottom:1px solid var(--rule)}}.row:last-child{{border-bottom:0}}
    .row span{{color:var(--ink-3)}}.row b{{font-weight:600;font-variant-numeric:tabular-nums}}.ok{{color:var(--ok)}}.quiet{{color:var(--quiet)}}
    small{{display:block;margin-top:14px;color:var(--ink-3);font-size:12.5px}}</style></head><body><main>
    <h1><i></i>Match relay</h1>
    <p>Carries vest readings and the phone camera from the pitch to the coach's laptop.</p>
    <div class="card">
    {row("Vest readings", "arriving" if live else "quiet", "ok" if live else "quiet")}
    {row("Last reading", _ago(since))}
    {row("Vests heard", vests)}
    {row("Phone cameras streaming", cams)}
    {row("Laptops connected", len(RELAY.ws_clients))}
    {row("Running for", f"{up_h:.0f} h" if up_h >= 1 else f"{up_h * 60:.0f} min")}
    </div>
    <small>Readings are held in memory for a short replay and never written to disk.</small>
    </main></body></html>"""


if __name__ == "__main__":
    if len(RELAY_TOKEN) < 32:
        raise SystemExit("CPG44_RELAY_TOKEN must contain at least 32 characters")
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8081)))
