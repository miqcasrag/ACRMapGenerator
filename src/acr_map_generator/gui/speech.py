"""The co-driver's voice in the 3D drive (Pacenotes): the calls read aloud with the system's speech (Windows: the SAPI
voices through System.Speech, which pythonnet, pywebview's own bridge there, loads; Linux: the Piper voices in
tts/ in the app data folder, see tts.py, else espeak-ng). The page's own speech (speechSynthesis) is not dependable in WebView2 and has no
voices in Qt WebEngine, so the page asks here first."""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from collections.abc import Callable
from xml.sax.saxutils import escape

from ..core.files import run_text

_ASSEMBLY = "System.Speech, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"
LEAD_MS = 350  # silence before a call when nothing is being read (the audio device wakes up on it)
_synth = None  # SpeechSynthesizer, made on first use
_failed: str | None = None


def _synthesizer():
    global _synth, _failed
    if _synth is not None or _failed:
        return _synth
    if sys.platform != "win32":
        _failed = "speech: Windows only (Linux: acr-map-generator tts-voice, or espeak-ng)"
        return None
    try:
        import clr  # pythonnet

        clr.AddReference(_ASSEMBLY)
        from System.Speech.Synthesis import SpeechSynthesizer  # type: ignore[import-not-found]

        s = SpeechSynthesizer()
        s.SetOutputToDefaultAudioDevice()
        # an English voice: British first (rally English), else any
        voices = [v.VoiceInfo for v in s.GetInstalledVoices() if v.Enabled]
        for want in ("en-GB", "en-"):
            pick = next((v for v in voices if str(v.Culture).startswith(want)), None)
            if pick is not None:
                s.SelectVoice(pick.Name)
                break
        s.Rate = 2  # -10 .. 10: a co-driver reads briskly
        _synth = s
    except Exception as e:  # noqa: BLE001 - no voice: the page falls back to its own speech
        _failed = f"speech: {e}"
    return _synth


def _linux():
    """The Linux speech: Piper with a voice fetched, else espeak-ng; None without either."""
    return next((b for b in (_piper, _espeak) if b.available()), None)


def piper_to_fetch() -> list[str]:
    """The default Piper voices this machine could read with but has not fetched yet (Piper installed, a player
    there); empty where Piper is not used."""
    from ..tts import DEFAULT_VOICES, installed

    if _piper._player is None:
        return []
    try:
        import piper  # noqa: F401
    except ImportError:
        return []
    have = {v["id"] for v in installed()}
    return [v for v in DEFAULT_VOICES if v not in have]


def voices() -> list[dict]:
    """The system's voices: [{name, lang}] (empty without speech)."""
    if (b := _linux()) is not None:
        return b.voices()
    s = _synthesizer()
    if s is None:
        return []
    return [{"name": v.VoiceInfo.Name, "lang": str(v.VoiceInfo.Culture)} for v in s.GetInstalledVoices() if v.Enabled]


def speak(text: str, voice: str | None = None) -> dict:
    """Read text aloud (queued after what is being read), with a voice by name if given. {ok, voice} or
    {ok: False, error}."""
    if (b := _linux()) is not None:
        return b.speak(str(text), voice)
    s = _synthesizer()
    if s is None:
        return {"ok": False, "error": _failed}
    if voice and voice != s.Voice.Name:
        try:
            s.SelectVoice(voice)
        except Exception as e:  # noqa: BLE001 - a voice gone since
            return {"ok": False, "error": f"speech: {e}"}
    from System import TimeSpan  # type: ignore[import-not-found]
    from System.Speech.Synthesis import PromptBuilder  # type: ignore[import-not-found]

    p = PromptBuilder()
    if str(s.State) == "Ready":
        # silent first: an audio device that sleeps between sounds (Bluetooth, HDMI, power saving) wakes up on the
        # silence, not on the first word. Not needed while it is reading already
        p.AppendBreak(TimeSpan.FromMilliseconds(LEAD_MS))
    p.AppendText(str(text))
    s.SpeakAsync(p)
    return {"ok": True, "voice": s.Voice.Name}


def stop() -> None:
    """Stop reading (the drive paused)."""
    _piper.stop()
    _espeak.stop()
    if _synth is not None:
        _synth.SpeakAsyncCancelAll()


