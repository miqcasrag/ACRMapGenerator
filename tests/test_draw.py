import json

import numpy as np
from pyproj import Transformer

from acr_map_generator.process import draw

X0, Y0 = 700000.0, 6400000.0
TO_LL = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


def _ladder_features():
    """Two parallel roads y = 0 and y = 100 joined at x = 0 and x = 1000 (Lambert-93 around X0, Y0)."""
    xs = np.arange(0, 1001, 50.0)

    def way(coords, **props):
        return {"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": coords}}

    return [
        way([[X0 + x, Y0] for x in xs], highway="secondary"),
        way([[X0 + x, Y0 + 100] for x in xs], highway="track"),
        way([[X0, Y0], [X0, Y0 + 100]], highway="track"),
        way([[X0 + 1000, Y0], [X0 + 1000, Y0 + 100]], highway="track"),
    ]


def _ll(x, y):
    return list(TO_LL.transform(X0 + x, Y0 + y))


def test_legs_follow_the_roads(monkeypatch):
    monkeypatch.setattr(draw, "_cached_roads", lambda provider, area, log: _ladder_features())
    d = draw.Drawer("drawtest", log=lambda *a: None)
    first = d.snap(_ll(3, 4))
    assert first["on_road"] and np.allclose(first["coords"][0], _ll(0, 0), atol=1e-7)
    leg = d.leg(_ll(0, 0), _ll(1000, 104))  # to the far end of the upper road: up at x=0 or x=1000
    assert leg["on_roads"] and len(leg["coords"]) > 3
    assert np.allclose(leg["coords"][-1], _ll(1000, 100), atol=1e-7)
    straight = d.leg(_ll(0, 0), _ll(500, 600))  # 500 m from any road: straight
    assert not straight["on_roads"] and len(straight["coords"]) == 2
    assert not d.leg(_ll(0, 0), _ll(1000, 0), follow_roads=False)["on_roads"]
    json.dumps(leg)  # plain data for the page


def _xy(coords):
    from_ll = Transformer.from_crs("EPSG:4326", "EPSG:2154", always_xy=True)
    return np.array([from_ll.transform(*c) for c in coords]) - [X0, Y0]


def _drawer(monkeypatch):
    monkeypatch.setattr(draw, "_cached_roads", lambda provider, area, log: _ladder_features())
    return draw.Drawer("drawtest", log=lambda *a: None)


def test_a_moved_point_changes_only_the_legs_beside_it(monkeypatch):
    d = _drawer(monkeypatch)
    before, after = _ll(0, 0), _ll(1000, 0)
    r = d.through([before, _ll(520, 108), after], moved=1)  # from the lower road onto the upper one
    assert r["on_roads"] and len(r["legs"]) == 2
    assert r["points"][0] == before and r["points"][2] == after  # exactly where they were
    assert np.allclose(_xy([r["points"][1]]), [[520, 100]], atol=0.01)  # on the road, between two of its nodes
    into, out = (_xy(leg) for leg in r["legs"])
    assert np.allclose(into[-1], out[0]) and (into[1:-1, 0] <= 520).all() and (out[1:-1, 0] >= 520).all()
    assert np.allclose(np.hypot(*np.diff(into, axis=0).T).sum(), 620, atol=0.1)
    json.dumps(r)
    # nothing of it stays in the roads: the next leg is as it was
    assert len(d.leg(_ll(0, 0), _ll(1000, 0))["coords"]) == 21


def test_the_points_beside_keep_their_place_off_the_nodes(monkeypatch):
    d = _drawer(monkeypatch)
    a, b = _ll(120, 3), _ll(870, -2)  # a refined line: some metres off the OSM road, between its nodes
    r = d.through([a, _ll(400, 0), b], moved=1)
    assert r["legs"][0][0] == a and r["legs"][1][-1] == b
    for leg in r["legs"]:  # no turning back to a node behind
        assert (np.diff(_xy(leg)[:, 0]) > 0).all()
    taken_out = d.through([a, b])  # the point between them deleted
    assert taken_out["legs"][0][0] == a and taken_out["legs"][0][-1] == b and taken_out["on_roads"]
    same = d.through([a, _ll(130, 0)], moved=1)  # both between the same two nodes
    assert np.allclose(_xy(same["legs"][0]), [[120, 3], [130, 0]], atol=0.01)


def test_a_moved_point_away_from_the_roads_or_straight(monkeypatch):
    d = _drawer(monkeypatch)
    a, p, b = _ll(0, 0), _ll(500, 600), _ll(1000, 0)
    assert d.through([a, p, b], moved=1) == {"points": [a, p, b], "legs": [[a, p], [p, b]], "on_roads": False}
    near = _ll(500, 20)
    assert d.through([a, near, b], moved=1, follow_roads=False)["legs"] == [[a, near], [near, b]]
    assert d.through([near], moved=0)["legs"] == []  # the only point of a line being drawn


def test_a_leg_goes_on_from_a_point_between_nodes(monkeypatch):
    d = _drawer(monkeypatch)
    at = d.through([_ll(0, 0), _ll(480, 4)], moved=1)["points"][1]
    leg = _xy(d.leg(at, _ll(1000, 0))["coords"])
    assert np.allclose(leg[0], [480, 0], atol=0.01) and (np.diff(leg[:, 0]) > 0).all()


