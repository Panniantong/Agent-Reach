# -*- coding: utf-8 -*-
"""Suite-wide containment for tests that exercise user-facing installers."""

import errno
import ipaddress
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from agent_reach.config import Config


@pytest.fixture(scope="session")
def bash_executable() -> str:
    """Return a real GNU Bash, avoiding Windows' WSL launcher stub."""
    candidates: list[Path] = []
    override = os.environ.get("AGENT_REACH_TEST_BASH")
    if override:
        candidates.append(Path(override))

    if os.name == "nt":
        for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
            program_files = os.environ.get(env_name)
            if program_files:
                git_root = Path(program_files) / "Git"
                candidates.extend(
                    (git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe")
                )

        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            git_root = Path(local_app_data) / "Programs" / "Git"
            candidates.extend(
                (git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe")
            )

        git = shutil.which("git")
        if git:
            git_parent = Path(git).resolve().parent
            if git_parent.name.lower() in {"bin", "cmd"}:
                git_root = git_parent.parent
                candidates.extend(
                    (git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe")
                )

    discovered = shutil.which("bash")
    if discovered:
        candidates.append(Path(discovered))

    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(os.fspath(candidate))
        if key in seen or not candidate.is_file():
            continue
        seen.add(key)
        try:
            result = subprocess.run(
                [os.fspath(candidate), "--version"],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and "GNU bash" in result.stdout:
            return os.fspath(candidate)

    pytest.fail("GNU Bash is required for shell-script tests")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Redirect every common home/config root before each test runs."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.delenv("OPENCLAW_HOME", raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    for key in ("GROQ_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    # never start the background release check from tests
    monkeypatch.setenv("AGENT_REACH_NO_UPDATE_CHECK", "1")
    # Fail closed for every HTTP library while preserving loopback test servers.
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo

    def is_loopback(address):
        host = address[0] if isinstance(address, tuple) and address else address
        try:
            return ipaddress.ip_address(str(host)).is_loopback
        except ValueError:
            return str(host).lower().rstrip(".") == "localhost"

    def loopback_only_connect(sock, address):
        if not is_loopback(address):
            raise OSError("Unit tests require an explicit mocked HTTP response")
        return original_connect(sock, address)

    def loopback_only_connect_ex(sock, address):
        if is_loopback(address):
            return original_connect_ex(sock, address)
        return errno.ECONNREFUSED

    def loopback_only_getaddrinfo(host, *args, **kwargs):
        if not is_loopback(host):
            raise OSError("Unit tests require an explicit mocked HTTP response")
        return original_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", loopback_only_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", loopback_only_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", loopback_only_getaddrinfo)

    from agent_reach.runtime import bridge, cdp
    monkeypatch.setattr(bridge, "status", lambda: {"ok": True, "daemonVersion": "1.8.7", "profiles": []})
    monkeypatch.setattr(bridge, "launch_spec", lambda: (["node", "daemon.js"], "1.8.7"))
    monkeypatch.setattr(bridge, "start", lambda: None)
    monkeypatch.setattr(cdp, "_json", lambda *a, **k: None)  # unit tests never inspect the real dedicated browser
    original_popen = subprocess.Popen
    def local_commands_only(argv, *args, **kwargs):
        # OpenCLI uses a machine-wide port even when HOME is temporary.
        if isinstance(argv, (list, tuple)) and argv:
            executable = Path(argv[0])
            if "pip" in argv and "install" in argv:
                pytest.fail("Unmocked pip install would download real dependencies during a unit test")
            if executable.name in {"opencli", "opencli.cmd"} and "--version" not in argv and home not in executable.resolve().parents:
                pytest.fail("Unmocked OpenCLI command would touch the user's Bridge daemon")
        return original_popen(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, "Popen", local_commands_only)

    config_dir = home / ".agent-reach"
    monkeypatch.setattr(Config, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(Config, "CONFIG_FILE", config_dir / "config.yaml")
    return home


@pytest.fixture(autouse=True)
def isolated_xueqiu_cookie_jar(monkeypatch):
    """Prevent the module-level Xueqiu session from leaking between tests."""
    from agent_reach.channels import xueqiu

    xueqiu._cookie_jar.clear()
    monkeypatch.setattr(xueqiu, "_cookies_initialized", False)
    yield
    xueqiu._cookie_jar.clear()
