"""The co-driver's own voice for the app's 3D drive: the recorded calls of Assetto Corsa Rally, extracted from the
user's own install (tools/codriver-voice, an FMOD bank reader) into the app data folder, codriver/voiceNN/
(core/paths.py). Nothing of the game is in this repository; `acr-map-generator codriver-voice` does the extracting.

The bank holds every call once per voice (language / co-driver). In game 0.7 voices 3 and 4 are the two English
co-drivers (EN0, EN1) and 5 a part of one (found with the Windows en-US speech recognizer: "two right", "square
right"); `--list` shows them all."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .core.paths import INSTALL_DIR, app_data_dir

CODRIVER_DIR = app_data_dir() / "codriver"
BANK = Path("acr/Content/FMod/Desktop/Dialogue/General/FMB_Pacenotes.assets.bank")
TOOL = INSTALL_DIR / "tools" / "codriver-voice"
EXE = ".exe" if sys.platform == "win32" else ""
FINISHED = INSTALL_DIR / "prebuilt" / "codriver-voice" / f"codriver-voice{EXE}"  # in the Windows package
ENGLISH = (3, 4, 5)
CLIP = re.compile(r"^PN_(.+)_Any_(Any|Start|Mid|End)_(\d+)\.ogg$")


def find_game(given: str | Path | None = None) -> Path | None:
    """The Assetto Corsa Rally folder: the one given, ACRMG_ACR_DIR, the one chosen in the app's Settings ("acr_dir"),
    or a Steam library that has it."""
    from .core.paths import load_settings

    for c in (given, os.environ.get("ACRMG_ACR_DIR"), load_settings().get("acr_dir")):
        if c and (Path(c) / BANK).exists():
            return Path(c)
    libs: list[Path] = []
    if os.name != "nt":
        home = Path.home()
        # the Steam clients of Linux: the own one, and Flatpak's, each with its libraries listed
        steam_roots = (
            home / ".steam" / "steam",
            home / ".local" / "share" / "Steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".steam" / "steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        )
    else:
        steam_roots = (Path("C:/Program Files (x86)/Steam"), Path("C:/Program Files/Steam"))
    for steam in steam_roots:
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            libs += [
                Path(m.replace("\\\\", "\\"))
                for m in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text("utf-8", "replace"))
            ]
            libs.append(steam)
    for d in "CDEFGH":  # libraries the Steam client does not list: common places
        libs += [Path(f"{d}:/Steam"), Path(f"{d}:/SteamLibrary")]
    for lib in libs:
        game = lib / "steamapps" / "common" / "Assetto Corsa Rally"
        if (game / BANK).exists():
            return game
    return None


def extract(game: Path, voices: str = ",".join(map(str, ENGLISH)), list_only: bool = False) -> str:
    """Run the extractor (the package's, else built with the .NET SDK) on the game's bank: the voices into CODRIVER_DIR, or only list them. -> its output."""
    run = [str(FINISHED)] if FINISHED.is_file() else ["dotnet", "run", "--project", str(TOOL), "-c", "Release", "--"]
    args = [*run, str(game / BANK)]
    args += ["--list"] if list_only else [str(CODRIVER_DIR), voices]
    from .core.files import run_text

    done = run_text(args, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"codriver-voice failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def clip_index(folder: Path) -> dict[str, dict[str, list[str]]]:
    """A voice's clips: {call: {position: [file, ...takes]}} (position Any, Start, Mid or End)."""
    out: dict[str, dict[str, list[str]]] = {}
    for f in sorted(folder.glob("PN_*.ogg")):
        if m := CLIP.match(f.name):
            out.setdefault(m.group(1), {}).setdefault(m.group(2), []).append(f.name)
    return out


def voices() -> list[Path]:
    """The voices extracted so far (data/codriver/voiceNN)."""
    return sorted(p for p in CODRIVER_DIR.glob("voice*") if p.is_dir() and any(p.glob("PN_*.ogg")))
