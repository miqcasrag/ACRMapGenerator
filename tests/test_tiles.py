"""A tile with its neighbours round it (core/tiles.py)."""

import numpy as np
import pytest

from acr_map_generator.core.tiles import around, with_neighbours


@pytest.mark.parametrize("over", [0, 2])
def test_a_tile_with_its_neighbours_is_a_piece_of_the_whole(over):
    n, pad = 8, 3
    whole = np.arange(40 * 40, dtype=np.float32).reshape(40, 40)  # tiles 0-4, north at the top, 8 cells each

    def cut(ix, iy, m):
        top, left = (4 - iy) * n - m, ix * n - m
        return whole[top : top + n + 2 * m, left : left + n + 2 * m]

    grids = {k: cut(*k, over) for k in around((2, 2)) if k != (3, 3)}
    z, corner = with_neighbours((2, 2), grids, 4.0, 0.5, pad)
    want = cut(2, 2, pad).copy()
    got = np.isfinite(z)
    assert np.array_equal(z[got], want[got])
    assert corner == (2 * 4.0 - 1.5, 3 * 4.0 + 1.5)
    missing = np.zeros(z.shape, bool)
    missing[: pad - over, -(pad - over) :] = True  # the corner only the tile that is not there has
    assert np.array_equal(~got, missing)
