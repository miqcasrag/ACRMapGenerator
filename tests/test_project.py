"""Projects (0.3.0): one folder per location, found in the projects folder or remembered; 0.2.0 work moved in."""

import json
import os
import re
import shutil
import tomllib

import pytest
from conftest import EXAMPLE, make_project

from acr_map_generator.core import migrate, paths
from acr_map_generator.core import stage as stage_mod


def test_stages_are_folders_of_a_project(tmp_path):
    p = make_project(tmp_path / "projects" / "lozere")
    (p / "ss1").mkdir()
    shutil.copy(EXAMPLE / "ss1" / "ss1.toml", p / "ss1" / "ss1.toml")
    shutil.copy(EXAMPLE / "ss1" / "ss1.route.geojson", p / "ss1" / "ss1.route.geojson")
    (p / "ss2").mkdir()  # no stage file: not a stage
    (p / "_cache").mkdir()
    (tmp_path / "projects" / "not_a_project" / "ss1").mkdir(parents=True)  # no project file
    assert stage_mod.stage_files() == {"lozere_ss1": p / "ss1" / "ss1.toml"}
    st = stage_mod.load_stage("lozere_ss1")
    assert st.area.data_dir == p / "ss1" / "build"
    assert stage_mod.ir_dir(st, "lozere_ss1") == p / "ss1" / "stage_ir" / "lozere_ss1"
    assert stage_mod.stage_file_for("lozere_ss9") == p / "ss9" / "ss9.toml"  # a new stage of the project


def test_a_project_elsewhere_is_remembered(tmp_path):
    p = make_project(tmp_path / "usb" / "corsica")
    (p / "ss8").mkdir()
    shutil.copy(EXAMPLE / "ss1" / "ss1.toml", p / "ss8" / "ss8.toml")
    assert stage_mod.stage_files() == {}
    paths.remember_project(p)
    assert stage_mod.stage_files() == {"corsica_ss8": p / "ss8" / "ss8.toml"}
    assert stage_mod.project_dir("corsica") == p
    stage_mod.move_location("corsica", "corse")  # renamed where it is, and still remembered
    assert (tmp_path / "usb" / "corse" / "corse.acrmg").is_file() and stage_mod.project_dir(
        "corse"
    ).parent.name == "usb"


def test_the_last_opened_project_comes_first(tmp_path):
    a, b, c = (make_project(tmp_path / "projects" / n) for n in ("alpes", "corse", "vosges"))
    elsewhere = make_project(tmp_path / "usb" / "baltic")
    paths.remember_project(elsewhere)
    assert stage_mod.recent_projects() == [a, elsewhere, b, c]  # never opened: by name
    paths.mark_opened(c, 1_000)
    paths.mark_opened(elsewhere, 2_000)
    assert stage_mod.recent_projects() == [elsewhere, c, a, b]
    stage_mod.move_location("baltic", "latvia")  # renamed: still remembered, still last opened
    assert stage_mod.recent_projects()[0] == tmp_path / "usb" / "latvia"


def test_new_stage_makes_the_project(tmp_path):
    f = stage_mod.new_stage("ardeche_ss1", "ardeche")
    assert f == tmp_path / "projects" / "ardeche" / "ss1" / "ss1.toml" and f.is_file()
    raw = tomllib.loads((f.parent.parent / "ardeche.acrmg").read_text(encoding="utf-8"))
    assert raw["schema"] == "acrmg/project" and raw["app_version"] == paths.app_version()


def test_app_version_is_stamped(tmp_path):
    p = make_project(tmp_path / "projects" / "x")
    f = p / "x.acrmg"
    f.write_text(re.sub(r"(?m)^app_version = .*\n", "", f.read_text(encoding="utf-8")), encoding="utf-8")
    assert stage_mod.project_app_version(p) == ""  # a 0.2.0 location.toml has none
    stage_mod.stamp_app_version(p)
    text = (p / "x.acrmg").read_text(encoding="utf-8")
    assert text.count("app_version") == 1 and stage_mod.project_app_version(p) == paths.app_version()
    stage_mod.stamp_app_version(p)  # again: the same one line
    assert (p / "x.acrmg").read_text(encoding="utf-8") == text


