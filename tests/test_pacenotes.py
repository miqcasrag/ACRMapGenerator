"""Pacenotes on synthetic roads: corners found, direction and severity, robust to centreline jitter."""

import numpy as np
import pytest

from acr_map_generator.export.pacenotes import make_pacenotes, severity


def _road(segments, step=0.5):
    """segments: [("straight", length) | ("arc", radius, degrees_left_positive)] -> (plan points, distances)"""
    pts, h = [np.zeros(2)], 0.0
    for seg in segments:
        if seg[0] == "straight":
            for _ in range(int(seg[1] / step)):
                pts.append(pts[-1] + step * np.array([np.cos(h), np.sin(h)]))
        else:
            r, deg = seg[1], seg[2]
            n = int(abs(np.radians(deg)) * r / step)
            dh = np.radians(deg) / n
            for _ in range(n):
                h += dh
                pts.append(pts[-1] + step * np.array([np.cos(h), np.sin(h)]))
    p = np.array(pts)
    return p, np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]


ROAD = [("straight", 300), ("arc", 40, 90), ("straight", 250), ("arc", 6, -170), ("straight", 300)]


def _corners(p, s):
    pn = make_pacenotes(p, s, 100.0, s[-1] - 100.0, 0.0)
    return [t for t in pn["tokens"] if t["kind"] == "corner"], pn


def test_two_corners_direction_and_severity():
    corners, pn = _corners(*_road(ROAD))
    assert [c["direction"] for c in corners] == ["left", "right"]
    assert corners[1]["severity"] == "hairpin"
    assert pn["tokens"][-1]["kind"] == "finish"
    # read points come before their corners, on the gate scale (origin 0 here)
    assert all(c["gate_distance"] <= 100 + c["corner_start_m"] for c in corners)


def test_jitter_adds_no_corners():
    p, s = _road(ROAD)
    rng = np.random.default_rng(1)
    noisy = p + rng.normal(0, 0.2, p.shape)  # LiDAR-like lateral jitter
    assert len(_corners(noisy, s)[0]) == len(_corners(p, s)[0])


def test_severity_scale():
    assert severity(10, 200) == "6"
    assert severity(20, 80) == "4"
    assert severity(90, 20) == "2"
    assert severity(170, 6) == "hairpin"
    assert severity(170, 14) == "hairpin"  # smoothing widens hairpins
    assert severity(90, 12) == "1"  # no automatic square


def test_long_chains_are_split():
    # eight short S-bends 30 m apart: one call would drift, so they must be split
    segs = [("straight", 300)]
    for i in range(8):
        segs += [("arc", 30, 60 if i % 2 else -60), ("straight", 30)]
    segs += [("straight", 300)]
    p, s = _road(segs)
    corners, _ = _corners(p, s)
    per_call = {}
    for c in corners:
        per_call.setdefault(c["call"], []).append(c)
    assert len(corners) >= 6
    assert max(len(v) for v in per_call.values()) <= 4


def _bend_road():
    # 400 m straight, a 90° left bend of radius 30 m, then 400 m straight (east/north plan)
    a = np.column_stack([np.arange(0, 400, 2.0), np.zeros(200)])
    th = np.linspace(0, np.pi / 2, 30)
    b = np.column_stack([400 + 30 * np.sin(th), 30 - 30 * np.cos(th)])
    c = np.column_stack([np.full(200, 430.0), 30 + np.arange(2, 402, 2.0)])
    plan = np.vstack([a, b, c])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(plan, axis=0).T))]
    return plan, s


