"""What was downloaded, for what request, and when: one record file per project, <project>/.manifest.json.

    {"fetched": {"ss2/build/import/overpass": {"request": {...}, "fetched_at": 1764720000},
                 "_cache/draw/import/overpass": {...}}}

The key is the folder the data went to (relative to the project) and the source's id. The record decides whether a
cache can be reused; the age is the record's, not the file's time (a project copied or unzipped elsewhere keeps its
caches' age). A folder outside any project (a scratch area) keeps its own .manifest.json.

Downloads write their data first and the record once at the end, under a lock, merged with the file as it is on
disk, swapped in whole. Two programs writing at the same instant can still lose one record: then that download is
done once more, nothing else.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

FILE = ".manifest.json"
_lock = threading.Lock()


def _home(folder: Path) -> tuple[Path, str]:
    """The record file for data in `folder`, and folder's key prefix (its path from the project)."""
    from .stage import is_project

    folder = Path(folder).resolve()
    for p in [folder, *folder.parents]:
        if is_project(p):
            return p / FILE, folder.relative_to(p).as_posix()
    return folder / FILE, ""


def _read(f: Path) -> dict:
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _key(prefix: str, source: str) -> str:
    return f"{prefix}/{source}" if prefix else source


def get(folder: Path, source: str) -> dict | None:
    """{"request": ..., "fetched_at": unix seconds} for `source`'s data in `folder`, or None."""
    f, prefix = _home(folder)
    return _read(f).get("fetched", {}).get(_key(prefix, source))


def put(folder: Path, source: str, request: dict, fetched_at: float | None = None) -> None:
    """Record that `source`'s data in `folder` was fetched for `request`, now (or at fetched_at)."""
    from .files import write_atomic

    f, prefix = _home(folder)
    rec = {"request": request, "fetched_at": round(time.time() if fetched_at is None else fetched_at)}
    with _lock:
        data = _read(f)
        data.setdefault("fetched", {})[_key(prefix, source)] = rec
        write_atomic(f, json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False))
        _hide(f)


def rename_prefix(project: Path, old: str, new: str) -> None:
    """A project's records of the data in folder `old` (relative to the project) now under `new`, when the folder
    moved there: their keys renamed, nothing else changed."""
    from .files import write_atomic

    f = Path(project) / FILE
    with _lock:
        data = _read(f)
        recs = data.get("fetched", {})
        moved = {k: k.replace(old, new, 1) for k in recs if k == old or k.startswith(old + "/")}
        if not moved:
            return
        data["fetched"] = {moved.get(k, k): v for k, v in recs.items()}
        write_atomic(f, json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False))
        _hide(f)


def _hide(f: Path) -> None:
    """Hidden on Windows too (a dot hides it elsewhere): not a file to open."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetFileAttributesW(str(f), 0x2)  # FILE_ATTRIBUTE_HIDDEN


def age_days(rec: dict) -> float:
    return (time.time() - rec["fetched_at"]) / 86400
