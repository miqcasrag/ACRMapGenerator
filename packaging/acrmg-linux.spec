# PyInstaller spec of the Linux package: one folder with the window (ACRMapGenerator) and the command line
# (acr-map-generator), tarred by the workflow (.github/workflows/release.yml, job linux):
#
#   uv run --extra gui --with pyinstaller pyinstaller --noconfirm packaging/acrmg-linux.spec
#
# Like the Windows spec (packaging/acrmg.spec), but on Linux the window runs on Qt (pywebview[pyside6], see
# pyproject.toml): PySide6 is collected, not excluded, and the Qt platform is the hidden import, not WebView2's.
# The builder's finished tools are a Windows thing (packaging/prebuilt.ps1 makes .exe files the builder's scripts
# call by that name): a package made without them builds its tools on the user's PC (.NET SDK, cargo), as the
# source tree does. The workflow puts the licences next to the programs, where they are seen.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821 - set by PyInstaller
SKIP_DIRS = {"work", "bin", "obj", "target", "node_modules", ".git", "__pycache__"}


def tree(src: str, dest: str) -> list[tuple[str, str]]:
    """Every file under ROOT/src as (file, its folder under dest), without build output or caches."""
    out = []
    for folder, dirs, files in os.walk(ROOT / src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = Path(folder).relative_to(ROOT / src)
        out += [(str(Path(folder) / f), str(Path(dest) / rel)) for f in files if not f.endswith((".pyc", ".pyo"))]
    return out


datas = (
    tree("src/acr_map_generator", "acr_map_generator")
    + tree("builder", "builder")
    + tree("tools", "tools")
    + tree("examples", "examples")
    + [(str(ROOT / "locations" / "_template.toml"), "locations")]
    + copy_metadata("acr-map-generator")  # app_version(), the IR's generator version
    + collect_data_files("tzdata")  # the sky's time zone (install._zones)
    + collect_data_files("pyproj")  # proj.db
    + collect_data_files("rasterio")  # GDAL data
    + collect_data_files("webview")  # pywebview's js
    + collect_data_files("piper")  # piper-tts: the co-driver's voice on Linux (the tts-voice command)
)

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "gui.py"), str(ROOT / "packaging" / "cli.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=collect_submodules("acr_map_generator")
    + collect_submodules("rasterio")
    + ["webview.platforms.qt", "piper"],
    excludes=["tkinter", "PyQt5", "PyQt6", "IPython", "pytest"],
)
pyz = PYZ(a.pure)  # noqa: F821

gui = EXE(  # noqa: F821
    pyz,
    [s for s in a.scripts if s[0] != "cli"],  # the runtime hooks and gui.py
    exclude_binaries=True,
    name="ACRMapGenerator",
    console=False,
)
cli = EXE(  # noqa: F821
    pyz,
    [s for s in a.scripts if s[0] != "gui"],
    exclude_binaries=True,
    name="acr-map-generator",
    console=True,
)
COLLECT(  # noqa: F821
    gui,
    cli,
    a.binaries,
    a.datas,
    name="ACRMapGenerator",
)
