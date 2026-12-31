"""Download and cache every outside data source the app uses.

Sources (all free, no key):
  - Official avalanche bulletins of the seven Austrian warning services
    (static.avalanche.report, EAWS CAAML v6 JSON), winter 2022/23 onwards.
  - Warning-region outlines (regions.avalanches.org, EAWS).
  - Weather: Open-Meteo forecast and historical-forecast APIs.
  - Pistes, ski areas and peaks: OpenStreetMap through the Overpass API.
  - Terrain heights: Mapzen/AWS "terrarium" tiles.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"
UA = "lawine-avalanche-outlook/0.1"

PROVINCES = {
    "AT-02": "Kärnten", "AT-03": "Niederösterreich", "AT-04": "Oberösterreich",
    "AT-05": "Salzburg", "AT-06": "Steiermark", "AT-07": "Tirol", "AT-08": "Vorarlberg",
}
LEVELS = {"low": 1, "moderate": 2, "considerable": 3, "high": 4, "very_high": 5}
FIRST_WINTER = 2022  # region outlines changed on 2022-10-01


def http(url: str, data: bytes | None = None, timeout: int = 180, tries: int = 4) -> bytes | None:
    """GET/POST with retries. Returns None on 404."""
    why = ""
    for attempt in range(tries):
        req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            why = f"{e.code} {e.read(300).decode(errors='replace')}"
            if e.code in (400, 401, 405, 410, 414):          # our request is wrong: asking again cannot help
                raise RuntimeError(f"could not fetch {url[:120]}: {why}") from None
            wait = 65 if e.code == 429 else 5 * (attempt + 1)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            why = str(e)
            wait = 5 * (attempt + 1)
        if attempt == tries - 1:
            raise RuntimeError(f"could not fetch {url[:120]}: {why}")
        time.sleep(wait)
    return None


def save(path: Path, body: bytes) -> None:
    """Write a file whole or not at all, so a download cut off half way is never taken for a finished one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(body)
    part.replace(path)


def cached(path: Path, fetch, max_age_h: float | None = None) -> bytes | None:
    """Return the file's bytes, fetching it first when missing or too old."""
    if path.exists():
        fresh = max_age_h is None or (time.time() - path.stat().st_mtime) < max_age_h * 3600
        if fresh:
            return path.read_bytes()
    body = fetch()
    if body is None:
        return None
    save(path, body)
    return body


# ---------------------------------------------------------------- bulletins

def bulletin(province: str, day: dt.date, today: dt.date | None = None) -> dict | None:
    """One province's official bulletin for one day, or None if none was issued."""
    today = today or dt.date.today()
    path = CACHE / "bulletins" / f"{day}-{province}.json"
    missing = path.with_suffix(".404")
    recent = day >= today - dt.timedelta(days=1)
    if missing.exists() and not recent:
        return None
    url = f"https://static.avalanche.report/eaws_bulletins/{day}/{day}-{province}.json"
    body = cached(path, lambda: http(url), max_age_h=1 if recent else None)
    if body is None:
        if not recent:
            missing.parent.mkdir(parents=True, exist_ok=True)
            missing.touch()
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        path.unlink(missing_ok=True)                       # ask again next time instead of keeping a broken file
        return None


def winter_of(day: dt.date) -> int:
    """The year in which this day's winter began: 2026 for both 31 December 2026 and 1 January 2027."""
    return day.year if day.month >= 11 else day.year - 1


def winter_days(start_year: int, until: dt.date | None = None) -> list[dt.date]:
    """Days from 1 November to 5 May of the winter that starts in start_year."""
    d, end = dt.date(start_year, 11, 1), dt.date(start_year + 1, 5, 5)
    if until:
        end = min(end, until)
    out = []
    while d <= end:
        out.append(d)
        d += dt.timedelta(days=1)
    return out


