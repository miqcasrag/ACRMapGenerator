"""The false shafts of the terrain data (process/shafts.py): found by their shape, filled in the files, and the real
ground left alone."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.core import manifest
from acr_map_generator.process import shafts

N = 300  # cells
RES = 0.5


def slope(n: int = N, res: float = RES) -> np.ndarray:
    """A hillside at 30 degrees with some bumps."""
    y, x = np.mgrid[:n, :n] * res
    return (500 + 0.58 * x + 0.4 * np.sin(x / 3) * np.cos(y / 4)).astype(np.float32)


def cone(z: np.ndarray, r: float, c: float, radius: float, depth: float, res: float = RES) -> np.ndarray:
    """z with a cone (radius and depth in m) whose middle is at the cell (r, c); depth < 0: a peak."""
    rr, cc = np.ogrid[: z.shape[0], : z.shape[1]]
    d = np.hypot(rr - r, cc - c) * res
    return (z - depth * np.clip(1 - d / radius, 0, 1)).astype(np.float32)


def test_cells_far_under_the_ground_are_filled_to_it():
    z = slope()
    bad = z.copy()
    rng = np.random.default_rng(1)
    for r, c in rng.integers(20, N - 20, (40, 2)):
        bad[r, c] -= rng.uniform(10, 500)
    new, cells = shafts.fill(bad, RES)
    assert cells[bad < z - 5].all()
    assert np.abs(new - z).max() < 0.5


def test_a_cone_is_filled_whole():
    z = slope()
    new, _ = shafts.fill(cone(z, 150, 150, 5.0, 130.0), RES)
    assert np.abs(new - z).max() < 1.0


def test_a_shaft_in_the_bottom_of_a_real_hollow():
    z = cone(slope(), 150, 150, 12.0, 14.0)  # 24 m across, its closed part narrower than WIDTHS[-1]
    bad = z.copy()
    bad[150:152, 150:152] -= 60
    new, _ = shafts.fill(bad, RES)
    assert np.abs(new - z).max() < 2.5  # the hollow stays, but for its very bottom, which is not known
    assert new[150, 150] < slope()[150, 150] - 3


@pytest.mark.parametrize(
    "real",
    [
        pytest.param(lambda z: np.where(np.arange(N) > 150, z + 40, z), id="cliff"),
        pytest.param(lambda z: np.where(np.abs(np.arange(N) - 150)[:, None] < 4, z - 30, z), id="gorge"),
        pytest.param(lambda z: cone(z, 150, 150, 25.0, 30.0), id="hollow"),
        pytest.param(lambda z: cone(z, 150, 150, 3.0, -40.0), id="needle"),
        pytest.param(lambda z: np.where(np.abs(np.arange(N) - 150)[:, None] < 2, z - 1.5, z), id="ditch"),
    ],
)
def test_real_ground_is_left_as_it_is(real):
    z = real(slope()).astype(np.float32)
    new, cells = shafts.fill(z, RES)
    assert not cells.any()
    assert new is z


def test_where_there_is_no_height_there_is_none_after():
    z = slope()
    z[100:140, 100:180] = np.nan  # a reservoir
    z[200, 200] -= 80
    new, cells = shafts.fill(z, RES)
    assert np.array_equal(np.isnan(new), np.isnan(z))
    assert cells.sum() == 1


def _write(path, z, west, north, res):
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path, "w", driver="GTiff", width=z.shape[1], height=z.shape[0], count=1, dtype="float32", crs="EPSG:25831",
        transform=from_origin(west, north, res, res), nodata=-99999.0, compress="deflate", predictor=3, tiled=True,
    ) as dst:  # fmt: skip
        dst.write(np.where(np.isnan(z), -99999.0, z).astype(np.float32), 1)


@pytest.fixture
def stage(tmp_path):
    """A stage of two tiles of 64 m side by side over a 1 m base of 200 m, with a cone across the tiles' shared edge,
    two lone cells in one tile and one in the base alone; its true ground beside it."""

    def height(x, y):
        return 300 + 0.3 * x + 0.2 * y

    def pits(x, y):
        z = height(x, y) - 120 * np.clip(1 - np.hypot(x - 64, y - 30) / 5, 0, 1)
        return z.astype(np.float32)

    def grid(west, north, n, res):
        return np.meshgrid(west + (np.arange(n) + 0.5) * res, north - (np.arange(n) + 0.5) * res)

    area = SimpleNamespace(name="t", data_dir=tmp_path)
    area.kind_dir = lambda k: tmp_path / k
    base = pits(*grid(-36, 132, 200, 1.0))
    base[20, 20] -= 90
    base[60, 60:70] = np.nan
    _write(tmp_path / "terrain/base.tif", base, -36, 132, 1.0)
    tiles = []
    for ix in (0, 1):
        z = pits(*grid(ix * 64 - 2, 66, 136, 0.5))
        if ix == 0:
            z[50, 50] -= 200
            z[52, 50] -= 40
        _write(tmp_path / f"terrain_fine/tile_{ix}_0.tif", z, ix * 64 - 2, 66, 0.5)
        tiles.append({"file": f"tile_{ix}_0.tif", "ix": ix, "iy": 0})
    meta = {"res": 0.5, "tile_m": 64.0, "overlap_m": 2.0, "tiles": tiles}
    (tmp_path / "terrain_fine/index.json").write_text(json.dumps(meta), encoding="utf-8")
    layers = {"terrain": {"file": "terrain/base.tif"}, "terrain_fine": {"file": "terrain_fine/index.json"}}
    manifest.save(area, {"layers": layers})

    def worst():
        out = {}
        for f in sorted(tmp_path.rglob("*.tif")):
            with rasterio.open(f) as r:
                z, b = r.read(1), r.bounds
                x, y = grid(b.left, b.top, r.width, r.res[0])
                out[f.name] = float(np.abs(np.where(z == r.nodata, 0, z - height(x, y))).max())
                assert r.tags(ns="IMAGE_STRUCTURE")["PREDICTOR"] == "3"
                assert (z == r.nodata).sum() == (10 if f.name == "base.tif" else 0)
        return out

    return SimpleNamespace(area=area, worst=worst, dir=tmp_path)


def test_the_files_are_filled_across_the_tiles_edges_and_once(stage, monkeypatch):
    assert min(stage.worst().values()) > 100
    assert shafts.fill_shafts(stage) > 0
    assert max(stage.worst().values()) < 1.0
    assert not list(stage.dir.rglob("*.part"))

    monkeypatch.setattr(shafts, "_read", lambda f: pytest.fail(f"{f} read again"))
    assert shafts.fill_shafts(stage) == 0


def test_a_tile_fetched_again_is_gone_through_again(stage):
    tile = stage.dir / "terrain_fine/tile_0_0.tif"
    as_fetched = tile.read_bytes()
    shafts.fill_shafts(stage)
    tile.write_bytes(as_fetched)
    assert stage.worst()["tile_0_0.tif"] > 100
    assert shafts.fill_shafts(stage) > 0
    assert max(stage.worst().values()) < 1.0


def test_the_terrain_step_fills_the_base_alone(stage):
    shafts.fill_shafts(stage, tiles_too=False)
    worst = stage.worst()
    assert worst["base.tif"] < 1.0 < worst["tile_0_0.tif"]
    shafts.fill_shafts(stage)
    assert max(stage.worst().values()) < 1.0
