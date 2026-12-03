"""Builds CPG44_Final_Presentation_2026.pptx.

Every number is read from the result files in data/benchmarks or from the report.
Charts are native and can be edited in PowerPoint.
"""

import datetime
import json
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIG = ROOT / "report" / "final" / "figures"
LIVE = json.loads((ROOT / "data" / "benchmarks" / "live_tracking.json").read_text())["after"]
UNSEEN = json.loads((ROOT / "data" / "benchmarks" / "unseen_matches.json").read_text())

PAPER, WHITE, INK, SOFT, LINE = "EEF2F0", "FFFFFF", "0F1A16", "55635C", "D5DEDA"
PITCH, PITCH_D, MINT, AMBER, ORANGE, RED, BLUE = "0F6B4C", "0A3F2E", "BFE3D0", "F3B61F", "EF8A2C", "A31D3A", "1F56A8"
HEAD, BODY = "Bahnschrift", "Segoe UI"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
count = 0


def rgb(h):
    return RGBColor.from_string(h)


def shape(s, kind, x, y, w, h, fill=None, line=None, lw=1.0, adj=None):
    p = s.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if adj is not None and len(p.adjustments):
        p.adjustments[0] = adj
    if fill:
        p.fill.solid()
        p.fill.fore_color.rgb = rgb(fill)
    else:
        p.fill.background()
    if line:
        p.line.color.rgb = rgb(line)
        p.line.width = Pt(lw)
    else:
        p.line.fill.background()
    p.shadow.inherit = False
    return p


def card(s, x, y, w, h, fill=WHITE, r=0.16):
    return shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h, fill, adj=min(0.5, r / min(w, h)))


def text(s, x, y, w, h, body, size=16, color=INK, bold=False, font=BODY, align="l", anchor="t", gap=1.0, after=0):
    """``body``: a string, or a list of paragraphs; a paragraph is a string or a list of (text, options)."""
    box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = {"t": MSO_ANCHOR.TOP, "m": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[anchor]
    paras = body if isinstance(body, list) else [body]
    for k, para in enumerate(paras):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        p.alignment = {"l": PP_ALIGN.LEFT, "c": PP_ALIGN.CENTER, "r": PP_ALIGN.RIGHT}[align]
        p.line_spacing = gap
        p.space_after = Pt(after)
        for run in (para if isinstance(para, list) else [(para, {})]):
            t, o = run
            r = p.add_run()
            r.text = t
            f = r.font
            f.size, f.bold, f.name = Pt(o.get("size", size)), o.get("bold", bold), o.get("font", font)
            f.color.rgb = rgb(o.get("color", color))
    return box


def arrow(s, x1, y1, x2, y2, color=SOFT, w=1.75, head=True, dash=False):
    c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(w)
    ln = c.line._get_or_add_ln()
    if dash:
        d = ln.makeelement(qn("a:prstDash"), {"val": "dash"})
        ln.append(d)
    if head:
        ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return c


def pic(s, name, x, y, w, h, crop=(0, 0, 0, 0)):
    """Picture fitted to fill w x h (cropped, never stretched), rounded corners."""
    from PIL import Image
    path = FIG / name
    iw, ih = Image.open(path).size
    l, t, r, b = crop
    iw2, ih2 = iw * (1 - l - r), ih * (1 - t - b)
    p = s.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    want, have = w / h, iw2 / ih2
    if have > want:
        cut = (1 - want / have) * (1 - l - r) / 2
        l, r = l + cut, r + cut
    else:
        b = b + (1 - have / want) * (1 - t - b)
    p.crop_left, p.crop_right, p.crop_top, p.crop_bottom = l, r, t, b
    geom = p._element.spPr.find(qn("a:prstGeom"))
    geom.set("prst", "roundRect")
    av = geom.find(qn("a:avLst"))
    if av is None:
        av = geom.makeelement(qn("a:avLst"), {})
        geom.append(av)
    av.append(av.makeelement(qn("a:gd"), {"name": "adj", "fmla": f"val {int(100000 * min(0.5, 0.14 / min(w, h)))}"}))
    return p


def shot(s, name, x, y, w, h, box):
    """The part of a screenshot given in pixels, whole and undistorted, centred in w x h. Returns the bottom edge."""
    from PIL import Image
    iw, ih = Image.open(FIG / name).size
    x0, y0, x1, y1 = box
    r = (x1 - x0) / (y1 - y0)
    pw, ph = (w, w / r) if w / r <= h else (h * r, h)
    px, py = x + (w - pw) / 2, y + (h - ph) / 2
    pic(s, name, px, py, pw, ph, (x0 / iw, y0 / ih, 1 - x1 / iw, 1 - y1 / ih))
    return py + ph


def slide(title=None, sub=None, dark=False, notes=""):
    global count
    count += 1
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(PITCH_D if dark else PAPER)
    if title:
        text(s, 0.7, 0.5, 10.6, 0.75, title, 32, WHITE if dark else INK, True, HEAD, anchor="m")
        if sub:
            text(s, 0.7, 1.2, 11.3, 0.45, sub, 15, MINT if dark else SOFT)
        text(s, 11.3, 0.62, 1.35, 0.4, "CPG 2026-44", 12, SOFT, True, HEAD, "r", "m")
        text(s, 12.15, 6.98, 0.5, 0.3, str(count), 11, SOFT, True, HEAD, "r")
    if notes:
        s.notes_slide.notes_text_frame.text = notes
    return s


def pitch_lines(s, x, y, w, h, color, lw=1.5):
    """Half a pitch drawn as line art."""
    shape(s, MSO_SHAPE.RECTANGLE, x, y, w, h, None, color, lw)
    shape(s, MSO_SHAPE.RECTANGLE, x + w * 0.2, y, w * 0.6, h * 0.31, None, color, lw)
    shape(s, MSO_SHAPE.RECTANGLE, x + w * 0.365, y, w * 0.27, h * 0.105, None, color, lw)
    shape(s, MSO_SHAPE.OVAL, x + w * 0.365, y + h * 0.83, w * 0.27, w * 0.27, None, color, lw)


def bar_chart(s, x, y, w, h, cats, series, colors, fmt="0.0", horizontal=False, size=12, gap=55, overlap=-8, legend=True,
              lo=None, hi=None, per_point=None):
    d = CategoryChartData()
    d.categories = cats
    for n, v in series:
        d.add_series(n, v)
    kind = XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED
    ch = s.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), d).chart
    ch.font.size, ch.font.name = Pt(size), BODY
    ch.font.color.rgb = rgb(INK)
    ch.has_title = False
    ch.has_legend = legend and len(series) > 1
    if ch.has_legend:
        ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
        ch.legend.font.size = Pt(size)
    va, ca = ch.value_axis, ch.category_axis
    va.has_major_gridlines = False
    va.visible = False
    if lo is not None:
        va.minimum_scale = lo
    if hi is not None:
        va.maximum_scale = hi
    ca.format.line.color.rgb = rgb(LINE)
    ca.has_major_gridlines = False
    ca.tick_labels.font.size = Pt(size)
    if horizontal:
        ca.reverse_order = True
    pl = ch.plots[0]
    pl.gap_width, pl.overlap = gap, overlap
    for k, ser in enumerate(pl.series):
        ser.format.fill.solid()
        ser.format.fill.fore_color.rgb = rgb(colors[k])
        ser.invert_if_negative = False
        dl = ser.data_labels
        dl.show_value, dl.number_format, dl.number_format_is_linked = True, fmt, False
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size, dl.font.bold = Pt(size), True
        if per_point:
            for i, c in enumerate(per_point):
                pt = ser.points[i]
                pt.format.fill.solid()
                pt.format.fill.fore_color.rgb = rgb(c)
    return ch


