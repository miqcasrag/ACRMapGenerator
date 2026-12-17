"""Vista mesh: coarsest under the drawn corridor, and the LADDER when a long route exceeds the cap (synthetic grid)."""

import numpy as np
import pytest
from scipy.spatial import cKDTree

from acr_map_generator.export.vista import LADDER, ZONES, fit_mesh, grid_points

CORRIDOR = 250.0


def grid(half=2048.0):
    """A base grid ±half m around a straight 2 km route along X, its distances and the outer edge."""
    g, fine = ZONES[-1][1], ZONES[0][1]
    lo, hi = -half, half
    gx, gy = np.meshgrid(np.arange(lo, hi + 1e-9, fine), np.arange(lo, hi + 1e-9, fine))
    gx, gy = gx.ravel(), gy.ravel()
    route = np.column_stack([np.arange(-1000.0, 1000.1, 10.0), np.zeros(201)])
    d, _ = cKDTree(route).query(np.column_stack([gx, gy]))
    edge = (gx == lo) | (gx == hi) | (gy == lo) | (gy == hi)
    assert lo % g == 0
    return gx, gy, d, route, edge


def flat(x, y):
    return 0.01 * x + 0.02 * y


def test_coarsest_under_the_corridor_fine_beyond():
    gx, gy, d, route, edge = grid()
    ix, iy = gx.astype(np.int64), gy.astype(np.int64)
    d_cov, _ = cKDTree(route).query(np.column_stack([gx, gy]), distance_upper_bound=CORRIDOR)
    keep = grid_points(ix, iy, d, d_cov, ZONES, CORRIDOR)
    far = ZONES[-1][1]
    hidden = d_cov < CORRIDOR - far
    assert hidden.any()
    assert np.all((ix[keep & hidden] % far == 0) & (iy[keep & hidden] % far == 0))
    # just beyond, the fine band as before
    band = (d >= CORRIDOR - far) & (d < ZONES[0][0])
    fine = ZONES[0][1]
    assert keep[band].sum() == (band & (ix % fine == 0) & (iy % fine == 0)).sum()
    # no corridor: the grid as ZONES alone gives it
    none = grid_points(ix, iy, d, np.full(d.shape, np.inf), ZONES, CORRIDOR)
    assert none.sum() > keep.sum()


def test_triangles_touching_the_coarse_band_lie_under_the_corridor():
    gx, gy, d, route, edge = grid()
    d_cov, _ = cKDTree(route).query(np.column_stack([gx, gy]), distance_upper_bound=CORRIDOR)
    pts, tri, step = fit_mesh(gx, gy, d, d_cov, edge, CORRIDOR, flat, 10**9)
    assert step == 0
    top = tri[np.all(np.abs(pts[tri, 2] - flat(pts[tri, 0], pts[tri, 1])) < 1e-6, axis=1)]  # not the skirt
    pd, _ = cKDTree(route).query(pts[:, :2])
    touches = (pd[top] < CORRIDOR - ZONES[-1][1]).any(axis=1)
    cen, _ = cKDTree(route).query(pts[top[touches]].mean(axis=1)[:, :2])
    assert touches.any() and cen.max() < CORRIDOR


def test_ladder_steps_down_to_fit_the_cap():
    gx, gy, d, route, edge = grid()
    inf = np.full(d.shape, np.inf)
    _, tri0, step0 = fit_mesh(gx, gy, d, inf, edge, 0.0, flat, 10**9)
    assert step0 == 0
    cap = len(tri0) - 1
    _, tri, step = fit_mesh(gx, gy, d, inf, edge, 0.0, flat, cap)
    assert step > 0 and len(tri) <= cap
    with pytest.raises(RuntimeError, match="coarsest LADDER step"):
        fit_mesh(gx, gy, d, inf, edge, 0.0, flat, 100)


def test_heights_sampled_once_per_point_and_holes_dropped():
    gx, gy, d, route, edge = grid()
    calls = []

    def z_at(x, y):
        calls.append(len(x))
        z = flat(x, y)
        z[(x > 500) & (y > 500)] = np.nan  # no DTM in one corner
        return z

    inf = np.full(d.shape, np.inf)
    pts, tri, step = fit_mesh(gx, gy, d, inf, edge, 0.0, z_at, 10**9)
    assert len(calls) == 1 and not np.isnan(pts[:, 2]).any()
    assert not np.any((pts[:, 0] > 500) & (pts[:, 1] > 500))
    calls.clear()
    _, _, step = fit_mesh(gx, gy, d, inf, edge, 0.0, z_at, len(tri) - 1)  # steps down: each point sampled once
    assert step > 0 and sum(calls) <= len(gx)


def test_every_ladder_spacing_sits_on_the_base_grid():
    fine = ZONES[0][1]
    for zones in LADDER:
        assert all(spc % fine == 0 for _, spc in zones)
        assert [dmax for dmax, _ in zones] == sorted(dmax for dmax, _ in zones)
