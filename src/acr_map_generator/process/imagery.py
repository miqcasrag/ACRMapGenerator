"""Aerial imagery around the route, as square tiles for the ground bake (export/ground_bake.py).

Two tiers: `high` (fine, close to the road) and `low` (coarse, the rest of the collision corridor). Tiles sit on a
grid in the projected CRS, so every Stage IR variant (each with its own origin) reuses the same downloads. A tile's
image covers its `bounds`: the grid square (`assign`, where the builder assigns triangles to it) plus a margin, so
triangles that reach past the square stay inside the texture.

Fetched tiles are cached as JPEG under <stage>/build/imagery/<provider>/; index.json lists them.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from ..core import manifest, registry
from ..core.files import read_line
from ..core.stage import Stage

FETCH_SLACK = 30.0  # m added to each band here: the route guide (the stage's line) is used, not the LiDAR centreline


@dataclass(frozen=True)
class Tier:
    name: str
    res: float  # m per pixel
    px: int  # texture side, pixels
    margin_px: int  # pixels on each side outside the grid square
    band: float  # m from the centreline: grid squares within this distance get a tile of this tier

    @property
    def size(self) -> float:
        return self.px * self.res

    @property
    def step(self) -> float:
        return (self.px - 2 * self.margin_px) * self.res

    def assign(self, i: int, j: int) -> tuple[float, float, float, float]:
        """(min_e, min_n, max_e, max_n) of grid square (i, j)."""
        return i * self.step, j * self.step, (i + 1) * self.step, (j + 1) * self.step

    def bounds(self, i: int, j: int) -> tuple[float, float, float, float]:
        m = self.margin_px * self.res
        a = self.assign(i, j)
        return a[0] - m, a[1] - m, a[2] + m, a[3] + m

    def file(self, i: int, j: int) -> str:
        return f"{self.name}_{round(self.res * 100)}cm_{self.px}_{i}_{j}.jpg"


# high: 25 cm/px within 100 m of the road; low: 1 m/px over the 250 m collision corridor (export/stage_ir.CORRIDOR)
TIERS = (
    Tier("high", 0.25, 1024, 32, 100.0),
    Tier("low", 1.0, 2048, 32, 280.0),
)


def tiers_for(res: float) -> tuple[Tier, ...]:
    """The tiers for a source whose images have `res` m per pixel (0: unknown): each tier is fetched at the coarser
    of its own resolution and the source's, so always as fine as the source goes, never finer (a 10 m satellite
    image is not stored at 25 cm). A tier that ends up no finer than the next, wider one is left out: that one covers
    it (Sentinel-2: one 10 m tier, "low")."""
    out = [replace(t, res=max(t.res, res)) for t in TIERS]
    return tuple(t for k, t in enumerate(out) if k + 1 == len(out) or t.res < out[k + 1].res)


def index_tiers(index: dict) -> tuple[Tier, ...]:
    """The tiers an imagery index.json was fetched with."""
    return tuple(Tier(t["name"], t["res"], t["px"], t["margin_px"], t["band"]) for t in index["tiers"])


def densify(xy: np.ndarray, step: float = 5.0) -> np.ndarray:
    """Polyline points at most `step` m apart."""
    out = [xy[:1]]
    for a, b in zip(xy[:-1], xy[1:], strict=True):
        n = max(1, math.ceil(float(np.hypot(*(b - a))) / step))
        out.append(a + (b - a) * (np.arange(1, n + 1)[:, None] / n))
    return np.vstack(out)


def squares_near(xy: np.ndarray, tier: Tier, band: float) -> set[tuple[int, int]]:
    """Grid squares of the tier within `band` m of the polyline xy (projected E, N)."""
    pts = densify(xy)
    s = tier.step
    found: set[tuple[int, int]] = set()
    for e, n in pts:
        for i in range(math.floor((e - band) / s), math.floor((e + band) / s) + 1):
            dx = max(i * s - e, 0.0, e - (i + 1) * s)
            for j in range(math.floor((n - band) / s), math.floor((n + band) / s) + 1):
                dy = max(j * s - n, 0.0, n - (j + 1) * s)
                if dx * dx + dy * dy <= band * band:
                    found.add((i, j))
    return found


def fallback(area) -> dict | None:
    """Where the stage's imagery came from Sentinel-2 because its national provider failed: {"failed": its id,
    "made": the one used}; else None."""
    layer = manifest.load(area)["layers"].get("imagery") or {}
    return {"failed": layer["fallback_from"], "made": layer.get("provider")} if layer.get("fallback_from") else None


def answers(provider_id: str, area, timeout: float = 8.0) -> bool:
    """Whether a national imagery provider's server gives a tile at the area's centre now: one request, no retry
    (the app asks in the background when a stage that fell back is opened or selected)."""
    import requests

    from ..gui.satellite import tile_at

    p = registry.get("imagery", provider_id)
    layer = next((m for m in p.info.map_layers if m.sharpest), None)
    if layer is None:
        return False
    z = min(layer.max_native_zoom, 15)
    x, y = tile_at(z, (area.west + area.east) / 2, (area.south + area.north) / 2)
    try:
        r = requests.get(layer.tile_url(z, x, y), timeout=timeout, headers={"User-Agent": registry.USER_AGENT})
    except requests.RequestException:
        return False
    return r.ok and r.headers.get("content-type", "").startswith("image/") and bool(r.content)


def fetch_imagery(stage: Stage) -> Path:
    """The imagery tiles around the stage's line from the provider that serves it. Where a national one fails (its
    server down or refusing), with a warning, from the worldwide one (Sentinel-2) instead: the manifest says which,
    and `fallback_from` names the one that failed (fetch the step again for its sharper imagery)."""
    area = stage.area
    route = manifest.layer_path(area, "reach")
    if route is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    xy = read_line(route)[:, :2]
    provider = registry.select("imagery", area)
    try:
        return _fetch_from(area, xy, provider)
    except Exception as e:
        fallback = next((p for p in registry.providers("imagery") if p.info.envelope is None and p.covers(area)), None)
        if provider.info.envelope is None or fallback is None:
            raise
        print(
            f"  imagery: WARNING: {provider.info.id} failed ({e}); fetching {fallback.info.id} instead "
            f"(coarser). Fetch the imagery again later for {provider.info.id}'s."
        )
        return _fetch_from(area, xy, fallback, fallback_from=provider.info.id)


def _fetch_from(area, xy: np.ndarray, provider, fallback_from: str | None = None) -> Path:
    out_dir = area.kind_dir("imagery") / provider.info.id
    out_dir.mkdir(parents=True, exist_ok=True)
    tiers = tiers_for(provider.info.res)
    index = {"provider": provider.info.id, "crs": area.crs, "tiers": [], "tiles": []}
    todo = []
    for tier in tiers:
        index["tiers"].append({**asdict(tier), "size_m": tier.size, "step_m": tier.step})
        for i, j in sorted(squares_near(xy, tier, tier.band + FETCH_SLACK)):
            f = tier.file(i, j)
            index["tiles"].append({"tier": tier.name, "i": i, "j": j, "file": f, "bounds": tier.bounds(i, j)})
            if not (out_dir / f).exists():
                todo.append((tier, i, j, f))
    print(f"  imagery: {len(index['tiles'])} tiles ({len(todo)} to download) from {provider.info.id}")
    for k, (tier, i, j, f) in enumerate(todo, 1):
        part = out_dir / (f + ".part")  # swapped in whole: a stopped build leaves no half tile behind
        part.write_bytes(provider.fetch_jpeg(tier.bounds(i, j), tier.px, area.crs))
        part.replace(out_dir / f)
        if k % 20 == 0 or k == len(todo):
            print(f"    {k}/{len(todo)}")
    path = out_dir / "index.json"
    path.write_text(json.dumps(index, indent=1), encoding="utf-8")
    extra = {"tiers": {t.name: {"res_m": t.res, "band_m": t.band} for t in tiers}}
    if fallback_from:
        extra["fallback_from"] = fallback_from
    manifest.record(area, provider, path, extra=extra)
    return path
