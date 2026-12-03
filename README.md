# Touchline

Capstone project CPG 2026-44, Thapar Institute of Engineering and Technology, Patiala.

Touchline tracks football players with one camera and joins the result with data from a
sensor vest. The camera part follows all players and the ball and gives their positions in
metres. The vest (ESP32-S3 with GPS, accelerometer, gyroscope and chest ECG) measures the
speed, heart rate and load of one player. The system finds the player who wears the vest by
comparing the movement in both recordings.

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

## Vest circuit

The battery goes through the charger and the switch to a converter that gives a steady
3.3 V. Every sensor runs on that 3.3 V.

```mermaid
flowchart LR
    BAT["Li-Po cell<br/>3.7 V, 3000 mAh"] --> CHG["TP4056<br/>charger, protection"] --> SW["Switch"] --> REG["TPS63020<br/>3.3 V"]
    REG -->|3.3 V| ESP["ESP32-S3"]
    SW -->|"two 100 k resistors, GPIO 1"| ESP
    IMU["GY-87 (MPU-6050)<br/>motion"] <-->|"SDA 4, SCL 5"| ESP
    GPS["NEO-6M<br/>GPS"] <-->|"TX to 16, RX to 17"| ESP
    PADS["3 chest electrodes"] --> ECG["AD8232<br/>ECG"] -->|"OUT 2, LO+ 11, LO- 12"| ESP
    ESP -->|Wi-Fi| RELAY["Relay"]
```

| Part | Pin | Connect to |
|---|---|---|
| TP4056 | B+, B- | battery |
| TP4056 | OUT+ | switch, then TPS63020 VIN |
| TP4056 | OUT- | ground |
| TPS63020 | VOUT | 3.3 V line (470 uF and 100 nF to ground near the ESP32) |
| ESP32-S3 | 3V3, GND | 3.3 V line, ground |
| GY-87 | VCC_IN, GND | 3.3 V line, ground |
| GY-87 | SDA, SCL | GPIO 4, GPIO 5 |
| NEO-6M | VCC, GND | 3.3 V line, ground |
| NEO-6M | TX, RX | GPIO 16, GPIO 17 (RX through 1 k) |
| AD8232 | 3.3v, SDN | 3.3 V line through 10 ohm (10 uF and 100 nF to ground) |
| AD8232 | GND | ground |
| AD8232 | OUTPUT, LO+, LO- | GPIO 2, GPIO 11, GPIO 12 |
| Battery level | middle of two 100 k resistors, from the switch to ground | GPIO 1 |

Measure the 3.3 V line before plugging in any module. Never wear the electrodes while the
vest is connected to a charger or a laptop.

## Run it

You need Linux or WSL2, Python 3.11 (conda), Node 20 or newer, and for live video an
NVIDIA card with 8 GB.

    git clone https://github.com/siddarthan007/cpg44-football-intelligence-system.git
    cd cpg44-football-intelligence-system
    conda create -n soccer python=3.11 -y
    conda activate soccer
    scripts/setup.sh

`setup.sh` installs the packages and downloads the trained models (about 145 MB) and a demo
clip. If the download is interrupted, run `python scripts/get_models.py` again.

    scripts/start_system.sh --demo

Open http://localhost:5173. The demo needs no vest. Stop with Ctrl+C in the same window.

Optional, for more speed on an NVIDIA card, once for each computer:

    pip install tensorrt onnx
    python scripts/build_fast_detector.py

## Use it with the vest

Put the relay address and token in `.env`, then:

    scripts/start_system.sh --field

First time:

1. **Setup > Flash a vest**: plug the vest in by USB, type the Wi-Fi name and password
   (2.4 GHz, a phone hotspot works), press Flash.
2. Unplug the vest and switch it on. **Vest > Vest check**: the three bars should be full.
   Lay the vest on each of its six sides for a few seconds.
3. **Squad**: add the player with vest number, weight and age.
4. **Vest > Mark pitch**: stand on the four corners, eight seconds each.
5. **Setup > Cameras**: pair a phone. **Setup > Pitch**: tap the pitch marks on the picture.

Every time:

1. Switch on the hotspot, then the vest. Wait outside until GPS has 6 satellites.
2. **Vest > Start session**, or **Live match**, choose camera and ground, Start.
3. Press **Finish** and rate the effort.
4. A recorded match is added under **Matches > Add footage**.

Tests with a player are started and stopped under **Vest > Field test**. The same page draws
the result graphs and takes a picture of every page. A live match keeps its video, pictures
and speeds in `data/live_sessions/`. Set `CPG44_KEEP_VIDEO=0` in `.env` to keep no video.

| Problem | What to do |
|---|---|
| No vest heard from | hotspot on, 2.4 GHz, switch the vest off and on |
| GPS is not steady | move away from walls and trees, antenna up |
| Pads off | clean the skin, push the plug in, new electrodes |
| Motion sensor not found | check 3.3 V, GND, SDA 4, SCL 5 |
| Phone video is slow | put phone and laptop on the same hotspot |
| Model files are missing | `python scripts/get_models.py` |

## Deploy the relay

The vest sends to a small relay, so it works from any Wi-Fi. It keeps data in memory only.
On the server:

    cd /opt/cpg44
    git checkout main
    git pull
    scripts/deploy_hostinger_relay.sh

The first run needs the token: `CPG44_RELAY_TOKEN=... scripts/deploy_hostinger_relay.sh`.
It must be the same token as in `.env` on the laptop. Check with `curl https://<host>/health`.
The vest is flashed again only when `firmware/` changed.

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
repository and keep their own licences. The trained models are
under the tag [models-v1](https://github.com/siddarthan007/cpg44-football-intelligence-system/tree/models-v1). The demo clip is by La Vinotinto Media (Wikimedia Commons, public domain).

## Team

Siddartha Nepal, Raghav Agrawal, Bibek Kumar Thagunna, Suyogya Sedhai, Om Narayan Yadav.
Mentor: Dr. Saif Nalband.
