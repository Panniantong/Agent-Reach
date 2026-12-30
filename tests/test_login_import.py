"""`login --import-existing` must not report an invalid imported credential as success."""

import json
from pathlib import Path

import pytest

from agent_reach.channels import bilibili
from agent_reach.runtime import cli, sessions, tools


@pytest.fixture
def credential(monkeypatch):
    root = sessions.session_dir("bili-cli") / ".bilibili-cli"
    root.mkdir()
    calls = []

    def fake_call(*args, **kwargs):
        calls.append(args[0])
        return 0

    monkeypatch.setattr(cli, "get_all_channels", lambda: [bilibili.BilibiliChannel()])
    monkeypatch.setattr(tools, "resolve", lambda name: "fake-bili")
    monkeypatch.setattr(cli.subprocess, "call", fake_call)
    monkeypatch.setattr(bilibili, "_reuse_subtitle_login", lambda timeout: None)
    monkeypatch.setattr(bilibili, "reuse_browser_session", lambda timeout: False)
    return root / "credential.json", calls


def _legacy_dir() -> Path:
    path = sessions.home_dir() / ".bilibili-cli"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.mark.parametrize("saved", [
    '{"sessdata":"","bili_jct":"","saved_at":123}',
    '{}',
    '{',
])
def test_import_existing_rejects_empty_legacy_credential(credential, capsys, saved):
    path, calls = credential
    legacy = _legacy_dir()
    (legacy / "credential.json").write_text(saved, encoding="utf-8")

    code = cli.main(["login", "bilibili", "--import-existing"])
    out = json.loads(capsys.readouterr().out)

    assert code == 1
    assert out["ok"] is False
    assert out["error"]["code"] == "UPSTREAM_BROKEN"
    assert "imported" not in json.dumps(out)
    assert len(calls) == 1  # fell through to the normal login command
    assert path.read_text(encoding="utf-8") == saved


def test_import_existing_without_credential_falls_back_to_login(credential, capsys):
    _, calls = credential
    legacy = _legacy_dir()
    (legacy / "settings.json").write_text('{"theme":"dark"}', encoding="utf-8")

    code = cli.main(["login", "bilibili", "--import-existing"])
    out = json.loads(capsys.readouterr().out)

    assert code == 1
    assert out["ok"] is False
    assert out["error"]["code"] == "UPSTREAM_BROKEN"
    assert len(calls) == 1


def test_import_existing_valid_credential_skips_interactive_login(credential, capsys):
    _, calls = credential
    legacy = _legacy_dir()
    (legacy / "credential.json").write_text(
        '{"sessdata":"legacy-cookie"}', encoding="utf-8",
    )

    assert cli.main(["login", "bilibili", "--import-existing"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["items"] == [{"imported": [str(legacy)]}]
    assert calls == []
    assert sessions.has_login_state("bili-cli") is True
    assert (legacy / "credential.json").read_text(encoding="utf-8") == '{"sessdata":"legacy-cookie"}'
    assert "legacy-cookie" not in json.dumps(out)


def test_import_existing_invalid_legacy_then_qr_succeeds(credential, monkeypatch, capsys):
    path, _ = credential
    legacy = _legacy_dir()
    (legacy / "credential.json").write_text('{"sessdata":""}', encoding="utf-8")

    def qr_login(*args, **kwargs):
        path.write_text('{"sessdata":"qr-cookie"}', encoding="utf-8")
        return 0

    monkeypatch.setattr(cli.subprocess, "call", qr_login)
    assert cli.main(["login", "bilibili", "--import-existing"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["items"] == [{"logged_in": True}]
    assert "qr-cookie" not in json.dumps(out)
