"""Stage IR: the stretch of road built around the timing points (no stage, plain numbers)."""

import numpy as np

from acr_map_generator.export.stage_ir import ROAD_LINE_STEP, RUN_OUT, RUN_UP, kept_road, road_line


def test_road_after_the_stop_is_capped():
    # Perafort SS7: the line runs on 11 km past the stop; only RUN_OUT of it is built
    assert kept_road(34820.9, 250.6, 23500.0, True, 23710.0) == (0.0, 23710.0 + RUN_OUT)


def test_line_end_and_run_up_without_timing():
    assert kept_road(5000.0, 300.0, 4900.0, False, None) == (300.0 - RUN_UP, 5000.0)  # finish near the line end
    assert kept_road(5000.0, 50.0, 4000.0, False, None) == (0.0, 4000.0 + RUN_OUT)  # run-up cut at the line start
    assert kept_road(5000.0, 300.0, 4800.0, True, 4950.0) == (0.0, 5000.0)  # stop 50 m before the line end


def test_the_terrain_is_lighter_only_for_a_stage_over_the_budget(capsys):
    from acr_map_generator.export.stage_ir import fit_terrain
    from acr_map_generator.export.terrain_mesh import ZONES_LIGHT, ZONES_LONG

    calls = []

    def make(n_light, n_long):
        def build(zones):
            calls.append(zones)
            n = n_light if zones == ZONES_LIGHT else n_long
            return None, {"terrain": [(0, 1, 2)] * n}

        return build

    _, prims = fit_terrain(make(100, 40), budget=100)  # within the budget: the 4 m ground, built once
    assert calls == [ZONES_LIGHT] and len(prims["terrain"]) == 100
    calls.clear()
    _, prims = fit_terrain(make(101, 40), budget=100)  # over it: built again, 8 m from 60 to 200 m
    assert calls == [ZONES_LIGHT, ZONES_LONG] and len(prims["terrain"]) == 40
    assert "built again 8 m apart" in capsys.readouterr().out


def test_every_split_is_a_timing_point():
    """Four splits give six timing points, start .. finish, numbered in order (#209); none, two at 1/3 and 2/3."""
    from types import SimpleNamespace

    from acr_map_generator.export.stage_ir import _Gates, _timing

    d = np.arange(0.0, 3001.0, 10.0)
    xyz = np.zeros((len(d), 3))
    g = _Gates(d, d, xyz, xyz, xyz, xyz, xyz, np.zeros(len(d)))
    sec = SimpleNamespace(start=100.0, splits=[600.0, 1200.0, 1800.0, 2400.0], finish=2900.0)
    t = _timing(sec, g)
    assert [x["type"] for x in t] == ["start", "time", "time", "time", "time", "finish"]
    assert [x["split_id"] for x in t] == [0, 1, 2, 3, 4, 5]
    assert [x["distance_from_start"] for x in t] == [0.0, 500.0, 1100.0, 1700.0, 2300.0, 2800.0]


def test_the_road_line_is_smooth_round_a_hairpin():
    """Round a hairpin of 8 m the line turns a little at each of its points, on the road all along, with its width and height."""
    a = np.r_[0:181:15] * np.pi / 180
    bend = np.column_stack([60 + 8 * np.sin(a), 8 - 8 * np.cos(a)])
    plan = np.vstack([[[x, 0.0] for x in range(0, 60, 2)], bend, [[x, 16.0] for x in range(58, -1, -2)]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(plan, axis=0).T))]
    st = np.column_stack([plan, 300 + 0.05 * s])  # plan and height
    line = np.array(road_line(s, st, np.interp(s, [0, s[-1]], [4.0, 6.0]), 5.0, s[-1] - 5))
    x, y, z, width = line.T
    step = np.diff(line[:, [0, 2]], axis=0)
    turn = np.degrees(np.abs(np.diff(np.unwrap(np.arctan2(step[:, 1], step[:, 0])))))
    assert np.allclose(np.hypot(*step.T), ROAD_LINE_STEP, atol=0.05)
    assert turn.max() < 12  # 7 degrees a metre on the arc; the gates' line, 10 m apart, turns 60 or more at once
    round_it = x > 61
    assert np.allclose(np.hypot(x[round_it] - 60, z[round_it] - 8), 8, atol=0.05)
    at = np.linspace(5, s[-1] - 5, len(line))
    assert np.allclose(y, 300 + 0.05 * at, atol=0.01) and np.allclose(width, 4 + 2 * at / s[-1], atol=0.01)


def test_the_road_line_takes_a_point_given_twice():
    """Two vertices on one spot (an exact timing point on a vertex) and a road of two points."""
    s = np.array([0.0, 10, 10, 20, 30])
    st = np.column_stack([s, 0 * s, 0 * s + 5])
    for n in (slice(None), [0, 4]):
        line = np.array(road_line(s[n], st[n], np.full(len(s[n]), 5.0), 0, 30))
        assert len(line) == 31 and np.allclose(line[:, 0], np.arange(31), atol=1e-3) and np.allclose(line[:, 1], 5)


def test_the_roads_look_per_vertex_for_its_ditches():
    """_drawn_at: the builder's style each centreline vertex is drawn in, as the stones have it (a gravel ditch beside a
    dirt road takes its soil); before the first stretch and past the last, theirs."""
    from acr_map_generator.export.stage_ir import _drawn_at

    runs = [{"from_m": 10.0, "to_m": 50.0, "surface": "GravelFine", "look": "dirt_dark"},
            {"from_m": 50.0, "to_m": 80.0, "surface": "GravelFine", "look": None},
            {"from_m": 80.0, "to_m": 90.0, "surface": "TarmacSmooth", "look": None}]  # fmt: skip
    s = np.array([0.0, 20.0, 49.9, 50.0, 79.0, 85.0, 120.0])
    got = list(_drawn_at(s, runs, "Gravel"))
    # the stage's most: its own look
    assert got[:3] == ["gravel_dirt_dark"] * 3 and got[3:5] == ["gravel_dirt_dark"] * 2
    assert got[5:] == [None, None]
    assert list(_drawn_at(s, [], "Gravel")) == [None] * len(s)
