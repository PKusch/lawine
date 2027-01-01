"""Offline tests: no network, small made-up mountains and weather."""
import datetime as dt

import numpy as np
import pytest

from lawine import build, features, physics, snowsim, sources, terrain, train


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
    i = features.NAMES.index("sd")
    assert F.shape == (60, len(features.NAMES)) and not np.isnan(np.delete(F, [i, i + 1, i + 2], axis=1)).any()
    assert np.isnan(F[:, i:i + 3]).all()                   # no snow-depth series given
    names = features.NAMES
    assert F[2, names.index("hn1")] == 20 and F[4, names.index("hn3")] == 20 and F[5, names.index("hn3")] == 0
    assert F[2, names.index("days_since_snow")] == 0 and F[6, names.index("days_since_snow")] == 4
    assert F[17, names.index("day_of_winter")] == 0        # 1 November


class _FakeChange:
    classes_ = np.array([-1, 0, 1])

    def __init__(self, p):
        self.p = np.array(p)

    def predict_proba(self, X):
        return np.tile(self.p, (len(X), 1))


def _change_model(p):
    m = train.ChangeModel(features.NAMES + features.LAGS)
    m.change = _FakeChange(p)
    m.level = type("L", (), {"classes_": np.array([1, 2, 3]),
                             "predict_proba": lambda self, X: np.tile([0.1, 0.2, 0.7], (len(X), 1))})()
    return m


def _row(prev):
    x = np.zeros((1, len(features.NAMES) + len(features.LAGS)))
    x[0, len(features.NAMES)] = prev
    return x


def test_model_only_changes_the_level_when_it_is_sure():
    assert _change_model([0.1, 0.35, 0.55]).predict(_row(3))[0][0] == 3      # 55% chance of a rise: stays
    assert _change_model([0.1, 0.25, 0.65]).predict(_row(3))[0][0] == 4
    assert _change_model([0.62, 0.3, 0.08]).predict(_row(3))[0][0] == 3      # slower to go down
    assert _change_model([0.7, 0.25, 0.05]).predict(_row(3))[0][0] == 2


def test_model_never_leaves_the_scale_and_spreads_chances_over_levels():
    level, p = _change_model([0.0, 0.2, 0.8]).predict(_row(5))
    assert level[0] == 5 and p[0].sum() == pytest.approx(1.0)
    level, p = _change_model([0.1, 0.6, 0.3]).predict(_row(2))
    assert p[0].tolist() == pytest.approx([0.1, 0.6, 0.3, 0, 0])


def test_region_with_no_known_level_falls_back_to_weather_alone():
    level, p = _change_model([0.0, 0.2, 0.8]).predict(_row(np.nan))
    assert level[0] == 3 and p[0, 2] == pytest.approx(0.7)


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


def test_modelled_snow_depth_and_its_change_are_added():
    d = _daily(10)
    snow = {"time": d["time"], "sd": [50, 50, 80, 78, None, 75, 74, 73, 72, 71]}
    _, F = features.weather_features(d, 2200, 47.1, 11.3, snow)
    sd, c1, c3 = (F[:, features.NAMES.index(k)] for k in ("sd", "sd_change1", "sd_change3"))
    assert sd[2] == 80 and c1[2] == 30 and c3[3] == 28
    assert np.isnan(sd[4]) and np.isnan(c1[0])


def test_station_readings_are_averaged_and_gaps_skipped():
    near = [{"id": "1", "alt": 1500.0}, {"id": "2", "alt": 2000.0}, {"id": "3", "alt": 1800.0}]
    day = dt.date(2026, 1, 10)
    tables = {"1": {"sd": {"2026-01-10": 100.0, "2026-01-09": 80.0, "2026-01-07": 70.0}, "t": {"2026-01-10": -4.0}},
              "2": {"sd": {"2026-01-10": 200.0, "2026-01-09": 190.0}, "t": {}},
              "3": {"sd": {"2026-01-10": None}, "t": {"2026-01-10": 0.0}}}
    depth, c1, c3, temp, alt = features.station_lags(near, tables, day)
    assert (depth, c1, c3, temp, alt) == (150.0, 15.0, 30.0, -4.0, 1750.0)
    assert all(np.isnan(v) for v in features.station_lags(near, {}, day))


