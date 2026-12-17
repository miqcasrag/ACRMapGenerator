"""Reading COPC (Cloud Optimized Point Cloud) files over HTTP: only the points near a line, for any point cloud
provider that serves COPC.LAZ (IGN LiDAR HD in France; swisstopo, NRCan and others elsewhere).

A COPC file keeps its points in an octree of compressed chunks with an index, and the server answers HTTP Range
requests, so only the chunks within a band of the line are read. Requests are spaced `gap` s apart (a provider's
server limit: IGN takes one a second), up to `workers` of them waiting for their answers at once, neighbouring chunks are merged into one request, and every chunk is cached on
disk on its own (a line moved reads the chunks it read before from the disk, and asks only for the others).

Points are read as LAS point formats 6 to 10: the first 30 bytes, which they share (x, y, z, intensity, returns,
classification), whatever comes after (RGB, NIR, waveform). Classes follow ASPRS: 2 is ground.
"""

from __future__ import annotations

import hashlib
import queue
import struct
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import lazrs
import numpy as np
import requests

from ..job import check_cancelled
from .registry import USER_AGENT

MERGE_GAP = 256 * 1024  # bytes: chunks closer than this are fetched in one request
HEAD_BYTES = 65536  # header and VLRs (COPC info, LAZ VLR) fit in this
# A server (the Géoplateforme) sometimes never answers a request (about 1 in 10 at times) while the same one asked again comes
# at once: a request with no byte for this long is asked again straight away, not after 120 s.
READS = (15, 15, 60, 120)  # the read timeout of each try (s): a range begins in about 1 s; later tries wait longer


def _point_dtype(record_len: int) -> np.dtype:
    """LAS point formats 6-10: their common first 30 bytes, the rest of a record_len-byte record skipped."""
    base = [
        ("X", "<i4", 0),
        ("Y", "<i4", 4),
        ("Z", "<i4", 8),
        ("intensity", "<u2", 12),
        ("returns", "u1", 14),  # return number (low 4 bits), number of returns (high 4 bits)
        ("classification", "u1", 16),
    ]
    return np.dtype(
        {"names": [n for n, _, _ in base], "formats": [f for _, f, _ in base], "offsets": [o for *_, o in base],
         "itemsize": record_len}
    )  # fmt: skip


@dataclass
class Points:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    intensity: np.ndarray
    classification: np.ndarray
    last_return: np.ndarray  # bool

    @staticmethod
    def concat(parts: list[Points]) -> Points:
        if not parts:
            e = np.empty(0)
            return Points(e, e, e, e.astype(np.uint16), e.astype(np.uint8), e.astype(bool))
        return Points(*(np.concatenate([getattr(p, f) for p in parts]) for f in Points.__dataclass_fields__))


def _path(cache: Path, url: str, rng: tuple[int, int] | None = None, params: dict | None = None) -> Path:
    key = hashlib.sha1(repr((url, rng, sorted((params or {}).items()))).encode()).hexdigest()
    return cache / f"{key}.bin"


def _put(f: Path, data: bytes) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(f)


def _merge(chunks: list[tuple[int, int, int]], gap: int) -> list[list[int]]:
    """Byte ranges [a, b) covering the chunks (offset, size, count; sorted), neighbours within `gap` in one."""
    merged: list[list[int]] = []
    for no, size, _count in chunks:
        if merged and no - merged[-1][1] <= gap:
            merged[-1][1] = max(merged[-1][1], no + size)
        else:
            merged.append([no, no + size])
    return merged


@dataclass
class Got:
    data: dict[int, bytes]  # chunk offset -> its bytes
    requests: int
    bytes: int
    cached: int  # chunks read from the disk


