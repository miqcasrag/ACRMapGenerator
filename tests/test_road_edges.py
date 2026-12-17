"""The road's two edges kept apart: m from the line to the left and to the right edge (no network)."""

import numpy as np
import rasterio
from rasterio.transform import from_origin

from acr_map_generator.core.raster import Raster
from acr_map_generator.export.terrain_mesh import Frame, build_tiles
from acr_map_generator.process.centreline import edges


def test_edges_from_a_centreline():
    assert [list(a) for a in edges({"left_m": [4.0, 4.0], "right_m": [2.0, 2.5]}, 2)] == [[4, 4], [2, 2.5]]
    left, right = edges({"half_width_m": [3.0, 3.5]}, 2)  # a centreline from before: both sides alike
    assert list(left) == list(right) == [3.0, 3.5]
    assert list(edges({}, 2, 2.75)[0]) == [2.75, 2.75]


def _flat(tmp_path):
    f = tmp_path / "flat.tif"
    profile = {"driver": "GTiff", "width": 200, "height": 200, "count": 1, "dtype": "float32",
               "crs": "EPSG:3301", "transform": from_origin(0, 200, 1, 1)}  # fmt: skip
    with rasterio.open(f, "w", **profile) as d:
        d.write(np.full((200, 200), 50, np.float32), 1)
    return Raster(f)


def test_the_mesh_road_reaches_each_edge(tmp_path):
    frame = Frame(100.0, 100.0)
    x = np.arange(20.0, 181.0, 2.0)  # east, through the middle: left of travel is north
    line = np.column_stack(frame.to_stage(x, np.full(len(x), 100.0)))
    tiles = build_tiles(_flat(tmp_path), frame, line, (np.full(len(x), 4.0), np.full(len(x), 2.0)), "GravelHard",
                        verbose=False)  # fmt: skip
    north = []
    for t in tiles:
        tri = t.materials["road_GravelHard"]
        c = t.positions[tri].mean(axis=1)
        _, n = frame.to_proj(c[:, 0], c[:, 1])
        north.append(n[(c[:, 0] > -60) & (c[:, 0] < 60)] - 100.0)
    north = np.concatenate(north)
    assert 3.0 < north.max() < 4.0  # the left edge 4 m north of the line
    assert -2.0 < north.min() < -1.0  # the right edge 2 m south


def test_an_edge_from_the_image_where_it_shows():
    from acr_map_generator.process.centreline import IMG_CONTRAST, _with_image

    n = 200
    dtm = np.full(n, 3.5)  # the DTM's edge: a flat field beside the road
    img = np.full(n, 2.0)  # the gravel ends 2 m from the line
    contrast = np.where(np.arange(n) < 100, IMG_CONTRAST + 50, 10.0)  # then a grassy track: no clear edge
    covered = np.zeros(n, bool)
    w, used = _with_image(dtm, img, contrast, covered)
    assert used[:90].all() and not used[110:].any()
    assert abs(w[40] - 2.0) < 0.01 and abs(w[160] - 3.5) < 0.01
    w, used = _with_image(dtm, img, contrast, np.ones(n, bool))  # under trees the image shows the trees
    assert not used.any() and abs(w[40] - 3.5) < 0.01


def test_an_edge_drawn_by_hand(tmp_path):
    from acr_map_generator.core.road_edges import drawn_offsets

    xy = np.column_stack([np.arange(0.0, 100.0, 2.0), np.zeros(50)])  # east: left is north
    left = np.tile([0.0, 1.0], (50, 1))
    stretch = np.array([[20.0, 3.0], [40.0, 1.5], [60.0, 3.0]])  # drawn in to 1.5 m at 40 m
    i, w = drawn_offsets(xy, left, stretch, "left")
    assert i.min() == 10 and i.max() == 30  # 20 m .. 60 m
    assert abs(w[list(i).index(20)] - 1.5) < 0.05 and abs(w[list(i).index(10)] - 3.0) < 0.05
    assert len(drawn_offsets(xy, left, stretch, "right")[0]) == 0  # it lies left of the line


def test_an_edge_drawn_by_hand_in_a_hairpin_is_the_nearest_crossing():
    from acr_map_generator.core.road_edges import drawn_offsets

    # a line east along y = 0; the same side's edge drawn 2 m off it and, further on, back west 10 m off (the other
    # leg of a hairpin): every cross-section crosses both, and the edge is the near one
    xy = np.column_stack([np.arange(0.0, 50.0, 2.0), np.zeros(25)])
    left = np.tile([0.0, 1.0], (25, 1))
    near = np.column_stack([np.arange(0.0, 50.0, 0.1), np.full(500, 2.0)])
    far = np.column_stack([np.arange(50.0, 0.0, -0.1), np.full(500, 10.0)])
    i, w = drawn_offsets(xy, left, np.vstack([near, far]), "left")
    assert len(i) == 25 and np.allclose(w, 2.0, atol=0.05)


def test_edges_kept_in_the_route_file(tmp_path):
    import json

    from acr_map_generator.core.road_edges import read_edges
    from acr_map_generator.core.route_store import route_file, stage_document

    line = {
        "side": "left",
        "coords": [[26.1, 58.1], [26.15, 58.12], [26.2, 58.2]],
        "vertices": [[26.1, 58.1], [26.2, 58.2]],
    }
    doc = stage_document("SS1", "", None, [(26.1, 58.0), (26.2, 58.1)], [], None, None, [line])
    (tmp_path / "ss1").mkdir()
    route_file(tmp_path / "ss1").write_text(json.dumps(doc), encoding="utf-8")
    assert read_edges(tmp_path / "ss1" / "ss1.toml") == [line]  # the points it was drawn through come back
    assert read_edges(tmp_path / "ss2" / "ss2.toml") == []  # no route file: none


def test_a_centreline_without_widths_takes_the_stage_s_road_width_everywhere(tmp_path):
    """stage_edges' fallback is half [export.package] road_width (6 m without one) for every caller: Terrain's
    Generate measured with 3 m while the build used road_width."""
    from types import SimpleNamespace

    from acr_map_generator.process.centreline import stage_edges

    feat = {"geometry": {"coordinates": [[0, 0, 0], [2, 0, 0], [4, 0, 0]]}, "properties": {}}

    def stage(pkg):
        return SimpleNamespace(path=tmp_path / "ss1.toml", config=SimpleNamespace(export=SimpleNamespace(package=pkg)))

    left, right = stage_edges(stage(SimpleNamespace(road_width=8.0)), feat)
    assert list(left) == list(right) == [4.0, 4.0, 4.0]
    assert list(stage_edges(stage(None), feat)[0]) == [3.0, 3.0, 3.0]