def test_nearest_stations_ignores_far_ones():
    stats = {"R": {"lat": 47.0, "lon": 11.0}}
    st = [{"id": "near", "lat": 47.1, "lon": 11.0, "alt": 1500}, {"id": "far", "lat": 48.0, "lon": 15.0, "alt": 1500}]
    assert [s["id"] for s in features.nearest_stations(stats, st)["R"]] == ["near"]


def test_station_series_prefers_the_gauge_and_reads_minus_one_as_no_snow():
    par = {"sh": {"data": [12.0, None, None]}, "sh_manu": {"data": [8.0, -1.0, None]}, "tl_mittel": {"data": [1.0, 2.0, 3.0]},
           "ffx": {"data": [10.0, None, 20.0]}}
    out = sources.station_series(["a", "b", "c"], par)
    assert out["sd"] == [12.0, 0.0, None] and out["t"] == [1.0, 2.0, 3.0]
    assert out["gust"] == [36.0, None, 72.0] and out["wind"] == [None, None, None]     # m/s to km/h; missing field


def test_noon_depth_keeps_one_value_per_day_in_cm():
    hourly = {"time": ["2026-01-01T11:00", "2026-01-01T12:00", "2026-01-02T12:00"], "snow_depth": [1.0, 1.25, None]}
    assert sources.noon_depth(hourly) == {"time": ["2026-01-01", "2026-01-02"], "sd": [125.0, None]}


# ----------------------------------------------------------- snow simulation

def _winter(n, **over):
    w = {"tmean": np.full(n, -6.0), "tmin": np.full(n, -10.0), "tmax": np.full(n, -3.0), "hn": np.zeros(n),
         "rain": np.zeros(n), "wind": np.full(n, 10.0), "rad": np.full(n, 3.0)}
    w.update(over)
    return w


def _sim(w):
    rows, layers = snowsim.run(w["tmean"], w["tmin"], w["tmax"], w["hn"], w["rain"], w["wind"], w["rad"],
                               keep_last=True)
    return [dict(zip(snowsim.NAMES, r)) for r in rows], layers


def test_snow_piles_up_and_settles():
    hn = np.zeros(20)
    hn[2] = 50
    rows, _ = _sim(_winter(20, hn=hn, tmean=np.full(20, -2.0)))
    assert rows[1]["sim_depth"] == 0 and rows[2]["sim_depth"] == 50
    assert 30 < rows[19]["sim_depth"] < 48                 # settled, not gone


def test_thin_snow_in_long_cold_turns_weak_and_is_dangerous_once_buried():
    hn = np.zeros(40)
    hn[0], hn[30] = 25, 45
    rows, layers = _sim(_winter(40, hn=hn, tmean=np.full(40, -12.0)))
    assert rows[29]["sim_base_weak"] > 0.6                 # sugary after a month of cold
    assert rows[29]["sim_index"] == 0                      # nothing lies on it yet
    assert rows[30]["sim_index"] > 0.8 and rows[30]["sim_slab"] == pytest.approx(45, abs=1)
    assert rows[30]["sim_load3"] == 45 and layers[0].kind == "facet"


def test_deep_mild_snowpack_stays_well_bonded():
    hn = np.zeros(40)
    hn[0], hn[5], hn[30] = 120, 60, 40
    rows, _ = _sim(_winter(40, hn=hn, tmean=np.full(40, -2.0)))
    assert rows[30]["sim_index"] < 0.1


def test_frost_from_clear_calm_nights_is_buried_as_a_weak_layer():
    n = 20
    hn = np.zeros(n)
    hn[0], hn[12] = 150, 35                                # deep pack, so cold alone does not weaken it
    calm = _winter(n, hn=hn, tmean=np.full(n, -3.0), tmin=np.full(n, -9.0), rad=np.full(n, 5.0))   # cloudless
    rows, layers = _sim(calm)
    assert any(l.kind == "hoar" for l in layers) and rows[12]["sim_weak"] > 0.8
    windy = dict(calm, wind=np.full(n, 50.0))
    rows_w, layers_w = _sim(windy)
    assert not any(l.kind == "hoar" for l in layers_w) and rows_w[12]["sim_index"] < 0.2


