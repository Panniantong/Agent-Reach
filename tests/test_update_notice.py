# -*- coding: utf-8 -*-
"""Update checks reuse GitHub credentials instead of burning the anonymous rate limit (#1104).

fetch_latest() used to send an unauthenticated request, so `agent-reach update` and
`update --check` failed with 403 on shared egress IPs even with gh logged in or a
token configured. These tests fake urlopen/subprocess: no network, no real gh.
"""

import json
import urllib.error
import urllib.request

import pytest

from agent_reach.runtime import update_notice


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self._payload).encode()


def _fake_urlopen(seen, payload=None, error=None):
    def fake(req, timeout=None):
        seen.append(req)
        if error is not None:
            raise error
        return _Resp(payload or {"tag_name": "v9.9.9", "body": "notes"})

    return fake


@pytest.fixture(autouse=True)
def _no_stored_token(monkeypatch):
    monkeypatch.setattr(update_notice, "_stored_github_token", lambda: "", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


def test_fetch_latest_sends_env_token(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "env-token")
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(seen))
    info = update_notice.fetch_latest()
    assert info == {"latest": "9.9.9", "notes": "notes"}
    assert seen[0].get_header("Authorization") == "Bearer env-token"


def test_fetch_latest_sends_stored_token(monkeypatch):
    monkeypatch.setattr(update_notice, "_stored_github_token", lambda: "stored-token")
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(seen))
    update_notice.fetch_latest()
    assert seen[0].get_header("Authorization") == "Bearer stored-token"


def test_fetch_latest_does_not_forward_token_on_redirect(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "env-token")
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(seen))
    update_notice.fetch_latest()
    redirected = urllib.request.HTTPRedirectHandler().redirect_request(
        seen[0], None, 302, "Found", {}, "https://other.example/release")
    assert redirected.get_header("Authorization") is None


def test_fetch_latest_without_token_stays_anonymous(monkeypatch):
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(seen))
    update_notice.fetch_latest()
    assert seen[0].get_header("Authorization") is None


def test_fetch_latest_falls_back_to_gh_cli_on_rate_limit(monkeypatch):
    err = urllib.error.HTTPError("https://api.github.com/x", 403, "rate limit exceeded", {}, None)

    class Done:
        returncode = 0
        stdout = json.dumps({"tag_name": "v9.9.9", "body": "via gh"})
        stderr = ""

    calls = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen([], error=err))
    monkeypatch.setattr(update_notice.shutil, "which", lambda name: "/fake/gh" if name == "gh" else None)

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        return Done()

    monkeypatch.setattr(update_notice.subprocess, "run", fake_run)
    info = update_notice.fetch_latest()
    assert info == {"latest": "9.9.9", "notes": "via gh"}
    cmd, kw = calls[0]
    assert cmd == ["/fake/gh", "api", f"repos/{update_notice.REPO}/releases/latest"]
    assert kw["env"]["GH_TELEMETRY"] == "false"


def test_fetch_latest_reraises_when_gh_also_unavailable(monkeypatch):
    err = urllib.error.HTTPError("https://api.github.com/x", 403, "rate limit exceeded", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen([], error=err))
    monkeypatch.setattr(update_notice.shutil, "which", lambda name: None)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        update_notice.fetch_latest()
    assert excinfo.value.code == 403


def test_fetch_latest_does_not_fall_back_on_other_errors(monkeypatch):
    err = urllib.error.HTTPError("https://api.github.com/x", 500, "boom", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen([], error=err))
    monkeypatch.setattr(update_notice.shutil, "which",
                        lambda name: pytest.fail("gh must not be consulted for a 500"))
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        update_notice.fetch_latest()
    assert excinfo.value.code == 500
