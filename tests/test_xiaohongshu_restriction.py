"""Regression tests for #1011: Xiaohongshu security restriction 300012."""

import json
import threading
import time
from unittest.mock import Mock

import pytest

from agent_reach.backends.opencli import _opencli_error
from agent_reach.channels import xiaohongshu
from agent_reach.channels.web import WebChannel
from agent_reach.channels.xiaohongshu import XiaoHongShuChannel
from agent_reach.runtime import cdp, dispatch, manage, state
from agent_reach.runtime.dispatch import run_action
from agent_reach.runtime.result import (
    NEED_LOGIN,
    PLATFORM_BLOCKED,
    RATE_LIMITED,
    UPSTREAM_BROKEN,
    ReachError,
    make_item,
)

NOTE = "https://www.xiaohongshu.com/explore/abc123?xsec_token=test"
ERROR_URL = "https://www.xiaohongshu.com/website-login/error?redirectPath=https%3A%2F%2Fwww.xiaohongshu.com%2Fsearch_result"
ERROR_PAGE_TEXT = "安全限制\n当前网络存在风险，请切换可靠网络后重试\n300012"


def _mock_cdp(monkeypatch, targets, text_map=None):
    text_map = text_map or {}
    monkeypatch.setattr(cdp, "_json", lambda path: targets if path == "/json/list" else None)

    def fake_call(method, params=None, **kwargs):
        if method == "Runtime.evaluate":
            value = text_map.get(kwargs.get("target_id"))
            return {"result": {"value": value}} if value is not None else None
        return None

    monkeypatch.setattr(cdp, "call", fake_call)


def test_search_empty_with_300012_error_page_reports_platform_blocked(monkeypatch):
    _mock_cdp(
        monkeypatch,
        [{"id": "t1", "type": "page", "title": "安全限制", "url": ERROR_URL}],
        {"t1": ERROR_PAGE_TEXT},
    )
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 5}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert out["error"]["message"] == "Xiaohongshu security restriction (code 300012) at /website-login/error"


def test_observer_captures_300012_before_opencli_parks_tab_to_about_blank(monkeypatch):
    """OpenCLI's extension navigates its tab back to about:blank before exiting."""
    monkeypatch.setattr(xiaohongshu, "_RESTRICTION_POLL_INTERVAL", 0.01)

    seen = threading.Event()
    current_targets = [{"id": "t1", "type": "page", "title": "安全限制", "url": ERROR_URL}]

    monkeypatch.setattr(cdp, "_json", lambda path: list(current_targets) if path == "/json/list" else None)

    def fake_call(method, params=None, **kwargs):
        if method == "Runtime.evaluate" and kwargs.get("target_id") == "t1":
            seen.set()
            return {"result": {"value": ERROR_PAGE_TEXT}}
        return None

    monkeypatch.setattr(cdp, "call", fake_call)

    def fake_opencli_call(*args, **kwargs):
        assert seen.wait(timeout=1.0), "observer did not inspect restriction tab while opencli ran"
        # Simulate OpenCLI releaseLease() resetting the tab to about:blank before returning.
        current_targets[:] = [{"id": "t1", "type": "page", "title": "", "url": "about:blank"}]
        return []

    monkeypatch.setattr(xiaohongshu, "opencli_call", fake_opencli_call)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 5}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert out["error"]["message"] == "Xiaohongshu security restriction (code 300012) at /website-login/error"


def test_observer_joins_before_handling_opencli_exception(monkeypatch):
    """Exception handling waits for an in-flight observer poll to finish before reading found."""
    monkeypatch.setattr(xiaohongshu, "_RESTRICTION_POLL_INTERVAL", 0.01)

    eval_started = threading.Event()
    current_targets = [{"id": "t1", "type": "page", "url": ERROR_URL}]

    monkeypatch.setattr(cdp, "_json", lambda path: list(current_targets) if path == "/json/list" else None)

    def fake_call(method, params=None, **kwargs):
        if method == "Runtime.evaluate" and kwargs.get("target_id") == "t1":
            eval_started.set()
            time.sleep(0.02)
            return {"result": {"value": ERROR_PAGE_TEXT}}
        return None

    monkeypatch.setattr(cdp, "call", fake_call)

    def fake_opencli_call(*args, **kwargs):
        assert eval_started.wait(timeout=1.0), "observer did not start Runtime.evaluate"
        current_targets[:] = [{"id": "t1", "type": "page", "url": "about:blank"}]
        raise ReachError(
            UPSTREAM_BROKEN,
            "Xiaohongshu search was blocked by request-frequency or security controls.",
        )

    monkeypatch.setattr(xiaohongshu, "opencli_call", fake_opencli_call)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 5}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert out["error"]["message"] == "Xiaohongshu security restriction (code 300012) at /website-login/error"


def test_url_error_code_avoids_runtime_evaluate(monkeypatch):
    url = "https://www.xiaohongshu.com/website-login/error?httpStatus=461&error_code=300012"
    monkeypatch.setattr(cdp, "_json", lambda path: [{"id": "t1", "type": "page", "url": url}] if path == "/json/list" else None)
    monkeypatch.setattr(cdp, "call", Mock(side_effect=AssertionError("URL already carried error_code")))
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert out["error"]["message"] == "Xiaohongshu security restriction (code 300012) at /website-login/error"


def test_captcha_redirect_without_code_formats_clean_message(monkeypatch):
    url = "https://www.xiaohongshu.com/website-login/captcha?redirectPath=https%3A%2F%2Fwww.xiaohongshu.com%2Fsearch_result"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert out["error"]["message"] == "Xiaohongshu security restriction at /website-login/captcha"


