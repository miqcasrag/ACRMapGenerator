"""A stage's working CRS: the country's official CRS, else the terrain provider's, else UTM."""

import pytest
from pyproj import CRS

from acr_map_generator.core import crs
from acr_map_generator.process.route_import import default_crs

# A point inside each country of the table (lon, lat).
SAMPLES = {
    "AT": (14.5, 47.3),
    "BE": (5.5, 50.3),
    "CH": (7.5, 46.8),
    "CZ": (15.5, 49.8),
    "DE": (10.0, 50.5),
    "EE": (25.0, 58.7),
    "ES": (-3.7, 40.4),
    "FI": (25.7, 62.2),
    "FR": (3.1, 44.9),
    "GB": (-3.6, 52.4),
    "GR": (22.5, 38.6),
    "HR": (15.5, 45.5),
    "IE": (-8.0, 53.3),
    "IT": (11.0, 43.5),
    "LT": (24.0, 55.3),
    "LV": (24.5, 56.9),
    "NO": (10.7, 61.0),
    "NZ": (175.5, -39.0),
    "PL": (19.5, 52.0),
    "PT": (-8.0, 40.0),
    "SE": (15.0, 60.0),
    "SI": (14.8, 46.1),
}


def test_every_country_has_a_sample():
    assert set(SAMPLES) == set(crs.NATIONAL_CRS)


@pytest.mark.parametrize("country", sorted(SAMPLES))
def test_national_crs_is_a_metric_crs_of_that_country(country):
    lon, lat = SAMPLES[country]
    code = crs.national_crs(lon, lat, country)
    assert code is not None
    c = CRS.from_user_input(code)
    assert c.is_projected and c.axis_info[0].unit_name == "metre"


def test_country_crs_without_a_provider():
    assert crs.stage_crs(25.7, 62.2, "FI") == "EPSG:3067"  # no Finnish provider yet: still TM35FIN
    assert crs.stage_crs(25.7, 62.2) == "EPSG:32635"  # no country: UTM 35N
    assert crs.stage_crs(3.1, 44.9, "FR") == "EPSG:2154"
    assert crs.stage_crs(9.0, 42.0) == "EPSG:2154"  # Corsica, no country: the IGN provider's CRS


def test_etrs89_utm_by_zone():
    assert crs.stage_crs(1.5, 41.8, "ES") == "EPSG:25831"  # Catalunya
    assert crs.stage_crs(-3.7, 40.4, "ES") == "EPSG:25830"  # Madrid
    assert crs.stage_crs(-8.5, 42.9, "ES") == "EPSG:25829"  # Galicia


def test_outside_the_national_crs_area():
    assert crs.stage_crs(55.5, -21.1, "FR") == "EPSG:32740"  # La Réunion: not Lambert-93, UTM 40S
    assert crs.stage_crs(-15.6, 28.0, "ES") not in ("EPSG:25829", "EPSG:25830", "EPSG:25831")  # Canaries


def test_unknown_country_and_case():
    assert crs.stage_crs(-99.1, 19.4, "MX") == "EPSG:32614"
    assert crs.stage_crs(25.7, 62.2, "fi") == "EPSG:3067"


def test_route_import_default():
    assert default_crs(25.7, 62.2, "FI") == "EPSG:3067"
    assert default_crs(3.1, 44.9, "FR") == "EPSG:2154"
    assert default_crs(3.1, 44.9) == "EPSG:2154"


@pytest.mark.parametrize("doc", ["glossary.md", "glossary.ko.md"])
def test_glossary_table_follows_the_code(doc):
    """docs/glossary*.md list the same countries and EPSG codes as NATIONAL_CRS."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "docs" / doc).read_text(encoding="utf-8")
    rows = re.findall(r"^\| [^|]*\(([A-Z]{2})\) \| [^|]* \| ([\d, ]+) \|", text, re.MULTILINE)
    listed = {c: [f"EPSG:{n.strip()}" for n in codes.split(",")] for c, codes in rows}
    assert set(listed) == set(crs.NATIONAL_CRS)
    for country, entry in crs.NATIONAL_CRS.items():
        if entry == crs.ETRS89_UTM:
            assert all(code.startswith("EPSG:258") for code in listed[country]), country
        else:
            assert listed[country] == [entry], country
