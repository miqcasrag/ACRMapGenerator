"""The stage's line as a smooth curve through its vertices, for the build.

A line drawn along OSM roads is a polygon: its vertices are 9-12 m apart (up to 200 m on straights), and a curve is a
row of corners (on Perafort SS4, 248 vertices turn by more than 10 degrees at once, up to 46 degrees in 2 m). Measured
from a polygon, the road's edges and the mesh have corners too. The build follows a centripetal Catmull-Rom curve
through every vertex instead (the same curve the app draws through moved vertices, gui/web/build.js curveThrough): it
passes through each vertex the line was drawn through, rounds the corners between them and does not overshoot or loop.
A long segment (a straight drawn with two vertices) is held straight up to ANCHOR m from its ends: without that, the
curve leaves a 100 m straight beside a hairpin drawn as one corner at half the corner's angle and runs up to 10 m off
it (Perafort SS2); with it no point of the curve is more than 1.7 m off the drawn line there, 0.85 m on SS4.

A vertex where the line turns back on itself (REVERSAL degrees or more, its segments shorter than SPIKE_M) is a slip of
the drawing (a vertex dragged past the next one, a node of OSM out of order): the line goes out a few metres and comes
straight back, which folds the road's mesh. It is dropped.
"""

from __future__ import annotations

import numpy as np

REVERSAL = 170.0  # degrees: a turn this sharp at one vertex is the line coming back along itself
SPIKE_M = 20.0  # m: ... where both its segments are shorter than this (a real hairpin is not drawn in one vertex)
MIN_SEG = 0.01  # m: closer vertices are one
STEP = 1.0  # m between the points of the curve
ANCHOR = 10.0  # m: a segment longer than 2.5 times this is held straight but for this much at each end


def arc_length(xy) -> np.ndarray:
    """Distance (m) along a line from its first vertex to each vertex, in plan (only x, y are read)."""
    return np.r_[0, np.cumsum(np.hypot(*np.diff(np.asarray(xy)[:, :2], axis=0).T))]


