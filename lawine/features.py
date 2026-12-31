"""Turn a winter of daily weather into the numbers the danger model reads."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np

from . import snowsim, sources, terrain

NAMES = ["hn1", "hn1_prev", "hn3", "hn7", "rain1", "rain3", "tmax", "tmean", "tmin", "dt1", "dt3", "tmax3",
         "wind", "wind3", "gust", "drift3", "rad", "thaw3", "pack", "pack_change3", "days_since_snow",
         "season_snow", "day_of_winter", "ref_m", "lat", "lon",
         "sd", "sd_change1", "sd_change3"] + snowsim.NAMES
GROUPS = {"modelled snow depth": ["sd", "sd_change1", "sd_change3"],
          "snow-layer simulation": snowsim.NAMES,
          "station snow depth": ["st_depth", "st_change1", "st_change3", "st_temp", "st_alt"],
          "station wind and temperature": ["hi_wind", "hi_gust", "hi_gust3", "hi_tmax", "hi_tmin", "hi_warming",
                                           "hi_alt"],
          "yesterday's bulletin": ["prev_level", "prev_max3", "prev_tendency", "prev_old_snow", "prev_wet", "prev_fresh"]}
LAGS = ["prev_level", "prev_max3", "prev_tendency", "prev_old_snow", "prev_wet", "prev_fresh",
        "st_depth", "st_change1", "st_change3", "st_temp", "st_alt",
        "hi_wind", "hi_gust", "hi_gust3", "hi_tmax", "hi_tmin", "hi_warming", "hi_alt"]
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


def weather_features(daily: dict, ref_m: float, lat: float, lon: float,
                     snow: dict | None = None) -> tuple[list[dt.date], np.ndarray]:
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
    by_day = dict(zip(snow["time"], snow["sd"])) if snow else {}
    sd = np.array([np.nan if by_day.get(str(d)) is None else by_day[str(d)] for d in days], float)
    back = lambda a, k: np.concatenate([np.full(k, np.nan), a[:-k]])
    cols += [sd, sd - back(sd, 1), sd - back(sd, 3)]
    doy = np.array([d.timetuple().tm_yday for d in days], float)
    sim = snowsim.run(tmean, tmin, tmax, hn, rain, wind, rad, doy)
    cols += [sim[:, j] for j in range(sim.shape[1])]
    return days, np.column_stack(cols)


def nearest_stations(stats: dict[str, dict], stations: list[dict], k=3, within_km=40.0) -> dict[str, list[dict]]:
    """Up to three measuring stations closest to each region's centre."""
    out = {}
    for rid, st in stats.items():
        d = [(float(np.hypot((s["lat"] - st["lat"]) * 111.3, (s["lon"] - st["lon"]) * 76.0)), s) for s in stations]
        out[rid] = [s for dist, s in sorted(d, key=lambda x: x[0])[:k] if dist <= within_km]
    return out


def high_stations(stats: dict[str, dict], stations: list[dict], k=3, within_km=50.0, min_alt=1400.0):
    """Up to three stations at 1400 m or higher near each region: where wind and cold are felt."""
    return nearest_stations(stats, [s for s in stations if s["alt"] >= min_alt], k, within_km)


def weather_lags(near: list[dict], tables: dict[str, dict], day: dt.date) -> list[float]:
    """Measured wind and temperature at the high stations, as known on `day`:
    mean wind, strongest gust that day and over three days (km/h), warmest, coldest,
    warming against the day before, and the stations' mean height."""
    wind, gust, gust3, tmax, tmin, warm, alt = [], [], [], [], [], [], []
    d0, d1, d2 = (str(day - dt.timedelta(days=k)) for k in (0, 1, 2))
    for s in near:
        t = tables.get(s["id"])
        if not t:
            continue
        used = False
        for key, out in (("wind", wind), ("gust", gust), ("tmax", tmax), ("tmin", tmin)):
            if t[key].get(d0) is not None:
                out.append(t[key][d0])
                used = True
        g = [t["gust"].get(d) for d in (d0, d1, d2) if t["gust"].get(d) is not None]
        if g:
            gust3.append(max(g))
        if t["t"].get(d0) is not None and t["t"].get(d1) is not None:
            warm.append(t["t"][d0] - t["t"][d1])
        if used:
            alt.append(s["alt"])
    mean = lambda a: float(np.mean(a)) if a else np.nan
    return [mean(wind), max(gust) if gust else np.nan, max(gust3) if gust3 else np.nan, mean(tmax), mean(tmin),
            mean(warm), mean(alt)]


def station_lags(near: list[dict], tables: dict[str, dict], day: dt.date) -> list[float]:
    """Measured snow depth, its 1- and 3-day change, temperature and station height, as known on `day`."""
    depth, c1, c3, temp, alt = [], [], [], [], []
    for s in near:
        t = tables.get(s["id"])
        if not t:
            continue
        v = [t["sd"].get(str(day - dt.timedelta(days=k))) for k in (0, 1, 3)]
        if v[0] is None:
            continue
        depth.append(v[0])
        alt.append(s["alt"])
        if v[1] is not None:
            c1.append(v[0] - v[1])
        if v[2] is not None:
            c3.append(v[0] - v[2])
        if t["t"].get(str(day)) is not None:
            temp.append(t["t"][str(day)])
    mean = lambda a: float(np.mean(a)) if a else np.nan
    return [mean(depth), mean(c1), mean(c3), mean(temp), mean(alt)]


