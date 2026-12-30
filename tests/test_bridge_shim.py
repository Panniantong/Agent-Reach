"""Resolve OpenCLI without running an external package manager."""

import json
import os

import pytest

from agent_reach.runtime import run, tools
from agent_reach.runtime.bridge import launch_spec
from agent_reach.runtime.result import ReachError


@pytest.mark.skipif(os.name == "nt", reason="POSIX npm global layout")
@pytest.mark.parametrize("case", ["direct", "shim", "notice", "version", "link", "package"])
def test_npm_opencli_resolution(tmp_path, monkeypatch, case):
    root = tmp_path / "lib/node_modules/@jackwener/opencli"
    entry = root / "dist/src/main.js"
    entry.parent.mkdir(parents=True)
    entry.touch()
    daemon = entry.with_name("daemon.js")
    daemon.touch()
    name = "other" if case == "package" else "@jackwener/opencli"
    pkg = {"name": name, "version": "2.1.0", "bin": {"opencli": "dist/src/main.js"}}
    (root / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    node = tmp_path / "bin/node"
    node.parent.mkdir()
    node.touch()
    node.with_name("opencli").symlink_to(daemon if case == "link" else entry)
    commands = node.parent if case == "direct" else tmp_path / "shims"
    monkeypatch.setattr(tools, "resolve", lambda cmd: str(commands / cmd))

    def command(argv, **kwargs):
        assert case != "direct"
        if argv == [str(commands / "node"), "-p", "process.execPath"]:
            return str(node)
        assert argv == [str(commands / "opencli"), "--version"]
        return {"version": "2.0.3", "notice": "shim notice\n2.1.0\n"}.get(case, "2.1.0")

    monkeypatch.setattr(run, "run_cmd", command)
    if case in {"direct", "shim", "notice"}:
        assert launch_spec() == ([str(node), str(daemon)], "2.1.0")
    else:
        with pytest.raises(ReachError, match="Unsupported OpenCLI package layout"):
            launch_spec()
