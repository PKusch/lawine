"""Offline tests: no network, small made-up mountains and weather."""
import datetime as dt

import numpy as np
import pytest

from lawine import build, features, physics, sources, terrain, train


# ------------------------------------------------------------------ bulletins

def _doc():
    return {"bulletins": [{
        "dangerRatings": [{"mainValue": "considerable", "elevation": {"upperBound": "1800"}},
                          {"mainValue": "high", "elevation": {"lowerBound": "1800"}}],
        "avalancheProblems": [{"problemType": "wind_slab", "aspects": ["N", "NE"], "elevation": {"lowerBound": "2000"},
                               "dangerRatingValue": "high"}],
        "highlights": "Fresh wind slabs.", "tendency": [{"tendencyType": "decreasing"}],
        "source": {"provider": {"name": "LWD Tirol", "website": "https://avalanche.report"}},
        "regions": [{"regionID": "AT-07-01", "name": "Allgäu Alps East"}, {"regionID": "IT-32-BZ-01", "name": "South Tyrol"}],
    }, {"dangerRatings": [], "regions": [{"regionID": "AT-07-02", "name": "No rating"}]}]}


def test_bulletin_takes_highest_level_and_drops_other_countries():
    out = sources.parse_bulletin(_doc())
    assert set(out) == {"AT-07-01"}
    rec = out["AT-07-01"]
    assert rec["level"] == 4 and rec["provider"] == "LWD Tirol"
    assert rec["problems"][0]["aspects"] == ["N", "NE"]


def test_bulletin_reads_old_and_new_tendency_shapes():
    doc = _doc()
    assert sources.parse_bulletin(doc)["AT-07-01"]["tendency"] == "decreasing"
    doc["bulletins"][0]["tendency"] = {"tendencyType": "steady"}
    assert sources.parse_bulletin(doc)["AT-07-01"]["tendency"] == "steady"
    doc["bulletins"][0]["tendency"] = None
    assert sources.parse_bulletin(doc)["AT-07-01"]["tendency"] is None


def test_winter_days_run_november_to_may():
    days = sources.winter_days(2024)
    assert days[0] == dt.date(2024, 11, 1) and days[-1] == dt.date(2025, 5, 5)
    assert sources.winter_days(2024, dt.date(2024, 11, 3))[-1] == dt.date(2024, 11, 3)


# -------------------------------------------------------------------- terrain

def test_slope_and_direction_of_a_tilted_plane():
    x = np.arange(50, dtype=float)
    rising_east = np.tile(x * 10.0, (50, 1))               # 10 m up per 10 m east: 45 degrees
    slope, aspect = terrain.slope_aspect(rising_east, 10.0)
    assert slope[25, 25] == pytest.approx(45.0)
    assert aspect[25, 25] == pytest.approx(270.0)          # faces west
    rising_south = rising_east.T                           # rows run north to south
    _, aspect = terrain.slope_aspect(rising_south, 10.0)
    assert aspect[25, 25] == pytest.approx(0.0)            # faces north


def _fake_mountain(monkeypatch, shape_fn):
    def fake(x0, y0, x1, y1, z=terrain.Z):
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(float)
        return shape_fn(xx, yy).astype(np.float32)
    monkeypatch.setattr(terrain, "mosaic", fake)


def _line():
    lat = np.full(30, 47.0)
    lon = 11.0 + np.arange(30) * 0.0004                    # about 900 m, running east
    return [(lat.tolist(), lon.tolist())]


def test_piste_under_a_steep_slope_is_flagged(monkeypatch):
    _, py = terrain.to_pixel(47.0, 11.0)
    res = terrain.metres_per_pixel(47.0)
    # ground rises to the north of the piste at about 38 degrees and faces south, towards the piste
    _fake_mountain(monkeypatch, lambda xx, yy: 1800 + np.clip(py - yy, 0, None) * res * 0.78)
    t = terrain.piste_terrain(_line())
    assert t["steep_above_ha"] > 5
    hist = np.array(t["hist"])
    assert hist[:, 4].sum() == pytest.approx(hist.sum(), rel=0.05)      # all of it faces south


