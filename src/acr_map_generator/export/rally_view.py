"""The rally day in the app (3 · Props): what is on the map, and the rules placing some of it again."""

from __future__ import annotations

import json

import numpy as np

from ..core import manifest
from ..core.rally import GROUPS, HAND_KINDS, KINDS, MAX_SPECTATORS, MODELS, OWN_LIVERY, SETTINGS, RallyConfig, livery_of
from .rally_objects import generate

NEAR_PUBLIC = 4.0  # m: a tape this near a spectator is the one in front of them
TAPE_SIGN = 1.5  # m: not one with a no-public sign or a barrier this near, which closes a side road or a bend


def view(stage) -> dict:
    """The stage's rally day for the map: its settings, `placed` (the stage file lists the objects) or not (there are
    none: the rules place nothing until asked to), `waits` (unfound), the objects {kind, at: [lon, lat], heading} or {kind (core.rally.LINES), line:
    [[lon, lat], ...]}, and the rules' notes (what had no room; place_rally's)."""
    cfg, country = stage.config.rally, stage.config.location.country
    path = manifest.layer_path(stage.area, "centreline")
    out = {
        "built": path is not None and path.exists(),
        "config": {k: getattr(cfg, k) for k in SETTINGS},
        "groups": {k: list(v) for k, v in GROUPS.items()},
        "models": {k: {m: list(c) for m, c in v.items()} for k, v in MODELS.items()},
        # the ambulance's without a model; own: the country's, so there is nothing to choose
        "livery": {"model": livery_of(country), "own": country in OWN_LIVERY},
        "most_spectators": MAX_SPECTATORS,
        "placed": cfg.objects is not None,
        "waits": unfound(stage),
        "objects": [],
        "notes": [],
    }
    if cfg.objects is not None:
        out["objects"] = [o.model_dump(exclude_none=True) for o in cfg.objects]
    return out


def unfound(stage) -> bool:
    """Whether the stage is to have trees and buildings ([scenery]) that no Fetch or Build has found yet: the rules
    would put spectators into them."""
    from ..pipeline import BY_NAME

    step = BY_NAME["scenery"]
    return step.optional(stage) and not all(f.exists() for f in step.outputs(stage))


def replaced(stage, kinds) -> tuple[list[dict], list[str]]:
    """The stage's objects with those of `kinds` as the rules place them now, the others as they are on the map, and
    the rules' notes. The spectators take the tape in front of them along."""
    kinds = set(kinds)
    if not kinds or not kinds <= set(KINDS):
        raise ValueError(f"rally kinds to place: some of {', '.join(KINDS)}")
    if unfound(stage):
        raise ValueError("the trees and buildings are not found yet: Save, then Fetch the stage")
    kinds -= set(HAND_KINDS)  # no rule would put them back
    new, notes = generate(stage, course=bool(kinds & set(GROUPS["course"])))  # only when asked for
    cfg: RallyConfig = stage.config.rally
    old = [o.model_dump(exclude_none=True) for o in cfg.objects or []]
    # a group's tape stays with its people while they stay, and goes with them
    people = "spectator" in kinds
    keep = [o for o in old if (not people if "group" in o else o["kind"] not in kinds)]
    add = [o for o in new if o["kind"] in kinds]
    if "tape" in kinds and not people:
        add = [o for o in add if "group" not in o] + _fronts([o for o in add if "group" in o], old)
    if people and "tape" not in kinds:
        theirs = _public_tapes(keep, [o for o in old if o["kind"] == "spectator"])
        keep = [o for i, o in enumerate(keep) if i not in theirs]
        fronts = _public_tapes(new, [o for o in add if o["kind"] == "spectator"])
        add += [o for i, o in enumerate(new) if i in fronts]
    return keep + add, notes


def _fronts(tapes: list[dict], old: list[dict]) -> list[dict]:
    """The rules' tapes in front of their groups, for the spectators on the map: those with someone behind them who has
    none, in that one's group."""
    people = [o for o in old if o["kind"] == "spectator"]
    have = {o["group"] for o in old if o["kind"] == "tape" and "group" in o}
    out = []
    for o in tapes:
        near = next((p for p in people if _public_tapes([o], [p])), None)
        group = near and near.get("group")
        if near and group not in have:
            out.append({k: v for k, v in o.items() if k != "group"} | ({"group": group} if group else {}))
    return out


def _public_tapes(objects: list[dict], people: list[dict]) -> set[int]:
    """The indices of the tapes in `objects` that stand in front of these spectators (rally.js publicTapes too)."""
    if not people:
        return set()
    at = np.array([p["at"] for p in people], float)
    k = np.array([111320 * np.cos(np.radians(at[0, 1])), 111320.0])
    signs = np.array([o["at"] for o in objects if o["kind"] in ("no_public", "plastic_barrier")], float).reshape(-1, 2)
    out = set()
    for i, o in enumerate(objects):
        if o["kind"] == "tape":
            if len(signs):
                gap = np.hypot(*((signs[:, None] - np.array(o["line"], float)) * k).transpose(2, 0, 1)).min()
                if gap < TAPE_SIGN:
                    continue
            mid = np.mean(o["line"], axis=0)
            ends = np.vstack([o["line"], mid])
            if np.hypot(*((at[:, None] - ends) * k).transpose(2, 0, 1)).min() < NEAR_PUBLIC:
                out.add(i)
    return out


def clean(objects) -> list[dict] | None:
    """Objects as the map sends them, only the stage file's keys."""
    if objects is None:
        return None
    keys = ("kind", "at", "heading", "line", "color", "model", "group")
    return [{k: o[k] for k in keys if o.get(k) is not None} for o in json.loads(json.dumps(objects))]
