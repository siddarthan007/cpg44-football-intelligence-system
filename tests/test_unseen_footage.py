"""Faults found on matches outside the training data, and the live path that follows them."""


import cv2
import numpy as np
import pytest

from soccer_analytics import ptz_camera as Z
from soccer_analytics.config import PitchConfig
from soccer_analytics.core import PLAYER, REFEREE


def _camera(pan, tilt, f, C=(52.5, 98.0, -12.0)):
    """A gantry camera that looks at the pitch, x right, y towards the camera, z into the ground."""
    cp, sp, ct, st = np.cos(pan), np.sin(pan), np.cos(tilt), np.sin(tilt)
    right = np.array([cp, sp, 0.0])
    ahead = np.array([sp * ct, -cp * ct, st])
    down = np.cross(ahead, right)
    return Z.Pose(np.vstack((right, down, ahead)), f), np.array(C, float)


def _draw(pose, C, size=(1280, 720), pc=None):
    """Green picture with the pitch lines of a known camera."""
    img = np.full((size[1], size[0], 3), (40, 120, 50), np.uint8)
    X, seg = Z.line_template(pc or PitchConfig(), 0.5)
    uv = Z.project(pose, C, size, X)
    for a, b, same in zip(uv[:-1], uv[1:], seg[1:] == seg[:-1]):
        if same and np.isfinite([a, b]).all() and np.abs([a, b]).max() < 4000:
            cv2.line(img, tuple(int(v) for v in a), tuple(int(v) for v in b), (235, 240, 235), 3, cv2.LINE_AA)
    return img


def test_camera_is_recovered_from_its_pitch_mapping():
    pose, C = _camera(0.1, 0.22, 2600.0)
    got, Cg = Z.decompose(Z.homography(pose, C, (1280, 720)), (1280, 720))
    assert got.f == pytest.approx(pose.f, rel=0.01) and np.allclose(Cg, C, atol=0.5)


def test_pitch_mapping_follows_a_pan_and_zoom():
    size, poses = (1280, 720), []
    for k in range(40):
        poses.append(_camera(0.0 + 0.008 * k, 0.22, 2300.0 + 12 * k))
    C = poses[0][1]
    H0 = Z.homography(poses[0][0], C, size)
    H0 = H0 + np.abs(H0) * 1e-3                      # the hand marks are not exact
    frames = [_draw(p, C) for p, _ in poses]
    cal = Z.calibrate_clip(lambda: iter(frames), [np.zeros((0, 4))] * len(frames), H0, size)
    assert cal.report["withheld"] == 0 and cal.report["on_lines"] >= 38
    for k in (20, 39):
        truth = cv2.perspectiveTransform(np.array([[[640.0, 420.0]]]), Z.homography(poses[k][0], C, size))[0, 0]
        got = cv2.perspectiveTransform(np.array([[[640.0, 420.0]]]), cal.H[k])[0, 0]
        assert np.hypot(*(got - truth)) < 0.6


def test_frames_without_agreeing_lines_are_withheld():
    pose, C = _camera(0.0, 0.22, 2300.0)
    good, blank = _draw(pose, C), np.full((720, 1280, 3), (40, 120, 50), np.uint8)
    frames = [good] * 10 + [blank] * 40
    cal = Z.calibrate_clip(lambda: iter(frames), [np.zeros((0, 4))] * 50, Z.homography(pose, C, (1280, 720)), (1280, 720))
    assert cal.H[5] is not None and cal.H[-1] is None and cal.report["withheld"] >= 15


def test_futsal_markings_have_quarter_circles():
    X, _ = Z.line_template(PitchConfig.for_kind("futsal", 40, 20))
    assert X[:, 0].min() == 0 and X[:, 0].max() == 40
    assert np.isclose(np.hypot(X[:, 0] - 0, X[:, 1] - (10 - 1.58)), 6.0, atol=0.02).any()


def _person(court, shirt, w=26, h=60):
    img = np.full((200, 200, 3), court, np.uint8)
    x, y = 80, 70
    cv2.rectangle(img, (x + 8, y + 8), (x + 18, y + 32), shirt, -1)           # a thin, running figure
    return img, (x, y, x + w, y + h)


