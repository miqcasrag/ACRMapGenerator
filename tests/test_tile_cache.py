"""The map's aerial backgrounds through the app's tile cache (gui/tile_cache.py): each tile asked of its server once."""

import os
import time

import pytest
import requests

from acr_map_generator.core.registry import MapLayer
from acr_map_generator.gui import tile_cache

LAYER = MapLayer("Test aerial", "https://tiles.example/{z}/{x}/{y}.jpg", "© test", max_native_zoom=19)


class _Resp:
    def __init__(self, status=200, content=b"JPEG", ctype="image/jpeg"):
        self.status_code, self.content, self.headers = status, content, {"content-type": ctype}

    @property
    def ok(self):
        return 200 <= self.status_code < 300


@pytest.fixture
def server(monkeypatch):
    """The tile server, faked: what it answers next (a _Resp or an exception) and the URLs asked."""
    state = {"answer": _Resp(), "asked": []}

    def get(url, timeout):
        state["asked"].append(url)
        answer = state["answer"].pop(0) if isinstance(state["answer"], list) else state["answer"]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(tile_cache._session, "get", get)
    return state


def test_a_tile_is_asked_of_its_server_once(tmp_path, server):
    assert tile_cache.get("t", LAYER, 15, 16500, 11800, root=tmp_path) == b"JPEG"
    assert tile_cache.get("t", LAYER, 15, 16500, 11800, root=tmp_path) == b"JPEG"
    assert server["asked"] == ["https://tiles.example/15/16500/11800.jpg"]
    assert (tmp_path / "t" / "15" / "16500" / "11800.img").read_bytes() == b"JPEG"


def test_a_tile_the_server_has_none_of_is_not_asked_again(tmp_path, server):
    server["answer"] = _Resp(404, b"", "text/html")
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) is None
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) is None
    assert len(server["asked"]) == 1


def test_a_server_that_fails_is_asked_again_next_time(tmp_path, server):
    server["answer"] = requests.ConnectionError("down")
    with pytest.raises(requests.ConnectionError):
        tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path)
    server["answer"] = _Resp(503, b"busy", "text/html")
    with pytest.raises(RuntimeError):
        tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path)
    server["answer"] = _Resp()
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) == b"JPEG"
    assert len(server["asked"]) == 3


def test_a_request_the_server_does_not_answer_is_asked_again_at_once(tmp_path, server):
    """IGN sometimes never answers one request while the same tile asked again comes at once: no 30 s grey square."""
    assert tile_cache.TIMEOUT[1] <= 5
    server["answer"] = [requests.ReadTimeout("no answer"), _Resp()]
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) == b"JPEG"
    assert len(server["asked"]) == 2
    server["answer"] = requests.ReadTimeout("no answer")
    with pytest.raises(requests.Timeout):
        tile_cache.get("t", LAYER, 15, 1, 3, root=tmp_path)
    assert len(server["asked"]) == 2 + tile_cache.TRIES


def test_an_old_tile_is_asked_again_and_kept_when_the_server_fails(tmp_path, server):
    tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path)
    f = tmp_path / "t" / "15" / "1" / "2.img"
    old = time.time() - (tile_cache.MAX_AGE_DAYS + 1) * 86400
    os.utime(f, (old, old))
    server["answer"] = requests.ConnectionError("offline")
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) == b"JPEG"  # the old one, not a grey square
    server["answer"] = _Resp(content=b"NEW")
    assert tile_cache.get("t", LAYER, 15, 1, 2, root=tmp_path) == b"NEW"
    assert len(server["asked"]) == 3


def test_tiles_outside_the_layer_are_not_asked(tmp_path, server):
    assert tile_cache.get("t", LAYER, 20, 1, 2, root=tmp_path) is None  # past its last zoom
    assert tile_cache.get("t", LAYER, 3, 8, 2, root=tmp_path) is None  # x out of the grid
    assert server["asked"] == []


@pytest.mark.parametrize(
    ("scheme", "url", "asked"),
    [
        ("tms", "https://t/{z}/{x}/{y}.png", "https://t/3/1/5.png"),  # y from the bottom: 2**3 - 1 - 2
        ("nrw", "https://t/{z}/{x}/{y}.png", "https://t/-2/1/2.png"),
        ("wms", "https://t/wms", "https://t/wms?SERVICE=WMS"),
    ],
)
def test_the_server_is_asked_in_its_own_scheme(tmp_path, server, scheme, url, asked):
    layer = MapLayer("x", url, "", max_native_zoom=19, scheme=scheme, layer="ortho")
    tile_cache.get("t", layer, 3, 1, 2, root=tmp_path)
    assert server["asked"][0].startswith(asked)


def test_the_file_server_path_of_a_tile(tmp_path, server, monkeypatch):
    monkeypatch.setattr(tile_cache, "folder", lambda: tmp_path)
    make = tile_cache.maker("t-make", LAYER)
    assert tile_cache.maker("t-make", LAYER) is make  # one function, one URL per layer
    assert make("15/1/2") == b"JPEG"
    assert make("15/1") is None and make("a/b/c") is None and make("../../x") is None


def test_prune_keeps_the_cache_under_its_size(tmp_path):
    for i in range(10):
        f = tmp_path / "t" / "1" / f"{i}.img"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 100)
        os.utime(f, (1000 + i, 1000 + i))
    assert tile_cache.prune(450, root=tmp_path) == 600
    left = sorted(p.name for p in (tmp_path / "t" / "1").iterdir())
    assert left == ["6.img", "7.img", "8.img", "9.img"]  # the newest kept
    assert tile_cache.prune(450, root=tmp_path / "none") == 0


def test_the_map_gets_the_national_layers_through_the_cache():
    from acr_map_generator.gui.api import Api

    a = Api()
    b = a.backgrounds()
    try:
        assert b["national"]
        for n in b["national"]:
            assert n["url"].startswith("http://127.0.0.1:") and n["url"].endswith("/{z}/{x}/{y}"), n["url"]
            assert n["scheme"] == "xyz"
        assert len({n["url"] for n in b["national"]}) == len(b["national"])  # one cache folder each
    finally:
        a._file_server().close()
