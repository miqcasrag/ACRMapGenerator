"""Export this project (Settings; core/pack.py): the zip holds what the author made, not what Fetch and Build get again."""

import tomllib
import zipfile

import pytest

from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.pack import pack_project

AUTHOR = {"name": "Someone", "email": "someone@example.org", "url": "https://example.org"}


def _project(tmp_path):
    p = tmp_path / "projects" / "la_test"
    stage_mod.write_location(p, {"id": "la_test", "name": "La Test", "country": "FR"}, AUTHOR)
    (p / ".manifest.json").write_text("{}", encoding="utf-8")
    for d in ("_cache/lidar", "_cache/draw/import", "ss1/build/terrain", "ss1/stage_ir/la_test_ss1"):
        (p / d).mkdir(parents=True)
        (p / d / "data.bin").write_bytes(b"\0" * 64)
    (p / "ss1" / "ss1.toml").write_text(
        '[source]\nfile = "x.kml"\nauthor = "Someone"\nauthor_email = "someone@example.org"\n'
        'author_url = "https://example.org"\n\n[terrain]\nresolution_m = 1\n',
        encoding="utf-8",
    )
    (p / "ss1" / "ss1.route.geojson").write_text("{}", encoding="utf-8")
    (p / "ss1" / "ss1.pacenotes.json").write_text("[]", encoding="utf-8")
    (p / "ss1" / "ss1.pacenotes.~draft.json").write_text("[]", encoding="utf-8")
    (p / "ss1" / "ss1.pacenotes.fast.json").write_text("[]", encoding="utf-8")  # a version an earlier app kept
    (p / "la_test.acrmg.kml.bak-20261204").write_text("<kml/>", encoding="utf-8")
    (p / "logo.png").write_bytes(b"png")
    return p


def test_the_zip_leaves_out_downloads_and_builds(tmp_path):
    p = _project(tmp_path)
    r = pack_project(p, tmp_path / "out.zip")
    with zipfile.ZipFile(r["path"]) as z:
        names = sorted(z.namelist())
    assert names == [
        "la_test/la_test.acrmg",
        "la_test/logo.png",
        "la_test/ss1/ss1.pacenotes.json",
        "la_test/ss1/ss1.route.geojson",
        "la_test/ss1/ss1.toml",
    ]
    assert sorted(r["left_out"]) == [
        ".manifest.json",
        "_cache/",
        "la_test.acrmg.kml.bak-20261204",
        "ss1/build/",
        "ss1/ss1.pacenotes.fast.json",
        "ss1/ss1.pacenotes.~draft.json",
        "ss1/stage_ir/",
    ]
    assert len(r["files"]) == 5 and r["bytes"] > 0
    assert not (tmp_path / "out.zip.part").exists()


def test_who_made_it_always_goes_with_it(tmp_path):
    p = _project(tmp_path)
    with zipfile.ZipFile(pack_project(p, tmp_path / "with.zip")["path"]) as z:
        project = tomllib.loads(z.read("la_test/la_test.acrmg").decode())
        stage = tomllib.loads(z.read("la_test/ss1/ss1.toml").decode())
    assert project["author"]["email"] == AUTHOR["email"]
    assert stage["source"]["author"] == "Someone" and stage["source"]["author_email"] == AUTHOR["email"]


def test_a_folder_that_is_not_a_project(tmp_path):
    with pytest.raises(ValueError, match="not a project"):
        pack_project(tmp_path, tmp_path / "x.zip")