def test_piste_on_flat_ground_has_nothing_above(monkeypatch):
    _fake_mountain(monkeypatch, lambda xx, yy: 1800 + 0 * xx)
    assert terrain.piste_terrain(_line())["steep_above_ha"] == 0


def test_steep_ground_below_the_piste_does_not_count(monkeypatch):
    _, py = terrain.to_pixel(47.0, 11.0)
    res = terrain.metres_per_pixel(47.0)
    _fake_mountain(monkeypatch, lambda xx, yy: 1800 - np.clip(py - 3 - yy, 0, None) * res * 0.78)
    assert terrain.piste_terrain(_line())["steep_above_ha"] == 0


def test_too_short_a_line_is_skipped(monkeypatch):
    _fake_mountain(monkeypatch, lambda xx, yy: 1800 + 0 * xx)
    assert terrain.piste_terrain([([47.0, 47.0001], [11.0, 11.0001])]) is None


# -------------------------------------------------------------------- physics

def _hours(n=96, **over):
    start = dt.datetime(2026, 1, 10)
    h = {"time": [(start + dt.timedelta(hours=i)).isoformat() for i in range(n)],
         "temperature_2m": [-8.0] * n, "snowfall": [0.0] * n, "rain": [0.0] * n, "wind_speed_10m": [5.0] * n,
         "wind_gusts_10m": [8.0] * n, "wind_direction_10m": [270.0] * n, "shortwave_radiation": [0.0] * n,
         "cloud_cover": [50.0] * n}
    h.update(over)
    return h


def test_calm_cold_weather_gives_no_weather_problem():
    h = physics.hourly_hazard(_hours(), 2200, 3000)
    assert h["new_snow"].max() == 0 and h["wet_snow"].max() < 0.05 and h["wind_slab"].max() < 0.05


def test_west_wind_loads_east_facing_slopes():
    n = 96
    h = physics.hourly_hazard(_hours(snowfall=[1.0] * n, wind_speed_10m=[60.0] * n, wind_gusts_10m=[90.0] * n), 2200, 3000)
    slab = h["wind_slab"][-1, 3]                           # 2750 m band at the end
    east, west = slab[2], slab[6]
    assert east > 0.6 and east > 3 * west


def test_heavy_snowfall_raises_new_snow_and_fades_afterwards():
    snow = [0.0] * 24 + [2.0] * 24 + [0.0] * 96
    h = physics.hourly_hazard(_hours(144, snowfall=snow), 2200, 3000)
    new = h["new_snow"][:, 3, 0]
    assert new[20] == 0 and new[47] > 0.9 and new[143] < 0.1


def test_sun_hits_east_slopes_in_the_morning_and_west_in_the_afternoon():
    sun = physics.sun_factor(np.array([9.0, 15.0, 2.0]), np.array([80.0, 80.0, 80.0]))
    assert sun[0, 2] > sun[0, 6] and sun[1, 6] > sun[1, 2]
    assert sun[2].max() == 0                               # night


def test_rain_on_snow_makes_it_wet_low_down_only():
    n = 96
    h = physics.hourly_hazard(_hours(temperature_2m=[-3.0] * n, rain=[0.0] * n, snowfall=[1.4] * n), 2700, 3300)
    wet = h["wet_snow"][-1]
    assert wet[0].max() > 0.8                              # 1250 m is about 6 degrees warmer: rain
    assert wet[4].max() < 0.1                              # 3250 m stays frozen


def test_bands_above_the_highest_summit_are_empty():
    n = 96
    h = physics.hourly_hazard(_hours(snowfall=[2.0] * n), 1500, 1900)
    assert h["new_snow"][:, 3:].max() == 0 and h["new_snow"][:, 1].max() > 0


def test_window_finds_the_peak_stretch_and_none_when_flat():
    curve = np.array([0.1] * 11 + [0.9, 1.0, 1.0, 0.95] + [0.1] * 9)
    assert physics.window(curve, list(range(24))) == (11, 15)
    assert physics.window(np.full(24, 0.5), list(range(24))) is None


