"""The road's edges seen in the aerial imagery: where the colour across the road changes.

Every few metres a cross-section of the stage's imagery (the finest tier fetched, process/imagery.py) is taken
perpendicular to the line. The road's colour is the median within REF m of the line (a few sections along the road
together, so a car or a puddle does not count). Walking outwards on each side, the edge is where the colour departs
from it fastest, between SEARCH[0] and SEARCH[1] m. How far it departs past the edge, against how far it departs on the
road side, is the edge's contrast: a gravel road between fields shows clearly, a grassy track in grass does not.

A shadow across the road (a tree beside it) shows as a sharper edge than the road's own: on Perafort SS1-SS4, where
one lay on the road side the image's edge was more than 0.75 m inside the terrain's on 41-79 % of the sections (10-28 %
in the sun), with more contrast than a real edge. A shadow keeps the colour of what it falls on and only darkens it;
grass, trees and ditches change the colour too. So an edge with pixels as coloured as the road but less than
SHADOW_LUM times as bright on SHADOW_SHARE of the metres around it (SHADOW_AROUND) is marked a shadow's, and so are both
edges where the road itself is that much darker than along the rest of the stage (the line in the shade). On SS4 that
marks 7-10 % of the edges, of which 55-69 % were over 0.75 m inside the terrain's (11-21 % of the rest).

Imagery coarser than MAX_RES (Sentinel-2's 10 m) is not used: a road is a few pixels wide in it at most.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter1d, map_coordinates, median_filter

from ..core import manifest
from ..core.area import Area
from .imagery import index_tiers

MAX_RES = 0.5  # m per pixel: no coarser imagery is used
OFF_STEP = 0.2  # m between samples across the road
OFF_MAX = 8.0  # m sampled either side of the line
REF = 1.0  # m either side of the line: the road's own colour
SEARCH = (1.0, 6.0)  # m from the line where an edge is looked for
ALONG = 5  # sections taken together along the road (the median), against cars, puddles, shadows of posts
INSIDE, OUTSIDE = 0.4, (0.6, 2.0)  # m: the road side ends this far inside the edge; the other side lies this far out
SHADOW_LUM = 0.6  # brightness against the road's: darker than this ...
SHADOW_CHROMA = 0.03  # ... with the road's colour (distance of r, g, b / (r + g + b)) is a shadow on it
SHADOW_AROUND = (-0.4, 2.0)  # m around the edge (negative: towards the line) looked at for one
SHADOW_SHARE = 0.3  # share of those in shadow that marks the edge a shadow's


@dataclass
class ImageEdges:
    left: np.ndarray  # m from the line to the left edge (driving direction), per section
    right: np.ndarray
    left_contrast: np.ndarray  # colour difference (0-255 RGB distance) across the edge; NaN where no imagery
    right_contrast: np.ndarray
    left_shadow: np.ndarray  # the edge is a shadow's (bool), see the module
    right_shadow: np.ndarray
    res: float  # m per pixel of the imagery used


def _tiles(area: Area):
    """The finest imagery tier fetched for the stage, as (tier, {(i, j): path}); None when there is none fine enough."""
    index_path = manifest.layer_path(area, "imagery")
    if index_path is None or not index_path.exists():
        return None
    index = json.loads(index_path.read_text(encoding="utf-8"))
    tiers = sorted(index_tiers(index), key=lambda t: t.res)
    if not tiers or tiers[0].res > MAX_RES:
        return None
    tier = tiers[0]
    files = {(t["i"], t["j"]): index_path.parent / t["file"] for t in index["tiles"] if t["tier"] == tier.name}
    return tier, files


def _sample(tier, files: dict, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """RGB (float, NaN where no tile) at the projected points x, y (any shape), bilinear, each point read from the
    tile whose grid square holds it."""
    out = np.full((*x.shape, 3), np.nan, np.float32)
    i = np.floor(x / tier.step).astype(np.int64)
    j = np.floor(y / tier.step).astype(np.int64)
    m = tier.margin_px * tier.res
    for key in set(zip(i.ravel().tolist(), j.ravel().tolist())):
        f = files.get(key)
        if f is None or not f.exists():
            continue
        k = (i == key[0]) & (j == key[1])
        img = np.asarray(Image.open(io.BytesIO(f.read_bytes())).convert("RGB"), np.float32)
        x0 = key[0] * tier.step - m  # the tile's top-left corner (it reaches `margin` beyond its square)
        y1 = (key[1] + 1) * tier.step + m
        col = (x[k] - x0) / tier.res - 0.5
        row = (y1 - y[k]) / tier.res - 0.5
        for b in range(3):
            out[..., b][k] = map_coordinates(img[..., b], [row, col], order=1, mode="nearest")
    return out


def shadows(prof: np.ndarray, ref: np.ndarray, missing: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Shadow on the road (see the module). prof: RGB per section and offset (n, m, 3), ref: the road's colour per
    section (n, 3), missing: sections without imagery. Returns (per section and offset: a shadow on the road's colour,
    per section: the road itself in the shade)."""
    lum_w = np.array([0.299, 0.587, 0.114], np.float32)
    lum, ref_lum = prof @ lum_w, ref @ lum_w
    chroma = prof / np.maximum(prof.sum(axis=2, keepdims=True), 1.0)
    ref_chroma = ref / np.maximum(ref.sum(axis=1, keepdims=True), 1.0)
    same_colour = np.linalg.norm(chroma - ref_chroma[:, None], axis=2) < SHADOW_CHROMA
    shade = (lum < SHADOW_LUM * ref_lum[:, None]) & same_colour
    lit = ~missing
    dark_road = lit & (ref_lum < SHADOW_LUM * (np.median(ref_lum[lit]) if lit.any() else 0.0))
    return shade, dark_road


