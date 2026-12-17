"""Map overlay tiles warped to the map's projection, so a grid turned against north (British grid in Wales) lies
where it is."""

import numpy as np
from PIL import Image
from pyproj import Transformer

from acr_map_generator.builds.view_cache import overlay


def test_a_turned_grid_is_warped_and_its_corners_kept(tmp_path):
    fwd = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    x, y = fwd.transform(-3.68, 52.47)  # Hafren: the British grid is turned about 1.3° from north here
    x0, y1 = round(x), round(y) + 256
    rgba = np.zeros((512, 512, 4), np.uint8)
    rgba[..., 0], rgba[..., 3] = 200, 255
    t = overlay(tmp_path / "t.png", lambda: rgba, (x0, y1), 0.5, "EPSG:27700")
    img = np.asarray(Image.open(t["path"]))
    assert img.shape[0] > 512 and img.shape[1] > 512  # turned: the north-up picture is wider than the grid's
    assert img[..., 3][0, 0] == 0 and img[..., 3][img.shape[0] // 2, img.shape[1] // 2] == 255  # corners empty
    inv = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    lon, lat = inv.transform(x0 + 128, y1 - 128)  # inside the tile
    (s, w), (n, e) = t["south_west"], t["north_east"]
    assert s < lat < n and w < lon < e
    again = overlay(tmp_path / "t.png", None, (x0, y1), 0.5, "EPSG:27700")  # made already: corners read back
    assert again == t
