"""ICGC Mapa de Cobertes del Sòl de Catalunya (MCSC) 2024: land cover of Catalonia, 1 m, 41 classes.

One Cloud Optimized GeoTIFF (EPSG:25831, uint8 class codes, 0 = none); only the window asked for is read. The codes
(the WMS's legend, cobertes_2024) that matter for trees are mapped to a tree kind in TREE_KINDS.

Licence: CC BY 4.0 (commercial use allowed, with attribution).
Product page: https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Cobertes-del-sol
"""

from __future__ import annotations

from pathlib import Path

from rasterio.enums import Resampling

from ...core import warp
from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.icgc_met import ATTRIBUTION, ENVELOPE, LICENCE

URL = "https://datacloud.icgc.cat/datacloud/cobertes-sol/tif_unzip/cobertes-sol-v1r0-2024.tif"
PAGE = "https://www.icgc.cat/ca/Geoinformacio-i-mapes/Dades-i-productes/Cobertes-del-sol"
# MCSC code -> the kind of tree that grows there (process/scenery.TREE_KINDS); codes not listed: told by its shape
TREE_KINDS = {
    3: "orchard",  # vinyes (vineyards: the odd tree among them)
    4: "olive",  # oliverars
    5: "orchard",  # altres conreus llenyosos (almond, hazel, carob, fruit)
    7: "conifer",  # boscos densos d'aciculifolis
    8: "broadleaf",  # boscos densos de caducifolis
    9: "broadleaf",  # boscos densos d'esclerofil·les (holm oak, cork oak)
    11: "conifer",  # boscos clars d'aciculifolis
    12: "broadleaf",  # boscos clars de caducifolis
    13: "broadleaf",  # boscos clars d'esclerofil·les
    15: "broadleaf",  # bosc de ribera
    21: "garden",  # casc urbà
    22: "garden",  # eixample
    23: "garden",  # zones urbanes laxes
    24: "garden",  # edificacions aïllades en l'espai rural
    25: "garden",  # àrees residencials aïllades
    26: "garden",  # zones verdes
}


class IcgcMcsc:
    info = SourceInfo(
        id="icgc_mcsc",
        kind="landcover",
        title="ICGC Mapa de Cobertes del Sòl de Catalunya 2024 (1 m)",
        coverage="Catalonia",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="ES",
        region="ES-CT",
        envelope=ENVELOPE,
        crs="EPSG:25831",
        res=1.0,
    )
    tree_kinds = TREE_KINDS
    grass_codes = (10, 11, 14)  # scrubland, open conifer forest, grassland ([scenery]: grass clumps)
    rock_codes = (18,)  # rock outcrops (Roquissars)
    # where open ground (LiDAR ground, no vegetation points: short grass is mostly classed as ground) is grass out to
    # [scenery] cover_band_m, not only the verge: vineyards, olive groves, orchards, every forest, scrubland, grassland,
    # riverside woods, a town's green zones; not dryland fields (ploughed or stubble), towns, roads, water
    open_grass_codes = (3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 26)
    # casc urbà, eixample, zones urbanes laxes, àrees residencials aïllades: a town's blocks and houses (the building
    # boxes there get façades: export/facades.py); not the farms and barns of 24 nor the industrial estates
    town_codes = (21, 22, 23, 25)

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("read where the scenery step needs it: fetch_bbox")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        """The class codes over bbox at res m (nearest; float32 as the other grids, NODATA where none)."""
        return warp.write_grid([URL], bbox, res, crs, out, resampling=Resampling.nearest,
                               env={"GDAL_HTTP_USERAGENT": USER_AGENT})  # fmt: skip


register(IcgcMcsc())
