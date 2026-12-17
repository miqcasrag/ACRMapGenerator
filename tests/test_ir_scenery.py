"""The 3D view's trees and buildings (builds.ir_scenery): only those the Stage IR places, in IR coordinates."""

import json
import math

from acr_map_generator.builds import ir_scenery

E0, N0 = 700000.0, 6400000.0


def _ir(*instances):
    return {
        "coordinates": {"origin": {"crs": "EPSG:2154", "easting": E0, "northing": N0}},
        "objects": {"instances": [{"template": t, "transform": {"position": list(p)}} for t, p in instances]},
    }


def _scenery(tmp_path, trees, buildings):
    (tmp_path / "trees.json").write_text(json.dumps({"trees": trees}), encoding="utf-8")
    (tmp_path / "buildings.json").write_text(json.dumps({"buildings": buildings}), encoding="utf-8")
    return tmp_path


def test_only_the_trees_the_ir_places(tmp_path):
    d = _scenery(
        tmp_path,
        [
            {"x": E0 + 10.3, "y": N0 + 20.0, "height": 12.0, "crown_r": 3.0, "kind": "conifer"},
            {"x": E0 + 50.0, "y": N0 + 50.0, "height": 9.0, "crown_r": 4.0, "kind": "broadleaf"},  # left out
        ],
        [],
    )
    # IR: x east, z south (z = -(northing - origin)); y the ground
    got = ir_scenery(_ir(("acrmg_tree_spruce02", (10.3, 871.5, -20.0))), d)
    assert got["trees"] == [[10.3, 871.5, -20.0, 12.0, 3.0, True]]


def _yaw(a):
    return [0.0, math.sin(a / 2), 0.0, math.cos(a / 2)]  # export.ir_objects.yaw_quat: a turn about y


def test_buildings_as_the_ir_places_them(tmp_path):
    from acr_map_generator.export.game_assets import HOUSES
    from acr_map_generator.export.scenery import house_template

    a = math.radians(30)
    name, (_, ex, ey, _z0, top, *_r) = next(iter(HOUSES.items()))
    ir = _ir()
    ir["objects"]["instances"] = [
        # a box cut back from the road: its size is its scale (length, height, width)
        {
            "template": "acrmg_building",
            "transform": {"position": [5.0, 900.0, -3.0], "rotation": _yaw(a), "scale": [12.0, 7.5, 6.0]},
        },  # fmt: skip
        # a game house: its mesh's extents times its scale
        {
            "template": house_template(name),
            "transform": {"position": [40.0, 901.0, 2.0], "rotation": _yaw(0.0), "scale": [1.1, 1.0, 0.9]},
        },  # fmt: skip
        {
            "template": "acrmg_tree_x",
            "transform": {"position": [0.0, 0.0, 0.0], "rotation": _yaw(0), "scale": [1, 1, 1]},
        },
    ]
    got = ir_scenery(ir, tmp_path)  # no scenery files: the buildings come from the IR alone
    assert got["trees"] == []
    assert got["buildings"][0] == [5.0, 900.0, -3.0, 12.0, 6.0, round(a, 5), 7.5]
    assert got["buildings"][1] == [40.0, 901.0, 2.0, round(ex * 1.1, 2), round(ey * 0.9, 2), 0.0, round(top, 2)]


def test_nothing_without_the_builds_scenery(tmp_path):
    assert ir_scenery(_ir(("acrmg_tree_x", (1.0, 2.0, 3.0))), tmp_path) == {"trees": [], "buildings": []}
