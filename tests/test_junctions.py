"""Junctions: the side roads that leave the route, cut at the tape (synthetic roads, no downloads)."""

import numpy as np

from acr_map_generator.process.junctions import find_side_roads


def way(coords, **tags):
    return {"properties": {"highway": "unclassified", **tags}, "geometry": {"coordinates": coords}}


ROUTE = [[0.0, 0.0], [50.0, 0.0], [100.0, 0.0], [150.0, 0.0], [200.0, 0.0]]


def test_side_roads_are_found_cut_and_told_apart():
    features = [
        way(ROUTE, ref="D1"),
        way([[100.0, 0.0], [100.0, 100.0]], name="Chemin"),  # crossroads, left: cut at 40 m
        way([[100.0, 0.0], [100.0, -30.0]], surface="gravel"),  # crossroads, right: ends at 30 m
        way([[50.0, 0.0], [50.0, 20.0], [40.0, 30.0]]),  # left, forks at 20 m into two lanes
        way([[50.0, 20.0], [60.0, 30.0], [60.0, 60.0]], name="Impasse"),
        way([[150.0, 0.0], [150.0, 50.0]], highway="path"),  # a footpath: found, off
    ]
    side = find_side_roads(features, np.array(ROUTE))
    by = {(r["m"], r["side"]): r for r in side if r["m"] != 50.0}
    assert len(side) == 6
    assert [r["junction"] for r in side] == [0, 0, 0, 1, 1, 2]  # route order; a crossroads or a fork is one junction

    left = by[(100.0, "left")]
    assert left["length_m"] == 40.0 and left["stop"] == "length" and left["name"] == "Chemin"
    assert np.allclose(left["coords"][-1], [100.0, 40.0])
    assert round(left["angle_deg"]) == 90

    right = by[(100.0, "right")]
    assert right["length_m"] == 30.0 and right["stop"] == "end" and right["surface"] == "gravel"
    assert right["acr_surface"] == "GravelHard" and left["acr_surface"] == "TarmacSmooth"  # OSM tag, else road type
    assert round(right["angle_deg"]) == -90

    # the fork: cut there, each branch a side road of its own from the fork; 40 m from the junction in all
    trunk, west, east = sorted(
        (r for r in side if r["m"] == 50.0), key=lambda r: (r["coords"][0][1], r["coords"][-1][0])
    )
    assert trunk["coords"] == [[50.0, 0.0], [50.0, 20.0]] and trunk["stop"] == "fork"
    assert west["coords"][0] == [50.0, 20.0] and west["stop"] == "end" and round(west["length_m"], 1) == 14.1
    assert east["coords"][0] == [50.0, 20.0] and east["stop"] == "length" and east["length_m"] == 20.0
    assert east["name"] == "Impasse"  # each piece named after its own road

    path = by[(150.0, "left")]
    assert path["highway"] == "path" and not path["enabled"]
    assert all(r["enabled"] for r in side if r["highway"] != "path")


def test_a_road_back_onto_the_route_is_not_a_side_road_twice():
    # a loop beside the route that leaves at 50 m and comes back at 150 m: two side roads, each stopped short
    features = [way(ROUTE), way([[50.0, 0.0], [50.0, 10.0], [150.0, 10.0], [150.0, 0.0]])]
    side = find_side_roads(features, np.array(ROUTE))
    assert len(side) == 2
    assert all(r["length_m"] <= 40.0 for r in side)


def test_drawn_side_roads_start_at_the_route_whichever_way_drawn():
    from acr_map_generator.process.junctions import drawn_side_roads

    lines = [
        ("towards", np.array([[100.0, 30.0], [100.0, 2.0]])),  # drawn from the tape to the route
        ("away", np.array([[60.0, -1.0], [60.0, -25.0]])),
        ("lost", np.array([[0.0, 100.0], [10.0, 100.0]])),  # nowhere near: left out
    ]
    side = drawn_side_roads(lines, np.array(ROUTE))
    assert [r["name"] for r in side] == ["away", "towards"]  # route order
    t = side[1]
    assert t["coords"][0] == [100.0, 0.0] and t["coords"][-1] == [100.0, 30.0]  # joined to the route, then out
    assert t["side"] == "left" and t["stop"] == "length" and t["length_m"] == 30.0
    assert side[0]["side"] == "right" and [r["junction"] for r in side] == [0, 1]


def test_junctions_block_reads_back():
    import tomllib

    from acr_map_generator.core.stage import JunctionsConfig
    from acr_map_generator.core.trace import TraceLine
    from acr_map_generator.process.route_import import junctions_block

    assert junctions_block(None) == ""  # no sideRoads folder: nothing written, the build asks OSM
    text = junctions_block([TraceLine('Chemin "du" Col', [(6.0, 45.0), (6.0005, 45.0)], "SS1")])
    jc = JunctionsConfig.model_validate(tomllib.loads(text)["junctions"])
    assert jc.from_file and jc.side_roads[0].name == 'Chemin "du" Col' and len(jc.side_roads[0].points) == 2
    empty = JunctionsConfig.model_validate(tomllib.loads(junctions_block([]))["junctions"])
    assert empty.from_file and empty.side_roads == []  # an empty folder: no side roads at all


