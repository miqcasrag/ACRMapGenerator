"""Canopy height along the route: tiles of the canopy height model (vegetation height above the ground) within
BUFFER m of the route guide (the stage's line). The centre line search uses it to tell road under trees (where the terrain model
is interpolated from few ground points) from open road."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core import manifest, registry
from ..core.files import read_line
from ..core.stage import Stage
from .corridor import kept_tiles, route_tiles, tile_fits

RES = 1.0  # m (the model is 0.5 m; 1 m is enough to tell trees over the road)
TILE = 256.0  # m
BUFFER = 25.0  # m either side of the route guide (the centre line search looks up to 12 m away)
OVERLAP = 2.0  # m
# Road under trees: vegetation over CANOPY_H m on at least CANOPY_SHARE of the samples CANOPY_ACROSS m either side
# of the line; covered stretches are widened by COVERED_PAD m at both ends.
CANOPY_H = 3.0
CANOPY_ACROSS = 3.0
CANOPY_SHARE = 0.5
COVERED_PAD = 10.0


def covered_along(area, pts: np.ndarray, nrm: np.ndarray, step: float = 2.0) -> np.ndarray:
    """Per point of a line sampled every `step` m (with its normals): is the road under trees? All False without a
    canopy layer."""
    from ..core.raster import load_tiles

    canopy = load_tiles(area, "canopy")
    if canopy is None or not len(pts):
        return np.zeros(len(pts), dtype=bool)
    across = np.arange(-CANOPY_ACROSS, CANOPY_ACROSS + 1e-9, 1.0)
    h = canopy.sample(pts[:, 0:1] + nrm[:, 0:1] * across, pts[:, 1:2] + nrm[:, 1:2] * across)
    cov = np.nanmean(np.where(np.isnan(h), 0.0, h > CANOPY_H), axis=1) >= CANOPY_SHARE
    pad = int(round(COVERED_PAD / step))
    if pad and cov.any():
        cov = np.convolve(cov.astype(float), np.ones(2 * pad + 1), mode="same") > 0
    return cov


def fetch_canopy(stage: Stage) -> Path:
    area = stage.area
    guide = manifest.layer_path(area, "reach")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    line = read_line(guide)[:, :2]
    provider = registry.select("canopy", area)
    from .junctions import SIDE_BUFFER, side_road_lines

    keys = set(route_tiles(line, BUFFER, TILE))
    for side in side_road_lines(stage, "side_candidates"):  # and around the side roads that may be kept
        keys |= set(route_tiles(side, SIDE_BUFFER, TILE))
    keys = sorted(keys)
    out_dir = area.kind_dir("canopy")
    manifest.drop_other_source(area, "canopy", provider.info.id, list(out_dir.glob("*tile_*.tif")))
    tiles = []
    print(f"  canopy: {len(keys)} tiles of {TILE:.0f} m at {RES} m")
    for n, (ix, iy) in enumerate(keys, 1):
        f = out_dir / f"tile_{ix}_{iy}.tif"
        if not tile_fits(f, RES, TILE + 2 * OVERLAP):
            bbox = (ix * TILE - OVERLAP, iy * TILE - OVERLAP, (ix + 1) * TILE + OVERLAP, (iy + 1) * TILE + OVERLAP)
            provider.fetch_bbox(bbox, RES, f, area.crs)
        tiles.append({"file": f.name, "ix": ix, "iy": iy})
        if n % 10 == 0 or n == len(keys):
            print(f"  {n}/{len(keys)}")
    index = out_dir / "index.json"
    index.write_text(
        json.dumps(
            {
                "res": RES,
                "tile_m": TILE,
                "buffer_m": BUFFER,
                "tiles": tiles,
                "kept": kept_tiles(out_dir, "tile_", tiles),
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    manifest.record(area, provider, index, extra={"resolution_m": RES, "tiles": len(tiles)})
    return index
