"""The point cloud cache: one per project (<project>/_cache/lidar/), shared by its stages; a stage's own from before is
moved in (core.stage.pointcloud_cache)."""

from __future__ import annotations

import json

from acr_map_generator.core import fetched
from acr_map_generator.core.area import Area
from acr_map_generator.core.stage import DRAW, LIDAR, pointcloud_cache, project_cache, write_location


def _area(root):
    return Area("a", "a", 1.0, 41.0, 1.1, 41.1, "EPSG:25831", 1.0, root=root)


def test_stages_of_a_project_share_one_cache(tmp_path):
    a = pointcloud_cache(_area(tmp_path / "proj" / "ss1" / "build"))
    b = pointcloud_cache(_area(tmp_path / "proj" / "ss2" / "build"))
    assert a == b == tmp_path / "proj" / "_cache" / "lidar"
    assert pointcloud_cache(_area(tmp_path / "proj" / "_draw")) == tmp_path / "proj" / "_draw" / "pointcloud" / "cache"


def test_a_stages_own_cache_is_moved_in(tmp_path):
    shared = tmp_path / "proj" / "_cache" / "lidar"
    shared.mkdir(parents=True)
    (shared / "both.laz").write_bytes(b"s" * 100)
    (shared / "cut.laz.part").write_bytes(b"p" * 10)  # a download cut short, of a file the stage had whole
    old = tmp_path / "proj" / "ss1" / "build" / "pointcloud" / "cache"
    (old / "chunks").mkdir(parents=True)
    (old / "both.laz").write_bytes(b"o" * 100)  # the shared one has it: deleted
    (old / "cut.laz").write_bytes(b"c" * 50)
    (old / "half.laz.part").write_bytes(b"h" * 5)
    (old / "chunks" / "a.bin").write_bytes(b"b")
    (shared / "half.laz").write_bytes(b"w" * 40)  # whole in the shared one: the stage's part of it goes
    assert pointcloud_cache(_area(tmp_path / "proj" / "ss1" / "build")) == shared
    assert not old.exists()
    assert (shared / "both.laz").read_bytes() == b"s" * 100
    assert (shared / "cut.laz").read_bytes() == b"c" * 50 and not (shared / "cut.laz.part").exists()
    assert not (shared / "half.laz.part").exists()
    assert (shared / "chunks" / "a.bin").read_bytes() == b"b"


def _project(tmp_path):
    p = tmp_path / "proj"
    write_location(p, {"id": "proj", "name": "Proj", "country": "FR"}, {})
    return p


def test_an_older_projects_caches_move_into_cache_with_their_records(tmp_path):
    p = _project(tmp_path)
    (p / "_lidar" / "near").mkdir(parents=True)
    (p / "_lidar" / "tile.laz").write_bytes(b"l" * 100)
    (p / "_lidar" / "near" / "tile.npz").write_bytes(b"n" * 10)
    (p / "_draw" / "import").mkdir(parents=True)
    (p / "_draw" / "import" / "overpass.geojson").write_text("{}", encoding="utf-8")
    other = {"request": {"b": 1}, "fetched_at": 2}
    record = {"_draw/import/overpass": {"request": {"a": 1}, "fetched_at": 1}, "ss1/build/import/overpass": other}
    (p / ".manifest.json").write_text(json.dumps({"fetched": record}), encoding="utf-8")
    assert pointcloud_cache(_area(p / "ss1" / "build")) == p / "_cache" / "lidar"
    draw = project_cache(p, DRAW)
    assert not (p / "_lidar").exists() and not (p / "_draw").exists()
    assert (p / "_cache" / "lidar" / "tile.laz").read_bytes() == b"l" * 100
    assert (p / "_cache" / "lidar" / "near" / "tile.npz").read_bytes() == b"n" * 10
    assert (draw / "import" / "overpass.geojson").is_file()
    assert fetched.get(draw / "import", "overpass")["request"] == {"a": 1}  # still fetched: not downloaded again
    recs = json.loads((p / ".manifest.json").read_text(encoding="utf-8"))["fetched"]
    assert sorted(recs) == ["_cache/draw/import/overpass", "ss1/build/import/overpass"]
    assert recs["ss1/build/import/overpass"] == other


def test_both_layouts_are_merged_the_bigger_file_kept(tmp_path):
    p = _project(tmp_path)  # a copy made with an older app, opened where _cache/ is already
    new = p / "_cache" / "lidar"
    new.mkdir(parents=True)
    (new / "both.laz").write_bytes(b"s" * 40)  # cut short here
    (new / "only_new.laz").write_bytes(b"n")
    (p / "_lidar").mkdir()
    (p / "_lidar" / "both.laz").write_bytes(b"o" * 100)
    (p / "_lidar" / "only_old.laz").write_bytes(b"o")
    assert project_cache(p, LIDAR) == new
    assert not (p / "_lidar").exists()
    assert (new / "both.laz").read_bytes() == b"o" * 100
    assert sorted(f.name for f in new.iterdir()) == ["both.laz", "only_new.laz", "only_old.laz"]


def test_a_new_project_has_no_cache_until_one_is_used(tmp_path):
    p = _project(tmp_path)
    assert project_cache(p, DRAW) == p / "_cache" / "draw"
    assert not (p / "_cache").exists()  # the caller makes it when it writes


def test_a_project_opened_in_the_app_moves_its_caches(tmp_path, monkeypatch):
    import shutil

    from conftest import EXAMPLE as example

    from acr_map_generator.core.stage import PROJECTS_DIR, caches_moved_notice, project_route_file
    from acr_map_generator.session import Session

    p = PROJECTS_DIR / "la_fauge"
    shutil.copytree(example, p)
    (p / "_lidar").mkdir()
    (p / "_lidar" / "tile.laz").write_bytes(b"l")
    (p / "_draw").mkdir()
    s = Session(project_route_file(p))
    assert s.caches_moved == ["_lidar", "_draw"] and "_lidar/ and _draw/" in caches_moved_notice(s.caches_moved)
    assert Session(project_route_file(p)).caches_moved == []  # said once: the next time there is nothing to move
    assert not (p / "_lidar").exists() and not (p / "_draw").exists()
    assert (p / "_cache" / "lidar" / "tile.laz").is_file() and (p / "_cache" / "draw").is_dir()


def test_the_app_says_the_caches_moved_once_not_after_each_edit(tmp_path):
    """#266: the edits' and Save's answers carry the file's info too; the notice is in the opening one only."""
    import shutil

    from conftest import EXAMPLE as example

    from acr_map_generator.core.stage import PROJECTS_DIR
    from acr_map_generator.gui.api import Api

    p = PROJECTS_DIR / "la_fauge"
    shutil.copytree(example, p)
    (p / "_lidar").mkdir()
    api = Api()
    opened = api.open_file(str(p / "la_fauge.acrmg"))
    assert "_lidar/" in opened["notice"]
    assert api.edit_location(None, "Edited")["file"]["notice"] is None  # an edit
    assert api.save()["file"]["notice"] is None
