"""Grids from rasters in another CRS, the canopy from surface minus terrain, the point cloud's grid by density."""

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

from acr_map_generator.core import copc, warp
from acr_map_generator.process import pointcloud


def _raster(path, crs, x0, y1, res, values, nodata=-9999.0):
    a = np.asarray(values, np.float32)
    profile = {"driver": "GTiff", "width": a.shape[1], "height": a.shape[0], "count": 1, "dtype": "float32"}
    with rasterio.open(path, "w", crs=crs, transform=from_origin(x0, y1, res, res), nodata=nodata, **profile) as f:
        f.write(a, 1)
    return path


def test_write_grid_warps_and_fills_in_order(tmp_path):
    # two 1 km sources in UTM 31N: the first covers the west half of the target, the second all of it
    t = Transformer.from_crs("EPSG:32631", "EPSG:2154", always_xy=True)
    x, y = 500000.0, 4970000.0
    half = np.full((100, 100), 100.0)
    half[:, 50:] = -9999.0  # no data in its east half
    first = _raster(tmp_path / "a.tif", "EPSG:32631", x, y + 1000, 10, half)
    second = _raster(tmp_path / "b.tif", "EPSG:32631", x, y + 1000, 10, np.full((100, 100), 200.0))
    cx, cy = t.transform(x + 500, y + 500)  # the target: 400 m around the middle, in Lambert-93
    bbox = (round(cx) - 200, round(cy) - 200, round(cx) + 200, round(cy) + 200)
    out = warp.write_grid([first, second], bbox, 10.0, "EPSG:2154", tmp_path / "g.tif")
    with rasterio.open(out) as g:
        a = g.read(1)
        assert g.crs.to_string() == "EPSG:2154" and a.shape == (40, 40) and g.nodata == warp.NODATA
    assert a[20, 2] == pytest.approx(100.0)  # west: the first source
    assert a[20, 37] == pytest.approx(200.0)  # east: filled from the second
    with pytest.raises(RuntimeError):
        warp.write_grid([first], (0, 0, 100, 100), 10.0, "EPSG:2154", tmp_path / "none.tif")


def test_canopy_is_surface_minus_terrain(tmp_path):
    dsm = _raster(tmp_path / "dsm.tif", "EPSG:2056", 0, 20, 10, [[512.0, 500.0], [-9999.0, 498.0]])
    dtm = _raster(tmp_path / "dtm.tif", "EPSG:2056", 0, 20, 10, [[500.0, 500.0], [500.0, 500.0]])
    with rasterio.open(warp.difference(dsm, dtm, tmp_path / "chm.tif")) as f:
        h = f.read(1)
    assert h[0, 0] == 12.0 and h[0, 1] == 0.0 and h[1, 1] == 0.0  # below the ground: none
    assert h[1, 0] == warp.NODATA


def test_point_cloud_grid_follows_the_density():
    assert pointcloud.cell_size(0.0) == pointcloud.cell_size(10.0) == 0.5  # unknown, IGN: as before
    assert pointcloud.cell_size(4.0) == 1.0  # sparser (most of Bavaria, Norway): bigger cells


def test_copc_points_read_from_any_format_6_to_10():
    rec = bytearray(36)  # format 7 (RGB): 36 bytes, the first 30 as format 6
    rec[0:12] = np.array([1, 2, 3], "<i4").tobytes()
    rec[12:14] = np.array([700], "<u2").tobytes()
    rec[14] = 0x22  # return 2 of 2: the last
    rec[16] = 2  # ground
    p = np.frombuffer(bytes(rec) * 2, dtype=copc._point_dtype(36))
    assert p["X"].tolist() == [1, 1] and p["intensity"][0] == 700 and p["classification"][1] == 2
    r = p["returns"]
    assert ((r & 0x0F) == (r >> 4)).all()
