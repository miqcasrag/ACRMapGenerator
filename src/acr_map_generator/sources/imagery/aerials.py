"""National aerial imagery served as web map tiles: one row of AERIALS per country or state.

Each row is a provider (kind "imagery") and the app's map background for its area: the map shows the tiles, Fetch
gathers them around the stage (EPSG:3857, at the zoom of the resolution asked for) and warps them into the stage's
CRS. A country is added with one row; what a person checks is the licence (docs/data-sources.md, "Aerial imagery":
commercial use allowed, no key or account, the attribution to give). The row's area is its border
(core/borders.py, from Natural Earth; run scripts/make_borders.py after adding a new country or state).
"""

from __future__ import annotations

import io
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import requests

from ...core import borders
from ...core.area import Area
from ...core.registry import HALF, USER_AGENT, MapLayer, SourceInfo, register

TILE = 256
MAX_TILES = 1024  # per picture; more, and the zoom goes one down
MAX_WMS_PX = 4096  # per GetMap side
WORKERS = 6  # tiles asked for at once


@dataclass(frozen=True)
class Aerial:
    id: str  # provider id, e.g. "es_pnoa"
    name: str  # the map's layers menu, e.g. "PNOA aerial (Spain)"
    title: str  # e.g. "IGN PNOA-MA (Spain, 25 cm)"
    country: str  # ISO 3166-1 alpha-2
    url: str  # tile URL template ({z}, {x}, {y}), or the WMS URL
    licence: str
    attribution: str  # at the map's corner
    res: float  # m per pixel of the imagery (the finest it is fetched at)
    max_zoom: int  # the last zoom the server has
    info_url: str  # where the licence is stated
    scheme: str = "xyz"  # see MapLayer.scheme
    layer: str = ""  # wms: the layer
    region: str = ""  # a state's border (ISO 3166-2), e.g. "CA-QC"; empty: the country's
    credit: str = ""  # in built stages, where it differs from `attribution` (e.g. "derived work" wording); "{date}"
    # becomes the day the imagery was fetched (core/manifest.py)


# Licences checked against the publishers' own terms (2026-12-06): docs/data-sources.md, "Aerial imagery".
AERIALS = (
    Aerial(
        "ch_swissimage", "swisstopo aerial (Switzerland)", "swisstopo SWISSIMAGE (Switzerland, 10 cm)", "CH",
        "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg",
        "swisstopo free geodata (OGD; commercial use allowed, fair use)", "© swisstopo", 0.1, 20,
        "https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices",
    ),
    Aerial(
        "at_basemap", "basemap.at aerial (Austria)", "basemap.at orthophoto (Austria, 30 cm)", "AT",
        "https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg",
        "CC BY 4.0 (OGD Austria)", "Datenquelle: basemap.at", 0.3, 19, "https://basemap.at/",
    ),
    Aerial(
        "es_pnoa", "PNOA aerial (Spain)", "IGN PNOA-MA (Spain, 25 cm)", "ES",
        "https://tms-pnoa-ma.idee.es/1.0.0/pnoa-ma/{z}/{x}/{y}.jpeg",
        "CC BY 4.0 (scne.es)", "PNOA-MA CC BY 4.0 scne.es", 0.25, 19,
        "https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf",
        scheme="tms", credit="Obra derivada de PNOA-MA CC BY 4.0 scne.es",
    ),
    Aerial(
        "cz_cuzk", "ČÚZK aerial (Czechia)", "ČÚZK orthophoto (Czechia, 25 cm)", "CZ",
        "https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO_WM/MapServer/tile/{z}/{y}/{x}",
        "ČÚZK open services (commercial use allowed); the orthophoto CC BY 4.0", "© ČÚZK – on-line", 0.2, 20,
        "https://www.cuzk.gov.cz/Predpisy/Podminky-poskytovani-prostor-dat-a-sitovych-sluzeb/"
        "Podminky-poskytovani-sitovych-sluzeb-CUZK.aspx",
    ),
    Aerial(
        "ee_maaamet", "Maa-amet aerial (Estonia)", "Estonian orthophoto (Estonia, 40 cm)", "EE",
        # the board's WMTS (layer "foto", matrix set GMC); its WMS (kaart.maaamet.ee/wms/fotokaart) stamps its name
        # over the picture
        "https://tiles.maaamet.ee/tm/wmts/1.0.0/foto/default/GMC/{z}/{y}/{x}.jpg",
        "Estonian Land and Spatial Development Board open data licence",
        "Orthophoto: Republic of Estonia Land and Spatial Development Board", 0.4, 18,
        "https://geoportaal.maaruum.ee/opendata-licence",
        credit="Orthophoto {date}, Republic of Estonia Land and Spatial Development Board "
        "(https://geoportaal.maaruum.ee/opendata-licence)",
    ),
    Aerial(
        "us_usgs", "USGS aerial (USA)", "USGS The National Map imagery (USA, NAIP)", "US",
        "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}",
        "U.S. public domain (USGS, USDA NAIP); not Alaska", "U.S. Geological Survey, The National Map", 2.0, 16,
        "https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
    ),
    Aerial(
        "jp_gsi", "GSI aerial (Japan)", "GSI seamless photo (Japan, 50 cm)", "JP",
        "https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg",
        "Public Data License 1.0 (commercial use allowed)", "出典：国土地理院 (GSI Tiles)", 0.5, 18,
        "https://www.gsi.go.jp/kikakuchousei/kikakuchousei40182.html",
        credit="出典：国土地理院 (GSI Tiles, seamless photo), processed by ACR Map Generator",
    ),
    Aerial(
        "ca_qc_mrnf", "MRNF aerial (Québec)", "Québec MRNF continuous imagery (Québec, 25 cm)", "CA",
        "https://servicesmatriciels.mern.gouv.qc.ca/erdas-iws/ogc/wmts/Imagerie_Continue/Imagerie_GQ/default/"
        "GoogleMapsCompatibleExt2:epsg:3857/{z}/{y}/{x}.jpg",
        "CC BY 4.0 (Données Québec; the tile service itself names none)", "© Gouvernement du Québec (MRNF)", 0.25,
        19, "https://www.donneesquebec.ca/recherche/dataset/imagerie-orthorectifiee-du-quebec",
        region="CA-QC",
    ),
)  # fmt: skip


