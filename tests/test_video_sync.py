"""Video timing: capture-time stamps, an even playout queue, and the phone
link's capture-time estimate."""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from soccer_analytics.realtime import TimedFrameQueue, TimedStreamCapture


def test_frames_leave_in_order_one_delay_after_capture():
    q = TimedFrameQueue(delay_s=0.2, max_backlog_s=5.0)
    t0 = time.time()
    for k in range(5):
        q.push(k, t0 + k * 0.04)
    q.push("late duplicate", t0 + 0.04)                 # older than the newest: ignored
    first = q.pop(timeout=1.0)
    assert first[0] == 0 and time.time() - t0 >= 0.195     # held for the playout delay
    assert [q.pop(timeout=1.0)[0] for _ in range(4)] == [1, 2, 3, 4]
    assert q.pop(timeout=0.1) is None


def test_slow_consumer_gets_evenly_spaced_frames_and_bounded_delay():
    """50 fps in, about 22 fps of processing: frames come out at a steady
    stride of 2 or 3, never a ragged jump, and the delay stays bounded."""
    q = TimedFrameQueue(delay_s=0.1, max_backlog_s=0.3)
    stop = threading.Event()

    def produce():
        k = 0
        while not stop.is_set():
            q.push(k, time.time())
            k += 1
            time.sleep(0.02)

    threading.Thread(target=produce, daemon=True).start()
    got, lateness = [], []
    t_end = time.time() + 3.0
    while time.time() < t_end:
        item = q.pop(timeout=1.0)
        if item is None:
            continue
        got.append(item[0])
        lateness.append(time.time() - item[1])
        time.sleep(0.045)                                    # the model's work on this frame
    stop.set()
    gaps = np.diff(got[10:])                                 # after the first second
    assert gaps.max() <= 6 and q.dropped > 0      # strides only, never a ragged jump past the cap of 6
    assert np.median(lateness[10:]) < 0.1 + 0.3 + 0.2        # playout delay + backlog limit + one frame of work


class _Mjpeg(BaseHTTPRequestHandler):
    stamps: list = []

    def do_GET(self):
        now = time.time()
        _Mjpeg.stamps = [now - 0.08, now - 0.04, now]
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        ok, jpg = cv2.imencode(".jpg", np.full((48, 64, 3), 120, np.uint8))
        for t in self.stamps:
            body = jpg.tobytes()
            self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n" + f"X-Capture-Time: {t:.4f}\r\n".encode()
                             + f"Content-Length: {len(body)}\r\n\r\n".encode() + body + b"\r\n")
        self.wfile.flush()
        time.sleep(1.0)

    def log_message(self, *a):
        pass


def test_stream_reader_keeps_each_frames_capture_time():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Mjpeg)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cap = TimedStreamCapture(f"http://127.0.0.1:{srv.server_address[1]}/api/v1/cameras/x/mjpeg", delay_s=0.0)
    try:
        seen = []
        for _ in range(3):
            ok, frame = cap.read()
            assert ok and frame.shape == (48, 64, 3)
            seen.append(round(cap.last_frame_epoch, 2))
        assert seen == [round(t, 2) for t in _Mjpeg.stamps]
    finally:
        cap.release()
        srv.shutdown()


def test_phone_capture_time_follows_the_measured_round_trip():
    from soccer_analytics.phone_camera import PhoneCamera
    cam = PhoneCamera.__new__(PhoneCamera)
    cam.mode, cam.phone_stats = "direct", {"rtt_ms": 120}
    assert abs(cam.latency_s() - 0.11) < 1e-9                # 60 ms one way + 50 ms encode and decode
    cam.phone_stats = {}
    assert abs(cam.latency_s() - 0.11) < 1e-9                # no measurement yet: a typical 60 ms
    cam.mode = "relay"
    assert cam.latency_s() > 0.15
