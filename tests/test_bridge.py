import json
from pathlib import Path

from agent_reach.runtime import bridge
from agent_reach.runtime.bridge import launch_spec as real_launch_spec

# Keep real_launch_spec bound at import time: conftest's autouse fixture replaces bridge.launch_spec.


def _write_package(root: Path, version: str = "2.0.3") -> Path:
    daemon = root / "dist" / "src" / "daemon.js"
    daemon.parent.mkdir(parents=True)
    daemon.write_text("// daemon\n", encoding="utf-8")
    (root / "package.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    return daemon


def test_launch_spec_finds_package_beside_bin_cmd_shim(monkeypatch, tmp_path):
    daemon = _write_package(tmp_path / "node_modules" / "@jackwener" / "opencli")
    shim = tmp_path / "node_modules" / ".bin" / "opencli.cmd"
    shim.parent.mkdir()
    shim.write_text("@echo off\r\n", encoding="utf-8")
    node = tmp_path / "node.exe"
    node.touch()
    paths = {"opencli": str(shim), "node": str(node)}
    monkeypatch.setattr(bridge.tools, "resolve", lambda name: paths[name])

    assert real_launch_spec() == ([str(node), str(daemon)], "2.0.3")


def test_launch_spec_keeps_global_prefix_cmd_layout(monkeypatch, tmp_path):
    daemon = _write_package(tmp_path / "node_modules" / "@jackwener" / "opencli", "2.1.0")
    shim = tmp_path / "opencli.cmd"
    shim.write_text("@echo off\r\n", encoding="utf-8")
    node = tmp_path / "node.exe"
    node.touch()
    paths = {"opencli": str(shim), "node": str(node)}
    monkeypatch.setattr(bridge.tools, "resolve", lambda name: paths[name])

    assert real_launch_spec() == ([str(node), str(daemon)], "2.1.0")
