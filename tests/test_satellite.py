"""The map's backgrounds: satellite tiles made on request and cached, none where a country's aerial imagery serves;
the countries' own backgrounds as their providers declare them (no network)."""

import urllib.error
import urllib.request

import pytest

from acr_map_generator.core import registry
from acr_map_generator.gui import satellite
from acr_map_generator.gui.files import FileServer
from acr_map_generator.sources.imagery import sentinel2


def test_tile_bounds():
    b = satellite.bounds(1, 0, 0)  # the north-west quarter of the world
    assert b == pytest.approx((-satellite.HALF, 0, 0, satellite.HALF))


@pytest.fixture
def made(monkeypatch):
    """Counts what tile() asks for: national imagery checks, scene searches, scene reads."""
    calls = {"ign": [], "search": [], "read": []}
    monkeypatch.setattr(satellite, "_national_has", lambda z, x, y: calls["ign"].append((z, x, y)) or x == 1)
    satellite._scenes.cache_clear()
    monkeypatch.setattr(sentinel2, "search", lambda bbox: calls["search"].append(bbox) or [{"id": "s"}])
    monkeypatch.setattr(
        sentinel2.Sentinel2, "fetch_jpeg", lambda self, bbox, px, crs, scenes=None: calls["read"].append(crs) or b"jpg"
    )
    return calls


def test_tiles_are_made_once_and_cached(tmp_path, made):
    z, x, y = satellite.MIN_ZOOM + 1, 2**12 - 1, 100  # a zoom-12 tile with x != 1: no national imagery
    assert satellite.tile(z, x, y, tmp_path) == b"jpg"
    assert satellite.tile(z, x, y, tmp_path) == b"jpg"  # from the cache
    assert made["read"] == ["EPSG:3857"] and len(made["search"]) == 1
    assert (tmp_path / str(z) / str(x) / f"{y}.jpg").read_bytes() == b"jpg"
    assert satellite.tile(z, x - 1, y, tmp_path) == b"jpg"  # its neighbour in the same zoom-11 tile: no new search
    assert len(made["search"]) == 1


def test_no_tile_where_national_imagery_serves_or_out_of_range(tmp_path, made):
    assert satellite.tile(satellite.MIN_ZOOM, 1, 5, tmp_path) is None  # national imagery has it (x == 1 here)
    assert satellite.tile(satellite.MIN_ZOOM, 1, 5, tmp_path) is None  # remembered: not asked again
    assert made["ign"] == [(satellite.MIN_ZOOM, 1, 5)] and made["read"] == []
    assert satellite.tile(satellite.MIN_ZOOM - 1, 0, 0, tmp_path) is None  # zoomed out too far
    assert satellite.tile(satellite.NATIVE_ZOOM + 1, 0, 0, tmp_path) is None  # finer than Sentinel-2: enlarged
    assert satellite.from_path("12/a/3.jpg") is None


def test_file_server_answers_made_paths():
    asked = []

    def make(rest):
        asked.append(rest)
        return b"tile" if rest == "1/2/3.jpg" else None

    files = FileServer()
    try:
        url = files.made_url(make, "image/jpeg")
        assert files.made_url(make, "image/jpeg") == url  # one token per maker
        with urllib.request.urlopen(url + "1/2/3.jpg") as r:
            assert r.read() == b"tile" and r.headers["Content-Type"] == "image/jpeg"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(url + "9/9/9.jpg")
        assert asked == ["1/2/3.jpg", "9/9/9.jpg"]
    finally:
        files.close()


def _tile_at(z, lon, lat):
    """The web map tile (x, y) over a point at zoom z."""
    import math

    n = 2**z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def test_countries_backgrounds_come_from_their_providers():
    layers = {m.name: (info, m) for info, m in registry.map_layers()}
    assert set(layers) >= {"IGN aerial (France)", "IGN infrared (France)"}
    info, aerial = layers["IGN aerial (France)"]
    assert info.country == "FR" and aerial.sharpest and "{z}" in aerial.url and "IGN" in aerial.attribution
    assert not layers["IGN infrared (France)"][1].sharpest  # B and the satellite background use the aerial only