def resample(xy, step: float, s: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The line in plan every step m from its first vertex up to its last (the end included when the length is a
    whole number of steps; the last part shorter than a step is left out): (distance along it, (x, y) there). s: its
    arc_length, when the caller has it."""
    xy = np.asarray(xy, dtype=float)
    if s is None:
        s = arc_length(xy)
    t = np.arange(0.0, s[-1] + 1e-9, step)
    return t, np.column_stack([np.interp(t, s, xy[:, 0]), np.interp(t, s, xy[:, 1])])


def left_normals(xy, y_south: bool = False) -> np.ndarray:
    """Unit normals to the left of travel along a line in plan, per vertex: x east, y north; y_south: in the stage
    frame (x east, y south: the Stage IR's)."""
    d = np.gradient(np.asarray(xy, dtype=float)[:, :2], axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    return np.column_stack([d[:, 1], -d[:, 0]] if y_south else [-d[:, 1], d[:, 0]])


def _dedupe(xy: np.ndarray) -> np.ndarray:
    return xy[np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > MIN_SEG]]


def drop_reversals(xy: np.ndarray) -> tuple[np.ndarray, list[int]]:
    """The line without the vertices where it turns back on itself (see the module), and their indices in xy."""
    xy = np.asarray(xy, dtype=float)
    idx = np.arange(len(xy))
    dropped: list[int] = []
    while len(xy) >= 3:  # one vertex at a time: dropping one changes its neighbours' turns (a few per stage at most)
        keep = np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > MIN_SEG]
        xy, idx = xy[keep], idx[keep]
        if len(xy) < 3:
            break
        d = np.diff(xy, axis=0)
        seg = np.hypot(*d.T)
        h = np.arctan2(d[:, 1], d[:, 0])
        turn = np.degrees(np.abs((np.diff(h) + np.pi) % (2 * np.pi) - np.pi))
        bad = np.flatnonzero((turn >= REVERSAL) & (seg[:-1] < SPIKE_M) & (seg[1:] < SPIKE_M))
        if not len(bad):
            break
        i = int(bad[0]) + 1  # the vertex at the tip
        dropped.append(int(idx[i]))
        xy, idx = np.delete(xy, i, axis=0), np.delete(idx, i)
    return xy, dropped


def anchor_straights(xy: np.ndarray, e: float = ANCHOR) -> tuple[np.ndarray, np.ndarray]:
    """xy with a point added e m from each end of every segment longer than 2.5 e (the curve keeps it straight), and
    per segment of the result the segment of xy it lies on."""
    d = np.diff(xy, axis=0)
    length = np.hypot(*d.T)
    long = length > 2.5 * e
    u = d / np.maximum(length, 1e-12)[:, None]
    n_seg = len(d)
    # per segment of xy: its start, then (when long) the two anchors; then the last vertex
    rows = [xy[:-1], xy[:-1] + u * e, xy[1:] - u * e]
    pts = np.stack(rows, axis=1)  # (segments, 3, 2)
    take = np.column_stack([np.ones(n_seg, bool), long, long])
    out = np.vstack([pts[take], xy[-1:]])
    owner = np.repeat(np.arange(n_seg), take.sum(axis=1))  # the segment of xy each new segment starts on
    return out, owner


def _catmull_rom(xy: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Centripetal Catmull-Rom curve through xy (deduplicated), a point every ~step m after the first, and per point
    the segment of xy it lies along (-1: the first point)."""
    p = xy
    P = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])  # the ends continue the first and last segments
    knot = np.sqrt(np.hypot(*np.diff(P, axis=0).T)) + 1e-9  # centripetal: the square root of the chord lengths
    t1, t2, t3 = knot[:-2], knot[:-2] + knot[1:-1], knot[:-2] + knot[1:-1] + knot[2:]
    n = np.maximum(1, np.ceil(np.hypot(*np.diff(p, axis=0).T) / step).astype(int))  # points per segment
    seg = np.repeat(np.arange(len(n)), n)
    frac = (np.arange(len(seg)) - np.repeat(np.cumsum(n) - n, n) + 1) / n[seg]
    p0, p1, p2, p3 = P[seg], P[seg + 1], P[seg + 2], P[seg + 3]
    t1, t2, t3 = t1[seg, None], t2[seg, None], t3[seg, None]
    t = t1 + (t2 - t1) * frac[:, None]

    def lerp(a, b, ta, tb):
        return ((tb - t) * a + (t - ta) * b) / (tb - ta)

    a1, a2, a3 = lerp(p0, p1, 0.0, t1), lerp(p1, p2, t1, t2), lerp(p2, p3, t2, t3)
    b1, b2 = lerp(a1, a2, 0.0, t2), lerp(a2, a3, t1, t3)
    return np.vstack([p[:1], lerp(b1, b2, t1, t2)]), np.r_[-1, seg]


def catmull_rom(xy: np.ndarray, step: float = STEP) -> np.ndarray:
    """Centripetal Catmull-Rom curve through every point of xy (n, 2), a point every ~step m; the ends continue the
    first and last segments."""
    p = _dedupe(np.asarray(xy, dtype=float))
    return p if len(p) < 3 else _catmull_rom(p, step)[0]


def _off_segments(q: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """m from each point q to the segment a-b on its row."""
    ab = b - a
    t = np.clip(((q - a) * ab).sum(axis=1) / np.maximum((ab**2).sum(axis=1), 1e-12), 0, 1)
    return np.hypot(*(q - a - t[:, None] * ab).T)


def smooth_line(xy: np.ndarray, step: float = STEP) -> tuple[np.ndarray, dict]:
    """The line for the build: the drawn line without its reversals, as a smooth curve through its vertices. Returns
    (curve, stats: the vertices dropped and how far the curve leaves the drawn line, each point from the segment
    between the two vertices it runs between)."""
    clean, dropped = drop_reversals(np.asarray(xy, dtype=float)[:, :2])
    curve, off = clean, np.zeros(1)
    if len(clean) >= 2:
        anchored, owner = anchor_straights(clean)
        if len(anchored) >= 3:
            curve, seg = _catmull_rom(anchored, step)
            own = owner[np.maximum(seg, 0)]
            off = _off_segments(curve, clean[own], clean[own + 1])
    return curve, {
        "reversals_dropped": dropped,
        "curve_off_line_m": {"p95": round(float(np.percentile(off, 95)), 2), "max": round(float(off.max()), 2)},
    }