def test_read_and_comments_report_platform_blocked_when_restricted(monkeypatch):
    url = "https://www.xiaohongshu.com/website-login/error?error_code=300012"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: {"ok": True, "data": []})

    read_out = run_action(XiaoHongShuChannel(), "read", {"target": NOTE}, only_backend="opencli")
    comments_out = run_action(XiaoHongShuChannel(), "comments", {"target": NOTE, "limit": 5}, only_backend="opencli")

    assert not read_out["ok"] and read_out["error"]["code"] == PLATFORM_BLOCKED
    assert "300012" in read_out["error"]["message"]
    assert not comments_out["ok"] and comments_out["error"]["code"] == PLATFORM_BLOCKED
    assert "300012" in comments_out["error"]["message"]


def test_opencli_2x_security_block_is_elevated_and_enriched_with_code(monkeypatch):
    url = "https://www.xiaohongshu.com/website-login/error?error_code=300012"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})

    def fail(*a, **k):
        raise ReachError(
            UPSTREAM_BROKEN,
            "Xiaohongshu search was blocked by request-frequency or security controls.",
        )

    monkeypatch.setattr(xiaohongshu, "opencli_call", fail)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")
    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert "300012" in out["error"]["message"]


def test_opencli_2x_security_block_without_live_cdp_still_maps_to_platform_blocked(monkeypatch):
    def fail(*a, **k):
        raise ReachError(
            UPSTREAM_BROKEN,
            "Xiaohongshu search was blocked by request-frequency or security controls.",
        )

    monkeypatch.setattr(xiaohongshu, "opencli_call", fail)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")
    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert "security controls" in out["error"]["message"]


def test_platform_blocked_prevents_public_web_fallback_and_marks_doctor_status(monkeypatch):
    data = state.load()
    data["channels"]["xiaohongshu"] = {"added_at": state.now()}
    state.save(data)
    monkeypatch.setattr(manage.tools, "present", lambda _: True)
    monkeypatch.setattr(dispatch, "BROWSER_SEARCH_INTERVAL", 0.0)

    url = "https://www.xiaohongshu.com/website-login/error?error_code=300012"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])
    web_search = Mock(return_value=[make_item(title="Public", url=NOTE, text="public")])
    monkeypatch.setattr(WebChannel, "_exa_search", web_search)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2})
    assert not out["ok"]
    assert out["error"]["code"] == PLATFORM_BLOCKED
    assert "300012" in out["error"]["message"]
    web_search.assert_not_called()

    check = manage.run_checks(["xiaohongshu"])
    assert not check["ok"]
    assert check["results"][0]["error"]["code"] == PLATFORM_BLOCKED
    assert manage.channel_status(XiaoHongShuChannel(), state.load())["status"] == "needs_user_action"


def test_normal_search_page_never_runs_cdp_eval_and_stays_upstream_broken(monkeypatch):
    search_url = "https://www.xiaohongshu.com/search_result?keyword=%E5%AE%89%E5%85%A8%E9%99%90%E5%88%B6"
    monkeypatch.setattr(cdp, "_json", lambda path: [{"id": "t1", "type": "page", "url": search_url}] if path == "/json/list" else None)
    monkeypatch.setattr(cdp, "call", Mock(side_effect=AssertionError("must not inspect non-restriction page")))
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "安全限制", "limit": 2}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == UPSTREAM_BROKEN


def test_unrelated_host_error_tab_is_ignored(monkeypatch):
    _mock_cdp(
        monkeypatch,
        [{"id": "t1", "type": "page", "url": "https://example.com/website-login/error?error_code=300012"}],
        {},
    )
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")

    assert not out["ok"]
    assert out["error"]["code"] == UPSTREAM_BROKEN


def test_non_empty_results_are_not_blocked_by_stale_tab(monkeypatch):
    url = "https://www.xiaohongshu.com/website-login/error?error_code=300012"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})
    monkeypatch.setattr(xiaohongshu, "opencli_call", lambda *a, **k: [{"title": "Coffee", "url": NOTE}])

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")

    assert out["ok"]
    assert len(out["items"]) == 1


@pytest.mark.parametrize("code", [NEED_LOGIN, RATE_LIMITED])
def test_auth_and_rate_limit_errors_are_not_overwritten(monkeypatch, code):
    url = "https://www.xiaohongshu.com/website-login/error?error_code=300012"
    _mock_cdp(monkeypatch, [{"id": "t1", "type": "page", "url": url}], {})

    def fail(*a, **k):
        raise ReachError(code, "original error")

    monkeypatch.setattr(xiaohongshu, "opencli_call", fail)

    out = run_action(XiaoHongShuChannel(), "search", {"query": "咖啡", "limit": 2}, only_backend="opencli")
    assert not out["ok"]
    assert out["error"]["code"] == code


@pytest.mark.parametrize(
    "payload,expected",
    [
        ({"error": {"code": "UNKNOWN", "message": "安全限制: 当前网络存在风险 (300012)"}}, PLATFORM_BLOCKED),
        ({"error": {"code": "UNKNOWN", "message": "redirected to /website-login/error?error_code=300012"}}, PLATFORM_BLOCKED),
        (
            {
                "error": {
                    "code": "SECURITY_BLOCK",
                    "message": 'Reddit blocked /search/ with its "blocked by network security" page (HTTP 403).',
                }
            },
            UPSTREAM_BROKEN,
        ),
    ],
)
def test_opencli_error_classification_for_xhs_restriction_keeps_reddit_unchanged(payload, expected):
    assert _opencli_error(json.dumps(payload), "").code == expected
