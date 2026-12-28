"""Keep what the app really predicted, and grade it once the official level is known.

The scores in data/metrics.json come from past winters and use weather issued close to
each day. This is the harder, honest test: the outlook as published, days ahead.

    python -m lawine.record                 # save the published outlook, grade the old ones
    python -m lawine.record forecast.json   # save an outlook from a file

Standard library only, so the daily job needs nothing installed.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from . import sources

FOLDER = sources.ROOT / "data" / "outlooks"
RESULT = sources.ROOT / "data" / "outlook_record.json"
PAGE = "https://pkusch.github.io/lawine/data/forecast.json"


def save(page: dict, folder: Path = FOLDER) -> bool:
    """One small file per day: the levels shown, what the model said, and how many days were official.
    The first outlook of a day counts and is never rewritten, so no result can be improved afterwards."""
    file = folder / f"{page['dates'][0]}.json"
    if file.exists():
        return False
    levels = {r["id"]: {"shown": [d["level"] for d in r["days"]],
                        "model": [d.get("model_level", d["level"]) for d in r["days"]],
                        "official_days": sum(d["source"] == "official" for d in r["days"])}
              for r in page["regions"] if r["days"][0]["source"] == "official"}
    if not levels:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"made": page["generated"], "dates": page["dates"], "levels": levels},
                               separators=(",", ":")) + "\n")
    return True


def grade(outlooks: list[dict], official, today: dt.date) -> dict:
    """Per days ahead: how often the model, and the guess "stays as last known", matched the official level.
    `official(day)` gives {region: {"level": n}}. Only days whose bulletin is out by `today` count.

    Days ahead are counted from the last official level the outlook knew. A page made in the evening knows
    tomorrow's bulletin already, so its second day is one day ahead, not two."""
    out: dict[int, dict] = {}
    seen: dict[int, set] = {}
    for o in outlooks:
        for k, day in enumerate(o["dates"][1:], 1):
            when = dt.date.fromisoformat(day)
            if when > today:
                continue
            truth = official(when)
            for r, v in o["levels"].items():
                if r not in truth or len(v["model"]) <= k:
                    continue
                base = k - 1 if k < v["official_days"] else v["official_days"] - 1     # last day known officially
                lead, true = k - base, truth[r]["level"]
                row = out.setdefault(lead, {"n": 0, "model": 0, "stays_the_same": 0, "too_low": 0})
                seen.setdefault(lead, set()).add(day)
                row["n"] += 1
                row["model"] += v["model"][k] == true
                row["stays_the_same"] += v["shown"][base] == true
                row["too_low"] += v["model"][k] < true
    return {str(k): {"n": v["n"], "days": len(seen[k]),
                     **{m: round(v[m] / v["n"], 3) for m in ("model", "stays_the_same", "too_low")}}
            for k, v in sorted(out.items())}


def main(argv: list[str]) -> dict:
    page = json.loads(Path(argv[0]).read_text() if argv else sources.http(PAGE) or "null")
    if page:
        print("saved" if save(page) else "already have", "the outlook of", page["dates"][0])
    outlooks = [json.loads(f.read_text()) for f in sorted(FOLDER.glob("*.json"))]
    today = dt.date.today()
    known: dict = {}

    def official(day):
        if day not in known:
            known[day] = sources.day_bulletins(day, today)
        return known[day]

    res = {"first": outlooks[0]["dates"][0] if outlooks else None, "outlooks": len(outlooks),
           "by_lead_day": grade(outlooks, official, today)}
    RESULT.write_text(json.dumps(res, indent=1) + "\n")
    return res


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1:]), indent=1))
