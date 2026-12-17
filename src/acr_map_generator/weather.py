"""The weather in the game: which of the game's regions a location's stages draw their weather from (the builder's
spec Weather, acr-additive Weather.cs). Without one, a stage has its template's, Wales': rain almost half the time
and clear skies hardly ever, whatever the place.

The choice is the project's, saved as [location] weather in its file: "auto" (the default) or a region. Auto goes by
the place's climate, as the scenery's palette does (export.scenery.COUNTRY_PALETTE), for a summer's day as the sky
is: Greece by the Mediterranean, Alsace in temperate Europe (Wales in Britain and Ireland), Sweden up north.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

AUTO = "auto"

# The game's regions as its tables have them (game 1.0, Data/Database/Main/Common/DT_WeatherTypesDistributions and
# Data/Weather/Temperatures/Ranges/<region>/*Clear*): how often each kind of weather comes up (%, the weather types'
# weights grouped: clouds light and heavy, rain light, heavy and storm, fog light and heavy, snow light, heavy and
# blizzard) and the midday air under a clear sky (°C, lowest to highest).
REGIONS: dict[str, dict] = {
    "Wales": {"name": "Wales", "clear": 4.3, "clouds": 21.3, "rain": 42.6, "fog": 17.0, "snow": 14.9, "temp": (5, 18)},
    "Greece": {"name": "Greece", "clear": 30.0, "clouds": 30.0, "rain": 35.0, "fog": 5.0, "snow": 0.0, "temp": (20, 40)},
    "Alsace": {"name": "Alsace", "clear": 29.0, "clouds": 29.0, "rain": 33.8, "fog": 4.8, "snow": 3.4, "temp": (15, 25)},
    "MonteCarlo": {"name": "Monte Carlo", "clear": 24.4, "clouds": 19.5, "rain": 9.8, "fog": 12.2, "snow": 34.1,
                   "temp": (-5, 25)},
    "Sweden": {"name": "Sweden", "clear": 25.0, "clouds": 20.0, "rain": 4.5, "fog": 5.5, "snow": 45.0, "temp": (-10, 5)},
    "Livigno": {"name": "Livigno", "clear": 25.0, "clouds": 20.0, "rain": 10.0, "fog": 12.5, "snow": 32.5,
                "temp": (-5, 15)},
}  # fmt: skip
TEMPLATE = "Wales"  # what a stage has without a region: its template's (gen-ir-spec.ps1's Hafren South)
PALETTE_REGION = {"mediterranean": "Greece", "temperate": "Alsace", "boreal": "Sweden"}
COUNTRY_REGION = {"GB": "Wales", "IE": "Wales"}  # nearer than the palette's


def auto_region(country: str | None) -> str:
    """The region "auto" picks for a country: its own (COUNTRY_REGION), else its palette's."""
    from .export.scenery import COUNTRY_PALETTE

    c = (country or "").upper()
    return COUNTRY_REGION.get(c) or PALETTE_REGION[COUNTRY_PALETTE.get(c, "mediterranean")]


def check(choice: str) -> str:
    """A choice as kept: "auto" or one of REGIONS (its key); ValueError otherwise."""
    if choice == AUTO or choice in REGIONS:
        return choice
    raise ValueError(f"weather {choice!r}: auto or one of {', '.join(REGIONS)}")


def region(location: dict) -> str:
    """The region a location's stages get: its [location] weather, or auto's for its country."""
    choice = location.get("weather") or AUTO
    return auto_region(location.get("country")) if choice == AUTO else check(choice)


def info(location: dict) -> dict:
    """For the app: the choice, the region it gives, auto's and every region's figures. A choice the app does not
    know (the project file edited by hand) is shown as auto's region, with the error; Install refuses it."""
    choice = location.get("weather") or AUTO
    try:
        got, error = region(location), None
    except ValueError as e:
        got, error = auto_region(location.get("country")), str(e)
    return {
        "choice": choice,
        "region": got,
        "error": error,
        "auto": auto_region(location.get("country")),
        "template": TEMPLATE,
        "regions": REGIONS,
    }


def read(project: Path) -> str:
    """The project file's [location] weather ("auto" without one)."""
    from .core.stage import location_file

    path = location_file(project)
    if not path.is_file():
        return AUTO
    loc = tomllib.loads(path.read_text(encoding="utf-8")).get("location") or {}
    return str(loc.get("weather") or AUTO)


def write(project: Path, choice: str) -> bool:
    """Keep the choice in the project file's [location] (auto: the key goes); True when the file changed."""
    from .core.stage import location_file

    choice = check(choice)
    path = location_file(project)
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no project file: save the project first")
    text = path.read_text(encoding="utf-8")
    head, sep, rest = text.partition("[location]\n")
    if not sep:
        raise ValueError(f"{path}: no [location] table")
    end = re.search(r"(?m)^\[", rest)  # the next table
    body, tail = (rest[: end.start()], rest[end.start() :]) if end else (rest, "")
    body = re.sub(r"(?m)^weather = .*\n", "", body)
    if choice != AUTO:
        line = f'weather = "{choice}"  # the game region whose weather the stages draw from (default: auto)\n'
        body = re.sub(r"(?m)^(country = .*\n)", lambda m: m.group(1) + line, body, count=1)
        if line not in body:
            body = body.rstrip("\n") + "\n" + line + ("\n" if tail else "")
    new = head + sep + body + tail
    if new == text:
        return False
    path.write_text(new, encoding="utf-8", newline="\n")
    return True
