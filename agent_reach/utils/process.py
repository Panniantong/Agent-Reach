"""Subprocess helpers for consistent cross-platform text handling."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from collections.abc import Mapping
from typing import Any

UTF8_ENV = {
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
}


def utf8_subprocess_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return an environment that forces Python child processes into UTF-8 mode."""
    env = dict(base or os.environ)
    env.update(UTF8_ENV)
    return env


def windows_hidden_kwargs() -> dict[str, Any]:
    """Return Windows creation flags that keep child consoles from appearing.

    Use ``CREATE_NO_WINDOW`` without ``DETACHED_PROCESS``: a detached child has
    no console to inherit, so a venv launcher that re-execs the real interpreter
    can cause Windows to allocate a brand-new visible console window.
    """
    if sys.platform == "win32":
        create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        create_new_process_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        return {"creationflags": create_no_window | create_new_process_group}
    return {}


def windows_process_cmdlines() -> list[tuple[int, str]]:
    """Return ``(pid, command_line)`` for accessible Windows processes.

    Uses ``NtQueryInformationProcess`` directly rather than ``wmic`` (removed on
    newer Windows 11 builds) or PowerShell (slow and spawns a child process).
    """
    if sys.platform != "win32":
        return []
    from ctypes import wintypes

    th32cs_snapprocess = 0x00000002
    process_query_limited_information = 0x1000
    process_command_line_information = 60
    invalid_handle_value = ctypes.c_void_p(-1).value

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    class _UnicodeString(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.USHORT),
            ("MaximumLength", wintypes.USHORT),
            ("Buffer", wintypes.LPWSTR),
        ]

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    except OSError:
        return []

    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]
    ntdll.NtQueryInformationProcess.restype = wintypes.LONG

    snap = kernel32.CreateToolhelp32Snapshot(th32cs_snapprocess, 0)
    if not snap or snap == invalid_handle_value:
        return []

    self_pid = os.getpid()
    results: list[tuple[int, str]] = []
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        if not kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return []
        while True:
            pid = int(entry.th32ProcessID)
            if pid and pid != self_pid:
                handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
                if handle:
                    try:
                        needed = wintypes.ULONG(0)
                        ntdll.NtQueryInformationProcess(
                            handle, process_command_line_information, None, 0, ctypes.byref(needed)
                        )
                        if needed.value > 0:
                            buf = ctypes.create_string_buffer(needed.value)
                            status = ntdll.NtQueryInformationProcess(
                                handle,
                                process_command_line_information,
                                buf,
                                needed.value,
                                ctypes.byref(needed),
                            )
                            if status == 0:
                                us = _UnicodeString.from_buffer(buf)
                                if us.Buffer and us.Length:
                                    results.append((pid, ctypes.wstring_at(us.Buffer, us.Length // 2)))
                    finally:
                        kernel32.CloseHandle(handle)
            if not kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snap)
    return results
