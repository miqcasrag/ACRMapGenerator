"""IGN LiDAR HD canopy height model (MNH, 50 cm native) via the Géoplateforme WMS-R: the height of the vegetation
(and buildings) above the ground. Used to tell road stretches under trees from open ones: under trees few laser
pulses reach the road, so the terrain model is interpolated there. Licence: Etalab Licence Ouverte 2.0."""

from __future__ import annotations

from pathlib import Path

from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..terrain.ign_lidarhd import CRS, ENVELOPE, IgnLidarHD

LAYER = "IGNF_LIDAR-HD_MNH_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"


class IgnLidarHDCanopy:
    info = SourceInfo(
        id="ign_lidarhd_mnh",
        kind="canopy",
        title="IGN LiDAR HD MNH canopy height (50 cm)",
        coverage="France incl. Corsica (progressive national coverage)",
        licence="Etalab Licence Ouverte 2.0",
        attribution="© IGN – LiDAR HD (Etalab 2.0)",
        url="https://geoservices.ign.fr/lidarhd",
        country="FR",
        envelope=ENVELOPE,
        crs=CRS,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str = CRS, quiet: bool = True
    ) -> Path:
        return IgnLidarHD().fetch_bbox(bbox, res, out, crs, quiet=quiet, layer=LAYER)


register(IgnLidarHDCanopy())
