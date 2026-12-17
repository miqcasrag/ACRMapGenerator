"""Maa- ja Ruumiamet normalised surface model (nDSM, 1 m): the canopy height of Estonia, per 1 x 1 km sheet.
Heights above the ground (trees, roofs). Licence and sheets: sources/terrain/estonia_maaruum.py."""

from __future__ import annotations

from pathlib import Path

from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..terrain.estonia_maaruum import ATTRIBUTION, ENVELOPE, LICENCE, PAGE, Sheets, sheet_2k

NDSM = Sheets("ndsm_rel_1m_geotiff", "{sheet}_ndsm_1m.tif", 1_000, sheet_2k)


class EstoniaCanopy:
    info = SourceInfo(
        id="ee_maaruum_ndsm",
        kind="canopy",
        title="Maa- ja Ruumiamet nDSM (Estonia, 1 m, heights above the ground)",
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
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        return NDSM.grid(bbox, res, out, crs, "nDSM")


register(EstoniaCanopy())