def test_official_problem_mask_respects_aspects_and_heights():
    m = physics.problem_mask([{"type": "wind_slab", "aspects": ["N"], "lower": "2000", "upper": None, "level": 4}],
                             ("wind_slab",))
    assert m[3, 0] == 1 and m[3, 4] == 0 and m[0, 0] == 0
    tree = physics.problem_mask([{"type": "wet_snow", "aspects": [], "lower": None, "upper": "treeline", "level": 2}],
                                ("wet_snow",))
    assert tree[0].min() == 0.5 and tree[4].max() == 0


# ------------------------------------------------------------- features, model

def _daily(n=60):
    start = dt.date(2025, 10, 15)
    z = [0.0] * n
    return {"time": [str(start + dt.timedelta(days=i)) for i in range(n)], "snowfall_sum": [0, None, 20] + z[3:],
            "rain_sum": z, "temperature_2m_max": [-2.0] * n, "temperature_2m_min": [-9.0] * n,
            "temperature_2m_mean": [-5.0] * n, "wind_speed_10m_max": [30.0] * n, "wind_gusts_10m_max": [50.0] * n,
            "wind_direction_10m_dominant": [270] * n, "shortwave_radiation_sum": [5.0] * n}


def test_features_have_one_clean_row_per_day():
    days, F = features.weather_features(_daily(), 2200, 47.1, 11.3)
    assert F.shape == (60, len(features.NAMES)) and not np.isnan(F).any()
    names = features.NAMES
    assert F[2, names.index("hn1")] == 20 and F[4, names.index("hn3")] == 20 and F[5, names.index("hn3")] == 0
    assert F[2, names.index("days_since_snow")] == 0 and F[6, names.index("days_since_snow")] == 4
    assert F[17, names.index("day_of_winter")] == 0        # 1 November


class _Fake:
    classes_ = np.array([1, 2, 3])

    def __init__(self, p):
        self.p = np.array(p)

    def predict_proba(self, X):
        return np.tile(self.p, (len(X), 1))


def test_model_leans_to_the_higher_level_when_unsure():
    level, p = train.decide(_Fake([0.1, 0.48, 0.42]), np.zeros((1, 3)))
    assert level[0] == 3                                   # 42% chance of level 3 is enough to say 3
    level, _ = train.decide(_Fake([0.1, 0.7, 0.2]), np.zeros((1, 3)))
    assert level[0] == 2
    assert p.shape == (1, 5) and p[0, 3] == 0


def test_scores_count_too_low_and_too_high():
    s = train.scores([2, 3, 3, 1], [2, 2, 4, 3])
    assert s == {"exact": 0.25, "within_one": 0.75, "too_low": 0.5, "too_high": 0.25, "n": 4}


# ---------------------------------------------------------------------- build

def test_levels_per_height_band_follow_the_bulletin():
    off = {"level": 4, "ratings": [{"level": 3, "lower": None, "upper": "1800"}, {"level": 4, "lower": "1800", "upper": None}]}
    assert build.band_levels(4, off, 2200).tolist() == [3, 3, 4, 4, 4]
    assert build.band_levels(3, None, 2400).tolist() == [2, 2, 3, 3, 3]


def test_past_days_come_from_the_archive_and_today_from_the_forecast():
    hist = {"time": ["2026-12-20", "2026-12-21", "2026-12-22"], "snowfall_sum": [1, 2, 3]}
    fc = {"time": ["2026-12-22", "2026-12-23"], "snowfall_sum": [30, 40]}
    out = build.merged_daily(hist, fc)
    assert out["time"] == ["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"]
    assert out["snowfall_sum"] == [1, 2, 30, 40]


def test_a_region_below_1000_m_still_has_its_lowest_band():
    h = physics.hourly_hazard(_hours(snowfall=[2.0] * 96), 1200, 815)
    assert h["bands_present"].tolist() == [True, False, False, False, False]