def fetch_bulletin_history(until: dt.date) -> None:
    jobs = []
    for y in range(FIRST_WINTER, until.year + 1):
        for d in winter_days(y, until):
            for p in PROVINCES:
                jobs.append((p, d))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda j: bulletin(j[0], j[1], until), jobs))


def _tendency(t) -> str | None:
    """Older files hold one object here, newer ones a list."""
    if isinstance(t, list):
        t = t[0] if t else None
    return t.get("tendencyType") if isinstance(t, dict) else None


def parse_bulletin(doc: dict) -> dict[str, dict]:
    """Flatten one bulletin file to {regionID: {...}} for Austrian regions."""
    out: dict[str, dict] = {}
    for b in doc.get("bulletins", []):
        ratings = []
        for r in b.get("dangerRatings", []):
            lvl = LEVELS.get(r.get("mainValue"))
            if lvl:
                el = r.get("elevation") or {}
                ratings.append({"level": lvl, "lower": el.get("lowerBound"), "upper": el.get("upperBound"),
                                "period": r.get("validTimePeriod", "all_day")})
        if not ratings:
            continue
        problems = []
        for p in b.get("avalancheProblems", []):
            el = p.get("elevation") or {}
            problems.append({"type": p.get("problemType"), "aspects": p.get("aspects") or [],
                             "lower": el.get("lowerBound"), "upper": el.get("upperBound"),
                             "level": LEVELS.get(p.get("dangerRatingValue")),
                             "period": p.get("validTimePeriod", "all_day"),
                             "size": p.get("avalancheSize"), "frequency": p.get("frequency"),
                             "stability": p.get("snowpackStability")})
        rec = {"level": max(r["level"] for r in ratings), "ratings": ratings, "problems": problems,
               "highlights": b.get("highlights") or (b.get("avalancheActivity") or {}).get("highlights") or "",
               "tendency": _tendency(b.get("tendency")),
               "provider": ((b.get("source") or {}).get("provider") or {}).get("name", ""),
               "website": ((b.get("source") or {}).get("provider") or {}).get("website", ""),
               "published": b.get("publicationTime")}
        for reg in b.get("regions", []):
            rid = reg.get("regionID", "")
            if rid.startswith("AT-"):
                out[rid] = dict(rec, name=reg.get("name", rid))
    return out


def split_regions() -> dict[str, str]:
    """{new code: old code} for warning regions that were split and renamed, such as AT-03-01 into
    AT-03-01-01 and AT-03-01-02 on 1 August 2026."""
    ended = set()
    for p in PROVINCES:
        path = CACHE / "regions" / f"{p}.json"
        if path.exists():
            ended |= {f["properties"]["id"] for f in json.loads(path.read_bytes())["features"]
                      if f["properties"].get("end_date")}
    return {f["properties"]["id"]: f["properties"]["id"].rsplit("-", 1)[0] for f in regions()
            if f["properties"]["id"].rsplit("-", 1)[0] in ended}


def inherit(recs: dict[str, dict], parents: dict[str, str]) -> dict[str, dict]:
    """Give each part of a split region the rating of the old, larger region on days before the split.
    Once any part has a rating of its own, the parts without one stay unrated."""
    split_now = {parents[r] for r in recs if r in parents}
    for new, old in parents.items():
        if new not in recs and old in recs and old not in split_now:
            recs[new] = recs[old]
    return recs


_PARENTS: dict[str, str] | None = None


def day_bulletins(day: dt.date, today: dt.date | None = None) -> dict[str, dict]:
    global _PARENTS
    if _PARENTS is None:
        _PARENTS = split_regions()
    out: dict[str, dict] = {}
    for p in PROVINCES:
        doc = bulletin(p, day, today)
        if doc:
            for rid, rec in parse_bulletin(doc).items():
                if rid.startswith(p):
                    out[rid] = rec
    return inherit(out, _PARENTS)


# ------------------------------------------------------------------ regions

