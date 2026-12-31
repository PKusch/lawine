"""Daily update: fetch today's data, run the model, write the files the web page reads.

    python -m lawine.build            # refresh the forecast
    python -m lawine.build --train    # retrain first (once a season is enough)
    python -m lawine.build --light    # no old winters, no training: what the daily job on GitHub runs
"""
from __future__ import annotations

import datetime as dt
import json
import pickle
import re
import sys
from collections import Counter

import numpy as np
import shapely
from shapely.geometry import mapping, shape

from . import features, physics, snowsim, sources, starter, terrain, train

WEB = sources.ROOT / "web" / "data"
RECORD = sources.ROOT / "data" / "outlook_record.json"
ACCIDENTS = sources.ROOT / "data" / "accident_check.json"
DAYS = 5
LEVEL_WEIGHT = {1: 0.25, 2: 0.5, 3: 1.0, 4: 2.0, 5: 4.0}   # danger roughly doubles per level
LEVEL_NAME = {1: "low", 2: "moderate", 3: "considerable", 4: "high", 5: "very high"}
HOURS = list(range(24))


class NoBulletins(Exception):
    """Outside the season there is nothing to show, and inventing levels would mislead."""


def merged_daily(hist: dict | None, fc: dict) -> dict:
    """Past days from the stored-forecast archive, today onwards from the live forecast."""
    if not hist:
        return fc
    first = fc["time"][0]
    keep = [i for i, t in enumerate(hist["time"]) if t < first]
    return {k: [hist[k][i] for i in keep] + list(fc[k]) for k in fc}


HALVES = {"earlier": slice(0, 12), "later": slice(12, 24)}       # morning and afternoon


def in_half(items: list[dict], half: str) -> list[dict]:
    """Ratings or problems that count in this half of the day."""
    return [x for x in items if x.get("period", "all_day") in ("all_day", half)]


def half_levels(official: dict | None) -> list[int] | None:
    """[morning, afternoon] level when the bulletin gives two different ones, else None."""
    if not official:
        return None
    am, pm = (max((r["level"] for r in in_half(official["ratings"], h)), default=0) for h in HALVES)
    return [am, pm] if am and pm and am != pm else None


def page_ratings(official: dict | None) -> list[dict]:
    """The bulletin's own levels by height and part of the day, for the page to show."""
    return [{k: r[k] for k in ("level", "lower", "upper", "period")} for r in (official or {}).get("ratings", [])]


def band_levels(level: int, official: dict | None, ref_m: float) -> np.ndarray:
    """Danger level per height band."""
    out = np.full(len(terrain.BANDS), float(level))
    if official:
        out[:] = 0
        for r in official["ratings"]:
            lo, hi = physics._bound(r["lower"], 0), physics._bound(r["upper"], 9999)
            for i, b in enumerate(terrain.BANDS):
                if lo <= b < hi or (lo == 0 and hi == 9999):
                    out[i] = max(out[i], r["level"])
        out[out == 0] = official["level"]
    else:
        low = np.array(terrain.BANDS) < ref_m - 500
        out[low] = np.maximum(1, out[low] - 1)
    return out


def day_field(sub: dict, official: dict | None, old: np.ndarray, level: int, ref_m: float) -> np.ndarray:
    """Danger per hour, height band and direction. A bulletin that rates the morning and the
    afternoon differently is followed half by half."""
    def weighted(rec, hours):
        part = {k: v[hours] for k, v in sub.items()}
        bl = band_levels(rec["level"] if rec else level, rec, ref_m)
        return physics.combine(part, rec, old) * np.array([LEVEL_WEIGHT[int(v)] for v in bl])[None, :, None]

    if not official or len(sub["new_snow"]) != 24:
        return weighted(official, slice(None))
    out = []
    for half, hours in HALVES.items():
        ratings = in_half(official["ratings"], half) or official["ratings"]
        out.append(weighted(dict(official, ratings=ratings, level=max(r["level"] for r in ratings),
                                 problems=in_half(official["problems"], half)), hours))
    return np.concatenate(out)


