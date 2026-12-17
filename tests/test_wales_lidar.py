"""Wales: its own 1 m LiDAR before Copernicus, for terrain and canopy (no network)."""

from acr_map_generator.core import registry
from acr_map_generator.core.area import Area


def test_wales_uses_its_own_lidar():
    hafren = Area("w", "w", -3.72, 52.44, -3.64, 52.50, "EPSG:27700", 1.0)
    assert registry.select("terrain", hafren).info.id == "wales_lidar_dtm"
    assert registry.select("canopy", hafren).info.id == "wales_lidar_chm"
    assert registry.country_at(-3.68, 52.47) == "GB"
    dartmoor = Area("e", "e", -4.0, 50.5, -3.9, 50.6, "EPSG:27700", 1.0)  # England: none of its own yet
    assert registry.select("terrain", dartmoor).info.id == "copernicus_dem30"
