from pathlib import Path


def test_clips_are_indexed_by_call_and_place(tmp_path):
    from acr_map_generator.codriver import clip_index

    for name in (
        "PN_Right2_Any_Any_1.ogg",
        "PN_Right2_Any_End_1.ogg",
        "PN_Right2_Any_End_2.ogg",
        "PN_Into-Right2_Any_Mid_1.ogg",
        "other.ogg",
    ):
        (tmp_path / name).write_bytes(b"")
    idx = clip_index(tmp_path)
    assert idx == {
        "Into-Right2": {"Mid": ["PN_Into-Right2_Any_Mid_1.ogg"]},
        "Right2": {"Any": ["PN_Right2_Any_Any_1.ogg"], "End": ["PN_Right2_Any_End_1.ogg", "PN_Right2_Any_End_2.ogg"]},
    }


def test_the_game_is_found_where_told(tmp_path, monkeypatch):
    from acr_map_generator import codriver

    bank = tmp_path / codriver.BANK
    bank.parent.mkdir(parents=True)
    bank.write_bytes(b"")
    assert codriver.find_game(tmp_path) == tmp_path
    monkeypatch.setenv("ACRMG_ACR_DIR", str(tmp_path))
    assert codriver.find_game() == tmp_path
    assert codriver.find_game(Path(tmp_path / "nowhere")) == tmp_path  # a wrong folder: the environment's
