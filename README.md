# Model files

Downloaded by `scripts/get_models.py` on the main branch.

| File | What it is | Trained on |
|---|---|---|
| detector.pt | YOLOv8m, players, goalkeepers, referees, ball | SoccerNet-Tracking |
| reid.pt | ResNet-18, appearance of a player | SoccerNet-Tracking |
| jersey.pt | ResNet-18, jersey number over a track | SoccerNet jersey set |
| path.pt | LSTM, short path prediction | SoccerNet-Tracking |
| futsal.mp4, futsal_annotated.mp4 | demo clip | La Vinotinto Media, Wikimedia Commons, public domain |

The detector was trained with Ultralytics YOLO, licence AGPL-3.0.
SoccerNet data is for research use.