def test_hand_edits_change_delete_and_add_calls():
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    corners = lambda pn: [t for t in pn["tokens"] if t["kind"] == "corner"]  # noqa: E731
    auto = corners(make_pacenotes(plan, s, 0.0, s[-1], 0.0))
    assert len(auto) == 1 and auto[0]["direction"] == "left" and not auto[0]["edited"]
    bend = (421.0, 9.0)  # a point on the bend
    edited = corners(
        make_pacenotes(
            plan,
            s,
            0.0,
            s[-1],
            0.0,
            edits=[{"xy": bend, "severity": "hairpin", "cut": "dont_cut", "plus_minus": "minus", "index": 0}],
        )
    )
    assert (
        edited[0]["severity"] == "hairpin"
        and edited[0]["modifiers"] == ["minus", "dont_cut"]
        and edited[0]["edit_index"] == 0
    )
    assert corners(make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": bend, "delete": True}])) == []
    added = corners(
        make_pacenotes(
            plan, s, 0.0, s[-1], 0.0, edits=[{"xy": (200.0, 0.0), "add": True, "severity": "6", "direction": "right"}]
        )
    )
    assert [(t["direction"], t["severity"]) for t in added] == [
        ("right", "6"),
        ("left", auto[0]["severity"]),
    ]  # in road order
    assert added[0]["added"] and abs(added[0]["corner_start_m"] - 190.0) <= 2.0


def test_a_removal_takes_the_found_corner_not_a_call_added_beside_it():
    # a call added by hand on the found bend, then the found one removed (several times, as repeated clicks did):
    # the removal must take the found corner, never the added call, or the found one comes back as a zombie
    plan, s = _bend_road()
    bend = (421.0, 9.0)
    added = {"xy": bend, "add": True, "severity": "5", "direction": "right", "index": 0}
    removals = [{"xy": bend, "delete": True, "index": k} for k in (1, 2, 3)]
    toks = [
        t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[added, *removals])["tokens"] if t["kind"] == "corner"
    ]
    assert [(t["severity"], t.get("added"), t["edit_index"]) for t in toks] == [("5", True, 0)]


def test_words_after_a_corner_and_a_moved_call():
    import pytest
    from pydantic import ValidationError

    from acr_map_generator.core.stage import PacenoteEdit
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    bend = (421.0, 9.0)
    toks = [
        t
        for t in make_pacenotes(
            plan,
            s,
            0.0,
            s[-1],
            0.0,
            edits=[
                {
                    "xy": bend,
                    "extras": ["AtJunction", "Narrows"],
                    "length": "long",
                    "change": "tighten2_late",
                    "cut": "dont_cut",
                }
            ],
        )["tokens"]
        if t["kind"] == "corner"
    ]
    assert toks[0]["extras"] == ["Narrows", "AtJunction"]  # the game's order: the corner's details first
    assert toks[0]["modifiers"] == ["long", "tighten2", "late", "dont_cut"]  # its shape, then the cut
    with pytest.raises(ValidationError):
        PacenoteEdit(at=(3.0, 44.0), extras=["Banana"])
    # a moved call: removed where it was found, added where it was dropped, with its grade
    moved = [{"xy": bend, "delete": True}, {"xy": (200.0, 0.0), "add": True, "severity": "3", "direction": "left"}]
    toks = [t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=moved)["tokens"] if t["kind"] == "corner"]
    assert [(t["severity"], round(t["corner_start_m"])) for t in toks] == [("3", 190)]


def test_words_on_either_side_of_the_corner():
    from acr_map_generator.core.stage import PacenoteEdit

    plan, s = _bend_road()
    bend = (421.0, 9.0)

    def words(ed):
        tok = next(t for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[ed])["tokens"] if t["kind"] == "corner")
        return tok.get("pre", []), tok.get("extras", [])

    # as chosen: before it in that order; after it, its shape first. A brake after it is an early call for the next
    # corner, as the game's "Right4 Brake | Into Left3"
    assert words({"xy": bend, "pre": ["Caution"], "extras": ["Brake", "Narrows"]}) == (
        ["Caution"],
        ["Narrows", "Brake"],
    )
    assert words({"xy": bend, "pre": ["OverCrest", "Caution"]}) == (["OverCrest", "Caution"], [])
    # an edit written before words had a side: its warnings go before the corner, as they were said
    old = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["OverCrest", "Brake", "Caution"]})
    assert (old.pre, old.extras) == (["Caution", "Brake"], ["OverCrest"])
    # one with its sides (pre given, even empty) stays as it is
    new = PacenoteEdit.model_validate({"at": [3.0, 44.0], "pre": [], "extras": ["OverCrest", "Brake"]})
    assert (new.pre, new.extras) == ([], ["OverCrest", "Brake"])


def test_a_call_added_by_hand_gets_the_bend_there():
    from acr_map_generator.export.pacenotes import guess_corner

    plan, s = _bend_road()
    g = guess_corner(plan, s, (421.0, 9.0))  # on the 90° left bend, radius 30 m
    assert g["direction"] == "left" and 40 <= g["angle"] <= 100 and g["severity"] in ("2", "3")
    mirrored = plan * [1, -1]  # the same road turning right
    assert guess_corner(mirrored, s, (421.0, -9.0))["direction"] == "right"


