"""Maa- ja Ruumiamet (Estonia) classified LiDAR point clouds, per 1 x 1 km map sheet (LAZ, LAS 1.4, EPSG:3301).

Each sheet has a file per flight (e.g. `451659_2023_tava.laz`: the regular flight of 2023, about 4 points/m²; `madal`:
the low ones, denser, over parts of the country; `mets`: forest flights, left out). The newest is used, a low flight
before a regular one of the same year. The files have no spatial index (not COPC), so a sheet the road comes near is
downloaded whole (16-250 MB) into the project's shared cache (<project>/_cache/lidar/) and read there (core/laz.py). Sheets
and licence: sources/terrain/estonia_maaruum.py.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import rasterio
import requests
from rasterio.transform import from_origin

from ...core import laz
from ...core.area import Area
from ...core.copc import Points
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.estonia_maaruum import (
    ATTRIBUTION,
    CRS,
    DOWNLOAD,
    ENVELOPE,
    LICENCE,
    PAGE,
    sheet_2k,
    sheets_over,
)

KIND = "lidar_laz_tava"  # the geoportal lists every flight's file of a sheet under this kind
LISTING = "https://geoportaal.maaruum.ee/index.php"
FLIGHTS = {"madal": 0, "tava": 1}  # preferred first within a year
SHEET = 1000.0  # m


def newest(files: list[str]) -> str | None:
    """The file to use among a sheet's, e.g. ["451659_2019_tava.laz", "451659_2023_tava.laz"] -> the 2023 one."""
    found = []
    for f in files:
        m = re.fullmatch(r"\d{6}_(\d{4})_([a-z]+)\.laz", f)
        if m and m.group(2) in FLIGHTS:
            found.append((-int(m.group(1)), FLIGHTS[m.group(2)], f))
    return min(found)[2] if found else None


