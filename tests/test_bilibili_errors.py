"""Bilibili challenges stop fallback, but only rate limits pause the channel."""

import io
import json
import urllib.error
from unittest.mock import Mock

import pytest

from agent_reach.channels import bilibili
from agent_reach.runtime.dispatch import cooldown, run_action
from agent_reach.runtime.run import CommandFailed


def fail_cli(monkeypatch, code, message):
    payload = {"ok": False, "error": {"code": code, "message": message}}
    error = CommandFailed("UPSTREAM_BROKEN", "bili exited 1", stdout=json.dumps(payload))
    command = Mock(side_effect=error)
    monkeypatch.setattr(bilibili, "run_cmd", command)
    return command


@pytest.mark.parametrize("code, message, expected", [
    ("network_error", "获取视频信息失败: 获取视频信息: 网络错误，状态码：429 - Too Many Requests。", "RATE_LIMITED"),
    ("network_error", "网络错误，状态码：412 - " + " " * 550 + "<title>安全验证</title>", "PLATFORM_BLOCKED"),
    ("verification_required", "verify", "PLATFORM_BLOCKED"),
    ("rate_limited", "slow down", "RATE_LIMITED"),
])
def test_cli_denial_stops_fallback(monkeypatch, code, message, expected):
    command = fail_cli(monkeypatch, code, message)
    api = Mock()
    monkeypatch.setattr(bilibili, "http_request", api)
    channel = bilibili.BilibiliChannel()
    out = run_action(channel, "read", {"target": "BV1xx411c7mD"})
    assert out["error"]["code"] == expected
    api.assert_not_called()
    assert bool(cooldown("bilibili")) == (expected == "RATE_LIMITED")
    if expected == "RATE_LIMITED":
        assert run_action(channel, "search", {"query": "test"})["error"]["code"] == expected
        command.assert_called_once()


@pytest.mark.parametrize("message", [
    "网络错误，状态码：412 - Precondition Failed",
    "网络错误，状态码：503 - 网络错误，状态码：429 - Too Many Requests",
    "网络错误，状态码：4290 - unknown",
    "connection to port 429 failed after 412 ms",
])
def test_unconfirmed_cli_errors_allow_fallback(monkeypatch, message):
    fail_cli(monkeypatch, "network_error", message)
    monkeypatch.setattr(bilibili, "http_request", lambda *a, **kw: b'{"code":0,"data":{"title":"ok"}}')
    out = run_action(bilibili.BilibiliChannel(), "read", {"target": "BV1xx411c7mD"})
    assert out["backend"] == "bilibili-api"
    assert cooldown("bilibili") is None


@pytest.mark.parametrize("status, body, expected", [
    (429, "Too Many Requests", "RATE_LIMITED"),
    (412, "<title>安全验证</title>", "PLATFORM_BLOCKED"),
    (412, "Precondition Failed", "UPSTREAM_BROKEN"),
    (503, "安全验证", "UPSTREAM_BROKEN"),
    (200, '{"code":-412}', "RATE_LIMITED"),
    (200, '{"code":-404}', "NOT_FOUND"),
])
def test_api_classification(monkeypatch, status, body, expected):
    def request(url, **kwargs):
        if status != 200:
            raise urllib.error.HTTPError(url, status, "error", {}, io.BytesIO(body.encode()))
        return body.encode()

    monkeypatch.setattr(bilibili, "http_request", request)
    out = run_action(bilibili.BilibiliChannel(), "hot", {}, only_backend="bilibili-api")
    assert out["error"]["code"] == expected
    assert bool(cooldown("bilibili")) == (expected == "RATE_LIMITED")