def _lonlat_to_merc(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.radians(lon) * 6378137.0, np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * 6378137.0


class TileImagery:
    """A row of AERIALS as an imagery provider."""

    def __init__(self, row: Aerial):
        self.row = row
        border = row.region or row.country
        self.layer = MapLayer(
            row.name, row.url, row.attribution, max_native_zoom=row.max_zoom, sharpest=True, scheme=row.scheme,
            layer=row.layer,
        )  # fmt: skip
        self.info = SourceInfo(
            id=row.id,
            kind="imagery",
            title=row.title,
            coverage=border,
            licence=row.licence,
            attribution=row.credit or row.attribution,
            url=row.info_url,
            country=row.country,
            region=row.region,
            envelope=borders.bounds(border) if borders.has(border) else None,
            res=row.res,
            map_layers=(self.layer,),
        )

    def covers(self, area: Area) -> bool:
        return self.info.envelope is not None and self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("imagery is fetched per tile around the route: see process/imagery.py")

    def zoom(self, res: float, lat: float) -> int:
        """The coarsest zoom with pixels no larger than `res` m on the ground at `lat`, at most the server's last."""
        merc = res / math.cos(math.radians(lat))  # web mercator metres per ground metre grow with latitude
        return max(0, min(self.row.max_zoom, math.ceil(math.log2(2 * HALF / TILE / merc))))

    def fetch_jpeg(self, bbox: tuple[float, float, float, float], px: int, crs: str) -> bytes:
        """JPEG of a bbox (minx, miny, maxx, maxy) in `crs` at px x px, north up: the tiles over it, warped."""
        from PIL import Image
        from pyproj import Transformer
        from rasterio.enums import Resampling
        from rasterio.transform import from_bounds
        from rasterio.warp import reproject

        minx, miny, maxx, maxy = bbox
        t = np.linspace(0.0, 1.0, 9)
        ex = np.concatenate([minx + (maxx - minx) * t, np.full(9, maxx), maxx - (maxx - minx) * t, np.full(9, minx)])
        ey = np.concatenate([np.full(9, miny), miny + (maxy - miny) * t, np.full(9, maxy), maxy - (maxy - miny) * t])
        lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(ex, ey)
        mx, my = _lonlat_to_merc(np.asarray(lon), np.asarray(lat))
        mbox = (float(mx.min()), float(my.min()), float(mx.max()), float(my.max()))
        z = self.zoom((maxx - minx) / px, float(np.mean(lat)))
        if self.row.scheme == "wms":
            src, transform = self._wms(mbox, z)
        else:
            src, transform = self._tiles(mbox, z)
        dst = np.zeros((3, px, px), np.uint8)
        dst_transform = from_bounds(minx, miny, maxx, maxy, px, px)
        reproject(
            src, dst, src_transform=transform, src_crs="EPSG:3857", dst_transform=dst_transform, dst_crs=crs,
            resampling=Resampling.bilinear, src_nodata=0, dst_nodata=0,
        )  # fmt: skip
        buf = io.BytesIO()
        Image.fromarray(np.moveaxis(dst, 0, -1)).save(buf, format="JPEG", quality=90)
        return buf.getvalue()

    def _tiles(self, mbox: tuple[float, float, float, float], z: int):
        from rasterio.transform import from_origin

        while True:
            size = 2 * HALF / 2**z
            x0, x1 = math.floor((mbox[0] + HALF) / size), math.floor((mbox[2] + HALF) / size)
            y0, y1 = math.floor((HALF - mbox[3]) / size), math.floor((HALF - mbox[1]) / size)
            if (x1 - x0 + 1) * (y1 - y0 + 1) <= MAX_TILES or z == 0:
                break
            z -= 1
        cells = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        with ThreadPoolExecutor(WORKERS) as pool:
            got = list(pool.map(lambda c: _get_image(self.layer.tile_url(z, *c)), cells))
        if all(g is None for g in got):
            raise RuntimeError(f"{self.row.id}: no tile at zoom {z} over {mbox}")
        out = np.zeros((3, (y1 - y0 + 1) * TILE, (x1 - x0 + 1) * TILE), np.uint8)
        for (x, y), img in zip(cells, got, strict=True):
            if img is not None:
                r, c = (y - y0) * TILE, (x - x0) * TILE
                out[:, r : r + TILE, c : c + TILE] = img[:, :TILE, :TILE]
        return out, from_origin(-HALF + x0 * size, HALF - y0 * size, size / TILE, size / TILE)

    def _wms(self, mbox: tuple[float, float, float, float], z: int):
        from rasterio.transform import from_bounds

        res = 2 * HALF / 2**z / TILE
        w = min(MAX_WMS_PX, max(1, math.ceil((mbox[2] - mbox[0]) / res)))
        h = min(MAX_WMS_PX, max(1, math.ceil((mbox[3] - mbox[1]) / res)))
        img = _get_image(self.layer.wms_url(",".join(f"{v:.3f}" for v in mbox), w, h))
        if img is None:
            raise RuntimeError(f"{self.row.id}: no image over {mbox}")
        return img, from_bounds(*mbox, w, h)


_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


def _get_image(url: str) -> np.ndarray | None:
    """An image as (3, h, w) uint8, transparent pixels 0; None where the server has none (404, blank). Raises when
    the server does not answer."""
    from PIL import Image

    err = None
    for attempt in range(4):
        try:
            r = _session.get(url, timeout=60)
        except requests.RequestException as e:
            err = e
        else:
            if r.status_code in (204, 404) or (r.ok and not r.content):
                return None
            if r.ok and r.headers.get("content-type", "").startswith("image/") and r.content:
                img = Image.open(io.BytesIO(r.content)).convert("RGBA")
                a = np.asarray(img)
                rgb = np.moveaxis(a[:, :, :3], -1, 0).copy()
                rgb[:, a[:, :, 3] == 0] = 0
                # pure black reads as "no data" to the warp: lift it a step so dark shade stays
                rgb[:, (a[:, :, 3] > 0) & (rgb.max(axis=0) == 0)] = 1
                return rgb
            err = f"{r.status_code} {r.headers.get('content-type', '')}"
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"tile request failed ({err}): {url}")


for _row in AERIALS:
    register(TileImagery(_row))
