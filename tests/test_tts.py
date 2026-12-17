"""Piper voices in data/tts/: listing them, and fetching them without leaving a half-fetched one behind."""

import json

import pytest

from acr_map_generator import tts


def voice(folder, stem, code="en_GB"):
    (folder / f"{stem}.onnx").write_bytes(b"model")
    (folder / f"{stem}.onnx.json").write_text(json.dumps({"language": {"code": code}}))


def test_installed_names_and_languages(tmp_path):
    voice(tmp_path, "en_GB-northern_english_male-medium")
    voice(tmp_path, "en_US-lessac-high", "en_US")
    (tmp_path / "en_GB-alan-medium.onnx").write_bytes(b"model")  # no config: not a voice yet
    assert [(v["id"], v["name"], v["lang"]) for v in tts.installed(tmp_path)] == [
        ("en_GB-northern_english_male-medium", "Piper northern english male", "en-GB"),
        ("en_US-lessac-high", "Piper lessac", "en-US"),
    ]


def test_download_moves_whole_voices_and_skips_those_there(tmp_path, monkeypatch):
    dl = pytest.importorskip("piper.download_voices")
    asked = []

    def fake(name, folder):
        asked.append(name)
        if name == "en_GB-broken-medium":
            (folder / f"{name}.onnx").write_bytes(b"half")
            raise OSError("connection reset")
        voice(folder, name)

    monkeypatch.setattr(dl, "download_voice", fake)
    voice(tmp_path, "en_GB-alan-medium")
    assert tts.download(["en_GB-alan-medium", "en_GB-cori-high"], tmp_path) == ["en_GB-cori-high"]
    assert asked == ["en_GB-cori-high"]
    with pytest.raises(OSError):
        tts.download(["en_GB-broken-medium"], tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "en_GB-alan-medium.onnx",
        "en_GB-alan-medium.onnx.json",
        "en_GB-cori-high.onnx",
        "en_GB-cori-high.onnx.json",
    ]


def test_the_app_offers_the_default_voice_where_piper_reads(monkeypatch):
    import sys
    import types

    from acr_map_generator.gui import speech

    monkeypatch.setattr(speech._piper, "_player", None)
    assert speech.piper_to_fetch() == []  # no player (Windows): Piper not used
    monkeypatch.setattr(speech._piper, "_player", "/usr/bin/pw-play")
    monkeypatch.setitem(sys.modules, "piper", types.ModuleType("piper"))
    monkeypatch.setattr(tts, "installed", lambda folder=None: [])
    assert speech.piper_to_fetch() == ["en_GB-northern_english_male-medium"]
    monkeypatch.setattr(tts, "installed", lambda folder=None: [{"id": "en_GB-northern_english_male-medium"}])
    assert speech.piper_to_fetch() == []  # fetched already
