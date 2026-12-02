"""Pass completion against pass length, fitted on open match data.

Data: StatsBomb open data, 28 matches of UEFA Euro 2024 (data/external/statsbomb,
fetched with data/external/fetch_statsbomb.sh). Open-play passes made without
pressure; set pieces are left out. The first 20 matches train the curve and the
last 8 test it. Writes models/pass_length.json, read by decision.py.

    PYTHONPATH=. python training/fit_pass_model.py
"""

import glob
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
SET_PIECES = {"Corner", "Throw-in", "Goal Kick", "Free Kick", "Kick Off"}
YARD = 0.9144


def load():
    length, done, match = [], [], []
    files = sorted(glob.glob(str(ROOT / "data/external/statsbomb/events/*.json")))
    for k, f in enumerate(files):
        for e in json.loads(Path(f).read_text()):
            if e["type"]["name"] != "Pass" or e.get("under_pressure"):
                continue
            p = e["pass"]
            if p.get("type", {}).get("name") in SET_PIECES:
                continue
            if p.get("outcome", {}).get("name") in ("Injury Clearance", "Unknown"):
                continue
            length.append(p["length"] * YARD)
            done.append("outcome" not in p)
            match.append(k)
    return np.array(length), np.array(done, int), np.array(match), len(files)


def design(x):
    return np.column_stack((x, x ** 2 / 100))


def main():
    x, y, m, n = load()
    keep = x >= 3                      # shorter "passes" are mostly touches under challenge
    x, y, m = x[keep], y[keep], m[keep]
    tr, te = m < 20, m >= 20
    c = LogisticRegression(C=1e6, max_iter=5000).fit(design(x[tr]), y[tr])
    p = c.predict_proba(design(x[te]))[:, 1]
    edges = [3, 10, 15, 20, 25, 30, 40, 60]
    bins = [{"from": a, "to": b, "n": int(q.sum()), "observed": round(float(y[q].mean()), 3),
             "model": round(float(c.predict_proba(design(x[q]))[:, 1].mean()), 3)}
            for a, b in zip(edges, edges[1:]) for q in [(x >= a) & (x < b) & te] if q.sum()]
    out = {"intercept": float(c.intercept_[0]), "length": float(c.coef_[0][0]), "length2_per_100": float(c.coef_[0][1]),
           "source": "StatsBomb open data, UEFA Euro 2024", "matches": n, "train_passes": int(tr.sum()),
           "test_passes": int(te.sum()), "test_auc": round(float(roc_auc_score(y[te], p)), 3),
           "test_brier": round(float(brier_score_loss(y[te], p)), 4),
           "base_brier": round(float(y[te].mean() * (1 - y[te].mean())), 4), "bins": bins}
    (ROOT / "models" / "pass_length.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
