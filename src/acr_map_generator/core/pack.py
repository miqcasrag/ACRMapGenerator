"""A project as one zip to share: what its author made, without what the app downloads or computes again.

Left out: the project's own folders whose name starts with "_" (_cache/: lidar/ the point cloud, draw/ the roads fetched
for drawing), each stage's build/ and stage_ir/, the record of those downloads (.manifest.json), links to other
folders, pacenote edits not saved (*.~draft.json: the zip is the project as saved), the named pacenote versions an
earlier app kept (<stage>.pacenotes.<name>.json: the app no longer reads them) and backups (a name with ".bak", made
by hand: an old KML may hold its author). Everything else goes in as it is on disk: the project file, the
stages' files (route, pacenotes, art).
Unzipped into the projects folder, it opens as it was; Fetch and Build get the data again.

Who made it always goes with it (the project file's [author], the stages' [source] author keys): a design shared keeps
its original authors (TERMS.md, "Sharing a stage's design").
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

from .fetched import FILE as MANIFEST
from .stage import BUILD_DIR, IR_DIR, is_project

_STAGE_SKIP = {BUILD_DIR, IR_DIR}


def _old_pacenote_version(name: str) -> bool:
    """<stage>.pacenotes.<name>.json (a named version an earlier app kept, or the draft ~draft): not
    <stage>.pacenotes.json, the edits in use."""
    stem, sep, rest = name.partition(".pacenotes.")
    return bool(stem and sep and rest.endswith(".json") and rest != "json")


def _left_out(rel: Path, is_dir: bool) -> bool:
    """True for what the zip leaves out (the module's docstring); `rel` is from the project folder."""
    parts = rel.parts
    if not is_dir and (".bak" in rel.name or _old_pacenote_version(rel.name)):
        return True
    if len(parts) == 1:
        return parts[0] == MANIFEST or (is_dir and parts[0].startswith("_"))
    return len(parts) == 2 and is_dir and parts[1] in _STAGE_SKIP


def _is_link(p: Path) -> bool:
    return p.is_symlink() or p.is_junction()


def pack_project(folder: Path, out: Path) -> dict:
    """Zip the project in `folder` to `out`, its files under <project id>/. Returns {path, files, left_out, bytes}:
    the files written, the folders and files left out (paths from the project), the zip's size."""
    folder = Path(folder)
    if not is_project(folder):
        raise ValueError(f"not a project folder: {folder}")
    out = Path(out)
    files: list[str] = []
    left: list[str] = []
    tmp = out.with_name(out.name + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, names in os.walk(folder):
            here = Path(root)
            for d in sorted(dirs):
                rel = (here / d).relative_to(folder)
                if _left_out(rel, True) or _is_link(here / d):
                    left.append(rel.as_posix() + "/")
                    dirs.remove(d)
            dirs.sort()
            for n in sorted(names):
                p = here / n
                rel = p.relative_to(folder)
                if _left_out(rel, False) or _is_link(p) or p.resolve() == out.resolve():
                    left.append(rel.as_posix())
                    continue
                z.writestr(
                    zipfile.ZipInfo.from_file(p, f"{folder.name}/{rel.as_posix()}"),
                    p.read_bytes(),
                    zipfile.ZIP_DEFLATED,
                )
                files.append(rel.as_posix())
    tmp.replace(out)
    return {"path": str(out), "files": files, "left_out": left, "bytes": out.stat().st_size}