def todo(s, x, y, w, h, what):
    p = card(s, x, y, w, h, "FFF6E0")
    p.line.color.rgb = rgb(AMBER)
    p.line.width = Pt(1.25)
    p.line.dash_style = 4
    text(s, x + 0.2, y, w - 0.4, h, what, 14, "7A5A00", False, BODY, "c", "m")


def big(s, x, y, w, value, label, color=INK, size=44, lab=14):
    text(s, x, y, w, 0.8, value, size, color, True, HEAD, anchor="b")
    text(s, x, y + 0.85, w, 0.75, label, lab, SOFT)


def node(s, x, y, w, h, label, fill=WHITE, col=INK, size=14):
    card(s, x, y, w, h, fill, 0.12)
    text(s, x + 0.08, y, w - 0.16, h, label, size, col, True, anchor="m", align="c")


def caption(s, x, y, w, label):
    card(s, x, y, w, 0.34, INK, 0.1)
    text(s, x, y, w, 0.34, label, 12, WHITE, True, align="c", anchor="m")


# ------------------------------------------------------------------ 1 title
s = slide(dark=True, notes="Introduce the team, the mentor and the title. One line: Touchline brings the camera view of a match and the body data of a player onto one screen.")
pitch_lines(s, 8.55, -0.02, 4.2, 7.0, "1C6A4D", 2)
text(s, 0.7, 0.62, 6, 0.4, "CPG 2026-44", 16, AMBER, True, HEAD)
text(s, 0.7, 1.35, 7.6, 2.9, "Predictive and Tactical Intelligence System for Athlete Performance Using Vision‑Based Tracking and Wearable Data Analytics", 31, WHITE, True, HEAD, gap=0.98)
names = [("102367010", "Siddartha Nepal"), ("102367006", "Raghav Agrawal"), ("102367009", "Bibek Kumar Thagunna"), ("102367011", "Suyogya Sedhai"), ("102367008", "Om Narayan Yadav")]
for k, (r, n) in enumerate(names):
    col, row = k % 2, k // 2
    text(s, 0.7 + col * 3.7, 4.55 + row * 0.42, 3.6, 0.4, [[(r + "  ", {"color": MINT}), (n, {"color": WHITE, "bold": True})]], 15)
text(s, 0.7, 6.1, 8, 0.8, [[("Mentor  ", {"color": MINT}), ("Dr. Saif Nalband", {"color": WHITE, "bold": True}), (", Assistant Professor", {"color": MINT})],
                         [("Computer Science and Engineering Department, TIET Patiala  |  December 2026", {"color": MINT})]], 14, gap=1.15)
