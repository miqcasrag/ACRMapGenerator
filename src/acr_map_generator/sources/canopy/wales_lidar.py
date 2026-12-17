"""Welsh Government LiDAR (2020-2023), 1 m: the canopy height of Wales, as its surface model (DSM: tree tops, roofs)
minus its terrain model (DTM). Licence: Open Government Licence v3.0 (sources/terrain/wales_lidar.py)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..terrain.wales_lidar import ATTRIBUTION, DSM, DTM, ENVELOPE, LICENCE


class WalesLidarCanopy:
    info = SourceInfo(
        id="wales_lidar_chm",
        kind="canopy",
        title="Welsh Government LiDAR canopy height (DSM - DTM, 1 m)",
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
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            dsm = warp.write_grid([DSM], bbox, res, crs, Path(tmp) / "dsm.tif")
            dtm = warp.write_grid([DTM], bbox, res, crs, Path(tmp) / "dtm.tif")
            return warp.difference(dsm, dtm, out)


register(WalesLidarCanopy())
