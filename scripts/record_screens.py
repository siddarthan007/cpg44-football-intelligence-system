"""Records the dashboard pages as videos, all at once, without opening a window.

    python scripts/record_screens.py                     waits for the vest or a camera and records until Ctrl C
    python scripts/record_screens.py --review            the newest analysed match, every view (--review ID for another)

``scripts/start_system.sh --field`` starts it by itself. The pages of the vest are recorded while
the vest is connected and the live page while a camera is tracked. Videos are kept in
data/field_tests/<day>/screens, and second 12 of a video is 12 s after ``start_unix`` in
screens.json, so the videos can be laid side by side. The recorder only reads: it cannot press
Start, save or change anything. The satellite picture is hidden, so the place is not shown.

Needs ffmpeg, and Playwright once: pip install playwright && playwright install chromium
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import signal
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIEW, SCALE = {"width": 1600, "height": 900}, 1.2           # 1920 by 1080
QUIET_S = 45.0                                              # recording ends this long after the last reading
GONE_S = 60.0                                               # and the program ends when the dashboard is closed
PICTURE_EVERY_S = 120.0
MAX_PICTURES = 40

# page, when it is recorded, frames a second, part of the page (0 top, 1 bottom), seconds between reloads
SCREENS = {
    "live_match": ("/live", "camera", 10, 0.0, 0),
    "home": ("/", "any", 5, 0.0, 0),
    "vest": ("/vest", "vest", 10, 0.0, 0),
    "vest_lower": ("/vest", "vest", 8, 1.0, 0),
    "vest_check": ("/vest/check", "vest", 4, 0.0, 0),
    "mark_pitch": ("/vest/pitch", "vest", 4, 0.0, 30),
    "field_test": ("/vest/field", "vest", 4, 0.0, 15),
    "injury_risk": ("/vest/risk", "vest", 2, 0.0, 60),
    "sessions": ("/vest/sessions", "vest", 2, 0.0, 60),
}
REVIEW = {"review_match": ("Moment",), "review_options": ("Options",), "review_shape": ("Shape",), "review_heat": ("Heat",),
          "review_passes": ("Passes",), "review_3d": ("3D",), "review_coaching": ("Coaching",), "review_plan": ("Plan",),
          "review_load": ("Load",), "review_physical": ("Physical",), "review_teams": ("Teams",)}
LOWER = ("Coaching", "Plan", "Load", "Physical", "Teams")   # tabs below the video

READ_ONLY = """
(() => {
  const get = window.fetch.bind(window);
  window.fetch = (u, o) => ((o && o.method) || (u && u.method) || 'GET').toUpperCase() === 'GET' ? get(u, o) : new Promise(() => {});
  addEventListener('DOMContentLoaded', () => {
    const s = document.createElement('style');
    s.textContent = '.fieldmap:not(.onpitch) img, .map-credit { visibility: hidden !important } ::-webkit-scrollbar { display: none }';
    document.head.append(s);
  });
})()
"""


def fetch(url: str):
    with urllib.request.urlopen(url, timeout=3) as r:
        return json.load(r)


class Screen:
    """One page and its video. Frames come from the page itself and are written on the clock."""

    def __init__(self, name: str, context, page, fps: int, out: Path):
        self.name, self.context, self.page, self.fps = name, context, page, fps
        self.mkv = out / f"{time.strftime('%H%M%S')}_{name}.mkv"
        self.frame: bytes | None = None
        self.hold = False
        self.start_unix: float | None = None
        self.written = 0
        self._ff = None
        self._task = None
        self._stop = asyncio.Event()

    @classmethod
    async def open(cls, browser, base: str, name: str, path: str, fps: int, part: float, out: Path) -> "Screen":
        context = await browser.new_context(viewport=VIEW, device_scale_factor=SCALE)
        try:
            await context.add_init_script(READ_ONLY)
            page = await context.new_page()
            await page.goto(base + path, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2500)
            if part:
                await page.evaluate("p => scrollTo(0, p * document.body.scrollHeight)", part)
        except BaseException:
            await context.close()
            raise
        return cls(name, context, page, fps, out)

    async def record(self) -> None:
        self.cdp = await self.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", lambda e: asyncio.ensure_future(self._take(e)))
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 88, "maxWidth": 1920, "maxHeight": 1080})
        self._task = asyncio.ensure_future(self._write())

    async def _take(self, e) -> None:
        if not self.hold:
            self.frame = base64.b64decode(e["data"])
        try:
            await asyncio.sleep(0.8 / self.fps)             # the next frame is drawn only after this answer
            await self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
        except Exception:
            pass

    async def _write(self) -> None:
        while self.frame is None and not self._stop.is_set():
            await asyncio.sleep(0.05)
        if self.frame is None:
            return
        self._ff = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-threads", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(self.fps), "-i", "-",
            "-vf", "scale=1920:1080:flags=bilinear", "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-crf", "22", "-threads", "1",
            "-g", str(self.fps * 4), "-pix_fmt", "yuv420p", str(self.mkv), stdin=asyncio.subprocess.PIPE, start_new_session=True)
        self.start_unix = time.time()
        t0 = time.monotonic()
        try:
            while not self._stop.is_set():
                due = int((time.monotonic() - t0) * self.fps) + 1
                while self.written < due:
                    self._ff.stdin.write(self.frame)
                    self.written += 1
                await self._ff.stdin.drain()
                await asyncio.sleep(max(0.0, t0 + self.written / self.fps - time.monotonic()))
        except (BrokenPipeError, ConnectionResetError):
            print(f"{self.name}: ffmpeg stopped", file=sys.stderr)

    async def reload(self, part: float) -> None:
        """The last frame stays on while the page loads again."""
        self.hold = True
        try:
            await self.page.reload(wait_until="domcontentloaded", timeout=15000)
            await self.page.wait_for_timeout(1500)
            if part:
                await self.page.evaluate("p => scrollTo(0, p * document.body.scrollHeight)", part)
        except Exception as exc:
            print(f"{self.name}: {str(exc).splitlines()[0]}", file=sys.stderr)
        finally:
            self.hold = False

    async def close(self) -> dict | None:
        self._stop.set()
        if self._task:
            await self._task
        if self._ff:
            try:
                self._ff.stdin.close()
            except Exception:
                pass
            await self._ff.wait()
        try:
            await self.context.close()
        except Exception:
            pass
        if not self.mkv.is_file() or not self.written:
            return None
        mp4 = self.mkv.with_suffix(".mp4")                  # the mkv opens even after a power cut; the mp4 is for the editor
        p = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-loglevel", "error", "-i", str(self.mkv), "-c", "copy", "-movflags", "+faststart", str(mp4), start_new_session=True)
        if await p.wait() == 0:
            self.mkv.unlink()
        return {"screen": self.name, "file": (mp4 if mp4.is_file() else self.mkv).name, "start_unix": self.start_unix,
                "seconds": round(self.written / self.fps, 1), "fps": self.fps}


def note(out: Path, rows: list) -> None:
    f = out / "screens.json"
    try:
        old = json.loads(f.read_text())
    except (OSError, ValueError):
        old = []
    f.write_text(json.dumps(old + [r for r in rows if r], indent=1))
    for r in rows:
        if r:
            print(f"{r['file']}  {r['seconds']:.0f} s", flush=True)


async def watch(browser, args, out: Path, stop: asyncio.Event) -> None:
    """Opens and closes the screens as the vest and the camera come and go."""
    api, screens, seen, reloaded = args.url + "/api/v1", {}, {"vest": 0.0, "camera": 0.0}, {}
    answered, pictured, n_pictures = time.monotonic(), 0.0, 0
    print(f"Screen recorder: waiting for the vest or a camera, videos in {out}", flush=True)
    while not stop.is_set():
        now = time.monotonic()
        vest = {}
        for key, path in (("vest", "/vest/live?since=1e12"), ("camera", "/live")):
            try:
                d = await asyncio.to_thread(fetch, api + path)
            except Exception:
                continue
            answered = now
            if key == "vest":
                vest = d
                on = bool(d.get("connected"))
            else:
                on = (d.get("provenance") or {}).get("live") is True
            if on or args.now:
                seen[key] = now
        if now - answered > GONE_S and not args.now:
            print("Screen recorder: the dashboard is closed", flush=True)
            break
        seen_any = max(seen.values())
        for name, (path, when, fps, part, every) in SCREENS.items():
            last = seen_any if when == "any" else seen[when]
            wanted = last > 0 and now - last < QUIET_S
            if wanted and name not in screens and not stop.is_set():
                try:
                    s = await Screen.open(browser, args.url, name, path, fps, part, out)
                    await s.record()
                    screens[name], reloaded[name] = s, time.monotonic()
                    print(f"recording {name}", flush=True)
                except Exception as exc:
                    print(f"{name}: {str(exc).splitlines()[0]}", file=sys.stderr, flush=True)
            elif not wanted and name in screens:
                note(out, [await screens.pop(name).close()])
            elif name in screens and every and now - reloaded[name] > every:
                reloaded[name] = now
                asyncio.ensure_future(screens[name].reload(part))
        # a picture for the report whenever the vest gives heart rate and position together
        r = vest.get("now") or {}
        if r.get("bpm") and r.get("position") and "vest" in screens and now - pictured > PICTURE_EVERY_S and n_pictures < MAX_PICTURES:
            pictured, n_pictures = now, n_pictures + 1
            pics = out.parent / "pictures"
            pics.mkdir(exist_ok=True)
            for name in ("vest", "live_match"):
                if name in screens:
                    try:
                        await screens[name].page.screenshot(path=str(pics / f"page_{name}_{time.strftime('%H%M')}.png"), timeout=8000)
                    except Exception as exc:
                        print(f"picture of {name}: {str(exc).splitlines()[0]}", file=sys.stderr, flush=True)
        try:
            await asyncio.wait_for(stop.wait(), 2.0)
        except asyncio.TimeoutError:
            pass
    note(out, await asyncio.gather(*(s.close() for s in screens.values())))


async def review(browser, args, out: Path, stop: asyncio.Event) -> None:
    """Every view of one analysed match. Four at a time; the 3D view alone, because it is drawn by the processor."""
    rows = await asyncio.to_thread(fetch, args.url + "/api/v1/analyses")
    if not rows:
        print("No analysed match yet. Add the video under Matches first.")
        return
    one = next((r for r in rows if r["id"] == args.review), None) if args.review != "newest" else max(rows, key=lambda r: r.get("generated_at") or 0)
    if not one:
        print("No such match. There are:", ", ".join(r["id"] for r in rows))
        return
    out = out.parent / f"review_{one['id']}"
    out.mkdir(parents=True, exist_ok=True)
    print(f"Recording the review of {one['name']} in {out}", flush=True)
    seconds = min(args.seconds, float(one.get("duration_s") or args.seconds))
    gate = asyncio.Semaphore(4)

    async def view(name, tab):
        if stop.is_set():
            return None
        async with gate:
            s = await Screen.open(browser, args.url, name, f"/review/{one['id']}", 15, 0.0, out)
            page = s.page
            try:
                await page.evaluate("() => { const v = document.querySelector('video'); if (v) { v.muted = true; v.play() } }")
                await page.get_by_role("tab", name=tab).or_(page.get_by_role("button", name=tab)).first.click(timeout=5000)
                if tab in LOWER:
                    await page.evaluate("t => { const b = [...document.querySelectorAll('button,[role=tab]')].find(e => e.textContent.trim().startsWith(t)); if (b) scrollTo({top: b.getBoundingClientRect().top + scrollY - 90}) }", tab)
                await page.wait_for_timeout(1000)
                await s.record()
                end = time.monotonic() + seconds
                while time.monotonic() < end and not stop.is_set():
                    await asyncio.sleep(0.5)
                    if tab in LOWER and time.monotonic() > end - seconds * 0.6:
                        await page.mouse.move(800, 600)
                        await page.mouse.wheel(0, 25)       # slowly down through a long tab
            except Exception as exc:
                print(f"{name}: {str(exc).splitlines()[0]}", file=sys.stderr, flush=True)
            return await s.close()

    tabs = [(n, t[0]) for n, t in REVIEW.items()]
    note(out, await asyncio.gather(*(view(n, t) for n, t in tabs if t != "3D")))
    note(out, [await view(n, t) for n, t in tabs if t == "3D"])


async def run(args) -> int:
    os.nice(10)                                             # the tracker comes first
    try:
        os.setsid()                                         # Ctrl C in the terminal of the dashboard must not cut the videos
    except OSError:
        pass                                                # started by hand: Ctrl C arrives here and ends it properly
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print("Playwright is not installed: pip install playwright, then playwright install chromium", file=sys.stderr)
        return 1
    out = ROOT / "data" / "field_tests" / date.today().isoformat() / "screens"
    out.mkdir(parents=True, exist_ok=True)
    stop = asyncio.Event()
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(s, stop.set)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(handle_sigint=False, handle_sigterm=False, handle_sighup=False,
                                           args=["--autoplay-policy=no-user-gesture-required"] + (["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"] if args.review else ["--disable-gpu", "--disable-software-rasterizer"]))
        try:
            await (review if args.review else watch)(browser, args, out, stop)
        finally:
            await browser.close()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:5173", help="address of the dashboard")
    ap.add_argument("--review", nargs="?", const="newest", help="record every view of an analysed match")
    ap.add_argument("--seconds", type=float, default=30.0, help="length of each review video")
    ap.add_argument("--now", action="store_true", help="record every page at once, with or without vest and camera")
    a = ap.parse_args()
    a.url = a.url.rstrip("/")
    raise SystemExit(asyncio.run(run(a)))
