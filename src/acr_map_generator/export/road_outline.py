"""The outline of the road found as an area (side roads, junction corners, widenings: process/surface.py) as a smooth line.

The area is a mask of 0.5 m cells. Read triangle by triangle on the terrain's 1 m grid its edge is a sawtooth, so here
the mask is averaged over SIGMA m (a Gaussian) and the road goes as far as that average is a half: the cells' steps are
gone, a straight edge stays where it is and a corner comes out round. The route's own road counts as road in it, so the
outline runs into the route's edge. The terrain mesh takes the outline as its own vertices (terrain_mesh.build_tiles).

Worked out in blocks of BLOCK m round the area only, each with MARGIN m of its neighbours, on one grid for the whole stage:
neighbouring blocks agree.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy.ndimage import gaussian_filter, label
from scipy.spatial import cKDTree

CELL = 0.5  # m: the mask's cells
SIGMA = 1.2  # m: the mask is averaged this wide
BLOCK = 128  # m
MARGIN = 8  # m of context round a block
PROBE = 2  # m between the points that look for the area
# The outline ends at the route's edge where the average has less than this of the area in it: along the edge beside a
# mouth that is about 0.15 m beyond the edge, and a sharp bend's inner side is no area without one
LEAST = 0.05
STEP = 0.75  # m between the outline's vertices in the mesh
CLEAR = 0.3  # m from the outline no other vertex of the ground
# m from the route's edge the outline keeps, but where it ends on it: nearer, its vertices would break the edge, its strip
# and the painted lines (rows of vertices 1 m apart) into notches
APART = 0.55
TO_EDGE = 0.85  # m: ... no further than this from where it comes that near to a vertex of the edge
SHORTEST = 0.3  # m: no shorter side
LEAST_M2 = 6.0  # a patch of road, or a hole in it, smaller than this is none


class RoadOutline:
    """cover: (x, y) -> (route, area): how much of the route's road there is at the points (0..1), and the surface of the
    road's area there by the mesh's rules, or None; mask: (x, y) -> the surface in the mask or None; bounds: x0, y0, x1, y1.

    lines: the closed lines round the road, route included, as (n, 2) points up to 0.7 m apart."""

    def __init__(self, cover, mask, bounds):
        blocks = self._blocks(cover, mask, bounds)
        cells: list[np.ndarray] = []
        names: list[np.ndarray] = []
        a, b = [], []
        n, m = int(BLOCK / CELL), int(MARGIN / CELL)
        # per block the average less a half (0: the outline) at the cells' centres
        self._level = np.zeros((len(blocks), n + 1, n + 1), dtype=np.float32)
        for i, (bx, by) in enumerate(blocks):
            # the cells' centres; one more on the far sides, the next block's first
            x = bx * BLOCK + (np.arange(-m, n + m + 1) + 0.5) * CELL
            y = by * BLOCK + (np.arange(-m, n + m + 1) + 0.5) * CELL
            gx, gy = np.meshgrid(x, y)
            route, names_here = cover(gx, gy)
            area = names_here != None  # noqa: E711 (object array)
            smooth = lambda v: gaussian_filter(v.astype(np.float64), SIGMA / CELL, truncate=4.0)  # noqa: E731
            extra = smooth(np.where(area, 1.0 - route, 0.0))
            level = np.minimum(smooth(route) + extra - 0.5, extra - LEAST)
            level[level == 0] = -1e-9  # never just on it
            for on in (level < 0, level > 0):
                _drop_small(level, on)
            level = level[m:-m, m:-m]
            self._level[i] = level
            own = area[m:-m, m:-m][:-1, :-1]
            at = np.column_stack([gx[m:-m, m:-m][:-1, :-1][own], gy[m:-m, m:-m][:-1, :-1][own]])
            cells.append(at)
            names.append(names_here[m:-m, m:-m][:-1, :-1][own])
            p, q = _crossings(level, bx * n, by * n)
            a.append(p)
            b.append(q)
        self.lines = _join(np.vstack(a), np.vstack(b)) if a else []
        self._names = np.concatenate(names) if names else np.zeros(0, dtype=object)
        self._tree = cKDTree(np.vstack(cells)) if len(self._names) else None
        # which of them lies at each place (-1: none)
        at = np.array(blocks, dtype=np.int64).reshape(-1, 2)
        self._first = at.min(axis=0, initial=0)
        self._at = np.full(at.max(axis=0, initial=0) - self._first + 1, -1)
        self._at[tuple((at - self._first).T)] = np.arange(len(at))

    @staticmethod
    def _blocks(cover, mask, bounds) -> list[tuple[int, int]]:
        x0, y0, x1, y1 = (int(np.floor(v / BLOCK)) for v in bounds)
        size = 8  # blocks looked through at a time
        found = set()
        for by in range(y0, y1 + 1, size):
            for bx in range(x0, x1 + 1, size):
                gx, gy = np.meshgrid(
                    np.arange(bx * BLOCK, min(bx + size, x1 + 1) * BLOCK, PROBE, dtype=np.float64),
                    np.arange(by * BLOCK, min(by + size, y1 + 1) * BLOCK, PROBE, dtype=np.float64),
                )
                on = mask(gx, gy) != None  # noqa: E711 (object array)
                gx, gy = gx[on], gy[on]
                on = cover(gx, gy)[1] != None  # noqa: E711
                for dx in (-3.0, 3.0):  # the outline may lie in the next block
                    for dy in (-3.0, 3.0):
                        at = np.column_stack([(gx[on] + dx) // BLOCK, (gy[on] + dy) // BLOCK]).astype(int)
                        found.update(map(tuple, np.unique(at, axis=0).tolist()))
        return sorted(found)

    def inside(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Whether points lie within the outline."""
        out = np.zeros(len(x), bool)
        n = int(BLOCK / CELL)
        u, v = x / CELL - 0.5, y / CELL - 0.5  # in cells, from centre to centre
        bu, bv = (np.floor(a / n).astype(np.int64) - f for a, f in zip((u, v), self._first))
        k = np.flatnonzero((bu >= 0) & (bu < self._at.shape[0]) & (bv >= 0) & (bv < self._at.shape[1]))
        k = k[self._at[bu[k], bv[k]] >= 0]
        i = self._at[bu[k], bv[k]]
        u, v = u[k] - (bu[k] + self._first[0]) * n, v[k] - (bv[k] + self._first[1]) * n
        c, r = u.astype(np.int64), v.astype(np.int64)
        fu, fv = u - c, v - r
        top = self._level[i, r, c] * (1 - fu) + self._level[i, r, c + 1] * fu
        low = self._level[i, r + 1, c] * (1 - fu) + self._level[i, r + 1, c + 1] * fu
        out[k] = top * (1 - fv) + low * fv > 0
        return out

    def name(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """The surface of the area's nearest cell."""
        return self._names[self._tree.query(np.column_stack([x, y]))[1]]


def _drop_small(level: np.ndarray, on: np.ndarray) -> None:
    """The small patches of `on` turned over. One that reaches the array's side stays: it goes on there. (A patch this
    small that touches a block lies whole within its margin: the next block turns it over too.)"""
    lab, k = label(on)
    if k < 2:
        return
    size = np.bincount(lab.ravel())
    small = size < LEAST_M2 / CELL**2
    small[0] = False
    small[np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]])] = False
    flip = small[lab]
    level[flip] = np.where(level[flip] > 0, -1e-3, 1e-3)


