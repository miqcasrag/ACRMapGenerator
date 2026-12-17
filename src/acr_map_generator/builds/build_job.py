"""BuildJob: pipeline.build for the GUI in a background thread, with the steps' prints sent to its log and
their download progress read from them."""

from __future__ import annotations

import io
import re
import sys
import threading
import time
from collections.abc import Callable

from .. import pipeline
from ..job import Cancelled, Job

PROGRESS = re.compile(r"(\d+)\s*/\s*(\d+)\s*$")  # "  40/120", "  tile 3/8": the steps' download progress


class _ThreadOut(io.TextIOBase):
    """sys.stdout that sends a thread's prints to that thread's sink (the steps report progress with print)."""

    def __init__(self, base):
        self.base = base
        self.sinks: dict[int, Callable[[str], None]] = {}
        self._buf: dict[int, str] = {}

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        tid = threading.get_ident()
        sink = self.sinks.get(tid)
        if sink is None:
            return self.base.write(s) if self.base else len(s)
        buf = self._buf.get(tid, "") + s
        *lines, self._buf[tid] = buf.split("\n")
        for line in lines:
            sink(line)
        return len(s)

    def flush(self) -> None:
        if self.base:
            self.base.flush()


def _sink_stdout(sink: Callable[[str], None] | None) -> None:
    """Route this thread's prints to sink (None: back to the console)."""
    if not isinstance(sys.stdout, _ThreadOut):
        sys.stdout = _ThreadOut(sys.stdout)
    out = sys.stdout
    tid = threading.get_ident()
    if sink is None:
        rest = out._buf.pop(tid, "")
        if rest and tid in out.sinks:
            out.sinks[tid](rest)
        out.sinks.pop(tid, None)
    else:
        out.sinks[tid] = sink


class BuildJob(Job):
    """Builds stages one after the other in a background thread. `prepare(stage_id)` runs first for each stage
    (the GUI writes the stage file from the route there)."""

    thread_name = "acrmg-build"

    def __init__(
        self,
        stage_ids: list[str],
        *,
        force: bool = False,
        prepare: Callable[[str], None] | None = None,
        log: Callable[[str], None] | None = None,
        targets: list[str] | None = None,
    ):
        super().__init__(log)
        self.stage_ids = list(stage_ids)
        self.force = force
        self.targets = targets  # the steps to bring up to date (with what they need); None: all (a build)
        self.prepare = prepare
        self.progress: list[int] | None = None
        self.steps: dict[str, dict[str, str]] = {s: {} for s in self.stage_ids}  # stage -> step -> status
        self.errors: dict[str, str] = {}

    def _more(self) -> dict:
        return {
            "progress": self.progress,
            "stages": self.stage_ids,
            "fetch": self.targets is not None and set(self.targets) <= set(pipeline.FETCH_STEPS),
            "steps": {k: dict(v) for k, v in self.steps.items()},
            "errors": dict(self.errors),
        }

    def _line(self, line: str) -> None:
        if not line.strip():
            return
        m = PROGRESS.search(line)
        if m:
            with self._lock:
                self.progress = [int(m.group(1)), int(m.group(2))]
        self.log(line)

    def _event(self, e: dict) -> None:
        name, ev = e["step"], e["event"]
        if ev == "start" and self._cancel.is_set():
            raise Cancelled()
        with self._lock:
            row = self.steps[self.stage]
            if ev == "start":
                self.step, self.progress = name, None
                row[name] = "running"
            elif ev == "skip":
                row[name] = "skipped"
            elif ev == "done":
                row[name] = "built"
            elif ev == "error":
                row[name] = "failed"
                self.errors[self.stage] = f"{name}: {e['error']}"
        if ev == "start":
            self.log(f"{self.stage}: {name}" + (f" ({e['reason']})" if e.get("reason") else ""))
        elif ev == "done":
            self.log(f"{self.stage}: {name} done in {e['seconds']} s")
        elif ev == "error":
            self.log(f"{self.stage}: {name} FAILED: {e['error']}")

    def _run(self) -> None:
        _sink_stdout(self._line)
        state = "done"
        try:
            for sid in self.stage_ids:
                if self._cancel.is_set():
                    state = "cancelled"
                    break
                with self._lock:
                    self.stage, self.step, self.progress = sid, None, None
                try:
                    if self.prepare:
                        with self._lock:
                            self.step = "stage file"
                        self.prepare(sid)
                    res = pipeline.build(sid, targets=self.targets, force=self.force, on_event=self._event)
                except Cancelled:
                    state = "cancelled"
                    self.log(f"{sid}: cancelled")
                    break
                except Exception as e:  # noqa: BLE001 - shown in the app; the next stage still builds
                    with self._lock:
                        self.errors[sid] = f"{type(e).__name__}: {e}"
                    self.log(f"{sid}: FAILED: {type(e).__name__}: {e}")
                    state = "failed"
                    continue
                if any(r["status"] == "failed" for r in res):
                    state = "failed"
        finally:
            _sink_stdout(None)
            with self._lock:
                self.state, self.step, self.progress = state, None, None
                self.finished = time.time()
