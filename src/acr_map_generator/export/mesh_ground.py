"""Heights on the ground as it is built: the triangles of the stage's collision mesh, with its ditches, verges and road,
where the terrain model (even with the banks shaped) has the land as it was. For what is put on that ground piece by
piece (the rally day's signs, bales, people; the grass): up to some hundred thousand points against a mesh of some
million triangles."""

from __future__ import annotations

import numpy as np

CELL = 2.0  # m: the grid that finds the triangles near the points
CHUNK = 2_000_000  # point-triangle pairs at a time


class MeshGround:
    """pos (n, 3), prims {material: (m, 3) indices}: the collision mesh in the Stage IR's frame (x east, y up, z south of
    `origin` E, N)."""

    def __init__(self, pos: np.ndarray, prims: dict[str, np.ndarray], origin):
        self.pos, self.tri = np.asarray(pos, float), np.vstack([np.asarray(v).reshape(-1, 3) for v in prims.values()])
        self.origin = origin

    def height(self, xy, near) -> np.ndarray:
        """The ground's height at each point (E, N): of the surfaces over it the one nearest to `near` (a road over
        another), NaN where there is none."""
        p = np.atleast_2d(np.asarray(xy, float))[:, :2]
        q = np.column_stack([p[:, 0] - self.origin[0], self.origin[1] - p[:, 1]])
        near = np.broadcast_to(np.asarray(near, float), len(q))
        out = np.full(len(q), np.nan)
        if not len(q):
            return out
        k, box = self._beside(q)
        a, b, c = (self.pos[self.tri[k, j]] for j in range(3))
        u, v = b - a, c - a
        den = u[:, 0] * v[:, 2] - u[:, 2] * v[:, 0]
        flat = np.abs(den) > 1e-9  # not upright: that has no height
        a, u, v, den, box = a[flat], u[flat], v[flat], den[flat], box[flat]
        if not len(a):
            return out
        # the triangles of each cell of the grid (one entry per cell a triangle's box touches), sorted by cell
        lo = q.min(0)
        size = ((q.max(0) - lo) // CELL).astype(int) + 1
        wide, deep = box[:, 1] - box[:, 0] + 1, box[:, 3] - box[:, 2] + 1
        tri = np.repeat(np.arange(len(a)), wide * deep)
        nth = np.arange(len(tri)) - np.repeat(np.cumsum(wide * deep) - wide * deep, wide * deep)
        cell = (box[tri, 0] + nth // deep[tri]) * size[1] + box[tri, 2] + nth % deep[tri]
        o = np.argsort(cell, kind="stable")
        tri, cell = tri[o], cell[o]
        at = ((q - lo) // CELL).astype(int)
        at = at[:, 0] * size[1] + at[:, 1]
        first, n = np.searchsorted(cell, at), np.searchsorted(cell, at, side="right")
        n -= first
        ends = np.cumsum(n)
        i = 0
        while i < len(q):  # so many points at a time that they make about CHUNK pairs
            e = max(i + 1, int(np.searchsorted(ends, ends[i] - n[i] + CHUNK, side="right")))
            j = np.repeat(np.arange(i, e), n[i:e])
            f = tri[np.arange(len(j)) - np.repeat(ends[i:e] - n[i:e] - (ends[i] - n[i]), n[i:e]) + first[j]]
            w = q[j] - a[f][:, [0, 2]]
            s = (w[:, 0] * v[f, 2] - w[:, 1] * v[f, 0]) / den[f]
            t = (u[f, 0] * w[:, 1] - u[f, 2] * w[:, 0]) / den[f]
            hit = (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1 + 1e-6)
            j, f, s, t = j[hit], f[hit], s[hit], t[hit]
            y = a[f, 1] + s * u[f, 1] + t * v[f, 1]
            o = np.argsort(-np.abs(y - near[j]), kind="stable")  # the nearest last: it stays
            out[j[o]] = y[o]
            i = e
        return out

    def _beside(self, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The triangles whose box, to the grid's cell, has a point in it, and that box: the cells from and to along x,
        from and to along z."""
        lo = q.min(0)
        size = ((q.max(0) - lo) // CELL).astype(int) + 1
        count = np.zeros(size + 1, np.int32)  # summed up over both axes: the points in a box by its corners
        np.add.at(count, tuple(((q - lo) // CELL).astype(int).T + 1), 1)
        count = count.cumsum(0).cumsum(1)
        box = []
        for axis, low, n in ((0, lo[0], size[0]), (2, lo[1], size[1])):
            # each vertex's cell, one past the grid at either end; then each triangle's first and last
            c = np.clip(np.floor((self.pos[:, axis] - low) / CELL), -1, n).astype(np.int32) + 1
            i, j, k = (c[self.tri[:, v]] for v in range(3))
            box += [np.maximum(np.minimum(np.minimum(i, j), k) - 1, 0), np.minimum(np.maximum(np.maximum(i, j), k), n)]
        x0, x1, z0, z1 = box
        k = np.flatnonzero(count[x1, z1] - count[x0, z1] - count[x1, z0] + count[x0, z0] > 0)
        return k, np.column_stack([x0[k], x1[k] - 1, z0[k], z1[k] - 1]).astype(np.int64)
