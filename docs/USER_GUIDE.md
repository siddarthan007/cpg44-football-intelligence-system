# User guide

Touchline has two ways of working. Both run on one laptop in a browser.

| | Vest training | Match with camera and vest |
|---|---|---|
| Needs | one vest | a camera (a phone is enough), a vest if worn |
| Shows | location, speed, heart, load, efforts, injury indicator | all players and the ball, calls, physical report, 3D |
| Page | Vest | Live match, Matches |

![Home](images/home.jpg)

## Start

```bash
conda activate soccer
scripts/start_system.sh --headless
```

Open `http://localhost:5173`. The small chips at the top of Home show what is ready:
camera, pitch, kits, squad, vest.

## Once, before the first session

1. **Squad.** Press + on a line of the pitch and add a player: number, vest, weight,
   age. Weight is needed for energy and age for heart zones. Nothing is guessed.
2. **Vest.** Setup, Flash a vest: connect by USB, choose the Wi-Fi, flash. Then Vest
   check: lay the vest on its six sides, one after the other.
3. **Pitch for the vest.** Vest, Mark pitch: stand on each corner for eight seconds.
4. **Camera.** Setup, Camera position: is the picture steady, sharp and wide enough.
   Setup, Pitch: choose the size, then tap four to eight marks on the picture.

![Pitch size and marks](images/pitch.jpg)

5. **Kits.** Setup, Kits: pick a shirt of each side from the picture.

## Vest training

Press **Start session** on the Vest page. The map shows the path by speed. The dials
show speed, power, intensity and heart rate, the bars time in zones and the strength
of accelerations and braking. Press **Finish** and rate the effort from 0 to 10.

![Vest page](images/vest.jpg)

The injury indicator needs saved sessions. Pull the bars of a day to see what a
planned session would change. It is an indicator, not a diagnosis.

![Injury indicator](images/risk.jpg)

## Live match

Choose the camera and the ground and press **Start**. The board shows the players,
the chip on the picture the ball's speed. When a vest is on, the panel **Camera and
vest together** shows one player: the speed seen by the camera, the speed of the vest
and the two joined, with heart rate, intensity, body load and efforts. The link turns
solid when the wearer has been found.

![Live match](images/live.jpg)

## Review of a match

Matches, **Add footage**: drop the recording, choose the ground, press Analyse. The
bar under the video shows who had the ball and how hard each side ran. Marks above it
are passes, balls won, shots and sprints. Yellow marks wait for your decision.

![Match review](images/review.jpg)

| Tab | What it tells |
|---|---|
| Coaching | few calls, each with place, number of moments and strength |
| Plan | shape with and without the ball, space given up, best pass |
| Physical | distance, speed zones, efforts, comparison of players |
| Shots | ball speed, where shots came from |
| To check | events the program is not sure of |

![Shots and ball speed](images/shots.jpg)

![Three-dimensional replay](images/replay3d.jpg)

## If something is missing

| You see | Do |
|---|---|
| The vest is off | switch it on, wait for the light |
| Looking for satellites | go under open sky for a minute |
| pads off | press the electrodes on, clean the skin |
| Motion sensor not working | check the four wires of the motion board |
| not calibrated | Setup, Pitch |
| Positions stop for a moment | the pitch lines are not visible; they return by themselves |
