# -*- coding: utf-8 -*-
"""Dedicated tests for Reddit's read-only multi-backend health check."""

from unittest.mock import Mock

import pytest

from agent_reach.channels.reddit import RedditChannel


def test_can_handle_matches_reddit_hosts():
    channel = RedditChannel()
    for url in [
        "https://reddit.com/r/python",
        "https://www.reddit.com/r/python/comments/abc/title/",
        "https://old.reddit.com/r/python",
        "https://redd.it/abc123",
        "HTTPS://REDDIT.COM/r/Python",
    ]:
        assert channel.can_handle(url) is True, url


def test_can_handle_rejects_non_reddit():
    channel = RedditChannel()
    for url in ["https://example.com/r/python", "https://twitter.com/u", ""]:
        assert channel.can_handle(url) is False, url


def test_unconfigured_browser_is_prepared_without_assuming_login(monkeypatch):
    from agent_reach.runtime import browser, session_reuse
    launch = Mock()
    monkeypatch.setattr(browser, "ensure_running", launch)
    monkeypatch.setattr(browser, "connected_contexts", lambda: [])
    monkeypatch.setattr(browser, "bound_context", lambda: None)
    result = session_reuse.prepare("reddit")
    assert launch.call_count == 1 and result["copied_cookies"] == 0
    assert "required_action" not in result and not result.get("blocked")


def test_actual_login_error_is_reported_as_need_login(monkeypatch):
    from agent_reach.channels import reddit
    from agent_reach.runtime.dispatch import run_action
    from agent_reach.runtime.result import NEED_LOGIN, ReachError
    request = Mock(side_effect=ReachError(NEED_LOGIN, "Login wall on the selected browser path"))
    monkeypatch.setattr(reddit, "opencli_call", request)
    result = run_action(RedditChannel(), "search", {"query": "DeepSeek"}, only_backend="opencli")
    assert request.call_count == 1
    assert result["error"]["code"] == NEED_LOGIN


def test_bare_403_is_not_classified_as_login():
    from agent_reach.backends.opencli import _opencli_error
    assert _opencli_error("HTTP 403 Forbidden", "").code != "NEED_LOGIN"


def test_empty_reddit_search_succeeds_without_pausing_backend(monkeypatch):
    from agent_reach.channels import reddit
    from agent_reach.runtime import dispatch, state

    responses = iter([
        {"ok": True, "data": []},
        {"ok": True, "data": [{"title": "python tip", "url": "https://www.reddit.com/r/python/comments/1/t/"}]},
    ])
    calls = Mock(side_effect=lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(reddit, "opencli_call", calls)
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)

    first = dispatch.run_action(RedditChannel(), "search", {"query": "zqxvkwjplmtr83719", "limit": 5})
    assert first["ok"] is True
    assert first["items"] == []
    assert dispatch.backend_pause(RedditChannel(), "search", "opencli") is None
    assert not state.load().get("backend_health", {}).get("reddit", {}).get("search")

    second = dispatch.run_action(RedditChannel(), "search", {"query": "python", "limit": 5})
    assert second["ok"] is True
    assert len(second["items"]) == 1
    assert calls.call_count == 2


def test_reddit_non_search_actions_still_treat_empty_as_upstream_broken(monkeypatch):
    from agent_reach.channels import reddit
    from agent_reach.runtime import dispatch
    from agent_reach.runtime.result import UPSTREAM_BROKEN

    monkeypatch.setattr(reddit, "opencli_call", lambda *args, **kwargs: {"ok": True, "data": []})
    monkeypatch.setattr(dispatch, "_channel_added", lambda ch: True)
    monkeypatch.setattr(dispatch, "_pace_browser", lambda *args, **kwargs: None)

    for action, params in (
        ("read", {"target": "https://www.reddit.com/r/python/comments/abc/title/"}),
        ("subreddit", {"name": "python", "limit": 2}),
    ):
        result = dispatch.run_action(RedditChannel(), action, params, only_backend="opencli")
        assert result["ok"] is False
        assert result["error"]["code"] == UPSTREAM_BROKEN


@pytest.mark.parametrize("backend,expected", [(None, "reddit"), ("jina", "web"), ("opencli", "reddit")])
def test_read_url_defaults_to_public_web_and_preserves_explicit_browser(monkeypatch, capsys, backend, expected):
    import json

    from agent_reach.runtime import cli
    def run(ch, action, params, **kwargs):
        return {"ok": True, "channel": ch.name, "items": [], "error": None}
    monkeypatch.setattr(cli, "run_action", run)
    argv = ["read", "https://www.reddit.com/r/DeepSeek/comments/test/"]
    if backend:
        argv += ["--backend", backend]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["channel"] == expected
















def _opencli(installed=True, broken=False, ready=True, hint=""):
    return Mock(installed=installed, broken=broken, ready=ready, hint=hint)
