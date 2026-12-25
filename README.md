<h1 align="center">Lawine</h1>

<p align="center">Avalanche outlook for Austria: which regions, mountains and pistes, and at what time of day.</p>

**Read the official bulletin before you go: [lawinen.at](https://www.lawinen.at).**
**Lawine adds to it. It does not replace it.**

## What it does

- Shows today's and tomorrow's official danger level for every Austrian warning region on a map.
- Gives an outlook for the three days after that, where no official bulletin exists yet.
- Says at what time of day each region is most critical.
- Ranks pistes and summits by how much loaded steep ground sits above them that day.

Open pistes are checked and secured by the lift company. The piste ranking shows the runs most
likely to be closed, and where leaving the piste is most dangerous. It is a ranking, not the
chance of an avalanche.

## How it works

1. **Official level first.** Where the avalanche warning services have published a bulletin,
   Lawine shows their level and never changes it.
2. **A model for the days after.** It learned from past official ratings (winter 2022/23
   onwards) and the weather on those days: new snow, wind, rain, warming, and yesterday's level.
   When unsure between two levels it picks the higher one.
3. **Hour by hour.** From the hourly forecast it works out fresh snow, wind moving snow onto
   sheltered slopes, rain, thaw, and sun on each slope direction.
4. **Terrain.** A height map gives the steep ground (30° or more) above each piste and around
   each summit, split by height and by the direction the slope faces. That is laid over the
   day's picture to get an exposure number from 0 to 100.

## How good is the model

Tested on winter 2025/26, which the model never saw (8,762 region-days). "Right" means it
matched the official level. The numbers are in `data/metrics.json`.

| Looking ahead | Model right | "Same as today" right |
|---|---|---|
| 1 day | 81% | 86% |
| 2 days | 73% | 75% |
| 3 days | 70% | 69% |
| 4 days | 67% | 66% |

Plainly: for the next day the model does **not** beat the simple guess that the level stays
the same. It draws level from three days out. Its one real advantage is the days when the
level changes: it gets the new level right 42% of the time, where "same as today" is always
wrong. It is within one level of the official rating almost every time.

That is why Lawine shows the official level whenever one exists, and uses the model only for
the days after.

## What it cannot do

- It cannot see inside the snow. Weak layers buried weeks ago are only known from the official bulletin.
- It does not know which pistes are open, closed or already blasted.
- The height map has 26 m squares. Small steep steps are missed and forest is not taken into account.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install numpy scikit-learn pillow shapely pytest
.venv/bin/python -m lawine.build --train    # first run: downloads data and trains, takes a while
.venv/bin/python -m http.server 8791 --bind 127.0.0.1 --directory web
```

Then open http://127.0.0.1:8791. Run `python -m lawine.build` again each day for a fresh forecast.

Tests need no network:

```bash
.venv/bin/python -m pytest -q tests
```

## Sources

- Bulletins: the Austrian avalanche warning services, through avalanche.report (EAWS format).
- Region outlines: EAWS, regions.avalanches.org.
- Weather: Open-Meteo, including GeoSphere Austria models.
- Pistes, ski areas and peaks: © OpenStreetMap contributors.
- Heights: Mapzen terrain tiles on AWS.

## Status

First working version. The method follows published research (random-forest danger-level
models at SLF in Switzerland, and work on Tyrol and Salzburg at BFW Innsbruck) but uses only
free weather data, with no snowpack simulation.
