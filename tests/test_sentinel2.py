"""Sentinel-2 imagery: provider order, and a tile filled from the clearest scenes (local files, no network)."""

import io

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin

from acr_map_generator.core import registry
from acr_map_generator.core.area import Area
from acr_map_generator.sources.imagery import sentinel2


def test_national_imagery_first_sentinel2_elsewhere():
    france = Area("f", "f", 3.08, 44.88, 3.10, 44.90, "EPSG:2154", 1.0)
    wales = Area("w", "w", -3.72, 52.44, -3.64, 52.50, "EPSG:27700", 1.0)
    assert registry.select("imagery", france).info.id == "ign_bdortho"
    assert registry.select("imagery", wales).info.id == "sentinel2"
    assert registry.get("imagery", "sentinel2").info.res == 10.0
    assert not registry.get("imagery", "sentinel2").covers(Area("a", "a", 0, -80, 1, -79, "EPSG:3031", 1.0))


def _scene(path, colour, west_half_only=False):
    """A 100 x 100 px true-colour scene (10 m, UTM 30N) over 1 km; 0 (no data) in its east half if asked."""
    rgb = np.zeros((3, 100, 100), np.uint8)
    for b, v in enumerate(colour):
        rgb[b] = v
    if west_half_only:
        rgb[:, :, 50:] = 0
    profile = {"driver": "GTiff", "width": 100, "height": 100, "count": 3, "dtype": "uint8", "nodata": 0}
    with rasterio.open(path, "w", crs="EPSG:32630", transform=from_origin(400000, 5800000, 10, 10), **profile) as f:
        f.write(rgb)
    return {"id": path.stem, "assets": {"visual": {"href": str(path)}}}


def test_a_tile_is_filled_from_the_clearest_scenes_first(tmp_path, monkeypatch):
    first = _scene(tmp_path / "clear.tif", (200, 10, 10), west_half_only=True)  # clearest, but cut at its edge
    second = _scene(tmp_path / "next.tif", (10, 200, 10))
    third = _scene(tmp_path / "unused.tif", (10, 10, 200))
    asked = []
    monkeypatch.setattr(sentinel2, "search", lambda bbox: asked.append(bbox) or [first, second, third])
    jpeg = sentinel2.Sentinel2().fetch_jpeg((400100, 5799100, 400900, 5799900), 80, "EPSG:32630")
    img = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)
    assert img.shape == (80, 80, 3)
    assert (abs(img[40, 10] - (200, 10, 10)) < 20).all()  # west: the clearest scene
    assert (abs(img[40, 70] - (10, 200, 10)) < 20).all()  # east: filled from the next one
    assert not (abs(img - (10, 10, 200)) < 20).all(axis=-1).any()  # full after two: the third is not read
    w, s, e, n = asked[0]  # searched in WGS84 around the tile
    assert -4.5 < w < e < -4.3 and 52.3 < s < n < 52.4