def regions() -> list[dict]:
    """Current Austrian warning regions as GeoJSON features (id, province)."""
    feats = []
    for p in PROVINCES:
        url = f"https://regions.avalanches.org/micro-regions/{p}_micro-regions.geojson.json"
        body = cached(CACHE / "regions" / f"{p}.json", lambda: http(url))
        for f in json.loads(body)["features"]:
            if not f["properties"].get("end_date"):
                f["properties"]["province"] = p
                feats.append(f)
    feats.sort(key=lambda f: f["properties"]["id"])
    return feats


# ------------------------------------------------------------------ weather

DAILY = ("snowfall_sum,rain_sum,temperature_2m_max,temperature_2m_min,temperature_2m_mean,"
         "wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant,shortwave_radiation_sum")
HOURLY = ("temperature_2m,snowfall,rain,wind_speed_10m,wind_gusts_10m,wind_direction_10m,"
          "shortwave_radiation,cloud_cover,snow_depth")


def _open_meteo(host: str, points: list[tuple[float, float, float]], extra: dict) -> list[dict]:
    q = {"latitude": ",".join(f"{p[0]:.3f}" for p in points),
         "longitude": ",".join(f"{p[1]:.3f}" for p in points),
         "elevation": ",".join(str(int(p[2])) for p in points),
         "timezone": "Europe/Vienna", **extra}
    body = http(f"https://{host}/v1/forecast?" + urllib.parse.urlencode(q), tries=6)
    doc = json.loads(body)
    return doc if isinstance(doc, list) else [doc]


def weather_history(key: str, points: dict[str, tuple[float, float, float]],
                    start: dt.date, end: dt.date) -> dict[str, dict]:
    """Daily weather for each point between two dates (stored forecasts, so the
    numbers look like what a forecaster had on the day). Cached per key."""
    path = CACHE / "weather" / f"hist-{key}.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    todo = [k for k in points if k not in have]
    for i in range(0, len(todo), 12):
        chunk = todo[i:i + 12]
        docs = _open_meteo("historical-forecast-api.open-meteo.com", [points[k] for k in chunk],
                           {"daily": DAILY, "start_date": str(start), "end_date": str(end)})
        for k, d in zip(chunk, docs):
            have[k] = d["daily"]
        path.parent.mkdir(parents=True, exist_ok=True)
        save(path, json.dumps(have).encode())
        time.sleep(2)
    return {k: have[k] for k in points}


def forecast_made() -> dt.datetime:
    """When the weather in use was downloaded."""
    return dt.datetime.fromtimestamp((CACHE / "weather" / "forecast.json").stat().st_mtime).astimezone()


def earlier_forecast(path: Path, points: dict, max_age_h: float = 24) -> dict | None:
    """The last downloaded forecast, if it is less than a day old and complete. New official danger
    levels should not wait for the weather service."""
    if not path.exists() or time.time() - path.stat().st_mtime > max_age_h * 3600:
        return None
    have = json.loads(path.read_text())
    whole = set(points) <= set(have) and all(set(HOURLY.split(",")) <= set(v["hourly"]) for v in have.values())
    return have if whole else None


def weather_forecast(points: dict[str, tuple[float, float, float]], max_age_h: float = 1) -> dict[str, dict]:
    """Hourly and daily forecast: 3 past days plus 6 days ahead, for each point."""
    path = CACHE / "weather" / "forecast.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_h * 3600:
        have = json.loads(path.read_text())
        wanted = set(HOURLY.split(","))
        if set(points) <= set(have) and all(wanted <= set(v["hourly"]) for v in have.values()):
            return have
    have, keys = {}, list(points)
    for i in range(0, len(keys), 24):
        chunk = keys[i:i + 24]
        try:
            docs = _open_meteo("api.open-meteo.com", [points[k] for k in chunk],
                               {"daily": DAILY, "hourly": HOURLY, "past_days": 3, "forecast_days": 6})
        except RuntimeError as e:
            old = earlier_forecast(path, points)
            if not old:
                raise
            print(f"weather service refused, using the forecast from {forecast_made():%d %b %H:%M}: {e}", flush=True)
            return old
        for k, d in zip(chunk, docs):
            have[k] = {"daily": d["daily"], "hourly": d["hourly"]}
        time.sleep(1)
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, json.dumps(have).encode())
    return have


