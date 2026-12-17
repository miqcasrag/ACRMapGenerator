"""The builder on Linux: tool names without .exe, hard-link volume by device, install hints, the game process from /proc,
the Steam library places, and the menu logos drawn in Python (builder/scripts/location_logos.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from acr_map_generator.install import folders, needs

linux_only = pytest.mark.skipif(sys.platform == "win32", reason="the Linux side of the builder")
LOGOS = Path(__file__).resolve().parents[1] / "builder" / "scripts" / "location_logos.py"


@linux_only
def test_tool_names_have_no_exe_suffix():
    assert needs.EXE == ""


@linux_only
def test_same_drive_compares_file_systems(tmp_path):
    assert folders.same_drive(tmp_path, tmp_path / "not" / "made" / "yet")
    if Path("/proc").stat().st_dev != tmp_path.stat().st_dev:
        assert not folders.same_drive(tmp_path, Path("/proc"))


@linux_only
def test_install_hints_are_not_winget():
    assert "winget" not in needs.install_command("pwsh")
    assert "winget" not in needs.install_command("dotnet")


@linux_only
def test_game_running_reads_proc():
    assert needs.game_running() is False  # no Assetto Corsa Rally in the test run
    with open("/proc/self/comm", encoding="utf-8") as f:
        assert f.read().strip().lower() in needs._linux_process_names()


def _spec(path: Path, row: str, name: str, **loc) -> Path:
    path.write_text(json.dumps({"Id": row, "Location": {"Row": row, "Name": name, **loc}}), encoding="utf-8")
    return path


def test_plates_drawn_for_generated_logos_only(tmp_path):
    a = _spec(tmp_path / "a.json", "AmgA", "Corsica", GenLogo=True, LogoColors="#1F3A93,#FFFFFF,#E4002B")
    b = _spec(tmp_path / "b.json", "AmgB", "Own", LogoPng="x.png")
    out = tmp_path / "out"
    subprocess.run([sys.executable, str(LOGOS), "plates", "--specs", f"{a};{b}", "--out", str(out)], check=True)
    assert [p.name for p in out.iterdir()] == ["AmgA.png"]
    im = Image.open(out / "AmgA.png")
    assert im.size == (485, 218) and im.mode == "RGBA"
    assert im.getpixel((0, 0))[3] == 0  # transparent around the plate
    assert im.getpixel((30, 75))[:3] == (0x1F, 0x3A, 0x93)  # the plate colour, left of the text


def test_own_logo_background_cleared_and_fitted(tmp_path):
    src = Image.new("RGB", (400, 300), "white")
    for x in range(100, 300):
        for y in range(100, 200):
            src.putpixel((x, y), (200, 30, 30))
    src.save(tmp_path / "logo.jpg", quality=95)
    out = tmp_path / "fit.png"
    subprocess.run(
        [sys.executable, str(LOGOS), "fit", "--in", str(tmp_path / "logo.jpg"), "--out", str(out)], check=True
    )
    im = Image.open(out)
    assert im.size == (485, 218)
    assert im.getpixel((5, 5))[3] == 0  # the white canvas became transparent
    r, g, b, a = im.getpixel((242, 109))
    assert a == 255 and r > 150 and g < 80  # the logo, scaled to fill the height


@linux_only
def test_qt_web_cache_cleared(tmp_path, monkeypatch):
    """The page files Qt WebEngine cached outside the storage folder go at start, so an update shows its own scripts."""
    from acr_map_generator.gui import app

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(sys, "argv", ["/x/bin/acr-map-generator-gui"])
    qt = tmp_path / "cache" / "acr-map-generator-gui" / "QtWebEngine" / "pywebview"
    assert app.qt_web_cache() == [qt]
    (qt / "Cache" / "Cache_Data").mkdir(parents=True)
    (qt / "Cache" / "Cache_Data" / "rally.js").write_text("old", encoding="utf-8")
    (qt / "Local Storage").mkdir()
    app.clear_web_cache(tmp_path / "storage")
    assert not (qt / "Cache").exists()
    assert (qt / "Local Storage").exists()
