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
