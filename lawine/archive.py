"""Keep a lasting copy of the avalanche warning services' mountain-station readings.

The services publish a snapshot of all their stations every hour, but only the
last year stays online. This saves four snapshots a day (00, 06, 12 and 18
o'clock) in a small file per day, so a later winter can be used for training.

    python -m lawine.archive             # the last 5 days, skipping days already saved
    python -m lawine.archive --days 370  # everything that is still online

Uses the standard library only, so the daily job needs nothing installed.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from . import sources

FOLDER = sources.ROOT / "data" / "stations"
HOURS = (0, 6, 12, 18)
# air temperature (now, max, min), humidity, dew point, snow depth and its 24/48/72 h change,
# wind speed, gust, wind direction, 24 h precipitation, snow surface temperature, sunshine
FIELDS = ["LT", "LT_MAX", "LT_MIN", "RH", "TD", "HS", "HSD24", "HSD48", "HSD72", "WG", "WG_BOE", "WR", "N24",
          "OFT", "GS_O"]
HEADER = ["snapshot", "id"] + FIELDS
PLACE = ["id", "name", "region", "operator", "lon", "lat", "alt"]   # kept once, in stations.csv


def url(day: dt.date, hour: int) -> str:
    return f"https://static.avalanche.report/weather_stations/{day}_{hour:02d}-00_stations.geojson"


def _num(v):
    return round(v, 1) if isinstance(v, float) else v


def rows(doc: dict, snapshot: str) -> tuple[list[list], dict[str, list]]:
    """One row of readings per station that reported anything, and where each of those stations is."""
    out, places = [], {}
    for f in doc.get("features", []):
        p = f.get("properties") or {}
        if all(p.get(k) is None for k in FIELDS) or not f.get("id"):
            continue
        c = (f.get("geometry") or {}).get("coordinates") or []
        c = list(c) + [None] * (3 - len(c))
        out.append([snapshot[-5:], f["id"]] + [_num(p.get(k)) for k in FIELDS])
        places[f["id"]] = [f["id"], p.get("name", ""), p.get("LWD-Region", ""), p.get("operator", ""), c[0], c[1], c[2]]
    return out, places


def path(day: dt.date):
    return FOLDER / str(day.year) / f"{day}.csv.gz"


def write_day(day: dt.date, all_rows: list[list]) -> None:
    text = io.StringIO()
    w = csv.writer(text, lineterminator="\n")
    w.writerow(HEADER)
    w.writerows(all_rows)
    path(day).parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(path(day), "wb", mtime=0) as fh:   # mtime=0: the same data always gives the same file
        fh.write(text.getvalue().encode())


def save_day(day: dt.date, fetch=sources.http) -> tuple[int, dict] | None:
    """Fetch the day's snapshots and write the file. Returns (rows, places), or None if the day is incomplete."""
    all_rows, places = [], {}
    for hour in HOURS:
        body = fetch(url(day, hour))
        if body is None:
            return None                               # incomplete day: try again on the next run
        try:
            r, pl = rows(json.loads(body), f"{day}T{hour:02d}:00")
        except json.JSONDecodeError:
            return None
        all_rows += r
        places.update(pl)
    write_day(day, all_rows)
    return len(all_rows), places


def update_places(places: dict[str, list]) -> None:
    """Add new stations to stations.csv (one line per station, sorted, so changes stay small)."""
    file = FOLDER / "stations.csv"
    known = {}
    if file.exists():
        with file.open(newline="") as fh:
            known = {r[0]: r for r in list(csv.reader(fh))[1:]}
    known.update({k: [str("" if v is None else v) for v in row] for k, row in places.items()})
    FOLDER.mkdir(parents=True, exist_ok=True)
    with file.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(PLACE)
        w.writerows(known[k] for k in sorted(known))


def read_day(day: dt.date) -> list[dict]:
    with gzip.open(path(day), "rt", newline="") as fh:
        return list(csv.DictReader(fh))


def run(days: int, today: dt.date | None = None) -> dict[str, int]:
    """Save every complete day in the last `days` days that is not saved yet."""
    today = today or dt.date.today()
    todo = [today - dt.timedelta(days=k) for k in range(1, days + 1)]
    todo = [d for d in todo if not path(d).exists()]
    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(save_day, todo))
    places, saved = {}, {}
    for d, res in zip(todo, results):
        if res:
            saved[str(d)] = res[0]
            places.update(res[1])
    if places:
        update_places(places)
    return saved


def days_wanted(argv: list[str]) -> int:
    """The number after --days, or 5. Anything else stops with a plain message instead of being ignored."""
    if not argv:
        return 5
    if len(argv) == 2 and argv[0] == "--days" and argv[1].isdigit() and int(argv[1]) > 0:
        return int(argv[1])
    raise SystemExit("use: python -m lawine.archive [--days NUMBER], for example --days 7")


if __name__ == "__main__":
    n = days_wanted(sys.argv[1:])
    saved = run(n)
    print(f"saved {len(saved)} day(s), {sum(saved.values())} station readings")
