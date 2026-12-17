"""The map's national aerial backgrounds kept on disk: each tile asked of its server once, then read from the app's
cache folder, so moving the map, opening a project again or starting the app again asks the servers nothing new.

The page asks for a tile at the local file server (gui/files.py made_url, "z/x/y", y from the top); this module answers
from the cache, or asks the provider's server (MapLayer.tile_url: xyz, tms, nrw or a WMS GetMap of the tile; asked again at once when it does not
answer within a few seconds) and keeps what it gets. A tile the server has none of (404, 204, empty) is remembered as such. A tile older than MAX_AGE_DAYS is
asked again (imagery is flown again every few years); when that fails, the old one is shown. The folder is kept under
MAX_BYTES (prune: the tiles kept longest go first), as the app starts.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import requests

from ..core import paths
from ..core.registry import USER_AGENT, MapLayer

MAX_AGE_DAYS = 90
MAX_BYTES = 2 * 1024**3  # the whole tile cache, about 80,000 tiles of 25 kB
# A tile server sometimes never answers one request (IGN: about 1 in 10 at times, while the same tile asked again comes
# in 0.3 s): a tile not begun within READ_TIMEOUT is asked again at once, up to TRIES times, instead of waiting 30 s
# with a grey square and one of the _reads taken.
TIMEOUT = (5, 4)  # connect, read (s): the tiles that come take under 1.5 s
TRIES = 3
_reads = threading.BoundedSemaphore(6)  # tiles asked of the servers at once (the page asks for a screenful together)
_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT
_makers: dict[str, Callable[[str], bytes | None]] = {}


def folder() -> Path:
    return paths.cache_dir() / "tiles"


def key(provider_id: str, index: int = 0) -> str:
    """A map layer's folder in the cache: its provider's id (and its place among the provider's layers after the first)."""
    return provider_id if index == 0 else f"{provider_id}-{index}"


def _fresh(f: Path) -> bool:
    return f.is_file() and time.time() - f.stat().st_mtime < MAX_AGE_DAYS * 86400


def get(name: str, layer: MapLayer, z: int, x: int, y: int, root: Path | None = None) -> bytes | None:
    """Tile z/x/y (y from the top) of a map layer: its image, or None where the server has none. From the cache when
    there; else asked of the server and kept. Raises when the server does not answer and nothing is kept."""
    if not (0 <= z <= layer.max_native_zoom and 0 <= x < 2**z and 0 <= y < 2**z):
        return None
    f = (root or folder()) / name / str(z) / str(x) / f"{y}.img"
    none = f.with_suffix(".none")
    if _fresh(f):
        return f.read_bytes()
    if _fresh(none):
        return None
    try:
        r = _ask(layer.tile_url(z, x, y))
    except requests.RequestException:
        if f.is_file():  # old, but better than a grey square while offline or the server is down
            return f.read_bytes()
        raise
    f.parent.mkdir(parents=True, exist_ok=True)
    if r.status_code in (204, 404) or (r.ok and not r.content):
        none.touch()
        f.unlink(missing_ok=True)
        return None
    if r.ok and r.headers.get("content-type", "").startswith("image/"):
        part = f.with_name(f"{y}.{threading.get_ident()}.part")  # the same tile asked twice at once: each its own
        part.write_bytes(r.content)
        part.replace(f)
        none.unlink(missing_ok=True)
        return r.content
    if f.is_file():
        return f.read_bytes()
    raise RuntimeError(f"{r.status_code} {r.headers.get('content-type', '')}")


def _ask(url: str) -> requests.Response:
    """The server's answer, asked again at once when it does not come in time (TIMEOUT, TRIES)."""
    for n in range(TRIES):
        try:
            with _reads:
                return _session.get(url, timeout=TIMEOUT)
        except requests.Timeout:
            if n == TRIES - 1:
                raise
    raise AssertionError  # not reached


def maker(name: str, layer: MapLayer) -> Callable[[str], bytes | None]:
    """get() for the file server's paths "z/x/y" of one layer (the same function each time: one URL per layer)."""
    if name not in _makers:

        def make(rest: str) -> bytes | None:
            parts = rest.split("/")
            if len(parts) != 3 or not all(p.isdigit() for p in parts):
                return None
            return get(name, layer, *(int(p) for p in parts))

        _makers[name] = make
    return _makers[name]


def prune(max_bytes: int = MAX_BYTES, root: Path | None = None) -> int:
    """The cache under max_bytes: the files kept longest deleted first. The number of bytes freed."""
    root = root or folder()
    if not root.is_dir():
        return 0
    files = []
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = Path(dirpath) / n
            try:
                s = p.stat()
            except OSError:
                continue
            files.append((s.st_mtime, s.st_size, p))
    total = sum(size for _, size, _ in files)
    freed = 0
    for _, size, p in sorted(files):
        if total - freed <= max_bytes:
            break
        try:
            p.unlink()
            freed += size
        except OSError:
            pass
    return freed


def prune_in_background() -> threading.Thread:
    t = threading.Thread(target=prune, name="acrmg-tile-prune", daemon=True)
    t.start()
    return t