text(s, 8.7, 3.15, 3.9, 0.9, "Touchline", 44, WHITE, True, HEAD, "c", "m")

# ------------------------------------------------------------------ 2 background
s = slide("Background and problem", "Match video and body sensors are used separately, with separate clocks and player lists",
          notes="Video explains what happened on the pitch. Wearables explain how hard the body worked. College teams rarely have either in a usable form, and almost never together. Prices were read on the makers' pages on 2 December 2026.")
for x, h_, col, lines in ((0.7, "Video", PITCH, ["Position and movement", "Team shape, space, passes", "No information on effort"]),
                          (4.85, "Wearable", RED, ["Heart rate, acceleration, GPS", "Physical load of one player", "No information on the game"])):
    card(s, x, 1.95, 3.95, 2.75)
    shape(s, MSO_SHAPE.OVAL, x + 0.35, 2.3, 0.28, 0.28, col)
    text(s, x + 0.8, 2.18, 3, 0.5, h_, 22, INK, True, HEAD, anchor="m")
    text(s, x + 0.35, 2.9, 3.4, 1.8, lines, 17, SOFT, after=8)
card(s, 9.0, 1.95, 3.65, 2.75, PITCH_D)
text(s, 9.35, 2.18, 3, 0.5, "Needed", 22, WHITE, True, HEAD, anchor="m")
text(s, 9.35, 2.9, 3.1, 1.8, ["Same player", "Same clock", "Same pitch"], 20, WHITE, True, HEAD, after=6)
for k, (v, l) in enumerate((("US$ 180", "per player per year for one commercial vest service"), ("US$ 299.99", "for one commercial vest unit, without camera tracking"), ("No analyst", "in most college and district teams to join both by hand"))):
    x = 0.7 + k * 4.15
    text(s, x, 5.05, 3.9, 0.6, v, 28, PITCH, True, HEAD, anchor="m")
    text(s, x, 5.7, 3.7, 0.9, l, 15.5, SOFT)

# ------------------------------------------------------------------ 3 scope
s = slide("Scope and utility", "Football and futsal, one camera, a self-built vest, one laptop. Not a medical device.",
          notes="Mode one needs only the vest. Mode two marks the ground by its four corners. Mode three combines the camera and the vest.")
for k, (h_, b_, im, crop) in enumerate((
        ("Vest training", "Live location, speed, heart rate, load, efforts and injury indicator without a camera", "screen_risk.jpg", (525, 3, 1528, 415)),
        ("Pitch marking", "Four GPS corners turn the map into a scaled pitch", "screen_pitch.jpg", (34, 148, 1846, 971)),
        ("Match, camera and vest", "All players and the ball, coaching calls, physical report and 3D replay", "screen_match_heat.jpg", (36, 197, 1970, 1060)))):
    x = 0.7 + k * 4.05
    card(s, x, 1.95, 3.85, 4.1)
    shot(s, im, x + 0.18, 2.1, 3.49, 2.05, crop)
    text(s, x + 0.3, 4.3, 3.3, 0.45, h_, 20, INK, True, HEAD, anchor="m")
    text(s, x + 0.3, 4.82, 3.3, 1.2, b_, 15.5, SOFT)
text(s, 0.7, 6.3, 11.3, 0.5, [[("Users  ", {"bold": True, "color": PITCH}), ("college and district teams, coaches, players, physical trainers", {})]], 16, SOFT, anchor="m")

# ------------------------------------------------------------------ 4 objectives
s = slide("Objectives", "As approved, with the outcome of each",
          notes="Heart rate is measured with a chest ECG instead of an optical pulse sensor because the electrical signal stays readable while running.")
obj = [("Integrated framework for vision tracking and wearable data", "One record per player on one clock and one pitch"),
       ("Wearable hardware for physiological and spatial data", "Vest with GPS, accelerometer, gyroscope and chest ECG"),
       ("Models for performance trends and tactical recommendations", "Injury and soreness models, pass options, coaching cards"),
       ("Evaluation on datasets and controlled scenarios", "49 test clips, unseen matches, 74 athletes, 211 automated tests")]
for k, (a, b) in enumerate(obj):
    y = 1.85 + k * 1.22
    card(s, 0.7, y, 11.95, 1.06)
    text(s, 1.0, y, 0.7, 1.06, str(k + 1), 34, PITCH, True, HEAD, anchor="m")
    text(s, 1.75, y, 5.4, 1.06, a, 18, INK, True, anchor="m")
    shape(s, MSO_SHAPE.RECTANGLE, 7.35, y + 0.27, 0.03, 0.52, LINE)
    text(s, 7.65, y, 4.8, 1.06, b, 16, SOFT, anchor="m")