def test_edits_live_beside_the_stage_file(example_location):

    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    stages = example_location()
    before = (stages / "t.toml").read_text(encoding="utf-8")
    edits = [{"at": [3.09, 44.87], "severity": "3", "extras": ["AtJunction"]}, {"at": [3.1, 44.88], "delete": True}]
    builds.set_pacenote_edits("x_t", edits)
    assert (stages / "t.toml").read_text(encoding="utf-8") == before  # the stage file is left alone
    assert len(stage_mod.load_stage("x_t").config.pacenotes.edits) == 2  # the build reads them from beside it
    (stages / "t.pacenotes.fast.json").write_text('{"schema": "acrmg/pacenotes", "edits": []}', encoding="utf-8")
    assert len(stage_mod.load_stage("x_t").config.pacenotes.edits) == 2  # a version an earlier app kept: not read


def test_a_warning_put_after_the_corner_reads_back_after_it(example_location):
    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    example_location()
    builds.set_pacenote_edits("x_t", [{"at": [3.09, 44.87], "pre": [], "extras": ["OverCrest", "Brake"]}])
    e = stage_mod.load_stage("x_t").config.pacenotes.edits[0]
    assert (e.pre, e.extras) == ([], ["OverCrest", "Brake"])  # not moved before it, as an edit of before would be


def test_changes_wait_for_save(example_location):
    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    def in_use():
        return [e.severity for e in stage_mod.load_stage("x_t").config.pacenotes.edits]

    example_location()
    one = [{"at": [3.09, 44.87], "severity": "3"}]
    four = [{"at": [3.09, 44.87], "severity": "4"}]
    builds.change_pacenote_edits("x_t", one)
    assert in_use() == [] and builds.unsaved_pacenotes() == ["x_t"]  # the build does not see it before Save
    assert builds.save_pacenote_drafts(["x_t"]) == ["x_t"]  # the app's Save
    assert in_use() == ["3"] and builds.unsaved_pacenotes() == []
    builds.change_pacenote_edits("x_t", four)
    builds.save_pacenote_drafts(["x_t"])
    assert in_use() == ["4"]


def test_a_change_back_to_the_edits_in_use_drops_the_draft(example_location):
    from acr_map_generator import builds

    example_location()
    one = [{"at": [3.09, 44.87], "severity": "3"}]
    builds.change_pacenote_edits("x_t", one)
    assert builds.pacenote_draft("x_t") is not None
    builds.change_pacenote_edits("x_t", [])  # Ctrl+Z: as saved
    assert builds.pacenote_draft("x_t") is None and builds.unsaved_pacenotes() == []


def test_edits_of_before_take_the_cut_and_drop_gone_words():
    from acr_map_generator.core.stage import PacenoteEdit

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "dont_cut": True, "extras": ["AtJunction", "Dont", "Pole"]})
    assert e.cut == "dont_cut" and e.extras == ["AtJunction"]
    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["SmallCut", "OverCrest"]})
    assert e.cut == "small_cut" and e.extras == ["OverCrest"]
    assert PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "severity": "kinks"}).severity == "kinks"
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "severity": "kink"})  # a side is needed
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "severity": "7"})


def test_call_labels_are_the_games():
    from acr_map_generator.export.pacenotes import call_label

    c = {
        "kind": "corner",
        "severity": "3",
        "direction": "right",
        "modifiers": ["minus", "dont_cut"],
        "extras": ["OverCrest"],
    }
    assert call_label(c) == "3R- DC OverCrest"
    assert call_label({"kind": "corner", "severity": "kinks", "direction": "left"}) == "Kinks"
    assert call_label({"kind": "corner", "severity": "kink", "direction": "left"}) == "KinkL"


def test_wide_hairpins_are_offered_as_open_ones():
    from acr_map_generator.export.pacenotes import hairpin_kind

    assert hairpin_kind(170, 15.0) == "open_hairpin"
    assert hairpin_kind(170, 10.0) is None  # a plain hairpin
    assert hairpin_kind(170, 7.0) is None  # acute ones are not offered (too few in the stock tables)
    assert hairpin_kind(60, 15.0) is None  # not a hairpin at all


def test_linked_corners_say_into_or_and_as_the_builder_does():
    from acr_map_generator.export.pacenotes import into_max_m, link_words

    lim = into_max_m()
    toks = [
        {"call": 1, "kind": "corner", "corner_start_m": 0.0, "corner_end_m": 20.0},
        {"call": 1, "kind": "corner", "corner_start_m": 20.0 + lim - 1, "corner_end_m": 60.0},
        {"call": 1, "kind": "corner", "corner_start_m": 60.0 + lim + 5, "corner_end_m": 100.0},
        {"call": 2, "kind": "corner", "corner_start_m": 101.0, "corner_end_m": 120.0},
    ]
    link_words(toks)
    assert [t.get("link") for t in toks] == [None, "into", "and", None]


