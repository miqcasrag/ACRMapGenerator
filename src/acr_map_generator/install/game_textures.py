"""The game's own ground and road textures, and its models, for the app's 3D view: read from the user's installed game with the builder's acr-textures
into the app data folder, game-textures/: .dds files the page gives to the graphics card as they are, and .model ones, a
mesh with what its materials are (model_materials).
Nothing of the game is in this repository, a project, a Stage IR or a stage pack.

Only the textures a Ground look (native_terrain_texturing.TEXTURES) or a road can have, the models a stage can place
(MODELS), the materials the builder gives them and the roads (MATERIALS) and the textures those name are read, each when it is first asked for,
and again when the game's build changes. The game is never started for it: until an install made the
usmap of this build, the ones kept are all there is, and `why` says what is missing. It takes none of an install's locks: it
writes only its own tool's folder, and an install can run meanwhile."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from ..builds.ground_look import road_files
from ..core import paths
from ..core.files import run_text, write_atomic
from ..export import pebbles, rally_objects, roadside
from ..export.game_assets import HOUSES, STONES
from ..export.scenery import GROUND_COVER, TREE_MESHES
from ..native_terrain_texturing import TEXTURES as GROUND_TEXTURES
from . import folders, lock, needs, prebuilt


def _placed() -> tuple[set[str], set[str]]:
    """The game's meshes a stage can place, and the materials the generator gives them in place of their own."""
    kinds = {*rally_objects.PIECES, *rally_objects.POLES, *rally_objects.LIGHTS}
    drawn = [t["acr_render"] for t in rally_objects.templates(kinds, rally_objects.everyone()).values()]
    drawn.append(roadside.GUARD_GAME)
    meshes = {r["mesh"] for r in drawn}
    meshes |= {m.path for by in (HOUSES, TREE_MESHES, GROUND_COVER, STONES, roadside.ROCKS) for m in by.values()}
    meshes |= {m for p in roadside.LINE_PROPS.values() for m in (p.mesh, p.post) if m}
    materials = {m for r in drawn for m in (r.get("material"), *(r.get("materials") or ())) if m}
    materials |= {m.material for m in GROUND_COVER.values() if m.material} | pebbles.materials()
    return meshes, materials


_meshes, _materials_given = _placed()
_roads, _road_textures = road_files()
MODELS: frozenset[str] = frozenset(_meshes)
MATERIALS: frozenset[str] = frozenset(_materials_given | _roads)
TEXTURES: frozenset[str] = frozenset(GROUND_TEXTURES | _road_textures)
DESCRIBED = MODELS | MATERIALS  # kept as .model files
MODEL_PX = 1024  # the largest side of a model's texture: a stage has some hundred of them
MAGIC = b"ACRM"
MODEL_FORMAT = "models 2"  # what a .model file holds (Model.cs): those kept with another are read again

SHA = re.compile(r"[0-9a-f]{64}")
PATH = re.compile(r"/Game(/[\w-]+)+")
MOST = 64 << 20  # bytes: a texture of the game is a few MB
_sound: set[tuple[Path, int]] = set()  # the files drop_damaged found right, with the time they were written
reading = threading.Lock()  # one reading at a time in this app
READ_S = 240  # for a BATCH of files
BATCH = 50
TOOL = "acr-textures"
OODLE = "oodle-data-shared.dll" if sys.platform == "win32" else "liboodle-data-shared.so"
BUILD_S = (
    240  # the tool's build from the source tree: its NuGet packages are there already, as an install needs the same
)


@dataclass
class Found:
    """The textures there are, by their /Game/ path, and why some are not there or may be of an older game: "" (nothing to
    say), "game", "prepare" or "failed" (`detail`)."""

    files: dict[str, Path] = field(default_factory=dict)
    why: str = ""
    detail: str = ""


def folder() -> Path:
    return paths.app_data_dir() / "game-textures"


def _index() -> dict[str, list]:
    """The textures kept: {path: [SHA-256, bytes, the game's build it was read from (_of)]}."""
    try:
        kept = json.loads((folder() / "index.json").read_text(encoding="utf-8")).items()
    except (OSError, ValueError, AttributeError):
        return {}
    return {p: v for p, v in kept if PATH.fullmatch(p) and _is_entry(v)}


def _is_entry(v) -> bool:
    return (
        isinstance(v, list)
        and [type(x) for x in v] == [str, int, str]
        and bool(SHA.fullmatch(v[0]))
        and 0 < v[1] <= MOST
    )


