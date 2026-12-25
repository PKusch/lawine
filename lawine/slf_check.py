"""Does a real snow simulation help? A check on SLF's published research data.

SLF (Davos) published the data behind its own danger-level model: 23 winters
of weather measured at Swiss mountain stations, snow layers simulated with
their SNOWPACK model, and the danger level forecast for each station and day
(Perez-Guillen et al., 2022, doi:10.16904/envidat.330).

This script trains the same kind of model as Lawine on that data, once with
weather only and once with the simulated snow layers added, and compares the
two on the winters SLF set aside for testing.

    python -m lawine.slf_check
"""
from __future__ import annotations

import csv
import datetime as dt
import json

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

from . import sources, train

URL = ("https://www.envidat.ch/dataset/54d7dc19-e70c-4998-bfb6-caffe41c83e6/resource/"
       "11c8a22e-3e76-4f1f-8880-17ebf6525e9a/download/data_rf1_forecast.csv")
FILE = sources.CACHE / "slf" / "data_rf1_forecast.csv"
OUT = sources.ROOT / "data" / "slf_check.json"

# What a weather station measures, plus plain snow amounts.
WEATHER = ["TA", "RH", "VW", "VW_drift", "DW", "ISWR", "ILWR", "OSWR", "TSS_meas", "HS_meas",
           "HN24", "HN72_24", "HN24_7d", "elevation_station"]
# What only the snow simulation knows: layers, weak layers, stability, energy and water inside the snow.
SIMULATION = ["Qs", "Ql", "TSG", "Qg0", "Qr", "OLWR", "LWR_net", "Qw", "pAlbedo", "ISWR_h", "ISWR_diff", "ISWR_dir",
              "TSS_mod", "T_bottom", "MS_Snow", "HS_mod", "hoar_size", "wind_trans24", "wind_trans24_7d",
              "wind_trans24_3d", "SWE", "MS_water", "MS_Wind", "MS_Rain", "MS_SN_Runoff", "MS_Sublimation", "MS_Evap",
              "TS0", "TS1", "TS2", "Sclass2", "zSd_mean", "Sd", "zSn", "Sn", "zSs", "Ss", "zS4", "S4", "zS5", "S5",
              "pwl_100", "pwl_100_15", "base_pwl", "ssi_pwl", "sk38_pwl", "sn38_pwl", "ccl_pwl", "ssi_pwl_100",
              "sk38_pwl_100", "sn38_pwl_100", "ccl_pwl_100", "Pen_depth", "min_ccl_pen"]
# The stability numbers alone (weak layers and how easily they break).
STABILITY = ["pwl_100", "pwl_100_15", "base_pwl", "ssi_pwl", "sk38_pwl", "sn38_pwl", "ccl_pwl", "ssi_pwl_100",
             "sk38_pwl_100", "sn38_pwl_100", "ccl_pwl_100", "Pen_depth", "min_ccl_pen", "Sn", "Ss", "S4", "S5"]


def load():
    """Read the CSV into arrays, and add yesterday's level at the same station."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    sources.cached(FILE, lambda: sources.http(URL, timeout=600))
    cols = WEATHER + SIMULATION
    X, y, is_test, key = [], [], [], []
    with FILE.open(newline="") as fh:
        for row in csv.DictReader(fh):
            if not row["dangerLevel"]:
                continue
            X.append([float(row[c]) if row[c] not in ("", "nan") else np.nan for c in cols])
            y.append(int(float(row["dangerLevel"])))
            is_test.append(row["set"] == "test")
            key.append((row["station_code"], dt.date.fromisoformat(row["datum"][:10])))
    X, y, is_test = np.array(X), np.array(y), np.array(is_test)
    level = dict(zip(key, y))
    one = dt.timedelta(days=1)
    prev = np.array([level.get((s, d - one), np.nan) for s, d in key], float)
    return X, y, is_test, prev, cols, key


def _fit(X, y):
    return HistGradientBoostingClassifier(random_state=7, **train.SETTINGS).fit(X, y)


def run() -> dict:
    X, y, te, prev, cols, key = load()
    tr = ~te
    pick = lambda names: [cols.index(c) for c in names]
    sets = {"weather only": pick(WEATHER),
            "weather + stability numbers": pick(WEATHER + STABILITY),
            "weather + full snow simulation": pick(WEATHER + SIMULATION)}
    out = {"source": "doi:10.16904/envidat.330", "rows_train": int(tr.sum()), "rows_test": int(te.sum()),
           "stations": len({k[0] for k in key}),
           "winters": f"{min(k[1] for k in key).year}/{min(k[1] for k in key).year + 1 - 1900} to "
                      f"{max(k[1] for k in key).year - 1}/{max(k[1] for k in key).year - 2000}",
           "test_winters": sorted({(d.year if d.month >= 8 else d.year - 1) for (s, d), t in zip(key, te) if t}),
           "level_only": {}, "with_yesterday": {}}

    # 1) SLF's own set-up: predict the level from the day's data, not told yesterday's level
    for name, idx in sets.items():
        pred = _fit(X[tr][:, idx], y[tr]).predict(X[te][:, idx])
        out["level_only"][name] = train.scores(pred, y[te])

    # 2) Lawine's set-up: start from yesterday's level and predict the change
    known = ~np.isnan(prev)
    ktr, kte = tr & known, te & known
    change = np.clip(y - np.nan_to_num(prev, nan=0), -1, 1).astype(int)
    out["with_yesterday"]["same as yesterday"] = train.scores(prev[kte], y[kte])
    for name, idx in sets.items():
        Xp = np.column_stack([X[:, idx], prev])
        m = _fit(Xp[ktr], change[ktr])
        raw = m.predict_proba(Xp[kte])
        col = {int(c): j for j, c in enumerate(m.classes_)}
        up, down = raw[:, col[1]], raw[:, col[-1]]
        pred = prev[kte].astype(int)
        pred[(up >= train.RAISE) & (up >= down)] += 1
        pred[(down >= train.LOWER) & (down > up)] -= 1
        res = train.scores(np.clip(pred, 1, 5), y[kte])
        moved = y[kte] != prev[kte]
        res["caught_changes"] = round(float((np.clip(pred, 1, 5)[moved] == y[kte][moved]).mean()), 3)
        out["with_yesterday"][name] = res
    out["share_of_days_level_changed"] = round(float((y[kte] != prev[kte]).mean()), 3)
    OUT.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
