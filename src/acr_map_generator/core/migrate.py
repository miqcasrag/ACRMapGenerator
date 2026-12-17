"""Moving 0.2.0 work into the 0.3.0 layout (core/stage.py, core/paths.py).

In 0.2.0 everything was in the source tree: locations/<location>/ (location.toml, the route file, <stage>.toml and the
files that belong to a stage), data/<location>_<stage>/ (the build), data/<location>_draw/ (roads for drawing),
out/<location>/stage_ir/<IR id>/ (the Stage IRs), and the app's own data/codriver/, data/tts/ and local/.

Each location becomes a project in the projects folder:

    locations/la_fauge/location.toml        -> la_fauge/la_fauge.acrmg (with app_version)
    locations/la_fauge/la_fauge.acrmg.kml   -> la_fauge/la_fauge.acrmg.kml (other files there too)
    locations/la_fauge/ss2.toml, ss2.*      -> la_fauge/ss2/
    data/la_fauge_ss2/                      -> la_fauge/ss2/build/ (manifest paths into out/ rewritten)
    data/la_fauge_draw/                     -> la_fauge/_cache/draw/
    out/la_fauge/stage_ir/<IR id>/          -> la_fauge/<the stage it belongs to>/stage_ir/<IR id>/

and data/codriver/, data/tts/, local/ go to the app data folder. Everything is copied first (modification times
kept: the build still compares some), then checked (every file there, same size), and only then are the old folders
removed. When anything fails, the old folders stay as they are and nothing half-made is left in the projects folder.
A location whose project is there already is left alone (reported). Links (junctions, symlinks) are removed as links,
never followed.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from . import stage as stage_mod

APP_FOLDERS = (("data/codriver", "codriver"), ("data/tts", "tts"), ("local", "local"))


@dataclass
class _Plan:
    """One location: what is copied where, and what is removed once the copy checks out."""

    location: str
    copies: list[tuple[Path, Path]] = field(default_factory=list)  # (source, destination in the staging folder)
    remove: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _is_link(p: Path) -> bool:
    return p.is_symlink() or p.is_junction()


def _remove(p: Path) -> None:
    """Remove a file or folder; a link (junction, symlink) is removed as a link, its target left alone."""
    if _is_link(p):
        if p.is_junction() or (os.name == "nt" and p.is_dir()):
            os.rmdir(p)
        else:
            p.unlink()
        return
    if p.is_dir():
        for child in list(p.iterdir()):
            _remove(child)
        p.rmdir()
    elif p.exists():
        try:
            p.unlink()
        except PermissionError:  # read-only on Windows
            p.chmod(stat.S_IWRITE)
            p.unlink()


def _files(p: Path) -> dict[str, int]:
    """Relative path -> size of every file under p (following p itself when it is a link, not links inside)."""
    if p.is_file():
        return {"": p.stat().st_size}
    out = {}
    for root, dirs, files in os.walk(p):
        r = Path(root)
        dirs[:] = [d for d in dirs if not _is_link(r / d)]
        for f in files:
            q = r / f
            out[q.relative_to(p).as_posix()] = q.stat().st_size
    return out


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=False, ignore=lambda d, names: [n for n in names if _is_link(Path(d) / n)])
    else:
        shutil.copy2(src, dst)


def _legacy_stages(loc_dir: Path) -> list[str]:
    return sorted(
        p.stem
        for p in loc_dir.iterdir()
        if p.is_file()
        and p.suffix == ".toml"
        and p.name != "location.toml"
        and not p.name.startswith(("_", "."))
        and "." not in p.stem
    )


def _ir_ids(stage_file: Path, stage_id: str) -> list[str]:
    """The Stage IR id of a stage file and its variants' ids (folder names in out/<location>/stage_ir/)."""
    try:
        ir = tomllib.loads(stage_file.read_text(encoding="utf-8")).get("export", {}).get("stage_ir", {})
    except tomllib.TOMLDecodeError:
        ir = {}
    base = ir.get("id") or stage_id
    return [base] + [v["id"] for v in ir.get("variants", []) if isinstance(v, dict) and v.get("id")]


def _owner(ir_name: str, ids: dict[str, list[str]]) -> str | None:
    """The stage an IR folder belongs to: its IR id or a variant's, or the IR id followed by "_..."."""
    best, best_len = None, -1
    for s, names in ids.items():
        for n in names:
            if (ir_name == n or ir_name.startswith(n + "_")) and len(n) > best_len:
                best, best_len = s, len(n)
    return best


def legacy_locations(root: Path = paths.INSTALL_DIR) -> list[Path]:
    """The 0.2.0 location folders under root/locations/ (those with a location.toml)."""
    d = root / "locations"
    if not d.is_dir():
        return []
    return [
        p
        for p in sorted(d.iterdir())
        if p.is_dir() and not p.name.startswith(("_", ".")) and (p / "location.toml").is_file()
    ]


