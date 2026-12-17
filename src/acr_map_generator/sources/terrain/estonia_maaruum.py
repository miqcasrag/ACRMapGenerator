"""Maa- ja Ruumiamet (Estonian Land and Spatial Development Board) elevation, 1 m: the terrain (DTM) of Estonia.

The board publishes its models per map sheet, as files on its geoportal (no account, no key):
- the terrain model (DTM, 1 m) per 1:10 000 sheet, 5 x 5 km, e.g. `54752_dtm_1m.tif` (float32, EPSG:3301, tiled,
  about 80 MB): only the window asked for is read, with ranged requests, and warped (core/warp.py);
- the normalised surface model (nDSM, 1 m: heights above the ground) per 1:2 000 sheet, 1 x 1 km, e.g.
  `618641_ndsm_1m.tif`: the canopy, sources/canopy/estonia_maaruum.py.

The sheet a point is on is worked out from its L-EST97 (EPSG:3301) coordinates (sheet_10k, sheet_2k). The files
come by the geoportal's download links, not an API: if the board changes them, this breaks (the error names the
URL). Page: https://geoportaal.maaruum.ee/eng/spatial-data/elevation-data-p308.html

Licence: the board's open data licence (1 January 2025): commercial use and redistribution allowed, with the source
and the date the data was obtained named, and a link to the licence.
"""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from pyproj import Transformer

from ...core import borders, warp
from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

CRS = "EPSG:3301"  # L-EST97, the sheets' CRS
DOWNLOAD = (
    "https://geoportaal.maaruum.ee/index.php?lang_id=1&plugin_act=otsing&kaardiruut={sheet}&andmetyyp={kind}"
    "&dl=1&f={file}&page_id=614"
)
# GDAL opens only the extensions it is told (core/warp.HTTP_ENV), from the URL's path: here "index.php"
GDAL_ENV = {"CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.php"}
LICENCE = "Estonian Land and Spatial Development Board open data licence"
LICENCE_URL = "https://geoportaal.maaruum.ee/opendata-licence"
ATTRIBUTION = f"Elevation data {{date}}, Republic of Estonia Land and Spatial Development Board ({LICENCE_URL})"
PAGE = "https://geoportaal.maaruum.ee/eng/spatial-data/elevation-data-p308.html"
ENVELOPE = borders.bounds("EE")


def sheet_10k(x: float, y: float) -> str:
    """The 1:10 000 sheet (5 x 5 km) with the L-EST97 point (x east, y north, m) on it, e.g. "54752".

    1:200 000 sheet (100 km: a digit for the north, one for the east), its 1:20 000 sheet (10 km: row, column from
    the south-west) and the quarter (1 south-west, 2 south-east, 3 north-west, 4 north-east)."""
    q = 1 + (x % 10_000 >= 5_000) + 2 * (y % 10_000 >= 5_000)
    return f"{int(y // 100_000) - 59}{int(x // 100_000) - 2}{int(y // 10_000) % 10}{int(x // 10_000) % 10}{q}"


def sheet_2k(x: float, y: float) -> str:
    """The 1:2 000 sheet (1 x 1 km) with the point on it: the kilometres north (last three digits) and east, e.g.
    "618641" for E 641-642 km, N 6618-6619 km."""
    return f"{int(y // 1000) % 1000:03d}{int(x // 1000):03d}"


def sheets_over(bbox: tuple[float, float, float, float], size: float, name) -> list[str]:
    """The sheets of `size` m (named by `name(x, y)`) over an L-EST97 bbox."""
    minx, miny, maxx, maxy = bbox
    xs = range(math.floor(minx / size), math.floor(maxx / size) + 1)
    ys = range(math.floor(miny / size), math.floor(maxy / size) + 1)
    return [name((i + 0.5) * size, (j + 0.5) * size) for j in ys for i in xs]


def to_lest(bbox: tuple[float, float, float, float], crs: str) -> tuple[float, float, float, float]:
    """A bbox in `crs` as an L-EST97 bbox around it."""
    if crs == CRS:
        return bbox
    t = Transformer.from_crs(crs, CRS, always_xy=True)
    minx, miny, maxx, maxy = bbox
    xs, ys = t.transform([minx, minx, maxx, maxx], [miny, maxy, miny, maxy])
    return min(xs), min(ys), max(xs), max(ys)


class Sheets:
    """The board's files of one kind: their URLs, and which sheets have one (none over the sea, beyond the border)."""

    def __init__(self, kind: str, file: str, size: float, name) -> None:
        self.kind, self.file, self.size, self.name = kind, file, size, name
        self._exists: dict[str, bool] = {}

    def url(self, sheet: str) -> str:
        return DOWNLOAD.format(sheet=sheet, kind=self.kind, file=self.file.format(sheet=sheet))

    def _check(self, sheet: str) -> bool:
        """A GeoTIFF is there (the site answers a missing file with a page of HTML)."""
        r = requests.get(self.url(sheet), headers={"User-Agent": USER_AGENT, "Range": "bytes=0-3"}, timeout=60)
        r.raise_for_status()
        return r.content[:4] in (b"II*\x00", b"MM\x00*")

    def urls(self, bbox: tuple[float, float, float, float], crs: str) -> list[str]:
        """The files over a bbox in `crs`."""
        names = sheets_over(to_lest(bbox, crs), self.size, self.name)
        todo = [s for s in names if s not in self._exists]
        if todo:
            with ThreadPoolExecutor(6) as ex:
                self._exists.update(zip(todo, ex.map(self._check, todo)))
        return [self.url(s) for s in names if self._exists[s]]

    def grid(self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, what: str) -> Path:
        urls = self.urls(bbox, crs)
        if not urls:
            raise RuntimeError(f"no Estonian {what} sheet over {bbox} ({crs}): outside Estonia, or the sea?")
        return warp.write_grid(urls, bbox, res, crs, out, env=GDAL_ENV)


DTM = Sheets("dem_1m_geotiff", "{sheet}_dtm_1m.tif", 5_000, sheet_10k)


class EstoniaDtm:
    info = SourceInfo(
        id="ee_maaruum_dtm",
        kind="terrain",
        title="Maa- ja Ruumiamet DTM (Estonia, 1 m)",
        res=1.0,
        coverage="Estonia",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="EE",
        envelope=ENVELOPE,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.tif"
        return self.fetch_bbox(area.projected_bbox(), area.resolution, out, area.crs, quiet=False)

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        if not quiet:
            print(f"Estonian DTM at {res} m in {crs}")
        return DTM.grid(bbox, res, out, crs, "DTM")


register(EstoniaDtm())
