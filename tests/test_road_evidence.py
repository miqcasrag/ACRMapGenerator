"""Road evidence for the centre line: the point cloud's intensity strip, and the road-under-trees test."""

import re

import numpy as np

from acr_map_generator.process import centreline as c


def _grid(profile):
    offs = np.arange(-c.HALF, c.HALF + 1e-9, c.D_OFF)
    return offs, np.tile(profile(offs), (5, 1)).astype(float)


def test_dark_strip_is_the_road():
    # asphalt 6 m wide at +2 m, grass (twice as bright) elsewhere
    offs, inten = _grid(lambda o: np.where(np.abs(o - 2.0) <= 3.0, 600.0, 1200.0))
    bonus = c._intensity_bonus(inten)
    assert bonus[0, np.argmin(np.abs(offs - 2.0))] == 1.0  # the strip's middle earns the full bonus
    full = offs[bonus[0] == 1.0]
    assert full.min() >= -1.0 and full.max() <= 5.0  # and only places on the strip do
    assert bonus[0, np.argmin(np.abs(offs + 8.0))] == 0.0  # in the field


def test_light_strip_counts_too():
    offs, inten = _grid(lambda o: np.where(np.abs(o) <= 2.5, 1500.0, 1000.0))  # gravel lighter than both sides
    bonus = c._intensity_bonus(inten)
    assert abs(offs[int(np.argmax(bonus[0]))]) <= 1.0
    assert bonus[0].max() == 1.0


def test_field_edge_is_not_a_road():
    _, inten = _grid(lambda o: np.where(o < 0, 700.0, 1300.0))  # two fields, no strip
    assert c._intensity_bonus(inten).max() == 0.0


def test_no_points_no_bonus():
    _, inten = _grid(lambda o: np.full_like(o, np.nan))
    assert c._intensity_bonus(inten).max() == 0.0
    # half the window without ground points: not enough to judge
    offs, inten = _grid(lambda o: np.where(np.abs(o) <= 2.0, np.nan, 1200.0))
    assert c._intensity_bonus(inten)[0, np.argmin(np.abs(offs))] == 0.0


def test_a_surface_tag_changes_the_surface_step(example_location):
    """The surface step labels the road with the stage file's surfaces: changing them makes it stale."""

    from acr_map_generator import pipeline
    from acr_map_generator.core import stage as stage_mod

    stages = example_location()
    before = pipeline._surface_params(stage_mod.load_stage("x_t"))
    text = (stages / "t.toml").read_text(encoding="utf-8")
    (stages / "t.toml").write_text(
        re.sub(r'^surface = "\w+"', 'surface = "Sand"', text, count=1, flags=re.M), encoding="utf-8"
    )
    after = pipeline._surface_params(stage_mod.load_stage("x_t"))
    assert before != after
