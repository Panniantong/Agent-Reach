import json

import pytest

from agent_reach.channels.xiaohongshu import XiaoHongShuChannel
from agent_reach.runtime import cli, dispatch, opencli_entry
from agent_reach.runtime.result import BAD_INPUT, RATE_LIMITED, ReachError


@pytest.fixture
def adapter(monkeypatch):
    metadata = {
        "site": "xiaohongshu", "name": "search", "access": "read", "browser": True,
        "command_options": [{"name": name} for name in ("sort", "publish-time", "new-filter", "window")],
    }

    def run(argv, *, timeout):
        assert argv == ["opencli", "xiaohongshu", "search", "--help", "-f", "json"]
        return json.dumps(metadata)

    monkeypatch.setattr(opencli_entry, "run_cmd", run)
    return metadata


def test_cli_discovers_and_forwards_new_flags(adapter, monkeypatch, capsys):
    expected = ("search", "冬季食养", "--publish-time", "week", "--sort=most-liked", "--new-filter", "foo")

    def call(site, args, *, timeout, login_hint):
        assert site == "xiaohongshu"
        assert args == expected
        assert 0 < timeout <= 42
        assert login_hint
        return {"ok": True, "data": [{"title": "食养笔记", "likes": "123"}]}

    monkeypatch.setattr(opencli_entry, "opencli_call", call)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args: None)
    assert cli.main(["opencli", "--timeout", "42", "xiaohongshu", *expected]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["backend"] == "opencli"
    assert out["items"][0]["title"] == "食养笔记"
    assert out["items"][0]["raw"]["likes"] == "123"


def test_cli_exposes_command_metadata(adapter, capsys):
    assert cli.main(["opencli", "xiaohongshu", "search", "--help"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == adapter


@pytest.mark.parametrize("changes", [{"access": "write"}, {"access": None}, {"browser": False}, {"site": "other"}])
def test_rejects_non_read_adapters_before_dispatch(adapter, monkeypatch, changes):
    adapter.update(changes)
    monkeypatch.setattr(opencli_entry, "run_action", lambda *a, **kw: pytest.fail("dispatched forbidden action"))
    with pytest.raises(ReachError) as exc:
        opencli_entry.invoke(XiaoHongShuChannel(), "search", ["食养"])
    assert exc.value.code == BAD_INPUT


@pytest.mark.parametrize("option", ["--window=foreground", "--format", "-fjson", "--execute", "--", "--unknown"])
def test_rejects_unapproved_options_before_dispatch(adapter, monkeypatch, option):
    monkeypatch.setattr(opencli_entry, "run_action", lambda *a, **kw: pytest.fail("dispatched forbidden option"))
    with pytest.raises(ReachError) as exc:
        opencli_entry.invoke(XiaoHongShuChannel(), "search", ["食养", option])
    assert exc.value.code == BAD_INPUT


def test_lists_read_commands_across_pages(monkeypatch):
    def run(argv, *, timeout):
        assert argv[:6] == ["opencli", "list", "--site", "xiaohongshu", "--limit", "100"]
        page = {
            "0": {"commands": [
                {"command": "xiaohongshu search", "access": "read"},
                {"command": "xiaohongshu comment", "access": "write"},
                {"command": "othersite read", "access": "read"},
            ], "nextOffset": 3},
            "3": {"commands": [{"command": "xiaohongshu note", "access": "read"}], "nextOffset": None},
        }[argv[7]]
        return json.dumps({"ok": True, "data": page})

    monkeypatch.setattr(opencli_entry, "run_cmd", run)
    assert opencli_entry.discover(XiaoHongShuChannel())["commands"] == ["xiaohongshu search", "xiaohongshu note"]


def test_rate_limit_prevents_opencli_execution(adapter, monkeypatch):
    monkeypatch.setattr(dispatch, "cooldown", lambda site: {"message": "wait", "retry_after_seconds": 15})
    monkeypatch.setattr(opencli_entry, "opencli_call", lambda *a, **kw: pytest.fail("ignored cooldown"))
    out = opencli_entry.invoke(XiaoHongShuChannel(), "search", ["食养"])
    assert out["error"]["code"] == RATE_LIMITED
