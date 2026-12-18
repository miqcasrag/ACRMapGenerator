"""The shafts in the terrain data, filled (the end of the terrain and corridor steps).

A terrain model made from LiDAR can hold points far under the ground (an echo that came back late): the grid then
drops tens or hundreds of metres in one cell, or in a cone a few metres wide, where the ground is whole. ICGC's 0.5 m
model of Catalonia has them in clusters. Built as they are, they are holes in the stage, for the car too.

A shaft is told from real ground by its shape (find): closed all round, so water would stand in it, and far deeper
than it is wide. A gorge or the foot of a cliff is as deep and as narrow but open at an end; a hollow, a pond or a
quarry is closed but wider than it is deep. What is found is filled from the ground round it, in the files: the
corridor's tiles and the base DTM, which holds the same shafts. The corridor step does the base too, so that a stage
fetched before this is put right with no download. Each file is gone through once (LOOKED).
"""

from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from ..core import manifest
from ..core.raster import Raster
from ..core.tiles import around, with_neighbours

WIDTHS = (1.5, 3.0, 6.0, 12.0)  # m: only what is narrower than the last is looked at
MIN_DEPTH = 2.0  # m under the lowest place of its rim
STEEP = 1.5  # times as deep as its width (the side of a square of its area), at least
STEEP_CORE = 2.5  # the same, for the lower half of a hollow with a shaft in its bottom (CORE)
CORE = 1 / 8  # of a hollow's area, at most: its lower half is then a shaft in it, not the rest of it
PASSES = 12  # at most: a shaft filled can show another beside it
ROUND = 1.0  # m round a shaft filled with it: its walls above the lowest place of the rim
PAD = 16.0  # m read round a tile: a shaft across its edge is seen whole
BLOCK = 1024  # cells: the base DTM is gone through in squares of this many
LOOKED = "shafts.json"  # beside the base DTM: the files gone through, as they were left, and by which code