# Marching squares: a cell's corners 0 (row, col), 1 (row, col + 1), 2 (row + 1, col + 1), 3 (row + 1, col), its side k
# from corner k to the next one; for every set of corners inside (bit k) the pieces of outline, from side to side
_PIECES = {
    1: ((3, 0),), 2: ((0, 1),), 3: ((3, 1),), 4: ((1, 2),), 6: ((0, 2),), 7: ((3, 2),), 8: ((2, 3),), 9: ((2, 0),),
    11: ((2, 1),), 12: ((1, 3),), 13: ((1, 0),), 14: ((0, 3),), 5: ((3, 0), (1, 2)), 10: ((0, 1), (2, 3)),
}  # fmt: skip


def _crossings(level: np.ndarray, col0: int, row0: int) -> tuple[np.ndarray, np.ndarray]:
    """The pieces of the line level = 0 in a block whose first corner is the grid's (col0, row0): from, to, each (k, 4):
    x, y (m) and which grid side it is on (twice the corner's column + 1 where along x, twice its row + 1 where along y)."""
    corner = (level[:-1, :-1], level[:-1, 1:], level[1:, 1:], level[1:, :-1])
    case = sum((c > 0).astype(np.int64) << k for k, c in enumerate(corner))
    step = ((0, 0), (0, 1), (1, 1), (1, 0))  # row, column of each corner

    def on_side(r, c, k):
        (r0, c0), (r1, c1) = step[k], step[(k + 1) % 4]
        z0, z1 = corner[k][r, c], corner[(k + 1) % 4][r, c]
        f = z0 / (z0 - z1)
        col, row = c + col0 + c0 + f * (c1 - c0), r + row0 + r0 + f * (r1 - r0)
        key = (2 * (c + col0) + c0 + c1, 2 * (r + row0) + r0 + r1)
        return np.column_stack([(col + 0.5) * CELL, (row + 0.5) * CELL, *key])

    a, b = [], []
    for k, pieces in _PIECES.items():
        r, c = np.nonzero(case == k)
        for i, j in pieces:
            a.append(on_side(r, c, i))
            b.append(on_side(r, c, j))
    return np.vstack(a), np.vstack(b)


