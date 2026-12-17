"""Piper voices for the co-driver on Linux (the app's 3D drive): neural text-to-speech that runs on this machine
(https://github.com/OHF-Voice/piper1-gpl). The voice models (~60 MB each, from huggingface.co/rhasspy/piper-voices,
each with its own licence in its model card) go into the app data folder, tts/ (core/paths.py);
`acr-map-generator tts-voice` fetches them."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from .core.paths import app_data_dir

TTS_DIR = app_data_dir() / "tts"
# its model card: trained on CC BY-SA 4.0 recordings (openslr 83). Not alan: "all rights reserved, not for commercial use"
DEFAULT_VOICES = ("en_GB-northern_english_male-medium",)


def installed(folder: Path = TTS_DIR) -> list[dict]:
    """The voices in the folder: [{id, name, lang, model}], name e.g. "Piper northern english male", lang e.g. "en-GB"."""
    found = []
    for model in sorted(folder.glob("*.onnx")):
        config = model.with_name(model.name + ".json")
        if not config.exists():
            continue
        try:
            code = json.loads(config.read_text(encoding="utf-8"))["language"]["code"]  # en_GB
        except (OSError, ValueError, KeyError, TypeError):
            continue
        parts = model.stem.split("-")  # en_GB-northern_english_male-medium
        speaker = parts[1].replace("_", " ") if len(parts) == 3 else model.stem
        found.append({"id": model.stem, "name": f"Piper {speaker}", "lang": code.replace("_", "-"), "model": model})
    return found


def download(voices: list[str] | tuple[str, ...] = DEFAULT_VOICES, folder: Path = TTS_DIR) -> list[str]:
    """Fetch the voices (model and config) into the folder; each into a temporary folder first, so a fetch cut short
    leaves nothing behind. -> the voices fetched (those already there are skipped)."""
    from piper.download_voices import download_voice

    folder.mkdir(parents=True, exist_ok=True)
    fetched = []
    for voice in voices:
        if (folder / f"{voice}.onnx").exists() and (folder / f"{voice}.onnx.json").exists():
            continue
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            download_voice(voice, Path(tmp))
            for f in Path(tmp).iterdir():
                shutil.move(f, folder / f.name)
        fetched.append(voice)
    return fetched


def available(prefix: str = "en_") -> list[str]:
    """The voices Piper has (its voices.json, online), those whose language starts with prefix."""
    from urllib.request import urlopen

    from piper.download_voices import VOICES_JSON

    with urlopen(VOICES_JSON) as r:
        return sorted(v for v in json.load(r) if v.startswith(prefix))
