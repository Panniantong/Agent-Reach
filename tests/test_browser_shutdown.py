"""专用浏览器退出及快照保护的回归测试。"""

import json
from unittest.mock import Mock

import pytest

from agent_reach.runtime import browser, browser_watcher, cdp
from agent_reach.runtime.result import ReachError


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    browser.browser_root().mkdir(parents=True)
    return browser.browser_root() / "session.json"


@pytest.mark.parametrize("manual", [True, False])
def test_watcher_closes_persistent_context_without_cdp(profile, monkeypatch, manual):
    events = []
    ctx = Mock()
    ctx.close.side_effect = lambda: events.append("flush")
    monkeypatch.setattr(browser_watcher, "_launch_cloak", lambda *a, **kw: ctx)
    monkeypatch.setattr(browser_watcher.bridge, "start", lambda: None)
    monkeypatch.setattr(browser_watcher.bridge, "close", lambda proc: None)
    monkeypatch.setattr(browser, "is_running", Mock(side_effect=[False, True]))
    monkeypatch.setattr(browser, "observe_activity", lambda: None)
    monkeypatch.setattr(browser, "save_session", lambda: events.append("save"))
    monkeypatch.setattr(browser, "stop_requested", lambda: manual)
    monkeypatch.setattr(browser, "stop", lambda: pytest.fail("不能在监控进程里请求自己关闭"))
    reason = browser_watcher.watch(idle=0, launch="about:blank", cloak=True)
    assert reason == ("browser closed" if manual else "closed after idle")
    assert events == ["save", "flush"]


def test_stop_signals_owner_and_releases_lock(profile, monkeypatch):
    browser.update_state(running_backend="cloakbrowser")
    monkeypatch.setattr(browser, "is_running", Mock(side_effect=[True, False]))
    monkeypatch.setattr(browser, "watcher_running", lambda: not browser.stop_requested())
    monkeypatch.setattr(cdp, "call", lambda *args: pytest.fail("不应提前关闭浏览器"))
    assert browser.stop(timeout=1)
    assert not browser.stop_requested()


def test_stop_timeout_does_not_force_close(profile, monkeypatch):
    browser.update_state(running_backend="cloakbrowser")
    monkeypatch.setattr(browser, "is_running", lambda: True)
    monkeypatch.setattr(browser, "watcher_running", lambda: True)
    monkeypatch.setattr(cdp, "call", lambda *args: pytest.fail("不应中断写盘"))
    assert not browser.stop(timeout=0)
    assert not browser.stop_requested()


@pytest.mark.parametrize("responses", [[None], [{"cookies": []}, {}, {"cookies": []}]])
def test_restore_does_not_accept_unverified_snapshot(profile, monkeypatch, responses):
    snapshot = json.dumps({"cookies": [{"name": "sid", "value": "test", "domain": "example.test"}]})
    profile.write_text(snapshot)
    monkeypatch.setattr(cdp, "call", Mock(side_effect=responses))
    with pytest.raises(ReachError, match="retained"):
        browser.restore_session()
    assert profile.read_text() == snapshot


def test_restore_preserves_existing_account_and_skips_expired(profile, monkeypatch):
    row = {"name": "sid", "value": "saved", "domain": "example.test"}
    missing = {**row, "name": "other"}
    current = {**row, "value": "current"}
    profile.write_text(json.dumps({"cookies": [row, missing, {**row, "name": "expired", "expires": 1}]}))
    call = Mock(side_effect=[{"cookies": [current]}, {}, {"cookies": [current, missing]}])
    monkeypatch.setattr(cdp, "call", call)
    browser.restore_session()
    assert call.call_args_list[1].args == ("Storage.setCookies", {"cookies": [missing]})
