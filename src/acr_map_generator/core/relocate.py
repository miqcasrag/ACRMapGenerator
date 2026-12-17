"""The projects folder changed (Settings): its projects moved or copied into the new one, whole (builds too).

All or nothing: every project is first copied (or, on the same drive, renamed) under a temporary name in the new
folder and checked (every file there, with its size); only when all are there do they take their names, and, for a
move, are the old ones removed. When anything fails, what was made is removed (renames are undone) and the old
folder is as it was. A project whose name is in the new folder already is not touched (reported), nor are projects
outside the old folder (opened from elsewhere: they stay where they are, remembered).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .migrate import _copy, _files, _remove


@dataclass
class Transfer:
    done: list[tuple[Path, Path]] = field(default_factory=list)  # (old, new)
    skipped: list[str] = field(default_factory=list)


def size_of(folder: Path) -> int:
    return sum(_files(folder).values())


def same_drive(a: Path, b: Path) -> bool:
    b = next((p for p in [b, *b.parents] if p.exists()), b)
    return os.stat(a).st_dev == os.stat(b).st_dev


def transfer(projects: list[Path], dest: Path, mode: str, log=print) -> Transfer:
    """Move (mode "move") or copy ("copy") the projects into dest. Raises OSError (with nothing changed) when one
    fails."""
    if mode not in ("move", "copy"):
        raise ValueError(f"mode {mode!r}: move or copy")
    dest.mkdir(parents=True, exist_ok=True)
    out = Transfer()
    todo = []
    for p in projects:
        if (dest / p.name).exists():
            out.skipped.append(f"{p.name}: {dest / p.name} is there already, left in {p.parent}")
        else:
            todo.append(p)
    staged: list[tuple[Path, Path, bool]] = []  # (project, its temporary copy, renamed rather than copied)
    try:
        for p in todo:
            tmp = dest / f".{p.name}.moving"
            if tmp.exists():
                _remove(tmp)  # a run that stopped half-way
            if mode == "move" and same_drive(p, dest):
                p.rename(tmp)
                staged.append((p, tmp, True))
                continue
            log(f"{'Moving' if mode == 'move' else 'Copying'} {p.name}…")
            staged.append((p, tmp, False))
            _copy(p, tmp)
            if _files(p) != _files(tmp):
                raise OSError(f"the copy of {p} differs from it")
        for p, tmp, _ in staged:
            tmp.rename(dest / p.name)
    except OSError:
        for p, tmp, renamed in reversed(staged):
            for made in (tmp, dest / p.name):
                if not made.exists():
                    continue
                if renamed:
                    made.rename(p)  # undo
                else:
                    _remove(made)
        raise
    for p, _, renamed in staged:
        new = dest / p.name
        out.done.append((p, new))
        if mode == "move":
            if not renamed:
                try:
                    _remove(p)
                except OSError as e:
                    out.skipped.append(f"{p.name}: moved, but {p} could not be removed ({e}); remove it by hand")
            paths.moved_project(p, new)
    return out


def change_work_dir(folder: str | None, mode: str | None = None, busy: str | None = None) -> dict:
    """Change the work folder (None: the default); projects are in its Projects/. The projects of the old one (those in
    its Projects/, and those left in the folder itself from before 0.5.0) go with it, whole: mode "move" or "copy" (a
    copy's originals are then not listed). Returns {} when it is the folder already. Without a mode, when there are
    any, nothing changes and {"ask": {folder, projects, bytes, same_drive}} says what would go; `busy` (a build
    running: what to say) stops a move or copy as {"error": busy}. Else {"moved": names, "notes", "done": [(old,
    new)], "warning"?}. When a move or copy fails, it raises and nothing changes."""
    from . import stage as stage_mod

    work = Path(folder).resolve() if folder else paths.default_work_dir()
    new = work / "Projects"
    old_dir = stage_mod.PROJECTS_DIR
    if new.resolve() == old_dir.resolve():
        return {}
    inside = [p for p in stage_mod.project_dirs() if p.parent.resolve() == old_dir.resolve()]
    inside += [p for p in stage_mod.old_projects() if p.name not in {q.name for q in inside}]
    if inside and mode is None:
        return {
            "ask": {
                "folder": str(work),
                "projects": [p.name for p in inside],
                "bytes": sum(size_of(p) for p in inside),
                "same_drive": same_drive(old_dir.parent, work),
            }
        }
    if inside and busy:
        return {"error": busy}
    moved = transfer(inside, new, mode, log=print) if inside else Transfer()
    s = paths.load_settings()
    s.pop("projects_dir", None)  # the setting before 0.5.0
    if work.resolve() != paths.default_work_dir().resolve():
        s["work_dir"] = str(work)
    else:
        s.pop("work_dir", None)
    paths.save_settings(s)
    stage_mod.PROJECTS_DIR = paths.projects_dir()  # the default one is made with the first project
    if "work_dir" in s:
        stage_mod.PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    for p in inside:  # left in the old folder (a name taken in the new one): still listed
        if p.exists() and mode == "move":
            paths.remember_project(p)
    out = {"moved": [p.name for _, p in moved.done], "notes": moved.skipped, "done": moved.done}
    if paths.onedrive_root(stage_mod.PROJECTS_DIR):
        out["warning"] = (
            "This folder is in OneDrive: the builds are many large files, syncing them is slow and can lock files "
            "mid-build."
        )
    return out
