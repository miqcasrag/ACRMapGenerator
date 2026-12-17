"""The stage's line in the working CRS, for the build: the route step (the road's centre line, as drawn and refined in
the app) and the reach step (the line the data is fetched around: core/stage.fetch_line).

RoadGraph chains OSM road ways between points (drawing a line in the app, importing a route file): ways whose `ref` is
in `roads` are preferred, other ways (e.g. untagged roundabouts) cost OFF_ROUTE_PENALTY times their length.
"""

from __future__ import annotations

import heapq
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from pyproj import Transformer

from ..core import manifest
from ..core.curve import arc_length
from ..core.stage import Stage

OFF_ROUTE_PENALTY = 8.0
SNAP_WARN_M = 50.0  # warn if a waypoint is further than this from the preferred roads
EXACT_SNAP_M = 0.5  # a waypoint this close to any road node is that node (e.g. written by import-route)

Node = tuple[float, float]


def _norm_ref(ref: str) -> set[str]:
    return {r.replace(" ", "").upper() for r in ref.split(";") if r.strip()}


def _key(x: float, y: float) -> Node:
    return (round(x, 3), round(y, 3))


def _build_graph(features: list[dict], roads: set[str]):
    adj: dict[Node, list[tuple[Node, float, float]]] = defaultdict(list)  # node -> (nbr, cost, length)
    preferred: set[Node] = set()
    edge_surface: dict[tuple[Node, Node], str] = {}  # OSM surface tag per edge (for suggestions only)
    for f in features:
        on_route = bool(_norm_ref(f["properties"].get("ref", "")) & roads)
        pen = 1.0 if on_route else OFF_ROUTE_PENALTY
        pts = [_key(*c[:2]) for c in f["geometry"]["coordinates"]]
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            d = float(np.hypot(b[0] - a[0], b[1] - a[1]))
            # Stages run on closed roads, so oneway tags are ignored.
            adj[a].append((b, d * pen, d))
            adj[b].append((a, d * pen, d))
            tag = f["properties"].get("surface") or "untagged"
            edge_surface[(a, b)] = edge_surface[(b, a)] = tag
        if on_route:
            preferred.update(pts)
    return adj, preferred, edge_surface


def _dijkstra(adj, src: Node, dst: Node) -> list[Node]:
    dist = {src: 0.0}
    prev: dict[Node, Node] = {}
    pq = [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist[u]:
            continue
        for v, c, _ in adj[u]:
            nd = d + c
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if dst not in dist:
        raise RuntimeError("waypoints are not connected in the road graph")
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    return path[::-1]


class RoadGraph:
    """The road graph the route step searches, for a set of preferred road refs."""

    def __init__(self, features: list[dict], roads: list[str]):
        refs = set().union(*(_norm_ref(r) for r in roads)) if roads else set()
        self.adj, self.preferred, self.edge_surface = _build_graph(features, refs)
        self.nodes = np.array(sorted(self.adj.keys()))
        self.candidates = np.array(sorted(self.preferred)) if self.preferred else self.nodes

    def snap(self, x: float, y: float) -> tuple[Node, float]:
        """Graph node for a waypoint and its distance: the node itself if the waypoint is one, otherwise
        the nearest node on a preferred road (any road when there are none)."""
        d = np.hypot(self.nodes[:, 0] - x, self.nodes[:, 1] - y)
        i = int(d.argmin())
        if d[i] <= EXACT_SNAP_M:
            return (float(self.nodes[i, 0]), float(self.nodes[i, 1])), float(d[i])
        d = np.hypot(self.candidates[:, 0] - x, self.candidates[:, 1] - y)
        i = int(d.argmin())
        return (float(self.candidates[i, 0]), float(self.candidates[i, 1])), float(d[i])

    def place(self, x: float, y: float) -> Node:
        """A "line" waypoint: the road node it is on (within EXACT_SNAP_M), else the point itself."""
        d = np.hypot(self.nodes[:, 0] - x, self.nodes[:, 1] - y)
        i = int(d.argmin())
        if d[i] <= EXACT_SNAP_M:
            return (float(self.nodes[i, 0]), float(self.nodes[i, 1]))
        return _key(x, y)

    def route(self, nodes: list[Node], links: list[str] | None = None) -> list[Node]:
        """Path through the waypoints in order: cheapest along the roads, or a straight line to a "line" one."""
        links = links or ["road"] * len(nodes)
        path: list[Node] = [nodes[0]]
        for a, b, link in zip(nodes, nodes[1:], links[1:]):
            if link == "line":
                path.append(b)
            elif a not in self.adj or b not in self.adj:
                raise RuntimeError('a road waypoint must follow a waypoint on a road (use link = "line")')
            else:
                path += _dijkstra(self.adj, a, b)[1:]
        return path


def _write_line(stage: Stage, kind: str, name: str, role: str, xy: np.ndarray, stats: dict, digits=3) -> Path:
    area = stage.area
    out = area.kind_dir(kind) / name
    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": area.crs}},
        "features": [
            {
                "type": "Feature",
                "properties": {"role": role, **stats},
                "geometry": {
                    "type": "LineString",
                    "coordinates": (xy if digits is None else np.round(xy, digits)).tolist(),
                },
            }
        ],
    }
    out.write_text(json.dumps(fc), encoding="utf-8")
    # the line was drawn along OSM roads (snapped to them): OSM-derived, used internally only
    manifest.record_derived(area, kind, out, inputs=[], osm_derived=True, stats=stats)
    return out


def build_route(stage: Stage) -> Path:
    """The stage's line (its route file) in the working CRS: the road's centre line for the steps after."""
    from ..core.curve import smooth_line

    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    drawn = np.array([t.transform(lon, lat) for lon, lat in stage.line])
    xy, curve = smooth_line(drawn)  # a smooth curve through the drawn vertices (core/curve.py)
    length = float(np.hypot(*np.diff(xy, axis=0).T).sum())
    stats = {"length_m": round(length, 1), "points": len(drawn), **curve}
    if curve["reversals_dropped"]:
        print(f"  dropped {len(curve['reversals_dropped'])} vertices where the line turns back on itself")
    # the published length is start -> finish: measure that stretch when [timing] has both
    timed, what = length, "route"
    tm = stage.config.timing
    if tm.start and tm.finish:
        from ..core.placement import place_points

        s_xy = arc_length(xy)
        a, b = place_points(stage, [(tm.start.lon, tm.start.lat), (tm.finish.lon, tm.finish.lat)], xy, s_xy, "timing")
        timed, what = b - a, "start to finish"
        stats["timed_length_m"] = round(timed, 1)
    if stage.length_km:
        ref = stage.length_km * 1000
        stats["reference_length_m"] = ref
        stats["length_diff_pct"] = round((timed - ref) / ref * 100, 2)
        print(
            f"  length {length / 1000:.3f} km, {what} {timed / 1000:.3f} km"
            f" (reference {stage.length_km} km, {stats['length_diff_pct']:+.2f}%)"
        )
    else:
        print(f"  length {length / 1000:.3f} km" + (f", {what} {timed / 1000:.3f} km" if timed != length else ""))
    return _write_line(stage, "route", "guide.geojson", "line", xy, stats)


def build_reach(stage: Stage) -> Path:
    """The line the data is fetched around (core/stage.fetch_line), for the fetch steps; the stage's fetch area is
    its envelope plus the margin."""
    xy = np.array(stage.reach)
    # not rounded: read back (core/stage.fetch_line), it gives the same fetch area and fingerprints
    return _write_line(stage, "reach", "reach.geojson", "reach", xy, {"points": len(xy)}, digits=None)
