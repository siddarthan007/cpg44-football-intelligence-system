"""How the relay behaves under load: several vests and several laptops at once.

Starts a relay on this machine and plays vests into it the way the firmware
does (compressed batches of motion at 50 Hz, ECG at 250 Hz and GPS at 5 Hz),
with laptops reading at the same time, one of them slow on purpose. Reports the
time from relay receive to laptop receive, what was lost, and the cost of one
post. Writes data/benchmarks/relay_load.json.

    PYTHONPATH=backend/src:. python evaluation/relay_load_test.py
"""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import time
import zlib
from pathlib import Path

import httpx
import numpy as np
import websockets

ROOT = Path(__file__).resolve().parents[1]
PORT, TOKEN = 18123, secrets.token_hex(24)
BASE, SECONDS, EVERY = f"http://127.0.0.1:{PORT}", 20.0, 0.25


def batch(match, vest, seq, t0, t1):
    rows, boot = [], f"{vest:08x}"

    def row(kind, t, payload):
        seq[kind] = seq.get(kind, 0) + 1
        rows.append({"match_id": match, "player_id": vest, "source": "wearable", "source_seq": seq[kind], "source_timestamp_ns": int(t * 1e9),
                     "device_boot_id": boot, "sample_type": kind, "clock": {"valid": True}, "payload": {"device_us": int(t * 1e6) % 10**12, **payload}})
    for t in np.arange(t0, t1, 0.02):
        row("imu", t, {"a": [round(float(x), 3) for x in np.random.normal((0, 0, 9.8), 2)], "g": [round(float(x), 4) for x in np.random.normal(0, 1, 3)], "temp_c": 31.2})
    for t in np.arange(t0, t1, 0.2):
        row("ecg", t, {"fs": 250, "lead_off": False, "v": [int(x) for x in np.random.normal(2000, 120, 50)]})
        row("gps", t, {"rx": True, "fix": True, "lat": 30.35, "lon": 76.36, "speed_mps": 3.0, "sat": 9, "hdop": 1.1})
    return rows


async def run(vests, laptops):
    match = f"load{vests}"
    sent = {v: 0 for v in range(1, vests + 1)}
    posts, delays, got, gaps = [], [], [0] * laptops, [0] * laptops
    stop, done = asyncio.Event(), asyncio.Event()      # vests stop; then everything sent is known

    async def vest(v, client):
        seq, last = {}, time.time()
        while not stop.is_set():
            await asyncio.sleep(EVERY)
            now = time.time()
            rows, last = batch(match, v, seq, last, now), now
            if not rows:
                continue
            t = time.perf_counter()
            r = await client.post(f"{BASE}/api/v1/sensors/ingest", content=zlib.compress(json.dumps(rows).encode()),
                                  headers={"X-Auth": TOKEN, "Content-Type": "application/json", "Content-Encoding": "deflate"})
            posts.append(time.perf_counter() - t)
            if r.status_code == 200:
                sent[v] += r.json()["accepted"]

    async def laptop(i):
        last = 0
        while not (done.is_set() and got[i] >= sum(sent.values())):
          # reconnects from the last reading used, as the app's sensor reader does
          url = f"ws://127.0.0.1:{PORT}/ws/sensors?after_seq={last}&match_id={match}"
          async with websockets.connect(url, additional_headers={"X-Auth": TOKEN}, max_size=2**24, max_queue=4) as ws:
            while not (done.is_set() and got[i] >= sum(sent.values())):
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 1.5))
                except asyncio.TimeoutError:
                    if done.is_set():
                        return
                    continue
                except websockets.ConnectionClosed:
                    gaps[i] += 1
                    break
                now = time.time_ns()
                items = [m["data"]] if m.get("type") == "wearable_sample" else (m.get("data") or {}).get("items", []) if m.get("type") == "replay" else m.get("data") or [] if m.get("type") == "wearable_batch" else []
                got[i] += len(items)
                last = max([last, *(e.get("relay_seq", 0) for e in items)])
                if m.get("type") == "replay" and (m.get("data") or {}).get("has_more"):
                    break
                if m.get("type") == "wearable_batch" and i == 0:
                    delays.extend((now - e["relay_received_ns"]) / 1e6 for e in items)
                if i == laptops - 1 and laptops > 2:
                    await asyncio.sleep(0.05)                    # a slow reader must not hold up the others

    async with httpx.AsyncClient(timeout=10) as client:
        readers = [asyncio.create_task(laptop(i)) for i in range(laptops)]
        await asyncio.sleep(0.5)
        writers = [asyncio.create_task(vest(v, client)) for v in sent]
        await asyncio.sleep(SECONDS)
        stop.set()
        await asyncio.gather(*writers)
        done.set()
        await asyncio.wait(readers, timeout=8)
        for r in readers:
            r.cancel()
        health = (await client.get(f"{BASE}/health")).json()
    total = sum(sent.values())
    q = lambda a, p: round(float(np.percentile(a, p)), 2)
    return {"vests": vests, "laptops": laptops, "samples_sent": total, "samples_per_s": round(total / SECONDS),
            "received_share": round(got[0] / max(total, 1), 4), "slow_laptop_share": round(got[-1] / max(total, 1), 4),
            "relay_to_laptop_ms_p50": q(delays, 50), "relay_to_laptop_ms_p95": q(delays, 95), "relay_to_laptop_ms_max": q(delays, 100),
            "reconnects": sum(gaps), "post_ms_p50": q(np.array(posts) * 1000, 50), "post_ms_p95": q(np.array(posts) * 1000, 95), "health": health.get("status")}


def main():
    env = {**os.environ, "CPG44_RELAY_TOKEN": TOKEN, "PORT": str(PORT), "PYTHONPATH": f"{ROOT / 'backend' / 'src'}:{ROOT}"}
    relay = subprocess.Popen([sys.executable, "-m", "cpg44_api.hostinger_sensor_relay"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                if httpx.get(f"{BASE}/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.25)
        out = [asyncio.run(run(v, n)) for v, n in ((1, 1), (5, 2), (11, 3))]
    finally:
        relay.terminate()
        relay.wait(10)
    (ROOT / "data" / "benchmarks" / "relay_load.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
