"""Train the danger-level model on past official bulletins and test it honestly.

Training: winters before the last complete one. Test: the last complete winter,
which the model never saw. The scores are written to data/metrics.json and
shown in the app.
"""
from __future__ import annotations

import datetime as dt
import json
import pickle

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

from . import features, sources

MODEL = sources.ROOT / "data" / "model.pkl"
METRICS = sources.ROOT / "data" / "metrics.json"
CAUTION = 0.40      # call level k when the chance of "k or higher" reaches this


def fit(X, y):
    m = HistGradientBoostingClassifier(max_iter=350, learning_rate=0.06, max_leaf_nodes=24,
                                       l2_regularization=1.0, min_samples_leaf=40, random_state=7)
    return m.fit(X, y)


def decide(model, X) -> tuple[np.ndarray, np.ndarray]:
    """Cautious level and full probabilities over levels 1..5."""
    p = np.zeros((len(X), 5))
    raw = model.predict_proba(X)
    for j, c in enumerate(model.classes_):
        p[:, int(c) - 1] = raw[:, j]
    at_least = np.cumsum(p[:, ::-1], axis=1)[:, ::-1]          # P(level >= k)
    level = (at_least >= CAUTION).sum(axis=1)
    return np.clip(level, 1, 5), p


def scores(pred, y) -> dict:
    pred, y = np.asarray(pred), np.asarray(y)
    return {"exact": round(float((pred == y).mean()), 3),
            "within_one": round(float((np.abs(pred - y) <= 1).mean()), 3),
            "too_low": round(float((pred < y).mean()), 3),
            "too_high": round(float((pred > y).mean()), 3), "n": int(len(y))}


def chain_test(model, X, y, meta, max_lead=4) -> dict:
    """Start from a known official level, then forecast 1..4 days on using weather only.
    Compared with assuming the level simply stays as it is."""
    n_w = len(features.NAMES)
    by = {}
    for i, (_y, rid, d) in enumerate(meta):
        by.setdefault(rid, {})[d] = i
    starts, rows = [], []
    for rid, days in by.items():
        for d0, i0 in days.items():
            r = [days.get(d0 + dt.timedelta(days=k)) for k in range(1, max_lead + 1)]
            if None not in r:
                starts.append(i0)
                rows.append(r)
    starts, rows = np.array(starts), np.array(rows)
    prev = y[starts].astype(float)
    hist = [prev]
    out = {}
    for k in range(1, max_lead + 1):                      # all start days at once, one lead at a time
        x = X[rows[:, k - 1]].copy()
        x[:, n_w], x[:, n_w + 1] = prev, np.max(hist[-3:], axis=0)
        if k > 1:
            x[:, n_w + 2] = np.nan                         # no bulletin tendency exists that far ahead
            x[:, n_w + 3:] = X[rows[:, 0]][:, n_w + 3:]    # problems as last known
        lvl, p = decide(model, x)
        prev = (p * np.arange(1, 6)).sum(axis=1)
        hist.append(prev)
        truth = y[rows[:, k - 1]]
        out[str(k)] = {"model": scores(lvl, truth), "stays_the_same": scores(y[starts], truth)}
    return out


def main(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    stats = features.load_stats(sources.regions())
    X, y, meta = features.training_table(stats, today)
    years = np.array([m[0] for m in meta])
    this = today.year if today.month >= 11 else today.year - 1
    test_year = this - 1
    tr, te = years < test_year, years == test_year
    n_w = len(features.NAMES)

    model = fit(X[tr], y[tr])
    weather_only = fit(X[tr][:, :n_w], y[tr])
    pred, proba = decide(model, X[te])
    plain = proba.argmax(axis=1) + 1
    pred_w, _ = decide(weather_only, X[te][:, :n_w])
    prev = X[te][:, n_w]
    has_prev = ~np.isnan(prev)
    changed = has_prev & (prev != y[te])
    common = int(np.bincount(y[tr]).argmax())
    metrics = {
        "trained_on": f"winters {sources.FIRST_WINTER}/{sources.FIRST_WINTER + 1 - 2000} to {test_year - 1}/{test_year - 2000}",
        "tested_on": f"winter {test_year}/{test_year + 1 - 2000}",
        "train_rows": int(tr.sum()), "test_rows": int(te.sum()),
        "next_day": {"model": scores(pred, y[te]),
                     "model_without_caution": scores(plain, y[te]),
                     "weather_only_model": scores(pred_w, y[te]),
                     "stays_the_same": scores(prev[has_prev], y[te][has_prev]),
                     "always_most_common": scores(np.full(te.sum(), common), y[te])},
        "days_when_level_changed": {"share": round(float(changed.mean()), 3),
                                    "model": scores(pred[changed], y[te][changed])},
        "by_lead_day": chain_test(model, X[te], y[te], [m for m, k in zip(meta, te) if k]),
        "level_mix_test": {str(k): int((y[te] == k).sum()) for k in range(1, 6)},
        "caution_rule": CAUTION,
    }
    final = fit(X, y)                                          # the model in use learns from every winter
    MODEL.write_bytes(pickle.dumps({"model": final, "names": features.NAMES + features.LAGS}))
    metrics["final_model_rows"] = int(len(y))
    METRICS.write_text(json.dumps(metrics, indent=1))
    return metrics


if __name__ == "__main__":
    print(json.dumps(main(), indent=1))