def snow_history(key: str, points: dict[str, tuple[float, float, float]],
                 start: dt.date, end: dt.date) -> dict[str, dict]:
    """Snow depth from the weather model (cm at midday) per point and day. Cached per key."""
    path = CACHE / "weather" / f"snow-{key}.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    todo = [k for k in points if k not in have]
    for i in range(0, len(todo), 24):
        chunk = todo[i:i + 24]
        docs = _open_meteo("historical-forecast-api.open-meteo.com", [points[k] for k in chunk],
                           {"hourly": "snow_depth", "start_date": str(start), "end_date": str(end)})
        for k, d in zip(chunk, docs):
            have[k] = noon_depth(d["hourly"])
        path.parent.mkdir(parents=True, exist_ok=True)
        save(path, json.dumps(have).encode())
        time.sleep(2)
    return {k: have[k] for k in points}


def hourly_past(days: dict[dt.date, dict[str, tuple[float, float, float]]], lead_in: int) -> dict[str, dict]:
    """Hour-by-hour weather for chosen past days and the `lead_in` days before each: {"day region": hourly}.
    Asks only for the days needed. Cached, and saved as it goes, so it can be stopped and resumed."""
    path = CACHE / "weather" / "hourly-past.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    todo = [d for d in sorted(days) if any(f"{d} {r}" not in have for r in days[d])]

    def one(day):
        docs = _open_meteo("historical-forecast-api.open-meteo.com", list(days[day].values()),
                           {"hourly": HOURLY, "start_date": str(day - dt.timedelta(days=lead_in)), "end_date": str(day)})
        return {f"{day} {r}": d["hourly"] for r, d in zip(days[day], docs)}

    path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(0, len(todo), 20):
        with ThreadPoolExecutor(3) as ex:
            for part in ex.map(one, todo[i:i + 20]):
                have.update(part)
        save(path, json.dumps(have).encode())
    return have


def noon_depth(hourly: dict) -> dict:
    """Keep one snow-depth value per day (12:00), in cm."""
    out = {"time": [], "sd": []}
    for t, v in zip(hourly["time"], hourly["snow_depth"]):
        if t.endswith("T12:00"):
            out["time"].append(t[:10])
            out["sd"].append(None if v is None else round(v * 100, 1))
    return out


# ------------------------------------------------------- measuring stations

GEOSPHERE = "https://dataset.api.hub.geosphere.at/v1/station/historical/klima-v2-1d"
STATION_PARAMS = "sh,sh_manu,tl_mittel,tlmax,tlmin,vv_mittel,ffx"


def stations() -> list[dict]:
    """GeoSphere Austria stations at 900 m or higher that are still running."""
    body = cached(CACHE / "stations" / "metadata.json", lambda: http(GEOSPHERE + "/metadata"))
    return [{"id": str(s["id"]), "name": s["name"], "lat": s["lat"], "lon": s["lon"], "alt": s["altitude"]}
            for s in json.loads(body)["stations"]
            if s.get("is_active") and (s.get("altitude") or 0) >= 900 and s.get("lat") and s.get("lon")]


