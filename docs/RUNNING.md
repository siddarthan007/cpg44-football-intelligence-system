# Running CPG44

The wearable path requires the public relay. There is no ESP32 LAN mode.

```bash
cd /home/siddartha/capstone
conda activate soccer
cp .env.example .env
# Edit .env and set CPG44_RELAY_TOKEN.

scripts/start_system.sh \
  --video <camera-index-or-video-path> \
  --weights <detector-weights.engine-or-pt> \
  --calibration <pitch-calibration.yaml> \
  --player-id 7 \
  --match-id live
```

Open `http://localhost:5173`. Use prerecorded footage for a repeatable panel
demo or a camera index for a field test. The wearable still sends real data
through the relay in either case.

Only add `--roster "<checked-track-id>:7"` or `--jerseys "7:7"` after the
identity has been checked. An unconfirmed vest is shown separately and is not
joined to a vision track.

For video-only analysis:

```bash
PYTHONPATH=. python -m soccer_analytics.match_analysis \
  --video campus-session.mp4 \
  --weights runs/detect/soccernet/weights/best.pt \
  --calibration configs/calibrations/campus.yaml \
  --out demo/analysis/campus-session
```