def test_the_roads_around_a_line_are_got_once(monkeypatch):
    asked = []
    monkeypatch.setattr(draw, "_cached_roads", lambda provider, area, log: asked.append(area) or _ladder_features())
    d = draw.Drawer("drawtest", log=lambda *a: None)
    d.roads_around([_ll(0, 0), _ll(9000, 0)])  # longer than the margin around one point
    d.through([_ll(0, 0), _ll(500, 100), _ll(1000, 0)], moved=1)
    d.through([_ll(8000, 0), _ll(9000, 0)], moved=1)
    assert len(asked) == 1


def test_the_long_way_round_stays_in_another_session(monkeypatch, tmp_path):
    """The whole line is saved, not the points it was drawn through: opened elsewhere, a stage goes the way it was
    drawn though the roads have a shorter one."""
    from acr_map_generator.core import route_store
    from acr_map_generator.core import stage as stage_mod
    from acr_map_generator.session import Session

    a, b = _ll(0, 0), _ll(1000, 0)
    drawn = _drawer(monkeypatch).through([a, _ll(500, 100), b], moved=1)["legs"]
    p = stage_mod.new_project("Long Way", "FR")
    s = Session(stage_mod.project_route_file(p))
    s.add_stage("SS1", drawn[0] + drawn[1][1:])  # by the upper road: 1200 m; the lower one is 1000 m
    s.save()

    roads = tmp_path / "roads.geojson"  # both roads, for the match to OSM (the roads' names and surfaces)
    crs = {"type": "name", "properties": {"name": "EPSG:2154"}}
    roads.write_text(json.dumps({"type": "FeatureCollection", "crs": crs, "features": _ladder_features()}))
    opened = Session(stage_mod.project_route_file(p), roads_file=roads)
    shown = opened.preview("SS1")["route"]
    built = route_store.read_line(route_store.stage_folders(p)[0])  # the line the build follows
    for line in (opened.outline("SS1")["trace"], shown, built):
        xy = _xy(line)
        assert np.allclose(np.hypot(*np.diff(xy, axis=0).T).sum(), 1200, atol=1) and xy[:, 1].max() > 99


def _length(leg):
    return np.hypot(*np.diff(_xy(leg), axis=0).T).sum()


def _round_by_the_upper_road():
    """A leg from (0, 0) by the upper road to (900, 0) on the lower one: 1300 m, 900 m by the lower road."""
    return [_ll(0, 0)] + [_ll(x, 100) for x in range(0, 1001, 50)] + [_ll(x, 0) for x in (1000, 950, 900)]


def test_a_detour_stays_when_the_point_after_it_moves(monkeypatch):
    d = _drawer(monkeypatch)
    way = _round_by_the_upper_road()
    to = _ll(850, 5)
    assert np.isclose(_length(d.through([way[0], to], moved=1)["legs"][0]), 850, atol=1)  # the shorter way alone
    leg = d.through([way[0], to], moved=1, ways=[way])["legs"][0]
    assert np.isclose(_length(leg), 1350, atol=1) and leg[:15] == way[:15]
    # the same from the other end, and in the middle of a line
    back = d.through([to, way[0]], moved=0, ways=[way[::-1]])["legs"][0]
    assert np.allclose(_xy(back[::-1]), _xy(leg), atol=0.01)
    both = d.through([way[0], to, _ll(500, 0)], moved=1, ways=[way, [way[-1], _ll(700, 0), _ll(500, 0)]])["legs"]
    assert np.isclose(_length(both[0]), 1350, atol=1) and np.isclose(_length(both[1]), 350, atol=1)


def test_a_kept_detour_does_not_turn_back_on_itself(monkeypatch):
    d = _drawer(monkeypatch)
    way = _round_by_the_upper_road()
    for x, y in ((100, 0), (300, 100), (0, 60), (700, 100)):  # to where the way back is the shorter one
        leg = d.through([way[0], _ll(x, y)], moved=1, ways=[way])["legs"][0]
        xy = _xy(leg)
        steps = np.diff(xy[np.r_[True, np.hypot(*np.diff(xy, axis=0).T) > 0.01]], axis=0)
        turn = (steps[1:] * steps[:-1]).sum(axis=1) / np.hypot(*steps[1:].T) / np.hypot(*steps[:-1].T)
        assert (turn > -0.5).all(), (x, y)
        assert np.allclose(xy[0], 0, atol=0.01) and np.allclose(xy[-1], [x, y], atol=0.01)


def test_a_stretch_drawn_where_there_is_no_road_stays(monkeypatch):
    d = _drawer(monkeypatch)
    way = [_ll(0, 0), _ll(200, 0), _ll(300, -90), _ll(400, 0)] + [_ll(x, 0) for x in range(450, 901, 50)]
    leg = d.through([way[0], _ll(800, 0)], moved=1, ways=[way])["legs"][0]
    assert leg[:4] == way[:4] and np.isclose(_length(leg), _length(way) - 100, atol=1)


def test_a_way_there_and_back_stays(monkeypatch):
    d = _drawer(monkeypatch)
    out = [_ll(x, 0) for x in range(200, 601, 50)]
    for past in (0, 100):  # the point at the place the line set out from, or on its way back to it
        way = out + [_ll(x, 0) for x in range(550, 199 + past, -50)]
        leg = d.through([way[0], _ll(100, 0)], moved=1, ways=[way])["legs"][0]
        assert np.isclose(_length(leg), 900, atol=1) and np.isclose(_xy(leg)[:, 0].max(), 600, atol=0.1)
