# Touchline

Capstone project CPG 2026-44, Thapar Institute of Engineering and Technology, Patiala.

Touchline shows what a football player does and how hard the body works, on one screen.
A single camera tracks all players and the ball. A sensor vest (ESP32-S3 with GPS,
accelerometer, gyroscope and chest ECG) measures one player. The vest is matched to the
player on the video by movement, so nobody has to be tagged by hand.

It works in two ways:

- **Vest only**: live location, speed, heart rate, load and an injury indicator.
- **Camera and vest**: all players in metres, ball speed, passes, coaching calls,
  a physical report and a 3D replay.

## What is where

    firmware/           vest program (Arduino, ESP32-S3)
    soccer_analytics/   detection, tracking, pitch, ball, tactics
      sensors/          reading the vest: ECG, GPS, load, linking to the video
    backend/            API for the dashboard, and the relay that runs on a small server
    frontend/           dashboard (React, TypeScript)
    training/           scripts that train the models
    evaluation/         scripts that measure accuracy and speed
    models/             fitted models
    demo/               three analysed clips
    data/benchmarks/    measured results
    scripts/            start, deploy and setup
    tests/              automated tests

## Setup

You need Linux or WSL2, an NVIDIA card with 8 GB, conda and Node 20 or newer.

    conda create -n soccer python=3.11
    conda activate soccer
    scripts/setup_env.sh
    pip install -r requirements.txt
    npm install --prefix frontend
    cp .env.example .env

Put the relay address and token in `.env`. The detector weights go in
`runs/detect/soccernet/weights/best.pt`. Build the fast version once for your card:

    python scripts/build_fast_detector.py runs/detect/soccernet/weights/best.pt

## Run

    scripts/start_system.sh            # plays the demo clip
    scripts/start_system.sh --field    # at the ground: camera is chosen on the Live page

Open http://localhost:5173.

The first time:

1. **Setup > Flash a vest**: plug the vest in by USB, choose the Wi-Fi, flash.
2. **Vest > Vest check**: all three bars green, then lay the vest on each of its six sides.
3. **Squad**: add the player, the vest number, weight and age.
4. **Vest > Mark pitch**: stand on the four corners, eight seconds each.
5. **Setup > Cameras**, then **Setup > Pitch**: connect a phone and tap the pitch marks.

After that, press Start on the Vest or the Live match page. A recorded match is added
under Matches. Tests with a player are marked under Vest > Field test, which works the
results out from the recorded readings.

## Relay

The vest sends to a small relay so it works from any Wi-Fi. The relay keeps data in
memory only.

    scripts/deploy_hostinger_relay.sh

## Vest wiring

| Part | ESP32-S3 pins |
|---|---|
| MPU-6050 (I2C) | SDA 4, SCL 5 |
| AD8232 ECG | OUT 2, LO+ 11, LO- 12 |
| NEO-6M GPS | TX to 16, RX to 17 |
| Battery divider | 1 |

## Tests

    PYTHONPATH=.:backend/src python -m pytest -q tests
    npm run lint --prefix frontend
    PYTHONPATH=backend/src:. python scripts/e2e_live.py

## Results

| | |
|---|---|
| Tracking on 49 SoccerNet test clips | HOTA 69.7, IDF1 86.4 |
| Live | 24.9 frames a second, 33 ms delay |
| Pitch mapping on an unseen match | 885 of 885 frames on the lines |
| Vest | all samples in 60 s, 0.26 s delay |
| Injury model, unseen athletes | AUC 0.642 |

Every number comes from a script in `evaluation/` or `training/` and is saved in
`data/benchmarks/`.

## Data

[SoccerNet-Tracking](https://github.com/SoccerNet/sn-tracking),
[StatsBomb open data](https://github.com/statsbomb/open-data),
[SoccerMon](https://zenodo.org/records/10033832) and the runner injury set of
[Lövdal et al.](https://doi.org/10.34894/UWU9PV). They are not part of this
repository and keep their own licences.

## Team

Siddartha Nepal, Raghav Agrawal, Bibek Kumar Thagunna, Suyogya Sedhai, Om Narayan Yadav.
Mentor: Dr. Saif Nalband.