def _legacy(root):
    """A 0.2.0 source tree: one location with two stages, their data, roads for drawing, Stage IRs."""
    loc = root / "locations" / "la_fauge"
    loc.mkdir(parents=True)
    old = (EXAMPLE / "la_fauge.acrmg").read_text(encoding="utf-8").replace("acrmg/project", "acrmg/location")
    (loc / "location.toml").write_text(re.sub(r"(?m)^app_version = .*\n", "", old), encoding="utf-8")
    for s in ("ss1", "ss2"):
        shutil.copy(EXAMPLE / s / f"{s}.toml", loc / f"{s}.toml")
    (loc / "ss2.pacenotes.json").write_text("{}", encoding="utf-8")
    (loc / "ss2.pacenotes.~draft.json").write_text("{}", encoding="utf-8")
    (loc / "la_fauge.acrmg.kml").write_text("<kml/>", encoding="utf-8")
    (loc / "logo.png").write_bytes(b"png")
    for s in ("ss1", "ss2"):
        d = root / "data" / f"la_fauge_{s}"
        (d / "terrain").mkdir(parents=True)
        (d / "terrain" / "t.tif").write_bytes(b"x" * 100)
        manifest = {
            "area": f"la_fauge_{s}",
            "layers": {"stage_ir": {"file": f"../../out/la_fauge/stage_ir/la_fauge_{s}/stage.json"}},
        }
        (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        ir = root / "out" / "la_fauge" / "stage_ir" / f"la_fauge_{s}"
        ir.mkdir(parents=True)
        (ir / "stage.json").write_text("{}", encoding="utf-8")
    os.utime(root / "data" / "la_fauge_ss1" / "terrain" / "t.tif", (1_000_000_000, 1_000_000_000))
    (root / "data" / "la_fauge_draw" / "import").mkdir(parents=True)
    (root / "data" / "la_fauge_draw" / "import" / "overpass.geojson").write_text("{}", encoding="utf-8")
    (root / "data" / "codriver" / "voice03").mkdir(parents=True)
    (root / "data" / "codriver" / "voice03" / "a.ogg").write_bytes(b"ogg")
    (root / "locations" / "_template.toml").write_text("", encoding="utf-8")  # the tree's own: stays
    return loc


def test_legacy_work_moves_into_a_project(tmp_path):
    root = tmp_path / "tree"
    _legacy(root)
    log = []
    made = migrate.migrate_all(root, log=log.append)
    p = tmp_path / "projects" / "la_fauge"
    assert made == [p], log
    assert stage_mod.stage_files() == {f"la_fauge_{s}": p / s / f"{s}.toml" for s in ("ss1", "ss2")}
    raw = tomllib.loads((p / "la_fauge.acrmg").read_text(encoding="utf-8"))
    assert raw["schema"] == "acrmg/project" and raw["location"]["id"] == "la_fauge" and "app_version" in raw
    assert (p / "la_fauge.acrmg.kml").is_file() and (p / "logo.png").is_file()
    assert (p / "ss2" / "ss2.pacenotes.json").is_file() and (p / "ss2" / "ss2.pacenotes.~draft.json").is_file()
    assert (p / "ss1" / "build" / "terrain" / "t.tif").stat().st_mtime == 1_000_000_000  # times kept
    assert (p / "_cache" / "draw" / "import" / "overpass.geojson").is_file()
    assert (p / "ss2" / "stage_ir" / "la_fauge_ss2" / "stage.json").is_file()
    m = json.loads((p / "ss1" / "build" / "manifest.json").read_text(encoding="utf-8"))
    assert m["layers"]["stage_ir"]["file"] == "../stage_ir/la_fauge_ss1/stage.json"
    build = stage_mod.build_dir(p / "ss1" / "ss1.toml")
    assert (build / m["layers"]["stage_ir"]["file"]).is_file()  # the manifest finds the IR
    assert (paths.app_data_dir() / "codriver" / "voice03" / "a.ogg").is_file()
    # the old folders are gone; the tree's own files stay
    assert not (root / "locations" / "la_fauge").exists() and not (root / "out" / "la_fauge").exists()
    assert sorted(p.name for p in (root / "data").iterdir()) == []
    assert (root / "locations" / "_template.toml").is_file()
    assert not migrate.needed(root)


def test_a_failed_copy_leaves_the_old_work(tmp_path, monkeypatch):
    root = tmp_path / "tree"
    _legacy(root)
    real = migrate._copy

    def failing(src, dst):
        if src.name == "terrain":
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(migrate, "_copy", failing)
    log = []
    assert migrate.migrate_all(root, log=log.append) == []
    assert any("not moved" in line for line in log)
    assert (root / "locations" / "la_fauge" / "ss1.toml").is_file() and (root / "data" / "la_fauge_ss1").is_dir()
    assert not (tmp_path / "projects" / "la_fauge").exists()
    assert [p.name for p in (tmp_path / "projects").iterdir()] == []  # nothing half-made left


def test_an_existing_project_is_left_alone(tmp_path):
    root = tmp_path / "tree"
    _legacy(root)
    make_project(tmp_path / "projects" / "la_fauge")
    log = []
    assert migrate.migrate_all(root, log=log.append) == []
    assert (root / "locations" / "la_fauge").is_dir() and any("there already" in line for line in log)


@pytest.mark.skipif(os.name != "nt", reason="junctions are Windows'")
def test_a_linked_location_is_unlinked_not_emptied(tmp_path):
    import subprocess

    root = tmp_path / "tree"
    loc = _legacy(root)
    real = tmp_path / "notes" / "la_fauge"
    real.parent.mkdir()
    loc.rename(real)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(loc), str(real)], check=True, capture_output=True)
    assert migrate.migrate_all(root, log=lambda s: None) == [tmp_path / "projects" / "la_fauge"]
    assert not loc.exists() and (real / "ss1.toml").is_file()  # the link went, what it pointed at stayed


