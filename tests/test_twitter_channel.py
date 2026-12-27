# -*- coding: utf-8 -*-
"""Tests for Twitter/X OpenCLI search and empty-result handling."""

from unittest.mock import Mock

import pytest

from agent_reach.channels import twitter
from agent_reach.channels.twitter import TwitterChannel
from agent_reach.runtime import dispatch, manage, state
from agent_reach.runtime.result import NEED_LOGIN, UPSTREAM_BROKEN, ReachError


def test_empty_twitter_search_succeeds_without_pausing_backend(monkeypatch):
    responses = iter([
        {"ok": True, "data": []},
        {"ok": True, "data": [{"text": "hello claude code", "url": "https://x.com/u/status/1"}]},
    ])
    calls = Mock(side_effect=lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(twitter, "opencli_call", calls)
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)

    first = dispatch.run_action(TwitterChannel(), "search", {"query": "zqxvkwjplmtr83719", "limit": 5})
    assert first["ok"] is True
    assert first["items"] == []
    assert first["error"] is None
    assert dispatch.backend_pause(TwitterChannel(), "search", "opencli") is None
    assert not state.load().get("backend_health", {}).get("twitter", {}).get("search")

    second = dispatch.run_action(TwitterChannel(), "search", {"query": "claude code", "limit": 5})
    assert second["ok"] is True
    assert len(second["items"]) == 1
    assert second["items"][0]["text"] == "hello claude code"
    assert calls.call_count == 2


def test_empty_twitter_search_still_fails_live_check(monkeypatch):
    monkeypatch.setattr(twitter, "opencli_call", lambda *args, **kwargs: {"ok": True, "data": []})
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)
    monkeypatch.setattr(manage, "_channels", lambda: [TwitterChannel()])

    result = manage.run_checks(names=["twitter"], search_only=True)
    assert result["ok"] is False
    assert result["results"][0]["passed"] is False
    assert result["results"][0]["verified"] is False
    assert result["results"][0]["error"]["code"] == "EMPTY"


def test_twitter_search_still_propagates_opencli_errors(monkeypatch):
    monkeypatch.setattr(
        twitter,
        "opencli_call",
        Mock(side_effect=ReachError(NEED_LOGIN, "Not logged in to x.com")),
    )
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)

    result = dispatch.run_action(TwitterChannel(), "search", {"query": "openai", "limit": 2})
    assert result["ok"] is False
    assert result["error"]["code"] == NEED_LOGIN


@pytest.mark.parametrize(
    "action,params",
    [
        ("profile", {"username": "OpenAI"}),
        ("tweets", {"username": "OpenAI", "limit": 2}),
        ("thread", {"target": "https://x.com/u/status/123"}),
    ],
)
def test_non_search_twitter_actions_still_treat_empty_as_upstream_broken(monkeypatch, action, params):
    monkeypatch.setattr(twitter, "opencli_call", lambda *args, **kwargs: {"ok": True, "data": []})
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)

    result = dispatch.run_action(TwitterChannel(), action, params)
    assert result["ok"] is False
    assert result["error"]["code"] == UPSTREAM_BROKEN
