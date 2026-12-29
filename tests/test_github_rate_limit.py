"""A GitHub rate limit pauses the channel until GitHub's own reset, not for a fixed hour."""
import json
import time
import urllib.error
from unittest.mock import Mock

import pytest

from agent_reach.channels import github
from agent_reach.runtime import dispatch, state
from agent_reach.runtime.dispatch import cooldown, run_action
from agent_reach.runtime.run import CommandFailed

REPO = {"full_name": "owner/repo", "html_url": "https://github.com/owner/repo"}


def _api_limited(monkeypatch, headers, status=403):
    def denied(url, **kwargs):
        raise urllib.error.HTTPError(url, status, "rate limited", headers, None)
    monkeypatch.setattr(github, "http_request", denied)


def _search(backend="github-api"):
    return run_action(github.GitHubChannel(), "search", {"query": "agent", "limit": 1}, only_backend=backend)


def _age_cooldown(monkeypatch, seconds):
    real = state.age_seconds
    monkeypatch.setattr(dispatch.state, "age_seconds", lambda stamp: real(stamp) + seconds)


def test_search_limit_pauses_until_the_reset_header(monkeypatch):
    _api_limited(monkeypatch, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(time.time()) + 40)})
    out = _search()
    assert out["error"]["code"] == "RATE_LIMITED"
    left = cooldown("github")["retry_after_seconds"]
    assert 30 <= left <= 41
    assert out["error"]["hint"].startswith("Wait 4")

    # Reads use another quota, but the pause still covers the whole channel.
    get = Mock(return_value=json.dumps(REPO).encode())
    monkeypatch.setattr(github, "http_request", get)
    read = {"target": "owner/repo"}
    assert run_action(github.GitHubChannel(), "read", read, only_backend="github-api")["error"]["code"] == "RATE_LIMITED"
    get.assert_not_called()

    _age_cooldown(monkeypatch, 45)
    assert run_action(github.GitHubChannel(), "read", read, only_backend="github-api")["ok"]


def test_retry_after_wins_over_the_reset_header(monkeypatch):
    _api_limited(monkeypatch, {"Retry-After": "90", "X-RateLimit-Remaining": "0",
                               "X-RateLimit-Reset": str(int(time.time()) + 3000)}, status=429)
    _search()
    assert 80 <= cooldown("github")["retry_after_seconds"] <= 90


@pytest.mark.parametrize("headers", [
    {},
    {"Retry-After": "soon"},
    {"Retry-After": "0"},
    {"Retry-After": "86400"},
    {"X-RateLimit-Remaining": "0"},
    {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "later"},
    {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"},  # Local clock ahead of GitHub's.
    {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "99999999999"},
])
def test_unusable_wait_keeps_the_one_hour_pause(monkeypatch, headers):
    _api_limited(monkeypatch, headers, status=429)
    assert _search()["error"]["code"] == "RATE_LIMITED"
    assert cooldown("github")["retry_after_seconds"] > 3500


def _gh_limited(monkeypatch, stderr, quota):
    calls = []

    def run_cmd(argv, **kwargs):
        calls.append(argv[-1])
        if argv[-1] == "rate_limit":
            if isinstance(quota, Exception):
                raise quota
            return quota
        raise CommandFailed("UPSTREAM_BROKEN", "gh exited 1", stderr=stderr)

    monkeypatch.setattr(github, "run_cmd", run_cmd)
    return calls


def _quota(**resets):
    now = int(time.time())
    return json.dumps({"resources": {name: {"remaining": 0, "reset": now + s} for name, s in resets.items()}})


@pytest.mark.parametrize("action,params,low,high", [
    ("search", {"query": "agent"}, 20, 31),
    ("read", {"target": "owner/repo"}, 1190, 1201),
])
def test_gh_limit_uses_the_reset_of_the_quota_it_hit(monkeypatch, action, params, low, high):
    _gh_limited(monkeypatch, "gh: API rate limit exceeded for user ID 1. (HTTP 403)", _quota(search=30, core=1200))
    out = run_action(github.GitHubChannel(), action, params, only_backend="gh")
    assert out["error"]["code"] == "RATE_LIMITED"
    assert low <= cooldown("github")["retry_after_seconds"] <= high


@pytest.mark.parametrize("quota", ["not json", "[]", "{}", CommandFailed("UPSTREAM_BROKEN", "gh exited 1")])
def test_gh_limit_without_a_readable_reset_keeps_the_one_hour_pause(monkeypatch, quota):
    _gh_limited(monkeypatch, "gh: API rate limit exceeded (HTTP 403)", quota)
    assert _search("gh")["error"]["code"] == "RATE_LIMITED"
    assert cooldown("github")["retry_after_seconds"] > 3500


def test_gh_secondary_limit_sends_no_further_request(monkeypatch):
    calls = _gh_limited(monkeypatch, "gh: You have exceeded a secondary rate limit (HTTP 403)", _quota(search=30))
    assert _search("gh")["error"]["code"] == "RATE_LIMITED"
    assert "rate_limit" not in calls
    assert cooldown("github")["retry_after_seconds"] > 3500


@pytest.mark.parametrize("saved", [None, "60", True, -5, 0, 7200, float("nan")])
def test_cooldown_ignores_an_invalid_saved_pause(saved):
    state.mutate(lambda data: data.setdefault("cooldowns", {}).__setitem__(
        "github", {"code": "RATE_LIMITED", "at": state.now(), "retry_after_seconds": saved}))
    assert cooldown("github")["retry_after_seconds"] > 3500