def station_history(key: str, ids: list[str], start: dt.date, end: dt.date) -> dict[str, dict]:
    """Measured snow depth (cm) and mean temperature per station and day. Cached per key."""
    path = CACHE / "stations" / f"hist2-{key}.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    todo = [i for i in ids if i not in have]
    for i in range(0, len(todo), 20):
        chunk = todo[i:i + 20]
        q = urllib.parse.urlencode({"parameters": STATION_PARAMS, "station_ids": ",".join(chunk),
                                    "start": str(start), "end": str(end), "output_format": "geojson"})
        doc = json.loads(http(f"{GEOSPHERE}?{q}", tries=5))
        days = [t[:10] for t in doc["timestamps"]]
        got = {str(f["properties"]["station"]): f["properties"]["parameters"] for f in doc["features"]}
        for sid in chunk:
            par = got.get(sid)
            none = [None] * len(days)
            have[sid] = station_series(days, par) if par else {"time": days, "sd": none, "t": none, "tmax": none,
                                                               "tmin": none, "wind": none, "gust": none}
        path.parent.mkdir(parents=True, exist_ok=True)
        save(path, json.dumps(have).encode())
        time.sleep(1)
    return {i: have[i] for i in ids}


def station_series(days: list[str], par: dict) -> dict:
    """Snow depth from the automatic gauge, else the hand measurement. -1 means 'none or a trace'."""
    auto, manual = par["sh"]["data"], par["sh_manu"]["data"]
    sd = []
    for a, m in zip(auto, manual):
        v = a if a is not None else m
        sd.append(None if v is None else max(0.0, float(v)))
    get = lambda k: (par.get(k) or {}).get("data") or [None] * len(days)
    kmh = lambda a: [None if v is None else round(v * 3.6, 1) for v in a]          # m/s to km/h
    return {"time": days, "sd": sd, "t": get("tl_mittel"), "tmax": get("tlmax"), "tmin": get("tlmin"),
            "wind": kmh(get("vv_mittel")), "gust": kmh(get("ffx"))}


# ------------------------------------------------------------ OpenStreetMap

OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]
AREA = 'area["ISO3166-1"="AT"][admin_level=2]->.a;'
OSM_QUERIES = {
    "pistes": '[out:json][timeout:300];' + AREA + 'way["piste:type"="downhill"](area.a);out tags geom;',
    "areas": '[out:json][timeout:300];' + AREA +
             '(nwr["landuse"="winter_sports"]["name"](area.a);relation["site"="piste"]["name"](area.a););out tags center;',
    "peaks": '[out:json][timeout:300];' + AREA + 'node["natural"="peak"]["name"]["ele"](area.a);out;',
}


def osm(name: str) -> list[dict]:
    path = CACHE / "osm" / f"{name}.json"

    def fetch():
        data = urllib.parse.urlencode({"data": OSM_QUERIES[name]}).encode()
        for _round in range(4):
            for url in OVERPASS:
                try:
                    body = http(url, data=data, timeout=400, tries=1)
                    if body and body.lstrip().startswith(b"{"):
                        return body
                except RuntimeError:
                    pass
            time.sleep(30)
        raise RuntimeError(f"OpenStreetMap download failed for {name}")

    return json.loads(cached(path, fetch))["elements"]


# ------------------------------------------------------------------ terrain

def dem_tile(z: int, x: int, y: int) -> bytes:
    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
    return cached(CACHE / "dem" / str(z) / f"{x}-{y}.png", lambda: http(url))


def fetch_dem_tiles(tiles: set[tuple[int, int, int]]) -> None:
    todo = [t for t in tiles if not (CACHE / "dem" / str(t[0]) / f"{t[1]}-{t[2]}.png").exists()]
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(lambda t: dem_tile(*t), todo))


if __name__ == "__main__":
    import sys
    what = sys.argv[1] if len(sys.argv) == 2 else ""
    if what not in ("bulletins", "osm"):
        raise SystemExit("use: python -m lawine.sources bulletins   (or osm, for pistes, ski areas and peaks)")
    if what == "bulletins":
        fetch_bulletin_history(dt.date.today())
    elif what == "osm":
        for n in OSM_QUERIES:
            print(n, len(osm(n)), flush=True)
