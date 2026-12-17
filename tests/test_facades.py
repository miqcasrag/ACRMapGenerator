"""Façades of the building boxes with storeys: the procedural atlas, the templates' acr_facade and which buildings
get them (offline)."""

from types import SimpleNamespace

import numpy as np
import pytest

from acr_map_generator.core.stage import SceneryConfig
from acr_map_generator.export import facades as fa
from acr_map_generator.export import scenery as ex
from acr_map_generator.export.dds import decode_bc1


def test_atlas_is_the_same_every_time_and_its_plaster_tiles():
    a = fa.atlas()
    assert a.shape == (fa.ATLAS, fa.ATLAS, 3) and a.dtype == np.uint8
    assert np.array_equal(a, fa.atlas())
    for k in range(fa.FACADE_COLOURS):  # a plaster row: each cell's edges are bare wall, alike across the joins
        row = slice((k + 1) * fa.CELL + 40, (k + 1) * fa.CELL + 60)
        left, right = a[row, 0].astype(int), a[row, fa.CELL - 1].astype(int)
        assert np.abs(left - right).max() <= 12
        assert np.abs(left.mean(axis=0) - np.array(fa.COLOURS[k][0])).max() < 12


def test_facade_field_cells_inside_their_rows():
    for k in range(fa.FACADE_COLOURS):
        f = fa.facade_field(k)
        assert f["texture"] == fa.TEXTURE and f["bay_m"] == fa.BAY_M and f["floor_m"] == fa.FLOOR_M
        assert len(f["ground"]) == 4 and len(f["window"]) == 3 and len(f["balcony"]) == 1
        for _u0, v0, _u1, v1 in f["ground"]:
            assert 0 < v0 < v1 < 0.25  # the shared ground floor row
        for u0, v0, u1, v1 in f["window"] + f["balcony"]:
            assert 0 < u0 < u1 < 1 and (k + 1) / 4 < v0 < v1 < (k + 2) / 4
            assert (u1 - u0) * fa.ATLAS == pytest.approx(fa.CELL - 2 * fa.INSET, abs=0.01)


def test_write_atlas_bc1_with_mips(tmp_path):
    n = fa.write_atlas(tmp_path)
    data = (tmp_path / fa.TEXTURE).read_bytes()
    mips = sum(max(1, (fa.ATLAS >> i) // 4) ** 2 * 8 for i in range(11))
    assert n == len(data) == 128 + mips
    got = decode_bc1(data[128 : 128 + fa.ATLAS * fa.ATLAS // 2], fa.ATLAS, fa.ATLAS)
    assert np.abs(got.astype(int) - fa.atlas().astype(int)).mean() < 6


@pytest.mark.parametrize(
    ("length", "width", "height", "town", "facade"),
    [
        (20.0, 12.0, 12.0, -1, True),  # a block of flats, no land cover
        (20.0, 12.0, 12.0, 1, True),  # ... in a town
        (20.0, 12.0, 12.0, 0, False),  # ... where the land cover says otherwise (an industrial estate)
        (20.0, 12.0, 4.0, -1, False),  # one storey
        (60.0, 30.0, 10.0, -1, False),  # a shed: wide both ways
        (25.0, 5.0, 12.0, -1, False),  # a thin frame
        (12.0, 8.0, 24.0, -1, False),  # a tower
        (20.0, 14.0, 24.0, -1, False),  # eight storeys and no land cover: too tall to be sure
        (20.0, 14.0, 24.0, 1, True),  # ... in a town
    ],
)
def test_pick_facade(length, width, height, town, facade):
    b = {"x": 10.0, "y": 20.0, "length": length, "width": width, "angle": 0.0}
    got = ex.pick_facade(b, height, town)
    assert (got is not None) == facade
    if facade:
        assert 0 <= got < fa.FACADE_COLOURS and got == ex.pick_facade(b, height, town)


def _road(n=401, hw=3.0):
    x = np.linspace(0, 400, n)
    return np.column_stack([x, np.zeros(n), np.zeros(n)]), (np.full(n, hw), np.full(n, hw))


def _stage(**cfg):
    return SimpleNamespace(
        config=SimpleNamespace(scenery=SceneryConfig(enabled=True, **cfg), location=SimpleNamespace(country="ES"))
    )


def test_a_split_block_has_one_colour_and_the_land_cover_rules():
    cl, hw = _road()
    edge = ex.EdgeDistance(cl, hw)
    blds = [
        {"x": 200.0, "y": 20.0, "length": 70.0, "width": 14.0, "angle": 0.0, "height": 15.0, "ground": 0.0},
        {"x": 100.0, "y": -20.0, "length": 9.0, "width": 7.0, "angle": 0.0, "height": 3.0, "ground": 0.0},
    ]
    out = ex.place(_stage(max_distance_m=60), [], blds, edge, (0, 400))
    pieces = [b for b in out["buildings"] if b["length"] < 40 and b["width"] == 14.0]
    assert len(pieces) == 2 and pieces[0]["facade"] is not None and pieces[0]["facade"] == pieces[1]["facade"]
    assert all(b["house"] is None for b in pieces)
    industry = ex.place(
        _stage(max_distance_m=60), [], blds, edge, (0, 400), town=lambda e, n: np.zeros(len(e), np.int8)
    )
    assert all(b["facade"] is None for b in industry["buildings"])


def test_facade_templates_carry_acr_facade():
    used = {ex.BUILDING_TEMPLATE, fa.facade_template(1)}
    t = ex.templates(used)
    assert "acr_facade" not in t[ex.BUILDING_TEMPLATE]
    assert t[fa.facade_template(1)]["acr_facade"] == fa.facade_field(1)
    shape = t[fa.facade_template(1)]["bodies"][0]["shapes"][0]
    assert shape["acr_wall"] == "PM_WallConcrete" and shape["kind"] == "box"
