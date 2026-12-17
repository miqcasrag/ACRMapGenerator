"""Estonia: its own 1 m elevation before Copernicus; the map sheets a point is on (no network)."""

from acr_map_generator.core import registry
from acr_map_generator.core.area import Area
from acr_map_generator.sources.terrain import estonia_maaruum as ee


def test_the_sheet_a_point_is_on():
    # south-west corners (km) of 1:10 000 sheets, as the board's files give them
    corners = {
        "54752": (655, 6470), "54751": (650, 6470), "54753": (650, 6475), "54754": (655, 6475),
        "54741": (640, 6470), "54761": (660, 6470), "54652": (655, 6460), "54852": (655, 6480),
        "53752": (555, 6470), "64752": (655, 6570), "54712": (615, 6470), "54792": (695, 6470),
        "44744": (645, 6375),
    }  # fmt: skip
    for sheet, (e, n) in corners.items():
        assert ee.sheet_10k(e * 1000 + 2500, n * 1000 + 2500) == sheet
        assert ee.sheet_10k(e * 1000, n * 1000) == sheet  # the corner belongs to the sheet
    assert ee.sheet_2k(641_500, 6_618_500) == "618641"
    assert ee.sheet_2k(375_000, 6_433_999) == "433375"


def test_the_sheets_over_a_box():
    assert ee.sheets_over((654_000, 6_474_000, 656_000, 6_476_000), 5_000, ee.sheet_10k) == [
        "54751", "54752", "54753", "54754",
    ]  # fmt: skip
    assert ee.sheets_over((641_100, 6_618_100, 641_900, 6_618_900), 1_000, ee.sheet_2k) == ["618641"]


def test_estonia_uses_its_own_elevation():
    otepaa = Area("e", "e", 26.45, 58.0, 26.5, 58.05, "EPSG:3301", 1.0)
    assert registry.select("terrain", otepaa).info.id == "ee_maaruum_dtm"
    assert registry.select("canopy", otepaa).info.id == "ee_maaruum_ndsm"
    riga = Area("l", "l", 24.0, 56.9, 24.1, 57.0, "EPSG:3059", 1.0)  # Latvia: none of its own yet
    assert registry.select("terrain", riga).info.id == "copernicus_dem30"
    assert "{date}" in registry.get("terrain", "ee_maaruum_dtm").info.attribution  # the licence asks for it


def test_the_newest_flight_of_a_sheet():
    from acr_map_generator.sources.pointcloud.estonia_maaruum import newest

    assert newest(["451659_2019_tava.laz", "451659_2023_tava.laz", "451659_2021_mets.laz"]) == "451659_2023_tava.laz"
    assert newest(["470655_2023_tava.laz", "470655_2023_madal.laz", "470655_2024_mets.laz"]) == "470655_2023_madal.laz"
    assert newest(["470655_2024_mets.laz"]) is None
