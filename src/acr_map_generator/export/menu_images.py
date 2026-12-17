"""Menu images for a stage (docs/menu-images.md): location logo and tile, stage art.

Lookup, first match wins:
1. `local/locations/<location>/` in the app data folder (core/paths.py): personal-use images, e.g. ones carrying
   third-party marks. Never in a project, never released.
2. the project: images licensed CC BY-SA 4.0 like the stage files.

The location's images are `logo.png` and `tile.png` (in the project folder), a stage's art `<stage>.art.png` (the
stage file's name: ss1.art.png beside ss1.toml, in the stage folder; in local/, in the location's folder).

The Stage IR export copies what it finds to `<IR>/menu/<kind>.png`, where acr-extrastages picks it up, and records
each file's origin in stage.json `menu` so that a public release can leave local-only images out.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from ..core.paths import app_data_dir
from ..core.stage import Stage, project_of

LOCAL = app_data_dir() / "local"
KINDS = (("logo", "logo.png"), ("tile", "tile.png"), ("art", "{stage}.art.png"))


def find(stage: Stage) -> dict[str, tuple[Path, str]]:
    """kind -> (path, origin) for every menu image that exists; origin is "local" or "repo"."""
    found = {}
    project = project_of(stage.path)
    for kind, pattern in KINDS:
        name = pattern.format(stage=stage.path.stem)
        own = stage.path.parent if kind == "art" else project
        for folder, origin in ((LOCAL / "locations" / project.name, "local"), (own, "repo")):
            p = folder / name
            if p.is_file():
                found[kind] = (p, origin)
                break
    return found


def fingerprint(stage: Stage) -> dict[str, str]:
    """kind -> origin:sha256 prefix, for the pipeline: changing an image re-exports the IR."""
    return {k: f"{o}:{hashlib.sha256(p.read_bytes()).hexdigest()[:16]}" for k, (p, o) in find(stage).items()}


def copy_to(stage: Stage, ir_dir: Path) -> dict[str, dict]:
    """Copy found images to <ir_dir>/menu/<kind>.png; returns the stage.json `menu` extension."""
    found = find(stage)
    menu = {}
    if found:
        (ir_dir / "menu").mkdir(exist_ok=True)
    for kind, (src, origin) in found.items():
        dst = ir_dir / "menu" / f"{kind}.png"
        shutil.copyfile(src, dst)
        menu[kind] = {"file": f"menu/{kind}.png", "origin": origin}
    return menu
