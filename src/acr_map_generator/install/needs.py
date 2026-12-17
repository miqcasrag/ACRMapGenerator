"""What the builder needs (Install's checklist): the game, PowerShell 7, .NET SDK 10, the work folder, retoc,
acr-mappings, the usmap of the game's build, the host level, the game closed."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from ..core.files import run_text
from . import folders

GAME_EXES = ("acr.exe", "acr-win64-shipping.exe")  # Assetto Corsa Rally running: the install is refused
LEGACY_MARK = Path(
    "acr/legacy-vanilla/acr/Content/Environments/WalesS4HafrenSouth/DataAssets/DA_WalesS4HafrenSouthBakedData.uasset"
)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return run_text(args, timeout=20, check=False, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None


def game_running() -> bool:
    r = _run(["tasklist", "/FO", "CSV", "/NH"])
    if r is None:
        return False
    names = {line.split('","')[0].strip('"').lower() for line in r.stdout.splitlines() if line}
    return any(n in names for n in GAME_EXES)


def usmap(game: Path | None, work: Path) -> tuple[Path | None, bool]:
    """The usmap of the installed game build in the work folder, and whether acr-mappings validated it. One that failed
    the validation is as none; one never validated (made by hand) is taken."""
    tool = work / "bin" / "bin" / "acr-mappings.exe"
    if game is None or not tool.is_file():
        return None, False
    r = _run([str(tool), "path", "--unvalidated", "--game", str(game), "--cache-dir", str(work / "mappings")])
    if r is None or r.returncode != 0 or not r.stdout.strip():
        return None, False
    found = Path(r.stdout.strip().splitlines()[-1].strip())
    try:
        result = json.loads(found.with_suffix(".json").read_text(encoding="utf-8")).get("validated")
    except (OSError, ValueError):
        result = None
    validated = bool(result and result.get("ok"))
    if result and not validated:
        return None, False
    return (found if found.is_file() else None), validated


def dotnet_sdk() -> str | None:
    """The newest .NET SDK 10 or later, None when there is none."""
    exe = shutil.which("dotnet")
    r = _run([exe, "--list-sdks"]) if exe else None
    if r is None:
        return None
    versions = [ln.split()[0] for ln in r.stdout.splitlines() if ln.strip()]
    ok = [v for v in versions if v.split(".")[0].isdigit() and int(v.split(".")[0]) >= 10]
    return ok[-1] if ok else None


def requirements() -> list[dict]:
    """What the builder needs, each {key, ok, title, detail, fix?, command?}: `fix` names a job the app can run
    (fix_job), `command` is what to run by hand."""
    game, work = folders.game_dir(), folders.work_dir()
    out = []

    def add(key: str, ok: bool, title: str, detail: str = "", **more) -> None:
        out.append({"key": key, "ok": bool(ok), "title": title, "detail": detail, **more})

    def add_closed() -> None:
        running = game_running()  # asked once: tasklist takes 0.25 s
        add("closed", not running, "The game closed", "Assetto Corsa Rally is running" if running else "")

    add(
        "game",
        game is not None,
        "Assetto Corsa Rally",
        str(game) if game else "not found: choose its folder in Settings",
        settings=True,
    )
    pwsh = shutil.which("pwsh")
    add(
        "pwsh",
        pwsh is not None,
        "PowerShell 7",
        pwsh or "not found",
        command="winget install --id Microsoft.PowerShell --source winget",
    )
    sdk = dotnet_sdk()
    add(
        "dotnet",
        sdk is not None,
        ".NET SDK 10",
        sdk or "not found",
        command="winget install --id Microsoft.DotNet.SDK.10 --source winget",
    )
    problem = folders.work_problem(work, game)
    add(
        "work",
        game is not None and problem is None,
        "Builder work folder on the game's drive",
        problem or str(work),
        settings=True,
    )
    if work is None or folders.in_app_folder(work):  # the rest is in the work folder
        add_closed()
        return out
    bin_dir = work / "bin"
    add(
        "retoc",
        (bin_dir / "bin" / "retoc.exe").is_file(),
        "retoc",
        str(bin_dir / "bin" / "retoc.exe"),
        command=f'cargo install --git https://github.com/trumank/retoc retoc_cli --root "{bin_dir}"',
    )
    add(
        "mappings_tool",
        (bin_dir / "bin" / "acr-mappings.exe").is_file(),
        "acr-mappings",
        str(bin_dir / "bin" / "acr-mappings.exe"),
        command=f'cargo install --path "{folders.BUILDER / "tools" / "acr-mappings"}" --root "{bin_dir}" --locked',
    )
    found, validated = usmap(game, work)
    add(
        "usmap",
        found is not None,
        "Mappings (usmap) of the game's build",
        (f"{found}{'' if validated else ' (not validated)'}" if found else "none for this game build")
        + "; reading them starts the game and closes it",
        fix="mappings",
    )
    add(
        "legacy",
        (work / LEGACY_MARK).is_file(),
        "Host level extracted from the game",
        str(work / "acr" / "legacy-vanilla"),
        fix="extract",
    )
    from .status import state_problem  # here: status reads the stage files, needs is read at start

    problem = state_problem(work) if work else None
    if problem:  # only when it cannot be read: the install script would stop on it
        add("state", False, "The install record", problem)
    add_closed()
    return out


def ready(reqs: list[dict]) -> str | None:
    """None when everything needed to build and install is there, else what is missing (the first one)."""
    missing = [r for r in reqs if not r["ok"]]
    return f"{missing[0]['title']}: {missing[0]['detail']}" if missing else None
