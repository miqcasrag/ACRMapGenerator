"""The replay's cameras for the app's map and 3D view (5 · Cameras): where the last build's Stage IR has them, or, with
others set by hand since, where the next build will place them (export/replay_cameras.py, the same code)."""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from ..core.replay import ReplayConfig
from ..export import replay_cameras as rc
from . import view_cache

LINE_M = 4.0  # m between the points of the line the app gets, about

_lock = threading.Lock()  # one at a time: the page asks from several threads, and the first reads the whole scene
# the last stage shown (its Stage IR, as built then; its road's line for the page): some 200 MB, so that a change takes a
# tenth of a second, not ten
_last: tuple[tuple, rc.Placer, dict] | None = None


def _placer(path: Path) -> tuple[str, rc.Placer, dict]:
    """The Stage IR at `path`, kept while it is the one shown and not built again: which build (a stamp), its cameras and
    its road's line."""
    global _last
    key = (path, path.stat().st_mtime_ns)
    if _last is None or _last[0] != key:
        _last = None  # the one before goes first
        p = rc.Placer(path.parent)
        m = np.linspace(0, p.road.length, max(2, round(p.road.length / LINE_M) + 1))
        line = p.road.at(m)[:, :3]
        _last = key, p, {"m": m.round(2).tolist(), "lonlat": p.lonlat(line[:, [0, 2]]), "xyz": line.round(2).tolist()}
    return str(key[1]), _last[1], _last[2]


def replay_view(st, hand: ReplayConfig | None = None, line: bool = True) -> dict:
    """The cameras of a stage with those set by hand (`hand`; the stage file's without): {built, ir (which build),
    length_m, start_m, finish_m, line {m, lonlat, xyz} (not with line=False: the page has it from that build), cameras
    [{from_m, to_m, at_m, side, at [lon, lat], position, over_road, seen, fixed}], by_hand ([replay] as it is), gaps,
    coverage, left_out, in_build: the last build placed its cameras with these same ones}. Distances are the Stage IR's,
    xyz its coordinates."""
    path = next((p for p in view_cache.ir_paths(st) if p.exists()), None)
    if path is None:
        return {"built": False}
    hand = st.config.replay if hand is None else hand
    with _lock:  # (the converters are the Stage IR's too)
        ir, p, road_line = _placer(path)
        out = p.placed(hand)
        cams = out["cameras"]
        pos = np.array([c["position"] for c in cams]).reshape(-1, 3)
        ats = p.lonlat(pos[:, [0, 2]])
    road = p.road
    y = road.at(np.array([c["at_m"] for c in cams]))[:, 1]
    till = [c["from_m"] for c in cams[1:]] + [road.length]
    timing = {t["type"]: t["distance"] for t in p.ir.get("timing", []) if t["type"] in ("start", "finish")}
    return {
        "built": True,
        "ir": ir,
        "length_m": road.length,
        "start_m": timing.get("start", 0.0),
        "finish_m": timing.get("finish", road.length),
        **({"line": road_line} if line else {}),
        "cameras": [
            c | {"to_m": b, "at": at, "over_road": round(float(h), 2)}
            for c, b, at, h in zip(cams, till, ats, pos[:, 1] - y, strict=True)
        ],
        "by_hand": hand.model_dump(mode="json"),
        "in_build": rc.built_hand(path.parent) == hand.model_dump(mode="json"),
        **{k: out[k] for k in ("gaps", "coverage", "left_out")},
    }
