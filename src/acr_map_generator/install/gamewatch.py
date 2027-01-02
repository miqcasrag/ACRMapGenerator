"""The game as Windows sees it: whether it runs, and whether it holds a file open. Nothing here reads or changes the
game's memory. On Linux (the game through Proton): the same by /proc, without reading the game."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

GAME_EXES = ("acr.exe", "acr-win64-shipping.exe")
if os.name == "nt":
    from ctypes import wintypes as w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    _INVALID = ctypes.c_void_p(-1).value

    class _Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", w.DWORD),
            ("cntUsage", w.DWORD),
            ("th32ProcessID", w.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", w.DWORD),
            ("cntThreads", w.DWORD),
            ("th32ParentProcessID", w.DWORD),
            ("pcPriClassBase", w.LONG),
            ("dwFlags", w.DWORD),
            ("szExeFile", w.WCHAR * 260),
        ]

    _k32.CreateToolhelp32Snapshot.restype = w.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    _k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(_Entry)]
    _k32.CloseHandle.argtypes = [w.HANDLE]
    _k32.CreateFileW.restype = w.HANDLE
    _k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    _nt.NtQueryInformationFile.argtypes = [w.HANDLE, w.LPVOID, w.LPVOID, w.ULONG, ctypes.c_int]


def _linux_pids() -> list[int]:
    """The game's processes on Linux, by their command line: the game run by Proton has its Windows path there."""
    found = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace").lower()
        except OSError:
            continue
        if "assetto corsa rally" in cmd or any(x in cmd for x in GAME_EXES):
            found.append(int(d.name))
    return found


def _linux_held(path: Path, mine: list[int]) -> bool:
    """Whether one of the game's processes has the file open: its entry among the file descriptors /proc has."""
    want = os.path.realpath(path)
    for pid in mine:
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                if os.path.realpath(f"/proc/{pid}/fd/{fd}") == want:
                    return True
            except OSError:
                continue
    return False


def pids() -> list[int]:
    """The game's processes."""
    if os.name != "nt":
        return _linux_pids()
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snap == _INVALID:
        return []
    found, e = [], _Entry(dwSize=ctypes.sizeof(_Entry))
    try:
        more = _k32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            if e.szExeFile.lower() in GAME_EXES:
                found.append(e.th32ProcessID)
            more = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return found


def held_by_game(path: Path) -> bool:
    """Whether the game has this file open. Only the file's attributes are asked for, shared with everyone, so it never
    gets in the way of the game opening it."""
    if os.name != "nt":
        return _linux_held(path, pids())
    h = _k32.CreateFileW(str(path), 0x80, 0x7, None, 3, 0, None)  # FILE_READ_ATTRIBUTES, share all, OPEN_EXISTING
    if h == _INVALID or h is None:
        return False
    try:
        buf, io = (ctypes.c_size_t * 130)(), (ctypes.c_size_t * 2)()
        # FileProcessIdsUsingFileInformation: a count, then the process ids
        if _nt.NtQueryInformationFile(h, io, buf, ctypes.sizeof(buf), 47) != 0:
            return False
        users = {buf[1 + i] for i in range(min(buf[0] & 0xFFFFFFFF, 129))}
    finally:
        _k32.CloseHandle(h)
    return bool(users & set(pids()))
