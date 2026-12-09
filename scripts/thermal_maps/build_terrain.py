"""One-off static 1 km terrain grid from Mapterhorn's Terrarium DEM tiles.

Run only when deliberately refreshing the static terrain asset. Weather-data
workflows never call this downloader. Mapterhorn serves cached 512 px WebP tiles.
"""
import json
import math
import os
import time
import urllib.request
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

from geo import forward

ROOT = Path(__file__).resolve().parents[2]
GEOMETRY = ROOT / "config/thermal/sardegna.geojson"
OUTPUT = ROOT / "config/thermal/terrain_1km.npz"
Z = 9
STEP = 1000


def rings(geometry):
    if geometry["type"] == "Polygon":
        return geometry["coordinates"]
    return [ring for polygon in geometry["coordinates"] for ring in polygon]


def inside(x, y, polygons):
    return any(_inside_ring(x, y, poly[0]) and not any(_inside_ring(x, y, hole) for hole in poly[1:]) for poly in polygons)


def _inside_ring(x, y, ring):
    hit = False
    j = len(ring) - 1
    for i, (xi, yi) in enumerate(ring):
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj-xi)*(y-yi)/(yj-yi)+xi:
            hit = not hit
        j = i
    return hit


def tile_pixel(lon, lat):
    world = 512 * (2**Z)
    px = (lon + 180) / 360 * world
    py = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * world
    return int(px//512), int(py//512), int(px%512), int(py%512)


def main():
    fc = json.loads(GEOMETRY.read_text())
    polygons = []
    for feat in fc["features"]:
        g = feat["geometry"]
        coords = g["coordinates"]
        polygons += [coords] if g["type"] == "Polygon" else coords
    projected = [(forward(lon, lat) for lon, lat in poly[0]) for poly in polygons]
    points = [p for ring in projected for p in ring]
    xmin = math.floor(min(x for x, _ in points)/STEP)*STEP
    xmax = math.ceil(max(x for x, _ in points)/STEP)*STEP
    ymin = math.floor(min(y for _, y in points)/STEP)*STEP
    ymax = math.ceil(max(y for _, y in points)/STEP)*STEP
    xs = np.arange(xmin + STEP/2, xmax, STEP)
    ys = np.arange(ymax - STEP/2, ymin, -STEP)
    mask = np.zeros((len(ys), len(xs)), dtype=bool)
    elev = np.full(mask.shape, np.nan, dtype=np.float32)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            lon, lat = __import__("geo").inverse(x, y)
            mask[j, i] = inside(lon, lat, polygons)
    cache = Path(os.environ.get("MAPTERHORN_CACHE", "/tmp/mapterhorn-thermal"))
    cache.mkdir(parents=True, exist_ok=True)
    tiles = {}
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            if not mask[j, i]:
                continue
            lon, lat = __import__("geo").inverse(x, y)
            tx, ty, px, py = tile_pixel(lon, lat)
            key = (tx, ty)
            if key not in tiles:
                path = cache / f"{Z}_{tx}_{ty}.webp"
                if not path.exists():
                    req = urllib.request.Request(f"https://tiles.mapterhorn.com/{Z}/{tx}/{ty}.webp", headers={"User-Agent": "SardegnaMeteoLive/thermal-analysis (+https://github.com/matteotidili/sardegna-meteolive-data)"})
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        path.write_bytes(resp.read())
                    time.sleep(0.1)
                tiles[key] = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
            r, g, b = tiles[key][py, px]
            # Mapterhorn's TileJSON declares Terrarium encoding (offset -32768).
            elev[j, i] = -32768 + (int(r)*256 + int(g) + int(b)/256)
    if np.count_nonzero(mask & np.isfinite(elev)) < 1000:
        raise RuntimeError("Copertura terrain insufficiente")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUTPUT, elevation_m=elev, mask=mask, x0_m=np.float64(xs[0]), y0_m=np.float64(ys[0]), step_m=np.int32(STEP))
    print(f"saved {OUTPUT}: {elev.shape}, land {int(mask.sum())}, DEM {int(np.isfinite(elev).sum())} cells")


if __name__ == "__main__":
    main()
