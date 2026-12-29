"""Windows Bash selection for Xiaoyuzhou, without running a shell or uploading audio."""

import os
from pathlib import Path

import pytest

from agent_reach.channels import xiaoyuzhou
from agent_reach.runtime import tools
from agent_reach.runtime.result import NEED_SETUP, ReachError


@pytest.fixture
def windows_bash(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "_WIN", True)
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    aliases = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WindowsApps"
    system = tmp_path / "Windows" / "System32"
    git = tmp_path / "Git for Windows" / "bin"
    for directory in (aliases, system, git):
        directory.mkdir(parents=True)
        (directory / "bash.exe").touch()
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(tools, "ffmpeg_path", lambda: str(tmp_path / "ffmpeg.exe"))
    return aliases, system, git


def test_transcribe_skips_windows_launchers(monkeypatch, windows_bash):
    aliases, system, git = windows_bash
    path = os.pathsep.join(map(str, (aliases, system, git)))
    monkeypatch.setenv("PATH", path)

    def fake_run(argv, **kwargs):
        assert Path(argv[0]) == git / "bash.exe"
        Path(argv[-1]).write_text("transcript", encoding="utf-8")

    monkeypatch.setattr(xiaoyuzhou, "run_cmd", fake_run)
    items = xiaoyuzhou.XiaoyuzhouChannel()._script_transcribe(
        target="https://www.xiaoyuzhoufm.com/episode/1", timeout=10
    )
    assert items[0]["text"] == "transcript"
    assert os.environ["PATH"] == path


def test_windows_launchers_alone_need_setup(monkeypatch, windows_bash):
    aliases, system, _ = windows_bash
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, (aliases, system))))
    monkeypatch.setattr(xiaoyuzhou, "run_cmd", lambda *a, **kw: pytest.fail("launched WSL"))
    with pytest.raises(ReachError) as exc:
        xiaoyuzhou.XiaoyuzhouChannel()._script_transcribe(
            target="https://www.xiaoyuzhoufm.com/episode/1", timeout=10
        )
    assert exc.value.code == NEED_SETUP
    assert "Git Bash" in exc.value.hint


def test_windows_preserves_native_bash_order(monkeypatch, windows_bash, tmp_path):
    aliases, _, git = windows_bash
    first = tmp_path / "other"
    first.mkdir()
    (first / "bash.exe").touch()
    monkeypatch.setenv("PATH", os.pathsep.join([f'"{first}"', str(aliases), str(git)]))
    assert tools.bash_path() == str(first / "bash.exe")


def test_non_windows_uses_normal_resolution(monkeypatch):
    monkeypatch.setattr(tools, "_WIN", False)
    monkeypatch.setattr(tools, "resolve", lambda name: f"/bin/{name}")
    assert tools.bash_path() == "/bin/bash"
