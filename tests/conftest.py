import shutil
from pathlib import Path

import pytest

# A fixed copy of the La Fauge example as it was (three stages), so that the tests do not follow examples/la_fauge.zip.
EXAMPLE = Path(__file__).resolve().parent / "fixtures" / "la_fauge"


@pytest.fixture(autouse=True)
def _own_projects(tmp_path, monkeypatch):
    """Every test works in its own projects folder and app data (tmp_path), never in the user's, and with no builder
    work folder chosen unless it sets one (not the ACRXS_WORK of the PC running the tests)."""
    from acr_map_generator.core import stage as stage_mod

    monkeypatch.setenv("ACRMG_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ACRXS_WORK", raising=False)
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path / "projects")


def make_project(folder: Path, location_toml: Path | None = None) -> Path:
    """A project folder with its project file (the example's, or the given file)."""
    folder.mkdir(parents=True, exist_ok=True)
    text = (location_toml or EXAMPLE / "la_fauge.acrmg").read_text(encoding="utf-8")
    (folder / f"{folder.name}.acrmg").write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def example_location(tmp_path):
    """A project x in the projects folder holding a copy of an example stage as its stage t (stage id x_t):
    make(stage="ss1") returns the stage folder, x/t/ (t.toml, its route file t.route.geojson and its pacenote files
    are there)."""

    def make(stage: str = "ss1") -> Path:
        folder = make_project(tmp_path / "projects" / "x") / "t"
        folder.mkdir(exist_ok=True)
        shutil.copy(EXAMPLE / stage / f"{stage}.toml", folder / "t.toml")
        shutil.copy(EXAMPLE / stage / f"{stage}.route.geojson", folder / "t.route.geojson")
        return folder

    return make