def test_thaw_wets_the_surface_and_a_cold_night_makes_a_crust():
    n = 12
    hn = np.zeros(n)
    hn[0] = 100
    t = np.full(n, -4.0)
    t[5] = 4.0
    rows, layers = _sim(_winter(n, hn=hn, tmean=t, tmax=t + 3, tmin=t - 4))
    assert rows[5]["sim_wet"] == 1 and rows[5]["sim_depth"] < rows[4]["sim_depth"]
    assert rows[6]["sim_wet"] == 0 and rows[8]["sim_crust_days"] > 0 and layers[-1].kind == "crust"


def test_simulation_sentence_is_plain():
    row = dict(zip(snowsim.NAMES, [120, 0.8, 45, 30, 1.2, 0.8, 2, 0, 0]))
    assert snowsim.describe(list(row.values())) == \
        "Weak layer about 45 cm down, buried 2 days ago, with fresh snow loaded onto it in the last three days."
    assert snowsim.describe([5, 0, 0, 0, 0, 0, 0, 0, 0]) == "Hardly any snow."


def test_cloudy_nights_grow_no_frost_layer():
    n = 20
    hn = np.zeros(n)
    hn[0], hn[12] = 150, 35
    _, layers = _sim(_winter(n, hn=hn, tmean=np.full(n, -3.0), tmin=np.full(n, -9.0), rad=np.full(n, 2.0)))
    assert not any(l.kind == "hoar" for l in layers)


def test_high_stations_keep_only_those_at_1400_m_or_more():
    stats = {"R": {"lat": 47.0, "lon": 11.0}}
    st = [{"id": "valley", "lat": 47.0, "lon": 11.0, "alt": 950}, {"id": "ridge", "lat": 47.1, "lon": 11.1, "alt": 2300}]
    assert [s["id"] for s in features.high_stations(stats, st)["R"]] == ["ridge"]


def test_measured_wind_and_temperature_take_the_strongest_gust_and_skip_gaps():
    day = dt.date(2026, 1, 10)
    near = [{"id": "a", "alt": 2000.0}, {"id": "b", "alt": 3000.0}, {"id": "c", "alt": 1500.0}]
    empty = {k: {} for k in ("sd", "t", "tmax", "tmin", "wind", "gust")}
    tables = {"a": dict(empty, wind={"2026-01-10": 20.0}, gust={"2026-01-10": 60.0, "2026-01-08": 110.0},
                        tmax={"2026-01-10": -2.0}, tmin={"2026-01-10": -10.0},
                        t={"2026-01-10": -5.0, "2026-01-09": -9.0}),
              "b": dict(empty, wind={"2026-01-10": 40.0}, gust={"2026-01-10": 90.0}, tmax={"2026-01-10": -8.0}),
              "c": empty}
    wind, gust, gust3, tmax, tmin, warming, alt = features.weather_lags(near, tables, day)
    assert (wind, gust, gust3, tmax, tmin, warming, alt) == (30.0, 90.0, 110.0, -5.0, -10.0, 4.0, 2500.0)
    assert all(np.isnan(v) for v in features.weather_lags(near, {}, day))


# ------------------------------------------------------------ station archive

def _snapshot():
    return {"features": [
        {"id": "a1", "geometry": {"coordinates": [11.1, 47.2, 2419.0]},
         "properties": {"name": "Ridge", "LWD-Region": "AT-07-09 Grieskogelgruppe", "operator": "LWD Tirol",
                        "date": "2026-12-25T06:00:00+01:00", "LT": -4.4, "WG": 30.5, "WG_BOE": 61.0, "WR": 271.0, "HS": 120.0}},
        {"id": "b2", "geometry": {"coordinates": [12.0, 47.5]}, "properties": {"name": "Silent", "operator": "X"}}]}