def image_edges(area: Area, xy: np.ndarray, left: np.ndarray) -> ImageEdges | None:
    """The road's edges in the imagery at each point of xy (projected, the line every few metres), `left` the unit
    normals to the left of travel. None when the stage has no imagery fine enough."""
    got = _tiles(area)
    if got is None:
        return None
    tier, files = got
    offs = np.arange(-OFF_MAX, OFF_MAX + 1e-9, OFF_STEP)
    px = xy[:, 0:1] + left[:, 0:1] * offs
    py = xy[:, 1:2] + left[:, 1:2] * offs
    prof = _sample(tier, files, px, py)  # (n, offsets, 3)
    missing = np.isnan(prof).any(axis=(1, 2))
    prof = np.where(np.isnan(prof), 0.0, prof)
    prof = median_filter(prof, size=(ALONG, 1, 1), mode="nearest")
    ref = np.median(prof[:, np.abs(offs) <= REF], axis=1)
    dist = gaussian_filter1d(np.linalg.norm(prof - ref[:, None], axis=2), 1.0, axis=1)
    grad = np.gradient(dist, OFF_STEP, axis=1)
    shade, dark_road = shadows(prof, ref, missing)

    def side(sign: int) -> tuple[np.ndarray, np.ndarray]:
        a = sign * offs  # m from the line on this side
        cols = np.where((a >= SEARCH[0]) & (a <= SEARCH[1]))[0]
        k = (sign * grad[:, cols]).argmax(axis=1)
        e = a[cols][k]
        inner = (a[None, :] >= INSIDE) & (a[None, :] <= e[:, None] - INSIDE)
        outer = (a[None, :] >= e[:, None] + OUTSIDE[0]) & (a[None, :] <= e[:, None] + OUTSIDE[1])
        d_in = np.where(inner.any(axis=1), (dist * inner).sum(axis=1) / np.maximum(inner.sum(axis=1), 1), 0.0)
        d_out = (dist * outer).sum(axis=1) / np.maximum(outer.sum(axis=1), 1)
        c = np.where(missing, np.nan, d_out - d_in)
        near = (a[None, :] >= e[:, None] + SHADOW_AROUND[0]) & (a[None, :] <= e[:, None] + SHADOW_AROUND[1])
        shadow = (shade & near).sum(axis=1) > SHADOW_SHARE * np.maximum(near.sum(axis=1), 1)
        return e, c, shadow | dark_road

    wl, cl, sl = side(1)
    wr, cr, sr = side(-1)
    return ImageEdges(wl, wr, cl, cr, sl, sr, tier.res)
