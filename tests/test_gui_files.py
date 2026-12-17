"""The 3D view's local file server: registered folders only, under a token, with CORS for the page."""

import urllib.error
import urllib.request

import pytest

from acr_map_generator.gui.files import FileServer


def test_serves_registered_files_only(tmp_path):
    (tmp_path / "ir").mkdir()
    (tmp_path / "ir" / "stage.json").write_text("{}", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    fs = FileServer()
    try:
        base = fs.url(tmp_path / "ir")
        assert base.startswith("http://127.0.0.1:") and base.endswith("/")
        with urllib.request.urlopen(base + "stage.json") as r:
            assert r.read() == b"{}"
            assert r.headers["Access-Control-Allow-Origin"] == "*"
        assert fs.url(tmp_path / "ir") == base  # one token per folder
        for bad in (base + "../secret.txt", base + "..%2Fsecret.txt", base.rsplit("/", 2)[0] + "/nope/stage.json"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(bad)
        assert fs.file_url(tmp_path / "ir" / "stage.json") == base + "stage.json"
    finally:
        fs.close()


def test_clear_web_cache_keeps_settings(tmp_path):
    from acr_map_generator.gui.app import clear_web_cache

    d = tmp_path / "EBWebView" / "Default"
    for name in ("Cache", "Code Cache", "Local Storage"):
        (d / name).mkdir(parents=True)
        (d / name / "f").write_text("x", encoding="utf-8")
    clear_web_cache(tmp_path)
    assert not (d / "Cache").exists() and not (d / "Code Cache").exists()
    assert (d / "Local Storage" / "f").exists()
    clear_web_cache(tmp_path / "missing")  # no folder yet: nothing to do


def test_closing_asks_only_while_building_or_unsaved(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.gui import app

    monkeypatch.setattr(stage_mod, "PROJECTS_DIR", tmp_path)  # no pacenotes left unsaved there

    asked = []
    monkeypatch.setattr(app, "ask", lambda title, text: asked.append(text) or False)
    idle = SimpleNamespace(_job=None, _session=SimpleNamespace(edited=[]))
    assert app.confirm_close(idle) is True and not asked  # nothing to lose: closes
    building = SimpleNamespace(_job=SimpleNamespace(running=True), _session=SimpleNamespace(edited=["SS1"]))
    assert app.confirm_close(building) is False  # the user said Cancel: stays open
    assert "build is running" in asked[0] and "SS1" in asked[0]
    installing = SimpleNamespace(_job=None, _install=SimpleNamespace(running=True), _session=SimpleNamespace(edited=[]))
    assert app.confirm_close(installing) is False  # an install running asks too
    assert "install is running" in asked[1]


def test_a_location_folder_opens_its_route_file(tmp_path):
    from acr_map_generator.gui.app import initial_file

    (tmp_path / "location.toml").write_text("", encoding="utf-8")
    (tmp_path / "ss2.pacenotes.json").write_text("{}", encoding="utf-8")  # not a route file
    assert initial_file(str(tmp_path)) is None  # no route file: the app starts empty
    (tmp_path / "rally.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) == str(tmp_path / "rally.kml")
    (tmp_path / "rally.acrmg.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) == str(tmp_path / "rally.acrmg.kml")  # the app's saved copy first
    (tmp_path / "other.acrmg.kml").write_text("", encoding="utf-8")
    assert initial_file(str(tmp_path)) is None  # two saved copies: the user picks
    assert initial_file(str(tmp_path / "rally.kml")) == str(tmp_path / "rally.kml")  # a file as given