def test_view_images_follow_the_build_record_not_file_times(example_location):
    from acr_map_generator import builds
    from acr_map_generator.core import manifest

    example_location()
    st = stage_mod.load_stage("x_t")
    src = st.area.data_dir / "canopy" / "c.tif"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"tif")
    m = manifest.load(st.area)
    m["steps"] = {"canopy": {"fingerprint": "aaa", "built_at": "2026-12-01T10:00:00+00:00"}}
    manifest.save(st.area, m)

    v = builds.view_cache.Viewer(st, "canopy")
    png = v.dir / "cv_0_0.png"
    assert not v.current(png, src)
    png.write_bytes(b"png")
    v.made(png)
    v.save()
    os.utime(src, (2_000_000_000, 2_000_000_000))  # copied: the source looks newer than the image
    assert builds.view_cache.Viewer(st, "canopy").current(png, src)  # still made from the same build
    m["steps"]["canopy"]["built_at"] = "2026-12-03T10:00:00+00:00"  # built again
    manifest.save(st.area, m)
    assert not builds.view_cache.Viewer(st, "canopy").current(png, src)


def test_the_roads_cache_age_is_recorded(tmp_path):
    import time

    from acr_map_generator.core import fetched
    from acr_map_generator.core.area import Area
    from acr_map_generator.process import route_import

    class Provider:
        class info:
            id, title = "overpass", "OSM"

        fetches = 0

        def fetch(self, area, out_dir):
            Provider.fetches += 1
            p = out_dir / "overpass.geojson"
            p.write_text('{"features": []}', encoding="utf-8")
            return p

    p = make_project(tmp_path / "projects" / "x")
    area = Area("x_t", "x_t", 3.0, 44.0, 3.1, 44.1, "EPSG:2154", 1.0, root=p / "t" / "build")
    route_import._cached_roads(Provider(), area, log=lambda s: None)
    cached = p / "t" / "build" / "import" / "overpass.geojson"
    os.utime(cached, (1_000_000_000, 1_000_000_000))  # copied long ago: the file's time says nothing
    route_import._cached_roads(Provider(), area, log=lambda s: None)
    assert Provider.fetches == 1  # fetched minutes ago, by the record
    record = p / ".manifest.json"  # one record file for the whole project
    data = json.loads(record.read_text(encoding="utf-8"))
    assert list(data["fetched"]) == ["t/build/import/overpass"]
    rec = data["fetched"]["t/build/import/overpass"]
    fetched.put(p / "t" / "build" / "import", "overpass", rec["request"], time.time() - 30 * 86400)
    route_import._cached_roads(Provider(), area, log=lambda s: None)
    assert Provider.fetches == 2  # a month old: fetched again
    assert not list(p.rglob("*.request.json"))


