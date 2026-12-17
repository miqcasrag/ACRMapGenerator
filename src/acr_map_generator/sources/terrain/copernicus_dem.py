"""Copernicus DEM GLO-30 (30 m), anywhere on land: the terrain where no national provider serves.

1° x 1° Cloud Optimized GeoTIFFs in the public AWS bucket `copernicus-dem-30m` (no account), heights above the
EGM2008 geoid. Only the window asked for is read, warped onto the stage's grid (core/warp.py).

It is a surface model: in a forest it gives the height of the tree tops, not of the ground, so a road under trees
comes out too high. A fallback for any country to build in, coarsely, until it has a provider of its own.

Licence: Copernicus WorldDEM-30 licence, free: reproduction, distribution, communication to the public, adaptation
and combination with other data; the notice below with anything made from it, the Copernicus disclaimer ("The
organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of
the Copernicus WorldDEM-30") with any distribution, and no suggestion of endorsement.
"""

from __future__ import annotations

import math
from pathlib import Path

import requests
from pyproj import Transformer

from ...core import warp
from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

BUCKET = "https://copernicus-dem-30m.s3.amazonaws.com"
DISCLAIMER = (
    "The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for "
    "any use of the Copernicus WorldDEM-30"
)


def tile_name(lat: int, lon: int) -> str:
    """The 1° tile whose south-west corner is (lat, lon), e.g. Copernicus_DSM_COG_10_N52_00_W004_00_DEM."""
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def tiles_over(west: float, south: float, east: float, north: float) -> list[str]:
    """The tiles' names over a WGS84 bbox."""
    return [
        tile_name(lat, lon)
        for lat in range(math.floor(south), math.floor(north) + 1)
        for lon in range(math.floor(west), math.floor(east) + 1)
    ]


class CopernicusDem:
    info = SourceInfo(
        id="copernicus_dem30",
        kind="terrain",
        title="Copernicus DEM GLO-30 (30 m, surface model)",
        res=30.0,
        coverage="worldwide (land)",
        licence="Copernicus WorldDEM-30 licence (free; reproduction, distribution and adaptation allowed)",
        attribution=(
            "produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH "
            "2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved"
        ),
        url="https://registry.opendata.aws/copernicus-dem/",
    )

    def __init__(self) -> None:
        self._exists: dict[str, bool] = {}  # tile name -> in the bucket (none over the sea)

    def covers(self, area: Area) -> bool:
        return True

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        return self.fetch_bbox(area.projected_bbox(), area.resolution, out, area.crs, quiet=False)

    def _url(self, name: str) -> str | None:
        """The tile's URL, or None where there is none (the sea)."""
        if name not in self._exists:
            r = requests.head(f"{BUCKET}/{name}/{name}.tif", headers={"User-Agent": USER_AGENT}, timeout=30)
            self._exists[name] = r.ok
        return f"{BUCKET}/{name}/{name}.tif" if self._exists[name] else None

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        minx, miny, maxx, maxy = bbox
        lons, lats = zip(*(inv.transform(x, y) for x in (minx, maxx) for y in (miny, maxy)))
        names = tiles_over(min(lons), min(lats), max(lons), max(lats))
        urls = [u for u in (self._url(n) for n in names) if u]
        if not urls:
            raise RuntimeError(f"no Copernicus DEM tile over {bbox} ({crs}): the sea?")
        if not quiet:
            print(f"Copernicus DEM: {len(urls)} tile(s), warped to {res} m in {crs}")
        return warp.write_grid(urls, bbox, res, crs, out)


register(CopernicusDem())