def _two_bends(gap):
    # 300 m straight, a 90° left bend (r 30 m), gap m straight, a 90° right bend (r 30 m), 300 m straight
    pts, h, p = [], 0.0, np.zeros(2)

    def go(length, turn=0.0, r=30.0):
        nonlocal h, p
        n = int(length / 2)
        for _ in range(n):
            if turn:
                h += turn / n
            p = p + 2.0 * np.array([np.cos(h), np.sin(h)])
            pts.append(p.copy())

    go(300)
    go(np.pi / 2 * 30, np.pi / 2)
    go(gap)
    go(np.pi / 2 * 30, -np.pi / 2)
    go(300)
    plan = np.array(pts)
    return plan, np.r_[0, np.cumsum(np.hypot(*np.diff(plan, axis=0).T))]


def test_the_link_to_the_next_corner_can_be_chosen():
    plan, s = _two_bends(70.0)
    base = make_pacenotes(plan, s, 0.0, s[-1], 0.0)
    corners = [tk for tk in base["tokens"] if tk["kind"] == "corner"]
    assert len(corners) >= 2
    first = corners[0]
    k = int(round((first["corner_start_m"] + first["corner_end_m"]) / 2 / 2.0))
    xy = (float(np.interp(k * 2.0, s, plan[:, 0])), float(np.interp(k * 2.0, s, plan[:, 1])))
    linked = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": xy, "link_next": "and", "index": 0}])
    second = [tk for tk in linked["tokens"] if tk["kind"] == "corner"][1]
    assert second["call"] == 1 and second["subcall"] == 2 and second["link"] == "and"
    apart = make_pacenotes(plan, s, 0.0, s[-1], 0.0, edits=[{"xy": xy, "link_next": "none", "index": 0}])
    assert [tk for tk in apart["tokens"] if tk["kind"] == "corner"][1]["call"] == 2


def test_words_go_where_the_game_says_them():
    from acr_map_generator.export.pacenotes import _words, call_label

    w = _words(["SlowDown", "Narrows"], ["Caution", "Brake"])
    assert w == {"pre": ["Caution", "Brake"], "extras": ["Narrows", "SlowDown"]}  # the shape first after the corner
    tok = {
        "kind": "corner",
        "severity": "hairpin",
        "direction": "left",
        "modifiers": ["long", "opens", "dont_cut"],
        **w,
    }
    assert call_label(tok) == "Caution Brake HPL Long Opens DC Narrows SlowDown"


def test_shape_words_of_before_become_the_shape():
    from acr_map_generator.core.stage import PacenoteEdit

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "extras": ["Long", "Tighten2", "Late", "AtJunction", "Opens"]})
    assert (e.length, e.change, e.extras) == ("long", "tighten2_late", ["AtJunction"])


def test_every_grade_is_listed_once_in_order():
    from acr_map_generator.core.pacenote_words import GRADE_ORDER, GRADES

    assert sorted(GRADE_ORDER) == sorted(GRADES) and GRADE_ORDER[:3] == ("flat", "kink", "6")


def test_a_call_of_words_alone_has_no_corner():
    from acr_map_generator.core.stage import PacenoteEdit
    from acr_map_generator.export.pacenotes import call_label, link_words, make_pacenotes

    e = PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True, "extras": ["Caution", "Jump"]})
    assert e.severity is None and (e.pre, e.extras) == (["Caution"], ["Jump"])
    with pytest.raises(ValueError):
        PacenoteEdit.model_validate({"at": [3.0, 44.0], "add": True})  # neither a corner nor words
    plan, s = _bend_road()
    pn = make_pacenotes(
        plan, s, 0.0, s[-1], 0.0, edits=[{"xy": (200.0, 0.0), "add": True, "pre": ["Caution"], "extras": ["Jump"]}]
    )
    note = [t for t in pn["tokens"] if t["kind"] == "note"]
    assert len(note) == 1 and "severity" not in note[0] and "direction" not in note[0]
    assert note[0]["pre"] == ["Caution"] and note[0]["extras"] == ["Jump"] and note[0]["added"]
    assert (
        abs(note[0]["corner_start_m"] - 196.0) <= 2.0 and len([t for t in pn["tokens"] if t["kind"] == "corner"]) == 1
    )
    assert call_label(note[0]) == "Caution Jump"
    # linked to a corner in its call: "caution, jump, into 6R"
    pn = make_pacenotes(
        plan, s, 0.0, s[-1], 0.0,
        edits=[{"xy": (200.0, 0.0), "add": True, "extras": ["Jump"], "link_next": "into"},
               {"xy": (210.0, 0.0), "add": True, "severity": "6", "direction": "right"}],
    )  # fmt: skip
    link_words(pn["tokens"])
    first = [t for t in pn["tokens"] if t["kind"] in ("note", "corner")][:2]
    assert [t["kind"] for t in first] == ["note", "corner"] and first[0]["call"] == first[1]["call"]
    assert first[1]["link"] == "into"


