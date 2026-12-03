"""Compile the detector for this graphics card (TensorRT, half precision).

    python scripts/build_fast_detector.py runs/detect/soccernet/weights/best.pt

Run once per machine: the result works only on the card and driver it was made
on, so it is not stored with the project.
"""

import sys
from pathlib import Path

from ultralytics import YOLO


def main() -> int:
    weights = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/detect/soccernet/weights/best.pt")
    out = YOLO(str(weights)).export(format="engine", imgsz=(736, 1280), half=True, device=0, simplify=False, workspace=2)
    for extra in (weights.with_suffix(".onnx"), weights.with_name(weights.stem + ".fp16.onnx")):
        extra.unlink(missing_ok=True)          # steps on the way to the engine
    print("ready:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
