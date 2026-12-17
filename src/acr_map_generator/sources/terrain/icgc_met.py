"""ICGC terrain model (MET) from the third LiDAR coverage of Catalonia (2021-2023), 50 cm: the terrain of Catalonia.

One Cloud Optimized GeoTIFF for all of Catalonia per resolution (50 cm about 420 GB, 1 m about 90 GB, 5 m; EPSG:25831,
float32, nodata -9999) on the ICGC's datacloud; only the window asked for is read (core/warp.py), from the coarsest
file that is still as fine as the grid asked for (a vista tile at 4 m reads the 1 m file, not the 50 cm one). A
terrain model: the ground under the trees, not their tops (as Copernicus gives).

Licence: CC BY 4.0 (commercial use allowed, with attribution). Product page:
https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Elevacions/Elevacions-territorial/Models-delevacions
"""

from __future__ import annotations

from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

BASE = "https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/"
MET = {  # m per pixel -> the file, finest first
    0.5: "model-elevacions-terreny-lidar-catalunya-50cm-2021-2023.tif",
    1.0: "model-elevacions-terreny-lidar-catalunya-1m-2021-2023.tif",
    5.0: "model-elevacions-terreny-lidar-catalunya-5m-2021-2023.tif",
}
ENVELOPE = (0.15, 40.5, 3.35, 42.9)  # Catalonia (WGS84); the files are nodata beyond its border
LICENCE = "CC BY 4.0"
PAGE = (
    "https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Elevacions/Elevacions-territorial/"
    "Models-delevacions"
)
ATTRIBUTION = "© Institut Cartogràfic i Geològic de Catalunya (ICGC), CC BY 4.0"


def file_for(res: float) -> str:
    """The URL of the coarsest model that is still at least as fine as res m."""
    step = max((r for r in MET if r <= res), default=min(MET))
    return BASE + MET[step]


class IcgcMet:
    info = SourceInfo(
        id="icgc_met",
        kind="terrain",
        title="ICGC LiDAR terrain model (50 cm, 2021-2023)",
        res=min(MET),
        coverage="Catalonia",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="ES",
        region="ES-CT",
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
        url = file_for(res)
        if not quiet:
            print(f"ICGC terrain model {url.rsplit('/', 1)[1]} at {res} m in {crs}")
        return warp.write_grid([url], bbox, res, crs, out, env={"GDAL_HTTP_USERAGENT": USER_AGENT})


register(IcgcMet())
