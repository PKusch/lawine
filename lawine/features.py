"""Turn a winter of daily weather into the numbers the danger model reads."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np

from . import sources, terrain

NAMES = ["hn1", "hn1_prev", "hn3", "hn7", "rain1", "rain3", "tmax", "tmean", "tmin", "dt1", "dt3", "tmax3",
         "wind", "wind3", "gust", "drift3", "rad", "thaw3", "pack", "pack_change3", "days_since_snow",
         "season_snow", "day_of_winter", "ref_m", "lat", "lon"]
LAGS = ["prev_level", "prev_max3", "prev_tendency", "prev_old_snow", "prev_wet", "prev_fresh"]
TENDENCY = {"decreasing": -1.0, "steady": 0.0, "increasing": 1.0}


def bulletin_lags(rec: dict | None) -> list[float]:
    """What yesterday's bulletin said beyond its level: its tendency and its problems."""
    if not rec:
        return [np.nan, np.nan, np.nan, np.nan]
    kinds = {p["type"] for p in rec["problems"]}
    return [TENDENCY.get(rec.get("tendency"), np.nan),
            float(bool(kinds & {"persistent_weak_layers"})),
            float(bool(kinds & {"wet_snow", "gliding_snow"})),
            float(bool(kinds & {"new_snow", "wind_slab"}))]


def _roll(a: np.ndarray, n: int, fn=np.sum) -> np.ndarray:
    out = np.empty_like(a)
    for i in range(len(a)):
        out[i] = fn(a[max(0, i - n + 1):i + 1])
    return out


def _clean(v) -> np.ndarray:
    a = np.array([np.nan if x is None else x for x in v], dtype=float)
    if np.isnan(a).all():
        return np.zeros_like(a)
    idx = np.arange(len(a))
    ok = ~np.isnan(a)
    return np.interp(idx, idx[ok], a[ok])


def weather_features(daily: dict, ref_m: float, lat: float, lon: float) -> tuple[list[dt.date], np.ndarray]:
    """One row of features per day of a daily weather series (must start in autumn)."""
    days = [dt.date.fromisoformat(t) for t in daily["time"]]
    hn = _clean(daily["snowfall_sum"])
    rain = _clean(daily["rain_sum"])
    tmax, tmin, tmean = (_clean(daily[k]) for k in
                         ("temperature_2m_max", "temperature_2m_min", "temperature_2m_mean"))
    wind, gust = _clean(daily["wind_speed_10m_max"]), _clean(daily["wind_gusts_10m_max"])
    rad = _clean(daily["shortwave_radiation_sum"])
    n = len(days)

    prev = lambda a: np.concatenate([[a[0]], a[:-1]])
    hn3, hn7 = _roll(hn, 3), _roll(hn, 7)
    loose = np.minimum(1.0, prev(hn3) / 10.0 + hn / 10.0)          # is there snow the wind can move?
    blow = np.clip((wind - 20.0) / 20.0, 0, 2) * loose
    drift3 = blow + 0.6 * prev(blow) + 0.3 * prev(prev(blow))

    pack = np.zeros(n)                                             # rough snow depth, cm
    since = np.zeros(n)
    p, s = 0.0, 30.0
    for i in range(n):
        p = p * 0.985 + hn[i] * 0.7 - 0.45 * max(0.0, tmean[i]) - 0.15 * rain[i]
        p = max(p, 0.0)
        pack[i] = p
        s = 0.0 if hn[i] >= 15 else s + 1
        since[i] = s
    start = dt.date(days[0].year if days[0].month >= 7 else days[0].year - 1, 11, 1)
    cols = [hn, prev(hn), hn3, hn7, rain, _roll(rain, 3), tmax, tmean, tmin, tmean - prev(tmean),
            tmean - _roll(prev(tmean), 3, np.mean), _roll(tmax, 3, np.max), wind, _roll(wind, 3, np.max), gust,
            drift3, rad, _roll(np.maximum(tmean, 0), 3), pack, pack - np.concatenate([pack[:3], pack[:-3]]),
            since, np.cumsum(hn), np.array([(d - start).days for d in days], float),
            np.full(n, ref_m), np.full(n, lat), np.full(n, lon)]
    return days, np.column_stack(cols)


def training_table(stats: dict[str, dict], today: dt.date):
    """Rows (features, official level) for every region-day with weather and a bulletin."""
    X, y, meta = [], [], []
    for year in range(sources.FIRST_WINTER, today.year + 1):
        path = sources.CACHE / "weather" / f"hist-{year}.json"
        if not path.exists():
            continue
        weather = json.loads(path.read_text())
        days = sources.winter_days(year, today)
        recs = {d: sources.day_bulletins(d, today) for d in days}
        levels = {d: {r: rec["level"] for r, rec in v.items()} for d, v in recs.items()}
        for rid, daily in weather.items():
            if rid not in stats:
                continue
            st = stats[rid]
            fdays, F = weather_features(daily, st["ref_m"], st["lat"], st["lon"])
            lv = np.array([levels.get(d, {}).get(rid, np.nan) for d in fdays], float)
            for i, d in enumerate(fdays):
                if np.isnan(lv[i]) or i < 5:
                    continue
                last3 = lv[max(0, i - 3):i]
                lag = [lv[i - 1], np.nanmax(last3) if (~np.isnan(last3)).any() else np.nan]
                lag += bulletin_lags(recs.get(fdays[i - 1], {}).get(rid))
                X.append(np.concatenate([F[i], lag]))
                y.append(int(lv[i]))
                meta.append((year, rid, d))
    return np.array(X), np.array(y), meta


def load_stats(regions: list[dict]) -> dict[str, dict]:
    path = sources.CACHE / "region_stats.json"
    if path.exists():
        return json.loads(path.read_text())
    out = {f["properties"]["id"]: terrain.region_stats(f) for f in regions}
    path.write_text(json.dumps(out))
    return out


def fetch_history(stats: dict[str, dict], today: dt.date) -> None:
    """Weather for past winters (every second region, to stay inside the free
    weather service's limits) and for all regions this winter."""
    ids = sorted(stats)
    this = today.year if today.month >= 11 else today.year - 1
    for year in range(sources.FIRST_WINTER, this + 1):
        use = ids if year == this else ids[::2]
        pts = {r: (stats[r]["lat"], stats[r]["lon"], stats[r]["ref_m"]) for r in use}
        end = min(dt.date(year + 1, 5, 5), today - dt.timedelta(days=1))
        key = str(year)
        path = sources.CACHE / "weather" / f"hist-{key}.json"
        if year == this and path.exists():
            have = json.loads(path.read_text())
            last = next(iter(have.values()))["time"][-1] if have else ""
            if last < str(end):
                path.unlink()                                      # refresh the running winter
        sources.weather_history(key, pts, dt.date(year, 10, 15), end)
        print("weather", year, len(pts), flush=True)


if __name__ == "__main__":
    fetch_history(load_stats(sources.regions()), dt.date.today())
