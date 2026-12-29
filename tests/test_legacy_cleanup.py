import os
from pathlib import Path

import pytest

from agent_reach.runtime import legacy


def _old_pipx_venv(root: Path) -> Path:
    site = root / ("Lib/site-packages" if os.name == "nt" else "lib/python3.12/site-packages")
    (site / "agent_reach").mkdir(parents=True)
    return root


@pytest.mark.skipif(os.name == "nt", reason="pipx links its launcher on macOS/Linux")
def test_pipx_launcher_in_custom_bin_on_path_is_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PIPX_HOME", raising=False)
    monkeypatch.delenv("PIPX_BIN_DIR", raising=False)
    monkeypatch.setattr(legacy, "_pipx_reported_venvs", lambda: "")

    venv = _old_pipx_venv(tmp_path / ".local" / "share" / "pipx" / "venvs" / "agent-reach")
    (venv / "bin").mkdir()
    (venv / "bin" / "agent-reach").write_text("#!/bin/sh\n", encoding="utf-8")
    custom_bin = tmp_path / "custom-pipx-bin"
    custom_bin.mkdir()
    old_shim = custom_bin / "agent-reach"
    old_shim.symlink_to(venv / "bin" / "agent-reach")

    uv_dir = tmp_path / "uv-tools" / "agent-reach" / "bin"
    uv_dir.mkdir(parents=True)
    uv_target = uv_dir / "agent-reach"
    uv_target.write_text("#!/bin/sh\n", encoding="utf-8")
    uv_bin = tmp_path / "uv-bin"
    uv_bin.mkdir()
    uv_shim = uv_bin / "agent-reach"
    uv_shim.symlink_to(uv_target)

    monkeypatch.setenv("PATH", os.pathsep.join([str(custom_bin), str(uv_bin), ""]) + os.pathsep)

    out = legacy.remove()
    assert out["failed"] == [] and len(out["removed"]) == 1
    assert not venv.exists()
    assert not old_shim.is_symlink(), "old pipx symlink left dangling in custom PATH directory"
    assert uv_shim.is_symlink() and uv_shim.resolve() == uv_target


def test_regular_agent_reach_files_on_path_are_not_removed(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PIPX_HOME", raising=False)
    monkeypatch.delenv("PIPX_BIN_DIR", raising=False)
    monkeypatch.setattr(legacy, "_pipx_reported_venvs", lambda: "")

    venv = _old_pipx_venv(tmp_path / ".local" / "share" / "pipx" / "venvs" / "agent-reach")
    user_bin = tmp_path / "user-bin"
    user_bin.mkdir()
    launcher = user_bin / ("agent-reach.exe" if legacy._WIN else "agent-reach")
    launcher.write_text("user launcher", encoding="utf-8")
    monkeypatch.setenv("PATH", str(user_bin))

    out = legacy.remove()
    assert out["failed"] == [] and len(out["removed"]) == 1
    assert not venv.exists()
    assert launcher.read_text(encoding="utf-8") == "user launcher"
