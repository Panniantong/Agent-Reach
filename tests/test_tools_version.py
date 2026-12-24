"""Unit tests for agent_reach.runtime.tools._command_version."""

import subprocess

import pytest

from agent_reach.runtime import tools


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr"),
    [
        (1, "", "requires Node.js 20.11.1\n"),
        (127, "error: missing runtime 2.3.4\n", ""),
        (2, "usage: tool 1.0.0\n", "invalid option --version\n"),
    ],
)
def test_command_version_returns_none_on_nonzero_exit(
    monkeypatch, returncode, stdout, stderr
):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )

    monkeypatch.setattr(tools.subprocess, "run", fake_run)
    assert tools._command_version("opencli") is None


@pytest.mark.parametrize(
    ("stdout", "stderr", "expected"),
    [
        ("opencli 1.8.7\n", "", "1.8.7"),
        ("", "opencli version 1.9.2\n", "1.9.2"),
        ("unknown version\n", "", None),
    ],
)
def test_command_version_parses_version_on_zero_exit(
    monkeypatch, stdout, stderr, expected
):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=stdout,
            stderr=stderr,
        )

    monkeypatch.setattr(tools.subprocess, "run", fake_run)
    assert tools._command_version("opencli") == expected
