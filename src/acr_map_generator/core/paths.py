"""Where the app keeps things.

- The work folder: the user's things. By default the app's folder (Windows: %USERPROFILE%\\ACR Map Generator,
  outside the folders OneDrive syncs by default; Linux and macOS: ~/Documents/ACR Map Generator); Settings changes
  it. Projects, the user's work, one folder per location (core/stage.py), are in its Projects/; projects opened
  from elsewhere are remembered in the settings. Before 0.5.0 projects went in the work folder itself (see
  work_dir).
- App data, per machine: the co-driver's recordings and voices, local menu images, the settings
  (Windows %LOCALAPPDATA%\\ACRMapGenerator, Linux ~/.local/share/ACRMapGenerator, macOS ~/Library/Application Support).
- Cache, per machine: the window's browser data, areas that are not stages, lock files.
- The install folder (the source tree when run from it, the package's _internal folder in the Windows package):
  builder/, tools/, the examples, the template. Read only.

ACRMG_HOME (tests, a second copy of the app): app data and cache under that folder instead.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import platformdirs

APP = "ACRMapGenerator"
APP_NAME = "ACR Map Generator"  # the projects folder's name
# The source tree; in the Windows package (PyInstaller) the folder its files are unpacked to (_internal\), where
# packaging/acrmg.spec puts builder/, tools/, locations/ and examples/ as they are in the source tree.
INSTALL_DIR = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]


def app_data_dir() -> Path:
    home = os.environ.get("ACRMG_HOME")
    return Path(home) / "data" if home else platformdirs.user_data_path(APP, appauthor=False)


def cache_dir() -> Path:
    home = os.environ.get("ACRMG_HOME")
    return Path(home) / "cache" if home else platformdirs.user_cache_path(APP, appauthor=False)


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def load_settings() -> dict:
    p = settings_path()
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        return {}


def save_settings(settings: dict) -> None:
    from .files import write_atomic

    settings_path().parent.mkdir(parents=True, exist_ok=True)
    write_atomic(settings_path(), json.dumps(settings, indent=2, ensure_ascii=False))


def app_folder() -> Path:
    """The app's folder for the user's things: Projects/ (and, later, data shared by all projects)."""
    if sys.platform == "win32":
        return Path.home() / APP_NAME
    return platformdirs.user_documents_path() / APP_NAME


def default_work_dir() -> Path:
    return app_folder()


def work_dir() -> Path:
    """The work folder: the settings' "work_dir", else the app's folder. Before 0.5.0 the setting was "projects_dir",
    the folder the projects were in: it is read as the work folder (its projects are then offered a move into
    Projects/: gui/api.py, old_projects)."""
    s = load_settings()
    chosen = s.get("work_dir") or s.get("projects_dir")
    return Path(chosen) if chosen else default_work_dir()


def projects_dir() -> Path:
    """The folder new projects go in, and whose projects are listed: Projects/ in the work folder."""
    return work_dir() / "Projects"


def remembered_projects() -> list[Path]:
    """Projects opened from outside the projects folder (that are still there)."""
    return [Path(p) for p in load_settings().get("projects", []) if Path(p).is_dir()]


def remember_project(folder: Path) -> None:
    """Remember a project outside the projects folder, so its stages are listed."""
    folder = Path(folder).resolve()
    s = load_settings()
    known = [str(Path(p)) for p in s.get("projects", [])]
    if str(folder) not in known:
        s["projects"] = known + [str(folder)]
        save_settings(s)


def forget_project(folder: Path) -> None:
    s = load_settings()
    folder = str(Path(folder).resolve())
    if folder in s.get("projects", []):
        s["projects"] = [p for p in s["projects"] if p != folder]
        save_settings(s)


def mark_opened(folder: Path, when: float | None = None) -> None:
    """Note that a project was opened now (the project list puts the last opened first)."""
    import time

    s = load_settings()
    s.setdefault("opened", {})[str(Path(folder).resolve())] = round(time.time() if when is None else when)
    save_settings(s)


def opened_at(folder: Path) -> float:
    """When the project was last opened (unix seconds), 0 when never."""
    return load_settings().get("opened", {}).get(str(Path(folder).resolve()), 0)


def moved_project(src: Path, dst: Path) -> None:
    """A project folder renamed: what the settings know of it follows."""
    s = load_settings()
    a, b = str(Path(src).resolve()), str(Path(dst).resolve())
    if a in s.get("projects", []):
        s["projects"] = [b if p == a else p for p in s["projects"]]
    if a in s.get("opened", {}):
        s["opened"][b] = s["opened"].pop(a)
    save_settings(s)


ONEDRIVE_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


def onedrive_root(path: Path) -> Path | None:
    """The OneDrive folder `path` is in (Windows), or None. A project there would have its downloads uploaded,
    files kept only online read slowly or not at all, and saves fail while OneDrive holds a file."""
    p = Path(path).resolve()
    for var in ONEDRIVE_VARS:
        root = os.environ.get(var)
        if root and p.is_relative_to(Path(root).resolve()):
            return Path(root)
    return None


def app_version() -> str:
    """The app's version ("0.3.0"), "" for a source tree that is not installed."""
    from importlib import metadata

    try:
        return metadata.version("acr-map-generator")
    except metadata.PackageNotFoundError:
        return ""