def lit(title, sub, rows, gap_text, notes):
    s = slide(title, sub, notes=notes)
    y = 1.8
    text(s, 0.95, y, 2.6, 0.4, "Work", 13, SOFT, True)
    text(s, 3.95, y, 4.2, 0.4, "Contribution", 13, SOFT, True)
    text(s, 8.55, y, 4.0, 0.4, "Open point", 13, SOFT, True)
    for k, (w, g, o) in enumerate(rows):
        yy = 2.18 + k * 0.79
        card(s, 0.7, yy, 11.95, 0.69)
        text(s, 0.95, yy, 2.9, 0.69, w, 15, INK, True, anchor="m")
        text(s, 3.95, yy, 4.45, 0.69, g, 14.5, INK, anchor="m")
        text(s, 8.55, yy, 3.95, 0.69, o, 14.5, SOFT, anchor="m")
    text(s, 0.7, 6.3, 11.2, 0.5, [[("Gap  ", {"color": AMBER, "bold": True}), (gap_text, {})]], 16, PITCH, True, anchor="m")


# ------------------------------------------------------------------ 5, 6 literature
lit("Literature: video and tracking", "30 papers studied, six by each member",
    [("Zhang et al., 2022", "ByteTrack: low-confidence boxes recover players", "Identifiers are not linked to players"),
     ("Cioppa et al., 2022", "SoccerNet-Tracking dataset and baselines", "No physiological data"),
     ("Huang et al., 2024", "Expanded boxes for fast sports motion", "Evaluated with given detections"),
     ("Sha et al., 2020", "Camera calibration of sports broadcasts", "Single frames, little run-time checking"),
     ("Koshkina and Elder, 2024", "Jersey numbers over a track", "Most crops are not legible")],
    "Tracking stops at identifiers and is not joined with body data.",
    "Name two or three papers and the gap they leave.")
lit("Literature: wearables and training load", None,
    [("Pan and Tompkins, 1985", "Real-time heartbeat detection in ECG", "Needs good electrode contact"),
     ("Boyd et al., 2011", "Body load from a trunk accelerometer", "Depends on the position of the unit"),
     ("Osgnach et al., 2010", "Metabolic power in football", "Needs accurate speed"),
     ("Lövdal et al., 2021", "Injury prediction for runners, AUC 0.724", "Runners, many diary inputs"),
     ("Dalen-Lorentsen et al., 2021", "Trial with 482 youth players", "Load ratio did not reduce health problems")],
    "Load is measured without tactical context, and simple ratios are not reliable.",
    "The 2021 trial is the reason the acute to chronic ratio is not used as a warning.")

# ------------------------------------------------------------------ 7 architecture
s = slide("System architecture", "Vest and camera at the ground, a small relay, all processing on one laptop",
          notes="Follow one sample: vest, relay, sensor hub, session, dashboard. Then follow one frame: phone, relay, tracker, fusion, dashboard. The relay keeps data in memory only.")
for x, w, lab in ((0.7, 2.35, "Ground"), (3.35, 2.35, "Relay server"), (6.0, 6.65, "Laptop")):
    shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, 1.85, w, 4.85, None, LINE, 1.5, 0.04)
    text(s, x + 0.2, 1.97, 2.2, 0.35, lab, 14, SOFT, True)
node(s, 0.95, 2.6, 1.85, 1.0, "Sensor vest\nESP32-S3", PITCH_D, WHITE, 15)
node(s, 0.95, 4.6, 1.85, 1.0, "Phone or\ncamera", PITCH_D, WHITE, 15)
node(s, 3.6, 2.6, 1.85, 1.0, "Vest data", size=15)
node(s, 3.6, 4.6, 1.85, 1.0, "Phone video\nTURN", size=15)
node(s, 6.25, 2.6, 1.8, 1.0, "Sensor hub", size=15)
node(s, 6.25, 4.6, 1.8, 1.0, "Live tracker\n(GPU)", size=15)
node(s, 8.45, 2.6, 1.8, 1.0, "Vest session", size=15)
node(s, 8.45, 4.1, 1.8, 1.0, "Fusion", AMBER, size=16)
node(s, 8.45, 5.55, 1.8, 0.9, "Match analysis", size=15)
node(s, 10.65, 3.3, 1.75, 2.1, "Dashboard", PITCH, WHITE, 18)
for a in ((2.8, 3.1, 3.6, 3.1), (2.8, 5.1, 3.6, 5.1), (5.45, 3.1, 6.25, 3.1), (5.45, 5.1, 6.25, 5.1), (8.05, 3.1, 8.45, 3.1),
          (8.05, 3.45, 8.45, 4.25), (8.05, 5.0, 8.45, 4.75), (10.25, 3.1, 10.65, 3.6), (10.25, 4.55, 10.65, 4.4), (10.25, 5.95, 10.65, 5.2)):
    arrow(s, *a)
text(s, 2.72, 2.7, 1.0, 0.3, "HTTPS", 11, SOFT, align="c")
text(s, 2.72, 4.7, 1.0, 0.3, "WebRTC", 11, SOFT, align="c")
text(s, 5.37, 2.7, 1.0, 0.3, "WSS", 11, SOFT, align="c")

