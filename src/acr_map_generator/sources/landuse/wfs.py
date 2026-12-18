"""What the land use providers read from a WFS (GeoServer) have in common: a country's module names the service, its
layers, the class of each sort of land (Layer), its licence and area (SourceInfo), and registers the result.

    class Somewhere(WfsLandUse):
        info = SourceInfo(id="xx_map", kind="landuse", ...)
        url, crs = "https://.../wfs", "EPSG:..."
        layers = (Layer("workspace:land", id="gid", kind="sort", classes={"Meadow": "meadow", "Lake": ""}), ...)

Every layer is asked for the square (process/landuse.py), WORKERS at once, page by page; a request the server says it
failed is asked a second time.
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event

import requests
from pyproj import Transformer

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo

PAGE = 5000  # objects per answer, GeoServer's usual cap
WORKERS = 3  # layers asked for at once


@dataclass(frozen=True)
class Layer:
    typename: str  # as the service calls it, with its workspace
    # the property that names an object, the same from one request to the next; "", or not there: the answer's own id
    id: str
    kind: str  # the property that says which sort of land it is ("" for a layer of one sort)
    # sort of land -> the class (core/land_cover.py); "": known, not drawn; CLEAR: no class, nor what it lies on. A sort
    # not listed is warned of
    classes: Mapping[str, str]
    # where outlines of two layers overlap, the one of the higher level lies on top (process/ground_classes.py)
    level: int = 0
    levels: Mapping[str, int] | None = None  # sorts of land on a level of their own

    @property
    def name(self) -> str:
        return self.typename.rpartition(":")[2]


class WfsLandUse:
    info: SourceInfo
    url: str
    crs: str  # the data's own: what is asked for, and the box it is asked by (easting first)
    layers: tuple[Layer, ...]
    # s (to connect, to answer) of each try: where the server did not answer in time it is asked again with the next
    timeouts: tuple[tuple[float, float], ...] = ((10, 90),)

    @property
    def params(self) -> dict:
        return {"layers": sorted(x.name for x in self.layers)}  # what is fetched: another list fetches again

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("fetched along the route only: process/landuse.py")

    def features(self, bbox: tuple[float, float, float, float], crs: str) -> list[dict]:
        out = [f for got in self._each(self._layer, self._box(bbox, crs)) for f in got]
        if crs != self.crs:
            from rasterio.warp import transform_geom

            for f in out:
                f["geometry"] = transform_geom(self.crs, crs, f["geometry"])
        return out

    def classify(self, feature: dict) -> str | None:
        layer = self._by_name(feature["layer"])
        return layer.classes.get(feature["type"]) if layer else None

    def level(self, feature: dict) -> int:
        layer = self._by_name(feature["layer"])
        return (layer.levels or {}).get(feature["type"], layer.level) if layer else 0

    def answers(self, bbox: tuple[float, float, float, float], crs: str, timeout: float = 30.0) -> bool:
        """Every layer is asked, for one object: a layer renamed, or failing alone, fails the whole Fetch."""
        try:
            self._each(self._probe, self._box(bbox, crs), (timeout,) * len(self.timeouts))
        except (requests.RequestException, ValueError, KeyError):
            return False
        return True

    def _by_name(self, name: str) -> Layer | None:
        return next((x for x in self.layers if x.name == name), None)

    def _box(self, bbox: tuple[float, float, float, float], crs: str) -> tuple[float, float, float, float]:
        """A bbox in `crs` as one around it in the data's."""
        if crs == self.crs:
            return bbox
        minx, miny, maxx, maxy = bbox
        t = Transformer.from_crs(crs, self.crs, always_xy=True)
        xs, ys = t.transform([minx, minx, maxx, maxx], [miny, maxy, miny, maxy])
        return min(xs), min(ys), max(xs), max(ys)

    def _each(self, ask, *args) -> list:
        """ask(layer, *args) of every layer, WORKERS at once. The first that fails ends it, its layer noted: the layers not
        asked for yet are left, as each could wait as long again."""
        failed = Event()

        def one(layer: Layer):
            if failed.is_set():
                return None
            try:
                return ask(layer, *args)
            except Exception as e:
                failed.set()
                e.add_note(f"layer {layer.name}")
                raise

        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(one, sorted(self.layers, key=lambda x: x.name)))

    def _query(self, layer: Layer, box: tuple[float, float, float, float], count: int) -> dict:
        return {
            "REQUEST": "GetFeature",
            "TYPENAMES": layer.typename,
            "OUTPUTFORMAT": "application/json",
            "SRSNAME": self.crs,
            "BBOX": ",".join(f"{v:.1f}" for v in box) + f",{self.crs}",
            "COUNT": count,
        }

    def _layer(self, layer: Layer, box: tuple[float, float, float, float]) -> list[dict]:
        out: list[dict] = []
        while True:
            page = self._get({**self._query(layer, box, PAGE), "STARTINDEX": len(out)}, self.timeouts)
            got = page["features"]
            out += got
            if not got or len(out) >= int(page.get("numberMatched") or 0):
                break
        return [
            {
                "id": f"{layer.name}.{f['properties'][layer.id]}" if f["properties"].get(layer.id) else f["id"],
                "layer": layer.name,
                "type": str(f["properties"].get(layer.kind) or ""),
                "geometry": f["geometry"],
            }
            for f in out
            if f.get("geometry")
        ]

    def _probe(self, layer: Layer, box: tuple[float, float, float, float], timeouts: tuple) -> None:
        self._get(self._query(layer, box, 1), timeouts)["features"]  # none there is an answer too

    def _get(self, params: dict, timeouts: tuple) -> dict:
        """The service's answer, asked for a second time where it says it failed."""
        for last in (False, True):
            r = self._ask(params, timeouts)
            if r.status_code < 500 or last:
                break
        r.raise_for_status()
        return r.json()  # an error told with 200 is XML: a ValueError

    def _ask(self, params: dict, timeouts: tuple) -> requests.Response:
        for n, timeout in enumerate(timeouts, 1):
            try:
                return requests.get(
                    self.url,
                    params={"SERVICE": "WFS", "VERSION": "2.0.0", **params},
                    headers={"User-Agent": USER_AGENT},
                    timeout=timeout,
                )
            except requests.Timeout:
                if n == len(timeouts):
                    raise
        raise ValueError("no timeouts")