class _Queued:
    """Calls read one after another on a worker thread, each played by its own process; stop() empties the queue and
    ends the one playing. A subclass lists its voices ([{id, name, lang}], English British first by default) and
    starts the process for one call (-> the process and what to do once it ends)."""

    def __init__(self) -> None:
        self._voice: dict | None = None
        self._queue: queue.Queue[tuple[int, dict, str]] = queue.Queue()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._generation = 0  # stop() moves it on: what was queued before is dropped
        self._busy = False
        self._worker: threading.Thread | None = None

    def available(self) -> bool:
        raise NotImplementedError

    def _list(self) -> list[dict]:
        raise NotImplementedError

    def _start(self, voice: dict, text: str, lead: bool) -> tuple[subprocess.Popen, Callable[[], None] | None]:
        raise NotImplementedError

    def voices(self) -> list[dict]:
        return [{"name": v["name"], "lang": v["lang"]} for v in self._list()]

    def speak(self, text: str, voice: str | None = None) -> dict:
        listed = self._list()
        if voice:
            self._voice = next((v for v in listed if v["name"] == voice), None)
            if self._voice is None:
                return {"ok": False, "error": f"speech: no voice {voice!r}"}
        elif self._voice is None:
            # an English voice: British first (rally English), else any
            for want in ("en-GB", "en-"):
                self._voice = next((v for v in listed if v["lang"].startswith(want)), None)
                if self._voice is not None:
                    break
        if self._voice is None:
            return {"ok": False, "error": "speech: no English voice"}
        with self._lock:
            self._queue.put((self._generation, self._voice, text))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name=type(self).__name__, daemon=True)
                self._worker.start()
        return {"ok": True, "voice": self._voice["name"]}

    def _run(self) -> None:
        while True:
            try:
                generation, voice, text = self._queue.get(timeout=30)
            except queue.Empty:
                return  # idle: the next call starts a new worker
            with self._lock:
                if generation != self._generation:
                    continue
                # silent first, when nothing was being read: the audio device wakes up on the silence
                lead = not self._busy
                self._busy = True
            try:
                proc, done = self._start(voice, text, lead)
            except Exception as e:  # noqa: BLE001 - one call not read: the next ones still are
                print(f"speech: {e}")
                with self._lock:
                    self._busy = not self._queue.empty()
                continue
            with self._lock:
                if generation != self._generation:  # stopped while it was being made
                    proc.terminate()
                self._proc = proc
            proc.wait()
            if done is not None:
                done()
            with self._lock:
                self._proc = None
                self._busy = not self._queue.empty()

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
            while not self._queue.empty():
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break
            if self._proc is not None and self._proc.poll() is None:
                self._proc.terminate()
            self._busy = False


class _Espeak(_Queued):
    """espeak-ng (Linux), when there is no Piper voice: each call its own espeak-ng process (it plays through the
    sound server itself)."""

    RATE = 200  # words a minute (espeak-ng's default 175): a co-driver reads briskly

    def __init__(self) -> None:
        super().__init__()
        self._exe = shutil.which("espeak-ng") if sys.platform.startswith("linux") else None
        self._voices: list[dict] | None = None

    def available(self) -> bool:
        return self._exe is not None

    def _list(self) -> list[dict]:
        """`espeak-ng --voices`: Pty, Language, Age/Gender, VoiceName, File, Other languages."""
        if self._voices is not None:
            return self._voices
        try:
            out = run_text([self._exe, "--voices"], timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        found = []
        for line in out.splitlines()[1:]:
            f = line.split()
            if len(f) < 5:
                continue
            ident, name = f[1], f[3].replace("_", " ")
            # en-gb -> en-GB, en-gb-x-rp -> en-GB-x-rp: the page reads the region from the second part
            parts = ident.split("-")
            if len(parts) > 1 and re.fullmatch(r"[a-z]{2}", parts[1]):
                parts[1] = parts[1].upper()
            found.append({"name": name, "lang": "-".join(parts), "id": ident})
        self._voices = found
        return found

    def _start(self, voice: dict, text: str, lead: bool) -> tuple[subprocess.Popen, None]:
        pause = f'<break time="{LEAD_MS}ms"/>' if lead else ""
        ssml = f"<speak>{pause}{escape(text)}</speak>"
        cmd = [self._exe, "-m", "-v", voice["id"], "-s", str(self.RATE), ssml]
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), None


class _Piper(_Queued):
    """Piper (Linux): each call made into a WAV file by the voice model, then played by the sound server's player
    (pw-play, paplay or aplay)."""

    LENGTH_SCALE = 0.85  # < 1 reads faster: a co-driver reads briskly

    def __init__(self) -> None:
        super().__init__()
        self._player = None
        if sys.platform.startswith("linux"):
            self._player = next((p for p in map(shutil.which, ("pw-play", "paplay", "aplay")) if p), None)
        self._models: dict[str, object] = {}  # PiperVoice by voice id, loaded on first use

    def available(self) -> bool:
        if self._player is None:
            return False
        try:
            import piper  # noqa: F401
        except ImportError:
            return False
        return bool(self._list())

    def _list(self) -> list[dict]:
        from ..tts import installed

        return installed()

    def _start(self, voice: dict, text: str, lead: bool) -> tuple[subprocess.Popen, Callable[[], None]]:
        from piper import PiperVoice, SynthesisConfig

        model = self._models.get(voice["id"])
        if model is None:
            model = self._models[voice["id"]] = PiperVoice.load(voice["model"])
        cfg = SynthesisConfig(length_scale=self.LENGTH_SCALE)
        pcm = b"".join(c.audio_int16_bytes for c in model.synthesize(text, syn_config=cfg))
        rate = model.config.sample_rate
        if lead:
            pcm = bytes(2 * (rate * LEAD_MS // 1000)) + pcm  # 16-bit mono silence
        fd, path = tempfile.mkstemp(prefix="acrmg-call-", suffix=".wav")
        with os.fdopen(fd, "wb") as f, wave.open(f, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        proc = subprocess.Popen([self._player, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return proc, lambda: os.unlink(path)


_espeak = _Espeak()
_piper = _Piper()
