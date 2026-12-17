"""Small raster helper: load a single-band GeoTIFF and sample it bilinearly at world coordinates."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import numpy as np
import rasterio


class Ground(Protocol):
    """The ground the export stands things on and draws the terrain mesh over: a Raster, a LayeredRaster (the fine
    corridor over the base DTM) or terrain_mesh.HeldGround (with the ditches' lips held down)."""

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Height (m) at world coordinates; NaN where there is none."""
        ...

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(west, south, east, north) of the area it covers (the base DTM's)."""
        ...

    @property
    def res(self) -> float:
        """Its cell size (m; the base DTM's)."""
        ...


class Raster:
    def __init__(self, path: Path):
        with rasterio.open(path) as src:
            self.z = src.read(1).astype(np.float64)
            self.nodata = src.nodata
            t = src.transform
            if t.b != 0 or t.d != 0:
                raise ValueError("rotated rasters are not supported")
            self.x0, self.y0 = t.c, t.f  # top-left corner
            self.dx, self.dy = t.a, t.e  # dy is negative (north-up)
            self.crs = src.crs
        if self.nodata is not None:
            self.z[self.z == self.nodata] = np.nan

    @property
    def res(self) -> float:
        return abs(self.dx)

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(west, south, east, north) of its cells' outer edges."""
        h, w = self.z.shape
        return self.x0, self.y0 + h * self.dy, self.x0 + w * self.dx, self.y0

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Bilinear sample at world coordinates; NaN outside the raster or next to nodata."""
        col = (np.asarray(x, dtype=np.float64) - self.x0) / self.dx - 0.5
        row = (np.asarray(y, dtype=np.float64) - self.y0) / self.dy - 0.5
        h, w = self.z.shape
        c0 = np.floor(col).astype(np.int64)
        r0 = np.floor(row).astype(np.int64)
        inside = (c0 >= 0) & (r0 >= 0) & (c0 < w - 1) & (r0 < h - 1)
        c0c = np.clip(c0, 0, w - 2)
        r0c = np.clip(r0, 0, h - 2)
        fc, fr = col - c0c, row - r0c
        z = self.z
        v = (
            z[r0c, c0c] * (1 - fc) * (1 - fr)
            + z[r0c, c0c + 1] * fc * (1 - fr)
            + z[r0c + 1, c0c] * (1 - fc) * fr
            + z[r0c + 1, c0c + 1] * fc * fr
        )
        return np.where(inside, v, np.nan)


CHUNK = 20_000  # points LayeredRaster.sample takes at a time
_CACHE: dict[tuple[str, float], Raster] = {}
_CACHE_MAX = 400  # rasters kept (a stage's terrain is ~100 tiles of 1–3 MB)


def open_raster(path: Path) -> Raster:
    """A Raster, read once per file version (path and modification time) and shared: callers must not change z."""
    path = Path(path)
    key = (str(path.resolve()), path.stat().st_mtime)
    r = _CACHE.get(key)
    if r is None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        r = _CACHE[key] = Raster(path)
    return r


class LayeredRaster:
    """A base raster with finer overlay tiles on top: sample() takes the overlay value where one
    covers the point and the base value elsewhere. bounds and res are the base's."""

    def __init__(self, base: Raster, overlays: list[Raster]):
        self.base = base
        self.overlays = overlays
        self._overlay_bounds = [
            (o.x0 + o.res, o.y0 + o.z.shape[0] * o.dy + o.res, o.x0 + o.z.shape[1] * o.dx - o.res, o.y0 - o.res)
            for o in overlays
        ]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.base.bounds

    @property
    def res(self) -> float:
        return self.base.res

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        if x.size > CHUNK and x.shape == y.shape:
            # points come in order (along the road, over a grid): few overlays meet each part, the others are skipped
            fx, fy = x.ravel(), y.ravel()
            parts = [self.sample(fx[i : i + CHUNK], fy[i : i + CHUNK]) for i in range(0, x.size, CHUNK)]
            return np.concatenate(parts).reshape(x.shape)
        v = self.base.sample(x, y)
        if not v.size:
            return v
        west, east, south, north = np.nanmin(x), np.nanmax(x), np.nanmin(y), np.nanmax(y)
        for o, (x0, y0, x1, y1) in zip(self.overlays, self._overlay_bounds):
            if x0 > east or x1 < west or y0 > north or y1 < south:  # none of the points on it
                continue
            k = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
            if k.any():
                f = o.sample(x[k], y[k])
                ok = ~np.isnan(f)
                vk = v[k]
                vk[ok] = f[ok]
                v[k] = vk
        return v


def load_terrain(area) -> Raster | LayeredRaster:
    """Terrain for an area: the base DTM layer, plus the fine corridor tiles if they were fetched."""
    import json

    from . import manifest

    base_path = manifest.layer_path(area, "terrain")
    if base_path is None:
        raise FileNotFoundError(f"no terrain layer for {area.name!r}")
    base = open_raster(base_path)
    fine_index = manifest.layer_path(area, "terrain_fine")
    if fine_index is None:
        return base
    tiles = json.loads(fine_index.read_text(encoding="utf-8"))["tiles"]
    return LayeredRaster(base, [open_raster(fine_index.parent / t["file"]) for t in tiles])


class TiledRaster:
    """Tiles without a base: sample() is NaN where no tile covers the point."""

    def __init__(self, tiles: list[Raster]):
        self.tiles = tiles

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        v = np.full(np.broadcast(x, y).shape, np.nan)
        x, y = np.broadcast_to(x, v.shape), np.broadcast_to(y, v.shape)
        for o in self.tiles:
            x0, x1 = o.x0, o.x0 + o.z.shape[1] * o.dx
            y1, y0 = o.y0, o.y0 + o.z.shape[0] * o.dy
            k = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1) & np.isnan(v)
            if k.any():
                v[k] = o.sample(x[k], y[k])
        return v


def load_tiles(area, kind: str) -> TiledRaster | None:
    """A tiled layer (index.json with "tiles": [{"file": ...}]) such as the canopy, or None when not fetched."""
    import json

    from . import manifest

    index = manifest.layer_path(area, kind)
    if index is None or not index.exists():
        return None
    tiles = json.loads(index.read_text(encoding="utf-8"))["tiles"]
    return TiledRaster([open_raster(index.parent / t["file"]) for t in tiles])
