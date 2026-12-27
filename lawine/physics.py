"""Hour-by-hour layer: where on the mountain and at what time of day.

The danger level says how bad a day is in a region. This module spreads that
over the day and over the mountain: for every hour, height band and compass
direction it gives a 0..1 strength for each avalanche problem.

  new snow     fresh snow of the last 24-72 hours, counted where it fell as snow
  wind slab    snow the wind has moved onto the sheltered (lee) side
  wet snow     rain on snow, thaw, and sun on the slope at that hour
  old snow     weak layers and gliding snow: weather cannot see these, so they
               are taken from the official bulletin and carried forward
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import numpy as np

from .terrain import ASPECTS, BANDS

LAPSE = -0.0065                       # degrees C per metre of height
ASPECT_DEG = np.arange(8) * 45.0
PROBLEMS = ["new_snow", "wind_slab", "wet_snow", "old_snow"]
LABEL = {"new_snow": "new snow", "wind_slab": "wind slab", "wet_snow": "wet snow", "old_snow": "weak old snow",
         "persistent_weak_layers": "weak old snow", "gliding_snow": "gliding snow"}


def _arr(v):
    a = np.array([np.nan if x is None else x for x in v], dtype=float)
    if np.isnan(a).any():
        idx, ok = np.arange(len(a)), ~np.isnan(a)
        a = np.interp(idx, idx[ok], a[ok]) if ok.any() else np.zeros_like(a)
    return a


def _trail(a: np.ndarray, hours: int) -> np.ndarray:
    """Sum over the trailing window, per hour (axis 0)."""
    c = np.cumsum(a, axis=0)
    out = c.copy()
    out[hours:] = c[hours:] - c[:-hours]
    return out


def winter_clock(times: list[dt.datetime]) -> np.ndarray:
    """Hour of the day by winter time. The sun does not move its noon when the clocks go forward."""
    zone = ZoneInfo("Europe/Vienna")
    return np.array([t.hour - t.replace(tzinfo=zone).dst().total_seconds() / 3600 for t in times], float)


def sun_factor(hours: np.ndarray, doy: np.ndarray) -> np.ndarray:
    """How directly the sun shines on each compass direction at each local hour (hours x 8)."""
    az = 180.0 + 15.0 * (hours - 12.3)                               # rough sun direction
    up = np.clip(np.sin(np.pi * (hours - 7.5) / 9.5), 0, 1)          # winter day, about 07:30-17:00
    spring = np.clip((doy - 60) / 60.0, 0, 1)                         # longer, higher sun from March
    up = np.clip(up + 0.25 * spring * ((hours >= 6.5) & (hours <= 18.5)), 0, 1)
    facing = np.clip(np.cos(np.radians(ASPECT_DEG[None, :] - az[:, None])), 0, 1)
    return up[:, None] * (0.15 + 0.85 * facing)


def hourly_hazard(hourly: dict, ref_m: float, max_m: float) -> dict:
    """Problem strengths for one region.

    Returns times, and for each weather problem an array [hour, band, aspect] in 0..1.
    """
    times = [dt.datetime.fromisoformat(t) for t in hourly["time"]]
    n = len(times)
    hrs = winter_clock(times)
    doy = np.array([t.timetuple().tm_yday for t in times], float)
    t_ref = _arr(hourly["temperature_2m"])
    precip_snow = _arr(hourly["snowfall"])                            # cm at the reference height
    rain = _arr(hourly["rain"])                                       # mm at the reference height
    wind = _arr(hourly["wind_speed_10m"])
    gust = _arr(hourly["wind_gusts_10m"])
    wdir = _arr(hourly["wind_direction_10m"])
    rad = _arr(hourly["shortwave_radiation"])

    bands = np.array(BANDS, float)
    temp = t_ref[:, None] + LAPSE * (bands[None, :] - ref_m)          # hour x band
    water = precip_snow / 0.7 + rain                                  # mm; the weather service counts 0.7 cm snow per mm
    is_snow = temp <= 0.8
    snow_b = np.where(is_snow, water[:, None] * (1 + 0.0004 * (bands[None, :] - ref_m)), 0.0)   # cm at 1 cm per mm, a bit more higher up
    rain_b = np.where(is_snow, 0.0, water[:, None])

    # ---- new snow: 24 h amount plus half of the two days before, against a 40 cm yardstick
    hn24 = _trail(snow_b, 24)
    hn72 = _trail(snow_b, 72)
    windy = np.clip((wind - 15.0) / 35.0, 0, 1)[:, None]
    crit = 40.0 - 15.0 * windy                                        # wind makes less snow enough
    new = np.clip((hn24 + 0.4 * (hn72 - hn24)) / crit, 0, 1)

    # ---- wind slab: transport builds a load on the lee side, which then settles (half-life ~36 h)
    loose = np.clip(hn72 / 8.0, 0.15, 1)                              # hour x band
    exposure = np.clip((bands - 1400.0) / 800.0, 0.3, 1.0)[None, :]   # more wind above the treeline
    eff = np.maximum(wind, 0.6 * gust)
    move = np.clip((eff - 22.0) / 30.0, 0, 1.5)[:, None] * loose * exposure
    lee = (wdir + 180.0) % 360.0
    lobe = np.clip(np.cos(np.radians(ASPECT_DEG[None, :] - lee[:, None])), 0, 1) ** 1.5   # hour x aspect
    lobe = 0.05 + 0.95 * lobe                                         # the windward side gets very little
    slab = np.zeros((n, len(BANDS), 8))
    load = np.zeros((len(BANDS), 8))
    for i in range(n):
        warm = np.clip(temp[i] / 4.0, 0, 1)[:, None]
        load = load * (0.981 - 0.02 * warm) + 0.08 * move[i][:, None] * lobe[i][None, :]
        slab[i] = np.clip(load, 0, 1)

    # ---- wet snow: rain, thaw without a night freeze, and sun on the slope
    sun = sun_factor(hrs, doy) * (rad / 500.0)[:, None]               # hour x aspect
    thaw = np.clip(temp / 6.0, 0, 1)                                  # hour x band
    warm24 = np.clip(_trail(np.clip(temp, 0, None), 24) / 60.0, 0, 1)  # no refreeze
    rain24 = np.clip(_trail(rain_b, 24) / 12.0, 0, 1)
    near_zero = np.clip((temp + 4.0) / 4.0, 0, 1)                     # sun only matters near melting
    wet = np.clip(0.9 * rain24[:, :, None] + (0.45 * thaw + 0.35 * warm24)[:, :, None]
                  + 0.75 * near_zero[:, :, None] * sun[:, None, :], 0, 1)

    top = np.array([b - 250 <= max_m for b in BANDS])                 # bands that exist in the region
    top[0] = True                                                     # the lowest band takes everything below it
    for a in (new, slab, wet):
        a[:, ~top] = 0
    new3 = np.repeat(new[:, :, None], 8, axis=2)
    return {"times": times, "temp": temp, "new_snow": new3, "wind_slab": slab, "wet_snow": wet,
            "bands_present": top, "hn24": hn24, "wind": wind, "wdir": wdir, "rain24": _trail(rain_b, 24)}


def problem_mask(problems: list[dict], kinds: tuple[str, ...]) -> np.ndarray:
    """Band x aspect weights (0..1) where the official bulletin places these problems."""
    m = np.zeros((len(BANDS), 8))
    for p in problems:
        if p.get("type") not in kinds:
            continue
        lo = _bound(p.get("lower"), 0)
        hi = _bound(p.get("upper"), 9999)
        bands_ok = np.array([(b + 250 > lo) and (b - 250 < hi) for b in BANDS], float)
        asp = np.array([1.0 if a in (p.get("aspects") or ASPECTS) else 0.0 for a in ASPECTS])
        strength = {1: 0.3, 2: 0.5, 3: 0.75, 4: 1.0, 5: 1.0}.get(p.get("level") or 3, 0.75)
        m = np.maximum(m, strength * bands_ok[:, None] * asp[None, :])
    return m


def _bound(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 2000.0 if v == "treeline" else default


def combine(h: dict, official: dict | None, old_snow: np.ndarray) -> np.ndarray:
    """One 0..1 strength per hour, band and aspect, mixing all problems.

    old_snow is the band x aspect field carried over from the bulletin. Where a
    bulletin for the day exists, its own aspects and heights focus the picture.
    """
    parts = [h["new_snow"], h["wind_slab"], h["wet_snow"], np.broadcast_to(old_snow, h["wet_snow"].shape)]
    total = 1.0 - np.prod([1.0 - 0.999 * p for p in parts], axis=0)
    if official:
        core = problem_mask(official["problems"], ("new_snow", "wind_slab", "wet_snow", "persistent_weak_layers",
                                                   "gliding_snow", "no_distinct_avalanche_problem",
                                                   "favourable_situation", "cornices"))
        if core.any():
            total = total * (0.35 + 0.65 * core[None, :, :]) + 0.25 * core[None, :, :]
    return np.clip(total, 0, 1)


def window(curve: np.ndarray, hours: list[int]) -> tuple[int, int] | None:
    """The stretch of the day where the curve is within 15% of its peak.
    None if the curve is flat, or if that stretch is 18 hours or more: '00:00 to 20:00' helps nobody."""
    if curve.max() <= 0 or (curve.max() - curve.min()) < 0.12 * curve.max():
        return None
    hot = curve >= 0.85 * curve.max()
    peak = int(curve.argmax())
    a = b = peak
    while a > 0 and hot[a - 1]:
        a -= 1
    while b < len(curve) - 1 and hot[b + 1]:
        b += 1
    if b - a + 1 >= 18:
        return None
    return hours[a], hours[b] + 1
