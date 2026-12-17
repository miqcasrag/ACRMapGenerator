"""The co-driver's voice on Linux (espeak-ng), with a stand-in espeak-ng that logs what it is asked to read."""

import sys
import time

import pytest

from acr_map_generator.gui.speech import LEAD_MS, _Espeak

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in espeak-ng is a shell script")

VOICES = """Pty Language       Age/Gender VoiceName          File                 Other Languages
 5  af              --/M      Afrikaans          gmw/af
 2  en-gb           --/M      English_(Great_Britain) gmw/en             (en 2)
 5  en-gb-x-rp      --/M      English_(Received_Pronunciation) gmw/en-GB-x-rp       (en 4)
 2  en-us           --/M      English_(America)  gmw/en-US            (en 3)
"""


@pytest.fixture
def espeak(tmp_path):
    """An _Espeak on a stand-in espeak-ng: `--voices` prints VOICES, anything else is logged (its last argument, the
    SSML, one line a call) and takes 0.3 s, like reading."""
    log = tmp_path / "said.txt"
    (tmp_path / "voices.txt").write_text(VOICES)
    exe = tmp_path / "espeak-ng"
    exe.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = "--voices" ]; then cat "{tmp_path / "voices.txt"}"; exit 0; fi\n'
        f'for a; do last="$a"; done; echo "$3 $last" >> "{log}"; sleep 0.3\n'
    )
    exe.chmod(0o755)
    e = _Espeak()
    e._exe = str(exe)
    return e, log


def said(log, n, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        lines = log.read_text().splitlines() if log.exists() else []
        if len(lines) >= n:
            return lines
        time.sleep(0.05)
    return log.read_text().splitlines() if log.exists() else []


def test_voices_listed_with_region_and_british_first(espeak):
    e, _ = espeak
    assert e.voices() == [
        {"name": "Afrikaans", "lang": "af"},
        {"name": "English (Great Britain)", "lang": "en-GB"},
        {"name": "English (Received Pronunciation)", "lang": "en-GB-x-rp"},
        {"name": "English (America)", "lang": "en-US"},
    ]
    assert e.speak("one")["voice"] == "English (Great Britain)"


def test_calls_read_one_after_another_silence_only_first(espeak):
    e, log = espeak
    assert e.speak("four left")["ok"]
    assert e.speak("into six right & don't cut")["ok"]
    lines = said(log, 2)
    assert lines[0] == f'en-gb <speak><break time="{LEAD_MS}ms"/>four left</speak>'
    assert lines[1] == "en-gb <speak>into six right &amp; don't cut</speak>"  # queued behind: no silence, escaped


def test_voice_by_name_and_unknown_voice(espeak):
    e, log = espeak
    assert e.speak("square right", "English (America)") == {"ok": True, "voice": "English (America)"}
    assert said(log, 1)[0].startswith("en-us ")
    assert not e.speak("x", "Nobody")["ok"]


def test_stop_drops_what_is_queued(espeak):
    e, log = espeak
    for t in ("one", "two", "three"):
        e.speak(t)
    time.sleep(0.1)  # "one" is being read
    e.stop()
    time.sleep(0.8)
    assert len(log.read_text().splitlines()) == 1
    e.speak("after")  # reads again, with the silence first
    assert said(log, 2)[1] == f'en-gb <speak><break time="{LEAD_MS}ms"/>after</speak>'