def test_a_0_2_0_roads_request_moves_into_the_record(tmp_path):
    from acr_map_generator.core import fetched
    from acr_map_generator.core.area import Area
    from acr_map_generator.process import route_import

    p = make_project(tmp_path / "projects" / "x")
    area = Area("x_draw", "x_draw", 3.0, 44.0, 3.1, 44.1, "EPSG:2154", 1.0, root=p / "_cache" / "draw")
    d = area.kind_dir("import")
    (d / "overpass.geojson").write_text('{"features": [1]}', encoding="utf-8")
    request = {"bbox": [3.0, 44.0, 3.1, 44.1], "crs": "EPSG:2154", "params": {}}
    (d / "overpass.request.json").write_text(json.dumps(request), encoding="utf-8")

    class Provider:
        class info:
            id, title = "overpass", "OSM"

        def fetch(self, area, out_dir):
            raise AssertionError("fetched: the cache was not reused")

    assert route_import._cached_roads(Provider(), area, log=lambda s: None) == [1]
    assert not (d / "overpass.request.json").exists()
    assert fetched.get(d, "overpass")["request"] == request


def test_a_new_project_opens_empty_and_takes_a_stage(tmp_path):
    from acr_map_generator.gui.api import Api

    api = Api()
    info = api.new_project("Ardèche", "fr")
    p = tmp_path / "projects" / "ardeche"
    assert info["stages"] == [] and info["location"]["id"] == "ardeche" and info["warnings"] == []
    raw = tomllib.loads((p / "ardeche.acrmg").read_text(encoding="utf-8"))
    assert raw["location"] == {"id": "ardeche", "name": "Ardèche", "country": "FR"}
    assert info["file"] == str(p / "ardeche.acrmg") and info["saved"]
    assert "error" in api.new_project("Ardeche", "FR")  # the same id
    assert "error" in api.new_project("x", "France")


def test_opening_a_project_file_or_folder(tmp_path):
    from acr_map_generator.gui.api import Api

    p = make_project(tmp_path / "usb" / "x")  # no stage yet
    for given in (p / "x.acrmg", p):
        info = Api().open_file(str(given))
        assert info["file"] == str(p / "x.acrmg") and info["stages"] == []
    assert p in paths.remembered_projects()  # outside the projects folder: remembered
    assert "error" in Api().open_file(str(tmp_path / "usb"))  # not a project


def test_project_warnings(tmp_path, monkeypatch):
    p = make_project(tmp_path / "projects" / "x")
    stage_mod.stamp_app_version(p)
    assert stage_mod.project_warnings(p) == []
    text = (p / "x.acrmg").read_text(encoding="utf-8").replace(paths.app_version(), "99.0.0")
    (p / "x.acrmg").write_text(text, encoding="utf-8")
    assert ["99.0.0" in w for w in stage_mod.project_warnings(p)] == [True]
    monkeypatch.setenv("OneDrive", str(tmp_path))
    assert len(stage_mod.project_warnings(p)) == 2