@pytest.mark.parametrize("court", [(45, 125, 60), (190, 120, 60)])            # grass, blue court
def test_shirt_colour_is_not_the_ground(court):
    from soccer_analytics.team_assign import TeamAssigner
    navy = (70, 30, 25)
    img, box = _person(court, navy)
    want = cv2.cvtColor(np.uint8([[navy]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    ground = cv2.cvtColor(np.uint8([[court]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    c = TeamAssigner().shirt_color(img, box)
    assert np.linalg.norm(c - want) < 0.5 * np.linalg.norm(c - ground)


def _kits():
    rng = np.random.default_rng(1)
    a, b, red = np.array([60, 136, 108.0]), np.array([195, 127, 124.0]), np.array([116, 180, 158.0])
    rows = {i: [a + rng.normal(0, 5, 3) for _ in range(12)] for i in range(8)}
    rows.update({i: [b + rng.normal(0, 5, 3) for _ in range(12)] for i in range(8, 16)})
    rows[16] = [red + rng.normal(0, 4, 3) for _ in range(12)]
    return rows


def test_live_sides_keep_their_numbers_and_leave_the_referee_out():
    from soccer_analytics.team_assign import LiveSides
    sides = LiveSides()
    rows = _kits()
    for turn in range(3):
        for i, c in rows.items():
            for x in c[turn * 4:turn * 4 + 4]:
                sides.add(i, x, turn * 25)
        sides.refit(turn * 25)
        first = {i: sides.of(i) for i in rows} if turn == 0 else first
    now = {i: sides.of(i) for i in rows}
    assert now == first and now[16] == 0
    assert len({now[i] for i in range(8)}) == 1 and now[0] != now[8]


def test_a_player_called_referee_gets_his_side_back_and_a_referee_does_not():
    from soccer_analytics.team_assign import players_called_officials, split_sides
    rows, got = _kits(), []
    role = {i: PLAYER for i in rows}
    role[3] = role[16] = REFEREE
    sides, _ = split_sides(rows, role, None, got)
    back = players_called_officials(rows, role, got, REFEREE)
    assert back == {3: sides[0]}


def test_people_beyond_the_line_do_not_play():
    from soccer_analytics.match_analysis import _not_playing
    pc = PitchConfig()
    tracks = {1: [(f, 40.0 + 0.1 * f, 30.0, False) for f in range(60)], 2: [(f, 50.0, 69.2, False) for f in range(60)],
              3: [(f, 60.0 + 0.1 * f, 30.0, False) for f in range(60)], 4: [(f, 100.0, 34.0 + 0.02 * f, False) for f in range(60)]}
    role, team = {i: PLAYER for i in tracks}, {1: 1, 2: 1, 3: 0, 4: 0}
    assert sorted(_not_playing(tracks, role, team, pc)) == [2, 3]
    from soccer_analytics.core import GOALKEEPER
    assert role[4] == GOALKEEPER


def test_ball_speed_is_measured_and_not_invented():
    from soccer_analytics.match_analysis import _ball_speed, _ball_summary
    fps = 25.0
    ball = {f: (20 + 0.8 * f, 30.0, 0.0) for f in range(40)}                    # 20 m/s along the ground
    ball.update({f: (80.0, 10.0, 0.0) for f in range(40, 60)})                  # then found elsewhere
    v = _ball_speed(ball, fps)
    assert v[20] == pytest.approx(72.0, abs=1.0) and v[55] == pytest.approx(0.0, abs=0.5)
    assert max(v.values()) < 80                                                 # the jump is not a kick
    assert _ball_summary(v, fps)["top_kmh"] == pytest.approx(72, abs=1)
    assert 20 not in _ball_speed(ball, fps, observed=set(range(0, 5)))          # mostly filled in: no speed


def test_a_ball_nobody_is_near_is_dropped():
    from soccer_analytics.match_analysis import _drop_lonely_ball
    ball = {f: (10.0 + 0.1 * f, 10.0, 0.0) for f in range(20)}
    ball.update({f: (60.0 + 0.1 * f, 40.0, 0.0) for f in range(30, 50)})
    pos = {f: {7: (63.0, 40.5, 2.0, False)} for f in range(50)}
    assert _drop_lonely_ball(ball, pos, 25.0) == 20 and 5 not in ball and 35 in ball


def test_a_shirt_number_needs_certainty():
    from soccer_analytics.jersey_model import MILVote

    class Reader:
        threshold, sure = 0.5, 0.6

        def pool(self, bag):
            p = np.zeros(100)
            p[15] = self.sure
            return 0.99, p
    r = Reader()
    v = MILVote(r)
    for _ in range(4):
        v.add(1, np.zeros((1, 8)), 0)
    assert v.decide(1)[0] is None
    r.sure = 0.95
    assert v.decide(1)[0] == 15


def test_next_frame_is_detected_while_the_last_is_tracked():
    from soccer_analytics.realtime import DetectAhead

    class Cam:
        last_frame_epoch = last_frame_mono = 0.0
        n = 0

        def read(self):
            if self.n >= 6:
                return False, None
            self.n += 1
            self.last_frame_mono = float(self.n)
            return True, np.zeros((4, 4, 3), np.uint8)

        def isOpened(self):
            return self.n < 6

    class Det:
        gpu_frame = None
        seen = 0

        def detect(self, frame):
            self.seen += 1
            return self.seen
    cam, det = Cam(), Det()
    ahead = DetectAhead(cam, det)
    got = []
    while True:
        g = ahead.get()
        if g is None:
            break
        got.append((g[1], g[3][1]))
    assert got == [(k, float(k)) for k in range(1, 7)] and not ahead.open


def test_an_unreadable_video_is_refused_and_a_good_one_left_alone(tmp_path):
    from soccer_analytics.video_file import usable
    bad = tmp_path / "x.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(ValueError):
        usable(str(bad))
    good = tmp_path / "g.avi"
    w = cv2.VideoWriter(str(good), cv2.VideoWriter_fourcc(*"MJPG"), 25, (64, 48))
    for _ in range(5):
        w.write(np.zeros((48, 64, 3), np.uint8))
    w.release()
    assert usable(str(good)) == str(good)
