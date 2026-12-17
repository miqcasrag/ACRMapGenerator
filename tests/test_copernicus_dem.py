"""Copernicus DEM: tile names, and national terrain chosen before it (no network)."""

from acr_map_generator.core import registry
from acr_map_generator.core.area import Area
from acr_map_generator.sources.terrain import copernicus_dem as cop


def test_tile_names_over_a_bbox():
    assert cop.tile_name(52, -4) == "Copernicus_DSM_COG_10_N52_00_W004_00_DEM"
    assert cop.tile_name(-42, 172) == "Copernicus_DSM_COG_10_S42_00_E172_00_DEM"
    assert cop.tiles_over(-3.72, 52.44, -3.64, 52.50) == [cop.tile_name(52, -4)]
    assert len(cop.tiles_over(-0.5, 44.5, 0.5, 45.5)) == 4  # across the meridian and a degree of latitude


def test_national_terrain_first_copernicus_anywhere_else():
    france = Area("f", "f", 3.08, 44.88, 3.10, 44.90, "EPSG:2154", 1.0)
    brazil = Area("b", "b", -60.1, -15.1, -60.0, -15.0, "EPSG:31981", 1.0)
    assert registry.select("terrain", france).info.id == "ign_lidarhd"
    assert registry.select("terrain", brazil).info.id == "copernicus_dem30"
    ids = [p.info.id for p in registry.providers("terrain")]
    assert ids.index("ign_lidarhd") < ids.index("copernicus_dem30")  # whatever the import order


def test_tiles_from_another_source_are_dropped(tmp_path):
    from acr_map_generator.core import manifest

    area = Area("w", "w", -3.72, 52.44, -3.64, 52.50, "EPSG:27700", 1.0, root=tmp_path)
    tile = area.kind_dir("terrain_fine") / "tile_1_2.tif"
    tile.write_bytes(b"30 m")
    manifest.record(area, registry.get("terrain", "copernicus_dem30"), tile, kind="terrain_fine")
    manifest.drop_other_source(area, "terrain_fine", "copernicus_dem30", [tile])
    assert tile.exists()  # the same source: kept
    manifest.drop_other_source(area, "terrain_fine", "wales_lidar_dtm", [tile])
    assert not tile.exists()  # another: fetched again