def _file(path: str, sha: str) -> Path:
    """Named by its content too: one read again has another address, and is never written over while the page loads it."""
    return folder() / f"{path.rsplit('/', 1)[-1]}-{sha[:12]}{_suffix(path)}"


def _suffix(path: str) -> str:
    return ".model" if path in DESCRIBED else ".dds"


def _there(path: str, entry: list) -> bool:
    try:
        return _file(path, entry[0]).stat().st_size == entry[1]
    except OSError:
        return False


def _known(wanted: Iterable[str]) -> list[str]:
    wanted = list(dict.fromkeys(wanted))
    allowed = TEXTURES | DESCRIBED
    if not allowed.issuperset(wanted):
        allowed |= _model_textures()
    return [p for p in wanted if p in allowed]


def _model_textures() -> set[str]:
    """The textures the models and materials kept here name."""
    files = (_file(p, v[0]) for p, v in _index().items() if p in DESCRIBED and _there(p, v))
    return {t for f in files for m in model_materials(f) for t in m["textures"].values() if PATH.fullmatch(t)}


def model_materials(file: Path) -> list[dict]:
    """What a .model file says of its materials: [{textures: {parameter: /Game/ path}, ...}] (acr-textures' Model.cs)."""
    try:
        return _materials(file, file.stat().st_mtime_ns)
    except OSError:
        return []


@cache
def _materials(file: Path, written: int) -> list[dict]:
    """written: when, as a damaged file is written again under the same name."""
    try:
        with open(file, "rb") as f:
            magic, size = struct.unpack("<4sI", f.read(8))
            found = json.loads(f.read(size))["materials"] if magic == MAGIC else []
        return [m for m in found if isinstance(m["textures"], dict)]
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return []


def entries(wanted: Iterable[str]) -> dict[str, list]:
    """Those of the wanted textures that are there already, as _index has them."""
    have = _index()
    return {p: have[p] for p in _known(wanted) if p in have and _there(p, have[p])}


def kept(wanted: Iterable[str]) -> dict[str, Path]:
    return {p: _file(p, v[0]) for p, v in entries(wanted).items()}


def drop_damaged(wanted: Iterable[str]) -> None:
    """Delete the kept files that no longer have their content, for them to be read again. Each is checked once by this
    app, and again when it was written since."""
    for path, (sha, *_) in entries(wanted).items():
        file = _file(path, sha)
        try:
            seen = file, file.stat().st_mtime_ns
            if seen in _sound:
                continue
            if _sha(file) == sha:
                _sound.add(seen)
            else:
                file.unlink()
        except OSError:
            continue


def missing(wanted: Iterable[str], game: str) -> list[str]:
    """The wanted textures not kept from this build of the game."""
    have = entries(wanted)
    return [p for p in _known(wanted) if p not in have or have[p][2] != _of(p, game)]


def _of(path: str, game: str) -> str:
    """What a file read from this build of the game is kept as."""
    return f"{game} {MODEL_FORMAT}" if path in DESCRIBED else game


def keep(new: dict[str, tuple[Path, str]]) -> None:
    """Take in the textures read ({path: its file, moved from there, and the game's build}), each in place of the one
    kept before: one that could not be read again stays."""
    with lock.waited(folder() / "index.lock", "another app is keeping textures", wait=30):
        have = _index()
        for path, (file, game) in new.items():
            sha = _sha(file)
            have[path] = [sha, file.stat().st_size, game]
            if not _there(path, have[path]):
                shutil.move(file, _file(path, sha))
        write_atomic(folder() / "index.json", json.dumps(have, indent=1))
        now = {_file(p, v[0]).name for p, v in have.items()}
        for path in new:
            for old in folder().glob(f"{path.rsplit('/', 1)[-1]}-*{_suffix(path)}"):
                if old.name not in now:
                    old.unlink(missing_ok=True)


def incoming() -> tempfile.TemporaryDirectory:
    """Where new ones are written before `keep` takes them: beside the others, on the same drive."""
    folder().mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=folder(), prefix="new-", ignore_cleanup_errors=True)


def read(wanted: Iterable[str], log: Callable[[str], None] = print) -> Found:
    """The wanted textures, those not kept from this build of the game read from it. A few seconds the first time."""
    wanted = _known(wanted)
    with reading:
        why, detail = _read(wanted, log)
    return Found(kept(wanted), why, detail)