def _with_build(p):
    (p / "s" / "build" / "terrain").mkdir(parents=True)
    (p / "s" / "build" / "terrain" / "t.tif").write_bytes(b"x" * 1000)
    return p


def test_a_new_work_folder_asks_then_moves_the_projects_into_its_projects_folder(tmp_path):
    from acr_map_generator.gui.api import Api

    old = _with_build(make_project(tmp_path / "projects" / "x"))
    usb = make_project(tmp_path / "usb" / "u")
    paths.remember_project(usb)
    api = Api()
    r = api.set_work_dir(str(tmp_path / "new"))
    assert r["ask"]["projects"] == ["x"] and r["ask"]["bytes"] >= 1000  # the remembered one elsewhere is not asked
    assert stage_mod.PROJECTS_DIR == tmp_path / "projects" and old.is_dir()  # nothing changed yet
    paths.mark_opened(old, 5_000)
    r = api.set_work_dir(str(tmp_path / "new"), "move")
    new = tmp_path / "new" / "Projects" / "x"
    assert r["moved"] == ["x"] and not old.exists() and (new / "s" / "build" / "terrain" / "t.tif").is_file()
    assert stage_mod.project_dirs() == [new, usb] and paths.opened_at(new) == 5_000
    assert api.set_work_dir(None)["ask"]["projects"] == ["x"]  # back to the default: asked again


def test_a_copy_leaves_the_old_folder_as_it_was(tmp_path):
    from acr_map_generator.gui.api import Api

    old = _with_build(make_project(tmp_path / "projects" / "x"))
    r = Api().set_work_dir(str(tmp_path / "new"), "copy")
    assert r["moved"] == ["x"] and (old / "s" / "build" / "terrain" / "t.tif").is_file()
    assert stage_mod.project_dirs() == [tmp_path / "new" / "Projects" / "x"]  # only the copies are listed


def test_a_failed_copy_changes_nothing(tmp_path, monkeypatch):
    from acr_map_generator.core import relocate
    from acr_map_generator.gui.api import Api

    a = _with_build(make_project(tmp_path / "projects" / "a"))
    b = make_project(tmp_path / "projects" / "b")
    real = relocate._copy

    def failing(src, dst):
        if src.name == "b":
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(relocate, "_copy", failing)
    monkeypatch.setattr(relocate, "same_drive", lambda x, y: False)  # copied, as to another drive
    assert "disk full" in Api().set_work_dir(str(tmp_path / "new"), "move")["error"]
    assert a.is_dir() and b.is_dir() and stage_mod.PROJECTS_DIR == tmp_path / "projects"
    assert list((tmp_path / "new" / "Projects").iterdir()) == []  # nothing half-made left


def test_a_name_taken_in_the_new_folder_stays(tmp_path):
    from acr_map_generator.gui.api import Api

    old = make_project(tmp_path / "projects" / "x")
    make_project(tmp_path / "new" / "Projects" / "x")
    r = Api().set_work_dir(str(tmp_path / "new"), "move")
    assert r["moved"] == [] and "there already" in r["notes"][0] and old.is_dir()
    # listed: the new folder's x (one name, one project); the old one is left where it is, as the note says
    assert stage_mod.project_dirs() == [tmp_path / "new" / "Projects" / "x"]


def test_the_download_record_is_hidden(tmp_path):
    from acr_map_generator.core import fetched

    p = make_project(tmp_path / "projects" / "x")
    d = p / "_cache" / "draw" / "import"
    d.mkdir(parents=True)
    fetched.put(d, "overpass", {"a": 1})
    fetched.put(d, "overpass", {"a": 2})  # written again over the hidden file
    assert fetched.get(d, "overpass")["request"] == {"a": 2}
    if os.name == "nt":
        assert (p / ".manifest.json").stat().st_file_attributes & 0x2