def test_archive_rows_keep_stations_that_reported_and_skip_silent_ones():
    from lawine import archive
    out, places = archive.rows(_snapshot(), "2026-12-25T06:00")
    assert len(out) == 1 and list(places) == ["a1"]
    row = dict(zip(archive.HEADER, out[0]))
    assert row["snapshot"] == "06:00" and row["WG_BOE"] == 61.0 and row["N24"] is None
    assert places["a1"] == ["a1", "Ridge", "AT-07-09 Grieskogelgruppe", "LWD Tirol", 11.1, 47.2, 2419.0]


def test_archive_saves_a_complete_day_and_waits_on_an_incomplete_one(tmp_path, monkeypatch):
    from lawine import archive
    import json as _json
    monkeypatch.setattr(archive, "FOLDER", tmp_path)
    day = dt.date(2026, 12, 25)
    body = _json.dumps(_snapshot()).encode()
    assert archive.save_day(day, fetch=lambda u: body)[0] == 4       # one station, four snapshots
    back = archive.read_day(day)
    assert [r["snapshot"] for r in back] == ["00:00", "06:00", "12:00", "18:00"] and back[0]["WG"] == "30.5"
    first = archive.path(day).read_bytes()
    archive.save_day(day, fetch=lambda u: body)
    assert archive.path(day).read_bytes() == first                   # same data, same file
    other = dt.date(2026, 12, 26)
    assert archive.save_day(other, fetch=lambda u: None if "_18-00_" in u else body) is None
    assert not archive.path(other).exists()


def test_archive_station_list_grows_and_stays_sorted(tmp_path, monkeypatch):
    from lawine import archive
    monkeypatch.setattr(archive, "FOLDER", tmp_path)
    archive.update_places({"b": ["b", "Beta", "AT-07-01", "LWD", 11.0, 47.0, 2000.0]})
    archive.update_places({"a": ["a", "Alpha", "", "LWD", 12.0, 47.5, None]})
    lines = (tmp_path / "stations.csv").read_text().splitlines()
    assert lines == ["id,name,region,operator,lon,lat,alt", "a,Alpha,,LWD,12.0,47.5,", "b,Beta,AT-07-01,LWD,11.0,47.0,2000.0"]


def test_parts_of_a_split_region_inherit_its_old_rating_only_before_the_split():
    parents = {"AT-03-01-01": "AT-03-01", "AT-03-01-02": "AT-03-01"}
    old = {"level": 2}
    before = sources.inherit({"AT-03-01": old}, parents)
    assert before["AT-03-01-01"] is old and before["AT-03-01-02"] is old
    after = sources.inherit({"AT-03-01-01": {"level": 3}, "AT-03-01": old}, parents)
    assert "AT-03-01-02" not in after and after["AT-03-01-01"]["level"] == 3


def test_only_regions_a_service_has_rated_lately_get_a_level():
    day = dt.date(2026, 12, 26)
    assert build.rated_regions({day: {"AT-07-01": {}}, day - dt.timedelta(days=2): {"AT-06-14-01": {}}}) == \
        {"AT-07-01", "AT-06-14-01"}


def _split_day():
    """Typical spring bulletin: low in the morning, considerable from wet snow in the afternoon."""
    both = {"lower": None, "upper": None}
    return {"level": 3, "ratings": [dict(both, level=1, period="earlier"), dict(both, level=3, period="later")],
            "problems": [dict(both, type="wet_snow", aspects=[], level=3, period="later")]}


def test_a_morning_and_afternoon_rating_is_followed_half_by_half():
    assert build.half_levels(_split_day()) == [1, 3]
    sub = {k: np.full((24, 5, 8), 0.5) for k in ("new_snow", "wind_slab", "wet_snow")}
    field = build.day_field(sub, _split_day(), np.zeros((5, 8)), 3, 2200)
    assert field.shape == (24, 5, 8)
    assert field[13].min() > 3 * field[9].max()            # the afternoon carries the danger
    assert physics.window(field.mean(axis=(1, 2)), list(range(24))) == (12, 24)


