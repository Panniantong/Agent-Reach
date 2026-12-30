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


def test_chrome_argv_disables_dips():
    for headless in (True, False):
        argv = browser.chrome_argv("/chrome", "about:blank", pipe=False, headless=headless)
        assert "--disable-features=DIPS" in argv


def test_cloak_launcher_merges_playwright_disabled_features_with_dips(monkeypatch):
    import sys
    from types import SimpleNamespace

    context = SimpleNamespace(pages=[Mock()])
    launch = Mock(return_value=context)
    monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch_persistent_context=launch))

    browser_watcher._launch_cloak("about:blank", headless=True)

    args = launch.call_args.kwargs["args"]
    disable_args = [a for a in args if a.startswith("--disable-features=")]
    assert len(disable_args) == 1
    features = disable_args[0].split("=", 1)[1].split(",")
    assert "DIPS" in features
    assert "DestroyProfileOnBrowserClose" in features
    assert "AvoidUnnecessaryBeforeUnloadCheckSync" in features
    assert len(features) == len(set(features))


def test_playwright_disabled_features_parses_bundle_and_ignores_comments(tmp_path, monkeypatch):
    import importlib.util
    from types import SimpleNamespace

    bundle = tmp_path / "driver" / "package" / "lib" / "coreBundle.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(
        'disabledFeatures = [\n'
        '  // comment with "IgnoredCommentFeature"\n'
        '  "DestroyProfileOnBrowserClose",\n'
        '  "CustomPlaywrightFeature",\n'
        '];\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: SimpleNamespace(submodule_search_locations=[str(tmp_path)]) if name == "playwright" else None,
    )

    features = browser_watcher._playwright_disabled_features()
    assert features == ["DestroyProfileOnBrowserClose", "CustomPlaywrightFeature", "DIPS"]


def test_save_session_preserves_silently_wiped_site_cookies(monkeypatch):
    import time

    browser.browser_root().mkdir(parents=True, exist_ok=True)
    future = time.time() + 3600
    past = time.time() - 3600
    initial = {
        "cookies": [
            {"name": "web_session", "value": "xhs_live", "domain": ".xiaohongshu.com", "path": "/", "expires": future},
            {"name": "stale_tok", "value": "expired", "domain": ".xiaohongshu.com", "path": "/", "expires": past},
            {"name": "auth_token", "value": "x_live", "domain": ".x.com", "path": "/", "expires": future},
        ]
    }
    (browser.browser_root() / "session.json").write_text(json.dumps(initial), encoding="utf-8")

    # Simulate Chromium DIPS wiping xiaohongshu.com while x.com remains alive.
    monkeypatch.setattr(
        cdp,
        "call",
        lambda method, *a, **k: {
            "cookies": [
                {"name": "auth_token", "value": "x_live", "domain": ".x.com", "path": "/", "expires": future},
            ]
        },
    )

    browser.save_session()

    saved = json.loads((browser.browser_root() / "session.json").read_text(encoding="utf-8"))["cookies"]
    names = {(c["domain"], c["name"]) for c in saved}
    assert (".x.com", "auth_token") in names
    assert (".xiaohongshu.com", "web_session") in names
    assert (".xiaohongshu.com", "stale_tok") not in names


def test_save_session_guards_empty_reply_and_respects_logout(monkeypatch):
    import time

    browser.browser_root().mkdir(parents=True, exist_ok=True)
    future = time.time() + 3600
    session_path = browser.browser_root() / "session.json"
    initial = {
        "cookies": [
            {"name": "web_session", "value": "xhs_live", "domain": ".xiaohongshu.com", "path": "/", "expires": future},
            {"name": "a1", "value": "device", "domain": ".xiaohongshu.com", "path": "/", "expires": future},
            {"name": "auth_token", "value": "x_live", "domain": ".x.com", "path": "/", "expires": future},
        ]
    }
    session_path.write_text(json.dumps(initial), encoding="utf-8")

    # 1. Transient empty CDP response must not wipe an existing snapshot.
    monkeypatch.setattr(cdp, "call", lambda method, *a, **k: {"cookies": []})
    browser.save_session()
    saved = json.loads(session_path.read_text(encoding="utf-8"))["cookies"]
    assert len(saved) == 3

    # 2. In-site logout removes web_session while keeping device cookie a1 -> saved faithfully.
    monkeypatch.setattr(
        cdp,
        "call",
        lambda method, *a, **k: {
            "cookies": [
                {"name": "a1", "value": "device", "domain": ".xiaohongshu.com", "path": "/", "expires": future},
                {"name": "auth_token", "value": "x_live", "domain": ".x.com", "path": "/", "expires": future},
            ]
        },
    )
    browser.save_session()
    saved = json.loads(session_path.read_text(encoding="utf-8"))["cookies"]
    assert (".xiaohongshu.com", "web_session") not in {(c["domain"], c["name"]) for c in saved}
    assert (".xiaohongshu.com", "a1") in {(c["domain"], c["name"]) for c in saved}

    # 3. Explicit clear_site drop removes the entire domain cleanly.
    monkeypatch.setattr(
        cdp,
        "call",
        lambda method, *a, **k: {
            "cookies": [
                {"name": "auth_token", "value": "x_live", "domain": ".x.com", "path": "/", "expires": future},
            ]
        },
    )
    browser._save_session_unlocked(allow_drop_domains=["xiaohongshu.com"])
    saved = json.loads(session_path.read_text(encoding="utf-8"))["cookies"]
    assert {(c["domain"], c["name"]) for c in saved} == {(".x.com", "auth_token")}

    # 4. Explicit clear_site on the last remaining domain writes an empty cookie list.
    monkeypatch.setattr(cdp, "call", lambda method, *a, **k: {"cookies": []})
    browser._save_session_unlocked(allow_drop_domains=["x.com"])
    saved = json.loads(session_path.read_text(encoding="utf-8"))["cookies"]
    assert saved == []
