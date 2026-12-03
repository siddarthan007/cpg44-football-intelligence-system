"""Download the model files and the demo clip, and check that they arrived whole.

    python scripts/get_models.py            # everything
    python scripts/get_models.py --no-demo  # only the models

An interrupted download continues where it stopped. A file that is already there is kept.
"""

import argparse
import hashlib
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://github.com/siddarthan007/cpg44-football-intelligence-system/raw/models-v1/"
FILES = [
    ("detector.pt", "runs/detect/soccernet/weights/best.pt", "bbaa808a9377bcd5b4a6e0fe9d2b8eed10985be0729ee82b9b3393d02427a7e8"),
    ("reid.pt", "runs/reid/soccer_reid_r18.pt", "d2f20e397506cf9999ecb14b1f6f3c8db210577961bc47eaa1b913abf91276e3"),
    ("jersey.pt", "models/jersey_mil_r18.pt", "fc7041049c44bbe86303269fcfb3684085ba00a0c916d91eafdb4230e864fe5f"),
    ("path.pt", "runs/trajectory/traj_lstm.pt", "50cb4ba5b9b9fe974e5b7e38320a5b2767bc28dbfbf4d10698d23417b70ad58c"),
    ("futsal.mp4", "demo/clips/futsal_wide.mp4", "23c54ace0d6ef81eb16675daeefad07b12804d3bef122e2b097b5ae93a77ba56"),
    ("futsal_annotated.mp4", "demo/analysis/futsal/annotated.mp4", "daed129a65326a1160d3c55fe0f71dfb074f8edc44e2a3f8d23f45dbb8562403"),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch(name: str, target: Path, digest: str) -> bool:
    if target.is_file():
        print(f"{name:22s} already there")
        return True
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    for attempt in range(8):
        have = part.stat().st_size if part.is_file() else 0
        req = urllib.request.Request(BASE + name, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=30) as r, part.open("ab" if r.status == 206 else "wb") as f:
                total = int(r.headers.get("Content-Length") or 0) + (have if r.status == 206 else 0)
                while chunk := r.read(1 << 18):
                    f.write(chunk)
                    print(f"\r{name:22s} {f.tell() / 1e6:6.1f} of {total / 1e6:.1f} MB", end="", flush=True)
        except urllib.error.HTTPError as exc:
            if exc.code == 416:
                pass                              # the part file is already complete
            elif exc.code in (401, 403, 404):
                print(f"{name}: not found on the server ({exc.code})")
                return False
        except (OSError, TimeoutError) as exc:
            print(f"\n{name}: {exc}, trying again")
            time.sleep(2 + attempt)
            continue
        if sha256(part) == digest:
            part.replace(target)
            print(f"\r{name:22s} done" + " " * 24)
            return True
        if attempt and part.is_file():
            part.unlink()                         # complete but wrong: start again
    print(f"\n{name}: could not be downloaded")
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Download the model files and the demo clip.")
    ap.add_argument("--no-demo", action="store_true", help="leave the demo clip out")
    a = ap.parse_args()
    ok = [fetch(n, ROOT / t, d) for n, t, d in FILES if not (a.no_demo and n.endswith(".mp4"))]
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
