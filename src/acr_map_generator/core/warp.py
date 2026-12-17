"""Grids from rasters in any CRS: the shared way for a terrain or canopy provider to fill its fetch_bbox().

A provider whose data is not in the stage's working CRS, or comes as many files (Cloud Optimized GeoTIFFs over HTTP,
national tiles), hands their paths or URLs to write_grid(): each is read only where it overlaps the bbox, warped onto
the stage's grid, and the first one with a value wins in each cell. difference() makes a canopy height from a
surface model and a terrain model when a country publishes those but no canopy model.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT

NODATA = -99999.0
HTTP_ENV = {  # remote files: one ranged read per window, no directory listing, a few retries
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff,.TIF,.TIFF",
}


def _write(out: Path, grid: np.ndarray, bbox: tuple[float, float, float, float], res: float, crs: str) -> Path:
    """grid (float32, nodata NODATA) to out, written beside it and swapped in whole."""
    tmp = out.with_name(out.name + ".part")
    profile = {
        "driver": "GTiff", "width": grid.shape[1], "height": grid.shape[0], "count": 1, "dtype": "float32",
        "crs": crs, "transform": from_origin(bbox[0], bbox[3], res, res), "nodata": NODATA,
        "compress": "deflate", "predictor": 3, "tiled": True,
    }  # fmt: skip
    with rasterio.open(tmp, "w", **profile) as dst:
        dst.write(grid, 1)
    tmp.replace(out)
    return out


def _overview(src_path: str | Path, res: float) -> int | None:
    """The coarsest overview of a projected source still no coarser than `res` m (its index, for rasterio's
    overview_level), None for the full resolution: a coarse grid (the vista, 25 m) from a 1 m file reads a fraction
    of it. Read where WarpedVRT would not choose one by itself."""
    with rasterio.open(src_path) as src:
        if not (src.crs and src.crs.is_projected):
            return None
        factors = src.overviews(1)
        step = src.res[0]
    best = None
    for i, f in enumerate(factors):
        if step * f <= res:
            best = i
    return best


def write_grid(
    sources: list[str | Path],
    bbox: tuple[float, float, float, float],
    res: float,
    crs: str,
    out: Path,
    resampling: Resampling = Resampling.bilinear,
    env: dict | None = None,
) -> Path:
    """Write out: band 1 of the sources (paths or URLs, in any CRS), warped onto the grid over bbox (minx, miny, maxx,
    maxy) at res m in crs; earlier sources first where they overlap, NODATA where none has a value. Raises when none
    does anywhere."""
    minx, miny, maxx, maxy = bbox
    width, height = round((maxx - minx) / res), round((maxy - miny) / res)
    grid = np.full((height, width), NODATA, np.float32)
    empty = np.ones(grid.shape, bool)
    transform = from_origin(minx, maxy, res, res)
    with rasterio.Env(**{**HTTP_ENV, **(env or {})}):
        for src_path in sources:
            with rasterio.open(src_path, overview_level=_overview(src_path, res)) as src:
                nodata = src.nodata if src.nodata is not None else NODATA
                with WarpedVRT(
                    src, crs=crs, transform=transform, width=width, height=height, resampling=resampling,
                    src_nodata=nodata, nodata=NODATA, dtype="float32",
                ) as vrt:  # fmt: skip
                    a = vrt.read(1)
            got = empty & (a != NODATA) & np.isfinite(a)
            grid[got] = a[got]
            empty &= ~got
            if not empty.any():
                break
    if empty.all():
        raise RuntimeError(f"no data over {bbox} in {len(sources)} source(s)")
    return _write(out, grid, bbox, res, crs)


def difference(surface: Path, terrain: Path, out: Path, floor: float = 0.0) -> Path:
    """Write out: surface - terrain cell by cell (the same grid), at least `floor`; NODATA where either has none. A
    canopy height from a surface model (tree tops, roofs) and a terrain model (the ground)."""
    with rasterio.open(surface) as s, rasterio.open(terrain) as t:
        if (s.shape, s.transform, s.crs) != (t.shape, t.transform, t.crs):
            raise ValueError(f"{surface.name} and {terrain.name} are not on the same grid")
        a, b = s.read(1).astype(np.float32), t.read(1).astype(np.float32)
        bad = (a == (s.nodata if s.nodata is not None else NODATA)) | (
            b == (t.nodata if t.nodata is not None else NODATA)
        )
        res, crs = s.res[0], s.crs
        bbox = (s.bounds.left, s.bounds.bottom, s.bounds.right, s.bounds.top)
    h = np.where(bad, NODATA, np.maximum(a - b, floor)).astype(np.float32)
    return _write(out, h, bbox, res, str(crs))
