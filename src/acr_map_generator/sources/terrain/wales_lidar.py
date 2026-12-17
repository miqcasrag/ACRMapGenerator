"""Welsh Government LiDAR (2020-2023), 1 m: the terrain (DTM) of Wales.

One Cloud Optimized GeoTIFF for all of Wales (about 45 GB, EPSG:27700, float32) on DataMapWales; only the window asked
for is read and, for a stage in another CRS, warped (core/warp.py). Its surface model (DSM) gives the canopy:
sources/canopy/wales_lidar.py.

Licence: Open Government Licence v3.0 (commercial use allowed, with attribution). Download page:
https://datamap.gov.wales/maps/lidar-data-download/
"""

from __future__ import annotations

from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register

DTM = "https://dmwproductionblob.blob.core.windows.net/cogs/lidar/wales_dtm_32bit_cog.tif"
DSM = "https://dmwproductionblob.blob.core.windows.net/cogs/lidar/wales_dsm_32bit_cog.tif"
ENVELOPE = (-5.4, 51.3, -2.6, 53.5)  # Wales (WGS84); the files are nodata beyond its border
LICENCE = "Open Government Licence v3.0"
ATTRIBUTION = "Contains Welsh Government information licensed under the Open Government Licence v3.0"


class WalesLidar:
    info = SourceInfo(
        id="wales_lidar_dtm",
        kind="terrain",
        title="Welsh Government LiDAR DTM (1 m, 2020-2023)",
        res=1.0,
        coverage="Wales",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url="https://datamap.gov.wales/maps/lidar-data-download/",
        country="GB",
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
            print(f"Wales LiDAR DTM at {res} m in {crs}")
        return warp.write_grid([DTM], bbox, res, crs, out)


register(WalesLidar())
