"""Do the slope and time-of-day pictures match real avalanche accidents?

Austria's avalanche services record accidents at lawis.at, with the place, the
height, the direction the slope faced and the time. This script rebuilds the
app's hour-by-hour picture for each of those days and asks two questions:

  slope  did the app put more danger on the slope that slid than on the slopes
         where other accidents happened?
  hour   was the danger curve higher at the hour of the accident than at the
         hours of other accidents?

Comparing with other accidents, not with all slopes and hours, matters: people
ski certain slopes at certain hours, and that habit alone would look like skill.
A score of 50% is a coin toss, 100% is perfect.

    python -m lawine.accident_check
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import shapely
from shapely.geometry import shape

from . import build, features, physics, sources, terrain

LIST = "https://lawis.at/lawis_api/v2_3/incident/"
OUT = sources.ROOT / "data" / "accident_check.json"
AUSTRIA = 1
LEAD_IN = 3                       # days of weather before the accident, as in the live forecast


def accidents(raw: list[dict], first: str = "2022-11-01") -> list[dict]:
    """Austrian accidents with a usable place, height and slope direction."""
    out = []
    for x in raw:
        if x.get("country_id") != AUSTRIA or x["datum"] < first or not x.get("elevation") or not x.get("latitude"):
            continue
        if not 1 <= (x.get("aspect_id") or 0) <= 8:              # 1 = north, clockwise to 8 = north-west; 9 = not given
            continue
        when = dt.datetime.fromisoformat(x["datum"])
        out.append({"day": when.date(), "hour": when.hour if x.get("valid_time") and when.hour else None,
                    "aspect": x["aspect_id"] - 1, "band": int(terrain.band_index(x["elevation"])),
                    "lat": x["latitude"], "lon": x["longitude"]})
    return out


def better_than_others(mine: float, others: np.ndarray) -> float:
    """Share of the other values that mine beats; a tie counts half."""
    return float(((mine > others) + 0.5 * (mine == others)).mean())


def summary(shares: list[float], days: list, rng_seed: int = 7) -> dict:
    """Average share, with a 95% range from redrawing whole days (accidents cluster on bad days)."""
    a, days = np.array(shares), np.array([str(d) for d in days])
    names = np.unique(days)
    groups = [a[days == d] for d in names]
    rng = np.random.default_rng(rng_seed)
    means = [np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))]).mean() for _ in range(2000)]
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"score": round(float(a.mean()), 3), "low": round(float(lo), 3), "high": round(float(hi), 3), "n": len(a)}


def picture(hourly: dict, st: dict, official: dict | None, last: dict | None) -> dict | None:
    """The app's danger field for one region and day, and its parts."""
    if len(hourly["time"]) != 24 * (LEAD_IN + 1):
        return None
    h = physics.hourly_hazard(hourly, st["ref_m"], st["max_m"])
    sub = {k: h[k][-24:] for k in ("new_snow", "wind_slab", "wet_snow")}
    old = 0.6 * physics.problem_mask((last or {}).get("problems", []), ("persistent_weak_layers", "gliding_snow"))
    level = (official or last or {"level": 2})["level"]
    weather = physics.combine(sub, None, np.zeros_like(old))
    full = build.day_field(sub, official, old, level, st["ref_m"])
    flat = np.zeros((24, len(terrain.BANDS), 8))
    if official:                                                 # the bulletin's own slopes, without any weather
        zero = {k: np.zeros_like(v) for k, v in sub.items()}
        flat = build.day_field(zero, official, old * 0, level, st["ref_m"])
    high = h["bands_present"] & (np.array(terrain.BANDS) >= st["ref_m"] - 750)
    return {"app": full, "weather only": weather, "bulletin only": flat, "high": high if high.any() else h["bands_present"]}


def run() -> dict:
    raw = json.loads(sources.cached(sources.CACHE / "accidents.json", lambda: sources.http(LIST), max_age_h=24 * 7))
    regs = sources.regions()
    stats = features.load_stats(regs)
    tree = shapely.STRtree([shape(f["geometry"]) for f in regs])
    cases = []
    for a in accidents(raw):
        hit = tree.query(shapely.Point(a["lon"], a["lat"]), predicate="within")
        if len(hit) and (a["day"].month >= 11 or a["day"].month <= 4):
            cases.append(dict(a, region=regs[int(hit[0])]["properties"]["id"]))
    slopes = [(c["band"], c["aspect"]) for c in cases]
    hours = np.array([c["hour"] for c in cases if c["hour"] is not None])

    out = {"slope": {}, "hour": {}}
    got = {k: [] for k in ("app", "weather only", "bulletin only")}
    got_hour, days, hour_days = [], [], []
    need: dict = {}
    for c in cases:
        need.setdefault(c["day"], {})[c["region"]] = tuple(stats[c["region"]][k] for k in ("lat", "lon", "ref_m"))
    weather = sources.hourly_past(need, LEAD_IN)
    for c in cases:
        recs = [sources.day_bulletins(c["day"] - dt.timedelta(days=k)).get(c["region"]) for k in (0, 1, 2, 3)]
        pic = picture(weather[f"{c['day']} {c['region']}"], stats[c["region"]], recs[0], next((r for r in recs if r), None))
        if pic is None or recs[0] is None:
            continue
        at = c["hour"] if c["hour"] is not None else 12
        for k in got:
            f = pic[k][at]
            got[k].append(better_than_others(f[c["band"], c["aspect"]], np.array([f[s] for s in slopes])))
        days.append(c["day"])
        if c["hour"] is not None:
            curve = pic["app"][:, pic["high"], :].mean(axis=(1, 2))
            got_hour.append(better_than_others(curve[c["hour"]], curve[hours]))
            hour_days.append(c["day"])
    out["slope"] = {k: summary(v, days) for k, v in got.items()}
    out["hour"] = {"app": summary(got_hour, hour_days)}
    out["from"], out["to"] = str(min(days)), str(max(days))
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