def station_tables(year: int) -> dict[str, dict]:
    path = sources.CACHE / "stations" / f"hist2-{year}.json"
    if not path.exists():
        return {}
    return {sid: {k: dict(zip(v["time"], v[k])) for k in ("sd", "t", "tmax", "tmin", "wind", "gust")}
            for sid, v in json.loads(path.read_text()).items()}


def snow_table(year: int) -> dict[str, dict]:
    path = sources.CACHE / "weather" / f"snow-{year}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def training_table(stats: dict[str, dict], today: dt.date):
    """Rows (features, official level) for every region-day with weather and a bulletin."""
    X, y, meta = [], [], []
    for year in range(sources.FIRST_WINTER, today.year + 1):
        path = sources.CACHE / "weather" / f"hist-{year}.json"
        if not path.exists():
            continue
        weather = json.loads(path.read_text())
        days = sources.winter_days(year, today)
        snow, tables = snow_table(year), station_tables(year)
        near = nearest_stations(stats, sources.stations())
        high = high_stations(stats, sources.stations())
        recs = {d: sources.day_bulletins(d, today) for d in days}
        levels = {d: {r: rec["level"] for r, rec in v.items()} for d, v in recs.items()}
        for rid, daily in weather.items():
            if rid not in stats:
                continue
            st = stats[rid]
            fdays, F = weather_features(daily, st["ref_m"], st["lat"], st["lon"], snow.get(rid))
            lv = np.array([levels.get(d, {}).get(rid, np.nan) for d in fdays], float)
            for i, d in enumerate(fdays):
                if np.isnan(lv[i]) or i < 5:
                    continue
                last3 = lv[max(0, i - 3):i]
                lag = [lv[i - 1], np.nanmax(last3) if (~np.isnan(last3)).any() else np.nan]
                lag += bulletin_lags(recs.get(fdays[i - 1], {}).get(rid))
                lag += station_lags(near[rid], tables, fdays[i - 1])
                lag += weather_lags(high[rid], tables, fdays[i - 1])
                X.append(np.concatenate([F[i], lag]))
                y.append(int(lv[i]))
                meta.append((year, rid, d))
    return np.array(X), np.array(y), meta


def load_stats(regions: list[dict]) -> dict[str, dict]:
    path = sources.CACHE / "region_stats.json"
    if path.exists():
        return json.loads(path.read_text())
    out = {f["properties"]["id"]: terrain.region_stats(f) for f in regions}
    sources.save(path, json.dumps(out).encode())
    return out


def join_series(old: dict, new: dict) -> dict:
    """Old days up to where the new ones start, then the new ones."""
    keep = [i for i, t in enumerate(old["time"]) if t < new["time"][0]]
    return {k: [old[k][i] for i in keep] + list(new[k]) for k in new}


def _top_up(prefix: str, fetch, wanted, year: int, end: dt.date) -> None:
    """Add the missing days to the running winter's file instead of downloading it all again.
    The last three days are fetched afresh, since late readings can still change them."""
    path, tail = (sources.CACHE / f"{prefix}-{k}.json" for k in (year, "tail"))
    have = json.loads(path.read_text()) if path.exists() else {}
    if not have:
        return
    last = min(v["time"][-1] for v in have.values())
    if last >= str(end):
        return
    tail.unlink(missing_ok=True)
    try:
        new = fetch("tail", wanted, dt.date.fromisoformat(last) - dt.timedelta(days=2), end)
    except RuntimeError as e:                          # the live forecast also holds the last three days
        print(f"kept {path.name} as it was: {e}", flush=True)
        return
    sources.save(path, json.dumps({k: join_series(v, new[k]) for k, v in have.items() if k in new}).encode())
    tail.unlink(missing_ok=True)


def fetch_history(stats: dict[str, dict], today: dt.date, first: int = sources.FIRST_WINTER) -> None:
    """Daily weather, modelled snow depth and station measurements, every winter from `first` on."""
    ids = sorted(stats)
    pts = {r: (stats[r]["lat"], stats[r]["lon"], stats[r]["ref_m"]) for r in ids}
    sids = sorted({s["id"] for pick in (nearest_stations, high_stations)
                   for near in pick(stats, sources.stations()).values() for s in near})
    this = today.year if today.month >= 11 else today.year - 1
    for year in range(first, this + 1):
        end = min(dt.date(year + 1, 5, 5), today - dt.timedelta(days=1))
        start = dt.date(year, 10, 15)
        if year == this:
            _top_up("weather/hist", sources.weather_history, pts, year, end)
            _top_up("weather/snow", sources.snow_history, pts, year, end)
            _top_up("stations/hist2", sources.station_history, sids, year, end)
        sources.weather_history(str(year), pts, start, end)
        sources.snow_history(str(year), pts, start, end)
        sources.station_history(str(year), sids, start, end)
        print("history", year, len(pts), "regions", len(sids), "stations", flush=True)


if __name__ == "__main__":
    fetch_history(load_stats(sources.regions()), dt.date.today())
