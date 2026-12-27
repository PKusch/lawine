"""Does the public page need a new build right now? Prints fresh=yes or fresh=no for the GitHub job.

GitHub skips many scheduled starts, so the job is started often and this check
ends it within seconds when there is nothing new.

    python -m lawine.due             # standard library only
"""
from __future__ import annotations

import datetime as dt
import json
from zoneinfo import ZoneInfo

from . import sources

PAGE = "https://pkusch.github.io/lawine/data/forecast.json"
VIENNA = ZoneInfo("Europe/Vienna")
MORNING = dt.time(8, 30)          # the services correct the day's bulletin around 08:00


def reason(live: dict | None, now: dt.datetime, out_tomorrow: set[str]) -> str:
    """Why a build is needed, or an empty string. `out_tomorrow`: provinces with tomorrow's bulletin out."""
    if not live:
        return "no page is up yet"
    today = now.astimezone(VIENNA).date()
    if live["dates"][0] != str(today):
        return "the page is from another day"
    made = dt.datetime.fromisoformat(live["generated"]).astimezone(VIENNA)
    if made.time() < MORNING <= now.astimezone(VIENNA).time():
        return "the page is older than the morning update"
    have = {r["id"][:5] for r in live["regions"] if r["days"][1]["source"] == "official"}
    shown = {r["id"][:5] for r in live["regions"]}
    new = sorted((out_tomorrow & shown) - have)
    return "tomorrow's official bulletin is out for " + ", ".join(sources.PROVINCES[p] for p in new) if new else ""


def main() -> str:
    now = dt.datetime.now(VIENNA)
    body = sources.http(PAGE)
    tomorrow = now.date() + dt.timedelta(days=1)
    url = "https://static.avalanche.report/eaws_bulletins/{0}/{0}-{1}.json"
    out = {p for p in sources.PROVINCES if sources.http(url.format(tomorrow, p))}
    return reason(json.loads(body) if body else None, now, out)


if __name__ == "__main__":
    why = main()
    print("fresh=no" if why else "fresh=yes")
    print("reason=" + (why or "nothing new"))