class Reader:
    """COPC reading for one server: `gap` s at least from one request to the next, whether or not the one before has
    been answered (`workers` at most at once), chunks within `merge_gap` bytes in one."""

    def __init__(self, gap: float = 0.0, merge_gap: int = MERGE_GAP, workers: int = 1) -> None:
        self.gap, self.merge_gap, self.workers = gap, merge_gap, workers
        self._lock = threading.Lock()
        self._next = 0.0  # no request before this (time.monotonic)

    def _turn(self) -> None:
        """Wait for this request's turn."""
        while True:
            with self._lock:
                wait = self._next - time.monotonic()
                if wait <= 0:
                    self._next = time.monotonic() + self.gap
                    return
            time.sleep(wait)

    def _pause(self, seconds: float) -> None:
        """No request at all for a while: the server says they are too many."""
        with self._lock:
            self._next = max(self._next, time.monotonic() + seconds)

    def get(
        self, url: str, cache: Path, rng: tuple[int, int] | None = None, params: dict | None = None, store: bool = True
    ) -> bytes:
        """GET (a byte range of) url, cached under cache/ (unless not `store`); never faster than one request per
        `gap` s."""
        f = _path(cache, url, rng, params)
        if f.exists():
            return f.read_bytes()
        headers = {"User-Agent": USER_AGENT}
        if rng:
            headers["Range"] = f"bytes={rng[0]}-{rng[1] - 1}"
        r, err = None, None
        for attempt, read in enumerate(READS):
            self._turn()
            try:
                r = requests.get(url, params=params, headers=headers, timeout=(10, read))
            except (requests.Timeout, requests.ConnectionError) as e:
                r, err = None, e
            if r is not None and r.status_code in (200, 206):
                break
            if isinstance(err, requests.Timeout) and r is None:
                continue  # no answer: asked again at once (still `gap` s after the last)
            back_off = 5 * (attempt + 1)
            if r is not None and r.status_code == 429:
                self._pause(back_off)  # the others too
            else:
                time.sleep(back_off)  # a dropped connection or a server hiccup
        else:
            status = r.status_code if r is not None else repr(err)
            raise RuntimeError(f"point cloud request failed ({status}): {url}")
        if store:
            _put(f, r.content)
        return r.content

    def _each(self, url: str, cache: Path, ranges: list[tuple[int, int]]) -> Iterator[tuple[tuple[int, int], bytes]]:
        """Each byte range and its bytes as they come, `workers` asked for at once; the first error is raised, and no
        more are asked for. Daemon threads, not a ThreadPoolExecutor: Python waits for that one's at its end, so the
        app closed while one waits for its answer would stay."""
        todo: queue.SimpleQueue = queue.SimpleQueue()
        done: queue.SimpleQueue = queue.SimpleQueue()
        stop = threading.Event()
        for rng in ranges:
            todo.put(rng)

        def work() -> None:
            while not stop.is_set():
                try:
                    rng = todo.get_nowait()
                except queue.Empty:
                    return
                try:
                    done.put((rng, self.get(url, cache, rng, store=False), None))
                except Exception as e:  # noqa: BLE001 - raised where the ranges are asked for
                    stop.set()  # no more are asked for
                    done.put((rng, b"", e))

        for _ in range(min(self.workers, len(ranges))):
            threading.Thread(target=work, name="acrmg-copc", daemon=True).start()
        try:
            for _ in ranges:
                while True:
                    check_cancelled()
                    try:
                        rng, blob, err = done.get(timeout=0.25)
                        break
                    except queue.Empty:
                        pass
                if err is not None:
                    raise err
                yield rng, blob
        finally:
            stop.set()

    def chunks(self, url: str, cache: Path, need: list[tuple[int, int, int]]) -> Got:
        """The chunks' bytes: each from the disk when it was read before, the others in as few requests as they merge
        into, then kept on the disk one by one. A cache from before (one file per merged request) is read too, and
        split."""
        data: dict[int, bytes] = {}
        for a, b in _merge(need, self.merge_gap):  # the requests as they were made before chunks were kept one by one
            f = _path(cache, url, (a, b))
            if f.exists() and not any((no, no + size) == (a, b) for no, size, _count in need):  # one chunk: as it is
                blob = f.read_bytes()
                for no, size, _count in need:
                    if a <= no and no + size <= b:
                        data[no] = blob[no - a : no - a + size]
                        _put(_path(cache, url, (no, no + size)), data[no])
                f.unlink()
        for no, size, _count in need:
            f = _path(cache, url, (no, no + size))
            if no not in data and f.exists():
                data[no] = f.read_bytes()
        cached = len(data)
        todo = [c for c in need if c[0] not in data]
        merged = _merge(todo, self.merge_gap)
        for (a, b), blob in self._each(url, cache, [(a, b) for a, b in merged]):
            for no, size, _count in todo:
                if a <= no and no + size <= b:
                    data[no] = blob[no - a : no - a + size]
                    _put(_path(cache, url, (no, no + size)), data[no])
        return Got(data, len(merged), int(sum(b - a for a, b in merged)), cached)

    def read_near(self, url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The file's points whose octree chunk lies within `band` m of any of the points (in the file's CRS, a line
        sampled every few metres), and what it cost."""
        head = self.get(url, cache, (0, HEAD_BYTES))
        hdr_size = struct.unpack_from("<H", head, 94)[0]
        n_vlr = struct.unpack_from("<I", head, 100)[0]
        fmt = head[104] & 0x3F
        record_len = struct.unpack_from("<H", head, 105)[0]
        if not 6 <= fmt <= 10:
            raise ValueError(f"point format {fmt} (COPC has 6 to 8): {url}")
        scale = np.array(struct.unpack_from("<3d", head, 131))
        offset = np.array(struct.unpack_from("<3d", head, 155))
        pos, laszip, info = hdr_size, None, None
        for _ in range(n_vlr):
            user = head[pos + 2 : pos + 18].rstrip(b"\0").decode()
            rid, length = struct.unpack_from("<HH", head, pos + 18)
            body = head[pos + 54 : pos + 54 + length]
            if user == "laszip encoded" and rid == 22204:
                laszip = body
            elif user == "copc" and rid == 1:
                info = struct.unpack_from("<5dQQ", body, 0)
            pos += 54 + length
        if laszip is None or info is None:
            raise ValueError(f"not a COPC file: {url}")
        cx, cy, _cz, half, _spacing, root_off, root_size = info
        nodes, pages = [], [(root_off, root_size)]
        while pages:
            o, n = pages.pop()
            page = self.get(url, cache, (o, o + n))
            for i in range(n // 32):
                d, x, y, _z, no, size, count = struct.unpack_from("<4iQii", page, 32 * i)
                if count == -1:
                    pages.append((no, size))
                elif count > 0:
                    nodes.append((d, x, y, no, size, count))
        need = []  # chunks whose square comes within `band` of the points
        for d, x, y, no, size, count in nodes:
            w = 2 * half / (1 << d)
            x0, y0 = cx - half + x * w, cy - half + y * w
            dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + w)), 0)
            dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + w)), 0)
            if (np.hypot(dx, dy) <= band).any():
                need.append((no, size, count))
        need.sort()
        got = self.chunks(url, cache, need)
        dtype = _point_dtype(record_len)
        parts = []
        for no, size, count in need:
            out = bytearray(count * record_len)
            lazrs.decompress_points_with_chunk_table(got.data[no], laszip, out, [(count, size)])
            p = np.frombuffer(bytes(out), dtype=dtype)
            r = p["returns"]
            parts.append(
                Points(
                    p["X"] * scale[0] + offset[0],
                    p["Y"] * scale[1] + offset[1],
                    p["Z"] * scale[2] + offset[2],
                    p["intensity"].copy(),
                    p["classification"].copy(),
                    (r & 0x0F) == (r >> 4),
                )
            )
        cost = {"chunks": len(need), "requests": got.requests, "bytes": got.bytes, "cached": got.cached}
        return Points.concat(parts), cost
