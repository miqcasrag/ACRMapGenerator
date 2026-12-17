"""OSM road centrelines via the Overpass API, stored as GeoJSON in the working CRS.

Licence: ODbL (attribution: © OpenStreetMap contributors).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests
from pyproj import Transformer

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

# Public Overpass servers, tried in order: the next one when a server cannot be reached or stays busy.
# ACRMG_OVERPASS_URL (comma-separated) replaces the list, e.g. with your own server.
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",  # the main instance (FOSSGIS)
    "https://overpass.openstreetmap.fr/api/interpreter",  # OpenStreetMap France, whole planet
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 180

# Road classes that can plausibly host a rally stage. Paths and bridleways are included because rallies sometimes
# open one for the stage; the importer and the route step only use them where the drawn line / waypoints go.
HIGHWAYS = (
    "primary|secondary|tertiary|unclassified|residential|track|service|primary_link|secondary_link|tertiary_link"
    "|path|bridleway"
)
KEEP_TAGS = ("highway", "name", "ref", "surface", "tracktype", "lanes", "width", "oneway")


class Overpass:
    info = SourceInfo(
        id="overpass",
        kind="roads",
        title="OpenStreetMap roads (Overpass API)",
        coverage="Worldwide",
        licence="ODbL 1.0",
        attribution="© OpenStreetMap contributors (ODbL)",
        url="https://www.openstreetmap.org/copyright",
    )

    params = {"highways": HIGHWAYS}  # part of the roads step's fingerprint: changing it fetches again

    def covers(self, area: Area) -> bool:
        return True

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.geojson"
        query = f"""
[out:json][timeout:120];
way["highway"~"^({HIGHWAYS})$"]({area.south},{area.west},{area.north},{area.east});
out geom tags;
"""
        elements = _query(query)

        t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
        features = []
        for el in elements:
            geom = el.get("geometry")
            if not geom or len(geom) < 2:
                continue
            coords = [list(t.transform(p["lon"], p["lat"])) for p in geom]
            tags = el.get("tags", {})
            props = {"osm_id": el["id"], **{k: tags[k] for k in KEEP_TAGS if k in tags}}
            features.append(
                {
                    "type": "Feature",
                    "properties": props,
                    "geometry": {"type": "LineString", "coordinates": coords},
                }
            )

        fc = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": area.crs}},
            "features": features,
        }
        out.write_text(json.dumps(fc), encoding="utf-8")
        print(f"{len(features)} roads")
        return out


RETRY_STATUS = {429, 502, 503, 504}  # busy / rate-limited: the public servers are often at capacity
RETRY_WAIT_S = (15, 30)  # per server, before moving on to the next


UNTRIED_S = 10.0  # a server not asked yet on this machine is tried as if it answered in this time
FAILED_S = 1000.0  # a server that failed: tried last
_seconds: dict[str, float] | None = None  # how long each server took last time (this machine): fastest first


def _speed_file() -> Path:
    from ...core import paths

    return paths.cache_dir() / "overpass-servers.json"


def _speeds() -> dict[str, float]:
    global _seconds
    if _seconds is None:
        try:
            _seconds = json.loads(_speed_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _seconds = {}
    return _seconds


def _note(url: str, seconds: float) -> None:
    """How long a server took (FAILED_S: it failed), kept for the next queries and the next runs."""
    speeds = _speeds()
    speeds[url] = round(seconds, 1)
    try:
        _speed_file().parent.mkdir(parents=True, exist_ok=True)
        _speed_file().write_text(json.dumps(speeds, indent=1), encoding="utf-8")
    except OSError:
        pass


def _servers() -> list[str]:
    """The servers to try, the fastest here first: the public ones answer this machine at very different speeds
    (seen from Korea: overpass-api.de 30-50 s, overpass.openstreetmap.fr 2 s, for the same roads). A list given in
    ACRMG_OVERPASS_URL is kept in its order."""
    env = os.environ.get("ACRMG_OVERPASS_URL", "").strip()
    if env:
        return [u.strip() for u in env.split(",") if u.strip()]
    speeds = _speeds()
    return sorted(OVERPASS_URLS, key=lambda u: speeds.get(u, UNTRIED_S))  # stable: the list's order among equals


def _query(query: str) -> list[dict]:
    """Run an Overpass query: each server in turn, the fastest here first, waiting and retrying while one is busy."""
    errors = []
    for url in _servers():
        host = url.split("/")[2]
        t0 = time.monotonic()
        for wait in (*RETRY_WAIT_S, None):
            try:
                r = requests.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": USER_AGENT},
                    timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                )
            except requests.RequestException as e:
                errors.append(f"{host}: {type(e).__name__}")
                print(f"  Overpass {host} not reachable ({type(e).__name__}), trying the next server")
                _note(url, FAILED_S)
                break
            if r.status_code not in RETRY_STATUS:
                try:
                    r.raise_for_status()
                    elements = r.json()["elements"]
                except (requests.HTTPError, ValueError, KeyError) as e:  # e.g. an HTML error page with 200
                    errors.append(f"{host}: {type(e).__name__}")
                    print(
                        f"  Overpass {host} gave no data ({r.status_code} {type(e).__name__}), trying the next server"
                    )
                    _note(url, FAILED_S)
                    break
                _note(url, time.monotonic() - t0)
                return elements
            if wait is None:
                errors.append(f"{host}: busy ({r.status_code})")
                print(f"  Overpass {host} still busy ({r.status_code}), trying the next server")
                _note(url, FAILED_S)
                break
            print(f"  Overpass {host} busy ({r.status_code}), retrying in {wait} s")
            time.sleep(wait)
    raise RuntimeError("no Overpass server answered: " + "; ".join(errors))


register(Overpass())
