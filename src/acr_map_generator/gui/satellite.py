"""The map's satellite background: web map tiles (EPSG:3857, z/x/y) made from Copernicus Sentinel-2 on request, only
those the page shows (sources/imagery/sentinel2.py), cached in the app's cache folder.

Made from zoom MIN_ZOOM (a tile about 20 km across) to NATIVE_ZOOM (about 10 m per pixel, Sentinel-2's own); the page
enlarges the native tiles beyond. Where a country's sharpest aerial imagery (an imagery provider's MapLayer with
sharpest set, e.g. IGN's in France) has the same tile, none is made: the page shows that one over it.
"""

from __future__ import annotations

import math
import threading
from functools import lru_cache
from pathlib import Path

from ..core import paths

MIN_ZOOM, NATIVE_ZOOM = 11, 14
PX = 256
HALF = 20037508.342789244  # EPSG:3857 half extent (m)
_reads = threading.BoundedSemaphore(8)  # tiles made at once for the page (it asks for a screenful together)
WARM_READS = 3  # tiles made at once ahead of the page (warm): fewer, so the page's own come first
WARM_MARGIN_M = 2000  # around a stage
_warm_lock = threading.Lock()
_warmed: set[tuple[int, int, int]] = set()  # tiles made or being made ahead in this run


def bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """EPSG:3857 (minx, miny, maxx, maxy) of a web map tile."""
    size = 2 * HALF / 2**z
    return -HALF + x * size, HALF - (y + 1) * size, -HALF + (x + 1) * size, HALF - y * size


def tile_at(z: int, lon: float, lat: float) -> tuple[int, int]:
    """The web map tile (x, y) at a point."""
    n = 2**z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def _lonlat(mx: float, my: float) -> tuple[float, float]:
    return math.degrees(mx / 6378137.0), math.degrees(2 * math.atan(math.exp(my / 6378137.0)) - math.pi / 2)


@lru_cache(maxsize=256)
def _scenes(z: int, x: int, y: int) -> tuple[dict, ...]:
    """The clearest scenes over a zoom-MIN_ZOOM tile (one search serves the tiles inside it)."""
    from ..sources.imagery import sentinel2

    minx, miny, maxx, maxy = bounds(z, x, y)
    (w, s), (e, n) = _lonlat(minx, miny), _lonlat(maxx, maxy)
    return tuple(sentinel2.search((w, s, e, n)))


def _aerials_over(z: int, x: int, y: int) -> list[tuple[str, object]]:
    """The countries' sharpest aerial imagery whose area holds all of this tile, as (cache key, MapLayer) (the page
    cuts their tiles to the border: a tile across a border needs Sentinel-2 under it)."""
    from ..core import registry

    minx, miny, maxx, maxy = bounds(z, x, y)
    (w, s), (e, n) = _lonlat(minx, miny), _lonlat(maxx, maxy)
    probe = [
        (w, s),
        (w, n),
        (e, s),
        (e, n),
        ((w + e) / 2, (s + n) / 2),
        ((w + e) / 2, s),
        ((w + e) / 2, n),
        (w, (s + n) / 2),
        (e, (s + n) / 2),
    ]
    from . import tile_cache

    found, seen = [], {}
    for info, layer in registry.map_layers():
        i = seen[info.id] = seen.get(info.id, -1) + 1
        if layer.sharpest and all(info.contains(lon, lat) for lon, lat in probe):
            found.append((tile_cache.key(info.id, i), layer))
    return found


def _national_has(z: int, x: int, y: int) -> bool:
    """Whether a country's sharpest aerial imagery has this tile (asked only where one's area overlaps it), through
    the map's tile cache (gui/tile_cache.py): the tile asked for here is the one the map then shows."""
    from . import tile_cache

    for name, layer in _aerials_over(z, x, y):
        try:
            if tile_cache.get(name, layer, z, x, y) is not None:
                return True
        except Exception:  # noqa: BLE001 - the server not answering: Sentinel-2 there, as before
            continue
    return False


def tile(z: int, x: int, y: int, folder: Path | None = None, reads: threading.Semaphore | None = None) -> bytes | None:
    """The JPEG of a tile, or None (out of the zoom range, a country's aerial imagery has it, or no clear scene)."""
    from ..sources.imagery import sentinel2

    if not MIN_ZOOM <= z <= NATIVE_ZOOM or not (0 <= x < 2**z and 0 <= y < 2**z):
        return None
    folder = folder or paths.cache_dir() / "satellite" / "sentinel2"
    f = folder / str(z) / str(x) / f"{y}.jpg"
    # nothing to show there: not asked again (".skip": since national imagery is cut to its border; an older ".none"
    # may have been left under a border tile)
    none = f.with_suffix(".skip")
    if f.is_file():
        return f.read_bytes()
    if none.is_file():
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    if _national_has(z, x, y):
        none.touch()
        return None
    k = 2 ** (z - MIN_ZOOM)
    scenes = list(_scenes(MIN_ZOOM, x // k, y // k))
    if not scenes:
        none.touch()
        return None
    with reads or _reads:
        data = sentinel2.Sentinel2().fetch_jpeg(bounds(z, x, y), PX, "EPSG:3857", scenes=scenes)
    part = f.with_name(f"{y}.{threading.get_ident()}.part")  # the same tile asked twice at once: each its own
    part.write_bytes(data)
    part.replace(f)
    return data


def from_path(rest: str) -> bytes | None:
    """tile() for a URL path "z/x/y.jpg" (the file server's made_url)."""
    parts = rest.removesuffix(".jpg").split("/")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return tile(*(int(p) for p in parts))


def tiles_over(box: tuple[float, float, float, float], margin_m: float = WARM_MARGIN_M) -> list[tuple[int, int, int]]:
    """The tiles (z, x, y) over a WGS84 box (west, south, east, north) and a margin, coarse zooms first."""
    w, s, e, n = box
    dlat = margin_m / 111_320
    dlon = margin_m / (111_320 * max(0.1, math.cos(math.radians((s + n) / 2))))
    out = []
    for z in range(MIN_ZOOM, NATIVE_ZOOM + 1):
        x0, y0 = tile_at(z, w - dlon, min(85.0, n + dlat))
        x1, y1 = tile_at(z, e + dlon, max(-85.0, s - dlat))
        out += [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    return out


def warm(boxes: list[tuple[float, float, float, float]], folder: Path | None = None) -> threading.Thread | None:
    """Make the tiles over these areas (the project's stages) in the background, so the map shows them at once when
    it gets there: coarse zooms first, WARM_READS at a time; tiles already made, or being made, are skipped."""
    from concurrent.futures import ThreadPoolExecutor

    with _warm_lock:
        todo = [t for b in boxes for t in tiles_over(b) if t not in _warmed]
        todo = list(dict.fromkeys(todo))
        _warmed.update(todo)
    if not todo:
        return None
    sem = threading.BoundedSemaphore(WARM_READS)

    def one(t):
        try:
            tile(*t, folder=folder, reads=sem)
        except Exception as e:  # a scene not read: the page asks for that tile itself when it shows it
            with _warm_lock:
                _warmed.discard(t)
            print(f"  (satellite tile {t} not made ahead: {e})")

    def run():
        with ThreadPoolExecutor(WARM_READS) as pool:
            list(pool.map(one, todo))

    th = threading.Thread(target=run, name="satellite-warm", daemon=True)
    th.start()
    return th