def test_an_all_day_rating_has_no_halves_and_a_steady_day_stays_flat():
    rec = {"level": 3, "ratings": [{"level": 3, "lower": None, "upper": None, "period": "all_day"}], "problems": []}
    assert build.half_levels(rec) is None and build.half_levels(None) is None
    sub = {k: np.full((24, 5, 8), 0.5) for k in ("new_snow", "wind_slab", "wet_snow")}
    field = build.day_field(sub, rec, np.zeros((5, 8)), 3, 2200)
    assert np.ptp(field) < 1e-9


def test_the_sun_is_an_hour_later_on_the_clock_in_summer_time():
    noon = [dt.datetime(2026, 1, 15, 12), dt.datetime(2026, 4, 15, 12)]
    assert physics.winter_clock(noon).tolist() == [12.0, 11.0]


# ------------------------------------------------------- check against accidents

def test_accidents_without_a_place_height_or_direction_are_left_out():
    from lawine import accident_check as ac
    good = {"country_id": 1, "datum": "2024-02-03 13:20:00", "elevation": 2300, "latitude": 47.1, "longitude": 11.2,
            "aspect_id": 2, "valid_time": True}
    raw = [good, dict(good, country_id=2), dict(good, elevation=None), dict(good, aspect_id=9),
           dict(good, datum="2019-02-03 13:20:00"), dict(good, valid_time=False)]
    out = ac.accidents(raw)
    assert len(out) == 2
    assert out[0]["aspect"] == terrain.ASPECTS.index("NE") and out[0]["hour"] == 13
    assert terrain.BANDS[out[0]["band"]] == 2250
    assert out[1]["hour"] is None                          # time not known: used for the slope only


def test_a_flat_picture_scores_a_coin_toss_and_a_right_one_scores_high():
    from lawine import accident_check as ac
    assert ac.better_than_others(1.0, np.ones(10)) == 0.5
    assert ac.better_than_others(2.0, np.array([1.0, 1.0, 2.0, 3.0])) == pytest.approx(0.625)
    s = ac.summary([0.9] * 30, [dt.date(2024, 1, 1 + i) for i in range(30)])
    assert s["score"] == s["low"] == s["high"] == 0.9 and s["n"] == 30


def test_starter_files_fill_gaps_but_never_replace_newer_work(tmp_path):
    from lawine import starter
    src, folder = tmp_path / "a.json", tmp_path / "starter"
    src.write_text("packed")
    starter.pack({"a.json.gz": src}, folder)
    target = tmp_path / "clean" / "a.json"
    assert starter.unpack({"a.json.gz": target}, folder) == ["a.json.gz"] and target.read_text() == "packed"
    target.write_text("newer")
    assert starter.unpack({"a.json.gz": target}, folder) == [] and target.read_text() == "newer"


def test_the_repo_carries_every_starter_file_the_daily_job_needs():
    from lawine import starter
    assert all((starter.FOLDER / name).stat().st_size > 1000 for name in starter.parts())


