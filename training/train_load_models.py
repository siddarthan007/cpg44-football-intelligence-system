"""Train and test the injury and soreness models used by the vest dashboard.

Injury (runners, CC0): each row is seven days of training before a day that
either began an injury or did not. Tested on runners the model never saw
(10-fold, grouped by athlete). Features that look further back than the seven
days are deliberately left out: injury rows sit next to gaps in the log, so any
longer average gives the answer away (it lifted AUC from 0.62 to 0.77).

Soreness (footballers, CC BY 4.0): season 2020 trains, season 2021 tests.

    PYTHONPATH=. python training/train_load_models.py
"""

import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, roc_curve
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from soccer_analytics.sensors.load_model import RELATIVE, WEEK, relative_features, week_matrix

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "external"


def reliability(y, p, bins=10):
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    out = []
    for a, b in zip(edges, edges[1:]):
        q = (p >= a) & (p <= b)
        if q.sum():
            out.append({"predicted": round(float(p[q].mean()), 5), "observed": round(float(y[q].mean()), 5), "n": int(q.sum())})
    return out


def scores(y, p):
    f, t, _ = roc_curve(y, p)
    k = np.linspace(0, len(f) - 1, min(60, len(f))).astype(int)
    q = np.quantile(p, 0.8)
    return {"auc": round(float(roc_auc_score(y, p)), 3), "average_precision": round(float(average_precision_score(y, p)), 4),
            "brier": round(float(brier_score_loss(y, p)), 5), "events_in_top_fifth": round(float(y[p >= q].sum() / y.sum()), 3),
            "roc": [[round(float(a), 4), round(float(b), 4)] for a, b in zip(f[k], t[k])]}


def xgb():
    return XGBClassifier(n_estimators=120, max_depth=3, learning_rate=0.04, subsample=0.8, colsample_bytree=0.8,
                         min_child_weight=30, reg_lambda=20, n_jobs=4, random_state=0)


MODELS = {
    "logistic regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, C=0.1)),
    "random forest": lambda: RandomForestClassifier(300, min_samples_leaf=60, n_jobs=4, random_state=0),
    "gradient boosting": xgb,
}


def injury():
    d = pd.read_csv(DATA / "runners" / "day.csv")
    get = lambda b: np.stack([d[b if k == 0 else f"{b}.{k}"].to_numpy(float) for k in range(7)], 1)
    km, z34, z5, sp, ns, ex = (get(b) for b in ("total km", "km Z3-4", "km Z5-T1-T2", "km sprinting", "nr. sessions", "perceived exertion"))
    X = week_matrix(ns, km, z34 + z5, sp, np.clip(ex, 0, 1))
    y, g = d["injury"].to_numpy(), d["Athlete ID"].to_numpy()
    out = {"rows": len(y), "athletes": int(len(set(g))), "injuries": int(y.sum()), "base_rate": float(y.mean()),
           "base_brier": round(float(y.mean() * (1 - y.mean())), 5), "models": {}}
    kept = None
    for name, make in {**MODELS, "weekly distance only": MODELS["gradient boosting"]}.items():
        cols = [WEEK.index("km7")] if name == "weekly distance only" else list(range(len(WEEK)))
        p, fold = np.zeros(len(y)), []
        for tr, te in GroupKFold(10).split(X, y, g):
            p[te] = make().fit(X[tr][:, cols], y[tr]).predict_proba(X[te][:, cols])[:, 1]
            fold.append(roc_auc_score(y[te], p[te]))
        out["models"][name] = {**scores(y, p), "fold_auc_mean": round(float(np.mean(fold)), 3), "fold_auc_sd": round(float(np.std(fold)), 3)}
        if name == "gradient boosting":
            kept = p
    out["reliability"] = reliability(y, kept)
    out["quantiles"] = {f"p{int(q * 100):02d}": float(np.quantile(kept, q)) for q in (0.05, 0.5, 0.8, 0.99)}
    final = xgb().fit(X, y)
    b = final.get_booster()
    b.feature_names = WEEK
    b.save_model(str(ROOT / "models" / "injury_week.json"))
    gain = b.get_score(importance_type="gain")
    total = sum(gain.values())
    out["importance"] = {k: round(v / total, 3) for k, v in sorted(gain.items(), key=lambda kv: -kv[1])}
    return out


def soreness():
    read = lambda f: (lambda t: t.set_index(pd.to_datetime(t.iloc[:, 0], dayfirst=True)).iloc[:, 1:].astype(float))(pd.read_csv(DATA / "soccermon" / "subjective" / f))
    load, sore = read("training-load/daily_load.csv"), read("wellness/soreness.csv")
    rows = []
    for player in load.columns:
        x, s = load[player].to_numpy(), sore[player].to_numpy()
        for i in range(27, len(x) - 1):
            f = relative_features(x[i - 27:i + 1])
            past = s[:i + 1][~np.isnan(s[:i + 1])]
            if f is None or np.isnan(s[i + 1]) or len(past) < 14:
                continue
            worse = s[i + 1] <= past.mean() - max(past.std(ddof=1), 0.5)        # 1 sore ... 5 fresh, against own normal
            rows.append((load.index[i], *f, int(worse)))
    t = pd.DataFrame(rows, columns=["day", *RELATIVE, "y"])
    X, y, tr = t[RELATIVE].to_numpy(), t.y.to_numpy(), (t.day < "2021-01-01").to_numpy()
    out = {"rows_train": int(tr.sum()), "rows_test": int((~tr).sum()), "base_rate": round(float(y[tr].mean()), 4),
           "test_base_rate": round(float(y[~tr].mean()), 4), "base_brier": round(float(y[~tr].mean() * (1 - y[~tr].mean())), 5), "models": {}}
    for name, make in MODELS.items():
        p = make().fit(X[tr], y[tr]).predict_proba(X[~tr])[:, 1]
        out["models"][name] = scores(y[~tr], p)
        if name == "logistic regression":
            out["reliability"] = reliability(y[~tr], p)
    final = MODELS["logistic regression"]().fit(X, y)
    sc, lr = final[0], final[1]
    out.update(features=RELATIVE, mean=sc.mean_.tolist(), scale=sc.scale_.tolist(), coef=lr.coef_[0].tolist(), intercept=float(lr.intercept_[0]))
    return out


def main():
    res = {"injury": injury(), "soreness": soreness()}
    (ROOT / "data" / "benchmarks" / "load_models.json").write_text(json.dumps(res, indent=1))
    keep = {"injury": {k: res["injury"][k] for k in ("base_rate", "quantiles")},
            "soreness": {k: res["soreness"][k] for k in ("base_rate", "mean", "scale", "coef", "intercept")}}
    (ROOT / "models" / "load_models.json").write_text(json.dumps(keep, indent=1))
    for part in ("injury", "soreness"):
        print(part, {k: v for k, v in res[part].items() if k not in ("models", "reliability", "mean", "scale", "coef")})
        for n, m in res[part]["models"].items():
            print("  ", n, {k: v for k, v in m.items() if k != "roc"})


if __name__ == "__main__":
    main()
