"""BC1/DDS writer and the imagery tile grid (no network)."""

import struct
from dataclasses import asdict

import numpy as np

from acr_map_generator.export.dds import decode_bc1, encode_bc1, mip_chain, write_bc1_dds
from acr_map_generator.export.ground_bake import _ir_box, _tile_entry
from acr_map_generator.process.imagery import Tier, squares_near


def _photo(n: int = 64) -> np.ndarray:
    """Smooth colour gradients with some noise, like a photo."""
    y, x = np.mgrid[0:n, 0:n] / n
    rng = np.random.default_rng(1)
    img = np.stack([120 + 80 * x, 90 + 60 * y, 60 + 40 * np.sin(6 * x * y)], axis=-1) + rng.normal(0, 4, (n, n, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def test_bc1_round_trip_is_close():
    img = _photo()
    out = decode_bc1(encode_bc1(img), 64, 64)
    err = np.abs(out.astype(int) - img.astype(int))
    assert len(encode_bc1(img)) == (64 // 4) ** 2 * 8
    assert err.mean() < 4 and np.percentile(err, 99) < 16


def test_bc1_flat_and_tiny_blocks():
    flat = np.full((4, 4, 3), (10, 200, 30), np.uint8)
    out = decode_bc1(encode_bc1(flat), 4, 4)
    assert np.abs(out.astype(int) - flat.astype(int)).max() <= 4  # 565 quantisation
    assert len(encode_bc1(np.zeros((1, 1, 3), np.uint8))) == 8  # padded to one block


def test_dds_header_and_mips(tmp_path):
    img = _photo(64)
    size = write_bc1_dds(tmp_path / "t.dds", img)
    d = (tmp_path / "t.dds").read_bytes()
    assert len(d) == size and d[:4] == b"DDS "
    h, w, linear, _, mips = struct.unpack_from("<5I", d, 12)
    assert (h, w, linear, mips) == (64, 64, 16 * 16 * 8, 7)
    assert d[84:88] == b"DXT1"
    blocks = sum(max(1, s // 4) ** 2 for s in (64, 32, 16, 8, 4, 2, 1))
    assert len(d) == 128 + blocks * 8
    assert [m.shape[0] for m in mip_chain(img)] == [64, 32, 16, 8, 4, 2, 1]


def test_grid_squares_and_ir_bounds():
    tier = Tier("t", 1.0, 128, 4, 50.0)  # 128 m tiles on a 120 m grid
    assert tier.step == 120 and tier.bounds(0, 0) == (-4, -4, 124, 124)
    line = np.array([[10.0, 60.0], [230.0, 60.0]])  # along the first row of squares
    sq = squares_near(line, tier, 50.0)
    assert {(0, 0), (1, 0)} <= sq and (0, 1) not in sq  # (0, 1) starts 60 m north of the line
    assert sq == {(-1, 0), (0, 0), (1, 0), (2, 0)}  # the line ends 10 m from squares -1 and 2; none south
    # IR: x = E - ox, z = oy - N; the image's first row (north) is min_z
    box = _ir_box(tier.bounds(0, 0), ox=100.0, oy=200.0)
    assert box == {"min_x": -104, "min_z": 76, "max_x": 24, "max_z": 204}
    e = _tile_entry(tier, 0, 0, "t_0_0", 100.0, 200.0)
    assert e["size_m"] == box["max_x"] - box["min_x"] == box["max_z"] - box["min_z"]
    assert e["assign_bounds"] == {"min_x": -100, "min_z": 80, "max_x": 20, "max_z": 200}


def test_tiers_follow_the_source_resolution():
    from acr_map_generator.process.imagery import TIERS, index_tiers, tiers_for

    assert tiers_for(0.0) == tiers_for(0.2) == TIERS  # IGN (20 cm) and unknown: as the build asks
    half = tiers_for(0.5)  # a 50 cm source: high at 50 cm, low still 1 m
    assert [(t.name, t.res) for t in half] == [("high", 0.5), ("low", 1.0)]
    s2 = tiers_for(10.0)  # Sentinel-2: one tier, never stored finer than 10 m
    assert [(t.name, t.res, t.band) for t in s2] == [("low", 10.0, 280.0)]
    index = {"tiers": [{**asdict(t), "size_m": t.size, "step_m": t.step} for t in s2]}
    assert index_tiers(index) == s2  # read back from index.json as the ground bake does


def test_ground_texture_scales_only_the_part_of_a_big_tile(tmp_path, monkeypatch):
    """A 20 km Sentinel-2 tile under a 2 km stage: only its part over the stage is scaled (whole, it would take
    gigabytes), and it lands where it is."""
    import json

    from PIL import Image

    from acr_map_generator import builds
    from acr_map_generator.core import manifest

    tile = np.zeros((2048, 2048, 3), np.uint8)
    tile[:1024, :, 0] = 200  # the north half red, the south half black
    Image.fromarray(tile).save(tmp_path / "low.jpg")
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"tiers": [{"name": "low"}], "tiles": [
        {"tier": "low", "file": "low.jpg", "bounds": [0.0, 0.0, 20480.0, 20480.0]}]}))  # fmt: skip

    class Viewer:
        def __init__(self, *a):
            pass

        current = staticmethod(lambda *a: False)
        made = save = staticmethod(lambda *a: None)

    monkeypatch.setattr(manifest, "layer_path", lambda area, kind: index)
    monkeypatch.setattr(builds.view_cache, "Viewer", Viewer)
    sizes = []  # what the tiles are scaled to: never past the texture (checked before anything that big is made)
    resize = Image.Image.resize

    def checked(self, size, *a, **k):
        sizes.append(size)
        assert max(size) <= builds.GROUND_PX
        return resize(self, size, *a, **k)

    monkeypatch.setattr(Image.Image, "resize", checked)
    out = builds._ground_texture(type("St", (), {"area": None})(), [9240.0, 9240.0, 11240.0, 11240.0],
                                 tmp_path / "g.jpg", tmp_path / "ir.json")  # fmt: skip
    assert sizes == [(8192, 8192)]
    img = np.asarray(Image.open(out))
    assert img.shape[:2] == (8192, 8192)
    assert img[100, 4000, 0] > 150 and img[-100, 4000, 0] < 60  # the tile's middle: red north, black south


def test_encoded_tiles_are_kept_between_builds(tmp_path, monkeypatch):
    from acr_map_generator.export import ground_bake as gb

    imgs = {b"a": _photo(64), b"b": _photo(64)[::-1].copy()}
    monkeypatch.setattr(gb, "read_rgb", lambda data: imgs[data])
    calls = []
    monkeypatch.setattr(gb, "write_bc1_dds", lambda path, img: calls.append(path) or write_bc1_dds(path, img))
    src, cache = tmp_path / "src.jpg", tmp_path / "cache"
    src.write_bytes(b"a")
    first = gb._encoded(src, tmp_path / "1.dds", 64, cache, "high_1_2")
    again = gb._encoded(src, tmp_path / "2.dds", 64, cache, "high_1_2")  # from the cache: not encoded again
    write_bc1_dds(tmp_path / "ref.dds", imgs[b"a"])
    assert len(calls) == 1 and first == again == (tmp_path / "ref.dds").stat().st_size
    assert (tmp_path / "1.dds").read_bytes() == (tmp_path / "2.dds").read_bytes() == (tmp_path / "ref.dds").read_bytes()
    src.write_bytes(b"b")  # another image for the tile: encoded again, the old one's dropped
    gb._encoded(src, tmp_path / "3.dds", 64, cache, "high_1_2")
    assert len(calls) == 2 and len(list(cache.glob("high_1_2.*.dds"))) == 1
