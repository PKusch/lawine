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
RAISE = 0.60        # say "one level higher" only when the chance of a rise reaches this
LOWER = 0.65        # be a little slower to say "one level lower"
LEFT_OUT = ["lat", "lon", "day_of_winter", "season_snow"]   # these let the model memorise places and dates
# Measured wind and temperature at high stations: tested, made no difference, so the model does not read them.
TRIED = ["hi_wind", "hi_gust", "hi_gust3", "hi_tmax", "hi_tmin", "hi_warming", "hi_alt"]
SETTINGS = dict(max_iter=200, learning_rate=0.05, max_leaf_nodes=12, min_samples_leaf=200, l2_regularization=5.0)


class ChangeModel:
    """Predicts whether tomorrow's level goes down, stays or goes up from the last known level.

    Starting from "it stays the same" and asking only for the change is what a
    forecaster does, and it stops the model from inventing changes on quiet days.
    Rows with no known level fall back to a plain level model on weather alone.
    """

    def __init__(self, names: list[str], left_out: list[str] | None = None):
        self.names = names
        left_out = LEFT_OUT + TRIED if left_out is None else left_out
        self.keep = [i for i, n in enumerate(names) if n not in left_out]
        self.prev = names.index("prev_level")
        self.weather = [i for i in self.keep if names[i] in features.NAMES]

    def fit(self, X, y):
        known = ~np.isnan(X[:, self.prev])
        change = np.clip(y[known] - np.round(X[known, self.prev]), -1, 1).astype(int)
        self.change = HistGradientBoostingClassifier(random_state=7, **SETTINGS).fit(X[known][:, self.keep], change)
        self.level = HistGradientBoostingClassifier(random_state=7, **SETTINGS).fit(X[:, self.weather], y)
        return self

    def predict(self, X) -> tuple[np.ndarray, np.ndarray]:
        """Level (1..5) and the chance of each level, per row."""
        n = len(X)
        level, probs = np.zeros(n, int), np.zeros((n, 5))
        known = ~np.isnan(X[:, self.prev])
        if known.any():
            base = np.clip(np.round(X[known, self.prev]).astype(int), 1, 5)
            raw = self.change.predict_proba(X[known][:, self.keep])
            col = {int(c): j for j, c in enumerate(self.change.classes_)}
            down, same, up = (raw[:, col[k]] if k in col else np.zeros(len(base)) for k in (-1, 0, 1))
            out = base.copy()
            out[(up >= RAISE) & (up >= down)] += 1
            out[(down >= LOWER) & (down > up)] -= 1
            level[known] = np.clip(out, 1, 5)
            pk = np.zeros((len(base), 5))
            rows = np.arange(len(base))
            np.add.at(pk, (rows, np.clip(base - 2, 0, 4)), down)
            np.add.at(pk, (rows, base - 1), same)
            np.add.at(pk, (rows, np.clip(base, 0, 4)), up)
            probs[known] = pk
        if (~known).any():
            raw = self.level.predict_proba(X[~known][:, self.weather])
            pu = np.zeros((int((~known).sum()), 5))
            for j, c in enumerate(self.level.classes_):
                pu[:, int(c) - 1] = raw[:, j]
            probs[~known] = pu
            level[~known] = pu.argmax(axis=1) + 1
        return level, probs


def fit(X, y, names=None, left_out=None):
    return ChangeModel(names or features.NAMES + features.LAGS, left_out).fit(X, y)


def decide(model, X) -> tuple[np.ndarray, np.ndarray]:
    return model.predict(X)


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
            x[:, n_w + 3:] = X[rows[:, 0]][:, n_w + 3:]    # problems and station readings as last known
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
    pred, proba = decide(model, X[te])
    blind = X[te].copy()
    blind[:, n_w:] = np.nan                                  # as if no bulletin or station were known
    pred_w, _ = decide(model, blind)
    prev = X[te][:, n_w]
    has_prev = ~np.isnan(prev)
    changed = has_prev & (prev != y[te])
    common = int(np.bincount(y[tr]).argmax())
    metrics = {
        "trained_on": f"winters {sources.FIRST_WINTER}/{sources.FIRST_WINTER + 1 - 2000} to {test_year - 1}/{test_year - 2000}",
        "tested_on": f"winter {test_year}/{test_year + 1 - 2000}",
        "train_rows": int(tr.sum()), "test_rows": int(te.sum()),
        "next_day": {"model": scores(pred, y[te]),
                     "weather_only_model": scores(pred_w, y[te]),
                     "stays_the_same": scores(prev[has_prev], y[te][has_prev]),
                     "always_most_common": scores(np.full(te.sum(), common), y[te])},
        "days_when_level_changed": {"share": round(float(changed.mean()), 3),
                                    "model": scores(pred[changed], y[te][changed])},
        "by_lead_day": chain_test(model, X[te], y[te], [m for m, k in zip(meta, te) if k]),
        "level_mix_test": {str(k): int((y[te] == k).sum()) for k in range(1, 6)},
        "raise_at": RAISE, "lower_at": LOWER,
    }
    allnames = features.NAMES + features.LAGS
    metrics["without"] = {}
    for group, cols in features.GROUPS.items():              # how much each kind of input adds
        if "prev_level" in cols or set(cols) <= set(TRIED):
            continue                                           # covered by the weather-only row
        keep = [i for i, nm in enumerate(allnames) if nm not in cols]
        pr, _ = decide(fit(X[tr][:, keep], y[tr], [allnames[i] for i in keep]), X[te][:, keep])
        metrics["without"][group] = scores(pr, y[te])
    extra = fit(X[tr], y[tr], left_out=LEFT_OUT)             # the same model, also given the tried inputs
    pe, _ = decide(extra, X[te])
    metrics["tried_and_left_out"] = {"station wind and temperature": {
        "with": scores(pe, y[te]), "without": metrics["next_day"]["model"],
        "by_lead_day_with": {k: v["model"]["exact"] for k, v in
                             chain_test(extra, X[te], y[te], [m for m, k in zip(meta, te) if k]).items()}}}
    final = fit(X, y)                                          # the model in use learns from every winter
    metrics["share_of_days_model_calls_a_change"] = round(float((pred != np.round(X[te][:, n_w]))[has_prev].mean()), 3)
    metrics["final_model_rows"] = int(len(y))
    sources.save(MODEL, pickle.dumps({"model": final, "names": features.NAMES + features.LAGS}))   # both at the very end,
    sources.save(METRICS, json.dumps(metrics, indent=1).encode())                                 # so they always match
    return metrics


if __name__ == "__main__":
    from lawine import train as _saved_under_its_real_name      # so the saved model can be loaded elsewhere
    print(json.dumps(_saved_under_its_real_name.main(), indent=1))
