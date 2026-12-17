"""Copernicus Sentinel-2 imagery (10 m, true colour), anywhere on land: the fallback where no aerial imagery serves.

The scenes are the Sentinel-2 L2A collection 1 on AWS, found through Element84's Earth Search (a STAC API, no
account). Each scene's true-colour image (`visual`, TCI) is a Cloud Optimized GeoTIFF in its UTM zone, so only the
window asked for is read, warped to the stage's CRS. A tile is filled from the clearest scenes first (least cloud, sun
high enough to leave no long shadows), the next one filling what the first left empty (a scene's edge).

Licence: Copernicus Sentinel data, free for any use including commercial, with attribution ("Contains modified
Copernicus Sentinel data <year>").
"""

from __future__ import annotations

import datetime as dt
import io
from pathlib import Path

import numpy as np
import requests

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

STAC_SEARCH = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-c1-l2a"
RES = 10.0  # m per pixel of the true-colour image
MAX_CLOUD = 5.0  # % of the scene
MIN_SUN = 35.0  # degrees above the horizon: no winter scenes with long shadows (or snow)
YEARS = 3  # how far back scenes are searched
MAX_SCENES = 6  # scenes tried per tile, clearest first, until the tile is full
GDAL_ENV = {
    "AWS_NO_SIGN_REQUEST": "YES",  # public bucket
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",  # no directory listing per file
    "GDAL_HTTP_MAX_RETRY": "3",
    "GDAL_HTTP_RETRY_DELAY": "2",
}


def search(bbox_wgs84: tuple[float, float, float, float], limit: int = MAX_SCENES) -> list[dict]:
    """The clearest recent scenes over a WGS84 bbox (west, south, east, north): STAC items, least cloud first."""
    end = dt.datetime.now(dt.UTC)
    body = {
        "collections": [COLLECTION],
        "bbox": list(bbox_wgs84),
        "datetime": f"{(end - dt.timedelta(days=365 * YEARS)):%Y-%m-%dT00:00:00Z}/{end:%Y-%m-%dT00:00:00Z}",
        "query": {"eo:cloud_cover": {"lt": MAX_CLOUD}, "view:sun_elevation": {"gte": MIN_SUN}},
        "sortby": [{"field": "properties.eo:cloud_cover", "direction": "asc"}],
        "limit": limit,
    }
    r = requests.post(STAC_SEARCH, json=body, headers={"User-Agent": USER_AGENT}, timeout=60)
    r.raise_for_status()
    return [f for f in r.json().get("features", []) if "visual" in f.get("assets", {})]


class Sentinel2:
    info = SourceInfo(
        id="sentinel2",
        kind="imagery",
        title="Copernicus Sentinel-2 (10 m)",
        coverage="worldwide (land)",
        licence="Copernicus Sentinel data (free, including commercial use, with attribution)",
        attribution="Contains modified Copernicus Sentinel data",
        url="https://registry.opendata.aws/sentinel-2-l2a-cogs/",
        res=RES,
    )

    def covers(self, area: Area) -> bool:
        return -56.0 <= area.south and area.north <= 84.0  # Sentinel-2 images land between 56° S and 84° N

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("imagery is fetched per tile around the route: see process/imagery.py")

    def fetch_jpeg(
        self, bbox: tuple[float, float, float, float], px: int, crs: str, scenes: list[dict] | None = None
    ) -> bytes:
        """JPEG of a bbox (minx, miny, maxx, maxy) in `crs` at px x px, north up: the clearest scenes, warped.
        `scenes`: found already (STAC items, clearest first), e.g. for a wider area the bbox is in."""
        import rasterio
        from PIL import Image
        from pyproj import Transformer
        from rasterio.enums import Resampling
        from rasterio.transform import from_bounds
        from rasterio.vrt import WarpedVRT

        minx, miny, maxx, maxy = bbox
        if scenes is None:
            inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
            lons, lats = zip(*(inv.transform(x, y) for x in (minx, maxx) for y in (miny, maxy)))
            scenes = search((min(lons), min(lats), max(lons), max(lats)))
        if not scenes:
            raise RuntimeError(f"no Sentinel-2 scene under {MAX_CLOUD:g}% cloud over {bbox} in {YEARS} years")
        out = np.zeros((3, px, px), np.uint8)
        empty = np.ones((px, px), bool)
        transform = from_bounds(minx, miny, maxx, maxy, px, px)
        with rasterio.Env(**GDAL_ENV):
            for scene in scenes:
                with (
                    rasterio.open(scene["assets"]["visual"]["href"]) as src,
                    WarpedVRT(
                        src, crs=crs, transform=transform, width=px, height=px, resampling=Resampling.bilinear,
                        nodata=0,
                    ) as vrt,
                ):  # fmt: skip
                    rgb = vrt.read(indexes=[1, 2, 3])
                got = empty & (rgb.max(axis=0) > 0)
                if got.any():
                    out[:, got] = rgb[:, got]
                    empty &= ~got
                if not empty.any():
                    break
        buf = io.BytesIO()
        Image.fromarray(np.moveaxis(out, 0, -1)).save(buf, format="JPEG", quality=90)
        return buf.getvalue()


register(Sentinel2())
