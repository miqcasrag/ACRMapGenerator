"""Finding a place for the map: a position typed in ("58.03, 26.48"), else a name looked up in OpenStreetMap's
Nominatim (https://nominatim.org).

Nominatim's usage policy (https://operations.osmfoundation.org/policies/nominatim/): at most one request a second,
an identifying User-Agent, no search while typing (the app asks on Enter only), results cached. Its data is OSM's
(ODbL): the map credits OpenStreetMap already.
"""

from __future__ import annotations

import re
import threading
import time

import requests

from ..core.registry import USER_AGENT

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
AGENT = f"{USER_AGENT} (+https://github.com/icq4ever/ACRMapGenerator)"
MIN_INTERVAL_S = 1.0  # the policy's limit
LIMIT = 8

_lock = threading.Lock()
_last = 0.0
_cache: dict[str, list[dict]] = {}
_names: dict[tuple[float, float], str] = {}
# the settlement a point is in, smallest first (Nominatim's address parts)
SETTLEMENT = ("hamlet", "village", "town", "city", "municipality", "suburb")

_NUM = r"[-+]?\d+(?:\.\d+)?"
_PAIR = re.compile(rf"^\s*({_NUM})\s*[,;\s]\s*({_NUM})\s*$")


def position(text: str) -> dict | None:
    """A position typed in: "lat, lon" (as Google Maps copies it), or "lon, lat" when the first cannot be a
    latitude. None when the text is not two numbers."""
    m = _PAIR.match(text.replace("°", " "))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if abs(a) <= 90 and abs(b) <= 180:
        lat, lon = a, b
    elif abs(b) <= 90 and abs(a) <= 180:
        lat, lon = b, a
    else:
        return None
    return {"name": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon, "bbox": None, "kind": "position"}


def search(text: str) -> list[dict]:
    """Places for `text`: [{name, lat, lon, bbox: [south, west, north, east] or None, kind}], best first."""
    text = " ".join(text.split())
    if not text:
        return []
    pos = position(text)
    if pos:
        return [pos]
    key = text.casefold()
    if key in _cache:
        return _cache[key]
    out = []
    for p in _ask(SEARCH_URL, {"q": text, "format": "jsonv2", "limit": LIMIT}):
        bb = p.get("boundingbox")
        out.append(
            {
                "name": p.get("display_name") or text,
                "lat": float(p["lat"]),
                "lon": float(p["lon"]),
                "bbox": [float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3])] if bb and len(bb) == 4 else None,
                "kind": p.get("type") or p.get("category") or "",
            }
        )
    _cache[key] = out
    return out


def _ask(url: str, params: dict):
    """One Nominatim request, one at a time and a second apart (its usage policy): the answer's JSON."""
    global _last
    with _lock:
        wait = _last + MIN_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(url, params=params, headers={"User-Agent": AGENT}, timeout=20)
        finally:
            _last = time.monotonic()
    r.raise_for_status()
    return r.json()


def place_name(lat: float, lon: float) -> str:
    """The village or town a point is in (Nominatim reverse, its local name), "" where there is none."""
    key = (round(lat, 4), round(lon, 4))  # about 10 m
    if key not in _names:
        a = _ask(REVERSE_URL, {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 14, "addressdetails": 1})
        addr = a.get("address") or {} if isinstance(a, dict) else {}
        _names[key] = next((addr[k] for k in SETTLEMENT if addr.get(k)), "")
    return _names[key]


def stage_names(line: list) -> list[str]:
    """Names for a stage from its line ([lon, lat], start first), as rally stages are named: the places at its start
    and finish, "Start – Finish", then each of them alone."""
    if len(line) < 2:
        return []
    a = place_name(line[0][1], line[0][0])
    b = place_name(line[-1][1], line[-1][0])
    out = [f"{a} – {b}"] if a and b and a != b else []
    out += [n for n in dict.fromkeys((a, b)) if n]
    return out
