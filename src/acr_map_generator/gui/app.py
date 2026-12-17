"""The GUI window: `acr-map-generator-gui [project | route file]` (a project: its folder or its .acrmg; another
folder: the route file in it). ACRMG_GUI_DEBUG=1 opens the web inspector."""

from __future__ import annotations

import os
import sys
from pathlib import Path

WEB = Path(__file__).parent / "web"
ICON = Path(__file__).parent / "icon.ico"  # from assets/icon/acrmg.svg (16-24 px: acrmg-small.svg)


def initial_file(arg: str) -> str | None:
    """The file to open at start: a project (its folder or its .acrmg) or a route file as given, or for another
    folder the route file in it."""
    from ..core.stage import is_project

    if not Path(arg).is_dir() or is_project(Path(arg)):
        return arg
    from ..session import route_file_in

    found = route_file_in(arg)
    if found is None:
        print(f"{arg}: no route file in it, or several (.kml, .kmz, .gpx, .geojson): open one in the app")
        return None
    return str(found)


def main() -> None:
    try:
        import webview
    except ImportError:
        sys.exit("the GUI needs pywebview: uv run --extra gui acr-map-generator-gui")
    from ..cli import migrate_old_work
    from .api import Api

    migrate_old_work()  # before anything reads the projects
    api = Api(initial_file(sys.argv[1]) if len(sys.argv) > 1 else None)
    window = webview.create_window(
        "ACR Map Generator", str(WEB / "index.html"), js_api=api, width=1400, height=900, min_size=(900, 600)
    )
    api._window = window
    window.events.closing += lambda: confirm_close(api)
    clear_web_cache(storage_dir())
    from . import tile_cache

    tile_cache.prune_in_background()  # the map's tile cache under its size
    wait_for_port(webview.settings["DEFAULT_HTTP_PORT"])
    webview.start(
        http_server=True,
        icon=str(ICON),
        debug=os.environ.get("ACRMG_GUI_DEBUG") == "1",
        private_mode=False,  # keeps per-viewer settings (panel width) between runs
        storage_path=str(storage_dir()),  # the app's own browser data: not shared with other WebView2 windows
    )


def wait_for_port(port: int, seconds: float = 3.0) -> bool:
    """Wait until nothing answers on the page's port: an app just closed may still be going. Windows lets the new one
    share the port, so some of its page would be asked of the old one and lost as that ends (the page then showed the
    keys of its texts). False when it is still taken after `seconds`: another window is open, and both work."""
    import socket
    import time

    end = time.monotonic() + seconds
    while True:
        with socket.socket() as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


def confirm_close(api) -> bool:
    """On closing: ask first while a build or an install runs (a build stops where it is; what it fetched so far
    stays, and the next Update goes on from there) or while the open project's edits are not saved. False keeps the
    window open."""
    job = getattr(api, "_job", None)
    running = bool(job and job.running)
    inst = getattr(api, "_install", None)
    installing = bool(inst and inst.running)
    session = getattr(api, "_session", None)
    edited = bool(session and session.edited)
    try:
        notes = api._unsaved_notes() if session else []
    except Exception:  # noqa: BLE001 - never stop the window closing over this
        notes = []
    try:
        terrain = api._unsaved_terrain() if session else []
    except Exception:  # noqa: BLE001 - never stop the window closing over this
        terrain = []
    if not running and not installing and not edited and not notes and not terrain:
        return True
    lines = []
    if installing:
        lines.append("An install is running. Closing now may leave it unfinished: install the stage again next time.")
    if running:
        lines.append(
            "A build is running. Closing stops it where it is: what it fetched so far is kept, and the next Update"
            " goes on from there."
        )
    if edited:
        lines.append(f"Edits not saved to the project: {', '.join(session.edited)}.")
    if notes:
        lines.append(
            f"Pacenotes not saved: {', '.join(notes)}. They are kept in a temporary file and show again next time;"
            " Save keeps them; Build puts the saved ones in the Stage IR."
        )
    if terrain:
        lines.append(
            f"Terrain changes not saved: {', '.join(terrain)}. They are kept in a temporary file and show again next"
            " time; Save keeps them."
        )
    lines.append("Close anyway?")
    return ask("ACR Map Generator", "\n\n".join(lines))


def ask(title: str, text: str) -> bool:
    """OK / Cancel, as a native message box: Windows' own, or Qt's where the window is Qt (Linux); elsewhere always
    OK. Qt runs the closing handler on its GUI thread, so the box is shown here directly: pywebview's own
    create_confirmation_dialog waits for that same thread and would never return."""
    if sys.platform == "win32":
        import ctypes

        MB_OKCANCEL, MB_ICONWARNING, MB_TOPMOST, IDOK = 0x1, 0x30, 0x40000, 1
        return ctypes.windll.user32.MessageBoxW(None, text, title, MB_OKCANCEL | MB_ICONWARNING | MB_TOPMOST) == IDOK
    try:
        from qtpy.QtWidgets import QApplication, QMessageBox
    except ImportError:
        return True
    if QApplication.instance() is None:
        return True
    buttons = QMessageBox.StandardButton
    return QMessageBox.warning(None, title, text, buttons.Ok | buttons.Cancel, buttons.Ok) == buttons.Ok


def storage_dir() -> Path:
    """The window's browser data folder: webview/ in the app cache (core/paths.py; ACRMG_GUI_STORAGE overrides). The
    one of 0.2.0 (webview/ in the app data folder) moves there, with the viewer's settings in it."""
    if os.environ.get("ACRMG_GUI_STORAGE"):
        return Path(os.environ["ACRMG_GUI_STORAGE"])
    from ..core.paths import app_data_dir, cache_dir

    path, old = cache_dir() / "webview", app_data_dir() / "webview"
    if old.is_dir() and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            old.rename(path)
        except OSError:  # in use, or on another drive: keep using it
            return old
    path.mkdir(parents=True, exist_ok=True)
    return path


def clear_web_cache(storage: Path) -> None:
    """Drop the window's cached page files (HTML, scripts, styles) so a changed app never mixes old and new ones;
    the per-viewer settings (Local Storage) stay. A cache folder another window still uses (its files open) is left
    whole: deleting part of it corrupts it, and the page then fails to load its own scripts (ERR_CACHE_READ_FAILURE).
    Each folder is first moved aside in one step, then deleted."""
    import os
    import shutil

    for base in (storage / "EBWebView" / "Default", *qt_web_cache()):
        for old in base.glob("*.old-*"):  # left over from a run that could not delete them
            shutil.rmtree(old, ignore_errors=True)
        for name in ("Cache", "Code Cache", "GPUCache"):
            d = base / name
            if not d.exists():
                continue
            aside = base / f"{name}.old-{os.getpid()}"
            try:
                d.rename(aside)  # fails (nothing changed) while another window has files in it open
            except OSError:
                print(f"web cache {name!r} in use by another window: kept")
                continue
            shutil.rmtree(aside, ignore_errors=True)


def qt_web_cache() -> list[Path]:
    """Off Windows (fork extension: Linux): Qt WebEngine keeps the HTTP cache of pywebview's profile apart from the
    storage folder, in the cache location named after the program: <XDG cache>/<program>/QtWebEngine/pywebview. Left
    there, an updated app showed the scripts of the version before."""
    if sys.platform == "win32":
        return []
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return [cache / Path(sys.argv[0]).name / "QtWebEngine" / "pywebview"]


if __name__ == "__main__":
    main()