def level_on(bulletins: dict, day: dt.date, rid: str) -> int | None:
    """The official level of a region on a day, or None if it was not rated."""
    return bulletins.get(day, {}).get(rid, {}).get("level")


def one_spelling(areas: list[str]) -> dict[str, str]:
    """{spelling: most used spelling} for ski areas written in two ways, such as with and without a hyphen."""
    groups: dict[str, Counter] = {}
    for a in areas:
        groups.setdefault(re.sub(r"[\W_]+", "", a.lower()), Counter())[a] += 1
    return {a: c.most_common(1)[0][0] for c in groups.values() for a in c}


def run_name(name: str) -> str:
    """A bare number such as "7" or "2a" becomes "Piste 7"; several names in one field are split by a slash."""
    parts = [x.strip() for x in name.split(";") if x.strip()]
    name = " / ".join(dict.fromkeys(parts)) or name
    return f"Piste {name}" if re.fullmatch(r"[A-Z]?\d{1,3}[a-zA-Z]?", name) else name


def rated_regions(bulletins: dict) -> set[str]:
    """Regions a warning service has rated in the last few days. The others (low foothills) get no level:
    making one up would look like a rating nobody gave."""
    return {rid for recs in bulletins.values() for rid in recs}


def describe(parts: dict[str, float], h: dict, sl: slice, official: dict | None, hi: np.ndarray) -> tuple[str, str]:
    """Main problem of the day and one plain sentence on why."""
    if official and official["problems"]:
        main = official["problems"][0]["type"]
    else:
        main = max(parts, key=parts.get)
    hn = float(h["hn24"][sl][:, hi].max())
    wind = float(h["wind"][sl].max())
    bits = []
    if hn >= 5:
        bits.append(f"{hn:.0f} cm of new snow in 24 h")
    if wind >= 35:
        wd = terrain.ASPECTS[int(terrain.aspect_index(h["wdir"][sl][int(h['wind'][sl].argmax())]))]
        bits.append(f"{wd} wind up to {wind:.0f} km/h")
    if float(h["rain24"][sl][:, hi].max()) >= 3:
        bits.append("rain on the snow")
    t = float(h["temp"][sl][:, hi].max())
    if t >= 3 and not bits:
        bits.append(f"thaw, up to {t:.0f} °C on the slopes")
    return main, ", ".join(bits) if bits else "little new load from the weather"


