"""The borders of the countries and states that have a national provider (core/borders.geojson), for the checks that
pick one: which provider serves a point or a stage (SourceInfo.contains / covers), a new stage's country, and the
app's map (which country's background is listed, what B shows, whose attribution is on).

From Natural Earth's 1:10m admin-0 countries and admin-1 states (public domain), made by scripts/make_borders.py:
coasts reach about 2 km out to sea (a coastal road stays inside), land borders are as Natural Earth draws them
(within about 1 km). A key is an ISO 3166-1 alpha-2 country ("ES") or an ISO 3166-2 state ("CA-QC").
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

FILE = Path(__file__).with_name("borders.geojson")

Polygon = list[np.ndarray]  # rings (n x 2, lon/lat), the first the outer one


@lru_cache(maxsize=1)
def _load() -> dict[str, tuple[tuple[float, float, float, float], list[tuple[tuple, Polygon]]]]:
    """key -> (bounds, [(polygon bounds, rings)])."""
    out = {}
    if not FILE.is_file():  # only while scripts/make_borders.py makes it
        return out
    for f in json.loads(FILE.read_text(encoding="utf-8"))["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        parts = []
        for p in polys:
            rings = [np.asarray(r, dtype=float) for r in p]
            o = rings[0]
            parts.append(((o[:, 0].min(), o[:, 1].min(), o[:, 0].max(), o[:, 1].max()), rings))
        b = np.array([pb for pb, _ in parts])
        out[f["properties"]["key"]] = ((b[:, 0].min(), b[:, 1].min(), b[:, 2].max(), b[:, 3].max()), parts)
    return out


def keys() -> list[str]:
    return sorted(_load())


def has(key: str) -> bool:
    return key in _load()


def bounds(key: str) -> tuple[float, float, float, float]:
    """WGS84 (west, south, east, north) of a border."""
    return tuple(float(v) for v in _load()[key][0])


def _in_ring(r: np.ndarray, x: float, y: float) -> bool:
    x0, y0 = r[:, 0], r[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    cross = (y0 > y) != (y1 > y)
    xi = x0 + (y - y0) * (x1 - x0) / np.where(cross, y1 - y0, 1.0)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def contains(key: str, lon: float, lat: float) -> bool:
    """Whether the point is inside the border. True for a key with no border here: the caller's envelope decides."""
    data = _load().get(key)
    if data is None:
        return True
    (w, s, e, n), parts = data
    if not (w <= lon <= e and s <= lat <= n):
        return False
    for (pw, ps, pe, pn), rings in parts:
        if pw <= lon <= pe and ps <= lat <= pn and sum(_in_ring(r, lon, lat) for r in rings) % 2:
            return True
    return False


def geometry(key: str) -> dict:
    """The border as a GeoJSON MultiPolygon (for the app's map)."""
    return {
        "type": "MultiPolygon",
        "coordinates": [[r.tolist() for r in rings] for _, rings in _load()[key][1]],
    }