def test_versions_of_a_stages_calls(example_location):
    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import MAX_VERSIONS, pacenote_versions
    from acr_map_generator.core import stage as stage_mod

    def in_use():
        return [e.severity for e in stage_mod.load_stage("x_t").config.pacenotes.edits]

    example_location()
    mine = [{"at": [3.09, 44.87], "severity": "3"}]
    five = [{"at": [3.09, 44.87], "severity": "5"}]
    builds.set_pacenote_edits("x_t", mine)
    assert pacenote_versions("x_t") == {"name": "", "at": 0, "others": []}
    # a new one in use, the other beside it; nothing in use changes before Save
    both = {"name": "자동", "at": 1, "others": [{"name": "Mine", "edits": mine, "crests": False}]}
    builds.change_pacenote_edits("x_t", [], both, True)
    assert in_use() == ["3"]
    builds.save_pacenote_drafts(["x_t"])
    v = pacenote_versions("x_t")
    assert in_use() == [] and (v["name"], v["at"], v["others"][0]["name"]) == ("자동", 1, "Mine")
    assert v["others"][0]["edits"][0]["severity"] == "3" and v["others"][0]["crests"] is False
    # a change that says nothing of the others leaves them
    builds.change_pacenote_edits("x_t", five)
    builds.save_pacenote_drafts(["x_t"])
    assert in_use() == ["5"] and pacenote_versions("x_t") == v
    # the same edits without the other version is a change to save; back to it, none
    builds.change_pacenote_edits("x_t", five, None)
    assert builds.unsaved_pacenotes() == ["x_t"] and pacenote_versions("x_t")["others"] == []
    builds.change_pacenote_edits("x_t", five, v)
    assert builds.unsaved_pacenotes() == []
    with pytest.raises(ValueError, match="versions"):
        builds.change_pacenote_edits("x_t", five, {"others": [{"name": str(k)} for k in range(MAX_VERSIONS)]})


def test_gentle_bends():
    """6s, flats and kinks: only when asked for, so calls changed by hand before them stay as they were."""
    road = [("straight", 300), ("arc", 180, 10), ("straight", 300), ("arc", 300, -8), ("straight", 300)]
    road += [
        ("arc", 130, 10),
        ("straight", 12),
        ("arc", 130, -10),
        ("straight", 12),
        ("arc", 130, 10),
        ("straight", 300),
    ]
    plan, s = _road(road)
    call = lambda **k: [  # noqa: E731
        (t["severity"], t["direction"])
        for t in make_pacenotes(plan, s, 0.0, s[-1], 0.0, **k)["tokens"]
        if t["kind"] == "corner"
    ]
    assert call() == []
    assert call(gentle=True) == [("6", "left"), ("flat", "right"), ("kinks_starting", "left")]
    # a tight corner is graded as before
    plan, s = _road(ROAD)
    assert call(gentle=True) == call()


def _hump(s, at, drop):
    """Heights with a crest at `at`: up to it and down after, `drop` of grade lost there, level far away."""
    up = drop / 2
    return np.interp(s, [at - 80.0, at, at + 80.0], [0.0, 80.0 * up, 0.0])


def _notes(pn):
    return [t for t in pn["tokens"] if t["kind"] == "note"]