def test_the_running_winter_gets_only_its_missing_days(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(sources, "CACHE", tmp_path)
    (tmp_path / "weather").mkdir()
    file = tmp_path / "weather" / "hist-2026.json"
    days = [f"2026-12-{d:02d}" for d in range(1, 11)]
    file.write_text(json.dumps({"A": {"time": days, "v": list(range(10))}}))
    asked = []

    def fetch(key, wanted, start, end):
        asked.append((str(start), str(end)))
        t = [str(start + dt.timedelta(days=k)) for k in range((end - start).days + 1)]
        return {"A": {"time": t, "v": [100] * len(t)}}

    features._top_up("weather/hist", fetch, ["A"], 2026, dt.date(2026, 12, 12))
    out = json.loads(file.read_text())["A"]
    assert asked == [("2026-12-08", "2026-12-12")]
    assert out["time"] == [f"2026-12-{d:02d}" for d in range(1, 13)]
    assert out["v"] == list(range(7)) + [100] * 5
    features._top_up("weather/hist", fetch, ["A"], 2026, dt.date(2026, 12, 12))
    assert len(asked) == 1                                 # already up to date: nothing fetched


# ------------------------------------------------------- when to publish again

def _page(made, second_day="model"):
    return {"generated": made, "dates": ["2026-12-27", "2026-12-28"],
            "regions": [{"id": "AT-07-01", "days": [{"source": "official"}, {"source": second_day}]}]}


def test_the_page_is_rebuilt_when_tomorrows_bulletin_comes_out_and_only_once():
    from lawine import due
    at = lambda h, d=27: dt.datetime(2026, 12, d, h, 45, tzinfo=due.VIENNA)
    noon = "2026-12-27T12:49+01:00"
    assert due.reason(_page(noon), at(16), set()) == ""
    assert "Tirol" in due.reason(_page(noon), at(17), {"AT-07"})
    assert due.reason(_page("2026-12-27T17:20+01:00", "official"), at(18), {"AT-07"}) == ""
    assert due.reason(_page(noon), at(17), {"AT-02"}) == ""       # a province the page does not show


def test_the_page_is_rebuilt_on_a_new_day_and_after_the_morning_update():
    from lawine import due
    early, late = (dt.datetime(2026, 12, 27, h, 0, tzinfo=due.VIENNA) for h in (6, 9))
    assert due.reason(None, early, set())
    assert "another day" in due.reason(_page("2026-12-27T20:00+01:00"), late + dt.timedelta(days=1), set())
    page = _page("2026-12-27T05:20+01:00")
    assert due.reason(page, early, set()) == "" and "morning" in due.reason(page, late, set())


def test_a_stretch_that_covers_most_of_the_day_is_called_all_day():
    long, short = np.full(24, 0.5), np.full(24, 0.5)
    long[0:20], short[12:16] = 1.0, 1.0
    assert physics.window(long, list(range(24))) is None
    assert physics.window(short, list(range(24))) == (12, 16)


def test_yesterdays_level_is_known_or_left_open():
    day = dt.date(2026, 12, 26)
    b = {day: {"AT-07-01": {"level": 4}}}
    assert build.level_on(b, day, "AT-07-01") == 4
    assert build.level_on(b, day, "AT-07-02") is None and build.level_on({}, day, "AT-07-01") is None


def test_a_refused_weather_download_falls_back_to_a_recent_forecast_only(tmp_path, monkeypatch):
    import json
    import os
    import time
    monkeypatch.setattr(sources, "CACHE", tmp_path)

    def refuse(*a, **k):
        raise RuntimeError("429")
    monkeypatch.setattr(sources, "_open_meteo", refuse)
    file = tmp_path / "weather" / "forecast.json"
    file.parent.mkdir()
    old = {"A": {"daily": {}, "hourly": {k: [] for k in sources.HOURLY.split(",")}}}
    file.write_text(json.dumps(old))
    os.utime(file, (time.time() - 6 * 3600,) * 2)
    assert sources.weather_forecast({"A": (47, 11, 2000)}) == old
    os.utime(file, (time.time() - 30 * 3600,) * 2)             # too old to be honest about
    with pytest.raises(RuntimeError):
        sources.weather_forecast({"A": (47, 11, 2000)})


def test_a_refused_top_up_keeps_what_is_there(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(sources, "CACHE", tmp_path)
    file = tmp_path / "hist-2026.json"
    file.write_text(json.dumps({"A": {"time": ["2026-12-01"], "v": [1]}}))

    def refuse(*a):
        raise RuntimeError("429")
    features._top_up("hist", refuse, ["A"], 2026, dt.date(2026, 12, 3))
    assert json.loads(file.read_text())["A"]["v"] == [1]


def test_runs_named_by_a_number_are_called_piste():
    assert [build.run_name(x) for x in ("7", "2a", "R3", "Kandahar", "9;32", "Ost;Ost")] == \
        ["Piste 7", "Piste 2a", "Piste R3", "Kandahar", "9 / 32", "Ost"]


def test_python_reads_the_shared_example_bulletin_like_the_page_does():
    import json
    doc = json.loads((sources.ROOT / "tests" / "fixtures" / "bulletin.json").read_text())
    got = sources.parse_bulletin(doc)
    assert sorted(got) == ["AT-07-01", "AT-07-02"]
    assert got["AT-07-01"]["level"] == 3 and build.half_levels(got["AT-07-01"]) == [1, 3]
    assert got["AT-07-01"]["problems"][0]["upper"] == "2600"
    assert got["AT-07-02"]["level"] == 4 and build.half_levels(got["AT-07-02"]) is None


# ------------------------------------------------------------ outlook record

def _outlook(official_days, shown, model):
    days = [{"level": s, "model_level": m, "source": "official" if k < official_days else "model"}
            for k, (s, m) in enumerate(zip(shown, model))]
    return {"generated": "2026-12-01T12:00+01:00", "dates": [f"2026-12-0{k + 1}" for k in range(len(days))],
            "regions": [{"id": "A", "days": days}]}


def test_the_first_outlook_of_a_day_is_kept_and_never_rewritten(tmp_path):
    from lawine import record
    assert record.save(_outlook(1, [2, 3, 3], [2, 3, 3]), tmp_path)
    before = (tmp_path / "2026-12-01.json").read_text()
    assert not record.save(_outlook(1, [2, 1, 1], [2, 1, 1]), tmp_path)
    assert (tmp_path / "2026-12-01.json").read_text() == before


def test_days_ahead_are_counted_from_the_last_official_level(tmp_path):
    import json
    from lawine import record
    truth = {1: 2, 2: 3, 3: 3}
    official = lambda day: {"A": {"level": truth[day.day]}}
    today = dt.date(2026, 12, 3)

    def graded(o):
        folder = tmp_path / str(o["regions"][0]["days"][1]["source"])
        record.save(o, folder)
        return record.grade([json.loads((folder / "2026-12-01.json").read_text())], official, today)

    noon = graded(_outlook(1, [2, 3, 2], [2, 3, 2]))              # knows only day 1
    assert noon["1"]["model"] == 1 and noon["1"]["stays_the_same"] == 0
    assert noon["2"]["model"] == 0 and noon["2"]["too_low"] == 1
    evening = graded(_outlook(2, [2, 3, 3], [2, 2, 3]))           # knows day 2 as well
    assert list(evening) == ["1"] and evening["1"]["n"] == 2
    assert evening["1"]["model"] == 0.5 and evening["1"]["stays_the_same"] == 0.5


def test_days_without_a_bulletin_yet_are_not_graded():
    from lawine import record
    o = {"dates": ["2026-12-01", "2026-12-02"], "levels": {"A": {"shown": [2, 2], "model": [2, 2], "official_days": 1}}}
    assert record.grade([o], lambda d: {"A": {"level": 2}}, dt.date(2026, 12, 1)) == {}


def test_a_ski_area_written_two_ways_gets_its_usual_spelling():
    m = build.one_spelling(["St Johann", "St Johann", "St. Johann", "Obertauern"])
    assert m == {"St Johann": "St Johann", "St. Johann": "St Johann", "Obertauern": "Obertauern"}


def test_the_page_gets_the_bulletins_levels_by_height():
    rec = {"ratings": [{"level": 3, "lower": "2400", "upper": None, "period": "all_day"}]}
    assert build.page_ratings(rec) == rec["ratings"]
    assert build.page_ratings(None) == []


def test_a_download_cut_off_half_way_leaves_the_old_file(tmp_path, monkeypatch):
    from pathlib import Path
    file = tmp_path / "a" / "x.json"
    sources.save(file, b"old")
    real = Path.write_bytes

    def cut_off(self, body):
        real(self, body[:2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", cut_off)
    with pytest.raises(OSError):
        sources.save(file, b"brand new")
    assert file.read_bytes() == b"old"


def test_a_broken_bulletin_is_asked_for_again(tmp_path, monkeypatch):
    answers = [b"<html>try later</html>", b'{"bulletins": []}']
    monkeypatch.setattr(sources, "CACHE", tmp_path)
    monkeypatch.setattr(sources, "http", lambda url: answers.pop(0))
    day, today = dt.date(2026, 1, 5), dt.date(2026, 2, 1)
    assert sources.bulletin("AT-07", day, today) is None
    assert sources.bulletin("AT-07", day, today) == {"bulletins": []}


def test_a_wrong_request_is_not_repeated_but_a_busy_server_is(monkeypatch):
    import io
    import urllib.error
    asked, waits = [], []

    def server(code):
        def answer(req, timeout):
            asked.append(code)
            raise urllib.error.HTTPError(req.full_url, code, "", {}, io.BytesIO(b"no"))
        return answer

    monkeypatch.setattr(sources.time, "sleep", waits.append)
    for code, times in ((400, 1), (503, 4)):
        asked.clear()
        monkeypatch.setattr(sources.urllib.request, "urlopen", server(code))
        with pytest.raises(RuntimeError):
            sources.http("https://example.org")
        assert len(asked) == times
    assert waits == [5, 10, 15]


def test_a_freshly_buried_layer_reads_naturally():
    from lawine import snowsim
    row = dict.fromkeys(snowsim.NAMES, 0.0) | {"sim_depth": 90, "sim_weak": 0.6, "sim_slab": 40}
    said = [snowsim.describe((row | {"sim_buried_days": d}).values()) for d in (0, 1, 12)]
    assert said == [f"Weak layer about 40 cm down, buried {w}." for w in ("today", "yesterday", "12 days ago")]


def test_the_archive_command_explains_a_wrong_option():
    from lawine import archive
    assert archive.days_wanted([]) == 5
    assert archive.days_wanted(["--days", "7"]) == 7
    for wrong in (["--days"], ["--days", "x"], ["--days", "0"], ["--day", "7"]):
        with pytest.raises(SystemExit, match="--days NUMBER"):
            archive.days_wanted(wrong)


def test_the_build_command_stops_at_an_unknown_option():
    assert build.options([]) == {"retrain": False, "light": False}
    assert build.options(["--light"]) == {"retrain": False, "light": True}
    with pytest.raises(SystemExit, match="unknown option --trian"):
        build.options(["--trian"])


def test_new_year_does_not_start_a_new_winter():
    assert sources.winter_of(dt.date(2026, 12, 31)) == sources.winter_of(dt.date(2027, 1, 1)) == 2026
    assert sources.winter_of(dt.date(2026, 11, 1)) == 2026 and sources.winter_of(dt.date(2026, 10, 31)) == 2025
    days = sources.winter_days(2026, dt.date(2027, 1, 2))
    assert days[-3:] == [dt.date(2026, 12, 31), dt.date(2027, 1, 1), dt.date(2027, 1, 2)]
    assert sources.winter_days(2027, dt.date(2027, 1, 2)) == []


def test_the_page_is_rebuilt_on_new_years_day():
    from lawine import due
    live = {"dates": ["2026-12-31", "2027-01-01"], "generated": "2026-12-31T21:00+01:00", "regions": []}
    assert due.reason(live, dt.datetime(2026, 12, 31, 23, 50, tzinfo=due.VIENNA), set()) == ""
    assert due.reason(live, dt.datetime(2027, 1, 1, 0, 10, tzinfo=due.VIENNA), set()) == "the page is from another day"


def test_an_outlook_across_new_year_is_graded():
    from lawine import record
    o = {"dates": ["2026-12-31", "2027-01-01"], "levels": {"A": {"shown": [2, 3], "model": [2, 3], "official_days": 1}}}
    got = record.grade([o], lambda d: {"A": {"level": 3}}, dt.date(2027, 1, 1))
    assert got["1"]["model"] == 1 and got["1"]["stays_the_same"] == 0


def test_every_file_the_page_names_exists():
    import json
    import re
    web = sources.ROOT / "web"
    html = (web / "index.html").read_text()
    local = [x for x in re.findall(r'(?:href|src)="([^"#]+)"', html) if "://" not in x]
    icons = [i["src"] for i in json.loads((web / "manifest.webmanifest").read_text())["icons"]]
    preview = re.search(r'og:image" content="https://pkusch.github.io/lawine/([^"]+)"', html)[1]
    assert {"app.js", "lib.js", "style.css", "manifest.webmanifest"} <= set(local)
    for name in local + icons + [preview]:
        assert (web / name).is_file(), name
