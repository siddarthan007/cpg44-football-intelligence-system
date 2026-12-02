# CPG-44 Touchline

Predictive and Tactical Intelligence System for Athlete Performance Using
Vision-Based Tracking and Wearable Data Analytics.
Capstone project, Thapar Institute of Engineering and Technology, 2026.

Touchline works in two ways:

- **Vest session.** One player wears the sensor vest (GPS, accelerometer and
  gyroscope, chest ECG). The coach sees live location, speed, heart, load,
  efforts and an injury indicator. No camera is needed.
- **Match with camera.** A camera follows every player and the ball. A vest,
  if worn, is matched to the right player, and the match is reviewed on a pitch
  board with coaching calls, physical reports, heat maps and a 3D replay.

## Folders

| Folder | What is in it |
|---|---|
| `firmware/` | vest program for the ESP32-S3 |
| `soccer_analytics/` | tracking, ball, pitch, tactics, load; `sensors/` reads the vest |
| `backend/` | the app's service, and the relay that carries vest readings and the phone camera |
| `frontend/` | the app |
| `training/` | scripts that train or fit each model |
| `evaluation/` | scripts that measure accuracy |
| `models/` | fitted models used by the app (`pretrained/` holds starting weights) |
| `data/` | benchmarks, public datasets (`external/`), recorded sessions |
| `demo/` | two analysed clips, with their pitch calibration |
| `tests/` | automated tests |
| `docs/` | field protocol, datasets, hardware build guide, references |
| `report/` | `final/`, `mid_semester/`, `proposal/`, and the institute's `guidelines/` |

## Start

```bash
conda activate soccer
scripts/demo.sh
```

Then open `http://localhost:5173`. The first time, copy `.env.example` to `.env`
and set the relay token.

## Check

```bash
PYTHONPATH=.:backend/src python -m pytest -q tests
npm run lint --prefix frontend
```

## Measure again

```bash
PYTHONPATH=. python evaluation/benchmark_tracking.py run --split test --weights runs/detect/soccernet/weights/best.pt
PYTHONPATH=. python evaluation/evaluate_physics.py
PYTHONPATH=. python training/train_load_models.py
PYTHONPATH=. python training/fit_pass_model.py
```

Results are written to `data/benchmarks/` and shown in the app under Setup,
Test results. Sources for every method are in `docs/REFERENCES.md`.