def test_a_triangle_junction_becomes_one_road_with_two_legs():
    # legs from the route at 100 m and 150 m meet at (125, 25); the road goes on north from there
    features = [
        way(ROUTE),
        way([[100.0, 0.0], [125.0, 25.0]]),
        way([[150.0, 0.0], [125.0, 25.0]]),
        way([[125.0, 25.0], [125.0, 300.0]], name="Chemin"),
    ]
    side = find_side_roads(features, np.array(ROUTE), stub_m=100.0)
    # each leg up to where they meet, and the road on from there once (on the first junction)
    assert [(r["m"], r["stop"]) for r in side] == [(100.0, "fork"), (100.0, "length"), (150.0, "fork")]
    leg_a, road, leg_b = side
    assert leg_a["coords"][-1] == [125.0, 25.0] and leg_b["coords"][-1] == [125.0, 25.0]
    assert road["coords"][0] == [125.0, 25.0] and road["name"] == "Chemin"


def test_drawn_branches_start_on_another_side_road():
    from acr_map_generator.process.junctions import drawn_side_roads

    lines = [
        ("trunk", np.array([[100.0, 0.0], [100.0, 20.0]])),
        ("branch", np.array([[60.0, 70.0], [100.0, 21.0]])),  # drawn towards the fork, 1 m off the trunk's end
        ("far", np.array([[300.0, 300.0], [310.0, 300.0]])),
    ]
    side = drawn_side_roads(lines, np.array(ROUTE))
    assert [r["name"] for r in side] == ["trunk", "branch"]  # the far one: neither on the route nor on a side road
    branch = side[1]
    assert branch["m"] == 100.0 and branch["junction"] == side[0]["junction"]  # at the trunk's junction
    assert np.allclose(branch["coords"][0], [100.0, 20.0]) and branch["coords"][-1] == [60.0, 70.0]


def test_drawn_branches_off_a_long_segment():
    from acr_map_generator.process.junctions import drawn_side_roads

    # a branch from the middle of a long straight side road, 200 m from either of its points, and one off its
    # extent's corner (within BRANCH_M of the box, not of the road): only the lines near enough are measured
    lines = [
        ("trunk", np.array([[100.0, 0.0], [100.0, 400.0]])),
        ("mid", np.array([[102.0, 200.0], [160.0, 210.0]])),  # 2 m off the trunk
        ("corner", np.array([[102.5, 402.5], [160.0, 450.0]])),  # 3.5 m off its end: in the box, not a branch
    ]
    side = drawn_side_roads(lines, np.array(ROUTE))
    assert [r["name"] for r in side] == ["trunk", "mid"]
    assert np.allclose(side[1]["coords"][0], [100.0, 200.0]) and side[1]["m"] == 100.0


def test_drawn_branches_of_one_name():
    from acr_map_generator.process.junctions import drawn_side_roads

    # two unnamed branches of different point counts, one placed after the other: once failed comparing the arrays
    lines = [
        ("trunk", np.array([[100.0, 0.0], [100.0, 20.0]])),
        ("", np.array([[300.0, 300.0], [310.0, 300.0]])),  # nowhere: still pending when the next is placed
        ("", np.array([[100.0, 21.0], [90.0, 40.0], [80.0, 60.0]])),
        ("", np.array([[100.0, 21.0], [110.0, 40.0], [120.0, 60.0], [130.0, 70.0]])),
    ]
    side = drawn_side_roads(lines, np.array(ROUTE))
    assert len(side) == 3 and all(r["m"] == 100.0 for r in side)  # both branches placed, the far one left out


class _Field:
    """A raster stand-in: sample(x, y) from a function of x, y."""

    def __init__(self, f):
        self.f = f

    def sample(self, x, y):
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        return self.f(x, y)


def _road_north(length=200.0):
    c = [[0.0, float(y)] for y in np.arange(0, length + 1e-9, 10.0)]
    return {
        "junction": 0,
        "at": [0.0, 0.0],
        "m": 0.0,
        "coords": c,
        "stop": "length",
        "length_m": length,
        "enabled": True,
        "highway": "unclassified",
        "name": None,
    }


def test_side_roads_stop_at_the_woods_or_out_of_sight():
    from acr_map_generator.process.junctions import STUB_M, trim_by_view

    flat = _Field(lambda x, y: np.zeros_like(x))
    open_ = _Field(lambda x, y: np.zeros_like(x))
    woods_from_90 = _Field(lambda x, y: np.where(y >= 90, 15.0, 0.0))
    (r,) = trim_by_view([_road_north()], open_, flat)
    assert r["length_m"] == 200.0 and r["stop"] == "length"  # open and flat: the whole 200 m
    (r,) = trim_by_view([_road_north()], woods_from_90, flat)
    assert r["stop"] == "trees" and 85 <= r["length_m"] < 90  # into the woods: cut there
    hill = _Field(lambda x, y: np.where((y > 50) & (y < 60), 6.0, 0.0))  # a 6 m bank 50 m in
    (r,) = trim_by_view([_road_north()], open_, hill)
    assert r["stop"] == "hidden" and 55 <= r["length_m"] <= 70  # behind the bank the road is out of sight
    woods_at_once = _Field(lambda x, y: np.full_like(x, 20.0))
    (r,) = trim_by_view([_road_north()], woods_at_once, flat)
    assert r["length_m"] >= STUB_M - 2  # the first 40 m are always kept
