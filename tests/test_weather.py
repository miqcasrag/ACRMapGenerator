"""The game region a project's stages draw their weather from (weather.py): auto by the climate, kept in the project
file's [location]."""

import pytest

from acr_map_generator import weather
from acr_map_generator.core import stage as stage_mod


@pytest.mark.parametrize(
    ("country", "region"),
    [("ES", "Greece"), ("GR", "Greece"), ("FR", "Alsace"), ("DE", "Alsace"), ("GB", "Wales"), ("EE", "Sweden"),
     ("FI", "Sweden"), (None, "Greece"), ("es", "Greece")],
)  # fmt: skip
def test_auto_goes_by_the_climate(country, region):
    assert weather.auto_region(country) == region


def test_the_region_of_a_location():
    assert weather.region({"country": "ES"}) == "Greece"
    assert weather.region({"country": "ES", "weather": "auto"}) == "Greece"
    assert weather.region({"country": "ES", "weather": "MonteCarlo"}) == "MonteCarlo"
    with pytest.raises(ValueError, match="Mars"):
        weather.region({"weather": "Mars"})


def test_every_region_adds_up_to_the_whole():
    for r in weather.REGIONS.values():
        assert sum(r[k] for k in ("clear", "clouds", "rain", "fog", "snow")) == pytest.approx(100, abs=0.2)
        assert r["temp"][0] < r["temp"][1]
    assert weather.REGIONS["Greece"]["snow"] == 0  # the only region where it never snows


def test_the_choice_is_kept_in_the_project_file(tmp_path):
    project = tmp_path / "perafort"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text(stage_mod.location_text({"id": "perafort", "name": "Perafort", "country": "ES"}), encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    assert weather.read(project) == "auto"
    assert weather.write(project, "Sweden")
    assert weather.read(project) == "Sweden"
    assert weather.write(project, "Greece")
    assert weather.read(project) == "Greece"
    assert f.read_text(encoding="utf-8").count("weather = ") == 1
    assert not weather.write(project, "Greece")  # no change
    loc = stage_mod.read_location(project)
    assert stage_mod.LocationInfo(**loc).weather == "Greece"  # the stage files' [location] takes it
    assert weather.write(project, "auto")
    assert f.read_text(encoding="utf-8") == before  # auto: the key goes
    with pytest.raises(ValueError):
        weather.write(project, "Mars")


def test_the_choice_goes_into_location_with_more_tables_after(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    f = stage_mod.location_file(project)
    f.write_text('[location]\nid = "p"\nname = "P"\n\n[author]\nname = "A"\n', encoding="utf-8")
    weather.write(project, "Alsace")
    text = f.read_text(encoding="utf-8")
    assert text.index("weather = ") < text.index("[author]")
    assert weather.read(project) == "Alsace"
    assert stage_mod.read_location_author(project) == {"name": "A"}


def test_the_builder_knows_the_same_regions():
    """weather.REGIONS, the builder's Weather.cs and gen-ir-spec.ps1's -Weather list the same regions."""
    import re
    from pathlib import Path

    builder = Path(__file__).resolve().parents[1] / "builder"
    cs = (builder / "tools/acr-additive/Weather.cs").read_text(encoding="utf-8")
    assert set(re.findall(r'\["(\w+)"\] = \("', cs)) == set(weather.REGIONS)
    ps = (builder / "scripts/gen-ir-spec.ps1").read_text(encoding="utf-8")
    valid = re.search(r"\[ValidateSet\(([^)]*)\)\]\s*\[string\]\$Weather", ps).group(1)
    assert set(re.findall(r"'(\w+)'", valid)) == set(weather.REGIONS)
    assert weather.TEMPLATE in weather.REGIONS


def test_a_choice_edited_by_hand_does_not_stop_the_app():
    got = weather.info({"country": "ES", "weather": "Mars"})
    assert got["region"] == "Greece" and "Mars" in got["error"]
    assert weather.info({"country": "ES"})["error"] is None