def test_national_imagery_asked_only_over_its_area(monkeypatch, tmp_path):
    from acr_map_generator.gui import tile_cache

    asked = []
    monkeypatch.setattr(tile_cache, "folder", lambda: tmp_path)  # through the map's tile cache
    monkeypatch.setattr(tile_cache._session, "get", lambda url, timeout: asked.append(url) or _NotImage())
    z = 12
    assert satellite._aerials_over(z, *_tile_at(z, -3.68, 52.47)) == []  # Wales: no country's aerial over it
    assert not satellite._national_has(z, *_tile_at(z, -3.68, 52.47)) and asked == []  # and nothing asked
    over = satellite._aerials_over(z, *_tile_at(z, 2.5, 46.5))  # central France: IGN
    assert len(over) == 1 and "ORTHOIMAGERY.ORTHOPHOTOS&" in over[0][1].tile_url(z, 0, 0)
    assert not satellite._national_has(z, *_tile_at(z, 2.5, 46.5)) and len(asked) == 1  # asked; no image back
    near_geneva = satellite._aerials_over(
        z, *_tile_at(z, 6.143, 46.204)
    )  # Geneva, across the border: Sentinel-2 under it
    assert near_geneva == []
    inside = satellite._aerials_over(z, *_tile_at(z, 7.9, 46.8))  # inside Switzerland: swisstopo alone
    assert len(inside) == 1 and "swissimage" in inside[0][1].url


class _NotImage:
    ok = False
    status_code = 500
    content = b""
    headers = {}


def test_the_app_gives_the_page_its_backgrounds():
    from acr_map_generator.gui.api import Api

    api = Api()
    try:
        b = api.backgrounds()
    finally:
        if api._files:
            api._files.close()
    assert b["satellite"]["url"].endswith("{z}/{x}/{y}.jpg") and "Copernicus" in b["satellite"]["attribution"]
    aerial = next(n for n in b["national"] if n["name"] == "IGN aerial (France)")
    assert aerial["sharpest"] and aerial["envelope"] == [-5.5, 41.3, 9.7, 51.2]
    assert aerial["border"] == "FR" and b["borders"]["FR"]["type"] == "MultiPolygon"
    quebec = next(n for n in b["national"] if n["name"] == "MRNF aerial (Québec)")
    assert quebec["border"] == "CA-QC" and "CA-QC" in b["borders"] and "CA" not in b["borders"]
    spain = next(n for n in b["national"] if n["name"] == "PNOA aerial (Spain)")
    assert spain["scheme"] == "xyz" and spain["url"].startswith("http://127.0.0.1:")  # the cache asks it in tms


def test_tiles_over_a_stage_coarse_zooms_first():
    from acr_map_generator.gui import satellite

    t = satellite.tiles_over((-3.70, 52.45, -3.65, 52.48))
    zooms = [z for z, _, _ in t]
    assert zooms == sorted(zooms) and set(zooms) == set(range(satellite.MIN_ZOOM, satellite.NATIVE_ZOOM + 1))
    x, y = satellite.tile_at(14, -3.67, 52.47)
    assert (14, x, y) in t and 20 < len(t) < 200


def test_warm_makes_each_tile_once(monkeypatch, tmp_path):
    from acr_map_generator.gui import satellite

    made = []
    monkeypatch.setattr(satellite, "tile", lambda z, x, y, folder=None, reads=None: made.append((z, x, y)))
    monkeypatch.setattr(satellite, "_warmed", set())
    box = (-3.70, 52.45, -3.65, 52.48)
    satellite.warm([box, box], tmp_path).join()
    assert sorted(made) == sorted(set(satellite.tiles_over(box)))
    assert satellite.warm([box], tmp_path) is None  # all made already in this run