def test_crests_and_jumps_are_found_from_the_heights():
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    call = lambda z, **k: make_pacenotes(plan, s, 0.0, s[-1], 0.0, z=z, **k)  # noqa: E731
    assert _notes(call(np.zeros(len(s)))) == [] == _notes(make_pacenotes(plan, s, 0.0, s[-1], 0.0))
    crest, jump = _notes(call(_hump(s, 250.0, 0.035))), _notes(call(_hump(s, 250.0, 0.2)))
    assert [t["extras"] for t in crest + jump] == [["Crest"], ["Jump"]]
    assert abs((jump[0]["corner_start_m"] + jump[0]["corner_end_m"]) / 2 - 250.0) <= 4.0
    assert not jump[0]["edited"] and "added" not in jump[0]
    # the same crest right after the standing start is nothing: the car is slow there
    assert _notes(call(_hump(s, 30.0, 0.07))) == []
    # in the bend it goes with the corner, after it
    pn = call(_hump(s, 424.0, 0.9))
    corner = next(t for t in pn["tokens"] if t["kind"] == "corner")
    assert corner["extras"] == ["OverJump"] and not corner["edited"] and _notes(pn) == []


def test_hand_edits_win_over_the_automatic_crests():
    from acr_map_generator.export.pacenotes import make_pacenotes

    plan, s = _bend_road()
    z = _hump(s, 250.0, 0.2)
    call = lambda z, *e: make_pacenotes(plan, s, 0.0, s[-1], 0.0, z=z, edits=list(e))  # noqa: E731
    here = {"xy": (250.0, 0.0), "index": 0}
    assert _notes(call(z, {**here, "delete": True})) == [] == _notes(call(z, {**here, "no_words": True}))
    changed = _notes(call(z, {**here, "extras": ["OverCrest"]}))
    assert [t["extras"] for t in changed] == [["OverCrest"]] and changed[0]["edit_index"] == 0
    assert [t["extras"] for t in _notes(call(z, {**here, "link_next": "none"}))] == [["Jump"]]
    # a crest called by hand near it: the same place, called once
    near = _notes(call(z, {"xy": (215.0, 0.0), "add": True, "extras": ["Jump"], "index": 0}))
    assert len(near) == 1 and near[0]["added"]
    # other words near it don't take it away
    assert len(_notes(call(z, {"xy": (215.0, 0.0), "add": True, "extras": ["KeepMiddle"], "index": 0}))) == 2
    # made a corner
    toks = call(z, {**here, "severity": "6", "direction": "left"})["tokens"]
    assert [t["extras"] for t in toks if t["kind"] == "corner" and t["severity"] == "6"] == [["OverJump"]]
    # a corner's words: kept when only its grade changes, gone when there are to be none
    z, bend = _hump(s, 424.0, 0.9), {"xy": (421.0, 9.0), "index": 0}
    corner = lambda *e: next(t for t in call(z, *e)["tokens"] if t["kind"] == "corner")  # noqa: E731
    assert corner({**bend, "severity": "5"})["extras"] == ["OverJump"]
    assert "extras" not in corner({**bend, "no_words": True})
    assert corner({**bend, "extras": ["AtJunction"]})["extras"] == ["AtJunction"]


def test_the_grip_follows_the_surface():
    from acr_map_generator.export.pacenotes import GRIP, road_grip

    runs = [{"from_m": 0.0, "surface": "TarmacSmooth"}, {"from_m": 50.0, "surface": "GravelHard"}]
    g = road_grip(runs, np.array([0.0, 49.0, 50.0, 90.0]))
    assert g.tolist() == [GRIP["Tarmac"]] * 2 + [GRIP["Gravel"]] * 2


def test_calls_edited_before_there_were_crests_stay_as_they_were(example_location):
    import json

    from acr_map_generator import builds
    from acr_map_generator.builds.pacenotes import pacenote_crests, pacenote_versions

    stages = example_location()
    mine = [{"at": [3.09, 44.87], "severity": "3"}]
    assert pacenote_crests("x_t")  # nothing by hand: the automatic calls, with them
    builds.change_pacenote_edits("x_t", mine)
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_crests("x_t")  # a first edit keeps them
    old = {"schema": "acrmg/pacenotes", "version": 1, "stage": "x_t", "edits": mine}
    (stages / "t.pacenotes.json").write_text(json.dumps(old), encoding="utf-8")
    assert not pacenote_crests("x_t")
    builds.change_pacenote_edits("x_t", mine + [{"at": [3.1, 44.88], "delete": True}])
    assert not pacenote_crests("x_t")
    # generated again: the new set has them, the earlier one beside it does not
    builds.change_pacenote_edits(
        "x_t", [], {"name": "New", "at": 1, "others": [{"edits": mine, "crests": False}]}, True
    )
    builds.save_pacenote_drafts(["x_t"])
    assert pacenote_crests("x_t") and pacenote_versions("x_t")["others"][0]["crests"] is False
