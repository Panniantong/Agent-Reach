# -*- coding: utf-8 -*-
"""Regression tests for Twitter/X and LinkedIn browser stability fixes."""

import json
from unittest.mock import Mock

import pytest

from agent_reach.backends import opencli
from agent_reach.channels import _opencli_site, linkedin, twitter
from agent_reach.runtime import bridge, browser, browser_watcher, cdp, dispatch, state
from agent_reach.runtime.result import (
    NEED_LOGIN,
    NOT_FOUND,
    RATE_LIMITED,
    UPSTREAM_BROKEN,
    ReachError,
)
from agent_reach.runtime.run import CommandFailed


def test_observe_activity_headless_skips_cdp_runtime_evaluate(monkeypatch):
    monkeypatch.setattr(
        cdp,
        "_json",
        lambda _: [{"type": "page", "id": "p1", "url": "https://x.com/home"}],
    )
    cdp_call = Mock(side_effect=AssertionError("should not evaluate JS in headless mode"))
    monkeypatch.setattr(cdp, "call", cdp_call)

    browser.observe_activity(poll_input=False)

    cdp_call.assert_not_called()
    assert browser._load_state()["visited_origins"] == ["https://x.com"]


def test_watcher_headless_uses_poll_input_false_and_throttles_saves(monkeypatch):
    proc = Mock(pid=123)
    proc.poll.return_value = None
    ticks = {"count": 0}

    def is_running():
        ticks["count"] += 1
        return ticks["count"] <= 3

    observe_calls = []
    save_calls = []
    monkeypatch.setattr(bridge, "start", lambda: proc)
    monkeypatch.setattr(bridge, "close", lambda *a, **k: None)
    monkeypatch.setattr(browser, "is_running", is_running)
    monkeypatch.setattr(
        browser,
        "observe_activity",
        lambda *, poll_input=True: observe_calls.append(poll_input),
    )
    monkeypatch.setattr(browser, "save_session", lambda: save_calls.append(1))
    monkeypatch.setattr(browser_watcher, "HEADLESS_SAVE_INTERVAL", 30.0)

    reason = browser_watcher.watch(poll=0.01, headless=True)

    assert reason == "browser closed"
    assert observe_calls and all(v is False for v in observe_calls)
    assert len(save_calls) == 1  # saved once on first tick, throttled on subsequent ticks


def test_per_channel_search_intervals_and_override(monkeypatch):
    assert dispatch._search_interval("twitter") == 20.0
    assert dispatch._search_interval("linkedin") == 15.0
    assert dispatch._search_interval("xiaohongshu") == 10.0

    monkeypatch.setattr(dispatch, "BROWSER_SEARCH_INTERVAL", 0.5)
    assert dispatch._search_interval("twitter") == 0.5
    assert dispatch._search_interval("linkedin") == 0.5


def test_twitter_rate_limit_cooldown_is_30_minutes(monkeypatch):
    state.mutate(
        lambda saved: saved.setdefault("cooldowns", {}).__setitem__(
            "twitter",
            {"code": RATE_LIMITED, "message": "HTTP 429", "at": state.now()},
        )
    )
    # 1900 seconds ago: expired for twitter (1800s), still active for default (3600s)
    monkeypatch.setattr(state, "age_seconds", lambda _: 1900.0)
    assert dispatch.cooldown("twitter") is None

    state.mutate(
        lambda saved: saved.setdefault("cooldowns", {}).__setitem__(
            "github",
            {"code": RATE_LIMITED, "message": "HTTP 429", "at": state.now()},
        )
    )
    active = dispatch.cooldown("github")
    assert active is not None and active["code"] == RATE_LIMITED


