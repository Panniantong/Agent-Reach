import os
import sys
from pathlib import Path

import pytest

from agent_reach.runtime.run import run_cmd
from agent_reach.utils.paths import home_dir

_PRINT_CWD = "import os; print(os.getcwd())"


@pytest.mark.skipif(os.name != "nt", reason="Windows expanduser('~') ignores HOME")
def test_run_cmd_default_cwd_uses_home_not_userprofile(monkeypatch, tmp_path):
    home = tmp_path / "isolated-home"
    profile = tmp_path / "userprofile"
    home.mkdir()
    profile.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(profile))

    out = run_cmd([sys.executable, "-c", _PRINT_CWD], timeout=10)

    assert Path(out.strip()).resolve() == home.resolve()


def test_run_cmd_default_and_explicit_cwd(monkeypatch, tmp_path):
    home = tmp_path / "custom-home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))

    default_out = run_cmd([sys.executable, "-c", _PRINT_CWD], timeout=10)
    explicit_out = run_cmd([sys.executable, "-c", _PRINT_CWD], timeout=10, cwd=str(project))

    assert Path(default_out.strip()).resolve() == Path(home_dir()).resolve()
    assert Path(explicit_out.strip()).resolve() == project.resolve()