def _read(wanted: list[str], log: Callable[[str], None]) -> tuple[str, str]:
    game, work = folders.game_dir(), folders.work_dir()
    if game is None:
        return "game", ""
    usmap = needs.usmap(game, work)[0] if work else None
    if usmap is None:
        return "prepare", ""
    drop_damaged(wanted)
    todo = missing(wanted, usmap.stem)
    if not todo:
        return "", ""
    try:
        tool = _tool(work, log)
        if tool is None:
            return "prepare", ""
        unread = []
        for i in range(0, len(todo), BATCH):  # each kept as it is read: a slow PC goes on from there the next time
            with incoming() as tmp:
                batch, listed = todo[i : i + BATCH], Path(tmp) / "wanted.txt"
                listed.write_text(
                    "".join(f"{p}\t{0 if p in TEXTURES else MODEL_PX}\n" for p in batch), encoding="utf-8"
                )
                where = ["--game", str(game), "--usmap", str(usmap), "--oodle", str(_oodle(work)), "--out", tmp]
                said = run_text(
                    [str(tool), *where, "--list", str(listed)],
                    timeout=READ_S,
                    check=False,
                    creationflags=needs.NO_WINDOW,
                )
                if said.returncode != 0:
                    return "failed", _first(said.stderr or said.stdout)
                made = {p: Path(tmp) / f"{n}{_suffix(p)}" for n, p in enumerate(batch)}
                keep({p: (f, _of(p, usmap.stem)) for p, f in made.items() if f.is_file()})
            unread += [line for line in said.stdout.splitlines() if line.startswith("unread ")]
        for line in unread:
            log(line)
        return ("failed", unread[0][:300]) if unread else ("", "")
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        return "failed", str(e)


def _oodle(work: Path) -> Path:
    """The folder of the tool's Oodle library: a copy of the one an install's tools have, when there is one, for a PC that
    cannot download it (builder/docs/troubleshooting.md). Another one there, the tool's or the user's, is left as it is."""
    own, copied = work / "bin" / TOOL / OODLE, work / "bin" / TOOL / "oodle-copied.txt"
    files = (work / "bin" / t / OODLE for t in ("acr-ref", "acr-additive"))
    file = next((f for f in files if f.is_file()), None)
    if file is None:
        return own.parent
    theirs, mine = _sha(file), _sha(own) if own.exists() else None
    ours = copied.read_text(encoding="utf-8").split() if copied.exists() else []
    if mine == theirs or (mine and mine not in ours):
        return own.parent
    own.parent.mkdir(parents=True, exist_ok=True)
    new = own.with_name(f"{OODLE}.new")
    shutil.copyfile(file, new)
    # the one there and the one coming: whichever is there after a replacement that failed is known as a copy
    write_atomic(copied, "\n".join(filter(None, (mine, theirs))))
    new.replace(own)
    return own.parent


def _sha(file: Path) -> str:
    with open(file, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _tool(work: Path, log: Callable[[str], None]) -> Path | None:
    """acr-textures.exe: the package's own, else the one built into the work folder, built again when its sources changed;
    None without the .NET SDK to build it."""
    if prebuilt.there():
        return prebuilt.DIR / TOOL / f"{TOOL}{EXE}"
    tools, to = folders.BUILDER / "tools", work / "bin" / TOOL
    exe, built = to / f"{TOOL}{EXE}", to / "sources.txt"
    sources = [
        *sorted((tools / TOOL).glob("*.cs*")),
        tools / "acr-ref" / "OodleFile.cs",
        tools / "acr-ref" / "GameMesh.cs",
        tools / "Directory.Build.props",
    ]
    now = "\n".join(f"{f.name} {hashlib.sha256(f.read_bytes()).hexdigest()}" for f in sources)
    with lock.waited(work / "bin" / f"{TOOL}.lock", "another app is building acr-textures", wait=BUILD_S):
        if exe.is_file() and built.is_file() and built.read_text(encoding="utf-8") == now:
            return exe
        if needs.dotnet_sdk() is None:
            return None
        log("building acr-textures")
        publish = ["dotnet", "publish", str(tools / TOOL / "AcrTextures.csproj"), "-c", "Release", "-o", str(to)]
        said = run_text([*publish, "--nologo", "-v", "q"], timeout=BUILD_S, check=False, creationflags=needs.NO_WINDOW)
        if said.returncode != 0:
            raise RuntimeError(f"acr-textures could not be built: {_first(said.stdout or said.stderr)}")
        built.write_text(now, encoding="utf-8")
    return exe


def _first(said: str) -> str:
    return next((ln.strip() for ln in said.splitlines() if ln.strip()), "no reason given")[:300]