# ------------------------------------------------------------------ 8 tools
s = slide("Techniques and tools", notes="One sentence per row.")
rows = [("Hardware", "ESP32-S3, FreeRTOS", "MPU-6050 IMU", "AD8232 ECG", "NEO-6M GPS"),
        ("Vision", "YOLOv8m, TensorRT", "Expanded IoU tracking", "ResNet-18 ReID", "PTZ camera model"),
        ("Signals", "Pan-Tompkins", "Kalman filter", "Mahony filter", "Rest calibration"),
        ("Models", "XGBoost", "Logistic regression", "Pitch control", "Pass completion"),
        ("Software", "Python, FastAPI", "React, TypeScript", "three.js", "WebRTC, Docker")]
for k, row in enumerate(rows):
    y = 1.6 + k * 1.03
    card(s, 0.7, y, 11.95, 0.89)
    text(s, 1.0, y, 1.7, 0.89, row[0], 20, PITCH, True, HEAD, anchor="m")
    for j, t in enumerate(row[1:]):
        text(s, 2.95 + j * 2.42, y, 2.35, 0.89, t, 16, INK, anchor="m")

# ------------------------------------------------------------------ 9 vest
s = slide("The vest", "Assembled from standard modules that can be replaced singly",
          notes="Hold the vest up and point at the modules. The photo is added after the field session.")
todo(s, 0.7, 1.85, 3.5, 4.85, "Photo of the assembled vest")
node(s, 7.35, 3.75, 2.3, 1.25, "ESP32-S3\nN16R8", PITCH_D, WHITE, 18)
for x, y, t in ((4.5, 2.75, "MPU-6050 IMU\n50 Hz"), (4.5, 5.0, "NEO-6M GPS\n5 Hz"), (10.45, 2.75, "AD8232 ECG\n250 Hz"), (10.45, 5.0, "Wi-Fi\nto the relay")):
    node(s, x, y, 2.2, 1.05, t, size=15)
node(s, 4.5, 1.85, 8.15, 0.6, "3000 mAh Li-Po cell      TP4056 charger      TPS63020 at 3.3 V", "FFF6E0", INK, 14.5)
arrow(s, 8.5, 2.45, 8.5, 3.75)
arrow(s, 6.7, 3.4, 7.35, 4.05)
arrow(s, 6.7, 5.4, 7.35, 4.75)
arrow(s, 10.45, 3.4, 9.65, 4.05)
arrow(s, 9.65, 4.75, 10.45, 5.4)
for x, y, t in ((7.0, 3.35, "I2C"), (7.1, 5.2, "UART"), (9.45, 3.35, "analog"), (9.35, 5.2, "HTTPS")):
    text(s, x, y, 0.8, 0.3, t, 12, SOFT, True)
text(s, 4.5, 6.3, 8.1, 0.4, "15 s buffer during network loss. Invalid sensor frames are rejected.", 14.5, SOFT)

# ------------------------------------------------------------------ 10 vest data
s = slide("From sensor to measure", "Each signal is validated, filtered and turned into values a coach can read",
          notes="Go left to right for one row, for example ECG: electrodes checked, beats found, heart rate and zones shown.")
cols = [("Signal", 0.95), ("Check", 3.2), ("Processing", 6.0), ("What the coach sees", 9.3)]
for lab, x in cols:
    text(s, x, 1.8, 3, 0.4, lab, 14, SOFT, True)
for k, (a, b, c, d, col) in enumerate((("Motion", "I2C status, stuck or\nsaturated frames", "Rest calibration,\norientation", "Body load, accelerations,\njumps, steps", AMBER),
                                       ("Heart", "Electrode contact,\ndropouts", "Pan-Tompkins\nbeat detection", "Heart rate, zones,\ntraining impulse", RED),
                                       ("Location", "Satellites, HDOP", "Kalman filter on\nDoppler speed", "Path, speed, distance,\nsprints", BLUE))):
    y = 2.2 + k * 1.45
    card(s, 0.7, y, 11.95, 1.28)
    shape(s, MSO_SHAPE.OVAL, 1.0, y + 0.5, 0.28, 0.28, col)
    text(s, 1.42, y, 1.6, 1.28, a, 20, INK, True, HEAD, anchor="m")
    text(s, 3.2, y, 2.5, 1.28, b, 16, SOFT, anchor="m")
    text(s, 6.0, y, 2.9, 1.28, c, 16, INK, anchor="m")
    text(s, 9.3, y, 3.2, 1.28, d, 16, INK, True, anchor="m")
    for x in (2.82, 5.62, 8.92):
        arrow(s, x, y + 0.64, x + 0.28, y + 0.64)
text(s, 0.7, 6.55, 11.2, 0.35, "Session, effort reported by the player and the last seven days feed the injury and soreness indicators.", 15, PITCH, True, anchor="m")

# ------------------------------------------------------------------ 11 vision
s = slide("How the video is processed", "One camera, 25 frames a second on a laptop GPU",
          notes="The same steps run live and on recordings. On recordings, track pieces are linked and jersey numbers are read over the whole track.")
