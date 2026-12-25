"""Xiaohongshu search must preserve the site's ranking and filter selection."""

import pytest

from agent_reach.channels import xiaohongshu
from agent_reach.runtime import dispatch


@pytest.fixture
def commands(monkeypatch):
    calls = []

    def run(site, args, **kwargs):
        calls.append((site, args))
        return [{"title": "First", "likes": 1}, {"title": "Second", "likes": 99}]

    monkeypatch.setattr(xiaohongshu, "opencli_call", run)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args: None)
    return calls


def search(params, backend="opencli"):
    return dispatch.run_action(xiaohongshu.XiaoHongShuChannel(), "search",
                               {"query": "winter food", **params}, only_backend=backend)


def test_plain_search_keeps_original_command_and_site_order(commands):
    result = search({"limit": 1})
    assert commands == [("xiaohongshu", ["search", "winter food", "--limit", "1"])]
    assert [item["title"] for item in result["items"]] == ["First"]


def test_sort_requires_site_search(commands, monkeypatch):
    from agent_reach.runtime import public_web

    monkeypatch.setattr(dispatch, "_channel_added", lambda channel: False)
    monkeypatch.setattr(public_web, "attempt", lambda *a, **kw: pytest.fail("lost sort"))
    assert search({"sort": "latest"}, backend=None)["ok"]
    assert commands[0][1][-2:] == ["--sort", "latest"]
    assert search({"sort": "latest"}, backend="public-web")["error"]["code"] == "BAD_INPUT"
    assert len(commands) == 1


def test_filter_before_limiting_ranked_notes(commands):
    result = search({"sort": "most-liked", "publish-time": "week", "note-type": "video", "limit": 1})
    assert commands == [("xiaohongshu", [
        "search", "winter food", "--limit", "1", "--sort", "most-liked",
        "--note-type", "video", "--publish-time", "week",
    ])]
    assert [item["title"] for item in result["items"]] == ["First"]


@pytest.mark.parametrize("scope,location", [("following", "same-city"), ("unseen", "nearby")])
def test_account_and_location_filters(commands, scope, location):
    assert search({"scope": scope, "location": location})["ok"]
    assert commands[0][1][-4:] == ["--scope", scope, "--location", location]
