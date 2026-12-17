"""Numbers the app and the builder (builder/: C# acr-ref and its PowerShell scripts) each write down for the same
thing: read from the builder's source, so that changing one side alone fails here instead of in the game."""

import re
from pathlib import Path

from acr_map_generator.core.placement import MIN_AFTER_STOP_M
from acr_map_generator.export.stage_ir import HOST_FIT
from acr_map_generator.install import sky_date

BUILDER = Path(__file__).parents[1] / "builder"
STAGE_BUILD = (BUILDER / "tools" / "acr-ref" / "StageBuild.cs").read_text(encoding="utf-8")


def _one(pattern: str, text: str) -> re.Match:
    found = list(re.finditer(pattern, text))
    assert len(found) == 1, f"{pattern!r}: {len(found)} matches in the builder's source (expected one)"
    return found[0]


def test_the_oodle_library_expected_is_the_one_of_the_cue4parse_used():
    """OodleFile's SHA-256 is of the library that one CUE4Parse version downloads: with another version, take the new
    file's hash too (OodleFile.Sha256 and CueVersion)."""
    tools = BUILDER / "tools"
    cue = _one(r'CueVersion = "([^"]+)"', (tools / "acr-ref" / "OodleFile.cs").read_text(encoding="utf-8")).group(1)
    for project in (tools / "acr-ref" / "AcrRef.csproj", tools / "acr-additive" / "AcrAdditive.csproj"):
        used = _one(r'Include="CUE4Parse" Version="([^"]+)"', project.read_text(encoding="utf-8")).group(1)
        assert used == cue, project.name


def test_the_host_fit_is_the_builders_safe_region_less_its_slack():
    """HOST_FIT (fit_host sections) is Hafren South's safe XZ region less the minimum slack on each side, as the
    builder places a route (StageBuild.SafeMin/Max, slack < 30 m refused)."""
    m = _one(r"SafeMinX = (-?\d+), SafeMaxX = (-?\d+), SafeMinZ = (-?\d+), SafeMaxZ = (-?\d+);", STAGE_BUILD)
    min_x, max_x, min_z, max_z = (float(v) for v in m.groups())
    slack = float(_one(r"if \(best\.slack < (\d+)\) throw", STAGE_BUILD).group(1))
    assert HOST_FIT == (max_x - min_x - 2 * slack, max_z - min_z - 2 * slack)


def test_the_road_after_the_stop_is_what_the_builder_keeps_before_the_road_end():
    """The builder keeps the stop zone's actors (EndSequenceTrigger, PostRaceCamera) this far before the end of the
    road (UE cm); the app asks for at least that much road after the stop."""
    cm = float(_one(r"maxS = newLine\.Length - (\d+);", STAGE_BUILD).group(1))
    assert MIN_AFTER_STOP_M == cm / 100


def test_the_sky_date_is_the_builders():
    """The app shows the sky's time zone on the date the builder gives the sky (gen-ir-spec.ps1): a summer day of
    the stage's hemisphere."""
    text = (BUILDER / "scripts" / "gen-ir-spec.ps1").read_text(encoding="utf-8")
    m = _one(r"Year = (\d+); Month = \$\(if \(\$lat -lt 0\) \{ (\d+) \} else \{ (\d+) \}\); Day = (\d+)", text)
    year, south, north, day = (int(v) for v in m.groups())
    assert sky_date(45.0) == (year, north, day)
    assert sky_date(-33.0) == (year, south, day)
