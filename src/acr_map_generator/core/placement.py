"""Stage-file points (timing, surface changes) placed on a road centreline, as metres along it.

Points are stored as WGS84 coordinates so they stay where they are when the route or the centreline changes. Each
build projects them onto the current centreline. A point further than MAX_OFF_M from it is an error.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from pyproj import Transformer

MAX_OFF_M = 30.0
MIN_RUN_UP_M = 80.0  # road before the start line (the game's start procedure stands the car there)
MIN_AFTER_STOP_M = 15.0  # road after the stop zone (the builder keeps actors 15 m before the road end)


class PlacementError(ValueError):
    pass


def project(xy: np.ndarray, cl_xy: np.ndarray, s_cl: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Nearest point on the polyline cl_xy for each of xy: (metres along it, distance to it)."""
    a, b = cl_xy[:-1], cl_xy[1:]
    ab = b - a
    den = np.maximum((ab**2).sum(axis=1), 1e-12)
    s_out, d_out = [], []
    for p in np.atleast_2d(xy):
        t = np.clip(((p - a) * ab).sum(axis=1) / den, 0.0, 1.0)
        q = a + ab * t[:, None]
        d = np.hypot(*(q - p).T)
        k = int(d.argmin())
        s_out.append(s_cl[k] + t[k] * (s_cl[k + 1] - s_cl[k]))
        d_out.append(d[k])
    return np.array(s_out), np.array(d_out)


def place_points(stage, lonlat: list[tuple[float, float]], cl_xy, s_cl, what: str = "point") -> list[float]:
    """Metres along the centreline of each (lon, lat), in the stage's working CRS."""
    if not lonlat:
        return []
    t = Transformer.from_crs("EPSG:4326", stage.area.crs, always_xy=True)
    xy = np.array([t.transform(lon, lat) for lon, lat in lonlat])
    s, d = project(xy, np.asarray(cl_xy, dtype=float)[:, :2], np.asarray(s_cl, dtype=float))
    far = [f"{what}[{i}] {d[i]:.0f} m" for i in range(len(d)) if d[i] > MAX_OFF_M]
    if far:
        raise PlacementError(f"{stage.name}: further than {MAX_OFF_M:.0f} m from the road: {', '.join(far)}")
    return [float(x) for x in s]


@dataclass
class TimingPlan:
    start: float | None  # metres along the centreline, None when the stage file has no such point
    splits: list[float]
    finish: float | None
    stop: float | None


def place_timing(stage, cl_xy, s_cl) -> TimingPlan:
    """The stage's [timing] points on the centreline, checked for order and room before and after."""
    tm = stage.config.timing
    names, pts = [], []
    for name, p in (
        ("start", tm.start),
        *((f"split {i + 1}", x) for i, x in enumerate(tm.splits)),
        ("finish", tm.finish),
        ("stop", tm.stop),
    ):
        if p is not None:
            names.append(name)
            pts.append((p.lon, p.lat))
    at = dict(zip(names, place_points(stage, pts, cl_xy, s_cl, what="timing")))
    order = [at[n] for n in names]
    if any(b <= a for a, b in zip(order, order[1:])):
        got = ", ".join(f"{n} {at[n]:.0f} m" for n in names)
        raise PlacementError(f"{stage.name}: timing points out of order along the route ({got})")
    end = float(np.asarray(s_cl)[-1])
    if "start" in at and at["start"] < MIN_RUN_UP_M:
        raise PlacementError(
            f"{stage.name}: only {at['start']:.0f} m of road before the start (need {MIN_RUN_UP_M:.0f}):"
            " move the start forward, or draw the line further back"
        )
    if "stop" in at and end - at["stop"] < MIN_AFTER_STOP_M:
        raise PlacementError(
            f"{stage.name}: only {end - at['stop']:.0f} m of road after the stop (need {MIN_AFTER_STOP_M:.0f}):"
            " move the stop back, or draw the line further on"
        )
    return TimingPlan(
        at.get("start"), [at[n] for n in names if n.startswith("split")], at.get("finish"), at.get("stop")
    )