def _plan(root: Path, loc_dir: Path, staging: Path) -> _Plan:
    loc = loc_dir.name
    plan = _Plan(loc)
    data, out = root / "data", root / "out"
    stages = _legacy_stages(loc_dir)
    for f in sorted(loc_dir.iterdir()):
        if f.name == "location.toml":
            continue  # written as the project file
        owner = next((s for s in stages if f.name == f"{s}.toml" or f.name.startswith(f"{s}.")), None)
        plan.copies.append((f, staging / owner / f.name if owner else staging / f.name))
    ids = {s: _ir_ids(loc_dir / f"{s}.toml", f"{loc}_{s}") for s in stages}
    irs = out / loc / "stage_ir"
    in_out = {d.name for d in irs.iterdir() if d.is_dir()} if irs.is_dir() else set()
    for s in stages:
        build = data / f"{loc}_{s}"
        if not build.is_dir():
            continue
        for child in sorted(build.iterdir()):
            if child.name == "stage_ir" and child.is_dir():  # an older layout's IRs: unless out/ has them too
                for d in sorted(child.iterdir()):
                    if d.is_dir() and d.name not in in_out:
                        plan.copies.append((d, staging / s / stage_mod.IR_DIR / d.name))
                continue
            plan.copies.append((child, staging / s / stage_mod.BUILD_DIR / child.name))
        plan.remove.append(build)
    if (data / f"{loc}_draw").is_dir():
        plan.copies.append((data / f"{loc}_draw", staging / stage_mod.CACHE_DIR / stage_mod.DRAW))
        plan.remove.append(data / f"{loc}_draw")
    left = []
    for name in sorted(in_out):
        s = _owner(name, ids)
        if s is None:
            left.append(name)
        else:
            plan.copies.append((irs / name, staging / s / stage_mod.IR_DIR / name))
    if left:
        plan.notes.append(f"{loc}: Stage IRs of no stage left in {irs}: {', '.join(left)}")
    elif (out / loc).is_dir() and all(p.name == "stage_ir" for p in (out / loc).iterdir()):
        plan.remove.append(out / loc)
    plan.remove.insert(0, loc_dir)
    return plan


def _rewrite_manifests(project: Path) -> None:
    """A build's manifest named its Stage IR files ../../out/<location>/stage_ir/<IR id>/...: now ../stage_ir/..."""
    for m in project.glob(f"*/{stage_mod.BUILD_DIR}/manifest.json"):
        data = json.loads(m.read_text(encoding="utf-8"))
        changed = False
        for layer in data.get("layers", {}).values():
            f = layer.get("file", "")
            if f.startswith("../../out/") and "/stage_ir/" in f:
                layer["file"] = "../stage_ir/" + f.split("/stage_ir/", 1)[1]
                changed = True
        if changed:
            st = m.stat()
            m.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
            os.utime(m, ns=(st.st_atime_ns, st.st_mtime_ns))  # the file's time is the build's


def _project_file(loc_dir: Path) -> str:
    """location.toml as the project file: schema acrmg/project, with app_version."""
    text = (loc_dir / "location.toml").read_text(encoding="utf-8")
    text = text.replace('schema = "acrmg/location"', 'schema = "acrmg/project"', 1)
    return text


def migrate_location(loc_dir: Path, root: Path = paths.INSTALL_DIR, dest: Path | None = None, log=print) -> Path | None:
    """One 0.2.0 location into a project in `dest` (the projects folder). Returns the project, or None when it was
    left as it is (a project of that name is there already, or something failed: then the old files are untouched)."""
    dest = dest or stage_mod.PROJECTS_DIR
    project = dest / loc_dir.name
    if project.exists():
        log(f"migrate: {loc_dir.name}: {project} is there already, left as it is")
        return None
    staging = dest / f".{loc_dir.name}.migrating"
    if staging.exists():
        _remove(staging)  # a run that stopped half-way
    plan = _plan(root, loc_dir, staging)
    try:
        for src, dst in plan.copies:
            _copy(src, dst)
        pf = stage_mod.location_file(staging.with_name(loc_dir.name))
        (staging / pf.name).write_text(_project_file(loc_dir), encoding="utf-8", newline="\n")
        for src, dst in plan.copies:  # the check: every file there, with its size
            if _files(src) != _files(dst):
                raise OSError(f"copy of {src} differs from it")
        staging.rename(project)
    except OSError as e:
        log(f"migrate: {loc_dir.name}: not moved ({e}); the old folders are as they were")
        if staging.exists():
            _remove(staging)
        return None
    stage_mod.stamp_app_version(project)
    _rewrite_manifests(project)
    for p in plan.remove:
        try:
            _remove(p)
        except OSError as e:
            plan.notes.append(f"{loc_dir.name}: could not remove {p} ({e}); remove it by hand")
    for n in plan.notes:
        log(f"migrate: {n}")
    log(f"migrate: {loc_dir.name} -> {project}")
    return project


def _dangling_links(folder: Path) -> list[Path]:
    """Links in a folder whose target is gone (e.g. data/<old name> pointing at a migrated stage's data)."""
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if _is_link(p) and not p.exists()]


def migrate_app_data(root: Path = paths.INSTALL_DIR, log=print) -> None:
    """data/codriver/, data/tts/, local/ of a source tree into the app data folder (each when it is not there yet)."""
    for old, new in APP_FOLDERS:
        src, dst = root / old, paths.app_data_dir() / new
        if not src.is_dir() or _is_link(src):
            continue
        if dst.exists():
            log(f"migrate: {dst} is there already: {src} left as it is")
            continue
        try:
            _copy(src, dst)
            if _files(src) != _files(dst):
                raise OSError(f"copy of {src} differs from it")
        except OSError as e:
            log(f"migrate: {src} not moved ({e})")
            if dst.exists():
                _remove(dst)
            continue
        _remove(src)
        log(f"migrate: {src} -> {dst}")


def needed(root: Path = paths.INSTALL_DIR) -> bool:
    return bool(legacy_locations(root)) or any((root / old).is_dir() for old, _ in APP_FOLDERS)


def migrate_all(root: Path = paths.INSTALL_DIR, dest: Path | None = None, log=print) -> list[Path]:
    """Every 0.2.0 location of a source tree into projects, and its app data into the app data folder. Returns the
    projects made."""
    made = []
    for loc_dir in legacy_locations(root):
        p = migrate_location(loc_dir, root, dest, log)
        if p:
            made.append(p)
    migrate_app_data(root, log)
    for link in _dangling_links(root / "data"):
        _remove(link)
        log(f"migrate: removed the link {link} (its folder moved)")
    return made