def run(today: dt.date | None = None, retrain: bool = False, light: bool = False) -> dict:
    today = today or dt.date.today()
    this = today.year if today.month >= 11 else today.year - 1
    if light:
        starter.unpack(starter.parts())
    regs = sources.regions()
    stats = features.load_stats(regs)
    ter = terrain.build(regs)
    features.fetch_history(stats, today, first=this if light else sources.FIRST_WINTER)
    if not light:
        sources.fetch_bulletin_history(today)
    if light and not train.MODEL.exists():
        raise SystemExit("no trained model in data/starter: run python -m lawine.starter on a machine that has one")
    if retrain or not train.MODEL.exists():
        train.main(today)
    model = pickle.loads(train.MODEL.read_bytes())["model"]
    metrics = json.loads(train.METRICS.read_text())

    pts = {r: (s["lat"], s["lon"], s["ref_m"]) for r, s in stats.items()}
    fc = sources.weather_forecast(pts)
    hist_path = sources.CACHE / "weather" / f"hist-{this}.json"
    hist = json.loads(hist_path.read_text()) if hist_path.exists() else {}

    snow_hist, tables = features.snow_table(this), features.station_tables(this)
    near = features.nearest_stations(stats, sources.stations())
    high = features.high_stations(stats, sources.stations())
    dates = [today + dt.timedelta(days=k) for k in range(DAYS)]
    bulletins = {d: sources.day_bulletins(d, today) for d in
                 [today - dt.timedelta(days=k) for k in (3, 2, 1)] + dates[:2]}
    names: dict[str, str] = {}
    for d in sorted(bulletins):
        for rid, rec in bulletins[d].items():
            names[rid] = rec["name"]

    n_w = len(features.NAMES)
    sim0 = features.NAMES.index(snowsim.NAMES[0])
    region_out, fields, levels_by_region = [], {}, {}
    rated = rated_regions(bulletins)
    if not rated:
        raise NoBulletins("no warning service has published a bulletin in the last days (out of season?)")
    for f in regs:
        rid = f["properties"]["id"]
        st = stats[rid]
        if rid not in fc or rid not in rated:
            continue
        daily = merged_daily(hist.get(rid), fc[rid]["daily"])
        live = sources.noon_depth(fc[rid]["hourly"])
        past = snow_hist.get(rid, {"time": [], "sd": []})
        keep = [i for i, t in enumerate(past["time"]) if t < live["time"][0]] if live["time"] else []
        snow = {"time": [past["time"][i] for i in keep] + live["time"], "sd": [past["sd"][i] for i in keep] + live["sd"]}
        fdays, F = features.weather_features(daily, st["ref_m"], st["lat"], st["lon"], snow)
        yesterday = today - dt.timedelta(days=1)                                      # latest readings
        measured = features.station_lags(near[rid], tables, yesterday) + features.weather_lags(high[rid], tables, yesterday)
        row = {d: i for i, d in enumerate(fdays)}
        h = physics.hourly_hazard(fc[rid]["hourly"], st["ref_m"], st["max_m"])
        hour_day = [t.date() for t in h["times"]]

        known = [bulletins[d][rid]["level"] for d in sorted(bulletins) if d < today and rid in bulletins[d]]
        trail = [float(x) for x in known[-3:]]
        last_official = next((bulletins[d][rid] for d in sorted(bulletins, reverse=True) if rid in bulletins[d]), None)
        old = physics.problem_mask(last_official["problems"], ("persistent_weak_layers", "gliding_snow")) \
            if last_official else np.zeros((len(terrain.BANDS), 8))

        days_out = []
        for k, d in enumerate(dates):
            official = bulletins.get(d, {}).get(rid)
            before = bulletins.get(d - dt.timedelta(days=1), {}).get(rid)
            extra = features.bulletin_lags(before)
            if not before and last_official:                                  # problems as last known, no tendency
                extra = [np.nan] + features.bulletin_lags(last_official)[1:]
            x = np.concatenate([F[row[d]], [trail[-1] if trail else np.nan, max(trail[-3:]) if trail else np.nan],
                                extra, measured])
            m_level, p = train.decide(model, x[None, :])
            m_level, p = int(m_level[0]), p[0]
            level = official["level"] if official else m_level
            trail.append(float(official["level"]) if official else float((p * np.arange(1, 6)).sum()))

            sl_idx = [i for i, hd in enumerate(hour_day) if hd == d]
            sl = slice(sl_idx[0], sl_idx[-1] + 1)
            sub = {key: h[key][sl] for key in ("new_snow", "wind_slab", "wet_snow")}
            old_k = 0.6 * old * (0.94 ** max(0, k - 1))
            hi = h["bands_present"] & (np.array(terrain.BANDS) >= st["ref_m"] - 750)   # where avalanches start
            if not hi.any():
                hi = h["bands_present"]
            field = day_field(sub, official, old_k, level, st["ref_m"])       # hour x band x aspect
            field[:, ~h["bands_present"], :] = 0
            fields[(rid, k)] = field

            curve = field[:, hi, :].mean(axis=(1, 2))
            parts = {key: float(sub[key][:, hi, :].mean(axis=2).max()) for key in sub}
            parts["old_snow"] = float(old_k[hi].mean())
            main, why = describe(parts, h, sl, official, hi)
            peak_h = int(curve.argmax())
            asp = field[peak_h].max(axis=0)
            band = field[peak_h].max(axis=1)
            days_out.append({
                "level": level, "source": "official" if official else "model", "model_level": m_level,
                "halves": half_levels(official),
                "ratings": page_ratings(official),
                "trend": official["tendency"] if official else None,
                "curve": [round(float(v), 2) for v in curve],
                "window": physics.window(curve, HOURS), "main": main, "why": why,
                "aspects": [round(float(v / (asp.max() or 1)), 2) for v in asp],
                "bands": [round(float(v / (band.max() or 1)), 2) for v in band],
                "sim": snowsim.describe(F[row[d], sim0:sim0 + len(snowsim.NAMES)]),
                "highlights": official["highlights"] if official else "",
                "published": official["published"] if official else None,
                "problems": [{"type": p_["type"], "aspects": p_["aspects"], "lower": p_["lower"], "upper": p_["upper"],
                              "period": p_["period"]}
                             for p_ in (official["problems"] if official else [])],
            })
        levels_by_region[rid] = [d_["level"] for d_ in days_out]
        prov = f["properties"]["province"]
        region_out.append({"id": rid, "name": names.get(rid, rid), "province": sources.PROVINCES[prov],
                           "max_m": st["max_m"], "lat": st["lat"], "lon": st["lon"],
                           "provider": (last_official or {}).get("provider", ""),
                           "website": (last_official or {}).get("website", ""),
                           "yesterday": level_on(bulletins, today - dt.timedelta(days=1), rid), "days": days_out})

    def score(item, scale):
        hist_ = np.array(item["hist"])
        out = []
        for k in range(DAYS):
            fld = fields.get((item["region"], k))
            if fld is None or hist_.sum() == 0:
                out.append({"i": 0, "w": None})
                continue
            e = (fld * hist_[None, :, :]).sum(axis=(1, 2))                   # per hour
            idx = min(100.0, 100.0 * np.log1p(e.max()) / np.log1p(scale))
            out.append({"i": int(round(idx)), "w": physics.window(e, HOURS)})
        return out

    area = one_spelling([p["area"] for p in ter["pistes"] if p["area"]])
    pistes = []
    for p in ter["pistes"]:
        if p["region"] not in levels_by_region:
            continue
        pistes.append({"n": run_name(p["name"]), "a": area.get(p["area"], p["area"]), "r": p["region"], "lat": p["lat"], "lon": p["lon"],
                       "top": p["top_m"], "bot": p["bottom_m"], "len": p["length_m"], "ha": p["steep_above_ha"],
                       "route": p.get("route", False), "d": score(p, 400.0)})
    peaks = []
    for p in ter["peaks"]:
        if p["region"] not in levels_by_region or not (p["known"] or p["ele_m"] >= 2500):
            continue
        peaks.append({"n": p["name"], "r": p["region"], "lat": round(p["lat"], 5), "lon": round(p["lon"], 5), "ele": p["ele_m"],
                      "ha": p["steep_ha"], "d": score(p, 800.0)})

    geo = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": f["properties"]["id"]},
         "geometry": mapping(shapely.set_precision(shape(f["geometry"]).simplify(0.003), 0.0001))}
        for f in regs]}

    out = {"generated": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
           "weather_made": sources.forecast_made().isoformat(timespec="minutes"),
           "dates": [str(d) for d in dates], "bands": terrain.BANDS, "aspects": terrain.ASPECTS,
           "level_names": LEVEL_NAME, "regions": region_out, "pistes": pistes, "peaks": peaks, "metrics": metrics,
           "record": json.loads(RECORD.read_text()) if RECORD.exists() else None,
           "accidents": json.loads(ACCIDENTS.read_text()) if ACCIDENTS.exists() else None}
    sources.save(WEB / "regions.geojson", json.dumps(geo, separators=(",", ":")).encode())
    sources.save(WEB / "forecast.json", json.dumps(out, separators=(",", ":")).encode())
    return out


def options(argv: list[str]) -> dict[str, bool]:
    """--train and --light. A mistyped option stops here instead of being ignored."""
    wrong = [a for a in argv if a not in ("--train", "--light")]
    if wrong:
        raise SystemExit(f"unknown option {wrong[0]}. Use: python -m lawine.build [--train] [--light]")
    return {"retrain": "--train" in argv, "light": "--light" in argv}


if __name__ == "__main__":
    try:
        o = run(**options(sys.argv[1:]))
    except NoBulletins as e:
        print(f"nothing written: {e}")
        sys.exit(0)
    print(f"{len(o['regions'])} regions, {len(o['pistes'])} pistes, {len(o['peaks'])} peaks for {o['dates'][0]}")