shot(s, "screen_live.jpg", 0.7, 1.85, 6.0, 3.6, (48, 207, 1120, 814))
steps = [("Detect", "players, goalkeepers, referees, ball"), ("Track", "expanded boxes, camera motion, appearance"), ("Team", "shirt colour without the ground colour"), ("Number", "read over the track, shown only if certain"), ("Link", "join track pieces after the match")]
for k, (a, b) in enumerate(steps):
    y = 1.85 + k * 0.74
    card(s, 6.95, y, 5.7, 0.64)
    text(s, 7.2, y, 0.4, 0.64, str(k + 1), 18, PITCH, True, HEAD, anchor="m")
    text(s, 7.6, y, 1.25, 0.64, a, 17, INK, True, HEAD, anchor="m")
    text(s, 8.85, y, 3.7, 0.64, b, 14, SOFT, anchor="m")
for k, (v, l) in enumerate((("10.7 ms", "detection per frame"), ("33 ms", "median live delay"), ("88 %", "rank-1 re-identification"), ("100 %", "of assigned teams correct"))):
    x = 0.7 + k * 3.03
    card(s, x, 5.7, 2.86, 1.05)
    text(s, x + 0.22, 5.7, 1.4, 1.05, v, 21, PITCH, True, HEAD, anchor="m")
    text(s, x + 1.5, 5.7, 1.3, 1.05, l, 12.5, SOFT, anchor="m")

# ------------------------------------------------------------------ 12 pitch and ball
s = slide("Pitch mapping and ball", "Pixels become metres through the field markings",
          notes="The camera stays in one place and only turns and zooms, so four values per frame are enough. The mapping is compared with the painted lines in every frame and positions are withheld if they do not agree.")
pic(s, "pitch_overlay.jpg", 0.7, 1.85, 11.95, 2.2)
for k, (h_, lines) in enumerate((("Camera model", ["Fixed position, three angles and zoom", "Fitted to the lines in every frame"]),
                                 ("Built-in check", ["Share of visible lines that agree", "Positions withheld when too low"]),
                                 ("Ball", ["Least-cost path, ballistic flights", "Speed, passes and shots with strict rules"]))):
    x = 0.7 + k * 4.05
    card(s, x, 4.3, 3.85, 1.5)
    text(s, x + 0.28, 4.42, 3.3, 0.45, h_, 19, INK, True, HEAD, anchor="m")
    text(s, x + 0.28, 4.9, 3.4, 0.9, lines, 14.5, SOFT, after=2)
for k, (v, l) in enumerate(((f"{UNSEEN['frames_on_lines']} of {UNSEEN['frames']}", "frames in agreement, unseen international match"), ("889 of 900", "frames in agreement, futsal on a blue court"))):
    x = 0.7 + k * 6.07
    text(s, x, 6.0, 2.4, 0.7, v, 25, PITCH, True, HEAD, anchor="m")
    text(s, x + 2.45, 6.0, 3.3, 0.7, l, 14, SOFT, anchor="m")

# ------------------------------------------------------------------ 13 fusion, analysis
s = slide("From data to advice", "Linking the vest with the player, then load, tactics and risk",
          notes="Explain the link first: same clock, then the movement of the vest is compared with the speed of every tracked player. If no player fits clearly the vest stays separate.")
for k, (h_, col, lines) in enumerate((
        ("Link", AMBER, ["Clock offset from shortest round trips", "Vest movement against the speed of every player", "Unclear match: shown separately", "Camera and GPS speed combined"])
        , ("Physical load", RED, ["Distance, speed zones, sprints", "Accelerations and braking", "Body load, metabolic power", "Heart-rate zones, training impulse"])
        , ("Tactics", PITCH, ["Team shape, with and without the ball", "Pitch control and open space", "Pass options with success chance", "Coaching cards with evidence"])
        , ("Risk", BLUE, ["Seven days of load and effort", "Injury: gradient boosting", "Soreness: logistic regression", "Shown against the usual risk"]))):
    x = 0.7 + k * 3.03
    card(s, x, 1.95, 2.86, 4.3)
    shape(s, MSO_SHAPE.RECTANGLE, x + 0.28, 2.25, 0.55, 0.09, col)
    text(s, x + 0.28, 2.45, 2.4, 0.5, h_, 21, INK, True, HEAD, anchor="m")
    text(s, x + 0.28, 3.1, 2.4, 3.1, lines, 15.5, SOFT, after=9)
    if k < 3:
        arrow(s, x + 2.88, 4.1, x + 3.02, 4.1)
text(s, 0.7, 6.45, 11.2, 0.4, "Pass success is fitted on 15,764 passes of Euro 2024. A value is left blank when its input is missing.", 15, PITCH, True, anchor="m")

# ------------------------------------------------------------------ 14 to 17 screens
s = slide("Dashboard: live match", "Video with players and ball, positions in metres, possession and ball speed",
          notes="Start the live page from the phone camera or from a recording. Tap a player to join a vest with that player.")
shot(s, "screen_live.jpg", 0.7, 1.8, 11.95, 4.6, (0, 80, 2000, 836))
text(s, 0.7, 6.42, 11.2, 0.4, "Works with a phone, a webcam, an IP camera or a recording. Vest values appear beside the linked player.", 15, SOFT, anchor="m")

s = slide("Dashboard: match review", "Pitch, video and time line move together",
          notes="Drag the time line, then change the board from options to shape, heat, passes and 3D.")
