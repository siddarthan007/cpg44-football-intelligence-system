# CPG-44 Touchline

Predictive and Tactical Intelligence System for Athlete Performance Using
Vision-Based Tracking and Wearable Data Analytics.
Capstone project CPG 2026-44, Computer Science and Engineering Department,
Thapar Institute of Engineering and Technology, 2026. Mentor: Dr. Saif Nalband.

![Match review](docs/images/review.jpg)

Touchline places what a player does and what it costs the body on one screen.

- **Vest training.** One player wears the sensor vest (GPS, accelerometer, gyroscope,
  chest ECG). Live location, speed, heart, load, efforts and an injury indicator.
- **Pitch by GPS.** Walk the four corners once and the player is shown on the pitch.
- **Match with camera and vest.** A camera follows every player and the ball. The vest
  is matched to its wearer, and the match is reviewed with coaching calls, a physical
  report, heat maps, ball speed and a 3D replay.

## Folders

| Folder | What is in it |
|---|---|
| `firmware/` | vest program for the ESP32-S3 |
| `soccer_analytics/` | tracking, pitch, ball, tactics, load; `sensors/` reads the vest |
| `backend/` | the application service, and the relay for vest readings and phone video |
| `frontend/` | the web application |
| `training/` | scripts that train or fit each model |
| `evaluation/` | scripts that measure accuracy and speed |
| `models/` | fitted models |
| `data/` | benchmarks, public datasets, recorded sessions |
| `demo/` | three analysed clips with their pitch calibration |
| `tests/` | 211 automated tests |
| `docs/` | user guide, field test plan, hardware guide, datasets, references |
| `report/` | `final/`, `presentation/`, `diagrams/`, `mid_semester/`, `proposal/`, `guidelines/` |

## Start

```bash
conda activate soccer
cp .env.example .env            # set the relay token
python scripts/build_fast_detector.py runs/detect/soccernet/weights/best.pt   # once per graphics card
scripts/start_system.sh --headless
```

Open `http://localhost:5173`. The pages are explained in
[docs/USER_GUIDE.md](docs/USER_GUIDE.md).

## Check

```bash
PYTHONPATH=.:backend/src python -m pytest -q tests
npm run lint --prefix frontend
```

## Measured

| What | Result | Script |
|---|---|---|
| Tracking, 49 SoccerNet test clips | 69.7 HOTA, 86.4 IDF1 (ByteTrack 56.7, 64.8) | `evaluation/benchmark_tracking.py` |
| Live view, 25 frames/s | 24.9 frames/s, 33 ms behind, 69.4 HOTA as seen live | `evaluation/live_benchmark.py` |
| Pitch mapping, unseen international match | all 885 frames on the painted lines | `evaluation/unseen_matches.py` |
| Sides, 9 validation clips | 100 % recorded, 96.4 % live | `evaluation/eval_team_separation.py` |
| Vest, 60 s live | every sample delivered, 0.26 s median delay | `evaluation/measure_vest_delivery.py` |
| Relay, 11 senders and 3 laptops | 100 % received, 38.5 ms longest | `evaluation/relay_load_test.py` |
| Injury indicator, unseen athletes | AUC 0.642 | `training/train_load_models.py` |

Results are written to `data/benchmarks/` and shown in the application under Setup,
Test results. Tests on players are planned in
[docs/FIELD_TEST_PLAN.md](docs/FIELD_TEST_PLAN.md). Sources are in
[docs/REFERENCES.md](docs/REFERENCES.md).
