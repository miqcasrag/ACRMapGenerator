"""The road's shape for the build: a smooth curve through the drawn line, its edges kept consistent, shadows in the
imagery not taken for edges (no network)."""

import numpy as np

from acr_map_generator.core.curve import catmull_rom, drop_reversals, left_normals, resample, smooth_line
from acr_map_generator.process import centreline as c
from acr_map_generator.process.road_image import shadows


def test_the_curve_goes_through_every_vertex_and_rounds_the_corners():
    v = np.array([[0, 0], [10, 0], [20, 5], [28, 14], [32, 25]], dtype=float)
    curve = catmull_rom(v, 0.5)
    for p in v:
        assert np.hypot(*(curve - p).T).min() < 1e-6
    h = np.degrees(np.arctan2(*np.diff(curve, axis=0).T[::-1]))
    assert np.abs(np.diff(h)).max() < 5  # no corner left: a few degrees per half metre at most


def test_a_long_straight_beside_a_hairpin_stays_straight():
    v = np.array([[0, 0], [150, 0], [150, 20], [0, 20]], dtype=float)  # two straights and a hairpin, drawn as corners
    curve, stats = smooth_line(v)
    assert stats["curve_off_line_m"]["max"] < 2.5  # at the hairpin; without the anchors: 10 m off the straights
    middle = curve[(curve[:, 0] > 20) & (curve[:, 0] < 130)]
    assert np.abs(middle[:, 1] - np.round(middle[:, 1] / 20) * 20).max() < 0.01  # on y = 0 or y = 20


def test_a_spike_in_the_line_is_dropped_a_hairpin_is_not():
    spike = np.array([[0, 0], [10, 0], [15, 0], [10.2, 0.1], [20, 0.2], [30, 0]], dtype=float)
    clean, dropped = drop_reversals(spike)
    assert dropped == [2]
    assert len(clean) == 5
    hairpin = np.array([[0, 0], [60, 0], [60, 15], [0, 15]], dtype=float)
    assert drop_reversals(hairpin)[1] == []


def test_the_width_changes_slowly_and_both_edges_move_together():
    s = np.arange(0, 400, 2.0)
    rng = np.random.default_rng(1)
    left = 3.5 + rng.normal(0, 0.5, len(s))
    right = 3.0 + rng.normal(0, 0.5, len(s))
    left[100:105] -= 2.0  # a shadow's edge: the left side 2 m narrower for 10 m
    right[100:105] += 2.0  # ... and the right one out: an S
    lt, rt = c._consistent(left, right, s)
    width = lt + rt
    assert np.abs(np.diff(width)).max() <= c.WIDTH_SLOPE * 2 + 1e-6
    assert np.abs(width - 6.5).max() < 0.6
    mid = (lt - rt) / 2
    assert np.abs(np.diff(mid)).max() < 0.1
    assert (lt >= c.IMG_HALF_MIN - 1e-9).all() and (rt <= c.HALF_MAX + 1e-9).all()


def test_a_narrow_spot_is_kept_and_ramped_into():
    s = np.arange(0, 600, 2.0)
    w = np.where((s > 280) & (s < 380), 2.0, 3.5)  # 100 m of narrower road
    lt, rt = c._consistent(w.copy(), w.copy(), s)
    width = lt + rt
    assert width[(s > 300) & (s < 360)].max() < 4.2
    assert width[(s < 150) | (s > 520)].min() > 6.8


def test_the_image_edge_moves_to_the_terrain_s_gradually():
    n = 200
    dtm = np.full(n, 3.0)
    img = np.full(n, 2.0)
    contrast = np.full(n, 150.0)
    hidden = np.zeros(n, dtype=bool)
    hidden[100:] = True  # a shadow from here on
    w, use = c._with_image(dtm, img, contrast, hidden)
    assert use[:90].all() and not use[110:].any()
    assert np.abs(np.diff(w)).max() < 0.15  # no jump where the source changes
    assert abs(w[50] - 2.0) < 1e-6 and abs(w[-1] - 3.0) < 1e-6


def test_a_shadow_on_the_road_is_not_grass():
    road = np.array([150.0, 150.0, 155.0])
    shade = road * 0.4  # the same colour, darker
    grass = np.array([60.0, 90.0, 40.0])  # as dark, another colour
    prof = np.array([[road, shade, grass]], dtype=np.float32)
    sh, dark_road = shadows(prof, road[None].astype(np.float32), np.array([False]))
    assert sh[0].tolist() == [False, True, False]
    assert not dark_road[0]


def test_imagery_edges_can_be_turned_off(example_location):
    """[route] edges_from_imagery: on by default; turning it off (the terrain's edges only) makes the centreline
    stale."""
    from acr_map_generator import pipeline
    from acr_map_generator.core import stage as stage_mod

    stages = example_location()
    step = pipeline.BY_NAME["centreline"]
    st = stage_mod.load_stage("x_t")
    assert st.config.route.edges_from_imagery is True
    before = step.params(st)
    text = (stages / "t.toml").read_text(encoding="utf-8")
    (stages / "t.toml").write_text(
        text.replace("[route]\n", "[route]\nedges_from_imagery = false\n", 1), encoding="utf-8"
    )
    st = stage_mod.load_stage("x_t")
    assert st.config.route.edges_from_imagery is False
    assert step.params(st) != before


def test_the_line_every_step_stops_at_its_end_and_takes_it_when_it_falls_on_a_step():
    t, p = resample(np.array([[0, 0], [10, 0], [10, 2.3]]), 0.5)  # 12.3 m
    assert t[-1] == 12.0 and np.allclose(p[-1], [10, 2.0])
    t, p = resample(np.array([[0, 0], [10, 0], [10, 2.5]]), 0.5)  # 12.5 m: the end is a step
    assert t[-1] == 12.5 and np.allclose(p[-1], [10, 2.5])
    assert np.all(np.diff(t) > 0) and len(t) == len(p) == 26


def test_left_is_left_of_travel_in_both_frames():
    east = np.array([[0, 0], [1, 0], [2, 0]], dtype=float)
    assert np.allclose(left_normals(east), [[0, 1]] * 3)  # y north: left of going east is north, +y
    assert np.allclose(left_normals(east, y_south=True), [[0, -1]] * 3)  # y south: north is -y