shot(s, "screen_match_heat.jpg", 0.7, 1.85, 8.2, 4.1, (36, 80, 1970, 1060))
shot(s, "screen_3d.jpg", 9.2, 1.85, 3.45, 2.35, (1170, 262, 1955, 772))
text(s, 9.2, 4.2, 3.45, 0.4, "3D replay", 14, SOFT, anchor="m")
for k, (a, b) in enumerate((("Board", "options, shape, heat, passes"), ("Time line", "possession, intensity, events"), ("To check", "uncertain events wait"))):
    y = 4.7 + k * 0.64
    text(s, 9.2, y, 1.15, 0.5, a, 15, INK, True, HEAD, anchor="m")
    text(s, 10.4, y, 2.35, 0.5, b, 13, SOFT, anchor="m")
for k, (a, b) in enumerate((("Ball", "speed, passes, shots"), ("Players", "distance, speed, sprints"), ("Teams", "kit colour, formation"))):
    text(s, (0.7, 3.25, 6.35)[k], 6.2, 3.0, 0.45, [[(a + "  ", {"bold": True, "color": INK}), (b, {})]], 13.5, SOFT, anchor="m")

s = slide("Dashboard: coaching and plan", "Every card names the place, the action and the evidence",
          notes="Coaching card: place, action, evidence. Plan: shape with and without the ball, space given up, best pass.")
shot(s, "screen_plan.jpg", 0.7, 1.85, 7.35, 3.2, (40, 75, 1960, 885))
shot(s, "screen_coaching.jpg", 8.3, 1.85, 4.35, 1.35, (24, 99, 958, 365))
text(s, 8.3, 3.4, 4.35, 1.7, ["One card for one idea", "Percent of control on the pitch zone", "Strength of the sign and number of moments", "Shown only with enough evidence"], 15.5, SOFT, after=7)
for k, (a, b) in enumerate((("With the ball", "average position of each player"), ("Without the ball", "shape when defending"), ("Space given up", "control of the opponent, percent"), ("Best pass", "side that was open most often"))):
    x = 0.7 + k * 3.03
    card(s, x, 5.35, 2.86, 1.25)
    text(s, x + 0.25, 5.42, 2.4, 0.5, a, 17, INK, True, HEAD, anchor="m")
    text(s, x + 0.25, 5.9, 2.5, 0.65, b, 14, SOFT)

s = slide("Dashboard: physical report and injury indicator", "One colour scale: pale green is easy, deep red is hard",
          notes="The injury example is a planned week entered by hand on the risk page.")
shot(s, "screen_physical.jpg", 0.7, 1.85, 7.35, 2.85, (28, 130, 1950, 843))
shot(s, "screen_risk.jpg", 8.3, 1.85, 4.35, 2.6, (8, 3, 517, 395))
shot(s, "screen_risk.jpg", 8.3, 4.6, 4.35, 1.8, (525, 3, 1528, 415))
for k, (a, b) in enumerate((("Every player", "distance, speed zones, sprints, accelerations"), ("Match report", "one page for one player"), ("Planned week", "shows the effect of a change"))):
    x = 0.7 + k * 2.5
    card(s, x, 4.95, 2.35, 1.45)
    text(s, x + 0.2, 5.05, 2.1, 0.45, a, 17, INK, True, HEAD, anchor="m")
    text(s, x + 0.2, 5.53, 2.05, 0.85, b, 14, SOFT)
text(s, 8.3, 6.42, 4.2, 0.35, "Example week entered by hand", 12.5, SOFT, anchor="m", align="c")

# ------------------------------------------------------------------ 16 results
s = slide("Results", "SoccerNet-Tracking, 49 test clips, systems that use their own detections",
          notes="HOTA balances finding players and keeping their identity. The grey bars are published baselines from the dataset paper. Injury AUC is on athletes not used in training; weekly distance alone gives 0.556.")
base = [("DeepSORT", 36.7), ("FairMOT", 43.9), ("ByteTrack", 47.2), ("FairMOT fine-tuned", 57.9), ("This work, live order", 65.6), ("This work, with linking", 69.7)]
card(s, 0.7, 1.85, 6.3, 4.85)
text(s, 1.0, 2.0, 5.5, 0.4, "HOTA, percent", 16, INK, True, HEAD)
bar_chart(s, 0.8, 2.35, 6.05, 4.25, [b[0] for b in base], [("HOTA", tuple(b[1] for b in base))], [PITCH], "0.0", horizontal=True, size=13.5, gap=45, legend=False, hi=82,
          per_point=[LINE, LINE, LINE, LINE, MINT, PITCH])
res = [("86.4", "IDF1, with 63 % fewer identity switches than ByteTrack on the same boxes"), (f"{LIVE['fps']:.1f}", "frames a second live, 33 ms median delay"), ("0.26 s", "median delay of the vest, all samples received in 60 s"),
       ("100 %", "received in the relay test with 11 vests, 3 laptops"), ("0.64", "injury AUC on unseen athletes (distance only 0.56)"), ("0.95", "AP50 for players; ball 0.43")]
