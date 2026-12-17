"""Provider registry: where providers serve data, and the defaults a new stage takes from that."""

from acr_map_generator.core import crs, registry
from acr_map_generator.core.area import Area


def test_native_crs_from_the_provider_else_utm():
    assert registry.native_crs(9.0, 42.0) == "EPSG:2154"  # Corsica: IGN LiDAR HD, Lambert-93
    assert registry.native_crs(25.7, 62.2) == "EPSG:32635"  # Finland: no provider with a CRS, UTM 35N
    assert registry.native_crs(174.8, -41.3) == "EPSG:32760"  # New Zealand: UTM 60S
    assert crs.utm_crs(180.0, 0.0) == "EPSG:32660"


def test_country_only_where_a_national_provider_is():
    assert registry.country_at(9.0, 42.0) == "FR"
    assert registry.country_at(25.7, 62.2) is None  # OSM covers it, but OSM has no country


def test_covers_checks_envelope_and_crs():
    ign = registry.get("terrain", "ign_lidarhd")
    corsica = Area("t", "t", 8.9, 41.9, 9.1, 42.1, "EPSG:2154", 1.0)
    assert ign.covers(corsica)
    assert not ign.covers(Area("t", "t", 8.9, 41.9, 9.1, 42.1, "EPSG:32632", 1.0))  # IGN serves Lambert-93 only
    assert not ign.covers(Area("t", "t", 25.6, 62.1, 25.8, 62.3, "EPSG:2154", 1.0))
    assert registry.select("roads", Area("t", "t", 25.6, 62.1, 25.8, 62.3, "EPSG:32635", 1.0)).info.id == "overpass"


def test_module_file():
    assert (
        registry.module_file(registry.get("pointcloud", "ign_lidarhd_copc")) == "sources/pointcloud/ign_lidarhd_copc.py"
    )


def test_every_terrain_provider_states_its_models_cell_size():
    from acr_map_generator.process.corridor import FINE_RES, coarse_note

    infos = {p.info.id: p.info for p in registry.providers("terrain")}
    assert infos and all(i.res > 0 for i in infos.values()), {k: i.res for k, i in infos.items()}
    assert coarse_note(infos["ign_lidarhd"], FINE_RES) is None  # 50 cm: the corridor is the model itself
    assert "30 m model" in coarse_note(infos["copernicus_dem30"], FINE_RES)  # interpolated 60 times finer: said so
