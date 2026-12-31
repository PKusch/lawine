"""Terrain: how much steep ground sits above each piste and around each summit.

For every piste we measure the hectares of possible avalanche starting ground
(30 to 60 degrees steep) that lies above it, faces it, and is close enough
that a slide could reach it. The result is split by height band and by the
compass direction the slope faces, so the daily forecast can be laid over it.
"""
from __future__ import annotations

import functools
import io
import json
import math
from collections import defaultdict

import numpy as np
import shapely
from PIL import Image
from shapely.geometry import shape

from . import sources

Z = 12                                   # about 26 m per pixel in Austria
BANDS = [1250, 1750, 2250, 2750, 3250]   # centres of 500 m height bands
ASPECTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
REACH = math.tan(math.radians(25))       # flattest line a slide is assumed to travel
STEEP = (30.0, 60.0)


def band_index(elev):
    return np.clip(((np.asarray(elev) - 1000) // 500).astype(int), 0, len(BANDS) - 1)


def aspect_index(deg):
    return (np.round(np.asarray(deg) / 45.0).astype(int)) % 8


def to_pixel(lat, lon, z=Z):
    n = 256 * 2 ** z
    x = (np.asarray(lon, float) + 180.0) / 360.0 * n
    y = (1 - np.arcsinh(np.tan(np.radians(np.asarray(lat, float)))) / math.pi) / 2 * n
    return x, y


def metres_per_pixel(lat, z=Z):
    return 40075016.686 * math.cos(math.radians(lat)) / (256 * 2 ** z)


@functools.lru_cache(maxsize=400)
def tile(z: int, x: int, y: int) -> np.ndarray:
    body = sources.dem_tile(z, x, y)
    a = np.asarray(Image.open(io.BytesIO(body)).convert("RGB"), dtype=np.float32)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def mosaic(x0: int, y0: int, x1: int, y1: int, z=Z) -> np.ndarray:
    """Heights for the global pixel box [x0,x1) x [y0,y1)."""
    out = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    for ty in range(y0 // 256, (y1 - 1) // 256 + 1):
        for tx in range(x0 // 256, (x1 - 1) // 256 + 1):
            t = tile(z, tx, ty)
            ax0, ay0 = max(x0, tx * 256), max(y0, ty * 256)
            ax1, ay1 = min(x1, tx * 256 + 256), min(y1, ty * 256 + 256)
            out[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0] = t[ay0 - ty * 256:ay1 - ty * 256, ax0 - tx * 256:ax1 - tx * 256]
    return out


def slope_aspect(elev: np.ndarray, res: float):
    gy, gx = np.gradient(elev, res)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    aspect = np.degrees(np.arctan2(-gx, gy)) % 360   # compass direction the slope faces
    return slope, aspect


def tiles_for(lat, lon, pad_m=900.0) -> set[tuple[int, int, int]]:
    x, y = to_pixel(lat, lon)
    pad = pad_m / metres_per_pixel(float(np.mean(lat)))
    return {(Z, tx, ty)
            for tx in range(int((x.min() - pad) // 256), int((x.max() + pad) // 256) + 1)
            for ty in range(int((y.min() - pad) // 256), int((y.max() + pad) // 256) + 1)}


def _window(lat, lon, pad_m):
    res = metres_per_pixel(float(np.mean(lat)))
    px, py = to_pixel(lat, lon)
    pad = int(pad_m / res) + 2
    x0, y0 = int(px.min()) - pad, int(py.min()) - pad
    x1, y1 = int(px.max()) + pad + 1, int(py.max()) + pad + 1
    elev = mosaic(x0, y0, x1, y1)
    slope, aspect = slope_aspect(elev, res)
    return res, px - x0, py - y0, elev, slope, aspect


def _hist(elev, aspect, mask, res):
    h = np.zeros((len(BANDS), 8))
    if mask.any():
        np.add.at(h, (band_index(elev[mask]), aspect_index(aspect[mask])), res * res / 10000.0)
    return h


def densify(lat, lon, step_m=30.0):
    """Points every ~30 m along a line."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    if len(lat) < 2:
        return lat, lon
    k = math.cos(math.radians(lat.mean())) * 111320.0
    seg = np.hypot(np.diff(lat) * 111320.0, np.diff(lon) * k)
    d = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, d[-1], max(2, int(d[-1] // step_m) + 1))
    return np.interp(t, d, lat), np.interp(t, d, lon)


def piste_terrain(lines: list[tuple[list[float], list[float]]], reach_m=700.0) -> dict | None:
    """Terrain numbers for one piste given as one or more (lats, lons) lines."""
    lats, lons, length = [], [], 0.0
    for la, lo in lines:
        a, o = densify(la, lo)
        if len(a) > 1:
            k = math.cos(math.radians(a.mean())) * 111320.0
            length += float(np.hypot(np.diff(a) * 111320.0, np.diff(o) * k).sum())
        lats.append(a)
        lons.append(o)
    lat, lon = np.concatenate(lats), np.concatenate(lons)
    if len(lat) < 2 or length < 80:
        return None
    if (lat.max() - lat.min()) * 111 > 12 or (lon.max() - lon.min()) * 76 > 12:
        return None                          # same name used in far-apart places
    res, px, py, elev, slope, aspect = _window(lat, lon, reach_m)
    h, w = elev.shape
    ix, iy = np.clip(px.astype(int), 0, w - 1), np.clip(py.astype(int), 0, h - 1)
    pz = elev[iy, ix]
    if len(px) > 80:                         # thin out the line for the reach test
        sel = np.linspace(0, len(px) - 1, 80).astype(int)
    else:
        sel = np.arange(len(px))
    sx, sy, sz = px[sel], py[sel], pz[sel]

    steep = (slope >= STEEP[0]) & (slope <= STEEP[1])
    cy, cx = np.nonzero(steep)
    threat = np.zeros_like(steep)
    if len(cy):
        cz, ca = elev[cy, cx], np.radians(aspect[cy, cx])
        dx = (sx[None, :] - cx[:, None]) * res           # east, metres
        dy = (cy[:, None] - sy[None, :]) * res           # north, metres
        dist = np.hypot(dx, dy) + 1e-6
        drop = cz[:, None] - sz[None, :]
        toward = (np.sin(ca)[:, None] * dx + np.cos(ca)[:, None] * dy) / dist  # 1 = slope faces the piste
        hit = (dist <= reach_m) & (drop > 15) & (drop / dist >= REACH) & (toward >= 0.5)
        ok = hit.any(axis=1)
        threat[cy[ok], cx[ok]] = True
    own = np.zeros_like(steep)
    own[iy, ix] = True
    own &= steep
    hist = _hist(elev, aspect, threat | own, res)

    top, bottom = int(np.argmax(pz)), int(np.argmin(pz))
    bearing = math.degrees(math.atan2((lon[bottom] - lon[top]) * math.cos(math.radians(lat[top])),
                                      lat[bottom] - lat[top])) % 360
    return {"lat": round(float(lat.mean()), 5), "lon": round(float(lon.mean()), 5),
            "length_m": int(length), "top_m": int(pz.max()), "bottom_m": int(pz.min()),
            "faces": ASPECTS[int(aspect_index(bearing))],
            "steep_above_ha": round(float(hist.sum()), 2),
            "hist": np.round(hist, 3).tolist()}


def peak_terrain(lat: float, lon: float, radius_m=800.0) -> dict:
    res, px, py, elev, slope, aspect = _window(np.array([lat]), np.array([lon]), radius_m)
    yy, xx = np.mgrid[0:elev.shape[0], 0:elev.shape[1]]
    near = np.hypot(xx - px[0], yy - py[0]) * res <= radius_m
    steep = (slope >= STEEP[0]) & (slope <= STEEP[1]) & near
    hist = _hist(elev, aspect, steep, res)
    return {"steep_ha": round(float(hist.sum()), 2), "hist": np.round(hist, 3).tolist()}


def region_stats(feature: dict) -> dict:
    """Centre point and typical heights of a warning region (from coarse tiles)."""
    z = 9
    geom = shape(feature["geometry"])
    minx, miny, maxx, maxy = geom.bounds
    (x0, x1), (y1, y0) = to_pixel(np.array([miny, maxy]), np.array([minx, maxx]), z)[0], \
        to_pixel(np.array([miny, maxy]), np.array([minx, maxx]), z)[1]
    x0, x1, y0, y1 = int(x0), int(x1) + 1, int(y0), int(y1) + 1
    elev = mosaic(x0, y0, x1, y1, z)
    n = 256 * 2 ** z
    xs = (np.arange(x0, x1) + 0.5) / n * 360 - 180
    ys = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * (np.arange(y0, y1) + 0.5) / n))))
    gx, gy = np.meshgrid(xs, ys)
    inside = shapely.contains_xy(geom, gx, gy)
    vals = elev[inside]
    if len(vals) < 4:
        vals = elev.ravel()
    rp = geom.representative_point()
    c = geom.centroid if geom.contains(geom.centroid) else rp
    ref = float(np.clip(np.percentile(vals, 80), 1200, 2800))
    return {"lat": round(c.y, 4), "lon": round(c.x, 4), "ref_m": int(round(ref, -1)),
            "max_m": int(vals.max()), "median_m": int(np.median(vals))}


def build(regions: list[dict]) -> dict:
    """Terrain numbers for all named pistes and notable peaks. Cached on disk."""
    path = sources.CACHE / "terrain.json"
    if path.exists():
        return json.loads(path.read_text())

    geoms = [shape(f["geometry"]) for f in regions]
    ids = [f["properties"]["id"] for f in regions]
    tree = shapely.STRtree(geoms)

    def region_of(lat, lon):
        hits = tree.query(shapely.Point(lon, lat), predicate="within")
        return ids[int(hits[0])] if len(hits) else None

    areas = []
    for e in sources.osm("areas"):
        c = e.get("center") or e
        if "lat" in c:
            areas.append((c["lat"], c["lon"], e["tags"]["name"]))
    a_lat, a_lon = np.array([a[0] for a in areas]), np.array([a[1] for a in areas])

    def area_of(lat, lon):
        d = np.hypot((a_lat - lat) * 111.3, (a_lon - lon) * 76.0)
        i = int(d.argmin())
        return areas[i][2] if d[i] <= 8 else None

    groups: dict[tuple, dict] = {}
    for e in sources.osm("pistes"):
        t, g = e.get("tags", {}), e.get("geometry") or []
        if len(g) < 2 or t.get("area") == "yes":
            continue
        la, lo = [p["lat"] for p in g], [p["lon"] for p in g]
        mla, mlo = sum(la) / len(la), sum(lo) / len(lo)
        rid = region_of(mla, mlo)
        if not rid:
            continue
        name = t.get("name") or t.get("piste:name")
        ref = t.get("ref") or t.get("piste:ref")
        if not (name or ref):
            continue
        area = area_of(mla, mlo)
        label = name if name else f"Piste {ref}"
        if name and ref and ref not in name:
            label = f"{name} ({ref})"
        key = (area or rid, label)
        grp = groups.setdefault(key, {"name": label, "area": area, "lines": [], "regions": defaultdict(int),
                                      "difficulty": t.get("piste:difficulty"), "route": False})
        if t.get("piste:grooming") == "backcountry" or t.get("piste:difficulty") in ("freeride", "extreme") \
                or "route" in label.lower():
            grp["route"] = True
        grp["lines"].append((la, lo))
        grp["regions"][rid] += len(la)

    peaks = []
    for e in sources.osm("peaks"):
        t = e["tags"]
        try:
            ele = float(str(t["ele"]).replace(",", ".").split()[0])
        except (ValueError, IndexError):
            continue
        if ele < 1500:
            continue
        rid = region_of(e["lat"], e["lon"])
        if rid:
            peaks.append({"name": t["name"], "ele_m": int(ele), "lat": e["lat"], "lon": e["lon"], "region": rid,
                          "known": bool(t.get("wikidata") or t.get("wikipedia"))})

    need: set = set()
    for grp in groups.values():
        for la, lo in grp["lines"]:
            need |= tiles_for(np.array(la), np.array(lo))
    for p in peaks:
        need |= tiles_for(np.array([p["lat"]]), np.array([p["lon"]]))
    print(f"terrain: {len(groups)} pistes, {len(peaks)} peaks, {len(need)} height tiles", flush=True)
    sources.fetch_dem_tiles(need)

    pistes = []
    for (_k, _label), grp in sorted(groups.items(), key=lambda kv: (kv[1]["lines"][0][1][0], kv[1]["lines"][0][0][0])):
        t = piste_terrain(grp["lines"])
        if t:
            rid = max(grp["regions"], key=grp["regions"].get)
            pistes.append({"name": grp["name"], "area": grp["area"], "region": rid,
                           "difficulty": grp["difficulty"], "route": grp["route"], **t})
    peaks.sort(key=lambda p: (p["lon"], p["lat"]))
    for p in peaks:
        p.update(peak_terrain(p["lat"], p["lon"]))
    out = {"bands": BANDS, "aspects": ASPECTS, "pistes": pistes, "peaks": peaks}
    sources.save(path, json.dumps(out).encode())
    return out