def find(z: np.ndarray, res: float) -> np.ndarray:
    """How much (m) the cells in shafts are to be raised at least, to where water would stand; 0 in the others.
    z: heights, NaN where there is none. Water runs off the grid at its edges and where there is no height, so a shaft
    cut by them is not seen."""
    out = np.zeros(z.shape, np.float32)
    # Only where the ground steps from a cell to the next as a shaft's wall does: most ground nowhere does.
    wall = 0.7 * min(MIN_DEPTH, 2 * STEEP * res)  # 0.7: a wall across the grid's diagonal
    k = max(round(PAD / res), 1)  # in squares of PAD m, and those round them
    near = np.zeros((z.shape[0] // k + 1, z.shape[1] // k + 1), bool)
    with np.errstate(invalid="ignore"):
        for axis in (0, 1):
            r, c = np.nonzero(np.abs(np.diff(z, axis=axis)) > wall)
            near[r // k, c // k] = True
    label, _ = ndi.label(ndi.binary_dilation(near, np.ones((3, 3), bool)), np.ones((3, 3), bool))
    for part in ndi.find_objects(label):
        part = tuple(slice(a.start * k, a.stop * k) for a in part)
        out[part] = np.maximum(out[part], _find(z[part], res))
    return out


def _find(z: np.ndarray, res: float) -> np.ndarray:
    """find, over the whole of z."""
    there = np.isfinite(z)
    low = np.where(there, z, -np.inf).astype(np.float32)
    square = np.ones((3, 3), bool)
    # first the cells as deep as a shaft, at several widths (most ground has none), then the hollows they are in
    sizes = {max(round(width / res) | 1, 3): max(MIN_DEPTH, STEEP * width / 2) for width in reversed(WIDTHS)}
    steep = hollow = None
    with np.errstate(invalid="ignore"):  # -inf - -inf: no height there
        for size, deep in sizes.items():  # the widest first: where it has nothing the narrower have nothing either
            closed = ndi.grey_closing(low, size) - low
            if steep is None:
                if not ((closed > MIN_DEPTH) & there).any():
                    return np.zeros(z.shape, np.float32)
                steep, hollow = np.zeros(z.shape, bool), (closed > MIN_DEPTH / 2) & there
            steep |= closed > deep
    steep &= there
    if not steep.any():
        return np.zeros(z.shape, np.float32)
    label, _ = ndi.label(hollow, square)
    has = np.zeros(label.max() + 1, bool)
    has[label[steep]] = True
    has[0] = False
    hollow = has[label]
    water = _standing_water(low, hollow)
    cells = np.nonzero(water)
    depth = water[cells]

    def part(keep: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """These of the cells in connected pieces: each one's piece (0: not kept), the pieces' depth and width."""
        grid = np.zeros(z.shape, bool)
        grid[cells] = keep
        piece = ndi.label(grid, square)[0][cells]
        deepest = np.zeros(piece.max(initial=0) + 1, np.float32)
        np.maximum.at(deepest, piece, np.where(keep, depth, 0))
        return piece, deepest, np.sqrt(np.bincount(piece, minlength=len(deepest))) * res

    whole, deepest, width = part(np.ones(len(depth), bool))
    half = deepest[whole] / 2
    core, core_deepest, core_width = part(depth > half)
    cells_of = np.bincount(whole, minlength=len(deepest))
    in_core = np.bincount(whole, weights=core > 0, minlength=len(deepest))
    # a shaft in the bottom of a real hollow: the lower half is a small part of it (a quarter, in a cone)
    inside = in_core < CORE * cells_of
    shaft = ((deepest >= MIN_DEPTH) & (deepest >= STEEP * width) & ~inside)[whole]
    small = ((core_deepest >= MIN_DEPTH) & (core_deepest >= STEEP_CORE * core_width))[core] & ~shaft
    out = np.zeros(z.shape, np.float32)
    out[cells] = np.where(shaft, depth, np.where(small, depth - half, 0))  # the hollow itself is not filled
    return out


def _standing_water(low: np.ndarray, hollow: np.ndarray) -> np.ndarray:
    """How deep (m) water would stand in the hollow cells: up to the highest place of the lowest way out of them, to
    the ground round them (its own level) or to where there is none (-inf in low) or the grid ends."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, minimum_spanning_tree

    wide = low.shape[1] + 2
    ground = np.pad(low, 1, constant_values=-np.inf).ravel().astype(np.float64)
    cells = np.flatnonzero(np.pad(hollow, 1))
    number = np.zeros(len(ground), np.int64)  # 0: the ground round them, all of it one node
    number[cells] = np.arange(1, len(cells) + 1)
    a, b, pas = [], [], []  # the steps between neighbours, and the higher of the two
    for step in (1, wide - 1, wide, wide + 1, -1, 1 - wide, -wide, -wide - 1):
        to = cells + step
        keep = (number[to] > 0) if step > 0 else (number[to] == 0)  # hollow to hollow: once; and all the ways out
        a.append(number[cells[keep]])
        b.append(number[to[keep]])
        pas.append(np.maximum(ground[cells[keep]], ground[to[keep]]))
        if step > 0:
            out = number[to] == 0
            a.append(number[cells[out]])
            b.append(number[to[out]])
            pas.append(np.maximum(ground[cells[out]], ground[to[out]]))
    a, b, pas = (np.concatenate(v) for v in (a, b, pas))
    # the lowest way between any two cells runs along the tree that joins them all most cheaply
    order = np.lexsort((pas, a, b))  # of the ways out of a cell, the lowest
    a, b, pas = a[order], b[order], pas[order]
    first = np.r_[True, (a[1:] != a[:-1]) | (b[1:] != b[:-1])]
    floor = pas.min() - 1.0  # the weights over zero, which a sparse graph takes for no edge
    n = len(cells) + 1
    tree = minimum_spanning_tree(coo_matrix((pas[first] - floor, (a[first], b[first])), (n, n)).tocsr())
    way, came = breadth_first_order(tree, 0, directed=False)
    step = np.asarray(tree.maximum(tree.T)[way[1:], came[way[1:]]]).ravel() + floor
    level = [-np.inf] * n
    for node, parent, height in zip(way[1:].tolist(), came[way[1:]].tolist(), step.tolist()):
        up = level[parent]
        level[node] = height if height > up else up
    out = np.zeros(low.shape, np.float32)
    out[hollow] = np.array(level[1:]) - ground[cells]
    return out


def fill(z: np.ndarray, res: float) -> tuple[np.ndarray, np.ndarray]:
    """(z with its shafts filled from the ground round them, the shafts' cells). No ground is lowered."""
    every = np.zeros(z.shape, bool)
    for _ in range(PASSES):
        depth = find(z, res)
        if not depth.any():
            break
        z = _filled(z, depth, res)
        every |= depth > 0
    return z, every


def _filled(z: np.ndarray, depth: np.ndarray, res: float) -> np.ndarray:
    """z with these cells (find's), and ROUND m round them, at the height of the ground beyond; at least as high as
    find says, so that nothing of the shaft is left."""
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

    square = np.ones((3, 3), bool)
    gone = ndi.binary_dilation(depth > 0, square, iterations=max(round(ROUND / res), 1)) & np.isfinite(z)
    rim = ndi.binary_dilation(gone, square, iterations=2) & ~gone & np.isfinite(z)
    to, at = np.argwhere(gone), np.argwhere(rim)
    h = z[rim].astype(np.float64)
    new = LinearNDInterpolator(at, h)(to) if len(at) > 3 else np.full(len(to), np.nan)
    if (lost := np.isnan(new)).any():  # outside the rim's outline: at the grid's edge
        new[lost] = NearestNDInterpolator(at, h)(to[lost])
    out = z.copy()
    out[gone] = np.maximum(z[gone] + depth[gone], new)
    return out


def _rewrite(path: Path, z: np.ndarray) -> None:
    """The file's heights changed for z (NaN: none), written beside it and swapped in whole."""
    import rasterio

    with rasterio.open(path) as src:
        profile, packed = src.profile, src.tags(ns="IMAGE_STRUCTURE")
    if "PREDICTOR" in packed:  # not in the profile: without it the file is a third larger
        profile["predictor"] = packed["PREDICTOR"]
    a = np.where(np.isfinite(z), z, profile["nodata"]) if profile.get("nodata") is not None else z
    tmp = path.with_name(path.name + ".part")
    with rasterio.open(tmp, "w", **profile, num_threads="all_cpus") as dst:
        dst.write(a.astype(profile["dtype"]), 1)
    tmp.replace(path)


def _read(path: Path) -> np.ndarray:
    import rasterio

    with rasterio.open(path) as r:
        z = r.read(1).astype(np.float32)
        if r.nodata is not None:
            z[z == np.float32(r.nodata)] = np.nan
    return z


def _base(path: Path, pool: ThreadPoolExecutor) -> int:
    """The shafts of the base DTM filled, in its file; how many there were."""
    import rasterio

    with rasterio.open(path) as r:
        res = abs(r.transform.a)
    z = _read(path)
    pad = round(PAD / res)

    def one(corner: tuple[int, int]):
        r0, c0 = corner
        top, left = max(r0 - pad, 0), max(c0 - pad, 0)
        new, shafts = fill(z[top : r0 + BLOCK + pad, left : c0 + BLOCK + pad], res)
        if not shafts.any():
            return None
        own = slice(r0 - top, r0 - top + BLOCK), slice(c0 - left, c0 - left + BLOCK)
        return corner, new[own], ndi.label(shafts[own], np.ones((3, 3)))[1]

    corners = [(r0, c0) for r0 in range(0, z.shape[0], BLOCK) for c0 in range(0, z.shape[1], BLOCK)]
    found = [x for x in pool.map(one, corners) if x is not None]
    if not found:
        return 0
    for (r0, c0), new, _ in found:  # once every square has been read as it was
        z[r0 : r0 + BLOCK, c0 : c0 + BLOCK] = new
    _rewrite(path, z)
    return sum(n for _, _, n in found)


def _tiles(index: Path, base: Path | None, pool: ThreadPoolExecutor, names: set[str]) -> int:
    """The shafts of these of the corridor's tiles filled, in their files; how many there were. Each tile is looked at
    with its neighbours round it, and the base DTM where it has none."""
    meta = json.loads(index.read_text(encoding="utf-8"))
    res, tile_m, pad = meta["res"], meta["tile_m"], round(PAD / meta["res"])
    files = {(t["ix"], t["iy"]): index.parent / t["file"] for t in meta["tiles"]}
    todo = [key for key, f in files.items() if f.name in names]
    need = sorted({k for key in todo for k in around(key)} & set(files))
    grids = dict(zip(need, pool.map(_read, [files[k] for k in need]), strict=True))
    under = Raster(base) if base is not None else None

    def one(key: tuple[int, int]) -> int:
        z, (x0, y1) = with_neighbours(key, grids, tile_m, res, pad)
        edge = (len(z) - len(grids[key])) // 2  # the tile with its overlap starts so many cells in
        mine = slice(edge, len(z) - edge), slice(edge, len(z) - edge)
        outside = np.isnan(z)
        outside[mine] = False
        r, c = np.nonzero(outside)
        if under is not None and len(r):
            z[r, c] = under.sample(x0 + (c + 0.5) * res, y1 - (r + 0.5) * res)
        new, shafts = fill(z, res)
        if np.array_equal(new[mine], z[mine], equal_nan=True):
            return 0
        _rewrite(files[key], new[mine])
        return ndi.label(shafts[pad:-pad, pad:-pad], np.ones((3, 3)))[1]

    return sum(pool.map(one, todo))


def fill_shafts(stage, tiles_too: bool = True) -> int:
    """The shafts in the stage's terrain as fetched filled, in its files: the base DTM's and, with tiles_too, the
    corridor's tiles; how many there were. Only the files not gone through yet are read: new tiles, a layer fetched
    again."""
    base = manifest.layer_path(stage.area, "terrain")
    index = manifest.layer_path(stage.area, "terrain_fine") if tiles_too else None
    tiles = []
    if index is not None:
        tiles = [index.parent / t["file"] for t in json.loads(index.read_text(encoding="utf-8"))["tiles"]]
    record = stage.area.kind_dir("terrain") / LOOKED
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]
    try:
        was = json.loads(record.read_text(encoding="utf-8"))
        looked = was["files"] if was["code"] == code else {}
    except (OSError, ValueError, KeyError):
        looked = {}

    def left(f: Path) -> list[int]:
        return [f.stat().st_mtime_ns, f.stat().st_size]

    files = ([base] if base is not None else []) + tiles
    todo = {f for f in files if looked.get(f.name) != left(f)}
    if not todo:
        return 0
    n = 0
    with ThreadPoolExecutor(min(os.cpu_count() or 4, 8)) as pool:
        if base in todo:
            n += _base(base, pool)
        if names := {f.name for f in todo if f != base}:
            n += _tiles(index, base, pool, names)
    looked |= {f.name: left(f) for f in files}
    record.write_text(json.dumps({"code": code, "files": looked}, indent=1), encoding="utf-8")
    if n:
        print(f"  {n} shafts in the terrain data (false holes) filled from the ground round them")
    return n
