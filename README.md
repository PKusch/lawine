<h1 align="center">Lawine</h1>

<p align="center">Avalanche outlook for Austria: which regions, mountains and pistes, and at what time of day.</p>

<p align="center"><img src="docs/lawine.jpg" alt="Map of Austria's avalanche warning regions coloured by danger level on 28 December 2026, beside a ranked list of pistes" width="100%"></p>

<p align="center"><em>28 December 2026: level 3 along the main Alpine ridge, and the pistes with the most loaded steep ground above them.</em></p>

**Open the app: [pkusch.github.io/lawine](https://pkusch.github.io/lawine/)**

**Read the official bulletin before you go: [lawinen.at](https://www.lawinen.at).**
**Lawine adds to it. It does not replace it. In an emergency in Austria call 140 (mountain rescue), or 112.**

## What is different

The official bulletin tells you how dangerous a **region** is, for **today and tomorrow**.
Lawine starts there and adds three things the bulletin does not give:

| | Official bulletin | Lawine adds |
|---|---|---|
| **Where** | A warning region, such as "Stubai Alps Central" | The named pistes and summits inside it, ranked by how much loaded steep ground sits above them |
| **When** | One rating per day, sometimes one for the morning and one for the afternoon | An hour-by-hour estimate. Not proven: see the accident check below |
| **How far ahead** | Today and tomorrow | Three more days |

An example from 25 December 2026: the bulletin says level 4 in the central Stubai Alps.
Lawine says the Ötztal ski route at Stubaier Gletscher is the most exposed run in Austria
that day, with 576 hectares of steep ground above it.

### What you can do with it

- See the official level for today and tomorrow on a map, and an outlook for the three days after.
- Search for a run, a ski area or a summit, or show what is within 15 km of you.
- Open a region and go to its most exposed runs and summits, or open a run and go to its region.
- Compare the model's outlook for the next day with what the warning service expects.
- See which slopes and heights each official warning is about, and where the level is lower.
- Send someone a link to exactly what you are looking at.

### How it was built

- **It never overrules the experts.** Where an official level exists, Lawine shows that level.
  Its own model only fills the days no bulletin covers.
- **It keeps a record of its own outlooks** and grades them afterwards, good or bad.
- **It shows its own score.** The app has a "How good is it?" tab with results from a winter
  the model never saw, next to the simple guess "same as today".
- **It records what did not work.** Four ideas were tested and made no difference. They are
  listed below, with the numbers.
- **It is plain about pistes.** An open marked piste is not in the danger shown. A closed one is.

### What is proven and what is not

| Part | How well it is checked |
|---|---|
| Danger level for today and tomorrow | Official. Not Lawine's work. |
| Danger level three to four days ahead | Tested on a full unseen winter. Three to four points better than "same as today". |
| Danger level for the next day | Tested. Less than a point better than "same as today". |
| Which slopes are worse (direction and height) | Checked on 506 real accidents. Better than chance, but only a little: 57%, where a coin toss is 50%. |
| Time of day | Checked on 452 real accidents. No better than a coin toss: 51%. |
| Piste and summit ranking | Uses the slope picture above and a height map. The ranking itself is not checked. |

So the piste ranking and the time of day are the new part, and also the least proven. Do not
plan around the hours Lawine shows. Nobody with avalanche training has reviewed them.

## Does the danger apply on marked pistes?

- **Open, marked piste: no.** The danger levels describe ground outside marked and open
  pistes. The lift company checks the slopes above each piste, sets off unstable snow on
  purpose, and closes the run if it cannot make it safe.
- **Closed piste: yes.** A closed run has not been made safe. Treat it like off-piste.
- **Ski route:** marked but not groomed. It is protected from avalanches or closed, but only
  on the marked line.
- **Off-piste, even a few metres from the edge, and every summit: yes, in full.**

So the exposure number for a piste does not mean "you may be buried here". It means a lot of
loaded steep ground sits above the run that day: expect closures and blasting, and do not
leave it. It is a ranking, not the chance of an avalanche. No safety work is perfect: avalanches
have reached open pistes, but it is rare.

## How it works

1. **Official level first.** Where the avalanche warning services have published a bulletin,
   Lawine shows their level and never changes it. Many bulletins give two levels, such as 3 above
   2400 m and 2 below. The map is coloured by the higher one. The Regions
   list and the details give both, and the Mountains list uses the level at the summit's height.
2. **A model for the days after.** It starts from the last official level and asks one
   question: will it go down, stay, or go up? It only moves the level when the weather makes
   a change likely. It learned from 82,821 past official ratings (winter 2022/23 onwards) and
   the weather, measured snow depth and simulated snow layers on those days.
3. **Hour by hour.** From the hourly forecast it works out fresh snow, wind moving snow onto
   sheltered slopes, rain, thaw, and sun on each slope direction.
4. **Terrain.** A height map gives the steep ground (30° or more) above each piste and around
   each summit, split by height and by the direction the slope faces. That is laid over the
   day's picture to get an exposure number from 0 to 100.

## How good is the model

Tested on winter 2025/26, which the model never saw (19,314 region-days). "Right" means it
matched the official level. The numbers are in `data/metrics.json`.

| Looking ahead | Model right | "Same as today" right |
|---|---|---|
| 1 day | 86.8% | 86.1% |
| 2 days | 77.5% | 75.7% |
| 3 days | 73.0% | 69.5% |
| 4 days | 70.7% | 66.5% |

Plainly: for the next day the model is barely better than the simple guess that the level stays
the same. It pulls ahead from the second day and is four points better at four days. It is
within one level of the official rating almost every time.

It is careful rather than bold. The official level changed on 14% of days, and the model
caught the new level on only 22% of those.

On 1 August 2026 many warning regions were split and given new codes, 62 of the current ones.
Their older ratings are filed under the old codes. Lawine now reads those too, which added
about 15,000 ratings to learn from.

### How this winter's outlooks turn out

The scores above use weather issued close to each day, which flatters a forecast made days
ahead. So since 27 December 2026 one outlook a day is saved as published in `data/outlooks/` and
never changed. `python -m lawine.record` compares them with the official level once it is known
and writes `data/outlook_record.json`. The app shows the result with the number of days behind
it, and says in words whether the model is ahead of or behind the guess that nothing changes. Days ahead count from the last official level the outlook knew. There are too few days yet
to say anything.

### Does it match real accidents?

Austria's avalanche services record accidents at lawis.at, with the place, the height, the
direction of the slope and the time. `python -m lawine.accident_check` rebuilds the app's
picture for each accident day from December 2022 to April 2025 and scores it. 50% is a coin
toss, 100% is perfect. The range shows how far luck could move the result.

| Question | Score | Range | Accidents |
|---|---|---|---|
| Was the slope that slid marked worse than the slopes of other accidents? | 57% | 54% to 60% | 506 |
| The same, using only the bulletin's own slopes | 52% | 49% to 54% | 506 |
| Was the danger higher at the hour of the accident than at the hours of other accidents? | 51% | 48% to 54% | 452 |

Plainly: the slope picture carries some real information. The time of day does not, as far as
these accidents show. Most of them were set off by people, and people ski late morning to early
afternoon whatever the snow does. Avalanches that come down on their own in the afternoon sun
harm few people and are mostly missing here, so the test is hard on the time of day. It is
still the only test there is so far, and Lawine did not pass it.

### What did not help

Three inputs were added to make the model sharper: snow depth measured at 134 mountain
stations, snow depth from the weather model, and a day-by-day simulation of the snow layers.
Leaving any one of them out changes the next-day score by a fraction of a point. What did
help was changing the question from "which level?" to "does the level change?".

A fourth input was tried after the Swiss check below: wind, gusts and temperature measured
at GeoSphere Austria stations at 1,400 m or higher (up to three per region, 11 regions have
none nearby). With them the next-day score is 86.4%, without them 86.7%, and four days out
70.0% against 70.7%. The model does not read them. The numbers are under
`tried_and_left_out` in `data/metrics.json`.

The avalanche warning services run their own mountain stations, mostly in Tyrol, and publish
snapshots of them. That archive reaches back one year only, so it cannot be used to train
across winters yet. A daily job now saves those snapshots into `data/stations/` (from
1 January 2026 on), so a later winter can be used.

### The snow-layer simulation

`lawine/snowsim.py` replays each winter's weather day by day. Every snowfall becomes a layer.
Layers settle, melt and refreeze into crusts. Long cold spells over thin snow turn it sugary,
and clear, calm, cold nights grow frost on the surface that the next snowfall buries. The app
shows the weakest buried layer it finds for each region.

It is a much simpler cousin of research models such as SNOWPACK (SLF) and Crocus
(Météo-France). It runs on daily weather for one height and a shaded slope. Treat its layers
as a rough sketch, not a snow profile.

### Would a real snow simulation help? A check on Swiss data

SLF in Davos published the data behind its own model: 23 winters of weather measured at 130
Swiss mountain stations, snow layers simulated with their SNOWPACK model, and the danger
level for each station and day. `python -m lawine.slf_check` trains Lawine's kind of model on
it and tests on the two winters SLF set aside (2018/19 and 2019/20). Results are in
`data/slf_check.json`.

| Model is given | Not told yesterday's level | Told yesterday's level |
|---|---|---|
| "Same as yesterday" guess | | 78.0% |
| Weather only | 70.1% | 81.4% |
| Weather + full snow simulation | 72.3% | 81.8% |

Plainly: a research-grade snow simulation is worth about two points when the model starts
from nothing, and less than half a point once it knows yesterday's level. So the missing
simulation is not what holds Lawine back.

What the Swiss data does show: with weather **measured at the mountain stations**, the model
beats "same as yesterday" by more than three points for the next day. In Austria, where
Lawine uses forecast weather for a grid square, the lead is under one point. Better weather at the
height where avalanches start looked like the bigger gain. Tried in Austria with GeoSphere
stations, it made no difference (see "What did not help"). The Swiss stations stand at the
height where avalanches start and there is one in most regions; most Austrian stations with
a long record stand lower. (One caveat: the "weather only"
column includes new-snow amounts that SLF works out from the station readings with SNOWPACK.)

Data: Pérez-Guillén et al., 2022, doi:10.16904/envidat.330, WSL Data Policy. Source: WSL
Institute for Snow and Avalanche Research SLF.

## What it cannot do

- It cannot see inside the snow. Weak layers buried weeks ago are only known from the official bulletin.
- It does not know which pistes are open, closed or already blasted.
- The height map has 26 m squares. Small steep steps are missed and forest is not taken into account.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m lawine.build --train    # first run: downloads data and trains, takes a while
.venv/bin/python -m http.server 8791 --bind 127.0.0.1 --directory web
```

Then open http://127.0.0.1:8791. Run `python -m lawine.build` again each day for a fresh forecast.

The public page keeps itself up to date from November to May, in two ways:

- **Official levels, live.** The page reads today's and tomorrow's bulletins straight from the
  warning services when it opens and every half hour after. If that fails it shows the levels it
  was built with.
- **Weather, outlook and exposure.** A job on GitHub rebuilds these when there is something new.
  It is set to look every half hour, but GitHub skips most of those starts, so expect one to
  three builds a day. When an official level changes between two builds, the page scales the
  exposure numbers to the new level. That is close, not exact.

When the page is from an earlier day it says so at the top, and what exactly is old.

For a quick start without the old winters, use the saved model and map data in `data/starter`
(needs Python 3.14 and `requirements-build.txt`): `python -m lawine.build --light`. After
retraining, run `python -m lawine.starter` and commit the result, or the public page keeps
using the old model.

Tests need no network:

```bash
.venv/bin/python -m pytest -q tests
node --test tests/web.test.mjs
```

## Sources

- Bulletins: the Austrian avalanche warning services, through avalanche.report (EAWS format).
- Accidents: lawis.at, the record kept by the Austrian avalanche warning services.
- Region outlines: EAWS, regions.avalanches.org.
- Weather: Open-Meteo, including GeoSphere Austria models.
- Station measurements: GeoSphere Austria, https://data.hub.geosphere.at.
- Pistes, ski areas and peaks: © OpenStreetMap contributors.
- Heights: Mapzen terrain tiles on AWS.

## Status

Working version. The method follows published research (random-forest danger-level models at
SLF in Switzerland, and work on Tyrol and Salzburg at BFW Innsbruck) but uses only free
weather data and its own simple snow-layer simulation.
