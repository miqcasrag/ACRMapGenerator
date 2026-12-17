"""The road's edges as drawn by hand: features with the role "edge" in the stage's route file
(<project>/<stage>/<stage>.route.geojson, core/route_store.py), saved with its line and placemarks (Save in Route).

Fetch measures the road's edges (process/centreline.py); in the app (Route, W) they are a guide to start from: once
the left or right edge is changed, it is drawn whole, a LineString (WGS84 lon / lat) along the stage with "side":
"left" or "right" (of the driving direction) and the "vertices" the app drew it through (the line is a smooth curve
through them, made in the app). Along it the edge is where it crosses each cross-section of the stage's line, within
FAR m of it; a side not drawn keeps the measured edge.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

SIDES = ("left", "right")
DENSE = 0.25  # m between the points of a line drawn where it is crossed
REACH = 0.6  # m: a cross-section takes the line's point within this of it (along the line)
FAR = 15.0  # m: no further from the line (not another part of the stage passing by)


def edge_of(props: dict, coords) -> dict | None:
    """An "edge" feature's properties and coordinates as {side, coords, vertices} (None: not one)."""
    side = props.get("side")
    if side not in SIDES or len(coords or []) < 2:
        return None
    e = {"side": side, "coords": [[float(c[0]), float(c[1])] for c in coords]}
    if len(props.get("vertices") or []) >= 2:
        e["vertices"] = [[float(c[0]), float(c[1])] for c in props["vertices"]]
    return e


def read_edges(stage_file: Path) -> list[dict]:
    """The edges drawn for the stage (its route file beside the stage file): [{"side", "coords", "vertices"}], lon /
    lat; none when there is no route file or no edge in it."""
    from .route_store import route_file

    path = route_file(Path(stage_file).parent)
    if not path.is_file():
        return []
    out = []
    for f in json.loads(path.read_text(encoding="utf-8")).get("features") or []:
        p, g = f.get("properties") or {}, f.get("geometry") or {}
        if p.get("role") == "edge" and g.get("type") == "LineString":
            e = edge_of(p, g.get("coordinates"))
            if e:
                out.append(e)
    return out


def _dense(p: np.ndarray) -> np.ndarray:
    seg = np.hypot(*np.diff(p, axis=0).T)
    s = np.r_[0, np.cumsum(seg)]
    t = np.arange(0, s[-1] + 1e-9, DENSE)
    return np.column_stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])])


def drawn_offsets(xy: np.ndarray, left: np.ndarray, stretch: np.ndarray, side: str) -> tuple[np.ndarray, np.ndarray]:
    """Where a stretch (projected points) crosses the cross-sections of the line xy (every few metres, `left` the
    unit normals to its left): (index of each cross-section it crosses, m from the line to it there)."""
    from scipy.spatial import cKDTree

    p = _dense(stretch)
    tan = np.column_stack([left[:, 1], -left[:, 0]])  # the driving direction
    sign = 1.0 if side == "left" else -1.0
    tree = cKDTree(p)
    out_i, out_w = [], []
    for i, close in enumerate(tree.query_ball_point(xy, r=FAR)):  # the stretch's points by each cross-section
        if not close:
            continue
        d = p[close] - xy[i]
        t, n = d @ tan[i], sign * (d @ left[i])
        ok = (np.abs(t) <= REACH) & (n > 0)
        if ok.any():
            # the nearest crossing: in a hairpin the cross-section also crosses the edge drawn along the other leg,
            # further out (taking the one closest to the cross-section made the width jump, 2 m -> 13 m -> 2 m)
            k = np.where(ok)[0][n[ok].argmin()]
            out_i.append(i)
            out_w.append(n[k])
    return np.array(out_i, dtype=int), np.array(out_w, dtype=float)
