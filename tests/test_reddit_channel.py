# -*- coding: utf-8 -*-
"""Dedicated tests for Reddit's read-only multi-backend health check."""

from unittest.mock import Mock

import pytest

from agent_reach.channels import reddit
from agent_reach.channels.reddit import RedditChannel
from agent_reach.runtime.result import PLATFORM_BLOCKED, ReachError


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


def test_search_keeps_title_and_link_when_bulk_details_are_blocked(monkeypatch):
    from agent_reach.backends.opencli import _opencli_error

    error = _opencli_error(
        'Reddit blocked /by_id post hydration with its "blocked by network security" page (HTTP 403).', ""
    )
    assert error.code == PLATFORM_BLOCKED
    search = Mock(side_effect=error)
    post_url = "https://www.reddit.com/r/python/comments/abc/title/"
    page = Mock(return_value={"posts": [{"title": "Python & data", "url": post_url}]})
    monkeypatch.setattr(reddit, "opencli_call", search)
    monkeypatch.setattr(reddit, "evaluate_page", page)

    items = RedditChannel()._opencli_search(query="Python & data", limit=2, timeout=5)

    search.assert_called_once()
    page.assert_called_once()
    assert page.call_args.args[0] == "https://www.reddit.com/search/?q=Python+%26+data&type=posts"
    assert [(item["title"], item["url"], item["text"]) for item in items] == [("Python & data", post_url, None)]
    assert items[0]["raw"]["content_scope"] == "search_result"


@pytest.mark.parametrize("message, card_result, expected_calls", [
    ("Reddit blocked /search/ (HTTP 403).", None, 0),
    ("Reddit blocked /by_id post hydration (HTTP 403).", {"posts": []}, 1),
])
def test_search_preserves_block_when_no_listing_can_be_returned(monkeypatch, message, card_result, expected_calls):
    error = ReachError(PLATFORM_BLOCKED, message)
    monkeypatch.setattr(reddit, "opencli_call", Mock(side_effect=error))
    page = Mock(return_value=card_result)
    monkeypatch.setattr(reddit, "evaluate_page", page)

    with pytest.raises(ReachError) as raised:
        RedditChannel()._opencli_search(query="Python", limit=2, timeout=5)

    assert raised.value is error
    assert page.call_count == expected_calls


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