for k, (v, l) in enumerate(res):
    x, y = 7.2 + (k % 2) * 2.78, 1.85 + (k // 2) * 1.64
    card(s, x, y, 2.67, 1.52)
    text(s, x + 0.2, y + 0.1, 2.3, 0.55, v, 24, PITCH, True, HEAD, anchor="m")
    text(s, x + 0.2, y + 0.65, 2.35, 0.85, l, 12, SOFT)

# ------------------------------------------------------------------ 17 testing
s = slide("Testing and validation", notes="The right side is completed with the measured values after the field trial.")
for k, (v, l) in enumerate((("211", "automated tests passed"), ("11 of 11", "end-to-end stages passed"), ("2", "matches outside the training data"), ("9", "clips streamed as a live camera"))):
    x, y = 0.7 + (k % 2) * 3.15, 1.75 + (k // 2) * 2.45
    card(s, x, y, 2.98, 2.25)
    text(s, x + 0.28, y + 0.3, 2.5, 0.8, v, 34, PITCH, True, HEAD, anchor="m")
    text(s, x + 0.28, y + 1.2, 2.45, 0.9, l, 15.5, SOFT)
card(s, 7.1, 1.75, 5.55, 4.7, "FFF6E0")
text(s, 7.4, 1.9, 5, 0.45, "Field trial on a player", 20, INK, True, HEAD, anchor="m")
for k, (a, b) in enumerate((("GPS", "fix time, scatter, corner error"), ("Speed", "timed 30 m runs"), ("Heart rate", "against a chest strap"), ("Vest to video", "time offset, wearer found"), ("Jump height", "against a wall scale"), ("Coach", "tasks completed"))):
    y = 2.5 + k * 0.63
    text(s, 7.4, y, 1.6, 0.5, a, 15.5, INK, True, anchor="m")
    text(s, 9.0, y, 2.6, 0.5, b, 14.5, SOFT, anchor="m")
    shape(s, MSO_SHAPE.RECTANGLE, 11.55, y + 0.42, 0.85, 0.02, "B08A2E")

# ------------------------------------------------------------------ 18 deliverables
s = slide("Highlights and deliverables", notes="Offer the report, the repository and the live demo.")
dl = [("Sensor vest", "circuit, firmware, build guide"), ("Vision pipeline", "tracking, teams, numbers, pitch, ball"), ("Fusion", "shared clock, wearer found by movement"),
      ("Dashboard", "vest training, live match, review, squad"), ("Models", "injury, soreness, pass completion"), ("Relay", "memory only, phone video"),
      ("Evaluation", "benchmarks and 211 automated tests"), ("Documents", "report, user guide, field test plan"), ("Next steps", "field trials, own injury data, better GPS, two cameras")]
for k, (a, b) in enumerate(dl):
    c, r = k % 3, k // 3
    x, y = 0.7 + c * 4.05, 1.65 + r * 1.72
    card(s, x, y, 3.85, 1.55, WHITE if k != 8 else "FFF6E0")
    text(s, x + 0.28, y + 0.2, 3.3, 0.45, a, 19, INK, True, HEAD, anchor="m")
    text(s, x + 0.28, y + 0.75, 3.35, 0.75, b, 15, SOFT)

# ------------------------------------------------------------------ 19 learning and roles
s = slide("Team, roles and learning", notes="Each member says one sentence about their own work, then the demo begins.")
roles = [("Siddartha Nepal", "Coordination, vision, tactics, integration", "Camera geometry, real-time systems"), ("Raghav Agrawal", "Vest hardware, firmware, hardware tests", "Power design, ECG front end"),
         ("Bibek Kumar Thagunna", "Data, training and evaluation of models", "Data leakage, fair evaluation"), ("Suyogya Sedhai", "Tactical indicators, dashboard, user tests", "Visual design, pitch control"),
         ("Om Narayan Yadav", "Data collection, clock and pitch calibration", "Time alignment, GPS, test planning")]
text(s, 4.0, 1.45, 4, 0.35, "Role", 14, SOFT, True)
text(s, 8.9, 1.45, 3.5, 0.35, "Learned", 14, SOFT, True)
for k, (a, b, c) in enumerate(roles):
    y = 1.85 + k * 0.94
    card(s, 0.7, y, 11.95, 0.8)
    text(s, 1.0, y, 2.9, 0.8, a, 17, INK, True, HEAD, anchor="m")
    text(s, 4.0, y, 4.8, 0.8, b, 15, INK, anchor="m")
    text(s, 8.9, y, 3.6, 0.8, c, 15, SOFT, anchor="m")
text(s, 0.7, 6.62, 11.3, 0.4, "Thank you", 20, PITCH, True, HEAD, anchor="m")

out = HERE / "CPG44_Final_Presentation_2026.pptx"
prs.core_properties.title = "CPG 2026-44 Final presentation"
prs.core_properties.author = "CPG 2026-44"
prs.core_properties.last_modified_by = "CPG 2026-44"
prs.core_properties.comments = ""
prs.core_properties.created = prs.core_properties.modified = datetime.datetime.now()
prs.save(out)
print(out, count, "slides")
