"""The terrain mesh is closed: no see-through gaps between its triangles, nor along its tiles' edges (synthetic)."""

import numpy as np
import pytest

from acr_map_generator.export.terrain_mesh import TILE, ZONES_LIGHT, Frame, build_tiles, triangulate

HALF = 3.0
FRAME = Frame(0.0, 0.0)  # the stage frame is E, -N


class Ground:
    """A terrain model given as a function of E, N."""

    bounds, res = (-420.0, -180.0, 420.0, 340.0), 0.5

    def __init__(self, z):
        self.z = z

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(self.z(x, y), float)


def line():
    """A road that crosses the grid at a slant (E, N), and a tile edge at E 0."""
    e = np.arange(-300.0, 300.0, 2.0)
    return np.column_stack([e, 100.0 + 0.4 * e])


def off_road(e, n):
    """m left of the line() above."""
    return (n - 100.0 - 0.4 * e) / np.hypot(1, 0.4)


def cut(e, n):
    """Flat by the road, a 50 degree bank 2.5 m beyond its left edge."""
    return 50.0 + 1.2 * np.clip(off_road(e, n) - HALF - 2.5, 0.0, 4.0)


def build(ground, **kw):
    cl = line()
    return build_tiles(ground, FRAME, cl * [1, -1], HALF, "asphalt", road_z=np.full(len(cl), 50.0),
                       verbose=False, zones=ZONES_LIGHT, **kw)  # fmt: skip


def open_edges(tiles):
    """The mesh's open edges, the tiles put together, that are not on its outer border: (k, 2, 3)."""
    pos, tri, o = [], [], 0
    for t in tiles:
        pos.append(t.positions)
        tri += [m + o for m in t.materials.values() if len(m)]
        o += len(t.positions)
    pos, tri = np.vstack(pos), np.vstack(tri)
    _, first, inv = np.unique(np.round(pos, 4), axis=0, return_index=True, return_inverse=True)
    pos, tri = pos[first], inv.ravel()[tri]
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    uniq, cnt = np.unique(ed, axis=0, return_counts=True)
    assert cnt.max() <= 2
    p = pos[uniq[cnt == 1]]
    lo, hi = pos.min(axis=0)[:2], pos.max(axis=0)[:2]
    border = ((p[:, :, :2] == lo).all(axis=1) | (p[:, :, :2] == hi).all(axis=1)).any(axis=1)
    return p[~border]


def test_triangles_leave_no_gap_and_use_every_point():
    # road rows 1 m apart, their points on one line and as close as 0.1 m: what qhull's joggle got wrong in a big tile
    across = np.array([-4.5, -4.0, -3.6, -3.4, -3.2, -3.0, -2.85, -2.73, 0.0, 2.73, 2.85, 3.0, 3.2, 3.4, 3.6, 4.0, 4.5])
    a = np.radians(np.linspace(0, 300, 6_000))
    r = 4000.0 + across[:, None]
    ring = np.column_stack([(r * np.cos(a)).ravel(), (r * np.sin(a)).ravel()])
    box = np.array([[-5000.0, -5000.0], [5000.0, -5000.0], [5000.0, 5000.0], [-5000.0, 5000.0]])
    pts = np.vstack([ring, box])
    tri = triangulate(pts)
    assert len(np.unique(tri)) == len(pts)
    ed = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1).astype(np.int64)
    assert (np.unique(ed[:, 0] * len(pts) + ed[:, 1], return_counts=True)[1] == 1).sum() == 4  # the box's sides
    p = pts[tri] * [1, -1]
    u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    area = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
    assert (area > 0).all() and area.sum() == pytest.approx(1e8)


def test_the_mesh_is_closed_also_where_a_side_road_ends_by_a_tile_edge():
    # a side road on one side of the tile edge at x 0: the grid is fine around it on both sides of the edge
    def side_road(x, y):
        out = np.full(np.shape(x), None, dtype=object)
        out[(np.asarray(x) > 2) & (np.asarray(x) < 8) & (np.abs(np.asarray(y) - 200) < 40)] = "asphalt"
        return out

    tiles = build(Ground(cut), extra_road=side_road)
    assert len({t.ix for t in tiles}) > 1 and TILE > 300
    assert len(open_edges(tiles)) == 0