class EstoniaPointCloud:
    info = SourceInfo(
        id="ee_maaruum_laz",
        kind="pointcloud",
        title="Maa- ja Ruumiamet classified LiDAR point cloud (Estonia, LAZ per 1 km sheet)",
        coverage="Estonia",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="EE",
        envelope=ENVELOPE,
        crs=CRS,
        density=4.0,  # the regular flights (2023 on SS1); the low ones are denser
        # measured along Vissi SS1's road: 3.7, under the scenery's default 4; at 3.0 its trees come out as forest
        # (heights 6.5 / 16.8 / 28.2 m, 5.7 m apart; IGN's 4.5 m) (#207)
        min_density=3.0,
        # 5: all vegetation above the ground (no 3/4 split); 6: points inside the topographic map's building outlines
        # (Maa- ja Ruumiamet): trees and buildings ([scenery]), the density checked on the points
        classes=(2, 5, 6),
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("the point cloud is read along the road only: process/pointcloud.py")

    def _files(self, sheet: str) -> list[str]:
        r = requests.get(
            LISTING,
            params={"lang_id": 1, "plugin_act": "otsing", "kaardiruut": sheet, "andmetyyp": KIND, "page_id": 614},
            headers={"User-Agent": USER_AGENT},
            timeout=60,
        )
        r.raise_for_status()
        return sorted(set(re.findall(r"f=(\d{6}_\d{4}_[a-z]+\.laz)", r.text)))

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The 1 km sheets over an EPSG:3301 bbox that have a file: [{"name", "url", "file"}]. Listed once per sheet
        (cache/sheets.txt keeps the answers)."""
        known = cache / "sheets.txt"
        files: dict[str, str] = {}
        if known.exists():
            for line in known.read_text(encoding="utf-8").splitlines():
                sheet, _, f = line.partition(" ")
                files[sheet] = f
        out = []
        for sheet in sheets_over(bbox, SHEET, sheet_2k):
            if sheet not in files:
                files[sheet] = newest(self._files(sheet)) or ""
                cache.mkdir(parents=True, exist_ok=True)
                known.write_text("".join(f"{s} {f}\n" for s, f in sorted(files.items())), encoding="utf-8")
            if files[sheet]:
                url = DOWNLOAD.format(sheet=sheet, kind=KIND, file=files[sheet])
                out.append({"name": files[sheet], "url": url, "file": files[sheet], "sheet": sheet})
        return out

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The sheet's points within `band` m of any of the points (EPSG:3301), downloading the file once when the
        road comes that near its square."""
        sheet = self._name(tile_url)[:6]
        x0, y0 = int(sheet[3:]) * SHEET, (6000 + int(sheet[:3])) * SHEET
        cost = {"chunks": 1, "requests": 0, "bytes": 0, "cached": 0}
        if not self._near(tile_url, pts, band):
            return Points.concat([]), {**cost, "chunks": 0}
        f, got = self._file(tile_url, cache)
        if got:
            cost["requests"], cost["bytes"] = 1, f.stat().st_size
        else:
            cost["cached"] = 1
        # the whole sheet was downloaded: its ground intensity too, for the map (beyond the band the build reads), kept
        # beside it (the caller copies it beside its own results)
        whole = cache / f"sheet_{sheet}.tif"
        cost["sheet"] = {"file": whole.name, "x0": x0, "y1": y0 + SHEET, "res": SHEET_RES}
        if not whole.exists() or whole.stat().st_mtime < f.stat().st_mtime:
            p = laz.read(f)
            _ground_grid(p, x0, y0 + SHEET, whole)
            return laz.near(p, pts, band), cost
        return laz.near_kept(f, pts, band, cache / "near"), cost  # the points near the line kept for the next build

    def download(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> bool:
        """The sheet's file into the cache when the road comes within `band` m of its square (as read_near, without
        reading it); whether it was downloaded now."""
        return self._near(tile_url, pts, band) and self._file(tile_url, cache)[1]

    @staticmethod
    def _name(tile_url: str) -> str:
        return re.search(r"f=([^&]+)", tile_url).group(1)

    @classmethod
    def _near(cls, tile_url: str, pts: np.ndarray, band: float) -> bool:
        """Whether any of the points is within `band` m of the sheet's square."""
        sheet = cls._name(tile_url)[:6]
        x0, y0 = int(sheet[3:]) * SHEET, (6000 + int(sheet[:3])) * SHEET
        dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + SHEET)), 0)
        dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + SHEET)), 0)
        return bool((np.hypot(dx, dy) <= band).any())

    @classmethod
    def _file(cls, tile_url: str, cache: Path) -> tuple[Path, bool]:
        """The sheet's file in the cache, downloaded once; whether it was downloaded now."""
        f = cache / cls._name(tile_url)
        if f.exists():
            return f, False
        laz.download(tile_url, f, user_agent=USER_AGENT, timeout=600)
        return f, True


SHEET_RES = 1.0  # m: the whole sheet's ground intensity for the map


def _ground_grid(p: Points, x0: float, y1: float, out: Path) -> None:
    """The mean intensity of the ground, last-return points on the sheet's grid (NaN where there is none)."""
    n = int(SHEET / SHEET_RES)
    g = (p.classification == 2) & p.last_return
    col = np.floor((p.x[g] - x0) / SHEET_RES).astype(np.int64)
    row = np.floor((y1 - p.y[g]) / SHEET_RES).astype(np.int64)
    k = (col >= 0) & (col < n) & (row >= 0) & (row < n)
    idx = row[k] * n + col[k]
    total = np.bincount(idx, p.intensity[g][k].astype(np.float64), minlength=n * n)
    count = np.bincount(idx, minlength=n * n)
    img = np.where(count > 0, total / np.maximum(count, 1), np.nan).astype(np.float32).reshape(n, n)
    profile = {"driver": "GTiff", "width": n, "height": n, "count": 1, "dtype": "float32", "crs": CRS,
               "transform": from_origin(x0, y1, SHEET_RES, SHEET_RES), "nodata": np.nan, "compress": "deflate"}  # fmt: skip
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(img, 1)


register(EstoniaPointCloud())
