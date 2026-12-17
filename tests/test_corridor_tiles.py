import numpy as np
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.process.corridor import tile_fits


def _tile(path, res, size_m):
    n = round(size_m / res)
    with rasterio.open(path, "w", driver="GTiff", width=n, height=n, count=1, dtype="float32",
                       transform=from_origin(0, size_m, res, res)) as r:  # fmt: skip
        r.write(np.zeros((1, n, n), np.float32))


def test_a_tile_is_reused_only_at_the_cell_size_and_size_asked_for(tmp_path):
    f = tmp_path / "tile_0_0.tif"
    assert not tile_fits(f, 0.5, 260.0)  # not there
    _tile(f, 0.5, 260.0)
    assert tile_fits(f, 0.5, 260.0)
    assert not tile_fits(f, 0.25, 260.0)  # the cell size changed: fetched again, not taken by its name
    assert not tile_fits(f, 0.5, 264.0)  # the overlap changed
    f.write_bytes(b"cut short")
    assert not tile_fits(f, 0.5, 260.0)  # a fetch stopped half way