def _join(a: np.ndarray, b: np.ndarray) -> list[np.ndarray]:
    """The pieces joined end to end into lines (closed ones with their first point again at the end)."""
    if not len(a):
        return []
    ends = np.vstack([a, b])
    _, first, of = np.unique(ends[:, 2:].astype(np.int64), axis=0, return_index=True, return_inverse=True)
    xy, of = ends[first, :2], of.ravel()
    start, end = of[: len(a)], of[len(a) :]
    after = np.full(len(xy), -1)
    after[start] = end
    heads = np.setdiff1d(start, end)  # open lines' first
    after, seen, lines = after.tolist(), np.zeros(len(xy), bool).tolist(), []
    for i in [*heads.tolist(), *range(len(xy))]:
        if seen[i]:
            continue
        line = [i]
        seen[i] = True
        k = after[i]
        while k >= 0 and not seen[k]:
            line.append(k)
            seen[k] = True
            k = after[k]
        if k == i:
            line.append(i)
        if len(line) > 2:
            lines.append(xy[line])
    return lines


def outside(line: np.ndarray, beyond, in_mesh) -> list[tuple[np.ndarray, bool, bool]]:
    """The parts of a line of the outline more than APART m beyond the route's edge, a point every STEP m: (points,
    whether it goes on to that edge at its beginning, at its end). beyond: points -> m beyond the edge; in_mesh: points ->
    whether the mesh has ground there."""
    o, there = beyond(line) - APART, in_mesh(line)
    keep = (o > 0) & there
    if not keep.any():
        return []
    if np.array_equal(line[0], line[-1]) and not keep.all():  # a closed one begins where it is left out
        k = int(np.argmin(keep[:-1]))
        line, o, there, keep = (np.concatenate([v[k:-1], v[: k + 1]]) for v in (line, o, there, keep))
    at = np.flatnonzero(np.diff(np.r_[0, keep.astype(int), 0]))
    out = []
    for a, b in zip(at[::2], at[1::2]):
        part, ends = [line[a:b]], []
        for i, k in ((a, a - 1), (b - 1, b)):  # the first and last point, the one left out next to it
            ends.append(0 <= k < len(line) and bool(there[k]))
            if ends[-1]:
                p = line[i] + (line[k] - line[i]) * o[i] / (o[i] - o[k])
                part = [p[None], *part] if k < i else [*part, p[None]]
        p = np.vstack(part)
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
        if s[-1] < SHORTEST:
            continue
        t = np.linspace(0, s[-1], int(np.ceil(s[-1] / STEP)) + 1)
        out.append((np.column_stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]), *ends))
    return out


class Fit(NamedTuple):
    """The outline in the mesh (fit)."""

    add: np.ndarray  # (m, 3) the points to add
    drop: np.ndarray  # (n,) bool: which of the route's points to leave out
    off_grid: np.ndarray  # (k, 2) the grid's points to leave out (whole m)
    sides: np.ndarray  # (j, 2) the outline's sides, the road on their left from above: points, the route's n, then add


