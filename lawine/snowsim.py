"""A simple day-by-day simulation of the snow layers in one region.

The weather of the whole winter is replayed from the first snowfall. Each
snowfall becomes a layer. Layers settle, melt, refreeze into crusts, and can
turn weak in two ways that avalanche forecasters watch for:

  - long cold spells over thin snow turn it sugary (facets, depth hoar)
  - clear, calm, cold nights grow feathery frost on the surface (surface
    hoar), which becomes a weak layer once the next snowfall buries it

The simulation then reports the weakest buried layer, how much snow lies on
it, and how much of that arrived in the last three days.

This is a much simpler cousin of research models such as SNOWPACK (SLF) and
Crocus (Meteo-France). It uses daily weather at one height on a shaded slope,
so treat its layers as a rough sketch, not a snow profile.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

NAMES = ["sim_depth", "sim_weak", "sim_slab", "sim_load3", "sim_index", "sim_base_weak", "sim_buried_days",
         "sim_wet", "sim_crust_days"]


@dataclass
class Layer:
    h: float            # thickness, cm
    age: int = 0        # days since it fell
    weak: float = 0.0   # 0 = well bonded, 1 = very weak
    kind: str = "new"   # new, round, facet, hoar, crust, wet
    buried: int = 0     # days since something fell on top


def step(layers: list[Layer], hoar: float, tmean: float, tmin: float, tmax: float, hn: float, rain: float,
         wind: float, clear: float) -> float:
    """Advance the layers by one day. Returns the surface-frost amount carried to the next day."""
    depth = sum(l.h for l in layers)

    # settle and age
    for i, l in enumerate(layers):
        warm = 1.0 + max(0.0, tmean + 3.0) / 6.0
        l.h *= 1.0 - (0.06 if l.kind == "new" else 0.008) * warm
        l.age += 1
        if i < len(layers) - 1:
            l.buried += 1
        if l.kind == "new" and l.age >= 3:
            l.kind = "round"

    # melt from the top, and rain soaking in
    melt = 0.5 * max(0.0, tmean) + 0.15 * max(0.0, tmax - 4.0) + 0.12 * rain
    wet_today = melt > 0.3 or rain >= 2.0
    while melt > 0 and layers:
        top = layers[-1]
        take = min(top.h, melt)
        top.h -= take
        melt -= take
        if top.h <= 0.2:
            layers.pop()
    if layers and wet_today:
        layers[-1].kind, layers[-1].weak = "wet", max(0.0, layers[-1].weak - 0.3)
        hoar = 0.0
    elif layers and layers[-1].kind == "wet" and tmin < -2.0:
        layers[-1].kind = "crust"                                  # refrozen

    # cold over thin snow: the temperature step through the pack turns grains sugary
    depth = sum(l.h for l in layers)
    if depth > 3:
        gradient = max(0.0, -tmean) / (depth / 100.0)              # degrees C per metre
        above = 0.0
        for l in reversed(layers):
            near_surface = above < 25.0
            if l.kind not in ("crust", "wet"):
                if gradient > 10.0 and (near_surface or depth < 70.0):
                    l.weak = min(1.0, l.weak + 0.035 * min(gradient / 10.0, 3.0))
                elif l.kind != "hoar":
                    l.weak = max(0.0, l.weak - (0.012 if tmean < -3 else 0.03))   # slow healing
                else:
                    l.weak = max(0.3, l.weak - 0.006)              # buried surface hoar lasts for weeks
                if l.weak >= 0.5 and l.kind in ("new", "round"):
                    l.kind = "facet"
                elif l.weak < 0.3 and l.kind == "facet":
                    l.kind = "round"
            above += l.h

    # frost feathers grow on clear, calm, cold nights with no new snow
    if layers and hn < 1 and clear >= 0.7 and wind < 20 and tmin < -6 and not wet_today:
        hoar = min(1.0, hoar + 0.34)
    elif wind >= 35 or wet_today:
        hoar = 0.0                                                 # blown away or melted

    # snowfall: a new layer, and whatever frost was on the surface is now buried
    if hn >= 1.0:
        if hoar >= 0.6 and layers and wind < 45:
            layers.append(Layer(h=0.5, weak=0.6 + 0.35 * hoar, kind="hoar"))
        elif layers and layers[-1].kind == "crust" and tmean < -4 and hn >= 5:
            layers[-1].weak = max(layers[-1].weak, 0.45)           # poor bond on a crust
        hoar = 0.0
        if layers and layers[-1].kind == "new" and layers[-1].age <= 1:
            layers[-1].h += hn
        else:
            layers.append(Layer(h=hn))
    return hoar


def summary(layers: list[Layer], recent: list[float]) -> list[float]:
    """The numbers the danger model reads, from the current layers."""
    depth = sum(l.h for l in layers)
    best = (0.0, 0.0, 0.0, 0.0)                                    # index, weakness, slab, buried days
    above = 0.0
    for i in range(len(layers) - 1, -1, -1):
        l = layers[i]
        if i < len(layers) - 1 and l.weak > 0.2 and above >= 10.0:
            reach = float(np.clip(above / 30.0, 0, 1) * np.clip((170.0 - above) / 70.0, 0, 1))   # 30-100 cm is worst
            idx = l.weak * reach
            if idx > best[0]:
                best = (idx, l.weak, above, float(l.buried))
        above += l.h
    load3 = float(sum(recent[-3:]))
    index = best[0] * (1.0 + min(load3, 60.0) / 40.0)
    top = layers[-1] if layers else None
    crust_days = float(top.age) if top and top.kind == "crust" else 0.0
    return [depth, best[1], best[2], load3 if best[0] > 0 else 0.0, index,
            layers[0].weak if layers else 0.0, best[3], 1.0 if top and top.kind == "wet" else 0.0, crust_days]


def clear_sky(doy: float) -> float:
    """Roughly the sunshine energy of a cloudless day at 47 degrees north, MJ per square metre."""
    return 15.5 - 10.5 * np.cos(2 * np.pi * (doy + 10) / 365.0)


def run(tmean, tmin, tmax, hn, rain, wind, rad, doy=None, keep_last: bool = False):
    """Replay a winter. Returns one row of NAMES per day (and the final layers if asked).
    doy: day of the year for each day (mid-January is assumed when left out)."""
    n = len(tmean)
    out = np.zeros((n, len(NAMES)))
    layers: list[Layer] = []
    hoar = 0.0
    for i in range(n):
        clear = float(rad[i] / clear_sky(15.0 if doy is None else doy[i]))   # share of a cloudless day's sun
        hoar = step(layers, hoar, float(tmean[i]), float(tmin[i]), float(tmax[i]), float(hn[i]), float(rain[i]),
                    float(wind[i]), clear)
        out[i] = summary(layers, list(hn[max(0, i - 2):i + 1]))
    return (out, layers) if keep_last else out


def describe(row) -> str:
    """One plain sentence about the simulated layers."""
    r = dict(zip(NAMES, row))
    if r["sim_depth"] < 15:
        return "Hardly any snow."
    if r["sim_weak"] >= 0.35 and r["sim_slab"] >= 10:
        days = round(r["sim_buried_days"])
        when = "today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago"
        return (f"Weak layer about {r['sim_slab']:.0f} cm down, buried {when}"
                + (", with fresh snow loaded onto it in the last three days." if r["sim_load3"] >= 10 else "."))
    if r["sim_wet"]:
        return "The surface is wet."
    return "No marked weak layer."
