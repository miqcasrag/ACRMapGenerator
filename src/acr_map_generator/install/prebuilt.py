"""The builder's tools that come finished in the Windows package (_internal\\prebuilt, made by packaging/prebuilt.ps1):
with them Install needs PowerShell 7 only (#98). From the source tree there are none, and the builder makes its tools on
the PC, with the .NET SDK and Rust.

They run from the builder's work folder, in the places the builder makes its own in: retoc and CUE4Parse keep the Oodle
library they download beside the tool, and the app's folder is replaced by the next version."""

from __future__ import annotations

import filecmp
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from ..core import paths

DIR = paths.INSTALL_DIR / "prebuilt"
EXE = ".exe" if sys.platform == "win32" else ""
READY = "ACRXS_TOOLS_READY"  # the builder's scripts leave the tools alone when it is set
TOOLS = (
    "acr-ref",
    "acr-additive",
    "acr-play",
    "bin",
    "dotnet",
)  # codriver-voice and acr-textures run from where they are
# The copied tools' date. An old one: `dotnet publish` leaves a newer .exe as it is, and someone who goes on with the
# source tree in the same work folder would keep the package's.
OLD = 946684800  # 2000-01-01


def there() -> bool:
    return (DIR / "acr-ref" / f"acr-ref{EXE}").is_file()


def mappings_tool(work: Path) -> Path:
    """acr-mappings.exe: the package's own, else the one built into the work folder."""
    return (DIR if there() else work / "bin") / "bin" / f"acr-mappings{EXE}"


def _same(src: Path, dst: Path) -> bool:
    if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
        return False
    # the runtime's files are in a folder named after its version
    return src.is_relative_to(DIR / "dotnet") or filecmp.cmp(src, dst, shallow=False)


def place(work: Path, log: Callable[[str], None]) -> None:
    """The tools into the work folder, those that are not there or are others (an older version's, or built there)."""
    placed = []
    for tool in TOOLS:
        for src in sorted(f for f in (DIR / tool).rglob("*") if f.is_file()):
            dst = work / "bin" / src.relative_to(DIR)
            if _same(src, dst):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".new")
            shutil.copyfile(src, tmp)
            os.utime(tmp, (OLD, OLD))
            os.replace(tmp, dst)
            if tool not in placed:
                placed.append(tool)
                if tool == "acr-play":  # what the source tree's was built from: it is not that one any more
                    (dst.parent / "sources.txt").unlink(missing_ok=True)
    for kind in ("shared/Microsoft.NETCore.App", "host/fxr"):  # an older version's runtime
        for old in (work / "bin" / "dotnet" / kind).glob("*"):
            if not (DIR / "dotnet" / kind / old.name).is_dir():
                shutil.rmtree(old, ignore_errors=True)
    if placed:
        log(f"  the builder's tools: {', '.join(placed)} put into {work / 'bin'}")