def fit(parts, height, pts: np.ndarray, edge: np.ndarray, fixed: np.ndarray) -> Fit:
    """The outline as sides of the mesh's triangles. parts: outside()'s; height: (points beyond the route's edge) -> z;
    pts: (n, 3) the route's points, edge (n,) which lie on its edges, fixed (n,) which must stay. An end on the route's
    edge is one of its points there: of those within TO_EDGE, the one the outline turns least to.

    A Delaunay triangulation has a side between two points where the circle over it holds no other point. So other points
    are taken out of those circles, and where a point in one must stay (the route's, another piece of outline) the
    side is halved."""
    none = Fit(np.zeros((0, 3)), np.zeros(len(pts), bool), np.zeros((0, 2), dtype=np.int64), np.zeros((0, 2), int))
    if not parts:
        return none
    n = len(pts)
    to_edge = cKDTree(pts[edge, :2])
    edge = np.flatnonzero(edge)
    new, lines, k = [], [], n
    for p, *on_edge in parts:
        idx = np.arange(k, k + len(p))
        k += len(p)
        new.append(np.column_stack([p, height(p)]))
        ends = [[], []]
        for e, on in enumerate(on_edge):
            to = np.array(to_edge.query_ball_point(p[-e], TO_EDGE), dtype=np.int64) if on else []
            if len(to):  # (none: rows of a tight bend left out)
                go = pts[edge[to], :2] - p[-e]
                ahead = p[-e] - p[min(1, len(p) - 1) if e == 0 else -2]
                ends[e] = [edge[to[np.argmax(go @ ahead / np.hypot(*go.T))]]]
        if ends[0] and ends[0] == ends[1]:  # out and back to the same point
            ends[1] = []
        idx = np.r_[ends[0], idx, ends[1]].astype(np.int64)
        lines.append(np.column_stack([idx[:-1], idx[1:]]))
    v, side = np.vstack([pts, *new]), np.vstack(lines)
    side = side[~np.isnan(v[side, 2]).any(axis=1)]
    if not len(side):
        return none
    near = np.isfinite(cKDTree(v[side].mean(axis=1)[:, :2]).query(pts[:, :2], distance_upper_bound=2.0)[0])
    for _ in range(3):
        stay = np.unique(np.r_[np.flatnonzero(near & fixed), side.ravel()])
        hit = _in_circle(v, side, stay)
        if not hit.any():
            break
        mid = v[side[hit]].mean(axis=1)
        z = height(mid[:, :2])
        mid[:, 2] = np.where(np.isnan(z), mid[:, 2], z)
        k = np.arange(len(v), len(v) + len(mid))
        v = np.vstack([v, mid])
        side = np.vstack([side[~hit], np.column_stack([side[hit, 0], k]), np.column_stack([k, side[hit, 1]])])
    p, q = v[side[:, 0], :2], v[side[:, 1], :2]
    drop = near & ~fixed
    drop[side[side < n]] = False
    drop[drop] = _close(pts[drop, :2], p, q)
    grid = np.round((p + q) / 2).astype(np.int64)
    grid = np.unique(np.vstack([grid + [dx, dy] for dx in (-1, 0, 1) for dy in (-1, 0, 1)]), axis=0)
    used, at = np.unique(side[side >= n], return_inverse=True)
    side[side >= n] = n + at.ravel()
    return Fit(v[used], drop, grid[_close(grid.astype(np.float64), p, q)], side)


def _in_circle(v: np.ndarray, side: np.ndarray, among: np.ndarray) -> np.ndarray:
    """Which sides (pairs of the points v) have one of the points `among` in the circle over them, their ends apart."""
    if not len(side) or not len(among):
        return np.zeros(len(side), bool)
    a, b = v[side[:, 0], :2], v[side[:, 1], :2]
    size = np.hypot(*(b - a).T)
    d, k = cKDTree(v[among, :2]).query((a + b) / 2, k=min(4, len(among)))
    d, k = d.reshape(len(side), -1), among[k.reshape(len(side), -1)]
    in_it = (d < size[:, None] / 2 - 1e-6) & (k != side[:, :1]) & (k != side[:, 1:])
    return in_it.any(axis=1) & (size > 2 * SHORTEST)


def _close(x: np.ndarray, p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Which points x lie within CLEAR of a side p-q of the outline or in the circle over it."""
    out = np.zeros(len(x), bool)
    if not len(x) or not len(p):
        return out
    mid, half = (p + q) / 2, np.hypot(*(q - p).T) / 2
    d, k = cKDTree(mid).query(x, k=min(6, len(p)), distance_upper_bound=half.max() + CLEAR)
    d, k = d.reshape(len(x), -1), k.reshape(len(x), -1)
    i, j = np.nonzero(np.isfinite(d))
    s = k[i, j]
    pq = q[s] - p[s]
    f = np.clip(((x[i] - p[s]) * pq).sum(axis=1) / np.maximum((pq**2).sum(axis=1), 1e-12), 0, 1)
    off = np.hypot(*(x[i] - p[s] - f[:, None] * pq).T)
    out[i[(off < CLEAR) | (d[i, j] < half[s])]] = True
    return out