def test_a_project_folder_copied_by_hand_is_its_own(tmp_path):
    # the folder decides the project: a copy opens and saves itself, never the one it was copied from
    from acr_map_generator.gui.api import Api

    projects = tmp_path / "projects"
    shutil.copytree(EXAMPLE, projects / "la_fauge")
    copy = projects / "la_fauge_test"
    shutil.copytree(EXAMPLE, copy)
    (copy / "la_fauge.acrmg").rename(copy / "la_fauge_test.acrmg")
    before = (projects / "la_fauge" / "la_fauge.acrmg").read_text(encoding="utf-8")
    api = Api()
    info = api.open_file(str(copy))
    assert info["file"] == str(copy / "la_fauge_test.acrmg") and "opened_instead_of" not in info
    assert {s["stage_id"] for s in info["stages"]} >= {"la_fauge_test_ss1"}
    api._session.save()
    raw = tomllib.loads((copy / "la_fauge_test.acrmg").read_text(encoding="utf-8"))
    assert raw["location"]["id"] == "la_fauge_test"
    assert (projects / "la_fauge" / "la_fauge.acrmg").read_text(encoding="utf-8") == before


def _old_layout(tmp_path, monkeypatch):
    """The app's folder as before 0.5.0: projects at its top, the default projects folder (Projects/) in use."""
    monkeypatch.setattr(paths, "app_folder", lambda: tmp_path / "app")
    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", paths.projects_dir())
    return make_project(tmp_path / "app" / "a"), make_project(tmp_path / "app" / "Projects" / "b")


def test_projects_left_where_they_went_before_0_5_are_listed_and_moving_them_is_asked_once(tmp_path, monkeypatch):
    from acr_map_generator.gui.api import Api

    old, new = _old_layout(tmp_path, monkeypatch)
    (tmp_path / "app" / "not a project").mkdir()
    assert stage_mod.project_dirs() == [new, old]
    api = Api(str(old / "a.acrmg"))
    assert api.old_projects()["projects"] == ["a"]
    r = api.move_old_projects(True)
    moved = tmp_path / "app" / "Projects" / "a"
    assert r["moved"] == ["a"] and not old.exists() and stage_mod.is_project(moved)
    assert r["initial_file"] == str(moved / "a.acrmg")  # the file given on the command line follows
    assert stage_mod.project_dirs() == [moved, new] and api.old_projects() is None


def test_old_projects_left_where_they_are_stay_listed_and_are_not_asked_about_again(tmp_path, monkeypatch):
    from acr_map_generator.gui.api import Api

    old, new = _old_layout(tmp_path, monkeypatch)
    api = Api()
    assert api.move_old_projects(False)["moved"] == [] and old.is_dir()
    assert api.old_projects() is None and stage_mod.project_dirs() == [new, old]


def test_the_projects_folder_before_0_5_is_read_as_the_work_folder(tmp_path):
    paths.save_settings({"projects_dir": str(tmp_path / "mine")})
    assert paths.work_dir() == tmp_path / "mine" and paths.projects_dir() == tmp_path / "mine" / "Projects"


def test_a_new_work_folder_takes_the_old_projects_too(tmp_path, monkeypatch):
    from acr_map_generator.gui.api import Api

    old, new = _old_layout(tmp_path, monkeypatch)
    r = Api().set_work_dir(str(tmp_path / "d"), "move")
    assert sorted(r["moved"]) == ["a", "b"] and r["work_dir"] == str(tmp_path / "d")
    assert stage_mod.project_dirs() == [tmp_path / "d" / "Projects" / "a", tmp_path / "d" / "Projects" / "b"]
    assert paths.load_settings()["work_dir"] == str(tmp_path / "d")
