"""A grid cut into square tiles (the corridor's, ix and iy its column and row from the CRS's origin): a tile put
together with what is round it, for what has to see past its edge."""

from __future__ import annotations

import numpy as np


def around(tile: tuple[int, int]) -> list[tuple[int, int]]:
    """A tile of a grid and the eight round it, itself the last."""
    ix, iy = tile
    return [(ix + i, iy + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j] + [tile]


def with_neighbours(
    tile: tuple[int, int], grids: dict[tuple[int, int], np.ndarray], tile_m: float, res: float, pad: int
) -> tuple[np.ndarray, tuple[float, float]]:
    """A tile (ix, iy) of a grid of tiles with `pad` cells round it from its neighbours, NaN where none has a value, and
    its corner (west, north). grids: the tiles' cells, north at the top, each with the same overlap on its four sides or
    none. The tile's own cells win, with its overlap."""
    n = round(tile_m / res)
    z = np.full((n + 2 * pad, n + 2 * pad), np.nan, np.float32)
    for key in around(tile):
        a = grids.get(key)
        if a is None:
            continue
        over = (len(a) - n) // 2
        row, col = pad - (key[1] - tile[1]) * n - over, pad + (key[0] - tile[0]) * n - over
        r0, r1, c0, c1 = max(row, 0), min(row + len(a), len(z)), max(col, 0), min(col + len(a), len(z))
        if r0 < r1 and c0 < c1:
            part = a[r0 - row : r1 - row, c0 - col : c1 - col]
            np.copyto(z[r0:r1, c0:c1], part, where=np.isfinite(part))
    return z, (tile[0] * tile_m - pad * res, (tile[1] + 1) * tile_m + pad * res)
