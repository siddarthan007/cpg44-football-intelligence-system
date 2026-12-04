# Touchline

Capstone project CPG 2026-44, Thapar Institute of Engineering and Technology, Patiala.

Touchline follows a football team with one camera and reads each player's effort from a
sensor vest. The camera part finds every player and the ball and places them on the pitch in
metres. The vest (ESP32-S3 with GPS, motion sensor and chest ECG) gives speed, heart rate and
load. The system finds who is wearing the vest by comparing how they move.

## Install

You need Linux or WSL2, conda, Node 20 or newer, and an NVIDIA card (8 GB) for live video.

    git clone https://github.com/siddarthan007/cpg44-football-intelligence-system.git
    cd cpg44-football-intelligence-system
    conda create -n soccer python=3.11 -y
    conda activate soccer
    scripts/setup.sh

`setup.sh` installs everything and downloads the models (about 145 MB) and a demo clip.
If the download stops, run `python scripts/get_models.py` again.

## Run

| What | Command |
|---|---|
| Demo, no vest needed | `scripts/start_system.sh --demo` |
| At the ground, with the vest | `scripts/start_system.sh --field` |
| A recorded video, played as live | `scripts/start_system.sh --video path/to/match.mp4 --loop --headless` |

Open http://localhost:5173. Stop everything with Ctrl+C in the same window.

## Play a recorded video as a live match

1. Start with `scripts/start_system.sh --field` and open **Live match**.
2. Press **Use a recorded video** and choose the file (mp4, mov, mkv, avi or webm).
3. Pick the ground if it is marked (for positions in metres), then press **Start**.

The video goes through the same steps as a camera and starts again at the end. To analyse a
finished match instead, use **Matches > Add footage**.

## Use the vest

The first time:

1. Copy `.env.example` to `.env` and fill in the relay address and token.
2. **Setup > Flash a vest**: plug the vest in by USB, type the 2.4 GHz Wi-Fi name and
   password (a phone hotspot works), press Flash.
3. **Squad**: add the player, the vest number, weight and age.
4. **Vest > Mark pitch**: stand on each of the four corners for eight seconds.

Every session: switch on the hotspot, then the vest, and wait outside for GPS. Open
**Vest > Start session** (training) or **Live match** (with a camera). Press **Finish** at the end.

## Vest circuit

Every module runs on the 3.3 V line from the TPS63020 (cell, TP4056 charger, switch, TPS63020).

| Module | Pins | ESP32-S3 |
|---|---|---|
| GY-87 (MPU-6050) | SDA, SCL | GPIO 4, GPIO 5 |
| NEO-6M GPS | TX, RX | GPIO 16, GPIO 17 |
| AD8232 ECG | OUTPUT, LO+, LO- | GPIO 2, GPIO 11, GPIO 12 |
| Battery level | middle of two 100 k resistors | GPIO 1 |

Never wear the electrodes while the vest is plugged into a charger or a laptop.

## If something goes wrong

| Problem | What to do |
|---|---|
| The vest does not appear | Same Wi-Fi as the laptop, 2.4 GHz; switch the vest off and on |
| Heart rate shows a dash | Press the three pads on firmly and push the ECG plug in |
| Speed stays at zero | Give the GPS a minute under open sky |
| Players sit off the map | Mark the pitch again, or redo Setup > Pitch |
| Model files are missing | `python scripts/get_models.py` |

## Folders

    firmware/           vest program (ESP32-S3)
    soccer_analytics/   detection, tracking, pitch, ball, tactics, vest processing
    backend/            API for the dashboard, and the relay
    frontend/           dashboard (React, TypeScript)
    training/, evaluation/   model training and accuracy scripts
    demo/               three analysed clips
    scripts/            setup, start and tools
    tests/              automated tests

## Tests

    PYTHONPATH=.:backend/src python -m pytest -q tests
    npm run lint --prefix frontend

## Credits

Team: Siddartha Nepal, Raghav Agrawal, Bibek Kumar Thagunna, Suyogya Sedhai, Om Narayan Yadav.
Mentor: Dr. Saif Nalband.

Data: [SoccerNet-Tracking](https://github.com/SoccerNet/sn-tracking),
[StatsBomb open data](https://github.com/statsbomb/open-data),
[SoccerMon](https://zenodo.org/records/10033832) and
[Lövdal et al.](https://doi.org/10.34894/UWU9PV), each under its own licence and not part of
this repository. Demo clip by La Vinotinto Media (Wikimedia Commons, public domain).
