"""A stage file's [replay]: the replay's TV cameras set by hand in the app (5 · Cameras).

The build places the cameras itself, where they see the car (export/replay_cameras.py). `cameras` are those put somewhere
by hand: each stands there, whatever the road does round it, and films the part of the road that suits it there. `off`
are the places where one was turned off: no camera is placed near them, those before and after take over. The rest are
placed round both, so the table says nothing of them.
"""

from __future__ import annotations

import tomllib
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MOST = 500  # of each (the game's own stages have up to 136 cameras)
LOWEST, HIGHEST = 0.5, 30.0  # m over the road


def _lonlat(v: tuple[float, float]) -> tuple[float, float]:
    if not (-180 <= v[0] <= 180 and -90 <= v[1] <= 90):
        raise ValueError(f"{v[0]}, {v[1]} is not a lon, lat")
    return v


LonLat = Annotated[tuple[float, float], AfterValidator(_lonlat)]


class FixedCamera(BaseModel):
    """One camera: its place (lon, lat) and how high its lens is over the road there."""

    model_config = ConfigDict(extra="forbid")

    at: LonLat
    over_road: float = Field(ge=LOWEST, le=HIGHEST)


class ReplayConfig(BaseModel):
    """[replay]: every camera is placed by the build unless the app (or the file's author) says otherwise."""

    model_config = ConfigDict(extra="forbid")

    cameras: list[FixedCamera] = Field(default_factory=list, max_length=MOST)
    off: list[LonLat] = Field(default_factory=list, max_length=MOST)


def checked(hand: dict) -> ReplayConfig:
    """The cameras as the app's map sends them ({cameras, off}), rounded as the stage file keeps them."""
    from .stage import StageError

    try:
        c = ReplayConfig(**{k: hand.get(k) or [] for k in ("cameras", "off")})
    except ValueError as e:
        raise StageError(f"[replay]: {e}") from None
    for cam in c.cameras:
        cam.at, cam.over_road = _rounded(cam.at), round(cam.over_road, 2)
    c.off = [_rounded(p) for p in c.off]
    return c


def _rounded(p: tuple[float, float]) -> tuple[float, float]:
    return round(p[0], 7), round(p[1], 7)


def set_text(text: str, c: ReplayConfig) -> str:
    """Stage-file text with these cameras set by hand (none of either: the table goes)."""
    from ..process.route_import import replace_blocks

    if not (c.cameras or c.off) and "replay" not in tomllib.loads(text):
        return text
    block = ""
    if c.cameras or c.off:
        block = "[replay]  # the replay's cameras set by hand (5 · Cameras; docs/stage-format.md)\n"
        for key, rows in (
            ("cameras", [f"{{ at = {_toml(k.at)}, over_road = {k.over_road:.2f} }}" for k in c.cameras]),
            ("off", [_toml(p) for p in c.off]),
        ):
            if rows:
                block += f"{key} = [\n" + "".join(f"  {r},\n" for r in rows) + "]\n"
        block += "\n"
    return replace_blocks(text, {"replay": block})


def _toml(p: tuple[float, float]) -> str:
    return f"[{p[0]:.7f}, {p[1]:.7f}]"