def test_opencli_call_retries_once_on_transient_detach(monkeypatch):
    from agent_reach.runtime import browser_binding, run

    calls = []
    monkeypatch.setattr(browser_binding, "environment", lambda site: {"OPENCLI_PROFILE": "p"})
    monkeypatch.setattr(browser, "save_session", lambda: None)
    monkeypatch.setattr(opencli.time, "sleep", lambda _: None)

    def fake_run(argv, timeout, env):
        calls.append(argv)
        if len(calls) == 1:
            raise CommandFailed(
                UPSTREAM_BROKEN,
                "opencli failed",
                stdout="ok: false\nerror:\n  code: BROWSER_ERROR\n  message: Detached while handling command.\n",
            )
        return json.dumps({"ok": True, "data": [{"id": "1", "text": "hello"}]})

    monkeypatch.setattr(run, "run_cmd", fake_run)
    res = opencli.opencli_call("twitter", ["search", "ai", "--limit", "2"], timeout=30)
    assert len(calls) == 2
    assert res["data"][0]["id"] == "1"


@pytest.mark.parametrize(
    "stdout,expected_code",
    [
        ("ok: false\nerror:\n  code: RATE_LIMITED\n  message: HTTP 429: rate-limited\n", RATE_LIMITED),
        ("ok: false\nerror:\n  code: BROWSER_ERROR\n  message: Debugger cancelled by the user.\n", UPSTREAM_BROKEN),
        ("ok: false\nerror:\n  code: AUTH_REQUIRED\n  message: Not logged in\n", NEED_LOGIN),
    ],
)
def test_opencli_call_does_not_retry_non_transient_errors(monkeypatch, stdout, expected_code):
    from agent_reach.runtime import browser_binding, run

    calls = []
    monkeypatch.setattr(browser_binding, "environment", lambda site: {"OPENCLI_PROFILE": "p"})
    monkeypatch.setattr(opencli.time, "sleep", lambda _: None)

    def fake_run(argv, timeout, env):
        calls.append(argv)
        raise CommandFailed(UPSTREAM_BROKEN, "opencli failed", stdout=stdout)

    monkeypatch.setattr(run, "run_cmd", fake_run)
    with pytest.raises(ReachError) as exc:
        opencli.opencli_call("twitter", ["search", "ai"], timeout=30)
    assert exc.value.code == expected_code
    assert len(calls) == 1


def test_linkedin_empty_jobs_returns_not_found_without_pausing_backend(monkeypatch):
    monkeypatch.setattr(_opencli_site, "opencli_call", lambda *a, **k: {"ok": True, "data": []})
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(
        cdp,
        "call",
        lambda method, *a, **k: {"cookies": [{"name": "li_at", "domain": ".linkedin.com"}]},
    )

    ch = linkedin.LinkedInChannel()
    with pytest.raises(ReachError) as exc:
        ch._jobs(query="rare-query", location="Shanghai", limit=5, timeout=30)
    assert exc.value.code == NOT_FOUND
    assert dispatch.backend_pause(ch, "jobs", "opencli") is None


def test_linkedin_empty_jobs_when_logged_out_returns_need_login(monkeypatch):
    monkeypatch.setattr(_opencli_site, "opencli_call", lambda *a, **k: {"ok": True, "data": []})
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(cdp, "call", lambda method, *a, **k: {"cookies": []})

    with pytest.raises(ReachError) as exc:
        linkedin.LinkedInChannel()._jobs(query="python", location=None, limit=5, timeout=30)
    assert exc.value.code == NEED_LOGIN


def test_twitter_empty_search_returns_not_found_or_need_login(monkeypatch):
    monkeypatch.setattr(twitter, "opencli_call", lambda *a, **k: {"ok": True, "data": []})
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(
        cdp,
        "call",
        lambda method, *a, **k: {"cookies": [{"name": "ct0", "domain": ".x.com"}]},
    )
    with pytest.raises(ReachError) as exc:
        twitter.TwitterChannel()._opencli_search(query="no-hits-xyz", limit=5, timeout=30)
    assert exc.value.code == NOT_FOUND

    monkeypatch.setattr(cdp, "call", lambda method, *a, **k: {"cookies": []})
    with pytest.raises(ReachError) as exc:
        twitter.TwitterChannel()._opencli_search(query="no-hits-xyz", limit=5, timeout=30)
    assert exc.value.code == NEED_LOGIN
