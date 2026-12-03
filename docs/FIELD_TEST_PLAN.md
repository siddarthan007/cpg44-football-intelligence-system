# Field test plan

The vest has been tested on the bench and on recordings. This plan is for the test
with a person wearing it. Results go into Table "Field tests" of the report and into
the marked places of the slides. Nothing is estimated beforehand.

## Before

- The player agrees to take part and can stop at any time.
- Vest charged and on battery only. Never connected to a charger or a laptop by cable
  while the electrodes are on.
- Electrodes on clean, dry skin. Strap snug, GPS antenna facing the sky.
- Squad page: player, vest number, weight, age.
- Vest check page: every light green. Wait outside for a GPS fix.
- Pitch marked by walking its corners, or the aerial map used.

## Tests

| ID | Do | Compare with | Write down |
|---|---|---|---|
| FT-1 | vest still under open sky, 10 min | fixed point | time to first fix (s), scatter (m) |
| FT-2 | mark the pitch by its four corners | tape measure | length, width, corner error (m) |
| FT-3 | 30 m straight: walk, jog, run, sprint, five each | stopwatch over 30 m; camera | speed error (km/h), vest and camera |
| FT-4 | 2 min rest, 3 min warm-up, 5 min running, 3 min recovery | chest strap | error (bpm), share of time with a reading |
| FT-5 | 20 taps on the vest with a visible flash | video | vest to video offset, median and 95th percentile (ms) |
| FT-6 | 15 min small-sided game filmed, vest on one player | who wore it | found or not, time taken (s) |
| FT-7 | ten jumps beside a wall tape | tape | height error (cm) |
| FT-8 | full charge to empty, worn | clock | running time (h), gauge against it |
| FT-9 | coach uses live and review pages | task list | done or not, time, remarks |

## After

- Press Finish and rate the effort. The session is kept in `data/vest_sessions/`.
- Export the session and keep the raw log with the date and the player's initials.
- Put the photo, the plots and the values into `report/final/chapters/ch5.tex`
  (search for `tofill` and `figfill`) and run `report/final/build.sh`.
