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
    for attempt in range(tries):
        req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            wait = 65 if e.code == 429 else 5 * (attempt + 1)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            wait = 5 * (attempt + 1)
        if attempt == tries - 1:
            raise RuntimeError(f"could not fetch {url[:120]}")
        time.sleep(wait)
    return None


def cached(path: Path, fetch, max_age_h: float | None = None) -> bytes | None:
    """Return the file's bytes, fetching it first when missing or too old."""
    if path.exists():
        fresh = max_age_h is None or (time.time() - path.stat().st_mtime) < max_age_h * 3600
        if fresh:
            return path.read_bytes()
    body = fetch()
    if body is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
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
        return None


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


def day_bulletins(day: dt.date, today: dt.date | None = None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in PROVINCES:
        doc = bulletin(p, day, today)
        if doc:
            for rid, rec in parse_bulletin(doc).items():
                if rid.startswith(p):
                    out[rid] = rec
    return out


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
          "shortwave_radiation,cloud_cover")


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
        path.write_text(json.dumps(have))
        time.sleep(2)
    return {k: have[k] for k in points}


def weather_forecast(points: dict[str, tuple[float, float, float]], max_age_h: float = 1) -> dict[str, dict]:
    """Hourly and daily forecast: 3 past days plus 6 days ahead, for each point."""
    path = CACHE / "weather" / "forecast.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_h * 3600:
        have = json.loads(path.read_text())
        if set(points) <= set(have):
            return have
    have, keys = {}, list(points)
    for i in range(0, len(keys), 24):
        chunk = keys[i:i + 24]
        docs = _open_meteo("api.open-meteo.com", [points[k] for k in chunk],
                           {"daily": DAILY, "hourly": HOURLY, "past_days": 3, "forecast_days": 6})
        for k, d in zip(chunk, docs):
            have[k] = {"daily": d["daily"], "hourly": d["hourly"]}
        time.sleep(1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(have))
    return have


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
    what = sys.argv[1]
    if what == "bulletins":
        fetch_bulletin_history(dt.date.today())
    elif what == "osm":
        for n in OSM_QUERIES:
            print(n, len(osm(n)), flush=True)
